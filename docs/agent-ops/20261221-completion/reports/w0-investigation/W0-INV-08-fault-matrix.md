# Recovery/lifecycle fault matrix — W0-INV-08 — D1 (spec §6.3)

ORCH-DIGEST:START
status: DONE
task: W0-INV-08 (D1 recon — fault matrix mapping)
confidence: high
files_changed: 1 (this report)
commits: none — read-only
tests: pytest tests/ledger/test_recovery.py -q → 49 passed; tests/pipelines/test_replay_chaos.py tests/effects/test_rollback_chaos.py -q → 9 passed; tests/chat/test_replay_chaos.py tests/coder/test_recovery_chaos.py -q → 47 passed
needs_followup: Wave-3 D1 partitioning below; recovery.py is a single-file hotspot for classes 1/2/3/6/7 — needs ONE writer or sequencing; class 5 needs a ledger-level ambient journaling test (no producer exists); class 6 sweep lock MISSING entirely; thread worktree orphan cleanup MISSING; class 10 depends on D2
contracts_changed: none
ownership_violations: 0
digest_lines: 13
ORCH-DIGEST:END

## Verification of the claim

- Spec §6.3 ten fault classes verified verbatim at `upload/2026-12-19-paa-master-completion-spec.md:314-323`; expected-result discipline (resume/refuse/reconcile/compensate/park, unknown never blindly retried) at `:325`; exit criteria at `:327`. Audit-mirror wording at `docs/agent-ops/20261221-completion/audit-mirror.md:77`.
- Chaos-test convention verified: `AGENTS.md:192-193` ("Crash/chaos tests simulate power loss by closing the DB mid-lineage and reopening — committed transactions survive, uncommitted vanish").
- [RAN `.venv/bin/python -m pytest tests/ledger/test_recovery.py -q` -> 49 passed] (core sweep suite, green today).
- [RAN `.venv/bin/python -m pytest tests/pipelines/test_replay_chaos.py tests/effects/test_rollback_chaos.py -q` -> 9 passed]
- [RAN `.venv/bin/python -m pytest tests/chat/test_replay_chaos.py tests/coder/test_recovery_chaos.py -q` -> 47 passed]
- Not verified: docker/win32 sandbox lanes (env-gated, skip here), Postgres dialect lane, `scripts/drill_kill_resume.py --iterations` (real-driver kill drill; docstring-mode only read), full suite (orchestrator's job).
- COMMS last line read at finish: ORCH DECISION WAVE-0 @ 2026-12-21T13:13:50Z (no agent lines since).

## Root cause / design

The repo already implements a *layered* recovery discipline with rich vocabulary — `RecoveryOutcome` (RESUMED / ROLLED_BACK / PARKED_HUMAN / ABANDONED / UNRECOVERABLE / ALREADY_TERMINAL / six SKIPPED_* lineage exemptions) [VERIFIED src/paa/ledger/recovery.py:110-254] and `InterruptionState` applied/not_applied/unknown with the D-6 never-auto-repeat rule [VERIFIED src/paa/ledger/recovery.py:255-281]. The spec's "resume, refuse, reconcile, compensate, park" vocabulary is *embodied in code and docstrings* but scattered: there is no single fault-matrix document, and several classes have no fail-first test that names the fault. The audit's "no pinned fail-first tests or documented per-fault recovery decisions" is accurate as a whole but wrong in the details: ~half the matrix is already pinned (often with excellent kill-at-every-boundary drills — the C6.3/C9.2 style), a quarter is partial, and the genuinely missing pieces are few but real (sweep lock, worktree orphan cleanup, ledger-level ambient trigger journaling, import-time boundaries pending D2).

## The fault matrix (class-by-class)

Legend: PINNED = fail-first test exists (named); PARTIAL = related coverage but not the named fault; MISSING = no coverage. Each row: current decision + where documented; the fail-first test that should pin it; write-set; complexity.

### 1. Crash during task/workspace preparation — PARTIAL (task side pinned, workspace-prep crash window not directly)
- Machinery: `orchestrator.submit` is ledger-before-side-effect (MANDATE_GRANTED → TASK_REQUESTED → TASK_QUEUED → enqueue) [VERIFIED src/paa/agents/orchestrator.py:430-510]; `Runtime._run_recorded` baselines the workspace via `_checkpoint_workspace` before dispatch [VERIFIED src/paa/runtime.py:511-521]; the sweep re-queues open lineages [VERIFIED src/paa/ledger/recovery.py:1670-1700].
- Existing coverage: `tests/ledger/test_recovery.py::TestBootSweep::test_in_flight_task_is_resumed` (requeue, recovered=True, resume_phase) [VERIFIED tests/ledger/test_recovery.py:87-102]; `test_missing_checkpoint_is_not_an_error` [:457]; `test_checkpoint_without_snapshotter_degrades` [:755]; `TestResumeCheckpointsTheWorkspace::test_resume_writes_the_checkpoint_the_next_crash_needs` [:495]; thread side: `tests/thread/test_crash_truth.py` (manifest at segment start, clean crash resumes) [:102, :313].
- Decision documented: resume/re-queue (RecoveryOutcome.RESUMED); drift → ROLLED_BACK [VERIFIED src/paa/ledger/recovery.py:110-125].
- Gap: no test kills *inside* preparation (e.g. between run-row open and checkpoint, or mid-snapshot). The produced states (missing mark) are pinned; the fault is not named. Fail-first: kill between TASK_REQUESTED and queue enqueue (covered only via sweep-level requeue test — indirect), and a kill during `_checkpoint_workspace` manifest walk. SURFACE.
- Write-set: tests/ledger/test_recovery.py (+ tests/runtime/ if the run-row window is pinned).

### 2. Partial workspace creation and orphan cleanup — SPLIT: marketplace PINNED / thread MISSING / ledger-side PINNED
- PINNED: specialist install leaves no row and no orphan — `tests/marketplace/test_specialist_installer.py::test_a_failed_install_leaves_no_row_and_no_orphan` [:898] and `test_an_idempotent_reinstall_reruns_every_gate` [:928]; gates documented atomic (staged dir + registry row land only after every gate; refusal leaves zero trace) [VERIFIED src/paa/ledger/recovery.py:201-219 W8 comment]. Deleted workspace survivable: `test_deleted_workspace_is_survivable` [tests/ledger/test_recovery.py:467].
- MISSING: thread worktree orphan cleanup. `create_worktree` kills git on timeout and refuses, with "No partial-state cleanup is attempted" [VERIFIED src/paa/thread/engine.py:192-270]; a `git worktree add` killed mid-run can leave a partially-registered worktree + `.git/worktrees` metadata; no `worktree prune`/cleanup path exists anywhere (grep for prune finds only memory-curation prune). Fail-first: kill mid `worktree add`, assert a later create/cleanup reconciles or refuses-with-name. DEEP (new cleanup path).
- Crash-window mid-install (staged files landed, registry row not): W2 C6 territory ("crash-window reconciliation in specialist runtime") — handoff, do not double-implement.
- Write-set: src/paa/thread/engine.py + tests/thread/ (thread cluster).

### 3. Retry after authorization or policy changes — PARTIAL
- PINNED (submit-time): stale policy version refuses with MANDATE_REFUSED(reason=policy_changed) — `tests/ledger/test_mandate.py::test_stale_policy_version_refuses` [:489-505]; refusal lineage carries no TASK_REQUESTED [:507]; strict-mode implicit refusal [:457]. Docstring states the rule: "Work is not silently applied under new rules for a grant made under old ones" [VERIFIED src/paa/runtime.py:373-376].
- MISSING: the *retry/redelivery* leg. After a crash, the sweep re-queues and `Runtime.run` executes under the *persisted* MANDATE_GRANTED seed [VERIFIED src/paa/agents/orchestrator.py:841-866, 1240-1270] — the policy version is NOT re-validated on resume/redelivery, and that decision is nowhere documented as a recovery decision. Queue redelivery (nack → retry) likewise re-runs under the old grant. Fail-first: pin "resume after policy change runs under the granted (old) policy — or refuses — explicitly". Complexity: SURFACE for the test if the decision is "run under grant" (document it); DEEP if D1 decides resume must re-validate.
- Write-set: src/paa/runtime.py run path or recovery (hotspot — see partitioning), tests/ledger/test_mandate.py or tests/runtime/.

### 4. Torn journal/NDJSON tail and interrupted session resume — PINNED (three layers)
- Recorder NDJSON: torn tail is its own field, not a chain break — `tests/recorder/test_record.py::test_a_torn_tail_stays_its_own_field_not_a_chain_break` [:257]; `test_a_torn_write_is_a_torn_tail_not_silence` [:288]; `test_appending_onto_a_torn_tail_is_refused` [:299]; resumed record extends the same chain [:366]. Machinery [VERIFIED src/paa/recorder/record.py:320-407].
- Pipelines session transcript (ServedToolResults): `tests/pipelines/test_replay.py::test_a_torn_final_line_from_a_crash_is_skipped_not_fatal` [:204].
- Interrupted session resume: chat kill chaos `tests/chat/test_replay_chaos.py` (kill mid-think → sweep closes exactly once, redelivery completes, zero duplicate effects) [:106-260]; coder `tests/coder/test_recovery_chaos.py` (classify interrupted, session recovery note, never-retry-unknown) [:165-990]; thread crash-truth suite `tests/thread/test_crash_truth.py` (crash that wrote bytes closes drifted and names drift; refuse resume onto drift without acknowledge) [:147-238].
- Decision documented: torn tail → refuse to extend + report (never silently truncate); interrupted turn → FAILED(interrupted), exactly-once close. Remaining work for D1 here is matrix documentation only. SURFACE.

### 5. Duplicate trigger/redelivery and exactly-once intake effects — SPLIT: queue PINNED / ledger dedup PINNED / end-to-end MISSING
- PINNED: queue exactly-once claims under concurrency — `tests/storage/test_queue.py::test_concurrent_claims_deliver_each_message_exactly_once` [:138]; expired claim redelivered by reclaim [:268]; repeated timeouts dead-letter [:303]; message/claim/dead-letter survive restart [:653-717].
- PINNED: ledger idempotency-key dedup — `tests/ledger/test_store.py::test_exact_redelivery_is_suppressed` [:110]; `test_concurrent_identical_appends_write_once` [:164]; lost-race savepoint handling [:698-736]; machinery [VERIFIED src/paa/ledger/store.py:148-210].
- PINNED (fold level): redelivered TRIGGER_RECEIVED dedupes by trigger id; crash-between-the-two-appends surfaces as undecided — `tests/ambient/test_notification_policy.py::test_redelivered_received_rows_dedupe_and_order_is_first_seen` [:339], `test_a_trigger_without_its_decision_is_undecided_never_refused` [:324].
- MISSING: no test journals TRIGGER_RECEIVED/ELIGIBILITY_DECIDED through the real LedgerStore under the ADR-0008 idempotency key (the designed producer contract at [VERIFIED src/paa/core/types.py:532-576] — "a redelivered append dedupes"); grep finds zero test files referencing TRIGGER_RECEIVED. Worse: **the ambient package has no production consumer** — nothing in src/ outside `paa/ambient` itself journals triggers or creates tasks from them (only tests import it) [VERIFIED grep of src/ minus ambient]. So "exactly-once intake effects" at the system level cannot currently fail-first because there is no production path. D1's options: (a) pin the store-level contract (journal both events twice under the designed key → one row), and record the producer-wiring as an E-list/future item; (b) build a minimal producer — out of D1's fail-first scope, likely Wave-3 scope creep. Recommend (a) + explicit handoff note.
- Write-set: tests/ambient/ or tests/ledger/test_store-adjacent new file (no src change for option (a)). SURFACE.

### 6. Concurrent recovery sweeps and sweep-lock behavior — MISSING (the clearest gap)
- No sweep lock exists. `boot_sweep` guards only within one sweep (seen-set, keyset pagination, mid-sweep-touched lineage drops to next boot) [VERIFIED src/paa/ledger/recovery.py:1168-1240]. `lock_correlation` serializes per-lineage ledger appends only [VERIFIED src/paa/ledger/store.py:155-171; src/paa/storage/relational/dialect.py:328].
- Concrete hazard: every `Runtime.build()` runs boot_recovery by default [VERIFIED src/paa/runtime.py:972-973]; a `paa serve` daemon plus any CLI command on the same home = two concurrent sweeps. `_requeue` enqueues with a fresh message id each time and queue enqueue has no dedupe [VERIFIED src/paa/ledger/recovery.py:1670-1700; src/paa/storage/queue/sqlite_backend.py:155-200] → double requeue = the same task driven twice. Sweep-audit rows dedupe (idempotency discriminator + suppress-if-latest-is-sweep [VERIFIED src/paa/ledger/recovery.py:1479-1519]) but the queue effect does not.
- No test anywhere exercises two sweeps running concurrently (grep for concurrent/parallel/gather sweep: none).
- Expected decision to document: either a global sweep lease (queue lock primitive already exists: `SqliteDistributedLock` [VERIFIED src/paa/storage/queue/sqlite_backend.py:466-520, tests/storage/test_queue.py:387-474]) making the second sweep a no-op (refuse), or enqueue dedupe by correlation on the ORCHESTRATOR_CORE stream. DEEP (new mechanism + fail-first: two concurrent sweeps produce exactly one requeue).
- Write-set: src/paa/ledger/recovery.py (hotspot), src/paa/storage/queue/ (if enqueue-dedupe route), tests/ledger/test_recovery.py.

### 7. Concurrent workspace writers and rollback — PARTIAL
- PINNED (kill-mid-rollback): `tests/effects/test_rollback_chaos.py::TestKillAtEveryBoundary::test_kill_sweep_re_run_settles_every_effect_exactly_once` [:124] — kill at each walk boundary, sweep twice (idempotence), re-run clean, each effect settled exactly once; effects crash-window carry: `tests/effects/test_producer.py::TestCrashWindows` [:599+] (sweep carries the proposed effect; rollback compensates once).
- PINNED (drift + rollback): `tests/ledger/test_recovery.py::TestWorkspaceReconciliation` (drift triggers rollback [:403]; rollback recorded in ledger [:436]; baseline after rollback is the restored tree [:565]; production snapshotter reconcile [:1016-1041]); `TestTheRollbackRestorePointTracksTheRestoredMark` [:1138].
- MISSING: *concurrent* writers — no test has two writers mutating a workspace while the sweep reconciles/rolls back (grep "concurrent writer|two writers" → only ledger state_version races, not workspace). The rollback is a full-tree restore [VERIFIED recovery `_reconcile_workspace` / snapshotter restore contract at src/paa/ledger/recovery.py:1552-1649] — a concurrent writer's post-checkpoint work would be silently reverted. Cross-domain flag: rollback + concurrent writers is the most dangerous interaction in the matrix.
- Fail-first: writer B appends a file mid-sweep; assert the rollback either refuses (locks the lineage) or the outcome is named, never silently clobbered. Complexity: DEEP if locking the workspace during sweep; SURFACE if the decision is "single-writer per lineage is a documented precondition, violation detected at next checkpoint".
- Write-set: src/paa/ledger/recovery.py (hotspot), src/paa/validation/workspace.py, tests/ledger/test_recovery.py.

### 8. Provider success followed by lost acknowledgement — PINNED at decision-table level (caveat: pure vs mutating)
- The exact state (provider succeeded, outcome row lost) reduces to dangling PROPOSED; the pinned decision table: interrupted *mutating* call never auto-repeats (OUTCOME_UNKNOWN) — `tests/pipelines/test_replay.py::test_interrupted_mutating_call_never_auto_repeats` [:156], `test_a_corrupt_result_row_is_outcome_unknown_not_a_forged_null` [:109], `test_completed_without_an_attested_result_is_outcome_unknown` [:133]; interrupted *pure* call re-executes exactly once — `test_interrupted_pure_call_reexecutes` [:146], and end-to-end `tests/pipelines/test_replay_chaos.py::test_crash_sweep_resume_completes_with_zero_duplicate_effects` [:186] (model invoked exactly 3+1 for think-boundary). Coder file-edit table: `tests/coder/test_recovery_chaos.py::TestClassifyInterrupted` [:165+] (applied/not_applied/unknown per hash evidence; never guess).
- Caveat for D1: the *provider-side spend duplication* on a pure-call re-execution is accepted-and-documented ("the interrupted pure call re-executes once" [VERIFIED tests/pipelines/test_replay_chaos.py:28-30]) but the acceptance ("duplicate provider invocation is bounded at one") is not stated as a matrix decision. Chat layer: `test_killed_turn_is_closed_exactly_once` [tests/chat/test_replay_chaos.py:209]. W2 C4/C3 (usage reconciliation, bearer delivery idempotency) overlap on the provider boundary — handoff.
- Remaining work: documentation only. SURFACE.

### 9. Child-process cancellation and process-tree cleanup — PINNED
- `tests/sandbox/test_cancellation.py` (cancel kills the tree leaving no orphan [:103]; without timeout [:145]; re-raises promptly [:178]; reaps without warnings [:196]); `tests/sandbox/test_subprocess_backend.py::test_process_tree_is_killed_leaving_no_orphan`; `tests/sandbox/test_session.py` (kill -9 reaps tree [:381]; grandchild holding pipes cannot delay/escape [:722]; envelope kill [:503]); coder loop journals FAILED on cancel and re-raises (`tests/coder/test_cancellation.py::test_cancel_during_tool_run_journals_failed_and_reraises` [:155]).
- Env-gated lanes (docker test_docker_backend.py "cannot leave an orphan behind"; win32 Job Object KILL_ON_JOB_CLOSE) run in CI, not here. Remaining: none material. SURFACE (matrix documentation).

### 10. Restore/import interrupted at every durable boundary — MISSING (owned by D2)
- Export exists (`src/paa/ledger/export.py` export_jsonl/parse_since; CLI door `paa ledger export` [VERIFIED src/paa/cli/main.py:394-442]); **no import/restore machinery exists** (grep for `def import|def restore|import_jsonl` in ledger/cli: only the workspace snapshotter restore). Class 10 cannot be tested until D2 builds import; D1's matrix should define the durable-boundary kill set (per-event append, per-blob, envelope header/footer, index rebuild) that D2's import must survive, then pin after D2 lands. Handoff: D1 ← D2 sequencing required.

## Wave-3 task partitioning proposal (D1 implementation)

Group by write-set so implementers are disjoint; recovery.py is the contention point and must be ONE writer or sequenced:

- **T-D1a — intake/idempotency cluster (classes 5, part of 4)**: tests/ambient + a new ledger-level ambient journaling test (store-level contract, option (a) above). No src change expected. Disjoint from all others.
- **T-D1b — workspace/rollback/sweep cluster (classes 1, 2, 6, 7)**: src/paa/ledger/recovery.py + src/paa/validation/workspace.py + src/paa/storage/queue (sweep-lock or enqueue-dedupe) + tests/ledger/test_recovery.py. ONE writer owns recovery.py this wave (it is also a CODE_MAP hotspot: 6 pinned line refs, task B2 re-pins them — sequence B2 before/after, don't interleave). This is the DEEP cluster; if it must split, split sweep-lock (6) from workspace-rollback (7) sequentially on the same file, never in parallel.
- **T-D1c — thread worktree orphan (class 2 thread half)**: src/paa/thread/engine.py + tests/thread/. Disjoint from T-D1b files; coordinate on the *decision* (prune-on-create vs refuse-with-name) but not on files.
- **T-D1d — policy/retry decision (class 3)**: src/paa/runtime.py run-path or a pure projection check + tests/ledger/test_mandate.py. Note: runtime.py is Wave-2 C1's hotspot (Runtime.build composition root) — restrict edits to the run/resume path, not build; or defer to after C1 lands.
- **T-D1e — matrix document + documentation-only pins (classes 4, 8, 9)**: a single fault-matrix doc (docs/, e.g. docs/recovery-fault-matrix.md or an ADR) consolidating the ten classes with decision/expected-result/evidence columns + docstring touch-ups where a decision is undocumented (class 3's resume-under-grant, class 8's one-reexecution bound). No behavior change.
- **T-D1f — class 10**: blocked on D2; record as "defined-kill-set, pinned post-D2".

Cross-domain interactions to flag in Wave-3 briefs:
1. Rollback + concurrent writers (class 7 × class 6): a sweep's tree restore vs a live writer — the most dangerous pair; the sweep-lock work (6) must state whether a sweep holds any workspace-level exclusion.
2. Sweeps + workspace (6 × 1/2): double sweep → double requeue → double run → double workspace mutation; fixing 6 without 7's single-writer statement leaves the hazard one hop downstream.
3. Thread crash-truth × ledger sweep: thread lineages are SKIPPED_THREAD_LINEAGE [VERIFIED recovery.py:190-201]; any thread-side cleanup (T-D1c) must not add events that flip a thread lineage into "resumable task" shape.
4. B2 (CODE_MAP re-pin) × T-D1b: recovery.py line citations move; land B2 first or re-pin after.

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- Source: the matrix maps each class to the authoritative code (ledger/queue/sandbox/ambient) — citations above are path:line exact.
- Load: queue concurrency pinned (exactly-once claims); the *unpinned* load case is concurrent sweeps/requeue duplication (class 6) and concurrent workspace writers (class 7) — both named above.
- Hostile input: intake guard corpus tests (tests/ambient/test_intake_guard.py:315-475) cover injection/oversized/malformed; recorder covers torn/tampered tails.
- Operability: `paa doctor` surfaces stall watchdog verdict [VERIFIED src/paa/cli/main.py:837-849]; queue dead-letters inspectable; no operator door exists for "orphan worktree" or "duplicate requeue" today (T-D1c/T-D1b add or document them).
- Reversal: for the MISSING rows the fail-first tests named above are the reversal tests (sweep-lock removed → double-requeue test fails; worktree prune removed → orphan test fails; store-level ambient dedupe removed → redelivered append duplicates).

## Out-of-scope findings (for COMMS/board)

1. **Execution-run IN_FLIGHT row: docstring claims sweep resolves it, code does not** [VERIFIED src/paa/runtime.py:477-489 vs grep-no-IN_FLIGHT-in src/paa/ledger/recovery.py]. Derived state, so cosmetic — but a documented behavior with no code path. Suggest docstring fix in whichever wave touches runtime.py (W2 C1 likely).
2. **Ledger-stall watchdog not wired into the daemon** — `paa doctor` only [VERIFIED src/paa/cli/main.py:837-849]; tests/ledger/test_stall_watchdog.py pins verdicts but no daemon loop consults them. Spec §6.3 does not list stall detection; worth an explicit board row (D1 or E-list).
3. **Ambient package has no production consumer** (class 5 above) — the ADR-0061 guard is tested in isolation; the producer-side wiring (poll → journal TRIGGER_RECEIVED → enqueue) does not exist. This is a larger gap than the audit's §6.3 wording implies; needs an explicit orchestrator decision (wire vs record-as-future).
4. `scripts/drill_kill_resume.py` `--iterations` mode exists (real SIGKILL drill, N3.2) but is not wired into any CI lane; its dry-run mode is the scripted evidence path [VERIFIED scripts/drill_kill_resume.py:3-74]. Consider a slow/chaos-marked lane for it in Wave-3 gates.
5. Sandbox ResourceWatchdog/HeartbeatTracker (worker liveness) [VERIFIED src/paa/sandbox/watchdog.py:1-40] — heartbeat-death of a wedged worker is a fault class the spec's ten do not name; already tested in tests/sandbox/test_session.py (idle tree timeout, breach kill) — matrix doc should name it as an eleventh row.

## Work log

- [2026-12-21] Read brief, STANDING-ORDERS, 00-mission, COMMS.md (last line read: ORCH DECISION WAVE-0 @ 13:13:50Z).
- Verified spec §6.3 ten fault classes; surveyed recovery machinery (ledger/recovery.py, runtime.py, daemon.py, storage/queue, recorder, ambient, sandbox, thread, effects, marketplace).
- Ran scoped pytest: test_recovery.py (49P), replay/rollback chaos (9P), chat/coder chaos (47P). All green.
- Classified all ten classes with evidence; identified 3 hard gaps (sweep lock, worktree orphan cleanup, ambient store-level journaling) + 1 D2-dependent (class 10); proposed 6-task Wave-3 partitioning with cross-domain flags.
