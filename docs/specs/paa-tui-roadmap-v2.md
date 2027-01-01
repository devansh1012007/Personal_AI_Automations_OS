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

### Wave 6 — Headless `paa exec` CLI, Streaming/Observability Core & Transcript Verbosity (`P0`)
- [ ] **6A. Headless CLI (`src/paa/cli/exec_cmd.py` + `src/paa/cli/main.py`):**
  - `paa exec "<prompt>"` and `paa exec resume <SESSION_ID> ["<prompt>"]`
  - Flags: `--json` (JSONL structured event stream + final envelope), `--model`, `--approval-mode ask|plan|accept_edits|bypass`, `--workspace`/`--cwd`, `-o`/`--output <path>`, `--timeout <seconds>` (run-level wall-clock timeout), `--yes`
  - Stdin piping (`cat error.log | paa exec "analyze"`) when stdin is non-TTY
  - Stable documented exit codes (`0` success, `1` execution/model error, `2` usage/validation error, `3` policy denied, `4` timeout/cancelled)
  - Unit & CLI integration tests (`tests/cli/test_exec_cli.py`)
- [ ] **6B. Streaming, Thinking State, Attachment Forwarding & Retry/Stop (Backend + OpenTUI):**
  - Backend: accept `attachments: list[str]` in `POST /api/v1/control-plane/chat/sessions/{id}/turns` and inject bounded workspace-validated file context safely into turn input; add `duration_ms` on turn responses; expose `POST /api/v1/control-plane/chat/sessions/{id}/turns/stream` (NDJSON/SSE incremental chunks + thinking/tool lifecycle events)
  - OpenTUI: `ControlPlaneClient.sendTurnStream()` with `AbortController`, incremental streaming text renderer in `NewsAiView`/`TranscriptPane`, explicit execution-state indicator (`Ready` / `Thinking` / `Calling tool` / `Executing` / `Waiting approval` / `Retrying` / `Failed` / `Cancelled`), **Stop** (`Esc` or `[Stop]` button) to abort active turn/shell, **Retry** action on failed turns, and forward `state.attachments` chips into `sendTurn` (plus `[+ Attach]` quick picker)
- [ ] **6C. 4-Level Transcript Verbosity (`Compact` / `Normal` / `Detailed` / `Debug`) + Error/Warning Callouts:**
  - Store state `transcriptVerbosity: "compact" | "normal" | "detailed" | "debug"` (default `"normal"`), `/verbosity [level]` slash command, header/footer indicator, and keyboard cycle (`Ctrl+V` or palette)
  - Filter/expand transcript items & tool cards cleanly across all 4 levels; add dedicated reusable `ErrorPanel` / `WarningPanel` with actionable `[Retry]` / `[Copy]` buttons and turn `duration_ms`

### Wave 7 — Diff Viewer & Code Review Interface (`P0`)
- [ ] Backend git diff control-plane endpoints (`GET /api/v1/control-plane/git/diff`, `POST /api/v1/control-plane/git/revert-file`) supporting `scope=all|unstaged|staged|last_turn`, optional `base_branch`, per-file `+/-` counts, unified hunks, and live refresh
- [ ] Dedicated OpenTUI `DiffViewerView` (`/diff`): file tree with status (`M`/`A`/`D`) + `+/-` counts, scope filter pills (`[All]`, `[Unstaged]`, `[Staged]`, `[Unreviewed]`), unified vs side-by-side split toggle, file & hunk keyboard navigation, syntax-tinted diff lines, reviewed/unreviewed toggle (`r`), file-level revert with confirmation, and final review summary card

### Wave 8 — Unified Dialogs, Custom `.paa/commands/*.md`, Which-Key & Theme/Keymap Customization (`P1`)
- [ ] Reusable `ModalShell` primitive with modal stack + focus save/restore invariant
- [ ] Missing dialogs: `SessionPickerModal` (`/sessions`, `/resume`, `Ctrl+O`), `ConfirmModal` (guards destructive actions like provider removal & file revert), `SearchModal` (`Ctrl+F` transcript/tool search + next/prev), `HelpModal` (`?` contextual shortcuts), `ThemePickerModal` (`/theme` with live preview + light/dark/high-contrast themes in OpenTUI), `PermissionsModal` (`/permissions`), `ExportModal` (`/export`)
- [ ] Custom slash commands loader (`.paa/commands/*.md` project + `~/.paa/commands/*.md` global) with YAML frontmatter (description, aliases, arguments, defaults, permissions) + argument completion in `AutocompletePopup` & `CommandPaletteModal`
- [ ] `Ctrl+X` leader key + **Which-Key** overlay (`LEADER MENU`) + persisted custom keybindings (`~/.paa/keymap.json`)

### Wave 9 — Agent Command Center & Monitoring Panels (`P1/P2`)
- [ ] Unified global `AgentMonitorPanel` (all running/waiting/completed agents across tasks, status badges, tool history, pause/cancel/steer)
- [ ] `BackgroundProcessPanel` + `ProcessControls` (inspect/stop/restart active shell processes)
- [ ] `ContextPanel` (loaded instructions/attachments/token breakdown + `/compact`), `CostPanel` (model/agent token & spend summary), `ChangedFilesPanel`, `ErrorQueuePanel`, and `NotificationCenter` (non-blocking toast + history drawer)
- [ ] Queued prompts UI (reorder, edit, remove) + explicit `Stop` / `Steer` / `Queue` composer states while agent is running

### Wave 10 — TUI Polishing Wave (UX Engineering Handbook Craft Pass)
- [ ] **Visual Design System & Typography:** Semantic token refactor across all components, consistent spacing scale (`xs`/`sm`/`md`/`lg`/`xl`), Unicode display-width alignment (`wcwidth`), ASCII/Unicode glyph fallback, Markdown + syntax-highlighted code blocks with copy shortcut + horizontal scrolling, tables
- [ ] **Scroll Predictability & Session Timeline:** Follow-output toggle, unseen-message indicator when scrolled up, logical scroll preservation on resize/expand, searchable `SESSION TIMELINE` outline
- [ ] **Permission Dialog Hardening:** Immutable request-ID binding, safe default focus, stale/cancelled guard, denial with reason, approval queue count
- [ ] **Terminal Reliability & Capability Detection:** `NO_COLOR`, `TERM=dumb`, `COLORTERM`, OSC-8 clickable file paths/URLs with fallback, `uncaughtException`/`unhandledRejection` terminal state restoration, dynamic status bar + terminal window title, reduced-motion / animation toggle, screen-reader plain mode
- [ ] **UX Testing Matrix:** Automated terminal dimension tests (`50x15`, `60x20`, `80x24`, `100x30`, `120x40`, `160x45`, `200x60`), interaction invariant tests (draft preservation across modals, scroll lock, 2,000-line paste, focus restoration, stale approval rejection), and deterministic visual snapshots

## 4. Progress Log
- **2027-01-01:** Created `docs/specs/paa-tui-roadmap-v2.md` on `feat/wave6-headless-streaming-verbosity`. Starting Wave 6 implementation with 3 parallel subagents.
