"""The chat service: the host callers talk to (TUI, MCP, CLI — later waves).

C4.1's caller-facing half. :class:`ChatService` owns the session lifecycle
(create, resume, list, end), the per-turn drive
(:meth:`ChatService.send` — streaming-capable through an optional delta
callback), and the wiring that turns a :class:`~paa.runtime.Runtime` into a
chat host. The loop (:mod:`paa.chat.loop`) owns the flow; the facade it
runs on is minted here, per turn, because *a facade is a grant and the host
is what grants* (ADR-0051) — the service is the chat grant's source.

The service imports nothing optional and talks to no provider directly: the
model seam resolves from ``ChatSettings.model`` (``echo`` by default, so the
whole product demos offline), and the cold-lake signal repository degrades
to ``None`` — losing episodic recall, never the turn — when the blob store
is unavailable, exactly the degrade-never-raise posture every factory in
``runtime.py`` holds.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog

from paa.chat.loop import (
    ChatLoop,
    ChatModel,
    ChatTurnFacade,
    ContextProvider,
    SkillDispatcher,
    build_chat_model,
)
from paa.chat.session import (
    ChatSessionJournal,
    ChatSessionRecord,
    SessionNotFoundError,
    list_sessions,
    session_record,
)
from paa.config import ChatSettings, ContextSettings
from paa.core.errors import PaaError
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import FactRepository
from paa.models.base import redact
from paa.pipelines.base import PipelineResult, PipelineStatus, PipelineTask
from paa.runtime import Runtime
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.base import RelationalBackend

if TYPE_CHECKING:
    from pathlib import Path

    from paa.chat.extensions import ChatExtensionSurface
    from paa.coder.commands import CommandRegistry

__all__ = ["ChatService", "DeltaSink", "TurnResult"]

log = structlog.get_logger(__name__)

#: The streaming surface: an async callback per reply delta. ``None`` means
#: "collect nothing, just give me the final reply" — the ledger records the
#: final reply either way.
DeltaSink = Callable[[str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class TurnResult:
    """The caller-facing outcome of one turn."""

    turn_id: str
    status: str
    """``PipelineStatus`` value: ``completed`` or ``failed``. A cancelled
    turn raises :class:`asyncio.CancelledError` instead of returning — the
    caller that cancelled already has the deltas it streamed."""

    reply: str
    error: str | None
    recalled_fact_ids: tuple[str, ...]
    signal_ids: tuple[str, ...]
    tokens_consumed: int
    bundle_tokens: int
    token_ceiling: int
    skill_calls: tuple[str, ...] = ()
    """The capabilities this turn ran through the extension surface
    (C8.4), in call order — the tool-call audit lives on the TOOL_CALL_*
    lineages; this is the caller-facing summary of what the turn used."""


class ChatService:
    """Sessions in, replies out. Everything else is the ledger's problem."""

    def __init__(
        self,
        *,
        ledger: LedgerStore,
        db: RelationalBackend,
        creator: MemoryCreator,
        settings: ChatSettings,
        permission_mode: PermissionMode = PermissionMode.ASK,
        context_settings: ContextSettings | None = None,
        model: ChatModel | None = None,
        signals: SignalRepository | None = None,
        context_provider: ContextProvider | None = None,
        extensions: ChatExtensionSurface | None = None,
    ) -> None:
        self._ledger = ledger
        self._db = db
        self._creator = creator
        # A second FactRepository instance over the same backend: the class
        # is a stateless door to the hot tables (the creator holds its own
        # instance for its writes), and the recall path needs the same door
        # without reaching through the creator's private attribute.
        self._facts = FactRepository(db)
        self._settings = settings
        self._permission_mode = permission_mode
        self._context_settings = context_settings
        self._model = model if model is not None else build_chat_model(settings)
        self._signals = signals
        # The context-provider slot (C6.4 / P1.5): ``None`` means the
        # shipped compiler — the facade resolves the default itself, so
        # this stays "the host may resolve an overlay's ref and hand the
        # result here", nothing more.
        self._context_provider = context_provider
        # The extension surface (C8.4): ``None`` keeps the turn exactly
        # what it always was — no capability section, no skill door.
        self._extensions = extensions
        # Loaded ``PAA_HOME/commands/*.md`` for the slash seam in ``send``:
        # ``None`` until the first ``/name`` message, then one registry
        # for the service instance's life.
        self._commands: CommandRegistry | None = None

    @classmethod
    def from_runtime(
        cls,
        runtime: Runtime,
        *,
        settings: ChatSettings | None = None,
        context_provider: ContextProvider | None = None,
        extensions: ChatExtensionSurface | None = None,
    ) -> ChatService:
        """Wire a chat host off a built runtime.

        The cold-lake signal repository is built the way the ingestion API
        builds its own (``paa.api.app._signal_repo``): through the blob-store
        *factory*, so a deployment configured for S3 does not quietly keep
        chat payloads on local disk — and, like every factory in this tree,
        it degrades to ``None`` rather than failing boot.

        ``context_provider`` is the host-resolved context slot (C6.4): the
        factory accepts a replacement rather than resolving one itself, so
        a one-shot pipeline runner can apply an overlay's ref before the
        service exists. ``None`` keeps the shipped compiler.

        ``extensions`` is the host-built extension surface (C8.4): the
        surface owns operator decisions the service cannot make itself
        (the ``allow_unverified`` opt-in, the scanner, the harness flag),
        so the CLI constructs it from its flags and hands it here.
        ``None`` serves the plain chat product — no catalogue, no door.
        """
        signals: SignalRepository | None = None
        try:
            from paa.storage.coldlake import get_blob_store

            signals = SignalRepository(runtime.db, get_blob_store(runtime.settings.storage))
        except Exception as exc:
            log.warning("chat.signal_repo_unavailable", error=redact(str(exc)))

        creator = runtime.memory_creator
        if creator is None:
            raise PaaError(
                "chat requires a MemoryCreator; build the runtime with one",
            )
        return cls(
            ledger=runtime.ledger,
            db=runtime.db,
            creator=creator,
            settings=settings or runtime.settings.chat,
            permission_mode=runtime.settings.policy.mode,
            context_settings=runtime.settings.context,
            signals=signals,
            context_provider=context_provider,
            extensions=extensions,
        )

    # -- sessions -------------------------------------------------------------

    async def create_session(
        self, *, scope: str = "personal", mandate_ref: str | None = None
    ) -> uuid.UUID:
        """Start a session: one lineage, one ``CHAT_SESSION_STARTED`` row."""
        session_id = uuid.uuid4()
        journal = ChatSessionJournal(self._ledger, session_id)
        await journal.session_started(
            scope=scope,
            mandate_ref=mandate_ref,
            model=self._settings.model,
            cross_session_episodic=self._settings.cross_session_episodic,
        )
        log.info(
            "chat.session_started",
            session_id=str(session_id),
            scope=scope,
            model=self._settings.model,
        )
        return session_id

    async def resume_session(self, session_id: uuid.UUID) -> ChatSessionRecord:
        """Fold a session's lineage and hand back its record.

        Resume is the substrate's native trick: the lineage is the truth, so
        resuming is re-reading it. A session id that names no started
        lineage raises :class:`SessionNotFoundError` — a resumed session that
        never existed must fail loudly, not silently start over.
        """
        record = await session_record(self._ledger, session_id)
        if record is None:
            raise SessionNotFoundError(
                f"no chat session lineage for {session_id}",
                session_id=str(session_id),
            )
        return record

    async def list_sessions(self, *, limit: int = 100) -> list[ChatSessionRecord]:
        """Every session, newest first — folded from the ledger, never indexed."""
        return await list_sessions(self._ledger, limit=limit)

    async def end_session(
        self, session_id: uuid.UUID, *, stopped_reason: str = "user"
    ) -> ChatSessionRecord:
        """Close a session with the fold's own counters on the ``ENDED`` row."""
        record = await self.resume_session(session_id)
        journal = ChatSessionJournal(self._ledger, session_id)
        await journal.session_ended(
            stopped_reason=stopped_reason,
            turns_proposed=record.turns_proposed,
            turns_completed=record.turns_completed,
            turns_failed=record.turns_failed,
            turns_cancelled=record.turns_cancelled,
            tokens_consumed=record.tokens_consumed,
        )
        return await self.resume_session(session_id)

    # -- turns ----------------------------------------------------------------

    async def send(
        self,
        session_id: uuid.UUID,
        text: str,
        *,
        on_delta: DeltaSink | None = None,
    ) -> TurnResult:
        """Send one user message and drive one turn to a terminal outcome.

        ``on_delta`` receives reply chunks as they stream (echo chunks the
        finished reply; a provider with a native stream would feed real
        tokens). Cancelling the caller's task mid-stream records
        ``CHAT_TURN_CANCELLED`` and re-raises :class:`asyncio.CancelledError`
        — the caller keeps the deltas it already collected.

        A leading ``/name`` whose name matches a command loaded from
        ``PAA_HOME/commands/*.md`` is expanded before the turn runs: the
        command's template with ``$ARGUMENTS`` bound to the text after the
        name. This seam is what lets imported harness commands (and any
        personal ``.md`` file) participate in *every* chat surface — TUI,
        CLI and ACP all funnel through ``send``, so none of them needs its
        own expansion. An unknown ``/name`` is not an error: it falls
        through as plain text, the same pass-through the dispatch grammar
        itself defines. Loaded commands are cached per service instance,
        lazily on the first slash message.
        """
        if not text.strip():
            raise PaaError("chat message must not be empty", session_id=str(session_id))
        await self.resume_session(session_id)  # a send to an unknown session fails here
        text = self._expand_slash_command(text)

        turn_id = str(uuid.uuid4())
        journal = ChatSessionJournal(self._ledger, session_id)
        # The extension surface's per-turn grants (C8.4): the catalogue is
        # snapshotted here, before the turn runs, so a skill installed
        # mid-turn by another surface cannot change what this turn's
        # model was told exists — and the dispatcher is the surface's
        # own policy/sandbox/journal door, never a raw registry handle.
        skill_dispatcher: SkillDispatcher | None = None
        capability_lines: tuple[str, ...] = ()
        if self._extensions is not None:
            skill_dispatcher = self._extensions.dispatch_skill_text
            from paa.chat.extensions import render_capability_lines

            capability_lines = tuple(
                render_capability_lines(await self._extensions.capability_catalogue())
            )
        facade = ChatTurnFacade(
            session_id=session_id,
            turn_id=turn_id,
            journal=journal,
            ledger=self._ledger,
            model=self._model,
            creator=self._creator,
            facts=self._facts,
            db=self._db,
            settings=self._settings,
            permission_mode=self._permission_mode,
            signals=self._signals,
            context_settings=self._context_settings,
            context_provider=self._context_provider,
            skill_dispatcher=skill_dispatcher,
            capabilities=capability_lines,
        )
        task = PipelineTask(
            correlation_id=session_id,
            session_id=session_id,
            goal=text,
            params={"turn_id": turn_id, "on_delta": on_delta},
        )
        result = await ChatLoop(journal).run(task, facade)
        return self._turn_result(turn_id, result)

    # -- introspection ----------------------------------------------------------

    def _expand_slash_command(self, text: str) -> str:
        """Expand a known ``/name`` against the loaded markdown commands.

        The loader and its template expansion are the coder loop's own
        (:func:`paa.coder.commands.parse_command_line` and
        ``_expand_template``), reused here so chat and the coding loop
        agree on one command grammar. ``None`` from the parser (no
        leading slash) or an unknown name both return the text verbatim;
        the cache is the service instance's ``PAA_HOME/commands`` scan,
        built on the first slash message and reused for the instance's
        life.
        """
        from paa.coder.commands import CommandRegistry, _expand_template, parse_command_line

        parsed = parse_command_line(text)
        if parsed is None:
            return text
        if self._commands is None:
            registry = CommandRegistry()
            registry.load_markdown_commands(self._command_dir())
            self._commands = registry
        command = self._commands.get(parsed[0])
        if command is None or command.prompt_template is None:
            return text
        # The coder loop's own expander: positionals ``$1..$9`` first,
        # ``$ARGUMENTS`` last — the exact grammar a coding-loop command and
        # an imported harness command share, so one template runs in both
        # surfaces identically.
        return _expand_template(command.prompt_template, parsed[1])

    def _command_dir(self) -> Path:
        """``PAA_HOME/commands`` — the same home every other seam uses."""
        from paa.config import get_settings

        return get_settings().home / "commands"

    @property
    def settings(self) -> ChatSettings:
        return self._settings

    async def session_record(self, session_id: uuid.UUID) -> ChatSessionRecord | None:
        return await session_record(self._ledger, session_id)

    def _turn_result(self, turn_id: str, result: PipelineResult) -> TurnResult:
        metrics = result.metrics
        return TurnResult(
            turn_id=turn_id,
            status=result.status.value,
            reply=result.summary,
            error=result.summary if result.status is PipelineStatus.FAILED else None,
            recalled_fact_ids=tuple(metrics.get("recalled_fact_ids", ())),
            signal_ids=tuple(metrics.get("signal_ids", ())),
            tokens_consumed=int(metrics.get("tokens_consumed", 0)),
            bundle_tokens=int(metrics.get("bundle_tokens", 0)),
            token_ceiling=int(metrics.get("token_ceiling", 0)),
            skill_calls=tuple(metrics.get("skill_calls", ())),
        )
