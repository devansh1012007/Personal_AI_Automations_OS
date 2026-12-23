"""The direct ghost-row probe on the contentless FTS index (WS-H8).

Why this file exists
--------------------
``tests/storage/test_entity_fts_rebuild_migration.py`` measures the
migrate-forward contract the way the runtime does — through the dialect's
candidate query. This file looks at the index **itself**: it opens
``hot_serving_entity_fts`` with a ``MATCH`` per trigram and asks what tokens
the index actually holds. The distinction matters because a candidate query
can only ever ask about terms somebody thinks of; a ghost row is a token
*nothing* in the runtime would ever ask about — the ``\\uXXXX`` escape
sequence a v5 sync indexed from a raw aliases blob — and it can only be
caught by asking the index about it directly.

The mechanism (the sibling file carries the full account): a database at
version 5 carries entity rows whose trigrams were indexed from the **raw**
columns by the v5 triggers, and the raw ``aliases`` blob is
``ensure_ascii=True`` text, so a non-ASCII alias was indexed as its
``\\uXXXX`` *escape sequence*. The v6 migration swaps the triggers to index
the stored-normalised text, backfills the norm columns, and rebuilds the
index outright — FTS5's ``'delete-all'`` plus a full re-populate from the
stored-normalised columns, guarded by the escape-gram probe. On the repaired
path the rebuilt index holds exactly the tokens a freshly-built store's
triggers would have written. The contract this file pins, held directly at
the index:

* every gram a raw ``\\uXXXX`` escape sequence introduces — the sixteen
  escape-prefix grams ``\\u0`` .. ``\\uf``, the sequence's interior windows,
  and the grams that straddle its end into the text that follows — matches
  **no rowid** on a migrated store. Those grams are pure ASCII, fold to
  themselves, and cannot occur in text a clean sync writes, so a match is a
  ghost row by construction;
* for **every** gram of the raw and the normalised corpus text, the migrated
  index answers exactly the rowids a fresh store answers — no ghosts (a
  rowid the fresh index does not know) and no holes (one it would);
* every live row is reachable through its own stored fold — the opposite
  defect, a *missing* entry: the rebuild must not throw away tokens a row
  genuinely holds.

Deliberately *not* ghost-classified
-----------------------------------
Ghost classification is restricted to pure-ASCII escape-sequence grams.
Case-variant grams (`` As`` against `` as``) are probed for parity only: the
trigram tokenizer folds case on both the indexed text and the query, so raw
``"Widget"`` and normalised ``"widget"`` produce the same tokens and a
raw-indexed row is already indistinguishable from a fresh one. İstanbul's
fold is probed for parity only as well — its fold changes length, and match
behaviour there is a property of the tokenizer's fold table, not of the
sync: both stores hold the identical stored fold, so whatever the fold table
does, it does to both.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from paa.memory.facts import _trigrams
from paa.storage.relational.database import Database, dumps
from paa.storage.relational.dialect import _fts_phrase, fold_case
from paa.storage.relational.migrations import description_for

_TABLE = "hot_serving_entity_index"
_FTS = "hot_serving_entity_fts"
_CANONICAL_NORM = "canonical_name_norm"
_ALIASES_NORM = "aliases_norm"
_STAMP = "2026-01-01T00:00:00+00:00"

#: The corpus both stores hold. The éclair alias is the divergent one: its
#: raw blob is escaped, so the v5 triggers indexed the escape sequence's
#: trigrams while the current triggers index the folded, non-escaped text's.
#: İstanbul exercises the one code point whose Python fold changes the
#: length — probed for parity, never for ghosthood (see the module note).
_ROWS: tuple[tuple[str, str, list[str]], ...] = (
    ("00000000-0000-0000-0000-0000000000e1", "Widget Service", ["Gadget Assembly"]),
    ("00000000-0000-0000-0000-0000000000e2", "Widget Services", ["éclair"]),
    ("00000000-0000-0000-0000-0000000000e3", "İstanbul", []),
)

#: The all-ASCII corpus: the case where the v6 rebuild's guard never fires.
#: Nothing here can produce an escape sequence, so the migrated index keeps
#: whatever the v5 sync wrote — raw text with its capitals — and parity with
#: a fresh index must hold purely through the tokenizer's case fold. This is
#: the equivalence the rebuild's guard leans on, held directly at the index.
_ASCII_ROWS: tuple[tuple[str, str, list[str]], ...] = (
    ("00000000-0000-0000-0000-0000000000b1", "Widget Service", ["Gadget Assembly"]),
    ("00000000-0000-0000-0000-0000000000b2", "Widget Services", ["Planning Service"]),
    ("00000000-0000-0000-0000-0000000000b3", "Assembly Line", []),
)

#: The v5-era FTS sync: the triggers indexed the raw columns. The same
#: statement text the migration contract test carries, for the same reason —
#: the downgrade has to restore the *old* sync verbatim, or the corpus below
#: would not be written the way v5 history wrote it.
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

#: One ``\uXXXX`` escape sequence in a raw blob — exactly the shape
#: ``json.dumps(ensure_ascii=True)`` writes for one non-ASCII code point.
_ESCAPE_SEQUENCE = re.compile(r"\\u[0-9a-f]{4}")

#: The sixteen escape-prefix grams — the fingerprint of raw-text trigrams,
#: and the one class the v6 rebuild's own guard probes with. ``\\u`` followed
#: by a hex digit cannot occur in text a clean sync writes (a clean blob
#: holds real characters, not escape sequences), so a match on any of them
#: is a ghost row, and the battery runs all sixteen rather than only the one
#: the corpus actually produced — the class is the invariant, not the member.
_ESCAPE_PREFIX_GRAMS: tuple[str, ...] = tuple(
    f"\\u{digit}" for digit in "0123456789abcdef"
)


# ---------------------------------------------------------------------------
# The gram batteries
# ---------------------------------------------------------------------------


def _escape_grams_of(raw_blob: str) -> tuple[str, ...]:
    """Every gram one raw blob's ``\\uXXXX`` sequences introduce, in order.

    Three kinds, per sequence:

    * the *interior windows* — the sequence's own three-character windows
      beyond the prefix (``u00``, ``00e``, ``0e9`` for ``\\u00e9``); the
      prefix window ``\\u0`` belongs to the prefix class below;
    * the two grams that *straddle the sequence's end* into whatever text
      follows it (``e9c`` and ``9cl`` where ``\\u00e9`` meets ``clair``) —
      the grams a clean index cannot hold because they carry the sequence's
      digits into real text.

    Deduplicated in first-seen order, so the battery is stable and the
    failure message names each gram once.
    """
    grams: list[str] = []
    for match in _ESCAPE_SEQUENCE.finditer(raw_blob):
        sequence = match.group(0)
        following = raw_blob[match.end() : match.end() + 2]
        grams.extend(sequence[i : i + 3] for i in range(1, len(sequence) - 2))
        if len(following) >= 1:
            grams.append(sequence[-2:] + following[:1])
        if len(following) >= 2:
            grams.append(sequence[-1:] + following[:2])
    return tuple(dict.fromkeys(grams))


def _ghost_grams(rows: tuple[tuple[str, str, list[str]], ...]) -> tuple[str, ...]:
    """The full ghost battery: the prefix class plus the corpus's own grams.

    The prefixes are fixed — all sixteen, the invariant the rebuild's guard
    probes — and every escape sequence the corpus's raw blobs actually
    contribute their interior windows and end-straddles on top.
    """
    grams = list(_ESCAPE_PREFIX_GRAMS)
    for _entity_id, _canonical, aliases in rows:
        grams.extend(_escape_grams_of(dumps(aliases)))
    return tuple(dict.fromkeys(grams))


def _norm_values(canonical_name: str, aliases: list[str]) -> tuple[str, str]:
    """The stored fold of one row — the same text the v6 backfill writes.

    The backfill folds in Python (:func:`fold_case`, one place decides what
    a fold is) and writes the alias list as JSON with ``ensure_ascii=False``,
    so a non-ASCII alias is indexed as its own characters; the raw blob
    keeps its escaped form via :func:`database.dumps`.
    """
    folded = [fold_case(alias) for alias in aliases]
    return fold_case(canonical_name), json.dumps(
        folded, ensure_ascii=False, separators=(",", ":")
    )


def _parity_grams(rows: tuple[tuple[str, str, list[str]], ...]) -> tuple[str, ...]:
    """Every gram of the raw and the normalised corpus text, deduplicated.

    The grams come from :func:`paa.memory.facts._trigrams` — the repository's
    own model of FTS5's tokens, taken from the text as written and folded
    with the seam's fold. Folding is why the case-variant grams (`` As``
    against `` as``) collapse to one probe here, and why İstanbul's raw
    grams are probed in their folded form: both are the tokenizer's own
    model, and the tokenizer asks both stores the same question either way.
    A raw blob's escape grams survive the fold (they are ASCII), so the
    parity battery subsumes the ghost grams — the battery above adds the
    absolute "no rowid at all" pin on the migrated store.
    """
    texts: list[str] = []
    for _entity_id, canonical, aliases in rows:
        canonical_norm, aliases_norm = _norm_values(canonical, aliases)
        texts.extend((canonical, dumps(aliases), canonical_norm, aliases_norm))
    return tuple(dict.fromkeys(g for text in texts for g in _trigrams(text)))


def _fold_grams(canonical_norm: str, aliases_norm: str) -> tuple[str, ...]:
    """Every gram of one row's stored fold — the reachability probe set."""
    return tuple(dict.fromkeys((*_trigrams(canonical_norm), *_trigrams(aliases_norm))))


def _alias_fold_grams(aliases: list[str]) -> tuple[str, ...]:
    """Every gram of one alias list's stored fold, on its own.

    The no-resurrection probe: after an aliases rewrite, the grams of the
    *old* stored fold must match nothing — the update trigger's ``'delete'``
    half was handed exactly that old fold, and a contentless table removes
    exactly the tokens it is handed.
    """
    folded = [fold_case(alias) for alias in aliases]
    blob = json.dumps(folded, ensure_ascii=False, separators=(",", ":"))
    return tuple(_trigrams(blob))


# ---------------------------------------------------------------------------
# Stores: the v5 shape, the forward migration, the raw writes
# ---------------------------------------------------------------------------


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


def _write_v5_row(
    path: Path, entity_id: str, canonical_name: str, aliases: list[str]
) -> None:
    """Write one entity row at the v5 shape, while the raw triggers are live.

    The insert fires the v5 sync, so the row's trigrams are indexed from
    the raw columns — the escaped alias blob included, and the canonical
    name pre-fold. This is the state every row written before the migration
    is in.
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
    the ``'delete'`` command the row's old normalised values.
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


def _delete_row(path: Path, entity_id: str) -> None:
    """Remove one row, firing the live delete trigger on the way out.

    The trigger's ``'delete'`` half is handed the row's normalised values —
    present for every row the migration normalised — so a clean index loses
    exactly the tokens the row's fold holds and nothing else.
    """
    conn = _raw(path)
    try:
        conn.execute(f"DELETE FROM {_TABLE} WHERE id = ?", (entity_id,))
        conn.commit()
    finally:
        conn.close()


async def _migrated_store(
    path: Path, rows: tuple[tuple[str, str, list[str]], ...] = _ROWS
) -> Database:
    """A store that carried the corpus from version 5 to the current one.

    The rows are written while the database is at the v5 shape — so the
    v5 sync indexed their raw text — and the connection that follows
    migrates the database forward through the real runner.
    """
    db = Database(path)
    await db.connect()
    await db.close()
    _downgrade_to_v5(path)
    for entity_id, canonical_name, aliases in rows:
        _write_v5_row(path, entity_id, canonical_name, aliases)
    migrated = Database(path)
    await migrated.connect()
    return migrated


async def _fresh_store(
    path: Path, rows: tuple[tuple[str, str, list[str]], ...] = _ROWS
) -> Database:
    """A store built outright, holding the same corpus through today's sync."""
    db = Database(path)
    await db.connect()
    await db.close()
    for entity_id, canonical_name, aliases in rows:
        _write_current_row(path, entity_id, canonical_name, aliases)
    fresh = Database(path)
    await fresh.connect()
    return fresh


# ---------------------------------------------------------------------------
# The direct probes
# ---------------------------------------------------------------------------


async def _match_rowids(db: Database, gram: str) -> set[int]:
    """The rowids one trigram's ``MATCH`` resolves to, straight off the index.

    One gram, one quoted phrase — quoted through the dialect's own
    :func:`_fts_phrase`, the repository's single FTS5 quoting barrier, so a
    gram carrying ``"`` (the blobs are bracketed JSON text) stays one
    literal and no probe becomes a syntax error. The FTS table is
    contentless, so the rowid is all there is to read — and it is the
    entity row's rowid, the shared join key.
    """
    result = await db.fetch_all(
        f"SELECT rowid FROM {_FTS} WHERE {_FTS} MATCH ?",
        (_fts_phrase(gram),),
    )
    return {int(row["rowid"]) for row in result}


async def _rowid_of(db: Database, entity_id: str) -> int:
    """The rowid one entity row carries — the FTS table's join key for it.

    Read as ``entity_seq`` (v8 pinned the rowid as an INTEGER PRIMARY KEY,
    so the alias is the column SQLite names in the result); the value is
    what the join keys on, and it is the same number it always was.
    """
    rows = await db.fetch_all(
        f"SELECT entity_seq AS rowid FROM {_TABLE} WHERE id = ?", (entity_id,)
    )
    assert len(rows) == 1, (entity_id, rows)
    return int(rows[0]["rowid"])


async def _assert_ghost_free(db: Database, grams: tuple[str, ...]) -> None:
    """Every ghost gram must match no rowid on this store's index."""
    for gram in grams:
        matched = await _match_rowids(db, gram)
        assert matched == set(), (gram, sorted(matched))


async def _assert_parity(
    migrated: Database, fresh: Database, grams: tuple[str, ...]
) -> None:
    """Both indexes must answer every gram with exactly the same rowids.

    A gram the migrated index answers with a rowid the fresh index does not
    know is a ghost; one the fresh index answers with a rowid the migrated
    index does not know is a hole. The comparison pins both at once.
    """
    for gram in grams:
        migrated_ids = await _match_rowids(migrated, gram)
        fresh_ids = await _match_rowids(fresh, gram)
        assert migrated_ids == fresh_ids, (
            gram,
            sorted(migrated_ids - fresh_ids),
            sorted(fresh_ids - migrated_ids),
        )


async def _assert_row_reachable(
    db: Database, entity_id: str, canonical_name: str, aliases: list[str]
) -> None:
    """The row must answer through every gram of its own stored fold.

    The opposite defect from a ghost: the rebuild must not have dropped an
    entry a live row genuinely holds, and every gram of the row's
    stored-normalised text is a gram the row's own index entry carries.
    """
    canonical_norm, aliases_norm = _norm_values(canonical_name, aliases)
    rowid = await _rowid_of(db, entity_id)
    for gram in _fold_grams(canonical_norm, aliases_norm):
        matched = await _match_rowids(db, gram)
        assert rowid in matched, (entity_id, gram, sorted(matched))


# ---------------------------------------------------------------------------
# The tests
# ---------------------------------------------------------------------------


async def test_migrated_fts_index_holds_no_raw_text_ghost_rows(tmp_path: Path) -> None:
    """The ghost battery, parity, and reachability — directly at the index.

    The corpus is written at the v5 shape (the éclair alias enters the index
    as its ``\\u00e9`` escape sequence; İstanbul enters pre-fold), the store
    is carried forward through the real runner, and the index is then asked
    about every gram in the battery. On the broken path the raw-text tokens
    survive the trigger swap — the backfill's ``'delete'`` half is handed
    ``NULL``, which removes nothing — so the escape grams answer with the
    éclair row's rowid and the parity comparison diverges; the rebuild that
    is the fix wipes and re-populates, and both must come back clean.
    """
    migrated = await _migrated_store(tmp_path / "migrated.db")
    fresh = await _fresh_store(tmp_path / "fresh.db")
    try:
        # 1. The ghost battery: every gram a raw \uXXXX sequence introduces
        #    matches no rowid at all on the migrated store.
        await _assert_ghost_free(migrated, _ghost_grams(_ROWS))

        # 2. Parity: for every gram of the raw and the normalised corpus
        #    text, both indexes answer with exactly the same rowids —
        #    no ghosts, no holes.
        await _assert_parity(migrated, fresh, _parity_grams(_ROWS))

        # 3. Reachability: every live row answers through every gram of its
        #    own stored fold, on both stores — no missing entries.
        for entity_id, canonical_name, aliases in _ROWS:
            await _assert_row_reachable(migrated, entity_id, canonical_name, aliases)
            await _assert_row_reachable(fresh, entity_id, canonical_name, aliases)
    finally:
        await migrated.close()
        await fresh.close()


async def test_ascii_corpus_needs_no_rebuild_and_still_matches_a_fresh_index(
    tmp_path: Path,
) -> None:
    """The all-ASCII case: parity holds with the guard silent, via the fold.

    Nothing in this corpus can produce an escape sequence, so the v6
    rebuild's probe matches no document and the rebuild never fires — the
    migrated index keeps whatever the v5 sync wrote, capitals included. A
    fresh store indexes the stored-normalised text instead, and the two
    must still answer every gram identically, purely because the trigram
    tokenizer folds case on both the indexed text and the query. This is
    the equivalence the guard leans on: the rebuild is only *needed* where
    the fold cannot paper over the raw text, and this test holds the
    paper-over case at the index itself. The corpus is checked ASCII first,
    so a future corpus edit cannot silently flip this test onto the
    rebuild path.
    """
    for _entity_id, canonical_name, aliases in _ASCII_ROWS:
        assert canonical_name.isascii(), canonical_name
        assert all(alias.isascii() for alias in aliases), aliases

    migrated = await _migrated_store(tmp_path / "migrated.db", _ASCII_ROWS)
    fresh = await _fresh_store(tmp_path / "fresh.db", _ASCII_ROWS)
    try:
        await _assert_parity(migrated, fresh, _parity_grams(_ASCII_ROWS))
        for entity_id, canonical_name, aliases in _ASCII_ROWS:
            await _assert_row_reachable(migrated, entity_id, canonical_name, aliases)
            await _assert_row_reachable(fresh, entity_id, canonical_name, aliases)
    finally:
        await migrated.close()
        await fresh.close()


async def test_edits_and_deletes_cannot_reintroduce_ghost_rows(tmp_path: Path) -> None:
    """Edits and deletes must leave the migrated index ghost-free and hole-free.

    Once the corpus is migrated clean, the ordinary lifecycle runs on both
    stores: one row's aliases are rewritten (raw blob and stored fold
    together, the way the runtime's refresh does) and another row is
    deleted outright. The live sync triggers are the norm ones, so a clean
    index loses exactly the tokens each change removes and gains exactly
    the tokens it adds — the DELETE-then-INSERT contract's no-resurrection
    half. On the broken path this is where the ghosts prove permanent: the
    norm triggers can only ever remove normalised tokens, so the raw escape
    grams the v5 sync wrote survive the edit and the battery below still
    matches them.
    """
    migrated_path = tmp_path / "migrated.db"
    fresh_path = tmp_path / "fresh.db"
    migrated = await _migrated_store(migrated_path)
    fresh = await _fresh_store(fresh_path)
    await migrated.close()
    await fresh.close()

    # The edit: the éclair row's aliases become "meringue", written raw and
    # normalised together on both stores. The delete: the İstanbul row goes.
    edited_id, edited_canonical, edited_aliases = _ROWS[1]
    deleted_id, deleted_canonical, deleted_aliases = _ROWS[2]
    for path in (migrated_path, fresh_path):
        _update_row_aliases(path, edited_id, edited_canonical, ["meringue"])
        _delete_row(path, deleted_id)

    migrated = Database(migrated_path)
    await migrated.connect()
    fresh = Database(fresh_path)
    await fresh.connect()
    try:
        live_rows = (
            _ROWS[0],
            (edited_id, edited_canonical, ["meringue"]),
        )

        # The ghosts did not come back — and were not resurrected by the
        # edit that rewrote the very row they came from.
        await _assert_ghost_free(migrated, _ghost_grams(_ROWS))
        await _assert_ghost_free(fresh, _ghost_grams(_ROWS))

        # The two stores still answer identically over the post-edit corpus.
        await _assert_parity(migrated, fresh, _parity_grams(live_rows))

        # The deleted row's stored fold matches nothing: its entry went with
        # it, gram by gram.
        deleted_fold = _norm_values(deleted_canonical, deleted_aliases)
        await _assert_ghost_free(migrated, _fold_grams(*deleted_fold))
        await _assert_ghost_free(fresh, _fold_grams(*deleted_fold))

        # The edited row's *old* stored fold matches nothing — the update's
        # 'delete' half removed exactly what it was handed, and none of the
        # old alias grams came back with the new text.
        await _assert_ghost_free(migrated, _alias_fold_grams(edited_aliases))
        await _assert_ghost_free(fresh, _alias_fold_grams(edited_aliases))

        # And the edited row is reachable through its new fold on both
        # stores: the re-insert half wrote what it was handed.
        await _assert_row_reachable(migrated, edited_id, edited_canonical, ["meringue"])
        await _assert_row_reachable(fresh, edited_id, edited_canonical, ["meringue"])
    finally:
        await migrated.close()
        await fresh.close()
