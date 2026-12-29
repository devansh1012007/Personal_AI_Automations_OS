# Module: CLI (`src/paa/cli/`)

## Module identity

- **Name:** CLI
- **Path:** `src/paa/cli/`
- **Main responsibility:** The `paa` Typer command line — the primary human entry point; every command except `serve` is one-shot (build Runtime, do one thing, print, close).
- **Architectural layer:** Edge
- **Entrypoints:** `cli/main.py:app` (Typer), `cli/coder.py:register_agent` (`paa agent`), `cli/chat.py:app` (`paa chat`), `cli/mcp.py:app` (`paa mcp`)
- **Public interfaces:** `app` (`cli/main.py:67`), `register_agent` (`cli/coder.py:109`), `observe` (`cli/observe.py:136`), `record_app` (`cli/record.py:39`)
- **Other modules that depend on it:** `runtime.py` (all commands build `Runtime`), `coder/agent.py` (`paa agent`)

## Purpose and responsibilities

One-shot commands are cheap and always succeed at submission so the request is
durable before any work (`cli/main.py` module docstring). `paa ledger` is the
"explain why it did that" command — walks a task's event chain. `paa doctor`
never overstates backends or isolation (`cli/main.py:13`).

## Commands (`main.py`)

| Command | Line | Behavior |
|---|---|---|
| `version` | 137 | Print `paa {__version__}` |
| `submit` | 143 | Build Runtime; submit; optionally run to completion; print phase/outcome |
| `run` | 214 | Drive a queued task to terminal |
| `status` | 236 | Show replayed `TaskProjection` (phase, steps, attempts, tokens, awaiting/policy reason) |
| `ledger` | 262 | Walk event chain; print chain integrity (verify_chain) |
| `rollback` | 309 | Dry-run plan by default (P-105): newest-first effects with owner calls/actions, exit 0 iff the plan has actionable compensations; `--yes` executes as the verb always has; `--coarse` joins the drift restore into the plan (`--coarse --yes` refused by name while the walk's coarse leg is unlanded) |
| `gate` | 403 | Clear a human gate (`--approve/--reject`) |
| `recover` | 430 | Boot sweep; print JSON summary |
| `doctor` | 448 | Report live backends + sandbox isolation level, plus chat model resolution, MCP token env and TUI-extra rows (SPEC 2 §3.1 C4.6) |
| `serve` | 723 | Build Runtime + Daemon + FastAPI app; uvicorn on `api_host:api_port` |
| `mode` | 773 | Show `PAA_POLICY__MODE=<value>` to set |
| `dashboard` | 1421 | Resolve `--theme <name>` (W9B-4) then run `run_tui(theme=…)` through `_run_dashboard`: the dashboard's every render reads the selected palette; `tui` (line 1436) stays registered as a hidden compatibility alias for the same door |
| `init` | 1526 | The onboarding wizard: the doctor's own checklist, written to `.env` with the why beside each key (W9 C9.6) |

Sub-apps registered on the root app (same one-shot `Runtime` discipline unless
the command is inherently long-running):

| Command | Home | Behavior |
|---|---|---|
| `paa memory <sub>` | `memory_app` (`cli/main.py:1622`) | `facts`/`search`/`signals`/`drain`/`world-model` plus `conflicts list|resolve` for human contradiction review |
| `paa observe -- <cmd>` | `cli/observe.py:136` | The T1 observer: run one CLI in a workspace, leave a `paa-observe-bundle/1` with the manifest diff, git changes and transcript (SPEC 2 W7) |
| `paa record run -- <cmd>` | `cli/record.py:128` | The flight recorder (SPEC 2 W7 C7.3): the harness under a real SandboxSession, tool calls through the MCP policy proxy, the attested bundle at close |
| `paa record verify <run-dir>` | `cli/record.py:372` | The flight record's own verifier: schema, sequence, every chain link, summary, torn tail, finalised |
| `paa chat` | `cli/chat.py:334` | The chat surface (SPEC 2 §3.1 C4.4): Textual TUI, or `--plain` for terminals without the `[tui]` extra; `--session`/`--resume` name a lineage; `--model` overrides `PAA_CHAT__MODEL`; `--theme <name>` picks the palette (W9B-4 — builtins or `PAA_HOME/themes/<name>.toml`; the plain loop refuses the flag, it has no palette) |
| `paa mcp serve` | `cli/mcp.py:152` | The stdio MCP server (SPEC 2 §3.1 C4.5): JSON-RPC 2.0 over stdin/stdout, spawned by the MCP client; the session is journalled as a `builtin.mcp-host` pipeline run (W9-C9.4, see [`interfaces/mcp-server.md`](../interfaces/mcp-server.md)) |

All one-shot commands use `_build_runtime(run_recovery=False)` (`cli/main.py:133`) —
recovery is opt-in per command (an operator decision, `coder/agent.py:139`);
`serve` also does not run recovery at build (daemon does it at start, `daemon.py:132`).

### `paa agent` (`coder.py`)
`--mode ask|plan|accept_edits|bypass`, `--yes` (auto-approve), `--max-steps`,
`--allow`/`--deny`, `--resume`, `--list-tools`, `--verbose` (print the post-hook
per-step session transcript), `--timeout <seconds>` (opt-in whole-call bound on
every provider HTTP request; positive and finite, refused otherwise; overrides
`PAA_MODELS__CALL_TIMEOUT_SECONDS` for this invocation). Confirm callback: `always_yes`
under `--yes`, else `prompt_yes` (blocks on `input`; EOF → deny)
(`cli/coder.py:340` — the callbacks at `:609`/`:615`).

### `paa init` — the onboarding wizard (`init_wizard.py`)

Walks the doctor's own checklist in order — home directory, storage backend,
sandbox backend probe, model provider, permission mode, and a probes-only
`harness and repository` sixth step that writes no key — writing each unset
key into the `.env` of the current directory with the why as a comment beside
it (`cli/init_wizard.py:139`); the file teaches while it configures. A key
that is already set, in the environment or in `.env`, is reported with its
value, source and why and left untouched — an operator's configured runtime
is production, not a setup artifact. The sandbox step reuses the doctor's own
probe helpers (`collect_sandbox_facts` + `sandbox_report_rows`) and states
the degradation the factory only logs — `auto` degrades to process-level
isolation, never silently. The model step defaults to the offline echo pair
(`PAA_MODELS__LOCAL_PROVIDER=echo`, `PAA_MODELS__ESCALATION_PROVIDER=none`):
a first loop that works with no key, and says so. The walk ends at the
scaffold door — `paa pipeline new` is printed, never run. `--interactive` is
the asking half of the boundary (`typer.prompt`/`typer.confirm`); the default
run is non-interactive and idempotent — a re-run reports what is already set
and writes nothing (`cli/init_wizard.py:429`). Exit codes: 0 configured,
1 a step refused (named), 2 usage. The door is registered at the end of
`cli/main.py:2500` with a lazy import, so no cited line above it moves.

## Runtime behavior

- `submit` default `run=True` (`cli/main.py:161`).
- `serve` binds loopback only; `api_host` validator enforced at `Settings`
  construction (`config.py:1621`).
- Every command closes the `Runtime` in `finally` (`cli/main.py:267`, `:280`, etc.).

## Failure behavior

- Invalid correlation id → `typer.Exit(1)` (`cli/main.py:1161`).
- Task not awaiting gate → `PaaError` → printed red, exit 1 (`cli/main.py:583-585`).
- `paa agent` `PaaError` → `[red]error:[/red]`, exit 1 (`cli/coder.py:500-508`).
- Unknown mode → printed red, exit 1 (`cli/main.py:1226-1228`, `cli/coder.py:176-182`).

## Modification impact

- Adding a CLI command: add a `@app.command()` in `main.py` (or register in
  `coder.py` for `agent`); each builds `Runtime` via `_build_runtime`.
- Tests: CLI exercised via `tests/cli/` and `tests/api/` (27 tests API per
  README).

## Known gaps

- Batch commands (`paa submit`/`paa run`) print phase lines rather than
  streaming tokens; the chat surface streams reply deltas (`paa chat`).
- `paa doctor` isolation level reflects the backend's own declaration
  (`isolation_level`, never aspirational — `sandbox/base.py:863`).

## External harness state directories

Thread harness bindings pass only the environment variables named in their
per-harness allowlist. They do not inherit the full operator environment.
The sandbox continues to own HOME, PATH, temporary directories and loader
variables; this keeps scratch files in the workspace and avoids exposing
unrelated host secrets.

For Codex, the binding forwards OPENAI_API_KEY when set and points CODEX_HOME
at the operator's configured value or the default ~/.codex. For OpenCode, it
forwards the XDG config, data, state and cache roots, using the operator's
values or the standard user-home defaults. These app-specific roots let the
CLIs reuse their own login/configuration without redirecting generic HOME or
PATH for every child process. Relative state-root overrides are refused
because they would resolve against the workspace rather than the operator's
home.

The external CLI still runs under its own vendor permissions and PAA's
declared evidence cap; forwarding its app-state path is not a claim that PAA
mediates the CLI's native tools. Do not use a process-isolated vendor harness
for untrusted packages.

## Related documents

- [`architecture/overview.md`](../architecture/overview.md) — entry points.
- [`backend/overview.md`](../backend/overview.md) — CLI command table.
- [`modules/coder.md`](coder.md) — `paa agent`.
- [`interfaces/mcp-server.md`](../interfaces/mcp-server.md) — `paa mcp serve` spawn config and tools.
- [`operations/deployment-and-runtime.md`](../operations/deployment-and-runtime.md) — `paa serve`.


## External thread harness setup

The shipped vendor CLI bindings (Claude Code, Codex and OpenCode) execute
binaries installed on the host. They cannot run inside the default Docker
sandbox because the container intentionally does not mount the host's program
installation. For these bindings, select the process backend explicitly:

```bash
PAA_SANDBOX__BACKEND=subprocess paa thread run <thread-id> --record
```

This is an explicit containment trade-off: the segment still runs with its
workspace jail and resource limits, but process isolation does not provide the
filesystem or network boundary of Docker. Do not use it for untrusted harnesses.

Vendor facts are version-pinned and checked before a segment starts. The Codex
binding is currently verified against **0.179.0** (`==0.179.0`); install a
matching version before running it. On a mismatch the CLI reports both the
required range and the installed version — the first `X.Y.Z` triple the
version gate itself parsed from the probe output, wherever in the banner
the vendor put it (`codex-cli 0.180.0` quotes 0.180.0). The quoted token
is digits and dots only, by construction of the match, so no markup from
the probe output can ride into the message; the raw output rides in the
error's details. No version-range override is currently supported, because
changing the pin without re-verifying vendor flags and environment facts
would overstate the binding's guarantees.

### External thread task-completion and Codex approval

A successful thread segment currently proves that the **harness process** exited
cleanly. It does not prove that the task's requested files or other deliverables
were produced. The human summary therefore labels the process result as
`harness_exit` and says `task_completion=unverified`; the JSON result adds the
same explicit `task_completion` status and explanation. Inspect the workspace
and segment evidence before treating the requested work as complete.

For Codex segments, `paa thread run --approve-for-me` (or the same option on
`paa thread swap`) is Codex-only and currently **fails closed** with
`HARNESS_FACTS_UNVERIFIED` until the `--approve-for-me` flag is re-probed
against an installed `codex-cli 0.179.0` (`codex exec --help`). Neither the
2026-12-23 environment nor the 2026-12-28 environment had a `codex` binary on
PATH, so `_codex_argv` rejects `approve_for_me=True` instead of emitting an
unverified flag under a `verified=True` row. It does not enable PAA mediation
of Codex's native tools and does not raise the binding's T1 evidence cap.
Without it, PAA passes the explicit `-s workspace-write` sandbox argument that
the 2026-12-18 probe verified. The opt-in itself remains recorded on the
evidence chain when enabled in test stubs or future verified runs: the
segment's `THREAD_SEGMENT_STARTED` row carries an additive `approve_for_me`
key and the thread record's segment is stamped with it.

### Task counts and audit history

The ledger retains non-terminal chat, coder, pipeline, thread and extension
histories for inspection. These audit-only lineages are not runnable tasks:
`paa doctor`, `/health`, the dashboard task table and the stall watchdog
exclude them from task counts. A lineage that mixes task lifecycle events
with audit events remains a task. Unknown, empty or unreadable histories are
kept visible rather than silently hidden.
