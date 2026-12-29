<!-- ORCH-DIGEST:START -->
agent: W0-INV-08 | role: INV | task: ACP architectural map (shared seam for #290/#303/#304/#311/#416) | issue: #290,#303,#304,#311,#416
status: IN-PROGRESS
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-08-acp-map.md)
tests: added 0, changed 0; scoped run: NOT-RUN-YET
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (investigator; not an audit)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: (filled at end)
confidence: (filled at end)
<!-- ORCH-DIGEST:END -->

# W0-INV-08 — The ACP seam: one shared architectural map

Run: 20261229-issue-sweep, wave 0. Repo read at `main` @ `8eeaf897` (`git rev-parse HEAD`
[RAN `git -C /home/z/projects/PAA/Personal_AI_Automations_OS rev-parse HEAD` -> `8eeaf8978aba16b82bf1e946db237e22d61aaf46`]).
PR branches read with `git show origin/<branch>:<path>` and `git diff origin/main...origin/<branch>` only.

> Status legend: `[VERIFIED path:line]` = read in source at the cited line. `[RAN cmd -> result]` = a
> command I executed and its output. `[ASSUMED]` = inference, not read. `[UNKNOWN]` = not verified.
> Line numbers refer to `main` @ `8eeaf897` unless a branch is named.

(Sections are appended as work proceeds. Scratch files: see section 11.)

