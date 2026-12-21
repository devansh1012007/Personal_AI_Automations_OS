# 00-mission — 20261221-completion

## Scope
Execute the agent-executable remainder of the PAA Master Completion Specification per the 2026-12-21 remaining-work audit: **B-list** (merge follow-ups), **C-list** (PR #70 acceptance debt), **D-list** (Phase 3 recovery/data lifecycle). E-list items are recorded in the ledger as future waves; all operator-gated items (G1, pilot, credentials) stay untouched. The audit document is at `/home/z/my-project/upload/REMAINING-WORK-AUDIT-20261221.md` (also mirrored in this folder as `audit-mirror.md`).

## Baseline (captured 2026-12-21, branch ops/20261221-completion off main @ 35783ab6)
- `ruff check src tests` → All checks passed!
- `mypy src` → Success: no issues found in 305 source files
- `scripts/status.py --check` → README.md block matches the generated block
- `scripts/verify_code_map_refs.py` → **15 broken references** (expected; this is task B2: CODE_MAP.md:7 rows citing orchestrator.py lines 1303/1603/2156/2278/2300/2435 (6 refs) and models/base.py:856-862 (1 ref), with duplicates)
- CI on main post-merge (B1): run `ci` for 35783ab6 completed **success** 2026-12-21T11:36:44Z; PR #70 checks all pass (gate minimal/dev/all, coverage floor 84, status, packaging, pip-audit, embed separation, ChatApp lifecycle, bundle-verify; `bundle-verify (trusted)` skipping as designed for untrusted contexts)
- Full pytest baseline: run in chunks (2-core sandbox exceeds single-call ceiling); recorded in gates/baseline-*.md
- Environment: repo `/home/z/my-project/paa`, repo-local `.venv` (pytest 9.2.0, ruff 0.17.8, mypy 2.5.0), no service containers → postgres/S3/otel-gated suites skip by design. NOTE: full-suite runs must be chunked (10-min tool ceiling).

## Commands (from AGENTS.md / ci.yml)
- Gate: `.venv/bin/python -m ruff check src tests` → `.venv/bin/python -m mypy src` → `.venv/bin/python -m pytest tests/ -q` → `.venv/bin/python scripts/status.py --check` → `.venv/bin/python scripts/verify_code_map_refs.py`
- Scoped: `.venv/bin/python -m pytest tests/<area>/test_x.py -q`; single test: `pytest tests/.../test_x.py::test_y -q`
- Sub-agents run scoped checks only; the orchestrator runs the full gate.

## Hotspots (single-writer)
- `README.md` build-status block — regenerated only via `scripts/status.py` (never hand-edited)
- `docs/agent-ops/BOARD.md` — register; orchestrator commits rows at wave boundaries
- `src/paa/runtime.py` (Runtime.build composition root) — Wave 2 C1 territory: ONE writer
- `src/paa/agents/orchestrator.py` — dispatcher + external invocation paths: ONE writer per wave
- `docs/adr/README.md` index, `docs/agent-ops/CODE_MAP.md`
- `tests/conventions/` lock files (import conventions, docs references)

## Plan items
| Item | Summary | Wave |
|---|---|---|
| B1 | CI-on-main verification (DONE — evidence recorded here) | closed at preflight |
| B2 | Re-pin 15 CODE_MAP.md anchors | W1 |
| B3 | Docs truth sweep: VISION/ROADMAP/gap register/BOARD + master-spec completion links; archive fully-implemented plan docs | W1 |
| C1 | Wire specialist installer into Runtime.build behind package_trust_boundary seam (DEEP) | W2 |
| C2 | Operator gate-row emission for pipeline RPC human-gate requests | W2 |
| C3 | Bearer delivery channel + cross-restart idempotency dedup + bearer-indexed token verify | W2 |
| C4 | Streamed-usage reconciliation for external children + legacy complete() usage-zero fidelity | W2 |
| C5 | ACP transcript digest beyond bounded preview + T3-contained command evidence | W2 |
| C6 | Crash-window reconciliation in specialist runtime | W2 |
| C7 | validate_blocks_for_adapter production reachability (likely disposition: deferred, gated on real multimodal use case) | W2 |
| D1 | §6.3 fault matrix: 10 fault classes, fail-first tests, documented recovery decisions | W3 |
| D2 | §6.1 portable backup/export/import/restore + interrupted-import recovery + clean-machine drill | W3 |
| D3 | §6.2 retention/compaction + bounded-growth evidence | W3 |
| D4 | §6.4 usage/cost truth remainder: provenance labels, aggregate accounting, malformed/late usage tests | W3 |
| E* | Attention ledger (§8.1), symbol extraction (§8.3), ACP editor seams (§7.1), hooks (§7.2), remote MCP (§7.3), broker-backed skill credentials (§7.4), ecosystem spikes (§7.5) | future waves (W4+) |

## Assumptions (logged as A-nnn)
- A-001: Repo access via PAT is authorized for the whole session; commits authored as devansh1012007 (pre-configured). Agents never push; the orchestrator pushes the branch and opens the PR.
- A-002: "3-4 phases" = recon + Waves 1–3 (B/C/D lists). E-list is out of this run's scope, recorded for future waves.
- A-003: No service containers this session; server-backed suites skip. CI's gate (all) remains the authority for env-gated paths (same posture as previous sessions recorded in BOARD.md).
- A-004: Operator-gated items are never silently implemented; they are surfaced in the final summary.

## Discipline
No band-aids (see templates/STANDING-ORDERS.md §"Quality"). Repo rules from AGENTS.md bind: strict mypy, ruff line-length 100, `path:line` doc citations must be exact and non-blank, no hand-editing the generated README status block, board rows updated at wave boundaries. Pre-existing known-stale references listed in AGENTS.md §"Known-stale references" are NOT chased.
