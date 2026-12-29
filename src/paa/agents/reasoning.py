"""Planner, critic and the optional router — the model-using agents.

Every agent here works with **no model configured**, falling back to a
deterministic path. That is not a convenience for tests; it is what lets the
runtime keep operating when Ollama is down or an API key expires. A cognitive
OS that stops functioning because a model endpoint is unreachable is not an
operating system.
"""

from __future__ import annotations

import json
import re
import shlex
import tempfile
from pathlib import Path
from typing import Any, Protocol

import structlog

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.core.types import AgentRole, ComplexityModality

__all__ = [
    "WORKSPACE_METADATA_KEY",
    "CriticReviewer",
    "ModelLike",
    "StrategicPlanner",
    "TaskRouter",
]

log = structlog.get_logger(__name__)

#: The ``AgentContext.metadata`` key that carries a task's workspace into
#: the worker sandbox.
#:
#: One constant, named in one place, because the key is a **contract between
#: two modules**: a producer (the orchestrator's run context, a pipeline
#: facade) sets it and :class:`WorkerCell` reads it. Two independent string
#: literals — one per side — are a key that drifts the day one side is
#: renamed: the producer writes a name the worker no longer reads, the jail
#: silently falls back to scratch, and both sides still look correct in a
#: diff. Producers import this constant; the worker reads no other spelling.
WORKSPACE_METADATA_KEY = "workspace_path"


class ModelLike(Protocol):
    """Minimal surface the reasoning agents need from a model provider.

    Deliberately narrow: it keeps these agents decoupled from
    ``paa.models`` and makes a test double a five-line class.
    """

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]: ...


_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["execution_steps"],
    "properties": {
        "execution_steps": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["index", "action"],
                "properties": {
                    "index": {"type": "integer"},
                    "action": {"type": "string"},
                    # The worker executes only ``step["command"]``. Without
                    # this property the schema never asked the model for an
                    # argv list, so every model-authored plan ran the
                    # worker's no-op default and the requested work never
                    # happened. The prompt below asks for it explicitly.
                    "command": {"type": "array", "items": {"type": "string"}},
                    # Issue #402's declaration source: the one step
                    # property a model-authored plan may carry that the
                    # worker routes somewhere other than its own sandbox —
                    # ``WorkerCell._delegate_subtasks`` produces each entry
                    # through ``Agent.delegate`` before the step's command
                    # runs. Bounded at three work orders per step, the same
                    # bound the prompt below states, so a plan cannot fan
                    # out through the mediator unasked.
                    "subtasks": {
                        "type": "array",
                        "maxItems": 3,
                        "items": {
                            "type": "object",
                            "required": ["agent", "goal"],
                            "properties": {
                                "agent": {"type": "string"},
                                "goal": {"type": "string"},
                            },
                        },
                    },
                    "agent": {"type": "string"},
                    "requires": {"type": "array", "items": {"type": "string"}},
                    "mutates": {"type": "boolean"},
                    "risk_profile": {"type": "number"},
                },
            },
        },
        "step_requirements": {"type": "object"},
    },
}


class StrategicPlanner(Agent):
    """Turns a goal plus context into an ordered, budgeted step array.

    RFC §2.1 agent 3. Bounded by ``max_plan_nodes()`` and the modality token
    ceiling; one retry on schema failure, then it gives up and lets the
    orchestrator escalate rather than shipping a malformed plan.
    """

    role = AgentRole.STRATEGIC_PLANNER
    can_delegate = False

    def __init__(self, *, model: ModelLike | None = None, max_retries: int = 1, **kw: Any) -> None:
        super().__init__(**kw)
        self._model = model
        self._max_retries = max_retries

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        if ctx.modality is ComplexityModality.SIMPLE:
            # Defensive: the orchestrator bypasses the planner at SIMPLE.
            return AgentResult.failure("planner must not run at SIMPLE modality")

        goal = message.payload.get("goal", "")
        context = message.payload.get("context", {})
        ceiling = ctx.profile.max_plan_nodes()

        if self._model is None:
            return self._deterministic_plan(goal, ceiling)

        prompt = self._prompt(goal, context, ceiling)
        last_error: str | None = None

        for attempt in range(self._max_retries + 1):
            try:
                raw = await self._model.complete_structured(
                    prompt,
                    _PLAN_SCHEMA,
                    max_tokens=ctx.profile.token_ceiling,
                    # Forward routing context so the model layer can make a
                    # modality-aware escalation decision. A plain provider
                    # ignores these; the escalation router uses them.
                    modality=ctx.modality,
                    permission_mode=ctx.permission_mode,
                    correlation_id=ctx.correlation_id,
                    reason="strategic planning",
                )
                steps = self._normalise(raw.get("execution_steps", []))
                if not steps:
                    raise ValueError("planner returned an empty step array")
                if len(steps) > ceiling:
                    raise ValueError(
                        f"plan has {len(steps)} steps, ceiling is {ceiling} "
                        f"for {ctx.modality.value}"
                    )
                return AgentResult.success(
                    {
                        "execution_steps": steps,
                        "step_requirements": raw.get("step_requirements", {}),
                    },
                    tokens_consumed=_plan_call_tokens(prompt, raw),
                    confidence=0.8,
                )
            except Exception as exc:
                last_error = str(exc)
                log.warning("planner.attempt_failed", attempt=attempt, error=last_error)

        return AgentResult.failure(f"planning failed after retries: {last_error}")

    def _deterministic_plan(self, goal: str, ceiling: int) -> AgentResult[dict[str, Any]]:
        """Split a goal on obvious conjunctions. Crude but honest.

        Used when no model is available. It will not decompose well, which is
        exactly why the result carries low confidence — the policy gate and
        critic then apply more scrutiny.
        """
        parts = [p.strip() for p in re.split(r"\b(?:then|and then|;|\n)\b", goal) if p.strip()]
        steps: list[dict[str, Any]] = [
            {"index": i, "action": part, "agent": "worker", "requires": [], "mutates": True}
            for i, part in enumerate(parts[:ceiling])
        ] or [{"index": 0, "action": goal, "agent": "worker", "requires": [], "mutates": True}]
        # Deliberately declaration-free (issue #402): a ``subtasks``
        # declaration is a routing decision — which agent, for what goal —
        # and this splitter has no basis for one. The schema and the prompt
        # above are the wired declaration source; a target invented here
        # would either guess an agent the goal never named (a guess the
        # mediator's manifest gate fails loudly, taking the step with it)
        # or name ``worker`` itself (the length-one cycle the delegation
        # graph refuses). No declaration is the honest deterministic plan.

        log.info("planner.deterministic_fallback", steps=len(steps))
        return AgentResult.success(
            {"execution_steps": steps, "step_requirements": {}},
            confidence=0.35,
            telemetry={"deterministic_fallback": True},
        )

    #: Step keys the normaliser coerces to a known type. Everything else on a
    #: step is passed through untouched (see below).
    _COERCED_KEYS = frozenset(
        {"index", "action", "agent", "requires", "mutates", "risk_profile"}
    )

    @staticmethod
    def _requires_list(value: Any) -> list[str]:
        """Validate ``requires`` instead of coercing it.

        The old coercion, ``list(step.get("requires", []))``, turned the
        string ``"db"`` into ``['d', 'b']`` — two garbage slot names the
        context builder then matched against, silently corrupting which
        primitives a step is judged to need (and a policy-gate-relevant
        semantic change nobody notices). Only a real list of strings passes;
        anything else is dropped with a named warning, the same posture the
        schema's own type declaration claims but a best-effort provider does
        not guarantee.
        """
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            log.warning("planner.step_requires_wrong_type", value=repr(value))
            return []
        return list(value)

    @staticmethod
    def _mutates_flag(value: Any) -> bool:
        """Validate ``mutates`` instead of coercing it; fail safe True.

        ``bool("false")`` is ``True`` — the safe direction by luck, but a
        policy-gate semantics change nobody notices, and ``bool(0)`` is the
        *unsafe* direction. Only a real bool passes; anything else logs a
        named warning and the fail-safe ``True`` (treat the step as
        mutating) wins.
        """
        if not isinstance(value, bool):
            log.warning("planner.step_mutates_wrong_type", value=repr(value))
            return True
        return value

    def _normalise(self, steps: list[Any]) -> list[dict[str, Any]]:
        """Coerce the known fields to their types, and **preserve everything else**.

        Passing extra keys through is a security requirement, not a nicety. A
        step's ``command`` / ``required_permissions`` / ``path`` are exactly
        what the policy agent scans and the worker executes; dropping unknown
        keys here (as an earlier version did) meant a dangerous ``command``
        never reached the policy gate *or* the sandbox — the plan looked benign
        because the teeth had been filed off between planning and review.

        ``requires`` and ``mutates`` are **validated**, not coerced: the
        model emits them into policy-gate and context-builder semantics, and
        a silently mis-typed value flips that meaning instead of failing.
        See :meth:`_requires_list` / :meth:`_mutates_flag`.
        """
        out: list[dict[str, Any]] = []
        for i, step in enumerate(steps):
            if not isinstance(step, dict) or not step.get("action"):
                continue
            passthrough = {k: v for k, v in step.items() if k not in self._COERCED_KEYS}
            out.append(
                {
                    **passthrough,
                    "index": int(step.get("index", i)),
                    "action": str(step["action"]),
                    "agent": str(step.get("agent", "worker")),
                    "requires": self._requires_list(step.get("requires", [])),
                    "mutates": self._mutates_flag(step.get("mutates", True)),
                    "risk_profile": float(step.get("risk_profile", 0.0)),
                }
            )
        return out

    def _prompt(self, goal: str, context: dict[str, Any], ceiling: int) -> str:
        elements = context.get("elements", [])
        rendered = "\n".join(f"- {e.get('content', '')}" for e in elements[:40])
        return (
            "Decompose the goal into an ordered execution plan.\n"
            f"Emit at most {ceiling} steps. Each step must be independently executable.\n"
            "Each step must carry a ``command``: the argv list (executable + arguments)\n"
            "the sandbox worker runs for that step. A step without a command does nothing.\n"
            "A step that needs another agent's work first may declare ``subtasks``:\n"
            "at most 3, each an object with an ``agent`` and a short imperative ``goal``.\n\n"
            f"GOAL:\n{goal}\n\nVERIFIED CONTEXT:\n{rendered or '(none)'}\n\n"
            "Return JSON matching the schema. Do not invent facts absent from the context."
        )


class CriticReviewer(Agent):
    """Reviews a step's output before it may be committed. RFC §2.1 agent 7.

    **The deterministic verdict is authoritative and can only be downgraded.**
    An LLM saying PASS can never overturn an AST rejection or a failing test
    suite. This is RFC §13's "remove untrusted LLM critics from the security
    loop", implemented as an ordering constraint: deterministic checks run
    first, and a FAIL returns immediately without the model being consulted at
    all.
    """

    role = AgentRole.CRITIC
    can_delegate = False

    def __init__(
        self,
        *,
        model: ModelLike | None = None,
        validation_engine: Any = None,
        max_rejections: int = 2,
        **kw: Any,
    ) -> None:
        super().__init__(**kw)
        self._model = model
        self._validator = validation_engine
        self._max_rejections = max_rejections

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        output = message.payload.get("output") or {}
        findings: list[dict[str, Any]] = []

        deterministic_ok = await self._deterministic(output, findings)
        if not deterministic_ok:
            # Short-circuit: the model is never asked. It cannot argue a
            # failing test suite into passing if it is never consulted.
            log.info(
                "critic.deterministic_reject",
                correlation_id=str(ctx.correlation_id),
                findings=len(findings),
            )
            return AgentResult.success(
                {"verdict": "FAIL_REJECT_RETRY", "findings": findings, "source": "deterministic"},
                confidence=1.0,
            )

        if self._model is None:
            return AgentResult.success(
                {"verdict": "PASS", "findings": findings, "source": "deterministic"},
                confidence=0.9,
            )

        try:
            review = await self._model.complete_structured(
                self._prompt(message.payload),
                _REVIEW_SCHEMA,
                max_tokens=2048,
                modality=ctx.modality,
                permission_mode=ctx.permission_mode,
                correlation_id=ctx.correlation_id,
                reason="qualitative review",
            )
            verdict = str(review.get("verdict", "PASS"))
            if verdict not in ("PASS", "FAIL_REJECT_RETRY", "FAIL_ESCALATE"):
                verdict = "FAIL_REJECT_RETRY"  # unparseable review is not a pass
            findings.extend(review.get("findings", []))
            return AgentResult.success(
                {"verdict": verdict, "findings": findings, "source": "hybrid"}, confidence=0.75
            )
        except Exception as exc:
            # A critic outage must not block a deterministically-valid result.
            log.warning("critic.model_unavailable", error=str(exc))
            return AgentResult.success(
                {"verdict": "PASS", "findings": findings, "source": "deterministic_degraded"},
                confidence=0.6,
            )

    async def _deterministic(self, output: dict[str, Any], findings: list[dict[str, Any]]) -> bool:
        """Run host-side checks. Returns False on any hard failure."""
        if self._validator is None:
            return True
        try:
            report = await self._validator.validate(output)
        except Exception as exc:
            findings.append({"rule": "validation_engine", "message": str(exc)})
            return False  # an unusable validator fails closed

        ok = bool(getattr(report, "passed", getattr(report, "ok", True)))
        findings.extend(getattr(report, "findings", []) or [])
        return ok

    def _prompt(self, payload: dict[str, Any]) -> str:
        """Render the review prompt, including the step the output must satisfy.

        The prompt used to name only ``STEP: {step_index}`` — a number —
        while instructing the model to review the output "against the step it
        was meant to satisfy": a reviewer given the intent as an index
        cannot compare output to intent at all. The pipeline now threads the
        step dict into the message payload, so its action and command are
        rendered here (bounded: a long command is a hint, not the review's
        subject, and the prompt already caps the output side).
        """
        step = payload.get("step") or {}
        action = str(step.get("action") or "")[:300]
        command = step.get("command")
        if isinstance(command, (list, tuple)):
            rendered = " ".join(str(part) for part in command)
        elif command is None:
            rendered = ""
        else:
            rendered = str(command)
        lines = [
            "Review this execution output against the step it was meant to satisfy.",
            "Deterministic checks have already PASSED; look for semantic problems only.",
            "",
            f"STEP {payload.get('step_index')}: {action}".rstrip(),
        ]
        if rendered:
            lines.append(f"COMMAND: {rendered[:300]}")
        lines.append("")
        lines.append(f"OUTPUT:\n{json.dumps(payload.get('output', {}), indent=2)[:4000]}")
        return "\n".join(lines)


_REVIEW_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["verdict"],
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "FAIL_REJECT_RETRY", "FAIL_ESCALATE"]},
        "findings": {"type": "array", "items": {"type": "object"}},
    },
}


class TaskRouter(Agent):
    """Optional request classifier and decomposer.

    SPEC DEVIATION (docs/adr/0011). The RFC puts a router in front of every
    task. Per explicit user direction it is **optional**, and
    :meth:`should_route` is the bypass:

    * A caller who names a target agent has already routed the task.
    * With fewer than ``min_agents`` eligible, routing is overhead — there is
      no meaningful choice to make.

    **Wired at intake (issue #404).** The call site this class used to
    lack — its own docstring admitted "constructed, registered, and not
    yet invoked" — is ``ChiefOrchestrator._route_request``: ``submit``
    consults the router when the choice is real, journals its modality and
    decomposition on the ``TASK_REQUESTED`` record before ``TASK_QUEUED``,
    and fails open to the deterministic heuristic when this agent declines
    or cannot answer. A caller who passes an explicit ``modality`` is
    treated like one who names a target agent — the classification is
    already made, so the router is not consulted.

    When it *is* consulted it uses an LLM rather than a small classifier.
    The user's reasoning is right: a compact intent classifier sees the request
    string but not the surrounding project state, so it cannot tell "fix the
    login bug" (one file) from "fix the login bug" (an auth rewrite). A model
    given the context packet can. The no-model and degraded paths below do
    not classify at all — they echo the modality the consult context carried
    (the heuristic's guess, by the orchestrator's construction) and only
    decompose; the intake reads that echo as exactly what it is, a
    pass-through, not a classification.
    """

    role = AgentRole.ROUTER
    can_delegate = False

    def __init__(
        self, *, model: ModelLike | None = None, min_agents: int = 3, **kw: Any
    ) -> None:
        super().__init__(**kw)
        self._model = model
        self._min_agents = min_agents

    def should_route(self, *, target_agent: str | None, eligible_agents: int) -> bool:
        """Whether routing is worth doing at all."""
        if target_agent:
            return False
        return eligible_agents >= self._min_agents

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        goal = message.payload.get("goal", "")
        candidates: list[str] = list(message.payload.get("eligible_agents", []))

        if self._model is None:
            return AgentResult.success(
                {
                    "modality": ctx.modality.value,
                    "sub_requests": self.decompose_deterministic(goal),
                    "candidate_agents": candidates[:3],
                    "source": "deterministic",
                },
                confidence=0.4,
            )

        try:
            routed = await self._model.complete_structured(
                self._prompt(goal, candidates),
                _ROUTE_SCHEMA,
                max_tokens=1024,
                modality=ctx.modality,
                permission_mode=ctx.permission_mode,
                correlation_id=ctx.correlation_id,
                reason="request routing",
            )
            # The model layer's own contract (``minimal_instance_for_schema``'s
            # docstring): a structured answer that is exactly the schema's
            # minimal instance is *valid, not meaningful* — every string a
            # placeholder. That is the shape an echo/offline stand-in returns
            # for a schema it never really classifies, and issue #404's
            # regression: the placeholder's first enum value (SIMPLE) rode
            # into the intake and downgraded the heuristic's STANDARD to a
            # commandless plan. A placeholder is a model-that-cannot-answer,
            # so it takes the degraded path: the deterministic echo of the
            # consult context's modality, never a classification.
            # Inline import on purpose — the ``_context_for`` precedent:
            # this module's import block is pinned by a hundred-odd
            # ``path:line`` citations, and the import runs once per route.
            from paa.models.base import minimal_instance_for_schema

            if routed == minimal_instance_for_schema(_ROUTE_SCHEMA):
                log.info(
                    "router.model_placeholder_answer",
                    correlation_id=str(ctx.correlation_id),
                )
                return AgentResult.success(
                    {
                        "modality": ctx.modality.value,
                        "sub_requests": self.decompose_deterministic(goal),
                        "candidate_agents": candidates[:3],
                        "source": "deterministic_degraded",
                    },
                    confidence=0.35,
                )
            return AgentResult.success(
                {
                    "modality": routed.get("modality", ctx.modality.value),
                    "sub_requests": routed.get("sub_requests", []) or [goal],
                    "candidate_agents": routed.get("candidate_agents", candidates[:3]),
                    "source": "model",
                },
                confidence=0.75,
            )
        except Exception as exc:
            log.warning("router.model_unavailable", error=str(exc))
            return AgentResult.success(
                {
                    "modality": ctx.modality.value,
                    "sub_requests": self.decompose_deterministic(goal),
                    "candidate_agents": candidates[:3],
                    "source": "deterministic_degraded",
                },
                confidence=0.35,
            )

    @staticmethod
    def decompose_deterministic(goal: str) -> list[str]:
        """Split on explicit conjunctions. Used without a model."""
        parts = [
            p.strip()
            for p in re.split(r"\b(?:then|and then|after that|;|\n)\b", goal)
            if p.strip()
        ]
        return parts or [goal]

    def _prompt(self, goal: str, candidates: list[str]) -> str:
        return (
            "Classify this request and break it into independent sub-requests.\n"
            f"Available agents: {', '.join(candidates) or '(none)'}\n"
            "Choose a modality: SIMPLE, STANDARD, COMPLEX, or MAX.\n\n"
            f"REQUEST:\n{goal}\n"
        )


_ROUTE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["modality", "sub_requests"],
    "properties": {
        "modality": {"type": "string", "enum": ["SIMPLE", "STANDARD", "COMPLEX", "MAX"]},
        "sub_requests": {"type": "array", "items": {"type": "string"}},
        "candidate_agents": {"type": "array", "items": {"type": "string"}},
    },
}


#: The ceiling on retained per-lineage scratch jails (issue #412). The
#: orchestrator's lineage discard is the primary cleanup — every run that
#: ends releases its jail — so the cap exists for the lineages whose discard
#: never fires: a host that drives the worker without the run door, or a
#: crash between allocation and release. A module constant (not a settings
#: field) because it is a leak bound, not policy: generous by design, it
#: must exceed the process's concurrent undeclared-workspace lineages, and
#: the eviction below says so loudly when legitimate load ever reaches it.
_SCRATCH_CAP = 128


class _ScratchJail:
    """One lineage's fallback jail, plus the bookkeeping its lifecycle needs.

    ``in_flight`` counts the steps currently running in the jail, so both
    cleanup paths — the lineage's release and the LRU cap's eviction — can
    refuse to delete a directory a step is still using. ``discard_pending``
    marks a jail whose lineage already ended while a step was in flight: the
    last step's exit disposes it, so the release that named it never breaks
    the run it was called on.

    A plain class (not a ``@dataclass``) because this module's import block
    is pinned by a hundred-odd ``path:line`` citations across the docs — a
    new import at the top renumbers every line below it, and the docs'
    reference lock exists to keep that promise from rotting. Everything
    this fix adds therefore lives at or below the class it belongs to.
    """

    __slots__ = ("discard_pending", "in_flight", "path")

    def __init__(self, path: str) -> None:
        self.path = path
        self.in_flight = 0
        self.discard_pending = False


class WorkerCell(Agent):
    """Executes one plan step inside a sandbox. RFC §2.1 agent 6.

    Never applies its own patch. The worker returns a diff; the host validates
    and commits it (RFC §14.3). That separation is what makes a compromised
    worker survivable — it can propose a bad change but cannot land one.

    It is also the wired pipeline's delegation *producer* (issue #402): a
    step may declare subtasks — ``{"subtasks": [{"agent": ..., "goal": ...}]}``
    — and :meth:`handle` routes each one through :meth:`Agent.delegate`, the
    base class's one door to the mediator. That is what ``can_delegate``
    below has always claimed and, until the producer landed, never once
    done: every shipped caller invoked the worker directly and no agent ever
    produced a delegation, leaving the dispatcher, the subagent registry, the
    BudgetLedger and the DelegationGraph unreachable from a wired run.
    """

    role = AgentRole.WORKER
    can_delegate = True

    def __init__(
        self,
        *,
        sandbox: Any = None,
        workspace: str | Path | None = None,
        scratch_cap: int = _SCRATCH_CAP,
        **kw: Any,
    ) -> None:
        from paa.core.types import Permission

        super().__init__(**kw)
        self._sandbox = sandbox
        self._workspace = workspace
        #: Per-lineage scratch jails for tasks that declared no workspace.
        #:
        #: Keyed by correlation id so the steps of one task share one jail
        #: (a plan's step two may build on step one's files) while separate
        #: tasks never see each other's scratch. Insertion order is LRU
        #: order: a released jail is popped, a reused one re-inserted at the
        #: tail, so eviction always selects the oldest *finished* lineage's
        #: jail first. The directory no longer outlives the lineage — the
        #: orchestrator's discard of the lineage's state releases it
        #: (:meth:`release_scratch`), and ``scratch_cap`` is the safety net
        #: for a lineage whose discard never fires — so a long-lived daemon
        #: neither retains every correlation id in memory nor one directory
        #: per task on disk. What /tmp cleanup is left to handle is the one
        #: dir leaked by a crash between allocation and release: the posture
        #: the daemon's startup states once, at startup.
        self._scratch: dict[str, _ScratchJail] = {}
        #: The safety-net ceiling on retained jails (issue #412); the
        #: rationale is on ``_SCRATCH_CAP``.
        self._scratch_cap = scratch_cap
        #: Run-level retains — the run door's half of the jail's lifecycle.
        #: The orchestrator marks a lineage active for its run's duration
        #: (:meth:`retain_scratch`) and drops the mark in the same
        #: ``finally`` that releases the jail (:meth:`release_scratch`).
        #: A lineage that is mid-run sits *between* worker calls — awaiting
        #: the critic, the ledger emit, a step retry — with ``in_flight``
        #: at zero while its earlier steps' files still sit in the jail,
        #: so the eviction skips these keys exactly as it skips an
        #: in-flight one: idle is not finished (issue #412's review).
        self._scratch_run_retains: dict[str, int] = {}
        self.required_permissions = (Permission.SANDBOX_RUN,)

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[dict[str, Any]]:
        step = message.payload.get("step", {})
        index = message.payload.get("index", 0)

        if self._sandbox is None:
            # A placeholder cannot be reported as successful execution:
            # downstream validation and orchestration treat ok=True as proof
            # that the worker step actually ran.
            reason = (
                f"sandbox is not configured; worker step {index} was not executed. "
                "Configure a sandbox backend before dispatching worker tasks."
            )
            log.error(
                "worker.no_sandbox_configured",
                step_index=index,
                detail=reason,
            )
            return AgentResult.failure(
                reason,
                telemetry={"no_sandbox_configured": True, "step_executed": False},
            )

        # Issue #402: the step may declare subtasks — work orders for other
        # agents — under ``subtasks``. Each is produced through
        # :meth:`Agent.delegate` (the base class's one door to the mediator)
        # before the step's own sandbox command runs, so the manifest
        # capability checks, the budget reservation and the recursion guard
        # all execute for a step that named no agent up front. A refused or
        # failed subtask is this step's failure — the stage records it per
        # attempt and owns the retry — and a step with no ``subtasks`` never
        # enters this path at all.
        delegated = await self._delegate_subtasks(step, index, ctx)
        if delegated is not None and not delegated.ok:
            return delegated

        from paa.sandbox.base import SandboxSpec

        profile = ctx.profile
        workspace = self._workspace_for(ctx)
        self._scratch_retain(str(ctx.correlation_id), workspace)
        # The reference taken above goes back on *every* exit from this run:
        # success and failure return below, an exception the base class will
        # catch, and a cancellation of the run — the finally runs for all of
        # them, so a step that never finished cannot pin its lineage's jail
        # past the lineage's own end (issue #412's in-flight guarantee). The
        # spec construction sits inside the try for the same reason: a
        # malformed model-authored step — a command list holding a
        # non-string (pydantic rejects it) or a string command with an
        # unbalanced quote (``shlex.split`` raises) — never reaches the
        # sandbox, and an unpaired retain on that path would leave
        # ``in_flight`` stuck at one: the jail un-evictable under the cap,
        # undeletable by the release, pinned for the process lifetime —
        # the exact leak #412 was filed to close.
        try:
            spec = SandboxSpec(
                # ``python`` is not guaranteed on modern Linux (PEP 394); ``python3``
                # is the reliable name and already lives in the sandbox's minimal,
                # non-widened PATH (``/usr/local/bin:/usr/bin:/bin``). Using it keeps
                # the security property of ``build_child_env`` intact while letting a
                # host that only ships ``python3`` run sandboxed steps.
                command=self._command_for(step) or ["python3", "-c", "pass"],
                workspace_path=workspace,
                env=self._packet_env(message.payload.get("context_packet")),
                memory_mb=profile.memory_mb,
                cpu_cores=profile.cpu_cores,
                # Passed through untouched. ``None`` (MAX) is the documented
                # "no wall-clock kill — the step blocks on a human" contract
                # (ModalityProfile.timeout_seconds, SandboxSpec.timeout_seconds);
                # the ``or 30.0`` that used to sit here silently armed a kill on
                # exactly the one modality that forbids one, and would also have
                # remapped any future 0.0 profile value to 30.0.
                timeout_seconds=profile.timeout_seconds,
                allow_network=False,
                recursion_depth=ctx.recursion_depth,
                parent_task_id=str(ctx.parent_task_id) if ctx.parent_task_id else None,
            )
            result = await self._sandbox.run(spec)
        finally:
            self._scratch_step_done(str(ctx.correlation_id), workspace)
        if result.timed_out or result.exit_code != 0:
            return AgentResult.failure(
                f"sandbox step {index} failed (exit={result.exit_code}, "
                f"timed_out={result.timed_out})",
                telemetry={
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "peak_rss_mb": result.peak_rss_mb,
                    "stderr": (result.stderr or "")[:2000],
                },
            )

        telemetry: dict[str, Any] = {
            "peak_rss_mb": result.peak_rss_mb,
            "backend": result.backend,
            # ``.name`` (``"NONE"``), not ``.value`` (an int enum):
            # the observe bundle already records the level by name, and
            # the ledger payload below keeps only string facts.
            "isolation_level": result.isolation_level.name,
        }
        if delegated is not None and delegated.value is not None:
            # The producer's receipt (issue #402): how many declared subtasks
            # ran through the mediator. A count, not the children's text —
            # each child's own outcome is the mediator's journal's to record
            # (``SUBAGENT_DISPATCH_ASSIGNED`` and its siblings), and
            # re-attesting it here would be a second, weaker copy of the
            # truth.
            telemetry["delegated_subtasks"] = delegated.value["delegated_subtasks"]
        return AgentResult.success(
            {
                "step_index": index,
                "patch": result.stdout,
                "stdout": result.stdout,
                "exit_code": result.exit_code,
                # The jail the step actually ran in. The declared-workspace
                # contract is wired producer-side (metadata → child() →
                # SandboxSpec); carrying the resolved path back out closes
                # the loop for a validator that must diff against the tree
                # the step ran in, and makes "which jail was used?"
                # answerable from the result alone.
                "workspace_path": workspace,
            },
            latency_ms=result.duration_ms,
            # #87: the backend fact rides the success path because the
            # success path is exactly where a dry-run step is
            # indistinguishable from real execution — the DryRunSandbox
            # answers a canned ``exit_code=0`` and the run reads as
            # committed work all the way to MUTATION_COMMITTED unless this
            # fact survives the trip to the ledger's step rows.
            telemetry=telemetry,
        )

    async def _delegate_subtasks(
        self, step: dict[str, Any], index: int, ctx: AgentContext
    ) -> AgentResult[dict[str, Any]] | None:
        """Produce the step's declared subtasks through :meth:`Agent.delegate`.

        A subtask is declared on the step dict — the same free-form step
        vocabulary the planner's passthrough carries (``_PLAN_SCHEMA``
        declares ``subtasks`` and the prompt asks for it, and the key
        survives :meth:`StrategicPlanner._normalise` untouched like every
        non-coerced key, so a hand-authored plan or a caller-built step
        can declare them too) — as ``{"subtasks": [{"agent": ..., "goal": ...}, ...]}``.
        Each declared subtask rides the base class's one delegation door,
        so the mediator's manifest resolution, budget reservation and
        recursion guard run for it: the machinery a worker step held
        ``can_delegate = True`` for since the beginning but no caller ever
        reached (issue #402).

        Returns ``None`` when the step declares no subtasks — the key
        absent, ``None``, or an empty list — (the overwhelming majority):
        the sandbox command is all the work there is and the caller's
        behavior is unchanged. Every other falsy spelling — ``""``, ``0``
        or ``{}`` — is a malformed declaration, not a silent absence, and
        fails the step by name below exactly like the truthy non-list
        spellings.

        A declared subtask that is refused — an unresolvable target, an
        exhausted grant, the depth or cycle guard — or that runs and fails
        is **this step's** failure, named after the subtask with the child's
        own error record riding verbatim under ``child_error``: never
        swallowed, never retried inside the worker (the pipeline stage's
        per-attempt retry owns the re-run). The success arm carries
        ``delegated_subtasks`` — the count the caller merges into the
        step's success telemetry; the children's own outcomes are the
        mediator's journal's to record,
        not this result's to re-attest. A malformed declaration fails the
        step by name rather than being dropped or coerced: a subtask the
        worker silently skipped is delegated work that never happens —
        exactly the silence issue #402 exists to remove — and a coerced
        default would route work the plan never declared.
        """
        # Deferred, the way ``Agent.run`` and ``Agent.delegate`` import their
        # own error classes: the errors module is needed only when a subtask
        # is declared, and the module-level import list stays byte-identical
        # (the docs cite into this file by line number).
        from paa.core.errors import PaaError, RecursionGuardError

        declared = step.get("subtasks")
        # Only the honest "no declaration" spellings return ``None``: the
        # key absent, ``None``, or ``[]``. Every other falsy value — ``""``,
        # ``0``, ``False``, ``{}`` — falls to the malformed branch below:
        # treating it as "no declaration" would let the step run its sandbox
        # command while work the plan tried to declare never happens, the
        # exact silence issue #402 exists to remove.
        if declared is None or (isinstance(declared, list) and not declared):
            return None
        if not isinstance(declared, list):
            return self._malformed_subtasks_failure(index, None, declared)
        subtasks: list[dict[str, Any]] = []
        for position, entry in enumerate(declared):
            if not isinstance(entry, dict):
                return self._malformed_subtasks_failure(index, position, entry)
            agent = entry.get("agent")
            goal = entry.get("goal")
            if not isinstance(agent, str) or not agent.strip():
                return self._malformed_subtasks_failure(index, position, entry)
            if not isinstance(goal, str) or not goal.strip():
                return self._malformed_subtasks_failure(index, position, entry)
            subtasks.append(entry)

        produced = 0
        for position, entry in enumerate(subtasks):
            agent = str(entry["agent"])
            try:
                child = await self.delegate(agent, MessageType.DELEGATION, dict(entry), ctx)
            except RecursionGuardError as exc:
                # ``delegate`` raises instead of returning when this agent
                # may not delegate at all (``can_delegate`` false, or no
                # orchestrator wired through registration). The step still
                # fails by name, with the guard's own refusal riding
                # verbatim under ``child_error``.
                return AgentResult.failure(
                    PaaError(
                        f"worker step {index}: subtask {position} to {agent!r} "
                        "was refused by the delegation guard",
                        step_index=index,
                        subtask_index=position,
                        subtask_agent=agent,
                        child_error=exc.to_payload(),
                    )
                )
            if not child.ok:
                # The child's own structured failure record rides verbatim
                # under ``child_error`` (spec §5.5's parent-visible shape):
                # a refusal deep in the chain keeps its identity — type,
                # cycle, depth — instead of being flattened into this
                # step's message.
                return AgentResult.failure(
                    PaaError(
                        f"worker step {index}: subtask {position} to {agent!r} failed",
                        step_index=index,
                        subtask_index=position,
                        subtask_agent=agent,
                        child_error=child.error or {},
                    )
                )
            produced += 1
        return AgentResult.success({"delegated_subtasks": produced})

    @staticmethod
    def _malformed_subtasks_failure(
        index: int, position: int | None, entry: Any
    ) -> AgentResult[dict[str, Any]]:
        """The step's failure for a subtask declaration that cannot be routed.

        A subtask that names no agent cannot be addressed, and one that
        carries no goal is a work order with no work: both fail the step by
        name — with the offending declaration's bounded repr — instead of
        being dropped or invented into shape. The bound exists because the
        failure payload is spliced into the stage's ``VALIDATION_FAILED``
        event, and the declaration is model-authored text the ledger should
        not carry unbounded.
        """
        from paa.core.errors import PaaError

        return AgentResult.failure(
            PaaError(
                "worker step 'subtasks' declaration is malformed: each entry "
                "must be an object with a non-empty 'agent' and 'goal'",
                step_index=index,
                subtask_index=position,
                subtask=repr(entry)[:200],
            )
        )

    def _command_for(self, step: dict[str, Any]) -> list[str]:
        """Normalise a step's ``command`` into an argv list.

        A list is taken as-is. A **string** is ``shlex.split`` by design, and
        loudly: the policy scanner's own contract is to see the same command
        whether the plan carried it as a string or a list, so the worker
        must not mangle what the gate already scanned. The bare ``list(str)``
        char-split this replaces turned ``"rm -rf /"`` into eight
        single-character argv tokens — exit 127 garbage in the sandbox, or
        worse, whatever single-character binary the PATH happened to hold.
        An empty string falls through to the caller's no-op default.
        """
        raw = step.get("command", [])
        if isinstance(raw, str):
            argv = shlex.split(raw)
            log.warning(
                "worker.command_was_a_string_splitting_on_shell_syntax",
                step_index=step.get("index"),
                argv=argv,
            )
            return argv
        return list(raw)

    def _workspace_for(self, ctx: AgentContext) -> str:
        """Resolve the jail a step runs in — never the process CWD.

        Resolution order: the task's own declared workspace
        (``ctx.metadata[WORKSPACE_METADATA_KEY]``), then the workspace the
        composition root threaded in at construction, then a fresh per-task
        scratch directory.

        The trailing ``"."`` default this method replaces was not a
        workspace at all: it resolved to whatever directory the server
        process happened to start in — the repository, ``$HOME`` or ``/`` —
        and a mutating step wrote there while every layer above believed the
        work was contained in a task workspace. A task that declares nothing
        now gets an *empty* jail instead: the step can still run, but there
        is nothing in it to read and nowhere in it that matters to write.
        That is the fail-closed posture that does not also take down every
        runtime whose composition root has not yet been taught to thread a
        workspace; the fallback is loud (a warning names the lineage and the
        scratch path) rather than silent.

        The scratch jail is per-*lineage*, and it no longer outlives the
        lineage (issue #412): the orchestrator's discard of the lineage's
        state releases it (:meth:`release_scratch`) when the run that owns
        it ends, and a bounded LRU — ``scratch_cap`` — is the safety net for
        a lineage whose discard never fires. Both cleanup paths refuse to
        delete a directory while a step is still running in it, so neither
        the release nor the eviction can break an in-flight run — and the
        run-door retain (:meth:`retain_scratch`) keeps the eviction from
        taking a mid-run lineage's idle jail between worker calls, so
        step two still finds step one's files.
        """
        declared = ctx.metadata.get(WORKSPACE_METADATA_KEY)
        if declared:
            return str(declared)
        if self._workspace:
            return str(self._workspace)

        key = str(ctx.correlation_id)
        jail = self._scratch.get(key)
        if jail is None:
            jail = _ScratchJail(path=tempfile.mkdtemp(prefix=f"paa-task-{key[:8]}-"))
            self._scratch[key] = jail
            log.warning(
                "worker.no_task_workspace_scratch_allocated",
                correlation_id=key,
                scratch=jail.path,
                detail=(
                    "no workspace was declared for this task; the step is jailed "
                    "in a fresh scratch directory, not the process CWD"
                ),
            )
            # The just-allocated key is protected (issue #412's review):
            # its jail is not yet in flight (the step that will run in it
            # has not started), so without the exemption the eviction below
            # would find every *older* jail busy and select the new jail
            # itself — evicting the directory the caller is about to run in.
            self._evict_idle_scratch_beyond_cap(protected=key)
        else:
            # LRU touch: a reused jail moves to the tail, so eviction
            # always selects the oldest *finished* lineage's jail first.
            # A re-arm also cancels any deferred discard left by a release
            # that raced this reuse: the jail is back in service for a new
            # run of the lineage, and that run's own discard will release it.
            del self._scratch[key]
            self._scratch[key] = jail
            jail.discard_pending = False
        return jail.path

    def _scratch_retain(self, correlation_id: str, workspace: str) -> None:
        """Mark the lineage's jail as carrying one in-flight step.

        The guard is the pair of the one in :meth:`_scratch_step_done`: a
        step that ran in a *declared* workspace takes no reference and
        returns none, even when its lineage also holds a scratch jail from
        an earlier step — the ``(correlation_id, workspace)`` key makes the
        taking and the returning the same decision, in two places that
        cannot drift.
        """
        jail = self._scratch.get(correlation_id)
        if jail is not None and jail.path == workspace:
            jail.in_flight += 1

    def _scratch_step_done(self, correlation_id: str, workspace: str) -> None:
        """Return one step's reference to its lineage's jail (see retain)."""
        jail = self._scratch.get(correlation_id)
        if jail is None or jail.path != workspace:
            return
        jail.in_flight -= 1
        if jail.in_flight <= 0 and jail.discard_pending:
            self._scratch.pop(correlation_id, None)
            self._remove_scratch_dir(jail.path)

    def retain_scratch(self, correlation_id: str) -> None:
        """Mark the lineage's jail un-evictable for one run's duration (#412).

        The orchestrator's run door calls this when the run opens, and the
        same door's ``finally`` calls :meth:`release_scratch` — the retain
        and the release are a pair on the one seam that already owns the
        jail's end. Why a run needs one at all: between its worker calls —
        awaiting the critic, the ledger emit, a step retry — a mid-run
        lineage's jail is idle (``in_flight == 0``) while the files its
        earlier steps wrote still sit in it, so a victim predicate that
        checked only ``in_flight`` would hand that jail to the cap's
        eviction and silently empty step two's workspace mid-plan,
        breaking the step-on-step contract the per-lineage jail exists to
        keep. A retained key is skipped by the eviction, so the cap only
        ever selects a lineage that is genuinely finished — which is what
        the LRU comment's "oldest *finished* lineage" already promised.

        Counted rather than boolean, so concurrent runs of one lineage
        pair cleanly. A host that drives the worker without the run door
        takes no retain and keeps the cap's safety net, exactly as before.
        The jail need not exist yet when this is called — the first worker
        step may still be plans away — because the retain is keyed on the
        lineage, not on the jail.
        """
        self._scratch_run_retains[correlation_id] = (
            self._scratch_run_retains.get(correlation_id, 0) + 1
        )

    def release_scratch(self, correlation_id: str) -> None:
        """Drop one finished lineage's scratch jail (issue #412).

        The orchestrator's run door calls this from the same ``finally``
        that discards the lineage's dispatch state: the lineage is over, the
        jail has no future reader, and the directory and its dict entry go
        now instead of living for the process lifetime. The run retain the
        door's opening took (:meth:`retain_scratch`) goes back here too, in
        the same call, so the mid-run protection never outlives the run
        that needed it. In-flight-safe by construction — a jail with a step
        still running is *deferred* (the last step's exit disposes it)
        rather than deleted under the step's feet — and idempotent: a
        lineage that never allocated one is a no-op, and the LRU cap, not
        this method's caller, is the safety net for the lineages whose
        discard never fires. The id is the same string form the scratch
        map keys on (``str(correlation_id)``), so the orchestrator passes
        exactly what it discarded.
        """
        key = correlation_id
        # The run-door retain goes back first: the run is over, so the jail
        # is neither mid-run nor worth pinning against the cap for a
        # lineage that may never return — and the pairing holds even when
        # the jail below is deferred to an in-flight step's exit.
        runs = self._scratch_run_retains.get(key, 0) - 1
        if runs > 0:
            self._scratch_run_retains[key] = runs
        else:
            self._scratch_run_retains.pop(key, None)
        jail = self._scratch.get(key)
        if jail is None:
            return
        if jail.in_flight > 0:
            jail.discard_pending = True
            log.info(
                "worker.scratch_release_deferred",
                correlation_id=key,
                in_flight=jail.in_flight,
                detail=(
                    "the lineage ended while one of its steps still runs in "
                    "the jail; the directory is removed when the last step exits"
                ),
            )
            return
        self._scratch.pop(key, None)
        self._remove_scratch_dir(jail.path)

    def _evict_idle_scratch_beyond_cap(self, *, protected: str | None = None) -> None:
        """The LRU safety net (issue #412): evict oldest *idle* jails.

        Eviction is deliberately not deletion-by-age of anything busy or
        mid-run: the first idle, un-retained entry in LRU order goes, and a
        set whose every jail is in flight or retained by a live run is
        retained — with a warning — rather than cleaned, because the cap
        bounds a leak, not a workload, and a workload of ``cap`` concurrent
        undeclared-workspace lineages is legitimate load.

        ``protected`` is the key the allocation that triggered this eviction
        just inserted: its jail is not yet in flight (the step that will run
        in it has not started), so it is exempt — otherwise a set whose every
        *older* jail is busy would select the new jail itself and delete the
        directory the caller is about to run in (the review's reproduced
        defect). A run-door-retained key (:meth:`retain_scratch`) is skipped
        for the same reason a busy one is: idle is not finished.
        """
        while len(self._scratch) > self._scratch_cap:
            victim = next(
                (
                    key
                    for key, jail in self._scratch.items()
                    if jail.in_flight == 0
                    and key != protected
                    and key not in self._scratch_run_retains
                ),
                None,
            )
            if victim is None:
                log.warning(
                    "worker.scratch_cap_every_jail_busy",
                    retained=len(self._scratch),
                    cap=self._scratch_cap,
                )
                return
            jail = self._scratch.pop(victim)
            log.info(
                "worker.scratch_evicted",
                correlation_id=victim,
                path=jail.path,
            )
            self._remove_scratch_dir(jail.path)

    def _remove_scratch_dir(self, path: str) -> None:
        """Best-effort removal of one scratch dir; failure is visible, never fatal.

        A directory that cannot be removed (permissions, a file a step left
        with restrictive modes) is left to the platform's /tmp cleanup —
        the posture the daemon's startup states — and a warning names it,
        so the handoff is a deliberate fallback rather than a silent leak.
        """
        # Function-local for the same reason the class above is plain: the
        # module's import block is line-pinned by the docs, and this is the
        # only place the removal needs the stdlib module.
        import shutil

        try:
            shutil.rmtree(path)
        except OSError as exc:
            log.warning(
                "worker.scratch_removal_failed",
                path=path,
                error=str(exc),
            )

    def _packet_env(self, packet: Any) -> dict[str, str]:
        """The hydrated worker packet as a one-key child-env allowlist.

        The built-in execute stage attaches the ``WorkerContextBuilder``
        packet to the ``EXECUTION_REQUEST`` payload — the worker analogue of
        the planner hand-off's ``{"goal", "context"}`` — and this method is
        the consuming end: the packet rides :data:`WORKER_CONTEXT_ENV` as
        JSON, so the step's command can read its compiled context from the
        environment. It is the one deliberate entry on the spec's env
        allowlist: :func:`paa.sandbox.base.build_child_env` builds up from
        empty and the caller allowlist wins, so the host environment is
        still never inherited. The packet is bounded by the worker token
        ceiling (far under any exec string limit) and narrative-free by the
        builder's hard rules — the two properties that make it safe to hand
        a sandboxed process.

        An absent, non-dict or empty packet keeps ``{}``: a step dispatched
        without a hydration stage (or with an empty one) changes nothing.
        """
        if not isinstance(packet, dict) or not packet:
            return {}
        return {WORKER_CONTEXT_ENV: json.dumps(packet)}


#: The env var carrying the hydrated worker packet into the sandbox step:
#: ``WorkerCell._packet_env`` writes it (JSON) and the step's command reads
#: it. Written per step by the worker itself, so unlike
#: ``PAA_RECURSION_DEPTH`` it is not a sandbox-owned, reserved child-env
#: name — the env allowlist is the documented way to hand a workload a fact
#: it genuinely needs.
WORKER_CONTEXT_ENV = "PAA_WORKER_CONTEXT"


def _plan_call_tokens(prompt: str, result: dict[str, Any]) -> int:
    """Charge a planning call from what it actually sent and received.

    The result used to carry ``tokens_consumed=int(raw.get("_tokens", 0))``
    — and ``_tokens`` is a key no model-layer component ever provides. The
    router hands back the parsed plan, every provider hands back the parsed
    plan, and neither stamps usage into the payload, so the read was always
    ``0``: planning was free, ``AgentContext.tokens_spent`` never moved, and
    a modality's token ceiling could not stop a planner that kept planning.

    The model seam (:class:`ModelLike`) returns one dict by design — widening
    it to carry usage would widen every provider behind it. The honest charge
    the planner can compute on its own is the size of the two things it
    holds: the prompt it sent and the plan it got back, measured with the
    shared character estimator (the same deterministic approximation the
    gatherer uses to hold packets under their ceiling). It over- and
    under-counts real BPE tokens, but it moves in the right direction with
    real work, it is reproducible on the same machine, and it makes the
    budget enforcement in ``Agent.run`` live for the planning call.
    """
    from paa.context.budget import CharEstimator

    estimator = CharEstimator.from_settings()
    return estimator.estimate(prompt) + estimator.estimate(json.dumps(result))
