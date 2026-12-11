"""``scripts/test-env.sh`` prints "redis: up" only when redis is up.

The script's ``up_redis`` used to construct a redislite server through a
heredoc python and return; redislite tears the server it spawned down when
the owning python exits (its atexit shutdown), so the server died before
the ping loop ran — and the loop's ``redis-cli`` pings all failed while
the function went on to print ``redis: up on 6379 (redislite)`` anyway
(audit WS-H12 #6). "redis: up" was false by construction, and every
server-gated suite ran as though Redis existed when it did not.

The fix is a keeper: ``up_redis`` materialises a small python program
(``$RUN/redis-keeper.py``) that owns the redislite client and parks in
``signal.pause()``; the server lives as long as the keeper, the function
prints "up" only after a real PONG, and ``down`` TERMs the keeper, whose
handler shuts the server down explicitly.

This module holds the fix in two layers:

* **shape locks** that always run — the unkept heredoc is gone, the keeper
  is started detached, success is PONG-gated, failure is honest, and
  ``down`` tears the keeper down by pidfile; and

* **a live round trip**, skip-gated on ``redislite`` and a free 6379 —
  which drives the *real* ``up_redis`` (extracted between the script's
  ``# ---- Redis`` and ``# ---- PostgreSQL`` banners, a documented seam)
  and proves the server is reachable *after the function has returned*:
  the exact moment the original bug lived in. It then TERMs the keeper
  the way ``down`` does and proves the port closes.
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "test-env.sh"
PORT = 6379


def _port_answers_ping(port: int = PORT, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout) as s:
            s.sendall(b"*1\r\n$4\r\nPING\r\n")
            return b"+PONG" in s.recv(64)
    except OSError:
        return False


class TestTheShapeOfTheFix:
    """The script's redis section has the shape the fix promises."""

    @staticmethod
    def _redis_section() -> str:
        text = SCRIPT.read_text()
        start = text.index("# ---- Redis")
        end = text.index("# ---- PostgreSQL")
        return text[start:end]

    def test_the_unkept_heredoc_is_gone(self):
        # The old shape: `python - <<'EOF'` constructing Redis() and
        # returning, letting atexit tear the server down.
        assert "python - <<" not in self._redis_section()

    def test_a_detached_keeper_owns_the_server(self):
        section = self._redis_section()
        assert "redis-keeper.py" in section
        assert "nohup" in section
        assert "signal.pause()" in section
        # The keeper shuts the server down on TERM, so `down` is real.
        assert "r.shutdown()" in section

    def test_success_is_pong_gated_and_failure_is_honest(self):
        section = self._redis_section()
        # The success line is printed only inside the post-loop PONG check.
        assert 'if redis_ping; then\n        echo "redis: up' in section
        # And the failure path returns nonzero instead of lying.
        assert "FAILED to come up" in section
        assert "return 1" in section

    def test_the_ping_check_does_not_depend_on_redis_cli(self):
        # A check that silently fails because redis-cli is missing is how
        # the original loop "confirmed" a server that did not exist.
        section = self._redis_section()
        assert "redis_ping()" in section
        assert "create_connection" in section


class TestTheLiveRoundTrip:
    """The real ``up_redis`` leaves a reachable server behind it.

    Skip-gated: needs redislite importable and port 6379 free (if something
    else already answers PING there, this test cannot own the port and
    says so instead of reporting on a server it did not start).
    """

    def _extract_section_into(self, target: Path) -> None:
        text = SCRIPT.read_text()
        start = text.index("# ---- Redis")
        end = text.index("# ---- PostgreSQL")
        target.write_text(text[start:end])

    @pytest.fixture()
    def live_env(self, tmp_path: Path):
        pytest.importorskip("redislite")
        if _port_answers_ping():
            pytest.skip("port 6379 already answers PONG; cannot own it")
        section = tmp_path / "redis-section.sh"
        self._extract_section_into(section)
        run = tmp_path / "run"
        run.mkdir()
        yield {"section": section, "run": run}
        # Deterministic cleanup even on failure: TERM the keeper (its
        # handler shuts the server down), then make sure the port closed.
        pidfile = run / "redis.pid"
        if pidfile.exists():
            pid = int(pidfile.read_text().strip())
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                if not _port_answers_ping():
                    return
                time.sleep(0.25)
            # Last resort: the keeper died without cleanup.
            subprocess.run(["pkill", "-f", "redis-keeper.py"], check=False)

    def _run_up_redis(self, section: Path, run: Path) -> str:
        # The section references $PYBIN (``redis_ping``'s raw-socket
        # fallback and the keeper-probe loop) but defines it *outside* the
        # ``# ---- Redis`` seam, so the harness has to satisfy it the way
        # the script does — and the PATH is seeded with the interpreter
        # ``importorskip("redislite")`` just proved has redislite, so
        # ``command -v python`` cannot land on a bare interpreter whose
        # keeper would die on ``import redislite``.
        harness = textwrap.dedent(
            """
            set -euo pipefail
            RUN="{run}"
            PYBIN="$(command -v python || command -v python3 || true)"
            source "{section}"
            up_redis
            """
        ).format(run=run, section=section)
        env = dict(os.environ)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        result = subprocess.run(
            ["bash", "-c", harness],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def test_the_server_is_reachable_after_up_redis_returns(self, live_env):
        out = self._run_up_redis(live_env["section"], live_env["run"])
        # Honest success line, naming the keeper.
        assert "redis: up on 6379" in out
        # The moment the original bug lived in: the function has returned;
        # is a real server answering on the port?
        assert _port_answers_ping(), "up_redis returned; no server answers PING"
        # The keeper named in the output is alive and owns the server.
        pid = int((live_env["run"] / "redis.pid").read_text().strip())
        os.kill(pid, 0)  # liveness; ProcessLookupError would fail the test

    def test_term_tears_the_server_down_the_way_down_does(self, live_env):
        self._run_up_redis(live_env["section"], live_env["run"])
        pid = int((live_env["run"] / "redis.pid").read_text().strip())
        os.kill(pid, signal.SIGTERM)
        for _ in range(20):
            if not _port_answers_ping():
                break
            time.sleep(0.25)
        assert not _port_answers_ping(), "keeper TERM'd; server still answers"
