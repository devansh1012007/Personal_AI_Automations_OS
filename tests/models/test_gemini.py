"""Gemini speaks its own wire format — this pins the native shape both ways."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import structlog
from pydantic import ValidationError

from paa.config import reset_dotenv_cache
from paa.models.base import CompletionRequest, Message, ModelUnavailableError
from paa.models.gemini_provider import GeminiProvider, _to_gemini_schema

from .conftest import FAKE_KEY, RequestRecorder, assert_no_key_leak, gemini_response, mock_client

_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


async def test_request_uses_native_contents_and_system_instruction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: gemini_response("hi there"))
    provider = GeminiProvider(client=mock_client(recorder))

    request = CompletionRequest(
        messages=(
            Message.system("You are terse."),
            Message.user("hello"),
            Message.assistant("hi"),
            Message.user("again"),
        )
    )
    response = await provider.complete(request)

    assert response.text == "hi there"
    assert response.provider == "gemini"
    assert response.prompt_tokens == 3 and response.completion_tokens == 5

    # Native path, native model-in-URL.
    assert recorder.request is not None
    assert recorder.request.url.path == "/v1beta/models/gemini-2.0-flash:generateContent"

    # System prompt is lifted out; assistant becomes "model".
    assert recorder.body["systemInstruction"] == {"parts": [{"text": "You are terse."}]}
    roles = [c["role"] for c in recorder.body["contents"]]
    assert roles == ["user", "model", "user"]
    assert recorder.body["generationConfig"]["temperature"] == 0.0
    assert recorder.body["generationConfig"]["maxOutputTokens"] == 1024


async def test_auth_is_a_header_never_the_query_string(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: gemini_response("ok"))
    provider = GeminiProvider(client=mock_client(recorder))
    await provider.complete(CompletionRequest(messages=(Message.user("x"),)))

    assert recorder.header("x-goog-api-key") == FAKE_KEY
    # The credential must not ride in the URL where _safe_url could not scrub it.
    assert_no_key_leak(recorder.url)


async def test_google_api_key_is_the_fallback_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: gemini_response("ok"))
    provider = GeminiProvider(client=mock_client(recorder))
    await provider.complete(CompletionRequest(messages=(Message.user("x"),)))
    assert recorder.header("x-goog-api-key") == FAKE_KEY


async def test_structured_output_sets_response_schema_and_roundtrips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: gemini_response(json.dumps({"answer": "42"})))
    provider = GeminiProvider(client=mock_client(recorder))

    request = CompletionRequest(messages=(Message.user("six times seven?"),))
    result = await provider.complete_structured(request, _SCHEMA)

    assert result == {"answer": "42"}
    config = recorder.body["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    # The schema is projected to Gemini's subset: type upper-cased, unsupported
    # `additionalProperties` dropped.
    schema = config["responseSchema"]
    assert schema["type"] == "OBJECT"
    assert schema["properties"]["answer"]["type"] == "STRING"
    assert "additionalProperties" not in schema


async def test_a_schema_that_is_not_a_mapping_degrades_to_an_empty_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A non-mapping schema must not raise out of the provider call.

    Since the W6 review fixes, ``with_schema`` re-validates, so the
    public builder refuses a non-mapping schema at the request
    boundary — pinned here. But ``model_copy`` remains the raw escape
    hatch pydantic always offers, and a schema that slips through it
    still reaches the provider as whatever the caller passed. It
    degrades to an empty ``responseSchema`` — the same treatment the
    other schema consumers in the model layer give it — rather than
    raising an ``AttributeError``, which the router's escalation
    machinery cannot recognise as a provider failure and so would let
    escape the escalation path entirely.
    """
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(lambda _req: gemini_response("ok"))
    provider = GeminiProvider(client=mock_client(recorder))

    request = CompletionRequest(messages=(Message.user("x"),))
    with pytest.raises(ValidationError):
        request.with_schema(cast(Any, ["not", "a", "mapping"]))
    unvalidated = request.model_copy(
        update={"json_schema": cast(Any, ["not", "a", "mapping"])}
    )

    response = await provider.complete(unvalidated)

    assert response.text == "ok"
    assert recorder.body["generationConfig"]["responseSchema"] == {}


# ---------------------------------------------------------------------------
# Constructs Gemini rejects are dropped, never forwarded
#
# Gemini's responseSchema.type is a single proto enum string and its enum
# values must be strings. Both are shape-legal PAA schemas — the model layer's
# own validator reads a list-typed ``type`` and an integer enum fine — but a
# construct Gemini refuses does not become a retryable failure: a 400 is not
# in _RETRYABLE_STATUSES, so forwarding one surfaces a ModelUnavailableError
# from the frontier tier and kills the escalation. The projection's promise is
# "never a 400 in disguise", so what Gemini cannot represent is dropped here,
# exactly the way unknown keywords already were.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        # A union with null — the common "field or absent" shape — maps to the
        # one representation Gemini accepts: the single type plus nullable.
        ({"type": ["string", "null"]}, {"type": "STRING", "nullable": True}),
        ({"type": ["STRING", "null"]}, {"type": "STRING", "nullable": True}),
        # An explicit nullable alongside the union is left as written.
        (
            {"type": ["string", "null"], "nullable": False},
            {"type": "STRING", "nullable": False},
        ),
        # A union of two named types has no representation: the keyword is
        # dropped, not forwarded as a list.
        ({"type": ["string", "integer"]}, {}),
        # ``null`` alone forbids every value; there is no single type for it.
        ({"type": ["null"]}, {}),
        # A single type keeps the exact behaviour the projection always had.
        ({"type": "integer"}, {"type": "INTEGER"}),
    ],
    ids=["union-null", "union-null-upper", "explicit-nullable", "two-named", "null-only", "single"],
)
def test_a_union_type_never_reaches_the_wire(
    schema: dict[str, Any], expected: dict[str, Any]
) -> None:
    """A list-typed ``type`` is projected or dropped — never forwarded.

    Forwarding ``{'type': ['string', 'null']}`` verbatim is the request that
    hard-400s; the docstring's promise says the result is always a schema
    Gemini accepts.
    """
    assert _to_gemini_schema(schema) == expected


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        # A string enum forwards unchanged — that one Gemini accepts.
        ({"type": "string", "enum": ["ok", "retry"]}, {"type": "STRING", "enum": ["ok", "retry"]}),
        # An integer enum is forwarded-by-nothing: Gemini requires strings,
        # and stringifying would silently change the contract (the caller's
        # validator still compares against the original values).
        ({"type": "integer", "enum": [1, 2, 3]}, {"type": "INTEGER"}),
        # One non-string poisons the whole keyword.
        (
            {"type": "string", "enum": ["ok", 3]},
            {"type": "STRING"},
        ),
    ],
    ids=["string-enum", "integer-enum", "mixed-enum"],
)
def test_an_enum_gemini_cannot_represent_is_dropped(
    schema: dict[str, Any], expected: dict[str, Any]
) -> None:
    """Non-string enum values are dropped with the keyword, never forwarded."""
    assert _to_gemini_schema(schema) == expected


def test_the_projection_still_recurses_into_properties() -> None:
    """The union/enum rules reach the nested schemas too."""
    schema = {
        "type": "object",
        "properties": {
            "mode": {"type": ["string", "null"]},
            "count": {"type": "integer", "enum": [1, 2]},
            "label": {"type": "string", "enum": ["a"]},
        },
    }
    assert _to_gemini_schema(schema) == {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "nullable": True},
            "count": {"type": "INTEGER"},
            "label": {"type": "STRING", "enum": ["a"]},
        },
    }


async def test_missing_credentials_raise_without_leaking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    provider = GeminiProvider()

    assert await provider.healthcheck() is False
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(CompletionRequest(messages=(Message.user("x"),)))
    # The variable names are actionable and safe; no value could leak here.
    assert "GEMINI_API_KEY" in str(excinfo.value)


async def test_a_missing_key_refuses_naming_the_candidates_and_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The keyless refusal carries the same honest hint the openai family does.

    Issue #144's complaint — a failure that names neither the variable nor
    where ``./.env`` is looked for — applied to this provider just as much:
    the refusal used to say only "no API key is configured for the gemini
    provider" and left the candidates to ``details``. Escalating from a
    foreign CWD (the keys living in the repository's ``.env``) now gets the
    actionable sentence in the message itself, in this provider's own voice:
    both default candidates are named — an operator whose ``GOOGLE_API_KEY``
    is set must not be told it is not — and nothing reaches the wire.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    reset_dotenv_cache()
    try:
        recorder = RequestRecorder(lambda _req: gemini_response("pong"))
        provider = GeminiProvider(client=mock_client(recorder))

        with pytest.raises(ModelUnavailableError) as excinfo:
            await provider.complete(CompletionRequest(messages=(Message.user("x"),)))

        message = excinfo.value.message
        assert "GEMINI_API_KEY" in message
        assert "GOOGLE_API_KEY" in message
        assert "./.env" in message
        assert "current working directory" in message
        assert "checked first" in message
        assert excinfo.value.details["api_key_envs"] == ["GEMINI_API_KEY", "GOOGLE_API_KEY"]
        assert recorder.request is None
    finally:
        reset_dotenv_cache()


async def test_a_key_in_the_dotenv_file_reaches_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CWD ``.env`` is a first-class credential source, as documented.

    The provider used to read ``os.environ`` only, so a credential placed in
    ``.env`` per the documented workflow was read by config and ignored here:
    ``paa doctor`` (which consults both) reported the key set while
    ``healthcheck`` reported unavailable — two components disagreeing about
    the same host. The lookup is now environment first, then ``dotenv_value``,
    the same contract the sibling providers follow; the value still never
    touches storage or a log line.
    """
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(f"GEMINI_API_KEY={FAKE_KEY}\n", encoding="utf-8")
    reset_dotenv_cache()
    try:
        provider = GeminiProvider()
        assert await provider.healthcheck() is True

        recorder = RequestRecorder(lambda _req: gemini_response("ok"))
        provider = GeminiProvider(client=mock_client(recorder))
        response = await provider.complete(CompletionRequest(messages=(Message.user("x"),)))
        assert response.text == "ok"
        # The key rode the header, never the query string, and the recorded
        # URL carries no credential.
        assert recorder.header("x-goog-api-key") == FAKE_KEY
        assert FAKE_KEY not in recorder.url
    finally:
        reset_dotenv_cache()


async def test_error_body_echoing_the_key_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(
        lambda _req: httpx.Response(403, text=f"denied for key {FAKE_KEY}")
    )
    provider = GeminiProvider(client=mock_client(recorder))

    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(CompletionRequest(messages=(Message.user("x"),)))

    assert_no_key_leak(str(excinfo.value), excinfo.value.details, *logs)
