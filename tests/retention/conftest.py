"""Shared fixtures for the retention suites (T-306).

The sweeper is substrate-shaped on purpose (db, queue, runs, blob store,
home), so the fixtures hand it exactly those parts on a throwaway SQLite
file — the same shape the daemon builds from the runtime.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from paa.config import QueueSettings, RetentionSettings
from paa.observability.runs import ExecutionRunRepository
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.queue.sqlite_backend import SqliteMessageQueue
from paa.storage.relational.database import Database, to_iso

#: The deterministic clock every sweep test injects: retention decisions are
#: cutoff comparisons, so an injected ``now`` makes every test's "older than"
#: arithmetic exact rather than wall-clock-luck.
NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[Database]:
    """A connected, schema-applied database on a throwaway file."""
    database = Database(tmp_path / "paa.db")
    await database.connect()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
def cas(tmp_path: Path) -> ContentAddressedStore:
    """The filesystem cold lake, on its own throwaway root."""
    return ContentAddressedStore(tmp_path / "cold_lake", zstd_level=1)


@pytest.fixture
def queue(db: Database) -> SqliteMessageQueue:
    """The durable queue over the same database the sweeper sees."""
    return SqliteMessageQueue(db, QueueSettings())


@pytest.fixture
def runs(db: Database) -> ExecutionRunRepository:
    """The execution-run repository over the shared database."""
    return ExecutionRunRepository(db)


def retention_settings(**overrides: Any) -> RetentionSettings:
    """Fresh settings with test-visible overrides applied in one place."""
    base: dict[str, Any] = {
        "enabled": True,
        "dry_run": False,
        "queue_done_retention_days": 7,
        "queue_dead_retention_days": 30,
        "recovery_marks_retention_per_correlation": 3,
        "execution_runs_retention_days": 30,
        "vacuum_interval_hours": 24,
        "cold_lake_gc": "off",
    }
    base.update(overrides)
    return RetentionSettings.model_validate(base)


async def seed_queue_row(
    db: Database,
    *,
    status: str,
    days_old: float,
    stream: str = "workers:alloc",
    correlation_id: str | None = None,
) -> str:
    """Insert one queue_messages row directly, at the given age.

    ``completed_at`` carries the age for done/dead rows (the retention
    cutoffs key on it); ``enqueued_at`` mirrors it so the row is
    self-consistent for any later inspection.
    """
    message_id = str(uuid.uuid4())
    at = NOW - timedelta(days=days_old)
    await db.execute(
        "INSERT INTO queue_messages (id, stream, correlation_id, priority, payload, "
        "status, attempts, max_attempts, visible_after, enqueued_at, completed_at) "
        "VALUES (?, ?, ?, 100, '{}', ?, 0, 3, ?, ?, ?)",
        (message_id, stream, correlation_id, status, to_iso(at), to_iso(at), to_iso(at)),
    )
    return message_id


async def seed_queue_row_at(
    db: Database, *, status: str, at: datetime, stream: str = "workers:alloc"
) -> str:
    """One queue row stamped at an absolute instant (the growth harness).

    The bounded-growth test advances its own clock cycle by cycle; seeding
    relative ages against a fixed ``NOW`` cannot express "this cycle's
    arrivals" there, so this variant takes the instant itself.
    """
    message_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO queue_messages (id, stream, priority, payload, "
        "status, attempts, max_attempts, visible_after, enqueued_at, completed_at) "
        "VALUES (?, ?, 100, '{}', ?, 0, 3, ?, ?, ?)",
        (message_id, stream, status, to_iso(at), to_iso(at), to_iso(at)),
    )
    return message_id


async def seed_correlation_head(
    db: Database, correlation_id: uuid.UUID, *, terminal: bool
) -> None:
    """One correlation-head row; marks and runs reference it."""
    await db.execute(
        "INSERT INTO system_state_correlation_head "
        "(correlation_id, latest_sequence_id, latest_state_version, latest_event_type, "
        "latest_event_hash, execution_mode, is_terminal, opened_at, updated_at) "
        "VALUES (?, 1, 1, 'TASK_COMPLETED', ?, 'STANDARD', ?, ?, ?)",
        (
            str(correlation_id),
            "0" * 64,
            1 if terminal else 0,
            to_iso(NOW),
            to_iso(NOW),
        ),
    )


async def seed_recovery_mark(
    db: Database, correlation_id: uuid.UUID, version: int
) -> str:
    """One recovery mark for a lineage at the given state version."""
    mark_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO hot_serving_recovery_marks "
        "(id, correlation_id, state_version, workspace_path, manifest, manifest_hash, created_at) "
        "VALUES (?, ?, ?, ?, '{}', ?, ?)",
        (mark_id, str(correlation_id), version, "/tmp/ws", "0" * 64, to_iso(NOW)),
    )
    return mark_id


async def seed_execution_run_at(
    db: Database, *, at: datetime, finished: bool = True
) -> str:
    """One execution-run row stamped at an absolute instant (growth harness)."""
    trace_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO hot_serving_execution_runs "
        "(trace_id, correlation_id, agent_role, modality, permission_mode, started_at, "
        "ended_at, telemetry) VALUES (?, ?, 'worker', 'text', 'auto', ?, ?, '{}')",
        (trace_id, str(uuid.uuid4()), to_iso(at), to_iso(at) if finished else None),
    )
    return trace_id


async def seed_ledger_event(
    db: Database,
    *,
    payload: str = "{}",
    correlation_id: str | None = None,
) -> int:
    """One syntactically-valid ledger row (hash-shaped, chain-shaped).

    The sweeper only reads COUNT/SUM/MIN and the payload text, so a
    constraint-satisfying row is the honest seed — a real ``LedgerStore``
    append would drag the whole event machinery into a seeding helper.
    """
    cid = correlation_id or str(uuid.uuid4())
    sequence = int(await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger") or 0) + 1
    cursor = await db.execute(
        "INSERT INTO system_state_ledger "
        "(event_id, correlation_id, state_version, idempotency_key, attempt, "
        "event_type, execution_mode, payload, prev_hash, event_hash, recorded_at) "
        "VALUES (?, ?, ?, ?, 0, 'TASK_REQUESTED', 'STANDARD', ?, ?, ?, ?)",
        (
            str(uuid.uuid4()),
            cid,
            sequence,
            f"seed:{sequence}:{uuid.uuid4().hex[:8]}",
            payload,
            "0" * 64,
            "a" * 64,
            to_iso(NOW),
        ),
    )
    return int(cursor or 0)


async def seed_signal_with_blob(
    db: Database, blob_uri: str, *, external_id: str
) -> str:
    """One cold-lake signal row pointing at ``blob_uri``."""
    signal_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO cold_lake_signals (id, received_at, channel, external_id, "
        "raw_payload, content_hash, blob_uri, sync_status) "
        "VALUES (?, ?, 'chat', ?, '{}', ?, ?, 'processed')",
        (signal_id, to_iso(NOW), external_id, "0" * 64, blob_uri),
    )
    return signal_id


async def seed_artifact_row(
    db: Database, sha256: str, *, blob_uri: str | None
) -> str:
    """One artifact-archive row pinning ``sha256`` (and optionally its uri)."""
    artifact_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO cold_lake_artifacts_archive "
        "(id, virtual_uri, absolute_host_path, sha256_checksum, size_bytes, compression, "
        "blob_uri, archived_at) VALUES (?, ?, '/tmp/f', ?, 0, 'zstd', ?, ?)",
        (
            artifact_id,
            f"memfs://seed/{uuid.uuid4().hex}",
            sha256,
            blob_uri,
            to_iso(NOW),
        ),
    )
    return artifact_id
