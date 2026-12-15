# Gate — final (wave 2 close = final gate) — 2026-12-15

- HEAD at gate: `eb45929` + fixes (`8f1079f` report) · Branch diff base: `1b534b6` · W2_BASE: `9f8de28`

| Step | Command | Result | vs baseline |
|---|---|---|---|
| Lint (ruff) | `python -m ruff check src tests` | All checks passed! | = baseline |
| Typecheck (mypy) | `python -m mypy src` | Success: no issues found in 267 source files | = baseline |
| Status block | `scripts/status.py --write` + `--check` | green (regenerated for +24 collected) | regenerated |
| Full pytest | background run → `/tmp/gate-final-pytest.log` | **7,195 passed / 246 skipped / 2 xfailed / 0 failed** (dot-count parse: 7195 `.` + 246 `s` + 2 `x`; 7,443 collected = baseline 7,353 + 24 new tests: +11 improvement, +13 install-shape lock) | **0 failed**; skips/xfails identical |
| Conventions locks | `pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py -q` | 19 passed (W2-FIX-01, post-re-anchor) | green |
| docssite | `python -m paa.docssite --check` | exit 0 (citation-links 4964) | green |
| Lockfile tripwire | `uv lock --check` | exit 0 (W2-IMPL-02; verified by final reviewer too) | new, green |
| Whole-branch final review | W2-FINAL-01 | APPROVE-WITH-CHANGES — 0 BLOCKER / 0 MAJOR / 2 MINOR / 2 NIT; all P0 items verified landed with named commits; 219 scoped tests green at HEAD | pass |
| Ownership audit | `git diff --name-only 9f8de28..HEAD` vs `W2.tsv` | all owned except the 2 routed W2-FIX-01 repairs (documented addendum) | pass |

Failures: none. Flaky: improvement/lock tests re-run deterministic (×2 by IMPR-01; final reviewer re-ran scoped suites).

CI on the PR (run 49592303143): pip-audit, packaging, status(--check), bundle-verify, embed-image jobs green at gate-record time; the three gate shapes (minimal/dev/all — the first CI runs consuming `uv sync --frozen`) + coverage pending at record time; final verdict recorded in the board close-out.
