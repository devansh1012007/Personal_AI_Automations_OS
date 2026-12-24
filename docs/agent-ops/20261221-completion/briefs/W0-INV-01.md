# Brief W0-INV-01 — CODE_MAP anchor re-pin (plan item B2)

## Why
`scripts/verify_code_map_refs.py` reports 15 broken `docs/agent-ops/CODE_MAP.md` references (baseline 2026-12-21, this branch). Commit 886cee83 records the cause: anchors predate review-fix insertions in `src/paa/agents/orchestrator.py`. Wave 1 will fix them; you produce the exact, verified fix map.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md` (all of it)
2. `docs/agent-ops/20261221-completion/00-mission.md` (baseline + scope)
3. `AGENTS.md` lines 488–504 ("A `path:line` in the documentation is a promise") — house rule: a corrected reference must be READ, not merely re-numbered
4. `docs/agent-ops/CODE_MAP.md` (whole file)
5. Run `.venv/bin/python scripts/verify_code_map_refs.py` yourself; reconcile with this baseline list: CODE_MAP.md:7 rows citing `src/paa/agents/orchestrator.py` lines 1303, 1603, 2156, 2278, 2300, 2435 (each appears twice — dedup) and CODE_MAP.md:38 citing `src/paa/models/base.py:856-862`.

## Task
1. For EVERY broken anchor: read the CODE_MAP row, identify the construct it cites (function/class name in the row text), locate that construct's current line in the target file (`rg -n "def <name>" src/paa/agents/orchestrator.py` etc.), READ the new line and quote it. Produce a table: row | file | old line | new line | text at new line | verification.
2. Audit `scripts/verify_code_map_refs.py` itself: what exactly does it check (blank line? existence only?) and is it wired into CI (grep `.github/workflows/`)? If it is NOT in CI, that is a FINDING (the audit calls it "a script gate, not CI") — evaluate what wiring it in would take, and whether tests/conventions/ is the right home instead.
3. Sweep CODE_MAP.md for rows that PASS the script but whose cited line no longer holds what the row claims (the script cannot catch semantic drift — human work). Check rows pointing at files touched by PR #70 waves (orchestrator, models/base, pipelines, runtime, marketplace, skills). List any suspect rows with evidence.
4. Give the implementer an exact WRITE-SET (expected: `docs/agent-ops/CODE_MAP.md` alone) and acceptance criteria: `verify_code_map_refs.py` → 0 broken; every changed anchor re-read and correct.

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-01-codemap.md`. Read-only everywhere else. No commits, no pushes. You may run scoped read-only commands (rg, sed, the verifier, git log/show/blame).

## Deliverable
Report at the path above using `templates/REPORT.md`, starting with the ORCH-DIGEST block. Evidence tags `[VERIFIED path:line]` / `[RAN cmd -> result]`. COMMS: append protocol per COMMS.md header (≤6 lines). Final message ≤8 lines: STATUS | W0-INV-01 | B2-investigation | report path | key facts | blockers.
