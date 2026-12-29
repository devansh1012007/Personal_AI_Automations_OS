# Brief — W0-INV-07 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: produce the mechanics manual every implementer and reviewer will rely on: (a) why the CI
runs on PR #548 and PR #550 FAILED, (b) how the README status block / conventions locks / CHANGELOG
work so that six PRs adding tests do not trip them, (c) the exact merge-order hazards among the
three open ACP PRs. Your role: read-only investigator (you may run read-only `gh` commands as
authorised in §4).

## 2. Required reading (in this order)
1. `RUN/templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full — especially "The rules this
   tree holds itself to", "A `path:line` in the documentation is a promise", "The gate is enforced on
   every push", "Testing conventions")
3. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
4. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`.
   Files: `scripts/status.py`, `README.md` (the Build status table + `<!-- STATUS:BEGIN/END -->` block),
   `CHANGELOG.md`, `.github/workflows/ci.yml` (55 KB — jobs: gate(minimal/dev/all), secrets, platforms,
   status, coverage, audit, packaging, embed-image, tui-regression), `.github/workflows/bundle-verify.yml`,
   `bundle-verify-required.yml`, `require-issue-label.yml`, `tests/conventions/` (list every test file
   and what it locks), `pyproject.toml` (ruff/mypy/pytest config), `docs/development/testing-and-quality.md`.

## 3. Task
A. CI forensics (read-only `gh`): find the `ci` runs for PR #548's branch (run on `bb3141a1`, conclusion
   failure, 2026-12-29T00:04Z) and PR #550's branch (run on `f93a0ba3`, failure, 2026-12-28T13:22Z).
   For each: list failed jobs, download the failed-step log excerpts (`gh run view <id> --log-failed`,
   trimmed to the pytest/ruff/mypy failure lines), and root-cause each failure (a real code/test
   defect vs flaky vs env). State whether the failure would still occur on today's `main`.
   Also check the currently-queued runs for `fix/303-codex-acp-adapter` (40deda1f) and
   `fix/304-acp-write-terminal-residual` (f12ce287) and report their live status at report time.
B. Status-block mechanics: read `scripts/status.py` — exactly what it generates (`--check`, write mode?
   which counts), how to regenerate (`--write`? or a make target?), whether the per-subsystem
   **table** counts (e.g. "Harness seams … 323 (acp 117 + thread 206)") are hand-maintained or
   generated, and which conventions test pins them (name the test and assertion). State precisely
   what an implementer must do after adding/renaming tests so `status (--check)` and
   `tests/conventions` stay green. Note the `--collect-only` cost.
C. Conventions catalogue: for EACH file in `tests/conventions/`, one line: what it locks and the
   practical rule an implementer must follow (import conventions, TYPE_CHECKING classification table,
   docs path:line lock and its scope/exclusions, ADR index, gitignore hygiene, tool-effect guard,
   effect classification, …). Flag the ones an ACP/API change is most likely to trip.
D. CHANGELOG discipline: format of entries (does every PR add one? where? what style?), and whether
   any test pins CHANGELOG content.
E. Merge-order hazards among the three open ACP PRs (`origin/fix/303-codex-acp-adapter`,
   `origin/fix/304-acp-write-terminal-residual`, `origin/fix/416-acp-client-session-load`) and the
   two new ACP PRs to come (#290 opencode probe, #311 claude-code-acp bridge): which files/hunks
   overlap (all touch `src/paa/thread/harness.py` and the README status block); recommend a merge
   order with reasoning (dependency-first) and the post-merge regeneration each later PR must do.
F. Branch protection facts: the 9 required check contexts, `strict` up-to-date policy, 0 approvals,
   `enforce_admins`, auto-merge SQUASH already enabled on the three PRs — and what `bundle-verify
   (trusted)` requires (when does it run? `workflow_run` from bundle-verify? what makes it pending
   forever on a PR?). Report what a PR must satisfy to merge on its own.

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-07-ci-conventions.md` (+ trimmed logs under
`RUN/reports/w0-investigation/ci-logs/`). READ-ONLY: everything else.
Authorised `gh` (READ-ONLY, via the wrapper `/tmp/gh-install/ghw`, never read or print the token file):
`ghw run list -R devansh1012007/Personal_AI_Automations_OS --branch <b> --limit 10 --json …`,
`ghw run view <id> -R … --log-failed`, `ghw run view <id> -R … --json jobs,status,conclusion`,
`ghw pr view <n> -R … --json …`, `ghw pr checks <n> -R …`, `ghw api repos/…/branches/main/protection`.
Any other `gh` command is FORBIDDEN. No git state changes.

## 5. Deliverables
Report (ORCH-DIGEST first). It must end with a concise "Implementer's mechanics checklist" (≤ 15
bullets) that will be pasted into every implementation brief. Final message ≤ 10 lines:
`STATUS | W0-INV-07 | CI/conventions | report | none | blockers`.
