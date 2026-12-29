# Brief — W1-IMPR-290 (improver) · wave 1 · issue #290
Read W1-COMMON.md + templates/STANDING-ORDERS.md. Worktree/branch: /home/z/projects/PAA/wt/fix-290-opencode-probe · fix/290-opencode-probe-hygiene @ 2a42217d.
Mission: resolve every review finding on the OpenCode probe hardening — each ends FIXED / REJECTED (evidence) / DEFERRED (reason) — and strengthen the tests.
Inputs: reports/w1-review/W1-REV-290.md and W1-TREV-290.md (read both in full); the implementer's report; the task brief.
## Must address
- R-290-001 DO NOW: a FIFO swapped in hangs `_fingerprint`/`_read_head` forever (open() blocks) while main failed cleanly → refuse by name within a bound
  and never hang (e.g. `os.stat` + `stat.S_ISREG` check before any open, or `os.open(..., O_NONBLOCK|O_RDONLY)` + fstat; keep the one-fd fstat-before/after
  discipline the reviewer validated). Test with a tmp_path FIFO and a bounded wait (the suite has no pytest-timeout: use the repo's existing subprocess/
  alarm pattern — read how other tests bound a hang, do not invent a sleep).
- R-290-002 DO NOW: `#!/usr/bin/env -S NAME=value cmd` is falsely refused — parse `env -S` correctly (the interpreter is `/usr/bin/env`, which IS on the
  sandbox PATH); still refuse a shebang whose interpreter is absent from `/usr/local/bin:/usr/bin:/bin`, BEFORE spawn.
- Every TREV P1 (must) and P2 (should) case (mutations: same-size same-tick rewrite, mtime/ctime restored, mode change, symlink retarget, inode reuse, hash
  on a different path than probed, compare skipped on one path; FIFO; env -S; absent interpreter; exception chain via __cause__/__context__; oversized
  banner → only a length). Fix MINOR/NIT items ≤5 lines; DEFER others with reason.
## Rules
WRITE-SET = the #290 files (opencode.py, cli/acp.py compare site, evals/harnesses.py, evals/harnesses/opencode.py, harness.py version-probe lines, their tests,
docs/interfaces/opencode-support.md if wording changes, CHANGELOG, README STATUS). `evals/harnesses/claude_code.py` is OUT (follow-up ticket in report).
No band-aids; no test weakening; every added test fails on today's code (record it). `scripts/status.py --write` in the SAME commit as test changes;
`pytest tests/conventions -q -p no:cacheprovider`; `git commit -F <file> -- <paths>` (trailers, Refs #290).
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-improve/W1-IMPR-290.md (disposition table; per-file changes; commands+results; residual risks).
