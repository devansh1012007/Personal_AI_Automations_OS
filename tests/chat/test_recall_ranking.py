"""Chat recall ranking discriminates on the default install (issue #142).

What is pinned here
-------------------
* The issue's own repro, as a fixture: the three-hop ownership chain
  (Atlas → Borealis → Cygnus → Hydra Group) plus one unrelated fact (Delta),
  and the query that walks it. Before the fix every element's relevance was
  the hardcoded 1.0, the unrelated Delta fact was served on a single token
  overlap ("project") indistinguishable from the on-path facts' evidence, and
  the needed link ("Borealis is owned by Cygnus") never entered the served
  set at all — no probe token occurs in its statement, so only an entity hop
  from the matched Atlas fact can reach it.
* The relevance signal: every served fact carries a ``recall_score`` in
  [0, 1] (the repo's trigram gate over query vs. statement), the packet
  reports it as the fact element's ``relevance`` instead of 1.0, and the
  on-path link ranks above the unrelated fact.
* The bounds of the hop expansion: one round only (a hop fact never seeds
  another hop), at most ``k`` seeds, at most ``k`` object resolutions and
  at most ``k`` pool joins per seed, and the served set still cut to ``k``.
  Under hub load the tier's structural discrimination keeps the chain link
  above the entity's freshest phrase chatter — measured scope, not a
  guarantee: the extended hub test pins the filed single-seed shape (margins
  documented at ``_RECALL_HOP_DECAY``), while chatter re-entering via the
  in-results branch (a second seed, same entity) or exhausting the
  freshest-first resolution budget ahead of an older link can re-tie it.
* Determinism: the same query over the same store serves the same facts in
  the same order with the same scores, ties break on the unique id (the
  repo's total-order convention), and the packet bytes are stable.
* Hostile input: a NUL in the query is dropped by the probe builder and
  scores deterministically; an empty query serves nothing; a malformed
  ``recall_score`` clamps into the unit interval at the bundle.

The hash embedder is deliberately absent from every test here: the chat
recall path never consults it (issue #142's own attribution), so the
discrimination must hold with no vector backend at all.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from paa.chat.context_bundle import build_context_bundle
from paa.chat.loop import _ranked_by_recall
from paa.memory.facts import Fact, FactRepository, trigram_similarity
from tests.chat.conftest import ChatHarness

#: The issue's fixture: a three-hop chain plus one unrelated fact. The
#: predicate/object split is what the fact store actually holds — the
#: statement is the rendered "subject predicate object" form.
ISSUE_FIXTURE: tuple[tuple[str, str, str], ...] = (
    ("Atlas", "has dependency", "Borealis"),
    ("Borealis", "is owned by", "Cygnus"),
    ("Cygnus", "is part of", "Hydra Group"),
    ("Delta", "is unrelated project", "Delta standalone"),
)

#: The issue's query, verbatim.
ISSUE_QUERY = "Which group does the project that owns Atlas dependency belong to?"

#: A chain whose second hop is reachable ONLY through a hop fact: "Gamma is
#: part of Epsilon" can be served only if hop facts seed further hops, which
#: the one-round bound forbids.
CHAIN_FIXTURE: tuple[tuple[str, str, str], ...] = (
    ("Alpha", "depends on", "Beta"),
    ("Beta", "belongs to", "Gamma"),
    ("Gamma", "is part of", "Epsilon"),
)
CHAIN_QUERY = "What does Alpha depend on?"


async def _seed(
    h: ChatHarness, fixture: tuple[tuple[str, str, str], ...], *, start_hour: int = 0
) -> None:
    """Seed ``fixture`` as facts with explicit, strictly increasing timestamps.

    Explicit ``now`` values (not the wall clock) keep hop selection — which
    ranks by confidence, importance, then age — deterministic regardless of
    the clock's resolution at seeding time.
    """
    repo = FactRepository(h.db)
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for index, (entity, predicate, obj) in enumerate(fixture):
        entity_id = await repo.upsert_entity("project", entity)
        await repo.add_fact(
            entity_id,
            predicate,
            obj,
            confidence=0.95,
            importance=0.5,
            now=base + timedelta(hours=start_hour + index),
        )


async def _recall(h: ChatHarness, query: str, *, k: int = 5) -> list[dict[str, Any]]:
    sid = await h.service.create_session()
    facade = h.facade_for(sid)
    return await facade.recall(query, k=k)


class TestIssueRepro:
    """The issue's exact repro: on-path above unrelated, relevance that
    discriminates. Every assertion in this class failed before the fix
    (Borealis omitted; every relevance 1.0)."""

    async def test_the_multi_hop_link_is_served_above_the_unrelated_fact(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        recalled = await _recall(h, ISSUE_QUERY)

        statements = [f["statement"] for f in recalled]
        # The link no probe token can reach — the omission the issue filed.
        assert "Borealis is owned by Cygnus" in statements
        # ...and it outranks the unrelated fact (fails today: Delta is first
        # and indistinguishable — every fact ties at its confidence).
        delta = statements.index("Delta is unrelated project Delta standalone")
        borealis = statements.index("Borealis is owned by Cygnus")
        assert borealis < delta
        # The direct Atlas match outranks its own hop child — decay is real.
        assert statements.index("Atlas has dependency Borealis") < borealis
        # Scores are unit floats, and the served set is at most k.
        assert all(0.0 <= f["recall_score"] <= 1.0 for f in recalled)
        assert len(recalled) <= 5

    async def test_the_packet_reports_the_recall_score_not_a_flat_1(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        sid = await h.service.create_session()
        facade = h.facade_for(sid)
        recalled = await facade.recall(ISSUE_QUERY, k=5)
        # Through the facade's context slot — the loop's own path.
        bundle = facade.build_context(
            persona="p",
            recalled_facts=recalled,
            recent_turns=[],
            token_ceiling=1500,
        )
        fact_elements = [
            e for e in bundle.packet.elements if e.id.startswith("fact:")
        ]
        relevances = [e.relevance for e in fact_elements]
        # Not the flat 1.0 the issue observed — the signal discriminates.
        assert set(relevances) != {1.0}
        assert len(set(relevances)) >= 2
        assert all(0.0 <= r <= 1.0 for r in relevances)
        # The packet's relevance is exactly the score recall served the fact
        # on, so the packet and the consult row agree on *why* it was served.
        by_statement = {f["statement"]: f["recall_score"] for f in recalled}
        for element in fact_elements:
            assert element.relevance == by_statement[element.content]
        # Packet order mirrors recall order: the on-path link above Delta.
        contents = [e.content for e in fact_elements]
        assert contents.index("Borealis is owned by Cygnus") < contents.index(
            "Delta is unrelated project Delta standalone"
        )
        # pollution_ratio is unchanged in *semantics* (persona is the only
        # required slot, so fact tokens count by construction); it stays a
        # reported unit float, not a value this fix re-derives.
        assert 0.0 <= bundle.packet.pollution_ratio <= 1.0

    async def test_hop_fact_scores_decay_from_their_parent(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        """Half credit per hop: the link's score is the Atlas match's score
        decayed one hop, not its own (near-zero) lexical fit."""
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        recalled = await _recall(h, ISSUE_QUERY)
        by_statement = {f["statement"]: f["recall_score"] for f in recalled}
        atlas = by_statement["Atlas has dependency Borealis"]
        hop = by_statement["Borealis is owned by Cygnus"]
        assert hop == atlas * 0.5  # _RECALL_HOP_DECAY, exactly the same product
        assert hop < atlas


class TestHopBounds:
    """The expansion is one round, k-seeded, and the served set stays at k."""

    async def test_a_hop_fact_never_seeds_a_second_hop(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        """The chain's third fact is reachable only THROUGH the hop fact
        (Beta), never by a probe. Serving it would mean expansion feeds hop
        facts back into itself — the unbounded walk the bound forbids."""
        h = chat()
        await _seed(h, CHAIN_FIXTURE)
        recalled = await _recall(h, CHAIN_QUERY)

        statements = [f["statement"] for f in recalled]
        assert "Alpha depends on Beta" in statements  # probe match
        assert "Beta belongs to Gamma" in statements  # hop 1: the reach
        assert not any(s.startswith("Gamma is part of") for s in statements)

    async def test_the_served_set_stays_at_k(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        """Load: a hub entity with far more facts than k. The per-entity
        fetch is scan-bounded and the final cut is [:k], so neither the
        probe pool nor the expansion can push the served set past k — and
        the hub's freshest chatter cannot displace the structural link the
        hop exists to surface (REV-142 R-W2-001)."""
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        repo = FactRepository(h.db)
        borealis_id = await repo.upsert_entity("project", "Borealis")
        base = datetime(2026, 1, 2, tzinfo=UTC)
        for i in range(40):
            await repo.add_fact(
                borealis_id,
                "note",
                f"background fact {i}",
                confidence=0.95,
                importance=0.5,
                now=base + timedelta(minutes=i),
            )
        recalled = await _recall(h, ISSUE_QUERY, k=3)

        assert len(recalled) == 3
        statements = [f["statement"] for f in recalled]
        # The mechanism, pinned: the direct Atlas match first; the link
        # second, because it is the only hop fact that continues the chain
        # (its object value "Cygnus" resolves to an entity), so it keeps the
        # parent's full decayed credit while every fresher note decays a
        # second time and drops below even the unrelated-but-probe-matched
        # Delta. Before the hop tier discriminated, all of Borealis's facts
        # tied at the parent's flat credit, decayed confidence decided the
        # tie, and the two freshest notes took both hop slots — the link was
        # not even fetched (the per-entity fetch ranks by the same decayed
        # confidence), let alone served.
        assert statements == [
            "Atlas has dependency Borealis",
            "Borealis is owned by Cygnus",
            "Delta is unrelated project Delta standalone",
        ]
        # The freshest notes are the displaced, not the displacers.
        assert not any(s.startswith("Borealis note") for s in statements)
        assert "Cygnus is part of Hydra Group" not in statements

    async def test_unresolvable_object_values_expand_nothing(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        """An object value that is a phrase, not an entity name, is the
        normal miss — the tier degrades to the probe result untouched."""
        h = chat()
        fixture = (("Apollo", "is blocked until", "Friday morning"),)
        await _seed(h, fixture)
        recalled = await _recall(h, "What happens on Friday?")

        assert [f["statement"] for f in recalled] == [
            "Apollo is blocked until Friday morning"
        ]


class TestDeterminism:
    """Same store, same query: same order, same scores, stable packet bytes."""

    async def test_two_recalls_agree_on_order_and_scores(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        first = await _recall(h, ISSUE_QUERY)
        second = await _recall(h, ISSUE_QUERY)
        assert [(f["id"], f["recall_score"]) for f in first] == [
            (f["id"], f["recall_score"]) for f in second
        ]

    async def test_the_packet_bytes_are_stable(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        recalled = await _recall(h, ISSUE_QUERY)
        first = build_context_bundle(
            persona="p", recalled_facts=recalled, recent_turns=[], token_ceiling=1500
        )
        second = build_context_bundle(
            persona="p", recalled_facts=recalled, recent_turns=[], token_ceiling=1500
        )
        assert first.rendered_json() == second.rendered_json()

    async def test_equal_scores_tiebreak_on_the_id(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        """Two facts with identical statements, confidence and importance
        share a rank key everywhere except its final term — the unique id
        (the repo's total-order convention). Confidence is decay-derived, so
        "identical" needs an identical seed timestamp: one minute apart and
        the fractional idle time would break the tie before the id could."""
        h = chat()
        repo = FactRepository(h.db)
        entity_id = await repo.upsert_entity("project", "Atlas")
        base = datetime(2026, 1, 1, tzinfo=UTC)
        ids = [
            await repo.add_fact(
                entity_id,
                "note",
                "identical text",
                confidence=0.95,
                importance=0.5,
                now=base,
            )
            for _ in range(2)
        ]
        recalled = await _recall(h, "Atlas note")

        assert [f["id"] for f in recalled] == sorted(ids)
        assert len({f["recall_score"] for f in recalled}) == 1


class TestHostileInput:
    """NUL, empties, and malformed scores: degrade or clamp, never raise."""

    async def test_nul_in_the_query_is_dropped_and_still_recalls(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        first = await _recall(h, "What is\x00Atlas dependency?")
        second = await _recall(h, "What is\x00Atlas dependency?")

        statements = [f["statement"] for f in first]
        assert "Atlas has dependency Borealis" in statements
        assert [(f["id"], f["recall_score"]) for f in first] == [
            (f["id"], f["recall_score"]) for f in second
        ]

    async def test_empty_and_blank_queries_serve_nothing(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        assert await _recall(h, "") == []
        assert await _recall(h, "   ") == []

    async def test_k_zero_serves_nothing(
        self, chat: Callable[..., ChatHarness]
    ) -> None:
        h = chat()
        await _seed(h, ISSUE_FIXTURE)
        assert await _recall(h, ISSUE_QUERY, k=0) == []

    @given(
        score=st.one_of(
            st.floats(allow_nan=True, allow_infinity=True), st.none(), st.booleans()
        )
    )
    @hyp_settings(max_examples=100, deadline=None)
    def test_a_malformed_recall_score_clamps_into_the_unit_interval(
        self, score: Any
    ) -> None:
        """A score can arrive from any substrate; the bundle stays total."""
        fact = {
            "id": "f-anything",
            "statement": "x",
            "confidence": 0.5,
            "importance": 0.5,
            "recall_score": score,
        }
        bundle = build_context_bundle(
            persona="p", recalled_facts=[fact], recent_turns=[], token_ceiling=100
        )
        element = next(e for e in bundle.packet.elements if e.id == "fact:f-anything")
        assert 0.0 <= element.relevance <= 1.0
        assert not math.isnan(element.relevance)


class TestRankingProperty:
    """The pure ranking core, for arbitrary inputs (Hypothesis)."""

    @given(
        query=st.text(min_size=0, max_size=80),
        rows=st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=1000),
                st.text(min_size=0, max_size=60),
                st.floats(min_value=0.0, max_value=1.0),
                st.floats(min_value=0.0, max_value=1.0),
            ),
            unique_by=lambda row: row[0],
            min_size=0,
            max_size=12,
        ),
    )
    @hyp_settings(max_examples=100, deadline=None)
    def test_ranking_is_total_and_scores_stay_unit(
        self, query: str, rows: list[tuple[int, str, float, float]]
    ) -> None:
        facts = [
            _plain_fact(f"f-{index}", statement, confidence, importance)
            for index, statement, confidence, importance in rows
        ]
        scores = {f.id: trigram_similarity(query, f.statement) for f in facts}
        ranked = _ranked_by_recall(facts, scores)

        assert all(0.0 <= s <= 1.0 for s in scores.values())
        assert len(ranked) == len(facts)
        assert {f.id for f in ranked} == {f.id for f in facts}
        keys = [
            (-scores[f.id], -f.confidence, -f.importance, f.id) for f in ranked
        ]
        assert keys == sorted(keys)
        # Total: no two distinct candidates share a rank position.
        assert len(set(keys)) == len(keys)


def _plain_fact(
    fact_id: str, statement: str, confidence: float, importance: float
) -> Fact:
    """A Fact whose rendered statement embeds ``statement`` verbatim."""
    return Fact(
        id=fact_id,
        entity_id="e-1",
        predicate="is",
        object_value=statement,
        domain="semantic",
        scope="global",
        initial_confidence=confidence,
        confidence=confidence,
        importance=importance,
        use_count=0,
        source_signal_id=None,
        provenance={},
        embedding_status="indexed",
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
        last_queried_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
