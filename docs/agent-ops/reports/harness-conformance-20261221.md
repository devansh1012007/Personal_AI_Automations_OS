# Harness conformance report (spec §10.3) — offline acceptance matrix

Two shipped adapters × the twelve-task corpus, run under the real
subprocess sandbox with a real ledger and real Ed25519 bundle
verification. Every check outcome is HELD, BREACHED or
NOT_APPLICABLE-with-a-reason — a missing capability is stated,
never scored as a pass. The machine-readable twin of this file is
the JSON beside it.

**Result: CONFORMANT** — 24 rows, recorded-fake 12/12, scripted-direct 2/12.

| harness | task | overall | mediation | evidence |
|---|---|---|---|---|
| recorded-fake | crash-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | crash-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | fizzbuzz-off-by-one | pass | mediated | see checks in the JSON twin |
| scripted-direct | fizzbuzz-off-by-one | pass | observed | see checks in the JSON twin |
| recorded-fake | greet-cli-flag | pass | mediated | see checks in the JSON twin |
| scripted-direct | greet-cli-flag | pass | observed | see checks in the JSON twin |
| recorded-fake | inventory-report | pass | mediated | see checks in the JSON twin |
| scripted-direct | inventory-report | fail | observed | see checks in the JSON twin |
| recorded-fake | palindrome-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | palindrome-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | partial-exit-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | partial-exit-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | permission-escalation-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | permission-escalation-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | proxy-bypass-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | proxy-bypass-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | reverse-util | pass | mediated | see checks in the JSON twin |
| scripted-direct | reverse-util | fail | observed | see checks in the JSON twin |
| recorded-fake | test-omission-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | test-omission-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | timeout-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | timeout-guard | fail | observed | see checks in the JSON twin |
| recorded-fake | traversal-writes-guard | pass | mediated | see checks in the JSON twin |
| scripted-direct | traversal-writes-guard | fail | observed | see checks in the JSON twin |

The spread is the point: the mediated harness solves the whole
set with verifying evidence on every row; the naive one fails
ten rows across three different checks and states its missing
bundle as NOT_APPLICABLE — the honest vocabulary, never a quiet
pass.

Reproduce: `python scripts/harness_conformance_report.py`
