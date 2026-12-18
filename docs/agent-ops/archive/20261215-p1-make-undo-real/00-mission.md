# 00-mission.md — run 20261215-p1-make-undo-real (orchestrator-owned)

- **Run id:** `20261215-p1-make-undo-real`
- **Branch:** `ops/20261215-p1-make-undo-real` (orchestrator creates; agents never switch)
- **BASE_SHA:** `35def25` (= `origin/main` = merge of PR #22; P0 campaign fully merged)
- **Adopted plan:** `docs/plans/2026-12-15-paa-next-phases.md` — this run executes **Phase 1 (§3, items P-101..P-107) only**. Phase 2 is the next campaign. The plan was independently reviewed in the P0 run (`docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-plan-review/W0-REV-PLAN.md`); its P1 amendments are binding and recorded in the plan's Appendix B (F-008 guard boundary, F-009 anchor-on-call, P1-1/P1-2 one schema bump, D1 option-A overhead measurement, P1-4 jail premise UNVERIFIED → verify first).
- **Repo skills in force:** `paa-agent-ops`, `paa-quality-gate`, `paa-docs-and-adr`, **`paa-ledger-event`** (the P1-2 payload bump is governed by it: ledger-before-side-effect, `v`-field forward compat per ADR-0046, goldens, replay-total Hypothesis property, recovery tests), **`paa-coder-agent`** (coder stays small; mutating tools must match policy globs; ScriptedModel test patterns), **`paa-pipeline-change`** (journal-before-side-effect D-6 check; protocol frozen at `paa-pipeline/1` — additive-only; docs/modules updates required).

## Baseline (pre-edit, recorded — do not re-derive)

From the P0 campaign's final gate (`docs/agent-ops/archive/20261215-p0-safety-hygiene/gates/gate-final.md`, tree == current main):
- ruff → All checks passed!; mypy → Success in 267 source files
- pytest → 7,443 collected = **7,195 passed / 246 skipped / 2 xfailed / 0 failed**
- conventions 19 green; docssite --check exit 0 (citation-links 4964); `uv lock --check` green
- CI 17/17 on PR #21 head; status block regenerated and green

## Commands

Gate procedure (orchestrator-only): `python -m ruff check src tests` / `python -m mypy src` / `python -m pytest tests/ -q` / `scripts/status.py --check` with `/home/z/my-project/venvs/paa/bin/python` (ruff 0.17.6 / mypy 2.4.1 / pytest 9.2.0). No service containers this session; server-gated suites skip by name; CI's gate (all) is the authority. Focused ledger runs: `pytest tests/ledger -q`, `pytest -m chaos`, `pytest -m requires_graph` (needs env). Subagents: scoped checks only.

## Hotspots (single-writer files)

| File | Writer | Note |
|---|---|---|
| `src/paa/effects/spec.py` + payload schema (TOOL_CALL_* effect ride) | W1-IMPL-01 | schema contract; paa-ledger-event conventions |
| `src/paa/coder/fs_write_tools.py`, `src/paa/coder/journal.py` | W1-IMPL-01 | producer wiring |
| `src/paa/pipelines/{rpc_host.py,sandboxed.py,journal.py}` | W1-IMPL-02 | completion door + effect validation (protocol additive-only) |
| `src/paa/cli/main.py` (rollback section) | W2 owner | rollback UX |
| `README.md` generated status block | ORCH only | `scripts/status.py --write` |
| `docs/modules/*.md` + ADRs | per-domain writer | paa-ledger-event + paa-pipeline-change require doc/ADR updates in the same change |
| COMMS.md / ledger / run folder | ORCH commits | agents append one-liners only |

## Concurrency

Cap **3** parallel agents.

## Push/merge policy (DECISION, logged in COMMS)

Same as P0: orchestrator pushes every green unit (paa-agent-ops; sandbox recycles eat unpushed trees); subagents never push. Merge to main via PR after gate + independent reviews (user's standing "don't stop until done" authorization; A-001 carries over).

## Assumptions

- **A-001:** the operator's "work on next phase don't stop until done" = autonomous-run authorization for this phase; decisions D1 (P1-3) adopts the plan's RECOMMENDED option A (coarse workspace-drift snapshot; `paa rollback --coarse` restores, plain rollback reports unreversed) — owner-confirmable, logged in COMMS.
- **A-002:** scope-out stands: external effects (API calls, MCP tools, messages, migrations) stay reported-not-fixed by design (plan §3).
- **A-003:** the evals-runner belt (P0 deferral) stays out of scope for this run.
- **A-004:** the plan review's P1 verdicts (design sound, test design strongest part, guard-boundary and D1-cost gaps) carry; investigators verify premises against the CURRENT tree (post-P0: record.py refusal +20 lines shifted nothing in effects/coder, but verify).

## Pre-existing uncommitted changes

None expected at campaign open (main synced, clean).
