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
from typing import Any

import pytest

from paa.agents.dispatch import (
    BUDGET_EXCEEDED,
    CONCURRENCY_EXCEEDED,
    NO_CAPABLE_SUBAGENT,
    POLICY_REFUSED,
    SCOPE_EXCEEDED,
    DispatchMandate,
    DispatchRefusal,
    DispatchTask,
    SubagentAssignment,
    dispatch,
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
