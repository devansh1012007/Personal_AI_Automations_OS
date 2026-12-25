# Agent 19 — Observability, Metrics, Observer & Flight Recorder

**Audit ID:** W4-19 · **Repo:** /tmp/paa-full-audit/repo (read-only) · **Confidence scale:** confirmed / likely / suspected

## Scope assigned

- `src/paa/observability/` (5 files) — metrics registry, structlog config/correlation, tracer + OTLP bridge, execution-run repository
- `src/paa/observe/` (4 files) — T1 observer, evidence bundle, `builtin.observe` pipeline/facade
- `src/paa/recorder/` (5 files) — hash-chained flight record, MCP policy proxy, recorder core/tools
- `src/paa/cli/observe.py`, `src/paa/cli/record.py`
- `tests/observability/`, `tests/observe/`, `tests/recorder/`
- Required docs: `docs/operations/`, `docs/adr/0054`, README observe/record sections, `docs/interfaces/observe-bundle.md`, `paa-observe-demo-bundle.json` (now at `examples/observe-demo/paa-observe-demo-bundle.json` — moved off the repo root by #98)
- Cross-references: agent-13 (usage accounting dead-ends, F-13-05), agent-06 (doctor/daemon health)

## Files actually reviewed (exact list, with LOC)

In-scope source — read line by line (16 files, 5,790 LOC):

| File | LOC |
|---|---|
| src/paa/observability/__init__.py | 64 |
| src/paa/observability/logging.py | 169 |
| src/paa/observability/metrics.py | 563 |
| src/paa/observability/runs.py | 572 |
| src/paa/observability/tracing.py | 507 |
| src/paa/observe/__init__.py | 52 |
| src/paa/observe/bundle.py | 434 |
| src/paa/observe/observer.py | 462 |
| src/paa/observe/pipeline.py | 408 |
| src/paa/recorder/__init__.py | 54 |
| src/paa/recorder/core.py | 569 |
| src/paa/recorder/proxy.py | 396 |
| src/paa/recorder/record.py | 653 |
| src/paa/recorder/tools.py | 363 |
| src/paa/cli/observe.py | 217 |
| src/paa/cli/record.py | 307 |

Supporting files read (context/cross-reference, partial unless noted): `src/paa/runtime.py` (build, run, run-row wiring), `src/paa/daemon.py` (full), `src/paa/cli/main.py` (doctor/status/serve), `src/paa/cli/chat.py` (log redirect), `src/paa/cli/pipeline.py` (run/trace doors), `src/paa/api/app.py` + `schemas.py` (health), `src/paa/coder/permissions.py`, `src/paa/models/base.py` (redact), `src/paa/core/errors.py`, `src/paa/sandbox/base.py` (SandboxSpec.env, build_child_env), `src/paa/pipelines/journal.py` (call_proposed/params_shape), `src/paa/pipelines/builtin.py` (commit/tokens), `src/paa/improvement/optimizer.py`, `src/paa/agents/orchestrator.py` + `agents/base.py`, `src/paa/config.py` (ObservabilitySettings), `schema_sqlite.sql` (runs table), `docs/interfaces/observe-bundle.md` (full), `docs/adr/0054` (partial), `README.md` (observe/record), `examples/observe-demo/paa-observe-demo-bundle.json` (full — at the repo root when read; moved by #98).

## Execution paths traced

1. **Submit → run → span → run row → ledger join** (`src/paa/runtime.py:444-571`): `Runtime.run` opens `task.run` span, binds `bind_correlation(cid, span.trace_id)` (runtime.py:438), opens a run row adopting the span's trace id (`_open_run_row` → `start_run`, runs.py:268-301), dispatches, closes row with exit_code only. The orchestrator nests `task.execute` with the same correlation attribute (orchestrator.py:527-531). Join verified by `tests/observability/test_correspondence.py` against a real Runtime.
2. **Correlation lineage** — minted once at submit (orchestrator.py:317); `AgentContext.child()` preserves `correlation_id`/`trace_id` (agents/base.py:265-277); daemon drain reuses the queued payload's correlation (daemon.py:197-205); chat/thread id *is* the correlation (thread/record.py:133). **No lineage break found**: no managed boundary mints a replacement id. Weakness is the inverse — see F-19-11.
3. **Metrics emission sweep** — rg of every declared metric name plus every `.counter/.gauge/.observe/.timer` and `MetricsRegistry(` construction across `src/`. Result: the registry is never constructed outside its own docstring; the only in-src registry update is `Tracer._finish → span_duration_ms` (tracing.py:307-313), and production builds `Tracer(settings)` with **no** metrics argument (runtime.py:703). `paa/context/metrics.py`'s same-named functions are pure computations stored on `ContextPacket`, not registry series. Full dead list in F-19-01.
4. **T1 observe path** — CLI → `run_observe_pipeline` (new lineage, journalled PROPOSED with params hashed/shaped only, src/paa/pipelines/journal.py:338-364) → `ObserveFacade.observe_command` → `ObserverCore.observe`: skeleton write (phase=started) → manifest/git before → sandbox run → manifest/git after → classify → final bundle write; sha256 of the bundle attested in the COMPLETED row (src/paa/observe/pipeline.py:204).
5. **Recorder path** — `paa record run` → `RunRecord.create` (started summary + fsynced hash-chained appends, flock + tail verification, src/paa/recorder/record.py:430-480) → sandbox session with duplex relay → child_exit → snapshot_after → observe bundle → attested bundle built **before** finalise (core.py:369-406) → `record_finalised` + final summary. Proxy path: harness → `paa record proxy` → `RunRecord.open_existing` (full chain validation) → tool_call journaled → shape → policy → execute → tool_result/policy_denied.
6. **Health path** — `/health` (api/app.py:70-104) and `paa doctor` (cli/main.py:569-730) report live substrate type names and open-task counts; daemon loops supervised with per-loop restart + `daemon.loop_crashed` logging (daemon.py:155-170).
7. **Cost/token path** — `finish_run` callers: only `runtime.py:947-949`, which passes `exit_code`/`error_detail` and nothing else; `ProviderUsage`/`router.token_usage()` accumulated at models/router.py:227/278 with zero src consumers (tests only). Task-level tokens ride ledger EXECUTION_COMPLETED payloads → replay projection, not the observability table.

**Adversarial edges exercised (mentally + replicated logic, no repo writes):** trace-id collision across daemons (uuid4 + PK — negligible); metric-after-abort inflation (moot today: nothing increments); recorder crash mid-run (leaves honest `phase="started"`, pinned by tests/recorder/test_record.py:276-307); a >1 MiB journal line vs `_tail_sha256`'s 1 MiB window (replicated: RecordError, wedges appends — F-19-05); a tampered chain line with a summary edited to match (replicated with record.py's exact verdict logic: `ok=True` — F-19-03).

## Findings

### [F-19-01] The entire metrics subsystem is dead in production — all 17 declared RFC §10.1 series plus `span_duration_ms` have zero emission sites
- Severity: High
- Confidence: confirmed
- Category: consistency / dead-code-in-production
- Component: src/paa/observability/metrics.py; runtime wiring
- Location: src/paa/observability/metrics.py:98-212 (declarations); src/paa/runtime.py:703 (`tracer = Tracer(settings)` — no `metrics=`); src/paa/observability/tracing.py:307-313 (the only in-src update path); src/paa/observability/metrics.py:530-550 (`snapshot()` with zero callers)
- Root cause: `MetricsRegistry` is never instantiated anywhere in `src/` (only in `observability/__init__.py`'s docstring example and tests). `Runtime.build` constructs the tracer without a registry, so even the one wired update (`span_duration_ms`) never fires. The declaration discipline advertised at src/paa/observability/metrics.py:10-16 ("declaring them up front … a typo creates a new series") protects a subsystem that nothing feeds.
- Trigger: any run, in any deployment.
- Expected: RFC §10.1 metrics accumulate and land in the run row's `telemetry` column (src/paa/observability/metrics.py:5-8, 530-539) and `Tracer` receives the registry the docstring wiring shows (`src/paa/observability/__init__.py:12`).
- Actual: dead-metrics list (verified by rg of every name + every registry-update call site in src): `context_pollution_ratio`, `context_utility_score`, `entropy_drift`, `fact_decay_velocity`, `loop_interception_efficiency`, `planning_cost_coefficient`, `recursive_budget_exhaustion`, `retrieval_precision_index`, `sandbox_memory_strain`, `syscall_interception_count`, `queue_backpressure`, `idempotency_collision_rate`, `vram_saturation`, `graph_traversal_latency`, `user_correction_frequency`, `crash_recovery_duration`, `replay_correctness`, plus `span_duration_ms`. Caveat that must not be misread: `context_pollution_ratio`/`context_utility_score` names exist in `paa/context/metrics.py` as pure functions feeding `ContextPacket` fields (gatherer.py:562-563) — same names, different subsystem, no registry emission.
- Impact: every RFC §10.1 operator signal is unanswerable; `ObservabilitySettings.otlp_endpoint`, `service_name`, `enabled`, `log_level`, `log_json` are real, but the metrics half of "RFC §10 implemented" is definition-only. The watchdog-thread lock rationale (src/paa/observability/metrics.py:408-414) guards a registry that no watchdog samples.
- Recommended fix: construct one registry in `Runtime.build`, pass it to `Tracer(settings, metrics=metrics)`, and wire the handful of emission sites that already have the data at hand (e.g. sandbox `peak_rss_mb` → `sandbox_memory_strain`, queue claim depth → `queue_backpressure`, recovery sweep duration → `crash_recovery_duration`), then persist `snapshot()` into the run row's telemetry on close.
- Missing test: a wiring test asserting `Runtime.build`'s tracer holds a registry and that one full scripted run produces a non-empty `metrics.snapshot()` with at least `span_duration_ms`.

### [F-19-02] Execution-run rows are a dead end: cost/model/resource/telemetry/skill columns are never written, the reads have no production consumers, and the optimiser's history signal is permanently empty
- Severity: High
- Confidence: confirmed
- Category: consistency / correctness (of the observability contract)
- Component: src/paa/observability/runs.py; src/paa/runtime.py; src/paa/improvement/optimizer.py
- Location: src/paa/runtime.py:930-934 (start_run with no tokens/model) and runtime.py:947-949 (finish_run with exit_code/error_detail only); src/paa/observability/runs.py:286-289 (columns written as 0/None/`{}`); runs.py:453-515 (`skill_stats`), runs.py:384-435 (`query_runs`), runs.py:377-382 (`get_run`) — zero production callers (rg verified); src/paa/improvement/optimizer.py:118-125 (`WHERE skill_name IS NOT NULL` — no row ever qualifies, since runtime.py:629 passes no skill_name and no other start_run caller exists)
- Root cause: the only production writer opens/closes rows for the orchestrator with the minimal field set; nothing ever writes `tokens_consumed`, `model_used`, `escalated`, `peak_rss_mb`, `telemetry`, or `skill_name`, and no CLI/API/TUI surface reads the table at all (the optimiser reads it via raw SQL and matches nothing).
- Trigger: any completed task; any `optimize_from_history` run.
- Expected: runs.py:1-19's contract — the optimiser asks "how does this skill actually perform?" via `skill_stats`; `to_trace_json()` (runs.py:117-149) publishes `model_used`/`tokens_consumed` as a human-debugging record.
- Actual: `mean_tokens` is always 0.0, `escalation_rate` always 0.0, `telemetry.user_corrected` (read at optimizer.py:139) always absent, `status` correct but only exit_code ever varies. Corroborates agent-13's F-13-05 from the observability side: `ProviderUsage`/`token_usage()` (models/router.py:129, 293) have no consumers, and the one table designed to carry cost to operators never receives it. Task-level token totals do exist via ledger EXECUTION_COMPLETED payloads → replay projection (`paa status`, cli/main.py:228), so the operator cost answer, where it exists, bypasses the observability subsystem entirely.
- Impact: the RFC §10.2 derived-state table costs writes on every run and delivers nothing beyond exit_code/duration; "what did it cost / which model / was it escalated" is unanswerable from observability for any run.
- Recommended fix: thread the facade's usage through the pipeline drive (`ctx.commit` already carries tokens_consumed; the run row is open across the whole drive) or close the row from the orchestrator with `tokens_consumed`/`model_used`; give `query_runs` a CLI read or delete the unused reads.
- Missing test: an end-to-end test asserting a committed run's row carries non-zero `tokens_consumed` and a `model_used` value (would fail today).

### [F-19-03] `verify_record().ok` can be True for a tampered record: unclassified chain defects are ignored by the verdict
- Severity: Medium
- Confidence: confirmed
- Category: correctness (tamper-evidence verdict)
- Component: src/paa/recorder/record.py
- Location: src/paa/recorder/record.py:659-669 (problem→flag classification by keyword substring) and src/paa/recorder/record.py:317-327 (`ok` never requires `problems` empty); defect strings at src/paa/recorder/record.py:160-185
- Root cause: `verify_record` maps scan problems onto `chain_ok`/`seq_ok` by substring (`"seq"`, `"digest"`, `"chain diverges"`, `"not valid JSON"`, `"not a JSON object"`, `"does not exist"`). The other defect messages — `carries unknown kind`, `carries schema … not …`, `is missing the '<field>' field` — match none, leaving `chain_ok=True`; and `ok` does not consult the `problems` list. An attacker who tampers a middle event (e.g. rewrites its `kind`) and edits the unanchored summary (`chain_root`, `events`) to match the truncated verified prefix gets `ok=True`.
- Trigger: replicated by executing record.py's exact verdict logic on a 4-event record with event 2's `kind` rewritten and the summary edited: result `VERDICT ok: True`, problems `["line 2 carries unknown kind 'hax_kind'"]`.
- Expected: the reviewer's door fails closed — any reported problem means not-ok (src/paa/recorder/record.py:290-293's own docstring: "Green only when every door held").
- Actual: `paa record verify` prints the problem but exits 0 (cli/record.py:358-359 keys solely on `verdict.ok`).
- Impact: the one command whose job is to say "this record is trustworthy" can bless a record it has just reported a defect on.
- Recommended fix: `ok` must require `problems == ()`, and/or classify the three remaining defect messages into `chain_ok`; stop string-matching and return typed defect reasons from `_scan_events`.
- Missing test: `test_a_rewritten_kind_or_schema_is_red_even_with_an_edited_summary` in tests/recorder/ (existing tamper tests only substitute payloads without recomputation and never edit the summary, tests/recorder/test_record.py:103-143).

### [F-19-04] `paa record run --env` accepts containment-defeating keys (`PATH`, `LD_PRELOAD`, …) that the observe door refuses, downgrading the sandbox env for the recorded harness
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: src/paa/cli/record.py vs src/paa/cli/observe.py; src/paa/sandbox/base.py
- Location: src/paa/cli/record.py:182-188 (no reserved-key filter) and src/paa/recorder/record.py:249-250 (`env.update(dict(child_env) …)`); src/paa/cli/observe.py:41-60 + 174-186 (`_RESERVED_CHILD_ENV` refusal with the stated rationale); src/paa/sandbox/base.py:730 (`env.update(spec.env)` — caller allowlist unconditionally wins over the safe base built at src/paa/sandbox/base.py:661-709)
- Root cause: `build_child_env` builds a minimal PATH/HOME/TMPDIR base precisely so a child cannot preload a library or repoint PATH (observe.py:38-41 says so in prose); `spec.env` then overrides it. The observe CLI filters the dangerous keys; the record CLI — whose whole promise is "the harness runs inside PAA's evidence boundary" (recorder/core.py:1-27) — does not. `--env` values also override the `PAA_RECORD_*` stanza (src/paa/recorder/core.py:250-251), so a caller can silently repoint the harness's proxy at another run dir.
- Trigger: `paa record run --env LD_PRELOAD=/tmp/x.so -- ./harness` (or `--env PATH=…`).
- Expected: same refusal the observe door enforces, for the same reason.
- Actual: the value is accepted and passed to the sandbox; the record's `child_spawned` event logs only the literal string `"env": "PAA_RECORD_* + caller allowlist"` (core.py:269), so the downgrade is not even visible in the record.
- Impact: an operator mistake (or a wrapper script that forwards the environment) silently runs the recorded harness outside the containment posture the record then attests; the artifacts claim a containment (`result.isolation_level`, `memory_enforcement`) the env no longer supports.
- Recommended fix: share `_RESERVED_CHILD_ENV` (or move the filter into `RecorderCore.record`/`build_child_env`) and refuse reserved keys in `record run` exactly as `observe` does.
- Missing test: `tests/recorder/test_cli.py` has `test_a_bad_env_spec_is_refused` (format only, tests/recorder/test_cli.py:132); add a reserved-key refusal test mirroring tests/observe/test_cli.py:120-137.

### [F-19-05] One oversized journal event permanently wedges the record: `_tail_sha256`'s 1 MiB window cannot re-parse a >1 MiB last line, so every later append is refused and the run can never finalise
- Severity: Medium
- Confidence: confirmed
- Category: robustness
- Component: src/paa/recorder/record.py; src/paa/recorder/proxy.py
- Location: src/paa/recorder/record.py:292-327 (`window = min(size, 1 << 20)`; the `rsplit` fallback selects a mid-line fragment when the last line exceeds the window); uncapped sources: proxy.py:332 (`"argv": normalised.get("argv")` — full argv, no cap) and proxy.py:348-366 (`_journal_args` caps each *value* at 4,096 chars but not key names or key count); the proxy journals the attempt before validation (proxy.py:283-287), so even a rejected call's arguments land in the chain
- Root cause: nothing bounds a single event line. A harness sending `tools/call` with one multi-megabyte argument key (or a `bash` argv containing a huge string, which passes `validate_arguments`) writes a line >1 MiB; the next `_tail_sha256` reads a 1 MiB window that is a fragment of that line, `json.loads` fails, `RecordError` is raised — and every subsequent append (next `tool_call`, `child_exit`, `record_finalised`) raises too. Replicated on the exact window logic: a 1,200,097-byte final line → JSONDecodeError where src/paa/recorder/record.py:272-274 converts to `RecordError`.
- Trigger: `paa record run` with a harness that makes one huge mediated call; or an untrusted harness doing it deliberately — containment of an untrusted harness is the recorder's premise.
- Expected: the record stays appendable (the event itself verifies fine — `_scan_events` reads whole lines); at worst the oversized event is capped before the write.
- Actual: `RecordError` propagates out of the proxy's serve loop (src/paa/recorder/proxy.py:295-299 re-raises by design) and out of `RecorderCore.record`'s `child_exit` append → CLI exit 2, record left `phase="started"`, no observe bundle, no attestation.
- Impact: a single call destroys the run's entire evidence capture — the crash marker is honest but the run's facts (child_exit, snapshot_after, classification, attestation) are lost.
- Recommended fix: cap `tool_result` argv and journal argument serialisation at a whole-event byte budget (drop to a digest + byte count past it, the pattern `_stream_fact` already uses), and make `_tail_sha256` fall back to a full-file scan when the window does not contain a complete line.
- Missing test: `test_a_multi_megabyte_tool_call_does_not_wedge_the_record` in tests/recorder/.

### [F-19-06] The flight record's post-attestation tail is unanchored: an adaptive local writer can rewrite the finalised event and summary invisibly, contradicting the stated integrity claim
- Severity: Medium
- Confidence: confirmed
- Category: security (tamper-evidence claim)
- Component: src/paa/recorder/record.py; src/paa/recorder/proxy.py (docstring); src/paa/recorder/core.py
- Location: src/paa/recorder/proxy.py:36-41 ("a hostile local writer breaks only visibly"); src/paa/recorder/core.py:369-385 (attested bundle built **before** `record_finalised`, by design); src/paa/recorder/record.py:418-468 (unkeyed SHA-256 chain — digests are recomputable by anyone); verify path src/paa/recorder/record.py:587-665
- Root cause: the chain is a plain hash chain with no signature over `chain_root`. The attested bundle signs the record blob *at the attestation point*, and the `record_finalised` event is deliberately appended after (core.py:372-374: "the live record extends it visibly") — but nothing anchors that extension. A writer who rewrites the tail (any event from the attestation point onward) with recomputed digests, then updates `record.json`'s `chain_root`/`events`, passes `verify_record` cleanly; the substitution/reorder/truncate cases the tests pin (tests/recorder/test_record.py:103-143) only cover attackers who do not recompute digests.
- Trigger: `paa record run --no-attest` (no anchor at all), or tampering after close on any recorded run.
- Expected: proxy.py:36-41's claim — tampering by a hostile local writer is visible.
- Actual: visible for naive substitution, invisible for tail rewrites with recomputed digests; the summary is attacker-editable (no MAC) and `verify_record` trusts it (src/paa/recorder/record.py:727-735).
- Impact: the reviewer-facing verdict overstates the integrity it can actually attest; the honest boundary is "tamper-evident up to the attestation point (signed), digest-chain-only after it".
- Recommended fix: sign `chain_root` at close (the attest key already exists in PAA_HOME/attest), or restate the guarantee in the docs and have `verify_record`'s verdict distinguish "anchored prefix" from "unanchored tail"; alternatively run the attestation after finalise so the whole chain is inside the signed blob.
- Missing test: an adaptive-tamper test (rewrite finalised event + summary with recomputed digests) asserting the *documented* outcome — today it would have exposed the claim/response mismatch.

### [F-19-07] `/health` always reports `status="ok"` and never probes subsystem liveness; a crashed daemon loop is invisible to it and to `paa doctor`
- Severity: Medium
- Confidence: confirmed
- Category: correctness (health/diagnostics)
- Component: src/paa/api/app.py; src/paa/daemon.py; src/paa/cli/main.py (doctor)
- Location: src/paa/api/app.py:82 (`status="ok"` hardcoded) and src/paa/api/app.py:85-97 (backends reported as `type(...).__name__` — configuration-shaped, not probed); src/paa/daemon.py:125-135 (`_supervise` restarts a crashing loop forever, surfacing only `daemon.loop_crashed` log lines); src/paa/cli/main.py:602-606 (doctor builds a **fresh** runtime in its own process — it cannot see the daemon's loop state)
- Root cause: health is defined as "the objects exist and here are open-task counts", never "the subsystems answer". A down queue backend (claim raising every tick) or a poisoned ingestion loop keeps `/health` green: the endpoint never touches `runtime.queue`, and `open_correlations` only exercises the relational store (which would 500, not degrade, if it failed).
- Trigger: `paa serve` with the queue backend unreachable (e.g. remote Postgres queue dropped after boot); `curl /health` → `200 {"status": "ok", "queue": "PostgresQueue", ...}`.
- Expected: a health endpoint that can report degraded/unhealthy when a supervised loop is crash-looping or a backend probe fails (agent-06 cross-ref: "can doctor/daemon health report healthy while a subsystem is down" — yes it can).
- Actual: green regardless; the only trace of the failure is `daemon.loop_crashed` on the daemon's stderr, which `/health` consumers never see.
- Impact: orchestration/monitoring built on `/health` keeps sending work to a runtime whose dispatch/ingestion/allocation loops are down; `paa doctor` at the same host reports all-green because it probes a different process.
- Recommended fix: have `Daemon` publish per-loop last-tick timestamps/error counts on the shared runtime; have `/health` compute `status` from them and probe the queue with a cheap claim/health call.
- Missing test: an integration test asserting `/health` reports degraded when a backend dependency raises (would fail today).

### [F-19-08] Harness argv enters the durable evidence chain — including the signed, portable attested bundle — with no redaction, contradicting the runtime's own opaque-secret rule
- Severity: Medium
- Confidence: confirmed
- Category: security (sensitive leakage into logs/evidence)
- Component: src/paa/recorder/proxy.py; src/paa/recorder/core.py; contrast src/paa/pipelines/journal.py, src/paa/observe/pipeline.py
- Location: src/paa/recorder/proxy.py:284-287 (`tool_call` journals arguments, each value capped at 4,096 chars but redaction-free) and proxy.py:328-336 (`tool_result` journals the **full** argv); src/paa/recorder/core.py:448-462 (`_build_attested` copies `argv` from every bash `tool_result` into `command_rows` of the Ed25519-signed bundle whose stated purpose is to be carried "to a clean machine" — core.py:25); the codebase's own convention: src/paa/pipelines/journal.py:163-183 ("opaque-secret rule" — strings render as `<str len=N sha256=…>`); the acknowledged threat model: src/paa/observe/pipeline.py:169-182 ("a sandbox start failure carries the child's argv, which may contain a secret meant only for the observed process"); redaction applied only to error text: src/paa/recorder/proxy.py:300-303
- Root cause: the recorder treats argv as evidence (proxy.py:93-95: "the record is evidence, not a dump" — a *size* cap only), while the journal layer and the observe path treat argv as a secret channel and keep content out. Harnesses routinely run commands that embed credentials (`curl -H "Authorization: …"`, token env inline); those argv strings flow record → attested `command_rows` → off-machine reviewer.
- Trigger: any recorded run where the harness (or operator) passes a credential in a command line through the proxy.
- Expected: consistent with journal.py's rule — argv rendered as length+digest in durable rows, or passed through `models.base.redact`'s generic patterns (src/paa/models/base.py:249-293) before journalling and before command-row construction.
- Actual: full argv verbatim in `record.jsonl`, in the record blob embedded in the signed bundle, and in `command[].command` of the attested manifest.
- Impact: credentials leak into an artifact explicitly designed for transport and third-party verification, under a signature that certifies the leak.
- Recommended fix: apply `_journal_args`-style capping plus `redact()` to `argv` in `tool_result`, and build attested command rows from the redacted rendering (the row needs tool/exit/state; the raw argv adds transport risk).
- Missing test: a proxy test asserting a token-shaped argv string does not survive into `record.jsonl` or the attested bundle's command rows (would fail today).

### [F-19-09] Trace retention is unenforced; chat runtime logs are now size-rotated
- Severity: Low
- Confidence: confirmed
- Category: operations / log growth
- Component: src/paa/observability/runs.py; src/paa/config.py; src/paa/cli/chat.py
- Status: Partially resolved on the current branch: chat `runtime.log` is size-rotated; trace retention and purge scheduling remain unwired.
- Location: src/paa/observability/runs.py:506-518 (`purge_older_than` — zero callers in src, tests only; rg verified); src/paa/config.py:876 (`trace_retention_days: int = Field(default=30, ge=1)` — dead knob); src/paa/cli/chat.py:340-360 (`_redirect_runtime_logs_to_file` configures the size-rotating runtime log; `configure_logging` still writes per-turn INFO events incl. `memory.signal_processed`, creator.py:1361-1373)
- Root cause: trace retention was specified but no daemon loop, CLI command, or maintenance tick schedules `purge_older_than`; the chat runtime log now rotates by size.
- Trigger: a long-lived chat deployment (the process is explicitly designed "to run for weeks", src/paa/observability/metrics.py:19-20).
- Expected: the configured trace-retention sweep; bounded chat log files.
- Actual: run rows still accumulate (except the deliberate IN_FLIGHT exemption); chat log files rotate within their configured size/backup bounds.
- Impact: database growth remains unbounded; log rotation addresses the separate runtime-log disk-growth path. The daemon maintenance loop (daemon.py:193-210) is the natural host for the purge and does not have it.
- Recommended fix: schedule `purge_older_than` in the daemon maintenance tick.
- Missing test: a daemon-tick test asserting rows older than the retention window are purged while IN_FLIGHT rows survive.

### [F-19-10] The observe bundle's large-output story is half-capped: transcript and git diff are capped, but the manifest diff, git status (by lines, not bytes) and commit list are not; the workspace walk is synchronous
- Severity: Low
- Confidence: confirmed
- Category: performance / robustness
- Component: src/paa/observe/bundle.py; src/paa/observe/observer.py
- Location: src/paa/observe/bundle.py:182-190 (`ManifestDiff.to_json` — one full `FileFacts` triple per created/modified/deleted file, no cap); observer.py:77-78 (`_STATUS_CAP_LINES = 10_000` — line cap, unbounded byte cap; commit list from `git log --oneline` at observer.py:312-326 unbounded); observer.py:431-435 (manifest section assembled without cap); observer.py:397/410 + src/paa/observe/bundle.py:114-134 (`snapshot_manifest` — synchronous `rglob` + SHA-256 of every regular file, executed on the event loop inside `observe`)
- Root cause: the caps were applied to the free-text sections; the structured sections scale with workspace delta size. A harness that runs `npm install`/`cargo build` in the workspace produces tens of thousands of created entries (~120 bytes each) and the whole `to_json()` is materialised in memory twice (write + `sha256()`).
- Trigger: `paa observe -- make all` in a large repo; or a hostile harness generating 100k files.
- Expected: parity with the transcript/git caps — an explicit truncation marker past a cap (the module's own stated rule, src/paa/observe/bundle.py:21-23).
- Actual: an arbitrarily large `bundle.json` (and a second full materialisation for the hash); the event loop stalls for the duration of the walk on both snapshots.
- Impact: memory/latency spike and a bundle that defeats downstream consumers; no data loss or dishonesty (the numbers stay true).
- Recommended fix: cap the diff sections with the same explicit `truncated` marker; move the walk to a thread (`asyncio.to_thread`) or cap file count.
- Missing test: an observe test with a many-file delta asserting the bundle section is capped and marked.

### [F-19-11] Correlation-to-log binding exists on exactly one door: `bind_correlation` fires only inside `Runtime.run`, so pipeline/chat log lines carry no correlation_id, and three of the module's exported helpers have zero consumers
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: src/paa/observability/logging.py; src/paa/cli/pipeline.py; src/paa/chat/loop.py
- Location: src/paa/runtime.py:438 (the sole `bind_correlation` call site in src); src/paa/cli/pipeline.py:689-736 and 753+ (coder/manager/observe doors journal lineages but never bind); src/paa/chat/loop.py (chat turns journaled on the session lineage, logs unbound); logging.py:34-41 (`set_trace_id`, `clear_correlation`, `get_correlation_id`, `get_trace_id` exported — rg shows zero non-observability consumers)
- Root cause: the contextvar design (src/paa/observability/logging.py:8-13) requires each entry door to bind; only the orchestrator door does.
- Trigger: `paa pipeline run coder …` or any chat turn; grep the log for `correlation_id` — absent on those paths.
- Expected: logging.py:1-13's join — "a log line and a ledger row can be ordered against each other" — for every journalled surface.
- Actual: the join holds for task runs only; the trace-id half of the join additionally decays because the span ring retains 2,048 spans (tracing.py:60) — `spans_for_trace` returns nothing for older runs, silently.
- Impact: post-hoc debugging of chat/pipeline lineages loses the log↔ledger join the module exists to provide.
- Recommended fix: bind inside `CallJournal.run_started` (every journalled door already calls it) and note ring retention in the run-row trace story.
- Missing test: a logging test asserting log lines emitted during a `paa pipeline run`-shaped drive carry the run's correlation_id.

### [F-19-12] Console-rendered log lines can be forged by multi-line values: the structlog chain has no redaction/escaping processor and `PaaError.__str__` embeds `details` verbatim
- Severity: Nit
- Confidence: likely
- Category: security (log injection)
- Component: src/paa/observability/logging.py; src/paa/core/errors.py
- Location: src/paa/observability/logging.py:106-121 (processor chain — no redaction, no newline handling; `ConsoleRenderer` in the default posture); src/paa/core/errors.py:46 (`__str__` renders details `k={v!r}` — a goal detail with newlines survives); src/paa/daemon.py:214 (`error=redact(str(exc))` — `redact` scrubs token shapes, not newlines, models/base.py:256-275)
- Root cause: secret hygiene is enforced at raise sites and in the journal layer, but the log pipeline itself trusts its inputs; in console mode a newline inside any logged value starts a new line in `runtime.log`/stderr.
- Trigger: a task/observe goal containing a newline that reaches a `PaaError` detail and then a daemon/orchestrator error log.
- Expected: log records are line-integral (JSON mode already guarantees this via JSONRenderer).
- Actual: console-mode lines can be split/forged in the persistent chat log.
- Impact: minor — local log file, single-user host; matters only where a human or parser consumes the console-format log.
- Recommended fix: add a final processor that collapses newlines in values for the console renderer (or always render file-bound logs as JSON).
- Missing test: a logging test asserting a value containing a newline cannot introduce a line that parses as a new record.

## Tests inspected

Read in full: `tests/observability/test_correspondence.py` (279 LOC — real `Runtime.build` + scripted model; asserts span↔ledger↔run-row join, failure half, per-run rows), `tests/recorder/test_record.py` (267 LOC — chain, timestamps-in-hash, tamper, torn tail, two-writer handoff, closed vocabulary, crash markers). Names/assertions reviewed for all others: `tests/observability/test_logging.py` (554 — id-as-field, override precedence, nesting restore, JSON opt-in, level, no-duplicate-processors, stdlib-shadowing), `test_metrics.py` (1,140 — percentile math incl. banker's rounding and monotonicity property), `test_runs.py` (1,502 — canonical trace id, normalisation, refusal, IN_FLIGHT/OK/ERROR, aggregates, fan-out avoidance), `test_tracing.py` (661 — BaseException hole pinned from both sides, ring bounds, concurrent children, disabled tracer), `test_otlp_wire.py` (308 — wire-format correspondence, gated on the `otel` extra), `tests/observe/test_bundle.py` (233), `test_observer.py` (425 — real subprocess chaos: SIGKILL drill, wall-clock kill, git-less host, no-resume pin), `test_pipeline.py` (304 — ledger-before-effect, FAILED-row shield, interrupted-observe closed-not-redriven), `test_cli.py` (179), `tests/recorder/test_proxy.py` (371 — handshake, ask→denied_unattended, deny>allow, plan-mode, jail refusals, EOF), `test_core.py` (339), `test_cli.py` (190).

Coverage verdict: the tested subsystems are genuinely tested against real implementations (no mock-only theater in scope). The gaps are wiring-level, named per finding above: production metric emission (F-19-01), run-row field population and reads (F-19-02), tamper variants with edited summary (F-19-03), reserved env keys on the record door (F-19-04), oversized events (F-19-05), adaptive tail tamper (F-19-06), health degradation (F-19-07), argv redaction in evidence (F-19-08).

## Conclusions

The observability package's *quality* is unusually high for its layer — the span/run-row/ledger correspondence is real and proven against a full runtime (test_correspondence.py), the T1 bundle is honest by construction (two-phase crash markers, explicit caps, `resume="none"` pinned), and the flight record's format discipline (fsynced hash chain, two-writer flock handoff, closed vocabulary) is implemented exactly as documented. The demo bundle `examples/observe-demo/paa-observe-demo-bundle.json` (repo root when audited; moved by #98) **matches the emitted schema exactly** — verified programmatically key-by-key against `ObserveBundle.to_json()` (all eight top-level sections and every nested key equal, zero diff) — and matches `docs/interfaces/observe-bundle.md`.

The systemic failure is *wiring, not craft*: **nothing in production feeds the metrics registry (F-19-01) and nothing reads the run rows it writes (F-19-02)**. Observability here is strong where it produces artifacts for humans (bundles, records) and inert where it promises signals (metrics, telemetry columns, optimiser stats). The operator-question map:

| Operator question | Answered by | Verdict |
|---|---|---|
| What is running? | `paa doctor` open_tasks (main.py:605), `/health` open_tasks, TUI dashboard rows | OK |
| What is stuck? | `open_correlations` (ledger/store.py:379), `paa status` awaiting_reason | OK |
| What failed? | `paa ledger <id>` chain (main.py:229+), run-row `error_detail` — but no CLI reads run rows | Partial (F-19-02) |
| Why? | `paa pipeline trace`, span tree with error.type, observe bundle `classification.notes` | OK |
| What did it cost? | Task lineages: ledger EXECUTION_COMPLETED → projection (`paa status` tokens). Run rows: **never populated**; `ProviderUsage` unconsumed | Gap (F-19-02, corroborates F-13-05) |
| Which model? | Run row `model_used` — **always NULL** in production | Gap (F-19-02) |
| Permissions? | `paa doctor` mode row; recorder policy_config chain event + proxy denials | OK |
| Retry-safety? | `resume="none"` declarations, recovery sweep outcomes, `paa record verify` | OK |
| Is the daemon healthy? | **No code answers this**; `/health` hardcoded ok, doctor is a separate process | Gap (F-19-07) |

Severity discipline notes: the recorder's no-auth-on-purpose posture (src/paa/recorder/proxy.py:34-41) and the unkeyed chain's limits are partly documented trade-offs; F-19-06 is filed because the code claims *more* than the mechanism delivers ("breaks only visibly"), not because an unkeyed chain exists. Correlation ids never break across a managed boundary — the invariant holds (execution path 2).

## Unresolved concerns

1. **F-19-02 × agent-13:** the run-row dead end and the `ProviderUsage` dead end are two halves of one accounting gap; the orchestrator-side fix (who computes `tokens_consumed`/`model_used` for the row) belongs to wave-3/agent-13's findings — I only verified the observability side never receives them.
2. **F-19-07 × agent-06:** doctor/daemon health overlaps agent-06's assignment; I scoped to the `/health`+`doctor` code paths only and did not audit the queue backends' own health semantics.
3. **Ledger attestation of bundles:** the observe bundle's tamper-evidence rests on the ledger COMPLETED row's `bundle_sha256`; whether the ledger itself is signature-anchored (vs digest-chained like the flight record) was not in my scope — if the ledger is unkeyed too, the bundle's tamper-evidence weakens to the same adaptive-attacker caveat as F-19-06.
4. **Span-ring retention vs run-row joins:** run rows reference trace ids the 2,048-span ring may have already dropped (tracing.py:60, 302-305); nothing marks a run row "spans evicted". A consumer joining old rows to spans will silently find nothing — flagged here rather than as a defect since the bound is documented in-code.
5. **`ObservabilitySettings.enabled=False`** still mints trace ids and opens run rows whose spans are never retained (tracing.py:298-301); whether that combination is intended (ids for correlation, no spans) deserves an owner's decision.
6. **Recorder `--env` override of `PAA_RECORD_*`** (src/paa/recorder/core.py:250-251) can repoint the harness's proxy stanza; judged operator-controlled and folded into F-19-04, but a stricter separation might be warranted.
