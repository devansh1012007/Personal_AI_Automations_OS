"""The external child's prompt carries the lineage's context (#408).

Before #408 an external child — ACP or COMMAND — started from the bare goal
string of the delegation payload: the routing existed, the context-sharing did
not. The in-process planner, meanwhile, received the lineage's hydrated
context packet. These tests pin the composition that closes that gap: the
child's prompt is built from the goal, the lineage's ``CONTEXT_HYDRATED``
packet, and a bounded recall over the memory hub (the same FactRepository
rungs the coder's ``recall_facts`` tool walks), bounded on every axis and
degrading honestly when the lineage never hydrated or the hub holds nothing.

The harness mirrors ``test_child_lifecycle.py``: a real
:class:`~paa.agents.invocation.SubagentAdapter` registered through the host's
injection seam records every :class:`~paa.agents.invocation.InvocationContext`
it receives, so the prompt the adapter would hand a vendor harness is exactly
what these tests read.
"""

from __future__ import annotations

import uuid
from typing import Any

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
)
from paa.agents.manifest import SubagentManifest, SubagentRegistry
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.core.types import AgentRole, EventType, PermissionMode
from paa.ledger.mandate import Mandate, MandateBasis, PolicyVersion, RequesterAsserted, Scope
from paa.ledger.replay import project
from paa.ledger.store import LedgerStore
from paa.memory.facts import FactRepository
from paa.storage.relational.database import Database

MANIFEST_ID = "ext-cmd"

_GOAL = "Atlas"


class _Caller(Agent):
    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self, target: str) -> None:
        super().__init__(name="caller")
        self._target = target

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return await self.delegate(self._target, MessageType.DELEGATION, {"goal": _GOAL}, ctx)


class _RecordingAdapter:
    """A real SubagentAdapter that records the context and completes cleanly."""

    def __init__(self) -> None:
        self.contexts: list[InvocationContext] = []

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        self.contexts.append(ctx)
        return InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved="T1",
            result_text="bounded output",
            result_digest="a" * 64,
            exit_state="exit_0",
            detail="",
        )


def _manifest() -> SubagentManifest:
    return SubagentManifest(
        id=MANIFEST_ID,
        version="2",
        capabilities=frozenset({"refactor"}),
        harness_kind="command",
        mediation_mode="unmediated",
        evidence_tier="T1",
        resume="vendor-session",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset(),
        expertise="labelled",
        binding_id="fake-alpha",
        wall_clock_limit_s=600,
    )


def _scope() -> Scope:
    # The delegated domains and capabilities are expressed because the
    # dispatcher's ``empty-required-unprivileged-v1`` rule reads an empty
    # required-capability set (the delegated target names none) as
    # "unprivileged only" unless the grant itself expresses what the child
    # may hold.
    return Scope(
        budget=5,
        delegated_write_domains=["workspace"],
        allowed_capabilities=["refactor"],
        resume_policy="park",
    )


def _packet(elements: list[dict[str, Any]]) -> dict[str, Any]:
    """A hydrated context packet in the gatherer's own ``model_dump`` shape."""
    return {
        "elements": elements,
        "density": 0.75,
        "allocated_tokens": 120,
        "routing_directive": "PROCEED_TO_PLANNER",
        "vacant_slots": (),
        "pollution_ratio": 0.1,
        "utility_score": 3.0,
        "entropy": 1.2,
        "token_ceiling": 1500,
    }


def _element(content: str) -> dict[str, Any]:
    return {
        "id": f"fact:{uuid.uuid4()}",
        "content": content,
        "relevance": 1.0,
        "confidence": 0.9,
        "importance": 0.5,
        "slot": None,
        "memory_domain": "semantic",
    }


async def _seed_hub(db: Database, repo: FactRepository) -> None:
    entity_id = await repo.upsert_entity("project", _GOAL)
    await repo.add_fact(entity_id, "status", "deployed", confidence=0.9)
    await repo.add_fact(entity_id, "owner", "platform-team", confidence=0.8)


async def _delegate(
    ledger: LedgerStore,
    adapter: _RecordingAdapter,
    tmp_path: Any,
    *,
    fact_repository: FactRepository | None,
    hydrate: dict[str, Any] | None = None,
    packet_projection_error: Exception | None = None,
) -> tuple[ChiefOrchestrator, _RecordingAdapter, uuid.UUID]:
    """Drive one external delegation and return the wired host and lineage id."""
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_manifest()]),
        fact_repository=fact_repository,
    )
    if packet_projection_error is not None:
        # The outage under test: the host's R2 read fails while the packet
        # rung composes the prompt — after the STARTED row is durable and
        # outside the adapter try, the window the guard closes. Only
        # ``_child_context_packet`` reads through the instance method, so
        # replacing it fails exactly that read and nothing else.
        async def _unreachable(correlation_id: uuid.UUID) -> Any:
            raise packet_projection_error

        orchestrator.project = _unreachable  # type: ignore[method-assign]
    orchestrator.register_adapter(AdapterKind.COMMAND, adapter)
    caller = _Caller(MANIFEST_ID)
    orchestrator.register(caller)
    request = TaskRequest(goal="delegate once")
    request.mandate = Mandate(
        requester_asserted=RequesterAsserted(kind="cli", id="test"),
        basis=MandateBasis.EXPLICIT,
        policy_version=PolicyVersion(sha256="0" * 64, label="auto"),
        scope=_scope(),
    )
    correlation_id = await orchestrator.submit(request)
    if hydrate is not None:
        # The lineage's hydration, journaled exactly as the pipeline's
        # ``_hydrate`` stage journals it: the packet rides the payload and
        # the projection replays it onto ``state.context_packet``.
        await orchestrator.emit(
            correlation_id,
            EventType.CONTEXT_HYDRATED,
            payload={"context_packet": hydrate},
            role=AgentRole.CONTEXT_BUILDER_PLANNER,
        )
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
        metadata={"workspace_path": str(tmp_path)},
    )
    await caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    return orchestrator, adapter, correlation_id


async def test_the_prompt_carries_the_packet_and_the_recalled_facts(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """An external child starts with the context an internal stage would."""
    packet = _packet(
        [
            _element("Atlas runs the ingest pipeline"),
            _element("Atlas deploy pipeline uses blue/green"),
        ]
    )
    repo = FactRepository(db)
    await _seed_hub(db, repo)
    adapter = _RecordingAdapter()
    await _delegate(ledger, adapter, tmp_path, fact_repository=repo, hydrate=packet)

    prompt = adapter.contexts[0].task_prompt
    assert prompt.startswith(_GOAL)
    assert "PARENT CONTEXT (the lineage's hydrated context packet" in prompt
    assert "Atlas runs the ingest pipeline" in prompt
    assert "Atlas deploy pipeline uses blue/green" in prompt
    assert "RECALLED MEMORY (the memory hub's bounded recall for the goal" in prompt
    assert "Atlas status deployed" in prompt
    assert "Atlas owner platform-team" in prompt


async def test_the_prompt_matches_what_the_internal_planner_carries(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """The packet's core reaches both halves of one lineage, not just the planner.

    The internal planner's message is built from exactly ``state.context_packet``
    (``pipelines/builtin.py``'s plan stage), so the parity assertion reads the
    projection's own packet and requires every delivered element's content to
    appear in the external child's prompt — the same material, one lineage.
    """
    elements = [
        _element("Atlas runs the ingest pipeline"),
        _element("Atlas deploy pipeline uses blue/green"),
        _element("Atlas on-call rotation is weekly"),
    ]
    adapter = _RecordingAdapter()
    _, _, correlation_id = await _delegate(
        ledger,
        adapter,
        tmp_path,
        fact_repository=None,
        hydrate=_packet(elements),
    )

    state = await project(ledger, correlation_id)
    assert state.context_packet is not None, "the journaled packet replays"
    # The planner message's context half, exactly as the plan stage mints it.
    planner_context = state.context_packet or {}
    assert [e["content"] for e in planner_context["elements"]] == [
        e["content"] for e in elements
    ]
    prompt = adapter.contexts[0].task_prompt
    for element in planner_context["elements"]:
        assert element["content"] in prompt


async def test_the_prompt_is_bounded_when_the_packet_and_hub_are_large(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """Fifty 300-char elements and a full hub still fit the documented bounds."""
    repo = FactRepository(db)
    entity_id = await repo.upsert_entity("project", _GOAL)
    for i in range(10):
        await repo.add_fact(
            entity_id, f"note_{i}", "v" * 300, confidence=0.9, importance=i / 10.0
        )
    packet = _packet([_element(f"fact {i}: " + "c" * 300) for i in range(50)])
    adapter = _RecordingAdapter()
    await _delegate(ledger, adapter, tmp_path, fact_repository=repo, hydrate=packet)

    prompt = adapter.contexts[0].task_prompt
    assert len(prompt) <= 4000
    halved = prompt.split("RECALLED MEMORY", 1)
    context_section = halved[0].split("PARENT CONTEXT", 1)[1]
    context_lines = [ln for ln in context_section.splitlines() if ln.startswith("- ")]
    assert len(context_lines) <= 8, "at most _CHILD_PACKET_ELEMENTS packet lines render"
    assert all(len(ln) <= 2 + 240 for ln in context_lines)
    assert context_lines[0].startswith("- fact 0:"), "the first elements are kept"
    if len(halved) > 1:
        fact_lines = [ln for ln in halved[1].splitlines() if ln.startswith("- ")]
        assert len(fact_lines) <= 5, "at most _CHILD_RECALL_FACTS facts render"


async def test_a_lineage_with_no_packet_and_no_facts_gets_the_bare_goal(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """The honest degradation: nothing to compose, the prompt is the goal."""
    adapter = _RecordingAdapter()
    await _delegate(ledger, adapter, tmp_path, fact_repository=FactRepository(db))

    assert adapter.contexts[0].task_prompt == _GOAL


async def test_no_injected_repository_costs_only_the_fact_section(
    ledger: LedgerStore, tmp_path
) -> None:
    """A hand-wired host without the hub still ships the lineage's packet."""
    adapter = _RecordingAdapter()
    await _delegate(
        ledger,
        adapter,
        tmp_path,
        fact_repository=None,
        hydrate=_packet([_element("Atlas runs the ingest pipeline")]),
    )

    prompt = adapter.contexts[0].task_prompt
    assert "PARENT CONTEXT (the lineage's hydrated context packet" in prompt
    assert "Atlas runs the ingest pipeline" in prompt
    assert "RECALLED MEMORY" not in prompt


class _ExplodingRepository:
    """A repository door whose every rung raises — the outage shape."""

    async def resolve_entity(self, name_or_alias: str) -> Any:
        raise RuntimeError("hub unreachable")

    async def query_facts(self, *args: Any, **kwargs: Any) -> list[Any]:
        raise RuntimeError("hub unreachable")

    async def search_facts_by_text(self, *args: Any, **kwargs: Any) -> list[Any]:
        raise RuntimeError("hub unreachable")


async def test_a_hub_outage_degrades_never_raises(
    ledger: LedgerStore, tmp_path
) -> None:
    """A repository outage costs the fact section, never the delegation its child."""
    adapter = _RecordingAdapter()
    await _delegate(
        ledger,
        adapter,
        tmp_path,
        fact_repository=_ExplodingRepository(),
        hydrate=_packet([_element("Atlas runs the ingest pipeline")]),
    )

    prompt = adapter.contexts[0].task_prompt
    assert "Atlas runs the ingest pipeline" in prompt
    assert "RECALLED MEMORY" not in prompt


async def test_a_packet_read_error_costs_the_packet_section_not_the_child(
    ledger: LedgerStore, tmp_path
) -> None:
    """A ledger-read error in the packet rung degrades; the child still gets its fate.

    The packet projection is a ledger read awaited after the
    ``SUBAGENT_CHILD_STARTED`` row is journaled and outside the adapter try
    that converts failures into terminal child rows — before the guard, an
    outage there refused the delegation with a started row and no terminal
    fate. The recall rung states the degrade-never-raise rule for its own
    repository reads; this pins the packet rung to the same shape: the
    section is lost, the lineage still holds one started row and exactly
    one terminal row, and the prompt degrades to the pre-context goal.
    """
    adapter = _RecordingAdapter()
    _, adapter, correlation_id = await _delegate(
        ledger,
        adapter,
        tmp_path,
        fact_repository=None,
        hydrate=_packet([_element("Atlas runs the ingest pipeline")]),
        packet_projection_error=RuntimeError("ledger unreadable"),
    )

    assert adapter.contexts[0].task_prompt == _GOAL
    events = await ledger.read_correlation(correlation_id)
    child_rows = [
        event
        for event in events
        if event.event_type
        in {
            EventType.SUBAGENT_CHILD_STARTED,
            EventType.SUBAGENT_CHILD_FINISHED,
            EventType.SUBAGENT_CHILD_FAILED,
            EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
        }
    ]
    assert [row.event_type for row in child_rows] == [
        EventType.SUBAGENT_CHILD_STARTED,
        EventType.SUBAGENT_CHILD_FINISHED,
    ], "the started row gets its terminal fate, not a refusal"


async def test_a_packet_fact_is_not_rendered_twice(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """The recall does not repeat a line the packet already delivered."""
    repo = FactRepository(db)
    entity_id = await repo.upsert_entity("project", _GOAL)
    await repo.add_fact(entity_id, "status", "deployed", confidence=0.9)
    statement = "Atlas status deployed"
    adapter = _RecordingAdapter()
    await _delegate(
        ledger,
        adapter,
        tmp_path,
        fact_repository=repo,
        hydrate=_packet([_element(statement)]),
    )

    assert adapter.contexts[0].task_prompt.count(statement) == 1


async def test_the_composition_is_deterministic(
    ledger: LedgerStore, db: Database, tmp_path
) -> None:
    """Same lineage state, same hub: byte-identical prompts for both children."""
    repo = FactRepository(db)
    await _seed_hub(db, repo)
    hydrate = _packet([_element("Atlas runs the ingest pipeline")])
    first, second = _RecordingAdapter(), _RecordingAdapter()
    await _delegate(ledger, first, tmp_path, fact_repository=repo, hydrate=hydrate)
    await _delegate(ledger, second, tmp_path, fact_repository=repo, hydrate=hydrate)

    assert first.contexts[0].task_prompt == second.contexts[0].task_prompt


async def test_a_goalless_payload_keeps_the_canonical_json_fallback(
    ledger: LedgerStore, tmp_path
) -> None:
    """No goal in the payload: the bounded canonical JSON, as before #408."""
    orchestrator = ChiefOrchestrator(
        ledger,
        permission_mode=PermissionMode.AUTO,
        subagent_registry=SubagentRegistry(rows=[_manifest()]),
    )
    correlation_id = await orchestrator.submit(TaskRequest(goal="delegate once"))
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=PermissionMode.AUTO,
        metadata={"workspace_path": str(tmp_path)},
    )

    # The goalless payload never reaches the packet or the recall: the
    # fallback answers before any enrichment is read.
    prompt = await orchestrator._child_task_prompt({"kind": "delegation"}, ctx)
    assert prompt == '{"kind":"delegation"}'
    assert len(prompt) <= 4000
