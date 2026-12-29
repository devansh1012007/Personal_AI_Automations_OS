# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/). Add user-visible changes under
"Unreleased".

## Unreleased

### Added

- Chat task-tools door (#306), opt-in with `PAA_CHAT__TASK_TOOLS_ENABLED=true`: a chat turn can
  submit a task parked for human approval (`pending_approval` on `POST /tasks`, refused together with
  `run=true`), read a task's status, swap a thread's harness and record a steering message for its
  planner or executor, all through the bearer-authenticated API. New routes `POST /threads/{id}/swap`
  and `POST /tasks/{id}/message` sit behind the same token as the gate route. `PAA_CHAT__API_BASE_URL`
  must be an absolute `http(s)` URL and, with the door enabled, loopback unless
  `PAA_ALLOW_NON_LOOPBACK=1` is set — the API bearer travels to it.

- The daemon runs an ambient intake loop (ADR-0061), a sixth supervised loop, but only while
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

### Changed

- The composition manager runs its independent delegations concurrently instead of one after
  another: `builtin.manager` launches every delegation as its own task, in the operator's order,
  under `MAX_DELEGATION_CONCURRENCY` (4) in-flight slots, so a fan-out of slow workers no longer
  serialises into the sum of their latencies. Each child's halved budget, seq and journal rows are
  exactly the sequential loop's (the composer's guards and halving run synchronously before its
  first `await`), a refused delegation drains its in-flight siblings to their journalled outcomes
  and then propagates its control error to the root, and the aggregate reports children in
  delegation order whatever order they finish in (#405).
- Docs deduplication: `docs/plans and audits/` is renamed to `docs/plans-and-audits/` (no spaces);
  the stale `MCP_AND_PLUGINS.md` snapshot in it is replaced by a redirect note to the maintained
  `docs/MCP_AND_PLUGINS.md`; `docs/plans/archive/w6-w7-w9-legacy-copy.md` is deleted in favour of
  `docs/plans/archive/w6-w7-w9.md`; the frozen `audit/consolidated.csv` snapshot is deleted in
  favour of the live `docs/Audit/remediation/findings-ledger.csv` (#99).
- The redirect note left at `docs/plans-and-audits/MCP_AND_PLUGINS.md` by the #99 dedup is trimmed
  to a short pointer to the canonical `docs/MCP_AND_PLUGINS.md` (#289).

### Fixed

- In chat, Esc on a tool confirmation now declines the request and closes the dialog
  without cancelling the turn (#316).
- Cancelling a run while it awaits an in-process (internal) subagent now stops the run: the
  internal adapter re-raises `asyncio.CancelledError` instead of returning a `CANCELLED` result, so
  the cancellation reaches `ChiefOrchestrator.run()`'s caller, no later parent step or sibling runs,
  and the delegation's reservations are released — the propagation the external adapters already
  had (#321).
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
- `paa pipeline run` refuses an explicit `--mode` or `--yes` on any pipeline other than
  `coder.tool-loop` (exit 1, naming the flags) before anything runs; the flags were silently
  ignored there (#353).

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
