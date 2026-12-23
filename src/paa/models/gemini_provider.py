"""Google Gemini provider — a second frontier option.

Per ADR-0015 the frontier tier is where reasoning material may leave the
machine, and ADR-0007 makes capability a configuration choice rather than an
architectural commitment. Gemini earns a bespoke provider for the same reason
Anthropic does: its wire format is *not* the OpenAI shape, and pretending it is
would corrupt every request.

Three differences carry the whole implementation:

* **Roles.** The conversation lives under ``contents`` with roles ``"user"`` and
  ``"model"`` (not ``"assistant"``). The system prompt is a *top-level*
  ``systemInstruction`` object, exactly the porting mistake called out in
  :class:`~paa.models.anthropic_provider.AnthropicProvider`.
* **Structured output.** There is no tool-call detour and no ``response_format``
  block. Setting ``generationConfig.responseMimeType`` to ``application/json``
  with a ``responseSchema`` puts the decoder into constrained JSON mode, so the
  generic parse-validate-retry loop in
  :class:`~paa.models.base.ModelProvider.complete_structured` is the right
  safety net and is reused unchanged.
* **Auth.** The key goes in the ``x-goog-api-key`` header, never the query
  string — a credential in a URL would defeat ``_safe_url`` and land in a log.
  It is read from the environment (or the CWD ``.env``, via
  :func:`~paa.config.resolved_env_or_dotenv`) at call time, stored only by
  variable *name*, and passed through :func:`~paa.models.base.redact` before
  any response body can reach an exception.
"""

from __future__ import annotations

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
)

__all__ = ["DEFAULT_BASE_URL", "GeminiProvider"]

log = structlog.get_logger(__name__)

#: The v1beta REST surface is the one that exposes ``responseSchema``. Pinned
#: for the same reason Anthropic's version header is: response shapes must not
#: drift under a runtime that replays historical traces.
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

#: Environment variables consulted in order. Both are conventional for Google's
#: generative APIs; the first one set wins.
DEFAULT_API_KEY_ENVS: tuple[str, ...] = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

#: JSON Schema keywords Gemini's ``responseSchema`` understands. Anything else
#: (``additionalProperties``, ``const``, ``$schema``, ``minItems`` ...) is
#: dropped rather than forwarded: the API rejects unknown keys outright, so a
#: passthrough would turn a valid PAA schema into a hard 400.
_GEMINI_SCHEMA_KEYS: frozenset[str] = frozenset(
    {"type", "format", "description", "nullable", "enum", "properties", "required", "items"}
)


class GeminiProvider(HttpModelProvider):
    """Gemini via ``POST /models/{model}:generateContent``."""

    #: §9.3 block declaration — what this adapter's request/response
    #: code can genuinely serialise today. Text alone is the honest v1
    #: declaration; growing this set without the conversion code is a
    #: capability claim the shared layer refuses on the adapter's behalf.
    ACCEPTS_INPUT_BLOCKS: frozenset[str] = frozenset({"text"})
    PRODUCES_OUTPUT_BLOCKS: frozenset[str] = frozenset({"text"})

    def __init__(
        self,
        model: str = "gemini-2.0-flash",
        *,
        api_key_env: str | tuple[str, ...] = DEFAULT_API_KEY_ENVS,
        base_url: str | None = None,
        tier: ModelTier = ModelTier.FRONTIER,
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
        Gemini is declared unavailable, and ``retry_backoff_base`` /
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
        self._api_key_envs = (api_key_env,) if isinstance(api_key_env, str) else tuple(api_key_env)
        self._tier = tier

    @property
    def name(self) -> str:
        return "gemini"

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

    @property
    def has_credentials(self) -> bool:
        return any(resolved_env_or_dotenv(name) for name in self._api_key_envs)

    def _api_key(self) -> str:
        for name in self._api_key_envs:
            # The shared two-hop lookup — environment first, then the CWD
            # ``.env`` (:func:`paa.config.resolved_env_or_dotenv`) — so the
            # documented ``.env.example`` workflow reaches this provider too.
            if key := resolved_env_or_dotenv(name):
                return key
        names = self._api_key_envs
        raise ModelUnavailableError(
            "no API key is configured for the gemini provider "
            f"({_unset_names_clause(names)}; set it in the environment or in "
            "./.env in the current working directory; the environment is "
            "checked first)",
            provider=self.name,
            # The variable *names* are the actionable, safe part of the message.
            api_key_envs=list(names),
        )

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # §9.2/§9.4(3): refuse undeclared block types before any
        # credential release or network I/O.
        validate_request_blocks(request, self)
        api_key = self._api_key()
        started = time.perf_counter()
        payload = await self._post_json(
            f"/models/{self._model}:generateContent",
            self._build_body(request),
            headers={"content-type": "application/json", "x-goog-api-key": api_key},
            request_timeout=request.timeout,
            secrets=(api_key,),
        )
        latency_ms = (time.perf_counter() - started) * 1000.0

        candidates = payload.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ModelUnavailableError(
                "gemini response contained no candidates",
                provider=self.name,
                model=self._model,
                keys=sorted(payload.keys()),
            )

        candidate = candidates[0] if isinstance(candidates[0], dict) else {}
        usage = payload.get("usageMetadata")
        usage = usage if isinstance(usage, dict) else {}

        return CompletionResponse(
            text=_extract_text(candidate),
            model=str(payload.get("modelVersion") or self._model),
            prompt_tokens=_as_count(usage.get("promptTokenCount")),
            completion_tokens=_as_count(usage.get("candidatesTokenCount")),
            finish_reason=_finish_reason(candidate.get("finishReason")),
            latency_ms=latency_ms,
            provider=self.name,
        )

    def _build_body(self, request: CompletionRequest) -> dict[str, Any]:
        """Translate a neutral request into the ``generateContent`` body.

        ``assistant`` turns become ``model`` turns; system turns are lifted into
        ``systemInstruction`` because Gemini rejects a system role inside
        ``contents``.
        """
        contents = [
            {"role": _ROLE_MAP[m.role], "parts": [{"text": m.content}]}
            for m in request.conversation
        ]
        generation_config: dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        }
        if request.stop:
            generation_config["stopSequences"] = list(request.stop)
        if request.json_schema is not None:
            generation_config["responseMimeType"] = "application/json"
            generation_config["responseSchema"] = _to_gemini_schema(request.json_schema)

        body: dict[str, Any] = {"contents": contents, "generationConfig": generation_config}
        if (system := request.system_prompt) is not None:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body

    async def healthcheck(self) -> bool:
        """Whether escalation to Gemini is *possible*. Never raises.

        Credential-presence only, mirroring
        :meth:`~paa.models.anthropic_provider.AnthropicProvider.healthcheck`: a
        probe request would cost tokens on every startup and a rate limit would
        be indistinguishable from a missing key. Reachability failures surface
        at the first genuine escalation, attributable to a task.
        """
        return self.has_credentials


#: Neutral roles → Gemini roles. The whole reason this provider is bespoke.
_ROLE_MAP: dict[str, str] = {"user": "user", "assistant": "model"}


def _to_gemini_schema(schema: object) -> dict[str, Any]:
    """Project a PAA JSON Schema onto the subset ``responseSchema`` accepts.

    Recursive and total: unknown keywords are dropped, ``type`` is upper-cased to
    the proto enum form Gemini expects, and nested ``properties``/``items`` are
    projected too. The result is always a valid Gemini schema, never a 400 in
    disguise.

    Two shape-legal PAA schemas have no Gemini representation and are handled
    like the unknown keywords: **dropped**, never forwarded. Gemini's
    ``responseSchema.type`` is a single proto enum string, so a union type
    (``{"type": ["string", "null"]}`` — legal here, where the validator reads a
    list of types) would hard-400; the single-type-plus-null case is mapped to
    the one shape Gemini *does* accept (``nullable``), and any other union
    drops the keyword. And ``enum`` values must be strings — an integer enum
    forwarded verbatim is another promised-never 400, so an enum carrying any
    non-string is dropped. A 400 is not retryable, so the projection cannot
    "pass it through and see": what Gemini would refuse is removed here, and
    the caller-side validator still enforces the schema the caller wrote.

    The argument is typed ``object`` rather than ``dict`` because the runtime
    cannot promise a mapping here. :meth:`~paa.models.base.CompletionRequest.with_schema`
    rebuilds via ``model_validate`` (re-running the block checks), so a
    non-mapping that survives typing arrives as whatever the caller passed.
    A non-mapping degrades to an empty schema — the same
    treatment :func:`~paa.models.base.validate_against_schema` and
    :func:`~paa.models.base.minimal_instance_for_schema` give it — rather than
    raising out of a provider call, where the router's escalation machinery
    only knows how to recognise a provider *failure*.
    """
    if not isinstance(schema, dict):
        return {}
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in _GEMINI_SCHEMA_KEYS:
            continue
        if key == "type":
            if isinstance(value, str):
                out["type"] = value.upper()
            elif isinstance(value, list):
                # A union type. Gemini accepts exactly one type string, plus
                # a ``nullable`` flag: ``["T", "null"]`` maps to that shape,
                # and anything else (two or more named types, ``["null"]``
                # alone, junk) has no representation — drop the keyword
                # rather than send the 400 the passthrough would earn.
                named = [t for t in value if isinstance(t, str) and t != "null"]
                if len(named) == 1:
                    out["type"] = named[0].upper()
                    if "null" in value and not schema.get("nullable"):
                        out["nullable"] = True
        elif key == "enum":
            # Gemini requires enum values to be strings; an integer enum
            # forwarded verbatim is a 400. Stringifying would silently change
            # the contract (the caller's validator still compares against the
            # original values), so an enum carrying any non-string is dropped.
            if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
                out["enum"] = value
        elif key == "properties" and isinstance(value, dict):
            out["properties"] = {
                name: _to_gemini_schema(sub) for name, sub in value.items() if isinstance(sub, dict)
            }
        elif key == "items" and isinstance(value, dict):
            out["items"] = _to_gemini_schema(value)
        else:
            out[key] = value
    return out


def _extract_text(candidate: dict[str, Any]) -> str:
    content = candidate.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return ""
    return "".join(str(p.get("text") or "") for p in parts if isinstance(p, dict))


def _unset_names_clause(names: tuple[str, ...]) -> str:
    """The "which variables are unset" clause of the refusal message.

    Same grammar as the openai family's identically named helper — one
    variable stated plainly, two as a neither/nor pair (this provider's
    default candidates), three or more as a "none of" list — because the
    refusal should read the same whichever family raises it. Deliberately a
    twin rather than an import: a provider must not import another provider
    (the ``_as_count`` precedent), and it is only the *lookup* recipe that is
    shared through :func:`paa.config.resolved_env_or_dotenv`, which every
    provider already imports.
    """
    if len(names) == 1:
        return f"{names[0]} is not set"
    if len(names) == 2:
        return f"neither {names[0]} nor {names[1]} is set"
    head = ", ".join(names[:-1])
    return f"none of {head} or {names[-1]} is set"


def _finish_reason(value: Any) -> str | None:
    """Normalise Gemini's ``STOP`` / ``MAX_TOKENS`` to lower case.

    Lower-casing is not cosmetic: ``"MAX_TOKENS".lower()`` is ``"max_tokens"``,
    which is exactly the token
    :attr:`~paa.models.base.CompletionResponse.truncated` looks for, so
    truncation detection keeps working across providers for free.
    """
    return value.lower() if isinstance(value, str) and value else None


def _as_count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return max(0, int(value))
