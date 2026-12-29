# Brief — W1-IMPL-290 (implementer) · wave 1 · issue #290
Read W1-COMMON.md first. Mission: finish the OpenCode probe hardening so the security issue is truly closed: no raw vendor
banner anywhere in exception chains, and the binary that was probed is provably the binary that is spawned. Failure = a leak
path left open or a replacement-between-probe-and-spawn that still goes undetected.
Worktree/branch: /home/z/projects/PAA/wt/fix-290-opencode-probe · fix/290-opencode-probe-hygiene (fast-forwarded to main 69f76506; if not, `git merge --ff-only origin/main`).
Required reading: W0-INV-01 report §3(a)-(c), §4, §6-8 and "Recommended change list" (follow items 1-4).
## Scope
1. Cause chain: `traceback.format_exception(exc)` of every refusal in the OpenCode probe path must not contain the vendor
   output — fix at the source (do not chain the raw ValueError, or report `len(reported)` instead of `{reported!r}` in
   `evals/harnesses.py` after checking what tests pin). Test with a sentinel banner (fails today).
2. Identity check: capture a stat identity (st_dev, st_ino, st_mtime_ns, st_size, mode) right after the probe; compare it
   immediately before `AcpClient.start` (the spawn); refuse by name on mismatch (in-place replacement). Test: overwrite
   between resolve and spawn → refused (fails today). Resolve once via `Path.resolve()`; never re-`which`.
3. Interpreter question: if the target's shebang names an interpreter that is not on the sandbox PATH
   (`/usr/local/bin:/usr/bin:/bin`), refuse by name BEFORE spawn instead of exiting 127 mid-session — implement and test.
4. Same-invariant leaks elsewhere (fix at the source, not just the one call site): the thread harness version probe
   (`src/paa/thread/harness.py`, the mismatch refusal INV-01 §4 cites ~:638) and `src/paa/evals/harnesses/opencode.py`
   (~:164-170) put raw vendor output into error details. Fix both; re-pin `tests/thread/test_harness_version_probe.py`
   expectations with documented evidence that the old assertion pinned the leak (not a weakening: the new assertion must
   assert the raw output is ABSENT and the remedy is named). Keep hunks in harness.py minimal (two sibling PRs edit other regions).
5. Hostile inputs: banner with markup/newlines/5000 chars → only a length is reported; oversized/unparseable → named refusal.
## Ownership
WRITE-SET: `src/paa/acp/opencode.py`, `src/paa/cli/acp.py` (only the identity capture/compare call), `src/paa/evals/harnesses.py`,
`src/paa/evals/harnesses/opencode.py`, the version-probe lines in `src/paa/thread/harness.py`, the tests that pin them
(`tests/acp/test_opencode_probe.py`, `tests/acp/test_opencode_adapter.py`, `tests/thread/test_harness_version_probe.py`,
the evals test(s) whose message you change), `docs/interfaces/opencode-support.md` if wording changes, CHANGELOG.md (Security), README STATUS.
FORBIDDEN: `src/paa/agents/manifest.py`, harness rows, anything for other issues.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-impl/W1-IMPL-290.md
