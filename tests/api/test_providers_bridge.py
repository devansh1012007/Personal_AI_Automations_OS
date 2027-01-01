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


async def test_probe_builtin_ollama_openai_and_generic(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paa.api import providers_bridge as pb

    settings = _make_settings(tmp_path)

    class FakeOllama:
        def __init__(self, model: str, *, base_url: str) -> None:
            self.base_url = base_url

        async def list_models(self) -> list[str]:
            return ["llama3.2:3b", "qwen2.5:3b"]

        async def healthcheck(self) -> bool:
            return True

        async def aclose(self) -> None:
            return None

    class FakeOpenAI:
        def __init__(self, model: str, **kwargs: object) -> None:
            self.kwargs = kwargs

        async def list_models(self) -> list[str]:
            return ["gpt-4o-mini"]

        async def healthcheck(self) -> bool:
            return True

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(pb, "OllamaProvider", FakeOllama)
    monkeypatch.setattr(pb, "OpenAICompatibleProvider", FakeOpenAI)

    ollama_res = await probe_provider("ollama", settings=settings)
    assert ollama_res.reachable is True
    assert ollama_res.models == ["llama3.2:3b", "qwen2.5:3b"]

    openai_res = await probe_provider("openai", settings=settings)
    assert openai_res.reachable is True
    assert openai_res.models == ["gpt-4o-mini"]

    # Anthropic/Gemini hit _probe_generic_http
    class FakeAsyncClient:
        def __init__(self, *, timeout: float) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> FakeAsyncClient:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def get(self, url: str, *, headers: dict[str, str]) -> httpx.Response:
            assert headers.get("authorization") == "Bearer sk-anth-test"
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-sonnet-5"}, {"id": "claude-haiku-4"}]},
            )

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-anth-test")
    monkeypatch.setattr(pb.httpx, "AsyncClient", FakeAsyncClient)

    anth_res = await probe_provider("anthropic", settings=settings)
    assert anth_res.reachable is True
    assert anth_res.models == ["claude-haiku-4", "claude-sonnet-5"]

    class FakeAsyncClientErr(FakeAsyncClient):
        async def get(self, url: str, *, headers: dict[str, str]) -> httpx.Response:
            return httpx.Response(401, text="unauthorized")

    monkeypatch.setattr(pb.httpx, "AsyncClient", FakeAsyncClientErr)
    err_res = await probe_provider("gemini", settings=settings)
    assert err_res.reachable is False
    assert err_res.error == "HTTP 401"

    class FakeAsyncClientBadJson(FakeAsyncClient):
        async def get(self, url: str, *, headers: dict[str, str]) -> httpx.Response:
            return httpx.Response(200, text="not-json")

    monkeypatch.setattr(pb.httpx, "AsyncClient", FakeAsyncClientBadJson)
    bad_json_res = await probe_provider("gemini", settings=settings)
    assert bad_json_res.reachable is True
    assert bad_json_res.models == []


async def test_probe_builtin_error_and_custom_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paa.api import providers_bridge as pb

    desc_file = tmp_path / "providers.json"
    desc_file.write_text(
        json.dumps(
            {
                "providers": [
                    {
                        "id": "custom_ollama",
                        "kind": "ollama",
                        "base_url": "http://127.0.0.1:11435",
                        "default_model": "local-m",
                    },
                    {
                        "id": "custom_openai",
                        "kind": "openai_compat",
                        "base_url": "http://127.0.0.1:9999",
                        "default_model": "oai-m",
                        "env_var": "CUSTOM_OAI_KEY",
                    },
                    {
                        "id": "custom_no_url",
                        "kind": "openai_compat",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    settings = _make_settings(tmp_path, desc_file)

    class FailingOllama:
        def __init__(self, model: str, *, base_url: str) -> None:
            pass

        async def list_models(self) -> list[str]:
            raise RuntimeError("ollama down")

        async def aclose(self) -> None:
            return None

    class OkOllama:
        def __init__(self, model: str, *, base_url: str) -> None:
            pass

        async def list_models(self) -> list[str]:
            return ["custom-ol-1"]

        async def healthcheck(self) -> bool:
            return True

        async def aclose(self) -> None:
            return None

    class OkOpenAI:
        def __init__(self, model: str, **kwargs: object) -> None:
            pass

        async def list_models(self) -> list[str]:
            return ["custom-oai-1"]

        async def healthcheck(self) -> bool:
            return True

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(pb, "OllamaProvider", FailingOllama)
    fail_res = await probe_provider("ollama", settings=settings)
    assert fail_res.reachable is False
    assert fail_res.error == "ollama down"

    monkeypatch.setattr(pb, "OllamaProvider", OkOllama)
    c_ol = await probe_provider("custom_ollama", settings=settings)
    assert c_ol.reachable is True
    assert c_ol.models == ["custom-ol-1"]

    monkeypatch.setattr(pb, "OpenAICompatibleProvider", OkOpenAI)
    c_oai = await probe_provider("custom_openai", settings=settings)
    assert c_oai.reachable is True
    assert c_oai.models == ["custom-oai-1"]

    c_no_url = await probe_provider("custom_no_url", settings=settings)
    assert c_no_url.reachable is False
    assert c_no_url.error == "no base_url configured"

    class FailingOpenAI:
        def __init__(self, model: str, **kwargs: object) -> None:
            pass

        async def list_models(self) -> list[str]:
            raise RuntimeError("openai boom")

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(pb, "OpenAICompatibleProvider", FailingOpenAI)
    c_fail = await probe_provider("custom_openai", settings=settings)
    assert c_fail.reachable is False
    assert c_fail.error == "openai boom"


def test_list_providers_probe_local_and_select_local_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paa.api import providers_bridge as pb

    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    env_file = tmp_path / ".env"
    settings = _make_settings(tmp_path)

    def fake_get(url: str, timeout: float) -> httpx.Response:
        if "11434" in url:
            return httpx.Response(200, json={"models": []})
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(pb.httpx, "get", fake_get)
    catalog = list_providers_and_models(settings, probe_local=True)
    by_id = {p.id: p for p in catalog.providers}
    assert by_id["echo"].reachable is True
    assert by_id["ollama"].reachable is True
    assert by_id["ollama"].configured is True

    with pytest.raises(ValueError, match="non-empty"):
        select_active_model(
            SelectModelRequest(provider_id="ollama", model_id="   ", persist=False),
            settings=settings,
            env_path=env_file,
        )

    res = select_active_model(
        SelectModelRequest(provider_id="ollama", model_id="qwen2.5:7b", persist=True),
        settings=settings,
        env_path=env_file,
    )
    assert res.persisted is True
    saved = dotenv_values(env_file)
    assert saved.get("PAA_CHAT__MODEL") == "ollama/qwen2.5:7b"
    assert saved.get("PAA_MODELS__LOCAL_PROVIDER") == "ollama"
    assert saved.get("PAA_MODELS__LOCAL_MODEL") == "qwen2.5:7b"


def test_malformed_descriptor_files_and_default_path_upsert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)

    # Corrupt JSON
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    assert list_providers_and_models(_make_settings(tmp_path, bad_json)).providers

    # Unexpected root object
    weird_root = tmp_path / "weird.json"
    weird_root.write_text(json.dumps({"unexpected": True}), encoding="utf-8")
    assert list_providers_and_models(_make_settings(tmp_path, weird_root)).providers

    # List format with invalid items + credential_secret_names fallback
    list_desc = tmp_path / "list.json"
    list_desc.write_text(
        json.dumps(
            [
                "not-a-dict",
                {},
                {"id": "BAD SLUG!"},
                {
                    "provider_id": "legacy_gw",
                    "display_name": "Legacy GW",
                    "base_url": "http://legacy.local",
                    "credential_secret_names": ["LEGACY_GW_TOKEN"],
                    "model_ids": ["legacy-1"],
                },
            ]
        ),
        encoding="utf-8",
    )
    cat = list_providers_and_models(_make_settings(tmp_path, list_desc))
    legacy = next(p for p in cat.providers if p.id == "legacy_gw")
    assert legacy.name == "Legacy GW"
    assert legacy.env_var == "LEGACY_GW_TOKEN"
    assert legacy.models == ["legacy-1"]

    # Single-object format
    single_desc = tmp_path / "single.json"
    single_desc.write_text(
        json.dumps(
            {
                "id": "single_gw",
                "base_url": "http://single.local",
                "default_model": "s-1",
            }
        ),
        encoding="utf-8",
    )
    cat_single = list_providers_and_models(_make_settings(tmp_path, single_desc))
    assert any(p.id == "single_gw" for p in cat_single.providers)

    # Descriptors list key format
    descriptors_key = tmp_path / "descriptors.json"
    descriptors_key.write_text(
        json.dumps({"descriptors": [{"id": "desc_gw", "base_url": "http://d.local"}]}),
        encoding="utf-8",
    )
    cat_desc = list_providers_and_models(_make_settings(tmp_path, descriptors_key))
    assert any(p.id == "desc_gw" for p in cat_desc.providers)

    # Upsert without pre-set provider_descriptors_file writes default path to .env
    env_file = tmp_path / ".env"
    settings = _make_settings(tmp_path)
    summary = upsert_provider(
        ProviderUpsertRequest(
            id="local_no_key",
            base_url="http://127.0.0.1:8080",
            default_model="local-1",
        ),
        settings=settings,
        env_path=env_file,
    )
    assert summary.id == "local_no_key"
    assert summary.configured is True
    assert dotenv_values(env_file).get("PAA_MODELS__PROVIDER_DESCRIPTORS_FILE")

    with pytest.raises(ValueError, match="invalid env var name"):
        upsert_provider(
            ProviderUpsertRequest(id="bad_env_gw", env_var="123-BAD"),
            settings=settings,
            env_path=env_file,
        )


def test_remove_provider_preserves_shared_env_var(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_hosted_env(monkeypatch)
    env_file = tmp_path / ".env"
    desc_file = tmp_path / "providers.json"
    settings = _make_settings(tmp_path, desc_file)

    # Custom provider sharing a built-in env var (OPENAI_API_KEY).
    upsert_provider(
        ProviderUpsertRequest(
            id="openai_proxy",
            kind="openai_compat",
            api_key="dummy-shared-builtin",
            env_var="OPENAI_API_KEY",
            base_url="https://proxy.example.com",
            default_model="proxy-1",
        ),
        settings=settings,
        env_path=env_file,
    )
    assert remove_provider("openai_proxy", settings=settings, env_path=env_file) is True
    assert dotenv_values(env_file).get("OPENAI_API_KEY") == "dummy-shared-builtin"

    # Two custom providers sharing a custom env var.
    upsert_provider(
        ProviderUpsertRequest(
            id="gw_one",
            kind="openai_compat",
            api_key="dummy-shared-custom",
            env_var="SHARED_GW_KEY",
            base_url="https://one.example.com",
            default_model="m1",
        ),
        settings=settings,
        env_path=env_file,
    )
    upsert_provider(
        ProviderUpsertRequest(
            id="gw_two",
            kind="openai_compat",
            env_var="SHARED_GW_KEY",
            base_url="https://two.example.com",
            default_model="m2",
        ),
        settings=settings,
        env_path=env_file,
    )
    assert remove_provider("gw_one", settings=settings, env_path=env_file) is True
    assert dotenv_values(env_file).get("SHARED_GW_KEY") == "dummy-shared-custom"

    # Removing the last referencing custom provider unsets the env var.
    assert remove_provider("gw_two", settings=settings, env_path=env_file) is True
    assert dotenv_values(env_file).get("SHARED_GW_KEY") is None


async def test_probe_builtin_and_custom_redact_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from paa.api import providers_bridge as pb

    desc_file = tmp_path / "providers.json"
    desc_file.write_text(
        json.dumps(
            {
                "providers": [
                    {
                        "id": "custom_err",
                        "kind": "openai_compat",
                        "base_url": "http://127.0.0.1:9999",
                        "default_model": "m",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    settings = _make_settings(tmp_path, desc_file)

    class FailingOllama:
        def __init__(self, model: str, *, base_url: str) -> None:
            pass

        async def list_models(self) -> list[str]:
            raise RuntimeError("boom with dummy-secret-val")

        async def aclose(self) -> None:
            return None

    class FailingOpenAI:
        def __init__(self, model: str, **kwargs: object) -> None:
            pass

        async def list_models(self) -> list[str]:
            raise RuntimeError("custom boom with dummy-secret-val")

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(pb, "redact", lambda text: text.replace("dummy-secret-val", "[REDACTED]"))
    monkeypatch.setattr(pb, "OllamaProvider", FailingOllama)
    monkeypatch.setattr(pb, "OpenAICompatibleProvider", FailingOpenAI)

    builtin_res = await probe_provider("ollama", settings=settings)
    assert builtin_res.reachable is False
    assert builtin_res.error == "boom with [REDACTED]"

    custom_res = await probe_provider("custom_err", settings=settings)
    assert custom_res.reachable is False
    assert custom_res.error == "custom boom with [REDACTED]"
