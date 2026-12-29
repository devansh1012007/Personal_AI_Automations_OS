<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-311 | role: IMPR | task: W1-IMPR-311 | issue: #311
status: IN-PROGRESS (skeleton created before any edit; final status set at the end)
code_commits: none yet | worktree /home/z/projects/PAA/wt/fix-311-claude-acp-bridge, branch fix/311-claude-code-acp-bridge-pin @ 2f9408ed (base 69f76506)
tests: baseline [RAN `.venv/bin/python -m pytest tests/acp/test_claude_agent_adapter.py tests/thread/test_harness.py tests/thread/test_harness_rows.py -p no:cacheprovider -o addopts="" -q` -> 142 passed, 3 skipped in 0.89s (31 + 19 + 95 collected)]
findings: see disposition table §1 (every R-311-00N and R-311-TnnN)
ownership_violations: none
deferred_dependencies: see §1 and §6 (NEED lines posted in COMMS.md)
out_of_scope_findings: see §6
least_confident_about: see §6
confidence: see §6
<!-- ORCH-DIGEST:END -->

# W1-IMPR-311 — Improvement: issue #311 (pinned Claude Agent ACP bridge) — dispositions, fixes, tests

Worktree `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`, branch `fix/311-claude-code-acp-bridge-pin`,
start `2f9408ed` (base `69f76506`). [RAN `git branch --show-current` -> `fix/311-claude-code-acp-bridge-pin`;
`git status --short` -> empty; `git config user.email` -> `100227472+devansh1012007@users.noreply.github.com`]

Read in the ordered way: the brief, W1-COMMON, STANDING-ORDERS, W1-REV-311 and W1-TREV-311 in full, W1-IMPL-311,
AGENTS.md (573 lines). No agents spawned (brief rule 7). Every `path:line` below was re-read in THIS worktree.

(sections are appended as the work proceeds)
