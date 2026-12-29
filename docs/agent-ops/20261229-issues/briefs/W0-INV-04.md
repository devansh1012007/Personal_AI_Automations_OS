# Brief — W0-INV-04 (Investigator, read-only) · wave 0 · run 20261229-issue-sweep

## 1. Role and mission
Mission: verify, criterion by criterion, whether issue #307 (listing surface for open work:
GET /tasks, GET /gates, gate_history callers, dashboard + chat wiring) is FULLY implemented on
`main`. Why: `main` carries three commits tagged `(#307)` but the issue is still open; we need
to know whether a PR can simply close it with regression coverage, or whether a gap remains.
Your role: read-only investigator.

## 2. Required reading (in this order)
1. `RUN/templates/STANDING-ORDERS.md` (binding)  [RUN = /home/z/projects/PAA/download/ops-20261229-issues]
2. `/home/z/projects/PAA/Personal_AI_Automations_OS/AGENTS.md` (in full)
3. Issue text: `RUN/issues/307.md`
4. Report template: `RUN/templates/REPORT-TEMPLATES.md` (Investigation)
5. Repo (read-only, `main` @ 8eeaf897, has `.venv`): `/home/z/projects/PAA/Personal_AI_Automations_OS`
   Key files: `src/paa/api/app.py` (routes `GET /tasks` ~line 264, `GET /gates` ~274),
   `src/paa/api/listing.py` (109 lines), `src/paa/api/schemas.py` (`TaskSummaryView`, `OpenGateView`),
   `src/paa/ledger/recovery.py::open_task_correlations`, `src/paa/ledger/replay.py::project`,
   `src/paa/agents/orchestrator.py::gate_history` (callers at 523, 1111, 1296),
   `src/paa/tui/dashboard.py` (~307-316 awaiting gates), `src/paa/tui/runner.py` (~1319-1331 and the
   `/tasks`, `/gates` chat commands — grep them), the chat assistant path that surfaces open gates,
   `tests/api/test_listing.py`, `tests/tui/test_runner_panels.py`, `tests/tui/test_chat_app.py`.
6. History: `git show 3d7d7463 --stat`, `git show ffe16526 --stat`, `git show 4d1f09b5`.

## 3. Task
For EACH item in the issue's "Fix" and "Impact" paragraphs, classify DONE / PARTIAL / MISSING with
`path:line` evidence:
 (a) `GET /tasks` with **phase AND mandate filters** — the route takes `phase` and `requester`;
     is "mandate filter" satisfied by `requester`? What mandate attributes exist on
     `MANDATE_GRANTED` (grep the payload fields) and is anything filterable missing (e.g. policy,
     scope)? Is the filter validated (unknown phase → 422)? Pagination/limit bounds (1..500)?
 (b) `GET /gates` lists open human gates with **correlation id, role, question and age** — check
     every field of `OpenGateView` against that list; how is "age" computed (clock source, UTC,
     negative-age guard when `created_at` is in the future)? Which gate events count as "open"
     (`AWAITING_HUMAN`? which event types; is a RESOLVED gate excluded)? Re-read commit 4d1f09b5's
     reason ("read the gate question from the attestation event itself") and check the fix is sound.
 (c) "Wire both into the **dashboard**" — what does the TUI show now beyond "awaiting gates: N"
     (ids? questions? ages?) and is it fed from `listing.py` (the shared model) or a parallel path?
 (d) "Wire both into the **chat assistant**" — which `/tasks` and `/gates` commands exist, do they
     call the same models, are they tested?
 (e) `gate_history()` callers — confirm each caller and that the issue's "no caller" claim is stale.
 (f) Auth: both routes require the bearer token (`_auth`); check the token is not leaked and that
     `redact` is applied to question text. Any hostile-input angle (`limit`, `phase` parsing)?
 (g) Tests: which assertions pin each behaviour; do they assert specific values? Run the scoped
     suites and report counts: `tests/api/test_listing.py`, the tui tests touching listing.
 (h) Docs: is the listing documented anywhere user-facing (user guide, API docs, CHANGELOG)? The repo
     requires docs when behaviour/interfaces change — list where a mention belongs (check how other
     routes are documented).

## 4. Ownership
WRITE-SET: only `RUN/reports/w0-investigation/W0-INV-04-issue307.md`. READ-ONLY: everything else.
FORBIDDEN: git state changes, repo edits, `gh`. Scratch only under `/tmp/inv-307/`; list every file.

## 5. Deliverables
Report (ORCH-DIGEST first). If everything is DONE, say so plainly and propose the minimal PR content
that would be a legitimate "close #307" PR (regression tests for anything weakly pinned, docs/CHANGELOG
if missing, `Closes #307`). If a gap exists, give the exact recommended change list and test plan.
Final message ≤ 10 lines: `STATUS | W0-INV-04 | #307 | report | none | blockers`.
