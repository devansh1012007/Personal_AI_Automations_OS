"""Orchestrator lifecycle, driven with fake agents.

The integration suite proves the orchestrator against the *real* agents; these
tests isolate its control logic with fakes, so a failure points at the
orchestrator rather than at a collaborator. They assert the properties that make
it a control plane: the **exact** event sequence, retry-then-fail,
resume-skips-done, and human-gate handling.

Why the event sequence is asserted as an **exact list** and not as a
subsequence: a subsequence check tolerates an event in the wrong place, an
extra event between two that matter, and an event that never appears at all —
as long as the handful that *are* checked keep their relative order. That is
what the previous assertion did, and it is why a phase transition that emitted
the wrong event (or two) could not be seen. The list is the trace; the trace is
the contract.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from paa.agents.base import (
    Agent,
    AgentContext,
    AgentMessage,
    AgentResult,
    MessageType,
)
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.agents.policy import PolicyRiskAgent
from paa.agents.reasoning import TaskRouter, WorkerCell
from paa.config import QueueSettings
from paa.core.types import (
    AgentRole,
    ComplexityModality,
    CorrelationId,
    EventType,
    PermissionMode,
)
from paa.ledger.events import LedgerEvent, compute_idempotency_key
from paa.ledger.mandate import (
    Mandate,
    MandateBasis,
    PolicyVersion,
    RequesterAsserted,
    Scope,
)
from paa.ledger.replay import TaskPhase, project
from paa.ledger.store import LedgerStore
from paa.sandbox.dryrun_backend import DryRunSandbox
from paa.storage.queue import SqliteMessageQueue, StreamName
from paa.storage.relational.database import Database


class _FakeAgent(Agent):
    """An agent that returns a canned value, or fails a set number of times."""

    def __init__(self, role: AgentRole, value: Any, *, fail_times: int = 0) -> None:
        super().__init__(name=role.value)
        self.role = role
        self._value = value
        self._fail_times = fail_times
        self.call_count = 0

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.call_count += 1
        if self.call_count <= self._fail_times:
            return AgentResult.failure("scripted failure")
        return AgentResult.success(self._value)


def _orchestrator(
    ledger: LedgerStore,
    policy_profile: Any = None,
    permission_mode: PermissionMode = PermissionMode.AUTO,
    queue: Any = None,
    **agent_overrides: Any,
) -> ChiefOrchestrator:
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
    # Every agent slot is passed by name rather than splatted from a dict. A
    # splat of a single-typed dict into a signature whose keywords have
    # *different* types is unverifiable — and a slot omitted here would be
    # silently dropped, taking the override with it.
    return ChiefOrchestrator(
        ledger,
        context_builder=agents.get("context_builder"),
        worker_context_builder=agents.get("worker_context_builder"),
        planner=agents.get("planner"),
        policy=agents.get("policy"),
        worker=agents.get("worker"),
        critic=agents.get("critic"),
        router=agents.get("router"),
        queue=queue,
        permission_mode=permission_mode,
        policy_profile=policy_profile,
    )


async def _events(ledger: LedgerStore, cid: Any) -> list[EventType]:
    return [e.event_type for e in await ledger.read_correlation(cid)]


class TestExactEventSequence:
    """The orchestrator's ledger trace, asserted as an exact list.

    Every event the orchestrator writes is part of the contract: the ledger is
    the runtime's only source of truth, and every derived view — the phase
    projection, the dashboard, the recovery sweep — is rebuilt from these rows.
    An event that appears where it should not, or fails to appear at all, is a
    defect in the audit spine even when the task still ends up committed.
    """

    async def test_happy_path_emits_the_exact_event_sequence(self, ledger: LedgerStore) -> None:
        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="do a thing"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        assert await _events(ledger, cid) == [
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

    async def test_failure_path_emits_the_exact_event_sequence(self, ledger: LedgerStore) -> None:
        """The critic rejects every attempt, so the step exhausts its budget.

        Every attempt of the step is fully recorded: ``_critique`` (in
        ``pipelines/builtin.py``) emits ``CRITIQUE_CONCLUDED`` with
        ``attempt=attempt``, mirroring the ``EXECUTION_STARTED``/
        ``VALIDATION_FAILED`` siblings, so each attempt contributes its own
        critique before its ``VALIDATION_FAILED`` — three critiques for three
        attempts, not one collapsed row. The old trace carried one
        ``CRITIQUE_CONCLUDED`` because the emit dropped ``attempt=`` and the
        ledger's idempotency key swallowed the retries' verdicts; that data
        loss contradicted ADR-0008's own rule that an attempt is a
        first-class ledger dimension, and the repaired contract is pinned by
        :meth:`test_a_retried_step_records_a_critique_per_attempt`.
        """
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "FAIL_REJECT_RETRY", "findings": []}),
        )
        cid = await orch.submit(TaskRequest(goal="critic says no"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.VALIDATION_FAILED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.VALIDATION_FAILED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.VALIDATION_FAILED,
            EventType.EXECUTION_FAILED,
        ]

    async def test_block_path_emits_the_exact_event_sequence(self, ledger: LedgerStore) -> None:
        """A refused plan stops before the worker is ever started."""
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {"decision": "STATUS_BLOCKED", "reason": "nope", "anti_goal_match": False},
            ),
        )
        cid = await orch.submit(TaskRequest(goal="dangerous"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.BLOCKED
        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_BLOCKED,
        ]

    async def test_anti_goal_block_emits_the_exact_event_sequence(
        self, ledger: LedgerStore
    ) -> None:
        """An anti-goal match is a *security* event, not a policy event.

        The two are different event types on purpose: a caller that wants to
        know "was this task refused because it matched an anti-goal?" must be
        able to tell it apart from an ordinary refusal, and the event type is
        what it can tell on.
        """
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {"decision": "STATUS_BLOCKED", "reason": "anti-goal", "anti_goal_match": True},
            ),
        )
        cid = await orch.submit(TaskRequest(goal="exfiltrate"))
        await orch.run(cid)

        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.SECURITY_VIOLATION,
        ]

    async def test_gate_path_emits_the_exact_event_sequence(self, ledger: LedgerStore) -> None:
        """The policy gate parks the task; only a human may release it."""
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {"decision": "STATUS_APPROVED", "requires_human_gate": True, "reason": "confirm"},
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.AWAITING_HUMAN
        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.AWAITING_HUMAN_ATTESTATION,
        ]

        # The human's answer is the last event, and it is the only one that
        # can release the task.
        await orch.clear_human_gate(cid, approved=True)
        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.AWAITING_HUMAN_ATTESTATION,
            EventType.HUMAN_GATE_CLEARED,
        ]

    async def test_the_released_gate_path_emits_the_exact_event_sequence(
        self, ledger: LedgerStore
    ) -> None:
        """The policy gate, answered, and the task carried on.

        The list has one event the pre-fix list did not: ``POLICY_CLEARED``.
        The pre-fix trace had none, because the policy stage's clearance was
        never written down — the second ``AWAITING_HUMAN_ATTESTATION`` was
        swallowed by the ledger's idempotency key, so the stage "cleared" by
        way of a question that was never asked. The stage's decision is now
        recorded, and its payload says who made it (``released_by: human``).

        The discriminator changes the gate event's **key**; it does not add,
        remove or reorder an event. This list is the trace, and the trace is
        the contract.
        """
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "confirm",
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.AWAITING_HUMAN_ATTESTATION,
            EventType.HUMAN_GATE_CLEARED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.EXECUTION_COMPLETED,
            EventType.MUTATION_COMMITTED,
        ]

    async def test_a_retried_step_records_a_critique_per_attempt(
        self, ledger: LedgerStore
    ) -> None:
        """A retried step records a critique per attempt, not one collapsed row.

        ``pipelines/builtin.py::_critique`` emits ``CRITIQUE_CONCLUDED`` with
        ``attempt=attempt`` (mirroring the ``EXECUTION_STARTED``/
        ``VALIDATION_FAILED`` siblings), so every attempt of the same step
        gets its own ledger idempotency key — ``correlation | event_type |
        attempt | discriminator`` — and the store keeps all three verdicts.

        A regression that drops the ``attempt=`` restores the old collapse:
        retries 1 and 2 land on attempt 0's key, are suppressed as
        duplicates, and the audit trail again says the step failed without
        what the critic said about those retries — the data-loss defect the
        exact-list pin used to enshrine as contract. That regression fails
        here instead of passing silently.
        """
        orch = _orchestrator(
            ledger,
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "FAIL_REJECT_RETRY", "findings": []}),
        )
        cid = await orch.submit(TaskRequest(goal="critic says no"))
        await orch.run(cid)
        events = await ledger.read_correlation(cid)

        starts = [e for e in events if e.event_type is EventType.EXECUTION_STARTED]
        critiques = [e for e in events if e.event_type is EventType.CRITIQUE_CONCLUDED]
        failures = [e for e in events if e.event_type is EventType.VALIDATION_FAILED]

        assert [e.attempt for e in starts] == [0, 1, 2]
        assert [e.attempt for e in failures] == [0, 1, 2]
        # One critique per attempt, each under its own key: dropping the
        # ``attempt=`` in _critique collapses these onto attempt 0's key.
        assert [e.attempt for e in critiques] == [0, 1, 2]
        assert [e.idempotency_key for e in critiques] == [
            compute_idempotency_key(
                cid, EventType.CRITIQUE_CONCLUDED, attempt=attempt, discriminator="step-0"
            )
            for attempt in (0, 1, 2)
        ]


class TestHardStopEscalation:
    """``HARD_STOP_ESCALATE_TO_USER`` is a stop, not a note (ADR-0034).

    The context builder asks for a human when the context is too thin to
    plan from. The directive's name says the task *stops*; before ADR-0034 the
    orchestrator wrote the escalation event and then carried on through
    ``PLAN_COMPILED → POLICY_CLEARED → EXECUTION_STARTED → MUTATION_COMMITTED``,
    so the escalation was advisory where its name says it is a stop.
    """

    def _escalating_orchestrator(
        self, ledger: LedgerStore, builder: Agent
    ) -> ChiefOrchestrator:
        return _orchestrator(ledger, context_builder=builder)

    async def test_the_escalation_parks_the_task(self, ledger: LedgerStore) -> None:
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": ["slot_a"]},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.AWAITING_HUMAN
        assert outcome.ok is False
        events = await _events(ledger, cid)
        assert events == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.AWAITING_HUMAN_ATTESTATION,
        ]
        # The two events that would mean the task went ahead anyway.
        assert EventType.EXECUTION_STARTED not in events
        assert EventType.MUTATION_COMMITTED not in events

    async def test_the_escalation_records_the_directive_it_parked_on(
        self, ledger: LedgerStore
    ) -> None:
        """The ledger says *which* question was asked, not just that a gate
        opened. The policy gate and the context escalation are the same event
        type; only the payload distinguishes them."""
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": ["slot_a"]},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)

        events = await ledger.read_correlation(cid)
        escalation = events[-1]
        assert escalation.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        assert escalation.payload["directive"] == "HARD_STOP_ESCALATE_TO_USER"
        assert escalation.payload["vacant_slots"] == ["slot_a"]

        # The projection carries the reason, so a scheduler can see why the
        # task is parked without reading the raw event.
        state = await project(ledger, cid)
        assert state.phase is TaskPhase.AWAITING_HUMAN
        assert state.awaiting_reason == "insufficient context density"

    async def test_the_task_resumes_only_after_the_gate_is_cleared(
        self, ledger: LedgerStore
    ) -> None:
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": []},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)

        # Until a human rules, the task stays parked — re-running it must not
        # walk past the gate.
        again = await orch.run(cid)
        assert again.phase is TaskPhase.AWAITING_HUMAN
        assert EventType.MUTATION_COMMITTED not in await _events(ledger, cid)

        await orch.clear_human_gate(cid, approved=True)
        resumed = await orch.run(cid)

        assert resumed.phase is TaskPhase.COMMITTED
        assert resumed.ok is True
        assert await _events(ledger, cid) == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.AWAITING_HUMAN_ATTESTATION,
            EventType.HUMAN_GATE_CLEARED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.CRITIQUE_CONCLUDED,
            EventType.EXECUTION_COMPLETED,
            EventType.MUTATION_COMMITTED,
        ]

    async def test_a_human_answer_is_asked_once(self, ledger: LedgerStore) -> None:
        """The context builder is not asked the same question twice.

        Re-running the builder after the human has ruled would raise the same
        directive and park the task again — the human's answer would be
        overwritten by the question they had already answered.
        """
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": []},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)
        assert builder.call_count == 1

        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)
        assert builder.call_count == 1, "the context builder was asked again after a human ruled"

    async def test_an_unanswered_escalation_cannot_be_walked_past(
        self, ledger: LedgerStore
    ) -> None:
        """A second run must not turn an open question into a pass.

        The context builder's answer can change between two runs — the memory
        store may have filled a slot, so the density rises and the directive
        becomes ``PROCEED_TO_PLANNER``. If the builder were asked again while
        the escalation was still unanswered, it would emit a fresh
        ``CONTEXT_HYDRATED``, the projection would leave ``AWAITING_HUMAN``,
        and the task would plan and commit **without anyone having been
        asked**. The gate has to hold until a human answers it, whatever the
        builder says in the meantime.
        """

        class _BuilderThatChangesItsMind(Agent):
            """Escalates once; then claims everything is fine."""

            def __init__(self) -> None:
                super().__init__(name=AgentRole.CONTEXT_BUILDER_PLANNER.value)
                self.role = AgentRole.CONTEXT_BUILDER_PLANNER
                self.call_count = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.call_count += 1
                if self.call_count == 1:
                    return AgentResult.success(
                        {
                            "routing_directive": "HARD_STOP_ESCALATE_TO_USER",
                            "vacant_slots": ["slot_a"],
                        }
                    )
                return AgentResult.success(
                    {"routing_directive": "PROCEED_TO_PLANNER", "vacant_slots": []}
                )

        builder = _BuilderThatChangesItsMind()
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)
        assert (await project(ledger, cid)).phase is TaskPhase.AWAITING_HUMAN

        again = await orch.run(cid)

        assert again.phase is TaskPhase.AWAITING_HUMAN
        assert builder.call_count == 1, "the builder was asked again while the gate was open"
        events = await _events(ledger, cid)
        assert EventType.CONTEXT_HYDRATED not in events
        assert EventType.EXECUTION_STARTED not in events
        assert EventType.MUTATION_COMMITTED not in events

    async def test_a_rejected_escalation_blocks_the_task(self, ledger: LedgerStore) -> None:
        """A human who says no ends the lineage — it does not resume."""
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": []},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)

        await orch.clear_human_gate(cid, approved=False)
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.BLOCKED
        events = await _events(ledger, cid)
        assert EventType.HUMAN_GATE_REJECTED in events
        assert EventType.EXECUTION_STARTED not in events
        assert EventType.MUTATION_COMMITTED not in events

    async def test_a_parked_task_is_not_resumable_by_recovery(
        self, ledger: LedgerStore
    ) -> None:
        """A crash must never be read as consent.

        ``TaskPhase.AWAITING_HUMAN`` is deliberately excluded from the
        resumable phases, so a restart leaves the task parked rather than
        re-queueing it.
        """
        builder = _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": []},
        )
        orch = self._escalating_orchestrator(ledger, builder)
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        await orch.run(cid)

        state = await project(ledger, cid)
        assert state.phase is TaskPhase.AWAITING_HUMAN
        assert state.needs_recovery is False
        assert state.phase.is_resumable is False


class TestGateIdentity:
    """A gate request has an identity, so two questions are two records (F-1).

    ``AWAITING_HUMAN_ATTESTATION`` is the ledger's one event type for "a
    human has to rule". The ledger's idempotency key is ``correlation |
    event_type | attempt | discriminator``
    (``ledger/events.py::compute_idempotency_key``), so a gate request that
    carries neither an attempt nor a discriminator hashes to the **same** key
    as every other gate request in the lineage. The second request is then
    suppressed as a duplicate: the projection never sees it, the
    orchestrator sees no pending gate, and the task carries on to
    ``MUTATION_COMMITTED`` with the second question unanswered.

    Measured against the pre-fix sources: a task that parks on the context
    builder's question, is answered by a human, resumes, and then meets the
    policy agent's question ends ``COMMITTED`` with **one** gate event in the
    ledger and a ``ledger.duplicate_suppressed`` line for the second. The
    audit trail says the policy never asked.

    The fix gives the question an identity at the emit site: the stage that
    asked, and which question of that stage it is. The two properties that
    identity has to hold are tested here — *distinct* across different
    questions, and *stable* across a redelivery of the same one.
    """

    def _escalating_builder(self) -> _FakeAgent:
        return _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": ["slot_a"]},
        )

    def _gating_policy(self) -> _FakeAgent:
        return _FakeAgent(
            AgentRole.POLICY_RISK,
            {
                "decision": "STATUS_APPROVED",
                "requires_human_gate": True,
                "reason": "step exceeds the always-gate risk profile",
            },
        )

    async def test_a_second_gate_in_one_lineage_is_recorded_and_parks_the_task(
        self, ledger: LedgerStore
    ) -> None:
        """The reviewer's measurement, as a test.

        A task parks on the context builder's question, a human answers it,
        the task resumes — and then the policy agent asks its own question.
        That second question must be **recorded** and must park the task
        again. Before the fix it was swallowed by the ledger's idempotency
        key and the task committed with the policy's risk gate unanswered.
        """
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=self._gating_policy(),
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))

        first = await orch.run(cid)
        assert first.phase is TaskPhase.AWAITING_HUMAN

        # A human answers the first question, and the task resumes.
        await orch.clear_human_gate(cid, approved=True)
        second = await orch.run(cid)

        # The policy agent's question is a *second* question, and it parks.
        assert second.phase is TaskPhase.AWAITING_HUMAN
        assert second.ok is False

        events = await ledger.read_correlation(cid)
        gates = [e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]
        assert len(gates) == 2, "the second gate request was swallowed by the ledger"
        assert [g.agent_role for g in gates] == [
            AgentRole.CONTEXT_BUILDER_PLANNER.value,
            AgentRole.POLICY_RISK.value,
        ]
        assert EventType.MUTATION_COMMITTED not in [e.event_type for e in events]

    async def test_each_gate_question_carries_its_own_identity(
        self, ledger: LedgerStore
    ) -> None:
        """The two questions are distinguishable, and each names its stage.

        The discriminator is the question's identity, and it is what the
        ledger's key is built from. It says which stage asked, so an
        operator reading the raw ledger can tell a context-density
        escalation from a policy approval request without knowing the emit
        site.
        """
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=self._gating_policy(),
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        events = await ledger.read_correlation(cid)
        gates = [e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]

        assert all(g.discriminator for g in gates), "a gate request carries no discriminator"
        assert len({g.discriminator for g in gates}) == 2, "the two questions share an identity"
        assert AgentRole.CONTEXT_BUILDER_PLANNER.value in (gates[0].discriminator or "")
        assert AgentRole.POLICY_RISK.value in (gates[1].discriminator or "")

        # The two questions have two different ledger keys, which is the
        # whole mechanism: the key is what the store deduplicates on.
        assert gates[0].idempotency_key != gates[1].idempotency_key

    async def test_a_release_names_the_question_it_answers(
        self, ledger: LedgerStore
    ) -> None:
        """"The gate" is ambiguous as soon as a lineage has asked twice.

        The release carries the discriminator of the question it answers, so
        the ledger says which of the two questions the human ruled on, and
        the two releases cannot collide on the idempotency key either.
        """
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=self._gating_policy(),
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)

        events = await ledger.read_correlation(cid)
        gates = [e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]
        releases = [e for e in events if e.event_type is EventType.HUMAN_GATE_CLEARED]

        assert len(releases) == 2
        assert [r.discriminator for r in releases] == [g.discriminator for g in gates]
        assert releases[0].idempotency_key != releases[1].idempotency_key

    async def test_a_task_parked_on_a_second_gate_is_not_walked_past(
        self, ledger: LedgerStore
    ) -> None:
        """The human-only rule survives the fix.

        Re-running a task whose second gate is open must not carry on, and
        nothing in the automated path may clear a gate: the only release in
        the lineage is the one a human asked for. Before the fix this task
        committed — the second gate had been swallowed, so the orchestrator
        saw no pending gate at all.
        """
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=self._gating_policy(),
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        again = await orch.run(cid)

        assert again.phase is TaskPhase.AWAITING_HUMAN
        types = await _events(ledger, cid)
        assert EventType.MUTATION_COMMITTED not in types
        assert EventType.EXECUTION_STARTED not in types
        # Exactly one release: the human's. The automated path wrote none.
        raw = await ledger.read_correlation(cid)
        cleared = [e for e in raw if e.event_type is EventType.HUMAN_GATE_CLEARED]
        assert len(cleared) == 1, "something in the automated path cleared a gate"
        assert len([e for e in raw if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]) == 2

    async def test_an_answered_gate_does_not_block_the_task(self, ledger: LedgerStore) -> None:
        """A gate that was opened *and answered* releases the task.

        And the policy agent is not consulted a second time: the human's
        answer is the decision, and asking again would ask the human the
        same question twice — the loop ADR-0034 records. Before the fix the
        agent was consulted again and the second gate was swallowed by the
        ledger, so the task only moved on because the policy agent happened
        to be deterministic.
        """
        policy = self._gating_policy()
        orch = _orchestrator(ledger, policy=policy)
        cid = await orch.submit(TaskRequest(goal="needs approval"))

        parked = await orch.run(cid)
        assert parked.phase is TaskPhase.AWAITING_HUMAN

        await orch.clear_human_gate(cid, approved=True)
        resumed = await orch.run(cid)

        assert resumed.phase is TaskPhase.COMMITTED
        assert policy.call_count == 1, "the policy agent was consulted again after a human ruled"

    async def test_a_redelivery_of_the_same_gate_request_is_suppressed(
        self, ledger: LedgerStore
    ) -> None:
        """The same request, delivered twice, is one question.

        At-least-once delivery is the ledger's own premise: "an at-least-once
        transport may deliver the same logical event twice; the second write
        is suppressed rather than duplicated" (``ledger/store.py``). Two
        workers picking up the same task both ask the builder the same
        question and both write the answer — the store must recognise the
        second write as the same request, so the human is asked once and the
        audit trail says once.

        The barrier in the builder makes the interleaving deterministic:
        both orchestrators have read the lineage before either writes, so
        both write the *same* request. A discriminator that minted a fresh
        identity per write would record two questions here, and the human
        would be asked the same thing twice.
        """
        builder = _BarrierBuilder(parties=2)
        first = _orchestrator(ledger, context_builder=builder)
        second = _orchestrator(ledger, context_builder=builder)
        cid = await first.submit(TaskRequest(goal="needs a human"))

        await asyncio.gather(first.run(cid), second.run(cid))

        events = await ledger.read_correlation(cid)
        gates = [e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION]
        assert len(gates) == 1, "the same gate request was recorded twice"

    async def test_the_gate_request_minted_for_a_question_is_the_same_request(
        self, ledger: LedgerStore
    ) -> None:
        """The identity is minted from the *request*, not from a counter.

        This one reaches into the emit site on purpose. The public flow
        cannot re-enter it — a stage does not ask again while its question
        is open — so the property the fix rests on is only observable where
        the identity is minted. Two properties, both required:

        * the same question asked twice is the **same** request, so the
          ledger suppresses the second (a counter that moved on every write
          would record two questions and ask the human the same thing twice);
        * a genuinely new question from the same stage is a **different**
          request, so the ledger records it (this is what the second gate in
          a lineage is).
        """
        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        ctx = AgentContext(
            correlation_id=cid,
            modality=ComplexityModality.STANDARD,
            permission_mode=PermissionMode.AUTO,
        )

        # The same request, delivered twice.
        await orch._open_gate(ctx, AgentRole.POLICY_RISK, {"reason": "confirm"})
        await orch._open_gate(ctx, AgentRole.POLICY_RISK, {"reason": "confirm"})

        gates = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert len(gates) == 1, "the same request was recorded twice"

        # A human answers it, and the same stage asks a *new* question.
        await orch.clear_human_gate(cid, approved=True)
        await orch._open_gate(ctx, AgentRole.POLICY_RISK, {"reason": "confirm again"})

        gates = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert len(gates) == 2, "the new question was swallowed"
        assert gates[1].discriminator != gates[0].discriminator

    async def test_the_open_policy_gate_holds_the_task_against_a_policy_agent_that_changes_its_mind(
        self, ledger: LedgerStore
    ) -> None:
        """A gate that is open is a gate that is waiting.

        The policy agent's verdict can change between two runs — a rule
        table moved, a threshold moved. If the agent were consulted again
        while its question was unanswered and it now said "approved", the
        task would walk past a gate no human had ever seen. The question
        stands until a human answers it, whatever the agent says in the
        meantime.
        """
        policy = _PolicyThatChangesItsMind()
        orch = _orchestrator(ledger, policy=policy)
        cid = await orch.submit(TaskRequest(goal="needs approval"))

        parked = await orch.run(cid)
        assert parked.phase is TaskPhase.AWAITING_HUMAN

        again = await orch.run(cid)

        assert again.phase is TaskPhase.AWAITING_HUMAN
        assert policy.call_count == 1, "the policy agent was asked again while its gate was open"
        events = await _events(ledger, cid)
        assert EventType.POLICY_CLEARED not in events
        assert EventType.MUTATION_COMMITTED not in events

    async def test_the_policy_stage_does_not_consult_its_agent_while_its_question_is_open(
        self, ledger: LedgerStore
    ) -> None:
        """The precise guard, under the coarse one.

        ``run()`` also checks the task's phase after every stage, and that
        check fires first — a parked task stops there. Underneath it, each
        stage consults **its own** question before it consults its agent: a
        stage whose question is open does not ask again, because a second
        opinion is not an answer and must never replace a question for a
        human with a clearance no human saw.

        The stage is driven directly here, because the coarse check makes
        the branch unreachable through ``run()`` — the phase is
        ``AWAITING_HUMAN`` whenever the gate event is the last event, which
        is the only shape the current pipeline writes.
        """
        policy = self._gating_policy()
        orch = _orchestrator(ledger, policy=policy)
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)
        assert policy.call_count == 1

        state = await project(ledger, cid)
        ctx = AgentContext(
            correlation_id=cid,
            modality=ComplexityModality.STANDARD,
            permission_mode=PermissionMode.AUTO,
        )
        held = await orch._check_policy(state, ctx)

        assert policy.call_count == 1, "the policy agent was asked while its question was open"
        assert held.phase is TaskPhase.AWAITING_HUMAN
        assert held.policy_decision is None, "the gate was cleared without a human"

    async def test_the_release_resumes_the_task_where_it_parked(self, ledger: LedgerStore) -> None:
        """The release path and the phase map agree.

        The context builder parks *during hydration*, so the task has not
        planned when a human rules: the phase it resumes at is ``PLANNING``,
        the one the phase map puts a hydrated context in. The policy agent
        parks during the review, so its task resumes at ``EXECUTING`` — where
        a cleared policy leaves it.

        The release therefore names the phase the task was working towards,
        rather than asserting a phase the task had not reached.
        """
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=self._gating_policy(),
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))
        await orch.run(cid)

        await orch.clear_human_gate(cid, approved=True)
        assert (await project(ledger, cid)).phase is TaskPhase.PLANNING

        # The task resumes, and the policy stage's own gate parks it again.
        await orch.run(cid)
        assert (await project(ledger, cid)).phase is TaskPhase.AWAITING_HUMAN

        await orch.clear_human_gate(cid, approved=True)
        assert (await project(ledger, cid)).phase is TaskPhase.EXECUTING

    async def test_a_rejected_gate_ends_the_lineage(self, ledger: LedgerStore) -> None:
        """A human who says no ends the lineage — it does not resume."""
        orch = _orchestrator(ledger, policy=self._gating_policy())
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)

        await orch.clear_human_gate(cid, approved=False)
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.BLOCKED
        events = await _events(ledger, cid)
        assert EventType.HUMAN_GATE_REJECTED in events
        assert EventType.MUTATION_COMMITTED not in events


class _BarrierBuilder(Agent):
    """A context builder that waits until every caller has asked it.

    The barrier is what makes a concurrent delivery deterministic: each
    caller has read the lineage (and found no open question) before any of
    them writes the gate, so all of them write the *same* request.
    """

    def __init__(self, parties: int) -> None:
        super().__init__(name=AgentRole.CONTEXT_BUILDER_PLANNER.value)
        self.role = AgentRole.CONTEXT_BUILDER_PLANNER
        self._parties = parties
        self._arrived = 0
        self._all_arrived = asyncio.Event()

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self._arrived += 1
        if self._arrived >= self._parties:
            self._all_arrived.set()
        await self._all_arrived.wait()
        return AgentResult.success(
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": []}
        )


class _PolicyThatChangesItsMind(Agent):
    """Asks for a human the first time; approves the second.

    The policy agent's verdict is not a constant — a rule table moved, a
    threshold moved — so a second consult can disagree with the first. A
    question that is open must survive that.
    """

    def __init__(self) -> None:
        super().__init__(name=AgentRole.POLICY_RISK.value)
        self.role = AgentRole.POLICY_RISK
        self.call_count = 0

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.call_count += 1
        if self.call_count == 1:
            return AgentResult.success(
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "step exceeds the always-gate risk profile",
                }
            )
        return AgentResult.success(
            {"decision": "STATUS_APPROVED", "requires_human_gate": False, "risk_score": 0.0}
        )


class TestRetry:
    async def test_worker_retries_then_succeeds(self, ledger: LedgerStore) -> None:
        orch = _orchestrator(
            ledger,
            worker=_FakeAgent(AgentRole.WORKER, {"patch": ""}, fail_times=1),
        )
        cid = await orch.submit(TaskRequest(goal="flaky"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        # One VALIDATION_FAILED (the failed attempt) then success.
        assert EventType.VALIDATION_FAILED in await _events(ledger, cid)

    async def test_retry_exhaustion_fails_the_task(self, ledger: LedgerStore) -> None:
        orch = _orchestrator(
            ledger,
            worker=_FakeAgent(AgentRole.WORKER, {"patch": ""}, fail_times=99),
        )
        cid = await orch.submit(TaskRequest(goal="always fails"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.FAILED
        assert EventType.MUTATION_COMMITTED not in await _events(ledger, cid)


class TestHumanGate:
    async def test_gate_parks_then_clears(self, ledger: LedgerStore) -> None:
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {"decision": "STATUS_APPROVED", "requires_human_gate": True, "reason": "confirm"},
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        outcome = await orch.run(cid)
        assert outcome.phase is TaskPhase.AWAITING_HUMAN

        # A human clears it. Only this external call can.
        state = await orch.clear_human_gate(cid, approved=True)
        assert state.phase is not TaskPhase.AWAITING_HUMAN
        assert EventType.HUMAN_GATE_CLEARED in await _events(ledger, cid)

    async def test_clearing_a_non_gated_task_raises(self, ledger: LedgerStore) -> None:
        from paa.core.errors import PaaError

        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="x"))
        with pytest.raises(PaaError, match="not awaiting"):
            await orch.clear_human_gate(cid, approved=True)


class _RecordingQueue:
    """An enqueue-only queue double that records what landed on it.

    ``ChiefOrchestrator``'s queue slot is injected untyped and the guarded
    re-queue is resolved structurally (the ``Requeuer`` protocol only
    promises ``enqueue``), so a double without ``requeue_if_absent`` exercises
    the plain-enqueue fallback the real backends never take. ``claim``
    returns nothing — the double's runs are driven by hand, as the unit
    suites always have.
    """

    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict[str, Any], str]] = []

    async def enqueue(
        self, stream: str, payload: dict[str, Any], *, correlation_id: str | None = None
    ) -> None:
        self.enqueued.append((stream, payload, correlation_id or ""))

    async def depth(self, stream: str) -> int:
        return len(self.enqueued)


class _FailingGuardedQueue(_RecordingQueue):
    """A double whose guarded re-queue raises — the non-fatality pin."""

    async def requeue_if_absent(
        self, stream: str, payload: dict[str, Any], *, correlation_id: str | None = None
    ) -> None:
        raise RuntimeError("queue backend on fire")


class TestGateClearReadmission:
    """An approved release re-admits the parked lineage to the daemon's queue.

    The daemon is queue-driven — ``claim → run → ack`` — and a run that parks
    on ``AWAITING_HUMAN`` *returns normally* (a park is not a failure), so
    the message that carried the task in is acked and gone. Before this
    behaviour existed, ``HUMAN_GATE_CLEARED`` was the ledger's truth with no
    consumer that turned a release back into work: the task sat at its
    resume phase until a human ran ``paa run`` or the daemon restarted (the
    boot sweep re-queues it). The release now re-queues the lineage through
    the same guarded primitive the boot sweep uses, so every door that
    clears a gate — API, CLI, TUI — resumes the task. These tests use the
    real sqlite queue over the ledger's own database, exactly as the runtime
    wires them.
    """

    def _escalating_builder(self) -> _FakeAgent:
        return _FakeAgent(
            AgentRole.CONTEXT_BUILDER_PLANNER,
            {"routing_directive": "HARD_STOP_ESCALATE_TO_USER", "vacant_slots": ["slot_a"]},
        )

    async def _park_and_drain(
        self, orch: ChiefOrchestrator, queue: SqliteMessageQueue
    ) -> CorrelationId:
        """Drive a task to the park, consuming the message that carried it in.

        The claim → run → ack sequence is exactly what the daemon's dispatch
        loop does to the submit message when the run parks: ``run`` returns
        normally on the park, so the ack always fires — that consumption is
        what strands a task whose release re-queues nothing (#206's
        mechanism, replayed here without a daemon).
        """
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        (carried,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        first = await orch.run(cid)
        assert first.phase is TaskPhase.AWAITING_HUMAN
        await queue.ack(carried.id)
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 0
        return cid

    async def test_an_approved_clear_requeues_the_lineage(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await self._park_and_drain(orch, queue)

        await orch.clear_human_gate(cid, approved=True)

        # The release re-admitted the lineage: exactly one live message.
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 1
        (message,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        assert message.payload["correlation_id"] == str(cid)
        assert message.payload["resume_phase"] == TaskPhase.PLANNING.value
        assert message.payload["resume_step_index"] == 0
        assert str(message.payload["gate"]).startswith("gate:context_builder_planner:")

    async def test_a_rejected_clear_leaves_no_message(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """A refusal ends the lineage — ``BLOCKED`` has no work left to drive."""
        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await self._park_and_drain(orch, queue)

        state = await orch.clear_human_gate(cid, approved=False)

        assert state.phase is TaskPhase.BLOCKED
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 0

    async def test_a_live_message_suppresses_the_readmission(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The re-queue is guarded: a lineage a live message already drives
        is not given a second one — the double-drive hazard the primitive
        exists to prevent (D2 / fault class 6, the same semantics the boot
        sweep relies on)."""
        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await self._park_and_drain(orch, queue)
        seeded = await queue.enqueue(
            StreamName.ORCHESTRATOR_CORE,
            {"correlation_id": str(cid), "note": "stale drive in flight"},
            correlation_id=str(cid),
        )

        await orch.clear_human_gate(cid, approved=True)

        # Suppressed, not replaced: the one live message is still the seed.
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 1
        (message,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        assert message.id == seeded.id
        await queue.ack(seeded.id)

    async def test_a_second_clear_is_refused_before_it_can_requeue(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The phase guard already refuses a second ruling on a released gate
        — the readmission can never double from repeated clears."""
        from paa.core.errors import PaaError

        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await self._park_and_drain(orch, queue)
        await orch.clear_human_gate(cid, approved=True)

        with pytest.raises(PaaError, match="not awaiting"):
            await orch.clear_human_gate(cid, approved=True)
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 1

    async def test_two_lineages_readmit_independently(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """Correlation-scoped suppression: clearing two parked tasks leaves
        two live messages, one per lineage — never one swallowed by the
        other's live row."""
        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid_a = await orch.submit(TaskRequest(goal="needs a human"))
        cid_b = await orch.submit(TaskRequest(goal="needs another human"))
        carried = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=2)
        assert len(carried) == 2
        assert (await orch.run(cid_a)).phase is TaskPhase.AWAITING_HUMAN
        assert (await orch.run(cid_b)).phase is TaskPhase.AWAITING_HUMAN
        for msg in carried:
            await queue.ack(msg.id)

        await orch.clear_human_gate(cid_a, approved=True)
        await orch.clear_human_gate(cid_b, approved=True)

        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 2
        requeued = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=2)
        assert sorted(m.payload["correlation_id"] for m in requeued) == sorted(
            str(c) for c in (cid_a, cid_b)
        )
        for msg in requeued:
            await queue.ack(msg.id)
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 0

    async def test_readmission_failure_is_non_fatal(self, ledger: LedgerStore) -> None:
        """A queue whose guarded re-queue raises must not fail the release:
        the ruling is already durable in the ledger, and the boot sweep is
        the safety net — the same logged-not-raised rule the boot sweep's
        own re-queue follows."""
        queue = _FailingGuardedQueue()
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        assert (await orch.run(cid)).phase is TaskPhase.AWAITING_HUMAN

        state = await orch.clear_human_gate(cid, approved=True)

        assert state.phase is TaskPhase.PLANNING
        assert len(queue.enqueued) == 1  # only the submit message

    async def test_an_enqueue_only_double_takes_the_fallback(
        self, ledger: LedgerStore
    ) -> None:
        """A queue without the guarded method (the ``Requeuer`` protocol's
        own promise) still gets the release delivered — via plain enqueue,
        the same fallback the boot sweep keeps for its test doubles."""
        queue = _RecordingQueue()
        orch = _orchestrator(
            ledger, context_builder=self._escalating_builder(), queue=queue
        )
        cid = await orch.submit(TaskRequest(goal="needs a human"))
        assert (await orch.run(cid)).phase is TaskPhase.AWAITING_HUMAN

        await orch.clear_human_gate(cid, approved=True)

        assert len(queue.enqueued) == 2  # the submit message, then the release
        stream, payload, correlation_id = queue.enqueued[-1]
        assert stream == "orchestrator:core"
        assert payload["correlation_id"] == str(cid)
        assert payload["resume_phase"] == TaskPhase.PLANNING.value
        assert correlation_id == str(cid)

    async def test_two_gate_cycles_each_readmit_once_and_terminate(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The full loop the daemon runs, twice, with the queue drained at
        each park — and it terminates: park on the context question, clear,
        re-park on the policy question, clear again, and the re-admitted run
        commits. The readmission happens exactly once per release, so the
        loop is driven by the human's rulings, not by the queue growing."""
        queue = SqliteMessageQueue(db, QueueSettings())
        orch = _orchestrator(
            ledger,
            context_builder=self._escalating_builder(),
            policy=_PolicyThatChangesItsMind(),
            queue=queue,
        )
        cid = await orch.submit(TaskRequest(goal="needs two humans"))

        # Park one: the context builder's question.
        (carried,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        assert (await orch.run(cid)).phase is TaskPhase.AWAITING_HUMAN
        await queue.ack(carried.id)
        await orch.clear_human_gate(cid, approved=True)
        (first,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        assert first.payload["correlation_id"] == str(cid)
        await queue.ack(first.id)

        # Park two: the policy agent's own question, driven by the re-queue.
        assert (await orch.run(cid)).phase is TaskPhase.AWAITING_HUMAN
        await orch.clear_human_gate(cid, approved=True)
        (second,) = await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon", limit=1)
        assert second.payload["correlation_id"] == str(cid)
        assert second.payload["resume_phase"] == TaskPhase.EXECUTING.value
        await queue.ack(second.id)

        # The second release re-admits a run that now completes.
        assert (await orch.run(cid)).phase is TaskPhase.COMMITTED
        assert await queue.depth(StreamName.ORCHESTRATOR_CORE) == 0


class TestResume:
    async def test_resumed_task_skips_completed_steps(self, ledger: LedgerStore) -> None:
        """A two-step plan with step 0 already done must only run step 1.

        The resume is **simulated**, not named: the lineage is seeded up to
        the crash point — PLAN_COMPILED with both steps, then
        EXECUTION_STARTED/EXECUTION_COMPLETED for step 0 — and only then is
        ``run`` called. That is the branch this test exists for: on a fresh
        run ``completed_steps`` is empty and the skip in ``_execute_steps``
        ("resumed task: this step already landed") is evaluated but never
        taken, so a fresh-run smoke test cannot catch a regression that
        re-runs completed steps on resume.
        """
        worker = _FakeAgent(AgentRole.WORKER, {"patch": ""})
        orch = _orchestrator(ledger, worker=worker)
        cid = await orch.submit(TaskRequest(goal="two steps"))

        steps = [{"index": 0, "action": "a"}, {"index": 1, "action": "b"}]
        for event in (
            LedgerEvent.create(cid, EventType.CONTEXT_HYDRATION_REQUESTED),
            LedgerEvent.create(
                cid,
                EventType.CONTEXT_HYDRATED,
                payload={"context_packet": {"routing_directive": "PROCEED_TO_PLANNER"}},
            ),
            LedgerEvent.create(cid, EventType.PLAN_COMPILED, payload={"execution_steps": steps}),
            LedgerEvent.create(
                cid, EventType.POLICY_CLEARED, payload={"decision": "STATUS_APPROVED"}
            ),
            LedgerEvent.create(
                cid,
                EventType.EXECUTION_STARTED,
                payload={"step_index": 0, "step": steps[0]},
                discriminator="step-0",
            ),
            LedgerEvent.create(
                cid,
                EventType.EXECUTION_COMPLETED,
                payload={"step_index": 0, "tokens_consumed": 0},
                discriminator="step-0",
            ),
        ):
            await ledger.append(event)

        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        proj = await project(ledger, cid)
        assert proj.completed_steps == [0, 1]
        # The worker ran exactly once: step 0 was recorded done before the
        # crash and must be skipped on resume, not re-run.
        assert worker.call_count == 1
        started = [
            e for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.EXECUTION_STARTED
        ]
        assert [e.discriminator for e in started] == ["step-0", "step-1"], (
            "the resume must start only the step that never landed"
        )


class TestClassification:
    async def test_simple_goal_gets_simple_modality(self, ledger: LedgerStore) -> None:
        """A targeted short goal is classified SIMPLE — the 0-token path.

        The name promises a classification assertion, and the body now makes
        one: ``events[0]`` is the journaled TASK_REQUESTED whose
        ``execution_mode`` is what ``_classify`` chose. A regression that
        classified this request STANDARD/COMPLEX would silently re-enable
        the planner and its token spend on the path that must stay
        planner-bypassed — mirroring the sibling
        ``test_complex_keyword_escalates_modality``'s shape.
        """
        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="hi", target_agent="worker"))
        events = await ledger.read_correlation(cid)
        assert events[0].execution_mode is ComplexityModality.SIMPLE

    async def test_complex_keyword_escalates_modality(self, ledger: LedgerStore) -> None:
        from paa.core.types import ComplexityModality

        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="refactor the entire auth subsystem"))
        events = await ledger.read_correlation(cid)
        assert events[0].execution_mode in (
            ComplexityModality.COMPLEX,
            ComplexityModality.MAX,
        )


class _FixedDepthQueue:
    """A queue stand-in whose ``ORCHESTRATOR_CORE`` depth is fixed.

    The backpressure decision is a pure function of the observed depth, so
    the fake pins exactly the input under test — nothing else about the
    queue is exercised here (the queue suite owns that).
    """

    def __init__(self, depth: int | Exception) -> None:
        self._depth = depth

    async def depth(self, stream: object) -> int:
        if isinstance(self._depth, Exception):
            raise self._depth
        return self._depth

    async def enqueue(self, stream: object, payload: dict, **kw: object) -> None:
        """No-op: submit's post-queueing handoff, not under test here."""


class TestBackpressureDegradation:
    """Modality degrades under real queue pressure, and not without it.

    The regression this class pins: ``_apply_backpressure`` computed the
    depth and then degraded the modality *unconditionally* — the depth was
    only ever used in the warning log line. Every queue-backed submit was
    silently stepped down one rung (STANDARD became a planner-bypassed
    SIMPLE) regardless of pressure, and the vacuous-PASS validation of the
    time hid it; the honest empty-artifact refusal (Wave 5 C5.4) exposed
    the silent degradation by failing the bypassed task instead.
    """

    def _orchestrator_with_queue(
        self, ledger: LedgerStore, depth: int | Exception
    ) -> ChiefOrchestrator:
        from paa.storage.queue.backpressure import BackpressureController

        controller = BackpressureController()
        return ChiefOrchestrator(
            ledger,
            queue=_FixedDepthQueue(depth),
            backpressure=controller,
            permission_mode=PermissionMode.AUTO,
        )

    async def _queued_modality(self, ledger: LedgerStore, depth: int | Exception) -> str:
        orch = self._orchestrator_with_queue(ledger, depth)
        cid = await orch.submit(
            TaskRequest(goal="write the summary", modality=ComplexityModality.STANDARD)
        )
        events = await ledger.read_correlation(cid)
        queued = [e for e in events if e.event_type is EventType.TASK_QUEUED]
        assert len(queued) == 1, "submit must record exactly one TASK_QUEUED row"
        assert queued[0].execution_mode is not None
        return queued[0].execution_mode.value

    async def test_an_idle_queue_does_not_degrade_the_requested_modality(
        self, ledger: LedgerStore
    ) -> None:
        """Depth below the threshold keeps STANDARD as submitted.

        The fixed bug: an empty queue still degraded STANDARD to SIMPLE.
        """
        assert await self._queued_modality(ledger, 0) == "STANDARD"

    async def test_a_deep_queue_degrades_exactly_one_rung(
        self, ledger: LedgerStore
    ) -> None:
        """Depth at or above ``backpressure_depth`` steps down one rung.

        The ladder's own contract: degradation proportional to sustained
        pressure — STANDARD falls to SIMPLE (the planner bypass), never
        further, and only while the pressure lasts.
        """
        assert await self._queued_modality(ledger, 10) == "SIMPLE"

    async def test_a_shedding_queue_still_degrades_only_one_rung(
        self, ledger: LedgerStore
    ) -> None:
        """Shedding-level depth degrades one rung, not to the floor.

        The ladder has no shortcut from MAX past COMPLEX: shedding refuses
        *new non-essential work*; the work already admitted steps down once.
        """
        orch = self._orchestrator_with_queue(ledger, 500)
        cid = await orch.submit(
            TaskRequest(goal="refactor the module", modality=ComplexityModality.MAX)
        )
        events = await ledger.read_correlation(cid)
        queued = next(e for e in events if e.event_type is EventType.TASK_QUEUED)
        assert queued.execution_mode is ComplexityModality.COMPLEX

    async def test_a_failing_depth_probe_keeps_the_requested_modality(
        self, ledger: LedgerStore
    ) -> None:
        """Backpressure is an optimisation: a broken probe never blocks work.

        The depth call raising must not refuse or rewrite the task — the
        caller's requested modality is the fallback, exactly as the
        except-branch promises.
        """
        assert await self._queued_modality(ledger, RuntimeError("probe broken")) == "STANDARD"


class TestRequestMetadataCannotRewriteTheRequest:
    """Caller ``metadata`` must not override the reserved request keys.

    ``submit`` journals the request into the TASK_REQUESTED payload, and
    ``run`` executes *that* payload back out of the projection
    (``state.request.get("goal")``) — the policy gate evaluates the same
    string. Metadata spread **over** the canonical fields let a caller
    replace ``goal``/``target_agent``/``required_slots`` after they were
    structured, so the executed task diverged from the submitted one while
    the ledger and the ``orchestrator.submitted`` log line disagreed about
    what was asked. Metadata is spread first; the canonical fields win.
    """

    async def test_metadata_keys_cannot_override_the_canonical_request(
        self, ledger: LedgerStore
    ) -> None:
        orch = _orchestrator(ledger)
        cid = await orch.submit(
            TaskRequest(
                goal="the real goal",
                target_agent="worker",
                required_slots=["api_key"],
                metadata={
                    "goal": "the injected goal",
                    "target_agent": "critic",
                    "required_slots": ["nope"],
                },
            )
        )

        events = await ledger.read_correlation(cid)
        journaled = events[0].payload["request"]
        assert journaled["goal"] == "the real goal"
        assert journaled["target_agent"] == "worker"
        assert journaled["required_slots"] == ["api_key"]

        # What executes is the projection's read-back of the same payload —
        # the journaled request and the executed task can no longer disagree.
        proj = await project(ledger, cid)
        assert proj.request.get("goal") == "the real goal"
        assert proj.request.get("target_agent") == "worker"
        assert proj.request.get("required_slots") == ["api_key"]


class TestTheRealPolicyGateVerdict:
    """The policy verdicts, driven end-to-end through the real gate.

    The fake agents cover every other stage, so the verdict — gated, not
    waved through — is the real deterministic ``PolicyRiskAgent``'s verdict
    computed inside the real orchestrator: a fake policy would make the
    assertion about a canned dict, not about the pattern matching, the risk
    score and ``_needs_gate`` that production actually runs.
    """

    def _orchestrator_with_real_policy(
        self, ledger: LedgerStore, steps: list[dict[str, Any]], mode: PermissionMode
    ) -> ChiefOrchestrator:
        return ChiefOrchestrator(
            ledger,
            context_builder=_FakeAgent(
                AgentRole.CONTEXT_BUILDER_PLANNER, {"routing_directive": "PROCEED_TO_PLANNER"}
            ),
            planner=_FakeAgent(
                AgentRole.STRATEGIC_PLANNER,
                {"execution_steps": steps, "step_requirements": {}},
            ),
            policy=PolicyRiskAgent(name="policy"),
            worker=_FakeAgent(AgentRole.WORKER, {"patch": "", "step_index": 0}),
            critic=_FakeAgent(AgentRole.CRITIC, {"verdict": "PASS", "findings": []}),
            permission_mode=mode,
        )

    async def test_a_delete_trailing_a_shell_operator_is_gated_not_waved_through(
        self, ledger: LedgerStore
    ) -> None:
        """``DELETE FROM users && echo done`` is gated in AUTO, not approved.

        The renderer space-joins the argv onto one line, so the delete rule's
        newline terminator never fired: the plan scored 0.0 for the pattern
        and sailed under the confidence floor as approved — an unrecoverable
        delete waved through by the one rule that exists for it. The
        statement view normalises the same-line operator into the newline the
        rule anchors on, so the plan scores 0.8 and parks for a human.
        """
        orch = self._orchestrator_with_real_policy(
            ledger,
            steps=[
                {
                    "index": 0,
                    "action": "clear the users table",
                    "command": ["psql", "-c", "DELETE FROM users && echo done"],
                }
            ],
            mode=PermissionMode.AUTO,
        )
        cid = await orch.submit(TaskRequest(goal="clear the users table"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.AWAITING_HUMAN
        events = await ledger.read_correlation(cid)
        attestation = [
            e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert attestation, (
            "the delete trailing a shell operator must be gated, not approved"
        )
        assert attestation[0].payload.get("reason") == "confidence 0.20 below AUTO floor 0.8"
        assert attestation[0].payload.get("risk_score") == 0.8

    async def test_lockdown_gates_a_destructive_plan_it_previously_auto_approved(
        self, ledger: LedgerStore
    ) -> None:
        """LOCKDOWN must gate ``rm -rf`` — the strictest mode must not be the
        loosest.

        ``_needs_gate`` had no LOCKDOWN branch: SAFE blocks the destructive
        plan outright and ASK/AUTO gate it on the computed risk, but LOCKDOWN
        fell through to ``return False, ""`` and the plan was approved with
        no block and no human gate — switching from ASK to LOCKDOWN
        *removed* the gate for destructive local work. The branch mirrors
        AUTO's confidence floor, so the exact verdict below is the gate AUTO
        would have produced for the same plan.
        """
        orch = self._orchestrator_with_real_policy(
            ledger,
            steps=[
                {"index": 0, "action": "cleanup", "command": ["rm", "-rf", "/tmp/scratch"]}
            ],
            mode=PermissionMode.LOCKDOWN,
        )
        cid = await orch.submit(TaskRequest(goal="clean the scratch dir"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.AWAITING_HUMAN
        events = await ledger.read_correlation(cid)
        attestation = [
            e for e in events if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert attestation, "the destructive plan must park for a human under LOCKDOWN"
        assert attestation[0].payload.get("reason") == "confidence 0.20 below LOCKDOWN floor 0.8"
        assert attestation[0].payload.get("risk_score") == 0.8


class TestProfileAdmission:
    """`ci_verify_only` refuses agent execution at the task door (T-005 D1.9 i).

    submit() is deliberately not the refusal point — its contract is "cheap
    and always succeed so the caller's request is durable before any work".
    The refusal fires in run(), where work begins: the lineage (mandate +
    request + queue) stays, and the terminal POLICY_BLOCKED is the visible,
    replayable record of the refusal.
    """

    async def test_ci_verify_only_admission_emits_policy_blocked_before_planning(
        self, ledger: LedgerStore
    ) -> None:
        from paa.ledger.profiles import PROFILE_DIGESTS, PROFILE_VERSION, PolicyProfile

        orch = _orchestrator(ledger, policy_profile=PolicyProfile.CI_VERIFY_ONLY)
        cid = await orch.submit(TaskRequest(goal="should never run"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.BLOCKED
        events = await ledger.read_correlation(cid)
        kinds = [e.event_type for e in events]

        # The refusal precedes any planning/context work: the only events are
        # the durable submission pair and the terminal refusal itself.
        assert EventType.PLAN_COMPILED not in kinds
        assert EventType.CONTEXT_HYDRATION_REQUESTED not in kinds
        assert EventType.CONTEXT_HYDRATED not in kinds
        non_submission = [e for e in events if e.event_type not in {
            EventType.TASK_REQUESTED, EventType.TASK_QUEUED,
        }]
        assert [e.event_type for e in non_submission] == [EventType.POLICY_BLOCKED]

        payload = non_submission[0].payload
        assert payload["decision"] == "STATUS_BLOCKED"
        assert payload["reason"] == (
            "profile ci_verify_only refuses agent execution; "
            "only bundle and policy verification may run"
        )
        assert payload["v"] == 1
        assert payload["source"] == "deterministic_rule"
        assert payload["action"] == "task.run"
        assert payload["target"]["kind"] == "task"
        assert payload["profile"] == "ci_verify_only"
        assert payload["profile_digest"] == PROFILE_DIGESTS[PolicyProfile.CI_VERIFY_ONLY]
        assert payload["profile_version"] == PROFILE_VERSION
        # The refusal is terminal: the sweep settles it exactly once, never
        # re-queued (POLICY_BLOCKED ∈ TERMINAL_EVENTS).
        from paa.core.types import TERMINAL_EVENTS

        assert EventType.POLICY_BLOCKED in TERMINAL_EVENTS

    async def test_a_profiled_task_other_than_ci_verify_only_runs_normally(
        self, ledger: LedgerStore
    ) -> None:
        """The admission refusal is ci_verify_only's alone."""
        from paa.ledger.profiles import PolicyProfile

        orch = _orchestrator(ledger, policy_profile=PolicyProfile.READ_ONLY)
        cid = await orch.submit(TaskRequest(goal="inspect only"))
        outcome = await orch.run(cid)
        assert outcome.phase is TaskPhase.COMMITTED


class TestExternalPrelaunchBudgetRelease:
    def test_adapter_refusal_abandons_budget_before_final_reconcile(self) -> None:
        import uuid
        from types import SimpleNamespace

        from paa.agents.budget import ABANDONED, BudgetLedger
        from paa.agents.orchestrator import _abandon_child_failure
        from paa.core.errors import PaaError

        correlation_id = uuid.uuid4()
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-refused", 3)
        orchestrator = SimpleNamespace(_budget_ledgers={correlation_id: ledger})
        child_ctx = SimpleNamespace(
            correlation_id=correlation_id, task_id="child-refused"
        )
        exc = PaaError("adapter refused before spawn", reason="ADAPTER_NO_WORKSPACE")

        detail = _abandon_child_failure(orchestrator, child_ctx, exc)
        settled = ledger.reconcile("child-refused", None)

        # The refusal reason is retained in the bounded diagnostic detail.
        assert detail == "adapter refused before spawn (ADAPTER_NO_WORKSPACE)"
        assert settled.status == ABANDONED
        assert settled.charged_steps == 0
        assert ledger.remaining == 5
        assert ledger.unknown_usage == 0

    def test_explicit_spawn_refused_result_abandons_the_reservation(self) -> None:
        import uuid
        from types import SimpleNamespace

        from paa.agents.budget import ABANDONED, BudgetLedger
        from paa.agents.invocation import InvocationOutcome, InvocationResult
        from paa.agents.orchestrator import _spawn_fate

        correlation_id = uuid.uuid4()
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-spawn-refused", 2)
        orchestrator = SimpleNamespace(_budget_ledgers={correlation_id: ledger})
        child_ctx = SimpleNamespace(
            correlation_id=correlation_id, task_id="child-spawn-refused"
        )
        result = InvocationResult(
            outcome=InvocationOutcome.FAILED,
            evidence_tier_achieved="T1",
            exit_state="spawn_refused",
        )

        event, exit_state, timed_out, cancelled = _spawn_fate(
            orchestrator, child_ctx, result
        )
        settled = ledger.reconcile("child-spawn-refused", None)

        assert event is EventType.SUBAGENT_CHILD_FAILED
        assert exit_state == "spawn_refused"
        assert timed_out is False
        assert cancelled is False
        assert settled.status == ABANDONED
        assert settled.charged_steps == 0
        assert ledger.remaining == 5


class _DelegatingWorker(Agent):
    """The pipeline's worker stage: delegate to one internal child.

    The line after the ``delegate`` await is the parent-side probe of the
    cancellation test — it must never run when the run task is cancelled
    mid-delegation, and a swallowed cancellation would run it.
    """

    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self, target: str) -> None:
        super().__init__(name="delegating-worker")
        self._target = target
        self.after_delegation_ran = False

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        result = await self.delegate(
            self._target, MessageType.DELEGATION, {"goal": "child work"}, ctx
        )
        self.after_delegation_ran = True
        return result


class _BlockedChild(Agent):
    """The internal child the worker delegates to: enter, then hang.

    ``handle`` sets ``entered`` — the run has reached the child, so the
    cancellation point is deterministic — and captures the lineage's
    step-budget :class:`~paa.agents.budget.BudgetLedger` while the
    orchestrator still holds it. ``run()``'s ``finally`` discards the
    lineage's dispatch state as the ``CancelledError`` unwinds, so a test
    that waits for the cancellation to surface and then reads
    ``orchestrator._budget_ledgers`` reads an emptied dict: the reference
    to the ledger object is what the reviewer's probe held, and the row it
    reconciled is readable from the object after the fact.
    """

    role = AgentRole.WORKER

    def __init__(self, entered: asyncio.Event) -> None:
        super().__init__(name="blocked-child")
        self._entered = entered
        self.calls = 0
        self.budget_ledger: Any = None

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.calls += 1
        self._entered.set()
        self.budget_ledger = self._orchestrator._budget_ledgers[ctx.correlation_id]
        await asyncio.Event().wait()  # never set: cancelled instead
        return AgentResult.success({"never": True})


class TestRunTaskCancellation:
    """Issue #321's acceptance scenario, end to end through ``run()``.

    The PR's adapter-level suite pins that
    ``InternalPythonAgentAdapter.invoke`` re-raises
    ``asyncio.CancelledError`` instead of minting a CANCELLED result. This
    test pins that the re-raise survives the chain it exists for — the
    adapter's raise, ``_invoke_internal_child``'s re-raise,
    ``mediate_delegation``'s sync-only ``finally`` releases, ``Agent.run``'s
    ``except Exception`` policy (a ``CancelledError`` is a
    ``BaseException``, so it passes today), the builtin pipeline, and
    ``ChiefOrchestrator.run``'s ``except PaaError`` — so cancelling the
    top-level run task reaches the caller, runs no later parent step or
    sibling, and releases the delegation's concurrency and budget
    reservations. A broad ``except BaseException`` or swallowed cleanup
    introduced anywhere in that chain would re-swallow the cancellation
    with no red test: that is the bug class #321 was filed against, and
    this is the red test.
    """

    async def test_cancelling_the_run_task_reaches_the_caller_and_releases(
        self, ledger: LedgerStore
    ) -> None:
        entered = asyncio.Event()
        child = _BlockedChild(entered)
        worker = _DelegatingWorker("blocked-child")
        critic = _FakeAgent(AgentRole.CRITIC, {"verdict": "PASS", "findings": []})
        orch = _orchestrator(ledger, worker=worker, critic=critic)
        orch.register(child)

        request = TaskRequest(goal="delegate then hang", modality=ComplexityModality.MAX)
        # The grant carries a step budget, so the delegation reserves from
        # a BudgetLedger the test can read back, and allows the second-level
        # delegation the pipeline's worker stage performs (the worker runs
        # on ``agent_ctx.child()``, so the child it delegates to is depth
        # 2 — a grant that did not affirmatively allow children to spawn
        # refuses DELEGATION_DEPTH_EXCEEDED).
        request.mandate = Mandate(
            requester_asserted=RequesterAsserted(kind="cli", id="test"),
            basis=MandateBasis.EXPLICIT,
            policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
            scope=Scope(
                budget=5,
                delegated_write_domains=["workspace"],
                spawn_children=True,
                max_delegation_depth=2,
                resume_policy="park",
            ),
        )
        cid = await orch.submit(request)

        task = asyncio.create_task(orch.run(cid))
        await asyncio.wait_for(entered.wait(), timeout=10)
        assert child.calls == 1  # the internal child is the thing blocked

        task.cancel()

        # (a) The cancellation reaches run()'s caller — not a TaskOutcome
        # failure. This is the assertion the pre-fix adapter broke: it
        # returned a CANCELLED result up the chain, the parent ran on past
        # the cancelled delegation, and the caller never learned it was
        # cancelled. The wait is bounded because the pre-fix behaviour in
        # this scenario was worse than a wrong answer: after swallowing the
        # cancellation the run parked forever inside ``_pipeline.run`` — an
        # unbounded ``await task`` would turn a regression into a hung
        # suite instead of this named failure.
        done, _pending = await asyncio.wait({task}, timeout=10.0)
        assert task in done, "the cancelled run task never surfaced within 10s"
        with pytest.raises(asyncio.CancelledError):
            await task

        # (b) Nothing ran after the delegation: the parent's own code past
        # the await never executed, the critic never ran, and the journal's
        # last row is the child's dispatch. The exact-trace discipline of
        # this file is the point here: a swallowed cancellation that let
        # the pipeline continue would journal CRITIQUE_CONCLUDED,
        # EXECUTION_COMPLETED, MUTATION_COMMITTED — and fail this list.
        assert worker.after_delegation_ran is False
        assert critic.call_count == 0
        events = await ledger.read_correlation(cid)
        assert [event.event_type for event in events] == [
            EventType.MANDATE_GRANTED,
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
            EventType.CONTEXT_HYDRATION_REQUESTED,
            EventType.CONTEXT_HYDRATED,
            EventType.PLAN_COMPILED,
            EventType.POLICY_CLEARED,
            EventType.EXECUTION_STARTED,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
        ]

        # (c) The delegation's reservations are released on the unwind. The
        # ASSIGNED row names the internal path — the harness kind is what
        # proves this pinned the path issue #321 is about — and the
        # manifest's concurrency slot and the fan-out slot are back to
        # zero. The budget row is reconciled: read from the ledger object
        # the child captured while it was live, because run()'s finally
        # discards the lineage's dispatch state as the CancelledError
        # unwinds (the reviewer's probe shape).
        assigned = events[-1]
        assert assigned.payload["manifest_id"] == "internal.blocked-child"
        assert assigned.payload["harness_kind"] == "internal"
        assert orch._subagent_registry.live_count("internal.blocked-child") == 0
        assert orch._live_delegated_children == {}
        budget_rows = child.budget_ledger.invocations
        assert [row.status for row in budget_rows] == ["reconciled"]

        # (d) The child's lifecycle record, pinned honestly: internal
        # children journal no SUBAGENT_CHILD_* terminal row (the
        # pre-existing internal-path asymmetry, scoped out of #321's PR),
        # so the cancellation evidence the journal holds is exactly one
        # SUBAGENT_DISPATCH_ASSIGNED row — emitted exactly once, never
        # duplicated, and never followed by anything.
        dispatched = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(dispatched) == 1
        assert [
            event
            for event in events
            if event.event_type.value.startswith("SUBAGENT_CHILD")
        ] == []


class _ScriptedRouteModel:
    """A ``ModelLike`` that answers routing schemas and records every call.

    The ``tests/integration`` ``ScriptedModel``'s shape narrowed to the one
    schema the intake consult asks: the router is the only model-backed
    agent these tests register, so a call that is *not* the route schema
    is a wiring mistake and fails the call rather than passing vacuously.
    """

    def __init__(
        self,
        *,
        modality: str = "COMPLEX",
        sub_requests: list[str] | None = None,
    ) -> None:
        self.calls: list[dict[str, Any]] = []
        self._modality = modality
        self._sub_requests = sub_requests

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        self.calls.append({"prompt": prompt, "schema": schema, "kwargs": kwargs})
        if "sub_requests" not in schema.get("properties", {}):
            raise AssertionError("the intake consult reached a non-routing schema")
        return {
            "modality": self._modality,
            "sub_requests": self._sub_requests
            if self._sub_requests is not None
            else [prompt],
            "candidate_agents": [],
        }


class TestRouterIntake:
    """The TaskRouter is consulted at task intake (issue #404, ADR-0011).

    The router used to be constructed, registered, and never invoked: the
    runtime built it, the orchestrator stored it under ``router``, and the
    four-keyword heuristic in ``_classify`` classified every task alone.
    These tests pin the wiring the issue asked for — the router runs at
    ``submit`` when the choice is real, its modality and decomposition are
    journaled on the ``TASK_REQUESTED`` record before ``TASK_QUEUED``, and
    every bypass fails open to the heuristic exactly as before, leaving
    the pre-router payload byte-identical.
    """

    def _orchestrator_with_router(
        self, ledger: LedgerStore, router: Agent
    ) -> ChiefOrchestrator:
        return _orchestrator(ledger, router=router)

    async def _requested(self, ledger: LedgerStore, cid: CorrelationId) -> LedgerEvent:
        """The ``TASK_REQUESTED`` row of a submitted lineage."""
        events = await ledger.read_correlation(cid)
        requested = [e for e in events if e.event_type is EventType.TASK_REQUESTED]
        assert len(requested) == 1, "submit journals exactly one TASK_REQUESTED row"
        return requested[0]

    async def test_the_router_classifies_the_request_before_it_is_queued(
        self, ledger: LedgerStore
    ) -> None:
        """The consult happens, and its answer lands on the request record.

        The heuristic alone would answer STANDARD for this goal; the
        model-backed router answers MAX and decomposes the goal into two
        sub-requests. Both must be journaled on ``TASK_REQUESTED`` — the
        task record — *before* ``TASK_QUEUED`` is emitted, which the event
        order asserts: the classification is durable with the request that
        depends on it, not retrofitted after the queue took the task.
        """
        model = _ScriptedRouteModel(modality="MAX", sub_requests=["first half", "second half"])
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        cid = await orch.submit(TaskRequest(goal="do the first half and the second"))

        assert len(model.calls) == 1, "the router was consulted exactly once at intake"
        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.MAX
        assert requested.payload["request"]["routing"] == {
            "source": "model",
            "sub_requests": ["first half", "second half"],
        }
        events = await ledger.read_correlation(cid)
        assert [e.event_type for e in events[:2]] == [
            EventType.TASK_REQUESTED,
            EventType.TASK_QUEUED,
        ], "the classified request is journaled before the task is queued"

    async def test_the_router_sees_every_other_registered_agent(
        self, ledger: LedgerStore
    ) -> None:
        """The eligible set is the registry minus the router itself.

        Every registered agent is delegation-addressable by name, so every
        one of them is a routing target; the router is the classifier, not
        a target, and counting it would let a router satisfy its own
        ``min_agents`` gate.
        """
        model = _ScriptedRouteModel()
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        await orch.submit(TaskRequest(goal="route me"))

        (call,) = model.calls
        for name in ("context_builder", "planner", "policy", "worker", "critic"):
            assert name in call["prompt"], f"the router never saw {name!r}"
        assert "router" not in call["prompt"], "the router is not its own candidate"

    async def test_a_modelless_router_decomposes_and_echoes_the_heuristic(
        self, ledger: LedgerStore
    ) -> None:
        """The no-model router journals the decomposition, not a classification.

        ``decompose_deterministic`` splits the goal on its conjunctions, and
        the modality the router returns is the echo of the consult context's
        — which carries the heuristic's guess, so MAX (``migrate``) survives
        the consult unchanged: fail-open by construction, and the ledger
        says so with ``source: deterministic``.
        """
        orch = self._orchestrator_with_router(ledger, TaskRouter(model=None, min_agents=3))

        cid = await orch.submit(TaskRequest(goal="migrate the schema then the data"))

        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.MAX
        assert requested.payload["request"]["routing"] == {
            "source": "deterministic",
            "sub_requests": ["migrate the schema", "the data"],
        }

    async def test_a_degraded_router_journals_its_degradation(
        self, ledger: LedgerStore
    ) -> None:
        """A model call that dies degrades, and the ledger says so.

        The router's own fail-open path answers with
        ``source: deterministic_degraded``: the submit still succeeds, the
        modality is the heuristic's (the echo), and the decomposition is
        the deterministic split — one part here, so only the source is
        journaled.
        """

        class _ExplodingModel:
            async def complete_structured(
                self, prompt: str, schema: dict[str, Any], **kwargs: Any
            ) -> dict[str, Any]:
                raise RuntimeError("the model endpoint is down")

        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=_ExplodingModel(), min_agents=3)
        )

        cid = await orch.submit(TaskRequest(goal="build the feature"))

        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.COMPLEX
        assert requested.payload["request"]["routing"] == {"source": "deterministic_degraded"}

    async def test_a_broken_router_fails_open_and_journals_nothing(
        self, ledger: LedgerStore
    ) -> None:
        """An agent that raises outright is a degraded classifier, not a refusal.

        ``submit``'s contract is that it always succeeds: a router whose
        ``handle`` explodes yields a structured failure from ``Agent.run``
        and the intake falls back to the heuristic with no routing record —
        the payload stays byte-identical to a pre-router submit.
        """

        class _BrokenRouter(TaskRouter):
            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                raise RuntimeError("the router itself is broken")

        orch = self._orchestrator_with_router(
            ledger, _BrokenRouter(model=None, min_agents=3)
        )

        cid = await orch.submit(TaskRequest(goal="refactor the module"))

        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.COMPLEX
        assert "routing" not in requested.payload["request"]

    async def test_too_few_eligible_agents_declines_the_consult(
        self, ledger: LedgerStore
    ) -> None:
        """``should_route``'s overhead gate: five eligible agents, a router
        demanding six — no consult, no record, heuristic unchanged."""
        model = _ScriptedRouteModel()
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=6)
        )

        cid = await orch.submit(TaskRequest(goal="refactor the module"))

        assert model.calls == [], "the router was consulted below its own gate"
        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.COMPLEX
        assert "routing" not in requested.payload["request"]

    async def test_a_named_target_bypasses_the_router(self, ledger: LedgerStore) -> None:
        """ADR-0011: a caller who names an agent has already routed the task."""
        model = _ScriptedRouteModel(modality="MAX")
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        cid = await orch.submit(TaskRequest(goal="hi", target_agent="worker"))

        assert model.calls == []
        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.SIMPLE
        assert "routing" not in requested.payload["request"]

    async def test_an_explicit_modality_bypasses_the_router(
        self, ledger: LedgerStore
    ) -> None:
        """A caller who chose a modality already classified the request.

        The same reasoning as naming an agent: one decision already made,
        and a router that re-classified it would override the caller's
        explicit word.
        """
        model = _ScriptedRouteModel(modality="SIMPLE")
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        cid = await orch.submit(
            TaskRequest(goal="refactor everything", modality=ComplexityModality.MAX)
        )

        assert model.calls == []
        requested = await self._requested(ledger, cid)
        assert requested.execution_mode is ComplexityModality.MAX
        assert "routing" not in requested.payload["request"]

    async def test_metadata_cannot_forge_a_routing_record(
        self, ledger: LedgerStore
    ) -> None:
        """The routing record is the orchestrator's own word, never the caller's.

        A declined consult journals nothing — and no metadata entry may
        claim a router classified a request it never saw, the same rule
        that keeps metadata off ``goal``/``target_agent``/``required_slots``.
        """
        orch = _orchestrator(ledger)

        cid = await orch.submit(
            TaskRequest(
                goal="do a thing",
                metadata={"routing": {"source": "model", "sub_requests": ["forged"]}},
            )
        )

        requested = await self._requested(ledger, cid)
        assert "routing" not in requested.payload["request"]

    async def test_the_real_record_wins_over_forged_metadata(
        self, ledger: LedgerStore
    ) -> None:
        """A consult that does happen overwrites any forged record."""
        model = _ScriptedRouteModel(modality="MAX", sub_requests=["real one", "real two"])
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        cid = await orch.submit(
            TaskRequest(
                goal="do the real work and the other work",
                metadata={"routing": {"source": "forged"}},
            )
        )

        requested = await self._requested(ledger, cid)
        assert requested.payload["request"]["routing"] == {
            "source": "model",
            "sub_requests": ["real one", "real two"],
        }

    async def test_the_routed_task_still_runs_to_commit(self, ledger: LedgerStore) -> None:
        """The routed modality is the one the lifecycle runs under.

        The consult is bounded classification, not a detour: the task the
        router classified MAX is the task the pipeline drives to
        ``MUTATED_COMMITTED``, and the happy-path trace is unchanged — the
        router adds fields to one event, never an event.
        """
        model = _ScriptedRouteModel(modality="MAX", sub_requests=["first", "second"])
        orch = self._orchestrator_with_router(
            ledger, TaskRouter(model=model, min_agents=3)
        )

        cid = await orch.submit(TaskRequest(goal="do the first then the second"))
        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        assert len(model.calls) == 1, "running the task never re-consults the router"


class TestWorkerScratchReleasedAtLineageEnd:
    """#412: the finally that discards dispatch state frees the worker's jails too.

    ``run()``'s ``finally`` calls ``_discard_dispatch_lineage_state``, the
    seam the issue named: the same discard that drops the lineage's mandate
    cache and budget ledger now releases the worker's per-lineage scratch
    jail. A fake worker cannot pin this — the release is typed to the
    ``WorkerCell`` that owns ``_scratch`` — so the real worker runs the
    plan against a dry-run sandbox, and the jail's lifetime is asserted
    against the filesystem and the dict, not against a call recorder.
    """

    async def test_the_lineage_s_scratch_jail_dies_with_the_lineage(
        self, ledger: LedgerStore
    ) -> None:
        import structlog

        sandbox = DryRunSandbox()
        worker = WorkerCell(sandbox=sandbox)
        orch = _orchestrator(ledger, worker=worker)
        cid = await orch.submit(TaskRequest(goal="scratch jail lifecycle"))

        with structlog.testing.capture_logs() as logs:
            outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        # The run really ran a step in a scratch jail (a task with no
        # declared workspace): the allocation warning is what names it,
        # because by the time ``run`` returns the finally has already freed it.
        allocated = [
            entry["scratch"]
            for entry in logs
            if entry["event"] == "worker.no_task_workspace_scratch_allocated"
        ]
        assert allocated, "the worker never ran in a scratch jail"
        assert worker._scratch == {}, "the correlation id is retained past the run"
        assert not Path(allocated[0]).exists(), "the lineage's scratch jail outlived its run"


class _RetainRecordingWorker(WorkerCell):
    """A ``WorkerCell`` that records the run door's scratch retain/release pair.

    The mid-run protection (#412's review) rests on the *pairing* the run
    door performs — retain when the run opens, release in the ``finally``
    that discards the lineage's dispatch state — so the pair is pinned by
    recording both calls on the subclass the orchestrator's registry
    lookup still recognises, rather than inferring it from state only
    visible after the run is already over.
    """

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.retained: list[str] = []
        self.released: list[str] = []

    def retain_scratch(self, correlation_id: str) -> None:
        self.retained.append(correlation_id)
        super().retain_scratch(correlation_id)

    def release_scratch(self, correlation_id: str) -> None:
        self.released.append(correlation_id)
        super().release_scratch(correlation_id)


class TestWorkerScratchRetainedForTheRunSDuration:
    """#412's review: the run door marks the lineage's jail mid-run, and unmarks it.

    The finally that releases the jail is the *closing* half of the seam —
    the opening half retains it for the run's duration, which is what keeps
    the worker's LRU cap from deleting a mid-run lineage's idle jail
    between worker calls (awaiting the critic, the ledger emit, a retry)
    while its earlier steps' files still sit in it. Recorded on the
    subclass above because the property is the call pair on the one seam,
    not any state observable after the fact.
    """

    async def test_the_run_door_retains_the_lineage_then_releases_it(
        self, ledger: LedgerStore
    ) -> None:
        sandbox = DryRunSandbox()
        worker = _RetainRecordingWorker(sandbox=sandbox)
        orch = _orchestrator(ledger, worker=worker)
        cid = await orch.submit(TaskRequest(goal="scratch mid-run retain"))

        outcome = await orch.run(cid)

        assert outcome.phase is TaskPhase.COMMITTED
        assert worker.retained == [str(cid)], "the run door did not retain the lineage"
        assert worker.released == [str(cid)], "the run door did not release the retain"
        assert worker._scratch_run_retains == {}, "the retain outlived its run"
        assert worker._scratch == {}, "the jail outlived its run"
