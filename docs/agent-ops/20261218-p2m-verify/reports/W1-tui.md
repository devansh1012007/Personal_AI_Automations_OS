# W1-tui — rows 246-262 (17 rows): ALREADY-FIXED, verified live

Subagent W1-TUI (worktree `paa-work/wt/tui`, branch `audit/p2m-tui` @ `d33c98d`).
Every row's handling code read live; every covering test run and passing.
Fix commits: `036ac0a` (WS-M2 "close 18 MEDIUM findings") and the prior-agent
fixes it verified.

| ledger-row | site | live verification | covering test |
|---|---|---|---|
| 246 | app.py L472-510 `_scan_session_turns` | walks the channel newest-first unbounded, breaking at N session matches — the facade's contract (`ChatTurnFacade._read_episodic`, loop.py L749-779); docstring states the rule | test_chat_app.py::test_transcript_scans_outside_any_row_window |
| 247 | app.py `_load_transcript` / `_recent_turns` | both route through the session-filtered `_scan_session_turns`; no global channel head anywhere | test_chat_app.py::test_transcript_scans_outside_any_row_window (asserts both doors) |
| 248 | journal.py L55-60, L100-101 | `Journal.__init__` calls `_rotate_if_needed(force=True)`; the size guard short-circuits below budget, so small logs survive restarts | test_journal.py::test_startup_keeps_a_small_previous_log, ::test_startup_rotates_a_log_that_crossed_the_budget, ::test_appends_still_rotate_when_the_budget_is_crossed |
| 249 | plain.py L289-301, L345-366 | Ctrl+C path: `turn.cancel()` → `_wait_turn_unwound()` (loop-thread task, 30 s bound) → slot cleared only in `finally`; cancelled-future path waits too | test_plain.py::test_cancel_waits_out_the_shielded_unwind (+ ::test_wait_turn_unwound_* ×2) |
| 250 | plain.py L194-211, L152-165 | all slash submissions go through `_submit_degrading` (classify → microcopy → `chat.slash_error` row); setup degrades the same way | test_plain.py::test_slash_failure_degrades_and_the_repl_survives, ::test_setup_failure_degrades_and_the_repl_still_opens |
| 251 | render.py L44 | `_CTRL_RE` includes `\x0d`; `\r\n` degrades to `\n`; comment documents the CR rationale | test_render.py::test_carriage_return_is_stripped |
| 252 | app.py L386-394 | `ChatApp.action_back_to_chat` exists — the binding resolves | test_chat_app.py::test_escape_on_a_utility_screen_pops_back_to_the_chat |
| 253 | screens.py L436-451 | cells carry native values (confidence float, use_count int, sortable `_ServedAt` moment cell) | test_screens.py::TestMemoryTableSort::test_cited_served_and_conf_sort_on_real_values (+ TestServedAtCell ×2) |
| 254 | screens.py L511-520, L583-588 | `LedgerScreen.refresh_ledger` and `PolicyScreen` both guard `session_id_or_none is None` → honest empty state | test_chat_app.py::test_utility_screens_render_honestly_before_setup_finishes |
| 255 | screens.py L943-980 | pipelines dedupe to the registry's first match; skill rows keyed name/version composite | test_console_app.py::TestDuplicateSourceRows::test_two_versions_of_one_skill_and_a_shadowed_pipeline_render |
| 256 | widgets.py L359 | `old = self._starts[index + 1] - self._starts[index]` — recorded count, never `len(strips) else 0` | test_widgets.py::test_streaming_update_replaces_the_recorded_count_never_adds_on_top (+2) |
| 257 | wiring.py L117-128, L213 | `from_runtime` builds `_extension_surface(runtime)` and passes it to both the ChatService and the wiring; `with_model` preserves it | test_wiring.py::TestExtensionSurfaceWiring (4 tests) |
| 258 | wiring.py L255-266 | KPI reads `SELECT COUNT(*) … WHERE resolved_at IS NULL` — SQL count, no `len()` page | test_wiring.py::TestQuarantineKpi (110-row test asserts "quarantine 110") |
| 259 | dashboard.py L122; runner.py L175 | summary reads `runtime_info.get('policy_mode', '?')`; builder `_build_info` supplies `policy_mode` | test_dashboard.py::test_empty_dashboard_renders_the_policy_mode_not_a_question_mark (+ ::test_empty_dashboard_falls_back_without_the_key) |
| 260 | dashboard.py L354-358 | error lines read `e.get('event', '?')` and `e.get('message') or e.get('reason')`, escaped | test_dashboard.py::test_status_errors_render_the_payloads_own_keys |
| 261 | dispatcher.py L119-166; runner.py L563-567 | dispatcher parses `--note`/`--note=`/free-text into `args["note"]`; runner passes it to `clear_human_gate(..., note=note)` | test_dispatcher.py::test_gate_note_is_carried_not_discarded (+4 note tests); test_runner_smoke.py::test_gate_note_rides_clear_human_gate_into_the_record |
| 262 | runner.py L341-359 | `_autonomy_state` scans every open lineage for the count; only `awaiting_ids` is bounded to the freshest window | test_runner_panels.py::TestAutonomyStateScanWindow::test_awaiting_gates_counts_every_open_lineage |

Gates: ruff All checks passed!; mypy Success (269 files); tests/tui 219 passed / 1 xfailed;
conventions 76 passed. Focused covering-test pass (all 17 rows' named tests): 24 passed.
Working tree clean — zero production/test changes needed.
