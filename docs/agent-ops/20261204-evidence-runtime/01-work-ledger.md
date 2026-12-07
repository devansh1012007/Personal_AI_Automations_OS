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
- Baseline: ruff 0, mypy 0 (255 files); pytest baseline pending (full suite running)

### Wave 1 — keystone + SURFACE (T-001, T-002, T-003, T-004)
- Write-sets disjoint; sole cli/main.py writer = T-004.
- Pre-mortem: T-002 exit-code contract must be internally consistent before downstream waves; T-004 doctor must not crash on a raising backend (collect_sandbox_facts guards).

### Wave 2 — DEEP authority + harness (T-005, T-006, T-007)
- Sole cli/main.py writer = T-005. evals/ split T-006 (harnesses) vs T-007 (tasks/runner/scoring).

### Wave 3 — report layer (T-008, T-009)
- Sole cli/main.py writer = T-008. T-009 builds schema/render library in new module.

### Wave 4 — review + CI + tail (T-010, T-011, T-012)
- Sole cli/main.py writer = T-010. T-011 = .github/actions. T-012 = evals.

### Wave 5 — repo policy (T-013) — DEFERRED pending P0.4 stabilization + user go-ahead.

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |
|---|---|---|---|---|
| T-002 | — | — | — | — |
| T-005 | — | — | — | — |
| T-006 | — | — | — | — |
| T-010 | — | — | — | — |
| T-013 | — | — | — | — |

## Deferred / open items
- T-013 (P1.2 repo policy) — deferred until P0.4 profile semantics stabilize (spec P1.2:296).
- §10 pilot acceptance criteria + §11 open decisions — operator-gated.
- P1.5 tail (T-012) false_blocks/review_time — need T-005+T-010 first.

## Out-of-plan discoveries
- INV-capture: `docs/Audit/VISION_GAP_REGISTER.md` F-19-03/05/08, F-17-07 (`paa record run --env` lacks the reserved-key refusal `observe` has) — NOT re-verified this run.
- INV-policy: `SubprocessSandbox.preflight()` network vocab exists but only coder consumes it; no `paa profile` verb.
- INV-cli/harness: forbidden green-badge failure present today (folded into T-002).

## Temporary mitigations (user-approved)
## Assumptions → see 00-mission.md