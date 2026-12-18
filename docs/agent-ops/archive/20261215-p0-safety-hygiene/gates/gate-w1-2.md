# Gate — wave 1 run 2 (re-gate after improvement) — 2026-12-15

- HEAD at gate: `ed4b5d1` + improvement commits `6dfc304`/`4d096b5` + ORCH docs `a31d00f` · WAVE_BASE_SHA: `660711b`

| Step | Command | Result | vs baseline |
|---|---|---|---|
| Lint (ruff) | `python -m ruff check src tests` | All checks passed! | = baseline |
| Typecheck (mypy) | `python -m mypy src` | Success: no issues found in 267 source files | = baseline |
| Unit+integration (pytest) | background full run → `/tmp/gate-w1-2-pytest.log` | 7,181 passed + **1 FAILED** (`test_every_referenced_line_is_not_blank`) + 246 skipped + 2 xfailed (dot-count parse; 7,430 collected = +11 over run 1, the improvement's new tests) | the 1 failure = citation rot, repaired → see below |
| **Failure triage** | `pytest tests/conventions/test_docs_references.py::test_every_referenced_line_is_not_blank -q` | `docs/Audit/FINDINGS_REGISTER.md:136: 'src/paa/cli/record.py:253-254' — the cited line is blank` | wave-1 line shifts landed an already-rotting citation on blanks (repair agent found it was wrong-module transcription rot since row creation — the cited content lives at `recorder/core.py:292`) |
| **Repair** | W1-FIX-01: re-anchor to `src/paa/recorder/core.py:292` (commit `001381e`) + sibling sweep | `pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py -q` → 19 dots, exit 0 (pre-fix run reproduced the failure verbatim) | lock green |
| Status block | `scripts/status.py --write` then `--check` (ORCH, post-repair) | green (regenerated for +11 collected) | regenerated |
| Delta review | W1-REV-02 | APPROVE-WITH-CHANGES: 9/9 fixes verified, refactor behavior-preserving, 0 BLOCKER/MAJOR (1 MINOR = the status regen, done; 1 NIT) | pass |

**Effective final counts: 7,182 passed / 246 skipped / 2 xfailed / 0 failed** (7,181 from the background run + the repaired lock suite re-run; the 1 F was the repaired citation test). 0 failed relative to baseline. Flakiness: improvement tests run ×2 by W1-IMPR-01 (identical), ×1 in the delta review.

Mutation-closure: W1-IMPR-01 executed the four TREV mutation survivors + record-loop mutants as /tmp mutants — every lock now turns RED.

Gate verdict: GREEN relative to baseline → Wave 1 closed. Reviews: REV-01 (0B/0M), TREV-01 (0B/0M), delta REV-02 (0B/0M); findings 9 FIXED / 4 DEFERRED / 1 MINOR fixed; repair 1 commit; deferral dispositions in the ledger.
