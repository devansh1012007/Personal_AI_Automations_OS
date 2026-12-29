# Module: Coder agent (`src/paa/coder/`)

## Module identity

- **Name:** Coder agent (`paa agent`)
- **Path:** `src/paa/coder/`
- **Main responsibility:** A tool-using agent loop over the `Runtime`, gated by permissions and hooks, driven by a model over a constrained-JSON seam.
- **Architectural layer:** Control / edge
- **Entrypoints:** `CoderAgent.build()`, `CoderAgent.ask(prompt)`, `AgentLoop.run()`
- **Public interfaces:** `CoderAgent`, `MUTATING_RUNTIME_TOOLS` (`agent.py`); `AgentLoop`, `ToolCallingModel`, `Tool`, `LoopResult`, `ModelTurn`, `ToolCall` (`loop.py`); `RouterToolCallingModel` (`model_adapter.py`); `ToolPermissionPolicy`, `DEFAULT_MUTATING_TOOLS`, `PermissionMode` (`permissions.py`); `HookRegistry`, `HookEvent` (`hooks.py`); `Session`, `TurnRole` (`session.py`); `CommandRegistry`, `default_registry` (`commands.py`); `build_runtime_tools` (`runtime_tools.py`)
- **Other modules that depend on it:** `cli/coder.py` (`paa agent` command), `runtime.py` (builds Runtime coder uses)

## Purpose and responsibilities

`paa agent` is the one command that assembles `paa.coder` into something
runnable: build a real `Runtime`, let the model see the runtime's ledger through
`coder.runtime_tools`, and gate every call through the permission policy
(`cli/coder.py` module docstring).

**Position (SPEC 2 C8.3, Wave 8):** the coder is the *preliminary* loop — the
fallback coding loop a run reaches for when **no external harness is attached**,
kept deliberately small per the owner's direction ("not overkill, just enough to
add features to the OS"). External coding harnesses arrive via `paa record`
(the flight recorder mediating their tool calls) and `paa thread` (the control
plane that swaps harnesses mid-task) — never by growing this loop. The position
is machine-readable in the pipeline registry:
`CODING_FALLBACK_PIPELINE = "coder.tool-loop"` (`pipelines/registry.py`),
pinned by `tests/pipelines/test_registry.py::TestTheCodingFallback` and
surfaced by `paa pipeline inspect coder.tool-loop`.

The loop is think → act → observe under permissions & hooks:
1. Hook PRE_TOOL_USE (may modify args or block).
2. Permission check (deny authoritative).
3. Human prompt on ASK (injected callback).
4. Execute tool.
5. Hook POST_TOOL_USE (`coder/loop.py:14`).

The model seam is constrained JSON, not native tool calls: `RouterToolCallingModel`
asks the router for a `{text, tool_calls[]}` object conforming to a schema with
tool names in an enum (`model_adapter.py`).

`ModelTurn.tokens` is always 0 on this path — `max_tokens` never trips;
`max_steps` bounds runs (`AGENTS.md:160`).

## Internal implementation

### `agent.py` — CoderAgent
`CoderAgent.build()` composes `Runtime.build()` + `RouterToolCallingModel` +
`AgentLoop` + `ToolPermissionPolicy` + `HookRegistry` + `Session` (`coder/agent.py:115`).
`MUTATING_RUNTIME_TOOLS = ("submit_task", "run_task")` — these don't match
`DEFAULT_MUTATING_TOOLS` globs, so they're added explicitly to keep `--mode plan`
read-only (`:78`, ADR-0011 context).
`mode` default `ASK`; no `confirm` callback → auto-*deny* (unattended run stops
at first gated call) (`:134`).

### `coder/loop.py` — AgentLoop
`run(user_message)` drives up to `max_steps` (default 25): model proposes,
text recorded, tool calls handled through `_handle_call` (the safety gate),
then returns on `model_finished` / `token_budget_exhausted` / `max_steps_reached`
(`:149`). Denied calls feed an explanatory tool result back to the model
(`:27`).

### The effect producer (T-101): capture → PROPOSED(effect) → mutate → COMPLETED

The loop journals every call through `LedgerToolJournal` (`coder/journal.py`,
payloads at v=2 — the contract is pinned in [`ledger.md`](ledger.md)), and
since the T-101 producer the journal ctx is built at a **capture seam** that
runs strictly between the PRE hook and `journal.before`
(`src/paa/coder/loop.py:508`, called at `src/paa/coder/loop.py:361`):

1. **File tools** (`write_file` / `edit_file` / single-file `apply_patch`):
   `plan_file_effect` (`src/paa/coder/fs_write_tools.py:197`) jails the
   target and captures the prior — bytes (`capture_prior`) or bytes **and**
   permission mode (`capture_prior_for_delete`, `src/paa/effects/files.py:471`)
   — into the blob store, always before the mutation. The minted `EffectSpec`
   rides the frozen ctx (`ToolCtx.effect`, `src/paa/coder/loop.py:926`), so
   PROPOSED attests the compensation before anything touches disk, and
   COMPLETED/FAILED carry the identical spec.
2. **Shell calls**: `BashTool.capture_pre_manifest`
   (`src/paa/coder/shell_tools.py:377`) captures the whole-tree manifest and
   stores it as a blob; the **reference pair** (`workspace_manifest_ref`/
   `workspace_manifest_hash`) is durable in PROPOSED before the shell runs.
   No `workspace_drift` effect is minted yet — the post-run drift half is
   Wave 2's (W2-IMPL-01); the kind/action vocabulary and the
   `restore_snapshot` executor already exist (`effects/files.py`).
3. **Refusal discipline**: a capture failure (directory at the target,
   unreadable prior, blob-store failure) is a refusal, not a proceed —
   `TOOL_CALL_DENIED("capture_failed: …")` alone, disk untouched. A mutation
   without a captured prior is exactly the lost-undo bug class the producer
   exists to kill. `TOOL_CALL_DENIED` never carries an effect or manifest
   fields.

**Cost honesty (measured, not aspirational):** the capture sits in the
ctx-build — *before* the permission gate, the ASK prompt, and the tool's own
argument validation — because the durability requirement (the manifest
reference must be durable in PROPOSED before the shell runs) cannot be met
from inside `BashTool.run`. The consequence: a permission-denied or
arg-refused bash call still performs the full pre-manifest capture (workspace
walk + hash + CAS put; measured **8.8 ms median on a 200-file workspace**,
linear in tree size — the W0 benchmark's single-capture figure; the 17.5 ms
per-shell-call number is the Wave-2 pre+post drift instrument, not this
wave's cost) and stores a blob — though identical trees CAS-dedupe to one
blob. The DENIED row itself stays manifest-free; only the PROPOSED carries
the pair. File-tool capture is not gated behind the permission decision
either — capture-before-permission is the plan's own ordering invariant, and
the denied call's blob is inert, deduped data.

### `model_adapter.py` — RouterToolCallingModel
Implements `ToolCallingModel.propose(window, tools)`: serialises offered tools
as JSON, builds `CompletionRequest`, calls `EscalatingModelRouter.complete_structured`
with `turn_schema()` (tool_calls[].name enum restricted to offered names),
parses back into `ModelTurn` (`:161`). Tokens always 0 (`:32`–`:38`).

### `permissions.py` — ToolPermissionPolicy
Precedence: explicit deny (always wins, even under BYPASS) → explicit allow →
explicit ask → mode default (`:173`). `PLAN` mode refuses all mutating tools
(`:185`). `_MUTATING_TOOLS` globs: `write*`, `edit*`, `bash*`, `shell*`,
`apply_patch*`, `*delete*`, `*write*`, `send_*`, `*_commit*`, `git_stage*` (`:127`).

### `hooks.py` — HookRegistry
`HookEvent`: USER_PROMPT_SUBMIT, PRE_TOOL_USE, POST_TOOL_USE (`:46`) —
every member has a firing site in the loop or the pipeline facade, and the
enum-surface lock (`tests/coder/test_hooks_surface.py`) keeps the enum at
exactly the events `src/paa` fires. First block wins and short-circuits;
hooks that raise are logged and treated as non-blocks (`:105`).

### `coder/session.py` — Session
Append-only JSONL transcript; resume = replay; compaction replaces in-memory
window with SUMMARY turn, on-disk intact (`:84`). `TurnRole`: USER/ASSISTANT/
TOOL_CALL/TOOL_RESULT/SYSTEM/SUMMARY (`:32`).

### `runtime_tools.py` — build_runtime_tools
Seven ledger-facing tools: `check_runtime`, `list_tasks`, `task_status`,
`submit_task`, `run_task`, `read_ledger`, `verify_ledger` (`:85`). They read
the ledger projection (not derived caches) and return JSON with errors as values.

### `src/paa/coder/commands.py` — slash commands
Built-ins: `/help`, `/clear`, `/model`, `/mode`, `/compact`, `/cost` (`:184`–`:189`).
Custom commands from `.md` files with `$ARGUMENTS`/`$1`..`$9` substitution.

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `CoderAgent.ask(prompt)` | prompt string | `LoopResult` | may call submit_task/run_task → writes ledger |
| `AgentLoop.run(user_message)` | user message | `LoopResult` | records session turns; calls tools |
| `ToolPermissionPolicy.evaluate(tool, args)` | tool name + args | `PermissionDecision` | none |
| `build_runtime_tools(rt)` | `Runtime` | dict of tools | none |

## Dependencies and connections

| Component | Relationship | Why | Source |
|---|---|---|---|
| `CoderAgent` → `Runtime.build()` | construct | Real runtime to drive | `coder/agent.py:188` |
| `CoderAgent` → `RouterToolCallingModel` | `propose()` | Model seam | `agent.py:210` |
| `RouterToolCallingModel` → `EscalatingModelRouter` | `complete_structured()` | Inference + escalation | `model_adapter.py:176` |
| `AgentLoop` → `ToolPermissionPolicy` | `evaluate()` | Gate every call | `coder/loop.py:387` |
| `AgentLoop` → `HookRegistry` | `fire()` | Hooks pre/post tool | `coder/loop.py:320`, `:447` |
| `AgentLoop` → `Session` | record turns | Transcript persistence | `coder/loop.py:204` |
| runtime tools → `Runtime.submit/run` | drive tasks | Ledger writes | `coder/runtime_tools.py:290`, `:329` |
| `cli/coder.py` → `CoderAgent.build` | compose | `paa agent` CLI | `cli/coder.py:284` |

## Runtime behavior

- `confirm` callback absent → auto-deny (`coder/loop.py:173`).
- `max_tokens` never trips (tokens always 0); `max_steps` is the bound
  (`AGENTS.md:160`, `coder/loop.py:206`).
- `--mode plan` read-only: `MUTATING_RUNTIME_TOOLS` included in mutating set
  (`agent.py:235`).

## Failure behavior

- Runtime built without a model router → `PaaError` raised loudly
  (`agent.py:193`).
- Hook raising → logged, treated as non-block (`hooks.py:96`).
- Tool execution exception → recorded as error result, loop continues
  (`coder/loop.py:246`).
- `PaaError` from agent turn → reported cleanly at CLI (`cli/coder.py:287`).

## Modification impact

- Adding a mutating tool: add to `MUTATING_RUNTIME_TOOLS` or pass via
  `mutating_tools=` to `ToolPermissionPolicy`, otherwise `--mode plan`
  silently exempts it (`agent.py:235`, AGENTS.md coder section).
- Changing tool names: must match policy globs and the `turn_schema` enum
  (`model_adapter.py:79`).
- Tests: `tests/coder/` (91 tests per README).

## Known gaps

- The coder loop runs through `paa agent` / the `coder.tool-loop` pipeline with built-in
  file/shell/git tools journaled to the ledger (`README.md:256`), not the default worker.
- **The facade door produces no effects (Wave 2).** The `paa pipeline coder.tool-loop`
  facade (`coder/pipeline.py`) builds its journal ctx without the capture seam above, so
  file/shell mutations made through that door journal TOOL_CALL rows but mint **zero**
  effects — `paa rollback` on a facade-run scope finds nothing to compensate. Undo claims
  hold only for runs through `paa agent` (the direct loop) and for pipeline
  child-declared created files until the facade's ctx-build calls the same helpers
  (disclosed in [`effects.md`](effects.md)'s reversibility matrix).
- `RouterToolCallingModel` is the only native-tool-calling-adjacent class;
  nothing in `models/` supports a `tools` wire field (`AGENTS.md:201`).

## Related documents

- [`docs/coder-agent.md`](../coder-agent.md) — full `paa agent` write-up.
- [`modules/agents.md`](agents.md) — base agent protocol.
- [`modules/models.md`](models.md) — escalation router.
- [`modules/storage.md`](storage.md) — runtime tools read ledger/storage.
- [`interfaces/integrations-and-communication.md`](../interfaces/integrations-and-communication.md) — provider config.
