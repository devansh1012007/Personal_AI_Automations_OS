"""OpenAI-compatible ``/v1/chat/completions`` provider.

One class covers a surprising amount of ground, because ``/v1/chat/completions``
became the de facto local-inference interface: LM Studio, ``llama-server`` from
llama.cpp, text-generation-webui, LiteLLM and other gateways, and vLLM itself
if the user ever runs this on Linux with a supported GPU (ADR-0007 explains why
that is not the target machine, not that it is forbidden).

That last case matters for the RFC's intent. The spec's inference stack is not
unreachable forever — point ``base_url`` at a vLLM server and this provider
speaks to it unmodified, at whichever tier the caller declares. The tier is a
constructor argument rather than a constant for exactly this reason: the same
protocol serves a 3B model on loopback and a hosted frontier gateway, and only
the deployer knows which one is behind the URL. Getting that wrong would make
the router's privacy accounting wrong, so it is not guessed at.
"""

from __future__ import annotations

import math
import time
from typing import Any

import httpx
import structlog

from paa.models._http import HttpModelProvider
from paa.models.adapter_blocks import validate_request_blocks
from paa.models.base import (
    CompletionRequest,
    CompletionResponse,
    ModelTier,
    ModelUnavailableError,
)

__all__ = ["OpenAICompatibleProvider"]

log = structlog.get_logger(__name__)


class OpenAICompatibleProvider(HttpModelProvider):
    """Chat completions from any OpenAI-shaped endpoint."""

    #: §9.3 block declaration — what this adapter's request/response
    #: code can genuinely serialise today. Text alone is the honest v1
    #: declaration; growing this set without the conversion code is a
    #: capability claim the shared layer refuses on the adapter's behalf.
    ACCEPTS_INPUT_BLOCKS: frozenset[str] = frozenset({"text"})
    PRODUCES_OUTPUT_BLOCKS: frozenset[str] = frozenset({"text"})

    def __init__(
        self,
        model: str,
        *,
        base_url: str,
        api_key: str | None = None,
        tier: ModelTier = ModelTier.LOCAL,
        name: str = "openai_compatible",
        timeout: float = 120.0,
        max_retries: int = 2,
        max_transport_retries: int = 2,
        retry_backoff_base: float = 0.5,
        retry_backoff_cap: float = 5.0,
        call_timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
        schema_name: str = "structured_output",
        chat_path: str = "/v1/chat/completions",
        models_path: str = "/v1/models",
        auth_header: str = "authorization",
        auth_scheme: str = "Bearer",
        extra_query: str | None = None,
        strict_json_schema: bool = False,
        no_models_listing: bool = False,
    ) -> None:
        """Construct a provider for any OpenAI-shaped endpoint.

        The five path/auth knobs exist because "OpenAI-compatible" is a family,
        not a single wire format (see :mod:`paa.models.registry`). Azure OpenAI
        keys off ``api-key`` rather than ``Authorization: Bearer`` and pins the
        deployment in the path plus an ``api-version`` query string; Perplexity
        serves ``/chat/completions`` with no ``/v1`` prefix. Encoding those as
        constructor arguments — all defaulting to the canonical OpenAI shape —
        keeps one class covering the whole family instead of a subclass per
        vendor quirk, and leaves the default behaviour byte-identical.

        ``max_transport_retries`` retries transient failures only; see
        :class:`paa.models._http.HttpModelProvider` (SPEC DEVIATION
        (docs/adr/0021)). ``call_timeout`` is the opt-in whole-call
        wall-clock bound (issue #136) — ``None`` keeps the legacy budget.
        ``retry_backoff_base`` and ``retry_backoff_cap``
        are the timing constants behind that retry — the first wait and the
        ceiling the exponential schedule grows into. They are constructor
        arguments rather than settings because they are not operational
        choices, and tests set them to ~0 so retry coverage runs instantly
        instead of sleeping half a second per attempt.

        ``strict_json_schema`` controls whether ``response_format`` carries
        ``strict: true``. The default is deliberately off: OpenAI's Structured
        Outputs (and Azure, which mirrors its validation) *enforce* the strict
        subset — every property in ``required`` plus
        ``additionalProperties: false`` — and reject a non-conforming request
        with HTTP 400 before generating, while PAA's schemas treat optional
        properties as first-class (the planner's schema, for one, leaves half
        its properties out of ``required``). ``json_schema`` alone still
        engages grammar-constrained decoding on llama.cpp/LM Studio/vLLM, and
        the validate-and-retry loop in
        :meth:`paa.models.base.ModelProvider.complete_structured` remains the
        safety net either way; a deployment whose schemas meet the strict
        subset opts back in per provider. No registry row passes it, so the
        default path is never strict.

        ``no_models_listing`` marks platforms that expose no ``/models``
        listing (Perplexity): the healthcheck then reads a 405 from the GET on
        the POST-only chat path as "reachable" rather than "down".
        """
        super().__init__(
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_transport_retries=max_transport_retries,
            retry_backoff_base=retry_backoff_base,
            retry_backoff_cap=retry_backoff_cap,
            call_timeout=call_timeout,
            client=client,
        )
        self._model = model
        self._api_key = api_key
        self._tier = tier
        self._name = name
        self._schema_name = schema_name
        self._chat_path = chat_path
        self._models_path = models_path
        self._auth_header = auth_header
        self._auth_scheme = auth_scheme
        self._extra_query = extra_query
        self._strict_json_schema = strict_json_schema
        self._no_models_listing = no_models_listing

    @property
    def name(self) -> str:
        return self._name

    @property
    def tier(self) -> ModelTier:
        return self._tier

    @property
    def model(self) -> str:
        return self._model

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # §9.2/§9.4(3): refuse undeclared block types before any
        # credential release or network I/O.
        validate_request_blocks(request, self)
        started = time.perf_counter()
        payload = await self._post_json(
            self._with_query(self._chat_path),
            self._build_body(request),
            headers=self._headers(),
            request_timeout=request.timeout,
            secrets=(self._api_key,),
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelUnavailableError(
                "response contained no choices",
                provider=self.name,
                model=self._model,
                keys=sorted(payload.keys()),
            )

        choice = choices[0] if isinstance(choices[0], dict) else {}
        # Bind before narrowing. ``choice.get("message")`` called twice is two
        # separate expressions, and a type checker can only narrow the one it
        # inspected — so the value that reaches the ``CompletionResponse`` has
        # to be the one that was checked.
        raw_message = choice.get("message")
        message: dict[str, Any] = raw_message if isinstance(raw_message, dict) else {}
        raw_usage = payload.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}

        return CompletionResponse(
            text=str(message.get("content") or ""),
            model=str(payload.get("model") or self._model),
            prompt_tokens=_as_count(usage.get("prompt_tokens")),
            completion_tokens=_as_count(usage.get("completion_tokens")),
            finish_reason=_as_optional_str(choice.get("finish_reason")),
            latency_ms=latency_ms,
            provider=self.name,
        )

    def _with_query(self, path: str) -> str:
        """Append the fixed query string (Azure's ``api-version``) if any.

        Kept off the base URL so the query never lands in the connection pool
        key and is stripped from any logged URL by ``_safe_url``.
        """
        return f"{path}?{self._extra_query}" if self._extra_query else path

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self._api_key:
            # Azure passes a bare key under ``api-key``; everyone else uses
            # ``Authorization: Bearer <key>``. An empty scheme means "send the
            # key verbatim", which is what the header value collapses to here.
            headers[self._auth_header] = (
                f"{self._auth_scheme} {self._api_key}" if self._auth_scheme else self._api_key
            )
        return headers

    def _build_body(self, request: CompletionRequest) -> dict[str, Any]:
        """Translate a neutral request into the chat-completions body.

        System turns stay in ``messages`` with ``role: "system"`` — the opposite
        of Anthropic, and the reason both translations live in their own
        provider rather than in a shared helper that would need a flag.
        """
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "stream": False,
        }
        if request.stop:
            body["stop"] = list(request.stop)
        if request.json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": self._schema_name,
                    "schema": request.json_schema,
                    # ``strict`` defaults off (see ``strict_json_schema`` in
                    # ``__init__``): servers that *enforce* it — OpenAI, Azure
                    # — reject a request whose schema has optional properties
                    # with HTTP 400 before generating, which would turn every
                    # structured call into a deterministic 400. Servers that
                    # do not know the key ignore it, and the generic
                    # validate-and-retry loop in
                    # ModelProvider.complete_structured is still the safety
                    # net for malformed *answers* either way.
                    "strict": self._strict_json_schema,
                },
            }
        return body

    async def healthcheck(self) -> bool:
        """Probe ``/v1/models``. Never raises.

        A 401 counts as healthy-but-unauthorised only in the sense that the
        server answered; it is reported as ``False`` because a provider that
        will reject every generation is not usable, and the router needs the
        actionable answer rather than the technically-accurate one.

        A 405 is an affirmative signal for a platform that exposes no
        ``/models`` listing and pins ``models_path`` to its POST-only chat
        path (Perplexity): the endpoint exists and the server routes it — only
        the method is "wrong" — so with ``no_models_listing`` set, 405 reports
        healthy. Without the flag a 405 stays ``False``.
        """
        try:
            client = await self._http()
            response = await client.get(
                f"{self.base_url}{self._with_query(self._models_path)}",
                headers=self._headers(),
                timeout=5.0,
            )
        except Exception as exc:
            log.debug(
                "openai_compatible.healthcheck_failed",
                error=str(exc),
                base_url=self.base_url,
                provider=self.name,
            )
            return False
        return response.status_code == 200 or (
            self._no_models_listing and response.status_code == 405
        )


def _as_count(value: Any) -> int:
    """Coerce a reported token count, treating anything odd as "not reported".

    Never estimates. Same contract as
    :func:`paa.models.ollama_provider._as_count` — kept a duplicate rather
    than shared so each provider stays import-light — including the
    finiteness guard: bare ``NaN``/``±Infinity`` are accepted by Python's
    ``json.loads`` and crash ``int()`` (``ValueError``/``OverflowError``), so
    they become 0 too. The guard is float-scoped deliberately:
    ``math.isfinite`` on an astronomically large *int* raises
    ``OverflowError`` itself, and huge ints coerce fine.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    return max(0, int(value))


def _as_optional_str(value: Any) -> str | None:
    return str(value) if isinstance(value, str) and value else None
