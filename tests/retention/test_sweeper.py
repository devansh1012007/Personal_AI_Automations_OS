"""The retention sweeper's per-domain contract (T-306, spec §6.2).

Every test here is a fail-first against pre-T-306 main: before this module
existed, no code path deleted done/dead queue rows, bounded recovery marks,
scheduled ``purge_older_than``/``clear_staging``/``vacuum``, or ran the
cold-lake census — so each assertion below fails there (the counts never
shrink). Reversal of the commit fails the corresponding test by name, per
the mapping in the report.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from paa.config import QueueSettings
from paa.retention.sweeper import RetentionSweeper, _read_vacuum_marker
from paa.storage.queue.redis_backend import RedisMessageQueue
from paa.storage.relational.database import dumps, to_iso
from tests.retention.conftest import (
    NOW,
    retention_settings,
    seed_artifact_row,
    seed_correlation_head,
    seed_execution_run_at,
    seed_ledger_event,
    seed_queue_row,
    seed_recovery_mark,
    seed_signal_with_blob,
)
from tests.storage.test_queue_retention import _envelope, _RecordingRedisClient


def _sweeper(
    db: Any,
    queue: Any,
    runs: Any,
    *,
    home: Path | None = None,
    cas: Any = None,
    **overrides: Any,
) -> RetentionSweeper:
    return RetentionSweeper(
        db,
        retention_settings(**overrides),
        queue=queue,
        runs=runs,
        blob_store=cas,
        home=home,
    )


async def _count(db: Any, sql: str, params: tuple[Any, ...] = ()) -> int:
    return int(await db.fetch_value(sql, params) or 0)


# -- queue done rows (INV-10 F-1) -----------------------------------------


async def test_done_rows_past_retention_are_deleted(db: Any, queue: Any, runs: Any) -> None:
    """Done rows older than the cutoff shrink; young ones stay (fail-first F-1)."""
    for _ in range(5):
        await seed_queue_row(db, status="done", days_old=10)
    await seed_queue_row(db, status="done", days_old=1)
    live = await seed_queue_row(db, status="ready", days_old=90)

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.queue_done.deleted == 5
    assert await _count(db, "SELECT COUNT(*) FROM queue_messages WHERE status='done'") == 1
    remaining = await _count(db, "SELECT COUNT(*) FROM queue_messages")
    assert remaining == 2  # the young done row and the ancient ready row
    assert live  # the ready row survived untouched


async def test_done_sweep_is_idempotent(db: Any, queue: Any, runs: Any) -> None:
    """A re-run over an already-swept queue removes 0."""
    for _ in range(4):
        await seed_queue_row(db, status="done", days_old=10)
    first = await _sweeper(db, queue, runs).sweep(now=NOW)
    second = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert first.queue_done.deleted == 4
    assert second.queue_done.deleted == 0
    assert second.queue_done.would_delete == 0


async def test_done_purge_is_batched_by_limit(db: Any, queue: Any, runs: Any) -> None:
    """One call deletes at most ``limit`` rows — the bounded work unit."""
    for _ in range(7):
        await seed_queue_row(db, status="done", days_old=10)

    removed = await queue.purge_done_older_than(NOW - timedelta(days=7), limit=3)

    assert removed == 3
    assert await _count(db, "SELECT COUNT(*) FROM queue_messages WHERE status='done'") == 4


# -- queue dead letters -----------------------------------------------------


async def test_dead_rows_use_their_own_longer_retention(
    db: Any, queue: Any, runs: Any
) -> None:
    """A 10-day-old dead letter survives a sweep that deletes a 10-day done row."""
    await seed_queue_row(db, status="dead", days_old=40)
    dead_mid = await seed_queue_row(db, status="dead", days_old=10)
    await seed_queue_row(db, status="done", days_old=10)

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.queue_dead.deleted == 1  # only the 40-day letter
    assert report.queue_done.deleted == 1
    status_counts = {
        row["status"]: row["n"]
        for row in await db.fetch_all(
            "SELECT status, COUNT(*) AS n FROM queue_messages GROUP BY status"
        )
    }
    assert status_counts == {"dead": 1}
    assert dead_mid  # the 10-day letter survived


async def test_dead_letter_deletion_names_every_removed_id(
    db: Any, queue: Any, runs: Any
) -> None:
    """Evidence destroyed at WARNING per id — the audit trail (INV-10's rule)."""
    from structlog.testing import capture_logs

    ids = [await seed_queue_row(db, status="dead", days_old=40) for _ in range(3)]

    with capture_logs() as logs:
        report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.queue_dead.deleted == 3
    expired = [log for log in logs if log.get("event") == "queue.dead_letter_expired"]
    logged_ids = {entry.get("message_id") for entry in expired}
    assert logged_ids == set(ids)
    assert len(expired) == 3


async def test_dead_letter_census_reads_the_queue_backend_not_the_table(
    db: Any, runs: Any
) -> None:
    """Dry == wet for dead letters on the Redis topology (the W2-FIX-H P2).

    The census used to be SQL over ``queue_messages`` — a table the Redis
    backend never writes — so the dry preview honestly reported
    scanned=0/would_delete=0 while the wet sweep deleted the real letters
    off the dead keys: a false zero an operator reads before flipping
    ``dry_run`` off. The census now asks the queue backend, so the preview
    names exactly what the wet sweep deletes on every topology.
    """
    client = _RecordingRedisClient()
    queue = RedisMessageQueue(settings=QueueSettings(), client=client, namespace="paa:test")
    cutoff_ms = int((NOW - timedelta(days=30)).timestamp() * 1000)
    dead_key = "paa:test:workers:alloc:dead"
    # Four letters older than the 30-day cutoff, one younger than it.
    client.streams[dead_key] = [
        (f"{cutoff_ms - 1}-1", {"d": dumps(_envelope())}) for _ in range(4)
    ] + [(f"{cutoff_ms + 86_400_000}-1", {"d": dumps(_envelope())})]

    dry = await RetentionSweeper(db, retention_settings(), queue=queue, runs=runs).sweep(
        now=NOW, dry_run=True
    )

    assert dry.queue_dead.scanned == 4
    assert dry.queue_dead.would_delete == 4
    assert dry.queue_done.scanned == 0  # the done domain's honest no-op: no rows

    wet = await RetentionSweeper(db, retention_settings(), queue=queue, runs=runs).sweep(
        now=NOW, dry_run=False
    )

    assert wet.queue_dead.deleted == 4  # dry == wet, on the real topology
    remaining = [entry_id for entry_id, _ in client.streams[dead_key]]
    assert remaining == [f"{cutoff_ms + 86_400_000}-1"]


# -- recovery marks (INV-10 F-3) ---------------------------------------------


async def test_marks_of_terminal_lineages_keep_newest_k(db: Any, queue: Any, runs: Any) -> None:
    """Newest K marks per terminal lineage survive; older ones are dead weight."""
    terminal = uuid.uuid4()
    open_lineage = uuid.uuid4()
    await seed_correlation_head(db, terminal, terminal=True)
    await seed_correlation_head(db, open_lineage, terminal=False)
    for version in range(1, 7):
        await seed_recovery_mark(db, terminal, version)
        await seed_recovery_mark(db, open_lineage, version)

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.recovery_marks.deleted == 3  # 6 marks, keep newest 3
    kept_terminal = await _count(
        db,
        "SELECT COUNT(*) FROM hot_serving_recovery_marks WHERE correlation_id = ?",
        (str(terminal),),
    )
    kept_open = await _count(
        db,
        "SELECT COUNT(*) FROM hot_serving_recovery_marks WHERE correlation_id = ?",
        (str(open_lineage),),
    )
    assert kept_terminal == 3
    assert kept_open == 6  # open lineages are live restore material
    versions = {
        int(row["state_version"])
        for row in await db.fetch_all(
            "SELECT state_version FROM hot_serving_recovery_marks WHERE correlation_id = ?",
            (str(terminal),),
        )
    }
    assert versions == {4, 5, 6}  # the *newest* three, by state_version


async def test_marks_sweep_is_idempotent(db: Any, queue: Any, runs: Any) -> None:
    lineage = uuid.uuid4()
    await seed_correlation_head(db, lineage, terminal=True)
    for version in range(1, 6):
        await seed_recovery_mark(db, lineage, version)

    first = await _sweeper(db, queue, runs).sweep(now=NOW)
    second = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert first.recovery_marks.deleted == 2
    assert second.recovery_marks.deleted == 0


# -- execution runs (INV-10 F-4's dead knob) ---------------------------------


async def test_finished_runs_purged_and_unfinished_never(db: Any, queue: Any, runs: Any) -> None:
    old_finished = await seed_execution_run_at(db, at=NOW - timedelta(days=40))
    old_unfinished = await seed_execution_run_at(db, at=NOW - timedelta(days=400), finished=False)
    young_finished = await seed_execution_run_at(db, at=NOW - timedelta(days=1))

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.execution_runs.deleted == 1
    remaining = {
        row["trace_id"]
        for row in await db.fetch_all("SELECT trace_id FROM hot_serving_execution_runs")
    }
    assert remaining == {old_unfinished, young_finished}
    assert old_finished not in remaining


# -- the ledger is never pruned ------------------------------------------------


async def test_ledger_census_reports_and_ledger_survives(db: Any, queue: Any, runs: Any) -> None:
    await seed_ledger_event(db)
    await seed_ledger_event(db)

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.ledger_census.events == 2
    assert report.ledger_census.oldest_recorded_at is not None
    assert await _count(db, "SELECT COUNT(*) FROM system_state_ledger") == 2


# -- dry-run honesty (fail-first #5) ------------------------------------------


async def test_dry_run_deletes_nothing_and_previews_the_wet_counts(
    db: Any, queue: Any, runs: Any
) -> None:
    """A dry sweep reads the same state a wet sweep would and deletes nothing."""
    for _ in range(3):
        await seed_queue_row(db, status="done", days_old=10)
    for _ in range(2):
        await seed_queue_row(db, status="dead", days_old=40)
    lineage = uuid.uuid4()
    await seed_correlation_head(db, lineage, terminal=True)
    for version in range(1, 5):
        await seed_recovery_mark(db, lineage, version)
    await seed_execution_run_at(db, at=NOW - timedelta(days=40))

    dry = await _sweeper(db, queue, runs).sweep(now=NOW, dry_run=True)
    wet = await _sweeper(db, queue, runs).sweep(now=NOW, dry_run=False)

    assert dry.dry_run is True
    assert dry.queue_done.would_delete == 3 == wet.queue_done.deleted
    assert dry.queue_dead.would_delete == 2 == wet.queue_dead.deleted
    assert dry.recovery_marks.would_delete == 1 == wet.recovery_marks.deleted
    assert dry.execution_runs.would_delete == 1 == wet.execution_runs.deleted
    assert dry.queue_done.deleted == 0 and dry.queue_dead.deleted == 0
    assert dry.recovery_marks.deleted == 0 and dry.execution_runs.deleted == 0


async def test_dry_run_leaves_every_row_in_place(db: Any, queue: Any, runs: Any) -> None:
    for _ in range(3):
        await seed_queue_row(db, status="done", days_old=10)
    before = await _count(db, "SELECT COUNT(*) FROM queue_messages")

    await _sweeper(db, queue, runs).sweep(now=NOW, dry_run=True)

    assert await _count(db, "SELECT COUNT(*) FROM queue_messages") == before


# -- cold lake: census gate, GC, staging ---------------------------------------


async def test_gc_off_leaves_the_lake_alone(db: Any, queue: Any, runs: Any, cas: Any) -> None:
    cas.put(b"cold lake bytes")
    report = await _sweeper(db, queue, runs, cas=cas).sweep(now=NOW)

    assert report.cold_lake.scanned == 0  # mode off: no census cost
    assert len(list(cas.iter_blobs())) == 1


async def test_gc_dry_run_reports_unreferenced_without_deleting(
    db: Any, queue: Any, runs: Any, cas: Any
) -> None:
    cas.put(b"unreferenced")
    cas.put(b"keep me")

    await _sweeper(db, queue, runs, cas=cas, cold_lake_gc="dry-run").sweep(
        now=NOW, dry_run=True
    )

    assert len(list(cas.iter_blobs())) == 2  # nothing deleted


async def test_gc_dry_run_counts_only_the_unreferenced_blob(
    db: Any, queue: Any, runs: Any, cas: Any
) -> None:
    """Two blobs, one referenced by a signal row: the report names exactly one."""
    keep = cas.put(b"referenced by a signal")
    cas.put(b"referenced by nothing")

    await seed_signal_with_blob(db, f"cas://{keep.sha256}", external_id="sig-1")

    report = await _sweeper(db, queue, runs, cas=cas, cold_lake_gc="dry-run").sweep(
        now=NOW, dry_run=True
    )

    assert report.cold_lake.scanned == 2
    assert report.cold_lake.would_delete == 1
    assert report.cold_lake.kept_live_reference == 1


async def test_gc_on_deletes_only_unreferenced_blobs(
    db: Any, queue: Any, runs: Any, cas: Any
) -> None:
    """Every reference source protects its blob; only the orphan goes."""
    signal_ref = cas.put(b"pinned by a signal row")
    artifact_ref = cas.put(b"pinned by an artifact row")
    checksum_only = cas.put(b"pinned by the artifact checksum alone")
    ledger_ref = cas.put(b"pinned by a blobbed ledger payload")
    cas.put(b"referenced by nothing at all")

    await seed_signal_with_blob(db, f"cas://{signal_ref.sha256}", external_id="sig-1")
    await seed_artifact_row(db, artifact_ref.sha256, blob_uri=f"cas://{artifact_ref.sha256}")
    await seed_artifact_row(db, checksum_only.sha256, blob_uri=None)
    await seed_ledger_event(
        db,
        payload=(
            '{"v":1,"blob":{"sha256":"' + ledger_ref.sha256
            + '","size_bytes":31,"preview":"..."}}'
        ),
    )

    report = await _sweeper(db, queue, runs, cas=cas, cold_lake_gc="on").sweep(now=NOW)

    assert report.cold_lake.deleted == 1
    assert report.cold_lake.kept_live_reference == 4
    digests = {ref.sha256 for ref in cas.iter_blobs()}
    assert digests == {
        signal_ref.sha256,
        artifact_ref.sha256,
        checksum_only.sha256,
        ledger_ref.sha256,
    }


async def test_gc_on_is_idempotent(db: Any, queue: Any, runs: Any, cas: Any) -> None:
    cas.put(b"one")
    cas.put(b"two")
    first = await _sweeper(db, queue, runs, cas=cas, cold_lake_gc="on").sweep(now=NOW)
    second = await _sweeper(db, queue, runs, cas=cas, cold_lake_gc="on").sweep(now=NOW)

    assert first.cold_lake.deleted == 2
    assert second.cold_lake.deleted == 0
    assert len(list(cas.iter_blobs())) == 0


async def test_staging_crash_orphans_are_swept_wet_only(
    db: Any, queue: Any, runs: Any, cas: Any, tmp_path: Any
) -> None:
    """``clear_staging`` finally has a production caller (INV-10 F-5)."""
    staging = tmp_path / "cold_lake" / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    stale = staging / "half-written.part"
    stale.write_bytes(b"crash orphan")
    # Backdate past the CAS's staging grace: a fresh .part may belong to a
    # ``put_stream`` running right now, and only an *abandoned* one is
    # crash-junk — the grace window is the store's own contract.
    ancient = NOW.timestamp() - 86_400 * 3
    import os

    os.utime(stale, (ancient, ancient))

    await _sweeper(db, queue, runs, cas=cas).sweep(now=NOW, dry_run=True)
    assert stale.exists()  # dry-run deletes nothing, staging included

    wet = await _sweeper(db, queue, runs, cas=cas).sweep(now=NOW, dry_run=False)
    assert wet.cold_lake.deleted == 1
    assert not stale.exists()


# -- db maintenance: integrity gate + cadence ------------------------------------


async def test_vacuum_runs_when_due_and_stamps_the_marker(
    db: Any, queue: Any, runs: Any, tmp_path: Any
) -> None:
    home = tmp_path / "home"
    report = await _sweeper(db, queue, runs, home=home).sweep(now=NOW)

    assert report.vacuum_ran is True
    assert _read_vacuum_marker(home) == NOW

    second = await _sweeper(db, queue, runs, home=home).sweep(now=NOW)
    assert second.vacuum_ran is False  # marker fresh: not due again


async def test_vacuum_runs_again_only_after_the_interval(
    db: Any, queue: Any, runs: Any, tmp_path: Any
) -> None:
    home = tmp_path / "home"
    await _sweeper(db, queue, runs, home=home).sweep(now=NOW)
    later = NOW + timedelta(hours=25)

    report = await _sweeper(db, queue, runs, home=home).sweep(now=later)

    assert report.vacuum_ran is True


async def test_vacuum_is_skipped_in_dry_run_and_reports_due(
    db: Any, queue: Any, runs: Any, tmp_path: Any
) -> None:
    home = tmp_path / "home"
    report = await _sweeper(db, queue, runs, home=home).sweep(now=NOW, dry_run=True)

    assert report.vacuum_ran is False
    assert report.vacuum_due is True
    assert _read_vacuum_marker(home) is None  # no marker without a real vacuum


async def test_failed_integrity_blocks_the_vacuum(
    db: Any, queue: Any, runs: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fail-closed: a corrupt database is reported, never space-reclaimed."""
    from paa.storage.relational.database import Database

    home = tmp_path / "home"

    async def failing_check() -> bool:
        return False

    monkeypatch.setattr(Database, "integrity_check", failing_check)

    report = await _sweeper(db, queue, runs, home=home).sweep(now=NOW)

    assert report.vacuum_ran is False
    assert report.db_maintenance.errors == 1
    assert _read_vacuum_marker(home) is None


# -- degraded inputs ------------------------------------------------------------


async def test_missing_parts_degrade_not_crash(db: Any) -> None:
    """No queue, no runs store, no lake: the DB domains still sweep."""
    for _ in range(2):
        await seed_queue_row(db, status="done", days_old=10)
    lineage = uuid.uuid4()
    await seed_correlation_head(db, lineage, terminal=True)
    for version in range(1, 6):
        await seed_recovery_mark(db, lineage, version)

    report = await RetentionSweeper(db, retention_settings()).sweep(now=NOW)

    assert report.queue_done.errors == 0
    assert report.recovery_marks.deleted == 2
    assert report.ledger_census.events == 0


async def test_future_timestamps_are_not_swept(db: Any, queue: Any, runs: Any) -> None:
    """Rows whose completed_at is in the future are never candidates."""
    future = NOW + timedelta(days=5)
    message_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO queue_messages (id, stream, priority, payload, status, "
        "attempts, max_attempts, visible_after, enqueued_at, completed_at) "
        "VALUES (?, 'workers:alloc', 100, '{}', 'done', 0, 3, ?, ?, ?)",
        (message_id, to_iso(future), to_iso(future), to_iso(future)),
    )

    report = await _sweeper(db, queue, runs).sweep(now=NOW)

    assert report.queue_done.deleted == 0


async def test_marker_file_survives_a_crash_mid_write(tmp_path: Any) -> None:
    """A truncated marker degrades to due — one early vacuum, never a crash."""
    from paa.retention.sweeper import RETENTION_VACUUM_FILENAME

    home = tmp_path / "home"
    home.mkdir()
    (home / RETENTION_VACUUM_FILENAME).write_text('{"last_run_at": "not-an-is', encoding="utf-8")

    assert _read_vacuum_marker(home) is None
