"""T-311: the fold's claim of ``SUBAGENT_CHILD_USAGE_LATE`` (T-309's NEED).

The member landed in ``core/types.py`` (T-309) with documented semantics — a
late-usage correction row is *evidence only*: payload-carried, never a phase
change, never terminal, and the settle it reports on never re-opens. Until
this claim landed, a journaled row would have ridden the fold's
``unknown_events`` forward-compatibility path: projected safely, but
recorded as an unknown member and warned per row — noise the designed
emitter (still the orchestrator owner's to land) would produce on every
redelivery re-read. These pins hold the claim: the member is claimed by
``_NO_PHASE_CHANGE``, folds silently on a task lineage, and leaves the
projection's phase untouched.
"""

from __future__ import annotations

import uuid

import structlog.testing

from paa.core.types import TERMINAL_EVENTS, EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import _NO_PHASE_CHANGE, _PHASE_MAP, TaskPhase, replay


def _usage_late_row(cid: uuid.UUID, *, version: int = 2) -> LedgerEvent:
    """One journaled late-usage row, exactly the types.py doc-row contract."""
    return LedgerEvent(
        correlation_id=cid,
        event_type=EventType.SUBAGENT_CHILD_USAGE_LATE,
        state_version=version,
        payload={
            "v": 1,
            "invocation_id": str(uuid.uuid4()),
            "correlation_id": str(cid),
            "parent_task_id": str(uuid.uuid4()),
            "child_task_id": str(uuid.uuid4()),
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "provenance": "reported",
            },
            "usage_digest": "0" * 64,
            "received_at": "2026-12-21T00:00:00Z",
        },
        discriminator=f"subagent-child:{uuid.uuid4()}:usage-late:{'0' * 64}",
    )


class TestUsageLateClaim:
    def test_the_member_is_claimed_by_the_no_phase_change_fold(self) -> None:
        """The claim itself: claimed here, never a phase, never terminal —
        the three memberships the evidence-only semantics require."""
        member = EventType.SUBAGENT_CHILD_USAGE_LATE
        assert member in _NO_PHASE_CHANGE
        assert member not in _PHASE_MAP
        assert member not in TERMINAL_EVENTS

    def test_a_late_usage_row_folds_silently_on_a_task_lineage(self) -> None:
        """The row is evidence, not an unknown member: a task lineage that
        receives one keeps its phase, records nothing into
        ``unknown_events``, and emits no per-row warning."""
        cid = uuid.uuid4()
        before = replay([LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"g": 1})])
        assert before.phase is TaskPhase.CREATED

        with structlog.testing.capture_logs() as logs:
            after = replay([_usage_late_row(cid)], initial=before)

        assert after.phase is TaskPhase.CREATED, "evidence must not move the phase"
        assert after.unknown_events == [], "the row is claimed, not unknown"
        assert not [
            event for event in logs if event["event"] == "replay.unknown_event"
        ], "a claimed member must not warn per row"

    def test_the_row_leaves_the_projection_state_untouched(self) -> None:
        """Beyond the phase: nothing else moves either — the row carries no
        allocator state into TaskProjection, the same rule the other
        payload-only members follow."""
        cid = uuid.uuid4()
        before = replay([LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"g": 1})])
        before = before.model_copy(update={"state_version": 1})

        after = replay([_usage_late_row(cid)], initial=before)

        assert after.state_version == 2  # the row's own version, nothing else
        assert after.request == before.request
        assert after.attempts == before.attempts
        assert after.errors == before.errors
        assert after.plan_steps == before.plan_steps
