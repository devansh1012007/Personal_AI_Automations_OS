"""SQLite-backed durable queue and distributed lock.

SPEC DEVIATION (docs/adr/0005): this is the default dispatch fabric in place of
RFC §6's eleven Redis Streams. It trades cross-machine reach — which a
single-user local-first runtime does not need — for durability that costs
nothing to obtain: the queue lives in the same database file and the same WAL
as the ledger, so "message enqueued" and "event appended" survive a crash
together instead of one outliving the other.

Correctness rests on one property, and every method here is arranged to
preserve it: **a claim is a single transaction**. Selecting candidate rows and
marking them claimed cannot be interleaved, so two consumers racing on the same
stream can never both be handed the same message. Doing the select and the
update as separate statements outside a transaction is the natural way to write
this code, and it is silently wrong under concurrency — it duplicates work only
under load, which is exactly when duplication is most expensive.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog

from paa.config import QueueSettings
from paa.core.types import as_text, as_uuid
from paa.storage.queue.base import (
    DEFAULT_PRIORITY,
    DistributedLock,
    MessageQueue,
    QueueMessage,
    StreamName,
)
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.database import dumps, from_iso, loads, to_iso, utc_now

__all__ = ["SqliteDistributedLock", "SqliteMessageQueue"]

log = structlog.get_logger(__name__)

#: Cap on a persisted failure string. A nacked message can carry a full
#: traceback, and an unbounded column would let one pathological consumer bloat
#: the database that the ledger also lives in.
_MAX_ERROR_CHARS = 2000

# Every statement below is a plain literal rather than an f-string over a shared
# column list. Repeating the projection costs a few lines and buys the guarantee
# that no query in this module is assembled at runtime — the only way to be
# certain a queue that stores caller-supplied payloads cannot construct SQL.

_INSERT_SQL = """
INSERT INTO queue_messages (
    id, stream, correlation_id, session_id, priority, payload,
    status, attempts, max_attempts, visible_after, enqueued_at
) VALUES (?, ?, ?, ?, ?, ?, 'ready', 0, ?, ?, ?)
"""

# Dispatch order is the RFC §6 contract: priority band first, FIFO inside it.
# ``arrival_seq`` breaks exact ``enqueued_at`` ties — two messages enqueued
# inside the same clock tick must still dispatch in insertion order, and on
# Windows the system clock is coarse enough for that to happen in practice.
# The column is filled by the engine (a rowid capture on SQLite, an identity
# column on the server substrate), so the ordering does not depend on which
# one is in use.
_SELECT_READY_SQL = """
SELECT id, stream, correlation_id, session_id, priority, payload,
       attempts, max_attempts, enqueued_at, visible_after
FROM queue_messages
WHERE stream = ? AND status = 'ready' AND visible_after <= ?
ORDER BY priority ASC, enqueued_at ASC, arrival_seq ASC
LIMIT ?
"""

_MARK_CLAIMED_SQL = """
UPDATE queue_messages
SET status = 'claimed', claimed_by = ?, claimed_at = ?, visible_after = ?
WHERE id = ? AND status = 'ready'
RETURNING id
"""

_SELECT_EXPIRED_SQL = """
SELECT id, stream, correlation_id, session_id, priority, payload,
       attempts, max_attempts, enqueued_at, visible_after, claimed_by
FROM queue_messages
WHERE status = 'claimed' AND visible_after <= ?
ORDER BY visible_after ASC
"""

_SELECT_ONE_SQL = """
SELECT id, stream, correlation_id, session_id, priority, payload,
       attempts, max_attempts, enqueued_at, visible_after, status
FROM queue_messages
WHERE id = ?
"""

_SELECT_DEAD_SQL = """
SELECT id, stream, correlation_id, session_id, priority, payload,
       attempts, max_attempts, enqueued_at, visible_after
FROM queue_messages
WHERE stream = ? AND status = 'dead'
ORDER BY enqueued_at DESC
LIMIT ?
"""

_RECLAIM_TO_READY_SQL = """
UPDATE queue_messages
SET status = 'ready', attempts = ?, visible_after = ?, claimed_by = NULL,
    claimed_at = NULL, last_error = 'visibility timeout elapsed without ack'
WHERE id = ?
"""

_RECLAIM_TO_DEAD_SQL = """
UPDATE queue_messages
SET status = 'dead', attempts = ?, completed_at = ?,
    last_error = 'visibility timeout elapsed without ack; attempts exhausted'
WHERE id = ?
"""

_NACK_SQL = """
UPDATE queue_messages
SET attempts = ?, status = ?, visible_after = ?, completed_at = ?, last_error = ?,
    claimed_by = NULL, claimed_at = NULL
WHERE id = ?
"""

_ACQUIRE_LOCK_SQL = """
INSERT INTO queue_locks (lock_key, holder, acquired_at, expires_at)
VALUES (?, ?, ?, ?)
ON CONFLICT(lock_key) DO UPDATE SET
    holder      = excluded.holder,
    acquired_at = excluded.acquired_at,
    expires_at  = excluded.expires_at
WHERE queue_locks.expires_at <= excluded.acquired_at
   OR queue_locks.holder = excluded.holder
"""

# Retention sweeps (spec §6.2). The DELETE targets a subquery of ids rather
# than deleting straight off the WHERE, so the LIMIT bounds the statement —
# an unbounded DELETE over months of done rows is exactly the unbounded
# work unit the retention policy exists to prevent. Total order (completed_at,
# id) per the house LIMIT rule; ``id`` is unique, so the cut is reproducible.
_PURGE_DONE_SQL = """
DELETE FROM queue_messages
WHERE id IN (
    SELECT id FROM queue_messages
    WHERE status = 'done' AND completed_at < ?
    ORDER BY completed_at ASC, id ASC
    LIMIT ?
)
"""

_SELECT_DEAD_EXPIRED_SQL = """
SELECT id FROM queue_messages
WHERE status = 'dead' AND completed_at < ?
ORDER BY completed_at ASC, id ASC
LIMIT ?
"""

# The dry-run half of the dead-letter sweep: the same status/cutoff
# predicates :meth:`purge_dead_older_than` deletes by, counted rather than
# deleted (and with no LIMIT — the census owes the whole backlog the looping
# purge retires, not one batch's worth).
_COUNT_DEAD_EXPIRED_SQL = """
SELECT COUNT(*) FROM queue_messages
WHERE status = 'dead' AND completed_at < ?
"""

_SELECT_LIVE_FOR_CORRELATION_SQL = """
SELECT COUNT(*) FROM queue_messages
WHERE stream = ? AND correlation_id = ? AND status IN ('ready', 'claimed')
"""



class SqliteMessageQueue(MessageQueue):
    """Durable queue over the existing ``queue_messages`` table.

    Uses the shared :class:`~paa.storage.relational.database.Database` rather
    than its own connections: SQLite permits exactly one writer, so a second
    connection pool would contend with the ledger for the write lock and
    convert a fast dispatch into an ``SQLITE_BUSY`` retry storm.
    """

    def __init__(self, db: RelationalBackend, settings: QueueSettings | None = None) -> None:
        self._db = db
        self._settings = settings or QueueSettings()

    # -- publish -----------------------------------------------------------

    async def enqueue(
        self,
        stream: StreamName,
        payload: dict[str, object],
        *,
        priority: int = DEFAULT_PRIORITY,
        correlation_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        delay_seconds: float = 0.0,
        max_attempts: int | None = None,
    ) -> QueueMessage:
        now = utc_now()
        visible_after = now + timedelta(seconds=max(0.0, delay_seconds))
        message = QueueMessage(
            id=str(uuid.uuid4()),
            stream=stream,
            correlation_id=correlation_id,
            session_id=session_id,
            priority=priority,
            payload=dict(payload),
            attempts=0,
            # ``is not None``, not ``or``: the contract is "``None`` means
            # default", and ``or`` would additionally map an explicit 0 — out
            # of contract (``QueueMessage.max_attempts`` is ``Field(ge=1)``)
            # — onto a plausible-looking 3, silently converting a caller
            # mistake into normal-looking behaviour. Passing it through lets
            # the model's own validation refuse it where the mistake is
            # visible, at the enqueue call site.
            max_attempts=(
                max_attempts if max_attempts is not None else self._settings.max_delivery_attempts
            ),
            enqueued_at=now,
            visible_after=visible_after,
        )

        await self._db.execute(
            _INSERT_SQL,
            (
                message.id,
                message.stream.value,
                str(correlation_id) if correlation_id else None,
                str(session_id) if session_id else None,
                message.priority,
                dumps(message.payload),
                message.max_attempts,
                to_iso(visible_after),
                to_iso(now),
            ),
        )

        log.debug(
            "queue.enqueued",
            message_id=message.id,
            stream=stream.value,
            priority=priority,
            delay_seconds=delay_seconds,
            correlation_id=str(correlation_id) if correlation_id else None,
        )
        return message

    # -- consume -----------------------------------------------------------

    async def claim(
        self,
        stream: StreamName,
        consumer: str,
        *,
        limit: int = 1,
        visibility_timeout: float | None = None,
    ) -> list[QueueMessage]:
        """Take up to ``limit`` messages, atomically.

        The select and the mark-claimed update share one transaction. On the
        SQLite substrate that is the entire concurrency guarantee:
        ``Database.transaction`` holds an in-process asyncio lock *and* opens
        ``BEGIN IMMEDIATE``, so neither a sibling coroutine nor a second
        process can observe a row between it being chosen and it being marked.

        The server substrate makes no such promise — its transaction is READ
        COMMITTED with no application-side lock, so two claimers can both
        *select* the same ``ready`` rows. The mark is therefore conditional
        (``AND status = 'ready' ... RETURNING id``) and the result is built
        from the ids that statement actually returned: the status itself is
        the arbiter, and the loser of a race returns fewer messages instead
        of silently duplicating the winner's — the same guard the cold-lake
        claim carries in its WHERE clause.
        """
        if limit <= 0:
            return []

        timeout = (
            visibility_timeout
            if visibility_timeout is not None
            else self._settings.visibility_timeout_seconds
        )

        async with self._db.transaction() as conn:
            # Sampled after the lock is held, not before. The dispatch
            # threshold and the visibility deadline must be measured from the
            # actual claim instant: ``Database.transaction`` can wait on the
            # process-wide asyncio lock and (on SQLite) ``BEGIN IMMEDIATE``'s
            # busy timeout, and a ``now`` sampled before that wait would
            # shorten every window by the wait — with a caller-chosen small
            # visibility_timeout, the deadline could already be in the past
            # when the message is handed over, so ``reclaim_expired`` would
            # immediately requeue in-flight work.
            now = utc_now()
            now_iso = to_iso(now)
            deadline = now + timedelta(seconds=timeout)
            deadline_iso = to_iso(deadline)
            async with conn.execute(_SELECT_READY_SQL, (stream.value, now_iso, limit)) as cur:
                rows = list(await cur.fetchall())
            if not rows:
                return []
            # Per-row mark via execute(), not executemany: executemany cannot
            # RETURNING, and the returned ids are the claim's authority — on
            # the server substrate a row another claimer already flipped
            # fails the ``status = 'ready'`` predicate and is not reported
            # as ours (on SQLite, inside BEGIN IMMEDIATE, the predicate is
            # trivially true and every returned id is ours).
            claimed_ids: set[str] = set()
            for row in rows:
                async with conn.execute(
                    _MARK_CLAIMED_SQL,
                    (consumer, now_iso, deadline_iso, row["id"]),
                ) as cur:
                    claimed_ids.update(as_text(marked["id"]) for marked in await cur.fetchall())

        claimed = [
            _row_to_message(row).model_copy(update={"visible_after": deadline})
            for row in rows
            if as_text(row["id"]) in claimed_ids
        ]
        log.debug(
            "queue.claimed",
            stream=stream.value,
            consumer=consumer,
            count=len(claimed),
            visibility_timeout=timeout,
        )
        return claimed

    async def ack(self, message_id: str) -> bool:
        """Retire a message.

        Accepts a message in either ``ready`` or ``claimed`` state so that an
        ack arriving just after a visibility-timeout reclaim still retires the
        work rather than erroring. The residual race — a late ack retiring a
        message a second consumer has since claimed — is handled a layer up:
        every consumer writes through the ledger's idempotency key, so the
        duplicate execution is suppressed rather than committed twice.
        """
        changed = await self._db.execute(
            "UPDATE queue_messages SET status = 'done', completed_at = ?, "
            "claimed_by = NULL, claimed_at = NULL "
            "WHERE id = ? AND status IN ('ready', 'claimed')",
            (to_iso(utc_now()), message_id),
        )
        if changed:
            log.debug("queue.acked", message_id=message_id)
        return changed > 0

    async def nack(
        self,
        message_id: str,
        error: str | BaseException,
        *,
        retry_delay_seconds: float = 0.0,
    ) -> QueueMessage | None:
        """Record a failure and either reschedule or dead-letter.

        Read-modify-write inside one transaction: ``attempts`` is compared
        against ``max_attempts`` in the same statement sequence that increments
        it, so two concurrent nacks on one message cannot both see the
        pre-increment value and grant an extra retry past the ceiling.
        """
        detail = str(error)[:_MAX_ERROR_CHARS]
        now = utc_now()

        async with self._db.transaction() as conn:
            async with conn.execute(_SELECT_ONE_SQL, (message_id,)) as cur:
                row = await cur.fetchone()

            if row is None or row["status"] in ("done", "dead"):
                return None

            attempts = int(row["attempts"]) + 1
            exhausted = attempts >= int(row["max_attempts"])
            if exhausted:
                status, visible_after, completed_at = "dead", now, to_iso(now)
            else:
                status = "ready"
                visible_after = now + timedelta(seconds=max(0.0, retry_delay_seconds))
                completed_at = None

            await conn.execute(
                _NACK_SQL,
                (attempts, status, to_iso(visible_after), completed_at, detail, message_id),
            )

        updated = _row_to_message(row).model_copy(
            update={"attempts": attempts, "visible_after": visible_after}
        )
        if exhausted:
            # Operationally significant: a dead letter is work the runtime has
            # given up on, and nothing else will surface it.
            log.warning(
                "queue.dead_lettered",
                message_id=message_id,
                stream=updated.stream.value,
                attempts=attempts,
                error=detail[:200],
            )
        else:
            log.debug(
                "queue.nacked",
                message_id=message_id,
                attempts=attempts,
                max_attempts=updated.max_attempts,
                retry_delay_seconds=retry_delay_seconds,
            )
        return updated

    # -- recovery ----------------------------------------------------------

    async def reclaim_expired(self) -> int:
        """Redeliver claims whose visibility window lapsed.

        A timeout is counted as a failed attempt. Without that, a message that
        reliably kills whichever worker picks it up would cycle forever: it
        never nacks (the consumer died before it could), so ``attempts`` would
        never reach the dead-letter ceiling and the poison message would take
        down worker after worker indefinitely.

        Returns the number of messages moved out of the expired-claim state,
        counting both those returned to ``ready`` and those dead-lettered.
        """
        now = utc_now()
        now_iso = to_iso(now)

        async with self._db.transaction() as conn:
            async with conn.execute(_SELECT_EXPIRED_SQL, (now_iso,)) as cur:
                rows = list(await cur.fetchall())
            if not rows:
                return 0

            revive: list[tuple[object, ...]] = []
            bury: list[tuple[object, ...]] = []
            for row in rows:
                attempts = int(row["attempts"]) + 1
                if attempts >= int(row["max_attempts"]):
                    bury.append((attempts, now_iso, row["id"]))
                else:
                    revive.append((attempts, now_iso, row["id"]))

            if revive:
                await conn.executemany(_RECLAIM_TO_READY_SQL, revive)
            if bury:
                await conn.executemany(_RECLAIM_TO_DEAD_SQL, bury)

        log.warning(
            "queue.reclaimed_expired",
            redelivered=len(revive),
            dead_lettered=len(bury),
        )
        return len(rows)

    # -- inspection --------------------------------------------------------

    async def depth(self, stream: StreamName) -> int:
        value = await self._db.fetch_value(
            "SELECT COUNT(*) FROM queue_messages "
            "WHERE stream = ? AND status IN ('ready', 'claimed')",
            (stream.value,),
        )
        return int(value or 0)

    async def dead_letters(self, stream: StreamName, limit: int = 100) -> list[QueueMessage]:
        rows = await self._db.fetch_all(_SELECT_DEAD_SQL, (stream.value, limit))
        return [_row_to_message(row) for row in rows]

    async def purge(self, stream: StreamName) -> int:
        removed = await self._db.execute(
            "DELETE FROM queue_messages WHERE stream = ?", (stream.value,)
        )
        log.info("queue.purged", stream=stream.value, removed=removed)
        return removed

    async def purge_done_older_than(self, cutoff: datetime, *, limit: int = 500) -> int:
        """Retention sweep of ``done`` rows (spec §6.2), one bounded batch.

        Done rows are invisible to :meth:`depth` (it counts ``ready`` and
        ``claimed`` only), so this changes no dispatch behaviour — it bounds
        the table's growth, which is all INV-10's F-1 asked for. Re-running
        over an already-swept cutoff removes 0: idempotent by construction.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        removed = await self._db.execute(_PURGE_DONE_SQL, (to_iso(cutoff), limit))
        if removed:
            log.info("queue.retention_swept", status="done", removed=removed)
        return removed

    async def purge_dead_older_than(self, cutoff: datetime, *, limit: int = 500) -> int:
        """Retention sweep of dead letters — evidence, so each id is named.

        The ids are selected before any row goes so the WARNING names exactly
        what was destroyed; the delete then re-states the status/cutoff
        predicates so a row that moved states between the two statements
        (reclaim revived it — it cannot: ``dead`` is terminal here, but the
        belt costs nothing) is left alone rather than deleted off stale
        assumptions.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        rows = await self._db.fetch_all(_SELECT_DEAD_EXPIRED_SQL, (to_iso(cutoff), limit))
        ids = [as_text(row["id"]) for row in rows]
        if not ids:
            return 0
        for message_id in ids:
            # The audit trail for evidence being destroyed: the log line is
            # all that survives the row.
            log.warning("queue.dead_letter_expired", message_id=message_id)
        placeholders = ",".join("?" * len(ids))
        removed = await self._db.execute(
            f"DELETE FROM queue_messages WHERE id IN ({placeholders}) "  # noqa: S608
            "AND status = 'dead' AND completed_at < ?",
            (*ids, to_iso(cutoff)),
        )
        log.info("queue.retention_swept", status="dead", removed=removed)
        return removed

    async def count_dead_older_than(self, cutoff: datetime) -> int:
        """The dead-letter census — rows the purge's predicate would take.

        The same ``status = 'dead' AND completed_at < cutoff`` predicate
        :meth:`purge_dead_older_than` selects and deletes by, so the count
        is exactly what a looping purge of this cutoff retires — the
        sweeper's dry-run preview reads this and nothing else.
        """
        value = await self._db.fetch_value(_COUNT_DEAD_EXPIRED_SQL, (to_iso(cutoff),))
        return int(value or 0)

    async def requeue_if_absent(
        self,
        stream: StreamName,
        payload: dict[str, object],
        *,
        correlation_id: uuid.UUID | None = None,
        session_id: uuid.UUID | None = None,
        delay_seconds: float = 0.0,
        max_attempts: int | None = None,
    ) -> QueueMessage | None:
        """The guarded enqueue the recovery requeue dedupes on (T-302).

        The live-message check runs here at the queue layer so the recovery
        engine does not need its own read-only probe against our table (the
        shape it hand-rolled in ``_lineage_has_live_message``), and so the
        same guarantee is one door for every caller.

        The check and the insert share one ``BEGIN IMMEDIATE`` transaction —
        the same guarantee :meth:`claim` rests on — so two requeues racing
        on one lineage cannot both observe "no live row": the loser's count
        sees the winner's insert and suppresses. Written as a count outside
        the write transaction and an insert after it, that interleave is
        the double-enqueue of fault class 6 — the module docstring's
        "silently wrong under concurrency" case, arriving from concurrent
        sweeps instead of concurrent claims. Scope: that atomicity is the
        SQLite relational backend's write lock; the same queue wired over
        a PostgreSQL relational backend has no unique index on
        ``(stream, correlation_id)`` and no application-side lock, so the
        interleave remains possible there (the documented server-topology
        caveat; the default sqlite topology is closed).
        """
        if correlation_id is None:
            return await self.enqueue(
                stream,
                payload,
                correlation_id=None,
                session_id=session_id,
                delay_seconds=delay_seconds,
                max_attempts=max_attempts,
            )
        now = utc_now()
        visible_after = now + timedelta(seconds=max(0.0, delay_seconds))
        # Mirrors ``enqueue``'s construction exactly — the ``is not None``
        # max_attempts contract included — rather than calling it, because
        # enqueue self-transacts and the guarded form must hold the write
        # transaction across the check *and* the insert.
        message = QueueMessage(
            id=str(uuid.uuid4()),
            stream=stream,
            correlation_id=correlation_id,
            session_id=session_id,
            priority=DEFAULT_PRIORITY,
            payload=dict(payload),
            attempts=0,
            max_attempts=(
                max_attempts if max_attempts is not None else self._settings.max_delivery_attempts
            ),
            enqueued_at=now,
            visible_after=visible_after,
        )
        async with self._db.transaction() as conn:
            async with conn.execute(
                _SELECT_LIVE_FOR_CORRELATION_SQL, (stream.value, str(correlation_id))
            ) as cur:
                row = await cur.fetchone()
            if row is not None and int(row[0] or 0) > 0:
                log.info(
                    "queue.requeue_suppressed",
                    stream=stream.value,
                    correlation_id=str(correlation_id),
                )
                return None
            await conn.execute(
                _INSERT_SQL,
                (
                    message.id,
                    message.stream.value,
                    str(correlation_id) if correlation_id else None,
                    str(session_id) if session_id else None,
                    message.priority,
                    dumps(message.payload),
                    message.max_attempts,
                    to_iso(visible_after),
                    to_iso(now),
                ),
            )
        log.debug(
            "queue.enqueued",
            message_id=message.id,
            stream=stream.value,
            priority=message.priority,
            delay_seconds=delay_seconds,
            correlation_id=str(correlation_id),
        )
        return message

    async def close(self) -> None:
        """No-op: the :class:`Database` belongs to the caller, not to us.

        Closing a substrate a queue merely borrowed would tear the ledger out
        from under every other subsystem sharing it.
        """
        return None


class SqliteDistributedLock(DistributedLock):
    """TTL lock over the existing ``queue_locks`` table.

    "Distributed" is accurate even here: the lock is enforced by SQLite's own
    write serialisation, so it holds across processes sharing the database file,
    not merely across coroutines in one interpreter.
    """

    def __init__(self, db: RelationalBackend, settings: QueueSettings | None = None) -> None:
        self._db = db
        self._settings = settings or QueueSettings()

    @property
    def default_ttl(self) -> float:
        """RFC §1.4 ``lock:entity:*`` lease length."""
        return self._settings.entity_lock_ttl_seconds

    async def acquire(self, key: str, holder: str, ttl: float) -> bool:
        """Take the lock if it is free, expired, or already ours.

        Expiry is evaluated here rather than by a background reaper: a holder
        that crashed cannot run cleanup, so the only reliable moment to notice
        a dead lease is when someone next wants the key. Re-acquisition by the
        current holder is allowed and simply extends the lease, which keeps
        ``acquire`` idempotent under at-least-once retry.
        """
        if ttl <= 0:
            raise ValueError(f"lock ttl must be positive, got {ttl}")

        now = utc_now()
        now_iso = to_iso(now)
        expires_iso = to_iso(now + timedelta(seconds=ttl))

        async with self._db.transaction() as conn:
            await conn.execute(_ACQUIRE_LOCK_SQL, (key, holder, now_iso, expires_iso))
            # Re-read rather than trust the upsert's rowcount: a conditional
            # ``DO UPDATE ... WHERE`` reports zero changes both when we lost the
            # race and when the write was a no-op, and those must not be
            # conflated. The row itself is unambiguous.
            async with conn.execute(
                "SELECT holder, expires_at FROM queue_locks WHERE lock_key = ?", (key,)
            ) as cur:
                row = await cur.fetchone()

        # ``expires_at`` comes back as an ISO string on SQLite and as a native
        # ``datetime`` from the server substrate's TIMESTAMPTZ column, so the
        # comparison is made on the parsed datetime on both engines —
        # ``datetime > str`` would raise ``TypeError`` on the engine
        # ``schema_postgres.sql`` exists to support. Same coercion
        # ``_row_to_message`` applies.
        won = (
            row is not None
            and row["holder"] == holder
            and from_iso(row["expires_at"]) > now
        )
        log.debug("queue.lock_acquire", lock_key=key, holder=holder, acquired=won)
        return won

    async def release(self, key: str, holder: str) -> bool:
        """Release only if ``holder`` owns the lock.

        The ``holder`` predicate is the whole safety story. Without it a stalled
        process whose lease already expired and passed to someone else would
        delete the *new* owner's lock on wake-up, and two workers would then
        both believe they held exclusive access to the same entity.
        """
        changed = await self._db.execute(
            "DELETE FROM queue_locks WHERE lock_key = ? AND holder = ?", (key, holder)
        )
        released = changed > 0
        if not released:
            log.debug("queue.lock_release_refused", lock_key=key, holder=holder)
        return released

    async def refresh(self, key: str, holder: str, ttl: float) -> bool:
        """Extend a live lease we own.

        Refuses an already-expired lease: once it lapsed the key was up for
        grabs, and silently resurrecting it could steal the lock back from a
        holder that legitimately acquired it in the interim.
        """
        if ttl <= 0:
            raise ValueError(f"lock ttl must be positive, got {ttl}")

        now_iso = to_iso(utc_now())
        expires_iso = to_iso(utc_now() + timedelta(seconds=ttl))
        changed = await self._db.execute(
            "UPDATE queue_locks SET expires_at = ? "
            "WHERE lock_key = ? AND holder = ? AND expires_at > ?",
            (expires_iso, key, holder, now_iso),
        )
        return changed > 0

    async def current_holder(self, key: str) -> str | None:
        """Who holds ``key`` right now, ignoring lapsed leases. Diagnostics only."""
        row = await self._db.fetch_one(
            "SELECT holder, expires_at FROM queue_locks WHERE lock_key = ?", (key,)
        )
        # Coerced like ``acquire``: the column is TIMESTAMPTZ on the server
        # substrate and comes back as a ``datetime`` there, and comparing it
        # against an ISO string would raise.
        if row is None or from_iso(row["expires_at"]) <= utc_now():
            return None
        return str(row["holder"])


def _row_to_message(row: Any) -> QueueMessage:
    return QueueMessage(
        id=as_text(row["id"]),
        stream=StreamName(row["stream"]),
        correlation_id=as_uuid(row["correlation_id"]) if row["correlation_id"] else None,
        session_id=as_uuid(row["session_id"]) if row["session_id"] else None,
        priority=int(row["priority"]),
        payload=loads(row["payload"], {}),
        attempts=int(row["attempts"]),
        max_attempts=int(row["max_attempts"]),
        enqueued_at=from_iso(row["enqueued_at"]),
        visible_after=from_iso(row["visible_after"]),
    )
