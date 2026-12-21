# SUMMARY — 20261221-completion

- **Run:** 2026-12-21, branch `ops/20261221-completion` (BASE: main @ 35783ab6), 4 phases: recon (Wave 0) + Wave 1 (B-list) + Wave 2 (C-list) + Wave 3 (D-list).
- **Headline:** the agent-executable remainder of the master completion spec per the 2026-12-21 audit is done: docs truth restored; PR #70's named acceptance debt closed; Phase-3 recovery/lifecycle implemented and pinned. Full gate green on the branch (ruff, mypy 315 files, CODE_MAP 0, status, conventions, full pytest in 4 chunks — all exit 0; 9,645 tests in the generated README block).

## Coverage table (audit items → tasks → status → key commits)

| Item | Status | Evidence |
|---|---|---|
| B1 CI-on-main | DONE (preflight; recorded in BOARD) | ci run 35783ab6 success 11:36:44Z |
| B2 CODE_MAP re-pin | DONE | 8dbe7443 (verifier 15→0) |
| B3 docs truth + archives | DONE | 8179c15e, 3cc923a5+48e3a097, 8de38b19, 05f35b20, 0e30ebc6 |
| C1 installer→Runtime.build | DONE | 87b86cd0 (registry + digest column + wiring + sweep); see Spotlight |
| C2 gate-row emission | DONE | d06c71e6 (OrchestratorGateSink) + a111448a (host-side; D-007: no production construction site exists — emission activates when the RPC run door lands; honest) |
| C3 bearer/dedup/O(1) | DONE | 3a882796 + cf6f33d1 + 1ce5c796 + a111448a |
| C4 attested-usage settlement | DONE | c54b4742 + a08d1737 (typed usage; internal adapter adoption; zero-release gated; ACP/command adoption → T-307 done) |
| C5 ACP digest + T3 | DONE | ce31ab1b + 61c5614d (+ record keys a08d1737) |
| C6 crash-window reconcile | DONE | inside 87b86cd0 (registry boot sweep) |
| C7 validate_blocks reachability | DEFERRED (D-004) | INV-06: refusal production-reachable; gated on real multimodal use case |
| D1 fault matrix | DONE — 9/10 PINNED, class 1 honest PARTIAL | b509eb66, 52bf056f, 50e38183, 5701c7b0, 6044d951; register docs/operations/2026-12-21-fault-matrix.md (e4ad3d53, refreshed f43f5b04) |
| D2 backup/export/import/restore | DONE | db25c454, 3176e871, 214aeec0, 9a8933b7, a9e2e7f4, f920cbe6, 78d83160, f43f5b04; see Spotlight |
| D3 retention/compaction | DONE | 2a69cf7a + 68042e99 + ea7f4f39 (ledger never pruned — DELETE-map re-run proves zero ledger deletes) |
| D4 usage/cost truth | DONE | efbc9c3a, 88eadca9, 720c0ea2, 95a44cde, 961ac406 |
| E-list (§8.1/§8.3/§7.x) | future waves (W4+) | per spec gates; recorded in ledger |

## Changes by domain
- **Docs truth (W1):** CODE_MAP fully re-pinned (not just the 15 flagged — rows 7/38 wholesale + 6 drift rows); VISION (6 edits) + ROADMAP (9) swept; 2 fully-implemented plan docs archived to docs/plans/archive/; gap-register dated addendum; BOARD environment + INTEROP-PLATFORM campaign row with 27 verified in-repo SHAs; master/interop spec completion links with residual→gate mapping.
- **Interop acceptance debt (W2):** DB-backed SpecialistInstallRegistry wired at every Runtime.build behind the fail-closed package_trust_boundary (+ package_digest column, durable revocations, orphan sweep); OrchestratorGateSink (package gates land AWAITING_HUMAN_ATTESTATION operator rows, replay-safe); pipeline RPC: bearer env-var channel, journal-fold cross-restart idempotency, O(1) bearer-indexed verify; settlement reads typed attested usage (zero-release gated); ACP transcript digest (streaming sha256 over canonical frames) + terminal-row additive keys; T3 recorder-mediated command evidence + preview-cap pins; sandbox close-race root-fixed (bounded shielded wait).
- **Recovery/lifecycle (W3):** single-flight boot sweep (+ redis re-sweep dedup rewire); thread orphan-worktree prune; intake exactly-once pinning; mandate retry-after-policy-change semantics + grant-posture bound (xfail promoted); `paa-backup/1` export/import/verify CLI with 12-cut interruption matrix + clean-machine restore drill + specialist state carried; retention lifecycle (queue purge, decay archive fix, recovery_marks bounds, log rotation, soak drill with bounded-growth numbers); usage feeder + SUBAGENT_CHILD_USAGE_LATE + provenance-labelled adoption across all three adapters.

## Deep-Dive Spotlight
1. **C1 — installer wiring (INV-04 Option A):** DB-backed registry over the existing evidence table (additive package_digest column; module-owned revocations table; ArtifactDigestBoundary over staged trees), wired as `_wire_specialists` in Runtime.build → one composition-root edit covers every door (CLI/API/daemon/chat/ACP/MCP/coder/TUI); manifest rows projected via the existing SubagentRegistry.register; C6 orphan sweep rides the registry, degrade-never-raise. Alternatives rejected: ledger-event registry (two truths), filesystem-manifest (self-attesting trust), installer-as-registry (conflates install-time/run-time). Follow-ups deferred: CLI install door, SpecialistRuntime/TokenLedger construction, postgres sync read model.
2. **D2 — paa-backup/1 (INV-09 + D-005):** directory format (manifest + per-table JSONL + blobs + files + rebuild instructions); SQLite backup-API snapshot cut; import with verify-before-write + flock + O_EXCL journal, idempotent at every durable boundary; secrets never bundled (negative-tested); Postgres refuses fail-closed v1; telemetry/queue excluded as derived (D-005); specialist install state added in the final pass after the FINAL review caught the cross-wave miss (R-FIN-002) with a real install→export→wipe→import round-trip test.

## Verification evidence
- Baseline (pre-change): ruff/mypy(305)/status/codemap-15-broken/pytest 4 chunks exit 0. Final: ruff clean, mypy 0/315, CODE_MAP 0 broken, status matches, conventions green, full pytest 4/4 chunks exit 0 (records: gates/baseline-pytest.md, gate-w1/w2/w3-1.md).
- Every wave: 2 independent reviewers (code + tests) → improvement pass → delta/final review. All BLOCKER/MAJOR findings fixed or explicitly deferred with reasons; the FINAL review verdict after fixes: SHIP-WITH-FIXES→fixed (R-FIN-001 committed, R-FIN-002/003/004 landed in f43f5b04).

## Review findings & dispositions (selected)
- W2: sandbox close race (root-fixed with fail-first probe), settle zero-release (gated), dormant usage adoption (closed by adapter adoption). W3: recovery rewire NEED (fixed ea7f4f39), GC-interlock drill claim (made true), lease-takeover test (landed). FINAL: uncommitted anchors (fixed), specialist-state backup gap (fixed).
- All dispositions with evidence live in the review reports (reports/w*-review/, reports/final/) and the improve reports.

## Deferred / open items (with gates)
- C7 (real multimodal use case); CLI specialist install door; SpecialistRuntime/TokenLedger construction; postgres sync read model; fault-class 1 kill-inside-preparation test; tests/daemon sleep cleanup; bundle-verify.yml retention-days; recorder-test outcome-assert retirement; sweeper per-domain dry-gate nuance (COMMS FINDING); ambient consumer gap (D-008, out-of-plan); CODE_MAP soft-stale run-trail refs (next map refresh). All operator-gated items untouched: G1 target selection, ADR-0058 defaults, Docker live-server host, Droid credential, pilot recruitment, token rotation (recommended — the PAT was shared in chat).

## Out-of-plan discoveries
- 11th fault class (sandbox heartbeat death); ledger-stall watchdog not daemon-wired (INV-08); ambient producer has no production consumer; markdown link targets unchecked anywhere (governance gap, W1-REV-01); InvocationUsage/TurnUsage parallel vocab (documented acceptable); three chunked-sha256 helper copies (consolidation candidate).

## Risks & rollout notes
- No migrations required (all schema changes additive on module-owned tables; ledger payload keys additive; old rows replay unchanged). No config changes required (RetentionSettings defaults documented). New CLI doors: `paa backup export|import|verify`. The RPC host still has no production construction site (C2 emission honestly conditional). Residual risk: class-1 fault unpinned; retention GC interlock verified in drills, not yet on a real multi-week deployment.

## How to review this branch
- `git diff main...ops/20261221-completion -- src/ tests/` for code; per-wave reports under docs/agent-ops/20261221-completion/reports/; gates under .../gates/; the fault-matrix register at docs/operations/2026-12-21-fault-matrix.md; the run ledger at .../01-work-ledger.md.

## Agent roster
- Wave 0 (10): INV-01..INV-10 (reports/w0-investigation/).
- Wave 1 (7): IMPL-01..05, RECOVERY-01/02. Wave 2 (9): IMPL-01..04, RECOVERY-03/04, IMPR-01..03, REV-01/02/03+TREV-02. Wave 3 (12): IMPL-01..09, RECOVERY-05/06, IMPR-01/02, REV-01+TREV-02+IMPL-08. Final: FINAL-reviewer, FIN-IMPR-01. ~40 sub-agents total; 5 agent-level tool timeouts occurred — all client-side, zero lost work (recoveries audited every partial diff; one 200-turn ceiling).

## Post-run integration (2026-12-21, final phase)
Main advanced during the run (PR #72 post-interop marketplace fixes + PR #77 a parallel session's docs truth-sweep). Integration agent INT-01 merged origin/main (6eb89d0c) into this branch (merge 236007cc): 15 conflicts resolved semantically — both sides' behavior survives (PR #72's registry-rollback/declined-registry/pre-launch-refusal tests pass by name next to this run's suites; 1996 collected, 0 failed in the merged area). Full gate re-run post-merge: ruff clean, mypy 315 files, CODE_MAP 0 broken, conventions green, status green, full pytest 4/4 chunks exit 0. Reports: reports/final/INT-01-T-402.md. CI was dispatched on the pre-merge head (run 50903125988, all 9 jobs success) and re-dispatched on the merged head (recorded below at final gate check).
