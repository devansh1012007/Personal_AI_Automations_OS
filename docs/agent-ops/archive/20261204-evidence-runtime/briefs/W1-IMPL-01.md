# Brief — W1-IMPL-01 (CODER) · wave 1 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: close P0.1's two capture gaps — add an explicit `call_id` causal link on T2 mediated events and a standalone `policy_digest` recorded fact — additively within `paa-record/1` (no format bump). Why: the spec (P0.1) demands "stable sequence identity and causal linkage" for every mediated tool request/result and a recorded policy digest; today linkage is positional/argv-echo only and the policy is tamper-evident only transitively via the chain root. Failure = a reviewer cannot join a call to its result by a stable id across concurrency, and "what policy was in force" is not a first-class recorded fact.
Your role: implementer (root cause, tests first-class, no band-aids).

## 2. Required reading (in order)
1. docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (esp. ledger-is-truth, "A path:line in the documentation is a promise", testing conventions)
3. docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md (baseline: 10 pre-existing failures incl. 2 in tests/recorder/test_core.py — do NOT try to fix those; compare against baseline)
4. NEW_PRODUCT_SPEC.md P0.1 (~200–209)
5. Investigation report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-capture.md §P0.1 (the authoritative evidence + fix Option A)
6. Template: docs/agent-ops/archive/20261204-evidence-runtime/templates/report-implementation.md
7. COMMS.md from last WAVE-START
8. Code: src/paa/recorder/{proxy,record}.py, tests/recorder/{test_proxy,test_record}.py, docs/interfaces/record-format.md

## 3. Task and acceptance criteria
Task T-001. Root cause (verified): proxy `handle_message` reads the JSON-RPC `id` (proxy.py:188,202) but drops it before `_handle_call` (proxy.py:222,275-287), so no `call_id` is journalled; no `policy_digest` field exists (grep 0 matches). Recommended approach (INV-capture Option A):
- Thread `request_id` into `_handle_call`; stamp it as `call_id` on BOTH the `tool_call` and the `tool_result`/`policy_denied` event data (and echo it in the JSON-RPC reply).
- Add `policy_digest = sha256(canonical_json(policy))` to the run summary and emit it in the `policy_config` event data.
Both are additive keys inside `/1` — NO new EventType, NO schema bump, NO migration (A-003).
Acceptance (measurable):
- `grep -E '"call_id"' src/paa/recorder/proxy.py` shows the id on both `tool_call` and `tool_result`/`policy_denied`.
- A record summary contains `policy_digest` and `sha256(canonical_json(policy)) == policy_digest` (test green).
- A NEW test joins call→result by `call_id` under 2 concurrent writers with 0 mis-pairs (must fail before the fix).
- `paa record verify` stays exit 0 on a finalised record carrying the new fields; all prior recorder tests still pass (compare to baseline).
Tests that must exist and fail without the fix: call_id join test; policy_digest recompute test.
Scoped commands: `PYTHONPATH=src .venv/bin/python -m pytest tests/recorder/test_proxy.py tests/recorder/test_record.py -q`; `PYTHONPATH=src .venv/bin/python -m ruff check src/paa/recorder tests/recorder`; `PYTHONPATH=src .venv/bin/python -m mypy src/paa/recorder`.

## 4. Ownership
WRITE-SET: src/paa/recorder/proxy.py, src/paa/recorder/record.py, tests/recorder/test_proxy.py, tests/recorder/test_record.py, docs/interfaces/record-format.md.
READ-ONLY: all else. FORBIDDEN: cli/main.py (hotspot), core/types.py, other agents' files, COMMS edits.
Need something outside? Post NEED; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings
W1-IMPL-02 (T-002 attest/verify+cli/attest), W1-IMPL-03 (T-003 evals/scoring), W1-IMPL-04 (T-004 sandbox+cli/main doctor). No write overlap. You cannot see their uncommitted work.

## 6. Skip list / traps
- 2 baseline failures in tests/recorder/test_core.py (DoneWhen, ChaosMatrix) are PRE-EXISTING — do not chase them; your changes are in proxy/record, not core.
- `canonical_json` is `ledger/events.py::canonical_json` — use it, do not reimplement.
- Additive only: do not bump `paa-record/1`, do not add an EventType.

## 7. Environment
Scoped checks only. No full suite, no containers, no DB. Kill anything you start.

## 8. Deliverables
Report at docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-01-T-001.md (start early, ORCH-DIGEST first). Commits: code first, then report (docs-only), trailers Task/Agent/Wave/Report. Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.