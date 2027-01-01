# Technical Specification: `paa chat` Control-Plane TUI (OpenTUI)

**Target Repository:** `devansh1012007/personal_AI_Automations_OS` (`paa` v4.2.0)

**Status:** Proposed Architecture & Implementation Specification

**Primary UI Stack:** OpenTUI (`@opentui/core` + `@opentui/solid` or `@opentui/react` + `@opentui/keymap`)

**Runtime Backend:** Python 3.11+ `paa` Event-Sourced Runtime (`src/paa/`)

## 1. Executive Vision & Control-Plane Hierarchy

`paa chat` is upgraded from a single-session Textual chat screen (`src/paa/tui/chat/`) into the **ultra-high-level interactive control plane** for the entire Personal Autonomous Cognitive Operating System (`paa`). From one terminal session, the operator receives executive updates across all running work, inspects plans and sub-agent trees, intervenes directly with planners or individual execution sub-agents, resolves human-in-the-loop (HITL) questions and attestation gates, executes every `paa --help` CLI capability, manages model providers and credentials, and edits **every runtime configuration variable** in the application.

### 1.1 Four-Tier Navigation Hierarchy

The TUI models control strictly as a navigable hierarchy backed by the immutable ledger (`src/paa/ledger/store.py`), centralized inbox (`src/paa/ledger/inbox.py`), and task hierarchy projection (`src/paa/ledger/hierarchy.py`):

```
flowchart TD
    Root["Tier 0: Normal Chat (News AI)\nExecutive narrator across all tasks, gates, and alerts"]
    Dash["Tier 1: /dashboard\nBird's-eye multi-task matrix + global question/gate resolver"]
    Task["Tier 2: /<task_name>\nHigh-level task view, Strategic Plan, minimal sub-agent tree, direct Planner chat"]
    Sub["Tier 3: /sub_agent\nFocused deep-dive + direct chat with a specific execution/specialist sub-agent"]

    Root -->|"/dashboard or Ctrl+D"| Dash
    Root -->|"/<task_name>"| Task
    Dash -->|"Select project -> Inspect"| Task
    Dash -->|"Select project -> Answer Questions"| Dash
    Task -->|"/sub_agent"| Sub
    Sub -->|"Esc / /back"| Task
    Task -->|"Esc / /news"| Root
    Dash -->|"Esc"| Root

```

| Tier | Entry Command | Active Agent Scope | Visibility & Noise Contract | 
| ----- | ----- | ----- | ----- | 
| **Tier 0: Normal Chat** | Default view (`/news`) | **News AI** (Chief Orchestrator Executive Narrator) | Streams concise, human-readable updates on every task's phase transitions, completions, failures, and pending human questions. Lets the user launch new tasks, ask cross-project status questions, or jump to any task/gate. | 
| **Tier 1: Dashboard** | `/dashboard` | Multi-Task Control Plane | Bird's-eye table of all tasks, their current `TaskPhase`, active role, progress, and **pending questions/gates**. Selecting any project opens an inline Question & Gate Resolution panel so the operator can answer agent questions and clear/reject gates without leaving the dashboard. | 
| **Tier 2: Task & Planner** | `/<task_name>` | Task **Planner** (`strategic_planner` / `chief_orchestrator`) | Shows the high-level goal, mandate, `PLAN_COMPILED` checklist, and live list/tree of all sub-agents working on the task. **Strict Minimal-Noise Rule:** sub-agent chain-of-thought and tool calls are collapsed to single-line status summaries (expandable only on explicit click/Enter). Composer messages route directly to the task's Planner. | 
| **Tier 3: Sub-Agent** | `/sub_agent` | Selected **Sub-Agent** (`worker`, `coding_specialist`, `critic`, ACP child, etc.) | Opens a mouse + arrow selector of all sub-agents under the active task's planner (or across all tasks if invoked from News AI). Once selected, renders that sub-agent's full transcript, tool execution cards, diffs, and logs, and binds the composer directly to that sub-agent. | 

## 2. Strict OpenTUI Architecture & Technology Mandate

### 2.1 Mandatory Framework Rules

1. **Strictly OpenTUI Only:** The interactive `paa chat` TUI **must** be built exclusively on **OpenTUI** (`@opentui/core` native Zig renderer and C ABI). Do **not** use Textual, Rich Live, Ink, Blessed, Bubble Tea, or raw ANSI/curses loops for the interactive TUI.

2. **Declarative Reconciler Add-On (Pick One):**

   * **Recommended Primary Choice — `@opentui/solid`:** Uses SolidJS fine-grained reactive signals (`solid-js@1.9.12` peer) to mutate OpenTUI native renderables directly with zero virtual-DOM reconciliation overhead—the exact production architecture used by OpenCode. Ideal for high-frequency token streaming, multi-pane telemetry updates, and 60 FPS spinners.

   * **Supported Alternative — `@opentui/react`:** Uses React (`react>=19.2.0`) hooks and component state over `@opentui/core`. Permitted if the team prefers React ergonomics, provided strict memoization is enforced on transcript rows and streaming chunks to prevent frame drops.

   * **Constraint:** Choose **one** reconciler (`@opentui/solid` or `@opentui/react`) per package workspace; do not mix both in the same renderer tree.

3. **Mandatory Companion Packages:**

   * `@opentui/core` — Yoga Flexbox layout engine, native cell-diff renderer, `<box>`, `<text>`, `<scrollbox>`, `<scrollbar>`, `<textarea>`, `<input>`, `<select>`, `<tab-select>`, `<slider>`, `<code>`, `<markdown>`, `<diff>`, `<text-table>`.

   * `@opentui/keymap` — Scoped key binding, chord routing, and context-aware shortcut hints.

   * `opentui-spinner` — 60 FPS shared-scheduler terminal spinners for active sub-agents and streaming states.

4. **Runtime & Packaging:**

   * Lives in a dedicated workspace directory `tui/` (e.g., `tui/package.json`, `tui/src/`) built with **Bun `>= 1.4.1`** (or Node.js `>= 26.4.0` with native FFI; Bun standalone compiled binaries via `bun build --compile` are recommended for zero-setup distribution alongside the Python wheel).

   * **Backwards Compatibility:** `paa chat --plain` (`src/paa/tui/chat/plain.py`) remains untouched as the zero-dependency Python fallback for headless or minimal installs.

### 2.2 Multi-Pane Layout Engine

All layout geometry is driven by OpenTUI's Yoga Flexbox `<box>` tree and responsive terminal-dimension signals (`renderer.width`, `renderer.height`):

| Viewport Breakpoint | Terminal Width | Pane Topology | 
| ----- | ----- | ----- | 
| **Wide (Desktop)** | `>= 140 cols` | **3-Pane Split:** Left Rail (`26 cols`, collapsible — Task/Agent Hierarchy & Sessions) + Center Main (`flexGrow: 1` — Header, Transcript, Execution Progress, Composer) + Right Context Rail (`34 cols`, collapsible — Active Plan / Context Meter / Live Tool & Gate Inspector). | 
| **Medium (Laptop)** | `100 – 139 cols` | **2-Pane Split:** Center Main (`flexGrow: 1`) + toggleable Right Inspector Rail (`32 cols`). Left Rail opens as a modal/drawer via shortcut. | 
| **Compact (Split Terminal)** | `< 100 cols` | **1-Pane Focus:** Full-width Main Chat + Composer; side rails convert to keyboard/mouse-dismissible overlay drawers. | 

**Layout Implementation Rules:**

* Every pane is an OpenTUI `<box>` with explicit `minWidth`, `overflow="hidden"`, and focus-aware border styling (`borderColor` shifts to active theme accent on focus).

* Dragging a pane divider with the mouse (or pressing `Ctrl+Shift+Left/Right` via `@opentui/keymap`) updates the pane width signal smoothly and persists preferred pane ratios to `PAA_HOME/ui_state.json`.

* Modals (`/model`, `/settings`, `/dashboard`, `/sub_agent`, Command Palette `Ctrl+K`) render as centered high-z-index `<box position="absolute">` overlays with dimmed backdrop scrims and `Esc` dismissal.

### 2.3 Responsive Keymaps (`@opentui/keymap`)

All keyboard interaction **must** route through a centralized `@opentui/keymap` registry with strict context scoping—never ad-hoc `if (key === ...)` listeners scattered across components:

* **Context Stack (Highest Priority First):**

  1. `modal:confirm` (human gate / destructive action confirmation)

  2. `modal:palette` (`Ctrl+K` command palette)

  3. `modal:settings` (`/settings` variable editor)

  4. `modal:model` (`/model` provider & model picker)

  5. `modal:dashboard` (`/dashboard` control center)

  6. `popup:autocomplete` (`/`, `@`, `$`, `#` suggestion popover)

  7. `composer:vim-normal` / `composer:vim-insert` / `composer:standard`

  8. `pane:transcript` / `pane:sidebar` / `pane:inspector`

  9. `global` (always-active chords when not captured above)

* **Live Hint Synchronization:** The Command Hint bar reads directly from the active `@opentui/keymap` context stack so displayed shortcuts are always truthful for whatever pane or modal currently holds focus.

* **User Customization:** Keymap overrides load from `PAA_HOME/keymap.json` (validated on boot; invalid bindings surface a non-fatal toast warning).

### 2.4 Mouse Selection & Pointer Ergonomics

OpenTUI's native hit-grid and pointer events must be enabled (`mouse: true` on `createCliRenderer`) across the entire interface:

* **Pane Focus:** Single-click anywhere inside a pane transfers focus immediately and updates the `@opentui/keymap` context.

* **Native Text Selection & Copy:** Click-and-drag across `<markdown>`, `<code>`, `<diff>`, or `<text>` in the transcript highlights cells cleanly. Releasing the mouse (or pressing `Ctrl+Shift+C` / `y` in copy mode) copies plain text via OSC-52 (working seamlessly over SSH/tmux) and local clipboard fallback.

* **Interactive List & Grid Picking:** All pickers (`/model`, `/settings` topics & fields, `/dashboard` task rows, `/sub_agent` list, `/` autocomplete popup, `Ctrl+K` palette) support hover highlight, single-click select, double-click confirm, and scroll-wheel navigation.

* **Clickable Chrome:** Clicking the **Model indicator** opens `/model`; clicking the **Agent indicator** opens `/sub_agent` or hierarchy breadcrumb; clicking the **Permission indicator** opens `/policy` / mode switcher; clicking the **Context meter** opens `/context` breakdown; clicking the **Open Gates badge** jumps straight to `/dashboard` filtered to pending questions.

### 2.5 Smooth Scrollback Out of the Box

* Every scrollable surface (Message Transcript, Settings field list, Dashboard task table, Autocomplete list, Tool output preview) uses OpenTUI's `<scrollbox>` paired with a synced `<scrollbar>`.

* **Sticky Auto-Follow:** The transcript auto-scrolls smoothly as tokens stream in. The moment the user scrolls up (mouse wheel, PageUp, `k`/Up in transcript focus), auto-follow disengages immediately so reading is never yanked away, and a floating pill (`↓ New messages — click or press G`) appears at the bottom-right of the transcript.

* **Resize Stability:** On terminal `SIGWINCH` resize, `<scrollbox>` re-layouts via Yoga without duplicating lines or tearing scrollback buffers.

* **Virtualization:** Transcripts exceeding 200 messages virtualize off-screen message blocks while preserving accurate scrollbar thumb ratios and full-transcript `Ctrl+F` search.

### 2.6 Python Runtime ↔ OpenTUI Bridge Protocol

Because `paa` core logic lives in Python (`src/paa/`) and OpenTUI runs in Bun/TypeScript, `paa chat` (`src/paa/cli/chat.py`) acts as the supervisor launcher:

1. **Startup Sequence:**

   * `paa chat` resolves settings, theme, session ID, `--workspace`, `--mode`, and `--model` in Python (preserving all existing CLI flag validation before boot).

   * If `PAA_CHAT__API_BASE_URL` is configured (or `paa serve` is already running), OpenTUI attaches to the live server. Otherwise, `paa chat` starts an ephemeral local FastAPI + WebSocket bridge bound to `127.0.0.1:<ephemeral_port>` (or Unix domain socket `$PAA_HOME/run/chat-<pid>.sock`) secured with a single-session random bearer token passed via stdin/env (never logged).

   * `paa chat` spawns the OpenTUI binary (`paa-tui`), redirects Python `structlog` to `PAA_HOME/logs/runtime.log` (preserving `_RotatingRuntimeLog`), and cleanly shuts down the bridge on exit.

2. **New Backend Endpoints Required on `src/paa/api/app.py`:**

   * `WS /ws/control-plane` — Multiplexed real-time event stream pushing:

     * Streaming chat tokens (`chat.delta`, `chat.tool_call`, `chat.done`)

     * Live ledger events (`ledger.event`) for News AI updates, task phase changes, sub-agent start/finish, and new `AWAITING_HUMAN_ATTESTATION` gates

     * Context meter telemetry (`context.usage`)

     * Background execution progress (`task.progress`)

   * `GET /providers` / `POST /providers` / `PATCH /providers/{name}` / `DELETE /providers/{name}` / `GET /providers/{name}/models` / `POST /providers/{name}/probe` — Full provider & live model discovery CRUD for `/model`.

   * `GET /settings/schema` / `GET /settings/values` / `PATCH /settings` / `POST /settings/reset` — Live Pydantic schema introspection, validation, hot-reload, and atomic `.env` persistence for `/settings`.

   * `POST /cli/dispatch` — Executes any `paa --help` subcommand in-process against the live `Runtime` and streams structured JSON/table output back to the TUI as an expandable command card.

   * `GET /workspace/files` — Workspace-jailed, `.gitignore`-respecting fuzzy file/directory index for `@` autocomplete.

   * `GET /skills/catalog` — Installed skills, MCP tools, and pipelines for `$` autocomplete.

## 3. Core UI Chrome & Screen Layout Elements

Every element below is a required, first-class OpenTUI component in the primary `paa chat` workspace:

| Element | Location | Purpose & Live Data Binding | Interactive Behavior | 
| ----- | ----- | ----- | ----- | 
| **Application header** | Top bar (Row 1, Left) | Displays `PAA OS` + version (`v4.2.0`) and live connection status dot (`● Connected`, `◐ Reconnecting`, `○ Offline/Echo`). | Click opens `/doctor` quick health popover. | 
| **Project indicator** | Top bar (Row 1) | Displays current bound repository/workspace basename (from `--workspace` or `git rev-parse --show-toplevel`, or `No workspace` if unbound). | Click opens workspace picker / bind dialog. | 
| **Branch indicator** | Top bar (Row 1) | Displays active Git branch (`⎇ main`, dirty indicator `*`, ahead/behind counts) polled non-blockingly on focus/tool completion. | Click shows recent commits / git status card. | 
| **Session title** | Top bar (Row 1, Center) | Displays active conversation title (`CHAT_SESSION_NAMED` or auto-generated slug) plus hierarchy breadcrumb (`News AI › Task: auth-refactor › Sub: coder-1`). | Click invokes `/rename` inline edit or `/sessions` switcher. | 
| **Model indicator** | Top bar (Row 1, Right) | Displays active `provider/model` + locality badge (`LOCAL` vs `FRONTIER` from `ProviderSpec.default_tier`). | Click opens `/model` interactive selection & provider manager modal. | 
| **Agent indicator** | Top bar (Row 2, Left) | Displays currently addressed agent (`News AI`, `Planner: <task>`, `Sub-Agent: <role>`, or `Coder`). | Click opens `/sub_agent` or scope switcher. | 
| **Permission indicator** | Top bar (Row 2) | Displays active `PolicySettings.mode` (`AUTO`, `ASK`, `SUPERVISED`, `LOCKDOWN`, `SAFE`, `HIGH_RISK`, `READ_ONLY`), active `PolicyProfile` (if set), and coder work mode (`ask` / `accept_edits` / `plan` / `bypass`). | Color-coded severity badge; click opens `/policy` & mode switcher. | 
| **Message transcript** | Center Main (`<scrollbox>`) | Renders user prompts, News AI executive briefings, Planner/Sub-Agent responses, Markdown tables, syntax-highlighted `<code>`, and `<diff>` patches. | Mouse drag-select + copy, collapse/expand long blocks, search (`Ctrl+F`), jump-to-bottom pill. | 
| **Tool execution cards** | Inline inside Transcript | Structured cards displaying tool name, arguments summary, duration, exit status, and collapsible output/diff. **In `/<task_name>` view:** sub-agent tool calls render in ultra-minimal 1-line collapsed mode by default. | Click or `Enter` expands/collapses full payload, stdout/stderr, or unified diff. | 
| **Execution progress** | Docked strip above Composer | Shows currently running task/step: animated spinner, `TaskPhase`, step fraction (`3/7 steps`), active sub-agent role, and elapsed timer. | Click jumps to `/<task_name>` or `/dashboard`; `Ctrl+C` cancels active drive/turn. | 
| **Composer** | Bottom Main (`<textarea>`) | Multiline instruction input box with trigger popups (`/`, `@`, `!`, `$`, `#`), Vim mode, history, undo/redo, stashing, and external editor. | Full specification in Section 4. | 
| **Attachment control** | Composer toolbar (Left) | Button (`[+] Attach`) + removable context chips (`@src/paa/config.py`, `#ledger:a1b2c3`, `vault:goals.md`) showing attached external context. | Click opens file/vault/task attachment picker; click `×` on chip removes it. | 
| **Command hint** | Composer toolbar (Right) | Context-sensitive keyboard shortcut hints synced from `@opentui/keymap` (e.g., `Ctrl+K Palette · / Commands · Shift+Enter Newline · Tab Complete`). | Updates dynamically on focus/modal/Vim mode changes. | 
| **Context meter** | Footer / Inspector Bar | Visual progress bar + exact token count (`1,120 / 1,500 tok · 75%`) against `context.token_ceiling` or `chat.token_budget`, plus slot-fill density indicator (`density_proceed` / `density_hydrate`). | Color shifts green → amber (`>75%`) → red (`>90%`); click opens `/context` packet inspector & compaction trigger. | 
| **Footer/status line** | Bottom bar (Final row) | Runtime telemetry: active backends (`sqlite · qdrant · docker`), open tasks count, **pulsing pending questions/gates badge (`⚠ 2 gates`)**, session token/USD spend, Vim mode pill (`NORMAL`/`INSERT`), and `PAA_HOME` profile tag. | Clicking `⚠ N gates` opens `/dashboard` directly to the Questions tab. | 

## 4. Composer & Command Palette Specification

The Composer is the centerpiece interactive component, built on OpenTUI's `<textarea>` and `@opentui/keymap`.

### 4.1 Input Functionality Matrix

| Capability | Exact Behavior & Implementation Contract | 
| ----- | ----- | 
| **Multiline text input** | Native `<textarea>` supporting arbitrary line counts with soft-wrap and explicit newlines. `Enter` submits (in standard/insert mode); `Shift+Enter` inserts newline. | 
| **Auto-resizing** | Dynamically expands from `1` line up to `min(12 lines, 35% of terminal height)`. Beyond that ceiling, internal `<scrollbox>` scrolling activates with a slim vertical scrollbar. | 
| **Input history** | `Up` (when cursor is on line 1) / `Down` (when cursor is on last line) cycles prior prompts. `Ctrl+R` opens fuzzy reverse-history search. Persisted across restarts in `PAA_HOME/state/composer_history.jsonl` (capped at 5,000 entries, secrets scrubbed). | 
| **Cursor navigation** | Full logical & visual navigation: `Left/Right`, `Ctrl+Left/Right` (word jump), `Home/End` (`Ctrl+A`/`Ctrl+E`), `Ctrl+Home/End` (buffer start/end), mouse click-to-place cursor at exact row/column. | 
| **Text selection** | `Shift+Arrows`, `Shift+Ctrl+Left/Right`, `Ctrl+A` (select all), and mouse click-drag / double-click word / triple-click line selection. | 
| **Clipboard paste** | Bracketed paste (`\x1b[200~ ... \x1b[201~`) preserves formatting without triggering premature Enter submission. Pastes `> 10` lines collapse into an editable inline token `[Pasted text: 48 lines]` (expandable on click) to keep the composer clean. Pasted file paths offer one-click conversion to `@` attachment chips. | 
| **Vim mode** | Optional modal editing toggled via `/settings` (`chat.vim_mode`) or `Alt+V`. Supports `NORMAL`, `INSERT`, `VISUAL`, and `VISUAL-LINE` modes; core motions (`h/j/k/l`, `w/b/e`, `0/^/$`, `gg/G`), operators (`d/c/y/p`, `dd/yy/cc`), counts (`3w`, `2dd`), and `i/a/I/A/o/O`. Active mode renders in the Footer/status line. | 
| **Undo and redo** | Granular edit-transaction stack (`Ctrl+Z` undo, `Ctrl+Shift+Z` / `Ctrl+Y` redo; `u` / `Ctrl+R` in Vim Normal mode), coalescing rapid character typing into word-level checkpoints. | 
| **External editor support** | `Ctrl+X Ctrl+E` (or `/edit`) suspends the OpenTUI alternate screen cleanly, writes the current composer buffer to a temporary `.md` file, spawns `$VISUAL` or `$EDITOR` (fallback `nano`/`vi`), waits for exit, restores OpenTUI, and loads the edited buffer back into the composer. | 
| **Draft preservation** | Unsent composer text and attachment chips are auto-saved per scope (`news`, `task:<cid>`, `sub_agent:<node_id>`) in memory and debounced (500 ms) to `PAA_HOME/state/composer_drafts.json`. Switching tasks or restarting `paa chat` restores the exact draft. | 
| **Prompt stashing** | `Ctrl+S` pushes the current buffer + attachments onto a LIFO stash stack (`PAA_HOME/state/prompt_stash.json`) and clears the composer with a toast (`Stashed prompt #1 — Ctrl+Shift+S to pop`). `Ctrl+Shift+S` pops the latest stash; `/stash list` opens a selectable stash picker. | 

### 4.2 Special Input Triggers

| Trigger | Activation Context | Action & Popup Behavior | 
| ----- | ----- | ----- | 
| `/` | Column 0 of line 1 (escape literal `/` with `//`) | Opens **Slash Command Autocomplete** popover above the composer: fuzzy-matches all chat commands, control-plane commands (`/dashboard`, `/model`, `/settings`, `/sub_agent`), dynamic `/<task_name>` slugs, and all `paa --help` CLI quick commands. Shows usage signature, category badge, and 1-line description. | 
| `@` | Anywhere in buffer (after whitespace or start) | Opens **File & Directory Autocomplete** popover: workspace-jailed fuzzy search over files and directories (respecting `.gitignore`). Selecting an item inserts a highlighted `@path` chip and attaches it to the turn's context bundle. | 
| `!` | Column 0 of line 1 | Switches composer border and prompt prefix to **Direct Shell Execution Mode** (`! $`). Submitting runs the command through `paa`'s sandbox/workspace shell subject to active `PolicySettings` (respecting `ASK`/`LOCKDOWN` gates) and renders a collapsible Shell Tool Card in the transcript. | 
| `$` | Anywhere in buffer (after whitespace or start) | Opens **Skill & Plugin Autocomplete** popover: lists activated skills from `paa skills list`, MCP tools (`paa skills mcp`), and registered pipelines (`paa pipeline list`). Inserts `$skill_name` invocation token. | 
| `#` | Anywhere in buffer (after whitespace or start) | Opens **Context & Note Tagging** popover: fuzzy-matches Vault Markdown notes (`storage.vault_path`), Memory entities (`memory/facts.py`), recent task correlation IDs, and custom tags. Attaches lightweight reference metadata to the turn. | 
| `Ctrl+K` | Global (any non-blocking context) | Opens the **Global Command Palette**: unified fuzzy launcher searching across all `/` commands, `paa --help` CLI actions, active tasks, sub-agents, models, settings topics, and sessions. | 
| `Shift+Enter` | Composer focused | Inserts a literal newline without submitting. Supports Kitty keyboard protocol (`CSI 13;2u`) and xterm `modifyOtherKeys`, with `Alt+Enter` and trailing `\` + `Enter` as universal fallbacks for legacy terminals. | 
| `Tab` | Autocomplete popup open | Accepts the currently highlighted suggestion (or cycles through matches if multiple share a prefix). For commands with arguments, inserts trailing space and triggers argument completion (e.g., `/profile set <Tab>` → lists `read_only`, `workspace_write`, `ask_on_sensitive`, `ci_verify_only`). | 

## 5. Interactive `/model` Selector & Provider Manager

The `/model` command opens a full-featured **two-tab interactive modal** navigable via **both mouse (click, hover, scroll) and keyboard (Up/Down/Left/Right, `/` filter, Enter, Esc)**.

### 5.1 Tab 1: Model Selection (Configured Providers Only)

* **Strict Visibility Filter:** Displays **only** models from providers for which the user has valid access:

  1. Hosted providers whose `ProviderSpec.api_key_env` resolves non-empty via `resolved_env_or_dotenv()` (e.g., `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `TOGETHER_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY`, `FIREWORKS_API_KEY`, `PERPLEXITY_API_KEY`, `AZURE_OPENAI_API_KEY`).

  2. Local providers (`ollama`, `ollama_openai`, `lmstudio`, `llamacpp`, `vllm`, `tgwebui`, `openai_compatible`) that pass a fast non-blocking loopback probe (`timeout=1.5s`), plus `echo` (always available offline).

* **Dynamic Model Discovery:**

  * Fetches live model catalogs per configured provider (`GET /v1/models` for OpenAI-compatible providers, `GET /api/tags` for Ollama, `GET /v1beta/models` for Gemini, curated + live catalog for Anthropic, and `spec.default_model` for `no_models_listing=True` providers like Perplexity).

  * Caches results for 5 minutes with a manual `[R] Refresh` button.

* **Display & Selection:**

  * Grouped by provider with search/filter bar at top.

  * Each row shows: `Model ID`, `Provider`, `Tier Badge` (`LOCAL` vs `FRONTIER`), `Streaming` capability icon (from `src/paa/models/discovery.py`), and `Active` checkmark.

  * Selecting a model offers three target actions:

    1. **Set as Active Chat Model** (`chat.model` — applies immediately; optional `Save as default` persists `PAA_CHAT__MODEL`).

    2. **Set as Local Router Slot** (`models.local_provider` + `models.local_model`).

    3. **Set as Escalation Frontier Slot** (`models.escalation_provider` + `models.escalation_model`).

### 5.2 Tab 2: Manage Providers (Add / Update / Remove)

Allows complete lifecycle management of providers directly inside `paa chat` while preserving `paa`'s security invariant (**API keys are stored ONLY in `.env` and referenced by env-var name—never written to the ledger or config JSON**):

* **Add Provider (`[+ Add Provider]`):**

  * Choose from any of the 20 built-in `KNOWN_PROVIDERS` in `src/paa/models/registry.py` OR select **Custom OpenAI-Compatible Provider** (writes a `ProviderDescriptor` entry into `models.provider_descriptors_file`).

  * Form fields: `Provider Name`, `Base URL` (pre-filled from `default_base_url`), `API Key Env Var Name` (pre-filled from `api_key_env`), `API Key Value` (masked `••••••` password input, written atomically to `.env` with `chmod 0600`), `Default Model`, `Tier` (`LOCAL` / `FRONTIER`), and `Chat/Models Path` overrides (for custom/Azure gateways).

  * Includes a **`[Test Connection]`** button that executes a live non-destructive health probe before saving and displays latency + discovered model count.

* **Update Provider:**

  * Select any existing configured provider to rotate its API key, change its `base_url` / `api_base`, change its `default_model`, or toggle its membership in `models.enabled_providers`.

* **Remove Provider:**

  * Select a provider and press `Delete` / click `[Remove]`. Prompts confirmation with options to: (a) disable in `models.enabled_providers`, (b) remove its API key from `.env`, and/or (c) delete its custom descriptor entry. If the removed provider backs the active chat model, safely falls back to the next configured provider or `echo` with an explicit warning banner.

## 6. Control-Plane Views: News AI, `/<task_name>`, `/sub_agent`, and `/dashboard`

### 6.1 Normal Chat → News AI (Executive Briefing Surface)

When `paa chat` opens (or when the user runs `/news`), the user is talking to **News AI**—the top-level executive narrator sitting above all projects and tasks:

* **Proactive Executive Feed:** Subscribes to `WS /ws/control-plane` and synthesizes ledger milestones (`TASK_REQUESTED`, `PLAN_COMPILED`, `AWAITING_HUMAN_ATTESTATION`, `CRITIQUE_CONCLUDED`, `MUTATION_COMMITTED`, `EXECUTION_FAILED`, `SUBAGENT_DISPATCH_REFUSED`) into compact, timestamped **News Cards** right inside the transcript—never raw JSON dumps.

* **Actionable Inline Chips on News Cards:** Each News Card includes clickable/focusable quick actions: `[Open /<task_name>]`, `[Answer Gate]`, `[Inspect Sub-Agents]`, or `[View Ledger]`.

* **Natural-Language Control:** Typing a normal message to News AI lets the user:

  * Ask *"What's blocked right now?"* or *"Summarize progress on auth-refactor"* (grounded via `list_inbox_items()` and `project_task_hierarchy()`).

  * Create and dispatch new tasks naturally (backed by `submit` with `explicit_mandate(kind="chat", ...)`).

  * Re-prioritize or pause tasks without manually memorizing UUIDs.

### 6.2 `/<task_name>` — High-Level Task & Planner Workspace

Typing `/` autocompletes all open and recent tasks as `/<task_slug>` (e.g., `/fix-oauth-race`, `/migrate-postgres`, or `/task <short-id>` for exact UUID prefix lookup). Entering `/<task_name>` transitions the workspace into **Task & Planner Scope**:

* **Header Breadcrumb:** `News AI › Task: <task_name> (<short_cid>)` with `Phase` pill, `Modality` badge, and `Esc` back-to-News hint.

* **High-Level Plan Panel (Pinned Top or Right Rail):**

  * Renders the task's `goal`, `mandate` summary, and the `PLAN_COMPILED` step checklist (`[✓]` completed, `[▶]` in-progress, `[ ]` pending, `[!]` blocked).

* **Sub-Agent Roster (Minimal-Noise View):**

  * Projects `project_task_hierarchy(events)` (`src/paa/ledger/hierarchy.py`) into a compact live tree of all delegated sub-agents and thread segments under this task's planner.

  * **Strict Noise Ceiling:** Each sub-agent row shows **at most one summary line**: status dot, role/manifest (`coding_specialist`, `worker`, `critic`, `opencode`), current action summary, and a collapsed tool counter (e.g., `● [coding_specialist] child-02 · patching auth.py (4 tools, 12s)`). Sub-agent internal reasoning/thinking and raw tool I/O are **strictly suppressed** in this view; clicking a sub-agent row or running `/sub_agent` drills into Tier 3 for full detail.

* **Direct Planner Interaction:**

  * The Composer placeholder changes to `Message Planner for <task_name>…`.

  * Submitting sends a `TASK_STEERING_MESSAGE` (`POST /tasks/{correlation_id}/message` with `target_role="planner"`) or `USER_CORRECTION` (`POST /tasks/{correlation_id}/correction`), allowing the operator to revise plan steps, inject constraints, approve plan pivots, or answer planner-level questions directly.

### 6.3 `/sub_agent` — Sub-Agent Selector & Direct Interaction

Invoking `/sub_agent` (or clicking any sub-agent row in `/<task_name>`) opens the **Sub-Agent Picker** (mouse + arrow navigable):

* **Scoped List:**

  * If invoked inside `/<task_name>`, lists all sub-agents (`delegated_child` and `thread_segment` nodes) under that task's planner.

  * If invoked from News AI or `/dashboard`, groups all active/recent sub-agents by parent task.

  * Each row shows: `Node ID`, `Role` (`worker`, `coding_specialist`, `critic`, `reviewer`, `acp`), `Manifest/Harness`, `Status` (`running`, `assigned`, `blocked`, `finished`, `failed`), and `Elapsed / Tokens`.

* **Direct Sub-Agent Session:**

  * Selecting a sub-agent updates the breadcrumb to `News AI › Task: <task_name> › Sub-Agent: <role>/<node_id>`.

  * Transcript switches to **Full-Detail Mode** for that sub-agent: streams its complete tool execution cards (`TOOL_CALL_PROPOSED`, `TOOL_CALL_COMPLETED`, `ACP_TOOL_CALL_OBSERVED`), unified `<diff>` views, sandbox stdout/stderr, and reasoning trace.

  * Composer binds directly to that sub-agent via `POST /inbox/{correlation_id}/switch` (recording durable handoff) + targeted steering messages (`POST /tasks/{correlation_id}/message` with `target_node_id`).

  * Pressing `Esc` or running `/back` returns cleanly to `/<task_name>` (Planner view).

### 6.4 `/dashboard` — Bird's-Eye Multi-Task Command Center & Question Resolver

Invoking `/dashboard` (or `Ctrl+D`, or clicking the footer `⚠ N gates` badge) opens a full-screen multi-pane interactive command center powered by `GET /inbox`, `GET /tasks`, `GET /gates`, and `paa.cli.memory_conflicts`:

* **Top Summary Strip:** Active tasks count, Running sub-agents count, Blocked tasks count, **Pending Questions / Open Gates count**, and Runtime health indicator.

* **Left/Main Pane — All Tasks Matrix (Mouse + Arrow Selectable):**

  * Filter tabs (`All`, `Needs Answer (N)`, `Running`, `Blocked`, `Completed/Failed`) via `<tab-select>`.

  * Columns: `Task / Project`, `Phase` (color-coded `TaskPhase`), `Active Agent`, `Progress` (`done/total`), `Questions / Gates` (highlighted badge count), `Updated`.

* **Right/Bottom Pane — Selected Project's Questions & Gate Resolver:**

  * Selecting any project row immediately populates this pane with:

    1. **Open Agent Questions & Human Gates:** Every `AWAITING_HUMAN_ATTESTATION` gate, `InboxItem.open_questions` entry, policy escalation prompt, and unresolved memory contradiction tied to that project—showing which agent asked, why it is blocked, risk score, and relevant diff/context preview.

    2. **Inline Resolution Controls:**

       * For attestation/policy gates: `[Approve (A)]`, `[Reject (R)]`, and optional rationale input → calls `POST /tasks/{correlation_id}/gate`.

       * For free-form agent questions: inline answer text box → submits `TASK_STEERING_MESSAGE` / `USER_CORRECTION` directly to the asking agent and unblocks the task.

       * For memory contradictions: side-by-side fact comparison with `[Keep A]`, `[Keep B]`, `[Supersede]` → resolves via `memory_conflicts`.

    3. **Quick Jump Actions:** `[Open /<task_name>]`, `[Inspect Sub-Agents]`, `[Walk Ledger]`, `[Rollback Plan]`.

## 7. Complete `paa --help` CLI Feature Parity (Quick Commands)

Every capability exposed by `paa --help` (`src/paa/cli/main.py` and all 15 sub-apps) is accessible inside `paa chat` as a `/` quick command and via the `Ctrl+K` Command Palette—without ever leaving the TUI. Commands execute against the live `Runtime` and render structured, scrollable output cards (or dedicated modals) inside the TUI.

### 7.1 Unified Quick-Command Mapping Table

| Category | Slash Quick Command(s) | Underlying `paa` CLI Equivalent | TUI Presentation | 
| ----- | ----- | ----- | ----- | 
| **Control Plane** | `/news`, `/dashboard`, `/<task_name>`, `/sub_agent`, `/back` | `paa dashboard`, `paa inbox`, `paa hierarchy` | Native OpenTUI multi-pane scopes & modals | 
| **Model & Config** | `/model [name|save]`, `/settings [topic]`, `/theme [name|save]` | `paa init`, `PAA_*` env config | Interactive modals with mouse + arrow editing | 
| **Task Lifecycle** | `/submit <goal> [--modality] [--agent] [--pipeline]`, `/run <id>`, `/status <id>`, `/tasks`, `/inbox`, `/hierarchy <id>` | `paa submit`, `paa run`, `paa status`, `paa inbox`, `paa hierarchy` | Live progress card / interactive table / hierarchy tree | 
| **Human Gates & Rollback** | `/gates`, `/gate <id> [--approve|--reject]`, `/rollback <scope> [--yes] [--coarse]` | `paa gate`, `paa rollback` | Interactive gate resolver modal / dry-run rollback plan table with explicit confirm | 
| **Ledger & Runs** | `/ledger [id|export <path>]`, `/runs [list|show <id>]` | `paa ledger [show|export]`, `paa runs [list|show]` | Scrollable event-chain inspector with chain-integrity badge | 
| **Memory & Conflicts** | `/memory [facts|search|signals|drain|world-model]`, `/conflicts [list|resolve <id>]` | `paa memory *`, `paa conflicts *` | Memory dashboard modal + side-by-side contradiction resolver | 
| **Policy & Governance** | `/policy`, `/mode [MODE]`, `/profile [list|show|set <name>]` | `paa mode`, `paa profile *` | Policy grants/denials drawer + mode/profile picker | 
| **Diagnostics & Recovery** | `/doctor`, `/recover`, `/version`, `/serve [status]` | `paa doctor`, `paa recover`, `paa version`, `paa serve` | Honest backend/sandbox status table & recovery report card | 
| **Coder & Agents** | `/agent <task>`, `/acp [serve|client|opencode]` | `paa agent`, `paa acp *` | Coder workspace session card / ACP mediated stream | 
| **Pipelines & Console** | `/console`, `/pipeline [list|inspect|run|trace|new|fork|diff|install|publish|test]` | `paa pipeline *`, `paa chat --console` | Loop Console modal with conformance & trust-tier badges | 
| **Skills & MCP** | `/skills [list|install|activate|mcp]`, `/mcp [serve]` | `paa skills *`, `paa mcp serve` | Capability catalogue & 5-gate installer modal | 
| **Threads & Recording** | `/thread [new|run|swap|show|list]`, `/record [run|proxy|verify]` | `paa thread *`, `paa record *` | Thread segment timeline & harness-swap control | 
| **Attestation, Review & Evals** | `/attest [build|pr]`, `/verify <bundle>`, `/review <bundle>`, `/eval [tasks|run]` | `paa attest *`, `paa verify`, `paa review`, `paa eval *` | Structured diff findings & machine-scored eval matrix | 
| **Self-Improvement & Backup** | `/observe`, `/improve`, `/backup [export|import|verify]`, `/init` | `paa observe`, `paa improve`, `paa backup *`, `paa init` | Proposal review card / backup verification & setup wizard | 
| **Session Management** | `/new [name]`, `/rename [name]`, `/naming [manual|auto]`, `/sessions`, `/context`, `/compact`, `/fork`, `/export [path]`, `/stash`, `/edit`, `/help`, `/quit` | Existing `paa.tui.commands` chat surface | Native session drawer, context packet viewer, and markdown exporter | 

## 8. Comprehensive `/settings` Control Center (All Application Variables)

Because `personal_AI_Automations_OS` previously had no unified interactive way to inspect or modify its runtime variables, `/settings` introduces a **full-screen, schema-driven configuration studio** covering **100% of the application's variables**.

### 8.1 UI Layout & Interaction Design

* **Two-Pane Big Modal (`90%` width × `88%` height, mouse + keyboard navigable):**

  * **Top Search Bar:** Instant fuzzy search across all 22 topics, variable names, `PAA_*` env var keys, and descriptions (`/` to focus search).

  * **Left Pane — Topic Navigator (`28 cols`):** Lists all 22 configuration topics with modified-field count badges (e.g., `Models (2*)`, `Sandbox`, `Policy`). Supports mouse click, `Up/Down`, and `Tab` to jump into the right pane.

  * **Right Pane — Typed Variable Editor (`flexGrow: 1`):**

    * Renders every variable in the selected topic with:

      * Human-readable label + exact `PAA_<SECTION>__<FIELD>` env var name.

      * Live typed input widget matched to the Pydantic schema:

        * `bool` → Interactive toggle switch (`[● ON]` / `[○ OFF]`)

        * `Literal` / `Enum` → Mouse + arrow dropdown selector

        * `int` / `float` / `Probability (0.0–1.0)` → Numeric input + `<slider>` with min/max bounds enforced

        * `str` / `Path` → Text input (with path validation / existence indicator for `Path` fields)

        * Secret env-var names (`*_env`, `api_token`, `bot_token`) → Masked editor with `[Reveal]` toggle and `.env` target indicator

        * `tuple` / `list` / `dict` (e.g., `escalation_forbidden_modes`, `enabled_providers`, `ambient.rules`, `ambient.digest_times`) → Structured inline list/row editor with `[+ Add]` / `[× Remove]`

      * Inline docstring description, default value indicator, `[Reset to Default]` action, and status badges:

        * `HOT-RELOAD` (takes effect immediately in the live runtime)

        * `RESTART REQUIRED` (persisted to `.env`; prompts to reload/restart runtime)

        * `DEPRECATED (IGNORED)` (explicitly flagged for legacy fields in `MemorySettings` so the operator is never misled)

* **Bottom Action Bar:**

  * `[Apply (Session Only)]` — Updates live in-memory `Settings` (and resets `get_settings()` cache) for hot-reloadable fields.

  * `[Save to .env (Persist)]` — Runs full Pydantic `Settings.model_validate(...)` cross-field validation first (catching conflicts such as `policy.profile` vs `policy.mode` or `density_hydrate >= density_proceed`), then atomically updates `.env` (preserving existing comments and formatting, with `0600` permissions).

  * `[Diff Changes]` — Shows a `<diff>` preview of exact `PAA_*` lines to be written before confirming.

  * `[Discard]` / `Esc` — Confirms before dropping unsaved edits.

### 8.2 Schema-Driven Zero-Drift Guarantee

The TUI **must not** hardcode its settings form fields statically. On opening `/settings`, OpenTUI queries `GET /settings/schema` and `GET /settings/values`, which introspect `paa.config.Settings` dynamically via Pydantic v2 `model_fields` and `model_json_schema()`. Any future variable added to `src/paa/config.py` automatically appears in `/settings` with its exact type, constraints, default, and env var key.

### 8.3 Exhaustive Catalog of All Application Variables (`src/paa/config.py` & `.env.example`)

Every variable below **must** be editable through `/settings`:

#### Topic 1: Core Runtime & API (`Settings` root)

| Variable | Env Var (`PAA_*`) | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `home` | `PAA_HOME` | `Path` | `~/.paa` | Restart | 
| `api_host` | `PAA_API_HOST` | `str` | `127.0.0.1` | Restart | 
| `api_port` | `PAA_API_PORT` | `int (1–65535)` | `8787` | Restart | 
| `allow_non_loopback` | `PAA_ALLOW_NON_LOOPBACK` | `bool` | `False` | Restart | 
| `allow_process_sandbox` | `PAA_ALLOW_PROCESS_SANDBOX` | `bool` | `False` | Hot-reload | 
| `api_token` | `PAA_API_TOKEN` | `str | None` (masked) | `None` | Restart | 

#### Topic 2: Chat & TUI (`ChatSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `model` | `PAA_CHAT__MODEL` | `str` | `echo` | Hot-reload | 
| `save_model_choice` | `PAA_CHAT__SAVE_MODEL_CHOICE` | `bool` | `False` | Hot-reload | 
| `task_tools_enabled` | `PAA_CHAT__TASK_TOOLS_ENABLED` | `bool` | `False` | Hot-reload | 
| `tools_enabled` | `PAA_CHAT__TOOLS_ENABLED` | `bool` | `False` | Hot-reload | 
| `api_base_url` | `PAA_CHAT__API_BASE_URL` | `str | None` | `None` | Restart | 
| `theme` | `PAA_CHAT__THEME` | `str | None` | `None` | Hot-reload | 
| `save_theme_choice` | `PAA_CHAT__SAVE_THEME_CHOICE` | `bool` | `False` | Hot-reload | 
| `token_budget` | `PAA_CHAT__TOKEN_BUDGET` | `int | None (>=1)` | `None` | Hot-reload | 
| `cross_session_episodic` | `PAA_CHAT__CROSS_SESSION_EPISODIC` | `bool` | `False` | Hot-reload | 
| `session_naming` | `PAA_CHAT__SESSION_NAMING` | `Literal['manual','auto']` | `manual` | Hot-reload | 
| `streaming` | `PAA_CHAT__STREAMING` | `bool` | `True` | Hot-reload | 
| `last_k_turns` | `PAA_CHAT__LAST_K_TURNS` | `int (>=0)` | `6` | Hot-reload | 
| `recall_k` | `PAA_CHAT__RECALL_K` | `int (>=0)` | `5` | Hot-reload | 
| `persona` | `PAA_CHAT__PERSONA` | `str` (multiline) | `You are PAA, a local-first assistant with persistent memory.` | Hot-reload | 

#### Topic 3: Models & Providers (`ModelSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `local_provider` | `PAA_MODELS__LOCAL_PROVIDER` | `str` | `ollama` | Hot-reload | 
| `local_model` | `PAA_MODELS__LOCAL_MODEL` | `str` | `qwen2.5:3b-instruct` | Hot-reload | 
| `local_base_url` | `PAA_MODELS__LOCAL_BASE_URL` | `str` | `http://127.0.0.1:11434` | Hot-reload | 
| `local_api_base` | `PAA_MODELS__LOCAL_API_BASE` | `str | None` | `None` | Hot-reload | 
| `escalation_provider` | `PAA_MODELS__ESCALATION_PROVIDER` | `str` | `anthropic` | Hot-reload | 
| `escalation_model` | `PAA_MODELS__ESCALATION_MODEL` | `str` | `claude-sonnet-5` | Hot-reload | 
| `escalation_api_key_env` | `PAA_MODELS__ESCALATION_API_KEY_ENV` | `str (len>=1)` | `ANTHROPIC_API_KEY` | Hot-reload | 
| `escalation_base_url` | `PAA_MODELS__ESCALATION_BASE_URL` | `str | None` | `None` | Hot-reload | 
| `escalation_api_base` | `PAA_MODELS__ESCALATION_API_BASE` | `str | None` | `None` | Hot-reload | 
| `escalate_at_or_above` | `PAA_MODELS__ESCALATE_AT_OR_ABOVE` | `ComplexityModality` | `COMPLEX` | Hot-reload | 
| `escalation_forbidden_modes` | `PAA_MODELS__ESCALATION_FORBIDDEN_MODES` | `tuple[PermissionMode, ...]` | `(LOCKDOWN,)` | Hot-reload | 
| `max_concurrent_streams` | `PAA_MODELS__MAX_CONCURRENT_STREAMS` | `int (>=1)` | `2` | Hot-reload | 
| `request_timeout_seconds` | `PAA_MODELS__REQUEST_TIMEOUT_SECONDS` | `float (>0)` | `120.0` | Hot-reload | 
| `max_retries` | `PAA_MODELS__MAX_RETRIES` | `int (>=0)` | `2` | Hot-reload | 
| `max_transport_retries` | `PAA_MODELS__MAX_TRANSPORT_RETRIES` | `int (>=0)` | `2` | Hot-reload | 
| `call_timeout_seconds` | `PAA_MODELS__CALL_TIMEOUT_SECONDS` | `float | None (>0)` | `None` | Hot-reload | 
| `embedding_model` | `PAA_MODELS__EMBEDDING_MODEL` | `str` | `sentence-transformers/all-MiniLM-L6-v2` | Restart | 
| `embedding_dimensions` | `PAA_MODELS__EMBEDDING_DIMENSIONS` | `int (>=8)` | `384` | Restart | 
| `allow_hash_embedder_fallback` | `PAA_MODELS__ALLOW_HASH_EMBEDDER_FALLBACK` | `bool` | `True` | Restart | 
| `enabled_providers` | `PAA_MODELS__ENABLED_PROVIDERS` | `tuple[str, ...]` | `()` | Hot-reload | 
| `provider_descriptors_file` | `PAA_MODELS__PROVIDER_DESCRIPTORS_FILE` | `str` | `""` | Hot-reload | 
| `provider_discovery_package_dirs` | `PAA_MODELS__PROVIDER_DISCOVERY_PACKAGE_DIRS` | `tuple[str, ...]` | `()` | Hot-reload | 

#### Topic 4: Policy & Permissions (`PolicySettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `mode` | `PAA_POLICY__MODE` | `PermissionMode` | `ASK` | Hot-reload | 
| `profile` | `PAA_POLICY__PROFILE` | `PolicyProfile | None` | `None` | Hot-reload | 
| `anti_goal_threshold` | `PAA_POLICY__ANTI_GOAL_THRESHOLD` | `Probability (0–1)` | `0.82` | Hot-reload | 
| `auto_confidence_floor` | `PAA_POLICY__AUTO_CONFIDENCE_FLOOR` | `Probability (0–1)` | `0.80` | Hot-reload | 
| `always_gate_risk_profile` | `PAA_POLICY__ALWAYS_GATE_RISK_PROFILE` | `Probability (0–1)` | `0.90` | Hot-reload | 
| `latency_budget_ms` | `PAA_POLICY__LATENCY_BUDGET_MS` | `float (>0)` | `50.0` | Hot-reload | 
| `require_explicit_mandate` | `PAA_POLICY__REQUIRE_EXPLICIT_MANDATE` | `bool` | `False` | Hot-reload | 

#### Topic 5: Sandbox & Containment (`SandboxSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `backend` | `PAA_SANDBOX__BACKEND` | `Literal['auto','subprocess','wsl','docker','dryrun']` | `auto` | Restart | 
| `container_runtime` | `PAA_SANDBOX__CONTAINER_RUNTIME` | `str` | `runc` | Hot-reload | 
| `default_timeout_seconds` | `PAA_SANDBOX__DEFAULT_TIMEOUT_SECONDS` | `float (>0)` | `30.0` | Hot-reload | 
| `container_start_grace_seconds` | `PAA_SANDBOX__CONTAINER_START_GRACE_SECONDS` | `float (>=0)` | `5.0` | Hot-reload | 
| `enforce_peak_rss` | `PAA_SANDBOX__ENFORCE_PEAK_RSS` | `bool` | `True` | Hot-reload | 
| `watchdog_interval_seconds` | `PAA_SANDBOX__WATCHDOG_INTERVAL_SECONDS` | `float (>0)` | `0.25` | Hot-reload | 
| `heartbeat_interval_seconds` | `PAA_SANDBOX__HEARTBEAT_INTERVAL_SECONDS` | `float (>0)` | `5.0` | Hot-reload | 
| `heartbeat_miss_tolerance` | `PAA_SANDBOX__HEARTBEAT_MISS_TOLERANCE` | `int (>=1)` | `3` | Hot-reload | 
| `default_deny_network` | `PAA_SANDBOX__DEFAULT_DENY_NETWORK` | `bool` | `True` | Hot-reload | 
| `max_capture_bytes` | `PAA_SANDBOX__MAX_CAPTURE_BYTES` | `int (>=4096)` | `8388608` | Hot-reload | 
| `absolute_recursion_ceiling` | `PAA_SANDBOX__ABSOLUTE_RECURSION_CEILING` | `int (>=0)` | `4` | Hot-reload | 
| `host_path_map` | `PAA_SANDBOX__HOST_PATH_MAP` | `str` (`inside=host,...`) | `""` | Hot-reload | 
| `default_container_network` | `PAA_SANDBOX__DEFAULT_CONTAINER_NETWORK` | `str` | `""` | Hot-reload | 

#### Topic 6: Storage Substrates (`StorageSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `backend_relational` | `PAA_STORAGE__BACKEND_RELATIONAL` | `Literal['sqlite','postgres']` | `sqlite` | Restart | 
| `backend_vector` | `PAA_STORAGE__BACKEND_VECTOR` | `Literal['auto','qdrant_local','qdrant_server','numpy']` | `auto` | Restart | 
| `backend_graph` | `PAA_STORAGE__BACKEND_GRAPH` | `Literal['auto','kuzu','sqlite']` | `auto` | Restart | 
| `backend_queue` | `PAA_STORAGE__BACKEND_QUEUE` | `Literal['sqlite','redis']` | `sqlite` | Restart | 
| `backend_coldlake` | `PAA_STORAGE__BACKEND_COLDLAKE` | `Literal['filesystem','s3','minio']` | `filesystem` | Restart | 
| `sqlite_path` | `PAA_STORAGE__SQLITE_PATH` | `Path` | `~/.paa/state/paa.db` | Restart | 
| `postgres_dsn` | `PAA_STORAGE__POSTGRES_DSN` | `str | None` (masked) | `None` | Restart | 
| `qdrant_path` | `PAA_STORAGE__QDRANT_PATH` | `Path` | `~/.paa/state/qdrant` | Restart | 
| `qdrant_url` | `PAA_STORAGE__QDRANT_URL` | `str | None` | `None` | Restart | 
| `qdrant_api_key_env` | `PAA_STORAGE__QDRANT_API_KEY_ENV` | `str` | `PAA_QDRANT_API_KEY` | Restart | 
| `qdrant_timeout_seconds` | `PAA_STORAGE__QDRANT_TIMEOUT_SECONDS` | `float (>0)` | `30.0` | Restart | 
| `kuzu_path` | `PAA_STORAGE__KUZU_PATH` | `Path` | `~/.paa/state/graph` | Restart | 
| `cold_lake_path` | `PAA_STORAGE__COLD_LAKE_PATH` | `Path` | `~/.paa/cold_lake` | Restart | 
| `s3_endpoint` | `PAA_STORAGE__S3_ENDPOINT` | `str | None` | `None` | Restart | 
| `s3_bucket` | `PAA_STORAGE__S3_BUCKET` | `str` | `paa-cold-lake` | Restart | 
| `s3_secure` | `PAA_STORAGE__S3_SECURE` | `bool` | `False` | Restart | 
| `s3_access_key_env` | `PAA_STORAGE__S3_ACCESS_KEY_ENV` | `str` | `PAA_S3_ACCESS_KEY` | Restart | 
| `s3_secret_key_env` | `PAA_STORAGE__S3_SECRET_KEY_ENV` | `str` | `PAA_S3_SECRET_KEY` | Restart | 
| `redis_url` | `PAA_STORAGE__REDIS_URL` | `str` | `redis://127.0.0.1:6379/0` | Restart | 
| `vault_path` | `PAA_STORAGE__VAULT_PATH` | `Path` | `~/.paa/vault` | Restart | 
| `workspace_root` | `PAA_STORAGE__WORKSPACE_ROOT` | `Path` | `~/.paa/workspaces` | Restart | 
| `zstd_level` | `PAA_STORAGE__ZSTD_LEVEL` | `int (1–22)` | `3` | Hot-reload | 
| `sqlite_busy_timeout_ms` | `PAA_STORAGE__SQLITE_BUSY_TIMEOUT_MS` | `int (>=100)` | `10000` | Restart | 

#### Topic 7: Context & Attention (`ContextSettings` + `AllocatorSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `context.token_ceiling` | `PAA_CONTEXT__TOKEN_CEILING` | `int (>=128)` | `1500` | Hot-reload | 
| `context.worker_token_ceiling` | `PAA_CONTEXT__WORKER_TOKEN_CEILING` | `int (>=64)` | `1000` | Hot-reload | 
| `context.relevance_floor` | `PAA_CONTEXT__RELEVANCE_FLOOR` | `Probability (0–1)` | `0.75` | Hot-reload | 
| `context.confidence_floor` | `PAA_CONTEXT__CONFIDENCE_FLOOR` | `Probability (0–1)` | `0.70` | Hot-reload | 
| `context.invariant_importance` | `PAA_CONTEXT__INVARIANT_IMPORTANCE` | `Probability (0–1)` | `0.85` | Hot-reload | 
| `context.density_proceed` | `PAA_CONTEXT__DENSITY_PROCEED` | `Probability (0–1)` | `0.85` | Hot-reload | 
| `context.density_hydrate` | `PAA_CONTEXT__DENSITY_HYDRATE` | `Probability (0–1)` | `0.40` | Hot-reload | 
| `context.chars_per_token` | `PAA_CONTEXT__CHARS_PER_TOKEN` | `float (>0)` | `4.0` | Hot-reload | 
| `allocator.enabled` | `PAA_ALLOCATOR__ENABLED` | `bool` | `False` | Hot-reload | 
| `allocator.max_results` | `PAA_ALLOCATOR__MAX_RESULTS` | `int (>=1)` | `5` | Hot-reload | 

#### Topic 8: Memory & Curation (`MemorySettings` + `TierSettings` + `VaultSyncSettings`)

| Variable | Env Var | Type & Bounds | Default | Status / Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `memory.prune_confidence_floor` | `PAA_MEMORY__PRUNE_CONFIDENCE_FLOOR` | `Probability (0–1)` | `0.15` (inert unless set) | Hot-reload | 
| `memory.contradiction_threshold` | `PAA_MEMORY__CONTRADICTION_THRESHOLD` | `Probability (0–1)` | `0.75` | Hot-reload | 
| `memory.contradiction_degraded_confidence` | `PAA_MEMORY__CONTRADICTION_DEGRADED_CONFIDENCE` | `Probability (0–1)` | `0.20` | Hot-reload | 
| `memory.relationship_prune_floor` | `PAA_MEMORY__RELATIONSHIP_PRUNE_FLOOR` | `Probability (0–1)` | `0.10` | Hot-reload | 
| `memory.curation_max_runtime_hours` | `PAA_MEMORY__CURATION_MAX_RUNTIME_HOURS` | `float (>0)` | `2.0` | Hot-reload | 
| `memory.extraction_model` | `PAA_MEMORY__EXTRACTION_MODEL` | `str` | `""` | Hot-reload | 
| `memory.drain_max_per_second` | `PAA_MEMORY__DRAIN_MAX_PER_SECOND` | `int (>=1)` | `100` | Hot-reload | 
| `memory.decay_lambda` | `PAA_MEMORY__DECAY_LAMBDA` | `dict[str, float]` | per-domain defaults | **DEPRECATED** | 
| `memory.use_count_reinforcement` | `PAA_MEMORY__USE_COUNT_REINFORCEMENT` | `float (>=0)` | `0.01` | **DEPRECATED** | 
| `memory.decay_sweep_interval_hours` | `PAA_MEMORY__DECAY_SWEEP_INTERVAL_HOURS` | `int (>=1)` | `6` | **DEPRECATED** | 
| `memory.curation_window_start_hour` | `PAA_MEMORY__CURATION_WINDOW_START_HOUR` | `int (0–23)` | `2` | **DEPRECATED** | 
| `tier.dry_run` | `PAA_TIER__DRY_RUN` | `bool` | `True` | Hot-reload | 
| `vault_sync.enabled` | `PAA_VAULT_SYNC__ENABLED` | `bool` | `False` | Hot-reload | 

#### Topic 9: Queue, Effects & Retention (`QueueSettings` + `EffectsSettings` + `RetentionSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `queue.backpressure_depth` | `PAA_QUEUE__BACKPRESSURE_DEPTH` | `int (>=1)` | `10` | Hot-reload | 
| `queue.shed_load_depth` | `PAA_QUEUE__SHED_LOAD_DEPTH` | `int (>=1)` | `50` | Hot-reload | 
| `queue.max_delivery_attempts` | `PAA_QUEUE__MAX_DELIVERY_ATTEMPTS` | `int (>=1)` | `3` | Hot-reload | 
| `queue.visibility_timeout_seconds` | `PAA_QUEUE__VISIBILITY_TIMEOUT_SECONDS` | `float (>0)` | `300.0` | Hot-reload | 
| `queue.entity_lock_ttl_seconds` | `PAA_QUEUE__ENTITY_LOCK_TTL_SECONDS` | `float (>0)` | `60.0` | Hot-reload | 
| `effects.max_capture_bytes` | `PAA_EFFECTS__MAX_CAPTURE_BYTES` | `int (>0)` | `1048576` | Hot-reload | 
| `retention.enabled` | `PAA_RETENTION__ENABLED` | `bool` | `True` | Hot-reload | 
| `retention.dry_run` | `PAA_RETENTION__DRY_RUN` | `bool` | `True` | Hot-reload | 
| `retention.execution_runs_retention_days` | `PAA_RETENTION__EXECUTION_RUNS_RETENTION_DAYS` | `int (>=1)` | `30` | Hot-reload | 
| `retention.queue_done_retention_days` | `PAA_RETENTION__QUEUE_DONE_RETENTION_DAYS` | `int (>=1)` | `7` | Hot-reload | 
| `retention.queue_dead_retention_days` | `PAA_RETENTION__QUEUE_DEAD_RETENTION_DAYS` | `int (>=1)` | `30` | Hot-reload | 
| `retention.recovery_marks_retention_per_correlation` | `PAA_RETENTION__RECOVERY_MARKS_RETENTION_PER_CORRELATION` | `int (>=1)` | `3` | Hot-reload | 
| `retention.vacuum_interval_hours` | `PAA_RETENTION__VACUUM_INTERVAL_HOURS` | `int (>=1)` | `24` | Hot-reload | 
| `retention.cold_lake_gc` | `PAA_RETENTION__COLD_LAKE_GC` | `Literal['off','dry-run','on']` | `off` | Hot-reload | 

#### Topic 10: Cost & Budgets (`CostGateSettings` + `CostSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `cost_gate.enabled` | `PAA_COST_GATE__ENABLED` | `bool` | `False` | Hot-reload | 
| `cost_gate.threshold` | `PAA_COST_GATE__THRESHOLD` | `float (>0)` | `1.0` | Hot-reload | 
| `cost.prompt_usd_per_mtok` | `PAA_COST__PROMPT_USD_PER_MTOK` | `float (>=0)` | `0.0` | Hot-reload | 
| `cost.completion_usd_per_mtok` | `PAA_COST__COMPLETION_USD_PER_MTOK` | `float (>=0)` | `0.0` | Hot-reload | 

#### Topic 11: Observability (`ObservabilitySettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `enabled` | `PAA_OBSERVABILITY__ENABLED` | `bool` | `True` | Restart | 
| `service_name` | `PAA_OBSERVABILITY__SERVICE_NAME` | `str` | `paa-runtime` | Restart | 
| `otlp_endpoint` | `PAA_OBSERVABILITY__OTLP_ENDPOINT` | `str | None` | `None` | Restart | 
| `log_level` | `PAA_OBSERVABILITY__LOG_LEVEL` | `Literal['DEBUG','INFO','WARNING','ERROR']` | `INFO` | Hot-reload | 
| `log_json` | `PAA_OBSERVABILITY__LOG_JSON` | `bool` | `False` | Hot-reload | 
| `trace_retention_days` | `PAA_OBSERVABILITY__TRACE_RETENTION_DAYS` | `int (>=1)` | `30` | Hot-reload | 

#### Topic 12: Specialists, Reflection & MCP (`SpecialistsSettings` + `ReflectionSettings` + `MCPSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `specialists.coding.enabled` | `PAA_SPECIALISTS__CODING__ENABLED` | `bool` | `False` | Hot-reload | 
| `reflection.enabled` | `PAA_REFLECTION__ENABLED` | `bool` | `False` | Hot-reload | 
| `mcp.token_env` | `PAA_MCP__TOKEN_ENV` | `str` | `PAA_MCP_TOKEN` | Restart | 
| `mcp.default_session` | `PAA_MCP__DEFAULT_SESSION` | `str | None` | `None` | Hot-reload | 

#### Topic 13: Ambient Channels & Notifications (`AmbientSettings` + `TelegramChannelSettings` + `AmbientTriggerRuleSettings`)

| Variable | Env Var | Type & Bounds | Default | Apply Mode | 
| ----- | ----- | ----- | ----- | ----- | 
| `ambient.enabled` | `PAA_AMBIENT__ENABLED` | `bool` | `False` | Hot-reload | 
| `ambient.telegram.bot_token` | `PAA_AMBIENT__TELEGRAM__BOT_TOKEN` | `str` (masked) | `""` | Hot-reload | 
| `ambient.telegram.allowed_sender_ids` | `PAA_AMBIENT__TELEGRAM__ALLOWED_SENDER_IDS` | `tuple[str, ...]` | `()` | Hot-reload | 
| `ambient.telegram.operator_chat_id` | `PAA_AMBIENT__TELEGRAM__OPERATOR_CHAT_ID` | `str` | `""` | Hot-reload | 
| `ambient.rules` | `PAA_AMBIENT__RULES` | `tuple[AmbientTriggerRuleSettings, ...]` (`rule_id`, `channel`, `mandate_template_ref`, `sender`, `requires_approval`) | `()` | Hot-reload | 
| `ambient.digest_times` | `PAA_AMBIENT__DIGEST_TIMES` | `tuple[str, ...]` (`HH:MM`) | `('07:30', '19:30')` | Hot-reload | 
| `ambient.push_blocked_on_operator` | `PAA_AMBIENT__PUSH_BLOCKED_ON_OPERATOR` | `bool` | `True` | Hot-reload | 
| `ambient.push_failure` | `PAA_AMBIENT__PUSH_FAILURE` | `bool` | `True` | Hot-reload | 
| `ambient.push_needs_approval` | `PAA_AMBIENT__PUSH_NEEDS_APPROVAL` | `bool` | `True` | Hot-reload | 
| `ambient.quiet_hours_start` | `PAA_AMBIENT__QUIET_HOURS_START` | `str` (`HH:MM`) | `22:00` | Hot-reload | 
| `ambient.quiet_hours_end` | `PAA_AMBIENT__QUIET_HOURS_END` | `str` (`HH:MM`) | `07:00` | Hot-reload | 

#### Topic 14: Deployment, Docker & Provider Secrets (`.env` Management)

| Variable Group | Keys Editable in `/settings` (Stored in `.env` Only) | Safety Rule | 
| ----- | ----- | ----- | 
| **Provider API Keys** | `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `TOGETHER_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY`, `FIREWORKS_API_KEY`, `PERPLEXITY_API_KEY`, `AZURE_OPENAI_API_KEY` + any custom `api_key_env` | Always masked; never echoed to logs or ledger; linked with `/model` Tab 2. | 
| **Docker / Compose Stack** | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `S3_ROOT_USER`, `S3_ROOT_PASSWORD`, `S3_BUCKET`, `DOCKER_GID`, `PAA_DATA_DIR`, `COMPOSE_PROFILES` | Shows credential-drift warning (`docker compose up -d --force-recreate`) when Postgres/S3 creds change. | 
| **Image Fetcher (Host)** | `PAA_COMPOSE_FILE`, `PAA_FETCH_MAX_ATTEMPTS`, `PAA_FETCH_BASE_DELAY`, `PAA_FETCH_TIMEOUT`, `PAA_IMAGE_MIRROR` | Marked `Host Shell Override` with copyable `export` snippet. | 

## 9. Phased Implementation Plan & Verification Strategy

### Phase 1: Python Control-Plane Bridge & Schema API

* Add `WS /ws/control-plane`, `/providers/*`, `/settings/schema`, `/settings/values`, `PATCH /settings`, `/cli/dispatch`, `/workspace/files`, and `/skills/catalog` to `src/paa/api/app.py`.

* Implement atomic `.env` writer with comment preservation, `0600` permissions, and Pydantic cross-field validation.

* **Validation:** `pytest tests/api/` + `mypy src` + `ruff check src tests`.

### Phase 2: OpenTUI Shell, Multi-Pane Layout & `@opentui/keymap`

* Scaffold `tui/` workspace using `@opentui/core`, `@opentui/solid` (or `@opentui/react`), and `@opentui/keymap`.

* Implement all 15 chrome elements (Section 3), responsive breakpoints, `<scrollbox>` with sticky auto-follow, mouse selection/OSC-52 copy, and `paa chat` supervisor launcher in `src/paa/cli/chat.py` (keeping `--plain` untouched).

* **Validation:** In-memory OpenTUI snapshot & input simulation tests via `@opentui/core/testing`.

### Phase 3: Composer, Triggers & Command Palette

* Build `<textarea>` Composer with all 11 input capabilities (including Vim mode, undo/redo, draft persistence, prompt stashing, external `$EDITOR` handoff).

* Wire `/`, `@`, `!`, `$`, `#` autocomplete popovers, `Shift+Enter`, `Tab`, and `Ctrl+K` Command Palette with full `paa --help` CLI command parity.

### Phase 4: Four-Tier Control Plane (`News AI`, `/<task_name>`, `/sub_agent`, `/dashboard`)

* Implement News AI executive narrator stream on Tier 0.

* Build `/<task_name>` Planner workspace enforcing the minimal-noise collapsed sub-agent summary rule.

* Build `/sub_agent` picker and full-detail direct interaction view.

* Build `/dashboard` multi-task matrix with inline project-scoped Question & Gate Resolution panel.

### Phase 5: `/model` Provider CRUD & `/settings` All-Variables Studio

* Build `/model` two-tab modal with configured-provider filtering, live model discovery, and Add/Update/Remove provider workflows with connection probing.

* Build `/settings` two-pane schema-driven studio covering all 14 topics and 130+ variables, live validation, diff preview, and hot-reload vs `.env` persistence.

* **End-to-End Verification:** Automated headless TUI tests verifying `/model` CRUD, `/settings` round-trip persistence + conflict refusal, `/dashboard` gate approval, `/<task_name>` minimal-noise rendering, and full `paa --help` command coverage.