"""The orchestrator-backed gate sink wired at the host seam (C2 host side).

D-007, resolved first (the brief's §4): ``src/paa/pipelines/sandboxed.py``'s
``RpcPipelineHost`` reference is a *comment* — "the same one
RpcPipelineHost.run applies" at sandboxed.py:235 — plus a function-local
import of the ``_range_satisfied`` helper (:240), never a constructor call.
A repo-wide search finds no production construction site for the RPC host
at all: only the module itself, this test directory's two files, and an
example shell comment name it. There is therefore no real construction site
to wire an orchestrator-backed sink at — that wiring belongs to whoever
lands the facade-adapter run door — and no new production surface may be
created here (scope discipline).

What this file lands is the host-side *acceptance* instead: the
:class:`~paa.pipelines.rpc_host.GateSink` seam is runtime-checkable, the
orchestrator-backed sink (:class:`~paa.agents.orchestrator.OrchestratorGateSink`,
implemented out-of-layer without importing the pipelines module) is pinned
conformant to it, and an end-to-end test wires it into a real
:class:`~paa.pipelines.rpc_host.RpcPipelineHost` over the real serving
stack — real framing, real journal, real orchestrator, real ledger — and
proves the operator row emits: one ``AWAITING_HUMAN_ATTESTATION`` row in
the serving run's lineage carrying the full question text (the operator
surface's point is readability; the pipeline journal keeps only a digest),
the evidence refs, and the ``kind: package`` origin; the gate id the
package receives is the discriminator the operator path answers; the
projection parks on it; an idempotent duplicate is served from the record
without re-opening the sink; and only a real caller
(:meth:`ChiefOrchestrator.clear_human_gate`) can answer it. Production
emission activates when the run door constructs the host with this sink.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from paa.agents.base import AgentContext
from paa.agents.orchestrator import ChiefOrchestrator, OrchestratorGateSink, TaskRequest
from paa.core.types import EventType, PermissionMode
from paa.ledger.replay import TaskPhase, project
from paa.ledger.store import LedgerStore
from paa.pipelines.journal import CallOutcome, read_call_journal
from paa.pipelines.rpc_host import GateSink
from tests.pipelines.test_rpc_reshaped import (
    _BEARER,
    _FakeVerifier,
    _host,
    _WireClient,
)

#: The one question the fixture package asks; distinctive enough that a
#: never-in-the-wrong-lineage assertion can grep for it.
_QUESTION = "Ship the fix without the migration?"

#: The discriminator the orchestrator mints for the first unanswered
#: worker-role question — the id the operator path answers by name.
_EXPECTED_GATE_ID = "gate:worker:1"


async def _serving_run(
    ledger: LedgerStore,
) -> tuple[ChiefOrchestrator, AgentContext, uuid.UUID]:
    """The serving run: a real orchestrator over the same ledger.

    The facade-adapter integration will construct the sink with the
    serving run's ``AgentContext``; this stands in for exactly that
    wiring with the two real classes, nothing doubled.
    """
    orchestrator = ChiefOrchestrator(ledger, permission_mode=PermissionMode.AUTO)
    correlation_id = await orchestrator.submit(
        TaskRequest(goal="serve the pipeline run that parks on a package gate")
    )
    ctx = AgentContext(correlation_id=correlation_id, permission_mode=PermissionMode.AUTO)
    return orchestrator, ctx, correlation_id


def _awaiting_rows(events: list) -> list:
    return [
        event
        for event in events
        if event.event_type is EventType.AWAITING_HUMAN_ATTESTATION
    ]


class _CountingSink:
    """Transparent instrumentation around the real orchestrator sink.

    Forwards every ``open_gate`` verbatim and counts the invocations —
    the duplicate-does-not-reopen property needs to observe the seam it
    is about without altering it: the orchestrator behind it is real.
    """

    def __init__(self, inner: OrchestratorGateSink) -> None:
        self._inner = inner
        self.opened = 0

    async def open_gate(self, request, *, origin) -> str:
        self.opened += 1
        return await self._inner.open_gate(request, origin=origin)


class TestOrchestratorGateSinkWiring:
    """C2: the host accepts the sink; the sink reaches the operator row."""

    async def test_the_out_of_layer_sink_is_conformant_with_the_host_seam(
        self, ledger: LedgerStore
    ) -> None:
        # The acceptance door: the agents-layer sink deliberately does not
        # import the pipelines module, so the seam's runtime-checkable
        # protocol is where the two shapes are pinned together. This fails
        # if either side renames or drops open_gate.
        orchestrator, ctx, _cid = await _serving_run(ledger)
        sink = OrchestratorGateSink(orchestrator, ctx)
        assert isinstance(sink, GateSink)

    async def test_a_package_gate_emits_the_operator_row_over_the_real_serving_stack(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        # End to end: a real frame served by the real host stack, through
        # the orchestrator-backed sink, into the serving run's lineage.
        orchestrator, ctx, correlation_id = await _serving_run(ledger)
        sink = _CountingSink(OrchestratorGateSink(orchestrator, ctx))
        _h, client, _session, run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        reply = await _gate(client, seq=1)

        # The package received the discriminator the operator path answers
        # — minted by the orchestrator, never self-minted at the seam.
        assert reply["result"] == {"gate_id": _EXPECTED_GATE_ID, "state": "parked"}
        # One row in the serving run's lineage: the operator surface's
        # whole point is readable question text (the pipeline journal
        # carries the question only as a digest, §6.4's redaction).
        rows = _awaiting_rows(await ledger.read_correlation(correlation_id))
        assert len(rows) == 1
        payload = rows[0].payload
        assert payload["question"] == _QUESTION
        assert payload["evidence"] == {"paths": ["report.md"]}
        # The origin is the host-derived fact the operator path uses to
        # tell a package-created gate from a stage question.
        assert payload["origin"] == {
            "kind": "package",
            "run_id": str(run_id),
            "seq": 1,
            "package": "fixture.rpc",
            "package_version": "1.0.0",
        }
        # The projection parks on the answer — the row every operator
        # surface reads (CLI status, TUI panel, API awaiting_reason).
        assert (await project(ledger, correlation_id)).phase is TaskPhase.AWAITING_HUMAN
        # The pipeline-side audit stays complete: the gate call's own
        # journal row landed and completed on the pipeline run's stream.
        records = await read_call_journal(ledger, run_id)
        assert [(r.seq, r.method, r.outcome) for r in records] == [
            (1, "gate", CallOutcome.COMPLETED)
        ]

    async def test_an_idempotent_duplicate_does_not_reopen_the_operator_gate(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        # The §6.4 in-memory registry serves the duplicate from the record:
        # the sink is never re-opened, the lineage keeps exactly one row —
        # the operator sees one question, not two.
        orchestrator, ctx, correlation_id = await _serving_run(ledger)
        sink = _CountingSink(OrchestratorGateSink(orchestrator, ctx))
        _h, client, _session, _run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        first = await _gate(client, seq=1)
        second = await _gate(client, seq=2)

        assert first["result"] == second["result"]
        assert second["result"]["gate_id"] == _EXPECTED_GATE_ID
        assert sink.opened == 1  # one gate, not two
        rows = _awaiting_rows(await ledger.read_correlation(correlation_id))
        assert len(rows) == 1

    async def test_only_the_operator_path_answers_the_parked_gate(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        # The id traveled through the wire: the package's gate_id is the
        # discriminator the real caller names when it clears. Nothing in
        # the automated path can answer, which is what makes the row (and
        # the parked projection) meaningful.
        orchestrator, ctx, correlation_id = await _serving_run(ledger)
        sink = _CountingSink(OrchestratorGateSink(orchestrator, ctx))
        _h, client, _session, _run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        reply = await _gate(client, seq=1)
        gate_id = reply["result"]["gate_id"]

        cleared = await orchestrator.clear_human_gate(correlation_id, approved=True)
        assert cleared.phase is not TaskPhase.AWAITING_HUMAN
        events = await ledger.read_correlation(correlation_id)
        cleared_rows = [
            event
            for event in events
            if event.event_type is EventType.HUMAN_GATE_CLEARED
        ]
        assert [row.discriminator for row in cleared_rows] == [gate_id]


async def _gate(client: _WireClient, *, seq: int) -> dict:
    return await client.call(
        "ctx.gate",
        {
            "seq": seq,
            "token": _BEARER,
            "question": _QUESTION,
            "evidence": {"paths": ["report.md"]},
        },
    )
