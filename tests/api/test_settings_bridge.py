"""Tests for settings schema introspection and atomic .env persistence bridge."""

from __future__ import annotations

import stat
import sys
import warnings
from pathlib import Path

import pytest

from paa.api.settings_bridge import (
    TOPIC_DEFINITIONS,
    apply_settings_patch,
    get_settings_schema,
    preview_settings_patch,
    reset_setting_key,
)
from paa.config import (
    Settings,
    reset_dotenv_cache,
    reset_settings_cache,
    set_env_key,
    unset_env_key,
)


class TestEnvKeyHelpers:
    """Tests for generalized set_env_key and unset_env_key in paa.config."""

    def test_set_env_key_default_comment_preserved(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        set_env_key(env_file, "PAA_CHAT__MODEL", "echo")
        content = env_file.read_text(encoding="utf-8")
        assert "# written by `paa chat` (/model save)" in content
        assert "PAA_CHAT__MODEL=echo" in content
        mode = stat.S_IMODE(env_file.stat().st_mode)
        assert mode == 0o600

    def test_set_env_key_custom_comment(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        set_env_key(
            env_file,
            "PAA_API_PORT",
            "9000",
            comment="written by settings studio",
        )
        content = env_file.read_text(encoding="utf-8")
        assert "# written by settings studio" in content
        assert "PAA_API_PORT=9000" in content

    def test_unset_env_key_missing_file_returns_false(self, tmp_path: Path) -> None:
        assert unset_env_key(tmp_path / ".env", "PAA_API_PORT") is False

    def test_unset_env_key_missing_key_returns_false(self, tmp_path: Path) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text("# header\nFOO=bar\n", encoding="utf-8")
        assert unset_env_key(env_file, "PAA_API_PORT") is False
        assert env_file.read_text(encoding="utf-8") == "# header\nFOO=bar\n"

    def test_unset_env_key_removes_key_and_preserves_comments(
        self, tmp_path: Path
    ) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text(
            "# keep comment\n"
            "KEEP_ME=1\n"
            "PAA_API_PORT=9000\n"
            "# another comment\n"
            "PAA_API_PORT=9001\n"
            "ALSO_KEEP=hello\n",
            encoding="utf-8",
        )
        assert unset_env_key(env_file, "PAA_API_PORT") is True
        content = env_file.read_text(encoding="utf-8")
        assert "PAA_API_PORT" not in content
        assert "# keep comment" in content
        assert "# another comment" in content
        assert "KEEP_ME=1" in content
        assert "ALSO_KEEP=hello" in content

    def test_unset_env_key_rejects_invalid_key(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="not a dotenv key"):
            unset_env_key(tmp_path / ".env", "BAD=KEY")


class TestSettingsSchema:
    """Tests for dynamic Settings schema introspection."""

    def test_all_top_level_settings_fields_are_covered(self, tmp_path: Path) -> None:
        settings = Settings(_env_file=None)
        schema = get_settings_schema(settings=settings, env_path=tmp_path / ".env")
        field_names = {f.name for f in schema.fields}

        for top_name in Settings.model_fields:
            covered = top_name in field_names or any(
                name.startswith(f"{top_name}.") for name in field_names
            )
            assert covered, f"Settings field {top_name!r} missing from schema"

        valid_topics = {tid for tid, _ in TOPIC_DEFINITIONS}
        assert len(valid_topics) == 14
        assert all(f.topic in valid_topics for f in schema.fields)
        assert schema.total_count == len(schema.fields)
        assert sum(t.count for t in schema.topics) == schema.total_count

    def test_no_fastapi_import_in_bridge(self) -> None:
        import subprocess

        source_path = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "paa"
            / "api"
            / "settings_bridge.py"
        )
        text = source_path.read_text(encoding="utf-8")
        assert "import fastapi" not in text
        assert "from fastapi" not in text
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, paa.api.settings_bridge; assert 'fastapi' not in sys.modules",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, proc.stderr

    def test_settings_default_emits_zero_deprecations(self) -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            Settings(_env_file=None)
        deprecations = [w for w in caught if issubclass(w.category, DeprecationWarning)]
        assert deprecations == [], [str(w.message) for w in deprecations]

    def test_secret_masking_in_schema_and_diff(self, tmp_path: Path) -> None:
        secret_value = "super-sensitive-api-credential-12345"
        settings = Settings(
            _env_file=None,
            api_token=secret_value,
            ambient={"telegram": {"bot_token": "tg-bot-xyz-999"}},
        )
        schema = get_settings_schema(settings=settings, env_path=tmp_path / ".env")
        by_name = {f.name: f for f in schema.fields}

        api_tok = by_name["api_token"]
        assert api_tok.is_secret is True
        assert api_tok.is_set is True
        assert api_tok.current_value == "***"
        assert secret_value not in schema.model_dump_json()

        tg_tok = by_name["ambient.telegram.bot_token"]
        assert tg_tok.is_secret is True
        assert tg_tok.is_set is True
        assert tg_tok.current_value == "***"
        assert "tg-bot-xyz-999" not in schema.model_dump_json()

        unset_settings = Settings(_env_file=None, api_token=None)
        unset_schema = get_settings_schema(
            settings=unset_settings, env_path=tmp_path / ".env"
        )
        unset_tok = next(f for f in unset_schema.fields if f.name == "api_token")
        assert unset_tok.is_set is False
        assert unset_tok.current_value is None

        new_secret = "rotated-secret-value-67890"
        preview = preview_settings_patch(
            {"api_token": new_secret},
            settings=settings,
            env_path=tmp_path / ".env",
        )
        assert preview.valid is True
        assert len(preview.diffs) == 1
        assert preview.diffs[0].old_value == "***"
        assert preview.diffs[0].new_value == "***"
        assert secret_value not in preview.model_dump_json()
        assert new_secret not in preview.model_dump_json()


class TestSettingsPatchLifecycle:
    """Tests for preview, atomic apply, cache refresh, and reset."""

    def test_preview_rejects_invalid_types_ranges_and_unknown_keys(
        self, tmp_path: Path
    ) -> None:
        env_file = tmp_path / ".env"
        settings = Settings(_env_file=None)

        preview = preview_settings_patch(
            {
                "api_port": 70000,
                "context.token_ceiling": "not-an-int",
                "does_not_exist": True,
            },
            settings=settings,
            env_path=env_file,
        )
        assert preview.valid is False
        assert "api_port" in preview.errors
        assert "context.token_ceiling" in preview.errors
        assert "does_not_exist" in preview.errors
        assert not env_file.exists()

    def test_preview_catches_cross_field_validator(self, tmp_path: Path) -> None:
        settings = Settings(_env_file=None)
        preview = preview_settings_patch(
            {"context.density_hydrate": 0.9, "context.density_proceed": 0.5},
            settings=settings,
            env_path=tmp_path / ".env",
        )
        assert preview.valid is False
        assert preview.errors

    def test_apply_persists_atomically_refreshes_cache_and_resets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env_file = tmp_path / ".env"
        env_file.write_text("# operator note\nUNRELATED=keep\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        reset_dotenv_cache()
        reset_settings_cache()

        bad = apply_settings_patch(
            {"api_port": 0},
            env_path=env_file,
            persist=True,
        )
        assert bad.persisted is False
        assert bad.applied == []
        assert "api_port" in bad.errors
        assert "PAA_API_PORT" not in env_file.read_text(encoding="utf-8")

        good = apply_settings_patch(
            {"api_port": 9123, "chat.streaming": False},
            env_path=env_file,
            persist=True,
        )
        assert good.persisted is True
        assert good.errors == {}
        assert "api_port" in good.applied
        assert "chat.streaming" in good.applied
        assert "api_port" in good.requires_restart
        assert "chat.streaming" not in good.requires_restart

        text = env_file.read_text(encoding="utf-8")
        assert "# operator note" in text
        assert "UNRELATED=keep" in text
        assert "PAA_API_PORT=9123" in text
        assert "PAA_CHAT__STREAMING=false" in text

        removed = reset_setting_key("api_port", env_path=env_file)
        assert removed is True
        assert "PAA_API_PORT" not in env_file.read_text(encoding="utf-8")
        assert "PAA_CHAT__STREAMING=false" in env_file.read_text(encoding="utf-8")
        assert reset_setting_key("api_port", env_path=env_file) is False

        with pytest.raises(KeyError, match="unknown setting"):
            reset_setting_key("nonexistent.setting", env_path=env_file)

        reset_dotenv_cache()
        reset_settings_cache()

    def test_secret_classification_excludes_numeric_and_env_names_and_includes_dsns(
        self, tmp_path: Path
    ) -> None:
        dsn_secret = "postgresql://alice:s3cr3t@db.internal:5432/paa"
        redis_secret = "redis://:r3d1s-pass@cache.internal:6379/0"
        settings = Settings(
            _env_file=None,
            storage={"postgres_dsn": dsn_secret, "redis_url": redis_secret},
        )
        schema = get_settings_schema(settings=settings, env_path=tmp_path / ".env")
        by_name = {f.name: f for f in schema.fields}

        for non_secret in (
            "context.token_ceiling",
            "context.worker_token_ceiling",
            "context.chars_per_token",
            "chat.token_budget",
            "models.escalation_api_key_env",
            "storage.qdrant_api_key_env",
            "storage.s3_secret_key_env",
            "mcp.token_env",
        ):
            assert by_name[non_secret].is_secret is False, non_secret
            assert by_name[non_secret].type_kind != "secret", non_secret

        for secret_field in ("storage.postgres_dsn", "storage.redis_url"):
            assert by_name[secret_field].is_secret is True, secret_field
            assert by_name[secret_field].current_value == "***"
        assert dsn_secret not in schema.model_dump_json()
        assert redis_secret not in schema.model_dump_json()

    def test_multiline_value_cannot_inject_env_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from dotenv import dotenv_values

        env_file = tmp_path / ".env"
        monkeypatch.chdir(tmp_path)
        reset_dotenv_cache()
        reset_settings_cache()

        payload = "line1\nPAA_ALLOW_NON_LOOPBACK=true\r\nline3"
        res = apply_settings_patch(
            {"chat.persona": payload},
            env_path=env_file,
            persist=True,
        )
        assert res.persisted is True
        assert res.errors == {}

        parsed = dotenv_values(env_file)
        assert "PAA_ALLOW_NON_LOOPBACK" not in parsed
        raw_lines = [
            line
            for line in env_file.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        assert len(raw_lines) == 1
        assert raw_lines[0].startswith('PAA_CHAT__PERSONA="')
        assert "\\nPAA_ALLOW_NON_LOOPBACK=true\\r\\n" in raw_lines[0]

        with pytest.raises(ValueError, match="not a dotenv key"):
            set_env_key(env_file, "BAD\rKEY", "value")

    def test_set_env_keys_writes_atomically_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.config as paa_config

        env_file = tmp_path / ".env"
        env_file.write_text(
            "# header\n"
            "PAA_API_PORT=8000\n"
            "REMOVE_ME=1\n"
            "KEEP=yes\n",
            encoding="utf-8",
        )
        write_calls = 0
        real_write = paa_config._atomic_write_text

        def counting_write(path: Path, text: str) -> None:
            nonlocal write_calls
            write_calls += 1
            real_write(path, text)

        monkeypatch.setattr(paa_config, "_atomic_write_text", counting_write)

        paa_config.set_env_keys(
            env_file,
            {
                "PAA_API_PORT": "9090",
                "REMOVE_ME": None,
                "NEW_KEY": "hello world",
            },
            comment="atomic batch",
        )
        assert write_calls == 1
        content = env_file.read_text(encoding="utf-8")
        assert "# header" in content
        assert "KEEP=yes" in content
        assert "REMOVE_ME" not in content
        assert "PAA_API_PORT=9090" in content
        assert 'NEW_KEY="hello world"' in content
        assert "# atomic batch" in content

    def test_build_patched_settings_for_session_apply(self) -> None:
        from paa.api.settings_bridge import build_patched_settings

        base = Settings(_env_file=None, api_port=8000)
        patched, res = build_patched_settings(
            {"api_port": 9456, "chat.streaming": False},
            settings=base,
        )
        assert res.errors == {}
        assert res.persisted is False
        assert patched.api_port == 9456
        assert patched.chat.streaming is False
        assert base.api_port == 8000

        unchanged, bad = build_patched_settings({"api_port": 0}, settings=base)
        assert "api_port" in bad.errors
        assert unchanged is base

    def test_masked_secret_sentinel_does_not_overwrite_dotenv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        env_file = tmp_path / ".env"
        original_secret = "dummy-secret-val"
        env_file.write_text(f"PAA_API_TOKEN={original_secret}\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        reset_dotenv_cache()
        reset_settings_cache()

        settings = Settings(_env_file=None, api_token=original_secret)
        preview = preview_settings_patch(
            {"api_token": "***"},
            settings=settings,
            env_path=env_file,
        )
        assert preview.valid is True
        assert preview.diffs == []
        assert preview.errors == {}

        res = apply_settings_patch(
            {"api_token": "***"},
            settings=settings,
            env_path=env_file,
            persist=True,
        )
        assert res.errors == {}
        assert res.applied == []
        assert res.persisted is False
        assert env_file.read_text(encoding="utf-8") == f"PAA_API_TOKEN={original_secret}\n"

    def test_set_env_keys_drops_duplicate_existing_lines(self, tmp_path: Path) -> None:
        import paa.config as paa_config

        nested_env = tmp_path / "subdir" / ".env"
        paa_config.set_env_keys(nested_env, {"DUP_KEY": "first"})
        nested_env.write_text(
            "# header\nDUP_KEY=old1\nKEEP=1\nDUP_KEY=old2\n",
            encoding="utf-8",
        )
        paa_config.set_env_keys(nested_env, {"DUP_KEY": "updated"})
        content = nested_env.read_text(encoding="utf-8")
        assert content.count("DUP_KEY=") == 1
        assert "DUP_KEY=updated" in content
        assert "KEEP=1" in content
