"""Dispatch gate 10 — the package-trust check (interop spec §7.4, §7.5).

Check (10) was a documented no-op until WS3: no v1 manifest carried an
implementation reference to digest. Now a manifest bound to an installed
specialist package (``source_package_digest``) is dispatched only through
an answered trust check — the injected
:class:`~paa.agents.dispatch.PackageTrustBoundary` — and an unbound row
passes exactly as it always has, so §5.5's internal flows are unchanged.
Every refusal here is deterministic registry-reading data, never a
judgement call.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from paa.agents.budget import BudgetLedger
from paa.agents.dispatch import (
    DISPATCH_REFUSALS,
    PACKAGE_DIGEST_MISMATCH,
    PACKAGE_REVOKED,
    UNTRUSTED_PACKAGE,
    DispatchMandate,
    DispatchRefusal,
    DispatchTask,
    PackageTrustVerdict,
    SubagentAssignment,
    dispatch,
)
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.core.types import PolicyProfile

_PACKAGE_DIGEST = "a" * 64
_OTHER_DIGEST = "b" * 64


def _manifest(**overrides: Any) -> SubagentManifest:
    """One internal coding row, package-bound when overrides say so."""
    kwargs: dict[str, Any] = {
        "id": "refactor_pro",
        "version": "1.0.0",
        "capabilities": frozenset({"refactor", "test-fix"}),
        "harness_kind": "internal",
        "mediation_mode": "in-process",
        "evidence_tier": "T2",
        "resume": "ledger-replay",
        "write_scope": frozenset({"workspace"}),
        "env_allowlist": frozenset(),
        "known_bypass_paths": frozenset(),
        "expertise": "labelled",
    }
    kwargs.update(overrides)
    return SubagentManifest(**kwargs)


def _bound_manifest(**overrides: Any) -> SubagentManifest:
    return _manifest(source_package_digest=_PACKAGE_DIGEST, **overrides)


def _mandate(**overrides: Any) -> DispatchMandate:
    base = DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({"workspace"}),
        budget_remaining=5,
    )
    return replace(base, **overrides)


def _task(**overrides: Any) -> DispatchTask:
    base = DispatchTask(
        task_id="t-1", required_capabilities=frozenset({"test-fix"})
    )
    return replace(base, **overrides)


class _FakeTrust:
    """A PackageTrustBoundary over canned verdicts, counting its consults."""

    def __init__(self, **verdicts: PackageTrustVerdict) -> None:
        self._verdicts = {digest: verdict for digest, verdict in verdicts.items()}
        self.consulted: list[tuple[str, str, str]] = []

    def package_trust(
        self, package_digest: str, manifest_id: str, manifest_version: str
    ) -> PackageTrustVerdict:
        self.consulted.append((package_digest, manifest_id, manifest_version))
        return self._verdicts.get(
            package_digest,
            PackageTrustVerdict(
                known=False, revoked=False, manifest_binding_matches=False
            ),
        )


def _trusted() -> PackageTrustVerdict:
    return PackageTrustVerdict(
        known=True, revoked=False, manifest_binding_matches=True
    )


class TestUnboundRowsPassThrough:
    """The documented pass-through: built-ins never consult a boundary."""

    def test_an_unbound_manifest_dispatches_with_no_boundary_at_all(self) -> None:
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert not isinstance(decision, DispatchRefusal)
        assert decision.manifest_id == "refactor_pro"

    def test_an_unbound_row_never_touches_a_supplied_boundary(self) -> None:
        trust = _FakeTrust(**{_PACKAGE_DIGEST: _trusted()})
        registry = SubagentRegistry(rows=[_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert not isinstance(decision, DispatchRefusal)
        assert trust.consulted == []

    def test_the_bound_row_consults_with_the_exact_digest_and_row_identity(
        self,
    ) -> None:
        trust = _FakeTrust(**{_PACKAGE_DIGEST: _trusted()})
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert not isinstance(decision, DispatchRefusal)
        assert trust.consulted == [(_PACKAGE_DIGEST, "refactor_pro", "1.0.0")]

    def test_the_assignment_records_the_verified_trust_fact(self) -> None:
        trust = _FakeTrust(**{_PACKAGE_DIGEST: _trusted()})
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert any("check 10" in reason for reason in decision.reasons)


class TestGateTenRefusals:
    """Untrusted, revoked and unbound-mismatch refuse, deterministically."""

    def test_a_bound_row_with_no_boundary_refuses_fail_closed(self) -> None:
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate())
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == UNTRUSTED_PACKAGE
        assert decision.manifest_id == "refactor_pro"

    def test_an_unknown_digest_refuses_untrusted(self) -> None:
        trust = _FakeTrust()  # answers unknown for everything
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == UNTRUSTED_PACKAGE

    def test_a_revoked_package_refuses_new_dispatch(self) -> None:
        trust = _FakeTrust(
            **{
                _PACKAGE_DIGEST: PackageTrustVerdict(
                    known=True, revoked=True, manifest_binding_matches=True
                )
            }
        )
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == PACKAGE_REVOKED

    def test_a_record_bound_to_another_manifest_refuses_the_digest_gate(
        self,
    ) -> None:
        trust = _FakeTrust(
            **{
                _PACKAGE_DIGEST: PackageTrustVerdict(
                    known=True, revoked=False, manifest_binding_matches=False
                )
            }
        )
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == PACKAGE_DIGEST_MISMATCH

    def test_revocation_does_not_change_the_registry_row_itself(self) -> None:
        """Revocation affects eligibility, never the row's declared shape.

        The manifest the earlier dispatch decision was made from reads
        back identical after the revocation — evidence is additive.
        """
        trust = _FakeTrust(
            **{
                _PACKAGE_DIGEST: PackageTrustVerdict(
                    known=True, revoked=False, manifest_binding_matches=True
                )
            }
        )
        row = _bound_manifest()
        registry = SubagentRegistry(rows=[row])
        first = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert not isinstance(first, DispatchRefusal)
        registry.release(row.id)
        revoked = _FakeTrust(
            **{
                _PACKAGE_DIGEST: PackageTrustVerdict(
                    known=True, revoked=True, manifest_binding_matches=True
                )
            }
        )
        second = dispatch(_task(task_id="t-2"), registry, _mandate(), package_trust=revoked)
        assert isinstance(second, DispatchRefusal)
        assert second.reason == PACKAGE_REVOKED
        assert row.source_package_digest == _PACKAGE_DIGEST  # unchanged
        assert first.manifest_id == second.manifest_id  # same row, new verdict

    def test_gate_ten_is_the_last_gate_a_failing_candidate_reports(self) -> None:
        """A candidate passing every earlier gate reports the trust gate."""
        trust = _FakeTrust()  # unknown
        registry = SubagentRegistry(rows=[_bound_manifest()])
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == UNTRUSTED_PACKAGE
        # Gate 10 ran after the earlier gates: the boundary was consulted
        # once, for the surviving candidate.
        assert len(trust.consulted) == 1


class TestMixedRegistries:
    """Bound and unbound rows coexist; each takes its own gate-10 path."""

    def test_an_unbound_candidate_wins_when_the_bound_one_is_revoked(self) -> None:
        trust = _FakeTrust(
            **{
                _PACKAGE_DIGEST: PackageTrustVerdict(
                    known=True, revoked=True, manifest_binding_matches=True
                )
            }
        )
        registry = SubagentRegistry(
            rows=[_bound_manifest(id="aaa_bound"), _manifest(id="zzz_builtin")]
        )
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert not isinstance(decision, DispatchRefusal)
        # The walk skips the revoked candidate and the built-in wins —
        # a documented skip, never a silent fall-through: the refusal the
        # walk recorded for the bound row was the revocation.
        assert decision.manifest_id == "zzz_builtin"

    def test_a_trusted_bound_row_wins_over_a_later_unbound_one(self) -> None:
        trust = _FakeTrust(**{_PACKAGE_DIGEST: _trusted()})
        registry = SubagentRegistry(
            rows=[_bound_manifest(id="aaa_bound"), _manifest(id="zzz_builtin")]
        )
        decision = dispatch(_task(), registry, _mandate(), package_trust=trust)
        assert not isinstance(decision, DispatchRefusal)
        assert decision.manifest_id == "aaa_bound"

    def test_the_vocabulary_carries_the_three_gate_ten_codes_in_order(self) -> None:
        assert DISPATCH_REFUSALS[-3:] == (
            UNTRUSTED_PACKAGE,
            PACKAGE_REVOKED,
            PACKAGE_DIGEST_MISMATCH,
        )


class TestMalformedBindings:
    """A row bound to a non-digest string never registers at all."""

    def test_a_non_hex_source_digest_is_refused_at_registration(self) -> None:
        from paa.core.errors import PaaError

        with pytest.raises(PaaError):
            _manifest(source_package_digest="not-a-digest")

    def test_additive_defaults_keep_the_shaped_rows_unchanged(self) -> None:
        row = _manifest()
        assert row.source_package_digest is None
        assert row.source_package_version is None

    def test_a_bound_row_can_carry_its_package_version(self) -> None:
        row = _bound_manifest(source_package_version="1.2.0")
        assert row.source_package_digest == _PACKAGE_DIGEST
        assert row.source_package_version == "1.2.0"


class TestGateTenAfterTheReserve:
    """Gate (10) runs after the budget reserve is taken, so every refusal it
    returns must hand the allowance back — a reservation belongs to an
    invocation that did not launch, and a leaked one starves sibling
    dispatches under the same grant (the release-after-reserve rule)."""

    def test_an_unanswered_trust_check_releases_the_reservation(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        decision = dispatch(
            _task(),
            SubagentRegistry(rows=[_bound_manifest()]),
            _mandate(),
            budget_ledger=ledger,
            invocation_key="t-1",
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == UNTRUSTED_PACKAGE
        assert ledger.remaining == 5  # released, not leaked

    def test_a_revoked_package_refusal_releases_the_reservation(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        decision = dispatch(
            _task(),
            SubagentRegistry(rows=[_bound_manifest()]),
            _mandate(),
            budget_ledger=ledger,
            invocation_key="t-1",
            package_trust=_boundary(
                PackageTrustVerdict(
                    known=True, revoked=True, manifest_binding_matches=True
                )
            ),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == PACKAGE_REVOKED
        assert ledger.remaining == 5  # released, not leaked

    def test_a_digest_mismatch_refusal_releases_the_reservation(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        decision = dispatch(
            _task(),
            SubagentRegistry(rows=[_bound_manifest()]),
            _mandate(),
            budget_ledger=ledger,
            invocation_key="t-1",
            package_trust=_boundary(
                PackageTrustVerdict(
                    known=True, revoked=False, manifest_binding_matches=False
                )
            ),
        )
        assert isinstance(decision, DispatchRefusal)
        assert decision.reason == PACKAGE_DIGEST_MISMATCH
        assert ledger.remaining == 5  # released, not leaked

    def test_the_trusted_counterweight_still_holds_its_reservation(self) -> None:
        """The release rule must not over-release: a gate-10 PASS keeps the
        reserve held, because the invocation it was taken for is launching."""
        ledger = BudgetLedger(total_steps=5)
        decision = dispatch(
            _task(),
            SubagentRegistry(rows=[_bound_manifest()]),
            _mandate(),
            budget_ledger=ledger,
            invocation_key="t-1",
            package_trust=_boundary(
                PackageTrustVerdict(
                    known=True, revoked=False, manifest_binding_matches=True
                )
            ),
        )
        assert isinstance(decision, SubagentAssignment)
        assert ledger.remaining == 4  # reserved before launch, held after


def _boundary(
    verdict: PackageTrustVerdict,
) -> Any:
    """A one-answer package-trust boundary, for the release-rule tests."""

    class _FixedBoundary:
        def package_trust(
            self, package_digest: str, manifest_id: str, manifest_version: str
        ) -> PackageTrustVerdict:
            return verdict

    return _FixedBoundary()
