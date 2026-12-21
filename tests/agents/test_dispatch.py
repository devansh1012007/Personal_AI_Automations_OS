"""The deterministic dispatcher — assignment is code, refusal is data (ADR-0059).

Every test here corresponds to one gate or one honesty surface: capability,
scope, policy, concurrency, budget, the two registration refusals
(``TIER_OVERCLAIM``, ``UNKNOWN_BINDING``), the enforcement obligations'
named enforcer, and the expertise label the assignment must surface. No
model appears anywhere in the loop under test — that absence is the
property the module exists to guarantee.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from paa.agents.budget import BudgetLedger
from paa.agents.dispatch import (
    BINDING_UNVERIFIED,
    BUDGET_EXCEEDED,
    BUDGET_MISSING,
    BUILTIN_ROLE_REQUIRED_CAPABILITIES,
    CONCURRENCY_EXCEEDED,
    DELEGATION_DEPTH_EXCEEDED,
    DISPATCH_REFUSALS,
    ENVELOPE_EXCEEDED,
    MANIFEST_INCOMPATIBLE,
    MEDIATION_REFUSED,
    NO_CAPABLE_SUBAGENT,
    PACKAGE_DIGEST_MISMATCH,
    PACKAGE_REVOKED,
    POLICY_REFUSED,
    SCOPE_EXCEEDED,
    SCOPE_EXPIRED,
    TIER_REFUSED,
    UNTRUSTED_PACKAGE,
    DelegatedAuthority,
    DispatchMandate,
    DispatchRefusal,
    DispatchTask,
    SubagentAssignment,
    dispatch,
    intersect_authority,
)
from paa.agents.manifest import (
    TIER_OVERCLAIM,
    UNKNOWN_BINDING,
    SubagentManifest,
    SubagentRegistry,
    shipped_registry,
)
from paa.core.errors import PaaError
from paa.core.types import AgentRole, PolicyProfile
from paa.thread.errors import ThreadError
from paa.thread.harness import get_binding as _real_get_binding


def _manifest(**overrides: Any) -> SubagentManifest:
    """One coding-capable internal row, overridden per test."""
    base = SubagentManifest(
        id="worker",
        version="1",
        capabilities=frozenset({"refactor", "test-fix"}),
        harness_kind="internal",
        mediation_mode="in-process",
        evidence_tier="T2",
        resume="ledger-replay",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
    )
    return replace(base, **overrides)


def _mandate(**overrides: Any) -> DispatchMandate:
    """The plain grant: workspace writes admitted, five steps left."""
    base = DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({"workspace"}),
        budget_remaining=5,
    )
    return replace(base, **overrides)


def _task(**overrides: Any) -> DispatchTask:
    base = DispatchTask(task_id="t-1", required_capabilities=frozenset({"test-fix"}))
    return replace(base, **overrides)


class TestTheHappyPath:
    def test_a_capable_manifest_is_assigned_with_recorded_reasons(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "worker"
        assert decision.task_id == "t-1"
        assert decision.reasons  # recorded reasons are the journal's rows
        assert any("test-fix" in reason for reason in decision.reasons)
        assert registry.live_count("worker") == 1  # the slot the assignment took

    def test_release_frees_the_slot_for_the_next_dispatch(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        first = dispatch(_task(), registry, _mandate())
        assert isinstance(first, SubagentAssignment)
        registry.release("worker")
        assert registry.live_count("worker") == 0
        second = dispatch(_task(task_id="t-2"), registry, _mandate())
        assert isinstance(second, SubagentAssignment)

    def test_the_first_candidate_in_registry_order_wins_a_tie(self) -> None:
        """Two capable rows, equal on every gate: the sorted order decides."""
        registry = SubagentRegistry(rows=[_manifest(id="zzz"), _manifest(id="aaa")])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "aaa"

    def test_a_write_scope_free_manifest_runs_under_a_read_only_posture(self) -> None:
        """A critic under READ_ONLY is legitimate; the posture only gates writes."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="critic",
                    capabilities=frozenset({"review"}),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(
            _task(required_capabilities=frozenset({"review"})),
            registry,
            _mandate(policy=PolicyProfile.READ_ONLY),
        )
        assert isinstance(decision, SubagentAssignment)


class TestRefusals:
    def test_no_manifest_holds_the_required_capabilities(self) -> None:
        registry = SubagentRegistry(
            rows=[_manifest(id="reviewer", capabilities=frozenset({"review"}))]
        )
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT
        assert decision.manifest_id is None  # a property of the registry, not a row
        assert "test-fix" in decision.detail

    def test_an_empty_registry_refuses_with_no_capable_subagent(self) -> None:
        decision = dispatch(_task(), SubagentRegistry(), _mandate())
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT

    def test_write_scope_beyond_the_mandate_is_scope_exceeded(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(allowed_write_scope=frozenset()),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert decision.manifest_id == "worker"
        assert registry.live_count("worker") == 0  # a refusal takes no slot

    def test_a_read_only_posture_refuses_writing_work(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate(policy=PolicyProfile.READ_ONLY))
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == POLICY_REFUSED
        assert decision.manifest_id == "worker"

    def test_a_spent_concurrency_cap_is_concurrency_exceeded(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        first = dispatch(_task(), registry, _mandate())
        assert isinstance(first, SubagentAssignment)
        second = dispatch(_task(task_id="t-2"), registry, _mandate())
        assert isinstance(second, DispatchRefusal)
        assert second.reason == CONCURRENCY_EXCEEDED
        assert second.manifest_id == "worker"
        registry.release("worker")
        third = dispatch(_task(task_id="t-3"), registry, _mandate())
        assert isinstance(third, SubagentAssignment)

    def test_a_budget_shorter_than_the_task_is_budget_exceeded(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(steps_needed=2), registry, _mandate(budget_remaining=1)
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == BUDGET_EXCEEDED
        assert decision.manifest_id == "worker"

    def test_an_unbounded_budget_is_not_a_zero(self) -> None:
        """``None`` is the honest "unbounded" — a dispatch must not read it as spent."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(steps_needed=99), registry, _mandate(budget_remaining=None)
        )
        assert isinstance(decision, SubagentAssignment)
        assert any("unbounded" in reason for reason in decision.reasons)


class TestRegistrationRefusals:
    def test_tier_overclaim_is_refused_at_registration(self) -> None:
        """A command binding caps at T1; a manifest claiming T2 is refused."""
        overclaiming = _manifest(
            id="claude-code",
            harness_kind="command",
            binding_id="claude-code",
            mediation_mode="unmediated",
            evidence_tier="T2",
        )
        with pytest.raises(PaaError) as excinfo:
            SubagentRegistry(rows=[overclaiming])
        assert excinfo.value.details["reason"] == TIER_OVERCLAIM
        assert excinfo.value.details["evidence_tier_cap"] == "T1"

    def test_a_tier_at_or_below_the_cap_registers(self) -> None:
        modest = _manifest(
            id="claude-code",
            harness_kind="command",
            binding_id="claude-code",
            mediation_mode="unmediated",
            evidence_tier="T1",
        )
        registry = SubagentRegistry(rows=[modest])
        assert "claude-code" in registry.ids()

    def test_unknown_binding_is_refused_at_registration(self) -> None:
        ghost = _manifest(
            id="ghost",
            harness_kind="command",
            binding_id="cursor",
            mediation_mode="unmediated",
        )
        with pytest.raises(PaaError) as excinfo:
            SubagentRegistry(rows=[ghost])
        assert excinfo.value.details["reason"] == UNKNOWN_BINDING
        # The refusal lists what *is* registered, so the fix is one edit away.
        assert "fake-alpha" in str(excinfo.value)

    def test_an_external_row_without_a_binding_id_is_refused(self) -> None:
        # The shape rule bites at construction (the row cannot even exist unbound).
        with pytest.raises(PaaError, match="MUST bind a thread-harness row"):
            _manifest(id="unbound", harness_kind="command", binding_id=None)

    def test_an_internal_row_cannot_name_a_binding(self) -> None:
        # Same: the shape rule bites at construction.
        with pytest.raises(PaaError, match="names no harness binding"):
            _manifest(id="confused", binding_id="fake-alpha")

    def test_a_duplicate_id_is_refused(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        with pytest.raises(PaaError, match="already registered"):
            registry.register(_manifest(id="worker"))

    def test_concurrency_above_two_is_refused_by_the_row_shape(self) -> None:
        with pytest.raises(PaaError, match="never exceeds 2"):
            _manifest(concurrency_cap=3)


class TestTheShippedRegistry:
    def test_ships_the_internal_roles_and_the_three_external_rows(self) -> None:
        assert set(shipped_registry().ids()) == {
            "worker",
            "coding_specialist",
            "critic",
            "strategic_planner",
            "claude-code",
            "codex",
            "opencode",
        }

    def test_every_shipped_row_is_labelled(self) -> None:
        """The routing eval has not run: every capability is a claim, and the
        rows say so (ADR-0059 §3)."""
        assert all(
            manifest.expertise == "labelled" for manifest in shipped_registry().list()
        )

    def test_the_external_rows_sit_at_their_bindings_tier_cap(self) -> None:
        for manifest in shipped_registry().list():
            if manifest.harness_kind != "command":
                continue
            assert manifest.evidence_tier == "T1"
            assert manifest.binding_id in ("claude-code", "codex", "opencode")

    def test_an_external_row_dispatches_against_its_binding(self) -> None:
        """The whole chain, registry to binding: an external manifest
        registers only because its Task-B binding exists, and dispatches
        with its evidence tier intact."""
        registry = shipped_registry()
        decision = dispatch(
            _task(task_id="t-ext", required_capabilities=frozenset({"refactor"})),
            registry,
            _mandate(),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "claude-code"  # sorted order, deterministically
        assert decision.binding_id == "claude-code"
        assert decision.evidence_tier == "T1"


class TestEnforcementObligations:
    def test_internal_spend_is_paa_enforced(self) -> None:
        registry = SubagentRegistry(rows=[_manifest(spend_cap="internal-provider cap")])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.spend_enforced_by == "paa"
        assert decision.enforcement.spend_cap == "internal-provider cap"
        assert decision.enforcement.wall_clock_enforced_by == "paa"

    def test_external_spend_is_provider_enforced_and_named_as_such(self) -> None:
        """PAA sees no token counts from a vendor CLI (ADR-0060 §4): the
        assignment records the provider as the spend enforcer instead of
        implying PAA holds a dial it does not have."""
        registry = shipped_registry()
        decision = dispatch(
            _task(required_capabilities=frozenset({"refactor"})),
            registry,
            _mandate(),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.spend_enforced_by == "provider"
        assert "provider-enforced" in (decision.enforcement.spend_cap or "")
        assert decision.enforcement.wall_clock_enforced_by == "paa"
        assert decision.enforcement.wall_clock_limit_s == 1800


class TestExpertiseSurfacing:
    def test_labelled_expertise_is_surfaced_with_its_honesty_note(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.expertise == "labelled"
        assert any("claim" in reason for reason in decision.reasons)

    def test_evaluated_expertise_is_surfaced_as_earned(self) -> None:
        registry = SubagentRegistry(rows=[_manifest(expertise="evaluated")])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.expertise == "evaluated"
        assert any("earned" in reason for reason in decision.reasons)


class TestDeterministicFallback:
    def test_a_later_candidate_is_tried_when_the_first_fails_a_gate(self) -> None:
        """A narrower mandate must not starve a manifest that fits it: the
        dispatcher walks the candidates, and the first that passes every
        gate wins."""
        registry = SubagentRegistry(
            rows=[
                _manifest(id="aaa-greedy"),
                _manifest(id="zzz-frugal", write_scope=frozenset()),
            ]
        )
        decision = dispatch(
            _task(),
            registry,
            _mandate(allowed_write_scope=frozenset()),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz-frugal"

    def test_when_every_candidate_fails_the_first_failure_is_returned(self) -> None:
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa"), _manifest(id="zzz")]
        )
        decision = dispatch(
            _task(), registry, _mandate(allowed_write_scope=frozenset())
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert decision.manifest_id == "aaa"  # the first candidate's first failed gate


class TestDelegatedAuthorityGates:
    """An expressed delegated authority is the tighter grant: the manifest
    must fit inside its domains *and* its capabilities (spec §5.1)."""

    def _expressed(self, **overrides: Any) -> DispatchMandate:
        fields: dict[str, Any] = {
            "delegated_write_domains": frozenset({"workspace"}),
            "delegated_capabilities": frozenset({"refactor", "test-fix"}),
        }
        return _mandate(**{**fields, **overrides})

    def test_a_manifest_within_the_delegated_grant_is_assigned(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, self._expressed())
        assert isinstance(decision, SubagentAssignment)

    def test_capabilities_beyond_the_delegated_grant_are_scope_exceeded(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            self._expressed(delegated_capabilities=frozenset({"test-fix"})),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert "capabilities" in decision.detail
        assert registry.live_count("worker") == 0  # a refusal takes no slot

    def test_an_expressed_grant_with_no_capabilities_delegates_to_nothing(
        self,
    ) -> None:
        """Empty means none: a grant that names domains but no capabilities
        is fail-closed, not silently capability-unbounded."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            self._expressed(delegated_capabilities=frozenset()),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED

    def test_an_unexpressed_mandate_does_not_gate_capabilities(self) -> None:
        """The compatibility shape: both delegated sets empty means no
        delegated authority was expressed, so today's gates only apply."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)

    def test_a_caps_only_grant_refuses_workspace_writers(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(delegated_capabilities=frozenset({"refactor", "test-fix"})),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED

    def test_a_caps_only_grant_still_runs_a_read_only_manifest(self) -> None:
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="critic",
                    capabilities=frozenset({"review"}),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(
            _task(required_capabilities=frozenset({"review"})),
            registry,
            _mandate(delegated_capabilities=frozenset({"review"})),
        )
        assert isinstance(decision, SubagentAssignment)


class TestBudgetMissing:
    def test_an_external_row_without_a_budget_is_budget_missing(self) -> None:
        """``None`` is unbounded for internal rows only; an external harness
        with no budget is not unbounded, it is unnumbered."""
        registry = shipped_registry()
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
            ),
            registry,
            _mandate(budget_remaining=None),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == BUDGET_MISSING
        assert decision.manifest_id == "claude-code"
        assert registry.live_count("claude-code") == 0

    def test_internal_unbudgeted_is_the_named_compat_rule(self) -> None:
        """internal-unbudgeted-compat-v1: legacy in-process dispatch keeps
        today's None-means-unbounded behaviour, behind this tested rule."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(steps_needed=99), registry, _mandate(budget_remaining=None)
        )
        assert isinstance(decision, SubagentAssignment)
        assert any("unbounded" in reason for reason in decision.reasons)

    def test_the_refusal_vocabulary_orders_the_codes_in_gate_order(self) -> None:
        """Spec §5.3's numbered checks, as the vocabulary's own order.

        Adapted from the pre-§5.3 order (scope→policy→concurrency→budget,
        with the W1 gates trailing): scope/policy/budget/concurrency moved
        to their numbered positions (6, 7, 8, 9), and the four new codes
        took the positions of the checks that name them — schema/version
        (2), verified binding (4), the tier and mediation trust floor (5).
        Check (10) is real since WS3 (interop spec §7.4): a manifest bound
        to a specialist package is dispatched only through the answered
        trust check, and its three codes trail the gate order.
        """
        assert DISPATCH_REFUSALS == (
            NO_CAPABLE_SUBAGENT,  # (1) identity pin / (3) capability filter
            MANIFEST_INCOMPATIBLE,  # (2) schema/version compatibility
            BINDING_UNVERIFIED,  # (4) harness kind + verified binding
            TIER_REFUSED,  # (5) the evidence-tier trust floor
            MEDIATION_REFUSED,  # (5) the mediation-mode trust demand
            SCOPE_EXCEEDED,  # (6) delegated domains + capabilities
            SCOPE_EXPIRED,  # (6, riding) the grant's expiry bound
            DELEGATION_DEPTH_EXCEEDED,  # (6, riding) the delegation shape
            ENVELOPE_EXCEEDED,  # (6, riding) the envelope overclaim
            POLICY_REFUSED,  # (7) the active policy profile
            BUDGET_EXCEEDED,  # (8) budget availability
            BUDGET_MISSING,  # (8) enforcement authority (unnumbered external)
            CONCURRENCY_EXCEEDED,  # (9) the manifest's concurrency reservation
            UNTRUSTED_PACKAGE,  # (10) package digest not a registered record
            PACKAGE_REVOKED,  # (10) the record is revoked since install
            PACKAGE_DIGEST_MISMATCH,  # (10) the record binds another manifest
        )


class TestEnvelopeBounds:
    """The grant's envelope bounds the manifest, never the reverse (spec
    §5.1): the assignment carries the intersection, and a manifest that
    declares beyond the grant's bound is an overclaim, refused."""

    def test_a_manifest_within_the_grant_wall_clock_dispatches(self) -> None:
        """min(600, 1200) = 600: the manifest's own tighter limit governs."""
        registry = SubagentRegistry(rows=[_manifest(wall_clock_limit_s=600)])
        decision = dispatch(
            _task(), registry, _mandate(child_wall_clock_seconds=1200)
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.wall_clock_limit_s == 600

    def test_an_overclaiming_candidate_loses_to_a_compliant_one(self) -> None:
        """The envelope gate is per-candidate: the 1800s row overclaims the
        600-second grant and is passed over; the 600s row wins, and the
        overclaimer's reservation (if any) is not held by the refusal."""
        registry = SubagentRegistry(
            rows=[
                _manifest(id="aaa-greedy", wall_clock_limit_s=1800),
                _manifest(id="zzz-modest", wall_clock_limit_s=600),
            ]
        )
        decision = dispatch(
            _task(), registry, _mandate(child_wall_clock_seconds=600)
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz-modest"
        assert decision.enforcement.wall_clock_limit_s == 600

    def test_a_manifest_beyond_the_grant_wall_clock_is_envelope_exceeded(
        self,
    ) -> None:
        """1800 declared against a 600-second grant is an overclaim: the
        child never starts, and the refusal names both numbers."""
        registry = shipped_registry()
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
            ),
            registry,
            _mandate(child_wall_clock_seconds=600),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == ENVELOPE_EXCEEDED
        assert decision.manifest_id == "claude-code"
        assert "1800" in decision.detail
        assert "600" in decision.detail
        assert registry.live_count("claude-code") == 0

    def test_grant_only_bounds_apply_when_the_manifest_declares_none(self) -> None:
        """``None`` on the manifest side is unbounded: the grant's bound is
        the only one, so it is the effective one."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(), registry, _mandate(child_wall_clock_seconds=900)
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.wall_clock_limit_s == 900

    def test_the_grant_ceiling_and_token_budget_ride_the_obligations(self) -> None:
        """The manifest's spend_cap is a note, not a number: the grant's
        ceiling is the binding numeric cap, and the token budget rides the
        obligations as v1-carried-and-journaled."""
        registry = SubagentRegistry(rows=[_manifest(spend_cap="provider cap note")])
        decision = dispatch(
            _task(),
            registry,
            _mandate(spend_ceiling_usd=12.5, child_token_budget=4000),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.spend_ceiling_usd == 12.5
        assert decision.enforcement.token_budget == 4000
        assert decision.enforcement.spend_cap == "provider cap note"

    def test_unset_envelope_bounds_stay_unbounded(self) -> None:
        """No grant bound, no manifest limit: ``None`` on both sides stays
        ``None`` — an honest unbounded, not a zero."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.enforcement.wall_clock_limit_s is None
        assert decision.enforcement.token_budget is None
        assert decision.enforcement.spend_ceiling_usd is None


class TestScopeExpired:
    _NOW = datetime(2026, 1, 1, tzinfo=UTC)

    def test_an_expired_mandate_is_refused(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(expires_at=self._NOW - timedelta(hours=1)),
            now=self._NOW,
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXPIRED
        assert decision.manifest_id == "worker"

    def test_a_mandate_expiring_later_dispatches(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(expires_at=self._NOW + timedelta(hours=1)),
            now=self._NOW,
        )
        assert isinstance(decision, SubagentAssignment)

    def test_a_naive_expiry_is_read_as_utc(self) -> None:
        """A zone-less stamp is not an instant; the gate normalises it the
        way the agent base normalises a replayed deadline."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(expires_at=datetime(2025, 12, 31)),
            now=self._NOW,
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXPIRED

    def test_an_unset_expiry_never_expires(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate(expires_at=None), now=self._NOW)
        assert isinstance(decision, SubagentAssignment)


class TestScopeExceededDetail:
    """The refusal detail names the bound that bit: when the delegated
    intersection refused the candidate, the delegated domains are in the
    detail — the journal shows which grant level refused, not just the
    profile ceiling's."""

    def test_a_delegated_domain_refusal_names_the_delegated_set(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(delegated_write_domains=frozenset({"docs"})),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert "'docs'" in decision.detail
        assert "delegated" in decision.detail

    def test_a_ceiling_only_refusal_does_not_claim_a_delegated_bound(self) -> None:
        """No delegated authority expressed: the detail stays about the
        granted scope and does not invent a delegated bound."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(), registry, _mandate(allowed_write_scope=frozenset())
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert "delegated" not in decision.detail


class TestExpressedAuthoritySurvivesAnEmptyIntersection:
    """An expressed grant stays fail-closed when the ceiling intersection
    empties it: the delegation gates gate on the grant's *word*, not on
    the intersected result (spec §5.1)."""

    def test_the_shape_gate_stays_active_on_an_expressed_empty_intersection(
        self,
    ) -> None:
        """Domains expressed, emptied by the ceiling, spawn_children false:
        a depth-2 candidate is refused by the delegation-shape gate, never
        silently passed as the legacy shape."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="relay",
                    capabilities=frozenset(),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(
            _task(required_capabilities=frozenset(), delegation_depth=2),
            registry,
            _mandate(delegated_write_domains_expressed=True, spawn_children=False),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == DELEGATION_DEPTH_EXCEEDED

    def test_depth_one_still_dispatches_under_an_expressed_empty_intersection(
        self,
    ) -> None:
        """The marker tightens, it does not forbid: depth 1 is the grant's
        own delegation and still dispatches."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="relay",
                    capabilities=frozenset(),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(
            _task(required_capabilities=frozenset(), delegation_depth=1),
            registry,
            _mandate(delegated_write_domains_expressed=True),
        )
        assert isinstance(decision, SubagentAssignment)

    def test_an_explicitly_empty_expressed_grant_admits_nothing_capable(
        self,
    ) -> None:
        """Expressed "delegates nothing" (the empty set, not an absent
        grant): a capable manifest is refused even though both gate sets
        came out empty."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(
                delegated_write_domains_expressed=True,
                delegated_capabilities=frozenset(),
            ),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED


class TestDelegationShape:
    def _expressed(self, **overrides: Any) -> DispatchMandate:
        fields: dict[str, Any] = {
            "delegated_write_domains": frozenset({"workspace"}),
            "delegated_capabilities": frozenset({"refactor", "test-fix"}),
        }
        return _mandate(**{**fields, **overrides})

    def test_depth_two_without_spawn_children_is_refused(self) -> None:
        """spawn_children is the master switch for a second level: a grant
        that did not affirmatively allow it does not beget delegation."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(delegation_depth=2),
            registry,
            self._expressed(spawn_children=False),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == DELEGATION_DEPTH_EXCEEDED

    def test_depth_one_is_the_grant_s_own_delegation(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(delegation_depth=1), registry, self._expressed(spawn_children=False)
        )
        assert isinstance(decision, SubagentAssignment)

    def test_max_delegation_depth_caps_the_chain(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(delegation_depth=3),
            registry,
            self._expressed(spawn_children=True, max_delegation_depth=2),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == DELEGATION_DEPTH_EXCEEDED
        assert "max_delegation_depth" in decision.detail

    def test_max_delegated_children_caps_the_live_fan_out(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(delegated_children_so_far=2),
            registry,
            self._expressed(spawn_children=True, max_delegated_children=2),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == DELEGATION_DEPTH_EXCEEDED
        assert "max_delegated_children" in decision.detail

    def test_the_shape_gate_sleeps_without_expressed_authority(self) -> None:
        """A mandate that expresses no delegated authority is not read as
        forbidding depth: the delegation graph's own ceilings still bound it."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(delegation_depth=9), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)


class TestBudgetReservation:
    """The ledger reservation is the enforcement point; the dispatcher
    reserves before the gates, releases on a refusal, and the assignment
    holds the reservation for the caller to reconcile."""

    def test_the_winners_reservation_is_held_for_reconciliation(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(budget_remaining=5),
            budget_ledger=ledger,
            invocation_key="t-1",
        )
        assert isinstance(decision, SubagentAssignment)
        assert ledger.remaining == 4  # reserved before launch, not yet reconciled

    def test_an_exhausted_ledger_refuses_budget_exceeded(self) -> None:
        ledger = BudgetLedger(total_steps=0)
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(budget_remaining=0),
            budget_ledger=ledger,
            invocation_key="t-1",
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == BUDGET_EXCEEDED
        assert registry.live_count("worker") == 0

    def test_a_refused_candidate_releases_its_reservation(self) -> None:
        """A scope-refused first candidate must not leak the allowance the
        second candidate needs."""
        ledger = BudgetLedger(total_steps=5)
        registry = SubagentRegistry(
            rows=[
                _manifest(id="aaa-greedy"),
                _manifest(id="zzz-frugal", write_scope=frozenset()),
            ]
        )
        decision = dispatch(
            _task(),
            registry,
            _mandate(budget_remaining=5, allowed_write_scope=frozenset()),
            budget_ledger=ledger,
            invocation_key="t-1",
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz-frugal"
        assert ledger.remaining == 4  # reserved once, by the winner only

    def test_a_ledger_without_a_key_is_a_caller_breach(self) -> None:
        with pytest.raises(ValueError, match="invocation_key"):
            dispatch(_task(), SubagentRegistry(rows=[_manifest()]), _mandate(),
                     budget_ledger=BudgetLedger(total_steps=5))

    def test_a_concurrency_refusal_releases_its_reservation(self) -> None:
        """Check (9) fires after the reserve; its refusal hands the
        allowance back so the lineage's budget is not starved by a child
        that never launched."""
        ledger = BudgetLedger(total_steps=5)
        registry = SubagentRegistry(rows=[_manifest()])
        first = dispatch(
            _task(), registry, _mandate(),
            budget_ledger=ledger, invocation_key="t-1",
        )
        assert isinstance(first, SubagentAssignment)
        assert ledger.remaining == 4  # reserved before launch
        second = dispatch(
            _task(task_id="t-2"), registry, _mandate(),
            budget_ledger=ledger, invocation_key="t-2",
        )
        assert isinstance(second, DispatchRefusal)
        assert second.reason == CONCURRENCY_EXCEEDED
        assert ledger.remaining == 4  # released: the refusal did not leak it


class TestIntersectAuthority:
    """The pure §5.1 intersection: a child may narrow, never broaden."""

    def test_an_unexpressed_parent_leaves_the_ceiling_governing(self) -> None:
        authority = intersect_authority(
            parent_write_domains=None,
            parent_capabilities=None,
            ceiling_write_domains=frozenset({"workspace"}),
            manifest_write_scope=frozenset({"workspace"}),
            manifest_capabilities=frozenset({"refactor"}),
        )
        assert authority.write_domains == frozenset({"workspace"})
        assert authority.child_write_domains == frozenset({"workspace"})
        assert authority.capabilities == frozenset()
        assert authority.child_capabilities == frozenset()

    def test_an_expressed_parent_is_intersected_with_the_ceiling(self) -> None:
        authority = intersect_authority(
            parent_write_domains=frozenset({"workspace", "docs"}),
            parent_capabilities=frozenset({"refactor", "test-fix"}),
            ceiling_write_domains=frozenset({"workspace"}),
        )
        assert authority.write_domains == frozenset({"workspace"})
        assert authority.write_domains <= {"workspace", "docs"}
        assert authority.capabilities == frozenset({"refactor", "test-fix"})

    def test_an_expressed_empty_parent_grants_nothing(self) -> None:
        """``None`` is "not expressed"; an empty set is an expressed
        "delegates nothing" — the mandate scope's own neutral."""
        authority = intersect_authority(
            parent_write_domains=frozenset(),
            parent_capabilities=None,
            ceiling_write_domains=frozenset({"workspace"}),
        )
        assert authority.write_domains == frozenset()

    def test_capability_ceilings_intersect_when_both_are_set(self) -> None:
        authority = intersect_authority(
            parent_write_domains=None,
            parent_capabilities=frozenset({"refactor", "review"}),
            ceiling_write_domains=frozenset({"workspace"}),
            ceiling_capabilities=frozenset({"refactor"}),
        )
        assert authority.capabilities == frozenset({"refactor"})

    def test_the_exercised_sets_are_the_gate_sets_narrowed_by_the_manifest(
        self,
    ) -> None:
        authority = intersect_authority(
            parent_write_domains=frozenset({"workspace", "docs"}),
            parent_capabilities=frozenset({"refactor", "test-fix", "review"}),
            ceiling_write_domains=frozenset({"workspace"}),
            manifest_write_scope=frozenset({"workspace"}),
            manifest_capabilities=frozenset({"refactor"}),
        )
        assert isinstance(authority, DelegatedAuthority)
        assert authority.child_write_domains == frozenset({"workspace"})
        assert authority.child_capabilities == frozenset({"refactor"})


class TestSelectionOrder:
    """Spec §5.3's numbered checks: each fires in its order, with its own
    code, and a refusal never starts a child (no slot is ever taken)."""

    def test_check_1_a_pinned_unknown_target_refuses_by_name(self) -> None:
        decision = dispatch(
            _task(preferred_manifest_id="ghost"),
            shipped_registry(),
            _mandate(),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT
        assert "ghost" in decision.detail
        assert decision.manifest_id == "ghost"

    def test_check_1_a_pinned_refused_target_never_falls_through(self) -> None:
        """The pin is the whole candidate set: another manifest that passes
        every gate must not win behind a refused pin (no silent
        fall-through, spec §5.3)."""
        registry = SubagentRegistry(
            rows=[
                _manifest(id="aaa-pinned"),
                _manifest(id="zzz-capable"),
            ]
        )
        decision = dispatch(
            _task(preferred_manifest_id="aaa-pinned"),
            registry,
            _mandate(allowed_write_scope=frozenset()),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert decision.manifest_id == "aaa-pinned"
        assert registry.live_count("zzz-capable") == 0

    def test_check_2_a_pinned_version_mismatch_refuses_without_fallthrough(
        self,
    ) -> None:
        registry = SubagentRegistry(
            rows=[
                _manifest(id="aaa-pinned", version="1"),
                _manifest(id="zzz-fresh", version="2"),
            ]
        )
        decision = dispatch(
            _task(preferred_manifest_id="aaa-pinned", pinned_version="2"),
            registry,
            _mandate(),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == MANIFEST_INCOMPATIBLE
        assert decision.manifest_id == "aaa-pinned"
        assert registry.live_count("zzz-fresh") == 0

    def test_check_2_an_unpinned_version_accepts_the_known_schema(self) -> None:
        """The documented rule: exact match only when the caller pins a
        version; otherwise every registry row is the one known schema."""
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa", version="1"), _manifest(id="zzz", version="9")]
        )
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "aaa"  # registry order, not version order

    def test_check_2_a_version_demand_filters_the_set(self) -> None:
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa", version="1"), _manifest(id="zzz", version="2")]
        )
        decision = dispatch(_task(pinned_version="2"), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz"

    def test_check_2_fires_before_check_3(self) -> None:
        """A candidate that fails version AND capability is refused by the
        earlier numbered check."""
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa", version="1", capabilities=frozenset())]
        )
        decision = dispatch(
            _task(pinned_version="2"), registry, _mandate()
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == MANIFEST_INCOMPATIBLE

    def test_check_3_fires_before_check_5(self) -> None:
        """A registry that matches no capability AND no tier refuses on
        capability (3), not on the tier floor (5)."""
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa", evidence_tier="T1")]
        )
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"nonexistent"}),
                required_evidence_tier="T3",
            ),
            registry,
            _mandate(),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT

    def test_check_4_an_unresolvable_binding_is_refused_before_the_child(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A binding that stops resolving after registration is refused at
        dispatch time — §5.5: refused before a child process starts."""
        registry = shipped_registry()

        def _missing(name: str, *, require_verified: bool = False) -> None:
            raise ThreadError(f"unknown harness {name!r}", known=())

        monkeypatch.setattr("paa.thread.harness.get_binding", _missing)
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
            ),
            registry,
            _mandate(),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == BINDING_UNVERIFIED
        assert decision.manifest_id == "claude-code"
        assert registry.live_count("claude-code") == 0

    def test_check_4_an_out_of_range_binding_tier_is_refused(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A binding re-capped below the manifest's tier after registration
        fails the dispatch-time re-verification: the row registers while
        the binding still caps T2, and the dispatch refuses once the cap
        has dropped to T1."""
        cap = {"tier": "T2"}
        monkeypatch.setattr(
            "paa.thread.harness.get_binding",
            lambda name, *, require_verified=False: SimpleNamespace(
                evidence_tier_cap=cap["tier"]
            ),
        )
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="claude-code",
                    harness_kind="command",
                    binding_id="claude-code",
                    mediation_mode="unmediated",
                    evidence_tier="T2",
                )
            ]
        )
        cap["tier"] = "T1"  # the binding was re-capped after registration
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
            ),
            registry,
            _mandate(),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == BINDING_UNVERIFIED
        assert "T1" in decision.detail
        assert registry.live_count("claude-code") == 0

    def test_check_4_the_walk_continues_to_a_verified_candidate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A broken binding skips its candidate — upward in trust, the
        documented walk — and the verified row wins."""
        healthy = {"bindings": True}

        def _maybe_broken(name: str, *, require_verified: bool = False) -> Any:
            if not healthy["bindings"]:
                raise ThreadError(f"unknown harness {name!r}", known=())
            return _real_get_binding(name, require_verified=require_verified)

        monkeypatch.setattr("paa.thread.harness.get_binding", _maybe_broken)
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="aaa-broken",
                    harness_kind="command",
                    binding_id="claude-code",
                    mediation_mode="unmediated",
                    evidence_tier="T1",
                ),
                _manifest(id="zzz-fine"),
            ]
        )
        healthy["bindings"] = False  # the binding stops resolving before dispatch
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz-fine"
        assert registry.live_count("aaa-broken") == 0

    def test_check_4_internal_rows_run_without_a_binding(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)

    def test_check_5_a_required_tier_refuses_a_below_floor_registry(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A T2 demand against T1-only external rows: the T1 rows are not
        tried at all — the trust floor is a filter, not a gate the walk
        can fall through (spec §5.3)."""
        def _verified(name: str, *, require_verified: bool = False) -> Any:
            return SimpleNamespace(evidence_tier_cap="T2")

        monkeypatch.setattr("paa.thread.harness.get_binding", _verified)
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="claude-code",
                    harness_kind="command",
                    binding_id="claude-code",
                    mediation_mode="unmediated",
                    evidence_tier="T1",
                )
            ]
        )
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
                required_evidence_tier="T2",
            ),
            registry,
            _mandate(budget_remaining=None),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == TIER_REFUSED
        assert decision.manifest_id == "claude-code"

    def test_check_5_a_required_tier_filters_out_lower_trust_candidates(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A T1 external row loses to a T2 internal row by the floor, not
        by the walk: the T1 row was never a candidate."""
        registry = shipped_registry()
        decision = dispatch(
            _task(required_capabilities=frozenset({"refactor"}), required_evidence_tier="T2"),
            registry,
            _mandate(),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "coding_specialist"  # T2; claude-code (T1) filtered
        assert decision.evidence_tier == "T2"
        assert any("meets the required" in reason for reason in decision.reasons)
        assert registry.live_count("claude-code") == 0

    def test_check_5_a_required_mediation_mode_refuses_a_mismatch(self) -> None:
        registry = shipped_registry()
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                required_mediation_mode="in-process",
            ),
            registry,
            _mandate(),
        )
        assert isinstance(decision, SubagentAssignment)
        assert decision.mediation_mode == "in-process"

    def test_check_5_a_required_mediation_mode_with_no_match_refuses(self) -> None:
        registry = SubagentRegistry(rows=[_manifest(mediation_mode="unmediated")])
        decision = dispatch(
            _task(required_mediation_mode="in-process"), registry, _mandate()
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == MEDIATION_REFUSED

    def test_check_6_fires_before_check_7(self) -> None:
        """A mandate block breach (delegated scope) outranks the posture."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(
            _task(),
            registry,
            _mandate(
                policy=PolicyProfile.READ_ONLY,
                delegated_write_domains=frozenset({"docs"}),
            ),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED

    def test_check_7_fires_before_check_9(self) -> None:
        """A posture refusal outranks the concurrency counter."""
        registry = SubagentRegistry(rows=[_manifest()])
        first = dispatch(_task(), registry, _mandate())
        assert isinstance(first, SubagentAssignment)
        second = dispatch(
            _task(task_id="t-2"), registry, _mandate(policy=PolicyProfile.READ_ONLY)
        )
        assert isinstance(second, DispatchRefusal)
        assert second.reason == POLICY_REFUSED

    def test_check_8_fires_before_check_9(self) -> None:
        """A budget refusal outranks the concurrency counter."""
        registry = SubagentRegistry(rows=[_manifest()])
        first = dispatch(_task(), registry, _mandate())
        assert isinstance(first, SubagentAssignment)
        second = dispatch(
            _task(task_id="t-2", steps_needed=3), registry, _mandate(budget_remaining=1)
        )
        assert isinstance(second, DispatchRefusal)
        assert second.reason == BUDGET_EXCEEDED

    def test_a_malformed_tier_floor_is_a_caller_breach(self) -> None:
        with pytest.raises(ValueError, match="required_evidence_tier"):
            dispatch(
                _task(required_evidence_tier="T9"),
                SubagentRegistry(rows=[_manifest()]),
                _mandate(),
            )


class TestRequiredCapabilityMeaningfulness:
    """Spec §5.3 tail: the built-in roles' required capabilities are
    explicit, and an empty required set never bypasses the gate."""

    def test_every_builtin_role_is_mapped(self) -> None:
        roles = {role.value for role in AgentRole}
        assert roles <= set(BUILTIN_ROLE_REQUIRED_CAPABILITIES)
        # The coding specialist's agent name is "coding" — the
        # orchestrator's delegation key — and it is mapped too.
        assert "coding" in BUILTIN_ROLE_REQUIRED_CAPABILITIES

    def test_every_mapped_requirement_fits_its_shipped_manifest(self) -> None:
        """The mappings are meaningful against the registry defaults: what
        a built-in role requires is a subset of what its shipped row
        declares (a requirement no row can satisfy would be a lie)."""
        shipped = shipped_registry()
        pairs = {
            "worker": "worker",
            "critic": "critic",
            "strategic_planner": "strategic_planner",
            "coding": "coding_specialist",
            "coding_specialist": "coding_specialist",
        }
        for role_name, manifest_id in pairs.items():
            required = BUILTIN_ROLE_REQUIRED_CAPABILITIES[role_name]
            assert required <= shipped.get(manifest_id).capabilities, role_name

    def test_an_empty_required_set_matches_an_unprivileged_manifest(self) -> None:
        """empty-required-unprivileged-v1, the honest branch: a task that
        requires nothing runs on a manifest that declares nothing."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="relay",
                    capabilities=frozenset(),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(_task(required_capabilities=frozenset()), registry, _mandate())
        assert isinstance(decision, SubagentAssignment)
        assert any("none required" in reason for reason in decision.reasons)

    def test_an_empty_required_set_never_reaches_a_capable_manifest(self) -> None:
        """The bypass the rule closes: without it, empty <= anything would
        hand a capability-holding manifest to a task that asked for
        nothing."""
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(required_capabilities=frozenset()), registry, _mandate())
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT
        assert "empty-required-unprivileged-v1" in decision.detail
        assert registry.live_count("worker") == 0

    def test_an_empty_required_set_still_fits_the_delegated_grant(self) -> None:
        """The rule's second clause: under an expressed delegated
        authority, an empty required set is checked against the delegated
        capability grant — a manifest beyond it is refused, a manifest
        inside it is assigned."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="granted",
                    capabilities=frozenset({"refactor"}),
                    write_scope=frozenset(),
                ),
            ]
        )
        decision = dispatch(
            _task(required_capabilities=frozenset()),
            registry,
            _mandate(delegated_capabilities=frozenset({"refactor"})),
        )
        assert isinstance(decision, SubagentAssignment)
        beyond = SubagentRegistry(
            rows=[
                _manifest(
                    id="greedy",
                    capabilities=frozenset({"refactor", "test-fix"}),
                    write_scope=frozenset(),
                ),
            ]
        )
        refused = dispatch(
            _task(task_id="t-2", required_capabilities=frozenset()),
            beyond,
            _mandate(delegated_capabilities=frozenset({"refactor"})),
        )
        assert isinstance(refused, DispatchRefusal)
        assert refused.reason == NO_CAPABLE_SUBAGENT
        assert "delegated capability grant" in refused.detail
        assert "empty-required-unprivileged-v1" in refused.detail

    def test_privileged_work_cannot_reach_an_undeclaring_row(self) -> None:
        """Custom agents must declare capabilities to do privileged work:
        a row that declares none is unreachable by any capability-bearing
        task."""
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="internal.helper",
                    capabilities=frozenset(),
                    write_scope=frozenset(),
                )
            ]
        )
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == NO_CAPABLE_SUBAGENT


class TestNoSilentFallthrough:
    """Spec §5.3: an exact demand is never silently sidestepped."""

    def test_a_pinned_scope_refusal_does_not_start_any_child(self) -> None:
        registry = shipped_registry()
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
            ),
            registry,
            _mandate(allowed_write_scope=frozenset()),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == SCOPE_EXCEEDED
        assert registry.live_count("claude-code") == 0
        assert registry.live_count("worker") == 0  # never tried behind the pin

    def test_a_required_tier_holds_even_when_the_lower_row_passes_everything(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The strongest form of the rule: a T1 row that would pass every
        other gate is still not started when the task demanded T2."""
        def _verified(name: str, *, require_verified: bool = False) -> Any:
            return SimpleNamespace(evidence_tier_cap="T2")

        monkeypatch.setattr("paa.thread.harness.get_binding", _verified)
        registry = SubagentRegistry(
            rows=[
                _manifest(
                    id="claude-code",
                    harness_kind="command",
                    binding_id="claude-code",
                    mediation_mode="unmediated",
                    evidence_tier="T1",
                )
            ]
        )
        decision = dispatch(
            _task(
                required_capabilities=frozenset({"refactor"}),
                preferred_manifest_id="claude-code",
                required_evidence_tier="T2",
            ),
            registry,
            _mandate(budget_remaining=None),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == TIER_REFUSED
        assert registry.live_count("claude-code") == 0

    def test_the_walk_is_the_only_fallback_and_it_is_recorded_in_the_docstring(
        self,
    ) -> None:
        """Without an exact demand the registry-order walk applies (the
        documented deterministic policy): the first gate-failing candidate
        is skipped, the compliant one wins."""
        registry = SubagentRegistry(
            rows=[_manifest(id="aaa-greedy"), _manifest(id="zzz-frugal", write_scope=frozenset())]
        )
        decision = dispatch(_task(), registry, _mandate(allowed_write_scope=frozenset()))
        assert isinstance(decision, SubagentAssignment)
        assert decision.manifest_id == "zzz-frugal"
