"""``builtin.acp-client`` — the T2 ACP mediator as a pipeline (spec §6, P6).

The spec §6 adapter table's middle row, made a first-class pipeline the
same way ``builtin.observe`` is: the registry carries it, a host-minted
facade drives it, and the call journal wraps it. PAA spawns a *configured*
external ACP agent (the ``agent_command`` param, ``shlex``-split — a run
without one refuses by name, it does not guess an agent) inside the
sandbox behind a :class:`~paa.sandbox.base.SandboxSession`, and drives
**one exchange**: initialize, one session, one prompt turn. The session is
new, or — when the run's ``session_id`` param carries the id a previous
exchange's result and journal row recorded — the agent's prior session
resumed over ``session/load`` (#416): the id is the run-to-run handle, and
every exchange's id lands in the ``acp.exchange`` result so the next run
can name it. The mediation itself — permission asks answered by the
deterministic policy, file reads answered from the jailed workspace, every
ask and read journalled — is :class:`paa.acp.client.AcpClient`'s, unchanged;
this module is the pipeline-shaped wrapper around it, exactly as
:mod:`paa.observe.pipeline` is the wrapper around the observer.

What the run journals, honestly:

* the exchange boundary — ``acp.exchange`` PROPOSED before the child is
  spawned (ledger-before-effect) and COMPLETED with the bounded facts:
  stop reason, update count, the transcript's SHA-256, the close state;
* the mediated boundary — every ``session/request_permission`` and
  ``fs/read_text_file`` the agent makes lands in the ADR-0046 tool-call
  vocabulary on the mediation lineages :class:`AcpClient` mints (the
  ledger is handed through, never ``None`` through this door: an
  unjournalled mediation is the quiet unrecorded action this pipeline
  exists to prevent).

What is deliberately NOT journalled: the transcript's *text*. The
agent's streamed updates ride the pipe, are counted, and are attested by
hash — observing a harness's full flight is the recorder's job (C7.3),
and a payload that carried the transcript would carry whatever the agent
put in it. The honesty facts ride the declaration (``slots.py``):
``resume = "none"`` (the agent's loop is not PAA's to replay) and
``evidence_tier = "T2"`` (for the mediated actions only — what the agent
does natively inside its own process is unobserved, and this adapter does
not pretend to see it).

The capability ask is empty (``ACP_CLIENT_CAPABILITIES``): the mediation
is the adapter's own boundary work, and an agent's mind is foreign — PAA
does not think, recall, remember or commit on its behalf. Every
capability door on the facade is implemented and refused, so a caller
gets the vocabulary's refusal (``-32006``, granted set named empty) rather
than an ``AttributeError``.
"""

from __future__ import annotations

import asyncio
import hashlib
import shlex
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from paa.coder.permissions import PermissionMode as ToolPermissionMode
from paa.coder.permissions import ToolPermissionPolicy
from paa.core.errors import PaaError
from paa.core.types import ComplexityModality, Permission, PermissionMode
from paa.ledger.store import LedgerStore
from paa.pipelines.base import (
    PROFILE_CAPABILITY_CEILING,
    Capability,
    CapabilityFacade,
    CapabilityNotGrantedError,
    CapabilitySet,
    PipelineArtifact,
    PipelineResult,
    PipelineStatus,
    PipelineTask,
    RunLimits,
    compute_grants,
)
from paa.pipelines.journal import CallJournal
from paa.sandbox.base import Sandbox, SandboxResult

__all__ = [
    "ACP_CLIENT_CAPABILITIES",
    "AcpClientPipeline",
    "AcpExchangeFacade",
    "ExchangeOutcome",
]

#: The empty ask. The mediator grants itself nothing because there is
#: nothing to grant: the agent's mind is foreign, and the boundary work
#: (deterministic permission verdicts, jailed file reads, journalling) is
#: the host's own. A future adapter that wants ``remember`` — say, to
#: file an exchange summary as a fact — must widen this set and re-run
#: conformance; the grant computation will still narrow it.
ACP_CLIENT_CAPABILITIES: frozenset[Capability] = frozenset()


@dataclass(frozen=True, slots=True)
class ExchangeOutcome:
    """One exchange's classified result — the facts the journal carries."""

    stop_reason: str
    update_count: int
    transcript_sha256: str
    session_id: str
    agent_capabilities: dict[str, Any] = field(default_factory=dict)
    close_exit_code: int | None = None
    close_killed_reason: str | None = None


class AcpExchangeFacade:
    """The host-minted door ``builtin.acp-client`` runs through.

    One typed operation, journalled as ``acp.exchange`` at seq 1: the
    command, the prompt's hash (never its text), the workspace and the
    knobs are the call's identity (the fingerprint covers them), and the
    result the journal serves back is the bounded exchange summary —
    stop reason, update count, transcript SHA-256, close state. The
    transcript never enters a payload; it is attested by hash, exactly
    as the observer's bundle and the coder's tool results are attested
    in their vocabularies.

    The rest of the :class:`~paa.pipelines.base.CapabilityFacade` surface
    is implemented and refused, not absent: the ask is empty, so every
    capability method is a door the empty grant set closes — the observe
    facade's shape, restated for the mediator.
    """

    required_permissions: frozenset[Permission] = frozenset()
    capabilities = ACP_CLIENT_CAPABILITIES

    def __init__(
        self,
        *,
        sandbox: Sandbox,
        journal: CallJournal,
        workspace: Path,
        ledger: LedgerStore | None = None,
        policy: ToolPermissionPolicy | None = None,
    ) -> None:
        self._sandbox = sandbox
        self._journal = journal
        self._workspace = Path(workspace)
        # The mediation ledger: the run's ledger, handed through with the
        # run's correlation id so mediated asks/reads join the run's lineage.
        self._ledger = ledger
        # The deterministic permission policy the agent's asks are answered
        # by. ``None`` means the unattended default: ASK-mode verdicts on an
        # unattended pipe resolve to recorded denials — never an approval
        # nobody granted.
        self._policy = policy
        # The empty ask, minted: every capability door below is closed by
        # this set, exactly as ADR-0051's only door demands. The profile
        # leg of the intersection (T-005, ADR-0056) is a second lock on
        # this already-closed door, the observe facade's discipline: a
        # future widening of the ask cannot silently re-open the door
        # under a ci_verify_only posture.
        from paa.config import get_settings

        profile = get_settings().policy.profile
        profile_ceiling = (
            PROFILE_CAPABILITY_CEILING.get(profile) if profile is not None else None
        )
        self._grants = CapabilitySet.mint(
            compute_grants(ACP_CLIENT_CAPABILITIES, profile_ceiling),
            run_id=journal.run_id,
        )
        # Seeded from the run id (see ``random``): per-run determinism, the
        # observe facade's own discipline, at zero cost to the mediator.
        self._rng_state = int(journal.run_id.hex[:16], 16)

    @property
    def workspace(self) -> Path:
        """The agent's cwd jail and the root every file read is scoped to."""
        return self._workspace

    # -- run scope (the facade contract's own carrier) ---------------------

    @property
    def correlation_id(self) -> uuid.UUID:
        return self._journal.run_id

    @property
    def session_id(self) -> uuid.UUID | None:
        return None  # an exchange is not a chat session

    @property
    def modality(self) -> ComplexityModality:
        return ComplexityModality.STANDARD

    @property
    def permission_mode(self) -> PermissionMode:
        return PermissionMode.AUTO  # the operator configured the agent on purpose

    @property
    def tokens_budget(self) -> int:
        return 0  # no model is called; a budget of nothing, stated

    async def acp_exchange(
        self,
        command: Sequence[str],
        *,
        prompt: str,
        timeout_s: int = 600,
        memory_mb: int = 512,
        update_sink: Any = None,
        resume_session_id: str = "",
    ) -> ExchangeOutcome:
        """Spawn the configured agent and drive one exchange, journalled.

        PROPOSED lands before the child is spawned (ledger-before-effect,
        the one invariant). The prompt rides the fingerprint by its
        SHA-256, never as text; the result rides by its bounded facts.
        A non-empty ``resume_session_id`` loads that agent session
        (``session/load``) instead of creating a new one, and the id being
        resumed rides the PROPOSED params — a resumed exchange is a fact
        before it is an exchange.
        ``update_sink`` (optional) receives every streamed update as it
        arrives — the operator's renderer's seam; the journal stays
        hash-only regardless of who watches the stream. A failure inside
        the exchange still closes the row it opened (shielded, the
        observer's rule) with the fault named by *type* only — exception
        text can carry a secret.
        """
        from paa.ledger.events import canonical_json

        command = [str(part) for part in command]
        if not command:
            raise PaaError("builtin.acp-client needs a non-empty agent command")
        if not prompt:
            raise PaaError("builtin.acp-client needs a non-empty prompt as its goal")
        updates: list[dict[str, Any]] = []

        async def on_update(update: dict[str, Any]) -> None:
            updates.append(update)
            if update_sink is not None:
                await update_sink(update)

        params: dict[str, Any] = {
            "command": command,
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "workspace": str(self._workspace),
            "timeout_s": timeout_s,
            "memory_mb": memory_mb,
        }
        if resume_session_id:
            # Part of the call's identity: the fingerprint covers it, and
            # the shape preview renders the id by length and digest only
            # (the journal's opaque-string rule), never as content.
            params["resume_session_id"] = resume_session_id
        await self._journal.call_proposed(1, "acp.exchange", params)
        try:
            exchange = await self._drive(
                command,
                prompt=prompt,
                on_update=on_update,
                timeout_s=timeout_s,
                memory_mb=memory_mb,
                resume_session_id=resume_session_id,
            )
        except BaseException as exc:
            # The FAILED row is shielded: an exchange killed mid-turn must
            # still leave the audit that the call never resolved — the
            # sweep later closes it as interrupted, never re-drives it.
            # The exception's text is deliberately NOT journalled: agent
            # argv and transport failures can carry secrets meant only for
            # the child.
            await asyncio.shield(
                self._journal.call_failed(
                    1,
                    "acp.exchange",
                    f"exchange did not resolve ({type(exc).__name__})",
                )
            )
            raise
        outcome = ExchangeOutcome(
            stop_reason=exchange.stop_reason,
            update_count=len(updates),
            transcript_sha256=hashlib.sha256(
                canonical_json(updates).encode("utf-8")
            ).hexdigest(),
            session_id=exchange.session_id,
            agent_capabilities=exchange.agent_capabilities,
            close_exit_code=exchange.close_exit_code,
            close_killed_reason=exchange.close_killed_reason,
        )
        result = {
            "stop_reason": outcome.stop_reason,
            "update_count": outcome.update_count,
            "transcript_sha256": outcome.transcript_sha256,
            "session_id": outcome.session_id,
            "agent_capabilities_keys": sorted(outcome.agent_capabilities),
            "close_exit_code": outcome.close_exit_code,
            "close_killed_reason": outcome.close_killed_reason,
        }
        await self._journal.call_completed(1, "acp.exchange", result)
        return outcome

    async def _drive(
        self,
        command: Sequence[str],
        *,
        prompt: str,
        on_update: Any,
        timeout_s: int,
        memory_mb: int,
        resume_session_id: str = "",
    ) -> ExchangeOutcome:
        """The exchange itself: :class:`AcpClient`, unchanged, one turn.

        ``resume_session_id`` names the agent session to load; an empty one
        creates a new session. The loaded id (the agent's echo, or the one
        requested) is what the exchange reports.

        Imported here rather than at module scope: the client front pulls
        the coder journal and the ACP wire kit, and a module that only
        declares the pipeline should not pay for them at import (the same
        laziness :mod:`paa.pipelines.conformance` uses). The child's
        lifetime budget is twice the turn's — handshake, session, turn
        and close, with margin — so a wedged agent cannot outlive the
        exchange's own wall clock. The handshakes each take
        ``min(30 s, timeout_s)`` of it (#420), which for a turn budget
        under 60 s can together exceed that margin: there it is the
        lifetime clock, not a handshake's own timeout, that ends a wedged
        agent.
        """
        from paa.acp.client import AcpClient, handshake_timeout_for

        client = AcpClient(
            tuple(command),
            policy=self._policy or ToolPermissionPolicy(mode=ToolPermissionMode.ASK),
            ledger=self._ledger,
            correlation_id=self.correlation_id,
        )
        await client.start(
            self._sandbox,
            workspace=self._workspace,
            timeout_seconds=float(timeout_s) * 2,
            memory_mb=memory_mb,
        )
        try:
            handshake_timeout = handshake_timeout_for(timeout_s)
            await client.initialize(timeout_seconds=handshake_timeout)
            if resume_session_id:
                session_id = await client.load_session(
                    resume_session_id, timeout_seconds=handshake_timeout
                )
            else:
                session_id = await client.new_session(timeout_seconds=handshake_timeout)
            stop = await client.prompt(
                session_id,
                prompt,
                on_update=on_update,
                timeout_seconds=float(timeout_s),
            )
        finally:
            close: SandboxResult | None = await client.close()
        return ExchangeOutcome(
            stop_reason=stop,
            update_count=0,  # counted by the caller's collector, set there
            transcript_sha256="",  # attested by the caller, not here
            session_id=session_id,
            agent_capabilities=client.agent_capabilities,
            close_exit_code=close.exit_code if close is not None else None,
            close_killed_reason=close.killed_reason if close is not None else None,
        )

    # -- refused capabilities (protocol shape; the empty grant refuses) ----
    #
    # The agent's mind is foreign: the mediator thinks nothing, recalls
    # nothing, commits nothing. Each door below is the facade contract's
    # own shape, closed by the empty grant set — so a caller gets the
    # vocabulary's refusal (``-32006``, with the granted set named as
    # empty) rather than an AttributeError.

    async def think(
        self,
        prompt: str,
        *,
        schema: Mapping[str, Any] | None = None,
        role: str = "worker",
        budget: int | None = None,
    ) -> dict[str, Any]:
        self._grants.require(Capability.THINK)
        raise CapabilityNotGrantedError(Capability.THINK.value)  # pragma: no cover

    async def call_agent(self, role: Any, message: Any, agent_ctx: Any) -> Any:
        self._grants.require(Capability.CALL_AGENT)
        raise CapabilityNotGrantedError(Capability.CALL_AGENT.value)  # pragma: no cover

    async def use_skill(self, name: str, args: Mapping[str, Any]) -> str:
        self._grants.require(Capability.USE_SKILL)
        raise CapabilityNotGrantedError(Capability.USE_SKILL.value)  # pragma: no cover

    async def recall(self, query: str, *, k: int = 10) -> list[dict[str, Any]]:
        self._grants.require(Capability.RECALL)
        raise CapabilityNotGrantedError(Capability.RECALL.value)  # pragma: no cover

    async def remember(self, fact: Mapping[str, Any]) -> None:
        self._grants.require(Capability.REMEMBER)
        raise CapabilityNotGrantedError(Capability.REMEMBER.value)  # pragma: no cover

    async def gate(self, role: Any, payload: Mapping[str, Any]) -> Any:
        self._grants.require(Capability.GATE)
        raise CapabilityNotGrantedError(Capability.GATE.value)  # pragma: no cover

    async def submit_plan(
        self,
        steps: Sequence[Mapping[str, Any]],
        *,
        requirements: Mapping[str, Any] | None = None,
        bypassed_planner: bool = False,
    ) -> None:
        self._grants.require(Capability.PLAN_SUBMIT)
        raise CapabilityNotGrantedError(Capability.PLAN_SUBMIT.value)  # pragma: no cover

    async def check_policy(self, state: Any) -> Any:
        self._grants.require(Capability.POLICY_CHECK)
        raise CapabilityNotGrantedError(Capability.POLICY_CHECK.value)  # pragma: no cover

    async def commit(self, *, steps_completed: int, tokens_consumed: int) -> None:
        self._grants.require(Capability.COMMIT)
        raise CapabilityNotGrantedError(Capability.COMMIT.value)  # pragma: no cover

    async def sub_run(self, name: str, task_input: Mapping[str, Any]) -> PipelineResult:
        self._grants.require(Capability.SUB_RUN)
        raise CapabilityNotGrantedError(Capability.SUB_RUN.value)  # pragma: no cover

    # -- determinism aids and heartbeat --------------------------------------

    async def now(self) -> datetime:
        """Recorded time. The mediator reads it for the close facts, not replay."""
        return datetime.now(UTC)

    async def random(self) -> float:
        """Seeded from the run id with the coder's tiny LCG. The door exists
        because the contract has it; a facade whose ``random`` behaved
        differently per run would be a determinism hole the next adapter
        could fall into."""
        self._rng_state = (
            self._rng_state * 6364136223846793005 + 1442695040888963407
        ) % (1 << 64)
        return self._rng_state / (1 << 64)

    async def progress(self, status: str) -> None:
        """Heartbeat; never journalled."""

    # -- in-process transport reads -------------------------------------------

    @property
    def agent_ctx(self) -> Any:
        raise PaaError(
            "builtin.acp-client drives no agent lineage; there is no agent context",
            actual="builtin.acp-client",
        )

    async def stage_question(self, role: Any) -> None:
        return None  # in-process transport read; the mediator asks no gates

    async def project(self) -> Any:
        raise PaaError(
            "builtin.acp-client drives no task lineage; there is no projection",
            actual="builtin.acp-client",
        )


class AcpClientPipeline:
    """``builtin.acp-client``: one mediated exchange with a configured agent.

    The control flow is one call and a verdict: the prompt comes from the
    task's goal (non-empty — a prompt-less exchange is not an exchange),
    the agent command from the task's ``agent_command`` param
    (``shlex``-split — no shell is involved, so metacharacters stay
    literal data), the knobs from the remaining params — ``session_id``
    resumes the agent session a previous run's result recorded instead of
    creating a new one — and the result
    maps the turn's stop reason onto the pipeline's — ``end_turn`` is
    ``completed``, everything else is ``failed`` *with the stop reason
    riding the metrics*, because a stopped turn is a successful exchange
    only in the sense that the boundary was recorded.
    """

    name = "builtin.acp-client"
    version = "4.1.0"
    requires_runtime = ">=4.1,<5"
    required_permissions: frozenset[Permission] = frozenset()
    capabilities = ACP_CLIENT_CAPABILITIES
    limits = RunLimits()

    async def run(self, task: PipelineTask, ctx: CapabilityFacade) -> PipelineResult:
        facade = self._narrow(ctx)
        command = self._command_from(task)
        prompt = self._prompt_from(task)
        outcome = await facade.acp_exchange(
            command,
            prompt=prompt,
            timeout_s=_int_param(task, "timeout_s", 600),
            memory_mb=_int_param(task, "memory_mb", 512),
            resume_session_id=self._resume_session_id_from(task),
        )
        return self._result(outcome)

    @staticmethod
    def _resume_session_id_from(task: PipelineTask) -> str:
        """The ``session_id`` param as the id to resume; absent or blank
        means a new session. A non-string is refused by name rather than
        stringified — an id is the agent's opaque handle, never a number
        or an object coerced into one."""
        raw = task.params.get("session_id")
        if raw is None:
            return ""
        if not isinstance(raw, str):
            raise PaaError(
                "builtin.acp-client's 'session_id' param must be a string: "
                "the agent session id a previous exchange recorded",
                pipeline="builtin.acp-client",
            )
        return raw.strip()

    def _command_from(self, task: PipelineTask) -> list[str]:
        """The ``agent_command`` param as argv; an unconfigured run refuses."""
        raw = task.params.get("agent_command")
        raw = "" if raw is None else str(raw).strip()
        if not raw:
            raise PaaError(
                "builtin.acp-client needs the 'agent_command' param: the ACP "
                "agent to spawn is configured, never guessed",
                pipeline=self.name,
            )
        try:
            parts = shlex.split(raw)
        except ValueError as exc:
            raise PaaError(
                "builtin.acp-client could not parse 'agent_command' as a "
                f"command line: {exc}",
                pipeline=self.name,
            ) from exc
        if not parts:
            raise PaaError(
                "builtin.acp-client needs a non-empty 'agent_command' param",
                pipeline=self.name,
            )
        return parts

    def _prompt_from(self, task: PipelineTask) -> str:
        """The goal as the one prompt; an empty goal refuses."""
        prompt = task.goal.strip() if isinstance(task.goal, str) else ""
        if not prompt:
            raise PaaError(
                "builtin.acp-client takes the prompt as its goal and the "
                "goal is empty",
                pipeline=self.name,
            )
        return prompt

    def _result(self, outcome: ExchangeOutcome) -> PipelineResult:
        clean = outcome.stop_reason == "end_turn"
        status = PipelineStatus.COMPLETED if clean else PipelineStatus.FAILED
        metrics: dict[str, Any] = {
            "stop_reason": outcome.stop_reason,
            "update_count": outcome.update_count,
            "session_id": outcome.session_id,
            "close_exit_code": outcome.close_exit_code,
            "close_killed_reason": outcome.close_killed_reason,
            "evidence_tier": "T2",
            "resume": "none",
        }
        return PipelineResult(
            status=status,
            summary=(
                f"exchange completed: {outcome.update_count} update(s), "
                f"stop {outcome.stop_reason}"
                if clean
                else f"exchange stopped: {outcome.stop_reason}"
            ),
            metrics=metrics,
            artifacts=[
                # The transcript, attested: the hash is the journal's
                # statement about bytes that crossed the pipe, never the
                # bytes themselves.
                PipelineArtifact(
                    kind="acp_transcript", sha256=outcome.transcript_sha256
                )
            ],
        )

    def _narrow(self, ctx: CapabilityFacade) -> AcpExchangeFacade:
        """Narrow the protocol to the facade the acp-client host mints.

        The observe rule, restated: a foreign facade is a host bug worth
        naming, not a duck type to tolerate.
        """
        if not isinstance(ctx, AcpExchangeFacade):
            raise PaaError(
                "builtin.acp-client requires the host-minted AcpExchangeFacade",
                actual=type(ctx).__name__,
            )
        return ctx


def _int_param(task: PipelineTask, key: str, default: int) -> int:
    """A positive int param, or the default. ``True`` is not 1."""
    value = task.params.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return default
    return value
