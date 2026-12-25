# PAA user guide — from install to evidence

This is the beginner path: one file, copy-paste commands, no assumed knowledge of the
codebase. It covers what PAA is, how to install and start it, the commands that
matter, the two different things called "mode", memory, how to inspect work, the
safety rails you are standing behind, the evidence tooling, and a troubleshooting
table. Deeper material is linked out, never duplicated — the linked pages are the
source of truth.

Everything here was verified against the running code before it was written. Where a
behaviour is deliberately rough or absent, this guide says so instead of skipping it.
Commands are marked `# Linux` or `# Windows (PowerShell)` where they differ.

---

## 1. What PAA is

PAA (Personal Autonomous Cognitive Operating System Runtime) is a **local-first,
event-sourced substrate for running autonomous agents on your own hardware**. One
sentence version: *a model proposes work, deterministic policy decides what may
happen, and everything that does happen is recorded in a tamper-evident ledger.*

Three ideas carry the whole design:

1. **The ledger is the only source of truth.** Every task, tool call, decision, gate
   answer, and memory write is an append-only, hash-chained event. Queues, caches,
   vector indexes, and derived files are rebuilt by replaying that ledger — so a
   crash loses nothing that was ever committed.
2. **Authority travels with the work.** A task carries a *mandate*: who or what asked
   for it, and under which policy. Proactive work is staged: record first, act only
   under a written rule.
3. **Models propose; deterministic gates decide.** Risk gating, sandbox containment,
   and patch validation never consult a model. A model's output is one input; the
   gate's answer is recorded as an event either way.

What PAA is **not** (yet, or by design): not a hosted service (the API binds to
loopback only), not multi-user (one operator identity), not multimodal (no vision or
voice), and it has never been proven end-to-end by a frontier model on a real
project — the roadmap says so plainly. Treat the README's build-status table as the
honest scoreboard.

- For the design reasoning: [VISION.md](VISION.md) and [ROADMAP.md](ROADMAP.md).
- For the architecture tour: [architecture/overview.md](architecture/overview.md).

> **Try this**
>
> ```bash
> # Linux — after installing (next section)
> paa version
> ```

---

## 2. Install and first run

Prerequisites: **Python 3.12**, [uv](https://docs.astral.sh/uv/) (or any venv tool),
and git. No Docker, no API keys, and no service containers are needed for a first
run — the default providers work offline.

Install, from the repository root:

```bash
# Linux
uv venv --python 3.12
uv pip install -e ".[dev]"
```

```powershell
# Windows (PowerShell)
uv venv --python 3.12
uv pip install -e ".[dev]"
.\.venv\Scripts\Activate.ps1
```

**Install the `dev` extra, not bare `.`.** The plain editable install skips the
optional dependencies (the API edge, the S3/attest extras, the chat TUI), which means
whole test suites are skipped and commands like `paa chat` degrade. `.[dev]` resolves
all of them itself — it is the shape the project's own gates run.

If `paa` is not on your `PATH`, call the console script through the venv directly:

```bash
# Linux
.venv/bin/paa version
```

```powershell
# Windows (PowerShell)
.\.venv\Scripts\paa.exe version
```

Then run the first command that matters:

```bash
# Linux
paa doctor
```

`paa doctor` prints a table — version, home, permission mode, policy profile, and
which storage and sandbox backends are *actually live* on this machine. Its contract
is that it **never overstates**: if a backend is absent or degraded, the table says
so instead of pretending. Read every row before you build on it.

Two conventions to know before you configure anything:

- **`PAA_HOME`** (default `~/.paa`) is where the ledger database, blobs, and themes
  live. It is deliberately outside the repository so the runtime never writes into
  your checkout. The chat TUI's unsent-input draft also lives here
  (`ui/chat-draft.json`): it is written atomically and owner-only (`0o600`), but it
  is **plaintext** — prompt text can carry secrets, so treat `PAA_HOME` itself as
  sensitive. Sending or discarding the input overwrites the draft in place; the
  file is not removed.
- **`.env` is read from the current working directory.** Run `paa` from the directory
  that holds your `.env`, or set `PAA_*` variables in the shell instead. Every
  setting and its default is listed in
  [operations/configuration-and-environment.md](operations/configuration-and-environment.md).

> **Try this**
>
> ```bash
> # Linux — a first green loop with no keys
> paa doctor
> paa --help
> ```

---

## 3. The five commands that matter

Everything else in the CLI is decoration compared to these five.

### `paa submit "goal"` — hand PAA a task

Submits one task and, by default, runs it to a terminal state. With `--no-run` it
only queues the task and prints its id, so you can inspect or gate it first. The id
printed here is what every other command takes. A queued task can also be driven
straight to completion later with `paa run <id>`.

The goal text matters: it becomes the task's recorded mandate basis. Write what you
want, not how — the planner and policy decide the how, and their decisions are
ledger events you can audit afterwards.

### `paa agent "prompt"` — the tool-using coder loop

One turn of a coding agent with real tools: read/write/edit files, glob, grep, bash,
and git — all through the sandbox and all journalled to the ledger *before* each call
executes. Without `--workspace` only the ledger/memory tools are offered (nothing can
touch a working tree). Useful first steps that need no keys:

- `paa agent --list-tools` — print the tool catalogue and exit (free, offline).
- `paa agent "what does the ledger module do?" --mode plan --workspace .` — read-only
  exploration.
- `--max-steps 25` (the default) bounds the run. Token counts are not recorded
  today, so the step cap is the real budget.

### `paa ledger <id>` — walk the event chain

The "explain why it did that" view: every event for the task in order, ending with a
`chain integrity: ok` (or a loud failure) line. If you only learn one debugging
habit, make it *read the ledger*, not the logs.

### `paa recover` — the post-crash sweep

Scans for work interrupted by a crash, resolves partial states, and reports what it
did. Safe to run at any time; the daemon also runs it at boot. A `kill -9` mid-task
followed by `paa recover` and `paa ledger <id>` showing an unbroken, resumable chain
is the core recovery guarantee.

Recovery is conservative by design: it prefers to leave a task honestly parked (and
tell you so) over guessing what a half-finished step "would have" done. When it
cannot resume safely it says so and stops — that refusal is itself a ledger event.

### `paa gate <id> --approve` — answer a human gate

Clears or rejects a task parked at a policy gate. **The default is REJECT**: `--approve`
and `--reject` are one flag pair and it defaults to reject, so typing `paa gate <id>`
alone refuses the task. Always pass `--approve` explicitly when you mean to approve.
Read the parked task first with `paa status <id>` — it shows the awaiting state and
the policy rows that caused the gate. Gate answers are ledger events; nothing is
silent.

The full command catalogue (and the flags for each) is in
[modules/cli.md](modules/cli.md).

> **Try this**
>
> ```bash
> # Linux — submit, inspect, gate, recover
> paa submit "Summarise the ledger module's responsibilities" --no-run
> paa status <id>
> paa gate <id> --approve
> paa ledger <id>
> paa recover
> ```

---

## 4. Modes and policies

There are **two different things called "mode"**, and confusing them is the classic
first-day footgun.

**1. The runtime policy mode** — the standing posture of the whole process:
`ask | auto | supervised | lockdown | safe | high_risk | read_only`.

> ⚠️ **`paa mode <x>` does not persist anything.** The command validates the name
> and *prints the env setting you need* — it changes nothing by itself. To actually
> run in a mode, set it in the environment or `.env`, restart, and verify with
> `paa doctor`:

```bash
# Linux
export PAA_POLICY__MODE=supervised
paa doctor
```

```powershell
# Windows (PowerShell)
$env:PAA_POLICY__MODE = "supervised"
paa doctor
```

```ini
# .env file form (no shell syntax)
PAA_POLICY__MODE=supervised
```

**2. The coder session mode** — per-run, passed on the command line:
`paa agent --mode ask | plan | accept_edits | bypass`.

- `ask` — prompt for anything not explicitly allowed (the safe default).
- `plan` — read-only; every mutating tool is refused.
- `accept_edits` — auto-allow workspace file edits; still ask for the risky rest.
- `bypass` — skip *prompts*, not safety rules; a `--deny` rule still wins.

The two taxonomies are genuinely different enums in different modules — the policy
mode gates tasks and orchestrator work; the session mode gates the coder's tools.
`paa doctor` shows the effective policy mode and the policy profile it implies (the
profile system is described in
[operations/deployment-and-runtime.md](operations/deployment-and-runtime.md)).

A practical rule of thumb: if you are configuring the *runtime* (env, `.env`, the
API, the daemon), think in policy modes; if you are starting a *single `paa agent`
run*, think in session modes. The first survives restarts; the second dies with the
command.

Two budget facts worth knowing:

- `--allow` / `--deny` pre-allow or refuse tools; deny wins over everything,
  including `--mode bypass`.
- **Tokens are not accounted yet** — the model adapter discards usage numbers, so
  nothing can report "what did this run cost". Bound the loop with `--max-steps`
  instead. This is a known, stated gap, not a hidden one.

> **Try this**
>
> ```bash
> # Linux — read-only exploration, then one bounded ask-mode turn
> paa agent "list the sandbox backends" --mode plan --workspace .
> paa agent "fix the typo in README.md" --mode ask --workspace . --max-steps 10
> ```

---

## 5. Memory

PAA's memory is a pipeline: raw *signals* land in the cold lake, a creator batch
turns them into *facts*, recall reads the served facts, and a world-model view
summarises what the runtime believes it knows. The `paa memory` subcommands let you
drive every stage by hand (the daemon does the same work on a schedule):

- `paa memory signals` — list cold-lake signals and their processing status.
  The default table is bounded to fit an 80-column terminal; `--wide` trades
  width for detail (full ids, ISO timestamps, `processed_at` — expect it to
  exceed a narrow terminal), and `--json` prints machine-readable records
  instead of a table.
- `paa memory drain` — run one creator batch over unprocessed signals. `--limit`
  defaults to **25** signals per batch.
- `paa memory facts` — the facts currently served for recall.
- `paa memory search "query"` — recall against the fact store.
- `paa memory world-model` — the derived summary view.

The signals list accepts a `--status` filter, and it is **repeatable** —
`paa memory signals --status unprocessed --status quarantined` shows both.
The legal values are the schema's five: `unprocessed`, `processing`,
`processed`, `malformed`, `quarantined` — anything else matches zero rows.
The memory architecture (domains, decay, curation, the embedding backlog) is
documented in [modules/memory.md](modules/memory.md); the operator runbook
for curation lives in
[operations/deployment-and-runtime.md](operations/deployment-and-runtime.md).

Without a model provider configured, the mechanical parts (signals, drain, storage)
still work — what you lose is model-judged extraction quality, not the pipeline
itself.

> **Try this**
>
> ```bash
> # Linux — full memory loop by hand
> paa memory signals --status unprocessed
> paa memory drain --limit 25
> paa memory facts
> paa memory search "sandbox"
> paa memory world-model
> ```

---

## 6. Inspecting work

- **`paa status <id>`** — the current replayed state of one task: where it is parked,
  what policy rows apply, what it is waiting on. This is the first command to run
  before answering a gate.
- **`paa ledger <id>`** — the full event chain with the integrity line.
- **`paa memory signals --status …`** — repeatable, per section 5.
- **`paa memory drain --limit N`** — batch size is yours; the default is 25.
- **`curl http://127.0.0.1:8787/health`** — the API edge's health route. Start the
  edge with `paa serve`; it binds to loopback by design (`PAA_API_HOST` /
  `PAA_API_PORT` override the defaults, and the escape hatch is documented in the
  configuration page). The three-row API quick map:

| Call | What it does |
|---|---|
| `GET /health` | Liveness of the ingestion edge |
| `POST /tasks` | Submit a task (the same door `paa submit` uses) |
| `GET /tasks/{id}` | One task's current state |

  The full API surface is [interfaces/api-reference.md](interfaces/api-reference.md).
- **The TUI** — `paa tui` opens the operator dashboard (task lineages, journal view,
  themes). Quit with `q`, `:q`, or `:quit`. Every panel is described in
  [modules/console.md](modules/console.md).

> **Try this**
>
> ```bash
> # Linux — two terminals
> paa serve                      # terminal 1: API + daemon
> curl http://127.0.0.1:8787/health   # terminal 2
> paa tui                        # then q to quit
> ```

---

## 7. Safety rails

These are the guarantees you are standing on when you let an agent work. Each one is
deterministic — none consults a model.

**The ledger chain.** Every event is hash-chained to its predecessor; `paa ledger`
verifies the chain and prints `chain integrity: ok` or names the break. A tampered
history is not a silent corruption, it is a loud refusal.

**Recorded-before-executed.** The coder's tool calls are journalled as ledger events
*before* the call runs, so a kill mid-turn leaves an exact record of what had already
happened — the basis for recovery without repeating a side effect.

**Secrets hygiene.** Secrets pass through the skills secrets broker and are handled
as sealed values that never land in the ledger, the logs, or the model context as
plain text. The broker is an allowlist, not a vault: a skill sees only the env names
it was granted. Still, treat canary discipline as the real test — if you put a
canary value into a task, `paa ledger` and the logs must never show it.

**Sandbox levels.** Containment is graded and *honest about its ceiling*:

| Level | What it stops | What it does not |
|---|---|---|
| `NONE` | Nothing executes (planning/dry-run) | — |
| `PROCESS` | Runaway CPU/memory, stray writes outside the workspace | Any read the host user can read; sockets; there is no syscall boundary |
| `NAMESPACE` | Everything above, plus filesystem visibility outside the mounted workspace and (configured) network | Kernel-level exploits — the host kernel is still reachable |
| `VM` | Syscall interception (gVisor-class) — the only level that survives hostile code | Not available on most personal hardware |

`paa doctor` names the level your backend actually delivers; the runtime records the
*effective* level beside the requested one instead of quietly pretending. The
Windows subprocess backend is the weakest — gate hostile code on WSL2 or Docker.
Details: [modules/sandbox.md](modules/sandbox.md).

**Protected paths.** The shell tool protects `PAA_HOME` and the repository itself
from the agent's shell: reads that reference protected locations are refused, writes
cannot touch them while the call runs, and a post-call drift check fails the call if
the protected set changed. The enforcement flag is on (`PROTECTED_PATHS_ENFORCED`),
and every refusal names a greppable reason (`PROTECTED_PATH_REFERENCE`,
`PROTECTED_PATH_UNENFORCEABLE`, `PROTECTED_PATH_DRIFT`). The guarantee is scoped to
the subprocess backend: on POSIX the read-only window blocks file writes and
directory membership; on Windows the window blocks file writes (read-only
attribute) while directory-level changes are caught by the post-call drift
check — container backends are not covered by that claim.

**Gates default to reject.** Policy parks a task at a gate; you answer it. The
default answer is refusal (section 3), so an unattended `paa gate` cannot approve
anything.

> **Try this**
>
> ```bash
> # Linux — see the honest containment picture for your host
> paa doctor
> ```

---

## 8. Evidence

PAA's evidence layer answers a reviewer's question — *what exactly happened, and can
I check that without trusting you?* Four doors:

- **`paa observe -- <command>`** — run any CLI command under observation and leave a
  T1 evidence bundle: what ran, what it touched, what the ledger recorded. The
  bundle format is [interfaces/observe-bundle.md](interfaces/observe-bundle.md).
- **`paa record run -- <command>`** — the flight recorder: the command's harness
  run behind the evidence boundary, tool calls mediated through the policy proxy,
  a hash-chained event journal. `paa record verify <run-dir>` verifies that record's
  own chain (schema, sequence, every link); `paa record proxy` is the MCP policy
  proxy door. Format: [interfaces/record-format.md](interfaces/record-format.md).
- **`paa attest build`** — produce the attested change bundle: mandate, diff,
  commands run, test results, approvals, hash chain, Ed25519 signature.
- **`paa verify <bundle>`** — verify a bundle **offline**, without PAA's database
  and without trusting the producer. A bundle altered by one byte fails.

The bundle spec is
[interfaces/attested-bundle-spec.md](interfaces/attested-bundle-spec.md). One honest
boundary: these chains are proven in drills and CI; the attestation layer has not
yet attested a real frontier-model coding session end to end (the roadmap's G1 gate).

> **Try this**
>
> ```bash
> # Linux — observe a command, then verify the flight record
> paa observe -- paa memory signals
> paa record run -- paa memory drain --limit 5
> paa record verify <run-dir>
> ```

---

## 9. Troubleshooting

Symptom → cause → fix → how to verify the fix.

| Symptom | Cause | Fix | Verify |
|---|---|---|---|
| `paa: command not found` | venv not activated | Activate it, or call `.venv/bin/paa` (Windows: `.\.venv\Scripts\paa.exe`) directly | `paa version` prints |
| `pytest tests/api` skips everything | installed bare `.` — optional extras missing | Reinstall with `uv pip install -e ".[dev]"` | `pytest tests/api -q` collects tests |
| `paa doctor` refuses with a validation error | a `PAA_*` setting is malformed | Fix the named setting in `.env`/shell; the error names the field | `paa doctor` renders the table |
| `paa submit` finishes but nothing ran | you passed `--no-run` (queued only) | `paa run <id>` or `paa status <id>` then decide | `paa status <id>` shows a terminal state |
| A task sits "awaiting" forever | parked at a policy gate | `paa status <id>` to read the policy rows, then `paa gate <id> --approve` (never bare `paa gate`) | `paa ledger <id>` shows the gate decision event |
| The gate did the opposite of what you meant | the `--approve/--reject` flag **defaults to reject** | Re-run with the explicit flag you meant; the old answer is already a ledger event | `paa ledger <id>` |
| `paa mode auto` "didn't work" | `paa mode` only prints the setting — it persists nothing | Set `PAA_POLICY__MODE=auto` in shell/`.env`, restart | `paa doctor` shows the new mode |
| `paa agent --mode auto` errors "unknown mode" | the **coder** modes are `ask/plan/accept_edits/bypass` — different taxonomy from the policy mode | Use a coder mode; set the policy mode via `PAA_POLICY__MODE` instead | `paa agent --help` |
| `.env` settings ignored | `.env` is read from the current working directory | Run `paa` from the directory holding `.env`, or export the variables | `paa doctor` rows change |
| Changed `PAA_HOME` (or other settings) but behaviour looks stale | settings are cached per process; a long-lived process keeps its snapshot | Restart the process after changing settings | `paa doctor` shows the new home |
| Sandbox reports Docker/WSL unavailable | backend daemon absent or socket permissions | Check the `sandbox` row in `paa doctor`; for the Docker socket group, `echo "DOCKER_GID=$(stat -c %g /var/run/docker.sock)" >> .env` | `paa doctor` names the live backend |
| A tool call fails mentioning `python` not found in sandbox | the sandbox PATH is deliberately minimal; `python3` is the reliable name (bare `python` is not guaranteed by modern Linux) | Use `python3` (or `sys.executable` in scripts) in sandbox steps | The step runs |
| `curl http://127.0.0.1:8787/health` refuses | the API edge is not running | Start it: `paa serve` (loopback only) | `/health` returns |
| `paa status <id>` says no such task | wrong or truncated id | Copy the id from the original `paa submit` output or `paa status` list | the id resolves |
| The TUI seems stuck | you are looking for an exit button | Type `q`, `:q`, or `:quit` | prompt returns |
| Nothing costed anywhere ("what did this run cost?") | token usage is discarded by the model adapter today — a stated gap, not a bug | Budget with `--max-steps`; watch the roadmap's cost work | — |

### Where to go next

- The command catalogue: [modules/cli.md](modules/cli.md)
- The coder loop in depth: [coder-agent.md](coder-agent.md)
- Worked workflows (submit-and-run, the human gate, crash recovery):
  [flows/workflow-01-submit-and-run.md](flows/workflow-01-submit-and-run.md),
  [flows/workflow-02-human-gate.md](flows/workflow-02-human-gate.md),
  [flows/workflow-03-crash-recovery.md](flows/workflow-03-crash-recovery.md)
- Configuration and every `PAA_*` setting:
  [operations/configuration-and-environment.md](operations/configuration-and-environment.md)
- Docker deployment: [deployment/docker.md](deployment/docker.md)
- What PAA deliberately does not do yet: [ROADMAP.md](ROADMAP.md) and the
  documentation index [README.md](README.md)
