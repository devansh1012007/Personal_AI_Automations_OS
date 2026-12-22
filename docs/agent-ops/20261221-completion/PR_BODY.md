## Scope

Executes the agent-executable remainder of the PAA Master Completion Specification (per the 2026-12-21 remaining-work audit) in three reviewed waves plus a read-only recon wave. **88 commits**, every wave independently reviewed (code + test lenses), improved, and gated. Run trail: `docs/agent-ops/20261221-completion/` (mission, ledger, briefs, reports, gates, COMMS, SUMMARY).

- **Wave 1 — docs truth (B-list):** CODE_MAP fully re-pinned (15 flagged → the whole rows 7/38 plus 6 drift rows corrected; verifier now 0 broken); VISION/ROADMAP swept against merged code; two fully-implemented plan docs archived; gap-register dated addendum; BOARD environment + closed INTEROP-PLATFORM campaign row (27 in-repo SHAs verified); master/interop spec §5.1–§5.7 completion links with residual→gate mapping; B1 (CI-on-main) recorded.
- **Wave 2 — PR #70 acceptance debt (C-list):** specialist installer wired into `Runtime.build` (DB-backed `SpecialistInstallRegistry`, additive `package_digest` column, durable revocations, fail-closed boundary, boot orphan sweep — C6); `OrchestratorGateSink` (package human-gates now land `AWAITING_HUMAN_ATTESTATION` operator rows, replay-safe); pipeline RPC residuals (bearer delivery channel, journal-fold cross-restart idempotency, O(1) bearer-indexed verify); settlement reads typed attested usage (zero-release gated on the typed field); ACP transcript digest (streaming sha256) + terminal-row additive keys; T3 recorder-mediated command evidence + preview-cap pins; sandbox close-race root-fixed.
- **Wave 3 — recovery & lifecycle (D-list, spec Phase 3):** single-flight boot sweep (+ redis re-sweep dedup); thread orphan-worktree prune; intake exactly-once pinning; mandate retry-after-policy-change semantics + grant-posture bound; **`paa-backup/1` portable export/import/verify with the 12-cut interruption matrix, clean-machine restore drill, no-secrets negatives, Postgres fail-closed refusal, specialist state carried**; retention lifecycle (queue purge done/dead, decay-eviction archive fix, recovery_marks bounds, runtime.log rotation, bounded-growth soak drill; **ledger never pruned — proven by a DELETE-map re-run**); usage/cost truth completion (provenance-labelled usage across all three adapters, runtime feeder, `SUBAGENT_CHILD_USAGE_LATE`, malformed/late/repeated pins).

## Tests

- Full gate green on the branch: `ruff check src tests`, `mypy src` (315 files), `scripts/verify_code_map_refs.py` (0 broken), `scripts/status.py --check`, `tests/conventions` (83), and the full pytest suite (4 chunks, exit 0 each; 9,645 tests in the generated README block).
- ~120 new fail-first tests across the waves (reversal probes documented in the per-wave reports); interruption matrix (12 cuts) and clean-machine restore drill in `tests/backup/`; fault-matrix register at `docs/operations/2026-12-21-fault-matrix.md`: **9/10 fault classes PINNED, class 1 honest PARTIAL**.

## Limitations & deferrals (honest)

- The RPC host still has **no production construction site** (verified D-007): the C2 operator-row emission is wired and tested end-to-end and activates when the run door lands.
- Deferred with gates: C7 (needs a real multimodal use case); CLI specialist install door; `SpecialistRuntime`/`TokenLedger` construction; postgres sync read model; fault-class 1 kill-inside-preparation test. All operator-gated items (G1, ADR-0058, Docker host, Droid, pilot) untouched.
- Residual risk: retention GC interlock verified in drills, not on a multi-week deployment; class-1 fault unpinned. Full lists: SUMMARY.md "Deferred / open items".

## Evidence

- Per-wave gates: `docs/agent-ops/20261221-completion/gates/` (baseline + w1/w2/w3).
- Reviews: independent code + test reviewers per wave, improvement pass per wave, delta reviews, and a final cross-wave integration review (1 BLOCKER + 1 MAJOR found and **fixed** — see `reports/final/`).
- Run summary: `docs/agent-ops/20261221-completion/SUMMARY.md`.

## Post-run integration & final CI evidence

Main advanced mid-run (another session's PR #72 post-interop marketplace fixes + PR #77 docs truth-sweep). Integrated into this branch (merge `236007cc`, integration report: `docs/agent-ops/20261221-completion/reports/final/INT-01-T-402.md`): 15 conflicts resolved semantically — both sides' behavior survives (PR #72's new tests pass by name in the merged tree; 1996 collected, 0 failed in the merged area). Full local gate re-run post-merge: ruff clean, mypy (315 files), CODE_MAP 0 broken, conventions green, status green, full pytest in 4 chunks exit 0.

CI: the `pull_request` trigger did not fire for this PR (GitHub-side; noted honestly), so the full matrix was dispatched on the exact branch heads via `workflow_dispatch`: pre-merge head `aeaeeaa9` (run 50903125988 — all 9 jobs success) and the final merged head `6f75f8c4` (run 50914178971 — **all 9 jobs success**: gate minimal/dev/all, coverage floor 84, status --check, packaging, pip-audit, embed separation, ChatApp lifecycle).
