"""The ``--theme`` doors: ``paa chat --theme`` and ``paa dashboard --theme`` (W9B-4).

Polish roadmap §2 names the operator surface of themes-as-data: a small
builtin set (default, high-contrast, light) plus per-user overrides under
``PAA_HOME/themes/``. Both doors share ONE resolution rule
(:func:`paa.cli.chat.resolve_theme_option`): the name resolves to a loaded
:class:`paa.tui.theme.Theme` against ``PAA_HOME`` **before any runtime is
built** — a typo is a named refusal (exit 1) carrying the loader's own
message, which for an unknown name lists every selectable name — and the
loaded theme is threaded to the surface.

Neither TUI is ever started here: the chat app runner and the dashboard
runner are monkeypatched with recorders, the same way
:mod:`tests.cli.test_chat_console_cli` pins the ``--console`` seam without
opening the app. Assertions read ``_plain()`` output — the runner's Rich
styling can wrap a token mid-token, and these are content assertions (the
W9-INT lesson, fourth instance of the class).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: The builtin half of the selectable list, in the loader's own order —
#: the three the roadmap shipped, then the #61 additions alphabetically.
#: Kept as one constant so the three refusal pins below cannot drift
#: apart when a future builtin changes the order.
_SELECTABLE = "default, high-contrast, light, dracula, paper, solarized-dark"

#: Rendered CLI output as content: no escape sequences, no line breaks — the
#: runner's Rich-styled help can wrap a token mid-token, and these assertions
#: are about content (the ``tests/coder/test_agent.py`` precedent).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(output: str) -> str:
    """Rendered CLI output as content: no escape sequences, no line breaks."""
    return _ANSI.sub("", output).replace("\r", "").replace("\n", "")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Every test gets a throwaway home + the offline stack.

    Same shape as :mod:`tests.cli.test_chat_console_cli`: the root CLI
    callback configures structlog per settings, so the log level is raised
    to keep stdout assertable. Named ``home`` because the per-user-override
    tests write ``themes/`` files into it.
    """
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    monkeypatch.setenv("PAA_OBSERVABILITY__LOG_LEVEL", "WARNING")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


@pytest.fixture
def captured() -> dict[str, Any]:
    """What the monkeypatched runner received, by keyword."""
    return {}


@pytest.fixture
def fake_chat_runner(
    captured: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replace the chat TUI runner with a recorder (no app is started)."""

    async def _record(*args: Any, **kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("paa.cli.chat._run_tui", _record)


@pytest.fixture
def fake_tui_runner(
    captured: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Replace the dashboard runner with a recorder (no TUI is started)."""

    async def _record(*args: Any, **kwargs: Any) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("paa.tui.runner.run_tui", _record)


class TestTheFlagsAreRegistered:
    def test_chat_help_names_the_theme_flag(self) -> None:
        result = runner.invoke(app, ["chat", "--help"])
        assert result.exit_code == 0
        help_text = _plain(result.stdout)
        assert "--theme" in help_text
        # The help carries the door's own vocabulary: the builtin set the
        # roadmap names, and where an override lives.
        assert "default" in help_text
        assert "high-contrast" in help_text
        assert "light" in help_text
        assert "themes/<name>.toml" in help_text

    def test_tui_help_names_the_theme_flag(self) -> None:
        result = runner.invoke(app, ["tui", "--help"])
        assert result.exit_code == 0
        help_text = _plain(result.stdout)
        assert "--theme" in help_text
        assert "high-contrast" in help_text
        assert "themes/<name>.toml" in help_text

    def test_dashboard_is_the_canonical_command(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "dashboard" in _plain(result.stdout)


class TestTheNamedRefusal:
    def test_chat_unknown_theme_refuses_naming_the_selectable_set(self) -> None:
        result = runner.invoke(app, ["chat", "--theme", "nope"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "no theme named 'nope'" in out
        # Every selectable name, both sources, in the loader's own order.
        assert _SELECTABLE in out
        assert "themes/<name>.toml" in out

    def test_tui_unknown_theme_refuses_naming_the_selectable_set(self) -> None:
        result = runner.invoke(app, ["tui", "--theme", "nope"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "no theme named 'nope'" in out
        assert _SELECTABLE in out

    def test_a_refusal_names_the_theme_without_starting_anything(
        self, captured: dict[str, Any], fake_tui_runner: None
    ) -> None:
        """The refusal fires before the runner: nothing was started."""
        result = runner.invoke(app, ["tui", "--theme", "nope"])
        assert result.exit_code == 1
        assert captured == {}

    def test_a_theme_file_the_loader_refuses_surfaces_its_own_message(
        self, home: Path
    ) -> None:
        """A known name whose file is hostile refuses with file + key named."""
        themes = home / "themes"
        themes.mkdir(parents=True, exist_ok=True)
        (themes / "hostile.toml").write_text(
            '[theme]\n"chat.memory" = "conceal"\n', encoding="utf-8"
        )
        result = runner.invoke(app, ["tui", "--theme", "hostile"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "hostile.toml" in out
        assert "chat.memory" in out
        assert "conceal" in out

    def test_a_theme_name_shaped_like_a_path_refuses(
        self, captured: dict[str, Any], fake_tui_runner: None
    ) -> None:
        """The fork rule: a name is a bare file name, never a walk."""
        result = runner.invoke(app, ["tui", "--theme", "../escape"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "not a bare name" in out
        assert captured == {}

    def test_a_refusal_echoing_bracket_tokens_stays_clean(self) -> None:
        """The echoed --theme value is data, never Rich markup.

        The loader's message embeds the raw name; a bracketed token read as
        markup would replace the refusal with a ``MarkupError`` traceback —
        or silently eat the value the message claims to name.
        """
        result = runner.invoke(app, ["chat", "--theme", "x[/red]y"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "theme refused" in out
        assert "x[/red]y" in out


class TestTheThemeFlows:
    def test_chat_default_is_the_default_palette(
        self, captured: dict[str, Any], fake_chat_runner: None
    ) -> None:
        # The chat door probes for Textual BEFORE the runner this fixture
        # captures (cli/chat.py's find_spec guard), so without the [tui]
        # extra the door exits 1 and there is nothing to capture. The door's
        # refusal shape is the extra's own; this test is about the palette
        # the TUI runner receives, and runs where the TUI runs — gate (dev)
        # and gate (all) both install [tui].
        pytest.importorskip(
            "textual",
            reason="the chat door refuses before the captured runner without "
            "the [tui] extra; gate (dev)/(all) install it",
        )
        from paa.tui.theme import DEFAULT_THEME

        result = runner.invoke(app, ["chat"])
        assert result.exit_code == 0
        assert captured["theme"] is DEFAULT_THEME

    def test_chat_builtin_name_flows_to_the_app(
        self, captured: dict[str, Any], fake_chat_runner: None
    ) -> None:
        # Same shape as the default-palette test above: the captured runner
        # sits behind the door's Textual probe.
        pytest.importorskip(
            "textual",
            reason="the chat door refuses before the captured runner without "
            "the [tui] extra; gate (dev)/(all) install it",
        )
        from paa.tui.theme import LIGHT_THEME

        result = runner.invoke(app, ["chat", "--theme", "light"])
        assert result.exit_code == 0
        # Identity, not equality: the door resolved the builtin object the
        # surfaces render through — no copy, no re-parse.
        assert captured["theme"] is LIGHT_THEME

    def test_tui_default_is_the_default_palette(
        self, captured: dict[str, Any], fake_tui_runner: None
    ) -> None:
        from paa.tui.theme import DEFAULT_THEME

        result = runner.invoke(app, ["tui"])
        assert result.exit_code == 0
        assert captured["theme"] is DEFAULT_THEME

    def test_dashboard_default_is_the_default_palette(
        self, captured: dict[str, Any], fake_tui_runner: None
    ) -> None:
        from paa.tui.theme import DEFAULT_THEME

        result = runner.invoke(app, ["dashboard"])
        assert result.exit_code == 0
        assert captured["theme"] is DEFAULT_THEME

    def test_tui_builtin_name_flows_to_the_runner(
        self, captured: dict[str, Any], fake_tui_runner: None
    ) -> None:
        from paa.tui.theme import HIGH_CONTRAST_THEME

        result = runner.invoke(app, ["tui", "--theme", "high-contrast"])
        assert result.exit_code == 0
        assert captured["theme"] is HIGH_CONTRAST_THEME

    def test_a_per_user_file_wins_and_lists(
        self, captured: dict[str, Any], fake_tui_runner: None, home: Path
    ) -> None:
        """The roadmap's per-user override, through the door end to end."""
        themes = home / "themes"
        themes.mkdir(parents=True, exist_ok=True)
        dusk = themes / "dusk.toml"
        dusk.write_text('[theme]\n"chat.memory" = "#ff00ff"\n', encoding="utf-8")
        result = runner.invoke(app, ["tui", "--theme", "dusk"])
        assert result.exit_code == 0
        theme = captured["theme"]
        assert theme.name == "dusk"
        # Loud precedence: the source names the file that won.
        assert theme.source == str(dusk)
        assert theme.colour("chat.memory") == "#ff00ff"
        # Partial file: the unset tokens keep the default's baseline.
        assert theme.colour("dashboard.error") == "red"
        # And the unknown-name refusal now lists it as selectable.
        refusal = runner.invoke(app, ["tui", "--theme", "other"])
        assert refusal.exit_code == 1
        assert f"{_SELECTABLE}, dusk" in _plain(refusal.stdout)


class TestThePlainCombination:
    def test_theme_with_plain_is_a_usage_error(self) -> None:
        """The plain loop has no palette; accepted-and-ignored would lie."""
        result = runner.invoke(app, ["chat", "--theme", "light", "--plain"])
        assert result.exit_code == 2
        out = _plain(result.stdout)
        assert "--theme picks the palette" in out
        assert "Drop --plain" in out


class TestThePersistedKey:
    """``PAA_CHAT__THEME`` — the key ``/theme save`` writes (issue #61's
    persistence half): a start with no ``--theme`` flag resolves the
    persisted palette exactly like the flag, the ``--model`` precedence
    shape (flag over key, key over default), through the one resolver
    both doors share.
    """

    def test_the_key_alone_boots_the_named_palette(
        self,
        captured: dict[str, Any],
        fake_chat_runner: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # The chat door probes for Textual before the runner this fixture
        # captures — same gate as the flag tests above.
        pytest.importorskip(
            "textual",
            reason="the chat door refuses before the captured runner without "
            "the [tui] extra; gate (dev)/(all) install it",
        )
        from paa.tui.theme import LIGHT_THEME

        monkeypatch.setenv("PAA_CHAT__THEME", "light")
        result = runner.invoke(app, ["chat"])
        assert result.exit_code == 0
        # Identity: the key resolved the same builtin object the flag does.
        assert captured["theme"] is LIGHT_THEME

    def test_the_key_alone_boots_the_dashboard_too(
        self,
        captured: dict[str, Any],
        fake_tui_runner: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from paa.tui.theme import HIGH_CONTRAST_THEME

        monkeypatch.setenv("PAA_CHAT__THEME", "high-contrast")
        result = runner.invoke(app, ["tui"])
        assert result.exit_code == 0
        assert captured["theme"] is HIGH_CONTRAST_THEME

    def test_the_flag_beats_the_key(
        self,
        captured: dict[str, Any],
        fake_tui_runner: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The explicit flag wins — the ``--model`` precedence shape."""
        from paa.tui.theme import HIGH_CONTRAST_THEME

        monkeypatch.setenv("PAA_CHAT__THEME", "light")
        result = runner.invoke(app, ["tui", "--theme", "high-contrast"])
        assert result.exit_code == 0
        assert captured["theme"] is HIGH_CONTRAST_THEME

    def test_a_blank_key_is_not_a_choice(
        self,
        captured: dict[str, Any],
        fake_tui_runner: None,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Blank is "not persisted", not a name to resolve (or refuse)."""
        from paa.tui.theme import DEFAULT_THEME

        monkeypatch.setenv("PAA_CHAT__THEME", "")
        result = runner.invoke(app, ["tui"])
        assert result.exit_code == 0
        assert captured["theme"] is DEFAULT_THEME

    def test_a_typo_in_the_key_refuses_like_the_flag(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The key resolves through the loader's own door: a typo costs a
        named refusal (exit 1, the selectable list), not a silent default
        — the flag's rule, unchanged."""
        monkeypatch.setenv("PAA_CHAT__THEME", "nope")
        result = runner.invoke(app, ["tui"])
        assert result.exit_code == 1
        out = _plain(result.stdout)
        assert "no theme named 'nope'" in out
        assert _SELECTABLE in out

    def test_a_per_user_file_named_by_the_key_wins(
        self,
        captured: dict[str, Any],
        fake_tui_runner: None,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The key resolves against ``PAA_HOME`` too — a user file with the
        key's name wins over the builtin of the same name, loudly."""
        themes = home / "themes"
        themes.mkdir(parents=True, exist_ok=True)
        dusk = themes / "dusk.toml"
        dusk.write_text('[theme]\n"chat.memory" = "#ff00ff"\n', encoding="utf-8")
        monkeypatch.setenv("PAA_CHAT__THEME", "dusk")
        result = runner.invoke(app, ["tui"])
        assert result.exit_code == 0
        theme = captured["theme"]
        assert theme.name == "dusk"
        assert theme.source == str(dusk)
        assert theme.colour("chat.memory") == "#ff00ff"

    def test_the_settings_shape_pins_the_key_and_the_gate(self) -> None:
        """``ChatSettings`` defaults: nothing persisted, the gate closed —
        and the constant names the exact ``.env`` key both halves spell."""
        from paa.config import CHAT_THEME_ENV_KEY, ChatSettings

        chat = ChatSettings()
        assert chat.theme is None
        assert chat.save_theme_choice is False
        assert CHAT_THEME_ENV_KEY == "PAA_CHAT__THEME"

    def test_the_chat_help_names_the_persisted_key(self) -> None:
        """The door's own vocabulary: the flag's help says a key persists
        a choice, not just the flag today."""
        result = runner.invoke(app, ["chat", "--help"])
        assert result.exit_code == 0
        help_text = _plain(result.stdout)
        assert "PAA_CHAT__THEME" in help_text
