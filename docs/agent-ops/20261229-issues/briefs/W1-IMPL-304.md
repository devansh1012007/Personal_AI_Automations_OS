# Brief — W1-IMPL-304 (implementer) · wave 1 · issue #304 (extend PR #548)
Read W1-COMMON.md first. Mission: complete PR #548 so it can honestly CLOSE #304 per operator decision D4: the residual is
documented, PAA's mediation half is pinned against the real wire shape, every ACP row states its approval posture truthfully,
and the PR says plainly that the live posture is unverified (no live opencode run will be done).
Worktree/branch: /home/z/projects/PAA/wt/fix-304-acp-residual · fix/304-acp-write-terminal-residual.
Required reading: W0-INV-05 report §3 (A.1-A.4), §5.3, §8, §12 (recommended change list), §13 (verified vs unverified).
## Step 0 — bring the branch up to date (AUTHORISED for this brief only)
The PR is DIRTY behind main 69f76506. In the worktree: `git fetch origin` then `git merge origin/main`. Resolve ONLY as follows:
README.md → take main's file wholesale, then regenerate with `.venv/bin/python scripts/status.py --write`;
CHANGELOG.md → keep BOTH sides' bullets; `src/paa/thread/harness.py` / `tests/thread/test_harness_rows.py` /
`src/paa/agents/manifest.py` → keep both hunks (the PR's rows + main's new rows). `tests/acp/test_client_mediation.py` → KEEP BOTH sides' added test functions (main's journal tests from batch-3 and the PR's mediation tests; adjacent additions) — resolve, then run the file once and confirm every collected test from both sides is present. Any OTHER conflict or any doubt → `git merge --abort`, report BLOCKED with the conflict hunks. Finish with `uv sync --frozen --extra dev` and run `pytest tests/acp tests/thread -q` once.
## Scope (D4: docs + fake-agent test; no live run; do NOT advertise fs.writeTextFile/terminal)
1. `tests/acp/test_opencode_permission_ask_live.py`: forward credentials/state to the child from explicitly operator-provided
   env names (reuse the harness row's XDG allowlist / `_provider_environment`); SKIP (not fail) when none configured; select
   `TOOL_CALL_PROPOSED` rows with `payload["tool"] == "edit"`; assert end_turn; keep `assert not written`.
2. `src/paa/thread/harness.py` + `src/paa/agents/manifest.py`: set `approval_mode` on each ACP-capable row to its honest value
   (opencode: leave `None`/unverified and say so with the D4 reason; claude-code/codex: their CLI posture); drop "if driven via ACP"
   from rows that have no ACP path; name `OPENCODE_PERMISSION` / `permission.edit="allow"` as the posture-suppressing bypass.
3. `tests/acp/test_client_mediation.py`: fake-agent case — ask named `"edit"` with `rawInput={filepath,diff}` and option ids
   `once/always/reject`; pin PAA's half of the real wire shape (INV-05 §3 A.2).
4. `src/paa/cli/acp.py` + `src/paa/acp/client.py` docstrings: "T2 front" → "mediated front (T1-capped until the per-agent live check passes)".
5. `tests/thread/test_harness_rows.py` expectations updated accordingly; README STATUS regenerated; CHANGELOG bullet (Security/Changed).
6. Report: a ticket-ready note for a SEPARATE issue (terminal/write mediation surface) — do not implement it.
## Ownership
WRITE-SET: files above only. FORBIDDEN: new registry rows, `src/paa/acp/codex.py`, opencode.py internals (owned by #290).
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-impl/W1-IMPL-304.md
