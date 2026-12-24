"""The nightly curator: maintenance phases, the wall-clock budget, and the
hardcoded refusal to auto-resolve contradictions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest

from paa.memory.curator import CurationPhase, MemoryCurator
from paa.memory.domains import MemoryDomain
from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database, to_iso, utc_now


@pytest.fixture
def repo(db: Database) -> FactRepository:
    return FactRepository(db)


async def _fact(
    db: Database,
    repo: FactRepository,
    entity: str,
    pred: str,
    val: str,
    *,
    idle_days: float = 0,
    conf: float = 1.0,
) -> str:
    eid = await repo.upsert_entity("project", entity)
    fid = await repo.add_fact(eid, pred, val, confidence=conf)
    if idle_days:
        await db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (to_iso(utc_now() - timedelta(days=idle_days)), fid),
        )
    return fid


class TestDecayPhase:
    async def test_evicts_stale_facts(self, db: Database, repo: FactRepository) -> None:
        await _fact(db, repo, "Alpha", "status", "fresh", idle_days=1)
        await _fact(db, repo, "Beta", "status", "stale", idle_days=3000)

        report = await MemoryCurator(db).run_maintenance()

        assert report.facts_evicted == 1
        assert report.completed_fully


class TestEdgePruning:
    async def test_prunes_weak_edges(self, db: Database, repo: FactRepository) -> None:
        a = await repo.upsert_entity("project", "A")
        b = await repo.upsert_entity("project", "B")
        now = to_iso(utc_now())
        for weight in (0.05, 0.5):
            await db.execute(
                "INSERT INTO hot_serving_relationships "
                "(id, from_entity_id, to_entity_id, rel_type, weight, valid_from) "
                "VALUES (?,?,?,?,?,?)",
                (str(uuid.uuid4()), a, b, "DEPENDS_ON", weight, now),
            )
            # distinct valid_from to satisfy the unique constraint
            now = to_iso(utc_now() + timedelta(microseconds=1))

        report = await MemoryCurator(db).run_maintenance()

        assert report.edges_pruned == 1  # only the 0.05 edge
        remaining = await db.fetch_value("SELECT COUNT(*) FROM hot_serving_relationships")
        assert remaining == 1


class TestConsolidation:
    async def test_exact_duplicates_merge(self, db: Database, repo: FactRepository) -> None:
        """The curator merges duplicates the write path cannot create any more.

        ``add_fact`` collapses an exact duplicate at write time (issue #141),
        so the rows this phase exists to merge are the ones that arrive by
        another route: rows written before that collapse, or by a
        cross-backend import with FK enforcement off. Those are seeded the
        same way the orphan fixture seeds its danglers — raw rows, bypassing
        the repository's write path.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        stamp = to_iso(utc_now())
        original_ids = []
        for confidence in (0.9, 0.7, 0.5):
            fact_id = str(uuid.uuid4())
            original_ids.append(fact_id)
            await db.execute(
                "INSERT INTO hot_serving_active_facts "
                "(id, entity_id, predicate, object_value, initial_confidence, "
                " created_at, last_queried_at) VALUES (?,?,?,?,?,?,?)",
                (fact_id, eid, "status", "active", confidence, stamp, stamp),
            )

        report = await MemoryCurator(db).run_maintenance()

        assert report.duplicates_merged == 2
        survivors = await db.fetch_all(
            "SELECT id, use_count FROM hot_serving_active_facts WHERE superseded_by IS NULL"
        )
        assert len(survivors) == 1
        survivor_id = survivors[0]["id"]
        history = await db.fetch_all(
            "SELECT id, superseded_by FROM hot_serving_active_facts "
            "WHERE id IN (?, ?, ?)",
            tuple(original_ids),
        )
        assert len(history) == 3
        assert {row["id"] for row in history if row["superseded_by"] is None} == {
            survivor_id
        }
        assert {
            row["superseded_by"] for row in history if row["superseded_by"] is not None
        } == {survivor_id}

    async def test_differing_values_are_never_merged(
        self, db: Database, repo: FactRepository
    ) -> None:
        """Same entity+predicate, different value = contradiction, NOT duplicate.
        The curator must leave these for a human (RFC §2.1 agent 9)."""
        eid = await repo.upsert_entity("project", "Alpha")
        await repo.add_fact(eid, "colour", "blue", confidence=0.9)
        await repo.add_fact(eid, "colour", "red", confidence=0.9)

        report = await MemoryCurator(db).run_maintenance()

        assert report.duplicates_merged == 0
        rows = await db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_active_facts WHERE superseded_by IS NULL"
        )
        assert rows == 2, "the curator auto-resolved a contradiction — it must not"

    async def test_the_reinforced_row_survives_the_consolidation(
        self, db: Database, repo: FactRepository
    ) -> None:
        """The write path and the curator keep the same row.

        ``add_fact`` used to reinforce the *oldest* duplicate while this
        phase keeps the *highest-confidence* one, so a re-assertion's
        bump and evidence log landed on a row this phase then retired —
        the reinforcement never reached the live belief. The write path
        now mirrors this phase's order, so after a re-assertion and a
        nightly run the survivor is exactly the row that was reinforced,
        evidence log and all.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        stamp = utc_now()
        old_id, strong_id = str(uuid.uuid4()), str(uuid.uuid4())
        for fact_id, confidence, created in (
            (old_id, 0.5, stamp),
            (strong_id, 0.9, stamp + timedelta(seconds=1)),
        ):
            await db.execute(
                "INSERT INTO hot_serving_active_facts "
                "(id, entity_id, predicate, object_value, initial_confidence, "
                " created_at, last_queried_at) VALUES (?,?,?,?,?,?,?)",
                (fact_id, eid, "status", "active", confidence,
                 to_iso(created), to_iso(created)),
            )

        reinforced = await repo.add_fact(eid, "status", "active", confidence=0.7)
        assert reinforced == strong_id, (
            "the write path reinforced a row this phase would retire"
        )

        report = await MemoryCurator(db).run_maintenance()

        assert report.duplicates_merged == 1
        fact = await repo.get_fact(strong_id)
        assert fact is not None and fact.superseded_by is None, (
            "the curator retired the row the write path reinforced"
        )
        writes = fact.provenance.get("duplicate_writes")
        assert writes and writes[-1]["confidence"] == pytest.approx(0.7), (
            "the re-assertion's evidence must live on the surviving row"
        )

    async def test_cross_domain_duplicates_fold_at_night(
        self, db: Database, repo: FactRepository
    ) -> None:
        """The write path's domain/scope boundary is a write-time choice.

        ``add_fact`` refuses to collapse a differing domain or scope — the
        caller chose that decay regime and applicability boundary on
        purpose. This phase's key is ``(entity, predicate, object)``
        alone, so the nightly run folds such a pair under the broader
        key. That is the documented consequence of the deliberately
        stricter write path — the cross-domain duplicate collapses, but
        only at night — pinned here so the two writers' relationship
        cannot rot undocumented.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        await repo.add_fact(eid, "status", "active", domain=MemoryDomain.SEMANTIC)
        await repo.add_fact(eid, "status", "active", domain=MemoryDomain.EPISODIC)
        assert await repo.count_facts() == 2, "the write path keeps both"

        report = await MemoryCurator(db).run_maintenance()

        assert report.duplicates_merged == 1
        assert await repo.count_facts() == 1, (
            "the nightly key must fold the cross-domain pair the write "
            "path refused to collapse"
        )


class TestOrphans:
    async def test_orphan_sweep_removes_danglers(self, db: Database, repo: FactRepository) -> None:
        """A fact whose entity is gone must be swept.

        The schema's FK is ``ON DELETE CASCADE``, so orphans do not arise
        normally — they only appear from a cross-backend import that did not
        enforce the FK. We reproduce that here by dropping the FK constraint on
        a throwaway connection (``PRAGMA foreign_keys`` only takes effect
        outside a transaction, which the pooled write connection is between
        statements), inserting a dangling fact, then running the sweep.
        """
        import aiosqlite

        orphan_entity = str(uuid.uuid4())
        now = to_iso(utc_now())
        raw = await aiosqlite.connect(db.path, isolation_level=None)
        try:
            await raw.execute("PRAGMA foreign_keys=OFF")
            await raw.execute(
                "INSERT INTO hot_serving_active_facts "
                "(id, entity_id, predicate, object_value, memory_domain, initial_confidence, "
                " importance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), orphan_entity, "p", "v", "semantic", 1.0, 0.5, now, now),
            )
            await raw.commit()
        finally:
            await raw.close()

        report = await MemoryCurator(db).run_maintenance()
        assert report.orphans_removed == 1

    async def test_empty_index_skips_provenanced_facts(
        self, db: Database, repo: FactRepository
    ) -> None:
        """REG1 refined guard: dangling facts that carry provenance
        (source_signal_id, written by the creator for every persisted
        ingestion) are real memory whose *index* is the anomaly — a
        rebuild or truncation in progress — so the empty-index guard must
        skip them instead of wiping the table. Reversal: removing the
        provenance check (or the guard entirely) deletes the fact and
        ``orphans_removed == 0`` fails."""
        import aiosqlite

        orphan_entity = str(uuid.uuid4())
        now = to_iso(utc_now())
        raw = await aiosqlite.connect(db.path, isolation_level=None)
        try:
            await raw.execute("PRAGMA foreign_keys=OFF")
            await raw.execute(
                "INSERT INTO hot_serving_active_facts "
                "(id, entity_id, predicate, object_value, memory_domain, initial_confidence, "
                " importance, source_signal_id, created_at, last_queried_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    str(uuid.uuid4()),
                    orphan_entity,
                    "p",
                    "v",
                    "semantic",
                    1.0,
                    0.5,
                    str(uuid.uuid4()),
                    now,
                    now,
                ),
            )
            await raw.commit()
        finally:
            await raw.close()

        report = await MemoryCurator(db).run_maintenance()
        assert report.orphans_removed == 0
        assert await db.fetch_value("SELECT COUNT(*) FROM hot_serving_active_facts") == 1


class TestInjectedFloorForwarding:
    async def test_injected_settings_floor_reaches_the_sweep(
        self, db: Database, repo: FactRepository
    ) -> None:
        """R-W3-002: a MemoryCurator built with injected settings must
        sweep at *those* settings' explicit floor, not the global
        singleton's. The global env carries no explicit floor here, so
        pre-fix (no forwarding, sweeper reads global) the 0.4 semantic
        fact survives at the per-domain 0.30 floor and this test fails."""
        from paa.config import MemorySettings

        await _fact(db, repo, "Alpha", "status", "fresh", conf=0.4)

        report = await MemoryCurator(
            db, settings=MemorySettings(prune_confidence_floor=0.5)
        ).run_maintenance()
        assert report.facts_evicted == 1


class TestBudget:
    async def test_budget_stops_the_pass_between_phases(
        self, db: Database, repo: FactRepository
    ) -> None:
        """A zero-length budget must stop before any phase runs and record where."""
        report = await MemoryCurator(db).run_maintenance(budget_seconds=0.0)
        assert not report.completed_fully
        assert report.stopped_early_at is CurationPhase.DECAY
        assert report.completed_phases == []

    async def test_resume_from_a_later_phase(self, db: Database, repo: FactRepository) -> None:
        report = await MemoryCurator(db).run_maintenance(start_phase=CurationPhase.ANALYZE)
        assert CurationPhase.ANALYZE in report.completed_phases
        assert CurationPhase.DECAY not in report.completed_phases


class TestNaiveNowRefused:
    async def test_a_naive_now_is_refused_at_the_door(self, db: Database) -> None:
        """A naive ``now`` never reaches the phases.

        It would otherwise crash mid-sweep as a raw ``TypeError`` (the naive
        minus aware subtraction inside ``decay.idle_days``) and *again*
        inside ``CurationReport.summary()``'s ``finished_at - started_at``
        subtraction — which sits outside the per-phase guards. The pass
        validates both sides of that subtraction before any phase runs, with
        the same ``ValueError`` the decay layer raises.
        """
        with pytest.raises(ValueError, match="now must be timezone-aware"):
            await MemoryCurator(db).run_maintenance(now=datetime(2026, 1, 1))


class _PreviewVectors:
    """Vector-store double for the reconcile preview: counts, never deletes.

    ``count`` mirrors the daemon suite's fake (a non-empty collection) so the
    phase's empty-store guard never short-circuits the preview path under
    test; ``retain_only`` records calls so a test can prove a preview tick
    never reached the write hook.
    """

    def __init__(self, stale: int) -> None:
        self.stale = stale
        self.count_stale_live: set[str] | None = None
        self.retain_only_calls: int = 0

    async def count(self, name: str) -> int:
        return 2

    async def count_stale(self, name: str, live: set[str]) -> int:
        self.count_stale_live = set(live)
        return self.stale

    async def retain_only(self, name: str, live: set[str]) -> int:
        self.retain_only_calls += 1
        return self.stale


class TestReconcilePreview:
    """Issue #91: the reconcile phase previews its drop volume in dry run.

    The dry-run preview must report the number of points a deleting pass
    would drop — through the store's read-only ``count_stale`` hook — like
    every other delete phase, instead of silently reporting 0.
    """

    async def test_dry_run_reports_the_would_drop_count(
        self, db: Database, repo: FactRepository
    ) -> None:
        fid = await _fact(db, repo, "PreviewLive", "status", "indexed")
        await db.execute(
            "UPDATE hot_serving_active_facts SET embedding_status = 'indexed' "
            "WHERE id = ?",
            (fid,),
        )

        fake = _PreviewVectors(stale=3)
        report = await MemoryCurator(db, vector_store=fake).run_maintenance(dry_run=True)

        assert report.vectors_reconciled == 3
        assert fake.retain_only_calls == 0  # a preview deletes nothing
        assert fake.count_stale_live is not None and fid in fake.count_stale_live

    async def test_the_live_set_excludes_superseded_and_unindexed_facts(
        self, db: Database, repo: FactRepository
    ) -> None:
        """Preview and delete share one live-set query; pin its shape so the
        two halves cannot drift apart."""
        live = await _fact(db, repo, "Live", "status", "indexed")
        superseded = await _fact(db, repo, "Chain", "status", "old")
        pending = await _fact(db, repo, "Pending", "status", "queued")
        await db.execute(
            "UPDATE hot_serving_active_facts SET embedding_status = 'indexed' "
            "WHERE id IN (?, ?)",
            (live, superseded),
        )
        await db.execute(
            "UPDATE hot_serving_active_facts SET superseded_by = ? WHERE id = ?",
            (live, superseded),
        )

        fake = _PreviewVectors(stale=0)
        await MemoryCurator(db, vector_store=fake).run_maintenance(dry_run=True)

        assert fake.count_stale_live is not None
        assert live in fake.count_stale_live
        assert superseded not in fake.count_stale_live
        assert pending not in fake.count_stale_live

    async def test_a_store_without_count_stale_previews_as_zero(
        self, db: Database, repo: FactRepository
    ) -> None:
        """A store from before the count_stale hook degrades, not errors:
        the preview reports 0 and the pass still completes (an out-of-tree
        ``VectorStore`` implementor must not gain a failing maintenance pass).
        """

        class _OldContractVectors:
            async def count(self, name: str) -> int:
                return 2

            async def retain_only(self, name: str, live: set[str]) -> int:
                return 1

        report = await MemoryCurator(
            db, vector_store=_OldContractVectors()
        ).run_maintenance(dry_run=True)

        assert report.vectors_reconciled == 0
        assert report.completed_fully

    async def test_a_store_outage_during_preview_is_best_effort(
        self, db: Database, repo: FactRepository
    ) -> None:
        """A store outage during preview degrades to no report; the pass
        completes fully so the maintenance loop advances.

        The daemon only marks the preview done when the pass completed
        fully, so an error here would brick every later delete phase —
        the loop would stay in preview forever. Degrade is the contract,
        the deleting pass's own best-effort guarantee applied to the
        preview tick.
        """

        class _ExplodingVectors:
            async def count(self, name: str) -> int:
                raise RuntimeError("store unreachable")

        report = await MemoryCurator(
            db, vector_store=_ExplodingVectors()
        ).run_maintenance(dry_run=True)

        assert report.errors == 0
        assert report.vectors_reconciled == 0
        assert CurationPhase.RECONCILE_VECTORS in report.completed_phases


class TestRobustness:
    async def test_a_failing_phase_does_not_abort_the_pass(
        self, db: Database, repo: FactRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        curator = MemoryCurator(db)

        async def boom(report, *, now):
            raise RuntimeError("phase exploded")

        monkeypatch.setattr(curator, "_phase_prune_edges", boom)
        report = await curator.run_maintenance()

        assert report.errors == 1
        assert not report.completed_fully
        # Later phases still ran despite the one failure.
        assert CurationPhase.ANALYZE in report.completed_phases
