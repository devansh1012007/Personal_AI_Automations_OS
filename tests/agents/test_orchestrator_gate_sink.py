"""The orchestrator-backed GateSink: package gates reach the operator row (C2).

A package's ``ctx.gate`` request, routed through
:class:`~paa.agents.orchestrator.OrchestratorGateSink`, must land where every
other human gate lands: one ``AWAITING_HUMAN_ATTESTATION`` row in the serving
run's lineage, carrying the full question text (the operator surface's whole
point is readability), the evidence refs, and the ``kind: package`` origin —
with the gate id being the discriminator the operator path answers, and the
ledger's own idempotency suppressing redeliveries (INV-05 §C2's design).
"""

from __future__ import annotations

import uuid

import pytest

from paa.agents.base import AgentContext
from paa.agents.orchestrator import ChiefOrchestrator, OrchestratorGateSink, TaskRequest
from paa.core.types import EventType, PermissionMode
from paa.ledger.replay import TaskPhase, project
from paa.ledger.store import LedgerStore
from paa.pipelines.rpc_contracts import GATE_QUESTION_MAX_BYTES, GateRequest


def _origin() -> dict[str, str | int]:
    return {
        "kind": "package",
        "run_id": "run-7",
        "seq": 12,
        "package": "acme-helper",
        "package_version": "1.2.3",
    }


def _request(question: str = "Ship the fix without the migration?") -> GateRequest:
    return GateRequest(question=question, evidence={"file": "src/a.py", "lines": 42})


async def _sink(
    ledger: LedgerStore,
) -> tuple[OrchestratorGateSink, ChiefOrchestrator, uuid.UUID, AgentContext]:
    orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
    correlation_id = await orchestrator.submit(
        TaskRequest(goal="a run that parks on a package gate")
    )
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
    )
    return OrchestratorGateSink(orchestrator, ctx), orchestrator, correlation_id, ctx


def _awaiting_rows(events):
    return [
        event
        for event in events
        if event.event_type is EventType.AWAITING_HUMAN_ATTESTATION
    ]


async def test_a_package_gate_emits_the_awaiting_row_in_the_lineage(
    ledger: LedgerStore,
) -> None:
    # The row is the operator surface: the question text is visible in the
    # payload (readable, not a digest), the evidence refs ride, and the
    # origin facts — kind: package above all — record where the gate came
    # from so the operator path can distinguish it from a stage question.
    sink, _, correlation_id, _ = await _sink(ledger)
    gate_id = await sink.open_gate(_request(), origin=_origin())

    rows = _awaiting_rows(await ledger.read_correlation(correlation_id))
    assert len(rows) == 1
    payload = rows[0].payload
    assert payload["question"] == "Ship the fix without the migration?"
    assert payload["evidence"] == {"file": "src/a.py", "lines": 42}
    assert payload["origin"] == _origin()
    assert payload["origin"]["kind"] == "package"
    # The gate id is the discriminator the row itself carries — minted by
    # the orchestrator, never self-minted at the seam.
    assert gate_id == rows[0].discriminator
    assert gate_id == "gate:worker:1"


async def test_a_redelivery_re_mints_the_same_id_and_the_ledger_suppresses_it(
    ledger: LedgerStore,
) -> None:
    # Replay safety (INV-05 §C2 point 4a): the ordinal counts answered
    # questions only, so a redelivery of an unanswered question re-mints
    # the same discriminator — the ledger's idempotency key suppresses the
    # duplicate row, and the sink hands back the same id.
    sink, _, correlation_id, _ = await _sink(ledger)
    first = await sink.open_gate(_request(), origin=_origin())
    second = await sink.open_gate(_request(), origin=_origin())

    assert first == second
    rows = _awaiting_rows(await ledger.read_correlation(correlation_id))
    assert len(rows) == 1
    assert rows[0].discriminator == first


async def test_the_gate_is_answered_by_the_operator_path(
    ledger: LedgerStore,
) -> None:
    # Only a real caller clears: the projection parks on AWAITING_HUMAN and
    # clear_human_gate answers the open question, releasing the lineage
    # with the gate's discriminator named in the release row.
    sink, orchestrator, correlation_id, _ = await _sink(ledger)
    gate_id = await sink.open_gate(_request(), origin=_origin())

    parked = await project(ledger, correlation_id)
    assert parked.phase is TaskPhase.AWAITING_HUMAN

    cleared = await orchestrator.clear_human_gate(correlation_id, approved=True)
    assert cleared.phase is not TaskPhase.AWAITING_HUMAN

    events = await ledger.read_correlation(correlation_id)
    released = [
        event
        for event in events
        if event.event_type is EventType.HUMAN_GATE_CLEARED
    ]
    assert len(released) == 1
    assert released[0].payload["gate"] == gate_id
    assert released[0].discriminator == gate_id


async def test_a_second_question_after_an_answer_is_a_new_gate(
    ledger: LedgerStore,
) -> None:
    # A genuinely new question can only be asked after the previous one was
    # answered — the ordinal moves, the discriminator (and the id) differ,
    # and the lineage holds two rows, not one suppressed duplicate.
    sink, orchestrator, correlation_id, _ = await _sink(ledger)
    first = await sink.open_gate(_request(), origin=_origin())
    await orchestrator.clear_human_gate(correlation_id, approved=True)
    second = await sink.open_gate(
        _request("And the follow-up question, answered?"), origin=_origin()
    )

    assert second == "gate:worker:2"
    assert second != first
    rows = _awaiting_rows(await ledger.read_correlation(correlation_id))
    assert len(rows) == 2
    assert {row.discriminator for row in rows} == {first, second}
    # Replay of the lineage reproduces both rows exactly — the fold treats
    # the rows as payload-only, no phase change beyond the parked state the
    # operator path reads.
    projection = await project(ledger, correlation_id)
    assert projection.phase is TaskPhase.AWAITING_HUMAN


async def test_an_oversized_question_is_refused_before_the_row_is_written(
    ledger: LedgerStore,
) -> None:
    # The wire's own parse bounds the question at GATE_QUESTION_MAX_BYTES;
    # a request built directly bypassed that, and the sink refuses it as a
    # host-contract breach — loudly, with no row journalled.
    sink, _, correlation_id, _ = await _sink(ledger)
    oversized = "x" * (GATE_QUESTION_MAX_BYTES + 1)

    with pytest.raises(ValueError, match="gate question may not exceed"):
        await sink.open_gate(GateRequest(question=oversized, evidence={}), origin=_origin())

    assert _awaiting_rows(await ledger.read_correlation(correlation_id)) == []


def test_the_sink_matches_the_pipelines_gate_sink_protocol():
    # The structural match the brief sanctions: the sink's open_gate is the
    # protocol's shape — the same parameter names, in the same kinds, with
    # an awaited str return — so the RPC host accepts it wherever it takes
    # a GateSink, and orchestrator.py itself never imports the host module
    # at runtime (the agents layer does not pull the wire transport in).
    import inspect

    from paa.pipelines.rpc_host import GateSink

    signature = inspect.signature(OrchestratorGateSink.open_gate)
    protocol = inspect.signature(GateSink.open_gate)
    assert list(signature.parameters) == list(protocol.parameters)
    for name, parameter in signature.parameters.items():
        assert parameter.kind is protocol.parameters[name].kind
    assert inspect.iscoroutinefunction(OrchestratorGateSink.open_gate)
