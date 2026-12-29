<!-- ORCH-DIGEST:START -->
agent: W1-DREV-307 | role: REV (delta, read-only) | task: W1-DREV-307 | issue: #307
status: DONE (PARTIAL on one must-do: see "branch moved" below — the four SHAs in my spawn were reviewed, plus the fifth commit the branch gained during the review)
code_commits: none | reviewed: fix/307-listing-surface, IMPROVE_BASE bf432a3c (4762f551^) -> HEAD **b7d43cad** (five improvement commits: 4762f551, 32bb588c, 29e25a18, c716f673, **b7d43cad**; my spawn named four and HEAD c716f673 — the branch moved under me, b7d43cad is docs-only, 5 files)
files_changed: 11 source/test/docs + README (4762f551^..HEAD: app.py, listing.py, schemas.py, chat/app.py, chat/plain.py, test_listing.py, test_chat_app.py, test_plain.py, CHANGELOG.md, api-reference.md, chat.md; b7d43cad adds 4 docs/Audit files)
tests: added 15 (api 21->32 incl. 1 parametrized x2; chat_app 87->88; plain 58->61), changed 5; scoped run: 3x `pytest tests/api/test_listing.py tests/tui/test_chat_app.py tests/tui/test_plain.py` -> 181 passed each; 1x `pytest tests/api tests/tui -p no:cacheprovider` -> 674 passed, 2 skipped, 1 xfailed; conventions: **c716f673 -> 1 FAILED (docs lock), 276 passed; BASE -> 11/11 green; b7d43cad -> 277 passed**; ruff 0 (whole tree); mypy src 0 (337 files); `scripts/status.py --check` OK (11,765 collected)
findings: BLOCKER 0 at b7d43cad | MAJOR 1 | MINOR 6 | NIT 4   (at c716f673 alone: BLOCKER 1 — the docs lock was red; repaired by b7d43cad)
verdict: APPROVE-WITH-CHANGES (DO NOW: R-307-D001, D002 with D003, D005; everything else DO LATER)
ownership_violations: none by me. Improver: `src/paa/api/schemas.py` and `docs/Audit/*` are outside the W1-IMPL-307 ownership; docs/Audit is reported as an ORCH follow-up [UNVERIFIED — ownership/W1.tsv has no IMPR-307 row and the W1-IMPR-307 brief is not on disk]
deferred_dependencies: none new. Existing DEFERRED reasons are real (dashboard table; `/health` M8 is an operator decision; `_mandated` NIT) — D007 notes the improvement added two hand-rolled payloads while deferring that NIT
out_of_scope_findings: 6 (§6)
least_confident_about: the harm weight of D002 — 34 Audit anchors moved one line by the PR and never re-read; most were already imprecise at BASE, so the practical damage is small, but the improver's §9 claim that "the Audit citations now name where the code lives today" is false for all 34
confidence: high on the source half (every FIXED verified by mutation in a scratch; 300k-case fuzz; first-grant contract read at all three sites); medium on the docs half (the silent-shift count comes from one script comparing cited-line content at BASE vs HEAD; I spot-read 9 of the 34 and all 21 re-pointed ones)
<!-- ORCH-DIGEST:END -->

# W1-DREV-307 — delta review of the #307 improvement commits

Labels: **FACT** = read or run in this session (path:line or command); **INFERENCE** = my reading of intent or of code I did not run; **UNVERIFIED** = claimed, not checked.

## 0. Method and scope
- Read in order: W-DELTA-COMMON, W-REVIEW-COMMON, STANDING-ORDERS, REPORT-TEMPLATES, AGENTS.md, W1-IMPL-307 (the TASK brief). Blind pass on `git diff 4762f551^..HEAD -- . ':!README.md'` and the changed code in context BEFORE opening W1-IMPR-307; then W1-REV-307 and W1-TREV-307 (findings sections), then the improver's report and the implementer's §10.
- **The branch moved during the review.** My spawn named four commits and HEAD `c716f673`. While I was working, `b7d43cad` ("re-point 21 citations the #307 line shifts landed on blanks") landed at 20:40. It is docs-only (`git diff --stat c716f673..b7d43cad` = 5 markdown files). Everything source-dependent below holds for both (the source is byte-identical); everything docs-dependent is reported at BOTH revisions.
- Scratch: `/tmp/drev-307` and `/tmp/drev-307-mut` (`git worktree add --detach`), both removed at the end; the real worktree was never edited (`git status --short` empty before and after). Source imports were forced to the scratch with `PYTHONPATH`; the mutation harness is the proof it took (every mutation changed test outcomes).
- One honesty note: my first fuzz and ESC probes were launched with `python -I`, which ignores `PYTHONPATH`, so they executed the real worktree's source — at the same commit as the scratch, read-only. I re-ran the targeted probes with `-P` against the scratch and got identical results; the 300k fuzz was run before and after with identical outcome (0 leaks / 0 overshoot).

## 1. Headline: the improvement broke the docs lock, and a fifth commit repaired the visible half
**FACT** `pytest tests/conventions/test_docs_references.py -p no:cacheprovider` in the scratch:
- at IMPROVE_BASE `bf432a3c`: **11 passed**.
- at `c716f673` (the HEAD my spawn named): **FAILED** `test_every_referenced_line_is_not_blank`; whole conventions dir **1 failed, 276 passed**. 20 citing lines across 5 documents now cite a blank line; **zero** of them fail at BASE.
- at `b7d43cad`: whole conventions dir **277 passed** (310 s). The improver's claim "277 passed at b7d43cad" is TRUE. The improver's own text also admits the run at `c716f673` FAILED (§6, §10) — so the four SHAs in my spawn are **not mergeable on their own**; `b7d43cad` is required.

Two causes, both in the improvement's source commits: `from paa.tui.chat.plain import listing_row` at `chat/app.py:87` and `from rich.cells import cell_len` at `chat/plain.py:45` each add a line above hundreds of lines that the documentation cites; and the `MandateRequestBody` docstring grew by one line (`schemas.py` 382→383). The improver knew the rule — `plain.py:1218-1219` carries the comment "Appended at EOF — … an in-place `__all__` insert would shift every `path:line` doc anchor below it" — and applied it to `__all__` but not to the two imports.

## 2. The first-grant contract — it holds
**FACT**, read at every site:
- `runtime.py:1391-1410` `_recorded_mandate_pipelines`: iterates `read_correlation`, `continue`s past non-grants, **returns at the first `MANDATE_GRANTED`**.
- `orchestrator.py:1717-1740` `_dispatch_mandate_seed`: same shape, `break` at the first grant (line 1738), cached per correlation.
- `mandate.py:675-700` `head_mandate_summary`: `for event in events: … return` at the first grant (the `paa ledger` line).
- `listing.py:56-62` now takes the first grant (`break` at 62) — the same event the dispatch enforces. With two grants the listing can no longer advertise a requester/basis the dispatch is not running under.

Other consumers of a lineage's grant, checked for disagreement (all FACT):
- `ledger/replay.py:414, 627`: `MANDATE_GRANTED` is `_NO_PHASE_CHANGE` — the projection stores **no** mandate state, so there is no second "last grant" reader to drift from.
- `cli/main.py:1029-1035` `count_bases`: counts **every** grant over `events_since` — a tally, not a head; not a per-lineage semantic.
- `report/model.py:576, 777` and `cli/thread.py:146-149`: read a `ThreadRecord.mandate` dict (a thread's own record), not lineage events.
- `tui/runner.py` (dashboard) reads no grant at all (grep `requester` → one comment); `tui/chat/wiring.py:406,417` call `list_open_tasks`/`list_open_gates`; `tui/runner.py:408` calls `open_gate_view`. So every surface that shows requester/basis goes through the one function.

**Verdict: the listing agrees with every other consumer.** The improver's root-cause claim (§3.1 of its report) is TRUE. Production exposure to first-vs-last is nil today — each real writer emits one grant per lineage (`orchestrator.py:497-505`, `cli/coder.py:347-366` on a fresh lineage, `thread/engine.py:820`) [INFERENCE — I did not read `thread/engine.py`'s lineage minting]; the alignment is defensive and correct.

## 3. FIXED dispositions — verified by mutation (scratch, `b7d43cad` source = `c716f673` source)

| Finding (TREV/REV) | Disposition claimed | Mutation I applied | Result | Judgement |
|---|---|---|---|---|
| T001 cap unpinned (R-307-003) | FIXED | M1a cap deleted; M1b `>=`→`>`; M1d `limit+1` | `test_the_tasks_limit_returns_exactly_limit_newest_rows` **FAILS** all three | **FIXED** for the cap |
| T001 "matched, not scanned" | FIXED (twin) | M1c' `limit` moved onto the scan (`open_task_correlations(limit=limit…)`) | both limit tests **PASS** | **NOT pinned** → R-307-D004 |
| T002 which grant | FIXED | M2a `break` removed (→ last grant) | `test_two_grants_the_listing_reads_the_grant_in_force` **FAILS** both params | **FIXED** |
| T004 `/gates` sort (MINOR in TREV) | FIXED | M3a `gates.sort(...)` **deleted**; M3b `reverse=True` | **PASSES under both**; M3c reversed-after-sort FAILS | **FIXED is FALSE** → R-307-D001 |
| T003 last attestation | FIXED | M4a `last = asked[0]` | `test_the_open_gate_is_the_last_attestation…` **FAILS** | **FIXED** |
| T005 chat rows (flatten) | FIXED | M5a flatten → identity; M5b C1/2028/2029 left; M5c 2028/2029 left; M5d tab/CR left; M5f CSI `\x9b` left; M6d/M6e renderer bypassed | `test_plain_rows_are_one_line…` and/or `test_rich_rows…` **FAIL** each | **FIXED** (NUL unpinned → D009) |
| T005 chat width | FIXED | M6a `width` ignored; M6c 32→40 | the width tests **FAIL** | **FIXED** (final cut unpinned → D008) |
| T009 requester/role redaction | FIXED | M7a raw requester; M7b raw role | `test_requester_and_role_are_redacted…` **FAILS** both | **FIXED** |
| T010/T007 `WWW-Authenticate` | FIXED | M8a `headers=` removed | `test_a_case_mangled_token_is_refused` **FAILS** | **FIXED** |
| R-307-004 `id` ≤ 256 | FIXED | M9a `max_length` removed | `test_a_filed_requester_id_is_always_selectable` **FAILS** | **FIXED** |
| R-307-001 `policy_version` sha256 | FIXED | — | `mandate.py:526` `"policy_version": self.policy_version.sha256`; `:583-584` `hexdigest()` | **TRUE** |
| R-307-005 OpenAPI pages open | FIXED | — | `app.py:134-139` `FastAPI(title=…, version=…, summary=…)` — no `docs_url=None` | **TRUE** |
| R-307-006 CHANGELOG | FIXED | — | the four fields listed are exactly the four `redact(...)` calls (`listing.py:71,72,121,122`) | **TRUE** |
| R-307-002 api-reference `/health` | FIXED | — | at `c716f673` `schemas.py:195` was **blank** (class is at 196); corrected in `b7d43cad` | **TRUE only from b7d43cad** |
| api-reference schemas citations | "13 re-pointed, each model's class line" | — | `:62, :90, :112, :119, :135, :185, :196` are the `class` lines; `:144` is `SignalResponse`'s first field; `:53` is `MandateRequestBody`'s first field | **TRUE** |
| TREV's 21 blank re-pointed in b7d43cad | "read at the line" | — | all 9 chat/plain and 8 schemas targets I read are the code the sentence names (`app.py:1152-1157` cancel handler, `:903` `_scan_session_turns`, `:2215-2218` `action_quit`, `:141` `_RESUME_WINDOW`, `plain.py:498-510`, `:622-662`) | **TRUE** |

## 4. Findings

### R-307-D001 [MINOR — but the FIXED disposition is FALSE; the orchestrator's brief counted this among "the 4 MAJORs"] The `/gates` sort pin cannot fail
- **Location** `tests/api/test_listing.py:742` `test_gates_are_ordered_by_the_question_time_not_the_head_time`; code `listing.py:146`.
- **Evidence** FACT: the test stamps all three lineages at `BASE` and asserts `{asked_at} == {BASE+1s}` — every key ties. With every key equal, the stable sort is a no-op, and the expected list `[lower_id, early, late]` **is** the scan order (`open_task_correlations` default: `updated_at ASC, correlation_id ASC`; `late`'s head is `BASE+3h`). `M3a` sort deleted → PASS; `M3b` `reverse=True` (stable) → PASS. The TREV's own P1-5 sketch stamped the second lineage at `BASE + 1h`, so its scan order `[later, early]` differed from its asked order `[early, later]`; the committed test stamped it at `BASE` and dropped the discrimination.
- **The code is right** FACT: a discriminating scenario (A asked `BASE+1s`, grant at `BASE+3h`; B asked `BASE+2h`) run on the HEAD code → scan `[B, A]`, `/gates` returns `[A, B]` ("A asks", "B asks").
- **Why it matters**: TREV's A11b ("sort deleted") is the named survivor; it still survives. A regression that drops the sort would serve gates in head order — the operator-critical "longest-waiting first" claim (`listing.py:129`) — unnoticed.
- **Fix (DO NOW, ~3 lines)**: stamp the `late` lineage's park at a different `asked_at` than the other two (e.g. `late` asked at `BASE+1h`, parked then; grant at `BASE+3h`), and drop the equal-`asked_at` assertion; keep the two equal-key rows for the tie-break claim. Verify with `M3a`.

### R-307-D002 [MAJOR] 34 documentation anchors moved one line by the improvement and never re-read; the improver's §9 claim is false for them
- **Location**: `src/paa/tui/chat/app.py:87`, `src/paa/tui/chat/plain.py:45` (cause). Targets: 31 citations into `chat/app.py` and 3 into `chat/plain.py`, carried by 27 document lines: `docs/Audit/FINDINGS_REGISTER.md` (:131, :132, :285, :288, :290), `docs/Audit/agent-18-chat-tui.md` (:52-54, :56, :126-128, :172, :227-228, :241, :270, :284-285, :320), `docs/Audit/agent-20-performance.md` (:72, :89, :111, :153, :251), `docs/modules/console.md` (:9, :53 — already pointing at the wrong code on main per the improver's §7.2).
- **Evidence** FACT: a script over `paa.docsgraph.all_references` at `b7d43cad` compared each cited target's line content at BASE vs HEAD and excluded every citation whose citing doc line the improvement edited. Result: **34 citations whose target content changed and whose document was not touched, and all 34 are a pure +1 shift** (HEAD line N == BASE line N−1) — i.e. exactly the PR's two import lines. Unchanged between `c716f673` and `b7d43cad`: the fifth commit fixed only the 21 that landed on blanks. The lock passes because the new lines are non-blank — the blind spot AGENTS.md names ("wrong without being broken").
- **Honest weight**: most of the 34 were already imprecise at BASE (e.g. `FINDINGS_REGISTER.md:132` cites `app.py:777-832` for `switch_session`, which is not inside the range at BASE either). The PR did not create that rot; it silently moved every one of those pointers by one without reading them, and the improver's §9 says the Audit citations "now name where the code lives today" — true for the 21, false for these 34.
- **Fix (DO NOW)**: see D003 — make both import edits line-neutral, which restores all 34 to their BASE targets with no doc edit, then re-read the ~8 of the 21 whose targets sit in the shifted regions. If the orchestrator keeps `render.py` frozen this PR, the alternative is to re-read the 34 as `b7d43cad` did the 21.

### R-307-D003 [MINOR — DO NOW with D002] The row shaper's home: `chat/render.py`, not `chat/plain.py` EOF — and the choice is what moved the anchors
- **Evidence** FACT: at BASE `chat/app.py` imported nothing from `chat/plain.py`; HEAD adds `from paa.tui.chat.plain import listing_row` (`app.py:87`) — the first front-end→front-end edge. `render.py` is the module both surfaces already take their display helpers from (`app.py:88` `from paa.tui.chat.render import TerminalSanitizer, tools_note, truncate_cells`; `plain.py:62` the same, multi-line), and it **already imports** `from rich.cells import cell_len, set_cell_size` (`render.py:23`) — so `listing_row`, `_one_line` and `LISTING_TEXT_WIDTH` at `render.py` EOF need no new import there, and both importers can be extended **in place** (no new line), which is exactly what D002 needs. `render.py:265-268` already documents its own append-at-EOF idiom.
- **The improver's stated reason** ("outside the write-set … Moving it is a one-line change") is real for the first half — `render.py` is outside the #307 ownership — and wrong on the cost: the move touches three files (shaper + two importers) and removes a layering inversion.
- **Judgement asked by the brief**: a maintainability defect to fix **before merge**, not a follow-up — because the location is the root cause of D002 (a shaper in `render.py` needs no `rich.cells` import in `plain.py`, and `app.py` extends line 88 instead of adding one). If ownership forbids it this PR, it is a one-hand-off NEED to `render.py`'s owner, and D002 must then be repaired by re-reading.

### R-307-D004 [MINOR] The "matched, not scanned" twin is vacuous
- **Location** `tests/api/test_listing.py:622` `test_the_limit_counts_matched_rows_not_scanned_lineages`.
- **Evidence** FACT: M1c' (`limit` moved onto the scan) → **2 passed**. The newest lineage is itself an `alice` row, so a scan-limited read returns the same single row. The TREV's P1-2 sketch has the same shape and was copied verbatim. The improver's commit message and §8 ("pinned 'matched, not scanned'") are unsupported.
- **Fix**: make the newest lineage a non-match (`bob` at `BASE+9m`, `alice` at `BASE+8m`) so a scan-limited `limit=1` returns `[]`.

### R-307-D005 [MINOR] A `# type: ignore` was added — and it is unused
- **Location** `tests/tui/test_plain.py:1644` `chat._wiring = _OpenWorkWiring(  # type: ignore[method-assign]`.
- **Evidence** FACT: `git diff 4762f551^..HEAD -- tests | grep '^+.*type: ignore'` → exactly this line (`test_plain.py` 10→11). Standing orders: "No `# noqa`, no `# type: ignore`, no `cast`"; AGENTS.md: an unused directive "is deleted, not silenced". mypy under the project config on the three touched test files: `tests/tui/test_plain.py:1644: error: Unused "type: ignore" comment`. The test builds `PlainChat(_OpenWorkWiring([], []), …)` and then swaps the wiring; the file's own `_open_work_chat(loop, tasks, gates)` helper (`:1444-1449`) already builds exactly this chat with a 120-cell console and no ignore.
- **Fix (DO NOW, trivial)**: use `_open_work_chat(loop_thread, tasks=[…], gates=[…])`; delete the ignore.

### R-307-D006 [MINOR] At narrow console widths the plain surface now prints a **prefix** of the id
- **Location** `src/paa/tui/chat/plain.py:1216` (the final `truncate_cells(row, width)`); contradicts `docs/modules/chat.md:62` ("The id is printed whole because every gate door parses a full UUID; a prefix is not something an operator can act on") and the test docstring `tests/tui/test_plain.py:1663` ("the id and label are fixed").
- **Evidence** FACT: real `PlainChat._show_open_tasks/_show_open_gates` with a 40-cell console → rows `▸ 2d067e04-9005-459b-9982-9379a895fd6…` (40 cells): the id's last character is gone and phase, preview and note are all dropped. At 120 → 120 and 114 cells; at 80 (Rich's non-terminal default) the note is dropped but the id is whole.
- **Fix**: never cut `▸ {cid}`; when `width` < `cell_len(indent + "▸ " + cid)` return the uncut row (Rich wraps it — the lesser evil against an unusable prefix), and reword `chat.md:62-64`.

### R-307-D007 [NIT] Two more hand-rolled grant payloads, written while R-307-007/T014 was deferred
- `test_gates_are_ordered…` writes `{"v": 1, "session_id": None, "basis": "explicit"}` (no requester, scope or policy_version; `_lineage(grants=[…])` was available two helpers up); `test_rich_rows_are_one_flattened_bounded_line_each` writes a full-ish payload by hand. The one in `test_requester_and_role_are_redacted…` is deliberate (a foreign row that bypasses the emitter's redaction — its docstring says so). Fix: use the real emitter in the sort test.

### R-307-D008 [NIT] The final cut is untested
- Deleting `return truncate_cells(row, width) if … else row` → `return row` (M6b) leaves both width tests green (they use 120 and 60, both ≥ the head). Only my fuzz (widths 1–200) and the instrumented 40-cell run exercised it. Add a `width=40` case to `test_listing_row_keeps_the_note_and_never_exceeds_the_width` — and settle D006 at the same time.

### R-307-D009 [NIT] NUL is flattened but not pinned
- M5e (NUL excluded from `_FLATTEN`) passes all three chat tests; no row test feeds `\x00`. Add it to the hostile goal in `test_plain_rows_are_one_line_each_and_carry_no_control_bytes`.

### R-307-D010 [MINOR] The rewritten `requester` line has no `str()` — a foreign non-string id still 500s the whole route
- **Location** `src/paa/api/listing.py:72` `requester=redact(asserted) if asserted is not None else None` (line 71 wraps `goal` in `str()`).
- **Evidence** FACT: a lineage whose grant payload carries `"requester_asserted": {"id": 123}` (also dict, list, bool) → `GET /tasks` raises `TypeError: expected string or bytes-like object, got 'int'` at `listing.py:72` via `models/base.py:317`; one such row fails the route for every caller. **Pre-existing**: the same four inputs fail at BASE (there pydantic raises instead) — the improvement did not make it worse, but it rewrote this line for "a legacy or foreign row" and left that hole. Fix: `redact(str(asserted))`.

## 5. Hostile-input probes on the chat surfaces (the brief's must-do)
All FACT, on the HEAD shaper:
- **Targeted** (27 inputs × widths 0,1,2,5,40,80,120): NUL, C1 CSI `\x9b`, ESC-CSI, OSC-BEL, OSC-ST, DCS, U+2028/U+2029, VT/FF/NEL/DEL, FS/GS/RS, bidi RLO, ZWSP, ZWJ emoji, combining marks (incl. orphan), VS16, wide CJK, tab/CR/LF, fullwidth, OSC-52, dangling ESC — **no control byte survives, no row overflows**.
- **Randomised**: 300,000 rows over an alphabet of C0/C1/bidi/zero-width/combining/wide/emoji/variation-selector/ASCII characters, widths 0–200 — **0 leaks, 0 overshoot**. (An earlier run injected U+2028 into the `sep` *parameter*, which both callers fix as a constant — a probe artefact, not a finding.)
- **Piped plain session**: zero ESC bytes; the input's `\x1b[2J`, `\x1b]0;pwn\x07` and `\x9b31m` appear only as literal text (`ship  [2J ]0;pwn  31m`); 7 physical lines for 2 tasks + 2 gates + 2 headers. **Terminal console**: the only escapes are Rich's own SGR (`\x1b[2m`, `\x1b[0m`); none from ledger text. (Rich 15.0.0 under `TERM=dumb` + `force_terminal` falls back to 80 columns — a sandbox artefact; the first probe's "width=120/40" labels were therefore both 80, and I re-measured the widths through the real `PlainChat` path instead.)
- **Rich surface**: `widgets.py:586` renders `Text(text)` (no markup) and wraps at the widget's own width. Maximal rows: task **124 cells** (phase 14 + two 32-cell fields), gate 114 — so **yes, the Rich surface can exceed 120 cells** and relies on the stream's wrap, by the improver's documented design (§3.3); the "one line" claim there is about `\n` count, not on-screen lines. The plain surface never exceeds the console width.
- **Combining / wide / cell boundaries**: `truncate_cells` → Rich `set_cell_size`; the width test pins `界×15 + …` (a wide char is never split).
- **Zero-width payloads** pass through unbounded in characters (10,000 ZWSP → a 20,047-char row of 47 cells): no layout effect, not flattened — same as the house `TerminalSanitizer`.
- **Performance** (linear, ~1.5 µs/char in this loaded sandbox): 10k-char goal → 8–16 ms per row; 100k → 70–146 ms. With the 20-row chat cap a 100k-char goal costs ≤3 s. `TaskRequestBody.goal` is unbounded at the API edge (`schemas.py:65`) — pre-existing, out of scope (O1).
- **§7.6 of the improver's report** (a hostile lineage present before mount "drops #msg-stream"): **not reproduced** in six variants at `b7d43cad` (benign control, hostile goal + gate, LF only, ESC/tab/CR, U+2028 ×2) — screen mounted, `#msg-stream` present, `/tasks` note one line each. The "land after setup" test design is realistic regardless; the claimed cause is UNVERIFIED.

## 6. DEFERRED items and out-of-scope
- **Dashboard open-task table** (implementer §10.1): reason REAL. FACT: `tui/runner.py:102` `_gather_rows` builds `CorrelationRow`s with `modality`, `attempts`, `tokens_consumed` which `tui/dashboard.py:149-155` renders; `TaskSummaryView` has none of them. The brief itself pre-authorised "DEFER with evidence" above 1 file / 60 lines; the dashboard never reads the grant, so it cannot disagree with D002's contract. No operator decision needed.
- **`/health` M8**: brief §5 "do NOT change its behaviour (owner decision M8 open)" — an operator decision covers it; the improvement did not touch the handler (`app.py:169-207`), and the Security note is in the CHANGELOG.
- **R-307-007/T014 `_mandated` hand-rolled payload**: NIT deferral is acceptable; the reason ("not ≤5 lines") is weak (`_lineage` does the conversion in six) but NITs may be deferred — see D007 for what the improvement added meanwhile.
- Out of scope: **O1** `goal` unbounded at the API edge (above). **O2** `RequesterAsserted.id` has no length bound (`mandate.py:156-164`); the ambient (`{channel}:{sender}`, `ambient/producer.py:142`), thread (`thread/engine.py:820`) and attest (`attest/bundle.py:1135`) surfaces file ids the 256-bound filter cannot select — the API-edge bound is honest about its scope ("this edge"). **O3** `docs/modules/console.md:9, :53` cite `chat/app.py:263-269/281/565` — pre-existing rot (the improver reports it). **O4** `tests/tui/test_plain.py:1581` carries a pre-existing unused `type: ignore[attr-defined]`. **O5** no `W1-IMPR-307` row in `ownership/W1.tsv`; `schemas.py` and `docs/Audit/*` edits rest on the improvement brief / an ORCH follow-up I cannot read. **O6** `LedgerStore.open_correlations(limit=None)` → `sqlite datatype mismatch` (the contract is `int`; only `open_task_correlations` accepts `None`) — my own scripting error, noted so nobody else trips.

## 7. Regression battery (read-only, real worktree at `b7d43cad`; source identical to `c716f673`)
- Changed test files 3×: `181 passed` each run (test_listing 32, test_chat_app 88, test_plain 61); deltas 21→32, 87→88, 58→61.
- `pytest tests/api tests/tui -p no:cacheprovider` once: **674 passed, 2 skipped, 1 xfailed** (236 s).
- `pytest tests/conventions -p no:cacheprovider` once: **277 passed** (scratch, 310 s); at `c716f673`: 1 failed / 276.
- ruff: 0 on the touched files and on the whole tree. mypy: 0 on the five touched source files; `mypy src` → 0 in 337 files. `scripts/status.py --check` → block matches; `pytest --collect-only` → 11,765 (= README line 329). README regenerated in `32bb588c` with the test changes; `29e25a18`/`c716f673`/`b7d43cad` change no count.
- `src/paa/api/app.py` line-count neutrality: **holds** — 897 lines at BASE and HEAD; lines 169/175/263/274 cited by `api-reference.md` are the health decorator, the `open_task_correlations` line and the two listing decorators.
- `src/paa/api/schemas.py` is **not** neutral (382→383, `MandateRequestBody` docstring) — the improver said so from `b7d43cad` on; the 13 citations were re-pointed to class lines and verified.
- No new `if TYPE_CHECKING:` block in the diff (the one at `plain.py:74` is pre-existing); import-conventions lock green in the 277.
- Band-aid hunt: no swallowed errors, sleeps, flags or TODOs in the improvement; the EOF `__all__ +=` and the shaper's placement are the one structural shortcut (D003); D005 is a checker suppression; D006/D010 are small contract holes left in lines the improvement rewrote; D001/D004 are tests weaker than their names.

## 8. Optimisation table
| Location | Evidence | Impact | Effort | Risk | Verdict |
|---|---|---|---|---|---|
| `chat/plain.py` shaper → `render.py` EOF; extend the two `render` import lines in place (D003) | 34 anchors shifted; new app→plain edge | removes D002's cause and the inversion | ~15 lines, 3 files + ~8 doc re-reads | low | **DO NOW** |
| `test_listing.py:742` stamp one lineage at a different `asked_at` (D001) | sort-deleted mutant survives | makes the T004 disposition true | 3 lines | none | **DO NOW** |
| `test_plain.py:1644` use `_open_work_chat`, drop the ignore (D005) | unused `type: ignore` | standing-orders compliance | 4 lines | none | **DO NOW** |
| `listing.py:72` `redact(str(asserted))` (D010) | foreign non-str id 500s the route | robustness of the line just rewritten | 1 token | none | DO NOW (with D003's commit) |
| `plain.py:1216` never cut the id (D006); test the final cut (D008) | 40-cell rows lose the id | operator can act on the id | ~3 lines | low | DO NOW |
| `test_listing.py:622` newest row a non-match (D004); NUL in the hostile goal (D009) | two vacuous pins | test power | 2 lines each | none | DO LATER |
| `listing_row` measures the whole goal before cutting | 70–146 ms/row at 100k chars | ≤3 s on a hostile `/tasks` | bound the measured prefix (~200 chars) | low | DO LATER (with O1) |
| Bidi / zero-width characters in rows | RLO/ZWSP pass unflattened | display spoof on bidi terminals (kitty) | add U+202A–202E, U+2066–2069, U+200B–200D to `_FLATTEN` | low | NOT WORTH IT now; note |

## 9. What remains open
1. **D001** — T004's disposition should read OPEN, not FIXED; the sort pin must be made to fail (3 lines).
2. **D002/D003** — 34 Audit anchors silently moved; the structural fix is the `render.py` move with in-place imports, then a re-read of the ~8 affected citations among the 21.
3. **D005** — the `type: ignore` (and the needless wiring swap).
4. **D006, D008, D010, D004, D007, D009** — DO LATER unless bundled with the above.
5. **Merge note**: only `b7d43cad` (not the four SHAs in my spawn) has a green conventions suite. Any rebase that drops it re-opens the 20 blank citations.

Scratch files: `/tmp/drev-307`, `/tmp/drev-307-mut` (worktrees, removed), `/tmp/drev-307-scripts/*`, `/tmp/drev-307-*.txt`, `/tmp/drev-307-base-test_plain.py` (deleted). `git worktree list` shows only the six pre-existing worktrees afterwards.
