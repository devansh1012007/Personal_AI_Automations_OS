# W-DELTA-COMMON — delta review of improvement commits (READ-ONLY)
Protocol: W-REVIEW-COMMON.md (blind pass FIRST, claims audit after). Templates/STANDING-ORDERS.md binding.
Scope: ONLY the improvement commits of one issue — range `IMPROVE_BASE..HEAD` (your spawn message gives both SHAs; the implementer's
final commit is IMPROVE_BASE). Read the improver's report(s) AFTER your blind pass.
## Checks
1. For each disposition FIXED in the improver's report: is it really fixed in the code (read the lines), does the claimed new test exist, assert
   specific behaviour, and FAIL when the fix hunk is reverted (verify in a scratch worktree for the BLOCKER/MAJOR ones)?
2. For each REJECTED/DEFERRED: is the evidence or reason real and sufficient? A MAJOR/BLOCKER may not be DEFERRED without an orchestrator decision.
3. Regressions: did the improvement break anything the first review approved? Re-run the issue's scoped suites read-only (3× for the changed test files).
4. Scope: only files in the issue's ownership were touched; README STATUS regenerated in the same commit as test changes; CHANGELOG coherent;
   conventions suite green (`pytest tests/conventions -q -p no:cacheprovider`); ruff 0 / mypy 0 on touched files.
5. Band-aid hunt on the improvement itself (the list in W-REVIEW-COMMON). New `if TYPE_CHECKING:` classified. No test weakened.
Report: reports/w1-review/W1-DREV-<issue>.md — ORCH-DIGEST first; verdict; findings R-<issue>-Dnnn; what remains open. Final message ≤ 10 lines.
