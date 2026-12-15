# Gate — wave 1 run 3 (re-gate after improvement + fixes) — 2026-12-15
- HEAD: `8950ea6` · W1_BASE: `3c91c00`
| Step | Command | Result | vs baseline (P0 close: 7,443 collected = 7,195/246/2/0) |
|---|---|---|---|
| ruff | `python -m ruff check src tests` | All checks passed! | = |
| mypy | `python -m mypy src` | Success in 268 source files (1 error found post-improvement, fixed by W1-FIX-02 `8950ea6` at root cause — snapshot compensations report STATUS_UNREVERSED per the D1-A design) | 268 files (267 + effects_declare.py) |
| pytest (full, background) | `python -m pytest tests/ -q` | **7,386 passed / 246 skipped / 2 xfailed / 0 failed** (dot-count parse; 7,634 collected = +191, the wave's new tests) | **0 failed**; skips/xfails identical |
| conventions + markdown-links | scoped | 19+ green (post W1-FIX-01's 77-citation re-anchor across 26 docs) | green |
| docssite | `python -m paa.docssite --check` | exit 0 | green |
Gate verdict: GREEN relative to baseline → Wave 1 closed. Reviews: REV-01 0B/2M (both dispositioned: docs landed by IMPR-01; facade seam DEFERRED with disclosure), TREV-01 PASS-WITH-GAPS (gaps fixed or filed to Wave 2), delta REV-02 0B/0M. Improvement cycles used: 1/2.
