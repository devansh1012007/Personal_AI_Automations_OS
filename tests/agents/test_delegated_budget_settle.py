"""The delegated budget settle: attested usage reconciles, units honest (C4).

``mediate_delegation``'s finally settles every admitted child with the
adapter's attested usage — converted to the steps ledger's unit by the
``attested-usage-settles-known-at-the-bound-v1`` rule (INV-06 §(a)2
resolved per §(a)5: a token attestation is journal material, never a raw
step count) — while a child without an attestation keeps settling as
unknown usage, the reservation remaining the charge. The tests pin the
settle through the real delegation path (the same harness shape the
child-lifecycle suite drives) plus the derivation's hostile shapes.
"""

from __future__ import annotations

import uuid
from typing import Any

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
)
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.agents.orchestrator import (
    ChiefOrchestrator,
    TaskRequest,
    _attested_usage_steps,
)
from paa.core.types import AgentRole, PermissionMode
from paa.ledger.mandate import Mandate, MandateBasis, PolicyVersion, RequesterAsserted, Scope
from paa.ledger.store import LedgerStore

MANIFEST_ID = "ext-cmd"


class _Caller(Agent):
    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self, target: str) -> None:
        super().__init__(name="caller")
        self._target = target

    async def handle(
        self, message: AgentMessage, ctx: AgentContext
    ) -> AgentResult[Any]:
        return await self.delegate(
            self._target, MessageType.DELEGATION, {"goal": "external work"}, ctx
        )


class _Target(Agent):
    """An internal worker whose attested token usage is scripted per test."""

    role = AgentRole.WORKER

    def __init__(self, tokens_consumed: int) -> None:
        super().__init__(name="worker")
        self._tokens = tokens_consumed

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return AgentResult.success({"ran": True}, tokens_consumed=self._tokens)


class _ScriptedAdapter:
    """A real SubagentAdapter implementation with a scripted result."""

    def __init__(self, result: InvocationResult) -> None:
        self._result = result

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        return self._result


def _ext_manifest() -> SubagentManifest:
    return SubagentManifest(
        id=MANIFEST_ID,
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command",
        mediation_mode="unmediated",
        evidence_tier="T1",
        resume="vendor-session",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=600,
    )


def _internal_result(
    *,
    usage_note: str | None,
    outcome: InvocationOutcome = InvocationOutcome.COMPLETED,
    exit_state: str | None = "ok",
) -> InvocationResult:
    return InvocationResult(
        outcome=outcome,
        evidence_tier_achieved="T2",
        result_text="bounded output",
        result_digest="a" * 64,
        exit_state=exit_state,
        usage_note=usage_note,
    )


def _scope(budget: int = 5) -> Scope:
    # The delegated authority is expressed and covers the shipped worker
    # manifest's own capabilities (an expressed grant must fit every
    # capability the manifest holds — the dispatcher's scope gate), so the
    # internal path is admitted; the external command manifest's single
    # "refactor" capability fits the same grant.
    return Scope(
        budget=budget,
        delegated_write_domains=["workspace"],
        allowed_capabilities=["refactor", "test-fix", "research"],
        resume_policy="park",
    )


def _persisted_mandate(scope: Scope) -> Mandate:
    return Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="test"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
        scope=scope,
    )


async def _delegate_internal(
    ledger: LedgerStore,
    *,
    factory: Any,
    scope: Scope,
) -> tuple[ChiefOrchestrator, uuid.UUID]:
    """Run one internal delegation under a budgeted grant and return the
    orchestrator (for its budget ledger) and the correlation id."""
    worker = _Target(tokens_consumed=0)  # unused: the factory scripts the result
    orchestrator = ChiefOrchestrator(
        ledger,
        worker=worker,
        permission_mode=PermissionMode.AUTO,
    )
    orchestrator.register_adapter_factory(AdapterKind.INTERNAL, factory)
    caller = _Caller("worker")
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    request.mandate = _persisted_mandate(scope)
    correlation_id = await orchestrator.submit(request)
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
    )
    await caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    return orchestrator, correlation_id


def _factory_for(result: InvocationResult) -> Any:
    def factory(
        agent: Agent,
        child_ctx: AgentContext,
        *,
        sender: str,
        intent: MessageType,
        payload: dict[str, Any],
    ) -> Any:
        del agent, child_ctx, sender, intent, payload
        return _ScriptedAdapter(result)

    return factory


async def _delegate_external(
    ledger: LedgerStore,
    *,
    result: InvocationResult,
    scope: Scope,
    tmp_path: Any,
) -> tuple[ChiefOrchestrator, uuid.UUID]:
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_ext_manifest()]),
    )
    orchestrator.register_adapter(AdapterKind.COMMAND, _ScriptedAdapter(result))
    caller = _Caller(MANIFEST_ID)
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    request.mandate = _persisted_mandate(scope)
    correlation_id = await orchestrator.submit(request)
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
        metadata={"workspace_path": str(tmp_path)},
    )
    await caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    return orchestrator, correlation_id


def _settled(orchestrator: ChiefOrchestrator, correlation_id: uuid.UUID) -> Any:
    """The single settled reconciliation row of the lineage's budget ledger."""
    rows = orchestrator._budget_ledgers[correlation_id].invocations
    assert len(rows) == 1
    return rows[0]


# -- the derivation (the units rule, pinned at the unit level) -------------


def test_the_attestation_converts_to_the_ledger_unit_at_the_bound() -> None:
    # The reservation is the conversion's anchor (the
    # attested-usage-settles-known-at-the-bound-v1 rule): a positive token
    # attestation converts to the bound the child launched under — never the
    # raw token count, and never a sub-reservation token count either (2
    # tokens are not 2 steps); a zero attestation converts to zero, because
    # zero is zero in every unit.
    result = _internal_result(
        usage_note="tokens_consumed=12 latency_ms=1.000 model_used=fake"
    )
    assert _attested_usage_steps([result], reserved=1) == 1
    assert _attested_usage_steps([result], reserved=5) == 5
    two = _internal_result(usage_note="tokens_consumed=2 latency_ms=1.000")
    assert _attested_usage_steps([two], reserved=5) == 5
    zero = _internal_result(usage_note="tokens_consumed=0")
    assert _attested_usage_steps([zero], reserved=1) == 0
    assert _attested_usage_steps([zero], reserved=5) == 0


def test_a_shape_the_settle_does_not_recognise_is_honest_unknown() -> None:
    # Malformed or foreign attestations never coerce to a number: a
    # reordered note, a negative, a float, prose, or no attestation at all
    # convert to unknown usage (INV-06 §(d)'s malformed-usage rule).
    unknown: list[InvocationResult | None] = [
        _internal_result(usage_note=None),  # no attestation
        _internal_result(usage_note="latency_ms=1.000 tokens_consumed=12"),
        _internal_result(usage_note="tokens_consumed=-5 latency_ms=1.000"),
        _internal_result(usage_note="tokens_consumed=12.5 latency_ms=1.000"),
        _internal_result(usage_note="the child worked quite hard"),
        _internal_result(usage_note=""),
    ]
    for result in unknown:
        assert _attested_usage_steps([result], reserved=1) is None
    assert _attested_usage_steps([], reserved=1) is None


# -- the settle, through the real delegation paths -------------------------


async def test_an_internal_child_with_attested_usage_settles_known_usage(
    ledger: LedgerStore,
) -> None:
    # C4's headline change: a child that attests usage no longer settles as
    # unknown — the reservation settles as *known* usage (clamped to the
    # bound it launched under), and the ledger's unknown counter stays zero.
    orchestrator, cid = await _delegate_internal(
        ledger,
        factory=_factory_for(
            _internal_result(
                usage_note="tokens_consumed=12 latency_ms=1.000 model_used=fake"
            )
        ),
        scope=_scope(),
    )
    row = _settled(orchestrator, cid)
    assert row.usage_steps == 1  # 12 tokens, clamped to the 1-step reservation
    assert row.charged_steps == 1
    assert orchestrator._budget_ledgers[cid].unknown_usage == 0


async def test_an_internal_child_attesting_zero_usage_releases_the_reservation(
    ledger: LedgerStore,
) -> None:
    # The honest delta the clamp buys: a child that demonstrably consumed
    # nothing settles zero and releases its whole reservation — it no longer
    # charges the bound it never spent.
    orchestrator, cid = await _delegate_internal(
        ledger,
        factory=_factory_for(
            _internal_result(usage_note="tokens_consumed=0 latency_ms=1.000")
        ),
        scope=_scope(),
    )
    row = _settled(orchestrator, cid)
    assert row.usage_steps == 0
    assert row.charged_steps == 0
    assert orchestrator._budget_ledgers[cid].remaining == 5


async def test_the_attestation_never_charges_more_than_the_reservation(
    ledger: LedgerStore,
) -> None:
    # INV-06 §(a)5's grant-semantics rule, pinned end to end: a hostile or
    # enormous token attestation cannot eat the grant — the charge is the
    # bound the child launched under, and the grant's remaining steps stay
    # available to the lineage's later children.
    orchestrator, cid = await _delegate_internal(
        ledger,
        factory=_factory_for(
            _internal_result(usage_note="tokens_consumed=100000 latency_ms=1.000")
        ),
        scope=_scope(),
    )
    row = _settled(orchestrator, cid)
    assert row.usage_steps == 1
    assert row.charged_steps == 1
    assert orchestrator._budget_ledgers[cid].committed == 1
    assert orchestrator._budget_ledgers[cid].remaining == 4


async def test_a_child_without_an_attestation_keeps_settling_unknown(
    ledger: LedgerStore, tmp_path: Any
) -> None:
    # The unknown-usage rule is preserved verbatim for genuinely-unknown
    # cases: an external child without attestation, and a timed-out child
    # whose adapter attests nothing, both charge the reservation and count
    # as unknown.
    orchestrator, cid = await _delegate_external(
        ledger, result=_internal_result(usage_note=None), scope=_scope(), tmp_path=tmp_path
    )
    row = _settled(orchestrator, cid)
    assert row.usage_steps is None
    assert row.charged_steps == 1  # the reservation it launched under
    assert orchestrator._budget_ledgers[cid].unknown_usage == 1

    timed_out = _internal_result(
        usage_note=None, outcome=InvocationOutcome.TIMEOUT, exit_state=None
    )
    orchestrator2, cid2 = await _delegate_internal(
        ledger, factory=_factory_for(timed_out), scope=_scope()
    )
    row2 = _settled(orchestrator2, cid2)
    assert row2.usage_steps is None
    assert orchestrator2._budget_ledgers[cid2].unknown_usage == 1


async def test_the_real_internal_adapter_feeds_the_settle_end_to_end(
    ledger: LedgerStore,
) -> None:
    # The production internal path, not a scripted adapter: the real
    # InternalPythonAgentAdapter wraps a worker whose AgentResult attests
    # tokens, renders the note, and the settle converts it — positive usage
    # settles known, and the default zero-token worker settles zero.
    from paa.agents.internal_adapter import InternalPythonAgentAdapter

    def real_factory(
        agent: Agent,
        child_ctx: AgentContext,
        *,
        sender: str,
        intent: MessageType,
        payload: dict[str, Any],
    ) -> Any:
        return InternalPythonAgentAdapter(
            agent, child_ctx, sender=sender, intent=intent, payload=payload
        )

    worker = _Target(tokens_consumed=7)
    orchestrator = ChiefOrchestrator(
        ledger, worker=worker, permission_mode=PermissionMode.AUTO
    )
    orchestrator.register_adapter_factory(AdapterKind.INTERNAL, real_factory)
    caller = _Caller("worker")
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    request.mandate = _persisted_mandate(_scope())
    correlation_id = await orchestrator.submit(request)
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
    row = _settled(orchestrator, correlation_id)
    assert row.usage_steps == 1  # 7 attested tokens, clamped to the reservation
    assert orchestrator._budget_ledgers[correlation_id].unknown_usage == 0

    zero_worker = _Target(tokens_consumed=0)
    orchestrator2 = ChiefOrchestrator(
        ledger, worker=zero_worker, permission_mode=PermissionMode.AUTO
    )
    orchestrator2.register_adapter_factory(AdapterKind.INTERNAL, real_factory)
    caller2 = _Caller("worker")
    orchestrator2.register(caller2)
    request2 = TaskRequest(goal="delegate once")
    request2.mandate = _persisted_mandate(_scope())
    correlation_id2 = await orchestrator2.submit(request2)
    ctx2 = AgentContext(
        correlation_id=correlation_id2,
        permission_mode=PermissionMode.AUTO,
    )
    await caller2.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id2,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx2,
    )
    row2 = _settled(orchestrator2, correlation_id2)
    assert row2.usage_steps == 0  # the default worker attests zero tokens
    assert row2.charged_steps == 0


async def test_the_settle_is_settle_once_never_a_double_charge(
    ledger: LedgerStore,
) -> None:
    # Idempotency through the delegation path: after the settle, a re-run of
    # the same reconcile (a redelivered completion, a retried dispatch)
    # returns the first settlement and never charges twice.
    orchestrator, cid = await _delegate_internal(
        ledger,
        factory=_factory_for(
            _internal_result(usage_note="tokens_consumed=12 latency_ms=1.000")
        ),
        scope=_scope(),
    )
    budget = orchestrator._budget_ledgers[cid]
    row = _settled(orchestrator, cid)
    again = budget.reconcile(row.invocation_key, row.usage_steps)
    assert again.charged_steps == row.charged_steps
    assert again.usage_steps == row.usage_steps
    assert budget.committed == 1
    assert budget.unknown_usage == 0


async def test_the_settle_runs_on_every_admitted_child_once(
    ledger: LedgerStore,
) -> None:
    # Two sibling delegations under one grant settle independently: each
    # child reserves its own step, each settle consumes its own attestation,
    # and the committed total is the sum of the settled charges.
    seen: list[InvocationResult] = []

    def counting_factory(
        agent: Agent,
        child_ctx: AgentContext,
        *,
        sender: str,
        intent: MessageType,
        payload: dict[str, Any],
    ) -> Any:
        note = f"tokens_consumed={len(seen) + 10} latency_ms=1.000"
        result = _internal_result(usage_note=note)
        seen.append(result)
        return _ScriptedAdapter(result)

    orchestrator, cid = await _delegate_internal(
        ledger, factory=counting_factory, scope=_scope()
    )
    caller = _Caller("worker")
    orchestrator.register(caller)
    ctx = AgentContext(
        correlation_id=cid,
        permission_mode=PermissionMode.AUTO,
    )
    for _ in range(2):
        await caller.run(
            AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=cid,
                sender="test",
                recipient="caller",
                intent=MessageType.DELEGATION,
            ),
            ctx,
        )
    rows = orchestrator._budget_ledgers[cid].invocations
    assert len(rows) == 3  # the harness's own delegation plus the two above
    assert all(row.usage_steps == 1 for row in rows)
    assert orchestrator._budget_ledgers[cid].committed == 3
    assert orchestrator._budget_ledgers[cid].remaining == 2
