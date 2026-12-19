"""Replay safety for the delegated-authority mandate scope keys (spec §5.1).

The mandate events are ``_NO_PHASE_CHANGE`` members (ADR-0046): the
payload is the audit record, and the fold carries nothing into
``TaskProjection``. These tests pin that guarantee for the *new* scope
keys: a ``MANDATE_GRANTED`` carrying the delegated-authority block must
project exactly like one without it — no phase movement, no
``unknown_events``, no payload leakage into the projection — because the
replay contract ignores mandate payload *content*, not just their phase.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from paa.core.types import EventType, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import TaskPhase, replay

#: One pinned wall-clock instant: the fold copies ``recorded_at`` into the
#: projection's ``updated_at``, so two events built to compare must share
#: one timestamp or the comparison would test the clock, not the fold.
_PINNED_TIME = datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC)


def make(
    cid: UUID,
    etype: EventType,
    version: int = 1,
    *,
    recorded_at: datetime = _PINNED_TIME,
    **payload: Any,
) -> LedgerEvent:
    """Build a sealed-looking event without touching the store.

    Mirrors the ``make`` helper in ``tests/ledger/test_replay.py``, with the
    timestamp pinned so equality tests exercise the fold, not the clock.
    """
    return LedgerEvent(
        correlation_id=cid,
        event_type=etype,
        state_version=version,
        recorded_at=recorded_at,
        payload=payload,
    )


#: The golden v1 scope block — the shape every pre-delegation grant wrote.
GOLDEN_SCOPE: dict[str, Any] = {
    "workspace": None,
    "permission_mode": "ask",
    "budget": None,
}

#: The delegated-authority block a W1 grant writes, all keys additive.
DELEGATED_SCOPE: dict[str, Any] = {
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


def granted(cid: UUID, scope: dict[str, Any]) -> LedgerEvent:
    """A v1 ``MANDATE_GRANTED`` row with the given scope block."""
    return make(
        cid,
        EventType.MANDATE_GRANTED,
        1,
        v=1,
        session_id=None,
        requester_asserted={"kind": "cli", "id": "operator"},
        identity_assurance="asserted",
        basis="explicit",
        policy_version="0" * 64,
        policy_label="ask",
        scope=scope,
    )


class TestDelegatedScopeReplaySafety:
    """New payload keys must be as invisible to replay as the golden ones."""

    def test_grant_with_delegated_keys_moves_no_phase_and_records_no_unknown(
        self,
    ) -> None:
        cid = new_correlation_id()
        state = replay([granted(cid, {**GOLDEN_SCOPE, **DELEGATED_SCOPE})])
        # A mandate grant is not a task phase: a mandate-only history
        # projects to the initial phase exactly like a tier-only one did.
        assert state.phase is TaskPhase.CREATED
        assert state.unknown_events == []

    def test_delegated_keys_project_identically_to_a_golden_grant(self) -> None:
        """Payload content is ignored: the projection cannot tell the two
        grants apart, so an old reader binary is safe against new rows."""
        cid = new_correlation_id()
        plain = replay([granted(cid, GOLDEN_SCOPE)])
        full = replay([granted(cid, {**GOLDEN_SCOPE, **DELEGATED_SCOPE})])
        assert full.model_dump() == plain.model_dump()

    def test_delegated_grant_in_a_task_lineage_leaves_the_phase_alone(self) -> None:
        """A grant (delegated or not) ahead of a request neither advances
        nor rewinds the lineage's own phase derivation: the two lineages —
        one with the delegated grant, one without it — project identically."""
        cid = new_correlation_id()
        request = make(cid, EventType.TASK_REQUESTED, 2, request={"goal": "refactor auth"})
        with_grant = replay(
            [granted(cid, {**GOLDEN_SCOPE, **DELEGATED_SCOPE}), request]
        )
        without_grant = replay([request])
        assert with_grant.model_dump() == without_grant.model_dump()
        assert with_grant.phase is TaskPhase.CREATED
        assert with_grant.unknown_events == []
        # The scope block rides the audit row, never the projection.
        assert "scope" not in with_grant.model_dump()
