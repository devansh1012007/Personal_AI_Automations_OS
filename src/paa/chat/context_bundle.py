"""The chat context bundle: persona + recalled facts + this session's turns.

A thin, chat-facing wrapper over :class:`~paa.context.gatherer.
BoundedContextGatherer` (C4.3). The gatherer already owns the two properties
chat needs — a hard token ceiling enforced by construction, and a total,
deterministic ordering (``_rank_key`` sorts by tier, score, then the
element's stable id) — so this module adds only the chat *shape*: the
persona slot, the last-k turns of the session, and the provenance list the
TUI's memory rail will render. It performs no retrieval of its own and no
I/O; the caller hands it candidates and gets a bundle back, exactly as the
gatherer does.

Determinism is a contract, not a hope. Same inputs in, byte-identical
``packet`` JSON out — the golden tests pin it — and the ordering never
depends on dict iteration or wall-clock: element ids are position-indexed
for turns (``turn:000000``) and content-derived for facts (``fact:<id>``),
which is what makes the rank key total over equal-scored candidates.

**Query relevance** (issue #142). A bundle built with a ``query`` scores
every fact's relevance as a pure, deterministic function of the query and
the recalled set — token-set coverage with entity names weighted double,
plus one hop of entity expansion so the facts on a multi-hop path outrank
unrelated noise even though only the first hop shares a token with the
question. A bundle built without one (or with a query that carries no
signal) keeps the historical flat ``relevance=1.0`` for every fact, byte
for byte. Relevance never *excludes* a fact — the floors are deliberately
zeroed here (recall already decided what memory stands behind the turn),
so a zero-overlap fact still packs under a generous ceiling. It does not
order the packet alone, either: the gatherer's rank key is
``relevance * confidence``, so confidence shares the ordering, and the
ceiling evicts by that product, not by relevance alone. Stated rather
than hidden: a confidence-1.0 noise fact (relevance 0.25) outranks — and
under a tight ceiling evicts — a lower-confidence fact on the multi-hop
path the query asks about (relevance 0.5, confidence 0.4). The #142
preference holds while path-fact confidence is not far below the noise's,
which is what the default install delivers; query-dominant ordering would
need a ranker change, deliberately out of scope here.

The signal window is ASCII and says so. ``_TOKEN_PATTERN`` matches
``[a-z0-9]`` runs over case-folded text, so ``Café`` contributes its ASCII
prefix — and a query written in CJK or any non-Latin script tokenises to
*no* signal at all, so the scorer steps aside and serves the flat legacy
packet, byte for byte, rather than erroring. A non-Latin *fact* under a
Latin query scores 0.0 and still packs (the floors are zeroed).
Discriminating non-Latin queries against non-Latin facts is the embeddings
extra's job (sentence-transformers semantic similarity), not lexical
coverage's; the graceful fallback says so instead of pretending.

Quarantine is a filter, not a tier. The memory layer's quarantine is
``hot_serving_unresolved_buffer`` (RFC §4.2: contradictory facts wait for a
human; neither record is believed while it waits). A quarantined fact's
confidence has already been degraded below every recall floor, so the
gatherer's own floor would usually drop it — but "usually" is not a
boundary. A fact mapping that carries a truthy ``quarantined`` marker is
excluded *before* ranking, so a caller that raises the floors cannot smuggle
a quarantined fact into a packet, and a caller that serves already-filtered
facts pays nothing. The chat facade stamps the marker from the open-conflict
buffer; the bundle trusts the marker and stays pure.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from paa.config import ContextSettings, get_settings
from paa.context.budget import CharEstimator, TokenEstimator
from paa.context.gatherer import BoundedContextGatherer, ContextElement, ContextPacket

__all__ = [
    "PERSONA_SLOT",
    "BundleProvenance",
    "ChatContextBundle",
    "build_context_bundle",
]

#: The bundle's one required slot. The persona fills it, which is what makes
#: ``vacant_slots`` (and therefore the packet's density and routing
#: directive) say something true about the bundle: a packet whose persona did
#: not fit its ceiling is a packet assembled without its instructions.
PERSONA_SLOT: Final = "persona"

#: Element-id prefixes. They are the provenance join between a packet's
#: packed elements and the candidates they came from; changing one changes
#: the bundle's golden bytes.
_PERSONA_ID: Final = "chat:persona"
_FACT_ID_PREFIX: Final = "fact:"
_TURN_ID_PREFIX: Final = "turn:"

#: The turn element's domain. The gatherer's ``compile`` (unlike its worker
#: packet) blocks no domains, so narrative/episodic content is carried — a
#: chat packet without the conversation is not a chat packet.
_TURN_DOMAIN: Final = "episodic"
_FACT_DOMAIN_DEFAULT: Final = "semantic"

#: Query-relevance tokenisation. Case-folded alphanumeric runs, so
#: ``is_owned_by`` tokenises into its words and ``Atlas`` matches ``atlas``;
#: the split never depends on locale or dictionary order. The pattern is
#: deliberately ASCII (see the module docstring's signal-window paragraph):
#: non-Latin scripts yield no tokens, which is the graceful flat-packet
#: fallback, not a silent ranking claim.
_TOKEN_PATTERN: Final = re.compile(r"[a-z0-9]+")

#: Function words with no entity signal. Filtered from *both* sides of the
#: overlap — a fact stating "is" and a query asking "does" would otherwise
#: out-score the entities both actually name. A closed, tiny list on
#: purpose: every word kept is one a fact can be about.
#:
#: ``how`` joins its wh-siblings (no fact is *about* "how"). ``no`` and
#: ``not`` stay filtered deliberately: they are function words that appear
#: in almost every question, and a token-set fraction cannot carry polarity
#: anyway — a negated question scores facts exactly as its positive form
#: does, discriminated by its content words (pinned by test). Polarity-aware
#: ranking needs semantic scoring, not lexical coverage.
_STOPWORDS: Final[frozenset[str]] = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "been", "being", "by",
        "can", "did", "do", "does", "for", "from", "had", "has", "have", "he",
        "her", "him", "his", "how", "i", "in", "into", "is", "it", "its",
        "me", "my", "no", "not", "of", "on", "or", "our", "she", "so", "that",
        "the", "their", "them", "they", "this", "to", "us", "was", "we",
        "were", "what", "when", "where", "which", "who", "whom", "why",
        "will", "with", "would", "you", "your",
    }
)

#: How much an entity-name hit outweighs a statement hit, on both sides of
#: the coverage fraction: a fact that is *about* an entity the query names
#: is more relevant than one that merely mentions the term somewhere in its
#: sentence.
_ENTITY_WEIGHT: Final = 2


@dataclass(frozen=True, slots=True)
class BundleProvenance:
    """One consulted fact, as the memory rail renders it.

    ``origin_session`` is the chat session the fact came from (stamped onto
    the fact's signal when the turn was remembered) — the cross-session
    visibility that the isolation policy allows deliberately, made visible
    at the render surface rather than silently mixed in.
    """

    fact_id: str
    statement: str
    confidence: float
    importance: float
    origin_session: str | None


@dataclass(frozen=True, slots=True)
class ChatContextBundle:
    """The assembled turn context, and the record of what went into it."""

    packet: ContextPacket
    provenance: tuple[BundleProvenance, ...]
    """The facts that survived packing, in packet order."""

    turns: tuple[str, ...]
    """The rendered recent-turn lines the packet carries, oldest first.

    Carried, not merely handed in: under a tight ceiling the packer may
    drop turn lines, and the bundle reports what it packed — the same
    discipline :attr:`provenance` applies to facts. What the model sees
    under ``[history]`` is exactly this tuple, so a dropped line is a
    line the reply cannot quote."""

    persona: str
    token_ceiling: int

    def rendered_json(self) -> str:
        """The packet's canonical JSON — the golden-determinism surface.

        ``model_dump_json`` on a frozen pydantic model of primitives is a
        pure function of the values, so two bundles built from the same
        inputs are byte-identical here. This is what the golden test pins
        and what ``/context`` (the TUI's show-the-packet-verbatim command)
        will render.
        """
        return self.packet.model_dump_json()


def _statement_of(fact: Mapping[str, Any]) -> str:
    """The fact's rendered text: a ``statement`` if given, else composed."""
    statement = fact.get("statement")
    if isinstance(statement, str) and statement:
        return statement
    parts = [fact.get("entity_name"), fact.get("predicate"), fact.get("object_value")]
    composed = " ".join(str(p) for p in parts if p is not None)
    return composed or str(fact.get("id", ""))


def _text_of(fact: Mapping[str, Any], key: str) -> str:
    """A mapping field as text; a non-string is absent, not ``"None"``."""
    value = fact.get(key)
    return value if isinstance(value, str) else ""


def _tokens(text: str) -> frozenset[str]:
    """The signal-bearing tokens of ``text``: case-folded, stopword-free."""
    return frozenset(
        token
        for token in _TOKEN_PATTERN.findall(text.casefold())
        if token not in _STOPWORDS
    )


def _coverage(entity: frozenset[str], statement: frozenset[str], against: frozenset[str]) -> float:
    """How much of one fact a token set talks about, in ``[0, 1]``.

    The fraction of the fact's tokens covered, with entity-name tokens
    counted ``_ENTITY_WEIGHT`` times on both sides — a fact whose every token
    is an entity the set names scores ``1.0``; a fact sharing nothing with it
    scores ``0.0``. A fact with no signal-bearing tokens at all has nothing
    to cover and scores ``0.0``.
    """
    rest = statement - entity
    denominator = _ENTITY_WEIGHT * len(entity) + len(rest)
    if denominator == 0:
        return 0.0
    numerator = _ENTITY_WEIGHT * len(entity & against) + len(rest & against)
    return numerator / denominator


def _fact_relevances(
    facts: Sequence[Mapping[str, Any]], query: str | None
) -> list[float]:
    """One relevance in ``[0, 1]`` per fact, positional. Pure and total.

    Without a signal-bearing query — ``None``, blank, or a query of pure
    function words — every fact keeps the historical ``1.0``: callers that
    ask no question get the pre-#142 packet, byte for byte.

    With one, a fact's relevance is its token coverage against the query
    *expanded by one hop of entity linkage*: the entity and object tokens of
    every *other* fact that directly overlaps the query join the token set.
    That is what makes the bundle prefer the multi-hop path — "Borealis
    is_owned_by Cygnus" shares no token with a question about Atlas until
    the anchor fact "Atlas is_owned_by Borealis" connects them — without
    ever excluding anything (see the module docstring's inclusion policy).

    Determinism: tokenisation, set sizes and intersections only — no dict
    iteration, no clock, no floats besides the final division. Positional
    self-exclusion keeps an anchor from scoring itself up through its own
    object tokens. Cost: the one-hop expansion is O(n²) over the kept-fact
    pool — bounded in every shipped caller by ``recall_k`` (default 5);
    only a direct API caller passing a large pool pays the quadratic cost.
    """
    if not facts:
        return []
    query_tokens = _tokens(query or "")
    if not query_tokens:
        return [1.0] * len(facts)

    profiles = [
        (
            _tokens(_text_of(fact, "entity_name")),
            _tokens(_statement_of(fact)),
            _tokens(_text_of(fact, "object_value")),
        )
        for fact in facts
    ]
    direct = [_coverage(entity, statement, query_tokens) for entity, statement, _ in profiles]

    relevances: list[float] = []
    for index, (entity, statement, _) in enumerate(profiles):
        # One hop: entities the *other* query-overlapping facts name. An
        # anchor's own tokens never feed its score — the loop above already
        # measures what the query itself covers.
        seeds: set[str] = set()
        for other, (other_entity, _, other_object) in enumerate(profiles):
            if other != index and direct[other] > 0.0:
                seeds |= other_entity | other_object
        relevances.append(_coverage(entity, statement, query_tokens | frozenset(seeds)))
    return relevances


def _fact_element(fact: Mapping[str, Any], relevance: float) -> ContextElement | None:
    """One recalled fact as a candidate. ``None`` for a malformed mapping.

    A fact without a usable id cannot be deduplicated or tie-broken (the
    rank key's final term is the id), so it is refused rather than packed
    with an invented identity. ``relevance`` is the query score from
    :func:`_fact_relevances` (``1.0`` when no query was supplied).
    """
    fact_id = fact.get("id")
    if not isinstance(fact_id, str) or not fact_id:
        return None
    return ContextElement(
        id=f"{_FACT_ID_PREFIX}{fact_id}",
        content=_statement_of(fact),
        relevance=relevance,
        confidence=_unit_float(fact.get("confidence"), 1.0),
        importance=_unit_float(fact.get("importance"), 0.0),
        memory_domain=str(fact.get("memory_domain") or _FACT_DOMAIN_DEFAULT),
    )


def _turn_element(index: int, turn: Mapping[str, Any]) -> ContextElement | None:
    """One recent turn as a candidate. Position-indexed id, stable rank key."""
    text = turn.get("text")
    if not isinstance(text, str) or not text:
        return None
    role = turn.get("role")
    role_text = role if isinstance(role, str) and role else "user"
    return ContextElement(
        id=f"{_TURN_ID_PREFIX}{index:06d}",
        content=f"{role_text}: {text}",
        relevance=1.0,
        confidence=1.0,
        importance=0.0,
        memory_domain=_TURN_DOMAIN,
    )


def _persona_element(persona: str) -> ContextElement | None:
    if not persona:
        return None
    return ContextElement(
        id=_PERSONA_ID,
        content=persona,
        relevance=1.0,
        confidence=1.0,
        importance=1.0,
        slot=PERSONA_SLOT,
    )


def _unit_float(value: Any, default: float) -> float:
    """A [0, 1] float from a candidate mapping, or the default.

    The gatherer validates its own fields (``ge``/``le`` on the model), so
    an out-of-range value here would raise at element construction; clamping
    keeps the bundle total over a recall result that carried, say, an
    unnormalised score.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    if number != number:  # NaN — a float can arrive from any substrate
        return default
    return min(1.0, max(0.0, number))


def _resolve_ceiling(
    token_ceiling: int | None, settings: ContextSettings | None
) -> int:
    """The bundle's ceiling: the explicit value, else the context engine's.

    Chat's default budget *is* the context engine's planner ceiling — one
    budget line for the runtime, not a second one that drifts. The
    ``ChatSettings.token_budget`` override is resolved by the caller (the
    loop) and arrives here as an explicit int.
    """
    if token_ceiling is not None:
        return token_ceiling
    effective = settings if settings is not None else get_settings().context
    return effective.token_ceiling


def build_context_bundle(
    *,
    persona: str,
    recalled_facts: Iterable[Mapping[str, Any]],
    recent_turns: Sequence[Mapping[str, Any]],
    token_ceiling: int | None = None,
    settings: ContextSettings | None = None,
    estimator: TokenEstimator | None = None,
    query: str | None = None,
) -> ChatContextBundle:
    """Assemble one turn's bundle under the token ceiling.

    :param persona: the persona slot's text; the first candidate offered and
        the slot the packet's density accounting tracks.
    :param recalled_facts: semantic facts from this turn's recall, as
        mappings with ``id`` plus the usual fact fields; a truthy
        ``quarantined`` key excludes the fact before ranking (see the module
        docstring).
    :param recent_turns: this session's last-k turns, oldest first, as
        ``{"role": ..., "text": ...}`` mappings.
    :param token_ceiling: explicit ceiling; ``None`` resolves the context
        engine's planner ceiling.
    :param settings: context tuning; defaults to the process settings.
    :param estimator: token measurement; defaults to the deterministic
        :class:`CharEstimator` (never the opportunistic tiktoken default —
        a bundle whose bytes depend on which optional package is installed
        would break the golden determinism this module promises).
    :param query: the question this turn's memory was consulted for; the
        turn's message on the loop path, the tool's ``query`` over MCP.
        Scores every fact's relevance (see the module docstring and
        :func:`_fact_relevances`) so the gatherer's rank key can
        discriminate; ``None`` (the default, and the pre-#142 behaviour of
        every caller that passes nothing) keeps the flat ``1.0``.
    """
    gatherer_settings = settings if settings is not None else get_settings().context
    ceiling = _resolve_ceiling(token_ceiling, gatherer_settings)
    measure = estimator if estimator is not None else CharEstimator.from_settings(
        gatherer_settings
    )

    # The gatherer's quality floors are the task pipeline's policy, not chat's:
    # recall already decided what memory stands behind (ranked by confidence,
    # quarantine excluded), and the consult row this turn's facade wrote says
    # "served" — a packet that then silently dropped the fact would make the
    # ledger lie about what the model saw. The bundle keeps the gatherer's
    # ceiling and total ordering; it takes over the floor decision by zeroing
    # both floors on a private copy. The quarantine marker still excludes
    # before ranking, which is exactly why it exists (see the module docstring).
    floorless = gatherer_settings.model_copy(
        update={"confidence_floor": 0.0, "relevance_floor": 0.0}
    )

    persona_element = _persona_element(persona)

    # Kept first, scored after: relevance is a function of the *set* (one hop
    # of entity linkage reads the other facts), so the pool is materialised
    # before any element carries a score. Turn elements and the persona are
    # not memory candidates and keep their ``1.0``.
    kept_facts: list[Mapping[str, Any]] = []
    for fact in recalled_facts:
        if fact.get("quarantined"):
            continue
        fact_id = fact.get("id")
        if not isinstance(fact_id, str) or not fact_id:
            continue
        kept_facts.append(fact)

    fact_relevances = _fact_relevances(kept_facts, query)
    fact_elements: list[ContextElement] = [
        element
        for element in (
            _fact_element(fact, relevance)
            for fact, relevance in zip(kept_facts, fact_relevances, strict=True)
        )
        if element is not None
    ]

    turn_elements: list[ContextElement] = []
    for index, turn in enumerate(recent_turns):
        element = _turn_element(index, turn)
        if element is None:
            continue
        turn_elements.append(element)

    hot: list[ContextElement] = (
        ([persona_element] if persona_element is not None else []) + fact_elements
    )
    packet = BoundedContextGatherer(floorless, estimator=measure).compile(
        hot,
        turn_elements,
        [PERSONA_SLOT],
        token_ceiling=ceiling,
    )

    # First-wins, matching the gatherer's ``_candidate_pool`` dedup: nothing
    # above enforces that ``recalled_facts`` carries unique ids, and the
    # packed element's content/confidence/importance come from the FIRST
    # record — so the provenance stamp must too. A dict-comprehension join
    # here would be last-write-wins and mis-attribute the origin session the
    # memory rail renders.
    by_element_id: dict[str, Mapping[str, Any]] = {}
    for fact in kept_facts:
        if isinstance(fact.get("id"), str):
            by_element_id.setdefault(f"{_FACT_ID_PREFIX}{fact.get('id')}", fact)
    provenance: list[BundleProvenance] = []
    for element in packet.elements:
        if not element.id.startswith(_FACT_ID_PREFIX):
            continue
        matched = by_element_id.get(element.id)
        if matched is None:  # pragma: no cover — the join is by construction
            continue
        origin = matched.get("session_id")
        provenance.append(
            BundleProvenance(
                fact_id=str(matched.get("id")),
                statement=element.content,
                confidence=element.confidence,
                importance=element.importance,
                origin_session=str(origin) if origin is not None else None,
            )
        )

    # The turn lines the packet actually carries, in conversation order. The
    # rank key ties every turn element on score and importance, so the id's
    # position index decides and the sort is total; sorting explicitly (rather
    # than trusting packet order) keeps the [history] section oldest-first even
    # if a re-ranker ever interleaves the elements.
    packed_turns = [
        element.content
        for element in sorted(
            (e for e in packet.elements if e.id.startswith(_TURN_ID_PREFIX)),
            key=lambda e: e.id,
        )
    ]

    return ChatContextBundle(
        packet=packet,
        provenance=tuple(provenance),
        turns=tuple(packed_turns),
        persona=persona,
        token_ceiling=ceiling,
    )
