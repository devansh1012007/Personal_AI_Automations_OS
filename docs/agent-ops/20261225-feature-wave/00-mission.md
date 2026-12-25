# 00-mission — 20261225-feature-wave

## Mission
Fix the 9 remaining open, PR-unlinked issues in devansh1012007/Personal_AI_Automations_OS,
one PR per issue, signed `devansh1012007`, all PRs mergeable with green CI.
Wave methodology: investigate (done) -> implement (parallel agents) -> independent review -> fix -> re-review -> optimize.

## Scope (9 issues, one branch + one PR each)
| Task | Issue | Title (short) | Branch | Worktree |
|---|---|---|---|---|
| T-57 | #57 | live token streaming + loading animation + step/status | fix/57-live-token-streaming | work/wt/issue-57 |
| T-58 | #58 | Docker: TUI + real embeddings by default | fix/58-docker-tui-embeddings | work/wt/issue-58 |
| T-61 | #61 | TUI typed input invisible; more themes | fix/61-typed-input-themes | work/wt/issue-61 |
| T-62 | #62 | session naming: model-generated or user-set, configurable | fix/62-session-naming | work/wt/issue-62 |
| T-64 | #64 | chat agent: tools, MCP, file edits, shell | fix/64-chat-agent-tools | work/wt/issue-64 |
| T-87 | #87 | stop silent failures: skips/dry-run/unsandboxed visible | fix/87-silent-failure-visibility | work/wt/issue-87 |
| T-109 | #109 | one tested external coding-harness adapter + golden path | fix/109-coding-harness-adapter | work/wt/issue-109 |
| T-110 | #110 | wire .paa/policy.toml into run/attest/verify | fix/110-policy-toml-wiring | work/wt/issue-110 |
| T-111 | #111 | pre-signing evidence redaction + omission accounting | fix/111-evidence-redaction | work/wt/issue-111 |

Out of scope: issues #88 #93 #98 #99 #100 (covered by the parallel session's PRs #247-#251);
existing open PRs by the owner are never modified by us.

## Repo facts (verified at preflight + carried from 20261224-ux-fixes run)
- Python >= 3.12, src-layout `src/paa`, uv-managed (`uv.lock` frozen; CI runs `uv lock --check`; NO new dependencies ever).
- Gate commands (AGENTS.md): `ruff check src tests` (0 findings), `mypy src` (strict, 0 errors), full `pytest tests/`.
- Per-worktree venv `.venv` (uv, python 3.12, `-e ".[dev]"` installed). Run tests:
  `cd <worktree> && PYTHONPATH=src .venv/bin/python -m pytest tests/<scoped> -q`
  ruff: `.venv/bin/python -m ruff check src tests`; mypy: `MYPYPATH=src PYTHONPATH=src .venv/bin/python -m mypy src` (scoped: pass specific files).
- `status (--check)` CI job: README status block must match real counts — after any PR that adds/removes
  src/tests files: `PYTHONPATH=src .venv/bin/python scripts/status.py --write`, commit README.md.
- Storage parity lock: schema_sqlite.sql and schema_postgres.sql must stay identical.
- LIKE patterns only via `storage/relational/like.py` helpers.
- New `if TYPE_CHECKING:` blocks must be classified in TYPE_CHECKING_CLASSES the same commit.
- Docstrings load-bearing (RFC/ADR citations); `class X(str, enum.Enum)` not StrEnum; NewType IDs.
- Hotspots — never edit: uv.lock, pyproject.toml, .github/workflows/*.yml, tests/conventions/*,
  storage/relational/schema_*.sql (only if a task truly needs it, then BOTH files).
  EXCEPTION (verified safe, additive-only): `.github/actions/paa-verify/action.yml` composite action
  is NOT workflow-pinned beyond "five inputs exist" assertions (tests/ci/test_workflow_shape.py:275-279).
- New EventType members have a 4-frozenset blast radius (chat/session.py, ledger/replay.py, ledger/recovery.py,
  test tuples) — only add when a task truly needs one, and wire it everywhere the same commit.
- Event/payload additive-only discipline: additive payload keys (ADR-0054 precedent); no rewriting old rows.
- Git: identity devansh1012007 <devansh1012007@users.noreply.github.com> (worktrees inherit repo config).
  Credential helper installed (PAT). NEVER force-push. Merging origin/main into your branch IS allowed.
- gh CLI wrapper: /home/z/my-project/tools/bin/gh (export GH_TOKEN=... — the token is in the run folder
  scripts; agents get it in their briefs).
- CI mechanics (learned 2026-12-24): pull_request pipeline stalls sometimes; if PR checks hang as
  cancelled/stalled, `gh run rerun <id>` the cancelled run and wait — do NOT `gh workflow run ci.yml`
  while a PR-event run exists (concurrency groups cancel each other = churn).
- Push-first strategy: commit small, push often; sandbox recycles kill agents but pushed branches survive.

## Wave plan
- W0 investigation: DONE — 9 reports in reports/w0-investigation/ISSUE-NN.md (file:line evidence).
- W1 implementation: 9 parallel agents, one per issue. Each: read issue + investigation report +
  AGENTS.md, implement, gate (ruff/mypy/pytest scoped then full-ish), regen status block, commit+push,
  create PR (title `feat(...)`/`fix(...)` per type, body with `Fixes #NNN`, labels copied from issue),
  write report reports/w1-impl/IMPL-NNN.md.
- W2 review: reviewer agents per PR (blocker/major/minor findings with file:line).
- W3 improve: fix all findings, re-gate, push.
- W4: re-review + optimization verdicts.
- Gate at wave end: all 9 PRs green + mergeable; ops folder pushed; PROGRESS.md updated in download/.

## Commands (per worktree)
- Scoped tests: `PYTHONPATH=src .venv/bin/python -m pytest tests/<dir> -q`
- Full-ish pre-push: `PYTHONPATH=src .venv/bin/python -m pytest tests/ -o addopts="--strict-markers --strict-config" -o faulthandler_timeout=30 -q` (long; at minimum run the touched suites + tests/conventions + tests/ci)
- ruff/mypy: as above (mypy full-src before push)
- Status block: `PYTHONPATH=src .venv/bin/python scripts/status.py --write`
- PR view checks: `$GH pr view <n> --json statusCheckRollup,mergeStateStatus`

## Recovery record (2026-12-25, orchestrator)
Sandbox recycled after wave-0 was pushed: local worktrees/venvs lost; ops branch + all 9
investigation reports + 9 briefs were safe on origin (commit 8946c4b3). Recovery done:
re-clone at /home/z/my-project/work/Personal_AI_Automations_OS (persistent location),
9 worktrees at /home/z/my-project/work/wt/issue-NN on canonical fix/NN-slug branches cut
from main @ cdf85402, per-worktree venv (uv, 3.12, .[dev]) rebuilt, identity
devansh1012007 set per worktree, token remote configured, gh CLI now persistent at
/home/z/my-project/tools/bin/gh. Implementation wave (wave 1) starts now in batches of 3.
Main moved f06d8a7f -> cdf85402 between recycle (PRs #247-#251 merged: issues #93/#98/#99/#100/#88 closed).
Baseline from pre-recycle session still valid for f06d8a7f; new baseline for cdf85402: ruff 0, mypy 0
verified by each PR's CI (gate minimal job). Lesson applied: agents push every milestone immediately.
