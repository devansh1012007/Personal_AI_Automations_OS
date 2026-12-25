"""The theme loader — the overlay loader's shape, refusal by refusal.

The loader is the roadmap §2 boundary made mechanical, and every refusal
path here names what was refused and where: an unknown **key** cannot
become a policy knob, a bad **value** cannot render wrong, and a
hide-capable attribute (``conceal``, ``blink``, backgrounds, links)
cannot smuggle "don't show this" in as cosmetics.

The precedence decision is pinned here too: a per-user file with a
builtin's name **wins** — the roadmap's own phrase is "per-user overrides
under ``PAA_HOME/themes/``", and the win is loud (the loaded theme's
``source`` names the file) rather than the registry's silent shadowing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.tui.theme import (
    BUILTIN_THEME_NAMES,
    BUILTIN_THEMES,
    DEFAULT_THEME,
    LIGHT_THEME,
    THEMES_DIR_NAME,
    Theme,
    ThemeError,
    load_theme,
    resolve_theme,
    theme_names,
)


def _write_theme(home: Path, name: str, body: str) -> Path:
    """One user theme file under ``<home>/themes/<name>.toml``."""
    themes = home / THEMES_DIR_NAME
    themes.mkdir(parents=True, exist_ok=True)
    path = themes / f"{name}.toml"
    path.write_text(body, encoding="utf-8")
    return path


class TestLoadHappyPaths:
    def test_partial_file_merges_over_the_default_baseline(self) -> None:
        theme = load_theme(
            """
            [theme]
            "chat.denial" = "#ff4488"
            "dashboard.border" = "blue"
            """,
            name="tweak",
        )
        assert theme.name == "tweak"
        assert theme.source == "<theme text>"
        assert theme.colour("chat.denial") == "#ff4488"
        assert theme.colour("dashboard.border") == "blue"
        # Unset tokens keep the default's values — the overlay's own
        # partial-set shape: a tweak sets one token, a fork restates all.
        assert theme.colour("chat.memory") == DEFAULT_THEME.colour("chat.memory")
        assert set(theme.colours) == set(DEFAULT_THEME.colours)

    def test_path_source_names_the_file_and_takes_the_stem(self, tmp_path: Path) -> None:
        path = _write_theme(
            tmp_path, "dusk", '[theme]\n"chat.memory" = "#000000"\n'
        )
        theme = load_theme(path)
        assert theme.name == "dusk"
        assert theme.source == str(path)
        assert theme.colour("chat.memory") == "#000000"

    def test_a_full_restatement_round_trips_a_builtin(self, tmp_path: Path) -> None:
        """The fork pattern: copy a builtin's table, edit from there.

        A file that restates the light builtin's every token loads back
        to exactly those colours — the copy the docs tell the operator
        to make is faithful.
        """
        lines = ["[theme]"] + [
            f'"{token}" = {value!r}'.replace("'", '"')
            for token, value in sorted(LIGHT_THEME.colours.items())
        ]
        path = _write_theme(tmp_path, "my-light", "\n".join(lines))
        theme = load_theme(path)
        assert dict(theme.colours) == dict(LIGHT_THEME.colours)
        assert theme.name == "my-light"

    def test_text_without_a_name_refuses(self) -> None:
        with pytest.raises(ThemeError, match="needs a name"):
            load_theme('[theme]\n"chat.memory" = "#000000"\n')


class TestLoadRefusals:
    """Every refusal names the file and the key — the overlay contract."""

    def test_not_toml_refuses_naming_the_origin(self, tmp_path: Path) -> None:
        path = _write_theme(tmp_path, "broken", "this is not toml =")
        with pytest.raises(ThemeError, match="not valid TOML") as exc_info:
            load_theme(path)
        assert str(path) in exc_info.value.message

    def test_unknown_section_refuses(self) -> None:
        with pytest.raises(ThemeError, match="outside the theme vocabulary"):
            load_theme("[colours]\nred = \"#ff0000\"\n", name="x")

    def test_theme_section_must_be_a_table(self) -> None:
        with pytest.raises(ThemeError, match=r"\[theme\] must be a table"):
            load_theme("theme = \"red\"\n", name="x")

    def test_unknown_key_refuses_naming_file_and_key(self, tmp_path: Path) -> None:
        path = _write_theme(tmp_path, "sneaky", '[theme]\nverbosity = "quiet"\n')
        with pytest.raises(ThemeError, match="not a theme token") as exc_info:
            load_theme(path)
        # The boundary, verbatim: a key that changes what is shown is a
        # policy change, and the refusal says so — naming both the file
        # and the key it refused.
        assert str(path) in exc_info.value.message
        assert "verbosity" in exc_info.value.message
        assert "policy change" in exc_info.value.message

    def test_a_layout_key_is_refused_like_any_other_unknown(self) -> None:
        with pytest.raises(ThemeError, match="not a theme token"):
            load_theme('[theme]\n"chat.columns" = 3\n', name="x")

    def test_bare_dotted_key_gets_the_quoting_hint(self) -> None:
        # `chat.memory = …` inside [theme] nests a table; TOML requires
        # quoting for a literal dotted key. The refusal names the fix.
        with pytest.raises(ThemeError, match="must be quoted"):
            load_theme("[theme]\nchat.memory = \"#000000\"\n", name="x")

    def test_non_string_value_refuses_with_its_type(self) -> None:
        with pytest.raises(ThemeError, match="must be a colour string, got int"):
            load_theme('[theme]\n"chat.memory" = 7\n', name="x")

    def test_text_value_rich_cannot_render_refuses(self) -> None:
        with pytest.raises(ThemeError, match="not a colour rich can render"):
            load_theme('[theme]\n"chat.memory" = "notacolour"\n', name="x")

    def test_alpha_in_a_text_token_refuses(self) -> None:
        # Translucency can make text invisible; rich refuses it first,
        # and the loader turns that into a named refusal.
        with pytest.raises(ThemeError, match="not a colour rich can render"):
            load_theme('[theme]\n"chat.memory" = "#7f7f7f80"\n', name="x")

    @pytest.mark.parametrize(
        "value",
        [
            "conceal",  # literally hides the text
            "blink",  # renders as unreadable strobing
            "strike",  # crosses the verdict out
            "reverse",  # inverts fg/bg — a distortion of the palette
            "red on blue",  # a background is a new rendering concept
            "underline2 red",
        ],
    )
    def test_hide_capable_attributes_refuse(self, value: str) -> None:
        with pytest.raises(ThemeError, match="attributes that can hide") as exc_info:
            load_theme(
                f'[theme]\n"dashboard.phase.failed" = "{value}"\n', name="x"
            )
        assert value in exc_info.value.message

    def test_unreadable_file_refuses(self, tmp_path: Path) -> None:
        with pytest.raises(ThemeError, match="unreadable"):
            load_theme(tmp_path / "nope.toml")


class TestSurfaceGrammar:
    """The one surface token: Textual colour forms, alpha allowed."""

    @pytest.mark.parametrize(
        "value",
        ["#fff", "#31d0e0", "#c8c8c80f", "rgb(49, 208, 224)", "rgba(0, 0, 0, 0.06)"],
    )
    def test_every_textual_form_is_accepted(self, value: str) -> None:
        theme = load_theme(
            f'[theme]\n"chat.surface" = "{value}"\n', name="x"
        )
        assert theme.colour("chat.surface") == value

    @pytest.mark.parametrize(
        "value",
        [
            "bold #fff",  # a surface is one colour, not a style
            "red",  # names need the renderer's own table; hex only
            "rgba(1, 2, 3, 1.5)",  # alpha out of range
            "rgb(300, 0, 0)",  # channel out of range
            "on #fff",
            "",
        ],
    )
    def test_off_grammar_surface_values_refuse(self, value: str) -> None:
        with pytest.raises(ThemeError):
            load_theme(f'[theme]\n"chat.surface" = "{value}"\n', name="x")


class TestResolve:
    """The door's one lookup: builtins, user files, and the precedence."""

    def test_every_builtin_resolves(self) -> None:
        # The #61 additions resolve like the three the roadmap shipped —
        # identity, not equality: the resolved object is the builtin the
        # surfaces render through.
        for name, theme in BUILTIN_THEMES.items():
            assert resolve_theme(name) is theme

    def test_a_user_file_resolves_by_name(self, tmp_path: Path) -> None:
        path = _write_theme(tmp_path, "dusk", '[theme]\n"chat.memory" = "#123456"\n')
        theme = resolve_theme("dusk", home=tmp_path)
        assert theme.name == "dusk"
        assert theme.source == str(path)
        assert theme.colour("chat.memory") == "#123456"

    def test_user_file_wins_over_the_builtin_of_the_same_name(
        self, tmp_path: Path
    ) -> None:
        """The precedence decision, pinned.

        "per-user overrides under PAA_HOME/themes/" (roadmap §2) — the
        user's ``default.toml`` overrides the shipped default, and the
        win is LOUD: ``source`` names the file that won, so an operator
        asking "why is my default amber?" has the answer on the theme
        object. The alternative — refusing the duplicate — would make
        the roadmap's own phrase a dead letter; and the registry's
        silent-shadow behaviour (a local row unreachable behind the
        builtin) is the failure mode this loudness exists to avoid.
        """
        path = _write_theme(
            tmp_path, "default", '[theme]\n"chat.trust" = "#abcdef"\n'
        )
        theme = resolve_theme("default", home=tmp_path)
        assert theme.source == str(path)
        assert theme.colour("chat.trust") == "#abcdef"
        # The rest still rides the shipped default baseline.
        assert theme.colour("chat.memory") == DEFAULT_THEME.colour("chat.memory")

    def test_unknown_name_refuses_listing_the_selectable(self, tmp_path: Path) -> None:
        _write_theme(tmp_path, "dusk", '[theme]\n"chat.memory" = "#123456"\n')
        with pytest.raises(ThemeError, match="no theme named 'solar'") as exc_info:
            resolve_theme("solar", home=tmp_path)
        # The refusal lists every selectable name — builtins and the
        # user's own files — so the typo is fixable from the message.
        for name in ("default", "high-contrast", "light", "dusk"):
            assert name in exc_info.value.message

    @pytest.mark.parametrize("name", ["../escape", "a/b", "", "."])
    def test_path_shaped_names_refuse(self, name: str) -> None:
        with pytest.raises(ThemeError, match="not a bare name"):
            resolve_theme(name, home=None)

    def test_theme_names_lists_builtins_then_user_files(self, tmp_path: Path) -> None:
        _write_theme(tmp_path, "zeta", '[theme]\n"chat.memory" = "#000000"\n')
        _write_theme(tmp_path, "alpha", '[theme]\n"chat.memory" = "#000000"\n')
        assert theme_names(tmp_path) == [
            "default",
            "high-contrast",
            "light",
            "dracula",
            "paper",
            "solarized-dark",
            "alpha",
            "zeta",
        ]
        # A user file shadowing a builtin is listed once, under the
        # builtin's position — it IS that name now.
        _write_theme(tmp_path, "light", '[theme]\n"chat.memory" = "#000000"\n')
        assert theme_names(tmp_path) == [
            "default",
            "high-contrast",
            "light",
            "dracula",
            "paper",
            "solarized-dark",
            "alpha",
            "zeta",
        ]

    def test_theme_names_without_a_home_is_the_builtins(self) -> None:
        assert theme_names(None) == list(BUILTIN_THEME_NAMES)

    def test_resolving_never_widens_the_model(self, tmp_path: Path) -> None:
        """Whatever the source, the resolved object is the same closed
        model — a user file cannot smuggle a field the builtins lack."""
        _write_theme(tmp_path, "dusk", '[theme]\n"chat.memory" = "#123456"\n')
        theme = resolve_theme("dusk", home=tmp_path)
        assert isinstance(theme, Theme)
        assert set(theme.colours) == set(DEFAULT_THEME.colours)
