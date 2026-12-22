# Brief W0-INV-03 — Docs truth sweep: BOARD.md + master-spec completion links + interop run records (plan item B3, part 2)

## Why
The coordination board (docs/agent-ops/BOARD.md) still carries pre-#70 environment state ("current main is d7e1781 (verified 2026-12-18)") and the PR #70 campaign rows must be reconciled to the merge. The master completion spec and interop sub-spec need completion links (§8.4: "link each completed item to its implementation evidence and each deferred item to its gate"). The interop run folder (docs/agent-ops/20261218-interop-platform-pr/) holds 00_MASTER_PLAN/PROGRESS/PR_BODY records that must reflect the merged state.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. `docs/agent-ops/BOARD.md` (whole file; note the register's own rules at the top)
4. `/home/z/my-project/upload/REMAINING-WORK-AUDIT-20261221.md` §2 and §5 (status table — hypotheses to verify)

## Task
1. BOARD.md: enumerate rows that PR #70's merge makes stale (environment section rows — main is now 35783ab6; live rows vs archived; the "PR #70 open" statuses anywhere). Produce the exact minimal edit list: old row text → new row text, with evidence (merge commit 35783ab6, CI run for main 2026-12-21T11:36:44Z success, PR #70 checks green). Follow the register's own conventions ("a row that says verified must name its evidence").
2. `docs/plans/2026-12-19-paa-master-completion-spec.md` (if present in repo) and `docs/plans/2026-12-19-interop-platform-completion-spec.md`: for §5.1–§5.7 workstreams, add completion links (PR #70 waves: W1 44ffe564 delegated authority; W2 eff14b40 external dispatch; W3 ef3e4d1c pipeline RPC; W4 e13e8878 specialist packages; W5 12088ee9 provider discovery; W6 a773de7f typed multimodal; W7 conformance) and per-workstream residual-debt links. Verify each wave SHA exists in git log before citing.
3. Interop run folder: check `docs/agent-ops/20261218-interop-platform-pr/` (00_MASTER_PLAN.md, PROGRESS.md, PR_BODY.md) — does its state record the merge (head ec78ab40 merged as 35783ab6)? List edits needed to mark the campaign closed/merged.
4. ADRs: verify ADR-0058 and ADR-0059 exist (docs/adr/0058…, 0059…); their status fields vs the proposed/confirmed state (ADR-0058 remains proposed — operator-gated; record that accurately, do NOT mark confirmed).
5. Also verify: does any doc anywhere claim G1/pilot/evidence items are done? (They are not — flag any such claim.)

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-03-board-spec.md`. Read-only elsewhere. No commits.

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; COMMS ≤6 lines; final message ≤8 lines.
