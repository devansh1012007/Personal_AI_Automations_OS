"""The chat theme: semantic colours as Textual theme variables.

SPEC 2 §3.2's palette, in one place. The rule the widgets follow: **text +
glyph first, colour second** — a denial always names the rule, a verified
chain always says so, and colour never carries meaning alone (colour-blind
safe, and it degrades cleanly on a high-contrast or colourless terminal).

The variables every widget may reference:

=================  ==============================================
variable           meaning
=================  ==============================================
``$memory``        memory / cognition (cyan)
``$trust``         trust / ledger (amber)
``$denial``        policy denial + failure only (red)
``$session``       session / isolation (violet)
``$success``       success (green)
``$surface``       rails and tables (surface, never a box)
``$muted``         dim system lines
=================  ==============================================

``$primary`` is the memory colour, so Textual's own chrome (cursor, footer
keys, focus) inherits the cognition accent rather than introducing a seventh
colour. ``$accent`` is the session colour.

Since W9B-4 (polish roadmap §2) the palette values live in
:mod:`paa.tui.theme` as **data** — a theme is a mapping from these semantic
tokens to colours, loaded like an overlay — and this module is the seam that
turns one data theme into a Textual theme: the derived mappings Textual
needs (``primary`` = memory, ``warning`` = trust, …) are code because they
are *rendering* decisions, not palette values a theme file could rewire.

Two gates hold the seam. The loader already validated every value against
the shared grammar (rich-parseable, no hide-capable attributes — see
``paa/tui/theme.py``); here, because the chat widgets resolve variables
through Textual's own parser, every chat token is re-parsed with the
renderer's exact grammar before the app is built — a spelling rich accepts
but Textual does not (``bright_cyan`` vs ``ansi_bright_cyan``) refuses at
construction, still before the first frame renders.

Backgrounds: ``ansi_default`` — the *terminal's* default, never a forced
black (the design language's "bg = terminal default"), and deliberately
NOT a theme token: forcing a background is how a theme would break a light
terminal, so no theme file can set one.
"""

from __future__ import annotations

from textual.color import ColorParseError
from textual.style import Style as TextualStyle
from textual.theme import Theme

from paa.tui.theme import (
    DEFAULT_THEME,
    HIGH_CONTRAST_THEME,
    ThemeError,
)
from paa.tui.theme import (
    Theme as DataTheme,
)

__all__ = ["CHAT_THEME_NAME", "HC_THEME_NAME", "chat_theme", "chat_theme_hc"]

#: The default theme name the chat app activates on mount.
CHAT_THEME_NAME: str = "paa-chat"

#: The high-contrast variant, toggled with F2 (see the app's bindings).
HC_THEME_NAME: str = "paa-chat-hc"

#: The chat tokens the seam reads from a data theme, in build order.
_CHAT_TOKENS: tuple[str, ...] = (
    "memory",
    "trust",
    "denial",
    "session",
    "success",
    "surface",
    "muted",
)

#: The builtin names whose palettes read best with Textual's ``dark``
#: flag off (today's rule: the light-reading themes — high-contrast, the
#: ``light`` builtin and its warm sibling ``paper``; every other theme
#: keeps the dark flag, the dark-terminal assumption).
_NOT_DARK_NAMES: frozenset[str] = frozenset({"high-contrast", "light", "paper"})


def _variable(theme: DataTheme, token: str) -> str:
    """One chat token's value, parsed by the renderer that will draw it.

    The loader validated the shared grammar at load; this is the second,
    renderer-exact gate — a value Textual cannot parse refuses here,
    naming the token and the value, before the app renders a frame.
    """
    value = theme.colour(f"chat.{token}")
    try:
        TextualStyle.parse(value)
    except ColorParseError as exc:
        raise ThemeError(
            f"theme {theme.name!r} (from {theme.source}) sets "
            f"chat.{token} = {value!r}, which Textual cannot render "
            f"({exc}) — the chat tokens take hex colours or the base "
            "ANSI names; bright ANSI spellings differ between renderers",
            key=f"chat.{token}",
        ) from exc
    return value


def _textual_theme(data: DataTheme, *, name: str) -> Theme:
    """Build one Textual theme from one data theme.

    Everything Textual needs that is not a palette value — ``primary``
    inheriting the memory accent, ``warning`` riding trust, the
    terminal-default background — is decided here, in code, because it
    is a rendering rule, not a colour a theme file could set.
    """
    memory = _variable(data, "memory")
    trust = _variable(data, "trust")
    denial = _variable(data, "denial")
    session = _variable(data, "session")
    success = _variable(data, "success")
    surface = _variable(data, "surface")
    muted = _variable(data, "muted")
    return Theme(
        name=name,
        primary=memory,
        secondary=trust,
        accent=session,
        success=success,
        warning=trust,
        error=denial,
        # The terminal's own default colours: the app never paints black
        # over a light terminal (spec §3.2 "bg = terminal default").
        # ``ansi_default`` is the special string Textual's ansi_* themes
        # use for exactly this — and it is not a theme token (see the
        # module docstring).
        background="ansi_default",
        foreground="ansi_default",
        dark=data.name not in _NOT_DARK_NAMES,
        variables={
            "memory": memory,
            "trust": trust,
            "denial": denial,
            "session": session,
            "surface": surface,
            "muted": muted,
            "footer-key-foreground": memory,
            # The composer's block cursor (issue #61): without these, Textual
            # derives them from the theme's foreground/background — both
            # ``ansi_default`` here — and the caret cell renders
            # default-on-default, invisible on every terminal. The accent
            # carries the block (the ``$primary`` rule for the app's own
            # chrome), near-black text rides it (the light-accent family
            # every dark palette uses reads against it), and the no-style
            # row is pinned explicitly so the pair describes itself.
            # Textual's own nord/flexoki themes set the same three for the
            # same reason. (``dark=False`` palettes never reach these — the
            # TextArea's ``:light`` cursor rule draws its own colours.)
            "input-cursor-background": memory,
            "input-cursor-foreground": "#0b0b0b",
            "input-cursor-text-style": "none",
        },
    )


def chat_theme(theme: DataTheme = DEFAULT_THEME) -> Theme:
    """The chat Textual theme for one data theme (default: the shipped
    default palette — visually identical to the pre-W9B-4 literals, which
    the regression pin in ``tests/tui/test_theme.py`` holds)."""
    return _textual_theme(theme, name=CHAT_THEME_NAME)


def chat_theme_hc(theme: DataTheme = HIGH_CONTRAST_THEME) -> Theme:
    """The F2 high-contrast variant (spec §3.2 accessibility).

    The escape hatch is the *builtin* high-contrast palette by design:
    F2 is the emergency-contrast toggle, not a second selector — a
    custom ``--theme`` start swaps the base palette, and F2 still lands
    on maximum separation from there.
    """
    return _textual_theme(theme, name=HC_THEME_NAME)
