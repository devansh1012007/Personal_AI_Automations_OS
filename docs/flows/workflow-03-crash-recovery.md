# Workflow 03 — Crash recovery (boot sweep)

Traces what happens when the process dies mid-task and is restarted.
Verified against `src/paa/ledger/recovery.py`, `src/paa/ledger/store.py`,
`src/paa/ledger/replay.py`, `src/paa/agents/orchestrator.py`.

## Trigger

| Trigger | Entry | File |
|---|---|---|
| CLI | `paa recover` | `cli/main.py:303` → `Runtime.boot_recovery()` |
| Service start | `paa serve` → `Daemon.start()` | `daemon.py:108` |
| Runtime build | `Runtime.build(run_recovery=True)` (default) | `runtime.py:1238` |

All lead to `ChiefOrchestrator.boot()` → `RecoveryEngine.boot_sweep()`.

## Step-by-step sweep

`RecoveryEngine.boot_sweep(limit=1000)` (`recovery.py:1290`):

### 1. Verify hash chains

`verify_all_chains()` (`ledger/store.py:447`): for every lineage, `verify_chain()` checks
each event's digest recomputes, `prev_hash` links to predecessor, versions dense.
Problems are **reported, never auto-repaired** (`recovery.py:1357-1367`) — silently
fixing tampered history defeats auditability.

### 2. Enumerate open lineages

`open_correlations()` (`ledger/store.py:379`) reads `WHERE is_terminal = 0
ORDER BY updated_at ASC` from the **head projection** — deliberately **not**
the queue (`recovery.py:9`), because the queue is volatile and may have lost
messages; the ledger is not.

### 3. Recover each lineage (`recover_correlation`, `recovery.py:1446`)

For each head:

a. `project(store, cid)` → `TaskProjection` (replay from ledger, `ledger/replay.py:543`).
b. If `projection.is_terminal` → head projection lagged (crash between ledger
   insert and head upsert); `_mark_head_terminal()`; outcome `ALREADY_TERMINAL`
   (`:1485-1489`).
c. If `phase is AWAITING_HUMAN` → `PARKED_HUMAN`; a crash is never consent
   (`:1621-1631`).
d. If `attempts >= max_attempts` → `TASK_ABANDONED` event; outcome `ABANDONED`
   (`:1633-1641`).
e. `_reconcile_workspace(projection)` (`:1784`):
   - Read latest `hot_serving_recovery_marks` checkpoint for the lineage.
   - Compare live filesystem manifest vs checkpoint hash.
   - Match → no drift (`[], []`).
   - Drift → `STATE_ROLLBACK_TRIGGERED` event with drifted/restored paths
     (`:1643-1647`); `snapshotter.restore(root, expected)`; outcome `ROLLED_BACK`.
   - No checkpoint ever taken → nothing can have drifted (`:1800-1806`).
f. `_requeue(projection)` (`recovery.py:1954`): enqueue to `StreamName.ORCHESTRATOR_CORE`
   with `{correlation_id, session_id, resume_phase, resume_step_index,
   recovered: true}`. Enqueue failure logged, non-fatal — ledger already
   records the task as open, so a later sweep retries (`recovery.py:2000-2005`).
g. `_record_sweep()` (`recovery.py:1707`): append `RECOVERY_REPLAY_COMPLETED` audit event,
   suppressed if the latest event is already one (keeps repeated sweeps
   no-op; ADR-0010 idempotency fix) (`src/paa/ledger/recovery.py:1707`).

## Outcomes

| Outcome | Meaning | Re-queued? |
|---|---|---|
| `RESUMED` | Clean state; continue where left off | Yes |
| `ROLLED_BACK` | Workspace drifted; restored to checkpoint, then resume | Yes |
| `PARKED_HUMAN` | Waiting on human gate; left parked | No |
| `ABANDONED` | Attempts ≥ max; closed out | No |
| `UNRECOVERABLE` | Lineage error during sweep | No |
| `ALREADY_TERMINAL` | Head projection lagged; task actually finished | No |

`RecoveryReport` aggregates `started_at`, `finished_at`, `scanned`,
`recoveries[]`, `chain_problems` (`recovery.py:382-392`).

## Idempotency

Recovery is idempotent: running twice yields the same end state
(`recovery.py:20`). A crash during recovery is survivable because each sweep
re-reads the ledger and the audit-event suppression prevents unbounded growth
(`src/paa/ledger/recovery.py:1707`).

## Sequence diagram

```mermaid
sequenceDiagram
    autonumber
    participant Op as Operator (paa recover / boot)
    participant RT as Runtime
    participant ORC as ChiefOrchestrator
    participant REC as RecoveryEngine
    participant LED as LedgerStore
    participant DB as Database (hot_serving_recovery_marks)
    participant FS as Workspace filesystem
    participant Q as Queue (ORCHESTRATOR_CORE)

    Op->>RT: boot_recovery() / paa recover
    RT->>ORC: boot()
    ORC->>REC: boot_sweep()
    REC->>LED: verify_all_chains()
    LED-->>REC: chain_problems (reported, not repaired)
    REC->>LED: open_correlations() (is_terminal = 0)
    LED-->>REC: open heads
    loop for each open lineage
        REC->>LED: read_correlation → project()
        LED-->>REC: TaskProjection
        alt terminal
            REC->>DB: mark head terminal
            REC-->>REC: ALREADY_TERMINAL
        else awaiting human
            REC-->>REC: PARKED_HUMAN (never auto-clear)
        else attempts >= max
            REC->>LED: append(TASK_ABANDONED)
            REC-->>REC: ABANDONED
        else
            REC->>DB: latest recovery mark for lineage
            DB-->>REC: manifest + manifest_hash
            REC->>FS: snapshotter.manifest(root)
            FS-->>REC: actual manifest
            alt hash matches
                REC-->>REC: RESUMED (no drift)
            else drifted
                REC->>LED: append(STATE_ROLLBACK_TRIGGERED)
                REC->>FS: snapshotter.restore(root, expected)
                REC-->>REC: ROLLED_BACK
            end
            REC->>Q: enqueue {correlation_id, resume_phase, step_index}
            REC->>LED: append(RECOVERY_REPLAY_COMPLETED)
        end
    end
    REC-->>ORC: RecoveryReport
    ORC-->>RT: summary
    RT-->>Op: JSON summary
```

## What the daemon does next

The daemon dispatch loop (`daemon.py:164`) claims the re-queued messages and
runs each via `Runtime.run(cid)`, which re-projects and resumes at
`resume_step_index` (`src/paa/pipelines/builtin.py:775`, `replay.py` `completed_steps`).

## Failure behavior

| Failure | Handling |
|---|---|
| Hash-chain problem | Reported in `RecoveryReport.chain_problems`, never repaired (`recovery.py:1357-1367`) |
| Single lineage throws | Logged as `UNRECOVERABLE`; sweep continues (`recovery.py:1420-1431`) |
| Requeue fails | Logged non-fatal; ledger already open; next sweep retries (`recovery.py:2001-2006`) |
| Workspace missing | Logged warning, no drift recorded (`recovery.py:1808-1811`) |
| No checkpoint taken | Nothing can have drifted (`recovery.py:1800-1806`) |

## Persistence

| Write | Store | Table |
|---|---|---|
| `STATE_ROLLBACK_TRIGGERED` | LedgerStore | `system_state_ledger` |
| `TASK_ABANDONED` | LedgerStore | `system_state_ledger` |
| `RECOVERY_REPLAY_COMPLETED` | LedgerStore | `system_state_ledger` |
| Head `is_terminal` repair | Database | `system_state_correlation_head` |
| Checkpoint | Database | `hot_serving_recovery_marks` |

## Related documents

- [`modules/ledger.md`](../modules/ledger.md) — `TERMINAL_EVENTS`, head projection.
- [`modules/agents.md`](../modules/agents.md) — `ChiefOrchestrator.boot()`.
- [`runtime/background-jobs-and-events.md`](../runtime/background-jobs-and-events.md) — daemon + recovery.
- [`data/data-lifecycle.md`](../data/data-lifecycle.md) — recovery data flow.
- [`docs/adr/0010-head-projection-not-partial-index.md`](../adr/0010-head-projection-not-partial-index.md)
- [`docs/adr/0008-idempotency-key-with-attempt.md`](../adr/0008-idempotency-key-with-attempt.md)
