"""The stream() contract: concatenated chunks equal the completion — and the
adapters with an incremental wire format deliver those chunks as they land."""

from __future__ import annotations

import json

import httpx
import pytest

from paa.models.base import CompletionRequest, Message, ModelUnavailableError
from paa.models.echo_provider import EchoProvider
from paa.models.registry import build_provider

from .conftest import FAKE_KEY, RequestRecorder, assert_no_key_leak, mock_client


def _sse_response(frames: list[str]) -> httpx.Response:
    """A ``text/event-stream`` body from one chunk of SSE text."""
    return httpx.Response(
        200,
        content="".join(frames).encode("utf-8"),
        headers={"content-type": "text/event-stream"},
    )


def _sse_chat_frame(content: str) -> str:
    """One OpenAI-shaped chat-completions SSE frame carrying ``content``."""
    return (
        "data: "
        + json.dumps({"choices": [{"delta": {"content": content}}]})
        + "\n\n"
    )


def _ndjson_frame(content: str, *, done: bool) -> str:
    """One ollama chat frame: the content plus the done flag (and usage when done)."""
    frame: dict[str, object] = {
        "model": "m",
        "message": {"role": "assistant", "content": content},
        "done": done,
    }
    if done:
        frame["prompt_eval_count"] = 3
        frame["eval_count"] = 5
    return json.dumps(frame)


def _ndjson_response(lines: list[str]) -> httpx.Response:
    """A newline-delimited JSON body, as ollama's streamed ``/api/chat`` answers."""
    return httpx.Response(
        200,
        content=("".join(line + "\n" for line in lines)).encode("utf-8"),
        headers={"content-type": "application/x-ndjson"},
    )


async def test_echo_provider_streams_its_completion() -> None:
    provider = EchoProvider(responses={"ping": "pong"})
    request = CompletionRequest(messages=(Message.user("ping"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert "".join(chunks) == "pong"


async def test_openai_compatible_provider_streams_sse_deltas() -> None:
    """The vLLM/openai-compatible adapter parses SSE frames as they arrive.

    The role-only first frame, the usage frame (empty ``choices``) and the
    ``[DONE]`` sentinel each produce no chunk; only text deltas do — and the
    request that went out pinned ``stream: true``.
    """
    recorder = RequestRecorder(
        lambda _req: _sse_response(
            [
                'data: {"choices": [{"delta": {"role": "assistant"}}]}\n\n',
                _sse_chat_frame("Hel"),
                _sse_chat_frame("lo world"),
                # A usage frame — not text, no chunk (see the adapter's docstring).
                'data: {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 5}}\n\n',
                "data: [DONE]\n\n",
            ]
        )
    )
    provider = build_provider("vllm", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert chunks == ["Hel", "lo world"]
    assert "".join(chunks) == "Hello world"
    assert recorder.body["stream"] is True


async def test_openai_compatible_stream_skips_surprise_frames() -> None:
    """Keep-alives and non-delta frames produce no chunk and no error."""
    recorder = RequestRecorder(
        lambda _req: _sse_response(
            [
                ": keep-alive comment\n\n",
                _sse_chat_frame("ok"),
                "data: not-json\n\n",
                'data: ["a", "list"]\n\n',
                _sse_chat_frame(""),
            ]
        )
    )
    provider = build_provider("vllm", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert chunks == ["ok"]


async def test_openai_compatible_stream_reports_http_errors_like_complete() -> None:
    """A non-2xx on the streaming path is the same ModelUnavailableError shape."""
    recorder = RequestRecorder(
        lambda _req: httpx.Response(
            401, json={"error": {"message": f"bad key {FAKE_KEY}"}}
        )
    )
    provider = build_provider("vllm", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    with pytest.raises(ModelUnavailableError) as excinfo:
        [chunk async for chunk in provider.stream(request)]

    assert "HTTP 401" in str(excinfo.value)
    assert_no_key_leak(str(excinfo.value))


async def test_ollama_provider_streams_ndjson_deltas() -> None:
    """The ollama adapter reads the daemon's NDJSON stream one frame at a time.

    The terminal ``done`` frame usually carries an empty content plus the
    usage counts; it produces no chunk — the ``str`` contract carries text
    only — and the request that went out pinned ``stream: true``.
    """
    recorder = RequestRecorder(
        lambda _req: _ndjson_response(
            [
                _ndjson_frame("Hel", done=False),
                _ndjson_frame("lo", done=False),
                json.dumps(
                    {
                        "model": "m",
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "prompt_eval_count": 3,
                        "eval_count": 5,
                    }
                ),
            ]
        )
    )
    provider = build_provider("ollama", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert chunks == ["Hel", "lo"]
    assert "".join(chunks) == "Hello"
    assert recorder.body["stream"] is True


async def test_ollama_stream_skips_malformed_lines() -> None:
    """A blank line or a non-JSON frame yields nothing and kills nothing."""
    recorder = RequestRecorder(
        lambda _req: _ndjson_response(
            [
                _ndjson_frame("ok", done=False),
                "not json at all",
                _ndjson_frame("ay", done=True),
            ]
        )
    )
    provider = build_provider("ollama", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert chunks == ["ok", "ay"]


async def test_stream_contract_still_holds_for_non_streaming_adapters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gemini has no incremental path: the base default yields the whole body.

    The neutral contract is what makes ``stream`` callable on *every*
    provider; this pins the one-chunk shape the non-streaming adapters
    legitimately keep.
    """
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    recorder = RequestRecorder(
        lambda _req: httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "one whole body"}]}, "finishReason": "STOP"}
                ],
                "usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 5},
            },
        )
    )
    provider = build_provider("gemini", client=mock_client(recorder))
    request = CompletionRequest(messages=(Message.user("hi"),))

    chunks = [chunk async for chunk in provider.stream(request)]

    assert "".join(chunks) == "one whole body"
    assert len(chunks) == 1
