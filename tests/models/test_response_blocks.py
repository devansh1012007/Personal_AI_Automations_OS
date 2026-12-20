"""The §9.3/§9.4 response-side tails: typed output, tool calls, ledger safety.

Three subjects:

* ``ToolCall`` — a provider-requested tool invocation as data, its
  ``arguments_json`` validated to parse at construction;
* round-trips — a response carrying ``output_blocks``/``tool_calls``
  serialises and re-parses to itself (§9.4 bullet 7);
* ``to_payload`` — the ledger row carries counts and digests, never raw
  media and never tool arguments (§9.4 bullet 8).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from paa.models.base import CompletionResponse, ToolCall
from paa.models.content import ContentBlock

_HEXDIGEST = "a" * 64
_IMAGE_BLOCK = ContentBlock.image_block(
    digest=_HEXDIGEST,
    size="1024",
    pixels="786432",
    provenance="model_generated",
    access="public",
    ref=f"content://{_HEXDIGEST}",
)


# ---------------------------------------------------------------------------
# ToolCall
# ---------------------------------------------------------------------------


def test_a_tool_call_with_json_arguments_parses() -> None:
    call = ToolCall(id="call-1", name="read_file", arguments_json='{"path": "x"}')
    assert call.name == "read_file"


@pytest.mark.parametrize(
    "arguments",
    ["not json", "{'single': 'quotes'}", "[unclosed"],
)
def test_a_tool_call_with_non_json_arguments_refuses(arguments: str) -> None:
    """§9.3: arguments arrive as data, so unparseable data is refused by shape.

    A row whose arguments are not JSON is a provider-protocol defect,
    and failing at construction keeps the row's provenance — failing in
    the executor's ``json.loads`` would blame the executor.
    """
    with pytest.raises(ValidationError, match="does not parse"):
        ToolCall(id="call-1", name="tool", arguments_json=arguments)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"id": "", "name": "t", "arguments_json": "{}"},
        {"id": "x" * 129, "name": "t", "arguments_json": "{}"},
        {"id": "ok", "name": "", "arguments_json": "{}"},
        {"id": "ok", "name": "t", "arguments_json": "{}", "extra": 1},
    ],
)
def test_tool_call_shape_bounds_refuse(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        ToolCall(**kwargs)


# ---------------------------------------------------------------------------
# Round-trips (§9.4 bullet 7)
# ---------------------------------------------------------------------------


def test_a_tool_call_round_trips_through_serialisation() -> None:
    call = ToolCall(id="call-9", name="read_file", arguments_json='{"path": "a"}')
    reparsed = ToolCall.model_validate_json(call.model_dump_json())
    assert reparsed == call


def test_a_full_response_round_trips() -> None:
    response = CompletionResponse(
        text="",
        model="claude-sonnet-5",
        provider="anthropic",
        finish_reason="tool_use",
        output_blocks=(_IMAGE_BLOCK,),
        tool_calls=(
            ToolCall(id="call-9", name="read_file", arguments_json='{"p": 1}'),
        ),
    )
    reparsed = CompletionResponse.model_validate_json(
        response.model_dump_json()
    )
    assert reparsed == response


def test_a_text_only_response_serialises_to_the_legacy_bytes() -> None:
    """The response-side half of the §9.4(1) pin: no tails, no new keys."""
    legacy = CompletionResponse(text="hi", model="m", provider="p")
    dumped = legacy.model_dump_json()
    assert "output_blocks" not in dumped
    assert "tool_calls" not in dumped


# ---------------------------------------------------------------------------
# to_payload: the ledger never carries payloads (§9.4 bullet 8)
# ---------------------------------------------------------------------------


def test_to_payload_carries_counts_and_digests_only() -> None:
    response = CompletionResponse(
        text="answer",
        model="m",
        provider="p",
        output_blocks=(_IMAGE_BLOCK,),
        tool_calls=(
            ToolCall(id="c1", name="read_file", arguments_json='{"p": 1}'),
            ToolCall(id="c2", name="list_dir", arguments_json='{"p": 2}'),
        ),
    )
    payload = response.to_payload()
    assert payload["tool_call_count"] == 2
    assert payload["tool_call_names"] == ["read_file", "list_dir"]
    assert payload["output_block_count"] == 1
    assert payload["output_block_digests"] == [_IMAGE_BLOCK.block_digest]
    # The canaries: neither tool arguments nor any media payload ride.
    assert '{"p"' not in repr(payload)
    assert _HEXDIGEST not in repr(payload["output_block_digests"][0])


def test_a_legacy_response_payload_is_unchanged() -> None:
    """The pre-change payload keys, and nothing else, for a plain response."""
    payload = CompletionResponse(
        text="answer", model="m", provider="p", prompt_tokens=3
    ).to_payload()
    assert payload == {
        "provider": "p",
        "model": "m",
        "prompt_tokens": 3,
        "completion_tokens": 0,
        "finish_reason": None,
        "latency_ms": 0.0,
    }
