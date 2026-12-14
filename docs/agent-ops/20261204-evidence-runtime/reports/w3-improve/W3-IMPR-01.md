<!-- ORCH-DIGEST:START -->
agent: W3-IMPR-01 (+ORCH) | scope: W3-REV-01 findings | status: DONE
findings: FIXED 5 | REJECTED 0 | DEFERRED 1
blockers_major_open: none
code_commits: c7bf056 (move 3: verify door 11-item block) | 183e891 (markup escape fix R-W3-005) | 1352bae (content re-anchor cli.md + sampled rot R-W3-001) | report_commit: <this docs commit>
tests_added_or_strengthened: pins landed with move 3; conventions+docssite green after each unit
ownership_violations: none
confidence: high (scoped suites green; every re-anchor read the cited line)
<!-- ORCH-DIGEST:END -->

# Improvement report — W3-IMPR-01 — wave 3

## 1. Dispositions
| Finding | Severity | Disposition | Evidence |
|---|---|---|---|
| R-W3-001 cli.md citation remap rotted (4 sampled) | MAJOR | FIXED | 1352bae: every cli.md cite into cli/*.py + report/*.py re-anchored from content; sampled Audit/architecture rot fixed; conventions+docssite green |
| R-W3-002 design move 3 (verify door 11-item block) not landed, no deviation | MAJOR | FIXED | c7bf056: landed as code on the verify human door per the design's door table |
| R-W3-003 docs/interfaces/report-format.md missing | MAJOR | FIXED | landed by ORCH after deadline cuts: docs/interfaces/report-format.md, content-true (module paths only, no rot-prone path:line), verified against schema.py:91/:140 |
| R-W3-005 raw markup in the build success path | MINOR | FIXED | 183e891: the build success path speaks no markup for its values |
| R-W3-004 (MINOR) / NITs | MINOR/NIT | DEFERRED | per the review's own disposition list; recorded in the ledger |

## 2. Verification at close
- pytest tests/conventions tests/docssite tests/report tests/cli tests/attest -q -> exit 0, 0 failed
- ruff check src tests -> All checks passed!; mypy src -> 0 issues in 262 files
