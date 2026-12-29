# W1-COMMON — binding context for every Wave 1 implementer (read with your task brief)

Standing orders: /home/z/projects/PAA/download/ops-20261229-issues/templates/STANDING-ORDERS.md (binding).
Report templates: /home/z/projects/PAA/download/ops-20261229-issues/templates/REPORT-TEMPLATES.md (Implementation).
Repo rules: AGENTS.md in your worktree (read in full; mandatory). Investigate before changing (mandatory).

## STATE WARNING (read first)
- All Wave-0 reports were written against main @ 8eeaf897. main is now 69f76506 (integrate/batch-3 + dependabot merged).
  Every path:line in the reports is a HYPOTHESIS: re-verify in YOUR worktree before acting. Report mismatches.
- Tools: `<wt>/.venv/bin/python -m pytest|ruff|mypy`. If deps look stale run `uv sync --frozen --extra dev` in your worktree.
- `paa acp` client session/load is on main (PR #550 merged). Do not re-add it.

## Implementer's mechanics checklist (from W0-INV-07; binding)
1. Regenerate the README STATUS block with `.venv/bin/python scripts/status.py --write` in the SAME commit that adds/renames tests; never type the digits. `status (--check)` is a required CI context.
2. Hand-update only the matching Build-status row (README.md ~295-326) if your subsystem's count changes; it is unenforced.
3. Never add/remove lines in README.md before the STATUS block, nor in AGENTS.md (pinned line numbers; rules append at the end only).
4. Other PRs merge into main while you work; you do NOT merge main yourself (orchestrator does it at merge time) unless your brief says so.
5. Run `pytest tests/conventions -q -p no:cacheprovider` (≈275 tests) before you finish; `--collect-only` of the full tree costs ~33 s.
6. Editing `thread/harness.py`, `acp/client.py`, `thread/engine.py`, `evals/harnesses*.py`, `runtime.py`, `cli/main.py`, `config.py`, `sandbox/base.py` can shift `path:line` citations locked by `tests/conventions/test_docs_references.py` — re-point citations by READING the target line.
7. A new `src/paa` module must import in a bare interpreter (no optional dep at module scope) and changes the STATUS file count.
8. A new `if TYPE_CHECKING:` block must be classified in `TYPE_CHECKING_CLASSES` in the same commit; never a contract import behind one.
9. New ADR → index row in `docs/adr/README.md`; new `docs/modules/*.md` → `docs/README.md` entry.
10. Fake keys in tests must be one of the 4 `.gitleaks.toml` values.
11. ruff 0 / mypy 0 / no `# noqa` / `cast` / `# type: ignore` / per-file ignores.
12. CHANGELOG: add ONE bullet under `## Unreleased` → the right `###` heading (Added/Changed/Fixed/Security), conventional style; never touch other bullets.
13. `bundle-verify (trusted)` is a required context; gitleaks is not. Nothing for you to do about either.
14. Commit format: conventional subject; body with `Refs #<issue>`; trailers `Task:`, `Agent:`, `Wave: 1`, `Report:`; then
    `Signed-off-by: devansh1012007 <100227472+devansh1012007@users.noreply.github.com>` and `Co-Authored-By: Z CLI <noreply@z.ai>`.
    Verify `git config user.email` in your worktree prints the noreply address before the first commit.

## Gate you must pass locally (scoped) before reporting DONE
`python -m ruff check <your files>` · `python -m mypy <your src files>` · your test files · `pytest tests/conventions -q` · `python scripts/status.py --check`.
The orchestrator runs the full suite and pushes; you never push, never `gh`, never open or edit PRs.

## Deliverable
Report at the path in your task brief (start it early, append as you work, ORCH-DIGEST first). Answer the long-run test
(Source / Load / Hostile / Operability / Reversal). Final message ≤ 10 lines: `STATUS | agent | task | report path | commit SHAs | blockers`.
