# PAA OpenTUI & Headless Control-Plane Roadmap v2 (Waves 6–10)

> **Purpose:** Persistent, compaction-safe specification, UX Engineering Handbook contract, and live progress tracker for completing the full professional AI coding TUI + headless CLI stack on `Personal_AI_Automations_OS` (`paa` v4.2.0).

## 0. Hard Engineering & CI Invariants

- **GitHub Identity:** Author/committer `devansh1012007` (`devansh1012007@users.noreply.github.com`).
- **PR Workflow:** 1 PR per wave, `gh pr merge --auto --squash`, never bypass branch protection or force-merge. Commit frequently in small, verified increments.
- **Doc-Pinned Line Numbers (NEVER shift):**
  - `src/paa/ledger/store.py` (line 145 `async def append(` — only append below line 690)
  - `src/paa/api/app.py`, `src/paa/config.py`, `src/paa/cli/chat.py` (preserve top/middle lines)
- **Conventions & CI Gates (Zero-Findings Gate):**
  - `cd tui && bun x tsc -p tsconfig.json --noEmit` -> 0 errors
  - `cd tui && bun test` -> 100% pass
  - `.venv/bin/ruff check src tests` -> 0 findings
  - `.venv/bin/mypy src` -> 0 errors
  - `.venv/bin/pytest -q` (targeted + conventions suites) -> 100% pass
  - `.venv/bin/python scripts/status.py --write && .venv/bin/python scripts/status.py --check` -> pass whenever Python files/tests change
  - `gitleaks detect --source . --no-banner --log-opts="--full-history HEAD"` -> 0 leaks (never use `sk-*` or high-entropy fake secrets in tests; never commit PATs)
  - Do NOT touch `tui/package.json` or `tui/bun.lock` unless strictly needed so `bun install --frozen-lockfile` stays green.
  - Never add unregistered `if TYPE_CHECKING:` blocks (`tests/conventions/test_import_conventions.py`).

## 1. Completed Baseline (Waves 1–5 + Nit Pass)

| Wave | PR | Status | Scope |
| --- | --- | --- | --- |
| Wave 1 | #601 | MERGED | Control-plane bridge: ledger listener bus, `settings_bridge.py` (147 fields/14 topics), `providers_bridge.py` (configured-only + CRUD), `control_plane.py` (REST + fail-closed WS). |
| Wave 2 | #602 | MERGED | OpenTUI Bun workspace (`tui/`), `ControlPlaneClient`, SolidJS store, 15-element chrome shell, `opentui_launcher.py`, CI `tui-opentui` job. |
| Wave 3 | #603 | MERGED | 11-feature `ComposerEngine`, `/ @ ! $ #` triggers, 45-command registry (`paa --help` parity), `AutocompletePopup`, `CommandPaletteModal`. |
| Wave 4 | #604 | MERGED | Four-tier control-plane views: Tier 0 `NewsAiView`, Tier 1 `DashboardView` + inline Gate Resolver, Tier 2 `TaskPlannerView`, Tier 3 `SubAgentView` + `SubAgentPickerModal`. |
| Wave 5 | #605 | MERGED | `/model` (`ModelModal`: configured-only Tab 1 + Provider CRUD/Probe Tab 2) & `/settings` (`SettingsModal`: all-147-variables studio with masked keydown secret capture). |
| Review Nits | #606 | OPEN (13/14 green; `gate (all)` `Event loop is closed` flake/teardown; awaiting fresh PAT) | 3-agent review + fix pass across backend, TUI core (`tui/src/utils/sanitize.ts`, reactivity, WS validation), and Wave 4–5 views. 87/87 Bun tests, 154 targeted/conventions pytest pass. |

## 2. Non-Negotiable UX Engineering Handbook Principles

1. **Attention Management:** Minimize supervision effort. Never force users to scroll to find latest activity, guess if an agent is working, lose drafts when opening dialogs, or approve opaque actions.
2. **Visual Hierarchy & Semantic Color System:** 4 levels (`primary`, `secondary`, `muted`/`tertiary`, `attention`). Distinct semantic tokens (`primary`, `secondary`, `muted`, `success`, `warning`, `danger`, `info`, `border`, `surface`, `focus`). Always pair color with explicit text labels (`COMPLETED`, `RUNNING`, `AWAITING APPROVAL`, `FAILED`, `IDLE`) — never rely on color or symbols alone.
3. **Composer Anchored & Draft-Preserving Invariant:** Composer stays fixed at bottom; modals, model switches, agent switches, settings edits, and failed submissions MUST NEVER discard unsent composer text or attachments.
4. **Progressive Disclosure & Evidence-Based Progress:** Collapsed tool cards by default with expandable full output; never mark planned work as completed without execution evidence.
5. **Predictable Scrolling:** Auto-follow only when at bottom; never force-scroll when reading history; show unseen activity count when scrolled up.
6. **Immutable Permission Approvals:** Approvals bind to immutable request IDs/payloads; default focus on safe choice; `Esc` safely closes/rejects; stale/cancelled requests cannot execute.
7. **Responsive Breakpoints & Terminal Safety:** Usable at 50–200+ columns (`<60` emergency compact, `60–79` narrow, `80–119` standard single-pane, `120–159` optional narrow sidebar, `160+` full layout). Always restore terminal state on exit, SIGINT/SIGTERM, and uncaught exceptions. Support `NO_COLOR`, `TERM=dumb`, and `--plain` fallback.

## 3. Phased Wave Plan (Waves 6–10)

### Wave 6 — Headless `paa exec` CLI, Streaming/Observability Core & Transcript Verbosity (`P0`) — `[x] COMPLETE`
- [x] **6A. Headless CLI (`src/paa/cli/exec_cmd.py` + `src/paa/cli/main.py`):**
  - `paa exec "<prompt>"` and `paa exec resume <SESSION_ID> ["<prompt>"]`
  - Flags: `--json` (JSONL structured event stream + final envelope), `--model`, `--approval-mode ask|plan|accept_edits|bypass`, `--workspace`/`--cwd`, `-o`/`--output <path>`, `--timeout <seconds>` (run-level wall-clock timeout), `--yes`
  - Stdin piping (`cat error.log | paa exec "analyze"`) when stdin is non-TTY
  - Stable documented exit codes (`0` success, `1` execution/model error, `2` usage/validation error, `3` policy denied, `4` timeout/cancelled)
  - Unit & CLI integration tests (`tests/cli/test_exec_cli.py`)
- [x] **6B. Streaming, Thinking State, Attachment Forwarding & Retry/Stop (Backend + OpenTUI):**
  - Backend: accept `attachments: list[str]` in `POST /api/v1/control-plane/chat/sessions/{id}/turns` and inject bounded workspace-validated file context safely into turn input; add `duration_ms` on turn responses; expose `POST /api/v1/control-plane/chat/sessions/{id}/turns/stream` (NDJSON/SSE incremental chunks + thinking/tool lifecycle events)
  - OpenTUI: `ControlPlaneClient.sendTurnStream()` with `AbortController`, incremental streaming text renderer in `NewsAiView`/`TranscriptPane`, explicit execution-state indicator (`Ready` / `Thinking` / `Calling tool` / `Executing` / `Waiting approval` / `Retrying` / `Failed` / `Cancelled`), **Stop** (`Esc` or `[Stop]` button) to abort active turn/shell, **Retry** action on failed turns, and forward `state.attachments` chips into `sendTurn` (plus `[+ Attach]` quick picker)
- [x] **6C. 4-Level Transcript Verbosity (`Compact` / `Normal` / `Detailed` / `Debug`) + Error/Warning Callouts:**
  - Store state `transcriptVerbosity: "compact" | "normal" | "detailed" | "debug"` (default `"normal"`), `/verbosity [level]` slash command, header/footer indicator, and keyboard cycle (`Ctrl+V` or palette)
  - Filter/expand transcript items & tool cards cleanly across all 4 levels; dedicated reusable `ErrorPanel` / `WarningPanel` (`tui/src/components/ErrorWarningPanel.tsx`) with actionable `[Retry]` / `[Copy]` buttons and turn `duration_ms` (`tui/test/wave6_streaming_verbosity.test.tsx`)

### Wave 7 — Diff Viewer & Code Review Interface (`P0`) — `[x] COMPLETE`
- [x] Backend git diff control-plane endpoints (`GET /api/v1/control-plane/git/diff`, `POST /api/v1/control-plane/git/revert-file`) supporting `scope=all|unstaged|staged|last_turn`, optional `base_branch`, per-file `+/-` counts, unified hunks, and live refresh
- [x] Dedicated OpenTUI `DiffViewerView` (`tui/src/views/DiffViewerView.tsx`, `tui/src/utils/diff_format.ts`, `/diff`): file tree with status (`M`/`A`/`D`) + `+/-` counts, scope filter pills (`[All]`, `[Unstaged]`, `[Staged]`, `[Unreviewed]`), unified vs side-by-side split toggle, file & hunk keyboard navigation, syntax-tinted diff lines, reviewed/unreviewed toggle (`r`), file-level revert with confirmation, and final review summary card (`tui/test/wave7_diff_viewer.test.tsx`)

### Wave 8 — Unified Dialogs, Custom `.paa/commands/*.md`, Which-Key & Theme/Keymap Customization (`P1`) — `[x] COMPLETE`
- [x] Reusable `ModalShell` primitive (`tui/src/components/ModalShell.tsx`) with modal stack + focus save/restore invariant
- [x] Dialogs: `SessionPickerModal` (`/sessions`, `/resume`, `Ctrl+O`), `ConfirmModal` (guards destructive actions like provider removal & file revert), `SearchModal` (`Ctrl+F` transcript/tool search + next/prev), `HelpModal` (`?` contextual shortcuts), `ThemePickerModal` (`/theme` with live preview + light/dark/high-contrast themes in `tui/src/theme/palette.ts`)
- [x] Custom slash commands loader (`tui/src/commands/custom_loader.ts`, `.paa/commands/*.md` project + `~/.paa/commands/*.md` global) with YAML frontmatter + argument completion in `AutocompletePopup` & `CommandPaletteModal`
- [x] `Ctrl+X` leader key + **Which-Key** overlay (`tui/src/components/WhichKeyOverlay.tsx`, `LEADER MENU`) + persisted custom keybindings (`tui/src/keymap/custom_keymap.ts`, `~/.paa/keymap.json`) (`tui/test/wave8_dialogs_commands_keymap.test.tsx`)

### Wave 9 — Agent Command Center & Monitoring Panels (`P1/P2`) — `[x] COMPLETE`
- [x] Unified global `AgentMonitorView` (`tui/src/views/AgentMonitorView.tsx`) covering running/waiting/completed agents across tasks, background processes, event stream, and status badges
- [x] `ContextCostPanel` (`tui/src/components/ContextCostPanel.tsx`: loaded instructions/attachments/token breakdown + `/compact` + model/agent spend summary) and `NotificationCenter` (`tui/src/components/NotificationCenter.tsx`: non-blocking inline toast + history drawer)
- [x] Queued prompts UI (`tui/src/components/PromptQueueBar.tsx`: reorder, remove, steer now) + explicit `Stop` / `Steer` / `Queue` composer states while agent is running (`tui/test/wave9_monitoring_panels.test.tsx`)

### Wave 10 — TUI Polishing Wave (UX Engineering Handbook Craft Pass) — `[x] COMPLETE`
- [x] **Visual Design System & Typography (10A):** Unicode display-width alignment (`tui/src/utils/unicode.ts`: `charDisplayWidth`, `stringDisplayWidth`, `truncateByWidth`, `padToWidth`, `formatOsc8Link`), terminal control sanitization (`tui/src/utils/sanitize.ts`), structured Markdown parser & aligned CJK table renderer (`tui/src/utils/markdown_render.ts`), `<MarkdownBlock />` (`tui/src/components/MarkdownBlock.tsx`) wired into `TranscriptPane.tsx` for assistant/news_ai replies with language badges & syntax tinting
- [x] **Scroll Predictability, Session Timeline & Modal Hardening (10B/10D):** `SessionTimelineBar.tsx` with paused follow-output indicator, `unseenMessagesCount`, `[↓ Jump to latest (N new)]` / `[↓ Resume follow]`, and clickable milestone pills wired into `App.tsx`; keyboard-only right `"fields"` pane in `SettingsModal.tsx` (`Tab`, `↑`/`↓`, `Space`/`Enter`, `r`, `Esc`); overlapping save-race guard in `ModelModal.tsx`
- [x] **Permission Dialog Hardening (10D):** In-flight gate resolution dedup lock (`inFlightGateResolutions`) in `App.tsx` preventing duplicate concurrent `clearTaskGate` calls for the same `taskId`
- [x] **Terminal Reliability & Capability Detection (10C/10D):** `tui/src/utils/terminal_caps.ts` (`NO_COLOR`, `TERM=dumb`, `COLORTERM`, `PAA_REDUCED_MOTION`, `PAA_SCREEN_READER`, `PAA_ASCII`, OSC-8 detection, `getStatusIcon` ASCII fallback, `formatOscTitle`, `setTerminalTitle`, `TERMINAL_RESTORE_SEQUENCE`), dynamic terminal window title updates in `App.tsx`, and crash-safe restoration in `tui/src/index.tsx`
- [x] **UX Testing Matrix (10D):** `tui/test/wave10_ux_polish_matrix.test.tsx` covering 7 terminal dimensions (`50x15`, `80x24`, `100x30`, `120x36`, `160x48`, `200x60`, `120x18`), Unicode/OSC-8, Markdown & CJK tables, keyboard-only `SettingsModal`, race-safe `ModelModal`, scroll-follow & `SessionTimelineBar`, terminal capabilities & accessibility, 2,000-line paste in `ComposerEngine`, and `handleResolveGate` dedup lock

## 4. Progress Log
- **2027-01-01:** Created `docs/specs/paa-tui-roadmap-v2.md` on `feat/wave6-headless-streaming-verbosity`. Starting Wave 6 implementation with 3 parallel subagents.
- **2027-01-02:** Completed Waves 6, 7, 8, 9, and 10 (Waves 10A–10D) on `feat/wave10-ux-polish`. Integrated `<MarkdownBlock />` in `TranscriptPane.tsx`, `<SessionTimelineBar />` + `unseenMessagesCount` + `inFlightGateResolutions` lock + dynamic `setTerminalTitle` in `App.tsx`, and shipped `tui/test/wave10_ux_polish_matrix.test.tsx`.
