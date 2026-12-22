"""Bounded-growth long-horizon evidence (INV-10's design, T-306).

Multi-cycle synthetic growth with retention on: every cycle adds work
(queue rows, marks, runs, ledger events), a retention sweep runs every few
cycles, and the resource counts converge to policy bounds instead of
growing monotonically — the pre-T-306 behaviour this test is the reversal
for. The ledger is the control group: it grows linearly by design (never
pruned) and its chain still verifies after every sweep.

Deterministic by construction: the clock is injected per cycle, every row
is stamped with the cycle's instant, and nothing reads wall time.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from paa.ledger.events import EventType, LedgerEvent
from paa.ledger.store import LedgerStore
from paa.retention.sweeper import RetentionSweeper
from tests.retention.conftest import (
    NOW,
    retention_settings,
    seed_correlation_head,
    seed_execution_run_at,
    seed_queue_row_at,
    seed_recovery_mark,
)

#: The horizon: enough cycles for the 7-day done window and the 3-day-old
#: run window to overflow several times over, so "convergence" is measured
#: past the transient, not inside it.
CYCLES = 14
DONE_PER_CYCLE = 25
RUNS_PER_CYCLE = 10
MARKS_PER_LINEAGE = 5  # keep-3 policy → 2 dead weight per closed lineage
SWEEP_EVERY = 3


async def _count(db: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
    return int(await db.fetch_value(sql, params) or 0)


async def test_multi_cycle_growth_converges_to_policy_bounds(
    db: Any, queue: Any, runs: Any, tmp_path: Any
) -> None:
    """Growth with retention on: bounded, converging, ledger intact."""
    settings = retention_settings(
        queue_done_retention_days=7,
        execution_runs_retention_days=5,
        recovery_marks_retention_per_correlation=3,
    )
    home = tmp_path / "home"
    sweeper = RetentionSweeper(db, settings, queue=queue, runs=runs, home=home)
    ledger = LedgerStore(db)

    done_counts: list[int] = []
    run_counts: list[int] = []
    mark_counts: list[int] = []
    for cycle in range(CYCLES):
        clock = NOW + timedelta(days=cycle)

        # This cycle's arrivals, stamped at the cycle instant.
        for _ in range(DONE_PER_CYCLE):
            await seed_queue_row_at(db, status="done", at=clock)
        for _ in range(RUNS_PER_CYCLE):
            await seed_execution_run_at(db, at=clock)
        # A lineage that opens and terminally closes this cycle — the head
        # projection the marks sweep joins is built by the ledger itself,
        # so "terminal" is the real projection state, not a seeded shortcut.
        lineage = uuid.uuid4()
        await ledger.append(
            LedgerEvent(
                correlation_id=lineage,
                event_type=EventType.TASK_REQUESTED,
                recorded_at=clock,
                payload={"cycle": cycle},
            )
        )
        await ledger.append(
            LedgerEvent(
                correlation_id=lineage,
                event_type=EventType.MUTATION_COMMITTED,
                recorded_at=clock,
                payload={"cycle": cycle},
            )
        )
        for version in range(1, MARKS_PER_LINEAGE + 1):
            await seed_recovery_mark(db, lineage, version)

        if cycle % SWEEP_EVERY == SWEEP_EVERY - 1:
            await sweeper.sweep(now=clock, dry_run=False)
        done_counts.append(
            await _count(db, "SELECT COUNT(*) FROM queue_messages WHERE status='done'")
        )
        run_counts.append(await _count(db, "SELECT COUNT(*) FROM hot_serving_execution_runs"))
        mark_counts.append(await _count(db, "SELECT COUNT(*) FROM hot_serving_recovery_marks"))

    # One final sweep at the horizon's clock, so the steady state is exact:
    # everything older than each window has now had a sweep past its cutoff.
    horizon = NOW + timedelta(days=CYCLES)
    final = await sweeper.sweep(now=horizon, dry_run=False)

    # -- queue done rows: the 7-day window's steady state, exactly ---------
    # Arrivals in the window (cycles CYCLES-7 .. CYCLES-1) are exactly the
    # 7*DONE_PER_CYCLE rows the policy is contracted to keep; everything
    # older is gone. The mid-loop max may exceed that by the inter-sweep lag
    # (SWEEP_EVERY unswept cycles) — bounded, not monotonic.
    done_final = await _count(db, "SELECT COUNT(*) FROM queue_messages")
    assert done_final == 7 * DONE_PER_CYCLE
    assert max(done_counts) <= (7 + SWEEP_EVERY) * DONE_PER_CYCLE
    assert max(done_counts) < CYCLES * DONE_PER_CYCLE  # not the naive total
    assert final.queue_done.deleted > 0  # the horizon sweep did real work

    # -- execution runs: the 5-day window's steady state -------------------
    assert await _count(db, "SELECT COUNT(*) FROM hot_serving_execution_runs") == 5 * RUNS_PER_CYCLE
    assert max(run_counts) <= (5 + SWEEP_EVERY) * RUNS_PER_CYCLE

    # -- recovery marks: every terminal lineage clipped to the newest 3 ----
    assert await _count(db, "SELECT COUNT(*) FROM hot_serving_recovery_marks") == 3 * CYCLES
    per_lineage = await db.fetch_all(
        "SELECT correlation_id, COUNT(*) AS n FROM hot_serving_recovery_marks "
        "GROUP BY correlation_id HAVING n > 3"
    )
    assert per_lineage == []

    # -- idempotent at the horizon: a re-sweep deletes nothing -------------
    again = await sweeper.sweep(now=horizon, dry_run=False)
    assert again.queue_done.deleted == 0
    assert again.execution_runs.deleted == 0
    assert again.recovery_marks.deleted == 0

    # -- the ledger: linear by design, chain intact after every sweep ------
    assert await _count(db, "SELECT COUNT(*) FROM system_state_ledger") == 2 * CYCLES
    problems = await ledger.verify_all_chains()
    assert not problems, problems

    # -- the database file itself stops growing -----------------------------
    # VACUUM runs on the sweep's own cadence; with the row domains bounded,
    # the page count must plateau rather than track the raw arrival total.
    page_count = await db.fetch_value("PRAGMA page_count")
    for extra_cycle in range(4):
        clock = NOW + timedelta(days=CYCLES + extra_cycle)
        for _ in range(DONE_PER_CYCLE):
            await seed_queue_row_at(db, status="done", at=clock)
        await sweeper.sweep(now=clock, dry_run=False)
    later_page_count = await db.fetch_value("PRAGMA page_count")
    assert int(later_page_count or 0) <= int(page_count or 0) + 2


async def test_growth_without_retention_is_unbounded(
    db: Any, queue: Any, runs: Any
) -> None:
    """The fail-first leg: with the tick off, every domain grows linearly."""
    for cycle in range(6):
        clock = NOW + timedelta(days=cycle)
        for _ in range(DONE_PER_CYCLE):
            await seed_queue_row_at(db, status="done", at=clock)
        for _ in range(RUNS_PER_CYCLE):
            await seed_execution_run_at(db, at=clock)
        lineage = uuid.uuid4()
        await seed_correlation_head(db, lineage, terminal=True)
        for version in range(1, MARKS_PER_LINEAGE + 1):
            await seed_recovery_mark(db, lineage, version)

    # No sweep ran. Everything accumulated.
    assert await _count(db, "SELECT COUNT(*) FROM queue_messages") == 6 * DONE_PER_CYCLE
    assert await _count(db, "SELECT COUNT(*) FROM hot_serving_execution_runs") == 6 * RUNS_PER_CYCLE
    assert (
        await _count(db, "SELECT COUNT(*) FROM hot_serving_recovery_marks")
        == 6 * MARKS_PER_LINEAGE
    )
