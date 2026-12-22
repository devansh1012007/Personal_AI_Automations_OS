# Brief W0-INV-08 — Recovery/lifecycle fault matrix (plan item D1, spec §6.3)

## Why
The master spec §6.3 (uploaded at `/home/z/my-project/upload/2026-12-19-paa-master-completion-spec.md`) pins ten fault classes; the audit says "several recovery drills exist" but the complete matrix has no pinned fail-first tests or documented per-fault recovery decisions. Wave 3 (D-list) will implement the matrix; you establish what exists vs missing.

## The ten fault classes (from spec §6.3, verify each)
1. crash during task/workspace preparation
2. partial workspace creation and orphan cleanup
3. retry after authorization or policy changes
4. torn journal/NDJSON tail and interrupted session resume
5. duplicate trigger/redelivery and exactly-once intake effects
6. concurrent recovery sweeps and sweep-lock behavior
7. concurrent workspace writers and rollback
8. provider success followed by lost acknowledgement
9. child-process cancellation and process-tree cleanup
10. restore/import interrupted at every durable boundary

Expected-result discipline: each fault class must state its expected outcome explicitly — resume, refuse, reconcile, compensate, or park for human decision. Unknown outcome must never be converted to failure and blindly retried.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. AGENTS.md testing conventions (chaos tests: "Crash/chaos tests simulate power loss by closing the DB mid-lineage and reopening")
4. Existing drills: `scripts/drill_kill_resume.py`, rg `chaos` tests/, rg `drill|recover|resume|orphan|lease|sweep` src/ tests/

## Task
1. For each of the ten fault classes: find the existing coverage (test files/names, drills, scripts) or absence. Classify: PINNED (fail-first test exists, name it) / PARTIAL (related coverage but not the fault) / MISSING. Evidence: `[VERIFIED path:line]` for each claim.
2. Map the relevant machinery per class: ledger recovery/replay (src/paa/ledger/), workspace prep (runtime/task workspace code — rg `workspace` src/), journal/NDJSON tails (recorder? pipelines call journal — careful: pipelines journal is a different thing), intake/idempotency (ambient triggers, daemon queue — rg `dedup|intake|trigger` src/), recovery sweeps (daemon boot recovery — rg `recover` daemon/), rollback (effects/), child-process cleanup (sandbox/session cancellation — rg `terminate|kill|process_tree` sandbox/), restore (none yet — D2's domain, note the handoff).
3. For each class: the documented recovery decision today (where is it recorded — docstring/board/ADR?) vs what the spec expects; what fail-first test should pin it; estimated write-set (files + tests); complexity (SURFACE/DEEP).
4. Propose the Wave-3 task partitioning for the matrix: group fault classes by write-set so implementers are disjoint (e.g. intake/idempotency cluster vs workspace/rollback cluster vs child-process cluster). Flag cross-domain interactions (rollback + concurrent writers; sweeps + workspace).
5. Out-of-plan discoveries: any fault path you found that the spec does not list (e.g. ledger-stall watchdog behavior — BOARD mentions it; where is it tested?).

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md`. Read-only elsewhere. No commits. Scoped pytest allowed (single test files; record outcomes).

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; this is a Wave-3 planning input — be complete. COMMS ≤6 lines; final message ≤8 lines.
