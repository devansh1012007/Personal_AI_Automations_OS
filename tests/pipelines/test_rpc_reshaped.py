"""The reshaped RPC methods on the real host wire (spec §6.1-§6.5).

The three formerly refused operations — ``ctx.call_agent``, ``ctx.gate``,
``ctx.policy.check`` — served as closed typed requests over the actual
``paa-pipeline/1`` JSON-RPC path: a client-style request loop writes real
frames, the host's real serving stack (dispatch table, seq burn, replay
decision, journal rows, error folding, ``encode_frame`` replies) answers
them, and every assertion reads either the wire replies or the ledger
rows. The only doubles are the host's own declared seams — the §6.3
token verifier, the Workstream 1 dispatcher, the gate sink, the policy
engine — because the property under test is the host's authority
plumbing, not an orchestrator's: no LLMs, no real child processes.

What is pinned, per the spec's own anchors:

* §6.2 authority is host-derived — spoofed authority fields (sender,
  parent correlation, mandate, permission mode, write scope, policy
  profile) are refused by the closed contracts; the call_agent target
  must be in the verified token's approved manifests; the dispatch
  reaches the host-owned ``CallAgentDispatcher`` seam and nothing
  bypasses it; the gate is created parked and no wire path approves,
  rejects or clears it; ``policy.check`` answers exactly what the host's
  native grant path (``compute_grants``) would answer on identical
  input;
* §6.3 every reshaped call presents a run-scoped bearer; no verifier is
  a fail-closed refusal; each verification reason maps to the one token
  refusal code with the reason named; the bearer never reaches a
  journal row;
* §6.4 the journal machinery — PROPOSED before execution, outcome
  after, bodies redacted to digests, credential-ish keys to digests
  only; idempotent duplicates served from the record without
  re-execution; divergent duplicates halt the run (the audit row lands,
  the wire refuses, the session closes); the D-6 rule mirrored on
  resume; request size (the contracts), output size, per-call deadline
  (injectable clock), call-count budget and the same-host recursion
  guard all refuse by name;
* §6.5 all of it over the real framing, not direct Python calls.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest

from paa.core.types import EventType
from paa.ledger.events import canonical_json
from paa.ledger.store import LedgerStore
from paa.pipelines.base import Capability, CapabilitySet, RunLimits
from paa.pipelines.journal import CallJournal, CallOutcome, read_call_journal
from paa.pipelines.replay import IdempotencyView, ReplayView
from paa.pipelines.rpc_contracts import (
    CallAgentRequest,
    CallAgentResult,
    GateRequest,
    GateRequestResult,
    PolicyCheckRequest,
    PolicyCheckResult,
    RunScopedTokenClaims,
    TokenVerificationError,
)
from paa.pipelines.rpc_host import (
    _RESHAPED_WIRE_METHODS,
    _WIRE_METHODS,
    DivergentRepeatError,
    OutputTooLargeError,
    RpcPipelineHost,
    TokenAuthUnavailableError,
    TokenRefusedError,
    _redacted_reshaped_params,
    _reshaped_call_id_from_params,
)
from paa.pipelines.slots import PipelineDeclaration
from paa.sandbox.subprocess_backend import SubprocessSandbox

_CHILD_NAME = "fixture.rpc"
_CHILD_VERSION = "1.0.0"

#: The §6.3 bearer the fake verifier accepts; the string is deliberately
#: distinctive so the never-in-the-journal assertions can grep for it.
_BEARER = "bearer-super-secret-xyz"

_ALLOWED_MANIFESTS = frozenset({"specialist.research", "specialist.review"})


def _declaration() -> PipelineDeclaration:
    return PipelineDeclaration(
        name=_CHILD_NAME,
        version=_CHILD_VERSION,
        requires_runtime=">=4.1,<5",
        description="the reshaped-wire fixture host",
        trust="installed",
        resume="journal",
        evidence_tier="unrated",
    )


def _claims(run_id: uuid.UUID) -> RunScopedTokenClaims:
    """One valid §6.3 claim set for the fixture package and run."""
    return RunScopedTokenClaims(
        package_id=_CHILD_NAME,
        package_version=_CHILD_VERSION,
        package_digest="0" * 16,
        declaration_digest="1" * 16,
        run_id=run_id,
        correlation_id="corr-1",
        capabilities=frozenset({"think"}),
        allowed_effects=frozenset(),
        allowed_subagent_manifests=_ALLOWED_MANIFESTS,
        expires_at=4_102_444_800.0,
    )


class _RecordingSession:
    """The session stand-in: ``_send``'s real ``encode_frame`` lands here."""

    def __init__(self) -> None:
        self.frames: list[bytes] = []

    async def write(self, data: bytes) -> None:
        self.frames.append(bytes(data))

    async def close(self) -> None:
        return None


class _FakeVerifier:
    """The TokenVerifier double: one bearer, optionally one run or a forced reason.

    ``run_id=None`` accepts whatever serving run the host checks against
    (the claims bind to it); a bound run refuses every other run with the
    ``cross_run`` reason.
    """

    def __init__(
        self,
        run_id: uuid.UUID | None = None,
        *,
        accepted: str = _BEARER,
        fail_with: str | None = None,
    ) -> None:
        self.calls: list[tuple[str, uuid.UUID]] = []
        self._run_id = run_id
        self._accepted = accepted
        self._fail_with = fail_with

    def verify(self, bearer: str, serving_run_id: uuid.UUID) -> RunScopedTokenClaims:
        self.calls.append((bearer, serving_run_id))
        if self._fail_with is not None:
            raise TokenVerificationError(self._fail_with)
        if bearer != self._accepted:
            raise TokenVerificationError("unknown", "no such bearer")
        if self._run_id is not None and serving_run_id != self._run_id:
            raise TokenVerificationError("cross_run", "token scoped to another run")
        return _claims(serving_run_id)


class _FakeDispatcher:
    """The CallAgentDispatcher double: records the call, answers a fixed result."""

    def __init__(self, result: CallAgentResult | None = None) -> None:
        self.calls: list[tuple[CallAgentRequest, Any]] = []
        self._result = result if result is not None else CallAgentResult(
            state="dispatched", child_task_id="child-1"
        )

    async def dispatch_call_agent(
        self, request: CallAgentRequest, authority: Any
    ) -> CallAgentResult:
        self.calls.append((request, authority))
        return self._result


class _FakeGateSink:
    """The GateSink double, standing in for the orchestrator's open_gate."""

    def __init__(self) -> None:
        self.calls: list[tuple[GateRequest, dict[str, Any]]] = []

    async def open_gate(
        self, request: GateRequest, *, origin: dict[str, Any]
    ) -> str:
        self.calls.append((request, dict(origin)))
        return "gate:operator-1"


class _FakePolicyEngine:
    """The PolicyCheckEngine double: records, answers a fixed verdict."""

    def __init__(self, verdict: PolicyCheckResult | None = None) -> None:
        self.calls: list[tuple[PolicyCheckRequest, Any]] = []
        self._verdict = verdict if verdict is not None else PolicyCheckResult(
            allowed=True, matched_policy="fake", reason="because"
        )

    async def check_policy(
        self, request: PolicyCheckRequest, context: Any
    ) -> PolicyCheckResult:
        self.calls.append((request, context))
        return self._verdict


class _WireClient:
    """A client-style request loop over the real host serving stack.

    Requests are real NDJSON frames (built, then decoded exactly as they
    travel); the host's ``_serve`` — the entry the read loop feeds —
    handles them, and the replies are the host's own ``encode_frame``
    bytes captured through the recording session. One instance, one run.
    """

    def __init__(self, host: RpcPipelineHost, session: _RecordingSession) -> None:
        self._host = host
        self._session = session
        self._next_id = 0

    async def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        my_id = self._next_id + 1
        self._next_id = my_id
        frame = {"jsonrpc": "2.0", "id": my_id, "method": method, "params": params}
        before = len(self._session.frames)
        await self._host._serve(json.loads(json.dumps(frame)))
        chunk = b"".join(self._session.frames[before:]).decode("utf-8")
        replies = [json.loads(line) for line in chunk.splitlines() if line.strip()]
        # A nested call served during this one writes its own reply frame
        # into the same window; the id is the only correlation that counts.
        mine = [reply for reply in replies if reply.get("id") == my_id]
        assert mine, f"no reply for id {my_id}: {replies}"
        return mine[0]


class _UnusedFacade:
    """The reshaped surface never touches the facade; the slot must exist."""


class _SlowPolicyEngine:
    """A policy engine that answers slower than the per-call deadline."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds
        self.calls: list[tuple[PolicyCheckRequest, Any]] = []

    async def check_policy(
        self, request: PolicyCheckRequest, context: Any
    ) -> PolicyCheckResult:
        await asyncio.sleep(self._seconds)
        self.calls.append((request, context))
        return PolicyCheckResult(allowed=True, matched_policy="slow", reason="slow")


def _host(
    ledger: LedgerStore,
    tmp_path: Path,
    *,
    run_id: uuid.UUID | None = None,
    verifier: Any = None,
    dispatcher: Any = None,
    gate_sink: Any = None,
    policy_engine: Any = None,
    grants: tuple[Capability, ...] = (Capability.THINK,),
    limits: RunLimits | None = None,
    clock: Any = None,
    call_deadline_s: float | None = None,
    max_result_bytes: int | None = None,
) -> tuple[RpcPipelineHost, _WireClient, _RecordingSession, uuid.UUID]:
    """One wired host over a real journal and ledger; no child is launched."""
    if run_id is None:
        run_id = uuid.uuid4()
    kwargs: dict[str, Any] = {}
    if verifier is not None:
        kwargs["token_verifier"] = verifier
    if dispatcher is not None:
        kwargs["dispatcher"] = dispatcher
    if gate_sink is not None:
        kwargs["gate_sink"] = gate_sink
    if policy_engine is not None:
        kwargs["policy_engine"] = policy_engine
    if clock is not None:
        kwargs["clock"] = clock
    if call_deadline_s is not None:
        kwargs["call_deadline_s"] = call_deadline_s
    if max_result_bytes is not None:
        kwargs["max_result_bytes"] = max_result_bytes
    host = RpcPipelineHost(
        sandbox=SubprocessSandbox(),
        journal=CallJournal(ledger, run_id),
        facade=_UnusedFacade(),
        grants=CapabilitySet(run_id, grants),
        declaration=_declaration(),
        command=(sys.executable, "unused-no-child-is-launched"),
        workspace=tmp_path,
        limits=limits,
        **kwargs,
    )
    session = _RecordingSession()
    host._session = session
    return host, _WireClient(host, session), session, run_id


async def _records(ledger: LedgerStore, run_id: uuid.UUID) -> list[Any]:
    return await read_call_journal(ledger, run_id)


async def _events(ledger: LedgerStore, run_id: uuid.UUID) -> list[Any]:
    return await ledger.read_correlation(run_id)


# ---------------------------------------------------------------------------
# ctx.call_agent (§6.2 + §6.4)
# ---------------------------------------------------------------------------


class TestCallAgentWire:
    """call_agent: closed request, host-derived authority, seam dispatch."""

    async def test_call_agent_dispatches_over_the_real_framing(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        dispatcher = _FakeDispatcher()
        verifier = _FakeVerifier(run_id)
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=verifier, dispatcher=dispatcher
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {"brief": "study the wire"},
                "idempotency_key": "idem-1",
            },
        )
        assert reply["result"] == {
            "state": "dispatched",
            "child_task_id": "child-1",
            "refusal_code": None,
            "detail": "",
        }
        # The seam got the parsed request and the host-derived authority —
        # and nothing caller-supplied beyond the closed request fields.
        (request, authority), = dispatcher.calls
        assert (request.target, request.intent, request.idempotency_key) == (
            "specialist.research",
            "research",
            "idem-1",
        )
        assert dict(request.payload) == {"brief": "study the wire"}
        assert authority.serving_run_id == run_id
        assert authority.package_name == _CHILD_NAME
        assert authority.package_version == _CHILD_VERSION
        assert authority.allowed_subagent_manifests == _ALLOWED_MANIFESTS
        assert authority.granted_capabilities == {"think"}
        assert authority.delegation_depth == 1
        # The verifier saw the bearer and the serving run it was checked against.
        verifier_call = verifier.calls[0]
        assert verifier_call[0] == _BEARER
        assert verifier_call[1] == run_id

    async def test_the_wire_refuses_spoofed_authority_fields(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher()
        _h, client, _session, run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            dispatcher=dispatcher,
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "k",
                # Every authority-bearing field the host must derive — none
                # of them is in the closed request shape.
                "sender": "orchestrator",
                "parent_correlation_id": "parent-1",
                "mandate": {"max_delegation_depth": 9},
                "permission_mode": "autonomous",
                "write_scope": ["everything"],
            },
        )
        assert reply["error"]["code"] == -32007
        assert "unknown field(s)" in reply["error"]["message"]
        assert dispatcher.calls == []
        records = await _records(ledger, run_id)
        assert [r.outcome for r in records] == [CallOutcome.FAILED]
        # The spoofed field names are recorded (the shape of the refusal is
        # evidence, inside the redacted projection's digest preimage); their
        # content is not. The row's params digest is the digest of exactly
        # the host's redacted projection.
        wire_params = {
            "seq": 1,
            "token": _BEARER,
            "target": "specialist.research",
            "intent": "research",
            "payload": {},
            "idempotency_key": "k",
            "sender": "orchestrator",
            "parent_correlation_id": "parent-1",
            "mandate": {"max_delegation_depth": 9},
            "permission_mode": "autonomous",
            "write_scope": ["everything"],
        }
        projection = _redacted_reshaped_params("ctx.call_agent", wire_params)
        assert set(projection["unknown_keys"]) == {
            "sender",
            "parent_correlation_id",
            "mandate",
            "permission_mode",
            "write_scope",
        }
        proposed = [
            event
            for event in await _events(ledger, run_id)
            if event.event_type is EventType.PIPELINE_CALL_PROPOSED
        ]
        assert proposed[-1].payload["params_sha256"] == hashlib.sha256(
            canonical_json(projection).encode("utf-8")
        ).hexdigest()
        dump = json.dumps([dict(event.payload) for event in await _events(ledger, run_id)])
        assert "autonomous" not in dump
        assert "everything" not in dump
        assert "orchestrator" not in dump

    async def test_a_target_outside_the_token_allowlist_refuses_before_the_dispatcher(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher()
        _h, client, _session, run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            dispatcher=dispatcher,
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "unapproved.agent",
                "intent": "coding",
                "payload": {},
                "idempotency_key": "k",
            },
        )
        assert reply["result"]["state"] == "refused"
        assert reply["result"]["refusal_code"] == "CALL_AGENT_TARGET_NOT_APPROVED"
        assert dispatcher.calls == []  # never reached the dispatch seam
        records = await _records(ledger, run_id)
        assert records[0].outcome is CallOutcome.COMPLETED
        assert records[0].result["refusal_code"] == "CALL_AGENT_TARGET_NOT_APPROVED"

    async def test_the_unwired_default_dispatcher_refuses_by_name(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        _h, client, _session, _run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier()
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "review",
                "payload": {},
                "idempotency_key": "k",
            },
        )
        assert reply["result"]["state"] == "refused"
        assert reply["result"]["refusal_code"] == "CALL_AGENT_UNAVAILABLE"
        assert "no dispatcher is wired" in reply["result"]["detail"]

    async def test_an_idempotent_duplicate_returns_the_recorded_outcome_without_reexecuting(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher()
        _h, client, _session, run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            dispatcher=dispatcher,
        )
        request = {
            "target": "specialist.research",
            "intent": "planning",
            "payload": {"brief": "same"},
            "idempotency_key": "same-key",
        }
        first = await client.call(
            "ctx.call_agent", {"seq": 1, "token": _BEARER, **request}
        )
        second = await client.call(
            "ctx.call_agent", {"seq": 2, "token": _BEARER, **request}
        )
        assert first["result"] == second["result"]
        assert len(dispatcher.calls) == 1  # executed exactly once
        records = await _records(ledger, run_id)
        assert [(r.seq, r.outcome) for r in records] == [
            (1, CallOutcome.COMPLETED),
            (2, CallOutcome.COMPLETED),
        ]
        assert records[1].result == records[0].result  # the recorded outcome

    async def test_a_divergent_duplicate_halts_the_run(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher()
        host, client, _session, run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            dispatcher=dispatcher,
        )
        first = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "coding",
                "payload": {"brief": "v1"},
                "idempotency_key": "same-key",
            },
        )
        assert first["result"]["state"] == "dispatched"
        second = await client.call(
            "ctx.call_agent",
            {
                "seq": 2,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "coding",
                "payload": {"brief": "v2"},  # same id, different request
                "idempotency_key": "same-key",
            },
        )
        assert second["error"]["code"] == DivergentRepeatError.wire_code
        assert "different request digest" in second["error"]["message"]
        assert len(dispatcher.calls) == 1  # the divergent repeat never executed
        records = await _records(ledger, run_id)
        assert [(r.seq, r.outcome) for r in records] == [
            (1, CallOutcome.COMPLETED),
            (2, CallOutcome.FAILED),
        ]
        events = await _events(ledger, run_id)
        assert any(e.event_type is EventType.PIPELINE_RUN_DIVERGED for e in events)
        # The halt stopped the run: the session is closed, the tree reaped.
        assert host._closed is True


# ---------------------------------------------------------------------------
# ctx.gate (§6.2 + §6.4)
# ---------------------------------------------------------------------------


class TestGateWire:
    """gate: created parked, operator-answered only, question-digest identity."""

    async def test_a_package_gate_is_created_parked(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        sink = _FakeGateSink()
        _h, client, _session, run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        reply = await client.call(
            "ctx.gate",
            {
                "seq": 1,
                "token": _BEARER,
                "question": "may I write outside the jail?",
                "evidence": {"paths": ["../outside"]},
            },
        )
        assert reply["result"] == {"gate_id": "gate:operator-1", "state": "parked"}
        (request, origin), = sink.calls
        assert request.question == "may I write outside the jail?"
        assert dict(request.evidence) == {"paths": ["../outside"]}
        # The origin is host-derived fact, not caller-supplied: kind, package
        # identity, run and seq — the recorded origin the operator path sees.
        assert origin["kind"] == "package"
        assert origin["package"] == _CHILD_NAME
        assert origin["package_version"] == _CHILD_VERSION
        assert origin["run_id"] == str(run_id)
        assert origin["seq"] == 1

    async def test_no_wire_path_can_approve_reject_or_clear_a_gate(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        sink = _FakeGateSink()
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), gate_sink=sink
        )
        # Structural: the servable vocabulary has no approval surface, and
        # the gate result the contract can express has no approved shape.
        servable = set(_WIRE_METHODS) | set(_RESHAPED_WIRE_METHODS)
        assert not {
            name
            for name in servable
            for word in ("approve", "reject", "clear", "answer", "decide")
            if word in name
        }
        assert GateRequestResult(gate_id="g").state == "parked"
        # Wire-level: a gate answer smuggled into params is an unknown field.
        reply = await client.call(
            "ctx.gate",
            {
                "seq": 1,
                "token": _BEARER,
                "question": "?",
                "evidence": {},
                "approved": True,
                "approver": "the package itself",
            },
        )
        assert reply["error"]["code"] == -32007
        assert sink.calls == []
        # Ledger-level: opening a gate emits no human-decision event — the
        # only writer of those is the operator path, off this transport.
        kinds = [e.event_type for e in await _events(ledger, rid)]
        assert EventType.HUMAN_GATE_CLEARED not in kinds
        assert EventType.HUMAN_GATE_REJECTED not in kinds

    async def test_an_idempotent_gate_duplicate_does_not_reopen(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        sink = _FakeGateSink()
        _h, client, _session, run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        question = "shall we proceed?"
        first = await client.call(
            "ctx.gate",
            {"seq": 1, "token": _BEARER, "question": question, "evidence": {"n": 1}},
        )
        second = await client.call(
            "ctx.gate",
            {"seq": 2, "token": _BEARER, "question": question, "evidence": {"n": 1}},
        )
        assert first["result"] == second["result"] == {
            "gate_id": "gate:operator-1",
            "state": "parked",
        }
        assert len(sink.calls) == 1  # one gate, not two
        records = await _records(ledger, run_id)
        assert [(r.seq, r.method) for r in records] == [(1, "gate"), (2, "gate")]

    async def test_the_same_question_with_different_evidence_is_a_divergence(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        sink = _FakeGateSink()
        host, client, _session, run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(), gate_sink=sink
        )
        await client.call(
            "ctx.gate",
            {"seq": 1, "token": _BEARER, "question": "same?", "evidence": {"v": 1}},
        )
        second = await client.call(
            "ctx.gate",
            {"seq": 2, "token": _BEARER, "question": "same?", "evidence": {"v": 2}},
        )
        assert second["error"]["code"] == DivergentRepeatError.wire_code
        assert host._closed is True  # the divergence halt stopped the run
        events = await _events(ledger, run_id)
        assert any(e.event_type is EventType.PIPELINE_RUN_DIVERGED for e in events)


# ---------------------------------------------------------------------------
# ctx.policy.check (§6.2 + §6.4)
# ---------------------------------------------------------------------------


class TestPolicyCheckWire:
    """policy.check: the host's native policy answer, host-derived context."""

    async def test_policy_check_matches_the_native_grant_path_on_identical_input(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        # The DEFAULT engine: the wire question routes through the same
        # compute_grants intersection the run's mint applied, so the wire
        # answer and the native path's answer agree on identical input.
        run_id = uuid.uuid4()
        grants = (Capability.THINK, Capability.RECALL)
        host, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            grants=grants,
            verifier=_FakeVerifier(run_id),
        )
        native = {
            "think": Capability("think") in host._grants,
            "remember": Capability("remember") in host._grants,
        }
        allowed = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        refused = await client.call(
            "ctx.policy.check",
            {"seq": 2, "token": _BEARER, "action": "remember", "resource": "notes"},
        )
        assert allowed["result"]["allowed"] is native["think"] is True
        assert refused["result"]["allowed"] is native["remember"] is False
        assert allowed["result"]["matched_policy"] == "capability-grant-intersection-v1"
        assert "granted to this run" in allowed["result"]["reason"]
        assert "capability is not granted to this run" in refused["result"]["reason"]

    async def test_an_action_outside_the_capability_vocabulary_is_a_deterministic_refusal(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        _h, client, _session, _run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier()
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "launch_missiles", "resource": "world"},
        )
        assert reply["result"]["allowed"] is False
        assert reply["result"]["matched_policy"] == "capability-vocabulary"
        assert "not in the host capability vocabulary" in reply["result"]["reason"]

    async def test_the_engine_receives_the_host_derived_context_only(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        engine = _FakePolicyEngine()
        run_id = uuid.uuid4()
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), policy_engine=engine
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["result"]["allowed"] is True
        (request, context), = engine.calls
        assert request.action == "think"
        assert request.resource == "notes"
        assert context.serving_run_id == run_id
        assert context.package_name == _CHILD_NAME
        assert context.granted_capabilities == {"think"}

    async def test_the_wire_cannot_pass_a_more_permissive_profile(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        engine = _FakePolicyEngine()
        _h, client, _session, _run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            policy_engine=engine,
        )
        reply = await client.call(
            "ctx.policy.check",
            {
                "seq": 1,
                "token": _BEARER,
                "action": "think",
                "resource": "notes",
                "profile": "unrestricted",
                "granted_permissions": ["*"],
            },
        )
        assert reply["error"]["code"] == -32007
        assert engine.calls == []


# ---------------------------------------------------------------------------
# The §6.3 token gate
# ---------------------------------------------------------------------------


class TestTokenGate:
    """Every reshaped call presents a run-scoped bearer; refusals are named."""

    async def test_no_verifier_configured_refuses_fail_closed(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        _h, client, _session, run_id = _host(ledger, tmp_path)
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["error"]["code"] == TokenAuthUnavailableError.wire_code
        assert "no run-token verifier" in reply["error"]["message"]
        records = await _records(ledger, run_id)
        assert records[0].outcome is CallOutcome.FAILED

    async def test_a_missing_bearer_is_the_unknown_reason(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        _h, client, _session, _run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier()
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "action": "think", "resource": "notes"},  # no token param
        )
        assert reply["error"]["code"] == TokenRefusedError.wire_code
        assert "refused: unknown" in reply["error"]["message"]

    async def test_a_token_for_another_run_is_refused_cross_run(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        other_run = uuid.uuid4()
        _h, client, _session, run_id = _host(
            ledger, tmp_path, verifier=_FakeVerifier(other_run)
        )
        assert other_run != run_id
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["error"]["code"] == TokenRefusedError.wire_code
        assert "cross_run" in reply["error"]["message"]

    @pytest.mark.parametrize(
        "reason", ["expired", "revoked", "unknown", "cross_run", "rate_limited"]
    )
    async def test_every_verification_reason_maps_to_the_one_refusal_code(
        self, tmp_path: Path, ledger: LedgerStore, reason: str
    ) -> None:
        _h, client, _session, _run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(uuid.uuid4(), fail_with=reason),
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["error"]["code"] == TokenRefusedError.wire_code
        assert reason in reply["error"]["message"]

    async def test_the_bearer_never_reaches_a_journal_row(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=_FakeDispatcher(),
            gate_sink=_FakeGateSink(),
        )
        await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "k1",
            },
        )
        await client.call(
            "ctx.gate", {"seq": 2, "token": _BEARER, "question": "?", "evidence": {}}
        )
        await client.call(
            "ctx.policy.check",
            {"seq": 3, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        dump = json.dumps([dict(e.payload) for e in await _events(ledger, rid)])
        assert _BEARER not in dump


# ---------------------------------------------------------------------------
# Journal, redaction and limits (§6.4)
# ---------------------------------------------------------------------------


class TestJournalAndLimits:
    """PROPOSED before, outcome after; digests not bodies; every limit named."""

    async def test_proposed_lands_before_the_outcome_row(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        kinds = [e.event_type for e in await _events(ledger, rid)]
        proposed = kinds.index(EventType.PIPELINE_CALL_PROPOSED)
        completed = kinds.index(EventType.PIPELINE_CALL_COMPLETED)
        assert proposed < completed
        records = await _records(ledger, rid)
        assert [(r.seq, r.method) for r in records] == [(1, "policy_check")]

    async def test_bodies_journal_as_digests_and_credential_keys_as_digests_only(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        payload = {
            "brief": "the full task body a package should not be able to bury",
            "api_key": "sk-live-12345",
            "nested": {"note": "inner body"},
        }
        await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": payload,
                "idempotency_key": "k",
            },
        )
        dump = json.dumps([dict(e.payload) for e in await _events(ledger, rid)])
        # No body, no credential — whatever the size or the key name.
        assert "the full task body" not in dump
        assert "sk-live-12345" not in dump
        assert "inner body" not in dump
        # The row's params digest is the digest of exactly the host's
        # redacted projection; the projection itself carries the bounded
        # identifiers in clear and every body/credential as digest + length.
        wire_params = {
            "seq": 1,
            "token": _BEARER,
            "target": "specialist.research",
            "intent": "research",
            "payload": payload,
            "idempotency_key": "k",
        }
        projection = _redacted_reshaped_params("ctx.call_agent", wire_params)
        proposed = next(
            e
            for e in await _events(ledger, rid)
            if e.event_type is EventType.PIPELINE_CALL_PROPOSED
        )
        assert proposed.payload["params_sha256"] == hashlib.sha256(
            canonical_json(projection).encode("utf-8")
        ).hexdigest()
        fields = projection["fields"]
        expected_digest = hashlib.sha256(
            canonical_json(payload).encode("utf-8")
        ).hexdigest()
        assert fields["payload"] == {
            "len_bytes": len(canonical_json(payload).encode("utf-8")),
            "sha256": expected_digest,
        }
        assert fields["target"] == "specialist.research"
        assert fields["idempotency_key"] == "k"
        assert projection["unknown_keys"] == []

    async def test_a_credential_ish_key_rides_as_a_digest_even_when_short(self) -> None:
        """The redaction rule is over the KEY, not the value's size."""
        projection = _redacted_reshaped_params(
            "ctx.call_agent",
            {
                "target": "t",
                "intent": "research",
                "payload": {},
                "idempotency_key": "k",
                "api_key": "abc",
            },
        )
        assert set(projection["fields"]["api_key"]) == {"len_bytes", "sha256"}
        assert "abc" not in json.dumps(projection)
        assert projection["unknown_keys"] == ["api_key"]

    async def test_an_oversized_result_refuses_output_too_large(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher(
            result=CallAgentResult(
                state="dispatched", child_task_id="child-1", detail="x" * 40000
            )
        )
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), dispatcher=dispatcher
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "k",
            },
        )
        assert reply["error"]["code"] == OutputTooLargeError.wire_code
        assert len(dispatcher.calls) == 1  # the dispatch happened; the reply is bounded
        records = await _records(ledger, rid)
        assert records[0].outcome is CallOutcome.FAILED

    async def test_an_exhausted_call_clock_refuses_before_execution(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        dispatcher = _FakeDispatcher()
        now = [0.0]

        def clock() -> float:
            now[0] += 100.0
            return now[0]

        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=dispatcher,
            clock=clock,
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["error"]["code"] == -32001
        assert "call_deadline_s budget exhausted" in reply["error"]["message"]
        assert dispatcher.calls == []  # refused before the engine was reached
        records = await _records(ledger, rid)
        assert records[0].outcome is CallOutcome.FAILED

    async def test_a_call_that_overruns_mid_flight_refuses_as_the_deadline_budget(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        engine = _SlowPolicyEngine(0.3)
        _h, client, _session, run_id = _host(
            ledger,
            tmp_path,
            verifier=_FakeVerifier(),
            policy_engine=engine,
            call_deadline_s=0.05,
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "notes"},
        )
        assert reply["error"]["code"] == -32001
        assert "call_deadline_s budget exhausted" in reply["error"]["message"]
        records = await _records(ledger, run_id)
        assert records[0].outcome is CallOutcome.FAILED

    async def test_the_call_count_budget_counts_the_reshaped_methods(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            limits=RunLimits(max_calls=1),
        )
        first = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": _BEARER, "action": "think", "resource": "a"},
        )
        assert "result" in first
        second = await client.call(
            "ctx.policy.check",
            {"seq": 2, "token": _BEARER, "action": "think", "resource": "b"},
        )
        assert second["error"]["code"] == -32001
        assert "max_calls budget exhausted" in second["error"]["message"]

    async def test_a_nested_call_agent_refuses_as_the_recursion_budget_without_deadlocking(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _FakeDispatcher()

        class _NestingDispatcher(_FakeDispatcher):
            """A dispatch that itself tries to serve a nested call_agent."""

            def __init__(self) -> None:
                super().__init__()
                self.client: _WireClient | None = None
                self.nested_code: int | None = None

            async def dispatch_call_agent(
                self, request: CallAgentRequest, authority: Any
            ) -> CallAgentResult:
                await super().dispatch_call_agent(request, authority)
                assert self.client is not None
                nested = await self.client.call(
                    "ctx.call_agent",
                    {
                        "seq": 2,
                        "token": _BEARER,
                        "target": "specialist.research",
                        "intent": "coding",
                        "payload": {},
                        "idempotency_key": "nested",
                    },
                )
                self.nested_code = nested["error"]["code"]
                return self._result

        nesting = _NestingDispatcher()
        _h, wire_client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), dispatcher=nesting
        )
        nesting.client = wire_client
        outer = await wire_client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "outer",
            },
        )
        # The nested call was refused by name — no deadlock, no double serve.
        assert nesting.nested_code == -32001
        assert outer.get("result", {}).get("state") == "dispatched", outer
        records = await _records(ledger, rid)
        # The refused nested call carried seq 2: it is burned and journalled
        # FAILED so an SDK-style client's strict seq stream stays aligned.
        assert [(r.seq, r.method) for r in records] == [
            (1, "call_agent"),
            (2, "call_agent"),
        ]
        assert records[1].outcome == CallOutcome.FAILED

    async def test_a_contract_violation_refuses_and_journals_failed(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {"blob": "x" * 40000},
                "idempotency_key": "k",
            },
        )
        assert reply["error"]["code"] == -32007
        assert "exceeds the 32768-byte bound" in reply["error"]["message"]
        records = await _records(ledger, rid)
        assert [(r.seq, r.outcome) for r in records] == [(1, CallOutcome.FAILED)]

    async def test_a_resumed_unknown_outcome_is_never_auto_reissued(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The D-6 rule, mirrored: a PROPOSED-only row on resume answers -32008."""
        run_id = uuid.uuid4()
        params = {
            "target": "specialist.research",
            "intent": "research",
            "payload": {"brief": "interrupted"},
            "idempotency_key": "k",
        }
        journal = CallJournal(ledger, run_id)
        await journal.call_proposed(
            1, "call_agent", _redacted_reshaped_params("ctx.call_agent", params)
        )
        dispatcher = _FakeDispatcher()
        host, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=dispatcher,
        )
        host._replay = await ReplayView.load(ledger, run_id)
        reply = await client.call(
            "ctx.call_agent", {"seq": 1, "token": _BEARER, **params}
        )
        assert reply["error"]["code"] == -32008
        assert "cannot be classified" in reply["error"]["message"]
        assert dispatcher.calls == []  # never re-issued, never re-executed

    async def test_a_completed_row_on_resume_is_served_from_the_record(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """Replay's zero-re-execution property holds for the reshaped surface."""
        run_id = uuid.uuid4()
        params = {
            "action": "think",
            "resource": "notes",
        }
        journal = CallJournal(ledger, run_id)
        await journal.call_proposed(
            1, "policy_check", _redacted_reshaped_params("ctx.policy.check", params)
        )
        await journal.call_completed(1, "policy_check", {
            "allowed": True,
            "matched_policy": "capability-grant-intersection-v1",
            "reason": "granted to this run for resource notes",
        })
        engine = _FakePolicyEngine()
        host, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), policy_engine=engine
        )
        host._replay = await ReplayView.load(ledger, run_id)
        reply = await client.call(
            "ctx.policy.check", {"seq": 1, "token": _BEARER, **params}
        )
        assert reply["result"]["allowed"] is True
        assert engine.calls == []  # served from the record, not re-checked


class TestCrossRestartDedup:
    """C3b: the idempotency registry rebuilt from the journal fold.

    A restart kills the in-memory registry; a new-seq retry of a call id
    the prior process already completed must be served from the fold (or
    diverged, for a same-id/different-request retry) — never
    double-executed through the dispatcher or the gate sink.
    """

    async def test_a_new_seq_retry_after_a_host_restart_is_served_not_reexecuted(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The C3b fail-first scenario: restart + new-seq retry, one dispatch."""
        run_id = uuid.uuid4()
        dispatcher = _FakeDispatcher()
        _h, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=dispatcher,
        )
        request = {
            "target": "specialist.research",
            "intent": "research",
            "payload": {"brief": "the delegation"},
            "idempotency_key": "restart-key",
        }
        first = await client.call(
            "ctx.call_agent", {"seq": 1, "token": _BEARER, **request}
        )
        assert len(dispatcher.calls) == 1  # the one real execution

        # The restart: a fresh host instance over the same run's journal,
        # wired exactly the way the driver wires a resumed run — both fold
        # views from one read.
        records = await _records(ledger, run_id)
        restarted = _FakeDispatcher()
        _h2, client2, _session2, _rid2 = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=restarted,
        )
        _h2._replay = ReplayView({record.seq: record for record in records})
        _h2._idempotency = IdempotencyView.from_call_records(records)
        # A resumed child re-issues its stream from seq 1 (the recorded_calls
        # resume fact); the replay view serves that redelivery, and the
        # *new* seq behind it is the retry under test.
        redelivered = await client2.call(
            "ctx.call_agent", {"seq": 1, "token": _BEARER, **request}
        )
        second = await client2.call(
            "ctx.call_agent", {"seq": 2, "token": _BEARER, **request}
        )
        assert redelivered["result"] == first["result"]
        assert second["result"] == first["result"]
        assert restarted.calls == []  # the retry never re-executed the delegation
        records = await _records(ledger, run_id)
        assert [(r.seq, r.outcome) for r in records] == [
            (1, CallOutcome.COMPLETED),
            (2, CallOutcome.COMPLETED),
        ]
        assert records[1].result == records[0].result  # the served outcome is the record
        # The retry's own row carries the same call id — the registry key
        # the fold reads back.
        assert records[0].call_id == records[1].call_id == "call_agent:restart-key"

    async def test_a_same_id_different_request_retry_after_restart_diverges(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The divergence halt, now spanning restarts: same id, different
        payload → the recorded fingerprint cannot speak for the retry."""
        run_id = uuid.uuid4()
        dispatcher = _FakeDispatcher()
        _h, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=dispatcher,
        )
        request = {
            "target": "specialist.research",
            "intent": "research",
            "payload": {"brief": "v1"},
            "idempotency_key": "same-key",
        }
        first = await client.call(
            "ctx.call_agent", {"seq": 1, "token": _BEARER, **request}
        )
        assert first["result"]["state"] == "dispatched"

        records = await _records(ledger, run_id)
        restarted = _FakeDispatcher()
        host2, client2, _session2, _rid2 = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=restarted,
        )
        host2._replay = ReplayView({record.seq: record for record in records})
        host2._idempotency = IdempotencyView.from_call_records(records)
        await client2.call("ctx.call_agent", {"seq": 1, "token": _BEARER, **request})
        second = await client2.call(
            "ctx.call_agent",
            {
                "seq": 2,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {"brief": "v2"},  # same id, different request
                "idempotency_key": "same-key",
            },
        )
        assert second["error"]["code"] == DivergentRepeatError.wire_code
        assert len(dispatcher.calls) == 1
        assert restarted.calls == []  # the divergence fired before any execution
        events = await _events(ledger, run_id)
        assert any(e.event_type is EventType.PIPELINE_RUN_DIVERGED for e in events)
        assert host2._closed is True  # the halt stopped the restarted run

    async def test_a_gate_retry_after_a_restart_does_not_reopen_the_gate(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """The gate twin: the question-digest call id, served from the fold,
        the sink never re-opened — the cross-restart form of the in-run pin."""
        run_id = uuid.uuid4()
        sink = _FakeGateSink()
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id), gate_sink=sink
        )
        first = await client.call(
            "ctx.gate",
            {
                "seq": 1,
                "token": _BEARER,
                "question": "shall we proceed?",
                "evidence": {"n": 1},
            },
        )
        records = await _records(ledger, run_id)
        restarted_sink = _FakeGateSink()
        _h2, client2, _session2, _rid2 = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            gate_sink=restarted_sink,
        )
        _h2._replay = ReplayView({record.seq: record for record in records})
        _h2._idempotency = IdempotencyView.from_call_records(records)
        await client2.call(
            "ctx.gate",
            {
                "seq": 1,
                "token": _BEARER,
                "question": "shall we proceed?",
                "evidence": {"n": 1},
            },
        )
        second = await client2.call(
            "ctx.gate",
            {
                "seq": 2,
                "token": _BEARER,
                "question": "shall we proceed?",
                "evidence": {"n": 1},
            },
        )
        assert second["result"] == first["result"] == {
            "gate_id": "gate:operator-1",
            "state": "parked",
        }
        assert len(sink.calls) == 1
        assert restarted_sink.calls == []  # the gate was not re-opened post-restart

    async def test_rows_without_a_call_id_leave_the_retry_executing(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        """Fail-open to today's behavior: a journal the pre-fold host wrote
        (no call ids on rows) deduplicates nothing — the retry executes."""
        run_id = uuid.uuid4()
        params = {
            "target": "specialist.research",
            "intent": "research",
            "payload": {"brief": "legacy"},
            "idempotency_key": "legacy-key",
        }
        journal = CallJournal(ledger, run_id)
        await journal.call_proposed(
            1, "call_agent", _redacted_reshaped_params("ctx.call_agent", params)
        )
        await journal.call_completed(
            1, "call_agent", {"state": "dispatched", "child_task_id": "child-1"}
        )
        records = await _records(ledger, run_id)
        assert all(record.call_id is None for record in records)

        restarted = _FakeDispatcher()
        _h, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=restarted,
        )
        _h._replay = ReplayView({record.seq: record for record in records})
        _h._idempotency = IdempotencyView.from_call_records(records)
        await client.call("ctx.call_agent", {"seq": 1, "token": _BEARER, **params})
        reply = await client.call(
            "ctx.call_agent", {"seq": 2, "token": _BEARER, **params}
        )
        assert reply["result"]["state"] == "dispatched"
        assert len(restarted.calls) == 1  # no id on the row → the retry executed

    @pytest.mark.parametrize(
        ("wire_method", "params"),
        [
            (
                "ctx.call_agent",
                {
                    "target": "specialist.research",
                    "intent": "research",
                    "payload": {"brief": "x"},
                    "idempotency_key": "drift-pin",
                },
            ),
            ("ctx.gate", {"question": "the question?", "evidence": {"v": 1}}),
            ("ctx.policy.check", {"action": "fs.read", "resource": "doc.2"}),
        ],
        ids=["call_agent", "gate", "policy_check"],
    )
    async def test_the_row_call_id_agrees_with_the_parse_derived_id(
        self, tmp_path: Path, ledger: LedgerStore, wire_method: str, params: dict[str, Any]
    ) -> None:
        """The drift pin: the pre-parse derivation the row carries is the
        id the closed-contract parse derives (per method), so the fold's
        registry key and the live registry's key are one computation."""
        run_id = uuid.uuid4()
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        seq = 1
        await client.call(wire_method, {"seq": seq, "token": _BEARER, **params})
        (record,) = await _records(ledger, run_id)
        derived = _reshaped_call_id_from_params(wire_method, params)
        assert derived is not None
        assert record.call_id == derived
        if wire_method == "ctx.call_agent":
            parsed: Any = CallAgentRequest.parse(params)
            canonical = {
                "target": parsed.target,
                "intent": parsed.intent,
                "payload": dict(parsed.payload),
                "idempotency_key": parsed.idempotency_key,
            }
        elif wire_method == "ctx.gate":
            parsed = GateRequest.parse(params)
            canonical = {"question": parsed.question, "evidence": dict(parsed.evidence)}
        else:
            parsed = PolicyCheckRequest.parse(params)
            canonical = {"action": parsed.action, "resource": parsed.resource}
        method = _RESHAPED_WIRE_METHODS[wire_method].method
        parse_id, _ = RpcPipelineHost._reshaped_call_id(method, parsed, canonical)
        assert parse_id == derived

# ---------------------------------------------------------------------------
# regression wave: bounded contract refusals, flood defence (§6.4)
# ---------------------------------------------------------------------------


class TestBoundedContractRefusals:
    """A caller-controlled value never rides a refusal or a row unbounded."""

    async def test_a_megabyte_intent_refuses_with_a_bounded_message(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        marker = "x" * 1_000_000
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": marker,
                "payload": {},
                "idempotency_key": "k",
            },
        )
        assert reply["error"]["code"] == -32007
        assert len(reply["error"]["message"]) <= 200
        assert marker not in reply["error"]["message"]
        events = await _events(ledger, rid)
        blob = "\n".join(str(event) for event in events)
        assert marker not in blob  # the caller text never reaches durable evidence
        assert "ctx.call_agent: intent" in blob  # the useful refusal prefix survives

    async def test_a_non_identifier_idempotency_key_refuses_by_name(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=_FakeVerifier(run_id)
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": _BEARER,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "BAD KEY!",
            },
        )
        assert reply["error"]["code"] == -32007
        assert "idempotency_key is not a valid identifier" in reply["error"]["message"]


class TestRefusedBearerFloodDefence:
    """A flood of refused bearers consumes the max_calls budget (§6.4)."""

    async def test_refused_bearers_exhaust_the_call_count_budget(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        from paa.pipelines.rpc_host import _TOKEN_REFUSED_WIRE_CODE

        run_id = uuid.uuid4()
        verifier = _FakeVerifier(run_id)
        _h, client, _session, _rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=verifier,
            limits=RunLimits(max_calls=2),
        )
        params = {
            "target": "specialist.research",
            "intent": "research",
            "payload": {},
            "idempotency_key": "k",
        }
        first = await client.call("ctx.call_agent", {"seq": 1, "token": "wrong", **params})
        second = await client.call("ctx.call_agent", {"seq": 2, "token": "wrong", **params})
        assert first["error"]["code"] == _TOKEN_REFUSED_WIRE_CODE
        assert second["error"]["code"] == _TOKEN_REFUSED_WIRE_CODE
        third = await client.call("ctx.call_agent", {"seq": 3, "token": _BEARER, **params})
        # The budget was spent by the refused attempts, not by the valid
        # bearer: the third call is refused on budget even before token
        # verification ran (the verifier saw exactly the two refused calls).
        assert third["error"]["code"] == -32001
        assert "max_calls budget exhausted" in third["error"]["message"]
        assert len(verifier.calls) == 2

# ---------------------------------------------------------------------------
# §6.3 end-to-end: the real TokenLedger is the wire's verifier (no fakes)
# ---------------------------------------------------------------------------


class TestRealTokenLedgerWire:
    """§6.5: the ledger half and the wire half of §6.3 finally meet.

    The verifier wired into the host is the real :class:`TokenLedger` —
    mint, present, cross-run, revoke and expiry are exercised end-to-end
    over the real framing, not in two halves that never touch.
    """

    def _ledger_with_token(self, run_id: uuid.UUID) -> tuple[Any, Any]:
        from paa.pipelines.run_tokens import TokenLedger

        clock = {"now": 1_000_000.0}
        ledger = TokenLedger(clock=lambda: clock["now"])
        token = ledger.mint(_claims(run_id))
        return ledger, token, clock

    async def test_a_real_minted_token_serves_the_happy_path(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        token_ledger, token, _clock = self._ledger_with_token(run_id)
        dispatcher = _FakeDispatcher()
        _h, client, _session, rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=token_ledger,
            dispatcher=dispatcher,
        )
        reply = await client.call(
            "ctx.call_agent",
            {
                "seq": 1,
                "token": token.bearer,
                "target": "specialist.research",
                "intent": "research",
                "payload": {},
                "idempotency_key": "k",
            },
        )
        assert reply["result"]["state"] == "dispatched", reply
        assert dispatcher.calls  # the dispatch really happened
        records = await _records(ledger, rid)
        assert records[0].outcome == CallOutcome.COMPLETED
        blob = "\n".join(str(r) for r in records)
        assert token.bearer not in blob  # §6.3: the secret never reaches evidence

    async def test_a_token_minted_for_another_run_is_refused_cross_run(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        other_run = uuid.uuid4()
        from paa.pipelines.rpc_host import _TOKEN_REFUSED_WIRE_CODE
        from paa.pipelines.run_tokens import TokenLedger

        clock = {"now": 1_000_000.0}
        token_ledger = TokenLedger(clock=lambda: clock["now"])
        token = token_ledger.mint(_claims(other_run))
        _h, client, _session, rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=token_ledger
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": token.bearer, "action": "think", "resource": "a"},
        )

        assert reply["error"]["code"] == _TOKEN_REFUSED_WIRE_CODE
        assert "cross_run" in reply["error"]["message"]
        records = await _records(ledger, rid)
        assert records[0].outcome == CallOutcome.FAILED

    async def test_a_revoked_token_is_refused(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        token_ledger, token, _clock = self._ledger_with_token(run_id)
        from paa.pipelines.rpc_host import _TOKEN_REFUSED_WIRE_CODE

        assert token_ledger.revoke(token.digest) is True
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=token_ledger
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": token.bearer, "action": "think", "resource": "a"},
        )
        assert reply["error"]["code"] == _TOKEN_REFUSED_WIRE_CODE
        assert "revoked" in reply["error"]["message"]

    async def test_an_expired_token_is_refused_via_the_injectable_clock(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        run_id = uuid.uuid4()
        token_ledger, token, clock = self._ledger_with_token(run_id)
        from paa.pipelines.rpc_host import _TOKEN_REFUSED_WIRE_CODE

        clock["now"] = _claims(run_id).expires_at + 1.0
        _h, client, _session, _rid = _host(
            ledger, tmp_path, run_id=run_id, verifier=token_ledger
        )
        reply = await client.call(
            "ctx.policy.check",
            {"seq": 1, "token": token.bearer, "action": "think", "resource": "a"},
        )
        assert reply["error"]["code"] == _TOKEN_REFUSED_WIRE_CODE
        assert "expired" in reply["error"]["message"]


class TestSeqBurnOnRecursionRefusal:
    """The pre-validation refusal burns the seq the SDK client already counted."""

    async def test_an_sdk_style_client_recovers_after_a_nested_refusal(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        from paa_pipeline.client import PipelineCtx, RpcError

        run_id = uuid.uuid4()

        class _NestingOnceDispatcher(_FakeDispatcher):
            """Nests exactly once, through a real-sequence SDK PipelineCtx."""

            def __init__(self) -> None:
                super().__init__()
                self.ctx: PipelineCtx | None = None
                self.host: RpcPipelineHost | None = None
                self.session: _RecordingSession | None = None
                self.refused_code: int | None = None
                self.nested = False

            async def dispatch_call_agent(
                self, request: CallAgentRequest, authority: Any
            ) -> CallAgentResult:
                await super().dispatch_call_agent(request, authority)
                if self.nested:
                    return self._result
                self.nested = True
                ctx = self.ctx
                assert (
                    ctx is not None
                    and self.host is not None
                    and self.session is not None
                )
                with pytest.raises(RpcError) as exc:
                    await ctx.call_agent(
                        "specialist.research", "coding", {}, "nested-1"
                    )
                self.refused_code = exc.value.code
                return self._result

        nesting = _NestingOnceDispatcher()
        host, _wire_client, session, rid = _host(
            ledger,
            tmp_path,
            run_id=run_id,
            verifier=_FakeVerifier(run_id),
            dispatcher=nesting,
        )
        nesting.host = host
        nesting.session = session

        async def request(method: str, params: dict[str, Any]) -> Any:
            before = len(session.frames)
            await host._serve(
                {"jsonrpc": "2.0", "id": 99, "method": method, "params": params}
            )
            chunk = b"".join(session.frames[before:]).decode("utf-8")
            replies = [json.loads(line) for line in chunk.splitlines() if line.strip()]
            assert replies, "no reply frame for the SDK call"
            reply = replies[-1]
            if "error" in reply:
                raise RpcError(reply["error"]["code"], reply["error"]["message"])
            return reply["result"]

        nesting.ctx = PipelineCtx(request, {}, 0)
        nesting.ctx.set_token(_BEARER)
        outer = await nesting.ctx.call_agent(
            "specialist.research", "research", {}, "outer"
        )
        assert outer["state"] == "dispatched", outer
        assert nesting.refused_code == -32001
        # The SAME SDK client's next call succeeds: its monotonic counter —
        # incremented before sending — was not desynced by the refusal.
        result = await nesting.ctx.call_agent(
            "specialist.research", "review", {}, "after-refusal"
        )
        assert result["state"] == "dispatched"
        records = await _records(ledger, rid)
        assert [(r.seq, r.method) for r in records] == [
            (1, "call_agent"),
            (2, "call_agent"),
            (3, "call_agent"),
        ]
        assert records[1].outcome == CallOutcome.FAILED
        assert records[2].outcome == CallOutcome.COMPLETED
