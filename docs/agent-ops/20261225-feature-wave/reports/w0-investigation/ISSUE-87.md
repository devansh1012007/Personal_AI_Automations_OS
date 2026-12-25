# Issue #87 investigation — stop silent failures: run-level status for skips / dry-runs / unsandboxed steps

Task ID: W0-87 (read-only investigation, wave 20261225-feature-wave).
Repo clone: `/home/z/my-project/work/PAA` (Python 3.12, src-layout `src/paa`, tests in `tests/`).
Issue file: `issues/87.md` — "Stop silent failures: show skipped, dry-run, and unsandboxed steps in CLI and TUI output" (author devansh1012007, opened 2026-12-21; labels enhancement, priority: medium, area: agents).

---

## Summary verdict

**The gap that remains after PR #231/#106 is a *rollup label + surfacing* problem, not a status-vocabulary problem.** #106 already minted the host-only `NOT_IMPLEMENTED` status and made a stub-backed composition aggregate to a non-success (`src/paa/pipelines/compose.py:700-707`, merge commit `741aa6f3` "fix(pipelines): mint host-only NOT_IMPLEMENTED status for stub workers (#106)", on `main`). The three named silent-failure sources are in three different post-merge states:

| Source (issue #87's words) | State today | What is still silent |
|---|---|---|
| "the WorkerCell fake success" | **Partly fixed by two other commits**: no-sandbox dispatch now fails closed (`src/paa/agents/reasoning.py:549-565`, commit `1cac1def` "fix(agents): fail closed when worker sandbox is missing"); stub *composition* children roll to `not_implemented` (#106). | The **success path** still can't tell executed from not-executed work: a step run through the `DryRunSandbox` (backend `dryrun`, `src/paa/config.py:553`) returns a canned `exit_code=0` (`src/paa/sandbox/dryrun_backend.py:141-153`) which `WorkerCell` reports as plain success — telemetry carries only `peak_rss_mb`, no backend/isolation fact (`src/paa/agents/reasoning.py:607-623`). This is the issue title's "unsandboxed steps". |
| "the dry-run curator" | Wired and disciplined: first daemon tick is a forced dry-run preview, warnings logged (`src/paa/daemon.py:613, 663-678`; `src/paa/memory/curator.py:266-268`). | **Invisible everywhere a user looks**: log lines only — nothing in the ledger, `paa doctor`, the TUI dashboard, or reports says curation/retention/tier sweeps are in dry-run (the safe defaults: `TierSettings.dry_run=True` `src/paa/config.py:957`, `RetentionSettings.dry_run=True` `src/paa/config.py:1014`). The only display today is the chat-TUI curator line (`src/paa/tui/chat/wiring.py:305-322`). |
| "the unused `dry_run` flag" | **Stale claim**: both config flags are consumed (tier: `src/paa/memory/curator.py:170` → `src/paa/memory/tier.py:164,235-236`; retention: `src/paa/daemon.py:481`). They were already consumed at issue-filing time (verified at commit `e2b0ee5e`, 2026-12-21). | What is actually unused: **no run-summary surface consumes them** — CLI run summaries, TUI dashboard, `paa observe`, and reports never show a dry-run flag; the flags are read only by the sweep engines and one chat-TUI line. |

**Recommended shape**: derive a run-level label (`completed` / `completed-with-skips` / `dry-run`, pass-through for `failed`/`needs_human`/`not_implemented`) **at print time from existing ledger rows** — do not add a `PipelineStatus` enum member, do not mint EventTypes, do not widen the frozen wire. The flags needed to derive it already ride, or can ride as *additive payload fields on existing events* (the ADR-0054 precedent: "deliberately on the *existing* vocabulary rather than a new `EventType`" — `src/paa/pipelines/journal.py:40-51`).

---

## The three sources today (file:line, post-#231 state)

### (a) WorkerCell — `src/paa/agents/reasoning.py:511-623`

- No-sandbox → **honest failure** since commit `1cac1def` (2026-12-23): `AgentResult.failure(...)` with telemetry `{"no_sandbox_configured": True, "step_executed": False}` (`reasoning.py:549-565`).
- Sandbox ran but failed/timed out → failure (`reasoning.py:595-605`).
- Sandbox ran clean → success carrying `stdout`, `exit_code`, `workspace_path`, telemetry `peak_rss_mb` only (`reasoning.py:607-623`).
- **The remaining hole**: `SandboxResult` itself carries `backend` and `isolation_level` (`src/paa/sandbox/dryrun_backend.py:150-151`), but `WorkerCell` ignores both. With `PAA_SANDBOX__BACKEND=dryrun` (`src/paa/config.py:553`), `DryRunSandbox.run` records the invocation and returns the canned success (`dryrun_backend.py:97-153`) — a planning-only run reads identically to real execution all the way to `MUTATION_COMMITTED`.
- Per-step ledger row: `EXECUTION_COMPLETED` payload = `step_index`, `tokens_consumed`, `resource_usage` (`src/paa/pipelines/builtin.py:1043-1054`), where `resource_usage` is bounded by `_resource_usage_payload` (`builtin.py:783-799`). No backend/dry-run fact lands in the ledger today.

### (b) The dry-run curator — `src/paa/memory/curator.py:176-268` + `src/paa/daemon.py:611-680`

- `MemoryCurator.run_maintenance(..., dry_run: bool = False)` (`curator.py:176-182`): preview pass counts what it *would* remove, deletes nothing; logs `curator.dry_run_preview` warning + `curator.maintenance_completed` with `dry_run=` (`curator.py:266-268`).
- The daemon forces the first tick of its lifetime to a dry-run preview: `dry_run = not self._curate_preview_done` (`daemon.py:613`), preview flag **in-memory only** (`daemon.py:98`), incomplete previews stay in preview and warn (`daemon.py:663-678`).
- Retention tick mirrors it: `dry_run = settings.dry_run or not self._retention_preview_done` (`daemon.py:478-491`), flag in-memory (`daemon.py:104`).
- Tier sweep inside the DECAY phase composes `TierSettings.dry_run` (default **True** = report-only forever until the operator flips it): `curator.py:163-172`, gating at `tier.py:164, 235-236`.
- **Nothing of this is user-visible**: `paa doctor`'s table has no curation/retention row (only sandbox/capture-tier rows with their own dry-run honesty — `src/paa/cli/main.py:947-960, 1244-1262`); the TUI dashboard doctor likewise (`src/paa/tui/dashboard.py:486` shows only the sandbox "none (dry-run)" row); the ledger has no daemon-maintenance lineage at all.

### (c) The "unused `dry_run` flag" — `src/paa/config.py:957` (TierSettings), `src/paa/config.py:1014` (RetentionSettings)

- Both consumed by the engines (citations above). The issue's literal wording is stale; the defensible reading — and the one that matches the issue title ("show skipped, dry-run, and unsandboxed steps in CLI and TUI output") — is that the flags are **unused by every visibility surface**: no CLI run summary, TUI panel, `paa observe` item, or report item reads them. The single existing display is the chat-TUI memory panel's curator line: `"curator: … · tier sweeper dry_run={dry_run}"` (`src/paa/tui/chat/wiring.py:305-322`, pinned by `tests/tui/test_wiring.py:238-261`).

---

## Run completion print surfaces (file:line)

Where a run's completion is decided and printed today — the exact lines an implementer must extend:

**Decision points**

| What | Where |
|---|---|
| Composition rollup precedence `needs_human > failed > not_implemented > completed` and the aggregate summary text ("N delegation(s): x completed, y failed, z needs human, w not implemented") | `src/paa/pipelines/compose.py:700-717` |
| Stub runner (host-only `NOT_IMPLEMENTED`, `metrics["stub"]=True`) | `src/paa/pipelines/compose.py:852-859` |
| Task-run `ok` / exit code: `ok = outcome.ok` or `status is PipelineStatus.COMPLETED`; `exit_code = 0 if ok else 1`; closes the execution-run row | `src/paa/runtime.py:920-941` |
| Execution-run row status vocabulary `OK / ERROR / IN_FLIGHT` (derived from `exit_code`) | `src/paa/observability/runs.py:101-115` |
| Observe pipeline: `status = COMPLETED if clean else FAILED` | `src/paa/observe/pipeline.py:371` |

**CLI summary lines (the prints)**

| Door | Line(s) |
|---|---|
| `paa run` (task door) — `phase: <phase>` / `status: <status.value> <summary>` | `src/paa/cli/main.py:369-384` |
| `paa status` table (phase/steps/validation rows) | `src/paa/cli/main.py:391-423` |
| `paa runs list` status column; `paa runs show` trace JSON | `src/paa/cli/main.py:1592-1602` (status at `:1595`), `:1626` |
| `paa pipeline run` → task pipeline (prints phase/error) | `src/paa/cli/pipeline.py:527-531` |
| `paa pipeline run` → coder tool-loop: `[colour]status.value[/colour] summary` + correlation/session | `src/paa/cli/pipeline.py:736-748` |
| `paa pipeline run builtin.manager`: aggregate status + per-child lines + exit 1 when not COMPLETED | `src/paa/cli/pipeline.py:839-854` |
| `paa pipeline run builtin.observe` door: `state … exit=… … ms` | `src/paa/cli/pipeline.py:891-896` |
| acp-client door | `src/paa/cli/pipeline.py:953-966` |
| improve door | `src/paa/cli/pipeline.py:997-1004` |
| mcp-host door | `src/paa/cli/pipeline.py:1041-1043` |
| `paa pipeline trace` (per-lineage rows; run-row detail = `pipeline` or `status`) | `src/paa/cli/pipeline.py:1053-1106` (detail at `:1088`) |
| `paa observe` (state/exit/duration line + §6.2 eleven-item block + bundle/correlation tail) | `src/paa/cli/observe.py:216-249` (state line `:220-224`, §6.2 block `:237-240`) |

**TUI**

| Surface | Where |
|---|---|
| Dashboard task table (columns id/phase/mod/att/tok/goal — per-task `phase`, no run rollup) | `src/paa/tui/dashboard.py:163-181` |
| `status` command panel (per-lineage: phase, steps, validation, awaiting, policy) | `src/paa/tui/dashboard.py:369-403` |
| Doctor panel's sandbox row "none (dry-run)" | `src/paa/tui/dashboard.py:486` |
| Chat-TUI curator line (tier `dry_run` — the one existing flag surface) | `src/paa/tui/chat/wiring.py:305-322` |

**Observe / report**

| Surface | Where |
|---|---|
| `RunReport` model: `state`, `bundle_id`, `exit_code`, 11 items; renderer is a pure function; report layer may never import `paa.cli.*` | `src/paa/report/model.py:98-116` (layering rule `:1-23`); `REPORT_ITEMS` `:58-72` |
| The 11 §6.2 labels are pinned to exactly eleven, in spec order | `src/paa/report/model.py:58-72`; golden test `tests/report/test_render.py:148-186` |
| Observe §6.2 builder (item 1 "Outcome and run ID" = `{state} · run {run_id}`) | `src/paa/cli/observe.py:252-296` |
| Report builders for the other doors | `from_record_outcome` / `from_thread_record` / `from_verification` — `src/paa/report/model.py:43-52` exports; record door print `src/paa/cli/record.py:415-417`; thread door `src/paa/cli/thread.py:480-482`; verify door `src/paa/cli/attest.py:515-518` |

**Ledger rows that already encode skips (derivation inputs)**

- `PIPELINE_RUN_COMPLETED` payload carries `status` + arbitrary `metrics` — `src/paa/pipelines/journal.py:300-312`. For compositions the metrics carry `delegations`, per-status counts (`completed`/`failed`/`needs_human`/`not_implemented`) and per-child rows (`children` with `status`+`summary`) — `src/paa/pipelines/compose.py:671-716`; the stub child carries `metrics={"worker":…, "stub": True}` — `compose.py:852-859`. **This is already enough to derive "completed-with-skips"/"not_implemented" for pipeline runs with zero ledger changes.**
- `EXECUTION_COMPLETED` (per step) is where a *dry-run/unsandboxed* step fact would land — additive payload field, existing event type (`builtin.py:1043-1054`).
- There is **no** `SKIPPED` EventType and no skip row for skipped *stages*: a `None` stage slot means "skip this stage" (`src/paa/pipelines/builtin.py:311-326`) and critic `None` is the documented "skip critique … no event, auto-pass" (`builtin.py:1116-1124`). These skips leave no ledger row today — an honest label must be derivable from the *stage configuration* the run was composed with (knowable at composition time), not from a new event.

---

## Recommended plan

### Derive vs store — decision: **derive at print time; additive payload fields only where a fact is missing**

Rationale (the repo's own doctrine): "the ledger is the truth … Everything else must be replayable. If you add state that isn't derivable from events, it needs a snapshot and a recovery rule" (`AGENTS.md:77-96`). The run-level status is fully derivable from rows that already exist (`PIPELINE_RUN_COMPLETED.status/.metrics`, per-step `EXECUTION_COMPLETED`, composition `children`). Storing a new rollup field would (a) duplicate derivable state, (b) tempt a new `PipelineStatus` member that #106's design explicitly fences against widening the frozen wire (`src/paa/pipelines/base.py:318-342` — "the child-facing wire vocabulary is frozen at three"; pinned by `src/paa/pipelines/sandboxed.py:137` `_RESULT_STATUSES` and the RPC host fold `src/paa/pipelines/rpc_host.py:1112`), and (c) require the docs/report goldens to change for no new information. Prior session wisdom stands: **no new EventTypes.**

### Status vocabulary to use

One presentation-layer label set, derived, not stored:
`completed` · `completed-with-skips` · `dry-run` · `not_implemented` · `failed` · `needs_human` (pass-through of the existing `PipelineStatus` words where no skip/dry-run fact exists; `dry-run` when the run's steps executed on the dry-run/`NONE`-isolation backend or the maintenance tick previewed). Do **not** add members to `PipelineStatus` (`base.py:318-342`) and do **not** touch `TaskPhase` or `ExecutionRun.status` (`OK/ERROR/IN_FLIGHT`, `observability/runs.py:101-115`).

### Exact files / functions

1. **One derivation helper, stated once** — e.g. `rollup_label(status: PipelineStatus, metrics: Mapping[str, Any]) -> str` in `src/paa/pipelines/base.py` next to `PipelineStatus` (importable by `cli`, `tui`, `observe`, `report` without breaking the report layer's no-cli-import rule — `report/model.py:1-23`). Rules: non-COMPLETED statuses pass through; `COMPLETED` + any skip marker in `metrics` (`children[].status != completed`, `stub`, `not_implemented` counts, dry-run backend facts) → `completed-with-skips`; all steps on the dry-run backend → `dry-run`.
2. **Ledger flags (additive payload fields only, ADR-0054 precedent `journal.py:40-51`)**:
   - `WorkerCell` success path: carry `backend` and `isolation_level` (already on `SandboxResult`) into `AgentResult.telemetry` (`reasoning.py:607-623`) → into the `EXECUTION_COMPLETED` payload via `_resource_usage_payload` or a sibling field (`builtin.py:783-799, 1043-1054`). This makes "unsandboxed steps" derivable from the ledger for task runs.
   - Composition runs need **zero** new ledger writes — `journal.run_completed(status, metrics)` already carries everything (`journal.py:300-312`).
3. **CLI prints** (append the label beside the existing status word, keep exit codes unchanged): `src/paa/cli/pipeline.py:744, 843-846, 892, 956, 998, 1042`; `src/paa/cli/main.py:371/384`; `src/paa/cli/observe.py:220-224`.
4. **TUI**: one line in `render_status` (`src/paa/tui/dashboard.py:386-398`) — `rollup: <label>`; optionally a muted annotation on the task table's phase cell is riskier (table pins) — prefer the status panel. The dashboard doctor panel can grow one "maintenance" row citing the two config flags, mirroring the chat-TUI curator line (`tui/chat/wiring.py:305-322`).
5. **Observe + reports**: enrich **item 1's value text** (`cli/observe.py:295-296`; the report item 1 builders in `report/model.py`) with the rollup label. **Do not add a 12th item** — `REPORT_ITEMS` is asserted to be exactly eleven (`report/model.py:72`) and the render golden pins 11 lines (`tests/report/test_render.py:148-186`).
6. **Curator / retention dry-run honesty** (source (b)/(c)): *not* a ledger change (no daemon lineage exists; a new EventType is out of scope). Add two rows to `paa doctor`'s table (`src/paa/cli/main.py:947-960` neighborhood): e.g. `retention: dry-run (PAA_RETENTION__DRY_RUN=0 to arm)` and `tier sweep: dry-run` read from `get_settings()`; mirror one line in the TUI doctor panel. The daemon's *in-flight* preview state (`daemon.py:98,104`) is process-local and cannot be read by a doctor built from a fresh runtime — surface the configured flags, and keep the per-tick `dry_run=` log lines as the live signal (`daemon.py:651-656, 679`).
7. **`paa runs list` / `runs show`** (optional but cheap): render the derived label in the status column area or the trace JSON consumer — the column prints `row.status` (`OK/ERROR/IN_FLIGHT`, `cli/main.py:1595`); deriving skips there needs a ledger join the door doesn't do today — treat as a follow-up, not wave-one.

### Tests the implementer must update deliberately (pins on the summary surfaces)

| Pin | What it pins |
|---|---|
| `tests/cli/test_pipeline.py:802-844` (`test_manager_runs_two_delegations_end_to_end`) | "not_implemented" in stdout, "2 delegation(s)", children lines, correlation tail, trace shows `PIPELINE_RUN_COMPLETED` + `not_implemented` — the manager door's summary shape. |
| `tests/cli/test_pipeline.py:846-887, 890-924` | Refusal texts; overlay + `not_implemented` exit-1 contract. |
| `tests/cli/test_pipeline.py:423-449` | Coder summary escapes markup (the summary IS the model's final text). |
| `tests/cli/test_pipeline.py:514-570` | Task pipeline through the runtime; failed chat turn writes `run_failed` not `run_completed`. |
| `tests/cli/test_cli.py:308-329, 230` | `phase: FAILED` print; `correlation:` line format. |
| `tests/observe/test_cli.py:43-96, 144-179` | `clean_exit` surface, `--json` metrics, pipeline-trace of an observe lineage. |
| `tests/report/test_render.py:148-186` | **The eleven-item golden** — exactly 11 numbered lines in spec order; any report change that adds lines breaks it. |
| `tests/report/test_render.py:188-231` | Named absences (`present=False` + reason). |
| `tests/tui/test_dashboard.py:86-133, 181-227` | `render_status` content; doctor rows. |
| `tests/tui/test_wiring.py:238-261` | Chat-TUI curator line `dry_run=True` (degrade redaction). |
| `tests/pipelines/test_compose.py:704-760, 765-1036` | Aggregation, stub marking, `not_implemented` counts/children, precedence. |
| `tests/pipelines/test_sandboxed.py:266-277`; `tests/pipelines/test_rpc_host.py:455-461` | **Frozen wire vocabulary** — a child emitting `not_implemented` folds to FAILED; never widen. |
| `tests/cli/test_doctor.py:349-360` | Doctor's dry-run suffix text. |
| `tests/cli/test_runs_cli.py:80-116` | Runs list/show telemetry rendering. |
| `tests/daemon/test_maintenance_loop.py` | First tick previews (`dry_run` True). |

---

## Risks & conventions

- **Gates** (AGENTS.md:22-33): `ruff check src tests` (line-length 100, `S` on), `mypy src` (`strict = true`, `warn_unreachable`), `pytest tests/ -q`. No Makefile/pre-commit — CI enforces.
- **No new dependencies** (optional extras are never imported at module scope in core paths — AGENTS.md:104-108).
- **README status block**: regenerate with `python scripts/status.py --write` whenever src/tests file counts change (`scripts/status.py:1-30`; the block itself at `README.md:329`). New source files (e.g. a `rollup.py`) trigger this.
- **Event-vocabulary blast radius** (AGENTS.md:88-93): adding an `EventType` touches `core/types.py`, `ledger/replay.py` (`_PHASE_MAP`/`_NO_PHASE_CHANGE`), emitters, recovery, and the conformance suite — avoid entirely; additive payload fields on existing events are the sanctioned pattern (`journal.py:40-51`).
- **Frozen wire**: `_RESULT_STATUSES` literal (`sandboxed.py:137`) and the RPC host fold (`rpc_host.py:1112`) must never learn host-only words (`base.py:318-342` docstring). A *presentation label* never crosses the wire.
- **Schema parity**: if any column is added anywhere, both `storage/relational/schema_sqlite.sql` and `schema_postgres.sql` must change together (`tests/storage/test_schema_parity.py`) — the plan above needs no column.
- **Docs-reference lock**: `tests/conventions/test_docs_references.py` fails the build on any stale `path:line` citation in `docs/`, `README.md`, `AGENTS.md` — new prose citing the new helper must cite live lines.
- **Report layering**: `paa.report` may import from `recorder`/`attest`/`observe`/`thread` but **never** `paa.cli.*` (`report/model.py:1-23`) — put the helper in `pipelines` or `report`, not cli.
- **Markup safety**: every new printed line that interpolates run data must escape it (the pinned patterns at `cli/pipeline.py:740-746, 840-851`; TUI `Text(...)` discipline `dashboard.py:130-181`).
- **Conventions tests** in `tests/conventions/` (import guards, TUI collection guard) apply to any new module.

## Scope boundary

- **No new `EventType`, no new `PipelineStatus` member, no wire change** — the rollup is a derived label; #106's design is taken as given and built upon.
- **Do not change pipeline engine core semantics**: the precedence roll (`compose.py:700-707`), `Runtime.run` exit-code derivation (`runtime.py:939-940`), and the CLI's "only COMPLETED is success → exit 0" contract stay untouched; `completed-with-skips` is a *success with a visible caveat*, exit 0.
- The improve-wave follow-up named at `compose.py:840-848` (wiring real one-shot drivers per worker) will replace stubs over time — the rollup must be derived from rows, not from "stub runner presence", so it stays correct as drivers land.
- Curator/retention honesty is a doctor/TUI row + existing logs, not a ledger write.

## Open questions

1. **Task-lineage runs** (`paa run` prints only `phase:`) — does the rollup label apply there too, or only pipeline doors? Task skips (critic `None` auto-pass, `builtin.py:1116-1124`) leave no ledger row; the honest label needs the composed stage configuration — decide whether wave one covers task doors or only pipeline/observe doors.
2. **Exit code for `completed-with-skips`**: recommend 0 (caveat, not failure) — #106 deliberately made `not_implemented` exit 1; confirm the maintainers want skips treated softer.
3. **`dry-run` label vs `completed-with-skips` for supervised planning runs** (DryRunSandbox steps): the issue lists both words; propose `dry-run` when *all* executing steps were dry-run, `completed-with-skips` for mixed runs.
4. Where exactly the helper lives (`pipelines/base.py` vs a `report`-side function) — constrained by the report layering rule; small, but decide once.
5. Whether `paa runs list` should show the label (needs a ledger join the door lacks today) — defer or include.
6. The issue's "unused `dry_run` flag" is factually stale — confirm with the issue author whether they meant the visibility gap (this report's reading) or a specific flag they believed dead.
