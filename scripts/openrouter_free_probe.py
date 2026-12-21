"""Live OpenRouter round-trip through the registry's ``openrouter`` row.

The in-process suite (``tests/models/``) drives the provider against a stub
transport; this script drives the *real* service the way the G1 real-model run
will: ``build_provider("openrouter", model=...)`` straight from the registry,
then healthcheck plus one sentinel completion per model. It is the executable
evidence behind ``docs/plans/archive/2026-12-18-ambient-orchestrator.md``
§0.6 (archived 2026-12-21):
the key supplied 2026-12-18 had one stray trailing hex character and was
recovered by a bounded single-character deletion sweep (position 64 — the
last digit); the recovered key is valid with a $1 workspace budget.

Free-model candidates are probed with the token budget reasoning models
need: their visible answer arrives *after* the reasoning trace, so a small
cap truncates before any content and looks like an empty reply — the
``finish_reason=length`` artifact recorded in §0.6's first battery. 1000
tokens intermittently truncated on ``nemotron-3.5-lightning:free`` (its
reasoning trace varies run to run); 2000 held every probed model.

No key material is printed or written by this script.

Usage::

    export OPENROUTER_API_KEY=sk-or-v1-...
    python scripts/openrouter_free_probe.py                 # default free models
    python scripts/openrouter_free_probe.py z-ai/glm-5.3:free ...

Exit 0 when every probed model passes healthcheck and returns the sentinel
verbatim; exit 1 with the failing step named otherwise.
"""

from __future__ import annotations

import asyncio
import os
import sys
import time

from paa.models.base import CompletionRequest, Message
from paa.models.registry import build_provider

SENTINEL = "PAA probe received by OPENROUTER_MODEL."
DEFAULT_MODELS = (
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    "recursive/flint-v1.1:free",
    "z-ai/glm-5.3:free",
)


def _fail(model: str, step: str, detail: str) -> None:
    print(f"FAIL {model} at {step}: {detail}")


async def probe(model: str) -> bool:
    """Healthcheck + one sentinel completion; True when the sentinel verbatim."""
    print(f"=== {model} ===")
    try:
        provider = build_provider("openrouter", model=model)
    except Exception as exc:
        _fail(model, "build_provider", repr(exc))
        return False

    try:
        healthy = await provider.healthcheck()
    except Exception as exc:
        _fail(model, "healthcheck", repr(exc))
        return False
    if not healthy:
        _fail(model, "healthcheck", "reported unreachable")
        return False
    print("healthcheck: OK")

    request = CompletionRequest(
        messages=(
            Message.user(
                "This is a real-model run for the PAA orchestrator. "
                "Reply with exactly this sentence and nothing else: " + SENTINEL
            ),
        ),
        max_tokens=2000,
    )
    start = time.perf_counter()
    try:
        response = await provider.complete(request)
    except Exception as exc:
        _fail(model, "complete", repr(exc))
        return False
    wall = time.perf_counter() - start
    matched = response.text.strip() == SENTINEL
    print(
        f"completion: {'OK' if matched else 'MISMATCH'} "
        f"finish={response.finish_reason} truncated={response.truncated} "
        f"latency={wall:.2f}s tokens={response.prompt_tokens}/"
        f"{response.completion_tokens} text={response.text[:80]!r}"
    )
    if not matched:
        _fail(model, "sentinel", "response did not match verbatim")
        return False
    return True


async def main() -> int:
    if not (os.environ.get("OPENROUTER_API_KEY")):
        print("OPENROUTER_API_KEY is not set; a real run needs a real key.")
        return 1
    models = sys.argv[1:] or list(DEFAULT_MODELS)
    results: dict[str, bool] = {}
    for model in models:
        results[model] = await probe(model)
    print("\nsummary:")
    for model, ok in results.items():
        print(f"  {'PASS' if ok else 'FAIL'} {model}")
    failures = [m for m, ok in results.items() if not ok]
    if failures:
        print(f"FAILED: {', '.join(failures)}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
