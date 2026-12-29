<!-- ORCH-DIGEST:START -->
agent: W0-INV-07 | role: INV | task: CI/conventions mechanics manual (A-F) | issue: none (cross-cutting)
status: PARTIAL (A.4 historical gitleaks reds UNDETERMINED — reproduced clean, now green; `--log-failed` unavailable; C mostly docstring-level)
code_commits: none | files_changed: 1 (reports/w0-investigation/W0-INV-07-ci-conventions.md) + ci-logs/
tests: added 0, changed 0; scoped run: see §9 (commands + output recorded inline)
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (investigator; counts finalised at end)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 5
least_confident_about: why three historical gitleaks jobs were red (clean locally on every head); neutral-satisfies-required is ASSUMED
confidence: med (CI facts + status mechanics reproduced; gitleaks red unexplained; 13 of 15 conventions files surveyed from docstrings)
<!-- ORCH-DIGEST:END -->

# W0-INV-07 — CI forensics, status-block mechanics, conventions catalogue, CHANGELOG discipline, merge-order hazards, branch-protection facts

Run: 20261229-issues. Repo: devansh1012007/Personal_AI_Automations_OS, `main` @ `8eeaf897`.
Role: read-only investigator. Every claim is tagged `[VERIFIED path:line]`, `[RAN cmd -> result]`, `[ASSUMED]` or `[UNKNOWN]`.
CI-log excerpts (ANSI-stripped, trimmed) live under `reports/w0-investigation/ci-logs/`.

---

## 0. Method and environment

(filled in below as sections are completed)

### 0.1 Environment
- Repo read-only: `/home/z/projects/PAA/Personal_AI_Automations_OS` @ `8eeaf897` (main), clean tree `[RAN git status --short -> empty]`. No git state changes; nothing created in the repo. Python run with `-I -B`; pytest with `-p no:cacheprovider`.
- Remote main has MOVED past the local clone: PR #575 (dependabot, psycopg `>=3.2`→`>=3.3.11`) merged 2026-12-29T07:09:07Z as `151ba09c`, touching `pyproject.toml` + `uv.lock` only `[RAN ghw pr view 575 --json files,mergeCommit,mergedAt]`. Consequence: `mergeStateStatus: BEHIND` on #548 and #550 → with `strict: true` each must be updated before merge.
- gh wrapper `/tmp/gh-install/ghw`, only §4 commands; token file never opened. `ghw run view <id> --log-failed` run 3× on 2 runs: **exit 0, 0 bytes on stdout and stderr every time** `[RAN]` → failed-step logs could NOT be obtained through the authorised command; root-causing uses job/step JSON plus local reproduction.
- Scratch (outside repo): `/tmp/w0-inv-07/` (scripts, raw gh JSON, gitleaks binary in `gitleaks-dl/`, `scratch-clone/` = `git clone --shared` of the main clone, used only to check out historical trees).

## A. CI forensics
### A.1 Runs `[RAN ghw run list -R … --branch <b> --limit 10 --json …]`
| Branch (PR) | sha | ci run | ci result | bundle-verify run | result |
|---|---|---|---|---|---|
| fix/304-acp-write-terminal-residual (#548) | f12ce287 | 52468412866 | queued (06:55:53Z, now running) | 52468412801 | success |
| | bb3141a1 | 52413728348 | **failure** (00:04:34Z 12-29) | 52413728359 | success |
| | 5802eb85 | 52303827462 | **failure** (13:21:54Z 12-28) | 52303827355 | success |
| fix/416-acp-client-session-load (#550) | f93a0ba3 | 52303863192 | **failure** (13:22:08Z 12-28) | 52303863211 | success |
| | c0bf18b8 (new head) | 52471769259 | pending (all jobs) | 52471769360 | pending |
| fix/303-codex-acp-adapter (#558) | 40deda1f | 52468304793 | in_progress (A.5) | 52468304929 | success |
| | fba61670 | 52307129832 | success | 52307129895 | success |
Excerpts: `ci-logs/run-52413728348-jobs.txt`, `run-52303827462-jobs.txt`, `run-52303863192-jobs.txt`.
### A.2 What failed — two step kinds, never pytest/ruff/mypy
- Run 52413728348 (bb3141a1): the ONLY non-green job is `secret scan (gitleaks)` step 4 `scan`. gate (minimal/dev/all), status (--check), coverage, audit, packaging, embed, platforms, lifecycle: all success.
- Runs 52303827462 (5802eb85) and 52303863192 (f93a0ba3): `secret scan (gitleaks)` step 4 AND `status (--check)` step 6 `check the README status block`; all gate shapes, coverage, audit, packaging: success.
- ruff/mypy/pytest run only inside the `gate` jobs `[VERIFIED ci.yml:504-505,507,603-604]`, which passed on every run → no failure is a code/test/lint/type defect.
### A.3 Root cause 1 — `status (--check)`: real, deterministic "forgot to regenerate" (not flaky)
- README block per commit `[RAN git show <sha>:README.md | grep 'Generated status']`: 5802eb85 = `326 files / 179,292 lines / 10,903 tests`; bb3141a1 = `330 / 181,187 / 10,943`; f93a0ba3 = `326 / 179,292 / 10,903`; 2671e311 = `330 / 181,275 / 10,957`; 8eeaf897 = `334 / 185,845 / 11,509`; fba61670 = `327 / 179,495 / 10,919`; 40deda1f = `335 / 186,048 / 11,525`; f12ce287 = `334 / 185,877 / 11,516`.
- f93a0ba3 adds 7 test functions (`git show | grep -c '^+def test_'`), 5802eb85's branch adds tests in b18d4923, yet both carry the pre-change numbers; `--check` recomputes `pytest --collect-only -q -o addopts=""` (scripts/status.py:83-90,128-162) and compares byte for byte (scripts/status.py:252-275) → exit 1. The next commit on each branch is literally `docs: regenerate README status block` (bb3141a1, 2671e311) `[RAN git log main..origin/<b>]`, and `status (--check)` is success on bb3141a1 and on f12ce287.
- Still occurs on today's main? No — provided the block is regenerated AFTER merging current main. It WILL recur for any branch that adds/renames tests without regenerating (every PR in this run).
### A.4 Root cause 2 — `secret scan (gitleaks)`: not a defect in the PRs' commits; not reproducible; now green
- Scan is over the **full history** of the checked-out ref: `./gitleaks git --redact --no-banner --log-opts="--full-history HEAD" .`, gitleaks 8.28.0 pinned by sha256 `[VERIFIED ci.yml:614-635]`. Allowlist: `.gitleaks.toml` (4 exact `sk-or-v1-…` regexes) + `.gitleaksignore` (31 `commit:file:rule:line` entries); a50ee812 only ADDED `^sk-or-v1-REPLACE_ME$` `[RAN git show 8b665be4:.gitleaks.toml; git show a50ee812 -- .gitleaks.toml]`.
- Reproduction `[RAN]`: exact pinned tarball, `sha256sum -c` OK vs ci.yml:631; exact CI command in an isolated scratch clone at each commit with that tree's own config/ignore. All eight of 5802eb85, bb3141a1, f93a0ba3, fba61670, 2671e311, f12ce287, 40deda1f, 8eeaf897 → `no leaks found` (2,375–2,636 commits). Excerpt `ci-logs/gitleaks-local-repro.txt`.
- CI agrees on current heads: `secret scan (gitleaks)` **pass** on f12ce287 (job 162313934559) and 40deda1f (job 162313584511) `[RAN ghw pr checks 548/558]`.
- Verdict: transient (env), NOT a code/test defect. What gitleaks saw on the synthetic `refs/pull/N/merge` refs at 13:21/13:22Z and 00:04Z is `[UNKNOWN]` (log unavailable, merge refs not fetchable). Pointers: all three heads share merge-base `dc538034`; main's first-parent tip at the red times was `dc538034`; a50ee812 is an ancestor of the green f12ce287/40deda1f/8eeaf897 but of neither the red heads nor the green fba61670, so it alone does not separate red from green. Not a required check (§F) → cannot block a merge by itself.
### A.5 Live status at report time (~07:30Z 12-29) `[RAN ghw pr checks 548/550/558; ghw pr view …]`
- PR #558 (40deda1f): 8 of 9 required contexts pass (gate minimal/all, status, coverage, audit, packaging, embed); `gate (dev)` pending; `bundle-verify (trusted)` not yet posted; mergeable/mergeStateStatus UNKNOWN (recomputing).
- PR #548 (f12ce287): pass — gitleaks, status (--check), gate (minimal), audit, packaging, platforms, lifecycle, bundle verify; pending — coverage, gate (all), gate (dev), embed; trusted not posted; BEHIND.
- PR #550: head is now **c0bf18b8** ("merge: resolve README.md and shifted acp/client.py doc ref…"), one commit past the local ref `2671e311` (worktree `wt/fix-416-session-load` is stale); all 13 checks pending; BEHIND; auto-merge SQUASH armed on all three.

## B. Status-block mechanics
- Generated: ONE bold line + ONE method line between `<!-- STATUS:BEGIN/END -->` (README.md:328-331): `N src/**/*.py files` (rglob, `splitlines`, scripts/status.py:105-125), `M physical lines`, `K tests collected` from `-m pytest --collect-only -q -o addopts=` with `PYTEST_ADDOPTS` popped (scripts/status.py:83-90,137-162). Exit 0/1/2 (scripts/status.py:55-57,340-358).
- Modes: `--check` (1 on mismatch), `--write` (replace block, CRLF preserved, scripts/status.py:278-308), no flag = print; `--readme` for another file. **No Makefile/make target** `[VERIFIED AGENTS.md:74-75]`. Command: `.venv/bin/python scripts/status.py --write`.
- The per-subsystem **Build status table** (README.md:295-326; line 307 "323 (acp 117 + thread 206)", line 324 "156 (docssite 73 + conventions 83)") is **hand-maintained and un-pinned by any test** `[RAN grep -rn 'acp 117|thread 206|Build status|Harness seams|Generated status|tests collected' tests/ -> only test_remediation_progress.py:11 (prose) and tests/validation/test_test_runner.py:15]`. Already stale: line 324 says conventions 83; `tests/conventions` collects 275. The table is after line 266, so editing it does not move the pinned anchor (C).
- Enforcement: NO pytest test pins the README block; only CI job `status` (ci.yml:713-773: `status.py --check` then `remediation_progress.py --check`). `tests/conventions/test_remediation_progress.py:73-80` pins a DIFFERENT generated doc (`docs/Audit/remediation/progress.md` vs `findings-ledger.csv`), citing the README block only as the analogy (lines 10-18).
- `--collect-only` cost `[RAN, main clone, -p no:cacheprovider]`: `11509 tests collected in 30.51s` (real 33 s); `tests/conventions` → 275 tests in 1.59 s. `scripts/status.py --check` on main → `status: README.md block matches the generated block`.
- After adding/renaming tests: (1) `python scripts/status.py --write` (never type digits); (2) hand-update the matching Build-status row; (3) commit README.md in the SAME commit as the tests; (4) after each sibling merge, merge main, re-run `--write`, re-commit; (5) never add/remove lines in README.md before line 266.

## C. Conventions catalogue (`tests/conventions/`, 15 files, 275 tests). Full read: test_docs_references, test_remediation_progress. Others: docstring + AGENTS.md `[DOCSTRING]`. ACP risk: ★★★ high, ★★ medium.
1. `test_docs_references.py` (11) ★★★ — every `path:line` in `docs/**` minus `docs/agent-ops`,`docs/plans`, plus `README.md`,`AGENTS.md` must name exactly one file, a line within it, non-blank (5,398 refs today), plus `PINNED_ANCHORS` content pins (lines 131-296) incl. `README.md:266`→`tests/observability` and `AGENTS.md:241`. Rule: after editing any cited file, re-run; re-point by re-reading the sentence. ACP-relevant: `src/paa/thread/harness.py:718`,`:725` (docs/interfaces/opencode-support.md:13,16,19), `acp/client.py:377-389`=`async def call(` (docs/Audit/agent-27-challenger.md:54, agent-17-cli-api-acp.md:87), 11 refs into `thread/engine.py`, 40 into `evals/harnesses.py`, 8 into `evals/harnesses/opencode.py` `[RAN /tmp/w0-inv-07/refs_acp2.py]`. A shift fails only if it lands on a blank line or past EOF — always run it.
2. `test_import_conventions.py` (22) ★★★ — contract never behind `if TYPE_CHECKING:`; every mention bound at runtime; a **subprocess sweep** imports every `src/paa` module in a clean interpreter; every `if TYPE_CHECKING:` block classified in `TYPE_CHECKING_CLASSES` in the same commit `[VERIFIED AGENTS.md:399-434]`.
3. `test_tool_effect_guard.py` (10) ★★★ — every mutating built-in tool attaches an effect or is classified. Trip: a new/renamed mutating tool.
4. `test_markdown_links.py` (8) ★★ — every inline link in scope resolves (file + anchor). Trip: link to a not-yet-existing file/heading.
5. `test_adr_index.py` (6) ★★ — `docs/adr/README.md` rows ↔ files both ways; two range sentences in `docs/README.md` are live. Trip: new ADR without a row.
6. `test_gitignore_hygiene.py` (11) ★★ — `.gitignore` keeps secret patterns, never ignores source/tests/uv.lock/README. Trip: a broad ignore.
7. `test_gitleaks_allowlist.py` (3) ★★ — `.gitleaks.toml` allowlists exactly the `.env.example` placeholders. Rule: fake keys in new tests must be one of the 4 allowlisted values; never widen.
8. `test_ruff_selector_floor.py` (3) ★ — each version-sensitive ignored selector must be covered by the dev ruff pin.
9. `test_attest_collection_guard.py` (4), `test_tui_collection_guard.py` (4) ★ — extras-gated suites skip per item, never at import; tui exemptions only for modules that never import Textual.
10. `test_remediation_progress.py` (8) ★★ — `docs/Audit/remediation/progress.md` must equal a fresh `scripts/remediation_progress.py` generation; unknown ledger status → exit 2. Trip: ledger row without `--write`.
11. `test_module_index.py` (4) ★ — every `docs/modules/*.md` page linked from `docs/README.md`.
12. `test_paa_verify_pin_docs.py` (8), `test_record_demo_guard.py` (3), `test_scripts_repo_root.py` (2) — not ACP-relevant.
Most likely tripped by an ACP/API change: 1, 2, 3, 5.

## D. CHANGELOG discipline
- Keep a Changelog; "Add user-visible changes under **Unreleased**" `[VERIFIED CHANGELOG.md:1-6]`, `### Added`/`### Security` subsections, one wrapped bullet per change with the issue number. Effectively every user-visible PR adds a bullet (`docs(changelog): record #353 … (PR 511)`) `[RAN git log -6 -- CHANGELOG.md]`; #550 adds one, #548 and #558 none. **No test pins CHANGELOG content** `[RAN grep -rln CHANGELOG tests/ -> none]`; it is outside the docs lock scope (src/paa/docsgraph.py:66-69). Conflict hazard: all PRs insert at the top of `## Unreleased` → certain adjacent-line conflicts; keep both bullets, newest first.

## E. Merge-order hazards
Hunks vs merge-base `[RAN git diff <mb>..<origin/b> -- src/paa/thread/harness.py | grep ^@@]`:
- #304 (mb 8eeaf897): `harness.py` @@741 (+5 CLAUDE_CODE), @@785 (+5 CODEX), @@831 (+6 OPENCODE); `agents/manifest.py` +16; `tests/acp/test_client_mediation.py`, new `tests/acp/test_opencode_permission_ask_live.py`, `tests/thread/test_harness_rows.py` +36; README STATUS line.
- #303 (mb 8eeaf897): `harness.py` @@862 (+41 new binding), @@871 (+1 `_REGISTRY`); new `src/paa/acp/codex.py`; new `tests/acp/test_codex_adapter.py`; `tests/thread/test_harness.py` +1; `tests/thread/test_harness_rows.py` +18/−3; README STATUS line.
- #416 (mb 43baf242, 456 behind): does **not** touch `harness.py` — `acp/client.py` +59, `acp/protocol.py`, `agents/acp_adapter.py`, `cli/acp.py`, `pipelines/acp_client.py`, `tests/acp/fake_agent.py`, 3 new test files, `docs/adr/0053-*.md`, two `docs/Audit/*.md` citations (re-pointed `acp/client.py:377-389`), CHANGELOG, README STATUS line. (Brief's "all touch harness.py" holds for #303/#304 only.)
- Real overlaps: README STATUS single line (every PR); `tests/thread/test_harness_rows.py` (#303 ∩ #304); CHANGELOG (#416 ∩ any other CHANGELOG PR); harness.py hunks do NOT textually overlap (741-841 vs 862-871). Citation shifts: `harness.py:718/725` if #290 edits `thread/harness.py` above 718 (W0-INV-01 names :638); `client.py:377-389` if another PR edits client.py above 377.
- Recommended order (dependency-first): **#307 → #558 (#303) → #548 (#304) → #311 → #290 → #550 (#416)**. Rationale: #558 is one context from green, adds a new file + registry row; #304's hunks do not overlap it; #311 extends the binding list those two changed; #290 touches `evals/harnesses*` carrying 48 in-scope citations; #416 is the most stale with a disjoint file set → cheapest as the last regeneration. Differs from mission default (#290 second) `[ASSUMED]`; operator decides (ledger Q4).
- Post-merge regeneration each later PR: merge `origin/main` (now `151ba09c`) → `status.py --write` (#303 adds 16 tests: 11,525−11,509; #304 adds 7: 11,516−11,509) → hand-fix table → keep both CHANGELOG bullets → `test_docs_references.py` → push → all 9 contexts must be re-earned on the NEW sha (strict).

## F. Branch protection and the trusted check `[RAN ghw api repos/…/branches/main/protection]`
- `strict: true`; contexts: `gate (minimal)`, `gate (dev)`, `gate (all)`, `status (--check)`, `coverage (floor 84)`, `dependency audit (pip-audit)`, `packaging (build + twine)`, `embed image separation` (app 15368) and `bundle-verify (trusted)` (`app_id: null`). `enforce_admins.enabled: true`; `required_approving_review_count: 0`; `restrictions: null`; force pushes disallowed; linear history / conversation resolution not required.
- NOT required: `secret scan (gitleaks)`, `platform tests`, `ChatApp lifecycle regression`, `verify the attested bundle` — which is why the gitleaks reds never blocked by themselves; `status (--check)` did.
- `bundle-verify (trusted)`: produced by `bundle-verify-required.yml`, triggered `workflow_run` on `bundle-verify` `[VERIFIED :72-74]`, consumes only pull_request-driven non-cancelled runs (`:95-97`), runs the DEFAULT branch's code, posts a check run named `bundle-verify (trusted)` to the PR head sha via API (`:230-301`); conclusion `neutral` on an honest no-artifact skip, `failure` on refusal (`:257-275`). `bundle-verify` runs on `pull_request` (+dispatch) `[VERIFIED bundle-verify.yml:9,113]`. Pending forever when the required run never executes: at report time nine `bundle-verify-required` runs on main (07:02–07:16Z, shas 8eeaf897/151ba09c) are all `queued` `[RAN ghw run list --branch main]` while every PR's `bundle-verify` succeeded → the trusted check is simply not posted yet. Neutral satisfies the required context `[ASSUMED]`.
- To merge on its own a PR needs: head containing main's tip, all 9 contexts success/neutral on that sha, no approval; auto-merge SQUASH already armed on all three; attributed commits (ruleset).

## Implementer's mechanics checklist (15)
1. Regenerate the STATUS block with `.venv/bin/python scripts/status.py --write` in the SAME commit that adds/renames tests; never type the digits; `status (--check)` is required.
2. Hand-update only the matching Build-status row (README.md:295-326); unenforced and already stale.
3. Never add/remove lines in README.md before line 266, nor in AGENTS.md (pinned at :241; append rules at the end).
4. After any sibling merge: merge main, re-run `--write`, keep both CHANGELOG bullets, push; contexts on the old sha do not count.
5. Run `pytest tests/conventions -q -p no:cacheprovider` before pushing (275 tests); full-tree `--collect-only` costs ~33 s.
6. Editing `thread/harness.py`, `acp/client.py`, `thread/engine.py`, `evals/harnesses*.py`, `runtime.py`, `cli/main.py`, `config.py`, `sandbox/base.py` can shift doc citations (`harness.py:718/725`, `client.py:377-389` = `async def call(`): run `test_docs_references.py`, re-point by reading.
7. A new `src/paa` module must import in a bare interpreter (no optional dep at module scope) and changes the STATUS file count.
8. A new `if TYPE_CHECKING:` block is classified in `TYPE_CHECKING_CLASSES` in the same commit; never a contract import behind one.
9. New ADR → index row in `docs/adr/README.md`; new `docs/modules/*.md` → `docs/README.md` entry.
10. Fake keys in tests must be one of the 4 `.gitleaks.toml` values; a `findings-ledger.csv` row requires `scripts/remediation_progress.py --write`.
11. ruff 0 / mypy 0 / no noqa / cast / type: ignore / per-file ignores; new ruff `ignore` selectors need the dev-pin floor.
12. Recommended merge order #307 → #558 → #548 → #311 → #290 → #550; each later PR repeats step 4. README STATUS and `tests/thread/test_harness_rows.py` are the only code-level overlaps among the three ACP PRs.
13. gitleaks is NOT required; `bundle-verify (trusted)` IS and appears only once the queued `bundle-verify-required` run executes — expect merges to stall until it posts.
14. `ghw run view --log-failed` returns nothing through the wrapper; diagnose from `ghw run view <id> --json jobs,status,conclusion`.
15. Local refs lag: PR #550's head is `c0bf18b8`, main is `151ba09c` — `git fetch origin` before merging; check `git rev-parse HEAD` first.

## 9. Baseline results (main @ 8eeaf897)
- `scripts/status.py --check` → matches. `-m pytest --collect-only -q -o addopts="" -p no:cacheprovider` → `11509 tests collected in 30.51s`. `tests/conventions --collect-only` → `275 tests collected in 1.59s`. NOT-RUN: the conventions suite itself (read, not executed; orchestrator owns the gate).

## 11. Risks, unknowns, out-of-scope, scratch
- Ranked risks: (1) `bundle-verify-required` queue → no PR merges until it drains; (2) every PR BEHIND `151ba09c`; (3) citation shifts for #290/#416/#311; (4) README/CHANGELOG conflicts on consecutive merges.
- Unknowns: exact gitleaks finding behind the three red jobs; neutral-satisfies-required (ASSUMED); `TYPE_CHECKING_CLASSES` contents (AGENTS.md:426-434 only).
- Out-of-scope: (a) Build-status table stale (README.md:324 "conventions 83" vs 275); (b) `scripts/status.py:144` carries a pre-existing `# noqa: S603`; (c) secret scan is not a required context; (d) wrapper `--log-failed` empty; (e) `wt/fix-416-session-load` one commit behind its PR head.
- Scratch: `/tmp/w0-inv-07/` only; repo `git status --short` empty after all runs `[RAN]`.
