"""The theme model and its builtins — data, pinned (W9B-4, roadmap §2).

Three pins hold the design:

* **The regression pin** — :data:`DEFAULT_THEME` is *exactly* the literals
  the surfaces hardcoded before themes existed, copied into this file from
  the pre-change tree (``git show 4682c0a:src/paa/tui/chat/theme.py`` and
  ``…/src/paa/tui/dashboard.py``). "the default theme is visually
  identical to today" is therefore a tested claim: any drift in either
  direction — a value changed, a token renamed — fails here.

* **The completeness pin** — every builtin sets exactly the closed token
  inventory: no missing token (a theme is a complete mapping), no extra
  key (there is nothing outside the colour vocabulary to set).

* **The boundary pin** — :class:`~paa.tui.theme.Theme` exposes only a
  name, a source and the colour mapping: there is no layout, verbosity or
  content field for a theme file to reach, which is the roadmap's
  "a theme that could hide a verdict is a policy change smuggled in as
  cosmetics" made structural.

The loader's own refusals (unknown key, bad value, precedence) live in
:mod:`tests.tui.test_theme_loader`; this file is the model.
"""

from __future__ import annotations

from dataclasses import fields

import pytest
from rich.style import Style

from paa.ledger.replay import TaskPhase
from paa.tui.theme import (
    BUILTIN_THEME_NAMES,
    BUILTIN_THEMES,
    DEFAULT_THEME,
    DRACULA_THEME,
    HIGH_CONTRAST_THEME,
    LIGHT_THEME,
    PAPER_THEME,
    SOLARIZED_DARK_THEME,
    TOKEN_KINDS,
    Theme,
    ThemeError,
)

# ---------------------------------------------------------------------------
# The regression pin — the pre-theme literals, copied verbatim from the
# tree before this module existed. chat.* are paa/tui/chat/theme.py's dark
# variant; dashboard.phase.* is _phase_colour's table; the chrome rows are
# the render functions' literals. If a value here changes, the default
# theme is no longer "visually identical to today".
# ---------------------------------------------------------------------------

#: ``paa/tui/chat/theme.py`` — the dark variant (``hc=False``) literals.
_OLD_CHAT: dict[str, str] = {
    "chat.memory": "#31d0e0",
    "chat.trust": "#e0a458",
    "chat.denial": "#e05252",
    "chat.session": "#b08ce8",
    "chat.success": "#5ec46a",
    "chat.muted": "#8b8b94",
    # _SURFACE_DARK was "rgba(200, 200, 200, 0.06)" — the same colour in
    # Textual's hex8 spelling (200=c8, alpha 0.06·255≈15=0x0f).
    "chat.surface": "#c8c8c80f",
}

#: ``paa/tui/dashboard.py`` — ``_phase_colour``'s table.
_OLD_PHASE: dict[TaskPhase, str] = {
    TaskPhase.CREATED: "dim",
    TaskPhase.QUEUED: "cyan",
    TaskPhase.HYDRATING: "cyan",
    TaskPhase.PLANNING: "yellow",
    TaskPhase.POLICY_REVIEW: "yellow",
    TaskPhase.EXECUTING: "green",
    TaskPhase.VALIDATING: "green",
    TaskPhase.AWAITING_HUMAN: "magenta",
    TaskPhase.COMMITTED: "bright_green",
    TaskPhase.FAILED: "red",
    TaskPhase.BLOCKED: "bold red",
    TaskPhase.ROLLED_BACK: "red",
    TaskPhase.ABANDONED: "dim red",
}

#: ``paa/tui/dashboard.py`` + ``runner.py`` — the chrome literals.
_OLD_CHROME: dict[str, str] = {
    "dashboard.phase.unknown": "white",  # _phase_colour's fallback
    "dashboard.border": "cyan",  # every Panel(border_style=...)
    "dashboard.header": "bold cyan",  # the live-dashboard title line
    "dashboard.accent": "cyan",  # render_doctor's component column
    "dashboard.text": "white",  # help body / transcript plain lines
    "dashboard.muted": "dim",  # empty states, footers, the paa> prompt
    "dashboard.hint": "yellow",  # render_transcript's hint
    "dashboard.empty": "dim italic",  # "(no transcript yet)" placeholders
    "dashboard.outcome.ok": "green",  # submitted / ran-ok / gate cleared
    "dashboard.outcome.pending": "yellow",  # ran, not to a green phase
    "dashboard.error": "red",  # dispatch errors, drive failures
    "dashboard.success": "green",  # the echoed command confirmation
}


class TestRegressionPin:
    """The default theme IS the pre-theme rendering, token for token."""

    def test_default_theme_equals_the_old_literals(self) -> None:
        old = {
            **_OLD_CHAT,
            **_OLD_CHROME,
            **{
                f"dashboard.phase.{phase.value.lower()}": value
                for phase, value in _OLD_PHASE.items()
            },
        }
        assert old == dict(DEFAULT_THEME.colours)
        # And both spell the full inventory — nothing silently unset.
        assert set(old) == set(TOKEN_KINDS)

    def test_every_phase_enum_value_has_a_token(self) -> None:
        # A phase added to the enum without a token would fall back to
        # "unknown" at render time — the pin catches the gap at test time.
        for phase in TaskPhase:
            assert f"dashboard.phase.{phase.value.lower()}" in TOKEN_KINDS

    def test_high_contrast_chat_rows_are_the_old_hc_literals(self) -> None:
        # paa/tui/chat/theme.py's hc=True variant, verbatim (the F2
        # palette the chat TUI shipped with).
        old_hc = {
            "chat.memory": "#5ce4f0",
            "chat.trust": "#f2c078",
            "chat.denial": "#ff7b7b",
            "chat.session": "#c9a8f5",
            "chat.success": "#7fe08a",
            "chat.muted": "#a8a8b2",
            # _SURFACE_LIGHT was "rgba(127, 127, 127, 0.08)" — hex8.
            "chat.surface": "#7f7f7f14",
        }
        for token, value in old_hc.items():
            assert HIGH_CONTRAST_THEME.colour(token) == value, token


class TestCompletenessPin:
    """Every builtin is a complete mapping over the closed inventory."""

    @pytest.mark.parametrize(
        "theme",
        [
            DEFAULT_THEME,
            HIGH_CONTRAST_THEME,
            LIGHT_THEME,
            DRACULA_THEME,
            PAPER_THEME,
            SOLARIZED_DARK_THEME,
        ],
        ids=["default", "high-contrast", "light", "dracula", "paper", "solarized-dark"],
    )
    def test_builtin_sets_exactly_the_inventory(self, theme: Theme) -> None:
        assert set(theme.colours) == set(TOKEN_KINDS)
        assert theme.source == "builtin"

    def test_builtin_names_are_the_documented_set(self) -> None:
        # The three the roadmap shipped, then the #61 additions in their
        # documented (alphabetical) order; the refusal messages read this
        # tuple, so the order is pinned too.
        assert BUILTIN_THEME_NAMES == (
            "default",
            "high-contrast",
            "light",
            "dracula",
            "paper",
            "solarized-dark",
        )
        assert set(BUILTIN_THEMES) == set(BUILTIN_THEME_NAMES)

    @pytest.mark.parametrize(
        "theme",
        [
            DEFAULT_THEME,
            HIGH_CONTRAST_THEME,
            LIGHT_THEME,
            DRACULA_THEME,
            PAPER_THEME,
            SOLARIZED_DARK_THEME,
        ],
        ids=["default", "high-contrast", "light", "dracula", "paper", "solarized-dark"],
    )
    def test_every_builtin_value_is_renderable_by_its_renderer(
        self, theme: Theme
    ) -> None:
        """A shipped value must parse under its own kind's renderer.

        Text tokens parse as rich styles (that is what the dashboard
        hands them to); the one surface token parses as a Textual colour
        (that is what the chat app builds from it). A builtin that
        renders wrong would be a bug shipped as data.
        """
        from textual.style import Color as TextualColor

        for token, kind in TOKEN_KINDS.items():
            value = theme.colour(token)
            if kind == "text":
                Style.parse(value)  # raises StyleSyntaxError if wrong
            else:
                TextualColor.parse(value)

    def test_text_tokens_never_carry_alpha(self) -> None:
        """The invisibility guard: alpha can make text disappear, so the
        text kind can never spell it (rich refuses alpha spellings; this
        pin makes the rule explicit for the shipped data)."""
        for theme in BUILTIN_THEMES.values():
            for token, kind in TOKEN_KINDS.items():
                if kind == "text":
                    assert "rgba(" not in theme.colour(token), token


class TestBoundaryPin:
    """The theme object is colours and nothing else — structurally."""

    def test_theme_exposes_only_name_source_and_colours(self) -> None:
        # The roadmap boundary made mechanical: there is no field a theme
        # file could use to change what is shown. A new field here is a
        # policy change and must not land silently.
        assert [f.name for f in fields(Theme)] == ["name", "source", "colours"]

    def test_token_inventory_carries_only_colour_kinds(self) -> None:
        assert set(TOKEN_KINDS.values()) <= {"text", "surface"}

    def test_construction_refuses_tokens_outside_the_inventory(self) -> None:
        with pytest.raises(ThemeError, match="outside the token inventory"):
            Theme(
                name="smuggled",
                source="builtin",
                colours={**DEFAULT_THEME.colours, "verbosity": "high"},
            )

    def test_construction_refuses_an_incomplete_mapping(self) -> None:
        with pytest.raises(ThemeError, match="does not set"):
            Theme(name="partial", source="builtin", colours={})

    def test_colour_lookup_refuses_an_unknown_token(self) -> None:
        with pytest.raises(ThemeError, match="not in the theme inventory"):
            DEFAULT_THEME.colour("layout.columns")

    def test_the_mapping_is_frozen(self) -> None:
        with pytest.raises(TypeError):
            DEFAULT_THEME.colours["chat.memory"] = "#000000"  # type: ignore[index]


class TestHuesHoldAcrossBuiltins:
    """The semantic hue families survive a theme switch.

    Not a hard rule of the model (a user theme may do anything), but the
    shipped set keeps each token's hue family stable so the *meaning*
    (cyan = attention, amber = trust, red = denial) survives a theme
    switch — "how it renders" changes, "what it means" does not.
    """

    @pytest.mark.parametrize(
        "theme",
        [HIGH_CONTRAST_THEME, LIGHT_THEME, DRACULA_THEME, PAPER_THEME, SOLARIZED_DARK_THEME],
    )
    def test_denial_stays_red_family(self, theme: Theme) -> None:
        # The one token where the family matters most: a denial that
        # rendered green would be a lie in colour form.
        assert theme.colour("dashboard.phase.failed") in {
            "bright_red",
            "bold bright_red",
            "#b91c1c",
            "#9f1239",
            "#dc322f",
            "#ff5555",
        }
