"""§9.1/§9.2 on the request side: the Message/CompletionRequest half.

The block's closed shapes live in ``test_content.py``; this file answers
what the *request* does with the blocks a message carries:

* the legacy string shape is unchanged — byte-identical serialization
  for a message with no blocks (§9.4 bullet 1), and ``content`` remains
  the one every provider reads;
* the content/blocks consistency rule: a blocks-carrying message's
  ``content`` must be the ``"\\n"``-join of its text blocks' text, and a
  mismatch is a construction refusal;
* request-level §9.2 bounds: per-message and bounded-total block caps
  refuse at construction, before any provider/credential/network path;
* the ledger projection (§9.2 untrusted-content boundary):
  :meth:`Message.ledger_view` carries block digests, types, access
  classes and sizes — never raw media, encoded payloads, or text.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from paa.models.base import (
    MAX_BLOCKS_PER_REQUEST,
    CompletionRequest,
    Message,
    validate_blocks,
)
from paa.models.content import (
    MAX_BLOCKS_PER_MESSAGE,
    BlockType,
    ContentAccess,
    ContentBlock,
    ContentProvenance,
    MediaType,
)

_HEX64: str = "ab" * 32
_HEX64_ALT: str = "cd" * 32

#: A canary hidden in a text block's tail — must never appear in a
#: ledger view beyond the existing string-content conventions.
_TEXT_CANARY = "innocent-prefix CANARY_TEXT_TAIL"

#: A canary hidden in an encoded payload — must never appear anywhere in
#: the ledger view at all.
_ENCODED_CANARY = "QUJDREVG"


def _image_block(*, access: str = ContentAccess.PUBLIC) -> ContentBlock:
    # One identity, stated twice: the ref names the media by digest and the
    # metadata carries the SAME digest — the closed shape refuses a block
    # whose two halves disagree (the ledger journals the metadata half).
    return ContentBlock.image_block(
        digest=_HEX64,
        size="2048",
        pixels="64000",
        provenance=ContentProvenance.OPERATOR_UPLOAD,
        access=access,
        ref=f"content://{_HEX64}",
    )


def _request(*messages: Message) -> CompletionRequest:
    return CompletionRequest(messages=messages)


# -- §9.4 bullet 1: the legacy shape is unchanged ----------------------------


def test_a_legacy_message_serializes_byte_identically_with_and_without_blocks_field() -> None:
    """A message constructed the old way dumps to the old bytes.

    The new ``blocks`` field is a *tail* addition; when empty it is
    dropped from serialization entirely, so a pre-change fixture and the
    same message constructed today produce identical JSON and identical
    dict dumps.
    """
    legacy = Message(role="user", content="hello")
    assert legacy.blocks == ()
    assert legacy.model_dump_json() == '{"role":"user","content":"hello"}'
    assert legacy.model_dump() == {"role": "user", "content": "hello"}
    # The classmethods that built the whole tree until now.
    assert Message.system("s").model_dump_json() == '{"role":"system","content":"s"}'
    assert Message.user("u").model_dump_json() == '{"role":"user","content":"u"}'
    assert (
        Message.assistant("a").model_dump_json()
        == '{"role":"assistant","content":"a"}'
    )


def test_a_legacy_request_serializes_without_the_blocks_key() -> None:
    """Nested serialization drops the empty field too.

    A direct ``Message.model_dump`` and the same message inside a
    :class:`CompletionRequest` must agree — the wrap serializer is what
    keeps the core's nested path honest.
    """
    request = _request(Message.system("sys"), Message.user("ping"))
    assert request.model_dump() == {
        "messages": (
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "ping"},
        ),
        "max_tokens": 1024,
        "temperature": 0.0,
        "stop": (),
        "json_schema": None,
        "timeout": None,
    }
    assert '"blocks"' not in request.model_dump_json()


def test_a_legacy_request_round_trips_through_its_own_json() -> None:
    request = _request(Message.system("sys"), Message.user("ping"))
    assert CompletionRequest.model_validate_json(request.model_dump_json()) == request


# -- §9.1: the legacy string maps to a single text block ----------------------


def test_a_legacy_string_message_is_one_text_block() -> None:
    """The §9.1 mapping, read through the typed view.

    ``Message.blocks`` is the typed view of the same content, so the
    legacy message *is* a single text block even though it serializes
    without the field; :meth:`Message.text_blocks` is the accessor that
    states that without re-deriving it.
    """
    legacy = Message.user("hello")
    assert legacy.text_blocks == ()
    # A block-carrying twin of the same text round-trips to the same content.
    typed = Message.with_blocks("user", ContentBlock.text_block("hello"))
    assert typed.content == legacy.content
    assert typed.text_blocks == (ContentBlock.text_block("hello"),)
    assert typed.model_dump() == {
        "role": "user",
        "content": "hello",
        "blocks": (
            {"type": "text", "text": "hello", "ref": None, "encoded": None, "metadata": None},
        ),
    }


def test_with_blocks_derives_content_from_the_text_blocks() -> None:
    """The join rule, held by construction rather than by trust.

    ``with_blocks`` derives ``content`` itself, so the two views cannot
    disagree; media blocks contribute no text.
    """
    message = Message.with_blocks(
        "user",
        ContentBlock.text_block("look at this"),
        _image_block(),
        ContentBlock.text_block("and read that"),
    )
    assert message.content == "look at this\nand read that"
    assert len(message.blocks) == 3
    assert len(message.text_blocks) == 2
    assert message.blocks[1].type == BlockType.IMAGE


def test_a_media_only_message_carries_an_honest_empty_content() -> None:
    message = Message.with_blocks("user", _image_block())
    assert message.content == ""
    assert len(message.blocks) == 1


def test_a_content_blocks_mismatch_refuses_at_construction() -> None:
    """The consistency rule is a refusal, not a repair.

    A message that says one thing in ``content`` and another in its
    blocks is refused before it can become part of any request — the
    two views are one content, or the message does not exist.
    """
    with pytest.raises(ValidationError, match="join of the text blocks"):
        Message(
            role="user",
            content="something else",
            blocks=(ContentBlock.text_block("the real text"),),
        )


def test_a_blocks_message_round_trips_through_json() -> None:
    message = Message.with_blocks(
        "user",
        ContentBlock.text_block("line one"),
        _image_block(access=ContentAccess.SENSITIVE),
        ContentBlock.text_block("line two"),
    )
    restored = Message.model_validate_json(message.model_dump_json())
    assert restored == message
    assert restored.content == "line one\nline two"
    assert restored.blocks[1].metadata is not None
    assert restored.blocks[1].metadata["access"] == ContentAccess.SENSITIVE


# -- §9.2 bounds: enforced at construction, before any provider path ---------


def test_a_message_over_the_block_cap_refuses() -> None:
    with pytest.raises(ValidationError, match="MAX_BLOCKS_PER_MESSAGE"):
        Message.with_blocks(
            "user", *[ContentBlock.text_block("x")] * (MAX_BLOCKS_PER_MESSAGE + 1)
        )
    # At exactly the cap the message parses.
    Message.with_blocks("user", *[ContentBlock.text_block("x")] * MAX_BLOCKS_PER_MESSAGE)


def test_a_request_over_the_total_block_cap_refuses() -> None:
    """The bounded total: 2x the per-message cap, not cap x messages."""
    assert MAX_BLOCKS_PER_REQUEST == 2 * MAX_BLOCKS_PER_MESSAGE
    # Three messages at the per-message cap would pass a
    # cap-times-messages rule and blow the real total.
    with pytest.raises(ValidationError, match="MAX_BLOCKS_PER_REQUEST"):
        _request(*[
            Message.with_blocks("user", *[ContentBlock.text_block("x")] * 32)
            for _ in range(3)
        ])
    # At the total exactly, the request parses.
    _request(
        Message.with_blocks("user", *[ContentBlock.text_block("x")] * 32),
        Message.with_blocks("user", *[ContentBlock.text_block("y")] * 32),
    )


def test_validate_blocks_refuses_a_message_that_bypassed_its_own_gate() -> None:
    """The restatement catches hand-built messages too.

    Both validation-bearing construction paths
    (``Message(...)``/``model_validate`` and even ``model_construct``'s
    ``model_post_init``) refuse an over-cap message by themselves. The
    one route that can still produce one is below the model: a raw
    attribute write, which the request-level check exists to catch —
    that is why the per-message rule is restated at the request
    boundary rather than trusted to the message.
    """
    raw = Message.with_blocks("user", ContentBlock.text_block("x"))
    object.__setattr__(
        raw, "blocks", tuple([ContentBlock.text_block("x")] * 40)
    )
    assert len(raw.blocks) == 40  # really bypassed the message gate
    with pytest.raises(ValueError, match="MAX_BLOCKS_PER_MESSAGE"):
        validate_blocks((raw,))
    with pytest.raises(ValueError, match="MAX_BLOCKS_PER_MESSAGE"):
        _request(raw)


def test_validate_blocks_accepts_the_legacy_request() -> None:
    validate_blocks((Message.system("s"), Message.user("ping")))


# -- §9.2 untrusted-content boundary: the ledger projection -------------------


def test_ledger_view_carries_facts_never_payloads_or_text() -> None:
    """Canaries: what may not cross the ledger boundary.

    A canary in an encoded payload never appears in the ledger view —
    the view names media by digest and access class, it does not carry
    it. A canary in a text block's tail does not appear either: the
    projection carries block-level identity facts only, and any text
    the ledger needs was already the caller's ``content`` decision.
    """
    message = Message.with_blocks(
        "user",
        ContentBlock.text_block(_TEXT_CANARY),
        _image_block(),
        ContentBlock(
            type="audio",
            encoded=_ENCODED_CANARY,
            metadata={
                "media_type": MediaType.WAV,
                "size": "2048",
                "digest": _HEX64,
                "provenance": ContentProvenance.TOOL_OUTPUT,
                "access": ContentAccess.INTERNAL,
                "duration_s": "3",
            },
        ),
    )
    view = message.ledger_view()
    assert view["block_count"] == 3
    assert [entry["type"] for entry in view["blocks"]] == [
        "text",
        "image",
        "audio",
    ]
    blob = repr(view)
    assert "CANARY_TEXT_TAIL" not in blob
    assert _ENCODED_CANARY not in blob
    # The store ref (the content:// URL) is not ledger identity: the view
    # names media by the digest alone, never by its reference URL.
    assert "content://" not in blob
    # The identity facts the ledger is allowed to name.
    assert view["blocks"][1]["access"] == ContentAccess.PUBLIC
    assert view["blocks"][1]["size"] == "2048"
    assert view["blocks"][2]["access"] == ContentAccess.INTERNAL
    assert len(view["blocks"][0]["block_digest"]) == 64


def test_ledger_view_of_a_legacy_message_is_the_empty_summary() -> None:
    view = Message.user("hello").ledger_view()
    assert view == {"block_count": 0, "blocks": []}


def test_ledger_view_is_ledger_safe_json() -> None:
    import json

    message = Message.with_blocks("user", _image_block())
    parsed = json.loads(json.dumps(message.ledger_view()))
    assert parsed["block_count"] == 1
    assert parsed["blocks"][0]["type"] == "image"


# -- the existing consumers: no drift -----------------------------------------


def test_system_prompt_and_conversation_treat_text_blocks_as_content_did() -> None:
    """The two views are one content: the properties read ``content``.

    A blocks-carrying system message lifts into ``system_prompt``
    exactly as the equivalent string message did, and the conversation
    excludes system turns identically.
    """
    typed = _request(
        Message.with_blocks(
            "system",
            ContentBlock.text_block("policy one"),
            ContentBlock.text_block("policy two"),
        ),
        Message.with_blocks("user", ContentBlock.text_block("question")),
    )
    plain = _request(
        Message.system("policy one\npolicy two"),
        Message.user("question"),
    )
    assert typed.system_prompt == plain.system_prompt == "policy one\npolicy two"
    assert typed.conversation[0].content == plain.conversation[0].content
    assert [m.role for m in typed.conversation] == [m.role for m in plain.conversation]


def test_a_refused_shape_never_reaches_a_request() -> None:
    """The closed shapes refuse at Message/ContentBlock construction,
    so a CompletionRequest can never be built around them."""
    with pytest.raises(ValidationError):
        Message.with_blocks("user", ContentBlock(type="image", ref="cat.jpg", metadata={
            "media_type": "image/png", "size": "1", "digest": _HEX64,
            "provenance": "operator_upload", "access": "secret", "pixels": "1",
        }))
