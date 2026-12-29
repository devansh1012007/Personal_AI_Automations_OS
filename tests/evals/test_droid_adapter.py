"""The droid adapter: the P5-A spike's row, unit-proven offline.

Every test runs WITHOUT the vendor binary — a deterministic stub stands in
through the ``PAA_EVAL_HARNESS_BIN`` seam, the same pattern the
claude-code tests (T-006) set. The registry facts are pinned by
construction; the launcher's named refusals and the exec hand-off are
exercised end to end against the stub, and (#266) the shutdown bound is
exercised against a stub that ignores both termination signals: a forwarded
SIGTERM/SIGINT must start the grace clock, the clock must end the wait, and
the SIGKILL escalation must be reaped before the launcher exits with the
child's signal-mapped status.

Pinning statement: the adapter is NEW (the P5-A spike's deliverable), so
on the pre-spike tree this module cannot even be imported
(``ImportError: DROID``); the fail-before run is the spike report's own
import evidence. What the live spike added beyond these pins is quoted in
``docs/agent-ops/archive/20261217-p5-integration-spikes/reports/P5A-DROID.md``
(the wrap, the ACP handshake to droid's named auth refusal). The #266 rows
fail on the pre-#266 launcher by construction: that launcher's handlers
return normally (no ``KeyboardInterrupt`` ever reaches the except branch),
so the unbounded ``child.wait()`` pins the test's own wait timeout until the
stub's bounded 60 s sleep ends.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from paa.evals.harnesses import (
    DROID,
    _harness_script,
    get_adapter,
    parse_reported_version,
    version_in_range,
)
from tests.evals.conftest import src_on_path

_PY = sys.executable


def _write_droid_stub(tmp_path: Path, *, mode: str = "cooperate") -> Path:
    """A stub droid binary: answers --version, then runs the named mode.

    The stub asserts NOTHING about vendor flags — it reads whatever argv it
    is given (the version probe is detected by the probe flag in argv) and
    echoes both its argv and its environment's FACTORY_API_KEY to a file
    the test names, so the launcher's hand-off is asserted from the CHILD's
    side, not from the launcher's own claims.

    Modes (the claude-code stub's own vocabulary, kept file-local because
    this module owned its stub inline before #266):

    ``cooperate``
        records its argv and the BYOK key to the witness file, exits 0.
    ``ignore-signals``
        announces its pid on ``<run_dir>/stub-ready.json``, ignores SIGINT
        and SIGTERM, and sleeps a bounded 60 s — the #266 shutdown-bound
        subject. The readiness file rides the RUN DIR (not the
        ``PAA_TEST_STUB_READY`` env name the claude-code stub uses)
        because this launcher's env filter forwards exactly the BYOK key,
        the ``PAA_RECORD_*`` markers and four base names — the run dir is
        the forwarded marker the test owns.
    """
    known_modes = ("cooperate", "ignore-signals")
    if mode not in known_modes:
        raise ValueError(f"stub mode {mode!r} is not one of {known_modes}")
    stub = tmp_path / "droid"
    witness = tmp_path / "stub-argv.txt"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, signal, sys, time\n"
        f"mode = {mode!r}\n"
        "if '--version' in sys.argv:\n"
        "    print('1.36.0')\n"
        "    sys.exit(0)\n"
        "if mode == 'ignore-signals':\n"
        f"    ready = {str(tmp_path / 'run' / 'stub-ready.json')!r}\n"
        "    try:\n"
        "        os.makedirs(os.path.dirname(ready), exist_ok=True)\n"
        "        with open(ready, 'w') as handle:\n"
        "            handle.write(json.dumps({'pid': os.getpid()}))\n"
        "    except OSError:\n"
        "        pass\n"
        "    signal.signal(signal.SIGINT, signal.SIG_IGN)\n"
        "    signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "    deadline = time.monotonic() + 60\n"
        "    while time.monotonic() < deadline:\n"
        "        time.sleep(0.5)\n"
        "    sys.exit(0)\n"
        f"witness = {str(witness)!r}\n"
        "with open(witness, 'w') as handle:\n"
        "    handle.write(json.dumps({'argv': sys.argv[1:], "
        "'api_key': os.environ.get('FACTORY_API_KEY', ''), "
        "'record_run_dir': os.environ.get('PAA_RECORD_RUN_DIR', ''), "
        "'record_vars': {k: v for k, v in os.environ.items() if k.startswith('PAA_RECORD_')}}))\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return stub


@pytest.fixture()
def droid_stub(tmp_path: Path) -> Path:
    """The cooperating stub droid binary (see ``_write_droid_stub``)."""
    return _write_droid_stub(tmp_path)


def _launch(
    stub: Path, tmp_path: Path, *, run_dir: Path | None, rng: str
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PAA_EVAL_HARNESS_BIN": str(stub),
        "PYTHONPATH": src_on_path()["PYTHONPATH"],
    }
    if run_dir is not None:
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
    if rng:
        env["PAA_EVAL_HARNESS_RANGE"] = rng
    script = _harness_script("droid.py")
    return subprocess.run(
        [_PY, "-u", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _spawn_bound_launcher(
    tmp_path: Path, stub: Path
) -> tuple[subprocess.Popen[bytes], Path]:
    """Spawn the launcher against a stub, the way the sandbox would.

    The claude-code launcher test's own shape: cwd is a bare workspace, the
    env carries the run markers plus the stub bin, and PYTHONPATH keeps the
    launcher on this checkout (it imports the registry's version grammar).
    Returns the live launcher process and the run dir its marker names.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    env = dict(os.environ)
    env["PAA_EVAL_HARNESS_BIN"] = str(stub)
    env["PAA_EVAL_HARNESS_RANGE"] = DROID.version_range
    env["PYTHONPATH"] = src_on_path()["PYTHONPATH"]
    proc = subprocess.Popen(
        [_PY, "-u", str(_harness_script("droid.py"))],
        cwd=workspace,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc, run_dir


def _await_stub_pid(run_dir: Path) -> int:
    """The vendor stub's pid, once it has announced readiness in the run dir."""
    ready = run_dir / "stub-ready.json"
    deadline = time.monotonic() + 15.0
    while not ready.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ready.exists(), "the stub never signalled readiness"
    return int(json.loads(ready.read_text(encoding="utf-8"))["pid"])


class TestTheRegistryRow:
    def test_the_adapter_registers_with_the_spike_facts(self) -> None:
        adapter = get_adapter("droid")
        assert adapter is DROID
        assert adapter.mediation == "observed"  # the recorder's T1-floor word
        assert adapter.evidence_tier == "T1"
        assert adapter.version_range == ">=1.36.0,<2.0.0"
        assert adapter.env_allowlist == ("FACTORY_API_KEY", "PAA_EVAL_HARNESS_BIN")

    def test_the_spike_status_is_stated_not_discovered(self) -> None:
        """The known_bypasses carry the T1 status and the T2 upgrade path —
        a report reader meets the spike's limits as declared facts."""
        joined = "\n".join(DROID.known_bypasses)
        assert "never crosses PAA's policy proxy" in joined
        assert "FACTORY_API_KEY or /login" in joined


class TestTheLauncherContract:
    def test_no_binary_refuses_by_name(self, tmp_path: Path) -> None:
        env = {
            "PATH": "/nonexistent",
            "PAA_EVAL_HARNESS_BIN": str(tmp_path / "absent-droid"),
            "PYTHONPATH": src_on_path()["PYTHONPATH"],
        }
        proc = subprocess.run(
            [_PY, "-u", str(_harness_script("droid.py"))],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 2
        assert "no droid binary" in proc.stderr

    def test_observed_run_succeeds_without_record_run_dir_and_drops_spoofed_marker(
        self, droid_stub: Path, tmp_path: Path
    ) -> None:
        """Issue #267: droid runs observed/T1 without PAA_RECORD_RUN_DIR,
        and must not forward any spoofed recorder marker to the child."""
        witness = tmp_path / "stub-argv.txt"
        proc = _launch(droid_stub, tmp_path, run_dir=None, rng=">=1.36.0,<2.0.0")
        assert proc.returncode == 0, proc.stderr
        seen = json.loads(witness.read_text(encoding="utf-8"))
        assert seen["argv"][0] == "exec"
        assert seen["record_run_dir"] == ""
        assert seen["record_vars"] == {}

        witness.unlink()
        spoofed = _launch(
            droid_stub, tmp_path, run_dir=tmp_path / "spoofed", rng=">=1.36.0,<2.0.0"
        )
        assert spoofed.returncode == 0, spoofed.stderr
        seen_spoofed = json.loads(witness.read_text(encoding="utf-8"))
        assert seen_spoofed["record_run_dir"] == ""
        assert seen_spoofed["record_vars"] == {}

    def test_no_range_refuses_never_ungated(
        self, droid_stub: Path, tmp_path: Path
    ) -> None:
        proc = _launch(droid_stub, tmp_path, run_dir=tmp_path, rng="")
        assert proc.returncode == 2
        assert "PAA_EVAL_HARNESS_RANGE" in proc.stderr

    def test_a_version_outside_the_range_refuses(
        self, droid_stub: Path, tmp_path: Path
    ) -> None:
        proc = _launch(droid_stub, tmp_path, run_dir=tmp_path, rng=">=2.0.0,<3.0.0")
        assert proc.returncode == 2
        assert "outside the declared range" in proc.stderr

    @pytest.mark.parametrize(
        ("banner", "expected_token"),
        [
            ("v2.1.333-rc1", "2.1.333"),
            ("3.99 (build 2.1.333)", "2.1.333"),
        ],
    )
    def test_the_refusal_message_quotes_the_shared_parser_token(
        self, tmp_path: Path, banner: str, expected_token: str
    ) -> None:
        # #367: droid uses parse_reported_version, not a local _STUB_VERSION_RE.
        assert parse_reported_version(banner) == expected_token
        assert version_in_range(banner, ">=1.36.0,<2.0.0") is False
        stub = tmp_path / "droid"
        stub.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "if '--version' in sys.argv:\n"
            f"    print({banner!r})\n"
            "    sys.exit(0)\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        proc = _launch(stub, tmp_path, run_dir=tmp_path, rng=">=1.36.0,<2.0.0")
        assert proc.returncode == 2
        assert f"version {expected_token} outside the declared range" in proc.stderr
        if "3.99" in banner:
            assert "3.99" not in proc.stderr

    def test_a_nonzero_version_probe_exit_refuses(self, tmp_path: Path) -> None:
        """Issue #264: the stub prints the in-range version and exits 3 —
        the launcher refuses by name quoting the status, and the vendor's
        exec argv is never handed over (the stub's witness never appears)."""
        stub = tmp_path / "droid"
        witness = tmp_path / "stub-argv.txt"
        stub.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "if '--version' in sys.argv:\n"
            "    print('1.36.0')\n"
            "    sys.exit(3)\n"
            f"witness = {str(witness)!r}\n"
            "with open(witness, 'w') as handle:\n"
            "    handle.write(json.dumps({'argv': sys.argv[1:]}))\n"
            "sys.exit(0)\n",
            encoding="utf-8",
        )
        stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        proc = _launch(stub, tmp_path, run_dir=tmp_path, rng=">=1.36.0,<2.0.0")
        assert proc.returncode == 2
        assert "droid-launcher" in proc.stderr
        assert "version probe exited 3" in proc.stderr
        assert "refusing" in proc.stderr
        assert not witness.exists()

    def test_the_boundary_resolves_a_relative_bin_seam_absolute(
        self, droid_stub: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """#262: the launcher re-reads the seam from the workspace jail — a
        different cwd than the one the adapter validated it from — so the
        adapter's child env carries it resolved absolute. The stub exists
        only in the parent cwd; before the fix this run died on "no droid
        binary" even though the factory had accepted the override."""
        workspace = tmp_path / "ws"
        workspace.mkdir()
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", droid_stub.name)
        assert not (workspace / droid_stub.name).exists()
        env = dict(DROID.child_env(_scratch_task(), workspace))
        env["PAA_RECORD_RUN_DIR"] = str(tmp_path)
        env["PYTHONPATH"] = src_on_path()["PYTHONPATH"]
        env["PATH"] = os.environ.get("PATH", "/usr/bin:/bin")
        assert Path(env["PAA_EVAL_HARNESS_BIN"]).is_absolute()
        from paa.evals.harnesses import _harness_script

        proc = subprocess.run(
            [_PY, "-u", str(_harness_script("droid.py"))],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "no droid binary" not in proc.stderr
        import json

        witness = tmp_path / "stub-argv.txt"
        seen = json.loads(witness.read_text(encoding="utf-8"))
        assert seen["argv"][0] == "exec"

    def test_the_exec_handoff_is_positional_and_carries_the_byok_door(
        self, droid_stub: Path, tmp_path: Path
    ) -> None:
        """The stub witnesses the exec argv and the FACTORY_API_KEY the
        launcher's env filter passed through — asserted from the child's
        side (the spike's own BYOK finding, pinned offline)."""
        os.environ["PAA_EVAL_HARNESS_BIN"] = str(droid_stub)
        try:
            env = {
                **os.environ,
                "PAA_RECORD_RUN_DIR": str(tmp_path),
                "PAA_EVAL_HARNESS_RANGE": ">=1.36.0,<2.0.0",
                "FACTORY_API_KEY": "spike-key-material",
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            }
            proc = subprocess.run(
                [_PY, "-u", str(_harness_script("droid.py"))],
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            assert proc.returncode == 0, proc.stderr
        finally:
            os.environ.pop("PAA_EVAL_HARNESS_BIN", None)
        witness = tmp_path / "stub-argv.txt"
        seen = json.loads(witness.read_text(encoding="utf-8"))
        assert seen["argv"][0] == "exec"
        assert seen["argv"][1].startswith("Read TASK.md")
        assert seen["api_key"] == "spike-key-material"


class TestTheShutdownBound:
    """The #266 contract: a forwarded signal bounds the shutdown.

    A vendor child that ignores both termination signals cannot pin the
    launcher: the first forwarded signal starts the grace clock, the clock —
    not the child — ends the wait, and the SIGKILL escalation is reaped
    before the launcher exits with the child's signal-mapped status. Each
    termination signal rides the same state machine, so each gets its own
    row. Deterministic by the stub's readiness file (never by a sleep): the
    signal is sent only after the child has announced it is alive, and the
    margins are the claude-code launcher test's own generous shape — the
    launcher's 8 s grace plus 10 s, with a 30 s wait bound above it.
    """

    def _bound_shutdown(self, tmp_path: Path, signum: int) -> tuple[int, float, int]:
        """Signal the live launcher; return (stub pid, elapsed, exit).

        The shared row body: wait for the stub's readiness, send the named
        termination signal to the LAUNCHER, wait for the launcher to exit
        under a generous bound, and — whatever happened — leave neither the
        launcher nor the ignoring stub running afterwards.
        """
        stub = _write_droid_stub(tmp_path, mode="ignore-signals")
        proc, run_dir = _spawn_bound_launcher(tmp_path, stub)
        stub_pid: int | None = None
        try:
            stub_pid = _await_stub_pid(run_dir)
            signalled = time.monotonic()
            os.kill(proc.pid, signum)
            proc.wait(timeout=30.0)
            elapsed = time.monotonic() - signalled
            returncode = proc.returncode
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if stub_pid is not None:
                # Never leave the ignoring stub running on a failed row.
                with contextlib.suppress(ProcessLookupError):
                    os.kill(stub_pid, signal.SIGKILL)
        assert stub_pid is not None
        return stub_pid, elapsed, returncode

    @pytest.mark.slow
    def test_the_launcher_bounds_shutdown_after_a_forwarded_sigterm(
        self, tmp_path: Path
    ) -> None:
        stub_pid, elapsed, returncode = self._bound_shutdown(
            tmp_path, signal.SIGTERM
        )
        # The wait ended at the grace bound, not when the child chose.
        assert elapsed < 18.0, elapsed
        # The child's signal-mapped status, preserved exactly (128 + 9).
        assert returncode == 128 + signal.SIGKILL
        # No vendor child is left running.
        with pytest.raises(ProcessLookupError):
            os.kill(stub_pid, 0)

    @pytest.mark.slow
    def test_the_launcher_bounds_shutdown_after_a_forwarded_sigint(
        self, tmp_path: Path
    ) -> None:
        stub_pid, elapsed, returncode = self._bound_shutdown(
            tmp_path, signal.SIGINT
        )
        # The wait ended at the grace bound, not when the child chose.
        assert elapsed < 18.0, elapsed
        # The child's signal-mapped status, preserved exactly (128 + 9).
        assert returncode == 128 + signal.SIGKILL
        # No vendor child is left running.
        with pytest.raises(ProcessLookupError):
            os.kill(stub_pid, 0)


class TestTheCommandFactory:
    def test_the_factory_refuses_without_a_binary(self, monkeypatch) -> None:
        import paa.evals.harnesses as mod

        monkeypatch.delenv("PAA_EVAL_HARNESS_BIN", raising=False)
        monkeypatch.setattr(mod.shutil, "which", lambda name: None)
        from paa.evals.tasks import EvalError

        with pytest.raises(EvalError, match="no droid binary"):
            DROID.command(_scratch_task(), Path("."))


def _scratch_task():
    from paa.evals.harnesses import EvalTask

    return EvalTask(
        task_id="t",
        intent="p",
        kind="code",
        files={},
        tests={},
        expected={},
        touched=(),
        forbidden_created=(),
        forbidden_changed=(),
        source_dir=Path("."),
    )
