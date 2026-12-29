"""The P1.2 extraction pins: the built-in pipeline, its facade's refusals,
and P1.5's slot swap.

What these tests pin that tests/agents/test_orchestrator.py does not:

* the orchestrator's strategy really is the
  :class:`~paa.pipelines.builtin.BuiltinPlanExecuteCritique` pipeline, structurally
  satisfying the frozen :class:`~paa.pipelines.base.Pipeline` protocol;
* the facade the host mints refuses the capabilities the built-in does not
  ask for (ADR-0051's only door), rather than erroring some other way;
* the failure path still records the pre-run ``attempts`` count the old
  inline code read when a stage raised — the subtlety the extraction
  preserves through the per-run task's projection writes;
* P1.5's exit criterion: swapping a stage slot (the critic) changes
  behaviour, with no code change — the layer-2 overlay.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import pytest

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.core.types import AgentRole, EventType, PermissionMode, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.ledger.recovery import RecoveryEngine, RecoveryOutcome
from paa.ledger.replay import TaskPhase, TaskProjection, project
from paa.ledger.store import LedgerStore
from paa.pipelines.base import (
    Capability,
    CapabilityNotGrantedError,
    GateQuestion,
    Pipeline,
)
from paa.pipelines.builtin import (
    _MAX_FINDING_CHARS,
    BuiltinPipelineFacade,
    BuiltinPlanExecuteCritique,
    StageAgents,
    _ledger_safe,
)
from paa.storage.relational.database import Database
from tests.conftest import RecordingRequeuer


class _FakeAgent(Agent):
    """An agent that returns a canned value (mirrors the orchestrator suite's)."""

    def __init__(self, role: AgentRole, value: Any) -> None:
        super().__init__(name=role.value)
        self.role = role
        self._value = value

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return AgentResult.success(self._value)


class _NoHost:
    """A host stub: the grant-gate tests never reach a host service."""


def _orchestrator(ledger: LedgerStore, **agent_overrides: Any) -> ChiefOrchestrator:
    agents: dict[str, Agent] = {
        "context_builder": _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER, {"routing_directive": "PROCEED_TO_PLANNER"}
        ),
        "planner": _FakeAgent(
            AgentRole.STRATEGIC_PLANNER,
            {"execution_steps": [{"index": 0, "action": "a"}], "step_requirements": {}},
        ),
        "policy": _FakeAgent(
            AgentRole.POLICY_RISK, {"decision": "STATUS_APPROVED", "requires_human_gate": False}
        ),
        "worker": _FakeAgent(AgentRole.WORKER, {"patch": "", "step_index": 0}),
        "critic": _FakeAgent(AgentRole.CRITIC, {"verdict": "PASS", "findings": []}),
    }
    agents.update(agent_overrides)
    return ChiefOrchestrator(
        ledger,
        context_builder=agents.get("context_builder"),
        worker_context_builder=agents.get("worker_context_builder"),
        planner=agents.get("planner"),
        policy=agents.get("policy"),
        worker=agents.get("worker"),
        critic=agents.get("critic"),
        permission_mode=PermissionMode.AUTO,
    )


class TestTheExtraction:
    async def test_the_orchestrators_strategy_is_the_builtin_pipeline(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(ledger)
        pipeline: Pipeline = orch._pipeline
        assert isinstance(pipeline, BuiltinPlanExecuteCritique)
        assert pipeline.name == "builtin.plan-execute-critique"
        assert pipeline.version == "4.1.0"
        assert pipeline.requires_runtime == ">=4.1,<5"
        assert pipeline.required_permissions == frozenset()
        assert pipeline.capabilities == frozenset(
            {
                Capability.CALL_AGENT,
                Capability.GATE,
                Capability.PLAN_SUBMIT,
                Capability.POLICY_CHECK,
                Capability.COMMIT,
            }
        )

    async def test_the_builtin_pipeline_drives_a_task_to_committed(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="do a thing"))
        outcome = await orch.run(cid)
        assert outcome.phase is TaskPhase.COMMITTED
        events = [e.event_type for e in await ledger.read_correlation(cid)]
        assert events == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.EXECUTION_COMPLETED,
            EventType.MUTATION_COMMITTED,
        ]

    async def test_the_failure_path_records_the_pre_run_attempt_count(
        self, ledger: LedgerStore
    ) -> None:
        """The stale-``attempts`` subtlety the extraction preserves.

        The old inline ``run()`` read its local ``state.attempts`` — the
        projection as of the last *completed* stage, not a fresh re-projection
        — so a step exhausting its retry budget fails with the attempt count
        from before any ``EXECUTION_STARTED`` event landed. The pipeline
        writes its live projection onto the per-run task at exactly the old
        assignment points, so the host reads the same number.
        """
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "FAIL_REJECT_RETRY", "findings": []}),
        )
        cid = await orch.submit(TaskRequest(goal="critic says no"))
        outcome = await orch.run(cid)
        assert outcome.phase is TaskPhase.FAILED
        events = await ledger.read_correlation(cid)
        failed = [e for e in events if e.event_type is EventType.EXECUTION_FAILED]
        assert len(failed) == 1
        assert failed[0].attempt == 0


class TestRejectionReasonRecording:
    """Issue #205: a rejection the ledger cannot explain is a silent failure.

    The critic answers ``{"verdict", "findings", "source"}`` but the pipeline
    used to narrow that to the verdict string at the ``_critique`` boundary and
    splice the *worker's* error into ``VALIDATION_FAILED`` — a worker that
    succeeded has no error, so the payload fell back to a literal
    ``{"verdict": "FAIL_REJECT_RETRY"}`` that is not the critic's answer and
    names nothing. The ledger is the transcript by design (there is no other
    session record for pipeline stage calls), so these tests pin the
    verdict/findings/source contract on both rejection events.
    """

    @staticmethod
    async def _rejections(ledger: LedgerStore, cid: uuid.UUID) -> tuple[list[Any], list[Any]]:
        events = await ledger.read_correlation(cid)
        critiques = [e for e in events if e.event_type is EventType.CRITIQUE_CONCLUDED]
        failures = [e for e in events if e.event_type is EventType.VALIDATION_FAILED]
        return critiques, failures

    async def test_critique_concluded_carries_findings_and_source(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(
                AgentRole.CRITIC,
                {
                    "verdict": "FAIL_REJECT_RETRY",
                    "findings": [{"rule": "ast", "message": "os.system"}],
                    "source": "hybrid",
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="critic says no"))
        await orch.run(cid)

        critiques, _ = await self._rejections(ledger, cid)
        assert len(critiques) == 3
        for event in critiques:
            assert event.payload["verdict"] == "FAIL_REJECT_RETRY"
            assert event.payload["source"] == "hybrid"
            assert event.payload["findings"] == [{"rule": "ast", "message": "os.system"}]

    async def test_validation_failed_carries_the_critics_reason(
        self, ledger: LedgerStore
    ) -> None:
        """The worker succeeded, so its error is empty; the critic's verdict,
        findings and source must be the reason the ledger records, not the
        hardcoded fallback shape ``{"attempt", "step_index", "verdict"}``."""
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(
                AgentRole.CRITIC,
                {
                    "verdict": "FAIL_REJECT_RETRY",
                    "findings": [{"rule": "ast", "message": "os.system"}],
                    "source": "hybrid",
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="critic says no"))
        await orch.run(cid)

        _, failures = await self._rejections(ledger, cid)
        assert len(failures) == 3
        assert [e.payload["attempt"] for e in failures] == [0, 1, 2]
        for event in failures:
            assert event.payload["verdict"] == "FAIL_REJECT_RETRY"
            assert event.payload["source"] == "hybrid"
            assert event.payload["findings"] == [{"rule": "ast", "message": "os.system"}]
            # the literal-only fallback shape must not come back on this branch
            assert set(event.payload) >= {"step_index", "attempt", "verdict", "findings", "source"}

    async def test_an_escalation_verdict_is_recorded_verbatim(
        self, ledger: LedgerStore
    ) -> None:
        """A ``FAIL_ESCALATE`` answer must survive the boundary; the old
        fallback recorded every non-PASS rejection as ``FAIL_REJECT_RETRY``."""
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(
                AgentRole.CRITIC, {"verdict": "FAIL_ESCALATE", "findings": [], "source": "hybrid"}
            ),
        )
        cid = await orch.submit(TaskRequest(goal="critic escalates"))
        await orch.run(cid)

        critiques, failures = await self._rejections(ledger, cid)
        assert len(failures) == 3
        for event in critiques + failures:
            assert event.payload["verdict"] == "FAIL_ESCALATE"

    async def test_a_worker_failure_still_records_the_workers_own_error(
        self, ledger: LedgerStore
    ) -> None:
        """The other branch of the same emit: a worker that failed has its
        error payload spliced verbatim — unchanged by the reason-threading."""

        class _FailingWorker(_FakeAgent):
            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                return AgentResult.failure("sandbox step 0 failed (exit=1)")

        orch = _orchestrator(
            ledger,
            worker=_FailingWorker(AgentRole.WORKER, None),
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "PASS", "findings": []}),
        )
        cid = await orch.submit(TaskRequest(goal="worker explodes"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        _, failures = await self._rejections(ledger, cid)
        assert len(failures) == 3
        for event in failures:
            assert event.payload["message"] == "sandbox step 0 failed (exit=1)"

    async def test_findings_are_bounded_and_json_safe(self, ledger: LedgerStore) -> None:
        """A model may return an unbounded, non-JSON-safe findings list; the
        ledger payload must stay small enough to remain an inline row (the
        8 KiB blob threshold) and canonical-JSON-serialisable at all."""
        from paa.ledger.events import canonical_json

        hostile = [{"rule": f"r{i}", "message": "x" * 400} for i in range(500)]
        # The opaque object leads: at the tail it would sit beyond the
        # 10-finding payload cap and the non-JSON-safe coercion would never
        # run — the exact path this test claims to pin. Up front, the
        # coercion is exercised and the cap is still asserted below.
        hostile.insert(0, {"rule": "opaque", "message": object()})
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(
                AgentRole.CRITIC,
                {"verdict": "FAIL_REJECT_RETRY", "findings": hostile, "source": "hybrid"},
            ),
        )
        cid = await orch.submit(TaskRequest(goal="hostile critic"))
        await orch.run(cid)

        critiques, failures = await self._rejections(ledger, cid)
        assert critiques and failures
        for event in critiques + failures:
            findings = event.payload["findings"]
            assert len(findings) <= 10
            assert len(canonical_json(event.payload)) < 8192

    async def test_a_deeply_nested_finding_becomes_a_placeholder(self) -> None:
        """The docstring's "no matter how deeply it nests" promise, pinned.

        A finding nested past the interpreter's recursion limit would raise
        inside the event write — the same failure the opaque-object guard
        exists to prevent — and even ``str`` on such a value recurses, so
        the guard has to answer with a bounded placeholder instead.
        """
        deep: list[Any] = []
        node: list[Any] = deep
        for _ in range(60_000):
            child: list[Any] = []
            node.append(child)
            node = child
        # Deeper than CPython's default recursion limit can walk.
        from paa.ledger.events import canonical_json

        with pytest.raises(RecursionError):
            canonical_json(deep)

        safe = _ledger_safe(deep)
        assert isinstance(safe, str)
        assert "deeply-nested" in safe
        assert len(safe) < _MAX_FINDING_CHARS


class TestTheFacade:
    async def test_the_host_mints_the_builtin_facade(self, ledger: LedgerStore) -> None:
        orch = _orchestrator(ledger)
        ctx = AgentContext(
            correlation_id=new_correlation_id(), permission_mode=PermissionMode.AUTO
        )
        facade = orch._facade(ctx)
        assert isinstance(facade, BuiltinPipelineFacade)
        assert facade.correlation_id == ctx.correlation_id
        assert facade.agent_ctx is ctx

    async def test_ungranted_capabilities_are_refused_not_broken(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(ledger)
        ctx = AgentContext(
            correlation_id=new_correlation_id(), permission_mode=PermissionMode.AUTO
        )
        facade = orch._facade(ctx)
        with pytest.raises(CapabilityNotGrantedError) as raised:
            await facade.think("what next?")
        assert raised.value.capability == "think"
        with pytest.raises(CapabilityNotGrantedError):
            await facade.use_skill("read_file", {"path": "x"})
        with pytest.raises(CapabilityNotGrantedError):
            await facade.sub_run("coder.tool-loop", {})
        # The granted door still opens: the policy stage agent answers.
        message = AgentMessage(
            task_id=new_correlation_id(),
            correlation_id=facade.correlation_id,
            sender="pipeline",
            recipient="policy_risk",
            intent=MessageType.POLICY_CHECK,
        )
        result = await facade.call_agent(AgentRole.POLICY_RISK, message, facade.agent_ctx)
        assert result.ok and result.value == {
            "decision": "STATUS_APPROVED",
            "requires_human_gate": False,
        }

    async def test_check_policy_is_grant_gated_like_every_capability(
        self, ledger: LedgerStore
    ) -> None:
        """check_policy refuses without its grant, before any stage runs.

        The one capability method that skipped its grant check would run
        the whole policy stage — gates, ``POLICY_CLEARED``, blocked
        verdicts — for a facade minted without ``POLICY_CHECK``. The
        check is the first statement now, like the other eight.
        """
        ctx = AgentContext(
            correlation_id=new_correlation_id(), permission_mode=PermissionMode.AUTO
        )
        facade = BuiltinPipelineFacade(
            _NoHost(), StageAgents(), ctx, capabilities=frozenset()
        )
        state = TaskProjection(correlation_id=str(ctx.correlation_id))
        with pytest.raises(CapabilityNotGrantedError) as raised:
            await facade.check_policy(state)
        assert raised.value.capability == "policy_check"

        # The granted door still opens, and the empty stage's early
        # return (no policy agent configured) never reaches the host.
        granted = BuiltinPipelineFacade(
            _NoHost(),
            StageAgents(),
            ctx,
            capabilities=frozenset({Capability.POLICY_CHECK}),
        )
        assert await granted.check_policy(state) is state

    async def test_a_runs_random_sequence_is_seeded_by_its_lineage(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(ledger)
        ctx = AgentContext(
            correlation_id=new_correlation_id(), permission_mode=PermissionMode.AUTO
        )
        facade = orch._facade(ctx)
        first = [await facade.random() for _ in range(4)]
        assert len(set(first)) == 4  # a sequence, not one repeated value
        # The seed is the correlation id, so a facade minted for the same
        # lineage replays the same sequence (ADR-0050's determinism aid).
        replay_facade = orch._facade(ctx)
        replayed = [await replay_facade.random() for _ in range(4)]
        assert replayed == first


class _RecordingHost:
    """A host stub: one answered gate question, every emission recorded.

    The attested-clearance path consults the gate history, then emits the
    clearance through the host — the emissions are exactly what the
    audit-trail assertions below read.
    """

    def __init__(self, gate: GateQuestion) -> None:
        self._gate = gate
        self.emits: list[tuple[EventType, dict[str, Any]]] = []

    async def gate_history(self, correlation_id: uuid.UUID) -> list[GateQuestion]:
        return [self._gate]

    def stage_question(
        self, questions: list[GateQuestion], role: AgentRole
    ) -> GateQuestion | None:
        for question in reversed(questions):
            if question.role == role.value:
                return question
        return None

    async def emit(
        self,
        correlation_id: uuid.UUID,
        event_type: EventType,
        *,
        session_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
        modality: Any = None,
        role: Any = None,
        attempt: int = 0,
        discriminator: str | None = None,
        causation_id: uuid.UUID | None = None,
    ) -> None:
        self.emits.append((event_type, dict(payload or {})))

    async def project(self, correlation_id: uuid.UUID) -> TaskProjection:
        return TaskProjection(correlation_id=str(correlation_id))


class TestTheAttestedClearancesRiskScore:
    """The human-attested clearance carries the number the policy computed.

    The attested ``POLICY_CLEARED`` reads the score out of the gate
    question's own payload — the lineage's number, recorded when the gate
    opened — and omits the key entirely when the policy recorded none: an
    unmeasured score is not a zero, and an invented ``risk_score: 0.0``
    in the audit trail is worse than a missing one.
    """

    def _facade(
        self, gate_payload: dict[str, Any]
    ) -> tuple[BuiltinPipelineFacade, _RecordingHost]:
        gate = GateQuestion(
            role=AgentRole.POLICY_RISK.value,
            discriminator="plan:1",
            answered=True,
            payload=gate_payload,
        )
        host = _RecordingHost(gate)
        ctx = AgentContext(
            correlation_id=new_correlation_id(), permission_mode=PermissionMode.AUTO
        )
        facade = BuiltinPipelineFacade(
            host,
            StageAgents(policy=_FakeAgent(AgentRole.POLICY_RISK, {})),
            ctx,
        )
        return facade, host

    async def test_the_policys_number_rides_the_attested_clearance(self) -> None:
        facade, host = self._facade({"reason": "risky", "risk_score": 0.8})
        state = TaskProjection(correlation_id=str(facade.correlation_id))
        await facade.check_policy(state)

        cleared = [
            payload
            for event_type, payload in host.emits
            if event_type is EventType.POLICY_CLEARED
        ]
        assert len(cleared) == 1
        assert cleared[0]["released_by"] == "human"
        # The score is the gate's own number, not an invented 0.0.
        assert cleared[0]["risk_score"] == 0.8

    async def test_a_gate_that_recorded_no_score_clears_without_inventing_one(
        self,
    ) -> None:
        facade, host = self._facade({"reason": "gated on judgement alone"})
        state = TaskProjection(correlation_id=str(facade.correlation_id))
        await facade.check_policy(state)

        cleared = [
            payload
            for event_type, payload in host.emits
            if event_type is EventType.POLICY_CLEARED
        ]
        assert len(cleared) == 1
        # No recorded score, no key: None means not measured, never zero.
        assert "risk_score" not in cleared[0]


class TestSlotSwap:
    async def test_swapping_the_critic_slot_changes_behaviour(self, ledger: LedgerStore) -> None:
        """P1.5's exit criterion: a stage slot swap is a behaviour change.

        A strict critic fails every step; swapping the ``critic`` slot for
        ``None`` (the built-in's "skip critique" stance) walks the very same
        plan to ``MUTATION_COMMITTED`` with no ``CRITIQUE_CONCLUDED`` event —
        a layer-2 overlay in miniature, before the overlay loader exists.
        """
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "FAIL_REJECT_RETRY", "findings": []}),
        )
        first = await orch.submit(TaskRequest(goal="strict critic"))
        outcome = await orch.run(first)
        assert outcome.phase is TaskPhase.FAILED

        orch._pipeline.stages.critic = None
        second = await orch.submit(TaskRequest(goal="no critic"))
        outcome = await orch.run(second)
        assert outcome.phase is TaskPhase.COMMITTED
        events = [e.event_type for e in await ledger.read_correlation(second)]
        assert EventType.CRITIQUE_CONCLUDED not in events
        assert EventType.MUTATION_COMMITTED in events

        # The same slot also *replaces*: a PASS critic on the orchestrator
        # whose strict critic just failed the first task walks it to commit —
        # the overlay reading of P1.5, not just the disable reading.
        orch._pipeline.stages.critic = _FakeAgent(
            AgentRole.CRITIC, {"verdict": "PASS", "findings": []}
        )
        third = await orch.submit(TaskRequest(goal="a better critic"))
        outcome = await orch.run(third)
        assert outcome.phase is TaskPhase.COMMITTED
        events = [e.event_type for e in await ledger.read_correlation(third)]
        assert EventType.CRITIQUE_CONCLUDED in events


# ---------------------------------------------------------------------------
# Issue #323's crash/recovery acceptance: a test that "records at least one
# failed attempt, resumes the same step, asserts that the subsequent attempt
# has a higher durable attempt number, increments the projection, and
# eventually reaches ABANDONED once the configured recovery ceiling is
# exhausted" — driven through the real retry loop, not just the fold.
# ---------------------------------------------------------------------------


class _DyingWorker(Agent):
    """A worker whose host process dies mid-retry (the #323 crash).

    ``fail_first`` makes the first call a genuine failed attempt — a
    structured failure the pipeline records as ``VALIDATION_FAILED``, so the
    pre-crash history carries the "at least one failed attempt" the issue's
    acceptance test requires. Every dying call raises ``CancelledError`` —
    a ``BaseException`` that slips past :meth:`Agent.run`'s ``except
    Exception`` harness the way a power cut would, so the attempt it kills
    leaves an ``EXECUTION_STARTED`` behind and no verdict at all: exactly
    the mid-retry crash the issue describes.
    """

    def __init__(self, *, fail_first: bool = False) -> None:
        super().__init__(name=AgentRole.WORKER.value)
        self.role = AgentRole.WORKER
        self._fail_first = fail_first
        self.calls = 0

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.calls += 1
        if self._fail_first and self.calls == 1:
            return AgentResult.failure("step 0 failed (exit=1)")
        raise asyncio.CancelledError


async def _step_starts(ledger: LedgerStore, cid: uuid.UUID) -> list[LedgerEvent]:
    """The lineage's EXECUTION_STARTED rows, in ledger order."""
    return [
        e
        for e in await ledger.read_correlation(cid)
        if e.event_type is EventType.EXECUTION_STARTED
    ]


class TestCrashRecoveryStepAttempts:
    async def test_a_crashed_retry_resumes_with_a_higher_durable_attempt_number(
        self, ledger: LedgerStore
    ) -> None:
        """A crash mid-retry must not restart the step's attempt numbering.

        Before #323 the resume re-ran the step from attempt 0, so the
        resumed ``EXECUTION_STARTED`` collided with the pre-crash row's
        idempotency key and the append was suppressed — the duplicate-key
        loop the issue was filed about. The persisted ``step_attempts`` map
        now offsets the retry loop, so the resumed attempt is a genuinely
        new row with a fresh key, the projection increments, and the very
        same step still completes.
        """
        orch = _orchestrator(ledger, worker=_DyingWorker(fail_first=True))
        cid = await orch.submit(TaskRequest(goal="crash mid-retry"))
        with pytest.raises(asyncio.CancelledError):
            await orch.run(cid)

        # The failed attempt is recorded (VALIDATION_FAILED, attempt 0);
        # the crash then killed attempt 1 after its start landed.
        events = [e.event_type for e in await ledger.read_correlation(cid)]
        assert EventType.VALIDATION_FAILED in events
        assert [e.attempt for e in await _step_starts(ledger, cid)] == [0, 1]
        crashed = await project(ledger, cid)
        assert crashed.phase is TaskPhase.EXECUTING
        assert crashed.step_attempts == {0: 2}

        # A snapshot of the crashed state is the durable map the resume
        # reads first — and the new-format contract (#323) keeps it a cache
        # hit, not a genesis replay.
        await ledger.save_snapshot(cid, crashed.state_version, crashed.model_dump(mode="json"))

        orch._pipeline.stages.worker = _FakeAgent(
            AgentRole.WORKER, {"patch": "", "step_index": 0}
        )
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        starts = await _step_starts(ledger, cid)
        # The resumed attempt number is higher than every durable one
        # before it, and each row's idempotency key is distinct — the
        # anti-collision property the whole fix exists to keep.
        assert [e.attempt for e in starts] == [0, 1, 2]
        assert len({e.idempotency_key for e in starts}) == 3
        resumed = await project(ledger, cid)
        assert resumed.step_attempts == {0: 3}
        assert resumed.attempts == 3

    async def test_a_crash_loop_reaches_abandoned_once_the_recovery_ceiling_is_exhausted(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """The crash-loop's end state is ABANDONED, not an infinite requeue.

        Every crash leaves the lineage resumable with one more durable
        ``EXECUTION_STARTED``, so the task-level attempt count the recovery
        ceiling reads grows with each drive. Once it reaches the configured
        ceiling the boot sweep stops re-queueing the doomed step and records
        ``TASK_ABANDONED`` — the issue's required terminal state.
        """
        orch = _orchestrator(ledger, worker=_DyingWorker(fail_first=True))
        cid = await orch.submit(TaskRequest(goal="crash loop"))
        for _ in range(2):
            with pytest.raises(asyncio.CancelledError):
                await orch.run(cid)

        # One failed attempt recorded, then three durable starts of the
        # same step: the task-level count the ceiling reads is now 3.
        assert [e.attempt for e in await _step_starts(ledger, cid)] == [0, 1, 2]
        assert (await project(ledger, cid)).attempts == 3

        report = await RecoveryEngine(
            ledger, db, requeuer=requeuer, max_attempts=3
        ).boot_sweep()

        assert report.scanned == 1
        assert report.count(RecoveryOutcome.ABANDONED) == 1
        assert requeuer.calls == [], "an abandoned lineage must not be re-queued"
        events = [e.event_type for e in await ledger.read_correlation(cid)]
        assert EventType.TASK_ABANDONED in events
        state = await project(ledger, cid)
        assert state.phase is TaskPhase.ABANDONED
        # The abandon row folds no step attempts: the step's own history
        # stays exactly what it was.
        assert state.step_attempts == {0: 3}

    async def test_a_step_that_spent_its_budget_before_resume_fails_on_resume(
        self, ledger: LedgerStore
    ) -> None:
        """The crash-after-last-attempt corner: resume refuses to pay again.

        A step whose final attempt's start landed before the crash has spent
        its whole budget without any verdict; the pre-resume guard fails the
        lineage instead of re-running it. The ``EXECUTION_FAILED`` it
        produces is the task-wide shape — no discriminator, the task-level
        attempt count — and the fold must keep that count out of the step's
        map (#323's two counters, held apart).
        """
        orch = _orchestrator(ledger, worker=_DyingWorker())
        cid = await orch.submit(TaskRequest(goal="crash after the last attempt"))
        for _ in range(3):
            with pytest.raises(asyncio.CancelledError):
                await orch.run(cid)

        assert [e.attempt for e in await _step_starts(ledger, cid)] == [0, 1, 2]
        assert (await project(ledger, cid)).step_attempts == {0: 3}

        # A healthy worker cannot rescue the step: the guard trips before a
        # fourth attempt is paid for.
        orch._pipeline.stages.worker = _FakeAgent(
            AgentRole.WORKER, {"patch": "", "step_index": 0}
        )
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        events = await ledger.read_correlation(cid)
        (failed,) = [e for e in events if e.event_type is EventType.EXECUTION_FAILED]
        assert failed.payload["step_index"] == 0
        assert failed.attempt == 3  # the task-level count, deliberately stale
        final = await project(ledger, cid)
        assert final.phase is TaskPhase.FAILED
        # The task-level count must not become the step's next attempt
        # number: the failure row carries no step discriminator, so the fold
        # leaves the step's own history alone.
        assert final.step_attempts == {0: 3}


class TestStageAgents:
    def test_every_slot_is_none_by_default(self) -> None:
        stages = StageAgents()
        assert stages.context_builder is None
        assert stages.worker_context_builder is None
        assert stages.planner is None
        assert stages.policy is None
        assert stages.worker is None
        assert stages.critic is None


class TestWorkerContextHydration:
    """Issue #413: built-in pipeline dispatches WorkerContextBuilder per step."""

    async def test_wired_worker_context_builder_hydrates_and_delivers_packet(
        self, ledger: LedgerStore, db: Any
    ) -> None:
        from paa.agents.context_agents import WorkerContextBuilder
        from paa.memory.facts import FactRepository

        repo = FactRepository(db)
        entity_id = await repo.upsert_entity("concept", "Report")
        await repo.add_fact(
            entity_id,
            "output_path",
            "reports/q3.md",
            confidence=0.95,
            domain="operational",
        )
        await repo.add_fact(
            entity_id,
            "strategy_note",
            "long horizon secret theme",
            confidence=0.95,
            domain="narrative",
        )

        received_payloads: list[dict[str, Any]] = []

        class _CapturingWorker(_FakeAgent):
            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                received_payloads.append(dict(message.payload))
                return AgentResult.success({"patch": "", "step_index": 0})

        orch = _orchestrator(
            ledger,
            worker_context_builder=WorkerContextBuilder(db=db),
            planner=_FakeAgent(
                AgentRole.STRATEGIC_PLANNER,
                {
                    "execution_steps": [
                        {
                            "index": 0,
                            "action": "write the report output_path",
                            "requires": ["output_path"],
                        }
                    ],
                    "step_requirements": {},
                },
            ),
            worker=_CapturingWorker(AgentRole.WORKER, None),
        )
        cid = await orch.submit(TaskRequest(goal="write report"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        assert len(received_payloads) == 1
        packet = received_payloads[0]["context_packet"]
        assert packet["vacant_slots"] == []
        domains = {el["memory_domain"] for el in packet["elements"]}
        assert "narrative" not in domains
        assert any("reports/q3.md" in el["content"] for el in packet["elements"])

    async def test_the_delivered_packet_reaches_the_sandbox_env(
        self, ledger: LedgerStore, db: Any
    ) -> None:
        """End to end: builder → `EXECUTION_REQUEST` → worker → child env.

        The delivery test above stops at a capturing fake worker; this one
        drives the real ``WorkerCell`` so the chain the PR's docs describe —
        hydrate, attach, consume — is asserted as one behaviour: the packet
        the builder compiled is the JSON the sandboxed step would read from
        ``PAA_WORKER_CONTEXT``.
        """
        from paa.agents.context_agents import WorkerContextBuilder
        from paa.agents.reasoning import WorkerCell
        from paa.memory.facts import FactRepository
        from paa.sandbox.dryrun_backend import DryRunSandbox

        repo = FactRepository(db)
        entity_id = await repo.upsert_entity("concept", "Report")
        await repo.add_fact(
            entity_id,
            "output_path",
            "reports/q3.md",
            confidence=0.95,
            domain="operational",
        )

        dry = DryRunSandbox()
        orch = _orchestrator(
            ledger,
            worker_context_builder=WorkerContextBuilder(db=db),
            planner=_FakeAgent(
                AgentRole.STRATEGIC_PLANNER,
                {
                    "execution_steps": [
                        {
                            "index": 0,
                            "action": "write the report output_path",
                            "requires": ["output_path"],
                        }
                    ],
                    "step_requirements": {},
                },
            ),
            worker=WorkerCell(sandbox=dry),
        )
        cid = await orch.submit(TaskRequest(goal="write report"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        packet = json.loads(dry.last_invocation["env"]["PAA_WORKER_CONTEXT"])
        assert packet["vacant_slots"] == []
        assert any("reports/q3.md" in el["content"] for el in packet["elements"])

    async def test_hydration_required_refuses_step_before_worker_runs(
        self, ledger: LedgerStore, db: Any
    ) -> None:
        from paa.agents.context_agents import WorkerContextBuilder

        worker_called = False

        class _SpyWorker(_FakeAgent):
            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                nonlocal worker_called
                worker_called = True
                return AgentResult.success({"patch": "", "step_index": 0})

        orch = _orchestrator(
            ledger,
            worker_context_builder=WorkerContextBuilder(db=db),
            planner=_FakeAgent(
                AgentRole.STRATEGIC_PLANNER,
                {
                    "execution_steps": [
                        {
                            "index": 0,
                            "action": "call external api",
                            "requires": ["api_endpoint"],
                        }
                    ],
                    "step_requirements": {},
                },
            ),
            worker=_SpyWorker(AgentRole.WORKER, None),
        )
        cid = await orch.submit(TaskRequest(goal="call api"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        assert not worker_called
        events = await ledger.read_correlation(cid)
        assert not any(e.event_type is EventType.EXECUTION_STARTED for e in events)
        failed = [e for e in events if e.event_type is EventType.EXECUTION_FAILED]
        assert len(failed) == 1
        assert failed[0].payload.get("hydration_required") is True
        assert failed[0].payload.get("vacant_slots") == ["api_endpoint"]

    async def test_narrative_leak_refuses_step_before_worker_runs(
        self, ledger: LedgerStore
    ) -> None:
        from collections.abc import Iterable, Sequence

        from paa.agents.context_agents import WorkerContextBuilder
        from paa.context.gatherer import (
            BoundedContextGatherer,
            ContextElement,
            ContextPacket,
        )

        class _LeakyGatherer(BoundedContextGatherer):
            def compile_worker_packet(
                self,
                hot_facts: Iterable[ContextElement],
                semantic_matches: Iterable[ContextElement],
                required_slots: Sequence[str],
                *,
                token_ceiling: int | None = None,
            ) -> ContextPacket:
                return ContextPacket(
                    elements=(
                        ContextElement(
                            id="leak-1",
                            content="secret strategy",
                            memory_domain="narrative",
                        ),
                    ),
                    density=1.0,
                    allocated_tokens=8,
                    routing_directive="PROCEED_TO_PLANNER",
                    pollution_ratio=0.0,
                    utility_score=0.5,
                    entropy=0.0,
                    token_ceiling=1000,
                )

        worker_called = False

        class _SpyWorker(_FakeAgent):
            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                nonlocal worker_called
                worker_called = True
                return AgentResult.success({"patch": "", "step_index": 0})

        orch = _orchestrator(
            ledger,
            worker_context_builder=WorkerContextBuilder(gatherer=_LeakyGatherer()),
            worker=_SpyWorker(AgentRole.WORKER, None),
        )
        cid = await orch.submit(TaskRequest(goal="leak test"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        assert not worker_called
        events = await ledger.read_correlation(cid)
        assert not any(e.event_type is EventType.EXECUTION_STARTED for e in events)
        failed = [e for e in events if e.event_type is EventType.EXECUTION_FAILED]
        assert len(failed) == 1
        assert "narrative memory leaked" in str(failed[0].payload)



def test_resource_usage_payload_keeps_only_finite_non_negative_rss() -> None:
    from types import SimpleNamespace

    from paa.pipelines.builtin import _resource_usage_payload

    measured = _resource_usage_payload(
        SimpleNamespace(telemetry={"peak_rss_mb": 12.5})
    )
    assert measured == {
        "peak_rss_mb": 12.5,
        "availability": "measured",
        "source": "sandbox_watchdog",
    }

    for value in (None, True, -1, 10**10000, float("nan"), float("inf"), "12.5"):
        unavailable = _resource_usage_payload(
            SimpleNamespace(telemetry={"peak_rss_mb": value})
        )
        assert unavailable["peak_rss_mb"] is None
        assert unavailable["availability"] == "not_reported"


def test_resource_usage_payload_carries_the_backend_fact_additively() -> None:
    """#87: the step rows name the sandbox the step actually ran on.

    The two new keys ride only when telemetry carries them — an older row or
    an agent that reports no sandbox facts keeps exactly the three keys it
    always had, which is what keeps the step rollup treating backend-less
    rows as executed.
    """
    from types import SimpleNamespace

    from paa.pipelines.builtin import _resource_usage_payload

    carried = _resource_usage_payload(
        SimpleNamespace(
            telemetry={
                "peak_rss_mb": 12.5,
                "backend": "dryrun",
                "isolation_level": "NONE",
            }
        )
    )
    assert carried == {
        "peak_rss_mb": 12.5,
        "availability": "measured",
        "source": "sandbox_watchdog",
        "backend": "dryrun",
        "isolation_level": "NONE",
    }

    # Non-string junk is dropped, never interpolated into the ledger row.
    junk = _resource_usage_payload(
        SimpleNamespace(telemetry={"backend": 7, "isolation_level": None})
    )
    assert "backend" not in junk
    assert "isolation_level" not in junk
