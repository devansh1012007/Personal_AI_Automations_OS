"""Cross-provider conformance suite for the §9 content-block seam.

The seam tests in ``test_adapter_blocks.py`` pin each contract in
isolation with never-called transports. This suite pins the *parity*
property: all five adapters behave IDENTICALLY at the seam, on real
``complete()`` paths over mock transports —

1. a text-blocks request and its legacy twin produce byte-identical
   provider bodies (the join rule is invisible on the wire),
2. a media-block request is refused with ``MODALITY_UNSUPPORTED``
   before the transport is touched, on every adapter,
3. a plain-text response yields empty ``output_blocks``/``tool_calls``
   tails everywhere (omit-when-empty serialization),
4. blocks-carrying messages survive the ledger's canonical-JSON
   round trip unchanged.

A provider that grows its own dialect at the seam fails here before it
fails in production.
"""

from __future__ import annotations

import json

import httpx
import pytest

from paa.ledger.events import canonical_json
from paa.models.adapter_blocks import (
    AdapterBlockDeclaration,
    BlocksUnsupportedError,
    validate_request_blocks,
)
from paa.models.anthropic_provider import AnthropicProvider
from paa.models.base import CompletionRequest, Message
from paa.models.content import ContentBlock
from paa.models.echo_provider import EchoProvider
from paa.models.gemini_provider import GeminiProvider
from paa.models.ollama_provider import OllamaProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider

from .conftest import FAKE_KEY, RequestRecorder, gemini_response, mock_client, openai_chat_response

_KEY_ENV = "PAA_CONFORMANCE_KEY"
_DIGEST = "ab" * 32


def _anthropic_response(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "msg_conformance",
            "content": [{"type": "text", "text": text}],
            "usage": {"input_tokens": 3, "output_tokens": 2},
            "stop_reason": "end_turn",
        },
    )


def _ollama_response(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "llama-conformance",
            "message": {"role": "assistant", "content": text},
            "done": True,
            "prompt_eval_count": 3,
            "eval_count": 5,
        },
    )


class CountingRecorder(RequestRecorder):
    """A recorder that also counts touches, for refusal-before-IO asserts."""

    def __init__(self, responder):  # type: ignore[no-untyped-def]
        super().__init__(responder)
        self.touches = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.touches += 1
        return super().__call__(request)


class ConformanceAdapter:
    """One adapter bound to its canned response and its recorder.

    ``sent_user_text()`` reads the first user-turn text back out of the
    adapter's own dialect — recorder body for the HTTP adapters, the
    recorded request list for echo — the one place the dialects are
    allowed to differ, and the assertion site stays uniform.
    """

    def __init__(self, name: str, provider, recorder: CountingRecorder,
                 sent_user_text) -> None:
        self.name = name
        self.provider = provider
        self.recorder = recorder
        self.sent_user_text = sent_user_text


def _build(monkeypatch: pytest.MonkeyPatch, text: str) -> list[ConformanceAdapter]:
    monkeypatch.setenv(_KEY_ENV, FAKE_KEY)
    adapters: list[ConformanceAdapter] = []

    recorder = CountingRecorder(lambda _req: _anthropic_response(text))
    adapters.append(ConformanceAdapter(
        "anthropic",
        AnthropicProvider(api_key_env=_KEY_ENV, client=mock_client(recorder)),
        recorder,
        lambda rec=recorder: rec.body["messages"][0]["content"],
    ))

    recorder = CountingRecorder(lambda _req: openai_chat_response(text))
    adapters.append(ConformanceAdapter(
        "openai_compatible",
        OpenAICompatibleProvider(
            model="m", base_url="http://localhost:1",
            api_key=FAKE_KEY, client=mock_client(recorder),
        ),
        recorder,
        lambda rec=recorder: rec.body["messages"][0]["content"],
    ))

    recorder = CountingRecorder(lambda _req: gemini_response(text))
    adapters.append(ConformanceAdapter(
        "gemini",
        GeminiProvider(api_key_env=_KEY_ENV, client=mock_client(recorder)),
        recorder,
        lambda rec=recorder: rec.body["contents"][0]["parts"][0]["text"],
    ))

    recorder = CountingRecorder(lambda _req: _ollama_response(text))
    adapters.append(ConformanceAdapter(
        "ollama",
        OllamaProvider(client=mock_client(recorder)),
        recorder,
        lambda rec=recorder: rec.body["messages"][0]["content"],
    ))

    echo = EchoProvider()
    adapters.append(ConformanceAdapter(
        "echo", echo, CountingRecorder(lambda _r: httpx.Response(200)),
        lambda: echo.calls[-1].messages[0].content,
    ))
    return adapters


def _legacy_request(text: str) -> CompletionRequest:
    return CompletionRequest(messages=(Message(role="user", content=text),))


def _blocks_request(text: str) -> CompletionRequest:
    return CompletionRequest(
        messages=(Message.with_blocks("user", ContentBlock.text_block(text)),)
    )


def _image_request() -> CompletionRequest:
    block = ContentBlock.image_block(
        digest=_DIGEST, size="1024", pixels="786432",
        provenance="operator_upload", access="internal",
        ref=f"content://{_DIGEST}",
    )
    return CompletionRequest(messages=(Message.with_blocks("user", block),))


@pytest.fixture()
def built(monkeypatch: pytest.MonkeyPatch) -> list[ConformanceAdapter]:
    return _build(monkeypatch, "conformed")


# ---------------------------------------------------------------------------
# 1. wire parity: blocks request == legacy request, on every adapter
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["legacy", "blocks"])
async def test_wire_parity(built, kind: str) -> None:
    for adapter in built:
        if kind == "legacy":
            request = _legacy_request("hello seam")
        else:
            request = _blocks_request("hello seam")
        response = await adapter.provider.complete(request)
        if adapter.name == "echo":
            # echo attests its input instead of serving a canned completion.
            assert response.text.endswith("hello seam"), adapter.name
        else:
            assert response.text == "conformed", adapter.name
        assert adapter.sent_user_text() == "hello seam", adapter.name


async def _wire_identical(built, first: CompletionRequest, second: CompletionRequest) -> None:
    """The two requests must produce identical bodies on every adapter."""
    for adapter in built:
        await adapter.provider.complete(first)
        seen_one = adapter.sent_user_text()
        if adapter.recorder.touches:
            body_one = json.dumps(adapter.recorder.body, sort_keys=True)
        await adapter.provider.complete(second)
        seen_two = adapter.sent_user_text()
        assert seen_one == seen_two, f"{adapter.name}: user turn diverges"
        if adapter.recorder.touches:
            body_two = json.dumps(adapter.recorder.body, sort_keys=True)
            assert body_one == body_two, (
                f"{adapter.name}: wire bodies diverge"
            )


@pytest.mark.asyncio
async def test_blocks_request_is_wire_identical_to_its_legacy_twin(built) -> None:
    await _wire_identical(built, _legacy_request("twin"), _blocks_request("twin"))


@pytest.mark.asyncio
async def test_multi_message_join_rule_reaches_the_wire(built) -> None:
    request = CompletionRequest(
        messages=(
            Message.with_blocks(
                "user",
                ContentBlock.text_block("part one"),
                ContentBlock.text_block("part two"),
            ),
        )
    )
    for adapter in built:
        await adapter.provider.complete(request)
        assert adapter.sent_user_text() == "part one\npart two", adapter.name


# ---------------------------------------------------------------------------
# 2. the refusal: identical exception, zero transport touches, everywhere
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_media_refusal_is_uniform_and_never_touches_the_transport(built) -> None:
    for adapter in built:
        with pytest.raises(BlocksUnsupportedError) as excinfo:
            await adapter.provider.complete(_image_request())
        assert excinfo.value.refusal_code == "MODALITY_UNSUPPORTED", adapter.name
        assert adapter.recorder.touches == 0, adapter.name


# ---------------------------------------------------------------------------
# 3. plain-text responses: empty tails everywhere
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_plain_text_response_has_empty_block_tails(built) -> None:
    for adapter in built:
        response = await adapter.provider.complete(_legacy_request("tail check"))
        assert len(response.output_blocks) == 0, adapter.name
        assert len(response.tool_calls) == 0, adapter.name
        dumped = response.model_dump()
        assert "output_blocks" not in dumped, adapter.name
        assert "tool_calls" not in dumped, adapter.name


# ---------------------------------------------------------------------------
# 4. declarations + canonical round trip
# ---------------------------------------------------------------------------


def test_every_conformance_adapter_declares_text_only(built) -> None:
    for adapter in built:
        declaration = AdapterBlockDeclaration.from_adapter(adapter.provider)
        assert declaration.to_payload() == {
            "accepts_input_blocks": ["text"],
            "produces_output_blocks": ["text"],
        }, adapter.name


def test_blocks_carrying_message_survives_canonical_json_round_trip() -> None:
    message = Message.with_blocks(
        "user",
        ContentBlock.text_block("journaled"),
    )
    payload = message.model_dump(mode="json")
    once = canonical_json(payload)
    twice = canonical_json(json.loads(once))
    assert once == twice
    restored = Message.model_validate(json.loads(once))
    assert restored == message
    assert restored.blocks is not None
    assert restored.blocks[0].text == "journaled"


# ---------------------------------------------------------------------------
# 5. the seam validates every adapter's OWN requests the same way
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_validate_request_blocks_agrees_with_every_adapter(built) -> None:
    """The seam validator and each adapter's open() agree, per request."""
    for adapter in built:
        assert validate_request_blocks(_blocks_request("ok"), adapter.provider) is None
        assert validate_request_blocks(_legacy_request("ok"), adapter.provider) is None
        with pytest.raises(BlocksUnsupportedError):
            validate_request_blocks(_image_request(), adapter.provider)
