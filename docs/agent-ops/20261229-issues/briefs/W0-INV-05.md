# Brief — W0-INV-05 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: determine exactly what open PR #548 (branch `fix/304-acp-write-terminal-residual`, docs +
tests, "Addresses #304 … Refs #304 — kept open until the opt-in live check … has been run")
delivers against issue #304, what remains to FULLY close it, and whether the remaining live check
can actually be executed in this sandbox. Your role: read-only investigator.

## 2. Required reading (in this order)
1. `RUN/templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Issue text: `RUN/issues/304.md`
4. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`.
   The PR branch is fetched: read it with `git diff origin/main...origin/fix/304-acp-write-terminal-residual`
   and `git show origin/fix/304-acp-write-terminal-residual:<path>` (never check it out).
   PR files: `src/paa/agents/manifest.py` (+16), `src/paa/thread/harness.py` (+16),
   `tests/acp/test_client_mediation.py` (+133), `tests/acp/test_opencode_permission_ask_live.py` (new),
   `tests/thread/test_harness_rows.py` (+36), README status block.
   Context on main: `src/paa/acp/client.py` (~line 266 `clientCapabilities`), `src/paa/acp/protocol.py`,
   `src/paa/acp/fs.py`, `src/paa/acp/server.py` (the `paa acp serve` side — what capabilities IT
   advertises), `docs/adr/0053-*.md` (ACP v1 minimal), the T1/T2 tier definitions (grep `evidence_tier`,
   `T2`, `known_bypass_paths`), `src/paa/agents/manifest.py` external manifests.

## 3. Task
A. Acceptance audit — for EACH item of the issue's "Fix": (1) for each ACP binding, the agent's
   **approval mode** recorded in its row — list every ACP binding row (opencode-acp, codex-acp if any,
   claude ACP bridges if any) and whether `approval_mode`/posture is recorded, in the PR branch;
   (2) a **test that a write requires a permission ask** — what does `test_client_mediation.py` (PR)
   pin with the FAKE agent, and what does the opt-in live test do (`PAA_ACP_LIVE=1`)? Does a fake-agent
   test prove anything about a real agent's behaviour — state honestly what it does and does not prove;
   (3) residual documented in the harness row's `known_bypass_paths` — verify each row's text;
   (4) the "T2 claim rests on the agent's own permission asks" — what tier does each row cap at and is
   the cap justified? Classify DONE / PARTIAL / MISSING with `path:line`.
B. Live check feasibility: the live test needs the pinned opencode build. Find what version/range the
   repo pins for opencode (`src/paa/agents/manifest.py` / harness row; PR #483 mentions `>=1.19.6,<3.0.0`),
   whether opencode is installed here (`which opencode`), and — read-only — whether its release binary is
   downloadable from GitHub (`sst/opencode` releases; report the asset list and Linux x86_64 asset names
   and sizes; download to `/tmp/inv-304/` if reasonable, sha256 it, and report whether `--version` runs).
   Report whether the live test could legitimately run here, and what it would prove.
C. Should the client advertise `fs.writeTextFile` / `terminal` capabilities so writes and shell work are
   mediated by PAA (the issue's "Impact" framing)? Investigate what the protocol allows
   (`session/request_permission`, `fs/*` client capabilities in `protocol.py`), what the server side
   (`paa acp serve`) already implements, and whether mediating writes/terminals is a bounded change or
   a separate issue. Give options with tradeoffs; recommend the smallest correct scope for THIS PR.
D. Exact scoped pytest commands; what `tests/thread/test_harness_rows.py` pins.

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-05-issue304.md`. READ-ONLY: everything else.
FORBIDDEN: git state changes, repo edits, `gh`. Scratch only under `/tmp/inv-304/`; list every file.

## 5. Deliverables
Report (ORCH-DIGEST first) ending with a precise recommended change list and test plan to complete #304
in PR #548 and a clear statement of what can honestly be claimed verified vs unverified.
Final message ≤ 10 lines: `STATUS | W0-INV-05 | #304 | report | none | blockers`.
