# W1-IMPL-208 — Implementation report (wave 1)

Task: implement GitHub issue #208 ("[P2] paa acp opencode refuses the installed OpenCode (v2.4.4)
against the pinned ACP adapter (==1.19.6)") per the investigation's recommended Option B.
Worktree: /home/z/my-project/work/wt/issue-208, branch fix/208-acp-opencode-version (fresh from
current main @ 91283a9d — the investigation's path:line claims were re-verified against this SHA;
drift from the investigation's BASE_SHA 593ee0aa was negligible: opencode.py identical, the
cli/acp.py opencode command sits at :323-379 (inv. said :321-376), the OPENCODE row pin at
harness.py:741, verify_installed_version at :495-554 — all as the investigation described).
Report lives in the run's ops dir (substituted per orchestrator instruction), not in the PR.

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-208 | task: T-208 | status: IN_PROGRESS
code_commits: none yet | pr: pending
files_changed: 0 | tests: added 0, changed 0 | scoped_run: pending
contracts_changed: none | status_block_regen: pending
ownership_violations: none | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

## Log (append-only as work proceeds)

- Read brief W1-IMPL-208, issue #208 text, INV-208 (fully), AGENTS.md conventions, ADR-0060 §5,
  the ambient-orchestrator G1 record (npm `opencode-ai@1.19.6` install channel of record),
  current src/paa/acp/opencode.py, src/paa/cli/acp.py, src/paa/thread/harness.py (sibling gate
  + OPENCODE row), src/paa/evals/harnesses.py (parse_reported_version / version_in_range),
  tests/acp/test_opencode_adapter.py, tests/thread/test_harness_rows.py pin test (read-only).
- All investigation claims re-verified against current code @ 91283a9d — see header. No
  contradictions found; the write-set from INV-208 §5 is followed as-is.
