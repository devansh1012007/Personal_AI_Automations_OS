# Ambient Orchestrator campaign — 2026-12-18

- **Branch:** `feat/ambient-orchestrator-v1` (one PR to main).
- **Plan:** `docs/plans/archive/2026-12-18-ambient-orchestrator.md`; ADR-0059..0062.
- **Method:** four read-only documentation-truth sweep subagents first (the operator's order: sweep before code), then three implementation waves, each closed green (`ruff check src tests`, `mypy src`, the touched suites, `scripts/status.py --check`, `tests/conventions`).

## What landed

1. **Docs truth (wave 1):** every false claim the sweeps found fixed in place or archived with a banner; completed plan docs moved to `docs/plans/archive/` (7 files) and closed campaign dirs to `docs/agent-ops/archive/`; the never-delivered `docs/user_guide.md` written and indexed (the 11-08 plan's outstanding T-01); BOARD.md stale figures refreshed.
2. **Containment (wave 1):** `PROTECTED_PATHS_ENFORCED = True` with real enforcement (static refusal scan, read-only window, drift backstop) + the adversarial suite (every attempt refused, bytes unchanged); thread crash truth (`workspace_state` CLEAN/DRIFTED/UNKNOWN + resume acknowledgement); the worktree merge gate with digest-bound approval (`src/paa/thread/merge_gate.py`).
3. **Orchestration (wave 2):** `SubagentManifest` + registry + deterministic dispatcher (named refusals, tier-overclaim refusal at registration); real harness rows `claude-code` 2.1.333 / `codex` 0.179.0 / `opencode` 1.19.6 with per-row `verified` markers and `require_verified` launch refusal; the ambient layer (TRIGGER_RECEIVED + ELIGIBILITY_DECIDED — the D-1 producer, intake guard, Telegram adapter config-gated, scheduler, digest, notification policy) with the injection corpus green; pipeline residuals (`paa pipeline fork`/`diff`, `paa submit --pipeline`, `builtin.acp-client`, the TypeScript SDK for `paa-pipeline/1`).
4. **Honesty + enablement (wave 3):** usage surfacing (`TurnUsage` — the 0/0→unknown mapping) + the recorder spend seam (`CostEstimator`); `cost_ceiling_usd` on the mandate scope + the API grant path; the unattended refusal mirrored to the mcp/acp/observe/thread/eval doors; `paa ledger export` JSONL (`paa-export/1`); the `StallWatchdog` (H3.3); credential broker v0 (0600-enforced, scope-checked, redacted release); connector manifests (four stub rows, send lock, read-before-write); the harness engineer's config-only proposal pipeline (ADR-0062 allowlist + deny list + digest-bound approval).

## Verification

- Local: `ruff check src tests` clean; `mypy src` clean (287 files); touched suites green (coder 734, thread 206, ambient 102, agents 313, pipelines 486, cli 316, ledger 393, models 394, credentials 23, connectors 26, harness_engineer 31, conventions 83); `scripts/status.py --check` green; doc locks green.
- CI: the PR gate is the authority; merge only on a fully green run.

## Operator notes

- The supplied OpenRouter key was a transcription artifact, not a dead key: one stray trailing hex digit. Deleting it recovers a valid key (bounded single-deletion sweep — exactly one candidate works; plan §0.6). The registry-path real-model run passes on five free models (`scripts/openrouter_free_probe.py`, committed 2026-12-18).
- The wider battery ran the same day on the key's 1,000-requests/day free-model allowance (`scripts/openrouter_model_battery.py`): **flint-v1.1 7/7 (the default free model)**; glm-5.3 6/7 — the operator-reported availability flakiness reproduced (five HTTP 429 retries, one structured-output failure, 15–21 s); nemotron-3.5-lightning 6/7 (fallback; one sentinel dropped the trailing period).
- **The G1 harness run landed 2026-12-18** (plan §0.6 item 7; evidence in `g1/`): opencode 1.19.6 + `recursive/flint-v1.1:free` through `paa thread run` (thread `c8abd222-6679-4161-a4c5-2aabd17cde28`). First segment watchdog-killed at the 512 MB default ceiling — run harness segments with `--memory-mb 2048`; the re-run completed in 24 s at $0 cost: flint wrote `fizzbuzz.py` + `test_fizzbuzz.py`, `python3 test_fizzbuzz.py` prints `ALL OK`, both segments journaled, ledger chain integrity ok. Sandbox facts for future sessions: the child env pins HOME to the workspace, so seed opencode's provider store in the workspace (`.local/share/opencode/auth.json` + `.config/opencode/opencode.jsonc`); opencode hangs on an open stdin pipe (the sandbox's DEVNULL is right); the workspace accumulates opencode runtime droppings (a 12.8 MB `.bun-*.so`, a self-initialized git repo) — recorded as drift.
- Decisions recorded: Telegram first; Phase-1 harness before ambient; v1 harness engineer is config-proposal-only; notification policy config-driven; ambient v1 is single-user multi-input.
