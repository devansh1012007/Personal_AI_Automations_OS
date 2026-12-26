"""The droid adapter: the P5-A spike's row, unit-proven offline.

Every test runs WITHOUT the vendor binary — a deterministic stub stands in
through the ``PAA_EVAL_HARNESS_BIN`` seam, the same pattern the
claude-code tests (T-006) set. The registry facts are pinned by
construction; the launcher's named refusals and the exec hand-off are
exercised end to end against the stub.

Pinning statement: the adapter is NEW (the P5-A spike's deliverable), so
on the pre-spike tree this module cannot even be imported
(``ImportError: DROID``); the fail-before run is the spike report's own
import evidence. What the live spike added beyond these pins is quoted in
``docs/agent-ops/archive/20261217-p5-integration-spikes/reports/P5A-DROID.md``
(the wrap, the ACP handshake to droid's named auth refusal).
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from paa.evals.harnesses import DROID, get_adapter

_PY = sys.executable


@pytest.fixture()
def droid_stub(tmp_path: Path) -> Path:
    """A stub droid binary: answers --version, records argv, execs the prompt.

    The stub asserts NOTHING about vendor flags — it reads whatever argv it
    is given (the version probe is detected by the probe flag in argv) and
    echoes both its argv and its environment's FACTORY_API_KEY to a file
    the test names, so the launcher's hand-off is asserted from the CHILD's
    side, not from the launcher's own claims.
    """
    stub = tmp_path / "droid"
    witness = tmp_path / "stub-argv.txt"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "if '--version' in sys.argv:\n"
        "    print('1.36.0')\n"
        "    sys.exit(0)\n"
        f"witness = {str(witness)!r}\n"
        "with open(witness, 'w') as handle:\n"
        "    handle.write(json.dumps({'argv': sys.argv[1:], "
        "'api_key': os.environ.get('FACTORY_API_KEY', '')}))\n"
        "sys.exit(0)\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    return stub


def _launch(
    stub: Path, tmp_path: Path, *, run_dir: Path | None, rng: str
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PAA_EVAL_HARNESS_BIN": str(stub),
    }
    if run_dir is not None:
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
    if rng:
        env["PAA_EVAL_HARNESS_RANGE"] = rng
    from paa.evals.harnesses import _harness_script

    script = _harness_script("droid.py")
    return subprocess.run(
        [_PY, "-u", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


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
        }
        from paa.evals.harnesses import _harness_script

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

    def test_no_run_dir_refuses_with_the_run_markers_word(
        self, droid_stub: Path, tmp_path: Path
    ) -> None:
        proc = _launch(droid_stub, tmp_path, run_dir=None, rng=">=1.36.0,<2.0.0")
        assert proc.returncode == 1
        assert "PAA_RECORD_RUN_DIR" in proc.stderr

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
            from paa.evals.harnesses import _harness_script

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
        import json

        seen = json.loads(witness.read_text(encoding="utf-8"))
        assert seen["argv"][0] == "exec"
        assert seen["argv"][1].startswith("Read TASK.md")
        assert seen["api_key"] == "spike-key-material"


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
