"""The recovery requeue's queue-layer wiring (T-311: R-W3-001 + TREV R-W3-004).

Two wave-3 review findings pin here:

* **R-W3-001 (REV-01's MAJOR)** — ``_requeue`` must call the queue layer's
  ``requeue_if_absent`` (T-306's primitive, both backends), not the engine's
  own sqlite-substrate probe: the probe answered "no live message" for every
  non-sqlite requeuer, so on the redis topology every fresh boot re-enqueued
  every open lineage (the sequential double-enqueue, fault class 6c). The
  redis leg drives the recording fake client in the shipped test tradition:
  what is under test is the commands the engine's requeue provokes, which a
  live server cannot be made to produce deterministically.
* **R-W3-004 (TREV-02's MEDIUM)** — the lease is refreshed only *between*
  lineages, so one slow lineage can outlive the TTL and a second engine can
  take the lease over mid-sweep. The composition below pins that inside that
  takeover window the D2 live-message dedupe — the queue layer's
  ``requeue_if_absent`` — is the backstop: the lineage the first engine
  already requeued keeps exactly one live message, and the parked engine
  stops honestly on its next refresh.

Deterministic by construction: the interleaving is driven by an injected
park inside the requeuer (asyncio events), never by sleeps.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from paa.config import QueueSettings
from paa.core.types import EventType, new_correlation_id, new_session_id
from paa.ledger.events import LedgerEvent
from paa.ledger.recovery import RecoveryEngine
from paa.ledger.store import LedgerStore
from paa.storage.queue.redis_backend import RedisMessageQueue
from paa.storage.queue.sqlite_backend import SqliteMessageQueue
from paa.storage.relational.database import Database, to_iso, utc_now
from tests.storage.test_queue_retention import _RecordingRedisClient

SWEEP_LOCK_KEY = "lock:sweep:boot"


async def start_task(ledger: LedgerStore) -> uuid.UUID:
    """One mid-execution lineage — exactly where a double-drive hurts."""
    cid = new_correlation_id()
    sid = new_session_id()
    for etype, payload in [
        (EventType.TASK_REQUESTED, {"request": {"goal": "refactor"}}),
        (EventType.CONTEXT_HYDRATED, {"context_packet": {"density": 0.9}}),
        (EventType.PLAN_COMPILED, {"execution_steps": [{"id": 0}, {"id": 1}]}),
        (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
        (EventType.EXECUTION_STARTED, {"step_index": 0}),
    ]:
        await ledger.append(LedgerEvent.create(cid, etype, session_id=sid, payload=payload))
    return cid


async def live_message_count(db: Database, correlation_id: str) -> int:
    value = await db.fetch_value(
        "SELECT COUNT(*) FROM queue_messages "
        "WHERE stream = 'orchestrator:core' AND correlation_id = ? "
        "AND status IN ('ready', 'claimed')",
        (correlation_id,),
    )
    return int(value or 0)


def engine(ledger: LedgerStore, db: Database, requeuer: Any = None) -> RecoveryEngine:
    return RecoveryEngine(ledger, db, requeuer=requeuer)


class TestRedisResweepDedupe:
    """R-W3-001's fail-first: the redis topology's re-sweep, at the engine."""

    async def test_a_resweep_on_the_redis_topology_does_not_enqueue_a_second_copy(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """Before the wiring, the engine's probe consulted ``queue_messages``
        and a redis requeuer never answered it — every fresh boot of every
        process re-enqueued every open lineage into the stream. After the
        rewire the queue layer's own scan answers, so a second boot is a
        no-op on the stream it is already driving."""
        await start_task(ledger)
        client = _RecordingRedisClient()
        queue = RedisMessageQueue(
            settings=QueueSettings(), client=client, namespace="paa:test"
        )

        await engine(ledger, db, requeuer=queue).boot_sweep()
        stream_key = "xadd:paa:test:orchestrator:core"
        assert client.calls.count(stream_key) == 1

        # A second boot (new process, same home and stream): the lineage's
        # entry is still present (nothing acked it), so the requeue must be
        # suppressed at the queue layer, not re-published.
        await engine(ledger, db, requeuer=queue).boot_sweep()
        assert client.calls.count(stream_key) == 1


class TestWiringContract:
    """The rewire's own seams: capability resolution and the suppressed form."""

    async def test_a_requeuer_with_the_guarded_method_gets_only_that_call(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The capability is resolved structurally: a requeuer that has
        ``requeue_if_absent`` never sees a raw ``enqueue`` from recovery —
        the queue layer owns the dedupe decision, the engine does not
        second-guess it with a substrate probe of its own."""

        class GuardedRequeuer:
            def __init__(self) -> None:
                self.guarded_calls: list[dict] = []
                self.raw_calls: list[dict] = []

            async def enqueue(self, stream: Any, payload: dict, **kwargs: Any) -> Any:
                self.raw_calls.append({"stream": stream, "payload": payload, **kwargs})
                return payload

            async def requeue_if_absent(
                self, stream: Any, payload: dict, **kwargs: Any
            ) -> Any:
                self.guarded_calls.append({"stream": stream, "payload": payload, **kwargs})
                return None  # suppressed: a live message already drives it

        await start_task(ledger)
        guarded = GuardedRequeuer()

        await engine(ledger, db, requeuer=guarded).boot_sweep()

        assert len(guarded.guarded_calls) == 1
        assert guarded.raw_calls == [], "the engine must not enqueue around the guard"
        assert guarded.guarded_calls[0]["payload"]["recovered"] is True

    async def test_the_sqlite_topology_still_dedupes_through_the_queue_layer(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The rewire must not regress the sqlite leg T-302 pinned: two
        boots over the real queue leave exactly one live message — now via
        ``requeue_if_absent`` on the shared substrate rather than the
        engine's own SQL probe."""
        cid = await start_task(ledger)
        queue = SqliteMessageQueue(db)

        await engine(ledger, db, requeuer=queue).boot_sweep()
        assert await live_message_count(db, str(cid)) == 1

        await engine(ledger, db, requeuer=queue).boot_sweep()
        assert await live_message_count(db, str(cid)) == 1


class TakeoverRequeuer:
    """Wraps the real sqlite queue; the first requeue lapses the lease row,
    then parks until released — the deterministic takeover window.

    The requeue itself is the *real* one (a live ``queue_messages`` row
    lands), so the second engine's own dedupe has a real live message to
    find; the park freezes the first engine mid-lineage with its lease
    already lapsed, exactly the shape TREV-02 sketched for R-W3-004.
    """

    def __init__(self, queue: SqliteMessageQueue, db: Database, release: asyncio.Event) -> None:
        self._queue = queue
        self._db = db
        self._release = release
        self.parked = asyncio.Event()

    async def requeue_if_absent(self, stream: Any, payload: dict, **kwargs: Any) -> Any:
        message = await self._queue.requeue_if_absent(stream, payload, **kwargs)
        past = to_iso(utc_now().replace(microsecond=0))
        await self._db.execute(
            "UPDATE queue_locks SET expires_at = ? WHERE lock_key = ?",
            (past, SWEEP_LOCK_KEY),
        )
        if not self.parked.is_set():
            self.parked.set()
            await self._release.wait()
        return message

    async def enqueue(self, stream: Any, payload: dict, **kwargs: Any) -> Any:
        return await self._queue.enqueue(stream, payload, **kwargs)


class TestLeaseTakeoverMidLineage:
    """TREV-02's R-W3-004: lapse-then-takeover while the first sweep lives."""

    async def test_a_lease_takeover_mid_lineage_still_yields_one_live_message(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The lease refreshes only between lineages, so a lineage slow
        enough to outlive the TTL hands the lease to a second engine mid-
        sweep. What must hold in that window is the D2 dedupe: the lineage
        the parked engine already requeued keeps exactly one live message
        (the taker's requeue is suppressed), the taker finishes the rest,
        and the parked engine — released into a lease it no longer owns —
        stops honestly rather than re-driving anything."""
        first_cid = await start_task(ledger)
        second_cid = await start_task(ledger)
        queue = SqliteMessageQueue(db)
        release = asyncio.Event()
        takeover = TakeoverRequeuer(queue, db, release)
        engine_a = engine(ledger, db, requeuer=takeover)
        engine_b = engine(ledger, db, requeuer=queue)

        parked_sweep = asyncio.create_task(engine_a.boot_sweep())
        await asyncio.wait_for(takeover.parked.wait(), timeout=10)
        # Engine A is mid-lineage with its lease already lapsed; engine B
        # takes the lease over (lazy expiry) and runs to completion.
        report_b = await engine_b.boot_sweep()

        assert report_b.skipped_reason is None, "the lapsed lease must be takeable"
        assert report_b.lease_lost is False
        assert report_b.scanned == 2, "the taker owes the full scan"

        release.set()
        report_a = await parked_sweep

        assert report_a.lease_lost is True, "the parked engine must stop honestly"
        assert report_a.scanned == 1, "and state only the lineage it really swept"

        # The composition's whole point: exactly one live message per lineage.
        assert await live_message_count(db, str(first_cid)) == 1
        assert await live_message_count(db, str(second_cid)) == 1
