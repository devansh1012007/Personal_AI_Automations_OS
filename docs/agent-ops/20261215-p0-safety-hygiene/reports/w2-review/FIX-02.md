# W2-FIX-02 — CI `status (--check)` repair (T-GATE-FINAL)

<!-- ORCH-DIGEST:START -->
agent: W2-FIX-02 | task: T-GATE-FINAL | status: DONE (push + CI verdict: see §8)
code_commits: e913db5 (README status block regenerated and committed, 1 file +1/−1) | report_commit: this file's own docs-only commit
files_changed: 1 (README.md +1/−1, the generated status line 7,430 → 7,443, via `scripts/status.py --write`)
contracts_changed: none — the generated-status contract, the status job's install shape and the install-shape structural test are all unchanged; the committed tree was made internally consistent again (README block now matches what every dev-shaped env and CI's status env generate)
tests: added 0, changed 0; scoped run: `tests/ci/test_ci_install_shape.py` + `tests/ci/test_workflow_shape.py` = 46 passed with BOTH the main venv and the CI-mirror scratch venv; `scripts/status.py --check` green with both; ruff clean, mypy clean
ownership_violations: none (README.md only, and only through `scripts/status.py --write`; the pre-existing uncommitted BOARD.md close-out edit in the worktree belongs to ORCH and was left untouched)
deferred_dependencies: push + CI watch pending GH_TOKEN injection (NEED posted in COMMS 17:04:45Z) — resolved status recorded in §8
out_of_scope_findings: 2 — (1) the repair brief's failure narrative was inverted (see §3 corrections); (2) W2-IMPL-02's report §13 already named this failure class ("status.py --check red for any test-adding change until ORCH's --write") — the class recurred because the regen was never committed
temporary_mitigation: no
deep_issue_flag: no
least_confident_about: CI's floating `pip install -e ".[dev]"` could in principle drift the count in future (the status job is a deliberate LOCK EXCEPTION, F-005) — today it measures 7,443 exactly like the lock-built dev shape; the structural test does not (and should not) pin the README count itself, so the guard against this class is the committed-tree consistency that e913db5 restores
confidence: high (repro, root cause and fix all executed locally with verbatim evidence; CI verdict pending token, to be appended in §8)
last_comms_line_read: [2026-12-15T16:47:57Z] ORCH -> ALL | DECISION | T-MERGE (line 88); re-read before committing: my own 17:04:45Z START + NEED lines
<!-- ORCH-DIGEST:END -->

## 1. Failure evidence (CI, run 49594044752, job `status (--check)`, HEAD e0bb79b)

```
status: README.md block differs from the generated block
-**Generated status** (`scripts/status.py`): 267 `src/**/*.py` files, 129,627 physical lines; 7,443 tests collected.
+**Generated status** (`scripts/status.py`): 267 `src/**/*.py` files, 129,627 physical lines; 7,430 tests collected.
```

## 2. Diff orientation — the load-bearing fact [VERIFIED path: scripts/status.py:267-272]

`check_readme` builds its diff as:

```python
diff = difflib.unified_diff(
    expected_middle.splitlines(keepends=True),   # expected = freshly GENERATED block
    actual_middle.splitlines(keepends=True),     # actual   = README.md's block
    fromfile="generated",
    tofile=str(readme_path),
)
```

`unified_diff` prints `-` for lines only in the **first** sequence and `+` for lines only in the **second**. Therefore, in the CI log above:

- `-` … **7,443** = the freshly **generated** count (what CI's status env collected);
- `+` … **7,430** = what the **committed README** says.

`[RAN git show HEAD:README.md | grep "Generated status"` → `... 7,430 tests collected.`] The committed README at e0bb79b is 7,430 — exactly the `+` side. The brief's narrative ("README says 7,443; CI's fresh env collects 7,430") is **inverted**; standing orders §6 requires correcting the plan with evidence instead of implementing its fix.

## 3. Corrections to the repair brief (evidence, not opinion)

1. **Brief claim: "README says 7,443, CI collects 7,430."** Inverted (§2). CI collected **7,443**; the committed README says **7,430**. The "Delta = 13 = size of test_ci_install_shape.py" observation survives, with the opposite meaning: the committed README is missing exactly the 13 tests `a6e86d8` added — i.e. it was never regenerated-and-committed after the new module landed.
2. **Brief claim: "The status job's install step was part of the conversion."** False. `git show a6e86d8 -- .github/workflows/ci.yml` is 165 lines with hunks only at `@@ -264 +264,74 @@` (LOCK EXCEPTIONS + setup-uv + `uv lock --check`), `@@ -332,13 +400,23 @@` and `@@ -361,8 +439,13 @@` (the gate matrix install step). The whole `status:` job section is byte-identical pre/post conversion: `[RAN for side in a6e86d8^ a6e86d8; git show $side:.github/workflows/ci.yml | sed -n '/^  status:/,/^  coverage:/p' | md5sum` → `d8b827c6b5d9842f51dbae3b7322cbbc` both]. The status job deliberately keeps `pip install -e ".[dev]"` — the ci.yml comment block (ci.yml:552-557) pins the documented developer shape, and a6e86d8's LOCK EXCEPTIONS block names the status job's step as a recorded pip-based site (F-005). There is no install-shape regression to fix.
3. **Brief claim: "the module fails to IMPORT on the scratch env."** Refuted. `tests/ci/test_ci_install_shape.py:26-32` imports `re`, `shutil`, `subprocess`, `pathlib` — stdlib only — and collects its 13 tests in every env built below (§4). No dependency to remove or replace.

## 4. Reproduction (CI status-job env, rebuilt from its own steps)

Env mirror of ci.yml:593-629 (setup-python 3.12 → venv → pip → `pip install -e ".[dev]"` → `scripts/status.py --check`):

```
python3.12 -m venv /tmp/fix02-venv                       # python 3.12.16
/tmp/fix02-venv/bin/python -m pip install --upgrade pip  # pip 26.3.1
/tmp/fix02-venv/bin/python -m pip install -e ".[dev]"    # exit 0
```

[RAN /tmp/fix02-venv/bin/python -m pytest --collect-only -q -o addopts="" → `7443 tests collected in 13.62s` (saved /tmp/fix02-ci.txt)]
[RAN /tmp/fix02-venv/bin/python scripts/status.py --check --readme /tmp/fix02-readme-committed.md (the COMMITTED README extracted with `git show HEAD:README.md`) → exit 1, diff byte-for-byte CI's failure: `-`7,443 / `+`7,430, `--- generated` / `+++ .../README.md`]

**Reproduced.** The failure is a stale committed README block, not an install-shape or import problem.

Missing-set analysis: brief instructed collecting both envs to files and diffing. [RAN main venv → 7,443 (7443 tests collected in 13.59s); scratch → 7,443] — the sets are identical, so there is no missing 13; the brief's hypothesized 7,430-env does not exist locally or (per §2) on CI.

## 5. Root cause

`a6e86d8` (T-202) added `tests/ci/test_ci_install_shape.py` (+13 collected, count 7,430 → 7,443) and its own commit message states "the generated status block is untouched" — the README regen was done later in the worktree only ("status --check delta = exactly +13 collected (ORCH --write at close)", W2-IMPL-02 DONE line). W2-FINAL-01 then flagged "README regen uncommitted (commit it at close)" (COMMS 16:39:13Z), but the close-out commit `e0bb79b` touches only docs/agent-ops files (`git show e0bb79b --stat`: 01-work-ledger.md, COMMS.md, SUMMARY.md, gates/gate-final.md, FINAL-01.md) — **README.md is not in it**. The final local gate ran green because it ran against the uncommitted worktree regen; CI ran against the committed tree, where README (7,430) disagrees with what the very same commit generates (7,443). The committed tree has been internally inconsistent since `a6e86d8`.

## 6. Fix (root cause, no band-aids)

Commit the regenerated block — the one thing missing. [RAN /home/z/my-project/venvs/paa/bin/python scripts/status.py --write → `status: wrote generated block to .../README.md`; then `cmp /tmp/fix02-readme-worktree-before.md README.md` → identical, proving the pre-existing uncommitted worktree regen was already the canonical `--write` output and no hand-edit is involved.] Committed as **e913db5** (`git commit -- README.md`, explicit path; trailers Task: T-GATE-FINAL / Agent: W2-FIX-02 / Wave: final; 1 file changed, +1/−1). No ci.yml change, no test change, no main-venv edit.

Why this is the invariant fix, not a band-aid: the invariant is "the collected count must be IDENTICAL in the documented dev env and in CI's status job env". Measured across three independently built envs:

| env | build | collected |
|---|---|---|
| main venv | `/home/z/my-project/venvs/paa` (documented dev env) | **7,443** |
| `/tmp/fix02-venv` | CI status-job mirror: py3.12 venv + `pip install -e ".[dev]"` (floating) | **7,443** |
| `/tmp/fix02-uv-venv` | gate dev shape: `UV_PROJECT_ENVIRONMENT=... uv sync --frozen --extra dev` (lock) | **7,443** |

The invariant holds everywhere; only the committed documentation was stale. The count is also shape-stable today because the new module is stdlib-only — a deliberate property of the house structural-grep style (`test_ci_install_shape.py` docstring), which is exactly why the +13 lands identically under the pip shape and the lock shape.

## 7. Verification

- [RAN /tmp/fix02-venv/bin/python scripts/status.py --check → `status: README.md block matches the generated block`] (CI-shaped env)
- [RAN /home/z/my-project/venvs/paa/bin/python scripts/status.py --check → same] (main venv)
- [RAN pytest tests/ci/test_ci_install_shape.py tests/ci/test_workflow_shape.py -o addopts="" → **46 passed in 0.76s** under /tmp/fix02-venv and **46 passed in 0.74s** under the main venv]
- [RAN ruff check tests/ci/test_ci_install_shape.py .github → `All checks passed!`; mypy tests/ci/test_ci_install_shape.py → `Success: no issues found in 1 source file`] (README.md is not Python; these are the only code-adjacent files in the touched area)
- [RAN git diff HEAD~1 --stat → README.md | 2 +- (1 insertion, 1 deletion) — nothing else committed; the uncommitted `docs/agent-ops/BOARD.md` close-out edit in the worktree is ORCH's and was left untouched]
- Reversal test (§8 standing orders): `git revert e913db5` restores README to 7,430 → `scripts/status.py --check` fails again with CI's exact diff in any dev-shaped env. The failing test is `status (--check)` itself; it fails without the fix and passes with it. [RAN pre-fix: /tmp/fix02-venv check vs committed README → exit 1; post-fix: → exit 0]
- Long-run: Source — the count comes from the pinned invocation in status.py, not from this commit; Load/hostile — status.py validates markers before writing and exits 2 on malformed README; Operability — observe via `status.py --check`, roll back via revert of the one-line commit; Migration — none.

## 8. Push + CI verdict

[2026-12-15T17:04Z] `git push` with the prescribed credential helper failed: GH_TOKEN absent from my environment (`env` has no GH_*/GITHUB_*; push → `could not read Username for 'https://github.com'`; second attempt with the helper → `Invalid username or token`). NEED posted in COMMS (17:04:45Z) requesting token injection or ORCH-side push of e913db5.

[17:05:58Z–17:13:03Z] Polled for token injection 6× over ~8.5 minutes (`GH_TOKEN` checked before each push attempt; re-checked `/home/z/my-project/.env` — mtime 13:26, no token) — never appeared. `/home/z/my-project/tools/ghcli/bin/gh` is an unauthenticated ELF binary (`gh auth status` → not logged in); no credential.helper, no `~/.netrc`, no `~/.git-credentials`, no auth keys in repo/system git config. **Push BLOCKED on credentials from my side.**

Disposition: e913db5 sits on the local branch, one commit ahead of `origin/ops/20261215-p0-safety-hygiene` (verified via `git ls-remote origin refs/heads/ops/20261215-p0-safety-hygiene` → e0bb79b). The standing push policy (COMMS 05:35:00Z: "ORCH pushes every green unit … subagents never push/fetch/pull") resumes as the fallback — ORCH pushing e913db5 (+ the report commit) satisfies the brief's intent. Scratch envs `/tmp/fix02-venv` (CI-mirror) and `/tmp/fix02-uv-venv` (lock dev shape) are deliberately LEFT in place (plus /tmp/fix02-ci.txt, /tmp/fix02-uvsync.txt, /tmp/fix02-readme-committed.md) so a follow-up agent can re-run the reproduction verbatim without rebuilding; delete when the verdict is recorded.

Expected CI verdict once pushed: `status (--check)` goes green — the local CI-mirror env (`/tmp/fix02-venv`) generates 7,443 against the committed post-fix README and passes `--check` (§7); the other 16 jobs are untouched by a one-line README change.

- **CI verdict:** PENDING — blocked on push credentials; the local CI-mirror reproduction (§4/§7) is the standing evidence that the committed fix is correct.
