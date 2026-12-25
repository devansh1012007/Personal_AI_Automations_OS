# Workflow 02 — Human-attestation gate (park and resume)

Traces a task parked on `AWAITING_HUMAN_ATTESTATION` and later cleared via
`paa gate` / `POST /tasks/{id}/gate`. Verified against
`src/paa/agents/orchestrator.py`, `src/paa/ledger/replay.py`,
`src/paa/ledger/recovery.py`.

## How a task gets parked

Two gate points in the built-in pipeline's `run()`:

1. **Context hydration** (`src/paa/pipelines/builtin.py:864`): if the planner context packet's
   `routing_directive` is `HARD_STOP_ESCALATE_TO_USER` (density < 0.40), emit
   `AWAITING_HUMAN_ATTESTATION` with `{reason: "insufficient context density",
   vacant_slots: [...]}` and return (`:527`).

2. **Policy check** (`src/paa/pipelines/builtin.py:582`): if `PolicyRiskAgent` returns
   `requires_human_gate` (e.g. SUPERVISED mode + mutating step, risk ≥ 0.5 in
   ASK, `always_gate_risk_profile ≥ 0.90`, `policy.py:318`), emit
   `AWAITING_HUMAN_ATTESTATION` with `{reason, ...}` and return (`src/paa/pipelines/builtin.py:870`).

3. **Post-execution** (`src/paa/pipelines/builtin.py:793`): after `_execute_steps`, if
   `state.phase is AWAITING_HUMAN`, return (`src/paa/pipelines/builtin.py:793`).

A fourth gate point sits on the skill door, outside the pipeline loop: a skill
whose *effective* risk (declared value raised by the derived permission and
provider floors of `src/paa/skills/risk_gate.py`) reaches
`always_gate_risk_profile` is denied at dispatch (`src/paa/skills/usa.py`
step 3.5) unless a bound approval callback grants it. Denials are journalled
as `TOOL_CALL_DENIED` by the dispatch door (`src/paa/chat/extensions.py`),
keyed by skill identity, version and provider — so a high-risk skill cannot
reach its adapter without an explicit decision in any mode.

The `TaskProjection.phase` becomes `AWAITING_HUMAN`; `is_resumable` is
**False** (`ledger/replay.py:62`) — recovery will park it, never auto-clear
(`recovery.py:1157`).

## Events emitted

| Event | Payload | File |
|---|---|---|
| `AWAITING_HUMAN_ATTESTATION` | `{reason, vacant_slots?}` | `src/paa/agents/orchestrator.py:1072` (the `open_gate` emit) |
| `HUMAN_GATE_CLEARED` | `{resume_phase, note, gate, gate_role}` | `src/paa/agents/orchestrator.py:1263` |
| `HUMAN_GATE_REJECTED` | `{resume_phase, note, gate, gate_role}` | `src/paa/agents/orchestrator.py:1263` |

## Clearing the gate (external only)

`ChiefOrchestrator.clear_human_gate(cid, approved, resume_phase=None,
note=None)` (`src/paa/agents/orchestrator.py:1182`):
1. `project()`; raises `PaaError` if phase is not `AWAITING_HUMAN` (`src/paa/agents/orchestrator.py:1241`).
2. Emit `HUMAN_GATE_CLEARED` (approved) or `HUMAN_GATE_REJECTED` (rejected)
   with `{resume_phase, note, gate, gate_role}` (`src/paa/agents/orchestrator.py:1263`).
3. Re-project the lineage: an approved clear resumes at `resume_phase`
   (`PLANNING` for the context gate, `EXECUTING` for the policy gate); a
   rejection lands in `BLOCKED`, which is terminal.
4. **Auto-resume** (#206): a release that leaves the task open re-queues the
   lineage onto the `orchestrator:core` stream through `requeue_if_absent`
   (`src/paa/agents/orchestrator.py:1286` — `_readmit_lineage`, which mirrors
   recovery's `_requeue` payload plus the answered `gate` discriminator). A
   running daemon claims the message and continues the task with no `paa run`
   and no restart. The re-queue is idempotent — suppressed when a live message
   already drives the lineage — and non-fatal on enqueue failure: the ledger
   already holds the ruling, and the next boot sweep re-derives the message.

**Nothing in the automated path can clear its own gate** (`src/paa/agents/orchestrator.py:1182`)
— a crash is never interpreted as consent (`ledger/replay.py:62`).

Caveat: **a queue-less topology gets no auto-resume**. With no queue backend
wired the release is an event and nothing more, and the explicit run doors
(`paa run`, API `run: true`) remain the only resume path. A rejection never
re-queues — `BLOCKED` has no work left to drive.

Callers (all three gain the auto-resume at once, because the re-queue lives in
the orchestrator, not in the caller):
- CLI `paa gate <id> --approve/--reject` (`cli/main.py:712`)
- API `POST /tasks/{id}/gate` (`api/app.py:258`)
- TUI dashboard `gate` command (`tui/runner.py:760`)

## Replay semantics

`apply_event()` on `HUMAN_GATE_CLEARED` (`ledger/replay.py:262`):
- clears `awaiting_reason`;
- sets phase to `TaskPhase(payload.get("resume_phase", EXECUTING))` — resumes
  where the gate interrupted, defaulting to execution.

On `HUMAN_GATE_REJECTED` → `policy_decision` set, phase `BLOCKED` via
`_PHASE_MAP` (`ledger/replay.py:164`).

## Recovery behavior

`RecoveryEngine.recover_correlation()` (`recovery.py:1032`):
- `projection.phase is AWAITING_HUMAN` → `PARKED_HUMAN`, left waiting
  (`recovery.py:1157`). Never auto-cleared.

## Sequence diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant CLI as paa submit / paa gate
    participant RT as Runtime
    participant ORC as ChiefOrchestrator
    participant LED as LedgerStore
    participant POL as PolicyRiskAgent
    participant Q as queue (orchestrator:core)

    User->>CLI: submit "goal requiring gate"
    CLI->>RT: submit_and_run(goal)
    RT->>ORC: submit() → run()
    ORC->>POL: POLICY_CHECK
    POL-->>ORC: verdict {requires_human_gate: true}
    ORC->>LED: append(AWAITING_HUMAN_ATTESTATION {reason})
    LED-->>ORC: sealed event
    ORC-->>RT: TaskOutcome (phase=AWAITING_HUMAN, not ok)
    RT-->>CLI: phase: AWAITING_HUMAN
    CLI-->>User: task parked awaiting gate

    Note over User,CLI: (time passes; operator reviews /paa ledger <id>)

    User->>CLI: gate <id> --approve --note "looks good"
    CLI->>RT: clear_human_gate(cid, approved=True)
    RT->>ORC: clear_human_gate()
    ORC->>LED: project() (confirm phase == AWAITING_HUMAN)
    LED-->>ORC: TaskProjection
    ORC->>LED: append(HUMAN_GATE_CLEARED {resume_phase: EXECUTING, gate})
    LED-->>ORC: sealed event
    ORC->>Q: requeue_if_absent(orchestrator:core, {correlation_id, resume_phase, gate})
    Q-->>ORC: message (suppressed if a live one exists)
    ORC-->>RT: TaskProjection (phase EXECUTING)
    RT-->>CLI: phase: EXECUTING
    CLI-->>User: released; the lineage is re-admitted

    Note right of Q: A running daemon claims the message and drives the lineage → MUTATION_COMMITTED (remaining plan steps execute normally). No daemon — or no queue wired — and `paa run` remains the explicit resume door.
```

## Failure paths

| Condition | Behavior | Source |
|---|---|---|
| Gate cleared on non-parked task | `PaaError` "task is not awaiting human attestation" → API 409 | `src/paa/agents/orchestrator.py:1241`, `api/app.py:271` |
| Recovery encounters AWAITING_HUMAN | `PARKED_HUMAN`; left across restart | `recovery.py:1157` |
| Automated path tries to clear | Not possible — no internal caller | `src/paa/agents/orchestrator.py:1182` |
| Re-queue after a clear fails | Logged (`orchestrator.gate_requeue_failed`), non-fatal; the release is durable and the next boot sweep re-derives the message | `src/paa/agents/orchestrator.py:1361` |

## Persistence

| Event | Store | Table |
|---|---|---|
| `AWAITING_HUMAN_ATTESTATION` | LedgerStore | `system_state_ledger` |
| `HUMAN_GATE_CLEARED` / `REJECTED` | LedgerStore | `system_state_ledger` |
| Head `is_terminal` | stays 0 (not terminal) | `system_state_correlation_head` |

## Related documents

- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — `_check_policy`, `_hydrate`.
- [`modules/ledger.md`](../modules/ledger.md) — `TERMINAL_EVENTS` excludes gate events.
- [`modules/agents.md`](../modules/agents.md) — `PolicyRiskAgent`.
- [`runtime/background-jobs-and-events.md`](../runtime/background-jobs-and-events.md) — recovery parks gates.
- [`flows/workflow-01-submit-and-run.md`](workflow-01-submit-and-run.md) — the main path.
- [`flows/workflow-03-crash-recovery.md`](workflow-03-crash-recovery.md) — crash + parked task.
