"""Unified command table shared by the dashboard, chat TUI, and plain REPL.

Issue #320: the dashboard (``paa.tui.dispatcher``), the Textual chat app
(``paa.tui.chat.app``), and the plain fallback REPL (``paa.tui.chat.plain``)
previously kept three separate command tables with drifting help text and
different accepted spellings for the same verbs.

This module is the single source of truth for:

* the canonical verb name for every command across all three surfaces,
* the accepted alias spellings (for example ``q``/``:q``/``exit`` for ``quit``
  and ``r`` for ``refresh``),
* which surfaces expose each verb, and
* the help text rendered by each surface's help screen.

It imports only the Python standard library so ``paa chat --plain`` stays free
of Textual and minimal installs stay importable.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Final

__all__ = [
    "COMMANDS",
    "COMMANDS_BY_NAME",
    "QUIT_SPELLINGS",
    "CommandEntry",
    "Surface",
    "commands_for",
    "dashboard_help_lines",
    "resolve_command",
    "slash_help_map",
]


class Surface(str, enum.Enum):
    """The interactive terminal surfaces that accept user commands."""

    DASHBOARD = "dashboard"
    CHAT = "chat"
    PLAIN = "plain"


#: Canonical quit spellings in the exact order shown by dashboard help (#145).
#: The ``quit`` entry's aliases are derived from this one tuple, so help can
#: neither advertise a spelling the input refuses nor hide one it accepts.
QUIT_SPELLINGS: Final[tuple[str, ...]] = ("q", ":q", ":quit", "quit", "exit", "quit!")

#: The non-canonical quit spellings — exactly what dashboard help lists, minus
#: the canonical verb the entry already carries.
_QUIT_ALIASES: Final[tuple[str, ...]] = tuple(s for s in QUIT_SPELLINGS if s != "quit")

_ALL_SURFACES: Final[frozenset[Surface]] = frozenset(
    {Surface.DASHBOARD, Surface.CHAT, Surface.PLAIN}
)
_DASHBOARD_ONLY: Final[frozenset[Surface]] = frozenset({Surface.DASHBOARD})
_DASHBOARD_AND_CHAT: Final[frozenset[Surface]] = frozenset({Surface.DASHBOARD, Surface.CHAT})
_CHAT_AND_PLAIN: Final[frozenset[Surface]] = frozenset({Surface.CHAT, Surface.PLAIN})
_CHAT_ONLY: Final[frozenset[Surface]] = frozenset({Surface.CHAT})
_PLAIN_ONLY: Final[frozenset[Surface]] = frozenset({Surface.PLAIN})


@dataclass(frozen=True)
class CommandEntry:
    """One canonical command definition shared across interactive surfaces."""

    canonical: str
    summary: str
    surfaces: frozenset[Surface]
    usage: str = ""
    aliases: tuple[str, ...] = ()
    dashboard_label: str | None = None
    surface_usage: tuple[tuple[Surface, str], ...] = ()
    surface_help: tuple[tuple[Surface, str], ...] = ()

    @property
    def slash_name(self) -> str:
        """Canonical slash-prefixed spelling used on chat and plain surfaces."""
        return f"/{self.canonical}"

    def usage_for(self, surface: Surface) -> str:
        """Return the argument syntax shown for ``surface``."""
        for target, text in self.surface_usage:
            if target is surface:
                return text
        return self.usage

    def help_for(self, surface: Surface) -> str:
        """Return the help description shown on ``surface``."""
        for target, text in self.surface_help:
            if target is surface:
                return text
        return self.summary

    def dashboard_syntax(self) -> str:
        """Return the left-hand command label rendered in dashboard help."""
        if self.dashboard_label is not None:
            return self.dashboard_label
        usage = self.usage_for(Surface.DASHBOARD)
        return f"{self.canonical} {usage}".strip()


#: Single canonical command table. Ordering matches the chat palette / help
#: screen order for chat verbs, and is the dashboard help order for the
#: dashboard verbs (``new`` first, ``quit`` last) — no second order list.
COMMANDS: Final[tuple[CommandEntry, ...]] = (
    CommandEntry(
        canonical="new",
        usage="<goal|name>",
        summary="start a new task (dashboard) or session (chat)",
        surfaces=_ALL_SURFACES,
        surface_usage=(
            (Surface.DASHBOARD, "<goal>"),
            (Surface.CHAT, "[<name>]"),
            (Surface.PLAIN, "[<name>]"),
        ),
        surface_help=(
            (Surface.DASHBOARD, "submit a task and let the agent work"),
            (Surface.CHAT, "start a fresh session (optionally: /new <name>)"),
            (Surface.PLAIN, "start a fresh session (optionally: /new <name>)"),
        ),
    ),
    CommandEntry(
        canonical="drive",
        usage="<id>",
        summary="drive a queued task to completion right now",
        surfaces=_DASHBOARD_ONLY,
    ),
    CommandEntry(
        canonical="cancel",
        summary="abort the in-flight drive",
        surfaces=_DASHBOARD_ONLY,
    ),
    CommandEntry(
        canonical="status",
        usage="<id>",
        summary="show the projection of a lineage",
        surfaces=_DASHBOARD_ONLY,
    ),
    CommandEntry(
        canonical="rename",
        usage="[<name>]",
        summary="show, set, or change this session's name",
        surfaces=_CHAT_AND_PLAIN,
        surface_help=((Surface.PLAIN, "show, set, or change this session's name (#62)"),),
    ),
    CommandEntry(
        canonical="naming",
        usage="[manual|auto]",
        summary="show or set session naming: manual or auto (#62)",
        surfaces=_CHAT_AND_PLAIN,
    ),
    CommandEntry(
        canonical="sessions",
        summary="list sessions — switch, resume, archive",
        surfaces=_CHAT_AND_PLAIN,
        surface_help=((Surface.PLAIN, "list sessions (resume with --session next time)"),),
    ),
    CommandEntry(
        canonical="memory",
        summary="memory dashboard (Ctrl+M)",
        surfaces=_CHAT_AND_PLAIN,
        surface_help=((Surface.PLAIN, "memory snapshot — the substrate's own numbers"),),
    ),
    CommandEntry(
        canonical="ledger",
        usage="[<id>]",
        summary="walk the event chain for <id> or the current session",
        surfaces=_DASHBOARD_AND_CHAT,
        surface_usage=((Surface.DASHBOARD, "<id>"), (Surface.CHAT, "")),
        surface_help=(
            (Surface.DASHBOARD, "walk the event chain for <id>"),
            (Surface.CHAT, "this session's event chain (Ctrl+L)"),
        ),
    ),
    CommandEntry(
        canonical="gate",
        usage="<id> --approve|--reject",
        summary="clear or reject a human gate",
        surfaces=_DASHBOARD_ONLY,
    ),
    CommandEntry(
        canonical="policy",
        summary="grants and the denial log (Ctrl+K)",
        surfaces=_CHAT_AND_PLAIN,
        surface_help=(
            (Surface.PLAIN, "the policy in effect — mode, grants, session fence (#318)"),
        ),
    ),
    CommandEntry(
        canonical="console",
        summary="the Loop Console — registry, install, fork, conformance (Ctrl+B)",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="context",
        summary="the assembled context packet, verbatim",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="compact",
        summary="toggle compact density",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="details",
        usage="[full]",
        summary="diagnostics for the last turn (/details full: memory rail)",
        surfaces=_PLAIN_ONLY,
    ),
    CommandEntry(
        canonical="tasks",
        summary="open tasks on the ledger, newest first (#307)",
        surfaces=_CHAT_AND_PLAIN,
    ),
    CommandEntry(
        canonical="gates",
        summary="human gates waiting on an answer (#307)",
        surfaces=_CHAT_AND_PLAIN,
    ),
    CommandEntry(
        canonical="fork",
        summary="branch a session from a turn (not yet in this build)",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="export",
        usage="[<path>]",
        summary="write the transcript to a markdown file",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="agent",
        usage="<task>",
        summary="run one bounded coder-agent turn over this session (requires --workspace)",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="model",
        usage="[<name>|save]",
        summary="show or set the model; save persists it (opt-in)",
        surfaces=_CHAT_AND_PLAIN,
    ),
    CommandEntry(
        canonical="theme",
        usage="[<name>|save]",
        summary="show, set, or save the palette; save persists it (opt-in)",
        surfaces=_CHAT_ONLY,
    ),
    CommandEntry(
        canonical="doctor",
        summary="show which backends are live",
        surfaces=_DASHBOARD_AND_CHAT,
        surface_help=((Surface.CHAT, "chat-surface checks"),),
    ),
    CommandEntry(
        canonical="refresh",
        summary="refresh this snapshot",
        surfaces=_DASHBOARD_ONLY,
        aliases=("r",),
        dashboard_label="refresh / r",
    ),
    CommandEntry(
        canonical="help",
        summary="this message",
        surfaces=_ALL_SURFACES,
        aliases=("?", "h"),
        surface_help=(
            (Surface.CHAT, "list the slash commands (start with // to send a literal /)"),
            (Surface.PLAIN, "list the plain-mode slash commands"),
        ),
    ),
    CommandEntry(
        canonical="quit",
        summary="exit the dashboard",
        surfaces=_ALL_SURFACES,
        aliases=_QUIT_ALIASES,
        dashboard_label=" / ".join(QUIT_SPELLINGS),
        surface_help=(
            (Surface.CHAT, "leave paa chat"),
            (Surface.PLAIN, "leave paa chat"),
        ),
    ),
)

COMMANDS_BY_NAME: Final[dict[str, CommandEntry]] = {
    entry.canonical: entry for entry in COMMANDS
}

#: Alias/canonical lookup table per surface. Only accepts a single leading ``/``
#: (never ``//``, which chat reserves for literal slash-prefixed messages).
_LOOKUP_BY_SURFACE: Final[dict[Surface, dict[str, str]]] = {
    surface: {
        spelling: entry.canonical
        for entry in COMMANDS
        if surface in entry.surfaces
        for spelling in (entry.canonical, *entry.aliases)
    }
    for surface in Surface
}


def commands_for(surface: Surface) -> tuple[CommandEntry, ...]:
    """Return all canonical command entries supported on ``surface``."""
    return tuple(entry for entry in COMMANDS if surface in entry.surfaces)


def resolve_command(token: str, surface: Surface) -> str | None:
    """Resolve a bare or single-slash command token to its canonical verb.

    Returns ``None`` if ``token`` is not a known command or alias on
    ``surface``. Double-slash tokens (``//...``) are never treated as commands.
    """
    head = token.strip().lower()
    if not head or head.startswith("//"):
        return None
    if head.startswith("/"):
        head = head[1:]
    return _LOOKUP_BY_SURFACE[surface].get(head)


def slash_help_map(surface: Surface) -> dict[str, str]:
    """Build the ``{"/name": "help text"}`` mapping for ``surface``."""
    return {
        entry.slash_name: entry.help_for(surface)
        for entry in commands_for(surface)
    }


def dashboard_help_lines() -> list[str]:
    """Generate the dashboard help panel lines from :data:`COMMANDS`.

    The dashboard verbs render in the table's own order (``quit`` last, which
    the lines around it rely on), which is the order the COMMANDS comment
    promises and ``tests/tui/test_commands.py`` pins.
    """
    entries = commands_for(Surface.DASHBOARD)
    lines: list[str] = [
        "paa dashboard — command reference",
        "",
    ]
    for entry in entries:
        syntax = entry.dashboard_syntax()
        desc = entry.help_for(Surface.DASHBOARD)
        if entry.canonical == "gate":
            lines.append(f"{syntax}   {desc}")
        elif entry.canonical == "quit":
            lines.append(
                "dashboard refreshes after each command; status/ledger accept historical IDs"
            )
            lines.append(f"{syntax}   {desc}")
            lines.append("press Enter to submit a command; Ctrl+D also leaves")
        else:
            lines.append(f"{syntax:<20}{desc}")
        if entry.canonical == "cancel":
            lines.append("Ctrl+C              aborts the in-flight drive; at the prompt it quits")
    lines.extend(
        [
            "",
            "Shared verbs also accept a leading '/' (e.g. /new, /ledger, /doctor, /help, /quit).",
            "Tip: ``ledger`` shows every event in chronological order — that's the "
            "'explain why' view.",
        ]
    )
    return lines
