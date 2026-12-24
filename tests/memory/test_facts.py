"""The fact/entity repository: idempotent entities, versioned facts, decayed reads.

Why the resolution path is defended
-----------------------------------
Entity resolution is the one place in the repository layer written to *fail
closed*: a query the engine refuses must answer "no match", because the
ingestion batch that asked the question must not go down with it. The catch
that does this is written for the neutral error vocabulary, so every error
the substrate can raise in that place has to be *in* that vocabulary — and
the family a corrupt row falls into has to be caught by it.

Why the *row conversion* is defended
------------------------------------
The two substrates store an identifier differently. SQLite stores it as TEXT
and hands back a ``str``; a PostgreSQL ``UUID`` column hands back a
:class:`uuid.UUID`. The model declares the identifier as text, so the
*reader* coerces — and every test in this file runs against the embedded
substrate, where the row already holds the value the model wants. Deleting
the coercion would not fail one of them.

That is how a fact read on the server substrate can end up carrying a
:class:`uuid.UUID` in a field declared as text — and the fact's id is the
vector point's id, which is a pydantic field declared as text, so the
value does not survive the trip.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from paa.memory.domains import MemoryDomain
from paa.memory.facts import FactRepository, _trigrams, trigram_similarity
from paa.storage.relational.database import Database, to_iso, utc_now
from paa.storage.relational.errors import MalformedDocument

#: The vocabulary view of the entity index's FTS5 table. ``fts5vocab`` is the
#: only way to read the *tokenizer's own output* back, and the tokenizer's
#: output is what the gate's model has to agree with.
_FTS_VOCAB = "hot_serving_entity_fts_vocab"


@pytest.fixture
def repo(db: Database) -> FactRepository:
    return FactRepository(db)


class TestEntities:
    async def test_upsert_is_idempotent_on_canonical_name(self, repo: FactRepository) -> None:
        a = await repo.upsert_entity("project", "Project Alpha")
        b = await repo.upsert_entity("project", "Project Alpha")
        assert a == b

    async def test_importance_takes_the_maximum_not_the_latest(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha", importance=0.9)
        await repo.upsert_entity("project", "Alpha", importance=0.1)
        entity = await repo.get_entity(eid)
        assert entity is not None
        assert entity.importance == pytest.approx(0.9)

    async def test_aliases_are_unioned(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("person", "Ada", aliases=["A. Lovelace"])
        await repo.upsert_entity("person", "Ada", aliases=["Countess"])
        entity = await repo.get_entity(eid)
        assert entity is not None
        assert set(entity.aliases) >= {"A. Lovelace", "Countess"}

    async def test_blank_name_rejected(self, repo: FactRepository) -> None:
        with pytest.raises(ValueError, match="must not be blank"):
            await repo.upsert_entity("project", "   ")

    async def test_resolve_entity_exact(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Widget Service")
        resolved = await repo.resolve_entity("Widget Service")
        assert resolved is not None and resolved.id == eid

    async def test_a_term_the_engine_would_reject_resolves_to_no_match(
        self, repo: FactRepository
    ) -> None:
        """Resolution fails closed, and the failure is not the batch's.

        A NUL byte in the term is refused by the *repository*, before the
        engine ever sees it — SQLite's full-text matcher would reject the
        statement, and psycopg would refuse the bound parameter outright.
        The refusal lives in the repository so that the answer is the same
        on both substrates: "no match", not an exception the ingestion
        batch has to survive.

        The catch that makes the *other* rejected queries fail closed was
        dead code for as long as it existed: a read raised the driver's
        own exception, and the catch was written for the neutral one. It
        is load-bearing again — for a malformed ``MATCH`` expression and
        for a corrupt row — and the NUL refusal no longer needs it.
        """
        await repo.upsert_entity("project", "Widget Service")
        assert await repo.resolve_entity("a\x00b") is None
        assert await repo.resolve_entity("\x00") is None

    async def test_a_nul_term_never_reaches_the_substrate(
        self, repo: FactRepository, db: Database, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The refusal is the *repository's*, and this is what proves it.

        The outcome alone cannot prove where the refusal happened: on the
        embedded substrate the NUL path degrades to "no match" whether
        the repository refused the term or the engine rejected the
        statement. So the substrate is watched: a term carrying a NUL
        must not produce a statement at all.

        The positive control is what keeps the test honest — it shows the
        spy records the statements that *are* issued, so the empty list
        afterwards means "refused before asking", not "the spy is broken".
        """
        await repo.upsert_entity("project", "Widget Service")

        issued: list[str] = []
        real_fetch_one = db.fetch_one
        real_fetch_all = db.fetch_all

        async def _fetch_one(sql: str, params: Any = ()) -> Any:
            issued.append(sql)
            return await real_fetch_one(sql, params)

        async def _fetch_all(sql: str, params: Any = ()) -> Any:
            issued.append(sql)
            return await real_fetch_all(sql, params)

        monkeypatch.setattr(db, "fetch_one", _fetch_one)
        monkeypatch.setattr(db, "fetch_all", _fetch_all)

        assert await repo.resolve_entity("a\x00b") is None
        assert issued == [], f"the refused term reached the substrate: {issued}"

        # The positive control: the spy is live, and the ladder stops at
        # the exact rung for an exact match.
        resolved = await repo.resolve_entity("Widget Service")
        assert resolved is not None
        assert len(issued) == 1, issued
        assert "canonical_name" in issued[0], issued

    async def test_a_rejected_query_does_not_break_the_next_resolution(
        self, repo: FactRepository
    ) -> None:
        """Failing closed is not the same as being left broken."""
        await repo.upsert_entity("project", "Widget Service")
        await repo.resolve_entity("a\x00b")
        resolved = await repo.resolve_entity("Widget Service")
        assert resolved is not None

    async def test_a_corrupt_row_fails_closed_like_a_rejected_query(
        self, repo: FactRepository, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A corrupt row must not be the thing that stops the batch.

        On the server substrate the entity's alias column is text that the
        dialect casts to ``jsonb`` in order to expand it, so a row holding
        something that is not JSON raises ``22P02``. That is the *data's*
        fault rather than a broken query, so it has its own class — but it
        is a member of the rejected-query family, and the fail-closed
        contract does not change with the class: resolution answers "no
        match" rather than taking the ingestion batch down.

        The failure surfaces in the *alias* lookup, and the alias lookup
        scans the table — so ONE corrupt row breaks resolution for every
        term. That is the case this defends.

        The error raised here carries ``substrate="postgres"`` on a
        *SQLite* database, which is the point of the fake: the handler
        that does the degrading catches the neutral *class*, so it fires
        whichever substrate produced the error.
        """

        await repo.upsert_entity("project", "Widget Service", aliases=["Gadget Assembly"])

        # The positive control: the term matches the alias of a healthy
        # row, so "no match" afterwards is a *change* — and a test that
        # only asserted "no match" would pass just as well with the alias
        # rung removed entirely.
        before = await repo.resolve_entity("Gadget Assembly", fuzzy=False)
        assert before is not None, "the alias rung did not resolve a matching alias"
        assert before.match == "alias"

        async def _raise(self: Any, sql: str, params: Any = ()) -> Any:
            if "a.value" in sql:
                raise MalformedDocument("malformed document: x", substrate="postgres")
            return await _original_fetch_one(self, sql, params)

        _original_fetch_one = type(repo._db).fetch_one
        monkeypatch.setattr(type(repo._db), "fetch_one", _raise)

        assert await repo.resolve_entity("Gadget Assembly", fuzzy=False) is None


class TestTheCorruptRow:
    """One unreadable row must not break resolution for every term.

    The alias column is JSON held as *text* on both substrates. The server
    dialect casts it back to ``jsonb`` to expand it; the embedded dialect
    expands it with ``json_each``. Either way the expansion reads *every*
    row, so a single corrupt row breaks the alias rung for every term —
    and the rung has to answer "no match" rather than take the ingestion
    batch down with it.

    Deliberate owner update (REV-W4 C3a rating: STALE EXPECTATION). The
    alias rung now expands the stored-normalised alias text
    (``aliases_norm``, P003) rather than the raw ``aliases`` blob, which no
    read path consults anymore. The fail-closed property moved with the
    mechanism: the corruptible column is ``aliases_norm``. Writing invalid
    JSON into it directly (the schema has no CHECK on the norm column, so
    no pragma juggling is needed) must break the alias rung for every
    term exactly as a corrupt raw blob did in the old shape.
    """

    async def test_a_corrupt_row_fails_closed_and_the_row_was_consulted(
        self, repo: FactRepository, db: Database
    ) -> None:
        """The real thing, on the embedded substrate.

        The row is genuinely corrupt — the alias column holds something
        that is not JSON — so the failure is raised by the engine and
        classified by the substrate boundary, not simulated by a fake.

        ``fuzzy=False`` isolates the alias rung, so the assertion is about
        the rung that fails rather than about a trigram guess.
        """
        await repo.upsert_entity("project", "Widget Service", aliases=["Gadget Assembly"])
        await repo.upsert_entity("project", "Other Service", aliases=["Sprocket Assembly"])

        # The positive control: both terms match the alias of a healthy
        # row, so "no match" afterwards is a change rather than a
        # standing fact.
        before = await repo.resolve_entity("Gadget Assembly", fuzzy=False)
        assert before is not None, "the alias rung did not resolve a matching alias"
        assert before.match == "alias"
        other = await repo.resolve_entity("Sprocket Assembly", fuzzy=False)
        assert other is not None, "the alias rung did not resolve a matching alias"
        assert other.match == "alias"

        # The corruptible column is now the normalised alias text. The
        # raw blob — which no read path consults — carries no CHECK on
        # the norm column, so the corruption is written directly.
        await db.execute(
            "UPDATE hot_serving_entity_index SET aliases_norm = 'not json at all' "
            "WHERE canonical_name = 'Widget Service'"
        )

        # One corrupt row breaks the alias rung for *every* term — the
        # second alias was perfectly good, and it stops resolving too.
        assert await repo.resolve_entity("Gadget Assembly", fuzzy=False) is None
        assert await repo.resolve_entity("Sprocket Assembly", fuzzy=False) is None
        # And the degradation is the alias rung's alone: the exact rung
        # does not read the alias column, and both rows are still there.
        exact = await repo.resolve_entity("Widget Service")
        assert exact is not None
        assert exact.canonical_name == "Widget Service"
        exact_other = await repo.resolve_entity("Other Service")
        assert exact_other is not None
        assert exact_other.canonical_name == "Other Service"


class TestTheGateModel:
    """The gate's grams must be the index's grams.

    The gate decides which entity a name refers to; the database only decides
    which rows the gate gets to look at. That division is only sound if the
    gate's gram set is the one the index holds — a gate that scores a pair
    the index cannot hold accepts a row that no candidate query over the
    index can return, and the two substrates then disagree about the answer.

    The gate's model used to be the *padded* one: two leading spaces, one
    trailing, whitespace runs collapsed. That is not what FTS5's ``trigram``
    tokenizer indexes, and the difference was load-bearing. The terms
    ``"aba"`` and ``"abba"`` shared only *padding* grams under it, so the
    gate scored them 0.50 — over the 0.34 floor — while the tokenizer's token
    sets for the two were disjoint. The gate accepted a pair the index could
    not see at all.

    These tests pin the tokenizer's model: the 3-grams of the raw,
    case-folded text.
    """

    @pytest.fixture
    async def fts_vocab(self, db: Database) -> AsyncIterator[None]:
        """The vocabulary view of the entity index's FTS5 table.

        It lists the tokens the index *holds*, per document and per column,
        which is the only way to compare the gate's model with the
        tokenizer's.
        """
        await db.execute(
            f"CREATE VIRTUAL TABLE {_FTS_VOCAB} "
            "USING fts5vocab(hot_serving_entity_fts, 'instance')"
        )
        yield

    async def _tokens(self, db: Database, rowid: int) -> set[str]:
        """The tokens the index holds for one document's canonical name."""
        rows = await db.fetch_all(
            f"SELECT term FROM {_FTS_VOCAB} WHERE doc = ? AND col = 'canonical_name'",
            (rowid,),
        )
        return {str(row["term"]) for row in rows}

    async def test_the_gate_grams_are_the_tokens_the_index_holds(
        self, repo: FactRepository, db: Database, fts_vocab: None
    ) -> None:
        """The two sets are equal, over a corpus that exercises the edges.

        Spaces, punctuation, digits and mixed case — because those are what
        the padding and the collapsing used to change.

        Since P003 the FTS5 index holds the stored fold
        (``canonical_name_norm`` / ``aliases_norm``), not the raw text, so
        the raw INSERT below carries the fold it represents: the row is a
        "arrived by another route" row whose norm happens to be the fold
        of its own canonical name. The gate folds with the seam's
        ``fold_case``, so the gate grams are ``_trigrams`` of the stored
        fold — which is what the trigram tokenizer sees. A raw INSERT
        *without* the fold (norm-NULL) would index NULL tokens — the
        R-W4-004 foreign-writer class: silently invisible to the index
        now that the norm is the token source.
        """
        from paa.storage.relational.dialect import fold_case

        corpus = (
            "Widget Service",
            "ACME-42 Corp",
            "alpha-beta",
            "Widgt Servce",
            "johnson alice",
            "Deploy  Pipeline",
        )
        for name in corpus:
            await repo.upsert_entity("project", name)

        # A row that arrived by another route. The repository collapses a
        # double space when it stores a name, but the index holds whatever
        # it was given — and the gate has to score the text the index holds.
        await db.execute(
            "INSERT INTO hot_serving_entity_index "
            "(id, class, canonical_name, aliases, canonical_name_norm, aliases_norm, "
            "created_at, updated_at) "
            "VALUES ('direct-1', 'project', 'Widget  Service', '[]', "
            "'widget  service', '[]', "
            "'2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"
        )

        rows = await db.fetch_all(
            "SELECT entity_seq AS rowid, canonical_name FROM hot_serving_entity_index"
        )
        assert len(rows) == len(corpus) + 1
        for row in rows:
            stored = str(row["canonical_name"])
            tokens = await self._tokens(db, int(row["rowid"]))
            assert tokens == _trigrams(fold_case(stored)), (
                f"the gate's model drifted from the tokenizer's for {stored!r}: "
                f"index={sorted(tokens)} gate={sorted(_trigrams(fold_case(stored)))}"
            )

    async def test_a_pair_that_shares_no_gram_is_refused(
        self, repo: FactRepository, db: Database, fts_vocab: None
    ) -> None:
        """The measured defect, closed.

        ``"aba"`` and ``"abba"`` share no gram of their own text — the
        tokenizer's token sets are ``{"aba"}`` and ``{"abb", "bba"}``, and
        their intersection is empty. Under the padded model the gate scored
        the pair 0.50, over the 0.34 floor, on three grams the index cannot
        hold; so no candidate query over the index could have been a
        superset of the gate's acceptance set.
        """
        first = await repo.upsert_entity("project", "aba")
        second = await repo.upsert_entity("project", "abba")

        # entity_seq IS the rowid since v9 pinned it as an INTEGER PRIMARY
        # KEY; SQLite names the alias in the result, so alias it back.
        first_row = await db.fetch_one(
            "SELECT entity_seq AS rowid FROM hot_serving_entity_index WHERE id = ?",
            (first,),
        )
        second_row = await db.fetch_one(
            "SELECT entity_seq AS rowid FROM hot_serving_entity_index WHERE id = ?",
            (second,),
        )
        assert first_row is not None and second_row is not None

        first_tokens = await self._tokens(db, int(first_row["rowid"]))
        second_tokens = await self._tokens(db, int(second_row["rowid"]))
        assert first_tokens == {"aba"}
        assert second_tokens == {"abb", "bba"}
        assert first_tokens.isdisjoint(second_tokens)

        # The gate's score follows the index: the pair shares nothing, so
        # the gate refuses it.
        assert trigram_similarity("aba", "abba") == 0.0
        assert trigram_similarity("aba", "aba") == 1.0

    def test_a_text_shorter_than_a_trigram_is_compared_as_text(self) -> None:
        """The one case the gate cannot decide by set overlap.

        A text shorter than three characters has no grams at all, so there
        is nothing to overlap: the two are compared as text instead. Equal
        after trimming and case-folding is 1.0, anything else is 0.0.
        """
        assert _trigrams("ab") == set()
        assert _trigrams("abc") == {"abc"}

        assert trigram_similarity("ab", "AB") == 1.0
        assert trigram_similarity("ab", "cd") == 0.0
        # A short text and a long one are compared as text too, so they are
        # equal only when they are the same text. Under the padded model
        # this pair scored 0.40 on two padding grams — over the floor.
        assert trigram_similarity("ab", "abc") == 0.0


class TestFacts:
    async def test_add_and_query(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha")
        await repo.add_fact(eid, "status", "active", confidence=0.9)
        facts = await repo.query_facts(entity_id=eid)
        assert len(facts) == 1
        assert facts[0].object_value == "active"

    async def test_query_returns_effective_decayed_confidence(self, repo: FactRepository) -> None:
        """A fact stored at 1.0 but two years idle must read as decayed, not 1.0."""
        eid = await repo.upsert_entity("project", "Alpha")
        old = utc_now() - timedelta(days=730)
        fid = await repo.add_fact(
            eid, "status", "active", domain=MemoryDomain.SEMANTIC, confidence=1.0
        )
        # Backdate the last_queried_at so decay has elapsed.
        await repo._db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (to_iso(old), fid),
        )
        facts = await repo.query_facts(entity_id=eid)
        assert facts[0].confidence < 1.0, "stored value returned; decay not applied at read time"

    async def test_min_confidence_filters_on_decayed_value(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha")
        old = utc_now() - timedelta(days=2000)
        fid = await repo.add_fact(
            eid, "status", "stale", domain=MemoryDomain.SEMANTIC, confidence=1.0
        )
        await repo._db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (to_iso(old), fid),
        )
        # Decayed well below 0.5; a 0.5 floor should exclude it.
        assert await repo.query_facts(entity_id=eid, min_confidence=0.5) == []

    async def test_invalid_confidence_rejected(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha")
        with pytest.raises(ValueError, match=r"\[0,1\]"):
            await repo.add_fact(eid, "x", "y", confidence=1.5)

    async def test_supersede_chain(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha")
        v1 = await repo.add_fact(eid, "status", "planning")
        v2 = await repo.add_fact(eid, "status", "active")
        await repo.supersede(v1, v2)
        # v1 is superseded, so the live query returns only v2.
        live = await repo.query_facts(entity_id=eid)
        assert [f.object_value for f in live] == ["active"]

    async def test_supersede_refuses_to_repoint_an_already_superseded_fact(
        self, repo: FactRepository
    ) -> None:
        """WS-M10 (P2): A→B→C built by two legitimate supersedes, then
        ``supersede(A, C)`` must refuse — the old code rewrote A's pointer
        from B to C, silently dropping version B from A's provenance chain
        and destroying the A→B evidence edge. The module's own hard rule is
        that a fact is never overwritten; a pointer rewrite is overwriting
        by another name."""
        eid = await repo.upsert_entity("project", "Alpha")
        a = await repo.add_fact(eid, "status", "planning")
        b = await repo.add_fact(eid, "status", "building")
        c = await repo.add_fact(eid, "status", "live")
        await repo.supersede(a, b)
        await repo.supersede(b, c)

        with pytest.raises(ValueError, match="already superseded by"):
            await repo.supersede(a, c)

        # The chain is intact — every version still walkable, oldest first.
        assert await repo.supersession_chain(a) == [a, b, c]

    async def test_add_fact_refuses_nul_on_every_bound_value(
        self, repo: FactRepository, db: Database
    ) -> None:
        """WS-M10 (P2): the write paths carry the NUL refusal the read paths
        have always had. A NUL past this guard is accepted on SQLite (stored
        unsearchably past the byte) and crashes the transaction on Postgres
        with an unclassifiable DataError — the substrate divergence this
        module exists to prevent."""
        eid = await repo.upsert_entity("project", "Alpha")
        with pytest.raises(ValueError, match="predicate must not contain a NUL"):
            await repo.add_fact(eid, "de\x00ploys", "prod")
        with pytest.raises(ValueError, match="object_value must not contain a NUL"):
            await repo.add_fact(eid, "deploys", "prod\x00secret-cluster")
        with pytest.raises(ValueError, match="scope must not contain a NUL"):
            await repo.add_fact(eid, "deploys", "prod", scope="team\x00space")
        # Nothing partial was written by any of the refused calls.
        assert await db.fetch_value("SELECT COUNT(*) FROM hot_serving_active_facts") == 0

    async def test_upsert_entity_refuses_nul_in_name_and_aliases(
        self, repo: FactRepository, db: Database
    ) -> None:
        """WS-M10 (P2): an entity created with a NUL in its canonical name
        could never be resolved by its own name (resolve_entity refuses NUL
        terms before the exact rung); the write path now refuses it, and the
        same refusal covers every alias bound into the stored JSON."""
        with pytest.raises(ValueError, match="canonical_name must not contain a NUL"):
            await repo.upsert_entity("project", "Pro\x00ject")
        await repo.upsert_entity("project", "Alpha")
        with pytest.raises(ValueError, match="alias must not contain a NUL"):
            await repo.upsert_entity("project", "Alpha", aliases=["Al\x00pha"])
        assert await db.fetch_value("SELECT COUNT(*) FROM hot_serving_entity_index") == 1

    async def test_pending_embeddings_lifecycle(self, repo: FactRepository) -> None:
        eid = await repo.upsert_entity("project", "Alpha")
        fid = await repo.add_fact(eid, "status", "active")
        pending = await repo.pending_embeddings()
        assert fid in {f.id for f in pending}
        await repo.mark_embedded([fid])
        assert fid not in {f.id for f in await repo.pending_embeddings()}


class TestExactDuplicateUpsert:
    """Issue #141: the same statement, remembered twice, is recalled twice.

    Every write path converges on :meth:`FactRepository.add_fact` — the chat
    loop's remember, the MCP ``memory_remember`` tool, and the creator's
    batch commit — so two writes of one statement used to leave two active
    rows behind, and every recall surface (``query_facts``, the keyword
    fallback ``search_facts_by_text``, the context bundle) then surfaced the
    identical statement twice: a recall slot spent on a copy of a belief the
    slot above it already carried, and a bundle inflated per copy. The
    nightly curator merges duplicates only when it happens to run between
    the two recalls.

    The write path now collapses the second write of an *exact* duplicate
    (same live fact, same entity/predicate/object/domain/scope) into the row
    the first write created: the belief is reinforced — confidence and
    importance take the maximum, the idle clock is re-anchored so the decay
    curve restarts from the corroboration, and the second write's evidence
    is appended to the row's provenance rather than replacing the first
    write's — and the existing fact's id is returned so callers'
    ``facts_written`` bookkeeping stays truthful.
    """

    async def test_the_issue_repro_written_twice_recalled_once(
        self, repo: FactRepository
    ) -> None:
        """The repository-level repro: write, write, search — one statement.

        Before the collapse this wrote two active rows and
        ``search_facts_by_text`` returned the same statement twice, which is
        exactly the reported symptom (``paa memory search`` and the context
        bundle both doubled the fact).
        """
        eid = await repo.upsert_entity("project", "Atlas")
        first = await repo.add_fact(eid, "depends_on", "Borealis", confidence=0.9)
        second = await repo.add_fact(eid, "depends_on", "Borealis", confidence=0.9)

        assert second == first, "the duplicate write must return the existing fact's id"
        assert await repo.count_facts() == 1, "the duplicate write must not add a row"
        found = await repo.search_facts_by_text("Borealis")
        assert len(found) == 1, "search must surface the statement once, not twice"
        assert found[0].statement == "Atlas depends_on Borealis"
        assert len(await repo.query_facts(entity_id=eid)) == 1

    async def test_reasserting_a_legacy_row_backfills_its_missing_norms(
        self, db: Database, repo: FactRepository
    ) -> None:
        """A pre-v8 window row (NULL norms) heals when re-asserted (#141 + #95).

        Migration v8 leaves one row shape behind: a fact written by an
        older binary after the migration ran carries NULL
        ``predicate_norm``/``object_value_norm`` and stays invisible to
        every differently-cased search. The collapse's UPDATE backfills
        those columns — ``COALESCE`` keeps the write idempotent and never
        overwrites a norm an earlier write stored — so the re-assertion of
        the exact belief also repairs the row it reinforces.
        """
        eid = await repo.upsert_entity("project", "Atlas")
        legacy_id = "00000000-0000-4000-8000-0000000000f1"
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, memory_domain, memory_scope,"
            " initial_confidence, importance, source_signal_id, provenance,"
            " created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                legacy_id,
                eid,
                "depends_on",
                "RÖSTI",
                "semantic",
                "global",
                0.5,
                0.5,
                None,
                "{}",
                "2026-01-01T00:00:00+00:00",
                "2026-01-01T00:00:00+00:00",
            ),
        )
        # The premise: the window row carries no norms, so the folded query
        # cannot reach it (the non-ASCII case the raw fallback cannot fold).
        assert await repo.search_facts_by_text("rösti") == []

        returned = await repo.add_fact(eid, "depends_on", "RÖSTI", confidence=0.9)

        assert returned == legacy_id, "the collapse must reinforce the legacy row"
        assert await repo.count_facts() == 1
        row = await db.fetch_one(
            "SELECT predicate_norm, object_value_norm FROM hot_serving_active_facts"
            " WHERE id = ?",
            (legacy_id,),
        )
        assert row is not None
        assert row["predicate_norm"] == "depends_on"
        assert row["object_value_norm"] == "rösti"
        # The healed row is now reachable by the folded query.
        found = await repo.search_facts_by_text("rösti")
        assert [f.object_value for f in found] == ["RÖSTI"]

    async def test_a_duplicate_write_bumps_confidence_importance_and_recency(
        self, repo: FactRepository
    ) -> None:
        """The bump composes with decay: C0 takes the max, the idle clock re-anchors.

        The stored confidence is C0 and the effective one is derived from the
        idle clock, so a duplicate write that only raised C0 would still read
        as a heavily decayed belief. The write re-anchors the idle clock the
        way a recall does — a re-assertion is corroborating evidence with the
        same freshness effect — so the merged row reads at its new C0.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        t_first = datetime(2024, 1, 1, tzinfo=UTC)
        fid = await repo.add_fact(
            eid, "status", "active", confidence=0.5, importance=0.3, now=t_first
        )
        # 2000 idle days: semantic decay (lambda 0.002) has taken the row far
        # below the 0.5 it was stored at.
        stale = utc_now() - timedelta(days=2000)
        await repo._db.execute(
            "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
            (to_iso(stale), fid),
        )
        decayed = await repo.get_fact(fid)
        assert decayed is not None and decayed.confidence < 0.5

        t_second = utc_now()
        returned = await repo.add_fact(
            eid, "status", "active", confidence=0.9, importance=0.8, now=t_second
        )

        assert returned == fid
        fact = await repo.get_fact(fid)
        assert fact is not None
        assert fact.initial_confidence == pytest.approx(0.9)
        assert fact.importance == pytest.approx(0.8)
        assert fact.last_queried_at == t_second
        assert fact.confidence == pytest.approx(0.9, abs=1e-3), (
            "the idle clock was not re-anchored: the merged row still reads decayed"
        )
        # use_count counts *recalls* (it feeds reinforcement in
        # importance_index); a duplicate write is not a recall.
        assert fact.use_count == 0

    async def test_a_weaker_duplicate_write_never_lowers_the_row(
        self, repo: FactRepository
    ) -> None:
        """The bump is a maximum, never the latest — the entity upsert's rule.

        A low-signal re-mention must not demote a belief an earlier, stronger
        write established, exactly as ``upsert_entity`` refuses to let a
        low-signal re-mention demote an entity's importance.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fid = await repo.add_fact(eid, "status", "active", confidence=0.9, importance=0.8)
        await repo.add_fact(eid, "status", "active", confidence=0.5, importance=0.3)

        assert await repo.count_facts() == 1, "the weaker write must collapse, not append"
        fact = await repo.get_fact(fid)
        assert fact is not None
        assert fact.initial_confidence == pytest.approx(0.9)
        assert fact.importance == pytest.approx(0.8)

    async def test_a_duplicate_write_records_its_evidence_not_over_the_first(
        self, repo: FactRepository, db: Database
    ) -> None:
        """Provenance is evidence: the first write's story is never rewritten.

        The row keeps the first write's ``source_signal_id`` and provenance
        (the ledger-truth rule: the chain of evidence that produced a belief
        stays walkable), and each collapsed write is *appended* under a
        reserved key carrying its own signal pointer, confidence and
        provenance — silently dropping the second signal's id would be
        evidence loss by another name.
        """
        stamp = to_iso(utc_now())
        for signal_id in ("signal-one", "signal-two"):
            await db.execute(
                "INSERT INTO cold_lake_signals (id, received_at, channel, raw_payload, "
                "content_hash) VALUES (?, ?, ?, ?, ?)",
                (signal_id, stamp, "test", json.dumps({"n": signal_id}), "hash"),
            )
        eid = await repo.upsert_entity("project", "Atlas")
        fid = await repo.add_fact(
            eid,
            "depends_on",
            "Borealis",
            confidence=0.9,
            source_signal_id="signal-one",
            provenance={"extractor": "rule_based", "rule": "sentence"},
        )
        await repo.add_fact(
            eid,
            "depends_on",
            "Borealis",
            confidence=0.7,
            source_signal_id="signal-two",
            provenance={"extractor": "rule_based", "rule": "triple"},
        )

        fact = await repo.get_fact(fid)
        assert fact is not None
        assert fact.source_signal_id == "signal-one"
        assert fact.provenance["extractor"] == "rule_based"
        assert fact.provenance["rule"] == "sentence"
        writes = fact.provenance["duplicate_writes"]
        assert len(writes) == 1
        assert writes[0]["source_signal_id"] == "signal-two"
        assert writes[0]["confidence"] == pytest.approx(0.7)
        assert writes[0]["provenance"] == {"extractor": "rule_based", "rule": "triple"}
        assert fact.provenance["duplicate_writes_total"] == 1

    async def test_the_duplicate_write_log_is_bounded_and_counts_its_trims(
        self, repo: FactRepository
    ) -> None:
        """A fact re-asserted in a loop must not grow provenance without bound.

        The retained entries are capped (newest kept); the total keeps
        counting, so trimming the log can never lie about how many writes
        the row absorbed.
        """
        eid = await repo.upsert_entity("project", "Atlas")
        fid = await repo.add_fact(eid, "depends_on", "Borealis")
        for _ in range(25):
            await repo.add_fact(eid, "depends_on", "Borealis")

        fact = await repo.get_fact(fid)
        assert fact is not None
        assert fact.provenance["duplicate_writes_total"] == 25
        assert len(fact.provenance["duplicate_writes"]) == 20

    async def test_a_corrupt_total_refuses_to_bump_rather_than_reset(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A non-integer total is preserved, not silently reset.

        A foreign ``duplicate_writes_total: 100.5`` used to be discarded
        and recomputed from the capped log — 25 retained entries plus one
        write read ``26``, and ~75 absorbed writes vanished from the
        ledger. The counter now refuses to bump when the stored total is
        not a non-negative integer: the corrupt value stays exactly as
        it reads (visibly corrupt — a float where a count belongs), and
        the evidence log keeps recording writes. Writing any number this
        path could compute would be a reset, and a reset is the lie the
        "cannot" in "a trimmed log cannot lie" exists to prevent.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fact_id = str(uuid.uuid4())
        stamp = to_iso(utc_now())
        entry = {"at": stamp, "source_signal_id": None, "confidence": 0.5, "provenance": {}}
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " provenance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                fact_id,
                eid,
                "status",
                "active",
                0.5,
                json.dumps(
                    {"duplicate_writes": [entry] * 25, "duplicate_writes_total": 100.5}
                ),
                stamp,
                stamp,
            ),
        )

        returned = await repo.add_fact(eid, "status", "active", confidence=0.7)

        assert returned == fact_id
        fact = await repo.get_fact(fact_id)
        assert fact is not None
        assert fact.provenance["duplicate_writes_total"] == 100.5, (
            "the corrupt total was silently reset to the log's length"
        )
        assert len(fact.provenance["duplicate_writes"]) == 20, (
            "the log must still record this write (capped, newest kept)"
        )

    async def test_an_int_valued_float_total_continues_the_count(
        self, repo: FactRepository, db: Database
    ) -> None:
        """``100.0`` is the count 100 in the wrong type, not corruption.

        The counter continues (100 → 101) instead of restarting at the
        log's length — coercing an int-valued float preserves the count,
        while resetting it is the undercount the corrupt-total test
        exists to prevent.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fact_id = str(uuid.uuid4())
        stamp = to_iso(utc_now())
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " provenance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                fact_id,
                eid,
                "status",
                "active",
                0.5,
                json.dumps({"duplicate_writes_total": 100.0}),
                stamp,
                stamp,
            ),
        )

        await repo.add_fact(eid, "status", "active", confidence=0.7)

        fact = await repo.get_fact(fact_id)
        assert fact is not None
        assert fact.provenance["duplicate_writes_total"] == 101

    async def test_a_boolean_total_is_not_counted_as_one(
        self, repo: FactRepository, db: Database
    ) -> None:
        """``true`` is not the count 1, whatever ``bool`` subclasses.

        ``bool`` subclasses ``int``, so without the bool check ordered
        before the ``int`` check a stored ``true`` would count as 1 and
        the counter would bump to 2 — a ledger counting a boolean. It
        is refused instead: the total stays exactly the bool it reads,
        and the evidence log still records the write.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fact_id = str(uuid.uuid4())
        stamp = to_iso(utc_now())
        entry = {"at": stamp, "source_signal_id": None, "confidence": 0.5, "provenance": {}}
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " provenance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                fact_id,
                eid,
                "status",
                "active",
                0.5,
                json.dumps(
                    {"duplicate_writes": [entry] * 25, "duplicate_writes_total": True}
                ),
                stamp,
                stamp,
            ),
        )

        returned = await repo.add_fact(eid, "status", "active", confidence=0.7)

        assert returned == fact_id
        fact = await repo.get_fact(fact_id)
        assert fact is not None
        assert fact.provenance["duplicate_writes_total"] is True, (
            "the boolean total was counted as 1 and bumped to 2"
        )
        assert len(fact.provenance["duplicate_writes"]) == 20, (
            "the log must still record this write (capped, newest kept)"
        )

    async def test_a_negative_total_refuses_to_bump_rather_than_reset(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A negative total is preserved, not silently reset.

        A stored ``-3`` is a count no ledger could have produced; the
        counter refuses to bump — writing any number this path could
        compute would be a reset, and a reset is the lie the "cannot"
        in "a trimmed log cannot lie" exists to prevent. The value
        stays exactly as it reads, and the evidence log still records
        the write.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fact_id = str(uuid.uuid4())
        stamp = to_iso(utc_now())
        entry = {"at": stamp, "source_signal_id": None, "confidence": 0.5, "provenance": {}}
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " provenance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                fact_id,
                eid,
                "status",
                "active",
                0.5,
                json.dumps(
                    {"duplicate_writes": [entry] * 25, "duplicate_writes_total": -3}
                ),
                stamp,
                stamp,
            ),
        )

        returned = await repo.add_fact(eid, "status", "active", confidence=0.7)

        assert returned == fact_id
        fact = await repo.get_fact(fact_id)
        assert fact is not None
        assert fact.provenance["duplicate_writes_total"] == -3, (
            "the negative total was silently reset to the log's length"
        )
        assert len(fact.provenance["duplicate_writes"]) == 20, (
            "the log must still record this write (capped, newest kept)"
        )

    async def test_a_non_object_provenance_column_never_refuses_the_write(
        self, repo: FactRepository, db: Database
    ) -> None:
        """Valid JSON that is not an object must not poison the write loop.

        A foreign writer can leave ``provenance = '[1,2]'`` — the column's
        CHECK only demands valid JSON. The next duplicate write used to
        raise ``TypeError`` at ``dict(existing)``, which on the creator's
        path aborts the whole signal transaction and leaves the signal
        ``unprocessed`` and retried forever. Fail-soft now: the write
        lands (the bump applies), the corrupt value is preserved
        untouched, and this write's evidence is simply not logged —
        logging it would mean overwriting the column with a fresh
        object, and fail-soft must not mean overwrite.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        fact_id = str(uuid.uuid4())
        stamp = to_iso(utc_now())
        await db.execute(
            "INSERT INTO hot_serving_active_facts "
            "(id, entity_id, predicate, object_value, initial_confidence, "
            " provenance, created_at, last_queried_at) VALUES (?,?,?,?,?,?,?,?)",
            (fact_id, eid, "status", "active", 0.5, "[1,2]", stamp, stamp),
        )

        returned = await repo.add_fact(eid, "status", "active", confidence=0.9)

        assert returned == fact_id, "the write must land, not raise"
        fact = await repo.get_fact(fact_id)
        assert fact is not None
        assert fact.initial_confidence == pytest.approx(0.9)
        raw = await db.fetch_value(
            "SELECT provenance FROM hot_serving_active_facts WHERE id = ?", (fact_id,)
        )
        assert json.loads(raw) == [1, 2], "the corrupt column must be preserved"

    async def test_caller_provenance_carrying_the_reserved_keys_is_refused(
        self, repo: FactRepository
    ) -> None:
        """The log's keys are reserved the way a schema column is.

        A caller's own ``duplicate_writes`` value used to be silently
        replaced by the evidence log on the first re-assertion (and a
        caller's *list* under the key was absorbed as if it were log
        entries). The collision is refused up front instead — the
        module's NUL-guard posture: one writer, one meaning, and the
        writer that can see the collision is told, loudly.
        """
        eid = await repo.upsert_entity("project", "Alpha")

        with pytest.raises(ValueError, match="reserved"):
            await repo.add_fact(
                eid, "status", "active",
                provenance={"duplicate_writes": "the caller's own value"},
            )
        with pytest.raises(ValueError, match="reserved"):
            await repo.add_fact(
                eid, "status", "active", provenance={"duplicate_writes_total": 7}
            )

        assert await repo.count_facts() == 0, "a refused write must write nothing"

    async def test_a_domain_or_scope_difference_is_not_a_duplicate(
        self, repo: FactRepository
    ) -> None:
        """The caller's domain and scope choices are part of the fact's identity.

        ``memory_domain`` selects the decay policy and ``memory_scope`` the
        statement's applicability boundary, so a write that differs on
        either is a *different* assertion the caller made on purpose —
        collapsing it would silently widen a scoped fact to global (or move
        it to another domain's retention regime) with the caller never asked.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        await repo.add_fact(eid, "status", "active", domain=MemoryDomain.SEMANTIC)
        await repo.add_fact(eid, "status", "active", domain=MemoryDomain.EPISODIC)
        await repo.add_fact(eid, "status", "active", scope="team:core")
        assert await repo.count_facts() == 3

    async def test_the_duplicate_key_is_byte_exact(
        self, repo: FactRepository
    ) -> None:
        """Case variants of the object are two facts, not one duplicate.

        The key compares ``object_value`` verbatim (only ``predicate`` is
        stripped on both sides), so "Borealis" and "borealis" stay two
        rows — accepted: the rendered statements are different text, so
        recall shows two different statements, not the same statement
        twice (the #141 symptom). A documented boundary, pinned here so
        it cannot drift into silent normalisation later.
        """
        eid = await repo.upsert_entity("project", "Atlas")
        await repo.add_fact(eid, "depends_on", "Borealis")
        await repo.add_fact(eid, "depends_on", "borealis")
        assert await repo.count_facts() == 2

    async def test_the_duplicate_lands_on_the_row_the_curator_keeps(
        self, repo: FactRepository, db: Database
    ) -> None:
        """The write path reinforces the row the nightly curator keeps.

        Legacy duplicates (or a foreign writer's rows) can differ in
        confidence, and the curator's consolidation keeps the
        highest-confidence row. The write path used to reinforce the
        *oldest* row instead — the bump, the idle-clock re-anchor and
        the appended evidence all landed on a row the curator then
        retired, so the reinforcement never reached the live belief. The
        write path now mirrors the curator's order — highest confidence
        first, then earliest — so the two writers keep the same row.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        stamp = utc_now()
        rows: dict[float, str] = {}
        for offset, confidence in ((0, 0.5), (1, 0.9)):  # oldest first
            fact_id = str(uuid.uuid4())
            rows[confidence] = fact_id
            await db.execute(
                "INSERT INTO hot_serving_active_facts "
                "(id, entity_id, predicate, object_value, initial_confidence, "
                " created_at, last_queried_at) VALUES (?,?,?,?,?,?,?)",
                (
                    fact_id,
                    eid,
                    "status",
                    "active",
                    confidence,
                    to_iso(stamp + timedelta(seconds=offset)),
                    to_iso(stamp + timedelta(seconds=offset)),
                ),
            )

        returned = await repo.add_fact(
            eid, "status", "active", confidence=0.7, importance=0.9
        )

        assert returned == rows[0.9], (
            "the write path reinforced the oldest row, not the "
            "highest-confidence row the curator keeps"
        )

    async def test_a_superseded_version_is_not_resurrected(
        self, repo: FactRepository
    ) -> None:
        """The collapse only ever targets a *live* row.

        A superseded row is retired evidence in a version chain; a re-write
        of its value is a new version, not a resurrection — re-pointing the
        old row's life would rewrite the provenance chain the module's hard
        rule exists to keep walkable.
        """
        eid = await repo.upsert_entity("project", "Alpha")
        v1 = await repo.add_fact(eid, "status", "planning")
        v2 = await repo.add_fact(eid, "status", "active")
        await repo.supersede(v1, v2)

        v3 = await repo.add_fact(eid, "status", "planning")

        assert v3 != v1, "the re-asserted value must be a new version, not a resurrection"
        live = await repo.query_facts(entity_id=eid)
        assert {f.object_value for f in live} == {"active", "planning"}
        # v1 stays retired in its chain, still addressable.
        assert await repo.supersession_chain(v1) == [v1, v2]

    async def test_the_collapse_runs_on_the_callers_transaction(
        self, repo: FactRepository, db: Database
    ) -> None:
        """The creator's all-or-nothing batch: lookup and update on one conn.

        The creator writes entity, every fact from one signal, and the
        signal's status change in a single transaction; a duplicate check on
        a different connection would be exactly the check-then-write race
        that transaction exists to close.
        """
        eid = await repo.upsert_entity("project", "Atlas")
        async with db.transaction() as conn:
            first = await repo.add_fact(eid, "depends_on", "Borealis", conn=conn)
            second = await repo.add_fact(eid, "depends_on", "Borealis", conn=conn)

        assert first == second
        assert await repo.count_facts() == 1


# ---------------------------------------------------------------------------
# The row → model conversion
# ---------------------------------------------------------------------------


class _ServerShapedBackend:
    """A backend whose fact row carries the shapes the *server* produces.

    ``id``, ``entity_id`` and ``source_signal_id`` are ``UUID`` columns
    there, so psycopg hands back :class:`uuid.UUID` objects; SQLite
    stores the same values as TEXT and hands back strings. The fact
    model declares them as text, so the reader has to coerce.

    The fake answers every query with the one row it was given: it
    serves the read path under test and nothing else.
    """

    def __init__(self, row: dict[str, Any]) -> None:
        self._row = row

    async def fetch_one(self, sql: str, params: Any = ()) -> Any:
        return self._row

    async def fetch_all(self, sql: str, params: Any = ()) -> list[Any]:
        return [self._row]

    async def fetch_value(self, sql: str, params: Any = ()) -> Any:
        return None

    async def execute(self, sql: str, params: Any = ()) -> int:
        return 0

    async def execute_many(self, sql: str, rows: Any) -> None:
        return None

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def table_names(self) -> list[str]:
        return ["hot_serving_active_facts", "hot_serving_entity_index"]


def _server_shaped_fact_row(**overrides: Any) -> dict[str, Any]:
    """A fact row in the shape the server substrate hands back."""
    row: dict[str, Any] = {
        "id": uuid.uuid4(),
        "entity_id": uuid.uuid4(),
        "predicate": "status",
        "object_value": "active",
        "memory_domain": MemoryDomain.SEMANTIC.value,
        "memory_scope": "global",
        "initial_confidence": 0.9,
        "importance": 0.5,
        "use_count": 3,
        "source_signal_id": uuid.uuid4(),
        "provenance": "{}",
        "embedding_status": "pending",
        "created_at": datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        "last_queried_at": datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        "superseded_by": None,
        "entity_name": "Alpha",
    }
    row.update(overrides)
    return row


class TestTheFactRowConversion:
    """The conversion, on a row the embedded substrate cannot produce.

    The fact's identifiers are declared as text on the model, and every
    consumer of them treats them as text: the vector sink's point id is
    a pydantic field declared as ``str``, and a
    :class:`uuid.UUID` is not one.
    """

    async def test_a_uuid_fact_id_arrives_as_text(self) -> None:
        """The fact's own id is text on the model.

        Without the coercion the model carries a
        :class:`uuid.UUID` — and the vector sink's point id, which is
        that value, is a pydantic field declared as ``str`` and refuses
        it.
        """
        fact_id = uuid.uuid4()
        backend = _ServerShapedBackend(_server_shaped_fact_row(id=fact_id))

        fact = await FactRepository(backend).get_fact(str(fact_id))  # type: ignore[arg-type]

        assert fact is not None
        assert fact.id == str(fact_id)
        assert isinstance(fact.id, str)

    async def test_a_uuid_entity_id_arrives_as_text(self) -> None:
        """The entity the fact is about is text on the model too.

        The entity id is the other end of the same join, and it is
        looked up by text everywhere else in the repository layer — a
        fact that carries a different *type* for it cannot be matched
        to its entity.
        """
        entity_id = uuid.uuid4()
        backend = _ServerShapedBackend(_server_shaped_fact_row(entity_id=entity_id))

        fact = await FactRepository(backend).get_fact("fact")  # type: ignore[arg-type]

        assert fact is not None
        assert fact.entity_id == str(entity_id)
        assert isinstance(fact.entity_id, str)

    async def test_a_uuid_source_signal_id_arrives_as_text(self) -> None:
        """The evidence pointer is text on the model too.

        The pointer is what makes a fact's evidence walkable: it
        resolves to a cold-lake signal row, and the lookup is by id.
        A pointer of another type does not resolve.
        """
        signal_id = uuid.uuid4()
        backend = _ServerShapedBackend(_server_shaped_fact_row(source_signal_id=signal_id))

        fact = await FactRepository(backend).get_fact("fact")  # type: ignore[arg-type]

        assert fact is not None
        assert fact.source_signal_id == str(signal_id)
        assert isinstance(fact.source_signal_id, str)

    async def test_a_null_source_signal_id_stays_none(self) -> None:
        """A NULL is a NULL — not ``"None"`` and not ``""``.

        The column is nullable, and the call site is the thing that
        keeps it a NULL; the coercion is never handed the NULL to
        invent a value for.
        """
        backend = _ServerShapedBackend(_server_shaped_fact_row(source_signal_id=None))

        fact = await FactRepository(backend).get_fact("fact")  # type: ignore[arg-type]

        assert fact is not None
        assert fact.source_signal_id is None
        assert fact.superseded_by is None

    async def test_the_fact_id_is_usable_as_a_vector_point_id(self) -> None:
        """The consequence, in the consumer that actually breaks.

        The memory creator hands each fact's id to the vector sink as
        the point's id, and that id is a pydantic field declared as
        ``str``. A :class:`uuid.UUID` is not a string, so the write
        fails with a validation error — on the substrate that produces
        UUIDs, and only there.
        """
        # Imported here rather than at module scope so that the vector
        # package is not on this module's import path: the fact tests
        # must not depend on the vector extra being installed.
        from paa.storage.vector.store import VectorPoint

        fact_id = uuid.uuid4()
        backend = _ServerShapedBackend(_server_shaped_fact_row(id=fact_id))

        fact = await FactRepository(backend).get_fact(str(fact_id))  # type: ignore[arg-type]

        assert fact is not None
        point = VectorPoint(id=fact.id, vector=[0.0, 1.0], payload={})
        assert point.id == str(fact_id)
