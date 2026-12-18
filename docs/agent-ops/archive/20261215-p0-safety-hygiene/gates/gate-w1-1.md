# Gate — wave 1 run 1 — 2026-12-15 (UTC 15:1x)

- Tree state: `git status --porcelain` → clean except `docs/agent-ops/.../COMMS.md` (agent COMMS appends, committed by ORCH with this gate record) and README.md (regenerated block, committed with this record)
- HEAD at gate start: `ed4b5d1` · Baseline: 00-mission.md (board-recorded pre-edit gate) · WAVE_BASE_SHA: `660711b`

| Step | Command | Result | vs baseline |
|---|---|---|---|
| Lint (ruff) | `python -m ruff check src tests` | All checks passed! | = baseline |
| Typecheck (mypy) | `python -m mypy src` | Success: no issues found in 267 source files | = baseline |
| Unit+integration (pytest) | `python -m pytest tests/ -q` (background run, PID 23525) | **7,171 passed / 246 skipped / 2 xfailed / 0 failed**, exit 0 (dot-count parse: 7171 `.` + 246 `s` + 2 `x`; summary line suppressed by the known pytest 9 double-`-q` quirk) | +66 collected/+66 passed (the wave's new tests: gitignore lock 23, pin tests, garage shape tests, record-door parity+belt tests); skips and xfails identical; **0 failed** |
| Status block | `python scripts/status.py --write` then `--check` | "README.md block matches the generated block" | regenerated (collected count changed) |
| Ownership audit | `git diff --name-only 660711b..HEAD -- . ':!docs/agent-ops'` vs `ownership/W1.tsv` | 12/12 changed files owned; unowned set empty | pass |
| Commit audit | `git log --grep "Agent: W1-IMPL"` | 7 code commits + 2 report commits, all trailered | pass |

New failures (regressions): none · Pre-existing unchanged: the rpc_host subprocess-teardown `PytestUnraisableExceptionWarning` noise (baseline warnings only) · Flaky: none observed (single full run; reviewers may re-run changed tests ×3)

Claim spot-checks performed by ORCH (skill §9-D): record.py refusal wording byte-identical to observe (diff read); `.gitignore` patterns at :15-18 + blessed rider with historical-commit comment (read); npm pin `@2.1.333` present (grep); garage write-once block with `-s` guard, openssl→urandom fallback, chmod 600 (read); `git ls-files .coverage` → empty (ran).

Triage/action: gate GREEN relative to baseline → proceed to independent review (W1-REV-01 code, W1-TREV-01 tests). W1-IMPL-01's PARTIAL (belt rider) dispositioned by ORCH: deferred to a designed task at the evals runner merge point (see ledger + COMMS DECISION) — does not affect the P0-5 acceptance, which is met by the landed Option A.
