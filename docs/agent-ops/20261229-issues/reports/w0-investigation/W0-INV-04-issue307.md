# W0-INV-04 — Investigation: is #307 (open-work listing surface) fully implemented on `main`?

<!-- ORCH-DIGEST:START -->
agent: W0-INV-04 | role: INV | task: verify #307 criterion by criterion on main | issue: #307
status: PARTIAL
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w0-investigation/W0-INV-04-issue307.md)
tests: added 0, changed 0; scoped run: tests/api/test_listing.py -> 8 passed; tests/tui/test_runner_panels.py -> 3 passed; 8 listing-specific TUI tests -> 8 passed; tests/tui/test_wiring.py -k open_ -> 2 passed
findings: BLOCKER 0 | MAJOR 0 | MINOR 8 | NIT 1   (investigator)
verdict: n/a (investigator) — core behaviour is DONE on main; what remains is regression coverage, docs/CHANGELOG and two wiring inconsistencies, so a close-#307 PR is legitimate
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 3
least_confident_about: whether "mandate filters" in the issue means more than the `requester` filter (an owner's reading, not a code fact)
confidence: high (every criterion read in source and exercised by scoped tests plus a throwaway-home probe; full gate and `gh` not run by rule)
<!-- ORCH-DIGEST:END -->

Tags: `[VERIFIED path:line]` (read in source), `[RAN cmd -> result]`, `[ASSUMED]`, `[UNKNOWN]`.
Repo root for every relative path: `/home/z/projects/PAA/Personal_AI_Automations_OS` (`main`).

## 0. Environment pins

- `[RAN git rev-parse --abbrev-ref HEAD -> main]`, `[RAN git rev-parse HEAD ->
  8eeaf8978aba16b82bf1e946db237e22d61aaf46]` (matches the brief's `main @ 8eeaf897`).
- `[RAN git status --short -> empty]` — the main clone was clean and is unchanged by this agent.
- Interpreter for every run: `/home/z/projects/PAA/Personal_AI_Automations_OS/.venv/bin/python`
  (3.12.16, fastapi 0.168.3, pytest 9.2.0) `[RAN python --version / import check]`.
- `pyproject.toml:130` `addopts = "-q --strict-markers --strict-config"` `[VERIFIED pyproject.toml:130]`.
  The brief's command adds a second `-q`, which pytest treats as `-qq` and prints dots with **no
  summary line** `[RAN tests/api/test_listing.py -q -p no:cacheprovider -> "........ [100%]" and no
  "passed" line]`. Counts below therefore come from a second run of the same file with a single `-q`.
  Nothing else differs between the two runs.

## 1. Question and scope

Question: is issue #307 ("No listing surface for open work: the API has no GET /tasks or GET /gates,
and gate_history has no caller") fully implemented on `main`; if yes, what minimal PR legitimately
closes it; if no, what remains.

Scope: the brief's items (a)–(h). Missing inputs: none. The issue was written "in review of the
agent hierarchy at commit dfd358f8" `[VERIFIED issues/307.md:9]`; that commit was not checked out
(read-only rule), so staleness is judged against `main @ 8eeaf897` only.

## 2. Summary

1. `GET /tasks` and `GET /gates` exist, require the bearer token, and are served by one shared
   read model (`src/paa/api/listing.py`) — `[VERIFIED app.py:264-278]`, `[VERIFIED listing.py:22-109]`.
2. `gate_history()` has three callers inside the orchestrator plus the TUI and pipeline host — the
   issue's "no caller" claim is stale (e).
3. The chat assistant has `/tasks` and `/gates` on both front-ends, calling the same models, tested
   (d). The dashboard shows gate rows (id, role, question, age) but through its own scan path, and
   its open-task table is **not** fed from `listing.py` (c).
4. "Mandate filter" is satisfied only in the narrow sense: `requester` filters on
   `requester_asserted.id`; `basis`, `policy_version`, `scope`, `kind`, `identity_assurance` are
   not filterable (a).
5. No test pins the two behaviours an operator relies on most: a **cleared/rejected gate drops out**
   and a **future-dated gate clamps to age 0**. Both hold (probe), but only the `>= 0` lower bound
   is asserted.
6. `CHANGELOG.md` has no #307 entry; the API reference documents the routes but five of its
   `path:line` citations have rotted (h).
7. Risky: gate **question text** now reaches the unauthenticated `/health` route through the autonomy
   panel rows (redacted, loopback-bound, but a decision nobody recorded).
8. Unknown: whether the GitHub issue is still open (`gh` forbidden); whether `tests/api/test_auth.py`
   pins the absent-header case (not read).

## 3. Per criterion

### History (the brief names three commits; twelve carry the tag)

`[RAN git log --grep=307]` plus `[RAN git merge-base --is-ancestor <sha> HEAD]` for each — **all are
ancestors of main HEAD**:

| sha | subject |
|---|---|
| 3d7d7463 | feat(api): add GET /tasks and GET /gates listings (#307) |
| 4fe5b102 | docs: document the listing routes, refresh citations and status (#307) |
| ffe16526 | test(api): cover the listing routes; import LedgerStore directly (#307) |
| 56900579 | docs: refresh status block (#307) |
| 4d1f09b5 | fix(api): read the gate question from the attestation event itself (#307) |
| e8dc027d | feat(tui): wire the open-task/gate listings into the dashboard and chat (#307) |
| d8fdc566 | docs(api): document the listing routes' handler, response and schemas (#307) |
| 0b89933f, 466aac3b, db37ba4d | docs re-pins / slash-set reconciliation (#307) |
| b7b83db8, 382d206e | merges of origin/main into feat/307-task-gate-listing |

`[RAN git show 3d7d7463 --stat]` 3 files, +120/−1; `[RAN git show ffe16526 --stat]` 3 files, +66/−5;
`[RAN git show 4d1f09b5 --stat]` 2 files, +177/−17; `[RAN git show e8dc027d --stat]` 10 files,
+508/−26. Only 3d7d7463 and e8dc027d were read as diffs in full; 4d1f09b5 through its message and
the resulting source.

### Issue paragraph 1 (the "Where" claims) — all STALE / resolved on main

- "There is no route that lists tasks or open gates" → **RESOLVED**. `[VERIFIED app.py:264]`
  `@app.get("/tasks", response_model=list[TaskSummaryView], dependencies=_auth)`,
  `[VERIFIED app.py:274]` `@app.get("/gates", response_model=list[OpenGateView], ...)`.
- "The orchestrator's gate_history() … has no caller anywhere in src/paa" → **STALE** (see (e)).
- "The TUI dashboard shows only a count, 'awaiting gates: N'" → **PARTIALLY STALE**: the count line
  remains `[VERIFIED dashboard.py:310]`, and each waiting gate is now a row with id, role, question
  and age `[VERIFIED dashboard.py:311-313, 378-399]` — but see (c) for how it is fed.

### Issue "Impact": "no central place to see which questions are waiting for a human, or what the open tasks are. A user has to know a correlation id before they can act on it."

**DONE** for "see": the HTTP listings, the chat commands and the dashboard panel all show the
question and the open set without a prior id. **PARTIAL** for "act on it": the chat prints a
12-character id prefix `[VERIFIED chat/app.py:1521, 1542; chat/plain.py:893, 910]` while every gate
door parses a full UUID — `[VERIFIED runner.py:950-954]` `uuid.UUID(value)` — and no prefix resolver
exists in `src/paa/tui` `[RAN grep -E 'def _resolve|prefix|startswith\(' runner.py -> only prose
matches]`. The dashboard prints the whole id since #315 `[VERIFIED dashboard.py:381-382]`, so the
two operator surfaces disagree on what an operator can copy.

### (a) `GET /tasks` "with phase and mandate filters" — **PARTIAL (narrow)**

- Route signature: `phase: TaskPhase | None = None, requester: str | None = None, limit: int =
  Query(default=100, ge=1, le=500)` `[VERIFIED app.py:265-269]`.
- Phase filter: `state.phase is not phase` per projected lineage `[VERIFIED listing.py:36-37]`.
  Unknown → 422 `[VERIFIED tests/api/test_listing.py:192-193]`, `[RAN probe phase=nope -> 422 "Input
  should be 'CREATED', 'QUEUED', …"]`. Matching is case-sensitive: `phase=queued` → 422 `[RAN probe]`.
- "Mandate filter" == `requester`? It matches exactly one mandate attribute:
  `(event.payload.get("requester_asserted") or {}).get("id")` over the lineage's `MANDATE_GRANTED`
  event `[VERIFIED listing.py:38-43]`. The full `MANDATE_GRANTED` payload is `v, session_id,
  requester_asserted{kind,id}, identity_assurance, basis, policy_version (sha), policy_label, scope`
  `[VERIFIED ledger/mandate.py:517-529]`. **Not filterable:** `basis`, `policy_version`/`policy_label`,
  `scope`, `requester_asserted.kind`, `identity_assurance`. `[ASSUMED]` the issue's plural "mandate
  filters" was written before the payload was enumerated; whether one attribute satisfies it is the
  owner's reading. The docs present `requester` as *the* mandate filter `[VERIFIED
  docs/interfaces/api-reference.md:111-112]`.
- The filter is applied **after** projection and a second full `read_correlation` of every scanned
  lineage, because `asserted` is also the output field `[VERIFIED listing.py:35-43]`; there is no
  early break on non-matching rows, and `open_task_correlations(..., limit=None)` pages every open
  head `[VERIFIED listing.py:34]`. Cost is bounded by `limit` matches, not by the open set.
- Order: newest-updated-first via `open_task_correlations(..., newest_first=True)`
  `[VERIFIED listing.py:34]`, pinned `[VERIFIED tests/api/test_listing.py:156-163]`.
- Pagination: none — `limit` only, no cursor/offset; rows beyond 500 are unreachable through the
  route (a filter narrows the set, but `requester` is the only second axis).
- Terminal-phase values (`phase=COMMITTED` etc.) are accepted by validation and always return `[]`,
  since only non-terminal heads are scanned `[VERIFIED replay.py:72-74; recovery.py:2162-2170]`.
  Harmless; undocumented.

### (b) `GET /gates` "lists open human gates with their correlation id, role, question and age" — **DONE**

Every field of `OpenGateView` `[VERIFIED schemas.py:118-123]` against the issue's list:

| issue asks | field | source | evidence |
|---|---|---|---|
| correlation id | `correlation_id: str` | `str(correlation_id)` | `[VERIFIED listing.py:89]` |
| role | `role: str` | `last.agent_role or ""` | `[VERIFIED listing.py:90]`; an event with no role lists `""` `[RAN probe]` |
| question | `question: str` | `redact(str(payload.get("question") or payload.get("reason") or ""))` | `[VERIFIED listing.py:91]` |
| age | `age_seconds: float` (+ `asked_at: datetime`) | `max(0.0, (now - last.recorded_at).total_seconds())` | `[VERIFIED listing.py:92-93]` |

- Age clock: wall clock `datetime.now(UTC)`, taken **once** per listing call so rows are comparable
  `[VERIFIED listing.py:100, 77-78]`. `recorded_at` is forced tz-aware at creation
  `[VERIFIED ledger/events.py:230-236]`, serialised in UTC `[VERIFIED events.py:239-240]`, and read
  back aware `[VERIFIED storage/relational/database.py:60-76, store.py:666]` — so the subtraction can
  never mix naive and aware. JSON form: `2026-12-29T08:10:50.574877Z` `[RAN probe]`.
- Negative-age guard: `max(0.0, …)`; a gate stamped +1h in the future lists `age_seconds == 0.0`
  with the future `asked_at` intact `[RAN probe "future gate age_seconds: 0.0"]`.
- Which events count as "open": a lineage counts when its **projection phase** is
  `TaskPhase.AWAITING_HUMAN` `[VERIFIED listing.py:103]` **and** it holds ≥1
  `AWAITING_HUMAN_ATTESTATION` event, the **last** one supplying the row `[VERIFIED listing.py:79-86]`.
  There is no per-question "answered" check inside `open_gate_view`; exclusion of a resolved gate
  rests entirely on the phase check.
- Resolved gate excluded — **verified by probe, pinned by no test**:
  `[RAN probe: TASK_REQUESTED → AWAITING_HUMAN_ATTESTATION → HUMAN_GATE_CLEARED → listed under
  /tasks with phase PLANNING; "cleared-listed: False"]`; rejected (`HUMAN_GATE_REJECTED`, terminal
  BLOCKED) → `"rejected-listed: False"`.
- Audit-only lineages: `AWAITING_HUMAN_ATTESTATION` is in none of the six audit vocabularies
  `[RAN python -c print vocabularies]`, so a parked lineage is never classified audit-only and
  `/gates` and the dashboard select the same lineages. `[RAN probe]` a `MANDATE_GRANTED`-then-gate
  lineage lists in both.
- Order longest-waiting first by `asked_at` `[VERIFIED listing.py:108]`, pinned
  `[VERIFIED tests/api/test_listing.py:166-181]`; the whole gate set is materialised before the cut.
- **4d1f09b5 soundness** — the fix is sound. Reason (commit message): package-path gates
  (`OrchestratorGateSink`) write `question`/`evidence`/`origin` with no `reason`, so the projection's
  `awaiting_reason` is `None` for that whole class while the text sits on the event
  `[RAN git show 4d1f09b5 --format=%B]`. The projection fold indeed reads only `payload.get("reason")`
  `[VERIFIED ledger/replay.py:278-279]`. Reading `question` first with `reason` as fallback covers
  both emitters: the orchestrator's parks write `reason` `[VERIFIED agents/orchestrator.py:528-531]`
  and the package sink writes `question` `[VERIFIED tui/runner.py:1343-1346 docstring]`. The fold was
  factored into `open_gate_view` so the TUI reuses it `[VERIFIED listing.py:57-76; runner.py:408]`,
  and the regression is pinned `[VERIFIED tests/api/test_listing.py:83-118]`.
  One gap: the TUI's own formatter accepts a **third** key, `summary`, as generic fallback
  `[VERIFIED runner.py:1343-1352]`; the listing does not, so a `summary`-only payload lists an empty
  question on `/gates` and the chat but renders on the dashboard prompt. See M4.
- Hostile shapes: a non-string `question` (a dict) lists as its Python repr, `"{'nested': 'dict'}"`
  `[RAN probe]` — textual, bounded, redacted; not a fault, but not "the question" either (N1).

### (c) "Wire both into the dashboard" — **PARTIAL**

What the `paa` TUI shows now, beyond "awaiting gates: N" `[VERIFIED dashboard.py:301-321]`: one row
per waiting gate in the **autonomy panel** — full id, `role: question` clipped to 48 display cells,
`· waiting <age>` via `fmt_age` `[VERIFIED dashboard.py:350-399]`. The pre-#307 `awaiting_ids` shape
is still rendered for old payloads `[VERIFIED dashboard.py:314-319]`.

- Gates — fed from the shared **row** model but a **parallel selection** path:
  `_autonomy_state` calls `rt.ledger.open_correlations()` with defaults and projects each head itself
  `[VERIFIED runner.py:394-407]`, then calls `open_gate_view` for the row `[VERIFIED runner.py:408]`.
  It does **not** call `list_open_gates` (`[RAN grep list_open_gates src/paa/tui -> only
  chat/wiring.py:31, 431]`). Differences from the route: (i) the dashboard window is the **oldest
  1000** open heads (`open_correlations` default `limit=1000` `[VERIFIED store.py:432]`, ASC order)
  while `/gates` pages the whole open set; (ii) the docstring's "the count scans every open lineage"
  `[VERIFIED runner.py:378-381]` holds only inside that 1000-head window; (iii) row order is head
  `updated_at`, not `asked_at`. The docstring's "can never disagree" claim is therefore true of the
  row *content*, not of *which* gates appear once >1000 lineages are open.
- Tasks — **not wired from `listing.py`**. The dashboard's task table is the pre-existing
  `_gather_rows` scan (50 freshest within a 1000-head budget, own projection, 60-char goal preview)
  `[VERIFIED runner.py:102-162]`, and the "open tasks" info row is a count `[VERIFIED
  dashboard.py:535-536]`. `[RAN grep list_open_tasks src/paa/tui -> only chat/wiring.py]`;
  `TaskSummaryView.requester` never reaches the dashboard. The functional need (seeing the open
  set) was already met before #307, but commit e8dc027d's subject — "wire the open-task/gate
  listings into the dashboard" — overstates what its diff did for tasks.

### (d) "Wire both into the chat assistant" — **DONE**

- Commands exist on both front-ends: `_CommandSpec(name="/tasks")`, `name="/gates"` in the Textual
  app `[VERIFIED chat/app.py:261-278]`; `elif canonical == "tasks"` / `"gates"` in the plain loop's
  dispatch `[VERIFIED chat/plain.py:775-777]`; both in the plain slash set
  `[VERIFIED tests/tui/test_plain.py:904, 914]`.
- Same models: `ChatWiring.open_tasks()` → `list_open_tasks(self.ledger, limit=20)`,
  `open_gates()` → `list_open_gates(self.ledger, limit=20)` `[VERIFIED chat/wiring.py:412-431,
  _CHAT_LISTING_LIMIT:70]` — the very functions the HTTP routes call. Renderers:
  `[VERIFIED chat/app.py:1508-1547]`, `[VERIFIED chat/plain.py:874-914]` (id prefix, phase, goal,
  requester / role, question, `fmt_age`); empty set prints an explicit note.
- Tested: Textual end-to-end on a real ledger with a package-shaped question
  `[VERIFIED tests/tui/test_chat_app.py:1474-1523]` + empty case `[:1525-1544]`; plain loop render,
  empty case, dispatch `[VERIFIED tests/tui/test_plain.py:1424-1505]`; the wiring seam against a
  real ledger `[VERIFIED tests/tui/test_wiring.py:182-220]`.
- No `phase`/`requester` filters on the chat surface; a fixed 20-row window.

### (e) `gate_history()` callers — the issue's "no caller" claim is **STALE**

Definition `[VERIFIED agents/orchestrator.py:1128-1164]`. Callers: `submit()` for the
`pending_approval` park `[VERIFIED orchestrator.py:523]`; `open_gate_with_id` — the one door every
gate opening passes, so it runs for **every** gate `[VERIFIED orchestrator.py:1111]`;
`clear_human_gate` `[VERIFIED orchestrator.py:1296]`; the TUI's pre-decision confirmation
`_open_gate_question` `[VERIFIED tui/runner.py:1328-1331]`; the pipeline host protocol and its
builtin gate points `[VERIFIED pipelines/builtin.py:284, 553, 776]`, `compose.py:917`. All found by
`[RAN grep -rn gate_history src/]`.

### (f) Auth, token leakage, redaction, hostile input — **DONE** (one exposure to decide)

- Both routes carry `dependencies=_auth` `[VERIFIED app.py:264, 274]`. Absent header → 401 on
  `/tasks`, `/gates`, `/tasks?limit=1` `[RAN probe NO-AUTH -> 401, 401, 401]`; wrong token → 401 and
  the token value is not echoed in the 401 body nor in `/health` `[RAN probe "token in any response
  body: False"]`. Comparison is `hmac.compare_digest` `[VERIFIED app.py:155]`.
- `redact` is applied to the goal `[VERIFIED listing.py:48]` and the question `[VERIFIED
  listing.py:91]`; the requester id is redacted at emit time `[VERIFIED ledger/mandate.py:521-522]`.
  `[RAN probe]` an `sk-…` key inside a goal lists as `run with ***REDACTED***`, inside a question as
  `use key ***REDACTED***?`.
- Hostile input, all `[RAN probe]`: `limit` `abc`/`1.5` → 422 (not an integer), `-1`/`0` → 422
  (ge=1), `501`/10^20 → 422 (le=500), `1` → 200 with 1 row, `500` → 200; `phase` unknown/empty/
  lower-case → 422 with the enum listed. So the 1..500 bounds are enforced at both ends.
- Two weaknesses: `requester` is an unbounded plain `str` query parameter `[VERIFIED app.py:267]`
  (compared with `!=` only, so cheap, but no `max_length` — M5); and an empty `?requester=` is
  treated as a filter that matches nothing `[RAN probe -> []]` rather than as absent (undocumented).
- Stale wording now that read routes carry the token: `_require_bearer_token`'s docstring ends
  "Read-only routes do not carry this dependency" `[VERIFIED app.py:147-152]` and the 401 detail says
  "the **mutating** endpoints require the API bearer token" `[VERIFIED app.py:157-163]` — both false
  for `/tasks`, `/gates` and the other by-id reads (M6).
- **Exposure (M7):** `/health` has no auth `[VERIFIED app.py:169]` and returns `autonomy_state` built
  by `_autonomy_state` `[VERIFIED app.py:184, 205]`, so the redacted **question text** of every
  waiting gate (up to 50 rows) is readable without the token `[RAN probe "NO-AUTH /health -> 200
  autonomy rows: 4", row sample shows the question]`. Before e8dc027d the panel carried ids only
  (`awaiting_ids` → `awaiting`, `[RAN git show e8dc027d -- runner.py]`). Loopback-bound and redacted,
  so MINOR — but it is a widening of what an unauthenticated caller can read, made without a
  recorded decision.

### (g) Tests — what pins what

`tests/api/test_listing.py` (8 tests, `[RAN --collect-only -> 8 tests collected]`):

| test | pins | weakness |
|---|---|---|
| `test_lists_open_tasks_and_filters` `[:61-69]` | unfiltered set; `phase=AWAITING_HUMAN` selects the parked id; `requester=nobody` → `[]` | only the mismatch branch of `requester` (covered by the next) |
| `test_the_requester_filter_matches_a_mandates_asserted_requester` `[:121-153]` | a real `MANDATE_GRANTED` id selects the row; `requester` field echoes it; other id → `[]` | mandate appended **after** `TASK_REQUESTED` (real order is grant-first, `orchestrator.py:460-471`) — harmless for the listing |
| `test_lists_open_gates_with_question_and_age` `[:72-80]` | id, role, `reason`-shaped question | `age_seconds >= 0` only: no `asked_at` value, no `now − asked_at` relation |
| `test_a_package_shaped_gate_lists_its_question` `[:83-118]` | the 4d1f09b5 regression (`question` key, no `reason`) | — |
| `test_tasks_list_newest_updated_first` `[:156-163]` | order | — |
| `test_gates_list_longest_waiting_first_and_limit_caps_rows` `[:166-184]` | order; `limit=1` caps; `limit` 0 and 501 → 422 on both routes | accepted bounds 1 and 500 not asserted; non-integer/negative not asserted |
| `test_listings_require_the_bearer_token` `[:187-189]` | wrong token → 401 | **absent** header not asserted here `[UNKNOWN] whether tests/api/test_auth.py pins it — not read]` |
| `test_an_unknown_phase_is_rejected` `[:192-193]` | unknown phase → 422 | — |

Behaviours that hold but that **no test in this file pins**: cleared/rejected gate excluded from
`/gates`; future-dated gate clamps to 0; redaction of goal and question; `requester` is `null` for
a task without a mandate `[RAN probe -> None]`; `phase` + `requester` combined; order of
`question` over `reason` when both keys are present.

TUI pins: `_autonomy_state` rows carry question/role/age `[VERIFIED
tests/tui/test_runner_panels.py:121-125, 209-212]`; dashboard renders a row's role, question and
`waiting 1m` from a 65.0 s age `[VERIFIED tests/tui/test_dashboard.py:304-331]`;
`TestGateQuestionVisibility::test_autonomy_panel_shows_full_correlation_id` still feeds the **old
`awaiting_ids` shape** `[VERIFIED test_dashboard.py:1304-1321]`, so the full-id-in-row rendering
introduced for #315 is pinned only through the p006 row test; chat and plain rendering as listed in
(d). No TUI test pins that the dashboard and `/gates` agree on a lineage.

### (h) Docs — **PARTIAL**

- `docs/interfaces/api-reference.md:106-121` documents both routes (auth, params, bounds, response
  models, order, the `question`→`reason` read) `[VERIFIED]`. Sibling routes get the same
  Handler/Response/Behaviour shape (`POST /tasks` `:44`, `GET /tasks/{id}` `:84`, gate `:123`), so
  this is where a mention belongs and it exists.
- **But five citations are wrong.** The docs lock checks only that a cited line exists and is not
  blank `[ASSUMED from AGENTS.md "A `path:line` in the documentation is a promise"]`; `[RAN sed -n
  <line>p]` shows what they point at now: `api/app.py:241` (cited as the inline note) is
  `workspace_path=body.workspace_path,`; `api/app.py:243` (`list_tasks`) is `mandate=mandate,`;
  `api/app.py:253` (`list_gates`) is a comment inside `submit_task`; `api/schemas.py:105`
  (`TaskSummaryView`) is the `ApproverAsserted` docstring; `api/schemas.py:112` (`OpenGateView`) is
  the first field of `TaskSummaryView`. Actual: note `app.py:262`, handlers `:264/265` and
  `:274/275`, schemas `:111` and `:118`. Later commits added lines above them.
- `CHANGELOG.md` says "Add user-visible changes under 'Unreleased'" `[VERIFIED CHANGELOG.md:3-4]`
  and has **no #307 entry** — `[RAN grep -n -i -E '307|GET /tasks|GET /gates|listing' CHANGELOG.md
  -> no match]` while #306 (its sibling door) has one `[:9-16]`.
- `docs/user_guide.md:322-326` "three-row API quick map" lists `/health`, `POST /tasks`,
  `GET /tasks/{id}` — not the listings. No user-facing page documents the chat `/tasks` `/gates`
  commands or the autonomy-panel rows (`[RAN grep over docs/ README.md excluding agent-ops, plans,
  Audit -> only architecture/api-reference hits]`). `docs/architecture/repository-map.md:106` lists
  the routes without `/gates` (pre-existing).

## 4. Root cause / mechanism for what remains

Nothing functional is missing from the routes. The gaps are of three kinds:
1. **Test design** — the listing tests were written against the happy shapes (`reason`/`question`,
   fresh timestamps) and assert age as a lower bound; the exclusion of a resolved gate is a property
   of the phase check, which the tests never exercise negatively.
2. **Doc drift** — `path:line` citations were pinned in 4fe5b102/d8fdc566 and later commits
   (#382/#383 routes, inbox/hierarchy) inserted lines above the handlers; the lock cannot see a
   wrong-but-non-blank line. The CHANGELOG step of the docs commits was skipped.
3. **Wiring by parallel paths** — e8dc027d enriched the dashboard's existing scan instead of
   replacing it with `list_open_gates`, and left the task table on `_gather_rows`; the chat print
   path was written before #315 made the dashboard print whole ids.

## 5. Affected files and flows

- `src/paa/api/app.py:264-278` routes → `src/paa/api/listing.py:22-54, 97-109` →
  `ledger/recovery.py:2162-2240` (`open_task_correlations`) + `ledger/replay.py:607-635`
  (`project`) + `ledger/store.py:341-358` (`read_correlation`); row fold `listing.py:57-94`.
- `src/paa/api/schemas.py:111-123` view models.
- TUI: `tui/runner.py:375-421` (`_autonomy_state` → `open_gate_view`), `:102-162` (`_gather_rows`,
  parallel), `:456` (`build_panel_fields`, consumed by `/health` `app.py:182-184`);
  `tui/dashboard.py:301-321, 355-399`.
- Chat: `tui/chat/wiring.py:410-431`; `chat/app.py:261-278, 1508-1547`; `chat/plain.py:775-777,
  874-914`.
- Docs: `docs/interfaces/api-reference.md:106-121`; `CHANGELOG.md`; `docs/user_guide.md:322-326`.

## 6. Existing patterns to follow

- Boundary test shape: `test_gates_list_longest_waiting_first_and_limit_caps_rows`
  (`tests/api/test_listing.py:166-184`) — extend it with `1` and `500` → 200.
- Explicit-time fixtures for age: `_task_at(..., recorded_at=at + timedelta(seconds=1))`
  (`tests/api/test_listing.py:37-58`) — a future `at` pins the clamp exactly.
- Release event shape for an exclusion test: `orchestrator.py:1310-1320` (`HUMAN_GATE_CLEARED`
  payload `resume_phase`, `gate`, `gate_role`); my probe used `payload={"resume_phase": "PLANNING",
  "gate": <disc>, "gate_role": …}` and the lineage left `AWAITING_HUMAN`.
- Docs: every sibling route section in `api-reference.md` (Handler/Response/Behaviour), and the
  `CHANGELOG.md` "Unreleased → Added" prose style of the #306 entry.
- Gate-text keys: `tui/runner.py:1335-1352` (`_format_gate_question`: `reason`, `question`, then
  `summary`).

## 7. Invariants and contracts to preserve

- Ledger is the truth: both listings derive per call, nothing stored (`listing.py:3-6`) — any
  change must keep them derived views with no snapshot.
- "Ledger event before side effect", `TERMINAL_EVENTS`/`_PHASE_MAP` untouched — a close-PR needs
  no event or schema change.
- `recorded_at` tz-aware (`events.py:230-236`); `to_iso` refuses naive values — keep the age
  arithmetic on aware datetimes.
- Every response string through `redact` (`listing.py:48, 91`) — new fields must follow.
- Bearer token on all data-returning reads (`app.py:262-263` comment) — do not "fix" the stale
  docstring by removing the dependency from the routes.
- One question identity minted in `open_gate_with_id` (`orchestrator.py:1096-1122`); the listing
  reads the attestation event only and must not start synthesising ids.
- `listing.py` must stay importable without the `api` extra (`listing.py:4-6`; `schemas.py` is
  plain pydantic) — the chat and TUI import it on a `paa[tui]`-only install.

## 8. Test landscape — commands and results

All from the repo root with the brief's interpreter, `-p no:cacheprovider`, nothing written to the
repo.

- `[RAN .venv/bin/python -m pytest tests/api/test_listing.py -q -p no:cacheprovider -> "........
  [100%]"]` (brief's command; no summary line, see §0).
  `[RAN same file, single -q -> 8 passed, 1 warning in 1.58s]`. The warning is a third-party
  `StarletteDeprecationWarning` from `fastapi/testclient.py:1` (pre-existing, not from `paa`).
- `[RAN .venv/bin/python -m pytest tests/tui/test_runner_panels.py -q -p no:cacheprovider -> "...
  [100%]"]`; `[RAN single -q -> 3 passed in 1.17s]`.
- `[RAN .venv/bin/python -m pytest -p no:cacheprovider tests/tui/test_chat_app.py::test_slash_tasks_and_gates_list_the_open_set
  tests/tui/test_chat_app.py::test_slash_tasks_and_gates_state_the_empty_case
  tests/tui/test_plain.py::test_slash_tasks_lists_the_open_set
  tests/tui/test_plain.py::test_slash_gates_lists_the_question_and_waiting_age
  tests/tui/test_plain.py::test_slash_tasks_and_gates_state_the_empty_case
  tests/tui/test_plain.py::test_slash_tasks_and_gates_are_in_the_dispatched_set
  tests/tui/test_dashboard.py::test_p006_populated_panels_render_rows
  tests/tui/test_dashboard.py::TestGateQuestionVisibility::test_autonomy_panel_shows_full_correlation_id
  -> 8 passed in 2.92s]`. (A first attempt used the unqualified dashboard id and pytest aborted
  collection with "not found"; no test ran in that attempt — recorded so the count is not
  misread.)
- `[RAN .venv/bin/python -m pytest -p no:cacheprovider tests/tui/test_wiring.py -k
  'open_tasks_and_gates or empty_open_set' -> 2 passed, 23 deselected in 1.07s]`.
- Probe (scratch, throwaway `PAA_HOME` under `/tmp/inv-307`, run with `-I`):
  `[RAN .venv/bin/python -I /tmp/inv-307/probe.py -> exit 0]` — results quoted in (a), (b), (f).
- **Not run, by standing order 18**: full `pytest tests/`, `ruff`, `mypy`. No pre-existing failures
  were seen in any scoped run.

## 9. Baseline

Scoped baselines above are green on `main @ 8eeaf897`: 8 + 3 + 8 + 2 passed, 0 failed, 0 skipped
in the named selections. Whole-file counts for `test_chat_app.py`, `test_plain.py`,
`test_dashboard.py`, `test_wiring.py` were not taken (only the listing-specific ids were selected).

## 10. External facts needed

None for the investigation. For the close-PR: the live state of issue #307 on GitHub
(`gh issue view 307` — the orchestrator's to run; forbidden to this agent) `[UNKNOWN]`.

## 11. Findings, risks, unknowns, out-of-scope, scratch

### Findings (investigator)

- **M1 [MINOR] No regression test for gate exclusion or the age clamp.** `tests/api/test_listing.py`
  asserts `age_seconds >= 0` only (`:80, :118`) and never a cleared/rejected gate. Reverting the
  phase check in `listing.py:103` to "any lineage with an attestation event" fails no test.
  Fix: two tests (cleared gate absent, future-dated gate → `0.0` with `asked_at` preserved).
- **M2 [MINOR] Docs**: no `CHANGELOG.md` entry; five rotted citations in `api-reference.md:107-115`;
  user-guide quick map omits the routes. Fix as listed in §12.
- **M3 [MINOR] Dashboard wiring is parallel and the task listing is not from `listing.py`**
  (`runner.py:394-408` vs `listing.py:101`; `_gather_rows` `runner.py:102-162`). Harmless today
  because a parked lineage is never audit-only; it diverges above 1000 open heads and differs in row
  order. Fix (optional for close): have `_autonomy_state` iterate `list_open_gates` and derive the
  count from it, or narrow the docstring claim.
- **M4 [MINOR] Chat prints a 12-char id prefix that no door accepts** (`chat/app.py:1521, 1542`;
  `chat/plain.py:893, 910`; `runner.py:950-954`) while the dashboard prints the whole id for the
  same reason (#315). Fix: print the whole id in the two chat renderers.
- **M5 [MINOR] `summary` fallback missing in the listing** (`listing.py:91` vs `runner.py:1343-1352`).
- **M6 [MINOR] Unbounded `requester` parameter** (`app.py:267`) — add `Query(default=None,
  max_length=256)` to match `ApproverAsserted.id` (`schemas.py:102`).
- **M7 [MINOR] Stale auth wording** (`app.py:147-152, 157-163`) now that read routes carry `_auth`.
- **M8 [MINOR] Unauthenticated `/health` returns gate question text** (`app.py:169, 205`;
  `runner.py:409-416`). Decide: keep and document, or return ids/counts only on `/health`.
- **M9 [MINOR] "Mandate filters" satisfied by one attribute only** (`listing.py:38-43`) — owner's
  reading; at minimum document the breadth.
- **N1 [NIT] Non-string `question` renders as its Python repr** (`listing.py:91`).
- Weak pins worth tightening in the same PR: absent-header 401; `limit` 1/500 → 200; redaction;
  `requester` null without a mandate; `awaiting`-shape row in the full-id dashboard test.

### Risks (ranked)

1. Closing #307 without M1's tests leaves the operator-critical behaviour (a released gate
   disappearing) unpinned — regression would be silent. Likelihood low, impact high.
2. M8: a second local user can read gate questions via `/health` without the token. Loopback-only,
   redacted; impact low, but undocumented.
3. M3: dashboard vs `/gates` disagreement at >1000 open lineages. Low today.
4. Docs citations (M2): a reader following `api/app.py:243` lands on `submit_task`'s body.

### Long-run test (for the eventual PR)

Source: no new state, derived views only. Load (100x): `/gates` projects every open lineage per
call and `/tasks` two reads per matching row — O(open set), unbounded by `limit` for `/gates`;
acceptable for a local-first runtime, worth a note. Hostile: bounds verified in (f). Operability: no
migration, pure additive; rollback = revert, nothing persisted. Reversal: deleting
`open_gate_view`'s phase check or the `max(0.0, …)` fails **no current test** — the PR must add the
M1 tests first.

### Unknowns / not verified

- Issue open/closed on GitHub (`gh` forbidden).
- `tests/api/test_auth.py` content (absent-header pin) — not read.
- `docs/modules/console.md` (panel/command descriptions) — not read; the chat commands' doc home
  is `[ASSUMED]` to be that file.
- Full diffs of 56900579, d8fdc566, 0b89933f, 466aac3b, db37ba4d — not read individually.
- Whether the `HUMAN_GATE_CLEARED` discriminator I chose in the probe equals the production
  prefix — irrelevant to the probe's outcome (phase left `AWAITING_HUMAN`, gate unlisted).

### Out-of-scope observations (for COMMS/FINDING by the orchestrator)

1. `_autonomy_state`'s docstring claims an unbounded count but `open_correlations()` defaults to
   `limit=1000` (`runner.py:378-381`, `store.py:432`).
2. `redact` leaves a GitHub-shaped `ghp_<36>` token untouched (`[RAN redact('ghp_'+'a'*36) ->
   unchanged]`) — the helper's coverage, not #307's.
3. `docs/architecture/repository-map.md:106` route list predates `/gates`, `/tasks/{id}/message`,
   the inbox and hierarchy routes.

### Scratch files created (all under `/tmp/inv-307/`)

`probe.py`, `probe.txt`, `pytest-test_listing.txt`, `pytest-test_listing-summary.txt`,
`pytest-tui.txt`, `pytest-tui-listing.txt`, `home-85ptodtk/` (throwaway `PAA_HOME`: `api-token`,
`state/paa.db`). No file was created in the repository; no git state changed.

## 12. Recommended minimal "close #307" PR

A regression-and-docs PR is legitimate: every behaviour the issue names exists on `main` and was
exercised here. Content, in order:

1. `tests/api/test_listing.py` — add, each failing against a deliberate break of the line it pins:
   cleared gate (`TASK_REQUESTED → AWAITING_HUMAN_ATTESTATION → HUMAN_GATE_CLEARED`) absent from
   `/gates` and present in `/tasks` under its resume phase; rejected gate absent; future-dated gate
   → `age_seconds == 0.0` and `asked_at` preserved; `asked_at` ≈ `now − age_seconds` for a past
   gate; `sk-…` in goal and question → `***REDACTED***`; `limit` 1 and 500 → 200; absent
   `Authorization` → 401 on both; no mandate → `requester is None`; `question` preferred over
   `reason`; `phase` + `requester` combined.
2. `CHANGELOG.md` → Unreleased / Added: the two routes, the autonomy-panel gate rows, the chat
   `/tasks` and `/gates` commands; Security: note that the listings require the token and that
   `/health`'s autonomy rows now carry redacted gate questions.
3. `docs/interfaces/api-reference.md:107-115` → re-point five citations (`app.py:262`, `:264`,
   `:274`; `schemas.py:111`, `:118`) and state that `requester` is the mandate filter and that
   terminal phase values return `[]`. `docs/user_guide.md:322-326` → add `GET /tasks`, `GET /gates`
   rows. Chat commands → `docs/modules/console.md` (verify the file first).
4. `src/paa/api/app.py:147-163` → correct the docstring/detail wording (read routes carry the
   token); `requester` gets `max_length`.
5. Small wiring fixes (recommended, optional for close): print the whole id in the two chat
   renderers; add `summary` as the listing's third fallback; narrow the `_autonomy_state` docstring
   to the 1000-head window (or route it through `list_open_gates`).
6. Commit body `Closes #307` only together with items 1–3.

Open decisions for the owner (not blockers): whether "mandate filters" requires `basis`/`scope`
filters (M9); whether `/health` should keep serving question text (M8).
