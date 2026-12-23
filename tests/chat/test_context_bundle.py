"""The chat context bundle: determinism, budget, and the quarantine filter.

C4.3's contract, pinned:

* **Golden determinism** — same inputs in, byte-identical packet JSON out;
  input mapping key order is irrelevant, and the provenance order is stable.
* **Token-budget compliance** — ``allocated_tokens`` never exceeds the
  ceiling, for any ceiling; a tight ceiling evicts turn lines before facts,
  a tiny ceiling assembles an empty packet and leaves the persona slot
  honestly vacant.
* **Quarantine exclusion** — a fact carrying a truthy ``quarantined`` marker
  is excluded *before* ranking, so no ceiling or floor setting can smuggle
  one into a packet.
* **Recall-served facts reach the packet** — the gatherer's planner floors do
  not re-filter what chat recall already decided to serve: a consult row that
  says "served" above a packet that dropped the fact would make the ledger
  lie about the turn.
* **Shaping** — statement composition, missing ids refused, unit-float
  clamping, position-indexed turn ids.
* **Query relevance discriminates** (issue #142) — with a query, each fact's
  relevance is a deterministic keyword/entity score in [0, 1] instead of a
  flat 1.0, so the multi-hop facts the query asks about outrank unrelated
  noise under the ceiling. Relevance never *excludes* a fact — only the
  ceiling evicts — but it does not order the packet alone: the gatherer's
  rank key is ``relevance * confidence``, so the ceiling evicts by that
  product, not by relevance alone.
* **The signal window is honest about its limits** — ``how`` is a stopworded
  function word; ``not``/``no`` stay stopworded so a negated question scores
  facts exactly as its positive form does (lexical coverage cannot see
  polarity); and the window is ASCII, so a CJK query tokenises to no signal
  and degrades to the flat legacy packet.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from paa.chat.context_bundle import PERSONA_SLOT, build_context_bundle
from paa.config import ContextSettings

PERSONA = "You are PAA, a local-first assistant with persistent memory."

FACT_A = {
    "id": "f-apollo",
    "statement": "Apollo is blocked until Friday",
    "confidence": 0.6,  # sentence-extracted: below the planner's 0.70 floor
    "importance": 0.3,
    "memory_domain": "semantic",
    "session_id": "session-a",
}
FACT_B = {
    "id": "f-vault",
    "statement": "The vault syncs at midnight",
    "confidence": 0.9,
    "importance": 0.5,
    "memory_domain": "semantic",
}
TURNS = (
    {"role": "user", "text": "Apollo is blocked until Friday."},
    {
        "role": "assistant",
        "text": "Apollo is blocked until Friday.\n(from memory: Apollo is blocked until Friday)",
    },
)


def _bundle(**overrides: Any):
    kwargs: dict[str, Any] = {
        "persona": PERSONA,
        "recalled_facts": [FACT_A, FACT_B],
        "recent_turns": list(TURNS),
        "token_ceiling": 1500,
    }
    kwargs.update(overrides)
    return build_context_bundle(**kwargs)


class TestGoldenDeterminism:
    def test_same_inputs_byte_identical_packet(self) -> None:
        first = _bundle()
        second = _bundle()
        assert first.rendered_json() == second.rendered_json()
        assert first.provenance == second.provenance
        assert first.turns == second.turns

    def test_input_mapping_key_order_is_irrelevant(self) -> None:
        shuffled = [dict(reversed(list(fact.items()))) for fact in (FACT_A, FACT_B)]
        plain = _bundle(recalled_facts=[FACT_A, FACT_B])
        reordered = _bundle(recalled_facts=shuffled)
        assert plain.rendered_json() == reordered.rendered_json()

    def test_provenance_is_in_packet_order(self) -> None:
        bundle = _bundle()
        packet_fact_ids = [
            e.id.removeprefix("fact:") for e in bundle.packet.elements
        ]
        packet_fact_ids = [i for i in packet_fact_ids if i.startswith("f-")]
        assert [p.fact_id for p in bundle.provenance] == packet_fact_ids

    def test_origin_session_survives_into_provenance(self) -> None:
        bundle = _bundle()
        origins = {p.fact_id: p.origin_session for p in bundle.provenance}
        assert origins["f-apollo"] == "session-a"
        assert origins["f-vault"] is None


class TestTokenBudget:
    def test_generous_ceiling_carries_every_candidate(self) -> None:
        bundle = _bundle(token_ceiling=1500)
        assert bundle.packet.allocated_tokens <= 1500
        # persona + 2 facts + 2 turns, nothing evicted
        assert len(bundle.packet.elements) == 5
        assert len(bundle.provenance) == 2
        assert len(bundle.turns) == 2

    def test_allocated_tokens_never_exceeds_the_ceiling(self) -> None:
        for ceiling in (1, 5, 17, 24, 30, 40, 64, 128, 1500):
            bundle = _bundle(token_ceiling=ceiling)
            assert bundle.packet.allocated_tokens <= ceiling, ceiling
            assert bundle.token_ceiling == ceiling

    def test_tight_ceiling_evicts_turns_but_keeps_the_slot(self) -> None:
        bundle = _bundle(token_ceiling=30)
        assert bundle.packet.allocated_tokens <= 30
        assert len(bundle.turns) < len(TURNS)  # something was evicted
        assert bundle.packet.vacant_slots == ()  # the persona still resolved

    def test_tiny_ceiling_assembles_an_empty_packet(self) -> None:
        bundle = _bundle(token_ceiling=1)
        assert bundle.packet.elements == ()
        assert bundle.packet.allocated_tokens == 0
        assert bundle.provenance == ()
        assert bundle.turns == ()
        # ...and says so honestly: the persona slot is vacant.
        assert bundle.packet.vacant_slots == (PERSONA_SLOT,)

    def test_packed_turns_keep_conversation_order(self) -> None:
        bundle = _bundle(token_ceiling=1500)
        assert bundle.turns == (
            f"user: {TURNS[0]['text']}",
            f"assistant: {TURNS[1]['text']}",
        )

    def test_ceiling_resolves_from_the_given_context_settings(self) -> None:
        settings = ContextSettings(token_ceiling=256)
        bundle = _bundle(token_ceiling=None, settings=settings)
        assert bundle.token_ceiling == 256


class TestQuarantineExclusion:
    def test_quarantined_fact_is_excluded_before_ranking(self) -> None:
        quarantined = {
            **FACT_B,
            "id": "f-quarantined",
            "confidence": 1.0,
            "importance": 1.0,
            "quarantined": True,
        }
        bundle = _bundle(recalled_facts=[FACT_A, quarantined])
        # The best-scoring candidate in the pool never enters the packet.
        assert all(p.fact_id != "f-quarantined" for p in bundle.provenance)
        assert all(
            e.id != "fact:f-quarantined" for e in bundle.packet.elements
        )
        assert [p.fact_id for p in bundle.provenance] == ["f-apollo"]

    def test_all_quarantined_leaves_persona_and_turns(self) -> None:
        facts = [{**FACT_A, "quarantined": True}, {**FACT_B, "quarantined": 1}]
        bundle = _bundle(recalled_facts=facts)
        assert bundle.provenance == ()
        assert bundle.turns  # turns are not facts; they still pack
        assert [e.id for e in bundle.packet.elements if e.slot == PERSONA_SLOT] == [
            "chat:persona"
        ]


class TestRecallServedFactsReachThePacket:
    def test_below_floor_facts_still_pack(self) -> None:
        """The planner floor would drop FACT_A (confidence 0.60 < 0.70). Chat
        recall already decided to serve it — the packet must not re-refuse it
        behind a consult row that says ``returned=1``."""
        bundle = _bundle(recalled_facts=[FACT_A], recent_turns=[])
        assert [p.fact_id for p in bundle.provenance] == ["f-apollo"]
        assert any(e.id == "fact:f-apollo" for e in bundle.packet.elements)

    def test_the_consult_row_and_the_packet_agree(self) -> None:
        """Shaped like the loop: what the facade returned is what the packet
        carries, so ``MEMORY_RECALL_CONSULTED.returned`` stays truthful."""
        served = [FACT_A, FACT_B]
        bundle = _bundle(recalled_facts=served, recent_turns=[])
        served_ids = {str(f["id"]) for f in served}
        packed_ids = {
            e.id.removeprefix("fact:")
            for e in bundle.packet.elements
            if e.id.startswith("fact:")
        }
        assert packed_ids == served_ids


class TestShaping:
    def test_missing_statement_composes_from_the_triple(self) -> None:
        fact = {
            "id": "f-triple",
            "entity_name": "Apollo",
            "predicate": "is",
            "object_value": "blocked until Friday",
            "confidence": 0.6,
            "importance": 0.3,
        }
        bundle = _bundle(recalled_facts=[fact], recent_turns=[])
        assert bundle.provenance[0].statement == "Apollo is blocked until Friday"

    def test_fact_without_a_usable_id_is_refused(self) -> None:
        no_id = {**FACT_A, "id": ""}
        bundle = _bundle(recalled_facts=[no_id, FACT_B])
        assert [p.fact_id for p in bundle.provenance] == ["f-vault"]

    def test_turn_without_text_is_refused(self) -> None:
        bundle = _bundle(recent_turns=[{"role": "user"}, TURNS[0]])
        assert bundle.turns == (f"user: {TURNS[0]['text']}",)

    def test_empty_persona_is_stated_not_hidden(self) -> None:
        bundle = _bundle(persona="")
        assert bundle.persona == ""
        assert all(e.slot != PERSONA_SLOT for e in bundle.packet.elements)

    def test_out_of_range_confidence_is_clamped(self) -> None:
        bundle = _bundle(
            recalled_facts=[{**FACT_A, "confidence": 1.7, "importance": -3}],
            recent_turns=[],
        )
        element = next(
            e for e in bundle.packet.elements if e.id == "fact:f-apollo"
        )
        assert element.confidence == 1.0
        assert element.importance == 0.0

    @given(
        confidence=st.one_of(
            st.floats(allow_nan=True, allow_infinity=True), st.none()
        ),
        importance=st.one_of(
            st.floats(allow_nan=True, allow_infinity=True), st.none()
        ),
    )
    @hyp_settings(max_examples=100, deadline=None)
    def test_any_float_clamps_into_the_unit_interval(
        self, confidence: Any, importance: Any
    ) -> None:
        """A score can arrive from any substrate; the bundle stays total."""
        fact = {
            "id": "f-anything",
            "statement": "x",
            "confidence": confidence,
            "importance": importance,
        }
        bundle = _bundle(recalled_facts=[fact], recent_turns=[])
        element = next(
            e for e in bundle.packet.elements if e.id == "fact:f-anything"
        )
        assert 0.0 <= element.confidence <= 1.0
        assert 0.0 <= element.importance <= 1.0
        assert not math.isnan(element.confidence)  # no NaN
        assert not math.isnan(element.importance)


class TestProvenanceDeduplicatesFirstWins:
    """Duplicate fact ids reach the bundle from overlapping substrates.

    The packed element's content/confidence/importance come from the FIRST
    record (the gatherer's ``_candidate_pool`` dedup keeps the first), so the
    provenance stamp must too — a last-write-wins dict join would attribute
    the wrong origin session to the fact the memory rail renders.
    """

    def test_the_provenance_stamp_comes_from_the_first_record(self) -> None:
        first = dict(FACT_A, confidence=0.6, session_id="session-a")
        second = dict(FACT_A, confidence=0.95, session_id="session-zzz")
        bundle = _bundle(recalled_facts=[first, second, FACT_B], token_ceiling=1500)

        stamps = {p.fact_id: p for p in bundle.provenance}
        assert stamps["f-apollo"].origin_session == "session-a"
        assert stamps["f-apollo"].confidence == 0.6


# ---------------------------------------------------------------------------
# Issue #142 — discriminative query relevance on the default install
# ---------------------------------------------------------------------------

#: The issue's repro, shaped as recall would serve it: a two-hop ownership
#: chain (Atlas → Borealis → Cygnus) plus a high-confidence unrelated fact
#: whose only query overlap is the generic word "project". The triples ride
#: the fields ``_fact_dict`` stamps (entity/predicate/object, no statement),
#: so the composed statements exercise the entity-aware scorer.
ATLAS_QUERY = "Which group does the project that owns Atlas dependency belong to?"

HOP_ONE = {
    "id": "f-atlas",
    "entity_name": "Atlas",
    "predicate": "is_owned_by",
    "object_value": "Borealis",
    "confidence": 0.6,
    "importance": 0.3,
    "memory_domain": "semantic",
}
HOP_TWO = {
    "id": "f-borealis",
    "entity_name": "Borealis",
    "predicate": "is_owned_by",
    "object_value": "Cygnus",
    "confidence": 0.6,
    "importance": 0.3,
    "memory_domain": "semantic",
}
UNRELATED = {
    "id": "f-delta",
    "entity_name": "Delta",
    "predicate": "is",
    "object_value": "unrelated project",
    "confidence": 0.95,
    "importance": 0.5,
    "memory_domain": "semantic",
}
PATH_FACTS = [HOP_ONE, HOP_TWO, UNRELATED]


def _fact_relevances(bundle: Any) -> dict[str, float]:
    """Element relevance by fact id, in packet order."""
    return {
        e.id.removeprefix("fact:"): e.relevance
        for e in bundle.packet.elements
        if e.id.startswith("fact:")
    }


class TestQueryRelevance:
    """A query must make relevance discriminate instead of tying at 1.0."""

    def test_relevance_values_are_distinct_not_flat_one(self) -> None:
        bundle = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        relevances = _fact_relevances(bundle)
        assert len(relevances) == 3
        # Not the flat 1.0 the issue observed, and discriminating: the
        # path facts share one coverage value; the noise sits below it.
        assert set(relevances.values()) != {1.0}
        assert len(set(relevances.values())) == 2, relevances
        assert relevances["f-borealis"] == relevances["f-atlas"]

    def test_the_needed_link_outranks_the_unrelated_fact(self) -> None:
        bundle = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        relevances = _fact_relevances(bundle)
        assert relevances["f-borealis"] > relevances["f-delta"]
        assert relevances["f-atlas"] > relevances["f-delta"]

    def test_path_facts_are_packed_before_the_unrelated_one(self) -> None:
        """The pack order is the rank order: the two path facts, then noise."""
        bundle = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        assert list(_fact_relevances(bundle)) == ["f-atlas", "f-borealis", "f-delta"]

    def test_tight_ceiling_keeps_the_multihop_fact_and_evicts_noise(self) -> None:
        """The issue's observed outcome, reversed: the ceiling now evicts
        the least query-relevant fact first, so the multi-hop link packs."""
        bundle = _bundle(
            recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY, token_ceiling=30
        )
        assert list(_fact_relevances(bundle)) == ["f-atlas", "f-borealis"]
        assert "f-delta" not in _fact_relevances(bundle)

    def test_query_relevance_stays_in_the_unit_interval(self) -> None:
        bundle = _bundle(
            recalled_facts=[
                {**HOP_ONE, "confidence": 1.7, "importance": -3.0},
                dict(UNRELATED, statement="a" * 400),
            ],
            recent_turns=[],
            query=ATLAS_QUERY,
            token_ceiling=1500,
        )
        for relevance in _fact_relevances(bundle).values():
            assert 0.0 <= relevance <= 1.0


class TestRelevanceNeverExcludes:
    """The inclusion policy: relevance feeds the rank key, the ceiling evicts.

    Zero-overlap facts get relevance 0.0, not exclusion — the floors are
    zeroed because recall already decided what memory stands behind this
    turn, and a packet that silently dropped a served fact would make the
    consult row lie. Under a generous ceiling every fact still packs.
    Ordering is a different matter: the gatherer's rank key is
    ``relevance * confidence``, so confidence shares it (pinned below).
    """

    def test_confidence_shares_the_rank_key_with_relevance(self) -> None:
        """The rank key is ``relevance * confidence`` — pinned so the docstring's
        honesty is enforced: a confidence-1.0 noise fact (relevance 0.25)
        outranks a lower-confidence path fact (relevance 0.5) whose product is
        smaller, so under a tight ceiling the path fact is evicted first.
        This is the default install's actual behaviour, stated rather than
        hidden; query-dominance would need a ranker change (out of scope)."""
        noisy = dict(UNRELATED, confidence=1.0)
        low_conf_path = dict(HOP_TWO, confidence=0.4)
        facts = [HOP_ONE, low_conf_path, noisy]
        generous = _bundle(recalled_facts=facts, recent_turns=[], query=ATLAS_QUERY)
        relevances = _fact_relevances(generous)
        assert relevances["f-borealis"] == pytest.approx(0.5)  # relevance alone
        assert relevances["f-delta"] == pytest.approx(0.25)
        # ...but the packed order follows relevance x confidence: the
        # confidence-1.0 noise (0.25 x 1.0) outranks the confidence-0.4
        # second hop (0.5 x 0.4), so the tight ceiling evicts the hop first.
        tight = _bundle(
            recalled_facts=facts, recent_turns=[], query=ATLAS_QUERY, token_ceiling=30
        )
        assert list(_fact_relevances(tight)) == ["f-atlas", "f-delta"]

    def test_a_zero_overlap_fact_still_packs_when_the_ceiling_admits_it(self) -> None:
        bundle = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        assert set(_fact_relevances(bundle)) == {"f-atlas", "f-borealis", "f-delta"}
        assert _fact_relevances(bundle)["f-delta"] < 1.0

    def test_no_query_keeps_the_legacy_flat_relevance(self) -> None:
        legacy = _bundle(recalled_facts=PATH_FACTS, recent_turns=[])
        assert set(_fact_relevances(legacy).values()) == {1.0}

    def test_blank_query_behaves_like_no_query(self) -> None:
        legacy = _bundle(recalled_facts=PATH_FACTS, recent_turns=[])
        for blank in ("", "   "):
            bundle = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=blank)
            assert bundle.rendered_json() == legacy.rendered_json()


class TestQueryGoldenDeterminism:
    """The query-scored packet is as byte-stable as the legacy one."""

    def test_same_query_and_facts_are_byte_identical(self) -> None:
        first = _bundle(
            recalled_facts=PATH_FACTS, recent_turns=list(TURNS), query=ATLAS_QUERY
        )
        second = _bundle(
            recalled_facts=PATH_FACTS, recent_turns=list(TURNS), query=ATLAS_QUERY
        )
        assert first.rendered_json() == second.rendered_json()
        assert first.provenance == second.provenance

    def test_fact_mapping_key_order_is_irrelevant_under_a_query(self) -> None:
        shuffled = [dict(reversed(list(fact.items()))) for fact in PATH_FACTS]
        plain = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        reordered = _bundle(recalled_facts=shuffled, recent_turns=[], query=ATLAS_QUERY)
        assert plain.rendered_json() == reordered.rendered_json()

    def test_the_query_is_part_of_the_packet_identity(self) -> None:
        """Two different queries over the same facts produce different
        relevance values — the packet honestly reflects which question the
        memory was consulted for."""
        atlas = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query=ATLAS_QUERY)
        other = _bundle(
            recalled_facts=PATH_FACTS, recent_turns=[], query="What does the vault do?"
        )
        assert _fact_relevances(atlas) != _fact_relevances(other)
        assert _fact_relevances(other)["f-delta"] == 0.0


class TestFunctionWordsAndTheAsciiWindow:
    """The stopword list and the ASCII signal window, pinned as decisions.

    ``how`` is a function word (a fact is never *about* "how"), so it joins
    its wh-siblings in the stopword set. ``no``/``not`` stay stopworded
    deliberately: they appear in almost every question, and token-set
    coverage cannot represent polarity anyway — a negated question
    discriminates by its content words, so it scores facts exactly as its
    positive form does. The window itself is ASCII ``[a-z0-9]`` runs over
    case-folded text: a query written entirely in CJK tokenises to no signal
    and the scorer steps aside (the flat legacy packet) rather than pretending
    to rank what it cannot read — non-Latin discrimination is the embeddings
    extra's job, not lexical coverage's.
    """

    def test_a_pure_how_query_carries_no_signal(self) -> None:
        """RED before "how" joined the stopwords: the scored packet differs
        from the flat legacy one; after, a query of pure ``how`` is a
        signalless query and degrades to it, byte for byte."""
        how = _bundle(recalled_facts=PATH_FACTS, recent_turns=[], query="How? how HOW")
        legacy = _bundle(recalled_facts=PATH_FACTS, recent_turns=[])
        assert how.rendered_json() == legacy.rendered_json()

    def test_how_no_longer_inflates_a_content_query(self) -> None:
        """A fact containing the word ``how`` gets no coverage credit for it:
        the relevance under "how atlas" equals the relevance under "atlas"."""
        fact = {
            "id": "f-howto",
            "statement": "the how atlas guide reads",
            "confidence": 0.6,
            "importance": 0.3,
        }
        with_how = _bundle(recalled_facts=[fact], recent_turns=[], query="how atlas")
        without = _bundle(recalled_facts=[fact], recent_turns=[], query="atlas")
        scored = _fact_relevances(with_how)["f-howto"]
        assert scored == _fact_relevances(without)["f-howto"]

    def test_negation_is_discriminated_by_content_words_not_by_not(self) -> None:
        """``not``/``no`` stay stopworded on purpose: coverage is a token-set
        fraction and cannot carry polarity, so the negated question scores
        facts exactly as its positive form does — pinned so the choice is a
        decision, not an accident."""
        negated = _bundle(
            recalled_facts=PATH_FACTS,
            recent_turns=[],
            query="Which project is NOT owned by Borealis?",
        )
        positive = _bundle(
            recalled_facts=PATH_FACTS,
            recent_turns=[],
            query="Which project is owned by Borealis?",
        )
        assert _fact_relevances(negated) == _fact_relevances(positive)

    def test_a_cjk_query_gracefully_degrades_to_the_legacy_packet(self) -> None:
        """The ASCII window finds no tokens in a CJK query, so the scorer
        steps aside — the flat ``relevance=1.0`` legacy packet, byte for
        byte, no error."""
        cjk = _bundle(
            recalled_facts=PATH_FACTS, recent_turns=[], query="阿特拉斯属于哪个集团"
        )
        legacy = _bundle(recalled_facts=PATH_FACTS, recent_turns=[])
        assert cjk.rendered_json() == legacy.rendered_json()

    def test_diacritics_contribute_their_ascii_prefix(self) -> None:
        """``Café`` case-folds and the pattern matches up to the ``é``, so the
        token is ``caf`` and coverage is computed on the truncated form —
        documented behaviour, not silent unicode awareness."""
        fact = {
            "id": "f-cafe",
            "statement": "The café serves Atlas",
            "confidence": 0.6,
            "importance": 0.3,
        }
        bundle = _bundle(recalled_facts=[fact], recent_turns=[], query="Café")
        # tokens: {caf, serves, atlas} against {caf} -> 1/3
        assert _fact_relevances(bundle)["f-cafe"] == pytest.approx(1 / 3)
