"""Chat-model resolution and ``/model save`` persistence (issue #56).

``paa init`` writes ``PAA_MODELS__LOCAL_PROVIDER``; chat used to read only
``ChatSettings.model``, so an operator's provider choice silently never
reached the chat surface. :func:`paa.config.resolve_chat_model` is the one
documented precedence (``--model`` > an explicit ``PAA_CHAT__MODEL`` > the
models layer's provider, adopted only when chat itself is untouched > the
``echo`` default) and :func:`paa.config.set_env_key` is the one writer
``/model save`` uses. This file pins both contracts:

* the resolution table — all four sources, every precedence conflict, the
  unknown-adopted-provider warning fallback, and the trap where an
  *explicit* ``PAA_CHAT__MODEL=echo`` must stay an explicit choice rather
  than being mistaken for "not configured";
* ``set_env_key`` — update in place, append, byte-for-byte preservation of
  every other line, the atomic temp+replace behaviour, and the provenance
  comment a fresh file carries.

The persistence door itself (``/model save``) is opt-in via
``ChatSettings.save_model_choice`` — default off, so a default deployment
never sees a config-file write from a slash command.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest
from dotenv import dotenv_values

from paa.config import (
    CHAT_MODEL_ENV_KEY,
    ChatModelSource,
    ChatSettings,
    ModelSettings,
    chat_model_source_label,
    resolve_chat_model,
    set_env_key,
)


def _chat(**kwargs: str) -> ChatSettings:
    return ChatSettings(**kwargs)


def _models(local_provider: str) -> ModelSettings:
    return ModelSettings(local_provider=local_provider)


class TestResolveChatModel:
    """The four-source precedence table, including the conflicts."""

    @pytest.mark.parametrize(
        ("cli_model", "chat_kwargs", "local_provider", "expected"),
        [
            # Source 4: nothing configured anywhere — the offline default.
            (
                None,
                {},
                "echo",
                ("echo", "default-echo"),
            ),
            # Source 2 (the trap): an explicit PAA_CHAT__MODEL=echo reaches
            # ChatSettings with "model" in model_fields_set — it is an
            # operator choice, never "not configured", even though the value
            # equals the default.
            (
                None,
                {"model": "echo"},
                "echo",
                ("echo", "chat-env"),
            ),
            # Source 3: chat left at its default, the models layer
            # configured to a known local row — chat adopts it.
            (
                None,
                {},
                "ollama",
                ("ollama", "models-local-provider"),
            ),
            # Source 3 with a hosted row too: the adoption is by registry
            # knowledge, not by locality.
            (
                None,
                {},
                "anthropic",
                ("anthropic", "models-local-provider"),
            ),
            # Precedence 1 > 2: --model beats an explicit chat.model.
            (
                "ollama",
                {"model": "anthropic"},
                "anthropic",
                ("ollama", "cli-flag"),
            ),
            # Precedence 1 holds even when the flag "downgrades" to echo.
            (
                "echo",
                {"model": "anthropic"},
                "ollama",
                ("echo", "cli-flag"),
            ),
            # Precedence 2 > 3: an explicit chat.model beats the adopted
            # provider.
            (
                None,
                {"model": "anthropic"},
                "ollama",
                ("anthropic", "chat-env"),
            ),
            # Precedence 2 > 3 with echo: the explicit echo choice is not
            # overridden by the models layer's provider.
            (
                None,
                {"model": "echo"},
                "ollama",
                ("echo", "chat-env"),
            ),
        ],
        ids=[
            "nothing-set-is-default-echo",
            "explicit-env-echo-is-chat-env",
            "untouched-chat-adopts-known-local-provider",
            "untouched-chat-adopts-any-known-provider",
            "cli-flag-beats-explicit-chat-model",
            "cli-flag-echo-beats-everything",
            "explicit-chat-model-beats-adoption",
            "explicit-env-echo-beats-adoption",
        ],
    )
    def test_resolution_table(
        self,
        cli_model: str | None,
        chat_kwargs: dict[str, str],
        local_provider: str,
        expected: tuple[str, ChatModelSource],
    ) -> None:
        resolved = resolve_chat_model(
            cli_model, _chat(**chat_kwargs), _models(local_provider)
        )
        assert resolved == expected

    def test_explicit_env_echo_is_chat_env_not_default_echo(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``PAA_CHAT__MODEL=echo`` is an explicit choice (chat-env).

        The resolver detects explicitness via ``model_fields_set``, so the
        value that happens to equal the default still counts as configured
        — it must not be demoted to ``default-echo`` or re-resolved through
        the models layer. The env spelling is exactly what ``/model save``
        writes, so the round trip has to hold.
        """
        from paa.config import Settings, reset_settings_cache

        monkeypatch.setenv("PAA_CHAT__MODEL", "echo")
        monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "ollama")
        reset_settings_cache()
        try:
            settings = Settings(_env_file=None)
            assert settings.chat.model_fields_set == {"model"}
            assert resolve_chat_model(None, settings.chat, settings.models) == (
                "echo",
                "chat-env",
            )
        finally:
            reset_settings_cache()

    def test_an_unknown_adopted_provider_falls_back_to_echo_loudly(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A typo in PAA_MODELS__LOCAL_PROVIDER warns and degrades to echo.

        Boot must survive the typo (the runtime layer's slot is not the
        chat surface's to refuse), but never silently: the UserWarning
        names the unknown provider and the doors that can fix it.
        """
        with pytest.warns(UserWarning, match="not-a-provider"):
            model, source = resolve_chat_model(
                None, _chat(), _models("not-a-provider")
            )
        assert model == "echo"
        assert source == "default-echo"

    def test_a_typed_cli_model_is_not_validated_by_the_resolver(self) -> None:
        """The resolver only *attributes*; the CLI door validates names.

        ``--model not-a-provider`` returns the flag's value unchanged with
        its cli-flag attribution — ``paa chat``'s ``_check_model`` turns it
        into the named refusal, and the resolver must not second-guess an
        explicit flag (the attribution is about provenance, not worth).
        """
        model, source = resolve_chat_model(
            "not-a-provider", _chat(), _models("echo")
        )
        assert model == "not-a-provider"
        assert source == "cli-flag"


class TestChatModelSourceLabel:
    """Every source renders a human label; untracked renders as nothing."""

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            ("cli-flag", "from --model"),
            ("chat-env", "from PAA_CHAT__MODEL"),
            ("models-local-provider", "from PAA_MODELS__LOCAL_PROVIDER"),
            ("default-echo", "default; configure with paa init or --model"),
            ("in-session", "set in-session via /model"),
        ],
    )
    def test_known_sources_render_their_label(
        self, source: str, expected: str
    ) -> None:
        assert chat_model_source_label(source) == expected

    def test_untracked_renders_as_an_empty_string(self) -> None:
        """``None`` (a wiring without source tracking) omits the attribution."""
        assert chat_model_source_label(None) == ""

    def test_an_unknown_source_renders_as_an_empty_string(self) -> None:
        assert chat_model_source_label("mystery-source") == ""


class TestSetEnvKey:
    """The one writer ``/model save`` uses: minimal, atomic, byte-honest."""

    def test_a_missing_file_is_created_with_a_provenance_comment(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / ".env"
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert path.read_text(encoding="utf-8") == (
            f"# written by `paa chat` (/model save)\n{CHAT_MODEL_ENV_KEY}=ollama\n"
        )

    def test_a_missing_key_is_appended_below_the_existing_body(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / ".env"
        path.write_text("PAA_HOME=/tmp/one\n", encoding="utf-8")
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert path.read_text(encoding="utf-8") == (
            "PAA_HOME=/tmp/one\n"
            "\n"
            "# written by `paa chat` (/model save)\n"
            f"{CHAT_MODEL_ENV_KEY}=ollama\n"
        )

    def test_an_existing_key_is_updated_in_place(self, tmp_path: Path) -> None:
        """The replacement happens on the key's own line, not at the end."""
        path = tmp_path / ".env"
        path.write_text(
            "# operator comment\n"
            f"{CHAT_MODEL_ENV_KEY}=echo\n"
            "PAA_HOME=/tmp/one\n",
            encoding="utf-8",
        )
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert path.read_text(encoding="utf-8") == (
            "# operator comment\n"
            f"{CHAT_MODEL_ENV_KEY}=ollama\n"
            "PAA_HOME=/tmp/one\n"
        )

    def test_other_lines_survive_byte_for_byte(self, tmp_path: Path) -> None:
        """Comments, blanks and neighbours are untouched — only ``key`` moves.

        The ``.env`` is the operator's file: a writer that reflowed their
        comments or re-quoted their values would be a side effect, not a
        save.
        """
        body = (
            "# top comment with  extra   spacing\n"
            "\n"
            "PAA_HOME = /tmp/one  \n"
            "QUOTED=\"a value with spaces\"\n"
            f"# another comment about {CHAT_MODEL_ENV_KEY}\n"
            f"{CHAT_MODEL_ENV_KEY} = echo   \n"
            "TRAILING=newer\n"
        )
        path = tmp_path / ".env"
        path.write_bytes(body.encode("utf-8"))
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert path.read_text(encoding="utf-8") == (
            "# top comment with  extra   spacing\n"
            "\n"
            "PAA_HOME = /tmp/one  \n"
            "QUOTED=\"a value with spaces\"\n"
            f"# another comment about {CHAT_MODEL_ENV_KEY}\n"
            f"{CHAT_MODEL_ENV_KEY}=ollama\n"
            "TRAILING=newer\n"
        )

    def test_a_value_needing_quotes_survives_the_dotenv_round_trip(
        self, tmp_path: Path
    ) -> None:
        """The writer quotes exactly when dotenv would misread the value."""
        path = tmp_path / ".env"
        value = "model with # hash"
        set_env_key(path, CHAT_MODEL_ENV_KEY, value)
        assert dotenv_values(path)[CHAT_MODEL_ENV_KEY] == value
        set_env_key(path, CHAT_MODEL_ENV_KEY, "plain")
        assert dotenv_values(path)[CHAT_MODEL_ENV_KEY] == "plain"

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
    def test_a_new_env_file_is_owner_only(self, tmp_path: Path) -> None:
        path = tmp_path / ".env"
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
    def test_an_existing_env_file_keeps_its_permissions(self, tmp_path: Path) -> None:
        path = tmp_path / ".env"
        path.write_text("PAA_HOME=/tmp/one\n", encoding="utf-8")
        path.chmod(0o600)
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

    def test_the_write_leaves_no_temp_file_behind(self, tmp_path: Path) -> None:
        """Atomicity's observable half: temp + replace, nothing stranded.

        The temp file lives in the target's directory (so ``os.replace`` is
        a same-filesystem rename) and is gone afterwards — no partial file,
        no litter beside the operator's ``.env``.
        """
        path = tmp_path / ".env"
        path.write_text("PAA_HOME=/tmp/one\n", encoding="utf-8")
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert path.is_file()
        assert list(tmp_path.iterdir()) == [path]

    def test_an_update_also_leaves_no_temp_file_behind(self, tmp_path: Path) -> None:
        path = tmp_path / ".env"
        path.write_text(f"{CHAT_MODEL_ENV_KEY}=echo\n", encoding="utf-8")
        set_env_key(path, CHAT_MODEL_ENV_KEY, "ollama")
        assert list(tmp_path.iterdir()) == [path]

    @pytest.mark.parametrize(
        "bad_key", ["", " spaced ", "has=equals", "has\nnewline"]
    )
    def test_an_implausible_key_is_refused(self, tmp_path: Path, bad_key: str) -> None:
        path = tmp_path / ".env"
        with pytest.raises(ValueError, match="not a dotenv key"):
            set_env_key(path, bad_key, "ollama")
        assert not path.exists()


class TestSaveModelChoiceOptIn:
    """The persistence door is the operator's word, not a side effect."""

    def test_save_model_choice_defaults_to_off(self, paa_home: Path) -> None:
        assert ChatSettings().save_model_choice is False

    def test_the_env_key_name_is_the_chat_settings_slot(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What ``/model save`` writes is what the next boot reads."""
        from paa.config import Settings, reset_settings_cache

        monkeypatch.setenv(CHAT_MODEL_ENV_KEY, "ollama")
        reset_settings_cache()
        try:
            settings = Settings(_env_file=None)
            assert settings.chat.model == "ollama"
            assert resolve_chat_model(None, settings.chat, settings.models) == (
                "ollama",
                "chat-env",
            )
        finally:
            reset_settings_cache()
