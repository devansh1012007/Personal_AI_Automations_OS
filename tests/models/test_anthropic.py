"""The Anthropic frontier tier's plain-completion contract.

The provider is bespoke because the Messages API's wire format is not the
OpenAI shape: ``content`` is a list of typed blocks, text and tool calls
arrive as different block types in the same array, and the system prompt is a
top-level parameter. The structured path is exercised in
``test_model_errors.py`` (schema refusal) and the escalation tests; what this
file holds is the contract of **plain ``complete()`` with a schema attached**
— the path nobody exercised, because ``complete_structured`` overrides it and
made the defect easy to miss.

The contract (``CompletionRequest.json_schema``, ``base.py``) says a schema
puts the provider on its native constrained-decoding path and the constrained
answer **is** the completion text: Ollama's ``format``, OpenAI's
``response_format`` and Gemini's ``responseMimeType`` all return the JSON as
message content. Anthropic's constrained path is a forced tool call — the
model answers with a ``tool_use`` block and *no* text — so the tool's input
has to be surfaced as the text, or a caller honouring the documented contract
silently receives an empty answer: the model's paid-for output, lost.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from paa.config import reset_dotenv_cache
from paa.models.anthropic_provider import AnthropicProvider
from paa.models.base import (
    CompletionRequest,
    Message,
    ModelUnavailableError,
)

from .conftest import FAKE_KEY, RequestRecorder, mock_client

_REQUEST = CompletionRequest(messages=(Message.user("hello"),))

#: The provider is credential-presence-gated; the env var is per-test so a
#: parallel suite cannot see it.
_ENV_KEY = "PAA_TEST_ANTHROPIC_KEY"


def _tool_use_response(
    input_data: dict[str, Any], *, stop_reason: str = "tool_use"
) -> httpx.Response:
    """A pinned-tool-call answer: one ``tool_use`` block, no text."""
    return httpx.Response(
        200,
        json={
            "model": "claude-stub",
            "content": [
                {"type": "tool_use", "name": "emit_result", "input": input_data}
            ],
            "usage": {"input_tokens": 3, "output_tokens": 3},
            "stop_reason": stop_reason,
        },
    )


def _provider(recorder: RequestRecorder) -> AnthropicProvider:
    return AnthropicProvider(
        model="claude-stub",
        api_key_env=_ENV_KEY,
        client=mock_client(recorder),
    )


async def test_a_schema_on_complete_returns_the_tool_input_as_the_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The constrained answer reaches the caller as the completion text.

    Before the fix the request went out with ``tool_choice`` pinned to
    ``emit_result``, the model answered with a ``tool_use`` block and no
    text, ``_to_response`` read text blocks only — and ``response.text`` came
    back as ``''``: the structured answer was received and thrown away.
    """
    monkeypatch.setenv(_ENV_KEY, FAKE_KEY)
    recorder = RequestRecorder(lambda _req: _tool_use_response({"answer": 42}))
    provider = _provider(recorder)

    response = await provider.complete(_REQUEST.with_schema({"type": "object"}))

    assert response.text == '{"answer": 42}'
    assert json.loads(response.text) == {"answer": 42}
    # The constrained path itself did not change: the tool is still attached
    # and pinned, which is what makes the answer reliable.
    assert recorder.body["tools"][0]["name"] == "emit_result"
    assert recorder.body["tool_choice"] == {"type": "tool", "name": "emit_result"}


async def test_a_plain_complete_is_untouched(monkeypatch: pytest.MonkeyPatch) -> None:
    """No schema, no tool: the text path answers exactly as before.

    The fix is scoped to the schema-carrying request; a plain completion must
    not grow a tool it never asked for.
    """
    monkeypatch.setenv(_ENV_KEY, FAKE_KEY)

    def _text_response(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "claude-stub",
                "content": [{"type": "text", "text": "just prose"}],
                "usage": {"input_tokens": 3, "output_tokens": 2},
                "stop_reason": "end_turn",
            },
        )

    recorder = RequestRecorder(_text_response)
    provider = _provider(recorder)

    response = await provider.complete(_REQUEST)

    assert response.text == "just prose"
    assert "tools" not in recorder.body
    assert "tool_choice" not in recorder.body


async def test_genuine_text_is_never_replaced_by_the_tool_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Text wins when the provider sends both.

    A provider quirk could return a text block beside the ``tool_use`` block.
    The serialised input is a fallback for the *no text* shape the pinned
    ``tool_choice`` produces, never a clobber of what the model actually said.
    """
    monkeypatch.setenv(_ENV_KEY, FAKE_KEY)

    def _both_response(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "claude-stub",
                "content": [
                    {"type": "text", "text": "prose first"},
                    {"type": "tool_use", "name": "emit_result", "input": {"answer": 42}},
                ],
                "usage": {"input_tokens": 3, "output_tokens": 5},
                "stop_reason": "tool_use",
            },
        )

    recorder = RequestRecorder(_both_response)
    provider = _provider(recorder)

    response = await provider.complete(_REQUEST.with_schema({"type": "object"}))

    assert response.text == "prose first"


async def test_a_tool_use_block_for_a_foreign_tool_is_not_serialised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the structured tool's input is the answer.

    ``_extract_tool_input`` matches on the tool's name, and it must keep doing
    so: an ``emit_result`` block is the constrained answer, a block for some
    other tool is not one — silently serialising whatever tool_use arrives
    would read a payload the schema never governed.
    """
    monkeypatch.setenv(_ENV_KEY, FAKE_KEY)

    def _foreign_tool_response(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "claude-stub",
                "content": [
                    {
                        "type": "tool_use",
                        "name": "some_other_tool",
                        "input": {"answer": 42},
                    }
                ],
                "usage": {"input_tokens": 3, "output_tokens": 3},
                "stop_reason": "tool_use",
            },
        )

    recorder = RequestRecorder(_foreign_tool_response)
    provider = _provider(recorder)

    response = await provider.complete(_REQUEST.with_schema({"type": "object"}))

    assert response.text == ""


async def test_a_missing_key_refuses_naming_the_variable_and_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The keyless refusal carries the same honest hint the openai family does.

    Issue #144's complaint — a failure that names neither the variable nor
    where ``./.env`` is looked for — applied to this provider just as much:
    the refusal used to say only "no API key is configured for the escalation
    provider" and left the variable name to ``details``. A user escalating
    from a foreign CWD (the keys living in the repository's ``.env``) now
    gets the actionable sentence in the message itself, in this provider's
    own voice, and nothing reaches the wire.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(_ENV_KEY, raising=False)
    reset_dotenv_cache()
    try:
        recorder = RequestRecorder(lambda _req: httpx.Response(200))
        provider = _provider(recorder)

        with pytest.raises(ModelUnavailableError) as excinfo:
            await provider.complete(_REQUEST)

        message = excinfo.value.message
        assert _ENV_KEY in message
        assert "./.env" in message
        assert "current working directory" in message
        assert "checked first" in message
        # R-W2-008: the refusal names the provider itself, not the slot it
        # happened to fill — "escalation provider" read false when this
        # provider serves a local/chat row.
        assert "for the anthropic provider" in message
        assert excinfo.value.details["api_key_env"] == _ENV_KEY
        assert recorder.request is None
    finally:
        reset_dotenv_cache()
