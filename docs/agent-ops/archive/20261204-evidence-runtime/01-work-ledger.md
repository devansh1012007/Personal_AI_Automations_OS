# Work ledger — 20261204-evidence-runtime (orchestrator-owned; source of truth for resume)

## Plan coverage (NEW_PRODUCT_SPEC.md)
| Plan item | Summary | Disposition |
|---|---|---|
| P0.1 | Golden-path run capture (record→observe→verify, T1/T2 distinct, crash/unknown) | T-001 (W1) |
| P0.2 | First-party harness support (1–2 real harnesses, adapter contract) | T-006 (W2) |
| P0.3 | Verifier contract + reviewer output (offline, JSON, exit codes, hostile-archive tests) | T-002 (W1) |
| P0.4 | Policy profiles that map to actual enforcement (read_only/workspace_write/ask_on_sensitive/ci_verify_only) | T-005 (W2) |
| P0.5 | Real-harness evaluation (extend evals, adversarial tasks, no LLM judge) | T-007 (W2) |
| P0.6 | Security & capability truth in diagnostics (doctor: real sandbox, network posture, named limitations) | T-004 (W1) |
| P1.1 | GitHub Action (verify bundle, trust config, fail closed, no merge) | T-011 (W4) |
| P1.2 | Repository policy file (.paa/policy.yaml, schema-validated, refuse unknown) | T-013 (W5, DEFERRED) |
| P1.3 | Reviewer report format (text + JSON schema + Markdown) | T-009 (W3) |
| P1.4 | Independent review stage (2nd harness/analyzer inspects final diff) | T-010 (W4) |
| P1.5 | Evidence quality & cost metrics | T-003 (W1) + T-012 (W4) |
| §6 | Operator experience (first-run, 11-item summary, 6 report states) | §6.3=T-002, §6.2/§6.1=T-008 (W3) |
| §10 | Product acceptance criteria (pilot-gated) | operator-gated |
| §11 | Open decisions requiring an owner | recorded, not settled by agents |

## Tasks
| Task | Plan items | Domain | Class | Root cause (1 line) | Write-set | Contract-set | Depends on | Conflicts | Wave |
|---|---|---|---|---|---|---|---|---|---|
| T-001 | P0.1 | recorder | SURFACE | T2 events lack call_id; no standalone policy_digest (additive within /1) | recorder/{proxy,record}.py, tests/recorder/*, record-format.md | paa-record/1 additive | none | none | 1 |
| T-002 | P0.3+§6.3 | attest/verify | SURFACE (keystone) | exit codes 0/1/2 only; no §6.3 state; green-badge-hides-T1 PRESENT; no test→diff consistency; 2 hostile tests missing | attest/verify.py, cli/attest.py, tests/attest/*, attested-bundle-spec.md | exit-code + §6.3 state (SHARED) | none | defines contract for T-008/009/010/011 | 1 |
| T-003 | P1.5 quality | evals | SURFACE | summary.quality 4 metrics absent | evals/scoring.py, tests/evals/* | summary.quality additive | none | none | 1 |
| T-004 | P0.6 | sandbox+doctor | SURFACE-MED | doctor omits network row + named scanner/proxy/key/adapter limitations | sandbox/base.py, sandbox/*_backend.py, cli/main.py (doctor) | describe() keys additive | none | sole cli/main writer W1 | 1 |
| T-005 | P0.4 | policy | DEEP | 4 profile names 0 enforcement points; only PermissionMode; POLICY_* lack profile/digest/target/source | ledger/profiles.py(new), core/types.py, config.py, cli/main.py | PermissionMode, _MODE_GRANTS, Scope | none | sole cli/main writer W2 | 2 |
| T-006 | P0.2 | evals/harness | DEEP | no real adapter; scripted fakes only; no version_range/evidence_tier; no opt-in test | evals/harnesses.py, evals/harnesses/, docs/modules/eval.md | HarnessAdapter additive | none | evals split W2 | 2 |
| T-007 | P0.5 | evals | DEEP | cannot pin model/provider/system; 2 adversarial tasks missing | evals/{tasks,runner,scoring}.py, tests/evals/* | measured.* additive (excluded from hash) | T-006 | evals split W2 | 2 |
| T-008 | §6.2+§6.1 | report+cli | SURFACE | no 11-item summary renderer; first-run incomplete | report module(new), cli/main.py, init_wizard.py, tests | consumes §6.3 state | T-002 | sole cli/main writer W3 | 3 |
| T-009 | P1.3 | report | DEEP | no stable JSON schema; only producer-side Markdown | report schema/render module(new), tests | paa-report/1 versioned | T-002, T-008 | report shared W3 | 3 |
| T-010 | P1.4 | review | DEEP | no independent analyzer review stage over final diff | review module(new), cli/main.py (review door), tests | paa-review/1 artifact | T-002, T-006 | sole cli/main writer W4 | 4 |
| T-011 | P1.1 | ci | DEEP | no GitHub Action (only doc template) | .github/actions/, docs | consumes P1.3 + §6.3 | T-009, T-002 | none | 4 |
| T-012 | P1.5 tail | evals | DEEP | false_blocks (needs P0.4) + review_time (needs P1.4) absent | evals/scoring.py, tests | summary.quality additive | T-005, T-010 | evals | 4 |
| T-013 | P1.2 | policy | DEEP (DEFERRED) | no .paa/policy.yaml loader; spec gates on P0.4 | ledger/repo_policy.py(new), .paa/policy.yaml, docs | strict schema extra=forbid | T-005 | none | 5 |

## Task status (T-000 reconciliation, 2026-12-13)
Reconciled against git at `574ed36` by Wave 0R (evidence: reports/w0r-investigation/W0R-INV-capture.md §T-000):
- **T-001 DONE** — landed via checkpoint `bcc030c` (2026-12-07); report postscripted.
- **T-002 DONE (code) / PARTIAL (tests)** — landed via `bcc030c`; Wave 0R proved its traversal/symlink/exit-4-5-6 test claims FALSE → residuals closed by **T-002R (W1R)**.
- **T-003 DONE** — computation via `1abefe2`, runner wire via `a887bf5`; the W1 NEED is SATISFIED; tail metrics are T-012 (W4).
- **T-004 DONE** — landed via `bcc030c`; report postscripted.
- **T-005/T-006/T-007/T-008/T-009/T-010/T-011/T-012 NOT-LANDED** — verified still open at `574ed36` (profiles 0 enforcement; adapter fields absent; no report module; no review module; no Action).
- Audit campaign PRs #8–#11 (2026-12-09..12) landed 98 commits of hardening in between (plan §C said "78 commits" — corrected here).

## Conflict analysis (Phase 2)
- **C2 write-contract (keystone):** exit-code + §6.3 state vocabulary produced by T-002, consumed by T-008/T-009/T-010/T-011. Resolution: T-002 lands Wave 1 and DEFINES it; downstream consumes. No in-wave C2.
- **C1/C6 hotspot cli/main.py:** T-004 (W1 doctor), T-005 (W2 mode/profile), T-008 (W3 summary/first-run), T-010 (W4 review door). Resolution: **exactly one cli/main.py writer per wave**, sequenced across waves. Others build logic in NEW modules, post NEED for wiring.
- **C1 hotspot core/types.py:** only T-005 (W2). No in-wave conflict.
- **C1 hotspot evals/:** T-003 (W1) → T-006+T-007 (W2, split files) → T-012 (W4). Sequential waves; W2 split confirmed at pre-dispatch.
- **C4 ordering:** P0.4(T-005)→P1.2(T-013); P0.2(T-006)→P0.5(T-007); P0.2(T-006)→P1.4(T-010); §6.3(T-002)→§6.2(T-008)→P1.3(T-009)→P1.1(T-011); P0.4(T-005)→P1.5-tail(T-012); P1.4(T-010)→T-012.
- **C3 semantic:** T-002 and §6.3 are the same vocabulary from verifier vs report sides → MERGED into T-002.
- **No in-wave write-write conflicts by construction.**

## Waves
### Wave 0 (investigation) — COMPLETE
- Agents: INV-capture DONE, INV-policy DONE, INV-harness DONE, INV-cli DONE
- Reports: reports/w0-investigation/{INV-capture,INV-policy,INV-harness,INV-cli}.md
- NOTE: ran at `474d457`, BEFORE the audit campaign — superseded for current facts by Wave 0R.

### Wave 0R (re-investigation at 574ed36) — COMPLETE (2026-12-13)
- Agents: W0R-INV-capture DONE, W0R-INV-policy DONE, W0R-INV-evals DONE, W0R-INV-cli DONE (read-only, parallel)
- Reports: reports/w0r-investigation/{W0R-INV-capture,W0R-INV-policy,W0R-INV-evals,W0R-INV-cli}.md
- Result: all plan claims verified; two claim corrections (audit = 98 commits not 78; W1-IMPL-02 test claims false); two ORCH decisions taken (A-006 exit-contract scope on the attest door; A-007 INCOMPLETE producer path).

### Wave 1 — keystone + SURFACE (T-001, T-002, T-003, T-004) — EXECUTED (2026-12-07)
- Landed via checkpoint `bcc030c` (122 files) + `1abefe2`/`a887bf5`; the session was cut before the ledger/reports were updated (reconciled by T-000, 2026-12-13).
- Write-sets were disjoint; sole cli/main.py writer = T-004.

### Wave 1R — reconcile + harden (T-000 ORCH, T-002R W1-IMPL-05/05R/IMPR-01) — CLOSED (2026-12-13)
- Branch: `evrt/w1r-reconcile-harden` (base 574ed36).
- Commits: 574ed36 (plan), e9ab96c (wave-0R docs), 6bb746b (T-000 reconciliation), fa173e3/a99b011/4fafd34/11d2715 (T-002R impl), 1645fad (gate-1 + reviews + status), 70571bd/e213e58 (improvement), 942d430 (NEED resolution), 937bc67 (delta fixes + status regen).
- T-002R delivered: exits 4/5/6 + state-precedence pins through the real `paa verify` door; consistency-drift branch pins (workspace/head/file-count); 4 hostile classes (traversal/symlink/duplicate-field/oversized) + hostile digest shapes; `verify_record` policy_digest recompute incl. cross-surface coherence, null-digest refusal, non-object grading (fail-before proven: 5F/3P at pre-fix tree, re-proven independently twice); exit-code table in `attested-bundle-spec.md`; `docs/modules/eval.md` (29 citations verified).
- T-000 delivered: ledger/mission/W1-reports reconciled to landed reality (postscripts; W1-IMPL-02 test claims marked FALSE).
- Gates: w1r-1 (pre-improve): ruff 0 / mypy 0 / pytest exit 0 / status 1 (stale block, regenerated green); w1r-2 (final, at 942d430): ruff 0 / mypy 0 / pytest exit 0 / status 1 (stale at collection, regenerated green at 937bc67 — CI re-verifies the merged tree).
- Reviews: W1R-REV-01 APPROVE-WITH-CHANGES (0B/0M/4MIN/2NIT), W1R-TREV-01 APPROVE-WITH-CHANGES (fail-before re-proven; 5/8 mutation survivors), W1R-REV-02 delta APPROVE-WITH-CHANGES (0B/0M/1MIN/2NIT). Cycle used: 1/2.
- Dispositions: 9 FIXED (E-1..E-6, R-W1R-07, R-W1R-101, R-W1R-106); DEFERRED: R-W1R-102 (writer-side stamp canonicalization — fail-closed, next-wave ticket), R-W1R-105, P3 E-7..E-12 (nice-to-have sketches preserved in W1R-TREV-01 §6).
- Out-of-plan findings recorded: INCOMPLETE/exit-5 is defensive-only (no honest producer; A-007 seam pinned); click 8.1.8 (stale interpreter) fails `test_usage_is_exit_2`, current click 8.5.1 passes; the repo `.venv` was rebuilt 2026-12-13 (uv + `--python` flag required; see A-008).

### Wave 2 — DEEP authority + harness (T-005, T-006) — CLOSED (2026-12-13)
- Branch: `evrt/w2-authority-harness` (base 454a400, the PR #12 merge).
- Design-first: W2-DEEP-01 (T-005, Option A endorsed + amendments, ORCH blessed Tier A+B+C, Q2/Q3 deferred) + W2-DEEP-02 (T-006, Option A, sandbox promotion blessed, vendor facts ASSUMED-isolated) — both records committed a805da7.
- Commits: T-005 = dbf7d13 (Tier A vocabulary+settings) → ec9751f (Tier B enforcement) → d5bd925 (Tier C `paa profile` verb + doctor row + record-door tail) → 7a5a66a (ADR-0056 + module doc); T-006 = 365b9f4 (env-jail promotion + observe alias) → 1fa4e91 (claude-code adapter + launcher + offline proof) → 3939363 (opt-in workflow); improvement = fb88235 (import-cycle break, structural) → 161848b (read_only `&>` fix) → 69859eb (profile ceiling at four facade mints) → c55e1e1 (citation remap, 54 files, PINNED_ANCHORS re-verified) → ed72609 (workflow env fix); hardening = b8d8cf0 (MCP profile-vs-mode discrimination) → 6893bb2 (4 payload goldens) → 203cb87 (comparator boundaries) → 0bec90b (`find -delete` CODE hole fixed refusal-first + 6 vectors) → e88c911 (3 stale audit citations re-anchored; F-02-01 RESOLVED-AT-HEAD).
- Gate: w2-1 RED (import cycle + citations + stale status — exactly what the reviews found); w2-2 final: **ruff 0 / mypy 0 (257 files) / pytest 6,713 passed + 251 skipped + 2 xfailed / 0 failed / status --check green after regen**. +186 tests vs the W1R-close baseline.
- Reviews: W2-REV-01 APPROVE-WITH-CHANGES (1 BLOCKER / 3 MAJOR / 3 MINOR / 5 NIT — the gate-RED findings), W2-TREV-01 APPROVE-WITH-CHANGES (51 tests; 4/10 mutation survivors → P1×4 all closed), W2-REV-02-delta **APPROVE** (0 BLOCKER / 1 doc-MAJOR fixed same-session / 1 MINOR / 2 NIT). Cycles used: 1/2.
- Dispositions: 10 FIXED (BLOCKER import cycle; `&>` hole; 4 mint ceilings; workflow env; citations; P1×4; `find -delete`); DEFERRED: eval/coder-door profile refusals (Q2/Q3, ticket), remaining audit-register re-anchoring (historical trail, sampled only), IMPR-02 §7 out-of-scope F1/F2.
- Session-deadline note: five agent runs were cut by tool deadlines; the green-unit commit discipline recovered every one (no work lost).

### Wave 2.5 — eval pinning + adversarial corpus (T-007) — CLOSED (2026-12-13)
- Branch: `evrt/w25-eval-pinning` (base 7436769, the PR #13 merge).
- Sandbox-rollback recovery: the local clone was externally reset to 8f9ff37 mid-wave; recovered fully from origin (pushed-continuously rule held); salvage restored (bef773e).
- Commits: ec04c6f (unit 1: the 7-task adversarial corpus, closed marker vocabulary) → b837077 (unit 2: measured.* pins, structurally excluded from scoring_sha256) → 77abe51 (unit 3: the diff_matches_journal check — workspace writes must be witnessed; hashes moved knowingly) → 90f47ba (review fixes: 4 citations re-anchored, CHECK_JOURNAL exported, eval.md documents the five checks, report evidence made real).
- Gate: full pytest 0 failed (gate_w25_2); conventions+docssite green after the citation fixes; ruff 0; mypy 257 files 0.
- Review: W25-REV-01 REVISE → all mechanical findings fixed same-session (R-W25-001/002/003); R-W25-004 (path-level semi-bypass residual) DEFERRED with ticket. Fail-before evidence corrected to its REAL form after the reviewer caught an unevidenced claim (a valuable catch — the report no longer claims what it cannot show).
- R9 ORCH decision: option (a) — the fifth check landed, observed rows honestly not_applicable, semi-bypass residual deferred.

### Wave 3 — report layer (T-008, T-009)
- Sole cli/main.py writer = T-008. T-009 builds schema/render library in new module.

### Wave 3 — report layer (T-008, T-009) — CLOSED (2026-12-14)
- Branch: `evrt/w3-report-layer` (base 84bbb2c, the PR #14 merge).
- Design-first: W3-DEEP-01 (both tasks, one record; ORCH: observe-tail deferred to W4, A-006 stands, status.py implementer-owned).
- Commits: T-008 = 9824a1b (module+renderer) → b951f8f (tail wiring) → a012b15 (doctor row) → 05db241 (wizard step 6 PROBES-ONLY) → 586dc4f (remap+status); T-009 = 12277bf (escape discipline) → 0e98411 (schema contract) → 66b4339 (doors) → b068258 (contract doc + improvement report); improvements = c7bf056 (move 3: verify door 11-item block) → 183e891 (markup fix) → 1352bae (content re-anchor).
- Gate: full pytest 0 failed (gate_w3.log); ruff 0; mypy 262 files 0; conventions+docssite green after each remap unit.
- Review: W3-REV-01 APPROVE-WITH-CHANGES (2 MAJOR / 2 MINOR / 2 NIT; gate GREEN; claims-audit 3/3 true) → W3-IMPR-01: 5 FIXED, 1 DEFERRED (review's own MINOR/NIT dispositions). Cycles used: 1/2.
- Session-deadline note: six runs cut; every green unit committed immediately — nothing lost.

### Wave 4 — review + CI + tail (T-010, T-011, T-012) — DISPATCHED 2026-12-14
- WAVE_BASE_SHA: `0669794` (branch `evrt/w4-review-ci`; code identical to main `271b9af`).
- Baseline at 0669794 (repo venv rebuilt: ruff 0.17.7 / mypy 2.4.1 / pytest 9.2.0, dev shape): ruff **All checks passed!** (exit 0); mypy **Success: no issues found in 262 source files** (exit 0); pytest full suite RUNNING at dispatch (log `/tmp/baseline_w4.log`); status --check pending pytest. No source changes before baseline completes (skill §6.5).
- Wave 4a (parallel): W4-IMPL-01 = T-010 review stage (P1.4, `src/paa/review/`, `paa-review/1` constant+golden, review door as SOLE cli/main.py writer) + the W3-deferred observe-tail wiring (cli/observe.py tail only, per COMMS 2026-12-14T02:28:44Z) + README status regen; W4-IMPL-02 = T-011 composite Action `.github/actions/paa-verify/` + thin `pull_request` workflow + `tests/ci/` + attested-bundle-spec.md template replacement, ZERO src edits (A-009).
- A-009 (ORCH, 2026-12-14): T-011 head binding is REPORT-SIDE this wave; verifier-side `--expect-head` is the designated additive follow-up. Rationale: keeps the W4a citation-remap surface single-writer.
- Planned in-wave: W4b T-012 (false_blocks + review_time_ms in evals/scoring.py, depends on T-005 landed + T-010 code); W4-TESTS-01 extra adversarial tests subagent (operator-mandated "add tests separately by a subagent for extra tightness"); REV + TREV reviews (read-only); improve pass (last change); re-gate; PR.
- Pre-mortem: (1) citation-remap collision on shared docs — eliminated by A-009 (T-011 zero src edits; T-010 sole remapper); (2) review stage import-coupling to attest/report internals — brief pins read-only reuse, import-cycle gate watches; (3) Action YAML tests without a yaml dep — brief prescribes the house structural-grep pattern (verify pyproject first); (4) env contention — baseline finishes before dispatch; ≤2 implementers on the 2-core host; (5) `paa review` door exit contract must NOT become a verdict channel — reversal test mandated in brief.
- Ownership file: ownership/W4.tsv (overlap check clean). Briefs: briefs/W4-IMPL-01.md, briefs/W4-IMPL-02.md.

### Wave 5 — repo policy (T-013) — CLOSED (2026-12-14): branch evrt/w5-repo-policy (base b5dd53d) → PR #17 MERGED (CI 17/17); commits ee3fd13 (loader+70 tests, ADR-0057) → W5-IMPR-01 ef40649/bfc2173 (3 MAJORs fixed, +10 tests); local gate green (ruff 0 / mypy 0 (267) / pytest exit 0 / status green); reviews 0 BLOCKER; authority ceiling held under 8 live grant attempts; CAMPAIGN CLOSED — all 5 gates done.

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |
|---|---|---|---|---|
| T-002 | — | — | — | — |
| T-005 | — | — | — | — |
| T-006 | — | — | — | — |
| T-010 | — | — | — | — |
| T-013 | — | — | — | — |

## Deferred / open items
- T-013 (P1.2 repo policy) — W5 scheduled (operator go-ahead 2026-12-13); still gated on P0.4 stabilizing in W2.
- §10 pilot acceptance criteria + §11 open decisions — operator-gated.
- P1.5 tail (T-012) false_blocks/review_time — need T-005+T-010 first.
- F-17-07 (record door lacks the reserved-child-env refusal `observe` has) — out-of-plan discovery, NOT scheduled; cite with evidence if picked up (Wave 0R note: the VISION_GAP_REGISTER.md citation in the original ledger row does not exist — the finding itself is real, per reports/w0r-investigation/W0R-INV-evals.md).

## Out-of-plan discoveries
- INV-capture: `docs/Audit/VISION_GAP_REGISTER.md` F-19-03/05/08, F-17-07 (`paa record run --env` lacks the reserved-key refusal `observe` has) — NOT re-verified this run.
- INV-policy: `SubprocessSandbox.preflight()` network vocab exists but only coder consumes it; no `paa profile` verb.
- INV-cli/harness: forbidden green-badge failure present today (folded into T-002).

## Temporary mitigations (user-approved)
## Assumptions → see 00-mission.mdRecovery 2026-12-14: initial W4-IMPL-01/02 runs crashed before committing (dispatch-delivery fault); file work survived; W4-IMPL-01R/02R recover with audit-first instructions.
- Gate w4a-1 (at 89ff0ec): RED — 1 failure (observe correlation-last contract broken by ed708d5); ruff 0 / mypy 0. Repair W4-FIX-01: 2b68f5a (+34e3399 report) — block moved before the correlation line, invariant pinned by a new test, existing test unmodified.
- Gate w4a-2 (at 01888ce+repair): ruff 0 / mypy 0 (266 files) / **pytest full exit 0, 0 failed** (pipefail-captured; ~7,070 collected incl. the new suites) / status block regenerated by ORCH (1590fca) → GREEN.
- Reviews (independent, read-only, parallel): W4-REV-01 **APPROVE-WITH-CHANGES** (0B/2M/4m/2n; T-010 evidence-guarantee HOLDS) + W4-TREV-01 **APPROVE-WITH-CHANGES** (0B/3M/3m/3n; 15-bug mutation table, 12 caught, 3 survivors; 9 ready-to-write sketches).
- Triage dispositions: R-W4-001 FIX (findings cap at materialization + docstring) → IMPR-A; R-W4-003 FIX (surrogate escape → structured refusal) → IMPR-A; T-W4-001 FIX (tampered-but-JSON-valid diff section refused) → IMPR-A; T-W4-004 FIX (duplicate-key collapse refused) → IMPR-A; R-W4-002 FIX (pull_request trust overclaim made honest + workflow-level mitigation + action README token removal) → IMPR-B; T-W4-002 FIX (strict default pinned in the workflow call) → IMPR-B; T-W4-003 FIX (real verify-door report contract pinned by an integration-style test) → IMPR-B; MINORs/NITs at the IMPR agents' disposition with recorded reasons. Operator mandate (separate tests subagent) satisfied: both IMPR agents add the TREV sketches in their lanes.
- Improve cycle (2 review/improve cycles used, cap 2/2 respected):
  - W4-IMPR-A (T-010 lane): 27aed5d code+tests, f6e7809 citation+README, 5499586 report. FIXED: R-W4-001 (cap DURING materialization, overflow counted via diff_stats.findings_total, docstring corrected), R-W4-003 (surrogate → named ReviewRefused), T-W4-001 (builder digest-verifies the diff section via the verifier's _load_section byte seam), T-W4-004 (read_review refuses duplicate JSON keys), cli.md:79 remap. DEFERRED with reasons: T-W4-009 NIT, conventions _PINS content pin (outside write-set).
  - W4-IMPR-B (T-011 lane): 0d5e4ba, 228e629, ebd29f8 (+644f765 report). FIXED: R-W4-002 (trusted base-ref checkout executes the gates from trusted action code; overclaim corrected in action.yml/README/spec; honest residual named), T-W4-002 (three call-level strict pins), T-W4-003 (REAL paa verify --json → binding_check round-trip, no mocks), action-README pull_request_target token removal (lint extended).
  - Delta review W4-REV-02: **APPROVE** — 0B/0M/1MIN/2NIT; all five MAJOR fixes root-cause verified (cap measured live: 16 MiB hostile → 512 objects; trusted checkout fail-before re-verified live; round-trip no-mock). R-W4D-001 (MINOR) → FIXED by W4-IMPR-B2 (fcbdd54 code + ced3a30 report; _plain_text named-refusal choke point, fail-before quoted). R-W4D-002 NOTED (claims-audit precision; table correct). R-W4D-003 REJECT (bounded working set, reviewer-noted).
  - T-012 (W4-IMPL-03): f9e34fe code + 2938257 report — all 6 P1.5 metrics real: false_blocks (P0.4 gate-clear ledger join, human-released only, strict literal definition documented) + review_time_ms (consumed from the P1.4 stage's seam measurement); 15 new tests; additive; scoring_sha256 shape unchanged.
- Gate w4a-3: first attempt at ced3a30 RED — 1 conventions failure (docs/Audit/agent-25-validation-integrity.md:347 cited evals/runner.py:409, blanked by the T-012 runner growth — T-012's brief omitted the conventions check, orchestrator gap) + stale status block; ORCH re-anchored to :750 + regen (4c4a084). Final attempt at 4c4a084: ruff 0 / mypy 0 (266) / **full pytest exit 0 (0 failed)** / status --check green → **GREEN**. Wave 4 CLOSED (pending CI+merge).

### Wave 4 — CLOSED (2026-12-14)
- **PR #16 MERGED** (b5dd53d): CI 17/17 green after two live-CI repair rounds (W4-FIX-02: A-010 named-skip vocabulary, bootstrap + no-bundle cases — bundle-verify now SUCCESS live; W4-FIX-03: minimal-shape cryptography importorskip guards, simulated locally then confirmed by CI). Final check set: gate minimal/dev/all, coverage, audit, packaging, embed, status, bundle-verify — all PASS.
- Delivered: T-010 (P1.4 review stage + observe-tail), T-011 (P1.1 fail-closed Action), T-012 (P1.5 all-6 metrics). Waves 1R/2/2.5/3/4 = 4 of 5 gates done.
- Local full-suite gate at 4c4a084: ruff 0 / mypy 0 (266 files) / pytest exit 0 / status green.

### Wave 5 — repo policy (T-013) — DISPATCHED 2026-12-14
- Branch: `evrt/w5-repo-policy` (base = b5dd53d, the PR #16 merge). Agent: W5-IMPL-01. Brief: briefs/W5-IMPL-01.md.
- Binding format decision: TOML via stdlib tomllib (Wave 0R default; ADR-0030 no-PyYAML), strict refusal semantics, authority ceiling per NPS:294-307. No repo-enforcing .paa/policy.toml committed (documented in the ADR).
- Pre-mortem: (1) policy vocabulary drift vs T-005's landed profiles — brief pins align-don't-edit; (2) loader scope creep into CLI wiring — brief forbids cli edits, DEFERRED-DEPENDENCY path defined; (3) citation lock — new module doc only if docssite requires; (4) single implementer, no in-wave conflicts possible; (5) green-unit commits (deadline-kill pattern).
- Ownership file: ownership/W5.tsv. This is the 5th and final gate (operator: "don't stop until all 5 gates are done").
- Wave 5 reviews: W5-REV-01 APPROVE-WITH-CHANGES (0B/2M/2m/3n; authority ceiling HELD under 8 live grant attempts) + W5-TREV-01 APPROVE-WITH-CHANGES (0B/1M/4m/1n; fail-before 58/70 reproduced). Improve cycle 1/2: W5-IMPR-01 ef40649+bfc2173 — R-W5-001/T-W5-001 FIXED (RecursionError → named refusal), versions=[] refused, 1MiB bounded read, digest wording + hex pin, CORRECTION for the 196→338 claim; deferrals recorded (CRLF/symlink sketches wrong-as-written / platform-variance; 2 NITs). +10 tests, fail-before quoted.
