"""Orchestrator-level child lifecycle: the external adapter path end to end.

The dispatcher admits the child, the budget is reserved, the adapter runs —
and the ledger must show the whole story in order: ``ASSIGNED``, then
``SUBAGENT_CHILD_STARTED`` BEFORE the child runs, then exactly one terminal
row (FINISHED / FAILED / OUTCOME_UNKNOWN) whose payload attests what the
host actually knows. The fake adapter here is a real
:class:`~paa.agents.invocation.SubagentAdapter` implementation registered
through the host's injection seam (:meth:`ChiefOrchestrator.register_adapter`),
so the lazy production registry never builds (no sandbox probe) and every
test is deterministic.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import replace
from typing import Any

import pytest

from paa.agents import orchestrator as orchestrator_module
from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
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

    async def handle(
        self, message: AgentMessage, ctx: AgentContext
    ) -> AgentResult[Any]:
        return await self.delegate(
            self._target, MessageType.DELEGATION, {"goal": "external work"}, ctx
        )


class _ScriptedAdapter:
    """A real SubagentAdapter implementation, scripted per test.

    Records every invocation context it receives and runs an optional
    ``on_invoke`` hook (used to observe the ledger from inside the child —
    the point where "started before the child runs" becomes checkable), then
    returns the scripted result, raises the scripted error, or blocks on the
    scripted gate (the parent-cancellation case).
    """

    def __init__(
        self,
        *,
        result: InvocationResult | None = None,
        error: Exception | None = None,
        gate: asyncio.Event | None = None,
        on_invoke: Any = None,
        entered: asyncio.Event | None = None,
    ) -> None:
        self.contexts: list[InvocationContext] = []
        self.invoke_count = 0
        self._result = result
        self._error = error
        self._gate = gate
        self._on_invoke = on_invoke
        self._entered = entered

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        self.invoke_count += 1
        self.contexts.append(ctx)
        if self._entered is not None:
            self._entered.set()
        if self._on_invoke is not None:
            await self._on_invoke(ctx)
        if self._gate is not None:
            await self._gate.wait()
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _manifest() -> SubagentManifest:
    return SubagentManifest(
        id=MANIFEST_ID,
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command",
        mediation_mode="unmediated",
        evidence_tier="T1",
        resume="vendor-session",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset({"PAA_TEST_VAR", "PAA_TEST_ABSENT"}),
        known_bypass_paths=frozenset({"declared bypass"}),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=600,
    )


def _result(outcome: InvocationOutcome) -> InvocationResult:
    return InvocationResult(
        outcome=outcome,
        evidence_tier_achieved="T1",
        result_text="bounded output",
        result_digest="a" * 64,
        bypass_paths=frozenset({"declared bypass"}),
        exit_state="exit_0" if outcome is InvocationOutcome.COMPLETED else None,
        detail="",
    )


def _persisted_mandate(scope: Scope) -> Mandate:
    return Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="test"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
        scope=scope,
    )


def _scope(resume_policy: str = "park") -> Scope:
    """A bounded grant whose delegated authority covers the test manifest.

    The delegated domains and capabilities are expressed because the
    dispatcher's ``empty-required-unprivileged-v1`` rule reads an empty
    required-capability set (the delegated target names none) as "unprivileged
    only" unless the grant itself expresses what the child may hold.
    """
    return Scope(
        budget=5,
        delegated_write_domains=["workspace"],
        allowed_capabilities=["refactor"],
        resume_policy=resume_policy,
    )


async def _delegate(
    ledger: LedgerStore,
    adapter: _ScriptedAdapter,
    tmp_path: Any,
    *,
    scope: Scope | None = None,
    register: bool = True,
) -> tuple[AgentResult[Any], list[LedgerEvent], ChiefOrchestrator, uuid.UUID]:
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_manifest()]),
    )
    if register:
        orchestrator.register_adapter(AdapterKind.COMMAND, adapter)
    caller = _Caller(MANIFEST_ID)
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    if scope is not None:
        request.mandate = _persisted_mandate(scope)
    correlation_id = await orchestrator.submit(request)
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
        metadata={"workspace_path": str(tmp_path)},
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
    events = await ledger.read_correlation(correlation_id)
    return result, events, orchestrator, correlation_id


def _child_rows(events: list[LedgerEvent]) -> list[LedgerEvent]:
    return [
        event
        for event in events
        if event.event_type
        in {
            EventType.SUBAGENT_CHILD_STARTED,
            EventType.SUBAGENT_CHILD_FINISHED,
            EventType.SUBAGENT_CHILD_FAILED,
            EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
        }
    ]


async def test_started_is_journalled_before_the_child_runs(
    ledger: LedgerStore, tmp_path
) -> None:
    started_before_invoke: list[bool] = []

    async def on_invoke(ctx: InvocationContext) -> None:
        events = await ledger.read_correlation(ctx.correlation_id)
        started_before_invoke.append(
            any(e.event_type is EventType.SUBAGENT_CHILD_STARTED for e in events)
        )

    adapter = _ScriptedAdapter(
        result=_result(InvocationOutcome.COMPLETED), on_invoke=on_invoke
    )
    result, events, orchestrator, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())

    assert result.ok is True
    assert started_before_invoke == [True]

    rows = _child_rows(events)
    types = [row.event_type for row in rows]
    assert types == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_FINISHED,
    ]
    started = rows[0].payload
    assert started["v"] == 1
    assert started["manifest_id"] == MANIFEST_ID
    assert started["manifest_version"] == "2"
    assert started["binding_id"] == "fake-alpha"
    assert started["adapter_kind"] == "command"
    assert started["evidence_tier_cap"] == "T1"
    assert started["bypass_paths"] == ["declared bypass"]
    assert started["budget_reservation_key"] == started["child_task_id"]
    assert started["timeout_s"] == 600
    uuid.UUID(started["invocation_id"])
    assert started["invocation_id"] != ""
    finished = rows[1].payload
    assert finished["child_task_id"] == started["child_task_id"]
    assert finished["evidence_tier_achieved"] == "T1"
    assert finished["result_digest"] == "a" * 64
    assert finished["timed_out"] is False
    assert finished["cancelled"] is False
    assert finished["exit_state"] == "exit_0"
    # The manifest's concurrency slot is released and the reservation is
    # reconciled (unknown usage charges the reservation) after the child.
    assert orchestrator._subagent_registry.live_count(MANIFEST_ID) == 0
    ledger_rows = orchestrator._budget_ledgers[
        uuid.UUID(str(events[0].correlation_id))
    ].invocations
    assert [row.status for row in ledger_rows] == ["reconciled"]


async def test_env_release_is_exactly_the_declared_allowlist(
    ledger: LedgerStore, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAA_TEST_VAR", "released-value")
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    await _delegate(ledger, adapter, tmp_path, scope=_scope())

    ctx = adapter.contexts[0]
    assert dict(ctx.env_release) == {"PAA_TEST_VAR": "released-value"}


async def test_a_timeout_journals_a_failed_row_and_releases_everything(
    ledger: LedgerStore, tmp_path
) -> None:
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.TIMEOUT))
    result, events, orchestrator, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )

    assert result.ok is False
    rows = _child_rows(events)
    assert [row.event_type for row in rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_FAILED,
    ]
    failed = rows[1].payload
    assert failed["timed_out"] is True
    assert failed["cancelled"] is False
    assert failed["exit_state"] == "timeout"
    assert orchestrator._subagent_registry.live_count(MANIFEST_ID) == 0
    ledger_rows = orchestrator._budget_ledgers[
        uuid.UUID(str(events[0].correlation_id))
    ].invocations
    assert [row.status for row in ledger_rows] == ["reconciled"]


async def test_a_cancelled_child_journals_a_failed_row_with_the_flag(
    ledger: LedgerStore, tmp_path
) -> None:
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.CANCELLED))
    result, events, _, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )

    assert result.ok is False
    failed = _child_rows(events)[1]
    assert failed.event_type is EventType.SUBAGENT_CHILD_FAILED
    assert failed.payload["cancelled"] is True
    assert failed.payload["exit_state"] == "cancelled"


async def test_parent_cancellation_kills_the_child_and_releases_the_slot(
    ledger: LedgerStore, tmp_path
) -> None:
    gate = asyncio.Event()
    entered = asyncio.Event()
    adapter = _ScriptedAdapter(
        result=_result(InvocationOutcome.COMPLETED), gate=gate, entered=entered
    )
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_manifest()]),
    )
    orchestrator.register_adapter(AdapterKind.COMMAND, adapter)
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
    task = asyncio.create_task(
        caller.run(
            AgentMessage(
                task_id=uuid.uuid4(),
                correlation_id=correlation_id,
                sender="test",
                recipient="caller",
                intent=MessageType.DELEGATION,
            ),
            ctx,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=10)
    assert adapter.invoke_count == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    events = await ledger.read_correlation(correlation_id)
    rows = _child_rows(events)
    assert [row.event_type for row in rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_FAILED,
    ]
    failed = rows[1].payload
    assert failed["cancelled"] is True
    assert failed["timed_out"] is False
    # The kill/reap is the adapter's own contract; the host's releases ran.
    assert orchestrator._subagent_registry.live_count(MANIFEST_ID) == 0
    ledger_rows = orchestrator._budget_ledgers[correlation_id].invocations
    assert [row.status for row in ledger_rows] == ["reconciled"]


async def test_an_unknown_outcome_is_parked_and_never_reexecuted(
    ledger: LedgerStore, tmp_path
) -> None:
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.OUTCOME_UNKNOWN))
    result, events, _, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope("park")
    )

    assert result.ok is False
    rows = _child_rows(events)
    assert [row.event_type for row in rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
    ]
    unknown = rows[1].payload
    assert unknown["parked"] is True
    assert unknown["resume_policy"] == "park"
    assert adapter.invoke_count == 1


async def test_an_expressed_none_policy_records_the_park_fact_as_none(
    ledger: LedgerStore, tmp_path
) -> None:
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.OUTCOME_UNKNOWN))
    result, events, _, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope("none")
    )

    assert result.ok is False
    unknown = _child_rows(events)[1]
    assert unknown.payload["parked"] is False
    assert unknown.payload["resume_policy"] == "none"
    assert adapter.invoke_count == 1


async def test_an_adapter_crash_is_recorded_unknown_and_parked(
    ledger: LedgerStore, tmp_path
) -> None:
    adapter = _ScriptedAdapter(error=RuntimeError("adapter bug"))
    result, events, _, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )

    assert result.ok is False
    rows = _child_rows(events)
    assert [row.event_type for row in rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
    ]
    assert rows[1].payload["parked"] is True
    assert adapter.invoke_count == 1


async def test_an_unregistered_adapter_kind_refuses_the_child(
    ledger: LedgerStore, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No containment backend -> the lazy registry holds refusing placeholders
    # for the external slots; the admitted dispatch refuses with the typed
    # reason, the slot and the reservation are released, and the FAILED row
    # names the refusal as the exit state.
    async def no_sandbox() -> None:
        return None

    monkeypatch.setattr(orchestrator_module, "_external_child_sandbox", no_sandbox)
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    result, events, orchestrator, _ = await _delegate(
        ledger, adapter, tmp_path, scope=_scope(), register=False
    )

    assert result.ok is False
    assert result.error["reason"] == "ADAPTER_NOT_REGISTERED"
    assert adapter.invoke_count == 0
    rows = _child_rows(events)
    assert [row.event_type for row in rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_FAILED,
    ]
    assert rows[1].payload["exit_state"] == "refused:ADAPTER_NOT_REGISTERED"
    assert orchestrator._subagent_registry.live_count(MANIFEST_ID) == 0


async def test_the_projection_stays_unperturbed_by_child_rows(
    ledger: LedgerStore, tmp_path
) -> None:
    # The child lifecycle rows are informational: a lineage that delegated
    # externally still replays exactly like one that did not (the rows live
    # in _NO_PHASE_CHANGE and never enter TERMINAL_EVENTS).
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.OUTCOME_UNKNOWN))
    _, events, _, correlation_id = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )
    projection = await project(ledger, correlation_id)

    assert EventType.SUBAGENT_CHILD_STARTED.value not in projection.unknown_events
    assert EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN.value not in projection.unknown_events
    assert not projection.is_terminal
    assert _child_rows(events)


def _expected_manifest_digest(manifest: SubagentManifest) -> str:
    """The canonical-form digest, recomputed here independently of the
    orchestrator's helper — the test derives its own expectation."""
    import json

    declared = {
        "id": manifest.id,
        "version": manifest.version,
        "capabilities": sorted(manifest.capabilities),
        "harness_kind": manifest.harness_kind,
        "mediation_mode": manifest.mediation_mode,
        "evidence_tier": manifest.evidence_tier,
        "resume": manifest.resume,
        "write_scope": sorted(manifest.write_scope),
        "env_allowlist": sorted(manifest.env_allowlist),
        "known_bypass_paths": sorted(manifest.known_bypass_paths),
        "expertise": manifest.expertise,
        "binding_id": manifest.binding_id,
        "concurrency_cap": manifest.concurrency_cap,
        "wall_clock_limit_s": manifest.wall_clock_limit_s,
        "spend_cap": manifest.spend_cap,
    }
    return hashlib.sha256(
        json.dumps(declared, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


async def test_the_started_row_binds_the_invocation_record_facts(
    ledger: LedgerStore, tmp_path
) -> None:
    # Spec §5.4, additive keys: the STARTED row carries the grant (the
    # exercised authority the ASSIGNED row journals — one derivation, not a
    # second set-difference), the grant's domain digest, and the manifest's
    # canonical-form digest.
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    result, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())

    assert result.ok is True
    started = _child_rows(events)[0].payload
    assert started["granted_capabilities"] == ["refactor"]
    assert started["delegated_write_domain_digest"] == hashlib.sha256(
        b"workspace"
    ).hexdigest()
    assert started["manifest_digest"] == _expected_manifest_digest(_manifest())
    uuid.UUID(started["invocation_id"])  # the unchanged identity keys ride along


async def test_the_terminal_row_carries_budget_authority_and_usage(
    ledger: LedgerStore, tmp_path
) -> None:
    # budget_authority is the obligations' spend-enforcement place (the
    # command row is provider-enforced, ADR-0060 §4); usage_note rides when
    # the adapter reported it and is honest-absent when it did not.
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.COMPLETED),
            usage_note="tokens_consumed=12 latency_ms=1.0 model_used=fake",
        )
    )
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert finished["budget_authority"] == "provider"
    assert finished["usage_note"] == "tokens_consumed=12 latency_ms=1.0 model_used=fake"

    unreported = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    _, events, _, _ = await _delegate(ledger, unreported, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert finished["budget_authority"] == "provider"
    assert "usage_note" not in finished  # honest-absent, never a placeholder


async def test_a_filled_transcript_digest_reaches_the_finished_row(
    ledger: LedgerStore, tmp_path
) -> None:
    # C5 (INV-07 Option A): the adapter's streaming digest over the whole
    # observed session/update stream rides the FINISHED row's payload when
    # the adapter attests it — the row is the surface the digest was born
    # for (the journal keeps the question readable, not the stream).
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.COMPLETED), transcript_digest="b" * 64
        )
    )
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert finished["transcript_digest"] == "b" * 64


async def test_an_absent_transcript_digest_is_honest_absent(
    ledger: LedgerStore, tmp_path
) -> None:
    # The key is optional-additive: an adapter that observed nothing writes
    # no placeholder — the row replays exactly like one written before the
    # key existed (additive tolerance for old ledgers).
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert "transcript_digest" not in finished


async def test_a_timeout_row_carries_the_digest_when_frames_were_observed(
    ledger: LedgerStore, tmp_path
) -> None:
    # INV-07's recommendation, pinned: a timed-out child that streamed frames
    # before the wall clock expired still attests what the host observed —
    # the digest rides the FAILED (timed_out) row exactly as it would a
    # FINISHED one.
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.TIMEOUT), transcript_digest="c" * 64
        )
    )
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    failed = _child_rows(events)[1]
    assert failed.event_type is EventType.SUBAGENT_CHILD_FAILED
    assert failed.payload["timed_out"] is True
    assert failed.payload["transcript_digest"] == "c" * 64


async def test_a_digest_carrying_row_leaves_the_projection_unperturbed(
    ledger: LedgerStore, tmp_path
) -> None:
    # Additive-key tolerance: a FINISHED row carrying the digest is still a
    # payload-only, no-phase-change row — the fold neither moves the task nor
    # records an unknown event, so old and new rows replay identically.
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.COMPLETED), transcript_digest="b" * 64
        )
    )
    _, events, _, correlation_id = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )
    projection = await project(ledger, correlation_id)
    assert EventType.SUBAGENT_CHILD_FINISHED.value not in projection.unknown_events
    assert not projection.is_terminal
    assert _child_rows(events)[1].payload["transcript_digest"] == "b" * 64


async def test_a_recorder_run_dir_and_bundle_digest_reach_the_terminal_rows(
    ledger: LedgerStore, tmp_path
) -> None:
    # T3 (ADR-0060): the recorder-mediated run's evidence — the run
    # directory the flight record and observe bundle live in, plus the
    # sha256 over the bundle's bytes — rides any result-bearing terminal
    # row, FINISHED and FAILED alike (the emit is result-shaped, the same
    # rule transcript_digest follows). Fail-first: the keys never landed
    # on any row before this emit arm existed.
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.COMPLETED),
            record_run_dir="/x/run",
            record_bundle_digest="a" * 64,
        )
    )
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert finished["record_run_dir"] == "/x/run"
    assert finished["record_bundle_digest"] == "a" * 64

    failed = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.FAILED),
            record_run_dir="/x/run",
            record_bundle_digest="a" * 64,
        )
    )
    _, events, _, _ = await _delegate(ledger, failed, tmp_path, scope=_scope())
    row = _child_rows(events)[1]
    assert row.event_type is EventType.SUBAGENT_CHILD_FAILED
    assert row.payload["record_run_dir"] == "/x/run"
    assert row.payload["record_bundle_digest"] == "a" * 64


async def test_absent_recorder_keys_are_honest_absent(
    ledger: LedgerStore, tmp_path
) -> None:
    # Additive tolerance: an adapter that did not run through the recorder
    # writes no placeholder — the row replays exactly like one written
    # before the keys existed (old ledgers stay forward-compatible).
    adapter = _ScriptedAdapter(result=_result(InvocationOutcome.COMPLETED))
    _, events, _, _ = await _delegate(ledger, adapter, tmp_path, scope=_scope())
    finished = _child_rows(events)[1].payload
    assert "record_run_dir" not in finished
    assert "record_bundle_digest" not in finished


async def test_a_record_carrying_row_leaves_the_projection_unperturbed(
    ledger: LedgerStore, tmp_path
) -> None:
    # Payload-only, no phase change: the fold treats the new keys exactly
    # as it does transcript_digest — a carrying row neither moves the
    # task nor records an unknown event, so old and new rows replay
    # identically.
    adapter = _ScriptedAdapter(
        result=replace(
            _result(InvocationOutcome.COMPLETED),
            record_run_dir="/x/run",
            record_bundle_digest="a" * 64,
        )
    )
    _, events, _, correlation_id = await _delegate(
        ledger, adapter, tmp_path, scope=_scope()
    )
    projection = await project(ledger, correlation_id)
    assert EventType.SUBAGENT_CHILD_FINISHED.value not in projection.unknown_events
    assert not projection.is_terminal
    assert _child_rows(events)[1].payload["record_run_dir"] == "/x/run"
