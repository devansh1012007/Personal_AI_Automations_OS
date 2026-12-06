# Work ledger — 20261204-evidence-runtime (orchestrator-owned; source of truth for resume)

## Plan coverage (NEW_PRODUCT_SPEC.md)
| Plan item | Summary | Disposition |
|---|---|---|
| P0.1 | Golden-path run capture (record→observe→verify, T1/T2 distinct, crash/unknown) | pending investigation |
| P0.2 | First-party harness support (1–2 real harnesses, adapter contract) | pending investigation |
| P0.3 | Verifier contract + reviewer output (offline, JSON, exit codes, hostile-archive tests) | pending investigation |
| P0.4 | Policy profiles that map to actual enforcement (read_only/workspace_write/ask_on_sensitive/ci_verify_only) | pending investigation |
| P0.5 | Real-harness evaluation (extend evals, adversarial tasks, no LLM judge) | pending investigation |
| P0.6 | Security & capability truth in diagnostics (doctor: real sandbox, network posture, named limitations) | pending investigation |
| P1.1 | GitHub Action (verify bundle, trust config, fail closed, no merge) | pending investigation |
| P1.2 | Repository policy file (.paa/policy.yaml, schema-validated, refuse unknown) | pending investigation |
| P1.3 | Reviewer report format (text + JSON schema + Markdown) | pending investigation |
| P1.4 | Independent review stage (2nd harness/analyzer inspects final diff; evidence not authz) | pending investigation |
| P1.5 | Evidence quality & cost metrics | pending investigation |
| §6 | Operator experience (first-run <10min, run summary order, report states) | pending investigation |
| §10 | Product acceptance criteria (pilot-gated items recorded, not implemented) | operator-gated |
| §11 | Open decisions requiring an owner | recorded, not settled by agents |

## Tasks
| Task | Plan items | Domain | Class | Root cause (1 line) | Write-set | Contract-set | Env-set | Depends on | Conflicts | Wave | Agent | Status | Code commits | Report |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Waves
### Wave 0 (investigation)
- Agents: INV-capture DONE, INV-policy DONE, INV-harness re-running (rate-limit retry), INV-cli re-running (rate-limit retry)
- Status: 2/4 reports complete

## Wave 0 findings (digests)
### INV-capture (P0.1, P0.3) — DONE, confidence high
- P0.1 PARTIAL: capture spine exists; 5/6 bullets met. Gaps: (a) no standalone `policy_digest` recorded fact (policy is journalled verbatim, tamper-evident only transitively via chain root); (b) T2 `tool_call`/`tool_result` lack explicit `call_id` — causal linkage is positional + argv-echo only, JSON-RPC `id` read but dropped at dispatch. Both additive within `paa-record/1`, no bump. SURFACE. Write-set: recorder/{proxy,record}.py + tests + record-format.md.
- P0.3 PARTIAL: offline/read-only/JSON/trust-pinned verifier strong; 5/7 bullets met. Gaps: (a) exit codes only 0/1/2 — warnings share 0 with clean-valid, no POLICY_REJECTED/INCOMPLETE/UNKNOWN state; (b) no test-to-diff manifest consistency check; (c) 2/8 hostile tests missing (path traversal, symlink — both structurally blocked but unpinned). SURFACE, additive `state` field + exit-code map. CONTRACT: exit-code numbers + §6.3 states SHARED with INV-cli.
- Cross-domain: P0.2 real-harness adapter gates P0.1 live acceptance; exit-code/state vocabulary shared with INV-cli.
### INV-policy (P0.4, P0.6, P1.2) — DONE, confidence high
- P0.4 PARTIAL: four profile names (read_only/workspace_write/ask_on_sensitive/ci_verify_only) appear NOWHERE in src; only `PermissionMode` taxonomy (AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK) exists and is enforced. No mode denies all workspace writes. POLICY_* payloads lack profile version+digest, structured target, capability, deterministic-vs-human flag. DEEP. Recommended Option A: profiles-as-DATA mapping to existing enforcement + new PermissionMode.READ_ONLY grant row.
- P0.6 PARTIAL: doctor honest on backend+isolation (refuses PROCESS-as-VM) but OMITS network row (separate from fs/process) and never names missing scanner/proxy/signing-key/adapter. `preflight()` has network_severed vocab but doctor calls `diagnose()` not `preflight()`. SURFACE-MED. Reuse preflight vocab.
- P1.2 MISSING but correctly DEFERRED (spec gates on P0.4 semantics stabilizing). Design recorded (strict pydantic extra=forbid loader). DEEP when built.
- 2 operator-gated AGENTS.md policy decisions left untouched; fixed child PATH not proposed for widening.

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |

## Deferred / open items
## Out-of-plan discoveries
## Temporary mitigations (user-approved)
## Assumptions → see 00-mission.md