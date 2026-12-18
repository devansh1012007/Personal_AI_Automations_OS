# Brief — W1-IMPL-02 (CODER) · wave 1 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: close P0.3 + §6.3 — the KEYSTONE task. Give the verifier a §6.3 state vocabulary + stable exit-code map, FIX the confirmed "green badge hides T1-only" failure, add a test→diff manifest consistency check, and add the 2 missing hostile-archive tests (path traversal, symlink). Why: the spec forbids a single green "success" badge hiding a T1-only capture or unresolved external action (§6.3), and names stable exit codes for invalid / valid-with-warnings / valid / policy-rejected (P0.3). This is the contract every downstream report/CI task consumes — it must be internally consistent and land first. Failure = CI cannot distinguish "verified" from "verified with warnings" from "policy rejected", and a T1-only run still shows green.
Your role: implementer (root cause, tests first-class, no band-aids).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (esp. "A path:line in the documentation is a promise", testing conventions, hostile-input discipline)
3. 00-mission.md (baseline: 10 pre-existing failures; the 2 recorder baseline failures are NOT yours)
4. NEW_PRODUCT_SPEC.md P0.3 (~232–242), §6.3 (~376–386), §3.2 (evidence vocab ~115–128), §4.2 (verify workflow ~153–169)
5. Investigation reports: docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-capture.md §P0.3 AND INV-cli.md §§6.3/§6.2 (both feed this task; INV-cli confirms the green-badge failure is PRESENT)
6. Template: templates/report-implementation.md
7. COMMS.md from last WAVE-START
8. Code: src/paa/attest/{verify,format,bundle}.py, src/paa/cli/attest.py, tests/attest/{test_verify,test_cli}.py, docs/interfaces/attested-bundle-spec.md

## 3. Task and acceptance criteria
Task T-002 (merged P0.3 + §6.3). Root cause (verified): `result.ok = all(checks)` and CLI exits 0/1 on ok; `warnings` never changes exit code (verify.py:600-639); no POLICY_REJECTED/INCOMPLETE/UNKNOWN state exists (grep 0); green "verified" prints while T1-only/asserted-only is only a yellow warning (INV-cli). No test→diff manifest consistency check; path-traversal + symlink hostile tests absent (both structurally blocked but unpinned).
Recommended approach (INV-capture Option A + INV-cli §6.3 keystone):
1. In `verify_bundle`, derive a `state` ∈ the §6.3 vocabulary: `INVALID` (any integrity check fails), `POLICY_REJECTED` (a policy/denial signal present), `VERIFIED_WITH_WARNINGS` (ok but warnings), `VERIFIED` (ok, no warnings), `INCOMPLETE`/`UNKNOWN_OUTCOME` per evidence completeness. The overall grade must never exceed the weakest required component (spec §3.2).
2. In `cli/attest.py::verify`, map `state` → stable exit code. PIN the numbers here and document them (INV-capture suggested 0 VERIFIED / 3 VERIFIED_WITH_WARNINGS / 4 POLICY_REJECTED / 1 INVALID / 5 INCOMPLETE-UNKNOWN — you may finalise, but they must be distinct and stable). The green-badge fix: a T1-only / all-asserted / unresolved run must NOT render as a plain green "VERIFIED".
3. Add a consistency check: for each embedded observe/test evidence blob, parse its manifest/git.head and compare to the `diff` section's manifest/head; drift = failed `consistency` check (bounded by MAX_BLOB_BYTES).
4. Add `test_path_traversal_blob_name_is_refused` and `test_symlink_blob_is_hash_bound` to tests/attest/test_verify.py.
Additive: `state` is a verifier OUTPUT (no bundle field, no format bump). Update attested-bundle-spec.md docs.
Acceptance (measurable):
- `paa verify --json` includes `state` ∈ §6.3 vocab.
- ≥4 distinct exit codes for VERIFIED / VERIFIED_WITH_WARNINGS / POLICY_REJECTED / INVALID (test green).
- A T1-only bundle does NOT exit as plain VERIFIED green (test green) — the forbidden-failure fix.
- A tampered evidence-bundle manifest fails the `consistency` check (test green).
- path-traversal + symlink tests present and green.
- All prior attest tests still pass (compare baseline).
Tests that must fail without the fix: state/exit-code test; T1-only-not-green test; consistency test; traversal test; symlink test.
Scoped commands: `PYTHONPATH=src .venv/bin/python -m pytest tests/attest/test_verify.py tests/attest/test_cli.py -q`; ruff + mypy on src/paa/attest src/paa/cli/attest.py.

## 4. Ownership
WRITE-SET: src/paa/attest/verify.py, src/paa/cli/attest.py, tests/attest/test_verify.py, tests/attest/test_cli.py, docs/interfaces/attested-bundle-spec.md.
READ-ONLY: all else. FORBIDDEN: cli/main.py (hotspot — the `verify` command is registered there; if you need a wiring change, post NEED, do NOT edit main.py), core/types.py, other agents' files, COMMS edits.
Need something outside? Post NEED; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings
W1-IMPL-01 (T-001 recorder), W1-IMPL-03 (T-003 evals/scoring), W1-IMPL-04 (T-004 sandbox+cli/main doctor). No write overlap. The exit-code/state contract you define is consumed by later waves — document it clearly in your report and the spec doc.

## 6. Skip list / traps
- Baseline has NO attest failures — any attest failure you introduce is YOUR regression; fix it.
- Do not bump the bundle format; `state` is a verifier output only.
- The docs-reference lock treats path:line in markdown as a promise — cite carefully in attested-bundle-spec.md.
- Do NOT edit cli/main.py; the verify command wiring is T-004's wave (single-writer). Post NEED if main.py must change.

## 7. Environment
Scoped checks only. No full suite/containers/DB. Kill anything you start.

## 8. Deliverables
Report at reports/w1-impl/W1-IMPL-02-T-002.md (ORCH-DIGEST first). Commits: code then report; trailers. Final message ≤ 8 lines.