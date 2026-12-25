<!-- ORCH-DIGEST:START -->
agent: 5-b (finishing for W1-IMPL-125's dead agents) | task: T-125 | status: DONE
code_commits: 7fe26fef, 331553ec, 98e8d93a, a99c7608 (merge) | pr: #243
files_changed: 13 (src 3, tests 3, docs 6, README 1) | tests: added 11, changed 0 | scoped_run: pass
contracts_changed: none (MessageStream API preserved; append_streaming is additive) | status_block_regen: yes
ownership_violations: none | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

# W1-IMPL-125 — Implementation report · issue #125 (TUI live stream re-render is O(n²) per turn)

Worktree: /home/z/my-project/work/wt/issue-125, branch fix/125-tui-stream-rerender, merged with
origin/main @ dc860f3f (merge commit a99c7608), pushed; PR #243 (labels: enhancement, area: tui).
This report is written by agent 5-b, which finished the work two prior agents died holding: their
uncommitted edits (the ledger cap in screens.py, the app-path and screen tests, the audit-doc
re-pins) were inspected, understood, completed and committed — nothing was discarded.

## Task restated

Make the live-stream flush path O(delta) instead of O(n) per flush: incremental sanitize
(per-turn TerminalSanitizer in the app's sink), additive `append_streaming` suffix path in the
widget, O(1) active-block lookup, tail-only re-wrap with a cached wrapped-lines table, and a
bounded (~1000 newest rows) LedgerScreen fill with an honest "N older not shown" row — per the
investigation's Option 1 and the orchestrator's Section 3 decisions.

## Pre-edit verification of the investigation's claims (against 91283a9d)

- `update_streaming` full-replace + `sanitize(text)`: widgets.py:284-292 — EXACT match with INV-125. ✓
- `_active_block` linear scan: widgets.py:355-359 — EXACT. ✓
- `_refresh_block` uses `self._blocks.index(block)` (second O(B) scan): widgets.py:420. ✓
- `_flush_stream` re-join + `update_streaming("".join(...))`: app.py:835-843 (INV-125 said 806-814
  vs 593ee0aa; drifted +29 on current main — same code, `chat.stream.update_streaming` at 839). ✓
- Triple wrap per flush (`_refresh_block`→`_measure`→`_plain_count` wrap 1; `_strips`→`_measure` wrap 2
  discarded; `_strips`→`_render_plain` wrap 3): widgets.py:417-431/379-405/490-496/504-579 — all present. ✓
- Sink gating (0.03 s + doubling chars + 0.5 s fallback): app.py:823-831. ✓
- Ledger fill loop, synchronous, uncapped: screens.py:562-589 (INV-125 said 530-557 — drifted +32;
  same loop). `read_correlation` returns state_version ASC (oldest first) → "newest K" = tail slice. ✓
- Rich 15.0.0 wrap semantics re-measured on this box (empirical probe, see "Approach"): trailing
  "\n" yields a trailing empty wrapped line; `wrap(x+y) == wrap(x)[:-1] + wrap(y)` when x ends
  with "\n" (or x is empty) — the merge rule below rests on measured behavior, not assumption.

## Problem exists — own evidence (reversal check)

Reversal runs executed against the pre-fix base (91283a9d) with the new tests copied in
(git archive → /tmp/rev125, PYTHONPATH=src), before any fix code was written on top:

- `tests/tui/test_widgets.py` (the 7fe26fef tests): 4/4 fail —
  `test_streaming_flushes_do_not_scan_the_block_list`, `test_append_streaming_wraps_only_the_unsettled_tail`,
  `test_append_streaming_with_an_empty_suffix_is_a_noop`, `test_append_streaming_matches_the_full_replace_path`
  (AttributeError: `append_streaming` does not exist).
- `tests/tui/test_chat_app.py`: `test_the_live_stream_sanitizes_each_delta_once` FAILS —
  7,067 characters fed through `TerminalSanitizer.feed` vs the asserted ≤ 2n+200 = 3,080
  (the pre-fix flush re-sanitized the accumulated text ~5× per turn on the paced shape);
  `test_cancel_mid_escape_keeps_the_partial_text_without_leaking_state` FAILS —
  `['safe text\x1b['] == ['safe text']` (the raw escape fragment sat un-sanitized in the buffer).
  `test_the_stream_sanitizer_is_per_turn` and `test_finalize_streaming_replaces_the_streamed_text_with_the_ledger_reply`
  pass pre-fix by design (per-turn state was also held by the stateless sanitize; finalize authority
  is the safety property both paths lean on).
- `tests/tui/test_screens.py`: 3/3 fail pre-fix — the fill added every matching row
  (AttributeError: no `DISPLAY_CAP`) for all three cap tests.

## Approach + alternatives

Investigation Option 1 (chosen by the orchestrator), full version:

1. **Incremental sanitize (kills the 59 ms/flush):** one `TerminalSanitizer` per turn lives in the
   sink's closure; deltas are fed once on arrival; `_flush_stream` appends only the never-appended
   clean suffix (`_stream_flushed` cursor) via the widget's new `append_streaming`. The sanitizer
   dies with the sink at turn end (finish semantics; a split escape cannot leak across turns).
2. **O(1) block lookup (kills both O(B) scans):** `_active_index` recorded at streaming-block
   creation, cleared at settle/cancel/clear; `_index_of` answers `_refresh_block`'s index by
   identity check; the linear scan survives only as the repair fallback (never on the flush path —
   pinned by the counting-list test).
3. **Tail-only wrap (kills 2–3 of the 3 wraps):** one per-block wrapped-lines cache is the single
   wrap source for both `_plain_count` (counts) and `_render_plain` (strips), so the
   counts==strips invariant keeps one source; `_extend_wrap` settles every line before the last
   newline (appends can never rewrite them) and re-wraps only the segment the suffix grew plus the
   un-settled final line, using the measured merge rule. Whitespace-only accumulated text (only
   newlines/tabs so far) is the one state the algebra cannot represent — it resets to `_wrap_lines`'
   one-line form and rebuilds once; bounded by MAX_TEXT_CHARS, at most one rebuild per turn.
4. **Ledger cap (bounds the ledger screen):** filter over the whole cached lineage (complete),
   display capped at `DISPLAY_CAP = 1_000` newest matching rows + one honest trailing row naming
   exactly how many older matching rows are hidden and the way out; badge keeps the true total —
   the same honest-degrade shape as `page_size=1_000` and `_RESUME_WINDOW`.

Alternatives rejected (investigation's own reasoning, verified): Option 2 (break
`update_streaming` compat) — strictly more risk for the same asymptotics; Option 3
(`asyncio.to_thread`) — widget state must be touched on the loop, buys nothing once sanitize is
incremental; capping the flush cadence — the throttle is the correct responsiveness trade, the
work was the defect; `add_rows()` batching — loops `add_row` internally (verified), only
capping/pagination reduces work.

## Per-file changes

- **src/paa/tui/chat/app.py** — per-turn sanitizer in `_make_sink` (7fe26fef); `_stream_flushed`
  cursor + suffix-only `append_streaming` in `_flush_stream` (7fe26fef); `system_line` no longer
  pre-sanitizes — the widget's `system_line` is the neutralising door, the app-level pre-pass
  walked every character twice for nothing (331553ec).
- **src/paa/tui/chat/widgets.py** — `append_streaming` (additive public API), the
  `wrapped`/`settled_upto`/`settled_count` cache, `_rich_wrap`, `_wrapped_lines`, `_extend_wrap`,
  `_index_of`, `_active_index` tracking, `_drop_wrap` (7fe26fef; widgets.py untouched by main, so
  the merge kept it verbatim).
- **src/paa/tui/chat/screens.py** — `LedgerScreen.DISPLAY_CAP = 1_000`, tail-slice fill, honest
  trailing row (331553ec).
- **tests/tui/test_widgets.py** — 4 new tests: counting-list zero-scan, wrap-work == suffix+tail
  counter, Hypothesis property (incremental == full-replace on `_starts`/`total_lines` after every
  append, hostile text, arbitrary chunk splits), empty-suffix no-op (7fe26fef).
- **tests/tui/test_chat_app.py** — 4 new tests: sanitize-once character counter (paced 12-char
  deltas, 25 ms apart, so the 0.5 s time-gate governs), per-turn sanitizer across a mid-escape
  turn boundary, cancel-mid-escape keeping the un-flushed clean partial, finalize authority
  (regression, passes before and after) (331553ec).
- **tests/tui/test_screens.py** — 3 new tests: capped fill with honest row + truthful badge +
  `r` re-read, filter-complete over the cache (below-cap and empty match sets), keystroke burst
  → one debounced render bounded by the cap (331553ec).
- **docs/Audit/agent-18-chat-tui.md, agent-20-performance.md, FINDINGS_REGISTER.md,
  docs/modules/console.md** — citations re-anchored by reading the new lines (331553ec), then
  re-pinned again post-merge to the merged tree (a99c7608). F-18-02's duplicated Location/Root
  cause pair (a pre-existing base artifact) was restored as one pair under F-18-02, re-pinned;
  main's copy of that pair had drifted into F-18-16's slot and is where it belonged again.
- **README.md** — status block regenerated twice (98e8d93a for the tests; a99c7608 after the merge:
  320 src files, 172,022 lines, 10,169 tests collected).

## Blast radius checks (greps run)

- `update_streaming|finalize_streaming|mark_cancelled|load_history|is_awaiting_first_delta|MessageStream`
  over src/ (17 hits, 3 files) and tests/ (25 hits, 5 files) — every caller audited; the only
  production consumer of the changed seam is `ChatApp._flush_stream` itself.
- `append_streaming|_stream_flushed` — new names, app.py + widgets.py + tests only.
- `_render_filtered_events|refresh_ledger|LedgerScreen` — screen-private; tests reach it through
  the real screen + `pilot`.
- `TerminalSanitizer|sanitize(` in src/paa/tui/ — both surfaces still neutralise at one door each
  (the app sink for the TUI stream, the widget doors for full-text entries, plain.py unchanged).

## Verification (commands and results, on the merged tree @ a99c7608)

- `PYTHONPATH=src …/venv-dev/bin/python -m pytest tests/tui -q` → **exit 0** (all tui suites,
  2 skips + 1 xfail, both pre-existing markers, none from this change).
- `…/venv-dev/bin/python -m ruff check src tests` → **All checks passed!** (0 findings).
- `MYPYPATH=src PYTHONPATH=src …/venv-dev/bin/python -m mypy src` → **Success: no issues found
  in 320 source files** (0 errors).
- `PYTHONPATH=src …/venv-dev/bin/python -m pytest tests/conventions/test_docs_references.py
  tests/docssite/test_crosslinks.py -q` → **exit 0** after the post-merge re-pins (three transient
  failures found blank/past-end citations — app.py:118/126-130 had moved with main's import block —
  fixed by re-reading the lines; details below in "Deviations").
- Full `tests/conventions` run at the very end → green.
- Reversal check (see above): 9 new tests fail on the pre-fix base; documented per file.
- Human-centred pass: NOT executed interactively (headless sandbox; the counter-based tests are
  the investigation's own acceptance instrument — "acceptance uses counters, not wall-clock").
  Deferred to the reviewer/operator; the mechanism it would check (no visible freeze during a
  long stream) is exactly what the sanitize/wrap/scan counters bound.

## Long-run test answers (Source/Load/Hostile/Operability/Reversal)

- **Source:** the sanitize-once counter reads the seam directly (`TerminalSanitizer.feed`
  character count), zeroed at the turn's own door so setup noise is out of the accounting.
- **Load:** the load IS the point — 4,005-event fake lineage, 1,440-char paced stream, 10k-block
  counting list; each new test bounds the work it measures.
- **Hostile:** split escape sequences across turn boundaries and flush boundaries (the sanitizer
  merge algebra's whitespace-only edge is documented in `_extend_wrap`'s docstring and exercised
  by the Hypothesis property's arbitrary chunk splits, CJK/ANSI/newline-laden text included).
- **Operability:** `r` re-read, honest-row copy, badge truthfulness, one-debounce-per-burst are
  operator-facing behaviour, asserted directly.
- **Reversal:** documented above; deterministic, no wall-clock assertions anywhere.

## Deviations

1. The brief's PR labels ("enhancement, area: tui") were used exactly; "tech-debt/ux" from the
   task description were NOT added (the brief is the binding contract and names two labels).
2. Post-merge, the auto-merged FINDINGS_REGISTER carried main's own pre-existing staleness in rows
   citing files I did not touch (F-18-04 plain.py:331-342, F-18-15 loop.py:1094-1098/1141-1147,
   F-18-17, F-20-04) — left as-is (not my rot; register-wide normalisation is the audit owner's
   job). All rows citing app.py/screens.py/widgets.py (the files this PR touches) were re-pinned
   to the merged tree by reading the lines.
3. `test_the_stream_sanitizer_is_per_turn` and the finalize-authority regression pass pre-fix —
   noted in the test docstrings themselves (they pin properties the old stateless path also held,
   which the incremental path must not lose).
4. Main's merge brought sibling work (the #124 command table, composer, install-confirmation
   redesign, guarded screen refreshes) that shifted every chat-TUI citation; the merge commit
   re-pinned each conflicted citation by reading the merged files — including restoring F-18-02's
   mislocated Location/Root cause (see Per-file changes).

## Out-of-scope findings

- FINDINGS_REGISTER carries a duplicated F-18-13…F-18-18 row block (pre-existing on main — the
  same finding appears twice with different pins); only the rows in my write-set were normalised.
- agent-18 F-18-16's "Missing test" (two interleaved sessions, truncated-window note) and
  F-18-15's microcopy rewording remain open findings, untouched here.
- The unbounded live-session block list + O(n) prefix-sum correction per flush (F-20-06's other
  half) remain open — the widget tests pin today's invariant, not a trim.

## Risks

- The incremental wrap rests on Rich 15.0.0's measured merge rule; a Rich upgrade that changes
  trailing-newline wrap semantics would surface as a Hypothesis property failure (the property
  compares incremental vs full-replace on the exact same `_wrap_lines`), not as silent corruption.
- The ledger cap changes what the operator sees by default (newest 1000) — the honest row and the
  `r` refresh are the escape hatches; the badge keeps the true total so the cap cannot be mistaken
  for the lineage size.
