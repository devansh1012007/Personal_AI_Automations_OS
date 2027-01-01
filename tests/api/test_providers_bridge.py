"""Tests for OpenAICompatibleProvider.list_models() and paa.api.providers_bridge."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from dotenv import dotenv_values

from paa.api.providers_bridge import (
    ProviderUpsertRequest,
    SelectModelRequest,
    list_providers_and_models,
    probe_provider,
    remove_provider,
    select_active_model,
    upsert_provider,
)
from paa.config import (
    ModelSettings,
    Settings,
    reset_dotenv_cache,
    reset_settings_cache,
)
from paa.models.openai_compatible_provider import OpenAICompatibleProvider

_HOSTED_ENV_VARS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "TOGETHER_API_KEY",
    "DEEPSEEK_API_KEY",
    "XAI_API_KEY",
    "MISTRAL_API_KEY",
    "FIREWORKS_API_KEY",
    "PERPLEXITY_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "AZURE_OPENAI_KEY",
)


def _clear_hosted_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in _HOSTED_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    reset_dotenv_cache()
    reset_settings_cache()


def _make_settings(tmp_path: Path, descriptors_file: Path | None = None) -> Settings:
    models = ModelSettings(
        provider_descriptors_file=str(descriptors_file) if descriptors_file else "",
    )
    return Settings(home=tmp_path / "home", models=models)


# ---------------------------------------------------------------------------
# OpenAICompatibleProvider.list_models()
# ---------------------------------------------------------------------------


async def test_list_models_parses_openai_data_sorted_unique() -> None:
    seen_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(dict(request.headers))
        assert request.method == "GET"
        assert request.url.path == "/v1/models"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "z-model"},
                    {"id": "a-model"},
                    {"id": "z-model"},
                    {"id": ""},
                    {"not_id": "ignored"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            "a-model",
            base_url="http://mock.local",
            api_key="test-token",
            client=client,
        )
        result = await provider.list_models()

    assert result == ["a-model", "z-model"]
    assert seen_headers.get("authorization") == "Bearer test-token"


async def test_list_models_parses_models_fallback() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"models": [{"name": "beta"}, "alpha", {"id": "gamma"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            "alpha",
            base_url="http://mock.local",
            client=client,
        )
        result = await provider.list_models()

    assert result == ["alpha", "beta", "gamma"]


async def test_list_models_returns_empty_on_http_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            "m",
            base_url="http://mock.local",
            client=client,
        )
        assert await provider.list_models() == []


async def test_list_models_returns_empty_on_network_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            "m",
            base_url="http://mock.local",
            client=client,
        )
        assert await provider.list_models() == []


async def test_list_models_respects_no_models_listing() -> None:
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"data": [{"id": "should-not-appear"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleProvider(
            "sonar",
            base_url="http://mock.local",
            no_models_listing=True,
            client=client,
        )
        assert await provider.list_models() == []
    assert not called


# ---------------------------------------------------------------------------
# list_providers_and_models(): configured-only filtering
# ---------------------------------------------------------------------------


def test_available_models_excludes_unconfigured_providers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    settings = _make_settings(tmp_path)

    catalog = list_providers_and_models(settings)
    available_provider_ids = {m.provider_id for m in catalog.available_models}

    assert "echo" in available_provider_ids
    assert "anthropic" not in available_provider_ids
    assert "openai" not in available_provider_ids
    assert "groq" not in available_provider_ids

    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-configured")
    reset_settings_cache()
    catalog_with_key = list_providers_and_models(settings)
    ids_with_key = {m.provider_id for m in catalog_with_key.available_models}
    assert "openai" in ids_with_key
    assert "anthropic" not in ids_with_key


# ---------------------------------------------------------------------------
# upsert_provider() / remove_provider()
# ---------------------------------------------------------------------------


def test_upsert_custom_provider_keeps_secret_only_in_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    env_file = tmp_path / ".env"
    desc_file = tmp_path / "providers.json"
    settings = _make_settings(tmp_path, desc_file)

    secret = "sk-super-secret-value-12345"
    summary = upsert_provider(
        ProviderUpsertRequest(
            id="my_gateway",
            name="My Gateway",
            kind="openai_compat",
            api_key=secret,
            base_url="https://gateway.example.com",
            default_model="custom-llm-1",
            models=["custom-llm-1", "custom-llm-2"],
        ),
        settings=settings,
        env_path=env_file,
    )

    assert summary.id == "my_gateway"
    assert summary.is_custom is True
    assert summary.has_key is True
    assert summary.configured is True
    assert summary.env_var == "MY_GATEWAY_API_KEY"
    assert summary.models == ["custom-llm-1", "custom-llm-2"]

    # Secret MUST exist only in .env and NEVER in the JSON descriptor file.
    env_data = dotenv_values(env_file)
    assert env_data.get("MY_GATEWAY_API_KEY") == secret
    raw_json = desc_file.read_text(encoding="utf-8")
    assert secret not in raw_json
    parsed = json.loads(raw_json)
    assert parsed["providers"][0]["id"] == "my_gateway"
    assert "api_key" not in parsed["providers"][0]

    # Updating rotates the key without clobbering existing model list.
    updated = upsert_provider(
        ProviderUpsertRequest(
            id="my_gateway",
            api_key="sk-rotated-67890",
        ),
        settings=settings,
        env_path=env_file,
    )
    assert updated.models == ["custom-llm-1", "custom-llm-2"]
    assert dotenv_values(env_file).get("MY_GATEWAY_API_KEY") == "sk-rotated-67890"
    assert "sk-rotated-67890" not in desc_file.read_text(encoding="utf-8")


def test_upsert_provider_rejects_invalid_slug(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    with pytest.raises(ValueError, match="invalid provider id"):
        upsert_provider(
            ProviderUpsertRequest(id="bad id with spaces!"),
            settings=settings,
            env_path=tmp_path / ".env",
        )


def test_remove_provider_cleans_descriptor_and_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    env_file = tmp_path / ".env"
    desc_file = tmp_path / "providers.json"
    settings = _make_settings(tmp_path, desc_file)

    upsert_provider(
        ProviderUpsertRequest(
            id="temp-gw",
            kind="openai_compat",
            api_key="sk-temp-key",
            base_url="https://temp.example.com",
            default_model="temp-1",
        ),
        settings=settings,
        env_path=env_file,
    )
    assert remove_provider("temp-gw", settings=settings, env_path=env_file) is True
    assert "MY_TEMP" not in env_file.read_text(encoding="utf-8")
    assert dotenv_values(env_file).get("TEMP_GW_API_KEY") is None
    assert json.loads(desc_file.read_text(encoding="utf-8"))["providers"] == []

    # Built-in provider removal clears its API key from .env.
    upsert_provider(
        ProviderUpsertRequest(id="openai", api_key="sk-openai-temp"),
        settings=settings,
        env_path=env_file,
    )
    assert dotenv_values(env_file).get("OPENAI_API_KEY") == "sk-openai-temp"
    assert remove_provider("openai", settings=settings, env_path=env_file) is True
    assert dotenv_values(env_file).get("OPENAI_API_KEY") is None


# ---------------------------------------------------------------------------
# select_active_model()
# ---------------------------------------------------------------------------


def test_select_active_model_validates_configuration(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    env_file = tmp_path / ".env"
    settings = _make_settings(tmp_path)

    with pytest.raises(ValueError, match="not configured"):
        select_active_model(
            SelectModelRequest(provider_id="anthropic", model_id="claude-sonnet-5"),
            settings=settings,
            env_path=env_file,
        )

    # Without persist=True, .env is not touched.
    res_ephemeral = select_active_model(
        SelectModelRequest(provider_id="echo", model_id="echo-1", persist=False),
        settings=settings,
        env_path=env_file,
    )
    assert res_ephemeral.active_provider == "echo"
    assert res_ephemeral.active_model == "echo-1"
    assert res_ephemeral.persisted is False
    assert not env_file.exists()

    # Configure openai and persist selection.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-active-test")
    res_saved = select_active_model(
        SelectModelRequest(provider_id="openai", model_id="gpt-4o-mini", persist=True),
        settings=settings,
        env_path=env_file,
    )
    assert res_saved.active_provider == "openai"
    assert res_saved.active_model == "gpt-4o-mini"
    assert res_saved.persisted is True
    saved = dotenv_values(env_file)
    assert saved.get("PAA_CHAT__MODEL") == "openai/gpt-4o-mini"
    assert saved.get("PAA_MODELS__ESCALATION_PROVIDER") == "openai"
    assert saved.get("PAA_MODELS__ESCALATION_MODEL") == "gpt-4o-mini"


# ---------------------------------------------------------------------------
# probe_provider()
# ---------------------------------------------------------------------------


async def test_probe_provider_echo_and_unknown(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    echo_res = await probe_provider("echo", settings=settings)
    assert echo_res.reachable is True
    assert echo_res.models == ["echo-1"]

    unknown_res = await probe_provider("nonexistent_xyz", settings=settings)
    assert unknown_res.reachable is False
    assert unknown_res.error is not None
