<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-307 | role: IMPR | task: W1-IMPR-307 | issue: #307
status: DONE (ORCH follow-up answered: the 21 blank-line citations re-pointed by reading, full conventions suite run to completion -> 277 passed, §10)
code_commits: 4762f551, 32bb588c, 29e25a18, c716f673, b7d43cad (branch fix/307-listing-surface, base bf432a3c, clean tree) | files_changed: 14 (src/paa/api/{app,listing,schemas}.py, src/paa/tui/chat/{app,plain}.py, tests/api/test_listing.py, tests/tui/{test_plain,test_chat_app}.py, README.md, CHANGELOG.md, docs/interfaces/api-reference.md, docs/modules/chat.md, docs/Audit/{FINDINGS_REGISTER,agent-17-cli-api-acp,agent-18-chat-tui,agent-20-performance}.md)
tests: added 11 (tests/api/test_listing.py 21 -> 32 incl. 1 parametrized x2), added 4 in tests/tui (3 plain, 1 Rich), changed 5 existing pins strengthened; scoped run: pytest tests/api/test_listing.py tests/tui/test_plain.py tests/tui/test_chat_app.py -> 181 passed; + tests/api/test_auth.py + test_mandate_api.py -> 223 passed; FULL pytest tests/conventions -q -p no:cacheprovider -> 277 passed, exit 0 (§10); ruff 0 / mypy 0 on the 5 src files + 3 test files; scripts/status.py --check -> block matches (11,765 tests)
findings: BLOCKER 0 | MAJOR 4 (all FIXED) | MINOR 9 (8 FIXED, 1 FIXED-by-wording) | NIT 12 (9 FIXED, 3 DEFERRED)
verdict: n/a (improver)
ownership_violations: none (write-set = the #307 files + schemas.py + the four docs/Audit files the ORCH follow-up added for the citation repair; no source touched after 4762f551)
deferred_dependencies: none blocking — one FINDING: the shared row shaper's proper home is src/paa/tui/chat/render.py (outside the write-set), it lives at plain.py EOF for now
out_of_scope_findings: 6 (§7)
least_confident_about: the Textual stream drops its #msg-stream node when a hostile lineage exists before the screen mounts (worked around in the test by landing the lineage after setup; cause not diagnosed — §7.6)
confidence: high on the API half (every pin run on pre-fix source), medium on the Textual pin (passes 3x; the setup-order sensitivity is unexplained)
<!-- ORCH-DIGEST:END -->

# W1-IMPR-307 — improver report: resolve the #307 review findings and strengthen the tests

Tags: `[VERIFIED path:line]` read in this worktree; `[RAN cmd -> result]` executed with the worktree's `.venv`.
Worktree `/home/z/projects/PAA/wt/fix-307-listing-surface`, branch `fix/307-listing-surface`, base `bf432a3c`.

## 1. Inputs read

W1-IMPR-307 brief; W1-COMMON; templates/STANDING-ORDERS.md; W1-REV-307 and W1-TREV-307 in full;
W1-IMPL-307; AGENTS.md (573 lines). Scratch under `/tmp/impr-307/` only.

## 2. Disposition table

### Code review (W1-REV-307)
| # | Sev | Finding | Disposition | Where |
|---|---|---|---|---|
| R-307-001 | MINOR | `policy_version` described as an object | FIXED — docstring and api-reference now say sha256 hex string; the scalar set is named | `listing.py` docstring, `api-reference.md:113-118` |
| R-307-002 | MINOR | `/health` block stale, duplicated citations | FIXED by reading the lines: `app.py:169` (the `@app.get("/health")`), `app.py:175` (`open_task_correlations(runtime.ledger, limit=None)`), and `schemas.py:196` (`class HealthResponse` — 195 in c716f673, corrected in b7d43cad, §10) | `api-reference.md:25-26, :40` |
| R-307-003 | MINOR | `/tasks` limit cap unpinned (G21) | FIXED — `test_the_tasks_limit_returns_exactly_limit_newest_rows` + matched-not-scanned twin | `test_listing.py` |
| R-307-004 | MINOR | `requester` bound asymmetric with the submission edge | FIXED — `MandateRequestBody.id` `max_length=256` (NOT line-neutral: my docstring edit added one line, 382 -> 383 — the claim in the 4762f551 message was wrong; per ORCH no source was touched afterwards and the 13 `schemas.py` citations in api-reference.md were re-pointed, §10); compat checked: no test or client sends an id over 256 (`[RAN grep]`); pinned by `test_a_filed_requester_id_is_always_selectable` | `schemas.py:53` |
| R-307-005 | NIT | "Only /health stays open" | FIXED, line-neutral in app.py: "Only /health and FastAPI's own OpenAPI pages stay open" | `app.py:16-19`, `:149-151` |
| R-307-006 | NIT | CHANGELOG redaction over-broad | FIXED both ways: the listing now redacts requester and role (so the claim is true), and the bullet names the fields exactly | `listing.py`, `CHANGELOG.md` |
| R-307-007 | NIT | `_mandated` hand-rolls the grant payload | DEFERRED (not ≤5 lines to convert the shared helper; the NEW two-grant and conjunction pins write grants through the real `Mandate.granted_payload()` emitter instead, which is where drift would bite) | — |
| R-307-008 | NIT | Build-status row half-measured | FIXED — all three parts measured with one method (sum = collected for the three dirs): `598 (api 143, daemon 47, cli 409)`; api = tests/api minus `test_daemon.py` (8), daemon = `tests/daemon` 39 + those 8 | `README.md:316` |
| R-307-009 | NIT | `?requester=` empty undocumented | FIXED — documented and pinned (`200 []`) | `api-reference.md`, `test_an_empty_ledger_answers_an_empty_list_not_404` |
| R-307-010 | NIT | "last grant" unpinned | FIXED — and the contract changed: see §3.1 | `listing.py`, `test_two_grants_the_listing_reads_the_grant_in_force` |

### Test review (W1-TREV-307)
| # | Sev | Finding | Disposition |
|---|---|---|---|
| T001 | MAJOR | limit cap unpinned | FIXED (P1-1, P1-2) |
| T002 | MAJOR | last-grant unpinned; runtime reads FIRST | FIXED — listing aligned to the FIRST grant (the one in force), docstring states the contract, two-grants test parametrized same/mixed requester, both grants asserted to have landed (distinct discriminators — the store's idempotency key) |
| T003 | MAJOR | last attestation unpinned | FIXED (P1-4, bracket age) |
| T004 | MINOR | gates sort half-pinned | FIXED — `test_gates_are_ordered_by_the_question_time_not_the_head_time`: key `asked_at` ascending; ties keep head order (`updated_at`, then `correlation_id`) pinned with controlled uuids |
| T005 | MAJOR | chat rows: forged row, raw ESC, width | FIXED — `listing_row` (both surfaces): every control char → space (C0, DEL, C1 incl. ESC/CR/LF/tab, U+2028/U+2029 — the set Rich and Textual break lines on), fields cut to 32 cells, plain rows cut to `console.width`; pinned on both surfaces (plain: CRLF/LF/ESC/`\x1b[2J`/U+2028 → 6 physical lines, no ESC; 122/368-cell rows → ≤120 one line each; Rich: one line per row, requester and age shown) |
| T006 | MINOR | Rich age/requester unpinned | FIXED (P2-2; the redundant assertion removed) |
| T007 | MINOR | token exactness; timing untestable | FIXED exactness (P2-3) — and the 401 now carries `WWW-Authenticate: Bearer`, pinned; timing stays untested by design |
| T008 | MINOR | past-age pin wall-clock `abs=1.0` | FIXED — bracket form `(before - asked) <= age <= (after - asked)`; `asked_at == asked` exactly |
| T009 | MINOR | requester unredacted vs docstring | FIXED by redacting requester (and role) in the listing; filter still compares the stored value (pinned) |
| T010 | NIT | 401 without `WWW-Authenticate` | FIXED (one kwarg in place, line-neutral in app.py) |
| T011 | NIT | one redaction pattern | FIXED — `test_requester_and_role_are_redacted_like_goal_and_question` exercises `sk-…`, `Bearer …` and the key-named pattern |
| T012 | INFO | rejected gate pins TERMINAL_EVENTS | no action (correct as is) |
| T013 | NIT | three-filter conjunction | FIXED (P2-5, two-field distractors) |
| T014 | NIT | `_mandated` partial payload; discriminator note | DEFERRED for `_mandated` (see R-307-007); the new `_lineage` helper documents the discriminator rule and uses the real emitter |
| T015 | NIT | basis oversized spellings | FIXED (`EXPLICIT`, padded, 257 chars → 422) |
| T016 | NIT | redundant Rich gates assertion | FIXED (replaced by the age pin) |
| P3-1/2/6/7/8 | NIT | unicode/exact/empty requester, basis spellings, empty ledger vs 404, wide-char cut | FIXED (folded into existing + two new tests) |

## 3. Decisions with evidence

### 3.1 The grant the listing reflects: FIRST (the grant in force) — runtime NOT changed
`[VERIFIED runtime.py:1396-1410]` `_recorded_mandate_pipelines` returns at the first
`MANDATE_GRANTED` ("the grant is the lineage's head event"); `[VERIFIED orchestrator.py:1733-1738]`
`_dispatch_mandate_seed` breaks at the first; `[VERIFIED mandate.py:675-695]` `head_mandate_summary`
reads the first ("for `paa ledger`"). `[VERIFIED orchestrator.py:493-511]` the grant is written as the
head event before `TASK_REQUESTED`, `discriminator="mandate"`. No writer re-grants on a task lineage
(`[RAN grep MANDATE_GRANTED]` writers: orchestrator submit, `cli/coder.py`, `thread/engine.py`, all
once per lineage). So the runtime's rule is the documented design and is not wrong; the listing's
"last" was the outlier (a loop without `break`). The listing now reads the first. Escalation not
needed. `[RAN scratch]` two grants with distinct discriminators both land; with the default
discriminator the second is silently the incumbent (`[VERIFIED events.py:244-251]`).

### 3.2 Where the shared row shaper lives — FINDING, not a band-aid
Both renderers needed one flatten+bound function. The proper home is
`src/paa/tui/chat/render.py` ("Text shaping shared by both chat surfaces"), outside the
write-set; `render.py` also carries line anchors. It lives at `plain.py` EOF (the
append-at-EOF idiom; `chat.md:65`'s anchor moved 873 → 874 and was re-pointed). `chat/app.py`
imports it (+1 import line) and stays line-neutral overall (2218 lines; everything after the
renderers unchanged, so `console.md`'s `2163-2171` anchor holds). Moving it to `render.py` is a
one-line change for whoever owns that file.

### 3.3 Textual rows are bounded, not width-clamped
The stream wraps every system line at its own `size.width - 2 - LABEL_WIDTH(11)` — private widget
arithmetic that would be fragile to replicate, and a pre-layout widget reports width 0. So the
Textual surface flattens and bounds the fields (row ≤ 134 cells) and lets the widget wrap; the
plain surface clamps each row to `console.width` (one physical line, no forged column-0 line).

### 3.4 Preview 40 → 32 cells
With the longest role (`context_builder_planner:`, 23) a 40-cell question made the gate row 122
cells (> 120); at 32 it is 114 `[RAN test]`. The implementer's 40 was a judgement; 32 is the
TREV's number and is pinned on both surfaces.

## 4. Per-file changes
- `src/paa/api/listing.py` — first-grant read (`break`), docstring contract; `requester` and `role`
  through `redact`; `list_open_gates` docstring states the sort key and tie-break; `open_gate_view`
  docstring states the last-attestation rule. Lines free (no `listing.py:NN` citations exist).
- `src/paa/api/app.py` — line-neutral (897): auth wording exact at `:16-19` and `:149-151`;
  `status_code=401, headers={"WWW-Authenticate": "Bearer"}` at `:157`. `[RAN diff]` lines ≥77
  identical except those four.
- `src/paa/api/schemas.py` — `id: str = Field(min_length=1, max_length=256)` in place; docstring
  says why — in ONE line more than before (382 -> 383; I intended and claimed line-neutral and was
  wrong: every line below 43 moved by one, which is what blanked the 13 `schemas.py` citations in
  api-reference.md). Repaired in docs only (§10), no source touched after 4762f551.
- `src/paa/tui/chat/plain.py` — `from rich.cells import cell_len`; both renderers call
  `listing_row(..., indent="  ", width=self._console.width)`; EOF: `LISTING_TEXT_WIDTH = 32`,
  `_FLATTEN` translate table, `_one_line`, `listing_row`, `__all__ += [...]`.
- `src/paa/tui/chat/app.py` — `from paa.tui.chat.plain import listing_row`; both renderers build
  rows through it; docstrings say what a row guarantees. 2218 lines (unchanged).
- `tests/api/test_listing.py` — `_lineage` helper (real emitter, stamped, distinct discriminators);
  new: limit x2, two-grants (x2), last attestation, gates order, redaction (requester/role), three
  filters, token exactness + header, filed id bound, empty ledger; changed: past-age bracket,
  limit bounds (−1, 1.5), unicode requester, basis spellings + no-mandate exclusion, over-long docstring.
- `tests/tui/test_plain.py` — one-line/no-control-bytes; width (122/368 → one line ≤120, CJK
  cut on a cell boundary); the shaper's contract; gates pin at the 32-cell cut.
- `tests/tui/test_chat_app.py` — Rich: one flattened line per row, preview cut, bounded requester,
  waiting age; gates pin at the 32-cell cut.
- `README.md` — STATUS block regenerated in the test commit (11,765); Build-status row measured.
- `CHANGELOG.md` — Security bullet exact (fields named; 401 challenge).
- `docs/interfaces/api-reference.md`, `docs/modules/chat.md` — as in the table.

## 5. Fail-before (every added test run on pre-improver source `bf432a3c`, scratch copy, `PYTHONPATH`)
`[RAN] tests/api/test_listing.py` → 5 failed, 27 passed: the two-grants pins (listing read the
LAST grant), requester/role redaction, `WWW-Authenticate` header, the id bound (257 was 201).
The pins that already pass on `bf432a3c` pin pre-existing behaviour whose recorded breaks are the
reviewers' surviving mutants (A1/A2/A3 cap, A11b sort, A15c last attestation, A19e token case,
A21 conjunction). `[RAN] tests/tui` → collection ImportError (`LISTING_TEXT_WIDTH` absent): the
shaper did not exist; the pre-fix forged-row and ESC breaks are TREV's measured facts (§R-307-T005).
`[RAN current] pytest tests/api/test_listing.py tests/tui/test_plain.py tests/tui/test_chat_app.py
-> 181 passed`; `+ test_auth.py + test_mandate_api.py -> 223 passed`.

## 6. Commands and results
`[RAN ruff check` on 5 src + 3 test files -> `All checks passed!`] `[RAN mypy` on the 5 src files
-> `Success: no issues found`] `[RAN scripts/status.py --check -> README.md block matches the
generated block]` `[RAN .venv/bin/python -m pytest tests/conventions -q -p no:cacheprovider -> 277 passed, exit 0 at b7d43cad]` (an earlier background attempt on c716f673 never completed and is not evidence; the orchestrator's run there FAILED — 21 blank-line citations, §10). `[RAN diff]
of app.py ≥77 vs HEAD~4: only the four edited lines differ`. mypy on `src/paa/api/app.py` was not
re-run separately after the docstring reflow (string-only edits; ruff clean).

## 7. Out-of-scope findings
1. `src/paa/tui/chat/render.py` — proper home for `listing_row`/`_one_line` (COMMS FINDING).
2. `docs/modules/console.md:9, :53` cite `chat/app.py:263-269`, `:281`, `:565` — already rotted on
   main (they point at the `/tasks` slash row; the Ctrl+B binding is at `:532`, `console_service`
   at `:658`); untouched, now +0 lines (net-neutral), so no worse.
3. `docs/operations/configuration-and-environment.md:248` "token for the mutating endpoints" — stale (O5).
4. `tests/api/test_auth.py:66-80` docstring/parametrisation omit `/tasks`, `/gates` (O6) — NEED for its owner.
5. `api-reference.md` other pre-existing rotted `app.py` citations (`:60`, `:111`, `:259`, `:282`,
   `:443`, `:701`) — a sweep. (The 13 `schemas.py` citations in the same file were rotted too — 10 of
   them pointed at a neighbouring model — and are now corrected in b7d43cad, §10.)
6. In `test_chat_app.py` the hostile lineage breaks the Textual screen mount when it exists
   BEFORE `run_test()` (`#msg-stream` never appears, no exception recorded; `[UNKNOWN]` cause).
   Worked around by landing the lineage after setup — which is the realistic order, but the
   sensitivity deserves its own look (possibly the header/status rendering of the latest lineage).
7. `list_open_tasks` has no terminal guard after `project` (REV O9) and is O(open set) per call (Load).
8. Non-CC line/paragraph separators beyond U+2028/2029 and C1 NEL are not treated as breaks by Rich/Textual as far as probed; nothing else is flattened.

## 8. Long-run test
Source: derived reads only; no event/schema change; the grant contract now matches three enforcing readers.
Load: `/tasks` still projects every open head under a filter (unchanged shape; `limit` caps rows, not the scan — pinned "matched, not scanned"). 100x open set → 100x reads, as before.
Hostile: control characters in every listing field are flattened on both chat surfaces; requesters over 256 are 422 at both edges; unknown enum values 422; `limit` outside 1..500 rejected (never clamped); token exact-match.
Operability: additive; rollback = revert the four commits; nothing persisted; visible changes: first-grant semantics (identical for every lineage a real writer produces), redacted requester/role on foreign rows, `WWW-Authenticate` on 401, chat preview 32 cells, plain rows cut at console width, `mandate.id` > 256 now 422.
Reversal: revert `4762f551` → 5 API pins + the Rich/plain one-line and width pins fail; revert only the `break` → both two-grants pins fail; drop `redact(requester)` → the redaction pin fails; drop `headers=` → the header pin fails; drop `max_length` → the filed-id pin fails; drop the flatten → `test_plain_rows_are_one_line…` (3 forged lines) and the Rich one-line pin fail; drop the width cut → the two width pins fail.

## 9. Residual risks for the delta reviewer
- The Textual pin depends on setup order (§7.6) — passes 3x locally; if it flakes, look there first.
- The Build-status row is hand-maintained and will drift with other W1 PRs (api/cli counts).
- `console.md`'s three pre-rotted `chat/app.py` anchors are left as found (outside the write-set).
- The Audit citations now name where the code lives today; they were already rotted before this PR
  (e.g. `action_quit` was cited at `:1310-1313` while it lives at `:2215-2218`), so the repair fixed
  more than the PR's own shift. The lock still only sees blank lines — the remaining rot is §7.5's sweep.

## 10. Conventions repair (ORCH follow-up, blocking for publish)

`[RAN pytest tests/conventions/test_docs_references.py::test_every_referenced_line_is_not_blank at
c716f673]` → **21** citations on a blank line, not five; every one re-pointed by reading the target
(`[RAN after] 11 passed`, then `[RAN full suite] 277 passed`). No source changed (commit `b7d43cad`,
five docs files, 21 lines). Two distinct causes:

(a) The PR's own one-line shifts — `chat/app.py` (+1 import at `:87`, paid back only at the renderers
~`:1520`) and `chat/plain.py` (+1 import at `:44`) — moved every line between by one. The Audit docs
cite code far below those points; most had ALSO drifted earlier. Each now names where the cited code
is (read, not re-numbered):

| Document:line | Old citation | What it names | New citation (read at the line) |
|---|---|---|---|
| docs/Audit/FINDINGS_REGISTER.md:291 | `src/paa/tui/chat/app.py:758-762` | `except Exception` → `chat.stream.mark_cancelled()` | `:1152-1157` |
| docs/Audit/FINDINGS_REGISTER.md:294 | `src/paa/tui/chat/app.py:539-585` | `_scan_session_turns` | `:903-949` |
| docs/Audit/FINDINGS_REGISTER.md:296 | `src/paa/tui/chat/app.py:791-817` | `_stream_buf` sink and flush | `:1241-1264` |
| docs/Audit/agent-17-cli-api-acp.md:261 | `docs/interfaces/api-reference.md:169-181` | "Authentication: None … absent by design (single-user, loopback)" | `:261-275` (heading `:261`, "None. The API is single-user" `:263`, "absent by design (single-user, loopback)" `:275`) |
| docs/Audit/agent-18-chat-tui.md:55 | `plain.py:278` (bare name) | the `--plain` Ctrl+C path | `src/paa/tui/chat/plain.py:498-510` (qualified; `except KeyboardInterrupt:` `:498` … `return` `:510`) |
| docs/Audit/agent-18-chat-tui.md:115 | `src/paa/tui/chat/plain.py:458-476` | one sanitizer retained for the streamed turn | `:622-662` (`sanitizer = TerminalSanitizer()` `:622`, `sanitizer.finish()` `:662`) |
| docs/Audit/agent-18-chat-tui.md:255 | `src/paa/tui/chat/app.py:1310-1313` | `action_quit` awaits `_stop_turn()` then `self.exit()` | `:2215-2218` |
| docs/Audit/agent-20-performance.md:158 | `src/paa/tui/chat/app.py:137-140` | `_RESUME_WINDOW = 500` | `:141` |

(b) My own off-by-one in `src/paa/api/schemas.py`: the `MandateRequestBody` docstring edit in
4762f551 replaced a one-line sentence with two (382 → 383 lines) while its message and my §4 called it
line-neutral. That blanked the 13 `schemas.py` citations in `docs/interfaces/api-reference.md`. Per
the ORCH's "do not change any source" they were re-pointed in the doc — to each named model's `class`
line, read at the line: `HealthResponse` `:196` (`api-reference.md:26`, `:236`), `TaskRequestBody`
`:62` (`:46`, `:227`), `TaskSummaryView` `:112` (`:121`), `OpenGateView` `:119` (`:122`),
`LedgerEventView` `:185` (`:174`, `:235`), `SignalRequest` `:135` (`:191`, `:231`), `SignalResponse`
`:144` (`:195`, `:232`), `TaskStatusResponse` `:90` (`:219`). Three of those (`:26`, `:121`, `:122`)
were correct before my +1; the other ten were pre-existing rot (REV O7) that the blank-line check
had happened not to catch, now corrected.

Correction to my earlier text: the c716f673 commit message and the first version of this report
claimed `schemas.py` line neutrality and a "/health block cites `schemas.py:195`". Both were wrong
by one; the report and the doc now say 196. `console.md`'s `chat/app.py:263-269/281/565` anchors
(§7.2) were already wrong on main and are not cited as fixed.

Commands at head `b7d43cad`: `[RAN pytest tests/conventions -q -p no:cacheprovider -> 277 passed,
exit 0]`; `[RAN scripts/status.py --check -> README.md block matches the generated block]`;
`[RAN git status --short -> empty]`.
