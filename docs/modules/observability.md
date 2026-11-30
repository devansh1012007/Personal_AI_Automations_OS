# Module: Observability (`src/paa/observability/`)

## Module identity

- **Name:** Observability
- **Path:** `src/paa/observability/`
- **Main responsibility:** Logging (structlog), metrics, tracing, and execution runs. Wired into the runtime's run door (`runtime.py:407` opens the `task.run` span) and validated end-to-end: the SPAN-to-EVENT correspondence is asserted against the ledger's own rows (`tests/observability/test_correspondence.py`), and the OTLP egress bridge is exercised over a real wire (`tests/observability/test_otlp_wire.py`).
- **Architectural layer:** Cross-cutting / observability
- **Entrypoints:** structlog configuration; metrics registry; trace recording; run recording
- **Public interfaces:** `logging.py`, `metrics.py`, `tracing.py`, `runs.py` (specific public symbols to be confirmed by inspection)
- **Other modules that depend on it:** `runtime.py` (structlog loggers throughout); essentially every module uses `structlog.get_logger(__name__)`

## Purpose and responsibilities

RFC §10 tracing and metrics. `ObservabilitySettings.enabled` (default `True`),
`service_name` ("paa-runtime"), `otlp_endpoint` (when None, traces recorded to
local ledger only — no egress, `config.py:679`), `log_level`, `log_json`,
`trace_retention_days` (30).

## Internal implementation

- `logging.py`: structlog configuration.
- `metrics.py`: metrics registry (provider usage consumed from `router.token_usage()`).
- `tracing.py`: tracing.
- `runs.py`: execution runs over `Database` (`hot_serving_execution_runs`).

Every module logs via `structlog.get_logger(__name__)` (e.g. `runtime.py:55`,
`src/paa/agents/orchestrator.py:61`, `ledger/store.py:37`, `ledger/recovery.py:58`).

## Dependencies and connections

| Component | Relationship | Why | Source |
|---|---|---|---|
| All modules → structlog | `get_logger(__name__)` | Structured logging | pervasive |
| `Router` → metrics | `token_usage()` | Per-provider counters | `router.py:175` |
| `Observability runs` → `Database` | run rows | Execution traces | `runs.py:32` |

## Runtime behavior

- Logging is the primary observability surface; no metrics export confirmed.
- `otlp_endpoint=None` means no egress — traces stay in the local ledger
  (`config.py:679`).

## Failure behavior

- Untested; no test coverage (`tests/observability/` absent, `AGENTS.md:97`).

## Modification impact

- `ObservabilitySettings` fields consumed by logging/tracing setup; specifics
  not fully traced in source inspection.

## Known gaps

- The OTLP wire proof runs only where the `paa[otel]` extra is installed
  (CI's gate (all)); without the extra it skips loudly by name, never
  silently (`tests/observability/test_otlp_wire.py`).
- Behavior beyond `structlog` logging and `ObservabilitySettings` defaults was
  not fully verifiable from the inspected files; treat as *partially verified*.

## Related documents

- [`operations/configuration-and-environment.md`](../operations/configuration-and-environment.md) — `PAA_OBSERVABILITY__*` settings.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — observability position.
