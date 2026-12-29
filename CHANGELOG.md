# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/). Add user-visible changes under
"Unreleased".

## Unreleased

### Added

- `paa thread run` declares a post-run completion contract — repeatable `--expect-file`,
  `--expect-contains`, `--check-cmd` and `--require-git-diff`, checked against the workspace after
  the segment. The verdict (`verified` / `failed` / `unknown`) is journalled on
  `THREAD_SEGMENT_ENDED`, persisted on the segment (`paa thread show`) and a failed or unknown
  contract exits `1` even when the harness exited `0` (#381, PR #568).
- Chat task-tools door (#306), opt-in with `PAA_CHAT__TASK_TOOLS_ENABLED=true`: a chat turn can
  submit a task parked for human approval (`pending_approval` on `POST /tasks`, refused together with
  `run=true`), read a task's status, swap a thread's harness and record a steering message for its
  planner or executor, all through the bearer-authenticated API. New routes `POST /threads/{id}/swap`
  and `POST /tasks/{id}/message` sit behind the same token as the gate route. `PAA_CHAT__API_BASE_URL`
  must be an absolute `http(s)` URL and, with the door enabled, loopback unless
  `PAA_ALLOW_NON_LOOPBACK=1` is set — the API bearer travels to it.

- The daemon's ambient loop reads the configured trigger rules when no matcher is injected: `Daemon(rt)`
  in the CLI injected nothing, so the default was an empty matcher and every trigger was refused as
  `refused_no_matching_rule` even with `PAA_AMBIENT__RULES` set. The default is now built from the settings
  rows; an empty `rules` keeps the nothing-runs-until-configured posture (cross-PR fix for #431 + #425).
- Ambient trigger rules are configurable (ADR-0061 §6): `PAA_AMBIENT__RULES` takes a JSON list of
  rule rows (`rule_id`, `channel`, `mandate_template_ref`, optional `sender` — `null` matches
  every allowlisted sender — and `requires_approval`), and `paa.ambient.intake.build_rule_matcher`
  builds the matcher from them. Empty by default, so an enabled module with an allowlisted sender
  still refuses every trigger with `refused_no_matching_rule` until a rule is declared. A row with a
  duplicate or blank `rule_id`, an unknown channel, or an empty, whitespace-only or padded
  identity fails at config load (#431).
- The daemon runs an ambient intake loop (ADR-0061) — one of its seven supervised loops, with the
  watchdog (#433) — but only while
  `PAA_AMBIENT__ENABLED=true` — off (the default) it returns without polling an adapter, writing a
  ledger row or touching the network. Every polled trigger is journalled (`TRIGGER_RECEIVED`, then
  `ELIGIBILITY_DECIDED` on the same deterministic lineage, so a redelivered trigger id dedupes)
  before anything is sent; a needs-approval decision is pushed through the Telegram adapter under
  the quiet-hours and push gates, and the digest is folded at `PAA_AMBIENT__DIGEST_TIMES` and sent
  to the operator chat, its window advancing only on a confirmed delivery (#425).

### Security

- The RPC pipeline host compares the run nonce with `secrets.compare_digest` over the
  encoded bytes instead of `!=` (the contract module's own standard), and a non-string
  token still refuses as the named capability error. The forged-token journaling
  question #297 raised is decided and documented at the check: no `DENIED` row — the
  journal's frozen vocabulary stays PROPOSED/COMPLETED/FAILED — and the call budget is
  the flood defence, so the legacy path now increments `max_calls` *before* the token
  check, the same order the reshaped path documents for its bearer (#297).

- Attestation evidence verification (`paa attest`) now chain-checks a `paa-record/1` flight record in full before redacting it, refuses hostile record lines (an unhashable `kind`, lone surrogates) by name instead of raising, and refuses an extra-evidence file that declares an embedded observe blob under a second kind (#298, PR #478).
- Third-party skills (every provider but `native`) now need a sandbox with real containment
  (`NAMESPACE` or better) before any of their code runs: at the install-time smoke test
  (`PackageInstaller`), at `UnifiedSkillAdapter.dispatch`, and at the chat `dispatch_skill` door,
  which journals the denial as `TOOL_CALL_DENIED`. On a `PROCESS`/`NONE` sandbox each door refuses
  fail-closed with `REAL_CONTAINMENT_REQUIRED` — `backend="auto"` degrading to the process backend is
  never inherited silently. The weaker mode is an explicit operator opt-in — `paa skills install
  --allow-weak-isolation`, `paa pipeline install --allow-weak-isolation`, or
  `allow_weak_isolation=True` on the Python doors — taken with a structured
  `*.weak_isolation_opt_in` warning. The Loop Console's install door and the unattended doors
  (`paa serve`, `paa acp`, `paa mcp`) carry no opt-in and refuse (#313).
- `build_child_env` — the one place every sandbox backend builds a child's environment — now
  refuses a `SandboxSpec.env` key it does not own instead of letting it overwrite the sandbox's
  value: a `RESERVED_CHILD_ENV` name in any case (`PATH`, `HOME`, the temp and loader variables,
  `PYTHONPATH`/`PYTHONHOME`/`PYTHONSTARTUP`, and now `PYTHONUSERBASE`, which relocates the user
  site directory for a non-venv child interpreter), and any name that is not a portable
  identifier — blank, padded, or carrying `=` (`{"PATH=": v}` is `PATH=v` to the Docker `--env`
  channel, which splits at the first `=` and keeps the last duplicate). The refusal is a
  `SandboxError` naming the keys, never their values. `paa observe --env` and `paa record run
  --env` decide with the same predicate and refuse such a key at the door as a usage error (#338).

- The gVisor runtime for sandbox workers (`runsc`) no longer sets `--host-uds=all`. If you copied
  `deploy/docker/daemon.json`, remove that argument from `/etc/docker/daemon.json` and restart
  Docker. A `paa` daemon run under gVisor should use the new `runsc-uds` runtime (#84).

- `paa tui`: command errors are shown in the error colour without literal `[red]` tags, and a failed
  `drive` now shows its error (#118).
- The plan-code AST pre-scan denies every `os` process-spawning attribute (`posix_spawn`,
  `posix_spawnp`, `startfile`, the `lpe`/`vpe` `exec`/`spawn` variants, `spawnv_passfds`), the
  C-level `_posixsubprocess.fork_exec`, and the `from os import <spawner> as alias` spelling
  of each; a test enumerates the interpreter's own `os` surface so a new variant cannot
  ship unlisted (#339).

### Added

- Thread records carry an optional `parent_task_correlation_id`, and a delegated external subagent
  opens (or reuses, one per task lineage and harness) a thread linked under its parent task: the
  link is journaled as `THREAD_LINKED_TO_TASK` on both the thread's and the task's lineage, and the
  child's `SUBAGENT_CHILD_STARTED` and terminal rows carry its `thread_id` when one was linked
  (#300).
- A prior-state capture for the coder's file tools (`capture_prior` / `capture_prior_for_delete`) no
  longer trusts its `os.lstat` size check alone: the target is opened `O_NOFOLLOW | O_NONBLOCK` and
  `fstat`ed on the descriptor, and the read stops at `cap + 1` bytes, so a file that grows or is
  swapped for a symlink, FIFO, socket or directory between the `lstat` and the read is refused
  instead of read unbounded, followed, or blocked on (#348).

- The MCP proxy configs the recorder generates (`mcp-servers.json` / `opencode-mcp.json`, behind
  `paa thread run --record` and the evals launchers) name the running process's own `paa` import
  root on the proxy's command line, ahead of the current directory. The vendor spawns the proxy
  with the workspace as its cwd, and under `python -c` the cwd is first on `sys.path`, so a `paa/`
  package planted in an untrusted workspace could previously become the policy proxy (#415).

- The compose stack's postgres healthcheck no longer splices `POSTGRES_USER` and `POSTGRES_DB`
  from `.env` into the healthcheck's shell at config time: it expands the container's own values,
  double-quoted, so a value holding shell metacharacters reaches `pg_isready` as a literal
  argument (#368).

### Changed

- `paa tui`, `paa chat` and `paa chat --plain`: the three interactive surfaces read one command
  table (`paa.tui.commands`), so a verb has one name and one help text everywhere and both help
  screens are generated from it. The dashboard accepts a leading `/` on its verbs (`/new`,
  `/ledger`, `/doctor`, `/help`, `/quit`, …), and the chat and plain surfaces accept the quit
  spellings `q`, `:q`, `:quit`, `exit` and `quit!` and the help spellings `?` and `h` as slash
  commands (#320).
- The composition manager runs its independent delegations concurrently instead of one after
  another: `builtin.manager` launches every delegation as its own task, in the operator's order,
  under `MAX_DELEGATION_CONCURRENCY` (4) in-flight slots, so a fan-out of slow workers no longer
  serialises into the sum of their latencies. Each child's halved budget, seq and journal rows are
  exactly the sequential loop's (the composer's guards and halving run synchronously before its
  first `await`), a refused delegation drains its in-flight siblings to their journalled outcomes
  and then propagates its control error to the root, and the aggregate reports children in
  delegation order whatever order they finish in (#405).
- The daemon's dispatch loop runs a claimed batch's tasks concurrently instead of one after
  another: a batch of `claim_batch=4` independent lineages no longer serialises into 4x the
  latency of the slowest sandbox step. Each message still settles on its own — `ack` after its
  run, `nack` with the growing backoff on failure — and the model router's
  `max_concurrent_streams` semaphore still bounds concurrent model calls across the lineages
  (#406).
- Docs deduplication: `docs/plans and audits/` is renamed to `docs/plans-and-audits/` (no spaces);
  the stale `MCP_AND_PLUGINS.md` snapshot in it is replaced by a redirect note to the maintained
  `docs/MCP_AND_PLUGINS.md`; `docs/plans/archive/w6-w7-w9-legacy-copy.md` is deleted in favour of
  `docs/plans/archive/w6-w7-w9.md`; the frozen `audit/consolidated.csv` snapshot is deleted in
  favour of the live `docs/Audit/remediation/findings-ledger.csv` (#99).
- The redirect note left at `docs/plans-and-audits/MCP_AND_PLUGINS.md` by the #99 dedup is trimmed
  to a short pointer to the canonical `docs/MCP_AND_PLUGINS.md` (#289).
- `paa acp client` prints the agent's ACP session id after every turn (`session id: ...`), and
  `--session-id <id>` resumes that agent session (`session/load`) instead of creating a new one; an
  id the agent does not know fails the run instead of silently starting fresh. The `builtin.acp-client`
  pipeline gets the same handle as a `session_id` param, and every exchange's id rides its
  `acp.exchange` journal row and result (#416).
- `paa thread run --record` hands the segment's run dir to the harness as an MCP config pointing
  at `paa record proxy`: claude-code receives it through `--mcp-config` and opencode through
  `OPENCODE_CONFIG`. Codex has no verified MCP config flag, so its recorded segments stay
  observed. The config builders live in `paa.recorder.core`, shared with the evals launchers (#415).
- `paa acp serve` declares its v1 contract as chat-only: `--help` says so, and the `initialize`
  reply carries `agentCapabilities._meta = {"mode": "chat-only", "workspaceTools": false}`. The
  session cwd jails `fs/read_text_file` reads, but prompt turns wire no coder file-write, shell or
  git tools (#419).

### Fixed

- `paa thread run` (and `paa thread swap`): the spawned claude/codex/opencode child is told
  to "Read TASK.md in the current directory", but nothing wrote the file — the child ran with
  no work order and exited 0 having done nothing. The engine now materializes the workspace's
  `TASK.md` from the thread's title (a `# Task:` heading, the shape the vendor CLIs are told to
  read) before the segment spawns. The write is write-if-absent — an operator-authored
  `TASK.md`, or one a previous stint wrote, is never overwritten — atomic (temp file then
  rename), and journaled nowhere of its own: the `THREAD_SEGMENT_STARTED` row's start manifest
  commits to the bytes. A `TASK.md` that is a symbolic link (dangling or live) is refused
  rather than written through, and a workspace that cannot hold the file refuses the segment
  before any `THREAD_SEGMENT_STARTED` row instead of spawning a child pointed at a file that
  cannot exist (#414).
- In chat, Esc on a tool confirmation now declines the request and closes the dialog
  without cancelling the turn (#316).
- Cancelling a run while it awaits an in-process (internal) subagent now stops the run: the
  internal adapter re-raises `asyncio.CancelledError` instead of returning a `CANCELLED` result, so
  the cancellation reaches `ChiefOrchestrator.run()`'s caller, no later parent step or sibling runs,
  and the delegation's reservations are released — the propagation the external adapters already
  had (#321).
- `paa mcp serve`: an unauthenticated request no longer appends a `POLICY_BLOCKED` ledger row
  per attempt. The first refusal of each `(method, reason)` pair on a connection is journaled,
  repeats are counted in-process and logged (on the first repeat, then every 100th), and at most
  16 distinct pairs are journaled per connection, so a token-probing loop cannot flood the ledger
  (#346).
- `paa acp serve`: a long-lived connection no longer grows its session table without bound. At
  most 64 sessions live on one connection; when the connection is full, `session/new` ends the
  least recently used idle session (`stopped_reason="acp-evicted"`) to make room, and answers
  `-32002` (`session limit reached`) while every session has a turn in flight rather than
  disrupting a turn (#347).
- `@paa/pipeline-client` (the TypeScript SDK): a pipeline child that exits while `initialize()`,
  `run()` or another request is in flight now fails those requests with a `ConnectionError`
  instead of leaving them pending forever, a ctx reply written to the dead child's stdin no longer
  crashes the host on EPIPE, and a child that cannot be spawned is reported the same way instead
  of killing the host with an unhandled `error` event (#351).
- `paa_pipeline` (the Python pipeline child SDK): `serve()` no longer dies on a host frame that
  `json.loads` refuses with something other than a `JSONDecodeError` — an integer past CPython's
  int-string conversion limit (a plain `ValueError`) or nesting past the scanner's recursion guard
  (a `RecursionError`). Such a frame is dropped with a one-line note on stderr (its type, never
  its content) and the loop keeps serving, instead of cancelling the live run and failing every
  pending ctx call (#352).
- The MCP client (`skills/adapters/mcp.py`) and the ACP client (`paa acp client`) no longer end
  their read loop and fail every in-flight call over one hostile reply frame: an unhashable reply
  id (a JSON array or object), an integer past CPython's int-string conversion limit, or nesting
  past the scanner's recursion guard is logged and dropped, and the read loop keeps serving. A
  reply whose `id` is not an integer — including `true` or `1.0`, which hash to the same pending
  key as `1` — no longer resolves another call's pending future (#277).

- `paa memory facts <entity>` now distinguishes an unknown entity from an entity with no facts:
  an unresolvable name prints `unknown entity: <name>` and exits 1, while a resolved entity with
  zero facts still prints `no facts` and exits 0. Previously both cases printed `no facts` and
  exited 0, so a typo could not be told apart from an empty result without inspecting output.
  Scripts that relied on exit 0 for an unknown entity must handle the new exit 1 (#325).
- `scripts/routing_eval.py` exits `1` when any task of its 50-task routing corpus misses its
  expected outcome, and `0` only when all 50 match. The module docstring and the report it
  regenerates both promised that gate, but `main()` returned `None`, so the process exited `0` on
  a red corpus (#354).
- The six agent-ops scripts (`acp_live_smoke`, `harness_conformance_report`, `routing_corpus_eval`,
  `routing_eval`, `routing_corpus_gen`, `record_demo`) derive the repository root from their own
  location instead of a hardcoded developer checkout, so they run from any clone.
  `scripts/record_demo.py` writes its `paa-record-demo/` artifact under `<repo>/download/` — a
  git-ignored directory, since the artifact is regenerable — or under the parent directory
  `--out DIR` names (#355).
- `paa record run` looks a bare harness name up on your `PATH` when the sandbox cannot find it
  (process-isolation backend only), and a command missing from the sandbox `PATH` now says so
  instead of only "failed to start sandboxed session process" (#133).
- `paa memory facts` accepts a multi-word entity name unquoted (`paa memory facts Project
  Alpha` now lists its facts instead of exiting 2 with a usage error); a name starting with
  `-` needs `--` before it, and blank input prints "no facts" (#324).
- Two concurrent recovery sweeps over a PostgreSQL relational backend could both see "no live
  message" for a lineage and both re-queue it, so the task was driven twice. Migration v11 adds
  the partial unique index `uq_queue_live_correlation` on `queue_messages(stream, correlation_id)`
  for live (`ready`/`claimed`) rows, on both SQLite and PostgreSQL; the losing insert now fails
  with a unique violation, which `requeue_if_absent` reads as "already present". Note two visible
  consequences: a plain `enqueue` with a `correlation_id` that already has a live row on that
  stream now raises instead of admitting the duplicate (the attention-allocation notify therefore
  carries no lineage id), and on a database that already holds duplicate live rows the migration
  refuses to run at startup and names the offending `(stream, correlation_id)` pairs to resolve
  (#343).
- `paa doctor` no longer hangs at exit when the process reading its output goes away (a `| head`,
  a verification harness): teardown now reaches the relational substrate even when every log
  write fails, a failed WAL checkpoint no longer skips the write connection's close, and a
  connect or close report on a dead stream can no longer escape with the pool open — on the
  PostgreSQL substrate too, where a pool whose `open()` failed is now closed (#379).
- `paa record run`'s summary item 5 no longer reports "version unclaimed" for a command that
  asked its binary for the version (`--version`, `-V` or a `version` subcommand) and exited 0
  with a parseable `X.Y.Z` in its output: it now reports `observed version <X.Y.Z>` (only the
  parsed token reaches the report, never the raw banner), and says "version could not be
  determined" when the version query failed or printed nothing parseable (#326).
- `Runtime.close()` releases the sandbox backend: a backend exposing `aclose`/`close` (sync or
  async) is closed before the database, contained to a `runtime.close_error` warning so it can
  never block the rest of teardown (#349).
- The `TaskRouter` is consulted at task intake instead of being registered and never invoked:
  when a submit names no target agent and no modality and enough agents are registered for
  routing to be a real choice, the router classifies the request before the first event, and its
  modality and decomposition are journaled as `routing` on the `TASK_REQUESTED` record (caller
  metadata cannot forge one). A named target, an explicit modality, a router that declines or
  one that cannot answer all fall back to the deterministic keyword heuristic and journal no
  routing record, so a submit still always succeeds; a placeholder model answer (an echo or
  offline stand-in's minimal schema instance) is treated as degraded, never as a classification.
  The submit door opens its own usage window (`runtime.submit_usage`) so the intake consult's
  spend is priced at the lineage that burned it (#404).
- `paa pipeline run` refuses an explicit `--mode` or `--yes` on any pipeline other than
  `coder.tool-loop` (exit 1, naming the flags) before anything runs; the flags were silently
  ignored there (#353).
- `SkillRegistry.register` rewrites a same-version skill row when the contract's content changed
  (a marketplace re-stage of the same version, a re-published `0.1.0`) instead of leaving the old
  permissions, risk profile, invocation and checksum on the row while the staged files are the
  new bytes; a corrupt row is healed the same way. Unchanged content is still a no-op that keeps
  the learned `reliability_weight`, and that path now returns the stored contract (#340).
- The Docker sandbox backend no longer pins its first `healthcheck()` answer for the process
  lifetime: a refusal is cached for 10 s and a clean answer for 60 s (both stamped when the probe
  answers), so a daemon socket blip at boot no longer selects the process backend for a whole
  `auto` session nor makes every later `run()` raise "docker backend is not available" while
  Docker is fine (#341).
- The credential broker refuses two stored credentials that would release under the same
  environment variable: `env_key` maps `stripe.key` and `stripe_key` to one name, so a consumer
  asking for both used to get one entry whose value depended on iteration order. `put` and
  `Broker.release` now refuse such a pair with `CREDENTIAL_ENV_KEY_COLLISION` (naming the other
  credential and the shared key, never a value); a pair that reached disk by hand is refused at
  release (#342).
- `paa backup import` rebuilds the correlation heads by streaming the restored ledger in
  batches through a keyset cursor (`sequence_id > ? … LIMIT ?`) instead of loading every ledger row
  into memory at once, so a large restore no longer risks running out of memory at the head-rebuild
  step after the ledger had already been restored (#344). A non-positive `batch_size` is now
  refused before the journal, the lock, or any write exists.
- A step interrupted mid-attempt no longer restarts its attempt numbering when the task is
  resumed. The next attempt index per step is now folded from the ledger into
  `TaskProjection.step_attempts`, so the resumed attempt gets a fresh idempotency key instead of
  colliding with the pre-crash row and being silently suppressed — the loop that re-ran the same
  attempt on every sweep. A step whose retry budget was already spent fails explicitly on resume,
  and a replay snapshot written before this change is treated as a cache miss and the lineage is
  replayed from genesis (#323).
- In `paa tui` chat, a `/naming` switch no longer drops the workspace work and task doors: the
  rebuilt wiring now carries every field the switch does not change (the sandbox and the
  `allow_weak_isolation` opt-in included), as a `/model` switch already did, so a new field
  can no longer be lost on either switch (#427).
- An external child (an ACP or COMMAND harness) no longer starts from a bare goal string: its
  work order is composed from the delegation's goal, the lineage's hydrated context packet (the
  same `CONTEXT_HYDRATED` material the in-process planner receives, at most 8 elements) and a
  bounded recall over the memory hub (at most 5 facts, the same `FactRepository` rungs the coder's
  `recall_facts` tool walks), capped at 4000 characters. A lineage that never hydrated, a
  hand-wired host with no memory hub, or a hub or ledger outage degrade to the goal alone — the
  composition never raises and a cancellation during it leaves no child-start row behind (#408).
- `paa acp client` no longer handshakes on a fixed 10-second clock: `initialize` and `session/new`
  now take `min(30 s, --timeout)`, so an agent with a slow cold start can boot inside the budget
  the operator asked for; the `builtin.acp-client` pipeline derives the same clock from its
  `timeout_s`. A `--timeout` that is zero, negative or non-finite is refused with exit 2 before
  any sandbox, runtime or agent is built (#420).
- A task that declares no workspace runs its steps in a per-lineage scratch directory under the
  system temp dir. Those directories (and the correlation ids keyed them by) are no longer
  retained for the process lifetime: the directory is removed when a run ends its lineage in a
  terminal phase, and the worker caps what it retains at 128 with an LRU that never evicts a jail
  a step is still running in or a run still holds — so a long-lived daemon no longer accumulates
  one directory per task. A cancelled or parked run keeps its jail, because recovery re-queues
  the lineage and the resumed steps need the earlier steps' files; such a jail is bounded by the
  cap. `daemon.started` now carries a `cleanup` field stating who owns the lifecycle and that
  platform temp-dir cleanup is only the fallback for a directory leaked by a crash (#412).
- A plan step may declare `subtasks: [{agent, goal}, ...]` (at most 3) and `WorkerCell` now
  produces each one through `Agent.delegate` before the step's own command runs, so the subagent
  registry, budget reservation, recursion guard and ACP/COMMAND adapters are reachable from a
  wired run; a refused, failed or malformed subtask is the step's own failure, journaled per
  attempt, never skipped. The planner's prompt offers the declaration **only when the run may
  fan out** — the mandate's `spawn_children` set and the modality's recursion ceiling admitting a
  child at depth 2 — because the default grant (implicit, `spawn_children` false) and the default
  STANDARD modality both refuse a worker's child, and a model invited to declare what the mediator
  must refuse failed its task on every retry (#402).

### Removed

- The working tree no longer carries the design-exploration assets (`docs/design-exploration/`,
  ~10 MB of screenshots and exploration notes, 90 files) or the generated audit-plan binaries
  (`docs/Audit/remediation/PAA_Audit_Remediation_Plan.docx` / `.pdf`); the markdown sources in
  `docs/Audit/remediation/` remain the source of record. All removed paths are `.gitignore`-guarded
  so they cannot be recommitted. Git history is unchanged (no rewrite), so existing clones stay
  large until re-cloned; fresh checkouts of `main` get the smaller tree (#100).

## 4.2.0

First version tagged as a release (`v4.2.0`). See the git history for earlier changes.

The `audit-baseline-1` tag marks an audit snapshot and is not a release.
