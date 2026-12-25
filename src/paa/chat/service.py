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
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import structlog

from paa.chat.loop import (
    ChatLoop,
    ChatModel,
    ChatTurnFacade,
    ContextProvider,
    SkillDispatcher,
    build_chat_model,
)
from paa.chat.naming import fallback_session_name, model_session_name
from paa.chat.session import (
    NAME_SOURCE_MODEL,
    NAME_SOURCE_USER,
    ChatSessionJournal,
    ChatSessionRecord,
    SessionNotFoundError,
    bound_session_name,
    list_sessions,
    session_record,
)
from paa.chat.status import StatusSink
from paa.config import ChatSettings, ContextSettings
from paa.core.errors import PaaError
from paa.core.types import EventType, PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import FactRepository
from paa.models.base import redact
from paa.pipelines.base import PipelineResult, PipelineStatus, PipelineTask
from paa.runtime import Runtime
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.base import RelationalBackend

if TYPE_CHECKING:
    from paa.chat.extensions import ChatExtensionSurface
    from paa.chat.work_tools import ChatWorkTools

__all__ = ["ChatService", "DeltaSink", "TurnResult"]

log = structlog.get_logger(__name__)


def _routed_dispatcher(work: ChatWorkTools, skills: SkillDispatcher) -> SkillDispatcher:
    """One dispatcher over two doors: work-tool names to the coder door.

    The work door's names are a closed set built at wiring time, so the
    routing is a set membership check, not a registry read: a name the
    coder catalogue holds runs the coder gate order (policy, confirm,
    coder journal), every other name falls through to the skills door
    unchanged — the USA pipeline, its own policy legs, its own journal
    rows. One ``@use-skill`` convention, two vocabularies behind it, the
    routing stated in exactly one place.
    """

    async def dispatch(
        name: str, args: Mapping[str, Any], /, *, session_id: uuid.UUID
    ) -> str:
        if name in work.tool_names:
            return await work.dispatch(name, args, session_id=session_id)
        return await skills(name, args, session_id=session_id)

    return dispatch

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
    lineages; this is the caller-facing summary of what the turn used. On
    a failed turn this carries the calls *attempted* before the failure
    (a dispatch refusal raises out of the turn), so the surface can name
    the skill that was in flight."""

    skill_outcomes: tuple[tuple[str, str], ...] = ()
    """``(skill, outcome)`` per dispatched call, in call order — the
    outcome is ``"completed"`` or ``"failed""
    (:func:`~paa.chat.loop.skill_call_outcome`, read off the rendered
    result the door returned). A call that failed *as a skill* (a refusal
    or invalid output rendered as a failed result) is visible here even
    on an otherwise-completed turn — the status surfaces render these so
    a failed tool call never hides behind a successful conversation."""

    session_name: str | None = None
    """The name this turn's completion gave the session (#62): set only when
    auto naming fired on *this* turn (the session's first completed turn,
    auto mode, no name yet) — a host renders it once as "session named …"
    rather than re-reading the fold to discover a name it never saw being set.
    ``None`` on every other turn, including a rename the host made itself."""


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
        work_tools: ChatWorkTools | None = None,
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
        # The work-tools door (issue #64, M3): ``None`` keeps the work half
        # of the catalogue away from chat — no workspace, no fs/shell/git
        # tools offered or dispatched. The door carries its own policy and
        # confirm; this service only routes names to it.
        self._work_tools = work_tools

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
        self,
        *,
        scope: str = "personal",
        mandate_ref: str | None = None,
        name: str | None = None,
    ) -> uuid.UUID:
        """Start a session: one lineage, one ``CHAT_SESSION_STARTED`` row.

        ``name`` (#62) is the operator's word for the lineage — when given,
        one ``CHAT_SESSION_NAMED`` row follows the STARTED row, source
        ``user``, so the fold's last-wins read sees it from birth and auto
        naming will never overwrite it. ``None`` (the default) starts the
        session unnamed and leaves naming to the configured mode.
        """
        session_id = uuid.uuid4()
        journal = ChatSessionJournal(self._ledger, session_id)
        await journal.session_started(
            scope=scope,
            mandate_ref=mandate_ref,
            model=self._settings.model,
            cross_session_episodic=self._settings.cross_session_episodic,
        )
        if name is not None:
            await self.rename_session(session_id, name, source=NAME_SOURCE_USER)
        log.info(
            "chat.session_started",
            session_id=str(session_id),
            scope=scope,
            model=self._settings.model,
        )
        return session_id

    async def rename_session(
        self,
        session_id: uuid.UUID,
        name: str,
        *,
        source: str = NAME_SOURCE_USER,
    ) -> ChatSessionRecord:
        """Set or rename a session's display name (#62) — one ledger row.

        The rename lands as a ``CHAT_SESSION_NAMED`` row on the session's
        own lineage (bounded, single line — :func:`bound_session_name`), so
        the fold's last-wins read makes the newest name the record's name
        with no second store to agree with. A name that bounds to nothing
        is a refusal (``PaaError``), not a nameless row; an unknown session
        id raises :class:`SessionNotFoundError` like every other door.
        """
        await self.require_session(session_id)
        bounded = bound_session_name(name)
        if not bounded:
            raise PaaError(
                "session name must not be empty",
                session_id=str(session_id),
            )
        journal = ChatSessionJournal(self._ledger, session_id)
        await journal.session_named(
            bounded, source=source, name_id=str(uuid.uuid4())
        )
        log.info(
            "chat.session_named",
            session_id=str(session_id),
            source=source,
        )
        record = await session_record(self._ledger, session_id)
        assert record is not None  # require_session proved the lineage
        return record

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

    async def require_session(self, session_id: uuid.UUID) -> None:
        """Prove a session's lineage exists — one indexed read (#107).

        The existence question the turn path asks ("a send to an unknown
        session fails") does not need the fold's answer, and re-folding the
        whole lineage per turn made cumulative send cost quadratic as a
        session grew: turn *t* read ~ 1+6(t-1) ledger rows to decide
        "yes, it exists". :meth:`LedgerStore.latest_event` answers the
        *same* question — is the lineage non-empty — from the same table
        under the same predicate (``correlation_id = ?``), backed by
        ``idx_ledger_correlation_seq``: one row instead of O(session
        events), and it cannot disagree with the fold's input because it
        reads the ledger the fold would read. Callers that want the record
        itself still take :meth:`resume_session` — the fold is the price
        of the record, paid by the consumers that use it.
        """
        latest = await self._ledger.latest_event(session_id)
        if latest is None:
            raise SessionNotFoundError(
                f"no chat session lineage for {session_id}",
                session_id=str(session_id),
            )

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
        on_status: StatusSink | None = None,
    ) -> TurnResult:
        """Send one user message and drive one turn to a terminal outcome.

        ``on_delta`` receives reply chunks as they stream (echo chunks the
        finished reply; a provider with a native stream would feed real
        tokens). ``on_status`` receives the turn's live phase events (issue
        #57 — retrieving, consulting, thinking, tool call, writing memory,
        retrying), fired from the same code points as the ledger rows that
        attest those steps; it is transport-only, writes nothing to the
        ledger, and ``None`` keeps a turn exactly what it always was.
        Cancelling the caller's task mid-stream records
        ``CHAT_TURN_CANCELLED`` and re-raises :class:`asyncio.CancelledError`
        — the caller keeps the deltas it already collected.
        """
        if not text.strip():
            raise PaaError("chat message must not be empty", session_id=str(session_id))
        # The existence probe, not the fold (#107): the record this used to
        # fold was discarded — send() only needed "the lineage exists" —
        # and the fold made every turn pay O(session events) for it.
        await self.require_session(session_id)

        turn_id = str(uuid.uuid4())
        journal = ChatSessionJournal(self._ledger, session_id)
        # The extension surface's per-turn grants (C8.4): the catalogue is
        # snapshotted here, before the turn runs, so a skill installed
        # mid-turn by another surface cannot change what this turn's
        # model was told exists — and the dispatcher is the surface's
        # own policy/sandbox/journal door, never a raw registry handle.
        # The work-tools door (issue #64, M3) rides the same snapshot
        # rule: its catalogue lines join the prompt's one capabilities
        # section, and its names route to the coder gate order before
        # the skills door sees them.
        skill_dispatcher: SkillDispatcher | None = None
        capability_lines: tuple[str, ...] = ()
        if self._extensions is not None:
            skill_dispatcher = self._extensions.dispatch_skill_text
            from paa.chat.extensions import render_capability_lines

            capability_lines = tuple(
                render_capability_lines(await self._extensions.capability_catalogue())
            )
        if self._work_tools is not None:
            work = self._work_tools
            capability_lines = (*capability_lines, *work.capability_lines())
            if skill_dispatcher is None:
                skill_dispatcher = work.dispatch
            else:
                skill_dispatcher = _routed_dispatcher(work, skill_dispatcher)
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
            status_sink=on_status,
        )
        task = PipelineTask(
            correlation_id=session_id,
            session_id=session_id,
            goal=text,
            params={"turn_id": turn_id, "on_delta": on_delta, "on_status": on_status},
        )
        result = await ChatLoop(journal).run(task, facade)
        turn_result = self._turn_result(turn_id, result)
        if result.status is PipelineStatus.COMPLETED:
            # Auto naming (#62): post-turn, degrade-only — the turn's
            # outcome is already ledgered, so naming may never cost it.
            name = await self._auto_name(session_id, text)
            if name is not None:
                turn_result = replace(turn_result, session_name=name)
        return turn_result

    # -- introspection ----------------------------------------------------------

    @property
    def settings(self) -> ChatSettings:
        return self._settings

    @property
    def work_tools(self) -> ChatWorkTools | None:
        """The workspace-bound coder door, when the host bound one (M3).

        Read-only introspection; the door itself is the mutable handle
        (its ``bind_confirm`` is the surface's late-binding point). The
        service routes dispatch to it by name inside :meth:`send` — this
        property is how a surface finds the door to bind a prompt to.
        """
        return self._work_tools

    async def session_record(self, session_id: uuid.UUID) -> ChatSessionRecord | None:
        return await session_record(self._ledger, session_id)

    async def _auto_name(self, session_id: uuid.UUID, first_message: str) -> str | None:
        """Auto mode's naming hook (#62): name an unnamed session, once.

        Runs only when the setting says ``auto`` *and* the lineage carries
        no ``CHAT_SESSION_NAMED`` row — which is the whole override story:
        an operator-set name (at creation or any later rename) suppresses
        the model's title permanently, because the probe reads the lineage
        the fold reads, so the two cannot disagree. The one-bounded-column
        probe (:meth:`LedgerStore.read_correlation_event_types`) costs a
        single indexed query, not a fold per turn.

        The name itself: the model seam when a real provider backs it (the
        echo seam cannot title — see :mod:`paa.chat.naming`); the
        deterministic first-message fallback otherwise, and on any model
        failure. The whole hook is wrapped: a failure here costs the *name*
        (``None``, one warning row), never the turn — the COMPLETED row is
        already on the ledger.
        """
        if self._settings.session_naming != "auto":
            return None
        try:
            kinds = await self._ledger.read_correlation_event_types(session_id)
            if EventType.CHAT_SESSION_NAMED in kinds:
                return None
            name: str | None = None
            if self._settings.model != "echo":
                name = await model_session_name(self._model, first_message)
            if name is None:
                name = fallback_session_name(first_message)
            await self.rename_session(session_id, name, source=NAME_SOURCE_MODEL)
            return name
        except Exception as exc:
            log.warning(
                "chat.auto_name_failed",
                session_id=str(session_id),
                error=redact(str(exc)),
            )
            return None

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
            skill_outcomes=tuple(
                pair
                for pair in metrics.get("skill_outcomes", ())
                if isinstance(pair, tuple) and len(pair) == 2
            ),
        )
