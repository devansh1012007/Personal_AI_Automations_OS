# SUMMARY — run 20261217-trackb-boundary-mediums (Track B, rule 2)

**Branch:** `ops/20261217-trackb-boundary-mediums` · BASE: main @ `1edf7c9` (PR #34, the
all-phases close-out) · this file written at wave-2 completion.

## The outcome

The plan §9 rule-2 target — "zero open MEDIUMs in security-boundary modules" — is met,
and it was met by the truth the ledger was not telling: W0-INV verified every one of the
30 boundary-module REMAINING MEDIUMs against the live tree (row by row: the current
handling code, the covering test, the blame-cited fix commit) and found **all 30 already
fixed** — the fixes had landed in earlier campaigns without the rows being flipped.
The campaign therefore became a reconciliation: flip the 31 rows (30 MEDIUM + the co-site
LOW, equally fixed), close the one coverage gap found (the attest-build door test), and
make the README/progress numbers tell the same story.

## The evidence chain

| Step | What | Evidence |
|---|---|---|
| W0-INV | 30 boundary MEDIUMs verified FIXED in live `1edf7c9`; 0 STILL-LIVE; 2 DECIDED residuals recorded | `reports/W0-INV.md` (row-by-row table: live handling lines, covering tests, blame commits); commit `8bbbe0e` |
| W1-REC | 31 ledger rows → `FIXED-ON-TOUCH`, `line_after_pull` re-anchored, `fix_commits` cited; README status table gains the on-touch column; `progress.md` snapshot appended; boundary MEDIUMs remaining: **0** | commit `f792050`; the flip script `scripts/`-side (orchestrator, not in-repo) |
| T-101 | the one coverage gap closed: `paa attest build` CLI door refuses a group-readable default-path key (exit 2, `attest refused`, `group/world accessible`, no traceback) + the fallback flag never softens a permission refusal | commit `abeda59`; `tests/attest/test_cli.py` (38 passed, ruff+mypy clean) |
| T-REV-1 | independent review: **APPROVE-WITH-CHANGES** — all 31 citations re-verified against live code/tests/git; "zero boundary MEDIUMs" independently re-counted at 0; CSV hygiene pass (673 rows, exactly 31 differ, only the three intended fields); 2 minors + 4 notes, all dispositioned | the review report (in the orchestrator's records); T-REV-1 row in `01-work-ledger.md` |
| T-IMPR-1 | both minors fixed (mission scope count 29→30 + the reconciliation-wave wording; work-ledger rows) + notes applied (citation re-anchors for the +63-line door-test insertion, the blame-pruning note, the Traceback guard on the second door test) | this commit |
| T-GATE-FINAL | ruff `src tests` → "All checks passed!" (0 findings); mypy `src` → "Success: no issues found in 269 source files"; full suite → exit code 0, progress-derived **7,572 passed + 246 skipped + 1 xfailed = 7,819 collected**; the attest scope suites green throughout; the README status block regenerated 7,817→7,819 for the two door tests (CI's status job caught the stale block on the first PR check — the repo's own convention, cf. the 6f50025 regen) | the gate transcript (commands + results above) |
| T-MERGE | merged as **PR #35** (`15740d1`, 2026-12-17); CI 17/17 pass + the named bundle-verify skip; the status check green after the README regen | `15740d1`; the board row this campaign appends |

## The known-left after this campaign

- **Boundary MEDIUMs: zero** (rule-2 target held). The 180 open MEDIUMs sit outside the
  security boundary (coder/tui/chat/pipelines/skills/storage/agents-non-policy...).
- The 388 open LOWs stay for the plan's P3 themed sweeps / judgement triage.
- The 2 DECIDED residuals (row 3: `warn` is audible but decides nothing by design;
  row 23: the three-homes recursion split) are recorded in W0-INV so future audits do
  not re-file them.
- Track B rule 5 (report the right number): the number to report from now on is
  boundary-module MEDIUMs — zero — not the 568 total REMAINING.

## Note on the README status block (corrected)

The first PR check failed on `status (--check)`: the door tests added 2 to the collected
count (7,817 → 7,819) and the committed README block still carried main's 7,817. The
wave-1 test commit missed the regen — the exact staleness the repo's own history has hit
before (commit 6f50025: "b6f685a added 2 tests, so the committed block went stale again").
The block is regenerated here to 7,819 and `--check` now passes. An earlier note in this
file (and in the PR body) misread the diff orientation of the check's output and called
this a transient; it was not — it was a stale block, plain and simple.
