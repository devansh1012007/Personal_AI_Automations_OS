"""Production-path tests for manifest-authoritative subagent dispatch."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.dispatch import DispatchMandate, SpendAuthority
from paa.agents.internal_adapter import InternalPythonAgentAdapter
from paa.agents.invocation import AdapterKind
from paa.agents.manifest import SubagentManifest
from paa.agents.orchestrator import (
    ChiefOrchestrator,
    TaskRequest,
    _journaled_spend_enforcement,
)
from paa.core.types import (
    AgentRole,
    ComplexityModality,
    EventType,
    PermissionMode,
    PolicyProfile,
)
from paa.ledger.events import LedgerEvent
from paa.ledger.mandate import (
    Mandate,
    MandateBasis,
    PolicyVersion,
    RequesterAsserted,
    Scope,
)
from paa.ledger.replay import project
from paa.ledger.store import LedgerStore


class _Target(Agent):
    role = AgentRole.WORKER

    def __init__(self) -> None:
        super().__init__(name="worker")
        self.calls = 0

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.calls += 1
        return AgentResult.success({"ran": True})


class _Caller(Agent):
    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self) -> None:
        super().__init__(name="caller")

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return await self.delegate("worker", MessageType.DELEGATION, {}, ctx)


async def _invoke(
    ledger: LedgerStore, *, profile: PolicyProfile | None = None
) -> tuple[AgentResult[Any], _Target, list[Any], ChiefOrchestrator]:
    target = _Target()
    caller = _Caller()
    orchestrator = ChiefOrchestrator(
        ledger,
        worker=target,
        permission_mode=PermissionMode.AUTO,
    )
    orchestrator.register(caller)
    correlation_id = await orchestrator.submit(TaskRequest(goal="delegate once"))
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=(
            PermissionMode.AUTO if profile is None else PermissionMode.READ_ONLY
        ),
        policy_profile=profile,
    )
    result = await caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    return result, target, await ledger.read_correlation(correlation_id), orchestrator


class TestManifestDispatchIsTheProductionAuthority:
    async def test_assignment_is_journalled_and_slot_released(
        self, ledger: LedgerStore
    ) -> None:
        result, target, events, orchestrator = await _invoke(ledger)

        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert len(assigned) == 1
        assert not refused
        assert assigned[0].payload["manifest_id"] == "worker"
        assert assigned[0].payload["harness_kind"] == "internal"
        assert orchestrator._subagent_registry.live_count("worker") == 0
        projection = await project(ledger, events[0].correlation_id)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events

    async def test_read_only_policy_refuses_workspace_writer_before_invocation(
        self, ledger: LedgerStore
    ) -> None:
        result, target, events, _ = await _invoke(
            ledger, profile=PolicyProfile.READ_ONLY
        )

        assert result.ok is False
        assert target.calls == 0
        refused = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(refused) == 1
        assert not assigned
        assert refused[0].payload["reason"] == "SCOPE_EXCEEDED"


def _persisted_mandate(scope: Scope) -> Mandate:
    """A granted mandate the way a caller asserts one; the orchestrator
    journals it as the lineage's head event and dispatch reads it back."""
    return Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="test"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
        scope=scope,
    )


async def _invoke_with(
    ledger: LedgerStore,
    mandate: Mandate | None = None,
    *,
    profile: PolicyProfile | None = None,
    caller: _Caller | None = None,
    worker: Agent | None = None,
    extra_agents: tuple[Agent, ...] = (),
    modality: ComplexityModality | None = None,
) -> tuple[AgentResult[Any], Agent, list[Any], ChiefOrchestrator, uuid.UUID]:
    target = worker if worker is not None else _Target()
    delegating_caller = caller if caller is not None else _Caller()
    orchestrator = ChiefOrchestrator(
        ledger,
        worker=target,
        permission_mode=PermissionMode.AUTO,
    )
    orchestrator.register(delegating_caller)
    for agent in extra_agents:
        orchestrator.register(agent)
    request = TaskRequest(goal="delegate once")
    if mandate is not None:
        request.mandate = mandate
    correlation_id = await orchestrator.submit(request)
    ctx = AgentContext(
        correlation_id=correlation_id,
        modality=modality if modality is not None else ComplexityModality.STANDARD,
        permission_mode=(
            PermissionMode.AUTO if profile is None else PermissionMode.READ_ONLY
        ),
        policy_profile=profile,
    )
    result = await delegating_caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    events = await ledger.read_correlation(correlation_id)
    return result, target, events, orchestrator, correlation_id


class TestMandateDerivedDispatch:
    """Spec §5.1: the dispatch authority is the persisted mandate, the
    budget is reserved before launch and reconciled at completion."""

    async def test_a_budgeted_grant_reserves_before_launch_and_reconciles(
        self, ledger: LedgerStore
    ) -> None:
        mandate = _persisted_mandate(Scope(budget=5))
        result, target, events, orchestrator, cid = await _invoke_with(
            ledger, mandate
        )
        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(assigned) == 1
        # The reservation was taken before launch (post-reservation view
        # journaled alongside the child's own reserved steps) and the
        # completion reconciled with unknown usage — the bound the child
        # launched under is the charge. The default worker attests no
        # usage (its int seam's 0 is the legacy under-count, typed
        # `unavailable` — see the delegated-budget-settle suite), so the
        # unknown-usage rule applies.
        assert assigned[0].payload["budget_remaining_steps"] == 4
        assert assigned[0].payload["reserved_steps"] == 1
        ledger_view = orchestrator._budget_ledgers[cid]
        assert ledger_view.committed == 1
        assert ledger_view.unknown_usage == 1
        projection = await project(ledger, cid)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events

    async def test_the_assigned_row_journals_the_childs_own_reservation(
        self, ledger: LedgerStore
    ) -> None:
        """The #409 pair, pinned: one child on a 10-step grant journals
        remaining=9 *and* its own reserved_steps=1, so a journal reader
        computes ``remaining = total - charged - active reserved`` from the
        rows without guessing which meaning a bare number carried."""
        mandate = _persisted_mandate(Scope(budget=10))
        result, target, events, orchestrator, cid = await _invoke_with(
            ledger, mandate
        )
        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(assigned) == 1
        payload = assigned[0].payload
        # 10 - the child's own 1-step take is what the remaining view
        # journals; the pair, not the bare number, is the evidence.
        assert payload["budget_remaining_steps"] == 9
        assert payload["reserved_steps"] == 1
        # The journal pair and the in-process ledger agree after the child
        # ran: the unknown-usage settle charged the very step the row
        # reserved, so 10 - 1 charged - 0 active is 9 either way.
        ledger_view = orchestrator._budget_ledgers[cid]
        assert ledger_view.remaining == 9
        assert ledger_view.committed == 1
        projection = await project(ledger, cid)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events

    async def test_a_spent_budget_refuses_before_any_child_start(
        self, ledger: LedgerStore
    ) -> None:
        mandate = _persisted_mandate(Scope(budget=0))
        result, target, events, _, _ = await _invoke_with(ledger, mandate)
        assert result.ok is False
        assert target.calls == 0
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert not assigned
        assert len(refused) == 1
        assert refused[0].payload["reason"] == "BUDGET_EXCEEDED"

    async def test_sequential_children_draw_on_one_grant(
        self, ledger: LedgerStore
    ) -> None:
        """Two sequential delegations spend the same grant: the first
        child's unknown-usage reconciliation charges its reservation, so
        the second is refused once the step is gone."""

        class _TwiceCaller(Agent):
            role = AgentRole.WORKER
            can_delegate = True

            def __init__(self) -> None:
                super().__init__(name="caller")

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                first = await self.delegate(
                    "worker", MessageType.DELEGATION, {}, ctx
                )
                second = await self.delegate(
                    "worker", MessageType.DELEGATION, {}, ctx
                )
                return AgentResult.success(
                    {"first_ok": first.ok, "second_ok": second.ok}
                )

        mandate = _persisted_mandate(Scope(budget=1))
        result, target, events, _, _ = await _invoke_with(
            ledger, mandate, caller=_TwiceCaller()
        )
        assert target.calls == 1  # the second delegation never started
        assert result.value == {"first_ok": True, "second_ok": False}
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["BUDGET_EXCEEDED"]

    async def test_delegated_domains_intersect_the_profile_ceiling(
        self, ledger: LedgerStore
    ) -> None:
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                allowed_capabilities=("refactor", "test-fix", "research"),
            )
        )
        result, _target, events, _, _ = await _invoke_with(ledger, mandate)
        assert result.ok is True
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(assigned) == 1
        payload = assigned[0].payload
        # Additive keys, present alongside the unchanged ones.
        assert payload["harness_kind"] == "internal"
        # The store round-trips payloads through JSON, so the emitted tuple
        # reads back as a list; the assertion is on the sorted contents.
        assert list(payload["delegated_write_domains"]) == ["workspace"]
        # The journal mirrors the obligations ("paa" for an internal row,
        # grant word or not) — never the absent word.
        assert payload["spend_enforcement"] == "paa"
        # No budget was expressed, so no ledger exists and no reservation
        # was taken: both budget keys are honest-absent, never a zero that
        # would read as a spent grant.
        assert payload["budget_remaining_steps"] is None
        assert payload["reserved_steps"] is None

    async def test_a_read_only_profile_narrows_the_delegated_domains(
        self, ledger: LedgerStore
    ) -> None:
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                allowed_capabilities=("refactor", "test-fix", "research"),
            )
        )
        result, target, events, _, _ = await _invoke_with(
            ledger, mandate, profile=PolicyProfile.READ_ONLY
        )
        assert result.ok is False
        assert target.calls == 0
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["SCOPE_EXCEEDED"]

    async def test_an_expired_grant_refuses_scope_expired(
        self, ledger: LedgerStore
    ) -> None:
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                allowed_capabilities=("refactor", "test-fix", "research"),
                expires_at=(datetime.now(UTC) - timedelta(days=1)).isoformat(),
            )
        )
        result, target, events, _, _ = await _invoke_with(ledger, mandate)
        assert result.ok is False
        assert target.calls == 0
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["SCOPE_EXPIRED"]

    async def test_spawn_children_false_refuses_the_grandchild(
        self, ledger: LedgerStore
    ) -> None:
        """A grant that expresses delegated authority but not
        ``spawn_children`` does not beget delegation at depth two."""

        class _DelegatingWorker(Agent):
            role = AgentRole.WORKER
            can_delegate = True

            def __init__(self) -> None:
                super().__init__(name="worker")
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return await self.delegate(
                    "critic", MessageType.DELEGATION, {}, ctx
                )

        class _Critic(Agent):
            role = AgentRole.WORKER

            def __init__(self) -> None:
                super().__init__(name="critic")
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        worker = _DelegatingWorker()
        critic = _Critic()
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                allowed_capabilities=("refactor", "test-fix", "research", "review"),
            )
        )
        result, _target, events, _, _ = await _invoke_with(
            ledger,
            mandate,
            worker=worker,
            extra_agents=(critic,),
            modality=ComplexityModality.MAX,
        )
        assert worker.calls == 1
        assert critic.calls == 0  # the grandchild never started
        assert result.ok is False
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["DELEGATION_DEPTH_EXCEEDED"]

    async def test_spawn_children_true_with_a_depth_cap_admits_the_grandchild(
        self, ledger: LedgerStore
    ) -> None:
        class _DelegatingWorker(Agent):
            role = AgentRole.WORKER
            can_delegate = True

            def __init__(self) -> None:
                super().__init__(name="worker")

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                return await self.delegate(
                    "critic", MessageType.DELEGATION, {}, ctx
                )

        class _Critic(Agent):
            role = AgentRole.WORKER

            def __init__(self) -> None:
                super().__init__(name="critic")
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        critic = _Critic()
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                allowed_capabilities=("refactor", "test-fix", "research", "review"),
                spawn_children=True,
                max_delegation_depth=2,
            )
        )
        result, _, events, _, _ = await _invoke_with(
            ledger,
            mandate,
            worker=_DelegatingWorker(),
            extra_agents=(critic,),
            modality=ComplexityModality.MAX,
        )
        assert result.ok is True
        assert critic.calls == 1
        projection = await project(ledger, events[0].correlation_id)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events

    async def test_a_lineage_without_a_mandate_keeps_the_legacy_shape(
        self, ledger: LedgerStore
    ) -> None:
        """internal-unbudgeted-compat-v1, end to end: a lineage submitted
        without a grant dispatches under the profile ceiling with an
        unbounded budget, and the additive payload keys carry the neutral
        values."""
        result, target, events, _, _ = await _invoke_with(ledger)
        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        payload = assigned[0].payload
        assert payload["manifest_id"] == "worker"  # every legacy key unchanged
        assert payload["required_capabilities"] == ["refactor"]
        # Unbudgeted lineage: both budget keys honest-absent together — no
        # ledger exists, so no reservation was taken to journal.
        assert payload["budget_remaining_steps"] is None
        assert payload["reserved_steps"] is None
        assert list(payload["delegated_write_domains"]) == []
        # The journal mirrors the obligations ("paa" for an internal row,
        # grant word or not) — never the absent word.
        assert payload["spend_enforcement"] == "paa"


class TestConcurrentChildrenDrawOnOneGrant:
    """Two delegations race one grant's budget through real await points
    (the ledger store's own awaits): reserve-before-launch means exactly
    one allowance exists between them."""

    async def test_concurrent_children_never_double_spend_the_grant(
        self, ledger: LedgerStore
    ) -> None:
        """Exactly one child runs; the ASSIGNED payload carries the
        post-reservation view (0 steps left of 1) with the child's own
        reserved_steps=1 alongside it, and the loser is refused
        BUDGET_EXCEEDED before it starts."""

        class _TwinCaller(Agent):
            can_delegate = True

            def __init__(self) -> None:
                super().__init__(name="caller")

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                first, second = await asyncio.gather(
                    self.delegate("worker", MessageType.DELEGATION, {}, ctx),
                    self.delegate("worker", MessageType.DELEGATION, {}, ctx),
                )
                return AgentResult.success(
                    {"first_ok": first.ok, "second_ok": second.ok}
                )

        mandate = _persisted_mandate(Scope(budget=1))
        _result, target, events, _, _ = await _invoke_with(
            ledger, mandate, caller=_TwinCaller()
        )
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert len(assigned) == 1
        assert assigned[0].payload["budget_remaining_steps"] == 0
        # The losing twin's own take never existed: 0 remaining and the
        # winner's 1 reserved is the whole grant, unambiguous.
        assert assigned[0].payload["reserved_steps"] == 1
        assert refused.count("BUDGET_EXCEEDED") == 1

    async def test_two_admitted_children_journal_their_own_reservations(
        self, ledger: LedgerStore
    ) -> None:
        """Two children admitted on one 2-step grant journal the pair a
        replay reader needs: each ASSIGNED row carries its own
        reserved_steps, and the two remaining views (1, then 0) differ by
        exactly the sibling's take — total - charged - active reserved is
        computable from the rows in either journal order.

        The target's manifest carries concurrency_cap=2 (the shipped
        worker row is a cap-1 manifest, so a second concurrent child would
        refuse CONCURRENCY_EXCEEDED before the budget row could exist).
        """

        class _Twin(Agent):
            role = AgentRole.WORKER

            def __init__(self) -> None:
                super().__init__(name="twin")
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        twin = _Twin()
        orchestrator = ChiefOrchestrator(
            ledger,
            permission_mode=PermissionMode.AUTO,
        )
        orchestrator.register(
            twin,
            manifest=SubagentManifest(
                id="twin",
                version="1",
                capabilities=frozenset(),
                harness_kind="internal",
                mediation_mode="in-process",
                evidence_tier="T2",
                resume="ledger-replay",
                write_scope=frozenset(),
                env_allowlist=frozenset(),
                known_bypass_paths=frozenset(),
                expertise="labelled",
                concurrency_cap=2,
            ),
        )
        mandate = _persisted_mandate(Scope(budget=2))
        request = TaskRequest(goal="two concurrent children")
        request.mandate = mandate
        correlation_id = await orchestrator.submit(request)
        ctx = AgentContext(
            correlation_id=correlation_id,
            modality=ComplexityModality.STANDARD,
            permission_mode=PermissionMode.AUTO,
        )
        first, second = await asyncio.gather(
            orchestrator.mediate_delegation(
                sender="test",
                target="twin",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=ctx,
            ),
            orchestrator.mediate_delegation(
                sender="test",
                target="twin",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=ctx,
            ),
        )
        assert first.ok is True
        assert second.ok is True
        assert twin.calls == 2
        events = await ledger.read_correlation(correlation_id)
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert len(assigned) == 2
        assert not refused
        # Whichever child dispatched first, the pair of rows reads the
        # same: each child's own reservation is 1, and the remaining view
        # drops by exactly the sibling's take between the two rows.
        pairs = sorted(
            (row.payload["budget_remaining_steps"], row.payload["reserved_steps"])
            for row in assigned
        )
        assert pairs == [(0, 1), (1, 1)]
        # The in-process ledger agrees: both children settled, so the
        # journal arithmetic (2 total - 2 charged - 0 active) holds.
        ledger_view = orchestrator._budget_ledgers[correlation_id]
        assert ledger_view.committed == 2
        assert ledger_view.remaining == 0
        projection = await project(ledger, correlation_id)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events


class TestTheFanOutBoundHoldsUnderConcurrency:
    """The fan-out slot is reserved *before* the dispatch gate reads it and
    released on every terminal path. The wrapper below parks the first
    ASSIGNED emit mid-await — exactly the window where the old
    post-emit increment left the counter stale — so the second delegation's
    gate read lands inside it deterministically. The relay manifest's
    concurrency cap is 2, so a stale read cannot be masked by the
    concurrency gate: only the fan-out bound can refuse."""

    async def test_concurrent_delegations_cannot_both_pass_the_fan_out_bound(
        self, ledger: LedgerStore
    ) -> None:
        class _ParkOnAssigned:
            """Parks the first ASSIGNED append mid-await, before it reaches
            the store, so the second mediate_delegation runs its dispatch
            while the first's fan-out increment is still in flight."""

            def __init__(self, inner: LedgerStore) -> None:
                self._inner = inner
                self.arrived = asyncio.Event()
                self.release = asyncio.Event()
                self._done = False

            async def append(self, event: Any) -> Any:
                if (
                    event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
                    and not self._done
                ):
                    self._done = True
                    self.arrived.set()
                    await self.release.wait()
                return await self._inner.append(event)

            async def read_correlation(self, correlation_id: Any) -> Any:
                return await self._inner.read_correlation(correlation_id)

        class _Relay(Agent):
            role = AgentRole.WORKER

            def __init__(self) -> None:
                super().__init__(name="relay")
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        relay = _Relay()
        parked = _ParkOnAssigned(ledger)
        orchestrator = ChiefOrchestrator(
            parked,
            permission_mode=PermissionMode.AUTO,
        )
        orchestrator.register(
            relay,
            manifest=SubagentManifest(
                id="relay",
                version="1",
                capabilities=frozenset(),
                harness_kind="internal",
                mediation_mode="in-process",
                evidence_tier="T2",
                resume="ledger-replay",
                write_scope=frozenset(),
                env_allowlist=frozenset(),
                known_bypass_paths=frozenset(),
                expertise="labelled",
                concurrency_cap=2,
            ),
        )
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                max_delegated_children=1,
            )
        )
        request = TaskRequest(goal="fan out")
        request.mandate = mandate
        correlation_id = await orchestrator.submit(request)
        first = asyncio.ensure_future(
            orchestrator.mediate_delegation(
                sender="test",
                target="relay",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=AgentContext(
                    correlation_id=correlation_id,
                    permission_mode=PermissionMode.AUTO,
                ),
            )
        )
        await parked.arrived.wait()  # the first dispatch is mid-emit, slot held
        second = asyncio.ensure_future(
            orchestrator.mediate_delegation(
                sender="test",
                target="relay",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=AgentContext(
                    correlation_id=correlation_id,
                    permission_mode=PermissionMode.AUTO,
                ),
            )
        )
        await asyncio.sleep(0)  # the second dispatch runs its gates to the wire
        parked.release.set()
        first_result, second_result = await asyncio.gather(first, second)
        events = await ledger.read_correlation(correlation_id)

        assert relay.calls == 1  # exactly one child ran
        assert first_result.ok is True
        assert second_result.ok is False
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert len(assigned) == 1
        assert refused == ["DELEGATION_DEPTH_EXCEEDED"]
        # Both terminal paths released the fan-out slot they reserved.
        assert orchestrator._live_delegated_children == {}

    async def test_an_exit_before_the_reservation_never_frees_a_held_slot(
        self, ledger: LedgerStore
    ) -> None:
        """The window *before* the increment is inside the same ``finally``:
        a mediation that exits ahead of its reservation — here a lineage
        whose seed read raises — runs the same release block. An unguarded
        decrement there would free the slot a sibling parked mid-ASSIGNED
        still holds, and the next gate read would admit past the grant's
        ``max_delegated_children``."""

        class _ParkOnAssigned:
            """Parks the first ASSIGNED append mid-await, so the sibling
            holds its fan-out slot while the doomed mediation runs."""

            def __init__(self, inner: LedgerStore) -> None:
                self._inner = inner
                self.arrived = asyncio.Event()
                self.release = asyncio.Event()
                self._done = False

            async def append(self, event: Any) -> Any:
                if (
                    event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
                    and not self._done
                ):
                    self._done = True
                    self.arrived.set()
                    await self.release.wait()
                return await self._inner.append(event)

            async def read_correlation(self, correlation_id: Any) -> Any:
                return await self._inner.read_correlation(correlation_id)

        class _Relay(Agent):
            role = AgentRole.WORKER

            def __init__(self, name: str) -> None:
                super().__init__(name=name)
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        class _DoomedSeed(ChiefOrchestrator):
            """Fails the lineage's *second* seed read: the first belongs to
            the sibling (which caches it and parks holding its slot), the
            second to the doomed mediation — which exits before it can
            reserve anything."""

            seed_reads = 0

            async def _dispatch_mandate_seed(
                self, correlation_id: uuid.UUID
            ) -> Any:
                seed = await super()._dispatch_mandate_seed(correlation_id)
                self.seed_reads += 1
                if self.seed_reads == 2:
                    raise RuntimeError("seed read failed")
                return seed

        relay = _Relay("relay")
        parked = _ParkOnAssigned(ledger)
        orchestrator = _DoomedSeed(
            parked,
            permission_mode=PermissionMode.AUTO,
        )
        orchestrator.register(
            relay,
            manifest=SubagentManifest(
                id="relay",
                version="1",
                capabilities=frozenset(),
                harness_kind="internal",
                mediation_mode="in-process",
                evidence_tier="T2",
                resume="ledger-replay",
                write_scope=frozenset(),
                env_allowlist=frozenset(),
                known_bypass_paths=frozenset(),
                expertise="labelled",
                concurrency_cap=2,
            ),
        )
        mandate = _persisted_mandate(
            Scope(
                delegated_write_domains=("workspace",),
                max_delegated_children=1,
            )
        )
        request = TaskRequest(goal="fan out past a doomed sibling")
        request.mandate = mandate
        correlation_id = await orchestrator.submit(request)
        first = asyncio.ensure_future(
            orchestrator.mediate_delegation(
                sender="test",
                target="relay",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=AgentContext(
                    correlation_id=correlation_id,
                    permission_mode=PermissionMode.AUTO,
                ),
            )
        )
        await parked.arrived.wait()  # the sibling is mid-emit, its slot held
        with pytest.raises(RuntimeError, match="seed read failed"):
            await orchestrator.mediate_delegation(
                sender="test",
                target="relay",
                intent=MessageType.DELEGATION,
                payload={},
                ctx=AgentContext(
                    correlation_id=correlation_id,
                    permission_mode=PermissionMode.AUTO,
                ),
            )
        third = await orchestrator.mediate_delegation(
            sender="test",
            target="relay",
            intent=MessageType.DELEGATION,
            payload={},
            ctx=AgentContext(
                correlation_id=correlation_id,
                permission_mode=PermissionMode.AUTO,
            ),
        )
        parked.release.set()
        first_result = await first
        events = await ledger.read_correlation(correlation_id)

        assert first_result.ok is True
        assert relay.calls == 1  # the bound held: the third child never ran
        assert third.ok is False
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["DELEGATION_DEPTH_EXCEEDED"]
        # Every release matched a reservation its own call made: the held
        # slot survived the doomed exit and the refusal, then returned.
        assert orchestrator._live_delegated_children == {}


class TestMalformedBudgetsArePayloadContent:
    """Payload content can never raise out of ``mediate_delegation``: a
    crafted MANDATE_GRANTED payload with a negative budget reads back as
    no budget (``fail-closed-payload-budget-v1``), so an internal child
    keeps the compat rule and no BudgetLedger ValueError escapes."""

    async def test_a_negative_persisted_budget_never_escapes_mediation(
        self, ledger: LedgerStore
    ) -> None:
        target = _Target()
        caller = _Caller()
        orchestrator = ChiefOrchestrator(
            ledger,
            worker=target,
            permission_mode=PermissionMode.AUTO,
        )
        orchestrator.register(caller)
        correlation_id = await orchestrator.submit(TaskRequest(goal="bad budget"))
        await ledger.append(
            LedgerEvent(
                correlation_id=correlation_id,
                event_type=EventType.MANDATE_GRANTED,
                payload={"scope": {"budget": -3}},
            )
        )
        result = await caller.run(
            AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=correlation_id,
                sender="test",
                recipient="caller",
                intent=MessageType.DELEGATION,
            ),
            AgentContext(
                correlation_id=correlation_id,
                permission_mode=PermissionMode.AUTO,
            ),
        )
        events = await ledger.read_correlation(correlation_id)

        assert result.ok is True  # no ValueError escaped; the child ran
        assert target.calls == 1
        seed = orchestrator._dispatch_mandates[correlation_id]
        assert seed is not None
        assert seed.budget is None  # the malformed budget reads back absent
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(assigned) == 1


class TestHonestSpendEnforcementJournaling:
    """The ASSIGNED payload's ``spend_enforcement`` mirrors the
    assignment's obligations (dispatch's ``spend_enforced_by``), not the
    grant's verbatim word: "paa" for internal rows whatever the grant
    named, the provider-side authority for external rows — so the payload
    and the obligations can never contradict."""

    def _mandate(self, spend_enforcement: SpendAuthority) -> DispatchMandate:
        return DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({"workspace"}),
            spend_ceiling_usd=10.0,
            spend_enforcement=spend_enforcement,
        )

    def test_an_external_row_journals_provider_side_even_for_a_paa_grant(
        self,
    ) -> None:
        """A grant that claims "paa" cannot make it true for a vendor CLI:
        the journaled fact names the provider-side authority instead."""
        mandate = self._mandate(SpendAuthority.PAA)
        assert _journaled_spend_enforcement(mandate, "command") == "provider_side"
        assert _journaled_spend_enforcement(mandate, "acp") == "provider_side"

    def test_a_provider_side_grant_journals_paa_for_an_internal_row(self) -> None:
        """The mirror case: a grant that claims "provider_side" cannot move
        an in-process child's enforcement out of PAA — the journal repeats
        the obligations' own "paa" and leaves the grant word advisory."""
        mandate = self._mandate(SpendAuthority.PROVIDER_SIDE)
        assert _journaled_spend_enforcement(mandate, "internal") == "paa"

    def test_an_internal_row_journals_paa_for_a_paa_grant(self) -> None:
        mandate = self._mandate(SpendAuthority.PAA)
        assert _journaled_spend_enforcement(mandate, "internal") == "paa"

    def test_an_unnamed_authority_still_journals_paa_for_internal_rows(self) -> None:
        """The obligations name "paa" for an internal row unconditionally
        (the reservation the child launches under is the charge), so the
        journal mirrors that instead of the absent word."""
        mandate = DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({"workspace"}),
        )
        assert _journaled_spend_enforcement(mandate, "internal") == "paa"

    async def test_a_provider_side_grant_journals_paa_and_the_ceiling_for_an_internal_child(
        self, ledger: LedgerStore
    ) -> None:
        """End to end for the mirror case: the payload's
        ``spend_enforcement`` is "paa" (the grant's word is advisory), and
        the grant's ceiling still rides the payload as the cap."""
        mandate = _persisted_mandate(
            Scope(spend_ceiling_usd=10.0, spend_enforcement="provider_side")
        )
        result, target, events, _, _ = await _invoke_with(ledger, mandate)
        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        payload = assigned[0].payload
        assert payload["spend_enforcement"] == "paa"
        assert payload["spend_ceiling_usd"] == 10.0

    async def test_a_paa_grant_journals_paa_and_the_ceiling_for_an_internal_child(
        self, ledger: LedgerStore
    ) -> None:
        """The journal facts, end to end, for an internal winner: the
        payload's ``spend_enforcement`` matches the grant (and the
        obligations' own "paa"), and the grant's ceiling is the journaled
        cap."""
        mandate = _persisted_mandate(
            Scope(spend_ceiling_usd=10.0, spend_enforcement="paa")
        )
        result, target, events, _, _ = await _invoke_with(ledger, mandate)
        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        payload = assigned[0].payload
        assert payload["spend_enforcement"] == "paa"
        assert payload["spend_ceiling_usd"] == 10.0


class TestExpressedGrantsStayFailClosed:
    """A grant that *expressed* delegated authority keeps its delegation
    gates even when the profile ceiling intersects that authority to
    empty — fail-closed on expressed facts, never silently the legacy
    shape."""

    async def test_a_ceiling_emptied_grant_still_gates_the_grandchild(
        self, ledger: LedgerStore
    ) -> None:
        """The grant delegates the "workspace" domain; the READ_ONLY
        posture's ceiling intersects it to empty. The chain still runs at
        depth 1 (the relay holds no capabilities and writes nothing), but
        the depth-2 grandchild is refused by the delegation-shape gate
        (spawn_children was never granted), not waved through as legacy."""

        class _DelegatingAgent(Agent):
            can_delegate = True

            def __init__(self, name: str, target: str) -> None:
                super().__init__(name=name)
                self._target = target

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                return await self.delegate(
                    self._target, MessageType.DELEGATION, {}, ctx
                )

        class _TerminalAgent(Agent):
            role = AgentRole.WORKER

            def __init__(self, name: str) -> None:
                super().__init__(name=name)
                self.calls = 0

            async def handle(
                self, message: AgentMessage, ctx: AgentContext
            ) -> AgentResult[Any]:
                self.calls += 1
                return AgentResult.success({"ran": True})

        relay = _TerminalAgent("echo")  # the depth-2 grandchild must never run
        caller = _DelegatingAgent("chain-caller", "relay")
        orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
        orchestrator.register(caller)
        orchestrator.register(
            _DelegatingAgent("relay", "echo"),
            manifest=SubagentManifest(
                id="relay",
                version="1",
                capabilities=frozenset(),
                harness_kind="internal",
                mediation_mode="in-process",
                evidence_tier="T2",
                resume="ledger-replay",
                write_scope=frozenset(),
                env_allowlist=frozenset(),
                known_bypass_paths=frozenset(),
                expertise="labelled",
            ),
        )
        orchestrator.register(relay)
        mandate = _persisted_mandate(Scope(delegated_write_domains=("workspace",)))
        request = TaskRequest(goal="delegate a chain")
        request.mandate = mandate
        correlation_id = await orchestrator.submit(request)
        ctx = AgentContext(
            correlation_id=correlation_id,
            modality=ComplexityModality.MAX,
            permission_mode=PermissionMode.READ_ONLY,
            policy_profile=PolicyProfile.READ_ONLY,
        )
        result = await caller.run(
            AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=correlation_id,
                sender="test",
                recipient="chain-caller",
                intent=MessageType.DELEGATION,
            ),
            ctx,
        )
        events = await ledger.read_correlation(correlation_id)

        assert result.ok is False
        assert relay.calls == 0  # the grandchild never started
        refused = [
            event.payload["reason"]
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert refused == ["DELEGATION_DEPTH_EXCEEDED"]
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(assigned) == 1  # the depth-1 relay ran; only the grandchild fell


class TestInternalChildrenRunThroughTheAdapterRegistry:
    """One execution path: an internal child runs through the adapter the
    registry builds, not through a duplicated ``agent.run`` tail.

    The registry row for INTERNAL is a *factory* — the adapter is
    per-invocation state (one agent under one host-minted child context) —
    so the test overrides the factory at the host seam and watches the
    orchestrator hand it exactly the pieces ``mediate_delegation`` holds at
    the invocation moment.
    """

    async def test_an_internal_child_runs_through_the_registered_factory(
        self, ledger: LedgerStore
    ) -> None:
        built: list[dict[str, Any]] = []

        def factory(
            agent: Agent,
            child_ctx: AgentContext,
            *,
            sender: str,
            intent: MessageType,
            payload: dict[str, Any],
        ) -> Any:
            built.append(
                {
                    "agent": agent,
                    "child_ctx": child_ctx,
                    "sender": sender,
                    "intent": intent,
                    "payload": payload,
                }
            )
            return InternalPythonAgentAdapter(
                agent, child_ctx, sender=sender, intent=intent, payload=payload
            )

        worker = _Target()
        caller = _Caller()
        orchestrator = ChiefOrchestrator(
            ledger, worker=worker, permission_mode=PermissionMode.AUTO
        )
        orchestrator.register_adapter_factory(AdapterKind.INTERNAL, factory)
        orchestrator.register(caller)
        correlation_id = await orchestrator.submit(TaskRequest(goal="delegate once"))
        ctx = AgentContext(
            correlation_id=correlation_id,
            permission_mode=PermissionMode.AUTO,
        )
        result = await caller.run(
            AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=correlation_id,
                sender="test",
                recipient="caller",
                intent=MessageType.DELEGATION,
            ),
            ctx,
        )

        assert result.ok is True
        assert worker.calls == 1  # the agent ran, through the adapter
        assert len(built) == 1  # exactly one adapter was built for one child
        row = built[0]
        assert row["agent"] is worker
        assert row["sender"] == "caller"
        assert row["intent"] is MessageType.DELEGATION
        assert row["payload"] == {}
        assert row["child_ctx"].correlation_id == correlation_id

    async def test_the_built_in_factory_produces_the_internal_adapter(
        self, ledger: LedgerStore
    ) -> None:
        from paa.agents import orchestrator as orchestrator_module

        factory = orchestrator_module._internal_adapter_factory()
        assert factory is not None
        parent = AgentContext(
            correlation_id=uuid.uuid4(),
            permission_mode=PermissionMode.AUTO,
        )
        adapter = factory(
            parent.child(),
            parent,
            sender="s",
            intent=MessageType.DELEGATION,
            payload={},
        )
        assert isinstance(adapter, InternalPythonAgentAdapter)
        assert adapter.adapter_kind is AdapterKind.INTERNAL

        # None registers as absent, and the absent factory refuses the kind
        # with the typed reason — the placeholder behaviour, factory-shaped.
        monkey = pytest.MonkeyPatch()
        monkey.setattr(orchestrator_module, "_internal_adapter_factory", lambda: None)
        try:
            assert orchestrator_module._internal_adapter_factory() is None
        finally:
            monkey.undo()

    async def test_an_internal_child_refuses_without_any_factory(
        self, ledger: LedgerStore
    ) -> None:
        from paa.agents import orchestrator as orchestrator_module

        worker = _Target()
        caller = _Caller()
        orchestrator = ChiefOrchestrator(
            ledger, worker=worker, permission_mode=PermissionMode.AUTO
        )
        orchestrator.register(caller)
        correlation_id = await orchestrator.submit(TaskRequest(goal="delegate once"))
        ctx = AgentContext(
            correlation_id=correlation_id,
            permission_mode=PermissionMode.AUTO,
        )

        def no_factory() -> None:
            return None

        with pytest.MonkeyPatch.context() as monkey:
            monkey.setattr(
                orchestrator_module, "_internal_adapter_factory", no_factory
            )
            result = await caller.run(
                AgentMessage(
                    task_id=uuid.uuid4(),
                    correlation_id=correlation_id,
                    sender="test",
                    recipient="caller",
                    intent=MessageType.DELEGATION,
                ),
                ctx,
            )

        assert result.ok is False
        assert result.error["reason"] == "ADAPTER_NOT_REGISTERED"
        assert worker.calls == 0  # nothing ran without an adapter to run it
