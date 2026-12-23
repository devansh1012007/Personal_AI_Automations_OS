# Module: Observability (`src/paa/observability/`)

## Module identity

- **Name:** Observability
- **Path:** `src/paa/observability/`
- **Main responsibility:** structured local logging, in-process metrics, tracing, and queryable execution-run projections.
- **Architectural layer:** Cross-cutting / observability
- **Entrypoints:** `Runtime.run()` opens the task span (`runtime.py:751`); `Runtime._persist_run_telemetry()` writes the final telemetry snapshot (`runtime.py:1057`); `paa runs list/show` renders the persisted run projection.
- **Public interfaces:** `logging.py`, `metrics.py`, `tracing.py`, `runs.py`.
- **Other modules that depend on it:** the runtime composition root and any module that uses structured logging.

## Purpose and responsibilities

RFC §10 tracing and metrics. `ObservabilitySettings.enabled` controls span retention;
`service_name` names the service; `otlp_endpoint` optionally enables the tracing
bridge. With no endpoint configured, traces and metrics remain local: the default
posture does not open an observability egress connection.

## Internal implementation

- `logging.py`: structlog configuration and correlation binding.
- `metrics.py`: the thread-safe `MetricsRegistry`, with declared counter, gauge,
  and histogram series and bounded histogram samples.
- `tracing.py`: spans and optional OTLP trace export. Finished span durations are
  observed into `span_duration_ms`.
- `runs.py`: execution-run rows in `hot_serving_execution_runs`, keyed by trace id.

`Runtime.build()` constructs one registry and shares it with the `Tracer` and the
production `TurnUsageRecorder`. The injected `ModelLike` test seam is deliberately
separate: an injected adapter owns its own usage story and is not represented as
provider telemetry by the default router adapter.

## Runtime telemetry flow

1. `RouterModelAdapter` surfaces structured model usage once. `TurnUsageRecorder`
   records provider/model identity, reported prompt and completion tokens,
   escalation, partial or unreported usage, and failed calls. Failed calls are not
   counted as unreported token samples.
2. The built-in pipeline records only the worker watchdog's whitelisted
   `peak_rss_mb` measurement in execution events. Raw stderr and arbitrary worker
   telemetry are not copied into the new resource evidence.
3. When `Runtime.run()` closes its span, `Runtime._persist_run_telemetry()` reads
   the run's ledger events, aggregates sandbox-step RSS peaks, and persists
   `paa-run-telemetry/1` to the execution-run row.
4. The snapshot includes the finished span, per-run model usage, an explicit
   token-usage status, a process-cumulative metrics snapshot, sandbox resource
   evidence, and skill attribution when the ledger supplies one unambiguously.

The `metrics` object is intentionally marked
`metrics_scope="runtime_process_cumulative"`: its counters and histograms describe
the runtime process, not just the current run. Per-run model usage and sandbox
resource measurements remain separately scoped in the same JSON snapshot. The
`peak_rss_mb` run column is populated only from measured sandbox-step evidence.
No process-wide high-water estimate is substituted.

## Metric families

Production wiring declares counters for model calls, unreported calls, failures,
unattributed calls, prompt/completion tokens, and escalations. Sandbox resource
measurements contribute a peak-RSS histogram and a count of steps for which the
watchdog supplied no measurement. The tracer contributes a duration histogram.
Unknown usage remains unknown; unavailable measurements are represented as
`null` or a named availability state rather than as fabricated zeroes.

## Dependencies and connections

| Component | Relationship | Why |
|---|---|---|
| `Runtime.build` → `MetricsRegistry` | creates one registry | Shared runtime metrics surface |
| `Tracer` → `MetricsRegistry` | observes finished span duration | Latency and outcome evidence |
| `RouterModelAdapter` → `TurnUsageRecorder` | forwards surfaced usage and failures | Per-run model/provider telemetry |
| Built-in pipeline → ledger | stores whitelisted sandbox RSS facts | Evidence-backed resource peaks |
| `ExecutionRunRepository` → relational database | persists run rows and telemetry JSON | Queryable execution history |

## Failure behavior

Telemetry persistence and tracing/exporter failures are diagnostic failures, not
task failures. Runtime persistence errors are logged and swallowed; cancellation
and process-stop signals are not intentionally suppressed. A missing provider
usage report, RSS sample, or skill identity remains explicitly unavailable.

## Known limits

- The metrics registry is in-process and its snapshot is cumulative. This change
  does not add a metrics exporter or claim that metrics are sent to OTLP.
- Resource peaks represent measured sandbox steps, not total host-process RSS.
  Backends that do not report a watchdog measurement remain unavailable.
- Skill attribution is populated only when a ledger event carries a skill name.
  A run with no such event keeps `skill_name` null and reports
  `availability="not_reported"`; the runtime does not infer a skill from an
  agent role or free-form task text.
- Runs created with a directly injected `ModelLike` adapter do not fabricate
  provider/model usage for that adapter.

## Related documents

- [Operations: configuration and environment](../operations/configuration-and-environment.md) — `PAA_OBSERVABILITY__*` settings.
- [Architecture: component interactions](../architecture/component-interactions.md) — observability position.
