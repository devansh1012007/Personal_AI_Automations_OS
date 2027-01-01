"""Append-only ledger store.

Every write goes through :meth:`LedgerStore.append`, which inside a single
transaction:

1. suppresses duplicates via the idempotency key,
2. assigns the next per-correlation ``state_version``,
3. links the event into the hash chain,
4. inserts the row,
5. updates the open-correlation projection.

Steps 2-5 must be atomic. If ``state_version`` were assigned outside the
transaction two concurrent appends could claim the same version, and the
``uq_ledger_version`` constraint would reject one of them after the caller had
already been told it succeeded.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import structlog

from paa.core.errors import LedgerError
from paa.core.types import TERMINAL_EVENTS, CorrelationId, EventType, as_uuid
from paa.ledger.events import GENESIS_HASH, LedgerEvent
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.connection import TransactionConnection
from paa.storage.relational.database import dumps, from_iso, loads, to_iso, utc_now
from paa.storage.relational.errors import UniqueViolation

__all__ = ["CorrelationHead", "LedgerListener", "LedgerStore"]

log = structlog.get_logger(__name__)

_INSERT_SQL = """
INSERT INTO system_state_ledger (
    event_id, correlation_id, session_id, causation_id, state_version,
    idempotency_key, attempt, discriminator, event_type, execution_mode,
    agent_role, allocated_worker_image, payload, prev_hash, event_hash, recorded_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
RETURNING sequence_id
"""

_HEAD_UPSERT_SQL = """
INSERT INTO system_state_correlation_head (
    correlation_id, session_id, latest_sequence_id, latest_state_version,
    latest_event_type, latest_event_hash, execution_mode, is_terminal,
    opened_at, updated_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(correlation_id) DO UPDATE SET
    session_id           = COALESCE(excluded.session_id, system_state_correlation_head.session_id),
    latest_sequence_id   = excluded.latest_sequence_id,
    latest_state_version = excluded.latest_state_version,
    latest_event_type    = excluded.latest_event_type,
    latest_event_hash    = excluded.latest_event_hash,
    execution_mode       = excluded.execution_mode,
    is_terminal          = excluded.is_terminal,
    updated_at           = excluded.updated_at
"""

_SELECT_COLUMNS = """
    sequence_id, event_id, correlation_id, session_id, causation_id, state_version,
    idempotency_key, attempt, discriminator, event_type, execution_mode, agent_role,
    allocated_worker_image, payload, prev_hash, event_hash, recorded_at
"""


class _UnknownEventType(str):
    """A head row's event-type value this build does not know.

    The event-type vocabulary is additive: a database written by a newer
    binary (or a row whose value is simply corrupt) can carry a string this
    build has no :class:`EventType` for. The replay fold's rule for exactly
    this situation is "record it, never raise" — the fold must be total —
    and the head projection obeys the same rule: the raw value is kept as a
    ``str`` that still answers ``.value`` (every consumer reads the head's
    event type through ``.value``), so one unreadable head degrades itself
    instead of aborting :meth:`LedgerStore.open_correlations` — and with it
    the boot sweep that recovers *every* open lineage.
    """

    @property
    def value(self) -> str:
        return str(self)


class CorrelationHead:
    """Current position of one task lineage. Row of the head projection."""

    __slots__ = (
        "correlation_id",
        "execution_mode",
        "is_terminal",
        "latest_event_type",
        "latest_sequence_id",
        "latest_state_version",
        "opened_at",
        "session_id",
        "updated_at",
    )

    def __init__(self, row: Any) -> None:
        self.correlation_id = as_uuid(row["correlation_id"])
        self.session_id = as_uuid(row["session_id"]) if row["session_id"] else None
        self.latest_sequence_id: int = row["latest_sequence_id"]
        self.latest_state_version: int = row["latest_state_version"]
        try:
            self.latest_event_type: EventType | _UnknownEventType = EventType(
                row["latest_event_type"]
            )
        except ValueError:
            # Unknown to this build (newer vocabulary) or corrupt. Tolerated,
            # not fatal: a strict parse here would raise out of
            # ``open_correlations`` — which the boot sweep calls *outside*
            # its per-lineage guard — and one such row would abort recovery
            # for every healthy lineage too.
            self.latest_event_type = _UnknownEventType(str(row["latest_event_type"]))
        self.execution_mode: str = row["execution_mode"]
        self.is_terminal: bool = bool(row["is_terminal"])
        self.opened_at: datetime = from_iso(row["opened_at"])
        self.updated_at: datetime = from_iso(row["updated_at"])

    def age_seconds(self, *, now: datetime | None = None) -> float:
        return ((now or utc_now()) - self.updated_at).total_seconds()

    def __repr__(self) -> str:
        return (
            f"CorrelationHead({self.correlation_id} v{self.latest_state_version} "
            f"{self.latest_event_type.value}{' TERMINAL' if self.is_terminal else ''})"
        )


class LedgerStore:
    """The append-only event log."""

    def __init__(self, db: RelationalBackend) -> None:
        self._db = db

    # -- writes ------------------------------------------------------------

    async def append(self, event: LedgerEvent) -> LedgerEvent:
        """Persist one event and return its sealed form.

        On a duplicate idempotency key the *existing* event is returned rather
        than raising. Suppression is the normal, expected outcome of
        at-least-once delivery, and forcing every caller to catch an exception
        for the happy path would be noise.
        """
        key = event.idempotency_key

        async with self._db.transaction() as conn:
            # Serialise writers for this lineage before the tip is read. The
            # read-then-write that assigns ``state_version`` is only atomic
            # if two writers for the same lineage cannot interleave — on
            # SQLite the backend's write lock covers it, on a server
            # substrate the lock has to be taken in the server. Without it a
            # second writer would collide with the first on the unique
            # constraint and the append would fail where SQLite succeeds.
            await self._db.dialect.lock_correlation(conn, str(event.correlation_id))

            existing = await self._find_by_key(conn, key)
            if existing is not None:
                log.debug(
                    "ledger.duplicate_suppressed",
                    idempotency_key=key[:16],
                    event_type=event.event_type.value,
                    correlation_id=str(event.correlation_id),
                )
                return existing

            version, prev_hash = await self._chain_tip(conn, event.correlation_id)
            sealed = event.sealed(
                sequence_id=-1,  # replaced below with the real rowid
                state_version=version + 1,
                prev_hash=prev_hash,
            )

            # A savepoint around the insert, so that a duplicate can be
            # recovered from on a substrate that aborts the transaction when
            # a statement fails. See the comment in the handler.
            await self._savepoint(conn)
            try:
                async with conn.execute(_INSERT_SQL, self._insert_params(sealed, key)) as cur:
                    row = await cur.fetchone()
            except UniqueViolation as exc:
                # A concurrent writer in *another process* beat us to it. The
                # in-process lock cannot cover that case, so re-read and return
                # whatever landed.
                #
                # The re-read has to happen on a *usable* transaction. SQLite
                # leaves the transaction usable after a failed statement, but
                # PostgreSQL aborts it — the next statement would be refused
                # with "current transaction is aborted" — so the insert is
                # wrapped in a savepoint and rolled back to before the re-read.
                # The savepoint statements are portable; only the reason they
                # are needed is engine-specific.
                await self._rollback_to_savepoint(conn)
                if (duplicate := await self._find_by_key(conn, key)) is not None:
                    return duplicate
                # The key is not on disk, so this was the *other* unique
                # constraint: two writers raced for the same state_version.
                # That is a real collision and not a suppressed retry, and it
                # is reported as one.
                raise LedgerError(
                    "ledger append violated an integrity constraint that is not "
                    "the idempotency key — two writers raced for the same "
                    "state_version",
                    correlation_id=str(event.correlation_id),
                    event_type=event.event_type.value,
                    detail=str(exc),
                ) from exc
            finally:
                await self._release_savepoint(conn)

            sequence_id = int(row["sequence_id"]) if row is not None else 0
            sealed = sealed.model_copy(update={"sequence_id": sequence_id})
            await self._update_head(conn, sealed)

        log.debug(
            "ledger.appended",
            sequence_id=sealed.sequence_id,
            state_version=sealed.state_version,
            event_type=sealed.event_type.value,
            correlation_id=str(sealed.correlation_id),
        )
        return self._after_append(sealed)

    async def _savepoint(self, conn: TransactionConnection) -> None:
        """Mark a point the transaction can be rolled back to.

        The savepoint is named for the recovery it is for: the insert that
        a concurrent writer may have made redundant. The name is written
        into each of the three statements as a literal rather than
        interpolated, so that no statement in this module is assembled at
        runtime.
        """
        async with conn.execute("SAVEPOINT ledger_append_insert"):
            pass

    async def _rollback_to_savepoint(self, conn: TransactionConnection) -> None:
        """Undo everything since the savepoint, keeping the transaction alive.

        On SQLite this is a no-op in practice — a failed statement leaves
        the transaction usable, and there is nothing since the savepoint to
        undo. On PostgreSQL it is what makes the recovery possible at all:
        a failed statement aborts the transaction, and the re-read that
        follows would be refused with "current transaction is aborted".
        """
        async with conn.execute("ROLLBACK TO SAVEPOINT ledger_append_insert"):
            pass

    async def _release_savepoint(self, conn: TransactionConnection) -> None:
        """End the savepoint, keeping the work done since it.

        Best-effort: the savepoint is a recovery aid, and failing to
        release one must not mask the error that made it necessary.
        """
        try:
            async with conn.execute("RELEASE SAVEPOINT ledger_append_insert"):
                pass
        except Exception:  # pragma: no cover - cleanup must not mask
            log.debug("ledger.savepoint_release_failed")

    async def append_many(self, events: Sequence[LedgerEvent]) -> list[LedgerEvent]:
        """Append a batch. Not atomic across the batch by design.

        Each event is chained individually so a mid-batch failure still leaves
        a valid prefix on disk — which is what recovery expects to find.
        """
        return [await self.append(e) for e in events]

    def _insert_params(self, event: LedgerEvent, key: str) -> tuple[Any, ...]:
        return (
            str(event.event_id),
            str(event.correlation_id),
            str(event.session_id) if event.session_id else None,
            str(event.causation_id) if event.causation_id else None,
            event.state_version,
            key,
            event.attempt,
            event.discriminator,
            event.event_type.value,
            event.execution_mode.value,
            event.agent_role,
            event.allocated_worker_image,
            dumps(event.payload),
            event.prev_hash,
            event.event_hash,
            to_iso(event.recorded_at),
        )

    async def _chain_tip(
        self, conn: TransactionConnection, correlation_id: uuid.UUID
    ) -> tuple[int, str]:
        """Highest ``state_version`` and its digest for a correlation.

        Returns ``(0, GENESIS_HASH)`` for a lineage's first event.
        """
        async with conn.execute(
            "SELECT state_version, event_hash FROM system_state_ledger "
            "WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1",
            (str(correlation_id),),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return 0, GENESIS_HASH
        return int(row["state_version"]), str(row["event_hash"])

    async def _find_by_key(self, conn: TransactionConnection, key: str) -> LedgerEvent | None:
        async with conn.execute(
            f"SELECT {_SELECT_COLUMNS} FROM system_state_ledger WHERE idempotency_key = ?",
            (key,),
        ) as cur:
            row = await cur.fetchone()
        return _row_to_event(row) if row else None

    async def _update_head(self, conn: TransactionConnection, event: LedgerEvent) -> None:
        now = to_iso(event.recorded_at)
        await conn.execute(
            _HEAD_UPSERT_SQL,
            (
                str(event.correlation_id),
                str(event.session_id) if event.session_id else None,
                event.sequence_id,
                event.state_version,
                event.event_type.value,
                event.event_hash,
                event.execution_mode.value,
                1 if event.event_type in TERMINAL_EVENTS else 0,
                now,
                now,
            ),
        )

    # -- reads -------------------------------------------------------------

    async def read_correlation(
        self,
        correlation_id: CorrelationId | uuid.UUID,
        *,
        from_version: int = 0,
    ) -> list[LedgerEvent]:
        """Every event for a lineage in replay order.

        Ordered by ``state_version``, not ``sequence_id``: the global sequence
        can gap when a transaction rolls back, whereas the per-correlation
        version is dense and is what replay folds over.
        """
        rows = await self._db.fetch_all(
            f"SELECT {_SELECT_COLUMNS} FROM system_state_ledger "
            "WHERE correlation_id = ? AND state_version > ? ORDER BY state_version ASC",
            (str(correlation_id), from_version),
        )
        return [_row_to_event(r) for r in rows]

    async def read_correlation_event_types(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> set[EventType]:
        """The distinct event kinds of one lineage, bounded to one column.

        Classification — the task-lineage filter in ``ledger/recovery.py``
        — needs only the set of kinds in a history, not the events
        themselves, so this reads one column per row and never
        deserialises a payload: a caller classifying an audit head never
        selects its whole history, which is what keeps a /health poll
        O(open audit lineages) instead of O(their events).

        An event-type value this build does not know raises, as
        :meth:`read_correlation` does — the caller's rule is fail-closed,
        and an unreadable history stays visible rather than guessed at.
        """
        rows = await self._db.fetch_all(
            "SELECT DISTINCT event_type FROM system_state_ledger "
            "WHERE correlation_id = ?",
            (str(correlation_id),),
        )
        return {EventType(row["event_type"]) for row in rows}

    async def latest_event(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> LedgerEvent | None:
        row = await self._db.fetch_one(
            f"SELECT {_SELECT_COLUMNS} FROM system_state_ledger "
            "WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1",
            (str(correlation_id),),
        )
        return _row_to_event(row) if row else None

    async def events_after(
        self,
        since_seq: int = 0,
        *,
        limit: int | None = None,
    ) -> list[LedgerEvent]:
        """Every event with ``sequence_id > since_seq``, in global order (H2.2).

        The JSONL export's read path: the export walks the *global* sequence —
        the one cursor an incremental export can resume from — rather than a
        per-correlation chain, and needs a strict ``>`` cursor so re-running
        the export from the last exported sequence never repeats a row. This
        is the mirror of :meth:`events_since` (a time cursor) at a sequence
        cursor; both are whole-ledger scans and neither is a replay read.

        ``limit=None`` (the default) reads everything after the cursor — the
        export's own semantics; a caller that pages passes a limit and
        continues from the last row's sequence.
        """
        sql = (
            f"SELECT {_SELECT_COLUMNS} FROM system_state_ledger "
            "WHERE sequence_id > ? ORDER BY sequence_id ASC"
        )
        params: list[Any] = [since_seq]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        return [_row_to_event(r) for r in await self._db.fetch_all(sql, params)]

    async def head(self, correlation_id: CorrelationId | uuid.UUID) -> CorrelationHead | None:
        row = await self._db.fetch_one(
            "SELECT * FROM system_state_correlation_head WHERE correlation_id = ?",
            (str(correlation_id),),
        )
        return CorrelationHead(row) if row else None

    async def open_correlations(
        self,
        *,
        limit: int = 1000,
        newest_first: bool = False,
        before: str | None = None,
        after: tuple[str, str] | None = None,
    ) -> list[CorrelationHead]:
        """Lineages that have not reached a terminal event.

        This is the recovery sweep's entry point. It reads the small head
        projection rather than scanning the ledger — see the ADR-0010 note in
        the schema for why the RFC's partial index does not work.

        The default order is ``updated_at`` ASC — oldest first — and callers
        that take a bounded window over the result rely on that shape. The
        sweep asks for the opposite (``newest_first=True``): none of the
        audit vocabularies is terminal, so the set of forever-open lineages
        grows with ordinary use, and once it exceeds ``limit`` an
        oldest-first cut evicts exactly the *most recently touched*
        lineages — the ones a crash just interrupted and the sweep exists to
        rescue — while the budget is spent replaying the ancient ones.
        Newest-first, the cut spends the budget on the freshest lineages.

        The ordering carries ``correlation_id`` as a deterministic
        tiebreaker on *every* query — single-window and paginated alike.
        Heads can share one ``updated_at`` (a burst of appends inside the
        clock's resolution, or a frozen audit lineage written in bulk), and
        an order that rotates between queries would skip or re-serve rows
        across pages.

        ``before`` (an ISO ``updated_at`` upper bound) and ``after`` (a
        strict ``(updated_at, correlation_id)`` keyset cursor, read in the
        page's own direction) turn this from a one-shot window into a paged
        walk: the sweep pins ``before`` to its own start time and then walks
        pages until the open set is exhausted, so ``limit`` sizes a page
        instead of capping the scan. A call that passes ``after`` is a
        continuation and suppresses the window-cut warning — a paged walk
        has no cut to warn about. Callers that pass neither keep the exact
        single-window behaviour and warnings they had before.
        """
        order = "DESC" if newest_first else "ASC"
        sql = "SELECT * FROM system_state_correlation_head WHERE is_terminal = 0"
        params: list[Any] = []
        if before is not None:
            sql += " AND updated_at < ?"
            params.append(before)
        if after is not None:
            cursor_updated_at, cursor_correlation_id = after
            if newest_first:
                # Strictly *after* the cursor in DESC page order: younger
                # timestamps first, and on a shared timestamp the greater id.
                sql += " AND (updated_at < ? OR (updated_at = ? AND correlation_id < ?))"
            else:
                sql += " AND (updated_at > ? OR (updated_at = ? AND correlation_id > ?))"
            params.extend([cursor_updated_at, cursor_updated_at, cursor_correlation_id])
        sql += f" ORDER BY updated_at {order}, correlation_id {order} LIMIT ?"
        params.append(limit)
        rows = await self._db.fetch_all(sql, params)
        if after is None and len(rows) == limit:
            total = await self._db.fetch_value(
                "SELECT COUNT(*) FROM system_state_correlation_head WHERE is_terminal = 0"
            )
            if total is not None and int(total) > limit:
                log.warning(
                    "ledger.open_correlations_cut",
                    open_heads=int(total),
                    limit=limit,
                    newest_first=newest_first,
                )
        return [CorrelationHead(r) for r in rows]

    async def events_since(
        self,
        since: datetime,
        *,
        event_types: Sequence[EventType] | None = None,
        limit: int = 10_000,
        descending: bool = False,
    ) -> list[LedgerEvent]:
        """Time-ranged scan. Used by the weekly reflection engine.

        ``descending=True`` scans newest-first, so a ``limit`` cut keeps
        the newest rows (the resume scan in
        :func:`paa.ledger.recovery.find_interrupted_calls_for_session`
        filters by session *after* the cut, so an ascending scan would
        evict the newest, most resumable sessions). The default keeps
        the previous ascending order for counting/grouping callers.
        """
        sql = f"SELECT {_SELECT_COLUMNS} FROM system_state_ledger WHERE recorded_at >= ?"
        params: list[Any] = [to_iso(since)]
        if event_types:
            placeholders = ",".join("?" for _ in event_types)
            sql += f" AND event_type IN ({placeholders})"
            params.extend(e.value for e in event_types)
        if descending:
            sql += " ORDER BY sequence_id DESC LIMIT ?"
        else:
            sql += " ORDER BY sequence_id ASC LIMIT ?"
        params.append(limit)
        return [_row_to_event(r) for r in await self._db.fetch_all(sql, params)]

    async def count(self) -> int:
        return int(await self._db.fetch_value("SELECT COUNT(*) FROM system_state_ledger") or 0)

    # -- integrity ---------------------------------------------------------

    async def verify_chain(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> tuple[bool, list[str]]:
        """Verify one lineage's hash chain.

        Returns ``(ok, problems)``. Checks three things per event: the stored
        digest recomputes, ``prev_hash`` matches the predecessor's digest, and
        versions are dense and monotonic. A gap means rows were deleted.
        """
        events = await self.read_correlation(correlation_id)
        problems: list[str] = []
        expected_prev = GENESIS_HASH
        expected_version = 1

        for event in events:
            where = f"v{event.state_version}/{event.event_type.value}"
            if not event.verify_digest():
                problems.append(f"{where}: digest mismatch — payload or metadata was altered")
            if event.prev_hash != expected_prev:
                problems.append(
                    f"{where}: broken chain link (expected prev {expected_prev[:12]}…, "
                    f"got {(event.prev_hash or '')[:12]}…)"
                )
            version = event.state_version
            if version is None:
                # ``state_version`` is optional on the *model* only because
                # the store assigns it inside the append transaction, so an
                # event that was never sealed has none. A row read back from
                # the ledger was sealed, and the column is NOT NULL — so this
                # is a guard, not a normal path. Report the anomaly instead of
                # letting a ``None`` walk into the arithmetic below: the
                # ``TypeError`` that follows would abort the verification of
                # the lineage, and with it the boot sweep that asks for it —
                # which would recover no lineage at all.
                problems.append(f"{where}: missing state_version")
                version = expected_version
            elif version != expected_version:
                problems.append(
                    f"{where}: version gap — expected {expected_version}, got {version}"
                )
            expected_prev = event.event_hash or GENESIS_HASH
            # The next event is expected to carry the version *after* this
            # one, whether or not this one was the expected one — a gap
            # resynchronises the expectation on what was actually written,
            # and an unsealed event is treated as occupying the version it
            # was expected to carry.
            expected_version = version + 1

        return (not problems), problems

    async def verify_all_chains(self) -> dict[str, list[str]]:
        """Verify every lineage. Returns correlation id -> problems, empty if clean."""
        rows = await self._db.fetch_all(
            "SELECT DISTINCT correlation_id FROM system_state_ledger"
        )
        report: dict[str, list[str]] = {}
        for row in rows:
            # The report's key is the documented ``str`` form on *both*
            # substrates. On PostgreSQL the column is a native UUID and the
            # raw value is a ``uuid.UUID``; a UUID key would break the
            # declared ``dict[str, list[str]]`` contract and the boot sweep's
            # ``k[:8]`` detail slice with a ``TypeError`` — which fires
            # outside its per-lineage guard and would abort the sweep while
            # it reports the very problems this method found.
            cid = str(row["correlation_id"])
            ok, problems = await self.verify_chain(as_uuid(cid))
            if not ok:
                report[cid] = problems
        return report

    # -- snapshots ---------------------------------------------------------

    async def save_snapshot(
        self,
        correlation_id: CorrelationId | uuid.UUID,
        state_version: int,
        projection: dict[str, Any],
    ) -> None:
        """Checkpoint a projection so replay can skip earlier events.

        The write supersedes the lineage's older snapshot rows: the table
        holds exactly one row per lineage — the tip the caller just wrote —
        so the optimisation cannot grow a second unbounded table beside the
        ledger. ``load_snapshot`` reads only the newest row anyway, but a
        superseded row it would never read again is dead weight, and the
        sweep checkpoints long lineages on every boot.
        """
        await self._db.execute(
            "DELETE FROM system_state_snapshots "
            "WHERE correlation_id = ? AND state_version < ?",
            (str(correlation_id), state_version),
        )
        await self._db.execute(
            "INSERT INTO system_state_snapshots "
            "(correlation_id, state_version, projection, created_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(correlation_id, state_version) DO UPDATE SET "
            "projection = excluded.projection, created_at = excluded.created_at",
            (str(correlation_id), state_version, dumps(projection), to_iso(utc_now())),
        )

    async def load_snapshot(
        self, correlation_id: CorrelationId | uuid.UUID
    ) -> tuple[int, dict[str, Any]] | None:
        row = await self._db.fetch_one(
            "SELECT state_version, projection FROM system_state_snapshots "
            "WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1",
            (str(correlation_id),),
        )
        if row is None:
            return None
        return int(row["state_version"]), loads(row["projection"], {})

    # -- listeners (placed below line-pinned store body) -------------------

    _listeners: list[LedgerListener]
    _listener_tasks: set[asyncio.Task[Any]]

    def _ensure_listeners(self) -> tuple[list[LedgerListener], set[asyncio.Task[Any]]]:
        listeners: list[LedgerListener] | None = self.__dict__.get("_listeners")
        if listeners is None:
            listeners = []
            self._listeners = listeners
        tasks: set[asyncio.Task[Any]] | None = self.__dict__.get("_listener_tasks")
        if tasks is None:
            tasks = set()
            self._listener_tasks = tasks
        return listeners, tasks

    def _after_append(self, sealed: LedgerEvent) -> LedgerEvent:
        self._notify_listeners(sealed)
        return sealed

    def add_listener(self, listener: LedgerListener) -> None:
        """Register a post-commit listener invoked for every newly appended event."""
        listeners, _ = self._ensure_listeners()
        if listener not in listeners:
            listeners.append(listener)

    def remove_listener(self, listener: LedgerListener) -> None:
        """Unregister a previously added listener. No-op if not registered."""
        listeners, _ = self._ensure_listeners()
        if listener in listeners:
            listeners.remove(listener)

    def close(self) -> None:
        """Clear registered listeners and cancel any in-flight listener tasks."""
        listeners, tasks = self._ensure_listeners()
        listeners.clear()
        for task in tuple(tasks):
            task.cancel()
        tasks.clear()

    def _notify_listeners(self, event: LedgerEvent) -> None:
        """Dispatch a newly committed event to all registered listeners safely."""
        listeners, _ = self._ensure_listeners()
        for listener in tuple(listeners):
            try:
                result = listener(event)
            except Exception as exc:
                log.warning(
                    "ledger.listener_failed",
                    event_type=event.event_type.value,
                    correlation_id=str(event.correlation_id),
                    error=redact(str(exc)),
                )
                continue
            if inspect.isawaitable(result):
                self._schedule_async_listener(result, event)

    def _schedule_async_listener(
        self, awaitable: Awaitable[Any], event: LedgerEvent
    ) -> None:
        """Schedule an awaitable listener as a tracked background task."""
        _, tasks = self._ensure_listeners()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            log.warning(
                "ledger.listener_no_running_loop",
                event_type=event.event_type.value,
                correlation_id=str(event.correlation_id),
            )
            if inspect.iscoroutine(awaitable):
                awaitable.close()
            return

        async def _run() -> None:
            try:
                await awaitable
            except Exception as exc:
                log.warning(
                    "ledger.listener_failed",
                    event_type=event.event_type.value,
                    correlation_id=str(event.correlation_id),
                    error=redact(str(exc)),
                )

        task = loop.create_task(_run())
        tasks.add(task)

        def _on_done(done: asyncio.Task[Any]) -> None:
            tasks.discard(done)
            if done.cancelled():
                return
            exc = done.exception()
            if exc is not None:
                log.warning(
                    "ledger.listener_task_failed",
                    event_type=event.event_type.value,
                    correlation_id=str(event.correlation_id),
                    error=redact(str(exc)),
                )

        task.add_done_callback(_on_done)


def _row_to_event(row: Any) -> LedgerEvent:
    return LedgerEvent(
        sequence_id=row["sequence_id"],
        event_id=as_uuid(row["event_id"]),
        correlation_id=as_uuid(row["correlation_id"]),
        session_id=as_uuid(row["session_id"]) if row["session_id"] else None,
        causation_id=as_uuid(row["causation_id"]) if row["causation_id"] else None,
        state_version=row["state_version"],
        attempt=row["attempt"],
        discriminator=row["discriminator"],
        event_type=EventType(row["event_type"]),
        execution_mode=row["execution_mode"],
        agent_role=row["agent_role"],
        allocated_worker_image=row["allocated_worker_image"],
        payload=loads(row["payload"], {}),
        prev_hash=row["prev_hash"],
        event_hash=row["event_hash"],
        recorded_at=from_iso(row["recorded_at"]),
    )


# ---------------------------------------------------------------------------
# Listener runtime imports (appended below line-pinned store body so doc
# citations into LedgerStore remain stable).
# ---------------------------------------------------------------------------
import asyncio  # noqa: E402
import inspect  # noqa: E402
from collections.abc import Awaitable, Callable  # noqa: E402

from paa.models.base import redact  # noqa: E402

LedgerListener = Callable[[LedgerEvent], Awaitable[None] | None]
