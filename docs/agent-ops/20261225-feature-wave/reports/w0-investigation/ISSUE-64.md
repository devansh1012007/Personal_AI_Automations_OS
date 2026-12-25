# W0-64 — Investigation: chat agent access to tools, MCP, file edits, shell (issue #64)

**Repo under review:** `/home/z/my-project/work/PAA` (read-only), branch state ≈ post-merge of PRs #235–#243 (git log: `f06d8a7f`, `b74903be` = PR #241 "fix(skills): enforce the always-gate risk threshold at skill dispatch"). All citations are `file:line` in that clone.

---

## Summary verdict

Issue #64 is **substantially pre-built** by the C8.4 "chat extension surface" wave and only **partially wired**:

- **Tools (skills + MCP): DONE.** The chat loop already carries a capability catalogue in its prompt and an `@use-skill` text directive that dispatches through the full existing gate stack — USA permission check before any sandbox boots, always-gate risk threshold (PR #241), provider adapter under containment, and coder-journal `TOOL_CALL_*` rows on a fresh per-call lineage (`src/paa/chat/extensions.py:869-981`). MCP servers are consumed as capabilities end-to-end (`paa skills mcp` CLI → `install_mcp_server` → registry rows → same dispatch door).
- **File edits + shell: NOT wired to chat.** The primitives exist and are heavily tested (fs write/read tools with workspace jail, `BashTool` with protected-path window and drift backstop, effect capture/rollback), but the chat service has **no workspace binding, no built-in tool catalogue, no ASK/confirm callback, and no config flag** gating any of it.
- **UI visibility: HALF-DONE.** `TurnResult.skill_calls` exists (`src/paa/chat/service.py:85-88`) but is rendered nowhere; in-stream status is a single `[running skill X…]` line (`src/paa/chat/loop.py:1188-1189`); `/details` (plain) and the TUI system line show only recalled/signals/budget.

The implementation agent should **wire, not reinvent**: extend the existing extension-surface dispatch door, bind a workspace, render what `TurnResult` already carries, and default everything off via `ChatSettings` (the repo's risky-feature pattern: `cross_session_episodic=False`, `save_model_choice=False`, `allow_unverified` opt-in).

---

## Chat loop today (file:line)

| Aspect | Where | Notes |
|---|---|---|
| Pipeline | `src/paa/chat/loop.py:1055-1097` | `ChatLoop` = built-in pipeline #2 (`builtin.chat`, v4.1.0), one conversational turn per `run(task, ctx)`. |
| Per-turn flow | `src/paa/chat/loop.py:1081-1255` | `turn_proposed` (ledger-before-side-effect, :1090) → `recall` (:1102) → `episodic_turns` (:1103) → `build_context` slot (:1111) → `render_chat_prompt` (:1133) → `think` (:1149) → bounded `@use-skill` rounds (:1169-1208) → `remember` user+assistant (:1215-1219) → `turn_completed` (:1232). Cancel is shielded + re-raised (:1256-1265). |
| Model seam | `src/paa/chat/loop.py:205-217` | `ChatModel` protocol: `reply(prompt, on_delta) -> ChatReply{text, tokens_used}` — **free text only, no tool-call protocol**. `ProviderChatModel` sends a single `Message(role="user", content=prompt)` (`:390-395`); `EchoChatModel` offline default (`:345`); `build_chat_model` (`:407`). |
| Prompt render | `src/paa/chat/loop.py:220-264` | Sectioned prompt: `[persona] [facts] [history] [capabilities] [skill results] [message]`. The `[capabilities]` section lists live skills + the `@use-skill` convention (`:253-259`). |
| Tool-call protocol (text) | `src/paa/chat/loop.py:170-183, 267-299` | `@use-skill <name>` first line + JSON body; `parse_skill_directive` (`:275`) is total (returns `None` on malformed); bound `_MAX_SKILL_CALLS_PER_TURN = 3` (`:183`); duplicate directive short-circuits (`:1174-1184`). Deliberately plain text ("the chat seam streams text, not structures", `:170-176`). |
| Facade (ADR-0051) | `src/paa/chat/loop.py:427-1003` | `ChatTurnFacade`: host-minted grants `CHAT_CAPABILITIES = {RECALL, REMEMBER, THINK}` (`:111`) plus `USE_SKILL` when a dispatcher is bound (`:117-119`); profile capability ceiling intersected at mint (`:494-505`, `ci_verify_only` → empty set, fail-closed); `use_skill` (`:952-966`) delegates to the `SkillDispatcher` protocol with `session_id` (`:135-149`); all other doors (`call_agent` :946, `gate` :968, `submit_plan` :972, `check_policy` :982, `commit` :986, `sub_run` :990) refuse with `CapabilityNotGrantedError`. |
| Session journal | `src/paa/chat/session.py:62, 98-109, 299-557` | Event vocabulary `CHAT_SESSION_*` / `CHAT_TURN_*` / `MEMORY_RECALL_*`; payloads bounded (`_MAX_REASON_CHARS=200` :82, id budgets :86-93); message text attested by SHA-256, never carried (`turn_proposed` :392-411, `turn_completed` :413-449). `Tool calls are NOT in this vocabulary` — by design the C8.4 rounds leave the session vocabulary unchanged (`loop.py:1160-1165`). |
| Host service | `src/paa/chat/service.py:91-353` | `ChatService.send` (`:266-328`): snapshots the capability catalogue **before** the turn (`:295-303`), mints the facade (`:304-320`), runs `ChatLoop` (`:327`). `TurnResult.skill_calls` (`:85-88`) = "caller-facing summary; the tool-call audit lives on the TOOL_CALL_* lineages". |
| Settings | `src/paa/config.py:1333-1384` | `ChatSettings`: `model="echo"`, `save_model_choice=False`, `token_budget=None`, `cross_session_episodic=False`, `streaming`, `last_k_turns=6`, `recall_k=5`, `persona`. **No tools/workspace flags today.** |

**Bottom line:** chat is conversational text with a *skills-only* tool door. There is no native provider function-calling protocol, no built-in/runtime tool catalogue, no file-edit/shell path, and no workspace concept anywhere in `src/paa/chat/`.

---

## Existing tool/permission/sandbox machinery to reuse (file:line per capability)

### 1. Tool dispatch (the chat door that already exists)

- **`ChatExtensionSurface`** — `src/paa/chat/extensions.py:414-424` (constructed with ledger, db, home, **sandbox**, AST scanner, `permission_mode`, `allow_unverified`, `mandate_permissions`, `harness_attached`, `always_gate_risk_profile`; `:427-440`).
  - `discover()` `:508-547`; five-gate `install()` `:551-631` (SIGNATURE→CONTENT_HASH→AST_SCAN→PERMISSIONS→SMOKE_TEST; refusal leaves zero trace); `activate()` `:656-692`.
  - `install_mcp_server()` `:806-851` — refuses without a sandbox (`:824-828`), maps each **granted** tool to a registry row on one shared lineage.
  - `capability_catalogue()` `:855-867` — only what a turn could actually dispatch (policy-filtered `list_active`).
  - **`dispatch_skill()` `:869-970` — the door issue #64 wants extended.** Order: `LedgerToolJournal.before` → `TOOL_CALL_PROPOSED` **before gate and effect** (`:920-921`) → mandate-leg permission check inside the refusal boundary (`:932-937`) → `usa.dispatch(...)` with the sandbox (`:938-944`) → `TOOL_CALL_DENIED` on refusal (`:945-949`), `TOOL_CALL_FAILED` on crash (`:950-952`), `TOOL_CALL_COMPLETED` with result digest (`:953-954`); `ok-but-invalid-output` is forced to a failed result so audit and conversation agree (`:956-969`).
  - `dispatch_skill_text()` `:972-981` (renders via `render_skill_result` `:345-361`, bounded to 4000 chars `:141`).
  - `_usa_for()` `:983-1017` — builds the USA per dispatch; **note: only `mcp_server`/`claw_hub`/`marketplace` adapters are bound (`:1000-1012`); `native` gets an empty adapter list today** — the natural seam for built-in tools.
  - `_grants()` `:1019-1024` — `mandate ∩ policy`, tighten-only.
- **The chat loop calls it** through `facade.use_skill` (`src/paa/chat/loop.py:952-966`) and the bounded rounds (`:1169-1208`).
- **Wiring:** TUI/plain/ACP all bind the surface — `src/paa/tui/chat/wiring.py:342-375` (`_extension_surface`, degrade-never-raise, threads `always_gate_risk_profile` from `PolicySettings`), `src/paa/cli/acp.py:124,149-155` (the ACP-served chat carries the same surface).

### 2. USA — the unified skill dispatch state machine

- `src/paa/skills/usa.py:203-354` — `dispatch()`: step 1 registry resolve (`:225`), step 2 input-schema validation (`:232`), **step 3 security authorization before any sandbox boots** (`:242-254`), **step 3.5 always-gate risk threshold** (`:256-300`, PR #241: effective risk `max(declared, permission_floor, provider_floor)`, gate callback or refuse-and-record), step 5 secret proxy (`:310-334`), step 4 sandbox + adapter invoke (`:345`), steps 6-7 output validation + reliability EWMA (`:353-354`, `:356-432`).
- Risk floors: `src/paa/skills/risk_gate.py:85-111` (`FILE_DELETE/SCHEMA_MIGRATE/EXTERNAL_WRITE`=0.90, `NET_EGRESS/SECRET_READ`=0.75; providers `claw_hub/marketplace/mcp_server`=0.60, `native`=0.00, unknown→1.0 fail-closed), `evaluate_risk_gate` `:181-190`.
- Threshold config: `src/paa/config.py:494` (`PolicySettings.always_gate_risk_profile=0.90`).

### 3. MCP client (consume external MCP servers)

- `MCPClient` — `src/paa/skills/adapters/mcp.py:189-590`: contained duplex session (`start()` requires a `Sandbox`, `:232-242`; argv never a shell string), `initialize()` `:533`, `list_tools()` `:549` (paginated, `_MAX_TOOL_PAGES=100` `:173`), `call_tool()` `:578`.
- `McpServerAdapter` — `:593-994`: `discover()` `:713-759` refuses without sandbox (`:722-725`) and **filters by `manifest ∩ mandate ∩ policy`** (`:749-757`, a tool not granted is not exposed); `invoke()` `:851-994` runs the deterministic gate **before the server child is spawned** (`:907-931`), journals `TOOL_CALL_PROPOSED` before the gate and any spawn (`:898-905`), refuses unsandboxed (`:875-880`), converts timeouts/connection errors to `ok=False` samples, and journals cancel/denial honestly (`:937-977`).
- CLI door: `paa skills mcp -- <argv>` — `src/paa/cli/skills.py:269-304`.
- **Chat already dispatches MCP tools**: `install_mcp_server` registers them as capabilities; `_usa_for` binds the `mcp_server` adapter per dispatch (`extensions.py:1000-1008`); tests pin it (`tests/chat/test_extensions.py:501-588` `TestMcpToolsAsChatCapabilities`).
- (Reverse direction, not needed for #64: PAA exposes itself over MCP — `src/paa/mcp/server.py:454`, six tools incl. `chat_send` `:1074`; per-call gate `manifest ∩ mandate ∩ policy` `:804-829` with policy ceilings `:831-851`; wrapped unchanged by `builtin.mcp-host` `src/paa/mcp/host.py:381`.)

### 4. File edits (read/write/edit)

- `build_fs_write_tools(workspace)` — `src/paa/coder/fs_write_tools.py:163-199`: `WriteFileTool` `:393`, `EditFileTool` `:449`, `ApplyPatchTool` `:525`; workspace jail (`_jail` `:583`), size ceilings 256 KiB (`MAX_CONTENT_BYTES`/`MAX_PATCH_BYTES` `:101-104`); `plan_file_effect` `:201` mints compensable effects (prior bytes to blob store) — the capture seam.
- `build_fs_read_tools` — `src/paa/coder/fs_read_tools.py` (read-only catalogue, names in `READ_ONLY_TOOLS`).
- Git tools: `src/paa/coder/git_tools.py` (host exec gate — `tests/coder/test_git_host_exec_gate.py`).
- Effect/rollback spine: `src/paa/effects/files.py` (capture_prior_for_mutation, per_path_lock), `src/paa/effects/spec.py` (EffectSpec/EffectKind), `src/paa/effects/rollback.py`, and the **classification registry** `src/paa/effect_classification.py:175-296` (`TOOL_EFFECT_DECISIONS`: `write_file`/`edit_file`=effect, `apply_patch`=per-hunk, `bash`=coarse WORKSPACE_DRIFT, `git_stage`/`git_commit`/`submit_task`/`run_task`/`remember_fact`=irreversible) + `DEFERRED_CLASSIFICATIONS` `:324-347` (the "coder.tool-loop facade" row is the exact precedent for an honestly-deferred chat tool door).
- ACP-mediated minimal set (a *third* precedent): `src/paa/recorder/tools.py:74-130` — `bash` (sandbox, argv-never-shell), `read_file`/`write_file` (in-process, jail + caps), deliberately "boring".

### 5. Shell exec

- `BashTool` — `src/paa/coder/shell_tools.py:887-1506`, `build_shell_tools` `:1514`: sandbox-backed one-shot (`SandboxSpec` argv-only), effective-timeout cap + combined capture cap (`:174-187`), protected-path enforcement in three layers (static reference scan, read-only chmod window, post-call drift backstop — `:188-206`), model-supplied string bounds (`_MAX_COMMAND_CHARS=100_000`, `_MAX_ENV_ENTRIES=64`, `_MAX_ENV_VALUE_CHARS=8192` `:234-236`).
- Sandbox contract: `src/paa/sandbox/base.py:869-941` (`Sandbox.run` `:895`, `open` `:906`, `run_within` `:920`), `SandboxSpec` `:193` (env allowlist via `build_child_env` `:730`, **never `os.environ`**), `SandboxSession` duplex `:501`, `assert_inside_workspace` `:638`, backends in `sandbox/{subprocess,docker,wsl,dryrun}_backend.py`.

### 6. Approval gate (ASK / human confirmation)

- Coder loop order (the gold standard): `src/paa/coder/loop.py:298-468` `_handle_call` — PRE hook → producer capture (T-101, `:347-372`) → journal `PROPOSED` (`:379`) → **permission check** (`:392`) → **human prompt on ASK** via `ConfirmCallback` (`:406-415`, default **denies** — `agent.py:181-185` `_deny_confirm`) → execute (`:418`) → drift settle + `COMPLETED` (`:436-442`) → POST hook (`:459`).
- Facade re-expression (the closest precedent for a chat-shaped door): `src/paa/coder/pipeline.py:452-572` `CoderLoopFacade.use_skill` — identical order, denial is a *result* fed back to the model, not an exception.
- USA gate callback (risk-based): `src/paa/skills/usa.py:75-79, 165-187` — `gate_callback=None` means refuse-and-record; **the chat surface constructs the USA with no callback today** (`extensions.py:1013-1017`), so at/above 0.90 effective risk chat refuses (recorded) rather than prompting.
- Permission machinery (two vocabularies — do not conflate):
  - Coder tools: `src/paa/coder/permissions.py` — `PermissionMode` ASK/ACCEPT_EDITS/PLAN/BYPASS `:40-56`, `ToolPermissionPolicy.evaluate` deny>PLAN-mutating>allow>ask>mode-default `:256-305`, `DEFAULT_MUTATING_TOOLS` globs `:207-221`, deny-wins asymmetry in `PermissionRule.parse` `:154-193`.
  - Runtime-wide: `src/paa/core/types.py:831-863` — `Permission` (SANDBOX_RUN, WRITE_HOT, NET_EGRESS, FILE_DELETE, SECRET_READ, …), `PermissionMode` AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK/READ_ONLY, `PolicyProfile` `:1125-1143`; chat's facade carries the core mode (`loop.py:511-518`).

### 7. Audit trail

- Coder journal: `src/paa/coder/journal.py` (`LedgerToolJournal` — `TOOL_CALL_PROPOSED/DENIED/COMPLETED/FAILED`; args attested via `args_sha256_of`/`args_preview_redacted`, never carried; blobbed oversized rows N2.6). Chat skill dispatch already writes these on fresh per-call lineages (`extensions.py:896-920`).
- Chat journal: `src/paa/chat/session.py:299-557` (session vocabulary only). UI-side: `src/paa/tui/chat/journal.py:43-123` (ring + rotated `chat.log`, F12 drawer) and the runtime log redirect `src/paa/cli/chat.py:285-318`.
- Ledger invariant: event before side effect, `AGENTS.md:82-84`; sweep closes outcome-less PROPOSED rows (`src/paa/ledger/recovery.py`, chat-only-lineage sweep reads `CHAT_EVENT_TYPES`).

### 8. Recovery / replay

- Interrupted-call classification joins ledger rows to transcripts by `(tool, args_sha256)` — `src/paa/coder/agent.py:292-337`; facade replay serves recorded tool results without re-executing (`src/paa/coder/pipeline.py:474-486`, ADR-0050). The chat turn itself is replayable (`tests/chat/test_replay_chaos.py`).

---

## Gap analysis (what's missing to wire chat in)

1. **Discovery of built-in/runtime tools.** Chat's catalogue only contains **skills-registry rows** (claw_hub/marketplace/mcp_server). The coder's built-in catalogue (`build_runtime_tools` nine ledger/memory tools `runtime_tools.py:105-127`; fs read/write; shell; git — composed by `build_work_tools` `coder/agent.py:412-449`) never reaches the chat prompt. `_usa_for` binds no `native` adapter (`extensions.py:1000-1017`), so `NativeAdapter` (`skills/adapters/native.py:70-108`, in-process callables, provider floor 0.0) is the unused seam.
2. **Call protocol for built-ins.** The `@use-skill` convention works for any registry row; built-ins need either (a) native-skill registration (contract + output schema per tool) or (b) a second dispatcher door on `ChatTurnFacade` that runs the coder gate order (`CoderLoopFacade.use_skill` shape, `coder/pipeline.py:452`). Native function-calling at the `ChatModel` seam does not exist and is explicitly *not* the repo's chosen protocol (`loop.py:170-176`).
3. **File-edit/shell for chat.** `ChatService`/`ChatWiring` carry no `Workspace` (`wiring.py:64-100`: service, ledger, db, settings, creator, signals, home, permission_mode, resilient, sandbox, extensions, context_settings, model_source — no workspace). No CLI flag (`paa chat` has no `--workspace`; contrast `paa agent` `cli/coder.py:159-166, 284-306` which resolves a workspace and passes `--mode/--allow/--deny/--yes`). No `confirm` callback on the chat path, so ASK-gated file/shell calls would auto-deny (the honest default, `agent.py:181-185`) — the TUI/plain must supply a prompt for the feature to be usable.
4. **Config gating.** `ChatSettings` has no tools/workspaces flags; every risky feature in this repo is default-off (`cross_session_episodic` `config.py:1370`, `save_model_choice` `:1353`, `allow_unverified` opt-in `extensions.py:436`, MCP discovery refuses without sandbox).
5. **Rendering.** `TurnResult.skill_calls` is computed (`loop.py:1250`, `service.py:351`) but **rendered nowhere**: TUI system line shows only recalled/signals/budget (`tui/chat/app.py:942-946`), plain `/details` the same (`tui/chat/plain.py:593-606`). Per-call status is one in-stream line `[running skill X…]\n` (`loop.py:1186-1189`). No tool-call section in the Details surface, no entries in the chat Journal ring (`tui/chat/journal.py`), and `TOOL_CALL_*` rows ride fresh lineages not correlated to the chat session (deliberate C8.4 choice, `loop.py:1160-1165`; the same known gap is named for MCP host `mcp/host.py:36-39`).
6. **Effects honesty for a chat file-edit/shell door.** If chat runs `write_file`/`edit_file`/`apply_patch`/`bash` without the capture seam, the guard `tests/conventions/test_tool_effect_guard.py` (consumer of `effect_classification.py`) requires either the existing per-tool rows (they exist) *on the surface that mints them* or a `DEFERRED_CLASSIFICATIONS` surface row — the "coder.tool-loop facade" precedent (`effect_classification.py:324-344`) is exactly this shape.
7. **Two permission vocabularies.** Chat currently gates dispatch by the **core** `PermissionMode`/`Permission` legs (USA); the fs/shell tools were built under **coder** `ToolPermissionPolicy`. The implementation must pick the governing policy for chat's built-in tools and document the mapping (or run both: USA legs for registry skills, `ToolPermissionPolicy` for the coder catalogue — which is precisely what `CoderLoopFacade` does, `coder/pipeline.py:519-539`).

---

## Recommended plan (phased)

Repo philosophy check: risky features ship **default-off, config-gated, degrade-never-raise** (`cross_session_episodic`, `save_model_choice`, `allow_unverified`, sandbox-less MCP refusal). Apply the same here: every phase is behind a `ChatSettings` flag default `False`.

### Phase 1 — UI visibility + config gate (small, zero-risk, unblocks the acceptance criterion)

- Add `ChatSettings` flags (default off) — e.g. `tools_enabled: bool = False` and later `workspace` — in `src/paa/config.py:1333-1384` (env `PAA_CHAT__TOOLS_ENABLED`), mirroring `cross_session_episodic`'s docstring discipline (why off, what lifting it means).
- Render `skill_calls` where the result already lands:
  - TUI: extend the post-turn system line `tui/chat/app.py:942-946` (e.g. `· tools 2 (skill_a, skill_b)`), plus a Journal ring entry per dispatch (`tui/chat/journal.py:67-73`).
  - Plain: extend `/details` `tui/chat/plain.py:599-604` with the tool-call list and per-call status.
- Tests: `tests/tui/test_chat_app.py`, `tests/tui/test_plain.py` additions; `tests/chat/test_loop.py` untouched (no loop change).

### Phase 2 — built-in/runtime tools through the existing dispatch door (built-ins first)

- Bind a `NativeAdapter` into `ChatExtensionSurface._usa_for` (`extensions.py:983-1017`): register **read-only** built-ins first (`check_runtime`, `list_tasks`, `task_status`, `read_ledger`, `verify_ledger`, `recall_facts` — names already in `READ_ONLY_TOOLS` `runtime_tools.py:86-97`) as `provider='native'` skill contracts (adapters/native.py:93-108 `register(contract, fn)`), each with `required_permissions` declared so the USA's mode gate and risk floors apply (native floor 0.0 — the risk stays honest because the permission floor still applies, `risk_gate.py:85-96`).
- Catalogue + `@use-skill` + `TOOL_CALL_*` journaling then come **for free** from `capability_catalogue` (`extensions.py:855-867`) and `dispatch_skill` (`extensions.py:869-970`) — no new journal vocabulary, no new gate.
- Gate the whole surface addition behind `tools_enabled` (no native registrations → no `[capabilities]` lines → byte-identical prompt when off, preserving `tests/chat/test_loop.py` replay equality).
- Tests: extend `tests/chat/test_extensions.py` (native dispatch case; catalogue filtering by mode; DENIED row on LOCKDOWN), keep `tests/skills/test_usa.py` and `tests/skills/test_dispatch_door_risk_gate.py:199-266` (`TestChatDoorRiskRefusal`) green.

### Phase 3 — MCP polish (mostly done; finish the surfaces)

- MCP discovery+call is already wired (`install_mcp_server` + `paa skills mcp` CLI + dispatch). Remaining: surface MCP install in the TUI Loop Console (`tui/chat/screens.py:945-1021` currently covers package installs) or simply document the CLI verb; ensure per-call status lines render (Phase 1 work covers this).
- Optional and explicitly *out of scope unless asked*: provider-native function-calling in `ChatModel`. The `@use-skill` text convention is a deliberate design (`loop.py:170-176`); widening the seam is a separate feature.

### Phase 4 — file edits + shell (highest risk; workspace + coder gate order)

1. **Workspace binding**: add an optional resolved `Workspace` to `ChatWiring` (`wiring.py`) and `ChatService`, set by a `paa chat --workspace` flag resolved exactly like `cli/coder.py:284-306` (`resolve_workspace`, refusal at the boundary). No workspace → no fs/shell tools offered (the `build_work_tools` precedent: tools exist only when a workspace exists, `coder/agent.py:169-173, 433-438`).
2. **Tool door**: compose `build_work_tools(runtime, workspace)` (`coder/agent.py:412-449`) and dispatch built-ins through the **coder gate order**, reusing `CoderLoopFacade.use_skill`'s exact sequence (`coder/pipeline.py:452-572`) as the template for a chat-shaped `use_skill` extension — PRE hook → journal `PROPOSED` with persisted intent (`compute_persisted_intent`) → `ToolPermissionPolicy.evaluate` (deny-wins; PLAN refuses mutating; `DEFAULT_MUTATING_TOOLS` already covers `write*/edit*/bash*/apply_patch*`) → `ConfirmCallback` on ASK → `tool.run` → `COMPLETED/FAILED` → POST hook. Alternatively expose the work catalogue through `CoderToolLoopPipeline` as a sub-run — but `ChatTurnFacade.sub_run` is a refused capability today (`loop.py:990-992`); widening it is a bigger change than extending the dispatch door.
3. **Confirm callback**: TUI binds an approve dialog; plain loop a y/N prompt; unattended/unbound default **denies** (`_deny_confirm`, `coder/loop.py` + `agent.py:181-185`). Mirror `paa agent`'s `--mode/--allow/--deny/--yes` flags on `paa chat` (`cli/coder.py:115-133, 159-166`).
4. **Effects**: wire the capture seam at the door for file writes (`plan_file_effect` `fs_write_tools.py:201`) and shell (`capture_pre_manifest` + drift settle, `coder/loop.py:347-372, 429-442`) — **or**, if Phase 4 must ship before that wiring, add an honest `DEFERRED_CLASSIFICATIONS` row keyed by surface (e.g. `"chat.tool door"`) with reason + follow-up, exactly like `"coder.tool-loop facade"` (`effect_classification.py:324-344`). The guard (`tests/conventions/test_tool_effect_guard.py`) is the consumer; `docs/modules/effects.md`'s matrix is derived from the registry.
5. **Tests to add** (`tests/chat/test_chat_tools.py`): default-off (no catalogue, prompt byte-identical); workspace jail refusal → `TOOL_CALL_DENIED`; ASK decline → `DENIED` + explanatory result (no abort); PLAN mode refuses `write_file`; sandbox-backed `bash` (protected-path refusal pinned by `tests/coder/test_protected_shell.py` behavior); effect rows minted (or deferred row exists); cancel mid-call closes the row (shielded FAILED, `coder/loop.py:443-452`).

**Default-off/config-gated:** Phase 2 behind `tools_enabled`; Phase 4 additionally behind a workspace being bound (and possibly its own `ChatSettings.worktools_enabled`) — matching how `kind: coding` extensions select the coder loop only when they would actually run (`extensions.py:385-406`).

---

## Risks & conventions

- **ruff 0 findings / mypy strict 0 errors** (`AGENTS.md:39-48`): no `# noqa`, no `type: ignore`, no `cast`, no `Any`-widening; fix code, not symptoms. CI runs the three gates on a matrix of install shapes, minimal shape excludes `src/paa/api`+`src/paa/tui` from mypy (`AGENTS.md:454-466`).
- **No new dependencies**; Textual stays the `[tui]` extra (chat `--plain` must keep working without it — `cli/chat.py:8-14`; conventions lock `tests/conventions/test_tui_collection_guard.py`).
- **README status block regenerated** via `scripts/status.py` (README.md:329; every recent merge carries a "regen status block" commit).
- **Docs citations are promises**: `tests/conventions/test_docs_references.py` extracts every `path:line` from markdown (excluding `docs/agent-ops/`, `docs/plans/`) and fails on moved/blank lines (`AGENTS.md:488-498`) — expect citation re-pinning when `src/paa/chat/*` lines shift.
- **Import conventions lock** (`tests/conventions/test_import_conventions.py`): `RelationalBackend` resolved one way; every `if TYPE_CHECKING:` block must be classified in the same commit (`AGENTS.md:411-434`).
- **Tool-effect guard** (`tests/conventions/test_tool_effect_guard.py`): every mutating tool classified or a deferred-by-surface row (see Phase 4.4).
- **Ledger-before-side-effect** is non-negotiable (`AGENTS.md:82-84`); reuse `TOOL_CALL_*` — do **not** mint new chat event types for tool calls (the C8.4 design already avoided this deliberately; adding an `EventType` has a multi-file checklist, `AGENTS.md:88-93`).
- **Security review surface** (this PR will attract it): ordering (authorization before sandbox boot), deny-wins, protected-path window, secrets never in payloads/child env (`build_child_env` `sandbox/base.py:730`; args attested by hash — `mcp_server` tests pin `TestArgsAreAttestedNotCarried`, `tests/mcp_server/test_tools.py:571`).
- **Two `PermissionMode` enums** exist (`core/types.py:851` vs `coder/permissions.py:40`) — never conflate; document the governing one.
- **Payload bounds**: 8 KB inline ledger limit, bounded reasons (`session.py:79-93`), 4000-char tool-result render cap (`extensions.py:141`).
- **Security posture defaults**: sandbox required for anything out-of-process (MCP invoke refuses without one, `adapters/mcp.py:875-880`); ASK without a prompt = deny.

---

## Scope boundary (for the implementation agent)

**DO:**
- Wire chat to the existing doors: `ChatExtensionSurface.dispatch_skill`, `UnifiedSkillAdapter.dispatch`, `McpServerAdapter`, `build_fs_*_tools`, `build_shell_tools`, `build_work_tools`, `LedgerToolJournal`, `ToolPermissionPolicy`, `resolve_workspace`.
- Reuse the `[capabilities]` prompt section + `@use-skill` directive protocol as-is.
- Render what `TurnResult` already carries.
- Default-off config flags per repo philosophy.

**DO NOT:**
- Build a new sandbox, a new policy engine, a new journal vocabulary, or **any ad-hoc exec path** (no `subprocess` outside the sandbox backends; argv-only, never shell strings).
- Bypass existing gates (the USA permission check before sandbox boot, the always-gate risk threshold, deny-wins, the mandate intersection, the five install gates).
- Re-implement file-edit/shell primitives — call the coder factories.
- Widen the `ChatModel` seam to provider-native function calling (deliberate design; separate issue if ever wanted).
- Re-architect the chat loop's turn flow or event vocabulary.

---

## Open questions

1. **Which permission vocabulary governs chat's built-in file/shell tools** — coder's `ToolPermissionPolicy` (ASK/ACCEPT_EDITS/PLAN/BYPASS + allow/deny rules, built for exactly these tools) or the core `PermissionMode`/`Permission` legs the chat facade already carries (USA path)? Both are precedents (`CoderLoopFacade` uses the former; `ChatExtensionSurface` the latter). Recommend: `ToolPermissionPolicy` for the coder catalogue, core legs unchanged for registry skills — but the mapping between the CLI's `--mode` and both vocabularies must be documented in one place.
2. **Effects on day one or deferred?** Wire the capture seam (Phase 4.4) or add the honest `DEFERRED_CLASSIFICATIONS` surface row? The guard forces the choice; the deferred row is the faster ship, the seam is the honest one.
3. **Correlation**: should chat tool calls link to the chat session lineage (the coder journal already carries `session_id` in `ToolCtx`, `coder/journal.py`) instead of fresh anonymous lineages (`extensions.py:906`)? The MCP host names session-to-call correlation as a known follow-up (`mcp/host.py:36-39`) — #64's "visible in Details/logs" leans toward correlating, at least via `ToolCtx.session_id`.
4. **Bound**: is `_MAX_SKILL_CALLS_PER_TURN = 3` (`loop.py:183`) enough once shell+edit are live, or should a chat "deep work" request delegate to the coding loop (`kind: coding` already selects `CODING_FALLBACK_PIPELINE` at activation, `extensions.py:773-777`) instead of raising the bound?
5. **Acceptance reading**: does "chat discovers tools" mean the in-prompt `[capabilities]` catalogue (already true for skills/MCP) or an explicit TUI tools browser? Recommend the former + a `/tools` command on plain, but confirm with maintainer.
6. **Confirm UX**: which ASK prompt surfaces first — TUI modal (Textual) and plain y/N — and does the unattended `paa chat --plain` path keep the deny-by-default posture?
