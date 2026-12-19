"""Production-path tests for manifest-authoritative subagent dispatch."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.dispatch import DispatchMandate, SpendAuthority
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
        # journaled) and the completion reconciled with unknown usage —
        # the bound the child launched under is the charge.
        assert assigned[0].payload["budget_remaining_steps"] == 4
        ledger_view = orchestrator._budget_ledgers[cid]
        assert ledger_view.committed == 1
        assert ledger_view.unknown_usage == 1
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
        assert payload["spend_enforcement"] == "unavailable"
        assert payload["budget_remaining_steps"] is None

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
        assert payload["budget_remaining_steps"] is None
        assert list(payload["delegated_write_domains"]) == []
        assert payload["spend_enforcement"] == "unavailable"


class TestConcurrentChildrenDrawOnOneGrant:
    """Two delegations race one grant's budget through real await points
    (the ledger store's own awaits): reserve-before-launch means exactly
    one allowance exists between them."""

    async def test_concurrent_children_never_double_spend_the_grant(
        self, ledger: LedgerStore
    ) -> None:
        """Exactly one child runs; the ASSIGNED payload carries the
        post-reservation view (0 steps left of 1), and the loser is
        refused BUDGET_EXCEEDED before it starts."""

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
        assert refused.count("BUDGET_EXCEEDED") == 1


class TestHonestSpendEnforcementJournaling:
    """The ASSIGNED payload's ``spend_enforcement`` is reconciled against
    the winning manifest, not journaled mandate-verbatim: "paa" only when
    the winner is internal, the provider-side authority for external rows
    — so the payload and the assignment's ``spend_enforced_by`` can never
    contradict."""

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

    def test_an_internal_row_keeps_the_grant_word(self) -> None:
        mandate = self._mandate(SpendAuthority.PAA)
        assert _journaled_spend_enforcement(mandate, "internal") == "paa"

    def test_an_unnamed_authority_stays_unavailable_for_internal_rows(self) -> None:
        mandate = DispatchMandate(
            policy=PolicyProfile.WORKSPACE_WRITE,
            allowed_write_scope=frozenset({"workspace"}),
        )
        assert _journaled_spend_enforcement(mandate, "internal") == "unavailable"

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
