# Brief — W1-IMPR-311 (improver) · wave 1 · issue #311
Read W1-COMMON.md + templates/STANDING-ORDERS.md. Worktree/branch: /home/z/projects/PAA/wt/fix-311-claude-acp-bridge · fix/311-claude-code-acp-bridge-pin @ 2f9408ed.
Mission: resolve every review finding on the pinned Claude Agent ACP bridge — each ends FIXED / REJECTED (evidence) / DEFERRED (reason) — and strengthen the tests.
Inputs: reports/w1-review/W1-REV-311.md and W1-TREV-311.md (read both in full); the implementer's report; the task brief; the ORCH routing ruling (opt-in, no shipped manifest row).
## Must address
- R-311-001 MAJOR (honesty): 172 of 177 first-party `dist/*.js` in the entry's import closure are unpinned, run before `--version` is handled, and are
  NOT declared. Fix the row's known_bypass_paths / `ENTRY_FILES` comment / ADR-0060 note so the text says exactly what IS checked (five entry files,
  name, exact version) and what is NOT (the rest of the import closure, node_modules, the spawned Claude CLI, node itself) — no "chain that decides what
  runs"/"before anything else" claims.
- R-311-002 residual TOCTOU on the ACP door (`execute()`'s re-check never reached there): either route the ACP door through the same re-check at the last
  moment before spawn if it is a bounded change in files you own, or name the residual precisely in the row text and report. R-311-003 harden the seam: a
  `PinnedArgv` with EMPTY identities must be refused, not passed (3-line change + test). R-311-005 spaced-pin disagreement: a row whose `version_range` carries spaces (`== 0.120.1`) refuses a correct install — make the pin parsing accept the legitimate spaced form (or normalise it) and pin it with a test.
  R-311-004 env gate on the ACP door = manifest allowlist vs the row's: state which is authoritative for this opt-in binding and make them consistent
  (if a shipped manifest row is gone, say how the binding is selected and which allowlist applies). DISPOSITION each of the other MINOR/NIT items.
- Every TREV P1 (must) and P2 (should) case (empty identities, partially-filled identities, symlink swap after the check, replacement between probe and
  spawn, trailing whitespace in probe output, wrong package/right version, right package/wrong version, unreadable entry file, interpreter absent from
  the sandbox PATH, duplicated entry paths, tarball-vs-installed mismatch, and assertions that pin the row text to what the code checks).
## Rules
WRITE-SET = the #311 files (claude_agent.py, harness.py bridge row + registry + validator, harness_runner.py, tests, ADR-0060 note, CHANGELOG, README STATUS).
No band-aids; no test weakening; every added test fails on today's code (record it). `scripts/status.py --write` in the SAME commit as test changes;
`pytest tests/conventions -q -p no:cacheprovider`; `git commit -F <file> -- <paths>` (trailers, Refs #311). The literal-\n trailers on earlier commits are
the orchestrator's to fix — do not rewrite history.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-improve/W1-IMPR-311.md (disposition table; per-file changes; commands+results; residual risks).
