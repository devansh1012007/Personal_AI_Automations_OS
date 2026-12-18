"""Token-count coercion: anything odd is "not reported", never a crash.

``_as_count`` guards the usage counters on both HTTP providers' responses.
Python's ``json.loads`` happily produces ``NaN``/``±Infinity`` floats from a
peer's body (both are bare literals in the non-strict grammar), and ``int()``
on either raises ``ValueError`` — so a server reporting a non-finite count
used to end the *whole call* with an opaque crash instead of recording the
response with the count it could not vouch for. "Not reported" (``0``) is
what every other malformed value already became; non-finite floats now take
the same road, on both providers, so one odd header cannot buy a crash.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from paa.models.base import CompletionRequest, Message
from paa.models.ollama_provider import OllamaProvider
from paa.models.ollama_provider import _as_count as ollama_count
from paa.models.openai_compatible_provider import OpenAICompatibleProvider
from paa.models.openai_compatible_provider import _as_count as openai_count

from .conftest import FAKE_KEY, RequestRecorder, mock_client

_REQUEST = CompletionRequest(messages=(Message.user("ping"),))

#: Both providers keep a private copy of the same coercion (import-light
#: modules), so the contract is pinned for each — a drift in one must fail
#: here, not silently diverge at runtime.
COUNTS = [ollama_count, openai_count]


@pytest.mark.parametrize("as_count", COUNTS)
class TestTheContract:
    def test_finite_values_are_taken(self, as_count) -> None:
        assert as_count(3) == 3
        assert as_count(3.9) == 3  # ints truncate, as they always did
        assert as_count(0) == 0

    def test_negatives_clamp_to_zero(self, as_count) -> None:
        assert as_count(-5) == 0

    def test_a_bool_is_not_a_count(self, as_count) -> None:
        # ``True`` is 1 under ``int()``; it is not a token count.
        assert as_count(True) == 0
        assert as_count(False) == 0

    def test_non_numeric_garbage_is_not_reported(self, as_count) -> None:
        assert as_count(None) == 0
        assert as_count("12") == 0
        assert as_count({"tokens": 1}) == 0

    def test_nan_and_infinity_are_not_reported(self, as_count) -> None:
        """The row's own regression: non-finite floats must not crash ``int()``."""
        assert as_count(float("nan")) == 0
        assert as_count(float("inf")) == 0
        assert as_count(float("-inf")) == 0

    def test_a_huge_int_still_counts(self, as_count) -> None:
        # The finiteness guard is float-scoped on purpose: ``math.isfinite``
        # raises ``OverflowError`` on astronomically large *ints*, and a huge
        # int coerces fine — it must keep its value, not become 0.
        assert as_count(10**30) == 10**30


def _ollama_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": "qwen2.5:3b-instruct",
        "message": {"role": "assistant", "content": "pong"},
        "done_reason": "stop",
        "prompt_eval_count": 3,
        "eval_count": 5,
    }
    payload.update(overrides)
    return payload


async def test_an_ollama_response_with_a_nan_count_still_completes() -> None:
    """A non-finite count on the Ollama path is 0, not a crash (row 448)."""
    payload = _ollama_payload()
    body = json.dumps(payload)
    body = body.replace('"prompt_eval_count": 3', '"prompt_eval_count": NaN')
    body = body.replace('"eval_count": 5', '"eval_count": Infinity')
    recorder = RequestRecorder(
        lambda _req: httpx.Response(200, text=body, headers={"content-type": "application/json"})
    )
    provider = OllamaProvider("qwen2.5:3b-instruct", client=mock_client(recorder))

    response = await provider.complete(_REQUEST)

    assert response.text == "pong"
    assert response.prompt_tokens == 0
    assert response.completion_tokens == 0


async def test_an_openai_response_with_a_nan_count_still_completes() -> None:
    """A non-finite count in ``usage`` is 0, not a crash (row 449)."""
    # Written as text on purpose: httpx's json= encoder refuses NaN, while a
    # real peer's body carries the bare literals and Python's json.loads
    # happily parses them — exactly the path the crash used to ride.
    body = (
        '{"model":"test-model",'
        '"choices":[{"message":{"content":"pong"},"finish_reason":"stop"}],'
        '"usage":{"prompt_tokens":NaN,"completion_tokens":Infinity}}'
    )
    recorder = RequestRecorder(
        lambda _req: httpx.Response(200, text=body, headers={"content-type": "application/json"})
    )
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        client=mock_client(recorder),
    )

    response = await provider.complete(_REQUEST)

    assert response.text == "pong"
    assert response.prompt_tokens == 0
    assert response.completion_tokens == 0
