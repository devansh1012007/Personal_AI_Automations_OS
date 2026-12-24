"""The keyword search's case fold — stored and queried the same way (issue #95).

``search_facts_by_text`` used to bind its term **raw** while every other text
comparison in the module had already moved to a stored fold, so recall depended
on which substrate answered: SQLite's ``LIKE`` folds ASCII case and PostgreSQL's
``LIKE`` is case-sensitive outright — the same query matched on the embedded
substrate and missed on the server one. The issue's own suggested fix (fold the
query only) would have made recall *worse* on the server: the stored text stayed
raw, so a folded pattern would match nothing there. The fix that closes the gap
is the one entity resolution already got (ADR-0029, migration v6, the
``aliases_norm`` treatment): store the fold at write time in Python —
``predicate_norm`` / ``object_value_norm``, both ``fold_case`` of the raw column
— and bind ``like_pattern(fold_case(term))`` against those columns, so both
engines ask the same question of the same text.

Why the fold is Python's and not the engine's: SQLite's ``lower()`` folds ASCII
only (``'CAFÉ'`` lower-cases to ``'cafÉ'`` — the ``É`` survives) and
PostgreSQL's is locale-aware, so no engine fold makes the two agree. That is
recorded once in ``storage/relational/dialect.py::fold_case`` and is the reason
the columns exist at all.

What runs where
---------------
The ``TestTheFoldedQuery``, ``TestTheMigrationBackfill``, and
``TestTheNullNormWindowRow`` classes are the SQLite half: they run
everywhere, no server needed. The parity class needs a
PostgreSQL server named by ``PAA_TEST_POSTGRES_DSN`` and skips without it — a
missing server is a missing server, not a pass. The DSN names a *server*, and
the conftest fixture makes a database of its own on it, so a run can never touch
the database a deployment is using.
"""

from __future__ import annotations

import importlib.util
import os
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database
from paa.storage.relational.dialect import fold_case
from paa.storage.relational.migrations import SCHEMA_VERSION, description_for
from paa.storage.relational.postgres import PostgresDatabase

#: The server the gated parity tests run against, or ``None`` when there is
#: none. The house convention for a test-only switch: it names the *server*,
#: and the fixtures make a database of their own on it.
DSN = os.environ.get("PAA_TEST_POSTGRES_DSN")

#: The guard for the heavy dependency. ``psycopg`` is never imported at module
#: scope: a minimal install must be able to import this module (and skip)
#: without the extra.
HAS_PSYCOPG = (
    importlib.util.find_spec("psycopg") is not None
    and importlib.util.find_spec("psycopg_pool") is not None
)

_TABLE: Final[str] = "hot_serving_active_facts"
_PREDICATE_NORM: Final[str] = "predicate_norm"
_OBJECT_NORM: Final[str] = "object_value_norm"
#: One stamp for every row, so a row's position cannot be a function of when
#: it was written.
_STAMP: Final[str] = "2026-01-01T00:00:00+00:00"
#: The fact id is fixed so the migration half can address the row it wrote.
_FACT_ID: Final[str] = "00000000-0000-4000-8000-0000000000f1"
_ENTITY_ID: Final[str] = "00000000-0000-4000-8000-0000000000e1"


async def _versions(db: Database) -> list[int]:
    rows = await db.fetch_all("SELECT version FROM schema_migrations ORDER BY version")
    return [int(row["version"]) for row in rows]


def _raw(path: Path) -> sqlite3.Connection:
    """A plain connection, for reaching the state the runner must repair."""
    return sqlite3.connect(path)


def _downgrade_to_v7(path: Path) -> None:
    """Turn a current database back into the version-7 shape.

    The inverse of v8: drop the two stored-normalisation columns and rewind
    the version log to 7 — not 8, the state a database would be in after
    v8 — because the log at 7 is what makes the runner carry the rows
    through v8 again. The same dance ``test_entity_normalisation_p003.py``
    performs to rebuild a v5 entity table. The columns are the *only* shape
    v8 adds, so this is a faithful old-shape database.
    """
    conn = _raw(path)
    try:
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_OBJECT_NORM}")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_PREDICATE_NORM}")
        conn.execute("DELETE FROM schema_migrations WHERE version > 7")
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (7, _STAMP, description_for(7)),
        )
        conn.commit()
    finally:
        conn.close()


def _write_fact_raw(path: Path) -> None:
    """Write one fact row behind the runtime's back, at the v7 shape.

    Written with a plain connection while the database is still at version
    7 — no normalised columns exist — so the migration is what fills them.
    A plain connection rather than the runtime's own: connecting the
    runtime migrates the (still empty) database and consumes v8 before
    this row exists, and the backfill would then never see it. The entity
    row carries its v6 normalisation (that migration already ran); the
    fact row carries none.
    """
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, canonical_name_norm, aliases_norm,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (_ENTITY_ID, "process", "deploys", "[]", "deploys", "[]", _STAMP, _STAMP),
        )
        conn.execute(
            f"INSERT INTO {_TABLE} "
            "(id, entity_id, predicate, object_value, created_at, last_queried_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_FACT_ID, _ENTITY_ID, "freeze", "on Fridays", _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()


def _write_fact_without_norms(path: Path) -> None:
    """Write one fact row behind the runtime's back, after the migration.

    The window shape the COALESCE fallback answers for: the norm columns
    exist by now, so an INSERT that does not name them lands the row with
    them ``NULL`` — the row a pre-v8 binary writes through the connection
    it opened before the migration ran. The entity carries its v6
    normalisation (that migration predates the binary), the fact carries
    none, and nothing rewrites it later: v8 records itself applied and
    never re-runs, the same permanent degrade the v6 entity window rows
    carry.
    """
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, canonical_name_norm, aliases_norm,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (_ENTITY_ID, "process", "deploys", "[]", "deploys", "[]", _STAMP, _STAMP),
        )
        conn.execute(
            f"INSERT INTO {_TABLE} "
            "(id, entity_id, predicate, object_value, created_at, last_queried_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_FACT_ID, _ENTITY_ID, "LEGACY", "waits for the RÖSTI", _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()


async def _search_pairs(repo: FactRepository, query: str) -> list[tuple[str, str]]:
    """The search's answer, as the two things a substrate can disagree about.

    Fact ids are generated per substrate, so the parity comparison is over
    the (predicate, object_value) pairs — the text the search actually found.
    """
    found = await repo.search_facts_by_text(query)
    return [(f.predicate, f.object_value) for f in found]


@pytest.fixture
async def fresh(db: Database) -> AsyncIterator[FactRepository]:
    """A repository with the smoke-query fact already stored."""
    repo = FactRepository(db)
    eid = await repo.upsert_entity("process", "deploys")
    await repo.add_fact(
        eid, "freeze", "on Fridays", confidence=0.9, now=datetime(2026, 1, 1, tzinfo=UTC)
    )
    return repo


class TestTheFoldedQuery:
    """The query is folded with the fold the write path stores.

    The stored text is folded by Python at write time; the query must be
    folded by the same function, or the two halves of the comparison are
    different texts on one substrate or the other.
    """

    async def test_a_non_ascii_query_finds_the_value_it_differs_from_only_in_case(
        self, fresh: FactRepository
    ) -> None:
        """``'CAFÉ'`` finds ``'café'`` — the case SQLite's ``LIKE`` cannot fold.

        SQLite's ``LIKE`` folds ASCII case only: an uppercase ``É`` in the
        pattern does not match a lowercase ``é`` in the column, and SQLite's
        own ``lower()`` leaves the ``É`` standing too. Only the Python fold
        on *both* sides of the comparison makes the pair meet — so this is
        the recall gap the raw binding left, on the embedded substrate alone.
        """
        db_repo = fresh
        eid = await db_repo.upsert_entity("place", "café")
        await db_repo.add_fact(
            eid, "serves", "croissants au café", confidence=0.9
        )

        found = await db_repo.search_facts_by_text("CAFÉ")

        assert [f.object_value for f in found] == ["croissants au café"]

    async def test_the_write_path_stores_the_fold(self, db: Database) -> None:
        """``add_fact`` writes the norm columns with the same fold, atomically.

        The stored fold is computed from the *stored* text — the stripped
        predicate — and written in the same statement, so a crash cannot
        leave a row with one but not the other.
        """
        repo = FactRepository(db)
        eid = await repo.upsert_entity("concept", "Widget")
        await repo.add_fact(eid, "  Runs  ", "on Fridays", confidence=0.9)

        row = await db.fetch_one(
            f"SELECT predicate, predicate_norm, object_value, object_value_norm"
            f" FROM {_TABLE} LIMIT 1"
        )
        assert row is not None
        assert row["predicate"] == "Runs"
        assert row["predicate_norm"] == fold_case("Runs")
        assert row["object_value"] == "on Fridays"
        assert row["object_value_norm"] == fold_case("on Fridays")

    async def test_an_uppercase_ascii_query_finds_the_stored_mixed_case(
        self, fresh: FactRepository
    ) -> None:
        """``'FRIDAYS'`` finds ``'on Fridays'`` — the parity the fold buys.

        ASCII case matched on SQLite before the fix (its ``LIKE`` folds it)
        and missed on PostgreSQL (its ``LIKE`` does not); the folded pair
        matches on both, and this pins the embedded half of that guarantee.
        """
        found = await fresh.search_facts_by_text("FRIDAYS")

        assert [f.object_value for f in found] == ["on Fridays"]

    async def test_a_phrase_over_the_folded_statement_finds_the_fact(
        self, fresh: FactRepository
    ) -> None:
        """The statement arm reads the folded text of all three of its parts.

        The arm is the *rendered statement* — entity, predicate, object — and
        a phrase that spans the subject and the verb must still find the fact
        when every part of the arm is a stored-normalised column and the
        entity's name comes from ``canonical_name_norm``.
        """
        found = await fresh.search_facts_by_text("deploys freeze")

        assert [(f.predicate, f.object_value) for f in found] == [
            ("freeze", "on Fridays")
        ]


class TestTheMigrationBackfill:
    """An old-shape database answers the same after the migration (v8)."""

    async def test_a_version_7_database_is_migrated_and_backfilled(
        self, tmp_path: Path
    ) -> None:
        """Rows inserted pre-migration gain the fold, and search finds them.

        The row is written behind the runtime's back at the v7 shape — no
        normalised columns — so the migration is what fills them, with the
        same Python fold the write path uses.
        """
        path = tmp_path / "paa.db"
        db = Database(path)
        await db.connect()
        await db.close()
        _downgrade_to_v7(path)
        _write_fact_raw(path)

        db = Database(path)
        await db.connect()
        try:
            assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
            row = await db.fetch_one(
                f"SELECT predicate_norm, object_value_norm FROM {_TABLE} WHERE id = ?",
                (_FACT_ID,),
            )
            assert row is not None
            assert row["predicate_norm"] == fold_case("freeze")
            assert row["object_value_norm"] == fold_case("on Fridays")

            repo = FactRepository(db)
            assert [f.object_value for f in await repo.search_facts_by_text("FRIDAYS")] == [
                "on Fridays"
            ]
        finally:
            await db.close()

    async def test_running_the_migration_again_changes_nothing(
        self, tmp_path: Path
    ) -> None:
        """The step guards ask about the finished effect, so a re-run is a no-op."""
        path = tmp_path / "paa.db"
        db = Database(path)
        await db.connect()
        await db.close()
        _downgrade_to_v7(path)
        _write_fact_raw(path)

        for _ in range(2):
            db = Database(path)
            await db.connect()
            try:
                assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
            finally:
                await db.close()

        db = Database(path)
        await db.connect()
        try:
            row = await db.fetch_one(
                f"SELECT predicate_norm, object_value_norm FROM {_TABLE} WHERE id = ?",
                (_FACT_ID,),
            )
            assert row is not None
            assert row["predicate_norm"] == fold_case("freeze")
            assert row["object_value_norm"] == fold_case("on Fridays")
        finally:
            await db.close()


class TestTheNullNormWindowRow:
    """A fact written after the migration, without its norms, answers by its raw text.

    The one row shape the stored folds do not cover: a pre-v8 binary writes
    a fact into the already-migrated database — the upgrade window the v6
    entity columns' treatment documented first — and v8 never re-runs, so
    the row's norm columns stay ``NULL``. The search's ``COALESCE``
    fallback is what keeps such a row findable by its raw text instead of
    invisible, at the documented cost: a spelling that differs from the
    raw text only in non-ASCII case is out of reach, because the query is
    always bound folded.
    """

    async def test_a_row_written_after_the_migration_is_findable_by_its_raw_text(
        self, tmp_path: Path
    ) -> None:
        """The raw spelling, its ASCII case, and a phrase find it; ``rösti`` does not.

        Every arm reads ``COALESCE(norm, raw)``, so each answers over the
        raw text — the binding the search had before the fold, which is
        the floor the fallback degrades to. The non-ASCII fold the stored
        norm would have answered is the part of the contract the raw text
        cannot give: not from ``'rösti'`` (a different case) and not from
        ``'RÖSTI'`` (the pattern is folded before it is compared, so the
        exact non-ASCII spelling is out of reach too).
        """
        path = tmp_path / "paa.db"
        db = Database(path)
        await db.connect()
        await db.close()
        _write_fact_without_norms(path)

        db = Database(path)
        await db.connect()
        try:
            row = await db.fetch_one(
                f"SELECT predicate_norm, object_value_norm FROM {_TABLE} WHERE id = ?",
                (_FACT_ID,),
            )
            assert row is not None
            # v8 records itself applied and never re-runs, so the window
            # row keeps its NULL norms — the premise of every assert below.
            assert row["predicate_norm"] is None
            assert row["object_value_norm"] is None

            repo = FactRepository(db)
            expected = [("LEGACY", "waits for the RÖSTI")]
            assert await _search_pairs(repo, "LEGACY") == expected
            assert await _search_pairs(repo, "legacy") == expected
            assert await _search_pairs(repo, "WAITS") == expected
            assert await _search_pairs(repo, "deploys LEGACY") == expected
            assert await _search_pairs(repo, "rösti") == []
            assert await _search_pairs(repo, "RÖSTI") == []
        finally:
            await db.close()


@pytest.mark.requires_postgres
@pytest.mark.skipif(
    not HAS_PSYCOPG or not DSN,
    reason="needs the 'postgres' extra and PAA_TEST_POSTGRES_DSN",
)
class TestTheParityAcrossSubstrates:
    """One query, both substrates, the same answer.

    This is the class the issue asked for: a test that runs one query against
    the SQLite and the PostgreSQL backends and expects the same result. The
    defect showed as ``'fridays'`` matching on SQLite (whose ``LIKE`` folds
    ASCII case) and missing on PostgreSQL (whose ``LIKE`` is case-sensitive);
    the stored fold plus the folded query is what makes the two agree.
    """

    @pytest.fixture
    async def both(
        self, db: Database, postgres: PostgresDatabase
    ) -> AsyncIterator[tuple[FactRepository, FactRepository]]:
        """The same corpus, through the real write path, on both substrates."""
        repos: list[FactRepository] = []
        for database in (db, postgres):
            repo = FactRepository(database)
            eid = await repo.upsert_entity("process", "deploys")
            await repo.add_fact(
                eid,
                "freeze",
                "on Fridays",
                confidence=0.9,
                now=datetime(2026, 1, 1, tzinfo=UTC),
            )
            place = await repo.upsert_entity("place", "café")
            await repo.add_fact(
                place,
                "serves",
                "croissants au café",
                confidence=0.9,
                now=datetime(2026, 1, 1, tzinfo=UTC),
            )
            repos.append(repo)
        yield (repos[0], repos[1])

    @pytest.mark.parametrize("query", ["fridays", "Fridays", "FRIDAYS", "CAFÉ", "café"])
    async def test_both_substrates_answer_the_same(
        self, both: tuple[FactRepository, FactRepository], query: str
    ) -> None:
        sqlite_repo, postgres_repo = both

        sqlite_pairs = await _search_pairs(sqlite_repo, query)
        postgres_pairs = await _search_pairs(postgres_repo, query)

        assert sqlite_pairs == postgres_pairs
        assert sqlite_pairs, "the corpus must match the query on both substrates"

    async def test_the_cross_case_recall_is_not_regression(
        self, both: tuple[FactRepository, FactRepository]
    ) -> None:
        """``'fridays'`` (lower) and ``'Fridays'`` (stored case) both recall.

        Folding only the *query* — the issue's literal suggestion — would
        keep SQLite matching and make PostgreSQL miss a query it used to
        match in the stored case. This pins that the fold was added to both
        halves, not moved from one to the other.
        """
        for repo in both:
            assert await _search_pairs(repo, "fridays") == [("freeze", "on Fridays")]
            assert await _search_pairs(repo, "Fridays") == [("freeze", "on Fridays")]
