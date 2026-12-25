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

The #61 additions (each still a complete table, every family kept — only
the rendering moves, never what is shown):

``dracula``
    A vivid dark palette: saturated accents against a deep background —
    the loudest version of the default's terminal assumption.

``paper``
    The second light palette: ink on warm paper — the same families as
    ``light`` shifted to their warm, earthy end (teal over cyan, amber
    over gold, olive over green).

``solarized-dark``
    The Solarized palette on its dark base: muted, low-glare accents —
    Solarized's own design goal is contrast against its base tones, not
    extra hue separation.

This module imports neither Textual nor any TUI widget: a theme is pure
data, so the CLI door can resolve ``--theme`` before the runtime is
built (and on an install without the ``[tui]`` extra) exactly the way
the overlay loader validates an overlay before any pipeline code runs.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Final, Literal

from rich.errors import StyleSyntaxError
from rich.style import Style

from paa.core.errors import PaaError

__all__ = [
    "BUILTIN_THEMES",
    "BUILTIN_THEME_NAMES",
    "DEFAULT_THEME",
    "DRACULA_THEME",
    "HIGH_CONTRAST_THEME",
    "LIGHT_THEME",
    "PAPER_THEME",
    "SOLARIZED_DARK_THEME",
    "THEMES_DIR_NAME",
    "TOKEN_KINDS",
    "Theme",
    "ThemeError",
    "load_theme",
    "resolve_theme",
    "theme_names",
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

#: The paper builtin — the second light palette: ink on warm paper.
#: The same semantic hue families as ``light``, each shifted to the warm,
#: earthy end of its family (teal over cyan, amber over gold, olive over
#: green), for operators who read ``light`` as cold. The doctrine is the
#: module's own: the families — and therefore the meanings — are
#: identical to every other builtin; only the temperature moved.
PAPER_THEME: Final[Theme] = _theme(
    "paper",
    {
        # chat — the same families, warmed, darkened for a white background
        "chat.memory": "#0f766e",
        "chat.trust": "#b45309",
        "chat.denial": "#9f1239",
        "chat.session": "#6b21a8",
        "chat.success": "#3f6212",
        "chat.muted": "#57534e",
        "chat.surface": "#0000000f",  # a dark wash on a light terminal
        # dashboard phases — truecolour, one dark warm hue per family
        "dashboard.phase.created": "#57534e",
        "dashboard.phase.queued": "#0f766e",
        "dashboard.phase.hydrating": "#0f766e",
        "dashboard.phase.planning": "#b45309",
        "dashboard.phase.policy_review": "#b45309",
        "dashboard.phase.executing": "#3f6212",
        "dashboard.phase.validating": "#3f6212",
        "dashboard.phase.awaiting_human": "#6b21a8",
        "dashboard.phase.committed": "bold #3f6212",
        "dashboard.phase.failed": "#9f1239",
        "dashboard.phase.blocked": "bold #9f1239",
        "dashboard.phase.rolled_back": "#9f1239",
        "dashboard.phase.abandoned": "dim #9f1239",
        "dashboard.phase.unknown": "#292524",
        # dashboard chrome
        "dashboard.border": "#0f766e",
        "dashboard.header": "bold #0f766e",
        "dashboard.accent": "#0f766e",
        "dashboard.text": "#292524",
        "dashboard.muted": "#57534e",
        "dashboard.hint": "#b45309",
        "dashboard.empty": "dim italic",
        "dashboard.outcome.ok": "#3f6212",
        "dashboard.outcome.pending": "#b45309",
        "dashboard.error": "#9f1239",
        "dashboard.success": "#3f6212",
    },
)

#: The solarized-dark builtin — the Solarized palette on its dark base:
#: muted, low-glare accents for the same terminal assumption the default
#: makes (issue #61's "more themes" ask). Hue families unchanged — memory
#: stays cyan, trust yellow, denial red, session violet, success green —
#: Solarized's own design goal is contrast against its base tones, not
#: extra hue separation, so the glyphs still carry the meaning alone.
SOLARIZED_DARK_THEME: Final[Theme] = _theme(
    "solarized-dark",
    {
        # chat — Solarized's hues, every family kept
        "chat.memory": "#2aa198",
        "chat.trust": "#b58900",
        "chat.denial": "#dc322f",
        "chat.session": "#6c71c4",
        "chat.success": "#859900",
        "chat.muted": "#586e75",
        "chat.surface": "#eee8d50f",  # base2's warm wash, translucent
        # dashboard phases — one Solarized hue per family
        "dashboard.phase.created": "#586e75",
        "dashboard.phase.queued": "#2aa198",
        "dashboard.phase.hydrating": "#2aa198",
        "dashboard.phase.planning": "#b58900",
        "dashboard.phase.policy_review": "#b58900",
        "dashboard.phase.executing": "#859900",
        "dashboard.phase.validating": "#859900",
        "dashboard.phase.awaiting_human": "#6c71c4",
        "dashboard.phase.committed": "bold #859900",
        "dashboard.phase.failed": "#dc322f",
        "dashboard.phase.blocked": "bold #dc322f",
        "dashboard.phase.rolled_back": "#dc322f",
        "dashboard.phase.abandoned": "dim #dc322f",
        "dashboard.phase.unknown": "#93a1a1",
        # dashboard chrome
        "dashboard.border": "#2aa198",
        "dashboard.header": "bold #2aa198",
        "dashboard.accent": "#2aa198",
        "dashboard.text": "#93a1a1",
        "dashboard.muted": "#586e75",
        "dashboard.hint": "#b58900",
        "dashboard.empty": "dim italic",
        "dashboard.outcome.ok": "#859900",
        "dashboard.outcome.pending": "#b58900",
        "dashboard.error": "#dc322f",
        "dashboard.success": "#859900",
    },
)

#: The dracula builtin — a vivid dark palette: saturated accents against
#: a deep background, for operators who want the *loudest* version of the
#: default's terminal assumption. Families unchanged (cyan/orange/red/
#: purple/green); nothing about what is shown moves — only how it reads.
DRACULA_THEME: Final[Theme] = _theme(
    "dracula",
    {
        # chat — Dracula's hues, every family kept
        "chat.memory": "#8be9fd",
        "chat.trust": "#ffb86c",
        "chat.denial": "#ff5555",
        "chat.session": "#bd93f9",
        "chat.success": "#50fa7b",
        "chat.muted": "#6272a4",
        "chat.surface": "#f8f8f20f",  # the foreground's own light wash
        # dashboard phases — one Dracula hue per family
        "dashboard.phase.created": "#6272a4",
        "dashboard.phase.queued": "#8be9fd",
        "dashboard.phase.hydrating": "#8be9fd",
        "dashboard.phase.planning": "#ffb86c",
        "dashboard.phase.policy_review": "#ffb86c",
        "dashboard.phase.executing": "#50fa7b",
        "dashboard.phase.validating": "#50fa7b",
        "dashboard.phase.awaiting_human": "#bd93f9",
        "dashboard.phase.committed": "bold #50fa7b",
        "dashboard.phase.failed": "#ff5555",
        "dashboard.phase.blocked": "bold #ff5555",
        "dashboard.phase.rolled_back": "#ff5555",
        "dashboard.phase.abandoned": "dim #ff5555",
        "dashboard.phase.unknown": "#f8f8f2",
        # dashboard chrome
        "dashboard.border": "#8be9fd",
        "dashboard.header": "bold #8be9fd",
        "dashboard.accent": "#8be9fd",
        "dashboard.text": "#f8f8f2",
        "dashboard.muted": "#6272a4",
        "dashboard.hint": "#ffb86c",
        "dashboard.empty": "dim italic",
        "dashboard.outcome.ok": "#50fa7b",
        "dashboard.outcome.pending": "#ffb86c",
        "dashboard.error": "#ff5555",
        "dashboard.success": "#50fa7b",
    },
)

#: The builtin set, by name — the shipped palette the roadmap named
#: (default, high-contrast, light) plus the #61 additions (dracula, paper,
#: solarized-dark). A per-user file with a builtin's name
#: overrides it (see :func:`resolve_theme` for the precedence decision).
BUILTIN_THEMES: Final[Mapping[str, Theme]] = MappingProxyType(
    {
        DEFAULT_THEME.name: DEFAULT_THEME,
        HIGH_CONTRAST_THEME.name: HIGH_CONTRAST_THEME,
        LIGHT_THEME.name: LIGHT_THEME,
        DRACULA_THEME.name: DRACULA_THEME,
        PAPER_THEME.name: PAPER_THEME,
        SOLARIZED_DARK_THEME.name: SOLARIZED_DARK_THEME,
    }
)

#: The builtin names in their documented order (refusal messages read
#: this, so the order is stable and hand-chosen, not dict-iteration luck).
#: The three shipped first, then the #61 additions alphabetically.
BUILTIN_THEME_NAMES: Final[tuple[str, ...]] = (
    DEFAULT_THEME.name,
    HIGH_CONTRAST_THEME.name,
    LIGHT_THEME.name,
    DRACULA_THEME.name,
    PAPER_THEME.name,
    SOLARIZED_DARK_THEME.name,
)


# ---------------------------------------------------------------------------
# Value validation — one rule per token kind, each naming what was refused
# ---------------------------------------------------------------------------

#: The rich style attributes a ``text`` token may NOT carry, each for a
#: named reason: ``conceal``/``blink``/``strike``/``reverse`` can suppress
#: or distort the rendering (the roadmap's "a theme that could hide a
#: verdict" — made mechanical), ``bgcolor`` is a new rendering concept no
#: token has today, ``link`` injects content, and ``frame``/``encircle``/
#: ``overline``/``underline2``/``blink2`` are chrome effects with no
#: semantic home. Rich cannot parse alpha colours at all, so a text
#: colour is opaque by construction — translucency cannot make text
#: invisible. The safe set is rich's remainder: bold, dim, italic,
#: underline, and one optional colour.
_FORBIDDEN_TEXT_ATTRIBUTES: Final[tuple[str, ...]] = (
    "bgcolor",
    "conceal",
    "blink",
    "blink2",
    "strike",
    "reverse",
    "link",
    "overline",
    "underline2",
    "encircle",
    "frame",
)

#: The surface grammar, spelled here because the surface's renderer is
#: Textual and this module must not import it: hex3, hex6, hex8 (alpha),
#: ``rgb()`` and ``rgba()`` — every spelling Textual's colour parser
#: accepts that is also unambiguous. No names and no attributes: a
#: surface is one colour, and names would need Textual's own table.
_SURFACE_COLOUR_RE: Final[re.Pattern[str]] = re.compile(
    r"(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|rgb\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*\)"
    r"|rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,"
    r"\s*(\d*\.?\d+)\s*\))"
)


def _validate_text_value(token: str, value: str, origin: str) -> None:
    """A text token must be a rich style of colour + safe attributes.

    Rich is the renderer every text token ultimately reaches (the chat
    widgets convert theme variables to rich styles), so its parser is
    the grammar's floor; the attribute check above it is the boundary.
    """
    try:
        style = Style.parse(value)
    except StyleSyntaxError as exc:
        raise ThemeError(
            f"{origin}: theme token {token!r} value {value!r} is not a "
            f"colour rich can render ({exc})",
            key=token,
        ) from exc
    carried = {
        name for name in _FORBIDDEN_TEXT_ATTRIBUTES if getattr(style, name) is not None
    }
    if carried:
        # Named per attribute: the refusal tells the operator exactly
        # which word to remove, and why the word is not theirs to set.
        raise ThemeError(
            f"{origin}: theme token {token!r} value {value!r} carries "
            f"{sorted(carried)!r} — a theme maps tokens to colours; "
            "attributes that can hide or re-shape what is shown "
            "(conceal, blink, …), backgrounds and links are refused",
            key=token,
        )


def _validate_surface_value(token: str, value: str, origin: str) -> None:
    """A surface token must be one Textual colour (alpha allowed)."""
    match = _SURFACE_COLOUR_RE.fullmatch(value.strip())
    if match is None:
        raise ThemeError(
            f"{origin}: theme token {token!r} value {value!r} is not a "
            "surface colour — hex (#rgb, #rrggbb, #rrggbbaa), rgb(..) or "
            "rgba(..); a surface is one colour, no attributes",
            key=token,
        )
    numbers = [group for group in match.groups() if group is not None]
    # Three captured groups = rgb (channels only); four = rgba (channels
    # + alpha); hex spellings capture none. The ranges differ per part,
    # so the check reads the shape, not the last element blindly.
    if len(numbers) == 4:
        channels, alpha = numbers[:3], numbers[3]
    else:
        channels, alpha = numbers, None
    if any(int(channel) > 255 for channel in channels) or (
        alpha is not None and float(alpha) > 1.0
    ):
        # rgb channels are 0-255; the rgba alpha is 0-1. A value outside
        # its range is a typo (alpha 1.5, channel 300), not a colour.
        raise ThemeError(
            f"{origin}: theme token {token!r} value {value!r} is out of "
            "range — rgb channels are 0-255 and the rgba alpha is 0-1",
            key=token,
        )


def _validate_value(token: str, value: object, origin: str) -> str:
    """Validate one token's value against its kind; return it as a str."""
    if not isinstance(value, str):
        if isinstance(value, Mapping):
            # A quoted key followed by a dot ("chat.memory".x = 1) nests
            # a table under a *known* token — the loader's caller cannot
            # reach this from the unknown-key path, so it is defensive.
            raise ThemeError(
                f"{origin}: theme token {token!r} is a table, not a "
                "colour — dotted token keys must be quoted "
                '("chat.memory = …" nests; write "chat.memory" = …)',
                key=token,
            )
        raise ThemeError(
            f"{origin}: theme token {token!r} must be a colour string, "
            f"got {type(value).__name__}",
            key=token,
        )
    kind = TOKEN_KINDS[token]
    if kind == "text":
        _validate_text_value(token, value, origin)
    else:
        _validate_surface_value(token, value, origin)
    return value


# ---------------------------------------------------------------------------
# The loader — the overlay loader's shape: parse, validate, refuse by name
# ---------------------------------------------------------------------------

#: The closed section set a theme file may carry. One section today; a
#: new section is a vocabulary decision that must be made here, loudly.
_THEME_SECTIONS: Final[frozenset[str]] = frozenset({"theme"})

#: A theme name is a bare file name — a name shaped like a path would
#: walk the filesystem from ``PAA_HOME/themes/`` (the fork name's rule).
_THEME_NAME_RE: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


def load_theme(source: str | Path, *, name: str | None = None) -> Theme:
    """Parse and validate one theme file, over the default's baseline.

    ``source`` is the TOML text or a path to it; ``name`` defaults to the
    path's stem and is required for a text source. The file may set any
    subset of the inventory — unset tokens keep :data:`DEFAULT_THEME`'s
    values, the same partial-set shape the overlay loader gives ``[params]``
    (a fork restates a whole declaration; a tweak sets one token).

    Every refusal path names the file and the key: unreadable, not UTF-8,
    not TOML, a section outside ``[theme]``, a key outside the inventory,
    a value its renderer cannot draw or that carries a hide-capable
    attribute. All of them fire **before any surface has rendered**.
    """
    if isinstance(source, Path):
        origin = str(source)
        resolved_name: str | None = name if name is not None else source.stem
        try:
            text = source.read_text(encoding="utf-8")
        except OSError as exc:
            raise ThemeError(f"theme file unreadable: {exc}") from exc
        except UnicodeDecodeError as exc:
            raise ThemeError(f"theme file is not valid UTF-8: {exc}") from exc
    else:
        origin = "<theme text>"
        resolved_name = name
        text = source
    if resolved_name is None:
        raise ThemeError("a theme loaded from text needs a name= argument")
    try:
        parsed: dict[str, object] = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ThemeError(f"{origin}: theme is not valid TOML: {exc}") from exc

    unknown_sections = set(parsed) - _THEME_SECTIONS
    if unknown_sections:
        raise ThemeError(
            f"{origin}: theme carries sections {sorted(unknown_sections)!r} "
            f"outside the theme vocabulary {sorted(_THEME_SECTIONS)!r}"
        )
    section = parsed.get("theme", {})
    if not isinstance(section, Mapping):
        raise ThemeError(f"{origin}: theme section [theme] must be a table")

    colours: dict[str, str] = {}
    for key, value in section.items():
        if key not in TOKEN_KINDS:
            if isinstance(value, Mapping):
                # A bare dotted key nests a table, so the unknown key is
                # the first path segment — the most likely TOML mistake,
                # and the refusal names the fix rather than the symptom.
                raise ThemeError(
                    f"{origin}: theme token {key!r} is a table, not a "
                    "colour — dotted token keys must be quoted "
                    '("chat.memory = …" nests; write "chat.memory" = …)',
                    key=key,
                )
            known = ", ".join(sorted(TOKEN_KINDS))
            raise ThemeError(
                f"{origin}: theme sets {key!r}, which is not a theme token — "
                f"the inventory is closed ({known}); a key that would change "
                "what is shown is a policy change, not a theme",
                key=key,
            )
        colours[key] = _validate_value(key, value, origin)

    return Theme(
        name=resolved_name,
        source=origin,
        colours={**DEFAULT_THEME.colours, **colours},
    )


def theme_names(home: Path | None) -> list[str]:
    """Every selectable theme name: builtins first, then the user's files.

    The unknown-theme refusal reads this, so what it lists is exactly
    what :func:`resolve_theme` would accept — no drift between the two.
    """
    names = list(BUILTIN_THEME_NAMES)
    if home is not None:
        themes_dir = home / THEMES_DIR_NAME
        if themes_dir.is_dir():
            names.extend(
                path.stem
                for path in sorted(themes_dir.glob("*.toml"))
                if path.is_file()
                and path.stem not in names
                # The same rule resolve_theme enforces: a bare name the
                # regex accepts, never "."/"..". Advertising a stem this
                # would refuse (".hidden", "my theme") would break the
                # no-drift contract the docstring promises.
                and _THEME_NAME_RE.fullmatch(path.stem) is not None
                and path.stem not in {".", ".."}
            )
    return names


def resolve_theme(name: str, *, home: Path | None = None) -> Theme:
    """Resolve one theme name to a loaded theme — the door's one lookup.

    Precedence: a per-user file ``PAA_HOME/themes/<name>.toml`` **wins**
    over a builtin of the same name. The roadmap's own phrase is
    "per-user overrides under ``PAA_HOME/themes/``" — a user file that
    could not override the builtin it names would make that phrase a dead
    letter. The pipeline registry shows the alternative's failure mode: a
    local row that shadows a builtin there is silently unreachable, which
    is exactly what ``ConsoleService.fork_pipeline`` refuses. Here the
    shadow is the feature, so it is loud instead of silent: the loaded
    :class:`Theme`'s ``source`` names the file that won, and the
    unknown-name refusal lists where each name comes from.

    A name is a bare file name (no path separators — the fork rule); an
    unknown name refuses listing every selectable name.
    """
    if not _THEME_NAME_RE.fullmatch(name) or name in {".", ".."}:
        raise ThemeError(
            f"theme name {name!r} is not a bare name — a theme is a file "
            f"under {THEMES_DIR_NAME}/, not a path",
            key=name,
        )
    if home is not None:
        path = home / THEMES_DIR_NAME / f"{name}.toml"
        if path.is_file():
            return load_theme(path)
    builtin = BUILTIN_THEMES.get(name)
    if builtin is not None:
        return builtin
    raise ThemeError(
        f"no theme named {name!r} — selectable: "
        f"{', '.join(theme_names(home))} (builtins first, then "
        f"{THEMES_DIR_NAME}/<name>.toml under PAA_HOME)",
        key=name,
    )
