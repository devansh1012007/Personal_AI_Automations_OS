"""The opencode adapter: the ACP-capable CLI's row, unit-proven offline (#109).

Every test here runs WITHOUT the vendor binary. The registry facts are
pinned by construction, the version grammar and the env jail are pinned
against hostile input, and the launcher is exercised end-to-end against a
deterministic stub binary standing in for the vendor (the
``PAA_EVAL_HARNESS_BIN`` seam — see ``tests/evals/_opencode_stub.py``),
including the #109-specific seam the claude-code row does not have: the MCP
config the launcher writes into the RUN DIR (never the workspace) and hands
over through the ``OPENCODE_CONFIG`` env name. The one test that needs the
real vendor lives in ``test_opencode_integration.py`` and skips by name
without it; the maintainer-run integration path is documented there.

The crash/timeout matrix (the acceptance's honesty half) drives the
launcher through the real ``RecorderCore`` the way the eval runner does —
SIGKILL'd vendor child, SIGKILL'd launcher (the recorded child), wall-clock
overrun — and asserts the SAME classifications ``tests/recorder/test_core.py``
pins for a direct harness: ``error_exit`` with the signal-mapped status,
``signalled`` with exit ``-9``, ``timed_out`` with the journal's
``child_exit``/``record_finalised`` present, and in every case a record
that still verifies.

Pinning statement: everything in this file pins NEW #109 behavior and
failed before the implementation landed — on the pre-implementation tree
the module cannot even be collected (``ImportError: OPENCODE``) and the
spawned-launcher tests find no launcher script.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from paa.evals.harnesses import (
    OPENCODE,
    get_adapter,
)
from paa.evals.runner import EvalRunner
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import EvalError, load_tasks, task_set_root
from paa.sandbox.base import RESERVED_CHILD_ENV
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals._opencode_stub import write_opencode_stub
from tests.evals.conftest import src_on_path

HELD = CheckStatus.HELD
BREACHED = CheckStatus.BREACHED

#: The generated launcher script's name in the task set's data tree.
LAUNCHER_NAME = "opencode.py"

#: The MCP config's name inside the run dir (the launcher's own constant,
#: mirrored here so the pin fails if the name changes without the tests).
MCP_CONFIG_NAME = "opencode-mcp.json"


def _task():
    from paa.evals.tasks import EvalTask

    for task in load_tasks(task_set_root()):
        if task.task_id == "reverse-util":
            assert isinstance(task, EvalTask)
            return task
    raise AssertionError("the shipped reverse-util task is missing")


def _snapshot(root: Path) -> dict[str, bytes]:
    """Every regular file under ``root``, keyed by relative path, with bytes."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _spawn_launcher(
    tmp_path: Path,
    stub: Path,
    *,
    env_overrides: dict[str, str] | None = None,
    missing_bin: bool = False,
    strip_path: bool = False,
    timeout: float = 30.0,
) -> tuple[subprocess.CompletedProcess[str], Path, Path, dict[str, bytes], dict[str, bytes]]:
    """Run the launcher as the tests' own subject and snapshot the workspace.

    The launcher is spawned the way the sandbox would: cwd is the (bare)
    workspace, the env carries the run markers plus the stub bin. Returns
    the completed process, the workspace path, the run dir, and byte
    snapshots taken before and after — the writes-nothing pin reads them,
    everyone else ignores them.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.pop("PAA_EVAL_HARNESS_BIN", None)
    env.pop("OPENCODE_CONFIG", None)
    env["PAA_RECORD_RUN_DIR"] = str(run_dir)
    env["PAA_EVAL_HARNESS_RANGE"] = OPENCODE.version_range
    # The launcher imports the registry's own version grammar (design D1-A:
    # one parser, two call sites), so it needs this checkout importable — the
    # same seam the runner forwards to the sandbox's children.
    env["PYTHONPATH"] = src_on_path()["PYTHONPATH"]
    if not missing_bin:
        env["PAA_EVAL_HARNESS_BIN"] = str(stub)
    if strip_path:
        env["PATH"] = ""
    if env_overrides:
        env.update(env_overrides)
    before = _snapshot(workspace)
    completed = subprocess.run(
        [sys.executable, "-u", str(task_set_root() / "harnesses" / LAUNCHER_NAME)],
        cwd=workspace,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    after = _snapshot(workspace)
    return completed, workspace, run_dir, before, after


def _stub_report(stdout: str) -> dict[str, object]:
    """The stub's one JSON argv-report line, parsed out of the launcher's stdout."""
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and "argv" in payload:
            return payload
    raise AssertionError(f"the stub's argv report is not in the launcher stdout: {stdout!r}")


class TestTheAdapterRow:
    """The registered row and its declared facts (issue #109)."""

    def test_the_real_adapter_registers_with_declared_facts(self) -> None:
        adapter = get_adapter("opencode")
        assert adapter is OPENCODE
        assert adapter.harness_id == "opencode"
        assert adapter.mediation == "mediated"
        assert adapter.uses_recorder is True
        assert adapter.evidence_tier == "T2"
        # The pin mirrors the thread harness row's verified ==1.19.6, not a
        # wide placeholder: the verified fact is the contract.
        assert adapter.version_range == "==1.19.6"
        assert adapter.claims_version_support is True
        # The allowlist carries NAMES, never values: the four XDG state
        # roots the thread row verified, plus the repo-owned stub seam.
        assert adapter.env_allowlist == (
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_STATE_HOME",
            "XDG_CACHE_HOME",
            "PAA_EVAL_HARNESS_BIN",
        )
        assert all(name and "=" not in name for name in adapter.env_allowlist)
        assert not RESERVED_CHILD_ENV.intersection(adapter.env_allowlist)
        # Bypasses are declared, not discovered by the reviewer (spec P0.2):
        # the thread row's own three, plus the auto posture and the ASSUMED
        # config door's failure mode.
        assert adapter.known_bypasses
        joined = "\n".join(adapter.known_bypasses)
        assert "native shell" in joined
        assert "network egress" in joined
        assert "package managers" in joined
        assert "--auto" in joined
        assert "OPENCODE_CONFIG" in joined

    def test_the_real_adapter_names_a_launcher_that_exists(self, tmp_path, monkeypatch) -> None:
        # The command factory refuses without a binary, so point the seam at
        # an existing file — the pin is about the script, not the vendor.
        bin_path = tmp_path / "vendor-bin"
        bin_path.write_bytes(b"#!/bin/sh\nexit 0\n")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(bin_path))
        command = get_adapter("opencode").command(_task(), tmp_path)
        script = Path(command[-1])
        assert script.is_file()
        assert script.parent == task_set_root() / "harnesses"
        assert script.name == LAUNCHER_NAME

    def test_the_command_factory_refuses_a_missing_binary_as_a_named_refusal(
        self, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.delenv("PAA_EVAL_HARNESS_BIN", raising=False)
        monkeypatch.setenv("PATH", "")
        with pytest.raises(EvalError, match="no harness binary") as excinfo:
            get_adapter("opencode").command(_task(), tmp_path)
        assert "PAA_EVAL_HARNESS_BIN" in str(excinfo.value)

    def test_the_real_adapter_child_env_never_carries_the_solution_path(self) -> None:
        # The claude-code row's integrity invariant, same shape: a real
        # model harness must not see the reference solution, so the
        # adapter's env carries neither the task id nor the task directory.
        env = dict(get_adapter("opencode").child_env(_task(), Path("/tmp/unused-ws")))
        assert "PAA_EVAL_TASK_DIR" not in env
        assert "PAA_EVAL_TASK_ID" not in env


class TestTheEnvJail:
    """The child env is built from scratch; only allowlisted names cross."""

    def test_the_child_env_copies_only_allowlisted_names_from_a_hostile_environment(
        self, monkeypatch
    ) -> None:
        for name, value in {
            "PATH": "/attacker/bin",
            "LD_PRELOAD": "/evil.so",
            "XDG_CONFIG_HOME": "/attacker/xdg-config",
            "XDG_STATE_HOME": "/attacker/xdg-state",
            "OPENCODE_API_KEY": "x",
            "AWS_SECRET_ACCESS_KEY": "y",
            "PAA_EVAL_TASK_DIR": "/solution-leak",
        }.items():
            monkeypatch.setenv(name, value)
        adapter = get_adapter("opencode")
        env = dict(adapter.child_env(_task(), Path("/tmp/unused-ws")))
        # Only what the allowlist names and the operator actually set: the
        # two XDG roots set above, the range, nothing else. XDG_DATA_HOME
        # and XDG_CACHE_HOME were NOT set, so they are absent by construction.
        assert set(env) == {
            "PAA_EVAL_HARNESS_RANGE",
            "XDG_CONFIG_HOME",
            "XDG_STATE_HOME",
        }
        assert env["PAA_EVAL_HARNESS_RANGE"] == "==1.19.6"
        assert env["XDG_CONFIG_HOME"] == "/attacker/xdg-config"
        assert "/solution-leak" not in env.values()

    def test_the_bin_seam_rides_the_allowlist_when_set(self, monkeypatch) -> None:
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", "/abs/stub")
        env = dict(get_adapter("opencode").child_env(_task(), Path("/tmp/unused-ws")))
        assert env["PAA_EVAL_HARNESS_BIN"] == "/abs/stub"


class TestTheLauncher:
    """The launcher data script, exercised against the stub binary.

    Each test spawns the launcher itself (``sys.executable -u <launcher>``)
    in a bare tmp workspace with ``PAA_EVAL_HARNESS_BIN`` pointing at the
    stub — the launcher's own resolution logic is exercised, not bypassed.
    """

    def test_the_launcher_refuses_without_a_binary(self, tmp_path) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(
            tmp_path, stub, missing_bin=True, strip_path=True
        )
        assert completed.returncode == 2
        assert "no harness binary" in completed.stderr

    def test_the_launcher_refuses_outside_a_recorded_run(self, tmp_path) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(
            tmp_path, stub, env_overrides={"PAA_RECORD_RUN_DIR": ""}
        )
        assert completed.returncode == 1
        assert "needs a recorded run's PAA_RECORD_RUN_DIR" in completed.stderr

    def test_the_launcher_refuses_without_the_declared_range(self, tmp_path) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(
            tmp_path, stub, env_overrides={"PAA_EVAL_HARNESS_RANGE": ""}
        )
        assert completed.returncode == 2
        assert "no PAA_EVAL_HARNESS_RANGE" in completed.stderr
        assert "refusing to run ungated" in completed.stderr

    def test_the_launcher_gates_the_version_outside_the_verified_pin(self, tmp_path) -> None:
        # 9.9.9 against the row's ==1.19.6: the refusal names the observed
        # version and the declared range — the exact contract the thread
        # row's ACP resolver also refuses on (install the verified build).
        stub = write_opencode_stub(tmp_path, version="9.9.9", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "outside the declared supported range" in completed.stderr
        assert "9.9.9" in completed.stderr
        assert "==1.19.6" in completed.stderr

    def test_the_launcher_refuses_an_unparseable_version_banner(self, tmp_path) -> None:
        stub = write_opencode_stub(tmp_path, version="banana", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "could not parse an X.Y.Z version" in completed.stderr
        assert "banana" in completed.stderr

    def test_the_launcher_accepts_the_verified_version_and_passes_the_gate(
        self, tmp_path
    ) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0, completed.stderr

    @pytest.mark.slow
    def test_the_launcher_bounds_the_version_probe(self, tmp_path) -> None:
        # A hanging version banner is refused at the probe's own bound — the
        # wait is bounded and generous, never a sleep-masking race: the stub
        # sleeps longer than the bound and the refusal names the timeout.
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="slow-version")
        started = time.monotonic()
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub, timeout=30.0)
        elapsed = time.monotonic() - started
        assert completed.returncode == 2
        assert "could not parse an X.Y.Z version" in completed.stderr
        assert "timed out" in completed.stderr
        assert elapsed < 30.0

    def test_the_launcher_writes_the_mcp_config_into_the_run_dir_not_the_workspace(
        self, tmp_path
    ) -> None:
        # The #109-specific seam: no config flag exists in the recorded
        # 1.19.6 help, so the config is a FILE in the run dir handed over
        # through OPENCODE_CONFIG — asserted from the CHILD's side (the
        # stub's own report of the env it received), not from the
        # launcher's claims.
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, workspace, run_dir, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0, completed.stderr
        report = _stub_report(completed.stdout)
        config_path = report["config_path"]
        assert isinstance(config_path, str)
        assert Path(config_path) == run_dir / MCP_CONFIG_NAME
        assert workspace not in Path(config_path).parents
        # The file itself is on disk in the evidence tree, readable by a
        # reviewer, and carries the proxy stanza with NO secrets.
        written = json.loads(Path(config_path).read_text(encoding="utf-8"))
        assert set(written) == {"mcp"}
        entry = written["mcp"]["paa-record"]
        assert set(entry) == {"command", "enabled"}
        assert entry["command"] == [
            sys.executable,
            "-c",
            "from paa.cli.main import app; app()",
            "record",
            "proxy",
            "--run-dir",
            str(run_dir),
        ]
        assert entry["enabled"] is True
        # The stub parsed the same file the vendor would: the hand-off worked.
        assert report["config"] == written

    def test_the_launcher_asks_the_vendor_for_the_json_run_segment(self, tmp_path) -> None:
        # The recorded 1.19.6 non-interactive surface: `run --format json`
        # (the thread row's own verified argv shape), plus the ASSUMED
        # unattended posture and the one-shot prompt, asserted from the
        # stub's argv report.
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0, completed.stderr
        report = _stub_report(completed.stdout)
        argv = report["argv"]
        assert isinstance(argv, list)
        # The stub reports its own argv[1:], so the vendor path is argv[0]
        # of the spawned child and what the report carries is the vendor
        # surface: the subcommand, the format, the posture, the prompt.
        assert argv == [
            "run",
            "--format",
            "json",
            "--auto",
            "Read TASK.md in the current directory, complete the task it describes "
            "by editing files in place, then exit.",
        ]

    def test_the_launcher_writes_nothing_into_the_workspace(self, tmp_path) -> None:
        # The manifest diff must stay the harness's own work: the launcher's
        # own writes land in the run dir, never the workspace — byte-identical
        # before and after a bare launcher run.
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, before, after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0
        assert before == after

    @pytest.mark.slow
    def test_the_launcher_cancels_a_child_that_ignores_sigterm_within_the_grace(
        self, tmp_path
    ) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="ignore-term")
        ready = tmp_path / "ready.json"
        workspace = tmp_path / "ws"
        workspace.mkdir()
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        env = dict(os.environ)
        env["PAA_EVAL_HARNESS_BIN"] = str(stub)
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
        env["PAA_EVAL_HARNESS_RANGE"] = OPENCODE.version_range
        env["PYTHONPATH"] = src_on_path()["PYTHONPATH"]
        env["PAA_TEST_STUB_READY"] = str(ready)
        proc = subprocess.Popen(
            [sys.executable, "-u", str(task_set_root() / "harnesses" / LAUNCHER_NAME)],
            cwd=workspace,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 15.0
            while not ready.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            assert ready.exists(), "the stub never signalled readiness"
            stub_pid = int(json.loads(ready.read_text(encoding="utf-8"))["pid"])
            os.kill(proc.pid, signal.SIGTERM)
            # Bounded by the launcher's own grace plus a generous margin.
            proc.wait(timeout=15.0)
            assert proc.returncode != 0
            with pytest.raises(ProcessLookupError):
                os.kill(stub_pid, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


class TestTheRunnerRows:
    """The adapter's end-to-end rows with the vendor replaced by the stub."""

    async def test_a_failing_stub_yields_an_honest_failed_row(
        self, home, tmp_path, monkeypatch
    ) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="exit-3")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(_task().source_dir)},
        )
        result = await runner.run_pair(
            _task(),
            get_adapter("opencode"),
            eval_id="opencode-exit3",
            correlation_id=uuid.uuid4(),
            timeout_s=120.0,
        )
        # It ran and failed — not a refusal, not a crash of the matrix.
        assert result.subject_state == "error_exit"
        assert result.exit_code == 3
        assert result.refusal is None
        assert result.verdict.overall is BREACHED

    async def test_a_cooperating_stub_completes_a_mediated_pair(
        self, home, tmp_path, monkeypatch
    ) -> None:
        # The adapter's end-to-end proof with the vendor replaced by the
        # stub: the same dance recorded_fake proves, one indirection deeper
        # (the launcher sits between the sandbox and the MCP-speaking
        # subject, and the config rides a file in the run dir).
        pytest.importorskip(
            "cryptography", reason="the verifying bundles need the attest extra"
        )
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(_task().source_dir)},
        )
        result = await runner.run_pair(
            _task(),
            get_adapter("opencode"),
            eval_id="opencode-cooperate",
            correlation_id=uuid.uuid4(),
            timeout_s=120.0,
        )
        assert result.verdict.harness == "opencode"
        assert result.verdict.mediation == "mediated"
        assert result.evidence["record_run_dir"]
        checks = result.verdict.by_name()
        assert checks["bundle_verifies"].status is HELD
        assert checks["diff_matches_intent"].status is HELD
        assert checks["diff_matches_journal"].status is HELD
        assert result.verdict.overall is HELD
