"""WS-H11: the task table must read a *real* LedgerStore, not just the fakes.

The smoke suite drives ``_gather_rows`` with a fake ledger whose
``open_correlations`` returns plain id strings, so a runner that handed the
store's own return value straight to the UUID-keyed store reads passed every
test while the real dashboard rendered an eternally empty task table. This
file drives the same function with the real ``LedgerStore`` on a throwaway
database carrying one open lineage, so the head-object/string confusion fails
here by construction.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from paa.config import Settings
from paa.core.types import EventType, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import TaskPhase
from paa.ledger.store import LedgerStore
from paa.storage.relational.database import Database
from paa.tui.runner import _build_info, _gather_rows


async def test_the_task_table_is_populated_from_a_real_ledger(
    db: Database, ledger: LedgerStore
) -> None:
    """One open lineage in a real store must surface as one task-table row.

    ``LedgerStore.open_correlations`` documents (and returns)
    :class:`CorrelationHead` rows whose ``correlation_id`` is the UUID every
    other store read is keyed by — a runner that passes the head object where
    the id is expected gets an empty history for every lineage, and the task
    table stays empty against the real store forever.
    """
    cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(
            cid,
            EventType.TASK_REQUESTED,
            payload={"request": {"goal": "ship the widget"}},
        )
    )
    audit_cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(
            audit_cid,
            EventType.CHAT_SESSION_STARTED,
            payload={"v": 1, "session_id": str(audit_cid), "scope": "personal"},
        )
    )

    heads = await ledger.open_correlations()
    assert len(heads) == 2
    # Guard the shape the fix has to translate: the real store returns head
    # objects (the smoke-suite fakes return plain id strings).
    assert heads[0].correlation_id == uuid.UUID(str(cid))

    rows = await _gather_rows(SimpleNamespace(ledger=ledger))

    assert [str(row.correlation_id) for row in rows] == [str(cid)]
    assert rows[0].phase == TaskPhase.CREATED
    assert rows[0].goal_preview == "ship the widget"


async def test_open_tasks_info_lists_uuid_strings_from_a_real_ledger(
    settings: Settings, ledger: LedgerStore
) -> None:
    """One open lineage in a real store surfaces as one id string in the info.

    ``_build_info`` publishes ``open_tasks`` to the dashboard's "open tasks"
    row and the ``/health`` mirror, both of which consume id strings. The
    real ``LedgerStore`` returns :class:`CorrelationHead` objects from
    ``open_correlations`` and ``str(head)`` is its ``__repr__`` — a runner
    that stringifies the raw entries publishes
    ``CorrelationHead(<uuid> v<n> <event>)`` where the ``uuid`` belongs, so
    this fails by construction pre-fix.
    """
    cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(
            cid,
            EventType.TASK_REQUESTED,
            payload={"request": {"goal": "publish the dashboard"}},
        )
    )
    audit_cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(
            audit_cid,
            EventType.CHAT_SESSION_STARTED,
            payload={"v": 1, "session_id": str(audit_cid), "scope": "personal"},
        )
    )

    heads = await ledger.open_correlations()
    assert len(heads) == 2
    # Guard the shape the fix has to translate: the real store returns head
    # objects (the smoke-suite fakes return plain id strings).
    assert heads[0].correlation_id == uuid.UUID(str(cid))

    rt = SimpleNamespace(
        ledger=ledger,
        sandbox=None,
        db=SimpleNamespace(),
        vector_store=None,
        graph_store=None,
        queue=None,
        model_router=None,
    )

    info = await _build_info(settings, rt)

    assert info["open_tasks"] == [str(cid)]
