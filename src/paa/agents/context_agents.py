"""The two context builders. RFC §2.1 agents 2 and 5, §2.2.

Why two and not one
-------------------
RFC §2.2 argues the separation on token cost and focus. There is a stronger
reason: **blast radius**. The planner packet legitimately contains strategy,
themes and relationship history. A worker runs semi-trusted code inside a
sandbox. Handing the worker the planner's packet would place the user's
long-horizon thinking inside the process most likely to be compromised.

So the split is a security boundary, not an optimisation, and
:class:`WorkerContextBuilder` enforces it — when it runs — by dropping every
narrative domain outright; the built-in pipeline never dispatches it today.

On "context builder uses AI"
----------------------------
The project brief asks for this, and it is implemented — but with a strict
division of labour:

* **AI proposes what to look for.** Query expansion and slot inference: turning
  "fix the login bug" into search terms and a required-slot list.
* **Deterministic code decides what gets in.** Ranking, the token ceiling, and
  the routing directive stay in :class:`~paa.context.gatherer.BoundedContextGatherer`.

That boundary matters. If a model chose packet contents, then text retrieved
from an untrusted source could argue its way into the planner's context — and
the packet would stop being reproducible, breaking ledger replay. With the
split, a compromised expansion can only *choose what to look for*, and the
facts it leads to are still facts somebody stored.

What the split does **not** do is make irrelevant facts harmless. The density
check measures how many required slots the packet resolves, and a hot fact
resolves a slot by its *predicate* — so an irrelevant fact that happens to
share a required slot's name counts as resolving it, and inflates the
density that is supposed to reveal the gap. The hot tier is also not
relevance-filtered: the relevance floor is applied to the semantic tier
only, and a hot fact is pinned at ``relevance=1.0`` because it was matched
literally against a search term. Neither of those is a reason to widen the
retrieval — it is a reason to keep the retrieval literal, which is what
:meth:`_BaseContextBuilder._hot_facts` now guarantees.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any, Protocol

import structlog

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult
from paa.context.gatherer import (
    NARRATIVE_MEMORY_DOMAINS,
    BoundedContextGatherer,
    ContextElement,
)
from paa.core.types import AgentRole, as_text
from paa.memory.decay import effective_confidence
from paa.memory.domains import narrative_domains
from paa.memory.touch import touch_recalled
from paa.models.base import redact
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.like import like_pattern, like_predicate

__all__ = ["PlannerContextBuilder", "QueryExpander", "WorkerContextBuilder"]

log = structlog.get_logger(__name__)

def _payload_unit_interval(payload: Any, key: str, default: float) -> float:
    """Read an untrusted vector snapshot number without letting it crash recall."""
    try:
        value = float(payload.get(key, default))
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(value):
        return default
    return max(0.0, min(1.0, value))


#: Words carrying no retrieval signal. Dropped before a goal becomes search
#: terms, so "fix the login bug" queries on {fix, login, bug} rather than
#: matching every fact containing "the".
# A word list, kept as split text rather than a 50-element literal: the literal
# form is either one line over the length limit or an unreadable multi-line
# block. SIM905 is ignored for this file in pyproject for that reason.
_STOPWORDS = frozenset(
    (
        "a an and are as at be but by for from has have how i if in into is it its of "
        "on or that the their then there these this to was were what when where which "
        "who will with would you your please can could should make made get got need "
        "want"
    ).split()
)


class QueryExpander(Protocol):
    """Optional AI assist: goal text -> search terms and required slots."""

    async def expand(self, goal: str) -> tuple[list[str], list[str]]:
        """Return ``(search_terms, required_slots)``."""
        ...


class _KeywordExpander:
    """Deterministic fallback. No model, no network, fully reproducible."""

    async def expand(self, goal: str) -> tuple[list[str], list[str]]:
        words = re.findall(r"[a-zA-Z_][\w\-.]{2,}", goal.lower())
        # "." and "-" sit inside the character class above, so a sentence's
        # trailing punctuation glues onto its last word ("workspace root."
        # tokenizes as "root."). A term is a word, not the sentence's
        # punctuation, so the trailing run is stripped at the source —
        # otherwise the goal's own period becomes a search term and, worse,
        # a reported vacant slot.
        terms = [w for w in dict.fromkeys(w.rstrip(".-") for w in words) if w not in _STOPWORDS]
        # A required slot is resolved by *predicate equality* — a fact whose
        # predicate column is exactly the slot string — and fact predicates
        # are snake_case relation names ("api_key", "status"), never
        # filenames or dotted paths. Inferring slots from "."- or "/"-shaped
        # tokens therefore manufactured vacancies memory could never fill,
        # and a goal that named its own file parked on the density gate for
        # context that was in the goal all along (issue #207, audit
        # F-08-09). File-like tokens stay search terms; a snake_case
        # identifier is the one shape a predicate can actually resolve, so
        # it alone infers a slot.
        slots = [t for t in terms if "_" in t]
        return terms[:12], slots[:6]


class _BaseContextBuilder(Agent):
    """Shared retrieval plumbing.

    **Read-only by construction** (RFC §2.1 agent 2: "banned from writing to
    any storage layer"). The one exception is the post-recall retention
    touch at :func:`paa.memory.touch.touch_recalled`: after ``handle()`` returns, touch
    advances ``use_count``/``last_queried_at`` — derived-state exception.
    """

    can_delegate = False

    def __init__(
        self,
        *,
        db: RelationalBackend | None = None,
        vector_store: Any = None,
        graph_store: Any = None,
        embedder: Any = None,
        expander: QueryExpander | None = None,
        gatherer: BoundedContextGatherer | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._db = db
        self._vectors = vector_store
        self._graph = graph_store
        self._embedder = embedder
        self._expander = expander or _KeywordExpander()
        self._gatherer = gatherer or BoundedContextGatherer()

    async def _expand(self, goal: str, declared: list[str]) -> tuple[list[str], list[str]]:
        """Derive search terms and slots, tolerating an AI expander failure."""
        try:
            terms, inferred = await self._expander.expand(goal)
        except Exception as exc:
            # An expander outage must degrade retrieval quality, not fail the
            # task — hence the deterministic fallback is always available.
            # Redacted like every warning in this module: the exception text
            # comes from model-provider calls whose messages can embed
            # endpoint/request text.
            log.warning("context.expander_failed", error=redact(str(exc)))
            terms, inferred = await _KeywordExpander().expand(goal)

        slots = list(dict.fromkeys([*declared, *inferred]))
        return terms, slots

    async def _hot_facts(self, terms: list[str], *, limit: int = 60) -> list[ContextElement]:
        """Relational candidates, with confidence decayed at read time.

        Decay is applied here rather than trusted from the row because the
        stored value is ``C₀``; using it directly would treat a two-year-stale
        fact as freshly verified.

        **The search is literal.** A term is a word, and a word that happens
        to contain a LIKE metacharacter is that word, not a pattern: an
        unescaped ``_`` matches any character, so the term ``foo_bar`` would
        also retrieve ``fooXbar``. That matters more here than it would in
        an ordinary search, because a retrieved fact is not merely returned
        — it becomes a :class:`~paa.context.gatherer.ContextElement` with
        ``relevance=1.0`` and ``slot=`` the fact's *predicate*, and the
        gatherer resolves a required slot from that predicate. An unrelated
        fact that happens to share a required slot's name therefore
        *resolves* it, which inflates the context density and silently
        retires the vacancy that would have sent the task to a human. The
        hot tier is not relevance-filtered — the relevance floor is applied
        to the semantic tier only — so nothing downstream removes a fact
        that should never have been retrieved.

        The pattern is built by :mod:`paa.storage.relational.like`, which
        also drops the NUL byte that would otherwise end the pattern where
        SQLite reads it and turn the search into a match-everything scan. A
        term with nothing left to search for once the NULs are gone is
        skipped rather than compiled into a pattern of ``"%%"``, which would
        match every fact in the table.
        """
        if self._db is None or not terms:
            return []

        patterns: list[str] = []
        for term in terms:
            try:
                patterns.append(like_pattern(term))
            except ValueError:
                # A term with nothing to search for — empty, or nothing but
                # NUL bytes — is not a term. Skipping it is the whole answer:
                # the alternative is a pattern of "%%", which matches every
                # fact in the table, and the whole point of this tier is
                # that a retrieved fact is a fact somebody asked for.
                continue
        if not patterns:
            return []

        predicate = like_predicate("f.object_value", "f.predicate")
        clauses = " OR ".join([predicate] * len(patterns))
        params: list[Any] = []
        for pattern in patterns:
            params.extend([pattern, pattern])
        params.append(limit)

        rows = await self._db.fetch_all(
            "SELECT f.id, f.entity_id, f.predicate, f.object_value, f.memory_domain, "
            "       f.initial_confidence, f.importance, f.last_queried_at, e.canonical_name "
            "FROM hot_serving_active_facts f "
            "JOIN hot_serving_entity_index e ON e.id = f.entity_id "
            f"WHERE f.superseded_by IS NULL AND ({clauses}) "
            # The tiebreaker makes the sort key *total*, so the cut is settled
            # by the ordering rather than by whichever way an engine happened
            # to arrange the ties: importance is a float, and a batch of
            # facts sharing one importance value would otherwise be truncated
            # to the first sixty of an order the SQL does not define.
            # SQLite is in fact deterministic for a fixed plan, but that is an
            # implementation detail rather than a guarantee, and PostgreSQL
            # does not promise an order among ties at all — so the same
            # request could hand the model a different context on the other
            # backend. Ids are UUIDs and carry no order of their own, which
            # is exactly why they are the right tiebreaker here: stable, and
            # not pretending to be chronological.
            "ORDER BY f.importance DESC, f.id ASC LIMIT ?",
            params,
        )

        from paa.storage.relational.database import from_iso

        elements: list[ContextElement] = []
        for row in rows:
            try:
                confidence = effective_confidence(
                    row["initial_confidence"],
                    from_iso(row["last_queried_at"]),
                    row["memory_domain"],
                )
            except KeyError:
                confidence = row["initial_confidence"]
            elements.append(
                ContextElement(
                    id=as_text(row["id"]),
                    content=f"{row['canonical_name']} {row['predicate']} {row['object_value']}",
                    relevance=1.0,  # matched literally against a search term
                    confidence=confidence,
                    importance=row["importance"],
                    slot=row["predicate"],
                    memory_domain=row["memory_domain"],
                )
            )
        return elements

    async def _semantic(
        self, goal: str, *, limit: int = 30, now: datetime | None = None
    ) -> list[ContextElement]:
        if self._vectors is None or self._embedder is None:
            return []
        try:
            vector = (await self._embedder.embed([goal]))[0]
            hits = await self._vectors.search("active_facts", vector, limit=limit)
        except Exception as exc:
            log.warning("context.vector_search_failed", error=redact(str(exc)))
            return []

        # A non-finite score is dropped here, at the search boundary. The
        # clamp below maps NaN to 1.0 (comparisons with NaN are False, so
        # ``min``/``max`` keep the bound) — promoting garbage to a
        # top-relevance element — and the vector-store contract permits
        # anything in [-1, 1] while ``relevance`` is bounded to [0, 1], so
        # the offending hit is discarded rather than clamped or crashed on.
        hits = [h for h in hits if math.isfinite(float(h.score))]

        if not hits:
            return []

        # PLAN:integration-fix:P002 (D13: derive at query, never store). The Qdrant
        # payload `confidence` is an enqueue-time provenance snapshot only (written
        # in VectorEmbeddingSink.enqueue): hydrated hits derived; degraded hits
        # payload-snapshot by design. It freezes the decayed value at ingest, and
        # every touch advances `last_queried_at`, so trusting it ranks paraphrase
        # recall by a stale snapshot. Batch-hydrate the hit fact ids in ONE query and
        # derive each confidence with live `last_queried_at` via `effective_confidence`,
        # exactly like `_hot_facts` and `_to_fact`. Hydrated `importance`/`memory_domain`
        # likewise win over payload values so the 0.8/0.5 reader defaults never resurrect
        # as ranking truth for hydrated hits. If hydration fails (or db is absent),
        # payload snapshots provide a degraded fallback. But if a successful query
        # finds no live row, the fact was deleted or superseded: drop the stale point
        # instead of resurrecting it. Unknown `memory_domain` follows `_to_fact`:
        # stored passthrough + `memory.fact_unknown_domain` warning, never crash.
        hydrated: dict[str, Any] = {}
        hydration_succeeded = False
        if self._db is not None:
            try:
                ids = list(dict.fromkeys(str(hit.id) for hit in hits))
                placeholders = ",".join("?" for _ in ids)
                rows = await self._db.fetch_all(
                    "SELECT id, initial_confidence, last_queried_at, memory_domain, importance "
                    f"FROM hot_serving_active_facts WHERE id IN ({placeholders}) "
                    "AND superseded_by IS NULL",
                    ids,
                )
                hydrated = {str(row["id"]): row for row in rows}
                hydration_succeeded = True
            except Exception as exc:
                log.warning("context.hydration_failed", error=redact(str(exc)))
                hydrated = {}

        from paa.storage.relational.database import from_iso

        elements: list[ContextElement] = []
        for hit in hits:
            row = hydrated.get(str(hit.id))
            if row is None and hydration_succeeded:
                # A completed relational read is authoritative. Missing ids
                # and superseded rows are stale vector projections, not a
                # reason to trust an enqueue-time snapshot.
                log.info("context.stale_vector_hit_dropped", fact_id=str(hit.id))
                continue
            if row is not None:
                try:
                    initial = float(row["initial_confidence"])
                    domain = str(row["memory_domain"])
                    try:
                        confidence = effective_confidence(
                            initial,
                            from_iso(row["last_queried_at"]),
                            domain,
                            now=now,
                        )
                    except KeyError:
                        log.warning(
                            "memory.fact_unknown_domain", fact_id=str(hit.id), domain=domain
                        )
                        confidence = initial
                    importance = float(row["importance"])
                    memory_domain = domain
                except (ValueError, TypeError) as exc:
                    # A corrupt live row must not empty the tier: fall back to
                    # the payload snapshot for this hit only, and keep serving
                    # the remaining healthy hits.
                    log.warning(
                        "context.hydration_failed",
                        fact_id=str(hit.id),
                        error=redact(str(exc)),
                    )
                    confidence = _payload_unit_interval(hit.payload, "confidence", 0.8)
                    importance = _payload_unit_interval(hit.payload, "importance", 0.5)
                    memory_domain = str(hit.payload.get("memory_domain", "semantic"))
            else:
                confidence = _payload_unit_interval(hit.payload, "confidence", 0.8)
                importance = _payload_unit_interval(hit.payload, "importance", 0.5)
                memory_domain = str(hit.payload.get("memory_domain", "semantic"))
            elements.append(
                ContextElement(
                    id=str(hit.id),
                    content=str(hit.payload.get("object_value", "")),
                    # The vector-store contract says ``score`` is a cosine in
                    # [-1, 1] and the search runs with no score threshold, so
                    # a negative (anti-correlated) hit is a real input here —
                    # but ``relevance`` is bounded to [0, 1]. Clamping keeps
                    # one contractually-possible value from raising a
                    # ValidationError out of the tier and failing the whole
                    # packet build; every other failure mode in this method
                    # degrades retrieval quality rather than dying.
                    relevance=max(0.0, min(1.0, float(hit.score))),
                    confidence=confidence,
                    importance=importance,
                    slot=hit.payload.get("predicate"),
                    memory_domain=memory_domain,
                )
            )
        return elements

    async def _entity_ids(self, fact_ids: list[str]) -> list[str]:
        """Translate hot-fact ids into the entity ids the graph is keyed on.

        A hot element's ``id`` is the *fact's* id (``hot_serving_active_facts.id``),
        because that is what deduplication and :func:`~paa.memory.touch.touch_recalled`
        need. Graph nodes are a different namespace entirely —
        ``hot_serving_entity_index.id`` — so feeding fact ids to
        :meth:`_graph_neighbours` traverses from nodes that do not exist and
        the graph tier silently contributes nothing, however many edges the
        store holds. The translation happens here, at the planner/graph
        boundary, in one indexed lookup; a fact with no live row (superseded
        between retrieval and traversal) drops out rather than being guessed
        at, and the input order is preserved so the traversal budget still
        follows the hot tier's importance ordering.
        """
        if self._db is None or not fact_ids:
            return []

        ordered = list(dict.fromkeys(fact_ids))
        placeholders = ",".join("?" for _ in ordered)
        rows = await self._db.fetch_all(
            "SELECT id, entity_id FROM hot_serving_active_facts "
            f"WHERE id IN ({placeholders}) AND superseded_by IS NULL",
            ordered,
        )
        found = {as_text(row["id"]): as_text(row["entity_id"]) for row in rows}
        return [entity_id for fact_id in ordered if (entity_id := found.get(fact_id))]

    async def _graph_neighbours(
        self, entity_ids: list[str], ctx: AgentContext
    ) -> list[ContextElement]:
        """Traverse provenance, bounded by the modality's hop budget.

        ``graph_hops`` is 0 for SIMPLE, so this returns immediately there —
        the traversal is skipped, not merely truncated.
        """
        hops = ctx.profile.graph_hops
        if self._graph is None or hops <= 0 or not entity_ids:
            return []

        elements: list[ContextElement] = []
        try:
            for entity_id in entity_ids[:5]:
                for path in await self._graph.traverse(entity_id, max_hops=hops):
                    elements.append(
                        ContextElement(
                            id=f"graph:{entity_id}:{len(elements)}",
                            content=str(path),
                            relevance=0.8,
                            confidence=0.9,
                            importance=0.4,
                            memory_domain="relationship",
                        )
                    )
        except Exception as exc:
            log.warning("context.graph_traversal_failed", error=redact(str(exc)))
        return elements


class PlannerContextBuilder(_BaseContextBuilder):
    """Strategic context for the planner. RFC §2.1 agent 2."""

    role = AgentRole.CONTEXT_BUILDER_PLANNER

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        goal = message.payload.get("goal", "")
        declared = list(message.payload.get("required_slots", []))
        terms, slots = await self._expand(goal, declared)

        hot = await self._hot_facts(terms)
        semantic = await self._semantic(goal)
        # The hot tier's elements carry *fact* ids; the graph is keyed on
        # *entity* ids. Translating at this boundary is what makes the
        # traversal able to start anywhere at all — a fact id names no graph
        # node on either backend, so the graph tier was silently empty
        # before the translation existed.
        graph = await self._graph_neighbours(
            await self._entity_ids([e.id for e in hot[:5]]), ctx
        )

        packet = self._gatherer.compile(
            hot_facts=hot,
            semantic_matches=[*semantic, *graph],
            required_slots=slots,
            token_ceiling=min(ctx.profile.token_ceiling or 1500, 1500),
        )

        log.debug(
            "context.planner_packet",
            correlation_id=str(ctx.correlation_id),
            density=packet.density,
            tokens=packet.allocated_tokens,
            routing=packet.routing_directive,
        )
        # Touch only the delivered set. The gatherer drops low-confidence,
        # low-relevance and over-budget candidates; touching those would reset
        # the idle clock for facts the model never read (REV R-W2-001).
        # Graph elements carry synthetic ids (graph:...) that match no fact
        # row, so they are excluded explicitly.
        delivered = [e.id for e in packet.elements if not e.id.startswith("graph:")]
        await touch_recalled(self._db, delivered)
        return AgentResult.success(
            packet.model_dump(mode="json"),
            tokens_consumed=packet.allocated_tokens,
            confidence=packet.density,
        )


class WorkerContextBuilder(_BaseContextBuilder):
    """Execution context for a sandbox worker. RFC §2.1 agent 5.

    Two hard rules beyond the planner builder:

    1. **No narrative.** Every element from a narrative domain is dropped, so
       strategy and identity never enter a sandbox.
    2. **No holes.** A missing required primitive halts with
       ``hydration_required`` rather than dispatching a worker that will fail
       on a blank API host halfway through a mutation.

    **Wiring status.** The runtime constructs and registers this builder
    (``context_builder_worker``), but the built-in pipeline's execute stage
    does not dispatch a worker-context stage yet — nothing in the wired
    runtime sends it a message (a delegation can still address it by name).
    The two rules above are enforced when the builder *runs*; until the
    execute stage is wired to request a worker packet before dispatch, the
    boundary is available rather than exercised, and must not be read as a
    runtime-enforced guarantee.
    """

    role = AgentRole.CONTEXT_BUILDER_WORKER

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        step = message.payload.get("step", {})
        required: list[str] = list(step.get("requires", []))
        goal = str(step.get("action", ""))

        terms, _ = await self._expand(goal, required)
        hot = await self._hot_facts(terms)

        # One authoritative set at the boundary: the policy-side narrative
        # domains unioned with the gatherer's own worker-exclusion list, so
        # the pre-filter and the post-compile leak backstop below enforce
        # the same union and the two blocklists cannot drift apart.
        blocked = narrative_domains() | NARRATIVE_MEMORY_DOMAINS
        hot = [e for e in hot if e.memory_domain not in blocked]

        packet = self._gatherer.compile_worker_packet(
            hot_facts=hot,
            semantic_matches=[],
            required_slots=required,
            token_ceiling=min(ctx.profile.token_ceiling or 1000, 1000),
        )

        if packet.vacant_slots:
            log.info(
                "context.worker_hydration_required",
                correlation_id=str(ctx.correlation_id),
                vacant=list(packet.vacant_slots),
            )
            return AgentResult.failure(
                f"missing required primitives: {list(packet.vacant_slots)}",
                telemetry={
                    "hydration_required": True,
                    "vacant_slots": list(packet.vacant_slots),
                },
            )

        leaked = sorted({e.memory_domain for e in packet.elements if e.memory_domain in blocked})
        if leaked:
            # An explicit raise, not an ``assert``. ``python -O`` strips
            # asserts, and under -O this check would vanish along with the
            # guarantee it makes — the planner/worker split is a *security*
            # boundary (see this module's docstring), and a boundary that
            # disappears when the interpreter is optimised away is not a
            # boundary. The domains are named so the ledger says what leaked
            # rather than only that something did.
            raise ValueError(f"narrative memory leaked into a worker packet: {', '.join(leaked)}")
        # Touch only the delivered packet (see planner handle, R-W2-001).
        delivered = [e.id for e in packet.elements if not e.id.startswith("graph:")]
        await touch_recalled(self._db, delivered)
        return AgentResult.success(
            packet.model_dump(mode="json"),
            tokens_consumed=packet.allocated_tokens,
            confidence=packet.density,
        )
