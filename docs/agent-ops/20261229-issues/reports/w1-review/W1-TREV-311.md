<!-- ORCH-DIGEST:START -->
agent: W1-TREV-311 | role: TREV | task: W1-TREV-311 | issue: #311
status: IN-PROGRESS (skeleton — final values replace this block at the end)
code_commits: none | files_changed: 1 (this report only)
tests: added 0, changed 0 (reviewer); scoped run: NOT-RUN-YET
findings: BLOCKER ? | MAJOR ? | MINOR ? | NIT ?
verdict: PENDING
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: ?
least_confident_about: PENDING
confidence: PENDING
<!-- ORCH-DIGEST:END -->

# W1-TREV-311 · #311 · TEST-quality review (READ-ONLY on source)

Subject: the tests of the pinned Claude Agent ACP bridge — worktree `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`
(branch `fix/311-claude-code-acp-bridge-pin` @ `2f9408ed`, base `69f76506` = origin/main, 5 commits).

Sections are appended in protocol order: 0 method · 1 test list · 2 per-test table · 3 fail-before proof ·
4 mutation thinking · 5 flakiness (3x) · 6 missing edge cases P1/P2/P3 · 7 honest-verification assertions ·
8 findings · 9 could-not-verify.

Label convention: **FACT** = read in the worktree or reproduced by a command shown here (`[RAN cmd -> result]`);
**INFERENCE** = follows from cited facts but not exercised; **UNVERIFIED** = not checked.
Context given by the launcher and used as-is (not re-derived): R-003 (`PinnedArgv` with EMPTY identities passes
the launch seam unverified), R-005 (resolver does not `.strip()` probe output), R-001 (row `known_bypass_paths`
overclaims what is pinned).

(IN PROGRESS — body appended as the review proceeds.)
