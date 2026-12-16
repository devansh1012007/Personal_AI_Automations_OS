# WS-3 — the unattended advisory-containment refusal (P2-1) — DONE

commit `9c10768` · files: `sandbox/__init__.py`, `runtime.py`, `cli/record.py`, `cli/main.py`, `config.py` + 4 test files

## What changed
- **`get_sandbox(settings, *, unattended=False, allow_process_sandbox=False)`**: unattended + auto lands on a non-real-containment backend → `ProcessSandboxRefused` (names backend, advisory class, ADR-0006, the `PAA_ALLOW_PROCESS_SANDBOX=1` hatch). Interactive default: the existing loud degrade (warning) unchanged. Explicit named backend: never refused (the operator's own choice).
- **`Settings.allow_process_sandbox`** (top-level, env exactly `PAA_ALLOW_PROCESS_SANDBOX`, the plan's literal spelling), doc-comment in the `allow_non_loopback` house style.
- **`runtime._acquire_sandbox(..., unattended=)`**: probe timeout/failure refuses for unattended boots instead of the fast silent fallback; the walk's own refusal passes through untouched. `Runtime.build(unattended=)` carries the flag.
- **`paa serve`** passes `unattended=True` (the daemon door); renders the refusal as `serve refused: …` exit 1 before anything starts. **`paa record run|proxy --unattended`** (the explicit CI/automation opt-out per F-007) renders through the doors' existing `PaaError` discipline (exit 2).

## Acceptance mapping
"An unattended run with only the process backend refuses by name; with the explicit flag it runs and the bundle says advisory" — first half here (refusal names the backend); the second half (runs with the flag → bundle says advisory) is WS-2's isolation fact, exercised end-to-end by `test_unattended_with_the_escape_hatch_runs`.

## Evidence
- **Fail-first (natural RED against BASE source, stash-verified):** `ImportError: cannot import name 'ProcessSandboxRefused'` + `TypeError: get_sandbox() got an unexpected keyword argument 'unattended'`.
- Suites: `tests/sandbox/ tests/runtime/ tests/recorder/ tests/cli/ tests/test_config_settings.py tests/deployment/test_compose_config.py` → **770 passed**.
- ruff clean (one `__all__` sort auto-fixed), mypy clean (5 source files).
