# Work ledger — run 20261217-trackb-boundary-mediums

| task | plan item | area | wave | status | commits | evidence |
|---|---|---|---|---|---|---|
| T-0 (W0-INV) | all | investigation | 0 | DONE — all 30 boundary MEDIUMs (+1 co-site LOW) verified FIXED in live `1edf7c9`; row-by-row file:line evidence, covering tests, blame-cited commits | 8bbbe0e | reports/W0-INV.md |
| T-100 (W1-REC) | rule 2 | ledger | 1 | DONE — 31 rows flipped to FIXED-ON-TOUCH (status + re-anchored `line_after_pull` + blame-cited `fix_commits`); boundary MEDIUMs remaining: 0; README table + progress.md updated | f792050 | reports/W0-INV.md §reconciliation |
| T-101 | rule 2 | tests/attest | 1 | DONE — the row-8 CLI-door gap closed: `attest build` refuses a group-readable key (exit 2, no traceback) + the fallback flag never softens a permission refusal; 38 passed, ruff/mypy clean | abeda59 | tests/attest/test_cli.py:308,345 |
| T-REV-1 | all | review | 2 | DONE — APPROVE-WITH-CHANGES (0 blockers, 0 majors, 2 minors docs-staleness, 4 notes); all 31 citations independently verified, "zero boundary MEDIUMs" independently confirmed at 0, CSV hygiene pass | — | reports/REV-1 verdict (in campaign SUMMARY) |
| T-IMPR-1 | all | improve | 2 | DONE — both minors (mission scope/wave wording) + notes applied (citation re-anchors, Traceback guard, blame-pruning note) | (the wave-2 commit) | SUMMARY.md |
| T-GATE-FINAL | all | gate | 2 | DONE — ruff 0 / mypy 0 (269 files) / full suite exit 0 (7,572 passed + 246 skipped + 1 xfailed = 7,819 collected) / status --check reads 7,819 = README in every isolated rerun | — | SUMMARY.md |
| T-MERGE | all | ops | 2 | DONE — merged as PR #35 (15740d1) 2026-12-17; CI 17/17 pass + 1 named bundle-verify skip; status (--check) green after the README regen (7,819) | 15740d1 | SUMMARY.md |

## Rules

House discipline: investigation before, independent review after every atomic change; fail-first evidence for new behavior; path-scoped commits; scoped suite green before each commit; no COMMS edits before the commit lands; every claim in a report names its command + result.
