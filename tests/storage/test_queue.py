"""Durable queue, distributed lock and backpressure tests.

The load-bearing test in this file is ``test_concurrent_claims_deliver_each
_message_exactly_once``. Everything else verifies a behaviour you would notice
was broken; that one verifies a behaviour that breaks *only under concurrency*,
which is where a queue is both hardest to get right and most expensive to get
wrong."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paa.config import QueueSettings, Settings
from paa.core.types import ComplexityModality
from paa.storage.queue import (
    BackpressureController,
    BackpressureState,
    SqliteDistributedLock,
    SqliteMessageQueue,
    StreamName,
    get_lock,
    get_queue,
)
from paa.storage.queue.base import CONTROL_PLANE_STREAMS, LockUnavailableError
from paa.storage.relational.connection import Result
from paa.storage.relational.database import Database, dumps, to_iso, utc_now
from paa.storage.relational.errors import UniqueViolation

WORKERS = StreamName.WORKERS_ALLOC


@pytest.fixture
async def db(tmp_path) -> AsyncIterator[Database]:
    """A connected database on a throwaway file.

    Deliberately local rather than inherited from ``conftest``: several tests
    here reopen the same path to prove durability across a restart, so the
    fixture's file naming is part of what they assert on.
    """
    database = Database(tmp_path / "queue.db")
    await database.connect()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
def settings() -> QueueSettings:
    return QueueSettings(
        backpressure_depth=10,
        shed_load_depth=50,
        max_delivery_attempts=3,
        visibility_timeout_seconds=300.0,
        entity_lock_ttl_seconds=60.0,
    )


@pytest.fixture
def queue(db: Database, settings: QueueSettings) -> SqliteMessageQueue:
    return SqliteMessageQueue(db, settings)


@pytest.fixture
def lock(db: Database, settings: QueueSettings) -> SqliteDistributedLock:
    return SqliteDistributedLock(db, settings)


# ---------------------------------------------------------------------------
# Round trip
# ---------------------------------------------------------------------------


async def test_enqueue_claim_ack_round_trip(queue: SqliteMessageQueue) -> None:
    correlation_id = uuid.uuid4()
    enqueued = await queue.enqueue(
        WORKERS, {"task": "compile"}, correlation_id=correlation_id, priority=50
    )

    assert enqueued.stream is WORKERS
    assert enqueued.payload == {"task": "compile"}
    assert enqueued.attempts == 0
    assert await queue.depth(WORKERS) == 1

    claimed = await queue.claim(WORKERS, "worker-1")
    assert len(claimed) == 1
    assert claimed[0].id == enqueued.id
    assert claimed[0].correlation_id == correlation_id
    assert claimed[0].payload == {"task": "compile"}
    assert claimed[0].priority == 50

    # A claimed message is still outstanding work, so depth must not drop yet.
    assert await queue.depth(WORKERS) == 1

    # It is invisible to peers for the duration of the visibility window.
    assert await queue.claim(WORKERS, "worker-2") == []

    assert await queue.ack(claimed[0].id) is True
    assert await queue.depth(WORKERS) == 0
    assert await queue.claim(WORKERS, "worker-2") == []


async def test_ack_of_unknown_message_is_false(queue: SqliteMessageQueue) -> None:
    assert await queue.ack(str(uuid.uuid4())) is False


async def test_depth_is_per_stream(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"n": 1})
    await queue.enqueue(WORKERS, {"n": 2})
    await queue.enqueue(StreamName.CRITIC_AUDIT, {"n": 3})

    assert await queue.depth(WORKERS) == 2
    assert await queue.depth(StreamName.CRITIC_AUDIT) == 1
    assert await queue.depth(StreamName.PLANNER_STRAT) == 0


async def test_purge_removes_only_the_named_stream(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"n": 1})
    await queue.enqueue(StreamName.CRITIC_AUDIT, {"n": 2})

    assert await queue.purge(WORKERS) == 1
    assert await queue.depth(WORKERS) == 0
    assert await queue.depth(StreamName.CRITIC_AUDIT) == 1


# ---------------------------------------------------------------------------
# Concurrency — the critical property
# ---------------------------------------------------------------------------


async def test_concurrent_claims_deliver_each_message_exactly_once(
    queue: SqliteMessageQueue,
) -> None:
    """Racing consumers must partition the backlog, never duplicate it.

    Twenty consumers ask for five messages each against a backlog of fifty.
    Capacity (100) deliberately exceeds supply so every claim contends: if the
    select and the mark-claimed update were not one transaction, two consumers
    would read the same rows before either wrote, and the same message would be
    handed out twice.
    """
    total = 50
    enqueued = [await queue.enqueue(WORKERS, {"n": i}) for i in range(total)]

    batches = await asyncio.gather(
        *(queue.claim(WORKERS, f"worker-{i}", limit=5) for i in range(20))
    )

    claimed_ids = [message.id for batch in batches for message in batch]
    assert len(claimed_ids) == len(set(claimed_ids)), "a message was claimed more than once"
    assert set(claimed_ids) == {m.id for m in enqueued}, "some messages were never claimed"
    assert len(claimed_ids) == total

    # Payloads survive the race intact — no cross-message field bleed.
    payload_ns = sorted(m.payload["n"] for batch in batches for m in batch)
    assert payload_ns == list(range(total))


async def test_concurrent_claims_and_acks_drain_the_queue(queue: SqliteMessageQueue) -> None:
    """A full concurrent claim/ack cycle leaves nothing behind and loses nothing."""
    total = 30
    for i in range(total):
        await queue.enqueue(WORKERS, {"n": i})

    processed: list[int] = []

    async def worker(name: str) -> None:
        while True:
            messages = await queue.claim(WORKERS, name, limit=3)
            if not messages:
                return
            for message in messages:
                processed.append(message.payload["n"])
                await queue.ack(message.id)

    await asyncio.gather(*(worker(f"worker-{i}") for i in range(8)))

    assert sorted(processed) == list(range(total))
    assert await queue.depth(WORKERS) == 0


async def test_concurrent_acks_of_one_message_settle_once(queue: SqliteMessageQueue) -> None:
    message = await queue.enqueue(WORKERS, {"n": 1})
    await queue.claim(WORKERS, "worker-1")

    results = await asyncio.gather(*(queue.ack(message.id) for _ in range(5)))
    assert sum(results) == 1, "ack must be effectively-once, not idempotently-true"


# ---------------------------------------------------------------------------
# Retry and dead-lettering
# ---------------------------------------------------------------------------


async def test_nack_retries_then_dead_letters_at_max_attempts(
    queue: SqliteMessageQueue,
) -> None:
    message = await queue.enqueue(WORKERS, {"task": "poison"}, max_attempts=3)

    for expected_attempts in (1, 2):
        claimed = await queue.claim(WORKERS, "worker-1")
        assert len(claimed) == 1, f"expected redelivery for attempt {expected_attempts}"

        updated = await queue.nack(claimed[0].id, RuntimeError("boom"))
        assert updated is not None
        assert updated.attempts == expected_attempts
        assert await queue.depth(WORKERS) == 1
        assert await queue.dead_letters(WORKERS) == []

    # Third failure exhausts the budget: the message is parked, not retried.
    claimed = await queue.claim(WORKERS, "worker-1")
    assert len(claimed) == 1
    exhausted = await queue.nack(claimed[0].id, RuntimeError("boom"))
    assert exhausted is not None
    assert exhausted.attempts == 3
    assert exhausted.is_exhausted

    assert await queue.claim(WORKERS, "worker-1") == []
    assert await queue.depth(WORKERS) == 0

    dead = await queue.dead_letters(WORKERS)
    assert len(dead) == 1
    assert dead[0].id == message.id
    assert dead[0].payload == {"task": "poison"}
    assert dead[0].attempts == 3


async def test_nack_with_retry_delay_defers_redelivery(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"n": 1})
    claimed = await queue.claim(WORKERS, "worker-1")

    await queue.nack(claimed[0].id, "transient", retry_delay_seconds=60)
    assert await queue.claim(WORKERS, "worker-1") == [], "backoff window was not honoured"
    assert await queue.depth(WORKERS) == 1


async def test_nack_of_a_dead_message_is_a_no_op(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"n": 1}, max_attempts=1)
    claimed = await queue.claim(WORKERS, "worker-1")

    assert (await queue.nack(claimed[0].id, "fatal")) is not None
    assert await queue.nack(claimed[0].id, "fatal again") is None


async def test_nack_records_the_failure_reason(queue: SqliteMessageQueue, db: Database) -> None:
    await queue.enqueue(WORKERS, {"n": 1})
    claimed = await queue.claim(WORKERS, "worker-1")
    await queue.nack(claimed[0].id, ValueError("disk exploded"))

    stored = await db.fetch_value(
        "SELECT last_error FROM queue_messages WHERE id = ?", (claimed[0].id,)
    )
    assert "disk exploded" in stored


# ---------------------------------------------------------------------------
# Visibility timeout and crash recovery
# ---------------------------------------------------------------------------


async def test_expired_claim_is_redelivered_by_reclaim(queue: SqliteMessageQueue) -> None:
    """The crashed-worker path: claim, never ack, get it back."""
    message = await queue.enqueue(WORKERS, {"task": "orphan"})

    # The visibility window is 0.3 s, wide enough that the assertions below
    # still sit inside it after a routine scheduling stall (a 0.05 s window
    # could lapse mid-test and flip the invisible-claim assertion). The
    # lapse sleep is 0.35 s, so the window has genuinely closed when the
    # reclaim runs.
    claimed = await queue.claim(WORKERS, "doomed-worker", visibility_timeout=0.3)
    assert len(claimed) == 1
    assert await queue.claim(WORKERS, "healthy-worker") == []

    await asyncio.sleep(0.35)  # let the visibility window lapse

    assert await queue.reclaim_expired() == 1

    redelivered = await queue.claim(WORKERS, "healthy-worker")
    assert len(redelivered) == 1
    assert redelivered[0].id == message.id
    # A timeout counts as a failed attempt, else a worker-killing message would
    # cycle forever without ever reaching the dead-letter ceiling.
    assert redelivered[0].attempts == 1


async def test_reclaim_ignores_claims_still_within_their_window(
    queue: SqliteMessageQueue,
) -> None:
    await queue.enqueue(WORKERS, {"n": 1})
    await queue.claim(WORKERS, "worker-1", visibility_timeout=300)

    assert await queue.reclaim_expired() == 0
    assert await queue.claim(WORKERS, "worker-2") == []


async def test_repeated_timeouts_eventually_dead_letter(queue: SqliteMessageQueue) -> None:
    """A message that kills every consumer must not cycle indefinitely."""
    await queue.enqueue(WORKERS, {"task": "worker-killer"}, max_attempts=2)

    await queue.claim(WORKERS, "worker-1", visibility_timeout=0.05)
    await asyncio.sleep(0.1)
    assert await queue.reclaim_expired() == 1

    await queue.claim(WORKERS, "worker-2", visibility_timeout=0.05)
    await asyncio.sleep(0.1)
    assert await queue.reclaim_expired() == 1

    assert await queue.claim(WORKERS, "worker-3") == []
    dead = await queue.dead_letters(WORKERS)
    assert len(dead) == 1
    assert dead[0].payload == {"task": "worker-killer"}


# ---------------------------------------------------------------------------
# Ordering
# ---------------------------------------------------------------------------


async def test_dispatch_orders_by_priority_then_fifo(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"label": "normal-first"}, priority=100)
    await queue.enqueue(WORKERS, {"label": "normal-second"}, priority=100)
    await queue.enqueue(WORKERS, {"label": "urgent"}, priority=1)
    await queue.enqueue(WORKERS, {"label": "background"}, priority=900)

    claimed = await queue.claim(WORKERS, "worker-1", limit=4)

    assert [m.payload["label"] for m in claimed] == [
        "urgent",
        "normal-first",
        "normal-second",
        "background",
    ]


async def test_fifo_holds_within_a_priority_band(queue: SqliteMessageQueue) -> None:
    """Same-priority messages dispatch in insertion order.

    Enqueued in a tight loop on purpose: a coarse system clock can stamp
    several messages with an identical ``enqueued_at``, and ordering must still
    be insertion order rather than whatever the storage engine happens to return.
    """
    for i in range(20):
        await queue.enqueue(WORKERS, {"n": i})

    claimed = await queue.claim(WORKERS, "worker-1", limit=20)
    assert [m.payload["n"] for m in claimed] == list(range(20))


# ---------------------------------------------------------------------------
# Delayed delivery
# ---------------------------------------------------------------------------


async def test_delayed_message_is_invisible_until_due(queue: SqliteMessageQueue) -> None:
    delayed = await queue.enqueue(WORKERS, {"task": "later"}, delay_seconds=0.15)

    assert await queue.depth(WORKERS) == 1, "a delayed message is still owed work"
    assert await queue.claim(WORKERS, "worker-1") == []

    await asyncio.sleep(0.2)

    claimed = await queue.claim(WORKERS, "worker-1")
    assert len(claimed) == 1
    assert claimed[0].id == delayed.id


async def test_delayed_message_does_not_block_ready_ones(queue: SqliteMessageQueue) -> None:
    await queue.enqueue(WORKERS, {"label": "later"}, priority=1, delay_seconds=60)
    await queue.enqueue(WORKERS, {"label": "now"}, priority=500)

    claimed = await queue.claim(WORKERS, "worker-1", limit=5)
    assert [m.payload["label"] for m in claimed] == ["now"]


# ---------------------------------------------------------------------------
# Distributed lock
# ---------------------------------------------------------------------------


async def test_lock_excludes_a_second_holder(lock: SqliteDistributedLock) -> None:
    assert await lock.acquire("entity:42", "holder-a", 60) is True
    assert await lock.acquire("entity:42", "holder-b", 60) is False
    assert await lock.current_holder("entity:42") == "holder-a"


async def test_lock_reacquisition_by_the_same_holder_extends_it(
    lock: SqliteDistributedLock,
) -> None:
    assert await lock.acquire("entity:42", "holder-a", 60) is True
    assert await lock.acquire("entity:42", "holder-a", 60) is True


async def test_release_by_a_non_holder_is_refused(lock: SqliteDistributedLock) -> None:
    """The classic distributed-lock bug, guarded explicitly."""
    await lock.acquire("entity:42", "holder-a", 60)

    assert await lock.release("entity:42", "holder-b") is False
    assert await lock.current_holder("entity:42") == "holder-a"
    assert await lock.acquire("entity:42", "holder-b", 60) is False

    assert await lock.release("entity:42", "holder-a") is True
    assert await lock.acquire("entity:42", "holder-b", 60) is True


async def test_expired_lock_frees_itself_for_a_new_holder(lock: SqliteDistributedLock) -> None:
    """A crashed holder cannot run cleanup, so expiry must be checked on acquire."""
    assert await lock.acquire("entity:42", "crashed-holder", 0.05) is True

    await asyncio.sleep(0.1)

    assert await lock.current_holder("entity:42") is None
    assert await lock.acquire("entity:42", "new-holder", 60) is True
    assert await lock.current_holder("entity:42") == "new-holder"


async def test_refresh_extends_only_for_the_live_holder(lock: SqliteDistributedLock) -> None:
    await lock.acquire("entity:42", "holder-a", 0.05)

    assert await lock.refresh("entity:42", "holder-b", 60) is False

    await asyncio.sleep(0.1)
    assert await lock.refresh("entity:42", "holder-a", 60) is False, "a lapsed lease is not ours"


async def test_refresh_keeps_a_long_critical_section_alive(lock: SqliteDistributedLock) -> None:
    # The lease is 0.5 s — comfortably wider than the 0.1 s sleep below, so
    # a routine stall between the two statements cannot lapse it before the
    # refresh runs (a 0.2 s lease failed exactly that way under load).
    await lock.acquire("entity:42", "holder-a", 0.5)
    await asyncio.sleep(0.1)

    assert await lock.refresh("entity:42", "holder-a", 60) is True

    await asyncio.sleep(0.2)
    assert await lock.current_holder("entity:42") == "holder-a"


async def test_concurrent_acquire_yields_exactly_one_winner(lock: SqliteDistributedLock) -> None:
    results = await asyncio.gather(
        *(lock.acquire("entity:42", f"holder-{i}", 60) for i in range(25))
    )
    assert sum(results) == 1


async def test_hold_releases_on_exception(lock: SqliteDistributedLock) -> None:
    """An exception inside a critical section is exactly when release is forgotten."""
    with pytest.raises(RuntimeError, match="body failed"):
        async with lock.hold("entity:42", "holder-a", 60):
            assert await lock.current_holder("entity:42") == "holder-a"
            raise RuntimeError("body failed")

    assert await lock.current_holder("entity:42") is None
    assert await lock.acquire("entity:42", "holder-b", 60) is True


async def test_hold_refuses_when_the_lock_is_taken(lock: SqliteDistributedLock) -> None:
    await lock.acquire("entity:42", "holder-a", 60)

    with pytest.raises(LockUnavailableError):
        async with lock.hold("entity:42", "holder-b", 60):
            pytest.fail("should not have entered the critical section")

    # The refusal must not have disturbed the incumbent's lease.
    assert await lock.current_holder("entity:42") == "holder-a"


async def test_lock_rejects_a_non_positive_ttl(lock: SqliteDistributedLock) -> None:
    with pytest.raises(ValueError, match="ttl must be positive"):
        await lock.acquire("entity:42", "holder-a", 0)


class _ServerShapedLockRowCursor:
    """The cursor half of the fake server-shaped backend."""

    def __init__(self, row: dict[str, Any] | None) -> None:
        self.rowcount = 0
        self._row = row

    async def fetchone(self) -> dict[str, Any] | None:
        return self._row

    async def close(self) -> None:
        return None


class _ServerShapedLockBackend:
    """A lock database that answers the way the server substrate does.

    ``queue_locks.expires_at`` is ``TIMESTAMPTZ`` on PostgreSQL, so the row
    comes back with a native ``datetime`` — the shape ``SqliteDistributedLock``
    used to compare against an ISO string, which raised ``TypeError`` on the
    engine ``schema_postgres.sql`` exists to support. Only the two reads the
    lock makes are modelled: the upsert (whose result is discarded) and the
    re-read of the row.
    """

    def __init__(self, row: dict[str, Any] | None) -> None:
        self._row = row

    def execute(self, sql: str, params: Any = ()) -> Result:
        row = self._row if sql.lstrip().upper().startswith("SELECT") else None

        async def _run() -> Any:
            return _ServerShapedLockRowCursor(row)

        return Result(_run())

    def transaction(self) -> Any:
        @asynccontextmanager
        async def _tx() -> AsyncIterator[_ServerShapedLockBackend]:
            yield self

        return _tx()

    async def fetch_one(self, sql: str, params: Any = ()) -> dict[str, Any] | None:
        return self._row


async def test_lock_reads_the_server_shaped_timestamp(settings: QueueSettings) -> None:
    """``expires_at`` is a datetime on the server substrate; comparing it to a string raised."""
    fresh = {
        "holder": "holder-a",
        "expires_at": datetime.now(UTC) + timedelta(seconds=60),
    }
    lock = SqliteDistributedLock(_ServerShapedLockBackend(fresh), settings)  # type: ignore[arg-type]

    assert await lock.acquire("key", "holder-a", 60) is True
    assert await lock.acquire("key", "holder-b", 60) is False
    assert await lock.current_holder("key") == "holder-a"

    expired = {
        "holder": "holder-a",
        "expires_at": datetime.now(UTC) - timedelta(seconds=1),
    }
    expired_lock = SqliteDistributedLock(_ServerShapedLockBackend(expired), settings)  # type: ignore[arg-type]
    assert await expired_lock.current_holder("key") is None


# ---------------------------------------------------------------------------
# Backpressure — RFC §6.2
# ---------------------------------------------------------------------------


def test_backpressure_transitions_at_the_thresholds(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)

    assert controller.assess(0) is BackpressureState.NORMAL
    assert controller.assess(9) is BackpressureState.NORMAL
    # Inclusive lower bound: the setting names the depth *at which* we degrade.
    assert controller.assess(10) is BackpressureState.DEGRADED
    assert controller.assess(49) is BackpressureState.DEGRADED
    assert controller.assess(50) is BackpressureState.SHEDDING
    assert controller.assess(5000) is BackpressureState.SHEDDING


def test_shedding_state_also_counts_as_degraded(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)

    assert controller.assess(10).is_degraded
    assert controller.assess(50).is_degraded, "shedding must not stop degrading modality"
    assert controller.assess(50).is_shedding
    assert not controller.assess(0).is_degraded


def test_modality_degradation_ladder(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)
    step = controller.degrade_modality

    assert step(ComplexityModality.MAX) is ComplexityModality.COMPLEX
    assert step(ComplexityModality.COMPLEX) is ComplexityModality.STANDARD
    assert step(ComplexityModality.STANDARD) is ComplexityModality.SIMPLE
    # SIMPLE already bypasses the LLM; there is nothing cheaper below it.
    assert step(ComplexityModality.SIMPLE) is ComplexityModality.SIMPLE


def test_degradation_covers_every_modality(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)
    for modality in ComplexityModality:
        assert controller.degrade_modality(modality) in ComplexityModality


def test_control_plane_streams_are_never_shed(settings: QueueSettings) -> None:
    """Shedding the control plane would deadlock recovery."""
    controller = BackpressureController(settings)

    for stream in CONTROL_PLANE_STREAMS:
        assert controller.should_accept(stream, BackpressureState.SHEDDING) is True

    assert controller.should_accept(StreamName.ORCHESTRATOR_CORE, BackpressureState.SHEDDING)
    assert controller.should_accept(StreamName.HEARTBEAT_PING, BackpressureState.SHEDDING)
    assert controller.should_accept(StreamName.DEAD_LETTER_POISON, BackpressureState.SHEDDING)


def test_non_essential_streams_are_shed_only_under_shedding(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)
    shed_able = [s for s in StreamName if s not in CONTROL_PLANE_STREAMS]
    assert shed_able, "the control plane must not be the whole stream set"

    for stream in shed_able:
        assert controller.should_accept(stream, BackpressureState.NORMAL) is True
        assert controller.should_accept(stream, BackpressureState.DEGRADED) is True
        assert controller.should_accept(stream, BackpressureState.SHEDDING) is False


def test_plan_combines_admission_and_degradation(settings: QueueSettings) -> None:
    controller = BackpressureController(settings)

    normal = controller.plan(StreamName.RAW_TELEMETRY, 0, ComplexityModality.MAX)
    assert normal.accepted and normal.modality is ComplexityModality.MAX

    degraded = controller.plan(StreamName.RAW_TELEMETRY, 10, ComplexityModality.MAX)
    assert degraded.accepted and degraded.modality is ComplexityModality.COMPLEX

    shed = controller.plan(StreamName.RAW_TELEMETRY, 50, ComplexityModality.MAX)
    assert not shed.accepted

    control = controller.plan(StreamName.ORCHESTRATOR_CORE, 50, ComplexityModality.COMPLEX)
    assert control.accepted and control.modality is ComplexityModality.STANDARD


async def test_backpressure_reads_real_queue_depth(
    queue: SqliteMessageQueue, settings: QueueSettings
) -> None:
    """The thresholds line up with what ``depth`` actually reports."""
    controller = BackpressureController(settings)

    assert controller.assess(await queue.depth(WORKERS)) is BackpressureState.NORMAL

    for i in range(settings.backpressure_depth):
        await queue.enqueue(WORKERS, {"n": i})
    assert controller.assess(await queue.depth(WORKERS)) is BackpressureState.DEGRADED

    for i in range(settings.shed_load_depth - settings.backpressure_depth):
        await queue.enqueue(WORKERS, {"n": 1000 + i})
    state = controller.assess(await queue.depth(WORKERS))
    assert state is BackpressureState.SHEDDING
    assert controller.should_accept(WORKERS, state) is False
    assert controller.should_accept(StreamName.HEARTBEAT_PING, state) is True


# ---------------------------------------------------------------------------
# Durability — the reason this backend exists
# ---------------------------------------------------------------------------


async def test_message_survives_a_database_restart(tmp_path, settings: QueueSettings) -> None:
    """Enqueue, lose the process, and still find the work waiting.

    This is the whole justification for ADR-0005: an in-memory broker would
    drop these messages, so a restart mid-flight would silently lose queued
    work with nothing to replay from.
    """
    path = tmp_path / "durable.db"
    correlation_id = uuid.uuid4()

    first = Database(path)
    await first.connect()
    queue = SqliteMessageQueue(first, settings)
    original = await queue.enqueue(
        WORKERS, {"task": "survive"}, correlation_id=correlation_id, priority=7
    )
    await queue.close()
    await first.close()

    second = Database(path)
    await second.connect()
    try:
        reopened = SqliteMessageQueue(second, settings)
        assert await reopened.depth(WORKERS) == 1

        claimed = await reopened.claim(WORKERS, "worker-after-restart")
        assert len(claimed) == 1
        assert claimed[0].id == original.id
        assert claimed[0].payload == {"task": "survive"}
        assert claimed[0].correlation_id == correlation_id
        assert claimed[0].priority == 7
        assert await reopened.ack(claimed[0].id) is True
    finally:
        await second.close()


async def test_in_flight_claim_survives_a_restart_and_is_reclaimable(
    tmp_path, settings: QueueSettings
) -> None:
    """A claim held by a process that dies is recovered, not stranded."""
    path = tmp_path / "inflight.db"

    first = Database(path)
    await first.connect()
    queue = SqliteMessageQueue(first, settings)
    await queue.enqueue(WORKERS, {"task": "in-flight"})
    await queue.claim(WORKERS, "doomed-worker", visibility_timeout=0.05)
    await first.close()  # process dies holding the claim

    await asyncio.sleep(0.1)

    second = Database(path)
    await second.connect()
    try:
        recovered = SqliteMessageQueue(second, settings)
        assert await recovered.reclaim_expired() == 1

        claimed = await recovered.claim(WORKERS, "replacement-worker")
        assert len(claimed) == 1
        assert claimed[0].payload == {"task": "in-flight"}
    finally:
        await second.close()


async def test_dead_letters_survive_a_restart(tmp_path, settings: QueueSettings) -> None:
    path = tmp_path / "dead.db"

    first = Database(path)
    await first.connect()
    queue = SqliteMessageQueue(first, settings)
    await queue.enqueue(WORKERS, {"task": "poison"}, max_attempts=1)
    claimed = await queue.claim(WORKERS, "worker-1")
    await queue.nack(claimed[0].id, "fatal")
    await first.close()

    second = Database(path)
    await second.connect()
    try:
        reopened = SqliteMessageQueue(second, settings)
        dead = await reopened.dead_letters(WORKERS)
        assert len(dead) == 1
        assert dead[0].payload == {"task": "poison"}
    finally:
        await second.close()


# ---------------------------------------------------------------------------
# Factories and stream vocabulary
# ---------------------------------------------------------------------------


def test_rfc_defines_exactly_eleven_streams() -> None:
    assert len(StreamName) == 11
    assert len({s.value for s in StreamName}) == 11


def test_factories_honour_the_configured_backend(db: Database, tmp_path) -> None:
    settings = Settings(home=tmp_path)
    assert settings.storage.backend_queue == "sqlite"

    assert isinstance(get_queue(settings, db), SqliteMessageQueue)
    assert isinstance(get_lock(settings, db), SqliteDistributedLock)


def test_sqlite_factories_require_a_database(tmp_path) -> None:
    from paa.core.errors import StorageError

    settings = Settings(home=tmp_path)
    with pytest.raises(StorageError, match="requires a connected Database"):
        get_queue(settings)
    with pytest.raises(StorageError, match="requires a connected Database"):
        get_lock(settings)


def test_redis_factories_build_the_redis_backend(tmp_path) -> None:
    """Backend selection must work even though Redis is not installed here.

    ``redis`` is imported lazily, so constructing the object is the furthest we
    can go without the extra — which is exactly the point of the lazy import.
    """
    pytest.importorskip("redis", reason="the redis extra is not installed")

    from paa.storage.queue.redis_backend import RedisDistributedLock, RedisMessageQueue

    settings = Settings(home=tmp_path)
    settings.storage.backend_queue = "redis"

    assert isinstance(get_queue(settings), RedisMessageQueue)
    assert isinstance(get_lock(settings), RedisDistributedLock)


def test_redis_backend_module_imports_without_the_extra() -> None:
    """The module must import cleanly on a machine with no redis installed."""
    from paa.storage.queue import redis_backend

    assert redis_backend.RedisMessageQueue is not None
    assert isinstance(redis_backend.redis_available(), bool)


# ---------------------------------------------------------------------------
# Redis backend — skips cleanly when no server is reachable
# ---------------------------------------------------------------------------


async def _redis_queue_or_skip(settings: QueueSettings):
    """Build a Redis queue against a live server, or skip the test."""
    pytest.importorskip("redis", reason="the redis extra is not installed")

    from paa.storage.queue.redis_backend import RedisMessageQueue

    namespace = f"paa:test:{uuid.uuid4().hex[:8]}"
    queue = RedisMessageQueue("redis://127.0.0.1:6379/0", settings, namespace=namespace)
    try:
        await queue.client.ping()
    except Exception as exc:  # any connection failure means "no server here"
        await queue.close()
        pytest.skip(f"no reachable redis server: {exc}")
    return queue


async def test_redis_enqueue_claim_ack_round_trip(settings: QueueSettings) -> None:
    queue = await _redis_queue_or_skip(settings)
    try:
        enqueued = await queue.enqueue(WORKERS, {"task": "compile"})
        assert await queue.depth(WORKERS) == 1

        claimed = await queue.claim(WORKERS, "worker-1")
        assert len(claimed) == 1
        assert claimed[0].payload == {"task": "compile"}
        assert claimed[0].id == enqueued.id

        assert await queue.ack(claimed[0].id) is True
        assert await queue.depth(WORKERS) == 0
    finally:
        await queue.purge(WORKERS)
        await queue.close()


async def test_redis_concurrent_claims_deliver_each_message_once(
    settings: QueueSettings,
) -> None:
    queue = await _redis_queue_or_skip(settings)
    try:
        for i in range(20):
            await queue.enqueue(WORKERS, {"n": i})

        batches = await asyncio.gather(
            *(queue.claim(WORKERS, f"worker-{i}", limit=4) for i in range(10))
        )
        ids = [m.id for batch in batches for m in batch]
        assert len(ids) == len(set(ids))
        assert len(ids) == 20
    finally:
        await queue.purge(WORKERS)
        await queue.close()


async def test_redis_nack_dead_letters_at_max_attempts(settings: QueueSettings) -> None:
    queue = await _redis_queue_or_skip(settings)
    try:
        await queue.enqueue(WORKERS, {"task": "poison"}, max_attempts=2)

        for _ in range(2):
            claimed = await queue.claim(WORKERS, "worker-1")
            assert len(claimed) == 1
            await queue.nack(claimed[0].id, "boom")

        assert await queue.claim(WORKERS, "worker-1") == []
        dead = await queue.dead_letters(WORKERS)
        assert len(dead) == 1
        assert dead[0].payload == {"task": "poison"}
    finally:
        await queue.purge(WORKERS)
        await queue.close()


async def test_redis_lock_release_verifies_the_holder(settings: QueueSettings) -> None:
    queue = await _redis_queue_or_skip(settings)
    from paa.storage.queue.redis_backend import RedisDistributedLock

    lock = RedisDistributedLock(client=queue.client)
    key = f"entity:{uuid.uuid4().hex[:8]}"
    try:
        assert await lock.acquire(key, "holder-a", 60) is True
        assert await lock.acquire(key, "holder-b", 60) is False
        assert await lock.release(key, "holder-b") is False
        assert await lock.release(key, "holder-a") is True
        assert await lock.acquire(key, "holder-b", 60) is True
    finally:
        await lock.release(key, "holder-b")
        await queue.close()


# ---------------------------------------------------------------------------
# Redis command-order invariants — driver-free regression guards
#
# The message-loss windows the promotion, cancel and ack paths used to carry
# are decided by the *order* the backend issues its commands in, and the order
# only decides anything under a crash between two commands — which a live
# server cannot be made to produce on demand. These tests drive the backend
# against a fake client that answers each command the way the server would and
# records the sequence, so the ordering contract holds without a server in the
# loop (and without the redis extra installed).
# ---------------------------------------------------------------------------


class _RecordingPipeline:
    """The ``MULTI``/``EXEC`` pipeline: commands queue locally, issue together.

    A real transactional pipeline does not send each command when it is
    handed over — it buffers them and sends them as one ``EXEC``. That is
    the property the parking test pins, so the fake models it literally:
    the buffer, not the call order, is what ``execute`` records.
    """

    def __init__(self, client: _RecordingRedisClient) -> None:
        self._client = client
        self._queued: list[str] = []

    def hset(self, key: str, nonce: str, value: str) -> None:
        self._queued.append("hset")

    def zadd(self, key: str, mapping: dict[str, float]) -> None:
        self._queued.append("zadd")

    async def execute(self) -> list[Any]:
        self._client.calls.append("exec:" + ",".join(self._queued))
        return [1] * len(self._queued)


class _RecordingRedisClient:
    """A stand-in for ``redis.asyncio`` that records the commands it is given.

    Only the commands the promotion, cancel, ack, reclaim, park and purge
    paths use are modelled, each answered the way a real server answers it.
    ``calls`` preserves the issue order, which is the thing under test.
    """

    def __init__(self) -> None:
        self.calls: list[str] = []
        #: The body the delayed-side-table hash answers ``hget`` with.
        self.delayed_body: str | None = None
        #: What ``zrem`` returns — the promotion/cancel arbiter's verdict.
        self.zrem_result: int = 1
        #: The PEL rows ``xpending_range`` reports, per stream key.
        self.pending: dict[str, list[dict[str, Any]]] = {}
        #: The stream rows ``xrange`` answers with, keyed by the range's max.
        self.stream_rows: dict[str, list[tuple[str, dict[str, str]]]] = {}
        #: What ``xlen`` answers, per key (streams and dead-letter streams).
        self.xlen_answers: dict[str, int] = {}
        #: What ``zcard`` answers for the delay zset.
        self.zcard_answer: int = 0
        #: The last ``delete``'s keys, in the order the store passed them.
        self.deleted_keys: list[str] = []

    def pipeline(self, transaction: bool = False) -> _RecordingPipeline:
        self.calls.append("pipeline:multi" if transaction else "pipeline")
        return _RecordingPipeline(self)

    async def xgroup_create(self, key: str, group: str, *, id: str, mkstream: bool) -> None:
        self.calls.append("xgroup_create")

    async def xlen(self, key: str) -> int:
        self.calls.append("xlen")
        return self.xlen_answers.get(key, 0)

    async def zcard(self, key: str) -> int:
        self.calls.append("zcard")
        return self.zcard_answer

    async def delete(self, *keys: str) -> int:
        self.calls.append("delete")
        self.deleted_keys = list(keys)
        return len(keys)

    async def zrangebyscore(
        self, key: str, lo: str, hi: Any, **kwargs: Any
    ) -> list[str]:
        self.calls.append("zrangebyscore")
        return ["nonce-1"] if self.delayed_body is not None else []

    async def zrem(self, key: str, nonce: str) -> int:
        self.calls.append("zrem")
        return self.zrem_result

    async def hget(self, key: str, nonce: str) -> str | None:
        self.calls.append("hget")
        return self.delayed_body

    async def hdel(self, key: str, nonce: str) -> int:
        self.calls.append("hdel")
        return 1

    async def xadd(self, key: str, fields: dict[str, str]) -> str:
        self.calls.append("xadd:dead" if key.endswith(":dead") else "xadd")
        return "9-1"

    async def xdel(self, key: str, entry_id: str) -> int:
        self.calls.append("xdel")
        return 1

    async def xack(self, key: str, group: str, entry_id: str) -> int:
        self.calls.append("xack")
        return 1

    async def xpending_range(
        self, key: str, group: str, **kwargs: Any
    ) -> list[dict[str, Any]]:
        self.calls.append("xpending_range")
        return list(self.pending.get(key, []))

    async def xrange(
        self, key: str, min: str = "-", max: str = "+"
    ) -> list[tuple[str, dict[str, str]]]:
        self.calls.append("xrange")
        return list(self.stream_rows.get(max, []))


def _redis_queue_with_client(client: _RecordingRedisClient) -> Any:
    from paa.storage.queue.redis_backend import RedisMessageQueue

    return RedisMessageQueue(settings=QueueSettings(), client=client, namespace="paa:test")


async def test_promotion_republishes_before_it_deletes_the_body() -> None:
    """A crash after the ``zrem`` costs an orphaned body, never the message.

    The promoter used to ``hdel`` the delayed body *before* the ``xadd``, so a
    crash in that window — or a failed ``xadd`` — left the nonce gone from the
    delay zset and the body gone from the hash: the due message lost with no
    redelivery, on the hot path every ``claim`` runs. Republish first, clean
    up second.
    """
    client = _RecordingRedisClient()
    client.delayed_body = dumps({"payload": {"task": "compile"}})
    queue = _redis_queue_with_client(client)

    promoted = await queue._promote_delayed(WORKERS)

    assert promoted == 1
    assert "xadd" in client.calls and "hdel" in client.calls
    assert client.calls.index("xadd") < client.calls.index("hdel"), client.calls


async def test_promotion_of_a_body_nobody_has_republishes_nothing() -> None:
    """A ``zrem`` won for a nonce whose body is already gone publishes nothing.

    The other half of the same window — the body the cancelled-on-the-way-out
    ack deleted — must not crash the promoter or invent an empty message.
    """
    client = _RecordingRedisClient()
    client.delayed_body = None
    queue = _redis_queue_with_client(client)

    promoted = await queue._promote_delayed(WORKERS)

    assert promoted == 0
    assert "xadd" not in client.calls


async def test_acking_a_delayed_message_it_loses_is_a_no_op() -> None:
    """The canceller that loses the ``zrem`` race must not delete the body.

    The promoting consumer wins its own ``zrem`` an instant before the
    canceller's; an unconditional ``hdel`` deleted the body out from under
    the promoter's ``hget``, which skipped the ``xadd`` — the message
    silently lost with no redelivery, violating at-least-once. Losing the
    race must be a no-op, not damage.
    """
    client = _RecordingRedisClient()
    client.zrem_result = 0
    queue = _redis_queue_with_client(client)

    cancelled = await queue.ack(f"{WORKERS.value}#delayed:nonce-1")

    assert cancelled is False
    assert "hdel" not in client.calls


async def test_acking_a_delayed_message_it_wins_removes_the_body() -> None:
    """The winning canceller still cleans the body up — the guard is not a ban."""
    client = _RecordingRedisClient()
    client.zrem_result = 1
    queue = _redis_queue_with_client(client)

    cancelled = await queue.ack(f"{WORKERS.value}#delayed:nonce-1")

    assert cancelled is True
    assert client.calls[-1] == "hdel"


async def test_ack_retires_the_stream_entry_before_clearing_the_pend() -> None:
    """``XDEL`` before ``XACK``: the crash window leaves a tombstone, not a leak.

    The pair is not atomic, so the order decides what a crash between them
    costs. ``XACK`` first stranded the entry in the stream itself — out of the
    PEL, so neither ``XREADGROUP`` nor ``XAUTOCLAIM`` ever reached it again,
    while ``depth()`` kept counting it until enough leaked entries shed the
    runtime's load for work that would never happen.
    """
    client = _RecordingRedisClient()
    queue = _redis_queue_with_client(client)

    assert await queue.ack(f"{WORKERS.value}#1-1") is True

    assert client.calls == ["xdel", "xack"], client.calls


async def test_nack_dead_letter_retires_the_entry_before_clearing_the_pend(
) -> None:
    """The dead-letter path retires the failed entry the same way ``ack`` does."""
    client = _RecordingRedisClient()
    client.stream_rows["1-1"] = [
        (
            "1-1",
            {
                "d": dumps(
                    {
                        "payload": {"task": "compile"},
                        "attempts": 3,
                        "max_attempts": 3,
                        "enqueued_at": to_iso(utc_now()),
                        "visible_after": to_iso(utc_now()),
                    }
                )
            },
        )
    ]
    queue = _redis_queue_with_client(client)

    message = await queue.nack(f"{WORKERS.value}#1-1", "boom")

    assert message is not None
    order = client.calls
    assert order.index("xadd:dead") < order.index("xdel") < order.index("xack"), order


async def test_reclaim_expired_counts_only_the_entries_it_moved() -> None:
    """``reclaim_expired`` returns *how many moved*, not how many it looked at.

    An entry below the attempt ceiling is left to ``XAUTOCLAIM`` with no state
    change here; counting it reported work that never happened — a sweep over
    ten stale-but-not-exhausted entries returned ten while moving zero. Only
    the dead-lettered entry counts, the way the SQLite backend counts only the
    rows it revived or buried.
    """
    client = _RecordingRedisClient()
    stale_key = f"paa:test:{WORKERS.value}"
    client.pending[stale_key] = [
        {"message_id": "1-1", "times_delivered": 1},  # below the ceiling: untouched
        {"message_id": "2-2", "times_delivered": 3},  # at the ceiling: dead-lettered
    ]
    client.stream_rows["2-2"] = [
        ("2-2", {"d": dumps({"payload": {"task": "compile"}, "attempts": 2})})
    ]
    queue = _redis_queue_with_client(client)

    moved = await queue.reclaim_expired()

    assert moved == 1
    assert client.calls.count("xdel") == 1
    assert client.calls.count("xack") == 1
    assert "xadd:dead" in client.calls


async def test_a_delayed_enqueue_parks_the_body_and_the_score_in_one_transaction() -> None:
    """The body hash and the delay zset score are one MULTI/EXEC, never two writes.

    Issued as two separate round trips, a crash or a failed ``zadd`` after a
    successful ``hset`` leaves a body in the hash with no zset score:
    ``_promote_delayed`` can never select it, ``ack`` cannot find its nonce
    (the caller never got a handle back), and nothing scans the hash — the
    entry would leak until a full purge of the stream.
    """
    client = _RecordingRedisClient()
    queue = _redis_queue_with_client(client)

    message = await queue.enqueue(WORKERS, {"task": "compile"}, delay_seconds=5)

    assert message.id.startswith(f"{WORKERS.value}#delayed:"), "the handle is a parked one"
    execs = [c for c in client.calls if c.startswith("exec:")]
    assert execs == ["exec:hset,zadd"], client.calls
    assert "pipeline:multi" in client.calls, "the pipeline must be transactional"


async def test_purge_counts_the_dead_letters_and_clears_every_side_table() -> None:
    """The purge's count includes the dead letters its delete removes.

    ``depth()`` deliberately excludes the dead-letter stream, but the delete
    removes it too — so the count adds the dead letters explicitly or every
    dead letter present under-reports the purge. The depth-to-delete pair is
    deliberately *not* atomic (documented): the count is best-effort, and a
    message enqueued between the two calls is deleted but not counted.
    """
    client = _RecordingRedisClient()
    queue = _redis_queue_with_client(client)
    client.xlen_answers = {
        queue._keys.stream(WORKERS): 2,
        queue._keys.dead(WORKERS): 3,
    }
    client.zcard_answer = 1

    removed = await queue.purge(WORKERS)

    assert removed == 6, "live (2) + delayed (1) + dead (3)"
    assert client.deleted_keys == [
        queue._keys.stream(WORKERS),
        queue._keys.delayed(WORKERS),
        queue._keys.delayed_body(WORKERS),
        queue._keys.dead(WORKERS),
    ], "every side table the delay scheme owns is swept"


def test_the_package_exports_the_backpressure_verdict() -> None:
    """``Verdict`` is part of the package's public surface, not just the module's.

    ``BackpressureController.plan`` returns a ``Verdict``, and a caller
    importing the package — the way the docstring's example imports it —
    gets the type the plan hands back, not a type it has to go digging for
    in a private-ish submodule.
    """
    import paa.storage.queue as queue_package

    assert "Verdict" in queue_package.__all__

    controller = queue_package.BackpressureController()
    plan = controller.plan(WORKERS, 0, ComplexityModality.STANDARD)
    assert type(plan) is queue_package.Verdict


async def test_an_explicit_zero_max_attempts_is_refused_not_defaulted(
    queue: SqliteMessageQueue,
) -> None:
    """``None`` means default; an explicit 0 is a caller mistake, refused loudly.

    ``max_attempts or default`` would map an out-of-contract 0 onto a
    plausible-looking 3 — a caller mistake silently converted into
    normal-looking behaviour. Passing it through lets ``QueueMessage``'s own
    validation refuse it at the enqueue call site, where the mistake is
    visible.
    """
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        await queue.enqueue(WORKERS, {"task": "compile"}, max_attempts=0)


async def test_the_visibility_deadline_is_measured_after_the_lock(
    queue: SqliteMessageQueue, db: Database
) -> None:
    """A ``now`` sampled before the transaction lock would shorten every window.

    ``Database.transaction`` can wait on the process-wide asyncio lock; a
    deadline anchored to a pre-lock timestamp could already be in the past
    when the message is handed over, so ``reclaim_expired`` would immediately
    requeue in-flight work. The claim samples ``now`` after the lock is held,
    so the winner's visibility window is the full caller-chosen length.
    """
    await queue.enqueue(WORKERS, {"task": "compile"})

    lock_started = asyncio.Event()

    async def _hold_the_write_lock() -> None:
        async with db._write_lock:
            lock_started.set()
            await asyncio.sleep(0.3)

    holder = asyncio.create_task(_hold_the_write_lock())
    try:
        await lock_started.wait()
        t0 = utc_now()
        claimed = await queue.claim(WORKERS, "worker-1", visibility_timeout=2)
    finally:
        await holder

    assert len(claimed) == 1
    window = claimed[0].visible_after - t0
    # Pre-lock sampling anchors the deadline to t0 (window == 2s); post-lock
    # sampling adds the ~0.3s the lock was held. The margin is wide enough
    # to be clock-noise-proof and tight enough to separate the two.
    assert window >= timedelta(seconds=2, milliseconds=200), (
        f"the visibility window was shortened by the lock wait: {window}"
    )


async def test_live_correlation_partial_unique_index_rejects_duplicates(
    queue: SqliteMessageQueue,
) -> None:
    """``uq_queue_live_correlation`` enforces one live row per (stream, cid)."""
    cid = uuid.uuid4()
    first = await queue.enqueue(WORKERS, {"attempt": 1}, correlation_id=cid)
    with pytest.raises(UniqueViolation):
        await queue.enqueue(WORKERS, {"attempt": 2}, correlation_id=cid)

    # Still rejected when the live row moves from ready -> claimed.
    claimed = await queue.claim(WORKERS, "worker-1", limit=1)
    assert [m.id for m in claimed] == [first.id]
    with pytest.raises(UniqueViolation):
        await queue.enqueue(WORKERS, {"attempt": 3}, correlation_id=cid)


async def test_requeue_if_absent_allows_re_enqueue_after_done_or_dead(
    queue: SqliteMessageQueue,
) -> None:
    """Terminal rows (``done`` / ``dead``) do not block a fresh requeue."""
    cid_done = uuid.uuid4()
    first = await queue.requeue_if_absent(WORKERS, {"n": 1}, correlation_id=cid_done)
    assert first is not None
    assert await queue.requeue_if_absent(WORKERS, {"n": 2}, correlation_id=cid_done) is None
    assert await queue.ack(first.id) is True

    requeued_done = await queue.requeue_if_absent(WORKERS, {"n": 3}, correlation_id=cid_done)
    assert requeued_done is not None
    assert requeued_done.id != first.id

    cid_dead = uuid.uuid4()
    doomed = await queue.requeue_if_absent(
        WORKERS, {"n": 1}, correlation_id=cid_dead, max_attempts=1
    )
    assert doomed is not None
    assert await queue.nack(doomed.id, "fatal") is not None

    requeued_dead = await queue.requeue_if_absent(WORKERS, {"n": 2}, correlation_id=cid_dead)
    assert requeued_dead is not None
    assert requeued_dead.id != doomed.id


@pytest.mark.parametrize(
    "message, substrate",
    [
        # The shapes the two substrates translate, as translated: PostgreSQL
        # names the constraint, SQLite names the indexed columns.
        pytest.param(
            "constraint violated: duplicate key value violates unique constraint "
            '"uq_queue_live_correlation"\n'
            "DETAIL: Key (stream, correlation_id)=(workers:alloc, x) already exists.",
            "postgres",
            id="postgres-constraint-name",
        ),
        pytest.param(
            "constraint violated: UNIQUE constraint failed: "
            "queue_messages.stream, queue_messages.correlation_id",
            "sqlite",
            id="sqlite-indexed-columns",
        ),
    ],
)
async def test_requeue_if_absent_suppresses_unique_violation_race(
    queue: SqliteMessageQueue,
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    message: str,
    substrate: str,
) -> None:
    """A live-row ``UniqueViolation`` on insert (the Postgres race) returns ``None``."""
    cid = uuid.uuid4()
    orig_tx = db.transaction

    class _RaceConn:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def execute(self, sql: str, params: tuple[object, ...] = ()) -> Any:
            if "INSERT INTO queue_messages" in sql:
                raise UniqueViolation(message, substrate=substrate)
            return self._inner.execute(sql, params)

    @asynccontextmanager
    async def _racing_tx():
        async with orig_tx() as conn:
            yield _RaceConn(conn)

    monkeypatch.setattr(db, "transaction", _racing_tx)
    result = await queue.requeue_if_absent(WORKERS, {"n": 1}, correlation_id=cid)
    assert result is None


async def test_requeue_if_absent_reraises_unrelated_unique_violation(
    queue: SqliteMessageQueue, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unrelated ``UniqueViolation`` (e.g. PK collision) is NOT swallowed."""
    cid = uuid.uuid4()
    orig_tx = db.transaction

    class _PkCollisionConn:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def execute(self, sql: str, params: tuple[object, ...] = ()) -> Any:
            if "INSERT INTO queue_messages" in sql:
                raise UniqueViolation(
                    "UNIQUE constraint failed: queue_messages.id",
                    substrate="sqlite",
                )
            return self._inner.execute(sql, params)

    @asynccontextmanager
    async def _colliding_tx():
        async with orig_tx() as conn:
            yield _PkCollisionConn(conn)

    monkeypatch.setattr(db, "transaction", _colliding_tx)
    with pytest.raises(UniqueViolation, match=r"queue_messages\.id"):
        await queue.requeue_if_absent(WORKERS, {"n": 1}, correlation_id=cid)


async def test_null_correlation_notifications_coexist_with_live_row(
    queue: SqliteMessageQueue,
) -> None:
    """Notifications with ``correlation_id=None`` never collide with live rows."""
    cid = uuid.uuid4()
    live = await queue.enqueue(
        StreamName.ORCHESTRATOR_CORE,
        {"kind": "goal"},
        correlation_id=cid,
    )
    notify = await queue.enqueue(
        StreamName.ORCHESTRATOR_CORE,
        {"kind": "attention_allocation", "correlation_id": str(cid)},
        correlation_id=None,
    )
    assert notify.id != live.id
    notify_two = await queue.enqueue(
        StreamName.ORCHESTRATOR_CORE,
        {"kind": "attention_allocation", "correlation_id": str(cid)},
        correlation_id=None,
    )
    assert notify_two.id != notify.id


# ---------------------------------------------------------------------------
# Guarded nack / reclaim_expired — Issue #345
# ---------------------------------------------------------------------------


def test_nack_and_reclaim_sql_guard_on_status() -> None:
    """Every mutating queue transition must carry an explicit status predicate."""
    from paa.storage.queue.sqlite_backend import (
        _NACK_SQL,
        _RECLAIM_TO_DEAD_SQL,
        _RECLAIM_TO_READY_SQL,
    )

    assert "AND status IN ('ready', 'claimed')" in _NACK_SQL
    assert "AND attempts = ?" in _NACK_SQL
    assert "AND status = 'claimed'" in _RECLAIM_TO_READY_SQL
    assert "AND attempts = ?" in _RECLAIM_TO_READY_SQL
    assert "AND visible_after <= ?" in _RECLAIM_TO_READY_SQL
    assert "AND status = 'claimed'" in _RECLAIM_TO_DEAD_SQL
    assert "AND attempts = ?" in _RECLAIM_TO_DEAD_SQL
    assert "AND visible_after <= ?" in _RECLAIM_TO_DEAD_SQL


class _InterleavingConnection:
    """Proxy connection that runs a hook right after the first SELECT completes."""

    def __init__(self, real_conn: Any, on_after_select: Any) -> None:
        self._conn = real_conn
        self._on_after_select = on_after_select
        self._fired = False

    def execute(self, sql: str, params: Any = ()) -> Any:
        is_select = sql.lstrip().upper().startswith("SELECT")
        real_ctx = self._conn.execute(sql, params)
        if not is_select or self._fired:
            return real_ctx

        self._fired = True

        @asynccontextmanager
        async def _intercept() -> AsyncIterator[Any]:
            async with real_ctx as cur:
                yield cur
            await self._on_after_select(self._conn)

        return _intercept()


class _InterleavingBackend:
    """Simulates a concurrent commit between SELECT and UPDATE.

    Its ``transaction`` is patched over the Database's (the queue is built with
    the real ``db``), so the real one is bound at construction — before the
    patch — and the wrapper never recurses into itself.
    """

    def __init__(self, db: Database, on_after_select: Any) -> None:
        self._transaction = db.transaction
        self._on_after_select = on_after_select

    def transaction(self) -> Any:
        @asynccontextmanager
        async def _tx() -> AsyncIterator[_InterleavingConnection]:
            async with self._transaction() as conn:
                yield _InterleavingConnection(conn, self._on_after_select)

        return _tx()


@pytest.mark.parametrize("winner_status", ["done", "dead"])
async def test_nack_loses_race_when_row_moved_to_terminal_status(
    db: Database, settings: QueueSettings, winner_status: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A nack whose UPDATE sees 0 rows must return None without resurrecting the row."""
    queue = SqliteMessageQueue(db, settings)
    msg = await queue.enqueue(WORKERS, {"task": "race"}, max_attempts=3)
    await queue.claim(WORKERS, "worker-1")

    async def _concurrent_transition(conn: Any) -> None:
        await conn.execute(
            "UPDATE queue_messages SET status = ?, completed_at = ? WHERE id = ?",
            (winner_status, to_iso(utc_now()), msg.id),
        )

    monkeypatch.setattr(
        db, "transaction", _InterleavingBackend(db, _concurrent_transition).transaction
    )
    racing_queue = SqliteMessageQueue(db, settings)
    result = await racing_queue.nack(msg.id, RuntimeError("late failure"))
    assert result is None

    row = await db.fetch_one(
        "SELECT status, attempts, last_error FROM queue_messages WHERE id = ?", (msg.id,)
    )
    assert row is not None
    assert row["status"] == winner_status
    assert int(row["attempts"]) == 0
    assert row["last_error"] is None


@pytest.mark.parametrize("winner_status", ["done", "dead"])
@pytest.mark.parametrize("max_attempts", [1, 3])
async def test_reclaim_expired_skips_row_moved_to_terminal_status(
    db: Database, settings: QueueSettings, winner_status: str, max_attempts: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """reclaim_expired must not overwrite or count a row already moved to done/dead."""
    from structlog.testing import capture_logs

    queue = SqliteMessageQueue(db, settings)
    msg = await queue.enqueue(WORKERS, {"task": "race"}, max_attempts=max_attempts)
    await queue.claim(WORKERS, "worker-1", visibility_timeout=0.05)
    await asyncio.sleep(0.1)

    async def _concurrent_transition(conn: Any) -> None:
        await conn.execute(
            "UPDATE queue_messages SET status = ?, completed_at = ? WHERE id = ?",
            (winner_status, to_iso(utc_now()), msg.id),
        )

    monkeypatch.setattr(
        db, "transaction", _InterleavingBackend(db, _concurrent_transition).transaction
    )
    racing_queue = SqliteMessageQueue(db, settings)
    with capture_logs() as logs:
        reclaimed = await racing_queue.reclaim_expired()
    assert reclaimed == 0
    assert not any(entry.get("event") == "queue.reclaimed_expired" for entry in logs)

    row = await db.fetch_one(
        "SELECT status, attempts, last_error FROM queue_messages WHERE id = ?", (msg.id,)
    )
    assert row is not None
    assert row["status"] == winner_status
    assert int(row["attempts"]) == 0
    assert row["last_error"] is None


async def test_nack_loses_race_when_attempts_already_incremented(
    db: Database, settings: QueueSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent nack must not overwrite a winner's incremented attempts count."""
    queue = SqliteMessageQueue(db, settings)
    msg = await queue.enqueue(WORKERS, {"task": "race"}, max_attempts=3)
    await queue.claim(WORKERS, "worker-1")

    async def _concurrent_nack(conn: Any) -> None:
        await conn.execute(
            "UPDATE queue_messages SET attempts = 1, last_error = 'first failure' WHERE id = ?",
            (msg.id,),
        )

    monkeypatch.setattr(
        db, "transaction", _InterleavingBackend(db, _concurrent_nack).transaction
    )
    racing_queue = SqliteMessageQueue(db, settings)
    result = await racing_queue.nack(msg.id, RuntimeError("stale failure"))
    assert result is None

    row = await db.fetch_one(
        "SELECT status, attempts, last_error FROM queue_messages WHERE id = ?", (msg.id,)
    )
    assert row is not None
    assert row["status"] == "claimed"
    assert int(row["attempts"]) == 1
    assert row["last_error"] == "first failure"


async def test_reclaim_expired_skips_row_reclaimed_and_reclaimed_by_another_worker(
    db: Database, settings: QueueSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A row reclaimed and re-claimed before our UPDATE must not be overwritten."""
    from structlog.testing import capture_logs

    queue = SqliteMessageQueue(db, settings)
    msg = await queue.enqueue(WORKERS, {"task": "race"}, max_attempts=3)
    await queue.claim(WORKERS, "worker-1", visibility_timeout=0.05)
    await asyncio.sleep(0.1)

    new_deadline = to_iso(utc_now() + timedelta(seconds=300))

    async def _concurrent_reclaim_and_claim(conn: Any) -> None:
        await conn.execute(
            "UPDATE queue_messages SET attempts = 1, claimed_by = 'worker-2', "
            "visible_after = ? WHERE id = ?",
            (new_deadline, msg.id),
        )

    monkeypatch.setattr(
        db, "transaction", _InterleavingBackend(db, _concurrent_reclaim_and_claim).transaction
    )
    racing_queue = SqliteMessageQueue(db, settings)
    with capture_logs() as logs:
        reclaimed = await racing_queue.reclaim_expired()
    assert reclaimed == 0
    assert not any(entry.get("event") == "queue.reclaimed_expired" for entry in logs)

    row = await db.fetch_one(
        "SELECT status, attempts, claimed_by, visible_after FROM queue_messages WHERE id = ?",
        (msg.id,),
    )
    assert row is not None
    assert row["status"] == "claimed"
    assert int(row["attempts"]) == 1
    assert row["claimed_by"] == "worker-2"
    assert row["visible_after"] == new_deadline


async def test_reclaim_expired_counts_only_rows_it_actually_updated(
    db: Database, settings: QueueSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When one expired row loses the race and another is still claimed, return 1."""
    queue = SqliteMessageQueue(db, settings)
    loser_msg = await queue.enqueue(WORKERS, {"task": "acked-during-sweep"}, max_attempts=3)
    winner_msg = await queue.enqueue(WORKERS, {"task": "still-expired"}, max_attempts=3)
    await queue.claim(WORKERS, "worker-1", limit=2, visibility_timeout=0.05)
    await asyncio.sleep(0.1)

    async def _concurrent_ack(conn: Any) -> None:
        await conn.execute(
            "UPDATE queue_messages SET status = 'done', completed_at = ? WHERE id = ?",
            (to_iso(utc_now()), loser_msg.id),
        )

    monkeypatch.setattr(
        db, "transaction", _InterleavingBackend(db, _concurrent_ack).transaction
    )
    racing_queue = SqliteMessageQueue(db, settings)
    reclaimed = await racing_queue.reclaim_expired()
    assert reclaimed == 1

    loser_row = await db.fetch_one(
        "SELECT status, attempts FROM queue_messages WHERE id = ?", (loser_msg.id,)
    )
    winner_row = await db.fetch_one(
        "SELECT status, attempts FROM queue_messages WHERE id = ?", (winner_msg.id,)
    )
    assert loser_row is not None
    assert loser_row["status"] == "done"
    assert int(loser_row["attempts"]) == 0
    assert winner_row is not None
    assert winner_row["status"] == "ready"
    assert int(winner_row["attempts"]) == 1

