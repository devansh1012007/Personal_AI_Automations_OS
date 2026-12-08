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

    heads = await ledger.open_correlations()
    assert len(heads) == 1
    # Guard the shape the fix has to translate: the real store returns head
    # objects (the smoke-suite fakes return plain id strings).
    assert heads[0].correlation_id == uuid.UUID(str(cid))

    rows = await _gather_rows(SimpleNamespace(ledger=ledger))

    assert [str(row.correlation_id) for row in rows] == [str(cid)]
    assert rows[0].phase == TaskPhase.CREATED
    assert rows[0].goal_preview == "ship the widget"


async def test_open_tasks_info_lists_uuid_strings_from_a_real_ledger(
    db: Database, ledger: LedgerStore, settings: object
) -> None:
    """``_build_info`` must translate heads to ids exactly like ``_gather_rows``.

    The runtime-info dict feeds the dashboard's "open tasks" row and the
    ``/health`` mirror, and both consume the entries as correlation-id
    strings. ``str(CorrelationHead)`` is the head's repr
    (``CorrelationHead(<uuid> v<n> <event>)``), not the id — a runner that
    stringifies the head object verbatim publishes garbage ids there while
    the count silently stays right, so this pins the entry shape.
    """
    cid = new_correlation_id()
    await ledger.append(
        LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"request": {}})
    )

    # The real-shaped surface: open_correlations returns CorrelationHead rows.
    heads = await ledger.open_correlations()
    assert heads and heads[0].correlation_id == uuid.UUID(str(cid))

    info = await _build_info(
        settings,
        SimpleNamespace(
            ledger=ledger,
            db=SimpleNamespace(),
            sandbox=None,
            vector_store=None,
            graph_store=None,
            queue=None,
            model_router=None,
        ),
    )

    assert info["open_tasks"] == [str(cid)]
