# Brief — W0-INV-06 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: determine exactly what open PR #550 (branch `fix/416-acp-client-session-load`, "Refs #416
(client-method foundation; adapter/thread multi-turn resume wiring is a follow-up)") delivers against
issue #416, what remains to FULLY close it, and precisely why it conflicts with `main` (456 commits
behind, `CONFLICTING`). Your role: read-only investigator.

## 2. Required reading (in this order)
1. `RUN/templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Issue text: `RUN/issues/416.md`
4. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`.
   The PR branch is fetched: `git diff $(git merge-base origin/main origin/fix/416-acp-client-session-load)...origin/fix/416-acp-client-session-load`
   and `git show origin/fix/416-acp-client-session-load:<path>` (never check it out).
   PR files: `src/paa/acp/client.py` (+59), `src/paa/acp/protocol.py`, `src/paa/agents/acp_adapter.py`,
   `src/paa/cli/acp.py`, `src/paa/pipelines/acp_client.py`, `tests/acp/fake_agent.py`,
   `tests/acp/test_client_session_load.py`, `tests/cli/test_acp_client_door.py`,
   `tests/pipelines/test_acp_client_resume.py`, `docs/adr/0053-*.md`, CHANGELOG, README, 2 audit docs.
   Context on main: `src/paa/acp/client.py` (docstring line ~40 "No session/load"), `src/paa/acp/protocol.py`,
   `src/paa/agents/manifest.py` (`resume='vendor-session'` at ~416/439/462), `src/paa/agents/acp_adapter.py`,
   `src/paa/thread/engine.py`, `src/paa/thread/record.py`, `src/paa/thread/journal.py` (segments/stints —
   where a vendor session id could be persisted and later resumed), `src/paa/pipelines/acp_client.py`,
   `src/paa/cli/acp.py` (`paa acp client` door).

## 3. Task
A. Acceptance audit — for EACH item of the issue's "Recommended fix": (1) `session/load` added to the
   client; (2) the agent's `sessionId` persisted in the **thread record/segment**; (3) the
   `SandboxSession` kept alive across turns when the caller holds the client; (4) the session id mapped
   onto the **thread segment** so `paa thread run` can continue a prior agent session instead of
   always starting one. Classify DONE / PARTIAL / MISSING with `path:line` in the PR branch. Also check
   the follow-up commit `9c3d03a7 feat(acp,cli,pipelines): make session/load reachable and pin its cwd …`
   — what it wired.
B. Conflict analysis: list EVERY file where the PR branch conflicts with `origin/main` today. For each,
   show what `main` changed since the merge-base (`43baf242`) and what the PR changes, and state the
   correct resolution (keep both, prefer main's refactor and re-apply the PR's intent, etc.). Pay special
   attention to `src/paa/acp/client.py` (main changed since: check `git log --oneline 43baf242..origin/main -- src/paa/acp/client.py`),
   `src/paa/agents/acp_adapter.py`, `src/paa/cli/acp.py`, `src/paa/pipelines/acp_client.py`, README
   status block, CHANGELOG.md, audit docs (the repo's docs `path:line` lock — see AGENTS.md "A path:line
   in the documentation is a promise"). Verify with a trial merge in a THROWAWAY clone:
   `git clone -q /home/z/projects/PAA/Personal_AI_Automations_OS /tmp/inv-416/trial && cd /tmp/inv-416/trial &&
   git fetch -q origin fix/416-acp-client-session-load && git checkout -q -b trial origin/fix/416-acp-client-session-load &&
   git merge origin/main` — report `git status` / conflict markers, then STOP (do not resolve there).
C. Residual: what does the agent session id look like in the protocol (`sessionId` from `session/new`,
   `session/load` with `sessionId`), what does the fake agent support, and what must the thread segment
   schema gain (a column? both SQLite and Postgres schemas per AGENTS.md "parity lock")? Identify the
   existing persisted fields on a segment/record and the narrowest change that stores a vendor session id
   replayably (ledger event payload vs column — the ledger is the truth; what does the record/journal
   already persist?).
D. Exact scoped pytest commands; which tests exist in the PR; what on main pins the areas touched.

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-06-issue416.md` plus the throwaway clone under
`/tmp/inv-416/` (list it). READ-ONLY: everything else. FORBIDDEN: edits in the main clone, `gh`.

## 5. Deliverables
Report (ORCH-DIGEST first) ending with: the exact conflict-resolution recipe per file, the precise change
list to complete #416 in PR #550, and a test plan. Final message ≤ 10 lines:
`STATUS | W0-INV-06 | #416 | report | none | blockers`.
