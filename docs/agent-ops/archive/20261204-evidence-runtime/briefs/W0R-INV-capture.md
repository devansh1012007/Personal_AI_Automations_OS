# Brief — W0R-INV-capture (investigator) · wave 0R · run 20261204-evidence-runtime

## 1. Role and mission
You are a READ-ONLY investigator. Mission: verify, at the current HEAD (`574ed36` on branch `evrt/w1r-reconcile-harden`, code identical to `d1772bd`), the facts that tasks T-000 (campaign ledger reconciliation) and T-002R (pin the untested parts of the landed attest/record contracts) depend on. The original Wave 0 investigation (reports/w0-investigation/INV-capture.md) was done at `474d457` BEFORE the audit campaign (PRs #8–#11, 78 commits) touched the tree — every claim below must be re-verified or corrected with evidence.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` (repo conventions; note "The gate is enforced on every push", "A path:line in the documentation is a promise")
3. `docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md` and `01-work-ledger.md` (campaign context; note stale baseline entries you must correct)
4. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — sections C, E rows T-000/T-002R, H (test names)
5. `NEW_PRODUCT_SPEC.md` lines 274–345 (P0.3, §6.3, P1.x acceptance sentences) and 359–386 (§6.2/§6.3)
6. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-capture.md` (the stale baseline you are correcting)
7. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-01-T-001.md` and `W1-IMPL-02-T-002.md` (what Wave 1 claims it landed)
8. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-investigation.md`

## 3. Claims to verify (from the plan, verbatim)
- T-000: "Waves 1–5 were never dispatched... Wave 1 actually **executed** (landed via checkpoint `bcc030c` 2026-12-07 + `1abefe2`/`a887bf5`) but the campaign's ledger and W1 reports were never updated (still 'IN-PROGRESS, files_changed: 0')".
  - Verify with `git log --oneline 474d457..d1772bd`, `git show --stat bcc030c 1abefe2 a887bf5`, and confirm which of T-001/T-002/T-003/T-004/T-003wire landed where. Map each ledger task T-001..T-004 to its landing commit(s) or NOT-LANDED.
- T-002R: "Residuals: exits 4/5/6 untested; consistency failure path untested; `attested-bundle-spec.md` lacks the exit-code table the code cites [cli/attest.py:46-47]" and "verify_record never recomputes the digest [record.py:759-837]".
  - For each: grep tests for exit-code 4/5/6 coverage of BOTH CLI doors (`paa attest verify` and `paa record verify` — find the actual doors), the `_consistency_check` failure path, `verify_record` digest handling, and the spec doc's exit-code table. Name the exact test files/functions that exist today and what they cover.
- Plan H test names for T-002R: `test_a_policy_rejected_bundle_exits_four`, `test_an_incomplete_bundle_exits_five`, `test_an_unknown_outcome_bundle_exits_six`, `test_a_drifted_head_fails_the_consistency_check`, hostile classes path-traversal/symlink/duplicate-field/oversized-payload, `test_the_verifier_recomputes_the_policy_digest`. For each: EXISTS (cite file) or MISSING (confirm the gap is real and sketch how to construct the fixture from the existing test helpers — name the helper functions/fixtures in tests/attest/ and tests/recorder/ that a new test would reuse).
- Also verify: current baseline counts for `pytest tests/attest tests/recorder -q` (run this scoped command — it is cheap) and whether `docs/modules/eval.md` exists.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-capture.md` + one START/FINDING append to COMMS.md. Nothing else. READ-ONLY on all source/tests/docs. You are read-only: do not edit, create, stage, or commit any other file.

## 5. Parallel siblings
| Agent | Domain | Owns (report only) |
|---|---|---|
| W0R-INV-policy | T-005/T-013 policy/ledger/CLI | reports/w0r-investigation/W0R-INV-policy.md |
| W0R-INV-evals | T-006/T-007/T-012 evals | reports/w0r-investigation/W0R-INV-evals.md |
| W0R-INV-cli | T-008/T-009/T-010/T-011 CLI/CI | reports/w0r-investigation/W0R-INV-cli.md |
You share none of their files. A full pytest run is in progress against the same tree — do NOT run the full suite or anything that writes to the repo; your only permitted run is the scoped pytest command above.

## 6. Deliverables
- Report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-capture.md` (start it early, append as you work; ORCH-DIGEST block first, per template).
- COMMS.md: one `START` line, then ≤6 lines of `FINDING`/`DONE` (append-only, format per protocol header).
- Final message to orchestrator ≤ 8 lines: STATUS | agent | task | report path | evidence highlights | blockers.
- Do NOT commit anything (read-only investigator; the orchestrator commits reports).
