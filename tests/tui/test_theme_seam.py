"""The rendering seam — surfaces read their colours through the theme.

Unit 3 of W9B-4: the default theme must be *visually identical* to the
pre-theme rendering (held structurally: the surfaces default to
:data:`DEFAULT_THEME`, whose values the regression pin in
:mod:`tests.tui.test_theme` proves are the old literals), and a selected
theme must actually flow to the pixels — the chat Textual theme is built
from the data theme, the dashboard's renders carry it, and the F2 escape
hatch stays reachable from any start.

The chat half pins the *derived* mappings too (``primary`` = memory,
``warning`` = trust, terminal-default background): those are rendering
decisions the seam owns in code, so a data theme cannot rewire them —
exactly the boundary, from the other side.
"""

from __future__ import annotations

import io
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings
from paa.core.types import ComplexityModality, CorrelationId, PermissionMode
from paa.ledger.replay import TaskPhase
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import ChatApp
from paa.tui.chat.theme import (
    CHAT_THEME_NAME,
    HC_THEME_NAME,
    chat_theme,
    chat_theme_hc,
)
from paa.tui.chat.wiring import ChatWiring
from paa.tui.dashboard import (
    _phase_colour,
    render_dashboard,
    render_help,
    render_ledger,
    render_status,
    render_transcript,
)
from paa.tui.snapshot import CorrelationRow, Snapshot
from paa.tui.theme import (
    BUILTIN_THEMES,
    DEFAULT_THEME,
    DRACULA_THEME,
    HIGH_CONTRAST_THEME,
    LIGHT_THEME,
    PAPER_THEME,
    SOLARIZED_DARK_THEME,
    ThemeError,
    load_theme,
)
from paa.tui.theme import (
    Theme as DataTheme,
)

_ANSI_STYLE = re.compile(r"\x1b\[[0-9;]*m")


def _console() -> Console:
    buf = io.StringIO()
    return Console(file=buf, width=100, force_terminal=False)


def _styled_console() -> Console:
    """A console that emits ANSI, so colour differences are visible."""
    buf = io.StringIO()
    return Console(file=buf, width=100, force_terminal=True, color_system="truecolor")


def _snapshot() -> Snapshot:
    uid = CorrelationId(uuid.UUID("12345678-1234-1234-1234-123456789012"))
    return Snapshot(
        rows=[
            CorrelationRow(
                correlation_id=uid,
                phase=TaskPhase.EXECUTING,
                modality=ComplexityModality.STANDARD,
                attempts=2,
                tokens_consumed=4096,
                created_at="12:34:56",
                goal_preview="summarise today's notes",
            )
        ],
        runtime_info={"mode": "auto"},
        # The renderer now omits unpopulated panels. Seed this panel so this
        # seam test exercises theme propagation for a panel that is present.
        attention_top={"attention-task": 0.95},
    )


class TestChatSeam:
    """chat_theme builds Textual themes from data — pinned to the old look."""

    def test_default_textual_theme_is_the_old_one(self) -> None:
        """The pre-W9B-4 textual theme, restated from the old literals.

        The derived row (primary = memory, warning = trust, …) is the
        seam's own code — pinned here so a refactor cannot silently
        re-wire what a theme file cannot reach.
        """
        theme = chat_theme()  # the default data theme
        assert theme.name == CHAT_THEME_NAME
        assert theme.variables == {
            "memory": "#31d0e0",
            "trust": "#e0a458",
            "denial": "#e05252",
            "session": "#b08ce8",
            "surface": "#c8c8c80f",
            "muted": "#8b8b94",
            "footer-key-foreground": "#31d0e0",
            # The caret pair (issue #61): the derived default-on-default
            # cursor was invisible; the seam pins the accent block and its
            # near-black rider — a rendering decision, pinned like the rest
            # of the derived row so it cannot silently regress to the
            # Textual derivation.
            "input-cursor-background": "#31d0e0",
            "input-cursor-foreground": "#0b0b0b",
            "input-cursor-text-style": "none",
        }
        assert theme.primary == "#31d0e0"
        assert theme.secondary == "#e0a458"
        assert theme.accent == "#b08ce8"
        assert theme.success == "#5ec46a"
        assert theme.warning == "#e0a458"
        assert theme.error == "#e05252"
        # The terminal's own default — never a forced background, and
        # deliberately not a theme token.
        assert theme.background == "ansi_default"
        assert theme.foreground == "ansi_default"
        assert theme.dark is True

    def test_hc_textual_theme_is_the_old_f2_variant(self) -> None:
        theme = chat_theme_hc()
        assert theme.name == HC_THEME_NAME
        assert theme.variables["memory"] == "#5ce4f0"
        assert theme.variables["muted"] == "#a8a8b2"
        assert theme.dark is False

    def test_a_data_theme_builds_its_own_textual_theme(self) -> None:
        theme = chat_theme(LIGHT_THEME)
        assert theme.name == CHAT_THEME_NAME  # same id, new palette
        assert theme.variables["memory"] == LIGHT_THEME.colour("chat.memory")
        assert theme.variables["surface"] == LIGHT_THEME.colour("chat.surface")
        assert theme.primary == LIGHT_THEME.colour("chat.memory")
        # The light builtin reads with Textual's dark flag off.
        assert theme.dark is False

    @pytest.mark.parametrize(
        ("theme", "dark"),
        [
            (DRACULA_THEME, True),
            (PAPER_THEME, False),
            (SOLARIZED_DARK_THEME, True),
        ],
        ids=["dracula", "paper", "solarized-dark"],
    )
    def test_each_61_builtin_builds_its_own_textual_theme(
        self, theme: DataTheme, dark: bool
    ) -> None:
        """One seam pin per #61 builtin, the light-builtin pattern.

        The palette flows (memory and surface through the variables,
        memory as ``primary``), and the dark flag follows the palette's
        own reading — the two dark palettes keep the dark-terminal
        assumption, paper joins light in reading with it off.
        """
        built = chat_theme(theme)
        assert built.name == CHAT_THEME_NAME  # same id, new palette
        assert built.variables["memory"] == theme.colour("chat.memory")
        assert built.variables["surface"] == theme.colour("chat.surface")
        assert built.primary == theme.colour("chat.memory")
        assert built.dark is dark

    def test_every_builtin_carries_a_visible_cursor_pair(self) -> None:
        """The #61 caret fix holds for every builtin — present, never default.

        The seam paints the memory accent as the block cursor with a
        near-black rider; the failure this guards against is a new builtin
        (or a refactor) landing the derived ``ansi_default`` pair again —
        the caret cell would render default-on-default, invisible.
        """
        for theme in BUILTIN_THEMES.values():
            variables = chat_theme(theme).variables
            assert variables["input-cursor-background"] == theme.colour("chat.memory")
            assert variables["input-cursor-foreground"] == "#0b0b0b"
            assert variables["input-cursor-text-style"] == "none"

    def test_the_renderer_exact_gate_refuses_rich_only_spellings(self) -> None:
        """The second gate: Textual must be able to parse what it renders.

        ``bright_cyan`` is a rich colour name but not a Textual one
        (Textual spells it ``ansi_bright_cyan``) — the loader's shared
        grammar accepts it, the chat seam refuses it, naming the token.
        """
        data = load_theme(
            '[theme]\n"chat.memory" = "bright_cyan"\n', name="mixed-up"
        )
        with pytest.raises(ThemeError, match=r"chat\.memory") as exc_info:
            chat_theme(data)
        assert "Textual cannot render" in exc_info.value.message


class TestChatAppTheme:
    """The app registers the selected palette; F2 stays the escape hatch."""

    @pytest.fixture
    def wiring(
        self, paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
    ) -> ChatWiring:
        return ChatWiring.from_parts(
            ledger=ledger,
            db=db,
            creator=MemoryCreator(db),
            settings=ChatSettings(),
            signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
            home=paa_home,
            permission_mode=PermissionMode.ASK,
            model=EchoChatModel(),
        )

    def test_default_app_carries_the_default_palette(self, wiring: ChatWiring) -> None:
        app = ChatApp(wiring)
        assert app.get_theme(CHAT_THEME_NAME).variables["memory"] == "#31d0e0"
        assert app.get_theme(HC_THEME_NAME).variables["memory"] == "#5ce4f0"

    def test_selected_theme_builds_the_primary_textual_theme(
        self, wiring: ChatWiring
    ) -> None:
        app = ChatApp(wiring, theme=LIGHT_THEME)
        active = app.get_theme(CHAT_THEME_NAME)
        assert active.variables["memory"] == LIGHT_THEME.colour("chat.memory")
        assert active.variables["muted"] == LIGHT_THEME.colour("chat.muted")
        # F2's target is the builtin high-contrast palette regardless of
        # the selection — the escape hatch never depends on the start.
        assert app.get_theme(HC_THEME_NAME).variables["memory"] == "#5ce4f0"

    def test_starting_on_high_contrast_pairs_f2_with_the_default(
        self, wiring: ChatWiring
    ) -> None:
        """Pre-W9B-4 behaviour, generalized: F2 always offers the other.

        The old toggle flipped default ↔ high-contrast; starting on the
        high-contrast builtin (previously reachable only *via* F2) must
        flip back to the default, not to itself.
        """
        app = ChatApp(wiring, theme=HIGH_CONTRAST_THEME)
        assert app.get_theme(CHAT_THEME_NAME).variables["memory"] == "#5ce4f0"
        assert app.get_theme(HC_THEME_NAME).variables["memory"] == "#31d0e0"


class TestDashboardSeam:
    """The dashboard renders read through the active theme."""

    def test_default_argument_is_the_default_theme(self) -> None:
        snapshot = _snapshot()
        explicit = _console()
        explicit.print(render_dashboard(snapshot, DEFAULT_THEME))
        implicit = _console()
        implicit.print(render_dashboard(snapshot))
        assert (
            explicit.file.getvalue() == implicit.file.getvalue()
        ), "the no-argument call must equal the explicit default"

    def test_a_theme_changes_the_render_not_the_content(self) -> None:
        """The boundary, proven at the pixel level.

        Under a styled console, the light theme's output differs from the
        default's (the rendering changed) — and the *content* lines (the
        header, the task row, the goal text) appear in both outputs
        unchanged: "how it renders", never "what is shown". (The footer's
        literal ``[dim]``-style brackets are today's own rendering quirk —
        ``Text`` does not parse markup — and are preserved, not fixed,
        by the seam.)
        """
        snapshot = _snapshot()
        default = _styled_console()
        default.print(render_dashboard(snapshot, DEFAULT_THEME))
        light = _styled_console()
        light.print(render_dashboard(snapshot, LIGHT_THEME))
        default_styled = default.file.getvalue()
        light_styled = light.file.getvalue()
        assert default_styled != light_styled
        stripped_default = _ANSI_STYLE.sub("", default_styled)
        stripped_light = _ANSI_STYLE.sub("", light_styled)
        for content in (
            "paa — command dashboard",
            "EXECUTING",
            "summarise today's notes",
            "attention_top",
        ):
            assert content in stripped_default
            assert content in stripped_light

    def test_phase_colours_flow_through_the_theme(self) -> None:
        assert _phase_colour(TaskPhase.EXECUTING, DEFAULT_THEME) == "green"
        assert _phase_colour(TaskPhase.EXECUTING, LIGHT_THEME) == "#15803d"
        assert (
            _phase_colour(TaskPhase.BLOCKED, HIGH_CONTRAST_THEME) == "bold bright_red"
        )

    def test_every_phase_renders_under_every_builtin(self) -> None:
        # No builtin may leave a phase lookup raising: every enum value
        # resolves through every shipped palette — the #61 additions
        # join the sweep for free, which is the point of the loop.
        for theme in BUILTIN_THEMES.values():
            for phase in TaskPhase:
                assert _phase_colour(phase, theme)

    def test_the_other_renderers_carry_the_theme_too(self) -> None:
        # help / status / ledger / transcript all take the theme and
        # render without error under a non-default palette — the seam
        # is every surface, not just the main dashboard.
        out = _console()
        out.print(render_help(LIGHT_THEME))
        out.print(
            render_status({"phase": TaskPhase.CREATED, "errors": []}, LIGHT_THEME)
        )
        out.print(
            render_ledger([], "12345678-1234-1234-1234-123456789012", LIGHT_THEME)
        )
        out.print(render_transcript(["> muted line", "plain line"], "hint", LIGHT_THEME))
        text = out.file.getvalue()
        assert "paa dashboard — command reference" in text
        assert "no events for" in text
        assert "(no transcript yet)" not in text  # lines were given


class TestRunnerSeam:
    """The runner's command outcomes read their colours through the theme."""

    async def test_execute_reads_outcome_colours_through_the_theme(self) -> None:
        from paa.tui.dispatcher import CommandKind, CommandResult
        from paa.tui.runner import _DriveSlot, _execute, _reap_drive

        async def _run_outcome(_cid: Any) -> Any:
            return SimpleNamespace(ok=False, phase=TaskPhase.FAILED, error="boom")

        rt = SimpleNamespace(run=_run_outcome)
        result = CommandResult(
            kind=CommandKind.DRIVE,
            args={"correlation_id": "12345678-1234-1234-1234-123456789012"},
            note=None,
        )
        # The drive slot is loop-local state (issue #119): a fresh empty slot
        # gives the seam the same shape the live loop passes it.
        slot = _DriveSlot()
        output = await _execute(rt, result, slot)
        assert output is not None
        # The immediate echo is the in-flight line, plain and success-toned.
        assert output.text == (
            "driving 12345678-1234-1234-1234-123456789012 (cancel or Ctrl+C aborts)"
        )
        assert output.style == "dashboard.success"
        # The outcome (and its severity) now arrives through the loop's reaper.
        await slot.task
        reaped = _reap_drive(slot)
        assert reaped is not None
        # The reaped message names a theme token; the light theme decides the
        # colour — a FAILED-with-error outcome is the error token, not "yellow".
        assert LIGHT_THEME.colour(reaped.style) == LIGHT_THEME.colour("dashboard.error")
        assert reaped.text.endswith("-> FAILED\nerror: boom")
