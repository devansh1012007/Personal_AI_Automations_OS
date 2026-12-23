"""Task-lineage filtering shared by health, doctor, watchdog and TUI."""

from __future__ import annotations

import uuid
from typing import Any

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.recovery import is_task_lineage, open_task_correlations
from paa.ledger.store import LedgerStore


def _event(cid: uuid.UUID, kind: EventType, **kwargs: Any) -> LedgerEvent:
    payload = (
        {"v": 1, "session_id": str(cid), "scope": "personal"}
        if kind is EventType.CHAT_SESSION_STARTED
        else {"request": {"goal": "a real task"}}
    )
    return LedgerEvent.create(cid, kind, payload=payload, **kwargs)


class TestIsTaskLineage:
    @staticmethod
    def _kinds(events: list[LedgerEvent]) -> set[EventType]:
        """The kind set the classifier is driven from — never the events."""
        return {e.event_type for e in events}

    def test_chat_audit_history_is_not_a_task(self) -> None:
        cid = uuid.uuid4()
        events = [_event(cid, EventType.CHAT_SESSION_STARTED)]

        assert is_task_lineage(cid, self._kinds(events)) is False

    def test_mixed_chat_and_task_history_remains_a_task(self) -> None:
        cid = uuid.uuid4()
        events = [
            _event(cid, EventType.CHAT_SESSION_STARTED),
            _event(cid, EventType.TASK_REQUESTED),
        ]

        assert is_task_lineage(cid, self._kinds(events)) is True

    def test_empty_history_is_kept_visible_as_uncertain(self) -> None:
        assert is_task_lineage(uuid.uuid4(), set()) is True


class TestOpenTaskCorrelations:
    async def test_scan_pages_past_audit_sessions_to_find_real_tasks(
        self, ledger: LedgerStore
    ) -> None:
        chat_id = uuid.uuid4()
        second_chat_id = uuid.uuid4()
        task_id = uuid.uuid4()
        await ledger.append(_event(chat_id, EventType.CHAT_SESSION_STARTED))
        await ledger.append(_event(second_chat_id, EventType.CHAT_SESSION_STARTED))
        await ledger.append(_event(task_id, EventType.TASK_REQUESTED))

        heads = await open_task_correlations(ledger, limit=1, page_size=1)

        assert [str(head.correlation_id) for head in heads] == [str(task_id)]

    async def test_scan_budget_bounds_audit_only_history_walk(
        self, ledger: LedgerStore
    ) -> None:
        audit_ids = [uuid.uuid4() for _ in range(3)]
        task_id = uuid.uuid4()
        for cid in audit_ids:
            await ledger.append(_event(cid, EventType.CHAT_SESSION_STARTED))
        await ledger.append(_event(task_id, EventType.TASK_REQUESTED))

        heads = await open_task_correlations(
            ledger, limit=1, page_size=1, max_scanned=2
        )

        assert heads == []

    async def test_mixed_histories_stay_in_the_task_list(
        self, ledger: LedgerStore
    ) -> None:
        mixed_id = uuid.uuid4()
        await ledger.append(_event(mixed_id, EventType.CHAT_SESSION_STARTED))
        await ledger.append(_event(mixed_id, EventType.TASK_REQUESTED))

        heads = await open_task_correlations(ledger, limit=None, page_size=1)

        assert [str(head.correlation_id) for head in heads] == [str(mixed_id)]

    async def test_classification_reads_only_distinct_kinds(
        self, ledger: LedgerStore
    ) -> None:
        """The classifier needs only the lineage's distinct kinds.

        The seam this pins is the one the unbounded read used to hide
        behind: duplicate kinds collapse in the bounded store query, and
        that collapsed set is all ``is_task_lineage`` is called with.
        """
        cid = uuid.uuid4()
        await ledger.append(
            _event(cid, EventType.CHAT_SESSION_STARTED, discriminator="first")
        )
        await ledger.append(
            _event(cid, EventType.CHAT_SESSION_STARTED, discriminator="second")
        )

        kinds = await ledger.read_correlation_event_types(cid)

        assert kinds == {EventType.CHAT_SESSION_STARTED}
        assert is_task_lineage(cid, kinds) is False
