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

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult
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
            "the sandbox worker runs for that step. A step without a command does nothing.\n\n"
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

    **Constructed, registered, and not yet invoked.** No in-tree caller names
    this agent: the orchestrator dispatches stages explicitly and no
    delegation targets ``router``, so the deterministic ``_classify``
    heuristic is the only classifier that ever runs. Tuning ``_min_agents``
    or the prompts below changes nothing until a call site is wired; the
    runtime's construction site is the seam to add one at.

    When it *is* wired it uses an LLM rather than a small classifier. The
    user's reasoning is right: a compact intent classifier sees the request
    string but not the surrounding project state, so it cannot tell "fix the
    login bug" (one file) from "fix the login bug" (an auth rewrite). A model
    given the context packet can.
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


class WorkerCell(Agent):
    """Executes one plan step inside a sandbox. RFC §2.1 agent 6.

    Never applies its own patch. The worker returns a diff; the host validates
    and commits it (RFC §14.3). That separation is what makes a compromised
    worker survivable — it can propose a bad change but cannot land one.
    """

    role = AgentRole.WORKER
    can_delegate = True

    def __init__(
        self,
        *,
        sandbox: Any = None,
        workspace: str | Path | None = None,
        **kw: Any,
    ) -> None:
        from paa.core.types import Permission

        super().__init__(**kw)
        self._sandbox = sandbox
        self._workspace = workspace
        #: Per-lineage scratch jails for tasks that declared no workspace.
        #:
        #: Keyed by correlation id so the steps of one task share one jail
        # (a plan's step two may build on step one's files) while separate
        # tasks never see each other's scratch. The directories outlive the
        # task — /tmp cleanup is the platform's job — but each holds only
        # what an undeclared-workspace step wrote, which is nothing anyone
        # authorised anywhere else.
        self._scratch: dict[str, str] = {}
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

        from paa.sandbox.base import SandboxSpec

        profile = ctx.profile
        workspace = self._workspace_for(ctx)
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
            telemetry={
                "peak_rss_mb": result.peak_rss_mb,
                "backend": result.backend,
                # ``.name`` (``"NONE"``), not ``.value`` (an int enum):
                # the observe bundle already records the level by name, and
                # the ledger payload below keeps only string facts.
                "isolation_level": result.isolation_level.name,
            },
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
        """
        declared = ctx.metadata.get(WORKSPACE_METADATA_KEY)
        if declared:
            return str(declared)
        if self._workspace:
            return str(self._workspace)

        key = str(ctx.correlation_id)
        if key not in self._scratch:
            self._scratch[key] = tempfile.mkdtemp(prefix=f"paa-task-{key[:8]}-")
            log.warning(
                "worker.no_task_workspace_scratch_allocated",
                correlation_id=key,
                scratch=self._scratch[key],
                detail=(
                    "no workspace was declared for this task; the step is jailed "
                    "in a fresh scratch directory, not the process CWD"
                ),
            )
        return self._scratch[key]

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
