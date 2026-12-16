# SUMMARY — run 20261217-p2-containment-honesty (Phase 2: Containment honesty)

**Branch:** `ops/20261217-p2-containment-honesty` · **BASE_SHA:** `5f8b2c9` (= main at PR #27, the P1 close-out) · **Close-out:** 2026-12-16T22:41Z — **merged as PR #28** (merge commit `9c8f818`), CI 16/16 green pre-merge on head `751593d`.

## What this run delivered

The adopted plan's Phase 2 (§4, P2-1..P2-6) is implemented, reviewed and improved on this branch: **no unattended run silently degrades to advisory containment, every surface that describes isolation says which class it is, the cross-process spawn seam has a depth guard, mediated calls are quota-able with a ledger record, and the ingestion API's mutating routes authenticate against a token even on loopback.**

| Plan item | Delivered | Commits |
|---|---|---|
| P2-1 refuse silent degrade | `get_sandbox(unattended=…)` refuses by name (`ProcessSandboxRefused`) unless `PAA_ALLOW_PROCESS_SANDBOX=1`; `paa serve` is unattended by construction; `paa record run/proxy --unattended` is the explicit CI opt-out (F-007's no-env-sniffing rule); the runtime's probe-fallback leg refuses for unattended boots | 9c10768 |
| P2-2 record the isolation level | the bundle's signed mandate section carries the isolation fact (additive key, golden never null-widened); `paa doctor` + the init wizard render the containment class row; the §6.2 report's item 5 renders "advisory containment"; the recorder notes `real_containment` | 86d2063, 598f408 |
| P2-3 RecursionGuard | wired at the one env builder all four backends share: `PAA_RECURSION_DEPTH` (reserved, unforgable through any env door) + `check_depth` refusal before any process exists; the three-homes reconciliation sentence (DelegationRegistry 2 / MAX_COMPOSITION_DEPTH 8 / this 4); hostile-child boundary stated | 9f1015d |
| P2-4 quotas | `Scope.tool_call_limit` (vocabulary, golden-safe) + `PolicySpec` + `paa record run --tool-call-limit` + the proxy's deterministic refusal with a `policy_denied` ledger event, counted on executed calls, shared across proxies through the record | a32e5a6 |
| P2-5 API auth (D2) | the 5 mutating routes require `Authorization: Bearer` (hmac-compared) against the token resolved once: `PAA_API_TOKEN` or `PAA_HOME/api-token` (generated 0600 from the first byte); non-loopback refuses to start without the explicit env token; compose requires the token with a `:?` guard | 5908e2e, 598f408 |
| P2-6 the two decisions (D3/D4) | the lockdown air-gap check reordered first (the refusal reason the ledger records is the true one; the strict xfail retired); the four widenings (rm spellings were already covered; `git push -f`, schema-qualified DELETE, bare TRUNCATE) each with `_COVERED` cases; false-block rate to be measured on the P3 run | bb1eb77 |

## Disclosed, with reasons

- **The cost ceiling (P2-4's second knob) is not landed:** no cost signal exists at the recorder seam to enforce one against (the harness's model spend is inside the harness, not mediated); a mandate field with no consumer is exactly the budget-field audit finding this campaign closes. The pipelines' `RunLimits.max_tokens` is the token-cost enforcement precedent; the mandate-side ceiling lands with P3's real run.
- **The mandate *event* stays schema v1:** the mandate is granted at task-submit time; the sandbox is chosen at run time — a grant-time schema cannot truthfully carry a post-grant runtime fact. The isolation fact rides the bundle's mandate section, the doctor render, the flight record and the report.
- **Other unattended doors** (mcp/acp/eval/observe/thread) still warn-and-degrade: the plan scoped the refusal to `serve` + `record --unattended`; recorded as future work.
- **`Scope.tool_call_limit` has vocabulary + proxy consumers but no API grant path yet** — the P3 real-run seam decides where runtime-side enforcement lands.

## The review

REV-1 (independent, code + tests + live repros): **APPROVE-WITH-CHANGES** — 1 BLOCKER (the docker-compose deployment boots with `PAA_ALLOW_NON_LOOPBACK=1` and no token: the validator bricks it), 2 MAJOR (live_server_pass.py sends no Authorization; empty `PAA_API_TOKEN` accepted), 7 MINOR, 4 NIT. All three fixed + 5 minors fixed/document-disclosed in the improvement pass (`598f408`); the full disposition table in `reports/REV-1.md`.

## Evidence discipline

- **Fail-first:** every behavior change recorded natural RED at BASE (ImportError/TypeError for new APIs; 8-RED pattern-rows; 12-RED recursion wiring; the stash-verified runs in each WS report).
- **Citation rot swept:** ~80 re-anchors owed by the six workstreams' line shifts, including the continuation shorthands and the PINNED_ANCHORS re-pin; the configuration guide gained the three new env rows; conventions 76/76 green after.
- Scoped suites per workstream (see the WS reports): policy 323 adjacent; attest+sandbox+recorder 510; cli 274; sandbox/runtime/recorder/cli/config/compose 770; recursion-affected 567; recorder+ledger+api 162; api/cli/deployment/conventions/integration 673; improvement re-run 291.
- **Final gate (2026-12-17):** ruff clean · mypy strict clean (269 files) · full suite **7,522 passed / 246 skipped / 1 xfailed / 0 failed** (7,769 collected; the 246 skips are the documented no-service-container session — CI's gate (all) is the authority for the server-backed suites; the xfailed count dropped 2→1 because the retired policy xfail is green by design) · `scripts/status.py --check` green (regen committed) · conventions 76/76 · docs lock green.
