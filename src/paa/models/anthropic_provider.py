"""Anthropic Messages API provider — the frontier tier.

Per ADR-0015 this is the only component in the runtime that sends reasoning
material off the machine, and only when
:class:`~paa.models.router.EscalatingModelRouter` decides a task has earned it.
Memory, ledger, workspaces and telemetry never leave.

Two implementation decisions worth stating.

**No SDK.** The ``anthropic`` package is not a dependency. This provider calls
the HTTP API directly through httpx, which is already a core dependency. The
surface used here is four headers and one JSON body; adding a package (and its
transitive tree) to a runtime budgeted for ~3.5 GB of RAM to avoid writing that
down is a bad trade.

**Secret discipline.** The API key is read from the environment (or the CWD
``.env``, via :func:`~paa.config.resolved_env_or_dotenv`) at call time, is
never stored on the instance beyond the variable *name*, never appears in a
log line, and is passed through :func:`~paa.models.base.redact` before any
response body can reach an exception. :meth:`healthcheck` returns ``False``
when no key is configured rather than raising, so a machine with no credential
degrades to local-only operation instead of crashing at startup.
"""

from __future__ import annotations

import json
import time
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
    StructuredOutputError,
    StructuredTurn,
    TurnUsage,
    refuse_malformed_schema,
    validate_against_schema,
)

__all__ = ["ANTHROPIC_VERSION", "AnthropicProvider"]

log = structlog.get_logger(__name__)

DEFAULT_BASE_URL = "https://api.anthropic.com"

#: Pinned deliberately. The Messages API is versioned by this header, and
#: letting it float would mean a server-side release could change response
#: shapes under a runtime that replays historical traces.
ANTHROPIC_VERSION = "2023-06-01"

#: Name of the synthetic tool used to force schema conformance. Arbitrary, but
#: stable — it appears in the response and is matched on.
_STRUCTURED_TOOL = "emit_result"


class AnthropicProvider(HttpModelProvider):
    """Claude via ``POST /v1/messages``."""

    #: §9.3 block declaration — what this adapter's request/response
    #: code can genuinely serialise today. Text alone is the honest v1
    #: declaration; growing this set without the conversion code is a
    #: capability claim the shared layer refuses on the adapter's behalf.
    ACCEPTS_INPUT_BLOCKS: frozenset[str] = frozenset({"text"})
    PRODUCES_OUTPUT_BLOCKS: frozenset[str] = frozenset({"text"})

    def __init__(
        self,
        model: str = "claude-sonnet-5",
        *,
        api_key_env: str = "ANTHROPIC_API_KEY",
        base_url: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        max_transport_retries: int = 2,
        retry_backoff_base: float = 0.5,
        retry_backoff_cap: float = 5.0,
        call_timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Construct the provider.

        ``max_transport_retries`` is how many times a transient failure
        (timeout, connection error, HTTP 408/429/5xx) is re-attempted before
        the API is declared unavailable, and ``retry_backoff_base`` /
        ``retry_backoff_cap`` are the timing constants behind it (SPEC
        DEVIATION (docs/adr/0021)). ``call_timeout`` is the opt-in
        whole-call wall-clock bound (issue #136) — ``None`` keeps the legacy
        budget. The backoff pair is a constructor
        argument rather than a setting because it is not an operational
        choice, and tests set it to ~0 so retry coverage runs instantly
        instead of sleeping half a second per attempt.
        """
        super().__init__(
            base_url=base_url or DEFAULT_BASE_URL,
            timeout=timeout,
            max_retries=max_retries,
            max_transport_retries=max_transport_retries,
            retry_backoff_base=retry_backoff_base,
            retry_backoff_cap=retry_backoff_cap,
            call_timeout=call_timeout,
            client=client,
        )
        self._model = model
        self._api_key_env = api_key_env

    @property
    def name(self) -> str:
        return "anthropic"

    @property
    def tier(self) -> ModelTier:
        return ModelTier.FRONTIER

    @property
    def model(self) -> str:
        return self._model

    @property
    def api_key_env(self) -> str:
        """The *name* of the environment variable. Never its value."""
        return self._api_key_env

    @property
    def has_credentials(self) -> bool:
        return bool(resolved_env_or_dotenv(self._api_key_env))

    def _api_key(self) -> str:
        # The shared two-hop lookup — environment first, then the CWD ``.env``
        # (:func:`paa.config.resolved_env_or_dotenv`). Without the second
        # lookup a credential placed in ``.env`` is read by config and
        # silently ignored here, surfacing as a configuration error
        # mid-escalation.
        key = resolved_env_or_dotenv(self._api_key_env)
        if not key:
            raise ModelUnavailableError(
                # ``self.name``, not a hardcoded role: this provider is built
                # for local/``chat`` rows too, and the openai family reads
                # the same way — the operator should learn *which* provider
                # is keyless, not which slot it happened to fill.
                f"no API key is configured for the {self.name} provider "
                f"({self._api_key_env} is not set; set it in the environment "
                "or in ./.env in the current working directory; the "
                "environment is checked first)",
                provider=self.name,
                # The variable *name* is safe and is the actionable part of the
                # message; the value is what must never appear.
                api_key_env=self._api_key_env,
            )
        return key

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

    # -- text ---------------------------------------------------------------

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # §9.2/§9.4(3): refuse undeclared block types before any
        # credential release or network I/O.
        validate_request_blocks(request, self)
        api_key = self._api_key()
        body = self._build_body(request)
        if request.json_schema is not None:
            # A schema on a plain complete() still deserves the reliable path.
            self._attach_tool(body, request.json_schema)

        payload = await self._send(body, api_key, request.timeout)
        response = self._to_response(payload, latency_ms=payload.pop("_latency_ms", 0.0))
        if request.json_schema is not None and not response.text:
            # ``tool_choice`` pins the answer to the ``emit_result`` tool, so
            # the model answers with a ``tool_use`` block and no text — and
            # ``_to_response`` reads text blocks only. The documented contract
            # of ``CompletionRequest.json_schema`` is that the constrained
            # answer IS the completion text (every sibling provider returns
            # the JSON as message content), so the tool's input is serialised
            # into ``text`` rather than received and thrown away. The
            # ``not response.text`` guard is only a safety net — with
            # ``tool_choice`` pinned Anthropic sends no text — so genuine
            # text is never overwritten by the serialised tool input.
            tool_input = _extract_tool_input(payload)
            if tool_input is not None:
                return response.model_copy(update={"text": json.dumps(tool_input)})
        return response

    # -- structured ---------------------------------------------------------

    async def complete_structured(
        self, request: CompletionRequest, schema: dict[str, Any]
    ) -> dict[str, Any]:
        """Force schema conformance with a tool call; the payload-only contract.

        Delegates to :meth:`complete_structured_with_usage` — one
        implementation of the tool path serves both contracts, so the two
        cannot drift. See that method for the full statement of the
        behaviour; everything below holds identically on this path.
        """
        turn = await self.complete_structured_with_usage(request, schema)
        return turn.payload

    async def complete_structured_with_usage(
        self, request: CompletionRequest, schema: dict[str, Any]
    ) -> StructuredTurn:
        """Force schema conformance with a tool call, carrying the usage.

        Overrides the generic parse-and-retry loop in
        :class:`~paa.models.base.ModelProvider` because the tool path is
        categorically more reliable than prompting: declaring the schema as a
        tool's ``input_schema`` and pinning ``tool_choice`` to that tool makes
        the model emit a structured ``tool_use`` block, so there is no prose to
        strip, no markdown fence to unwrap, and no free-text JSON to repair.

        The result is still validated. A tool call is strongly typed at the
        block level but the model can still omit an optional-looking required
        field, and an unchecked assumption here would surface as a ``KeyError``
        in whichever agent consumed the dict.

        **The schema is refused before the request leaves the machine**, by the
        same rule the base class applies
        (:func:`paa.models.base.refuse_malformed_schema`). An override that
        skipped the pre-flight would send a schema whose constraint cannot be
        read as the tool's ``input_schema`` and ask a frontier model to
        satisfy it — the broken contract would leave the machine, and the
        escalation record would say reasoning material went out for a request
        that could never have been answered. So the rule is applied here, from
        the one implementation, rather than re-implemented.

        The Messages API reports usage on every reply (``usage.input_tokens``
        / ``usage.output_tokens``); each attempt's numbers are read into a
        :class:`~paa.models.base.TurnUsage` and merged cumulatively onto the
        returned :class:`~paa.models.base.StructuredTurn` — the burned
        attempts are spend the caller paid for, exactly as the base class's
        own loop accounts for its repair attempts.
        """
        # §9.2/§9.4(3): the structured path is the one override that
        # skips complete(), so it validates blocks itself, before
        # ``_api_key()`` and before any HTTP send (W6r2 P1).
        validate_request_blocks(request, self)
        refuse_malformed_schema(schema, provider=self.name)

        api_key = self._api_key()
        body = self._build_body(request.with_schema(None))
        self._attach_tool(body, schema)

        errors: list[str] = []
        raw = ""
        cumulative = TurnUsage()
        for attempt in range(self.max_retries + 1):
            payload = await self._send(body, api_key, request.timeout)
            payload.pop("_latency_ms", None)
            # The reply's own usage block, read before anything else: the
            # counts ride every response — error-shaped ones included — and
            # the burned attempts are spend the caller paid for.
            raw_usage = payload.get("usage")
            usage_dict: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
            cumulative = cumulative.merge(
                TurnUsage(
                    prompt_tokens=_as_count(usage_dict.get("input_tokens")),
                    completion_tokens=_as_count(usage_dict.get("output_tokens")),
                )
            )
            result = _extract_tool_input(payload)

            if result is None:
                raw = _extract_text(payload)
                errors = ["provider returned no tool_use block"]
                log.debug("anthropic.no_tool_use", attempt=attempt, model=self._model)
                continue

            errors = validate_against_schema(result, schema)
            if not errors:
                return StructuredTurn(
                    payload=result,
                    usage=cumulative if cumulative.reported else None,
                    attempts=attempt + 1,
                )
            raw = str(result)[:400]
            log.debug("anthropic.tool_input_invalid", attempt=attempt, error_count=len(errors))

        raise StructuredOutputError(
            "anthropic tool call did not conform to the schema",
            provider=self.name,
            schema_errors=errors,
            attempts=self.max_retries + 1,
            raw_excerpt=raw,
            model=self._model,
        )

    # -- wire ---------------------------------------------------------------

    def _build_body(self, request: CompletionRequest) -> dict[str, Any]:
        """Translate a neutral request into the Messages API body.

        ``system`` is a **top-level parameter**, not a message with
        ``role: "system"``. The API rejects that role outright, so
        :attr:`~paa.models.base.CompletionRequest.system_prompt` lifts the
        system turns out and the remaining conversation is sent as ``messages``.
        This is the single most common thing to get wrong when porting a prompt
        from an OpenAI-shaped API.
        """
        body: dict[str, Any] = {
            "model": self._model,
            "max_tokens": request.max_tokens,
            "messages": [
                {"role": m.role, "content": m.content} for m in request.conversation
            ],
        }
        if (system := request.system_prompt) is not None:
            body["system"] = system
        if request.temperature is not None:
            body["temperature"] = request.temperature
        if request.stop:
            body["stop_sequences"] = list(request.stop)
        return body

    @staticmethod
    def _attach_tool(body: dict[str, Any], schema: dict[str, Any]) -> None:
        """Pin the response to a single tool whose input *is* the schema."""
        body["tools"] = [
            {
                "name": _STRUCTURED_TOOL,
                "description": "Return the result as structured data.",
                "input_schema": schema,
            }
        ]
        body["tool_choice"] = {"type": "tool", "name": _STRUCTURED_TOOL}

    async def _send(
        self, body: dict[str, Any], api_key: str, request_timeout: float | None
    ) -> dict[str, Any]:
        started = time.perf_counter()
        payload = await self._post_json(
            "/v1/messages",
            body,
            headers=self._headers(api_key),
            request_timeout=request_timeout,
            # Belt and braces: _post_json already runs generic patterns over any
            # echoed body, and this pins the literal key we are holding.
            secrets=(api_key,),
        )
        payload["_latency_ms"] = (time.perf_counter() - started) * 1000.0
        return payload

    def _to_response(self, payload: dict[str, Any], *, latency_ms: float) -> CompletionResponse:
        # Bind before narrowing: ``payload.get("usage")`` called twice is two
        # separate expressions, and a type checker narrows only the one it
        # inspected, so the value that reaches the token counts has to be the
        # one that was checked.
        raw_usage = payload.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        return CompletionResponse(
            text=_extract_text(payload),
            model=str(payload.get("model") or self._model),
            prompt_tokens=_as_count(usage.get("input_tokens")),
            completion_tokens=_as_count(usage.get("output_tokens")),
            finish_reason=_as_optional_str(payload.get("stop_reason")),
            latency_ms=latency_ms,
            provider=self.name,
        )

    async def healthcheck(self) -> bool:
        """Whether escalation is *possible*. Never raises, never logs the key.

        Deliberately credential-presence only — no network call is made. A
        healthcheck that burned a real request would cost money on every startup
        and every ``paa doctor``, and would fail on a rate limit in a way that
        looks identical to a missing key. Reachability failures surface at the
        first genuine escalation, where they are attributable to a task.
        """
        return self.has_credentials


# ---------------------------------------------------------------------------
# Response shape helpers
#
# Anthropic returns `content` as a *list of typed blocks*, not a string. Text
# and tool calls arrive as different block types in the same array.
# ---------------------------------------------------------------------------


def _blocks(payload: dict[str, Any]) -> list[dict[str, Any]]:
    content = payload.get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _extract_text(payload: dict[str, Any]) -> str:
    return "".join(
        str(b.get("text") or "") for b in _blocks(payload) if b.get("type") == "text"
    )


def _extract_tool_input(payload: dict[str, Any]) -> dict[str, Any] | None:
    for block in _blocks(payload):
        if block.get("type") == "tool_use" and block.get("name") == _STRUCTURED_TOOL:
            candidate = block.get("input")
            if isinstance(candidate, dict):
                return candidate
    return None


def _as_count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))


def _as_optional_str(value: Any) -> str | None:
    return str(value) if isinstance(value, str) and value else None
