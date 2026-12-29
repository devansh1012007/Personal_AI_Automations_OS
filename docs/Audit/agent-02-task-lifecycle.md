# Agent 02 — Task Lifecycle, Threads, Delegation & Effect Ownership

Audit of the task/thread state machine, agent delegation, and the effect-ownership/rollback registry in PAA (read-only, current checkout at `/tmp/paa-full-audit/repo`). ADRs read first: 0034 (hard stop parks the task, incl. the W2-IMPR-01 amendment), 0036 (allocator loop), 0054 (effect registry v1), plus README §Task lifecycle / §Temporal composability.

## Scope assigned

- `src/paa/thread/` (all 10 files)
- `src/paa/agents/` (policy.py is agent-05's primary; I reviewed it and traced its call sites through `pipelines/builtin.py`)
- `src/paa/effects/`
- `src/paa/cli/thread.py`
- `tests/thread/`, `tests/agents/`, `tests/effects/`

## Files actually reviewed (exact list, with LOC)

Primary scope (read in full unless noted):

| File | LOC |
|---|---|
| src/paa/thread/__init__.py | 74 |
| src/paa/thread/engine.py | 508 |
| src/paa/thread/errors.py | 20 |
| src/paa/thread/handoff.py | 310 |
| src/paa/thread/harness.py | 176 |
| src/paa/thread/journal.py | 225 |
| src/paa/thread/record.py | 316 |
| src/paa/thread/fixtures/__init__.py | 13 |
| src/paa/thread/fixtures/fake_alpha.py | 52 |
| src/paa/thread/fixtures/fake_beta.py | 51 |
| src/paa/agents/base.py | 398 |
| src/paa/agents/context_agents.py | 477 |
| src/paa/agents/delegation.py | 172 |
| src/paa/agents/orchestrator.py | 927 |
| src/paa/agents/policy.py | 404 |
| src/paa/agents/reasoning.py | 483 |
| src/paa/agents/specialists/coding.py | 137 |
| src/paa/agents/specialists/__init__.py | 11 |
| src/paa/effects/__init__.py | 53 |
| src/paa/effects/files.py | 207 |
| src/paa/effects/registry.py | 203 |
| src/paa/effects/rollback.py | 302 |
| src/paa/effects/spec.py | 401 |
| src/paa/cli/thread.py | 458 |

Total primary: 5,962 LOC across 24 files.

Dependencies traced (read in part, cited where load-bearing):

- `src/paa/ledger/replay.py` (fold `apply_event` 171–365, `_PHASE_MAP` 150–168, `TaskPhase` 35–86) — the projection half of every orchestrator transition.
- `src/paa/ledger/store.py` (`append` duplicate suppression 119–181, `events_since` 362–374).
- `src/paa/ledger/recovery.py` (thread/pipeline lineage exemptions, `_THREAD_EVENT_TYPES` 445–458).
- `src/paa/pipelines/builtin.py` (facade `check_policy` 423–611, `commit` 613–638, pipeline `run` 712–773, `_hydrate` 775–849, `_plan`/`_execute_steps`/`_critique` 851–982).
- `src/paa/pipelines/journal.py` (`call_completed` effect door 366–411).
- `src/paa/pipelines/base.py` (`PipelineTask` 362–380, `PipelineError` 129–179).
- `src/paa/runtime.py` (agent construction 900–950).
- `src/paa/core/types.py` (`ModalityProfile` 572–634, `MODALITY_PROFILES` 659–700).
- `src/paa/core/errors.py` (hierarchy: `PipelineError`/`RecursionGuardError`/`BudgetExceededError` are `PaaError` subclasses).
- `src/paa/sandbox/base.py` (`resolve_workspace`/`assert_inside_workspace` 605–642).
- `src/paa/daemon.py` (claim → `orchestrator.run` loop 146–190).

## Execution paths traced

1. **Task state machine end-to-end**: `submit` (MANDATE_GRANTED → TASK_REQUESTED → TASK_QUEUED, backpressure between) → `run` → pipeline `hydrate → plan → policy → execute(steps×attempts×critique) → commit`, every event folded through `replay.apply_event`; terminal phases (COMMITTED/FAILED/BLOCKED/ABANDONED) and resumable phases (incl. ROLLED_BACK, excl. AWAITING_HUMAN) verified against `_RESUMABLE_PHASES`.
2. **Human gates**: `open_gate` → `_gate_discriminator` (ordinal = answered count of the asking role) → `clear_human_gate` (names the question; resume phase per role) → `gate_history`/`stage_question` per-stage consult; the two-questions-in-one-lineage amendment verified against the pinned tests.
3. **Policy gate call site**: `BuiltinPipelineFacade.check_policy` — open-gate hold, human-clearance → `POLICY_CLEARED(released_by: human)`, block → `POLICY_BLOCKED`/`SECURITY_VIOLATION`, `PolicyRiskAgent` deterministic checks and `_needs_gate` modes.
4. **Delegation**: `Agent.delegate` → `ChiefOrchestrator.mediate_delegation` → `DelegationGraph.propose` (depth/cycle/node) → run → `release`; refusal path emits `STATE_ROLLBACK_TRIGGERED` before returning failure. Confirmed **no shipped agent ever calls `delegate()`** (grep: zero call sites in `src/`), so the mediated path is test-only today.
5. **Retry/resume**: `_execute_steps` attempt loop, retry exhaustion → `PaaError` → `EXECUTION_FAILED`; resume via `daemon._claim_and_run` → `orchestrator.run` → skip `completed_steps`; the idempotency-key interaction of restarts with `attempt` numbering.
6. **Thread lifecycle**: `create_thread` (mandate → THREAD_CREATED → file), `run_segment` (packet → `segment_started` → open+save → spawn → `segment_ended` → close+save), `swap` (three-row transition), `_close_dangling` (file-driven interrupted close), record append-only invariants, packet hash chain.
7. **Effects v1**: `capture_prior` → journalled call with `effect` → registry derivations (newest-first scope effects; global compensated set with blob-refusal and scan-saturation refusal) → `rollback_scope` (fresh lineage, per-effect LIFO walk, own-effect registration, idempotent-in-outcome executor, boot-sweep recovery of dangling PROPOSED rows).
8. **Restart-mid-operation**: boot sweep exemptions for thread/pipeline/chat lineages; thread segments recovered by the *file*, task steps recovered by the *ledger*.

## Findings

### [F-02-01] Worker steps execute in the process CWD, not the task's declared workspace
- Severity: High
- Confidence: confirmed
- Category: correctness
- Component: agents/pipelines (orchestrator → WorkerCell)
- Location: src/paa/agents/reasoning.py:834 [re-anchored 2026-12-27 — the worker's subtask delegation producer (#402) landed between the audit row and the key read, moving it again; the mechanism is unchanged]; src/paa/agents/orchestrator.py:600-608 [re-anchored — _context_for]; src/paa/pipelines/builtin.py:1019 [re-anchored]; src/paa/agents/base.py:267-286 [re-anchored — AgentContext.child] (original audit-snapshot line references at 474d457, kept for the trail without citation syntax: reasoning.py line 459, orchestrator.py lines 538-546, builtin.py line 884, agents/base.py lines 265-284)
- Location: src/paa/agents/reasoning.py:765 [re-anchored 2026-12-26 — #412's scratch-lifecycle fix shifted the class body; re-pointed to the read line itself — the mechanism was reworked at HEAD, the declared workspace now rides metadata via WORKSPACE_METADATA_KEY]; src/paa/agents/orchestrator.py:600-608 [re-anchored — _context_for]; src/paa/pipelines/builtin.py:1019 [re-anchored]; src/paa/agents/base.py:267-286 [re-anchored — AgentContext.child] (original audit-snapshot line references at 474d457, kept for the trail without citation syntax: reasoning.py line 459, orchestrator.py lines 538-546, builtin.py line 884, agents/base.py lines 265-284)
- Location: src/paa/agents/reasoning.py:674 [re-anchored 2026-12-13 — the mechanism was reworked at HEAD, the declared workspace now rides metadata via WORKSPACE_METADATA_KEY]; src/paa/agents/orchestrator.py:601-609 [re-anchored — _context_for]; src/paa/pipelines/builtin.py:1019 [re-anchored]; src/paa/agents/base.py:267-286 [re-anchored — AgentContext.child] (original audit-snapshot line references at 474d457, kept for the trail without citation syntax: reasoning.py line 459, orchestrator.py lines 538-546, builtin.py line 884, agents/base.py lines 265-284)
- Root cause: `WorkerCell.handle` builds its `SandboxSpec` with `workspace_path=str(ctx.metadata.get("workspace_path", "."))` (reasoning.py:459). Nothing in `src/` ever sets `AgentContext.metadata["workspace_path"]`: `_context_for` (orchestrator.py then lines 538-546) constructed the run context with no metadata, `PipelineTask` (pipelines/base.py:519-536) has no workspace field, and even if the parent had metadata, `AgentContext.child()` (src/paa/agents/base.py then lines 249-267) did not copy `metadata` into the child context used by `ctx.call_agent(WORKER, ..., agent_ctx.child())` (builtin.py:1139). The task's declared `workspace_path` (recorded on TASK_REQUESTED, replayed into `TaskProjection.workspace_path`) is never propagated to execution.
- Trigger: any production run where `WorkerCell` has a sandbox (runtime.py:963) — every sandboxed plan step.
- Expected: the step's sandbox jail is the task's declared workspace (or the mandate's scope), the scope the mandate and policy were granted against.
- Actual: the jail resolves to the orchestrator process's current working directory (`.`), whatever directory the daemon/CLI happened to be started in; a mutating step writes files there, and the critic validator separately validates against `settings.storage.workspace_root` (runtime.py:947) — three different roots for one task.
- Impact: execution scope diverges from the authorized scope — the sandbox contains the step but in the wrong tree; results, patches and "committed" work land outside the workspace the operator named; a task submitted with `workspace_path` silently misbehaves rather than refusing.
- Recommended fix: propagate the workspace explicitly — put the projection's `workspace_path` (fallback: mandate scope) into the run `AgentContext.metadata` in `_context_for`, carry `metadata` through `AgentContext.child()`, and have `WorkerCell` refuse (not default to `"."`) when the key is absent.
- Missing test: an end-to-end orchestrator test asserting the `SandboxSpec.workspace_path` the worker passes equals the requested workspace (would have caught it immediately; `tests/agents` only exercises the no-sandbox dry-run and fakes).

### [F-02-02] A retried step's passing critique is suppressed by the idempotency key — a COMMITTED projection carries a FAIL verdict
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: pipelines/builtin + ledger/replay
- Location: src/paa/pipelines/builtin.py:1118-1126 (CRITIQUE_CONCLUDED emitted without `attempt`); src/paa/ledger/replay.py:250-251 (last critique row wins `validation_verdict`); store dedupe at src/paa/ledger/store.py:119-181
- Root cause: `_critique` emits `CRITIQUE_CONCLUDED` with `discriminator=f"step-{index}"` and the default `attempt=0`, so every attempt of one step hashes to the same ADR-0008 key; the store suppresses the second row. The projection's `validation_verdict` is taken from the last *recorded* critique row — i.e. the first attempt's FAIL — even though the step later passed on a retry and the task committed.
- Trigger: a critic (flaky model, or a deterministic engine failure that clears) rejects attempt 0 and passes attempt 1 of the same step; the step completes and the task commits.
- Expected: the ledger/projection shows the verdict that actually admitted the step (PASS on attempt 1).
- Actual: the only `CRITIQUE_CONCLUDED` row says FAIL; the committed projection carries `validation_verdict="FAIL_REJECT_RETRY"` with `phase=COMMITTED`. That verdict is operator-visible (src/paa/coder/runtime_tools.py:283 `task_status`, src/paa/tui/dashboard.py:463).
- Impact: the audit trail — the repo's stated source of truth — contradicts the commit decision for every retried-then-passed step. Known trap: `tests/agents/test_orchestrator.py:293` (`test_a_retried_step_records_one_critique_not_three`) pins the suppression and names the loss, but the committed-with-FAIL-verdict consequence is pinned nowhere and never fixed.
- Recommended fix: pass `attempt=attempt` (and/or a critique ordinal discriminator) in `_critique`'s emit so each attempt's verdict is its own row; keep the store's dedupe for true redeliveries.
- Missing test: a critic-fails-then-passes test asserting the committed projection's `validation_verdict == "PASS"` (today it asserts only `COMMITTED` + presence of `VALIDATION_FAILED`, tests/agents/test_orchestrator.py:1010-1012 [re-anchored 2026-12-24 — `test_worker_retries_then_succeeds`; the phase assertion is on 1009 and the VALIDATION_FAILED assertion on 1011]).

### [F-02-03] A resumed run restarts the per-step attempt counter at 0, so post-crash retries collide with the original run's ledger keys
- Severity: Medium
- Confidence: likely
- Category: correctness (idempotency)
- Component: pipelines/builtin `_execute_steps` + recovery/daemon
- Location: src/paa/pipelines/builtin.py:1014-1088 (`for attempt in range(self._max_step_retries + 1)` with `attempt=attempt` and `discriminator=f"step-{index}"`); re-entry via src/paa/daemon.py:150-166 → src/paa/agents/orchestrator.py:463-521
- Root cause: `attempt` is the loop-local retry index, not a continuation of the lineage's attempt count (`TaskProjection.attempts` exists but is ignored here). After a crash mid-step (EXECUTION_STARTED rows already written), the boot sweep re-queues the resumable lineage and `_execute_steps` re-emits EXECUTION_STARTED/VALIDATION_FAILED with attempt 0… for the same `step-<index>` discriminator — the same idempotency keys the crashed run already used. The store suppresses them; the worker still re-executes.
- Trigger: crash (or daemon restart) while a step is mid-retry; recovery re-queue re-runs the pipeline.
- Expected: re-execution rows are distinguishable (fresh keys), so the audit trail shows every real execution.
- Actual: the resumed run's re-executions leave no new ledger rows (EXECUTION_STARTED, VALIDATION_FAILED suppressed); the projection's `attempts` and `errors` under-count the work actually performed. The state machine still converges (the completing attempt's EXECUTION_COMPLETED was never written pre-crash), so the impact is audit fidelity, not wrong phases.
- Impact: non-idempotent re-execution wearing idempotent-looking keys — precisely the at-least-once/replay hazard ADR-0008's attempt field exists to separate; forensics after a crash show fewer executions than happened.
- Recommended fix: derive the attempt base from the projection (`state.attempts`, or a per-step attempt count folded from EXECUTION_STARTED rows) instead of restarting at 0.
- Missing test: a test that drives `run()` to a crash point, re-queues, and asserts the resumed run's EXECUTION_STARTED rows carry new keys/rows (no test drives `run()` twice on a partial lineage — see F-02-13).

### [F-02-04] DelegationGraph's node budget counts proposals, not live nodes — `release()` cannot refund it
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: agents/delegation
- Location: src/paa/agents/delegation.py:104-113 (`projected = self._node_count + 1` on every propose); 123–129 (`release` removes the edge only); docstring intent at 16–19 and 47–58
- Root cause: `_node_count` increments on every `propose` and is never decremented by `release`, so the "expanded-node ceiling" (documented as bounding *distinct live nodes* / "wide fan-out") is actually a cumulative delegation budget per correlation. `release` exists specifically to allow sequential fan-out ("a→b, b finishes, a→c…"), but the node budget defeats it: at STANDARD, `max_plan_nodes()` = 3 (core/types.py:991-1021 with B=2, D=1), so a fourth sequential delegation in one lineage is refused though at most one node is live.
- Trigger: any agent doing more than `max_plan_nodes()` sequential delegations within one correlation (once delegation gains callers — see below).
- Expected: ceiling bounds concurrent expanded nodes; released delegations free budget.
- Actual: budget is consumed permanently, including by re-proposing the same edge after release.
- Impact: latent (grep confirms no shipped agent calls `delegate()` — the mediated path is exercised only by tests), but it is a load-bearing guard for the ADR-0041 specialist rollout and will misfire as spurious `delegation_recursion_block` refusals on legitimate long runs.
- Recommended fix: count distinct live nodes (nodes touched by unreleased edges), or decrement on release when the edge removal drops a node's in-degree to zero.
- Missing test: a propose→release→propose×N loop asserting no spurious node-ceiling refusal (`TestBounds`/`TestRelease` in tests/agents/test_delegation.py never combine the two).

### [F-02-05] No verb can close or pause a thread — the thread lifecycle has no reachable terminal state
- Severity: Low
- Confidence: confirmed
- Category: roadmap gap
- Component: thread/engine + thread/record + cli/thread
- Location: src/paa/thread/record.py:71-80 (`ThreadStatus`); src/paa/thread/engine.py:1254-1260 (`_refuse_closed` guards CLOSED); src/paa/cli/thread.py:209-467 (verbs: new/run/swap/show/list — no close); grep: `ThreadStatus.CLOSED` is set nowhere in `src/`
- Root cause: `closed` (and `paused`) exist in the vocabulary and the engine refuses segments on them, but nothing in the engine or CLI performs the transition; the only way to reach CLOSED is hand-editing the JSON file (as `tests/thread/test_engine.py:484-494` itself must do to test the guard). `PAUSED` is documented as unset by design (src/paa/thread/record.py:71-75); `CLOSED` is not — its docstring presents it as an enforced state.
- Trigger: an operator who wants to retire a thread ("terminal tasks cannot acquire new work" — the invariant this package should own for threads).
- Expected: a `paa thread close <id>` verb (ledger row + status flip) so the refusal is reachable.
- Actual: threads are open forever; the protection against further segments exists only for hand-edited records.
- Impact: small — the control plane is local and single-operator — but the state machine ships a dead terminal state and the invariant "terminal cannot acquire work" is vacuous for threads.
- Recommended fix: add the close verb (journalled additively within the v1 payload discipline) or document CLOSED as reserved, as PAUSED is.
- Missing test: `test_close_verb_refuses_further_segments` driven through the public verb rather than a hand-edited file.

### [F-02-06] Thread crash recovery is file-driven, so a ledger STARTED row whose file write was lost is never closed
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: thread/engine + thread/journal
- Location: src/paa/thread/engine.py:1073-1094 (journal `segment_started` → `open_segment` → `save_thread`); 1322–1352 (`_close_dangling` reads `thread.last_open_segment()` from the file, never the ledger); docstring claim at src/paa/thread/journal.py:141-147
- Root cause: the engine journals STARTED *before* persisting the segment to the file (ledger-before-effect, correct), but the recovery that closes a crash-dangled segment scans the *file*, not the lineage. A crash in the window between the ledger append and `save_thread` leaves a STARTED row with no matching ENDED row forever: the next touch finds no open segment in the file and opens a new one.
- Trigger: process kill between `journal.segment_started` (src/paa/thread/engine.py:1073) and `save_thread` (src/paa/thread/engine.py:1094).
- Expected: recovery reconciles from the ledger — the package's own stated invariant ("the ledger is the truth… the file is a projection", `thread/__init__.py:30-34`; journal.py's claim that the open segment "is only recoverable because the row came first").
- Actual: recovery trusts the projection; the dangling ledger row survives permanently and `paa ledger <thread-id>` shows a stint that never ended. No work is lost and nothing re-executes, so impact is audit hygiene only.
- Recommended fix: derive dangling segments from the lineage (STARTED without ENDED per `segment_id`) in `_close_dangling`, or surface the mismatch in `paa doctor`.
- Missing test: a kill-between-append-and-save test asserting the next `run_segment` closes the ledger-side segment as `interrupted`.

### [F-02-07] Two concurrent writers to one thread record lose updates (no lock, no CAS)
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: thread/engine
- Location: src/paa/thread/engine.py:687-693 (docstring: "Stateless between calls… so two processes… cannot corrupt each other"); 1145–1167 (`load` → mutate → `save_thread`, no locking or version check); src/paa/thread/record.py:201-206 (`open_segment`'s duplicate-id refusal only sees the in-memory copy)
- Root cause: every engine method is load-modify-write over `<id>.json` with no file lock, no `updated_at` compare-and-swap, and no coordination through the ledger. Two concurrent `run_segment` calls on the same thread both load the record, both journal their own STARTED rows (distinct segment ids — the duplicate-id guard cannot catch them), both spawn harnesses into the same workspace, and the second `save_thread` silently overwrites the first — one segment (and its packet pointer) vanishes from the file while its ledger rows remain.
- Trigger: two CLI invocations (`paa thread run` ×2) on one thread; or a crashed process's replacement overlapping a retry.
- Expected: either a lock/CAS on the record (refuse the second writer) or detection of the lost update on next load (ledger rows vs file rows disagree).
- Actual: last-writer-wins; the docstring's claim that statelessness prevents corruption is true only for shared in-memory state, not for concurrent writers.
- Impact: bounded (local-first single-operator tool) but real: concurrent stints run unsynchronized in one workspace and the file/ledger divergence is silent.
- Recommended fix: an exclusive lock file (or `O_EXCL` stint marker) held for the duration of `run_segment`, or embed `updated_at` as a CAS token in `save_thread`.
- Missing test: two concurrent `run_segment` calls asserting one refuses (nothing today covers concurrency).

### [F-02-08] Delegation-refusal audit events collapse distinct refusals onto one idempotency key
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: agents/orchestrator
- Location: src/paa/agents/orchestrator.py:647-663 (`STATE_ROLLBACK_TRIGGERED`, `attempt=0`, `discriminator=f"delegation-block:{sender}->{target}:depth{exc.depth}"`)
- Root cause: the discriminator omits the guard reason and any occurrence counter, so two *different* refusal events for the same (sender, target, depth) — a cycle refusal, then after release a node-ceiling refusal; or the same refusal twice in one run — hash to the same ADR-0008 key and the store suppresses the second (src/paa/ledger/store.py:119-181). The payload carries `cycle` but the key does not.
- Trigger: repeated delegations refused within one correlation.
- Expected: each refusal decision is recorded (the event is the audit record of a guard firing).
- Actual: only the first refusal of each (sender, target, depth) triple appears in the lineage; "makes a redelivered block idempotent" holds, but it also dedupes genuinely distinct blocks.
- Impact: under-counted guard firings in the audit trail; the projection's `rollback_count` under-counts. Small because the path has no production callers yet (see F-02-04).
- Recommended fix: include the guard reason in the discriminator (e.g. `delegation-block:{sender}->{target}:{reason}:depth{d}`) or add an occurrence ordinal.
- Missing test: two refusals of different reasons in one lineage asserting two rows.

### [F-02-09] The policy agent's operator-rule cache never invalidates
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: agents/policy
- Location: src/paa/agents/policy.py:208 (`self._rule_cache: … | None = None`), 267–278 (`_load_rules` caches on first read; no TTL, no invalidation)
- Root cause: `hot_serving_policy_rules` rows are read once per process and cached for the process lifetime. The orchestrator is a long-lived daemon (daemon.py claims tasks continuously), so operator-authored block rules added or tightened after boot are invisible to the gate until restart.
- Trigger: operator inserts a block rule while the daemon is running; next task with the banned pattern.
- Expected: the security gate sees the current rule table (or an explicitly bounded staleness).
- Actual: the stale cache decides; a rule the operator believes is live does not block.
- Impact: a security-adjacent staleness window measured in daemon uptime; fails open only for *new* rules (existing rules keep blocking, so the window is one-directional).
- Recommended fix: short TTL, invalidate on write, or re-read per `_check_rules` call (the query is tiny and the latency budget already only logs).
- Missing test: insert a rule after the first check and assert the second check blocks.

### [F-02-10] A legacy (pre-discriminator) lineage's second human-gate release can collide with the first and park the task forever
- Severity: Low
- Confidence: likely
- Category: consistency (migration edge)
- Component: agents/orchestrator
- Location: src/paa/agents/orchestrator.py:843-858 (release emits `attempt=state.attempts`, `discriminator=question.discriminator`); 713–725 (`gate_history` yields `discriminator=None` for pre-amendment questions)
- Root cause: for a lineage whose `AWAITING_HUMAN_ATTESTATION` rows predate the ADR-0034 amendment, `question.discriminator` is `None`, so both releases emit with `discriminator=None`; if `state.attempts` is equal across the two parks (true whenever no EXECUTION_STARTED row separates them — e.g. context-builder park → cleared → planner → policy park, attempts still 0), the second `HUMAN_GATE_CLEARED` shares the first release's key and is suppressed. The projection never leaves AWAITING_HUMAN for the second question.
- Trigger: a pre-amendment parked lineage, released, parked again, and released again — the "one lineage, two questions" case the amendment was written for, in its legacy-data corner.
- Expected: the second release records and releases.
- Actual: suppressed; the task stays parked with an open question the ledger says was answered.
- Impact: narrow (requires legacy rows + two parks + equal attempts), but it is a permanent stuck state with no operator error surfaced.
- Recommended fix: fall back to a counter discriminator (e.g. `gate-legacy:<n>` derived from the release ordinal) when the question's discriminator is `None`.
- Missing test: a hand-built two-gate legacy lineage asserting both releases land.

### [F-02-11] The handoff packet's integrity check exists only in tests — no production reader verifies `packet_sha256`
- Severity: Low
- Confidence: confirmed
- Category: improvement
- Component: thread/handoff + cli/thread
- Location: src/paa/thread/handoff.py:298-323 (`read_packet`) and docstring claim at 8–11 ("A later reader recomputes the hash… compares it to the segment's row"); src/paa/cli/thread.py:374-415 (`thread show` prints the truncated hash, never verifies); grep: the only `read_packet` + sha256 comparison in the tree is tests/thread/test_engine.py:115-117
- Root cause: the "checkable fact" is checked by no shipped tool. `paa thread show` renders `packet_sha256[:8]` from the record and never opens the packet file; nothing recomputes and compares.
- Trigger: an operator auditing "context intact" after a swap (the C7.5 acceptance line).
- Expected: a verify path (show verifies by default, or `paa thread verify <id>`) surfacing a mismatch as a refusal.
- Actual: verification requires hand-running Python; a corrupted/tampered packet is invisible on every CLI surface.
- Impact: the honesty mechanism works (hashes are recorded, packets persist atomically) but its consumer is missing — the claim is checkable in principle, unchecked in practice.
- Recommended fix: verify packets (cheap, local) inside `thread show`, marking mismatches.
- Missing test: CLI test with a mutated packet asserting show flags it.

### [F-02-12] `ChiefOrchestrator.run` records failures only for `PaaError` — any other exception escapes unrecorded
- Severity: Low
- Confidence: likely
- Category: correctness
- Component: agents/orchestrator
- Location: src/paa/agents/orchestrator.py:505-529 (`except PaaError` around the pipeline drive only)
- Root cause: agent-raised exceptions are converted to results by `Agent.run` (src/paa/agents/base.py:350-365) and pipeline errors are `PipelineError(PaaError)` (pipelines/base.py:130), so the common paths are covered. But exceptions from the surrounding machinery — e.g. `TaskPhase(payload["resume_phase"])` raising `ValueError` on a malformed release payload during a `project()` call (src/paa/pipelines/replay.py:265), a pydantic `ValidationError`, or a store-level non-PaaError — propagate out of `run()` without the `EXECUTION_FAILED` row the failure path exists to write, leaving the lineage non-terminal with no failure record until the boot sweep.
- Trigger: any non-PaaError raised inside the drive span.
- Expected: the host's contract ("the orchestrator records outcomes in the ledger", src/paa/agents/base.py:358-360) — record a failure event for *any* exception, then re-raise.
- Actual: bare traceback to the caller; the lineage's last row is whatever stage event preceded the crash.
- Impact: recovery still classifies the lineage as resumable (non-terminal), so no work is lost — the gap is the missing audit row and the caller seeing a raw traceback instead of a `TaskOutcome`.
- Recommended fix: widen to `except Exception` → emit `EXECUTION_FAILED` with a redacted, bounded payload → re-raise (mirroring `Agent.run`'s hardening).
- Missing test: a stage that raises `RuntimeError` asserting an `EXECUTION_FAILED` row exists.

### [F-02-13] Testing gaps for the lifecycle's hardest paths (category: testing)
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: tests/agents, tests/effects, tests/thread
- Location: tests/agents/test_orchestrator.py:1314-1328 (`TestResume` runs the task once and asserts no redundant re-run — it never drives `run()` twice on a partially-executed lineage); tests/effects/ (no test exercises a *blobbed* effect or compensation row — the registry's refusal path src/paa/pipelines/registry.py:119-195, the exact double-compensation guard ADR-0054 §2 exists for, is untested in the effects suite; `FakeBlobStore` is used only as the prior-bytes store); tests/thread/ (no concurrency test, no kill-between-ledger-and-file test — see F-02-06/07)
- Root cause: the suite pins happy paths, refusal paths and the chaos drill thoroughly, but the three ways state can silently diverge — resume after mid-step crash, blob-resolve refusal, concurrent thread writers — are unpinned.
- Trigger: the production conditions each gap models.
- Expected: one pinning test per divergence path (named per finding above).
- Actual: none exist.
- Impact: the defects in F-02-02/03/06/07 were all reachable by the existing suite and invisible to it.
- Recommended fix: add the four tests named in the per-finding "Missing test" fields.
- Missing test: (this finding is the aggregate.)

## Tests inspected

- `tests/thread/` (7 files, 1,672 LOC): `test_engine.py` (read in full — real-ledger, real-subprocess swap acceptance, interrupted close, worktree, refusals incl. hand-closed thread), `test_record.py`, `test_journal.py` (golden payloads, title non-disclosure, redelivery dedupe, boot-sweep exemption), `test_handoff.py` (round-trip + hash stability), `test_cli.py`, `test_harness.py`, `conftest.py`.
- `tests/agents/` (10 files, 5,325 LOC): `test_orchestrator.py` (read in substantial part — exact event sequences, gate identity/amendment pins, retry exhaustion, `TestRetry`, `TestResume`), `test_delegation.py` (read in full — cycle/depth/node/release/mediated-cycle at MAX vs STANDARD), `test_base.py`, `test_policy.py` (all class names reviewed; SAFE/LOCKDOWN/anti-goal/operator-rule/clearance coverage is strong), `test_reasoning.py`, `test_context_agents.py`, `test_coding_specialist_p011.py`, `test_allocation_callsite_p007.py`, `test_semantic_derivation_p002.py`.
- `tests/effects/` (5 files, 1,084 LOC): `test_rollback.py` (read in full — LIFO walk, partial failure + resume, double-rollback no-op, irreversible reporting, refusals), `test_rollback_chaos.py` (read in full — kill-9 at all four walk boundaries, sweep idempotence, exactly-once settlement, chain verification), `test_journal_door.py` (read in full — field-only-when-given, fold unchanged, owner-mismatch abort before append), `test_spec.py` (serialization/construction invariants), `conftest.py`.
- Cross-checked: `tests/pipelines/test_builtin.py` (critique absence on no-critic, retry visibility), `tests/ledger/test_replay.py`, `tests/integration/test_end_to_end.py` (event-sequence grep).

Coverage verdict: strong on state transitions, gate identity, effects idempotency and chaos; the gaps are exactly the asynchronous/adversarial ones (F-02-13).

## Conclusions

The task state machine, human-gate machinery and effects registry are in notably good shape: transitions are ledger-first, gates genuinely hold (the ADR-0034 amendment is implemented and pinned), the effects v1 walk is idempotent-in-outcome with loud refusals where silence would double-compensate, and the chaos drill is exemplary. The defects found cluster where the design's own guarantees are not yet wired through: the worker's workspace is never propagated (F-02-01, the one High), retry/resume idempotency keys conflate distinct executions (F-02-02/03), the thread control plane's recovery and concurrency claims outrun what the code enforces (F-02-06/07), and the delegation guard — correct but caller-less — carries a bounds mismatch that will surface when specialists go live (F-02-04). Nothing found is a Blocker or Critical; no effect-ownership invariant is violated; the "terminal tasks cannot acquire new work" invariant holds for tasks but is vacuous for threads (F-02-05).

## Unresolved concerns

(for the orchestrator / other agents)

1. **Submit idempotency across the door**: `ChiefOrchestrator.submit` mints a fresh correlation per call (orchestrator.py:317-397); a client retry at the HTTP/API or queue layer creates a duplicate task lineage. Whether `api/app.py` or the queue dedupes by request key is outside my scope — needs the API/queue owner to confirm.
2. **Payload discipline asymmetry**: thread titles are hashed/previewed into the ledger (thread/journal.py:122-131), while `TASK_REQUESTED` carries the raw operator goal verbatim (orchestrator.py:339-346) and `_execute_steps` journals full step payloads (builtin.py:1015-1024). If the thread rule reflects a real threat model, the task side may owe the same treatment — payload-discipline owner to rule.
3. **Queue claim exclusivity**: two daemon processes claiming from `orchestrator_core` concurrently — double-execution semantics live in `storage/queue` (another agent's scope); F-02-03 assumes the sweep/claim re-queues a crashed lineage exactly once.
4. **Backpressure modality ordering**: `_apply_backpressure` degrades after `TASK_REQUESTED` (whose `execution_mode` keeps the original modality) and before `TASK_QUEUED`; the fold's `modality` follows the last event so the projection is consistent, but any consumer reading the *first* event's execution_mode would see the pre-degradation value.
5. **Inventory note**: `REPOSITORY_INVENTORY.md` lists `tests/tasks/` as an existing test directory without a src mapping; no such directory exists in this checkout — likely a stale inventory line, harmless.
