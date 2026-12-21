"""N2.4: mandate v0 — the authority record for tasks (ADR-0046).

What is pinned here
-------------------
* The v1 ``MANDATE_GRANTED`` / ``MANDATE_REFUSED`` payloads produced by
  the mandate module (golden dicts, field-for-field against ADR-0046).
* The effective policy: content-addressed, canonical, deterministic; a
  different mode hashes differently; LOCKDOWN forces strictness.
* Basis honesty: explicit / inferred / implicit are counted separately
  and never folded into one coverage number.
* Submission behaviour: an explicit mandate lands as the lineage head;
  no mandate lands as implicit; strict mode refuses non-explicit
  mandates with a ``MANDATE_REFUSED`` event; a stale policy version
  (policy changed after the mandate was created) refuses as well.
* The refusal event carries the correlation lineage so the caller can
  find it again.
* Retry after a policy change (spec §6.3 class 3, TestResumeAfterPolicyChange):
  a resumed/redelivered task keeps its original grant bytes, runs its
  per-call checks under the CURRENT policy, and mints no new grant.

``ScriptedModel`` mirrors ``tests/api/conftest.py`` (and the pattern in
``tests/coder/test_agent.py``) so the runtime can be built without a
model server.
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.agents.policy import PolicyRiskAgent
from paa.config import PolicySettings, Settings, reset_settings_cache
from paa.core.errors import PaaError
from paa.core.types import (
    AgentRole,
    EventType,
    PermissionMode,
    new_correlation_id,
)
from paa.ledger.events import LedgerEvent, canonical_json
from paa.ledger.mandate import (
    MANDATE_SCHEMA_VERSION,
    Mandate,
    MandateBasis,
    MandateCounts,
    PolicyVersion,
    RequesterAsserted,
    Scope,
    count_bases,
    effective_policy_version,
    explicit_mandate,
    head_mandate_summary,
    implicit_mandate,
    require_explicit_mandate,
)
from paa.ledger.profiles import PolicyProfile
from paa.ledger.replay import TaskPhase
from paa.ledger.store import LedgerStore
from paa.runtime import Runtime
from tests.agents.test_orchestrator import _FakeAgent, _orchestrator


class ScriptedModel:
    """Deterministic ModelLike returning valid structured outputs."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        self.calls += 1
        props = schema.get("properties", {})
        if "execution_steps" in props:
            return {
                "execution_steps": [{"index": 0, "action": "do it", "agent": "worker"}],
                "step_requirements": {},
            }
        if "verdict" in props:
            return {"verdict": "PASS", "findings": []}
        if "sub_requests" in props:
            return {"modality": "STANDARD", "sub_requests": [prompt], "candidate_agents": []}
        return {}


@pytest.fixture
async def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Runtime]:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


@pytest.fixture
async def lockdown_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Runtime]:
    """A runtime whose effective policy is LOCKDOWN (strict forced on)."""
    home = tmp_path / "paa_home_lockdown"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.LOCKDOWN
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


def _event(etype: EventType, **payload: Any) -> LedgerEvent:
    return LedgerEvent(
        correlation_id=new_correlation_id(), event_type=etype, payload=dict(payload)
    )


#: The keys the delegated-authority half (W1, spec §5.1) adds to the scope
#: block — all additive, all absent from every golden v1 payload.
DELEGATED_SCOPE_KEYS: tuple[str, ...] = (
    "delegated_write_domains",
    "allowed_capabilities",
    "max_delegated_children",
    "max_delegation_depth",
    "child_wall_clock_seconds",
    "child_token_budget",
    "spend_ceiling_usd",
    "spend_enforcement",
    "spawn_children",
    "max_retries",
    "resume_policy",
    "expires_at",
)


def _scope_from_payload(scope: dict[str, Any]) -> Scope:
    """A v1 reader's reconstruction of a Scope from a granted payload.

    The producer's discipline, mirrored from the reader's side: every
    delegated key is read with ``.get`` against its neutral default, so a
    payload written by an older binary — no delegated keys at all — reads
    back as a non-delegating Scope, and one written by a newer binary
    reads back field-for-field. (The mandate module itself stays
    producer-only: ``head_mandate_summary`` is the only in-repo reader and
    deliberately display-only; W1's dispatch consumers read with the same
    ``.get`` pattern.)
    """
    return Scope(
        workspace=scope.get("workspace"),
        permission_mode=scope.get("permission_mode"),
        budget=scope.get("budget"),
        pipelines=tuple(scope["pipelines"]) if "pipelines" in scope else None,
        tool_call_limit=scope.get("tool_call_limit"),
        cost_ceiling_usd=scope.get("cost_ceiling_usd"),
        delegated_write_domains=tuple(scope.get("delegated_write_domains", ())),
        allowed_capabilities=tuple(scope.get("allowed_capabilities", ())),
        max_delegated_children=scope.get("max_delegated_children"),
        max_delegation_depth=scope.get("max_delegation_depth"),
        child_wall_clock_seconds=scope.get("child_wall_clock_seconds"),
        child_token_budget=scope.get("child_token_budget"),
        spend_ceiling_usd=scope.get("spend_ceiling_usd"),
        spend_enforcement=scope.get("spend_enforcement"),
        spawn_children=scope.get("spawn_children", False),
        max_retries=scope.get("max_retries"),
        resume_policy=scope.get("resume_policy"),
        expires_at=scope.get("expires_at"),
    )


class TestGoldenV1Payloads:
    """The producer's payloads match the ADR-0046 v1 contract exactly."""

    def test_granted_payload_is_golden_v1(self) -> None:
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
            workspace="/tmp/ws",
            budget=10,
        )
        payload = mandate.granted_payload(session_id=None)
        assert payload == {
            "v": 1,
            "session_id": None,
            "requester_asserted": {"kind": "cli", "id": "operator"},
            "identity_assurance": "asserted",
            "basis": "explicit",
            "policy_version": mandate.policy_version.sha256,
            "policy_label": "ASK",
            "scope": {"workspace": "/tmp/ws", "permission_mode": "ASK", "budget": 10},
        }
        assert payload["v"] == MANDATE_SCHEMA_VERSION == 1

    def test_granted_payload_session_id_is_a_string_for_coder_sessions(self) -> None:
        mandate = explicit_mandate(
            kind="coder",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
        )
        payload = mandate.granted_payload(session_id="sess-1")
        assert payload["session_id"] == "sess-1"

    def test_refused_payload_is_golden_v1(self) -> None:
        mandate = Mandate(
            requester_asserted=RequesterAsserted(kind="api", id="alice"),
            basis=MandateBasis.EXPLICIT,
            policy_version=PolicyVersion(sha256="f" * 64, label="ask"),
        )
        payload = mandate.refused_payload(session_id=None, reason="require_explicit_mandate")
        assert payload == {
            "v": 1,
            "session_id": None,
            "requester_asserted": {"kind": "api", "id": "alice"},
            "reason": "require_explicit_mandate",
            "policy_version": "f" * 64,
        }

    def test_payloads_carry_no_fact_id(self) -> None:
        """Mandate payloads must not leak into tier state (W2-REV-01 MINOR-2)."""
        mandate = explicit_mandate(
            kind="cli", requester_id="operator", policy=PolicySettings()
        )
        assert "fact_id" not in mandate.granted_payload()
        assert "fact_id" not in mandate.refused_payload(
            session_id=None, reason="require_explicit_mandate"
        )


class TestEffectivePolicy:
    """The policy version is the hash of the canonical effective policy."""

    def test_version_is_sha256_of_canonical_effective_policy(self) -> None:
        policy = PolicySettings(mode=PermissionMode.ASK)
        version = effective_policy_version(policy)
        canonical = {
            "mode": "ASK",
            "anti_goal_threshold": policy.anti_goal_threshold,
            "auto_confidence_floor": policy.auto_confidence_floor,
            "always_gate_risk_profile": policy.always_gate_risk_profile,
            "latency_budget_ms": policy.latency_budget_ms,
            "require_explicit_mandate": False,
        }
        assert version.sha256 == hashlib.sha256(
            canonical_json(canonical).encode()
        ).hexdigest()
        assert version.label == "ASK"

    def test_version_is_deterministic(self) -> None:
        policy = PolicySettings(mode=PermissionMode.ASK)
        assert effective_policy_version(policy) == effective_policy_version(policy)

    def test_different_mode_hashes_differently(self) -> None:
        ask = effective_policy_version(PolicySettings(mode=PermissionMode.ASK))
        auto = effective_policy_version(PolicySettings(mode=PermissionMode.AUTO))
        assert ask.sha256 != auto.sha256
        assert ask.label != auto.label

    def test_lockdown_forces_strict(self) -> None:
        policy = PolicySettings(mode=PermissionMode.LOCKDOWN)
        assert require_explicit_mandate(policy) is True
        # The forced value is what the hash sees: a LOCKDOWN policy whose
        # flag was never set still hashes with strictness on.
        version = effective_policy_version(policy)
        canonical = {
            "mode": "LOCKDOWN",
            "anti_goal_threshold": policy.anti_goal_threshold,
            "auto_confidence_floor": policy.auto_confidence_floor,
            "always_gate_risk_profile": policy.always_gate_risk_profile,
            "latency_budget_ms": policy.latency_budget_ms,
            "require_explicit_mandate": True,
        }
        assert version.sha256 == hashlib.sha256(
            canonical_json(canonical).encode()
        ).hexdigest()

    def test_default_policy_is_not_strict(self) -> None:
        assert require_explicit_mandate(PolicySettings()) is False


class TestMandateValidation:
    """Construction refuses values that would make the record a lie."""

    def test_empty_requester_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="kind and id"):
            RequesterAsserted(kind="", id="alice")
        with pytest.raises(ValueError, match="kind and id"):
            RequesterAsserted(kind="cli", id="  ")

    def test_negative_budget_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="budget"):
            Scope(budget=-1)

    def test_non_asserted_assurance_is_rejected(self) -> None:
        kwargs: dict[str, Any] = {
            "requester_asserted": RequesterAsserted(kind="cli", id="operator"),
            "basis": MandateBasis.EXPLICIT,
            "policy_version": PolicyVersion(sha256="f" * 64, label="ask"),
            # Not a v0 value: the check lives in __post_init__, and
            # construction must fail even though the field's type says
            # otherwise (the dict unpacks past the Literal on purpose).
            "identity_assurance": "authenticated",
        }
        with pytest.raises(ValueError, match="asserted"):
            Mandate(**kwargs)

    def test_secret_shaped_requester_id_is_redacted(self) -> None:
        mandate = explicit_mandate(
            kind="api",
            requester_id="sk-proj-aaaaaaaaaaaaaaaaaaaa",
            policy=PolicySettings(),
        )
        payload = mandate.granted_payload()
        assert payload["requester_asserted"]["id"] != "sk-proj-aaaaaaaaaaaaaaaaaaaa"
        assert "sk-proj" not in payload["requester_asserted"]["id"]


class TestImplicitMandate:
    def test_implicit_mandate_shape(self) -> None:
        policy = PolicySettings(mode=PermissionMode.ASK)
        mandate = implicit_mandate(policy)
        assert mandate.basis is MandateBasis.IMPLICIT
        assert mandate.requester_asserted == RequesterAsserted(
            kind="runtime", id="implicit"
        )
        assert mandate.policy_version == effective_policy_version(policy)
        payload = mandate.granted_payload(session_id=None)
        assert payload["basis"] == "implicit"
        assert payload["identity_assurance"] == "asserted"


class TestCountBases:
    """Basis counts are three facts, never one coverage number."""

    def test_counts_are_separate(self) -> None:
        def granted(basis: str, requester: dict[str, str]) -> LedgerEvent:
            return _event(
                EventType.MANDATE_GRANTED,
                v=1,
                session_id=None,
                requester_asserted=requester,
                identity_assurance="asserted",
                basis=basis,
                policy_version="0" * 64,
                policy_label="ask",
                scope={"workspace": None, "permission_mode": "ask", "budget": None},
            )

        events: list[LedgerEvent] = [
            granted("explicit", {"kind": "cli", "id": "operator"}),
            granted("inferred", {"kind": "api", "id": "alice"}),
            granted("implicit", {"kind": "runtime", "id": "implicit"}),
            granted("implicit", {"kind": "runtime", "id": "implicit"}),
            _event(
                EventType.MANDATE_REFUSED,
                v=1,
                session_id=None,
                requester_asserted={"kind": "api", "id": "alice"},
                reason="require_explicit_mandate",
                policy_version="0" * 64,
            ),
        ]
        counts = count_bases(events)
        assert counts.explicit == 1
        assert counts.inferred == 1
        assert counts.implicit == 2
        assert counts.refused == 1
        # Implicit is not coverage: folding it in would claim 4 grants
        # where only one mandate was ever explicitly asserted.
        assert counts.implicit != 0

    def test_grant_without_basis_is_counted_nowhere(self) -> None:
        events = [
            _event(
                EventType.MANDATE_GRANTED,
                v=1,
                session_id=None,
                requester_asserted={"kind": "cli", "id": "operator"},
                policy_version="0" * 64,
                # No basis: not evidence under v1.
            )
        ]
        assert count_bases(events) == MandateCounts()

    def test_non_mandate_events_are_ignored(self) -> None:
        events = [_event(EventType.TASK_REQUESTED, request={"goal": "x"})]
        assert count_bases(events) == MandateCounts()


class TestHeadMandateSummary:
    def test_summary_names_basis_requester_policy_workspace(self) -> None:
        event = _event(
            EventType.MANDATE_GRANTED,
            v=1,
            session_id=None,
            requester_asserted={"kind": "cli", "id": "operator"},
            identity_assurance="asserted",
            basis="explicit",
            policy_version="0" * 64,
            policy_label="ask",
            scope={"workspace": "/tmp/ws", "permission_mode": "ask", "budget": 10},
        )
        summary = head_mandate_summary([event])
        assert summary is not None
        assert "basis=explicit" in summary
        assert "requester=cli:operator" in summary
        assert "policy=ask" in summary
        assert "workspace=/tmp/ws" in summary

    def test_no_grant_means_no_summary(self) -> None:
        event = _event(EventType.TASK_REQUESTED, request={"goal": "x"})
        assert head_mandate_summary([event]) is None
        assert head_mandate_summary([]) is None


class TestSubmitBehaviour:
    """End-to-end submit: head grant, implicit default, strict refusal."""

    async def test_explicit_mandate_lands_as_head(self, runtime: Runtime) -> None:
        mandate = explicit_mandate(
            kind="cli", requester_id="operator", policy=runtime.settings.policy
        )
        cid = await runtime.submit("do something", mandate=mandate)
        events = await runtime.ledger.read_correlation(cid)
        assert events[0].event_type is EventType.MANDATE_GRANTED
        assert events[0].state_version == 1
        payload = events[0].payload
        assert payload["basis"] == "explicit"
        assert payload["requester_asserted"] == {"kind": "cli", "id": "operator"}
        assert payload["policy_version"] == effective_policy_version(
            runtime.settings.policy
        ).sha256
        assert events[1].event_type is EventType.TASK_REQUESTED

    async def test_no_mandate_submits_implicit(self, runtime: Runtime) -> None:
        """Backward compatibility: every old call site submits as implicit."""
        cid = await runtime.submit("do something")
        events = await runtime.ledger.read_correlation(cid)
        assert events[0].event_type is EventType.MANDATE_GRANTED
        assert events[0].payload["basis"] == "implicit"
        assert events[1].event_type is EventType.TASK_REQUESTED

    async def test_strict_mode_refuses_implicit_in_lockdown(
        self, lockdown_runtime: Runtime
    ) -> None:
        with pytest.raises(PaaError) as excinfo:
            await lockdown_runtime.submit("do something")
        assert excinfo.value.details["reason"] == "require_explicit_mandate"
        refused = await lockdown_runtime.ledger.events_since(
            datetime(1970, 1, 1, tzinfo=UTC),
            event_types=[EventType.MANDATE_REFUSED],
        )
        assert len(refused) == 1
        payload = refused[0].payload
        assert payload["reason"] == "require_explicit_mandate"
        assert payload["v"] == 1
        assert payload["requester_asserted"] == {"kind": "runtime", "id": "implicit"}
        # The lineage the exception points at is the refusal lineage.
        assert (
            str(refused[0].correlation_id)
            == excinfo.value.details["refusal_correlation_id"]
        )

    async def test_strict_mode_accepts_explicit_in_lockdown(
        self, lockdown_runtime: Runtime
    ) -> None:
        mandate = explicit_mandate(
            kind="cli", requester_id="operator", policy=lockdown_runtime.settings.policy
        )
        cid = await lockdown_runtime.submit("do something", mandate=mandate)
        events = await lockdown_runtime.ledger.read_correlation(cid)
        assert events[0].event_type is EventType.MANDATE_GRANTED
        assert events[0].payload["basis"] == "explicit"

    async def test_stale_policy_version_refuses(self, runtime: Runtime) -> None:
        """Policy changed after the mandate was created -> event, not silent."""
        stale = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
        )
        with pytest.raises(PaaError) as excinfo:
            await runtime.submit("do something", mandate=stale)
        assert excinfo.value.details["reason"] == "policy_changed"
        refused = await runtime.ledger.events_since(
            datetime(1970, 1, 1, tzinfo=UTC),
            event_types=[EventType.MANDATE_REFUSED],
        )
        assert len(refused) == 1
        assert refused[0].payload["reason"] == "policy_changed"
        assert refused[0].payload["policy_version"] == stale.policy_version.sha256

    async def test_refusal_lineage_is_not_a_task(self, runtime: Runtime) -> None:
        """A refused lineage carries no TASK_REQUESTED — no work proceeded."""
        stale = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
        )
        with pytest.raises(PaaError) as exc:
            await runtime.submit("do something", mandate=stale)
        refused_cid = exc.value.details["refusal_correlation_id"]
        events = await runtime.ledger.read_correlation(refused_cid)
        assert [e.event_type for e in events] == [EventType.MANDATE_REFUSED]

    async def test_inferred_basis_counts_separately_after_submit(
        self, runtime: Runtime
    ) -> None:
        mandate = Mandate(
            requester_asserted=RequesterAsserted(kind="api", id="alice"),
            basis=MandateBasis.INFERRED,
            policy_version=effective_policy_version(runtime.settings.policy),
        )
        cid = await runtime.submit("do something", mandate=mandate)
        events = await runtime.ledger.read_correlation(cid)
        counts = count_bases(events)
        assert counts.inferred == 1
        assert counts.explicit == 0
        assert counts.implicit == 0


class TestOrchestratorHeadEmission:
    """The orchestrator alone writes the grant before the request."""

    async def test_mandate_emitted_before_task_requested(
        self, ledger: LedgerStore
    ) -> None:
        orchestrator = ChiefOrchestrator(ledger)
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
        )
        cid = await orchestrator.submit(TaskRequest(goal="do something", mandate=mandate))
        events = await ledger.read_correlation(cid)
        assert [e.event_type for e in events[:2]] == [
            EventType.MANDATE_GRANTED,
            EventType.TASK_REQUESTED,
        ]
        assert events[0].payload["basis"] == "explicit"

    async def test_no_mandate_means_no_head_event(self, ledger: LedgerStore) -> None:
        """A request that bypassed the runtime carries no mandate event."""
        orchestrator = ChiefOrchestrator(ledger)
        cid = await orchestrator.submit(TaskRequest(goal="do something"))
        events = await ledger.read_correlation(cid)
        assert events[0].event_type is EventType.TASK_REQUESTED


class TestTheToolCallLimit:
    """P2-4: the mandate scope carries the per-run tool-call quota.

    Golden-safe additive, exactly the ``pipelines`` precedent: emitted
    only when the grant set it, absent otherwise, never a null widening
    the golden shape.
    """

    def test_a_set_limit_rides_the_scope_payload(self) -> None:
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
            workspace="/tmp/ws",
            tool_call_limit=25,
        )
        payload = mandate.granted_payload(session_id=None)
        assert payload["scope"]["tool_call_limit"] == 25

    def test_an_unset_limit_leaves_the_golden_scope_unchanged(self) -> None:
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
            workspace="/tmp/ws",
        )
        payload = mandate.granted_payload(session_id=None)
        assert "tool_call_limit" not in payload["scope"]
        assert payload["scope"] == {
            "workspace": "/tmp/ws",
            "permission_mode": "ASK",
            "budget": None,
        }

    def test_a_negative_limit_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="tool_call_limit"):
            Scope(tool_call_limit=-1)


def _delegated_mandate(scope: Scope) -> Mandate:
    """A mandate carrying exactly the scope it is given."""
    return Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="operator"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="f" * 64, label="ask"),
        scope=scope,
    )


class TestDelegatedAuthorityScope:
    """W1: the delegated-authority scope fields ride the payload additively.

    Golden-safe, exactly the ``pipelines`` / ``tool_call_limit`` /
    ``cost_ceiling_usd`` precedent: emitted only when set, absent otherwise,
    never a null widening the golden shape, ``v`` staying 1.
    """

    def test_full_delegated_scope_round_trips_through_the_payload(self) -> None:
        scope = Scope(
            workspace="/tmp/ws",
            permission_mode="ASK",
            budget=10,
            pipelines=("code",),
            tool_call_limit=25,
            cost_ceiling_usd=1.5,
            delegated_write_domains=("workspace",),
            allowed_capabilities=("refactor", "test-fix"),
            max_delegated_children=2,
            max_delegation_depth=3,
            child_wall_clock_seconds=600,
            child_token_budget=50_000,
            spend_ceiling_usd=12.5,
            spend_enforcement="paa",
            spawn_children=True,
            max_retries=1,
            resume_policy="park",
            expires_at="2026-12-31T23:59:59Z",
        )
        payload = _delegated_mandate(scope).granted_payload(session_id=None)
        # Every new key rides additively after the golden ones — the exact
        # additive shape, pinned key-for-key.
        assert payload["scope"] == {
            "workspace": "/tmp/ws",
            "permission_mode": "ASK",
            "budget": 10,
            "pipelines": ["code"],
            "tool_call_limit": 25,
            "cost_ceiling_usd": 1.5,
            "delegated_write_domains": ["workspace"],
            "allowed_capabilities": ["refactor", "test-fix"],
            "max_delegated_children": 2,
            "max_delegation_depth": 3,
            "child_wall_clock_seconds": 600,
            "child_token_budget": 50_000,
            "spend_ceiling_usd": 12.5,
            "spend_enforcement": "paa",
            "spawn_children": True,
            "max_retries": 1,
            "resume_policy": "park",
            "expires_at": "2026-12-31T23:59:59Z",
        }
        assert payload["v"] == MANDATE_SCHEMA_VERSION == 1
        # Reader parity: a v1 reader reconstructs the very same Scope.
        assert _scope_from_payload(payload["scope"]) == scope

    def test_delegated_keys_are_appended_after_the_golden_keys(self) -> None:
        """Field order in the emitted dict is stable: golden keys first,
        delegated keys appended in field order — canonical determinism."""
        scope = Scope(
            delegated_write_domains=("workspace",),
            allowed_capabilities=("refactor",),
            max_delegated_children=2,
            max_delegation_depth=3,
            child_wall_clock_seconds=600,
            child_token_budget=50_000,
            spend_ceiling_usd=12.5,
            spend_enforcement="paa",
            spawn_children=True,
            max_retries=1,
            resume_policy="park",
            expires_at="2026-12-31T23:59:59Z",
        )
        payload = _delegated_mandate(scope).granted_payload(session_id=None)
        assert list(payload["scope"]) == [
            "workspace",
            "permission_mode",
            "budget",
            *DELEGATED_SCOPE_KEYS,
        ]

    def test_unset_delegated_fields_leave_the_golden_scope_unchanged(self) -> None:
        mandate = explicit_mandate(
            kind="cli",
            requester_id="operator",
            policy=PolicySettings(mode=PermissionMode.ASK),
            workspace="/tmp/ws",
        )
        payload = mandate.granted_payload(session_id=None)
        assert payload["scope"] == {
            "workspace": "/tmp/ws",
            "permission_mode": "ASK",
            "budget": None,
        }
        for key in DELEGATED_SCOPE_KEYS:
            assert key not in payload["scope"]

    def test_spawn_children_true_is_emitted_and_false_is_omitted(self) -> None:
        false_mandate = _delegated_mandate(
            Scope(delegated_write_domains=("workspace",))
        )
        assert "spawn_children" not in false_mandate.granted_payload()["scope"]
        true_mandate = _delegated_mandate(
            Scope(delegated_write_domains=("workspace",), spawn_children=True)
        )
        payload = true_mandate.granted_payload()["scope"]
        assert payload["spawn_children"] is True

    def test_delegated_spend_ceiling_is_rounded_to_stable_precision(self) -> None:
        """Same operator intent, float noise apart — one payload, one hash."""
        clean = _delegated_mandate(Scope(spend_ceiling_usd=10.0)).granted_payload()
        noisy = _delegated_mandate(
            Scope(spend_ceiling_usd=10.0000000001)
        ).granted_payload()
        assert clean["scope"]["spend_ceiling_usd"] == 10.0
        assert clean["scope"] == noisy["scope"]

    def test_old_payload_without_delegated_keys_reads_back_with_defaults(self) -> None:
        """Back-compat reader: a pre-delegation payload parses unchanged."""
        old_payload = {"workspace": "/tmp/ws", "permission_mode": "ASK", "budget": 10}
        scope = _scope_from_payload(old_payload)
        assert scope == Scope(workspace="/tmp/ws", permission_mode="ASK", budget=10)
        assert scope.delegated_write_domains == ()
        assert scope.allowed_capabilities == ()
        assert scope.spawn_children is False
        assert scope.max_delegated_children is None
        assert scope.max_delegation_depth is None
        assert scope.child_wall_clock_seconds is None
        assert scope.child_token_budget is None
        assert scope.spend_ceiling_usd is None
        assert scope.spend_enforcement is None
        assert scope.max_retries is None
        assert scope.resume_policy is None
        assert scope.expires_at is None

    def test_partial_old_payload_reads_back_with_defaults_per_key(self) -> None:
        """A payload may carry any subset of the delegated keys — the
        reader fills only the gaps (tolerant like ``head_mandate_summary``)."""
        scope = _scope_from_payload(
            {
                "workspace": None,
                "permission_mode": "ask",
                "budget": None,
                "delegated_write_domains": ["workspace"],
                "resume_policy": "park",
            }
        )
        assert scope.delegated_write_domains == ("workspace",)
        assert scope.resume_policy == "park"
        assert scope.allowed_capabilities == ()
        assert scope.max_retries is None


class TestDelegatedAuthorityValidation:
    """Construction refuses delegated values that would make the record a lie."""

    def test_uppercase_domain_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="delegated_write_domains"):
            Scope(delegated_write_domains=("Workspace",))

    def test_path_shaped_domain_is_rejected(self) -> None:
        """A domain is a token from the enforcement vocabulary, not a path."""
        with pytest.raises(ValueError, match="delegated_write_domains"):
            Scope(delegated_write_domains=("../etc",))
        with pytest.raises(ValueError, match="delegated_write_domains"):
            Scope(delegated_write_domains=("workspace/tmp",))

    def test_empty_and_whitespace_domains_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="delegated_write_domains"):
            Scope(delegated_write_domains=("",))
        with pytest.raises(ValueError, match="delegated_write_domains"):
            Scope(delegated_write_domains=("workspace", " "))

    def test_uppercase_or_spaced_capability_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="allowed_capabilities"):
            Scope(allowed_capabilities=("Refactor",))
        with pytest.raises(ValueError, match="allowed_capabilities"):
            Scope(allowed_capabilities=("test fix",))

    def test_zero_or_negative_fanout_bounds_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_delegated_children"):
            Scope(max_delegated_children=0)
        with pytest.raises(ValueError, match="max_delegation_depth"):
            Scope(max_delegation_depth=-1)

    def test_zero_wall_clock_and_token_budgets_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="child_wall_clock_seconds"):
            Scope(child_wall_clock_seconds=0)
        with pytest.raises(ValueError, match="child_token_budget"):
            Scope(child_token_budget=0)

    def test_zero_or_non_finite_spend_ceiling_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="spend_ceiling_usd"):
            Scope(spend_ceiling_usd=0.0)
        with pytest.raises(ValueError, match="spend_ceiling_usd"):
            Scope(spend_ceiling_usd=float("nan"))

    def test_spend_enforcement_without_a_ceiling_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="spend_enforcement"):
            Scope(spend_enforcement="paa")

    def test_unknown_spend_enforcement_authority_is_rejected(self) -> None:
        # The dispatcher's internal spelling is ``"provider"``; the ledger's
        # recorded vocabulary is the spec's — "provider_side" — and the
        # record refuses the shorthand, or two spellings of one fact drift.
        with pytest.raises(ValueError, match="spend_enforcement"):
            Scope(spend_ceiling_usd=5.0, spend_enforcement="provider")

    def test_negative_max_retries_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="max_retries"):
            Scope(max_retries=-1)

    def test_unknown_resume_policy_is_rejected(self) -> None:
        # The manifests' ``resume`` values ("ledger-replay",
        # "vendor-session") name result recoverability, not interruption
        # policy — a different fact, and not this field's vocabulary.
        with pytest.raises(ValueError, match="resume_policy"):
            Scope(resume_policy="ledger-replay")

    def test_unparseable_expires_at_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="ISO-8601"):
            Scope(expires_at="not-a-date")

    def test_naive_expires_at_is_rejected(self) -> None:
        """A wall-clock time with no zone is not an instant."""
        with pytest.raises(ValueError, match="timezone-aware"):
            Scope(expires_at="2026-12-31T23:59:59")

    def test_timezone_aware_expires_at_is_accepted(self) -> None:
        scope = Scope(expires_at="2026-12-31T23:59:59Z")
        payload = _delegated_mandate(scope).granted_payload()["scope"]
        assert payload["expires_at"] == "2026-12-31T23:59:59Z"


#: One mutating step every plan below proposes — the effect the per-call gate
#: judges. ``mv`` is the honest probe: it mutates (READ_ONLY's mutation scan
#: refuses it), it is not irreversible (SAFE's scan does not), and it carries
#: no declared permission (the grant matrix is not consulted either way).
_MUTATING_STEP = "mv notes.txt archive/notes.txt"

#: One benign step — allowed under every mode; used where the run must
#: complete so the assertions can name what the resume did to the *grant*.
_BENIGN_STEP = "read the notes"


def _gate_orchestrator(
    ledger: LedgerStore,
    *,
    mode: PermissionMode,
    plan_step: str,
    policy_profile: Any = None,
) -> ChiefOrchestrator:
    """One process's orchestrator, built under the live policy ``mode``.

    The class-3 shape (retry after a policy change): the planner is a fake
    that always proposes one step carrying ``plan_step``, and the policy slot
    carries the REAL :class:`PolicyRiskAgent` constructed under the live
    mode — exactly how ``Runtime.build`` constructs it
    (src/paa/runtime.py:1370-1377) and how the run's context is minted
    (``ChiefOrchestrator._context_for`` reads the construction-time mode,
    src/paa/agents/orchestrator.py:725-733). A second orchestrator on the same
    ledger is a restarted process whose policy differs from the one the
    lineage's grant was minted under.
    """
    planner = _FakeAgent(
        AgentRole.STRATEGIC_PLANNER,
        {
            "execution_steps": [{"index": 0, "action": plan_step}],
            "step_requirements": {},
        },
    )
    return _orchestrator(
        ledger,
        permission_mode=mode,
        policy_profile=policy_profile,
        planner=planner,
        policy=PolicyRiskAgent(settings=PolicySettings(mode=mode)),
    )


async def _submit_under(
    ledger: LedgerStore, grant_mode: PermissionMode, *, basis: Mandate | None = None
) -> tuple[Any, dict[str, Any]]:
    """Submit one task under ``grant_mode`` and return (cid, grant payload).

    The grant-time policy is ``PolicySettings(mode=grant_mode)`` — the
    mandate's ``policy_version`` is stamped under it, exactly what the
    runtime's submit door does (src/paa/runtime.py:400-413) before the
    orchestrator persists the grant as the lineage head.
    """
    mandate = basis if basis is not None else explicit_mandate(
        kind="cli", requester_id="operator", policy=PolicySettings(mode=grant_mode)
    )
    orch = _gate_orchestrator(
        ledger, mode=grant_mode, plan_step=_MUTATING_STEP
    )
    cid = await orch.submit(TaskRequest(goal="tidy the notes", mandate=mandate))
    events = await ledger.read_correlation(cid)
    grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
    assert len(grants) == 1, "submit mints exactly one grant"
    return cid, grants[0].payload


class TestResumeAfterPolicyChange:
    """Spec §6.3 class 3 — retry after an authorization/policy change.

    The fault: a task is granted under one effective policy; the policy
    changes; the lineage is then resumed or redelivered (a crash + sweep
    requeue, or a queue redelivery) and driven by a process built under the
    NEW policy. What governs the continued work?

    The decided semantics (see the module docstring in
    src/paa/ledger/mandate.py and the W3-IMPL-04 report): the resumed run
    continues under its ORIGINAL grant — the authority trail (the head
    ``MANDATE_GRANTED`` bytes) is never rewritten, and redelivery mints no
    new grant — while every per-call check runs under the CURRENT policy, so
    an effect the new policy denies is refused at the enforcement boundary
    despite the old grant. The alternative semantics (re-validate the grant's
    policy version at resume, or run the per-call checks under the grant's
    recorded posture) are what these tests exist to keep out: each one names
    the decision it pins.
    """

    async def test_resumed_run_keeps_the_grant_bytes_under_a_changed_policy(
        self, ledger: LedgerStore
    ) -> None:
        """(a) The authority trail does not rewrite when the policy changes.

        Grant under ASK, policy changes to SAFE, the lineage is driven by a
        process built under SAFE: the run completes, and the grant is
        byte-identical to what submit wrote — still stamped with the OLD
        policy's hash, now stale relative to the live policy. The resume ran
        anyway: the decision is resume-under-grant, not re-validation, and
        nothing in the resume path mints a new grant or a refusal for a grant
        the OLD policy already authorised.
        """
        cid, grant_before = await _submit_under(ledger, PermissionMode.ASK)

        orch_v2 = _gate_orchestrator(
            ledger, mode=PermissionMode.SAFE, plan_step=_MUTATING_STEP
        )
        outcome = await orch_v2.run(cid)
        assert outcome.phase is TaskPhase.COMMITTED

        events = await ledger.read_correlation(cid)
        grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
        assert len(grants) == 1
        assert grants[0].payload == grant_before, "the authority trail rewrote"
        assert grants[0].payload["policy_version"] == effective_policy_version(
            PolicySettings(mode=PermissionMode.ASK)
        ).sha256
        # Stale relative to the live policy — and the resume did not care:
        # that is the resume-under-grant decision, not an oversight.
        assert grants[0].payload["policy_version"] != effective_policy_version(
            PolicySettings(mode=PermissionMode.SAFE)
        ).sha256
        assert not [
            e for e in events if e.event_type is EventType.MANDATE_REFUSED
        ]
        # What ``paa doctor`` counts for the lineage is unchanged by the resume.
        assert count_bases(events).explicit == 1

    async def test_newly_denied_action_is_refused_at_enforcement_despite_the_grant(
        self, ledger: LedgerStore
    ) -> None:
        """(b) The old grant never loosens the gate: the live policy refuses.

        The grant allowed the mutating step under AUTO; the policy tightened
        to READ_ONLY before the redelivery. The resumed run's per-call gate
        consults the CURRENT mode, so the step the grant allowed is refused
        with ``POLICY_BLOCKED`` — before any execution. The refusal is at the
        enforcement boundary, NOT a mandate re-refusal: no ``MANDATE_REFUSED``
        is minted and the grant bytes are unchanged. (If the resume instead
        ran under the grant's recorded posture — the wrong semantics — this
        task would commit and this test would fail.)
        """
        cid, grant_before = await _submit_under(ledger, PermissionMode.AUTO)

        orch_v2 = _gate_orchestrator(
            ledger, mode=PermissionMode.READ_ONLY, plan_step=_MUTATING_STEP
        )
        outcome = await orch_v2.run(cid)
        assert outcome.phase is TaskPhase.BLOCKED

        events = await ledger.read_correlation(cid)
        kinds = [e.event_type for e in events]
        assert kinds.count(EventType.POLICY_BLOCKED) == 1
        # New effects are refused, not merely discouraged: the worker never ran.
        assert EventType.EXECUTION_STARTED not in kinds
        # The refusal is the gate's, not a re-authorisation decision on the grant.
        assert EventType.MANDATE_REFUSED not in kinds
        grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
        assert grants[0].payload == grant_before
        blocked = next(e for e in events if e.event_type is EventType.POLICY_BLOCKED)
        assert "mutating operation under READ_ONLY" in blocked.payload["reason"]

    async def test_redelivery_mints_no_new_grant_under_a_changed_policy(
        self, ledger: LedgerStore
    ) -> None:
        """(c) Redelivery mints no grant — widened or otherwise.

        Granted under the tight READ_ONLY posture, the policy loosens to SAFE
        before the redelivery. The run is driven to completion, and the
        lineage still carries exactly the one grant submit wrote, byte for
        byte: neither the requeue nor the run re-stamps authority. (Whether
        the resumed run may execute a posture the grant denied is pinned
        separately below — it is the one guarantee still missing.)
        """
        cid, grant_before = await _submit_under(ledger, PermissionMode.READ_ONLY)

        orch_v2 = _gate_orchestrator(
            ledger, mode=PermissionMode.SAFE, plan_step=_MUTATING_STEP
        )
        await orch_v2.run(cid)

        events = await ledger.read_correlation(cid)
        grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
        assert len(grants) == 1, "redelivery minted a second grant"
        assert grants[0].payload == grant_before
        assert EventType.MANDATE_REFUSED not in [e.event_type for e in events]
        assert count_bases(events).explicit == 1

    @pytest.mark.xfail(
        reason=(
            "The resumed run's per-call posture follows the live mode only: "
            "ChiefOrchestrator._context_for (src/paa/agents/orchestrator.py:725-733) "
            "mints AgentContext.permission_mode from the construction-time mode and "
            "never bounds it by the persisted grant's scope.permission_mode — the "
            "dispatch view of the grant (_PersistedMandate) does not even carry the "
            "field. A grant recorded under read_only therefore widens to the live "
            "safe posture on redelivery: an authority upgrade the grant never gave. "
            "Promotion (NEED posted to COMMS): bound the minted mode by the grant's "
            "recorded posture at the _context_for boundary, then delete this pin and "
            "assert BLOCKED here — the run must stay inside its original mandate."
        ),
        strict=True,
    )
    async def test_a_loosened_policy_does_not_widen_the_grants_posture(
        self, ledger: LedgerStore
    ) -> None:
        """The one missing class-3 guarantee, pinned as a known gap.

        The honest semantics — a resumed run continues under its ORIGINAL
        mandate — means a posture the grant denied stays denied even when
        the current policy now allows it. The code does not guarantee this
        today: the per-call posture is the live mode alone. This test is the
        fail-first witness: it asserts the honest outcome and fails today;
        ``strict=True`` keeps the promotion loud (an XPASS means the bound
        landed and this pin must be replaced by the plain assertion).
        """
        cid, _grant_before = await _submit_under(ledger, PermissionMode.READ_ONLY)

        orch_v2 = _gate_orchestrator(
            ledger, mode=PermissionMode.SAFE, plan_step=_MUTATING_STEP
        )
        outcome = await orch_v2.run(cid)
        assert outcome.phase is TaskPhase.BLOCKED, (
            "a read_only grant must not execute a mutating step because the live "
            "policy loosened"
        )

    async def test_strict_mode_tightening_does_not_retro_refuse_a_resumed_grant(
        self, ledger: LedgerStore
    ) -> None:
        """The strictness check is a submit-time decision, not a resume one.

        The lineage was granted under AUTO with an implicit basis (legal
        then); the policy tightens to LOCKDOWN, which forces
        ``require_explicit_mandate``. The resumed run continues under the
        original grant: no ``MANDATE_REFUSED`` is minted retroactively —
        re-refusing would rewrite an authorisation decision the OLD policy
        already made — while the live LOCKDOWN posture still judges every
        new plan at the gate (a benign step is approved; a network step
        would be refused there). The strictness leg of class 3 is therefore
        pinned as resume-under-grant, with the per-call boundary holding the
        line the way (b) pins it.
        """
        cid, grant_before = await _submit_under(
            ledger,
            PermissionMode.AUTO,
            basis=implicit_mandate(PolicySettings(mode=PermissionMode.AUTO)),
        )

        orch_v2 = _gate_orchestrator(
            ledger, mode=PermissionMode.LOCKDOWN, plan_step=_BENIGN_STEP
        )
        outcome = await orch_v2.run(cid)
        assert outcome.phase is TaskPhase.COMMITTED

        events = await ledger.read_correlation(cid)
        assert EventType.MANDATE_REFUSED not in [e.event_type for e in events]
        grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
        assert len(grants) == 1
        assert grants[0].payload == grant_before
        assert count_bases(events).implicit == 1

    async def test_profile_tightening_to_ci_verify_only_refuses_at_the_run_door(
        self, ledger: LedgerStore
    ) -> None:
        """A profile change refuses the resume where work begins.

        The grant was minted with no profile configured; the process is
        rebuilt under ``ci_verify_only`` (whose mode is LOCKDOWN), and the
        resumed lineage hits the admission refusal the run door owns —
        before any planning, with the durable submission and the grant
        untouched. The refusal is terminal, replayable and named; it is not
        a mandate re-refusal, and it mints no fresh grant.
        """
        cid, grant_before = await _submit_under(ledger, PermissionMode.ASK)

        orch_v2 = _gate_orchestrator(
            ledger,
            mode=PermissionMode.LOCKDOWN,
            plan_step=_BENIGN_STEP,
            policy_profile=PolicyProfile.CI_VERIFY_ONLY,
        )
        outcome = await orch_v2.run(cid)
        assert outcome.phase is TaskPhase.BLOCKED

        events = await ledger.read_correlation(cid)
        kinds = [e.event_type for e in events]
        assert kinds.count(EventType.POLICY_BLOCKED) == 1
        assert EventType.PLAN_COMPILED not in kinds
        assert EventType.MANDATE_REFUSED not in kinds
        grants = [e for e in events if e.event_type is EventType.MANDATE_GRANTED]
        assert len(grants) == 1
        assert grants[0].payload == grant_before
