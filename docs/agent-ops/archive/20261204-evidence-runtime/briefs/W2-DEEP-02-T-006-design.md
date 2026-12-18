# Brief — W2-DEEP-02 (design, T-006) · wave 2 · run 20261204-evidence-runtime

## 1. Role and mission
You are the DEEP design agent for T-006 (P0.2 first-party harness support). You write the DESIGN DECISION RECORD before any code exists. You are read-only on source. Mission A-005 fixes the direction: build the adapter seam (additive `version_range` / `evidence_tier` fields on `HarnessAdapter`) + ONE real adapter row (`claude-code`) with an opt-in integration test that SKIPs by name without the binary/key — no live model run in this sandbox. Your record must be implementable verbatim and honest about what is ASSUMED about the external harness (its CLI flags/env names are vendor facts not in this repo — the investigator flagged them ASSUMED; the design must isolate every vendor-facing constant in one place so the integration test and the docs stay honest).

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-evals.md` IN FULL (adapter interface map with abstract methods + path:line, registry facts, the test pin at tests/evals/test_harnesses.py:45-47, env-allowlist precedents build_child_env sandbox/base.py:666-719 + observe _RESERVED_CHILD_ENV cli/observe.py:41-67, CI job shape, 3 design options + recommendation A)
3. `NEW_PRODUCT_SPEC.md` lines 206–231 (P0.2 acceptance — quote every acceptance sentence and map it to a design element: named adapter, version range, env allowlist, capture tier, known-bypass notes, opt-in integration job)
4. `src/paa/evals/harnesses.py` (HarnessAdapter, registry, get_adapter refusal), `src/paa/evals/runner.py` + `tasks.py` + `scoring.py` (how adapters are driven; the T1/T2 mediation distinction), `src/paa/recorder/` (what "mediated" requires), `tests/evals/test_harnesses.py` (the pins you will extend), `.github/workflows/ci.yml` + `deploy.yml` (job shapes, secrets conventions, SHA-pinning)
5. `docs/modules/eval.md` (created in W1R — your design extends it; note the citation discipline)
6. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — row T-006, J (blast radius), L (Q8/Q12/R2)
7. `AGENTS.md` coder-agent section (external harnesses arrive through `paa record`, never by growing the coder loop)
8. Templates: `templates/report-deepdive-addendum.md` + `templates/report-implementation.md`

## 3. What the design record must contain (D1..D7)
- **D1:** the additive `HarnessAdapter` fields (names, types, validation — version_range format, evidence_tier enum T1/T2 or per capture-tier vocabulary already in the tree — CHECK `docs/interfaces/attested-bundle-spec.md` / doctor rows for the existing capture-tier vocabulary and REUSE it); the claude-code adapter row (name, binary discovery, version detection, env allowlist EXACTLY per the observe reserved-key precedent + build_child_env pattern, MCP proxy strategy, lifecycle hooks incl. cancel, known-bypass notes content); where the adapter module lives (`src/paa/evals/harnesses/claude_code.py` per plan F); registry registration; the get_adapter refusal-message update (the pin at test_harnesses.py:45-47 must be updated — the design states the new expected refusal text); the opt-in CI job (workflow_dispatch, secret naming per R2/Q12 default, never log values, SHA-pinned actions, concurrency); docs edits (modules/eval.md sections; interfaces? check whether the adapter contract is documented anywhere).
- **D2 Failure-mode table:** binary absent (named refusal, never silent fake — get_adapter already refuses; the adapter RUN path must refuse the same way), version outside range (refuse or warn? decide), env leakage (allowlist jail tests), bypass (direct network — labelled T1 not T2, per spec honesty rules), cancel mid-run, non-zero exit, huge output.
- **D3 Load:** output size bounds, timeouts (bounded retry only where safely retryable).
- **D4 Security/threat model:** the adapter runs an external binary — untrusted-output handling, secret exposure (env allowlist = minimization), what the integration test may log (never values).
- **D5 Rollout/rollback:** additive fields; old adapters unchanged; the CI job is opt-in (no effect on normal CI); revert plan.
- **D6 Observability:** how a live integration run reports (workflow artifacts? eval report JSON?).
- **D7 Test strategy:** unit tests that run locally WITHOUT the binary (registry, version_range parsing incl. hostile inputs, env jail, refusal naming, lifecycle with a FAKE binary via a stub script in tmp_path — a deterministic local stand-in that exercises the adapter logic without the vendor), the opt-in integration test marked/skipped by name without the binary/key (`requires_*` marker? follow the repo's marker + skipif convention), the pin updates in test_harnesses.py. Name exact files; state which tests fail before implementation.
- **Write-set declaration for the implementer:** exact files (src/paa/evals/harnesses.py, new src/paa/evals/harnesses/__init__.py? + claude_code.py, tests/evals/test_harnesses.py + new test file(s), .github/workflows/<new>.yml, docs/modules/eval.md) — and the FORBIDDEN list (scoring.py/tasks.py/runner.py are T-007's; cli/main.py is T-005's).

## 4. Ownership and limits
- WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w2-deep/W2-DEEP-02-T-006-design.md` + append-only COMMS lines. Everything else read-only. No commits.
- PR #12's gate/CI is running — do NOT run test suites; read-only commands only.

## 5. Deliverables
- The design record (start early, ORCH-DIGEST first; extensive; the implementer codes from this alone).
- Final message ≤ 8 lines: STATUS | agent | task | design-record path | chosen option + 1-line why | ASSUMED vendor facts count | top risks | open questions for ORCH.
