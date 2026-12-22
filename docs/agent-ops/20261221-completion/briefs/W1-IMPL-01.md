# Brief W1-IMPL-01 — Re-pin CODE_MAP.md anchors (Task T-101, plan item B2)

## Why
`scripts/verify_code_map_refs.py` reports 15 broken references, but investigation W0-INV-01 found the rot is wider: entire rows 7 and 38 are stale (~45 refs wrong-but-passing) plus script-invisible drift in rows 5/6/8/17/39/49. The map is the run-trail's navigation aid; Wave-2+ agents rely on it being accurate. This MUST land before any Wave-2 orchestrator edits (D-006 sequencing).

## Required reading (in order)
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md` — ALL of it; you ARE allowed to commit your own work per its git section
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-01-codemap.md` — IN FULL; it contains the verified old→new mapping tables and drift findings; verify each mapping yourself against the current files before applying (reports are hypotheses until checked)
4. `AGENTS.md:488-504` — "a corrected reference has to be read and not merely re-numbered"

## Task
1. Apply the re-pin to `docs/agent-ops/CODE_MAP.md` from INV-01's tables: fix ALL flagged refs, re-state rows 7 and 38 fully (they are wholesale stale), and correct the drift found in rows 5/6/8/17/39/49. Every anchor you write: `rg -n` the construct, READ the target line, quote-check it. House rule: never ship an anchor you have not read.
2. Keep row format/conventions exactly as the file already uses. Do not reformat, do not touch other rows.
3. Self-verify: `.venv/bin/python scripts/verify_code_map_refs.py` → must print 0 broken references (exit 0). Then `.venv/bin/python -m pytest tests/conventions/test_docs_reference_lookup.py tests/conventions -q` if docs-adjacent (docs/agent-ops is excluded from that lock, but run it anyway to prove no collateral).
4. Do NOT wire verify_code_map_refs.py into CI (INV-01 recommends it stay a wave-boundary script gate; CI wiring is an operator decision — noted in your report, not implemented).
5. Commit: `git add -- docs/agent-ops/CODE_MAP.md && git commit -m "docs(ops): re-pin CODE_MAP.md anchors post-PR70 (B2; rows 7/38 restated, drift rows 5/6/8/17/39/49 corrected)" -- docs/agent-ops/CODE_MAP.md` with trailers `Task: T-101`, `Agent: W1-IMPL-01`, `Wave: 1`, `Report: docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-01-T-101.md`.

## Ownership
WRITE-SET: `docs/agent-ops/CODE_MAP.md` + your report file `docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-01-T-101.md`. FORBIDDEN: everything else (other agents own VISION/ROADMAP/BOARD/plans/spec files this wave).

## Acceptance
- verify_code_map_refs.py exit 0, 0 broken
- every changed anchor re-read and correct (spot-checkable)
- commit with trailers; report with ORCH-DIGEST; final message ≤8 lines
