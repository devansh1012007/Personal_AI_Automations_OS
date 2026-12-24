"""Transport retry: transient failures are re-asked, deterministic ones are not.

One POST used to be the whole story — ``models/_http.py`` issued a single
request and *any* hiccup (429, 5xx, timeout, connection reset) surfaced as
``ModelUnavailableError``, which ends ``paa agent`` outright when escalation is
policy-blocked. The structured-output ``max_retries`` loop cannot help there:
there is no answer to repair when the transport itself failed.

These tests pin the retryable class from ADR-0021 against real request bytes:
408/429/5xx and timeout/connection errors re-ask within the budget, other 4xx
and malformed bodies fail on the first response, the ``model.http_retry`` log
line appears without a response body in it, and the redaction guarantee
survives retries unchanged. The *budget* is pinned as firmly as the class: a
timeout that consumes its attempt is still retried, the wall-clock bound
stops the loop before the attempt count does, and both legal forms of
``Retry-After`` are honoured. Providers are built with a ~0 backoff base so
the whole module runs in milliseconds.

Two details of that budget are load-bearing and are pinned *individually*,
because the two guards that enforce it cover for each other: the loop must
not sleep into a retry its budget cannot buy, and it must not spend a
request whose budget is already gone. And the failure a timeout produces is
pinned as a *timeout*, not as an unreachable endpoint — the two say different
things to whoever is reading the ledger, and ``httpx`` makes the order of
the two ``except`` clauses the difference between them.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import structlog

from paa.config import ModelSettings
from paa.models._http import _RETRY_AFTER_CAP_S, _retry_after_seconds
from paa.models.base import CompletionRequest, Message, ModelUnavailableError
from paa.models.ollama_provider import OllamaProvider
from paa.models.openai_compatible_provider import OpenAICompatibleProvider
from paa.models.registry import build_provider

from .conftest import (
    FAKE_KEY,
    RequestRecorder,
    assert_no_key_leak,
    dribbling_client,
    mock_client,
    openai_chat_response,
    stalled_client,
)

Responder = Callable[[httpx.Request], httpx.Response]

_REQUEST = CompletionRequest(messages=(Message.user("ping"),))


class CountingRecorder(RequestRecorder):
    """A :class:`RequestRecorder` that counts every request it saw.

    ``RequestRecorder`` keeps only the *last* request; transport retry is
    about how many were sent, which is the assertion this suite leans on most.
    """

    def __init__(self, responder: Responder) -> None:
        super().__init__(responder)
        self.count = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.count += 1
        return super().__call__(request)


def scripted(*steps: Responder) -> Responder:
    """A responder that follows ``steps`` in order, repeating the last one.

    Steps may raise: that is how a transport exception is simulated through a
    ``MockTransport``, and it propagates to the client exactly as a socket
    failure would — httpx does not wrap handler exceptions.
    """
    seen = 0

    def responder(request: httpx.Request) -> httpx.Response:
        nonlocal seen
        step = steps[min(seen, len(steps) - 1)]
        seen += 1
        return step(request)

    return responder


def always(response: httpx.Response) -> Responder:
    """A responder that returns ``response`` forever."""
    return lambda _req: response


def http_date_ahead(seconds: float) -> str:
    """An HTTP-date at least ``seconds`` in the future, in the wire format.

    HTTP-date has one-second resolution, so the value is rounded *up*: a
    date rounded down could already be in the past, which would turn "the
    header was honoured" into a coin flip on the sub-second.
    """
    target = datetime.now(UTC) + timedelta(seconds=seconds)
    return format_datetime(target.replace(microsecond=0) + timedelta(seconds=1), usegmt=True)


def http_date_behind(seconds: float) -> str:
    """An HTTP-date ``seconds`` in the past, in the wire format."""
    target = datetime.now(UTC) - timedelta(seconds=seconds)
    return format_datetime(target.replace(microsecond=0), usegmt=True)


def provider_for(
    recorder: CountingRecorder,
    *,
    max_transport_retries: int = 2,
    timeout: float = 10.0,
    retry_backoff_base: float = 0.0,
    retry_backoff_cap: float = 0.0,
) -> OpenAICompatibleProvider:
    """An OpenAI-shaped provider wired to ``recorder`` with retries on.

    Backoff defaults to ~0 so retry assertions do not sleep; a test that needs
    the *schedule* to matter passes a real base (see the Retry-After case,
    where a header override must beat a 5-second default).
    """
    return OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=timeout,
        max_transport_retries=max_transport_retries,
        retry_backoff_base=retry_backoff_base,
        retry_backoff_cap=retry_backoff_cap,
        client=mock_client(recorder),
    )


def retry_events(logs: list[structlog.typing.EventDict]) -> list[structlog.typing.EventDict]:
    """Only the ``model.http_retry`` entries from a captured log stream."""
    return [entry for entry in logs if entry["event"] == "model.http_retry"]


async def test_flaky_500_recovers_on_second_attempt() -> None:
    """One transient 500 costs a second request, not the run."""
    recorder = CountingRecorder(
        scripted(always(httpx.Response(500, text="flap")), lambda _r: openai_chat_response("pong"))
    )

    provider = provider_for(recorder)
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 2

    retries = retry_events(logs)
    assert len(retries) == 1
    assert retries[0]["provider"] == provider.name
    assert retries[0]["attempt"] == 1
    assert retries[0]["status_code"] == 500
    assert retries[0]["delay_s"] == 0.0
    assert "https://api.test.invalid" in retries[0]["url"]


async def test_persistent_500_exhausts_the_transport_budget() -> None:
    """The last error is today's error: same message, same ``status_code``."""
    recorder = CountingRecorder(always(httpx.Response(500, text="still down")))

    provider = provider_for(recorder, max_transport_retries=2)
    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(_REQUEST)

    assert recorder.count == 3  # max_transport_retries + 1
    assert excinfo.value.message == "model endpoint returned HTTP 500"
    assert excinfo.value.details["status_code"] == 500

    # The budget is attempts, not sleeps: two retries were logged and warned
    # about before the third failure surfaced.
    assert len(retry_events(logs)) == 2


async def test_http_400_is_never_retried() -> None:
    """400/401/403 are deterministic — replaying them is just slower."""
    recorder = CountingRecorder(always(httpx.Response(400, text="malformed request")))

    provider = provider_for(recorder)
    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(_REQUEST)

    assert recorder.count == 1
    assert excinfo.value.details["status_code"] == 400
    assert retry_events(logs) == []


async def test_429_honours_a_numeric_retry_after_header() -> None:
    """A server-specified wait overrides the backoff schedule.

    The backoff base is deliberately *worse* than the header here (5 s vs
    ``Retry-After: 0``): if the header were ignored, the logged delay would be
    5.0 and — with a 1 s timeout — the deadline check would raise instead of
    retrying, so the regression fails fast rather than sleeping.
    """
    recorder = CountingRecorder(
        scripted(
            always(httpx.Response(429, text="slow down", headers={"Retry-After": "0"})),
            lambda _r: openai_chat_response("pong"),
        )
    )

    provider = provider_for(
        recorder, timeout=1.0, retry_backoff_base=5.0, retry_backoff_cap=5.0
    )
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 2

    retries = retry_events(logs)
    assert len(retries) == 1
    assert retries[0]["status_code"] == 429
    assert retries[0]["delay_s"] == 0.0  # from Retry-After, not 2**attempt


async def test_timeout_is_retried_until_it_succeeds() -> None:
    """Two read timeouts then a good answer: the third attempt wins."""
    def boom(_req: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("simulated read timeout")

    recorder = CountingRecorder(scripted(boom, boom, lambda _r: openai_chat_response("pong")))

    provider = provider_for(recorder, max_transport_retries=2)
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 3
    retries = retry_events(logs)
    assert len(retries) == 2
    assert retries[0]["status_code"] is None  # transport failure: no HTTP status


async def test_a_timeout_that_consumes_its_attempt_is_still_retried() -> None:
    """A read timeout that burns the per-attempt budget is still retried.

    The regression this pins: the loop's deadline used to be the *per-attempt*
    timeout, so an attempt that consumed that timeout left no room for the
    retry the knob exists to buy — the call failed after a single attempt
    even though ``max_transport_retries`` said otherwise, and "timeouts" was
    advertised as retryable while being unreachable. The handler below
    deliberately overruns the per-attempt timeout, which is what a real read
    timeout does.

    The pair is ``timeout=0.4, burn=0.42``. The loop's wall-clock budget is
    ``timeout * attempts`` = 1.2 s; two burnt attempts cost 0.84 s, leaving
    ~360 ms of headroom for the third attempt and for ``time.sleep``
    overshoot on a loaded runner — the original ``timeout=0.1, burn=0.12``
    pair left only ~60 ms and flaked exactly there. ``burn > timeout`` is
    preserved: the pinned regression is an attempt that consumes its
    per-attempt budget and is *still* retried.
    """
    timeout = 0.4
    burn = 0.42
    attempts = 3  # max_transport_retries + 1

    def slow_timeout(_req: httpx.Request) -> httpx.Response:
        time.sleep(burn)
        raise httpx.ReadTimeout("simulated read timeout")

    recorder = CountingRecorder(
        scripted(slow_timeout, slow_timeout, lambda _r: openai_chat_response("pong"))
    )

    provider = provider_for(recorder, max_transport_retries=2, timeout=timeout)
    started = time.monotonic()
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    assert result.text == "pong"
    assert recorder.count == attempts  # the timeout was retried, twice
    retries = retry_events(logs)
    assert len(retries) == 2
    assert retries[0]["status_code"] is None  # transport failure: no HTTP status

    # The mock transport does not enforce httpx's timeout, so the handler's
    # overrun is real wall clock: the nominal budget is ``timeout * attempts``
    # of attempt time, and the overrun is spent on top of it.
    assert elapsed >= burn
    assert elapsed < timeout * attempts + burn * attempts


async def test_the_budget_stops_the_loop_before_the_attempt_count_does() -> None:
    """The wall-clock bound is a hard bound, not a hint.

    Every attempt here overruns the per-attempt timeout, so the attempts
    cannot all fit inside the loop's budget: the loop must stop when the
    budget runs out — not when the attempt count does — and it must surface
    the fully-shaped error rather than a bare timeout.
    """
    timeout = 0.05
    burn = 0.12
    attempts = 4  # max_transport_retries + 1
    budget = timeout * attempts

    def slow_timeout(_req: httpx.Request) -> httpx.Response:
        time.sleep(burn)
        raise httpx.ReadTimeout("simulated read timeout")

    recorder = CountingRecorder(slow_timeout)

    provider = provider_for(recorder, max_transport_retries=3, timeout=timeout)
    started = time.monotonic()
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    # Fewer requests than the knob allows, and no more wall clock than the
    # budget plus the one attempt that overran it.
    assert recorder.count < attempts
    assert elapsed < budget + burn + 0.1

    # The error is the familiar one, in full: a truncated one would leave the
    # router with nothing to log.
    assert excinfo.value.message == "request to the model endpoint timed out"
    assert excinfo.value.details["provider"] == provider.name
    assert excinfo.value.details["url"] == "https://api.test.invalid/v1/chat/completions"
    assert excinfo.value.details["timeout_seconds"] == timeout
    assert isinstance(excinfo.value.__cause__, httpx.ReadTimeout)


async def test_retry_after_http_date_is_honoured() -> None:
    """The other legal ``Retry-After`` form: an HTTP-date.

    RFC 9110 allows delta-seconds *or* an HTTP-date, and the date is the
    form a rate-limiting gateway actually sends. Honouring it costs a real
    wait, which is the point: the alternative was a legal header the runtime
    silently dropped in favour of the exponential schedule. The backoff base
    is deliberately worse than the header here, so a runtime that ignored the
    date would log a 5-second delay instead.
    """
    recorder = CountingRecorder(
        scripted(
            always(
                httpx.Response(
                    429, text="slow down", headers={"Retry-After": http_date_ahead(0.25)}
                )
            ),
            lambda _r: openai_chat_response("pong"),
        )
    )

    provider = provider_for(
        recorder, timeout=5.0, retry_backoff_base=5.0, retry_backoff_cap=5.0
    )
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 2

    retries = retry_events(logs)
    assert len(retries) == 1
    assert retries[0]["status_code"] == 429
    # The date resolved against the wall clock: positive, and no longer than
    # the rounding of the HTTP-date format allows.
    assert 0.0 < retries[0]["delay_s"] <= 1.5


async def test_retry_after_http_date_in_the_past_means_no_wait() -> None:
    """A date already past is a retry that is due: wait zero, never negative."""
    recorder = CountingRecorder(
        scripted(
            always(
                httpx.Response(
                    429, text="slow down", headers={"Retry-After": http_date_behind(30)}
                )
            ),
            lambda _r: openai_chat_response("pong"),
        )
    )

    provider = provider_for(
        recorder, timeout=5.0, retry_backoff_base=5.0, retry_backoff_cap=5.0
    )
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 2

    retries = retry_events(logs)
    assert len(retries) == 1
    assert retries[0]["delay_s"] == 0.0  # the header, not the 5-second schedule


async def test_unreadable_retry_after_falls_back_to_the_schedule() -> None:
    """A header we cannot read is not a header we sleep on."""
    recorder = CountingRecorder(
        scripted(
            always(
                httpx.Response(
                    429, text="slow down", headers={"Retry-After": "not-a-date"}
                )
            ),
            lambda _r: openai_chat_response("pong"),
        )
    )

    provider = provider_for(
        recorder, timeout=5.0, retry_backoff_base=0.2, retry_backoff_cap=5.0
    )
    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 2

    retries = retry_events(logs)
    assert len(retries) == 1
    assert retries[0]["delay_s"] == 0.2  # the schedule, not the header


def test_retry_after_is_capped_in_both_forms() -> None:
    """The header is a suggestion; this runtime's cap wins, in both forms.

    Checked against the helper directly: honouring a far-future date means
    *sleeping* for the cap, and a test that sleeps ten seconds to prove a
    clamp is a bad trade.
    """
    numeric = httpx.Response(429, headers={"Retry-After": "3600"})
    dated = httpx.Response(429, headers={"Retry-After": http_date_ahead(3600)})

    assert _retry_after_seconds(numeric) == _RETRY_AFTER_CAP_S
    assert _retry_after_seconds(dated) == _RETRY_AFTER_CAP_S


async def test_connect_error_translates_after_retries_are_exhausted() -> None:
    """Connection failures still collapse to the familiar reach-error shape."""
    def refused(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    # ``refused`` is already an always-failing responder — it raises on every
    # attempt — so it goes in directly. ``always`` takes a *response* to hand
    # back, and would hand back the function itself instead of calling it.
    recorder = CountingRecorder(refused)

    provider = provider_for(recorder, max_transport_retries=1)
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)

    assert recorder.count == 2
    assert excinfo.value.message == "could not reach the model endpoint: ConnectError"
    assert "ConnectError" in str(excinfo.value)


async def test_retry_never_leaks_a_key_from_the_response_body() -> None:
    """A 500 body echoing the key must not reach logs, the error or details."""
    recorder = CountingRecorder(
        always(httpx.Response(500, text=f"upstream rejected key {FAKE_KEY}"))
    )

    provider = provider_for(recorder, max_transport_retries=1)
    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(_REQUEST)

    assert recorder.count == 2  # it did retry, so the body *was* handled twice
    assert_no_key_leak(str(excinfo.value), excinfo.value.details, *logs)
    # The retry log line carries the status but never the body at all.
    retries = retry_events(logs)
    assert len(retries) == 1
    assert set(retries[0]) == {
        "event",
        "log_level",
        "provider",
        "attempt",
        "status_code",
        "delay_s",
        "url",
    }


async def test_non_json_body_is_not_retried() -> None:
    """A 200 with HTML is an answer, not a transport event."""
    recorder = CountingRecorder(always(httpx.Response(200, text="<html>gateway page</html>")))

    provider = provider_for(recorder)
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)

    assert recorder.count == 1
    assert excinfo.value.message == "model endpoint returned a non-JSON body"


def test_registry_threads_max_transport_retries_from_settings() -> None:
    """Settings reach the provider the same way ``max_retries`` does."""
    provider = build_provider(
        "ollama",
        settings=ModelSettings(max_transport_retries=5),
        client=mock_client(CountingRecorder(always(openai_chat_response("x")))),
    )
    assert isinstance(provider, OllamaProvider)
    assert provider.max_transport_retries == 5

    defaulted = build_provider(
        "ollama",
        client=mock_client(CountingRecorder(always(openai_chat_response("x")))),
    )
    assert isinstance(defaulted, OllamaProvider)
    assert defaulted.max_transport_retries == 2


@pytest.mark.parametrize(
    "exc_type",
    [httpx.TimeoutException, httpx.ReadTimeout, httpx.ConnectTimeout],
    ids=["timeout", "read-timeout", "connect-timeout"],
)
async def test_a_timeout_is_reported_as_a_timeout_not_a_reach_failure(
    exc_type: type[httpx.TimeoutException],
) -> None:
    """A timeout and an unreachable endpoint are different diagnoses.

    On httpx 0.28.1 ``TimeoutException`` is a subclass of ``HTTPError``, so
    the order of the two ``except`` clauses in ``models/_http.py`` decides
    which message the operator sees. With ``HTTPError`` first, a read timeout
    is reported as ``"could not reach the model endpoint: ReadTimeout"`` — the
    endpoint is blamed for being down when it merely did not answer in time,
    and the two failures stop being distinguishable in the ledger.

    The whole timeout class is asserted, not one member of it: the handler
    catches ``TimeoutException``, so a member that escaped it would be
    reported as a reach failure.
    """

    def boom(_req: httpx.Request) -> httpx.Response:
        raise exc_type("simulated timeout")

    recorder = CountingRecorder(boom)

    # One attempt: the assertion is about the message, and a single attempt
    # keeps it to that.
    provider = provider_for(recorder, max_transport_retries=0)
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)

    assert excinfo.value.message == "request to the model endpoint timed out"
    assert "could not reach the model endpoint" not in excinfo.value.message
    # The reach-failure shape carries no timeout budget; this one does.
    assert excinfo.value.details["timeout_seconds"] == 10.0
    assert isinstance(excinfo.value.__cause__, httpx.TimeoutException)


async def test_the_loop_does_not_sleep_past_its_budget() -> None:
    """The budget is a hard bound on wall clock, not a hint.

    The retry the budget cannot buy must not be *waited for*: the loop has to
    surface the failure it already has, at the moment the budget runs out,
    rather than sit in a backoff that cannot be followed by the attempt it
    was buying. The backoff here is five seconds against a budget of 0.15 s,
    so the difference between raising and sleeping is unmistakable.

    The wall clock is the discriminator, and it has to be: with the guard
    gone, the loop sleeps past its deadline and the *next* guard stops it
    with the very same error — only later. A test that only checked the
    message would see no difference at all.
    """
    timeout = 0.05
    max_transport_retries = 2  # a budget of 0.15 s
    backoff = 5.0  # a delay that would overshoot it by an order of magnitude

    def slow_timeout(_req: httpx.Request) -> httpx.Response:
        time.sleep(0.02)
        raise httpx.ReadTimeout("simulated read timeout")

    recorder = CountingRecorder(slow_timeout)
    provider = provider_for(
        recorder,
        max_transport_retries=max_transport_retries,
        timeout=timeout,
        retry_backoff_base=backoff,
        retry_backoff_cap=backoff,
    )

    started = time.monotonic()
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    assert excinfo.value.message == "request to the model endpoint timed out"
    # The overshooting backoff was never slept for.
    assert elapsed < 2.0


async def test_a_request_whose_budget_is_already_spent_is_never_sent() -> None:
    """The budget is checked before the request, not after it.

    A request that leaves no budget at all is refused before a socket is
    touched: the loop must not spend a request it has no time for. The error
    it surfaces is the timeout itself, with nothing chained behind it —
    because nothing was tried.

    This is the half of the budget that the *other* half cannot cover: the
    "no time left to retry" guard only ever fires after a failure, so a
    budget that was already spent when the loop started is this guard's
    business alone.
    """
    recorder = CountingRecorder(always(openai_chat_response("pong")))

    provider = provider_for(recorder, max_transport_retries=2, timeout=10.0)
    request = CompletionRequest(messages=(Message.user("ping"),), timeout=0.0)

    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(request)

    assert recorder.count == 0
    assert excinfo.value.message == "request to the model endpoint timed out"
    assert excinfo.value.details["timeout_seconds"] == 0.0
    assert excinfo.value.__cause__ is None


async def test_structured_body_leaves_strict_off_by_default() -> None:
    """The structured body sends ``strict: false`` by default; opt-in flips it.

    The regression this pins: ``strict`` used to be hardcoded ``True``, which
    reads the request-shaping contract backwards. OpenAI's Structured Outputs
    (and Azure, which mirrors its validation) *enforce* the strict subset —
    every property in ``required`` plus ``additionalProperties: false`` — and
    reject anything else with HTTP 400 before generating. PAA's schemas treat
    optional properties as first-class (the planner's schema leaves half its
    properties out of ``required``), so on those platforms every structured
    call failed deterministically; the validate-and-retry "safety net" never
    ran because the failure was a 400, not a malformed answer. ``json_schema``
    alone still engages grammar-constrained decoding on llama.cpp/LM
    Studio/vLLM; a deployment whose schemas meet the strict subset opts back
    in per provider with ``strict_json_schema=True``.
    """
    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}, "confidence": {"type": "number"}},
        # ``confidence`` is optional — exactly the shape strict mode refuses.
        "required": ["answer"],
    }
    request = CompletionRequest(messages=(Message.user("plan"),), json_schema=schema)

    default_recorder = CountingRecorder(lambda _r: openai_chat_response("{}"))
    provider = provider_for(default_recorder)
    await provider.complete(request)

    response_format = default_recorder.body["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["schema"] == schema
    assert response_format["json_schema"]["strict"] is False

    opt_in_recorder = CountingRecorder(lambda _r: openai_chat_response("{}"))
    opt_in = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        strict_json_schema=True,
        client=mock_client(opt_in_recorder),
    )
    await opt_in.complete(request)

    assert opt_in_recorder.body["response_format"]["json_schema"]["strict"] is True


async def test_aclose_and_lazy_creation_exclude_each_other() -> None:
    """``aclose()`` runs under the client lock, so it cannot race ``_http()``.

    Two tasks that interleave "first call creates the client" with "close it"
    used to be able to cache a *closed* client — every later call would then
    fail on a dead connection pool. Whatever the interleaving, the client the
    provider holds afterwards is either absent (closed and dropped) or open
    (created after the close), never a closed one kept for reuse.
    """
    for round_index in range(20):
        provider = OllamaProvider("test-model", base_url="http://127.0.0.1:11434")

        async def getter(p: OllamaProvider = provider) -> httpx.AsyncClient:
            return await p._http()

        async def closer(p: OllamaProvider = provider) -> None:
            await p.aclose()

        # Alternate which task is scheduled first so both orderings run:
        # create-then-close and close-then-create.
        if round_index % 2 == 0:
            await asyncio.gather(getter(), closer())
        else:
            await asyncio.gather(closer(), getter())

        cached = provider._client
        assert cached is None or not cached.is_closed


# -- issue #136: the opt-in whole-call bound ----------------------------------


def burn_then_read_timeout(burn: float) -> Responder:
    """A responder that burns ``burn`` of wall clock, then times out.

    Distinct from the stalled async handler in :mod:`tests.models.conftest`:
    this is a *transport-level* read timeout arriving before the whole-call
    bound, which is the path where the bound must let the ordinary retry
    policy do its work rather than cutting the loop short.
    """

    def step(_req: httpx.Request) -> httpx.Response:
        time.sleep(burn)
        raise httpx.ReadTimeout("simulated read timeout")

    return step


async def test_call_timeout_bounds_a_stalled_provider() -> None:
    """The opt-in bound cuts a request that never completes.

    httpx's per-attempt read timeout is a *per-chunk* budget, so a provider
    that simply never finishes is bounded by nothing without this knob — the
    request below stalls for ten seconds under a five-second httpx timeout and
    would "succeed" at the end of it (the mock transport does not enforce
    httpx's timeout; the wall clock is real). With ``call_timeout=0.2`` the
    attempt is cut at ~0.2 s and the failure is the typed whole-call timeout,
    chained to the ``TimeoutError`` ``asyncio.wait_for`` raised.
    """
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=5.0,
        max_transport_retries=2,
        retry_backoff_base=0.0,
        retry_backoff_cap=0.0,
        call_timeout=0.2,
        client=stalled_client(10.0),
    )

    started = time.monotonic()
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    assert elapsed < 2.0  # cut at ~0.2 s, not the 10 s stall
    assert excinfo.value.message == "model call exceeded the opt-in call timeout"
    assert excinfo.value.details["timeout_seconds"] == 0.2
    assert excinfo.value.details["provider"] == provider.name
    assert isinstance(excinfo.value.__cause__, TimeoutError)


async def test_call_timeout_cuts_a_dribbling_body_httpx_cannot_bound() -> None:
    """Root cause A: one byte at a time resets httpx's read timer forever.

    The response dribbles one space every 0.05 s — each received chunk resets
    the per-chunk read timeout (0.3 s), so the httpx timeout is not merely
    late, it *never fires*: without the whole-call bound the call finishes
    after the full 3 s dribble and fails as a non-JSON body. The bound cuts
    it mid-body at 0.5 s instead, as the typed whole-call timeout.
    """
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=0.3,
        max_transport_retries=0,
        call_timeout=0.5,
        client=dribbling_client(bytes_total=60, interval=0.05),
    )

    started = time.monotonic()
    with pytest.raises(ModelUnavailableError) as excinfo:
        await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    # 0.5 s bound vs the 3 s the dribble needs: the margin is for the runner.
    assert elapsed < 1.5
    assert excinfo.value.message == "model call exceeded the opt-in call timeout"
    assert excinfo.value.details["timeout_seconds"] == 0.5


async def test_call_timeout_absent_leaves_the_stall_unbounded() -> None:
    """No knob, no bound: the binding opt-in decision, pinned.

    The same 0.3 s stall under a 10 s httpx timeout completes *successfully*
    when ``call_timeout`` is unset — the operator's binding decision is that
    no default timeout exists, and this is the test that fails if one ever
    sneaks in (a default bound would cut the call before its 0.3 s answer).
    """
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=10.0,
        client=stalled_client(0.3),
    )

    started = time.monotonic()
    result = await provider.complete(_REQUEST)
    elapsed = time.monotonic() - started

    assert result.text == "late"
    assert elapsed >= 0.25  # the stall really ran; nothing cut it
    # The knob reads as unset on the default construction path.
    assert provider.call_timeout is None


async def test_call_timeout_replaces_the_legacy_deadline_when_set() -> None:
    """One deadline replaces the other; they do not stack.

    With ``timeout=0.4`` and two retries the legacy budget is ``0.4 * 3`` =
    1.2 s — a 1.1 s stall fits inside it and the unknobbed provider below
    finishes "successfully". The knotted provider over the same stall with
    ``call_timeout=1.0`` is cut at 1.0 s: the whole-call bound *replaces*
    ``timeout * (max_transport_retries + 1)``, it is not a second cap
    layered on top of the old arithmetic.
    """
    legacy = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=0.4,
        max_transport_retries=2,
        client=stalled_client(1.1),
    )
    result = await legacy.complete(_REQUEST)
    assert result.text == "late"  # 1.1 s < the 1.2 s legacy budget

    bounded = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=0.4,
        max_transport_retries=2,
        retry_backoff_base=0.0,
        retry_backoff_cap=0.0,
        call_timeout=1.0,
        client=stalled_client(1.1),
    )
    started = time.monotonic()
    with pytest.raises(ModelUnavailableError) as excinfo:
        await bounded.complete(_REQUEST)
    elapsed = time.monotonic() - started

    assert elapsed < 1.5  # cut at the 1.0 s bound, not allowed 1.2 s
    assert excinfo.value.message == "model call exceeded the opt-in call timeout"
    assert excinfo.value.details["timeout_seconds"] == 1.0


async def test_call_timeout_feedback_event() -> None:
    """The cut is announced on the established retry-feedback channel.

    ``model.http_retry`` warnings are how a transport retry reaches stderr
    (ADR-0021); the whole-call bound gets the same shape of warning at the
    moment it cuts an attempt, so a stall is observable while it is
    happening rather than only when the error finally surfaces.
    """
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=5.0,
        max_transport_retries=2,
        retry_backoff_base=0.0,
        retry_backoff_cap=0.0,
        call_timeout=0.2,
        client=stalled_client(10.0),
    )

    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError),
    ):
        await provider.complete(_REQUEST)

    cut_events = [entry for entry in logs if entry["event"] == "model.call_timeout"]
    assert len(cut_events) == 1
    assert cut_events[0]["provider"] == provider.name
    assert cut_events[0]["attempt"] == 1
    assert cut_events[0]["timeout_seconds"] == 0.2
    assert "https://api.test.invalid" in cut_events[0]["url"]
    # Nothing about a body: the cut happens before any body exists to quote.
    assert "body" not in cut_events[0]


async def test_call_timeout_keeps_retries_visible_within_the_bound() -> None:
    """The bound neither invents nor suppresses the transport retry policy.

    An httpx timeout that fires *before* the whole-call bound is still the
    retryable class it always was: the call below burns two attempts and
    succeeds on the third, inside a 1 s whole-call budget, with the usual
    ``model.http_retry`` lines on the way — the feedback the issue asked to
    see, now reachable in a scenario that used to stall silently.
    """
    recorder = CountingRecorder(
        scripted(
            burn_then_read_timeout(0.02),
            burn_then_read_timeout(0.02),
            lambda _r: openai_chat_response("pong"),
        )
    )
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=1.0,
        max_transport_retries=2,
        retry_backoff_base=0.0,
        retry_backoff_cap=0.0,
        call_timeout=1.0,
        client=mock_client(recorder),
    )

    with structlog.testing.capture_logs() as logs:
        result = await provider.complete(_REQUEST)

    assert result.text == "pong"
    assert recorder.count == 3
    retries = retry_events(logs)
    assert len(retries) == 2
    assert retries[0]["status_code"] is None  # transport failure, no status


async def test_call_timeout_cancelled_client_stays_usable() -> None:
    """A cut mid-response does not tear the shared client.

    ``wait_for`` cancels the httpx coroutine mid-flight; httpx closes the
    in-flight response and the pool discards the connection. The property
    that must hold is the one the CLI and daemon rely on — the *same*
    client keeps serving the next call. The handler below stalls exactly
    once, then answers, so the second call through the same client must
    succeed.
    """
    served = 0

    async def stall_once(_request: httpx.Request) -> httpx.Response:
        nonlocal served
        served += 1
        if served == 1:
            await asyncio.sleep(10.0)
        return openai_chat_response("second-life")

    client = httpx.AsyncClient(transport=httpx.MockTransport(stall_once))
    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=5.0,
        max_transport_retries=0,
        call_timeout=0.2,
        client=client,
    )

    with pytest.raises(ModelUnavailableError):
        await provider.complete(_REQUEST)

    result = await provider.complete(_REQUEST)
    assert result.text == "second-life"


def test_registry_threads_call_timeout_from_settings() -> None:
    """Settings reach the provider the same way ``max_transport_retries`` does."""
    provider = build_provider(
        "ollama",
        settings=ModelSettings(call_timeout_seconds=7.0),
        client=mock_client(CountingRecorder(always(openai_chat_response("x")))),
    )
    assert isinstance(provider, OllamaProvider)
    assert provider.call_timeout == 7.0

    defaulted = build_provider(
        "ollama",
        client=mock_client(CountingRecorder(always(openai_chat_response("x")))),
    )
    assert isinstance(defaulted, OllamaProvider)
    # The default is the binding decision itself: no timeout is introduced.
    assert defaulted.call_timeout is None


async def test_a_foreign_builtin_timeout_is_not_relabelled_as_the_opt_in_cut() -> None:
    """A builtin ``TimeoutError`` from the transport is not the knob's cut.

    ``wait_for`` is the only thing allowed to attach the opt-in wording to
    a failure, and it fires exactly at the deadline; a builtin
    ``TimeoutError`` raised *inside* the transport stack before that (httpx
    wraps its own timeouts in ``httpx.TimeoutException``, so a raw builtin
    one is a foreign raise — reachable through a caller-supplied client)
    is the transport timing out. Relabelling it as the opt-in cut would
    blame the knob and send the operator to ``--timeout`` for a failure
    the per-attempt request timeout governs.
    """

    def boom(_req: httpx.Request) -> httpx.Response:
        raise TimeoutError("simulated foreign timeout")

    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=5.0,
        max_transport_retries=0,
        call_timeout=10.0,
        client=mock_client(CountingRecorder(boom)),
    )

    with (
        structlog.testing.capture_logs() as logs,
        pytest.raises(ModelUnavailableError) as excinfo,
    ):
        await provider.complete(_REQUEST)

    assert excinfo.value.message == "request to the model endpoint timed out"
    # The seconds carried are the per-attempt budget the transport was given,
    # not the whole-call bound the knob would have named.
    assert excinfo.value.details["timeout_seconds"] == 5.0
    # And the knob's own feedback event never fired — nothing was cut.
    assert not [entry for entry in logs if entry["event"] == "model.call_timeout"]


async def test_a_builtin_timeout_on_the_legacy_path_is_left_untouched() -> None:
    """No knob, no relabelling: a foreign builtin ``TimeoutError`` re-raises.

    The knob-unset branch of the same clause exists to keep the legacy
    behaviour byte-identical — a transport exception the loop never
    translated before must still escape raw, never dressed up as a
    ``ModelUnavailableError`` this loop invented.
    """

    def boom(_req: httpx.Request) -> httpx.Response:
        raise TimeoutError("simulated foreign timeout")

    provider = OpenAICompatibleProvider(
        "test-model",
        base_url="https://api.test.invalid",
        api_key=FAKE_KEY,
        timeout=5.0,
        max_transport_retries=0,
        client=mock_client(CountingRecorder(boom)),
    )

    with pytest.raises(TimeoutError, match="simulated foreign timeout"):
        await provider.complete(_REQUEST)


@pytest.mark.parametrize("bad", [-1.0, 0.0, float("nan"), float("inf")])
def test_a_nonsense_call_timeout_is_refused_at_construction(bad: float) -> None:
    """The knob's invariant is enforced where the value enters the class.

    Both reachable surfaces (the settings field, the CLI flag) refuse these
    values at their own boundaries; a caller constructing a provider
    directly gets the same refusal at the source, rather than a
    deadline-in-the-past that errors every call while carrying the nonsense
    it was given in ``timeout_seconds``.
    """
    with pytest.raises(ValueError, match="call_timeout"):
        OpenAICompatibleProvider(
            "test-model",
            base_url="https://api.test.invalid",
            api_key=FAKE_KEY,
            call_timeout=bad,
        )
