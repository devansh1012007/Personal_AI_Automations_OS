# Background jobs and events

PAA has one background runtime component: the **Daemon** (`src/paa/daemon.py`),
plus the **recovery boot sweep** (`src/paa/ledger/recovery.py`) that runs before
the daemon accepts work. There is no separate worker process, cron scheduler,
or external message broker — the queue lives inside the relational SQLite DB by
default (Redis optional), and the ledger is authoritative over the queue
(`AGENTS.md:33`, `recovery.py:9`).

## 1. The Daemon

`Daemon(runtime)` (`daemon.py:73`) runs three cooperating, independently
`Daemon(runtime)` (`daemon.py:66`) runs six cooperating, independently
supervised loops plus a one-time boot recovery:

| Loop | Interval | What it does |
|---|---|---|
| Dispatch | 0.5s | Claims queued tasks from `StreamName.ORCHESTRATOR_CORE` and runs each through `runtime.run(cid)`; `ack` on success, `nack` on failure (`daemon.py:208`) |
| Dispatch | 0.5s | Claims up to `claim_batch` tasks from `StreamName.ORCHESTRATOR_CORE` and runs the batch's lineages concurrently through `runtime.run(cid)`; `ack` on success, `nack` on failure (`daemon.py:174`) |
| Boot recovery | once at `start()` | `runtime.boot_recovery()` — replay open lineages, reconcile workspaces, re-queue (`daemon.py:119`) |
| Dispatch | 0.5s | Claims queued tasks from `StreamName.ORCHESTRATOR_CORE` and runs each through `runtime.run(cid)`; `ack` on success, `nack` on failure (`daemon.py:198`); a failed task also emits the redacted `failure` push (`daemon.py:238`) |
| Ingestion | 1.0s | Drains unprocessed signals into hot serving via `MemoryCreator.run_batch(limit=25)`; isolates one poison signal from the batch (`daemon.py:257`) |
| Maintenance | 6h | `DecaySweeper(db).sweep()` — evicts stale facts per domain decay policy (`daemon.py:277`) |
| Reflection | weekly (polled hourly) | `_run_reflection_tick` runs the improvement reflection pass when due, serialized after the maintenance prune (`daemon.py:306`) |
| Allocation | 60s | One attention-allocation pass when `allocator.enabled` (ADR-0036); disabled by default (`daemon.py:360`) |
| Watchdog | 60s | `StallWatchdog.check()` over open lineages; a stall pushes `blocked_on_operator` once per stall and resets on recovery (`daemon.py:702`) |

### Supervision
Each loop is wrapped in `_supervise()` (`daemon.py:167`): an unexpected error is
logged and the loop restarts after 1s — one failing loop cannot take down the
others. `asyncio.CancelledError` propagates on shutdown.

### Shutdown
Cooperative: `stop()` sets an `asyncio.Event`; loops check it between cycles
to `max_delivery_attempts` (`daemon.py:940`).
The claimed batch runs concurrently (one task per message, gathered; #406) and
each message settles on its own: on exception it `nack`s (with error) rather
than `ack`, allowing redelivery up to `max_delivery_attempts` (`daemon.py:744`).
and drain (`daemon.py:133`). `run_forever()` blocks on the event
(`daemon.py:157`).

### Claim semantics
`_claim_and_run()` (`daemon.py:192`) claims messages (not just reads), so a
crash mid-task leaves the message reclaimable — no task is silently dropped.
On exception it `nack`s (with error) rather than `ack`, allowing redelivery up
to `max_delivery_attempts` (`daemon.py:250`), and emits the redacted
`failure` push through the ambient notifier's `should_push` policy
(`daemon.py:238`).

### Queue dependency
If `runtime.queue is None` (no queue backend), the dispatch loop sleeps out its
interval and drains nothing (`daemon.py:194`).

## 2. Recovery boot sweep

`RecoveryEngine.boot_sweep()` (`recovery.py:1297`), invoked by
`ChiefOrchestrator.boot()` (`src/paa/agents/orchestrator.py:1374`) and by `Runtime.build()`
(`runtime.py:1239`) and `Daemon.start()` (`daemon.py:119`):

1. `verify_all_chains()` — hash-chain integrity across all lineages; problems
   are **reported, never auto-repaired** (`recovery.py:1363-1373`).
2. `open_correlations()` — reads open lineages from the **head projection**
   (`is_terminal = 0`), never from the queue (`ledger/store.py:353`).
3. For each head: `project()` → `TaskProjection`:
   - terminal → `ALREADY_TERMINAL` (repair head projection) (`recovery.py:1491-1495`).
   - `AWAITING_HUMAN` → `PARKED_HUMAN`; a crash is never interpreted as consent
     (`recovery.py:1632-1642`).
   - `attempts >= max_attempts` → `TASK_ABANDONED` (`recovery.py:1644-1652`).
   - `_reconcile_workspace()` — compare disk vs checkpoint manifest; on drift,
     `STATE_ROLLBACK_TRIGGERED` + restore + `ROLLED_BACK`; else `RESUMED`
     (`recovery.py:1798`).
   - `_requeue()` — enqueue to `StreamName.ORCHESTRATOR_CORE` with `resume_phase`
     and `resume_step_index`; enqueue failure is logged, non-fatal
     (`recovery.py:1966`).
   - `_record_sweep()` — appends `RECOVERY_REPLAY_COMPLETED` audit event,
     suppressed if the latest event is already one (idempotent sweeps;
     `src/paa/ledger/recovery.py:1741`).

`RecoveryOutcome`: `RESUMED`, `ROLLED_BACK`, `PARKED_HUMAN`, `ABANDONED`,
`UNRECOVERABLE`, `ALREADY_TERMINAL` (`src/paa/ledger/recovery.py:162-178`).

Idempotent by design — running the sweep twice yields the same end state
(`recovery.py:20`).

## 3. Events as the job backbone

There are no standalone "job" records. Work is represented by ledger event
lineages. The event vocabulary (`src/paa/core/types.py:129`):

| Event | Meaning | Terminal? |
|---|---|---|
| `TASK_REQUESTED` / `TASK_QUEUED` | Intake | No |
| `CONTEXT_HYDRATED` / `PLAN_COMPILED` | Planning | No |
| `POLICY_CLEARED` / `POLICY_BLOCKED` / `SECURITY_VIOLATION` | Policy | Blocked ones are terminal |
| `EXECUTION_STARTED` | A step begins | No |
| `EXECUTION_COMPLETED` | A step **completed** (per step, not per task) | No (`ADR-0010`) |
| `EXECUTION_FAILED` | Execution failed | Terminal |
| `CRITIQUE_CONCLUDED` | Validation review done | No |
| `MUTATION_COMMITTED` | Task committed | Terminal |
| `AWAITING_HUMAN_ATTESTATION` | Parks on human gate | No (never auto-clears) |
| `STATE_ROLLBACK_TRIGGERED` | Workspace drift restored | No |
| `RECOVERY_REPLAY_COMPLETED` | Recovery audit | No |

`TERMINAL_EVENTS` (`types.py:242`): `MUTATION_COMMITTED`, `EXECUTION_FAILED`,
`POLICY_BLOCKED`, `SECURITY_VIOLATION`, `HUMAN_GATE_REJECTED`, `TASK_ABANDONED`.

## 4. Status tracking and retries

- Task status = replayed `TaskProjection.phase` (`TaskPhase`, `ledger/replay.py:35`).
- `attempts` incremented on each `EXECUTION_STARTED` (`ledger/replay.py:284`).
- Per-step retry budget `max_step_retries` (default 2) in
  the pipeline's `_execute_steps` (`src/paa/pipelines/builtin.py:1339`): the loop
  resumes from the replayed `TaskProjection.step_attempts` (folded from the
  step-scoped rows), so a crash mid-step never reuses an attempt's idempotency
  key; a step whose budget was already spent fails on resume (#323).
  the pipeline's `_execute_steps` (`src/paa/pipelines/builtin.py:1071`).
- Queue `max_delivery_attempts` (default 3) governs message redelivery
  (`config.py:716`).
- Recovery `max_attempts` (default 3, from `QueueSettings.max_delivery_attempts`)
  governs re-queue retries; beyond it → `TASK_ABANDONED` (`recovery.py:1644-1652`).

## 5. Concurrency controls

- Daemon `claim_batch=4` (`daemon.py:76`) — also the dispatch concurrency bound:
  a claimed batch's lineages run as concurrent tasks (#406).
- Daemon `claim_batch=4` (`daemon.py:82`).
- Model router semaphore: `max_concurrent_streams=2` (`models/router.py:227`) — memory
  bound on constrained hardware; it still bounds concurrent model calls when
  several lineages dispatch at once.
- Delegation graph: `max_depth` (modality `recursion_ceiling`), `max_nodes`
  (`max_plan_nodes()`), cycle detection (`delegation.py:48`).
- Sandbox: per-modality `memory_mb`, `cpu_cores`, `timeout_seconds`; watchdog
  RSS sampling; heartbeat liveness (`sandbox/watchdog.py`).

## 6. Failure handling

| Failure | Handling |
|---|---|
| Daemon loop exception | Logged, loop restarted after 1s (`daemon.py:164`) |
| Task run exception | Logged, message nacked (redelivery) (`daemon.py:232`) |
| Sandbox step failure | `VALIDATION_FAILED`; retry up to budget (`src/paa/pipelines/builtin.py:1078`) |
| Orchestrator `PaaError` | `EXECUTION_FAILED` event, re-project, return error (`src/paa/agents/orchestrator.py:487`) |
| Recovery single lineage failure | Logged as `UNRECOVERABLE`; sweep continues (`recovery.py:1426-1437`) |
| Hash-chain problem | Reported in `RecoveryReport.chain_problems`, never repaired (`recovery.py:1363-1373`) |
| Queue enqueue failure in recovery | Logged, non-fatal; ledger already records the task as open (`recovery.py:2012-2017`) |

## 7. What is NOT present (honest gaps)

- No separate worker process or worker pool.
- No cron/scheduled jobs beyond the daemon's own interval-driven loops
  (the 6h maintenance sweep, the weekly reflection pass, the 60s allocation
  and watchdog ticks) — nothing external schedules work.
- No external message broker (Redis optional; SQLite default).
- No webhooks, no ingestion bridges.
- No task priority beyond `QueueMessage.priority` (default 100).
- No exactly-once at the queue layer — exactly-once processing is via ledger
  idempotency keys (`queue/base.py` docstring).
- `tests/observability/` does not exist; `src/paa/observability/` is unexercised
  (`AGENTS.md:97`) — observability loops are not part of the daemon.

## Related documents

- [`modules/daemon.md`](../modules/daemon.md) — daemon deep dive.
- [`modules/ledger.md`](../modules/ledger.md) — event vocabulary and store.
- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — the task lifecycle the daemon drives.
- [`data/data-lifecycle.md`](../data/data-lifecycle.md) — queue message and signal lifecycles.
- [`operations/configuration-and-environment.md`](../operations/configuration-and-environment.md) — `QueueSettings` and daemon intervals.
