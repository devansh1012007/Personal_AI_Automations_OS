# 00-mission — 20261224-ux-fixes

## Mission
Fix 13 selected open, PR-unlinked issues in devansh1012007/Personal_AI_Automations_OS,
one PR per issue, signed `devansh1012007`, all PRs mergeable with green CI.
Wave methodology: plan -> implement (parallel agents) -> independent review -> fix -> re-review -> optimize -> gate.

## Scope (13 issues, one branch + one PR each)

| Task | Issue | Title (short) | Branch | Worktree |
|---|---|---|---|---|
| T-211 | #211 | TUI dashboard appends full table per refresh | fix/211-tui-dashboard-redraw | work/wt/issue-211 |
| T-208 | #208 | acp opencode refuses installed OpenCode vs pinned adapter | fix/208-acp-opencode-version | work/wt/issue-208 |
| T-207 | #207 | context-density gate parks trivial explicit goals | fix/207-context-density-gate | work/wt/issue-207 |
| T-205 | #205 | plan step FAILED though artifact written; critic reason unrecorded | fix/205-critic-rejection-reason | work/wt/issue-205 |
| T-206 | #206 | daemon never resumes task after human gate cleared | fix/206-daemon-resume-after-gate | work/wt/issue-206 |
| T-125 | #125 | TUI live stream O(n^2) re-render per turn | fix/125-tui-stream-rerender | work/wt/issue-125 |
| T-122 | #122 | plain rail truncates by codepoints vs display cells (CJK) | fix/122-cjk-truncation-parity | work/wt/issue-122 |
| T-107 | #107 | chat replay + episodic recall scale with session size | fix/107-chat-replay-scaling | work/wt/issue-107 |
| T-106 | #106 | stub composition workers reported COMPLETED | fix/106-stub-workers-status | work/wt/issue-106 |
| T-104 | #104 | enforce skill risk thresholds before high-risk skills | fix/104-skill-risk-thresholds | work/wt/issue-104 |
| T-85 | #85 | unpinned marketplace fetch picks lexicographic last version | fix/85-marketplace-version-select | work/wt/issue-85 |
| T-84 | #84 | daemon.json grants --host-uds=all to sandbox workers | fix/84-host-uds-all | work/wt/issue-84 |
| T-82 | #82 | WorkerContextBuilder unreachable; boundary docs overclaim | fix/82-worker-context-builder | work/wt/issue-82 |

Out of scope: the other 14 open unlinked issues (e.g. #58, #61, #62, #64, #87, #88, #93, #98, #99, #100, #109, #110, #111, #57) —
they stay untouched. Existing open PRs by the owner (or dependabot) are never modified by us.

## Repo facts (verified at preflight)
- Python >= 3.12, src-layout `src/paa`, uv-managed (`uv.lock` is frozen; CI runs `uv lock --check`).
- Gate commands (AGENTS.md:26-28): `ruff check src tests` (0 findings), `mypy src` (strict, 0 errors), full `pytest tests/`.
- CI matrix: minimal / dev / all install shapes + coverage floor 84 + gitleaks + pip-audit + packaging + status(--check).
- `status (--check)` job: README status block must match actual counts — every PR that adds/removes src/tests files or lines
  must run `python scripts/status.py --write` (needs the dev venv + `PYTHONPATH=src`) and commit README.md.
- Storage parity lock: schema_sqlite.sql and schema_postgres.sql must stay identical (tests/storage/test_schema_parity.py).
- LIKE patterns only via `storage/relational/like.py` helpers.
- New `if TYPE_CHECKING:` blocks must be classified in TYPE_CHECKING_CLASSES the same commit.
- Docstrings load-bearing (RFC/ADR citations); `class X(str, enum.Enum)` not StrEnum; NewType IDs; no new dependencies (uv.lock frozen).
- Conventions suites live in tests/conventions/ (import conventions, docs path:line references — run-folder docs/agent-ops/ excluded).
- paa_home fixture isolates state; tests write to tmp_path; no session-scoped state.
- Shared dev venv: /home/z/my-project/work/venv-dev (no project install). Run tests with:
  `cd <worktree> && PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m pytest tests/<scoped> -q`
  ruff/mypy: `/home/z/my-project/work/venv-dev/bin/python -m ruff check src tests` and
  `MYPYPATH=src PYTHONPATH=src /home/z/my-project/work/venv-dev/bin/python -m mypy src` (scoped: pass specific files).
- Git: identity devansh1012007 <devansh1012007@users.noreply.github.com> configured repo-wide. Credential helper installed.
- gh CLI wrapper: /home/z/my-project/tools/bin/gh (GH_CONFIG_DIR preset).
- BASE_SHA: 593ee0aa (main, 2026-12-23). main is green in CI.

## Commands discovered (AGENTS.md + CI)
- Full gate: ruff check src tests; mypy src; pytest tests/ -o addopts="--strict-markers --strict-config" -o faulthandler_timeout=30
- Scoped: pytest tests/<dir> -q; pytest tests/<dir>/test_x.py::test_y -q
- Status block: PYTHONPATH=src venv-dev/bin/python scripts/status.py --write  (after src/test file changes)
- CI: gate(minimal/dev/all), coverage floor 84, gitleaks, pip-audit, packaging, status --check, ChatApp regression, bundle-verify.

## Hotspots (single-writer files — never edit in our PRs)
- uv.lock, pyproject.toml (no new deps allowed)
- .github/workflows/*.yml (structural test pins install shapes)
- storage/relational/schema_*.sql (parity lock; only if a task truly needs it, then BOTH files)
- README.md status block (regenerate via scripts/status.py --write per PR that changes counts)
- tests/conventions/* (locks; do not weaken)

## Baseline
Recorded in /tmp/baseline.log and mirrored below after completion (ruff/mypy/pytest at BASE_SHA on main).
Pre-existing failures, if any, are the baseline; our PRs must not add new failures.

## Assumptions
A-001: "focus on 10-13" is satisfied by these 13 (all ux-labelled unlinked issues first, then the P1/P2/security bugs).
A-002: PRs are mergeable when CI green and no conflicts with main; the repo owner merges.
A-003: Direct doc commits to main are allowed for the run folder (owner's own pattern), pushed in batches at wave boundaries.
A-004: The user's "status:todo" filter could not be re-verified (project status field not queryable with this token);
selection driven by ux-label + priority + issue text instead.

## Safety
- Never touch other agents' worktrees/branches; never force-push; never edit existing open PRs.
- No secrets in code/reports/commits. No new third-party dependencies.
