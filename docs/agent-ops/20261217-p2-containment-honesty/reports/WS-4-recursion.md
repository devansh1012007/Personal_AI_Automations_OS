# WS-4 — RecursionGuard wired at the cross-process spawn boundary (P2-3) — DONE

commit `9f1015d` · files: `sandbox/base.py`, `sandbox/{subprocess,docker,wsl,dryrun}_backend.py` (read), `sandbox/recursion.py`, 4 test files

## What changed
- **`build_child_env`** (the ONE env builder all four backends call): every child env carries `PAA_RECURSION_DEPTH` = this process's own depth + 1 (read from the environment the process was handed); a spawn whose child depth would cross the ceiling is refused via `RecursionGuard.check_depth` → `SandboxError` ("the cross-process recursion ceiling is exhausted; this spawn is refused…") BEFORE any process is created.
- The guard runs on the **MAX profile** (the least-lowering), so the binding limit is the operator's `absolute_recursion_ceiling`; the guard's own min() rule still applies (documented in code).
- **`PAA_RECURSION_DEPTH` joins `RESERVED_CHILD_ENV`** — every env door (observe `--env`, record run `--env`, the eval harness allowlist) now refuses it by name, and the caller allowlist cannot forge it (the depth re-asserts after `env.update(spec.env)`; malformed/negative values in the parent env are refused, not guessed).
- Backends pass their settings ceiling (`self._settings.absolute_recursion_ceiling`); the session's `run_within` reaches it through the owning sandbox. DryRunSandbox (no settings, executes nothing) keeps the function default (4 = the settings default, pinned by test).
- **The F-001 reconciliation sentence** (in `recursion.py`'s wiring note + `SandboxSpec.recursion_depth` docstring, both updated): DelegationRegistry guards in-process agent delegation (2), MAX_COMPOSITION_DEPTH guards in-process pipeline composition (8), this guard — through the spawn env — guards the cross-process seam no in-process guard can see (4 by default, operator knob).
- The stale "not wired into any production path" claims in both docstrings are now true statements of the new wiring.

## Plan-acceptance mapping
"Recursion limit test passes" — `test_a_child_spawning_past_the_limit_is_refused` + the real-backend end-to-end (`test_the_subprocess_backend_refuses_the_spawn_before_exec`). F-001's "fail-first evidence required" — 12 RED against BASE, natural pre-fix.

## Evidence
- **Fail-first (stash-verified against BASE):** 12 failed (no depth in env / no reserved name / no refusal / no ceiling param).
- Suites: `tests/sandbox/ tests/recorder/ tests/observe/ tests/evals/test_claude_code_adapter.py tests/adversarial/ tests/coder/test_secret_hygiene.py` → **567-568 passed**; recursion file 33/33.
- ruff clean; mypy clean (6 source files).
