"""The contentless FTS sync contract on the migrate-forward path (WS-H8).

Why this file exists
--------------------
``hot_serving_entity_fts`` is a *contentless* FTS5 table (``content=''``):
it holds no copy of the text it indexes, so nothing can rebuild it from
itself — the only record of a row's trigrams is the text the sync triggers
were handed when the row was written. That makes the migrate-forward path a
contract of its own:

* a database at version 5 carries entity rows whose trigrams were indexed
  from the **raw** columns by the v5 triggers (the raw ``aliases`` blob is
  ``ensure_ascii=True`` text, so a non-ASCII alias was indexed as its
  ``\\uXXXX`` *escape sequence*);
* the v6 migration swaps the triggers to index the stored-normalised text
  and backfills the norm columns. The backfill's ``UPDATE`` fires the new
  update trigger, but the trigger's ``'delete'`` half is handed the row's
  *old* normalised values — ``NULL``, for a row that has never been
  normalised — and a contentless table's ``'delete'`` removes exactly the
  tokens it is handed, no more. The raw-text trigrams the v5 triggers
  indexed are therefore never removed: they stay in the index as ghost
  entries no freshly-built store holds, and — because every later
  ``UPDATE``/``DELETE`` fires the *norm* triggers, which only ever remove
  the normalised tokens — they stay there permanently.

The measurable consequence: a trigram query whose grams overlap the raw
escaped blob (``"u00e9"``, the ``\\u00e9`` of ``éclair``) is answered by
the migrated store and not by a fresh one, and the divergence survives
later edits of the row. The contract under test is therefore the strongest
one available: **a migrated store must answer trigram queries identically
to a freshly-built store over the same data** — the same candidate query
the repository's fuzzy rung sends (``SqliteDialect.entity_candidates_sql``,
both phrase and broad modes), over the same corpus written the way each
substrate's history writes it.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from paa.memory.facts import _trigrams
from paa.storage.relational.database import Database, dumps
from paa.storage.relational.dialect import SqliteDialect, fold_case
from paa.storage.relational.migrations import SCHEMA_VERSION, description_for

_TABLE = "hot_serving_entity_index"
_CANONICAL_NORM = "canonical_name_norm"
_ALIASES_NORM = "aliases_norm"
_STAMP = "2026-01-01T00:00:00+00:00"

#: The corpus both stores hold. The éclair alias is the divergent one: its
#: raw blob is escaped, so the v5 triggers indexed the escape sequence's
#: trigrams, while the current triggers index the folded, non-escaped
#: text's. İstanbul exercises the one code point whose Python fold changes
#: the length — its raw and normalised trigrams differ too, but the
#: runtime's queries are always folded before they reach the index, so it
#: must answer the same on both substrates rather than diverge.
_ROWS: tuple[tuple[str, str, list[str]], ...] = (
    ("00000000-0000-0000-0000-0000000000e1", "Widget Service", ["Gadget Assembly"]),
    ("00000000-0000-0000-0000-0000000000e2", "Widget Services", ["éclair"]),
    ("00000000-0000-0000-0000-0000000000e3", "İstanbul", []),
)

#: The terms the two stores are asked, through the repository's own
#: candidate query. The ``u00e9`` / ``00e9`` grams are the ghost probe:
#: they appear in the raw escaped blob and in nothing a fresh store holds.
_TERMS: tuple[str, ...] = (
    "éclair",
    "widget",
    "gadget",
    "istanbul",
    "u00e9",
    "00e9",
)

#: The v5-era FTS sync: the triggers indexed the raw columns.
_OLD_TRIGGERS: dict[str, str] = {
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


def _raw(path: Path) -> sqlite3.Connection:
    """A plain connection, for writing rows behind the runtime's back."""
    return sqlite3.connect(path)


def _rewind_to_v5(path: Path) -> None:
    """Rewind the version log to version 5."""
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


def _downgrade_to_v5(path: Path) -> None:
    """Turn a current database back into the version-5 shape, without rows.

    The inverse of v6: drop the two normalised columns and restore the
    three FTS triggers to the old (raw) form, then rewind the log. The
    triggers are dropped before the columns — SQLite refuses to drop a
    column a trigger still references.
    """
    conn = _raw(path)
    try:
        for name in _OLD_TRIGGERS:
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_ALIASES_NORM}")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN {_CANONICAL_NORM}")
        for _name, statement in _OLD_TRIGGERS.items():
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()
    _rewind_to_v5(path)


def _norm_values(canonical_name: str, aliases: list[str]) -> tuple[str, str]:
    """The stored fold of one row — the same text the v6 backfill writes."""
    folded = [fold_case(alias) for alias in aliases]
    return fold_case(canonical_name), json.dumps(folded, ensure_ascii=False, separators=(",", ":"))


def _write_v5_row(path: Path, entity_id: str, canonical_name: str, aliases: list[str]) -> None:
    """Write one entity row at the v5 shape, while the raw triggers are live.

    The insert fires the v5 sync, so the row's trigrams are indexed from
    the raw columns — the escaped alias blob included. This is the state
    every row written before the migration is in.
    """
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, created_at, updated_at) "
            "VALUES (?, 'thing', ?, ?, ?, ?)",
            (entity_id, canonical_name, dumps(aliases), _STAMP, _STAMP),
        )
        conn.commit()
    finally:
        conn.close()


def _write_current_row(path: Path, entity_id: str, canonical_name: str, aliases: list[str]) -> None:
    """Write one entity row through the current shape's sync.

    The row carries its stored fold — the same values the v6 backfill
    computes — and the insert fires the current triggers, so the row's
    trigrams are indexed from the normalised text. This is what the same
    data looks like on a store that was built fresh.
    """
    canonical_norm, aliases_norm = _norm_values(canonical_name, aliases)
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, "
            f"{_CANONICAL_NORM}, {_ALIASES_NORM}, created_at, updated_at) "
            "VALUES (?, 'thing', ?, ?, ?, ?, ?, ?)",
            (
                entity_id,
                canonical_name,
                dumps(aliases),
                canonical_norm,
                aliases_norm,
                _STAMP,
                _STAMP,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _update_row_aliases(
    path: Path, entity_id: str, canonical_name: str, aliases: list[str]
) -> None:
    """Rewrite one row's aliases, the way the runtime's refresh does.

    Both the raw blob and the stored fold are rewritten together, and the
    update fires the live sync triggers — the *current* ones, which hand
    the 'delete' command the row's old normalised values.
    """
    canonical_norm, aliases_norm = _norm_values(canonical_name, aliases)
    conn = _raw(path)
    try:
        conn.execute(
            "UPDATE hot_serving_entity_index "
            "SET canonical_name = ?, aliases = ?, "
            f"{_CANONICAL_NORM} = ?, {_ALIASES_NORM} = ? WHERE id = ?",
            (canonical_name, dumps(aliases), canonical_norm, aliases_norm, entity_id),
        )
        conn.commit()
    finally:
        conn.close()


async def _candidate_ids(db: Database, term: str, mode: str, limit: int = 50) -> list[str]:
    """The entity ids the repository's candidate query returns for ``term``.

    The statement is the dialect's own — the same SQL the fuzzy rung sends,
    built from the same grams — so the comparison measures the contract the
    runtime relies on rather than a hand-rolled approximation of it.
    """
    grams = tuple(sorted(_trigrams(term)))
    if not grams:
        return []
    sql, params = SqliteDialect().entity_candidates_sql(
        mode=mode,
        term=term,
        grams=grams,
        limit=limit,  # type: ignore[arg-type]
    )
    rows: Any = await db.fetch_all(sql, params)
    return [str(row["id"]) for row in rows]


async def _migrated_store(path: Path) -> Database:
    """A store that carried the corpus from version 5 to the current one.

    The rows are written while the database is at the v5 shape — so the
    v5 sync indexed their raw text — and the connection that follows
    migrates the database forward.
    """
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v5(path)
    for entity_id, canonical_name, aliases in _ROWS:
        _write_v5_row(path, entity_id, canonical_name, aliases)
    migrated = Database(path)
    await migrated.connect()
    return migrated


async def _fresh_store(path: Path) -> Database:
    """A store built outright, holding the same corpus through today's sync."""
    db = Database(path)
    await db.connect()
    await db.close()
    for entity_id, canonical_name, aliases in _ROWS:
        _write_current_row(path, entity_id, canonical_name, aliases)
    fresh = Database(path)
    await fresh.connect()
    return fresh


async def _assert_identical_candidates(migrated: Database, fresh: Database) -> None:
    """Every term, both modes: the two stores answer the same ids in order."""
    for term in _TERMS:
        for mode in ("phrase", "broad"):
            migrated_ids = await _candidate_ids(migrated, term, mode)
            fresh_ids = await _candidate_ids(fresh, term, mode)
            assert migrated_ids == fresh_ids, (term, mode, migrated_ids, fresh_ids)


async def test_a_migrated_store_answers_trigram_queries_like_a_fresh_one(
    tmp_path: Path,
) -> None:
    """The contract: carried forward and built outright answer the same.

    The ghost grams are the failure this test exists for: on the broken
    migrate-forward path the éclair row's raw blob was indexed as
    ``["\\u00e9clair"]`` and never removed, so the term ``u00e9`` — grams
    that appear in the escape sequence and in nothing a fresh store holds —
    resolves to the row on the migrated store and to nothing on the fresh
    one.
    """
    migrated = await _migrated_store(tmp_path / "migrated.db")
    fresh = await _fresh_store(tmp_path / "fresh.db")
    try:
        versions = await migrated.fetch_all(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        assert [int(row["version"]) for row in versions] == list(range(1, SCHEMA_VERSION + 1))
        await _assert_identical_candidates(migrated, fresh)
    finally:
        await migrated.close()
        await fresh.close()


async def test_ghost_trigrams_do_not_survive_a_later_edit_of_the_row(
    tmp_path: Path,
) -> None:
    """The ghosts are permanent on the broken path — and must not be.

    Once the row's aliases change, the live sync can only ever remove the
    *normalised* tokens (that is all the triggers are handed), so a ghost
    that survived the migration answers queries about text the row no
    longer holds — forever. The same edit is applied to both stores, and
    they must still answer identically.
    """
    migrated = await _migrated_store(tmp_path / "migrated.db")
    fresh = await _fresh_store(tmp_path / "fresh.db")
    try:
        await migrated.close()
        await fresh.close()
        entity_id = _ROWS[1][0]
        for path in (tmp_path / "migrated.db", tmp_path / "fresh.db"):
            _update_row_aliases(path, entity_id, "Widget Services", ["meringue"])
        migrated = Database(tmp_path / "migrated.db")
        await migrated.connect()
        fresh = Database(tmp_path / "fresh.db")
        await fresh.connect()
        await _assert_identical_candidates(migrated, fresh)
    finally:
        await migrated.close()
        await fresh.close()
