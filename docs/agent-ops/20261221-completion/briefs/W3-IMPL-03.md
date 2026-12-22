# Brief W3-IMPL-03 — Thread worktree orphan cleanup (Task T-303: D1 class 2 thread-side)

## Why
INV-08: fault class 2 (partial workspace creation and orphan cleanup) — the marketplace side is pinned; the THREAD worktree orphan cleanup is MISSING ("no prune anywhere"): a crash between worktree creation and session registration leaves orphaned worktrees nothing ever cleans.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md` — §class 2 rows + the thread lineage exemption notes
3. `src/paa/thread/engine.py` (worktree lifecycle: creation, registration, crash truth rows), `src/paa/thread/` modules, `tests/thread/**`

## Task
1. Map the thread worktree lifecycle precisely: where worktrees are created, when they become ledger-visible (session row / lineage reference), what a crash between those points leaves on disk, and what "no prune anywhere" means concretely.
2. Root-cause fix: orphan cleanup (prune) with the same discipline the C6 specialist sweep used in wave 2 (enumerate → check backing rows → delete ONLY orphans → log → idempotent → never blocks boot → hostile dir names safe → no symlink escape). Wire it where the engine boots/resumes (the crash-recovery path), degrade-never-raise.
3. Fail-first tests: planted orphan (no backing row) removed; row-backed worktree survives; second sweep no-op; hostile names safe; interrupted cleanup re-runs cleanly.
4. Only delete what is PROVABLY an orphan (a worktree the ledger never recorded, or recorded dead with a terminal state that marks disposal). When in doubt: park + log, never delete. Document this decision for T-308.

## Ownership
WRITE-SET: `src/paa/thread/**` (engine + worktree modules), `tests/thread/**`, + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-03-T-303.md`. FORBIDDEN: ledger/recovery.py (T-302), runtime.py, ambient/daemon, storage/queue*, models, adapters, backup, harness.py bindings.

## Verify
Scoped: `.venv/bin/python -m pytest tests/thread -q` green + new tests; ruff; mypy. Commit code then report (trailers Task: T-303, Agent: W3-IMPL-03, Wave: 3). Final message ≤8 lines.
