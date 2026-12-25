# 01-common — implementation agent contract (read fully before starting)

You are ONE implementation agent in a 9-agent wave. You own exactly ONE worktree, ONE branch, ONE PR.

## Read these first (in order)
1. `/home/z/my-project/work/PAA/AGENTS.md` (repo working agreement)
2. Your issue file: `docs/agent-ops/20261225-feature-wave/issues/NN.md` (in the OPS worktree below)
3. Your investigation report: `docs/agent-ops/20261225-feature-wave/reports/w0-investigation/ISSUE-NN.md`
4. `docs/agent-ops/20261225-feature-wave/00-mission.md` §Repo facts

## Your worktree & branch
- Worktree: `/home/z/my-project/work/wt/issue-NN` (branch `fix/NN-<slug>` already created from main).
- OPS worktree (READ-ONLY for you except your own report file): `/home/z/my-project/work/wt/ops` (branch ops/20261225-feature-wave).
  NEVER touch other agents' files; NEVER commit in the ops worktree (the orchestrator owns it).
- Python: use the worktree venv `.venv` (already `-e ".[dev]"` installed). Always `PYTHONPATH=src` for scripts/tests.

## Hard rules (violations = redo)
1. Identity: commits/PR are signed `devansh1012007 <devansh1012007@users.noreply.github.com>` (already configured — never change it; never add co-authors).
2. NEVER force-push. NEVER rebase onto main. You MAY `git merge origin/main` into your branch if main moved (first `git fetch origin`).
3. No new dependencies; uv.lock/pyproject.toml are untouchable.
4. `.github/workflows/*.yml` and `tests/conventions/*` are untouchable (your brief says if you have an exception).
5. Gate before every push: `ruff check src tests` = 0; `MYPYPATH=src PYTHONPATH=src .venv/bin/python -m mypy src` = 0
   (or at least the files you touched with the same strictness — full-src before final push);
   scoped `pytest tests/<touched> -q` green; before final push also run the suites named in your brief + `tests/conventions -q` + `tests/ci -q`.
6. If you add/remove any src/ or tests/ FILES (or change line counts materially): run
   `PYTHONPATH=src .venv/bin/python scripts/status.py --write` and commit the README.md change in the SAME push.
   (status --check is a CI job; a stale block fails CI.)
7. Docstrings: no docstring changes unless your code needs them; every removed/changed public behavior updates its docstring + any docs path:line citations that reference your code (tests/conventions/test_docs_references.py pins docs to code lines — repin rather than break).
8. Commit small and often (each milestone = 1 commit). Push after every milestone: `git push origin HEAD`.
9. PR: create with the gh CLI below. Title: conventional commits, imperative, end with `(#NN)`.
   Body must contain `Fixes #NN` plus: what changed, why, how tested, evidence (test names), scope boundary.
   Labels: exactly the labels of the issue (given in your brief).
10. Write your final report: OPS worktree path `docs/agent-ops/20261225-feature-wave/reports/w1-impl/IMPL-NN.md`
    (create the file only; do NOT git-commit the ops worktree): what you implemented, files touched,
    tests added, gate results, PR number, deviations from the brief with reasons.

## gh CLI
```
export GH_TOKEN=<given in your Task prompt>
GH=/home/z/my-project/tools/bin/gh
$GH pr create --repo devansh1012007/Personal_AI_Automations_OS --base main --head <branch> \
  --title "..." --body-file /tmp/prbody.md --label "<labels>"
```
- CI: check `$GH pr view <num> --repo ... --json statusCheckRollup,mergeStateStatus`.
- If checks stall (cancelled/queued forever): `$GH run rerun <run-id>` on the cancelled run and WAIT.
  Do NOT `gh workflow run ci.yml` while a PR-event run exists (concurrency groups kill each other).
- If CI fails on unrelated main breakage: `git fetch origin && git merge origin/main` (no-ff is fine), fix, push.
- If your PR's failing check is `status --check`: run scripts/status.py --write again, commit, push.

## If you cannot finish everything in the brief
Implement in the brief's milestone ORDER; commit+push each milestone; if you run out of runway, finish the
current milestone cleanly (gates green), note the remainder in your report + PR body ("Partially implements
#NN: <done> — remaining: <not done>"), and do NOT claim more than you delivered. Never leave the tree dirty
or gates red at the end.

## Quality bar
- Every claim in your report/PR body must be true and verifiable (test names, file:line).
- Prefer minimal, surgical diffs on the investigation's recommended plan; do not refactor unrelated code.
- New tests follow the existing test style in the touched suites (fixtures, naming, markers).
