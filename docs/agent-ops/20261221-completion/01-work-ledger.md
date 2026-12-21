# Work ledger — 20261221-completion (orchestrator-owned; source of truth for resume)

## Plan coverage (audit B/C/D lists → tasks)
| Plan item | Summary | Disposition |
|---|---|---|
| B1 | CI-on-main verification | DONE at preflight (ci run 35783ab6 success 11:36:44Z; PR70 checks green) — recorded in 00-mission; T-104 lands it in BOARD.md |
| B2 | Re-pin CODE_MAP anchors | DONE — T-101 (W1, 8dbe7443; verifier 0 broken) |
| B3 | Docs truth sweep + archive fully-implemented plans | DONE — T-102..T-106 (W1, incl. recovery + improve passes) |
| C1 | Installer→Runtime.build wiring (DEEP) | T-201 (W2, Option A from INV-04) |
| C2 | Gate-row emission for human-gate requests | T-203 (W2, orchestrator-side GateSink) |
| C3 | Bearer channel + cross-restart dedup + O(1) verify | T-202 (W2) |
| C4 | Streamed-usage reconciliation + settle fidelity | settle fix → T-203 (W2); models-side legacy fidelity + D4 → T-307 (W3) |
| C5 | ACP transcript digest + T3 command evidence | orchestrator emit → T-203; adapters/T3 → T-204 (W2) |
| C6 | Crash-window reconciliation (orphan staging sweep) | folded into T-201 (W2) per INV-04 §5 |
| C7 | validate_blocks_for_adapter reachability | DEFER per INV-06 (refusal production-reachable; growth gated on real multimodal use case) |
| D1 | Fault matrix (spec §6.3) | T-301..T-304, T-308 (W3); class 10 → inside T-305 |
| D2 | Backup/export/import/restore | T-305 (W3, opus) |
| D3 | Retention/compaction + bounded growth | T-306 (W3) |
| D4 | Usage/cost truth remainder | T-307 (W3) |
| E* | §8.1/§8.3/§7.x seams | future waves (W4+) — out of this run's scope |

## Tasks
| Task | Domain | Class | Root cause (1 line) | Write-set | Depends on | Wave | Agent | Status |
|---|---|---|---|---|---|---|---|---|
| T-101 | CODE_MAP | SURFACE | rows 7/38 anchored pre-review-fix insertions (3222df41); ~45 refs stale, 15 flagged | docs/agent-ops/CODE_MAP.md | INV-01 | 1 | W1-IMPL-01 | DONE 8dbe7443 (5 INV-01 errors caught pre-apply) |
| T-102 | docs | SURFACE | VISION/ROADMAP drift vs merged code | docs/VISION.md, docs/ROADMAP.md | INV-02 | 1 | W1-RECOVERY-01 (impl crashed; recovered) | DONE 8179c15e (15 hunks audited, 0 reverted) |
| T-103 | docs | SURFACE | stale plan docs not archived; gap register lacks dated addendum | docs/Audit/VISION_GAP_REGISTER.md + git mv 2 plan docs | INV-02 | 1 | W1-IMPL-03 | DONE 3cc923a5+48e3a097+828333a2 |
| T-104 | docs/board | SURFACE | BOARD pre-#70 state; spec lacks completion links | BOARD.md, master spec, interop spec, run-folder records | INV-03 | 1 | W1-IMPL-04 | DONE 8de38b19 (27 SHAs verified) |
| T-105 | citations | SURFACE | archive-move + BOARD shift left stale refs | agent-23 hygiene, ADR-0059..0062, archive README, openrouter probe | REV NEEDs | 1 | W1-IMPL-05 | DONE 05f35b20 (7 citations re-pointed) |
| T-106 | improve | SURFACE | reviewer DO-NOW citations | master spec, gap register, BOARD:360, inventory.json, archive banners | REV-01/02 | 1 | W1-RECOVERY-02 (impr crashed; recovered) | DONE 0e30ebc6 (5 fixed, 3 rejected w/ evidence, 5 deferred w/ reason) |
| T-201 | runtime/marketplace | DEEP | 5 absent components: registry, boundary wiring, digest column, manifest registration, orphan sweep | src/paa/runtime.py, new specialist_registry.py, specialist_installer.py, tests/runtime+tests/marketplace (new files) | INV-04 | 2 | W2-IMPL-01 | DONE 87b86cd0 (28 new tests; 360 scoped green; mypy/ruff clean) |
| T-202 | pipelines | DEEP-ish | bearer channel absent; dedup per-instance; O(n) verify | src/paa/pipelines/{run_tokens.py, journal/client files}, tests/pipelines | INV-05 | 2 | W2-IMPL-02+W2-RECOVERY-03 | DONE 3a882796+cf6f33d1+1ce5c796+a111448a (629 tests green; D-007 resolved: zero production construction sites, host-side acceptance + e2e test) |
| T-203 | agents/orchestrator | DEEP-ish | no gate-row emission; digest field unread; settle reconciles None | src/paa/agents/orchestrator.py ONLY, tests/agents | INV-05/06/07 | 2 | W2-IMPL-03+W2-RECOVERY-04 | DONE d06c71e6+61c5614d+1c300345+d09c5792+c54b4742 (924 tests green) |
| T-204 | agents adapters/thread | SURFACE+ | adapters hard-None digest; T3 unreachable (non-record sandbox path; T1 caps) | adapter files, thread engine, bindings; NOT orchestrator.py | INV-07 | 2 | W2-IMPL-04 | DONE ce31ab1b (916 tests green; 9/13 fail-first reversal proven) |
| T-301 | queue/intake | SURFACE+ | exactly-once pinning on existing queue path | queue/intake files + tests | INV-08 | 3 | W3-IMPL-01 | pending |
| T-302 | ledger/recovery | DEEP-ish | no cross-process sweep lock; concurrent writers untested | src/paa/ledger/recovery.py (single writer), runtime sweep site, tests | INV-08 | 3 | W3-IMPL-02 | pending |
| T-303 | thread | SURFACE | thread worktree orphans never pruned | thread engine files + tests | INV-08 | 3 | W3-IMPL-03 | pending |
| T-304 | policy/retry | SURFACE+ | resume under old grant undocumented/unpinned | policy/mandate files + tests | INV-08 | 3 | W3-IMPL-04 | pending |
| T-305 | backup | DEEP | no import door; export omits blobs/keys/files | new src/paa/backup/*, src/paa/cli/backup.py, cli/main.py registration (single writer in W3), tests/backup | INV-09 | 3 | W3-IMPL-05 | pending |
| T-306 | retention | DEEP-ish | queue rows never deleted; decay archive_writer=None; policy absent | retention module + config.py (single writer) + soak script + tests | INV-10 | 3 | W3-IMPL-06 | pending |
| T-307 | models/usage | DEEP-ish | provenance labels absent; no roll-up; zero-fidelity int path | models/base.py, models/router.py, agents/budget, tests | INV-06 | 3 | W3-IMPL-07 | pending |
| T-308 | docs | SURFACE | fault matrix has no decision register | docs/operations fault-matrix doc | INV-08 + W3 results | 3 | W3-IMPL-08 | pending |

## ORCH decisions (logged)
- D-001: C1 = INV-04 Option A (DB-backed registry at every Runtime.build + boot reconcile sweep inside the registry module). CLI install door DEFERRED (follow-up recorded; acceptance via composition-root-level test).
- D-002: C1 implementer must NOT touch orchestrator.py (single-writer boundary); escalate if wiring seems to require it.
- D-003: C4 split — orchestrator settle fix in T-203 (W2); models-side legacy fidelity + D4 in T-307 (W3).
- D-004: C7 DEFER (INV-06 reasoning: refusal production-reachable; text-only v1 honest; growth gated on real use case).
- D-005: D2 v1 scope per INV-09 with ORCH rulings: telemetry/improvement_* tables EXCLUDED as derived; queue state EXCLUDED; D3 GC interlock = retention checks archive references before deletion (interlock noted in both briefs); postgres backend → export refuses fail-closed in v1 (SQLite-first).
- D-006: audit's wave SHAs (pre-rebase) do not resolve in-repo; cite only in-repo SHAs. CORRECTED 2026-12-21 (W1-REV-02 caught non-ancestor 226963ee + W5 mislabel in the original line; original was ORCH error): the authoritative verified list is the BOARD.md INTEROP-PLATFORM campaign row (W1 f2524f57/6308d045/054a1a3c; W2 4c5b62b0/62fdf5a1; W3 a3626cb1/73c0036a; W4 5debe3ab/41f58ff9/2058008d/bcad1a9b/8cefbbda; W5 0664698f/241d6c59/59186669/4ac713e7; W6 6b72c049/c87cc9af/29b7883b/e9e195eb/a773de7f; W7 20fa8484/8ecc01b4/e7194f7a; merge 35783ab6 — all verified ancestors).
- D-007: RpcPipelineHost production-reachability nuance (INV-05 "zero production callers" vs src/paa/pipelines/sandboxed.py reference) → reviewers must verify precisely; fixes proceed (named debt, disjoint).
- D-008: INV-08 out-of-plan findings (IN_FLIGHT docstring, stall-watchdog daemon wiring, ambient consumer gap, drill CI-wiring, heartbeat fault row) recorded as future items; only zero-risk docstring-level fixes may ride W3 if inside a writer's file-set; no scope creep.
- D-009: pytest full-suite baseline runs in chunks (10-min tool ceiling); recorded in gates/.

## Waves
### Wave 0 — recon (read-only) — CLOSED
- 10 investigators DONE; reports committed; spot-checks passed (runtime seam, settle-None, digest-unread, O(n) loop, CODE_MAP rows).
### Wave 1 — B-list docs — CLOSED 2026-12-21
- WAVE_BASE_SHA: 35783ab6. Agents: W1-IMPL-01..04 + W1-IMPL-05 + W1-RECOVERY-01 (T-102, agent crashed mid-run, work recovered+audited) + W1-RECOVERY-02 (T-106 improve, agent hit 200-turn ceiling, work recovered+audited).
- Outcome: T-101..T-106 all DONE (see Tasks). 2 failures during the wave (1 context-deadline, 1 max-turns) — both handled per failure protocol; no lost work.
- Gate: gates/gate-w1-1.md — conventions 83 green, verifier 0 broken, status --check green; baseline full-suite green pre-implementation (gates/baseline-pytest.md); docs-only wave (no src/tests changes).
- Review: W1-REV-01 + W1-REV-02, both APPROVE-WITH-CHANGES (0 BLOCKER, 2 MAJOR total) → improve pass fixed both MAJORs; delta checked by ORCH. Cycles used: 1/2.
- Residual: CODE_MAP row 7 will re-rot when Wave-2 C1/agents touch orchestrator.py — re-pin scheduled at Wave-2 close (R-W1 ask). Governance gap noted by REV-01 (markdown link targets unchecked anywhere) → future improvement candidate, logged in SUMMARY.
### Wave 2 — C-list — CLOSED 2026-12-21
- WAVE_BASE_SHA: 1644ec40 area (post-wave-1 close). Agents: W2-IMPL-01..04 + recoveries W2-RECOVERY-03/04 (two agents' Task calls hit client-side timeouts AFTER their server-side work committed — all work recovered/audited, none lost).
- Outcome: T-201..T-204 DONE. C1 (registry+digest column+wiring+sweep), C2 (OrchestratorGateSink + host-side acceptance; production emission documented as activating when the run door lands — D-007 resolved: zero production construction sites), C3a/b/c, C4 core (typed usage + settle authority + internal-adapter adoption; zero-release gated), C5 (ACP digest Option A + terminal emit + T3 recorder path + preview caps pinned). C7 stays deferred (D-004).
- Review: W2-REV-01 + W2-TREV-02 (APPROVE-WITH-CHANGES; 3 MAJOR: dormant usage adoption, settle zero-release, sandbox race) → improve pass T-211/212/213 (3 agents: 6bc933d9, a08d1737, d3323270) fixed all three MAJORs + MINORs → delta review W2-REV-03 APPROVE (2 residual MINORs logged: starved-delivery kill label; latent int() bridge edge — pre-existing, COMMS'd). Cycles used: 2/2 (cap reached legitimately: second cycle was the delta check).
- Gate (gates/gate-w2-1.md): ruff clean, mypy 0/306, CODE_MAP verifier 0 broken, conventions green, status --check green (regenerated via script), full pytest 4/4 chunks exit 0.
- Deferrals recorded: TREV R-W2-006 FAILED-row retry gap (pipelines test gap) → future; ACP/command usage provenance adoption → T-307 (W3); recorder-test outcome-assert retirement (NIT) → future; CLI specialist install door (D-001); SpecialistRuntime/TokenLedger construction follow-up.
### Wave 3 — D-list — PLANNED (briefs next)
### Future waves (recorded, out of this run): W4 E-list agent-executable items (§8.1 attention ledger, §8.3 symbol extraction), W5+ conditional seams per spec gates.

## Deferred / open items
- C7 (see D-004); CLI specialist install door (see D-001); ADR-0058 operator confirmation; G1/pilot/Droid/live-vendor-smoke (all operator-gated); INV-08 out-of-plan findings list (D-008).

## Out-of-plan discoveries
- See each INV report's "Out-of-scope findings"; consolidated at summary time.
- D-010: ADR-0060 is the evidence-tier authority (T3 = inside SandboxSession under the recorder); the evals vocabulary disagreement (harnesses.py T1/T2, RecorderCore=T2) is NOT changed this wave — implemented per ADR-0060 with a code-comment + report flag for a future operator ruling.

## Wave-3 close addendum (2026-12-21)
- T-301 DONE b509eb66 (14 fail-first intake pins; no live dedup hole found — honest test-only wave); T-302 DONE 52bf056f (single-flight sweep + requeue dedup + raced-restore, 12 fail-first); T-303 DONE 50e38183 (orphan-worktree prune, 14 tests); T-304 DONE 5701c7b0 (class-3 semantics pinned; grant-posture xfail); T-305 DONE db25c454+214aeec0+3176e871+9a8933b7+a9e2e7f4+f920cbe6+78d83160+293e86b0+c0d1a444 (paa-backup/1 export/import/verify + CLI + 12-cut interruption matrix + clean-machine drill; 81 tests); T-306 DONE 2a69cf7a+68042e99 (retention policy v1 + queue purge + redis dedup + decay archive fix + soak drill; recovered from timeout); T-307 DONE efbc9c3a+88eadca9+720c0ea2+95a44cde (adapter usage adoption + provenance + late/repeated pins); T-309 DONE 961ac406+6044d951 (usage feeder + SUBAGENT_CHILD_USAGE_LATE + grant-posture bound + xfail promoted); T-308 DONE e4ad3d53 (fault-matrix register: 9/10 PINNED, class 1 PARTIAL, heartbeat class noted out-of-plan).
- Improve: T-311 DONE (ea7f4f39..60eb0e21: MAJOR recovery.py rewire + 5 more findings FIXED, 2 LOW deferred); T-312 docs re-pin DONE (committed as 37282749 by ORCH after agent timeout; CODE_MAP/docs-lock/status green).
- Gate: gates/gate-w3-1.md — ruff, mypy 315 files, CODE_MAP, status, conventions, full pytest 4/4 chunks ALL GREEN.
- Failures during wave: 3 Task-call timeouts (T-305, T-306, T-312-improve) — all client-side; server-side work committed (T-305/T-306 recovered+audited; T-312 finalized by ORCH). Zero lost work.
- Open/deferred: class-1 kill-inside-preparation test (future wave); tests/daemon sleep cleanup; bundle-verify.yml retention-days; recorder-test outcome-assert retirement; sweeper per-domain dry-gate nuance (COMMS FINDING); ambient consumer gap (D-008); T-306's ADR/runbook pages for backup (future).
