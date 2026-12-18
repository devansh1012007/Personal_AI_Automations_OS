# P2: containment honesty — the unattended refusal, the isolation fact everywhere, the cross-process depth guard, the tool-call quota, and API bearer auth (Phase 2 of the next-phases plan)

Run `20261217-p2-containment-honesty` · branch `ops/20261217-p2-containment-honesty` · BASE `5f8b2c9` (main at PR #27) · adopted plan `docs/plans/2026-12-15-paa-next-phases.md` §4 (P2-1..P2-6; D2/D3/D4 follow the plan's recommendations).

## What lands

1. **P2-1 — the unattended refusal.** `get_sandbox(unattended=…)` refuses by name when `auto` can only land on a backend without real containment (`ProcessSandboxRefused`: names the backend, the advisory class, the `PAA_ALLOW_PROCESS_SANDBOX=1` hatch) instead of degrading silently; `paa serve` is unattended by construction; `paa record run|proxy --unattended` is the explicit CI opt-out (F-007: entry-point declaration, never env sniffing); the runtime's probe-timeout fallback leg refuses for unattended boots. Interactive runs keep the loud degrade.
2. **P2-2 — the isolation fact on every surface.** The attested bundle's signed mandate section carries `isolation` (backend, level, real_containment — additive key, golden never null-widened); `paa doctor` and the init wizard render the containment-class row ("advisory containment — workspace jail only … docs/adr/0006" for the process backend); the §6.2 run report's item 5 renders the class; the recorder notes `real_containment`.
3. **P2-3 — RecursionGuard wired at the cross-process seam.** The one env builder all four backends share carries `PAA_RECURSION_DEPTH` (child = own + 1) and refuses a spawn past the operator's `absolute_recursion_ceiling` **before any process exists**; the name is reserved at every env door and unforgable through the Python API; the three guards reconcile (DelegationRegistry 2 · MAX_COMPOSITION_DEPTH 8 · this 4); the hostile-child boundary is stated plainly.
4. **P2-4 — the per-run tool-call quota.** `Scope.tool_call_limit` (golden-safe vocabulary) + `paa record run --tool-call-limit N` + the proxy's deterministic refusal: the (N+1)th mediated call is refused **before policy weighs it** with a `policy_denied` ledger event (resolution `denied_quota`, limit + executed count named), counted on executed calls only, shared across proxies through the run's own hash-chained record.
5. **P2-5 (D2) — API bearer auth.** The five mutating routes (`POST /tasks`, gate, correction, signals, memory/drain) require `Authorization: Bearer <token>` (hmac-compared) — even on loopback, because the bind constrains the network path, not the principal; the token resolves once: `PAA_API_TOKEN` or `PAA_HOME/api-token` (generated, 0600 from the first byte); non-loopback refuses to start without the explicit env token; the compose deployment requires it with a `:?` guard; `live_server_pass.py` carries it.
6. **P2-6 (D3/D4) — the two decisions.** The lockdown air-gap check runs FIRST (the recorded refusal reason is the true one; the strict xfail that pinned the reorder since W2-FIX-03 is retired); the pattern widenings (`git push -f`, schema-qualified `DELETE FROM`, bare `TRUNCATE`) each with `_COVERED` cases; false-block rate scheduled for the P3 run.

## Verification

- **Fail-first discipline:** every workstream recorded natural RED at BASE (ImportError/TypeError on the new APIs; 8-RED pattern rows; 12-RED recursion wiring; stash-verified runs in each WS report).
- **Independent review REV-1: APPROVE-WITH-CHANGES** (1 BLOCKER / 2 MAJOR / 7 MINOR / 4 NIT; A–E verifications CONFIRMED) — the blocker (docker-compose boots with no token: the validator bricks it) and both majors (live-pass Authorization header; empty `PAA_API_TOKEN` accepted) **fixed in the improvement pass**, five minors fixed or document-disclosed; full table in `reports/REV-1.md`.
- **Citation discipline:** ~90 re-anchors owed by the line shifts (both waves, including the continuation shorthands and the PINNED_ANCHORS re-pin); the configuration guide gained the three new env rows; conventions 76/76.
- **Gates:** ruff clean · mypy strict clean (269 files) · docs lock green · `scripts/status.py --check` green (regen committed) · full-suite numbers in the merge discussion (the 246 skips are the no-service-container session; CI's gate (all) job is the authority for the server-backed suites).

## Disclosed, by design

- The plan's **cost ceiling** is not landed: no cost signal exists at the recorder seam (the harness's model spend is inside the harness); a mandate field with no consumer is exactly the budget-field audit finding this campaign closes — the pipelines' `RunLimits.max_tokens` is the enforcement precedent; the mandate-side ceiling lands with P3's real run.
- The mandate **event** stays schema v1 (a grant-time schema cannot truthfully carry a post-grant runtime fact — the isolation rides the bundle/doctor/flight-record/report).
- **Other unattended doors** (mcp/acp/eval/observe/thread) still warn-and-degrade — the plan scoped the refusal to serve + record; future work.
- D4's false-block rate and the token-location-in-401 judgment call are recorded for the P3 run.

Full run trail in `docs/agent-ops/archive/20261217-p2-containment-honesty/` (mission, ledger, COMMS, per-WS reports, REV-1 + disposition, SUMMARY).
