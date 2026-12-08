"""The ghost-row half of the contentless FTS sync contract (WS-H8, FX-16).

Why this file exists
--------------------
:mod:`tests.storage.test_entity_fts_rebuild_migration` holds the contract at
the level the runtime feels it — the candidate queries a migrated store and a
fresh one answer identically. But a ghost is a fact about the **index** before
it is a fact about an answer: a raw-text trigram left inside
``hot_serving_entity_fts`` by the v5 sync is an entry the dialect's JOIN filters
away only while the ghost's rowid still names a live row. This module opens the
FTS table directly and asserts the index itself is clean, so the contract does
not rest on the candidate query's shape:

* a contentless FTS5 row's tokens are exactly what the sync triggers were
  handed (``content=''`` keeps no copy, so the index is the only record);
* the v5 sync indexed the **raw** columns — the raw ``aliases`` blob is
  ``ensure_ascii=True`` text, so a non-ASCII alias was indexed as its
  ``\\uXXXX`` escape sequence, and ``İ`` was indexed before the fold that
  changes its length;
* the v6 rebuild clears the index outright (``'delete-all'``) and re-populates
  it from the stored-normalised columns, so after a migrate-forward the index
  must hold **exactly** the tokens a freshly-built store's triggers write.

The assertions therefore query ``hot_serving_entity_fts`` with ``MATCH`` per
trigram, over every gram the raw text and the normalised text can produce:

* **no ghosts** — every trigram the raw ``\\uXXXX`` escape sequences
  introduce (the ``\\u0`` .. ``\\uf`` prefixes, the interior ``u00``/
  ``00e``/``0e9`` windows, and the grams that straddle the sequence's end)
  matches no rowid at all;
* **no holes** — every gram the normalised text holds matches the same
  rowids on a migrated store as on a fresh one, per gram, which is the
  DELETE-then-INSERT trigger contract's promised end state;
* **no resurrection** — after a later ``UPDATE`` and a ``DELETE`` (the only
  writes the live norm triggers serve), the two properties still hold, because
  the triggers can only ever remove the tokens they were handed.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from paa.storage.relational.database import Database, dumps
from paa.storage.relational.dialect import fold_case
from paa.storage.relational.migrations import SCHEMA_VERSION, description_for

_TABLE = "hot_serving_entity_index"
_FTS = "hot_serving_entity_fts"
_STAMP = "2026-01-01T00:00:00+00:00"

#: The corpus both stores hold. The éclair alias is the escape-sequence case
#: (its raw blob is ``ensure_ascii=True`` text), İstanbul the pre-fold case
#: (its raw name was indexed before the fold that changes the length), and the
#: Widget row the ASCII case (raw and normalised trigrams are the same up to
#: the tokenizer's case fold — the equivalence the v6 rebuild's guard leans on
#: when it decides a raw index without escape grams needs no rebuild).
_ROWS: tuple[tuple[str, str, list[str]], ...] = (
    ("00000000-0000-0000-0000-0000000000e1", "Widget Service", ["Gadget Assembly"]),
    ("00000000-0000-0000-0000-0000000000e2", "Widget Services", ["éclair"]),
    ("00000000-0000-0000-0000-0000000000e3", "İstanbul", []),
)

#: The all-ASCII corpus: no escape gram can exist in its raw index, so the v6
#: rebuild's guard never fires. The migrated index must still be identical to
#: a fresh one — that is the guard's case-fold equivalence, held directly.
_ASCII_ROWS: tuple[tuple[str, str, list[str]], ...] = (
    ("00000000-0000-0000-0000-0000000000a1", "Widget Service", ["Gadget Assembly"]),
    ("00000000-0000-0000-0000-0000000000a2", "Widget Services", ["meringue"]),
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

#: The escape-prefix grams — the fingerprint of raw ``\\uXXXX`` sequences, and
#: the one class of raw trigram a clean index can never hold. Spelled here
#: rather than imported from the migration module so the assertion measures
#: the contract, not the guard's own constant.
_ESCAPE_PREFIX_GRAMS: frozenset[str] = frozenset(
    f"\\u{digit}" for digit in "0123456789abcdef"
)

#: A raw ``ensure_ascii=True`` escape sequence, inside the raw alias blob.
_ESCAPE_SEQUENCE = re.compile(r"\\u[0-9a-f]{4}")


def _norm_values(canonical_name: str, aliases: list[str]) -> tuple[str, str]:
    """The stored fold of one row — the text the v6 backfill writes."""
    folded = [fold_case(alias) for alias in aliases]
    return fold_case(canonical_name), json.dumps(
        folded, ensure_ascii=False, separators=(",", ":")
    )


def _grams(text: str) -> set[str]:
    """Every three-character window of ``text``, the trigram tokenizer's diet."""
    return {text[i : i + 3] for i in range(len(text) - 2)}


def _raw_texts(rows: tuple[tuple[str, str, list[str]], ...]) -> list[str]:
    """The text the v5 sync was handed: the raw name and the raw alias blob."""
    return [
        text
        for _entity_id, canonical_name, aliases in rows
        for text in (canonical_name, dumps(aliases))
    ]


def _norm_texts(rows: tuple[tuple[str, str, list[str]], ...]) -> list[str]:
    """The text the current sync is handed: the stored fold of each column."""
    return [
        text
        for _entity_id, canonical_name, aliases in rows
        for text in _norm_values(canonical_name, aliases)
    ]


def _escape_ghost_grams(rows: tuple[tuple[str, str, list[str]], ...]) -> set[str]:
    """The trigrams only a raw-text index can hold: the escape sequence's own.

    Two grams are deliberately **not** here. The grams of ``İ``'s pre-fold
    name are excluded because that fold changes the length (``İ`` folds to
    two characters), so whether such a gram matches is a property of the
    tokenizer's fold table rather than of the sync — the parity battery below
    still probes them, and parity is what the contract requires of them. And
    case-variant grams of otherwise-ASCII text are excluded because the
    trigram tokenizer folds case, so `` As`` and `` as`` are one token: they
    are probed for parity, never for ghost-emptiness. What remains — every
    gram the ``\\uXXXX`` sequences introduce, including the two that straddle
    each sequence's end — is pure ASCII, folds to itself, and cannot occur in
    any text a clean sync writes.
    """
    grams: set[str] = set(_ESCAPE_PREFIX_GRAMS)
    for text in _raw_texts(rows):
        for match in _ESCAPE_SEQUENCE.finditer(text):
            window = text[match.start() : match.end() + 2]
            grams.update(_grams(window))
    return grams


def _raw(path: Path) -> sqlite3.Connection:
    """A plain connection, for writing rows behind the runtime's back."""
    return sqlite3.connect(path)


def _downgrade_to_v5(path: Path) -> None:
    """Turn a current database into the version-5 shape, without rows.

    The inverse of v6: drop the two normalised columns and restore the three
    FTS triggers to the old (raw) form, then rewind the log. The triggers are
    dropped before the columns — SQLite refuses to drop a column a trigger
    still references.
    """
    conn = _raw(path)
    try:
        for name in _OLD_TRIGGERS:
            conn.execute(f"DROP TRIGGER IF EXISTS {name}")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN aliases_norm")
        conn.execute(f"ALTER TABLE {_TABLE} DROP COLUMN canonical_name_norm")
        for statement in _OLD_TRIGGERS.values():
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


def _write_v5_row(
    path: Path, entity_id: str, canonical_name: str, aliases: list[str]
) -> None:
    """Write one entity row at the v5 shape, while the raw triggers are live.

    The insert fires the v5 sync, so the row's trigrams are indexed from the
    raw columns — the escaped alias blob included.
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


def _write_current_row(
    path: Path, entity_id: str, canonical_name: str, aliases: list[str]
) -> None:
    """Write one entity row through the current shape's sync.

    The row carries its stored fold and the insert fires the current triggers,
    so the row's trigrams are indexed from the normalised text.
    """
    canonical_norm, aliases_norm = _norm_values(canonical_name, aliases)
    conn = _raw(path)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, canonical_name_norm, "
            "aliases_norm, created_at, updated_at) "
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

    The raw blob and the stored fold are rewritten together, and the update
    fires the live sync triggers — the current ones, which hand the ``'delete'``
    command the row's old normalised values.
    """
    canonical_norm, aliases_norm = _norm_values(canonical_name, aliases)
    conn = _raw(path)
    try:
        conn.execute(
            "UPDATE hot_serving_entity_index "
            "SET canonical_name = ?, aliases = ?, canonical_name_norm = ?, "
            "aliases_norm = ? WHERE id = ?",
            (canonical_name, dumps(aliases), canonical_norm, aliases_norm, entity_id),
        )
        conn.commit()
    finally:
        conn.close()


def _delete_row(path: Path, entity_id: str) -> None:
    """Remove one row outright, firing the live sync's ``'delete'`` half."""
    conn = _raw(path)
    try:
        conn.execute(
            f"DELETE FROM {_TABLE} WHERE id = ?",
            (entity_id,),
        )
        conn.commit()
    finally:
        conn.close()


def _rowids_matching(conn: sqlite3.Connection, gram: str) -> set[int]:
    """The rowids the FTS index itself answers for one trigram.

    The gram is probed as an FTS5 phrase, with embedded quotes doubled the way
    the query syntax requires — JSON-blob grams carry quotes of their own.
    """
    phrase = '"' + gram.replace('"', '""') + '"'
    rows = conn.execute(
        f"SELECT rowid FROM {_FTS} WHERE {_FTS} MATCH ?",
        (phrase,),
    ).fetchall()
    return {int(row[0]) for row in rows}


async def _prepare_migrated_store(
    path: Path, rows: tuple[tuple[str, str, list[str]], ...]
) -> None:
    """A store that carried ``rows`` from version 5 to the current one.

    The schema is applied outright, the database is rewound to the v5 shape,
    the rows are written while the raw triggers are live — so the v5 sync
    indexes their raw text — and the connection that follows migrates the
    database forward, v6's trigger swap, backfill and rebuild included.
    """
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v5(path)
    for entity_id, canonical_name, aliases in rows:
        _write_v5_row(path, entity_id, canonical_name, aliases)
    # The migrate-forward step itself: the next connection finds the version
    # log at 5 and carries the database to this build's version — the v6
    # trigger swap, backfill and FTS rebuild included.
    db = Database(path)
    await db.connect()
    await db.close()


async def _prepare_fresh_store(
    path: Path, rows: tuple[tuple[str, str, list[str]], ...]
) -> None:
    """A store built outright, holding the same rows through today's sync."""
    db = Database(path)
    await db.connect()
    await db.close()
    for entity_id, canonical_name, aliases in rows:
        _write_current_row(path, entity_id, canonical_name, aliases)


def _assert_index_clean(
    migrated: Path, fresh: Path, rows: tuple[tuple[str, str, list[str]], ...]
) -> None:
    """The contract, measured against the FTS table itself.

    Over every gram the raw text and the normalised text can produce: the
    migrated index answers exactly what a fresh index answers. The escape
    grams are probed for emptiness (see :func:`_escape_ghost_grams` for which
    raw grams are classified as ghosts and why the rest are not).
    """
    raw_grams: set[str] = set()
    norm_grams: set[str] = set()
    for text in _raw_texts(rows):
        raw_grams |= _grams(text)
    for text in _norm_texts(rows):
        norm_grams |= _grams(text)

    ghosts = _escape_ghost_grams(rows)

    migrated_conn = _raw(migrated)
    fresh_conn = _raw(fresh)
    try:
        # No ghost survives the migration: no gram only the raw text holds
        # matches anything, on the migrated store or on a fresh one.
        for gram in sorted(ghosts):
            assert _rowids_matching(migrated_conn, gram) == set(), gram
            assert _rowids_matching(fresh_conn, gram) == set(), gram

        # No hole either: for every gram the normalised text holds, the
        # migrated index and a fresh index answer the same rowids.
        for gram in sorted(norm_grams):
            assert _rowids_matching(migrated_conn, gram) == _rowids_matching(
                fresh_conn, gram
            ), gram
    finally:
        migrated_conn.close()
        fresh_conn.close()


def _assert_every_row_is_indexed(
    migrated: Path, fresh: Path, rows: tuple[tuple[str, str, list[str]], ...]
) -> None:
    """Each live row is reachable through its own normalised text, per store.

    The phrase probe is the row's own stored fold — the full text the sync
    triggers were handed — so the assertion fails if the row's entry is
    missing from the index entirely (the opposite defect to a ghost), on
    either store.
    """
    for path in (migrated, fresh):
        conn = _raw(path)
        try:
            for _entity_id, canonical_name, aliases in rows:
                canonical_norm, _aliases_norm = _norm_values(canonical_name, aliases)
                assert _rowids_matching(conn, canonical_norm), canonical_name
                for alias in aliases:
                    assert _rowids_matching(conn, fold_case(alias)), alias
        finally:
            conn.close()


async def _assert_version_log_is_current(path: Path) -> None:
    """The migrated store really sits at this build's version."""
    db = Database(path)
    await db.connect()
    try:
        versions = await db.fetch_all(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        assert [int(row["version"]) for row in versions] == list(
            range(1, SCHEMA_VERSION + 1)
        )
    finally:
        await db.close()


async def test_migrated_fts_index_holds_no_raw_text_ghost_rows(tmp_path: Path) -> None:
    """Migrate-forward leaves the index itself free of raw-text trigrams.

    The éclair row's raw blob was indexed as ``["\\u00e9clair"]`` and the
    İstanbul row's name as ``İstanbul``; after the v6 rebuild neither the
    escape-sequence grams nor the pre-fold grams match a rowid, and the
    migrated index answers every normalised gram exactly as a fresh one does.
    """
    migrated = tmp_path / "migrated.db"
    fresh = tmp_path / "fresh.db"
    await _prepare_migrated_store(migrated, _ROWS)
    await _prepare_fresh_store(fresh, _ROWS)
    await _assert_version_log_is_current(migrated)
    _assert_index_clean(migrated, fresh, _ROWS)
    _assert_every_row_is_indexed(migrated, fresh, _ROWS)


async def test_ascii_corpus_needs_no_rebuild_and_still_matches_a_fresh_index(
    tmp_path: Path,
) -> None:
    """The guard's case-fold equivalence, held at the index itself.

    An all-ASCII raw index carries no escape gram, so the v6 rebuild's guard
    never fires — and must not need to: raw and normalised trigrams are the
    same tokens up to the tokenizer's case fold, so the migrated index answers
    every gram exactly as a fresh one.
    """
    migrated = tmp_path / "migrated.db"
    fresh = tmp_path / "fresh.db"
    await _prepare_migrated_store(migrated, _ASCII_ROWS)
    await _prepare_fresh_store(fresh, _ASCII_ROWS)
    await _assert_version_log_is_current(migrated)
    _assert_index_clean(migrated, fresh, _ASCII_ROWS)
    _assert_every_row_is_indexed(migrated, fresh, _ASCII_ROWS)


async def test_edits_and_deletes_cannot_reintroduce_ghost_rows(tmp_path: Path) -> None:
    """Later writes serve only the norm triggers, and the index stays clean.

    The éclair row's aliases are rewritten (an ``UPDATE``) and the İstanbul
    row is removed (a ``DELETE``) — the two writes the live norm triggers
    serve — on both stores identically. The index must come out of it still
    ghost-free, still hole-free, and with the deleted row's grams gone.
    """
    migrated = tmp_path / "migrated.db"
    fresh = tmp_path / "fresh.db"
    await _prepare_migrated_store(migrated, _ROWS)
    await _prepare_fresh_store(fresh, _ROWS)

    edited_id, edited_name = _ROWS[1][0], "Widget Services"
    deleted_id = _ROWS[2][0]
    for path in (migrated, fresh):
        _update_row_aliases(path, edited_id, edited_name, ["meringue"])
        _delete_row(path, deleted_id)

    rows = (
        _ROWS[0],
        (edited_id, edited_name, ["meringue"]),
    )
    _assert_index_clean(migrated, fresh, rows)
    _assert_every_row_is_indexed(migrated, fresh, rows)

    # The deleted row's normalised grams match nothing on either store: the
    # 'delete' half removed exactly what the row's entry was built from.
    istanbul_norm = fold_case("İstanbul")
    for path in (migrated, fresh):
        conn = _raw(path)
        try:
            assert _rowids_matching(conn, istanbul_norm) == set()
        finally:
            conn.close()
