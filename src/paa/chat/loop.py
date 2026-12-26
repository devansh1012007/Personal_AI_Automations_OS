"""The chat loop: built-in pipeline #2, one turn per run.

C4.1 of SPEC 2 §3.1. The per-turn flow is the plan's own line — hydrate →
assemble context → think → reply → extract signals → remember — with every
effect crossing the ADR-0051 facade and every state change ledgered before
it:

1. ``CHAT_TURN_PROPOSED`` (journal) — before any effect.
2. ``ctx.recall`` (semantic facts, global with provenance) +
   :meth:`ChatTurnFacade.episodic_turns` (this session's last-k turns) →
   :func:`paa.chat.context_bundle.build_context_bundle`. Each consult is a
   ``MEMORY_RECALL_CONSULTED`` row.
3. ``ctx.think`` — the model call, streaming deltas through the optional
   sink. A cancel anywhere from here on is shielded, recorded as
   ``CHAT_TURN_CANCELLED``, and re-raised: a cancelled turn is not a failed
   one, and swallowing the error would report a cancelled run as complete
   (the coder loop's cancel contract, conversation-shaped).
4. ``ctx.remember`` twice — the user's message (filed to the cold lake and
   extracted by the MemoryCreator into semantic facts,
   ``MEMORY_SIGNAL_EXTRACTED``) and the assistant's reply (filed for
   episodic recall only; extraction deliberately does not run on the
   assistant's own words — a model's paraphrase of memory must never become
   new memory).
5. ``CHAT_TURN_COMPLETED`` — proof, hashes and ids only.

A second transport-only surface rides the same flow (issue #57): the status
channel (:mod:`paa.chat.status`) fires one phase per step — retrieving,
consulting context, thinking, tool call, writing memory — from the same code
points as the ledger rows that attest those steps. It writes nothing to the
ledger; a turn's event vocabulary is identical whether the host passed a
status sink or not. Retry visibility is the one phase that cannot come from
this module — a retry happens inside the chat model seam — so the facade
hands an ``on_retry`` hook to models that declare one
(:meth:`ChatTurnFacade.think`) and the seam fires it between attempts.

Shape choice (the plan's noted fallback, taken deliberately): ``ChatLoop``
satisfies the frozen :class:`~paa.pipelines.base.Pipeline` protocol and
runs one turn per ``run(task, ctx)``, but the facade it consumes is *this*
module's :class:`ChatTurnFacade`, minted per turn by the host
(:class:`paa.chat.service.ChatService`), not the built-in's
``BuiltinPipelineFacade``. The reason is mechanical, not tactical: the
built-in facade hard-refuses ``think``/``recall``/``remember`` (its agents
own their models and their memory), its ``think`` is a
``complete_structured``-shaped call with no streaming surface, and its run
contract drives plan/step/policy machinery a chat turn does not have.
Minting a chat-shaped facade that implements the same frozen protocol keeps
the journal vocabulary identical to what a shared-facade shape would write,
so the W6 re-expression (C6.x) is a host change, not an event change.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol, cast

import structlog

from paa.agents.base import AgentContext, AgentMessage, AgentResult
from paa.chat.context_bundle import PERSONA_SLOT, build_context_bundle
from paa.chat.session import CHAT_CHANNEL, ChatSessionJournal, text_sha256
from paa.chat.status import (
    PHASE_CONSULTING_CONTEXT,
    PHASE_RETRIEVING,
    PHASE_RETRYING,
    PHASE_SKILL_KEY,
    PHASE_THINKING,
    PHASE_TOOL_CALL,
    PHASE_WRITING_MEMORY,
    RetrySink,
    StatusSink,
)
from paa.config import ChatSettings, ContextSettings, get_settings
from paa.core.errors import PaaError
from paa.core.types import (
    AgentRole,
    ComplexityModality,
    Permission,
    PermissionMode,
)
from paa.ledger.events import canonical_json
from paa.ledger.replay import TaskProjection, project
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator, SignalEnvelope
from paa.memory.facts import Fact, FactRepository
from paa.models.base import CompletionRequest, Message, ModelProvider, redact
from paa.pipelines.base import (
    PROFILE_CAPABILITY_CEILING,
    Capability,
    CapabilityNotGrantedError,
    CapabilitySet,
    GateQuestion,
    InvalidCallParamsError,
    PipelineArtifact,
    PipelineResult,
    PipelineStatus,
    PipelineTask,
    RunLimits,
    compute_grants,
)
from paa.pipelines.base import CapabilityFacade as _FacadeProtocol
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.base import RelationalBackend

__all__ = [
    "ChatLoop",
    "ChatModel",
    "ChatReply",
    "ChatTurnFacade",
    "DeltaSink",
    "EchoChatModel",
    "ProviderChatModel",
    "SkillDirective",
    "build_chat_model",
    "parse_skill_directive",
    "render_chat_prompt",
    "skill_call_outcome",
]

log = structlog.get_logger(__name__)

#: What the chat pipeline asks for. Three capabilities, all exercised every
#: turn; everything else the facade offers is refused by the grant set.
#: The extension surface (C8.4) adds USE_SKILL to what a host *mints* when
#: it binds a skill dispatcher — the ask stays honest here (the loop may
#: call ``use_skill``), the grant stays the host's word.
CHAT_CAPABILITIES: Final[frozenset[Capability]] = frozenset(
    {Capability.RECALL, Capability.REMEMBER, Capability.THINK}
)

#: The capability set a host-minted facade carries when the extension
#: surface is bound (C8.4): the base three plus the skill door.
CHAT_EXTENSION_CAPABILITIES: Final[frozenset[Capability]] = CHAT_CAPABILITIES | {
    Capability.USE_SKILL
}

#: An async sink for reply deltas. ``None`` means "no streaming wanted".
DeltaSink = Callable[[str], Awaitable[None]]

#: The context-provider slot's callable shape (C6.4 / P1.5): what
#: :func:`paa.chat.context_bundle.build_context_bundle` satisfies and an
#: overlay's replacement must too. Stated as a plain callable because the
#: slot's contract is "same inputs, same bundle shape out", not a class.
#: The facade threads the turn's ``query`` to a provider whose signature
#: declares one (issue #142 — relevance needs the question); a replacement
#: written against the earlier four-keyword shape is called exactly as
#: before, because the slot cannot force a new keyword on old code.
ContextProvider = Callable[..., Any]


class SkillDispatcher(Protocol):
    """The skill-dispatch door the extension surface binds (C8.4).

    Run one capability for this turn and return the text the model
    reads back. The facade supplies the session id — the dispatcher
    journals the call's ``TOOL_CALL_*`` rows against that session's
    identity, exactly the way ``paa mcp serve`` journals a mediated
    tool call. Stated as a protocol rather than a callable alias
    because the session id is keyword-only: it is context the facade
    owns, not an argument a model chose.
    """

    async def __call__(
        self, name: str, args: Mapping[str, Any], /, *, session_id: uuid.UUID
    ) -> str: ...

#: Delta size for models without a native token stream. Chunking a finished
#: reply is a transport presentation, not a claim about the provider: the
#: ledger records the final reply either way. Providers whose adapter
#: overrides :meth:`paa.models.base.ModelProvider.stream` feed real deltas
#: instead — this chunking is the fallback that keeps every other adapter
#: (and every host-supplied model) streaming-shaped without one.
_DELTA_CHARS: Final = 12

#: The echo reply's fact-note cap. The note exists so the deterministic
#: two-turn proof is visible in the reply itself; a long fact list would
#: make the reply a document, and echo is not a document renderer.
_ECHO_FACT_LIMIT: Final = 3

#: Characters per token for the echo reply's synthetic accounting — the same
#: 4.0 approximation ``ContextSettings.chars_per_token`` uses, so a budget
#: assertion written against the echo path stays meaningful against a real one.
_ECHO_CHARS_PER_TOKEN: Final = 4.0

_ROLE_USER: Final = "user"
_ROLE_ASSISTANT: Final = "assistant"

#: The directive marker: a reply whose first line is ``@use-skill <name>``
#: asks the turn to run that capability before replying. Plain text on
#: purpose — the chat seam streams text, not structures, so the
#: convention is as parseable mid-stream as it is whole, and a user can
#: type it directly (the slash-command of a terminal chat, spelled
#: without the slash).
_SKILL_DIRECTIVE_PREFIX: Final = "@use-skill "

#: How many skill calls one turn may make. A bound, not a loop: the
#: directive exchange is a bounded think→act→observe cycle inside one
#: turn, and the bound is what keeps a model that keeps emitting
#: directives from turning a conversation into an unbounded agent run —
#: that loop exists, it is the coder's, and it has its own budget.
_MAX_SKILL_CALLS_PER_TURN: Final = 3

#: Characters stripped around recall probe tokens. Punctuation would defeat
#: the substring match ("Friday?" does not contain "Friday" for LIKE).
_PROBE_STRIP: Final = ".,!?:;\"'()"

#: A directive's skill name must satisfy the skill contract's own name
#: pattern (``^[a-z0-9_\-.]+$``, :data:`paa.skills.contracts.SKILL_NAME_PATTERN`)
#: — restated here as a compiled matcher rather than imported, because the
#: loop module's import budget is the chat pipeline's, not the skills
#: package's, and the two patterns drifting apart is what the tests pin.
_SKILL_NAME_OK: Final = re.compile(r"^[a-z0-9_\-.]+$")

#: The two outcomes a dispatched skill call can carry into the caller-facing
#: summary (see :func:`skill_call_outcome`). Closed vocabulary on purpose:
#: the status surfaces render these words verbatim.
_SKILL_OUTCOME_COMPLETED: Final = "completed"
_SKILL_OUTCOME_FAILED: Final = "failed"


@dataclass(frozen=True, slots=True)
class ChatReply:
    """One model reply: the text, and the model's own token accounting."""

    text: str
    tokens_used: int


class ChatModel(Protocol):
    """The chat model seam. Offline-deterministic by default (``echo``).

    The seam receives the *rendered* prompt (see :func:`render_chat_prompt`)
    and an optional delta sink. Implementations must be deterministic for
    the echo path and never read a clock or a socket on that path — the same
    contract :class:`~paa.models.echo_provider.EchoProvider` states for the
    provider layer, because replay equality dies where determinism does.
    """

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        """Produce one reply, streaming chunks through ``on_delta`` when given."""
        ...


class _RetryAwareModel(Protocol):
    """The narrow slice of :class:`ChatModel` that takes the retry hook.

    Not a widening of the public seam — a model is free to declare exactly
    the two-argument shape forever. This is the type the runtime signature
    check (:func:`_model_accepts_on_retry`) licenses a cast to, so the
    retry-bearing call type-checks without forcing the keyword on every
    implementation.
    """

    async def reply(
        self, prompt: str, *, on_delta: DeltaSink | None, on_retry: RetrySink | None
    ) -> ChatReply: ...


def render_chat_prompt(
    *,
    persona: str,
    facts: Sequence[str],
    turns: Sequence[str],
    message: str,
    capabilities: Sequence[str] = (),
    skill_results: Sequence[str] = (),
) -> str:
    """The deterministic prompt render every chat model receives.

    Sectioned, so a model (and the echo model's parser) can tell the
    instructions from the served memory from the conversation from the
    user's new message. Pure function of its arguments — no clock, no
    randomness — which is what keeps a replayed turn's prompt byte-identical
    to the recorded one.

    ``capabilities`` (C8.4) renders the extension surface's catalogue:
    one line per live skill, plus the one-line ``@use-skill`` convention
    that requests one. ``skill_results`` carries what earlier directive
    rounds of this same turn already ran, so the model that asked sees
    the answers without asking twice. Both default empty — a chat host
    that binds no extension surface renders exactly the prompt it
    always did, byte for byte.
    """
    persona_section = persona.strip() or "(none)"
    facts_section = "\n".join(f"- {fact}" for fact in facts) if facts else "(none)"
    history_section = "\n".join(turns) if turns else "(none)"
    sections = [
        f"[persona]\n{persona_section}",
        f"\n[facts]\n{facts_section}",
        f"\n[history]\n{history_section}",
    ]
    if capabilities:
        listed = "\n".join(f"- {line}" for line in capabilities)
        sections.append(
            f"\n[capabilities]\n{listed}\n"
            "To use one, reply with '@use-skill <name>' as your first line "
            "and a JSON object of arguments as the rest."
        )
    if skill_results:
        results = "\n".join(f"- {line}" for line in skill_results)
        sections.append(f"\n[skill results]\n{results}")
    sections.append(f"\n[message]\n{message}")
    return "\n".join(sections)


@dataclass(frozen=True, slots=True)
class SkillDirective:
    """One parsed ``@use-skill`` request: the capability and its arguments."""

    name: str
    arguments: dict[str, Any]


def skill_call_outcome(name: str, rendered: str) -> str:
    """One dispatched call's outcome, read off the text the door returned.

    The dispatcher protocol hands the loop the *rendered* result
    (:func:`~paa.chat.extensions.render_skill_result` — the shipped door's
    only producer), and that render has exactly two shapes:
    ``"<name> ok: …"`` and ``"<name> failed: …"``. The prefix therefore
    decides the outcome without parsing the body, and a rendered failure
    is surfaced as one — a turn whose skill call failed but completed
    otherwise must show that failure, not a bare call count. A dispatcher
    that returns free text completed its round-trip (a refusal raises),
    so anything unrecognised reads ``completed``, never a guessed failure.
    """
    if rendered.startswith(f"{name} failed:"):
        return _SKILL_OUTCOME_FAILED
    return _SKILL_OUTCOME_COMPLETED


def parse_skill_directive(text: str) -> SkillDirective | None:
    """Parse the ``@use-skill`` convention out of a reply, or ``None``.

    The convention: the reply's first line is ``@use-skill <name>``
    and everything after it is one JSON object of arguments. Anything
    else — a directive not on the first line, a name the contract
    pattern would refuse, a body that is not a JSON *object* — is not a
    directive, and the reply stands as plain text: the model just
    replied, and a chat turn must not fail because a reply looked
    almost like a command. Pure function; ``None`` is total over input.
    """
    stripped = text.lstrip("\ufeff")
    if not stripped.startswith(_SKILL_DIRECTIVE_PREFIX):
        return None
    first_line, _, body = stripped.partition("\n")
    name = first_line[len(_SKILL_DIRECTIVE_PREFIX) :].strip()
    if not name or " " in name or not _SKILL_NAME_OK.match(name):
        return None
    try:
        parsed = json.loads(body.strip() or "{}")
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return SkillDirective(name=name, arguments=parsed)


class _DirectiveGate:
    """Hold back deltas while a round could still be a skill directive.

    A reply is only known not to be a directive once its opening text
    diverges from the prefix, so that much is buffered; an ordinary reply
    is released at the divergence and streams from there on.
    """

    def __init__(self, sink: DeltaSink) -> None:
        self._sink = sink
        self._held: list[str] = []
        self._passing = False

    async def __call__(self, delta: str) -> None:
        if self._passing:
            await self._sink(delta)
            return
        self._held.append(delta)
        head = "".join(self._held).lstrip("\ufeff")[: len(_SKILL_DIRECTIVE_PREFIX)]
        if not _SKILL_DIRECTIVE_PREFIX.startswith(head):
            await self.release()

    async def release(self) -> None:
        """Send whatever is held and stream the rest of the round."""
        held, self._held = "".join(self._held), []
        self._passing = True
        if held:
            await self._sink(held)


def _parse_sections(prompt: str) -> dict[str, list[str]]:
    """Split the house render back into its sections. Echo's parser only."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in prompt.splitlines():
        if line.startswith("[") and line.endswith("]") and len(line) > 2:
            current = line[1:-1]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


class EchoChatModel:
    """The offline, deterministic chat model. Zero network, zero clock.

    The chat surface's own echo, in the spirit of the registry's
    ``EchoProvider`` (deterministic, no socket, canned rendering) but
    conversation-shaped: it answers the user's message and, when the turn's
    recall served facts, says so — which is what makes the two-turn
    "turn 2 recalls turn 1's fact" proof visible in the reply text, not just
    in the ledger. ``PAA_CHAT__MODEL=echo`` selects it; the name resolves
    through the chat seam rather than the provider registry because a plain
    provider echo has no way to acknowledge served memory.
    """

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        sections = _parse_sections(prompt)
        message = "\n".join(sections.get("message", [])).strip()
        facts = [
            line[2:] for line in sections.get("facts", []) if line.startswith("- ")
        ]
        text = message
        if facts:
            noted = "; ".join(facts[:_ECHO_FACT_LIMIT])
            text = f"{message}\n(from memory: {noted})"

        for start in range(0, len(text), _DELTA_CHARS):
            await asyncio.sleep(0)  # cooperative: a cancel lands here, not later
            if on_delta is not None:
                await on_delta(text[start : start + _DELTA_CHARS])

        return ChatReply(text=text, tokens_used=max(1, int(len(text) / _ECHO_CHARS_PER_TOKEN)))


class ProviderChatModel:
    """A registry provider behind the chat seam.

    ``ChatSettings.model`` names a registry row; ``build_provider``
    constructs it and this class adapts it. A provider whose adapter
    overrides :meth:`paa.models.base.ModelProvider.stream` — the
    openai-compatible SSE parse and the ollama NDJSON parse — streams its
    real deltas to the sink as they arrive from the wire; every other
    provider keeps the finished-reply chunking (see :data:`_DELTA_CHARS`).
    The ledger records the final reply either way.
    """

    def __init__(self, provider: ModelProvider, *, max_tokens: int = 1024) -> None:
        self._provider = provider
        self._max_tokens = max_tokens

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        request = CompletionRequest(
            messages=(Message(role="user", content=prompt),),
            max_tokens=self._max_tokens,
        )
        if on_delta is not None and _streams_natively(self._provider):
            # The provider streams the real completion: forward each chunk as
            # it lands. One honest accounting trade, stated rather than
            # hidden: the neutral stream contract yields ``str`` chunks only,
            # so this path cannot see the provider's own usage frame — the
            # reply's token count is the same chars/4 approximation the echo
            # path uses (:data:`_ECHO_CHARS_PER_TOKEN`), completion text
            # only. A surface that wants the provider's exact accounting
            # turns streaming off (``ChatSettings.streaming``), which routes
            # the reply through ``complete()`` below and its parsed usage
            # unchanged.
            parts: list[str] = []
            async for chunk in self._provider.stream(request):
                parts.append(chunk)
                await on_delta(chunk)
            text = "".join(parts)
            return ChatReply(
                text=text, tokens_used=max(1, int(len(text) / _ECHO_CHARS_PER_TOKEN))
            )
        response = await self._provider.complete(request)
        text = response.text
        for start in range(0, len(text), _DELTA_CHARS):
            await asyncio.sleep(0)
            if on_delta is not None:
                await on_delta(text[start : start + _DELTA_CHARS])
        return ChatReply(
            text=text,
            tokens_used=response.prompt_tokens + response.completion_tokens,
        )


def _streams_natively(provider: ModelProvider) -> bool:
    """Whether ``provider`` overrides the base stream with a real token stream.

    The base default awaits ``complete()`` and yields the whole body as one
    chunk — useful as a *contract* (every provider is stream-callable) but
    not as a stream: handing it to the path above would show the operator
    nothing until the reply was finished, then replay it in one piece.
    Identity against the base implementation is the honest test — an adapter
    that overrides feeds deltas as they arrive; one that does not gets the
    chunking fallback and its exact usage accounting.
    """
    return type(provider).stream is not ModelProvider.stream


def build_chat_model(settings: ChatSettings) -> ChatModel:
    """Resolve ``ChatSettings.model`` onto the chat seam.

    ``"echo"`` is the offline default. Any other name must resolve through
    the provider registry — a typo surfaces here, at wiring time, as
    :class:`~paa.models.registry.UnknownProviderError`, not as a
    mid-conversation model failure.
    """
    if settings.model == "echo":
        return EchoChatModel()
    from paa.models.registry import build_provider

    return ProviderChatModel(build_provider(settings.model))


# ---------------------------------------------------------------------------
# The host-minted facade (ADR-0051's door, chat-shaped)
# ---------------------------------------------------------------------------


class ChatTurnFacade:
    """The facade one chat turn runs on — the host grants, the loop calls.

    Implements the frozen :class:`~paa.pipelines.base.CapabilityFacade`
    protocol for the three capabilities chat asks for and refuses the rest
    with :class:`CapabilityNotGrantedError` (ADR-0051's only door): chat
    has no agents to call, no skills to run, no plan to submit, no human
    gate, and no commit — a stage that grew one of those reaches fails
    loudly instead of silently widening. ``think`` carries one extra
    keyword beyond the protocol (``on_delta``, the streaming sink); extra
    *optional* keyword parameters keep the protocol signature callable.

    Memory consults are recorded here, where they happen: ``recall`` and
    ``episodic_turns`` each append a ``MEMORY_RECALL_CONSULTED`` row, and
    ``remember`` appends ``MEMORY_SIGNAL_EXTRACTED`` — the auditable record
    of what memory served and what it refused, written through the session
    journal the host built.
    """

    def __init__(
        self,
        *,
        session_id: uuid.UUID,
        turn_id: str,
        journal: ChatSessionJournal,
        ledger: LedgerStore,
        model: ChatModel,
        creator: MemoryCreator,
        facts: FactRepository,
        db: RelationalBackend,
        settings: ChatSettings,
        permission_mode: PermissionMode,
        signals: SignalRepository | None = None,
        context_settings: ContextSettings | None = None,
        context_provider: ContextProvider | None = None,
        skill_dispatcher: SkillDispatcher | None = None,
        capabilities: Sequence[str] = (),
        status_sink: StatusSink | None = None,
    ) -> None:
        self._session_id = session_id
        self._turn_id = turn_id
        self._journal = journal
        self._ledger = ledger
        self._model = model
        self._creator = creator
        self._facts = facts
        self._db = db
        self._signals = signals
        self._settings = settings
        self._context_provider = (
            context_provider if context_provider is not None else build_context_bundle
        )
        # The extension surface's door (C8.4). A bound dispatcher widens
        # the grant set by exactly one capability — USE_SKILL — and the
        # catalogue lines ride the prompt. The dispatcher is the host's
        # grant: the facade never reaches a registry, a sandbox or a
        # journal on this path except through it.
        self._skill_dispatcher = skill_dispatcher
        self._capabilities: tuple[str, ...] = tuple(capabilities)
        # The status channel (issue #57), transport-only like the delta sink:
        # ``None`` keeps every model call exactly the shape it always was.
        # The sink is held for exactly one consumer — the retry hook handed
        # to models that declare one — because every other phase is fired by
        # the loop at the code points the journal rows land on.
        self._status_sink = status_sink
        # The profile leg of the grant intersection (T-005, ADR-0056 D1.8):
        # a ci_verify_only run's ceiling is the empty set, so every require()
        # below fails closed (tighten-only — the ceiling can only shrink).
        # Every other profile imposes no capability constraint of its own
        # (its teeth are the mode it selects), so ``.get`` is None and this
        # mint is exactly what it was before. The profile is the process
        # posture (settings are lru-cached once per process, so mint time
        # and construction time see the same value); ``paa chat`` has no
        # admission refusal in front of it — this mint is the door.
        profile = get_settings().policy.profile
        profile_ceiling = (
            PROFILE_CAPABILITY_CEILING.get(profile) if profile is not None else None
        )
        self._grants = CapabilitySet.mint(
            compute_grants(
                CHAT_EXTENSION_CAPABILITIES if skill_dispatcher is not None
                else CHAT_CAPABILITIES,
                profile_ceiling,
            ),
            run_id=session_id,
        )
        # One budget line: the operator's chat override, else the context
        # engine's planner ceiling — resolved once, at mint time.
        self._ceiling = settings.token_budget or (
            context_settings if context_settings is not None else get_settings().context
        ).token_ceiling
        self._agent_ctx = AgentContext(
            correlation_id=session_id,
            session_id=session_id,
            modality=ComplexityModality.STANDARD,
            permission_mode=permission_mode,
            policy_profile=profile,
            tokens_budget=self._ceiling,
        )
        # This turn's memory writes, appended by ``remember`` and read back
        # by the loop for the COMPLETED payload. The protocol's ``remember``
        # returns ``None`` — the write's *outcome* is the ledger row — so
        # the facts the turn recorded travel on the per-turn facade instead
        # of in a widened return type.
        self._writes: list[dict[str, Any]] = []
        # Seeded from the session lineage (not a fresh uuid4): a replayed
        # session's ``random`` values match the original run's, which is the
        # determinism contract the built-in facade states for the same aid.
        self._rng_state = int(session_id.hex[:16], 16)

    # -- run scope ---------------------------------------------------------

    @property
    def correlation_id(self) -> uuid.UUID:
        return self._session_id

    @property
    def session_id(self) -> uuid.UUID:
        return self._session_id

    @property
    def turn_id(self) -> str:
        return self._turn_id

    @property
    def modality(self) -> ComplexityModality:
        return self._agent_ctx.modality

    @property
    def permission_mode(self) -> PermissionMode:
        return self._agent_ctx.permission_mode

    @property
    def tokens_budget(self) -> int:
        return self._ceiling

    @property
    def agent_ctx(self) -> AgentContext:
        return self._agent_ctx

    @property
    def persona(self) -> str:
        return self._settings.persona

    @property
    def recall_k(self) -> int:
        return self._settings.recall_k

    @property
    def last_k_turns(self) -> int:
        return self._settings.last_k_turns

    @property
    def streaming(self) -> bool:
        return self._settings.streaming

    @property
    def capabilities(self) -> tuple[str, ...]:
        """The rendered capability lines this turn's prompt carries (C8.4)."""
        return self._capabilities

    @property
    def skill_dispatch_granted(self) -> bool:
        """Whether the host bound the skill door for this turn.

        The loop asks before honouring an ``@use-skill`` directive: a
        reply that *looks* like a directive under a host that granted no
        skill door is just a reply, and the turn treats it as one.
        """
        return self._skill_dispatcher is not None

    @property
    def writes(self) -> tuple[dict[str, Any], ...]:
        """This turn's memory writes so far, in the order they landed."""
        return tuple(self._writes)

    def build_context(
        self,
        *,
        persona: str,
        recalled_facts: list[dict[str, Any]],
        recent_turns: list[dict[str, Any]],
        token_ceiling: int,
        query: str | None = None,
    ) -> Any:
        """Run the context-provider slot: assemble this turn's packet.

        The indirection is the slot, not a convenience: the loop asks the
        facade (the host-minted object) so the provider the host resolved
        an overlay's ``context_provider`` ref to is the one that runs —
        with the shipped compiler as the default when no overlay filled
        the slot. Pure: same inputs, same packet.

        ``query`` is the turn's message (issue #142): the question this
        turn's recall was consulted for, and what the shipped compiler
        scores relevance by. It rides the call only when the provider's
        signature declares it — a replacement compiled against the earlier
        shape keeps working, flat relevance and all.
        """
        kwargs: dict[str, Any] = {
            "persona": persona,
            "recalled_facts": recalled_facts,
            "recent_turns": recent_turns,
            "token_ceiling": token_ceiling,
        }
        if query is not None and _provider_accepts_query(self._context_provider):
            kwargs["query"] = query
        return self._context_provider(**kwargs)

    # -- capabilities --------------------------------------------------------

    async def think(
        self,
        prompt: str,
        *,
        schema: Mapping[str, Any] | None = None,
        role: str = "worker",
        budget: int | None = None,
        on_delta: DeltaSink | None = None,
    ) -> dict[str, Any]:
        """One model call. Free-text only: chat does not complete structures."""
        self._grants.require(Capability.THINK)
        if schema is not None:
            # A structured completion is the task pipeline's shape. Refusing
            # it here keeps the door honest: a caller that needs a schema is
            # not having a conversation, and silently completing a structure
            # from a chat prompt would be a second extractor in the wrong
            # layer.
            raise InvalidCallParamsError(
                "chat think is a free-text call; schema-bearing calls are not chat-shaped"
            )
        del role, budget  # accepted for protocol shape; chat has one role, one budget
        on_retry = self._retry_sink()
        if on_retry is None:
            reply = await self._model.reply(prompt, on_delta=on_delta)
        else:
            # The cast is licensed by the runtime signature check inside
            # ``_retry_sink`` — the only models that take this branch are
            # the ones whose ``reply`` declares the keyword.
            reply = await cast("_RetryAwareModel", self._model).reply(
                prompt, on_delta=on_delta, on_retry=on_retry
            )
        return {"text": reply.text, "tokens_used": reply.tokens_used}

    def _retry_sink(self) -> RetrySink | None:
        """The retry hook for a model that declares one, else ``None``.

        A retry happens inside the chat model seam
        (:class:`~paa.tui.chat.resilience.ResilientChatModel` — retry, backoff
        and breaker live there so a retry never writes a second ledger row),
        which is why the loop cannot fire this phase itself: the loop only
        sees the call's return. The hook converts the seam's retry into a
        ``retrying`` phase on the turn's status sink, carrying the attempt
        numbers — never the failure's text, which is the outcome path's to
        report exactly once.

        The signature check is the same discipline
        :func:`_provider_accepts_query` holds for the context-provider slot:
        ``ChatModel`` is a protocol a host can implement with any callable,
        so the seam cannot force a new keyword on old code — a model that
        does not declare ``on_retry`` is called exactly as it always was.
        """
        sink = self._status_sink
        if sink is None or not _model_accepts_on_retry(self._model):
            return None

        async def on_retry(attempt: int, attempts_total: int) -> None:
            await sink(
                PHASE_RETRYING,
                {"attempt": attempt, "attempts_total": attempts_total},
            )

        return on_retry

    async def recall(self, query: str, *, k: int = 10) -> list[dict[str, Any]]:
        """Semantic facts for this turn — global, with the origin stamped."""
        self._grants.require(Capability.RECALL)
        facts = await self._consult_semantic(query, k)
        await self._journal.recall_consulted(
            turn_id=self._turn_id,
            query=query,
            k=k,
            fact_ids=[str(fact["id"]) for fact in facts],
        )
        return facts

    async def remember(self, fact: Mapping[str, Any]) -> None:
        """One turn signal through the MemoryCreator (the protocol's memory write).

        ``{"kind": "user"|"assistant", "text": ...}``. A user signal is
        filed to the cold lake and extracted; an assistant signal is filed
        and marked processed *without* extraction — see the module docstring
        for why a model's paraphrase must not become memory. Returns
        ``None`` (the protocol's shape); the write's outcome lands on
        :attr:`writes` and in the ``MEMORY_SIGNAL_EXTRACTED`` row.
        """
        self._grants.require(Capability.REMEMBER)
        text = fact.get("text")
        if not isinstance(text, str) or not text:
            raise InvalidCallParamsError("remember requires a non-empty 'text' string")
        kind = fact.get("kind", _ROLE_USER)
        role = kind if kind in (_ROLE_USER, _ROLE_ASSISTANT) else _ROLE_USER
        payload: dict[str, Any] = {
            "session_id": str(self._session_id),
            "turn_id": self._turn_id,
            "role": role,
            "text": text,
        }
        if self._signals is None:
            # Degrade-never-raise: no cold lake means no episodic record, but
            # the semantic path still runs — on an unpersisted envelope,
            # because process_signal reads a mapping as a cold-lake row and
            # a bare payload has no "id" to read (the same shape the MCP
            # surface's degrade uses). The assistant role stays episodic-only
            # here exactly like the persisted path: a model's paraphrase of
            # memory must not write itself back as a new fact.
            signal_id: str | None = None
            if role == _ROLE_ASSISTANT:
                outcome = "episodic_only"
                facts_written: list[str] = []
            else:
                result = await self._creator.process_signal(
                    SignalEnvelope(
                        id=f"ephemeral:{self._turn_id}:{role}",
                        channel=CHAT_CHANNEL,
                        payload=payload,
                        raw=canonical_json(payload),
                        persisted=False,
                    )
                )
                outcome = result.outcome.value
                facts_written = result.facts_written
        else:
            recorded = await self._signals.record(
                CHAT_CHANNEL,
                payload,
                external_id=f"{self._session_id}:{self._turn_id}:{role}",
            )
            signal = recorded.signal
            signal_id = signal.id
            if role == _ROLE_ASSISTANT:
                # Episodic only. The reply is the model speaking, not the
                # world asserting; extracting it would let a paraphrase of
                # memory (or a hallucination) write itself back as a new
                # fact. ``processed`` is the honest row status: this signal
                # has been handled, deliberately, by the turn itself.
                await self._signals.mark_processed(signal.id)
                outcome = "episodic_only"
                facts_written = []
            else:
                result = await self._creator.process_signal(signal.id)
                outcome = result.outcome.value
                facts_written = result.facts_written
        await self._journal.signal_extracted(
            turn_id=self._turn_id,
            signal_id=signal_id or f"ephemeral:{self._turn_id}:{role}",
            outcome=outcome,
            facts_written=facts_written,
        )
        self._writes.append(
            {
                "role": role,
                "signal_id": signal_id,
                "outcome": outcome,
                "facts_written": facts_written,
            }
        )

    async def episodic_turns(
        self, target_session_id: uuid.UUID, *, k: int
    ) -> list[dict[str, Any]]:
        """Raw turns of one session, oldest first — the isolation fence lives here.

        Reading *another* session's episodic record without the operator's
        ``cross_session_episodic`` flag is refused, and the refusal is a
        ``MEMORY_RECALL_CONSULTED`` row with ``refused=True`` — the ledger
        shows the fence worked, not merely that a call failed.
        """
        if (
            target_session_id != self._session_id
            and not self._settings.cross_session_episodic
        ):
            await self._journal.recall_consulted(
                turn_id=self._turn_id,
                query=f"episodic:{target_session_id}",
                k=k,
                fact_ids=[],
                refused=True,
                refusal_reason=(
                    "cross-session episodic read denied: "
                    "PAA_CHAT__CROSS_SESSION_EPISODIC is off"
                ),
            )
            raise PaaError(
                "cross-session episodic read requires PAA_CHAT__CROSS_SESSION_EPISODIC",
                requested_session=str(target_session_id),
                session=str(self._session_id),
            )

        turns = await self._read_episodic(target_session_id, k)
        await self._journal.recall_consulted(
            turn_id=self._turn_id,
            query=f"episodic:{target_session_id}",
            k=k,
            # Episodic consults serve turns, not facts; the served turn ids
            # ride the same list so ``returned`` stays truthful either way.
            fact_ids=[
                str(turn["turn_id"])
                for turn in turns
                if isinstance(turn.get("turn_id"), str)
            ],
        )
        return turns

    async def _read_episodic(
        self, target_session_id: uuid.UUID, k: int
    ) -> list[dict[str, Any]]:
        """The cold-lake read behind :meth:`episodic_turns`. Newest first, reversed.

        One session-filtered query bounded by ``k`` (#107): the channel walk
        this replaced read — and JSON-parsed — every row of every session
        newer than this session's k-th-newest match, because session
        identity lived only inside the payload, so a session with three
        relevant turns could scan the whole multi-session channel. The
        defensive payload parse stays: a row inside the window whose
        payload is malformed, or not a mapping, or whose payload names a
        different session than its column does, is skipped, not fatal — the
        row also consumes a window slot, which is the accepted price of
        the bounded read (a malformed row displaces an older good one
        rather than the read walking past it without limit).
        """
        if self._signals is None or k <= 0:
            return []
        signals = await self._signals.recent_by_session(
            CHAT_CHANNEL, str(target_session_id), limit=k
        )
        found: list[dict[str, Any]] = []
        for signal in reversed(signals):
            try:
                payload: Any = json.loads(signal.raw_payload)
            except ValueError:
                continue  # a malformed row is skipped, not fatal
            if not isinstance(payload, Mapping):
                continue
            if payload.get("session_id") != str(target_session_id):
                continue
            text = payload.get("text")
            if not isinstance(text, str):
                continue
            found.append(
                {
                    "turn_id": payload.get("turn_id"),
                    "role": payload.get("role", _ROLE_USER),
                    "text": text,
                    "received_at": signal.received_at,
                }
            )
        return found

    async def _consult_semantic(self, query: str, k: int) -> list[dict[str, Any]]:
        """Probe the fact store and shape the recall result.

        The full query is probed first (a phrase match is the best evidence);
        individual tokens follow, longest first, so "What happens on
        Friday?" still finds the fact that says ``is Friday`` through
        ``search_facts_by_text``'s substring match. Quarantined facts — the
        records parked in ``hot_serving_unresolved_buffer`` awaiting a human
        — are excluded here and again by the bundle's marker filter.
        """
        if k <= 0:
            return []
        quarantined = await self._quarantined_fact_ids()
        results: dict[str, Fact] = {}
        for probe in _recall_probes(query):
            found = await self._facts.search_facts_by_text(probe, limit=k)
            for fact in found:
                if fact.id in quarantined or fact.id in results:
                    continue
                results[fact.id] = fact
            if len(results) >= k:
                break
        ranked = sorted(
            results.values(), key=lambda f: (-f.confidence, -f.importance, f.id)
        )
        shaped: list[dict[str, Any]] = []
        for fact in ranked[:k]:
            shaped.append(await self._fact_dict(fact))
        return shaped

    async def _fact_dict(self, fact: Fact) -> dict[str, Any]:
        """One fact as the recall/bundle mapping, origin session resolved."""
        return {
            "id": fact.id,
            "statement": fact.statement,
            "confidence": fact.confidence,
            "importance": fact.importance,
            "memory_domain": fact.domain,
            "entity_name": fact.entity_name,
            "predicate": fact.predicate,
            "object_value": fact.object_value,
            "source_signal_id": fact.source_signal_id,
            "session_id": await self._origin_session(fact),
        }

    async def _origin_session(self, fact: Fact) -> str | None:
        """The chat session a fact came from, via its signal's external id.

        The signal's ``external_id`` is ``<session_id>:<turn_id>:<role>``
        (see :meth:`remember`), so the origin is one column read — no JSON
        parse, no derived index. A fact from outside chat has no chat signal
        and answers ``None``, which is the honest answer.
        """
        if self._signals is None or fact.source_signal_id is None:
            return None
        signal = await self._signals.get(fact.source_signal_id)
        if signal is None or signal.external_id is None:
            return None
        return signal.external_id.split(":", 1)[0] or None

    async def _quarantined_fact_ids(self) -> frozenset[str]:
        """Ids of facts parked in the open-conflict buffer (RFC §4.2).

        The buffer stores the two sides of a contradiction as JSON blobs;
        both carry the fact ``id``. Parsing is bounded by the open-conflict
        set, and an unreadable row contributes nothing rather than failing
        the recall — quarantine exclusion must not become a recall outage.
        """
        rows = await self._db.fetch_all(
            "SELECT incumbent_fact, challenger_fact FROM hot_serving_unresolved_buffer "
            "WHERE resolved_at IS NULL"
        )
        ids: set[str] = set()
        for row in rows:
            for column in ("incumbent_fact", "challenger_fact"):
                try:
                    parsed: Any = json.loads(row[column])
                except ValueError:
                    continue
                if isinstance(parsed, Mapping) and isinstance(parsed.get("id"), str):
                    ids.add(parsed["id"])
        return frozenset(ids)

    # -- determinism aids and heartbeat ---------------------------------------

    async def now(self) -> datetime:
        """Recorded time — the clock a replayable pipeline is allowed to read."""
        return datetime.now(UTC)

    async def random(self) -> float:
        """Seeded per session lineage, so a replayed session draws the same values."""
        self._rng_state = (
            self._rng_state * 6364136223846793005 + 1442695040888963407
        ) % (1 << 64)
        return self._rng_state / (1 << 64)

    async def progress(self, status: str) -> None:
        """Heartbeat; never journalled."""
        log.debug(
            "chat.progress",
            session_id=str(self._session_id),
            turn_id=self._turn_id,
            status=status,
        )

    # -- refused capabilities (protocol shape; the grant set refuses first) ----

    async def call_agent(
        self, role: AgentRole, message: AgentMessage, agent_ctx: AgentContext
    ) -> AgentResult[Any]:
        self._grants.require(Capability.CALL_AGENT)
        raise CapabilityNotGrantedError(Capability.CALL_AGENT.value)  # pragma: no cover

    async def use_skill(self, name: str, args: Mapping[str, Any]) -> str:
        """Run one capability through the extension surface's door.

        Live only when the host bound a dispatcher — the grant set
        refuses first otherwise (ADR-0051's only door, unchanged). The
        dispatcher is the whole policy/sandbox/journal path: the USA's
        permission check fires before any sandbox boots, the adapter
        runs under containment, and the coder journal records the call's
        ``TOOL_CALL_*`` rows. A refusal propagates as the error it is;
        the turn's own failure handling journals it on the session.
        """
        self._grants.require(Capability.USE_SKILL)
        if self._skill_dispatcher is None:  # pragma: no cover - grants refused first
            raise CapabilityNotGrantedError(Capability.USE_SKILL.value)
        return await self._skill_dispatcher(name, args, session_id=self._session_id)

    async def gate(self, role: AgentRole, payload: Mapping[str, Any]) -> TaskProjection:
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

    async def check_policy(self, state: TaskProjection) -> TaskProjection:
        self._grants.require(Capability.POLICY_CHECK)
        raise CapabilityNotGrantedError(Capability.POLICY_CHECK.value)  # pragma: no cover

    async def commit(self, *, steps_completed: int, tokens_consumed: int) -> None:
        self._grants.require(Capability.COMMIT)
        raise CapabilityNotGrantedError(Capability.COMMIT.value)  # pragma: no cover

    async def sub_run(self, name: str, task_input: Mapping[str, Any]) -> PipelineResult:
        self._grants.require(Capability.SUB_RUN)
        raise CapabilityNotGrantedError(Capability.SUB_RUN.value)  # pragma: no cover

    # -- in-process transport reads -------------------------------------------

    async def stage_question(self, role: AgentRole) -> GateQuestion | None:
        """Chat opens no gates; there is never a question staged."""
        return None

    async def project(self) -> TaskProjection:
        """Re-read the session lineage's projection (the R2 read)."""
        return await project(self._ledger, self._session_id)


def _provider_accepts_query(provider: ContextProvider) -> bool:
    """Whether the provider's signature declares a ``query`` parameter.

    The slot's replacement is a plain callable, so the seam cannot force a
    new keyword on old code — the same discipline the native skill adapter
    applies to an optional secret broker (skills/adapters/native.py). A
    provider that declares ``query`` (or catches ``**kwargs``) receives the
    turn's question; one that does not is called exactly as before, which
    keeps every overlay-era replacement working while the shipped compiler
    becomes query-aware.

    Deterministic: a signature is a property of the callable, not of the
    call site, so the same provider always takes the same branch.
    """
    try:
        parameters = inspect.signature(provider).parameters
    except (TypeError, ValueError):  # pragma: no cover — exotic callables
        return False
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True
    return "query" in parameters


def _model_accepts_on_retry(model: ChatModel) -> bool:
    """Whether the chat model's ``reply`` declares an ``on_retry`` parameter.

    The retry hook rides the same discipline :func:`_provider_accepts_query`
    holds for the context slot: ``ChatModel`` is a protocol a host can
    implement with any callable shape, so the facade cannot force a new
    keyword on old code — the offline echo, a registry-backed provider and
    every test double are called exactly as they always were, and only a
    model that declares ``on_retry`` (the resilience wrapper does) receives
    it. Deterministic: a signature is a property of the callable, not of
    the call site.
    """
    try:
        parameters = inspect.signature(model.reply).parameters
    except (TypeError, ValueError):  # pragma: no cover — exotic callables
        return False
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True
    return "on_retry" in parameters


def _recall_probes(query: str) -> list[str]:
    """The probe order for one recall: whole phrase first, then tokens.

    Deterministic: the full normalised query, then the length-3+ tokens
    sorted by descending length with an alphabetical tiebreak — never dict
    order, never wall-clock. NULs are dropped, not refused: this is an
    internal recall path (AGENTS.md's split — a model-supplied tool argument
    is refused, an internal path drops it and carries on).
    """
    normalised = " ".join(query.replace("\x00", " ").split())
    probes: list[str] = []
    if normalised:
        probes.append(normalised)
    tokens = {
        stripped
        for token in normalised.split()
        if len(stripped := token.strip(_PROBE_STRIP)) >= 3
    }
    probes.extend(sorted(tokens, key=lambda t: (-len(t), t)))
    return probes


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------


class ChatLoop:
    """Built-in pipeline #2: one conversational turn per ``run``.

    Constructed with the session journal (the host built it; the loop fires
    it at the flow points, exactly as the coder loop fires its
    :class:`~paa.coder.journal.LedgerToolJournal`). The facade the host
    minted carries the capabilities; the loop carries the order of
    operations. The class is stateless between runs and one instance may
    serve every turn of the session its journal is bound to.
    """

    name = "builtin.chat"
    version = "4.1.0"
    requires_runtime = ">=4.1,<5"
    required_permissions: frozenset[Permission] = frozenset()
    # The ask includes USE_SKILL (C8.4): the loop honours the
    # ``@use-skill`` directive when the host mints the extended grant
    # set. The ask is the ceiling an overlay narrows; the grant is the
    # host's word, and a host that binds no extension surface mints the
    # base three and the loop never calls the door.
    capabilities = CHAT_EXTENSION_CAPABILITIES
    limits = RunLimits()

    def __init__(self, journal: ChatSessionJournal) -> None:
        self._journal = journal

    async def run(self, task: PipelineTask, ctx: _FacadeProtocol) -> PipelineResult:
        """Drive one turn: propose → recall → bundle → think → remember → complete."""
        facade = self._turn_facade(ctx)
        turn_id = _turn_id_of(task)
        text = task.goal

        # Ledger before side effect, always: the PROPOSED row attests the
        # user's message (hash, length, shape preview) before anything reads
        # memory, calls a model, or writes a signal.
        await self._journal.turn_proposed(turn_id, text)

        collected: list[str] = []
        user_delta = task.params.get("on_delta")
        user_status = task.params.get("on_status")
        sink: DeltaSink | None = None
        # Initialised before the try so the failure handler below can report
        # the calls already attempted: a refusal raises out of the dispatch
        # mid-turn, and the failed result must still name the skill in flight.
        skill_calls: list[str] = []
        skill_outcomes: list[tuple[str, str]] = []
        if facade.streaming and user_delta is not None:

            async def sink(delta: str) -> None:
                collected.append(delta)
                await user_delta(delta)

        async def phase(key: str, **detail: Any) -> None:
            # Transport-only, exactly like ``sink``: a phase rides the
            # caller's callback and never touches the ledger, the reply,
            # or the partial reply a cancel records (``collected`` gets
            # nothing — only ``sink`` writes into it). A host that passed
            # no sink runs the turn it always ran.
            if user_status is not None:
                await user_status(key, detail)

        try:
            await phase(PHASE_RETRIEVING)
            recalled = await facade.recall(text, k=facade.recall_k)
            await phase(PHASE_CONSULTING_CONTEXT)
            turns = await facade.episodic_turns(facade.session_id, k=facade.last_k_turns)
            # The context-provider slot (C6.4 / P1.5): the packet comes
            # from whatever the host resolved the slot to — the shipped
            # compiler by default, an overlay's replacement when the
            # operator filled the slot. The replacement owns the same
            # contract: same inputs, a bundle (or bundle-shaped) packet
            # back, and the packet — not the inputs — is what the prompt
            # renders below.
            bundle = facade.build_context(
                persona=facade.persona,
                recalled_facts=recalled,
                recent_turns=turns,
                token_ceiling=facade.tokens_budget,
                query=text,
            )
            # The prompt renders the packet, not the inputs: persona and
            # history are what the bundle packed (a ceiling that evicted the
            # persona assembled the packet without its instructions — the
            # prompt must say so, not sneak the instructions back in), and
            # the facts section is the provenance (packed facts only). The
            # user's message rides outside the budget: it is the input the
            # turn exists to answer, not assembled context.
            packed_persona = next(
                (
                    element.content
                    for element in bundle.packet.elements
                    if element.slot == PERSONA_SLOT
                ),
                "",
            )
            prompt = render_chat_prompt(
                persona=packed_persona,
                facts=[p.statement for p in bundle.provenance],
                turns=bundle.turns,
                message=text,
                capabilities=facade.capabilities,
            )

            # Only a host that can dispatch skills treats a directive as
            # anything but plain reply text, so only it needs the gate.
            def round_sink() -> _DirectiveGate | DeltaSink | None:
                if sink is None or not facade.skill_dispatch_granted:
                    return sink
                return _DirectiveGate(sink)

            gate = round_sink()
            await phase(PHASE_THINKING)
            completion = await facade.think(
                prompt,
                budget=facade.tokens_budget,
                on_delta=gate,
            )
            reply = str(completion.get("text", ""))
            tokens_used = int(completion.get("tokens_used", 0))

            # The extension surface's bounded think→act→observe rounds
            # (C8.4): a reply that opens with the ``@use-skill``
            # directive runs that capability and the model thinks again
            # with the result. Bounded by _MAX_SKILL_CALLS_PER_TURN; a
            # host that granted no skill door never enters (the reply
            # stands as plain text, the turn is exactly what it always
            # was); the skill's own TOOL_CALL_* rows ride their own
            # lineages through the coder journal, so this session's
            # event vocabulary is unchanged by the rounds.
            skill_results: list[str] = []
            previous: SkillDirective | None = None
            while (
                facade.skill_dispatch_granted
                and len(skill_calls) < _MAX_SKILL_CALLS_PER_TURN
                and (directive := parse_skill_directive(reply)) is not None
            ):
                if directive == previous:
                    # Asking again for exactly what was just answered makes
                    # no progress; running it again would repeat its effects.
                    reply = (
                        f"The same request for skill {directive.name} was repeated, "
                        f"so it was not run again. Its result: {skill_results[-1]}"
                    )
                    gate = sink
                    if sink is not None:
                        await sink(reply)
                    break
                previous = directive
                # Status goes to the status channel only (issue #57): it is
                # not reply text, so it stays out of the partial reply a
                # cancel records — the same rule the inline delta hack it
                # replaces stated, now without writing into the reply
                # stream at all.
                await phase(PHASE_TOOL_CALL, **{PHASE_SKILL_KEY: directive.name})
                skill_calls.append(directive.name)
                result_text = await facade.use_skill(directive.name, directive.arguments)
                skill_outcomes.append(
                    (directive.name, skill_call_outcome(directive.name, result_text))
                )
                skill_results.append(result_text)
                prompt = render_chat_prompt(
                    persona=packed_persona,
                    facts=[p.statement for p in bundle.provenance],
                    turns=bundle.turns,
                    message=text,
                    capabilities=facade.capabilities,
                    skill_results=tuple(skill_results),
                )
                gate = round_sink()
                await phase(PHASE_THINKING)
                completion = await facade.think(
                    prompt,
                    budget=facade.tokens_budget,
                    on_delta=gate,
                )
                reply = str(completion.get("text", ""))
                tokens_used += int(completion.get("tokens_used", 0))

            # A held round that was not dispatched (malformed, or past the
            # per-turn bound) is the reply, so the user must still see it.
            if isinstance(gate, _DirectiveGate):
                await gate.release()

            await phase(PHASE_WRITING_MEMORY)
            await facade.remember({"kind": _ROLE_USER, "text": text, "turn_id": turn_id})
            if reply:
                await facade.remember(
                    {"kind": _ROLE_ASSISTANT, "text": reply, "turn_id": turn_id}
                )
            writes = facade.writes
            user_write: dict[str, Any] = next(
                (w for w in writes if w.get("role") == _ROLE_USER),
                {"facts_written": []},
            )

            signal_ids = [
                str(write["signal_id"])
                for write in writes
                if write.get("signal_id") is not None
            ]
            recalled_ids = [str(fact["id"]) for fact in recalled]
            await self._journal.turn_completed(
                turn_id,
                reply=reply,
                tokens_consumed=tokens_used,
                recalled_fact_ids=recalled_ids,
                signal_ids=signal_ids,
                facts_written=[str(fid) for fid in user_write.get("facts_written", [])],
            )
            return PipelineResult(
                status=PipelineStatus.COMPLETED,
                summary=reply,
                metrics={
                    "turn_id": turn_id,
                    "recalled_fact_ids": recalled_ids,
                    "signal_ids": signal_ids,
                    "tokens_consumed": tokens_used,
                    "bundle_tokens": bundle.packet.allocated_tokens,
                    "token_ceiling": bundle.token_ceiling,
                    "skill_calls": tuple(skill_calls),
                    "skill_outcomes": tuple(skill_outcomes),
                },
                artifacts=[
                    PipelineArtifact(kind="chat_reply", sha256=text_sha256(reply))
                ],
            )
        except asyncio.CancelledError:
            # Shielded: the task is already unwinding, and a second cancel
            # mid-write must not drop the CANCELLED row and leave the
            # PROPOSED outcome-less (the sweep would then record a crash
            # where the operator stopped the turn). Re-raised, never
            # swallowed — a cancelled run is not a completed one.
            await asyncio.shield(
                self._journal.turn_cancelled(turn_id, partial_reply="".join(collected))
            )
            raise
        except Exception as exc:
            reason = redact(f"{type(exc).__name__}: {exc}")[:200]
            await self._journal.turn_failed(turn_id, reason=reason)
            return PipelineResult(
                status=PipelineStatus.FAILED,
                summary=reason,
                # The attempted calls ride the failed result too (a refusal
                # raises out of the dispatch): a turn that died mid-skill
                # shows which skill was in flight, not a bare reason.
                metrics={"turn_id": turn_id, "skill_calls": tuple(skill_calls)},
            )

    def _turn_facade(self, ctx: _FacadeProtocol) -> ChatTurnFacade:
        """Narrow the protocol to the facade the chat host mints.

        A foreign facade means the host wired the wrong door; that is a
        host bug worth naming, not a duck type to tolerate.
        """
        if not isinstance(ctx, ChatTurnFacade):
            raise PaaError(
                "chat pipeline requires the host-minted ChatTurnFacade",
                actual=type(ctx).__name__,
            )
        return ctx


def _turn_id_of(task: PipelineTask) -> str:
    """The turn id from the per-run task params, validated for the key."""
    value = task.params.get("turn_id")
    if not isinstance(value, str) or not value or ":" in value:
        raise ValueError(
            "chat turn requires a params['turn_id'] that is non-empty and free of ':' "
            f"— got {value!r}"
        )
    return value
