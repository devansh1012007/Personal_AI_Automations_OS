"""Raw signal intake — the cold lake's write-once front door (RFC §1.2, §6).

Every external event lands here verbatim before anything interprets it. That
ordering is the whole point of a cold lake: if extraction has a bug, or the
schema changes, or a model gets replaced, the original payload is still on disk
to re-derive from. Nothing in this module edits ``raw_payload`` after insert.

Two properties this repository owes its callers
------------------------------------------------
**Idempotency.** Ingestion adapters poll. A webhook retries. Both replay the
same event, and ``(channel, external_id)`` is the natural key that makes the
second delivery a no-op — :meth:`SignalRepository.record` returns the existing
row rather than filing a duplicate or raising, and the
:class:`SignalRecordResult` it returns says *which* of the two happened
(``created``), so a caller answering "was this a duplicate?" reads the flag
the same insert the unique constraint arbitrates already decided (#292). This
mirrors how the ledger treats a duplicate ``idempotency_key`` (see
:mod:`paa.ledger.store`): at-least-once delivery is made effectively-once at
the storage boundary, not by asking every adapter to be careful.

**Bounded row size.** A payload over ``inline_threshold_bytes`` goes to the
content-addressed store and the row keeps a ``cas://`` pointer. Without that, a
single 40 MB attachment turns every ``SELECT * FROM cold_lake_signals`` — the
unprocessed-signal poll runs constantly — into a 40 MB read. The threshold is a
constructor argument because the right value depends on the channel mix.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from collections.abc import AsyncIterator, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import structlog
from pydantic import BaseModel, ConfigDict

from paa.core.errors import StorageError
from paa.core.types import as_text
from paa.storage.coldlake.base import BlobStore
from paa.storage.coldlake.cas import BlobRef
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.database import dumps, from_iso, to_iso, utc_now
from paa.storage.relational.errors import UniqueViolation

__all__ = [
    "DEFAULT_INLINE_THRESHOLD_BYTES",
    "Signal",
    "SignalRecordResult",
    "SignalRepository",
    "SignalStatus",
]

log = structlog.get_logger(__name__)

_SUBSTRATE: Final = "cold_lake_signals"

#: 64 KB. Comfortably above a chat message, a webhook body or a calendar event;
#: comfortably below anything that would hurt to read on every poll.
DEFAULT_INLINE_THRESHOLD_BYTES: Final = 64 * 1024

#: Keys of the stub left in ``raw_payload`` when the real payload is offloaded.
#: The column is ``NOT NULL`` with a ``json_valid`` CHECK, so an offloaded row
#: still has to hold *something* that parses — a self-describing pointer is more
#: useful there than an empty object.
_STUB_URI_KEY: Final = "_cas_uri"
_STUB_SIZE_KEY: Final = "_raw_bytes"

SignalStatus = str  # constrained by ck_signal_status; see _VALID_STATUSES

_VALID_STATUSES: Final[frozenset[str]] = frozenset(
    {"unprocessed", "processing", "processed", "malformed", "quarantined"}
)

_COLUMNS: Final = """
    id, received_at, channel, external_id, raw_payload, content_hash,
    blob_uri, sync_status, processed_at, error_detail, session_id
"""


class Signal(BaseModel):
    """One raw external event.

    ``raw_payload`` holds the verbatim JSON *unless* the signal was offloaded,
    in which case it holds the CAS stub and the real bytes come from
    :meth:`SignalRepository.payload_bytes`. Callers should go through that method
    rather than reading the field, so the offload stays invisible to them.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    received_at: datetime
    channel: str
    external_id: str | None
    raw_payload: str
    content_hash: str
    blob_uri: str | None
    sync_status: str
    processed_at: datetime | None
    error_detail: str | None
    session_id: str | None
    """The lineage this row belongs to, when the channel has one (#107).

    Derived from the payload (the chat channel's documented contract) or
    the ``external_id`` prefix, and carried as a column so a session-scoped
    read can be filtered and ordered by an index instead of parsing every
    row of the channel. ``None`` is the honest value for a row that names no
    session — the cold lake serves channels with no session identity at
    all — and such a row is invisible to session-scoped reads, exactly as
    it was before the column existed. Derived state, never truth: the
    payload and the external_id both stay on the row (ADR-0063).
    """

    @property
    def is_offloaded(self) -> bool:
        """Whether the payload lives in the CAS rather than in the row."""
        return self.blob_uri is not None


@dataclass(frozen=True, slots=True)
class SignalRecordResult:
    """The insert-vs-incumbent outcome of one :meth:`SignalRepository.record`.

    ``signal`` is the row that stands for the event after the call — the one
    this call wrote, or the one already on file. ``created`` is which of those
    two happened, decided by the same mechanism that enforces
    ``(channel, external_id)`` uniqueness: the pre-check read that found the
    incumbent, or the unique index rejecting the loser's INSERT when two
    deliveries race. No caller-side re-read can produce that answer — two
    concurrent deliveries both observe "no row yet" and both claim to have
    written it — so the repository reports it here (#292). A caller that only
    needs the row takes ``.signal`` and ignores the flag.
    """

    signal: Signal
    created: bool


class SignalRepository:
    """Read/write access to ``cold_lake_signals``.

    Claim lifecycle note for the integrator: :meth:`claim_unprocessed` moves rows
    to ``processing`` and stamps ``processed_at`` with the claim instant in the
    same transaction. The schema has no ``claimed_at`` column, so
    ``processed_at`` doubles as the claim-lease stamp: the daemon's
    stranded-claim sweep (``MemoryCreator.requeue_stranded``) requeues
    ``processing`` rows whose ``processed_at`` is NULL or older than its lease
    window, so a claim made here holds its rows against that sweep until the
    lease lapses. A worker that dies mid-claim leaves exactly the stamp the
    sweep needs — its rows are requeued once the lease expires, which is the
    recovery path for this table (the queue layer's visibility timeout covers
    ``queue_messages``, not this repository).
    """

    def __init__(
        self,
        db: RelationalBackend,
        cas: BlobStore,
        *,
        inline_threshold_bytes: int = DEFAULT_INLINE_THRESHOLD_BYTES,
    ) -> None:
        self._db = db
        self._cas = cas
        self._threshold = inline_threshold_bytes

    # -- writes ------------------------------------------------------------

    async def record(
        self,
        channel: str,
        raw_payload: str | bytes | Mapping[str, Any] | Sequence[Any],
        external_id: str | None = None,
        *,
        session_id: str | None = None,
    ) -> SignalRecordResult:
        """File a signal, or return the one already filed for this external id.

        Idempotent on ``(channel, external_id)``. The pre-check handles the
        common case without an exception; the ``IntegrityError`` catch handles
        the race where two adapters deliver the same event concurrently and both
        pass the pre-check. Both paths return the incumbent — and report it via
        ``created=False`` — while the fresh insert reports ``created=True``, so
        a caller can tell "I wrote it" from "someone beat me to it" *from the
        same operation that the unique constraint arbitrated*. That is the
        decision the API's ``duplicate`` flag needs under the race, and it
        cannot be reconstructed by any caller-side read: two concurrent
        deliveries both observe no row before either writes (#292).

        ``session_id`` (#107, ADR-0063) defaults *from the payload*: when the
        payload is a mapping carrying a non-empty string ``session_id``, the
        column is stamped from it, so every writer through this door gets the
        session-filtered reads for free — chat, MCP and any foreign API
        ingestion alike — without each call site having to remember the
        kwarg. An explicit kwarg wins over the payload (the caller knows
        better than the blob), and a payload that is not a mapping, or
        carries no session, leaves the column NULL: unattributed is a state,
        not an error. The kwarg is deliberately ignored on the idempotent
        replay path — the incumbent row's attribution already stands, and
        "same external id" is a claim about the event, not about who filed
        it.
        """
        if external_id is not None:
            existing = await self.get_by_external_id(channel, external_id)
            if existing is not None:
                log.debug(
                    "signal.duplicate_suppressed", channel=channel, external_id=external_id
                )
                return SignalRecordResult(existing, created=False)

        text = _as_json_text(raw_payload)
        if session_id is None:
            session_id = _payload_session(raw_payload)
        payload_bytes = text.encode("utf-8")
        content_hash = hashlib.sha256(payload_bytes).hexdigest()

        stored_text = text
        blob_uri: str | None = None
        if len(payload_bytes) > self._threshold:
            # The CAS hashes raw bytes, so its digest is this same content_hash.
            # One value identifies the payload in both places. The put is a
            # blocking store call — two HEAD probes plus the upload on the S3
            # backend — and this coroutine runs on the shared server loop, so
            # it goes to a worker thread the way the BlobStore contract tells
            # event-loop callers to drive it.
            ref: BlobRef = await asyncio.to_thread(self._cas.put, payload_bytes)
            blob_uri = ref.uri
            stored_text = dumps({_STUB_URI_KEY: ref.uri, _STUB_SIZE_KEY: ref.size_bytes})
            log.debug(
                "signal.payload_offloaded",
                channel=channel,
                bytes=ref.size_bytes,
                sha256=ref.sha256,
            )

        signal_id = str(uuid.uuid4())
        received_at = utc_now()
        try:
            await self._db.execute(
                f"INSERT INTO cold_lake_signals ({_COLUMNS}) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    signal_id,
                    to_iso(received_at),
                    channel,
                    external_id,
                    stored_text,
                    content_hash,
                    blob_uri,
                    "unprocessed",
                    None,
                    None,
                    session_id,
                ),
            )
        except UniqueViolation as exc:
            if external_id is not None:
                racer = await self.get_by_external_id(channel, external_id)
                if racer is not None:
                    # The unique index arbitrated the race: this call lost the
                    # insert, so the incumbent — not a fresh row — stands for
                    # the event, and `created=False` says exactly that (#292).
                    return SignalRecordResult(racer, created=False)
            raise StorageError(
                f"signal insert rejected: {exc}",
                substrate=_SUBSTRATE,
                channel=channel,
                external_id=external_id,
            ) from exc

        return SignalRecordResult(
            Signal(
                id=signal_id,
                received_at=received_at,
                channel=channel,
                external_id=external_id,
                raw_payload=stored_text,
                content_hash=content_hash,
                blob_uri=blob_uri,
                sync_status="unprocessed",
                processed_at=None,
                error_detail=None,
                session_id=session_id,
            ),
            created=True,
        )

    async def claim_unprocessed(self, limit: int = 10) -> list[Signal]:
        """Atomically take up to ``limit`` unprocessed signals, oldest first.

        The select and the status flip share one transaction. Split apart, two
        pollers would read the same ids and both believe they owned them —
        which, since processing a signal writes facts, means duplicated memory.

        The claim writes its own lease. ``processed_at`` is stamped with the
        claim instant inside this transaction — the same column
        ``mark_processed`` fills on completion — because the daemon's
        stranded-claim sweep (``MemoryCreator.requeue_stranded``) requeues
        ``processing`` rows whose ``processed_at`` is NULL or older than its
        lease window. A stamp-less claim would satisfy ``IS NULL`` on the
        sweep's very next run and be re-delivered while its worker was still
        processing it; stamped, it is as sweep-safe as the claims
        ``MemoryCreator._claim`` writes for itself.

        The flip is guarded as well as batched. On the server substrate the
        transaction is READ COMMITTED with no row locks, so two pollers can
        both *select* the same ``unprocessed`` rows; an unguarded
        ``UPDATE ... WHERE id IN (...)`` would then re-mark the rows the
        winner had already flipped and return them as claimed too. The
        ``AND sync_status = 'unprocessed'`` predicate makes the status itself
        the arbiter, and ``RETURNING id`` reports exactly the rows *this*
        caller flipped, so the loser returns fewer signals instead of
        duplicating the winner's — the same guard the runtime's other claim
        implementations carry in their WHERE clauses.
        """
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")

        async with self._db.transaction() as conn:
            # Tiebreak on arrival order, not id. Signals arriving in the same
            # clock tick share a `received_at`, and `id` is a random UUID —
            # ordering by it would shuffle same-instant arrivals into an
            # arbitrary order, so "oldest first" would silently stop being true
            # under load, which is exactly when ingestion order matters. The
            # column that carries arrival order is engine-specific: SQLite's
            # `rowid` is monotonic in insertion order, and the server substrate
            # carries an identity column of its own.
            arrival = self._db.dialect.arrival_seq()
            async with conn.execute(
                f"SELECT {_COLUMNS} FROM cold_lake_signals "
                "WHERE sync_status = 'unprocessed' "
                f"ORDER BY received_at ASC, {arrival} ASC LIMIT ?",
                (limit,),
            ) as cur:
                rows = list(await cur.fetchall())
            if not rows:
                return []
            ids = [row["id"] for row in rows]
            placeholders = ",".join("?" * len(ids))
            # The lease stamp is taken inside the transaction so it measures
            # the actual claim instant, and it rides in the same UPDATE as the
            # status flip — the sweep keys on (status, processed_at), so a
            # flip without the stamp would leave the freshly claimed rows
            # immediately stealable (processed_at IS NULL).
            claimed_at = utc_now()
            async with conn.execute(
                "UPDATE cold_lake_signals "
                "SET sync_status = 'processing', processed_at = ? "
                f"WHERE id IN ({placeholders}) AND sync_status = 'unprocessed' "
                "RETURNING id",
                [to_iso(claimed_at), *ids],
            ) as cur:
                won = {row["id"] for row in await cur.fetchall()}

        claimed = [
            _signal_from_row(row).model_copy(
                update={"sync_status": "processing", "processed_at": claimed_at}
            )
            for row in rows
            if row["id"] in won
        ]
        log.debug("signal.claimed", count=len(claimed))
        return claimed

    async def mark_processed(self, signal_id: str) -> bool:
        """Close a signal out successfully. Returns whether a row changed."""
        return await self._set_status(signal_id, "processed", error_detail=None)

    async def mark_malformed(self, signal_id: str, error: str) -> bool:
        """Park a signal that could not be parsed, keeping the reason with it.

        The payload is *not* deleted — a malformed signal is exactly the input a
        future parser fix needs to be tested against.
        """
        return await self._set_status(signal_id, "malformed", error_detail=error)

    async def mark_quarantined(self, signal_id: str, error: str) -> bool:
        """Hold a signal back from processing pending a human look."""
        return await self._set_status(signal_id, "quarantined", error_detail=error)

    async def release(self, signal_id: str) -> bool:
        """Return a claimed signal to the pool, e.g. after a retryable failure."""
        changed = await self._db.execute(
            "UPDATE cold_lake_signals SET sync_status = 'unprocessed', processed_at = NULL "
            "WHERE id = ? AND sync_status = 'processing'",
            (signal_id,),
        )
        return changed > 0

    async def _set_status(
        self, signal_id: str, status: str, *, error_detail: str | None
    ) -> bool:
        if status not in _VALID_STATUSES:  # pragma: no cover - callers pass literals
            raise StorageError(
                f"invalid signal status {status!r}", substrate=_SUBSTRATE, status=status
            )
        changed = await self._db.execute(
            "UPDATE cold_lake_signals SET sync_status = ?, processed_at = ?, error_detail = ? "
            "WHERE id = ?",
            (status, to_iso(utc_now()), error_detail, signal_id),
        )
        return changed > 0

    # -- reads -------------------------------------------------------------

    async def get(self, signal_id: str) -> Signal | None:
        row = await self._db.fetch_one(
            f"SELECT {_COLUMNS} FROM cold_lake_signals WHERE id = ?", (signal_id,)
        )
        return _signal_from_row(row) if row is not None else None

    async def get_by_external_id(self, channel: str, external_id: str) -> Signal | None:
        row = await self._db.fetch_one(
            f"SELECT {_COLUMNS} FROM cold_lake_signals WHERE channel = ? AND external_id = ?",
            (channel, external_id),
        )
        return _signal_from_row(row) if row is not None else None

    async def iter_by_channel(
        self,
        channel: str,
        *,
        status: str | None = None,
        since: datetime | None = None,
        limit: int | None = None,
        newest_first: bool = True,
    ) -> AsyncIterator[Signal]:
        """Stream a channel's history.

        An async iterator rather than a list because backfill and replay walk
        whole channels, and the caller should not have to hold the entire
        channel in memory to look at it one signal at a time.

        A session-scoped reader should not walk the channel at all: it
        reads every row of every session in the channel to find one
        session's k newest (#107). :meth:`recent_by_session` is the bounded
        shape for that question — session predicate in storage, a
        session-bearing index, and a LIMIT cut under a total order.
        """
        clauses = ["channel = ?"]
        params: list[Any] = [channel]
        if status is not None:
            if status not in _VALID_STATUSES:
                raise ValueError(f"unknown sync_status {status!r}")
            clauses.append("sync_status = ?")
            params.append(status)
        if since is not None:
            clauses.append("received_at >= ?")
            params.append(to_iso(since))

        order = "DESC" if newest_first else "ASC"
        sql = (
            f"SELECT {_COLUMNS} FROM cold_lake_signals WHERE {' AND '.join(clauses)} "
            f"ORDER BY received_at {order}, id {order}"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        for row in await self._db.fetch_all(sql, params):
            yield _signal_from_row(row)

    async def recent_by_session(
        self,
        channel: str,
        session_id: str,
        *,
        limit: int,
    ) -> list[Signal]:
        """One session's newest rows on a channel — bounded, newest first.

        The session-scoped episodic window (#107, ADR-0063): the predicate
        and the cut both live in storage, under the composite index
        ``(channel, session_id, received_at DESC, id DESC)`` — all four
        terms of the total order, so the engine serves the ``LIMIT`` cut
        from the index alone and the read touches ``limit`` rows no matter
        how much unrelated traffic the channel carries *or how many rows
        this session has accumulated* — where the channel walk parsed
        every row of every session to find this one's, and a tiebreak that
        lives only in the query would leave the engine sorting the
        session's whole slice whenever instants tie. The order is total —
        ``received_at DESC`` with the unique ``id`` as tiebreak — so the
        ``LIMIT`` cut is reproducible (AGENTS.md's LIMIT-cut rule) and
        same-instant rows are served in a stable order.

        Rows whose ``session_id`` column is NULL never match: they were
        written before the column existed without a derivable session
        (or by a writer that bypassed :meth:`record`), and inventing an
        attribution for them here would make the column the truth rather
        than the derived view it is.
        """
        if limit < 0:
            raise ValueError(f"limit must not be negative, got {limit}")
        rows = await self._db.fetch_all(
            f"SELECT {_COLUMNS} FROM cold_lake_signals "
            "WHERE channel = ? AND session_id = ? "
            "ORDER BY received_at DESC, id DESC LIMIT ?",
            (channel, session_id, limit),
        )
        return [_signal_from_row(row) for row in rows]

    async def list(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[Signal]:
        """List signals, newest first, optionally filtered by sync_status.

        The total order (``received_at DESC, id DESC``) makes the ``LIMIT`` cut
        reproducible — see AGENTS.md's LIMIT-cut rule.
        """
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            if status not in _VALID_STATUSES:
                raise ValueError(f"unknown sync_status {status!r}")
            clauses.append("sync_status = ?")
            params.append(status)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        sql = (
            f"SELECT {_COLUMNS} FROM cold_lake_signals {where} "
            f"ORDER BY received_at DESC, id DESC LIMIT ?"
        )
        params.append(limit)
        return [_signal_from_row(row) for row in await self._db.fetch_all(sql, params)]

    async def count_by_status(self, channel: str | None = None) -> dict[str, int]:
        """Queue-depth snapshot, for the backpressure checks in RFC §6."""
        if channel is None:
            rows = await self._db.fetch_all(
                "SELECT sync_status, COUNT(*) AS n FROM cold_lake_signals GROUP BY sync_status"
            )
        else:
            rows = await self._db.fetch_all(
                "SELECT sync_status, COUNT(*) AS n FROM cold_lake_signals "
                "WHERE channel = ? GROUP BY sync_status",
                (channel,),
            )
        return {row["sync_status"]: row["n"] for row in rows}

    # -- payload access ----------------------------------------------------

    async def payload_bytes(self, signal: Signal) -> bytes:
        """The original payload, wherever it ended up.

        Reading through the CAS means an offloaded payload is hash-verified on
        every read; an inline one was small enough that the row itself is the
        record. Either way the caller sees the bytes that arrived.

        A coroutine because the CAS read behind it is deliberately
        synchronous — and on the S3 backend that is 1-3 blocking network round
        trips — so the store contract's ``asyncio.to_thread`` rule is applied
        *here*, where the repository knows it runs on the server loop, rather
        than being left to every caller to remember.
        """
        if signal.blob_uri is None:
            return signal.raw_payload.encode("utf-8")
        return await asyncio.to_thread(
            self._cas.get, BlobRef.parse_uri(signal.blob_uri)
        )

    async def payload_json(self, signal: Signal) -> Any:
        """The payload parsed back into Python."""
        raw = await self.payload_bytes(signal)
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            # Only reachable if a row was written by something that bypassed
            # record()'s validation — worth a clear error rather than a traceback
            # from deep inside a consumer.
            raise StorageError(
                f"stored payload is not valid JSON: {exc}",
                substrate=_SUBSTRATE,
                signal_id=signal.id,
            ) from exc

    async def verify_payload(self, signal: Signal) -> bool:
        """Re-hash the stored payload against ``content_hash``."""
        payload = await self.payload_bytes(signal)
        return hashlib.sha256(payload).hexdigest() == signal.content_hash


# ---------------------------------------------------------------------------


def _as_json_text(payload: str | bytes | Mapping[str, Any] | Sequence[Any]) -> str:
    """Coerce an incoming payload to the JSON text the column demands.

    ``raw_payload`` carries a ``json_valid`` CHECK, so a payload that is not
    JSON has to be rejected *here* — the alternative is a constraint violation
    surfacing as an opaque ``IntegrityError`` with no indication of which field
    was wrong. Strings and bytes are validated rather than re-encoded, so the
    stored text stays byte-identical to what arrived.
    """
    if isinstance(payload, bytes):
        try:
            payload = payload.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StorageError(
                "signal payload is not valid UTF-8; wrap binary content in a JSON "
                "envelope or archive it as an artifact instead",
                substrate=_SUBSTRATE,
            ) from exc

    if isinstance(payload, str):
        try:
            json.loads(payload)
        except json.JSONDecodeError as exc:
            raise StorageError(
                f"signal payload is not valid JSON: {exc}", substrate=_SUBSTRATE
            ) from exc
        return payload

    if isinstance(payload, (Mapping, Iterable)):
        return dumps(payload)

    raise StorageError(  # pragma: no cover - guarded by the type signature
        f"unsupported payload type {type(payload).__name__}", substrate=_SUBSTRATE
    )


def _payload_session(raw_payload: str | bytes | Mapping[str, Any] | Sequence[Any]) -> str | None:
    """The session a mapping payload names, or ``None`` (ADR-0063).

    Only a *mapping* payload can name one: a string or bytes payload is
    verbatim foreign JSON whose meaning is not this repository's to guess,
    and a sequence is not a document at all. The derivation happens before
    the offload decision, so an oversized chat payload is attributed from
    the mapping the caller handed over, not from the CAS stub that ends up
    in the row.
    """
    if not isinstance(raw_payload, Mapping):
        return None
    session = raw_payload.get("session_id")
    if isinstance(session, str) and session:
        return session
    return None


def _signal_from_row(row: Any) -> Signal:
    return Signal(
        id=as_text(row["id"]),
        received_at=from_iso(row["received_at"]),
        channel=row["channel"],
        external_id=row["external_id"],
        raw_payload=row["raw_payload"],
        content_hash=row["content_hash"],
        blob_uri=row["blob_uri"],
        sync_status=row["sync_status"],
        processed_at=from_iso(row["processed_at"]) if row["processed_at"] else None,
        error_detail=row["error_detail"],
        session_id=row["session_id"],
    )
