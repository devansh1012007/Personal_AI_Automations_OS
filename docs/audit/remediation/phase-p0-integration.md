# Phase P0 - Integration of PR #5 onto updated main (Milestone M0)

The fix branch was cut from the pre-pull tree (old main 474d457). Upstream main
has moved to `bb0be34` (158 files changed, +24,035 lines). Land the branch before
starting Phase P1:

1. `git fetch origin`
2. Rebase `audit/automated-fixes` onto `origin/main` (or merge main into the
   branch, per project convention).
   - Predicted conflict files (both sides touched):
     `src/paa/cli/main.py`, `src/paa/recorder/record.py`, `src/paa/recorder/proxy.py`,
     the three `src/paa/sandbox/*backend.py` files, `src/paa/evals/scoring.py`,
     `src/paa/attest/verify.py`.
   - If conflicts exceed the predicted set, merge instead of rebase and keep the
     per-finding commit history.
3. Re-run the regression suites already green-lit by the branch
   (tests/agents, tests/models, tests/validation, tests/memory, tests/pipelines,
   tests/improve, tests/recorder, tests/mcp_server, tests/observe, tests/thread,
   tests/storage, tests/coder) **plus** tests/sandbox and tests/attest.
4. Update the PR #5 description: re-validation note (0 findings fixed upstream),
   rebased commit range, request review.
5. Merge (merge or rebase-merge - not squash, to preserve per-finding history),
   delete the branch, tag `audit-baseline-1`.
6. Start Phase P1 branches from the merged main.

Post-pull re-validation summary (10 verification agents):

| Status | Count | Meaning |
|---|---|---|
| STILL_PRESENT | 18 | Byte-identical position |
| SHIFTED | 25 | Same defect, new line number |
| Empirically re-proven | 1 | verify.py workspace misreport (now line 889) |
| Fixed upstream | 0 | None |
| New CRITICAL/HIGH introduced by the pull | 0 | New code is additive/diagnostic |

Two of the 44 are additionally fixed on this branch (`record.py` oversized tail
line, `cli/main.py` PipelineResult rendering); the remaining 42 stay in the P1/P2
pool with the new coordinates recorded in `findings-ledger.csv`.
