<!-- ORCH-DIGEST:START -->
agent: W1-TREV-290 | role: TREV | task: W1-TREV-290 | issue: #290
status: PARTIAL (report in progress — sections below are appended as they are established)
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w1-review/W1-TREV-290.md)
tests: added 0, changed 0 (read-only); scoped run: in progress
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (counts pending)
verdict: pending
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: pending
confidence: med (in progress)
<!-- ORCH-DIGEST:END -->

# W1-TREV-290 — test-quality review of the OpenCode probe hardening (#290)

(Sections are appended as the review proceeds; the digest above is replaced by the final one at the end.)

## 0. Method

- Diff range: `origin/main` = `69f76506` (merge-base) .. `HEAD` = `2a42217d` on
  `fix/290-opencode-probe-hygiene`, worktree `/home/z/projects/PAA/wt/fix-290-opencode-probe` (clean: `git status --short` empty).
- Read blind BEFORE any implementer report: `git diff origin/main..HEAD -- src/paa/acp/opencode.py`,
  `-- src/paa/cli/acp.py src/paa/evals/harnesses.py evals/harnesses/opencode.py src/paa/thread/harness.py`,
  and all five changed test files in full (plus `git show origin/main:<file>` for each, to see what
  main asserted).
