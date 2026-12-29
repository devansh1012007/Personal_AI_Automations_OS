# Workflow 01 — Submit and run a task to completion

Traces `paa submit "fix the login bug"` (or `POST /tasks?run=true`) from entry
to `MUTATION_COMMITTED`. All paths verified against `src/paa/agents/orchestrator.py`.

## Trigger

| Trigger | Entry | File |
|---|---|---|
| CLI | `paa submit "fix the login bug"` | `cli/main.py:160` → `Runtime.submit()` |
| API | `POST /tasks?run=true` | `api/app.py:113` → `Runtime.submit()` + `Runtime.run()` |
| Programmatic | `rt.submit_and_run("...")` | `runtime.py:1413` |

## Step-by-step execution

### 1. Submit — durable intake

`ChiefOrchestrator.submit()` (`src/paa/agents/orchestrator.py:454`):
1. Mint `CorrelationId` (`new_correlation_id()`, `core/types.py:57`).
2. Classify modality (`_classify()`, `src/paa/agents/orchestrator.py:745`) — heuristic: keywords
   (`refactor`, `implement`, `build`, `debug`, `fix`) → `COMPLEX`; `migrate`/`redesign`
   → `MAX`; target agent + short goal → `SIMPLE`; else `STANDARD`.
3. Emit `TASK_REQUESTED` (`emit()`, `src/paa/agents/orchestrator.py:422`) → `LedgerStore.append()`
   (`ledger/store.py:143`) → row in `system_state_ledger`, head projection upserted.
4. Apply backpressure (`_apply_backpressure()` — may degrade modality if queue
   deep, `src/paa/agents/orchestrator.py:436`; `backpressure.py:77`).
5. Emit `TASK_QUEUED`.
6. If queue configured: `queue.enqueue(StreamName.ORCHESTRATOR_CORE,
   {correlation_id, goal})` (`src/paa/agents/orchestrator.py:349`) → `queue_messages`.

Return `correlation_id` to caller. Submission does **not** execute — the request
is durable before any work (`orchestrator.py` docstring).

### 2. Run — project existing state

`ChiefOrchestrator.run(cid)` (`src/paa/agents/orchestrator.py:808`):
1. `project(ledger, cid)` (`ledger/replay.py:698`) → `TaskProjection`.
2. If `state.is_terminal`, return immediately (`src/paa/agents/orchestrator.py:428`).
3. Build `AgentContext` from `MODALITY_PROFILES[state.modality]` (`_context_for`,
   `src/paa/agents/orchestrator.py:527`) — token budget, permission mode, recursion depth.

### 3. Hydrate — build context packet

`_hydrate()` (`src/paa/pipelines/builtin.py:1177`):
1. Skip if `context_packet` already present (resume).
2. Emit `CONTEXT_HYDRATION_REQUESTED`.
3. `PlannerContextBuilder.run(message, ctx)` (`context_agents.py:377`):
   - Expand goal → terms + slots (`_KeywordExpander` or AI expander).
   - `_hot_facts()` — relational candidates, confidence decayed at read time
     (`effective_confidence`, `decay.py`).
   - `_semantic()` — vector search (if vector store + embedder).
   - `_graph_neighbours()` — bounded traversal by `graph_hops`.
   - `BoundedContextGatherer.compile()` packs within `token_ceiling` (1500).
4. If `routing_directive == HARD_STOP_ESCALATE_TO_USER` → emit
   `AWAITING_HUMAN_ATTESTATION` (parks; `src/paa/pipelines/builtin.py:978`), return.
5. Emit `CONTEXT_HYDRATED` with `context_packet` (`src/paa/pipelines/builtin.py:1146`).

### 4. Plan — compile execution steps

`_plan()` (`src/paa/pipelines/builtin.py:1253`):
1. Skip if `plan_steps` already present (resume).
2. SIMPLE: emit `PLAN_COMPILED` with one step (`{action: goal, agent: worker}`,
   `bypassed_planner: true`) (`src/paa/pipelines/builtin.py:544`).
3. Else `StrategicPlanner.run(message, ctx)` (`reasoning.py:125`):
   - Model `complete_structured` with `_PLAN_SCHEMA` (requires `execution_steps`)
     (`reasoning.py:142`); one retry on failure (`:140`); deterministic fallback
     splits goal on conjunctions (`:176`).
   - `_normalise()` preserves passthrough keys (`command`, `required_permissions`,
     `path`, `risk_profile`, ...) — security requirement (`:243`).
   - Validate `len(steps) <= max_plan_nodes()`; else `RecursionGuardError`
     (`src/paa/pipelines/builtin.py:778-783`).
4. Emit `PLAN_COMPILED` with `execution_steps` + `step_requirements` (`src/paa/pipelines/builtin.py:783-790`).

### 5. Policy — deterministic risk gate

`_check_policy()` (`src/paa/pipelines/builtin.py:802`):
1. Skip if `policy_decision` already present (resume).
2. `PolicyRiskAgent.run(message, ctx)` (`policy.py:161`):
   - Permissions check (:218), LOCKDOWN network (`:202`), irreversible ops
     under SAFE (`:343`), paths (`:428`), operator rules from DB (:243),
     anti-goals (cosine ≥ 0.82 or phrase match, `:270`).
   - Risk score [0,1]; `_needs_gate()` decides human-gate need by mode (`:318`).
3. Blocked → `POLICY_BLOCKED` (or `SECURITY_VIOLATION` on anti-goal) → phase
   `BLOCKED` (terminal) (`src/paa/pipelines/builtin.py:895-902`).
4. Human gate required → `AWAITING_HUMAN_ATTESTATION` → phase parks (`src/paa/pipelines/builtin.py:917-936`).
5. Cleared → `POLICY_CLEARED` + `risk_score` → phase `EXECUTING` (`src/paa/pipelines/builtin.py:958`).

### 6. Execute steps — per step in sandbox

`_execute_steps()` (`src/paa/pipelines/builtin.py:1287`). For each step not in
`completed_steps` — an unnamed step runs on the worker below, while a step naming
an agent dispatches through the host's delegation mediation (`call_step_agent`,
`src/paa/pipelines/builtin.py:622`):

```
for attempt in 0..max_step_retries (default 2):
    emit EXECUTION_STARTED {step_index, step, attempt, discriminator="step-N"}
    WorkerCell.handle(message, ctx)  (reasoning.py:584)
        → SandboxSpec from modality profile (memory_mb, cpu_cores, timeout)
        → sandbox.run(spec) → SandboxResult
        → exit_code != 0 or timed_out → AgentResult.failure
        → else → AgentResult.success({patch, stdout, exit_code})
    CriticReviewer (if configured):
        → DeterministicValidationEngine first (validation/engine.py:208)
        → model review second (can only downgrade)
        → emit CRITIQUE_CONCLUDED {step_index, verdict}
    if passed: emit EXECUTION_COMPLETED {step_index, tokens}; break
    else: emit VALIDATION_FAILED {step_index, attempt}; retry
on budget exhausted: raise PaaError → EXECUTION_FAILED (terminal)
```

`EXECUTION_COMPLETED` fires **per step**, not per task; phase stays `EXECUTING`
until all steps done (`ledger/replay.py:240`, ADR-0010). Re-project after each step
(`src/paa/pipelines/builtin.py:1395`).

### 7. Commit — terminal

`_commit()` (`src/paa/pipelines/builtin.py:977`): emit `MUTATION_COMMITTED`
{steps_completed, tokens_consumed}; phase `COMMITTED` (terminal).

## Sequence diagram

```mermaid
sequenceDiagram
    autonumber
    participant User
    participant CLI as paa submit
    participant RT as Runtime
    participant ORC as ChiefOrchestrator
    participant LED as LedgerStore
    participant CB as PlannerContextBuilder
    participant PL as StrategicPlanner
    participant POL as PolicyRiskAgent
    participant WC as WorkerCell
    participant SB as Sandbox
    participant CR as CriticReviewer

    User->>CLI: "fix the login bug"
    CLI->>RT: submit_and_run(goal)
    RT->>ORC: submit(request)
    ORC->>LED: append(TASK_REQUESTED)
    LED-->>ORC: sealed event (v1)
    ORC->>LED: append(TASK_QUEUED)
    LED-->>ORC: sealed event (v2)
    ORC->>ORC: classify modality → COMPLEX
    ORC->>LED: enqueue queue_messages (ORCHESTRATOR_CORE)
    ORC-->>RT: correlation_id
    RT->>ORC: run(cid)
    ORC->>LED: read_correlation → project()
    LED-->>ORC: TaskProjection (non-terminal)
    ORC->>CB: CONTEXT_REQUEST {goal, slots}
    CB->>LED/VECTOR/GRAPH: fetch facts (decayed)
    CB-->>ORC: context packet (density 0.9)
    ORC->>LED: append(CONTEXT_HYDRATED)
    ORC->>PL: PLAN_PROPOSAL {goal, context}
    PL-->>ORC: execution_steps [{fix login, ...}]
    ORC->>LED: append(PLAN_COMPILED)
    ORC->>POL: POLICY_CHECK {steps, goal}
    POL-->>ORC: verdict (approved, risk 0.3)
    ORC->>LED: append(POLICY_CLEARED)
    loop for each step
        ORC->>LED: append(EXECUTION_STARTED {step_index})
        ORC->>WC: EXECUTION_REQUEST {step}
        WC->>SB: run(SandboxSpec {memory_mb, timeout})
        SB-->>WC: SandboxResult {patch, exit_code}
        WC-->>ORC: AgentResult {patch}
        ORC->>CR: REVIEW_RESULT {output}
        CR->>VAL: DeterministicValidationEngine (schema→AST→patch→drift→tests)
        VAL-->>CR: PASS
        CR-->>ORC: verdict PASS
        ORC->>LED: append(CRITIQUE_CONCLUDED {PASS})
        ORC->>LED: append(EXECUTION_COMPLETED {step_index})
    end
    ORC->>LED: append(MUTATION_COMMITTED)
    ORC-->>RT: TaskOutcome (COMMITTED, ok=true)
    RT-->>CLI: phase: COMMITTED
    CLI-->>User: done
```

## Persistence points

| What | Store | Table |
|---|---|---|
| TASK_REQUESTED/TASK_QUEUED | LedgerStore | `system_state_ledger` |
| Head projection | LedgerStore | `system_state_correlation_head` |
| Queue message | Queue | `queue_messages` |
| Every phase event | LedgerStore | `system_state_ledger` |
| Context packet | ledger payload (CONTEXT_HYDRATED) | `system_state_ledger` |
| Plan steps | ledger payload (PLAN_COMPILED) | `system_state_ledger` |
| Patch/stdout | ledger payload (EXECUTION_COMPLETED) | `system_state_ledger` |
| MUTATION_COMMITTED | LedgerStore | `system_state_ledger` |

## Alternative / failure paths

| Condition | Resulting event | Phase | Recoverable |
|---|---|---|---|
| Policy blocks plan | `POLICY_BLOCKED` | BLOCKED | Terminal |
| Anti-goal match | `SECURITY_VIOLATION` | BLOCKED | Terminal |
| Human gate required | `AWAITING_HUMAN_ATTESTATION` | AWAITING_HUMAN | Parks; external `clear_human_gate` |
| Step exceeds retry budget | `EXECUTION_FAILED` | FAILED | Via recovery sweep |
| Crash mid-execution | (event already written) | per projection | Via recovery sweep |

## Related documents

- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — phase reference.
- [`modules/ledger.md`](../modules/ledger.md) — event vocabulary.
- [`modules/agents.md`](../modules/agents.md) — agents involved.
- [`modules/validation.md`](../modules/validation.md) — critic validation.
- [`modules/sandbox.md`](../modules/sandbox.md) — WorkerCell sandbox.
- [`flows/workflow-02-human-gate.md`](workflow-02-human-gate.md) — the park branch.
- [`flows/workflow-03-crash-recovery.md`](workflow-03-crash-recovery.md) — the crash branch.
