# Module: Agents (`src/paa/agents/`)

## Module identity

- **Name:** Agents (agent hierarchy + message protocol)
- **Path:** `src/paa/agents/`
- **Main responsibility:** The typed agent message protocol, the Chief Orchestrator task lifecycle, the reasoning agents (planner/critic/router/worker), the deterministic policy gate, the context builders, and the delegation safety graph.
- **Architectural layer:** Control / business logic
- **Entrypoints:** `ChiefOrchestrator.run()`, `ChiefOrchestrator.submit()`, `Agent.run()`, `Agent.delegate()`
- **Public interfaces:** `Agent`, `AgentContext`, `AgentMessage`, `AgentResult`, `MessageType`, `RiskLevel` (`base.py`); `ChiefOrchestrator`, `TaskRequest`, `TaskOutcome` (`orchestrator.py`); `ModelLike`, `StrategicPlanner`, `CriticReviewer`, `TaskRouter`, `WorkerCell` (`reasoning.py`); `PolicyRiskAgent`, `PolicyVerdict` (`policy.py`); `DelegationEdge`, `DelegationGraph`, `DelegationRegistry` (`delegation.py`); `PlannerContextBuilder`, `WorkerContextBuilder`, `QueryExpander` (`context_agents.py`)
- **Other modules that depend on it:** `runtime.py` (builds all agents), `api/app.py` (via Runtime), `daemon.py` (via Runtime.run), `cli/` (via Runtime), `coder/` (indirectly via Runtime)

## Purpose and responsibilities

Agents exchange typed messages rather than prose (RFC §13). The base class owns
cross-cutting concerns — permission checks, budget accounting, timing, ledger
emission — so no agent can skip them (`src/paa/agents/base.py:298`).

The Chief Orchestrator owns the task lifecycle: hydrate → plan → policy →
execute → commit, writing a ledger event before every side effect
(`src/paa/agents/orchestrator.py:9`).

No generative reasoning in the control path: routing/gating are Python, never a
model (`src/paa/agents/orchestrator.py:9`, `policy.py:7`).

## Internal implementation

### `base.py` — foundation
- `Agent` ABC: `handle(message, ctx)` abstract; `run()` applies permission
  checks, expiry, timing, budget, exception→structured-failure conversion
  (`agents/base.py:335`).
- `AgentContext`: correlation/session/task ids, modality, permission mode,
  recursion depth, token budget; `spend()` raises `BudgetExceededError` on
  overspend (`agents/base.py:254`); `child()` halves token budget per depth
- `AgentMessage`: frozen typed envelope with `MessageType` intent
- `AgentResult`: ok, value, error, tokens_consumed, latency_ms, model_used,
  escalated, confidence (`agents/base.py:181`).
- `Agent.delegate(target, intent, payload, ctx)` routes through the
  orchestrator's `DelegationRegistry` — never peer-to-peer (`agents/base.py:373`).

### `orchestrator.py` — Chief Orchestrator
`run(cid)` projects the lineage; if terminal, returns immediately
(`src/paa/agents/orchestrator.py:428`). Phases:
  `AWAITING_HUMAN_ATTESTATION` if density insufficient (`src/paa/pipelines/builtin.py:1107`).
  (`src/paa/pipelines/builtin.py:1230`); validates `max_plan_nodes()`
- `_hydrate` (`src/paa/pipelines/builtin.py:1177`) — context builder; parks on
- `_plan` (`src/paa/pipelines/builtin.py:1253`) — planner; SIMPLE bypasses model
  (`src/paa/pipelines/builtin.py:778`).
- `_check_policy` (`src/paa/pipelines/builtin.py:792`) — policy agent; blocked → `POLICY_BLOCKED`/
  `SECURITY_VIOLATION`; human gate → `AWAITING_HUMAN_ATTESTATION`; else
  `POLICY_CLEARED` (`src/paa/pipelines/builtin.py:959`).
- `_execute_steps` (`src/paa/pipelines/builtin.py:1287`) — per step: `EXECUTION_STARTED` → worker → critic
  → `EXECUTION_COMPLETED`/`VALIDATION_FAILED`; retry up to `max_step_retries`
  (default 2, `src/paa/agents/orchestrator.py:200`). The worker runs an unnamed
  step; a step naming an agent dispatches through the host's delegation
  mediation (`call_step_agent`, `src/paa/pipelines/builtin.py:622`).
  (default 2, `src/paa/agents/orchestrator.py:200`).
- `commit` (`src/paa/pipelines/builtin.py:977`) — `MUTATION_COMMITTED` (terminal).

`mediate_delegation()` (`src/paa/agents/orchestrator.py:1035`) enforces delegation graph bounds. `clear_human_gate()` (`src/paa/agents/orchestrator.py:1446`) — only external callers clear gates. `boot()` (`src/paa/agents/orchestrator.py:1663`) runs
recovery.

### `reasoning.py` — planner, critic, router, worker
- `ModelLike` protocol (`reasoning.py:47`): `complete_structured(prompt,
  schema)` — the narrow model seam agents depend on.
- `StrategicPlanner` (`:109`) — compiles goal+context into steps; deterministic
  fallback when no model; `_normalise` preserves passthrough keys
  (`:243`) — a security requirement (dangerous `command`/`required_permissions`
  must reach policy + sandbox).
- `CriticReviewer` (`:291`) — deterministic validation first, model second;
  model can only downgrade (`:353`).
- `TaskRouter` (`:424`) — optional; `should_route()` bypasses when a target
  agent is named or <3 eligible agents (`:459`, ADR-0011).
- `WorkerCell` (`:541`) — runs one step in a sandbox; `required_permissions =
  (SANDBOX_RUN,)` (`:582`); returns patch/stdout, never applies its own patch.
  It is also the wired pipeline's delegation producer (#402): a step's
  declared `subtasks` (`{"agent": ..., "goal": ...}`) each ride
  `Agent.delegate` before the step's own sandbox command
  (`_delegate_subtasks`, `:699`), so the manifest capability checks, the
  budget reservation and the recursion guard run for a step that named no
  agent up front; a refused or failed subtask is the step's own failure,
  and a step without `subtasks` never enters the path. The declaration
  source is the planner itself — `_PLAN_SCHEMA` declares `subtasks` (at
  most 3, each an `agent` and a short imperative `goal`) and the prompt
  asks for them; live for COMPLEX/MAX runs, whose recursion ceilings
  admit the depth-2 child a STANDARD step's declaration would mint.

### `policy.py` — PolicyRiskAgent
Deterministic risk gate, **no model consulted** (`policy.py:7`). Checks:
permissions (:218), LOCKDOWN network (`:202`), irreversible ops under SAFE
(`:343`, `_IRREVERSIBLE_PATTERNS` at `:43`), paths (`:428`), operator rules
from DB (:243), anti-goals (cosine ≥0.82 or phrase match, `:270`). Risk score
[0,1]; `_needs_gate()` (`:318`) decides human-gate need by mode.

### `delegation.py` — Delegation graph
`DelegationGraph` per correlation enforces depth, cycle (iterative DFS
`would_cycle`, `:62`), and node bounds (`max_plan_nodes()`); `propose()` raises
`RecursionGuardError` on breach (`:87`); `release()` removes completed edges
(`:123`). `DelegationRegistry` holds graphs keyed by correlation (`:140`).

### `context_agents.py` — context builders
`PlannerContextBuilder` (`:457`) — all domains, dispatched at hydrate;
`WorkerContextBuilder` (`:506`) — drops narrative domains, fails on vacant
slots (`hydration_required`, `:551`), dispatched by the built-in pipeline
before each execution step (`builtin.py:1338`). Both use
`BoundedContextGatherer` + `QueryExpander`.

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `ChiefOrchestrator.submit(request)` | `TaskRequest` | `CorrelationId` | writes `TASK_REQUESTED`/`TASK_QUEUED`; enqueues |
| `ChiefOrchestrator.run(cid)` | correlation id | `TaskOutcome` | writes phase events; may run sandbox |
| `Agent.run(message, ctx)` | `AgentMessage`, `AgentContext` | `AgentResult` | permission check; token spend |
| `CodingSpecialist.handle(message, ctx)` | delegation {goal} | `AgentResult` {text, tool_calls, tool_results} | executes proposed calls through the coder gate order |
| `PolicyRiskAgent.handle(message, ctx)` | plan + goal | `PolicyVerdict` dict | reads DB rules + vectors |
| `WorkerCell.handle(message, ctx)` | step (+ `context_packet`) | `AgentResult` {patch, stdout} | runs sandboxed process |
| `WorkerCell.handle(message, ctx)` | step (may declare `subtasks`) | `AgentResult` {patch, stdout} | runs sandboxed process; produces the declared delegations through the mediator |
| `StrategicPlanner.handle(message, ctx)` | goal + context | plan dict | model call (or deterministic) |

## Dependencies and connections

| Component | Relationship | Why | Source |
|---|---|---|---|
| `ChiefOrchestrator` → all agents | calls `agent.run(message, ctx)` | Drive lifecycle phases | `src/paa/pipelines/builtin.py:892`, `:1221`, `:1278`, `:1372`, `:1461`, `:1519` |
| `WorkerCell` → mediator | `delegate()` for declared subtasks | The producer that makes the machinery reachable from a wired run (#402) | `reasoning.py:699` |
| `Agent` → `DelegationRegistry` | `delegate()` | Orchestrator owns delegation graph | `agents/base.py:430`, `src/paa/agents/orchestrator.py:1035` |
| `Reasoning agents` → `ModelLike` | `complete_structured()` | Model seam | `reasoning.py:101`, `:246`, `:313` |
| `RouterModelAdapter` | wraps `EscalatingModelRouter` | Bridge `ModelLike` → router | `src/paa/runtime.py:181` |
| `PolicyRiskAgent` → `Database` | `fetch_all(hot_serving_policy_rules)` | Operator rules | `policy.py:273` |
| `Context builders` → `Database`/vector/graph | fetch facts/semantic/graph | Build context packet | `context_agents.py:177`, `:277`, `:426` |
| `Runtime.build` | constructs all agents | Composition root | `runtime.py:1465` |

## Runtime behavior

- Initialized by `Runtime.build()` → `_build_agents()` (`runtime.py:2142`).
- Each `Agent.run()` is async, applies cross-cutting guarantees, returns
  `AgentResult`.
- Delegation is mediated, non-blocking at topology level (DAG wait graph).

## Failure behavior

- Missing permissions → `AgentResult.failure` (`PermissionDeniedError`)
- Unexpected exception → structured failure (`agents/base.py:355`).
- Planner schema failure → retries once, then gives up (`reasoning.py:140`).
- Critic deterministic failure → short-circuits, no model call
  (`reasoning.py:323`).
- Policy block → `POLICY_BLOCKED`/`SECURITY_VIOLATION` event; terminal phase
  (`src/paa/pipelines/builtin.py:895-902`).
- Step exhaustion → `PaaError` → `EXECUTION_FAILED` (`src/paa/pipelines/builtin.py:1091`).

## Modification impact

- Changing an agent's `handle()` signature breaks the `Agent` ABC contract
  (`src/paa/agents/base.py:298`).
- Adding a delegation requires `can_delegate = True` and orchestrator
  registration (`agents/base.py:308`, `src/paa/agents/orchestrator.py:231`).
- Changing `TERMINAL_EVENTS` affects recovery scanning (`core/types.py:273`,
  `ledger/store.py:304`).
- Tests: `tests/agents/` (70 tests per README).

## Known gaps

- `src/paa/agents/specialists/` ships the `coding` pilot specialist (`AGENTS.md:330`),
  whose tool_calls are bound to an executor by `Runtime.build` (issue #410).
- Router is optional; when absent, `_classify()` heuristic picks modality
  (`src/paa/agents/orchestrator.py:403`).
- Deterministic planner fallback is crude (splits on conjunctions).

## Related documents

- [`backend/modules-and-services.md`](../backend/modules-and-services.md) — agent internals.
- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — task lifecycle phases.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — agent connections.
- [`modules/ledger.md`](ledger.md) — events agents emit.
- [`modules/models.md`](models.md) — model seam agents use.
- [`modules/sandbox.md`](sandbox.md) — WorkerCell's sandbox.
- [`modules/validation.md`](validation.md) — Critic's validation engine.
