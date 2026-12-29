# Component interactions

Verified connections between the major components of PAA. Every relationship is
grounded in an actual import or call site in the source (cited with file and
line). Relationships labelled *runtime* are actual call/flow relationships;
relationships labelled *import* are compile-time dependencies that may not be
invoked on every request.

## 1. Top-level dependency graph

```mermaid
flowchart TD
    CLI[CLI: paa submit/serve/agent]
    API[FastAPI ingestion API]
    RT[Runtime.build() — composition root]
    ORCH[ChiefOrchestrator — task lifecycle]
    LEDGER[LedgerStore — append-only event log]
    DB[Database — SQLite WAL relational]
    AGENTS[Agent hierarchy: planner, policy, worker, critic, context builders, router]
    MODEL[EscalatingModelRouter — local→frontier]
    VEC[Vector store — Qdrant / numpy]
    GRAPH[Graph store — Kuzu / SQLite CTE]
    QUEUE[Durable queue — SQLite / Redis]
    COLD[Cold lake — content-addressed blobs]
    SANDBOX[Sandbox backend — subprocess / WSL / Docker / dryrun]
    VALID[Deterministic validation — AST, patch, drift, tests]
    CONTEXT[Bounded context gatherer]
    MEMORY[Memory domains, decay, creator/curator]
    CODER[Coder agent loop + permissions + hooks]
    DAEMON[Daemon loops — dispatch, ingestion, maintenance]

    CLI --> RT
    API --> RT
    RT --> ORCH
    RT --> LEDGER
    RT --> DB
    RT --> AGENTS
    RT --> MODEL
    RT --> VEC
    RT --> GRAPH
    RT --> QUEUE
    RT --> COLD
    RT --> SANDBOX
    ORCH --> LEDGER
    ORCH --> AGENTS
    ORCH --> QUEUE
    AGENTS --> MODEL
    AGENTS --> CONTEXT
    AGENTS --> SANDBOX
    AGENTS --> VALID
    CONTEXT --> DB
    CONTEXT --> VEC
    CONTEXT --> GRAPH
    MEMORY --> DB
    MEMORY --> VEC
    DAEMON --> ORCH
    DAEMON --> MEMORY
    CODER --> RT
    CODER --> MODEL
```

External / optional services (degrading):

```mermaid
flowchart TD
    RT[Runtime]
    Qdrant[(Qdrant embedded / server)]
    Kuzu[(KuzuDB)]
    Redis[(Redis)]
    S3[(S3 object store)]
    Ollama[(Ollama / local LLM)]
    Frontier[(Frontier API — Anthropic / OpenAI / …)]

    RT -.->|auto; degrades to numpy| Qdrant
    RT -.->|auto; degrades to SQLite CTE| Kuzu
    RT -.->|optional; degrades to SQLite queue| Redis
    RT -.->|optional cold-lake backend| S3
    RT -->|local tier| Ollama
    RT -.->|frontier tier, escalation only| Frontier
```

## 2. Component inventory

| Component | Responsibility | Entry point | Key dependencies | Consumers | State / side effects |
|---|---|---|---|---|---|
| `Runtime` (`runtime.py:550`) | Composition root; builds and closes the whole runtime; drives tasks | `Runtime.build()` (`runtime.py:1427`) | `Database`, `LedgerStore`, agents, model router, storage substrates, recovery engine | CLI, API, daemon, coder agent | Opens DB; creates directories; runs boot recovery |
| `ChiefOrchestrator` (`src/paa/agents/orchestrator.py:222`) | Host of the task lifecycle: submission, backpressure, recovery, gates, delegation; the strategy is the built-in pipeline (`src/paa/pipelines/builtin.py:792`) | `ChiefOrchestrator.run()` (`src/paa/agents/orchestrator.py:582`) | `LedgerStore`, all agents, queue, backpressure, recovery | `Runtime`, API (`/tasks`), daemon dispatch loop | Writes ledger events; enqueues tasks |
| `LedgerStore` (`ledger/store.py:108`) | Append-only event log; idempotency, state_version, hash chain, head projection | `LedgerStore.append()` (`ledger/store.py:145`) | `Database` | Orchestrator, recovery, replay, API (`/ledger/{id}`), CLI (`paa ledger`) | Appends rows to `system_state_ledger`; updates `system_state_correlation_head` |
| `Database` (`storage/relational/database.py:111`) | Async SQLite access layer; single writer + read pool; WAL | `Database.connect()` (`storage/relational/database.py:168`) | `aiosqlite`, `sqlite3` | Nearly every storage-writing/reading module | Creates/mutates `paa.db`; applies schema on connect |
| `StrategicPlanner` (`agents/reasoning.py:109`) | Compiles a goal + context into ordered execution steps | `StrategicPlanner.handle()` (`reasoning.py:125`) | `ModelLike` (model adapter); `MODALITY_PROFILES` | Orchestrator (`_plan`) | Emits no events directly; returns plan dict |
| `PolicyRiskAgent` (`agents/policy.py:141`) | Deterministic risk gate; no model consulted | `PolicyRiskAgent.handle()` (`policy.py:192`) | `Database` (policy rules), vector store + embedder (anti-goals), `PolicySettings` | Orchestrator (`_check_policy`) | Reads `hot_serving_policy_rules`; returns verdict dict |
| `PlannerContextBuilder` / `WorkerContextBuilder` (`agents/context_agents.py:457`, `:506`) | Build context packets (planner: all domains, dispatched at hydrate; worker: narrative blocked, dispatched by the execute stage before each step — the packet rides the worker's sandbox env as `PAA_WORKER_CONTEXT`) | `.handle()` | `Database`, vector, graph, embedder, `BoundedContextGatherer` | Orchestrator (`_hydrate`) for the planner builder; the built-in execute stage (`_execute_steps`) before each step for the worker builder | Read-only fetches; a best-effort `touch_recalled` write advances the facts a packet delivered |
| `CriticReviewer` (`agents/reasoning.py:291`) | Reviews worker output; deterministic validation first, model second | `CriticReviewer.handle()` (`reasoning.py:318`) | `ModelLike`, `DeterministicValidationEngine` | Orchestrator (`_critique`) | Returns verdict (`PASS`/`FAIL_REJECT_RETRY`/`FAIL_ESCALATE`) |
| `WorkerCell` (`agents/reasoning.py:613`) | Executes one plan step inside a sandbox; a step's declared `subtasks` ride `Agent.delegate` (#402) | `WorkerCell.handle()` (`src/paa/agents/reasoning.py:677`) | `Sandbox` backend, `SandboxSpec`, `Agent.delegate` → `mediate_delegation` | Orchestrator (`_execute_steps`) | Runs sandboxed process; returns patch/stdout; produces delegations |
| `WorkerCell` (`agents/reasoning.py:443`) | Executes one plan step inside a sandbox | `WorkerCell.handle()` (`src/paa/agents/reasoning.py:602`) | `Sandbox` backend, `SandboxSpec` | Orchestrator (`_execute_steps`) | Runs sandboxed process; returns patch/stdout |
| `PlannerContextBuilder` / `WorkerContextBuilder` (`agents/context_agents.py:457`, `:506`) | Build context packets (planner: all domains, dispatched at hydrate; worker: narrative blocked, registered but never dispatched by the execute stage — a worker gets its step only) | `.handle()` | `Database`, vector, graph, embedder, `BoundedContextGatherer` | Orchestrator (`_hydrate`) for the planner builder; the worker builder is delegation-addressable only | Read-only fetches; no writes |
| `BoundedContextGatherer` (`context/gatherer.py`) | Enforces hard token ceiling on context packet | `compile()` | `TokenBudget`, `CharEstimator` | Context builders | Pure computation; no persistence |
| `EscalatingModelRouter` (`models/router.py:179`) | Local-first routing with explicit, logged escalation to frontier | `complete()` / `complete_structured()` | Local provider, optional frontier provider, `LedgerStore` | `RouterModelAdapter` (via agents) | Writes `MODEL_ESCALATED` ledger event before frontier call |
| `RouterModelAdapter` (`src/paa/runtime.py:181`) | Bridges agents' `ModelLike` protocol to the escalation router | `complete_structured()` (`src/paa/runtime.py:210`) | `EscalatingModelRouter` | All reasoning agents | No persistence (router logs escalations) |
| `RecoveryEngine` (`ledger/recovery.py:1145`) | Post-crash boot sweep: replay, reconcile workspace, re-queue | `RecoveryEngine.boot_sweep()` (`recovery.py:1297`) | `LedgerStore`, `Database`, optional `WorkspaceSnapshotter`, optional queue requeuer | `ChiefOrchestrator.boot()` (`src/paa/agents/orchestrator.py:1418`) | Writes `RECOVERY_REPLAY_COMPLETED`/`STATE_ROLLBACK_TRIGGERED`/`TASK_ABANDONED` events; restores workspace |
| `Daemon` (`daemon.py:66`) | Background loops: dispatch, ingestion, maintenance | `Daemon.start()` (`daemon.py:108`) | `Runtime`, `MemoryCreator`, `DecaySweeper` | `paa serve` (`cli/main.py:1257-1329`) | Claims queue messages; runs decay sweep; ingests signals |
| `MemoryCreator` (`memory/creator.py`) | Ingests unprocessed signals into hot-serving facts | `MemoryCreator.run_batch()` | `Database`, `FactRepository` | Daemon ingestion loop | Writes entities/facts |
| `DecaySweeper` (`memory/decay.py`) | Evicts stale facts via `C(t)=C₀·e⁻ˡᵃᵐᵇᵈᵃ·t` | `DecaySweeper.sweep()` | `Database`, `DomainPolicy` | Daemon maintenance loop | Deletes/archives stale fact rows |
| `DeterministicValidationEngine` (`validation/engine.py:192`) | Binary PASS/FAIL: schema → AST → patch → drift → tests | `validate()` (`validation/engine.py:215`) | `AstSecurityScanner`, `SchemaValidator`, `UnifiedDiffValidator`, `WorkspaceSnapshot`, optional `PytestRunner`/`Sandbox` | `CriticValidatorAdapter` (`runtime.py:116`) | Runs tests in sandbox (only check that executes code) |
| `CoderAgent` (`coder/agent.py:85`) | Tool-using loop over the runtime | `CoderAgent.build()` (`coder/agent.py:120`) | `Runtime`, `AgentLoop`, `RouterToolCallingModel`, `ToolPermissionPolicy`, `HookRegistry`, `Session` | `paa agent` CLI (`cli/coder.py`) | Submits/runs tasks via runtime tools; writes session transcripts |
| `AgentLoop` (`coder/loop.py:161`) | think → act → observe under permissions & hooks | `AgentLoop.run()` (`coder/loop.py:202`) | `ToolCallingModel`, `ToolPermissionPolicy`, `HookRegistry`, `Session` | `CoderAgent.ask()` | Records turns; calls tools; mutates session transcript |
| `SignalRepository` (`storage/coldlake/signals.py:144`) | Raw signal intake; idempotent on (channel, external_id); CAS offload | `SignalRepository.record()` (`signals.py:173`) | `Database`, `ContentAddressedStore` | API (`/signals`), daemon ingestion | Writes `cold_lake_signals`; offloads blobs to CAS |
| `ContentAddressedStore` (`storage/coldlake/cas.py:147`) | Content-addressed, zstd-compressed blob store | `put()` / `get()` | `zstandard`, filesystem | `SignalRepository`, `copy_file_into` | Writes blobs under `cold_lake/blobs/<sha2>/<sha>.zst` |

## 3. Verified call chains

### Chain A: Task submission and execution (the main path)

```
CLI `paa submit` (cli/main.py:244)
  → Runtime.submit() (runtime.py:737)
    → ChiefOrchestrator.submit() (src/paa/agents/orchestrator.py:454)
      → LedgerStore.append(TASK_REQUESTED) (ledger/store.py:145)
      → LedgerStore.append(TASK_QUEUED)
      → queue.enqueue(StreamName.ORCHESTRATOR_CORE) (src/paa/agents/orchestrator.py:399)
CLI `paa run <id>` / daemon dispatch / API `?run=true`
  → Runtime.run() (runtime.py:883)
    → ChiefOrchestrator.run() (src/paa/agents/orchestrator.py:808)
      → project(ledger, cid) (ledger/replay.py:607)
  → Runtime.run() (runtime.py:858)
    → ChiefOrchestrator.run() (src/paa/agents/orchestrator.py:582)
      → project(ledger, cid) (ledger/replay.py:698)
      → _hydrate → context builder (context_agents.py:457)
      → _plan → planner (reasoning.py:109)
      → _check_policy → policy agent (policy.py:256)
      → _execute_steps: per step
        → EXECUTION_STARTED (ledger)
        → WorkerCell.handle → sandbox.run (reasoning.py:677)
        → CriticReviewer.handle → validation engine (validation/engine.py:208)
        → EXECUTION_COMPLETED / VALIDATION_FAILED (ledger)
      → _commit → MUTATION_COMMITTED (ledger)
```

### Chain B: Model call with escalation

```
Agent.handle (reasoning.py)
  → RouterModelAdapter.complete_structured (runtime.py:208)
    → EscalatingModelRouter.complete_structured (router.py:521)
      → evaluate(modality, permission_mode) (router.py:447)
        → local provider first
        → on StructuredOutputError / ModelUnavailableError → escalate
          → _record_escalation → LedgerStore.append(MODEL_ESCALATED) BEFORE frontier call (router.py:703)
          → frontier provider
```

### Chain C: Signal ingestion → memory creation

```
API POST /signals (api/app.py:172)
  → SignalRepository.record() (signals.py:173)
    → cold_lake_signals row (+ CAS blob if oversized)
Daemon ingestion loop (daemon.py:282)
  → MemoryCreator.run_batch() (memory/creator.py)
    → claim_unprocessed signals
    → FactRepository.add_fact / upsert_entity (memory/facts.py:844, :373)
      → hot_serving_active_facts / hot_serving_entity_index
```

### Chain D: Crash recovery (boot sweep)

```
paa recover / Daemon.start → Runtime.boot_recovery()
  → ChiefOrchestrator.boot() (src/paa/agents/orchestrator.py:1577)
    → RecoveryEngine.boot_sweep() (recovery.py:1297)
      → verify_all_chains() (store.py:349)
      → open_correlations() (store.py:278)  — from head projection, not queue
      → per lineage: project() (ledger/replay.py:603)
        → if AWAITING_HUMAN → PARKED_HUMAN (never auto-clear)
        → if attempts >= max → TASK_ABANDONED
        → _reconcile_workspace: manifest vs disk; drift → restore + STATE_ROLLBACK_TRIGGERED
        → _requeue → queue.enqueue
        → RECOVERY_REPLAY_COMPLETED audit event
```

### Chain E: Coder agent tool call

```
paa agent "prompt" (cli/coder.py:113)
  → CoderAgent.build() (coder/agent.py:115) → Runtime.build()
    → AgentLoop.run() (loop.py:142)
      → RouterToolCallingModel.propose() (model_adapter.py:161)
        → EscalatingModelRouter.complete_structured (router.py:274)
      → for each tool call:
        → HookRegistry.fire(PRE_TOOL_USE) (hooks.py:98)
        → ToolPermissionPolicy.evaluate() (permissions.py:220)
        → confirm callback on ASK (loop.py:231)
        → tool.run() → build_runtime_tools tool (runtime_tools.py)
          → e.g. submit_task → Runtime.submit() (runtime.py:737)
          → e.g. run_task → Runtime.run() (runtime.py:858)
          → e.g. submit_task → Runtime.submit() (runtime.py:737)
          → e.g. run_task → Runtime.run() (runtime.py:858)
        → HookRegistry.fire(POST_TOOL_USE)
```

## 4. Data-dependency relationships

| Data | Produced by | Consumed by | Persisted where | Derived or durable? |
|---|---|---|---|---|
| Ledger events | Orchestrator, recovery, router (escalation) | Replay, recovery, API `/ledger/{id}`, CLI `paa ledger` | `system_state_ledger` (SQLite) | Durable (source of truth) |
| Task projection | `project()` (replay.py) | Orchestrator `run`, API task status, CLI `paa status` | Derived (recomputed from ledger) | Derived |
| Context packet | Context builders | Planner | Not persisted (rebuilt per hydrate) | Derived |
| Plan steps | StrategicPlanner | Orchestrator `_execute_steps` | In ledger payload (PLAN_COMPILED) | Durable (via ledger) |
| Worker output (patch/stdout) | WorkerCell (sandbox) | Critic, orchestrator | Not persisted unless committed | Ephemeral |
| Validation report | DeterministicValidationEngine | Critic | In ledger payload (CRITIQUE_CONCLUDED) | Durable (via ledger) |
| Entities/facts | MemoryCreator | Context gatherer, planner | `hot_serving_entity_index`, `hot_serving_active_facts` | Durable (hot serving) |
| Vectors | Embedder + MemoryCreator | Context gatherer (semantic search) | Vector store (Qdrant/numpy) | Derived (rebuildable from facts) |
| Graph edges | MemoryCreator | Context gatherer (graph hops) | Graph store (Kuzu/SQLite CTE) | Derived |
| Queue messages | Orchestrator submit, recovery requeue | Daemon dispatch loop | `queue_messages` (SQLite) or Redis | Durable (SQLite) / volatile (Redis) |
| Recovery marks | RecoveryEngine.checkpoint | RecoveryEngine `_reconcile_workspace` | `hot_serving_recovery_marks` | Durable |
| Session transcript | AgentLoop / Session | Coder agent | JSONL under `PAA_HOME/sessions` | Durable |

## 5. Relationship rules observed in this codebase

- **Ledger before side effect:** Every pipeline stage writes its event (via
  the host's `emit`) before calling the agent or doing the work
  (`src/paa/pipelines/builtin.py:1010`–`1322`).
- **No model in control path:** `PolicyRiskAgent` has no provider dependency
  (`policy.py:7`); routing/gating are pure Python.
- **Orchestrator mediates all delegation:** Agents call `self.delegate()` which
  routes through `ChiefOrchestrator.mediate_delegation` (`agents/base.py:373`,
  `src/paa/pipelines/builtin.py:1140`); the `DelegationGraph` enforces depth/cycle/node
  bounds (`delegation.py:87`). `WorkerCell` is the wired pipeline's producer: a
  step's declared `subtasks` each ride that door before the step's own sandbox
  command (`agents/reasoning.py:699`, issue #402).
- **Storage substrates degrade, never raise:** `_try_vector/_try_graph/_try_queue`
  catch all exceptions and return `None` with a warning (`runtime.py:1653-1678`).
- **Sandbox probe is bounded at 40s:** `_acquire_sandbox` uses
  `asyncio.wait_for(..., timeout=_SANDBOX_PROBE_BOUND_SECONDS)` then falls
  back to subprocess (`runtime.py:1935`).
- **API is an edge layer only:** `create_app` parses/validates and delegates to
  `Runtime`; it holds no application state and makes no model calls
  (`api/app.py:60`).
- **Everything is injected:** `Runtime.build` accepts `model_adapter`,
  `model_router` overrides; agents take their collaborators in constructors
  (`runtime.py:1446`).

## 6. What would break if changed or removed

| Change | Likely blast radius |
|---|---|
| Change `EventType` vocabulary | Must also touch `replay.py::_PHASE_MAP`, `store.py` (`TERMINAL_EVENTS` in `_update_head`), and `orchestrator.py` emitters (`AGENTS.md:88`) |
| Remove `LedgerStore.append` idempotency | Retries would duplicate events; breaks at-least-once → effectively-once (`src/paa/ledger/events.py:104`) |
| Change `canonical_json` serialization | Breaks the hash chain; all existing `event_hash` values invalid (data migration) (`src/paa/ledger/events.py:41`) |
| Remove `Database` single write lock | Concurrent appends could collide on `uq_ledger_version` (`ledger/store.py:12`) |
| Make policy model-driven | Violates the "no model in control path / security loop" guarantee (`policy.py:7`) |
| Remove sandbox from WorkerCell | Worker would execute on host; loses containment (reasoning.py:557) |
| Delete `system_state_correlation_head` | Recovery would have to scan the full ledger instead of open lineages (`ledger/store.py:379`) |
| Change `TERMINAL_EVENTS` | Recovery sweep would either re-process finished tasks or abandon in-flight ones (`core/types.py:273`) |

## 7. Related documents

- [`architecture/overview.md`](overview.md) — design patterns and the ledger-is-truth invariant.
- [`architecture/repository-map.md`](repository-map.md) — directory and module map.
- [`modules/ledger.md`](../modules/ledger.md) — ledger deep dive.
- [`modules/agents.md`](../modules/agents.md) — agent hierarchy deep dive.
- [`modules/storage.md`](../modules/storage.md) — storage substrates deep dive.
- [`flows/workflow-01-submit-and-run.md`](../flows/workflow-01-submit-and-run.md) — traced main-path execution.
