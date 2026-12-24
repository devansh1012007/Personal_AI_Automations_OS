"""The entity rowid becomes a pinned INTEGER PRIMARY KEY (issue #96).

The FTS join (``dialect.py``'s ``entity_candidates_sql``, ``e.rowid =
f.rowid``) and the three sync triggers all key on the entity table's
rowid — and an *implicit* rowid is not VACUUM-stable on a table without
an INTEGER PRIMARY KEY: SQLite documents that VACUUM may renumber such
rowids, which would silently re-point every search result at the wrong
row. Migration v9 rebuilds the table with ``entity_seq INTEGER PRIMARY
KEY`` (a rowid alias — the join and trigger text stay byte-identical) and,
because three child tables hold FK references whose text follows a parent
rename (and whose rows a cascading DROP would take), rebuilds those
children in the same transaction. The copies preserve every rowid, so the
contentless FTS table — which cannot be rebuilt from itself — stays in
exact correspondence.

What runs where
---------------
The migration and VACUUM tests run everywhere (SQLite is embedded). The
PostgreSQL half needs a server named by ``PAA_TEST_POSTGRES_DSN`` and
skips without it: a missing server is a missing server, not a pass. On
that substrate the column is parity-only (no rowid join exists), added as
an identity — the ``arrival_seq`` treatment.
"""

from __future__ import annotations

import importlib.util
import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from paa.storage.relational.database import Database
from paa.storage.relational.migrations import SCHEMA_VERSION, description_for
from paa.storage.relational.postgres import PostgresDatabase

#: The server the gated class runs against, or ``None`` when there is none.
DSN = os.environ.get("PAA_TEST_POSTGRES_DSN")

#: The gate's minimal and dev shapes name a server while installing no
#: psycopg (the driver is the ``postgres`` extra, which only the ``all``
#: shape carries) — there the class skips, because the extras-gated
#: suites SKIP rather than fail (ci.yml's own contract).
HAS_PSYCOPG = (
    importlib.util.find_spec("psycopg") is not None
    and importlib.util.find_spec("psycopg_pool") is not None
)

_ENTITY = "hot_serving_entity_index"
_STAMP = "2026-01-01T00:00:00+00:00"

#: The server the PostgreSQL parity class runs against, or ``None`` when
#: there is none — the guard every server-backed storage module carries,
#: because CI names a server on gates that do not install the driver.
DSN = os.environ.get("PAA_TEST_POSTGRES_DSN")

#: Whether this install carries the ``postgres`` extra. The parity class
#: pairs the ``requires_postgres`` marker with this guard, exactly as its
#: siblings do (``test_postgres_migrations.py`` is the reference), so an
#: install that names a server without the driver **skips** instead of
#: erroring the fixture.
HAS_PSYCOPG = (
    importlib.util.find_spec("psycopg") is not None
    and importlib.util.find_spec("psycopg_pool") is not None
)

#: The entity columns the v7 table carried (the shape before v9): the copy
#: in the downgrade helper reads exactly these, in this order.
_V7_ENTITY_COLUMNS = (
    "id, class, canonical_name, aliases, importance_weight, confidence_rating,"
    " attributes, created_at, updated_at, canonical_name_norm, aliases_norm"
)


async def _versions(db: Database) -> list[int]:
    rows = await db.fetch_all("SELECT version FROM schema_migrations ORDER BY version")
    return [int(row["version"]) for row in rows]


def _raw(path: Path) -> sqlite3.Connection:
    """A plain connection, for reaching the states the runner must repair."""
    return sqlite3.connect(path)


def _downgrade_to_v7(path: Path) -> None:
    """Turn a current database back into the version-7 shape.

    The inverse of v9: the entity table loses ``entity_seq`` — which means a
    rebuild, because a PRIMARY KEY column cannot be dropped. The rebuild uses
    ``PRAGMA legacy_alter_table`` so the children's FK text keeps naming
    ``hot_serving_entity_index`` through both renames. Two SQLite findings
    shape the helper: the pragma is a silent no-op inside a transaction (the
    connection is in full autocommit), and ``foreign_keys=ON`` defeats it
    outright (rename rewrites child FK text whenever enforcement is live) —
    so the dance runs with enforcement off and restores it after. The copy
    is rowid-preserving (``entity_seq`` back into the implicit rowid), so
    the FTS correspondence survives the round trip.
    """
    conn = _raw(path)
    conn.isolation_level = None
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("DROP TRIGGER IF EXISTS trg_entity_fts_insert")
        conn.execute("DROP TRIGGER IF EXISTS trg_entity_fts_delete")
        conn.execute("DROP TRIGGER IF EXISTS trg_entity_fts_update")
        conn.execute(
            f"CREATE TABLE {_ENTITY}_v7 ("
            "    id                TEXT PRIMARY KEY,"
            "    class             TEXT NOT NULL,"
            "    canonical_name    TEXT NOT NULL UNIQUE,"
            "    aliases           TEXT NOT NULL DEFAULT '[]',"
            "    importance_weight REAL NOT NULL DEFAULT 0.5,"
            "    confidence_rating REAL NOT NULL DEFAULT 1.0,"
            "    attributes        TEXT NOT NULL DEFAULT '{}',"
            "    created_at        TEXT NOT NULL,"
            "    updated_at        TEXT NOT NULL,"
            "    canonical_name_norm TEXT,"
            "    aliases_norm        TEXT,"
            "    CONSTRAINT ck_entity_importance CHECK (importance_weight BETWEEN 0.0 AND 1.0),"
            "    CONSTRAINT ck_entity_confidence CHECK (confidence_rating BETWEEN 0.0 AND 1.0),"
            "    CONSTRAINT ck_entity_aliases_json CHECK (json_valid(aliases)),"
            "    CONSTRAINT ck_entity_attrs_json CHECK (json_valid(attributes))"
            ") STRICT"
        )
        conn.execute(
            f"INSERT INTO {_ENTITY}_v7 (rowid, {_V7_ENTITY_COLUMNS}) "
            f"SELECT entity_seq, {_V7_ENTITY_COLUMNS} FROM {_ENTITY}"
        )
        conn.execute("PRAGMA legacy_alter_table=ON")
        conn.execute(f"ALTER TABLE {_ENTITY} RENAME TO {_ENTITY}_v8")
        conn.execute(f"ALTER TABLE {_ENTITY}_v7 RENAME TO {_ENTITY}")
        conn.execute("PRAGMA legacy_alter_table=OFF")
        conn.execute(f"DROP TABLE {_ENTITY}_v8")
        conn.execute("PRAGMA foreign_keys=ON")
        for trigger in ("insert", "delete", "update"):
            conn.execute(
                f"CREATE TRIGGER trg_entity_fts_{trigger} "
                f"AFTER {trigger.upper()} ON {_ENTITY} BEGIN "
                "    INSERT INTO hot_serving_entity_fts(rowid, canonical_name, aliases)"
                "    VALUES (new.rowid, new.canonical_name_norm, new.aliases_norm);"
                "END"
            )
        conn.execute("DELETE FROM schema_migrations WHERE version > 7")
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (7, _STAMP, description_for(7)),
        )
        conn.commit()
    finally:
        conn.close()


def _write_rows_raw(path: Path) -> None:
    """Seed the v7 shape with rows at known rowids, behind the runtime's back.

    Written with a plain connection while the database is still at v7, so
    the migration is what carries them across the rebuild: two entities at
    rowids 1 and 2 (the FTS triggers fire on insert, so the index holds the
    same rowids), one fact on the second entity, one relationship between
    both, and one vault file on the first.
    """
    conn = _raw(path)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        for rowid, (eid, name) in enumerate((("e1", "alpha"), ("e2", "beta")), start=1):
            conn.execute(
                f"INSERT INTO {_ENTITY} (rowid, id, class, canonical_name, aliases,"
                " importance_weight, confidence_rating, attributes, created_at,"
                " updated_at, canonical_name_norm, aliases_norm)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rowid,
                    eid,
                    "process",
                    name,
                    "[]",
                    0.5,
                    1.0,
                    "{}",
                    _STAMP,
                    _STAMP,
                    name,
                    "[]",
                ),
            )
        conn.execute(
            "INSERT INTO hot_serving_active_facts (id, entity_id, predicate,"
            " object_value, created_at, last_queried_at)"
            " VALUES ('f1', 'e2', 'freeze', 'on Fridays', ?, ?)",
            (_STAMP, _STAMP),
        )
        conn.execute(
            "INSERT INTO hot_serving_relationships (id, from_entity_id, to_entity_id,"
            " rel_type, valid_from) VALUES ('r1', 'e1', 'e2', 'SUPPORTS', ?)",
            (_STAMP,),
        )
        conn.execute(
            "INSERT INTO hot_serving_task_workspaces_vault (id, task_id, filename,"
            " checksum, last_mutation_by, synchronized_at)"
            " VALUES ('w1', 'e1', 'notes.md', 'sha', 'HUMAN_USER', ?)",
            (_STAMP,),
        )
        conn.commit()
    finally:
        conn.close()


async def _entity_columns(db: Database, table: str) -> list[tuple[Any, ...]]:
    rows = await db.fetch_all(f"PRAGMA table_info({table})")
    return [
        (row["name"], row["type"], row["dflt_value"] or "", int(row["notnull"]), int(row["pk"]))
        for row in rows
    ]


async def test_a_v7_database_migrates_with_rowids_children_and_fts_intact(
    tmp_path: Path,
) -> None:
    """The rebuild is invisible to the data: rowids, children, FTS, FKs.

    Every guarantee the dance owes: ``entity_seq`` equals the pre-migration
    rowids (the FTS correspondence), the three FK children keep their rows,
    the foreign-key check is clean, the FTS join still answers, deleting an
    entity still cascades, and the migrated shape equals a fresh install's.
    """
    path = tmp_path / "paa.db"
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v7(path)
    _write_rows_raw(path)

    fresh = Database(tmp_path / "fresh.db")
    await fresh.connect()
    fresh_entity_columns = await _entity_columns(fresh, _ENTITY)
    await fresh.close()

    db = Database(path)
    await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))

        # The rowids the FTS rows key on are now entity_seq, unchanged.
        seqs = await db.fetch_all(
            f"SELECT entity_seq, id FROM {_ENTITY} ORDER BY entity_seq"
        )
        assert [(int(row["entity_seq"]), row["id"]) for row in seqs] == [(1, "e1"), (2, "e2")]

        # The three FK children kept every row through their rebuilds.
        counts = await db.fetch_all(
            "SELECT (SELECT COUNT(*) FROM hot_serving_active_facts) AS facts,"
            " (SELECT COUNT(*) FROM hot_serving_relationships) AS rels,"
            " (SELECT COUNT(*) FROM hot_serving_task_workspaces_vault) AS vault"
        )
        assert [
            (int(row["facts"]), int(row["rels"]), int(row["vault"])) for row in counts
        ] == [(1, 1, 1)]

        # No FK was orphaned by the swap.
        violations = await db.fetch_all("PRAGMA foreign_key_check")
        assert violations == []

        # The FTS join the candidates SQL runs: correct row, by rowid.
        joined = await db.fetch_all(
            "SELECT e.id FROM hot_serving_entity_fts f "
            f"JOIN {_ENTITY} e ON e.rowid = f.rowid "
            "WHERE hot_serving_entity_fts MATCH 'alpha' ORDER BY e.id"
        )
        assert [row["id"] for row in joined] == ["e1"]

        # The FK is genuinely live against the rebuilt parent.
        await db.execute("DELETE FROM hot_serving_entity_index WHERE id = 'e1'")
        rels = await db.fetch_value("SELECT COUNT(*) FROM hot_serving_relationships")
        assert rels == 0

        # The migrated shape is a fresh install's shape.
        assert await _entity_columns(db, _ENTITY) == fresh_entity_columns
    finally:
        await db.close()


async def test_running_the_migration_again_changes_nothing(tmp_path: Path) -> None:
    """The guard asks about the finished effect, so a re-run is a no-op."""
    path = tmp_path / "paa.db"
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v7(path)
    _write_rows_raw(path)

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
        seqs = await db.fetch_all(
            f"SELECT entity_seq, id FROM {_ENTITY} ORDER BY entity_seq"
        )
        assert [(int(row["entity_seq"]), row["id"]) for row in seqs] == [(1, "e1"), (2, "e2")]
    finally:
        await db.close()


async def test_the_rowid_is_pinned_and_survives_vacuum_with_the_join_intact(
    tmp_path: Path,
) -> None:
    """The contract the issue named: delete, VACUUM, search — same answers.

    The honest halves: SQLite 3.54 preserved implicit rowids through VACUUM
    even in the pre-fix state (the renumbering is documented as *may*, not
    *will*, and could not be forced on this engine), so the behavioral
    assertion pins what is assertable — after a delete and a VACUUM the
    FTS join still points each match at its own row — and the *contract*
    half pins the guarantee that makes it durable: ``entity_seq`` is an
    INTEGER PRIMARY KEY, a rowid alias, so the correspondence is no longer
    an engine courtesy.
    """
    path = tmp_path / "paa.db"
    db = Database(path)
    await db.connect()
    try:
        for rowid, (eid, name) in enumerate(
            (("a1", "alpha"), ("a2", "beta"), ("a3", "gamma")), start=1
        ):
            await db.execute(
                f"INSERT INTO {_ENTITY} (rowid, id, class, canonical_name, aliases,"
                " importance_weight, confidence_rating, attributes, created_at,"
                " updated_at, canonical_name_norm, aliases_norm)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rowid,
                    eid,
                    "process",
                    name,
                    "[]",
                    0.5,
                    1.0,
                    "{}",
                    _STAMP,
                    _STAMP,
                    name,
                    "[]",
                ),
            )
        await db.execute(f"DELETE FROM {_ENTITY} WHERE id = 'a1'")
        await db.vacuum()

        joined = await db.fetch_all(
            "SELECT e.id FROM hot_serving_entity_fts f "
            f"JOIN {_ENTITY} e ON e.rowid = f.rowid "
            "WHERE hot_serving_entity_fts MATCH 'gamma' ORDER BY e.id"
        )
        assert [row["id"] for row in joined] == ["a3"]

        # The contract: entity_seq is an INTEGER PRIMARY KEY (a rowid alias,
        # pk=1), and the join runs on it — VACUUM cannot renumber it.
        info = await db.fetch_all(f"PRAGMA table_info({_ENTITY})")
        entity_seq = next(row for row in info if row["name"] == "entity_seq")
        assert (entity_seq["type"], int(entity_seq["pk"])) == ("INTEGER", 1)
        join_sql = await db.fetch_value(
            "SELECT sql FROM sqlite_master WHERE name = 'trg_entity_fts_insert'"
        )
        assert "new.rowid" in str(join_sql)
    finally:
        await db.close()


@pytest.mark.requires_postgres
@pytest.mark.skipif(
    not HAS_PSYCOPG or not DSN,
    reason="needs the 'postgres' extra and PAA_TEST_POSTGRES_DSN",
)
class TestThePostgresParityColumn:
    """On the server substrate the column is parity-only identity (v9).

    No rowid join exists there (pg_trgm indexes the table's own text), so
    the column's job is shape parity: an old-shape database — the column
    dropped, the log rewound — regains it as ``GENERATED ALWAYS AS
    IDENTITY`` when the migration runs, the ``arrival_seq`` treatment.
    """

    async def test_a_v7_database_gains_the_identity_column(
        self, postgres_dsn: str
    ) -> None:
        db = PostgresDatabase(postgres_dsn)
        await db.connect()
        await db.execute(
            "ALTER TABLE hot_serving_entity_index DROP COLUMN entity_seq"
        )
        await db.execute("DELETE FROM schema_migrations WHERE version > 7")
        await db.close()

        db = PostgresDatabase(postgres_dsn)
        await db.connect()
        try:
            assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
            row = await db.fetch_one(
                "SELECT is_identity, identity_generation, is_nullable"
                " FROM information_schema.columns"
                " WHERE table_name = 'hot_serving_entity_index'"
                " AND column_name = 'entity_seq'"
            )
            assert row is not None
            assert row["is_identity"] == "YES"
            assert row["identity_generation"] == "ALWAYS"
            assert row["is_nullable"] == "NO"
        finally:
            await db.close()
