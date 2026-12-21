# Brief W1-IMPL-04 — BOARD.md reconciliation + master-spec completion links (Task T-104, plan items B1-record + B3-part3)

## Why
BOARD.md still carries pre-#70 state ("current main is d7e1781 verified 2026-12-18" at BOARD.md:15). The master completion spec and interop sub-spec need completion links per §8.4, the interop run records need the merged state, and B1 (CI-on-main) evidence must be recorded in the board's environment section.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-03-board-spec.md` — IN FULL; it contains the exact minimal edit lists for BOARD.md, the master spec §5.1–§5.7 completion links with residual→gate mapping, the interop spec header/§2.3 edits, and the run-folder corrections; verify each proposed edit against reality before applying (reports are hypotheses)
3. `docs/agent-ops/BOARD.md` preamble — the register's own rules ("a row that says verified must name its evidence")

## Task
1. BOARD.md environment section: update stale rows — main is now `35783ab6` (PR #70 merge, 2026-12-21); record B1 evidence: full `ci` run on main for 35783ab6 completed success at 2026-12-21T11:36:44Z, `bundle-verify-required` success (multiple runs, latest 12:50:27Z), PR #70 checks all green (gate minimal/dev/all, coverage floor 84, status, packaging, pip-audit, embed separation, ChatApp lifecycle, bundle-verify; `bundle-verify (trusted)` skipping by design). Name the evidence the way the register demands.
2. BOARD.md: add the closed-campaign row for the PR #70 interop campaign (per INV-03's proposed row; verify in-repo SHAs with `git merge-base --is-ancestor <sha> HEAD` — D-006: in-repo anchors only, e.g. W1 6308d045, W2 4c5b62b0+62fdf5a1, W3 73c0036a, W4 2058008d/bcad1a9b/8cefbbda, W5 054a1a3c, merge 35783ab6).
3. `docs/plans/2026-12-19-paa-master-completion-spec.md`: per INV-03's list, add completion links to §5.1–§5.7 rows and the residual→gate mapping for C1–C7 (C1/C2/C3/C4-partial/C5/C6 land in THIS run's Waves 2–3; C7 deferred with its gate; operator items stay gated — do NOT mark G1/pilot/ADR-0058 done). Keep edits truthful and minimal.
4. `docs/plans/2026-12-19-interop-platform-completion-spec.md`: header/§2.3 edits per INV-03 (merged-state header note).
5. Interop run records: `docs/agent-ops/20261218-interop-platform-pr/` — apply INV-03's corrections (PR_BODY.md:86 "every reference verifies" is false at head — 15 broken refs; PR_BODY.md and README.md merged-state notes). Verify each edit before applying.
6. Self-verify: `.venv/bin/python -m pytest tests/conventions -q` green; `.venv/bin/python scripts/status.py --check` green.
7. Commit with explicit paths + trailers (Task: T-104, Agent: W1-IMPL-04, Wave: 1, Report: <path>).

## Ownership
WRITE-SET: `docs/agent-ops/BOARD.md`, `docs/plans/2026-12-19-paa-master-completion-spec.md`, `docs/plans/2026-12-19-interop-platform-completion-spec.md`, `docs/agent-ops/20261218-interop-platform-pr/**` + your report `docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-04-T-104.md`. FORBIDDEN: VISION/ROADMAP/gap-register/archived-plan-docs (siblings own those), CODE_MAP.md, README.md.

## Acceptance
- BOARD.md rows current with named evidence; campaign row added
- spec completion links truthful, in-repo SHAs verified ancestors
- tests/conventions + status --check green
- commit + report with ORCH-DIGEST; final message ≤8 lines
