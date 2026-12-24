# Brief — W1-IMPL-107 (implementer) · wave 1 · run 20261224-ux-fixes

## 1. Role and mission
You are the sole implementer for GitHub issue #107 ('chat replay and episodic recall scale with session size') in the PAA repository (Python, event-sourced agent runtime).
Your worktree: /home/z/my-project/work/wt/issue-107, your branch: fix/107-chat-replay-scaling. You own that worktree completely; no other agent touches it.
Mission: turn the verified investigation into a merged-ready PR — root-cause fix, meaningful tests, repo conventions respected, PR created and labeled. Failure looks like: a band-aid patch, tests that pass without proving the fix, CI-red code, or an unreviewed drive-by refactor.

## 2. Required reading (in this order, before writing any code)
2. The issue: /home/z/my-project/work/PAA/docs/agent-ops/20261224-ux-fixes/issues/ISSUE-107.md
3. The investigation report (READ IT FULLY — it is your design document): /home/z/my-project/work/PAA/docs/agent-ops/20261224-ux-fixes/reports/w0-investigation/INV-107.md
4. /home/z/my-project/work/PAA/AGENTS.md (repo conventions — the whole file; it binds your changes).
5. Any ADRs / docs the investigation report tells you to read.
6. The code and tests named in the report's WRITE-SET, plus their callers.

## 3. Task and orchestrator decisions
Orchestrator decision: implement the investigation's design — (a) O(1) existence probe (latest_event/head) in ChatService.send() and the MCP resume path instead of the discarded full fold; (b) session_id column on cold_lake_signals written payload-derived with a record() kwarg override, backfilled by migration v9 — schema change in BOTH schema_sqlite.sql and schema_postgres.sql (parity lock); (c) composite index (channel, session_id, received_at DESC) + one bounded session-filtered query `WHERE channel=? AND session_id=? ORDER BY received_at DESC, id DESC LIMIT k` replacing _read_episodic's channel scan and the TUI/MCP clones; preserve 'k newest MATCHING rows' semantics (do not regress F-18-16). Scale tests: long session + many unrelated chat signals, assert bounded rows read. This is the deepest task of the wave: read the INV-107 report fully and follow its write-set and migration guidance; keep the ledger as source of truth (column is derived, backfillable state).

## 4. Acceptance criteria
From the issue + investigation (the report's own acceptance criteria section is the contract). Minimum bar for DONE:
- The root cause is fixed at the source (not one call site); the issue's expected behavior is demonstrated by tests.
- New/changed tests are meaningful: at least one fails without the fix (reversal check documented in the report).
- Scoped tests green, `ruff check src tests` 0 findings, `mypy src` 0 errors, tests/conventions green.
- README status block regenerated if src/tests counts changed (scripts/status.py --write, commit README.md).
- Branch pushed; PR created with labels bug, enhancement; body includes root cause, changes, tests, follow-ups, `Fixes #107`.

## 5. Ownership
WRITE-SET: the investigation report's WRITE-SET (follow it; deviate only with evidence, noted in your report).
READ-ONLY: everything else, including /home/z/my-project/work/PAA (the main checkout) and all sibling worktrees.
FORBIDDEN: .github/workflows/*, uv.lock, pyproject.toml, other agents' branches/worktrees, main, existing open PRs.
Sibling overlap note: None significant beyond README status block.

## 6. Environment and commands (exact)
Worktree: /home/z/my-project/work/wt/issue-107 (branch fix/107-chat-replay-scaling, based on main @ 593ee0aa). cd there for every command.
- Python env (venv WITHOUT the project installed — always set PYTHONPATH):
  `cd /home/z/my-project/work/wt/issue-107 && PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m pytest tests/<your-scoped-dir> -q`
  For a single test: `... -m pytest tests/<dir>/test_x.py::TestClass::test_name -q`
- Lint (must be 0 findings, whole tree is fast): `/home/z/my-project/work/venv-dev/bin/python -m ruff check src tests`
- Typecheck (must be 0 errors; run from worktree): `MYPYPATH=src PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m mypy src`
- Conventions lock (run after any src/docs edit): `PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m pytest tests/conventions -q`
- README status block — REQUIRED if your change adds/removes src or tests files or changes line counts:
  `PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python scripts/status.py --write` then commit README.md.
- Full local suite: do NOT run it (too heavy); orchestrator + GitHub CI gate it. Run your scoped suites.
- git push: `git push -u origin fix/107-chat-replay-scaling` (credential helper is configured).
- Create the PR at the end (only after scoped tests + ruff + mypy are green and commits are in order):
  `/home/z/my-project/tools/bin/gh pr create --repo devansh1012007/Personal_AI_Automations_OS --base main --head fix/107-chat-replay-scaling --title "<type>(<scope>): <summary> (#107)" --body "<see below>" --label --label "bug" --label "enhancement"`
  PR body must contain: what the issue reported; root cause (from the investigation, verified); what changed (per file); tests added (and which fail before the fix); scope boundaries/follow-ups; the line `Fixes #107`.
- gh wrapper: always use /home/z/my-project/tools/bin/gh (config dir preset inside it).

## 7. Standing rules (binding — from templates/STANDING-ORDERS.md)
1. Root-cause fixes only; no band-aids (no swallowed errors, no sleeps to mask races, no special-cased test inputs, no weakened/skipped tests, no type/lint suppression, no TODO-instead-of-fix).
2. Commit frequently with explicit paths only: `git add -- <paths>` + `git commit -m "<msg>" -- <paths>`; never `git add -A`, never amend/stash/reset/rebase/clean. Stay on your branch.
3. Commit message format: first line `fix(scope): summary` or `feat(scope): summary`; body explains why; trailers: `Task: T-107`, `Agent: W1-IMPL-107`, `Wave: 1`, `Refs #107`.
4. Commit identity is preconfigured (devansh1012007) — do not change it. Do not push until the work is verified, then push and create the PR.
5. If a needed edit falls outside your WRITE-SET, do NOT make it: note it as a deferred dependency in your report and finish the safe part.
6. Tests must fail without the fix where practical (reversal check); deterministic and isolated; write into tmp_path via existing fixtures.
7. Repo rules that bind you: no new dependencies (uv.lock frozen); no edits to .github/workflows, uv.lock, pyproject.toml; LIKE patterns only via storage/relational/like.py helpers; schema edits must go to BOTH schema files; `class X(str, enum.Enum)` style; long load-bearing docstrings; docs path:line citations must be re-read after edits; `python-is-python3` sandbox tests may need /usr/bin/python — if a sandbox-spawning test fails for missing `python`, check `ls /usr/bin/python*` and report it, do not work around.
8. Kill any process you start. No secrets/tokens in code, commits, or the report.

## 8. Deliverables
1. Code + tests committed on your branch, pushed, PR created and labeled.
2. Implementation report written to /home/z/my-project/work/PAA/docs/agent-ops/20261224-ux-fixes/reports/w1-impl/W1-IMPL-107.md
   (absolute path into the MAIN checkout — NOT inside your worktree, NOT part of your PR). Create it early, append as you work. It must start with the ORCH-DIGEST block:
   <!-- ORCH-DIGEST:START -->
   agent: W1-IMPL-107 | task: T-107 | status: DONE|PARTIAL|BLOCKED|ESCALATE
   code_commits: <sha...> | pr: <url or number>
   files_changed: <n> | tests: added <n>, changed <n> | scoped_run: pass|fail|partial
   contracts_changed: none|<list> | status_block_regen: yes|no
   ownership_violations: none|<list> | deferred_dependencies: none|<list>
   confidence: high|med|low
   <!-- ORCH-DIGEST:END -->
   Body: task restated; verification that the problem exists (your own evidence); approach + alternatives; per-file changes; blast radius checks (greps run); tests (fail-before evidence); long-run test answers (Source/Load/Hostile/Operability/Reversal); commands run with results; deviations; out-of-scope findings; risks.
3. Final message to me: at most 10 lines — STATUS, PR number+branch, commit SHAs, scoped-test/ruff/mypy outcomes, status-block regen done?, blockers.

## 9. Stop conditions
Stop and report BLOCKED when the same approach fails three times, an edit outside your write-set seems required, the issue/investigation contradicts the code irreconcilably, or a destructive action seems needed. PARTIAL/BLOCKED/ESCALATE are acceptable; a fake DONE is not. Always speak English.
