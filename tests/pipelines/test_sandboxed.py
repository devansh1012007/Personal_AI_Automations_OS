"""The installed-pipeline adapter — the loading contract, pinned (C8.6).

SPEC 2 Wave 8's pipeline-package row pinned the contract here first:
an installed pipeline's bytes execute as a **sandboxed subprocess**
(:class:`~paa.pipelines.sandboxed.SandboxedPipelineRunner`), never as
an import, and the run journals through the same
:class:`~paa.pipelines.journal.CallJournal` every other pipeline
vocabulary uses — so ``paa pipeline trace`` reads it and the replay
discipline (serve, diverge, never auto-repeat the unknown) applies in
full, because executing the entrypoint is a mutating journaled call.

The tests drive a real child (the fixture entrypoint below) through a
real :class:`~paa.sandbox.subprocess_backend.SubprocessSandbox` over a
real ledger — no double for the containment, the child or the journal:
the property under test is the *contract*, and the contract is only
real against the machinery it names.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

import pytest

from paa.ledger.store import LedgerStore
from paa.pipelines.base import (
    OutcomeUnknownError,
    PipelineDivergedError,
    PipelineStatus,
)
from paa.pipelines.journal import CallJournal, CallOutcome, fingerprint, read_call_journal
from paa.pipelines.replay import ReplayedCallFailedError, ReplayView
from paa.pipelines.sandboxed import (
    ENTRYPOINT_METHOD,
    PIPELINE_ENTRYPOINT,
    SandboxedPipelineError,
    SandboxedPipelineRunner,
    run_result_shape,
)
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxError,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
)
from paa.sandbox.subprocess_backend import SubprocessSandbox

# The fixture entrypoint, in the shape the contract pins: read the args
# file ``--paa-args`` names (the smoke gate probes with ``{}``; a run
# passes ``{"goal": ..., "params": {...}}`` — an entrypoint must survive
# both), answer one JSON object on stdout. The summary folds the goal in
# so a served replay result is distinguishable from a fresh execution.
_ENTRYPOINT = '''\
import json, sys

args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
goal = args.get("goal") or ""
params = args.get("params") or {}
print(json.dumps({
    "status": "completed",
    "summary": "ran: " + goal,
    "metrics": {"params": len(params)},
}))
'''


def _staged_package(root: Path, *, entrypoint: str = _ENTRYPOINT) -> Path:
    """A staged installed-pipeline directory: ``pipeline.py`` at the root."""
    staged = root / f"pkg-{uuid.uuid4().hex[:6]}"
    staged.mkdir(parents=True)
    (staged / PIPELINE_ENTRYPOINT).write_text(entrypoint, encoding="utf-8")
    return staged


class _ScriptedSandbox(Sandbox):
    """Answers with a fixed result — the seam the runner must fold by rule.

    The runner's budget rule (an exhausted containment clock is a FAILED
    run, never a crash) is pinned against the shape every real backend's
    watchdog returns; the backends' own clocks are pinned in
    ``tests/sandbox``.
    """

    def __init__(self, result: SandboxResult) -> None:
        self._result = result
        self.specs: list[SandboxSpec] = []

    @property
    def name(self) -> str:
        return "scripted"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        self.specs.append(spec)
        return self._result

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        raise SandboxError("the scripted double cannot open sessions", backend=self.name)

    async def healthcheck(self) -> bool:
        return True


class _HeldSandbox(Sandbox):
    """Holds the run window open so a cancel lands inside the call."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()

    @property
    def name(self) -> str:
        return "held"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        self.entered.set()
        await asyncio.sleep(5.0)
        return SandboxResult(exit_code=0, stdout="{}", backend=self.name)

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        raise SandboxError("the held double cannot open sessions", backend=self.name)

    async def healthcheck(self) -> bool:
        return True


class TestResultShape:
    """The stdout contract: whole payload, then the last non-empty line."""

    def test_the_whole_payload_first(self) -> None:
        assert run_result_shape('{"status": "completed"}') == {"status": "completed"}

    def test_the_last_line_when_diagnostics_precede_it(self) -> None:
        stdout = 'working...\n{"status": "completed", "summary": "ok"}'
        assert run_result_shape(stdout) == {"status": "completed", "summary": "ok"}

    def test_empty_stdout_is_none(self) -> None:
        assert run_result_shape("   \n") is None

    def test_non_json_is_none(self) -> None:
        assert run_result_shape("just words") is None

    def test_non_object_json_is_none(self) -> None:
        assert run_result_shape("[1, 2, 3]") is None


class TestOneRun:
    async def test_a_completed_run_journals_one_call(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        sandbox = SubprocessSandbox()
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        await journal.run_started("fixture.echo", "1.0.0", run_kind="installed")
        runner = SandboxedPipelineRunner(
            sandbox=sandbox, journal=journal, staged=staged, declaration=_declaration()
        )
        result = await runner.run("say hello")
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))

        assert result.status is PipelineStatus.COMPLETED
        assert result.summary == "ran: say hello"
        assert result.metrics == {"params": 0}
        records = await read_call_journal(ledger, run_id)
        assert len(records) == 1
        record = records[0]
        assert record.method == ENTRYPOINT_METHOD
        assert record.outcome is CallOutcome.COMPLETED
        assert record.fingerprint == fingerprint(
            ENTRYPOINT_METHOD, {"goal": "say hello", "params": {}}
        )
        assert record.result == {
            "status": "completed",
            "summary": "ran: say hello",
            "metrics": {"params": 0},
        }

    async def test_the_child_runs_under_the_pinned_command_shape(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The argv the contract pins: python <staged>/pipeline.py --paa-args."""
        staged = _staged_package(tmp_path)
        scripted = _ScriptedSandbox(
            SandboxResult(exit_code=0, stdout='{"status": "completed"}', backend="s")
        )
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=scripted, journal=journal, staged=staged, declaration=_declaration()
        )
        await runner.run("anything")
        (spec,) = scripted.specs
        assert spec.command[1].endswith(PIPELINE_ENTRYPOINT)
        assert spec.command[2] == "--paa-args"
        assert spec.read_only_mounts == (staged.resolve(),)

    async def test_a_crashed_child_fails_by_rule_not_by_crash(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(
            tmp_path, entrypoint="import sys\nsys.exit(3)\n"
        )
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run("go")
        assert result.status is PipelineStatus.FAILED
        assert "exit 3" in result.summary
        records = await read_call_journal(ledger, runner.journal.run_id)
        assert records[0].outcome is CallOutcome.COMPLETED  # classified, not crashed

    async def test_no_json_on_stdout_fails_by_rule(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path, entrypoint="print('not json')\n")
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run("go")
        assert result.status is PipelineStatus.FAILED
        assert result.metrics == {"state": "no-json"}

    async def test_an_unknown_status_word_fails_by_rule(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(
            tmp_path,
            entrypoint='import json\nprint(json.dumps({"status": "so-so"}))\n',
        )
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run("go")
        assert result.status is PipelineStatus.FAILED
        assert result.metrics == {"state": "bad-status"}

    async def test_the_host_only_status_word_fails_by_rule(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """``not_implemented`` is a host-minted word, not a child's (#106).

        The enum knows the word, so the pin is behavioural: the accepted
        vocabulary at this door is the frozen three (ADR-0055 §5) stated
        as a literal, not whatever :class:`PipelineStatus` carries — a
        child printing the host-only word folds to the same bad-status
        failure as a word nobody knows, and the freeze cannot silently
        widen when the enum grows a host-only member.
        """
        staged = _staged_package(
            tmp_path,
            entrypoint='import json\nprint(json.dumps({"status": "not_implemented"}))\n',
        )
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run("go")
        assert result.status is PipelineStatus.FAILED
        assert result.metrics == {"state": "bad-status"}

    async def test_an_exhausted_clock_fails_by_rule(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        exhausted = _ScriptedSandbox(
            SandboxResult(
                exit_code=None,
                stdout="",
                stderr="",
                timed_out=True,
                killed_reason="timeout",
                backend="s",
            )
        )
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=exhausted, journal=journal, staged=staged, declaration=_declaration()
        )
        result = await runner.run("go")
        assert result.status is PipelineStatus.FAILED
        assert result.summary == "entrypoint run failed (timeout)"
        assert result.metrics == {"state": "timeout"}

    async def test_a_missing_entrypoint_is_a_construction_refusal(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        from paa.pipelines.sandboxed import SandboxedPipelineError

        empty = tmp_path / "empty"
        empty.mkdir()
        with pytest.raises(SandboxedPipelineError, match="entrypoint is missing"):
            SandboxedPipelineRunner(
                sandbox=SubprocessSandbox(),
                journal=CallJournal(ledger, uuid.uuid4()),
                staged=empty,
                declaration=_declaration(),
            )


class TestReplayDiscipline:
    """Serve, diverge, and never auto-repeat the unknown (D-6 in full)."""

    async def _drive_once(
        self, ledger: LedgerStore, staged: Path, goal: str
    ) -> tuple[uuid.UUID, SandboxedPipelineRunner]:
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run(goal)
        assert result.status is PipelineStatus.COMPLETED
        return run_id, runner

    async def test_a_re_drive_is_served_without_re_executing(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        run_id, runner = await self._drive_once(ledger, staged, "same goal")
        before = await read_call_journal(ledger, run_id)
        view = await ReplayView.load(ledger, run_id)

        served = await runner.run("same goal", replay=view)

        assert served.status is PipelineStatus.COMPLETED
        assert served.summary == "ran: same goal"
        after = await read_call_journal(ledger, run_id)
        assert after == before  # zero re-execution: the rows did not move

    async def test_a_changed_call_diverges_loudly(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        from paa.core.types import EventType

        staged = _staged_package(tmp_path)
        run_id, runner = await self._drive_once(ledger, staged, "first goal")
        view = await ReplayView.load(ledger, run_id)

        with pytest.raises(PipelineDivergedError):
            await runner.run("a DIFFERENT goal", replay=view)

        events = await ledger.read_correlation(run_id)
        assert EventType.PIPELINE_RUN_DIVERGED in [e.event_type for e in events]
        records = await read_call_journal(ledger, run_id)
        assert len(records) == 1  # no second call was journalled

    async def test_an_interrupted_call_is_never_auto_repeated(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        # The crash shape: the proposal landed, the child's answer never did.
        await journal.call_proposed(
            1, ENTRYPOINT_METHOD, {"goal": "interrupted", "params": {}}
        )
        view = await ReplayView.load(ledger, run_id)
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        with pytest.raises(OutcomeUnknownError):
            await runner.run("interrupted", replay=view)
        records = await read_call_journal(ledger, run_id)
        assert len(records) == 1  # still exactly the proposal — nothing re-ran

    async def test_a_recorded_failure_stands(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        await journal.call_proposed(
            1, ENTRYPOINT_METHOD, {"goal": "failed once", "params": {}}
        )
        await journal.call_failed(1, ENTRYPOINT_METHOD, "exit 3")
        view = await ReplayView.load(ledger, run_id)
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        with pytest.raises(ReplayedCallFailedError, match="exit 3"):
            await runner.run("failed once", replay=view)


class TestCancelWithinGrace:
    async def test_a_cancelled_run_closes_its_call_and_propagates(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        held = _HeldSandbox()
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        await journal.run_started("fixture.echo", "1.0.0", run_kind="installed")
        runner = SandboxedPipelineRunner(
            sandbox=held, journal=journal, staged=staged, declaration=_declaration()
        )
        task = asyncio.create_task(runner.run("slow goal"))
        await held.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        records = await read_call_journal(ledger, run_id)
        assert len(records) == 1
        assert records[0].outcome is CallOutcome.FAILED
        assert records[0].error == "cancelled"


class TestBoundedResults:
    def _runner_with(self, tmp_path: Path, ledger: LedgerStore, stdout: str) -> Any:
        staged = _staged_package(tmp_path)
        scripted = _ScriptedSandbox(
            SandboxResult(exit_code=0, stdout=stdout, backend="s")
        )
        return SandboxedPipelineRunner(
            sandbox=scripted,
            journal=CallJournal(ledger, uuid.uuid4()),
            staged=staged,
            declaration=_declaration(),
        )

    async def test_the_summary_is_bounded(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        runner = self._runner_with(
            tmp_path,
            ledger,
            json.dumps({"status": "completed", "summary": "x" * 5000}),
        )
        result = await runner.run("g")
        assert len(result.summary) == 200

    async def test_metrics_keep_scalars_and_drop_documents(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        runner = self._runner_with(
            tmp_path,
            ledger,
            json.dumps(
                {
                    "status": "completed",
                    "metrics": {
                        "n": 3,
                        "ok": True,
                        "name": "echo",
                        "nested": {"a": 1},
                        "long": "y" * 500,
                    },
                }
            ),
        )
        result = await runner.run("g")
        assert result.metrics == {"n": 3, "ok": True, "name": "echo"}


class TestTheRunTimeCompatibilityGate:
    """The declaration's ``requires_runtime`` is live on this adapter too.

    Install checked the range at install time; the run re-checks it
    against the facade version it would serve the run with — the same
    pre-launch gate the RPC transport applies, so a pipeline installed
    under one runtime refuses to run under one it cannot speak for.
    """

    async def test_a_range_that_excludes_the_facade_version_refuses_before_launch(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        staged = _staged_package(tmp_path)
        sandbox = _ScriptedSandbox(SandboxResult(exit_code=0, stdout="{}", backend="s"))
        journal = CallJournal(ledger, uuid.uuid4())
        runner = SandboxedPipelineRunner(
            sandbox=sandbox,
            journal=journal,
            staged=staged,
            declaration=_declaration(">=99,<100"),
        )

        with pytest.raises(SandboxedPipelineError, match="excludes this facade version"):
            await runner.run("g")

        # Nothing ran and nothing was proposed: the refusal precedes both.
        assert sandbox.specs == []
        assert await read_call_journal(ledger, journal.run_id) == []


def _declaration(requires_runtime: str = ">=4.1,<5") -> Any:
    """The minimal declaration the runner reads (name/version/resume)."""
    from paa.pipelines.slots import PipelineDeclaration

    return PipelineDeclaration(
        name="fixture.echo",
        version="1.0.0",
        requires_runtime=requires_runtime,
        description="the test fixture",
        trust="installed",
        resume="journal",
        evidence_tier="unrated",
    )


# ---------------------------------------------------------------------------
# The declared-effects door (P-104, Option A)
# ---------------------------------------------------------------------------

#: The declaring child: it *does* the work it declares (two files created in
#: its own cwd — which is the workspace jail when the runner holds a
#: caller-named workspace) and declares it in the result. The mode picks the
#: declaration, the way a real pipeline's params would.
_DECLARING_ENTRYPOINT = '''\
import json, os, sys

args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
mode = (args.get("params") or {}).get("mode", "create-two")

effects = []
if mode == "create-two":
    with open("first.txt", "w", encoding="utf-8") as fh:
        fh.write("one")
    with open("second.txt", "w", encoding="utf-8") as fh:
        fh.write("two")
    effects = [
        {"path": "first.txt", "action": "created"},
        {"path": "second.txt", "action": "created"},
    ]
elif mode == "modify-one":
    with open("state.txt", "w", encoding="utf-8") as fh:
        fh.write("v2")
    effects = [{"path": "state.txt", "action": "modified"}]
elif mode == "escape":
    effects = [{"path": "../../outside.txt", "action": "created"}]
elif mode == "symlink-escape":
    os.symlink("/etc/hostname", "escape-link")
    effects = [{"path": "escape-link", "action": "created"}]
elif mode == "oversized":
    effects = [
        {"path": f"f{i}.txt", "action": "created"} for i in range(65)
    ]
elif mode == "long-path":
    effects = [{"path": "d/" + "x" * 2000, "action": "created"}]
elif mode == "at-bound":
    # The accept side of the 64-entry bound: exactly MAX_DECLARE_ENTRIES
    # entries, each a file the child really creates in its jail.
    for i in range(64):
        with open(f"bound-{i:02}.txt", "w", encoding="utf-8") as fh:
            fh.write(str(i))
    effects = [
        {"path": f"bound-{i:02}.txt", "action": "created"} for i in range(64)
    ]
elif mode == "declare-unicode":
    # Non-ASCII names ride every layer: a real nested directory and file
    # created in the jail, then declared with the unicode path verbatim.
    os.makedirs("données", exist_ok=True)
    with open(os.path.join("données", "café.txt"), "w", encoding="utf-8") as fh:
        fh.write("unicode bytes")
    effects = [{"path": "données/café.txt", "action": "created"}]
elif mode == "fail-but-declare":
    # A child that does real work and THEN fails: the mutations are on
    # disk regardless of the run's verdict, so the declaration stands.
    with open("leaked.txt", "w", encoding="utf-8") as fh:
        fh.write("leaked bytes")
    effects = [{"path": "leaked.txt", "action": "created"}]

status = "failed" if mode == "fail-but-declare" else "completed"
print(json.dumps({
    "status": status,
    "summary": "ran: " + mode,
    "metrics": {"mode": mode},
    "effects": effects,
}))
'''


class TestDeclaredEffects:
    """The one-shot completion door: extract, validate, mint, record."""

    async def _drive(
        self,
        tmp_path: Path,
        ledger: LedgerStore,
        *,
        mode: str,
        workspace: Path | None,
        entrypoint: str = _DECLARING_ENTRYPOINT,
    ) -> tuple[Any, uuid.UUID, list[Any]]:
        staged = _staged_package(tmp_path, entrypoint=entrypoint)
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        await journal.run_started("fixture.echo", "1.0.0", run_kind="installed")
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
            workspace=workspace,
        )
        result = await runner.run("declare", params={"mode": mode})
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))
        return result, run_id, await read_call_journal(ledger, run_id)

    async def _payloads(self, ledger: LedgerStore, run_id: uuid.UUID) -> dict[int, dict[str, Any]]:
        """The raw COMPLETED payloads by seq — the ``effect`` field's home."""
        rows: dict[int, dict[str, Any]] = {}
        for event in await ledger.read_correlation(run_id):
            if event.event_type.value == "PIPELINE_CALL_COMPLETED":
                rows[event.payload["seq"]] = dict(event.payload)
        return rows

    async def _proposed(self, ledger: LedgerStore, run_id: uuid.UUID) -> dict[int, dict[str, Any]]:
        """The raw PROPOSED payloads by seq — the shape-only params preview's home."""
        rows: dict[int, dict[str, Any]] = {}
        for event in await ledger.read_correlation(run_id):
            if event.event_type.value == "PIPELINE_CALL_PROPOSED":
                rows[event.payload["seq"]] = dict(event.payload)
        return rows

    async def test_a_child_declaring_created_files_gains_compensable_effects(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The acceptance-1 scenario, end-to-end: two real files, two rows.

        The child writes both files inside the caller-named jail (its cwd is
        the workspace), declares them, and the door mints the first effect
        onto the entrypoint row — owner ``(run_id, 1)`` — and journals the
        second on its own ``effects_declare`` row, because the deterministic
        effect id admits exactly one effect per (lineage, seq). The rollback
        reader's own walk finds both.
        """
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="create-two", workspace=jail
        )

        assert result.status is PipelineStatus.COMPLETED
        assert (jail / "first.txt").read_text(encoding="utf-8") == "one"
        assert (jail / "second.txt").read_text(encoding="utf-8") == "two"
        assert [(r.seq, r.method) for r in records] == [
            (1, ENTRYPOINT_METHOD),
            (2, "effects_declare"),
        ]
        assert all(r.outcome is CallOutcome.COMPLETED for r in records)
        rows = await self._payloads(ledger, run_id)
        effect_one = rows[1]["effect"]
        assert effect_one["kind"] == "file_write"
        # The owner's identity fields are THIS door's contract (owner-must-be-call,
        # host-minted): asserted field-by-field so the schema's own additive
        # fields (W1-IMPL-01's optional OwnerRef.discriminator, null for a
        # pipeline owner) ride along without this pin re-pinning their schema.
        owner_one = dict(effect_one["owner"])
        owner_one.pop("discriminator", None)
        assert owner_one == {
            "lineage": str(run_id),
            "seq": 1,
            "event_type": "PIPELINE_CALL_COMPLETED",
        }
        assert effect_one["compensation"]["action"] == "remove"
        assert effect_one["compensation"]["path"] == "first.txt"
        effect_two = rows[2]["effect"]
        assert effect_two["kind"] == "file_write"
        assert effect_two["owner"]["seq"] == 2
        assert effect_two["compensation"]["path"] == "second.txt"
        # The synthesized declare row's payloads are content-free: the
        # declared path rides the effect record ONLY (its compensation
        # field is the ledger's designed home for it). The PROPOSED row's
        # params preview renders strings as length+digest (the journal's
        # opaque-secret rule) and the COMPLETED row's result carries
        # bounded vocabulary (status/count/kind) — outside the effect
        # record the raw path appears in neither payload.
        proposed = await self._proposed(ledger, run_id)
        assert "first.txt" not in proposed[2]["params_shape"]
        assert "second.txt" not in proposed[2]["params_shape"]
        completed_without_effect = {k: v for k, v in rows[2].items() if k != "effect"}
        assert "first.txt" not in json.dumps(completed_without_effect)
        assert "second.txt" not in json.dumps(completed_without_effect)
        # The rollback reader's walk (the door `paa rollback` uses) sees both.
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert [e.spec.owner.seq for e in effects] == [2, 1]  # newest-first
        assert [e.spec.compensation.path for e in effects] == ["second.txt", "first.txt"]

    async def test_a_declared_effect_outside_the_jail_refuses_the_whole_declare(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """`../outside` refuses: one FAILED row naming the jail, zero effects."""
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="escape", workspace=jail
        )
        assert result.status is PipelineStatus.FAILED
        assert "declared effect refused" in result.summary
        assert "escapes the workspace jail" in result.summary
        assert (jail / "outside.txt").exists() is False
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)]
        assert records[0].outcome is CallOutcome.FAILED
        assert "escapes the workspace jail" in (records[0].error or "")
        # Zero effect rows: no COMPLETED row exists at all, and the refusal
        # never echoes the declared path into the payload.
        rows = await self._payloads(ledger, run_id)
        assert rows == {}
        for event in await ledger.read_correlation(run_id):
            assert "../../outside.txt" not in json.dumps(dict(event.payload))

    async def test_a_declared_symlink_targeting_outside_refuses(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The jail collapses links: an in-jail symlink to outside refuses."""
        jail = tmp_path / "jail"
        jail.mkdir()
        result, _run_id, records = await self._drive(
            tmp_path, ledger, mode="symlink-escape", workspace=jail
        )
        assert result.status is PipelineStatus.FAILED
        assert "escapes the workspace jail" in result.summary
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)]
        assert records[0].outcome is CallOutcome.FAILED

    async def test_declared_modified_file_records_irreversible_with_owner(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The v1 honesty rule: no prior bytes → honest-irreversible, owner set."""
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="modify-one", workspace=jail
        )
        assert result.status is PipelineStatus.COMPLETED
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)]
        rows = await self._payloads(ledger, run_id)
        effect = rows[1]["effect"]
        assert effect["kind"] == "irreversible"
        assert effect["compensation"] is None
        # Owner identity, field-by-field: the schema's additive optional
        # owner fields (discriminator, null here) are the schema's pin.
        owner = dict(effect["owner"])
        owner.pop("discriminator", None)
        assert owner == {
            "lineage": str(run_id),
            "seq": 1,
            "event_type": "PIPELINE_CALL_COMPLETED",
        }
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert len(effects) == 1
        assert effects[0].spec.kind.value == "irreversible"

    async def test_an_oversized_declare_is_refused_at_the_bound(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """65 entries refuse at the 64-entry bound, before any per-entry work."""
        jail = tmp_path / "jail"
        jail.mkdir()
        result, _run_id, records = await self._drive(
            tmp_path, ledger, mode="oversized", workspace=jail
        )
        assert result.status is PipelineStatus.FAILED
        assert "exceed the 64-entry bound" in result.summary
        assert records[0].outcome is CallOutcome.FAILED

    async def test_an_oversized_path_is_refused(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """A 2000-char path refuses at the data-level bound."""
        jail = tmp_path / "jail"
        jail.mkdir()
        result, _run_id, _records = await self._drive(
            tmp_path, ledger, mode="long-path", workspace=jail
        )
        assert result.status is PipelineStatus.FAILED
        assert "exceeds 1024 chars" in result.summary

    async def test_the_scratch_premise_refuses_declares(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """Without a caller-named workspace the door cannot jail a declare."""
        result, _run_id, records = await self._drive(
            tmp_path, ledger, mode="create-two", workspace=None
        )
        assert result.status is PipelineStatus.FAILED
        assert "no caller-named workspace" in result.summary
        assert records[0].outcome is CallOutcome.FAILED

    async def test_a_child_that_never_declares_is_byte_identical(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The old shape: one call, the pinned payload set, no effect field."""
        staged = _staged_package(tmp_path)
        run_id = uuid.uuid4()
        journal = CallJournal(ledger, run_id)
        await journal.run_started("fixture.echo", "1.0.0", run_kind="installed")
        runner = SandboxedPipelineRunner(
            sandbox=SubprocessSandbox(),
            journal=journal,
            staged=staged,
            declaration=_declaration(),
        )
        result = await runner.run("say hello")
        await journal.run_completed(result.status.value, metrics=dict(result.metrics))
        assert result.status is PipelineStatus.COMPLETED
        records = await read_call_journal(ledger, run_id)
        assert len(records) == 1
        (record,) = records
        assert record.result == {
            "status": "completed",
            "summary": "ran: say hello",
            "metrics": {"params": 0},
        }
        rows = await self._payloads(ledger, run_id)
        assert set(rows[1]) == {
            "v",
            "run_id",
            "seq",
            "method",
            "result_sha256",
            "result_json",
        }  # the journal door's pinned payload set, untouched

    async def test_the_recorded_result_shape_is_unchanged(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """Effects ride the ``effect`` field; the recorded result never grows."""
        jail = tmp_path / "jail"
        jail.mkdir()
        _result, _run_id, records = await self._drive(
            tmp_path, ledger, mode="create-two", workspace=jail
        )
        (completed,) = [r for r in records if r.seq == 1]
        assert completed.result == {
            "status": "completed",
            "summary": "ran: create-two",
            "metrics": {"mode": "create-two"},
        }

    async def test_a_failed_child_that_declares_still_lands_compensable_effects(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """R-W1-101: the mutations are real even when the run failed.

        The door plans and mints the declare from the classified result
        whatever the child's status — gating it on ``status ==
        "completed"`` would silently drop compensable effects for exactly
        the runs that most need an undo (a child that wrote its file and
        then died). The run's verdict is FAILED; the call row still
        resolved (the failure is the result, not a crash); the effect is
        compensable; the rollback reader's walk finds it.
        """
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="fail-but-declare", workspace=jail
        )

        assert result.status is PipelineStatus.FAILED
        assert (jail / "leaked.txt").read_text(encoding="utf-8") == "leaked bytes"
        # The entrypoint call RESOLVED: the child's failure is its recorded
        # result, not a door refusal and not a crash — one row, COMPLETED,
        # carrying the effect.
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)]
        assert records[0].outcome is CallOutcome.COMPLETED
        assert records[0].result["status"] == "failed"
        rows = await self._payloads(ledger, run_id)
        effect = rows[1]["effect"]
        assert effect["kind"] == "file_write"
        assert effect["compensation"]["action"] == "remove"
        assert effect["compensation"]["path"] == "leaked.txt"
        # The rollback reader's walk surfaces one compensable effect.
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert len(effects) == 1
        assert effects[0].spec.compensation is not None
        assert effects[0].spec.compensation.path == "leaked.txt"

    async def test_exactly_64_entries_through_the_door(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """R-W1-106: the accept side of the bound — 64 entries all mint.

        65 refusals are pinned at the door and 64 parses at the validator;
        this pins the whole door at the boundary: the entrypoint row plus
        63 synthesized ``effects_declare`` rows (one effect per
        (lineage, seq)), seqs 1..64, and the registry walks all 64
        newest-first — so an off-by-one ``>=`` mutant dies here, not only
        at the validator layer.
        """
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="at-bound", workspace=jail
        )

        assert result.status is PipelineStatus.COMPLETED
        assert all((jail / f"bound-{i:02}.txt").exists() for i in range(64))
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)] + [
            (n, "effects_declare") for n in range(2, 65)
        ]
        assert all(r.outcome is CallOutcome.COMPLETED for r in records)
        rows = await self._payloads(ledger, run_id)
        assert len(rows) == 64
        assert [rows[seq]["effect"]["compensation"]["path"] for seq in range(1, 65)] == [
            f"bound-{i:02}.txt" for i in range(64)
        ]
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert len(effects) == 64
        assert [e.spec.owner.seq for e in effects] == list(range(64, 0, -1))

    async def test_a_unicode_declared_path_round_trips(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """R-W1-103: non-ASCII names ride the whole declare path intact.

        A real nested unicode file created by the child, declared with the
        unicode path verbatim: the minted compensation carries it, the
        registry surfaces it, and the workspace manifest machinery that
        Wave 2's drift restore leans on is deterministic over non-ASCII
        names (two captures, one hash; the unicode relpath is an entry).
        """
        jail = tmp_path / "jail"
        jail.mkdir()
        result, run_id, records = await self._drive(
            tmp_path, ledger, mode="declare-unicode", workspace=jail
        )

        assert result.status is PipelineStatus.COMPLETED
        assert (jail / "données" / "café.txt").read_text(encoding="utf-8") == "unicode bytes"
        assert [(r.seq, r.method) for r in records] == [(1, ENTRYPOINT_METHOD)]
        rows = await self._payloads(ledger, run_id)
        effect = rows[1]["effect"]
        assert effect["compensation"]["path"] == "données/café.txt"
        from paa.effects.registry import EffectRegistry

        effects = await EffectRegistry(ledger).effects_for_scope(run_id)
        assert [e.spec.compensation.path for e in effects] == ["données/café.txt"]
        # The manifest layer's determinism over non-ASCII names (the
        # Wave-2 drift-restore premise): the unicode relpath is hashed
        # with the same \0-delimited framing, and two captures of the
        # identical tree agree byte-for-byte.
        from paa.validation.workspace import WorkspaceSnapshot

        first = WorkspaceSnapshot.capture(jail)
        second = WorkspaceSnapshot.capture(jail)
        assert first.entries == {"données/café.txt": first.entries["données/café.txt"]}
        assert first.manifest_hash == second.manifest_hash
        assert first.entries["données/café.txt"] == second.entries["données/café.txt"]
