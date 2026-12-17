# W1-coder — rows 116-129 (14 rows): ALREADY-FIXED, verified live

Subagent W1-CODER (worktree `paa-work/wt/coder`, branch `audit/p2m-coder` @ `d33c98d`).
Every row's handling code read live; every covering test run and passing.
Fix commit: `ec66b76` (WS-M4 "close 16 MEDIUM findings"). Rows 117 and 121 are
also cross-agent rows (cross_a09) — fixes in coder-owned files, containment
semantics intact (refusals stay named error values; no guard weakened).

| ledger-row | site | live verification | covering test |
|---|---|---|---|
| 116 | commands.py L217-226 | `_mode` returns `Usage: /mode <ask\|accept_edits\|plan\|bypass>` on empty/whitespace arg, mirroring `/model` | test_session_and_commands.py::TestCommandRegistry::test_mode_without_argument_shows_usage |
| 117 | fs_read_tools.py L591-609 | `_Grep.run` wraps the scan in `asyncio.wait_for(asyncio.to_thread(...), timeout=_GREP_TIMEOUT_SECONDS=10.0)`; returns a named "grep aborted ... per-call budget" error value on TimeoutError | test_fs_read_tools.py::TestGrep::test_catastrophic_pattern_times_out_instead_of_wedging |
| 118 | fs_read_tools.py L143-158 | `_FsReadTool.__init__` binds `self._root = ws.root.expanduser().resolve()` once; `_scan`/`_walk` compute relatives against that canonical spelling | test_fs_read_tools.py::TestGrep::test_symlinked_root_spelling_still_reports_paths |
| 119 | fs_write_tools.py L766-804, L817; effects/files.py L312-324 | `_check_target_sizes` stat-checks every MODIFY/DELETE target against MAX_CONTENT_BYTES and refuses before dry_run reads; the capture path refuses an over-cap prior before `read_bytes` | test_fs_write_tools.py::TestApplyPatch::test_patch_target_over_the_prior_limit_is_refused_before_any_read |
| 120 | git_integrity.py L237-251 | `attributes_refusal` treats a line as a comment only when its first non-whitespace char is `#`; mid-line `#` literal; trailing comments over-refuse, never a hole | test_git_integrity.py::test_attributes_midline_hash_is_literal_not_a_comment |
| 121 | hooks.py L189-206 | `_hook` kills + reaps in a `finally` when `proc.returncode is None`; `stdin=DEVNULL`; docstring states the no-leak contract | test_loop.py::TestHooks::test_command_hook_kills_the_child_when_the_timeout_fires (leak-detector assertion on the pid) |
| 122 | journal.py L315-327 | `compute_persisted_intent` LF-normalises content (`\r\n` and lone `\r`) before hashing, matching the write tool's text model | test_journal.py::TestPersistedIntent::test_write_file_intent_hashes_lf_normalised_content |
| 123 | journal.py L401-421, L561 | `_bounded_denial_reason` / `_DENIED_REASON_MAX_CHARS = 512` applied in `denied()` before payload build; row stays keyed by session/call ids | test_journal.py::TestPayloadContracts::test_denied_reason_is_bounded_and_row_stays_keyed |
| 124 | loop.py L205-241 | `AgentLoop.run` consumes `prompt_result`: block appends a SYSTEM refusal turn and returns `stopped_reason="prompt_blocked_by_hook"`; injected context lands as a SYSTEM turn | test_loop.py::TestHooks::test_user_prompt_hook_blocks_the_turn |
| 125 | loop.py L321-332 | `_handle_call` records `ctx.mutable_arguments` (post-hook) into the session turn; the ledger attests the same post-hook args | test_loop.py::TestHooks::test_transcript_records_post_hook_arguments |
| 126 | permissions.py L207-221 | `_MUTATING_TOOLS` ends with `submit_task`, `run_task`, `remember_fact` (exported as `DEFAULT_MUTATING_TOOLS`); plan refusal sits above explicit allow | test_permissions.py::TestModes::test_plan_mode_refuses_the_runtime_mutators, ::test_plan_mode_refusal_of_runtime_mutators_beats_an_allow, ::test_default_mutating_set_names_the_runtime_mutators |
| 127 | session.py L175-187, L273, L277-307 | `compact` records `kept_turn_ids` in the summary's metadata; `resume` calls `_restore_compacted_tail` restoring the tail behind the summary | test_session_and_commands.py::TestCompaction::test_resume_restores_the_compacted_tail_window |
| 128 | session.py L253-271 | `resume` reads with `errors="replace"` and skips lines failing `Turn.from_json` (ValueError/KeyError/TypeError) with a logged warning instead of raising | test_session_and_commands.py::TestSessionPersistence::test_resume_skips_a_torn_final_line (+ ::test_resume_skips_lines_that_are_not_full_turns) |
| 129 | shell_tools.py L181-207 | `_truncate_combined` measures and slices on `encode("utf-8")` bytes, decodes cuts back with `errors="replace"`; constant named `OUTPUT_CAP_BYTES` | test_shell_tools.py::TestCombinedCapInBytes::test_multibyte_streams_are_capped_in_bytes (+4 sibling byte-cap units, + TestExecutionRealSandbox::test_combined_cap_truncates_and_marks) |

Gates: ruff All checks passed!; mypy Success (269 files); tests/coder 643 passed / 1 skipped;
conventions 76 passed. Explicit run of all 15 covering tests (17 collected incl. parametrizations):
17 passed. Working tree clean — zero production/test changes needed.
