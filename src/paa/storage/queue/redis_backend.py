"""Redis Streams backend. RFC §6, for multi-process deployments.

This is the RFC's original dispatch fabric, kept behind the same interface as
the SQLite default (ADR-0005). Use it when consumers live in separate
processes or hosts, where SQLite's single-writer model becomes the bottleneck.

It is emphatically *not* the source of truth. Per RFC §17.4 the ledger remains
authoritative; Redis holds only in-flight dispatch state, and losing the whole
instance costs redelivery, not history.

Two honest limitations versus the SQLite backend, both structural to Redis
Streams rather than accidents of this implementation:

* **No priority.** Streams are strictly append-ordered; there is no cheap way
  to dispatch a low-priority-value entry ahead of an older one. ``priority`` is
  carried through so a message round-trips unchanged, but dispatch is FIFO.
  Priority-sensitive work should either use the SQLite backend or split across
  per-band streams.
* **Delayed delivery is a side table.** Streams cannot hide an entry until a
  future time, so delayed messages wait in a sorted set and are promoted on the
  next claim. A stream with no consumers therefore promotes nothing — delayed
  delivery is "no earlier than", never "exactly at".

``redis`` is imported lazily so this module stays importable — and the package
stays installable — without the extra. Only constructing the backend requires
it.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Final

import structlog

from paa.config import QueueSettings
from paa.core.errors import StorageError
from paa.storage.queue.base import (
    DEFAULT_PRIORITY,
    DistributedLock,
    MessageQueue,
    QueueMessage,
    StreamName,
)
from paa.storage.relational.database import dumps, from_iso, loads, to_iso, utc_now

__all__ = ["RedisDistributedLock", "RedisMessageQueue", "redis_available"]

log = structlog.get_logger(__name__)

_DEFAULT_NAMESPACE = "paa:q"
_DEFAULT_GROUP = "paa"
_MAX_ERROR_CHARS = 2000

#: Entries per page of :meth:`RedisMessageQueue._find_live_handle`'s scan.
#: Bounded like every other page size in this package (claim, reclaim,
#: promotion) so a cold-path scan cannot ask the server for one unbounded
#: reply.
_SCAN_BATCH = 128

#: Seconds a requeue admission marker outlives the enqueue it guards. The
#: marker is the atomic step that closes the check-then-act window between
#: the live-handle scan and the publish, so its TTL only has to cover a
#: racing requeue's arrival — and the price of a crash between the marker and
#: the publish is that rivals are suppressed for the TTL, never longer,
#: exactly the trade the sweep lease's TTL makes for a crashed sweeper.
_ADMISSION_TTL_SECONDS: Final[int] = 30

#: Separator between the stream name and the backend entry id inside a
#: ``QueueMessage.id``. XACK needs the stream key, and the interface only hands
#: back an id, so the id has to carry both. ``#`` cannot appear in a
#: :class:`StreamName` value, which keeps the split unambiguous.
_ID_SEP = "#"
_DELAYED_PREFIX = "delayed:"
_DEAD_PREFIX = "dead:"

# Compare-and-act lock scripts. Each is a single atomic step, which is the
# whole point: a get-then-delete pair from the client would let a lease expire
# between the two calls and delete a lock that had already passed to someone
# else.
_ACQUIRE_LUA = """
if redis.call('set', KEYS[1], ARGV[1], 'NX', 'PX', ARGV[2]) then return 1 end
if redis.call('get', KEYS[1]) == ARGV[1] then
    redis.call('pexpire', KEYS[1], ARGV[2])
    return 1
end
return 0
"""

_RELEASE_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""

_REFRESH_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""


def _redis_asyncio() -> Any:
    """Import ``redis.asyncio`` on demand, with an actionable failure."""
    try:
        import redis.asyncio as redis_asyncio
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on install
        raise StorageError(
            "the redis queue backend requires the 'redis' extra (pip install 'paa[redis]')",
            substrate="redis",
        ) from exc
    return redis_asyncio


def _redis_exceptions() -> Any:
    import redis.exceptions as exceptions

    return exceptions


def redis_available() -> bool:
    """Whether the ``redis`` package is importable. Used to skip tests."""
    try:
        import redis.asyncio  # noqa: F401
    except ModuleNotFoundError:
        return False
    return True


class _RedisKeys:
    """Key layout for one namespace. Centralised so a rename cannot half-apply."""

    __slots__ = ("group", "namespace")

    def __init__(self, namespace: str, group: str) -> None:
        self.namespace = namespace
        self.group = group

    def stream(self, stream: StreamName) -> str:
        return f"{self.namespace}:{stream.value}"

    def delayed(self, stream: StreamName) -> str:
        return f"{self.namespace}:{stream.value}:delayed"

    def delayed_body(self, stream: StreamName) -> str:
        return f"{self.namespace}:{stream.value}:delayed:body"

    def dead(self, stream: StreamName) -> str:
        return f"{self.namespace}:{stream.value}:dead"

    def requeue_admission(self, stream: StreamName, correlation_id: uuid.UUID) -> str:
        return f"{self.namespace}:{stream.value}:requeue:{correlation_id}"

    def lock(self, key: str) -> str:
        return f"{self.namespace}:lock:{key}"


class RedisMessageQueue(MessageQueue):
    """At-least-once queue over Redis Streams and consumer groups.

    Claim/ack maps onto the group protocol directly: ``XREADGROUP`` moves an
    entry into the consumer's Pending Entries List, ``XACK`` clears it, and
    ``XAUTOCLAIM`` re-delivers anything that has sat in a PEL longer than the
    visibility timeout. Redis's idle-time bookkeeping *is* the visibility
    window, so no deadline needs to be stored.
    """

    def __init__(
        self,
        url: str | None = None,
        settings: QueueSettings | None = None,
        *,
        client: Any | None = None,
        namespace: str = _DEFAULT_NAMESPACE,
        group: str = _DEFAULT_GROUP,
    ) -> None:
        self._settings = settings or QueueSettings()
        self._keys = _RedisKeys(namespace, group)
        self._owns_client = client is None
        self._client: Any = client
        self._url = url
        self._groups_ready: set[StreamName] = set()

    @property
    def client(self) -> Any:
        """The underlying client, created on first use.

        Injected clients must use ``decode_responses=True``; everything here
        treats stream fields as ``str``.
        """
        if self._client is None:
            if not self._url:
                raise StorageError("redis backend needs a url or a client", substrate="redis")
            self._client = _redis_asyncio().from_url(self._url, decode_responses=True)
        return self._client

    async def _ensure_group(self, stream: StreamName) -> None:
        """Create the consumer group once per stream, tolerating a race.

        ``MKSTREAM`` creates the stream too, so a consumer may legitimately
        start before any producer has published.
        """
        if stream in self._groups_ready:
            return
        try:
            await self.client.xgroup_create(
                self._keys.stream(stream), self._keys.group, id="0", mkstream=True
            )
        except _redis_exceptions().ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise
        self._groups_ready.add(stream)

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
        envelope = {
            "correlation_id": str(correlation_id) if correlation_id else None,
            "session_id": str(session_id) if session_id else None,
            "priority": priority,
            "payload": dict(payload),
            "attempts": 0,
            "max_attempts": max_attempts or self._settings.max_delivery_attempts,
            "enqueued_at": to_iso(now),
            "visible_after": to_iso(visible_after),
        }

        await self._ensure_group(stream)
        if delay_seconds > 0:
            handle = await self._park_delayed(stream, envelope, visible_after)
        else:
            entry_id = await self.client.xadd(self._keys.stream(stream), {"d": dumps(envelope)})
            handle = str(entry_id)

        message = _envelope_to_message(f"{stream.value}{_ID_SEP}{handle}", stream, envelope)
        log.debug("queue.enqueued", message_id=message.id, stream=stream.value, backend="redis")
        return message

    async def _park_delayed(
        self, stream: StreamName, envelope: dict[str, Any], visible_after: Any
    ) -> str:
        """Hold a message in the delay side table until its time arrives.

        The body hash and the zset score are written inside one transactional
        pipeline (``MULTI``/``EXEC``). Issued as two separate commands, a
        crash or a failed ``zadd`` after the ``hset`` succeeded would leave a
        body in the hash with no zset score: ``_promote_delayed`` can never
        select it, ``ack`` cannot find its nonce (the caller never got a
        handle back), and nothing scans the hash — the entry would leak until
        a full purge of the stream.
        """
        nonce = uuid.uuid4().hex
        pipe = self.client.pipeline(transaction=True)
        pipe.hset(self._keys.delayed_body(stream), nonce, dumps(envelope))
        pipe.zadd(self._keys.delayed(stream), {nonce: visible_after.timestamp()})
        await pipe.execute()
        return f"{_DELAYED_PREFIX}{nonce}"

    async def _promote_delayed(self, stream: StreamName, *, batch: int = 128) -> int:
        """Move due delayed messages onto the stream.

        ``ZREM`` is the arbiter: whichever consumer's removal returns 1 owns the
        promotion, so concurrent claimers cannot publish the same delayed
        message twice.
        """
        due = await self.client.zrangebyscore(
            self._keys.delayed(stream), "-inf", utc_now().timestamp(), start=0, num=batch
        )
        promoted = 0
        for nonce in due:
            if not await self.client.zrem(self._keys.delayed(stream), nonce):
                continue
            raw = await self.client.hget(self._keys.delayed_body(stream), nonce)
            if raw:
                # Republish BEFORE deleting the body, and only delete after the
                # xadd succeeded. ``zrem`` is the arbiter, so this consumer
                # owns the promotion; a crash or a failed ``xadd`` after the
                # delete would leave the nonce gone from the zset *and* the
                # body gone from the hash — the message lost with no
                # redelivery. In this order the worst a crash can do is leave
                # an orphaned hash body, never a lost message.
                await self.client.xadd(self._keys.stream(stream), {"d": raw})
                promoted += 1
                await self.client.hdel(self._keys.delayed_body(stream), nonce)
        return promoted

    # -- consume -----------------------------------------------------------

    async def claim(
        self,
        stream: StreamName,
        consumer: str,
        *,
        limit: int = 1,
        visibility_timeout: float | None = None,
    ) -> list[QueueMessage]:
        """Take up to ``limit`` entries: overdue redeliveries first, then new.

        Redeliveries are drained before fresh work so a message stranded by a
        dead consumer cannot be starved behind a continuously busy stream.
        """
        if limit <= 0:
            return []

        timeout = (
            visibility_timeout
            if visibility_timeout is not None
            else self._settings.visibility_timeout_seconds
        )
        await self._ensure_group(stream)
        await self._promote_delayed(stream)

        messages = await self._autoclaim(stream, consumer, limit, timeout)
        if len(messages) < limit:
            messages.extend(await self._read_new(stream, consumer, limit - len(messages)))

        log.debug(
            "queue.claimed",
            stream=stream.value,
            consumer=consumer,
            count=len(messages),
            backend="redis",
        )
        return messages

    async def _autoclaim(
        self, stream: StreamName, consumer: str, limit: int, idle_seconds: float
    ) -> list[QueueMessage]:
        result = await self.client.xautoclaim(
            self._keys.stream(stream),
            self._keys.group,
            consumer,
            min_idle_time=int(idle_seconds * 1000),
            start_id="0-0",
            count=limit,
        )
        # Redis 7 returns (cursor, entries, deleted); Redis 6 returns
        # (cursor, entries). Index from the front so both shapes work.
        entries = result[1] if len(result) > 1 else []
        return self._decode_entries(stream, entries)

    async def _read_new(
        self, stream: StreamName, consumer: str, limit: int
    ) -> list[QueueMessage]:
        response = await self.client.xreadgroup(
            self._keys.group,
            consumer,
            {self._keys.stream(stream): ">"},
            count=limit,
        )
        if not response:
            return []
        return self._decode_entries(stream, response[0][1])

    def _decode_entries(self, stream: StreamName, entries: Any) -> list[QueueMessage]:
        """Turn raw stream entries into messages, skipping tombstones.

        ``XAUTOCLAIM`` reports entries that were ``XDEL``-ed while pending as a
        ``None`` body. They are dead weight in the PEL, so drop them here and
        let the caller's ack sweep clear them.
        """
        messages: list[QueueMessage] = []
        for entry_id, fields in entries:
            if not fields or "d" not in fields:
                continue
            envelope = loads(fields["d"], {})
            if not envelope:
                continue
            messages.append(
                _envelope_to_message(f"{stream.value}{_ID_SEP}{entry_id}", stream, envelope)
            )
        return messages

    async def ack(self, message_id: str) -> bool:
        """Acknowledge, or cancel a message still waiting in the delay table."""
        stream, handle = _split_id(message_id)
        if handle.startswith(_DELAYED_PREFIX):
            nonce = handle[len(_DELAYED_PREFIX) :]
            removed = await self.client.zrem(self._keys.delayed(stream), nonce)
            if removed:
                # Only the winner of the ``zrem`` may delete the body. An
                # unconditional ``hdel`` here would delete the body out from
                # under a promoter that won its own ``zrem`` an instant ago
                # and is about to ``hget`` it — the promoter would then skip
                # the ``xadd`` and the message would be silently lost with no
                # redelivery. Losing the race must be a no-op, not damage.
                await self.client.hdel(self._keys.delayed_body(stream), nonce)
            return bool(removed)

        key = self._keys.stream(stream)
        # XDEL before XACK, the opposite of the order the two commands are
        # usually written in. The pair is not atomic, so the order decides
        # what a crash between them costs: XDEL first, a crash leaves only a
        # PEL tombstone — an entry ``XAUTOCLAIM`` reports with a ``None`` body
        # (dropped here by ``_decode_entries``) that Redis 7 retires on its
        # own and ``reclaim_expired`` cleans otherwise. XACK first, a crash
        # strands the entry in the stream itself: out of the PEL, so neither
        # XREADGROUP nor XAUTOCLAIM ever reaches it again, while ``depth()``
        # keeps counting it — enough stranded entries and the runtime sheds
        # load for work that will never happen.
        await self.client.xdel(key, handle)
        acked = await self.client.xack(key, self._keys.group, handle)
        return bool(acked)

    async def nack(
        self,
        message_id: str,
        error: str | BaseException,
        *,
        retry_delay_seconds: float = 0.0,
    ) -> QueueMessage | None:
        """Retire the failed entry and republish a successor, or dead-letter it.

        Stream entries are immutable, so "increment attempts" means writing a
        new entry with a bumped counter and dropping the old one — the retry is
        a different entry with the same logical identity.
        """
        stream, handle = _split_id(message_id)
        if handle.startswith((_DELAYED_PREFIX, _DEAD_PREFIX)):
            return None

        key = self._keys.stream(stream)
        entries = await self.client.xrange(key, min=handle, max=handle)
        if not entries:
            return None

        envelope = loads(entries[0][1].get("d"), {})
        if not envelope:
            return None

        attempts = int(envelope.get("attempts", 0)) + 1
        envelope["attempts"] = attempts
        envelope["last_error"] = str(error)[:_MAX_ERROR_CHARS]

        # Publish the successor before retiring the failed entry. Retiring
        # first would leave a crash — or a failed successor write — with
        # nothing in Redis left to redeliver, losing the message outright.
        # Published-first, the worst a crash can do is duplicate a delivery,
        # which at-least-once consumers already tolerate.
        if attempts >= int(envelope.get("max_attempts", self._settings.max_delivery_attempts)):
            dead_id = await self.client.xadd(self._keys.dead(stream), {"d": dumps(envelope)})
            # Same order as ``ack``: retire the entry from the stream before
            # clearing its pending entry, so a crash between the two leaves a
            # PEL tombstone (which autoclaim retires) and not a stranded,
            # depth-inflating stream entry.
            await self.client.xdel(key, handle)
            await self.client.xack(key, self._keys.group, handle)
            log.warning(
                "queue.dead_lettered",
                message_id=message_id,
                stream=stream.value,
                attempts=attempts,
                backend="redis",
            )
            return _envelope_to_message(
                f"{stream.value}{_ID_SEP}{_DEAD_PREFIX}{dead_id}", stream, envelope
            )

        now = utc_now()
        visible_after = now + timedelta(seconds=max(0.0, retry_delay_seconds))
        envelope["visible_after"] = to_iso(visible_after)
        if retry_delay_seconds > 0:
            successor = await self._park_delayed(stream, envelope, visible_after)
        else:
            successor = str(await self.client.xadd(key, {"d": dumps(envelope)}))

        # XDEL before XACK, for the same reason ``ack`` deletes first: the
        # successor is already published, so the worst a crash between the two
        # can do is leave a PEL tombstone rather than a stranded entry.
        await self.client.xdel(key, handle)
        await self.client.xack(key, self._keys.group, handle)

        return _envelope_to_message(f"{stream.value}{_ID_SEP}{successor}", stream, envelope)

    # -- recovery ----------------------------------------------------------

    async def reclaim_expired(self) -> int:
        """Dead-letter exhausted pending entries; leave the rest to redelivery.

        Entries below the attempt ceiling need no action: they are already idle
        in a PEL, and the next :meth:`claim` on that stream picks them up via
        ``XAUTOCLAIM``. Only messages that have burned every attempt need a
        decision made for them here.

        The return is *how many moved*, per the interface contract: an entry
        this method leaves untouched (the below-ceiling case, whose state does
        not change here) is not counted, exactly as the SQLite backend counts
        only the rows it revived or buried.
        """
        timeout_ms = int(self._settings.visibility_timeout_seconds * 1000)
        ceiling = self._settings.max_delivery_attempts
        moved = 0

        for stream in StreamName:
            key = self._keys.stream(stream)
            try:
                pending = await self.client.xpending_range(
                    key, self._keys.group, min="-", max="+", count=256, idle=timeout_ms
                )
            except _redis_exceptions().ResponseError as exc:
                if "NOGROUP" in str(exc):
                    continue
                raise

            for entry in pending:
                if int(entry.get("times_delivered", 0)) < ceiling:
                    # Not moved: no state change here, redelivery is
                    # XAUTOCLAIM's job on the next claim.
                    continue
                entry_id = entry["message_id"]
                rows = await self.client.xrange(key, min=entry_id, max=entry_id)
                if rows:
                    envelope = loads(rows[0][1].get("d"), {}) or {}
                    envelope["attempts"] = int(entry.get("times_delivered", ceiling))
                    envelope["last_error"] = "visibility timeout elapsed without ack"
                    await self.client.xadd(self._keys.dead(stream), {"d": dumps(envelope)})
                # XDEL before XACK, as in ``ack``: a crash between the two
                # leaves a PEL tombstone the autoclaim retires, not a stranded
                # stream entry inflating depth forever.
                await self.client.xdel(key, entry_id)
                await self.client.xack(key, self._keys.group, entry_id)
                moved += 1

        if moved:
            log.warning("queue.reclaimed_expired", handled=moved, backend="redis")
        return moved

    # -- inspection --------------------------------------------------------

    async def depth(self, stream: StreamName) -> int:
        """Live entries plus those still parked in the delay table."""
        live = await self.client.xlen(self._keys.stream(stream))
        delayed = await self.client.zcard(self._keys.delayed(stream))
        return int(live) + int(delayed)

    async def dead_letters(self, stream: StreamName, limit: int = 100) -> list[QueueMessage]:
        entries = await self.client.xrevrange(self._keys.dead(stream), count=limit)
        messages: list[QueueMessage] = []
        for entry_id, fields in entries:
            envelope = loads(fields.get("d"), {})
            if envelope:
                messages.append(
                    _envelope_to_message(
                        f"{stream.value}{_ID_SEP}{_DEAD_PREFIX}{entry_id}", stream, envelope
                    )
                )
        return messages

    async def purge(self, stream: StreamName) -> int:
        """Delete every message on a stream. Best-effort count, dead letters included.

        ``depth()`` deliberately excludes the dead-letter stream, but the
        delete below removes it too — and the SQLite backend's purge counts
        every row it deletes, dead ones included. The dead letters are added
        here explicitly so the contract ("delete every message; returns the
        count removed") is not under-reported by every dead letter present.
        The count remains best-effort: the depth is sampled before the delete
        and the pair is not atomic, so messages enqueued between the two
        calls are deleted but not counted.
        """
        removed = await self.depth(stream)
        removed += int(await self.client.xlen(self._keys.dead(stream)))
        await self.client.delete(
            self._keys.stream(stream),
            self._keys.delayed(stream),
            self._keys.delayed_body(stream),
            self._keys.dead(stream),
        )
        self._groups_ready.discard(stream)
        log.info("queue.purged", stream=stream.value, removed=removed, backend="redis")
        return removed

    async def purge_done_older_than(self, cutoff: datetime, *, limit: int = 500) -> int:
        """Retention sweep of ``done`` rows — on Redis there are none.

        ``ack`` here is ``XDEL`` + ``XACK``: a finished entry leaves the
        stream entirely, so the SQLite backend's unbounded ``done`` table
        (INV-10 F-1) has no Redis counterpart to bound. The honest answer is
        a logged 0, not a raise — retention's sweep loops until 0 either way.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        log.debug("queue.retention_swept", status="done", removed=0, backend="redis")
        return 0

    async def purge_dead_older_than(self, cutoff: datetime, *, limit: int = 500) -> int:
        """Retention sweep of dead letters, one bounded batch.

        Dead letters live on a per-stream key (``<ns>:<stream>:dead``), so a
        sweep walks every stream's dead stream in the RFC's fixed enum order
        — the same iteration ``reclaim_expired`` performs over the PELs —
        and stops as soon as a page retires ``limit`` entries, so one call's
        work is bounded the way the SQLite backend's ``LIMIT ?`` subquery
        bounds its. Entries are ordered by id (which carries the enqueue
        millis), so "older than the cutoff" is an ``XRANGE`` up to the
        cutoff's millis boundary. Ids are listed first so each destroyed
        letter is named at WARNING before it goes, then retired by id — the
        audit trail and the deletes cover exactly the same ids, which a
        one-shot ``XTRIM`` over the range cannot promise while the listing is
        capped. The caller loops until a call returns 0.
        """
        if limit < 1:
            raise ValueError(f"limit must be >= 1, got {limit}")
        removed = 0
        for stream in StreamName:
            if removed >= limit:
                break
            key = self._keys.dead(stream)
            cutoff_ms = f"{int(cutoff.timestamp() * 1000)}-0"
            entries = await self.client.xrange(key, min="-", max=cutoff_ms, count=limit)
            if not entries:
                continue
            for entry_id, _fields in entries:
                if removed >= limit:
                    break
                # The audit trail for evidence being destroyed: the log
                # line is all that survives the entry.
                log.warning(
                    "queue.dead_letter_expired",
                    message_id=f"{stream.value}{_ID_SEP}{entry_id}",
                )
                if await self.client.xdel(key, entry_id):
                    removed += 1
        if removed:
            log.info("queue.retention_swept", status="dead", removed=removed, backend="redis")
        return removed

    async def count_dead_older_than(self, cutoff: datetime) -> int:
        """The dead-letter census — entries the purge's boundary would take.

        The same walk over every stream's dead key and the same
        ``cutoff``-millis id boundary :meth:`purge_dead_older_than` lists and
        deletes by, counted instead of deleted. Redis Streams have no
        range-count command, so the count pages ``XRANGE`` over the ids —
        the inclusive-``min`` discipline of :meth:`_find_live_handle`: page
        N's first entry repeats page N-1's last and is not counted, so a
        long dead key costs bounded pages, never one unbounded reply. What
        the census counts is exactly the ids a looping purge of this cutoff
        would retire — never a table the purge does not act on.
        """
        cutoff_ms = f"{int(cutoff.timestamp() * 1000)}-0"
        count = 0
        for stream in StreamName:
            key = self._keys.dead(stream)
            cursor = "-"
            while True:
                entries = await self.client.xrange(
                    key, min=cursor, max=cutoff_ms, count=_SCAN_BATCH
                )
                if not entries:
                    break
                # The inclusive ``min`` repeats the previous page's last entry.
                count += len(entries) - (1 if entries[0][0] == cursor else 0)
                cursor = entries[-1][0]
                if len(entries) < _SCAN_BATCH:
                    break
        return count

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

        Redis Streams have no secondary index on ``correlation_id``, so "is
        this lineage already in flight?" is answered by scanning the
        stream's still-present entries and the delayed side table for an
        envelope carrying it — a cold-path scan (recovery boots), never the
        dispatch hot path. An entry that was ``XDEL``-ed (acked, or retired by
        a nack's successor path, which republishes the successor *before*
        retiring the old entry) is not live; the successor is, and the scan
        finds it. Dead letters never count as live.

        The scan alone is check-then-act: two concurrent requeues can both
        scan before either publishes. The admission marker closes that
        window — ``SET key value NX EX`` on a per-lineage key, one key and
        one command, so it is cluster-safe and needs no Lua. A requeuer
        that dies between the marker and the publish suppresses rivals
        only for the marker's TTL, which bounds the crash case the same
        way the sweep lease's TTL bounds a crashed sweeper.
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
        live = await self._find_live_handle(stream, correlation_id)
        if live is not None:
            log.info(
                "queue.requeue_suppressed",
                stream=stream.value,
                correlation_id=str(correlation_id),
                backend="redis",
            )
            return None
        admitted = await self.client.set(
            self._keys.requeue_admission(stream, correlation_id),
            str(correlation_id),
            nx=True,
            ex=_ADMISSION_TTL_SECONDS,
        )
        if not admitted:
            log.info(
                "queue.requeue_suppressed",
                stream=stream.value,
                correlation_id=str(correlation_id),
                backend="redis",
                reason="a concurrent requeue holds the admission marker",
            )
            return None
        return await self.enqueue(
            stream,
            payload,
            correlation_id=correlation_id,
            session_id=session_id,
            delay_seconds=delay_seconds,
            max_attempts=max_attempts,
        )

    async def _find_live_handle(
        self, stream: StreamName, correlation_id: uuid.UUID
    ) -> str | None:
        """The composite message id of a live entry driving ``correlation_id``.

        "Live" means still present in the stream (never ``XDEL``-ed) or
        parked in the delayed side table: exactly the states the SQLite
        backend's ``status IN ('ready', 'claimed')`` covers — a claimed entry
        is present in the stream and in a PEL, an acked or nack-retired entry
        is gone, and a nack's successor (same correlation, published before
        the old entry was retired) is present and found. Dead-letter entries
        live on a different key and never count.

        Both legs are paginated by keyset, so a cold-path scan costs bounded
        pages, not one unbounded reply. The stream leg pages by entry id: the
        inclusive ``min`` makes the first item of page N a repeat of page N-1's
        last, which the loop skips. The delayed leg pages by the zset's own
        ``(score, member)`` order: the cursor is the last pair probed, and
        page N is a ``ZRANGEBYSCORE`` from the cursor's score — again an
        inclusive bound, whose repeated tie prefix the loop skips the same
        way, so members sharing the cursor's deadline are never jumped past.
        A score bound is absolute: a ``ZREM`` below the cursor (claim-driven
        promotions run exactly there at boot) shifts ranks, not scores, so
        the frontier member stays inside the page that follows and the
        probe does not miss it — the offset pagination this replaced could,
        and documented the miss as accepted skew at the price of a duplicate
        driver. The one shape a score-only bound cannot express is a tie
        group a whole page wide: no bound starting at the group's score can
        see past its head, so the scan logs ``queue.live_scan_tie_overflow``
        and steps past that score on an exclusive bound — the unseen tail of
        that one score goes unprobed, a bounded and observed degradation
        that this backend's own enqueues cannot produce (each delayed score
        is stamped to the microsecond, and a page of 128 identical floats
        would need 128 enqueues inside one microsecond).
        """
        target = str(correlation_id)
        key = self._keys.stream(stream)
        cursor = "-"
        while True:
            entries = await self.client.xrange(key, min=cursor, max="+", count=_SCAN_BATCH)
            if not entries:
                break
            for entry_id, fields in entries:
                if entry_id == cursor:
                    continue
                envelope = loads(fields.get("d") if fields else None, {}) or {}
                if envelope.get("correlation_id") == target:
                    return f"{stream.value}{_ID_SEP}{entry_id}"
            cursor = entries[-1][0]
            if len(entries) < _SCAN_BATCH:
                break
        # Keyset state: ``floor`` is the score bound the next page starts
        # from, ``seen`` the last (score, member) probed — the cursor. The
        # fetch bound is the score alone because that is all a zset range
        # command can express; the member half of the cursor is enforced by
        # the skip below, which is what keeps the tie group at the frontier
        # score inside the window instead of jumped past it.
        floor = "-inf"
        seen: tuple[float, str] | None = None
        while True:
            page = await self.client.zrangebyscore(
                self._keys.delayed(stream),
                floor,
                "+inf",
                start=0,
                num=_SCAN_BATCH,
                withscores=True,
            )
            if not page:
                break
            advanced = False
            for member, score in page:
                pair = (float(score), member)
                if seen is not None and pair <= seen:
                    # The inclusive floor re-returns the tie prefix at the
                    # frontier score; only pairs past the cursor are new.
                    continue
                raw = await self.client.hget(self._keys.delayed_body(stream), member)
                envelope = loads(raw, {}) or {}
                if envelope.get("correlation_id") == target:
                    return f"{stream.value}{_ID_SEP}{_DELAYED_PREFIX}{member}"
                seen = pair
                advanced = True
            if len(page) < _SCAN_BATCH:
                break
            if not advanced:
                # A full page of repeats means one score's tie group fills
                # the whole page: every page from that score re-returns the
                # same head, so the only alternatives are looping on it
                # forever or stepping past the score. Step, and say so —
                # the unseen tail of that one score is the single shape
                # keyset pagination over a zset cannot reach.
                frontier_score = float(page[-1][1])
                log.warning(
                    "queue.live_scan_tie_overflow",
                    stream=stream.value,
                    score=frontier_score,
                    batch=_SCAN_BATCH,
                    backend="redis",
                )
                floor = f"({frontier_score}"
                continue
            floor = str(float(page[-1][1]))
        return None

    async def close(self) -> None:
        """Close only a client we created; an injected one belongs to the caller."""
        if self._client is not None and self._owns_client:
            closer = getattr(self._client, "aclose", None) or self._client.close
            await closer()
            self._client = None


class RedisDistributedLock(DistributedLock):
    """``SET NX PX`` lock with Lua compare-and-act release.

    The value stored at the key is the holder id, and every mutating operation
    checks it inside a Lua script. Scripts run atomically in Redis, which is
    what closes the window a client-side get-then-delete would leave open —
    the window in which a lease expires, passes to a new holder, and the old
    holder deletes a lock it no longer owns.
    """

    def __init__(
        self,
        url: str | None = None,
        settings: QueueSettings | None = None,
        *,
        client: Any | None = None,
        namespace: str = _DEFAULT_NAMESPACE,
    ) -> None:
        self._settings = settings or QueueSettings()
        self._keys = _RedisKeys(namespace, _DEFAULT_GROUP)
        self._owns_client = client is None
        self._client: Any = client
        self._url = url

    @property
    def client(self) -> Any:
        if self._client is None:
            if not self._url:
                raise StorageError("redis lock needs a url or a client", substrate="redis")
            self._client = _redis_asyncio().from_url(self._url, decode_responses=True)
        return self._client

    async def acquire(self, key: str, holder: str, ttl: float) -> bool:
        if ttl <= 0:
            raise ValueError(f"lock ttl must be positive, got {ttl}")
        result = await self.client.eval(
            _ACQUIRE_LUA, 1, self._keys.lock(key), holder, int(ttl * 1000)
        )
        return bool(result)

    async def release(self, key: str, holder: str) -> bool:
        result = await self.client.eval(_RELEASE_LUA, 1, self._keys.lock(key), holder)
        return bool(result)

    async def refresh(self, key: str, holder: str, ttl: float) -> bool:
        if ttl <= 0:
            raise ValueError(f"lock ttl must be positive, got {ttl}")
        result = await self.client.eval(
            _REFRESH_LUA, 1, self._keys.lock(key), holder, int(ttl * 1000)
        )
        return bool(result)

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            closer = getattr(self._client, "aclose", None) or self._client.close
            await closer()
            self._client = None


def _split_id(message_id: str) -> tuple[StreamName, str]:
    """Recover the stream and backend handle from a composite message id."""
    stream_value, separator, handle = message_id.partition(_ID_SEP)
    if not separator:
        raise StorageError(
            "malformed redis queue message id", substrate="redis", message_id=message_id
        )
    try:
        return StreamName(stream_value), handle
    except ValueError as exc:
        raise StorageError(
            "unknown stream in queue message id", substrate="redis", message_id=message_id
        ) from exc


def _envelope_to_message(
    message_id: str, stream: StreamName, envelope: dict[str, Any]
) -> QueueMessage:
    return QueueMessage(
        id=message_id,
        stream=stream,
        correlation_id=(
            uuid.UUID(envelope["correlation_id"]) if envelope.get("correlation_id") else None
        ),
        session_id=uuid.UUID(envelope["session_id"]) if envelope.get("session_id") else None,
        priority=int(envelope.get("priority", DEFAULT_PRIORITY)),
        payload=envelope.get("payload") or {},
        attempts=int(envelope.get("attempts", 0)),
        max_attempts=int(envelope.get("max_attempts", 3)),
        enqueued_at=from_iso(envelope["enqueued_at"]),
        visible_after=from_iso(envelope["visible_after"]),
    )
