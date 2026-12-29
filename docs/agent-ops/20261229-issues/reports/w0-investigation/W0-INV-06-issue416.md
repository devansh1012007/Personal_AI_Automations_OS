<!-- ORCH-DIGEST:START -->
agent: W0-INV-06 | role: INV | task: W0-INV-06 | issue: #416
status: PARTIAL (in progress — report being appended; see final digest at end of work)
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-06-issue416.md) + throwaway clone /tmp/inv-416/trial
tests: added 0, changed 0; scoped run: NOT-RUN yet (see §D / §8 for exact commands and outcomes)
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (investigator; see body)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: pending
confidence: pending
<!-- ORCH-DIGEST:END -->

# W0-INV-06 — Investigation: issue #416 (ACP client session/load) vs open PR #550 (`fix/416-acp-client-session-load`)

Run: 20261229-issue-sweep, wave 0. Role: read-only investigator. Report appended as work proceeds.

## 0. Ground truth established before analysis

[RAN `git rev-parse HEAD && git branch --show-current` in main clone -> `8eeaf8978aba16b82bf1e946db237e22d61aaf46`, branch `main`]
[RAN `git merge-base origin/main origin/fix/416-acp-client-session-load` -> `43baf2425da85f9b3082d4527c4c1995016408b2`]
[RAN `git rev-parse origin/main` -> `8eeaf8978aba16b82bf1e946db237e22d61aaf46` (same as local HEAD)]
[RAN `git rev-parse origin/fix/416-acp-client-session-load` -> `2671e31195f1cad2694dbb7f5c6ab9e3997c6b19`]
[RAN `git rev-list --count 43baf242..origin/main` -> 456; `43baf242..origin/fix/416-acp-client-session-load` -> 4]

PR branch commits (oldest first, from `git log --oneline 43baf242..origin/fix/416-...`):
- `f93a0ba3 feat(acp): add session/load support to AcpClient (#416)`
- `d8882b55 Merge remote-tracking branch 'origin/main' into fix/416-acp-client-session-load` (a merge of an *earlier* main, not today's)
- `9c3d03a7 feat(acp,cli,pipelines): make session/load reachable and pin its cwd to the workspace (#416)`
- `2671e311 docs: regenerate README status block`  <- PR head

(Sections 1–11 follow, appended below.)

