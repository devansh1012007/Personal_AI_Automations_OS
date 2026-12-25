"""The planner context builder's hot tier: what a search term is allowed to match.

``_hot_facts`` is the one place where a *word* meets a SQL ``LIKE`` pattern,
and a ``LIKE`` pattern is the one place where a value silently changes the
meaning of a query: ``%`` matches any run of characters and ``_`` matches any
one of them. A term that happens to contain one of them is a word, not a
pattern, and a search that compiles it as a pattern answers a different
question from the one that was asked.

The consequence here is worse than a noisy search. A retrieved fact becomes a
:class:`~paa.context.gatherer.ContextElement` with ``relevance=1.0`` and
``slot=`` the fact's *predicate*, and the gatherer resolves a required slot
from that predicate. A fact nobody asked for can therefore *resolve* a
required slot, which inflates the context density and silently retires the
vacancy that would have sent the task to a human. The hot tier is not
relevance-filtered — the relevance floor applies to the semantic tier only —
so nothing downstream removes a fact that should never have been retrieved.

Every test here runs against the real SQLite schema and lets the engine decide
what a pattern means. A test that asserted on a hand-written reading of what
``%`` means would be asserting this file's understanding of ``LIKE`` rather
than the database's, and the gap between the two is exactly the bug under
test.

Each test seeds a decoy — a row the old wildcard behaviour swept in — so a
regression cannot hide behind an assertion that only checks the happy path.

The file also covers the *worker* builder's half of the module, because the
one thing it must guarantee is the thing the planner builder does not: a
worker packet carries no narrative memory (RFC §2.2). That guarantee is a
security boundary rather than a size optimisation, so it is checked on the
compiled packet — the artefact the worker would actually receive — instead of
on the filter that fed it.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

import pytest

from paa.agents.base import AgentContext, AgentMessage, MessageType
from paa.agents.context_agents import (
    PlannerContextBuilder,
    WorkerContextBuilder,
    _KeywordExpander,
)
from paa.config import ContextSettings
from paa.context.gatherer import BoundedContextGatherer, ContextElement, ContextPacket
from paa.core.types import ComplexityModality, PermissionMode
from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database


@pytest.fixture(autouse=True)
def _pinned_context_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the gatherer's tuning to the documented defaults for every test.

    The builders construct ``BoundedContextGatherer()`` with no explicit
    settings, so the real gatherer resolves its floors from ambient config
    (``PAA_CONTEXT__*`` env / a repo-root ``.env``) at construction — while
    every literal these tests assert encodes the *defaults* (the 0.70
    confidence floor, the 0.75 relevance floor, the 1000-token worker
    ceiling). Without this pin a developer's environment turns the suite
    red with no code change. Monkeypatching ``get_settings`` in the
    gatherer's own namespace pins every gatherer this module's tests
    construct, fixture-built or inline, regardless of the environment.
    """

    class _Defaults:
        context = ContextSettings()

    monkeypatch.setattr("paa.context.gatherer.get_settings", lambda: _Defaults())


@pytest.fixture
def repo(db: Database) -> FactRepository:
    return FactRepository(db)


@pytest.fixture
def builder(db: Database) -> PlannerContextBuilder:
    """A builder with nothing but the relational store.

    No model, no vector store, no graph store: the hot tier is a relational
    scan, so anything else here would be a dependency the test does not need.
    """
    return PlannerContextBuilder(db=db)


async def _seed(
    repo: FactRepository,
    entity_id: str,
    predicate: str,
    value: str,
    *,
    importance: float = 0.5,
) -> str:
    """Write one fact and return its id.

    ``importance`` is spelled out rather than left at the default so the
    ordering tests can put several facts on *exactly* the same value — a
    float, so "the same" has to mean the same bits, not merely "close".
    """
    fact_id: str = await repo.add_fact(
        entity_id, predicate, value, confidence=0.9, importance=importance
    )
    return fact_id


async def _pin_ids(db: Database, renames: Sequence[tuple[str, str]]) -> None:
    """Rewrite fact ids so the expected order is known.

    The tiebreaker is documented as ``f.id ASC`` and ids are UUIDs, so a test
    that asserted "the result is in id order" against random ids would pass by
    luck about one time in six. Pinning them makes the assertion about the
    query rather than about the id generator, and pinning them *against* the
    insertion order is what makes the untiebroken ordering fail the test
    rather than pass it by chance.
    """
    for new_id, old_id in renames:
        await db.execute(
            "UPDATE hot_serving_active_facts SET id = ? WHERE id = ?", (new_id, old_id)
        )


class TestTheSearchIsLiteral:
    async def test_an_underscore_in_a_term_matches_that_text_and_not_a_wildcard(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "foo_bar")
        await _seed(repo, entity_id, "is", "fooXbar")

        elements = await builder._hot_facts(["foo_bar"])

        assert [element.content for element in elements] == ["Widget is foo_bar"]

    async def test_a_percent_in_a_term_matches_only_the_fact_that_contains_one(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "100% complete")
        await _seed(repo, entity_id, "is", "quarterly report")

        elements = await builder._hot_facts(["%"])

        assert [element.content for element in elements] == ["Widget is 100% complete"]

    async def test_a_nul_byte_does_not_widen_the_search_to_every_fact(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "widget")
        await _seed(repo, entity_id, "is", "unrelated")
        await _seed(repo, entity_id, "is", "gadget")

        elements = await builder._hot_facts(["\x00widget"])

        assert [element.content for element in elements] == ["Widget is widget"]

    async def test_a_term_that_matches_nothing_returns_no_elements(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "noXsuch_fact")

        elements = await builder._hot_facts(["no_such_fact"])

        assert elements == []

    async def test_a_term_with_nothing_to_search_for_is_skipped_and_the_rest_still_match(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        """One unusable term among usable ones must not break the query.

        A term that was nothing but NUL bytes has no pattern to build, so it
        is skipped — and the SQL is built from the terms that *survived*, not
        from the terms that were offered. Building the clause list from the
        offered terms instead would leave the statement with more
        placeholders than parameters, and every call would fail with a
        binding error rather than with a wrong answer.
        """
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "foo_bar")

        elements = await builder._hot_facts(["foo_bar", "\x00"])

        assert [element.content for element in elements] == ["Widget is foo_bar"]

    async def test_terms_that_are_all_unsearchable_retrieve_nothing(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "foo_bar")

        elements = await builder._hot_facts(["\x00", "\x00\x00"])

        assert elements == []

    async def test_the_elements_carry_the_fact_as_a_triple_and_its_predicate_as_the_slot(
        self, builder: PlannerContextBuilder, repo: FactRepository
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "foo_bar")
        await _seed(repo, entity_id, "was", "fooXbar")

        elements = await builder._hot_facts(["foo_bar"])

        assert len(elements) == 1
        element = elements[0]
        assert isinstance(element, ContextElement)
        assert element.content == "Widget is foo_bar"
        assert element.slot == "is"


class TestTheOrderingIsReproducible:
    async def test_facts_sharing_an_importance_come_back_in_the_same_order_every_time(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        ids = [await _seed(repo, entity_id, "is", f"shared-{index}") for index in range(3)]
        await _pin_ids(db, [("id-c", ids[0]), ("id-b", ids[1]), ("id-a", ids[2])])

        first = await builder._hot_facts(["shared"])
        second = await builder._hot_facts(["shared"])

        assert [element.id for element in first] == ["id-a", "id-b", "id-c"]
        assert [element.id for element in second] == [element.id for element in first]

    async def test_the_limit_cut_takes_the_most_important_facts_and_breaks_ties_by_id(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        important = await _seed(repo, entity_id, "is", "shared-z", importance=0.9)
        ids = [await _seed(repo, entity_id, "is", f"shared-{index}") for index in range(3)]
        await _pin_ids(
            db,
            [("id-z", important), ("id-c", ids[0]), ("id-b", ids[1]), ("id-a", ids[2])],
        )

        first = await builder._hot_facts(["shared"], limit=2)
        second = await builder._hot_facts(["shared"], limit=2)

        assert [element.id for element in first] == ["id-z", "id-a"]
        assert [element.id for element in second] == [element.id for element in first]


class _LeakyGatherer(BoundedContextGatherer):
    """A gatherer that lets a narrative element into the worker packet.

    The real gatherer drops every narrative domain before ranking, so this
    cannot happen on the happy path — which is exactly why the builder needs
    a check of its own. The check is the last line of defence, and a last
    line of defence that is never exercised is one that has never been
    tested.
    """

    def compile_worker_packet(
        self,
        hot_facts: Iterable[ContextElement],
        semantic_matches: Iterable[ContextElement],
        required_slots: Sequence[str],
        *,
        token_ceiling: int | None = None,
    ) -> ContextPacket:
        return ContextPacket(
            elements=(
                # A legitimate fact first, and the leaked one second: a check
                # that only looked at the head of the packet would pass this
                # by, and the whole point is that *every* element is checked.
                ContextElement(
                    id="factual-1",
                    content="the report lives at reports/q3.md",
                    memory_domain="operational",
                ),
                ContextElement(
                    id="narrative-1",
                    content="what the user said about the plan last Tuesday",
                    memory_domain="narrative",
                ),
            ),
            density=1.0,
            allocated_tokens=16,
            routing_directive="PROCEED_TO_PLANNER",
            pollution_ratio=0.0,
            utility_score=0.5,
            entropy=0.0,
            token_ceiling=1000,
        )


def _worker_msg() -> AgentMessage:
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="planner",
        recipient="context_builder_worker",
        intent=MessageType.CONTEXT_REQUEST,
        payload={"step": {"action": "write the report"}},
    )


def _worker_ctx() -> AgentContext:
    return AgentContext(
        correlation_id=uuid.uuid4(),
        modality=ComplexityModality.STANDARD,
        permission_mode=PermissionMode.AUTO,
    )


class TestTheWorkerPacketCarriesNoNarrative:
    """RFC §2.2's planner/worker split is a security boundary, not a size
    optimisation: the worker runs semi-trusted code, and the planner's
    long-horizon thinking must never reach it.

    The builder therefore checks the *compiled packet* — the artefact the
    worker would actually receive — rather than trusting the filter that fed
    it, and it refuses rather than shipping a packet that carries narrative.
    """

    async def test_a_packet_carrying_narrative_memory_is_refused(self) -> None:
        """The packet never reaches the worker: the task fails instead."""
        builder = WorkerContextBuilder(gatherer=_LeakyGatherer())

        result = await builder.run(_worker_msg(), _worker_ctx())

        assert not result.ok
        assert "narrative memory leaked" in str(result.error)

    async def test_the_refusal_is_an_explicit_raise_not_an_assert(self) -> None:
        """``python -O`` strips asserts, so the type of the refusal is part of
        the contract.

        An ``assert``-based check disappears when the interpreter is
        optimised, and with it the only guarantee that keeps narrative out of
        a sandbox. A raised ``ValueError`` is enforced either way, so the
        exception *type* is not a detail: it is what makes the check survive
        ``-O``.
        """
        builder = WorkerContextBuilder(gatherer=_LeakyGatherer())

        with pytest.raises(ValueError, match="narrative memory leaked"):
            await builder.handle(_worker_msg(), _worker_ctx())

    async def test_a_clean_worker_packet_is_delivered(self) -> None:
        """The refusal must not be the only thing the builder does.

        A check that refused everything would satisfy both tests above, so
        the ordinary path is pinned too: a packet with no narrative in it is
        compiled, returned, and reported with its token accounting.
        """
        builder = WorkerContextBuilder()

        result = await builder.run(_worker_msg(), _worker_ctx())

        assert result.ok
        assert result.value is not None
        assert "elements" in result.value


class _CeilingCapturingGatherer(BoundedContextGatherer):
    """Records the ceiling the builder hands ``compile_worker_packet``.

    The gatherer honours an explicitly-passed ceiling, so the builder's own
    ``min(..., 1000)`` is the load-bearing half of the worker ceiling: without
    it a non-SIMPLE run (whose modality profile ceiling exceeds the worker's)
    would ask the gatherer for a packet the documented worker ceiling forbids.
    """

    def __init__(self) -> None:
        super().__init__()
        self.requested_ceiling: int | None = None

    def compile_worker_packet(
        self,
        hot_facts: Iterable[ContextElement],
        semantic_matches: Iterable[ContextElement],
        required_slots: Sequence[str],
        *,
        token_ceiling: int | None = None,
    ) -> ContextPacket:
        self.requested_ceiling = token_ceiling
        return super().compile_worker_packet(
            hot_facts, semantic_matches, required_slots, token_ceiling=token_ceiling
        )


class TestTheWorkerBuilderAsksForTheWorkerCeiling:
    """The documented 1000-token worker ceiling holds for every modality.

    The builder resolves the ceiling from the *modality profile* first —
    whose ``token_ceiling`` is the planner's — and caps it at the worker's
    1000 before the gatherer ever sees it. A COMPLEX context (profile ceiling
    4096) is the witness: the request that reaches the gatherer must be 1000,
    not 4096.
    """

    async def test_a_non_simple_modality_still_asks_for_the_worker_ceiling(self) -> None:
        gatherer = _CeilingCapturingGatherer()
        builder = WorkerContextBuilder(gatherer=gatherer)
        ctx = AgentContext(
            correlation_id=uuid.uuid4(),
            modality=ComplexityModality.COMPLEX,
            permission_mode=PermissionMode.AUTO,
        )

        result = await builder.run(_worker_msg(), ctx)

        assert result.ok
        assert gatherer.requested_ceiling == 1000


def _planner_msg(goal: str, required_slots: Sequence[str] | None = None) -> AgentMessage:
    payload: dict[str, Any] = {"goal": goal}
    if required_slots is not None:
        # A declared-slot list is the caller's own honesty contract
        # (ADR-0034); tests pass it to exercise the gate's other input.
        payload["required_slots"] = list(required_slots)
    return AgentMessage(
        task_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        sender="orchestrator",
        recipient="context_builder_planner",
        intent=MessageType.CONTEXT_REQUEST,
        payload=payload,
    )


async def _use_row(db: Database, fact_id: str) -> Any:
    row = await db.fetch_one(
        "SELECT use_count, last_queried_at FROM hot_serving_active_facts WHERE id = ?",
        (fact_id,),
    )
    assert row is not None
    return row


async def _age_fact(db: Database, fact_id: str) -> str:
    """Pin a fact's idle clock 60 days in the past; return the old stamp."""
    from datetime import UTC, datetime, timedelta

    old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    await db.execute(
        "UPDATE hot_serving_active_facts SET last_queried_at = ? WHERE id = ?",
        (old, fact_id),
    )
    return old


class TestTouchOnRecall:
    """C03/T04: a recall that returns facts advances their retention clocks.

    Reversal: removing the touch calls from the builder's handle() methods
    leaves use_count at 0, so these fail without the fix.
    """

    async def test_planner_hot_recall_advances_use_count_and_last_queried(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "foo_bar")
        old = await _age_fact(db, fact_id)

        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        row = await _use_row(db, fact_id)
        assert row["use_count"] == 1
        assert row["last_queried_at"] > old

    async def test_planner_touch_makes_effective_confidence_reflect_use(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        from paa.memory.decay import effective_confidence
        from paa.storage.relational.database import from_iso

        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "foo_bar")
        old = await _age_fact(db, fact_id)

        stale_confidence = effective_confidence(0.9, from_iso(old), "semantic")
        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        row = await _use_row(db, fact_id)
        fresh_confidence = effective_confidence(0.9, from_iso(row["last_queried_at"]), "semantic")
        assert fresh_confidence > stale_confidence

    async def test_planner_semantic_recall_touches_the_hit_fact(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A fact returned by both tiers is touched once, not twice."""

        class _Hit:
            def __init__(self, hit_id: str) -> None:
                self.id = hit_id
                self.score = 0.9
                self.payload = {
                    "object_value": "foo_bar",
                    "confidence": 0.9,
                    "importance": 0.5,
                    "predicate": "is",
                    "memory_domain": "semantic",
                }

        class _FakeVectors:
            def __init__(self, hits: list[_Hit]) -> None:
                self._hits = hits

            async def search(self, collection: str, vector: Any, limit: int = 30) -> list[_Hit]:
                return self._hits[:limit]

        class _FakeEmbedder:
            async def embed(self, texts: list[str]) -> list[list[float]]:
                return [[0.1, 0.2, 0.3] for _ in texts]

        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "foo_bar")
        builder = PlannerContextBuilder(
            db=db,
            vector_store=_FakeVectors([_Hit(fact_id)]),
            embedder=_FakeEmbedder(),
        )

        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        row = await _use_row(db, fact_id)
        assert row["use_count"] == 1

    async def test_worker_touches_only_the_facts_it_delivers(
        self, repo: FactRepository, db: Database
    ) -> None:
        """Narrative facts the worker filters out keep their clocks (no leak)."""
        entity_id = await repo.upsert_entity("concept", "Widget")
        operational_id = await repo.add_fact(
            entity_id, "status", "the report is ready", domain="operational"
        )
        narrative_id = await repo.add_fact(
            entity_id, "status", "the report story", domain="narrative"
        )

        result = await WorkerContextBuilder(db=db).handle(_worker_msg(), _worker_ctx())

        assert result.ok
        operational = await _use_row(db, operational_id)
        narrative = await _use_row(db, narrative_id)
        assert operational["use_count"] == 1
        assert narrative["use_count"] == 0

    async def test_empty_recall_touches_nothing(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "foo_bar")

        result = await builder.handle(_planner_msg("zzzqqq"), _worker_ctx())

        assert result.ok
        row = await _use_row(db, fact_id)
        assert row["use_count"] == 0

    async def test_touch_failure_does_not_fail_the_recall(
        self, builder: PlannerContextBuilder, repo: FactRepository, monkeypatch: Any
    ) -> None:
        from paa.memory.decay import DecaySweeper

        async def _boom(self: Any, ids: Any, **kw: Any) -> None:
            raise RuntimeError("db locked")

        monkeypatch.setattr(DecaySweeper, "touch_many", _boom)
        entity_id = await repo.upsert_entity("concept", "Widget")
        await _seed(repo, entity_id, "is", "foo_bar")

        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        assert result.value is not None

    async def test_dropped_low_confidence_fact_is_not_touched(
        self, builder: PlannerContextBuilder, repo: FactRepository, db: Database
    ) -> None:
        """R-W2-001: a fact the gatherer drops below the confidence floor stays 0.

        Both facts match the same hot term; the 0.9 fact is delivered and
        advances, the 0.5 fact is below the 0.70 floor and must not be
        touched. Reversal: touching the pre-pack candidate superset gives
        the dropped fact use_count == 1.
        """
        entity_id = await repo.upsert_entity("concept", "Widget")
        kept_id = await repo.add_fact(entity_id, "is", "foo_bar kept", confidence=0.9)
        dropped_id = await repo.add_fact(entity_id, "is", "foo_bar dropped", confidence=0.5)

        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        assert (await _use_row(db, kept_id))["use_count"] == 1
        assert (await _use_row(db, dropped_id))["use_count"] == 0

    async def test_low_relevance_semantic_hit_is_not_touched(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A semantic hit below the relevance floor is delivered nowhere, so it
        keeps use_count == 0 (R-W2-001 semantic axis).
        """
        from paa.agents.context_agents import PlannerContextBuilder as _Planner

        class _Hit:
            def __init__(self, hit_id: str, score: float) -> None:
                self.id = hit_id
                self.score = score
                self.payload = {
                    "object_value": "foo_bar",
                    "confidence": 0.9,
                    "importance": 0.5,
                    "predicate": "is",
                    "memory_domain": "semantic",
                }

        class _FakeVectors:
            def __init__(self, hits: list[_Hit]) -> None:
                self._hits = hits

            async def search(self, collection: str, vector: Any, limit: int = 30) -> list[_Hit]:
                return self._hits[:limit]

        class _FakeEmbedder:
            async def embed(self, texts: list[str]) -> list[list[float]]:
                return [[0.1, 0.2, 0.3] for _ in texts]

        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "zzz_unrelated")
        # Score 0.5 < 0.75 relevance floor: the gatherer must drop it.
        builder = _Planner(
            db=db,
            vector_store=_FakeVectors([_Hit(fact_id, 0.5)]),
            embedder=_FakeEmbedder(),
        )

        result = await builder.handle(_planner_msg("zzzqqq"), _worker_ctx())

        assert result.ok
        assert (await _use_row(db, fact_id))["use_count"] == 0

    async def test_worker_hydration_failure_touches_nothing(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A worker recall that fails with hydration_required touches nothing."""
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await repo.add_fact(
            entity_id, "status", "the report is ready", domain="operational"
        )
        msg = AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=uuid.uuid4(),
            sender="planner",
            recipient="context_builder_worker",
            intent=MessageType.CONTEXT_REQUEST,
            payload={
                "step": {"action": "write the report", "requires": ["no-such-primitive"]}
            },
        )

        result = await WorkerContextBuilder(db=db).handle(msg, _worker_ctx())

        assert not result.ok
        assert (await _use_row(db, fact_id))["use_count"] == 0

    async def test_worker_leak_raise_touches_nothing(
        self, repo: FactRepository, db: Database
    ) -> None:
        """A worker packet that triggers the narrative-leak raise touches nothing."""
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await repo.add_fact(
            entity_id, "status", "the report is ready", domain="operational"
        )

        class _LeakyWithRealId(BoundedContextGatherer):
            def compile_worker_packet(
                self,
                hot_facts: Iterable[ContextElement],
                semantic_matches: Iterable[ContextElement],
                required_slots: Sequence[str],
                *,
                token_ceiling: int | None = None,
            ) -> ContextPacket:
                return ContextPacket(
                    elements=(
                        ContextElement(
                            id=fact_id,
                            content="the report lives at reports/q3.md",
                            memory_domain="operational",
                        ),
                        ContextElement(
                            id="narrative-1",
                            content="narrative leak",
                            memory_domain="narrative",
                        ),
                    ),
                    density=1.0,
                    allocated_tokens=16,
                    routing_directive="PROCEED_TO_PLANNER",
                    pollution_ratio=0.0,
                    utility_score=0.5,
                    entropy=0.0,
                    token_ceiling=1000,
                )

        builder = WorkerContextBuilder(db=db, gatherer=_LeakyWithRealId())
        with pytest.raises(ValueError, match="narrative memory leaked"):
            await builder.handle(_worker_msg(), _worker_ctx())
        assert (await _use_row(db, fact_id))["use_count"] == 0

    async def test_touch_batched_one_call_per_recall(
        self, repo: FactRepository, db: Database, monkeypatch: Any
    ) -> None:
        """One planner recall issues exactly one touch_many with deduped ids."""
        from paa.memory.decay import DecaySweeper

        calls: list[list[str]] = []
        real_touch = DecaySweeper.touch_many

        async def _counting(
            self: Any, ids: Any, **kw: Any
        ) -> None:
            calls.append(list(ids))
            await real_touch(self, ids, **kw)

        monkeypatch.setattr(DecaySweeper, "touch_many", _counting)
        entity_id = await repo.upsert_entity("concept", "Widget")
        ids = [await _seed(repo, entity_id, "is", f"foo_bar {i}") for i in range(3)]
        builder = PlannerContextBuilder(db=db)

        result = await builder.handle(_planner_msg("widget foo_bar"), _worker_ctx())

        assert result.ok
        assert len(calls) == 1
        assert sorted(calls[0]) == sorted(ids)
        for fact_id in ids:
            assert (await _use_row(db, fact_id))["use_count"] == 1


class TestTheGraphTierTraversesEntities:
    """The planner's graph tier must start from *entity* ids, not fact ids.

    A hot element's ``id`` is the fact's id, because deduplication and
    ``touch_recalled`` need it. Graph nodes live in a different id namespace
    entirely — ``hot_serving_entity_index.id`` — so a planner that feeds
    hot-fact ids to the traversal asks the graph to start from nodes that do
    not exist. Both backends answer that question the same way: no paths,
    silently. The graph tier then contributes nothing to any planner packet,
    no matter how many edges the store holds.

    The contract test here is the one the audit asked for: seed an edge
    anchored at a hot fact's *entity* and assert graph-derived elements
    appear in the planner packet. Under the id-namespace bug it fails
    immediately — the edge exists, the fact is hot, and the packet still
    carries no graph element.
    """

    async def test_an_edge_at_a_hot_fact_s_entity_reaches_the_planner_packet(
        self, repo: FactRepository, db: Database
    ) -> None:
        from paa.storage.graph.base import GraphEdge
        from paa.storage.graph.sqlite_backend import SqliteGraphStore

        graph = SqliteGraphStore(db)
        widget = await repo.upsert_entity("concept", "Widget")
        gadget = await repo.upsert_entity("concept", "Gadget")
        await _seed(repo, widget, "is", "widget calibration data")
        await graph.upsert_edge(
            GraphEdge(from_entity_id=widget, to_entity_id=gadget, rel_type="DEPENDS_ON")
        )

        builder = PlannerContextBuilder(db=db, graph_store=graph)

        result = await builder.handle(_planner_msg("widget calibration data"), _worker_ctx())

        assert result.ok, result
        packet = result.value or {}
        graph_elements = [
            element for element in packet.get("elements", []) if element["id"].startswith("graph:")
        ]
        assert graph_elements, (
            "the graph tier contributed nothing: an edge anchored at a hot "
            "fact's entity produced no planner-packet element"
        )


class _FakeVectors:
    """A vector store serving a fixed hit list, whatever the query."""

    def __init__(self, hits: list[Any]) -> None:
        self._hits = hits

    async def search(self, collection: str, vector: Any, limit: int = 30) -> list[Any]:
        return self._hits[:limit]


class _FakeEmbedder:
    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


class _Hit:
    def __init__(self, hit_id: str, score: float) -> None:
        self.id = hit_id
        self.score = score
        self.payload = {
            "object_value": "widget calibration data",
            "confidence": 0.9,
            "importance": 0.5,
            "predicate": "is",
            "memory_domain": "semantic",
        }


class TestTheSemanticTierSurvivesANegativeCosine:
    """A negative-cosine hit must not abort the whole context build.

    The vector-store contract says ``score`` is a cosine in [-1, 1], and the
    semantic search runs with no score threshold — so an anti-correlated
    embedding is a contractually possible hit. ``ContextElement.relevance``
    is bounded to [0, 1], so feeding the raw score through raised a
    ValidationError *outside* both of the method's try/except blocks and
    failed the whole packet build — the only failure mode in the method that
    died instead of degrading.
    """

    async def test_a_negative_score_is_clamped_into_relevance_s_domain(
        self, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "widget calibration data")
        builder = PlannerContextBuilder(
            db=db,
            vector_store=_FakeVectors([_Hit(fact_id, score=-0.4)]),
            embedder=_FakeEmbedder(),
        )

        elements = await builder._semantic("widget calibration data")

        assert [element.relevance for element in elements] == [0.0]

    async def test_a_negative_score_hit_does_not_fail_the_packet_build(
        self, repo: FactRepository, db: Database
    ) -> None:
        """The handle-level consequence: the planner context build succeeds
        (possibly without the anti-correlated element), it does not raise."""
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "widget calibration data")
        builder = PlannerContextBuilder(
            db=db,
            vector_store=_FakeVectors([_Hit(fact_id, score=-0.4)]),
            embedder=_FakeEmbedder(),
        )

        result = await builder.handle(_planner_msg("widget calibration data"), _worker_ctx())

        assert result.ok, result

    async def test_a_positive_score_hit_keeps_its_relevance(
        self, repo: FactRepository, db: Database
    ) -> None:
        entity_id = await repo.upsert_entity("concept", "Widget")
        fact_id = await _seed(repo, entity_id, "is", "widget calibration data")
        builder = PlannerContextBuilder(
            db=db,
            vector_store=_FakeVectors([_Hit(fact_id, score=0.87)]),
            embedder=_FakeEmbedder(),
        )

        elements = await builder._semantic("widget calibration data")

        assert [element.relevance for element in elements] == [0.87]

    async def test_negative_or_nan_semantic_hit_does_not_crash_the_recall(
        self, repo: FactRepository, db: Database
    ) -> None:
        """The two contractually-possible out-of-domain scores, together.

        A -1.0 cosine clamps to 0.0 and survives the tier; a NaN — which the
        clamp silently maps to 1.0, promoting garbage to a top-relevance
        element — is dropped at the search boundary instead. The well-scored
        hit riding along with them is untouched and the whole recall
        survives, instead of a pydantic ValidationError (or a silently
        inflated relevance) killing the context build.
        """
        entity_id = await repo.upsert_entity("concept", "Widget")
        kept_id = await _seed(repo, entity_id, "is", "widget calibration data")
        nan_id = await _seed(repo, entity_id, "is", "a nan-scored payload")
        neg_id = await _seed(repo, entity_id, "is", "a negative-scored payload")
        builder = PlannerContextBuilder(
            db=db,
            vector_store=_FakeVectors(
                [
                    _Hit(nan_id, score=float("nan")),
                    _Hit(kept_id, score=0.9),
                    _Hit(neg_id, score=-1.0),
                ]
            ),
            embedder=_FakeEmbedder(),
        )

        elements = await builder._semantic("widget calibration data")

        by_id = {element.id: element for element in elements}
        assert nan_id not in by_id, "a non-finite score must be dropped, not clamped"
        assert by_id[neg_id].relevance == 0.0
        assert by_id[kept_id].relevance == 0.9

        result = await builder.handle(_planner_msg("widget calibration data"), _worker_ctx())
        assert result.ok, result


class TestTheWorkerBuilderWiringDisclosure:
    """The module docstring must not claim a boundary the pipeline never runs.

    ``WorkerContextBuilder`` is constructed and registered on every
    ``Runtime.build`` (``context_builder_worker``), but the built-in
    pipeline's ``StageAgents`` has no worker-context slot and
    ``_execute_steps`` dispatches the worker with only ``{"step", "index"}``
    — no runtime path builds or delivers a worker packet, so a worker
    receives no retrieved context at all. The class docstring has
    disclosed that since WS-M6; issue #82's defect was the *module*
    docstring (and five docs) still asserting the planner/worker split as
    a runtime-enforced boundary in the present tense. These tests fail if
    the disclosure is removed again — and, the reconciliation pattern of
    ``tests/sandbox/test_recursion.py``'s ``TestWiringDisclosure``, if the
    builder is ever wired into the pipeline without updating the
    disclosures to say so.
    """

    def test_the_module_docstring_discloses_the_unwired_state(self) -> None:
        import paa.agents.context_agents as context_agents

        doc = context_agents.__doc__ or ""
        # The enforcement claim is qualified to when the builder actually runs.
        assert "when it runs" in doc, "the module docstring must qualify the enforcement claim"
        # The wiring gap is stated in the module's own voice, not only the class's.
        assert "never dispatches" in doc, (
            "the module docstring must state the builder is never dispatched"
        )

    def test_the_module_docstring_no_longer_overclaims(self) -> None:
        import paa.agents.context_agents as context_agents

        doc = context_agents.__doc__ or ""
        # The pre-#82 sentence asserted an unqualified present-tense boundary.
        assert "enforces it by dropping" not in doc, (
            "the unqualified enforcement claim is back; qualify it with the wiring status"
        )

    def test_the_class_docstring_keeps_its_wiring_status(self) -> None:
        doc = WorkerContextBuilder.__doc__ or ""
        assert "Wiring status" in doc
        assert "context_builder_worker" in doc
        assert "available rather than exercised" in doc
        assert "runtime-enforced guarantee" in doc

    def test_no_stage_role_or_slot_reaches_the_worker_builder(self) -> None:
        from paa.core.types import AgentRole
        from paa.pipelines.builtin import _STAGE_ROLES, StageAgents

        assert AgentRole.CONTEXT_BUILDER_WORKER not in _STAGE_ROLES, (
            "a worker-context stage role landed; update the disclosures with it"
        )
        assert "worker_context_builder" not in StageAgents.__dataclass_fields__, (
            "StageAgents gained a worker-context slot; update the disclosures with it"
        )

    def test_the_builder_is_delegation_only_not_a_shipped_manifest_row(self) -> None:
        from paa.agents.manifest import shipped_registry

        # No shipped manifest row grants the builder dispatch vocabulary, so
        # nothing routes to it by role; it is reachable only by an explicit
        # delegation by name, which the orchestrator resolves to its
        # auto-minted read-only manifest.
        assert not any(
            "context_builder" in manifest_id for manifest_id in shipped_registry().ids()
        )


class TestAGoalThatNamesItsOwnArtifactsIsNotGated:
    """Issue #207's exact goals, at the level the gate actually decides.

    The runtime wires no AI expander — ``_KeywordExpander`` is the query
    expansion every task gets — and it promoted any goal token carrying
    ``.``, ``/`` or ``_`` to a *required memory slot*, while the tokenizer
    glued a sentence's final period onto its last word. A slot resolves only
    by predicate equality (a fact whose predicate column equals the slot
    string), and fact predicates are snake_case relation names, never
    filenames, so ``hello.txt`` and ``root.`` were permanent vacancies
    (audit F-08-09): density 0/2, and the gate parked the task on
    ``AWAITING_HUMAN_ATTESTATION`` — reporting the goal's own words as the
    missing context a human had to attest.

    Reversal: on the unfixed expander both goal tests fail with
    ``routing_directive == "HARD_STOP_ESCALATE_TO_USER"`` and the exact
    ``vacant_slots`` the issue reported (``["hello.txt", "root."]`` and
    ``["api-marker.txt", "root."]``). The declared-slot test passes both
    before and after the fix: only *inferred* file-like slots go; a slot the
    caller declares is ADR-0034's honest-declaration channel and still gates.
    """

    async def test_the_hello_txt_goal_reaches_the_planner(
        self, builder: PlannerContextBuilder
    ) -> None:
        """The issue's first goal, verbatim, on an empty store."""
        result = await builder.handle(
            _planner_msg(
                "Write a file named hello.txt containing the word hello "
                "in the workspace root."
            ),
            _worker_ctx(),
        )

        assert result.ok, result
        assert result.value is not None
        assert result.value["routing_directive"] == "PROCEED_TO_PLANNER"
        assert result.value["vacant_slots"] == []
        assert result.value["density"] == 1.0

    async def test_the_api_marker_txt_goal_reaches_the_planner(
        self, builder: PlannerContextBuilder
    ) -> None:
        """The issue's second goal, verbatim — same explicit, same result."""
        result = await builder.handle(
            _planner_msg(
                "Create a file named api-marker.txt containing exactly "
                "'api works' in the workspace root."
            ),
            _worker_ctx(),
        )

        assert result.ok, result
        assert result.value is not None
        assert result.value["routing_directive"] == "PROCEED_TO_PLANNER"
        assert result.value["vacant_slots"] == []
        assert result.value["density"] == 1.0

    async def test_declared_slots_still_gate_on_an_empty_store(
        self, builder: PlannerContextBuilder
    ) -> None:
        """A slot the *caller* declared keeps gating exactly as before.

        The fix removes only the *inferred* slots for file-like tokens; the
        declared channel is the one ADR-0034 describes ("callers declare
        slots honestly"), and this pins that the gate still fires — with
        the declared slot named in ``vacant_slots`` — when a caller asks
        memory for something the store cannot fill. The goal is chosen with
        no file-like or snake_case tokens so it is inert on both sides of
        the fix and the assertion is about the declared channel alone.
        """
        result = await builder.handle(
            _planner_msg("write the report", required_slots=["api_key"]),
            _worker_ctx(),
        )

        assert result.ok, result
        assert result.value is not None
        assert result.value["routing_directive"] == "HARD_STOP_ESCALATE_TO_USER"
        assert result.value["vacant_slots"] == ["api_key"]
        assert result.value["density"] == 0.0


class TestTheKeywordExpanderKeepsWordsAndSlotsApart:
    """Unit-level pins on the deterministic expander — issue #207's engine.

    Two contracts are pinned here. First, a term is a word: the tokenizer's
    character class includes ``.`` and ``-``, so a sentence's trailing
    punctuation used to glue onto its last word (``"root."`` the token),
    and it is stripped at the source. Second, a required *slot* is
    inferred only for snake_case identifier-shaped tokens: a slot is
    resolved by predicate equality and fact predicates are snake_case
    relation names (``api_key``), so a filename token — the goal naming an
    artifact it will *create*, not context the memory owes it — is a
    permanent vacancy (audit F-08-09) and now stays a search term.
    """

    async def test_sentence_punctuation_never_rides_a_token(self) -> None:
        """The token that produced the issue's ``"root."`` vacant slot."""
        terms, slots = await _KeywordExpander().expand(
            "Write a file named hello.txt in the workspace root."
        )

        assert "root." not in terms
        assert "root." not in slots
        assert "root" in terms

    async def test_a_filename_only_goal_infers_no_slots(self) -> None:
        """The goal's own artifacts are search terms, not missing context."""
        terms, slots = await _KeywordExpander().expand(
            "Create a file named api-marker.txt containing exactly 'api works'."
        )

        assert slots == []
        assert "api-marker.txt" in terms

    async def test_a_snake_case_identifier_still_infers_a_slot(self) -> None:
        """The one shape a fact predicate can resolve keeps the channel.

        This is the regression lock against over-correcting into "infer
        nothing at all": a goal like "use the api_key from the config" names
        a predicate-shaped relation, a stored fact whose predicate is
        ``api_key`` can still resolve the slot, and the gate still has the
        thin-context signal that inference carries.
        """
        _, slots = await _KeywordExpander().expand("use the api_key from the config")

        assert "api_key" in slots

    async def test_a_goal_without_a_final_period_tokenizes_the_same_word(self) -> None:
        """No trailing period means nothing to strip — the term is the word."""
        terms, slots = await _KeywordExpander().expand("keep it in the workspace root")

        assert "root" in terms
        assert not any(token.endswith(".") for token in [*terms, *slots])

    async def test_a_comma_never_becomes_part_of_a_token(self) -> None:
        """The class never contained ``,``, so "root," always was "root"."""
        terms, _ = await _KeywordExpander().expand("store it under root, then verify")

        assert "root" in terms
        assert "root," not in terms

    async def test_like_metacharacters_stay_out_of_the_hot_tier_s_terms(self) -> None:
        """``%`` never tokenizes; an ``_``-shaped token still becomes a slot.

        These are the edges the hot tier's literal-search contract cares
        about: ``%`` is not in the tokenizer's class so it can never reach
        ``like_pattern``, while an underscore-bearing token does — and is
        the one shape that keeps inferring a slot.
        """
        terms, slots = await _KeywordExpander().expand(
            "charge 100% of limit; see _underscore_"
        )

        assert not any("%" in token for token in terms)
        assert "_underscore_" in slots
