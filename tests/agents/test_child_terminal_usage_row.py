"""The terminal row's typed usage record — per-child accounting (T-307).

INV-06 §(c)'s accounting model names one authoritative owner per scope, and
the per-child owner is the ``SUBAGENT_CHILD_*`` terminal row carrying
*usage + provenance*. Until now the row carried only the legacy
``usage_note`` string — a free-text rendering with no provenance label — so
the roll-up's authoritative per-child record could not say whether a number
was reported, estimated, or an honest "no usage attested". This suite pins
the additive ``usage`` payload key on the real delegation paths: the
verbatim :class:`~paa.agents.invocation.InvocationUsage` rendering (three
attested counts, ``None`` for never-attested, plus the provenance label),
honest-absent when the result attested nothing, present on FINISHED and
FAILED rows alike, and replay-perturbation-free (the rows stay payload-only
— the transcript_digest rule).

The external adapters' own adoption is pinned in the
adapter-usage-attestation suite; the internal child's honesty (the legacy
zero attesting ``unavailable``) is pinned at the settle by the
delegated-budget-settle suite — internal children journal no child-lifecycle
rows (the external invocation adapters' record is external-only, §5.4).

Reversal: with the ``payload["usage"]`` emit reverted, every assertion on
the key below fails (the rows carry no ``usage``); the settle assertions
were already pinned by the delegated-budget-settle suite.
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
    InvocationUsage,
)
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.core.types import AgentRole, EventType, PermissionMode
from paa.ledger.events import LedgerEvent
from paa.ledger.mandate import Mandate, MandateBasis, PolicyVersion, RequesterAsserted, Scope
from paa.ledger.replay import project
from paa.ledger.store import LedgerStore

MANIFEST_ID = "ext-cmd"


class _Caller(Agent):
    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self, target: str) -> None:
        super().__init__(name="caller")
        self._target = target

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return await self.delegate(
            self._target, MessageType.DELEGATION, {"goal": "external work"}, ctx
        )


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


def _result(
    outcome: InvocationOutcome = InvocationOutcome.COMPLETED,
    *,
    usage: InvocationUsage | None = None,
    usage_note: str | None = None,
) -> InvocationResult:
    return InvocationResult(
        outcome=outcome,
        evidence_tier_achieved="T1",
        result_text="bounded output",
        result_digest="a" * 64,
        exit_state="exit_0" if outcome is InvocationOutcome.COMPLETED else None,
        usage_note=usage_note,
        usage=usage,
    )


def _scope() -> Scope:
    return Scope(
        budget=5,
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


async def _delegate_external(
    ledger: LedgerStore,
    *,
    result: InvocationResult,
    tmp_path: Any,
) -> tuple[list[LedgerEvent], uuid.UUID]:
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_ext_manifest()]),
    )
    orchestrator.register_adapter(AdapterKind.COMMAND, _ScriptedAdapter(result))
    caller = _Caller(MANIFEST_ID)
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    request.mandate = _persisted_mandate(_scope())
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
    events = await ledger.read_correlation(correlation_id)
    return events, correlation_id


def _terminal_rows(events: list[LedgerEvent]) -> list[LedgerEvent]:
    return [
        event
        for event in events
        if event.event_type
        in {
            EventType.SUBAGENT_CHILD_FINISHED,
            EventType.SUBAGENT_CHILD_FAILED,
            EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
        }
    ]


# -- the additive key on the external terminal rows -------------------------


async def test_a_reported_attestation_rides_the_terminal_row_verbatim(
    ledger: LedgerStore, tmp_path
) -> None:
    # The roll-up's authoritative per-child record: the three attested
    # counts (None = that side was never attested) plus the provenance
    # label — verbatim, never a derived number, and the legacy note stays
    # the legacy note.
    events, _cid = await _delegate_external(
        ledger,
        result=_result(
            usage=InvocationUsage(prompt_tokens=3, completion_tokens=9),
            usage_note=None,
        ),
        tmp_path=tmp_path,
    )
    rows = _terminal_rows(events)
    assert [row.event_type for row in rows] == [EventType.SUBAGENT_CHILD_FINISHED]
    payload = rows[0].payload
    assert payload["usage"] == {
        "prompt_tokens": 3,
        "completion_tokens": 9,
        "total_tokens": None,
        "provenance": "reported",
    }
    # The settle consumed the same attestation (known usage at the
    # bound) — that half is pinned in the delegated-budget-settle suite.


async def test_an_unavailable_attestation_rides_every_terminal_row(
    ledger: LedgerStore, tmp_path
) -> None:
    # The explicit no-attestation claim journals with its label — the
    # missing-sample honesty rule: a row for a child that reported nothing
    # says "unavailable", never a "0 reported".
    for outcome in (
        InvocationOutcome.COMPLETED,
        InvocationOutcome.FAILED,
        InvocationOutcome.OUTCOME_UNKNOWN,
    ):
        events, _ = await _delegate_external(
            ledger,
            result=_result(outcome, usage=InvocationUsage(provenance="unavailable")),
            tmp_path=tmp_path,
        )
        rows = _terminal_rows(events)
        assert rows, outcome
        for row in rows:
            assert row.payload["usage"] == {
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
                "provenance": "unavailable",
            }


async def test_a_result_without_an_attestation_leaves_the_key_absent(
    ledger: LedgerStore, tmp_path
) -> None:
    # Honest-absent: a result that attested no usage at all (the pre-field
    # adapter shape) journals no usage key — never a fabricated zero.
    events, _ = await _delegate_external(ledger, result=_result(), tmp_path=tmp_path)
    rows = _terminal_rows(events)
    assert rows
    assert "usage" not in rows[0].payload


# -- replay stays unperturbed ----------------------------------------------


async def test_a_usage_carrying_row_leaves_the_projection_unperturbed(
    ledger: LedgerStore, tmp_path
) -> None:
    # The additive key is payload-only (the transcript_digest rule): a
    # lineage that delegated with a usage-carrying result replays exactly
    # like one whose rows carried no usage at all.
    events, cid = await _delegate_external(
        ledger,
        result=_result(usage=InvocationUsage(prompt_tokens=3, completion_tokens=9)),
        tmp_path=tmp_path,
    )
    projection = await project(ledger, cid)
    assert not projection.is_terminal
    assert EventType.SUBAGENT_CHILD_FINISHED.value not in projection.unknown_events
    assert _terminal_rows(events)


