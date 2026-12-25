"""Composition for the chat surfaces — one wiring, two front-ends.

:class:`ChatWiring` is everything a chat surface needs, held as one immutable
value: a :class:`~paa.chat.service.ChatService` built on the runtime's
substrate with the model seam already wrapped in
:class:`~paa.tui.chat.resilience.ResilientChatModel` (retry + breaker live
*inside* the seam, so a retry never writes a second ledger row). Both
front-ends — the Textual app (:mod:`paa.tui.chat.app`) and the plain loop
(:mod:`paa.tui.chat.plain`) — drive the same wiring, so a turn's ledger
footprint cannot tell which surface sent it. The service is constructed here,
with the resilience wrapper already on the seam, so callers can never wire a
chat service without the breaker.

The read-only substrate views (:meth:`ChatWiring.memory_snapshot`, and the
ledger/db fields) are what the dashboards read; writes go through the service
only, on either surface.

This module imports no Textual: ``paa chat --plain`` runs with the ``[tui]``
extra not installed (see the package docstring for the rule).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog

from paa.chat.loop import build_chat_model
from paa.chat.service import ChatService
from paa.config import (
    ChatSettings,
    ContextSettings,
    resolve_chat_model,
)
from paa.core.errors import PaaError
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import FactRepository
from paa.models.base import redact
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.database import to_iso
from paa.tui.chat.resilience import (
    DEFAULT_ATTEMPTS,
    DEFAULT_BACKOFF,
    ResilientChatModel,
)

if TYPE_CHECKING:
    from paa.chat.extensions import ChatExtensionSurface
    from paa.chat.work_tools import ChatWorkTools
    from paa.memory.facts import Fact
    from paa.runtime import Runtime
    from paa.sandbox.base import Sandbox
    from paa.storage.coldlake.signals import SignalRepository

__all__ = ["ChatWiring"]

log = structlog.get_logger(__name__)


def _work_tools_door(
    runtime: Runtime, workspace: Path | None, work_mode: str | None
) -> ChatWorkTools | None:
    """The M3 door, built only when the host bound a workspace (opt-in).

    Lazy imports: the door and the coder policy are workspace-shaped
    machinery, and a plain chat boot (the default) must not pay for them.
    ``work_mode`` is the coder policy's own mode for this door — parsed
    here so a typo is a named refusal at the wiring boundary, not a bare
    ValueError inside a boot. The blob store degrades exactly as the
    coder CLI's own build does: a misconfigured cold lake costs the
    journal its size-offload leg, not the door.
    """
    if workspace is None:
        return None
    from paa.chat.work_tools import ChatWorkTools
    from paa.coder.permissions import PermissionMode as CoderPermissionMode
    from paa.coder.permissions import ToolPermissionPolicy
    from paa.coder.workspace import Workspace

    if work_mode is None:
        mode = CoderPermissionMode.ASK
    else:
        try:
            mode = CoderPermissionMode(work_mode.lower())
        except ValueError:
            raise PaaError(
                f"unknown work mode {work_mode!r} — expected one of "
                f"{', '.join(m.value for m in CoderPermissionMode)}"
            ) from None
    blob_store = None
    try:
        from paa.storage.coldlake import get_blob_store

        blob_store = get_blob_store(runtime.settings.storage)
    except PaaError:
        blob_store = None
    return ChatWorkTools(
        runtime.ledger,
        Workspace(root=workspace),
        policy=ToolPermissionPolicy(mode=mode),
        sandbox=runtime.sandbox,
        blob_store=blob_store,
    )


@dataclass(frozen=True, slots=True)
class ChatWiring:
    """Everything the chat surface needs, held as one immutable wiring.

    Built by :meth:`from_runtime` (the CLI path) or :meth:`from_parts` (tests,
    and the app's own model switches).
    """

    service: ChatService
    ledger: LedgerStore
    db: RelationalBackend
    settings: ChatSettings
    creator: MemoryCreator
    signals: SignalRepository | None
    home: Path | None
    permission_mode: PermissionMode
    resilient: ResilientChatModel
    #: The runtime's sandbox, carried for the surfaces that execute code:
    #: the Loop Console's installs ride the five-gate installer, whose
    #: smoke gate stages and runs the entrypoint under containment
    #: (C8.5). ``None`` degrades exactly as a runtime without a sandbox
    #: does — nothing here builds one behind the wiring's back.
    sandbox: Sandbox | None = None
    #: The extension surface the service's turns dispatch through (C8.4).
    #: ``None`` is the no-catalogue degrade — see :func:`_extension_surface`.
    extensions: ChatExtensionSurface | None = None
    #: The workspace-bound coder door (issue #64, M3): the fs/shell/git
    #: catalogues behind the coder gate order, offered only when the host
    #: opted in with a workspace. ``None`` is the no-workspace default —
    #: chat without a jailed tree offers no mutating tool at all.
    work_tools: ChatWorkTools | None = None
    #: The context settings the service was built with (the runtime's turn
    #: token ceiling). Carried on the wiring itself so :meth:`with_model` —
    #: a ``/model`` switch — can rebuild the service without silently
    #: swapping the ceiling to the process-wide settings: the switch changes
    #: the model, nothing else.
    context_settings: ContextSettings | None = None
    #: Where the current model choice came from — the resolution source
    #: (``paa.config.resolve_chat_model``) or ``"in-session"`` after a
    #: ``/model`` switch. ``None`` (the from_parts default) means "not
    #: tracked": the surfaces omit the attribution rather than invent one.
    model_source: str | None = None

    @classmethod
    def from_runtime(
        cls,
        runtime: Runtime,
        *,
        settings: ChatSettings | None = None,
        workspace: Path | None = None,
        work_mode: str | None = None,
        attempts: int = DEFAULT_ATTEMPTS,
        backoff: tuple[float, ...] = DEFAULT_BACKOFF,
        model_source: str | None = None,
    ) -> ChatWiring:
        """Wire the chat surface off a built runtime (the CLI path).

        The cold-lake signal repository is built the way
        :meth:`paa.chat.service.ChatService.from_runtime` builds its own —
        through the blob-store factory, degrading to ``None`` — so the UI and
        the service agree on whether episodic recall exists.

        ``workspace`` is the M3 opt-in: a path bound as the jailed tree for
        the coder work catalogue (fs/shell/git). ``None`` (the default)
        keeps chat exactly what it was — no work tools offered or
        dispatched. ``work_mode`` names the coder policy's own mode for
        that door (``ask`` | ``accept_edits`` | ``plan``); the runtime-wide
        policy mode stays untouched, governing the skills door.
        """
        signals = _build_signals(runtime)
        resolved = settings if settings is not None else runtime.settings.chat
        if model_source is None:
            # Issue #56: derive the attribution the caller did not state. A
            # CLI path passes its resolver's source explicitly; a bare
            # from_runtime call resolves honestly from the runtime's own
            # two slots (chat settings + the models layer).
            effective_model, model_source = resolve_chat_model(
                None, resolved, runtime.settings.models
            )
            if effective_model != resolved.model:
                # Attribution and the actual model must describe the same
                # choice. This path is used by non-CLI hosts that build
                # directly from a Runtime rather than passing CLI resolution.
                resolved = resolved.model_copy(update={"model": effective_model})
        creator = runtime.memory_creator
        if creator is None:
            raise PaaError("chat requires a MemoryCreator; build the runtime with one")
        resilient = ResilientChatModel(
            build_chat_model(resolved), attempts=attempts, backoff=backoff
        )
        extensions = _extension_surface(runtime)
        work_tools = _work_tools_door(runtime, workspace, work_mode)
        service = ChatService(
            ledger=runtime.ledger,
            db=runtime.db,
            creator=creator,
            settings=resolved,
            permission_mode=runtime.settings.policy.mode,
            context_settings=runtime.settings.context,
            model=resilient,
            signals=signals,
            extensions=extensions,
            work_tools=work_tools,
        )
        return cls(
            service=service,
            ledger=runtime.ledger,
            db=runtime.db,
            settings=resolved,
            creator=creator,
            signals=signals,
            home=runtime.settings.home,
            permission_mode=runtime.settings.policy.mode,
            resilient=resilient,
            sandbox=runtime.sandbox,
            extensions=extensions,
            work_tools=work_tools,
            context_settings=runtime.settings.context,
            model_source=model_source,
        )

    @classmethod
    def from_parts(
        cls,
        *,
        ledger: LedgerStore,
        db: RelationalBackend,
        creator: MemoryCreator,
        settings: ChatSettings,
        signals: SignalRepository | None = None,
        home: Path | None = None,
        permission_mode: PermissionMode = PermissionMode.ASK,
        model: Any | None = None,
        attempts: int = DEFAULT_ATTEMPTS,
        backoff: tuple[float, ...] = DEFAULT_BACKOFF,
        sandbox: Sandbox | None = None,
        extensions: ChatExtensionSurface | None = None,
        work_tools: ChatWorkTools | None = None,
        context_settings: ContextSettings | None = None,
        model_source: str | None = None,
    ) -> ChatWiring:
        """Wire from explicit pieces (tests, or a hand-assembled host).

        ``context_settings`` is optional and backward compatible: ``None``
        (the default) keeps the service's own fallback to the global
        settings, so existing callers see no change. ``work_tools`` is the
        M3 door: ``None`` (the default) keeps the no-workspace posture.
        """
        inner = model if model is not None else build_chat_model(settings)
        resilient = ResilientChatModel(inner, attempts=attempts, backoff=backoff)
        service = ChatService(
            ledger=ledger,
            db=db,
            creator=creator,
            settings=settings,
            permission_mode=permission_mode,
            context_settings=context_settings,
            model=resilient,
            signals=signals,
            extensions=extensions,
            work_tools=work_tools,
        )
        return cls(
            service=service,
            ledger=ledger,
            db=db,
            settings=settings,
            creator=creator,
            signals=signals,
            home=home,
            permission_mode=permission_mode,
            resilient=resilient,
            sandbox=sandbox,
            extensions=extensions,
            work_tools=work_tools,
            context_settings=context_settings,
            model_source=model_source,
        )

    def with_model(self, name: str) -> ChatWiring:
        """The same substrate, a new model seam (``/model``)."""
        resolved = self.settings.model_copy(update={"model": name})
        resilient = ResilientChatModel(
            build_chat_model(resolved),
            attempts=self.resilient.attempts,
            backoff=self.resilient.backoff,
        )
        service = ChatService(
            ledger=self.ledger,
            db=self.db,
            creator=self.creator,
            settings=resolved,
            permission_mode=self.permission_mode,
            context_settings=self.context_settings,
            model=resilient,
            signals=self.signals,
            extensions=self.extensions,
            work_tools=self.work_tools,
        )
        return ChatWiring(
            service=service,
            ledger=self.ledger,
            db=self.db,
            settings=resolved,
            creator=self.creator,
            signals=self.signals,
            home=self.home,
            permission_mode=self.permission_mode,
            resilient=resilient,
            sandbox=self.sandbox,
            extensions=self.extensions,
            work_tools=self.work_tools,
            # The switch changes the model, nothing else — the wiring's own
            # ceiling must ride along, or the *second* ``/model`` would read
            # ``None`` here and hand the new service the process-wide
            # settings instead of the runtime's.
            context_settings=self.context_settings,
            # The switch's provenance: an operator's in-session choice, not
            # any boot-time slot — ``/model`` says so when it reports.
            model_source="in-session",
        )

    def with_naming(self, mode: str) -> ChatWiring:
        """The same substrate, a new naming mode (``/naming``, #62).

        The ``/model`` switch's shape with one difference: the model seam
        does not move, so the resilient wrapper — breaker state included —
        is handed to the rebuilt service as-is. A naming switch must not
        reset the breaker a model's failures earned, and must not rebuild
        a provider a ``/model`` choice just resolved.

        ``model_copy(update=...)`` skips pydantic validation, so the mode
        is checked here — the switch refuses anything the setting itself
        would refuse, rather than growing a settings object no constructor
        would accept.
        """
        if mode not in ("manual", "auto"):
            raise ValueError(f"unknown naming mode {mode!r} — manual or auto")
        resolved = self.settings.model_copy(update={"session_naming": mode})
        service = ChatService(
            ledger=self.ledger,
            db=self.db,
            creator=self.creator,
            settings=resolved,
            permission_mode=self.permission_mode,
            context_settings=self.context_settings,
            model=self.resilient,
            signals=self.signals,
            extensions=self.extensions,
        )
        return ChatWiring(
            service=service,
            ledger=self.ledger,
            db=self.db,
            settings=resolved,
            creator=self.creator,
            signals=self.signals,
            home=self.home,
            permission_mode=self.permission_mode,
            resilient=self.resilient,
            sandbox=self.sandbox,
            extensions=self.extensions,
            context_settings=self.context_settings,
            model_source=self.model_source,
        )

    # -- read-only substrate views --------------------------------------------

    async def memory_snapshot(self) -> tuple[str, str, str, list[Fact]]:
        """KPI strip, funnel, curator line, and the fact list — real numbers only.

        Both memory dashboards render from this one query set: the TUI screen
        and the plain ``/memory`` print the same numbers, computed the same
        way, so the two surfaces cannot disagree about what memory holds.
        """
        repo = FactRepository(self.db)
        total = await repo.count_facts()
        tier_rows = await self.db.fetch_all(
            "SELECT tier, COUNT(*) AS n FROM hot_serving_active_facts "
            "WHERE superseded_by IS NULL GROUP BY tier"
        )
        tiers = {str(row["tier"]): int(row["n"]) for row in tier_rows}
        hot = tiers.get("T0", 0) + tiers.get("T1", 0)
        cold = total - hot
        midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        signals_today = int(
            await self.db.fetch_value(
                "SELECT COUNT(*) FROM cold_lake_signals WHERE received_at >= ?",
                (to_iso(midnight),),
            )
            or 0
        )
        open_conflicts = int(
            await self.db.fetch_value(
                "SELECT COUNT(*) FROM hot_serving_unresolved_buffer "
                "WHERE resolved_at IS NULL"
            )
            or 0
        )
        tier_text = " ".join(f"{tier}:{count}" for tier, count in sorted(tiers.items()))
        kpis = (
            f"facts {total} · hot {hot} / cold {cold} (tiers: {tier_text or '—'}) · "
            f"signals today {signals_today} · quarantine {open_conflicts}"
        )
        funnel = (
            f"funnel — signals today {signals_today} → facts {total} → hot {hot} · "
            f"quarantine (open contradictions) {open_conflicts}"
        )
        dry_run = True
        try:
            from paa.config import get_settings

            dry_run = get_settings().tier.dry_run
        except Exception as exc:
            # Degrade-never-raise: the curator line still renders, it just
            # reports the default rather than the deployment's own flag.
            # ``redact`` like the twin degrade in ``_build_signals``: a
            # settings failure can quote the env values it choked on, and
            # this lands in PAA_HOME/logs/runtime.log.
            log.warning(
                "chat_tui.tier_settings_unavailable", error=redact(str(exc))
            )
        curator = (
            "curator: not running inside chat (decay/consolidation are the nightly "
            f"curator's phases) · tier sweeper dry_run={dry_run}"
        )
        facts = await repo.query_facts(limit=200)
        return kpis, funnel, curator, facts


def _build_signals(runtime: Runtime) -> SignalRepository | None:
    """The cold-lake signal repo, degrade-never-raise (the service's own rule)."""
    try:
        from paa.storage.coldlake import get_blob_store
        from paa.storage.coldlake.signals import SignalRepository

        return SignalRepository(runtime.db, get_blob_store(runtime.settings.storage))
    except Exception as exc:
        # ``redact`` like the service's own degrade (chat/service.py): a
        # blob-store failure can carry credentials or endpoints (S3 URLs,
        # keys) in its text, and this lands in PAA_HOME/logs/runtime.log.
        log.warning("chat_tui.signal_repo_unavailable", error=redact(str(exc)))
        return None


def _extension_surface(runtime: Runtime) -> ChatExtensionSurface | None:
    """The extension surface the chat surfaces carry (C8.4), degrade-never-raise.

    The same surface ``paa acp`` serves over the same live runtime — the
    installed skills and MCP-tool rows, policy-filtered, dispatchable
    through the ``@use-skill`` convention — so a capability installed or
    activated through this app's own Loop Console is dispatchable in the
    chat that installed it, not only on the ACP door. The chat front is a
    *consumer* of installed capabilities, not an installer. Its
    ``allow_unverified=False`` setting configures the extension surface's
    PackageInstaller if that install API is used; it is not a second signature
    check in the dispatch path. Turn dispatch separately checks active registry
    membership and the current permission grants before invoking an adapter.
    The Loop Console is the install door and carries explicit, per-install
    typed consent for unverified packages. A substrate without the extension
    stack degrades to ``None``: the turn stays exactly what it always was.
    """
    try:
        from paa.chat.extensions import ChatExtensionSurface
        from paa.validation.ast_scanner import AstSecurityScanner

        return ChatExtensionSurface(
            ledger=runtime.ledger,
            db=runtime.db,
            home=runtime.settings.home,
            sandbox=runtime.sandbox,
            scanner=AstSecurityScanner(),
            permission_mode=runtime.settings.policy.mode,
            allow_unverified=False,
            always_gate_risk_profile=runtime.settings.policy.always_gate_risk_profile,
            # The built-in read-only catalogue (issue #64, M2): the runtime's
            # own ChatSettings flag is the operator's word, threaded here so
            # the TUI's chat turns see the same built-ins every other
            # surface over the same runtime offers.
            runtime=runtime,
            tools_enabled=runtime.settings.chat.tools_enabled,
        )
    except Exception as exc:
        log.warning("chat_tui.extension_surface_unavailable", error=str(exc))
        return None
