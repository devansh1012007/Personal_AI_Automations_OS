# Integrations and communication

PAA communicates over five boundaries: (1) the ingestion API (HTTP, loopback),
(2) the model provider layer (local + optional frontier), (3) optional
external substrates (Qdrant, Kuzu, Redis, the S3 object store), and (4) the
stdio MCP server (`paa mcp serve`), which a harness spawns to reach PAA
memory and chat as tools ([mcp-server.md](mcp-server.md)). There is no service mesh, no
message broker beyond the durable SQLite/Redis queue, no webhooks, and no
ingestion bridges (Telegram/email/Slack) yet (`README.md:263`). On the client
side, the fifth boundary is the ACP fronts (`paa acp serve` / `paa acp
client`, ADR-0053), which use the same stdio spawn pattern.

## 1. Model providers (the primary external integration)

### Provider contract
`src/paa/models/base.py` — `ModelProvider` ABC: `complete(request) ->
CompletionResponse`, `healthcheck() -> bool` (must never raise), and
`complete_structured(request, schema)` with validate-and-repair. Providers are
concurrent-safe and hold no per-request state (`models/base.py:855`).

### Provider registry
`src/paa/models/registry.py` — `KNOWN_PROVIDERS` holds ~20 `ProviderSpec` rows:
- **OpenAI family** (`/v1/chat/completions`): openai, groq, openrouter,
  together, deepseek, xai, mistral, fireworks, perplexity, azure; plus local
  lmstudio, llamacpp, vllm, tgwebui, openai_compatible, ollama_openai.
- **Bespoke**: ollama, anthropic, gemini.
- **Echo**: deterministic offline provider (no network).

Each row: `name`, `kind`, `default_model`, `default_base_url`, `api_key_env`
(tuple, tried in order), `default_tier` (LOCAL/FRONTIER), `is_local`, plus
OpenAI-family quirks (chat_path, auth_header, api_version, ...).

### API key sourcing
`ProviderSpec.resolved_api_key()` (`models/registry.py:104`): environment first, then
`.env` via `config.dotenv_value(name)` — **without** writing to `os.environ`.
Provider keys are **not** `Settings` fields; they are named per registry row
(`AGENTS.md:68`). Secret *names* (never values) are stored in config, e.g.
`escalation_api_key_env: "ANTHROPIC_API_KEY"` (`config.py:336`).

### Escalation router
`src/paa/models/router.py` — `EscalatingModelRouter`:
1. Is escalation forbidden by permission mode? (`LOCKDOWN` → raise, never
   escalate.) — checked first.
2. Is modality ≥ `escalate_at_or_above`? (default `COMPLEX`.)
3. Try local; on `ModelUnavailableError` or `StructuredOutputError`, escalate to
   frontier.
- Semaphore caps `max_concurrent_streams` (default 2) — a memory bound, not a
  politeness setting (`router.py:30`).
- Every escalation writes a `MODEL_ESCALATED` ledger event **before** the
  frontier call (`router.py:417`), with `leaves_machine = frontier.tier >=
  FRONTIER`.
- A concurrency semaphore sized from `max_concurrent_streams`.

Default routing: `ModelSettings.local_provider="ollama"`, `local_model=
"qwen2.5:3b-instruct"`, `local_base_url="http://127.0.0.1:11434"`;
`escalation_provider="anthropic"`, `escalation_model="claude-sonnet-5"`,
`escalation_api_key_env="ANTHROPIC_API_KEY"` (`config.py:540`–:626).

### Structured output
Every structured call is validated via `validate_against_schema` (pure-Python
JSON Schema subset) before the caller sees it; up to `max_retries` repair
attempts, then `StructuredOutputError` (`src/paa/models/base.py:1052`). `ModelTurn.tokens` is
always 0 on the `complete_structured` path (`AGENTS.md:160`).

### Providers not used at module scope
No provider is imported at module scope in a core path; `build_provider` does
lazy imports (`models/registry.py:348`). A minimal install boots without any provider
package.

## 2. Optional external substrates

| Substrate | Client | Default | Connection | Configured by |
|---|---|---|---|---|
| Qdrant (vector) | `qdrant-client` | embedded at `qdrant_path` | local path or `qdrant_url` | `StorageSettings.backend_vector`, `qdrant_path/url` |
| Kuzu (graph) | `kuzu` | embedded at `kuzu_path` | local path | `StorageSettings.backend_graph`, `kuzu_path` |
| Redis (queue/lock) | `redis` | — | `redis_url` | `StorageSettings.backend_queue`, `redis_url` |
| S3 (cold lake) | `boto3` | — | `s3_endpoint` | `StorageSettings.backend_coldlake`, `s3_*` |

All are optional extras; factories degrade, never raise, in `auto` mode
(`AGENTS.md:82`). Docker compose publishes **no host ports** for these; only
the ingestion API on `127.0.0.1:8787` (`AGENTS.md:217`).

S3 credentials: `s3_access_key_env` / `s3_secret_key_env` store env-var
**names** (default `PAA_S3_ACCESS_KEY` / `PAA_S3_SECRET_KEY`), never
values (`config.py:111`–`:113`).

## 3. Internal (in-process) communication

### Agent message protocol
`src/paa/agents/base.py` — `AgentMessage` (typed envelope: sender, recipient,
`intent`/`MessageType`, payload, `correlation_id`, `session_id`, `task_id`,
`recursion_depth`, `required_permissions`, `confidence`, `risk_level`).
`AgentResult` (ok, value, error, tokens_consumed, latency_ms, model_used,
escalated, confidence). Agents communicate via typed messages, not prose
(`base.py` module docstring, RFC §13).

### Delegation
`Agent.delegate()` → `ChiefOrchestrator.mediate_delegation()` → target
`Agent.run()`. The orchestrator owns the `DelegationGraph` per correlation and
enforces depth/cycle/node bounds before the callee runs (`delegation.py:87`).
Non-blocking at the topology level: the wait graph is a DAG
(`agents/base.py:25`).

### Orchestrator → agents
The orchestrator sends `CONTEXT_REQUEST`, `PLAN_PROPOSAL`, `POLICY_CHECK`,
`EXECUTION_REQUEST`, `REVIEW_RESULT` messages and reads `AgentResult`
(`src/paa/pipelines/builtin.py:656`–`862`).

## 4. Synchronous vs asynchronous communication

| Boundary | Mode | Durability |
|---|---|---|
| CLI/API → Runtime | async (awaited) | Ledger event before response |
| Orchestrator → agents | async `await agent.run()` | Events per phase |
| Agent → model router | async `complete_structured` | `MODEL_ESCALATED` logged before frontier call |
| Daemon → queue | claim/ack/nack | At-least-once; exactly-once via ledger idempotency |
| Runtime → storage | async DB calls | SQLite WAL transaction |
| Runtime → sandbox | async `sandbox.run()` | `SandboxResult` (total, incl. kills) |

There are no long-polling, streaming, or webhook endpoints. `paa serve` runs
uvicorn over the FastAPI app plus the daemon loops over one shared runtime
(`cli/main.py:630`).

## 5. Timeouts, retries, idempotency

- Model: `request_timeout_seconds=120`, `max_retries=2` (`config.py:352`).
- Structured output: `max_retries` repair attempts per provider (`models/base.py:906`).
- Task step: `max_step_retries=2` per step (`src/paa/agents/orchestrator.py:186`); `EXECUTION_STARTED`
  uses `attempt` + `discriminator="step-N"` for idempotency.
- Queue: `max_delivery_attempts=3`, `visibility_timeout_seconds=300` (`config.py:685`).
- Ledger: idempotency key suppresses duplicate redelivery; `attempt` permits
  genuine retries (`src/paa/ledger/events.py:104`).

## 6. What is NOT integrated (honest gaps)

- No ingestion bridges (Telegram/email/Slack) — CLI/HTTP only (`README.md:263`).
- No webhooks.
- No network service-to-service RPC beyond in-process agent messages; the one
  served RPC surface is the stdio MCP server (`paa mcp serve`), spawned by its
  client rather than listening — see [mcp-server.md](mcp-server.md). Outbound
  is different: the skills MCP client can attach to a remote server over
  streamable HTTP ([ADR-0063](../adr/0063-mcp-streamable-http-transport.md)).
- ACP **is** integrated (this row corrects audit finding F-23-01, which found
  the older "no ACP" claim stale): PAA serves ACP over stdio via `paa acp
  serve` (spawned by an editor; Zed is the reference ACP client) and drives
  external ACP agents as client via `paa acp client -- <agent-cmd>`
  ([ADR-0053](../adr/0053-acp-v1-minimal.md)); skills reach ACP editors
  through the prompt surface plus `@use-skill`, not a separate wire.
- No API keys, OAuth, or mTLS on the ingestion API (single-user loopback).
- No pagination on `/ledger/{id}` (returns all events; capped at 10_000 for
  open-correlations count only).
- Marketplace/skills/coder layers run through their own doors and the pipeline
  platform, not the orchestrator's default worker; the coder loop's built-in
  file/shell/git tools are journaled to the ledger (`README.md:256`).

## Related documents

- [`interfaces/api-reference.md`](api-reference.md) — the FastAPI endpoints.
- [`interfaces/mcp-server.md`](mcp-server.md) — `paa mcp serve` spawn config and the six tools.
- [`modules/models.md`](../modules/models.md) — model layer deep dive.
- [`modules/storage.md`](../modules/storage.md) — optional substrates.
- [`modules/coder.md`](../modules/coder.md) — `paa agent` tool loop.
- [`operations/configuration-and-environment.md`](../operations/configuration-and-environment.md) — `PAA_MODELS__*` and `PAA_STORAGE__*` settings.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — external service diagram.
