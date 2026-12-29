"""The Chief Orchestrator.

RFC §2.1 agent 1: the central hub. It owns the task lifecycle, writes every
state transition to the ledger, allocates budgets, mediates delegation, and
enforces backpressure.

Two properties are non-negotiable and shape the whole design:

**No generative reasoning in the control path.** Routing decisions are made by
Python, never by a model. The one bounded exception is classification at intake, which cannot gate
or refuse. A model deciding "should this task proceed?" is a model that can be prompt-injected into
proceeding. The orchestrator uses LLMs for *content* (planning, critique) and never for *control*.

**Ledger before side effect.** Every phase writes its event before the work it
describes. A crash between the event and the work is recoverable — replay
knows the work was intended. A crash between the work and the event is not —
the work happened and nothing records it. Ordering is chosen so the survivable
failure is the only possible one.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Protocol

import structlog

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.delegation import DelegationEdge, DelegationRegistry
from paa.agents.dispatch import (
    DispatchMandate,
    DispatchRefusal,
    DispatchTask,
    PackageTrustBoundary,
    SubagentAssignment,
)
from paa.agents.dispatch import dispatch as dispatch_subagent
from paa.agents.manifest import SubagentManifest, SubagentRegistry, shipped_registry
from paa.core.errors import PaaError, RecursionGuardError
from paa.core.types import (
    MODALITY_PROFILES,
    AgentRole,
    ComplexityModality,
    CorrelationId,
    EventType,
    PermissionMode,
    SessionId,
    new_correlation_id,
)
from paa.ledger.events import LedgerEvent
from paa.ledger.mandate import Mandate
from paa.ledger.profiles import PROFILE_SPECS, PROFILE_VERSION, PolicyProfile, profile_digest
from paa.ledger.replay import TaskPhase, TaskProjection, project
from paa.observability.tracing import Tracer
from paa.pipelines.base import GateQuestion, PipelineTask
from paa.pipelines.builtin import (
    BuiltinPipelineFacade,
    BuiltinPlanExecuteCritique,
    StageAgents,
)

if TYPE_CHECKING:
    from paa.context.allocator import AllocationResult
    from paa.ledger.store import LedgerStore

__all__ = ["BackpressureLike", "ChiefOrchestrator", "TaskOutcome", "TaskRequest"]

log = structlog.get_logger(__name__)

_AGENT_MANIFEST_IDS: dict[str, str] = {
    "worker": "worker",
    "critic": "critic",
    "strategic_planner": "strategic_planner",
    "coding": "coding_specialist",
}
_AGENT_REQUIRED_CAPABILITIES: dict[str, frozenset[str]] = {
    "worker": frozenset({"refactor"}),
    "critic": frozenset({"review"}),
    "strategic_planner": frozenset({"planning"}),
    "coding": frozenset({"refactor"}),
}


def _dispatch_policy_profile(ctx: AgentContext) -> PolicyProfile:
    """Resolve the effective policy posture used by deterministic dispatch."""
    if ctx.policy_profile is not None:
        return ctx.policy_profile
    return {
        PermissionMode.AUTO: PolicyProfile.WORKSPACE_WRITE,
        PermissionMode.ASK: PolicyProfile.ASK_ON_SENSITIVE,
        PermissionMode.SAFE: PolicyProfile.WORKSPACE_WRITE,
        PermissionMode.HIGH_RISK: PolicyProfile.ASK_ON_SENSITIVE,
        PermissionMode.READ_ONLY: PolicyProfile.READ_ONLY,
        PermissionMode.SUPERVISED: PolicyProfile.READ_ONLY,
        PermissionMode.LOCKDOWN: PolicyProfile.CI_VERIFY_ONLY,
    }[ctx.permission_mode]

#: The prefix of a human-gate question's discriminator. A gate request is a
#: *question*, and the discriminator is that question's identity: the stage
#: that asked, and which question of that stage it is. See
#: :meth:`ChiefOrchestrator._gate_discriminator` for why the ledger's
#: idempotency key needs it, and ADR-0034 for the mechanism.
_GATE_DISCRIMINATOR_PREFIX = "gate"

#: Where a task resumes once a human releases the gate a stage opened, keyed
#: by the role that asked. The context builder parks *during hydration*, so
#: the task resumes where the phase map puts a hydrated context
#: (``PLANNING``); the policy agent parks *during the review*, so the task
#: resumes where a cleared policy leaves it (``EXECUTING``). A role that is
#: not listed resumes at ``EXECUTING``, which is the phase map's own default
#: for a cleared gate.
_GATE_RESUME_PHASES: dict[str, TaskPhase] = {
    AgentRole.CONTEXT_BUILDER_PLANNER.value: TaskPhase.PLANNING,
    AgentRole.POLICY_RISK.value: TaskPhase.EXECUTING,
}


def _released_question(
    questions: list[GateQuestion], discriminator: str | None
) -> int | None:
    """The index of the question a release answers, if it answers one.

    A release that names a question answers *that* question, and answers
    nothing if the lineage holds no such open question — a release nobody
    asked for must not release a gate. A release that names none (a lineage
    written before the discriminator existed) answers the question it
    follows, which is the only one that can be open.
    """
    if discriminator is not None:
        for index in range(len(questions) - 1, -1, -1):
            if questions[index].discriminator == discriminator:
                return None if questions[index].answered else index
        return None
    for index in range(len(questions) - 1, -1, -1):
        if not questions[index].answered:
            return index
    return None


class BackpressureLike(Protocol):
    """What the orchestrator asks of a backpressure controller.

    A protocol rather than a direct import of
    :class:`paa.storage.queue.backpressure.BackpressureController`, so the
    orchestrator keeps no queue-backend import at module scope — the
    controller is optional and the queue may not even be configured — and so
    the contract the orchestrator depends on is stated: a modality goes in
    and a modality comes out. Returning anything else would silently
    corrupt the modality the rest of the lifecycle runs under.

    ``assess`` arrives with the depth-gated degradation fix: the ladder is
    consulted only when the observed depth actually says the queue is
    degraded or shedding — the state is the *input* to the decision, and a
    controller that cannot state it is not a backpressure controller.
    """

    def assess(self, depth: int) -> Any:
        """The queue's pressure state at ``depth`` (degraded/shedding or not)."""
        ...

    def degrade_modality(self, modality: ComplexityModality) -> ComplexityModality: ...


@dataclass(slots=True)
class TaskRequest:
    """What a caller asks the runtime to do."""

    goal: str
    modality: ComplexityModality | None = None
    """``None`` means classify automatically."""

    session_id: SessionId | None = None
    workspace_path: str | None = None
    target_agent: str | None = None
    """Naming an agent bypasses the router entirely — see ADR-0011."""

    required_slots: list[str] | None = None
    metadata: dict[str, Any] | None = None
    mandate: Mandate | None = None
    """The authority record for this task (N2.4, ADR-0046).

    ``None`` means no mandate was asserted for the submission; the runtime
    resolves the default (implicit) before the request reaches here, so a
    ``None`` here means the caller bypassed the runtime and the lineage
    carries no mandate event at all. When present, :meth:`submit` records
    it as the lineage's head event (``MANDATE_GRANTED``) before
    ``TASK_REQUESTED``, so ``paa ledger`` shows the authority first.
    """

    pipeline: str | None = None
    """The explicitly selected pipeline for this task (the C6.5 rule:
    selection is explicit and mandate-scoped, never scored).

    ``None`` runs the default task pipeline. Validated by
    :func:`paa.pipelines.registry.select` at the runtime's door **before any
    event is emitted**, and recorded on the ``TASK_REQUESTED`` payload so
    the lineage carries the operator's word — the run reads it back from
    the ledger, so a dispatch after a restart is the same dispatch.
    """


@dataclass(slots=True)
class TaskOutcome:
    """Terminal result of driving one task."""

    correlation_id: uuid.UUID
    phase: TaskPhase
    projection: TaskProjection
    error: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.phase is TaskPhase.COMMITTED


class ChiefOrchestrator:
    """Drives tasks through the lifecycle and owns all shared state.

    Collaborators are injected rather than constructed so the orchestrator can
    be exercised end-to-end with fakes — the alternative is an integration test
    that needs a model server to assert a state machine.
    """

    def __init__(
        self,
        ledger: LedgerStore,
        *,
        context_builder: Agent | None = None,
        worker_context_builder: Agent | None = None,
        planner: Agent | None = None,
        policy: Agent | None = None,
        worker: Agent | None = None,
        critic: Agent | None = None,
        router: Agent | None = None,
        coding: Agent | None = None,
        queue: Any = None,
        backpressure: BackpressureLike | None = None,
        recovery: Any = None,
        metrics: Any = None,
        permission_mode: PermissionMode = PermissionMode.ASK,
        policy_profile: PolicyProfile | None = None,
        max_step_retries: int = 2,
        tracer: Tracer | None = None,
        subagent_registry: SubagentRegistry | None = None,
        package_trust_boundary: PackageTrustBoundary | None = None,
        thread_engine: Any = None,
        fact_repository: FactRepository | None = None,
    ) -> None:
        self._ledger = ledger
        self._queue = queue
        self._backpressure = backpressure
        self._recovery = recovery
        self._metrics = metrics
        self._mode = permission_mode
        # The P0.4 profile (ADR-0056), when configured (mode is profile-consistent;
        # None = mode-only run).
        self._policy_profile = policy_profile
        self._max_step_retries = max_step_retries
        # Optional by injection rather than by import success: a test (or a
        # hand-wired host) that constructs the orchestrator directly gets no
        # spans, and ``Runtime.build`` — the composition root — is the one
        # place the tracer is handed in, so a run through the runtime's own
        # door is a run whose spans carry the correlation identity.
        self._tracer = tracer
        # One registry is the authority for in-process specialists. It is
        # shared for the process lifetime so concurrency reservations cannot
        # drift between separate delegation calls.
        self._subagent_registry = subagent_registry or shipped_registry()
        # Dispatch's gate (10): the package-trust boundary a package-bound
        # manifest row is dispatched through. Injected — the boundary that
        # answers it lives with the specialist installer's registry
        # (``RegistryPackageTrustBoundary`` over the install records), which
        # the ambient runtime does not construct today; a host that installs
        # specialist packages wires the boundary here at its composition
        # root. ``None`` is the honest fail-closed default: any package-bound
        # row then refuses ``UNTRUSTED_PACKAGE`` (an unanswerable trust
        # question is not a pass), while every built-in row — unbound —
        # dispatches as it always has.
        self._package_trust_boundary = package_trust_boundary
        self._thread_engine = thread_engine
        # The memory hub's recall door, injected rather than constructed: the
        # same FactRepository the coder's ``recall_facts`` tool reads, so an
        # external child's prompt and a coder recall run through one door
        # instead of two recall ladders that can drift. The orchestrator holds
        # the door, not the relational substrate behind it. ``None`` — the
        # honest default for a hand-wired host — is "this orchestrator was not
        # wired to the memory hub", and the child prompt composes from the
        # lineage packet and the goal alone, never a raise.
        self._fact_repository = fact_repository
        self._agent_manifest_ids: dict[str, str] = {}

        self._agents: dict[str, Agent] = {}
        for agent in (
            context_builder,
            worker_context_builder,
            planner,
            policy,
            worker,
            critic,
            router,
            coding,
        ):
            if agent is not None:
                self.register(agent)

        self._delegations = DelegationRegistry()
        self._init_dispatch_lineage_state()

        # P1.2: the strategy is a pipeline; the orchestrator is its host.
        # Stage agents are captured at construction so later registrations
        # cannot alter what a run reaches (the registry serves delegation,
        # not the stage slots). The pipeline's StageAgents is the sole holder
        # of stage references; a second copy here would be write-only state
        # that could drift.
        self._pipeline = BuiltinPlanExecuteCritique(
            host=self,
            stages=StageAgents(
                context_builder=context_builder,
                worker_context_builder=worker_context_builder,
                planner=planner,
                policy=policy,
                worker=worker,
                critic=critic,
            ),
            max_step_retries=max_step_retries,
        )

    # -- registry ----------------------------------------------------------

    def register(
        self, agent: Agent, *, manifest: SubagentManifest | None = None
    ) -> None:
        """Register an implementation and its manifest as one operation.

        Shipped specialists bind to their reviewed registry rows. Additional
        in-process agents get a conservative, read-only invocation manifest
        unless the operator supplies an explicit manifest. External harnesses
        use ThreadEngine or the ACP client, not a Python Agent instance.
        """
        if manifest is not None:
            if manifest.harness_kind != "internal":
                raise PaaError(
                    "a Python Agent implementation requires an internal manifest",
                    agent=agent.name,
                    manifest=manifest.id,
                    harness_kind=manifest.harness_kind,
                )
            known_ids = self._subagent_registry.ids()
            if manifest.id in known_ids:
                if self._subagent_registry.get(manifest.id) != manifest:
                    raise PaaError(
                        "manifest id is already registered with different facts",
                        manifest=manifest.id,
                    )
            else:
                self._subagent_registry.register(manifest)
            manifest_id = manifest.id
        else:
            existing_manifest_id = self._agent_manifest_ids.get(agent.name)
            if existing_manifest_id is not None:
                manifest_id = existing_manifest_id
            else:
                shipped_id = _AGENT_MANIFEST_IDS.get(agent.name)
                if (
                    shipped_id is not None
                    and shipped_id in self._subagent_registry.ids()
                ):
                    manifest_id = shipped_id
                else:
                    # Unknown extensions are invocable but do not gain write
                    # authority merely by appearing in the Python registry.
                    manifest_id = f"internal.{agent.name}"
                    if manifest_id not in self._subagent_registry.ids():
                        self._subagent_registry.register(
                            SubagentManifest(
                                id=manifest_id,
                                version="1",
                                capabilities=frozenset(),
                                harness_kind="internal",
                                mediation_mode="in-process",
                                evidence_tier="T2",
                                resume="ledger-replay",
                                write_scope=frozenset(),
                                env_allowlist=frozenset(),
                                known_bypass_paths=frozenset(),
                                expertise="labelled",
                            )
                        )
        self._agent_manifest_ids[agent.name] = manifest_id
        self._agents[agent.name] = agent
        agent._orchestrator = self
        if agent._ledger is None:
            agent._ledger = self._ledger

    def get(self, name: str) -> Agent | None:
        return self._agents.get(name)

    @property
    def agent_names(self) -> list[str]:
        return sorted(self._agents)

    # -- ledger helper -----------------------------------------------------

    async def emit(
        self,
        correlation_id: uuid.UUID,
        event_type: EventType,
        *,
        session_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
        modality: ComplexityModality = ComplexityModality.STANDARD,
        role: AgentRole | None = None,
        attempt: int = 0,
        discriminator: str | None = None,
        causation_id: uuid.UUID | None = None,
    ) -> LedgerEvent:
        return await self._ledger.append(
            LedgerEvent(
                correlation_id=correlation_id,
                session_id=session_id,
                causation_id=causation_id,
                event_type=event_type,
                execution_mode=modality,
                agent_role=role.value if role else None,
                payload=payload or {},
                attempt=attempt, discriminator=discriminator,
            )
        )

    async def project(self, correlation_id: uuid.UUID) -> TaskProjection:
        """Re-read a lineage's current projection — the host's R2 read."""
        return await project(self._ledger, correlation_id)

    # -- submission --------------------------------------------------------

    async def submit(
        self,
        request: TaskRequest,
        *,
        pending_approval: bool = False,
        correlation_id: uuid.UUID | None = None,
    ) -> CorrelationId:
        """Record a new task and return its lineage key.

        Deliberately does not execute. Submission must be cheap and always
        succeed so the caller's request is durable before any work is
        attempted — that is what lets a crash mid-execution be recovered
        rather than losing the request entirely.

        ``pending_approval`` (the #306 chat task-tools door's posture)
        records the task *parked for a human*: the ``AWAITING_HUMAN_ATTESTATION``
        row is appended here, after ``TASK_QUEUED`` and **before the queue
        leg**, and no queue message is minted at all. The daemon's claim loop
        runs every claimed lineage unconditionally, so the only thing that
        stands between a parked task and auto-execution is that no message for
        it ever exists — parking after the enqueue (the shape the API route
        first shipped) leaves exactly that window open under ``paa serve``.
        The park row carries the orchestrator's role and a gate
        discriminator minted by the same answered-ordinal scheme
        :meth:`open_gate_with_id` uses, so ``clear_human_gate`` →
        ``_readmit_lineage`` is the one door that re-admits the lineage.

        The one bounded exception is classification (issue #404): when the
        caller named no target agent and chose no modality, and enough
        agents are registered for routing to be a real choice, the
        registered :class:`~paa.agents.reasoning.TaskRouter` is consulted
        here and its modality and decomposition are journaled on the
        ``TASK_REQUESTED`` record before ``TASK_QUEUED`` is emitted. The
        consult is bounded classification, not execution — and it fails
        open to the deterministic heuristic when the router declines or
        cannot answer, so this method still always succeeds.

        ``correlation_id`` lets the runtime's submit door mint the lineage
        key itself (so it can open a usage window around this call); every
        other caller leaves it ``None`` and this method mints one.
        """
        # ``CorrelationId(...)`` narrows the caller's plain ``uuid.UUID`` to
        # the typed id this method returns (the docstring's last paragraph).
        correlation_id = CorrelationId(
            correlation_id if correlation_id is not None else new_correlation_id()
        )
        modality = request.modality or self._classify(request)
        # The router consult precedes the first event on purpose: every
        # event in the lineage then carries the classified modality, and a
        # crash mid-consult leaves no events at all — the cleanest
        # recoverable state, because the caller holds no id and retries.
        modality, routing = await self._route_request(correlation_id, request, modality)

        # The mandate is the lineage's head event: the authority is
        # recorded before the request it authorises, so a task's first
        # state_version is the grant (N2.4). Ledger-before-side-effect
        # applies to authority too — a task that crashed before its grant
        # landed has no authority record and no work.
        if request.mandate is not None:
            await self.emit(
                correlation_id,
                EventType.MANDATE_GRANTED,
                session_id=request.session_id,
                payload=request.mandate.granted_payload(
                    session_id=str(request.session_id) if request.session_id else None
                ),
                modality=modality,
                role=AgentRole.ORCHESTRATOR,
                discriminator="mandate",
            )

        payload: dict[str, Any] = {
            "request": {
                # Caller metadata is spread **first** and the canonical
                # fields written after it, so a metadata entry can never
                # silently replace a reserved key: ``run`` executes the goal
                # back out of this payload (``state.request.get("goal")``)
                # and the policy gate evaluates it — if metadata overwrote
                # ``goal`` here, the executed task would diverge from the
                # one the caller submitted while the ledger still looked
                # consistent with the ``orchestrator.submitted`` log line.
                **(request.metadata or {}),
                "goal": request.goal,
                "target_agent": request.target_agent,
                "required_slots": request.required_slots or [],
            }
        }
        if request.workspace_path:
            payload["workspace_path"] = request.workspace_path
        if request.pipeline:
            # The explicit selection, recorded only when set so events from
            # before the field existed replay identically. The lineage is
            # the truth: Runtime.run reads this back to dispatch.
            payload["request"]["pipeline"] = request.pipeline
        # The routing record is the orchestrator's own word about who
        # classified this request. It is popped before the conditional write
        # so caller metadata cannot forge one — the same rule the canonical
        # fields above follow: a request the router never classified
        # journals nothing, and no metadata entry can claim it did. Written
        # only when the router was consulted, so pre-router events replay
        # byte-identically.
        payload["request"].pop("routing", None)
        if routing is not None:
            payload["request"]["routing"] = routing

        await self.emit(
            correlation_id,
            EventType.TASK_REQUESTED,
            session_id=request.session_id,
            payload=payload,
            modality=modality,
            role=AgentRole.ORCHESTRATOR,
        )

        modality = await self._apply_backpressure(correlation_id, modality)

        await self.emit(
            correlation_id,
            EventType.TASK_QUEUED,
            session_id=request.session_id,
            payload={"modality": modality.value},
            modality=modality,
            role=AgentRole.ORCHESTRATOR,
        )

        if pending_approval:
            # Park before any queue message can exist, and mint none: the
            # phase folds to AWAITING_HUMAN on this row, so the boot sweep
            # parks it too (recovery never auto-clears a human gate) — the
            # invariant is one shape on every path, not a race between the
            # park row and an enqueue that already happened.
            questions = await self.gate_history(correlation_id)
            await self.emit(
                correlation_id,
                EventType.AWAITING_HUMAN_ATTESTATION,
                session_id=request.session_id,
                payload={
                    "reason": "submitted pending human approval",
                    "source": "submit",
                },
                modality=modality,
                role=AgentRole.ORCHESTRATOR,
                discriminator=self._gate_discriminator(questions, AgentRole.ORCHESTRATOR),
            )
            log.info(
                "orchestrator.submitted",
                correlation_id=str(correlation_id),
                modality=modality.value,
                goal=request.goal[:80],
                pending_approval=True,
            )
            return correlation_id

        if self._queue is not None:
            from paa.storage.queue.base import StreamName

            await self._queue.enqueue(
                StreamName.ORCHESTRATOR_CORE,
                {"correlation_id": str(correlation_id), "goal": request.goal},
                correlation_id=str(correlation_id),
            )

        log.info(
            "orchestrator.submitted",
            correlation_id=str(correlation_id),
            modality=modality.value,
            goal=request.goal[:80],
        )
        return correlation_id

    async def _route_request(
        self, correlation_id: uuid.UUID, request: TaskRequest, heuristic: ComplexityModality
    ) -> tuple[ComplexityModality, dict[str, Any] | None]:
        """Consult the registered router at intake (issue #404, ADR-0011).

        The call site the router used to lack: it was constructed and
        registered and never invoked, and the four-keyword heuristic in
        :meth:`_classify` below was the only classifier that ever ran.
        This method is the wiring — invoked from :meth:`submit` before the
        first event of the lineage, so the classified modality rides every
        event and the decomposition is durable on the ``TASK_REQUESTED``
        record before ``TASK_QUEUED`` is emitted.

        Bypasses, the router's own and intake-side:

        * the caller named a ``target_agent`` (ADR-0011: already routed);
        * the caller chose a ``modality`` (already classified — one decision
          already made, the same reasoning as naming an agent);
        * the router declines via ``should_route`` — fewer than
          ``min_agents`` eligible, routing is overhead;
        * no router is registered (tests, hand-wired hosts).

        Every bypass — and a router that fails or answers nothing the
        runtime can use — fails open to ``heuristic``, the modality
        :meth:`_classify` already picked, and journals no routing record:
        the ``TASK_REQUESTED`` payload stays byte-identical to a
        pre-router submit, so events from before this wiring replay
        identically.

        The consult context deliberately carries ``heuristic`` as its
        modality: the router's no-model paths echo the context's modality
        back, so a model-less router returns exactly the guess it was
        handed (fail-open by construction — ``modality`` below is then the
        heuristic's own answer) while a model-backed one replaces it with a
        real classification.

        The returned routing record journals who classified (``source``)
        and, when the router actually decomposed the goal into more than
        one sub-request, the ``sub_requests`` fan-out — one part is not a
        decomposition, and journaling ``[goal]`` would be noise, not
        evidence.

        Eligible agents are the in-process registry minus the router
        itself: every registered agent is delegation-addressable by name
        (``mediate_delegation`` resolves this registry), and the router is
        the classifier, not a target.
        """
        # Inline import on purpose — the ``_context_for`` precedent: this
        # module keeps no reasoning.py edge at module scope, and the
        # import runs once per submit, not per step.
        from paa.agents.reasoning import TaskRouter

        router = next(
            (agent for agent in self._agents.values() if isinstance(agent, TaskRouter)),
            None,
        )
        if router is None:
            return heuristic, None
        eligible = [name for name in self._agents if name != router.name]
        if (
            request.modality is not None
            or not router.should_route(
                target_agent=request.target_agent, eligible_agents=len(eligible)
            )
        ):
            return heuristic, None

        profile = MODALITY_PROFILES[heuristic]
        ctx = AgentContext(
            correlation_id=correlation_id,
            session_id=request.session_id,
            modality=heuristic,
            permission_mode=self._mode,
            policy_profile=self._policy_profile,
            tokens_budget=profile.token_ceiling,
        )
        message = AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            session_id=request.session_id,
            sender=self.name,
            recipient=router.name,
            intent=MessageType.TASK_REQUEST,
            payload={"goal": request.goal, "eligible_agents": eligible},
        )
        result = await router.run(message, ctx)
        if not result.ok or not isinstance(result.value, dict):
            # Fail-open: a router that cannot answer is a degraded
            # classifier, not a refused submission — the heuristic keeps
            # the intake cheap-and-always-succeed contract.
            log.warning(
                "orchestrator.router_unavailable",
                correlation_id=str(correlation_id),
                error=str(result.error),
            )
            return heuristic, None
        value = result.value
        try:
            modality = ComplexityModality(str(value["modality"]))
        except (KeyError, ValueError):
            # An answer naming no modality the runtime knows is not an
            # answer: fail open rather than refusing the submit over a
            # classifier.
            modality = heuristic
        sub_requests = [
            part
            for part in (value.get("sub_requests") or [])
            if isinstance(part, str) and part.strip()
        ]
        routing: dict[str, Any] = {}
        source = value.get("source")
        if isinstance(source, str) and source:
            routing["source"] = source
        if len(sub_requests) > 1:
            routing["sub_requests"] = sub_requests
        if not routing:
            # An answer with nothing journalable: the modality still applies,
            # but the record would be an empty claim.
            return modality, None
        return modality, routing

    def _classify(self, request: TaskRequest) -> ComplexityModality:
        """Pick a modality without calling a model.

        A deliberately crude heuristic. The RFC gives no classification rule,
        and a wrong guess is cheap to correct — the planner can escalate —
        so this is the *fallback*, not the classifier of record: when the
        choice is real (no target agent, no explicit modality, enough
        eligible agents) :meth:`_route_request` consults the registered
        TaskRouter and its answer wins; this heuristic then only seeds the
        consult context the router's no-model paths echo back.
        """
        goal = request.goal.lower()
        if request.target_agent and len(goal) < 80:
            return ComplexityModality.SIMPLE
        if any(k in goal for k in ("migrate", "refactor everything", "redesign", "architect")):
            return ComplexityModality.MAX
        if any(k in goal for k in ("refactor", "implement", "build", "debug", "fix")):
            return ComplexityModality.COMPLEX
        return ComplexityModality.STANDARD

    async def _apply_backpressure(
        self, correlation_id: uuid.UUID, modality: ComplexityModality
    ) -> ComplexityModality:
        """Degrade modality when the queue is deep. RFC §6.2.

        One rung down the scheduler's own ladder, and only once the depth
        reaches its ``backpressure_depth`` threshold (``assess`` returns a
        degraded-or-shedding state) — degradation proportional to sustained
        pressure, per the ladder's own contract. The depth is the *input* to
        that decision, not a number for the log line: degrading on every
        submit regardless of depth silently turned every queue-backed
        STANDARD task into a planner-bypassed SIMPLE one, and the honest
        validation engine then refused its empty artifact — a task that
        "succeeded" without doing anything is the failure mode this gate
        exists to catch.
        """
        if self._backpressure is None or self._queue is None:
            return modality
        try:
            from paa.storage.queue.base import StreamName

            depth = await self._queue.depth(StreamName.ORCHESTRATOR_CORE)
            state = self._backpressure.assess(depth)
            degraded = (
                self._backpressure.degrade_modality(modality) if state.is_degraded else modality
            )
            if degraded is not modality:
                log.warning(
                    "orchestrator.backpressure_degraded",
                    correlation_id=str(correlation_id),
                    depth=depth,
                    was=modality.value,
                    now=degraded.value,
                )
            return degraded
        except Exception as exc:
            # Backpressure is an optimisation. If it fails, run at the
            # requested modality rather than refusing the task.
            log.warning("orchestrator.backpressure_unavailable", error=str(exc))
            return modality

    # -- execution ---------------------------------------------------------

    async def run(self, correlation_id: CorrelationId | uuid.UUID) -> TaskOutcome:
        """Drive a submitted task to a terminal phase.

        P1.2: the orchestrator is the *host* — it owns submission,
        backpressure, recovery, human gates, delegation and failure
        recording — and the strategy is
        :class:`~paa.pipelines.builtin.BuiltinPlanExecuteCritique`, driving
        the same hydrate → plan → policy → execute → commit sequence this
        method itself used to drive inline. The events, their order and
        their payloads are unchanged; the migration gate is the full suite
        passing unchanged
        (docs/plans/2026-11-21-pipeline-platform-spec.md P1.2).

        The pipeline writes its live projection back onto the per-run task
        at exactly the points this method used to reassign its local
        ``state``, so the failure path below still reads the same
        ``attempts`` count the old code read when a stage raised — the
        subtlety tests/pipelines/test_builtin.py pins.
        """
        state = await project(self._ledger, correlation_id)
        if state.is_terminal:
            return TaskOutcome(uuid.UUID(str(correlation_id)), state.phase, state)

        # T-005 admission refusal (ADR-0056 D1.9 i): ``ci_verify_only`` refuses
        # agent execution at the task door — BEFORE any planner/model call or
        # pipeline dispatch, after the durable submission the caller already
        # holds. submit() deliberately does not refuse: its contract is "cheap
        # and always succeed so the caller's request is durable before any
        # work"; the refusal fires where work begins, and this terminal
        # POLICY_BLOCKED is the visible, replayable record of it.
        if self._policy_profile is PolicyProfile.CI_VERIFY_ONLY:
            await self.emit(
                uuid.UUID(str(correlation_id)),
                EventType.POLICY_BLOCKED,
                session_id=None,
                payload={
                    "decision": "STATUS_BLOCKED",
                    "reason": (
                        "profile ci_verify_only refuses agent execution; "
                        "only bundle and policy verification may run"
                    ),
                    # -- T-005 additions: the D1.9.1 field vocabulary. The
                    #    decision's subject is the task, not a plan (none
                    #    was compiled). --
                    "v": 1,
                    "source": "deterministic_rule",
                    "action": "task.run",
                    "target": {
                        "kind": "task",
                        "correlation_id": str(correlation_id),
                    },
                    "profile": self._policy_profile.value,
                    "profile_digest": profile_digest(self._policy_profile),
                    "profile_version": PROFILE_VERSION,
                },
                modality=state.modality,
                role=AgentRole.ORCHESTRATOR,
                discriminator="profile-admission",
            )
            state = await project(self._ledger, correlation_id)
            return TaskOutcome(uuid.UUID(str(correlation_id)), state.phase, state)

        agent_ctx = await self._context_for(state)
        task = PipelineTask(
            correlation_id=agent_ctx.correlation_id,
            session_id=agent_ctx.session_id,
            goal=state.request.get("goal", ""),
            request=state.request,
            modality=state.modality,
            permission_mode=agent_ctx.permission_mode,
            projection=state,
        )

        try:
            # #412's review: the run door marks the lineage's worker jail
            # un-evictable for this run's duration — the mirror of the release
            # the finally below performs — so the LRU cap cannot delete a
            # mid-run lineage's idle jail between worker calls. First
            # statement of the try for the same reason the release is the
            # finally's: one seam, both halves, no path between them.
            _retain_worker_scratch(self, agent_ctx.correlation_id)
            async with self._drive_span(agent_ctx):
                await self._pipeline.run(task, self._facade(agent_ctx))
                # The pipeline's PipelineResult (status/summary/metrics) is
                # deliberately not surfaced yet: the TaskOutcome is derived from
                # the ledger, which is the truth; P4's selection surfaces it.
                state = await project(self._ledger, correlation_id)
        except PaaError as exc:
            await self.emit(
                agent_ctx.correlation_id,
                EventType.EXECUTION_FAILED,
                session_id=agent_ctx.session_id,
                payload=exc.to_payload(),
                modality=agent_ctx.modality,
                role=AgentRole.ORCHESTRATOR,
                attempt=task.projection.attempts
                if task.projection is not None
                else state.attempts,
            )
            state = await project(self._ledger, correlation_id)
            return TaskOutcome(agent_ctx.correlation_id, state.phase, state, exc.to_payload())
        finally:
            self._delegations.discard(agent_ctx.correlation_id)
            self._discard_dispatch_lineage_state(agent_ctx.correlation_id)

        return TaskOutcome(agent_ctx.correlation_id, state.phase, state)

    @asynccontextmanager
    async def _drive_span(self, agent_ctx: AgentContext) -> AsyncIterator[None]:
        """One span around the pipeline drive, when a tracer is injected.

        The span nests under the run door's ``task.run`` span (the tracer
        parents by call structure) and carries the same ``correlation_id``
        attribute, so every span of a run — not just the root — joins to
        the ledger lineage that caused it. A ``PaaError`` from the drive
        marks the span ``ERROR``, which is the span-side record of the
        ``EXECUTION_FAILED`` event the host emits on the same failure: the
        two records must never disagree. No tracer injected: a no-op, so
        the orchestrator's own tests are unchanged.
        """
        if self._tracer is None:
            yield
            return
        async with self._tracer.span(
            "task.execute",
            correlation_id=str(agent_ctx.correlation_id),
            modality=agent_ctx.modality.value,
        ):
            yield

    def _facade(self, agent_ctx: AgentContext) -> BuiltinPipelineFacade:
        """Mint the capability facade for one run — the host grants (ADR-0051)."""
        return BuiltinPipelineFacade(self, self._pipeline.stages, agent_ctx)

    async def _context_for(self, state: TaskProjection) -> AgentContext:
        profile = MODALITY_PROFILES[state.modality]
        metadata: dict[str, Any] = {}
        if state.workspace_path:
            # The declared-workspace contract's missing producer half: the
            # task's workspace (journaled by ``submit`` in the TASK_REQUESTED
            # payload, projected here) reaches the worker through
            # ``AgentContext.metadata`` under WORKSPACE_METADATA_KEY, which
            # ``AgentContext.child()`` copies and ``WorkerCell`` reads.
            # Inline import on purpose: this module does not otherwise
            # import reasoning.py, and a module-level import would add an
            # orchestrator→reasoning edge for one constant; this runs once
            # per run, not per step.
            from paa.agents.reasoning import WORKSPACE_METADATA_KEY

            metadata[WORKSPACE_METADATA_KEY] = state.workspace_path
        return AgentContext(
            correlation_id=uuid.UUID(state.correlation_id),
            session_id=uuid.UUID(state.session_id) if state.session_id else None,
            modality=state.modality,
            permission_mode=await self._grant_bounded_mode(state),
            policy_profile=self._policy_profile,
            tokens_budget=profile.token_ceiling,
            metadata=metadata,
        )

    async def _grant_bounded_mode(self, state: TaskProjection) -> PermissionMode:
        """The live mode, bounded by the persisted grant's recorded posture.

        Spec §6.3 class 3's one missing guarantee (T-304's decision,
        landed as T-309): a resumed or redelivered lineage continues under
        its ORIGINAL grant, so a posture the grant's recorded
        ``scope.permission_mode`` denies stays denied even when the live
        policy now allows it — the run context mint is the seam that
        owns the bound (the gate's verdicts key off
        ``ctx.permission_mode``, and the dispatch view of the grant is the
        ledger's own truth, re-read here through the same
        ``_dispatch_mandate_seed`` every delegated dispatch reads).

        The bound is a grant-row ceiling, not an invented strictness
        order: when the live mode's grant-matrix row is covered by the
        recorded posture's row (``live.granted ⊆ recorded.granted``)
        the live mode wins — the CURRENT policy governs per-call
        enforcement, so a tightened live posture keeps refusing effects
        the old grant allowed (class 3's (b) leg) and an equal row (AUTO
        and ASK share theirs) is the same authority under a different
        gate policy. When the live row grants anything the recorded row
        does not, the recorded posture is minted — the run stays
        inside its original mandate, never wider. A grant without a
        recorded posture (pre-mandate lineage, absent key) leaves the live
        mode unchanged, the legacy shape.
        """
        seed = await self._dispatch_mandate_seed(uuid.UUID(state.correlation_id))
        if seed is None or seed.permission_mode is None:
            return self._mode
        return _grant_bounded_mode(self._mode, seed.permission_mode)

    def message(
        self, state: TaskProjection, ctx: AgentContext, intent: MessageType, payload: dict[str, Any]
    ) -> AgentMessage:
        return AgentMessage(
            task_id=ctx.task_id,
            correlation_id=ctx.correlation_id,
            session_id=ctx.session_id,
            sender=self.name,
            recipient=intent.value,
            intent=intent,
            payload=payload,
            recursion_depth=ctx.recursion_depth,
        )

    name = AgentRole.ORCHESTRATOR.value

    async def _check_policy(self, state: TaskProjection, ctx: AgentContext) -> TaskProjection:
        """Request clearance for a plan, through the facade (P1.2).

        The stage's body lives on the facade the host mints — the policy
        agent is host-side by design, and a pipeline only asks (ADR-0051).
        The private name is kept because the gate-identity tests call it
        directly on a parked lineage to assert the policy agent is not
        consulted while its question is open.
        """
        return await self._facade(ctx).check_policy(state)

    # -- delegation --------------------------------------------------------

    async def mediate_delegation(
        self,
        *,
        sender: str,
        target: str,
        intent: MessageType,
        payload: dict[str, Any],
        ctx: AgentContext,
    ) -> AgentResult[Any]:
        """Run one agent on another's behalf, under the graph invariants.

        This is the only path by which one agent can cause another to run, so
        it is the only place the depth, cycle and node bounds need enforcing.
        """
        agent = self._agents.get(target)
        if agent is None and target not in self._subagent_registry.ids():
            return AgentResult.failure(f"no agent registered under {target!r}")

        profile = MODALITY_PROFILES[ctx.modality]
        graph = self._delegations.graph_for(
            ctx.correlation_id,
            max_depth=profile.recursion_ceiling,
            max_nodes=profile.max_plan_nodes(),
        )
        child_ctx = ctx.child()
        edge = DelegationEdge(sender, target, child_ctx.task_id, child_ctx.recursion_depth)

        try:
            graph.propose(edge)
        except RecursionGuardError as exc:
            log.warning(
                "delegation.refused",
                sender=sender,
                target=target,
                reason=exc.message,
                cycle=exc.cycle,
            )
            # ADR-0041: the block emits the EXISTING STATE_ROLLBACK_TRIGGERED
            # (resumable ROLLED_BACK, never terminal) BEFORE returning the
            # failure — ledger-before-side-effect. Additive fields only
            # (reason/depth/ceiling alongside the recovery drift keys); the
            # full ADR-0008 key (attempt=0, discriminator naming sender/target/
            # depth) makes a redelivered block idempotent.
            await self.emit(
                ctx.correlation_id,
                EventType.STATE_ROLLBACK_TRIGGERED,
                session_id=ctx.session_id,
                payload={
                    "reason": "delegation_recursion_block",
                    "depth": exc.depth,
                    "ceiling": exc.ceiling,
                    "cycle": exc.cycle,
                    "sender": sender,
                    "target": target,
                },
                modality=ctx.modality,
                role=AgentRole.ORCHESTRATOR,
                attempt=0,
                discriminator=f"delegation-block:{sender}->{target}:depth{exc.depth}",
            )
            return AgentResult.failure(exc)

        decision: SubagentAssignment | DispatchRefusal | None = None
        budget_ledger: BudgetLedger | None = None
        slot_reserved = False
        # The reservation size the dispatcher will reserve for this child
        # (DispatchTask's default — a dispatch that cannot say what it costs
        # assumes the least it can defend), captured before the try so the
        # settle in the finally can convert an attested usage to the
        # ledger's unit on every exit path, including the ones that never
        # reach the dispatch call.
        steps_needed = 1
        # The single-slot collector the invocation path appends its
        # InvocationResult to, so the settle in the finally can read the
        # adapter's attested usage (C4 — see _attested_usage_steps).
        attestation: list[InvocationResult] = []
        try:
            manifest_id = self._delegation_manifest_id(target, agent)
            if manifest_id is None:
                return AgentResult.failure(
                    PaaError(
                        "delegation target has no registered subagent manifest",
                        target=target,
                    )
                )

            required = _AGENT_REQUIRED_CAPABILITIES.get(target, frozenset())
            policy_profile = _dispatch_policy_profile(ctx)
            # The dispatch mandate is built from the authoritative
            # persisted MANDATE_GRANTED head event, re-read from the
            # ledger (the truth) and intersected with the policy profile's
            # ceiling (spec §5.1); no grant = the legacy ceiling-only shape.
            seed = await self._dispatch_mandate_seed(ctx.correlation_id)
            budget_ledger = self._budget_ledger_for(ctx.correlation_id, seed)
            mandate = self._dispatch_mandate(
                policy_profile,
                seed,
                budget_ledger.remaining if budget_ledger is not None else None,
            )
            # Reserve-before-gate / release-on-refusal: the fan-out slot is
            # held across the awaited ASSIGNED emit (see _init_dispatch_lineage_state).
            live_before = self._live_delegated_children.get(ctx.correlation_id, 0)
            self._live_delegated_children[ctx.correlation_id] = live_before + 1
            slot_reserved = True
            decision = dispatch_subagent(
                DispatchTask(
                    task_id=str(child_ctx.task_id),
                    required_capabilities=required,
                    preferred_manifest_id=manifest_id,
                    steps_needed=steps_needed,
                    delegation_depth=child_ctx.recursion_depth,
                    delegated_children_so_far=live_before,
                ),
                self._subagent_registry,
                mandate,
                budget_ledger=budget_ledger,
                invocation_key=str(child_ctx.task_id),
                package_trust=self._package_trust_boundary,
            )
            if isinstance(decision, DispatchRefusal):
                await self.emit(
                    ctx.correlation_id,
                    EventType.SUBAGENT_DISPATCH_REFUSED,
                    session_id=ctx.session_id,
                    payload={
                        "v": 1,
                        "task_id": str(child_ctx.task_id),
                        "manifest_id": decision.manifest_id,
                        "reason": decision.reason,
                    },
                    modality=ctx.modality,
                    role=AgentRole.ORCHESTRATOR,
                    attempt=0,
                    discriminator=(
                        f"subagent-dispatch:{child_ctx.task_id}:refused"
                    ),
                )
                return AgentResult.failure(
                    PaaError(
                        "subagent dispatch refused",
                        reason=decision.reason,
                        manifest_id=decision.manifest_id,
                    )
                )

            winning = self._subagent_registry.get(decision.manifest_id)
            exercised = _exercised_child_authority(policy_profile, seed, winning)
            await self.emit(
                ctx.correlation_id,
                EventType.SUBAGENT_DISPATCH_ASSIGNED,
                session_id=ctx.session_id,
                payload={
                    "v": 1,
                    "task_id": str(child_ctx.task_id),
                    "manifest_id": decision.manifest_id,
                    "harness_kind": decision.harness_kind,
                    "mediation_mode": decision.mediation_mode,
                    "evidence_tier": decision.evidence_tier,
                    "expertise": decision.expertise,
                    "required_capabilities": sorted(required),
                    # Spec §5.1, additive keys only (every key above is
                    # unchanged for replay). budget_remaining_steps: the
                    # ledger's remaining view *after* this child's own
                    # reservation — total - committed charges - active
                    # reservations, this child's included (the reserve
                    # happened before launch). reserved_steps: this child's
                    # own steps_needed reservation. None when unbudgeted.
                    "budget_remaining_steps": (
                        budget_ledger.remaining if budget_ledger is not None else None
                    ),
                    "reserved_steps": steps_needed if budget_ledger is not None else None,
                    "delegated_write_domains": tuple(
                        sorted(exercised.child_write_domains)
                    ) if _delegated_domains_expressed(seed) else (),
                    "spend_enforcement": _journaled_spend_enforcement(
                        mandate, decision.harness_kind
                    ),
                    "spend_ceiling_usd": decision.enforcement.spend_ceiling_usd,
                },
                modality=ctx.modality,
                role=AgentRole.ORCHESTRATOR,
                attempt=0,
                discriminator=(
                    f"subagent-dispatch:{child_ctx.task_id}:assigned"
                ),
            )
            # Every child — external and internal alike — executes through
            # the host-side adapter registry (spec §5.2); the harness kind
            # decides which invocation record the run journals (§5.4/§5.5).
            if winning.harness_kind != "internal":
                return await self._invoke_external_child(
                    ctx=ctx, child_ctx=child_ctx, decision=decision,
                    manifest=winning, mandate=mandate, payload=payload, exercised=exercised,
                    attestation=attestation,
                )
            return await self._invoke_internal_child(
                ctx=ctx, child_ctx=child_ctx, decision=decision, manifest=winning, mandate=mandate,
                payload=payload, agent=agent, sender=sender, target=target, intent=intent,
                attestation=attestation,
            )
        finally:
            if isinstance(decision, SubagentAssignment):
                self._subagent_registry.release(decision.manifest_id)
                if budget_ledger is not None:
                    # C4 (INV-06 §(a)2/§(a)5): the settle consumes the
                    # adapter's attested usage when it attested one —
                    # converted to the ledger's unit by the
                    # attested-usage-settles-known-at-the-bound-v1 rule in
                    # _attested_usage_steps, never a raw token count (the
                    # ledger is a steps ledger; a token attestation is
                    # journal material). A child without an attestation —
                    # every external child today, and any invocation that
                    # never returned a result — settles as unknown usage:
                    # the reservation it launched under remains the charge
                    # (paa.agents.budget's unknown-usage rule).
                    budget_ledger.reconcile(
                        str(child_ctx.task_id),
                        _attested_usage_steps(attestation, steps_needed),
                    )
            # The fan-out slot is released on every terminal path — refusal,
            # failure and completion alike — but only when this call
            # reserved one: an exit before the increment (the missing
            # manifest refusal, a failed seed read) never held a slot, and
            # freeing one here would release a sibling's reservation.
            if slot_reserved:
                live = self._live_delegated_children.get(ctx.correlation_id, 0) - 1
                if live > 0:
                    self._live_delegated_children[ctx.correlation_id] = live
                else:
                    self._live_delegated_children.pop(ctx.correlation_id, None)
            graph.release(edge)

    # -- human gates -------------------------------------------------------

    async def open_gate(
        self, ctx: AgentContext, role: AgentRole, payload: dict[str, Any]
    ) -> TaskProjection:
        """Ask a human a question, and park the task on the answer.

        The one place a gate is opened. Both stages that can park — the
        context builder and the policy agent — come through here, so the
        identity of the question is minted in one place and the two sites
        cannot drift apart: a discriminator is what tells the ledger that
        two gate requests in one lineage are two *questions* and not one
        request delivered twice (ADR-0034).

        The event is written before the caller returns, and the projection it
        returns is the parked one — the caller does not have to re-read the
        lineage to learn that the task is now waiting for a human. The
        minting itself lives one door deeper — :meth:`open_gate_with_id` —
        so the orchestrator-backed :class:`OrchestratorGateSink` enters
        through the same single place and receives the discriminator the
        operator path answers, instead of a look-alike id minted at the
        seam (INV-05 §C2).
        """
        _, projection = await self.open_gate_with_id(ctx, role, payload)
        return projection

    async def open_gate_with_id(
        self, ctx: AgentContext, role: AgentRole, payload: dict[str, Any]
    ) -> tuple[str, TaskProjection]:
        """Open the gate and return the discriminator minted for its row.

        The one place a gate is opened — :meth:`open_gate` delegates here
        and :class:`OrchestratorGateSink` enters through this door, so
        every question's identity is minted here and nowhere else. The
        discriminator is computed before the emit from the answered-ordinal
        scheme (ADR-0034) and returned with the parked projection: a
        redelivery of an unanswered question re-mints the same
        discriminator, the ledger's idempotency key suppresses the
        duplicate row, and the caller that asked twice receives the same
        id.
        """
        questions = await self.gate_history(ctx.correlation_id)
        discriminator = self._gate_discriminator(questions, role)
        await self.emit(
            ctx.correlation_id,
            EventType.AWAITING_HUMAN_ATTESTATION,
            session_id=ctx.session_id,
            payload=payload,
            modality=ctx.modality,
            role=role,
            discriminator=discriminator,
        )
        return discriminator, await project(self._ledger, ctx.correlation_id)

    #: The private name the gate-identity tests call directly; the pipeline
    #: host protocol reaches for the public one (P1.2).
    _open_gate = open_gate

    async def gate_history(self, correlation_id: uuid.UUID) -> list[GateQuestion]:
        """Every human-gate question this lineage has asked, in order.

        A question is opened by an ``AWAITING_HUMAN_ATTESTATION`` event and
        answered by the ``HUMAN_GATE_CLEARED`` event that names it (the
        release carries the question's discriminator). A
        ``HUMAN_GATE_REJECTED`` event is a refusal: the lineage ends in
        ``BLOCKED``, which is terminal, so a rejected question never reaches
        a caller of this method.

        Read from the lineage rather than from the projection, because the
        projection cannot express the fact: ``apply_event`` clears
        ``awaiting_reason`` when a gate is cleared, and the phase is
        overwritten by whatever event comes next. The ledger is the truth and
        a projection is one view of it — and this question is about the
        *past* (has someone ruled?) rather than about the present state.

        Nothing in the automated path calls ``clear_human_gate``, so the
        answer can only be "a human has ruled" when a real caller did.
        """
        events = await self._ledger.read_correlation(correlation_id)
        questions: list[GateQuestion] = []
        for event in events:
            if event.event_type is EventType.AWAITING_HUMAN_ATTESTATION:
                questions.append(
                    GateQuestion(
                        role=event.agent_role or "",
                        discriminator=event.discriminator,
                        answered=False,
                        payload=event.payload,
                    )
                )
            elif event.event_type is EventType.HUMAN_GATE_CLEARED:
                index = _released_question(questions, event.discriminator)
                if index is not None:
                    questions[index] = replace(questions[index], answered=True)
        return questions

    @staticmethod
    def stage_question(
        questions: list[GateQuestion], role: AgentRole
    ) -> GateQuestion | None:
        """The question this stage asked most recently, if it asked one.

        Per *stage*, not per lineage: a stage's own question is the only one
        it may consult, and the answer to it is the only one that releases
        that stage. A lineage that asked two questions has one open at a
        time, and each stage must be able to tell which of them is its own.
        """
        for question in reversed(questions):
            if question.role == role.value:
                return question
        return None

    @staticmethod
    def _gate_discriminator(questions: list[GateQuestion], role: AgentRole) -> str:
        """The discriminator naming the question a stage is about to ask.

        The discriminator is the *request's identity*, and the ledger's
        idempotency key is ``correlation | event_type | attempt |
        discriminator`` (``ledger/events.py::compute_idempotency_key``). So
        the same request must always produce the same discriminator — or the
        ledger stops suppressing its redeliveries — and two different
        requests must never produce the same one — or the second is
        swallowed and the question is never asked.

        Without one, the two are the same key: a lineage that asked two
        questions had its second one dropped by the store, the projection
        never saw it, and the task carried on to commit with the second
        question unanswered. That is the defect ADR-0034 §6 records.

        The name is the stage that asks and the question's *ordinal* within
        that stage. The role is in the name because the role is the subject
        of the question: "is the context sufficient?" belongs to the context
        builder, "is this plan safe to run?" to the policy agent, and two
        stages asking at once are two different questions by construction.

        The ordinal counts the questions of that stage that have already been
        **answered**, not the ones that have been asked, and that is the
        whole trick:

        * a redelivery of a question nobody has answered yet is the *same*
          request — nothing has been answered, so the ordinal does not move,
          the key does not change, and the store suppresses the redelivery;
        * a genuinely new question can only be asked after the previous one
          was answered (a stage does not ask again while its question is
          open), so the ordinal has moved and the new question is a
          *different* request with a different key.

        Counting the questions *asked* instead would break the first rule: a
        redelivery would be recorded as a second, different question, and
        the audit trail would show one human being asked the same thing
        twice.
        """
        answered = sum(1 for q in questions if q.role == role.value and q.answered)
        return f"{_GATE_DISCRIMINATOR_PREFIX}:{role.value}:{answered + 1}"

    async def clear_human_gate(
        self,
        correlation_id: CorrelationId | uuid.UUID,
        *,
        approved: bool,
        resume_phase: TaskPhase | None = None,
        note: str | None = None,
        approver: Mapping[str, str] | None = None,
        authenticated_principal: str | None = None,
    ) -> TaskProjection:
        """Record a human's decision on a parked task.

        ``approver`` is ``{"kind": ..., "id": ...}`` as *asserted* by the
        caller. It is recorded as ``approver_asserted`` with
        ``approver_self_asserted: True`` and is not authentication. When
        ``authenticated_principal`` is provided (for example the API's shared
        bearer-token principal), it is recorded separately so the audit trail
        distinguishes the authenticated caller from the self-asserted body
        approver. When omitted these keys are absent, as in older events.

        Only a real caller reaches this. Nothing in the automated path can
        clear its own gate, which is what makes ``AWAITING_HUMAN_ATTESTATION``
        meaningful.

        The release names the question it answers — it carries that
        question's discriminator — so a lineage that asked two questions
        says which one the human ruled on. Without the name, "the gate" is
        ambiguous as soon as a second question is asked, and a release would
        answer whichever question happened to be last.

        A lineage holds at most one *open* question at a time — a stage does
        not ask again while its question is open — so the release answers the
        open one. If the projection says the task is waiting but the lineage
        holds no open question, the release is refused: there is no gate to
        clear, and inventing one would be a lie the ledger would record.

        The resume phase is the phase the task was working towards when it
        parked, unless the caller says otherwise: the context builder parks
        during hydration, so its task resumes at ``PLANNING``, and the
        policy agent parks during the review, so its task resumes at
        ``EXECUTING``. That is the release path agreeing with the phase map
        in ``ledger/replay.py`` instead of asserting a phase the task had
        not reached.

        A release that leaves the task open also re-admits it (#206): the
        lineage is re-queued onto the ``orchestrator:core`` stream through
        the same guarded primitive the boot sweep uses, so a queue-driven
        daemon resumes the task without a human running ``paa run`` or
        restarting the process. A rejection ends the lineage (``BLOCKED``
        is terminal) and re-queues nothing; with no queue wired the release
        is an event and nothing more — the explicit run doors remain the
        only resume path. See :meth:`_readmit_lineage`.
        """
        asserted: dict[str, str] | None = None
        if approver is not None:
            asserted = {
                "kind": str(approver.get("kind") or "").strip(),
                "id": str(approver.get("id") or "").strip(),
            }
            if not all(asserted.values()):
                raise PaaError("an asserted approver needs a non-empty kind and id")

        state = await project(self._ledger, correlation_id)
        if state.phase is not TaskPhase.AWAITING_HUMAN:
            raise PaaError(
                "task is not awaiting human attestation",
                correlation_id=str(correlation_id),
                phase=state.phase.value,
            )

        cid = uuid.UUID(str(correlation_id))
        questions = await self.gate_history(cid)
        question = next((q for q in reversed(questions) if not q.answered), None)
        if question is None:
            # The projection says the task is waiting, but the lineage holds
            # no open question. Refuse rather than release a gate nobody
            # asked for.
            raise PaaError(
                "task is not awaiting human attestation",
                correlation_id=str(correlation_id),
                phase=state.phase.value,
            )

        principal = authenticated_principal.strip() if authenticated_principal else None
        phase = resume_phase or _GATE_RESUME_PHASES.get(question.role, TaskPhase.EXECUTING)
        await self.emit(
            cid,
            EventType.HUMAN_GATE_CLEARED if approved else EventType.HUMAN_GATE_REJECTED,
            session_id=uuid.UUID(state.session_id) if state.session_id else None,
            payload={
                "resume_phase": phase.value,
                "note": note,
                "gate": question.discriminator,
                "gate_role": question.role,
                **(
                    {"approver_asserted": asserted, "approver_self_asserted": True}
                    if asserted
                    else {}
                ),
                **({"authenticated_principal": principal} if principal else {}),
            },
            modality=state.modality,
            role=AgentRole.ORCHESTRATOR,
            attempt=state.attempts,
            discriminator=question.discriminator,
        )
        released = await project(self._ledger, correlation_id)
        # The release is the ledger's truth; the re-queue below is derived
        # state, and the order is the invariant (event first, side effect
        # second). Only an open lineage has work left to re-admit: a refusal
        # — or a caller-pinned terminal resume phase — ends it here.
        if not released.is_terminal:
            await self._readmit_lineage(released, gate=question.discriminator)
        return released

    async def _readmit_lineage(self, released: TaskProjection, *, gate: str | None) -> None:
        """Re-queue a gate-released lineage so an ambient daemon resumes it.

        #206's defect was this method's absence: the daemon's only work
        intake is the ``orchestrator:core`` stream (``daemon.py``'s claim
        loop), and the message that carried a task in is acked the moment
        the run parks — a run that parks on ``AWAITING_HUMAN`` returns
        *normally*, so the ack always fires. ``HUMAN_GATE_CLEARED`` recorded
        the human's ruling but nothing turned the release back into work,
        and a gate-cleared task sat at its resume phase until a human ran
        ``paa run`` or the daemon restarted (the boot sweep re-queues open
        lineages).

        This is the second half of the release contract, and it mirrors the
        boot sweep's own re-queue (``ledger/recovery.py``'s ``_requeue``):
        the payload is the same shape minus ``recovered`` — a gate release
        is a human's decision, not a crash — plus the ``gate`` discriminator
        naming the question that was answered, so an operator reading the
        queue knows which ruling re-admitted the lineage.

        The primitive is ``requeue_if_absent`` (T-306, both shipped
        backends): a lineage a *still-live* message already drives is not
        given a second one, which is what keeps a release that races a
        redelivery from driving the task twice. A requeuer without the
        guarded method — a test double; the ``Requeuer`` protocol only
        promises ``enqueue`` — keeps the raw enqueue contract, the same
        fallback the boot sweep keeps. Failure is logged and non-fatal: the
        ledger already holds the release, and the next boot sweep re-derives
        the message (``recovery.py``'s own documented safety net).

        A queue-less orchestrator — no backend wired, most unit-test and
        hand-wired constructions — reads nothing here: the release is a
        no-op beyond the event, and the explicit run doors (``paa run``,
        API ``run:true``) remain the only resume path.
        """
        if self._queue is None:
            return
        from paa.storage.queue.base import StreamName

        payload: dict[str, Any] = {
            "correlation_id": released.correlation_id,
            "resume_phase": released.phase.value,
            "resume_step_index": released.current_step_index,
            "gate": gate,
        }
        if released.session_id:
            payload["session_id"] = released.session_id
        # ``Any`` on purpose: the queue is injected untyped, and the guarded
        # form is an optional capability resolved structurally — the same
        # probe the boot sweep uses (``ledger/recovery.py``), so an
        # enqueue-only test double falls back to the raw contract instead of
        # an isinstance against a queue class this module stays decoupled
        # from.
        queue: Any = self._queue
        requeue_if_absent: Any = getattr(queue, "requeue_if_absent", None)
        try:
            if requeue_if_absent is not None:
                message = await requeue_if_absent(
                    StreamName.ORCHESTRATOR_CORE, payload,
                    correlation_id=released.correlation_id,
                )
                if message is None:
                    log.info(
                        "orchestrator.gate_requeue_suppressed",
                        correlation_id=released.correlation_id,
                        reason="a live queue message already drives this lineage",
                    )
                    return
            else:
                await queue.enqueue(
                    StreamName.ORCHESTRATOR_CORE, payload,
                    correlation_id=released.correlation_id,
                )
        except Exception as exc:
            log.error(
                "orchestrator.gate_requeue_failed",
                correlation_id=released.correlation_id,
                error=str(exc),
            )
            return
        log.info(
            "orchestrator.gate_requeued",
            correlation_id=released.correlation_id,
            gate=gate,
        )

    async def record_correction(
        self, correlation_id: CorrelationId | uuid.UUID, correction: str
    ) -> None:
        """Log a user correction — the primary signal the reflection engine reads."""
        state = await project(self._ledger, correlation_id)
        await self.emit(
            uuid.UUID(str(correlation_id)),
            EventType.USER_CORRECTION,
            payload={"correction": correction},
            modality=state.modality,
            role=AgentRole.ORCHESTRATOR,
            attempt=state.user_corrections,
        )

    # -- boot --------------------------------------------------------------

    async def boot(self) -> Any:
        """Run crash recovery before accepting new work.

        Called once at startup. Deliberately ignores any queue state: the
        ledger is authoritative and the queue may have lost messages
        (RFC §17.4).
        """
        if self._recovery is None:
            return None
        report = await self._recovery.boot_sweep()
        log.info("orchestrator.boot_recovery", **report.summary())
        return report

    async def run_allocation(
        self, *, limit: int = 25, settings: AllocatorSettings | None = None
    ) -> AllocationResult:
        """Run one attention-allocation pass and return its result.

        PLAN:integration-fix:P007 (ADR-0036) — the only orchestrator
        callsite for the allocator. The loop itself lives in
        :mod:`paa.context.allocator` (claim ``workers:alloc``, score via
        the ADR-0012 formula, ledger event before notify, ack after
        persist); this method is its wiring: the store is the
        orchestrator's ledger, the settings are the process
        `AllocatorSettings`, and the imports are lazy so the orchestrator
        keeps no queue/allocator/settings import at module scope (the queue
        may be absent entirely, which the allocator treats as an underfed
        no-op). Placed at the end of the class: a new method mid-file would
        shift every `orchestrator.py:<line>` citation below it.

        Never blocks the gatherer: it claims, scores, emits, and returns
        an `AllocationResult` (``outcome`` is ``"disabled"`` when the
        operator has not enabled the loop, ``"underfed"`` when there is
        nothing to decide, else ``"allocated"``). The gatherer compiles
        packets with or without this method ever running. The ``settings`` arg wins.
        """
        from paa.config import get_settings
        from paa.context.allocator import allocate_attention

        return await allocate_attention(
            self._queue,
            self._ledger,
            settings=settings if settings is not None else get_settings().allocator,
            limit=limit,
        )

    # -- dispatch authority (spec §5.1) ------------------------------------
    #
    # These five methods and the module-level mandate view below sit at the
    # file's tail on purpose — the same reason the second TYPE_CHECKING
    # block does: docs/ cites orchestrator.py:<line> over a hundred times,
    # and content above this point is pinned by the docs-references lock.
    # The dispatch authority itself is per-lineage state derived from the
    # authoritative persisted mandate: the seed is the MANDATE_GRANTED
    # payload's dispatch view, resolved once per correlation (the head
    # event never changes, so the cache cannot go stale); the budget ledger
    # enforces that grant's step budget across the lineage's delegations;
    # the live-children count feeds the grant's max_delegated_children
    # bound. All three are in-process v1 state — reservations are not
    # journaled in this wave — created with a run and discarded with it.

    def _init_dispatch_lineage_state(self) -> None:
        """Create the per-lineage dispatch state the run will populate.

        The fan-out counter's ordering invariant: a delegated child's slot
        is *reserved* (incremented) before its dispatch gate reads the
        count and released on every terminal path — refusal, failure and
        completion alike. Reserving only after the awaited ASSIGNED emit
        left a window in which a second concurrent mediate_delegation read
        a stale count, and two children both passed one grant's
        ``max_delegated_children`` bound.
        """
        self._dispatch_mandates: dict[uuid.UUID, _PersistedMandate | None] = {}
        self._budget_ledgers: dict[uuid.UUID, BudgetLedger] = {}
        self._live_delegated_children: dict[uuid.UUID, int] = {}

    def _discard_dispatch_lineage_state(self, correlation_id: uuid.UUID) -> None:
        """Drop one finished lineage's dispatch state, with the graph."""
        self._dispatch_mandates.pop(correlation_id, None)
        self._budget_ledgers.pop(correlation_id, None)
        self._live_delegated_children.pop(correlation_id, None)
        # Issue #412: the worker's per-lineage scratch jail rides the same
        # discard — the run that owned this lineage is over, so the fallback
        # jail a workspace-less step ran in goes with the rest of the
        # per-lineage state instead of living in ``WorkerCell._scratch`` (and
        # on disk) for the process lifetime. This is the *closing* half of
        # the seam: the run's opening retain is ``_retain_worker_scratch``,
        # taken at the run door's start, so the release below also drops the
        # mid-run protection it armed. The worker is reached through
        # the registry and checked by type because a host may register any
        # Agent under ``worker`` (the fakes in this module's own tests do),
        # and only the WorkerCell owns scratch to release; the inline import
        # mirrors ``_context_for``'s, keeping this module free of a
        # module-scope edge to reasoning.py for one seam.
        from paa.agents.reasoning import WorkerCell

        worker = self._agents.get("worker")
        if isinstance(worker, WorkerCell):
            worker.release_scratch(str(correlation_id))

    async def _dispatch_mandate_seed(
        self, correlation_id: uuid.UUID
    ) -> _PersistedMandate | None:
        """The lineage's persisted mandate as the dispatch view (spec §5.1).

        The grant is the lineage's head event, so the first
        ``MANDATE_GRANTED`` carries the authority every delegated dispatch
        under this correlation must run inside — the same read-back rule
        the runtime's recorded-pipeline scope uses, applied to dispatch:
        the ledger is the truth, so a dispatch after a restart is the
        dispatch the mandate says it is. Resolved once per correlation and
        cached (the head event is immutable, so the cache cannot drift);
        ``None`` is cached too, for the lineage submitted without a grant.
        """
        if correlation_id in self._dispatch_mandates:
            return self._dispatch_mandates[correlation_id]
        seed: _PersistedMandate | None = None
        for event in await self._ledger.read_correlation(correlation_id):
            if event.event_type is not EventType.MANDATE_GRANTED:
                continue
            seed = _persisted_dispatch_mandate(event.payload)
            break
        self._dispatch_mandates[correlation_id] = seed
        return seed

    def _budget_ledger_for(
        self, correlation_id: uuid.UUID, seed: _PersistedMandate | None
    ) -> BudgetLedger | None:
        """The grant's step-budget ledger, created on first bounded need.

        ``None`` when the persisted grant carries no step budget: the
        lineage is unbudgeted and dispatch runs under the named
        ``internal-unbudgeted-compat-v1`` rule (external rows refuse with
        ``BUDGET_MISSING`` in the dispatcher). One ledger per correlation,
        so every delegated dispatch of the lineage draws on the same
        grant — the reserve-before-launch rule is what keeps two
        concurrent children from spending the same remaining steps.
        """
        if seed is None or seed.budget is None:
            return None
        from paa.agents.budget import BudgetLedger

        ledger = self._budget_ledgers.get(correlation_id)
        if ledger is None:
            ledger = BudgetLedger(total_steps=seed.budget)
            self._budget_ledgers[correlation_id] = ledger
        return ledger

    def _dispatch_mandate(
        self,
        policy_profile: PolicyProfile,
        seed: _PersistedMandate | None,
        budget_remaining: int | None,
    ) -> DispatchMandate:
        """Build the dispatcher's mandate: persisted grant ∩ profile ceiling.

        The §5.1 intersection (:func:`paa.agents.dispatch.intersect_authority`):
        the persisted mandate's delegated domains and capabilities govern
        when the grant expresses them, the policy profile's write ceiling
        bounds them, and the result can only narrow the parent. A lineage
        with no persisted mandate (or one granted before delegation
        existed) dispatches under the profile ceiling alone — the legacy
        write-scope shape, kept behind its own named rule
        ``internal-profile-ceiling-compat-v1`` (distinct from the budget
        rule ``internal-unbudgeted-compat-v1``, which governs the
        ``budget_remaining=None`` case) so existing behaviour is unchanged.

        A grant that names delegated domains but no capabilities delegates
        to nothing capable, fail-closed: the empty capability set is the
        mandate scope's own "delegates no capabilities" (spec §5.1), so
        the dispatcher refuses every capability-bearing manifest rather
        than guessing a set the grant never wrote.

        An expressed grant whose domains the ceiling intersects to empty
        keeps its delegation gates: the mandate carries
        ``delegated_write_domains_expressed`` from the grant's own word,
        so the dispatcher gates on the *expressed* authority even when
        the intersection emptied it — fail-closed on expressed facts,
        never silently the legacy shape.
        """
        from paa.agents.dispatch import SpendAuthority, intersect_authority

        if seed is None:
            return DispatchMandate(
                policy=policy_profile,
                allowed_write_scope=_profile_write_ceiling(policy_profile),
                budget_remaining=budget_remaining,
            )
        parent_write_domains = _expressed_parent_domains(seed)
        authority = intersect_authority(
            parent_write_domains=parent_write_domains,
            parent_capabilities=_expressed_parent_capabilities(seed),
            ceiling_write_domains=_profile_write_ceiling(policy_profile),
        )
        known_spend = {authority_.value for authority_ in SpendAuthority}
        return DispatchMandate(
            policy=policy_profile,
            allowed_write_scope=authority.write_domains,
            budget_remaining=budget_remaining,
            delegated_write_domains=(
                authority.write_domains
                if parent_write_domains is not None
                else frozenset()
            ),
            delegated_write_domains_expressed=parent_write_domains is not None,
            delegated_capabilities=authority.capabilities,
            max_delegated_children=seed.max_delegated_children,
            max_delegation_depth=seed.max_delegation_depth,
            child_wall_clock_seconds=seed.child_wall_clock_seconds,
            child_token_budget=seed.child_token_budget,
            spend_ceiling_usd=seed.spend_ceiling_usd,
            spend_enforcement=(
                SpendAuthority(seed.spend_enforcement)
                if seed.spend_enforcement in known_spend
                else SpendAuthority.UNAVAILABLE
            ),
            spawn_children=seed.spawn_children,
            max_retries=seed.max_retries,
            resume_policy=seed.resume_policy,
            expires_at=seed.expires_at,
            session_id=seed.session_id,
        )

    # -- external child invocation (W2, interop spec §5.2/§5.4) --------------
    #
    # This block sits at the class tail on purpose — the same reason the
    # dispatch-authority block above does: docs/ cites orchestrator.py:<line>
    # over a hundred times, and content above this point is pinned by the
    # docs-references lock. The host-side adapter registry (keyed by the
    # frozen protocol's AdapterKind), the env-release and workspace seams,
    # and the child-lifecycle journaling live here, built against
    # paa.agents.invocation and never widening it.

    #: The host-side adapter registry, keyed by AdapterKind (spec §5.2).
    #: ``None`` = not built yet; :meth:`_adapter_registry` builds it on the
    #: first external child and :meth:`register_adapter` — the host and test
    #: injection seam — populates it eagerly.
    _subagent_adapters: dict[AdapterKind, SubagentAdapter] | None = None

    #: The adapter factory registry, keyed by AdapterKind — for kinds whose
    #: adapter is per-invocation state. The internal adapter wraps one agent
    #: under one host-minted child context (one adapter per invocation), so
    #: its registry row holds a *factory* the orchestrator calls with the
    #: pieces it already holds at the invocation moment; a static instance
    #: slot for INTERNAL would be a permanent placeholder (there is no
    #: stateless internal adapter to put in it).
    _subagent_adapter_factories: dict[
        AdapterKind, Callable[..., SubagentAdapter]
    ] | None = None

    def register_adapter_factory(
        self, kind: AdapterKind, factory: Callable[..., SubagentAdapter]
    ) -> None:
        """Register (or replace) the factory that builds one kind's adapter.

        The composition root's — and a test's — injection seam for
        per-invocation adapters, the factory-shaped twin of
        :meth:`register_adapter`. The factory is called with the invocation
        pieces the orchestrator already holds (for INTERNAL: the child
        agent, the child context, and the delegating sender/intent/payload)
        and must return an object carrying ``invoke``; a factory that is
        not callable is refused at the seam — a registry row that cannot
        build an executor is the same lie one layer earlier that the
        manifest registry refuses.
        """
        if not callable(factory):
            raise PaaError(
                "an adapter factory must be callable",
                adapter_kind=kind.value,
            )
        registry = self._subagent_adapter_factories
        if registry is None:
            registry = {}
            self._subagent_adapter_factories = registry
        registry[kind] = factory

    def _adapter_factory_for(
        self, kind: AdapterKind
    ) -> Callable[..., SubagentAdapter] | None:
        """The factory for one harness kind, or ``None`` when none serves it.

        A registered factory wins; the INTERNAL kind falls back to the
        built-in factory from ``paa.agents.internal_adapter`` — the
        reviewed in-process path, behind the frozen protocol since W2 —
        so production internal children need no eager registration.
        """
        from paa.agents.invocation import AdapterKind

        registered = self._subagent_adapter_factories
        if registered is not None and kind in registered:
            factory: Callable[..., SubagentAdapter] | None = registered[kind]
            return factory
        if kind is AdapterKind.INTERNAL:
            return _internal_adapter_factory()
        return None

    def register_adapter(self, kind: AdapterKind, adapter: SubagentAdapter) -> None:
        """Register (or replace) the adapter that executes one harness kind.

        The composition root's — and a test's — injection seam for
        stateless external adapters (the ACP and COMMAND adapters are
        frozen values over injected collaborators and slot in directly);
        a per-invocation adapter — the internal one, which wraps one agent
        under one child context — registers through
        :meth:`register_adapter_factory` instead. A registered adapter
        takes precedence over the lazy defaults for the rest of the
        process. An adapter that does not carry ``invoke`` is refused at
        the seam: a registry row that cannot execute the protocol is a lie
        one layer earlier than the one the manifest registry refuses.
        """
        if not callable(getattr(adapter, "invoke", None)):
            raise PaaError(
                "an adapter must implement the SubagentAdapter protocol (invoke)",
                adapter_kind=kind.value,
            )
        registry = self._subagent_adapters
        if registry is None:
            registry = {}
            self._subagent_adapters = registry
        registry[kind] = adapter

    async def _adapter_registry(self) -> dict[AdapterKind, SubagentAdapter]:
        """The adapter registry, built on first use.

        Two concurrent external invocations can race the build; both builds
        are deterministic (frozen adapter values over the same
        collaborators), so the race costs a duplicate build, never a wrong
        dispatch.
        """
        if self._subagent_adapters is None:
            self._subagent_adapters = await self._build_adapter_registry()
        return self._subagent_adapters

    async def _build_adapter_registry(self) -> dict[AdapterKind, SubagentAdapter]:
        """The v1 registry: two external adapters; INTERNAL rides factories.

        ACP and COMMAND pre-register here — ACP through the mediated client
        factory (its permission policy is the fail-closed default posture:
        unattended asks are denials, and operator allow-rules are a later
        wave's configuration seam), COMMAND through the sandbox the factory
        selects, executing recorder-mediated: the slot's adapter carries a
        :class:`~paa.recorder.core.RecorderCore` built over that same
        sandbox with the runtime's home as its record root (the T3 wiring
        W2-IMPL-04's recorder seam was built for — every delegated command
        child runs under the live SandboxSession with the flight record and
        observe bundle behind it, and the binding's own evidence cap stays
        the authority on what tier a row may attest). The sandbox is built
        lazily on the first external child, so a host that never dispatches
        externally never pays for a backend probe; a backend that cannot
        be established leaves the external slots on the refusing
        placeholder (``ADAPTER_NOT_REGISTERED``) — fail-closed, never a
        weaker fallback.

        INTERNAL holds no instance slot: its adapter is per-invocation by
        design (constructed around one agent, one child context, one
        sender/intent/payload), so the registry row is a *factory* —
        :meth:`register_adapter_factory` (host/test seam) or the built-in
        ``paa.agents.internal_adapter`` factory — and the internal path in
        :meth:`mediate_delegation` builds its adapter per invocation. One
        execution path, no permanent placeholder in the instance registry.
        """
        from paa.agents.invocation import AdapterKind

        registry: dict[AdapterKind, SubagentAdapter] = {}
        sandbox = await _external_child_sandbox()
        if sandbox is None:
            registry[AdapterKind.ACP] = _UnregisteredAdapter(
                AdapterKind.ACP, "no containment backend could be established"
            )
            registry[AdapterKind.COMMAND] = _UnregisteredAdapter(
                AdapterKind.COMMAND, "no containment backend could be established"
            )
            return registry
        from paa.agents.acp_adapter import (
            AcpSubagentAdapter,
            make_acp_client_factory,
        )
        from paa.agents.command_adapter import CommandSubagentAdapter
        from paa.coder.permissions import ToolPermissionPolicy
        from paa.config import get_settings
        from paa.recorder.core import RecorderCore
        from paa.thread.harness_runner import HarnessRunner

        policy = ToolPermissionPolicy()
        registry[AdapterKind.ACP] = AcpSubagentAdapter(
            sandbox=sandbox,
            policy=policy,
            ledger=self._ledger,
            client_factory=make_acp_client_factory(policy, self._ledger),
            runner=HarnessRunner(sandbox=sandbox),
        )
        # The T3 wiring (INV-07; the CONTRACT line W2-IMPL-04 posted): the
        # command slot's recorder is built over the very sandbox this
        # registry selected — one containment backend, no second instance
        # with its own isolation facts — with the runtime's home as the
        # record root. ``get_settings()`` is the runtime's own default
        # settings source (Runtime.build resolves ``settings or
        # get_settings()``); a composition root that hands Runtime a
        # different Settings object owns forwarding it here — the same
        # settings-source discipline runtime.py's F13 records. The adapter
        # keeps tier honesty: the recorder-mediated execution raises the
        # evidence ceiling for a capped binding, never the attestation.
        command_recorder = RecorderCore(sandbox, home=get_settings().home)
        registry[AdapterKind.COMMAND] = CommandSubagentAdapter(
            sandbox=sandbox,
            recorder=command_recorder,
            runner=HarnessRunner(sandbox=sandbox, recorder=command_recorder),
        )
        return registry

    async def _adapter_for(self, kind: AdapterKind) -> SubagentAdapter:
        """The adapter for one harness kind, or the refusing placeholder."""
        registry = await self._adapter_registry()
        adapter = registry.get(kind)
        if adapter is None:
            return _UnregisteredAdapter(kind, "ChiefOrchestrator.register_adapter")
        return adapter

    def _delegation_manifest_id(self, target: str, agent: Agent | None) -> str | None:
        """The manifest one delegation target addresses.

        A registered Python agent addresses the manifest bound to it at
        registration; a target that is not a Python agent addresses an
        external manifest by its own registry id — the subagent registry is
        the authority for external rows. ``None`` = the target has no
        manifest at all, and the caller refuses.
        """
        bound = self._agent_manifest_ids.get(target)
        if bound is not None:
            return bound
        if agent is None and target in self._subagent_registry.ids():
            return target
        return None

    @staticmethod
    def _release_env_for(manifest: SubagentManifest) -> dict[str, str]:
        """The host-filtered child environment, exactly as wide as declared.

        The manifest's ``env_allowlist`` is names-only (the thread harness
        registry enforces the shape at registration); the host resolves
        those names from its own environment and releases nothing else —
        values never come from the payload, the model or the caller, and a
        name the host does not hold is simply absent. The adapters forward
        this verbatim or not at all; neither can widen it.
        """
        import os

        return {
            name: os.environ[name]
            for name in sorted(manifest.env_allowlist)
            if name in os.environ
        }

    @staticmethod
    def _child_workspace_of(ctx: AgentContext) -> str:
        """The declared workspace an external child runs jailed in, or ``""``.

        The workspace travels the same seam the worker's does — the task's
        projected workspace path, carried on ``AgentContext.metadata`` and
        copied by ``AgentContext.child()``. An external child without one is
        refused by the adapters: no workspace, no honest containment story.
        """
        from paa.agents.reasoning import WORKSPACE_METADATA_KEY

        declared = ctx.metadata.get(WORKSPACE_METADATA_KEY)
        if isinstance(declared, str) and declared.strip():
            return declared
        return ""

    async def _child_task_prompt(
        self, payload: dict[str, Any], ctx: AgentContext
    ) -> str:
        """The bounded instruction one external child is driven with.

        The child's work order, not an authority grant — the context the
        adapters receive is host-minted around it. Composed from three
        ingredients, so an external child starts with the context an
        internal stage would instead of a bare goal string:

        1. the delegation payload's ``goal`` (the canonical JSON of the
           payload, bounded, when it carries none — the legacy fallback,
           unchanged);
        2. the lineage's hydrated context packet
           (:meth:`_child_context_packet`) — the *same* ``CONTEXT_HYDRATED``
           material the in-process planner's message carries
           (``pipelines/builtin.py`` sends ``state.context_packet`` as the
           planner's ``context``), rendered through
           :func:`_child_packet_lines`;
        3. a bounded recall over the memory hub for the goal
           (:meth:`_child_recalled_facts`), rendered through
           :func:`_child_fact_lines`.

        No parent session turns are attached — the packet carries what the
        gatherer selected, and transcript reach is deliberately not invented
        here. Everything is bounded and deterministic: the packet renders at
        most :data:`_CHILD_PACKET_ELEMENTS` elements of at most
        :data:`_CHILD_ELEMENT_CHARS` chars, the recall at most
        :data:`_CHILD_RECALL_FACTS` facts, and the composed prompt at most
        :data:`_CHILD_PROMPT_CHARS` chars. A lineage with no packet and no
        recalled facts degrades to the bare goal — the pre-context shape,
        honestly, not a padded imitation of it.
        """
        goal = payload.get("goal")
        goal_text = goal.strip() if isinstance(goal, str) else ""
        if not goal_text:
            from paa.ledger.events import canonical_json

            return canonical_json(payload)[:_CHILD_PROMPT_CHARS]
        packet = await self._child_context_packet(ctx)
        packet_lines = _child_packet_lines(packet)
        fact_lines = _child_fact_lines(await self._child_recalled_facts(goal_text), packet_lines)
        if not packet_lines and not fact_lines:
            return goal_text
        sections = [goal_text]
        if packet_lines:
            sections.append(
                "PARENT CONTEXT (the lineage's hydrated context packet, top "
                f"{_CHILD_PACKET_ELEMENTS} elements):\n"
                + "\n".join(f"- {line}" for line in packet_lines)
            )
        if fact_lines:
            sections.append(
                "RECALLED MEMORY (the memory hub's bounded recall for the "
                f"goal, top {_CHILD_RECALL_FACTS} facts):\n"
                + "\n".join(f"- {line}" for line in fact_lines)
            )
        return "\n\n".join(sections)[:_CHILD_PROMPT_CHARS]

    async def _child_context_packet(self, ctx: AgentContext) -> dict[str, Any] | None:
        """The lineage's hydrated context packet, as the planner's stage reads it.

        ``state.context_packet`` is the ``CONTEXT_HYDRATED`` payload the
        pipeline journaled — one source for the internal planner's message
        and the external child's prompt, so the two cannot drift apart in
        what they know. A lineage that never hydrated (SIMPLE modality, a
        hand-driven delegation) carries ``None``, and the caller degrades
        honestly.

        Degrade, never raise — the rule the recall rung below states, for
        the read it guards: this projection is a ledger read awaited after
        the ``SUBAGENT_CHILD_STARTED`` row is journaled and outside the
        adapter try that writes the terminal fate, so an outage here would
        refuse the delegation with a started row and no terminal fate — the
        exact outcome the guarded rungs exist to prevent. A read that
        fails costs the prompt its packet section, never the delegation
        its child.
        """
        from paa.models.base import redact

        try:
            state = await self.project(ctx.correlation_id)
        except Exception as exc:
            log.warning("orchestrator.child_packet_degraded", error=redact(str(exc)))
            return None
        packet = state.context_packet
        if isinstance(packet, dict):
            return packet
        return None

    async def _child_recalled_facts(self, goal: str) -> list[Fact]:
        """A bounded recall over the memory hub for one goal.

        The coder's door, not a second ladder: resolve the goal as an
        entity first, then fall back to the keyword text search — the same
        :class:`~paa.memory.facts.FactRepository` rungs ``recall_facts``
        walks, with confidence decayed at read time. No vector fallback and
        no retention touch: the vector tier is the coder tool's model-facing
        luxury, while this recall composes a prompt the adapter may still
        refuse to deliver, and touching ``last_queried_at`` for facts a
        child may never read would reset decay clocks for unread facts
        (the REV R-W2-001 rule the context builders follow).

        Degrade, never raise: a repository outage costs the prompt its fact
        section, never the delegation its child. ``None`` — no injected
        repository — is an unwired hub, and costs the same section.
        """
        repository = self._fact_repository
        if repository is None:
            return []
        from paa.models.base import redact

        try:
            entity = await repository.resolve_entity(goal)
            if entity is not None:
                facts = await repository.query_facts(
                    entity_id=entity.id, limit=_CHILD_RECALL_FACTS
                )
            else:
                facts = await repository.search_facts_by_text(
                    goal, limit=_CHILD_RECALL_FACTS
                )
        except Exception as exc:
            log.warning("orchestrator.child_recall_degraded", error=redact(str(exc)))
            return []
        return facts[:_CHILD_RECALL_FACTS]

    async def _link_child_thread(
        self,
        ctx: AgentContext,
        manifest: SubagentManifest,
        *,
        workspace: str,
    ) -> str | None:
        """Open or reuse the thread a delegated external child runs under (#300).

        The reuse rule: a thread whose record carries the parent task's
        correlation id and the manifest's binding is reused — one thread per
        (task lineage, harness) pair — and only when none exists is one
        minted, with the task lineage named as the parent so the engine's
        own journaling links both lineages (``THREAD_LINKED_TO_TASK``).
        An external manifest always names a binding (ADR-0059's own
        registration rule), so the harness filter is never skipped here.

        Degrade-never-raise, by contract: the link enriches the child
        lifecycle, it never gates it. Any refusal the engine raises — an
        unverified or unknown binding (the same
        ``get_binding(..., require_verified=True)`` gate the adapter is
        about to refuse on, a declared workspace directory that does not
        exist, a thread file the reuse scan cannot read) — is logged and
        the child proceeds unlinked, exactly the pre-#300 shape, with the
        adapter's own refusal still journaled as the FAILED fate it is
        through the try below. The alternative — letting the refusal
        escape — would break the method's own invariant (a STARTED row and
        exactly one terminal row per child) over bookkeeping the child can
        run without. Cancellation is not degraded:
        :exc:`asyncio.CancelledError` is a ``BaseException`` and never
        enters the guard, so a parent cancellation unwinds as before.

        The mint runs *before* the STARTED row (not after it) so that row
        can carry the linked ``thread_id`` — the review's own contract —
        and the terminal rows repeat it; the thread's own rows are
        ledger-first inside the engine, so a crash between the mint and
        the STARTED row leaves an attributable linked lineage, not a
        silent one.

        The minted thread's mandate is stamped with the policy the
        delegation actually runs under, never ``PolicySettings()``'s
        defaults: the mode is the delegation's own — the grant-bounded
        permission mode on the context, the same mode the child's gates
        read — over the profile the run carries. A profile whose implied
        mode no longer matches the bounded mode (a resumed lineage whose
        recorded posture tightened below the profile's) is dropped
        rather than constructed: the mode is the grant truth the
        mandate's policy version hashes, and a posture bundle that
        stopped describing the run is not something to attest.

        Returns the linked thread's id, or ``None`` when no engine is
        wired, no workspace is declared, or the link degraded.
        """
        engine = self._thread_engine
        if engine is None or not workspace:
            return None
        try:
            thread = engine.find_by_parent_task(
                ctx.correlation_id,
                default_harness=manifest.binding_id,
            )
            if thread is None:
                from pathlib import Path

                from paa.config import PolicySettings

                mode = ctx.permission_mode
                profile = ctx.policy_profile
                if profile is not None and PROFILE_SPECS[profile].mode is not mode:
                    profile = None
                thread = await engine.create_thread(
                    title=f"subagent:{manifest.id}",
                    workspace=Path(workspace),
                    policy=PolicySettings(mode=mode, profile=profile),
                    requester_id=f"orchestrator:{ctx.task_id}",
                    default_harness=manifest.binding_id,
                    parent_task_correlation_id=ctx.correlation_id,
                )
            return str(thread.id)
        except Exception as exc:
            log.warning(
                "orchestrator.child_thread_link_failed",
                manifest=manifest.id,
                binding=manifest.binding_id,
                error=str(exc),
            )
            return None

    async def _invoke_external_child(
        self,
        *,
        ctx: AgentContext,
        child_ctx: AgentContext,
        decision: SubagentAssignment,
        manifest: SubagentManifest,
        mandate: DispatchMandate,
        payload: dict[str, Any],
        exercised: DelegatedAuthority,
        attestation: list[InvocationResult],
    ) -> AgentResult[Any]:
        """Execute one admitted external child through the adapter registry.

        ``exercised`` is the winning manifest's exercised authority — the
        :class:`~paa.agents.dispatch.DelegatedAuthority`
        ``mediate_delegation`` derived for the ASSIGNED row — passed through
        so the child lifecycle rows journal the grant from the *same*
        derivation instead of recomputing it (spec §5.4's invocation-record
        bindings; one source, documented on the payload contract in
        ``paa.core.types``).

        ``attestation`` is the single-slot collector the caller's settle
        reads (C4): the adapter's normalized result is appended here when
        one was produced, so :meth:`mediate_delegation`'s finally can convert
        an attested usage to the ledger's unit; every path that never
        returned a result — a refusal, a crash, a cancellation — leaves the
        collector empty and the settle settles unknown usage.

        Journal order is the invariant (ledger before side effect, and
        exactly one terminal row per child):

        1. ``SUBAGENT_CHILD_STARTED`` is written BEFORE the adapter launches
           the child — the fact of the launch is durable before the child
           exists;
        2. the adapter runs the host-minted
           :class:`~paa.agents.invocation.InvocationContext` and returns a
           normalized :class:`~paa.agents.invocation.InvocationResult`;
        3. exactly one terminal row follows, keyed by the child task and the
           fate so a redelivered event dedupes (ADR-0008):
           ``SUBAGENT_CHILD_FINISHED`` on COMPLETED; ``SUBAGENT_CHILD_FAILED``
           on FAILED — and on CANCELLED and TIMEOUT, which are *known* fates
           whose ``exit_state`` says which (the deterministic rule, chosen
           over folding them into OUTCOME_UNKNOWN because a killed-and-reaped
           child's fate is exactly what the journal can attest);
           ``SUBAGENT_CHILD_OUTCOME_UNKNOWN`` when the child's fate is
           genuinely unknown.

        An unknown outcome is parked per the grant's ``resume_policy``
        (none|park; an absent policy parks — the honest default) and is
        never automatically re-executed: the terminal row records ``parked``
        and there is no retry path behind it.

        Every release still runs in :meth:`mediate_delegation`'s own
        finally — the manifest's concurrency slot, the budget reservation
        (reconciled with the adapter's attested usage when it attested one,
        else unknown usage — external children report no step counts today,
        so the bound the child launched under is the charge) and
        the delegation graph edge — on normal completion, on a refusal
        raised before any spawn, on a timeout, on a cancellation and on a
        parent cancellation alike. The ledger's idempotency keys and the
        budget ledger's reserve/reconcile idempotency make a redelivered
        event or a retried dispatch a no-op, never a double release or a
        double charge.
        """
        import asyncio

        from paa.agents.invocation import AdapterKind, InvocationContext

        adapter_kind = AdapterKind(manifest.harness_kind)
        invocation_id = uuid.uuid4().hex
        reservation_key = str(child_ctx.task_id)
        started_at = _child_now_iso()
        identity: dict[str, Any] = {
            "v": 1,
            "invocation_id": invocation_id,
            "correlation_id": str(ctx.correlation_id),
            "parent_task_id": str(ctx.task_id),
            "child_task_id": reservation_key,
            "manifest_id": manifest.id,
            "manifest_version": manifest.version,
            "binding_id": manifest.binding_id,
            "adapter_kind": manifest.harness_kind,
            "budget_reservation_key": reservation_key,
            # Spec §5.4, additive keys: the invocation-record bindings. The
            # granted sets are the exercised authority `_exercised_child_authority`
            # already derived for the ASSIGNED row — one derivation, journaled
            # twice, never a second set-difference; the digests are the repo's
            # inline hex sha256 (sources documented on the payload contract
            # in paa.core.types).
            "granted_capabilities": sorted(exercised.child_capabilities),
            "delegated_write_domain_digest": _delegated_domain_digest(
                sorted(exercised.child_write_domains)
            ),
            "manifest_digest": _manifest_digest(manifest),
        }
        workspace_str = self._child_workspace_of(ctx)
        linked_thread_id = await self._link_child_thread(
            ctx, manifest, workspace=workspace_str
        )

        started_payload: dict[str, Any] = {
            **identity,
            "evidence_tier_cap": manifest.evidence_tier,
            "bypass_paths": sorted(manifest.known_bypass_paths),
            "timeout_s": decision.enforcement.wall_clock_limit_s,
            "started_at": started_at,
        }
        if linked_thread_id is not None:
            started_payload["thread_id"] = linked_thread_id

        # Ledger before side effect: the child-start row commits before the
        # adapter is even resolved, so a crash here leaves a lineage that
        # says a child was launched and nothing about its fate yet — the
        # recoverable shape, not a silent one.
        await self.emit(
            ctx.correlation_id,
            EventType.SUBAGENT_CHILD_STARTED,
            session_id=ctx.session_id,
            payload=started_payload,
            modality=ctx.modality,
            role=AgentRole.ORCHESTRATOR,
            attempt=0,
            discriminator=f"subagent-child:{reservation_key}:started",
        )
        invocation = InvocationContext(
            invocation_id=invocation_id,
            correlation_id=str(ctx.correlation_id),
            parent_task_id=str(ctx.task_id),
            child_task_id=reservation_key,
            manifest=manifest,
            mandate=mandate,
            obligations=decision.enforcement,
            adapter_kind=adapter_kind,
            task_prompt=await self._child_task_prompt(payload, ctx),
            timeout_s=decision.enforcement.wall_clock_limit_s,
            env_release=self._release_env_for(manifest),
            task_context=workspace_str,
            thread_id=linked_thread_id,
        )
        # The spend-enforcement place the obligations name (ADR-0060 §4): one
        # source, journaled on every terminal row (see the payload contract
        # in paa.core.types).
        budget_authority = decision.enforcement.spend_enforced_by
        try:
            adapter = await self._adapter_for(adapter_kind)
            result = await adapter.invoke(invocation)
            # The attested facts reach the caller's settle through the
            # collector — the terminal row below journals the same result's
            # evidence; the settle consumes its usage attestation.
            attestation.append(result)
        except asyncio.CancelledError:
            # Parent cancellation: the adapter has already killed and reaped
            # the child (its own contract); the terminal fact is recorded
            # before the unwind continues. A second cancellation arriving
            # mid-emit can lose this row — the STARTED row remains the
            # evidence a child was launched, which is the survivable failure
            # this ordering buys.
            await self._emit_child_terminal(
                ctx,
                identity,
                started_at=started_at,
                ended_at=_child_now_iso(),
                event=EventType.SUBAGENT_CHILD_FAILED,
                exit_state="cancelled",
                timed_out=False,
                cancelled=True,
                result=None,
                budget_authority=budget_authority,
                resume_policy=mandate.resume_policy,
                parked=False,
                detail="the parent cancelled the child; the adapter killed and reaped it",
                thread_id=linked_thread_id,
            )
            raise
        except PaaError as exc:
            # A refusal the adapter raised before any child process existed
            # (unverified binding, undeclared workspace, unbounded wall
            # clock) or the placeholder's adapter-not-registered: journaled
            # as the FAILED fate it is, with the named refusal as the exit
            # state — never dressed up as a child that ran.
            await self._emit_child_terminal(
                ctx,
                identity,
                started_at=started_at,
                ended_at=_child_now_iso(),
                event=EventType.SUBAGENT_CHILD_FAILED,
                exit_state=f"refused:{exc.details.get('reason') or 'adapter'}",
                timed_out=False,
                cancelled=False,
                result=None,
                budget_authority=budget_authority,
                resume_policy=mandate.resume_policy,
                parked=False,
                detail=_abandon_child_failure(self, child_ctx, exc),
                thread_id=linked_thread_id,
            )
            return AgentResult.failure(exc)
        except Exception as exc:
            # An adapter crash: the child's fate is attested by nothing the
            # host holds — unknown, parked, never retried, never a guessed
            # completion.
            await self._emit_child_terminal(
                ctx,
                identity,
                started_at=started_at,
                ended_at=_child_now_iso(),
                event=EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
                exit_state=None,
                timed_out=False,
                cancelled=False,
                result=None,
                budget_authority=budget_authority,
                resume_policy=mandate.resume_policy,
                parked=True,
                detail=_child_detail(
                    f"the adapter failed without attesting the child's fate: "
                    f"{type(exc).__name__}: {exc}",
                    None,
                ),
                thread_id=linked_thread_id,
            )
            return AgentResult.failure(
                PaaError(
                    "external child outcome is unknown; the invocation is parked",
                    reason="OUTCOME_UNKNOWN",
                    invocation_id=invocation_id,
                    detail=_child_detail(f"{type(exc).__name__}: {exc}", None),
                )
            )
        event, exit_state, timed_out, cancelled = _spawn_fate(self, child_ctx, result)
        parked = (mandate.resume_policy or "park") == "park"
        await self._emit_child_terminal(
            ctx,
            identity,
            started_at=started_at,
            ended_at=_child_now_iso(),
            event=event,
            exit_state=exit_state,
            timed_out=timed_out,
            cancelled=cancelled,
            result=result,
            budget_authority=budget_authority,
            resume_policy=mandate.resume_policy,
            parked=parked if event is EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN else False,
            detail=result.detail,
            thread_id=linked_thread_id,
        )
        return _child_agent_result(result, parked=parked)

    async def _emit_child_terminal(
        self,
        ctx: AgentContext,
        identity: dict[str, Any],
        *,
        started_at: str,
        ended_at: str,
        event: EventType,
        exit_state: str | None,
        timed_out: bool,
        cancelled: bool,
        result: InvocationResult | None,
        resume_policy: str | None,
        parked: bool,
        detail: str,
        budget_authority: str,
        thread_id: str | None = None,
    ) -> None:
        """Write the one terminal row an external child's run ends with.

        The row is keyed to the child task and the fate (the discriminator),
        so a redelivered emit dedupes instead of double-journaling; the
        adapter's attested facts ride the payload when it returned a result,
        and the park facts ride every FAILED and OUTCOME_UNKNOWN row.
        ``budget_authority`` is the obligations' spend-enforcement place
        (ADR-0060 §4), repeated on every terminal row. ``thread_id`` —
        present exactly when the STARTED row carried one (#300) — repeats
        the link on the last row a reader replays, the same
        repeat-the-STARTED-identity rule the contract states.
        """
        payload: dict[str, Any] = {
            **identity,
            "started_at": started_at,
            "ended_at": ended_at,
            "timed_out": timed_out,
            "cancelled": cancelled,
            "exit_state": exit_state,
            "detail": _child_detail(detail, None),
            "resume_policy": resume_policy,
            "parked": parked,
            # Spec §5.4, additive: where the child's spend is enforced —
            # the assignment's EnforcementObligations, the same fact the
            # ASSIGNED row journals reconciled.
            "budget_authority": budget_authority,
        }
        if thread_id is not None:
            # #300, additive: the thread the delegation ran under, repeated
            # from the STARTED row so the last row a reader replays keeps
            # the link; honest-absent when no thread was linked (no engine
            # wired, or the link degraded), and a row written without the
            # key replays unchanged (payload-only, no phase change).
            payload["thread_id"] = thread_id
        if result is not None:
            payload["evidence_tier_achieved"] = result.evidence_tier_achieved
            payload["bypass_paths"] = sorted(result.bypass_paths)
            if result.result_digest is not None:
                payload["result_digest"] = result.result_digest
            if result.transcript_digest is not None:
                # C5 (INV-07 Option A): the adapter's streaming sha256 over
                # every observed session/update frame, kept or skipped by the
                # preview collector — additive and honest-absent when the
                # adapter observed nothing. Timeout and OUTCOME_UNKNOWN rows
                # carry it too when frames were observed: the digest attests
                # what the host actually saw before the fate arrived, and a
                # row written without the key replays unchanged (the fold
                # treats SUBAGENT_CHILD_* as payload-only, no phase change).
                payload["transcript_digest"] = result.transcript_digest
            if result.record_run_dir is not None:
                # T3 (ADR-0060): the recorder-mediated run's own evidence —
                # the run directory the flight record and observe bundle
                # live in — additive and honest-absent, the same
                # result-shaped rule transcript_digest follows: any
                # terminal row whose result attests it carries it (a FAILED
                # command run recorded its bundle too), and a row written
                # without the key replays unchanged (payload-only, no
                # phase change).
                payload["record_run_dir"] = result.record_run_dir
            if result.record_bundle_digest is not None:
                # T3's second half: the sha256 over the observe bundle's
                # bytes — the digest that makes the run directory's
                # evidence verifiable, the same additive rule as above.
                payload["record_bundle_digest"] = result.record_bundle_digest
            if result.worktree_before_digest is not None:
                payload["worktree_before_digest"] = result.worktree_before_digest
            if result.worktree_after_digest is not None:
                payload["worktree_after_digest"] = result.worktree_after_digest
            if result.usage_note is not None:
                # Known usage rides when the adapter reported it (the
                # in-process-style adapters do); honest-absent otherwise.
                payload["usage_note"] = result.usage_note
            if result.usage is not None:
                # T-307 (INV-06 §(c)): the typed attestation's journal
                # rendering — the per-child usage record with its provenance
                # label, the authoritative form a roll-up replays. Additive
                # and honest-absent on rows whose result attested nothing
                # (a pre-field adapter, a crashed invocation); the note
                # above stays the legacy rendering, so a row written
                # before the key replays unchanged (payload-only, no
                # phase change — the transcript_digest rule).
                payload["usage"] = _usage_payload(result.usage)
        if event is not EventType.SUBAGENT_CHILD_FINISHED:
            # The park facts are failed/unknown fates' fields: a finished
            # child needs no resume disposition, and its row carries none.
            payload["resume_policy"] = resume_policy
            payload["parked"] = parked
        fate = event.value.removeprefix("SUBAGENT_CHILD_").lower()
        await self.emit(
            ctx.correlation_id,
            event,
            session_id=ctx.session_id,
            payload=payload,
            modality=ctx.modality,
            role=AgentRole.ORCHESTRATOR,
            attempt=0,
            discriminator=f"subagent-child:{identity['child_task_id']}:{fate}",
        )

    async def _invoke_internal_child(
        self,
        *,
        ctx: AgentContext,
        child_ctx: AgentContext,
        decision: SubagentAssignment,
        manifest: SubagentManifest,
        mandate: DispatchMandate,
        payload: dict[str, Any],
        agent: Agent | None,
        sender: str,
        target: str,
        intent: MessageType,
        attestation: list[InvocationResult],
    ) -> AgentResult[Any]:
        """Execute one admitted internal child through the adapter registry.

        The one execution path: the host-minted
        :class:`~paa.agents.invocation.InvocationContext` is built exactly
        once — here — and the adapter the INTERNAL factory builds from the
        pieces this call already holds (the child agent, the child context,
        the delegating sender/intent/payload) runs it, exactly as the
        external path builds its adapter from its own host-minted context.
        The registry holds factories, not instances, because the internal
        adapter is per-invocation by design — one adapter wraps one agent
        under one child context (``paa.agents.internal_adapter``).

        §5.5's internal behavior is carried over unchanged where it lives in
        the payload: the delegation ``payload`` stays the task content and
        the invocation's ``task_prompt`` slot stays empty (the adapter
        documents its non-consumption); ``env_release`` is empty — an
        in-process child shares the host process, and the adapter refuses
        anything else. What the protocol adds is the boundary's own
        obligations: the wall clock the host minted
        (``decision.enforcement.wall_clock_limit_s``) is observed at the
        adapter, and every terminal path comes back as a normalized result
        mapped onto the ``AgentResult`` the delegating caller has always
        received — the duplicated in-process tail this method replaces
        minted the message and called ``agent.run`` by hand, the exact
        shape the adapter performs field for field.

        ``attestation`` is the single-slot collector the caller's settle
        reads (C4): the internal adapter's normalized result is appended
        here when one was produced — the internal adapter attests the
        child's usage (``tokens_consumed=N latency_ms=M model_used=K``) on
        the paths where the child reported — so :meth:`mediate_delegation`'s
        finally can convert the attestation to the ledger's unit; a
        timed-out, cancelled or never-run child leaves the collector empty
        and the settle settles unknown usage.
        """
        import asyncio

        from paa.agents.invocation import AdapterKind, InvocationContext

        if agent is None:
            return AgentResult.failure(
                PaaError(
                    "the internal manifest has no registered Python agent",
                    target=target,
                )
            )
        factory = self._adapter_factory_for(AdapterKind.INTERNAL)
        if factory is None:
            return AgentResult.failure(
                PaaError(
                    "no adapter factory is registered for this harness kind",
                    reason=ADAPTER_NOT_REGISTERED,
                    adapter_kind=AdapterKind.INTERNAL.value,
                    registration_seam="ChiefOrchestrator.register_adapter_factory",
                    target=target,
                )
            )
        adapter = factory(
            agent, child_ctx, sender=sender, intent=intent, payload=payload
        )
        invocation = InvocationContext(
            invocation_id=uuid.uuid4().hex,
            correlation_id=str(ctx.correlation_id),
            parent_task_id=str(ctx.task_id),
            child_task_id=str(child_ctx.task_id),
            manifest=manifest,
            mandate=mandate,
            obligations=decision.enforcement,
            adapter_kind=AdapterKind.INTERNAL,
            # The delegation payload is the internal child's task content
            # (§5.5): the invocation's prompt slot stays empty, and the
            # adapter documents its deliberate non-consumption.
            task_prompt="",
            timeout_s=decision.enforcement.wall_clock_limit_s,
            env_release={},
        )
        try:
            result = await adapter.invoke(invocation)
            # The internal adapter's attested usage reaches the caller's
            # settle through the collector (C4); the delegating caller gets
            # the same facts as telemetry in the returned AgentResult.
            attestation.append(result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The old in-process tail could not raise into this caller —
            # ``Agent.run`` converts every child exception into a structured
            # failure — and a factory or contract breach must not break that
            # contract: the delegating parent gets a failure, never an
            # interrupted pipeline step attributed to it.
            return AgentResult.failure(
                PaaError(
                    "the internal adapter failed without attesting the child's fate",
                    reason="INTERNAL_ADAPTER_ERROR",
                    target=target,
                    detail=_child_detail(f"{type(exc).__name__}: {exc}", None),
                )
            )
        return _internal_agent_result(result)


# DECISION: this second TYPE_CHECKING block sits at the end of the file
# because docs/ cites orchestrator.py:<line> over a hundred times and the
# docs-references lock pins every cited line non-blank — adding an import
# to the block at the top would shift every citation below it.
if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime

    from paa.agents.budget import BudgetLedger
    from paa.agents.dispatch import DelegatedAuthority
    from paa.agents.invocation import (
        AdapterKind,
        InvocationContext,
        InvocationResult,
        InvocationUsage,
        SubagentAdapter,
    )
    from paa.config import AllocatorSettings
    from paa.ledger.store import LedgerStore
    from paa.memory.facts import Fact, FactRepository
    from paa.pipelines.rpc_contracts import GateRequest
    from paa.sandbox.base import Sandbox


#: The dispatch-relevant view of a lineage's persisted mandate (spec §5.1).
#:
#: Parsed from the ``MANDATE_GRANTED`` payload — the ledger is the truth —
#: rather than carried in from the submit call, so a dispatch after a
#: restart reads the same authority a dispatch before one did. Parsing is
#: tolerant by design: a payload field an older binary never wrote reads
#: back as its neutral value, and a field a newer binary writes in a shape
#: this one does not recognise degrades to that neutral value instead of
#: crashing the dispatch. Sits at the file's tail for the same reason the
#: second TYPE_CHECKING block does (see the class-tail decision note).
@dataclass(frozen=True, slots=True)
class _PersistedMandate:
    """The dispatch view of one lineage's ``MANDATE_GRANTED`` payload."""

    budget: int | None
    permission_mode: str | None
    """The grant's recorded ``scope.permission_mode`` (T-304/T-309): the
    posture the grant was minted under, read by the run-context mint's
    grant-posture bound (``_grant_bounded_mode``). ``None`` when the
    payload carries no readable posture — pre-mandate lineages and
    grants recorded without one — which leaves the live mode
    unbounded, the legacy shape."""
    delegated_write_domains: tuple[str, ...]
    delegated_write_domains_expressed: bool
    """The payload carried ``delegated_write_domains`` as a list at all —
    an explicitly-empty list is an expressed "delegates nothing" and must
    stay distinguishable from an absent key (the writer omits empty
    lists, so v1 payloads from this binary never carry one; a payload
    that does is honoured, not collapsed)."""
    allowed_capabilities: tuple[str, ...]
    max_delegated_children: int | None
    max_delegation_depth: int | None
    child_wall_clock_seconds: int | None
    child_token_budget: int | None
    spend_ceiling_usd: float | None
    spend_enforcement: str | None
    spawn_children: bool
    max_retries: int | None
    resume_policy: str | None
    expires_at: datetime | None
    session_id: str | None


def _int_field(scope: dict[str, Any], key: str) -> int | None:
    """A payload integer that is really an integer (``bool`` is not one here)."""
    value = scope.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _profile_write_ceiling(policy_profile: PolicyProfile) -> frozenset[str]:
    """The posture's own write ceiling — the §5.1 ceiling side of the
    dispatch mandate and of the exercised-authority derivation below."""
    return (
        frozenset({"workspace"})
        if policy_profile
        in {PolicyProfile.WORKSPACE_WRITE, PolicyProfile.ASK_ON_SENSITIVE}
        else frozenset()
    )


def _expressed_parent_domains(seed: _PersistedMandate) -> frozenset[str] | None:
    """The grant's expressed delegated write domains, ``None`` when unexpressed.

    An explicitly-empty list in the payload IS an expressed "delegates
    nothing" — preserved as the empty set so the §5.1 intersection sees
    it (that is the semantics :func:`paa.agents.dispatch.intersect_authority`
    defines for an expressed empty parent), while an absent key is
    unexpressed. The v1 payload writer omits empty lists, so today the
    marker is reachable only from payloads that carry the key explicitly;
    the two shapes are kept distinct here regardless, so reader and pure
    function agree.
    """
    if seed.delegated_write_domains or seed.delegated_write_domains_expressed:
        return frozenset(seed.delegated_write_domains)
    return None


def _expressed_parent_capabilities(seed: _PersistedMandate) -> frozenset[str] | None:
    """The grant's expressed delegated capabilities, ``None`` when unexpressed.

    No empty-marker counterpart here on purpose: an explicitly-empty
    capabilities list and an absent one are indistinguishable after
    parsing, and both read back as "no capabilities delegated" — which for
    an expressed grant is already the fail-closed answer, and for an
    unexpressed one the ceiling governs.
    """
    if seed.allowed_capabilities:
        return frozenset(seed.allowed_capabilities)
    return None


def _delegated_domains_expressed(seed: _PersistedMandate | None) -> bool:
    """Whether the lineage's grant expressed delegated write domains."""
    if seed is None:
        return False
    return bool(seed.delegated_write_domains) or seed.delegated_write_domains_expressed


def _exercised_child_authority(
    policy_profile: PolicyProfile,
    seed: _PersistedMandate | None,
    manifest: SubagentManifest,
) -> DelegatedAuthority:
    """The winning manifest's exercised authority (spec §5.1).

    The same intersection the mandate build ran, now narrowed by the
    winning manifest's own sets: the ASSIGNED payload journals
    ``child_write_domains`` from here, so the journal and the gates share
    one derivation instead of drifting through a second, hand-rolled set
    difference at the emit site.
    """
    from paa.agents.dispatch import intersect_authority

    return intersect_authority(
        parent_write_domains=(
            _expressed_parent_domains(seed) if seed is not None else None
        ),
        parent_capabilities=(
            _expressed_parent_capabilities(seed) if seed is not None else None
        ),
        ceiling_write_domains=_profile_write_ceiling(policy_profile),
        manifest_write_scope=manifest.write_scope,
        manifest_capabilities=manifest.capabilities,
    )


def _journaled_spend_enforcement(mandate: DispatchMandate, harness_kind: str) -> str:
    """The ``spend_enforcement`` fact the ASSIGNED payload journals.

    The journal mirrors the assignment's obligations (dispatch's
    ``spend_enforced_by``), not the grant's word: an internal winner is
    enforced by PAA — the in-process child's reservation is the charge —
    so ``"paa"`` is journaled whatever the grant named; for an external
    row the provider enforces the spend where PAA cannot see token counts
    (ADR-0060 §4), so the payload journals the provider-side authority
    instead. The mandate's ``spend_enforcement`` word is advisory — it
    names where the *grantor* believed enforcement lives — and the grant's
    ceiling still rides the payload as the obligations'
    ``spend_ceiling_usd``; only the enforcement *place* is reconciled
    against the winning row, so the two journal facts (this value and the
    assignment's ``spend_enforced_by``) never contradict.
    """
    from paa.agents.dispatch import SpendAuthority
    from paa.agents.manifest import EXTERNAL_HARNESS_KINDS

    if harness_kind in EXTERNAL_HARNESS_KINDS:
        return SpendAuthority.PROVIDER_SIDE.value
    return SpendAuthority.PAA.value


def _persisted_dispatch_mandate(payload: dict[str, Any]) -> _PersistedMandate | None:
    """Parse the dispatch view out of a ``MANDATE_GRANTED`` payload.

    ``None`` when the payload carries no readable scope — a lineage without
    a mandate grant dispatches under the profile ceiling alone, the shape
    every pre-mandate lineage already had.

    Two shapes are kept distinct on purpose (reader and pure function must
    agree): an explicitly-empty ``delegated_write_domains`` list is an
    expressed "delegates nothing" and reads back with
    ``delegated_write_domains_expressed=True``, while an absent key reads
    back unexpressed — the writer omits empty lists, so the two are only
    distinguishable here, at the parse boundary.

    A negative ``budget`` is malformed payload content, not a bound: it
    reads back as no budget (the ``fail-closed-payload-budget-v1`` rule)
    so the named behaviours govern — an external row refuses
    ``BUDGET_MISSING``, an internal row keeps
    ``internal-unbudgeted-compat-v1`` — and a ``BudgetLedger`` ValueError
    can never escape ``mediate_delegation`` for payload content. Zero is
    not folded in: it is a real, spent budget and ``BudgetLedger(0)``
    enforces it honestly.
    """
    from datetime import datetime

    scope = payload.get("scope")
    if not isinstance(scope, dict):
        return None
    permission_mode = scope.get("permission_mode")
    recorded_mode = permission_mode if isinstance(permission_mode, str) else None
    domains = scope.get("delegated_write_domains")
    domains_expressed = isinstance(domains, list)
    capabilities = scope.get("allowed_capabilities")
    spend_ceiling = scope.get("spend_ceiling_usd")
    if isinstance(spend_ceiling, bool) or not isinstance(spend_ceiling, int | float):
        spend_ceiling_usd = None
    else:
        spend_ceiling_usd = float(spend_ceiling)
    spend_enforcement = scope.get("spend_enforcement")
    resume_policy = scope.get("resume_policy")
    session_id = payload.get("session_id")
    expires_at: datetime | None = None
    raw_expires = scope.get("expires_at")
    if isinstance(raw_expires, str):
        try:
            parsed = datetime.fromisoformat(raw_expires)
        except ValueError:
            parsed = None
        # A zone-less stamp is not an instant (the mandate scope's own
        # rule), so it is read back as no expiry rather than compared
        # against an aware clock.
        if parsed is not None and parsed.tzinfo is not None:
            expires_at = parsed
    raw_budget = _int_field(scope, "budget")
    if raw_budget is not None and raw_budget < 0:
        # fail-closed-payload-budget-v1: malformed payload content, not a
        # bound — see this function's docstring for the named behaviours
        # that govern instead.
        raw_budget = None
    return _PersistedMandate(
        budget=raw_budget,
        permission_mode=recorded_mode,
        delegated_write_domains=(
            tuple(str(domain) for domain in domains)
            if isinstance(domains, list)
            else ()
        ),
        delegated_write_domains_expressed=domains_expressed,
        allowed_capabilities=(
            tuple(str(capability) for capability in capabilities)
            if isinstance(capabilities, list)
            else ()
        ),
        max_delegated_children=_int_field(scope, "max_delegated_children"),
        max_delegation_depth=_int_field(scope, "max_delegation_depth"),
        child_wall_clock_seconds=_int_field(scope, "child_wall_clock_seconds"),
        child_token_budget=_int_field(scope, "child_token_budget"),
        spend_ceiling_usd=spend_ceiling_usd,
        spend_enforcement=(
            spend_enforcement if isinstance(spend_enforcement, str) else None
        ),
        spawn_children=scope.get("spawn_children") is True,
        max_retries=_int_field(scope, "max_retries"),
        resume_policy=resume_policy if isinstance(resume_policy, str) else None,
        expires_at=expires_at,
        session_id=session_id if isinstance(session_id, str) else None,
    )


def _grant_bounded_mode(live: PermissionMode, recorded: str | None) -> PermissionMode:
    """The grant-row ceiling over the permission-mode matrix (T-309).

    Pure on purpose — the same discipline as
    :func:`paa.agents.dispatch.intersect_authority`: the bound is
    decidable without I/O, so it is stated where it can be read and
    tested alone, and the reading of the grant stays where the ledger is.

    ``recorded`` is the grant's ``scope.permission_mode`` string; a value
    outside the closed vocabulary (an unparseable posture) reads as no
    bound — the tolerant-parse discipline ``_persisted_dispatch_mandate``
    applies to every payload field, so a shape this binary does not
    recognise degrades to the neutral value rather than crashing the run
    door.
    """
    if recorded is None:
        return live
    known = {mode.value for mode in PermissionMode}
    if recorded not in known:
        return live
    recorded_mode = PermissionMode(recorded)
    if live.granted <= recorded_mode.granted:
        # The live posture is at or below the grant's row: the CURRENT
        # policy governs per-call enforcement (class 3's (b) leg — a
        # tightened live posture keeps refusing what the old grant
        # allowed; the grant never loosens the gate).
        return live
    # The live policy would grant permissions the recorded posture does
    # not: the resumed run stays inside its original mandate — the
    # recorded posture is minted, never wider than the grant.
    return recorded_mode


# ---------------------------------------------------------------------------
# External-child helpers (W2, interop spec §5.2/§5.4)
#
# These helpers and the placeholder below sit at the file's very tail
# for the docs-lock reason the class-tail blocks state: content above this
# point is line-cited by docs/, and only the tail is free to grow. (W2's
# five; the prompt-composition half #408 added below — same rule.)
# ---------------------------------------------------------------------------

#: The named refusal the unregistered-adapter placeholder raises. It rides
#: the raised :class:`PaaError`'s ``details['reason']`` — the same matchable
#: vocabulary the adapters' own refusals use. (Module-tail constants: the
#: file's top import block is docs-cited and does not grow for the tail.)
ADAPTER_NOT_REGISTERED = "ADAPTER_NOT_REGISTERED"

#: The bounded work order one external child is driven with, and the bounded
#: detail string the child journal rows carry (the ledger-payload rule:
#: digests and bounded previews, never unbounded text).
_CHILD_PROMPT_CHARS = 4000
_CHILD_DETAIL_CHARS = 300

#: The composition bounds of the child prompt's context halves (#408): the
#: lineage's hydrated packet renders at most ``_CHILD_PACKET_ELEMENTS``
#: elements of at most ``_CHILD_ELEMENT_CHARS`` chars each, and the memory
#: hub's recall contributes at most ``_CHILD_RECALL_FACTS`` facts. Together
#: with the 4000-char prompt bound above, an over-large packet or hub cannot
#: inflate the work order past what the child's own argv/prompt channel
#: carries — the ledger-payload rule applied to the work order itself.
_CHILD_PACKET_ELEMENTS = 8
_CHILD_ELEMENT_CHARS = 240
_CHILD_RECALL_FACTS = 5


def _child_now_iso() -> str:
    """The wall-clock instant a child journal row carries (UTC, milliseconds)."""
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _child_detail(message: str, reason: Any = None) -> str:
    """One bounded line for a child journal row's ``detail`` field."""
    text = message if reason is None else f"{message} ({reason})"
    return text[:_CHILD_DETAIL_CHARS]


def _child_packet_lines(packet: Mapping[str, Any] | None) -> list[str]:
    """Render the lineage packet's delivered elements as bounded prompt lines.

    The packet is the ``CONTEXT_HYDRATED`` payload (the gatherer's own
    ``model_dump``), so its ``elements`` are already in the gatherer's
    priority order — the order the internal planner's message carries them
    in, preserved here so the two halves of one lineage agree on what
    mattered. Only the ``content`` a reader reads is rendered; the packet's
    routing metrics describe the *parent's* pipeline decision, not the
    child's work, and a mis-fed metric would be noise the child cannot act
    on. Tolerant of every malformed shape a hand-written payload can hold —
    a non-list, a non-mapping element, a blank content — each skipped, never
    a raise: the packet is enrichment, and enrichment must not refuse the
    delegation.
    """
    if not isinstance(packet, dict):
        return []
    elements = packet.get("elements")
    if not isinstance(elements, list):
        return []
    lines: list[str] = []
    for element in elements[:_CHILD_PACKET_ELEMENTS]:
        if not isinstance(element, dict):
            continue
        content = element.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        lines.append(content.strip()[:_CHILD_ELEMENT_CHARS])
    return lines


def _child_fact_lines(facts: Sequence[Fact], packet_lines: Sequence[str]) -> list[str]:
    """Render the bounded memory recall as prompt lines, deduplicated.

    Each fact renders as its natural-language statement with the decayed
    read-time confidence (``Fact.statement``'s subject-predicate-object form —
    the same rendering the embedding text uses). A fact whose statement
    already appears verbatim among the packet lines is dropped: the hot tier
    of the packet and the recall door read the same table, and handing the
    child the same line twice under two headings is padding, not context.
    The dedup is exact-match and honest about its limit — a packet line
    truncated at ``_CHILD_ELEMENT_CHARS`` no longer equals the full
    statement, so a long duplicate survives as a truncated twin.
    """
    seen = set(packet_lines)
    lines: list[str] = []
    for fact in facts[:_CHILD_RECALL_FACTS]:
        statement = " ".join(fact.statement.split())[:_CHILD_ELEMENT_CHARS]
        if not statement or statement in seen:
            continue
        seen.add(statement)
        lines.append(f"{statement} (confidence {fact.confidence:.2f})")
    return lines


def _delegated_domain_digest(domains: list[str]) -> str:
    """The inline hex sha256 over the delegated domains granted to one child.

    Canonical form: the newline-joined, sorted, utf-8-encoded domains —
    sorted before hashing, so the digest is order-independent and
    recomputable from the ASSIGNED row's ``delegated_write_domains`` list
    at any later time. The source is the exercised authority
    :func:`_exercised_child_authority` derived for the ASSIGNED row — one
    derivation, journaled twice (spec §5.4), never a second set-difference.
    """
    import hashlib

    return hashlib.sha256("\n".join(domains).encode("utf-8")).hexdigest()


def _manifest_digest(manifest: SubagentManifest) -> str:
    """The inline hex sha256 over the manifest's deterministic canonical form.

    Canonical form: the JSON object of the manifest's declared fields —
    sorted keys, tight separators, frozensets as sorted lists, ``None``
    kept — so the digest on a child row can be recomputed from the
    registry's row at any later time, on any machine. The registry stores
    the frozen row itself (no separately-stored registration source), so
    this explicit field list is the canonical form; a manifest field added
    later extends it, and rows digested before that extension read back
    changed digests — the same honesty a schema-version bump carries.
    """
    import hashlib
    import json

    declared: dict[str, Any] = {
        "id": manifest.id,
        "version": manifest.version,
        "capabilities": sorted(manifest.capabilities),
        "harness_kind": manifest.harness_kind,
        "mediation_mode": manifest.mediation_mode,
        "evidence_tier": manifest.evidence_tier,
        "resume": manifest.resume,
        "write_scope": sorted(manifest.write_scope),
        "env_allowlist": sorted(manifest.env_allowlist),
        "known_bypass_paths": sorted(manifest.known_bypass_paths),
        "expertise": manifest.expertise,
        "binding_id": manifest.binding_id,
        "concurrency_cap": manifest.concurrency_cap,
        "wall_clock_limit_s": manifest.wall_clock_limit_s,
        "spend_cap": manifest.spend_cap,
    }
    return hashlib.sha256(
        json.dumps(declared, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _internal_adapter_factory() -> Callable[..., SubagentAdapter] | None:
    """The INTERNAL registry factory: one invocation's pieces in, adapter out.

    ``paa.agents.internal_adapter``'s :class:`InternalPythonAgentAdapter`
    is per-invocation by design — it wraps one agent under one host-minted
    child context and carries that invocation's sender/intent/payload — so
    the registry holds this factory rather than an instance. The
    orchestrator calls it with exactly the pieces it already holds at the
    invocation moment (the child agent, the child context, the delegating
    sender/intent/payload) and the reviewed in-process path runs behind the
    frozen :class:`~paa.agents.invocation.SubagentAdapter` protocol — the
    same protocol shape, and the same registry seam, the external adapters
    answer to (spec §5.2/§5.5). Imported defensively at call time: the
    module's absence would cost nothing (it landed in W2 and ships with the
    package, so the guard is the boundary honesty, not a live path).
    """
    try:
        from paa.agents import internal_adapter as internal_adapter_module
    except ImportError:
        return None
    adapter_class: Any = getattr(
        internal_adapter_module, "InternalPythonAgentAdapter", None
    )
    if not callable(adapter_class):
        return None

    def factory(
        agent: Agent,
        child_ctx: AgentContext,
        *,
        sender: str,
        intent: MessageType,
        payload: dict[str, Any],
    ) -> SubagentAdapter:
        return internal_adapter_module.InternalPythonAgentAdapter(
            agent, child_ctx, sender=sender, intent=intent, payload=payload
        )

    return factory


async def _external_child_sandbox() -> Sandbox | None:
    """The containment backend external children run in, or ``None``.

    The unattended door: the orchestrator's own control path is the
    unattended case, so the factory's P2-1 refusal holds — an auto walk that
    can only land on advisory containment refuses rather than degrades, and
    an operator who accepts the process sandbox says so explicitly with
    ``PAA_ALLOW_PROCESS_SANDBOX``. Any establishment failure returns ``None``
    (the registry then holds refusing placeholders for the external slots)
    rather than raising into an admitted dispatch.
    """
    from paa.sandbox import get_sandbox

    try:
        return await get_sandbox(unattended=True)
    except Exception:
        return None


@dataclass(frozen=True, slots=True)
class _UnregisteredAdapter:
    """The documented placeholder for a harness kind no real adapter serves.

    Every invocation it receives refuses with the typed
    ``ADAPTER_NOT_REGISTERED`` — never a silent fallthrough to a weaker
    execution path, never a fabricated result. ``seam`` names where a real
    adapter registers, so the refusal tells the operator the fix.
    """

    kind: AdapterKind
    seam: str

    async def invoke(self, ctx: InvocationContext) -> InvocationResult:
        raise PaaError(
            "no adapter is registered for this harness kind",
            reason=ADAPTER_NOT_REGISTERED,
            adapter_kind=self.kind.value,
            registration_seam=self.seam,
            invocation_id=ctx.invocation_id,
        )


def _child_terminal_fate(
    result: InvocationResult,
) -> tuple[EventType, str | None, bool, bool]:
    """Map one normalized result onto (terminal event, exit_state, timed_out,
    cancelled) — the deterministic fate rule.

    CANCELLED and TIMEOUT are *known* fates and journal as
    ``SUBAGENT_CHILD_FAILED`` with their ``exit_state`` (a killed-and-reaped
    child's fate is exactly what the journal can attest); only a genuinely
    unknown fate gets ``SUBAGENT_CHILD_OUTCOME_UNKNOWN``. A result the
    adapter returned without a usable exit state keeps that honesty: the
    exit_state stays ``None`` rather than being invented here.
    """
    from paa.agents.invocation import InvocationOutcome

    outcome = result.outcome
    if outcome is InvocationOutcome.COMPLETED:
        return (
            EventType.SUBAGENT_CHILD_FINISHED,
            result.exit_state or "completed",
            False,
            False,
        )
    if outcome is InvocationOutcome.TIMEOUT:
        return (EventType.SUBAGENT_CHILD_FAILED, result.exit_state or "timeout", True, False)
    if outcome is InvocationOutcome.CANCELLED:
        return (
            EventType.SUBAGENT_CHILD_FAILED,
            result.exit_state or "cancelled",
            False,
            True,
        )
    if outcome is InvocationOutcome.OUTCOME_UNKNOWN:
        return (EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN, result.exit_state, False, False)
    return (EventType.SUBAGENT_CHILD_FAILED, result.exit_state or "failed", False, False)


def _child_agent_result(result: InvocationResult, *, parked: bool) -> AgentResult[Any]:
    """The parent-facing result of one external child, normalized.

    The parent receives only the validated outcome and a bounded detail —
    never the child's authority, never its environment, never an unbounded
    transcript. COMPLETED carries the bounded result text; an unknown
    outcome is a failure the caller parks, never an automatic retry.
    """
    from paa.agents.invocation import InvocationOutcome

    if result.outcome is InvocationOutcome.COMPLETED:
        return AgentResult.success(
            result.result_text,
            telemetry={
                "outcome": result.outcome.value,
                "evidence_tier": result.evidence_tier_achieved,
                "result_digest": result.result_digest,
            },
        )
    if result.outcome is InvocationOutcome.OUTCOME_UNKNOWN:
        return AgentResult.failure(
            PaaError(
                "external child outcome is unknown; the invocation is parked",
                reason="OUTCOME_UNKNOWN",
                outcome=result.outcome.value,
                parked=parked,
                detail=result.detail,
            )
        )
    return AgentResult.failure(
        PaaError(
            "external child did not complete",
            reason="CHILD_FAILED",
            outcome=result.outcome.value,
            exit_state=result.exit_state,
            detail=result.detail,
        )
    )


def _internal_agent_result(result: InvocationResult) -> AgentResult[Any]:
    """The delegating caller's view of one internal child, normalized back.

    The adapter boundary speaks the protocol's :class:`InvocationResult`;
    the parent keeps receiving the ``AgentResult`` shape ``delegate`` has
    always returned: COMPLETED carries the child's bounded result text
    (and its own usage/latency accounting, which the in-process adapter
    sees directly), a known non-completion — failed or timed
    out — is a structured failure naming the fate, and a genuinely
    unknown outcome is a failure the caller parks, never an automatic
    retry. The mapping mirrors :func:`_child_agent_result` so both paths
    speak one failure vocabulary.
    """
    from paa.agents.invocation import InvocationOutcome

    if result.outcome is InvocationOutcome.COMPLETED:
        kwargs: dict[str, Any] = {
            "telemetry": {
                "outcome": result.outcome.value,
                "evidence_tier": result.evidence_tier_achieved,
                "result_digest": result.result_digest,
                "usage_note": result.usage_note,
            }
        }
        if result.started_at is not None and result.ended_at is not None:
            kwargs["latency_ms"] = max(
                0.0, (result.ended_at - result.started_at) * 1000.0
            )
        return AgentResult.success(result.result_text, **kwargs)
    if result.child_error is not None:
        # The child's own structured failure record (§5.5's parent-visible
        # error shape): a refusal raised deep in a delegation chain keeps
        # its identity — type, cycle, depth — for the delegating caller,
        # exactly as the direct ``agent.run`` path delivered it. Rehydrated
        # verbatim, not re-wrapped in this host's vocabulary.
        return AgentResult(
            ok=False,
            error=dict(result.child_error),
            telemetry={
                "outcome": result.outcome.value,
                "evidence_tier": result.evidence_tier_achieved,
            },
        )
    if result.outcome is InvocationOutcome.OUTCOME_UNKNOWN:
        return AgentResult.failure(
            PaaError(
                "internal child outcome is unknown; the invocation is parked",
                reason="OUTCOME_UNKNOWN",
                detail=result.detail,
            )
        )
    return AgentResult.failure(
        PaaError(
            "internal child did not complete",
            reason="CHILD_FAILED",
            outcome=result.outcome.value,
            exit_state=result.exit_state,
            detail=result.detail,
        )
    )


def _usage_payload(usage: InvocationUsage) -> dict[str, Any]:
    """The journal rendering of one typed usage attestation (T-307).

    Verbatim — the three attested counts (``None`` = that side was never
    attested) and the provenance label, the same counts-and-honesty shape
    :meth:`paa.models.base.TurnUsage.to_payload` renders at the model seam
    — never a derived number: the row carries exactly what the adapter
    attested, and a reader that wants the total applies the same
    both-sides-known rule the settle's :func:`_attested_usage_steps` does.
    The no-double-count rule for the roll-up (INV-06 §(c)) is stated by
    this fidelity: the per-child terminal row is the authoritative
    per-child record, and nothing re-aggregates a number the row already
    carries under a second key.
    """
    return {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
        "provenance": usage.provenance,
    }


def _attested_usage_steps(
    attestation: list[InvocationResult], reserved: int
) -> int | None:
    """The child's attested usage, expressed in the ledger's unit (C4).

    The settle's unit rule (INV-06 §(a)2/§(a)5): the BudgetLedger is a
    *steps* ledger — the grant's budget and the reservation are steps —
    while the only usage attestation any adapter makes today is the token
    count rendered into ``usage_note``. No token→step rate exists anywhere
    in the platform, and two rules forbid inventing one: paa.agents.budget's
    "PAA does not invent a step count it did not observe", and INV-06
    §(a)5's "token/cost usage rides the journal, NOT the steps ledger — do
    not bolt tokens onto the steps ledger, that changes the grant semantics"
    (a child attesting 12 tokens against a 5-step grant would otherwise
    charge the whole grant through the ledger's known-actual cap).

    The conversion chosen is therefore the rule
    ``attested-usage-settles-known-at-the-bound-v1``:

    * a child whose *typed* attestation attests **zero** usage settles
      zero — zero is zero in every unit, so a child that demonstrably
      consumed nothing releases its reservation instead of charging the
      bound it never spent. The release is gated on the typed field
      (R-W2-002): the legacy note bridge's "0" is the int seam's
      documented default-0 (INV-06 §(b) — missing usage reads as zero), an
      under-count that cannot distinguish attested-zero from
      unattested-zero, so the bridge's zero converts to unknown usage
      and charges the bound, never a free release — the production
      worker cell builds results without a count and would otherwise
      settle free, the grant never drawing down;
    * a child that attests **positive** usage settles at the bound it
      launched under — the same charge the unknown-usage rule takes, but
      recorded as *known* usage: the token count is not a step count and
      no rate converts it, so the bound — never the raw number — is what
      the ledger keeps, and the charge never exceeds the reservation by
      construction.

    The token attestation itself still rides the journal — the terminal
    row's ``usage_note`` (external children) and the delegating caller's
    telemetry (internal children) — exactly §(a)5's disposition.

    The attestation arrives in two shapes, and the structured one is
    authoritative: ``result.usage`` (the typed
    :class:`~paa.agents.invocation.InvocationUsage` INV-06 §(a)1 names) is
    read first — a known total (the split's sum, or the directly attested
    ``total_tokens`` an in-process child reports) converts under the same
    bound rule (zero → zero, positive → the bound), an ``unavailable``
    provenance or an attestation that leaves the total unknown is
    honest-unknown. The internal adapter fills the structured field, so
    the legacy bridge below serves the external children (ACP and
    command — their adoption is deferred to T-307): the internal
    adapter's fixed ``tokens_consumed=N latency_ms=M model_used=K``
    note (the first field) no longer reaches the bridge, because its
    result carries the typed field. The bridge's parse is strict, not a
    regex: a note whose first field is not ``tokens_consumed=<ASCII
    digits>`` — a different rendering, a negative, a float, a
    non-ASCII digit, garbage — converts to ``None`` (unknown usage),
    never a guessed or coerced number, and its zero converts to unknown
    too (the gate above). When the external adapters adopt the
    structured field the bridge retires entirely.
    """
    if not attestation:
        # No result ever returned — a refusal, a crash, a cancellation, or
        # a child that never started: usage genuinely unknown.
        return None
    result = attestation[0]
    if result.usage is not None:
        # INV-06 §(a)1's typed attestation is the authority: no string
        # parsing, and the provenance label decides honesty (an
        # "unavailable" attestation is the explicit unknown, never a
        # zero; an attestation without a known total — a one-sided split
        # with no total — leaves the total unknown).
        usage = result.usage
        if usage.provenance == "unavailable":
            return None
        tokens = usage.tokens_consumed
        if tokens is None:
            return None
        return 0 if tokens == 0 else reserved
    note = result.usage_note
    if note is None:
        # The adapter attested no usage (a timed-out or cancelled child):
        # unknown, never invented.
        return None
    head, _, _rest = note.partition(" ")
    key, _, value = head.partition("=")
    if key != "tokens_consumed" or not value.isascii() or not value.isdigit():
        # A shape this settle does not recognise — a different rendering,
        # a negative, a float, garbage, or a non-ASCII digit
        # (``str.isdigit`` alone admits those: ``int`` refuses some and
        # silently folds others, so the check is ASCII-exact) — is
        # honest-unknown, never a coerced count (the malformed-usage rule
        # INV-06 §(d) states).
        return None
    if int(value) == 0:
        # R-W2-002's gate: the bridge's zero is the legacy int seam's
        # default-0 (INV-06 §(b) — missing usage reads as zero), an
        # under-count not an observation, indistinguishable from "never
        # attested" in a string. Release-on-zero is the typed
        # attestation's rule above; the bridge's zero stays an
        # unknown-usage charge so a worker cell that attests nothing
        # cannot settle free.
        return None
    return reserved


#: The role a package-created gate question is keyed under at v1 (INV-05
#: §C2's design, option (a)): a package is not a stage, so keying the
#: question per stage vocabulary would be a lie; the honest v1 options were
#: a fixed role or a vocabulary change, and the vocabulary stays frozen —
#: every package gate asks as the serving run's worker role, and the
#: payload's ``origin`` (``kind: package`` with the run/seq/package facts)
#: is what distinguishes it in the operator path.
_PACKAGE_GATE_ROLE = AgentRole.WORKER


class OrchestratorGateSink:
    """The pipelines ``GateSink`` backed by the orchestrator's own gate.

    INV-05 §C2's design: a package's ``ctx.gate`` request — parsed on the
    wire by :class:`paa.pipelines.rpc_contracts.GateRequest` — parks today
    as a journalled call row with a run-scoped id the default sink minted
    (``_RunScopedGateSink`` in ``paa.pipelines.rpc_host``), invisible to
    every operator surface. This sink routes the request through
    :meth:`ChiefOrchestrator.open_gate_with_id` — the one place a gate is
    opened — so the serving lineage gains the
    ``AWAITING_HUMAN_ATTESTATION`` row every operator surface reads (the
    CLI status table's awaiting row, the TUI panel, the API projection,
    recovery's parked-on-human-gate handling), and the id handed back to
    the package is the discriminator the operator path answers
    (:meth:`ChiefOrchestrator.clear_human_gate`) — minted by the
    orchestrator, never self-minted here: a second gate authority is
    exactly what the spec forbids.

    The class matches the ``GateSink`` protocol (``paa.pipelines.rpc_host``)
    structurally, without importing it: the RPC host module is the wire
    transport's own, and pulling it into the agents layer for a protocol
    this class satisfies by shape would buy nothing but the import — the
    sink's ``open_gate(request, *, origin) -> str`` is the protocol's shape.

    The payload carries the full question text — the operator row is the
    one surface whose point is readability (the pipeline call journal keeps
    the question only as a digest, §6.4's redaction) — plus the request's
    evidence refs and the origin facts the seam supplies, copied verbatim
    into ``payload["origin"]`` (``kind: package``, the run id, the seq, the
    package and its version): the origin is the only thing that
    distinguishes a package-created gate in the operator path.

    Replay safety is the gate machinery's own (ADR-0034's answered-ordinal
    discriminators): a redelivery of an unanswered question re-mints the
    same discriminator, the ledger's idempotency key
    (correlation | event_type | attempt | discriminator) suppresses the
    duplicate row, and this sink returns the same id; a genuinely new
    question can only be asked after the previous one was answered, so its
    ordinal — and its id — differ. Only a real caller (CLI/TUI/API)
    clears: nothing in the automated path can, which is what makes the
    row meaningful.
    """

    def __init__(
        self, orchestrator: ChiefOrchestrator, agent_ctx: AgentContext
    ) -> None:
        self._orchestrator = orchestrator
        self._ctx = agent_ctx

    async def open_gate(
        self, request: GateRequest, *, origin: Mapping[str, Any]
    ) -> str:
        """Open the gate for one package request and return its id.

        ``origin`` is the seam's host-derived fact mapping (``kind``,
        ``run_id``, ``seq``, ``package``, ``package_version``) — the
        host's own facts, never caller-supplied on the wire — copied
        verbatim: an unexpected key rides along rather than being dropped,
        and a missing one rides as its honest absence.
        """
        from paa.pipelines.rpc_contracts import GATE_QUESTION_MAX_BYTES

        question_bytes = len(request.question.encode("utf-8"))
        if question_bytes > GATE_QUESTION_MAX_BYTES:
            # The wire's own parse bounds the question; a request built
            # directly bypassed it, and the operator row is not the surface
            # an unbounded question lands on. A host-contract breach
            # raises — this is not a child outcome to normalize.
            raise ValueError(
                "a gate question may not exceed "
                f"{GATE_QUESTION_MAX_BYTES} bytes, got {question_bytes}"
            )
        payload: dict[str, Any] = {
            "question": request.question,
            "evidence": dict(request.evidence),
            "origin": dict(origin),
        }
        discriminator, _projection = await self._orchestrator.open_gate_with_id(
            self._ctx, _PACKAGE_GATE_ROLE, payload
        )
        return discriminator


def _abandon_child_budget(orchestrator: Any, child_ctx: Any) -> None:
    """Release the lineage reservation when the adapter proves no spawn occurred."""
    ledger = orchestrator._budget_ledgers.get(child_ctx.correlation_id)
    if ledger is not None:
        ledger.abandon(str(child_ctx.task_id))


def _abandon_child_failure(orchestrator: Any, child_ctx: Any, exc: PaaError) -> str:
    """Record the same bounded refusal detail after abandoning pre-launch spend."""
    _abandon_child_budget(orchestrator, child_ctx)
    return _child_detail(exc.message, exc.details.get("reason"))


def _spawn_fate(
    orchestrator: Any, child_ctx: Any, result: Any
) -> tuple[EventType, str | None, bool, bool]:
    """Map an adapter result, abandoning only an explicit no-spawn outcome."""
    if result.exit_state == "spawn_refused":
        _abandon_child_budget(orchestrator, child_ctx)
    return _child_terminal_fate(result)


def _retain_worker_scratch(orchestrator: Any, correlation_id: uuid.UUID) -> None:
    """Mark the run's lineage active in the worker's scratch bookkeeping.

    The run door's opening half of the #412 seam whose closing half — the
    jail's release — rides ``_discard_dispatch_lineage_state``: the
    worker's fallback jail for a workspace-less task lives between worker
    calls for the run's duration (awaiting the critic, the ledger emit, a
    retry), so the run marks it un-evictable until the same ``finally``
    that discards the lineage's dispatch state releases it. Module-level
    and at the file's tail, mirroring ``_abandon_child_budget``'s shape,
    because the dispatch-authority region above is pinned by the docs'
    line citations and this module keeps its tail as the insertion zone.
    Reached through the registry and checked by type for the same reason
    the discard is: only the WorkerCell owns scratch to retain.
    """
    from paa.agents.reasoning import WorkerCell

    worker = orchestrator._agents.get("worker")
    if isinstance(worker, WorkerCell):
        worker.retain_scratch(str(correlation_id))
