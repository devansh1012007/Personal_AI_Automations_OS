"""Daemon maintenance loop drives MemoryCurator (C04 / T-004, test T05).

Proves one daemon maintenance tick runs all curator phases — decay,
prune-edges, consolidate, orphans, reconcile-vectors, analyze — under the
existing curation budget, instead of a bare DecaySweeper sweep. Also pins
the R3 degrade rules: curator construction failure falls back to the sweep,
while a run_maintenance failure propagates (no silent double-run), and a
None vector store still allows the sweep.

Reversal: reverting the daemon to bare DecaySweeper.sweep() makes
test_maintenance_tick_drives_all_curator_phases fail (consolidate / edges /
orphans / reconcile never run via the tick).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.daemon import Daemon
from paa.memory.curator import CurationPhase
from paa.memory.facts import FactRepository
from paa.runtime import Runtime
from paa.storage.relational.database import to_iso, utc_now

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
    repo = FactRepository(rt.db)
    eid = await repo.upsert_entity("project", entity)
    fid = await repo.add_fact(eid, "status", "stale", confidence=1.0)
    await rt.db.execute(
        "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
        (to_iso(utc_now() - timedelta(days=3000)), fid),
    )
    return fid


async def _weak_plus_strong_edges(rt: Runtime) -> None:
    repo = FactRepository(rt.db)
    a = await repo.upsert_entity("project", "EdgeA")
    b = await repo.upsert_entity("project", "EdgeB")
    stamp = to_iso(utc_now())
    for weight in (0.05, 0.5):
        await rt.db.execute(
            "INSERT INTO hot_serving_relationships "
            "(id, from_entity_id, to_entity_id, rel_type, weight, valid_from) "
            "VALUES (?,?,?,?,?,?)",
            (str(uuid.uuid4()), a, b, "DEPENDS_ON", weight, stamp),
        )
        stamp = to_iso(utc_now() + timedelta(microseconds=1))


async def _duplicates(rt: Runtime) -> None:
    """Two identical fact rows, written past the repository's write path.

    ``add_fact`` collapses an exact duplicate at write time (issue #141), so
    the rows the curator's consolidation phase exists to merge are seeded raw
    — the shape a legacy install or a cross-backend import leaves behind.
    """
    repo = FactRepository(rt.db)
    eid = await repo.upsert_entity("project", "DupEntity")
    stamp = to_iso(utc_now())
    for confidence in (0.9, 0.7):
        await rt.db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " created_at, last_queried_at) VALUES (?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), eid, "status", "active", confidence, stamp, stamp),
        )


async def _orphan(rt: Runtime) -> None:
    """Insert one fact whose entity does not exist (FK disabled)."""
    import aiosqlite

    orphan_entity = str(uuid.uuid4())
    now = to_iso(utc_now())
    path = rt.db.path
    raw = await aiosqlite.connect(path, isolation_level=None)
    try:
        await raw.execute("PRAGMA foreign_keys=OFF")
        await raw.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, memory_domain, "
            "initial_confidence, importance, created_at, last_queried_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (str(uuid.uuid4()), orphan_entity, "p", "v", "semantic", 1.0, 0.5, now, now),
        )
        await raw.commit()
    finally:
        await raw.close()


class _FakeVectors:
    """Vector-store double for reconcile: counts in preview, deletes for real.

    Both shipped backends implement the contract's ``retain_only`` /
    ``count_stale`` pair (2026-12-19), so this double keeps the daemon suite
    free of a real store while asserting the wiring: a preview tick reads
    ``count_stale`` and never calls ``retain_only``; a deleting tick calls
    ``retain_only`` with the live fact ids. The no-hook degrade stays pinned
    separately by ``test_maintenance_tick_without_retain_only_skips_reconcile``.
    """

    def __init__(self, stale: int = 1) -> None:
        self.stale = stale
        self.last_live: set[str] | None = None
        self.last_preview_live: set[str] | None = None
        self.retain_only_calls: int = 0
        self.count_stale_calls: int = 0

    async def count(self, name: str) -> int:
        return 2

    async def count_stale(self, name: str, live: set[str]) -> int:
        self.count_stale_calls += 1
        self.last_preview_live = set(live)
        return self.stale

    async def retain_only(self, name: str, live: set[str]) -> int:
        self.retain_only_calls += 1
        self.last_live = set(live)
        return self.stale


async def test_maintenance_tick_drives_all_curator_phases(runtime: Runtime) -> None:
    """T05: one tick runs decay + prune + consolidate + orphans + reconcile + analyze."""
    await _stale_fact(runtime, "StaleEntity")
    await _weak_plus_strong_edges(runtime)
    await _duplicates(runtime)
    await _orphan(runtime)

    # One indexed fact so reconcile has a live set to retain.
    repo = FactRepository(runtime.db)
    eid = await repo.upsert_entity("project", "IndexedEntity")
    fid = await repo.add_fact(eid, "status", "indexed", confidence=1.0)
    await runtime.db.execute(
        "UPDATE hot_serving_active_facts SET embedding_status = 'indexed' WHERE id = ?",
        (fid,),
    )

    fake = _FakeVectors()
    runtime.vector_store = fake
    daemon = Daemon(runtime)
    # Skip the first-tick dry-run preview so this test exercises the full
    # deleting pass; preview behavior is pinned by
    # test_first_tick_is_preview_then_deletes.
    daemon._curate_preview_done = True

    report = await daemon._run_curation_tick()

    assert report is not None
    assert report.completed_fully
    assert set(report.completed_phases) == set(CurationPhase)
    assert report.facts_evicted == 1
    assert report.edges_pruned == 1
    assert report.duplicates_merged == 1
    assert report.orphans_removed == 1
    assert report.vectors_reconciled == 1
    assert fake.last_live is not None and fid in fake.last_live
    # Resume state is cleared after a full pass.
    assert daemon._curate_next_phase is None


async def test_maintenance_tick_works_without_vector_store(runtime: Runtime) -> None:
    """Daemon boots and ticks with vector_store=None (degraded reconcile)."""
    assert runtime.vector_store is None
    await _stale_fact(runtime, "NoVectorStale")
    daemon = Daemon(runtime)
    # Skip preview so this test exercises the full deleting pass.
    daemon._curate_preview_done = True

    report = await daemon._run_curation_tick()

    assert report is not None
    assert report.facts_evicted == 1
    assert report.vectors_reconciled == 0
    assert CurationPhase.RECONCILE_VECTORS in report.completed_phases


async def test_maintenance_tick_falls_back_to_sweep_when_curator_construction_fails(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Construction failure degrades to the sweep, honouring preview.

    R-W4-001: the fallback sweeps dry-run on the first tick (stale fact
    remains) and consumes the preview after that successful fallback, so
    the second real fallback tick deletes. Two real ticks are driven (no
    manual flag flip); the stale first-tick-deletes expectation encoded the
    pre-R-W2-D-01 bug.
    """
    stale_id = await _stale_fact(runtime, "FallbackStale")

    import paa.memory.curator as curator_mod

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("curator wiring exploded")

    monkeypatch.setattr(curator_mod, "MemoryCurator", _boom)
    daemon = Daemon(runtime)

    report = await daemon._run_curation_tick()

    assert report is None
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 1  # preview tick: nothing deleted
    assert daemon._curate_preview_done is True

    report = await daemon._run_curation_tick()

    assert report is None
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 0  # preview consumed: fallback deletes


async def test_maintenance_tick_propagates_curator_error_without_fallback(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run_maintenance error propagates (loop logs it) — no double sweep."""
    stale_id = await _stale_fact(runtime, "NoDoubleRunStale")

    import paa.memory.curator as curator_mod

    real_curator = curator_mod.MemoryCurator

    class _Exploding(real_curator):  # type: ignore[misc]
        async def run_maintenance(self, **kwargs: Any) -> Any:
            raise RuntimeError("maintenance exploded")

    monkeypatch.setattr(curator_mod, "MemoryCurator", _Exploding)
    daemon = Daemon(runtime)

    with pytest.raises(RuntimeError, match="maintenance exploded"):
        await daemon._run_curation_tick()

    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 1  # no fallback sweep double-ran


async def test_maintenance_tick_uses_configured_budget_and_resume_phase(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Budget comes from settings (2.0h -> 7200s); resume threads start_phase."""
    import paa.memory.curator as curator_mod
    from paa.memory.curator import CurationReport

    captured: dict[str, Any] = {}

    class _Capturing(real := curator_mod.MemoryCurator):  # type: ignore[misc]
        async def run_maintenance(self, **kwargs: Any) -> Any:
            captured.update(kwargs)
            return CurationReport(
                started_at=utc_now(),
                finished_at=utc_now(),
                stopped_early_at=CurationPhase.PRUNE_EDGES,
            )

    monkeypatch.setattr(curator_mod, "MemoryCurator", _Capturing)
    daemon = Daemon(runtime)
    daemon._curate_next_phase = CurationPhase.ANALYZE

    report = await daemon._run_curation_tick()

    assert captured["budget_seconds"] == pytest.approx(7200.0)
    assert captured["start_phase"] is CurationPhase.ANALYZE
    assert report is not None
    assert daemon._curate_next_phase is CurationPhase.PRUNE_EDGES
    assert captured["dry_run"] is True  # first tick previews


async def test_first_tick_is_preview_then_deletes(runtime: Runtime) -> None:
    """REV R-W2-002: the first tick previews (no deletes), the next deletes."""
    stale_id = await _stale_fact(runtime, "PreviewStale")
    await _weak_plus_strong_edges(runtime)
    # One indexed fact so the reconcile preview has a live set to count from.
    repo = FactRepository(runtime.db)
    eid = await repo.upsert_entity("project", "PreviewIndexed")
    fid = await repo.add_fact(eid, "status", "indexed", confidence=1.0)
    await runtime.db.execute(
        "UPDATE hot_serving_active_facts SET embedding_status = 'indexed' WHERE id = ?",
        (fid,),
    )

    fake = _FakeVectors(stale=1)
    runtime.vector_store = fake
    daemon = Daemon(runtime)
    # Weak edge would be pruned by a full tick.

    preview = await daemon._run_curation_tick()

    assert preview is not None
    # Preview reports would-delete counts for every delete phase — reconcile
    # included (issue #91) — but deletes nothing.
    assert preview.facts_evicted >= 1
    assert preview.edges_pruned >= 1
    assert preview.vectors_reconciled == 1
    assert fake.retain_only_calls == 0  # a preview must not delete vectors
    assert fake.count_stale_calls == 1
    assert fake.last_preview_live is not None and fid in fake.last_preview_live
    assert daemon._curate_preview_done is True
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 1
    weak = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_relationships WHERE weight < 0.10"
    )
    assert weak == 1

    real = await daemon._run_curation_tick()

    assert real is not None
    # The deleting tick reconciles what the preview counted.
    assert real.vectors_reconciled == 1
    assert fake.retain_only_calls == 1
    assert fake.last_live is not None and fid in fake.last_live
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 0
    weak = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_relationships WHERE weight < 0.10"
    )
    assert weak == 0


async def test_orphan_purge_skips_when_entity_index_empty(runtime: Runtime) -> None:
    """REV R-W2-004 as refined in the W3 pass: the empty-index guard only
    skips provenanced facts; provenance-less import dust is swept.

    This test inserts a dangling fact with NULL ``source_signal_id`` (import
    dust, matching the raw insert below) against an empty entity index. Under
    the refined guard (``curator.py::_phase_orphans``) ``provenanced == 0`` so
    the guard does not skip and the orphan IS removed. The provenanced-skip
    leg is owned by ``test_curator.test_empty_index_skips_provenanced_facts``;
    this test keeps the swept leg at daemon-suite scope rather than being
    deleted, because the daemon suite is where the pre-refinement behaviour
    was pinned and a reader of the old assertion deserves the delta in place.
    """
    import aiosqlite

    from paa.memory.curator import MemoryCurator

    orphan_entity = str(uuid.uuid4())
    now = to_iso(utc_now())
    path = runtime.db.path
    raw = await aiosqlite.connect(path, isolation_level=None)
    try:
        await raw.execute("PRAGMA foreign_keys=OFF")
        fact_id = str(uuid.uuid4())
        await raw.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, memory_domain, "
            "initial_confidence, importance, created_at, last_queried_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (fact_id, orphan_entity, "p", "v", "semantic", 1.0, 0.5, now, now),
        )
        await raw.commit()
    finally:
        await raw.close()

    assert await runtime.db.fetch_value("SELECT COUNT(*) FROM hot_serving_entity_index") == 0
    report = await MemoryCurator(runtime.db).run_maintenance()
    assert report.orphans_removed == 1
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (fact_id,)
    )
    assert remaining == 0


async def test_import_failure_falls_back_to_sweep(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REV R-W2-003 + R-W4-001: an importer failure still degrades to the
    fallback sweep, honouring preview (first tick previews, second deletes).
    """
    import sys
    import types

    stale_id = await _stale_fact(runtime, "ImportFailStale")

    class _FailingModule(types.ModuleType):
        def __getattr__(self, name: str) -> Any:
            raise ImportError("curator module broken")

    fake = _FailingModule("paa.memory.curator")
    monkeypatch.setitem(sys.modules, "paa.memory.curator", fake)
    daemon = Daemon(runtime)

    report = await daemon._run_curation_tick()

    assert report is None
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 1  # preview tick: nothing deleted
    assert daemon._curate_preview_done is True

    report = await daemon._run_curation_tick()

    assert report is None
    remaining = await runtime.db.fetch_value(
        "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?", (stale_id,)
    )
    assert remaining == 0  # preview consumed: fallback deletes


async def test_daemon_loop_survives_exploding_curator(runtime: Runtime) -> None:
    """TREV P1: the maintenance loop retries when the tick raises."""
    import asyncio

    daemon = Daemon(runtime, maintenance_interval=0.01)
    calls = 0

    async def _exploding() -> Any:
        nonlocal calls
        calls += 1
        raise RuntimeError("maintenance exploded")

    daemon._run_curation_tick = _exploding  # type: ignore[method-assign]
    task = asyncio.create_task(daemon._maintenance_loop())
    try:
        # F16: poll for liveness instead of sleeping one fixed window — a
        # loaded runner could starve the loop past a fixed sleep and fail
        # ``calls >= 2`` spuriously. ASYNC110 is deliberate: no Event exists
        # to await (the counter is bumped by the supervised loop itself), so
        # a bounded busy poll with a generous deadline is the only available
        # liveness signal here.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        while calls < 2 and loop.time() < deadline:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        assert calls >= 2
        assert not task.done()
    finally:
        daemon._stop.set()
        await asyncio.wait_for(task, timeout=1.0)


async def test_maintenance_tick_without_retain_only_skips_reconcile(
    runtime: Runtime,
) -> None:
    """A store lacking the retain_only hook completes with 0 reconciled."""

    class _NoHookVectors:
        async def count(self, name: str) -> int:
            return 1

    await _stale_fact(runtime, "NoHookStale")
    runtime.vector_store = _NoHookVectors()
    daemon = Daemon(runtime)
    daemon._curate_preview_done = True

    report = await daemon._run_curation_tick()

    assert report is not None
    assert report.vectors_reconciled == 0
    assert set(report.completed_phases) == set(CurationPhase)


async def test_zero_budget_first_tick_resumes_on_second(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real 0.0-budget tick stops at phase one; the next tick resumes there."""
    import paa.memory.curator as curator_mod

    real_curator = curator_mod.MemoryCurator
    first_calls = 0

    class _FirstZero(real_curator):  # type: ignore[misc]
        async def run_maintenance(self, **kwargs: Any) -> Any:
            nonlocal first_calls
            first_calls += 1
            if first_calls == 1:
                kwargs["budget_seconds"] = 0.0
            return await super().run_maintenance(**kwargs)

    monkeypatch.setattr(curator_mod, "MemoryCurator", _FirstZero)
    daemon = Daemon(runtime)
    # First tick previews; keep preview but force the zero budget.
    first = await daemon._run_curation_tick()
    assert first is not None
    assert first.stopped_early_at is CurationPhase.DECAY
    assert daemon._curate_next_phase is CurationPhase.DECAY

    daemon._curate_preview_done = True
    second = await daemon._run_curation_tick()
    assert second is not None
    assert second.completed_fully
    assert daemon._curate_next_phase is None


async def test_fallback_sweep_forwards_injected_explicit_floor(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    """FINAL-02: the fallback sweep reads the injected runtime floor, not
    the global singleton.

    The curator path forwards ``settings.explicit_prune_floor()`` (curator.py);
    the daemon fallback built a bare ``DecaySweeper(db)`` and read the floor
    from ``get_settings().memory`` (decay.py). With an injected runtime
    Settings whose explicit floor differs from the global, the fallback tick
    would silently evict a different set. Reversal: removing the explicit
    forward in daemon.py makes the spy capture no floor kwarg and fails.
    """
    import paa.memory.curator as curator_mod
    import paa.memory.decay as decay_mod
    from paa.config import MemorySettings

    runtime.settings.memory = MemorySettings(prune_confidence_floor=0.9)
    assert runtime.settings.memory.explicit_prune_floor() == 0.9

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("curator wiring exploded")

    monkeypatch.setattr(curator_mod, "MemoryCurator", _boom)
    captured: dict[str, Any] = {}
    real_sweeper = decay_mod.DecaySweeper

    class _Spy(real_sweeper):  # type: ignore[misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            captured.update(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(decay_mod, "DecaySweeper", _Spy)
    await _stale_fact(runtime, "FloorFallback")
    daemon = Daemon(runtime)
    assert await daemon._run_curation_tick() is None
    assert captured.get("prune_confidence_floor") == 0.9


async def test_curator_forwards_injected_explicit_floor(
    runtime: Runtime,
) -> None:
    """FINAL-02 companion: the curator path keeps forwarding the injected
    floor (pinned at the same time as the fallback fix so both ticks read
    one source). Reversal: dropping the forward in curator.py leaves
    ``_prune_floor`` at the global value (0.9 here differs from any global
    default the fixture sets) and fails.
    """
    from paa.config import MemorySettings
    from paa.memory.curator import MemoryCurator

    curator = MemoryCurator(
        runtime.db, settings=MemorySettings(prune_confidence_floor=0.9)
    )
    assert curator._sweeper._prune_floor == 0.9


class TestDispatchReapsExpiredClaims:
    """F01/F06/F07: the dispatch cycle reaps expired claims so a claim
    stranded by a dead consumer is redelivered (not lost, not a phantom
    ``depth()`` row), and a claimed message with a missing correlation_id is
    nacked into the dead-letter store instead of silently acked.

    Reversal: removing the ``reclaim_expired`` call from ``_claim_and_run``
    strands the lapsed claim forever (pass 1 then claims nothing, attempts
    stay 0); removing the no-cid nack turns pass 1 into a silent ack (status
    ``done``, never ``dead``).
    """

    async def test_stranded_claim_is_reclaimed_and_dead_lettered(
        self, runtime: Runtime
    ) -> None:
        from paa.storage.queue.base import StreamName
        from paa.storage.queue.sqlite_backend import SqliteMessageQueue

        queue = SqliteMessageQueue(runtime.db)
        runtime.queue = queue
        daemon = Daemon(runtime)

        # A real message whose payload carries no correlation_id: the daemon
        # cannot run it, so the dispatch loop must nack it into the DLQ.
        msg = await queue.enqueue(StreamName.ORCHESTRATOR_CORE, {})

        # Strand it as an expired claim — the state a crashed consumer leaves.
        claimed = await queue.claim(StreamName.ORCHESTRATOR_CORE, "ghost")
        assert [m.id for m in claimed] == [msg.id]
        await runtime.db.execute(
            "UPDATE queue_messages SET visible_after = ? WHERE id = ?",
            (to_iso(utc_now() - timedelta(seconds=3600)), msg.id),
        )

        # Pass 1: the reap returns the lapsed claim to ready (attempts 1),
        # the same pass re-claims it, and the missing correlation_id nacks it
        # (attempts 2) — never a silent ack.
        assert await daemon._claim_and_run() == 1
        row = await runtime.db.fetch_one(
            "SELECT status, attempts FROM queue_messages WHERE id = ?", (msg.id,)
        )
        assert row is not None
        assert row["status"] == "ready"
        assert row["attempts"] == 2

        # Pass 2: re-claimed and nacked again — the attempt budget is
        # exhausted and the message parks in the dead-letter store.
        assert await daemon._claim_and_run() == 1
        row = await runtime.db.fetch_one(
            "SELECT status, attempts FROM queue_messages WHERE id = ?", (msg.id,)
        )
        assert row is not None
        assert row["status"] == "dead"
        assert row["attempts"] == 3
        dead = await queue.dead_letters(StreamName.ORCHESTRATOR_CORE)
        assert [m.id for m in dead] == [msg.id]

    async def test_a_failed_run_nacks_with_a_deferring_retry_delay(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F07: a deterministically failing task is not re-claimed and
        fully re-run back-to-back at zero delay.

        The failure path's nack carries a ``retry_delay_seconds`` grown from
        the claim snapshot's attempts field, so the failed message returns
        to ``ready`` with a ``visible_after`` strictly in the future — the
        very next dispatch pass finds nothing claimable. Reversal: dropping
        the delay (the old bare ``nack(msg.id, ...)``) leaves the message
        immediately visible again, and a dead-letter-bound task burns its
        attempt budget in one hot loop.
        """
        from paa.storage.queue.base import StreamName
        from paa.storage.queue.sqlite_backend import SqliteMessageQueue

        queue = SqliteMessageQueue(runtime.db)
        runtime.queue = queue
        daemon = Daemon(runtime)

        msg = await queue.enqueue(
            StreamName.ORCHESTRATOR_CORE, {"correlation_id": str(uuid.uuid4())}
        )

        async def deterministic_failure(correlation_id: Any) -> None:
            raise RuntimeError("this task always fails")

        monkeypatch.setattr(runtime, "run", deterministic_failure)

        assert await daemon._claim_and_run() == 1
        row = await runtime.db.fetch_one(
            "SELECT status, attempts, visible_after FROM queue_messages WHERE id = ?",
            (msg.id,),
        )
        assert row is not None
        assert row["status"] == "ready"
        assert row["attempts"] == 1
        deferred = datetime.fromisoformat(row["visible_after"])
        assert deferred > utc_now(), (
            "the failed task is visible again immediately — the nack rode "
            "no retry delay, so a dead-letter-bound task hot-loops"
        )
        # And the backoff window is honoured: nothing to claim right now.
        assert await queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon") == []
