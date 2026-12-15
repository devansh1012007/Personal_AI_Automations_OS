# 00-mission.md — run 20261215-p0-safety-hygiene (orchestrator-owned)

- **Run id:** `20261215-p0-safety-hygiene`
- **Branch:** `ops/20261215-p0-safety-hygiene` (orchestrator creates; agents never switch branches)
- **BASE_SHA:** `1b534b6` (= `origin/main` at campaign open, 2026-12-15)
- **Adopted plan:** `docs/plans/2026-12-15-paa-next-phases.md` — this run executes **Phase 0 (items P-001..P-008) only**. Phases 1–7 are later runs.
- **Repo skills in force:** `.opencode/skills/paa-agent-ops`, `paa-quality-gate`, `paa-docs-and-adr` (read them; they are binding).

## Baseline (pre-edit, recorded — do not re-derive)

Board-recorded gate on the pre-edit tree (2026-12-15, AGENTS.md Environment section):
- `ruff check src tests` → All checks passed!
- `mypy src` → Success: no issues found in 267 source files
- `pytest tests/ -q` → 7,353 collected = 7,105 passed / 246 skipped / 2 xfailed / 0 failed, exit 0
- `scripts/status.py --check` → "README.md block matches the generated block"
- CI: 17/17 jobs green on PRs #16/#17.

## Commands (gate procedure; venv is OUTSIDE the repo in this sandbox)

Use `/home/z/my-project/venvs/paa/bin/python -m <tool>` (ruff 0.17.6 / mypy 2.4.1 / pytest 9.2.0 — the versions CI resolves). No service containers this session: server-gated suites skip by name; CI's gate (all) job is the authority for those paths. Full gate runs are ORCHESTRATOR-only; subagents run scoped checks only.

## Hotspots (single-writer files)

| File | Single writer | Note |
|---|---|---|
| `AGENTS.md` | W2-IMPL-01 (board move) | quoted by path:line elsewhere; citation lock applies; orchestrator appends the campaign row BEFORE W2 starts |
| `tests/conventions/test_docs_references.py` (incl. `PINNED_ANCHORS`) | W2-IMPL-01 | citation-lock owner |
| `uv.lock` (new) | W2-IMPL-02 | lockfile owner |
| `.github/workflows/ci.yml` | W2-IMPL-02 | install-shape owner |
| `COMMS.md`, `01-work-ledger.md`, run-folder docs | orchestrator (commits) | agents append COMMS lines only |
| `docs/plans/2026-12-15-paa-next-phases.md` | orchestrator | plan + review appendix |

## Concurrency

Cap **3** parallel agents (2-core host).

## Push/merge policy (DECISION, logged in COMMS)

Orchestrator pushes every green unit to `ops/20261215-p0-safety-hygiene` immediately (paa-agent-ops rule; the sandbox already lost a working tree once this session — pushed work survives). Subagents NEVER push/fetch/pull. Merge to `main` via PR after gate + independent reviews, per the established campaign pattern (user's standing "default is done" authorization).

## Assumptions

- **A-001:** The user's standing instructions ("start working … don't stop … default is done") constitute autonomous-run authorization; the wave skill's user-approval checkpoint is satisfied by DECISION lines in COMMS.md instead of a pause.
- **A-002:** Merging P0 to `main` via PR after green gate + independent review matches the user's established campaign pattern (PRs #8–#20 were all merged under the same mandate).
- **A-003:** The outside-repo venv (`/home/z/my-project/venvs/paa`) is an acceptable gate runner — same tool versions as CI (recorded in the board's Environment section).
- **A-004:** `.coverage` IS tracked at the baseline (`git ls-files .coverage` lists it; check-ignore silent) — the adopted plan's §0.2 correction-of-the-correction is itself corrected; the untrack stays in T-102.

## Pre-existing uncommitted changes

None (tree clean at `1b534b6`).
