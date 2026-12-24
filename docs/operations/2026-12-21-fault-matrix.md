# Recovery and lifecycle fault matrix — the decision register

Status: **register consolidated** (run `20261221-completion`, wave 3, task T-308, agent
W3-IMPL-08). This is the single fault-matrix document the plan asked for: the ten fault
classes of spec §6.3 (`docs/agent-ops/20261221-completion/spec-mirror.md:314-323`), plus one
out-of-plan class the wave-0 investigation named (heartbeat death of a wedged worker). Each
class records the fault verbatim, the current coverage (fail-first tests + the wave-3 commits
that landed them), the documented recovery decision in the plan's own vocabulary — *resume,
refuse, reconcile, compensate, park for human decision* (`docs/agent-ops/20261221-completion/spec-mirror.md:325`) — and the residual gaps with owners. The exit contract is one sentence
(`docs/agent-ops/20261221-completion/spec-mirror.md:327`): each class has a fail-first test,
a documented recovery decision, and no duplicate external side effect in the tested
replay/restart path.

Sources consolidated: the wave-0 fault-matrix investigation (W0-INV-08, the class-by-class
survey) and the nine wave-3 implementation reports (T-301..T-307, T-309; T-305 and T-306 are
their recovery agents' reports — the timed-out originals' content is inherited there). The
audit's own wording is the row the wave answered (`docs/agent-ops/20261221-completion/audit-mirror.md:77`).
Coverage legend: **PINNED** = the named fail-first tests exist and are green; **PARTIAL** =
related coverage exists but the named fault is not directly pinned; **MISSING** = no coverage.

## 1. Coverage table

| # | Fault (spec §6.3, verbatim) | Status | Fail-first tests (primary) | Wave-3 commits | Decision (spec vocabulary) |
|---|---|---|---|---|---|
| 1 | crash during task/workspace preparation | **PARTIAL** | `tests/ledger/test_recovery.py` requeue/checkpoint pins; thread crash-truth | — (pre-existing; decision documented) | resume; reconcile (drift → rollback) |
| 2 | partial workspace creation and orphan cleanup | **PINNED** | `tests/thread/test_orphan_prune.py` (14); `tests/marketplace/test_specialist_installer.py`; `tests/ledger/test_recovery.py` | 50e38183 (T-303); 87b86cd0 (W2, T-201) | reconcile (prune provable orphans); park-for-human (crash window) |
| 3 | retry after authorization or policy changes | **PINNED** | `tests/ledger/test_mandate.py` TestResumeAfterPolicyChange (7) + submit-time pins | 5701c7b0 (T-304); 6044d951 (T-309 promotion); 742fd586 (T-311 mandate docstring truth) | refuse (stale submit; boundary); resume under grant; refuse to widen |
| 4 | torn journal/NDJSON tail and interrupted session resume | **PINNED** | `tests/recorder/test_record.py`; `tests/pipelines/test_replay.py`; chat/coder chaos | — (pre-existing; this register is the decision doc) | refuse (torn tail); resume (session, exactly-once close) |
| 5 | duplicate trigger/redelivery and exactly-once intake effects | **PINNED** | `tests/ambient/test_trigger_journal.py` (10); `tests/daemon/test_intake_exactly_once.py` (4); queue/store pins | b509eb66 (T-301) | resume / refuse / idempotent re-run (per-fault table, §5 below) |
| 6 | concurrent recovery sweeps and sweep-lock behavior | **PINNED** | `tests/ledger/test_recovery_sweep_lock.py` (8); `tests/integration/test_recovery_single_flight.py` (2); `tests/ledger/test_recovery_requeue_wiring.py` (4) | 52bf056f (T-302); 2a69cf7a + 68042e99 (T-306 queue primitive); ea7f4f39 (T-311 rewire) | refuse-to-run (defer, name holder); reconcile (expiry, no-op requeue) |
| 7 | concurrent workspace writers and rollback | **PINNED** | `tests/ledger/test_recovery_concurrent_writers.py` (2); kill-mid-rollback pins | 52bf056f (T-302) | reconcile (converge / detect-name-settle-next-sweep); refuse-to-loop |
| 8 | provider success followed by lost acknowledgement | **PINNED** | `tests/pipelines/test_replay.py` decision table; `tests/pipelines/test_replay_chaos.py`; late-usage/settle pins | 95a44cde + 720c0ea2 (T-307); 961ac406 (T-309 feeder); 742fd586 (T-311 fold claim) | reconcile (pure re-executes once; mutating never auto-repeats → park unknown) |
| 9 | child-process cancellation and process-tree cleanup | **PINNED** | `tests/sandbox/test_cancellation.py`; `tests/sandbox/test_session.py`; `tests/coder/test_cancellation.py` | — (pre-existing) | reconcile (kill + reap the tree, journal FAILED, re-raise) |
| 10 | restore/import interrupted at every durable boundary | **PINNED** | `tests/backup/test_interrupted_import.py` (12 cuts) + drill/no-secrets suites (81 total) | 9a8933b7 + f920cbe6 (T-305 core; with 3176e871, db25c454, 214aeec0, a9e2e7f4, 78d83160, 293e86b0, c0d1a444) | resume (idempotent re-run); refuse (tampered/non-empty/concurrent) |
| 11* | heartbeat death of a wedged worker — **out-of-plan** | **PINNED** | `tests/sandbox/test_session.py` idle-timeout + breach-kill | — (pre-existing) | kill on breach/idle-timeout (envelope, not the clock); reconcile |

Tally: of the plan's ten classes, **9 PINNED, 1 PARTIAL (class 1), 0 MISSING**; the out-of-plan
heartbeat class (11*) is PINNED and recorded here per the wave-0 investigation's ask.

## 2. Per-class register

### Class 1 — crash during task/workspace preparation

- **Fault (verbatim):** "crash during task/workspace preparation."
- **Coverage: PARTIAL.** The produced states are pinned: the sweep re-queues an in-flight
  lineage with `recovered=True` and a resume phase (`tests/ledger/test_recovery.py:87`,
  `TestBootSweep::test_in_flight_task_is_resumed`), the resume writes the checkpoint the next
  crash needs (`tests/ledger/test_recovery.py:495`), and the thread side records its
  workspace manifest at every segment start so a clean crash resumes
  (`tests/thread/test_crash_truth.py:102`). What remains: no test kills *inside* preparation —
  between `TASK_REQUESTED` and the queue enqueue, or mid-manifest-walk of the workspace
  checkpoint — so the fault itself is covered only indirectly through the sweep-level requeue
  pins. The class-6 single-flight work (`src/paa/ledger/recovery.py:1296`) closed the
  double-drive leg of this window, not the preparation kill itself.
- **Decision (documented):** **resume** — the boot sweep re-queues open lineages and the run
  continues from its checkpoint; on workspace drift the decision is **reconcile** by rollback
  (the `RecoveryOutcome` vocabulary — RESUMED / ROLLED_BACK and the rest — at
  `src/paa/ledger/recovery.py:159`). Sourced from the wave-0 matrix's class-1 row plus the
  outcome enum's own docstring; no wave-3 report changed the decision.
- **Residual gaps + owners:** the two named fail-firsts (kill between submit and enqueue; kill
  during the manifest walk). Owner: a future wave with the `tests/ledger` + `tests/runtime`
  write-sets (the wave-0 partitioning's D1b cluster note).

### Class 2 — partial workspace creation and orphan cleanup

- **Fault (verbatim):** "partial workspace creation and orphan cleanup."
- **Coverage: PINNED** — three surfaces, one verified no-hole:
  - marketplace: a failed install leaves no row and no orphan
    (`tests/marketplace/test_specialist_installer.py:904`) and an idempotent reinstall reruns
    every gate (`tests/marketplace/test_specialist_installer.py:923`) — the crash-window
    reconciliation landed in wave 2 (commit 87b86cd0, task T-201).
  - ledger-side: a deleted workspace is survivable (`tests/ledger/test_recovery.py:467`).
  - thread: `ThreadEngine.prune_orphan_worktrees` (`src/paa/thread/engine.py:600`) plus 14
    fail-first tests in `tests/thread/test_orphan_prune.py` — a planted orphan is removed
    (`tests/thread/test_orphan_prune.py:75`), and the real crash window (birth rows landed,
    registration lost) is parked, not deleted (`tests/thread/test_orphan_prune.py:104`) —
    landed in wave 3 (commit 50e38183, task T-303).
  - runtime-side: verified no hole — `runtime.py` creates no task workspaces; scratch jails
    are atomic `mkdtemp` with the documented "/tmp cleanup is the platform's job" decision
    (W3-IMPL-02's report, class-2 runtime-side survey).
- **Decision (documented, T-303's design section):** **reconcile** — a uuid-named directory
  with no record and a ledger that positively never recorded it is deleted, idempotently,
  never raising; **park-for-human** — the lineage-recorded crash window is parked with a
  `thread_engine.worktree_orphan_parked` warning because v1 has no terminal state that marks a
  workspace disposable (deletion would be a guess); **refuse** — an unreadable ledger deletes
  nothing (unknown is never treated as "no row"); record-backed trees are never touched.
- **Residual gaps + owners:** (a) the repo-side `.git/worktrees` admin metadata and
  `paa-thread/<uuid>` branch of a *parked* orphan stay the operator's `git worktree remove` /
  `prune` call — deliberate, documented in the park log; (b) no `paa thread prune` CLI verb
  (the public engine method is the door; `cli/thread.py` owner: future wave); (c) a THREAD
  terminal disposal state (which would let the sweep own the git-side prune too, and put
  removals on the chain) is a journal-vocabulary decision for the orchestrator/E-list.

### Class 3 — retry after authorization or policy changes

- **Fault (verbatim):** "retry after authorization or policy changes."
- **Coverage: PINNED.** Submit-time refusal was already pinned
  (`tests/ledger/test_mandate.py:501`, `test_stale_policy_version_refuses`); wave 3 landed the
  resume/redelivery half — `TestResumeAfterPolicyChange`
  (`tests/ledger/test_mandate.py:928`, six tests + the gate-level pair in
  `tests/agents/test_policy.py`, commit 5701c7b0, task T-304) — and the one guarantee that
  wave 0 called MISSING: the grant-posture bound on resume landed at the run-context mint
  (`src/paa/agents/orchestrator.py:709`, `_context_for`, with the pure grant-row ceiling
  `src/paa/agents/orchestrator.py:2487`), and its strict-xfail pin was promoted to the plain
  BLOCKED assertion `test_a_loosened_policy_does_not_widen_the_grants_posture`
  (`tests/ledger/test_mandate.py:1051`; commit 6044d951, task T-309).
- **Decision (documented, T-304's Decision section, now fully in code):** stale policy at
  submit → **refuse** (`MANDATE_REFUSED(reason=policy_changed)`, its own lineage, no
  `TASK_REQUESTED`); resume/redelivery of an in-flight task → **resume under the original
  immutable grant** (the authority trail is never rewritten, delegated authority only narrows,
  redelivery mints no grant); an effect the current policy denies → **refuse at the
  enforcement boundary** (`POLICY_BLOCKED`, the task parks in BLOCKED for the operator, never
  silently re-authorised under the stale grant); a loosened live policy → **refuse to widen**
  (the minted posture is bounded by the grant's recorded posture, stricter-of via
  set-inclusion over the permission-mode grant matrix).
- **Residual gaps + owners:** none — the last named gap (the stale `src/paa/ledger/mandate.py:51`
  docstring sentence) landed in the wave-3 improve pass (commit 742fd586, task T-311):
  the module docstring now states the reverse bound and points at the promoted pin
  (`src/paa/ledger/mandate.py:51`; the bound itself at `src/paa/agents/orchestrator.py:709`,
  its pin at `tests/ledger/test_mandate.py:1051`). The register's original row (NEED posted
  by T-309, owner "future wave") is retired; a future wave following it would have redone
  landed work.

### Class 4 — torn journal/NDJSON tail and interrupted session resume

- **Fault (verbatim):** "torn journal/NDJSON tail and interrupted session resume."
- **Coverage: PINNED** (three layers, all pre-existing; the wave-0 matrix called the
  remaining work "matrix documentation only", which this register completes):
  - recorder: a torn tail is its own field, not a chain break
    (`tests/recorder/test_record.py:257`); appending onto a torn tail is refused
    (`tests/recorder/test_record.py:299`); machinery at `src/paa/recorder/record.py:320`.
  - pipelines: a torn final line from a crash is skipped, not fatal
    (`tests/pipelines/test_replay.py:215`).
  - interrupted sessions: a killed turn is closed exactly once
    (`tests/chat/test_replay_chaos.py:209`); the coder classify-interrupted table
    (`tests/coder/test_recovery_chaos.py:165`, `TestClassifyInterrupted` — applied /
    not_applied / unknown per hash evidence, never guessed).
- **Decision (documented):** **refuse** — a torn tail is reported and never silently
  truncated, and extending onto it is refused; **resume** — an interrupted turn closes
  `FAILED(interrupted)` exactly once and redelivery completes with zero duplicate effects.
  Unknown is never converted to failure and blindly retried.
- **Residual gaps + owners:** none material (wave-0 wording); docker/win32 sandbox lanes are
  env-gated and run in CI, not in this sandbox.

### Class 5 — duplicate trigger/redelivery and exactly-once intake effects

- **Fault (verbatim):** "duplicate trigger/redelivery and exactly-once intake effects."
- **Coverage: PINNED at every seam that exists in production today.** Queue exactly-once
  claims under concurrency (`tests/storage/test_queue.py:138`); ledger idempotency-key dedup
  (`tests/ledger/test_store.py:110`); fold-level redelivery (`tests/ambient/test_notification_policy.py:324`).
  The previously-unpinned designed contract — the producer journals both events per trigger
  under the ADR-0008 key so a redelivered append dedupes (`src/paa/core/types.py:573`) — is
  now executable: `tests/ambient/test_trigger_journal.py` (10 tests;
  `TestRedeliveredTriggerJournalsOnce` at `tests/ambient/test_trigger_journal.py:193`,
  `TestCrashBetweenTheAppendsResumesExactlyOnce` at `tests/ambient/test_trigger_journal.py:288`)
  and the daemon seams `tests/daemon/test_intake_exactly_once.py`
  (`TestDispatchRedeliveryIsANoop` at `tests/daemon/test_intake_exactly_once.py:209`;
  restart-no-re-ingest at `tests/daemon/test_intake_exactly_once.py:302`). Landed in wave 3
  (commit b509eb66, task T-301); fail-first proven by a sed-replica with random lineages
  (6 of 10 red).
- **Decision (documented, T-301's per-fault table):** exact or re-stamped duplicate trigger →
  **reconcile** (idempotent re-run: dedupe, incumbent row wins, no operator action);
  redelivery after a config change re-decides differently → **refuse** to re-decide (the
  journaled decision stands; re-decision requires an attempt bump per ADR-0008); crash between
  the two journal appends → **resume** (journal the pair again; the mid-state surfaces as
  digest-undecided, never dropped); dispatch crash between run and ack → **resume** the
  delivery and no-op the work (zero new ledger rows; `run()` answers the terminal projection,
  `src/paa/agents/orchestrator.py:582`); daemon restart over a drained backlog → **refuse**
  (processed rows are never resurrected); a crash-stranded claim → **resume** (redone exactly
  once).
- **Residual gaps + owners:** the production ambient producer does not exist (D-008): nothing
  outside `paa/ambient` journals `TRIGGER_RECEIVED` or creates tasks from triggers — the
  contract is pinned so a future producer must derive the journaling lineage deterministically
  from the trigger id. Owner: orchestrator ruling (wire vs record-as-future) + future wave.

### Class 6 — concurrent recovery sweeps and sweep-lock behavior

- **Fault (verbatim):** "concurrent recovery sweeps and sweep-lock behavior."
- **Coverage: PINNED.** Wave 0 called this the clearest gap (no sweep lock existed); wave 3
  closed both legs: `boot_sweep` is single-flight under a TTL lease row `lock:sweep:boot`
  (`src/paa/ledger/recovery.py:1296`), and the requeue is idempotent on every substrate —
  `recovery.py` `_requeue` calls the queue layer's `requeue_if_absent` through the guarded
  attribute read (`src/paa/ledger/recovery.py:2018`; the call site at
  `src/paa/ledger/recovery.py:2021`), so a live queue message for the lineage suppresses
  the enqueue wherever the queue lives. Tests: `tests/ledger/test_recovery_sweep_lock.py`
  (8; two concurrent sweeps drive the task exactly once at
  `tests/ledger/test_recovery_sweep_lock.py:89`; a re-sweep does not enqueue a second copy
  at `tests/ledger/test_recovery_sweep_lock.py:223`) and
  `tests/integration/test_recovery_single_flight.py` (a boot beside a live daemon lease
  defers visibly and completes at `tests/integration/test_recovery_single_flight.py:32`),
  plus the wiring pins `tests/ledger/test_recovery_requeue_wiring.py` (4 — the redis
  re-sweep dedup at the engine, the guarded-contract wiring, the sqlite regression leg,
  and the lease-takeover mid-lineage composition).
  Commits: 52bf056f (T-302). The queue-layer primitive for the other substrate —
  `requeue_if_absent` on both backends (`src/paa/storage/queue/base.py:287`) — landed with
  T-306 (commits 2a69cf7a + 68042e99); the call-site rewire itself landed in the wave-3
  improve pass (commit ea7f4f39, task T-311, R-W3-001 — the substrate-local probe it
  deleted is what the redis topology's double re-enqueue rode on).
- **Decision (documented, T-302's per-fault table):** concurrent sweeps → **refuse-to-run
  (defer)**: the loser skips the sweep visibly (`skipped_reason` names the live holder),
  never waits, never deadlocks — single-flight under the lease, the ledger stays
  authoritative; holder crash mid-sweep → **reconcile** (TTL expiry frees the row at the next
  acquire; mid-sweep lease loss stops the sweep honestly with a truthful `scanned` count —
  the sweep is idempotent, the next boot finishes); repeated boots with no progress →
  **reconcile** (the no-op requeue: only `done`/`dead` messages free the lineage).
- **Residual gaps + owners:** the redis-queue topology's call-site rewire has landed —
  `recovery.py` `_requeue` goes through `queue.requeue_if_absent` and the substrate-local
  probe is deleted (commit ea7f4f39, task T-311; pinned by
  `tests/ledger/test_recovery_requeue_wiring.py`, all four red under the reverted probe);
  the register's original row (NEED posted by T-306, owner "the next wave owning
  `ledger/recovery.py`") is retired. Remaining: the Postgres lane of the lease SQL is
  unverified in this sandbox (the `queue_locks` DDL exists in both schemas).

### Class 7 — concurrent workspace writers and rollback

- **Fault (verbatim):** "concurrent workspace writers and rollback."
- **Coverage: PINNED.** Kill-mid-rollback was already pinned (kill at each walk boundary,
  sweep twice, every effect settled exactly once — `tests/effects/test_rollback_chaos.py:124`).
  The missing *concurrent-writers* half landed in wave 3 (commit 52bf056f, T-302):
  `tests/ledger/test_recovery_concurrent_writers.py` — a writer landing mid-restore is
  converged away (`tests/ledger/test_recovery_concurrent_writers.py:82`); a writer racing
  the restore is named, not absorbed (`tests/ledger/test_recovery_concurrent_writers.py:118`).
  Machinery: the post-restore re-manifest and raced detection log
  `recovery.workspace_restore_raced` (`src/paa/ledger/recovery.py:1884`), and the
  post-resume checkpoint is suppressed when residual exists so the raced tree never becomes
  the baseline (`src/paa/ledger/recovery.py:1762`).
- **Decision (documented, T-302's per-fault table):** a writer landing before/during the
  restore's steps → **reconcile (converge)**: the full-tree restore reverts it, the tree ends
  exactly at the checkpoint; a writer landing at/after the restore → **detect-and-name,
  settle next sweep**: the residual is named in the record's detail and logged, the old mark
  stands, and the next sweep rolls the residual back with a ledger row; a racing writer that
  persists → **refuse-to-loop**: one verification, no retry loop — an unbounded writer is
  named per sweep, never chased. Single-writer-per-lineage during the reconcile window is the
  documented precondition; violation is detected, never silently absorbed.
- **Residual gaps + owners:** none named by wave 3 (the second-order hole — a raced tree
  laundered into "known-good" by the post-resume checkpoint — was found and closed inside
  T-302).

### Class 8 — provider success followed by lost acknowledgement

- **Fault (verbatim):** "provider success followed by lost acknowledgement."
- **Coverage: PINNED** at the decision-table level (pre-existing; wave 0 called the remaining
  work "documentation only" — this register is that documentation). The exact state reduces
  to a dangling PROPOSED row: an interrupted *mutating* call never auto-repeats
  (`tests/pipelines/test_replay.py:167`); a corrupt result row is OUTCOME_UNKNOWN, not a
  forged null (`tests/pipelines/test_replay.py:120`); completed-without-attested-result is
  OUTCOME_UNKNOWN (`tests/pipelines/test_replay.py:144`); an interrupted *pure* call
  re-executes exactly once (`tests/pipelines/test_replay.py:157`); end-to-end, a crash-sweep
  resume completes with zero duplicate effects (`tests/pipelines/test_replay_chaos.py:186`).
  Wave-3 adjacent accounting (spec §6.4) hardened the same boundary: a late/repeated usage
  record after an unknown settle changes nothing (`tests/agents/test_budget_late_usage.py:38`,
  commit 95a44cde); the child terminal row carries the verbatim typed usage
  (`tests/agents/test_child_terminal_usage_row.py:208`, commit 720c0ea2); the usage feeder is
  production-reachable (commit 961ac406, T-309); and the fold's `_NO_PHASE_CHANGE` claims
  the fifth child member `SUBAGENT_CHILD_USAGE_LATE`
  (`src/paa/ledger/replay.py:571`, commit 742fd586, task T-311) — a journaled late-usage row
  now folds without the per-row unknown-event warning, pinned by
  `tests/ledger/test_replay_usage_late.py` (3).
- **Decision (documented):** **reconcile** — the interrupted pure call re-executes exactly
  once and the provider-side duplicate invocation is **bounded at one** (the acceptance the
  chaos suite states at `tests/pipelines/test_replay_chaos.py:24`); the interrupted mutating
  call is OUTCOME_UNKNOWN and never blindly retried — **park** for the operator's decision
  path; no second aggregation of one attestation (the terminal row renders verbatim, the
  settle reads it once).
- **Residual gaps + owners:** the fold-claim half of the original row has landed (commit
  742fd586, task T-311 — `_NO_PHASE_CHANGE` claims `SUBAGENT_CHILD_USAGE_LATE` at
  `src/paa/ledger/replay.py:571`, pinned by `tests/ledger/test_replay_usage_late.py`); the
  register's original NEED for it is retired. What remains is the emission site: no
  production code journals the `SUBAGENT_CHILD_USAGE_LATE` row yet — honestly stated where
  the contract lives (`src/paa/core/types.py:497` names the emission site as the orchestrator
  owner's; `src/paa/ledger/replay.py:560` states the member is contract-only until an emitter
  lands). Owner: orchestrator.py owner in a future wave (NEED posted by T-309 stands for
  that half alone).

### Class 9 — child-process cancellation and process-tree cleanup

- **Fault (verbatim):** "child-process cancellation and process-tree cleanup."
- **Coverage: PINNED** (pre-existing; wave 0: "remaining: none material"). Cancel kills the
  tree leaving no orphan (`tests/sandbox/test_cancellation.py:103`); the subprocess backend
  kills the process tree leaving no orphan (`tests/sandbox/test_subprocess_backend.py:213`);
  kill -9 reaps the tree (`tests/sandbox/test_session.py:475`); a grandchild holding pipes
  cannot delay or escape the envelope (`tests/sandbox/test_session.py:816`); the coder loop
  journals FAILED on cancel and re-raises (`tests/coder/test_cancellation.py:155`).
- **Decision (documented):** **reconcile** — cancellation converts into a hard kill of the
  whole process tree with reaping (no orphan, no warning), and the driving loop journals
  `FAILED(interrupted)` and re-raises rather than swallowing the cancel; nothing is retried
  silently.
- **Residual gaps + owners:** the docker and win32 sandbox lanes are env-gated (they run in
  CI, not in this sandbox — the standing caveat every wave-3 report carries).

### Class 10 — restore/import interrupted at every durable boundary

- **Fault (verbatim):** "restore/import interrupted at every durable boundary."
- **Coverage: PINNED.** Wave 0 marked this MISSING (no import machinery existed; the class
  was owned by the D2 dependency). Wave 3 landed the whole door (task T-305, recovery
  agent): the importer with its journal and lock (`src/paa/backup/importer.py:573` journal
  open; lock path constant at `src/paa/backup/importer.py:127`), and the fault-class-10
  matrix — `tests/backup/test_interrupted_import.py:256` — twelve cuts, each crashing *after*
  a boundary's durable write (manifest, blobs, blobs-mid, ledger-batch-k, ledger-mid-txn,
  tables, tables-mid, files, files-mid, rebuild, verify), then converging to exactly the
  reference state, journal gone, and a third run refusing as a non-empty target; plus the
  clean-machine restore drill and no-secrets negatives (81 backup tests green). Commits:
  3176e871 + db25c454 + 214aeec0 (inherited units) and 9a8933b7 (importer) + f920cbe6
  (fault-class-10 matrix + drill) + a9e2e7f4 + 78d83160 + 293e86b0 + c0d1a444 (atomic
  publish, CLI doors, verifier rename).
- **Decision (documented, T-305's fault-class-10 section):** an interrupted import →
  **resume**: the re-run converges idempotently to the reference state (per-table
  all-or-nothing transactions, the batch-count journal boundary, the prefix invariant); a
  tampered set → **refuse** before any write (the journal is created only after payload
  verification — an orphan journal for an import that never happened is itself pinned as a
  defect); two imports into one home → **refuse** one of them by name (the flock gate);
  restored vs interrupted are always distinguishable (journal deletion marks completion).
- **Residual gaps + owners:** `LedgerStore.restore_event()` stays un-implemented on the
  store (ownership ruling — the raw-insert door lives in the importer with the same
  semantics); the ADR and operations-runbook page for `paa-backup/1` are deferred (the
  format contract is documented in `src/paa/backup/manifest.py:1`'s module docstring and the
  CLI's `--help`; a docs wave can lift it). Owner: future docs wave.

### Class 11 — heartbeat death of a wedged worker (OUT-OF-PLAN)

- **Out-of-plan, marked as such:** this class is *not* one of the plan's ten
  (`docs/agent-ops/20261221-completion/spec-mirror.md:314-323`); it is the wave-0
  investigation's fifth out-of-scope finding ("heartbeat-death of a wedged worker is a fault
  class the spec's ten do not name — the matrix doc should name it as an eleventh row"),
  recorded here per ruling D-008 (record as future item, no scope creep — no code change).
- **Fault (as named by the investigation):** a worker that stops emitting heartbeats while
  wedged — liveness loss, distinct from a resource breach.
- **Coverage: PINNED.** `tests/sandbox/test_session.py` — an idle session tree times out
  (`tests/sandbox/test_session.py:557`); a breaching child is killed by the envelope, not the
  clock (`tests/sandbox/test_session.py:597`); machinery: the ResourceWatchdog and
  HeartbeatTracker pair (`src/paa/sandbox/watchdog.py:1`).
- **Decision (documented):** liveness loss converts into a hard kill of the tree — **kill on
  breach / kill on idle-timeout** (the envelope enforces it, never a polling clock), then the
  class-9 vocabulary takes over (kill + reap, journal the failure). In the plan's vocabulary
  this is **refuse-to-keep-waiting → reconcile**: the wedged worker is never left running and
  never retried blindly.
- **Residual gaps + owners:** none — recorded here for completeness; the standing row lives
  in this register from now on.

## 3. Sources (consolidated reports)

- The specification §6.3: section head at
  `docs/agent-ops/20261221-completion/spec-mirror.md:308`, the ten classes at
  `docs/agent-ops/20261221-completion/spec-mirror.md:314-323`, the expected-result
  vocabulary at `docs/agent-ops/20261221-completion/spec-mirror.md:325`, the exit contract
  at `docs/agent-ops/20261221-completion/spec-mirror.md:327`. Audit wording:
  `docs/agent-ops/20261221-completion/audit-mirror.md:77`.
- W0-INV-08, the class-by-class fault matrix (the wave-0 survey this register consolidates):
  `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md:30`.
- T-301, class 5 (decision table at the cited line):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-01-T-301.md:39`.
- T-302, classes 6 + 7 + class-2 runtime survey:
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-02-T-302.md:78`.
- T-303, class 2 thread half (design + decision):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-03-T-303.md:38`.
- T-304, class 3 (Decision section):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-04-T-304.md:58`.
- T-305, class 10 (fault-class-10 fail-first section; the recovery agent's report — the
  timed-out predecessor's committed units are inherited and named there):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-05-T-305.md:186`.
- T-306, retention lifecycle + the class-6 queue-layer primitive (the recovery agent's
  report; it supersedes the timed-out agent's in-flight report, which stays uncommitted):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-RECOVERY-06-T-306.md:88`.
- T-307, usage/cost truth (class-8-adjacent accounting statement):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-07-T-307.md:121`.
- T-309, usage feeder + the class-3 grant-posture promotion (accounting statement; the
  promotion is its Unit 2):
  `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-09-T-309.md:141`.

Every `path:line` citation in this register was read against the working tree at
branch `ops/20261221-completion` before writing; the conventions lock
(`tests/conventions/test_docs_references.py`) enforces the same three promises
mechanically. Known repo-wide caveat, not this document's: the wave-3 source shifts
blanked citations in *other* docs (the already-NEEDed wave-close re-pin pass).
