"""Ollama provider — the default local tier.

SPEC DEVIATION (docs/adr/0007): the RFC's local tier is vLLM. Ollama replaces
it because it is the only local server that installs and runs unattended on the
target machine: a single Windows binary, CPU inference with automatic GPU
offload where a GPU exists, no CUDA toolchain, and GGUF quantisation small
enough for ~3.5 GB of free RAM. The trade is throughput — Ollama has no
continuous batching and no paged attention, so it is materially slower than
vLLM under concurrency. RFC §6.2 caps concurrent streams at 2 on this hardware
anyway, which is where vLLM's advantage would have come from.

Ollama's ``format`` parameter is the reason this is the preferred local
provider rather than merely an available one. Passing a JSON Schema there
engages grammar-constrained decoding in llama.cpp: the sampler cannot emit a
token that would make the output diverge from the schema. That is a structural
guarantee about *syntax*, not a request — which matters enormously for a 3B
model, whose failure mode is otherwise confidently-malformed JSON.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import AsyncIterator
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

__all__ = ["OllamaProvider"]

log = structlog.get_logger(__name__)

#: Ollama's own default. Loopback, and deliberately never configurable to a
#: non-loopback host without the caller saying so explicitly.
DEFAULT_BASE_URL = "http://127.0.0.1:11434"


class OllamaProvider(HttpModelProvider):
    """Chat completions from a local Ollama daemon."""

    #: §9.3 block declaration — what this adapter's request/response
    #: code can genuinely serialise today. Text alone is the honest v1
    #: declaration; growing this set without the conversion code is a
    #: capability claim the shared layer refuses on the adapter's behalf.
    ACCEPTS_INPUT_BLOCKS: frozenset[str] = frozenset({"text"})
    PRODUCES_OUTPUT_BLOCKS: frozenset[str] = frozenset({"text"})

    def __init__(
        self,
        model: str = "qwen2.5:3b-instruct",
        *,
        base_url: str = DEFAULT_BASE_URL,
        tier: ModelTier = ModelTier.LOCAL,
        timeout: float = 120.0,
        max_retries: int = 2,
        max_transport_retries: int = 2,
        retry_backoff_base: float = 0.5,
        retry_backoff_cap: float = 5.0,
        call_timeout: float | None = None,
        client: httpx.AsyncClient | None = None,
        keep_alive: str | None = "5m",
    ) -> None:
        """Construct the provider.

        ``max_transport_retries`` is how many times a transient failure
        (timeout, connection error, HTTP 408/429/5xx) is re-attempted before
        the daemon is declared unavailable, and ``retry_backoff_base`` /
        ``retry_backoff_cap`` are the timing constants behind it (SPEC
        DEVIATION (docs/adr/0021)). ``call_timeout`` is the opt-in
        whole-call wall-clock bound (issue #136) — ``None`` keeps the
        legacy budget. The backoff pair is a constructor
        argument rather than a setting because it is not an operational
        choice, and tests set it to ~0 so retry coverage runs instantly
        instead of sleeping half a second per attempt.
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
        self._tier = tier
        self._keep_alive = keep_alive

    @property
    def name(self) -> str:
        return "ollama"

    @property
    def tier(self) -> ModelTier:
        # LOCAL by default; the caller overrides when the daemon is configured
        # as an escalation target on a non-loopback host, so the router's
        # privacy audit records such a call as leaving the machine.
        return self._tier

    @property
    def model(self) -> str:
        return self._model

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # §9.2/§9.4(3): refuse undeclared block types before any
        # credential release or network I/O.
        validate_request_blocks(request, self)
        body = self._build_body(request)
        started = time.perf_counter()
        payload = await self._post_json("/api/chat", body, request_timeout=request.timeout)
        latency_ms = (time.perf_counter() - started) * 1000.0

        message = payload.get("message")
        if not isinstance(message, dict):
            raise ModelUnavailableError(
                "ollama response contained no message object",
                provider=self.name,
                model=self._model,
                keys=sorted(payload.keys()),
            )

        return CompletionResponse(
            text=str(message.get("content") or ""),
            model=str(payload.get("model") or self._model),
            # Ollama names these differently from every other API. Mapping them
            # here rather than at the call site is what keeps the router's token
            # accounting provider-agnostic.
            prompt_tokens=_as_count(payload.get("prompt_eval_count")),
            completion_tokens=_as_count(payload.get("eval_count")),
            finish_reason=_as_optional_str(payload.get("done_reason")),
            latency_ms=latency_ms,
            provider=self.name,
        )

    async def stream(self, request: CompletionRequest) -> AsyncIterator[str]:
        """Yield the reply's text as the daemon produces it, one NDJSON frame at a time.

        The same body :meth:`complete` sends, with ``"stream": true``: the
        daemon answers newline-delimited JSON objects — one per generated
        token batch — and this generator yields each frame's
        ``message.content`` as it lands. The neutral contract holds: the
        concatenation of the yielded chunks equals the completion text. The
        final frame (``"done": true``) carries the usage counts and usually an
        empty content; like every other non-text frame it produces no chunk —
        the ``str``-only contract carries no usage, and a caller that needs
        the daemon's own counts uses :meth:`complete`, which parses them
        unchanged.

        Blocks are validated before any I/O, exactly as in :meth:`complete`.
        Malformed lines are skipped rather than fatal (a daemon that lands a
        keep-alive mid-stream must not kill a reply the caller is already
        reading); transport failures collapse to
        :class:`ModelUnavailableError` via
        :meth:`~paa.models._http.HttpModelProvider._stream_lines`, which owns
        the one-attempt rule: once frames are flowing, a retry would duplicate
        output the caller has already seen.
        """
        # §9.2/§9.4(3): refuse undeclared block types before any network I/O,
        # the same ordering rule complete() applies.
        validate_request_blocks(request, self)
        body = self._build_body(request)
        # The non-streaming pin stays in _build_body (see its docstring for
        # why it is mandatory there); the streaming override flips exactly
        # this one key.
        body["stream"] = True
        async for line in self._stream_lines("/api/chat", body, request_timeout=request.timeout):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                frame = json.loads(stripped)
            except ValueError:
                continue
            if not isinstance(frame, dict):
                continue
            message = frame.get("message")
            if not isinstance(message, dict):
                continue
            content = message.get("content")
            if isinstance(content, str) and content:
                yield content

    def _build_body(self, request: CompletionRequest) -> dict[str, Any]:
        """Translate a neutral request into Ollama's ``/api/chat`` body.

        Unlike Anthropic, Ollama *does* take the system prompt as a message with
        ``role: "system"``, so the messages pass through unmodified.

        ``stream: false`` is mandatory *for :meth:`complete`*, not a
        preference: with streaming on, Ollama returns newline-delimited JSON
        objects and ``response.json()`` would fail on the second one.
        :meth:`stream` is the one caller that flips this key after building,
        because it is the one caller whose response shape is the NDJSON
        stream itself.
        """
        options: dict[str, Any] = {
            "temperature": request.temperature,
            "num_predict": request.max_tokens,
        }
        if request.stop:
            options["stop"] = list(request.stop)

        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "stream": False,
            "options": options,
        }
        if self._keep_alive is not None:
            # Without this the weights are evicted between calls and every
            # request pays the model load again — seconds, on this hardware.
            body["keep_alive"] = self._keep_alive
        if request.json_schema is not None:
            # A schema object (not the string "json") engages grammar-constrained
            # decoding. See the module docstring.
            body["format"] = request.json_schema
        return body

    async def healthcheck(self) -> bool:
        """Whether the daemon is up, via ``/api/tags``.

        Returns ``False`` rather than raising when Ollama is not running, which
        is the *expected* state on a machine where the user has not started it.
        ``/api/tags`` is used rather than a trial generation because it neither
        loads a model nor consumes tokens.
        """
        try:
            client = await self._http()
            response = await client.get(f"{self.base_url}/api/tags", timeout=5.0)
        except Exception as exc:
            log.debug("ollama.healthcheck_failed", error=str(exc), base_url=self.base_url)
            return False
        return response.status_code == 200

    async def list_models(self) -> list[str]:
        """Model tags the daemon has pulled. Empty when it is unreachable."""
        try:
            client = await self._http()
            response = await client.get(f"{self.base_url}/api/tags", timeout=5.0)
            models = response.json().get("models") or []
        except Exception as exc:
            log.debug("ollama.list_models_failed", error=str(exc))
            return []
        return [str(m.get("name")) for m in models if isinstance(m, dict) and m.get("name")]


def _as_count(value: Any) -> int:
    """Coerce a reported token count, treating anything odd as "not reported".

    Never estimates. See :class:`~paa.models.base.CompletionResponse`.

    Bare ``NaN``/``±Infinity`` are accepted by Python's ``json.loads`` and
    ``int()`` raises ``ValueError`` (or overflows) on them, so non-finite
    floats become 0 like every other odd value. The guard is float-scoped
    deliberately: ``math.isfinite`` on an astronomically large *int* raises
    ``OverflowError`` itself, and huge ints coerce fine — so only floats are
    finiteness-checked.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        return 0
    return max(0, int(value))


def _as_optional_str(value: Any) -> str | None:
    return str(value) if isinstance(value, str) and value else None
