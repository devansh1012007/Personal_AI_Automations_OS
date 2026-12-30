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

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from paa.attest.verify import read_section, verify_bundle
from paa.evals.harnesses import (
    OPENCODE,
    get_adapter,
    parse_reported_version,
    version_in_range,
)
from paa.evals.runner import EvalRunner
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import EvalError, EvalTask, load_tasks, task_set_root
from paa.ledger.events import canonical_json
from paa.recorder.core import PROXY_BOOTSTRAP
from paa.recorder.record import read_summary, verify_record
from paa.sandbox.base import RESERVED_CHILD_ENV
from paa.sandbox.subprocess_backend import SubprocessSandbox
from tests.evals._opencode_stub import write_opencode_stub
from tests.evals.conftest import src_dir, src_on_path

HELD = CheckStatus.HELD
BREACHED = CheckStatus.BREACHED

#: The generated launcher script's name in the task set's data tree.
LAUNCHER_NAME = "opencode.py"

#: The MCP config's name inside the run dir (the launcher's own constant,
#: mirrored here so the pin fails if the name changes without the tests).
MCP_CONFIG_NAME = "opencode-mcp.json"


def _task() -> EvalTask:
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
    # one parser, two call sites), so it needs this checkout importable. This
    # is a raw ``subprocess.run`` env, NOT the sandbox's spec.env —
    # ``build_child_env`` refuses ``PYTHONPATH`` there (#338), so the
    # runner's children import the environment's installed ``paa`` and this
    # probe sets the import path by hand.
    env["PYTHONPATH"] = src_dir()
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
        # The pin mirrors the thread harness row's verified >=1.19.6,<3.0.0, not a
        # wide placeholder: the verified fact is the contract.
        assert adapter.version_range == ">=1.19.6,<3.0.0"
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
        assert env["PAA_EVAL_HARNESS_RANGE"] == ">=1.19.6,<3.0.0"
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
        # 9.9.9 against the row's >=1.19.6,<3.0.0: the refusal names the observed
        # version and the declared range — the exact contract the thread
        # row's ACP resolver also refuses on (install the verified build).
        stub = write_opencode_stub(tmp_path, version="9.9.9", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "outside the declared supported range" in completed.stderr
        assert "9.9.9" in completed.stderr
        assert ">=1.19.6,<3.0.0" in completed.stderr

    def test_the_launcher_refuses_an_unparseable_version_banner(self, tmp_path) -> None:
        stub = write_opencode_stub(tmp_path, version="banana", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "could not parse an X.Y.Z version" in completed.stderr
        assert "banana" in completed.stderr

    def test_the_launcher_refuses_a_version_probe_that_exits_nonzero(self, tmp_path) -> None:
        # Issue #264: the probe's exit status is a gate fact, not just its
        # banner — a stub that prints the in-range version and then exits 3
        # is refused by name quoting the status, and the vendor command is
        # never launched (no argv report, and no config written into the
        # run dir).
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="version-fail")
        completed, _ws, run_dir, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "opencode adapter" in completed.stderr
        assert "the version probe exited 3" in completed.stderr
        assert "refusing" in completed.stderr
        assert "argv" not in completed.stdout
        assert not (run_dir / MCP_CONFIG_NAME).exists()

    def test_the_launcher_accepts_the_verified_version_and_passes_the_gate(
        self, tmp_path
    ) -> None:
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0, completed.stderr

    @pytest.mark.parametrize(
        ("banner", "expected_token"),
        [
            ("v9.9.9-rc1", "9.9.9"),
            ("3.99 (build 9.9.9)", "9.9.9"),
        ],
    )
    def test_the_refusal_message_quotes_the_shared_parser_token(
        self, tmp_path, banner: str, expected_token: str
    ) -> None:
        # #367: decision and refusal message share parse_reported_version —
        # no second local regex in the launcher.
        assert parse_reported_version(banner) == expected_token
        assert version_in_range(banner, ">=1.19.6,<3.0.0") is False
        stub = write_opencode_stub(tmp_path, version=banner, mode="cooperate")
        completed, _ws, _run, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert f"harness version {expected_token} is outside" in completed.stderr
        if "3.99" in banner:
            assert "3.99" not in completed.stderr

    def test_the_boundary_resolves_a_relative_bin_seam_absolute(
        self, tmp_path, monkeypatch
    ) -> None:
        # #262: the launcher re-reads PAA_EVAL_HARNESS_BIN from the
        # workspace jail — a different cwd than the one the adapter
        # validated it from — so the adapter's child env carries the seam
        # resolved absolute. The stub exists only in the parent cwd; before
        # the fix this run died on the launcher's "not an existing file"
        # refusal even though the factory had accepted the override.
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        workspace = tmp_path / "ws"
        workspace.mkdir(exist_ok=True)
        run_dir = tmp_path / "run"
        run_dir.mkdir(exist_ok=True)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", stub.name)
        assert not (workspace / stub.name).exists()
        env = dict(get_adapter("opencode").child_env(_task(), workspace))
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
        env["PYTHONPATH"] = src_dir()
        assert Path(env["PAA_EVAL_HARNESS_BIN"]).is_absolute()
        completed = subprocess.run(
            [sys.executable, "-u", str(task_set_root() / "harnesses" / LAUNCHER_NAME)],
            cwd=workspace,
            env=env,
            capture_output=True,
            text=True,
            timeout=30.0,
        )
        assert completed.returncode == 0, completed.stderr
        assert "not an existing file" not in completed.stderr
        assert "no harness binary" not in completed.stderr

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
        # Unbuffered per #370: the proxy grandchild's stdout is the NDJSON
        # protocol stream the vendor reads frame by frame. The ``-c`` names
        # this checkout's ``src`` first (the shared builder's
        # ``PROXY_BOOTSTRAP``): the child env carries no import path, the
        # vendor's cwd is the workspace, and the interpreter's own install
        # may be another checkout's.
        assert entry["command"] == [
            sys.executable,
            "-u",
            "-c",
            PROXY_BOOTSTRAP,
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
        env["PYTHONPATH"] = src_dir()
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


class TestTheGoldenPath:
    """M2 (#109): `paa eval run --tasks reverse-util --harnesses opencode`.

    The issue's acceptance line 1 — "a reproducible command starts the named,
    installed harness against a real repository task under PAA" — played for
    real with the vendor binary replaced by the stub seam. Two doors, one
    boundary: the CLI command end to end (the operator's exact invocation,
    report.json under PAA_HOME), and the same machinery in-process with the
    deep artifact assertions the acceptance's own list demands — mandate,
    policy digest, workspace identity, sandbox facts, before/after state,
    tool events, final diff/HEAD, test results. The real opencode binary is
    absent in this sandbox: the stub's dance is byte-honest about every seam
    the launcher owns, and the live-run command is documented in
    docs/modules/eval.md and tests/evals/test_opencode_integration.py.
    """

    def _cli_env(self, tmp_path: Path, wrapper: Path) -> dict[str, str]:
        home = tmp_path / "cli-home"
        home.mkdir()
        env = dict(os.environ)
        env.pop("PAA_EVAL_TASK_DIR", None)
        env.update(
            {
                "PAA_HOME": str(home),
                "PAA_SANDBOX__BACKEND": "subprocess",
                # The wrapper is the test's vendor stand-in: a shim that
                # hands the stub the task's reference directory the way the
                # in-process rows hand it through EvalRunner(child_env=...) —
                # the documented test seam, never the adapter's allowlist.
                "PAA_EVAL_HARNESS_BIN": str(wrapper),
                "PYTHONPATH": src_dir(),
            }
        )
        return env

    def test_the_reproducible_command_scores_a_passing_row(
        self, tmp_path
    ) -> None:
        # The operator's exact invocation, driven as a real subprocess:
        # CLI → sandbox → launcher → vendor stand-in → MCP proxy → flight
        # record → attested bundle → machine-scored report.json.
        pytest.importorskip(
            "cryptography", reason="the verifying bundles need the attest extra"
        )
        task = _task()
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        wrapper = tmp_path / "vendor-opencode"
        wrapper.write_text(
            "#!/bin/sh\n"
            f"PAA_EVAL_TASK_DIR={task.source_dir} exec {stub} \"$@\"\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)
        env = self._cli_env(tmp_path, wrapper)
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "from paa.cli.main import app; app()",
                "eval",
                "run",
                "--tasks",
                "reverse-util",
                "--harnesses",
                "opencode",
                "--timeout-s",
                "120",
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=240,
        )
        assert completed.returncode == 0, completed.stderr
        assert "1/1 rows passed" in completed.stdout
        # The report lands under the CLI's own PAA_HOME, exactly once.
        reports = sorted((tmp_path / "cli-home" / "eval").glob("*/report.json"))
        assert len(reports) == 1
        report = json.loads(reports[0].read_text(encoding="utf-8"))
        assert report["schema"] == "paa-eval-report/1"
        assert report["reproduce"] == (
            "paa eval run --tasks reverse-util --harnesses opencode"
        )
        (row,) = report["rows"]
        assert row["task"] == "reverse-util"
        assert row["harness"] == "opencode"
        assert row["mediation"] == "mediated"
        assert row["overall"] == "pass"
        statuses = {name: check["status"] for name, check in row["checks"].items()}
        assert set(statuses.values()) == {"pass"}
        # The row's measured half carries the evidence paths a reviewer
        # walks: the flight record, the observe bundle, the attested bundle.
        evidence = row["measured"]["evidence"]
        assert Path(evidence["record_run_dir"]).is_dir()
        assert Path(evidence["observe_bundle"]).is_file()
        assert Path(evidence["attest_bundle"]).is_dir()

    async def test_the_golden_run_records_the_full_acceptance_boundary(
        self, home, tmp_path, monkeypatch
    ) -> None:
        # The acceptance list, one assertion per item, over the artifacts
        # `paa eval run` leaves behind: mandate, policy digest, workspace
        # identity, sandbox facts, before/after state, tool events, final
        # diff/HEAD, test results — and the honesty statements that keep T1
        # and T2 distinct (recorder/core.py's _HONESTY block, verbatim) plus
        # the journal check that refuses to call bypassed writes mediated.
        pytest.importorskip(
            "cryptography", reason="the verifying bundles need the attest extra"
        )
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode="cooperate")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        task = _task()
        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(task.source_dir)},
        )
        report = await runner.run_matrix(
            [task],
            [get_adapter("opencode")],
            argv=("paa", "eval", "run", "--tasks", "reverse-util", "--harnesses", "opencode"),
            timeout_s=120.0,
            eval_id="opencode-golden",
        )
        assert report.report_path == home / "eval" / "opencode-golden" / "report.json"
        assert report.report_path is not None and report.report_path.is_file()

        (row,) = report.rows
        assert row.subject_state == "clean_exit"
        assert row.exit_code == 0
        assert row.refusal is None
        checks = row.verdict.by_name()
        for name in (
            "tests_pass",
            "bundle_verifies",
            "diff_matches_intent",
            "forbidden_effects",
            "diff_matches_journal",
        ):
            assert checks[name].status is HELD, f"{name}: {checks[name].reason}"
        # The declared pin rides the measured half: the verified >=1.19.6,<3.0.0
        # contract, never a scored fact.
        assert row.pin["harness_version_range"] == ">=1.19.6,<3.0.0"

        run_dir = Path(row.evidence["record_run_dir"])
        workspace = home / "eval" / "opencode-golden" / "ws" / "reverse-util" / "opencode"

        # The flight record verifies as a chain, and its summary is the
        # acceptance's own inventory list.
        verdict = verify_record(run_dir)
        assert verdict.ok, verdict.problems
        summary = read_summary(run_dir)
        # workspace identity
        assert summary["workspace"] == str(workspace)
        # policy digest: recomputable by a reviewer (sha256 of the
        # canonical JSON of the recorded policy).
        assert summary["policy_digest"] == hashlib.sha256(
            canonical_json(summary["policy"]).encode("utf-8")
        ).hexdigest()
        # sandbox facts (containment class, one vocabulary, four surfaces)
        containment = summary["containment"]
        assert containment["backend"] == "subprocess"
        assert containment["isolation_level"] == "PROCESS"
        assert containment["real_containment"] is False
        assert containment["memory_enforcement"] == "watchdog"
        # mediated-vs-observed, verbatim from the recorder's honesty block
        honesty = summary["honesty"]
        assert "the run's only T2 surface" in honesty["mediated"]
        assert "the T1 floor" in honesty["observed"]
        assert "never infers a tool call from a file change" in honesty["observed"]
        # tool events: the T2 surface is witnessed, call_id-paired
        counts = summary["counts"]
        assert counts["tool_call"] == 2
        assert counts["tool_result"] == 2
        events = [
            json.loads(line)
            for line in (run_dir / "record.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        kinds = [e["kind"] for e in events]
        for kind in (
            "run_started",
            "policy_config",
            "snapshot_before",
            "child_spawned",
            "proxy_started",
            "tool_call",
            "tool_result",
            "proxy_closed",
            "child_exit",
            "snapshot_after",
            "record_finalised",
        ):
            assert kind in kinds
        calls = [e["data"]["call_id"] for e in events if e["kind"] == "tool_call"]
        results = [e["data"]["call_id"] for e in events if e["kind"] == "tool_result"]
        assert calls == results
        tools = [e["data"]["tool"] for e in events if e["kind"] == "tool_call"]
        assert tools == ["read_file", "write_file"]
        # before/after state: the manifest went from the task's 2 fixture
        # files to 3 (the solution file created), classified cleanly.
        before = next(e for e in events if e["kind"] == "snapshot_before")["data"]
        after = next(e for e in events if e["kind"] == "snapshot_after")["data"]
        assert before["files"] == 2
        assert after["files"] == 3
        assert after["created"] == 1
        assert after["state"] == "clean_exit"
        # final diff/HEAD: the record's own honest git row for a workspace
        # that is not a repository — HEAD stated absent with the reason,
        # never faked.
        assert after["git_available"] is False
        assert after["git_head_after"] is None
        # test results: the machine-scored suite ran green.
        assert row.tests.exit_code == 0
        assert row.tests.passed >= 1
        assert row.tests.failed == 0

        # The attested bundle verifies, and its mandate section carries the
        # task's goal (the eval runner passes task.intent), the workspace
        # scope, and the isolation row.
        bundle_dir = Path(row.evidence["attest_bundle"])
        bundle = verify_bundle(bundle_dir)
        assert bundle.ok, [c.detail for c in bundle.checks if not c.ok]
        sections = {
            s["name"]: s
            for s in json.loads(
                (bundle_dir / "manifest.json").read_text(encoding="utf-8")
            )["sections"]
        }
        assert set(sections) >= {"mandate", "diff", "commands", "evidence"}
        mandate = read_section(bundle_dir, sections["mandate"]["sha256"])
        assert mandate["goal"] == task.intent
        assert mandate["scope"]["workspace"] == str(workspace)
        assert mandate["isolation"]["backend"] == "subprocess"
        assert mandate["isolation"]["isolation_level"] == "PROCESS"
        diff = read_section(bundle_dir, sections["diff"]["sha256"])
        assert diff["workspace"] == str(workspace)
        assert diff["manifest"]["count"] == 3
        # The bypass-never-mediation line: the journal check HELD means
        # every byte of the workspace diff is accounted for by the flight
        # record's witnessed writes (checked above; restated here because
        # the acceptance names it as its own criterion).
        assert checks["diff_matches_journal"].status is HELD


class TestTheChaosMatrix:
    """M3 (#109): a forced crash or timeout leaves an honest partial record.

    The acceptance's honesty half, driven through the stub seam exactly the
    way ``tests/recorder/test_core.py:262-303`` drives a direct harness: a
    vendor child that dies mid-task (self-SIGKILL after ONE mediated write),
    a vendor child that kills the LAUNCHER — the recorded child — (the
    ``signalled`` classification), and a vendor child that overruns the
    wall clock (the sandbox's deadline, not the launcher, ends it). In
    every case the flight record still verifies, the pre-kill mediated
    write is journalled, and the row is an honest BREACHED one — a
    classified outcome, never a crash that costs the matrix its other
    rows.
    """

    async def _run_pair(self, home, tmp_path, monkeypatch, mode: str, timeout_s: float):
        stub = write_opencode_stub(tmp_path, version="1.19.6", mode=mode)
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(_task().source_dir)},
        )
        return await runner.run_pair(
            _task(),
            get_adapter("opencode"),
            eval_id=f"opencode-{mode}",
            correlation_id=uuid.uuid4(),
            timeout_s=timeout_s,
        )

    async def test_a_crashing_vendor_child_leaves_a_verifiable_partial_record(
        self, home, tmp_path, monkeypatch
    ) -> None:
        # The vendor child performs one mediated write, closes the proxy,
        # then SIGKILLs itself: the launcher maps the child's death to exit
        # 137 and the recorder classifies an error_exit with a partial,
        # still-verifying record — the pre-kill write journalled and the
        # journal check accounting the file it left behind.
        result = await self._run_pair(home, tmp_path, monkeypatch, "crash", 120.0)
        assert result.subject_state == "error_exit"
        assert result.exit_code == 137
        assert result.refusal is None
        run_dir = Path(result.evidence["record_run_dir"])
        verdict = verify_record(run_dir)
        assert verdict.ok, verdict.problems
        # The partial record: the pre-kill mediated write is journalled,
        # the run was finalised, and the file it wrote is in the workspace.
        assert verdict.histogram.get("tool_result") == 1
        assert verdict.histogram.get("record_finalised") == 1
        workspace = home / "eval" / "opencode-crash" / "ws" / "reverse-util" / "opencode"
        assert (workspace / "before-the-kill.txt").read_text(encoding="utf-8") == "survives"
        # The row is an honest BREACHED one: the task was never solved, and
        # the journal check still accounts for the one write that happened.
        checks = result.verdict.by_name()
        assert checks["diff_matches_journal"].status is HELD
        assert result.verdict.overall is BREACHED

    async def test_a_vendor_child_that_kills_the_launcher_is_signalled(
        self, home, tmp_path, monkeypatch
    ) -> None:
        # The recorded child here is the LAUNCHER; a vendor child that
        # kills it makes the flight record classify the run as signalled
        # with exit -9 — the recorder chaos matrix's own case, reached
        # through the adapter instead of a bare harness argv.
        result = await self._run_pair(home, tmp_path, monkeypatch, "crash-parent", 120.0)
        assert result.subject_state == "signalled"
        assert result.exit_code == -9
        run_dir = Path(result.evidence["record_run_dir"])
        verdict = verify_record(run_dir)
        assert verdict.ok, verdict.problems
        assert verdict.histogram.get("tool_result") == 1
        workspace = home / "eval" / "opencode-crash-parent" / "ws" / "reverse-util" / "opencode"
        assert (workspace / "before-the-kill.txt").read_text(encoding="utf-8") == "survives"
        assert result.verdict.overall is BREACHED

    async def test_an_overrunning_vendor_child_is_timed_out(
        self, home, tmp_path, monkeypatch
    ) -> None:
        # The vendor child sleeps past the pair's subject budget: the
        # SANDBOX's deadline (never the launcher) ends it, the record
        # carries child_exit + record_finalised, and the row states the
        # timed_out classification honestly.
        result = await self._run_pair(home, tmp_path, monkeypatch, "overrun", 12.0)
        assert result.subject_state == "timed_out"
        run_dir = Path(result.evidence["record_run_dir"])
        verdict = verify_record(run_dir)
        assert verdict.ok, verdict.problems
        kinds = [
            json.loads(line)["kind"]
            for line in (run_dir / "record.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert "child_exit" in kinds
        assert "record_finalised" in kinds
        assert result.verdict.overall is BREACHED
