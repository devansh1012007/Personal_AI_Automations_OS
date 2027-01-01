"""Tests for LedgerStore post-commit event listener dispatch."""

from __future__ import annotations

import asyncio

import structlog.testing

from paa.core.types import EventType, new_correlation_id
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore


async def test_sync_listener_receives_committed_event(ledger: LedgerStore) -> None:
    seen: list[LedgerEvent] = []

    def listener(event: LedgerEvent) -> None:
        seen.append(event)

    ledger.add_listener(listener)
    cid = new_correlation_id()
    sealed = await ledger.append(
        LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"goal": "hello"})
    )

    assert len(seen) == 1
    assert seen[0].event_id == sealed.event_id
    assert seen[0].sequence_id == sealed.sequence_id
    assert seen[0].state_version == 1
    assert seen[0].event_hash is not None


async def test_async_listener_runs_after_commit_and_sees_persisted_row(
    ledger: LedgerStore,
) -> None:
    done = asyncio.Event()
    observed_versions: list[int | None] = []
    cid = new_correlation_id()

    async def listener(event: LedgerEvent) -> None:
        stored = await ledger.read_correlation(cid)
        assert len(stored) == 1
        assert stored[0].event_id == event.event_id
        observed_versions.append(event.state_version)
        done.set()

    ledger.add_listener(listener)
    await ledger.append(
        LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"goal": "persisted"})
    )

    await asyncio.wait_for(done.wait(), timeout=2.0)
    await asyncio.sleep(0)
    assert observed_versions == [1]
    assert not ledger._listener_tasks


async def test_listener_not_called_on_duplicate_idempotency_key(
    ledger: LedgerStore,
) -> None:
    seen: list[LedgerEvent] = []
    ledger.add_listener(seen.append)

    cid = new_correlation_id()
    event = LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"goal": "once"})
    first = await ledger.append(event)
    second = await ledger.append(event)

    assert first.event_id == second.event_id
    assert len(seen) == 1


async def test_failing_sync_and_async_listeners_do_not_break_append(
    ledger: LedgerStore,
) -> None:
    seen: list[LedgerEvent] = []
    async_failed = asyncio.Event()

    def bad_sync(event: LedgerEvent) -> None:
        raise RuntimeError(f"sync boom: {event.event_type.value}")

    async def bad_async(event: LedgerEvent) -> None:
        try:
            raise ValueError(f"async boom: {event.event_type.value}")
        finally:
            async_failed.set()

    ledger.add_listener(bad_sync)
    ledger.add_listener(bad_async)
    ledger.add_listener(seen.append)

    with structlog.testing.capture_logs() as logs:
        sealed = await ledger.append(
            LedgerEvent.create(new_correlation_id(), EventType.TASK_REQUESTED)
        )
        await asyncio.wait_for(async_failed.wait(), timeout=2.0)
        await asyncio.sleep(0)

    assert sealed.state_version == 1
    assert len(seen) == 1
    warnings = [entry for entry in logs if entry.get("event") == "ledger.listener_failed"]
    assert len(warnings) == 2


async def test_slow_async_listener_does_not_stall_append(ledger: LedgerStore) -> None:
    release = asyncio.Event()
    finished = asyncio.Event()

    async def slow_listener(_event: LedgerEvent) -> None:
        await release.wait()
        finished.set()

    ledger.add_listener(slow_listener)
    sealed = await asyncio.wait_for(
        ledger.append(LedgerEvent.create(new_correlation_id(), EventType.TASK_REQUESTED)),
        timeout=1.0,
    )

    assert sealed.state_version == 1
    assert not finished.is_set()
    assert len(ledger._listener_tasks) == 1

    release.set()
    await asyncio.wait_for(finished.wait(), timeout=2.0)
    await asyncio.sleep(0)
    assert not ledger._listener_tasks


async def test_add_deduplicates_remove_and_snapshot_iteration(
    ledger: LedgerStore,
) -> None:
    calls: list[str] = []

    def self_removing(_event: LedgerEvent) -> None:
        calls.append("self_removing")
        ledger.remove_listener(self_removing)

    def second(_event: LedgerEvent) -> None:
        calls.append("second")

    ledger.add_listener(self_removing)
    ledger.add_listener(self_removing)
    ledger.add_listener(second)
    # Removing an unregistered listener is a safe no-op.
    ledger.remove_listener(lambda _e: None)

    cid = new_correlation_id()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED))
    assert calls == ["self_removing", "second"]

    calls.clear()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_QUEUED))
    assert calls == ["second"]


async def test_close_clears_listeners_and_cancels_pending_tasks(
    ledger: LedgerStore,
) -> None:
    seen: list[LedgerEvent] = []
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def hanging_listener(_event: LedgerEvent) -> None:
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    ledger.add_listener(seen.append)
    ledger.add_listener(hanging_listener)

    await ledger.append(LedgerEvent.create(new_correlation_id(), EventType.TASK_REQUESTED))
    await asyncio.wait_for(started.wait(), timeout=2.0)
    assert len(ledger._listener_tasks) == 1

    ledger.close()
    await asyncio.wait_for(cancelled.wait(), timeout=2.0)
    assert not ledger._listeners
    assert not ledger._listener_tasks

    await ledger.append(LedgerEvent.create(new_correlation_id(), EventType.TASK_REQUESTED))
    assert len(seen) == 1
