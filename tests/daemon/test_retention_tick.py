"""Daemon retention-tick wiring + the decay archive-writer fix (T-306).

Reversal map (revert the wiring, these go red):
* remove the retention tick from ``_maintenance_loop`` ->
  ``test_the_maintenance_loop_drives_the_retention_tick``.
* restore ``archive_writer=getattr(self._rt, "archive_writer", None)``
  (always ``None``) -> ``test_decay_evictions_leave_a_cold_lake_summary`` —
  the INV-10 F-2 pin: production evictions must not delete facts without
  the cold-lake summary.
* drop the preview flag -> ``test_first_retention_tick_is_a_preview``.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.daemon import Daemon
from paa.memory.facts import FactRepository
from paa.runtime import Runtime

pytestmark = pytest.mark.asyncio


class _ScriptedModel:
    """Stand-in model so Runtime.build never touches a provider."""

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        return {}


@pytest.fixture
async def runtime(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A real Runtime against an isolated tmp_path SQLite DB, no backends."""
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=_ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


async def _stale_fact(rt: Runtime, entity: str) -> str:
    """Insert one fact idle long enough to be below its prune floor."""
    from datetime import timedelta

    from paa.storage.relational.database import to_iso, utc_now

    repo = FactRepository(rt.db)
    eid = await repo.upsert_entity("project", entity)
    fid = await repo.add_fact(eid, "status", "stale", confidence=1.0)
    await rt.db.execute(
        "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
        (to_iso(utc_now() - timedelta(days=3000)), fid),
    )
    return fid


# -- the decay archive-writer fix (INV-10 F-2) ------------------------------


async def test_decay_evictions_leave_a_cold_lake_summary(runtime: Runtime) -> None:
    """Wet decay evictions must write the one-line cold-lake summary."""


    fid = await _stale_fact(runtime, "EvictedEntity")
    daemon = Daemon(runtime)
    # Skip the curator's own preview so DECAY actually deletes this tick.
    daemon._curate_preview_done = True

    await daemon._run_curation_tick()

    remaining = int(
        await runtime.db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (fid,)
        )
        or 0
    )
    assert remaining == 0  # the eviction happened
    summaries = await runtime.db.fetch_all(
        "SELECT channel, external_id, raw_payload FROM cold_lake_signals "
        "WHERE channel = 'memory_eviction'"
    )
    assert len(summaries) == 1, summaries  # ...and nothing was truly lost
    assert summaries[0]["external_id"] == f"evict:{fid}"
    import json

    payload = json.loads(str(summaries[0]["raw_payload"]))
    assert payload["fact_id"] == fid
    assert payload["entity_id"] or payload.get("entity_id") is not None


async def test_decay_preview_writes_no_summary_and_deletes_nothing(
    runtime: Runtime,
) -> None:
    """The curator's first tick is dry: no eviction, no summary, no loss."""
    fid = await _stale_fact(runtime, "PreviewEntity")
    daemon = Daemon(runtime)

    await daemon._run_curation_tick()  # first tick: forced preview

    remaining = int(
        await runtime.db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (fid,)
        )
        or 0
    )
    assert remaining == 1
    signals = int(
        await runtime.db.fetch_value(
            "SELECT COUNT(*) FROM cold_lake_signals WHERE channel = 'memory_eviction'"
        )
        or 0
    )
    assert signals == 0


# -- the retention tick ------------------------------------------------------


async def test_retention_tick_is_gated_by_enabled(runtime: Runtime) -> None:
    runtime.settings.retention.enabled = False
    daemon = Daemon(runtime)

    assert await daemon._run_retention_tick() is None


async def test_first_retention_tick_is_a_preview_even_when_not_dry(
    runtime: Runtime,
) -> None:
    """The curator's first-tick discipline, applied to the retention tick."""
    runtime.settings.retention.dry_run = False
    daemon = Daemon(runtime)

    first = await daemon._run_retention_tick()
    assert first is not None and first.dry_run is True  # forced preview
    assert daemon._retention_preview_done is True  # consumed after success

    second = await daemon._run_retention_tick()
    assert second is not None and second.dry_run is False


async def test_a_report_with_domain_errors_keeps_the_preview_unconsumed(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A preview carrying a domain error never graduates the tick to wet.

    ``RetentionSweeper`` never raises — it isolates a failing domain into
    ``report.<domain>.errors`` — so "the sweep returned" says nothing about
    whether every domain previewed cleanly. Before the gate, a domain
    erroring on every tick still flipped ``_retention_preview_done``, and
    with ``dry_run`` off the second tick deleted for a domain that had never
    previewed cleanly. The curation tick's own gate (its report's
    ``completed_fully and errors == 0``), mirrored: the summed domain errors
    must be zero before the preview is consumed.
    """
    from paa.retention.sweeper import RetentionReport, RetentionSweeper

    async def erroring_sweep(
        self: Any, *, now: Any = None, dry_run: bool = False
    ) -> RetentionReport:
        report = RetentionReport(dry_run=dry_run)
        report.queue_dead.errors = 1  # one domain failed, isolated not raised
        return report

    monkeypatch.setattr(RetentionSweeper, "sweep", erroring_sweep)
    runtime.settings.retention.dry_run = False
    daemon = Daemon(runtime)

    first = await daemon._run_retention_tick()
    second = await daemon._run_retention_tick()

    assert first is not None and first.dry_run is True
    assert daemon._retention_preview_done is False  # the error keeps it dry
    assert second is not None and second.dry_run is True  # still a preview


async def test_settings_dry_run_keeps_every_tick_a_preview(
    runtime: Runtime,
) -> None:
    runtime.settings.retention.dry_run = True
    daemon = Daemon(runtime)
    daemon._retention_preview_done = True  # even past the preview flag

    report = await daemon._run_retention_tick()

    assert report is not None and report.dry_run is True


async def test_the_maintenance_loop_drives_the_retention_tick(
    runtime: Runtime,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tick is wired into the maintenance loop, after curation."""
    import contextlib

    driven: list[str] = []

    async def _curation() -> Any:
        driven.append("curation")
        return None

    async def _retention() -> Any:
        driven.append("retention")
        return None

    daemon = Daemon(runtime, maintenance_interval=0.01)
    monkeypatch.setattr(daemon, "_run_curation_tick", _curation, raising=False)
    monkeypatch.setattr(daemon, "_run_retention_tick", _retention, raising=False)

    task = asyncio.create_task(
        daemon._supervise("maintenance", daemon._maintenance_loop)
    )
    try:
        await asyncio.sleep(0.05)
    finally:
        daemon._stop.set()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    assert driven, "the maintenance loop ran no ticks in the window"
    # Curation first, retention after — INV-10's ordering.
    assert driven.index("curation") < driven.index("retention")


async def test_retention_tick_sweeps_the_real_queue(runtime: Runtime) -> None:
    """The daemon tick builds the sweeper from the runtime's own parts."""
    from datetime import UTC, datetime, timedelta

    from paa.config import QueueSettings
    from paa.storage.queue.sqlite_backend import SqliteMessageQueue
    from paa.storage.relational.database import to_iso

    queue = SqliteMessageQueue(runtime.db, QueueSettings())
    runtime.queue = queue
    runtime.settings.retention.dry_run = False
    now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
    when = now - timedelta(days=40)
    await runtime.db.execute(
        "INSERT INTO queue_messages (id, stream, priority, payload, status, attempts, "
        "max_attempts, visible_after, enqueued_at, completed_at) "
        "VALUES (?, 'workers:alloc', 100, '{}', 'done', 0, 3, ?, ?, ?)",
        (str(uuid.uuid4()), to_iso(when), to_iso(when), to_iso(when)),
    )
    daemon = Daemon(runtime)
    daemon._retention_preview_done = True

    report = await daemon._run_retention_tick()

    assert report is not None and report.dry_run is False
    assert report.queue_done.deleted == 1
    remaining = int(
        await runtime.db.fetch_value("SELECT COUNT(*) FROM queue_messages") or 0
    )
    assert remaining == 0
    runtime.queue = None


async def test_retention_tick_purges_execution_runs_through_the_daemon(
    runtime: Runtime,
) -> None:
    """INV-10's fail-first #3, at the wiring level: the daemon's tick drives
    ``RunsStore.purge_older_than`` (the dead knob's enforcer, finally called).
    ``runtime.runs`` is always a real repository (runtime.py wires it on every
    build), so no mock — the row's absence after one wet tick is the assert."""
    from datetime import UTC, datetime, timedelta

    from paa.storage.relational.database import to_iso

    runtime.settings.retention.dry_run = False
    now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)
    stale = now - timedelta(days=400)
    await runtime.db.execute(
        "INSERT INTO hot_serving_execution_runs "
        "(trace_id, correlation_id, agent_role, modality, permission_mode, started_at, "
        "ended_at, telemetry) VALUES (?, ?, 'worker', 'text', 'auto', ?, ?, '{}')",
        (str(uuid.uuid4()), str(uuid.uuid4()), to_iso(stale), to_iso(stale)),
    )
    await runtime.db.execute(
        "INSERT INTO hot_serving_execution_runs "
        "(trace_id, correlation_id, agent_role, modality, permission_mode, started_at, "
        "ended_at, telemetry) VALUES (?, ?, 'worker', 'text', 'auto', ?, NULL, '{}')",
        (str(uuid.uuid4()), str(uuid.uuid4()), to_iso(stale)),
    )
    daemon = Daemon(runtime)
    daemon._retention_preview_done = True

    report = await daemon._run_retention_tick()

    assert report is not None and report.execution_runs.deleted == 1
    runs = await runtime.db.fetch_all("SELECT ended_at FROM hot_serving_execution_runs")
    assert [row["ended_at"] for row in runs] == [None]  # the unfinished run survived
