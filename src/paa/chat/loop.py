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
import json
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import structlog

from paa.agents.base import AgentContext, AgentMessage, AgentResult
from paa.chat.context_bundle import PERSONA_SLOT, build_context_bundle
from paa.chat.session import CHAT_CHANNEL, ChatSessionJournal, text_sha256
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
from paa.memory.facts import Fact, FactRepository, trigram_similarity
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
#: ledger records the final reply either way, and per-token SSE plumbing is
#: a provider concern this wave does not own.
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

#: Credit a hop-expanded fact inherits from the probe-matched fact that
#: reached it. Half credit per hop is the shape of the whole budget: one hop
#: from a strong match still outranks a weak direct match, and the expansion
#: is one round only (see ``_consult_semantic``), so the decay is a promise
#: the code structure keeps rather than a constant an unbounded walk would
#: quietly break. It is also the tier's structural unit: a hop fact that does
#: not itself continue the chain decays *twice* (see ``_hop_expand``), so an
#: entity's chatter inherits a quarter of the parent's credit. Measured repro
#: margins this constant sets (issue #142): the link 0.2192 * 0.5 = 0.1096 vs
#: the unrelated fact's own 0.0989 — ~11%, flipping only below decay ≈ 0.451;
#: the link vs hub chatter 0.0548 — 2x, with chatter below the unrelated fact
#: for any decay < 0.671.
_RECALL_HOP_DECAY: Final = 0.5

#: Rows one hop may consider per seed. ``query_facts`` reads and decays every
#: row up to its own ``max_scan`` ceiling whatever ``limit`` it is handed —
#: the limit only cuts the ranked result — so asking for the entity's whole
#: pool costs no new SQL over the ``limit=k`` fetch this tier used to make;
#: the bounds that matter are the cuts in ``_hop_expand`` (at most ``k`` of
#: these rows join the pool, at most ``k`` object values are resolved).
_RECALL_HOP_POOL: Final = 10_000

#: A directive's skill name must satisfy the skill contract's own name
#: pattern (``^[a-z0-9_\-.]+$``, :data:`paa.skills.contracts.SKILL_NAME_PATTERN`)
#: — restated here as a compiled matcher rather than imported, because the
#: loop module's import budget is the chat pipeline's, not the skills
#: package's, and the two patterns drifting apart is what the tests pin.
_SKILL_NAME_OK: Final = re.compile(r"^[a-z0-9_\-.]+$")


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
    constructs it and this class adapts it. Streaming chunks the finished
    reply (see the module constant) — the ledger records the final reply
    either way, and per-token provider streaming is not this wave's surface.
    """

    def __init__(self, provider: ModelProvider, *, max_tokens: int = 1024) -> None:
        self._provider = provider
        self._max_tokens = max_tokens

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        request = CompletionRequest(
            messages=(Message(role="user", content=prompt),),
            max_tokens=self._max_tokens,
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
    ) -> Any:
        """Run the context-provider slot: assemble this turn's packet.

        The indirection is the slot, not a convenience: the loop asks the
        facade (the host-minted object) so the provider the host resolved
        an overlay's ``context_provider`` ref to is the one that runs —
        with the shipped compiler as the default when no overlay filled
        the slot. Pure: same inputs, same packet.
        """
        return self._context_provider(
            persona=persona,
            recalled_facts=recalled_facts,
            recent_turns=recent_turns,
            token_ceiling=token_ceiling,
        )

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
        reply = await self._model.reply(prompt, on_delta=on_delta)
        return {"text": reply.text, "tokens_used": reply.tokens_used}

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
            signal = await self._signals.record(
                CHAT_CHANNEL,
                payload,
                external_id=f"{self._session_id}:{self._turn_id}:{role}",
            )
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
        """The cold-lake read behind :meth:`episodic_turns`. Newest first, reversed."""
        if self._signals is None or k <= 0:
            return []
        found: list[dict[str, Any]] = []
        async for signal in self._signals.iter_by_channel(CHAT_CHANNEL, newest_first=True):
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
            if len(found) >= k:
                break
        found.reverse()
        return found

    async def _consult_semantic(self, query: str, k: int) -> list[dict[str, Any]]:
        """Probe the fact store and shape the recall result.

        The full query is probed first (a phrase match is the best evidence);
        individual tokens follow, longest first, so "What happens on
        Friday?" still finds the fact that says ``is Friday`` through
        ``search_facts_by_text``'s substring match. Quarantined facts — the
        records parked in ``hot_serving_unresolved_buffer`` awaiting a human
        — are excluded here and again by the bundle's marker filter.

        Ranking carries a query-relevance term (issue #142): every served
        fact's ``recall_score`` is the trigram similarity of the query to
        the fact's statement — the repo's canonical lexical gate, pure and
        deterministic, so the default install discriminates an on-topic fact
        from an unrelated one without waiting for a vector backend. The rank
        key is ``(-score, -confidence, -importance, id)`` (see
        :func:`_ranked_by_recall`): relevance decides, the fact's own
        standing breaks ties, the unique id makes the order total. A fact's
        score is its own lexical fit or — for facts only the hop expansion
        below found — the score of the fact that reached it, decayed one hop
        when the fact itself continues the chain and twice when it does not
        (``_hop_expand``); a fact found both ways keeps the better of
        the two.

        The hop expansion is the one-shot analogue of what ``paa agent``
        does by iterating ``recall_facts`` per entity: the top-k probe
        matches' object values are resolved as entities, and each resolved
        entity's live facts join the candidate pool with the parent's
        decayed score — that is what puts ``Borealis is owned by Cygnus`` in
        the served set when the query only names Atlas. It is bounded by
        construction: one round, seeded only from probe-matched facts (never
        from hop facts, so it is not a graph walk), at most ``k`` seeds, one
        ``resolve_entity`` plus one entity-pool ``query_facts`` (the same
        ``max_scan``-bounded scan the tier always paid) plus at most ``k``
        object resolutions per seed, at most ``k`` facts per seed join the
        pool, and the served set is still cut to ``k`` after ranking.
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
        scores: dict[str, float] = {
            fact.id: trigram_similarity(query, fact.statement) for fact in results.values()
        }
        # Seeds are the top-k probe matches only, so the expansion's fan-out
        # is bounded by k regardless of how large the probe pool grew before
        # the early break above.
        for seed in _ranked_by_recall(results.values(), scores)[:k]:
            await self._hop_expand(seed, scores, results, quarantined, k)
        shaped: list[dict[str, Any]] = []
        for fact in _ranked_by_recall(results.values(), scores)[:k]:
            shaped.append(await self._fact_dict(fact, recall_score=scores[fact.id]))
        return shaped

    async def _hop_expand(
        self,
        seed: Fact,
        scores: dict[str, float],
        results: dict[str, Fact],
        quarantined: frozenset[str],
        k: int,
    ) -> None:
        """One entity hop from ``seed``'s object value into the pool, in place.

        The coder loop walks hops by iterating ``recall_facts`` once per
        entity, driven by the model; the one-shot recall this method serves
        cannot. This is the bounded surrogate: a fact that says ``Atlas has
        dependency Borealis`` makes Borealis's own facts reachable even when
        the query never mentions Borealis — the exact omission issue #142
        filed. The hop is one round *by construction*: only probe-matched
        seeds reach this method, and the facts it adds are never fed back
        into it, so expansion cannot walk the graph.

        The tier discriminates structure from chatter (issue #142 under hub
        load): a fetched fact whose own object value resolves to an entity
        *continues the chain* and keeps the parent's full decayed credit;
        every other fetched fact decays a second time. Without that second
        decay all of an entity's facts tie at the parent's flat credit, the
        cut degenerates to the facts' own standing — raw recency, the
        pre-fix ranking disease one tier down — and a busy entity's freshest
        notes displace the structural link this hop exists to surface; on
        top of that, the per-entity fetch is ranked by the same decayed
        confidence, so under load it never even returns the link. Fetching
        the entity's whole bounded pool and cutting *here*, by recall's own
        total order, fixes both halves at once.

        Degrade-never-raise like every recall tier here: a blank object
        value, or one that resolves to no entity, contributes nothing. Most
        object values are phrases rather than entity names, so a miss is
        the normal case, not a failure.
        """
        if not seed.object_value.strip():
            return
        entity = await self._facts.resolve_entity(seed.object_value)
        if entity is None:
            return
        found = await self._facts.query_facts(entity_id=entity.id, limit=_RECALL_HOP_POOL)
        parent = scores[seed.id]
        # One structural check per name-shaped object value, capped at k: a
        # bare single-word object value is the shape an entity link takes
        # ("... is owned by Cygnus"); chatter carries phrase objects
        # ("background fact 39") and is classified without a query. The cap
        # bounds the resolutions (a miss spends budget too — the bound is on
        # queries, not on hits).
        resolves_left = k
        candidates: list[tuple[float, Fact]] = []
        for fact in found:
            if fact.id in quarantined:
                continue
            if fact.id in results:
                # A fact the pool already holds — probe-matched, or added by
                # an earlier seed's hop — keeps the better of the two scores
                # rather than letting either tier silently win. No structural
                # check (no resolution SQL) is spent on a fact the tier
                # already fetched and scored, so the second decay below
                # never applies to it.
                scores[fact.id] = max(scores[fact.id], parent * _RECALL_HOP_DECAY)
                continue
            # Structure keeps the parent's full decayed credit; a fact that
            # does not continue the chain decays again, separating the link
            # from chatter among facts new to this hop. The honest bound is
            # one seed per entity, not a tie guarantee: a fact already in
            # results takes the branch above at single decay, so a second
            # seed's hop to the same entity lets chatter re-tie the link —
            # a known limit, deferred here rather than worked around.
            credit = parent * _RECALL_HOP_DECAY * _RECALL_HOP_DECAY
            object_value = fact.object_value.strip()
            # Budget is spent freshest-first, so an older link's check can starve (known limit).
            if resolves_left > 0 and len(object_value.split()) == 1:
                resolves_left -= 1
                if await self._facts.resolve_entity(object_value) is not None:
                    credit = parent * _RECALL_HOP_DECAY
            candidates.append((credit, fact))
        # The per-seed contribution cap: at most k facts join the pool,
        # selected by recall's own total order so the tier's cut agrees
        # with the global one (deterministic, the id as the last resort).
        candidates.sort(key=lambda c: (-c[0], -c[1].confidence, -c[1].importance, c[1].id))
        for credit, fact in candidates[:k]:
            results[fact.id] = fact
            scores[fact.id] = credit

    async def _fact_dict(self, fact: Fact, *, recall_score: float) -> dict[str, Any]:
        """One fact as the recall/bundle mapping, origin session resolved.

        ``recall_score`` is the query-relevance the fact was served on — its
        lexical fit to the query, or the decayed hop score for hop-expanded
        facts. It rides the mapping because the context bundle reports it as
        the fact element's relevance: recall and the packet it feeds must
        agree on *why* a fact was served, not merely that it was.
        """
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
            "recall_score": recall_score,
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


def _ranked_by_recall(
    facts: Iterable[Fact], scores: Mapping[str, float]
) -> list[Fact]:
    """Recall's total order over candidates: best query fit first.

    ``(-score, -confidence, -importance, id)`` — the relevance signal
    decides, the fact's own standing breaks its ties, and the unique id
    makes the order total (ids are UUIDs and carry no order of their own,
    so the tiebreak is explicit rather than whichever order the store
    happened to emit). Pure: same facts and scores, same order, so the
    golden-determinism contract the bundle states is upheld here too.
    """
    return sorted(
        facts, key=lambda f: (-scores[f.id], -f.confidence, -f.importance, f.id)
    )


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
        sink: DeltaSink | None = None
        if facade.streaming and user_delta is not None:

            async def sink(delta: str) -> None:
                collected.append(delta)
                await user_delta(delta)

        try:
            recalled = await facade.recall(text, k=facade.recall_k)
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

            completion = await facade.think(
                prompt,
                budget=facade.tokens_budget,
                on_delta=sink,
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
            skill_calls: list[str] = []
            skill_results: list[str] = []
            while (
                facade.skill_dispatch_granted
                and len(skill_calls) < _MAX_SKILL_CALLS_PER_TURN
                and (directive := parse_skill_directive(reply)) is not None
            ):
                skill_calls.append(directive.name)
                result_text = await facade.use_skill(directive.name, directive.arguments)
                skill_results.append(result_text)
                prompt = render_chat_prompt(
                    persona=packed_persona,
                    facts=[p.statement for p in bundle.provenance],
                    turns=bundle.turns,
                    message=text,
                    capabilities=facade.capabilities,
                    skill_results=tuple(skill_results),
                )
                completion = await facade.think(
                    prompt,
                    budget=facade.tokens_budget,
                    on_delta=sink,
                )
                reply = str(completion.get("text", ""))
                tokens_used += int(completion.get("tokens_used", 0))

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
                metrics={"turn_id": turn_id},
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
