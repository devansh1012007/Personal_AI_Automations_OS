# Brief — W1-IMPL-04 (CODER) · wave 1 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: close P0.6 — make `paa doctor` tell the truth about network posture (as a row SEPARATE from filesystem/process isolation) and name missing scanner / MCP proxy / signing key / degraded sandbox adapter as explicit limitations. Why: the spec (P0.6) demands the diagnostic state the ACTUAL sandbox isolation level, show network controls separately from fs/process controls, refuse to present process-level confinement as VM isolation, and report missing components as named limitations. Doctor is honest about backend+isolation today but omits the network row and never names the missing components. Failure = an operator reads "sandbox: subprocess (PROCESS)" and wrongly believes network egress is blocked.
Your role: implementer (root cause, tests first-class, no band-aids).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (esp. sandbox invariants: isolation follows the EFFECTIVE runtime; "Config"; the fixed child PATH is deliberate — do NOT widen it)
3. 00-mission.md (baseline: 10 pre-existing failures — none in tests/sandbox or tests/cli doctor; any you introduce is YOUR regression)
4. NEW_PRODUCT_SPEC.md P0.6 (~274–280), §8.2.6 (network posture ~501)
5. Investigation report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-policy.md §P0.6 (authoritative evidence + fix Option A)
6. Template: templates/report-implementation.md
7. COMMS.md from last WAVE-START
8. Code: src/paa/sandbox/base.py (sandbox_report_rows ~860, describe ~789), src/paa/sandbox/{subprocess,docker,wsl,dryrun}_backend.py (describe/diagnose/preflight), src/paa/cli/main.py (doctor ~407), tests/sandbox/*, tests/cli/*

## 3. Task and acceptance criteria
Task T-004. Root cause (verified): `sandbox_report_rows` (base.py:860-930) emits backend+level/daemon/runtime/image rows but NO network row; `describe()` (subprocess_backend.py:1352-1371) omits `network_severed` though `preflight()` (subprocess_backend.py:1385-1392) reports it and only coder/loop.py:408 consumes it; doctor (cli/main.py:407-559) never names the AST scanner, MCP proxy, signing key, or a degraded adapter (the Textual/model-key rows at :518-554 show the pattern exists). Recommended approach (INV-policy Option A):
1. Add a `network` fact to each backend's `describe()` (docker: effective network name + allow_network; subprocess/wsl: network_severed from the existing preflight vocabulary; dryrun: allow_network from spec). Reuse the preflight vocabulary — do not invent one.
2. In `sandbox_report_rows`, render a `network` row whose value is the §8.2.6 tri-state (allowed/blocked/unknown), as a SEPARATE row from `sandbox (LEVEL)`.
3. In `doctor`, add rows naming: AST scanner present/absent, MCP proxy configured/unconfigured, signing key present/absent (by NAME only, never value — reuse the "name the env var, never the value" pattern at cli/main.py:508-524), and sandbox adapter degraded/unsupported.
Additive describe() keys only; no new SandboxFacts field consumed by the ledger (keep it diagnostic-surface to stay SURFACE).
Acceptance (measurable):
- `paa doctor` output has a `network` row ∈ {allowed,blocked,unknown}, a SEPARATE row from `sandbox (LEVEL)`.
- `paa doctor` names absent AST scanner / MCP proxy / signing key / degraded adapter (key by name only).
- A subprocess host's doctor does NOT say "VM"; a docker+runsc host's does (unchanged — do not regress this).
- A backend whose `describe()`/`diagnose()` raises still produces a doctor table (no crash) — test green.
- All prior sandbox + cli tests pass (baseline).
Tests that must fail without the fix: network-row-distinct test; named-limitation test; raising-backend-no-crash test.
Scoped commands: `PYTHONPATH=src .venv/bin/python -m pytest tests/sandbox tests/cli -q`; ruff + mypy on src/paa/sandbox src/paa/cli/main.py.

## 4. Ownership
WRITE-SET: src/paa/sandbox/base.py, src/paa/sandbox/subprocess_backend.py, src/paa/sandbox/docker_backend.py, src/paa/sandbox/wsl_backend.py, src/paa/sandbox/dryrun_backend.py, src/paa/cli/main.py (doctor section ONLY), tests/sandbox/*, tests/cli/* (doctor tests).
READ-ONLY: all else. FORBIDDEN: core/types.py, attest, recorder, evals, other agents' files, COMMS edits.
**You are the SOLE cli/main.py writer this wave** — edit ONLY the `doctor` command region; do not touch other commands. Need something outside? Post NEED; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings
W1-IMPL-01 (T-001 recorder), W1-IMPL-02 (T-002 attest/cli-attest — does NOT touch main.py), W1-IMPL-03 (T-003 evals). No write overlap; you own cli/main.py this wave.

## 6. Skip list / traps
- Baseline has NO sandbox/cli-doctor failures — any you introduce is yours.
- The isolation level must follow the EFFECTIVE runtime (docker_backend.py:383-391) — do not regress the runsc→runc fallback honesty (base.py:907).
- Do NOT widen the sandbox child PATH (deliberate, AGENTS.md).
- Signing key row: print the env NAME, never a value.
- Edit ONLY the doctor region of cli/main.py.

## 7. Environment
Scoped checks only. No full suite/containers/DB. Kill anything you start.

## 8. Deliverables
Report at reports/w1-impl/W1-IMPL-04-T-004.md (ORCH-DIGEST first). Commits: code then report; trailers. Final message ≤ 8 lines.