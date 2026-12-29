# `paa.chat` — chat surface, built-in tools, and workspace door

- **Package:** `src/paa/chat/` (`native_tools.py`, `service.py`, `extensions.py`, `work_tools.py`)
- **Surfaces:** `src/paa/cli/chat.py` (`paa chat`, `paa chat --plain`), `src/paa/tui/chat/wiring.py`
- **Config:** `ChatSettings` (`src/paa/config.py:1388-1400`)

`paa chat` drives the runtime through two separate, opt-in tool doors. Neither is enabled by default.

## Read-only built-in tools (`PAA_CHAT__TOOLS_ENABLED`)

`ChatSettings.tools_enabled` (`src/paa/config.py:1400`, env var `PAA_CHAT__TOOLS_ENABLED`, default
`false`) gates whether the built-in read-only runtime catalogue is registered onto the chat
extension surface (`src/paa/tui/chat/wiring.py:490-491`).

```bash
export PAA_CHAT__TOOLS_ENABLED=true
paa chat
```

When enabled, `register_builtin_tools()` (`src/paa/chat/native_tools.py:83-129`) derives the
catalogue from `build_runtime_tools(runtime)` intersected with `READ_ONLY_TOOLS`
(`src/paa/coder/runtime_tools.py:86-97`):

| Tool | Scope |
|---|---|
| `check_runtime` | Read-only runtime health and status check |
| `list_tasks` | List tasks from the runtime substrate |
| `task_status` | Read status for a single task |
| `read_ledger` | Read ledger events |
| `verify_ledger` | Verify ledger hash-chain integrity |
| `recall_facts` | Query recalled memory facts |

Each tool is registered lazily as a `provider="native"` skill contract (`BUILTIN_TOOLS_VERSION =
"1.0.0"`) and dispatched through the `@use-skill` convention with the usual USA permission check,
risk gate, and `TOOL_CALL_*` journal auditing. Enabling `PAA_CHAT__TOOLS_ENABLED` adds these lines
to the turn's `[capabilities]` prompt section; operator-installed skills with the same name take
precedence and are not clobbered.

Mutating runtime tools (`submit_task`, `run_task`, `remember_fact`) are intentionally excluded from
this read-only catalogue (`src/paa/chat/native_tools.py:73-76`).

## Workspace work-tools door (`--workspace`, `--mode`)

The coder work catalogue (file read/edit, shell, git) is a **separate door** from
`PAA_CHAT__TOOLS_ENABLED` (`src/paa/cli/chat.py:399-411`):

| Flag | Default | Behavior |
|---|---|---|
| `--workspace <path>` | unset | Opt-in jailed working tree for file, shell, and git tools. Without it, chat offers no work tool at all. |
| `--mode <mode>` | `ask` | Coder policy mode for the `--workspace` door: `ask` (confirm risky calls interactively via modal in TUI or `y/N` in `--plain`), `accept_edits` (auto-allow workspace edits), or `plan` (read-only; every mutating tool is refused). At runtime `PermissionMode` (`src/paa/coder/permissions.py:40-56`) also accepts `bypass` (trusted, unattended runs only; deny rules still win). Requires `--workspace`. |

`--mode` configures only the `--workspace` tool door; the runtime-wide `PAA_POLICY__MODE` setting
is untouched (`src/paa/cli/chat.py:44-46`).
