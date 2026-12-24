"""Every OpenAI-compatible platform: right URL, right auth, structured round-trip.

One parametrised body covers OpenAI, Groq, OpenRouter, Together, DeepSeek, xAI,
Mistral, Fireworks, Perplexity and Azure. The point of the sweep is that each
platform's *quirk* — base URL, path prefix, auth header shape, Azure's
``api-version`` — is exercised against the real request bytes, not asserted in
the abstract.

The second half of the file pins the missing-credential refusal (issue #144):
a hosted row whose key is in neither the environment nor the CWD ``.env`` must
refuse the call before any network I/O, naming the variable and the file —
everything else here assumes the key is present and asserts the bytes.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import structlog

from paa.config import reset_dotenv_cache
from paa.models.base import CompletionRequest, Message, ModelUnavailableError
from paa.models.registry import build_provider, resolve_spec

from .conftest import (
    FAKE_KEY,
    RequestRecorder,
    assert_no_key_leak,
    mock_client,
    openai_chat_response,
)

# (registry name, base_url override, model override). Azure needs both because
# the resource endpoint and the deployment name are deployment-specific.
HOSTED_PLATFORMS = [
    ("openai", None, None),
    ("groq", None, None),
    ("openrouter", None, None),
    ("together", None, None),
    ("deepseek", None, None),
    ("xai", None, None),
    ("mistral", None, None),
    ("fireworks", None, None),
    ("perplexity", None, None),
    ("azure", "https://res.openai.azure.com", "my-deploy"),
]

_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def _expected(name: str, base_override: str | None, model_override: str | None) -> tuple[str, str]:
    """Return the (host, path) the provider is expected to POST to."""
    spec = resolve_spec(name)
    model = model_override or spec.default_model
    base = base_override or spec.default_base_url
    assert base is not None
    chat_path = (
        spec.chat_path_template.format(model=model)
        if spec.chat_path_template
        else spec.chat_path
    )
    base_url = httpx.URL(base)
    return base_url.host, base_url.path.rstrip("/") + chat_path


@pytest.mark.parametrize(("name", "base_override", "model_override"), HOSTED_PLATFORMS)
async def test_platform_request_shape_and_structured_roundtrip(
    name: str,
    base_override: str | None,
    model_override: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spec = resolve_spec(name)
    monkeypatch.setenv(spec.api_key_env[0], FAKE_KEY)

    recorder = RequestRecorder(lambda _req: openai_chat_response(json.dumps({"answer": "42"})))
    provider = build_provider(
        name,
        model=model_override,
        base_url=base_override,
        client=mock_client(recorder),
    )

    request = CompletionRequest(messages=(Message.user("What is six times seven?"),))

    with structlog.testing.capture_logs() as logs:
        result = await provider.complete_structured(request, _SCHEMA)

    # Structured output round-trips through the generic validate-and-return path.
    assert result == {"answer": "42"}

    # Went to the right endpoint.
    host, path = _expected(name, base_override, model_override)
    assert recorder.request is not None
    assert recorder.request.url.host == host
    assert recorder.request.url.path == path

    # Auth header carries the right shape for the platform.
    if spec.auth_header == "api-key":  # Azure
        assert recorder.header("api-key") == FAKE_KEY
        assert recorder.header("authorization") is None
        assert b"api-version=" in recorder.request.url.query
    else:
        assert recorder.header("authorization") == f"Bearer {FAKE_KEY}"

    # Body asked for constrained JSON.
    assert recorder.body["response_format"]["type"] == "json_schema"

    # The credential never appears in the URL, and never in the logs.
    assert_no_key_leak(recorder.url, *logs)


@pytest.mark.parametrize(("name", "base_override", "model_override"), HOSTED_PLATFORMS)
async def test_platform_error_body_is_redacted(
    name: str,
    base_override: str | None,
    model_override: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider that echoes the key back in a 400 must not leak it onward."""
    spec = resolve_spec(name)
    monkeypatch.setenv(spec.api_key_env[0], FAKE_KEY)

    def echo_key_400(_req: httpx.Request) -> httpx.Response:
        # Some gateways quote the offending Authorization header back verbatim.
        return httpx.Response(400, text=f"invalid request with key {FAKE_KEY}")

    recorder = RequestRecorder(echo_key_400)
    provider = build_provider(
        name,
        model=model_override,
        base_url=base_override,
        client=mock_client(recorder),
    )
    request = CompletionRequest(messages=(Message.user("hi"),))

    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(request)

    assert_no_key_leak(str(excinfo.value), excinfo.value.details, *logs)


async def test_perplexity_uses_the_no_v1_chat_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Perplexity's quirk: /chat/completions with no /v1 prefix."""
    monkeypatch.setenv("PERPLEXITY_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider("perplexity", client=mock_client(recorder))
    await provider.complete(CompletionRequest(messages=(Message.user("ping"),)))
    assert recorder.request is not None
    assert recorder.request.url.path == "/chat/completions"


async def test_unauthenticated_local_provider_sends_no_auth_header() -> None:
    """A localhost server needs no key, so no Authorization header is attached."""
    recorder = RequestRecorder(lambda _req: openai_chat_response("local pong"))
    provider = build_provider("vllm", client=mock_client(recorder))
    await provider.complete(CompletionRequest(messages=(Message.user("ping"),)))
    assert recorder.header("authorization") is None


async def test_a_no_models_listing_platform_answers_405_with_healthy() -> None:
    """Perplexity pins ``models_path`` to its POST-only chat path.

    The healthcheck GETs that path, so the *only* answer the platform can
    ever give is 405 — read as unhealthy, the provider reported broken
    forever. With ``no_models_listing`` set, a 405 is reachability (the
    endpoint exists and routes; only the method is "wrong") and reports
    healthy; without the flag, a 405 stays unhealthy, as for a platform
    that genuinely exposes ``/models`` but refused.
    """

    def method_not_allowed(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(405)

    perplexity = build_provider(
        "perplexity", client=mock_client(RequestRecorder(method_not_allowed))
    )
    assert await perplexity.healthcheck() is True

    openai = build_provider("openai", client=mock_client(RequestRecorder(method_not_allowed)))
    assert await openai.healthcheck() is False


# -- the missing-credential refusal (issue #144) -----------------------------


@pytest.fixture
def no_key_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The issue #144 shape: a CWD with no ``.env`` and no exported key.

    ``cd /tmp/workspace && paa agent ...`` with the keys living in the
    repository's ``.env``: every credential variable the openai family names
    resolves to nothing. The dotenv cache is reset on both sides of the test
    so the absence (or write) of a ``.env`` is never observed by a later test.
    """
    monkeypatch.chdir(tmp_path)
    for variable in ("OPENROUTER_API_KEY", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_KEY"):
        monkeypatch.delenv(variable, raising=False)
    reset_dotenv_cache()
    yield tmp_path
    reset_dotenv_cache()


def _ping() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("ping"),))


async def test_a_missing_key_refuses_the_request_before_it_leaves(
    no_key_cwd: Path,
) -> None:
    """The issue's exact repro, in unit form.

    ``build_provider("openrouter")`` with the key in neither the environment
    nor a CWD ``.env`` used to POST unauthenticated and surface the
    provider's own 401 — ``No cookie auth credentials found`` — an error
    naming neither the variable nor the file it should come from. The
    refusal fires before any network I/O and names both.
    """
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider("openrouter", client=mock_client(recorder))

    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_ping())

    message = excinfo.value.message
    assert "OPENROUTER_API_KEY" in message
    assert "./.env" in message
    assert "current working directory" in message
    assert excinfo.value.details["api_key_env"] == "OPENROUTER_API_KEY"
    # The load-bearing half of the fix: nothing left the machine.
    assert recorder.request is None


async def test_the_structured_path_refuses_the_same_way(no_key_cwd: Path) -> None:
    """``complete_structured`` routes through ``complete``, so the refusal
    covers the structured contract too — a schema does not soften it."""
    recorder = RequestRecorder(lambda _req: openai_chat_response("{}"))
    provider = build_provider("openrouter", client=mock_client(recorder))

    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete_structured(_ping(), _SCHEMA)

    assert "OPENROUTER_API_KEY" in excinfo.value.message
    assert recorder.request is None


async def test_multi_candidate_rows_name_every_candidate(no_key_cwd: Path) -> None:
    """Azure accepts two spellings of its key; the refusal names both.

    A single-variable message here would tell an operator whose
    ``AZURE_OPENAI_KEY`` is set that it is unset — wrong, and worse than
    the 401 it replaced.
    """
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider(
        "azure",
        model="my-deploy",
        base_url="https://res.openai.azure.com",
        client=mock_client(recorder),
    )

    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_ping())

    message = excinfo.value.message
    assert "AZURE_OPENAI_API_KEY" in message
    assert "AZURE_OPENAI_KEY" in message
    assert excinfo.value.details["api_key_envs"] == ["AZURE_OPENAI_API_KEY", "AZURE_OPENAI_KEY"]
    assert recorder.request is None


async def test_a_key_exported_after_construction_is_used(
    no_key_cwd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lookup is per call, not a snapshot taken at build time.

    A provider built keyless while the operator was still exporting the
    variable must authorise the very next call — pinning the resolution at
    construction (the old ``spec.resolved_api_key`` behaviour) would keep it
    keyless until a rebuild nobody knows to perform.
    """
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider("openrouter", client=mock_client(recorder))
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    await provider.complete(_ping())

    assert recorder.header("authorization") == f"Bearer {FAKE_KEY}"


async def test_a_dotenv_written_after_construction_is_used(no_key_cwd: Path) -> None:
    """ADR-0020's end-to-end, from the call-time side of the resolution.

    A ``.env`` that appears in the CWD after the provider was built is
    picked up on the next call, because the credential is re-read per
    request rather than cached in the constructor.
    """
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider("openrouter", client=mock_client(recorder))

    (no_key_cwd / ".env").write_text(f"OPENROUTER_API_KEY={FAKE_KEY}\n")
    reset_dotenv_cache()
    await provider.complete(_ping())

    assert recorder.header("authorization") == f"Bearer {FAKE_KEY}"


async def test_the_environment_wins_over_dotenv_per_call(
    no_key_cwd: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two-hop order, asserted on the wire: environment first, then ``.env``."""
    (no_key_cwd / ".env").write_text("OPENROUTER_API_KEY=from-dotenv\n")
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-environment")
    recorder = RequestRecorder(lambda _req: openai_chat_response("pong"))
    provider = build_provider("openrouter", client=mock_client(recorder))

    await provider.complete(_ping())

    assert recorder.header("authorization") == "Bearer from-environment"


@pytest.mark.parametrize(
    "name",
    ["lmstudio", "llamacpp", "vllm", "tgwebui", "openai_compatible", "ollama_openai"],
)
async def test_keyless_local_rows_are_untouched_by_the_refusal(name: str) -> None:
    """Rows that name no credential variables keep completing with no header.

    The refusal is keyed on the row *naming* variables; the localhost family
    — and the generic ``openai_compatible`` row — are legitimately keyless
    and must not inherit it. The row's emptiness is asserted, not assumed,
    so a future row edit that names a variable moves this pin loudly.
    """
    assert resolve_spec(name).api_key_env == ()

    recorder = RequestRecorder(lambda _req: openai_chat_response("local pong"))
    provider = build_provider(name, client=mock_client(recorder))

    response = await provider.complete(_ping())

    assert response.text == "local pong"
    assert recorder.header("authorization") is None
