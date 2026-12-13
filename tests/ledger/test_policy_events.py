"""The POLICY_* / gate payload contract (T-005, P0.4) — the golden file.

No POLICY golden existed before this file: the four builtin emitters (the
attested clearance, the pipeline block, the agent clearance, the gate
question) and the MCP auth refusal grew their payloads by hand, and the
payload rules (paa-ledger-event / ADR-0046) demand a golden at ``v=1`` for
every payload family. What this file pins:

* the v1 golden shape of all five emitters — every row carries ``v: 1``,
  ``source`` (``deterministic_rule`` or ``human_gate``: NPS:255-260's
  "deterministic rule or human gate" as a *field*, not prose), ``action``
  and ``target``;
* the three profile keys (``profile`` / ``profile_digest`` /
  ``profile_version``) present **iff** a profile is configured on the run —
  absent keys mean "no profile", so old events replay identically;
* the legacy shape (pre-T-005 payloads, copied verbatim from the old
  emitters) still folds to the same projection — additive keys are
  fold-ignored, which is the replay contract.

Recovery clause (paa-ledger-event): **not triggered** — T-005 introduces no
new EventType, no phase change and no new in-flight state; the admission
refusal reuses terminal ``POLICY_BLOCKED`` (settled exactly once by the
existing sweep). The SKIPPED_* clause is likewise inapplicable: no
refused-lineage exemption is created. Recorded here rather than skipped
silently, per the skill's practice.
"""

from __future__ import annotations

import json
import uuid

from paa.agents.orchestrator import TaskRequest
from paa.core.types import AgentRole, EventType
from paa.ledger.events import LedgerEvent, canonical_json
from paa.ledger.profiles import (
    PROFILE_DIGESTS,
    PROFILE_VERSION,
    PolicyProfile,
)
from paa.ledger.replay import TaskPhase, TaskProjection, apply_event
from paa.ledger.store import LedgerStore
from tests.agents.test_orchestrator import _FakeAgent, _orchestrator

# -- golden v1 payloads (ADR-0046) ------------------------------------------
#
# The frozen contracts. Each row is the payload an emitter writes when the
# run carries **no profile** — the profile keys ride *on top of* this shape
# (see test_profile_fields_present_when_configured), and ``risk_score`` rides
# on the gate rows only when the policy computed one. A version bump requires
# updating these rows in the same commit.

GOLDEN_PAYLOADS: dict[str, dict] = {
    "policy_cleared.attested": {
        "decision": "STATUS_APPROVED",
        "reason": "human attestation granted",
        "released_by": "human",
        "gate": "human-attestation",
        "v": 1,
        "source": "human_gate",
        "action": "plan.execute",
        "target": {"kind": "plan", "digest": "b" * 64},
    },
    "policy_cleared.agent": {
        "decision": "STATUS_APPROVED",
        "v": 1,
        "source": "deterministic_rule",
        "action": "plan.execute",
        "target": {"kind": "plan", "digest": "c" * 64},
    },
    "policy_blocked.pipeline": {
        "decision": "STATUS_BLOCKED",
        "reason": "policy refused the plan",
        "v": 1,
        "source": "deterministic_rule",
        "action": "plan.execute",
        "target": {"kind": "plan", "digest": "d" * 64},
    },
    "policy_blocked.mcp_auth": {
        "v": 1,
        "surface": "mcp",
        "method": "tools/call",
        "reason": "authentication failed: missing or malformed token",
        "authenticated": False,
        "source": "deterministic_rule",
    },
    "gate.question": {
        "reason": "step exceeds the always-gate risk profile",
        "risk_score": 0.9,
        "v": 1,
        "source": "deterministic_rule",
    },
}

GOLDEN_ROW_KEYS = [
    "policy_cleared.attested",
    "policy_cleared.agent",
    "policy_blocked.pipeline",
    "policy_blocked.mcp_auth",
    "gate.question",
]


class TestGoldenV1Payloads:
    def test_golden_rows_cover_all_emitters(self) -> None:
        """Five rows, keyed exhaustively — one per emitter, no sixth."""
        assert sorted(GOLDEN_PAYLOADS) == sorted(GOLDEN_ROW_KEYS)
        assert len(GOLDEN_PAYLOADS) == 5

    def test_every_golden_row_carries_v1(self) -> None:
        for row, payload in GOLDEN_PAYLOADS.items():
            assert payload["v"] == 1, f"{row} lost its schema version"

    def test_source_names_the_decider(self) -> None:
        """NPS:255-260: deterministic rule or human gate, as a field."""
        assert GOLDEN_PAYLOADS["policy_cleared.attested"]["source"] == "human_gate"
        for row in (
            "policy_cleared.agent",
            "policy_blocked.pipeline",
            "policy_blocked.mcp_auth",
            "gate.question",
        ):
            assert GOLDEN_PAYLOADS[row]["source"] == "deterministic_rule", row

    def test_action_and_target_are_plan_scoped(self) -> None:
        for row in ("policy_cleared.attested", "policy_cleared.agent", "policy_blocked.pipeline"):
            payload = GOLDEN_PAYLOADS[row]
            assert payload["action"] == "plan.execute", row
            assert payload["target"]["kind"] == "plan", row
            assert len(payload["target"]["digest"]) == 64, row

    def test_golden_payloads_round_trip_canonical_json(self) -> None:
        """canonical_json is frozen — reordered keys produce identical bytes."""
        for payload in GOLDEN_PAYLOADS.values():
            reordered = dict(reversed(list(payload.items())))
            assert canonical_json(payload) == canonical_json(reordered)
            assert json.loads(canonical_json(payload)) == payload


class TestEmitterPayloads:
    """The real emitters, driven through the orchestrator harness."""

    @staticmethod
    def _plan_digest(steps: list[dict]) -> str:
        import hashlib

        return hashlib.sha256(canonical_json(steps).encode("utf-8")).hexdigest()

    async def test_profile_fields_absent_when_no_profile(self, ledger: LedgerStore) -> None:
        """No profile configured -> no profile keys, and the legacy golden shape."""
        orch = _orchestrator(ledger)
        cid = await orch.submit(TaskRequest(goal="clean work"))
        await orch.run(cid)

        cleared = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.POLICY_CLEARED
        ]
        assert len(cleared) == 1
        payload = cleared[0].payload
        for key in ("profile", "profile_digest", "profile_version"):
            assert key not in payload, key
        # The golden shape, minus the plan-target keys that are new in T-005:
        # the payload carries the T-005 v1 contract...
        assert payload["v"] == 1
        assert payload["source"] == "deterministic_rule"
        assert payload["action"] == "plan.execute"
        assert payload["target"]["kind"] == "plan"
        assert payload["target"]["digest"] == self._plan_digest(
            [{"index": 0, "action": "a"}]
        )

    async def test_profile_fields_present_when_configured(self, ledger: LedgerStore) -> None:
        """A profiled run stamps profile + digest + version on the decision."""
        orch = _orchestrator(ledger, policy_profile=PolicyProfile.READ_ONLY)
        cid = await orch.submit(TaskRequest(goal="clean work"))
        await orch.run(cid)

        cleared = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.POLICY_CLEARED
        ]
        assert len(cleared) == 1
        payload = cleared[0].payload
        assert payload["profile"] == "read_only"
        assert payload["profile_digest"] == PROFILE_DIGESTS[PolicyProfile.READ_ONLY]
        assert payload["profile_version"] == PROFILE_VERSION

    async def test_blocked_and_security_violation_share_shape(self, ledger: LedgerStore) -> None:
        """One builder, two event types — the same T-005 keys on both."""
        shapes = []
        for verdict in (
            {"decision": "STATUS_BLOCKED", "reason": "refused"},
            {"decision": "STATUS_BLOCKED", "reason": "refused", "anti_goal_match": True},
        ):
            orch = _orchestrator(
                ledger, policy=_FakeAgent(AgentRole.POLICY_RISK, verdict)
            )
            cid = await orch.submit(TaskRequest(goal="blocked work"))
            await orch.run(cid)
            blocked = [
                e
                for e in await ledger.read_correlation(cid)
                if e.event_type in {EventType.POLICY_BLOCKED, EventType.SECURITY_VIOLATION}
            ]
            assert len(blocked) == 1
            payload = blocked[0].payload
            assert payload["v"] == 1
            assert payload["source"] == "deterministic_rule"
            assert payload["action"] == "plan.execute"
            assert payload["target"]["kind"] == "plan"
            shapes.append({k: payload[k] for k in ("v", "source", "action", "target")})
        assert shapes[0] == shapes[1]

    async def test_attested_clearance_names_the_human_gate(
        self, ledger: LedgerStore
    ) -> None:
        """The human's ruling carries source=human_gate (and the T-005 keys)."""
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "risk exceeds tolerance",
                    "risk_score": 0.8,
                },
            ),
            policy_profile=PolicyProfile.ASK_ON_SENSITIVE,
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)
        await orch.clear_human_gate(cid, approved=True)
        await orch.run(cid)

        cleared = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.POLICY_CLEARED
        ]
        assert len(cleared) == 1
        payload = cleared[0].payload
        assert payload["released_by"] == "human"
        assert payload["source"] == "human_gate"
        assert payload["v"] == 1
        assert payload["action"] == "plan.execute"
        assert payload["target"]["kind"] == "plan"
        assert payload["profile"] == "ask_on_sensitive"
        assert payload["profile_digest"] == PROFILE_DIGESTS[PolicyProfile.ASK_ON_SENSITIVE]

    async def test_gate_question_carries_v1_and_source(self, ledger: LedgerStore) -> None:
        """The gate's *question* is stamped for evidence symmetry."""
        orch = _orchestrator(
            ledger,
            policy=_FakeAgent(
                AgentRole.POLICY_RISK,
                {
                    "decision": "STATUS_APPROVED",
                    "requires_human_gate": True,
                    "reason": "risk exceeds tolerance",
                    "risk_score": 0.8,
                },
            ),
        )
        cid = await orch.submit(TaskRequest(goal="needs approval"))
        await orch.run(cid)

        gates = [
            e
            for e in await ledger.read_correlation(cid)
            if e.event_type is EventType.AWAITING_HUMAN_ATTESTATION
        ]
        assert len(gates) == 1
        payload = gates[0].payload
        assert payload["v"] == 1
        assert payload["source"] == "deterministic_rule"
        # No ``decision`` key: the phase carries it, and the fold must not
        # learn to read one here (D1.9.1 emitter 4).
        assert "decision" not in payload


class TestLegacyShapeStillReplays:
    """Old payloads fold to the same projection; new keys are fold-ignored."""

    @staticmethod
    def _fresh_state(cid: uuid.UUID):
        """A blank projection to fold into, without a store."""
        return TaskProjection(correlation_id=str(cid))

    def test_pre_t005_payloads_replay_identically(self) -> None:
        """HEAD's exact payload shapes, copied verbatim from the old emitters.

        The same lineage folded three ways: the HEAD attested row, the HEAD
        blocked row, and the blocked row *with* every T-005 additive key —
        the last must fold to exactly what the second folds to (the fold
        reads only ``decision``/``reason``).
        """
        cid = uuid.uuid4()

        attested_legacy = LedgerEvent.create(
            cid,
            EventType.POLICY_CLEARED,
            payload={
                "decision": "STATUS_APPROVED",
                "reason": "human attestation granted",
                "released_by": "human",
                "gate": "human-attestation",
            },
        )
        state = apply_event(self._fresh_state(cid), attested_legacy)
        assert state.policy_decision == "STATUS_APPROVED"
        assert state.policy_reason == "human attestation granted"
        assert state.phase is TaskPhase.EXECUTING

        blocked_legacy = LedgerEvent.create(
            cid,
            EventType.POLICY_BLOCKED,
            payload={"decision": "STATUS_BLOCKED", "reason": "policy refused the plan"},
        )
        baseline = apply_event(self._fresh_state(cid), blocked_legacy)

        blocked_profiled = LedgerEvent.create(
            cid,
            EventType.POLICY_BLOCKED,
            payload={
                "decision": "STATUS_BLOCKED",
                "reason": "policy refused the plan",
                "v": 1,
                "source": "deterministic_rule",
                "action": "plan.execute",
                "target": {"kind": "plan", "digest": "d" * 64},
                "profile": "read_only",
                "profile_digest": "a" * 64,
                "profile_version": PROFILE_VERSION,
            },
        )
        profiled = apply_event(self._fresh_state(cid), blocked_profiled)

        # Identical projection — the profile keys ride along unread. The
        # envelope timestamps differ by construction (two separately created
        # events); the payload-derived state is what must be identical.
        assert profiled.policy_decision == baseline.policy_decision == "STATUS_BLOCKED"
        assert profiled.policy_reason == baseline.policy_reason == "policy refused the plan"
        assert profiled.phase is baseline.phase is TaskPhase.BLOCKED
        envelope_fields = {"unknown_events", "created_at", "updated_at"}
        assert profiled.model_dump(exclude=envelope_fields) == baseline.model_dump(
            exclude=envelope_fields
        )

    def test_the_agent_clearance_legacy_shape_replays(self) -> None:
        cid = uuid.uuid4()
        legacy = LedgerEvent.create(
            cid, EventType.POLICY_CLEARED, payload={"decision": "STATUS_APPROVED"}
        )
        state = apply_event(self._fresh_state(cid), legacy)
        assert state.policy_decision == "STATUS_APPROVED"
        assert state.policy_reason is None
