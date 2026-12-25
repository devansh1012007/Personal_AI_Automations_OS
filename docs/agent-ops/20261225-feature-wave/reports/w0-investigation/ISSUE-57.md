# Issue #57 investigation — live streaming, loading animation, step/status indicators

Task ID: W0-57 (read-only investigation, wave 20261225-feature-wave, Task 2).
Repo clone: `/home/z/my-project/work/PAA` (Python 3.12, src-layout `src/paa`, tests in `tests/`).
Issue file: `issues/57.md` — "Chat/agent UX: live token streaming, loading animation, and visible step/status (retrieving, consulting, tool call, sub-agent, etc.)"

---

## Summary verdict

| Issue area | Verdict | One-liner |
|---|---|---|
| 1. Live token streaming (CLI `paa chat --plain`, TUI) | **Partial** | The delta plumbing is fully built and works on both surfaces — but the "deltas" are a *finished* reply sliced into 12-char chunks (`src/paa/chat/loop.py:390-404`); no provider streams real tokens (`ModelProvider.stream` exists but zero adapters override it; openai/ollama pin `"stream": False`). GUI: **no GUI surface exists** (the FastAPI app has no chat routes at all). |
| 2. Loading / activity animation | **Missing** | Only *static* wait indicators exist: TUI renders a static `"waiting for the model"` line + a static `▌` caret (`src/paa/tui/chat/widgets.py:87-90, 731-758, 771-781`); the plain loop prints a `"thinking… "` prefix after 0.3 s of silence (`src/paa/tui/chat/plain.py:114-120`). No spinner/animation widget exists anywhere in `src/paa/tui`. |
| 3. Step/status indicators derived from ledgered events | **Missing** (one primitive exception) | The only live status is `"[running skill X…]"` injected through the delta sink (`src/paa/chat/loop.py:1186-1189`) — inline text, not a panel. Everything else is *post-turn*: the TUI's post-completion system line + memory-rail update (`src/paa/tui/chat/app.py:939-953, 1011`), and the plain surface's on-demand `/details` (`src/paa/tui/chat/plain.py:581-606`, issue #55's collapsed diagnostics). No phase mapping from `MEMORY_RECALL_CONSULTED` / `MEMORY_SIGNAL_EXTRACTED` / `TOOL_CALL_*` to a live indicator; retries inside `ResilientChatModel` are invisible (`src/paa/tui/chat/resilience.py:1-23`). |

Prior merges: PR #243 (TUI incremental stream deltas, issue #125) and PR #239 (chat replay/episodic scale, issue #107) are verified present (see below); they covered *rendering* of deltas, not the three gaps above. PR #236 (dashboard in-place redraw, #211) touched the separate `paa tui` ops dashboard, not chat.

---

## What already exists (file:line evidence)

### The streaming seam, end to end (all built)

- `DeltaSink = Callable[[str], Awaitable[None]]` — `src/paa/chat/loop.py:121-122` ("``None`` means 'no streaming wanted'").
- `ChatModel` protocol: `async def reply(self, prompt, *, on_delta: DeltaSink | None) -> ChatReply` — `src/paa/chat/loop.py:205-217`.
- `ChatSettings.streaming: bool = True` — `src/paa/config.py:1372-1374` (env-tunable; "the ledger records the final reply either way; this only shapes the transport surface").
- `ChatService.send(session_id, text, *, on_delta=None)` — `src/paa/chat/service.py:266-328`; the sink rides `PipelineTask.params` (`{"turn_id": …, "on_delta": on_delta}`, `service.py:325`). Docstring: "echo chunks the finished reply; a provider with a native stream would feed real tokens" (`service.py:275-277`).
- `ChatLoop.run` wires the user sink: `user_delta = task.params.get("on_delta")` → wrapped collector sink → `facade.think(prompt, budget=…, on_delta=gate)` — `src/paa/chat/loop.py:1092-1153`; cancel shield re-raises with the partial reply recorded (`loop.py:1256-1265`).
- `EchoChatModel.reply` streams the deterministic reply in `_DELTA_CHARS = 12` chunks — `src/paa/chat/loop.py:358-374, 151-155`.
- `ProviderChatModel.reply` — `src/paa/chat/loop.py:390-404`: one `await self._provider.complete(request)`, then the finished text is sliced into 12-char pseudo-deltas. Module constant's own comment: "per-token SSE plumbing is a provider concern this wave does not own" (`loop.py:151-155`).
- CLI door: `paa chat` → TUI by default; `--plain` → `run_plain_session` — `src/paa/cli/chat.py:321-465` (plain branch at `cli/chat.py:385-415`, TUI at `434-464`).

### Plain terminal surface (`paa chat --plain`) — live delta rendering exists

- `PlainChat._drive` builds a per-turn sink with a `TerminalSanitizer` and writes each sanitized delta raw to the terminal as it arrives — `src/paa/tui/chat/plain.py:459-502` (sink at `plain.py:475-485`).
- Wait indicator: `_THINKING_AFTER_SECONDS = 0.3`, `_THINKING_PREFIX = "thinking… "` printed on the reply line only if the first delta is late — `plain.py:114-120`, logic at `plain.py:476-485`. (Never animated, and "Never the word 'streaming': nothing is streaming yet" — the constant's own comment.)
- Collapsed diagnostics: per-turn diagnostics stay collapsed until `/details` (issue #55); `/details full` adds the memory rail — `plain.py:581-606`, `/details` in `PLAIN_SLASH_COMMANDS` at `plain.py:84-92`.
- Cancel contract: Ctrl+C stops the streaming turn and waits out the shielded unwind — `plain.py:341-423`.

### TUI surface — post-#243 incremental streaming exists and is pinned

- `ChatApp.send_turn` appends the user block plus an empty *streaming* assistant block, then creates the drive task — `src/paa/tui/chat/app.py:877-911` (`stream.append_message(ROLE_ASSISTANT, "", streaming=True)` at `app.py:904`).
- Throttled sink: per-turn `TerminalSanitizer`, `~30 ms` flush (`_STREAM_FLUSH_SECONDS = 0.03`, `app.py:121-122`), appends only the *new* clean suffix — `_make_sink` at `app.py:965-994`, `_flush_stream` at `app.py:996-1009` (issue #125 / PR #243's O(delta) fix).
- `MessageStream.append_streaming(suffix)` (incremental, un-settled-tail re-wrap) — `src/paa/tui/chat/widgets.py:327-350`; `finalize_streaming` replaces the streamed text with the ledger's authoritative reply at turn end — `widgets.py:352-369` (called from `app.py:940`); `mark_cancelled` — `widgets.py:371-379`.
- Pending indicator (issue #53): the live empty block renders `"waiting for the model"` + a caret until the first delta — `widgets.py:87-90` (`_WAITING_TEXT`), render at `widgets.py:731-758`, `is_awaiting_first_delta` at `widgets.py:416-421`; streaming caret `▌` at `widgets.py:771-772, 781, 815-816`.
- Post-turn status (not live): on completion the app writes one dim system line ("recalled N fact(s) · signals M · budget X/Y tokens") and updates the memory rail — `app.py:939-953`, `_update_rail` at `app.py:1011+`; `MemoryRail.set_consulted/set_captured/set_budget` — `widgets.py:916-962`. Completion-only accessibility notification — `app.py:1082-1094`.
- Chat screen layout: `ChatHeader` + `MessageStream` + `MemoryRail` + `Composer` + `Footer` — `src/paa/tui/chat/screens.py:171-177`; rail hidden below 96 columns (`screens.py:204-206`). **There is no status/phase row and no spinner widget.**
- Ledger view: `/ledger` screen is a manual-`r`-refresh read of the session's events — `screens.py:511-632`; no live polling/timer anywhere in the chat TUI.

### Provider layer — the streaming *contract* exists, no adapter implements it

- `ModelProvider.stream(request) -> AsyncIterator[str]` — `src/paa/models/base.py:1708-1726`: default implementation awaits `complete()` and yields the whole body as **one** chunk; "Providers backed by a token-streaming endpoint override this to yield real deltas as they arrive; the neutral contract is only that the concatenation of the chunks equals the completion text."
- Discovery provenance states the fact verbatim: "``streaming`` — false. No adapter overrides ``ModelProvider.stream``; the base default yields one chunk, and the openai/ollama request bodies pin ``"stream": False`` outright." — `src/paa/models/discovery.py:17-19`; descriptor fact `"streaming": False` at `discovery.py:156`; `"streaming"` is a closed `FACT_KEYS` entry — `src/paa/models/provider_descriptor.py:74-87`.
- Request bodies pin non-streaming: openai-compatible `"stream": False` — `src/paa/models/openai_compatible_provider.py:318`; ollama `"stream": False` (mandatory per its comment) — `src/paa/models/ollama_provider.py:151-165`; anthropic and gemini have no streaming path at all (`anthropic_provider.py`: zero matches for "stream"; gemini calls `:generateContent`, `gemini_provider.py:70, 167, 199`).
- Negotiation: "`streaming` … has **no v1 trigger**" and the seam comment "SEAM (wave6-streaming, spec §6/WS6): a typed streaming request shape adds the ``streaming`` requirement here the same way" — `src/paa/models/negotiation.py:277-282, 296-297`.

### Ledgered events that could drive phases (all already emitted)

- Chat vocabulary — `src/paa/core/types.py:293-300`: `CHAT_SESSION_STARTED/ENDED`, `CHAT_TURN_PROPOSED`, `CHAT_TURN_COMPLETED`, `CHAT_TURN_FAILED`, `CHAT_TURN_CANCELLED`, `MEMORY_RECALL_CONSULTED` (= "retrieving/recall"), `MEMORY_SIGNAL_EXTRACTED` (= "writing memory").
- Tool calls — `core/types.py:260-263`: `TOOL_CALL_PROPOSED/DENIED/COMPLETED/FAILED`. Chat skill calls (`@use-skill`) journal exactly these through the coder's `LedgerToolJournal` on a fresh lineage — `src/paa/chat/extensions.py:876-948` (`journal.before(ctx)` → `TOOL_CALL_PROPOSED` at `extensions.py:921`, denied at `948`).
- Sub-agents (task pipeline, not chat turns): `SUBAGENT_DISPATCH_ASSIGNED/REFUSED` — `core/types.py:431-432`; `SUBAGENT_CHILD_STARTED/FINISHED/FAILED/…` — `core/types.py:514-518`.
- Emitter methods on the session journal — `src/paa/chat/session.py:342-554` (`turn_proposed` 392, `turn_completed` 413, `turn_failed` 451, `turn_cancelled` 469, `recall_consulted` 495, `signal_extracted` 529). Chat flow order in `ChatLoop.run` — `src/paa/chat/loop.py:1081-1273` (propose 1090 → recall 1102-1103 → bundle 1111 → think 1149 → remember 1215-1219 → completed 1232).
- Retry/error surface: `ResilientChatModel` (retry + backoff + circuit breaker) lives *inside* the chat model seam so "a retry never writes a second ledger row" — `src/paa/tui/chat/resilience.py:1-23` (wired per-surface in `src/paa/tui/chat/wiring.py:137-148`).
- Ledger read APIs that could power a live tail: `LedgerStore.events_since(since, event_types=…)` — `src/paa/ledger/store.py:501-529`; `read_correlation` — `store.py:341`.

### Tests that pin current behavior (must not regress)

- Chat loop/streaming: `tests/chat/test_loop.py` — `test_streaming_on_delivers_the_reply_in_chunks` (line 388), `test_streaming_off_delivers_no_deltas` (409), `test_cancel_records_cancelled_with_partial_reply` (213), `test_recorded_cancel_resolves_the_proposal_for_the_sweep` (253), `test_two_turn_flow_order_is_ledgered_before_effects` (117).
- Chat ledger events (golden payloads, hash chain, sweep): `tests/chat/test_chat_events.py` — `test_eight_golden_payloads_are_pinned` (212), `test_journal_writes_the_golden_payload_and_discriminator` (229), `test_payloads_carry_no_verbatim_message` (249), sweep pins (474-583).
- Chat scale (PR #239): `tests/chat/test_scale.py` — bounded ledger reads (108-313).
- Plain surface: `tests/tui/test_plain.py` — `test_slow_first_delta_prints_the_thinking_prefix` (405), `test_instant_first_delta_stays_clean` (417), `test_diagnostics_are_collapsed_until_details_is_asked_for` (828), `test_cancel_waits_out_the_shielded_unwind` (257), sanitizer chunk-boundary property (340).
- TUI app streaming (PR #243): `tests/tui/test_chat_app.py` — `test_the_live_stream_sanitizes_each_delta_once` (474), `test_the_stream_sanitizer_is_per_turn` (522), `test_cancel_mid_escape_keeps_the_partial_text_without_leaking_state` (562), `test_finalize_streaming_replaces_the_streamed_text_with_the_ledger_reply` (616), `test_pending_indicator_appears_and_the_first_delta_clears_it` (1163), `test_escape_clears_the_pending_indicator` (1205).
- Stream widget internals: `tests/tui/test_widgets.py` — `test_streaming_flushes_do_not_scan_the_block_list` (192), `test_append_streaming_wraps_only_the_unsettled_tail` (222), `test_append_streaming_matches_the_full_replace_path` (270).
- Sanitizer: `tests/tui/test_render.py`; resilience: `tests/tui/test_chat_resilience.py` (66-145); CLI door: `tests/cli/test_chat_startup_refusals.py` (92, 121, 143, 161), `tests/cli/test_chat_log_rotation.py`, `tests/cli/test_chat_console_cli.py`, `tests/cli/test_theme_door.py`; import budget: `tests/tui/test_chat_startup.py` (152, 205 — the plain loop's module-scope imports are pinned).
- Provider stream contract: `tests/models/test_streaming.py` (12-37 — default `stream()` concatenation equals the completion).
- Skill-status pin: `tests/chat/test_extensions.py:642-672` — asserts `"running skill greeter" in streamed` (line 670), i.e. the *inline status via the delta sink* is currently pinned; migrating it to a status channel must update this test.

### Docs

- README: `paa chat` line at `README.md:62`; status rows `README.md:313-314`; generated status block `README.md:328-331` (`scripts/status.py`).
- AGENTS.md gate order (ruff → mypy → pytest) `AGENTS.md:22-28`; zero-baseline rule `AGENTS.md:39-48`; adding an `EventType` rule `AGENTS.md:88-95`; LIKE helper rule `AGENTS.md:110-128`; testing conventions `AGENTS.md:167-195`; scripted-model injection `AGENTS.md:209-221`.

---

## What is missing (mapped to the issue's 3 requested areas)

### 1. Token streaming — missing at the *provider* layer; presentation layer is done

- **Missing: real per-token streaming.** `ProviderChatModel.reply` calls `complete()` once and slices the finished text (`src/paa/chat/loop.py:390-404`); every provider adapter sends non-streaming request bodies (`openai_compatible_provider.py:318`, `ollama_provider.py:151-165`; anthropic/gemini have no stream path); the neutral `ModelProvider.stream()` default yields one chunk (`models/base.py:1708-1726`), and discovery records `streaming: false` as a statically-verified fact (`models/discovery.py:17-19, 156`). So on a real (non-echo) model, the user sees nothing until the *entire* reply has returned, then a fast typewriter replay. With `echo` the chunking looks live but is synthetic.
- **Missing: any GUI surface.** There is no GUI to stream into: the FastAPI app exposes tasks/ledger/memory only, no chat routes (`src/paa/api/app.py:159-450`). The issue's "GUI surfaces" clause has no target in this repo today.
- Done and verified: `paa chat --plain` live delta printing (`plain.py:475-485`) and TUI incremental streaming (PR #243: `app.py:965-1009`, `widgets.py:327-369`).

### 2. Loading / activity animation — missing

- The TUI's wait indicator is static text ("waiting for the model", `widgets.py:87-90, 738-748`) plus a static caret; nothing animates on a timer. Grep over `src/paa/tui` for `spinner|loading|activity` finds no hits (only unrelated cursor-escape handling in `runner.py`, `composer.py`).
- The plain surface's `"thinking… "` prefix is a one-shot string, not an animation (`plain.py:114-120`), and only appears after 0.3 s of silence.
- No `textual.widgets.Spinner` (or equivalent) is mounted anywhere; `ChatScreen.compose` has no status row at all (`screens.py:171-177`).

### 3. Process step/status details — missing (real events exist; nothing surfaces them live)

- No phase indicator derives from the ledgered chat events. The events exist (`MEMORY_RECALL_CONSULTED`, `MEMORY_SIGNAL_EXTRACTED`, `TOOL_CALL_*`, `CHAT_TURN_*` — `core/types.py:260-263, 293-300`) and are emitted at known points (`chat/session.py:342-554`, `chat/loop.py:1081-1273`, `chat/extensions.py:920-948`), but no surface reads or receives them during a turn. The LedgerScreen is a manual-refresh, after-the-fact table (`screens.py:511-632`).
- The one live status that exists is a hack through the *reply* sink: `await user_delta(f"[running skill {directive.name}…]\n")` — `src/paa/chat/loop.py:1186-1189` — which prints as reply text (deliberately excluded from the recorded partial reply, but still inline in the transcript, not a status panel, and only for the `@use-skill` directive path).
- Retry/error phases are invisible: `ResilientChatModel` retries with backoff inside the seam (`resilience.py:1-23, 71-120`) — by design it writes no ledger row, but it also has no callback to tell the UI an attempt is being retried.
- "Details panel wiring": the plain surface has `/details` (on-demand, `plain.py:593-606`); the TUI has no `/details` at all (slash set is `app.py:182-289`; closest is the post-turn `/context` packet modal, `app.py:227-235`). Nothing live.

---

## Recommended implementation plan

Two phases; phase 1 delivers all three visible asks without touching the provider layer; phase 2 (optional, larger) makes tokens genuinely live. Splitting keeps the frozen provider facts honest (`discovery.py:17-19`).

### Phase 1 — status channel + spinner on both surfaces (no provider changes)

1. **Create `src/paa/chat/status.py`** (new, pure functions + type aliases, no heavy imports — `tests/tui/test_chat_startup.py` pins module-scope import weight of `paa.tui.chat.plain`):
   - `StatusSink = Callable[[str, Mapping[str, Any]], Awaitable[None]]` (phase name + optional detail, e.g. `("tool_call", {"skill": "web_search"})`).
   - `PHASE_LABELS: Final[Mapping[str, str]]` mapping phase keys to the issue's wording: retrieving/recall → `MEMORY_RECALL_CONSULTED`, consulting context (bundle), thinking, tool call (which tool), sub-agent (which agent), writing memory → `MEMORY_SIGNAL_EXTRACTED`, error/retry. One source shared by the loop, the plain loop, the TUI, and the `/details`-style views — the repo's "one bound, one helper" style (`plain.py:97-102` is the precedent).
2. **Modify `src/paa/chat/service.py`** — `send(..., on_status: StatusSink | None = None)`, threaded into `PipelineTask.params` next to `on_delta` (`service.py:321-326`).
3. **Modify `src/paa/chat/loop.py`** — in `ChatLoop.run` read `task.params.get("on_status")` (mirroring `user_delta` at `loop.py:1093`) and fire phases at the same code points where the matching ledger rows are appended: `retrieving` before `facade.recall` (`loop.py:1102`), `consulting context` around the bundle build (`loop.py:1111`), `thinking` around `facade.think` (`loop.py:1149, 1202`), `tool call` around `facade.use_skill` (`loop.py:1191`) — **replacing the inline `user_delta("[running skill …]")` hack at `loop.py:1186-1189`** with the status channel (keeps the existing "status never enters the partial reply" rule), `writing memory` around `facade.remember` (`loop.py:1215-1219`), `error`/`cancelled` in the exception arms (`loop.py:1256-1273`). Statuses must be transport-only: no ledger writes (the `streaming` knob's own rule, `config.py:1372-1374`; golden payload pins in `tests/chat/test_chat_events.py`).
4. **Modify `src/paa/tui/chat/resilience.py`** — optional `on_retry` hook fired between attempts ("error/retry (attempt n)"); **do not** add ledger rows for retries (the module's contract, `resilience.py:5-10`).
5. **TUI — status row + spinner**:
   - New widget `StatusLine` (a `Static`, height 1) in `ChatScreen.compose` — `src/paa/tui/chat/screens.py:171-177` — updated from the status sink via the app's existing message flow; plus `textual.widgets.Spinner` mounted next to it while a turn is live. **No new dependency**: Textual ≥8.0 is the `[tui]` extra (`pyproject.toml:67`) and `uv.lock` pins textual 8.2.8 (`uv.lock:3359-3360`), which ships `Spinner`.
   - Wire `ChatApp` (`src/paa/tui/chat/app.py`): build the status sink in `send_turn`/`_drive_turn` (`app.py:877-963`), clear it on completion/cancel/failure; keep the Esc-cancel and one-turn-at-a-time guards intact.
6. **Plain surface** — render phase transitions as dim one-line notes (reuse `_note`/`_print_dim`, `plain.py:768-795`) or rewrite a single `\r` status line above the reply label; keep `/details` behavior unchanged (`plain.py:581-606`).
7. **Tests to create/extend**:
   - Create `tests/chat/test_status.py` — phase order pinned against a scripted model; statuses never appear in ledger payloads, the reply text, or the recorded partial reply; `on_status=None` is a no-op; the `[running skill …]` inline text is gone from the reply stream and appears as a status.
   - Extend `tests/tui/test_chat_app.py` (status line appears during a turn, cleared at completion), `tests/tui/test_plain.py` (phase lines print, `/details` unchanged), `tests/tui/test_chat_resilience.py` (retry hook fires).
   - Re-run the existing pins above — none of them should need edits except `tests/chat/test_extensions.py:642-672`, which pins the inline `"running skill greeter"` delta text (`:670`) and must be updated to assert it on the status channel instead.

### Phase 2 (separate PR) — genuine provider token streaming

1. Override `ModelProvider.stream` in `src/paa/models/openai_compatible_provider.py` (body `"stream": True` + SSE `data:` parsing; aggregate usage) and `src/paa/models/ollama_provider.py` (NDJSON stream). Anthropic/Gemini can follow or stay non-streaming — the base default keeps them callable (`models/base.py:1708-1726`).
2. Rewire `ProviderChatModel.reply` (`src/paa/chat/loop.py:390-404`) to consume `provider.stream()` and forward real deltas to `on_delta` (usage from the final usage frame; fall back to the current accounting when absent). `EchoChatModel` stays deterministic.
3. Update the *verified facts* honestly: `discovery.py:17-19, 156` (`streaming: false`) must become per-adapter truth, and `tests/models/test_discovery.py`, `tests/models/test_streaming.py`, `tests/models/test_provider_conformance.py` extended accordingly. `negotiation.py:296-297`'s wave6-streaming seam note gets updated in the same stroke.
4. The GUI clause: out of scope — no GUI/chat API exists (`api/app.py` has no chat routes); note it in the PR body rather than building one.

---

## Risks & conventions

- **Gate**: `ruff check src tests` (line-length 100, `S` on; no new `# noqa`), `mypy src` strict zero-baseline, `pytest tests/ -q` — `AGENTS.md:22-48`. `asyncio_mode = "auto"`, function-scoped fixtures — `AGENTS.md:167-170`.
- **No new dependencies**; `uv.lock` is frozen — the spinner must come from Textual itself (already the `[tui]` extra, `pyproject.toml:67`).
- **README status block**: if src/tests file counts change (new `status.py`, new test files), regenerate via `scripts/status.py` — `README.md:328-331`; the per-subsystem rows (chat core 135 / TUI 222, `README.md:313-314`) will shift and must be updated in the same PR.
- **No editing `.github/workflows`** (repo rule; `tests/ci/` pins workflow shape).
- **LIKE patterns** only through `storage/relational/like.py` helpers if any new ledger query interpolates text — `AGENTS.md:110-128`.
- **Conventions tests** live in `tests/conventions/` (import conventions, docs references) — new modules must satisfy `tests/conventions/test_import_conventions.py`.
- **No new `EventType`s needed** — and adding one would cost `core/types.py` + `ledger/replay.py` `_PHASE_MAP` + emitters + ledger test updates (`AGENTS.md:88-95`). The status channel rides task params + sinks, like `on_delta` today.
- **Ledger invariants**: never append outside the store transaction; payload shapes are golden-pinned (`tests/chat/test_chat_events.py:212, 229`); replay determinism means the status channel must write nothing to the ledger.
- **Import budget**: `paa.tui.chat.plain` module-scope imports are pinned (`tests/tui/test_chat_startup.py:152, 205`) — keep `status.py` light or import it lazily in the plain path.
- **Docstrings are long and load-bearing** (RFC/ADR rationale) — `AGENTS.md:231-233`; match the house style.
- Esc-cancel contract, "one turn at a time" guard, and the finalize-with-ledger-reply safety (`app.py:940`, `widgets.py:352-369`) must survive — they are all pinned by named tests above.

## Scope boundary (what NOT to do)

- Do **not** rewrite the TUI or `MessageStream` — PR #243's incremental path is correct and pinned; only *add* the status row/spinner.
- Do **not** add dependencies (no spinner/animation libs, no new HTTP clients for SSE — `models/_http.py` already owns transport).
- Do **not** add ledger rows for retries/status (breaks the resilience module's stated contract and the golden payload pins).
- Do **not** build a GUI/web chat surface — none exists; the issue's GUI clause is unanswerable in this repo today.
- Do **not** touch `.github/workflows`, the `paa tui` ops dashboard (PR #236's territory), or the coder/agent loop (`paa agent`) — the issue's chat surfaces are `paa chat` TUI + `--plain`.
- Do **not** change chat event payload shapes or the `CHAT_*` event vocabulary.

## Open questions

1. **Phase 2 in this wave?** The repo deliberately defers real SSE streaming twice (`chat/loop.py:151-155`, `models/negotiation.py:296-297` "wave6-streaming"). Is issue #57 satisfied by the status/spinner/animation work (phase 1) with streaming presentation already built, or does the implementation PR need openai/ollama `stream()` overrides too?
2. **Sink vs ledger polling**: should the phase indicator be driven by an `on_status` sink (matches the existing `on_delta` design, zero ledger reads, real-time) or by polling `LedgerStore.events_since` (`ledger/store.py:501-529`, more literally "derived from ledgered events" but laggy and heavier)? Recommendation: sink, with the label map keyed by the *same* event vocabulary so the mapping is provably derived from real events.
3. **TUI status placement**: a new height-1 `StatusLine` row on `ChatScreen` vs reusing the memory rail's header vs the Composer placeholder — layout changes will touch `tests/tui/test_screens.py`-style expectations; which placement does the wave want?
4. **Plain-surface animation**: is a static phase line sufficient there (no ticker thread fighting `input()`/readline), or is an actual animated spinner wanted (needs a `\r`-rewriting ticker on the loop thread)?
5. **Retry visibility**: confirm the `on_retry` hook in `ResilientChatModel` is wanted given the breaker already reports `/doctor` and `CircuitOpenError` microcopy — it is currently silent *between* attempts.
6. **`[running skill X…]` migration** (verified): `tests/chat/test_extensions.py:670` asserts the string arrives *in the streamed deltas* — that pin must move to the status-channel assertion in the same PR (the test's own docstring, `test_extensions.py:640`, says "Directive text never reaches the user's stream; status does", so the intent is already status-shaped).
