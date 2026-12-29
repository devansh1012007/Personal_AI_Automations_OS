# 00-mission — run 20261229-issues

Orchestrator: Z CLI (z.ai). Operator: devansh1012007. Run id: 20261229-issues (run folder `ops-20261229-issues`; earlier briefs say "issue-sweep" in a title line only).
Repo: devansh1012007/Personal_AI_Automations_OS (public, default `main`). Base: `8eeaf897` (2026-12-29).

## Objective
Fully fix every issue returned by GitHub search `state:open -linked:pr` (6 issues), with exactly
ONE pull request per issue, each PR independently green on the 9 required checks, auto-merge
armed, merged without bypass. Each issue is closed by its PR (`Closes #N`).

| Issue | Title (short) | PR | Branch / worktree | State at start |
|---|---|---|---|---|
| #290 | OpenCode probe: banner in details, PATH-resolved binary, probe-to-spawn gap | NEW | `fix/290-opencode-probe-hygiene` → `wt/fix-290-opencode-probe` | 2 fix commits on main tagged (#290); issue open |
| #303 | Codex: move to ACP adapter, pin version+digest, store session ids | #558 (extend) | `fix/303-codex-acp-adapter` → `wt/fix-303-codex-acp` | PR open, MERGEABLE, "Refs #303", pins None |
| #304 | ACP client advertises only fs.readTextFile; write/terminal residual | #548 (extend) | `fix/304-acp-write-terminal-residual` → `wt/fix-304-acp-residual` | PR open, MERGEABLE, "Refs #304", live check not run |
| #307 | No listing surface: GET /tasks, GET /gates, gate_history no caller | NEW | `fix/307-listing-surface` → `wt/fix-307-listing-surface` | 3 fix commits on main tagged (#307); issue open |
| #311 | Claude Code ACP bridges need version+digest pinning | NEW | `fix/311-claude-code-acp-bridge-pin` → `wt/fix-311-claude-acp-bridge` | enforcement on main (#311); no actual bridge binding |
| #416 | ACP client has no session/load | #550 (extend) | `fix/416-acp-client-session-load` → `wt/fix-416-session-load` | PR open, CONFLICTING (456 behind), CI failed |

## Environment of record
- Main clone (never edited): `/home/z/projects/PAA/Personal_AI_Automations_OS` @ `main`.
- Worktrees: `/home/z/projects/PAA/wt/<slug>/`, one per PR branch, each with `.venv` (uv sync --frozen --extra dev).
- Run folder: `/home/z/projects/PAA/download/ops-20261229-issues/` (this folder; mirrored + pushed to branch `ops/20261229-issue-sweep`).
- gh CLI: `/tmp/gh-install/ghw` (token stored outside repo in `/tmp/gh-install/.gh-token`, never in any file under RUN/ or the repo).
- Git identity for every commit: `devansh1012007 <100227472+devansh1012007@users.noreply.github.com>`
  (attributed to the GitHub account; required by the ruleset's unattributed-changes rule).

## Baseline (main @ 8eeaf897, dev shape venv, 2026-12-29)
- `ruff check src tests` → All checks passed! (ruff 0.17.8)
- `mypy src` → Success: no issues found in 334 source files (mypy 2.5.0)
- `scripts/status.py --check` → README.md block matches the generated block (11,509 tests collected; 334 files; 185,845 lines)
- Full pytest: see `baseline/pytest-main-full.txt` (recorded when complete).

## Gate (every PR must pass all — branch protection, strict up-to-date, enforce_admins=true, 0 approvals)
gate (minimal) · gate (dev) · gate (all) · status (--check) · coverage (floor 84) ·
dependency audit (pip-audit) · packaging (build + twine) · embed image separation · bundle-verify (trusted).
Local pre-gate per worktree before push: ruff, mypy src, scoped pytest + `tests/conventions`,
`scripts/status.py --check`; full suite run by the orchestrator when no writers are active.

## Hotspots (single-writer per wave; sequential merges; regenerate after each merge)
`README.md` STATUS block + Build-status table counts · `CHANGELOG.md` · `src/paa/thread/harness.py`
(3 ACP PRs touch it) · `src/paa/acp/client.py` (#304, #416) · `tests/acp/fake_agent.py` ·
`tests/thread/test_harness_rows.py` · both schema SQL files (parity lock) · `uv.lock`/`pyproject.toml`.

## Conventions (binding; from AGENTS.md)
ruff 0 / mypy 0 / full pytest 0 failures; no `# noqa`, `# type: ignore`, `cast`, test weakening,
per-file ignores; `class X(str, enum.Enum)`; ids are UUID NewTypes; LIKE patterns via `like.py`;
docs `path:line` references are locked; `if TYPE_CHECKING:` blocks must be classified; parity lock
for schemas; mandatory independent review after every atomic phase + final review before PR.

## Assumptions (A-nnn; reversible defaults; operator may override)
- A-001 "1 PR per issue": for the 3 issues with an existing open PR, the existing PR is extended to
  full scope and its body is switched from `Refs #N` to `Closes #N` (no second PR for the same issue).
- A-002 Run trail lives outside the issue branches (download/ + `ops/20261229-issue-sweep`), so 6 PRs
  never conflict on `docs/agent-ops/`; a BOARD.md note rides the LAST PR to merge.
- A-003 Merge order is dependency-first: docs-only/non-overlapping first; overlapping ACP PRs in an
  order fixed after Wave 0 (expected: #307 → #290 → #311 → #303 → #304 → #416, to be confirmed).
- A-004 Commits carry `Signed-off-by: devansh1012007 <100227472+…>` and `Co-Authored-By: Z CLI <noreply@z.ai>`.

## Pre-existing uncommitted changes (never touch)
none (`git status --porcelain` clean on main and all worktrees at start).

## Decisions (operator, 2026-12-29, via question dialog — binding)
- D1 PR strategy: EXTEND the three existing partial PRs (#558→#303, #548→#304, #550→#416) to full scope on their own branches; switch bodies Refs→Closes. One PR per issue.
- D2 #303 adapter: official @agentclientprotocol/codex-acp 2.18.0 — real version+digest pins; session/load ids stored on the segment; standard token_usage updates for budget; exec row kept as fallback; PR notes the issue's wording describes the savid Go adapter.
- D3 #311 bridge: successor @agentclientprotocol/claude-agent-acp 0.120.1 (not the deprecated @zed-industries package); real sha256 pins.
- D4 #304 basis: documentation + fake-agent mediation test; row stays "unverified"; PR states the live posture is unverified. (No live opencode run; no client write/terminal mediation in this PR.)
- D5 merge order (orchestrator default, operator may override): #307 → #290 → #304 → #311 → #303 → #416. Each later PR re-merges main and regenerates the README STATUS block after the previous one merges.
