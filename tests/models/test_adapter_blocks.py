"""The §9.3 adapter block seam: declarations, refusals, compat pins.

Three subjects, one file (they share one fixture — the adapters):

* the **declaration table** — every adapter declares what it genuinely
  serialises, and a declaration that grows without conversion code is
  caught by pinning each adapter's declared sets to the honest v1 values;
* the **refusal** — a request carrying an undeclared block type is
  refused before the adapter's credential lookup and before any HTTP
  client is touched, with the Wave-5 ``MODALITY_UNSUPPORTED`` code on
  the error, and the adapter records nothing (no call, no escalation);
* the **compatibility pin** — a text-blocks request serialises through
  the unchanged ``content`` path, byte-identically to the legacy string
  message (§9.4 bullet 1).
"""

from __future__ import annotations

import pytest

from paa.models.adapter_blocks import (
    AdapterBlockDeclaration,
    BlocksUnsupportedError,
    request_block_types,
    text_blocks_only,
    validate_blocks_for_adapter,
    validate_request_blocks,
)
from paa.models.anthropic_provider import AnthropicProvider
from paa.models.base import CompletionRequest, Message
from paa.models.content import ContentBlock
from paa.models.echo_provider import EchoProvider
from paa.models.gemini_provider import GeminiProvider
from paa.models.negotiation import MODALITY_UNSUPPORTED
from paa.models.ollama_provider import OllamaProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider

_HEXDIGEST = "a" * 64


def _image_request() -> CompletionRequest:
    """A request whose only message carries one image block."""
    block = ContentBlock.image_block(
        digest=_HEXDIGEST,
        size="1024",
        pixels="786432",
        provenance="operator_upload",
        access="internal",
        ref=f"content://{_HEXDIGEST}",
    )
    return CompletionRequest(
        messages=(Message.with_blocks("user", block),)
    )


def _text_blocks_request() -> CompletionRequest:
    return CompletionRequest(
        messages=(
            Message.with_blocks("user", ContentBlock.text_block("question")),
        )
    )


# ---------------------------------------------------------------------------
# The declaration table
# ---------------------------------------------------------------------------


def test_every_adapter_declares_text_only_v1() -> None:
    """The honest v1 declaration: text in, text out, on all five adapters.

    A declaration is a capability claim; the conversion code is the
    capability. Until an adapter learns to serialise a media block into
    its provider dialect, declaring anything beyond text here would be
    the exact over-claim §8.2's closing rule refuses on the descriptor
    side — so the pin is the declared sets themselves, and growing them
    means growing this test *with* the conversion code.
    """
    adapters = (
        AnthropicProvider(client=_fake_client()),
        OpenAICompatibleProvider(
            model="m", base_url="http://localhost:1", client=_fake_client()
        ),
        GeminiProvider(client=_fake_client()),
        OllamaProvider(client=_fake_client()),
        EchoProvider(),
    )
    for adapter in adapters:
        declaration = AdapterBlockDeclaration.from_adapter(adapter)
        assert declaration.accepts_input_blocks == frozenset({"text"}), (
            type(adapter).__name__
        )
        assert declaration.produces_output_blocks == frozenset({"text"}), (
            type(adapter).__name__
        )


def test_a_missing_declaration_is_a_type_error() -> None:
    """An adapter that forgot to declare supports nothing only by saying so."""
    with pytest.raises(TypeError, match="must declare"):
        AdapterBlockDeclaration.from_adapter(object())


def test_a_declaration_outside_the_vocabulary_refuses() -> None:
    with pytest.raises(ValueError, match="not block types"):
        AdapterBlockDeclaration(
            accepts_input_blocks=frozenset({"smell"}),
            produces_output_blocks=frozenset({"text"}),
        )


def test_the_declaration_payload_is_closed_and_sorted() -> None:
    declaration = AdapterBlockDeclaration(
        accepts_input_blocks=frozenset({"text", "image"}),
        produces_output_blocks=frozenset({"text"}),
    )
    assert declaration.to_payload() == {
        "accepts_input_blocks": ["image", "text"],
        "produces_output_blocks": ["text"],
    }


# ---------------------------------------------------------------------------
# Reading a request's blocks
# ---------------------------------------------------------------------------


def test_a_legacy_request_carries_no_block_types() -> None:
    request = CompletionRequest(
        messages=(Message(role="user", content="plain"),)
    )
    assert request_block_types(request) == frozenset()
    assert text_blocks_only(request) is True


def test_request_block_types_is_the_closed_union() -> None:
    assert request_block_types(_image_request()) == frozenset({"image"})


# ---------------------------------------------------------------------------
# The refusal: before credentials, before HTTP, typed, non-escalating
# ---------------------------------------------------------------------------


def _fake_client() -> object:
    """A client that fails the test if the adapter reaches HTTP."""

    class RecordingNeverCalled:
        def __init__(self) -> None:
            self.calls: list[object] = []

        def record(self, item: object) -> None:
            self.calls.append(item)

    return RecordingNeverCalled()


@pytest.mark.parametrize(
    "make_adapter,key_policy",
    [
        (lambda: AnthropicProvider(
            client=_fake_client(), api_key_env="PAA_TEST_KEY"
        ), "unset"),
        (lambda: OpenAICompatibleProvider(
            model="m",
            base_url="http://localhost:1",
            client=_fake_client(),
            api_key="canary-must-not-be-read",
        ), "canary"),
        (lambda: GeminiProvider(
            client=_fake_client(), api_key_env="PAA_TEST_KEY"
        ), "unset"),
        (lambda: OllamaProvider(client=_fake_client()), "none"),
        (lambda: EchoProvider(), "none"),
    ],
    ids=["anthropic", "openai", "gemini", "ollama", "echo"],
)
def test_an_undeclared_block_refuses_before_any_io(
    make_adapter, key_policy, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The §9.2/§9.4(3) pin, per adapter.

    The refusal must fire before credential release and before any HTTP
    client use. The ordering proof is structural, not asserted after the
    fact: for anthropic and gemini the key env is deliberately left
    UNSET, so an adapter that moved its credential read ahead of
    ``validate_request_blocks`` would answer ``ModelUnavailableError``
    (missing key) here and FAIL this test, while the correct order
    answers the typed refusal before any credential lookup at all.
    openai's credential is a constructor canary: if any refusal path
    ever quoted it, the leak guard below fails. The echo adapter
    records every request it is handed; the four HTTP adapters hold an
    untyped fake whose method calls would surface as an error. What is
    asserted is the typed refusal: its code, and that it is NOT
    ``ModelUnavailableError`` (the router escalates on that class — an
    escalation here would mis-record a policy refusal as a provider
    failure).
    """

    if key_policy == "unset":
        monkeypatch.delenv("PAA_TEST_KEY", raising=False)
    elif key_policy == "canary":
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    adapter = make_adapter()
    request = _image_request()

    from paa.models.base import ModelUnavailableError

    with pytest.raises(BlocksUnsupportedError) as info:
        import asyncio

        asyncio.run(adapter.complete(request))

    assert info.value.refusal_code == MODALITY_UNSUPPORTED
    assert not isinstance(info.value, ModelUnavailableError)
    assert info.value.details["refusal_code"] == MODALITY_UNSUPPORTED
    assert info.value.details["provider"]
    assert "canary-must-not-be-read" not in str(info.value)
    if isinstance(adapter, EchoProvider):
        # The echo adapter's own record proves the request never landed.
        assert adapter.call_count == 0


def test_the_refusal_names_the_types_not_the_content() -> None:
    """The diagnostic is requirement names, never request content."""
    adapter = EchoProvider()
    request = _image_request()
    with pytest.raises(BlocksUnsupportedError) as info:
        validate_request_blocks(request, adapter)
    message = str(info.value)
    assert "image" in message
    assert _HEXDIGEST not in message


def test_the_declared_path_validates_without_error() -> None:
    """A text-blocks request passes every adapter's declaration."""
    validate_request_blocks(_text_blocks_request(), EchoProvider())
    declaration = AdapterBlockDeclaration(
        accepts_input_blocks=frozenset({"text"}),
        produces_output_blocks=frozenset({"text"}),
    )
    validate_blocks_for_adapter(_text_blocks_request(), declaration)


# ---------------------------------------------------------------------------
# The compatibility pin (§9.4 bullet 1)
# ---------------------------------------------------------------------------


async def test_text_blocks_build_the_same_provider_body_as_legacy() -> None:
    """The §9.4(1) compatibility pin, at the layer that matters.

    The provider body is built from ``Message.content`` (anthropic reads
    it at its ``_build_body`` conversation mapping; the others follow
    the same neutral-request contract), so a text-blocks request and
    its legacy twin must build **the same body** — the blocks tail is a
    typed view riding along, never a second source the adapter could
    read differently. Byte-identity of the *request object* is not the
    claim (a blocks-carrying message serialises its blocks by design,
    for consumers that want them); identity of what crosses the wire is.
    """
    provider = AnthropicProvider(client=_fake_client())
    legacy = CompletionRequest(
        messages=(Message(role="user", content="question"),)
    )
    typed = _text_blocks_request()

    assert provider._build_body(legacy) == provider._build_body(typed)
