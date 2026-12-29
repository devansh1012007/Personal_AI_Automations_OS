# W1-TREV-307 — Test review: the tests of the "close #307" PR (fix/307-listing-surface)

<!-- ORCH-DIGEST:START -->
agent: W1-TREV-307 | role: TREV | task: W1-TREV-307 | issue: #307
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w1-review/W1-TREV-307.md)
tests: added 0, changed 0 (reviewer); scoped run: `pytest tests/api/test_listing.py tests/tui/test_chat_app.py tests/tui/test_plain.py -p no:cacheprovider` in the real worktree, 3x -> 166 passed each, identical outcome sets, 0 skipped
findings: BLOCKER 0 | MAJOR 4 | MINOR 5 | NIT 6
verdict: APPROVE-WITH-CHANGES
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 5 (§9b)
least_confident_about: which grant semantic is the intended contract (the tree's two enforcing readers use FIRST grant, the listing uses LAST), and the real-terminal half of the control-byte finding (probed with Rich's forced modes on a StringIO, not a pty)
confidence: high (fail-before, 49 mutants + 2 controls and 25 candidate tests (30 items) all executed in a disposable scratch worktree; every number below is a command output; nothing in the real worktree was run state-changing — `git status --short` was empty after the 3x run)
<!-- ORCH-DIGEST:END -->

Labels: **FACT** = read in source or produced by a command in this review; **INFERENCE** = my reading of
facts; **UNVERIFIED** = not checked. `[VERIFIED path:line]` = read in the worktree at that line.
Commands ran under `/tmp/trev-307/` only (scratch worktree `pre` at `origin/main` 69f76506 + the PR's
test files, then + the PR's four source files for the mutants). Scratch removed at the end (§10).

Worktree: `/home/z/projects/PAA/wt/fix-307-listing-surface`. **The branch had moved on when I started**:
`git log --oneline 69f76506..HEAD` -> `bf432a3c` docs, `cc7a590e` fix(tui), `0328a1cc` test(api). The
spawn message named `0328a1cc`; the test commit is `0328a1cc`, and the TUI renderers the chat pins
exercise are in `cc7a590e`, so both were reviewed at HEAD `bf432a3c` (merge-base with `origin/main`
= 69f76506). FACT.

## 0. Method

- `git diff 69f76506..HEAD --stat -- tests/` -> 3 files, +317/−2: `tests/api/test_listing.py` (+313),
  `tests/tui/test_chat_app.py` (2 lines), `tests/tui/test_plain.py` (+2). FACT
- Read in full, in context: `tests/api/test_listing.py` (1–506), `tests/api/conftest.py`,
  `src/paa/api/listing.py`, `src/paa/api/app.py` (the routes and `_require_bearer_token`),
  `src/paa/ledger/{mandate,replay,events}.py` (the grant payload, the phase map, the idempotency key),
  `src/paa/agents/orchestrator.py::clear_human_gate`, `src/paa/tui/chat/{app,plain,render}.py` (the two
  renderers, `truncate_cells`, `sanitize`/`TerminalSanitizer`), `src/paa/models/base.py::redact`,
  `src/paa/api/schemas.py` (the two views), `src/paa/ledger/recovery.py::open_task_correlations`.
- Blind pass first (procedure steps 1–6), then the implementer's report (§7 claims audit). The code
  reviewer's report was NOT read; its two survivors (G21, G24) were reproduced from the spawn text.
- ruff on the three test files, read-only: `ruff check --no-cache tests/api/test_listing.py
  tests/tui/test_chat_app.py tests/tui/test_plain.py` -> `All checks passed!`. FACT

## 1. Blind pass — what the tests are (per-test table)

13 new tests in `tests/api/test_listing.py` (FACT, counted) and 4 strengthened assertions in 3 TUI tests.
"On main" = the PR's test file against pre-fix `origin/main` in scratch (§2).

| # | Test | Specific values? | On main (pre-fix) | Killed by (my mutants) | Deterministic / isolated | Over-mocked? | Notes |
|---|---|---|---|---|---|---|---|
| 1 | `test_a_cleared_gate_leaves_the_gate_listing_and_stays_an_open_task` | yes: `/gates == []`, `/tasks == [(cid, "PLANNING")]` | PASS — pins pre-existing | A9 (gates phase check dropped) | yes; real ledger | no | `_ruled` writes the shape `clear_human_gate` writes `[VERIFIED orchestrator.py:1477-1497]` |
| 2 | `test_a_rejected_gate_leaves_the_gate_listing` | yes: both `[]` | PASS — pins pre-existing | NOT A9; killed by `TERMINAL_EVENTS` break (§7) | yes | no | pins `core/types.py:671`, no line in `listing.py` (implementer said so; I confirm) |
| 3 | `test_a_future_dated_gate_clamps_its_age_to_zero_and_keeps_its_asked_at` | yes: `age_seconds == 0.0`, `asked_at ≈ future+1 s`, `asked_at > now` | PASS | A13 (clamp), A12 (sign), A16c (`asked_at=now`) | yes (1 h margin) | no | |
| 4 | `test_a_past_gate_ages_from_its_asked_at` | yes: `age ≈ now − asked`, `abs=1.0` | PASS | A12, A14b (age from the request), A16c | **wall-clock**, route `now` not injectable (R-307-T008) | no | does pin what its docstring says |
| 5 | `test_secrets_in_goal_and_question_are_redacted` | yes: exact redacted strings | PASS | A15a, A15b (one field unredacted) | yes | no | one pattern (`sk-`); `requester` not covered (R-307-T009) |
| 6 | `test_limit_bounds_are_accepted_on_both_routes` | **status codes only** (200/200/422/422) | PASS | A17a/c (`le`); **not** A1/A2/A3 (the cap) | yes | no | never asserts a row count — the G21 hole (R-307-T001) |
| 7 | `test_listings_refuse_a_missing_authorization_header` | yes: 401 + `"bearer token"` on both | PASS (pre-existing) | A19a/b (dependency dropped) | yes | no | builds a bare `TestClient` — right, the fixture authenticates |
| 8 | `test_a_task_without_a_mandate_lists_no_requester` | yes: `requester is None` | PASS | implementer's `or "unknown"` (not rerun) | yes | no | |
| 9 | `test_the_question_key_outranks_the_reason_key` | yes | PASS | A16a (order swapped) | yes | no | |
| 10 | `test_a_summary_shaped_gate_lists_its_text` | yes | **FAIL** (`''`) | A16b (summary dropped) | yes | no | new behaviour |
| 11 | `test_phase_and_requester_filters_combine` | yes: `[mine_parked]`, `[]` | PASS | A7, A8 | yes | no | two filters; never with `basis` (R-307-T013) |
| 12 | `test_the_basis_filter_matches_the_mandates_basis` | yes: `[explicit]`, `[]`, 422 ×2 | **FAIL** (all 3 rows) | A5, A6, A21 | yes | no | `_mandated` builds a partial grant payload (R-307-T014) |
| 13 | `test_an_over_long_requester_is_refused` | yes: 257 → 422, 256 → 200 | **FAIL** (200) | A18, A18b (exact boundary both ways) | yes | no | |
| 14 | `test_chat_app.py::test_slash_tasks_and_gates_list_the_open_set` | yes: full `str(cid)`; `f"{cid}  worker: …"` | **FAIL** at the tasks pin | gates pin killed alone by T1 | yes (real ledger, `run_test`) | no | redundant second gates assertion (R-307-T016) |
| 15 | `test_plain.py::test_slash_tasks_lists_the_open_set` | yes: full id `in out` | **FAIL** | P1 | yes | no — the fake wiring is the seam, rows carry the views' field names | |
| 16 | `test_plain.py::test_slash_gates_lists_the_question_and_waiting_age` | yes: full id, `"waiting 2m"` | **FAIL** | P2, P6 | yes | no | |

Tagging: the 13 new tests carry no skip/xfail; the only skip machinery in scope is
`tests/api/conftest.py:22` `importorskip("fastapi")` and the TUI dir's collection guard — both the
repo's extras convention. `requires_api` is registered (`pyproject.toml:137`). FACT. Honest.

Over-mocking verdict: the API tests drive a real `Runtime` + ledger through `TestClient` (no mock of
the unit under test). The TUI fake (`_OpenWorkWiring`) replaces the wiring seam only, and its rows
carry exactly the view fields (`correlation_id/phase/goal/requester`,
`correlation_id/role/question/age_seconds`) `[VERIFIED schemas.py:111-123]`. Not over-mocked. FACT.

## 2. Fail-before proof (procedure step 3)

`git -C <wt> worktree add --detach /tmp/trev-307/pre origin/main` (69f76506), `uv sync --frozen
--extra dev -q` (exit 0), copied ONLY the PR's three test files (`git status --short` -> 3 `M`
files; `grep -c basis src/paa/api/listing.py` -> 0; `[:12]…` present in both renderers).

`pytest tests/api/test_listing.py` on main -> **18 passed, 3 failed**:

| Failed on main | Assertion on main |
|---|---|
| `test_a_summary_shaped_gate_lists_its_text` | `'' == 'the merge proposal needs a ruling'` |
| `test_the_basis_filter_matches_the_mandates_basis` | `['49a77…', +2 more] == ['20daa…']` (filter ignored, 3 rows) |
| `test_an_over_long_requester_is_refused` | `200 == 422` |

**So 3 of the 13 pin new behaviour and 10 pin pre-existing behaviour** (cleared gate, rejected gate,
future clamp, past age, redaction, limit status codes, missing header, `requester None`, question over
reason, phase+requester combine). That is what the brief's mission implies ("every behaviour the issue
names exists on main; add the regression tests that pin it") — fine, but it must be said: for those
10 the PR is the pin, not the fix. FACT.

TUI pins on main: `F.FF..` — the Rich test fails at `str(cid) in tasks_note` (the rendered line
was `▸ 94c6effd-74c8…  AWAITING_HUMAN  ship the release`), both plain tests fail at the full-id
assertion. The Rich test stops at its first new assertion, so the gates pin there was isolated by
mutant T1 on the fixed code (KILLED). FACT.

## 3. Mutations (procedure step 4) — 49 mutants (36 API, 13 TUI) + 2 controls, all in scratch

Driver: exact-once text replacement on the PR's source copy, scoped pytest, restore from a pristine
copy. Validated both ways before use (a broken rename -> KILLED with 11 failures; a true no-op ->
`exit=0 passed=21`). `listing.py` = `src/paa/api/listing.py`, `app.py` = `src/paa/api/app.py`,
`chat/app.py` / `chat/plain.py` = `src/paa/tui/chat/*.py`. Every mutant was run against
`tests/api/test_listing.py` (API) or both TUI files (TUI), and — for the survivors — against my
candidate tests (§5) to prove those close them.

| id | Mutant | Verdict | Killed by |
|---|---|---|---|
| **A1** | `/tasks` cap: `if len(found) >= limit: break` deleted | **SURVIVED** (G21 confirmed) | — |
| **A2** | `/tasks` cap off by one, `>= limit + 1` | **SURVIVED** | — |
| **A3** | `/tasks` cap too early, `len(found)+1 >= limit` (−1 row) | **SURVIVED** | — |
| **A4** | grant loop: first-grant-wins (`and asserted is None`) | **SURVIVED** (G24 confirmed) | — |
| **A4b** | `requester` from the first grant, `basis` from the last (mixed) | **SURVIVED** | — |
| A5 | inverted `basis` filter (`==`) | KILLED | basis test |
| A6 | wrong enum mapping (every filter selects `implicit`) | KILLED | basis test |
| A7 | inverted `requester` filter | KILLED | 3 tests |
| A8 | inverted phase filter | KILLED | 2 tests |
| A9 | `/gates`: `AWAITING_HUMAN` phase check deleted | KILLED | cleared-gate test only |
| A10 | `/gates` sort reversed (newest first) | KILLED | pre-existing sort test |
| **A11** | `/gates` sorted by `correlation_id` | **coin flip: killed 7/14** | pre-existing sort test (2 random-uuid rows) |
| **A11b** | `/gates`: the `sort` deleted (scan order relied on) | **SURVIVED** | — |
| A11c | `/tasks` `newest_first=False` | KILLED | newest-first test |
| A12 | age sign (`recorded_at − now`) | KILLED | both age tests |
| A13 | clamp deleted | KILLED | future-dated test |
| A14b | age from the lineage's first event (the request) | KILLED | past-age test |
| **A15c** | open gate = `asked[0]` (first attestation, not last) | **SURVIVED** | — |
| A15a/b | `redact` dropped on goal / on question | KILLED | redaction test |
| A16a | fallback order swapped (`reason` first) | KILLED | outranks test |
| A16b | `summary` fallback dropped | KILLED | summary test |
| A16c | `asked_at=now` | KILLED | both age tests |
| A17a/b/c/d | limit bounds 501 / 0 (tasks) / 501 (gates) / default 1 | KILLED | bounds + pre-existing tests |
| A18/A18b | `max_length` dropped / 257 | KILLED | over-long test |
| A19a/b | `dependencies=_auth` dropped on `/tasks` / `/gates` | KILLED | missing-header + wrong-token tests |
| A19c | token check inverted | KILLED | all 21 |
| **A19d** | `==` instead of `hmac.compare_digest` (timing) | **SURVIVED** | — (not catchable black-box; see R-307-T007) |
| **A19e** | case-insensitive token compare | **SURVIVED** | — |
| A20 | `/gates` slice `limit + 1` | KILLED | pre-existing limit test |
| A21 | basis filter deleted | KILLED | basis test |
| T1 | Rich `/gates` line back to `[:12]…` | KILLED | Rich gates pin (alone) |
| **T2** | Rich `/tasks` separators collapsed to one space | SURVIVED | — |
| **T3** | Rich `/gates` age suffix dropped | **SURVIVED** | — |
| **T4** | Rich `/tasks` requester suffix dropped | **SURVIVED** | — |
| **T5/T5b** | Rich goal / question cut 40 → 400 | **SURVIVED** | — |
| P1/P2 | plain `/tasks` / `/gates` line back to `[:12]…` | KILLED | each pin alone |
| **P3/P4/P7** | plain goal / question cut 40 → 400, cut removed | **SURVIVED** | — |
| P5 | plain requester suffix dropped | KILLED | `…are_in_the_dispatched_set` |
| P6 | plain age raw seconds instead of `fmt_age` | KILLED | `"waiting 2m"` |

Surviving mutants: **17** — 9 API (A1, A2, A3, A4, A4b, A11b, A15c, A19d, A19e) and 8 TUI (T2, T3,
T4, T5, T5b, P3, P4, P7) — in **10 distinct unpinned behaviours**: the `/tasks` cap, last-grant-wins,
the `/gates` sort (A11b survives, A11 dies half the time), the last attestation, constant-time
compare, token exactness, the Rich `/tasks` layout, the Rich `/gates` age, the Rich `/tasks`
requester, the goal/question width cut. The code reviewer's two are confirmed with pass counts in
hand; eight more are mine.

## 4. Findings

### R-307-T001 [MAJOR] The `/tasks` `limit` cap is not pinned (G21 confirmed)
- Evidence: A1 (cap deleted) -> `exit=0 passed=21`; A2 (+1 row) and A3 (−1 row) likewise.
  `test_limit_bounds_are_accepted_on_both_routes` asserts only `status_code == 200` for `limit=1`
  and `limit=500` `[VERIFIED tests/api/test_listing.py:381-384]`; the pre-existing limit test pins a
  row count on `/gates` only (`:179-181`). `listing.py:64-65` is the unpinned line
  `[VERIFIED src/paa/api/listing.py:64-65]`.
- Why it matters: the cap is the only bound on the response of a route that scans the whole open
  set (`open_task_correlations(limit=None)`); the brief's own criterion ("limit 1 and 500 → 200")
  was pinned by status code only. Reversal test for "off-by-one on limit" fails today.
- Fix: P1-1 and P1-2 (§6). Both kill A1/A2; P1-1 also kills A3.

### R-307-T002 [MAJOR] Last-grant-wins is unpinned (G24 confirmed) — and the tree's other readers use the FIRST grant
- Evidence: A4 and A4b -> `exit=0 passed=21`. No test writes two `MANDATE_GRANTED` events on one
  lineage. `listing.py:34-36` documents "the lineage's last ``MANDATE_GRANTED`` payload"
  `[VERIFIED src/paa/api/listing.py:34-36, 48-51]`.
- **The asymmetry (source, out of my write-set — INFERENCE on intent, FACT on code):** the two
  readers that *enforce* the grant seed from the FIRST `MANDATE_GRANTED`: `runtime.py`
  ("the **first** ``MANDATE_GRANTED`` carries the authority this dispatch must run under" —
  returns at the first grant) `[VERIFIED src/paa/runtime.py:1396-1410]`, and `orchestrator.py:1733-1738`
  (`break` at the first grant). So with two grants the listing would show the LAST grant's
  requester/basis while dispatch runs under the FIRST grant's scope. Which is intended is an owner
  decision; whichever is chosen, the test must pin it and the three sites must agree.
- A fixture fact the implementer's §8 claim ("the last one wins for both filters") does not carry:
  two grants with the default `attempt=0`/`discriminator=None` **collide on the idempotency key**
  `(correlation_id, event_type, attempt, discriminator)` and the store returns the incumbent — the
  second grant never lands (my first sketch read `alice` on the fixed code for exactly this reason)
  `[VERIFIED src/paa/ledger/events.py:244-251]`. FACT. Today's real writers each emit one grant per
  lineage (`orchestrator.py:500-511`, `cli/coder.py:360` on its own lineage, `thread/engine.py:845`),
  so exposure is to future/foreign rows — INFERENCE.
- Fix: P1-3 (§6) — kills A4 and A4b.

### R-307-T003 [MAJOR] Nothing pins that the open gate is the LAST attestation
- Evidence: A15c (`last = asked[0]`) -> `exit=0 passed=21`. `listing.py:102` `[VERIFIED]`.
- Why it matters: a lineage `[ATTESTATION(q1), HUMAN_GATE_CLEARED, ATTESTATION(q2)]` is in
  `AWAITING_HUMAN` with two attestation events. Under the mutant `/gates` serves **q1 — an already
  answered question — with its old `asked_at`** (overstating the wait). This is the operator-critical
  content ("read the question before deciding"). The cleared-gate test covers one attestation only.
- Fix: P1-4 (§6) — kills A15c.

### R-307-T004 [MINOR] The `/gates` sort key is only half-pinned: the no-sort mutant survives, the wrong-key mutant is a coin flip
- Evidence: A11b (sort deleted) -> SURVIVED; A11 (sort by `correlation_id`) killed 7/14.
  `gates.sort(key=lambda gate: gate.asked_at)` `[VERIFIED listing.py:125]`.
- Why it matters: heads page by `updated_at` (`store.py:429-461`, "The default order is
  ``updated_at`` ASC"); the sort is load-bearing exactly when a `_NO_PHASE_CHANGE` event lands after
  the park (a grant, a steering message) and moves the head past the gate's `asked_at`. The existing
  test's two rows have equal scan and asked order, so it cannot see the sort; and its random uuids
  make a wrong-key mutant fail only half the time. Pre-existing test, but this PR's mission is to
  pin the surface.
- Fix: P1-5 (§6) — kills A11b (deterministically: head order ≠ asked order by construction).

### R-307-T005 [MAJOR] Chat rows: hostile text is not neutralised and the width is not sane in the worst case — nothing tests either
The brief's criterion 3 says "keep output width sane"; no test asserts width, and the hostile case is
worse than unpinned — it is **broken today on both surfaces**. All measured in scratch against the
fixed source:
- **A newline in a goal forges a row at column 0 — Rich app AND plain.** Rich:
  `note.split("\n")` -> `['▸ d90b…  CREATED  ok', '▸ forged row  · requester nobody']`
  (3 lines for 1 task). Plain: `'  ▸ …  PLANNING  first line'` then `'SECOND LINE'` at column 0.
  `TerminalSanitizer` "retain[s] newline and tab" `[VERIFIED render.py:53-54, 91]`, and the rows
  are never flattened. FACT.
- **Raw escape bytes reach a piped plain session.** `PlainChat` rows print via `_print_dim`
  (`console.print(text, style="dim", markup=False)`) with no `sanitize` — unlike `_note`
  `[VERIFIED plain.py:1053, 1058]`. The production console is `Console(markup=False)`
  (auto-detect) `[VERIFIED plain.py:209]`. With `force_terminal=False` (stdout a pipe/file) a goal
  `"ship \x1b[2J\x1b[1;1H the release"` is emitted **verbatim** (also `\x1b]0;…`, `\x1b[4D`); with
  `force_terminal=True` Rich splits the ESC byte into its own segment so the sequence no longer
  functions, but the row still renders `ship [2J[1;1H it`. FACT (Rich 15.0.0's forced modes on a
  `StringIO`); a real pty/pipe was not used — UNVERIFIED that `isatty` detection maps 1:1 to the
  forced modes (INFERENCE: it does). In the Rich app the ESC was sanitised by the stream (the
  `"\x1b" not in note` assertion passed before the newline one failed) — FACT; the newline was not.
- **Width.** The implementer's "the line keeps ≈95 cells" holds for a typical short requester.
  Measured cell widths (`cell_len` on the rendered rows, scratch `width_probe2.py`): tasks row 98
  (longest phase, no requester; was 95) / 95 with `requester devansh`; gates row 109 (typical; was
  106) / **122** with the longest role `context_builder_planner` (23 chars) and a
  full 40-cell question — **over a 120-column console**, and up from 119 before the PR (13-char id +
  60-cell question), which just fit one. And the `· requester` suffix is
  **unbounded**: a 256-char id (the route's own
  bound, `schemas.py:102`) makes the tasks row 368 cells (header + 4 wrapped lines at 120). FACT.
- Why it matters: a forged second row can show a decision already made or a task that does not
  exist, in the operator's decision surface; raw ESC in a piped/redirected session is the classic
  terminal-injection-through-a-log shape. Token-gated, loopback-bound — modest severity, cheap fix
  (one flatten + one bound per renderer).
- Fix: P1-6 (FAILS TODAY ×2), P2-1 (FAILS TODAY ×2). The Rich age/requester suffixes (T3, T4) are
  R-307-T006.

### R-307-T006 [MINOR] The Rich `/gates` waiting-age and Rich `/tasks` requester are unpinned (plain pins both)
- Evidence: T3 and T4 -> `exit=0 passed=145`; plain P5 and P6 KILLED. The Rich test's gates
  assertion is `f"{cid}  worker: …"` + a redundant weaker line — no `waiting`, no `requester`.
- Fix: P2-2 (kills T3, T4). T2 (Rich tasks separator) is cosmetic — NIT, same sketch pins it.

### R-307-T007 [MINOR] Auth: the token's exactness is unpinned; a timing regression is invisible and should stay that way
- Constant-time? **FACT: yes** — `hmac.compare_digest(supplied.encode(), expected.encode())`
  `[VERIFIED src/paa/api/app.py:155]`. A19d (`==`) SURVIVES: no test would catch a timing
  regression. Do **not** write a timing test (flaky by nature, implementation-detail); flagging is
  the right action. Optionally a conventions lock (grep-style, like `tests/conventions`) — P3, not
  recommended now.
- Exactness: A19e (`supplied.lower() != expected.lower()`) SURVIVES. The suite sends the right
  token and one wholly wrong one; a case-flipped or whitespace-padded token would be accepted by a
  normalising compare and nothing fails. Fix: P2-3 (kills A19e).
- `tests/api/test_auth.py:73-80`'s "every data-returning read route" parametrisation lists five
  by-id/memory paths and **omits `/tasks` and `/gates`** `[VERIFIED]`; only the new test in
  `test_listing.py` covers them. P3-4 (file outside this PR's write-set -> a NEED, not a finding
  against the PR).

### R-307-T008 [MINOR] The past-age pin depends on the wall clock behind a 1 s tolerance
- `now` is wall-clock in the route (`datetime.now(UTC)` at `listing.py:117`); `open_gate_view`
  accepts `now` but `list_open_gates` and the HTTP route expose no injection. FACT. Flakiness
  measured: over 120 requests the route-vs-test clock gap was median 3.79 ms, p99 10.69 ms, max
  10.94 ms — ~91× headroom on this host (INFERENCE: a loaded runner stretches it; the 3× real-worktree
  run showed no variance). Not a flake today; the bracket form removes the dependence at no cost.
- Fix: P2-4.

### R-307-T009 [MINOR] `requester` is served unredacted — the redaction test's docstring overclaims
- `test_secrets_in_goal_and_question_are_redacted` says "Every string the listings return goes
  through ``redact``". `requester=asserted` has no `redact` `[VERIFIED listing.py:61]`; a
  hand-written grant row with `"id": "ops sk-or-v1-abcdef0123456789"` is served verbatim
  (`'ops sk-or-v1-abcdef0123456789'` on the wire) — verified by P2-6 failing on the fixed code.
  The real writer redacts at write (`mandate.py:521-526`) so exposure is legacy/foreign rows
  (INFERENCE: low). Either `redact(asserted)` in the listing or narrow the docstring; the test
  sketch is ready either way.

### R-307-T010 [NIT, pre-existing, out of scope] A 401 carries no `WWW-Authenticate` header
- `resp.headers.get("www-authenticate")` -> `None` on both listings (P3-3 fails on the fixed
  code). RFC 7235 §3.1 says a 401 MUST send it. One `headers=` on the `HTTPException` + one test.
  Not this PR's regression — it touched the 401's *text*.

### R-307-T011 [NIT] Redaction covers one pattern
- Only `sk-…` is exercised; `redact`'s second pattern (`Bearer …`, `models/base.py:263-264`) and
  the `requester` field are not. P3-5.

### R-307-T012 [INFO — reconciled, no severity, excluded from the digest count] The rejected-gate test pins `TERMINAL_EVENTS`, not `listing.py`
- The implementer disclosed it; I confirm (A9 kills the cleared test only; the `types.py:671`
  break kills the rejected test, §7). Honest and correct — it is the behaviour that matters.

### R-307-T013 [NIT] "Combined phase+requester+basis" is not tested
- `test_phase_and_requester_filters_combine` is two filters; the basis test is `basis` alone
  (the implementer's `phase: "PLANNING"` negative is a second negative, still two filters). The
  spawn message's must-do "combined phase+requester+basis" has no test. P2-5 (kills A21; note the
  distractor design — my first draft's "negatives" matched a distractor row and passed wrongly).

### R-307-T014 [NIT] `_mandated` builds a partial grant payload
- Omits `identity_assurance`/`policy_version`/`policy_label`/`scope` and does not redact the id,
  unlike `granted_payload` `[VERIFIED mandate.py:508-528]`. It carries every key the listing
  reads, so it is a faithful *minimum*; fine. Two grants in one lineage need distinct
  `(attempt, discriminator)` (R-307-T002) — worth a comment on the helper.

### R-307-T015 [NIT] `basis` has no `max_length`, by design — and no test for the oversized spelling
- An oversized or padded `basis` is refused by enum validation (P3-2 passes on the fixed code:
  `"x"*257`, `"explicit "`, `" explicit"` -> 422). The brief's "symmetric … same validation" is met
  by a different mechanism (the implementer says so); nothing to change.

### R-307-T016 [NIT] Redundant assertion in the Rich gates pin
- `assert "worker: which region should the deploy target?" in gates_note` is implied by the
  stronger `f"{cid}  worker: …"` line. Delete or make it the age pin (P2-2).

## 5. Answers to the must-dos (the list in the spawn message)

| Must-do | Answer |
|---|---|
| Which of the 13 fail on main | **3** (summary, basis, over-long requester); **10** pin pre-existing behaviour (§2) |
| `limit` cap: 422 above/below bounds? exactly `limit` rows? | bounds: yes (`:430-437`, pre-existing test too). Exactly `limit` rows: **no, nowhere** — A1/A2/A3 survive. Sketches P1-1, P1-2 |
| Which grant's fields the listing reflects with two grants | no test; A4/A4b survive. Sketch P1-3; semantic conflict with the first-grant readers (R-307-T002) |
| `basis`: unknown → 422 not `[]` | yes, pinned (`nope`, `EXPLICIT`) |
| `basis`: combined phase+requester+basis | **not tested** — P2-5 |
| no mandate → `requester is None` / `basis is None` | `requester None` pinned (`tests/api/test_listing.py:406-414`). **`basis` is not a wire field at all** (`TaskSummaryView` has id/phase/goal/requester, `schemas.py:111-115`); a no-mandate row is excluded by both filters — pinned for `requester` (`:69`) and `basis` (`:493`, the "no mandate at all" row, checked at `:495-497`) |
| case sensitivity | `basis=EXPLICIT` → 422 pinned; `requester` case-sensitivity **not** pinned (P3-1 passes today: `Devansh` ≠ `devansh`, no substring) |
| unicode/oversized `requester`, `basis` | ASCII 256/257 pinned; unicode **not** pinned (P3-1: `"界"*256` → 200 — pydantic counts characters); `basis` oversized/padded → 422 (P3-2) |
| empty-list vs 404 | `200 []` on both routes (pre-existing `:69`; `basis=inferred` → `[]` at `:497`); a filter on an empty ledger and `/tasks/{id}` → 404 not pinned in one place (P3-6 passes) |
| cleared & rejected excluded | pinned (tests 1, 2) |
| future-dated clamp + `asked_at` | pinned exactly (test 3) |
| past age ≈ now − asked; how is "now" obtained | pinned (test 4); **wall-clock**, not injected; measured headroom 91× (R-307-T008) |
| redaction in goal AND question | pinned for `sk-…` only; `requester` unredacted (R-307-T009) |
| limit 1 and 500 | status codes pinned; row counts **not** (R-307-T001) |
| missing Authorization → 401 both; wrong token | both pinned (new test + pre-existing `:187-189`) |
| constant-time compare | FACT yes (`hmac.compare_digest`, `app.py:155`); no test catches a timing regression and none should (R-307-T007) |
| chat pins: whole id, not a prefix | yes — 4 assertions, each killed alone by its prefix revert (T1, P1, P2; the Rich tasks one by the main fail-before) |
| width sanity | **unpinned**, and not met in the worst case (R-307-T005) |

## 6. Missing edge cases — prioritised, with verified sketches

Every sketch below was executed in scratch: it **passes on the fixed source** unless marked
**FAILS TODAY**, and it **kills its target mutant** (the `K-` runs in my scratch log). Line-wrapped
here to the repo's 100 columns; the scratch originals ran unwrapped. Helpers for the API sketches:

```python
BASE = datetime(2026, 12, 25, 12, 0, 0, tzinfo=UTC)


async def _lineage(
    runtime: Any,
    *,
    at: datetime,
    parked: bool = False,
    grants: list[tuple[str, str]] | None = None,
) -> str:
    """A lineage stamped at ``at``; optional park and optional MANDATE_GRANTED rows.

    ``grants`` is ``[(requester, basis), ...]``, each 1 s apart AFTER the park, so the head's
    ``updated_at`` moves past the gate's ``asked_at``. Later grants ride ``attempt``: the store's
    idempotency key is (correlation_id, event_type, attempt, discriminator), and two grants with
    the default attempt=0 collide — the second is silently the incumbent.
    """
    cid = uuid.uuid4()
    await runtime.ledger.append(LedgerEvent.create(
        cid, EventType.TASK_REQUESTED, payload={"request": {"goal": f"goal {cid}"}}, recorded_at=at))
    if parked:
        await runtime.ledger.append(LedgerEvent.create(
            cid, EventType.AWAITING_HUMAN_ATTESTATION, agent_role="policy_risk",
            payload={"reason": f"confirm {cid}"}, recorded_at=at + timedelta(seconds=1)))
    for i, (requester, basis) in enumerate(grants or [], start=2):
        await runtime.ledger.append(LedgerEvent.create(
            cid, EventType.MANDATE_GRANTED, attempt=i - 2,
            payload={"v": 1, "session_id": None,
                     "requester_asserted": {"kind": "human", "id": requester}, "basis": basis},
            recorded_at=at + timedelta(seconds=i)))
    return str(cid)
```

### P1 — must add before the issue is closed

| Case | Sketch | Today | Kills |
|---|---|---|---|
| **P1-1** `/tasks?limit=n` returns exactly `n` newest rows; not padded | below | passes | A1, A2, A3 |
| **P1-2** `limit` caps *matched* rows, not scanned lineages | below | passes | A1, A2 |
| **P1-3** two grants: both filters + the row read the last one, as one unit | below | passes | A4, A4b |
| **P1-4** the open gate is the LAST attestation (text, role, `asked_at`, age) | below | passes | A15c |
| **P1-5** `/gates` order follows `asked_at`, not the head's `updated_at` | below | passes | A11b |
| **P1-6** a chat row is one line and carries no control bytes — Rich + plain | §R-307-T005 | **FAILS TODAY ×2** | needs a source fix |

```python
async def test_the_tasks_limit_returns_exactly_limit_newest_rows(client, runtime) -> None:
    """``limit`` on ``/tasks`` returns EXACTLY ``limit`` rows when more exist.

    The gates twin is pinned (limit=1 of two); the tasks one was not — the cap could be
    dropped, or off by one either way. Three rows so limit=2 sees a -1 error."""
    older = await _lineage(runtime, at=BASE)
    middle = await _lineage(runtime, at=BASE + timedelta(minutes=5))
    newer = await _lineage(runtime, at=BASE + timedelta(minutes=10))
    ids = lambda **p: [t["correlation_id"] for t in client.get("/tasks", params=p).json()]  # noqa: E731
    assert ids() == [newer, middle, older]
    assert ids(limit=1) == [newer]
    assert ids(limit=2) == [newer, middle]
    assert ids(limit=3) == [newer, middle, older]
    assert len(client.get("/tasks", params={"limit": 500}).json()) == 3  # not padded


async def test_the_limit_counts_matched_rows_not_scanned_lineages(client, runtime) -> None:
    """``limit`` bounds the rows that match the filters, never the scan."""
    alice_new = await _lineage(runtime, at=BASE + timedelta(minutes=9), grants=[("alice", "explicit")])
    await _lineage(runtime, at=BASE + timedelta(minutes=8), grants=[("bob", "implicit")])
    await _lineage(runtime, at=BASE + timedelta(minutes=7), grants=[("alice", "explicit")])
    await _lineage(runtime, at=BASE + timedelta(minutes=6), grants=[("bob", "implicit")])
    found = client.get("/tasks", params={"requester": "alice", "limit": 1}).json()
    assert [t["correlation_id"] for t in found] == [alice_new]


async def test_two_grants_the_listing_reads_the_last_one(client, runtime) -> None:
    """Both mandate filters and the row's ``requester`` read the LAST grant, as one unit —
    never one grant's requester paired with the other's basis."""
    cid = await _lineage(runtime, at=BASE, grants=[("alice", "explicit"), ("bob", "implicit")])
    (row,) = client.get("/tasks").json()
    assert (row["correlation_id"], row["requester"]) == (cid, "bob")
    ids = lambda **p: [t["correlation_id"] for t in client.get("/tasks", params=p).json()]  # noqa: E731
    assert ids(requester="bob") == [cid] and ids(requester="alice") == []
    assert ids(basis="implicit") == [cid] and ids(basis="explicit") == []
    assert ids(requester="bob", basis="implicit") == [cid]
    assert ids(requester="alice", basis="implicit") == [] and ids(requester="bob", basis="explicit") == []
    # Owner decision first (R-307-T002): if FIRST-grant-wins is chosen, flip every expectation
    # and make listing.py, runtime.py:1396-1410 and orchestrator.py:1733-1738 agree.


async def test_the_open_gate_is_the_last_attestation_not_an_answered_one(client, runtime) -> None:
    """After one cleared question and a second park, /gates shows the second — text AND stamp."""
    cid = uuid.uuid4()
    park = dict(agent_role="policy_risk", discriminator="q1", payload={"reason": "first question"})
    async def put(etype, recorded_at, **kw):
        await runtime.ledger.append(LedgerEvent.create(cid, etype, recorded_at=recorded_at, **kw))
    await put(EventType.TASK_REQUESTED, BASE, payload={"request": {"goal": "two questions"}})
    await put(EventType.AWAITING_HUMAN_ATTESTATION, BASE + timedelta(seconds=1), **park)
    await put(EventType.HUMAN_GATE_CLEARED, BASE + timedelta(seconds=2), agent_role="orchestrator",
              discriminator="q1",
              payload={"resume_phase": "PLANNING", "note": None, "gate": "q1", "gate_role": "policy_risk"})
    second_ask = BASE + timedelta(hours=2)
    await put(EventType.AWAITING_HUMAN_ATTESTATION, second_ask, agent_role="worker",
              discriminator="q2", payload={"question": "second question"})
    (gate,) = client.get("/gates").json()
    assert (gate["question"], gate["role"]) == ("second question", "worker")
    assert datetime.fromisoformat(gate["asked_at"]) == second_ask
    assert gate["age_seconds"] == pytest.approx((datetime.now(UTC) - second_ask).total_seconds(), abs=1.0)


async def test_gates_are_ordered_by_the_question_time_not_the_head_time(client, runtime) -> None:
    """Longest-waiting-first is a statement about the question: the sort follows ``asked_at``,
    which differs from the head's ``updated_at`` once a no-phase-change event lands after a park."""
    early_ask = await _lineage(runtime, at=BASE, parked=True)
    await runtime.ledger.append(LedgerEvent.create(  # the head moves to BASE+3h; still parked
        uuid.UUID(early_ask), EventType.MANDATE_GRANTED,
        payload={"v": 1, "session_id": None, "requester_asserted": {"kind": "human", "id": "late"},
                 "basis": "explicit"}, recorded_at=BASE + timedelta(hours=3)))
    later_ask = await _lineage(runtime, at=BASE + timedelta(hours=1), parked=True)
    gates = client.get("/gates").json()
    assert [g["correlation_id"] for g in gates] == [early_ask, later_ask]
    assert datetime.fromisoformat(gates[0]["asked_at"]) == BASE + timedelta(seconds=1)
```

**P1-6 (chat rows, FAILS TODAY on both surfaces — the improver needs a small source change:**
flatten `\n`/`\t` and control bytes in the row text before truncating, on both renderers; the
house `sanitize` keeps newlines by design so a row-specific flatten is needed).

```python
# tests/tui/test_plain.py
def test_plain_rows_are_one_line_each_and_carry_no_control_bytes(loop_thread) -> None:
    """Newline / ESC in a goal or requester never reach the operator's terminal as structure.
    ``Console(markup=False)`` auto-detects: in a piped session the raw bytes pass through."""
    forged = "ok\n▸ forged row  · requester nobody"
    chat = _open_work_chat(loop_thread, tasks=[
        SimpleNamespace(correlation_id=str(uuid.uuid4()), phase="PLANNING",
                        goal="ship \x1b[2J\x1b[1;1H it", requester=None),
        SimpleNamespace(correlation_id=str(uuid.uuid4()), phase="PLANNING", goal=forged, requester="dev\ransh")],
        gates=[])
    _drive(loop_thread, chat._show_open_tasks())
    out = _out(chat)
    assert "\x1b" not in out and "\r" not in out
    assert len(out.splitlines()) == 3  # header + exactly one line per task

# tests/tui/test_chat_app.py — same lineage shape, real ledger, run_test()
async def test_rich_rows_are_one_line_each(paa_home, db, ledger, tmp_path) -> None:
    cid = uuid.uuid4()
    await ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED,
        payload={"request": {"goal": "ok\n▸ forged row  · requester nobody"}}))
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/tasks")
        await pilot.pause()
        (note,) = [m for m in _system_messages(app.chat_screen) if m.startswith("open tasks")]
        assert len(note.split("\n")) == 2  # header + exactly one row  (3 lines today)
```

### P2 — should add

| Case | Sketch | Today | Kills |
|---|---|---|---|
| **P2-1** rows fit a 120-cell console with a max-length goal/question, the longest role, and a 256-char requester | below | **FAILS TODAY ×2** (gates 122; requester 368) | T5, T5b, P3, P4, P7 once fixed |
| **P2-2** Rich `/gates` shows `waiting <age>`; Rich `/tasks` shows `requester` | below | passes | T3, T4 |
| **P2-3** a case-flipped, padded or truncated token is refused; the right one is 200 | below | passes | A19e |
| **P2-4** bracket the route's clock: `before − asked ≤ age ≤ after − asked` (no `abs=`) | below | passes | A12, A14b (same as today, deterministic) |
| **P2-5** phase + requester + basis as one conjunction | below | passes | A21 |
| **P2-6** `requester` is redacted on the wire | below | **FAILS TODAY** | — (or narrow the docstring) |

```python
# --- P2-1 (plain; CONSOLE_CELLS = 120 is the console width the helpers already use) -------
def test_plain_gates_row_fits_a_standard_console(loop_thread) -> None:  # 122 cells today
    chat = _open_work_chat(loop_thread, tasks=[], gates=[SimpleNamespace(
        correlation_id=str(uuid.uuid4()), role="context_builder_planner",
        question="q" * 200, age_seconds=86_399.0)])
    _drive(loop_thread, chat._show_open_gates())
    rows = [ln for ln in _out(chat).splitlines() if "▸" in ln]
    assert len(_out(chat).splitlines()) == 2  # header + ONE row: no wrap
    assert cell_len(rows[0]) <= 120, (cell_len(rows[0]), rows[0][:50])   # cell_len already imported


def test_plain_a_long_requester_does_not_wrap_the_row(loop_thread) -> None:  # 368 cells today
    chat = _open_work_chat(loop_thread, tasks=[SimpleNamespace(
        correlation_id=str(uuid.uuid4()), phase="CREATED", goal="g", requester="r" * 256)], gates=[])
    _drive(loop_thread, chat._show_open_tasks())
    assert len(_out(chat).splitlines()) == 2
    (row,) = [ln for ln in _out(chat).splitlines() if "▸" in ln]
    assert cell_len(row) <= 120

# --- P2-2 (Rich) ---------------------------------------------------------------------------
    # gates: assert f"{cid}  worker: which region?  · waiting 2h" in gates_note
    # tasks: a lineage with MANDATE_GRANTED requester "devansh";
    #        assert f"{cid}  CREATED  owned  · requester devansh" in tasks_note

# --- P2-3 ----------------------------------------------------------------------------------
def test_a_case_mangled_token_is_refused(runtime) -> None:
    """The token is matched exactly: no case folding (it halves a urlsafe token's entropy), no trim."""
    app = create_app(runtime)
    token = app.state.api_token
    flipped = "".join(c.lower() if c.isupper() else c.upper() for c in token)
    assert flipped != token
    with TestClient(app) as c:
        for path in ("/tasks", "/gates"):
            assert c.get(path).status_code == 401
            for bad in (flipped, token + "  ", " " + token, token[:-1]):
                r = c.get(path, headers={"Authorization": f"Bearer {bad}"})
                assert r.status_code == 401, f"{path}: {bad!r} -> {r.status_code}"
            assert c.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 200

# --- P2-4 ----------------------------------------------------------------------------------
async def test_a_past_gate_age_lies_between_the_clock_readings_around_the_call(client, runtime) -> None:
    asked = datetime.now(UTC) - timedelta(hours=2)
    cid = await _lineage(runtime, at=asked - timedelta(seconds=1), parked=True)
    before = datetime.now(UTC)
    (gate,) = client.get("/gates").json()
    after = datetime.now(UTC)
    assert gate["correlation_id"] == cid
    assert (before - asked).total_seconds() <= gate["age_seconds"] <= (after - asked).total_seconds()

# --- P2-5 (distractors differ from the wanted row in TWO fields, so breaking any one filter
#     back to the wanted value matches nothing — a one-field distractor does not do that) -----
async def test_phase_requester_and_basis_combine_as_one_conjunction(client, runtime) -> None:
    want = await _lineage(runtime, at=BASE, parked=True, grants=[("devansh", "explicit")])
    await _lineage(runtime, at=BASE, parked=True, grants=[("someone", "implicit")])
    await _lineage(runtime, at=BASE, parked=False, grants=[("someone", "explicit")])
    await _lineage(runtime, at=BASE, parked=False, grants=[("devansh", "implicit")])
    await _lineage(runtime, at=BASE, parked=True)  # no mandate at all
    assert len(client.get("/tasks").json()) == 5
    hit = client.get("/tasks", params={"phase": "AWAITING_HUMAN", "requester": "devansh", "basis": "explicit"}).json()
    assert [t["correlation_id"] for t in hit] == [want]
    for broken in ({"phase": "CREATED", "requester": "devansh", "basis": "explicit"},
                   {"phase": "AWAITING_HUMAN", "requester": "someone", "basis": "explicit"},
                   {"phase": "AWAITING_HUMAN", "requester": "devansh", "basis": "implicit"}):
        assert client.get("/tasks", params=broken).json() == [], broken

# --- P2-6 ----------------------------------------------------------------------------------
async def test_requester_is_redacted_on_the_wire_like_goal_and_question(client, runtime) -> None:
    sk = "sk-or-v1-abcdef0123456789"
    cid = uuid.uuid4()
    await runtime.ledger.append(LedgerEvent.create(cid, EventType.TASK_REQUESTED, payload={"request": {"goal": "g"}}))
    await runtime.ledger.append(LedgerEvent.create(  # a legacy/foreign row: never redacted at write
        cid, EventType.MANDATE_GRANTED, payload={"v": 1, "session_id": None,
        "requester_asserted": {"kind": "human", "id": f"ops {sk}"}, "basis": "explicit"}))
    assert sk not in client.get("/tasks").json()[0]["requester"]
```

### P3 — nice to have (all pass on the fixed code unless marked)

| Case | Sketch | Note |
|---|---|---|
| P3-1 unicode `requester` bounds; exact, case-sensitive matching; `requester=""` | `params={"requester": "界" * 256}` → 200; `"Devansh"` matches, `"devansh"`/`"Dev"`/`"Devansh "` → `[]`; `""` → `200 []` | pins the undocumented empty-string semantic the implementer noted; flip to 422 if `min_length=1` is ever added |
| P3-2 `basis` spellings | `["EXPLICIT", "explicit ", " explicit", "x" * 257, "Explicit", "explicit,implicit"]` → 422 each | closes enum boundary |
| P3-3 401 carries `WWW-Authenticate: Bearer` | **FAILS TODAY** | pre-existing, R-307-T010 |
| P3-4 add `/tasks`, `/gates` to `test_auth.py`'s parametrisation | NEED (file outside write-set) | R-307-T007 |
| P3-5 `Bearer …` secret in goal/question | reuse test 5 with a `Bearer AAAAAAAAAAAAAAAA` value | R-307-T011 |
| P3-6 empty ledger → `200 []` both routes; `/tasks/{uuid4()}` → 404 | — | pins empty-vs-404 in one place |
| P3-7 no-mandate row excluded by both filters; `"basis" not in row` | — | states that `basis` is not a wire field |
| P3-8 wide chars cut on a cell boundary | goal `"界" * 200` → 19 chars + `…`, `cell_len ≤ 120` | plain, kills P7 |

## 7. Claims audit (implementer report §6/§7/§8 — test claims only)

| Claim | Verdict |
|---|---|
| "added 13 … strengthened 2" | **verified** — 13 tests; 4 assertions in 3 TUI tests |
| "every behaviour pinned with a recorded failing break (18 + 4 deliberate breaks)" | **verified in substance**: the code reviewer reproduced 21/22; I reproduced the one I checked (the `types.py:671` break fails `test_a_rejected_gate_leaves_the_gate_listing` on its `/tasks` half — a `BLOCKED` row came back) and the chat gates break (T1). The breaks are mutations of the fixed code, so they do not say what the PR changed; my pre-fix run does (§2: 3 of 13 fail on main) |
| "breaking `listing.py:120` did not fail [the rejected-gate test]" | **verified** (A9 kills the cleared test only) |
| "the last one wins for both filters" (two grants) | **unpinned** (R-307-T002); and the claim omits that two default-key grants collide in the store |
| "`?requester=` (empty) … matches nothing" | **verified** (P3-1) |
| "`?basis=EXPLICIT` → 422 … pinned" | **verified** |
| "the preview gives 20 back, so the line keeps its width (≈95 cells)" | **only for typical values** — 122 cells with the longest role (over 120; was 119), and the requester suffix is unbounded (R-307-T005) |
| "ruff 0 … on the touched files" | **verified** on the three test files |
| `test_auth.py:66` docstring stale; its parametrisation omits the two listings | **verified** (R-307-T007) |

## 8. Long-run test (independent) and dimensions

- **Source:** the tests drive the real ledger/runtime; nothing mocks the unit under test. The TUI fakes sit exactly on the `open_tasks`/`open_gates` seam.
- **Load:** `limit`'s row-count contract is the load-bearing one and is unpinned (R-307-T001); P1-1/P1-2 pin it, including "matched, not scanned".
- **Hostile:** covered for the HTTP edge (422 on unknown enum, bounds, non-int, 257 chars) and **not** for the chat rows (newline, ESC, CR — broken today, R-307-T005); the token's exactness is unpinned (R-307-T007).
- **Operability:** the 401 text and the empty-`requester` semantic are pre-existing; no test would notice a change to either (P3-1 would pin the latter).
- **Reversal:** revert `0328a1cc` alone -> nothing fails (it is the tests); revert `listing.py`/`app.py` -> 3 API tests fail; revert `cc7a590e` -> 3 TUI tests fail (§2). The 10 pre-existing pins fail on no revert — by design, but it means the "close" is only as durable as their mutants' kill list (§3), which has 11 survivors.
- Regression/compat, concurrency, performance, migration: no test concern beyond the above (the filters are Python-side comparisons — no SQL, no LIKE surface; FACT `listing.py:44-55`).

## 9. What could not be verified

- A real pty/pipe for the control-byte finding (forced Rich modes on `StringIO`; INFERENCE that
  `isatty` maps to them). UNVERIFIED on hardware.
- Any timing property of `compare_digest` vs `==` (not attempted; deliberately not a test).
- PostgreSQL: everything ran on SQLite. The filters are Python-side, so no backend dependence is
  expected for them; `open_correlations`' `ORDER BY updated_at` on Postgres was not exercised. UNVERIFIED.
- The implementer's remaining 17 recorded breaks were not re-run one by one (the code reviewer did;
  I ran 33 of my own, which cover the same lines plus the survivors).
- The code reviewer's report was not read (blind-first); G21/G24 were taken from the spawn text and
  reproduced independently.

### 9b. Out-of-scope findings (source or files outside this PR's test set — not findings against the PR)

1. **401 without `WWW-Authenticate`** on every private route (`app.py:156-163` raises a bare
   `HTTPException(401)`); RFC 7235 §3.1. Pre-existing. (R-307-T010.)
2. **First- vs last-grant asymmetry**: `runtime.py:1396-1410` and `orchestrator.py:1733-1738` seed from
   the FIRST `MANDATE_GRANTED`; `listing.py:48-51` reads the LAST. An owner decision is needed on which
   is the contract before P1-3 is written either way. (R-307-T002.)
3. **`tests/api/test_auth.py`**: the parametrisation at `:73-80` omits `/tasks` and `/gates`, and the
   `test_health_stays_open_without_the_token` docstring (`:65-68`, "Read-only routes do not carry the
   dependency") is true only of `/health`. The implementer noted both; confirmed. A NEED for the
   owner of that file. (R-307-T007.)
4. **`TerminalSanitizer` retains newlines by design** (`render.py:53-54`, `:91`), so every caller that
   renders untrusted free text as a single line must flatten newlines itself; `_note`/`system_line`
   callers that do not are exposed to the same forged-line shape as R-307-T005. **UNVERIFIED** which
   other callers exist (only the two listing rows were probed).
5. **Gates row width**: with the longest role the `/gates` chat row is 122 cells (> a 120-col
   console; the pre-PR worst case was 119). A 32-cell question cut would restore the pre-PR
   worst case, and the requester suffix needs a bound. (R-307-T005 / P2-1.)

## 10. Scratch

- Created: `/tmp/trev-307/pre` (`git -C /home/z/projects/PAA/wt/fix-307-listing-surface worktree add
  --detach /tmp/trev-307/pre origin/main`), its venv, and under `/tmp/trev-307/` only: `mutate.py`
  (the mutation driver), `orig/` (pristine copies), `width_probe*.py`, `control_probe*.py`,
  `run{1,2,3}.txt`, `clock_gaps.txt`, and the two scratch-only test files inside the worktree
  (`tests/api/test_trev307_sketch.py`, `tests/tui/test_trev307_sketch.py`).
- Removed after the evidence was captured: `git -C /home/z/projects/PAA/wt/fix-307-listing-surface
  worktree remove --force /tmp/trev-307/pre` -> exit 0; `rm -rf /tmp/trev-307` -> exit 0;
  `ls /tmp/trev-307` -> "No such file or directory"; `git worktree list | grep -c trev-307` -> 0.
- The real worktree before and after: `git status --short` -> empty; HEAD `bf432a3c`; branch
  `fix/307-listing-surface`. The three read-only runs used `PYTHONDONTWRITEBYTECODE=1` and
  `-p no:cacheprovider` so no `__pycache__`/`.pytest_cache` was written there.
- Files I created outside `/tmp/trev-307/`: this report only. No `gh`, no state-changing git command
  in the real worktree's checkout (the two `worktree` commands touch only `.git/worktrees`).
