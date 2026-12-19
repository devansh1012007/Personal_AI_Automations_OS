"""Parse-path coverage for the persisted-mandate dispatch view.

``_persisted_dispatch_mandate`` is the boundary between the ledger's
``MANDATE_GRANTED`` payload and the dispatch mandate: every delegated
scope field the payload can carry must have a tested reading — set,
absent, and malformed — because a field this parser silently mangles is
a field the dispatch gates silently misapply. ``None``/neutral is the
vocabulary for "unreadable", never for "unbounded": the budget's
``None`` reads back through the named compat rules, and a malformed
expiry simply does not expire (nothing here crashes on payload content).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from paa.agents.orchestrator import _persisted_dispatch_mandate


def _payload(scope: dict[str, Any] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"v": 1, "session_id": None}
    if scope is not None:
        payload["scope"] = scope
    return payload


def _payload_with_session(session_id: str, scope: dict[str, Any]) -> dict[str, Any]:
    return {**_payload(scope), "session_id": session_id}


class TestTheFullPayload:
    def test_every_delegated_field_parses(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload_with_session(
                "s-1",
                {
                    "budget": 5,
                    "delegated_write_domains": ["workspace"],
                    "allowed_capabilities": ["refactor", "review"],
                    "max_delegated_children": 2,
                    "max_delegation_depth": 3,
                    "child_wall_clock_seconds": 600,
                    "child_token_budget": 4000,
                    "spend_ceiling_usd": 12.5,
                    "spend_enforcement": "paa",
                    "spawn_children": True,
                    "max_retries": 1,
                    "resume_policy": "park",
                    "expires_at": "2030-01-01T00:00:00+00:00",
                },
            )
        )
        assert mandate is not None
        assert mandate.budget == 5
        assert mandate.delegated_write_domains == ("workspace",)
        assert mandate.delegated_write_domains_expressed is True
        assert mandate.allowed_capabilities == ("refactor", "review")
        assert mandate.max_delegated_children == 2
        assert mandate.max_delegation_depth == 3
        assert mandate.child_wall_clock_seconds == 600
        assert mandate.child_token_budget == 4000
        assert mandate.spend_ceiling_usd == 12.5
        assert mandate.spend_enforcement == "paa"
        assert mandate.spawn_children is True
        assert mandate.max_retries == 1
        assert mandate.resume_policy == "park"
        assert mandate.expires_at == datetime(2030, 1, 1, tzinfo=UTC)
        assert mandate.session_id == "s-1"

    def test_an_int_spend_ceiling_parses_as_a_float(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"spend_ceiling_usd": 10}))
        assert mandate is not None
        assert mandate.spend_ceiling_usd == 10.0
        assert isinstance(mandate.spend_ceiling_usd, float)


class TestAbsentKeysReadBackNeutral:
    def test_a_scope_with_none_of_the_delegated_keys(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"budget": 2}))
        assert mandate is not None
        assert mandate.budget == 2
        assert mandate.delegated_write_domains == ()
        assert mandate.delegated_write_domains_expressed is False
        assert mandate.allowed_capabilities == ()
        assert mandate.max_delegated_children is None
        assert mandate.max_delegation_depth is None
        assert mandate.child_wall_clock_seconds is None
        assert mandate.child_token_budget is None
        assert mandate.spend_ceiling_usd is None
        assert mandate.spend_enforcement is None
        assert mandate.spawn_children is False
        assert mandate.max_retries is None
        assert mandate.resume_policy is None
        assert mandate.expires_at is None
        assert mandate.session_id is None

    def test_a_payload_without_a_scope_parses_to_none(self) -> None:
        assert _persisted_dispatch_mandate(_payload()) is None

    def test_a_non_dict_scope_parses_to_none(self) -> None:
        assert _persisted_dispatch_mandate({"scope": "budget=5"}) is None


class TestMalformedValuesDegradeToNeutral:
    def test_string_integers_are_not_integers(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload(
                {
                    "budget": "5",
                    "max_delegated_children": "2",
                    "max_delegation_depth": "3",
                    "child_wall_clock_seconds": "600",
                    "child_token_budget": "4000",
                    "max_retries": "2",
                }
            )
        )
        assert mandate is not None
        assert mandate.budget is None
        assert mandate.max_delegated_children is None
        assert mandate.max_delegation_depth is None
        assert mandate.child_wall_clock_seconds is None
        assert mandate.child_token_budget is None
        assert mandate.max_retries is None

    def test_bools_are_not_integers(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload(
                {
                    "budget": True,
                    "max_delegated_children": True,
                    "child_wall_clock_seconds": True,
                    "child_token_budget": True,
                    "max_retries": True,
                }
            )
        )
        assert mandate is not None
        assert mandate.budget is None
        assert mandate.max_delegated_children is None
        assert mandate.child_wall_clock_seconds is None
        assert mandate.child_token_budget is None
        assert mandate.max_retries is None

    def test_a_spend_ceiling_of_the_wrong_shape_reads_none(self) -> None:
        for malformed in ("10", True, [10.0]):
            mandate = _persisted_dispatch_mandate(
                _payload({"spend_ceiling_usd": malformed})
            )
            assert mandate is not None
            assert mandate.spend_ceiling_usd is None

    def test_a_non_string_spend_enforcement_reads_none(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload({"spend_ceiling_usd": 10.0, "spend_enforcement": 5})
        )
        assert mandate is not None
        assert mandate.spend_enforcement is None

    def test_a_non_string_resume_policy_reads_none(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"resume_policy": 7}))
        assert mandate is not None
        assert mandate.resume_policy is None

    def test_a_non_boolean_spawn_children_reads_false(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"spawn_children": "yes"}))
        assert mandate is not None
        assert mandate.spawn_children is False

    def test_an_unparseable_expiry_reads_no_expiry(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"expires_at": "not-a-date"}))
        assert mandate is not None
        assert mandate.expires_at is None

    def test_a_naive_expiry_is_not_an_instant(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload({"expires_at": "2030-01-01T00:00:00"})
        )
        assert mandate is not None
        assert mandate.expires_at is None

    def test_a_non_string_expiry_reads_no_expiry(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({"expires_at": 12345}))
        assert mandate is not None
        assert mandate.expires_at is None


class TestZeroIsABudgetNotAMalformation:
    def test_a_zero_budget_reads_back_as_zero(self) -> None:
        """Zero is a real — already spent — budget, not unreadable content:
        BudgetLedger(0) is legal and refuses every reservation, so the
        dispatched lineage is budgeted at nothing, exactly as granted."""
        mandate = _persisted_dispatch_mandate(_payload({"budget": 0}))
        assert mandate is not None
        assert mandate.budget == 0


class TestNegativeBudgetsArePayloadContentNotCrashes:
    def test_a_negative_budget_reads_back_as_no_budget(self) -> None:
        """``fail-closed-payload-budget-v1``: a negative budget from a
        crafted or older payload is malformed content, not a bound. It
        reads back as ``None``, so the named behaviours govern — an
        external row refuses BUDGET_MISSING, an internal row keeps
        ``internal-unbudgeted-compat-v1`` — and a BudgetLedger ValueError
        can never escape mediate_delegation for payload content."""
        mandate = _persisted_dispatch_mandate(_payload({"budget": -3}))
        assert mandate is not None
        assert mandate.budget is None


class TestExpressedEmptyIsKeptDistinctFromUnexpressed:
    """Reader and pure function must agree: an explicitly-empty
    ``delegated_write_domains`` list IS an expressed "delegates nothing"
    (:func:`paa.agents.dispatch.intersect_authority` defines that
    semantics for an expressed empty parent), so the parser preserves it
    instead of collapsing it into the absent key."""

    def test_an_explicitly_empty_domains_list_is_expressed_empty(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload({"delegated_write_domains": []})
        )
        assert mandate is not None
        assert mandate.delegated_write_domains == ()
        assert mandate.delegated_write_domains_expressed is True

    def test_an_absent_domains_key_is_unexpressed(self) -> None:
        mandate = _persisted_dispatch_mandate(_payload({}))
        assert mandate is not None
        assert mandate.delegated_write_domains_expressed is False

    def test_a_non_list_domains_value_is_unexpressed(self) -> None:
        mandate = _persisted_dispatch_mandate(
            _payload({"delegated_write_domains": "workspace"})
        )
        assert mandate is not None
        assert mandate.delegated_write_domains == ()
        assert mandate.delegated_write_domains_expressed is False
