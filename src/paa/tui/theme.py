"""Themes as data — the TUI's semantic colour tokens, declared and loaded.

Polish roadmap §2 (``docs/plans/2026-11-27-polish-roadmap.md``) states the
design: themes are a *rendering* concern. A theme is a mapping from the
existing semantic tokens — the chat TUI's theme variables
(:mod:`paa.tui.chat.theme`) and the dashboard's phase/chrome colours
(:mod:`paa.tui.dashboard`) — to colours, **declared as data** and loaded
like overlays (:mod:`paa.pipelines.overlay`): TOML, validated at load, a
named refusal for every refusal path. Only the loader's *shape* is the
reuse — tighten-only has no meaning for colours, so no widening rule
exists here; a theme may set any token to any renderable colour.

The boundary, in the roadmap's own words: "no theme may change *what is
shown*, only how it renders — a theme that could hide a verdict is a
policy change smuggled in as cosmetics." Made mechanical here:

* the token inventory (:data:`TOKEN_KINDS`) is closed and carries only
  colour slots — there is no layout, verbosity or content field to set;
* every key a theme file carries is validated against that inventory —
  an unknown key refuses at load, naming the file and the key;
* every value is validated against the renderer that will draw it, with
  the attributes that could *suppress* rendering (``conceal``, ``blink``,
  ``strike``, ``reverse``), backgrounds and hyperlinks refused — a value
  that rich cannot render refuses at load, never renders wrong;
* :class:`Theme` itself exposes exactly three fields — a name, where it
  came from, and the frozen colour mapping. The model cannot carry a
  policy even if a loader bug let one through.

Token naming: after what the token *means* (``chat.denial`` is the
policy-denial colour), never after its value — a theme that re-maps
``chat.denial`` to blue must not read as a lie in the source.

The two token kinds name the renderer that validates them:

``text``
    A rich style: one optional colour plus the safe text attributes
    (``bold``, ``dim``, ``italic``, ``underline``). Rich cannot parse
    alpha colours at all, so a text colour is opaque by construction —
    translucency cannot make text invisible.

``surface``
    A Textual background colour: named, ``#rgb``, ``#rrggbb``,
    ``#rrggbbaa``, ``rgb(..)`` or ``rgba(..)`` — alpha allowed because
    Textual *composites* translucent surfaces (that is what the rail
    wash is). No attributes: a surface is one colour, not a style.

The three builtin themes ship as complete data tables:

``default``
    Exactly the literals the surfaces hardcoded before this module
    existed — pinned by ``tests/tui/test_theme.py``'s regression pin,
    so "default" is *visually identical to before* is a tested claim,
    not a hope.

``high-contrast``
    Maximum separation: the chat accents at today's F2 high-contrast
    spellings, the dashboard on the ANSI bright set with every ``dim``
    removed (dimming is the readability problem high contrast exists to
    fix, so the de-emphasis tiers collapse to legible greys).

``light``
    For light terminals: every hue re-picked dark and saturated enough
    to read on a white background, as truecolour so the terminal's
    palette cannot wash it out — the ANSI named colours the dashboard
    used by default are palette-rendered, and several (``white`` text,
    ``bright_green``) are near-invisible on light terminals.

This module imports neither Textual nor any TUI widget: a theme is pure
data, so the CLI door can resolve ``--theme`` before the runtime is
built (and on an install without the ``[tui]`` extra) exactly the way
the overlay loader validates an overlay before any pipeline code runs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Literal

from paa.core.errors import PaaError

__all__ = [
    "BUILTIN_THEMES",
    "BUILTIN_THEME_NAMES",
    "DEFAULT_THEME",
    "HIGH_CONTRAST_THEME",
    "LIGHT_THEME",
    "THEMES_DIR_NAME",
    "TOKEN_KINDS",
    "Theme",
    "ThemeError",
]

#: Which renderer validates a token's value (see the module docstring).
TokenKind = Literal["text", "surface"]

#: The closed token inventory: semantic token → the renderer that draws it.
#: This table *is* the theme vocabulary — the loader refuses any key not
#: in it, and a kind other than the two above is a bug in this file.
TOKEN_KINDS: Final[Mapping[str, TokenKind]] = MappingProxyType(
    {
        # -- the chat TUI's semantic variables (SPEC 2 §3.2's palette) ------
        "chat.memory": "text",  # memory / cognition (cyan family)
        "chat.trust": "text",  # trust / ledger (amber family)
        "chat.denial": "text",  # policy denial + failure only (red family)
        "chat.session": "text",  # session / isolation (violet family)
        "chat.success": "text",  # success (green family)
        "chat.muted": "text",  # dim system lines (a colour, not $dim —
        # Textual's dim filter crashes on terminal-default foregrounds)
        "chat.surface": "surface",  # the rail/prompt wash (translucent)
        # -- the dashboard's task-phase colours ----------------------------
        "dashboard.phase.created": "text",
        "dashboard.phase.queued": "text",
        "dashboard.phase.hydrating": "text",
        "dashboard.phase.planning": "text",
        "dashboard.phase.policy_review": "text",
        "dashboard.phase.executing": "text",
        "dashboard.phase.validating": "text",
        "dashboard.phase.awaiting_human": "text",
        "dashboard.phase.committed": "text",
        "dashboard.phase.failed": "text",
        "dashboard.phase.blocked": "text",
        "dashboard.phase.rolled_back": "text",
        "dashboard.phase.abandoned": "text",
        "dashboard.phase.unknown": "text",  # a phase off the enum
        # -- the dashboard's chrome -----------------------------------------
        "dashboard.border": "text",  # panel borders
        "dashboard.header": "text",  # the live-dashboard title line
        "dashboard.accent": "text",  # the doctor's component column
        "dashboard.text": "text",  # plain body text
        "dashboard.muted": "text",  # de-emphasised system lines
        "dashboard.hint": "text",  # the one-line operator hint
        "dashboard.empty": "text",  # empty-state placeholders
        "dashboard.outcome.ok": "text",  # a side effect that succeeded
        "dashboard.outcome.pending": "text",  # ran, but not to a green phase
        "dashboard.error": "text",  # command errors
        "dashboard.success": "text",  # the echoed command confirmation
    }
)

#: Where per-user theme files live, relative to ``PAA_HOME``.
THEMES_DIR_NAME: Final = "themes"


class ThemeError(PaaError):
    """A theme cannot be loaded or resolved: malformed, unknown, off-vocabulary.

    Raised at load time — before any surface the theme would colour has
    rendered — mirroring :class:`paa.pipelines.overlay.OverlayError`'s
    cheap-failure contract. A theme is not a pipeline (no wire code, no
    tighten rule); only the loader's *shape* is the reuse.
    """


@dataclass(frozen=True, slots=True)
class Theme:
    """One complete, validated theme: every inventory token → a colour.

    Frozen and complete by construction: :meth:`__post_init__` freezes the
    mapping and refuses a token set that is not exactly the inventory, so
    a theme that drifts after load or carries a key outside the colour
    vocabulary cannot exist. The three fields are the whole object — the
    boundary test pins that there is no layout, verbosity or content
    field to set.
    """

    #: The theme's name — what ``--theme <name>`` selected.
    name: str
    #: Where it came from: ``"builtin"`` or the file path it was loaded from.
    source: str
    #: Every inventory token → its colour string, frozen.
    colours: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        frozen = MappingProxyType(dict(self.colours))
        object.__setattr__(self, "colours", frozen)
        unknown = sorted(set(frozen) - set(TOKEN_KINDS))
        if unknown:
            raise ThemeError(
                f"theme {self.name!r} carries tokens {unknown!r} outside the "
                "token inventory — a theme may only set colour tokens",
            )
        missing = sorted(set(TOKEN_KINDS) - set(frozen))
        if missing:
            raise ThemeError(
                f"theme {self.name!r} does not set {missing!r} — a theme is a "
                "complete mapping; copy a builtin and edit it",
            )

    def colour(self, token: str) -> str:
        """The colour for one semantic token.

        The only read surface: widgets ask for a token by meaning and get
        a colour string their renderer accepts. An unknown token is a
        programming error in the *caller* (the inventory is closed), so it
        refuses loudly rather than returning a default that would render
        as if nothing were wrong.
        """
        try:
            return self.colours[token]
        except KeyError:
            raise ThemeError(
                f"token {token!r} is not in the theme inventory — name "
                "colours after what they mean (see paa/tui/theme.py)",
            ) from None


def _theme(name: str, table: dict[str, str]) -> Theme:
    """Build one builtin theme; the tables below are the shipped data."""
    return Theme(name=name, source="builtin", colours=table)


#: The shipped default — **exactly** the literals the surfaces hardcoded
#: before themes existed (the regression pin in ``tests/tui/test_theme.py``
#: copies the pre-change literals and asserts equality). ``chat.surface``
#: is today's ``rgba(200, 200, 200, 0.06)`` in Textual's hex8 spelling.
DEFAULT_THEME: Final[Theme] = _theme(
    "default",
    {
        # chat — the dark variant's literals from paa/tui/chat/theme.py
        "chat.memory": "#31d0e0",
        "chat.trust": "#e0a458",
        "chat.denial": "#e05252",
        "chat.session": "#b08ce8",
        "chat.success": "#5ec46a",
        "chat.muted": "#8b8b94",
        "chat.surface": "#c8c8c80f",
        # dashboard phases — _phase_colour's literals
        "dashboard.phase.created": "dim",
        "dashboard.phase.queued": "cyan",
        "dashboard.phase.hydrating": "cyan",
        "dashboard.phase.planning": "yellow",
        "dashboard.phase.policy_review": "yellow",
        "dashboard.phase.executing": "green",
        "dashboard.phase.validating": "green",
        "dashboard.phase.awaiting_human": "magenta",
        "dashboard.phase.committed": "bright_green",
        "dashboard.phase.failed": "red",
        "dashboard.phase.blocked": "bold red",
        "dashboard.phase.rolled_back": "red",
        "dashboard.phase.abandoned": "dim red",
        "dashboard.phase.unknown": "white",
        # dashboard chrome
        "dashboard.border": "cyan",
        "dashboard.header": "bold cyan",
        "dashboard.accent": "cyan",
        "dashboard.text": "white",
        "dashboard.muted": "dim",
        "dashboard.hint": "yellow",
        "dashboard.empty": "dim italic",
        "dashboard.outcome.ok": "green",
        "dashboard.outcome.pending": "yellow",
        "dashboard.error": "red",
        "dashboard.success": "green",
    },
)

#: The high-contrast builtin — maximum separation between every state and
#: the background: the chat accents at the F2 variant's lighter spellings,
#: the dashboard on the ANSI bright set with every ``dim`` removed.
HIGH_CONTRAST_THEME: Final[Theme] = _theme(
    "high-contrast",
    {
        # chat — the HC variant's literals from paa/tui/chat/theme.py
        "chat.memory": "#5ce4f0",
        "chat.trust": "#f2c078",
        "chat.denial": "#ff7b7b",
        "chat.session": "#c9a8f5",
        "chat.success": "#7fe08a",
        "chat.muted": "#a8a8b2",
        "chat.surface": "#7f7f7f14",
        # dashboard phases — brights; the dim tiers collapse to legible
        # greys because dimming is what high contrast exists to undo
        "dashboard.phase.created": "bright_black",
        "dashboard.phase.queued": "bright_cyan",
        "dashboard.phase.hydrating": "bright_cyan",
        "dashboard.phase.planning": "bright_yellow",
        "dashboard.phase.policy_review": "bright_yellow",
        "dashboard.phase.executing": "bright_green",
        "dashboard.phase.validating": "bright_green",
        "dashboard.phase.awaiting_human": "bright_magenta",
        "dashboard.phase.committed": "bold bright_green",
        "dashboard.phase.failed": "bright_red",
        "dashboard.phase.blocked": "bold bright_red",
        "dashboard.phase.rolled_back": "bright_red",
        "dashboard.phase.abandoned": "bright_red",
        "dashboard.phase.unknown": "bright_white",
        # dashboard chrome
        "dashboard.border": "bright_cyan",
        "dashboard.header": "bold bright_cyan",
        "dashboard.accent": "bright_cyan",
        "dashboard.text": "bright_white",
        "dashboard.muted": "bright_black",
        "dashboard.hint": "bright_yellow",
        "dashboard.empty": "bright_black italic",
        "dashboard.outcome.ok": "bright_green",
        "dashboard.outcome.pending": "bright_yellow",
        "dashboard.error": "bright_red",
        "dashboard.success": "bright_green",
    },
)

#: The light builtin — for light terminals: dark, saturated hues as
#: truecolour so the terminal palette cannot wash them out (the default's
#: ``white`` body text and ``bright_green`` committed phase are
#: near-invisible on white; every family keeps its hue).
LIGHT_THEME: Final[Theme] = _theme(
    "light",
    {
        # chat — the same semantic hues, darkened for a white background
        "chat.memory": "#0e7a86",
        "chat.trust": "#a16207",
        "chat.denial": "#b91c1c",
        "chat.session": "#6d28d9",
        "chat.success": "#15803d",
        "chat.muted": "#5c5c66",
        "chat.surface": "#0000000f",  # a dark wash on a light terminal
        # dashboard phases — truecolour, one dark hue per family
        "dashboard.phase.created": "#6b7280",
        "dashboard.phase.queued": "#0e7a86",
        "dashboard.phase.hydrating": "#0e7a86",
        "dashboard.phase.planning": "#a16207",
        "dashboard.phase.policy_review": "#a16207",
        "dashboard.phase.executing": "#15803d",
        "dashboard.phase.validating": "#15803d",
        "dashboard.phase.awaiting_human": "#6d28d9",
        "dashboard.phase.committed": "#14532d",
        "dashboard.phase.failed": "#b91c1c",
        "dashboard.phase.blocked": "bold #b91c1c",
        "dashboard.phase.rolled_back": "#b91c1c",
        "dashboard.phase.abandoned": "dim #b91c1c",
        "dashboard.phase.unknown": "#24292f",
        # dashboard chrome
        "dashboard.border": "#0e7a86",
        "dashboard.header": "bold #0e7a86",
        "dashboard.accent": "#0e7a86",
        "dashboard.text": "#24292f",
        "dashboard.muted": "#6b7280",
        "dashboard.hint": "#a16207",
        "dashboard.empty": "dim italic",
        "dashboard.outcome.ok": "#15803d",
        "dashboard.outcome.pending": "#a16207",
        "dashboard.error": "#b91c1c",
        "dashboard.success": "#15803d",
    },
)

#: The builtin set, by name — the small shipped palette the roadmap names
#: (default, high-contrast, light). A per-user file with a builtin's name
#: overrides it (see :func:`resolve_theme` for the precedence decision).
BUILTIN_THEMES: Final[Mapping[str, Theme]] = MappingProxyType(
    {
        DEFAULT_THEME.name: DEFAULT_THEME,
        HIGH_CONTRAST_THEME.name: HIGH_CONTRAST_THEME,
        LIGHT_THEME.name: LIGHT_THEME,
    }
)

#: The builtin names in their documented order (refusal messages read
#: this, so the order is stable and hand-chosen, not dict-iteration luck).
BUILTIN_THEME_NAMES: Final[tuple[str, ...]] = (
    DEFAULT_THEME.name,
    HIGH_CONTRAST_THEME.name,
    LIGHT_THEME.name,
)
