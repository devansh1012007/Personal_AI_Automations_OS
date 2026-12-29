# Agent 18 — Chat Engine & Textual TUI

Audit of W4-18 under /tmp/paa-full-audit/skills/agent-18-chat-tui/SKILL.md. Repository read-only; nothing under the repo was modified. All path:line numbers are from the current checkout.

## Scope assigned

- `src/paa/chat/` (6 files, 3,423 LOC) — chat engine
- `src/paa/tui/` (18 files, 7,016 LOC) — Textual chat TUI + rich dashboard TUI
- `tests/chat/`, `tests/tui/` — test coverage inspection
- Cross-references: wave-2 agent-08 ("deliberate floor bypass" on token budgets), agent-13 (router bypass / locality at chat/loop.py:506-518)

## Files actually reviewed (exact list, with LOC)

Chat (6/6, full reads):

| File | LOC |
|---|---|
| src/paa/chat/__init__.py | 62 |
| src/paa/chat/loop.py | 1,147 |
| src/paa/chat/session.py | 577 |
| src/paa/chat/service.py | 326 |
| src/paa/chat/context_bundle.py | 326 |
| src/paa/chat/extensions.py | 986 |

TUI (18/18; all read in full except tui/theme.py read through the loader/builtin tables, ~330 of 645 lines + API surface):

| File | LOC |
|---|---|
| src/paa/tui/__init__.py | 35 |
| src/paa/tui/snapshot.py | 76 |
| src/paa/tui/dispatcher.py | 125 |
| src/paa/tui/runner.py | 588 |
| src/paa/tui/dashboard.py | 484 |
| src/paa/tui/theme.py | 644 (partial: header, inventory, Theme, builtins) |
| src/paa/tui/chat/__init__.py | 39 |
| src/paa/tui/chat/render.py | 58 |
| src/paa/tui/chat/journal.py | 119 |
| src/paa/tui/chat/errors.py | 131 |
| src/paa/tui/chat/theme.py | 166 |
| src/paa/tui/chat/resilience.py | 168 |
| src/paa/tui/chat/wiring.py | 263 |
| src/paa/tui/chat/widgets.py | 651 |
| src/paa/tui/chat/plain.py | 592 |
| src/paa/tui/chat/console.py | 599 |
| src/paa/tui/chat/screens.py | 1,116 |
| src/paa/tui/chat/app.py | 1,162 |

Supporting files read for dependency context: src/paa/config.py (ChatSettings, lines 830-875), src/paa/memory/facts.py `search_facts_by_text` (1003-1080), src/paa/storage/coldlake/signals.py `iter_by_channel` (309-345), src/paa/ledger/store.py (read_correlation/verify_chain/events_since, 312-410), src/paa/agents/orchestrator.py `clear_human_gate` (786-852), src/paa/cli/chat.py (key sections), src/paa/cli/acp.py `_extension_surface` (94-114), docs/modules/console.md, docs/adr/0036 (header + status), README chat sections.

## Execution paths traced

1. **Turn drive (TUI)**: ChatScreen.on_composer_submitted (screens.py:215) -> ChatApp.handle_input/send_turn (src/paa/tui/chat/app.py:1008-1053:1003-1048: streaming guard, breaker guard, user+assistant blocks, `asyncio.create_task(_drive_turn)`) -> ChatService.send (service.py:326-402: resume fold, per-turn facade mint, extensions snapshot) -> ChatLoop.run (src/paa/chat/loop.py:1222-1431: PROPOSED -> recall -> episodic -> bundle -> think -> skill rounds -> remember x2 -> COMPLETED; CancelledError -> shielded CANCELLED; Exception -> turn_failed + FAILED result) -> UI finalize/system lines (src/paa/tui/chat/app.py:1098-1183).
2. **Streaming sink**: src/paa/chat/loop.py:1267-1270 (collected deltas only when `facade.streaming and user_delta`) -> src/paa/tui/chat/app.py:1208-1237:1203-1232 throttled sink (~30 ms; the per-turn sanitizer and suffix-only flush are #125's) -> MessageStream.append_streaming (widgets.py:418-441, the sanitized-suffix append; update_streaming at widgets.py:400-416 keeps the full-replace compat path) -> finalize_streaming/mark_cancelled (widgets.py:443-470, no-op when no live block).
3. **Cancellation**: Esc (src/paa/tui/chat/app.py:2160-2168:2136-2144) -> task.cancel() -> src/paa/chat/loop.py:1449-1458 shielded `turn_cancelled` -> re-raise -> src/paa/tui/chat/app.py:1115-1131:1110-1126 mark_cancelled + "stopped" microcopy. Plain-mode equivalent: plain.py:276-358 (Ctrl+C cancels the concurrent future, awaits the shielded write to completion).
4. **Persistence/continuity**: session.py fold/list (211-289, 534-573); resume transcript from cold lake (src/paa/tui/chat/app.py:882-928:877-923, channel-wide scan bounded by session matches, not rows); plain mode deliberately does not replay (plain.py:257-261).
3. **Cancellation**: Esc (src/paa/tui/chat/app.py:2231-2244) -> task.cancel() -> src/paa/chat/loop.py:1449-1458 shielded `turn_cancelled` -> re-raise -> src/paa/tui/chat/app.py:1128-1138 mark_cancelled + "stopped" microcopy. Plain-mode equivalent: plain.py:278 (Ctrl+C cancels the concurrent future, awaits the shielded write to completion).
1. **Turn drive (TUI)**: ChatScreen.on_composer_submitted (screens.py:214-235) -> ChatApp.handle_input/send_turn (src/paa/tui/chat/app.py:989-1034: streaming guard, breaker guard, user+assistant blocks, `asyncio.create_task(_drive_turn)`) -> ChatService.send (service.py:326-402: resume fold, per-turn facade mint, extensions snapshot) -> ChatLoop.run (src/paa/chat/loop.py:1222-1431: PROPOSED -> recall -> episodic -> bundle -> think -> skill rounds -> remember x2 -> COMPLETED; CancelledError -> shielded CANCELLED; Exception -> turn_failed + FAILED result) -> UI finalize/system lines (src/paa/tui/chat/app.py:1084-1169).
2. **Streaming sink**: src/paa/chat/loop.py:1267-1270 (collected deltas only when `facade.streaming and user_delta`) -> src/paa/tui/chat/app.py:1192-1221 throttled sink (~30 ms; the per-turn sanitizer and suffix-only flush are #125's) -> MessageStream.append_streaming (widgets.py:418-441, the sanitized-suffix append; update_streaming at widgets.py:400-416 keeps the full-replace compat path) -> finalize_streaming/mark_cancelled (widgets.py:443-470, no-op when no live block).
3. **Cancellation**: Esc (src/paa/tui/chat/app.py:2122-2130) -> task.cancel() -> src/paa/chat/loop.py:1449-1458 shielded `turn_cancelled` -> re-raise -> src/paa/tui/chat/app.py:1096-1112 mark_cancelled + "stopped" microcopy. Plain-mode equivalent: plain.py:276-358 (Ctrl+C cancels the concurrent future, awaits the shielded write to completion).
4. **Persistence/continuity**: session.py fold/list (211-289, 534-573); resume transcript from cold lake (src/paa/tui/chat/app.py:855-901, channel-wide scan bounded by session matches, not rows); plain mode deliberately does not replay (plain.py:257-261).
5. **Memory integration call sites**: facade.recall (src/paa/chat/loop.py:1284-1294, MEMORY_RECALL_CONSULTED), episodic_turns fence (718-747), remember (637-716, user extracted / assistant episodic-only), _consult_semantic probes (796-825), quarantine exclusion (807-814; context_bundle.py:423-424).
6. **Skill feedback loop**: parse_skill_directive (src/paa/chat/loop.py:338-362) -> bounded rounds (1117-1139) -> dispatch_skill (extensions.py:953-1059: TOOL_CALL_PROPOSED -> USA dispatch -> TOOL_CALL_DENIED/FAILED/after) -> render_skill_result (344-363, bounded 4000 chars).
7. **Console install/activate**: screens.py:1354-1475 (discover -> install) and screens.py:1588-1605 (activate) -> ConsoleService.install (console.py:448-465) -> ChatExtensionSurface.install (extensions.py:565-645, five gates, zero-trace refusal).
8. **Dashboard TUI (`paa tui`)**: run_tui loop (src/paa/tui/runner.py:850-966) -> dispatch (dispatcher.py:54) -> _execute gate/new/drive (672-778) -> clear_human_gate (orchestrator.py:1189-1260).
8. **Dashboard TUI (`paa tui`)**: run_tui loop (src/paa/tui/runner.py:867-983) -> dispatch (dispatcher.py:54-186) -> _execute gate/new/drive (672-778) -> clear_human_gate (orchestrator.py:1417-1493).
9. **Edge traces**: 10k-turn resume (bounded transcript window, widgets virtualization, full-lineage fold per send); huge paste (render bounded at 100k chars, prompt unbounded — src/paa/chat/loop.py:1075-1081); multibyte/CJK (render.py sanitize + Text.wrap display cells); rapid Enter (screens.py:208-228 clears input, sync guard in send_turn); tool output echo (sanitize at every block boundary — except plain deltas, see F-18-04).

## Findings

### [F-18-01] `gate <id>` without a flag in `paa tui` silently REJECTS the pending human gate
- Severity: High
- Confidence: confirmed
- Category: correctness / security
- Component: paa.tui (dashboard runner + dispatcher)
- Location: src/paa/tui/runner.py:753-756 (`decision = args.get("approved", "")`; `approved: bool | None = decision == "y"`), src/paa/tui/dispatcher.py:174-177 (approved may be `""` when no flag given), src/paa/agents/orchestrator.py:1474 (`approved=False` emits `HUMAN_GATE_REJECTED`)
- Root cause: The dispatcher intentionally permits `gate <id>` with neither `--approve` nor `--reject` (usage string at dispatcher.py:135-137 shows the flags as optional; `approved` stays `None` -> `args["approved"]=""`). The runner collapses that third state into `False` because it only tests `== "y"`.
- Trigger: Operator types `gate <correlation-id>` to inspect/clear a parked task without remembering the flag.
- Expected: Refuse with the usage message, or treat flag-less as a display command.
- Actual: `clear_human_gate(cid, approved=False)` fires, `HUMAN_GATE_REJECTED` is written on the lineage, and the task is terminally rejected. The transcript line does say `approved=False`, but only after the destructive row landed.
- Impact: A deterministic human gate (the system's central approval mechanism) can be permanently rejected by an ambiguous one-word command in the operator's own dashboard. UI state matches the ledger, but the ledger records a decision the operator did not make.
- Recommended fix: In dispatcher.py, refuse a flag-less `gate` (raise ValueError with usage), or map `""` to a distinct CommandResult kind; in runner.py, stop deriving a bool from a string tri-state.
- Missing test: `dispatch("gate <uid>", snapshot)` default-case test plus a runner `_execute` test asserting no `clear_human_gate` call when no flag was passed. Existing tests (tests/tui/test_dispatcher.py:131-145) cover only `--approve`/`--reject`.

### [F-18-02] The `paa chat` product never wires the extension surface — skills installed from its own Loop Console can never be dispatched by its turns
- Severity: High
- Confidence: confirmed
- Category: consistency / broken core workflow
- Component: paa.tui.chat.wiring / paa.chat.service
- Location: src/paa/tui/chat/wiring.py:103-177 (`ChatWiring.from_runtime` has no `extensions`/`context_provider` parameter; ChatService built without them), src/paa/cli/chat.py:270-278 (the only production construction of the chat wiring), src/paa/tui/chat/console.py:433-453 (the console's own ChatExtensionSurface, built per action for install only), src/paa/cli/acp.py:106-115 (ACP wires extensions and claims it matches "what a `paa chat` turn would" see)
- Root cause: C8.4 added `ChatService(extensions=...)` and C8.5 added the console, but `ChatWiring` never gained the parameter. Every chat service built from the chat product carries `extensions=None` -> `skill_dispatcher=None` -> `facade.skill_dispatch_granted` False (src/paa/chat/loop.py:582) -> no `[capabilities]` prompt section and `@use-skill` treated as plain text (src/paa/chat/loop.py:1132 skips).
- Trigger: Install/activate a skill from `paa chat`'s console (`d` -> Enter -> live row), then send a message asking for that capability.
- Expected: The capability catalogue renders into the prompt and the directive dispatches (as tested in tests/chat/test_extensions.py with a hand-built service).
- Actual: The turn never sees it; no error, no hint. The console panel literally labels these "what a chat turn can dispatch" (console.py:133-142, docs/modules/console.md:22), and acp.py:106-115 asserts parity that does not exist for `paa chat` itself.
- Impact: The product surface where the operator manages capabilities is exactly the surface where capabilities are inert. Silent feature non-integration, contradicts on-screen and docs claims.
- Recommended fix: Add `extensions`/`context_provider` pass-through to `ChatWiring.from_runtime`/`from_parts`, and have `with_model` (wiring.py:185-213) preserve them (today it would drop them even if added).
- Missing test: A pilot test that installs a skill through the console and then sends a chat turn asserting the `[capabilities]` section reached the prompt (the shipped tests cover the console seam and the dispatch seam separately, never the product wiring between them).

### [F-18-03] Console install passes `allow_unverified=True` unconditionally; one Enter on an auto-highlighted row installs unsigned code
- Severity: Medium
- Status: **Resolved by PR #66:** installing an unsigned local skill now requires a review step followed by a second Enter on the selected candidate.
- Confidence: confirmed
- Category: security / ux
- Component: paa.tui.chat.screens / paa.tui.chat.console
- Location: src/paa/tui/chat/screens.py:1479 (`await self.service.install(...)` — the reviewed confirmation's `unverified_opt_in` now gates the flag), screens.py:935 (`listing.index = 0` auto-highlights the first candidate for inspection), screens.py:968-969 (`unverified_opt_in` — the explicit opt-in the second confirmation demands), src/paa/tui/chat/console.py:418-425 (docstring: "the screen passes ``True`` only after the install confirmation names it")
- Root cause: The signature gate's opt-in is implemented as prose in the modal plus a single Enter; there is no distinct confirmation interaction, and the deterministic gate that would otherwise refuse unsigned packages is waived on every console install.
- Trigger: User opens the install modal to inspect a source, presses Enter to "select", and the highlighted (first) skill runs all five gates and lands, with the smoke gate executing its entrypoint under the sandbox.
- Expected: A second, explicit confirmation for the unverified opt-in (as `paa skills install --allow-unverified` requires as a deliberate CLI flag), or `allow_unverified` derived from the operator's configuration.
- Actual: Unconditional waiver; accidental approval is possible; accidental *dismissal* is impossible (Esc aborts before Enter — that part is safe).
- Impact: The five gates still run (content hash, AST scan, permissions, sandboxed smoke), so blast radius is bounded, but the deterministic signature gate is effectively off on this surface, contrary to the module's own claim.
- Recommended fix: Require a distinct confirm key/step for unverified installs; or carry `allow_unverified` from CLI flags into the wiring instead of hardcoding it in the screen.
- Missing test: A pilot test asserting that install without an explicit confirm action refuses unsigned skills.

### [F-18-04] Plain surface sanitizer must retain state across streamed chunks

- Severity: Medium
- Confidence: confirmed
- Status: **Resolved by PR #66.**
- Category: security
- Component: paa.tui.chat.plain
- Location: src/paa/tui/chat/plain.py:458-476 (one incremental sanitizer is retained for the whole streamed turn); src/paa/tui/chat/render.py:48-150 (stateful parser for ESC, CSI, OSC/DCS and C1 controls); tests/tui/test_render.py (split-boundary regression coverage).
- Original failure mode: The prior plain sink sanitized each delta independently. A terminal sequence split across two deltas could therefore evade a per-string sanitizer and reach the terminal.
- Resolution: The plain stream now creates one `AnsiSanitizer` per turn and feeds every delta through it, preserving parser state across chunk boundaries. `finish()` discards an unterminated escape at stream end. The regression test checks every split position for CSI, OSC, DCS and C1 examples.
- Remaining scope: This resolves the plain-terminal injection finding; the general block-count and rendering-cost observations remain tracked separately in the performance audit.

### [F-18-05] Switching or creating a session while a turn streams: the old turn's completion mutates the new session's UI and its reply is never rendered
- Severity: Medium
- Status: **Resolved by PR #66:** both new-session and switch-session paths await cancellation of the active turn before changing the session.
- Confidence: confirmed
- Category: consistency
- Component: paa.tui.chat.app
- Location: src/paa/tui/chat/app.py:1016-1042:1011-1037 (`switch_session` clears the stream without checking `self._turn_task`), src/paa/tui/chat/app.py:969-969:964-1009 (`new_session`, same), src/paa/tui/chat/app.py:1125-1210:1120-1205 (`_drive_turn` completion path re-reads `self.chat_screen` and writes rail/system lines unconditionally), widgets.py:443-470 (finalize/mark no-op when no live block remains)
- Root cause: The turn task is bound to neither the session nor the screen state; after a switch, `chat.stream.clear()` removes the live block, so `finalize_streaming(result.reply)` silently does nothing — the completed reply (which IS in the old session's ledger/cold lake) never appears anywhere. `_update_rail` then fills the *new* session's rail with the old turn's facts, and `self._last_result` is set for `/context` to reconstruct the wrong session's packet (src/paa/tui/chat/app.py:942:937, 1257-1322).
- Trigger: Ctrl+O -> switch (or /new) while the spinner is live; or send in the new session, which is blocked with "already streaming" (src/paa/tui/chat/app.py:928-937:923-932) until the user presses Esc — which cancels the *old* session's turn.
- Location: src/paa/tui/chat/app.py:975-1001 (`switch_session` clears the stream without checking `self._turn_task`), src/paa/tui/chat/app.py:928-973 (`new_session`, same), src/paa/tui/chat/app.py:1084-1169 (`_drive_turn` completion path re-reads `self.chat_screen` and writes rail/system lines unconditionally), widgets.py:443-470 (finalize/mark no-op when no live block remains)
- Root cause: The turn task is bound to neither the session nor the screen state; after a switch, `chat.stream.clear()` removes the live block, so `finalize_streaming(result.reply)` silently does nothing — the completed reply (which IS in the old session's ledger/cold lake) never appears anywhere. `_update_rail` then fills the *new* session's rail with the old turn's facts, and `self._last_result` is set for `/context` to reconstruct the wrong session's packet (src/paa/tui/chat/app.py:923, 1257-1322).
- Trigger: Ctrl+O -> switch (or /new) while the spinner is live; or send in the new session, which is blocked with "already streaming" (src/paa/tui/chat/app.py:870-879) until the user presses Esc — which cancels the *old* session's turn.
- Expected: Cancel-or-carry the turn on switch; or route its completion to a session-scoped buffer.
- Actual: Reply invisible; rail/budget/`_last_result` contaminated across sessions; the only way to speak again cancels the old session's in-flight turn (recorded CANCELLED there).
- Impact: UI state contradicts ledger state (old lineage says COMPLETED, the operator never saw the reply); cross-session data bleed in the rail.
- Recommended fix: On switch/new, either cancel `_turn_task` first with an explicit system line, or buffer the outcome per session id and flush on re-entry.
- Missing test: Pilot test switching mid-turn and asserting rail/session isolation and that the reply is retrievable.

### [F-18-06] Ledger screen re-reads and re-verifies the entire lineage on every filter keystroke; the table is unbounded
- Severity: Medium
- Status: **Resolved by PR #66:** the ledger screen reads and verifies once, caches the snapshot, and debounces local filtering without re-reading the lineage per keystroke.
- Confidence: confirmed
- Category: performance
- Component: paa.tui.chat.screens
- Location: src/paa/tui/chat/screens.py:637-654 (`on_input_changed` -> the debounced `_filter_after_pause` worker — the per-keystroke `refresh_ledger()` run when filed is what PR #66 replaced), screens.py:555-565 (`refresh_ledger` = full `session_events()` read + `verify_chain()`), src/paa/ledger/store.py:536-585 (verify_chain re-reads the whole lineage and re-hashes every event), screens.py:578-635 (the fill — every matching event was added to the DataTable with no cap when filed; issue #125 now bounds it to the DISPLAY_CAP newest matching rows with an honest trailing row)
- Root cause: The filter is implemented as a full refresh, and the app's own docstring at filing time called the fill "cheap, local" — it is O(lineage) twice per keystroke (one read for the table, a second read + N hash recomputations inside verify_chain). The resolved shape reads and verifies once (screens.py:561-566: "Read and verify once; typing filters this cached snapshot only.")
- Trigger: The skill's own edge case: a 10k-message session (~60k events incl. consults), then typing a 10-character filter.
- Expected: Filter the already-loaded rows in memory; verify on mount/refresh key only; cap or virtualize the table.
- Actual: The resolved implementation filters the cached rows locally; the historical per-keystroke database read and verification are no longer present.
- Impact: The ledger screen — the "explain why" view — becomes unusable exactly on the sessions where it matters most.
- Recommended fix: Already implemented by PR #66; retain the cached-snapshot and debounce behaviour.
- Missing test: A long-lineage refresh test asserting keystrokes do not re-trigger `read_correlation`/`verify_chain` (a call-count assertion would fail immediately).

### [F-18-07] Every send re-folds the whole session lineage: O(n) per turn, O(n^2) over a conversation
- Severity: Medium
- Confidence: confirmed
- Category: performance
- Component: paa.chat.service / paa.chat.session
- Location: src/paa/chat/service.py:279 (`await self.resume_session(session_id)` at the top of every `send`), service.py:214-228 -> src/paa/chat/session.py:526-531 (`session_record` -> `read_correlation` = full lineage read + fold), src/paa/chat/session.py:690-721 (`list_sessions` folds every session's full lineage; the Sessions screen and plain `/sessions` call it)
- Root cause: Continuity is implemented as "resume is a re-read" and that re-read is repeated before every turn, not cached.
- Trigger: The skill's stated edge: 10k messages on one session — each subsequent send reads and folds tens of thousands of ledger rows before the first ledger write.
- Expected: Fold once per surface activation (the TUI already resumes at setup) or maintain the running counters the fold produces.
- Actual: Per-message latency grows linearly with conversation length; session listing is O(total events across 100 sessions).
- Impact: Long-conversation degradation on the primary loop; duplicates work the TUI already did at setup.
- Recommended fix: Cache the folded record in ChatService keyed by session id, invalidate on append (the journal is the only writer on this lineage).
- Missing test: A growth test asserting sends do not scale with lineage length (call-count on `read_correlation`).

### [F-18-08] Verified cross-reference: chat's token budget is only a packing ceiling — the model call ignores `budget`, and chat bypasses the model router entirely
- Severity: Medium
- Confidence: confirmed
- Category: correctness / policy
- Component: paa.chat.loop
- Location: src/paa/chat/loop.py:757 (`del role, budget` — `facade.think(prompt, budget=facade.tokens_budget)` at 1098-1102/1133-1137 discards it), src/paa/chat/loop.py:440-489 (`ProviderChatModel` hardcodes `max_tokens=1024`), src/paa/chat/loop.py:506-518 (`build_chat_model` resolves a provider straight from the registry — never `rt.model_router`), src/paa/tui/chat/wiring.py:105-107 (same construction on the product path)
- Root cause: The ceiling (ChatSettings.token_budget, config.py:1425) is consumed only by `build_context_bundle` (src/paa/chat/loop.py:523-525, 1068-1074). Nothing enforces it on `think`, and no routing/fallback/budget policy of the runtime's model router applies to chat turns.
- Trigger: A provider whose completion exceeds the ceiling, or an operator who assumes the chat budget caps spend.
- Expected: The budget line the UI advertises ("budget {used}/{ceiling} tokens", src/paa/tui/chat/app.py:1173-1178:1168-1173) to mean something about the turn's spend.
- Expected: The budget line the UI advertises ("budget {used}/{ceiling} tokens", src/paa/tui/chat/app.py:919-923) to mean something about the turn's spend.
- Actual: The gauge reports bundle packing only; output tokens are whatever the provider's fixed 1024 cap yields; no router-level retry/fallback.
- Impact: Budget display overstates enforcement; agent-13's "no locality audit" observation lands here: the seam is registry-direct by documented design (config.py:1347-1356 — "model names a *registry row*"), but the unenforced `budget` parameter is a real gap inside that design.
- Recommended fix: Either honor `budget` in `think` (derive the provider max_tokens from the ceiling) or stop accepting it; state the router bypass in one place.
- Missing test: A facade test asserting the model call's max_tokens is derived from the ceiling (or that passing budget raises).

### [F-18-09] Verified cross-reference: the deliberate floor bypass is real; its residual is that consult rows can record facts the packet dropped
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: paa.chat.context_bundle
- Location: src/paa/chat/context_bundle.py:411-413 (`floorless = gatherer_settings.model_copy(update={"confidence_floor": 0.0, "relevance_floor": 0.0})`), src/paa/chat/loop.py:629-634 (recall_consulted journals *all* recalled fact ids before packing), context_bundle.py:463-479 (provenance = packed facts only)
- Root cause: The floor zeroing is deliberate and well-argued (module docstring 242-249: the ledger's consult row must not be contradicted by the packer). But the *ceiling* can still evict facts after `MEMORY_RECALL_CONSULTED` recorded them as `returned` — the docstring's own argument applies to the ceiling too, and there the row can overstate what the model saw.
- Trigger: Tight `ChatSettings.token_budget` (tests/chat/test_loop.py:198-207 covers recall surviving, not packing).
- Expected: Either the consult row records post-packing ids, or the payload distinguishes served vs packed.
- Actual: `returned` counts recall output; the TUI rail (provenance) and prompt show packed only. Quarantine exclusion is the only pre-packing filter that always holds.
- Impact: Minor audit-trail ambiguity under tight budgets; documented trade-off otherwise, not a defect.
- Recommended fix: Journal `fact_ids` as the packed subset (or add a `packed` count) in the same row.
- Missing test: Tight-ceiling test asserting consult payload matches bundle.provenance.

### [F-18-10] `paa tui` stdin reader threads accumulate: each 20 s of silence strands another thread blocked in `input()`
- Severity: Medium
- Confidence: confirmed
- Category: threading
- Component: paa.tui.runner
- Status: **Resolved by PR #8:** the blocking read rides a dedicated daemon thread and `_read_line` never times out; the loop keeps one read in flight.
- Location: src/paa/tui/runner.py:522-551 (`_read_line`: the timed `wait_for`/executor read this finding described is gone — a read, once started, stays in flight until it yields a line or EOF), src/paa/tui/runner.py:963-975 (the loop parks on one read in flight rather than calling `_read_line` every iteration)
- Root cause: Cancelling `wait_for` does not stop the executor thread inside `input()`; the abandoned thread keeps holding the terminal. After the timeout the loop redraws and spawns a fresh reader; the old one still competes for stdin.
- Trigger: Operator idle for ~20 s (2.0 s x 10) at the dashboard, repeatedly.
- Expected: One persistent reader thread with a queue, or no timeout on the real-terminal path.
- Actual: N stranded threads; the next typed line may be consumed by any of them (its output vanishes into a dead waiter), and threads pile up for the session's lifetime.
- Impact: Input loss/multiplexing nondeterminism in the operator console; unbounded thread growth in long sessions.
- Recommended fix: Single long-lived reader thread pushing to an asyncio queue.
- Missing test: A test that idles past the timeout twice and asserts a single reader (or that lines are never lost).

### [F-18-11] `--note` on the `paa tui` gate command is accepted and silently dropped, while the dispatcher comment claims it is carried through
- Severity: Low
- Confidence: confirmed
- Category: correctness / docs
- Component: paa.tui.dispatcher / runner
- Status: **Resolved by PR #9:** the dispatcher parses `--note`/`--note=` into `args["note"]`, and the runner's gate read consumes the key.
- Location: src/paa/tui/dispatcher.py:132-173 (`--note=`/`--note ` tokens are parsed into `args["note"]`; the comment notes the rationale rides clear_human_gate into the ledger record), src/paa/tui/runner.py:756-758 (reads `args.get("note")` — the dispatcher now sets the key)
- Root cause: The note never enters `CommandResult.args`; the runner-side consumer is dead code.
- Trigger: `gate <id> --approve --note=reason`.
- Expected: Note persisted on the `HUMAN_GATE_*` payload (`note` field, orchestrator.py:1288-1294 accepts it).
- Actual: `note=None` written; the attestation loses the human's stated reason.
- Impact: Weakens the audit value of gate decisions; a comment asserts behavior the code does not have.
- Recommended fix: Parse the note into args (handling both `--note=v` and `--note v`) and pass it through.
- Missing test: `dispatch("gate <uid> --approve --note=hi")` asserting `args["note"] == "hi"` (the existing test only asserts approved, tests/tui/test_dispatcher.py:131-145).

### [F-18-12] Unhandled worker exceptions crash the whole chat app (Textual default), against the surface's own "no raw traceback" rule
- Severity: Medium
- Confidence: likely
- Category: robustness / ux
- Component: paa.tui.chat.screens / app
- Location: src/paa/tui/chat/screens.py:213 (`run_worker(setup_session())`, no error guard: `create_session` can raise on a ledger outage), screens.py:244 (`run_worker(self._submit(text))` — slash-command coroutines like `show_context`/`export_transcript`/`model_command` only partially catch), screens.py:475-477 (`MemoryScreen.refresh_memory` can raise from `memory_snapshot`), screens.py:397-399 (`SessionsScreen.refresh_sessions`), src/paa/tui/chat/app.py:1453-1518:1441-1506 (`show_context` catches per-fact errors but not bundle failures)
- Root cause: `run_worker` defaults to `exit_on_error=True` in Textual, and none of the call sites pass a guard; only the turn path (src/paa/tui/chat/app.py:1028-1062:1023-1057) and console flows wrap their errors. The deliberate design (errors.py microcopy, "raw traceback never reaches the screen", src/paa/tui/chat/app.py:24) is enforced on the turn loop but not on the mount/slash/screen-refresh paths.
- Location: src/paa/tui/chat/screens.py:198 (`run_worker(setup_session())`, no error guard: `create_session` can raise on a ledger outage), screens.py:229 (`run_worker(self._submit(text))` — slash-command coroutines like `show_context`/`export_transcript`/`model_command` only partially catch), screens.py:456-460 (`MemoryScreen.refresh_memory` can raise from `memory_snapshot`), screens.py:378-381 (`SessionsScreen.refresh_sessions`), src/paa/tui/chat/app.py:1418-1483 (`show_context` catches per-fact errors but not bundle failures)
- Root cause: `run_worker` defaults to `exit_on_error=True` in Textual, and none of the call sites pass a guard; only the turn path (src/paa/tui/chat/app.py:1000-1034) and console flows wrap their errors. The deliberate design (errors.py microcopy, "raw traceback never reaches the screen", src/paa/tui/chat/app.py:24) is enforced on the turn loop but not on the mount/slash/screen-refresh paths.
- Trigger: Ledger/DB hiccup while opening memory/sessions screens, or a raising `/context` re-computation.
- Expected: The named-refusal microcopy treatment used everywhere else.
- Actual: App crash screen (itself a traceback render) and a lost session view.
- Impact: One substrate hiccup kills the conversation session instead of degrading one screen.
- Recommended fix: Wrap the setup/refresh/slash workers with the same classify/microcopy handler used by `_drive_turn`.
- Missing test: Pilot test injecting a raising `memory_snapshot` and asserting the app survives.

### [F-18-13] Failed turns reuse `mark_cancelled`; the stream block has no distinct failure state while the ledger records FAILED
- Severity: Low
- Confidence: confirmed
- Category: ux / consistency
- Component: paa.tui.chat.app
- Location: src/paa/tui/chat/app.py:945-949:940-944 (`except Exception` -> `chat.stream.mark_cancelled()`), src/paa/tui/chat/app.py:1197-1206:1192-1201 (ledger-failed turns -> `finalize_streaming("")`, leaving an empty assistant block), widgets.py:375-383 (mark_cancelled only stops the caret)
- Location: src/paa/tui/chat/app.py:917-921 (`except Exception` -> `chat.stream.mark_cancelled()`), src/paa/tui/chat/app.py:940-949 (ledger-failed turns -> `finalize_streaming("")`, leaving an empty assistant block), widgets.py:375-383 (mark_cancelled only stops the caret)
- Root cause: One visual path ("caret off, keep partial text") serves both cancelled and failed turns; differentiation is only in the system line text.
- Trigger: Model failure mid-stream vs operator Esc.
- Expected: A distinct failed marker on the block (the ledger vocabulary separates CANCELLED/FAILED exactly so the UI can).
- Actual: Both look alike in the stream; only the dim system line differs (and for exceptions, microcopy).
- Impact: Mild UI-vs-ledger vocabulary mismatch; the failure IS visible (x line), so not a success-masquerade.
- Recommended fix: Add `mark_failed()` rendering the failure glyph in the block; use `finalize_streaming` only for completed replies.
- Missing test: Pilot test asserting distinct rendered state for a failed turn.

### [F-18-14 — superseded] Quit awaits active-turn cleanup before exiting
- Severity: Low
- Confidence: likely
- Category: consistency
- Component: paa.tui.chat.app / paa.chat.loop
- Location: src/paa/tui/chat/app.py:1331-1334:1319-1322 (`action_quit` awaits `_stop_turn()` before calling `self.exit()`), src/paa/chat/loop.py:1211-1217 (the turn-cancellation path awaits the journal write before returning).
- Location: src/paa/tui/chat/app.py:2248-2251:2217-2220 (`action_quit` -> `self.exit()` without checking `self._turn_task`), src/paa/chat/loop.py:1182-1191 (the shielded `turn_cancelled` write runs as a detached inner task once the awaiting task is cancelled again)
- Location: src/paa/tui/chat/app.py:1296-1299 (`action_quit` awaits `_stop_turn()` before calling `self.exit()`), src/paa/chat/loop.py:1211-1217 (the turn-cancellation path awaits the journal write before returning).
- Root cause: Quitting while streaming relies on loop shutdown to cancel the turn task; if cancellation lands during the shielded journal write, `asyncio.shield` keeps the write alive only while the loop lives. On immediate app exit the pending write can be destroyed, leaving `CHAT_TURN_PROPOSED` with no outcome (the exact state the comment at src/paa/chat/loop.py:1106-1110 tries to prevent). The recovery sweep deliberately skips chat lineages (tests/chat/test_loop.py:253-283), so the row stays outcome-less; the plain surface prints a resume hint (plain.py:231-236) but the TUI prints nothing.
- Location: src/paa/tui/chat/app.py:2136-2139 (`action_quit` -> `self.exit()` without checking `self._turn_task`), src/paa/chat/loop.py:1182-1191 (the shielded `turn_cancelled` write runs as a detached inner task once the awaiting task is cancelled again)
- Root cause: Quitting while streaming relies on loop shutdown to cancel the turn task; if cancellation lands during the shielded journal write, `asyncio.shield` keeps the write alive only while the loop lives. On immediate app exit the pending write can be destroyed, leaving `CHAT_TURN_PROPOSED` with no outcome (the exact state the comment at src/paa/chat/loop.py:1183-1187 tries to prevent). The recovery sweep deliberately skips chat lineages (tests/chat/test_loop.py:253-283), so the row stays outcome-less; the plain surface prints a resume hint (plain.py:231-236) but the TUI prints nothing.
- Trigger: Ctrl+C / /quit while a reply streams.
- Expected: Cancel the turn, await it, then exit; surface the interrupted-turn fact on next resume.
- Actual: Race window (small but real); no recovery instruction on the TUI path.
- Impact: Ledger shows a turn that "crashed" when the operator left; UI/ledger mismatch until manual inspection.
- Recommended fix: The current implementation already awaits active-turn cleanup before exiting; no further code change is indicated by this finding.
- Missing test: Pilot quit-mid-turn test asserting the CANCELLED row exists after app shutdown.

### [F-18-15] Cancelled turns leave no recoverable trace in the conversation after restart, while the UI claims the partial reply is "not lost"
- Severity: Low
- Confidence: confirmed
- Category: ux / continuity
- Component: paa.chat.loop / paa.tui.chat.app
- Location: src/paa/chat/loop.py:1405-1410 (remember runs only after think completes — a cancelled turn never writes the user's message to the cold lake), src/paa/chat/loop.py:1449-1458 + src/paa/chat/session.py:469-489 (CANCELLED row carries hash+chars only), src/paa/tui/chat/app.py:939-941:934-936 ("the partial reply is attested there, not lost")
- Location: src/paa/chat/loop.py:1405-1410 (remember runs only after think completes — a cancelled turn never writes the user's message to the cold lake), src/paa/chat/loop.py:1449-1458 + src/paa/chat/session.py:469-489 (CANCELLED row carries hash+chars only), src/paa/tui/chat/app.py:911-913 ("the partial reply is attested there, not lost")
- Root cause: Persistence design (verbatim lives only in cold-lake signals, written at remember time) plus microcopy that conflates "attested" with "recoverable".
- Trigger: Cancel a turn, quit, resume.
- Expected: The wording to say "attested (hash), not re-playable", or the user message persisted at PROPOSED time.
- Actual: On resume the cancelled exchange is entirely absent from the transcript — the operator's own last words are gone from their history.
- Impact: Continuity gap on the exact flow (cancel/restart) the surface makes easy; no data corruption (the hash attests what existed).
- Recommended fix: Fix the microcopy; consider remembering the user signal before `think` (a one-line reorder with a journal row for the early write).
- Missing test: Cancel -> recreate service -> `_load_transcript` asserting what the operator sees.

### [F-18-16] Resume transcript window scans a channel-wide LIMIT: other sessions' rows crowd out this session's older turns, silently
- Severity: Low
- Confidence: confirmed
- Category: ux
- Component: paa.tui.chat.app
- Location: src/paa/tui/chat/app.py:882-928:877-923 (the resume scan `_scan_session_turns`: `iter_by_channel(CHAT_CHANNEL, newest_first=True)` walked channel-wide with `limit=_RESUME_WINDOW * 2` when filed — it now breaks at `max_matches` session matches, which is the fix this finding asked for), same pattern at src/paa/tui/chat/app.py:1337-1347:1325-1335 for `/context` turns (`_recent_turns`)
- Root cause: The bounded-window design (src/paa/tui/chat/app.py:142-145:137-140) is honest about the cap but the scan is channel-global, so a busy install with many sessions can show far fewer than 500 of this session's turns — without any "older history not shown" note.
- Location: src/paa/tui/chat/app.py:869-915 (the resume scan `_scan_session_turns`: `iter_by_channel(CHAT_CHANNEL, newest_first=True)` walked channel-wide with `limit=_RESUME_WINDOW * 2` when filed — it now breaks at `max_matches` session matches, which is the fix this finding asked for), same pattern at src/paa/tui/chat/app.py:1567-1577 for `/context` turns (`_recent_turns`)
- Root cause: The bounded-window design (src/paa/tui/chat/app.py:139-142) is honest about the cap but the scan is channel-global, so a busy install with many sessions can show far fewer than 500 of this session's turns — without any "older history not shown" note.
- Trigger: Resume a 500-turn session after other sessions wrote >1000 newer signals.
- Expected: A per-session note when the window was truncated short of the available history (or a session-filtered query).
- Actual: Silent partial history; the session cards above it still report full turn counts.
- Impact: The resumed view can silently contradict the ledger's own turn count.
- Recommended fix: Filter by session in SQL (payload extraction) or emit a "showing last N of M turns" system line.
- Missing test: Two interleaved sessions, asserting the resumed transcript of the older one is either complete or explicitly marked truncated.

### [F-18-17 — superseded] Skill results are accumulated across rounds
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: paa.chat.loop
- Location: src/paa/chat/loop.py:1140-1148 (`skill_results.append(result_text)` followed by `skill_results=tuple(skill_results)`)
- Root cause: The earlier audit snapshot described a stale single-result implementation; the current loop retains the list and renders all results collected so far.
- Trigger: A model emitting more than one `@use-skill` directive in a turn.
- Expected: Every follow-up prompt carries the results from all completed skill calls in that turn.
- Actual: The current implementation appends each result and passes `tuple(skill_results)` to the next prompt; this finding is superseded.
- Impact: No current defect is established by this finding.
- Recommended fix: No code change indicated; retain a focused multi-directive regression test for this invariant.
- Missing test: The audit recommends a focused two-directive test that proves the second prompt contains both results.
- Location: src/paa/chat/loop.py:1104-1126 (`skill_results=(result_text,)` each iteration — the tuple is rebuilt with only the latest result, while `skill_calls` accumulates names)
- Root cause: The render call passes a single-element sequence instead of the accumulated list.
- Trigger: A model emitting `@use-skill` twice in one turn (bound: `_MAX_SKILL_CALLS_PER_TURN = 3`).
- Expected: Round 3's prompt carries results 1 and 2 (the docstring at 1031-1039 describes a think->act->observe cycle that implies accumulation).
- Actual: Only the immediately preceding result is visible; the model can re-ask or contradict an earlier capability's answer.
- Impact: Multi-skill turns answer from partial context; tokens_used still accumulates (1062), so accounting is fine.
- Recommended fix: Accumulate `skill_results: list[str]` and pass the tuple.
- Missing test: A scripted two-directive model asserting the second prompt contains both results.

### [F-18-18] Streaming flush re-renders the entire accumulated reply every ~30 ms (quadratic in reply length, on the UI loop)
- Severity: Low
- Confidence: confirmed
- Category: performance
- Component: paa.tui.chat.app / widgets
- Location: src/paa/tui/chat/app.py:979-1024:974-1019 (the sink: `_stream_buf` holds sanitized chunks and `_flush_stream` appends only the never-appended suffix — the flush-by-replace filed here is exactly what issue #125's fix removed), widgets.py:313-329 + 429-451 (update_streaming re-sanitizes and re-measures the full text — now the compat path; the live stream rides `append_streaming`, widgets.py:331-354, whose tail-only re-wrap settles every line before the last newline), src/paa/tui/chat/widgets.py:782-784 (`_render_markdown`)
- Location: src/paa/tui/chat/app.py:951-996 (the sink: `_stream_buf` holds sanitized chunks and `_flush_stream` appends only the never-appended suffix — the flush-by-replace filed here is exactly what issue #125's fix removed), widgets.py:313-329 + 429-451 (update_streaming re-sanitizes and re-measures the full text — now the compat path; the live stream rides `append_streaming`, widgets.py:331-354, whose tail-only re-wrap settles every line before the last newline), src/paa/tui/chat/widgets.py:782-784 (`_render_markdown`)
- Root cause: Flush-by-replace with an ever-growing buffer.
- Trigger: A long streaming reply from a real provider (echo's 12-char chunks make it visible too for very long replies).
- Expected: Append-only text updates, or render only the tail.
- Actual: O(n) sanitize + wrap + markdown render per 30 ms tick -> O(n^2) total, on the asyncio UI loop.
- Impact: UI jank on long replies; bounded by MAX_TEXT_CHARS (100k) but heavy near it.
- Recommended fix: Track the rendered prefix; update incrementally.
- Missing test: A streaming-length benchmark/call-count on `_render_markdown`.

### [F-18-19] Dashboard renders "no active tasks" when the ledger read fails — failure looks like success
- Severity: Low
- Confidence: confirmed
- Category: ux
- Component: paa.tui.runner
- Status: **Resolved by PR #67:** `_gather_rows` reports read failures through the `errors` list and the dashboard renders `tasks_error` as "tasks unavailable — …".
- Location: src/paa/tui/runner.py:102-149 (`_gather_rows` catches Exception, logs `tui.rows_failed`, returns the rows it has), src/paa/tui/runner.py:1060-1075 + src/paa/tui/dashboard.py:130-140 (empty rows -> "no active tasks" panel; the Snapshot now carries `tasks_error`, rendered as "tasks unavailable — …")
- Root cause: Panel isolation (a good pattern) with no error surfacing into the snapshot the dashboard renders; the warning goes to structlog, not to the operator's screen.
- Trigger: Transient DB failure during a poll tick.
- Expected: The dashboard (which has a transcript channel) to show "ledger read failed" instead of an empty-state that reads as "all quiet".
- Actual: Silent zero-state for one tick (or as long as the failure lasts).
- Impact: The operator can misread an outage as an empty queue.
- Recommended fix: Thread a `snapshot.errors` list into the render (the pattern the five panels already use for "No data yet" honesty).
- Missing test: A raising ledger fake asserting the dashboard renders the failure.

### [F-18-20] No upper bound on the user message entering the model: a huge paste rides the prompt outside the budget
- Severity: Low
- Confidence: confirmed
- Category: robustness
- Component: paa.chat.loop / service
- Location: src/paa/chat/service.py:276-277 (only an empty-check), src/paa/chat/loop.py:1274-1277 (explicitly: "The user's message rides outside the budget"), src/paa/tui/chat/render.py:27 (MAX_TEXT_CHARS=100_000 bounds the *render* only)
- Root cause: Deliberate design (the message is the input, not assembled context) with no size validation anywhere on the send path.
- Trigger: Pasting a multi-megabyte log into the prompt.
- Expected: A stated maximum (the ledger already attests `text_chars`; a bound would make replay payloads predictable) with a friendly refusal.
- Actual: The full text goes to `think`; a provider will fail the turn (FAILED row, redacted reason — loud, not silent), and because remember runs after think, the paste is never persisted either.
- Impact: Bounded (loud failure), but the failure mode and the "budget" framing are unintuitive; echo turns accept it silently and re-emit it.
- Recommended fix: Enforce a configured max message length in `service.send` with microcopy.
- Missing test: send with an oversized message asserting a named refusal before any ledger row.

### [F-18-21] `paa tui` builds the runtime with `run_recovery=False` while presenting open lineages and gates
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: paa.tui.runner
- Location: src/paa/tui/runner.py:876 (`rt = await Runtime.build(run_recovery=False)`)
- Root cause: The dashboard displays AWAITING_HUMAN gates and open tasks produced by other processes, but never runs the boot sweep itself; that is presumably deliberate (recovery belongs to the daemon/CLI), yet nothing on the dashboard tells the operator that recovery state may be stale.
- Trigger: Opening `paa tui` after a crash, before `paa recover`/daemon boot.
- Expected: A doctor/panel row noting "recovery not run in this surface".
- Actual: Panels reflect raw head projections; interrupted work is shown without its unresolved status.
- Impact: Mild; the doctor panel does show backends but not the recovery posture.
- Recommended fix: One doctor row or footer hint.
- Missing test: Not warranted (Improvement-level).

### [F-18-22] Microcopy says "model error, retrying" even when the retry budget is exhausted and the breaker is opening
- Severity: Nit
- Confidence: confirmed
- Category: ux
- Component: paa.tui.chat.errors
- Root cause: One microcopy string serves both mid-retry and final-failure paths.
- Trigger: Third consecutive model failure.
- Expected: "gave up after 3 attempts; circuit opens" phrasing on the final failure.
- Actual: The screen claims a retry that is not going to happen.
- Impact: Small trust erosion in exactly the state where the operator needs accurate next actions (the follow-up line is accurate).
- Recommended fix: Two variants keyed on attempt index.
- Missing test: Assert microcopy for last-attempt failure.

### [F-18-23] Malformed time formats in the dashboard renderers
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: paa.tui.dashboard
- Location: src/paa/tui/dashboard.py:434 (both formats the finding cited now render `%H:%M:%S` — the `when_s` line was the second site; the `_fmt` helper that carried the stray-colon first site has since been removed)
- Root cause: Typo'd format strings.
- Trigger: Any `status`/`ledger` panel with a datetime.
- Expected: `HH:MM:SS`.
- Actual: e.g. `12::30:45` and `12::45`.
- Impact: Cosmetic; timestamps on the audit view are garbled.
- Recommended fix: Fix the two format strings.
- Missing test: test_dashboard.py's ledger test asserts content, not the timestamp shape.

## Tests inspected

- tests/chat/test_loop.py (419 LOC) — real end-to-end on the shipped echo seam: two-turn recall proof, ledger-before-effect ordering, payload discipline (secret never in payloads), token budget, cancel-mid-stream incl. recovery-sweep interaction (253-283), failure redaction, facade shape, streaming on/off. Strong.
- tests/chat/test_chat_events.py (612) — golden payloads, discriminator idempotency, phase inertness, tier-fold immunity, store round-trip, recovery sweep chat lineages. Strong.
- tests/chat/test_sessions.py (484) — episodic fence refusal rows, semantic-global with provenance, resume/end/list, total fold, replay properties, journal idempotency. Strong.
- tests/chat/test_context_bundle.py (257) + test_overlay_slot.py (104) — golden determinism, budget, quarantine exclusion, provider-slot swap. Strong.
- tests/chat/test_extensions.py (407) — five-gate install with real subprocess sandbox, zero-trace refusal, MCP parity, and a chat turn dispatching via a *manually wired* service (the gap in F-18-02 is precisely that this wiring is never the product's).
- tests/chat/test_replay_chaos.py (229) — Kill-9 style chaos on the turn path.
- tests/tui/test_chat_app.py (83) — one headless pilot e2e (mount -> prompt -> echo reply -> ledger rows); README:308 states this is the entire TUI e2e coverage ("1 headless e2e + 2 startup-budget smoke") — honest, but thin.
- tests/tui/test_console_app.py (573) — console flows through the pilot with the real gates; pins the install UX exactly as shipped (including `listing.index == 0` at line 271), which anchors F-18-03.
- tests/tui/test_console_service.py (483), test_chat_resilience.py (118, incl. cross-thread breaker clock), test_chat_startup.py (74, import budget), test_dispatcher.py (151), test_runner_smoke.py (192), test_runner_panels.py (152), test_dashboard.py (683), test_theme.py / test_theme_loader.py / test_theme_seam.py (924 combined).

Gaps recorded as findings: no test drives the product wiring between the console and chat turns (F-18-02), the flag-less gate command (F-18-01), plain-mode split-chunk sanitization (F-18-04), mid-turn session switch (F-18-05), ledger-screen refresh cost (F-18-06), quit-mid-turn (F-18-14), or any 10k-message performance envelope (F-18-06/07).

## Conclusions

The chat engine core is in notably good shape: ledger-before-effect ordering, opaque-message payload discipline, the cancel-not-failed contract with a shielded terminal row, the cross-session episodic fence with recorded refusals, and replay-deterministic prompt/bundle construction are all real, implemented as documented, and well tested offline. The two wave-2 cross-references both verify: the floor bypass is deliberate and confined (F-18-09), and the budget/router story is that chat is registry-direct with a packing-only ceiling (F-18-08).

The weaknesses concentrate at the seams, not the core. The most consequential defect is that the chat product never wires the extension surface (F-18-02): the TUI ships a console that installs "chat capabilities" the TUI's own turns can never call. The second is the dashboard's flag-less `gate` command recording a terminal rejection (F-18-01) — a one-line mapping bug with destructive reach. The third cluster is the plain surface's per-delta sanitization (F-18-04) and the console's unconditional unverified-opt-in (F-18-03), both of which weaken stated security postures at their edges. Performance findings (F-18-06/07/18) share one root shape: full-lineage or full-text recomputation on hot paths, which will surface exactly on the long conversations the design otherwise handles well (virtualized stream, bounded resume window).

TUI widget internals are sound: the one-widget virtualized MessageStream is careful about count/render consistency, sanitization is applied at every block boundary (the plain deltas are the exception), and the journal ring and drafts are bounded.

## Unresolved concerns

1. **Textual worker crash semantics (F-18-12)**: I did not run the app (read-only mandate); `exit_on_error=True` default behavior is per Textual's documented API, not verified against the pinned version's actual crash path. An orchestrator-side run of one pilot test with a raising `memory_snapshot` would settle it.
2. **Shielded CANCELLED write vs loop shutdown (F-18-14)**: whether `asyncio.run`'s shutdown actually destroys the detached shield task in the pinned Python/Textual combination needs an empirical quit-mid-write test; the code trace supports the race but not its probability.
3. **`paa pipeline run` chat service (src/paa/cli/pipeline.py:514)** wires `ChatService.from_runtime` (apparently with extensions/context_provider — out of my assigned scope to fully judge); if it does, the F-18-02 asymmetry is even sharper: a one-shot runner gets the capability door the interactive chat lacks. Worth a cross-module check by the orchestrator.
4. **Recovery-sweep UX for outcome-less chat turns**: the sweep deliberately skips chat lineages (tests/chat/test_loop.py:253-283), but I could not find any surface that tells the operator "your last turn before the crash never reached an outcome". Cross-module concern for the recovery/CLI owner.
5. **`ChatTurnFacade.random()` seeding from `session_id.hex[:16]` (src/paa/chat/loop.py:498)** is replay-deterministic but low-entropy per session; no chat path consumes `random()` today, so I recorded no finding — flagging in case a future consumer assumes cryptographic quality.
