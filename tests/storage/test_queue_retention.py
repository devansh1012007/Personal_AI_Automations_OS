"""Queue-backend retention + requeue-idempotency contract (T-306, T-302 leg).

The queue layer owns three new ``MessageQueue`` methods:
``purge_done_older_than`` / ``purge_dead_older_than`` (the bounded row
deletes INV-10 F-1 asked for) and ``requeue_if_absent`` (the queue-layer
correlation idempotency W3-IMPL-02 deferred to this wave for the Redis
topology). The Redis leg is driven against a fake client in the
``test_queue.py`` recording-client tradition: what is under test is the
*commands the backend issues*, which a live server cannot be made to
produce deterministically.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paa.config import QueueSettings
from paa.storage.queue.base import StreamName
from paa.storage.queue.sqlite_backend import (
    _SELECT_LIVE_FOR_CORRELATION_SQL,
    SqliteMessageQueue,
)
from paa.storage.relational.database import Database, dumps, to_iso

WORKERS = StreamName.WORKERS_ALLOC
ORCHESTRATOR = StreamName.ORCHESTRATOR_CORE

NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)


def _stream_id(entry_id: str) -> tuple[int, int]:
    """A stream id as its ``(millis, sequence)`` pair — ids compare pairwise."""
    ms, _, seq = entry_id.partition("-")
    return (int(ms), int(seq))


async def _done_row(
    db: Database, *, days_old: float, status: str = "done"
) -> str:
    message_id = str(uuid.uuid4())
    when = NOW - timedelta(days=days_old)
    await db.execute(
        "INSERT INTO queue_messages (id, stream, priority, payload, status, attempts, "
        "max_attempts, visible_after, enqueued_at, completed_at) "
        "VALUES (?, 'workers:alloc', 100, '{}', ?, 0, 3, ?, ?, ?)",
        (message_id, status, to_iso(when), to_iso(when), to_iso(when)),
    )
    return message_id


# -- sqlite: done/dead retention -------------------------------------------


async def test_done_purge_removes_only_old_done_rows(db: Database) -> None:
    queue = SqliteMessageQueue(db, QueueSettings())
    old_a = await _done_row(db, days_old=10)
    old_b = await _done_row(db, days_old=9)
    await _done_row(db, days_old=1)

    removed = await queue.purge_done_older_than(NOW - timedelta(days=7))

    assert removed == 2
    rows = {row["id"] for row in await db.fetch_all("SELECT id FROM queue_messages")}
    assert old_a not in rows and old_b not in rows
    assert len(rows) == 1


async def test_done_purge_never_touches_ready_claimed_or_dead(db: Database) -> None:
    queue = SqliteMessageQueue(db, QueueSettings())
    await _done_row(db, days_old=400, status="ready")
    await _done_row(db, days_old=400, status="claimed")
    await _done_row(db, days_old=400, status="dead")

    removed = await queue.purge_done_older_than(NOW - timedelta(days=7))

    assert removed == 0
    assert int(await db.fetch_value("SELECT COUNT(*) FROM queue_messages") or 0) == 3


async def test_done_purge_is_idempotent(db: Database) -> None:
    queue = SqliteMessageQueue(db, QueueSettings())
    await _done_row(db, days_old=10)
    first = await queue.purge_done_older_than(NOW - timedelta(days=7))
    second = await queue.purge_done_older_than(NOW - timedelta(days=7))

    assert first == 1
    assert second == 0


async def test_done_purge_bounds_the_statement(db: Database) -> None:
    """One call removes at most ``limit`` rows — the bounded work unit."""
    queue = SqliteMessageQueue(db, QueueSettings())
    for _ in range(7):
        await _done_row(db, days_old=10)

    removed = await queue.purge_done_older_than(NOW - timedelta(days=7), limit=3)

    assert removed == 3
    assert int(await db.fetch_value("SELECT COUNT(*) FROM queue_messages") or 0) == 4


async def test_done_purge_refuses_a_bad_limit(db: Database) -> None:
    queue = SqliteMessageQueue(db, QueueSettings())
    with pytest.raises(ValueError, match="limit must be >= 1"):
        await queue.purge_done_older_than(NOW, limit=0)


async def test_dead_purge_names_each_destroyed_letter(db: Database) -> None:
    """Evidence is destroyed at WARNING per id — the audit trail."""
    import structlog

    queue = SqliteMessageQueue(db, QueueSettings())
    ids = [await _done_row(db, days_old=40, status="dead") for _ in range(3)]

    with structlog.testing.capture_logs() as captured:
        removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert removed == 3
    expired = [log for log in captured if log.get("event") == "queue.dead_letter_expired"]
    assert {entry.get("message_id") for entry in expired} == set(ids)
    assert len(expired) == 3


async def test_dead_purge_keeps_young_letters(db: Database) -> None:
    queue = SqliteMessageQueue(db, QueueSettings())
    await _done_row(db, days_old=10, status="dead")

    removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert removed == 0
    assert int(await db.fetch_value("SELECT COUNT(*) FROM queue_messages") or 0) == 1


async def test_dead_census_counts_exactly_what_the_purge_retires(db: Database) -> None:
    """The dry-run half of the dead sweep: the purge's own predicate, counted.

    The census is what retention's preview reads, so it must name exactly
    the rows the looping purge retires — the same status and cutoff, no
    ``LIMIT``, and the young letter in neither the count nor the delete.
    """
    queue = SqliteMessageQueue(db, QueueSettings())
    await _done_row(db, days_old=40, status="dead")
    await _done_row(db, days_old=40, status="dead")
    await _done_row(db, days_old=10, status="dead")  # younger than the cutoff

    counted = await queue.count_dead_older_than(NOW - timedelta(days=30))
    removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert counted == 2
    assert removed == 2  # dry == wet: the census previewed the exact delete
    assert int(await db.fetch_value("SELECT COUNT(*) FROM queue_messages") or 0) == 1


# -- sqlite: requeue_if_absent (T-302's queue-layer dedup) ------------------


async def test_requeue_if_absent_suppresses_when_a_live_row_drives_the_lineage(
    db: Database,
) -> None:
    """A ready row for the correlation makes the requeue a logged no-op."""
    queue = SqliteMessageQueue(db, QueueSettings())
    correlation_id = uuid.uuid4()
    await queue.enqueue(
        ORCHESTRATOR, {"goal": "x"}, correlation_id=correlation_id
    )

    suppressed = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
        correlation_id=correlation_id,
    )

    assert suppressed is None
    live = int(
        await db.fetch_value(
            "SELECT COUNT(*) FROM queue_messages WHERE status IN ('ready', 'claimed')"
        )
        or 0
    )
    assert live == 1  # the original, never a second copy


async def test_requeue_if_absent_enqueues_when_no_live_row_exists(db: Database) -> None:
    """The lineage's only row is done: a requeue is legitimately needed."""
    queue = SqliteMessageQueue(db, QueueSettings())
    correlation_id = uuid.uuid4()
    message = await queue.enqueue(
        ORCHESTRATOR, {"goal": "x"}, correlation_id=correlation_id
    )
    await queue.ack(message.id)

    requeued = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
        correlation_id=correlation_id,
    )

    assert requeued is not None
    assert requeued.correlation_id == correlation_id


async def test_requeue_if_absent_dead_letters_do_not_block_a_needed_requeue(
    db: Database,
) -> None:
    """A dead letter exhausted its budget; the lineage still needs driving."""
    queue = SqliteMessageQueue(db, QueueSettings())
    correlation_id = uuid.uuid4()
    message = await queue.enqueue(
        ORCHESTRATOR, {"goal": "x"}, correlation_id=correlation_id, max_attempts=1
    )
    buried = await queue.nack(message.id, "boom")
    assert buried is not None and buried.is_exhausted  # it is dead, not ready

    requeued = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
        correlation_id=correlation_id,
    )

    assert requeued is not None


async def test_requeue_if_absent_without_a_correlation_enqueues_unconditionally(
    db: Database,
) -> None:
    """Nothing to dedupe on: the guarded form is the plain enqueue."""
    queue = SqliteMessageQueue(db, QueueSettings())

    message = await queue.requeue_if_absent(WORKERS, {"task": "compile"})

    assert message is not None
    assert message.stream == WORKERS
    assert message.payload == {"task": "compile"}


async def test_requeue_if_absent_is_scoped_to_the_named_stream(db: Database) -> None:
    """A live row on another stream does not suppress this stream's requeue."""
    queue = SqliteMessageQueue(db, QueueSettings())
    correlation_id = uuid.uuid4()
    await queue.enqueue(WORKERS, {"task": "x"}, correlation_id=correlation_id)

    requeued = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id)}, correlation_id=correlation_id
    )

    assert requeued is not None  # the WORKERS row guards WORKERS, not ORCHESTRATOR


async def test_concurrent_requeues_admit_exactly_one_live_row(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live-check and the insert are one transaction (fault class 6).

    Two requeues for the same lineage that both run their live-count before
    either inserts both observe "no live row" and both enqueue — the task
    driven twice. The rendezvous hooks ``db.fetch_value`` on the live-count
    SQL — the read API only an unguarded check-then-act shape uses — and
    makes the first two arrivals each wait for the other, so any regression
    to that shape is forced into the interleave deterministically (a plain
    gather would leave it to the read pool's timing). With the fix, the
    count runs inside the write transaction and never touches that API:
    the rendezvous never fires, the write lock serialises the two calls,
    and the second requeue's count sees the first's row — exactly one live
    message, one ``None``.
    """
    correlation_id = uuid.uuid4()
    queue = SqliteMessageQueue(db, QueueSettings())

    arrived = 0
    both_live_checks_are_in = asyncio.Event()
    real_fetch_value = db.fetch_value

    async def overlapping_live_checks(sql: str, params: Sequence[Any] = ()) -> Any:
        nonlocal arrived
        # The gate applies to the guarded requeue's live-count only, and
        # only to the first two arrivals: later probes (this test's own
        # assertions) pass straight through.
        if sql == _SELECT_LIVE_FOR_CORRELATION_SQL and arrived < 2:
            arrived += 1
            if arrived == 2:
                both_live_checks_are_in.set()
            await both_live_checks_are_in.wait()
        return await real_fetch_value(sql, params)

    monkeypatch.setattr(db, "fetch_value", overlapping_live_checks)

    first, second = await asyncio.gather(
        queue.requeue_if_absent(
            ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
            correlation_id=correlation_id,
        ),
        queue.requeue_if_absent(
            ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
            correlation_id=correlation_id,
        ),
    )

    live = int(
        await db.fetch_value(
            "SELECT COUNT(*) FROM queue_messages "
            "WHERE stream = ? AND correlation_id = ? "
            "AND status IN ('ready', 'claimed')",
            (ORCHESTRATOR.value, str(correlation_id)),
        )
        or 0
    )
    assert live == 1, "two concurrent requeues must not both enqueue the lineage"
    assert (first is None) != (second is None), "exactly one requeue is the admitted one"


# -- redis backend, against the recording fake client ----------------------


class _RecordingRedisClient:
    """The fake-client tradition from tests/storage/test_queue.py: answers
    each command a real server would answer, records the issue order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        #: Stream entries, keyed by the key they live on.
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = {}
        #: Hash members (the delayed bodies), keyed by key.
        self.hashes: dict[str, dict[str, str]] = {}
        #: Sorted-set members, keyed by key.
        self.zsets: dict[str, list[str]] = {}
        #: Plain string keys (the admission markers), with their values.
        self.strings: dict[str, str] = {}
        #: When set, ``xrange`` answers nothing: the caller under test is
        #: inside the racing window where the winner's ``XADD`` has not
        #: landed yet, and no scan — however faithful — could see it.
        self.blind_scans = False
        self._next_id = 0

    def _entry(self, key: str, fields: dict[str, str]) -> tuple[str, dict[str, str]]:
        self._next_id += 1
        entry = (f"{self._next_id}-1", fields)
        self.streams.setdefault(key, []).append(entry)
        return entry

    async def xadd(self, key: str, fields: dict[str, str]) -> str:
        self.calls.append(f"xadd:{key}")
        return self._entry(key, fields)[0]

    async def xrange(
        self, key: str, min: str = "-", max: str = "+", count: int | None = None
    ) -> list[tuple[str, dict[str, str]]]:
        self.calls.append(f"xrange:{key}")
        if self.blind_scans:
            return []
        entries = list(self.streams.get(key, []))
        # A server answers the bounded range on *both* ends, inclusively:
        # the max half, or a purge under test would see entries the cutoff
        # excludes; the min half, or a paged scan (the retention census,
        # ``_find_live_handle``) would re-read page one forever instead of
        # advancing past the repeated first entry the inclusive ``min``
        # hands it.
        if min != "-":
            floor = _stream_id(min)
            entries = [e for e in entries if _stream_id(e[0]) >= floor]
        if max != "+":
            ceiling = _stream_id(max)
            entries = [e for e in entries if _stream_id(e[0]) <= ceiling]
        if count is not None:
            entries = entries[:count]
        return entries

    async def xdel(self, key: str, entry_id: str) -> int:
        self.calls.append(f"xdel:{key}:{entry_id}")
        entries = self.streams.get(key, [])
        self.streams[key] = [e for e in entries if e[0] != entry_id]
        return 1

    async def xack(self, key: str, group: str, entry_id: str) -> int:
        self.calls.append(f"xack:{key}:{entry_id}")
        return 1

    async def zrange(self, key: str, start: int, stop: int) -> list[str]:
        # The requested bounds are part of the record: the paginated scan
        # must ask for bounded pages, never one ``zrange(key, 0, -1)``.
        self.calls.append(f"zrange:{key}:{start}:{stop}")
        members = list(self.zsets.get(key, []))
        if stop == -1:
            return members
        return members[start : stop + 1]  # a server's stop is inclusive

    async def set(
        self, key: str, value: str, nx: bool = False, ex: int | None = None
    ) -> bool | None:
        self.calls.append(f"set:{key}")
        if nx and key in self.strings:
            return None  # a real server's NX answer when the key is held
        self.strings[key] = value
        return True

    async def hget(self, key: str, member: str) -> str | None:
        self.calls.append(f"hget:{key}")
        return self.hashes.get(key, {}).get(member)

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, []))

    async def xlen(self, key: str) -> int:
        return len(self.streams.get(key, []))

    async def xgroup_create(self, key: str, group: str, **kwargs: Any) -> None:
        return None

    async def ping(self) -> bool:
        return True


def _redis_queue(client: _RecordingRedisClient) -> Any:
    from paa.storage.queue.redis_backend import RedisMessageQueue

    return RedisMessageQueue(settings=QueueSettings(), client=client, namespace="paa:test")


def _envelope(
    correlation_id: str | None = None, payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    return {
        "correlation_id": correlation_id,
        "session_id": None,
        "priority": 100,
        "payload": payload or {},
        "attempts": 0,
        "max_attempts": 3,
        "enqueued_at": to_iso(NOW),
        "visible_after": to_iso(NOW),
    }


async def test_redis_requeue_if_absent_suppresses_on_a_live_stream_entry() -> None:
    """T-302's deferred leg: the redis topology dedupes the re-sweep requeue."""
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()
    await queue.enqueue(
        ORCHESTRATOR, {"goal": "x"}, correlation_id=correlation_id
    )

    suppressed = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
        correlation_id=correlation_id,
    )

    assert suppressed is None
    # exactly one xadd — the original enqueue, never a second copy
    assert client.calls.count("xadd:paa:test:orchestrator:core") == 1


async def test_redis_concurrent_requeues_admit_exactly_one() -> None:
    """The admission marker closes the window the scan cannot see (class 6).

    Two requeues race inside the window where the winner's ``XADD`` has
    not landed for the racer's scan — forced with a blind scan, the
    deterministic stand-in for "the scan ran before the publish". The
    only thing then standing between the racer and a second copy is the
    admission marker: ``SET key value NX EX`` on a per-lineage key — one
    key, one command, so cluster-safe with no Lua. Before the marker
    both requeues published: the lineage driven twice.
    """
    client = _RecordingRedisClient()
    client.blind_scans = True
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()

    first, second = await asyncio.gather(
        queue.requeue_if_absent(
            ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
            correlation_id=correlation_id,
        ),
        queue.requeue_if_absent(
            ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
            correlation_id=correlation_id,
        ),
    )

    assert client.calls.count("xadd:paa:test:orchestrator:core") == 1, (
        "two concurrent requeues must not both publish the lineage"
    )
    assert (first is None) != (second is None), "exactly one requeue is the admitted one"


async def test_redis_find_live_handle_pages_the_delayed_leg() -> None:
    """The delayed-side scan asks for bounded pages, never one unbounded ZRANGE.

    The stream leg was already paginated by entry id; the delayed leg
    used to ask for the whole zset in one reply (``zrange(key, 0, -1)``),
    which is exactly the unbounded-reply shape the package's page-size
    discipline exists to prevent. The lineage in flight here sits beyond
    the first page: finding it is itself the proof that every page was
    walked, and the recorded bounds are the proof each page was bounded.
    """
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()
    delayed_zset = "paa:test:workers:alloc:delayed"
    delayed_body = "paa:test:workers:alloc:delayed:body"
    beyond_one_page = 300  # > 2 x _SCAN_BATCH (128): the target sits on page 3
    client.zsets[delayed_zset] = [f"nonce-{i}" for i in range(beyond_one_page)]
    client.hashes[delayed_body] = {
        **{f"nonce-{i}": dumps(_envelope()) for i in range(0, 260)},
        "nonce-260": dumps(_envelope(str(correlation_id))),
    }

    handle = await queue._find_live_handle(WORKERS, correlation_id)

    assert handle == f"{WORKERS.value}#delayed:nonce-260"
    pages = [c for c in client.calls if c.startswith(f"zrange:{delayed_zset}")]
    assert len(pages) >= 2, "the delayed leg must be walked in pages, not one reply"
    assert pages[0] == f"zrange:{delayed_zset}:0:127", "the first page is one batch, bounded"
    whole = f"zrange:{delayed_zset}:0:-1"
    assert whole not in pages, "no page may ask for the whole zset"


async def test_redis_requeue_if_absent_enqueues_when_the_lineage_is_retired() -> None:
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()
    entry_id = await queue.enqueue(
        ORCHESTRATOR, {"goal": "x"}, correlation_id=correlation_id
    )
    # ack retires the entry (XDEL): the lineage has nothing live.
    await queue.ack(entry_id.id)

    requeued = await queue.requeue_if_absent(
        ORCHESTRATOR, {"correlation_id": str(correlation_id), "recovered": True},
        correlation_id=correlation_id,
    )

    assert requeued is not None


async def test_redis_requeue_if_absent_finds_a_delayed_parked_message() -> None:
    """A delayed message parked in the side table is live for its lineage."""
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()
    delayed_body = "paa:test:workers:alloc:delayed:body"
    delayed_zset = "paa:test:workers:alloc:delayed"
    client.hashes[delayed_body] = {"nonce-1": dumps(_envelope(str(correlation_id)))}
    client.zsets[delayed_zset] = ["nonce-1"]

    suppressed = await queue.requeue_if_absent(
        WORKERS, {"task": "again"}, correlation_id=correlation_id
    )

    assert suppressed is None
    assert "xadd:paa:test:workers:alloc" not in client.calls


async def test_redis_dead_letters_do_not_count_as_live() -> None:
    """A dead letter is not a live message — a still-open lineage requeues."""
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    correlation_id = uuid.uuid4()
    dead_key = "paa:test:workers:alloc:dead"
    client.streams[dead_key] = [("1-1", {"d": dumps(_envelope(str(correlation_id)))})]

    requeued = await queue.requeue_if_absent(
        WORKERS, {"task": "again"}, correlation_id=correlation_id
    )

    assert requeued is not None


async def test_redis_done_purge_is_an_honest_zero() -> None:
    """Redis ack removes entries outright: there are no done rows to purge."""
    client = _RecordingRedisClient()
    queue = _redis_queue(client)

    removed = await queue.purge_done_older_than(NOW - timedelta(days=7))

    assert removed == 0
    assert client.calls == []  # not even a probe: nothing to ask for


async def test_redis_dead_purge_retires_listed_ids_with_audit_lines() -> None:
    import structlog

    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    dead_key = "paa:test:workers:alloc:dead"
    # Entries at millis 1 and 2 are older than the cutoff; 9999999999999 is not.
    client.streams[dead_key] = [
        ("1-1", {"d": dumps(_envelope())}),
        ("2-1", {"d": dumps(_envelope())}),
        ("9999999999999-1", {"d": dumps(_envelope())}),
    ]

    with structlog.testing.capture_logs() as captured:
        removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert removed == 2
    remaining = [entry_id for entry_id, _ in client.streams[dead_key]]
    assert remaining == ["9999999999999-1"]
    expired = [log for log in captured if log.get("event") == "queue.dead_letter_expired"]
    assert {entry.get("message_id") for entry in expired} == {
        "workers:alloc#1-1",
        "workers:alloc#2-1",
    }


async def test_redis_dead_purge_walks_every_streams_dead_key() -> None:
    """Dead letters are per-stream keys; the sweep covers them all."""
    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    client.streams["paa:test:heartbeat:ping:dead"] = [("1-1", {"d": dumps(_envelope())})]
    client.streams["paa:test:dead_letter:poison:dead"] = [("2-1", {"d": dumps(_envelope())})]

    removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert removed == 2
    assert client.calls.count("xdel:paa:test:heartbeat:ping:dead:1-1") == 1
    assert client.calls.count("xdel:paa:test:dead_letter:poison:dead:2-1") == 1


async def test_redis_dead_census_pages_a_key_longer_than_one_scan_batch() -> None:
    """The census pages ``XRANGE`` — a long dead key is counted exactly once.

    Redis Streams expose no range-count command, so the census walks the
    ids in bounded pages; the inclusive ``min`` makes page N's first entry
    a repeat of page N-1's last, and the discipline is to count it once.
    The count is the whole backlog a looping purge of the same cutoff
    retires — the preview an operator reads before flipping ``dry_run``.
    """
    from paa.storage.queue.redis_backend import _SCAN_BATCH

    client = _RecordingRedisClient()
    queue = _redis_queue(client)
    dead_key = "paa:test:workers:alloc:dead"
    base = int((NOW - timedelta(days=40)).timestamp() * 1000)
    # One page and a bit of expired letters, then one younger than the cutoff.
    entries = [
        (f"{base + i}-1", {"d": dumps(_envelope())}) for i in range(_SCAN_BATCH + 7)
    ]
    young = f"{int(NOW.timestamp() * 1000)}-1"
    entries.append((young, {"d": dumps(_envelope())}))
    client.streams[dead_key] = entries

    counted = await queue.count_dead_older_than(NOW - timedelta(days=30))
    removed = await queue.purge_dead_older_than(NOW - timedelta(days=30))

    assert counted == _SCAN_BATCH + 7
    assert removed == _SCAN_BATCH + 7  # dry == wet, past one page
    assert [entry_id for entry_id, _ in client.streams[dead_key]] == [young]
