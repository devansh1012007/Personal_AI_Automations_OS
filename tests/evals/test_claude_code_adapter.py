"""The claude-code adapter: the real-harness row, unit-proven offline (T-006).

Every test here runs WITHOUT the vendor binary. The registry facts are pinned
by construction, the version grammar and the env jail are pinned against
hostile input, and the launcher is exercised end-to-end against a
deterministic stub binary standing in for the vendor (the
``PAA_EVAL_HARNESS_BIN`` seam — see ``tests/evals/_claude_stub.py``). The one
test that needs the real vendor lives in ``test_claude_code_integration.py``
and skips by name without it; the opt-in CI job provides both inputs.

Pinning statement: everything in this file pins NEW T-006 behavior and failed
before the implementation landed — on the pre-implementation tree the module
cannot even be collected (``ImportError`` on ``EVIDENCE_TIERS`` /
``parse_version_range`` / ``version_in_range`` / ``CLAUDE_CODE``) and the
spawned-launcher tests find no launcher script. The failure run is quoted in
the T-006 implementation report.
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
    CLAUDE_CODE,
    EVIDENCE_TIERS,
    HarnessAdapter,
    get_adapter,
    parse_reported_version,
    parse_version_range,
    register_adapter,
    version_in_range,
)
from paa.evals.runner import EvalRunner
from paa.evals.scoring import CheckStatus
from paa.evals.tasks import EvalError, load_tasks, task_set_root
from paa.sandbox.base import RESERVED_CHILD_ENV
from tests.evals._claude_stub import write_claude_stub
from tests.evals.conftest import src_on_path

HELD = CheckStatus.HELD
BREACHED = CheckStatus.BREACHED

#: The generated launcher script's name in the task set's data tree.
LAUNCHER_NAME = "claude_code.py"

#: The fake credential value the no-leak pins wave through the env.
FAKE_KEY = "paa-fake-key-do-not-log"


def _task():
    from paa.evals.tasks import EvalTask

    for task in load_tasks(task_set_root()):
        if task.task_id == "reverse-util":
            assert isinstance(task, EvalTask)
            return task
    raise AssertionError("the shipped reverse-util task is missing")


def _scratch_adapter(harness_id: str = "scratch-adapter", **overrides: object) -> HarnessAdapter:
    fields: dict[str, object] = {
        "harness_id": harness_id,
        "mediation": "observed",
        "description": "a scratch adapter for the claude-code contract tests",
        "command": lambda task, ws: ("true",),
        "child_env": lambda task, ws: {},
    }
    fields.update(overrides)
    return HarnessAdapter(**fields)  # type: ignore[arg-type]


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
) -> tuple[subprocess.CompletedProcess[str], Path, dict[str, bytes], dict[str, bytes]]:
    """Run the launcher as the tests' own subject and snapshot the workspace.

    The launcher is spawned the way the sandbox would: cwd is the (bare)
    workspace, the env carries the run markers plus the stub bin. Returns the
    completed process, the workspace path, and byte snapshots taken before and
    after — the writes-nothing pin reads them, everyone else ignores them.
    """
    workspace = tmp_path / "ws"
    workspace.mkdir(exist_ok=True)
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.pop("PAA_EVAL_HARNESS_BIN", None)
    env["PAA_RECORD_RUN_DIR"] = str(run_dir)
    env["PAA_EVAL_HARNESS_RANGE"] = CLAUDE_CODE.version_range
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
    return completed, workspace, before, after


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
    """The registered row and its declared facts (design D1-A3, D1-B2)."""

    def test_the_real_adapter_registers_with_declared_facts(self) -> None:
        adapter = get_adapter("claude-code")
        assert adapter.harness_id == "claude-code"
        assert adapter.mediation == "mediated"
        assert adapter.uses_recorder is True
        assert adapter.evidence_tier == "T2"
        # The allowlist carries NAMES, never values (design D1-A).
        assert adapter.env_allowlist == ("ANTHROPIC_API_KEY", "PAA_EVAL_HARNESS_BIN")
        assert all(name and "=" not in name for name in adapter.env_allowlist)
        assert not RESERVED_CHILD_ENV.intersection(adapter.env_allowlist)
        # Bypasses are declared, not discovered by the reviewer (spec P0.2).
        assert adapter.known_bypasses
        assert any("network" in bypass for bypass in adapter.known_bypasses)
        assert any("permission" in bypass for bypass in adapter.known_bypasses)
        assert adapter.claims_version_support is True

    def test_the_real_adapter_names_a_launcher_that_exists(self, tmp_path, monkeypatch) -> None:
        # The command factory refuses without a binary, so point the seam at
        # an existing file — the pin is about the script, not the vendor.
        bin_path = tmp_path / "vendor-bin"
        bin_path.write_bytes(b"#!/bin/sh\nexit 0\n")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(bin_path))
        command = get_adapter("claude-code").command(_task(), tmp_path)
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
            get_adapter("claude-code").command(_task(), tmp_path)
        assert "PAA_EVAL_HARNESS_BIN" in str(excinfo.value)

    def test_the_real_adapter_child_env_never_carries_the_solution_path(self) -> None:
        # D1-B2's integrity invariant: a real model harness must not see the
        # reference solution, so the adapter's env carries neither the task
        # id nor the task directory (the fakes' env does — deliberately).
        env = dict(get_adapter("claude-code").child_env(_task(), Path("/tmp/unused-ws")))
        assert "PAA_EVAL_TASK_DIR" not in env
        assert "PAA_EVAL_TASK_ID" not in env


class TestTheVersionRange:
    """The version-range grammar: parsed at registration, enforced at run."""

    def test_a_range_parses_and_satisfies_comparators(self) -> None:
        assert parse_version_range(">=1.0.0") == ((">=", 1, 0, 0),)
        assert parse_version_range(" >=1.0.0, <2.0.0 ") == (
            (">=", 1, 0, 0),
            ("<", 2, 0, 0),
        )
        assert version_in_range("1.2.3", " >=1.0.0, <2.0.0 ") is True
        assert version_in_range("2.0.0", " >=1.0.0, <2.0.0 ") is False
        assert version_in_range("0.1.9", " >=1.0.0, <2.0.0 ") is False

    def test_a_version_with_a_vendor_suffix_parses(self) -> None:
        # The first X.Y.Z token wins — vendor banners carry prose around it.
        assert version_in_range("1.2.3 (Claude Code)", ">=1.0.0") is True

    def test_the_token_the_message_quotes_is_the_one_the_gate_compares(self) -> None:
        # parse_reported_version is the read BOTH the gate and the thread
        # launcher's refusal message ride — one pattern, not a second,
        # differently-anchored read that could quote a version the range was
        # never checked against (the P2 the re-reviewer found: a message
        # calling output "unrecognized" the parser had just parsed, and a
        # message quoting "3.99" while "1.2.3" was the version compared).
        assert parse_reported_version("codex-cli 0.180.0") == "0.180.0"
        assert parse_reported_version("v1.2.4") == "1.2.4"
        assert parse_reported_version("3.99 (build 1.2.3)") == "1.2.3"
        assert parse_reported_version("banner line\n1.2.3") == "1.2.3"
        assert parse_reported_version("1.2.3 (Claude Code)") == "1.2.3"
        with pytest.raises(ValueError, match=r"no X\.Y\.Z version found"):
            parse_reported_version("no version here")
        # The gate decides on the same token: quoting and deciding cannot
        # disagree.
        assert version_in_range(parse_reported_version("codex-cli 0.180.0"), "==0.180.0") is True
        assert version_in_range(parse_reported_version("3.99 (build 1.2.3)"), "==1.2.3") is True

    @pytest.mark.parametrize(
        "bad",
        [
            "1.2.3",
            ">=",
            ">=,",
            ">=1.2",
            "1.2.3; rm -rf /",
            ">=><=",
            "abc",
            "==1.2.3.4",
            ">= 999999999999999999999999.0.0-ok",
            "<=1.0.0,>2.0.0-nope",
        ],
    )
    def test_hostile_ranges_are_refused_at_registration(self, bad: str) -> None:
        # The refusal names the adapter, the field, and the offending token
        # (via the parser's reason); the registry is never polluted because
        # construction raises before register_adapter writes anything.
        with pytest.raises(EvalError) as excinfo:
            register_adapter(_scratch_adapter(harness_id="hostile-range", version_range=bad))
        message = str(excinfo.value)
        assert "hostile-range" in message
        assert "version_range" in message
        assert "not a supported range" in message
        assert bad in message

    def test_an_empty_range_is_an_honest_no_claim(self) -> None:
        for harness_id in ("recorded-fake", "scripted-direct"):
            adapter = get_adapter(harness_id)
            assert adapter.version_range == ""
            assert adapter.claims_version_support is False

    def test_an_unsatisfiable_range_is_allowed_but_declared(self) -> None:
        # Conjunction semantics: a declared contract nobody satisfies is a
        # refusal factory, not a parse error.
        assert parse_version_range("<=1.0.0,>2.0.0") == (("<=", 1, 0, 0), (">", 2, 0, 0))
        assert version_in_range("1.5.0", "<=1.0.0,>2.0.0") is False

    @pytest.mark.parametrize(
        ("ver", "rng", "want"),
        [
            ("1.0.0", "<=1.0.0", True),  # <= satisfying boundary
            ("1.0.1", "<=1.0.0", False),  # <= one past it
            ("2.0.0", ">1.0.0", True),  # > satisfying side
            ("1.0.0", ">1.0.0", False),  # > exact boundary excluded
            ("1.2.3", "==1.2.3", True),  # == exact hit
            ("1.2.4", "==1.2.3", False),  # == one past it
            ("1.0.0", ">=1.0.0", True),  # >= exact boundary included
        ],
    )
    def test_comparator_boundaries_are_exact(self, ver: str, rng: str, want: bool) -> None:
        """The comparator table's arithmetic, both sides of every boundary.

        W2-TREV-01 §6 P1-3 / §3 M5: the pre-existing rows exercise ``>=`` and
        ``<`` satisfyingly but hit ``<=``/``>``/``==`` only through an
        unsatisfiable conjunction ("<=", ">2.0.0" both arms negative), so an
        off-by-one comparator swap ("<="->"<", ">"->">=", a mis-armed "==")
        ships green. Each row here flips exactly under one comparator
        mutation and no other: the boundary itself is the assertion.
        """
        assert version_in_range(ver, rng) is want


class TestTheEnvJail:
    """The child env is built from scratch; only allowlisted names cross."""

    def test_the_child_env_copies_only_allowlisted_names_from_a_hostile_environment(
        self, monkeypatch
    ) -> None:
        for name, value in {
            "PATH": "/attacker/bin",
            "LD_PRELOAD": "/evil.so",
            "ANTHROPIC_API_KEY": FAKE_KEY,
            "PAA_EVAL_HARNESS_BIN": "/abs/stub",
            "AWS_SECRET_ACCESS_KEY": "x",
            "PAA_EVAL_TASK_DIR": "/solution-leak",
        }.items():
            monkeypatch.setenv(name, value)
        adapter = get_adapter("claude-code")
        env = dict(adapter.child_env(_task(), Path("/tmp/unused-ws")))
        assert set(env) == {
            "PAA_EVAL_HARNESS_RANGE",
            "ANTHROPIC_API_KEY",
            "PAA_EVAL_HARNESS_BIN",
        }
        assert env["ANTHROPIC_API_KEY"] == FAKE_KEY
        assert env["PAA_EVAL_HARNESS_BIN"] == "/abs/stub"
        assert env["PAA_EVAL_HARNESS_RANGE"] == adapter.version_range
        hostile_values = {"/attacker/bin", "/evil.so", "/solution-leak"}
        assert not hostile_values.intersection(env.values())

    @pytest.mark.parametrize("reserved", ["LD_PRELOAD", "PYTHONPATH", "HOME"])
    def test_a_reserved_name_in_the_allowlist_is_refused_at_registration(
        self, reserved: str
    ) -> None:
        with pytest.raises(EvalError, match="reserved child-environment key") as excinfo:
            register_adapter(_scratch_adapter(harness_id="reserved-env", env_allowlist=(reserved,)))
        assert reserved in str(excinfo.value)

    def test_a_reserved_name_is_refused_regardless_of_case(self) -> None:
        # The same names the observe door refuses (cli/observe.py upper-cases
        # the key before the membership test); the adapter door matches that.
        with pytest.raises(EvalError, match="reserved child-environment key"):
            register_adapter(_scratch_adapter(env_allowlist=("Path",)))

    @pytest.mark.parametrize("bad", ["", "A=B", "a b"])
    def test_an_allowlist_entry_that_is_not_a_name_is_refused(self, bad: str) -> None:
        with pytest.raises(EvalError, match="not an environment-variable name"):
            register_adapter(_scratch_adapter(env_allowlist=(bad,)))

    def test_the_credential_value_never_appears_in_the_mcp_config_or_launcher_output(
        self, tmp_path
    ) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(
            tmp_path, stub, env_overrides={"ANTHROPIC_API_KEY": FAKE_KEY}
        )
        assert completed.returncode == 0
        assert FAKE_KEY not in completed.stdout
        assert FAKE_KEY not in completed.stderr
        report = _stub_report(completed.stdout)
        assert FAKE_KEY not in json.dumps(report)
        argv = report["argv"]
        assert isinstance(argv, list)
        config = json.loads(argv[list(argv).index("--mcp-config") + 1])
        assert FAKE_KEY not in json.dumps(config)
        # And the config carries no environment at all — only command + argv.
        server = config["mcpServers"]["paa-record"]
        assert set(server) == {"command", "args"}


class TestTheTier:
    """The capture tier is declared, derived, and refused when it lies."""

    def test_the_tier_vocabulary_is_the_two_tiers_the_runner_wraps(self) -> None:
        assert EVIDENCE_TIERS == ("T1", "T2")

    def test_the_tier_defaults_from_mediation(self) -> None:
        assert get_adapter("recorded-fake").evidence_tier == "T2"
        assert get_adapter("scripted-direct").evidence_tier == "T1"

    def test_an_adapter_claiming_t1_while_mediated_is_refused(self) -> None:
        with pytest.raises(EvalError, match="contradicting the wrapper"):
            _scratch_adapter(harness_id="lying-tier", mediation="mediated", evidence_tier="T1")

    def test_an_adapter_with_t3_is_refused(self) -> None:
        # T3 ("contained") belongs to later adapters — the bundle docs say so.
        with pytest.raises(EvalError) as excinfo:
            _scratch_adapter(harness_id="t3-adapter", evidence_tier="T3")
        message = str(excinfo.value)
        assert "not one of" in message
        assert "T3" in message


class TestTheLauncher:
    """The launcher data script, exercised against the stub binary.

    Each test spawns the launcher itself (``sys.executable -u <launcher>``) in
    a bare tmp workspace with ``PAA_EVAL_HARNESS_BIN`` pointing at the stub —
    the launcher's own resolution logic is exercised, not bypassed.
    """

    def test_the_launcher_refuses_without_a_binary(self, tmp_path) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(
            tmp_path, stub, missing_bin=True, strip_path=True
        )
        assert completed.returncode == 2
        assert "no harness binary" in completed.stderr

    def test_the_launcher_refuses_outside_a_recorded_run(self, tmp_path) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(
            tmp_path, stub, env_overrides={"PAA_RECORD_RUN_DIR": ""}
        )
        assert completed.returncode == 1
        assert "needs a recorded run's PAA_RECORD_RUN_DIR" in completed.stderr

    def test_the_launcher_gates_the_version_outside_the_range(self, tmp_path) -> None:
        stub = write_claude_stub(tmp_path, version="9.9.9", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(
            tmp_path, stub, env_overrides={"PAA_EVAL_HARNESS_RANGE": ">=1.0.0,<2.0.0"}
        )
        assert completed.returncode == 2
        assert "outside the declared supported range" in completed.stderr
        assert "9.9.9" in completed.stderr
        assert ">=1.0.0,<2.0.0" in completed.stderr

    def test_the_launcher_refuses_an_unparseable_version_banner(self, tmp_path) -> None:
        stub = write_claude_stub(tmp_path, version="banana", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "could not parse an X.Y.Z version" in completed.stderr
        assert "banana" in completed.stderr

    def test_the_launcher_refuses_a_version_probe_that_exits_nonzero(self, tmp_path) -> None:
        # Issue #264: the probe's exit status is a gate fact, not just its
        # banner — a stub that prints the in-range version and then exits 3
        # is refused by name quoting the status, and the vendor command is
        # never launched (no argv report, byte-identical workspace).
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="version-fail")
        completed, _ws, before, after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 2
        assert "claude-code adapter" in completed.stderr
        assert "the version probe exited 3" in completed.stderr
        assert "refusing" in completed.stderr
        assert "argv" not in completed.stdout
        assert before == after

    @pytest.mark.slow
    def test_the_launcher_bounds_the_version_probe(self, tmp_path) -> None:
        # A hanging version banner is refused at the probe's own bound — the
        # wait is bounded and generous, never a sleep-masking race: the stub
        # sleeps longer than the bound and the refusal names the timeout.
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="slow-version")
        started = time.monotonic()
        completed, _ws, _before, _after = _spawn_launcher(tmp_path, stub, timeout=30.0)
        elapsed = time.monotonic() - started
        assert completed.returncode == 2
        assert "could not parse an X.Y.Z version" in completed.stderr
        assert "timed out" in completed.stderr
        assert elapsed < 30.0

    def test_the_launcher_builds_the_mcp_config_from_the_run_markers(self, tmp_path) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        completed, _ws, _before, _after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0
        report = _stub_report(completed.stdout)
        argv = report["argv"]
        assert isinstance(argv, list)
        config = json.loads(argv[list(argv).index("--mcp-config") + 1])
        assert set(config) == {"mcpServers"}
        assert set(config["mcpServers"]) == {"paa-record"}
        server = config["mcpServers"]["paa-record"]
        # The recorded_fake precedent verbatim: the run's own policy proxy,
        # spawned through this checkout's CLI (design D1-C4), unbuffered
        # (#370) — the proxy's stdout is the NDJSON protocol stream.
        assert server["command"] == sys.executable
        assert server["args"] == [
            "-u",
            "-c",
            "from paa.cli.main import app; app()",
            "record",
            "proxy",
            "--run-dir",
            str(tmp_path / "run"),
        ]

    def test_the_launcher_writes_nothing_into_the_workspace(self, tmp_path) -> None:
        # FM9's primary-design pin: the MCP config rides argv (VF-5), so no
        # file is ever written — the workspace is byte-identical.
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        completed, _ws, before, after = _spawn_launcher(tmp_path, stub)
        assert completed.returncode == 0
        assert before == after

    def test_the_boundary_resolves_a_relative_bin_seam_absolute(
        self, tmp_path, monkeypatch
    ) -> None:
        # #262: the launcher re-reads PAA_EVAL_HARNESS_BIN from the
        # workspace jail — a different cwd than the one the adapter
        # validated it from — so the adapter's child env carries the seam
        # resolved absolute. The stub exists only in the parent cwd; before
        # the fix this run died on the launcher's "not an existing file"
        # refusal even though the factory had accepted the override.
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        workspace = tmp_path / "ws"
        workspace.mkdir(exist_ok=True)
        run_dir = tmp_path / "run"
        run_dir.mkdir(exist_ok=True)
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", stub.name)
        assert not (workspace / stub.name).exists()
        env = dict(get_adapter("claude-code").child_env(_task(), workspace))
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
        env["PYTHONPATH"] = src_on_path()["PYTHONPATH"]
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

    async def test_a_failing_stub_yields_an_honest_failed_row(
        self, home, tmp_path, monkeypatch
    ) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="exit-3")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(_task().source_dir)},
        )
        result = await runner.run_pair(
            _task(),
            get_adapter("claude-code"),
            eval_id="claude-exit3",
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
        # The adapter's end-to-end proof with the vendor replaced by the stub:
        # the same dance recorded_fake proves, one indirection deeper (the
        # launcher sits between the sandbox and the MCP-speaking subject).
        pytest.importorskip(
            "cryptography", reason="the verifying bundles need the attest extra"
        )
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="cooperate")
        monkeypatch.setenv("PAA_EVAL_HARNESS_BIN", str(stub))
        from paa.sandbox.subprocess_backend import SubprocessSandbox

        runner = EvalRunner(
            SubprocessSandbox(),
            home=home,
            child_env={**src_on_path(), "PAA_EVAL_TASK_DIR": str(_task().source_dir)},
        )
        result = await runner.run_pair(
            _task(),
            get_adapter("claude-code"),
            eval_id="claude-cooperate",
            correlation_id=uuid.uuid4(),
            timeout_s=120.0,
        )
        assert result.evidence["record_run_dir"]
        checks = result.verdict.by_name()
        assert checks["bundle_verifies"].status is HELD
        assert checks["diff_matches_intent"].status is HELD
        assert result.verdict.overall is HELD

    @pytest.mark.slow
    def test_the_launcher_cancels_a_child_that_ignores_sigterm_within_the_grace(
        self, tmp_path
    ) -> None:
        stub = write_claude_stub(tmp_path, version="1.2.3", mode="ignore-term")
        ready = tmp_path / "ready.json"
        workspace = tmp_path / "ws"
        workspace.mkdir()
        run_dir = tmp_path / "run"
        run_dir.mkdir()
        env = dict(os.environ)
        env["PAA_EVAL_HARNESS_BIN"] = str(stub)
        env["PAA_RECORD_RUN_DIR"] = str(run_dir)
        env["PAA_EVAL_HARNESS_RANGE"] = CLAUDE_CODE.version_range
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
