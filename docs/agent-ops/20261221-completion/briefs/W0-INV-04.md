# Brief W0-INV-04 — Specialist installer wiring into Runtime.build (plan item C1, DEEP) + crash-window reconciliation (C6)

## Why
Audit C-list item 1 (review finding B2 of PR #70): "Wire the specialist installer into `Runtime.build` — compose a production install registry behind the existing fail-closed `package_trust_boundary` seam." Wave 4 of PR #70 (commit e13e8878) delivered the specialist `.paapkg` kind, 10 installer gates, Ed25519-only trust, digest-bound runtime, revocation, dispatch gate 10 — but the orchestrator has only a fail-closed seam, no production install registry behind it. Also named: crash-window reconciliation in the specialist runtime (§5.4 residual, deferred as v1).

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. `AGENTS.md` — composition root: "Runtime.build() in src/paa/runtime.py is the composition root" (README:333 area) and the model-layer rules if you touch agent seams
4. The interop sub-spec §5.4 (Signed specialist implementation packages) — find it at `docs/plans/2026-12-19-interop-platform-completion-spec.md` (or its archived location)
5. `git log --oneline -30 e13e8878` and `git show --stat e13e8878` — the Wave-4 commit's actual footprint

## Task
1. Locate and read fully: the `package_trust_boundary` seam (rg `package_trust_boundary` src/), `Runtime.build` (src/paa/runtime.py), the installer (marketplace/installer code — rg `installer|paapkg` src/), specialist dispatch path (src/paa/agents/orchestrator.py dispatch, `specialists/`), `.paapkg` manifest/signature/install flow, and the dispatch gate that currently fails closed.
2. Root-cause precisely WHY it is unwired: what does the seam return today, who calls it, what would a "production install registry" mean concretely (where do installed packages live, who loads them, how do they get registered/activated, what happens on restart/replay).
3. Blast radius: every `Runtime.build(...)` caller (grep; tests/integration conftest, coder/agent.py, api, daemon, tests) and every consumer of the seam. List grep queries + counts.
4. Design at least TWO options with tradeoffs (e.g. registry-in-ledger replayable vs filesystem-manifest registry vs installer-owned activation dir), and answer the long-run test for each (Source/Load/Hostile/Operability/Reversal). Recommend one. Constraints: replay must stay deterministic (ledger is truth — AGENTS.md §"The one invariant"); no package code execution during untrusted inspection; trust gates stay fail-closed; revocation must work; no second archive/signature ecosystem (reuse .paapkg).
5. C6: investigate what exactly "crash-window reconciliation" defers — find the deferred note in the Wave-4 code/docs (rg "crash-window|crash window" src/ docs/) and explain the exact scenario (crash between ledger append and package activation?) and what reconciliation would entail.
6. Test plan for the fix: which existing tests pin the seam's fail-closed behavior (rg in tests/), which new tests are needed (fail-first), where they live.
7. Classify: DEEP. State the write-set precisely (expected: src/paa/runtime.py + installer/registry module + tests; the dispatch path is owned by another agent in Wave 2 — flag the boundary).

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-04-installer-wiring.md`. Read-only elsewhere. No commits. Scoped commands allowed (rg, git show/log, targeted pytest of existing seam tests to confirm behavior, e.g. `.venv/bin/python -m pytest tests/marketplace -q` if it exists — record outcomes).

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; this report will be read IN FULL by the orchestrator — be extensive. COMMS ≤6 lines; final message ≤8 lines.
