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
- Agents: INV-capture, INV-harness, INV-policy, INV-cli
- Status: starting

## Deep dives
| Task | Agent | Design approved by | Report | Reviewers |

## Deferred / open items
## Out-of-plan discoveries
## Temporary mitigations (user-approved)
## Assumptions → see 00-mission.md