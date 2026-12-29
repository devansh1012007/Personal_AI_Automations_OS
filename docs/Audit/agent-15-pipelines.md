# Agent 15 — Pipeline Runtime: Registry, Slots, Journals, RPC Host, Conformance

## Scope assigned

- `src/paa/pipelines/` (15 files, 11,578 LOC — the largest module in the repo)
- `src/paa_pipeline/` (the frozen child SDK, wire-parity counterpart) — 482 LOC
- `tests/pipelines/` (18 files, 8,450 LOC) and `tests/runtime/` (3 files)
- Supporting documentation: ADR-0050, ADR-0052, ADR-0055, `docs/modules/pipelines.md`
- Skill checklist: registration lifecycle; slots/overlays tighten-only (ADR-0052); DAG/cycle detection; call journal completeness + ledger parity + growth bounds (ADR-0050); RPC host framing/errors/disconnect/concurrency/auth; sandboxed honesty; conformance vs real providers; packages/publish validation/signature/upgrade atomicity; builtin failure behavior; recovery at step N of M; ADR-0055 wire parity with `src/paa_pipeline/client.py`.

## Files actually reviewed (exact list, with LOC)

Fully read (every line):

| File | LOC |
|---|---|
| src/paa/pipelines/__init__.py | 71 |
| src/paa/pipelines/base.py | 536 |
| src/paa/pipelines/registry.py | 598 |
| src/paa/pipelines/slots.py | 514 |
| src/paa/pipelines/overlay.py | 364 |
| src/paa/pipelines/compose.py | 861 |
| src/paa/pipelines/builtin.py | 862 |
| src/paa/pipelines/journal.py | 594 |
| src/paa/pipelines/replay.py | 307 |
| src/paa/pipelines/rpc_host.py | 1,179 |
| src/paa/pipelines/sandboxed.py | 361 |
| src/paa/pipelines/conformance.py | 2,691 |
| src/paa/pipelines/packages.py | 1,654 |
| src/paa/pipelines/publish.py | 415 |
| src/paa/pipelines/scaffold.py | 571 |
| src/paa_pipeline/client.py | 438 |
| src/paa_pipeline/__init__.py | 44 |

**Total: 17 files, 12,060 LOC** (all 11,578 LOC of the assigned module plus the child SDK).

Targeted-depth supporting reads (cross-module evidence for findings/cross-checks): `src/paa/ledger/events.py:60-110` (idempotency key), `src/paa/ledger/store.py:114-150` (dedupe-returns-existing), `src/paa/ledger/replay.py:247-287` (attempts fold rule), `src/paa/ledger/recovery.py:425-439, 1230-1270` (sweep event set + retry ceiling), `src/paa/agents/orchestrator.py:502-595` (host failure path, `emit` default attempt=0), `src/paa/cli/pipeline.py` (run doors, ~lines 143-700), `src/paa/runtime.py:451-501` (manager dispatch), `docs/modules/pipelines.md` (Known gaps), `docs/adr/0050`, `0052`, `0055`.

## Execution paths traced

1. **Registration/selection**: `PipelineRegistry.__init__ → _scan_local/_scan_installed → list()/get()`; `select()` all four branches; `declaration_from_manifest` full closed-contract parse.
2. **Overlay lifecycle**: `load_overlay → _validate_params/_slots/_capabilities/_limits → Overlay freeze → tightened_limits`; production application in `cli/pipeline.py:run` (per-pipeline `honoured` map, `_refuse_unhonoured_overlay`, chat `min()` tightening, manager limits) and the Loop Console's lazy validation.
3. **Composition (layer 4)**: `run_composition → SubRunComposer.run_child` end-to-end: guards (cycle by name-stack, depth 8, sub-run count, wallet) → selection → grants-from-child-declaration → `halve_budget` wallet split → canonical-JSON validation → seq → replay decision table → `call_proposed` → runner → CancelledError/CONTROL_ERRORS isolation → `call_completed`/`call_failed`; `ManagerPipeline.run` aggregation; `CompositionHost` refusals; both production call-sites (`cli/pipeline.py:655-670`, `runtime.py:783-835`).
4. **Built-in (R2)**: `BuiltinPlanExecuteCritique.run` hydrate→plan→policy→execute→commit with per-stage park checks; `_execute_steps` retry loop (EXECUTION_STARTED/COMPLETED/VALIDATION_FAILED emissions, for-else retry-budget raise); `_critique` verdict path; `BuiltinPipelineFacade` grant checks, `submit_plan` node ceiling, `check_policy` gate consults, `commit` emission; orchestrator failure path (`orchestrator.py:521-536`); seeded `random()`/`now()`.
5. **Journal + replay (R3)**: `CallJournal._append → ledger.append` dedupe; `run_*`/`call_*` golden shapes; `fold_call_journal` precedence fold; `ReplayView.check` full decision table; `ServedToolResults` position-indexed tool queue; sweep close marker `interrupted`.
6. **RPC host (wire)**: `run() → _launch → _initialize (protocol/runtime-version/name checks) → _await_run_reply → _fold_run_result → _shutdown`; `_pump/_read_loop/_dispatch/_fail_pending`; `_serve_call` full order (seq monotonicity → replay → PROPOSED → token → budgets → execute → outcome); `cancel()` grace-then-tree-kill; `_stop_the_run` divergence stop; child SDK `serve()` conversation (initialize/run/cancel/shutdown, reply-vs-request routing, EOF). Wire parity checked method-by-method against `client.py`.
7. **Sandboxed adapter**: replay-at-seq-1, PROPOSED-before-effect, cancelled/failed shielded rows, result-shape fold, bounded summary/metrics.
8. **Conformance**: all seven runners plus `installed_conformance`; every n/a row's honesty reason; `every_builtin_conformance` gap rows; `NAMED_CONFORMANCE_RUNNERS` door.
9. **Packages/publish**: install flow all seven stages; git pinned-ref resolution incl. moving-branch refusal; hub vouch check (entry signature → served-manifest agreement); `_check_packaged_manifest` identity cross-checks; uninstall-on-RED/unapproved zero-trace path; `_stage` overwrite; publish flow (key generation/0600, signing, compatibility floor, local-hub-only).
10. **Recovery interplay**: `ReplayView` fold → `recovery.py` ceiling (`attempts >= max_attempts`) → requeue; `ledger/replay.py:284` attempts-increment rule; `builtin.py` retry-attempt restart on resume.
11. **Cross-checks of wave-1 findings**: agent-03 F-03-04 and agent-02 F-02-02 verified from the pipelines side (see F-15-03, F-15-04).

## Findings

### [F-15-01] Production composition runs stub workers; the ledger records COMPLETED for delegations that never executed
- Severity: High
- Confidence: confirmed
- Category: consistency / honesty
- Component: pipelines.compose / cli / runtime
- Location: src/paa/pipelines/compose.py:937-955 (stub runner); src/paa/cli/pipeline.py:820 (`runners = default_host_runners(registry)`); src/paa/runtime.py:1056 (`runners=default_host_runners(registry)`)
- Root cause: `default_host_runners` — the only runner table both production composition doors use — mints a runner that returns `PipelineResult(status=COMPLETED, summary=f"delegation received by {run.name}")` without executing anything (compose.py:783-788). The docstring admits "Wiring the full one-shot drivers per worker is the improve-wave follow-up", but the consumers present it as real delegation: the CLI driver's docstring (cli/pipeline.py:600-602) claims "The workers are the registered builtins' own one-shot drivers".
- Trigger: any `builtin.manager` run through either production door, e.g. `paa pipeline run builtin.manager '{"delegations":[{"pipeline":"coder.tool-loop","goal":"fix the test"}]}'`.
- Expected: a journalled `sub_run` COMPLETED row attests the child actually ran (the ledger-is-the-truth invariant).
- Actual: every delegation resolves COMPLETED with `metrics={"worker": name}`; the aggregate reports "2 completed"; `PIPELINE_CALL_COMPLETED` rows carry stub payloads. `tests/pipelines/test_compose.py` pins the contract only against scripted *real* workers — the stub path is the one never tested end-to-end.
- Impact: the composition surface is a simulation that records success for work that did not happen; `paa pipeline trace` / `Runtime.run` aggregates mislead.
- Recommended fix: wire the per-builtin one-shot drivers as runners, or mark stub results so they cannot be mistaken for execution (e.g. `metrics={"stub": true}` or a failed status), and fix the CLI docstring.
- Missing test: a production-door test with `default_host_runners` asserting the child rows reflect actual worker execution — it would fail today.

### [F-15-02] The wire transport re-executes `ctx.use_skill` on resume — no journal row, no fingerprint, no D-6 protection (ADR-0050 rule 3 violated by the frozen protocol)
- Severity: High
- Confidence: confirmed
- Category: correctness / replay-integrity
- Component: pipelines.rpc_host
- Location: src/paa/pipelines/rpc_host.py:798 (`"ctx.use_skill": _WireMethod("use_skill", Capability.USE_SKILL, False)`), :1844-1851 (replay check — gated on `spec.journalled`, so `use_skill` skips it), :1899-1962 (only journalled methods get PROPOSED/outcome rows); src/paa/pipelines/replay.py:155-157 (`record is None → EXECUTE`)
- Root cause: `use_skill` consumes a `seq` but is never written to `PIPELINE_CALL_*` (the docstring delegates its journaling to the facade's `TOOL_CALL_*` vocabulary). On a resumed run, `ReplayView.check(seq, "use_skill", …)` finds no record and returns `EXECUTE`, so the host re-executes the tool. The transcript-serving mechanism the in-process coder path uses (`ServedToolResults`, src/paa/pipelines/replay.py:370) is not wired into `RpcPipelineHost` at all — no `served` parameter, no `ToolSequenceDivergedError` on the wire.
- Trigger: an out-of-process pipeline crashes mid-run after issuing mutating tool calls; recovery re-drives the run; the child re-issues `ctx.use_skill` at the same seqs.
- Expected: per ADR-0050 rule 3, a mutating call the record cannot speak for is refused `-32008` or served from the record — never silently re-executed; divergence also cannot detect a re-issued *different* tool at a recorded seq (no fingerprint).
- Actual: every re-issued tool call executes again; a diverging child can run different tools at the same seqs with no `PIPELINE_RUN_DIVERGED`.
- Impact: duplicate effects (double commit, double write) on the resume path for wire pipelines. Dormant today only because `RpcPipelineHost` has no production caller (tests + shell example only; verified by grep), but the gap is baked into the frozen `paa-pipeline/1` surface.
- Recommended fix: journal wire `use_skill` in `PIPELINE_CALL_*` (additive, permitted by ADR-0055) with name/args-hash as fingerprint and hash-only results, or pass a `ServedToolResults`/`TOOL_CALL_*`-based view into `RpcPipelineHost` and route use_skill through it before EXECUTE.
- Missing test: a wire resume test where a child re-issues `ctx.use_skill` after a crash — today it passes silently while re-executing the tool.

### [F-15-03] CRITIQUE_CONCLUDED is emitted without `attempt`, so a retried step's PASS verdict is idempotency-suppressed — committed lineages permanently carry FAIL verdicts
- Severity: High
- Confidence: confirmed
- Category: consistency / audit-integrity
- Component: pipelines.builtin
- Location: src/paa/pipelines/builtin.py:1120-1126 (emission has `discriminator=f"step-{index}"` but **no** `attempt=` → defaults 0); src/paa/ledger/events.py:78-102 (key = `correlation|type|attempt|discriminator`, payload excluded); src/paa/ledger/store.py:119-142 (duplicate key returns the *existing* row)
- Root cause: the critique row's idempotency key is identical for every retry of the same step (`attempt=0` implicit, discriminator step-scoped). The idempotency design (events.py:78-90) states retries are distinguished *by the caller bumping attempt*; `_critique` is the one stage emission that does not (EXECUTION_STARTED/COMPLETED/VALIDATION_FAILED all pass `attempt=attempt` at builtin.py:1062/:824/:840).
- Trigger: any step whose first critique returns non-PASS and a later retry's critique returns PASS — the common retry path.
- Expected: each critique round is a distinct row; the lineage shows FAIL then PASS before EXECUTION_COMPLETED.
- Actual: attempt 1's `CRITIQUE_CONCLUDED(verdict="PASS")` dedupes to attempt 0's row; the projection carries a single FAIL verdict for a step that was accepted, retried, and committed.
- Impact: audit-trail contradiction — the ledger says the critic rejected work that was committed. Independently **confirms agent-02's F-02-02** from the pipelines side; the root cause lives in this module, not the ledger.
- Recommended fix: pass `attempt=attempt` to the CRITIQUE_CONCLUDED emission in `_critique`.
- Missing test: `tests/pipelines/test_builtin.py` asserts event sequences but has no test that a FAIL→PASS retry records both verdicts under distinct keys.

### [F-15-04] Resume restarts step attempts at 0, so a resumed drive's rows dedupe against the crashed run's rows and the recovery retry ceiling can never trip — unbounded requeue/re-execute loop for deterministic early failures
- Severity: High
- Confidence: confirmed (mechanism code-traced end-to-end; trigger requires a deterministic pre-critique failure)
- Category: correctness / recovery
- Component: pipelines.builtin + ledger.replay/recovery interplay
- Location: src/paa/pipelines/builtin.py:1279-1289 (`for attempt in range(self._max_step_retries + 1)` — restarts at 0 every drive); src/paa/ledger/replay.py:220 (`attempts` increments only on *new* EXECUTION_STARTED rows); src/paa/ledger/recovery.py:1431-1437 (abandon ceiling reads `projection.attempts`); src/paa/ledger/store.py:119-142 (deduped append adds no row)
- Root cause: the retry counter is per-drive, not run-history-aware. If the original run crashed after `EXECUTION_STARTED(attempt=0, step-N)` but before `VALIDATION_FAILED(attempt=0, step-N)` (e.g. a deterministic exception inside the worker call), the resume's `EXECUTION_STARTED(0)` and the follow-on `EXECUTION_FAILED(attempt=1)` collide with existing keys and are suppressed — `attempts` never grows past 1, so `attempts >= max_attempts` (3) never fires; every sweep requeues the task, which re-executes the failing step (real worker calls, real tokens/effects) and fails identically, forever.
- Trigger: a task whose step N fails deterministically before any critique/VALIDATION row lands, plus repeated recovery sweeps requeueing it.
- Expected: either the resume continues the attempt numbering (the projection knows how many attempts were consumed), or recovery counts fully-deduped failed drives toward the ceiling so the task is abandoned.
- Actual: infinite requeue; ledger row count stops growing while the worker keeps being paid to fail.
- Impact: unbounded loop of real re-execution with no abandonment; the failure mode ADR-0050 calls "unrecoverable by policy" is silently repeated instead. **Independently confirms agent-03's F-03-04** — their phrasing "passes loop-local attempt=0" is half right: EXECUTION_STARTED *does* pass `attempt=attempt`; the defect is that `attempt` restarts at 0 on each resume, colliding with the original run's keys.
- Recommended fix: derive the starting attempt from the projection (`state.attempts`) in `_execute_steps`, or have recovery treat a drive that produced zero new rows as ceiling progress.
- Missing test: a resume test that crashes mid-step-0, drives recovery twice, and asserts the task is abandoned after max_attempts — today it requeues forever.

### [F-15-05] `Runtime.run`'s builtin.manager door enforces no pipeline scope on delegation
- Severity: Medium
- Confidence: confirmed
- Category: security / policy
- Component: pipelines.compose / runtime
- Location: src/paa/runtime.py:826-832 (`run_composition(...)` without `allowed=`); contrast src/paa/cli/pipeline.py:682 (`allowed=tuple(allow) if allow else None`); src/paa/pipelines/compose.py:346-352, 482 (scope enforced per child selection only when passed); compose.py:1006-1010 documents `allowed` as "the mandate's pipeline scope, enforced on every child selection"
- Root cause: the `Runtime._dispatch` manager path omits the scope, so a task recorded as `pipeline="builtin.manager"` can delegate to any registered pipeline regardless of the mandate that authorized the run.
- Trigger: a mandate whose pipeline scope excludes a child pipeline; the manager's decomposition names it.
- Expected: ADR-0052's authority rule ("authority limits pipelines (mandate scope)") holds transitively through `sub_run`.
- Actual: `select(name, registry, allowed=None)` at compose.py:393 accepts every registered name on this door.
- Impact: mandate-scope bypass at the composition layer on the task-run door (the CLI door enforces only when `--allow` is passed).
- Recommended fix: thread the task's recorded mandate scope into `run_composition(allowed=…)` in `Runtime._dispatch`, mirroring the CLI door.
- Missing test: a `Runtime.run` test with a scoped mandate and an out-of-scope manager delegation asserting `PipelineSelectionError`.

### [F-15-06] Installed-package staging is non-atomic; a crash mid-reinstall silently erases the working pipeline from the registry
- Severity: Medium
- Confidence: confirmed
- Category: reliability
- Component: pipelines.packages + registry
- Location: src/paa/pipelines/packages.py:1434-1455 (`_stage`: `shutil.rmtree(target)` → `mkdir` → per-file writes); src/paa/pipelines/registry.py:523-550 (`if not manifest.is_file(): continue` — a partial dir is skipped with **no** `local_errors` entry)
- Root cause: re-installing the same `(name, version)` destroys the previous staging before writing the new one, with no temp-dir swap. Between `rmtree` and completion of `_write_files` the staged directory is partial; the registry scan silently skips version dirs without a `pipeline.toml`, so the row vanishes and nothing names the broken state.
- Trigger: process crash/power loss during a same-version re-install.
- Expected: upgrade atomicity (stage into a temp dir, atomic rename), and/or record the partial staging in `local_errors` like every other off-contract state ("named, not silently dropped", src/paa/pipelines/registry.py:504-507's own rule).
- Actual: the previously working installed pipeline disappears from list/selection; the operator must notice by absence.
- Impact: silent loss of a runnable pipeline; contradicts the module's own zero-trace *refusal* design (a crash here is a half-write with no trace either way).
- Recommended fix: stage to `<version>.tmp` then rename; make `_scan_installed` name version dirs that exist but lack a manifest.
- Missing test: an install-flow test that interrupts `_stage` and asserts the registry either still resolves the old bytes or names the broken dir.

### [F-15-07] `ctx.commit` has no clearance enforcement anywhere, and a wire pipeline cannot even obtain clearance (policy.check/gate answer -32601)
- Severity: Medium
- Confidence: confirmed
- Category: security / policy
- Component: pipelines.builtin / rpc_host
- Location: src/paa/pipelines/builtin.py:977-996 (commit = grant check + MUTATION_COMMITTED emission only; docstring at :980-983 defers clearance enforcement "once the journal lands (P2/P3)"); src/paa/pipelines/rpc_host.py:1776-1784 (unknown method → -32601) vs :801 (`ctx.commit` servable); `_serve_call` performs no clearance correlation for commit
- Root cause: ADR-0051's "commit requires a POLICY_CLEARED covering the plan hash" is enforced nowhere in the platform: the in-process facade trusts first-party code, and the wire transport serves commit while the only operations that mint clearance are unservable — a wire child's commit can never be backed by a clearance, yet lands as `MUTATION_COMMITTED`.
- Trigger: an out-of-process pipeline calls `ctx.commit` (with its granted token) without any policy interaction; or an in-process pipeline commits before `check_policy`.
- Expected: commit refused (or degraded to a recorded no-op) unless the lineage carries a clearance matching the submitted plan.
- Actual: the commit is journalled and emitted as a real committed mutation.
- Impact: the platform's strongest policy gate is advisory at the exact seam (P3) that was supposed to make it enforceable; dormant (no production RPC driver) but part of the frozen v1 surface.
- Recommended fix: host-side commit correlation in `_serve_call`/`BuiltinPipelineFacade.commit` — require a POLICY_CLEARED row for the lineage, or make commit refused until `ctx.policy.check` is servable.
- Missing test: a wire test asserting `ctx.commit` without prior clearance is refused with a named error.

### [F-15-08] RunLimits are unenforced on every in-process path; ADR-0050's journal-growth bound holds only on the RPC transport
- Severity: Medium
- Confidence: confirmed
- Category: correctness / resource-limits
- Component: pipelines.base / builtin / compose
- Location: src/paa/pipelines/base.py:328-343 (`RunLimits` docstring claims "the facade's budget checks are always live regardless" — the built-in facade contains no budget checks); src/paa/pipelines/builtin.py (no max_calls/max_tokens/max_wall_s reference in the facade or pipeline); src/paa/pipelines/compose.py:379-388 (wallet keys checked `<= 0` but never decremented per call); src/paa/pipelines/rpc_host.py:1916-1935 (max_calls/max_sub_runs enforced per call on the facade surface, mirrored for the reshaped methods at :2126-2141); docs/adr/0050 (journal rows "bounded by the manifest's max_calls")
- Root cause: `max_calls` is treated as a grant-allocation quantity in composition (halved, never consumed) and is absent in the built-in facade; `max_wall_s`/`max_tokens` bind only via the sandbox session on the RPC/sandboxed paths.
- Trigger: an in-process pipeline with a declared `max_calls` that loops makes unbounded capability calls; every call adds PROPOSED+outcome rows.
- Expected: the manifest's `[limits]` bind every run (ADR-0052), and journal growth is bounded (ADR-0050).
- Actual: for in-process runs the numbers are decoration; the coder loop's own `max_steps` param is the only real bound. The conformance suite is honest about this (`builtin_conformance` budget row is n/a), but `base.py`'s claim is false as written.
- Impact: unbounded journal growth and unbounded model/tool spend are possible for manifest-declared pipelines without their own loop guards.
- Recommended fix: enforce `max_calls` (and wire `max_tokens`) in `BuiltinPipelineFacade` or the hosts; document the composition wallet as allocation-only.
- Missing test: a facade-level test asserting the call beyond `max_calls` raises BudgetExceededError for an in-process pipeline.

### [F-15-09] `_scan_installed` picks the last *lexicographic* version, so a multi-version staging can silently downgrade
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: pipelines.registry
- Location: src/paa/pipelines/registry.py:565-608 (`for version_dir in sorted(name_dir.iterdir())` … `self._installed[declaration.name] = …` — last write wins); contrast src/paa/pipelines/publish.py:284-287 (numeric `_version_tuple` ordering on the publish side)
- Root cause: version directories are sorted as strings and the final one overwrites the registry row. `"0.10.0" < "0.9.0"` lexicographically, so with both staged, 0.9.0 wins and 0.10.0 is unreachable. `docs/modules/pipelines.md` Known gaps admits "one version per installed name (the last scan wins)", but the *ordering rule* that picks the winner is the defect beyond the documented gap.
- Trigger: two staged versions whose string sort contradicts semver (0.9 vs 0.10, 1.9 vs 1.10).
- Expected: numeric ordering or an explicit multi-version refusal.
- Actual: silent downgrade to an older gated release with no `local_errors` row.
- Impact: an operator installing an upgrade can unknowingly keep running older bytes; bounded by both versions having passed the gates.
- Recommended fix: order version dirs by `_version_tuple` (lexicographic fallback) or refuse multi-version stagings.
- Missing test: `test_registry.py` has no two-version staging case.

### [F-15-10] Cross-source name collisions are silently shadowed, not named
- Severity: Low
- Confidence: confirmed
- Category: correctness / registration lifecycle
- Component: pipelines.registry
- Location: src/paa/pipelines/registry.py:576-598 (`list()` = builtins + local + installed), :600-604 (`get()` returns the first match); no conflict detection in `_scan_local`/`_scan_installed`
- Root cause: a local manifest whose name equals a builtin (or an installed package's) registers successfully and is then unreachable — `get()` always resolves the earlier row. The registry's own rule is that a bad manifest is "named, not silently dropped" (src/paa/pipelines/registry.py:495-500), but a *valid* shadowing one is dropped silently.
- Trigger: `PAA_HOME/pipelines/builtin.plan-execute-critique/pipeline.toml` with a matching `[pipeline].name`; or a local name colliding with an installed one (the runnable row loses).
- Expected: the collision recorded in `local_errors` (or the scan refused).
- Actual: `paa pipeline list` shows both rows, but selection silently prefers the shadowing one; no error anywhere.
- Impact: an operator can edit a local manifest believing it is live while the builtin answers; low exploitability.
- Recommended fix: detect resolved-name collisions across sources and record them in `local_errors`.
- Missing test: a registry test staging a builtin-named local manifest and asserting a named error.

### [F-15-11] The PIPELINE_* event-type set is maintained as two hand-synced copies
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: pipelines.journal + ledger.recovery
- Location: src/paa/pipelines/journal.py:95-105 (`PIPELINE_JOURNAL_EVENT_TYPES`) vs src/paa/ledger/recovery.py:422-430 (`_PIPELINE_EVENT_TYPES`)
- Root cause: journal.py's docstring says recovery "keeps its own copy in sync"; the two sets are identical today but nothing enforces it (no test, no shared constant — ledger deliberately does not import pipelines).
- Trigger: adding a new `PIPELINE_*` event type to `core.types` and one set but not the other.
- Expected: a pin proving the two agree on their shared members (the sweep's set is the authority for skipping, the journal's for reading).
- Actual: silent drift would make the sweep misclassify pipeline lineages while the journal reader includes/excludes rows.
- Impact: latent recovery misclassification; currently aligned.
- Recommended fix: a pin test asserting set equality (the same mechanism ADR-0055 uses for the protocol string).
- Missing test: equality assertion between the two sets.

### [F-15-12] `ctx.sub_run` over the wire drops the child's artifacts
- Severity: Low
- Confidence: confirmed
- Category: consistency / wire parity
- Component: pipelines.rpc_host
- Location: src/paa/pipelines/rpc_host.py:2530-2541 (returns `{"status", "summary", "metrics"}` only); contrast src/paa/pipelines/compose.py:594-604 (`_result_payload` includes `artifacts`) and src/paa/pipelines/rpc_host.py:1078-1137 (`_fold_run_result` keeps them for `pipeline.run`)
- Root cause: the wire fold of a sub_run result omits the `[{kind, sha256}]` artifacts ADR-0055 §5 names part of the frozen result vocabulary.
- Trigger: an out-of-process child calls `ctx.sub_run`; the composed child produces artifacts.
- Expected: in-process and wire sub_run return the same result shape (the freeze's "one wire, three users" rule).
- Actual: artifacts exist host-side but never reach the wire child; provenance breaks at the composition seam.
- Impact: minor today (no production wire driver) but a v1 contract asymmetry that grows more expensive after real children exist.
- Recommended fix: include `artifacts` in the wire sub_run result (additive within the major).
- Missing test: an RPC loopback test asserting child sub_run artifacts round-trip.

### [F-15-13] The conformance suite proves host bookkeeping discipline, never provider behavior — and the wire transport has no conformance runner at all
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: pipelines.conformance
- Location: src/paa/pipelines/conformance.py:148-164 (`_ScriptedModel`), :726-731 (`_FakeAgent`), echo chat model in `mcp_host_conformance`; :2649-2662 (`NAMED_CONFORMANCE_RUNNERS` — seven builtins only)
- Root cause: every double-run equality check drives scripted fakes, so the six checks prove the *host's* vocabulary discipline (row shapes, cancellation closure, secret hygiene, budget-by-rule) under deterministic inputs — by design, and the n/a rows are honest. But: (1) no check exercises a real model provider, so "the determinism a replay needs" is verified only where the pipeline is deterministic by construction; (2) `installed_conformance` runs only inside the install flow, and there is no conformance entry for `RpcPipelineHost` — the third "user" of the frozen protocol (ADR-0055) is held to none of the six checks, and the resume gaps (F-15-02) live exactly where the suite does not look.
- Trigger: any wire pipeline; any real-provider pipeline whose nondeterminism manifests at resume time.
- Expected: per ADR-0050, the harness "enforces [determinism] by running every pipeline twice and diffing the call sequence" — for the wire transport this enforcement does not exist.
- Actual: wire children are covered only by `tests/pipelines/test_rpc_host.py` (happy path, cancel, ungranted, determinism, shell proof — no resume, no budget exhaustion, no concurrency, no malformed-frame cases).
- Impact: the freeze's "loopback pair pins the wire both directions" holds only for the conversations the tests happen to run.
- Recommended fix: a conformance runner for the RPC transport (scripted SDK child, including a crash-and-resume scenario), and a doc row stating what real-provider pipelines must guarantee themselves.
- Missing test: `test_rpc_host.py::TestResume` (crash after N calls, re-drive, assert SERVE/DIVERGE/UNKNOWN over the wire).

### [F-15-14] `[run]` subkeys are not validated by the closed manifest contract
- Severity: Low
- Confidence: confirmed
- Category: correctness / manifest contract
- Component: pipelines.registry
- Location: src/paa/pipelines/registry.py:358-366 (only `run.resume` is read/validated; `command`/`cwd`/`transport`/`isolation` — the keys ADR-0052's manifest table declares — are neither parsed nor refused, and unknown `[run]` keys are silently accepted)
- Root cause: the parse contract validates the closed *section* set but not `[run]`'s own keys: `run.comand = [...]` (typo) or `run.isolation = "trusted"` are accepted and ignored. Local rows are "listed and inspected, not executed" today, so the keys are inert — but `paa pipeline inspect` treats silence as validity.
- Trigger: a manifest with a misspelled or unexpected `[run]` key.
- Expected: the closed-key-set refusal the rest of the contract enforces ("An unparseable or unknown-keyed manifest fails at load" — ADR-0052).
- Actual: accepted; the typo propagates until some door finally reads `[run]`.
- Impact: cheap-to-fix latent confusion; no runtime effect today.
- Recommended fix: validate `[run]`'s key set (and closed `transport`/`isolation` values) in `declaration_from_manifest`.
- Missing test: a `test_registry.py` case asserting a typo'd `[run]` key refuses.

### [F-15-15] Publisher key file is chmod'ed 0600 *after* being written
- Severity: Nit
- Confidence: confirmed
- Category: security / hygiene
- Component: pipelines.publish
- Location: src/paa/pipelines/publish.py:168-191 (`path.write_text(...)` then `os.chmod(path, 0o600)`)
- Root cause: between `write_text` (default umask, typically 0644) and `chmod`, the private key is briefly group/world-readable; a crash in between leaves it readable indefinitely.
- Trigger: first-use key generation on a multi-user machine.
- Expected: create with 0600 from the start or write to a 0700 dir with atomic rename.
- Actual: a documented promise ("the mode is the filesystem's half of that promise") with a window where it does not hold.
- Impact: negligible on a single-user local-first install; real on shared hosts.
- Recommended fix: `os.open(..., 0o600)` before writing, or chmod-before-write via a temp file + rename.
- Missing test: a mode assertion immediately after generation (would pass; the window is the issue — hence Nit).

### [F-15-16] rpc_host imports private helpers across module boundaries
- Severity: Nit
- Confidence: confirmed
- Category: maintainability
- Component: pipelines.rpc_host
- Location: src/paa/pipelines/rpc_host.py:248 (`from paa.pipelines.sandboxed import _RESULT_STATUSES, _bounded_summary, _metrics_of`)
- Root cause: two underscore-private helpers of the sandboxed adapter are load-bearing for the RPC host's result folding; a rename inside sandboxed.py breaks the host.
- Trigger: refactor of sandboxed.py internals.
- Expected: promote the shared folding rules to public names or move them to a small shared module.
- Actual: private cross-module coupling, unexported in `sandboxed.__all__`.
- Impact: refactor fragility only.
- Recommended fix: rename to `bounded_summary`/`metrics_of` and export.
- Missing test: n/a (type-checking catches a rename today).

## Tests inspected

- `tests/pipelines/` — all 18 files inventoried (8,450 LOC; test names and asserted behaviors read for coverage mapping; none executed): `test_base.py` (334), `test_builtin.py` (250: extraction equivalence, facade grants, seeded `random`, slot swap, stale-attempts failure path), `test_coder_pipeline.py` (709), `test_compose.py` (801: halving arithmetic, cycle/depth/count guards, capability discipline, child isolation, replay SERVE/DIVERGE, journal shapes — against scripted *real* workers), `test_conformance.py` (243), `test_examples.py` (190), `test_journal.py` (537: golden shapes, dedupe, fold totality incl. property test over all orderings, blob plumbing, sweep interplay), `test_mcp_host.py` (401), `test_overlay.py` (333: every tighten/widen rule + declaration pinning), `test_packages.py` (1,332: full flow, refusal paths, hostile hub, wrong-key signature, entry mismatch, zero trace), `test_publish.py` (460), `test_registry.py` (656: contract rules, staged layout, selection/mandate scope), `test_replay.py` (608: decision table incl. interrupted mutating call), `test_replay_chaos.py` (277), `test_rpc_host.py` (541: protocol pins, happy path, cancel, ungranted, stderr, determinism, shell proof), `test_sandboxed.py` (477: shape tolerance, replay discipline, bounded results), `test_scaffold.py` (301).
- `tests/runtime/`: `test_pipeline_selection.py`, `test_redaction_p001.py`, `test_memory_creator.py` (selection/mandate surface, not the composition door).
- Coverage gaps feeding findings: no test for the stub-runner production path (F-15-01), no wire resume/`use_skill` test (F-15-02), no FAIL→PASS critique-row test (F-15-03), no recovery-abandon-under-deduped-resume test (F-15-04), no `Runtime.run` scoped-manager test (F-15-05), no interrupted-`_stage` test (F-15-06), no two-version staging test (F-15-09), no cross-source shadow test (F-15-10), no sets-equality pin (F-15-11), no RPC conformance runner (F-15-13).

## Conclusions

The module is unusually disciplined for its size: the ADR-0050 journal/replay machinery is faithful to its ADR (ledger-before-effect, divergence-never-resync, D-6, total folds, hash-only attestation), the overlay loader genuinely enforces tighten-only with named refusals and is pinned by an exhaustive test, and the conformance suite's n/a rows are honesty rather than green-washing. The defects concentrate in the seams the tests do not reach: (1) the *production* composition doors run a stub that records success for work never executed (F-15-01) — the one place the record lies; (2) the frozen wire protocol bakes a resume hole for `use_skill` and an unenforceable commit (F-15-02, F-15-07); (3) the idempotency-key discipline is violated by one emission (F-15-03) and defeated on resume by the per-drive attempt counter (F-15-04) — together these confirm both wave-1 cross-references from this module's side. F-15-03 and F-15-04 are small, surgical fixes (`attempt=attempt` in `_critique`; resume-derived attempt numbering); F-15-01 needs a product decision (wire real workers or stop recording success). The RPC host itself is well-built (framing kit reused, out-of-band tokens, serialized journalled calls, grace-then-tree-kill, dead-stream folding) but has zero production callers — every High finding except F-15-03/F-15-04 is dormant until wiring lands, which is exactly the window in which to fix them.

## Unresolved concerns

1. **Wire transport wiring (dormancy scope)**: `RpcPipelineHost` has no production caller (verified by grep across src/tests/scripts). Who mints the facade behind it, and with which grant/journal policies, determines the real severity of F-15-02/F-15-07/F-15-08/F-15-12. Owned by whoever lands the P3 run door.
2. **`requires_runtime` enforcement at run time for installed rows**: checked at install (`compatibility_refusal`) and at wire-run (`_range_satisfied`, rpc_host.py:468-502), but a facade upgrade after install leaves staged packages un-rechecked; the future installed-run door must re-check. Cross-module (registry + future door).
3. **Mandate-scope recording for Runtime dispatch**: `Runtime._dispatch` reads the pipeline name from the recorded request without re-validating it against any scope (not only for manager); whether submit-time validation suffices is the runtime/mandate owner's call.
4. **`ServedToolResults` transcript dependence** (src/paa/pipelines/replay.py:370-454): tool replay is position-indexed against a session transcript; truncation or loss would silently shorten the serve queue and re-execute the tail. The in-code doc admits the transcript is "the only place the answer text lives" — the failure mode if transcripts are garbage-collected deserves an owner (coder/recovery side).
5. **`ManagerPipeline.run` delegation-input merge** (compose.py:724): `child_input = {"goal": …, **entry["input"]}` lets a delegation's `input.goal` silently override the declared goal — trivial today, worth a refusal when the decomposition grows real consumers.
6. **`register_context_provider` global registry** (slots.py:177-199): process-global, replace-on-register, no interface-override guard (re-registering an `agent:x` ref would retype its interface). Host-owned today; flag for the P4 overlay loader owner.
7. **Conformance runtime cost**: `every_builtin_conformance` spawns real subprocesses (observe, improve git fixtures) per run; no owner named for keeping it green on machines without git.
