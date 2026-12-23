"""Fault class 6 (spec §6.3): concurrent recovery sweeps must be single-flight.

INV-08 named the hazard: every ``Runtime.build()`` runs the boot sweep, so a
``paa serve`` daemon plus any CLI command on the same home is *two* sweeps over
the same ledger — and the re-queue had no queue-side dedupe, so the same task
lineage was enqueued twice and driven twice. These tests pin both legs of the
fix: the cross-process lease that makes the sweep single-flight, and the
requeue dedupe that makes a re-queue of an already-queued lineage a no-op.

Deterministic by construction: every interleaving here is either driven by
SQL row state (an expired lease row) or by an injected hook — no sleeps.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import structlog.testing

from paa.core.types import EventType, new_correlation_id, new_session_id
from paa.ledger.events import LedgerEvent
from paa.ledger.recovery import RecoveryEngine, RecoveryOutcome
from paa.ledger.store import LedgerStore
from paa.storage.queue.sqlite_backend import SqliteDistributedLock, SqliteMessageQueue
from paa.storage.relational.database import Database, to_iso, utc_now
from tests.conftest import RecordingRequeuer

SWEEP_LOCK_KEY = "lock:sweep:boot"


def engine(
    ledger: LedgerStore,
    db: Database,
    requeuer: Any = None,
    **kw: Any,
) -> RecoveryEngine:
    return RecoveryEngine(ledger, db, requeuer=requeuer, **kw)


async def start_task(ledger: LedgerStore) -> tuple[Any, Any]:
    """One mid-execution lineage — exactly where a double-drive hurts."""
    cid = new_correlation_id()
    sid = new_session_id()
    for etype, pl in [
        (EventType.TASK_REQUESTED, {"request": {"goal": "refactor"}}),
        (EventType.CONTEXT_HYDRATED, {"context_packet": {"density": 0.9}}),
        (EventType.PLAN_COMPILED, {"execution_steps": [{"id": 0}, {"id": 1}]}),
        (EventType.POLICY_CLEARED, {"decision": "STATUS_APPROVED"}),
        (EventType.EXECUTION_STARTED, {"step_index": 0}),
    ]:
        await ledger.append(LedgerEvent.create(cid, etype, session_id=sid, payload=pl))
    return cid, sid


async def live_message_count(db: Database, correlation_id: str) -> int:
    value = await db.fetch_value(
        "SELECT COUNT(*) FROM queue_messages "
        "WHERE stream = 'orchestrator:core' AND correlation_id = ? "
        "AND status IN ('ready', 'claimed')",
        (correlation_id,),
    )
    return int(value or 0)


class LeaseExpiringRequeuer:
    """Records enqueues and lapses the sweep lease row on the first one.

    Simulates a sweep slow enough (or a clock coarse enough) that the lease's
    TTL passes mid-sweep: the *next* lineage's refresh then fails and the
    sweep must stop honestly instead of continuing without exclusivity.
    """

    def __init__(self, db: Database) -> None:
        self._db = db
        self.calls: list[dict] = []

    async def enqueue(self, stream: Any, payload: dict[str, Any], **kwargs: Any) -> Any:
        self.calls.append({"stream": stream, "payload": payload, **kwargs})
        past = to_iso(utc_now().replace(microsecond=0))
        await self._db.execute(
            "UPDATE queue_locks SET expires_at = ? WHERE lock_key = ?",
            (past, SWEEP_LOCK_KEY),
        )
        return payload


class RecordingLease:
    """Wraps the sweep lease, recording its calls in order.

    The pins in this file that need a *failure* to be observable drive SQL
    row state; ordering pins need the order of the lease's own calls, which
    SQL cannot show — an injected hook, per the file's determinism rule.
    """

    def __init__(self, inner: SqliteDistributedLock) -> None:
        self._inner = inner
        self.events: list[str] = []

    async def acquire(self, key: str, holder: str, ttl: float) -> bool:
        won = await self._inner.acquire(key, holder, ttl)
        self.events.append(f"acquire:{won}")
        return won

    async def release(self, key: str, holder: str) -> bool:
        released = await self._inner.release(key, holder)
        self.events.append(f"release:{released}")
        return released

    async def refresh(self, key: str, holder: str, ttl: float) -> bool:
        won = await self._inner.refresh(key, holder, ttl)
        self.events.append(f"refresh:{won}")
        return won


class TestSingleFlight:
    async def test_the_lease_is_refreshed_before_the_first_page_fetch(
        self,
        ledger: LedgerStore,
        db: Database,
        requeuer: RecordingRequeuer,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The chain-verification phase sits inside a refresh window too.

        The lease used to be first refreshed at lineage 0 of page 1, so the
        acquire's single TTL window had to cover ``verify_all_chains`` *and*
        the first page fetch: a home whose chain verification ate the
        window aborted every boot's sweep at that first refresh, recovering
        nothing, forever. The refresh at the phase boundary — after chain
        verification, before the first page fetch — restores the invariant
        the sweep's own docstring states: the TTL bounds a crash *between*
        work units, never one slow unit.
        """
        await start_task(ledger)
        eng = engine(ledger, db, requeuer=requeuer)
        inner = eng._lease
        assert isinstance(inner, SqliteDistributedLock)
        lease = RecordingLease(inner)
        eng._lease = lease

        real_pages = ledger.open_correlations

        async def recording_pages(*args: Any, **kwargs: Any) -> list[Any]:
            lease.events.append("page")
            return await real_pages(*args, **kwargs)

        monkeypatch.setattr(ledger, "open_correlations", recording_pages)

        report = await eng.boot_sweep()

        assert report.scanned == 1
        assert report.lease_lost is False
        assert lease.events[:3] == ["acquire:True", "refresh:True", "page"], lease.events

    async def test_two_concurrent_sweeps_drive_the_task_exactly_once(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """The fail-first for class 6.

        Before the lease: both sweeps scan the lineage and both re-queue it
        (two queue messages, one task, driven twice). After: exactly one
        sweep runs, the other *visibly* defers, and the requeuer records
        exactly one enqueue.
        """
        await start_task(ledger)

        first = engine(ledger, db, requeuer=requeuer)
        second = engine(ledger, db, requeuer=requeuer)
        report_a, report_b = await asyncio.gather(first.boot_sweep(), second.boot_sweep())

        assert report_a.scanned + report_b.scanned == 1
        assert len(requeuer.calls) == 1, "the same task must not be enqueued twice"
        assert requeuer.calls[0]["payload"]["recovered"] is True

        deferred = [r for r in (report_a, report_b) if r.skipped_reason is not None]
        ran = [r for r in (report_a, report_b) if r.skipped_reason is None]
        assert len(deferred) == 1 and len(ran) == 1
        assert ran[0].count(RecoveryOutcome.RESUMED) == 1
        # The deferred report must *say* it deferred — an empty scan that
        # presents itself as a completed one is a report that lies.
        assert "another live sweep owns the boot lease" in deferred[0].skipped_reason
        assert deferred[0].summary()["skipped_reason"] == deferred[0].skipped_reason

    async def test_a_deferred_boot_names_the_live_holder_and_does_not_wait(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The CLI one-shot against a daemon mid-sweep: visible, prompt, safe.

        The daemon's sweep is simulated by a lease held by a *different*
        holder id (a stand-in for another process) — the boot must return
        immediately (no waiting loop exists to hang on), scan nothing, and
        name who it deferred to.
        """
        daemon_lock = SqliteDistributedLock(db)
        assert await daemon_lock.acquire(SWEEP_LOCK_KEY, "sweep:999:daemon", 60.0)

        with structlog.testing.capture_logs() as logs:
            report = await engine(ledger, db).boot_sweep()

        assert report.scanned == 0
        assert report.recoveries == []
        assert "sweep:999:daemon" in (report.skipped_reason or "")
        assert any(
            event["event"] == "recovery.sweep_deferred" for event in logs
        ), "deferral must be observable, not silent"

        # The daemon finishes; the next boot sweeps normally.
        assert await daemon_lock.release(SWEEP_LOCK_KEY, "sweep:999:daemon")
        await start_task(ledger)
        second = await engine(ledger, db).boot_sweep()
        assert second.scanned == 1
        assert second.skipped_reason is None

    async def test_a_completed_sweep_releases_the_lease(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """Sequential sweeps (the idempotence design rule) still both run.

        A wedged lease would break ``running the sweep twice must produce
        the same end state`` — the second sweep of an idempotent pair must
        not be mistaken for a concurrent one.
        """
        await start_task(ledger)
        eng = engine(ledger, db, requeuer=requeuer)

        first = await eng.boot_sweep()
        row = await db.fetch_one(
            "SELECT holder FROM queue_locks WHERE lock_key = ?", (SWEEP_LOCK_KEY,)
        )
        assert row is None, "a finished sweep must not leave its lease behind"

        second = await eng.boot_sweep()
        assert first.scanned == 1 and second.scanned == 1
        assert second.skipped_reason is None

    async def test_a_crashed_holder_lease_expires_and_the_next_boot_sweeps(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """Lock staleness: a holder that died without releasing cannot wedge
        the sweep forever — the TTL frees the row for the next acquire."""
        await start_task(ledger)
        stale = to_iso(utc_now())
        await db.execute(
            "INSERT INTO queue_locks (lock_key, holder, acquired_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (SWEEP_LOCK_KEY, "sweep:crashed:old", stale, stale),
        )

        report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.scanned == 1
        assert report.skipped_reason is None
        assert report.count(RecoveryOutcome.RESUMED) == 1

    async def test_a_lapsed_lease_stops_the_sweep_honestly(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """The lease lapsed mid-sweep: stop, and count what was really done.

        Two lineages, and a requeuer that lapses the lease row when the
        first lineage re-queues — the second lineage's refresh then fails.
        The sweep must stop (continuing would violate single-flight), report
        ``lease_lost``, and state the scan it *did*, not the scan it
        intended.
        """
        await start_task(ledger)
        await start_task(ledger)
        requeuer = LeaseExpiringRequeuer(db)

        with structlog.testing.capture_logs() as logs:
            report = await engine(ledger, db, requeuer=requeuer).boot_sweep()

        assert report.lease_lost is True
        assert report.scanned == 1, "scanned must reflect the early stop, not the page size"
        assert len(report.recoveries) == 1
        assert len(requeuer.calls) == 1
        assert any(event["event"] == "recovery.sweep_lease_lost" for event in logs)

        # And the next boot (lease free again) sweeps the remainder plus the
        # still-open first lineage — an idempotent re-scan, not a re-drive.
        followup = await engine(ledger, db).boot_sweep()
        assert followup.scanned == 2
        assert followup.lease_lost is False


class TestIdempotentRequeue:
    """The sequential leg: a re-queue of an already-queued lineage is a no-op."""

    async def test_a_resweep_does_not_enqueue_a_second_copy(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """Before the dedupe, every fresh boot of any process re-enqueued
        every open lineage — a task sat in the queue once per boot."""
        cid, _ = await start_task(ledger)
        queue = SqliteMessageQueue(db)
        eng = engine(ledger, db, requeuer=queue)

        await eng.boot_sweep()
        assert await live_message_count(db, str(cid)) == 1

        # A second boot (new process, new engine, same home): the lineage
        # already has a live message, so this sweep must not add another.
        second = engine(ledger, db, requeuer=queue)
        await second.boot_sweep()
        assert await live_message_count(db, str(cid)) == 1

    async def test_a_finished_message_no_longer_blocks_the_requeue(
        self, ledger: LedgerStore, db: Database
    ) -> None:
        """Dedupe is against *live* messages only: a message a worker drove
        to completion (or that dead-lettered) no longer represents the task
        in flight, so a later sweep must be able to requeue the open lineage
        — the ledger stays authoritative, the queue does not."""
        cid, _ = await start_task(ledger)
        queue = SqliteMessageQueue(db)
        eng = engine(ledger, db, requeuer=queue)

        await eng.boot_sweep()
        assert await live_message_count(db, str(cid)) == 1
        await db.execute(
            "UPDATE queue_messages SET status = 'done', completed_at = ? "
            "WHERE correlation_id = ? AND status = 'ready'",
            (to_iso(utc_now()), str(cid)),
        )
        assert await live_message_count(db, str(cid)) == 0

        await engine(ledger, db, requeuer=queue).boot_sweep()
        assert await live_message_count(db, str(cid)) == 1

    async def test_a_test_double_requeuer_keeps_the_raw_enqueue_contract(
        self, ledger: LedgerStore, db: Database, requeuer: RecordingRequeuer
    ) -> None:
        """The dedupe is substrate-honest: only the durable sqlite queue's
        messages can be inspected from here. A requeuer that is not that
        queue (test doubles today, a Redis-backed queue in a multi-process
        deployment) keeps the raw enqueue contract — and for that topology
        the single-flight lease is the documented guard. This pins the gate
        as deliberate rather than accidental."""
        await start_task(ledger)
        eng = engine(ledger, db, requeuer=requeuer)

        await eng.boot_sweep()
        await eng.boot_sweep()

        assert len(requeuer.calls) == 2, (
            "non-sqlite requeuers are not deduped by the ledger layer; the "
            "lease is their single-flight story"
        )
