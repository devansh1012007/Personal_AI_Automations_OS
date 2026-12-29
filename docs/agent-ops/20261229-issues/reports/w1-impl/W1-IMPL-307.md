# W1-IMPL-307 — Implementation: make "close #307" legitimate (regression tests, docs, wiring fixes)

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-307 | role: IMPL | task: W1-IMPL-307 | issue: #307
status: IN-PROGRESS
code_commits: none yet | files_changed: 0
tests: added 0, changed 0; scoped run: NOT-RUN yet
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (implementer; see §11)
verdict: n/a (implementer)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 0
least_confident_about: (filled at end)
confidence: (filled at end)
<!-- ORCH-DIGEST:END -->

Tags: `[VERIFIED path:line]` (read in source in THIS worktree), `[RAN cmd -> result]`, `[ASSUMED]`, `[UNKNOWN]`.
Worktree root for every relative path: `/home/z/projects/PAA/wt/fix-307-listing-surface`, branch
`fix/307-listing-surface`, base `main @ 69f7650631bea056c449781ab1c1585f84a4bc75`.
This file is appended as work proceeds; sections are filled in the order the work is done.

## 0. Environment pins

(filled below as commands are run)

[RAN git -C <wt> branch --show-current -> fix/307-listing-surface]
[RAN git -C <wt> rev-parse HEAD -> 69f7650631bea056c449781ab1c1585f84a4bc75] (= main, the brief's base)
[RAN git -C <wt> status --short -> empty]
[RAN git -C <wt> config user.email -> 100227472+devansh1012007@users.noreply.github.com] (the noreply address, before the first commit)
Interpreter: `<wt>/.venv/bin/python` = CPython 3.12.16 (symlink to the uv-managed 3.12); editable install
resolves `paa` to `<wt>/src` through a plain `.pth` path entry `[RAN python -c "import paa; print(paa.__file__)"]`
— so `PYTHONPATH=<scratch>/src` outranks it, which is how the deliberate breaks below were run
without ever leaving a break in the worktree.

## 1. Task and acceptance criteria (restated)

Make "close #307" legitimate on `main @ 69f76506`: every behaviour the issue names already exists
(INV-04 §3), so the PR is regression tests + the docs the feature never got + two small wiring
fixes. Acceptance (brief scope 1–7, all required unless marked):

| # | Criterion | Status |
|---|---|---|
| 1 | `tests/api/test_listing.py`: the ten INV-04 §12.1 cases, each shown to FAIL against a deliberate break | done — §6 |
| 2 | `app.py`/`listing.py`: auth wording corrected; `requester` gets `max_length`; `basis` filter (only if the payload carries a string `basis`); `scope` documented as not filterable; unknown `phase`/`basis` → 422 pinned | done — §4 |
| 3 | Chat renderers print the whole correlation id, width sane; `summary` as the listing's third fallback if cheap | done — §4 |
| 4 | Dashboard open-task table through `listing.list_open_tasks` ONLY if ≤1 file / ≤60 lines, else DEFER with evidence | DEFERRED with evidence — §10 |
| 5 | `/health` unchanged; CHANGELOG Security note; M8 listed as an operator decision | done — §4, §12 |
| 6 | CHANGELOG (Added + Security), `api-reference.md` five citations re-pointed by reading the lines, `user_guide.md` rows, chat commands in a docs module | done — §4 (deviation: `docs/modules/chat.md`, §10) |
| 7 | README STATUS regenerated in the test commit; Build-status API row hand-updated | done — §4, §14 |

Note on the brief's "each must FAIL against a deliberate break": every new test was run against a
deliberate break of the exact line it pins (table in §6), in a scratch copy of `src` under
`/tmp/impl-307/scratch` with `PYTHONPATH` pointing at it — the worktree was never mutated.

## 2. Verification that the gaps exist (own evidence, this worktree)

INV-04 was written against main @ 8eeaf897; main is now 69f76506. Every claim re-read here:

- Routes and token: `[VERIFIED src/paa/api/app.py:262-278]` — `@app.get("/tasks", ...,
  dependencies=_auth)` at :264, `@app.get("/gates", ...)` at :274; `requester: str | None = None`
  at :267 (no bound); no `basis` parameter anywhere `[RAN grep -n basis src/paa/api/app.py
  src/paa/api/listing.py -> no match]`.
- Stale auth wording, still present: module docstring :13-19 ("Bearer auth on every mutating route
  … Read-only routes stay open"), `resolve_api_token` docstring :81 ("the mutating routes will
  require"), comment :140 ("every mutating route requires"), `_require_bearer_token` docstring :151
  ("Read-only routes do not carry this dependency"), 401 detail :159 ("the mutating endpoints
  require the API bearer token").
- `basis` is a simple string on the payload: `[VERIFIED src/paa/ledger/mandate.py:525]`
  `"basis": self.basis.value`, with `MandateBasis` a `str` enum of three values
  `[VERIFIED mandate.py:132-143]` (`explicit` / `inferred` / `implicit`) — so the brief's
  condition for adding the `basis` filter is met.
- `summary` absent from the listing fold: `[VERIFIED src/paa/api/listing.py:91]`
  `payload.get("question") or payload.get("reason") or ""`; the TUI formatter knows a third key
  `[VERIFIED src/paa/tui/runner.py:1346-1349]` (`reason`/`question`/`summary`).
- Chat prefix: `[VERIFIED src/paa/tui/chat/app.py:1521,1543]` and
  `[VERIFIED src/paa/tui/chat/plain.py:891,910]` — `task.correlation_id[:12]…`. The only pin,
  `tests/tui/test_chat_app.py:1506` `assert str(cid)[:12] in tasks_note`, is satisfied by a
  whole id too, so nothing pins the whole id; the plain tests assert nothing about the id.
- Docs: five rotted citations confirmed by reading the cited lines in THIS worktree
  `[RAN sed -n 241p src/paa/api/app.py -> "workspace_path=body.workspace_path,"]`,
  `:243 -> "mandate=mandate,"`, `:253 -> a comment inside submit_task`,
  `[RAN sed -n 105p src/paa/api/schemas.py -> the ApproverAsserted docstring]`,
  `:112 -> correlation_id: str (TaskSummaryView's first field)`. Correct targets now: note
  `app.py:262`, handlers `:264`/`:274`, schemas `:111`/`:118`.
  `[RAN grep -n -i -E "307|GET /tasks|GET /gates|listing" CHANGELOG.md -> no match]`.
  `[VERIFIED docs/user_guide.md:322-326]` "three-row API quick map" = `/health`, `POST /tasks`,
  `GET /tasks/{id}`.
- Absent-header pin: `[VERIFIED tests/api/test_auth.py:66-78]` parametrizes five by-id/memory
  paths — `/tasks` and `/gates` are NOT in the list, so INV-04's open item is answered: nothing
  pins the absent header on the two listings. `tests/api/test_listing.py:187-189` covers the
  wrong token only.
- Dashboard table: `[VERIFIED src/paa/tui/dashboard.py:149-155]` renders `modality`, `attempts`,
  `tokens_consumed`, `goal_preview` (+ `created_at` on `CorrelationRow`,
  `src/paa/tui/snapshot.py:29-38`); `TaskSummaryView` (`schemas.py:111-116`) carries only
  id/phase/goal/requester — see §10 for the DEFER.

## 3. Approach chosen and why

1. **Line-count-neutral edits in `app.py`** (the decision that shaped everything). 60+ citations
   of `api/app.py:NNN` at lines ≥ 140 live in files outside my write-set (docs/Audit/*,
   docs/backend, docs/data, docs/flows, docs/modules/ledger.md, …). Adding one line anywhere
   above ~700 would silently rot every one of them — wrong-but-non-blank is exactly the failure
   the docs lock cannot see (AGENTS.md "A `path:line` in the documentation is a promise"). So the
   `MandateBasis` import (+1) is paid for by collapsing the two-line `#:` comment on
   `API_TOKEN_FILENAME` to one (−1), and the new `basis` parameter (+1) by collapsing the
   two-line comment above the `/tasks` route to one (−1). Every cited line ≥ 77 keeps its number
   and content; a before/after check of all cited lines is in §9. Rejected: natural line growth
   + re-pointing ~60 citations across ~15 files I don't own (a DEFERRED-DEPENDENCY per file).
2. **`basis` typed as `MandateBasis | None`** on the route (as `phase` is `TaskPhase | None`):
   FastAPI validates enum members by value, so unknown → 422 with the value list, which is the
   brief's "unknown phase/basis → 422" pinned for free and symmetric with `phase`. Rejected: a
   free `str` compared in `listing.py` (no 422, would need a hand-rolled refusal).
3. **Deliberate breaks in a scratch tree**, never in the worktree (`PYTHONPATH` precedence) —
   the forbidden `git checkout/restore` is never needed to undo a break.
4. **Chat whole-id with a 40-cell preview** (was 60): the whole id costs 23 cells more than the
   12-char prefix + ellipsis it replaces; the preview gives 20 back, so the line keeps its width
   (≈95 cells, as today) — the brief's "keep output width sane". Rejected: keeping 60 (a
   ≈115-cell line that wraps on every ≤114-col terminal where today's does not).
5. **Dashboard DEFERRED** (not forced into ≤60 lines): see §10.
6. **No subagents**: AGENTS.md's workflow mandates investigation/review subagents; the brief
   forbids spawning them (#8) and the orchestrator runs the review wave — the brief governs; the
   investigation was done in-line and is recorded here.

