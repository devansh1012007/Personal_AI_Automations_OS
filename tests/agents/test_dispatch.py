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
from typing import Any

import pytest

from paa.agents.budget import BudgetLedger
from paa.agents.dispatch import (
    BUDGET_EXCEEDED,
    BUDGET_MISSING,
    CONCURRENCY_EXCEEDED,
    DELEGATION_DEPTH_EXCEEDED,
    DISPATCH_REFUSALS,
    ENVELOPE_EXCEEDED,
    NO_CAPABLE_SUBAGENT,
    POLICY_REFUSED,
    SCOPE_EXCEEDED,
    SCOPE_EXPIRED,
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
from paa.core.types import PolicyProfile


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

    def test_the_refusal_vocabulary_orders_the_new_codes_after_budget(self) -> None:
        assert DISPATCH_REFUSALS == (
            NO_CAPABLE_SUBAGENT,
            SCOPE_EXCEEDED,
            POLICY_REFUSED,
            CONCURRENCY_EXCEEDED,
            BUDGET_EXCEEDED,
            BUDGET_MISSING,
            SCOPE_EXPIRED,
            DELEGATION_DEPTH_EXCEEDED,
            ENVELOPE_EXCEEDED,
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
