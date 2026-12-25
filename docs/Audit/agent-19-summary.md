# Agent 19 Audit Summary — Observability, Metrics, Observer & Flight Recorder

**Full report:** `agents/agent-19-observability.md` (39,264 bytes) · **Skill:** `skills/agent-19-observability/SKILL.md`

## Scope
Audit logging, metrics, tracing, correlation IDs, and the evidence-capture surfaces (T1 observer, flight recorder): are they wired end-to-end and truthful, or defined-but-dead?

## Assigned primary scope
- src/paa/observability/
- src/paa/observe/
- src/paa/recorder/
- src/paa/cli/observe.py
- src/paa/cli/record.py
- tests/observability/
- tests/observe/
- tests/recorder/

## Files reviewed (report lists ~39 referenced entries; exact list in full report)

## Findings summary
**Total: 12** — Medium: 6, Low: 3, High: 2, Nit: 1

## Key findings
- **F-19-01** — The entire metrics subsystem is dead in production — all 17 declared RFC §10.1 series plus `span_duration_ms` have zero emission sites
- **F-19-02** — Execution-run rows are a dead end: cost/model/resource/telemetry/skill columns are never written, the reads have no production consumers, and the optimiser's history signal is permanently empty
- **F-19-03** — `verify_record().ok` can be True for a tampered record: unclassified chain defects are ignored by the verdict
- **F-19-04** — `paa record run --env` accepts containment-defeating keys (`PATH`, `LD_PRELOAD`, …) that the observe door refuses, downgrading the sandbox env for the recorded harness
- **F-19-05** — One oversized journal event permanently wedges the record: `_tail_sha256`'s 1 MiB window cannot re-parse a >1 MiB last line, so every later append is refused and the run can never finalise
- **F-19-06** — The flight record's post-attestation tail is unanchored: an adaptive local writer can rewrite the finalised event and summary invisibly, contradicting the stated integrity claim
- **F-19-07** — `/health` always reports `status="ok"` and never probes subsystem liveness; a crashed daemon loop is invisible to it and to `paa doctor`
- **F-19-08** — Harness argv enters the durable evidence chain — including the signed, portable attested bundle — with no redaction, contradicting the runtime's own opaque-secret rule
- **F-19-09** — Declared retention is unenforced and logs are unbounded: `trace_retention_days`/`purge_older_than` have no scheduler, and the chat surface's `runtime.log` grows forever
- **F-19-10** — The observe bundle's large-output story is half-capped: transcript and git diff are capped, but the manifest diff, git status (by lines, not bytes) and commit list are not; the workspace walk is synchronous
- **F-19-11** — Correlation-to-log binding exists on exactly one door: `bind_correlation` fires only inside `Runtime.run`, so pipeline/chat log lines carry no correlation_id, and three of the module's exported helpers have zero consumers
- **F-19-12** — Console-rendered log lines can be forged by multi-line values: the structlog chain has no redaction/escaping processor and `PaaError.__str__` embeds `details` verbatim

## Tests inspected
Read in full: `tests/observability/test_correspondence.py` (279 LOC — real `Runtime.build` + scripted model; asserts span↔ledger↔run-row join, failure half, per-run rows), `tests/recorder/test_record.py` (267 LOC — chain, timestamps-in-hash, tamper, torn tail, two-writer handoff, closed vocabulary, crash markers). Names/assertions reviewed for all others: `tests/observability/test_logging.py` (554 — id-as-field, override precedence, nesting restore, JSON opt-in, level, no-duplicate-processors, stdlib-shadowing), `test_metrics.py` (1,140 — percentile math incl. banker's rounding and monotonicity property), `test_runs.py` (1,502 — canonical trace id, normalisation, refusal, IN_FLIGHT/OK/ERROR, aggregates, fan-out avoidance), `test_tracing.py` (661 — BaseException hole pinned from both sides,...

## Conclusions
The observability package's *quality* is unusually high for its layer — the span/run-row/ledger correspondence is real and proven against a full runtime (test_correspondence.py), the T1 bundle is honest by construction (two-phase crash markers, explicit caps, `resume="none"` pinned), and the flight record's format discipline (fsynced hash chain, two-writer flock handoff, closed vocabulary) is implemented exactly as documented. The demo bundle `examples/observe-demo/paa-observe-demo-bundle.json` (repo root when audited; moved by #98) **matches the emitted schema exactly** — verified programmatically key-by-key against `ObserveBundle.to_json()` (all eight top-level sections and every nested key equal, zero diff) — and matches `docs/interfaces/observe-bundle.md`.

The systemic failure is *wiring, not craft*: **nothing in production feeds the metrics registry (F-19-01) and nothing reads the run rows it writes (F-19-02)**. Observability here is strong where it produces artifacts for humans (bundles, records) and inert where it promises signals (metrics, telemetry columns, optimiser stats). The operator-question map:

| Operator question | Answered by | Verdict |
|---|---|---|
| What is running? | `paa doctor` open_tasks (main.py:605), `/health` open_tasks, TUI dashboard rows | OK |
| What is stuck? | `open_correlations` (ledger/store.py:379), `paa status` awaiting_reason | OK |
| What failed? | `paa ledger <id>` chain (main.py:229+), run-row `error_detail` — but no CLI reads run rows | Partial (F-19-02) |
| Why? | `paa pipeline trace`, span...
