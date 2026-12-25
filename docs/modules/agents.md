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
  (`agents/base.py:265`).
- `AgentMessage`: frozen typed envelope with `MessageType` intent
  (`agents/base.py:111`).
- `AgentResult`: ok, value, error, tokens_consumed, latency_ms, model_used,
  escalated, confidence (`agents/base.py:181`).
- `Agent.delegate(target, intent, payload, ctx)` routes through the
  orchestrator's `DelegationRegistry` — never peer-to-peer (`agents/base.py:373`).

### `orchestrator.py` — Chief Orchestrator
`run(cid)` projects the lineage; if terminal, returns immediately
(`src/paa/agents/orchestrator.py:427`). Phases:
- `_hydrate` (`src/paa/pipelines/builtin.py:883`) — context builder; parks on
  `AWAITING_HUMAN_ATTESTATION` if density insufficient (`src/paa/pipelines/builtin.py:842`).
- `_plan` (`src/paa/pipelines/builtin.py:959`) — planner; SIMPLE bypasses model
  (`src/paa/pipelines/builtin.py:965`); validates `max_plan_nodes()`
  (`src/paa/pipelines/builtin.py:513`).
- `_check_policy` (`src/paa/pipelines/builtin.py:527`) — policy agent; blocked → `POLICY_BLOCKED`/
  `SECURITY_VIOLATION`; human gate → `AWAITING_HUMAN_ATTESTATION`; else
  `POLICY_CLEARED` (`src/paa/pipelines/builtin.py:694`).
- `_execute_steps` (`src/paa/pipelines/builtin.py:993`) — per step: `EXECUTION_STARTED` → worker → critic
  → `EXECUTION_COMPLETED`/`VALIDATION_FAILED`; retry up to `max_step_retries`
  (default 2, `src/paa/agents/orchestrator.py:197`).
- `_commit` (`src/paa/pipelines/builtin.py:702`) — `MUTATION_COMMITTED` (terminal).

`mediate_delegation()` (`src/paa/agents/orchestrator.py:577`) enforces delegation graph bounds. `clear_human_gate()` (`src/paa/agents/orchestrator.py:786`) — only external callers clear gates. `boot()` (`src/paa/agents/orchestrator.py:875`) runs
recovery.

### `reasoning.py` — planner, critic, router, worker
- `ModelLike` protocol (`reasoning.py:26`): `complete_structured(prompt,
  schema)` — the narrow model seam agents depend on.
- `StrategicPlanner` (`:62`) — compiles goal+context into steps; deterministic
  fallback when no model; `_normalise` preserves passthrough keys
  (`:156`) — a security requirement (dangerous `command`/`required_permissions`
  must reach policy + sandbox).
- `CriticReviewer` (`:194`) — deterministic validation first, model second;
  model can only downgrade (`:226`).
- `TaskRouter` (`:323`) — optional; `should_route()` bypasses when a target
  agent is named or <3 eligible agents (`:331`, ADR-0011).
- `WorkerCell` (`:413`) — runs one step in a sandbox; `required_permissions =
  (SANDBOX_RUN,)` (`:437`); returns patch/stdout, never applies its own patch.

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
slots (`hydration_required`, `:551`) — but registered, never dispatched: the
execute stage sends the worker only its step, so no retrieved context packet
reaches a worker. Both use `BoundedContextGatherer` + `QueryExpander`.

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `ChiefOrchestrator.submit(request)` | `TaskRequest` | `CorrelationId` | writes `TASK_REQUESTED`/`TASK_QUEUED`; enqueues |
| `ChiefOrchestrator.run(cid)` | correlation id | `TaskOutcome` | writes phase events; may run sandbox |
| `Agent.run(message, ctx)` | `AgentMessage`, `AgentContext` | `AgentResult` | permission check; token spend |
| `PolicyRiskAgent.handle(message, ctx)` | plan + goal | `PolicyVerdict` dict | reads DB rules + vectors |
| `WorkerCell.handle(message, ctx)` | step | `AgentResult` {patch, stdout} | runs sandboxed process |
| `StrategicPlanner.handle(message, ctx)` | goal + context | plan dict | model call (or deterministic) |

## Dependencies and connections

| Component | Relationship | Why | Source |
|---|---|---|---|
| `ChiefOrchestrator` → all agents | calls `agent.run(message, ctx)` | Drive lifecycle phases | `src/paa/pipelines/builtin.py:627`, `:937`, `:994`, `:1029`, `:1132` |
| `Agent` → `DelegationRegistry` | `delegate()` | Orchestrator owns delegation graph | `agents/base.py:373`, `src/paa/agents/orchestrator.py:577` |
| `Reasoning agents` → `ModelLike` | `complete_structured()` | Model seam | `reasoning.py:101`, `:246`, `:313` |
| `RouterModelAdapter` | wraps `EscalatingModelRouter` | Bridge `ModelLike` → router | `src/paa/runtime.py:179` |
| `PolicyRiskAgent` → `Database` | `fetch_all(hot_serving_policy_rules)` | Operator rules | `policy.py:273` |
| `Context builders` → `Database`/vector/graph | fetch facts/semantic/graph | Build context packet | `context_agents.py:177`, `:277`, `:426` |
| `Runtime.build` | constructs all agents | Composition root | `runtime.py:1975` |

## Runtime behavior

- Initialized by `Runtime.build()` → `_build_agents()` (`runtime.py:1975`).
- Each `Agent.run()` is async, applies cross-cutting guarantees, returns
  `AgentResult`.
- Delegation is mediated, non-blocking at topology level (DAG wait graph).

## Failure behavior

- Missing permissions → `AgentResult.failure` (`PermissionDeniedError`)
  (`agents/base.py:333`).
- Unexpected exception → structured failure (`agents/base.py:355`).
- Planner schema failure → retries once, then gives up (`reasoning.py:93`).
- Critic deterministic failure → short-circuits, no model call
  (`reasoning.py:226`).
- Policy block → `POLICY_BLOCKED`/`SECURITY_VIOLATION` event; terminal phase
  (`src/paa/pipelines/builtin.py:630-637`).
- Step exhaustion → `PaaError` → `EXECUTION_FAILED` (`src/paa/pipelines/builtin.py:826`).

## Modification impact

- Changing an agent's `handle()` signature breaks the `Agent` ABC contract
  (`src/paa/agents/base.py:298`).
- Adding a delegation requires `can_delegate = True` and orchestrator
  registration (`agents/base.py:308`, `src/paa/agents/orchestrator.py:230`).
- Changing `TERMINAL_EVENTS` affects recovery scanning (`core/types.py:273`,
  `ledger/store.py:304`).
- Tests: `tests/agents/` (70 tests per README).

## Known gaps

- `src/paa/agents/specialists/` is an empty package (`AGENTS.md:146`).
- Router is optional; when absent, `_classify()` heuristic picks modality
  (`src/paa/agents/orchestrator.py:398`).
- Deterministic planner fallback is crude (splits on conjunctions).

## Related documents

- [`backend/modules-and-services.md`](../backend/modules-and-services.md) — agent internals.
- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — task lifecycle phases.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — agent connections.
- [`modules/ledger.md`](ledger.md) — events agents emit.
- [`modules/models.md`](models.md) — model seam agents use.
- [`modules/sandbox.md`](sandbox.md) — WorkerCell's sandbox.
- [`modules/validation.md`](validation.md) — Critic's validation engine.
