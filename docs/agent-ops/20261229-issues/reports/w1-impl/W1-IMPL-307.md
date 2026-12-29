# W1-IMPL-307 — Implementation: make "close #307" legitimate (regression tests, docs, wiring fixes)

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-307 | role: IMPL | task: W1-IMPL-307 | issue: #307
status: DONE (one scope item DEFERRED with evidence: the dashboard open-task table, §10)
code_commits: 0328a1cc, cc7a590e, bf432a3c (branch fix/307-listing-surface over main 69f76506) | files_changed: 12 (src/paa/api/app.py, src/paa/api/listing.py, src/paa/tui/chat/app.py, src/paa/tui/chat/plain.py, tests/api/test_listing.py, tests/tui/test_chat_app.py, tests/tui/test_plain.py, CHANGELOG.md, README.md, docs/interfaces/api-reference.md, docs/modules/chat.md, docs/user_guide.md) ; diffstat:  12 files changed, 411 insertions(+), 46 deletions(-)
tests: added 13 (tests/api/test_listing.py), strengthened 2 (tests/tui/test_chat_app.py, tests/tui/test_plain.py); scoped run: pytest tests/api/test_listing.py tests/api/test_auth.py + the chat/plain/wiring/dashboard/runner-panels TUI files -> 200 passed; pytest tests/conventions -> 277 passed; ruff 0 / mypy 0 on the touched files; status --check OK
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (implementer; out-of-scope findings listed in §11: 4)
verdict: n/a (implementer)
ownership_violations: none claimed against the brief's "files named above"; NOTE ownership/W1.tsv lists only tests/api/test_listing.py, CHANGELOG.md, README.md for this agent — the brief's WRITE-SET is broader and was followed (§10)
deferred_dependencies: 1 — dashboard open-task table through listing.list_open_tasks (not a ≤1 file/≤60 lines change; evidence in §10); plus 4 citations/wording in files outside the write-set (§11)
out_of_scope_findings: 4
least_confident_about: the chat preview width choice (40 cells, a product judgement) and that editing the two tests/tui chat test files is read as in-scope
confidence: high — every behaviour pinned with a recorded failing break (18 + 4 deliberate breaks, §6); line-neutral app.py proven by a before/after snapshot of all 144 cited lines (§9)
<!-- ORCH-DIGEST:END -->

Tags: `[VERIFIED path:line]` (read in source in THIS worktree), `[RAN cmd -> result]`, `[ASSUMED]`, `[UNKNOWN]`.
Worktree root for every relative path: `/home/z/projects/PAA/wt/fix-307-listing-surface`, branch
`fix/307-listing-surface`, base `main @ 69f7650631bea056c449781ab1c1585f84a4bc75`.
This file is appended as work proceeds; sections are filled in the order the work is done.

## 0. Environment pins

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

1. **Line-count-neutral edits in `app.py`** (the decision that shaped everything). 97 citations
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


## 4. What changed (per file, why)

- `src/paa/api/listing.py` — `list_open_tasks` gains the keyword-only `basis`
  filter (`MandateBasis | None`), read from the same last-`MANDATE_GRANTED` loop as
  `requester` (`granted_basis`, compared to `basis.value`); docstring states the two
  mandate filters and that `scope`/`policy_version` are not filterable. `open_gate_view`
  now reads `question` → `reason` → `summary` (one `text = …` line feeding `redact`).
  `[VERIFIED listing.py:28-62, 104, 108, 110]`.
- `src/paa/api/app.py` — line-count neutral (897 → 897). Auth wording corrected at the
  module docstring (:13-19), `resolve_api_token` (:81), the comment (:140),
  `_require_bearer_token`'s docstring (:147-152) and 401 detail (:159 "this endpoint
  requires the API bearer token" — the `"bearer token"` substring `test_auth` asserts is
  kept). `/tasks` route (:262-272): `basis: MandateBasis | None` param,
  `requester: str | None = Query(default=None, max_length=256)` (the bound
  `ApproverAsserted.id` carries, `schemas.py:102`), and the call passes `basis=basis`.
  The `MandateBasis` import (:62) is paid for by collapsing the `#:` comment on
  `API_TOKEN_FILENAME` to one line (:76); the new parameter by collapsing the route
  comment to one line (:262). `/health` untouched.
- `src/paa/tui/chat/app.py` :1521-1522, :1543-1544 and `src/paa/tui/chat/plain.py`
  :891-892, :910-911 — the whole correlation id replaces `[:12]…`; goal/question preview
  60 → 40 display cells so the line keeps ≈ its width. Line-neutral in `app.py`
  (`docs/modules/console.md` cites its lines 565/263-269/281/2163-2171).
- `tests/api/test_listing.py` — +13 tests (§6), helpers `_mandated` / `_ruled` that
  write production-shaped `MANDATE_GRANTED` and `HUMAN_GATE_CLEARED/REJECTED` events
  (shapes read at `orchestrator.py:1477-1497`, `replay.py:372-385`).
- `tests/tui/test_chat_app.py` :1506, :1520 and `tests/tui/test_plain.py` :1452, :1483 —
  assert the whole id (the Textual gates assertion pins `f"{cid}  worker: …"` — the
  id-and-role shape of the gates line — because the joined system messages include
  the earlier `/tasks` note, which masked a truncated gates line in the first break run).
- `CHANGELOG.md` — one bullet under Added (routes, dashboard rows, chat commands),
  one under Security (token scope, redaction, `/health` rows; M8 recorded as open).
- `docs/interfaces/api-reference.md` :106-126 — five citations re-pointed by reading
  the lines (`app.py:262`, `:263`, `:274`; `schemas.py:111`, `:118`); parameter and
  behaviour paragraphs extended (filters, non-filterable `scope`, terminal phase → `[]`,
  cleared/rejected, future clamp).
- `docs/user_guide.md` :322-328 — "five-row API quick map" with `GET /tasks`, `GET /gates`.
- `docs/modules/chat.md` — new section "Slash commands for the open set" (see §10 for why
  this file and not `console.md`).
- `README.md` — STATUS block regenerated in the test commit (11,737 → 11,750 tests);
  Build-status row hand-updated from measured counts: `455 (api 131, daemon 8, cli 316)`.
  The row's old `api 81, daemon 19` were already stale (tests/api minus test_daemon.py
  collected 126 before my 13).

## 5. Blast radius and contracts

- Callers of `list_open_tasks`: `api/app.py:270` and `tui/chat/wiring.py:406` (keyword
  `limit` only) — the new parameter is keyword-only with a default, so both are
  unchanged. `list_open_gates`/`open_gate_view` callers (`app.py:278`, `wiring.py:417`,
  `tui/runner.py:408`) unaffected except that a `summary`-only payload now lists text.
- `git diff --stat 69f76506..HEAD`: 12 files, no file under `src/paa/acp`, `src/paa/thread`,
  `src/paa/agents` (the forbidden trees) and no schema/event change.
- `paa.api.listing` still imports without the `api` extra (it imports `paa.ledger.mandate`,
  which imports only `config`/`core.types`/`ledger.events`/`models.base`)
  `[RAN python -I -c "import paa.api.listing" -> ok]`. The conventions import sweep
  passed (277 tests), which includes the bare-interpreter sweep of every `src/paa` module.
- Auth contract: `_auth` still on every data-returning route; `test_auth.py` (17 tests)
  green; the detail string still contains "bearer token".
- Documentation citations: every `api/app.py:NNN`/`api/schemas.py:NNN` citation in the
  lock's scope snapshotted before and after (`/tmp/impl-307/scripts/cite_snapshot.py`):
  225 rows; the only rows whose content changed are on the reworded lines 76, 151, 262
  and 271 — **no cited line moved**. (Row 76 is cited only by `docs/plans/archive`,
  outside the lock; 151/262/271 were already pointing at the wrong thing — §11.)

## 6. Tests — what each proves, and the deliberate break it fails against

Method: `/tmp/impl-307/scripts/mutate.py` copies `src/` to `/tmp/impl-307/scratch/src`,
applies one break (asserting the old text occurs the expected number of times), and runs
the one test with `PYTHONPATH=<scratch>/src`; an in-loop check asserts
`paa.api.listing.__file__` resolves to the scratch copy. The worktree was never mutated.
Raw output: `/tmp/impl-307/out/mutate-listing.txt`, `mutate-chat.txt`.

| test (`tests/api/test_listing.py`) | line it pins | deliberate break | result |
|---|---|---|---|
| `test_a_cleared_gate_leaves_the_gate_listing_and_stays_an_open_task` | `listing.py:120` (`if state.phase is not TaskPhase.AWAITING_HUMAN: continue`) | phase check → `if False:` | **1 failed** |
| `test_a_rejected_gate_leaves_the_gate_listing` | `core/types.py:671` (`HUMAN_GATE_REJECTED` in `TERMINAL_EVENTS`) | membership removed | **1 failed** — see note |
| 〃 (gates half) | `core/types.py:671` **and** `ledger/replay.py:168` | both removed | **1 failed** |
| `test_a_future_dated_gate_clamps_its_age_to_zero_and_keeps_its_asked_at` | `listing.py:110` (`max(0.0, …)`) | clamp removed | **1 failed** |
| `test_a_past_gate_ages_from_its_asked_at` | `listing.py:110` | age → constant `0.0` | **1 failed** |
| `test_secrets_in_goal_and_question_are_redacted` | `listing.py:60` (`redact` on goal) | `redact` dropped | **1 failed** |
| 〃 | `listing.py:108` (`redact` on question) | `redact` dropped | **1 failed** |
| `test_limit_bounds_are_accepted_on_both_routes` | `app.py:268` (and the `/gates` twin) `le=500` | `le=499` on both | **1 failed** |
| `test_listings_refuse_a_missing_authorization_header` | `app.py:263` (`dependencies=_auth` on `/tasks`) | dependency removed | **1 failed** |
| 〃 | `app.py:274` (`/gates`) | dependency removed | **1 failed** |
| `test_a_task_without_a_mandate_lists_no_requester` | `listing.py:61` (`requester=asserted`) | `or "unknown"` | **1 failed** |
| `test_the_question_key_outranks_the_reason_key` | `listing.py:104` (key order) | `reason` first | **1 failed** |
| `test_a_summary_shaped_gate_lists_its_text` | `listing.py:104` | `summary` fallback dropped | **1 failed** |
| `test_phase_and_requester_filters_combine` | `listing.py:44` (phase filter) | filter disabled | **1 failed** |
| 〃 | `listing.py:52` (requester filter) | filter disabled | **1 failed** |
| `test_the_basis_filter_matches_the_mandates_basis` | `listing.py:54` (basis filter) | filter disabled | **1 failed** |
| 〃 (the two 422 assertions) | `app.py:266` (`basis: MandateBasis \| None`) | typed `str` | **1 failed** |
| `test_an_over_long_requester_is_refused` | `app.py:267` (`max_length=256`) | bound removed | **1 failed** |

Note on the rejected gate: breaking `listing.py:120` did **not** fail it (`1 passed`) — a
rejected lineage is `BLOCKED`, so `open_task_correlations` never scans the head and no
`listing.py` line carries that case. The test pins the terminal classification upstream
(`core/types.py:671`), which is where the exclusion actually lives; recorded rather than
papered over.

Chat (strengthened pins, all **1 failed** under their break): Textual `/tasks`
(`chat/app.py:1521`) and `/gates` (`:1543`) prefix restored; plain `/tasks`
(`chat/plain.py:891`) and `/gates` (`:910`) prefix restored. Break run before the
tightening showed the masked Textual gates assertion passing — fixed by asserting the
id-and-role shape (`f"{cid}  worker: …"`) rather than the bare id.

## 7. Long-run test

- **Source:** the ledger stays the truth — both listings are derived per call, nothing
  stored; the `basis` filter reads the same `MANDATE_GRANTED` event the mandate itself
  was minted from; no new event, schema column or snapshot.
- **Load:** `/gates` still projects every open head per call and `/tasks` does a second
  `read_correlation` per scanned row (now also carrying `granted_basis`) — O(open set),
  unchanged in shape; `requester` is bounded to 256 chars so the comparison stays cheap.
  No retry/loop was added. 100x open set → 100x projections, as before (a note, not a
  change: `limit` caps rows, not the scan).
- **Hostile input:** `limit` non-integer/0/501 → 422 (pinned); `phase`/`basis` unknown or
  member-name → 422 with the value list (pinned); `requester` 257 chars → 422 (pinned);
  a `summary`/`question` that is not a string still lists as its repr through `redact`
  (pre-existing N1, unchanged); a hand-written `basis` that is not one of the three
  values matches no filter and lists unfiltered (no crash — the filter compares strings).
  No `Authorization` → 401 on both (pinned); the token is never echoed (existing probe).
- **Operability:** additive and pure; nothing to migrate; the only persisted-state
  reader is unchanged. Observe: `/tasks?basis=` is a new query knob documented in
  `api-reference.md`; the 401 detail text changed ("this endpoint requires…").
- **Reversal:** revert the three commits; no state to undo. If only `listing.py`'s
  filter/clamp lines were reverted, the 15 listing rows above fail; if only the chat
  lines were reverted, the 4 chat rows fail; if the app.py route lines were reverted,
  the `_auth`/`max_length`/`basis` rows fail.

## 8. Edge cases and abuse scenarios

- `?requester=` (empty) still acts as a filter that matches nothing — pre-existing,
  undocumented, unchanged (the brief asked only for `max_length`); noted in §12.
- Two `MANDATE_GRANTED` events on one lineage: the last one wins for both filters (the
  existing semantics for `requester`, kept symmetric for `basis`).
- `?basis=EXPLICIT` (the member name) → 422, as `?phase=created` does — case-sensitive
  values, pinned.
- A terminal `phase` (`COMMITTED`, …) → `[]`, now documented.

## 9. Commands run and results

- `[RAN pytest tests/api/test_listing.py -p no:cacheprovider -> 8 passed]` (baseline)
  → `[RAN … tests/api/test_listing.py tests/api/test_auth.py … + TUI chat/plain/
  wiring/dashboard/runner_panels files -o addopts= -q -> 200 passed, 1 warning]`
  (the warning is the pre-existing third-party `StarletteDeprecationWarning`).
- `[RAN pytest tests/conventions -p no:cacheprovider -o addopts= -q -> 277 passed in
  522s]`. (With the repo's `addopts=-q` plus a second `-q` pytest prints no summary
  line — the count comes from the `-o addopts=` run.)
- `[RAN ruff check <7 touched .py> -> All checks passed]`; `[RAN mypy <4 src files> ->
  Success: no issues found in 4 source files]`; `[RAN scripts/status.py --check ->
  README.md block matches the generated block]`.
- Break runs: `[RAN mutate.py -> 17 of 18 rows 1 failed; the one 1 passed is the
  rejected-gate-under-listing.py-break row explained in §6; replaced by the
  types.py:671 rows, both 1 failed]`; `[RAN mutate_chat.py -> 4 of 4 1 failed]`.
- `grep -c 'noqa\|cast(\|type: ignore'` over `listing.py`, `app.py`, `test_listing.py`
  → counts printed in the gate run; no such directive was added (ruff's zero-findings
  gate is the proof).

## 10. Deviations, deferred dependencies

1. **Dashboard open-task table — DEFERRED with evidence** (brief item 4, "ONLY if ≤1
   file / ≤60 lines"). `_gather_rows` (`tui/runner.py:102-162`) builds `CorrelationRow`s
   with `modality`, `attempts`, `tokens_consumed`, `created_at`, `goal_preview`
   (`tui/snapshot.py:29-38`), and the table renders the first three
   (`tui/dashboard.py:149-155`); `TaskSummaryView` carries only id/phase/goal/requester.
   Routing through `list_open_tasks` would strip four columns or re-project every row;
   the 50-freshest-within-1000 scan window and its oldest-to-newest display order also
   differ from the listing's newest-first whole-open-set read. Not a ≤60-line
   no-information-loss change → not forced. Exact change required if wanted: a
   `TaskSummaryView`-superset row type or a second projection pass in `_gather_rows`,
   in `tui/runner.py` + `tui/snapshot.py` + `tui/dashboard.py` and their tests.
2. **`docs/modules/chat.md` instead of `console.md`.** INV-04 named `console.md` under
   an explicit `[ASSUMED]`; verified: the file exists but is the **Loop Console** module
   (`src/paa/tui/chat/console.py` — the registry/trust panel), with no slash-command
   content. Documenting `/tasks` `/gates` there would be a doc that lies; the chat
   surface's module doc is `docs/modules/chat.md`, which gained the section.
3. **Two TUI test files edited that the brief did not name** (`tests/tui/test_chat_app.py`,
   `tests/tui/test_plain.py`): the whole-id change would otherwise be unpinned (the
   old `str(cid)[:12] in note` assertion passes for a prefix too), which the standing
   orders ("tests are part of the work") and the brief's mission ("behaviours unpinned")
   both forbid. Flagged for the orchestrator: `ownership/W1.tsv` lists only
   `tests/api/test_listing.py`, `CHANGELOG.md`, `README.md` for this agent while the
   brief's WRITE-SET ("the files named above") is broader; the brief was followed.
4. **`api/app.py` edits are line-count neutral by design** (§3.1): the `#:` comment on
   `API_TOKEN_FILENAME` and the `/tasks` route comment were each collapsed to one line
   to pay for the import and the new parameter. Cosmetic, same meaning.
5. CHANGELOG: two bullets (Added + Security), as the brief's item 5 requires the
   Security note specifically.

## 11. Out-of-scope findings (files outside the write-set)

1. `docs/interfaces/api-reference.md:25` cites `api/app.py:151` as the `/health`
   handler and `:27` cites `:176` as its response; those lines are now the auth
   docstring and a comment (pre-existing rot, not one of "the five"). `:47`/`:85`/`:233`
   `:259`/`:226` may be similarly stale — not read individually. `:151` is at least
   non-blank, so the lock passes; a human should re-point it.
2. `docs/operations/configuration-and-environment.md:248`: "Explicit bearer token for the
   **mutating** endpoints" — false since #291; same stale claim I corrected in `app.py`.
3. `tests/api/test_auth.py:66` docstring: "Read-only routes do not carry the dependency"
   — true only of `/health`; also its `test_private_read_routes_refuse_missing_or_wrong_token`
   parametrize list omits `/tasks` and `/gates` (now pinned in `test_listing.py`).
4. `ownership/W1.tsv` vs brief write-set discrepancy (§10.3) — orchestrator's call.
5. README Build-status `api 81, daemon 19` were stale before this PR (measured 126/8).

## 12. Known limitations, rollback

- M8 is an **operator decision**, recorded not resolved: `/health` (no token,
  loopback-bound) returns `autonomy_state.awaiting[*].question` (redacted gate text, up
  to 50 rows). Keep-and-document (the CHANGELOG Security bullet does the documenting) or
  return ids/counts only — the brief said do not change `/health`.
- `?requester=` empty-string semantics undocumented; non-string question → repr (N1);
  `/gates` projects the whole open set per call (O(open set)); no pagination beyond
  `limit` 500.
- Rollback: revert `0328a1cc`, `cc7a590e`, `bf432a3c` in reverse order; nothing persisted.
- The chat preview is now 40 cells (was 60): a product judgement, reversible in one token.

## 13. Least-confident areas for the reviewer

1. The 40-cell chat preview (a judgement about operator terminals; 60 would wrap).
2. `docs/modules/chat.md` vs the brief's "the docs module INV-04 names".
3. Whether the two `tests/tui` edits are read as in-scope (the brief's mission
   requires a pin; the brief's write-set did not name the files).
4. `basis` as an enum query parameter (my reading of "symmetric with `requester`, same
   validation" + "unknown phase/basis → 422"): `requester` got `max_length`, `basis`
   got enum validation — different mechanisms, same "refuse hostile input at the edge".
5. The Build-status row now says `api 131, daemon 8` — measured, but the split
   convention (api = tests/api minus test_daemon.py) is mine.

## 14. Commits (on `fix/307-listing-surface`, base `main @ 69f76506`)

- `0328a1cc` test(api): pin the listing surface's behaviours and add the basis filter
- `cc7a590e` fix(tui): chat /tasks and /gates print the whole correlation id
- `bf432a3c` docs(api): document the listings and re-point five rotted citations
