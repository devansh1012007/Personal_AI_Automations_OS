"""A cancellation delivered while a BEGIN is in flight (issue #119).

Why this test exists
--------------------
The dashboard's cancel aborts the loop-owned drive task at whatever await
point it happens to be parked on. When that point is the ``BEGIN IMMEDIATE``
inside :meth:`Database.transaction`, aiosqlite has *already queued* the
statement and its worker thread runs every queued statement even after the
awaiting future is cancelled — so the write connection is left holding an
open transaction that no rollback will ever see (the transaction body was
never entered). Handing that connection to the next writer is the
"cannot start a transaction within a transaction" poison: a cancelled
drive used to leave the re-drive dead on it (the flaky
``test_a_cancelled_real_drive_is_re_drivable_to_committed`` failure).

The fix at the source: the transaction context replaces the connection on
that exit, the same unknown-state discipline ``_rollback`` already applies.

How the race is made deterministic
----------------------------------
The test wraps ``aiosqlite.Connection.execute`` so the BEGIN runs as its
own inner task — the orphan the worker thread will run regardless — and
parks the caller exactly where aiosqlite parks it: after the statement is
queued, with the future still pending. The test then cancels the writer at
that await, which is precisely where a dashboard cancel can land.
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiosqlite
import pytest

from paa.storage.relational.database import Database

# The orphaned BEGIN tasks the patched ``execute`` creates; holding the
# references keeps ruff's dangling-task rule (RUF006) honest while the
# statement runs out its life on the worker thread.
_ORPHANS: set[asyncio.Task[Any]] = set()


class _PatchedExecute:
    """The patched ``execute``'s return: awaitable + async context manager.

    aiosqlite's ``execute`` is a sync method returning a cursor that is both
    awaitable and an async context manager, so the patch must keep that
    shape — a plain ``async def`` replacement breaks every ``async with
    conn.execute(...)`` caller in the database layer.
    """

    def __init__(self, runner: Any) -> None:
        self._runner = runner

    def __await__(self) -> Any:
        return self._runner().__await__()

    async def __aenter__(self) -> Any:
        return await self._runner()

    async def __aexit__(self, *exc: Any) -> None:
        return None


async def test_a_cancel_during_begin_leaves_the_next_write_working(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await db.execute("CREATE TABLE probe (x INTEGER)")
    original_execute = aiosqlite.Connection.execute
    begin_queued = asyncio.Event()
    never = asyncio.Event()  # never set: only the test's cancel ends the park
    parked = [False]  # the first BEGIN parks; the rest run for real

    def _begin_parked_patched(
        self: aiosqlite.Connection, sql: Any, parameters: Any = None
    ) -> Any:
        # A sync def on purpose: aiosqlite's ``execute`` is sync and
        # returns an awaitable, context-manager cursor, and the patch must
        # keep that shape or every ``async with conn.execute(...)`` caller
        # in the database layer breaks.
        if not str(sql).strip().upper().startswith("BEGIN") or parked[0]:
            # Non-BEGIN statements — and every BEGIN after the first — run
            # the real machinery: later writes are the proof the replaced
            # connection is actually clean.
            return _PatchedExecute(
                lambda: original_execute(self, sql, parameters)
            )

        async def _park() -> Any:
            # The orphan: the real BEGIN as its own task. aiosqlite's
            # ``_execute`` puts the statement into the worker-thread queue
            # before awaiting the future, and the thread runs it even after
            # that future is cancelled — this task is the statement nobody
            # is left waiting on. The set holds the reference so the orphan
            # is never garbage-collected mid-statement.
            orphan = asyncio.ensure_future(
                original_execute(self, sql, parameters)
            )
            _ORPHANS.add(orphan)
            parked[0] = True
            # One yield is enough for the coroutine to run to its first
            # await, which is past the queue put: the statement is on the
            # thread.
            await asyncio.sleep(0)
            begin_queued.set()
            # Park where the future is still pending — the exact
            # suspension point a dashboard cancel can hit.
            await never.wait()
            return None

        return _PatchedExecute(_park)

    monkeypatch.setattr(aiosqlite.Connection, "execute", _begin_parked_patched)

    writer = asyncio.create_task(db.execute("INSERT INTO probe VALUES (1)"))
    await asyncio.wait_for(begin_queued.wait(), timeout=5.0)
    writer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await writer
    # The worker thread has run the orphaned BEGIN by now; without the fix
    # the write connection holds that open transaction and the next BEGIN
    # dies on it.
    await asyncio.sleep(0.05)

    await db.execute("INSERT INTO probe VALUES (2)")
    assert await db.fetch_value("SELECT COUNT(*) FROM probe") == 1
