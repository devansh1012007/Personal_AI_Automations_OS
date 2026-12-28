"""``paa chat`` — the ChatApp: turn driving and the command surface.

The app owns four things and nothing else:

1. **Composition** — the :class:`~paa.tui.chat.wiring.ChatWiring` it is
   handed (built in :mod:`paa.tui.chat.wiring`, the textual-free module the
   plain loop shares, re-exported here for callers): a
   :class:`~paa.chat.service.ChatService` built from the runtime's substrate,
   with the model seam wrapped in
   :class:`~paa.tui.chat.resilience.ResilientChatModel` (retry + breaker live
   *inside* the seam, so a retry never writes a second ledger row).
2. **Turn driving** — one streaming task at a time; deltas are sanitized
   incrementally by a per-turn :class:`~paa.tui.chat.render.TerminalSanitizer`
   in the sink and throttle through a ~30 ms flush that appends only the
   *new* clean suffix to the live block (issue #125 — per-flush work is
   O(delta), never O(accumulated reply)); Esc cancels the task, which is
   exactly how ``CHAT_TURN_CANCELLED`` gets written (the service records
   it on cancellation, shielded — the UI only has to *cancel*).
3. **The command surface** — Ctrl+P palette over all actions and the slash
   set; every command is wired to something real, and the ones the service
   cannot support yet say so honestly instead of pretending.
4. **Observability** — a :class:`~paa.tui.chat.journal.Journal` (rotated file
   under ``PAA_HOME/logs/chat.log`` plus the F12 ring) and inline microcopy
   from :mod:`paa.tui.chat.errors`; raw tracebacks never reach the screen.

Accessibility notes, stated honestly: complete keyboard operability and two
registered themes (default + high contrast, F2) are implemented here. Textual
has no screen-reader bridge in this version; the closest affordances — a
completion notification on turn *completion* (never per token) and a
text-first render (every state names itself in words and glyphs) — are what
the app actually provides.

The read-only screens (ledger, memory, policy) read the substrate the app
itself built — ``wiring.ledger``, ``wiring.db`` — the same data
:class:`~paa.chat.service.ChatService` writes. Writes go through the service
only; no screen mutates memory or the ledger.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import isawaitable
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, cast

import structlog
from textual.app import App
from textual.binding import Binding, BindingType
from textual.command import DiscoveryHit, Hit, Hits, Provider
from textual.screen import ModalScreen, Screen
from textual.timer import Timer

from paa import __version__
from paa.chat.context_bundle import build_context_bundle
from paa.chat.loop import build_chat_model
from paa.chat.service import ChatService, TurnResult
from paa.chat.session import (
    CHAT_CHANNEL,
    NAME_SOURCE_MODEL,
    NAME_SOURCE_USER,
    SessionNotFoundError,
    bound_session_name,
)
from paa.chat.status import StatusSink, format_phase
from paa.config import ChatSettings
from paa.core.errors import PaaError
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.memory.facts import Fact, FactRepository
from paa.models.registry import UnknownProviderError
from paa.pipelines.base import PipelineStatus
from paa.tui.chat.console import ConsoleService
from paa.tui.chat.errors import (
    ECHO_NOTICE,
    NEW_DURING_SETUP_NOTE,
    SESSION_STARTING_NOTE,
    ErrorKind,
    classify,
    microcopy,
)
from paa.tui.chat.journal import Journal, journal_for_home
from paa.tui.chat.render import TerminalSanitizer, tools_note, truncate_cells
from paa.tui.chat.screens import (
    ChatScreen,
    ConsoleScreen,
    ContextModal,
    DoctorModal,
    FactDetailModal,
    LedgerScreen,
    LogDrawer,
    MemoryScreen,
    PolicyScreen,
    SessionsScreen,
)
from paa.tui.chat.theme import (
    CHAT_THEME_NAME,
    HC_THEME_NAME,
    chat_theme,
    chat_theme_hc,
)
from paa.tui.chat.widgets import (
    ROLE_ASSISTANT,
    ROLE_USER,
    MemoryRail,
    RailFact,
)
from paa.tui.chat.wiring import ChatWiring
from paa.tui.theme import (
    BUILTIN_THEME_NAMES,
    DEFAULT_THEME,
    HIGH_CONTRAST_THEME,
    Theme,
    ThemeError,
    resolve_theme,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

__all__ = ["SLASH_COMMANDS", "ChatApp", "ChatWiring"]

log = structlog.get_logger(__name__)

#: Streaming flush cadence: ~30 ms per the spec's throttle budget.
_STREAM_FLUSH_SECONDS: Final[float] = 0.03

#: Facts shown in the memory rail per turn (bounded rail, honest list).
_RAIL_FACT_LIMIT: Final[int] = 12

#: Transcript window loaded on resume (newest). The whole lineage stays in
#: the ledger and the cold lake; the screen loads a bounded recent window so
#: a 10k-turn resume does not have to materialise all of it to be usable.
_RESUME_WINDOW: Final[int] = 500



def _markdown_code_fence(text: str) -> str:
    """Return a code fence longer than every backtick run in untrusted text."""
    longest = 0
    current = 0
    for char in text:
        if char == "`":
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return "`" * max(3, longest + 1)

#: The slash set — each entry is wired in :meth:`ChatApp._dispatch_slash`.

@dataclass(frozen=True)
class _CommandSpec:
    """One command row — the single source for both chat surfaces.

    ``name``/``help_text`` build the public slash set and the /help
    listing; ``display`` is the palette's first column; ``slash`` is the
    dispatcher's ``(chat, argument)`` handler (async handlers return a
    coroutine, sync ones return ``None``); ``palette`` builds the
    palette's callable — argument-less by design, because the palette
    cannot type one.
    """

    name: str
    help_text: str
    display: str
    slash: Callable[[ChatApp, str], Any]
    palette: Callable[[ChatApp], Callable[[], Any]]


def _palette_model(chat: ChatApp) -> Callable[[], Any]:
    """Ctrl+P's /model: the bare form (nothing to mis-type) with the prompt
    focused, so the operator types ``/model <name>`` right there."""

    def run() -> None:
        chat.run_worker(chat.model_command(""), exclusive=True)
        chat.back_to_chat()

    return run


def _theme_entry_action(chat: ChatApp, name: str) -> Callable[[], Any]:
    """One palette theme-picker entry: switch the palette, then hand the
    prompt back (the palette closes on its own; the pop is the same
    recovery ``_palette_model`` performs)."""

    def run() -> None:
        chat.theme_command(name)
        chat.back_to_chat()

    return run


def _palette_theme(chat: ChatApp) -> Callable[[], Any]:
    """Ctrl+P's /theme: the bare form with the prompt focused, so the
    operator types ``/theme <name>`` right there (the picker entries in
    :func:`_palette_actions` are the same switch without the typing)."""

    def run() -> None:
        chat.theme_command("")
        chat.back_to_chat()

    return run


#: The command table (issue #124) — one row per slash command; the palette
#: and the slash set are both derived from it, so the two surfaces cannot
#: drift apart again. The palette used to miss ``/model``, ``/help`` and
#: ``/fork`` while its docstring claimed "the palette's whole surface".
_COMMANDS: Final[tuple[_CommandSpec, ...]] = (
    _CommandSpec(
        name="/new",
        help_text="start a fresh session (optionally: /new <name>)",
        display="new session",
        slash=lambda chat, argument: chat.new_session(argument or None),
        palette=lambda chat: lambda: chat.run_worker(
            chat.new_session(), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/rename",
        help_text="show, set, or change this session's name",
        display="rename — set the session's name",
        slash=lambda chat, argument: chat.rename_command(argument),
        palette=lambda chat: lambda: chat.run_worker(
            chat.rename_command(""), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/sessions",
        help_text="list sessions — switch, resume, archive",
        display="sessions — list, switch, archive",
        slash=lambda chat, argument: chat.action_show_sessions(),
        palette=lambda chat: chat.action_show_sessions,
    ),
    _CommandSpec(
        name="/memory",
        help_text="memory dashboard (Ctrl+M)",
        display="memory dashboard",
        slash=lambda chat, argument: chat.action_show_memory(),
        palette=lambda chat: chat.action_show_memory,
    ),
    _CommandSpec(
        name="/ledger",
        help_text="this session's event chain (Ctrl+L)",
        display="ledger — this session's event chain",
        slash=lambda chat, argument: chat.action_show_ledger(),
        palette=lambda chat: chat.action_show_ledger,
    ),
    _CommandSpec(
        name="/policy",
        help_text="grants and the denial log (Ctrl+K)",
        display="policy — grants and denials",
        slash=lambda chat, argument: chat.action_show_policy(),
        palette=lambda chat: chat.action_show_policy,
    ),
    _CommandSpec(
        name="/console",
        help_text="the Loop Console — registry, install, fork, conformance (Ctrl+B)",
        display="loops console — registry, install, fork, conformance",
        slash=lambda chat, argument: chat.action_show_console(),
        palette=lambda chat: chat.action_show_console,
    ),
    _CommandSpec(
        name="/context",
        help_text="the assembled context packet, verbatim",
        display="context packet — verbatim",
        slash=lambda chat, argument: chat.show_context(),
        palette=lambda chat: lambda: chat.run_worker(
            chat.show_context(), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/compact",
        help_text="toggle compact density",
        display="toggle compact density",
        slash=lambda chat, argument: chat.toggle_compact(),
        palette=lambda chat: chat.toggle_compact,
    ),
    _CommandSpec(
        name="/fork",
        help_text="branch a session from a turn (not yet in this build)",
        display="fork — not yet in this build",
        slash=lambda chat, argument: chat.fork_notice(),
        palette=lambda chat: chat.fork_notice,
    ),
    _CommandSpec(
        name="/export",
        help_text="write the transcript to a markdown file",
        display="export transcript",
        slash=lambda chat, argument: chat.export_transcript(argument or None),
        palette=lambda chat: lambda: chat.run_worker(
            chat.export_transcript(None), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/model",
        help_text="show or set the model; save persists it (opt-in)",
        display="model — show, or set via /model <name>",
        slash=lambda chat, argument: chat.model_command(argument),
        palette=_palette_model,
    ),
    _CommandSpec(
        name="/naming",
        help_text="show or set session naming: manual or auto (#62)",
        display="naming — manual or auto session names",
        slash=lambda chat, argument: chat.naming_command(argument),
        palette=lambda chat: lambda: chat.run_worker(
            chat.naming_command(""), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/theme",
        help_text="show, set, or save the palette; save persists it (opt-in)",
        display="theme — show, set, or save the palette",
        slash=lambda chat, argument: chat.theme_command(argument),
        palette=_palette_theme,
    ),
    _CommandSpec(
        name="/doctor",
        help_text="chat-surface checks",
        display="doctor — surface checks",
        slash=lambda chat, argument: chat.show_doctor(),
        palette=lambda chat: lambda: chat.run_worker(
            chat.show_doctor(), exclusive=True
        ),
    ),
    _CommandSpec(
        name="/help",
        help_text="list the slash commands (start with // to send a literal /)",
        display="help — list the slash commands",
        slash=lambda chat, argument: chat.show_help(),
        palette=lambda chat: chat.show_help,
    ),
    _CommandSpec(
        name="/quit",
        help_text="leave paa chat",
        display="quit",
        slash=lambda chat, argument: chat.action_quit(),
        palette=lambda chat: chat.action_quit,
    ),
)

#: The slash set — the table's (name, help) pairs; each entry is wired
#: through :meth:`ChatApp._dispatch_slash`.
SLASH_COMMANDS: Final[dict[str, str]] = {
    spec.name: spec.help_text for spec in _COMMANDS
}

_COMMANDS_BY_NAME: Final[dict[str, _CommandSpec]] = {
    spec.name: spec for spec in _COMMANDS
}


def _context_query(
    turns: Sequence[Mapping[str, str]], turn_id: str | None
) -> str | None:
    """The message ``/context``'s reconstructed packet is scored by.

    The user row whose ``turn_id`` matches the ledger's last result's turn
    — not the newest user row. A turn that wrote its user signal and then
    failed or was cancelled leaves a newer user row than the turn the
    result describes, and pairing that row's message with that turn's
    recalled facts would score the wrong question against them. Rows that
    carry no turn id (written before it was stamped) or a turn whose user
    row never landed fall back to the newest user row — the pre-#142
    approximation. No user rows at all: no query, the skeleton packet is
    un-scored.
    """
    if turn_id is not None:
        matched = next(
            (
                turn["text"]
                for turn in reversed(turns)
                if turn.get("role") == "user" and turn.get("turn_id") == turn_id
            ),
            None,
        )
        if matched is not None:
            return matched
    return next(
        (turn["text"] for turn in reversed(turns) if turn.get("role") == "user"),
        None,
    )


# ---------------------------------------------------------------------------
# The command palette
# ---------------------------------------------------------------------------


def _palette_actions(chat: ChatApp) -> list[tuple[str, str, Callable[[], Any]]]:
    """(display, help, callable) triples — the palette's whole surface.

    Every slash command in the table, one picker entry per builtin theme
    (issue #61 — the entry's help column spells ``/theme`` so the palette's
    slash surface stays exactly :data:`SLASH_COMMANDS`), and the two
    function keys; because the slash surface derives from
    :data:`_COMMANDS`, the two surfaces cannot drift apart (issue #124).
    The palette invokes entries through ``call_later``, which awaits
    coroutine callables, so ``/quit`` may be the app's async ``action_quit``
    directly. The turn-driving entries stay synchronous closures and hand
    their async work to :meth:`run_worker` from inside.
    """
    triples = [(spec.display, spec.name, spec.palette(chat)) for spec in _COMMANDS]
    triples.extend(
        (f"theme: {name}", "/theme", _theme_entry_action(chat, name))
        for name in BUILTIN_THEME_NAMES
    )
    triples.append(("toggle high-contrast theme", "F2", chat.action_toggle_theme))
    triples.append(("log drawer", "F12", chat.show_log_drawer))
    return triples


class ChatCommandProvider(Provider):
    """Ctrl+P — fuzzy palette over every chat action (the slash set + screens)."""

    async def discover(self) -> Hits:
        for display, help_text, action in _palette_actions(_as_chat(self.app)):
            yield DiscoveryHit(display, action, help=help_text)

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for display, help_text, action in _palette_actions(_as_chat(self.app)):
            score = matcher.match(display)
            if score > 0:
                yield Hit(score, matcher.highlight(display), action, help=help_text)


def _as_chat(app: App[Any]) -> ChatApp:
    """The app, narrowed to :class:`ChatApp` (the only host of this provider).

    Textual's :class:`~textual.command.Provider` hands its children an
    ``App[object]`` (command providers are app-agnostic), while :class:`ChatApp`
    is an ``App[None]``; the parameter is the app-agnostic shape and the body
    is the one place the narrowing is asserted.
    """
    return cast("ChatApp", app)


# ---------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------


class ChatApp(App[None]):
    """``paa chat`` — one header bar, the stream, the memory rail, the prompt."""

    CSS = """
    #chat-header { dock: top; }
    #chat-body { height: 1fr; }
    #msg-stream { width: 1fr; }
    #rail { width: 36; }
    /* No `dock: bottom` here (issue #61): the Footer docks bottom too, and
       Textual 8.2.8 places every same-edge dock at the *same* row — the
       footer's opaque row painted over the composer, hiding the typed text.
       The prompt flows above the footer in the screen's vertical layout.
       No `:focus` background wash either: compositing the translucent
       $surface over the ansi_default base turns it opaque near-black under
       ansi_default text — invisible on the light and high-contrast
       palettes; focus indication rests on the (visible) block cursor. */
    #prompt {
        height: auto; min-height: 1; max-height: 8; border: none; padding: 0 1;
        background: transparent; color: $foreground;
    }
    .utility-title { dock: top; padding: 0 1; color: $trust; text-style: bold; }
    #chain-badge { dock: top; padding: 0 1; height: 1; color: $trust; }
    #ledger-filter { border: none; padding: 0 1; }
    #memory-kpis, #memory-funnel, #memory-curator { padding: 0 1; color: $memory; }
    #policy-grants { padding: 0 1; color: $session; }
    #policy-denials-title { padding: 0 1; color: $denial; }
    #policy-clearance-note { padding: 0 1; color: $foreground-muted; }
    #sessions-title { padding: 0 1; }
    #context-title, #fact-title { color: $trust; padding: 0 1; }
    #context-label, #context-provenance, #fact-body, #fact-lineage {
        padding: 0 1; color: $foreground;
    }
    #context-json { padding: 0 1; color: $trust; }
    #console-title { dock: top; padding: 0 1; color: $trust; text-style: bold; }
    #console-pipelines, #console-skills { height: 1fr; padding: 0 1; }
    #console-skills-title { padding: 0 1; color: $session; }
    #console-forks { padding: 0 1; color: $foreground-muted; }
    #console-status { padding: 0 1; color: $foreground; }
    #tool-confirm-title { padding: 0 1; color: $trust; text-style: bold; }
    #tool-confirm-tool, #tool-confirm-reason, #tool-confirm-args, #tool-confirm-keys {
        padding: 0 1; color: $foreground;
    }
    #tool-confirm-keys { color: $foreground-muted; }
    """

    COMMANDS: ClassVar[set[type[Provider] | Callable[[], type[Provider]]]] = {
        ChatCommandProvider
    }

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("ctrl+t", "toggle_rail", "memory rail"),
        Binding("ctrl+m", "show_memory", "memory"),
        Binding("ctrl+l", "show_ledger", "ledger"),
        Binding("ctrl+k", "show_policy", "policy"),
        Binding("ctrl+b", "show_console", "loops console"),
        Binding("ctrl+o", "show_sessions", "sessions"),
        Binding("f12", "log_drawer", "logs"),
        Binding("f2", "toggle_theme", "theme", show=False),
        Binding("escape", "escape", "stop / back", show=False, priority=True),
    ]

    def __init__(
        self,
        wiring: ChatWiring,
        *,
        session_id: uuid.UUID | None = None,
        journal: Journal | None = None,
        start_on_console: bool = False,
        theme: Theme | None = None,
        name: str | None = None,
    ) -> None:
        super().__init__()
        # Themes as data (W9B-4): the selected data theme builds the
        # app's primary Textual theme; F2's target is the builtin
        # high-contrast palette (or the default, when high-contrast is
        # what was selected — F2 always offers the other of the pair).
        self._data_theme = theme if theme is not None else DEFAULT_THEME
        f2_target = (
            DEFAULT_THEME
            if self._data_theme.name == HIGH_CONTRAST_THEME.name
            else HIGH_CONTRAST_THEME
        )
        self.register_theme(chat_theme(self._data_theme))
        self.register_theme(chat_theme_hc(f2_target))
        # The chat theme is the app's identity, set here rather than on_mount:
        # the app's own CSS ($trust, $memory, …) only resolves against these
        # variables, so an app mounted before any theme switch would parse its
        # stylesheet against the Textual defaults and drop the rules.
        self.theme = CHAT_THEME_NAME
        self._wiring = wiring
        self._session_id = session_id
        # Draft binding (issue #126): a null-session draft may only restore
        # into a boot that asked for no session — ``paa chat --resume <id>``
        # is a different lineage and must not inherit another boot's unsent
        # text.
        self._booted_with_resume: bool = session_id is not None
        self.journal = journal if journal is not None else journal_for_home(wiring.home)
        self._start_on_console = start_on_console
        self._console: ConsoleService | None = None
        self._turn_task: asyncio.Task[None] | None = None
        # True from construction until the mount worker's setup lands (or
        # fails): the /new door is refused on it (review R-W2-001 on issue
        # #120) — an unguarded /new ran its own create while the worker's
        # was still in flight, landing a second lineage on the ledger and
        # clobbering the attached session across the await gap. Constructed
        # True rather than set in setup_session's prologue so the
        # sub-millisecond window between construction and the worker's
        # first step is covered too; there is no /new without a mounted
        # screen, so an app that never mounts cannot be blocked by it.
        self._setup_pending: bool = True
        self._last_result: TurnResult | None = None
        # The operator's word for the session (#62): ``paa chat --name``. Set
        # once here, spent in setup_session on whichever lineage the boot
        # lands on (fresh or resumed), and then None — a later /new starts
        # an unnamed session, because a --name given for one boot is not a
        # standing preference for every session after it.
        self._initial_name: str | None = name
        # Display cache of the session's name (#62): the ledger's fold is the
        # truth and every mutation point updates this — creation, rename,
        # switch, and auto naming's TurnResult — so the header never re-folds
        # the lineage to render a row it already knows. The source beside it
        # is the fold's ``name_source`` cached the same way, for /rename's
        # "set by you / set by the model" note.
        self._session_name: str | None = None
        self._session_name_source: str | None = None
        self._stream_buf: list[str] = []
        self._stream_chars: int = 0
        self._next_stream_render_chars: int = 64
        self._last_flush: float = 0.0
        # Issue #125: the buffer holds *sanitized* chunks (the per-turn
        # sanitizer in _make_sink feeds each delta once), and this is how
        # many clean characters have already been appended to the live
        # block — the next flush appends only the suffix beyond it.
        self._stream_flushed: int = 0
        self._draft_timer: Timer | None = None
        self._pending_draft: str = ""
        self._pending_confirm_futures: set[asyncio.Future[bool]] = set()

    # -- wiring views ---------------------------------------------------------

    @property
    def wiring(self) -> ChatWiring:
        return self._wiring

    @property
    def service(self) -> ChatService:
        return self._wiring.service

    @property
    def settings(self) -> ChatSettings:
        return self._wiring.settings

    @property
    def session_id(self) -> uuid.UUID:
        if self._session_id is None:
            raise PaaError("no session yet — setup has not run")
        return self._session_id

    @property
    def session_id_or_none(self) -> uuid.UUID | None:
        """The session id, or ``None`` before setup — the screens' guard.

        :attr:`session_id` raises pre-setup, which is right for turns; the
        utility screens, though, are reachable from the keyboard while the
        mount worker is still creating the session, and they need the
        non-raising read to render an honest "no session yet" instead of
        crashing the app out of their refresh.
        """
        return self._session_id

    @property
    def isolated(self) -> bool:
        """The session fence: episodic turns stay inside the session."""
        return not self._wiring.settings.cross_session_episodic

    @property
    def policy_mode(self) -> str:
        return self._wiring.permission_mode.value

    @property
    def console_service(self) -> ConsoleService:
        """The Loop Console's service, built once from the wiring (C8.5).

        A view over the same substrate the chat surface writes through:
        the registry, the extension surface's ledger and database, the
        runtime's sandbox for the install gates. Built lazily so a
        session that never opens the console pays nothing for it.
        """
        if self._console is None:
            self._console = ConsoleService(
                ledger=self._wiring.ledger,
                db=self._wiring.db,
                home=self._wiring.home,
                permission_mode=self._wiring.permission_mode,
                sandbox=self._wiring.sandbox,
            )
        return self._console

    # -- screens ----------------------------------------------------------------

    def get_default_screen(self) -> Screen[None]:
        return ChatScreen()

    @property
    def chat_screen(self) -> ChatScreen | None:
        for screen in self.screen_stack:
            if isinstance(screen, ChatScreen):
                return screen
        return None

    def back_to_chat(self) -> None:
        """Pop every utility screen until the chat is on top; focus the prompt."""
        while len(self.screen_stack) > 1 and not isinstance(self.screen, ChatScreen):
            self.pop_screen()
        chat = self.chat_screen
        if chat is not None:
            chat.prompt.focus()

    def action_back_to_chat(self) -> None:
        """The utility screens' Escape binding target (``app.back_to_chat``).

        A binding resolves through the ``action_`` prefix; without this
        method every Escape on the five screens logged "'back_to_chat' has
        no target" and only worked by falling through to ``app.escape`` —
        dead binding, wrong label, a system log per keypress.
        """
        self.back_to_chat()

    def _show(self, screen: Screen[None]) -> None:
        """Push a utility screen, replacing any already-pushed one."""
        if not isinstance(self.screen, (ChatScreen, ModalScreen)):
            self.pop_screen()
        self.push_screen(screen)
        self.journal.log("ui.screen_open", screen=type(screen).__name__)

    # -- app events ---------------------------------------------------------------

    def on_mount(self) -> None:
        self.journal.log(
            "ui.started",
            version=__version__,
            model=self._wiring.settings.model,
            policy=self.policy_mode,
        )
        # The work-tools door (issue #64, M3): when the host bound a
        # workspace, this surface owns the ASK half of the coder gate
        # order — the modal is the late-bound confirm. Unbound doors keep
        # the loop's deny default; the binding only exists on an
        # interactive surface that can actually answer.
        work = self._wiring.service.work_tools
        if work is not None:
            work.bind_confirm(self._confirm_tool_call)
        if self._start_on_console:
            # ``paa chat --console``: the operator asked for loop management
            # first — push the console over the chat screen, exactly as the
            # binding does, and let Esc climb back to the conversation.
            self._show(ConsoleScreen())

    async def _confirm_tool_call(
        self, tool: str, args: dict[str, Any], reason: str
    ) -> bool:
        """The work door's ASK, answered by a modal (the typed-consent shape).

        The turn runs as a plain asyncio task on the app's loop (not a
        Textual worker), so the answer is bridged by hand:
        ``push_screen`` with a dismissal callback resolves an ordinary
        future the dispatch coroutine awaits — ``push_screen_wait``
        itself would refuse to run outside a worker. The args reach the
        modal through the ledger's own redaction vocabulary (never the
        raw values), the same rule the TOOL_CALL rows follow. A
        shutdown-cancelled turn unwinds through this await into the
        door's shielded FAILED row.
        """
        from paa.coder.journal import args_preview_redacted
        from paa.tui.chat.screens import ToolConfirmModal

        loop = asyncio.get_running_loop()
        answer: asyncio.Future[bool] = loop.create_future()
        self._pending_confirm_futures.add(answer)

        def _answer(value: bool | None) -> None:
            if not answer.done():
                answer.set_result(bool(value))

        try:
            self.push_screen(
                ToolConfirmModal(
                    tool=tool,
                    reason=reason,
                    args_preview=args_preview_redacted(tool, args),
                    on_unmount=lambda: _answer(False),
                ),
                callback=_answer,
            )
            return await answer
        finally:
            self._pending_confirm_futures.discard(answer)

    def _resolve_pending_confirms(self) -> None:
        """Deny any tool-confirm futures still awaiting a dead screen (#429)."""
        while self._pending_confirm_futures:
            future = self._pending_confirm_futures.pop()
            if not future.done():
                future.set_result(False)

    async def on_unmount(self) -> None:
        """Drain pending confirms and the detached turn before teardown."""
        self._resolve_pending_confirms()
        await self._stop_turn()
        self._save_draft_now()

    # -- session lifecycle -----------------------------------------------------

    async def setup_session(self) -> None:
        """Create or resume the session, load the transcript, set the header.

        Runs as a worker from :meth:`ChatScreen.on_mount`, and lands the
        keyboard on the prompt before it returns: Textual's
        ``AUTO_FOCUS = "*"`` focuses the first focusable widget in DOM
        order — the MessageStream (a focusable ScrollView, ahead of the
        prompt) — which leaves typing dead until Tab moves focus. The
        prompt is the chat's primary interaction surface, so the worker
        focuses it explicitly (``back_to_chat`` is the other entry that
        does the same).
        """
        chat = self.chat_screen
        # ``_setup_pending`` (set at construction) stays True for the whole
        # flight and is cleared in the ``finally`` — on success, on failure,
        # and on the no-screen early return alike — so a failed setup leaves
        # the /new recovery door open instead of a stuck "in flight" flag.
        try:
            if chat is None:
                return
            if self._session_id is None:
                try:
                    sid = await self._wiring.service.create_session(
                        name=self._initial_name
                    )
                except Exception as exc:
                    self.report_operation_error(
                        exc, operation="session.create", surface="chat startup"
                    )
                    return
                self._session_id = sid
                self._session_name = self._initial_name
                self._session_name_source = (
                    NAME_SOURCE_USER if self._initial_name else None
                )
                self.journal.log("chat.session_created", session_id=str(sid))
            else:
                try:
                    record = await self._wiring.service.resume_session(self._session_id)
                    self._session_name = record.name
                    self._session_name_source = record.name_source
                    self.journal.log(
                        "chat.session_resumed", session_id=str(self._session_id)
                    )
                except SessionNotFoundError as exc:
                    # A bad --resume id must not brick the app: say what happened,
                    # start fresh. The microcopy names the next action.
                    try:
                        sid = await self._wiring.service.create_session(
                            name=self._initial_name
                        )
                    except Exception as create_exc:
                        self.report_operation_error(
                            create_exc,
                            operation="session.create",
                            surface="chat startup",
                        )
                        return
                    self._session_id = sid
                    self._session_name = self._initial_name
                    self._session_name_source = (
                        NAME_SOURCE_USER if self._initial_name else None
                    )
                    self.system_line(
                        f"could not resume — {exc.message}. Started a new session "
                        "instead; check the id with /sessions."
                    )
                except Exception as exc:
                    self.report_operation_error(
                        exc, operation="session.resume", surface="chat startup"
                    )
                    return
                else:
                    # ``paa chat --name`` on a resumed lineage is a rename
                    # (#62): the boot was handed the operator's word for a
                    # session that may already have one, and the word is
                    # spent the same way — as the lineage's newest
                    # CHAT_SESSION_NAMED row. On a fresh boot the create above
                    # already carried it, so this arm stays resume-only.
                    if self._initial_name is not None:
                        try:
                            record = await self._wiring.service.rename_session(
                                self._session_id, self._initial_name
                            )
                            self._session_name = record.name
                            self._session_name_source = record.name_source
                        except Exception as exc:
                            self.report_operation_error(
                                exc,
                                operation="session.rename",
                                surface="chat startup",
                            )
            self._initial_name = None

            transcript = await self._load_transcript()
            if transcript:
                chat.stream.load_history(transcript)
            self._refresh_header()
            # Issue #53: the declared default boots on the offline echo and used
            # to say nothing about it. on_mount's own system_line would no-op
            # (chat_screen is still None there), so the announcement lives here —
            # the mount worker's reliable point, covering fresh and resumed boots
            # alike. The guard reads the wiring's chat settings, not the seam.
            if self._wiring.settings.model == "echo":
                self.system_line(ECHO_NOTICE)
            self._restore_draft()
            chat.stream.scroll_to_end()
            chat.prompt.focus()
        finally:
            self._setup_pending = False

    async def _load_transcript(self) -> list[tuple[str, str]]:
        """Reconstruct the conversation from the cold lake (the verbatim home)."""
        rows = await self._scan_session_turns(
            _RESUME_WINDOW, error_event="chat.transcript_load_failed"
        )
        return [(role, text) for role, text, _ in rows]

    async def _scan_session_turns(
        self, max_matches: int, *, error_event: str
    ) -> list[tuple[str, str, str]]:
        """This session's chat signals from the cold lake, oldest first.

        Each row is ``(role, text, turn_id)`` — the writing turn's id rides
        the signal payload (``facade.remember`` stamps it), empty for rows
        written before it was stamped.

        One session-filtered query bounded by ``max_matches`` (#107): the
        scan asks storage for this session's k newest rows on the channel,
        under the composite ``(channel, session_id, received_at DESC, id
        DESC)`` index — all four terms, so the engine cuts at ``k`` from
        the index alone. The channel walk this replaced read every row of
        every session newer than this session's k-th-newest match, because
        session identity lived only inside the payload — the bounded
        newest-N row window this file once shipped (and F-18-16 removed)
        cut across sessions, so the walk was the workaround for having no
        session predicate in storage: same filter, same order, same k-cut — bounded now.
        """
        signals = self._wiring.signals
        if signals is None or self._session_id is None or max_matches <= 0:
            return []
        wanted = str(self._session_id)
        found: list[tuple[str, str, str]] = []
        try:
            rows = await signals.recent_by_session(
                CHAT_CHANNEL, wanted, limit=max_matches
            )
            for signal in reversed(rows):  # newest-first query, oldest-first scan
                try:
                    payload: Any = json.loads(signal.raw_payload)
                except ValueError:
                    continue
                if not isinstance(payload, dict) or payload.get("session_id") != wanted:
                    continue
                role = payload.get("role")
                text = payload.get("text")
                turn_id = payload.get("turn_id")
                if isinstance(text, str) and role in (ROLE_USER, ROLE_ASSISTANT):
                    found.append(
                        (str(role), text, turn_id if isinstance(turn_id, str) else "")
                    )
        except Exception as exc:
            self.journal.log(error_event, error=str(exc))
            return []
        return found

    async def _stop_turn(self) -> None:
        """Cancel and await the in-flight turn, if any.

        ``/new`` and :meth:`switch_session` call this before the session
        identity swaps: a turn still running would otherwise complete
        after the swap and be attributed to the *new* lineage (its ledger
        rows and journal notes carry whatever ``_session_id`` holds at
        completion time). Awaiting the task lets the turn's own
        CancelledError handler finish first — the service's shielded
        cancel records ``CHAT_TURN_CANCELLED``, so the stop is attested
        like any other. The ``if not task.cancelled(): raise`` shape
        distinguishes "the turn was cancelled" from "this worker itself
        was interrupted"; turn errors cannot escape the await because
        :meth:`_drive_turn` handles all of its own exceptions.
        """
        task = self._turn_task
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            if not task.cancelled():
                raise

    async def new_session(self, name: str | None = None) -> None:
        """``/new`` — one lineage, one header refresh, a clean stream.

        ``name`` (#62) is the operator's word for the fresh lineage —
        ``/new planning`` — written as the session's first
        ``CHAT_SESSION_NAMED`` row, so auto naming will never overwrite it
        (an operator's word is not a suggestion the model gets to overrule).

        The in-flight turn is stopped first (see :meth:`_stop_turn`), and
        ``create_session`` is wrapped: it is substrate I/O, and a failure
        must render as microcopy — the surface's own error contract — not
        escape the slash dispatch and take the app down.
        """
        if self._setup_pending:
            # Refused while the mount worker still owes the app its session
            # (review R-W2-001 on issue #120's advertised door): a create
            # racing the in-flight one lands a second lineage on the ledger
            # and the two assignments clobber each other across the await —
            # the announced session and the attached one can disagree. The
            # landing session is seconds away; /new works right after it.
            self.system_line(NEW_DURING_SETUP_NOTE)
            self.journal.log("chat.session_refused", reason="setup-in-flight")
            return
        await self._stop_turn()
        try:
            sid = await self._wiring.service.create_session(name=name)
        except Exception as exc:
            self._report_error(exc)
            return
        self._session_id = sid
        self._session_name = name
        self._session_name_source = NAME_SOURCE_USER if name else None
        self._last_result = None
        chat = self.chat_screen
        if chat is not None:
            chat.stream.clear()
            chat.rail.set_consulted([])
            chat.rail.set_captured([])
            chat.rail.set_budget(0, 0)
        self._refresh_header()
        named_bit = f" named '{name}'" if name else ""
        self.system_line(
            f"session {str(sid)[:8]} started{named_bit} — isolated; semantic facts "
            "are global with provenance, this session's turns stay inside it"
        )
        self.journal.log("chat.session_created", session_id=str(sid))

    async def switch_session(self, session_id: uuid.UUID) -> None:
        """Switch the live session (resume is the substrate's native re-read)."""
        await self._stop_turn()
        try:
            record = await self._wiring.service.resume_session(session_id)
        except Exception as exc:
            self.report_operation_error(
                exc, operation="session.switch", surface="sessions"
            )
            return
        self._session_id = session_id
        self._session_name = record.name
        self._session_name_source = record.name_source
        self._last_result = None
        chat = self.chat_screen
        if chat is not None:
            chat.stream.clear()
            transcript = await self._load_transcript()
            chat.stream.load_history(transcript)
            chat.stream.scroll_to_end()
        self._refresh_header()
        named_bit = f" — {record.name}" if record.name else ""
        self.system_line(
            f"resumed session {str(session_id)[:8]}{named_bit} — lineage re-read "
            "from the ledger"
        )
        self.journal.log("chat.session_resumed", session_id=str(session_id))

    async def archive_session(self, record: Any) -> None:
        """Archive = CHAT_SESSION_ENDED with the fold's own counters (service API)."""
        try:
            await self._wiring.service.end_session(
                record.session_id, stopped_reason="archived"
            )
        except Exception as exc:
            self.report_operation_error(
                exc, operation="session.archive", surface="sessions"
            )
            return
        self.system_line(
            f"archived session {str(record.session_id)[:8]} — CHAT_SESSION_ENDED "
            "recorded; resume still works (it is a re-read)"
        )
        self.journal.log("chat.session_archived", session_id=str(record.session_id))
        if isinstance(self.screen, SessionsScreen):
            await self.screen.refresh_sessions()

    def _refresh_header(self) -> None:
        chat = self.chat_screen
        if chat is None or self._session_id is None:
            return
        chat.header.set_session(
            session_id=self._session_id,
            isolated=self.isolated,
            model=self._wiring.settings.model,
            policy_mode=self.policy_mode,
            model_source=getattr(self._wiring, "model_source", None),
            name=self._session_name,
        )

    # -- turns -------------------------------------------------------------------

    async def handle_input(self, text: str) -> None:
        """One submitted message: slash command or a chat turn."""
        if text.lstrip().startswith("//"):
            # Escape: "//path" sends the literal message "/path" (#121).
            await self.send_turn(text.replace("/", "", 1))
            return
        if text.startswith("/"):
            await self._dispatch_slash(text)
            return
        await self.send_turn(text)

    async def send_turn(self, text: str) -> None:
        """Drive one turn: user block, streaming block, then the drive task."""
        chat = self.chat_screen
        if chat is None:
            return
        if self._session_id is None:
            # Why a visible refusal and not silence (issue #120): setup is
            # still in flight (the ChatScreen.on_mount worker) and the prompt
            # keeps the text, so Enter looks dead to the operator. One dim
            # system line + one journal row — no turn state is touched.
            self.system_line(SESSION_STARTING_NOTE)
            self.journal.log("chat.turn_refused", reason="no-session")
            return
        if self._turn_task is not None and not self._turn_task.done():
            self.system_line(
                "already streaming — one turn at a time. Press Esc to stop the "
                "current turn first."
            )
            return
        if self._wiring.resilient.breaker_open:
            self.system_line(
                "model circuit open — 3 consecutive failures reached. Next: "
                "/doctor (resets it) or /model echo for the offline path."
            )
            return
        stream = chat.stream
        stream.append_message(ROLE_USER, text)
        stream.append_message(ROLE_ASSISTANT, "", streaming=True)
        self._stream_buf.clear()
        self._stream_chars = 0
        self._stream_flushed = 0
        self._next_stream_render_chars = 64
        self._last_flush = time.monotonic()
        self.journal.log("chat.turn_submitted", session_id=str(self._session_id))
        self._turn_task = asyncio.create_task(self._drive_turn(text))

    async def _drive_turn(self, text: str) -> None:
        """The turn task: send with the throttled sink, then render the outcome."""
        chat = self.chat_screen
        if chat is None or self._session_id is None:
            return
        try:
            result = await self._wiring.service.send(
                self._session_id,
                text,
                on_delta=self._make_sink(),
                on_status=self._make_status_sink(chat),
            )
        except asyncio.CancelledError:
            self._flush_stream()
            chat.stream.mark_cancelled()
            chat.status_line.clear()
            self.system_line(
                "⏹ stopped — CHAT_TURN_CANCELLED recorded in the ledger; the "
                "partial reply is attested there, not lost"
            )
            self.journal.log("chat.turn_cancelled", session_id=str(self._session_id))
            self._announce("turn stopped", "you cancelled this turn (Esc)")
            return
        except Exception as exc:
            self._flush_stream()
            chat.stream.mark_cancelled()
            chat.status_line.clear()
            self._report_error(exc)
            return
        self._flush_stream()
        self._last_result = result
        if result.status == PipelineStatus.COMPLETED.value:
            chat.stream.finalize_streaming(result.reply)
            chat.status_line.clear()
            await self._update_rail(result)
            # Auto naming's one-way note (#62): the service set the name on
            # this turn's completion (TurnResult.session_name carries the
            # bounded name); the cache and header adopt it here, once, with a
            # single system line — the ledger row is the truth this mirrors.
            if result.session_name is not None:
                self._session_name = result.session_name
                self._session_name_source = NAME_SOURCE_MODEL
                self._refresh_header()
                self.system_line(
                    f"session named '{result.session_name}' (auto) — a CHAT_"
                    "SESSION_NAMED row; /rename to change it"
                )
            self.system_line(
                f"recalled {len(result.recalled_fact_ids)} fact(s) · signals "
                f"{len(result.signal_ids)} · budget {result.bundle_tokens}/"
                f"{result.token_ceiling} tokens"
                f"{tools_note(result.skill_calls, result.skill_outcomes, completed=True)}"
            )
            # One ring row per dispatched tool call (issue #64: a turn that
            # used tools is visible in the journal, not only in the ledger
            # TOOL_CALL_* lineages) — the same shape the plain loop journals.
            for name, outcome in result.skill_outcomes:
                self.journal.log(
                    "chat.tool_call",
                    skill=name,
                    outcome=outcome,
                    turn_id=result.turn_id,
                )
            self.journal.log(
                "chat.turn_completed",
                session_id=str(self._session_id),
                turn_id=result.turn_id,
                recalled=len(result.recalled_fact_ids),
                tokens=result.tokens_consumed,
                tools=len(result.skill_calls),
            )
            self._announce("assistant reply ready", result.reply[:80])
        else:
            chat.stream.finalize_streaming("")
            chat.status_line.clear()
            self.system_line(
                f"✗ turn failed — {result.error or 'unknown reason'}"
                f"{tools_note(result.skill_calls, result.skill_outcomes, completed=False)}"
            )
            self.journal.log(
                "chat.turn_failed",
                session_id=str(self._session_id),
                turn_id=result.turn_id,
                reason=result.error,
                tools=len(result.skill_calls),
            )

    def _make_status_sink(self, chat: ChatScreen) -> StatusSink:
        """The status channel's TUI door (issue #57): one row, one line per phase.

        The loop fires each phase from the code point its ledger row lands
        on (:mod:`paa.chat.status`), on the turn task's own await points —
        the same event loop this closure runs on, so the row updates
        directly, no message hop and no second thread. Terminal outcomes
        never ride the channel; :meth:`_drive_turn` clears the row at each
        of its four exits instead, so a finished turn leaves no phase
        dangling above the composer.
        """
        line = chat.status_line

        async def on_status(phase: str, detail: Mapping[str, Any]) -> None:
            line.set_status(format_phase(phase, detail))

        return on_status

    def _make_sink(self) -> Any:
        """The throttled delta sink: sanitize incrementally, flush at ~30 ms.

        One :class:`~paa.tui.chat.render.TerminalSanitizer` per turn lives in
        the closure (issue #125): each provider delta is sanitized exactly
        once, on arrival, and a flush then appends only the *new* clean text
        to the live block — the pre-fix shape re-sanitized (and re-wrapped)
        the whole accumulated reply on every flush, which is the O(n²) the
        issue filed. A per-turn instance is mandatory: a split escape
        sequence must not leak its state into the next turn, and dropping
        the sink at turn end discards the parser — with any half-consumed
        sequence in it — the same discipline the plain loop's own sink
        (:mod:`paa.tui.chat.plain`) holds.
        """

        sanitizer = TerminalSanitizer()

        async def sink(delta: str) -> None:
            # The buffer holds sanitized chunks; the joined clean text beyond
            # _stream_flushed is exactly what the next render appends.
            self._stream_buf.append(sanitizer.feed(delta))
            self._stream_chars += len(delta)
            elapsed = time.monotonic() - self._last_flush
            if elapsed >= _STREAM_FLUSH_SECONDS and (
                self._stream_chars >= self._next_stream_render_chars
                or elapsed >= 0.5
            ):
                self._flush_stream()

        return sink

    def _flush_stream(self) -> None:
        chat = self.chat_screen
        if chat is None or not self._stream_buf:
            return
        clean = "".join(self._stream_buf)
        if len(clean) > self._stream_flushed:
            # Only the never-appended suffix crosses the seam — the widget
            # re-wraps the un-settled tail, not the whole reply (issue #125).
            chat.stream.append_streaming(clean[self._stream_flushed :])
            self._stream_flushed = len(clean)
        self._last_flush = time.monotonic()
        self._next_stream_render_chars = max(
            self._stream_chars + 64, self._stream_chars * 2
        )

    async def _update_rail(self, result: TurnResult) -> None:
        """Rail: consulted facts (confidence, times cited), signals, budget."""
        chat = self.chat_screen
        if chat is None:
            return
        rail = chat.rail
        facts: list[RailFact] = []
        repo = FactRepository(self._wiring.db)
        for fact_id in result.recalled_fact_ids[:_RAIL_FACT_LIMIT]:
            try:
                fact = await repo.get_fact(fact_id)
            except Exception:
                fact = None
            if fact is not None:
                facts.append(
                    RailFact(
                        fact_id=fact.id,
                        statement=fact.statement,
                        confidence=fact.confidence,
                        cited=fact.use_count,
                    )
                )
        rail.set_consulted(facts)
        rail.set_captured(list(result.signal_ids))
        rail.set_budget(result.bundle_tokens, result.token_ceiling)

    def _report_error(self, exc: Exception) -> None:
        """Inline microcopy for any turn failure — never a traceback."""
        kind = classify(exc)
        self.system_line(microcopy(kind, exc))
        self.journal.log(
            "chat.turn_error", kind=kind.value, error=f"{type(exc).__name__}: {exc}"
        )
        if kind is ErrorKind.MODEL_RETRYABLE:
            # The breaker counts failures inside the seam; mirror its state.
            self.system_line(
                "model failures so far: "
                f"{self._wiring.resilient.consecutive_failures} (circuit opens at "
                "3) — /doctor resets it"
            )

    def report_operation_error(
        self, exc: Exception, *, operation: str, surface: str
    ) -> str:
        """Classify, explain, and journal a non-turn UI operation failure.

        Utility-screen refreshes and session actions touch the same substrate
        as turns. They must keep the TUI alive and give the operator the same
        one-line, actionable error contract without mislabelling the failure
        as a failed chat turn.
        """
        kind = classify(exc)
        message = microcopy(kind, exc)
        self.system_line(message)
        self.notify(
            message,
            title=f"{surface}: operation failed",
            timeout=5,
            severity="error",
            markup=False,
        )
        self.journal.log(
            "chat.operation_failed",
            operation=operation,
            surface=surface,
            kind=kind.value,
            error=f"{type(exc).__name__}: {exc}",
        )
        return message


    def _announce(self, title: str, message: str) -> None:
        """Turn-level notification (completion, not per token).

        ``markup=False`` is Textual's explicit contract for untrusted
        content: the message is arbitrary model output, and ``App.notify``'s
        ``markup=True`` default renders it through ``Content.from_markup`` —
        which raises MarkupError on a stray closing tag inside the
        compositor (an app-fatal crash) and silently swallows ``[tag]``
        text on the milder inputs.
        """
        self.notify(
            message, title=title, timeout=3, severity="information", markup=False
        )

    # -- system lines and drafts ------------------------------------------------

    def system_line(self, text: str) -> None:
        """One dim note in the stream (recalls, denials, journal notes).

        No pre-``sanitize`` here (issue #125's sanitize-once discipline): the
        widget's ``system_line`` is the door for full-text entries and
        neutralises once — an app-level pre-pass walked every character a
        second time for nothing.
        """
        chat = self.chat_screen
        if chat is not None:
            chat.stream.system_line(text)

    def note_draft(self, text: str) -> None:
        """Debounced (250 ms) draft persistence — input survives a crash."""
        self._pending_draft = text
        if self._draft_timer is not None:
            self._draft_timer.stop()
        self._draft_timer = self.set_timer(0.25, self._save_draft_now)

    def _draft_path(self) -> Path | None:
        home = self._wiring.home
        if home is None:
            return None
        return home / "ui" / "chat-draft.json"

    def _save_draft_now(self) -> None:
        """Atomically persist the pending draft (temp file + ``os.replace``).

        A crash mid-write must leave either the old whole draft or the new
        whole draft on disk, never a truncated file (issue #126): the
        destination is only ever touched by an atomic rename of a fully
        written, fsynced temporary. The file is owner-only because prompt
        text may carry secrets, and a failed save is journaled rather than
        silently dropped.
        """
        path = self._draft_path()
        if path is None:
            return
        temp: Path | None = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "session_id": str(self._session_id) if self._session_id else None,
                "draft": self._pending_draft,
                "saved_at": datetime.now(UTC).isoformat(),
            }
            temp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
            # Created 0o600 at open time, not chmod'd after: the payload is
            # prompt text (secrets), and a chmod-after-write leaves a window
            # — and a mid-write crash leaves an orphan — at the umask's mode.
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(payload))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, path)
        except OSError:
            self.journal.log("ui.draft_save_failed")
            if temp is not None:
                # Cleanup is best-effort; the failure is already journaled.
                with contextlib.suppress(OSError):
                    temp.unlink(missing_ok=True)

    def _restore_draft(self) -> None:
        """Restore this boot's own draft into the prompt, if there is one.

        Binding is strict (issue #126): a draft saved with a session id
        restores only into that session, and a null-session draft only into
        a boot that asked for no session. A corrupt or foreign-shaped file
        is treated as absent — and the drop is journaled, because the
        crash-safety feature failing silently is exactly the case an
        operator cannot diagnose.

        The restore only fills an EMPTY prompt (review R-W2-002): setup can
        complete while the operator is already mid-type — exactly the
        window issue #120's note promises "your text is kept" — and the
        on-disk draft predates that text whenever the 250 ms debounce has
        not fired yet. The live prompt wins; the restore still serves its
        crash-safety purpose when nothing was typed.
        """
        path = self._draft_path()
        chat = self.chat_screen
        if path is None or chat is None or not path.exists():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.journal.log("ui.draft_restore_failed")
            return
        if not isinstance(payload, dict):
            self.journal.log("ui.draft_restore_failed")
            return
        saved_session = payload.get("session_id")
        draft = payload.get("draft")
        if not isinstance(draft, str) or (
            saved_session is not None and not isinstance(saved_session, str)
        ):
            self.journal.log("ui.draft_restore_failed")
            return
        if not draft:
            # A well-formed empty draft (teardown after a sent turn) is a
            # no-op, not a failure.
            return
        if saved_session is None:
            if self._booted_with_resume:
                return
        else:
            current = str(self._session_id) if self._session_id else ""
            if saved_session != current:
                return
        # Restore only fills an EMPTY prompt (review R-W2-002): live typing
        # wins — the on-disk draft can predate the operator's text whenever
        # the 250 ms debounce has not fired yet.
        if not chat.prompt.value:
            chat.prompt.value = draft

    # -- slash commands -----------------------------------------------------------

    async def _dispatch_slash(self, raw: str) -> None:
        parts = raw.split(maxsplit=1)
        command = parts[0].lower()
        argument = parts[1].strip() if len(parts) > 1 else ""
        self.journal.log("ui.slash", command=command, argument=argument)
        spec = _COMMANDS_BY_NAME.get(command)
        if spec is None:
            self.system_line(
                f"unknown command '{command}' — not in the slash set. Type /help "
                "to list what this build supports."
            )
            return
        # Both /quit surfaces share action_quit's contract (drain the active
        # turn before exit) because the table routes them to one handler.
        result = spec.slash(self, argument)
        if isawaitable(result):
            await result

    def show_help(self) -> None:
        """/help — the whole slash set, once each, from the shared table."""
        lines = [
            f"{name}  —  {help_text}" for name, help_text in SLASH_COMMANDS.items()
        ]
        self.system_line("commands:\n" + "\n".join(lines))

    def fork_notice(self) -> None:
        """/fork — honest notice: this build has no fork primitive yet."""
        self.system_line(
            "fork — not yet in this build: the chat service has no fork API "
            "(sessions are ledger lineages; forking needs a lineage-copy "
            "primitive). Next: /new starts a fresh session."
        )

    def toggle_compact(self) -> None:
        """/compact — density toggle for power users."""
        chat = self.chat_screen
        if chat is None:
            return
        compact = not chat.stream.compact
        chat.stream.set_compact(compact)
        self.system_line(f"{'compact' if compact else 'comfortable'} density")

    async def show_context(self) -> None:
        """/context — the assembled packet, verbatim (trust through observability).

        The service builds the packet per turn inside the loop and does not
        return it; what is shown here is the packet *reconstructed* from the
        ledger's record of the last completed turn (its recalled fact ids, the
        cold lake's turns, the same persona and ceiling) with the same pure
        bundle builder. The label says exactly that.
        """
        settings = self._wiring.settings
        repo = FactRepository(self._wiring.db)
        result = self._last_result
        facts: list[dict[str, Any]] = []
        if result is not None:
            for fact_id in result.recalled_fact_ids:
                try:
                    fact = await repo.get_fact(fact_id)
                except Exception:
                    fact = None
                if fact is not None:
                    facts.append(
                        {
                            "id": fact.id,
                            "statement": fact.statement,
                            "confidence": fact.confidence,
                            "importance": fact.importance,
                            "memory_domain": fact.domain,
                        }
                    )
        turns = await self._recent_turns(settings.last_k_turns)
        # The query the reconstructed packet is scored by: the user row of
        # the turn ``result`` describes — not the newest user row. A turn
        # that wrote its user signal and then failed or was cancelled leaves
        # a newer user row than the ledger's last completed turn, and pairing
        # that row's message with the completed turn's recalled facts would
        # score the wrong question against them (display-only, but wrong is
        # wrong). Rows that predate turn-id stamping fall back to the newest
        # user row — the pre-#142 approximation.
        query = _context_query(turns, result.turn_id if result is not None else None)
        bundle = build_context_bundle(
            persona=settings.persona,
            recalled_facts=facts,
            recent_turns=turns,
            token_ceiling=result.token_ceiling if result is not None else None,
            query=query,
        )
        provenance_lines = [f"facts packed: {len(bundle.provenance)}"]
        for item in bundle.provenance:
            provenance_lines.append(
                f" ▸ {item.fact_id[:12]}  conf {item.confidence:.2f}  "
                f"{truncate_cells(item.statement, 60)}"
            )
        provenance_lines.append(f"history lines packed: {len(bundle.turns)}")
        label = (
            "reconstructed with the same bundle builder from the ledger's record "
            "of the last completed turn"
            if result is not None
            else "no completed turn yet — this is the packet skeleton the next turn would pack"
        )
        self.push_screen(
            ContextModal(
                label=label,
                packet_json=bundle.rendered_json(),
                provenance="\n".join(provenance_lines),
            )
        )

    async def _recent_turns(self, k: int) -> list[dict[str, str]]:
        """This session's last-k turns from the cold lake (oldest first).

        Each row carries its writing turn's id: ``/context`` derives its
        query from it (see :func:`_context_query`).
        """
        rows = await self._scan_session_turns(k, error_event="chat.recent_turns_failed")
        return [
            {"role": role, "text": text, "turn_id": turn_id}
            for role, text, turn_id in rows
        ]

    async def export_transcript(self, path_arg: str | None) -> None:
        """/export — the transcript as markdown; the stream is the source.

        Each untrusted entry is fenced as a literal text block. The fence is
        longer than any backtick run in that entry, so transcript text cannot
        close its own block and escape into the surrounding Markdown. Opening
        the destination in exclusive-create mode makes the no-overwrite rule
        atomic with respect to competing exports and existing paths.
        """
        chat = self.chat_screen
        if chat is None or self._session_id is None:
            return
        home = self._wiring.home
        try:
            if path_arg:
                path = Path(path_arg).expanduser()
                path.parent.mkdir(parents=True, exist_ok=True)
            elif home is not None:
                exports = home / "exports"
                exports.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
                path = exports / f"chat-{str(self._session_id)[:8]}-{stamp}.md"
            else:
                self.system_line(
                    "export failed — no PAA_HOME and no path given. Next: "
                    "/export <path>"
                )
                return
            lines = [f"# paa chat transcript — session {self._session_id}", ""]
            entries = chat.stream.messages()
            for role, text in entries:
                fence = _markdown_code_fence(text)
                lines.extend(
                    [
                        f"**{role}:**",
                        f"{fence}text",
                        text,
                        fence,
                        "",
                    ]
                )
            content = "\n".join(lines)
            try:
                # "x" uses exclusive creation: an existing file or symlink
                # raises FileExistsError instead of being truncated.
                with path.open("x", encoding="utf-8") as output:
                    output.write(content)
            except FileExistsError:
                self.system_line(
                    f"export refused — {path} already exists. Choose a new path; "
                    "nothing was overwritten."
                )
                self.journal.log("ui.export_refused_exists", path=str(path))
                return
            self.system_line(f"exported {len(entries)} entries → {path}")
            self.journal.log("ui.export", path=str(path))
        except OSError as exc:
            self.system_line(microcopy(ErrorKind.STORAGE, exc))

    async def model_command(self, argument: str) -> None:
        """/model — show the model (with its source) or set it for later turns."""
        if argument == "save":
            self._save_model_choice()
            return
        if not argument:
            note = (
                "  (offline, deterministic)"
                if self._wiring.settings.model == "echo"
                else ""
            )
            from paa.config import chat_model_source_label

            label = chat_model_source_label(
                getattr(self._wiring, "model_source", None)
            )
            self.system_line(
                f"model: {self._wiring.settings.model}{note}"
                f"{f' ({label})' if label else ''} — set with /model "
                "<name> (e.g. /model echo); the change applies from the next "
                "turn, session and memory unchanged"
            )
            return
        try:
            build_chat_model(self._wiring.settings.model_copy(update={"model": argument}))
        except (UnknownProviderError, ValueError) as exc:
            self.system_line(microcopy(ErrorKind.MODEL_PERMANENT, exc))
            return
        try:
            self._wiring = self._wiring.with_model(argument)
        except Exception as exc:
            self.system_line(microcopy(ErrorKind.MODEL_PERMANENT, exc))
            return
        self._wiring.resilient.reset()
        self._refresh_header()
        self.system_line(
            f"model set to {argument} — echoed here first; subsequent turns use "
            "it. The session, its facts and the ledger are unchanged."
        )
        self.journal.log("ui.model_set", model=argument)

    def _save_model_choice(self) -> None:
        """/model save — persist the current model as PAA_CHAT__MODEL (opt-in).

        The write goes through :func:`paa.config.set_env_key` (one key,
        atomic, nothing else in the file touched) and the confirmation names
        the exact file written — the CWD ``.env``, the same file config
        itself reads on the next boot.
        """
        if not getattr(self._wiring.settings, "save_model_choice", False):
            self.system_line(
                "model persistence is opt-in: set PAA_CHAT__SAVE_MODEL_CHOICE=1 "
                "(env or .env) and retry. Nothing was written."
            )
            return
        from pathlib import Path

        from paa.config import CHAT_MODEL_ENV_KEY, set_env_key

        path = Path.cwd() / ".env"
        try:
            set_env_key(path, CHAT_MODEL_ENV_KEY, self._wiring.settings.model)
        except OSError as exc:
            self.system_line(microcopy(ErrorKind.STORAGE, exc))
            return
        self.system_line(
            f"saved model {self._wiring.settings.model} to {path} as "
            f"{CHAT_MODEL_ENV_KEY} — the next `paa chat` boots with it"
        )
        self.journal.log(
            "ui.model_saved",
            model=self._wiring.settings.model,
            path=str(path),
        )

    async def rename_command(self, argument: str) -> None:
        """/rename — show this session's name, or set it (#62).

        Bare shows the current name and how it was set; with an argument it
        renames *this* session through the service — one
        ``CHAT_SESSION_NAMED`` row on the lineage, source ``user``, which
        auto naming will not overwrite. A whitespace-only argument reads
        as the bare form (there is nothing to name a session with), and a
        substrate failure is one line of microcopy, never a crash out of
        the dispatch.
        """
        if self._session_id is None:
            self.system_line("no session yet — nothing to rename. Next: /new <name>.")
            return
        name = bound_session_name(argument)
        if not argument or not name:
            current = self._session_name or "(unnamed)"
            origin = f" set by {self._session_name_note()}" if self._session_name else ""
            self.system_line(
                f"session name: {current}{origin} — set with /rename <name> "
                f"(naming mode: {self._wiring.settings.session_naming}, see /naming)"
            )
            return
        try:
            record = await self._wiring.service.rename_session(
                self._session_id, name, source=NAME_SOURCE_USER
            )
        except Exception as exc:
            self._report_error(exc)
            return
        self._session_name = record.name
        self._session_name_source = record.name_source
        self._refresh_header()
        self.system_line(
            f"session renamed to '{record.name}' — one CHAT_SESSION_NAMED row on the "
            "lineage; the ledger keeps every name it ever had"
        )
        self.journal.log("ui.session_renamed", name=record.name)

    def _session_name_note(self) -> str:
        """Which side of the naming split chose the cached name (#62)."""
        if self._session_name_source == NAME_SOURCE_MODEL:
            return "the model (auto naming)"
        return "you"

    async def naming_command(self, argument: str) -> None:
        """/naming — show the naming mode, or switch it (#62).

        ``manual``: names come from the operator only (/rename, /new <name>,
        ``--name``). ``auto``: the model names an unnamed session after its
        first completed turn, the deterministic first-message fallback when
        there is no model to ask — and an operator-set name still wins,
        because auto naming never touches a session that has one. The
        switch is this session's wiring only: nothing is written to .env
        (``PAA_CHAT__SESSION_NAMING`` is the operator's own door).
        """
        if not argument:
            current = self._wiring.settings.session_naming
            detail = (
                "the model names an unnamed session after its first turn; "
                "your rename still wins"
                if current == "auto"
                else "names come from you (/rename, /new <name>, --name)"
            )
            self.system_line(
                f"session naming: {current} — {detail}. Switch with /naming manual "
                "or /naming auto."
            )
            return
        requested = argument.strip().lower()
        if requested not in ("manual", "auto"):
            self.system_line(
                f"unknown naming mode '{argument}' — manual or auto. The setting "
                "lives in PAA_CHAT__SESSION_NAMING."
            )
            return
        mode = cast(Literal["manual", "auto"], requested)
        try:
            self._wiring = self._wiring.with_naming(mode)
        except Exception as exc:
            self._report_error(exc)
            return
        self.system_line(
            f"session naming set to {mode} — applies from the next completed turn "
            "of an unnamed session; the ledger and this session's turns are "
            "unchanged."
        )
        self.journal.log("ui.naming_set", mode=mode)
    def theme_command(self, argument: str) -> None:
        """/theme — show the palette in use, switch to a named one, or save.

        The bare form names the current palette and where it came from
        (builtin or the file that won the name). ``/theme <name>``
        resolves through the loader's own door —
        :func:`paa.tui.theme.resolve_theme` against the wiring's home, so
        a per-user ``themes/<name>.toml`` wins over a builtin exactly as
        the ``--theme`` flag's boot-time lookup does — and a name that
        does not resolve is the loader's own refusal, which lists every
        selectable name. The switch is live: the new palette is registered
        under the primary id, F2's pair member is re-registered for it,
        and the next frame renders through it. ``/theme save`` persists
        the choice as ``PAA_CHAT__THEME`` behind the same opt-in gate as
        ``/model save`` (issue #61's persistence half).
        """
        if argument == "save":
            self._save_theme_choice()
            return
        if not argument:
            self.system_line(
                f"theme: {self._data_theme.name} (from {self._data_theme.source}) — "
                "switch with /theme <name> (a builtin or a "
                "PAA_HOME/themes/<name>.toml override); /theme save "
                "persists the choice; F2 toggles high-contrast"
            )
            return
        try:
            data = resolve_theme(argument, home=self._wiring.home)
            # The seam re-parses every chat token with the renderer's own
            # grammar — the register below is where it refuses a
            # rich-only spelling (``bright_cyan``) the loader accepted.
            self.switch_theme(data)
        except ThemeError as exc:
            self.system_line(f"theme refused: {exc.message}")
            return
        self.system_line(
            f"theme set to {data.name} (from {data.source}) — rendered from "
            "the next frame; F2 now toggles high-contrast from here"
        )
        self.journal.log("ui.theme_set", theme=data.name, requested=argument)

    def switch_theme(self, data: Theme) -> None:
        """Register one data theme under the primary id and apply it.

        The construction-time pairing is re-created for the new selection:
        F2's member is the builtin high-contrast palette unless the new
        selection *is* high-contrast (then the default), exactly as at
        boot. Both registers happen before any state moves so a refusal
        from the seam leaves the app untouched.

        The ``theme`` reactive does not re-fire when the name does not
        change, and the switch reuses the two fixed ids, so the
        re-registration is applied by bouncing through the pair member:
        both hops activate real, registered themes and the app always
        lands on the newly selected palette.
        """
        f2_target = (
            DEFAULT_THEME
            if data.name == HIGH_CONTRAST_THEME.name
            else HIGH_CONTRAST_THEME
        )
        self.register_theme(chat_theme(data))
        self.register_theme(chat_theme_hc(f2_target))
        self._data_theme = data
        self.theme = HC_THEME_NAME if self.theme == CHAT_THEME_NAME else CHAT_THEME_NAME
        self.theme = CHAT_THEME_NAME

    def _save_theme_choice(self) -> None:
        """/theme save — persist the current palette as PAA_CHAT__THEME.

        The ``/model save`` shape exactly (issue #56): the write goes
        through :func:`paa.config.set_env_key` — one key, atomic, nothing
        else in the file touched — gated on the opt-in flag; the
        confirmation names the exact file written, the CWD ``.env`` the
        boot door reads on the next start. The key the boot door reads
        (:func:`paa.cli.chat.resolve_theme_option`) is the same one, so
        the very next ``paa chat`` starts on the saved palette unless a
        ``--theme`` flag overrides it.
        """
        if not self._wiring.settings.save_theme_choice:
            self.system_line(
                "theme persistence is opt-in: set PAA_CHAT__SAVE_THEME_CHOICE=1 "
                "(env or .env) and retry. Nothing was written."
            )
            return
        from pathlib import Path

        from paa.config import CHAT_THEME_ENV_KEY, set_env_key

        path = Path.cwd() / ".env"
        try:
            set_env_key(path, CHAT_THEME_ENV_KEY, self._data_theme.name)
        except OSError as exc:
            self.system_line(microcopy(ErrorKind.STORAGE, exc))
            return
        self.system_line(
            f"saved theme {self._data_theme.name} to {path} as "
            f"{CHAT_THEME_ENV_KEY} — the next `paa chat` boots with it"
        )
        self.journal.log(
            "ui.theme_saved",
            theme=self._data_theme.name,
            path=str(path),
        )

    async def show_doctor(self) -> None:
        """/doctor — the checks this surface can actually run, honestly labelled."""
        rows: list[tuple[str, str, str]] = [
            ("version", "✓", __version__),
            (
                "home",
                "✓" if self._wiring.home else "△",
                str(self._wiring.home) if self._wiring.home else "unset — logs ring-only",
            ),
            ("policy mode", "✓", self.policy_mode),
            (
                "session naming",
                "✓",
                f"{self._wiring.settings.session_naming} — auto titles unnamed sessions "
                "after their first turn; a name you set always wins (#62)",
            ),
        ]
        try:
            build_chat_model(self._wiring.settings)
            rows.append(
                ("model", "✓", f"{self._wiring.settings.model} resolves on the chat seam")
            )
        except (UnknownProviderError, ValueError) as exc:
            rows.append(("model", "✗", str(exc)))
        try:
            count = await self._wiring.ledger.count()
            rows.append(("ledger", "✓", f"reachable — {count} events"))
        except Exception as exc:
            rows.append(("ledger", "✗", f"unreachable — {exc}"))
        if self._wiring.signals is None:
            rows.append(
                ("cold lake", "△", "degraded — episodic recall off, turns still work")
            )
        else:
            rows.append(("cold lake", "✓", "signal repository available"))
        rows.append(("tui extra", "✓", "textual installed (the chat TUI is running)"))
        rows.append(
            ("full paa doctor", "△", "not in this build — lands with the CLI doctor task")
        )
        self.push_screen(DoctorModal(rows))
        self._wiring.resilient.reset()

    # -- read-only screen data ----------------------------------------------------

    async def session_events(self) -> list[LedgerEvent]:
        """The session lineage, in ledger order (the Ledger screen's source).

        The pre-session window is a read window, not an error: the utility
        screens are keyboard-reachable before the mount worker has created
        the session, and their refresh paths read unconditionally — so this
        returns the vacuous value instead of raising :attr:`session_id`'s
        ``PaaError`` into them. (``denial_log`` delegates here, which
        covers the policy screen the same way.)
        """
        if self._session_id is None:
            return []
        return await self._wiring.ledger.read_correlation(self.session_id)

    async def verify_chain(self) -> tuple[bool, list[str]]:
        """The cheap local hash-chain check (the badge's only source).

        Vacuously true before setup: nothing recorded yet, nothing to
        verify, nothing to fail — same reasoning as :meth:`session_events`.
        """
        if self._session_id is None:
            return (True, [])
        return await self._wiring.ledger.verify_chain(self.session_id)

    async def denial_log(self) -> list[LedgerEvent]:
        """Refusals on this session's lineage: recall fences + failed turns."""
        events = await self.session_events()
        denied: list[LedgerEvent] = []
        for event in events:
            if event.event_type is EventType.MEMORY_RECALL_CONSULTED:
                if event.payload.get("refused") is True:
                    denied.append(event)
            elif event.event_type is EventType.CHAT_TURN_FAILED:
                denied.append(event)
        return denied

    @staticmethod
    def denial_reason(event: LedgerEvent) -> str:
        """The rule that fired, from the payload (what + why is the payload's job)."""
        payload = event.payload
        reason = payload.get("refusal_reason") or payload.get("reason") or "policy refusal"
        return f"{event.event_type.value}: {reason}"

    async def memory_snapshot(self) -> tuple[str, str, str, list[Fact]]:
        """KPI strip, funnel, curator line, and the fact list — real numbers only.

        The query set lives on the wiring (one computation for both surfaces);
        the screen only formats what it shows.
        """
        return await self._wiring.memory_snapshot()

    async def open_fact_detail(self, fact: Fact) -> None:
        """The fact detail modal: fields + everything the substrate exposes."""
        repo = FactRepository(self._wiring.db)
        body_lines = [
            f"statement: {fact.statement}",
            f"confidence: {fact.confidence:.3f} (initial {fact.initial_confidence:.3f})",
            f"importance: {fact.importance:.2f} · domain: {fact.domain} · "
            f"cited: {fact.use_count}\u00d7",
            f"created: {fact.created_at:%Y-%m-%d %H:%M} · last served: "
            f"{fact.last_queried_at:%Y-%m-%d %H:%M}",
        ]
        if fact.source_signal_id:
            body_lines.append(f"source signal: {fact.source_signal_id}")
        lineage_lines: list[str] = []
        try:
            chain = await repo.supersession_chain(fact.id)
        except Exception:
            chain = []
        if chain:
            lineage_lines.append("supersession chain (oldest first):")
            lineage_lines.extend(f" ← {fid}" for fid in chain[:-1])
        if fact.source_signal_id:
            try:
                siblings = await repo.facts_by_source_signal(fact.source_signal_id)
                if siblings:
                    lineage_lines.append("facts from the same signal:")
                    lineage_lines.extend(
                        f" · {s.id[:12]}  {truncate_cells(s.statement, 60)}"
                        for s in siblings
                    )
            except Exception as exc:
                log.warning("chat_tui.sibling_facts_unavailable", error=str(exc))
        lineage_lines.append("ledger rows naming this fact:")
        try:
            epoch = datetime(1970, 1, 1, tzinfo=UTC)
            rows = await self._wiring.ledger.events_since(
                epoch,
                event_types=[
                    EventType.MEMORY_SIGNAL_EXTRACTED,
                    EventType.CHAT_TURN_COMPLETED,
                    EventType.TIER_DEMOTED,
                    EventType.TIER_ARCHIVED,
                ],
                limit=10_000,
            )
            named = 0
            for row in rows:
                if fact.id in self._event_fact_ids(row.payload):
                    lineage_lines.append(
                        f" · {row.event_type.value} v{row.state_version} "
                        f"(session {str(row.correlation_id)[:8]})"
                    )
                    named += 1
            if named == 0:
                lineage_lines.append(" · none in the scanned window (10k rows)")
        except Exception as exc:
            lineage_lines.append(f" · ledger scan failed: {exc}")
        self.push_screen(
            FactDetailModal(
                title=f"fact {fact.id[:12]}",
                body="\n".join(body_lines),
                lineage="\n".join(lineage_lines),
            )
        )

    @staticmethod
    def _event_fact_ids(payload: dict[str, Any]) -> set[str]:
        """Every fact id a payload names (scalar + list forms)."""
        ids: set[str] = set()
        scalar = payload.get("fact_id")
        if isinstance(scalar, str):
            ids.add(scalar)
        for key in ("facts_written", "fact_ids"):
            value = payload.get(key)
            if isinstance(value, list):
                ids.update(str(item) for item in value if isinstance(item, str))
        return ids

    # -- bound actions -------------------------------------------------------------

    def action_toggle_rail(self) -> None:
        chat = self.chat_screen
        if chat is None:
            return
        rail = chat.query_one("#rail", MemoryRail)
        rail.display = not rail.display
        self.journal.log("ui.rail", visible=rail.display)

    # -- screen actions --------------------------------------------------------
    #
    # The five key-bound screens carry the ``action_`` prefix their
    # bindings resolve through: a binding to "show_memory" needs an
    # ``action_show_memory`` method, and the bare names C4.4 shipped were
    # unreachable from the keyboard (the slash commands and the palette
    # called the methods directly, so only the keys were dead). Renamed
    # here so Ctrl+M / Ctrl+L / Ctrl+K / Ctrl+O / Ctrl+B all fire.

    def action_show_memory(self) -> None:
        self._show(MemoryScreen())

    def action_show_ledger(self) -> None:
        self._show(LedgerScreen())

    def action_show_policy(self) -> None:
        self._show(PolicyScreen())

    def action_show_console(self) -> None:
        """Ctrl+B / ``/console`` — the Loop Console (C8.5): loops, driven.

        The console is a screen of this app, not a sibling product: the
        same wiring, the same ledger, the same journal. Every mutating
        action it offers rides the surfaces that already decide — the
        five-gate installer, the pipeline registry — so the console adds
        a view, never an authority.
        """
        self._show(ConsoleScreen())

    def action_show_sessions(self) -> None:
        self._show(SessionsScreen())

    def show_log_drawer(self) -> None:
        """F12 — push the drawer; it renders the journal ring on its own mount.

        The ring fill lives in :meth:`LogDrawer.on_mount`: a pushed screen's
        children mount asynchronously, so querying ``#log-drawer`` here ran
        before compose and raised NoMatches out of the key binding.
        """
        self.push_screen(LogDrawer())

    def action_log_drawer(self) -> None:
        self.show_log_drawer()

    def action_toggle_theme(self) -> None:
        # F2 flips between the selected palette (registered under the
        # primary id) and the escape-hatch pair member — exactly the
        # pre-W9B-4 behaviour when the selection is the default.
        self.theme = HC_THEME_NAME if self.theme == CHAT_THEME_NAME else CHAT_THEME_NAME

    def action_escape(self) -> None:
        """Esc: stop the streaming turn, else climb back toward the chat."""
        if self._turn_task is not None and not self._turn_task.done():
            self._turn_task.cancel()
            return
        if isinstance(self.screen, ModalScreen):
            self.pop_screen()
        else:
            self.back_to_chat()

    async def action_quit(self) -> None:
        """Stop and await an active turn before closing the runtime."""
        await self._stop_turn()
        self.exit()
