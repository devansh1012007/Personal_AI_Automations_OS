# Brief W1-IMPL-02 — VISION.md + ROADMAP.md truth sweep (Task T-102, plan item B3-part1)

## Why
Plan §8.4: docs must not contradict merged code. Investigation W0-INV-02 produced an ordered edit list: VISION = 6 edits (version drift 4.1→4.2.0, Event-export "Planned"→JSONL shipped, future-tense→landed ×2, Horizon-0 packages understated), ROADMAP = 9 edits (4 stale future-tense rows, 2 false "Not true yet" claims, stale measured block). Every claim must cite evidence (tests, CI, commits).

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-02-docs-truth.md` — IN FULL; execute its VISION/ROADMAP edit list; verify each claim yourself before writing it (reports are hypotheses until checked)
4. `AGENTS.md` §"Known-stale references" — those are off-limits to "fix"

## Task
1. Apply the VISION edits and ROADMAP edits from INV-02's list, independently re-verifying each underlying fact (rg the code, read the cited tests, check the board). If an INV-02 proposed edit does not verify, do NOT apply it — record it in your report as disputed with evidence.
2. Rules: every `path:line` you add must be exact and non-blank (AGENTS.md:488-504); no status upgrade without evidence; "unverified" is an acceptable label; keep the files' existing tone/structure; do NOT touch README.md (generated status block territory), docs/plans/ (other agents own those this wave), BOARD.md, or CODE_MAP.md.
3. Self-verify: `.venv/bin/python -m pytest tests/conventions -q` (docs-reference lock) and `.venv/bin/python scripts/status.py --check` must stay green.
4. Commit your files with explicit paths + trailers (Task: T-102, Agent: W1-IMPL-02, Wave: 1, Report: <path>).

## Ownership
WRITE-SET: `docs/VISION.md`, `docs/ROADMAP.md` + your report file `docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-02-T-102.md`. FORBIDDEN: all else, notably README.md, docs/plans/**, docs/agent-ops/** (except your report), docs/Audit/**.

## Acceptance
- INV-02's applicable edits applied or explicitly disputed with evidence
- tests/conventions green; status --check green
- commit + report with ORCH-DIGEST; final message ≤8 lines
