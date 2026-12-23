"""The contradiction protocol's human tie-break: resolve() must materialise.

WS-M10 (P2): ``resolve()`` for ``"challenger"``/``"both"`` used to record the
human's decision without applying it — the incumbent stayed live at its
degraded 0.2 and the winning belief did not exist at all (quarantine writes
nothing). Every documented outcome now writes memory in the same transaction
that stamps the buffer row resolved, and the tests below pin each outcome.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from paa.memory.contradiction import ContradictionDetector
from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database, to_iso, utc_now


@pytest.fixture
def detector(db: Database) -> ContradictionDetector:
    return ContradictionDetector(db)


@pytest.fixture
def repo(db: Database) -> FactRepository:
    return FactRepository(db)


async def _quarantined_pair(
    db: Database, detector: ContradictionDetector, repo: FactRepository
) -> tuple[str, str, str]:
    """One entity, one incumbent fact, one quarantined challenger.

    Mirrors the shape the creator's ``_detect_conflicts`` produces: the
    incumbent row is read from the hot table, the challenger snapshot is
    the dict ``_challenger_of`` writes (id None, snapshot values, explicit
    importance), and ``quarantine`` degrades the incumbent and writes the
    buffer row.
    """
    eid = await repo.upsert_entity("concept", "Alpha")
    incumbent_id = await repo.add_fact(eid, "colour", "blue", confidence=0.95)
    row = await db.fetch_one(
        "SELECT id, entity_id, predicate, object_value, initial_confidence, "
        "memory_domain FROM hot_serving_active_facts WHERE id = ?",
        (incumbent_id,),
    )
    incumbent = dict(row)
    challenger = {
        "id": None,
        "entity_id": eid,
        "predicate": "colour",
        "object_value": "red",
        "memory_domain": "semantic",
        "confidence": 0.70,
        "initial_confidence": 0.70,
        "importance": 0.30,
        "provenance": {"extractor": "llm", "signal_id": "sig-1"},
    }
    assessment = detector.assess(incumbent, challenger, similarity=1.0, value_divergence=1.0)
    assert assessment.is_conflict
    buffer_id = await detector.quarantine(assessment)
    return buffer_id, incumbent_id, eid


class TestResolveMaterialises:
    async def test_challenger_resolution_writes_the_challenger_and_supersedes(
        self, db: Database, detector: ContradictionDetector, repo: FactRepository
    ) -> None:
        buffer_id, incumbent_id, eid = await _quarantined_pair(db, detector, repo)

        await detector.resolve(buffer_id, "challenger")

        # The winner exists now — before the fix, resolve() wrote nothing
        # and memory kept only the degraded incumbent.
        challenger_id = (await repo.supersession_chain(incumbent_id))[-1]
        assert challenger_id != incumbent_id
        fact = await repo.get_fact(challenger_id)
        assert fact is not None
        assert (fact.entity_id, fact.predicate, fact.object_value) == (eid, "colour", "red")
        assert fact.initial_confidence == pytest.approx(0.70)
        assert fact.importance == pytest.approx(0.30)
        assert fact.domain == "semantic"
        assert fact.provenance["extractor"] == "llm"
        # The incumbent lost: superseded (chain walkable), never deleted.
        assert await repo.supersession_chain(incumbent_id) == [incumbent_id, challenger_id]
        live = await repo.query_facts(entity_id=eid)
        assert [f.object_value for f in live] == ["red"]
        # The buffer row is resolved and leaves open_conflicts.
        row = await db.fetch_one(
            "SELECT resolution, resolved_at FROM hot_serving_unresolved_buffer WHERE id = ?",
            (buffer_id,),
        )
        assert row["resolution"] == "challenger"
        assert row["resolved_at"] is not None
        assert await detector.open_conflicts() == []

    async def test_both_resolution_restores_incumbent_and_writes_challenger(
        self, db: Database, detector: ContradictionDetector, repo: FactRepository
    ) -> None:
        buffer_id, incumbent_id, eid = await _quarantined_pair(db, detector, repo)

        await detector.resolve(buffer_id, "both")

        # The human attested both statements: the incumbent is live at its
        # restored confidence and the challenger is written alongside it.
        row = await db.fetch_one(
            "SELECT initial_confidence, superseded_by FROM hot_serving_active_facts "
            "WHERE id = ?",
            (incumbent_id,),
        )
        # The restore writes the confidence the incumbent was recorded with
        # (0.95), not a blanket 0.9 — the quarantine degraded copy is not the
        # number the resolve puts back.
        assert row["initial_confidence"] == pytest.approx(0.95)
        assert row["superseded_by"] is None
        live = {f.object_value for f in await repo.query_facts(entity_id=eid)}
        assert live == {"blue", "red"}

    async def test_incumbent_resolution_writes_no_challenger(
        self, db: Database, detector: ContradictionDetector, repo: FactRepository
    ) -> None:
        buffer_id, incumbent_id, _ = await _quarantined_pair(db, detector, repo)

        await detector.resolve(buffer_id, "incumbent")

        fact = await repo.get_fact(incumbent_id)
        assert fact is not None
        assert fact.initial_confidence == pytest.approx(0.95)
        assert await db.fetch_value("SELECT COUNT(*) FROM hot_serving_active_facts") == 1

    async def test_neither_resolution_deletes_incumbent_and_writes_no_challenger(
        self, db: Database, detector: ContradictionDetector, repo: FactRepository
    ) -> None:
        buffer_id, incumbent_id, _ = await _quarantined_pair(db, detector, repo)

        await detector.resolve(buffer_id, "neither")

        assert await repo.get_fact(incumbent_id) is None
        assert await db.fetch_value("SELECT COUNT(*) FROM hot_serving_active_facts") == 0

    async def test_unknown_resolution_is_refused(self, detector: ContradictionDetector) -> None:
        with pytest.raises(ValueError, match="resolution must be one of"):
            await detector.resolve(str(uuid.uuid4()), "coin-flip")

    async def test_unknown_buffer_id_is_refused(self, detector: ContradictionDetector) -> None:
        with pytest.raises(KeyError, match="no unresolved conflict"):
            await detector.resolve(str(uuid.uuid4()), "incumbent")


class TestDecayAwareAssessment:
    async def test_old_unused_incumbent_uses_effective_not_initial_confidence(
        self,
        db: Database,
        detector: ContradictionDetector,
        repo: FactRepository,
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Old belief")
        incumbent_id = await repo.add_fact(
            entity_id, "status", "legacy", confidence=0.95
        )
        now = utc_now()
        last_queried = now - timedelta(days=1000)
        await db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (to_iso(last_queried), incumbent_id),
        )

        [incumbent] = await detector.find_incumbents(
            entity_id, "status", "current", now=now
        )

        assert incumbent["initial_confidence"] == pytest.approx(0.95)
        assert incumbent["confidence"] < 0.2
        assessment = detector.assess(
            incumbent,
            {"confidence": 0.70, "entity_id": entity_id, "predicate": "status"},
            similarity=1.0,
            value_divergence=1.0,
        )
        # C0-only scoring would exceed 0.75 and quarantine this challenger.
        assert not assessment.is_conflict
        assert assessment.score < 0.75

    async def test_find_incumbents_returns_parsed_provenance(
        self, detector: ContradictionDetector, repo: FactRepository
    ) -> None:
        """The incumbent's provenance arrives parsed, not as raw column text.

        The creator's sentence-pair threshold keys on which extractor rule
        wrote *either* side of a pair, so the incumbent's half must carry the
        same dict shape the challenger's half carries. A fact with no
        provenance contributes an empty dict, never a JSON string or None.
        """
        eid = await repo.upsert_entity("concept", "Alpha")
        sentence_id = await repo.add_fact(
            eid,
            "colour",
            "blue",
            confidence=0.60,
            provenance={"extractor": "rule_based", "rule": "sentence"},
        )
        bare_id = await repo.add_fact(eid, "shape", "round", confidence=0.90)

        [sentence] = await detector.find_incumbents(eid, "colour", "red")
        assert sentence["id"] == sentence_id
        assert sentence["provenance"] == {
            "extractor": "rule_based",
            "rule": "sentence",
        }

        [bare] = await detector.find_incumbents(eid, "shape", "square")
        assert bare["id"] == bare_id
        assert bare["provenance"] == {}

