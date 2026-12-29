# API reference

PAA exposes a single HTTP surface: the **FastAPI ingestion API**, loopback-only
on `127.0.0.1:8787`. It is a type-safe parser and validator edge only — it
holds no application state, makes no model calls, and writes directly to neither
operational tables nor the ledger; a request becomes either a ledger event (via
the orchestrator) or a cold-lake row (via the signal repository) (`api/app.py:8`).

The app is built by `create_app(runtime)` (`src/paa/api/app.py:125`) and imported
lazily (FastAPI is imported inside the function) so the package imports on a
minimal install.

## Base configuration

| Setting | Source | Default |
|---|---|---|
| Bind host | `Settings.api_host` / `--host` flag | `127.0.0.1` (loopback enforced by validator unless `PAA_ALLOW_NON_LOOPBACK=1`) |
| Bind port | `Settings.api_port` / `--port` flag | `8787` |

`api_host` validator: `config.py:1665` (`_enforce_loopback`).

## Endpoints

### `GET /health`
**Handler:** `api/app.py:151`
**Response:** `HealthResponse` (`api/schemas.py:195`)
```json
{
  "status": "ok",
  "version": "<__version__>",
  "backends": {
    "vector": "<type name or null>",
    "graph": "<type name or null>",
    "queue": "<type name or null>",
    "model_router": "<type name or null>"
  },
  "open_tasks": <int>
}
```
`open_tasks` = `len(await runtime.ledger.open_correlations(limit=10_000))`.

### `POST /tasks`
**Request:** `TaskRequestBody` (`api/schemas.py:61`)
```json
{
  "goal": "string (min 1)",
  "modality": "SIMPLE|STANDARD|COMPLEX|MAX | null",
  "required_slots": ["string", ...] | null,
  "workspace_path": "string | null",
  "target_agent": "string | null",
  "run": false,
  "pending_approval": false
}
```
**Behavior:**
1. Calls `_admit(runtime, essential=False)`; if the queue is deep (SHEDDING),
   returns **HTTP 429** "runtime under backpressure; retry shortly"
   (`api/app.py:538`).
2. `runtime.submit(goal, modality, required_slots, workspace_path,
   target_agent)` → writes `TASK_REQUESTED` + `TASK_QUEUED`, enqueues to the
   queue, returns `correlation_id` (`src/paa/runtime.py:704`, `src/paa/agents/orchestrator.py:430`).
3. If `body.run` is true: `runtime.run(cid)` drives to terminal; returns
   `queued=False` and the final phase. Otherwise returns `queued=True`,
   `phase="QUEUED"`.
4. `pending_approval: true` (the #306 chat task-tools door's posture) parks
   the task inside submit — the `AWAITING_HUMAN_ATTESTATION` row lands
   **before the queue leg** and no queue message is minted, so an ambient
   daemon (`paa serve`) can never claim and auto-execute it; the response is
   `phase="AWAITING_HUMAN"`, `queued=false`, and the gate route
   (`POST /tasks/{id}/gate`) is the one door back into flight.
   `run=true` + `pending_approval=true` is refused **422 before submit**, so
   the combination leaves zero trace.

**Response:** `TaskSubmitResponse` (`api/schemas.py:83`)
```json
{ "correlation_id": "uuid", "phase": "QUEUED|<final phase>", "queued": bool }
```

### `GET /tasks/{correlation_id}`
**Response:** `TaskStatusResponse` (`api/schemas.py:95`)
```json
{
  "correlation_id": "uuid",
  "phase": "CREATED|QUEUED|...|COMMITTED|...",
  "modality": "STANDARD|...",
  "plan_steps": <int>,
  "completed_steps": [int, ...],
  "current_step_index": <int>,
  "attempts": <int>,
  "tokens_consumed": <int>,
  "awaiting_reason": "string | null",
  "policy_reason": "string | null",
  "errors": [ {...} ],
  "is_terminal": bool
}
```
**Behavior:** `runtime.ledger.head(cid)` → 404 if None; `runtime.project(cid)`
for the projection. Invalid UUID → 400.

### `GET /tasks` and `GET /gates`
Bearer token required. Unlike the by-id reads, these enumerate every open
task and its goal, so they require the token (deliberate; see the inline note
at `api/app.py:241`).
**Handler:** `api/app.py:243` (`list_tasks`), `api/app.py:275` (`list_gates`)
**Query parameters:** `GET /tasks` — `phase` (a `TaskPhase` value; unknown → 422),
`requester` (the mandate's asserted requester id), `limit` 1-500 (default 100).
`GET /gates` — `limit` 1-500 (default 100).
**Response:** list of `TaskSummaryView` (`api/schemas.py:111`) for `/tasks`, list of
`OpenGateView` (`api/schemas.py:118`) for `/gates` — both read models live in
`api/listing.py` (`list_open_tasks`, `list_open_gates`).
`GET /tasks` lists non-terminal tasks, newest first. `GET /gates` lists
unanswered human gates with role, question and age, longest-waiting first; the
question is read from the attestation event's own payload (`question`, falling
back to `reason`), so gates opened through the pipeline-package path surface
their text too.

### `POST /tasks/{correlation_id}/gate`
**Request:** `GateRequest` (`api/schemas.py:126`) `{ "approved": bool, "note": "string|null", "approver": {"kind", "id"} }` (approver required; asserted, not authenticated)
**Behavior:** `runtime.orchestrator.clear_human_gate(cid, approved, note, approver)`.
409 if the task is not awaiting human attestation (`PaaError`). Returns the
updated task status.

Only an external caller reaches this; nothing in the automated path can clear
its own gate (`src/paa/agents/orchestrator.py:708`).

### `POST /tasks/{correlation_id}/correction`
**Body:** `{ "correction": "string" }` (arbitrary dict; reads `.get("correction", "")`)
**Behavior:** `runtime.orchestrator.record_correction(cid, correction)` → writes
`USER_CORRECTION` event — the reflection engine's friction signal. Returns 202
`{"status": "recorded"}`.

### `POST /tasks/{correlation_id}/message`
**Body:** `{ "target": "planner"|"executor", "content": "string (min 1, max 4000)" }`
**Behavior:** writes a `TASK_STEERING_MESSAGE` ledger event on the task's
lineage (`agent_role` = the target, the message's ordinal on the `attempt`
slot, so every message lands as its own row). Deliberately **not**
`USER_CORRECTION` — that type is the self-improvement loop's friction signal,
and steering guidance is not friction. Returns 200 with `recorded: true`; the row is the whole effect — nothing injects it into a live prompt. A suppressed append answers 409, never a false `recorded: true`.

### `POST /threads/{thread_id}/swap`
**Body:** `{ "to_harness": "string (max 100)", "reason": "string|null (max 500; journalled on the swap row)" }`
**Behavior:** swaps the thread's `default_harness`, journaling one
`THREAD_HARNESS_SWAPPED` row per swap (a per-swap ordinal keeps repeat swaps
distinct under the journal's idempotency key). Refuses **409** a closed
thread and a thread with no segments — the same refusals the engine's swap
verb makes. Returns `{thread_id, from_harness, to_harness}`.

### `GET /ledger/{correlation_id}`
**Response:** list of `LedgerEventView` (`api/schemas.py:192`)
```json
[
  { "sequence_id": int|null, "state_version": int|null, "event_type": "string",
    "agent_role": "string|null", "recorded_at": "iso", "payload": {...} }
]
```
**Behavior:** `runtime.ledger.read_correlation(cid)`; 404 if empty. This is the
explainability endpoint — walk the causal chain backwards via `causation_id`.

### `POST /signals`
**Request:** `SignalRequest` (`api/schemas.py:144`)
```json
{ "channel": "string (min 1)", "payload": {...}, "external_id": "string|null" }
```
**Response:** `SignalResponse` (`api/schemas.py:152`)
```json
{ "channel": "string (min 1)", "payload": {...}, "external_id": "string|null" }
```
```json
{ "signal_id": "uuid", "channel": "string", "duplicate": bool }
```
**Behavior:**
1. `_admit(runtime, essential=False)` → 429 under backpressure.
2. Builds `SignalRepository` over `runtime.db` + cold-lake CAS
   (`_signal_repo`, `api/app.py:583`); 503 if cold lake not configured.
3. `repo.record(channel, payload, external_id)` → idempotent insert that
   reports insert-winner vs incumbent atomically
   (`SignalRecordResult.created`).
4. `duplicate` is `not created` (`api/app.py:380`) — exactly one racing
   redelivery of one `(channel, external_id)` answers `false`, even with
   both requests in flight before either writes (#292).

## Request/response schemas (pydantic)

Defined in `src/paa/api/schemas.py` (plain pydantic, importable without
FastAPI):

| Schema | Fields | File |
|---|---|---|
| `TaskRequestBody` | goal, modality?, required_slots?, workspace_path?, target_agent?, run (bool, default false) | `schemas.py:53` |
| `TaskSubmitResponse` | correlation_id, phase, queued | `schemas.py:69` |
| `TaskStatusResponse` | correlation_id, phase, modality, plan_steps, completed_steps, current_step_index, attempts, tokens_consumed, awaiting_reason?, policy_reason?, errors[], is_terminal | `schemas.py:83` |
| `TaskSummaryView` | correlation_id, phase, goal, requester? | `schemas.py:105` |
| `OpenGateView` | correlation_id, role, question, asked_at, age_seconds | `schemas.py:112` |
| `GateRequest` | approved, note? | `schemas.py:90` |
| `SignalRequest` | channel, payload, external_id? | `schemas.py:144` |
| `SignalResponse` | signal_id, channel, duplicate | `schemas.py:144` |
| `LedgerEventView` | sequence_id?, state_version?, event_type, agent_role?, recorded_at, payload | `schemas.py:192` |
| `HealthResponse` | status, version, backends{}, open_tasks | `schemas.py:181` |
| `TaskRequestBody` | goal, modality?, required_slots?, workspace_path?, target_agent?, run (bool, default false), pending_approval (bool, default false) | `schemas.py:52` |
| `ThreadSwapRequest` / `ThreadSwapResponse` | to_harness (+reason?); thread_id, from_harness, to_harness (#306) | `schemas.py:216` |
| `TaskMessageRequest` / `TaskMessageResponse` | target (planner\|executor), content; correlation_id, target, recorded (#306) | `schemas.py:215` |

## Error responses

| Status | Condition | Source |
|---|---|---|
| 400 | Invalid correlation_id UUID | `_parse_uuid` (`api/app.py:608`) |
| 404 | No such task (head is None / no events) | `task_status` (`api/app.py:281`), `ledger` (`api/app.py:368`) |
| 409 | Task not awaiting human gate | `clear_gate` (`api/app.py:302`) |
| 429 | Queue under backpressure (SHEDDING) | `_admit` (`api/app.py:562`) |
| 503 | Cold lake not configured | `ingest_signal` (`api/app.py:443`) |

Backpressure: essential control-plane traffic is always admitted; only
discretionary ingestion (`/tasks` without `run`? actually all task submission and signals)
is shed when depth ≥ `shed_load_depth` (`api/app.py:533`, `backpressure.py:115`).
| 409 | Task not awaiting human gate; closed/segmentless thread swap | `clear_gate` (`api/app.py:302`), `swap_thread_harness` (`api/app.py:772`) |

Backpressure: essential control-plane traffic is always admitted; only
discretionary ingestion (`/tasks` without `run`? actually all task submission and signals)

## Authentication / authorization

None. The API is single-user, loopback-only. Access control is enforced by
`Settings.api_host` loopback validation (`config.py:1665`) and the network
topology (Docker publishes no host ports; only the ingestion API on
`127.0.0.1:8787`, `AGENTS.md:132`).

## Verification status

- All nine endpoints are implemented with handlers in `api/app.py`.
- All documented endpoints are implemented with handlers in `api/app.py`
  (the #306 chat task-tools routes among them).
- `create_app` is tested via `tests/api/` (27 tests per README).
- The API does not implement pagination, rate limiting beyond backpressure, or
  API keys — these are absent by design (single-user, loopback).

## Related documents

- [`interfaces/integrations-and-communication.md`](integrations-and-communication.md) — external integrations and model providers.
- [`backend/request-lifecycle.md`](../backend/request-lifecycle.md) — what happens after `POST /tasks`.
- [`operations/configuration-and-environment.md`](../operations/configuration-and-environment.md) — `PAA_API_*` settings.
- [`modules/cli.md`](../modules/cli.md) — the CLI surface (the other entry point).
