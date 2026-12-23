"""The legacy int seam's usage honesty at the router aggregate (T-307).

INV-06 §(b): ``CompletionResponse``'s token counts are ``0`` when the
provider reported nothing — the wire shape's documented under-count — and
the router's per-provider aggregate used to sum those zeros unconditionally,
so an unreported call added a measured-looking ``0`` and nothing anywhere
said so. The fix is the two-sided seam INV-06 designs: the read side
(:attr:`~paa.models.base.CompletionResponse.usage_reported`) distinguishes
"the provider said nothing" from a measured count without changing the
response contract's shape, and the aggregate side
(:data:`~paa.models.router.ProviderUsage.unreported_calls`) counts every
completed-but-unreported call so ``token_usage()`` can say "N calls, M of
them unreported" — the CostEstimator's rule stated at the router aggregate.

Reversal: with the counter (or the property) reverted, the unreported tests
below fail — the aggregate goes back to laundering the default as data.
"""

from __future__ import annotations

import pytest

from paa.config import ModelSettings
from paa.models.base import (
    CompletionRequest,
    CompletionResponse,
    Message,
    ModelProvider,
    ModelTier,
    StructuredTurn,
    TurnUsage,
)
from paa.models.router import EscalatingModelRouter


class _ScriptedProvider(ModelProvider):
    """A local double that returns exactly the usage story a test needs.

    One instance serves one ``complete``/``complete_structured_with_usage``
    answer each (scripted per test); ``error`` makes either path raise so
    the failure arm of the aggregate is pinnable without any network.
    """

    def __init__(
        self,
        *,
        response: CompletionResponse | None = None,
        structured: StructuredTurn | None = None,
        error: Exception | None = None,
    ) -> None:
        super().__init__()
        self._response = response
        self._structured = structured
        self._error = error

    @property
    def name(self) -> str:
        return "scripted"

    @property
    def tier(self) -> ModelTier:
        return ModelTier.LOCAL

    @property
    def model(self) -> str:
        return "scripted-model"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if self._error is not None:
            raise self._error
        assert self._response is not None
        return self._response

    async def complete_structured_with_usage(
        self, request: CompletionRequest, schema: dict
    ) -> StructuredTurn:
        # The scripted structured answer rides verbatim — the usage story
        # under test is exactly the one the provider surface reported, not
        # one re-derived by the base class's parse loop.
        if self._error is not None:
            raise self._error
        assert self._structured is not None
        return self._structured

    async def healthcheck(self) -> bool:
        return True


def _request() -> CompletionRequest:
    return CompletionRequest(messages=(Message.user("say something"),))


def _router(provider: ModelProvider) -> EscalatingModelRouter:
    return EscalatingModelRouter(provider, settings=ModelSettings())


def _usage_of(provider: ModelProvider, key: str = "local:scripted") -> dict[str, int]:
    router = _router(provider)
    return router.token_usage()[key]


# -- the read-side seam on the wire contract ---------------------------------


class TestUsageReportedProperty:
    def test_the_zero_zero_default_pair_is_not_a_report(self) -> None:
        # The under-count default *together* means "the provider said
        # nothing" — an unknown, never a measured zero.
        response = CompletionResponse(text="hi", model="m")
        assert response.usage_reported is False

    @pytest.mark.parametrize(
        "prompt, completion", [(3, 0), (0, 5), (3, 5)]
    )
    def test_any_positive_count_is_a_report(self, prompt: int, completion: int) -> None:
        # A zero *beside* a positive count is the provider's own report,
        # kept verbatim — from_response's rule, read here without
        # constructing one.
        response = CompletionResponse(
            text="hi", model="m", prompt_tokens=prompt, completion_tokens=completion
        )
        assert response.usage_reported is True


# -- the aggregate side: the router's counters ------------------------------


class TestRouterUnreportedCalls:
    async def test_a_plain_call_that_reported_nothing_counts_unreported(
        self,
    ) -> None:
        # The int seam's zero pair reaches the sums as zeros (the wire
        # shape stays), but the aggregate now says the call was unreported
        # instead of presenting its zeros as data.
        provider = _ScriptedProvider(
            response=CompletionResponse(text="hi", model="m")
        )
        router = _router(provider)
        await router.complete(_request())
        usage = router.token_usage()["local:scripted"]
        assert usage["calls"] == 1
        assert usage["prompt_tokens"] == 0
        assert usage["completion_tokens"] == 0
        assert usage["unreported_calls"] == 1

    async def test_a_plain_call_that_reported_counts_is_reported(self) -> None:
        provider = _ScriptedProvider(
            response=CompletionResponse(
                text="hi", model="m", prompt_tokens=3, completion_tokens=5
            )
        )
        router = _router(provider)
        await router.complete(_request())
        usage = router.token_usage()["local:scripted"]
        assert usage["unreported_calls"] == 0
        assert usage["prompt_tokens"] == 3
        assert usage["completion_tokens"] == 5

    async def test_a_structured_call_with_no_surfaced_usage_counts_unreported(
        self,
    ) -> None:
        # The structured path's honesty rule, pinned at the aggregate: the
        # surfaced ``StructuredTurn.usage`` is ``None`` exactly when the
        # provider reported nothing across all attempts, and that call is
        # an unreported call, not a zero-token one.
        provider = _ScriptedProvider(
            structured=StructuredTurn(payload={"answer": 1}, usage=None)
        )
        router = _router(provider)
        await router.complete_structured(_request(), {"type": "object"})
        usage = router.token_usage()["local:scripted"]
        assert usage["calls"] == 1
        assert usage["unreported_calls"] == 1
        assert usage["prompt_tokens"] == 0

    async def test_a_structured_call_with_surfaced_usage_is_reported(self) -> None:
        provider = _ScriptedProvider(
            structured=StructuredTurn(
                payload={"answer": 1},
                usage=TurnUsage(prompt_tokens=4, completion_tokens=6),
            )
        )
        router = _router(provider)
        await router.complete_structured(_request(), {"type": "object"})
        usage = router.token_usage()["local:scripted"]
        assert usage["unreported_calls"] == 0
        assert usage["prompt_tokens"] == 4
        assert usage["completion_tokens"] == 6

    async def test_a_failed_call_is_a_failure_not_an_unreported_sample(
        self,
    ) -> None:
        # A call that raised never returned a response to report usage in —
        # it is counted by ``failures``, and must not also count as an
        # unreported usage sample, or the two honesty counters would say
        # one thing twice.
        from paa.models.base import ModelUnavailableError

        provider = _ScriptedProvider(
            error=ModelUnavailableError("down", provider="scripted")
        )
        router = _router(provider)
        with pytest.raises(ModelUnavailableError):
            await router.complete(_request())
        usage = router.token_usage()["local:scripted"]
        assert usage["calls"] == 1
        assert usage["failures"] == 1
        assert usage["unreported_calls"] == 0

    async def test_the_aggregate_can_say_n_calls_m_unreported(self) -> None:
        # The observability sentence INV-06 §(b)2 asks the aggregate to be
        # able to say: two calls, one of them unreported, one reported.
        provider = _ScriptedProvider(
            response=CompletionResponse(text="hi", model="m")
        )
        router = _router(provider)
        await router.complete(_request())
        provider._response = CompletionResponse(
            text="hi", model="m", prompt_tokens=2, completion_tokens=2
        )
        await router.complete(_request())
        usage = router.token_usage()["local:scripted"]
        assert usage["calls"] == 2
        assert usage["unreported_calls"] == 1
        assert usage["prompt_tokens"] == 2
        assert usage["completion_tokens"] == 2


    async def test_surfaced_usage_carries_selected_provider_and_model(self) -> None:
        provider = _ScriptedProvider(
            structured=StructuredTurn(
                payload={"answer": 1},
                usage=TurnUsage(prompt_tokens=4, completion_tokens=6),
            )
        )
        router = _router(provider)

        turn = await router.complete_structured_with_usage(
            _request(), {"type": "object"}
        )

        assert turn.usage is not None
        assert turn.usage.provider == "scripted"
        assert turn.usage.model == "scripted-model"
        assert turn.usage.escalated is False



    async def test_unreported_usage_keeps_provider_and_model_identity(self) -> None:
        provider = _ScriptedProvider(
            structured=StructuredTurn(payload={"answer": 1}, usage=None)
        )
        router = _router(provider)

        turn = await router.complete_structured_with_usage(
            _request(), {"type": "object"}
        )

        assert turn.usage is None
        assert turn.provider == "scripted"
        assert turn.model == "scripted-model"
        assert turn.escalated is False
