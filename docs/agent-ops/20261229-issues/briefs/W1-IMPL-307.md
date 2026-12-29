# Brief — W1-IMPL-307 (implementer) · wave 1 · issue #307
Read W1-COMMON.md first. Mission: make PR "close #307" legitimate — every behaviour the issue names exists on main; add the
regression tests that pin it, the docs it never got, and the two small wiring fixes. Failure = closing an issue whose
behaviours are unpinned or whose docs lie.
Worktree/branch: /home/z/projects/PAA/wt/fix-307-listing-surface · fix/307-listing-surface (orchestrator fast-forwarded it to main 69f76506; if not, `git merge --ff-only origin/main`).
Required reading: W0-INV-04 report §3 (per criterion), §4-8, §12 (recommended PR, follow it in order), §11 (M8/M9 open items).
## Scope (all required unless marked)
1. `tests/api/test_listing.py`: the cases listed in INV-04 §12 item 1 — cleared gate absent from /gates & present in /tasks;
   rejected gate absent; future-dated gate → age 0 with asked_at preserved; past gate age ≈ now−asked_at; `sk-…` in goal and
   question → `***REDACTED***`; limit 1 and 500 → 200; missing Authorization → 401 on both routes; no mandate → requester None;
   question preferred over reason; phase+requester combined. Each must FAIL against a deliberate break of the line it pins — record the break and the failure in the report.
2. `src/paa/api/app.py` + `src/paa/api/listing.py`: correct the token/docstring wording; `requester` gets `max_length`;
   add a `basis` mandate filter ONLY if the MANDATE_GRANTED payload carries a simple string `basis` (symmetric with `requester`,
   same validation); document `scope` as not filterable. Unknown `phase`/`basis` values → 422 (verify what exists, pin it).
3. Chat renderers: print the WHOLE correlation id (the 12-char prefix is accepted by no gate door) — find the two renderers
   via INV-04 §3(d); keep output width sane. `summary` as the listing's third fallback if cheap.
4. Dashboard: route the open-task table through `listing.list_open_tasks` ONLY if it stays ≤1 file / ≤60 lines; otherwise DEFER with evidence.
5. `/health`: do NOT change its behaviour (owner decision M8 open). Add the CHANGELOG Security note that listings require the
   token and that /health autonomy rows carry redacted question text; list M8 in the report as an operator decision.
6. `CHANGELOG.md` (Unreleased → Added + Security), `docs/interfaces/api-reference.md` (re-point the five citations by reading
   the lines), `docs/user_guide.md` (GET /tasks, GET /gates rows), chat commands in the docs module INV-04 names (verify the file exists).
7. README STATUS block regenerated; Build-status row for the API subsystem hand-updated.
## Ownership
WRITE-SET: the files named above (+ README.md STATUS block, CHANGELOG.md). FORBIDDEN: anything under src/paa/acp, src/paa/thread, src/paa/agents.
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-impl/W1-IMPL-307.md
