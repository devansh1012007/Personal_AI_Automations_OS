"""The P-009 tier DDL and the v5 migration that carries it to existing rows.

Why this file exists
--------------------
ADR-0037 adds ``tier`` and ``tier_updated_at`` to ``hot_serving_active_facts``
alone, in both schemas, with a v5 migration that backfills every pre-existing
row to **T2**. A column added only to the ``.sql`` files reaches only
databases that do not yet exist; a column added only to ``migrations.py``
leaves a fresh database without it and the runner's incomplete-database
refusal names its own freshly-stamped database as broken. Both halves must
land, in one commit, and this file proves both:

* the v4 → v5 migration adds the columns, backfills the rows, and records
  version 5;
* re-running it changes nothing and errors on nothing;
* a crash mid-step — the column present but the backfill never run — is what
  the separate backfill guard exists to repair. One guard for both effects
  would be satisfied by the add, and the backfill would never run;
* a fresh database and a migrated one have the same shape, or the schema
  two ways diverges: the named CHECK and the column order are compared
  between the two;
* a tier outside ``T0``-``T4`` is refused by the schema, in both shapes.

The crash-mid-step construction is deliberate — and its limit is stated so
it is not taken for the thing it cannot be. A migration runs in one
transaction (the steps and their version row), so the real runner cannot
leave the column added with the backfill unrun behind. The partial state is
therefore constructed by hand in a tmp database: a nullable ``tier`` column
written without the default, the way an interrupted build that added the
column without filling it leaves behind.

The PostgreSQL half mirrors ``tests/storage/test_postgres_migrations.py``
and is skipped without ``PAA_TEST_POSTGRES_DSN`` — a missing server is a
missing server, not a pass. Without a DSN the server never saw the migration.
"""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from paa.storage.relational.database import Database
from paa.storage.relational.errors import CheckViolation
from paa.storage.relational.migrations import (
    MIGRATIONS,
    SCHEMA_VERSION,
    description_for,
)

# ---------------------------------------------------------------------------
# The PostgreSQL gate (mirroring test_postgres_migrations.py, applied only
# to the gated half at the bottom of this file)
# ---------------------------------------------------------------------------

#: The server the gated tests run against, or ``None`` when there is none.
DSN = os.environ.get("PAA_TEST_POSTGRES_DSN")

HAS_PSYCOPG = (
    importlib.util.find_spec("psycopg") is not None
    and importlib.util.find_spec("psycopg_pool") is not None
)


# ---------------------------------------------------------------------------
# Helpers (the downgrade reverses v5 only, like test_migrations' reversals
# reverse only what they name)
# ---------------------------------------------------------------------------

_TABLE = "hot_serving_active_facts"
_TIER = "tier"
_TIER_UPDATED_AT = "tier_updated_at"
_STAMP = "2026-01-01T00:00:00+00:00"
_ENTITY = "00000000-0000-0000-0000-0000000000e1"
_FACT = "00000000-0000-0000-0000-0000000000f1"


def _raw(path: Path) -> sqlite3.Connection:
    """A plain connection, for reaching the state the runner must repair.

    The point of these tests is to reach a pre-migration state the runtime
    never produces, so the setup has to bypass the runtime.
    """
    return sqlite3.connect(path)


def _rewind_to_v4(path: Path) -> None:
    """Rewind the version log to version 4.

    Contiguous from 1: a gap is refused, so a rewind that left a hole
    would leave the runner refusing the database rather than migrating it.
    """
    conn = _raw(path)
    try:
        conn.execute("DELETE FROM schema_migrations WHERE version > 4")
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (4, _STAMP, description_for(4)),
        )
        conn.commit()
    finally:
        conn.close()


def _downgrade_to_v4(path: Path, *, with_rows: bool = True) -> None:
    """Turn a current database back into the version-4 shape.

    The inverse of v5 and v8: drop the two tier columns and the two
    stored-normalisation columns, and rewind the version log. ``tier``'s
    CHECK is a column-level named constraint, so it drops with the column.
    The v8 columns must go too — a version-4 database predates them, and
    leaving them in would let v5's re-added tier columns land *after* them,
    a column order no real deployment ever had. ``with_rows`` writes the
    fact rows the backfill acts on; it is False for a test about the shape
    of an empty table.
    """
    conn = _raw(path)
    try:
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN object_value_norm")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN predicate_norm")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_TIER_UPDATED_AT}")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_TIER}")
        conn.commit()
    finally:
        conn.close()
    _rewind_to_v4(path)
    if with_rows:
        _write_fact_raw(path, _FACT)
        _write_fact_raw(path, f"{_FACT[:-1]}2")


def _write_fact_raw(path: Path, fact_id: str) -> None:
    """Write an entity and a fact row behind the runtime's back.

    Written while the database is still at version 4, so that the migration
    is what assigns its tier.
    """
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO hot_serving_entity_index "
            "(id, class, canonical_name, created_at, updated_at) "
            "VALUES (?, 'thing', ?, ?, ?)",
            (_ENTITY, f"entity-{fact_id[-1]}", _STAMP, _STAMP),
        )
        conn.execute(
            f"INSERT INTO {_TABLE} (id, entity_id, predicate, object_value, "
            "created_at, last_queried_at) VALUES (?, ?, 'predicate', 'value', ?, ?)",
            (fact_id, _ENTITY, _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()


async def _versions(db: Database) -> list[int]:
    rows = await db.fetch_all("SELECT version FROM schema_migrations ORDER BY version")
    return [int(row["version"]) for row in rows]


async def _tier_rows(db: Database) -> list[tuple[str, Any, Any]]:
    rows = await db.fetch_all(
        f"SELECT id, {_TIER}, {_TIER_UPDATED_AT} FROM {_TABLE} ORDER BY id"
    )
    return [(row["id"], row[_TIER], row[_TIER_UPDATED_AT]) for row in rows]


async def _v4_database_with_rows(path: Path) -> None:
    """A tmp database at v4, holding two fact rows that have no tier yet."""
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v4(path)


# ---------------------------------------------------------------------------
# The version-5 migration over fact rows
# ---------------------------------------------------------------------------


def test_schema_version_is_five() -> None:
    """The runner's version is derived from the migration list's last entry.

    The name carries the historical version this test first pinned; the
    value is the CURRENT version — v6 landed (ADR-0036/P-003 stored
    normalisation), then v7 (W8, C8.6: the marketplace kind vocabulary
    admits 'pipeline'), v8 (stored fact normalisation, #95), v9 (the
    entity rowid pinned as an INTEGER PRIMARY KEY, #96) and v10 (#107:
    the session column on the chat signal row) — so 10 is the expected
    number now. The test's purpose (version derived from the migration
    list, never restated) is unchanged. [C4 deliberate update: REV-W4
    rates this STALE-not-defect.]
    """
    assert SCHEMA_VERSION == 10


async def test_a_fresh_database_has_the_tier_columns(tmp_path: Path) -> None:
    """A database created outright already has the tier columns (the .sql half).

    New rows default to T2, and a backfilled row's tier_updated_at is NULL by
    construction — it is the mark of "never moved".
    """
    db = Database(tmp_path / "paa.db")
    await db.connect()
    try:
        columns = [row[1] for row in await db.fetch_all(f"PRAGMA table_info({_TABLE})")]
        assert _TIER in columns and _TIER_UPDATED_AT in columns
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
    finally:
        await db.close()


async def test_a_version_4_database_is_migrated_and_backfilled(tmp_path: Path) -> None:
    """Pre-existing rows gain a tier, deterministically T2, on migration.

    The rows are written at v4, so the migration is what assigns their tier.
    """
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    db = Database(path)
    await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        rows = await _tier_rows(db)
        assert rows == [(_FACT, "T2", None), (f"{_FACT[:-1]}2", "T2", None)]
    finally:
        await db.close()


async def test_a_tier_outside_the_ladder_is_refused(tmp_path: Path) -> None:
    """The CHECK is a property of the migrated table, not of fresh installs alone."""
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    db = Database(path)
    await db.connect()
    try:
        with pytest.raises(CheckViolation) as caught:
            await db.execute(
                f"INSERT INTO {_TABLE} (id, entity_id, predicate, object_value, "
                "created_at, last_queried_at, tier) "
                "VALUES (?, ?, 'predicate', 'value', ?, ?, 'T9')",
                (f"{_FACT[:-1]}9", _ENTITY, _STAMP, _STAMP),
            )
        assert "ck_fact_tier" in str(caught.value)
    finally:
        await db.close()


async def test_running_the_migration_again_changes_nothing(tmp_path: Path) -> None:
    """Idempotency: once at v5 the runner has no steps left to take."""
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    db = Database(path)
    await db.connect()
    await db.close()

    db = Database(path)
    await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        assert await _tier_rows(db) == [(_FACT, "T2", None), (f"{_FACT[:-1]}2", "T2", None)]
    finally:
        await db.close()


async def test_v5_step_guards_are_satisfied_on_a_v5_database(tmp_path: Path) -> None:
    """R-W2-106: guard-level idempotency, not just runner-level.

    ``test_running_the_migration_again_changes_nothing`` reconnects at v5,
    where the runner has no pending steps — it would pass even if every
    step guard were broken (e.g. always-true). This test evaluates every
    v5 step's guards directly against a v5 database: each guard must
    return no row, which is exactly the runner's ``_still_needed == False``
    condition, so re-running the steps would execute nothing. The guards
    are read from the step API (``MIGRATIONS``) and evaluated with a raw
    connection — the same tmp-database construction the other tests use —
    rather than through the runner's transport-bound ``_run_step``.
    """
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    db = Database(path)
    await db.connect()
    await db.close()

    migration = next(m for m in MIGRATIONS if m.version == 5)
    conn = _raw(path)
    try:
        for step in migration.steps:
            for guarded in step.for_engine("sqlite").guarded:
                row = conn.execute(guarded.guard, guarded.guard_params).fetchone()
                assert row is None, (step.description, guarded.guard)
    finally:
        conn.close()

    db = Database(path)
    await db.connect()
    try:
        assert await _tier_rows(db) == [(_FACT, "T2", None), (f"{_FACT[:-1]}2", "T2", None)]
    finally:
        await db.close()


async def test_the_backfill_guard_repairs_a_crash_mid_step(tmp_path: Path) -> None:
    """The separate backfill guard fires when the column exists but was never filled.

    This is the state the guard-on-effect rule exists for: the None tier row,
    written while the tier column existed but the migration never ran. If the
    backfill shared the add-column's guard, the add's "column exists" answer
    would satisfy it and the row would stay NULL forever.
    """
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    conn = _raw(path)
    try:
        # A nullable tier with no default, the way an interrupted build that
        # added the column without filling it leaves behind.
        conn.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {_TIER} TEXT")
        conn.commit()
    finally:
        conn.close()

    db = Database(path)
    await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        assert await _tier_rows(db) == [(_FACT, "T2", None), (f"{_FACT[:-1]}2", "T2", None)]
    finally:
        await db.close()


async def test_an_assigned_tier_is_not_reset_by_a_repaired_hole(tmp_path: Path) -> None:
    """The backfill writes only never-assigned rows; a moved tier survives it.

    A reset would read as data loss: a fact already moved to T0 would be set
    back to the default by a hole in the migration that a re-run repairs.
    """
    path = tmp_path / "paa.db"
    await _v4_database_with_rows(path)

    conn = _raw(path)
    try:
        conn.execute(f"ALTER TABLE {_TABLE} ADD COLUMN {_TIER} TEXT")
        conn.execute(f"UPDATE {_TABLE} SET {_TIER} = 'T0' WHERE id = ?", (_FACT,))
        conn.commit()
    finally:
        conn.close()

    db = Database(path)
    await db.connect()
    try:
        assert await _tier_rows(db) == [(_FACT, "T0", None), (f"{_FACT[:-1]}2", "T2", None)]
    finally:
        await db.close()


async def test_a_migrated_database_shape_matches_a_fresh_one(tmp_path: Path) -> None:
    """The invariant: carried forward and created outright are the same table.

    The named CHECK and the column order are compared, because a different
    position in the stored CREATE statement would make the two shapes differ
    under fields the schema parser otherwise refuses to look at. The check
    expression list is read out of the stored statement text the same way
    ``tests/storage/test_migrations.py`` does it.
    """
    fresh = Database(tmp_path / "fresh.db")
    await fresh.connect()
    fresh_columns = await fresh.fetch_all(f"PRAGMA table_info({_TABLE})")
    fresh_checks = await fresh.fetch_all(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (_TABLE,),
    )
    await fresh.close()

    migrated_path = tmp_path / "migrated.db"
    db = Database(migrated_path)
    await db.connect()
    await db.close()
    _downgrade_to_v4(migrated_path, with_rows=False)

    db = Database(migrated_path)
    await db.connect()
    try:
        migrated_columns = await db.fetch_all(f"PRAGMA table_info({_TABLE})")
        migrated_checks = await db.fetch_all(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (_TABLE,),
        )

        def columns(rows: Any) -> list[tuple[str, str, str, int, int]]:
            return [
                (
                    row["name"],
                    row["type"],
                    row["dflt_value"] or "",
                    int(row["notnull"]),
                    int(row["pk"]),
                )
                for row in rows
            ]

        assert columns(migrated_columns) == columns(fresh_columns)

        def checks(rows: Any) -> list[str]:
            sql = rows[0]["sql"]
            return [" ".join(sql[cursor : end + 1].split()) for cursor, end in _check_ranges(sql)]

        assert checks(migrated_checks) == checks(fresh_checks)
    finally:
        await db.close()


def _check_ranges(sql: str) -> list[tuple[int, int]]:
    """The ``(start, end)`` of every ``CHECK (...)`` in a CREATE statement."""
    found: list[tuple[int, int]] = []
    index = 0
    while True:
        index = sql.find("CHECK", index)
        if index == -1:
            return found
        cursor = index + len("CHECK")
        while cursor < len(sql) and sql[cursor] in " \t\n":
            cursor += 1
        if cursor >= len(sql) or sql[cursor] != "(":
            index += len("CHECK")
            continue
        depth = 0
        end = cursor
        for position in range(cursor, len(sql)):
            if sql[position] == "(":
                depth += 1
            elif sql[position] == ")":
                depth -= 1
                if depth == 0:
                    end = position
                    break
        found.append((cursor, end))
        # ``end`` is seeded at the cursor (always past this CHECK) and
        # assigned only on a closing scan, so the advance below is
        # unconditional: an unbalanced ``CHECK (`` advances the scan
        # instead of hanging the loop — the same guard the sibling in
        # test_migrations.py carries.
        index = end


# ---------------------------------------------------------------------------
# The PostgreSQL half (gated — no DSN here, so this skips honestly)
# ---------------------------------------------------------------------------

async def _pg_execute(dsn: str, sql: str, params: tuple[Any, ...] = ()) -> None:
    """Run one statement against the database, outside the runtime."""
    import psycopg

    connection = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
    async with connection:
        await connection.execute(sql, params)


async def _pg_downgrade_to_v4(dsn: str) -> None:
    """Turn a server database back into the version-4 shape."""
    await _pg_execute(
        dsn, f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS ck_fact_tier"
    )
    await _pg_execute(dsn, f"ALTER TABLE {_TABLE} DROP COLUMN IF EXISTS {_TIER_UPDATED_AT}")
    await _pg_execute(dsn, f"ALTER TABLE {_TABLE} DROP COLUMN IF EXISTS {_TIER}")
    await _pg_execute(dsn, "DELETE FROM schema_migrations WHERE version > 4")
    await _pg_execute(
        dsn,
        "INSERT INTO schema_migrations(version, applied_at, description) "
        "VALUES (%s, now(), %s) ON CONFLICT (version) DO NOTHING",
        (4, description_for(4)),
    )


@pytest.mark.requires_postgres
@pytest.mark.skipif(
    not HAS_PSYCOPG or not DSN,
    reason="needs the 'postgres' extra and PAA_TEST_POSTGRES_DSN",
)
async def test_postgres_version_4_is_migrated_and_backfilled(
    postgres_dsn: str,
) -> None:
    """A pre-tier server database is carried to v5 with every row at T2."""
    from paa.storage.relational.postgres import PostgresDatabase

    entity_id = uuid.uuid4()
    fact_id = uuid.uuid4()

    db = PostgresDatabase(postgres_dsn)
    await db.connect()
    await db.close()
    await _pg_downgrade_to_v4(postgres_dsn)

    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    await _pg_execute(
        postgres_dsn,
        "INSERT INTO hot_serving_entity_index (id, class, canonical_name, created_at, updated_at) "
        "VALUES (%s, 'thing', %s, %s, %s)",
        (entity_id, f"entity-{fact_id}", stamp, stamp),
    )
    await _pg_execute(
        postgres_dsn,
        f"INSERT INTO {_TABLE} (id, entity_id, predicate, object_value, "
        "created_at, last_queried_at) VALUES (%s, %s, 'predicate', 'value', %s, %s)",
        (fact_id, entity_id, stamp, stamp),
    )

    db = PostgresDatabase(postgres_dsn)
    await db.connect()
    try:
        rows = await db.fetch_all(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        assert [int(row["version"]) for row in rows] == list(
            range(1, SCHEMA_VERSION + 1)
        )
        rows = await db.fetch_all(
            f"SELECT id, {_TIER}, {_TIER_UPDATED_AT} FROM {_TABLE} ORDER BY created_at"
        )
        assert [(str(row["id"]), row[_TIER], row[_TIER_UPDATED_AT]) for row in rows] == [
            (str(fact_id), "T2", None)
        ]
    finally:
        await db.close()


# ---------------------------------------------------------------------------
# v6: a corrupt alias blob is counted in the migration log, not silent
# ---------------------------------------------------------------------------
#
# REV-W4 R-W4-008: the v6 backfill writes '[]' for an unparseable aliases
# blob (the gate's fail-soft view) and then treats the row as finished.
# That residue erasure must be VISIBLE: the backfill counts the rows it
# backfilled from unparseable blobs and logs
# ``migration.backfill_alias_corrupt`` with the count. The natural home
# for this test is the P003 normalisation file (outside this task's
# write-set), so it lives here — this is the migration file in the
# write-set — and records the placement here rather than silently
# widening the diff.
#
# The downgrade-to-v5 helper mirrors the P003 file's: drop the FTS
# triggers (SQLite refuses to drop a column a trigger references), drop
# the norm columns, restore the v5 triggers, rewind the version log.
_OLD_FTS_TRIGGERS: dict[str, str] = {
    "trg_entity_fts_insert": (
        "CREATE TRIGGER trg_entity_fts_insert "
        "AFTER INSERT ON hot_serving_entity_index BEGIN "
        "INSERT INTO hot_serving_entity_fts(rowid, canonical_name, aliases) "
        "VALUES (new.rowid, new.canonical_name, new.aliases); END"
    ),
    "trg_entity_fts_delete": (
        "CREATE TRIGGER trg_entity_fts_delete "
        "AFTER DELETE ON hot_serving_entity_index BEGIN "
        "INSERT INTO hot_serving_entity_fts("
        "hot_serving_entity_fts, rowid, canonical_name, aliases) "
        "VALUES ('delete', old.rowid, old.canonical_name, old.aliases); END"
    ),
    "trg_entity_fts_update": (
        "CREATE TRIGGER trg_entity_fts_update "
        "AFTER UPDATE ON hot_serving_entity_index BEGIN "
        "INSERT INTO hot_serving_entity_fts("
        "hot_serving_entity_fts, rowid, canonical_name, aliases) "
        "VALUES ('delete', old.rowid, old.canonical_name, old.aliases); "
        "INSERT INTO hot_serving_entity_fts(rowid, canonical_name, aliases) "
        "VALUES (new.rowid, new.canonical_name, new.aliases); END"
    ),
}


def _downgrade_to_v5(path: Path) -> None:
    """Turn a current (v6) database back into the version-5 shape.

    Drops the two normalised columns and restores the three FTS triggers
    to the v5 (raw) form, then rewinds the version log — the inverse of
    the v6 migration, ready for a backfill to run over.
    """
    conn = _raw(path)
    try:
        for name in _OLD_FTS_TRIGGERS:
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        conn.execute("ALTER TABLE hot_serving_entity_index DROP COLUMN aliases_norm")
        conn.execute("ALTER TABLE hot_serving_entity_index DROP COLUMN canonical_name_norm")
        for statement in _OLD_FTS_TRIGGERS.values():
            conn.execute(statement)
        conn.execute("DELETE FROM schema_migrations WHERE version > 5")
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (5, _STAMP, description_for(5)),
        )
        conn.commit()
    finally:
        conn.close()


async def test_a_corrupt_alias_blob_is_backfilled_and_counted_in_the_log(
    tmp_path: Path,
) -> None:
    """REV-W4 R-W4-008: a corrupt blob is backfilled to '[]' AND counted.

    The '[]' behaviour is kept (honest middle — no wedge) but it may no
    longer be silent: the migration logs ``migration.backfill_alias_corrupt``
    with the row count. This test writes one corrupt row (a non-JSON blob,
    smuggled past the CHECK the way a foreign writer would) beside one
    healthy row, migrates, and pins both the completion (the gate's
    fail-soft residue on the corrupt row, real norms elsewhere) and the
    explicit count line.

    **Construction, and why the corrupt row arrives AFTER the column adds.**
    A corrupt row present BEFORE the adds never reaches the backfill at
    all, on SQLite: ``ALTER TABLE ADD COLUMN`` on a STRICT table
    re-validates the table's CHECK constraints over existing rows
    (verified in scratch: STRICT+CHECK fails on a pre-existing
    ``json_valid`` violation, while non-STRICT and no-CHECK variants
    pass), so the v6 add-column step wedges the whole migration — the DB
    stays at v5. That pre-existing-corruption wedge was a separate,
    deliberately carried finding (NEED posted this run, since repaired
    by W4-FIX-01): the backfill's
    ``parsed=[]`` branch is reachable only for rows damaged after the
    columns landed — a crash mid-migration (columns present, rows
    unfilled; the ``test_the_backfill_guard_repairs_a_crash_mid_step``
    state) or on PostgreSQL, whose ``ADD COLUMN`` does not re-validate
    existing CHECKs. This test therefore constructs exactly that
    crash-mid-step state — columns landed, norms NULL, one corrupt row
    written behind the runtime's back — so the log line is exercised on
    the crash-mid-step shape. [W4-FIX-01: the pre-existing-corruption
    wedge described above is no longer carried for ``aliases`` — the v6 pre-repair step
    repairs pre-existing corrupt ``aliases`` blobs before the adds (the
    ``attributes`` half — ``ck_entity_attrs_json`` — remains the recorded
    residual; see ``_entity_norm_pre_repair_step``);
    ``test_v5_shape_corrupt_blob_migrates_to_v6`` pins that shape. On
    this crash-mid-step state the log line now comes from the pre-repair
    (which runs first and rewrites the raw blob) while the backfill
    writes the same ``aliases_norm = '[]'`` residue.] [C4-file placement
    note: the natural home is the P003 file, outside this task's
    write-set.]
    """
    import structlog.testing

    path = tmp_path / "paa.db"
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v5(path)

    # Crash mid-step, the way the P003 crash test builds it: the two norm
    # columns have landed (steps 1-3 completed, nothing written yet), so
    # the backfill guard is what remains to run. The corrupt row is
    # written NOW — after the adds — because that is the only order in
    # which the backfill (and its count) can ever see it on SQLite.
    conn = _raw(path)
    try:
        conn.execute("ALTER TABLE hot_serving_entity_index ADD COLUMN canonical_name_norm TEXT")
        conn.execute("ALTER TABLE hot_serving_entity_index ADD COLUMN aliases_norm TEXT")
        conn.commit()
    finally:
        conn.close()

    corrupt_id = "00000000-0000-0000-0000-0000000000c1"
    healthy_id = "00000000-0000-0000-0000-0000000000c2"
    conn = _raw(path)
    try:
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, created_at, updated_at) "
            "VALUES (?, 'project', 'Corrupt Service', 'not json at all', ?, ?)",
            (corrupt_id, _STAMP, _STAMP),
        )
        conn.execute("PRAGMA ignore_check_constraints=OFF")
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, created_at, updated_at) "
            "VALUES (?, 'project', 'Healthy Service', '[\"Gadget\"]', ?, ?)",
            (healthy_id, _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()

    db = Database(path)
    with structlog.testing.capture_logs() as captured:
        await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        rows = await db.fetch_all(
            "SELECT id, canonical_name_norm, aliases_norm "
            "FROM hot_serving_entity_index ORDER BY id"
        )
        by_id = {str(row["id"]): row for row in rows}
        # The gate's fail-soft residue: no aliases, but a real fold.
        assert by_id[corrupt_id]["canonical_name_norm"] == "corrupt service"
        assert by_id[corrupt_id]["aliases_norm"] == "[]"
        # The healthy row is untouched by the corruption accounting.
        assert by_id[healthy_id]["canonical_name_norm"] == "healthy service"
        assert by_id[healthy_id]["aliases_norm"] == '["gadget"]'
    finally:
        await db.close()

    backfills = [e for e in captured if e.get("event") == "migration.backfill_alias_corrupt"]
    assert len(backfills) == 1
    assert backfills[0]["corrupt_rows"] == 1


# ---------------------------------------------------------------------------
# v6: the pre-repair for the STRICT wedge (W4-FIX-01) — a v5 database whose
# corrupt blob predates the add-column steps migrates instead of pinning.
# ---------------------------------------------------------------------------
#
# SQLite's ``ALTER TABLE ADD COLUMN`` on a STRICT table re-validates the
# table's CHECK constraints over existing rows, so a pre-existing
# ``aliases`` blob that fails ``json_valid`` (written via
# ``PRAGMA ignore_check_constraints=ON``, the way a foreign writer could)
# wedges the whole v6 migration at version 5 forever: the add fails, the
# single migration transaction rolls back, and the backfill — the only
# code that would have counted the row — is never reached. The v6 step
# list therefore opens with a guarded pre-repair: rows failing
# ``json_valid(aliases)`` are rewritten to the fail-soft residue ``'[]'``
# (the same residue ``_backfill_entity_norm`` writes and the gate's
# ``loads`` default sees) BEFORE any add-column step runs, and the count
# is logged under the same ``migration.backfill_alias_corrupt`` event the
# backfill uses. Valid-JSON-but-not-a-list blobs pass ``json_valid`` and
# so do not wedge; they remain the backfill's to count.


async def test_v5_shape_corrupt_blob_migrates_to_v6(tmp_path: Path) -> None:
    """A v5 database carrying a corrupt blob BEFORE the adds reaches v6.

    This is the exact shape ``test_a_corrupt_alias_blob_is_backfilled_
    and_counted_in_the_log`` declines to construct: the corrupt row is
    written while the database is still in the version-5 shape, before
    any column add. At HEAD this pins the wedge — ``connect()`` raises
    ``StorageError`` (CHECK constraint failed) and the database stays at
    v5. With the pre-repair step first in the v6 list the migration
    completes: the raw blob is the residue ``'[]'``, the norms are the
    real fold (an empty alias list, not an error), exactly one
    corrupt-count line is emitted, and a re-run of the v6 steps against
    the repaired shape emits nothing a second time.
    """
    import structlog.testing

    path = tmp_path / "paa.db"
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v5(path)

    corrupt_id = "00000000-0000-0000-0000-0000000000c1"
    healthy_id = "00000000-0000-0000-0000-0000000000c2"
    conn = _raw(path)
    try:
        # The wedge order: the corrupt row predates every column add.
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, created_at, updated_at) "
            "VALUES (?, 'project', 'Corrupt Service', 'not json at all', ?, ?)",
            (corrupt_id, _STAMP, _STAMP),
        )
        conn.execute("PRAGMA ignore_check_constraints=OFF")
        conn.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, created_at, updated_at) "
            "VALUES (?, 'project', 'Healthy Service', '[\"Gadget\"]', ?, ?)",
            (healthy_id, _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()

    db = Database(path)
    with structlog.testing.capture_logs() as captured:
        await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        rows = await db.fetch_all(
            "SELECT id, aliases, canonical_name_norm, aliases_norm "
            "FROM hot_serving_entity_index ORDER BY id"
        )
        by_id = {str(row["id"]): row for row in rows}
        # The raw blob is the fail-soft residue; the norms are the real fold.
        assert by_id[corrupt_id]["aliases"] == "[]"
        assert by_id[corrupt_id]["canonical_name_norm"] == "corrupt service"
        assert by_id[corrupt_id]["aliases_norm"] == "[]"
        assert by_id[healthy_id]["aliases"] == '["Gadget"]'
        assert by_id[healthy_id]["canonical_name_norm"] == "healthy service"
        assert by_id[healthy_id]["aliases_norm"] == '["gadget"]'
    finally:
        await db.close()

    backfills = [e for e in captured if e.get("event") == "migration.backfill_alias_corrupt"]
    assert len(backfills) == 1
    assert backfills[0]["corrupt_rows"] == 1

    # Idempotency: rewind the log to the pre-v6 version so the v6 steps
    # re-run against the repaired shape (and every later version — v7's
    # marketplace-kind step among them — re-runs behind it, a no-op by
    # its own guard). The pre-repair guard ("no row fails json_valid")
    # and the backfill guard ("no row is unnormalised") are both false
    # now, so nothing is rewritten and no second corrupt-count line is
    # emitted.
    conn = _raw(path)
    try:
        conn.execute("DELETE FROM schema_migrations WHERE version > 5")
        conn.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (5, _STAMP, description_for(5)),
        )
        conn.commit()
    finally:
        conn.close()

    db = Database(path)
    with structlog.testing.capture_logs() as again:
        await db.connect()
    try:
        assert await _versions(db) == list(range(1, SCHEMA_VERSION + 1))
        rows = await db.fetch_all(
            "SELECT aliases, canonical_name_norm, aliases_norm "
            "FROM hot_serving_entity_index ORDER BY id"
        )
        assert [row["aliases"] for row in rows] == ["[]", '["Gadget"]']
        assert [row["canonical_name_norm"] for row in rows] == [
            "corrupt service",
            "healthy service",
        ]
    finally:
        await db.close()
    assert [e for e in again if e.get("event") == "migration.backfill_alias_corrupt"] == []


async def _pg_downgrade_to_v5(dsn: str) -> None:
    """Turn a server database back into the version-5 entity shape."""
    await _pg_execute(
        dsn, "ALTER TABLE hot_serving_entity_index DROP COLUMN IF EXISTS aliases_norm"
    )
    await _pg_execute(
        dsn,
        "ALTER TABLE hot_serving_entity_index DROP COLUMN IF EXISTS canonical_name_norm",
    )
    await _pg_execute(dsn, "DELETE FROM schema_migrations WHERE version > 5")
    await _pg_execute(
        dsn,
        "INSERT INTO schema_migrations(version, applied_at, description) "
        "VALUES (%s, now(), %s) ON CONFLICT (version) DO NOTHING",
        (5, description_for(5)),
    )


@pytest.mark.requires_postgres
@pytest.mark.skipif(
    not HAS_PSYCOPG or not DSN,
    reason="needs the 'postgres' extra and PAA_TEST_POSTGRES_DSN",
)
async def test_postgres_v5_shape_corrupt_blob_migrates_to_v6(
    postgres_dsn: str,
) -> None:
    """A v5 server database carrying a corrupt blob migrates to v6.

    The PostgreSQL half of the wedge repair, and the documented choice
    behind it: the PG schema declares no ``json_valid`` CHECK
    (``schema_postgres.sql:209-210`` carries only the importance /
    confidence CHECKs) and ``ADD COLUMN`` does not re-validate existing
    rows, so there is no wedge to repair. The pre-repair step's PG half
    is therefore a documented no-op — shipped here as that choice, not
    as an oversight. The backfill already fires on this engine: it
    counts the row under the same ``migration.backfill_alias_corrupt``
    event and writes ``aliases_norm = '[]'``, and readers see the raw
    blob through the fail-soft ``loads`` default. Rewriting the raw
    blob on PostgreSQL would change stored data without unblocking
    anything, so the raw residue is left as written; the migrated norms
    — the columns reads measure — are the same as SQLite's.
    """
    import structlog.testing

    from paa.storage.relational.postgres import PostgresDatabase

    stamp = datetime(2026, 1, 1, tzinfo=UTC)

    db = PostgresDatabase(postgres_dsn)
    await db.connect()
    await db.close()
    await _pg_downgrade_to_v5(postgres_dsn)
    await _pg_execute(
        postgres_dsn,
        "INSERT INTO hot_serving_entity_index "
        "(id, class, canonical_name, aliases, created_at, updated_at) "
        "VALUES (%s, 'project', 'Corrupt Service', 'not json at all', %s, %s)",
        (uuid.uuid4(), stamp, stamp),
    )

    db = PostgresDatabase(postgres_dsn)
    with structlog.testing.capture_logs() as captured:
        await db.connect()
    try:
        rows = await db.fetch_all("SELECT version FROM schema_migrations ORDER BY version")
        assert [int(row["version"]) for row in rows] == list(
            range(1, SCHEMA_VERSION + 1)
        )
        rows = await db.fetch_all(
            "SELECT aliases, canonical_name_norm, aliases_norm "
            "FROM hot_serving_entity_index"
        )
        assert len(rows) == 1
        row = rows[0]
        assert row["canonical_name_norm"] == "corrupt service"
        assert row["aliases_norm"] == "[]"
        # Documented no-op, pinned: the raw blob is left as written.
        assert row["aliases"] == "not json at all"
    finally:
        await db.close()

    backfills = [e for e in captured if e.get("event") == "migration.backfill_alias_corrupt"]
    assert len(backfills) == 1
    assert backfills[0]["corrupt_rows"] == 1

