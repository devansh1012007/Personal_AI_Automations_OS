# Brief — W0-INV-01 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: establish, with evidence, exactly which parts of GitHub issue #290 are already fixed on `main`
and which remain open, and produce the implementation-ready facts for the remainder.
Why: the issue is open and has no linked PR, yet `main` carries two commits tagged `(#290)`.
A false "done" would close a security issue that is not fixed; a false "not done" would redo work.
Your role: read-only investigator. You edit NO source file; you write only your report.

## 2. Required reading (in this order)
1. `/home/z/projects/PAA/download/ops-20261229-issues/templates/STANDING-ORDERS.md` (binding; note the layout section)
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (the repo rules; read in full)
3. The issue text verbatim: `/home/z/projects/PAA/download/ops-20261229-issues/issues/290.md`
4. Report template: `/home/z/projects/PAA/download/ops-20261229-issues/templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only; on `main` @ 8eeaf897; has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`
   Files: `src/paa/acp/opencode.py` (141 lines), `tests/acp/test_opencode_probe.py`,
   `tests/acp/test_opencode_adapter.py`, `src/paa/core/errors.py` (PaaError), anything that journals
   or logs `PaaError.details` (grep for `details` consumers in `src/paa/agents/acp_adapter.py`,
   `src/paa/thread/`, `src/paa/observability/`).
6. History: `git log --oneline -- src/paa/acp/opencode.py`; `git show 6697ea0a`; `git show 1891403a`;
   `git show 1649c474 --stat`.

## 3. Task
For EACH acceptance item in the issue, classify DONE-ON-MAIN / PARTIAL / MISSING / NOT-REPRODUCIBLE
with `path:line` evidence and a reproduction or tight code-path reasoning:
 (a) Lines that put `actual=output[:160]` (raw vendor banner) into `PaaError` details — both the
     version-mismatch refusal AND the unparseable-output refusal; and whether any OTHER path still
     puts raw vendor output into `details`, exception messages, log records, or ledger rows.
 (b) `shutil.which(binary_name)` PATH resolution — is the binary resolved ONCE to an absolute real
     path (symlinks resolved), is the probe run against THAT path, and is the SAME path returned for
     the later spawn (the probe-to-spawn TOCTOU gap)? Trace the caller: where does the returned path
     go, and is there any path where a second `which` or a re-resolution happens between probe and spawn?
 (c) Is the symlink-resolved path (`Path.resolve()`) pinned and re-verified right before spawn
     (e.g. identity check: same inode/mtime/size/hash) or is the gap merely narrowed? State honestly
     what remains and whether the issue's wording ("A replacement between probe and spawn is not detected")
     is fully satisfied.
 (d) What tests pin each behaviour? Do they fail without the fix (reason it through from `git show`)?
Also: what does the issue's `priority: low` security label imply for any residual? List which test
files/directories cover this area and the exact scoped pytest commands.

## 4. Ownership
WRITE-SET: only `/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-01-issue290.md`
READ-ONLY: everything else. FORBIDDEN: any git state change, any edit in the repo, `gh` commands.
Scratch (if needed) only under `/tmp/inv-290/`; list every scratch file.

## 5. Deliverables
Report at the path above, started early, appended as you work, ORCH-DIGEST first. If anything remains
MISSING or PARTIAL, give a precise recommended change list (file, symbol, what) and a test plan
(cases that must fail before the fix). Final message ≤ 10 lines:
`STATUS | W0-INV-01 | #290 | report path | commits none | blockers`.
