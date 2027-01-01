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

**Secret discipline.** The API key is resolved at call time — environment
first, then ``./.env`` in the current working directory via
:func:`~paa.config.resolved_env_or_dotenv` — and never stored on the instance
beyond the variable *names* (an explicit ``api_key`` *value* passed to the
constructor wins over the names, and is the one exception). A provider whose
row names credential variables and resolves none refuses the call before any
network I/O, naming the variable and the file — the same discipline
:class:`~paa.models.anthropic_provider.AnthropicProvider` and
:class:`~paa.models.gemini_provider.GeminiProvider` already apply: the worst
failure mode this layer knows is an unauthenticated request the endpoint
answers with its own 401, which reads as "your key is wrong" when the key was
never read at all (issue #144, and ADR-0020's warning verbatim).
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import structlog

from paa.config import resolved_env_or_dotenv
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
        api_key_env: str | tuple[str, ...] = (),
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

        ``api_key`` is an explicit credential *value*; ``api_key_env`` names the
        environment variables the key is resolved from at call time — tried in
        order, environment first, then ``./.env`` in the current working
        directory — the two hops :func:`paa.config.resolved_env_or_dotenv`
        implements and :meth:`ProviderSpec.resolved_api_key
        <paa.models.registry.ProviderSpec.resolved_api_key>` mirrors on the
        spec. The value wins when both are given. The names are also the
        *requirement*:
        a provider constructed with names that resolve to nothing refuses the
        call rather than sending it unauthenticated (issue #144) — a remote 401
        names neither the variable nor the file it should have come from. Rows
        with neither are the keyless localhost family, which sends no auth
        header at all.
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
        self._api_key_value = api_key
        self._api_key_envs = (api_key_env,) if isinstance(api_key_env, str) else tuple(api_key_env)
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

    @property
    def api_key_envs(self) -> tuple[str, ...]:
        """The *names* of the candidate environment variables. Never a value."""
        return self._api_key_envs

    def _resolved_api_key(self) -> str | None:
        """The credential this call would use, or ``None``. Never raises.

        An explicit ``api_key`` value wins over the names — the value is the
        caller's own resolution, the names are only a lookup recipe — and the
        lookup is re-run per call rather than snapshotted in the constructor,
        so a key exported (or a ``.env`` written) after startup is seen
        without rebuilding the provider. The healthcheck is the caller that
        needs the never-raising shape: a probe must answer, never raise.
        """
        if self._api_key_value is not None:
            return self._api_key_value
        for name in self._api_key_envs:
            # The shared two-hop lookup — environment first, then the CWD
            # ``.env`` — lives in paa.config (every provider already imports
            # it), so the recipe cannot drift between the spec-level view and
            # this one; the old comment here justified a private copy with a
            # registry import cycle that paa.config never had.
            if key := resolved_env_or_dotenv(name):
                return key
        return None

    def _api_key(self) -> str | None:
        """The credential for a generation call, refusing a keyless request.

        A row that names credential variables and resolves none must not send
        the request: unauthenticated, the endpoint answers with its own 401
        (OpenRouter's ``No cookie auth credentials found``, issue #144's exact
        body) — an error naming neither the missing variable nor the ``.env``
        file it should have come from. The refusal belongs at this boundary,
        the request, rather than at construction: building a provider stays
        I/O-free (healthcheck probes build keyless on purpose), and the
        re-resolution keeps a late-appearing key working. Mirrors
        ``AnthropicProvider._api_key`` / ``GeminiProvider._api_key``.
        """
        key = self._resolved_api_key()
        if key is not None or not self._api_key_envs:
            return key
        names = self._api_key_envs
        if len(names) == 1:
            # Anthropic's detail shape: one variable, one scalar name.
            credential_detail: dict[str, Any] = {"api_key_env": names[0]}
        else:
            # Gemini's detail shape: every candidate listed, never a value.
            credential_detail = {"api_key_envs": list(names)}
        raise ModelUnavailableError(
            f"no API key is configured for the {self.name} provider "
            f"({_unset_names_clause(names)}; set it in the environment or in "
            "./.env in the current working directory; the environment is "
            "checked first)",
            provider=self.name,
            **credential_detail,
        )

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # §9.2/§9.4(3): refuse undeclared block types before any
        # credential release or network I/O.
        validate_request_blocks(request, self)
        # Same ordering rule, second half: resolve (or refuse) the credential
        # before any network I/O — the missing-key case must never reach the
        # wire to come back as an unexplained 401.
        api_key = self._api_key()
        started = time.perf_counter()
        payload = await self._post_json(
            self._with_query(self._chat_path),
            self._build_body(request),
            headers=self._headers(api_key),
            request_timeout=request.timeout,
            secrets=(api_key,),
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

    async def stream(self, request: CompletionRequest) -> AsyncIterator[str]:
        """Yield the reply's text as the server produces it, one SSE delta at a time.

        The same body :meth:`complete` sends, with ``"stream": true``: the
        endpoint answers ``text/event-stream`` and this generator parses the
        ``data:`` frames, yielding each choice's ``delta.content`` as it
        arrives. The neutral contract holds — the concatenation of the yielded
        chunks equals the completion text — and the same rules as
        :meth:`complete` apply on the way in: blocks are validated and the
        credential is resolved (or refused) before any network I/O.

        Two honest boundaries, both stated by the base contract:

        * **Usage is not carried.** An SSE body's usage frame (when the server
          sends one) is not text, and the contract's yield type is ``str`` — a
          caller that needs the provider's own token counts uses
          :meth:`complete`, which parses them unchanged. The chat seam's
          streaming path does exactly that trade, and says so.
        * **Malformed frames are skipped, not fatal.** A gateway may interleave
          keep-alives or a frame this parser does not recognise; a stream that
          dies on the first surprise would have already shown the caller half a
          reply with no way to un-show it. A frame that is not a JSON object or
          carries no text delta simply produces no chunk.

        Transport failures collapse to :class:`ModelUnavailableError` exactly
        as in :meth:`complete` — same error shape, same redaction — via
        :meth:`~paa.models._http.HttpModelProvider._stream_lines`, which also
        owns the no-retry rule: once deltas are flowing, a second attempt
        would duplicate output the caller has already seen.
        """
        # §9.2/§9.4(3), same ordering as complete(): refuse undeclared block
        # types, then resolve (or refuse) the credential, before any I/O.
        validate_request_blocks(request, self)
        api_key = self._api_key()
        body = self._build_body(request)
        # The non-streaming pin stays in _build_body (complete()'s response
        # shape depends on it); the streaming override flips exactly this one
        # key. stream_options is deliberately not sent: it is an OpenAI-side
        # extension several compatible gateways reject, and the usage frame it
        # requests could not cross the ``str`` contract anyway.
        body["stream"] = True
        async for line in self._stream_lines(
            self._with_query(self._chat_path),
            body,
            headers=self._headers(api_key),
            request_timeout=request.timeout,
            secrets=(api_key,),
        ):
            if not line.startswith("data:"):
                continue
            payload = line[len("data:") :].strip()
            if not payload or payload == "[DONE]":
                if payload == "[DONE]":
                    break
                continue
            try:
                frame = json.loads(payload)
            except ValueError:
                continue
            if not isinstance(frame, dict):
                continue
            choices = frame.get("choices")
            if not isinstance(choices, list) or not choices:
                continue
            choice = choices[0] if isinstance(choices[0], dict) else {}
            delta = choice.get("delta")
            if not isinstance(delta, dict):
                continue
            content = delta.get("content")
            if isinstance(content, str) and content:
                yield content

    def _with_query(self, path: str) -> str:
        """Append the fixed query string (Azure's ``api-version``) if any.

        Kept off the base URL so the query never lands in the connection pool
        key and is stripped from any logged URL by ``_safe_url``.
        """
        return f"{path}?{self._extra_query}" if self._extra_query else path

    def _headers(self, api_key: str | None) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if api_key:
            # Azure passes a bare key under ``api-key``; everyone else uses
            # ``Authorization: Bearer <key>``. An empty scheme means "send the
            # key verbatim", which is what the header value collapses to here.
            headers[self._auth_header] = (
                f"{self._auth_scheme} {api_key}" if self._auth_scheme else api_key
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
            # Non-streaming for :meth:`complete` — its parser reads one JSON
            # object. :meth:`stream` flips this key after building; it is the
            # one caller whose response shape is the SSE stream itself.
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

        The credential, when the row names one, is resolved the same lenient
        way — a missing key leaves the probe unauthenticated, and the 401 it
        provokes is exactly the ``False`` the router needs. The named refusal
        belongs to generation calls (:meth:`_api_key`), never to a probe that
        must not raise; ``paa doctor`` reports unset key envs its own way.
        """
        try:
            client = await self._http()
            response = await client.get(
                f"{self.base_url}{self._with_query(self._models_path)}",
                headers=self._headers(self._resolved_api_key()),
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

    async def list_models(self) -> list[str]:
        """Return sorted unique model IDs from ``models_path``. Never raises.

        Parses OpenAI-style ``{"data": [{"id": "..."}]}`` and ``{"models": [...]}``
        payloads. Returns ``[]`` when ``no_models_listing`` is set, when the
        server responds with a non-200 status, or on any network/decode error.
        """
        if self._no_models_listing:
            return []
        try:
            client = await self._http()
            response = await client.get(
                f"{self.base_url}{self._with_query(self._models_path)}",
                headers=self._headers(self._resolved_api_key()),
                timeout=5.0,
            )
            if response.status_code != 200:
                log.debug(
                    "openai_compatible.list_models_http_error",
                    status_code=response.status_code,
                    base_url=self.base_url,
                    provider=self.name,
                )
                return []
            payload = response.json()
        except Exception as exc:
            log.debug(
                "openai_compatible.list_models_failed",
                error=str(exc),
                base_url=self.base_url,
                provider=self.name,
            )
            return []
        if not isinstance(payload, dict):
            return []
        raw_items = payload.get("data")
        if not isinstance(raw_items, list):
            raw_items = payload.get("models")
        if not isinstance(raw_items, list):
            return []
        ids: set[str] = set()
        for item in raw_items:
            if isinstance(item, dict):
                model_id = item.get("id") or item.get("name")
                if isinstance(model_id, str) and model_id.strip():
                    ids.add(model_id.strip())
            elif isinstance(item, str) and item.strip():
                ids.add(item.strip())
        return sorted(ids)


def _unset_names_clause(names: tuple[str, ...]) -> str:
    """The "which variables are unset" clause of the refusal message.

    Grammar per cardinality: one variable states it plainly, two get the
    neither/nor pair (Azure's two spellings), three or more (none exist yet)
    get the "none of" list — so the clause reads correctly whichever shape a
    future row takes. Gemini's refusal names its candidates with the same
    grammar; that twin lives in its own module rather than being imported
    from here, the way ``_as_count`` is deliberately duplicated between
    providers — a provider must not import another provider.
    """
    if len(names) == 1:
        return f"{names[0]} is not set"
    if len(names) == 2:
        return f"neither {names[0]} nor {names[1]} is set"
    head = ", ".join(names[:-1])
    return f"none of {head} or {names[-1]} is set"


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
