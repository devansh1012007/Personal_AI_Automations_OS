"""The registry maps names to the right provider class, honestly and loudly."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from paa.config import ModelSettings, reset_dotenv_cache
from paa.models.anthropic_provider import AnthropicProvider
from paa.models.base import ModelTier
from paa.models.echo_provider import EchoProvider
from paa.models.gemini_provider import GeminiProvider
from paa.models.ollama_provider import OllamaProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider
from paa.models.registry import (
    LOCAL_PROVIDERS,
    UnknownProviderError,
    build_local_inference,
    build_provider,
    provider_names,
    resolve_spec,
)

from .conftest import FAKE_KEY


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("openai", OpenAICompatibleProvider),
        ("groq", OpenAICompatibleProvider),
        ("openrouter", OpenAICompatibleProvider),
        ("together", OpenAICompatibleProvider),
        ("deepseek", OpenAICompatibleProvider),
        ("xai", OpenAICompatibleProvider),
        ("mistral", OpenAICompatibleProvider),
        ("fireworks", OpenAICompatibleProvider),
        ("perplexity", OpenAICompatibleProvider),
        ("azure", OpenAICompatibleProvider),
        ("lmstudio", OpenAICompatibleProvider),
        ("llamacpp", OpenAICompatibleProvider),
        ("vllm", OpenAICompatibleProvider),
        ("tgwebui", OpenAICompatibleProvider),
        ("ollama", OllamaProvider),
        ("anthropic", AnthropicProvider),
        ("gemini", GeminiProvider),
        ("echo", EchoProvider),
    ],
)
def test_build_provider_returns_the_right_class(name: str, expected: type) -> None:
    assert isinstance(build_provider(name), expected)


@pytest.mark.parametrize(
    ("alias", "canonical"),
    [
        ("grok", "xai"),
        ("google", "gemini"),
        ("lm-studio", "lmstudio"),
        ("llama-server", "llamacpp"),
    ],
)
def test_aliases_resolve_to_canonical_spec(alias: str, canonical: str) -> None:
    assert resolve_spec(alias).name == canonical


def test_unknown_provider_raises_a_clear_listing_error() -> None:
    with pytest.raises(UnknownProviderError) as excinfo:
        build_provider("not-a-real-provider")
    message = str(excinfo.value)
    assert "not-a-real-provider" in message
    # The actionable part: the caller is told what *is* valid.
    assert "gemini" in message and "ollama" in message


def test_local_providers_are_tier_local() -> None:
    for name in LOCAL_PROVIDERS:
        assert build_provider(name).tier is ModelTier.LOCAL


def test_hosted_providers_are_tier_frontier() -> None:
    for name in ("openai", "groq", "anthropic", "gemini", "mistral"):
        assert build_provider(name).tier is ModelTier.FRONTIER


def test_build_local_inference_defaults_to_loopback() -> None:
    provider = build_local_inference("lmstudio")
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.base_url == "http://localhost:1234"
    assert provider.tier is ModelTier.LOCAL


def test_build_local_inference_rejects_a_hosted_backend() -> None:
    # ``openai`` is a *known* provider, so the refusal must state the real
    # problem ("not a localhost provider") rather than "unknown model
    # provider 'openai'" — which would list 'openai' among the known rows
    # in the same breath.
    with pytest.raises(UnknownProviderError, match="not a localhost provider"):
        build_local_inference("openai")


def test_provider_names_are_sorted_and_include_the_platforms() -> None:
    names = provider_names()
    assert names == sorted(names)
    for expected in ("openai", "groq", "gemini", "anthropic", "ollama", "vllm"):
        assert expected in names


def test_model_override_is_honoured() -> None:
    provider = build_provider("openai", model="gpt-4o")
    assert provider.model == "gpt-4o"


def test_azure_pins_the_deployment_in_the_path() -> None:
    provider = build_provider("azure", model="my-deploy", base_url="https://r.openai.azure.com")
    # The deployment name is baked into the chat path; api-version rides along.
    assert "/openai/deployments/my-deploy/chat/completions" in provider._chat_path
    assert provider._extra_query is not None and "api-version=" in provider._extra_query
    assert provider._auth_header == "api-key"


class TestApiKeyResolution:
    """Where a provider's key is looked up, and in what order.

    The environment is checked first, then the ``.env`` in the current working
    directory. The second hop exists because pydantic-settings consumes that file
    for ``PAA_*`` settings while a provider key is *not* a settings field — it is
    named per registry row — so without it the documented ``.env.example``
    workflow reads the credential in one layer and silently ignores it in the
    other, surfacing as a 401 rather than a configuration error.
    """

    @pytest.fixture
    def dotenv_cwd(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        reset_dotenv_cache()
        yield tmp_path
        reset_dotenv_cache()

    def test_environment_is_checked_first(self, dotenv_cwd: Path) -> None:
        (dotenv_cwd / ".env").write_text("OPENROUTER_API_KEY=from-dotenv\n")
        os.environ["OPENROUTER_API_KEY"] = "from-environment"
        try:
            assert resolve_spec("openrouter").resolved_api_key() == "from-environment"
        finally:
            del os.environ["OPENROUTER_API_KEY"]

    def test_dotenv_supplies_the_key_when_the_environment_is_empty(
        self, dotenv_cwd: Path
    ) -> None:
        (dotenv_cwd / ".env").write_text("OPENROUTER_API_KEY=sk-or-from-dotenv\n")
        assert resolve_spec("openrouter").resolved_api_key() == "sk-or-from-dotenv"

    def test_a_dotenv_comment_is_not_a_key(self, dotenv_cwd: Path) -> None:
        (dotenv_cwd / ".env").write_text("# OPENROUTER_API_KEY=sk-or-commented\n")
        assert resolve_spec("openrouter").resolved_api_key() is None

    def test_an_empty_value_reads_as_unset(self, dotenv_cwd: Path) -> None:
        (dotenv_cwd / ".env").write_text("OPENROUTER_API_KEY=\n")
        assert resolve_spec("openrouter").resolved_api_key() is None

    def test_no_dotenv_at_all_is_not_an_error(self, dotenv_cwd: Path) -> None:
        assert resolve_spec("openrouter").resolved_api_key() is None

    def test_the_resolved_key_reaches_the_provider(self, dotenv_cwd: Path) -> None:
        """End to end: `.env` -> spec -> the header the provider will send."""
        (dotenv_cwd / ".env").write_text(f"OPENROUTER_API_KEY={FAKE_KEY}\n")
        provider = build_provider("openrouter")
        assert provider._api_key == FAKE_KEY
        assert provider._headers()["authorization"] == f"Bearer {FAKE_KEY}"


class TestExplicitApiKeyEnvResolution:
    """The ``api_key_env`` override follows the same two-step lookup.

    ``build_provider`` takes an ``api_key_env`` override for callers that
    resolve the variable *name* out of configuration (``build_frontier_provider``
    forwarding ``escalation_api_key_env``, say). The override used to consult
    ``os.environ`` only — while the spec-default path in the same expression
    fell back to ``dotenv_value`` — so a credential placed in the CWD ``.env``
    under the documented workflow made the request go out unauthenticated and
    surface as a provider 401 instead of the configuration error the dotenv
    fallback exists to produce. One variable name, two lookup depths, in the
    same expression: the override now matches the default path exactly.
    """

    OVERRIDE_ENV = "MY_CUSTOM_KEY_ENV"

    @pytest.fixture
    def dotenv_cwd(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv(self.OVERRIDE_ENV, raising=False)
        reset_dotenv_cache()
        yield tmp_path
        reset_dotenv_cache()

    def test_the_environment_wins_for_the_override_too(self, dotenv_cwd: Path) -> None:
        (dotenv_cwd / ".env").write_text(f"{self.OVERRIDE_ENV}=from-dotenv\n")
        os.environ[self.OVERRIDE_ENV] = "from-environment"
        try:
            provider = build_provider("openrouter", api_key_env=self.OVERRIDE_ENV)
        finally:
            del os.environ[self.OVERRIDE_ENV]
        assert provider._api_key == "from-environment"

    def test_the_override_falls_back_to_dotenv(self, dotenv_cwd: Path) -> None:
        (dotenv_cwd / ".env").write_text(f"{self.OVERRIDE_ENV}={FAKE_KEY}\n")
        provider = build_provider("openrouter", api_key_env=self.OVERRIDE_ENV)
        assert provider._api_key == FAKE_KEY

    def test_an_unset_override_still_resolves_to_none(self, dotenv_cwd: Path) -> None:
        # No .env, no environment: neither path invents a key.
        provider = build_provider("openrouter", api_key_env=self.OVERRIDE_ENV)
        assert provider._api_key is None


# -- issue #136: the opt-in whole-call bound threads through every row --------


def test_build_provider_threads_call_timeout_through_every_http_row() -> None:
    """``call_timeout_seconds`` reaches each HTTP-backed provider class.

    The registry rows are the construction path a non-legacy provider name
    takes, so a knob that only the fast paths threaded would go silent for
    exactly the deployments that moved past ``ollama``/``anthropic``.
    ``echo`` is the deliberate exception: it is in-process, holds no client
    and makes no wire call, so the row skips the knob rather than carrying
    an argument that cannot matter.
    """
    settings = ModelSettings(call_timeout_seconds=7.0)

    for name in ("openai", "groq", "lmstudio", "llamacpp"):
        provider = build_provider(name, settings=settings)
        assert provider.call_timeout == 7.0, name

    for name in ("ollama", "anthropic", "gemini"):
        provider = build_provider(name, settings=settings)
        assert provider.call_timeout == 7.0, name

    # The echo row has nothing to bound; the knob is simply not there.
    echo = build_provider("echo", settings=settings)
    assert isinstance(echo, EchoProvider)
    assert getattr(echo, "call_timeout", None) is None


def test_build_provider_leaves_call_timeout_unset_by_default() -> None:
    """No knob in the settings means no bound on the provider (issue #136).

    The default is the owner's binding decision — opt-in only, no default
    timeout — and this is the registry's half of that pin.
    """
    for name in ("openai", "ollama", "anthropic", "gemini", "lmstudio"):
        provider = build_provider(name)
        assert provider.call_timeout is None, name
