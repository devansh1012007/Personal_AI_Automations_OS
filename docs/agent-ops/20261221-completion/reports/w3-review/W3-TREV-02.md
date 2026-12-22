# W3-TREV-02 — independent test review of Wave 3's test/verification surfaces

ORCH-DIGEST:START
status: DONE
task: W3-TREV-02 (read-only review of T-301..T-307/T-309 test work product)
verdict: APPROVE-WITH-CHANGES
counts: 10 findings (2 MEDIUM, 8 LOW); 30 files reviewed (29 test files + scripts/drill_retention_soak.py); 8 wave-3 reports audited; [RAN] 291 tests green across 6 scoped suites (backup 81, sweep-lock/single-flight 12, retention 53, usage 59, mandate+intake+ambient 72, orphan 14) + conventions lock 22 + soak drill reproduced exactly; 4 read-only revert probes re-proving fail-first claims (sweep lease, requeue dedupe, grant-posture bound, trigger lineage)
top3risks: (1) soak drill's "all referenced survived / GC interlock in vivo" claim is vacuous — the drill runs cold_lake_gc="off", no GC ever ran (R-W3-001); (2) sweep-lease lapse-mid-lineage + takeover composition untested — the D2 live-message dedupe backstop under takeover is not pinned (R-W3-004); (3) D3 GC-vs-in-flight-export interlock remains unpinned (documented deferral) + two small backup-matrix accuracy slips (R-W3-010, R-W3-002/003)
digest_lines: 9
ORCH-DIGEST:END

Read first, in order: `templates/STANDING-ORDERS.md` (the 20261221-completion copy), all nine
`reports/w3-impl/*.md` (T-301, T-302, T-303, T-304, T-305, T-306 impl + recovery, T-307, T-309),
then every file from `git diff --name-only 5a9cf8e4..HEAD -- tests/ scripts/` (30 files). I own
only this report; no repo edits, no commits (probe scripts live in /tmp/w3rev/).

## 1. What I ran (evidence base; every claim below carries its command or path:line)

- [RAN `.venv/bin/python -m pytest tests/backup -p no:cacheprovider --tb=no` -> **81 passed in 5.34s**] — matches W3-RECOVERY-05's "81 passed" exactly.
- [RAN `tests/ledger/test_recovery_sweep_lock.py tests/ledger/test_recovery_concurrent_writers.py tests/integration/test_recovery_single_flight.py` -> **12 passed**]
- [RAN `tests/retention tests/storage/test_queue_retention.py tests/daemon/test_retention_tick.py` -> **53 passed**]
- [RAN `tests/runtime/test_usage_feeder.py tests/agents/test_budget_late_usage.py tests/agents/test_child_terminal_usage_row.py tests/models/test_provider_usage_honesty.py tests/agents/test_adapter_usage_attestation.py` -> **59 passed**]
- [RAN `tests/ledger/test_mandate.py tests/ambient/test_trigger_journal.py tests/daemon/test_intake_exactly_once.py` -> **72 passed**]
- [RAN `tests/thread/test_orphan_prune.py` -> **14 passed in 1.20s**]
- [RAN `tests/conventions/test_import_conventions.py` -> **22 passed in 110s**] — W3-RECOVERY-06's post-fix claim confirmed.
- [RAN `.venv/bin/python scripts/drill_retention_soak.py --iterations 24 --messages 50 --sweep-every 3` -> exit 0; **done=400 marks=72 ledger=48 blobs=24 page_count=152**] — byte-for-byte the numbers W3-RECOVERY-06 published.
- [RAN `tests/ledger tests/integration` -> 459 passed; `tests/daemon --collect-only` -> 31 tests] — W3-IMPL-02's "481 passed, 1 xfailed" reconciles: 482 then + 8 retention-tick tests added later = 490 now = 459 + 31.

## 2. Fail-first evidence — verified, not taken on faith (dimension 1)

Four read-only revert probes in `/tmp/w3rev/` (in-memory monkeypatching of `paa` source; the repo
tree was never touched):

- **Probe A — T-302 concurrent leg** (revert = `SqliteDistributedLock.acquire/refresh` always
  True, the pre-fix "no lease" shape): two gathered `boot_sweep()`s -> `scanned=2, enqueues=2,
  deferred=[False, False]`. The committed test asserts `scanned sum==1 / enqueues==1 / exactly one
  deferral` -> **FAILS under revert**. The report's out-of-tree scratch claim is real.
- **Probe B — T-302 sequential leg** (revert = `_lineage_has_live_message` -> False, the pre-fix
  unconditional enqueue): control run gives live-message count 1 after two boots; reverted third
  boot -> **2 live messages**. `test_a_resweep_does_not_enqueue_a_second_copy` fails. Real.
- **Probe C — T-309 grant-posture bound** (revert = `_grant_bounded_mode` -> `self._mode`, the
  pre-T-309 unbounded mint): READ_ONLY grant + loosened SAFE live + mutating step -> committed
  `phase=BLOCKED`, reverted `phase=COMMITTED`. The promoted pin
  `test_a_loosened_policy_does_not_widen_the_grants_posture` **fails under revert** — the XPASS
  promotion story checks out end-to-end.
- **Probe D — T-301 deterministic lineage** (revert = `_lineage_for` -> `uuid4()`, the report's
  sed-replica): one redelivered trigger -> **4 rows instead of 2**. The redelivery-dedup arms of
  `tests/ambient/test_trigger_journal.py` fail. Real.

Fail-first by construction (verified by reading, no probe needed):

- T-303: the whole 14-test suite calls `engine.prune_orphan_worktrees()`, which did not exist in
  the pristine engine (commit 50e38183 adds it) — every test is red pre-commit. The report's
  "proven red against pristine engine.py (14 failures)" is credible and structurally guaranteed.
- T-305 interruption matrix: each armed cut asserts `pytest.raises(_Interrupted)` — **losing a
  boundary mark or idempotent re-check means the arm never fires and the test goes red at the
  `raises`** — fail-first is structural, per the file's own docstring (tests/backup/test_interrupted_import.py:14-19).
- T-309 feeder: `_StubRouter.complete_structured` (the OLD seam) raises `AssertionError`
  (tests/runtime/test_usage_feeder.py:112-115) — reverting the adapter switch fails the arms by
  construction.
- T-307: `_StubRouter`-style design at the adapters is equivalent; the every-exit-path arms
  assert `usage.provenance == "unavailable"` which `None` fails.

No "cannot-fail" test was found in the wave-3 set. The weakest fail-first posture in the set is
W3-IMPL-07's `test_budget_late_usage.py` — the report itself honestly labels those pins as
invariant pins of pre-existing BudgetLedger behavior, not fail-first-by-construction (they pin
wave-2 semantics; the fail-first member — the correction row — was NEEDed and landed as T-309's
types.py half only, emission still deferred to the orchestrator owner).

## 3. Determinism / isolation (dimension 2)

Clean overall. No wall-clock dependence anywhere except: retention's injected `NOW`
(conftest.py:27, every "older than" is exact arithmetic), the soak drill's real-clock anchor
(justified in its docstring: the queue's ack stamps the real clock, drill_internal determinism),
and the probe list below. No shared mutable fixtures (each test builds its own home/db/ledger;
`reset_settings_cache()` hygiene is consistently applied around PAA_HOME env flips). No order
dependence detected (parametrized cuts are independent; the retention suite's seeds are
per-test).

The bounded-growth assertions are REAL numbers, not exit-0 theatre:
`tests/retention/test_bounded_growth.py:112-150` asserts **exact** steady states (done ==
7*25, runs == 5*10, marks == 3*CYCLES with a per-lineage >3 query, ledger == 2*CYCLES with
`verify_all_chains()` clean, idempotent re-sweep deletes 0, page_count plateau within +2), plus
the control leg (`test_growth_without_retention_is_unbounded`) proving the pre-fix shape. The
drill's `_assert_convergence` (scripts/drill_retention_soak.py:237-276) is likewise numeric —
and I reproduced its numbers exactly (§1).

Findings: R-W3-008 (three bounded sleeps, one without rationale).

## 4. The interruption matrix (dimension 3) — verdict: real and complete, two accuracy slips

`SPECIFICATIONS` (tests/backup/test_interrupted_import.py:139-180) holds exactly 12 cuts:
`manifest`, `blobs`, `blobs-mid` (after first `place_blob`), `ledger-batch-k`,
`ledger-mid-txn` (inside batch 2's transaction after its first row insert — rolls back whole),
`ledger` (whole-ledger boundary mark), `tables-mid` (after the first table's transaction),
`tables`, `files-mid` (after first `restore_file`), `files`, `rebuild`, `verify` (crash after
the verify mark, before journal deletion). **Coverage answer: yes** — the INV-08 vocabulary
{manifest, blobs, ledger-batch-k, tables, files, rebuild, verify} is fully present as
journal-phase marks, plus mid-blob / mid-file / mid-table / mid-transaction cuts.

- **Convergence to the SAME state**: each parametrized case imports uninterrupted into a fresh
  home first, captures `_capture_state` (ledger (sequence_id, event_hash) pairs, head rows,
  per-table counts, file tree with sha256 digests, blob presence, blob-file count), then
  crash-armed import, disarm, re-run, and asserts `_capture_state == reference_state`,
  `report.ledger_rows == len(seeded_home.events)`, journal gone, and a **third run refuses as
  non-empty**. Idempotence is asserted with values, not vibes.
- **"No duplicate effects"**: asserted via full state equality + ledger row count + `types.count`
  assertions in the companion suites. Verified in the running suite (81 passed).

Two accuracy slips (both cosmetic, neither reduces coverage): R-W3-002 (the `ledger-batch-k`
cut's note says "crash after batch 1 of 2 committed" but its predicate `int(value) >= 2` fires
after batch **2** of 2; the batch-1-committed durable state IS covered — by `ledger-mid-txn`)
and R-W3-003 (W3-RECOVERY-05 §4 says "twelve cuts" then enumerates eleven — the plain `ledger`
boundary mark is the unnamed twelfth).

## 5. The sweep-lock tests (dimension 4) — verdict: the asked-for paths are covered

- **Staleness / crash-holder**: `test_a_crashed_holder_lease_expires_and_the_next_boot_sweeps`
  (stale lease row planted in SQL) + `test_a_lapsed_lease_stops_the_sweep_honestly`
  (lease lapsed mid-sweep via the `LeaseExpiringRequeuer` hook; truthful `scanned` count +
  `recovery.sweep_lease_lost` log; next boot sweeps the remainder). Both driven by SQL row state
  / injected hooks, no sleeps.
- **CLI-vs-daemon double-boot**: ledger level
  (`test_a_deferred_boot_names_the_live_holder_and_does_not_wait`) AND composition-root level
  (`tests/integration/test_recovery_single_flight.py` — a real `Runtime.build` beside a live
  foreign-holder lease completes, defers visibly (`runtime.boot_sweep_deferred`), and the next
  boot sweeps normally; plus `test_a_normal_boot_runs_its_sweep_and_releases_the_lease`).
- **Raced restore**: `test_a_writer_landing_mid_restore_is_converged_away` and
  `test_a_writer_racing_the_restore_is_named_not_absorbed` — the latter pins the whole
  detect-name-settle-next-sweep chain including the suppressed post-resume checkpoint (the
  second-order hole the report honestly describes as found-by-first-test-run).

Honest limits (self-reported, confirmed): both "processes" are asyncio tasks over one loop;
cross-process exclusion rests on `SqliteDistributedLock`'s own documented write serialisation;
Redis topology untested (fake only). Accepted as scoped-to-sandbox evidence. Gap not covered by
anyone: R-W3-004 (lease lapse mid-lineage + takeover by a second engine — the D2 dedupe
backstop composition).

## 6. Retention safety (dimension 5)

- **"Ledger never pruned" IS test-pinned with values.** `test_ledger_census_reports_and_ledger_survives`
  (census reports 2, count stays 2), and — the strong legs — `test_bounded_growth.py:136`
  asserts ledger == 2*CYCLES **across a 14-simulated-day horizon with chain verification after
  every sweep**, and the drill asserts `ledger == 2*iterations` over 24 simulated days. A
  mutation adding `DELETE FROM system_state_ledger WHERE recorded_at < cutoff` (any window
  ≤ 14 days) goes red in three places. Source-side: the only DELETE in sweeper.py is on
  recovery marks [VERIFIED src/paa/retention/sweeper.py:111]; ledger is census-only.
- **References-checked-before-delete**: `test_gc_on_deletes_only_unreferenced_blobs` pins all
  four reference sources (signal blob_uri, artifact blob_uri, artifact sha256_checksum, ledger
  blobbed-payload stubs) — only the orphan goes; kept_live_reference == 4 asserted by digest set
  equality. Dry-run GC counts without deleting. Idempotence (`test_gc_on_is_idempotent`),
  double-census TOCTOU honestly documented.
- **Against the backup blob store specifically**: the D3 interlock (GC must not delete a blob an
  in-flight `paa backup export` has listed but not yet copied) is **NOT test-pinned** — it is
  the documented D-005 coordination-only deferral in both T-305 and T-306 reports, and
  W3-RECOVERY-06's claim that the census "is a superset of backup/importer.py's reference
  verification" is about reference *coverage*, not about export-time coordination. R-W3-010.
- **Dry-run verifiably non-mutating**: yes, and well — `test_dry_run_deletes_nothing_and_previews_the_wet_counts`
  (would_delete == wet deleted, domain by domain), `test_dry_run_leaves_every_row_in_place`,
  staging orphans survive dry, `test_vacuum_is_skipped_in_dry_run_and_reports_due` asserts **no
  marker file** is written. The daemon's first-tick forced preview is separately pinned
  (`test_first_retention_tick_is_a_preview_even_when_not_dry`) plus the enabled-gate rollback pin.

## 7. Usage (dimension 6, T-307/T-309)

- **Double-counting guards**: structural one-feed-per-turn at the single adapter call site
  (src/paa/runtime.py:206-215, verified — the router aggregate and the estimator are fed from
  the same `StructuredTurn.usage` at the same site); `test_two_identical_samples_are_two_genuine_calls`
  deliberately pins that content-digest dedup would *undercharge*; the terminal row renders the
  attestation verbatim (`test_a_reported_attestation_rides_the_terminal_row_verbatim` — dict
  equality incl. `total_tokens: None`); `test_the_settle_consumes_the_attestation_once` +
  `_attested_usage_steps` purity.
- **Late usage after settle**: `test_budget_late_usage.py` — settle-once (late known record
  changes nothing, committed unchanged, unknown stays 1), redelivery idempotent, unreserved key
  charges nothing, reservation (not the late larger count) is the bound.
- **Unknown-usage still charges (wave-2 semantics)**: `test_the_unavailable_claim_settles_unknown_not_free`
  (adapters file) + `test_a_turn_with_no_reported_usage_feeds_the_honest_unknown` +
  `unknown_samples_contribute_nothing_and_are_counted` — unknown feeds `unreported_samples`,
  zero prices state `cost_estimation_active: false`. Honest-absent default on the terminal row
  (`test_a_result_without_an_attestation_leaves_the_key_absent`).

The feeder is now production-reachable end-to-end (run-door attach/detach incl. the failure
path, fresh floor per drive, unattributed counting, build wiring vs injected-adapter None) —
all in the 23-test file, all green in my run.

## 8. Mutation thinking — plausible bugs each set would MISS (dimension 7)

- **T-301**: a real ambient producer that re-derives lineage correctly but journals with
  attempt>0 unconditionally (the ADR-0008 re-decision door) — no pin on attempt semantics for
  triggers; the reference producer hard-codes attempt=0. Also: two producers journaling the
  same trigger concurrently (the store-level concurrent-append pin exists at
  tests/ledger/test_store.py:164, but the two-producer *journaling* shape is not composed).
- **T-302**: TTL shorter than ONE lineage's fold+appends — refresh is per-lineage, so a single
  slow lineage can outrun the lease; the takeover window is untested (R-W3-004). Redis
  requeue-idempotency is pinned against a fake client only (commands, not server semantics).
- **T-303**: repo-side `.git/worktrees/<uuid>` admin metadata + `paa-thread/<uuid>` branch of a
  *removed* orphan (the sweep rmtree's the tree only) — no test asserts the git-side leftover is
  named in the removal log. A record file appearing between the record check and the ledger
  read (TOCTOU) — benign either way (parked), unpinned.
- **T-304/T-309**: a grant whose recorded posture string is malformed (outside the closed
  vocabulary) degrades to the unbounded live mode — code-documented
  (orchestrator.py:2478-2483) but unpinned (R-W3-006). ASK/AUTO shared-row semantics are pinned
  only by the (a) leg's commit.
- **T-305**: crash between journal creation and the `manifest` mark (fresh journal, zero
  phases) — the re-gate-on-resume branch (importer.py:579-581) is code-handled, unpinned
  (R-W3-005). Export under a *live* daemon (not just a second connection) rests on the
  predecessor's WAL pin. The flock is per-open-file-description — same-process concurrent
  imports rely on it too (TestConcurrency pins one-wins, good).
- **T-306**: `queue.done` rows whose `completed_at` is NULL (never acked) — the purge predicates
  on `completed_at < cutoff`, so NULL rows are never candidates (safe direction, unpinned);
  marks of lineages whose head row is terminal but marks carry NULL workspace (benign); the
  engine-side `_requeue` vs queue-layer `requeue_if_absent` now exist as two parallel
  implementations of the same dedup — the 1-line recovery.py rewire is NEEDed but unlanded, so
  the *engine's* SQL check and the *queue's* method can drift apart silently.
- **T-307/T-309**: `SUBAGENT_CHILD_USAGE_LATE` has zero production emitters — the member's
  append-dedup under its discriminator (`subagent-child:<id>:usage-late:<digest>`) is asserted by
  reasoning only (the ADR-0008 machinery is pinned generically, but not for this member,
  R-W3-007). RouterToolCallingModel still calls the payload-only method (coder-path under-count
  stands — NEEDed, honestly reported).

## 9. Missing edge cases — concrete, prioritized sketches (dimension 8)

1. **(HIGH-value, cheap) Drill GC leg — make the vacuous claim true.** Add
   `--cold-lake-gc {off,dry-run,on}` to `scripts/drill_retention_soak.py` (default stays off for
   the growth leg), add a second convergence assertion when `on`: `steady["blobs"] ==
   iterations` AND `steady["blobs"] == archived_count` with deletes==0 in the CSV — now "every
   referenced artifact survived" is an assertion against a live GC, not an off switch. ~15 lines
   in `_settings`/argparse + one assert block. Closes R-W3-001.
2. **Lease-takeover composition** (tests/ledger/test_recovery_sweep_lock.py): engine A with a
   requeuer hook that expires the lease row mid-lineage-1 (extend `LeaseExpiringRequeuer`),
   then run engine B to completion while A is paused inside the hook, then finish A. Assert
   `live_message_count == 1` — i.e. the D2 live-message dedupe is the belt under the lease's
   braces during a takeover window. Deterministic via hooks, no sleeps. Closes R-W3-004.
3. **Import crash-before-first-mark**: patch `_gate_empty_install` to raise `_Interrupted`
   inside the armed run; assert the journal was created and deleted (fresh, zero phases), and
   the re-run re-gates and converges to the reference state. One new entry in `SPECIFICATIONS`
   (`"manifest-pre"`). Closes R-W3-005.
4. **`_grant_bounded_mode` pure unit pins** (tests/ledger/test_mandate.py or a small
   test file): `_grant_bounded_mode(AUTO, "banana") is AUTO`, `_grant_bounded_mode(AUTO, None)
   is AUTO`, `_grant_bounded_mode(SAFE, "read_only") is READ_ONLY`, `_grant_bounded_mode(ASK,
   "ask") is ASK` (shared-row equality). 6 lines. Closes R-W3-006.
5. **SUBAGENT_CHILD_USAGE_LATE append-dedup pin**: mirror T-301's shape — two identical appends
   under discriminator `subagent-child:<id>:usage-late:<digest>` on one lineage -> one row; a
   different digest -> two rows. ~15 lines. Closes R-W3-007.
6. **NULL `completed_at` done-row** pin (tests/retention): seed a done row with NULL
   completed_at; assert `would_delete == 0` (never a candidate — the conservative direction).
7. **Fix the `ledger-batch-k` predicate or note** (one token): predicate `int(value) >= 1` makes
   the cut match its label; the label edit makes the label match the predicate. Closes
   R-W3-002; R-W3-003 is a one-word report errata (no repo change — reports are committed; note
   for the orchestrator's wave-close digest).
8. **Concurrent `_claim_and_run`** (tests/daemon): two daemons' passes gathered over one queued
   message (not sequential) -> exactly one runs it; composes the storage-level claim pin at the
   daemon seam. Optional (composition already covered indirectly).

## 10. Report claims-vs-reality spot-checks (2-3 per report)

| Report | Claim | Verdict |
| --- | --- | --- |
| W3-IMPL-01 | 14 new tests (10 ambient + 4 daemon) | ✅ counted by reading both files |
| W3-IMPL-01 | queue-level pins at tests/storage/test_queue.py:138/:268 | ✅ [VERIFIED] both exist at exactly those lines |
| W3-IMPL-01 | sed-replica fail-first (6/10 red) | ✅ core property replicated (probe D: 4 rows vs 2) |
| W3-IMPL-02 | queue_locks DDL in both schemas | ✅ schema_sqlite.sql:594 / schema_postgres.sql:528 |
| W3-IMPL-02 | 481 passed + 1 xfailed | ✅ reconciles with today's tree (482 then + 8 later retention-tick tests = 490 = 459+31) |
| W3-IMPL-02 | both fail-first legs | ✅ replicated (probes A and B) |
| W3-IMPL-03 | 14/14 green, hostile-shape coverage | ✅ [RAN] 14 passed; symlink/traversal/mode-000/dead-ledger all read as claimed |
| W3-IMPL-03 | fail-first vs pristine engine (14 failures) | ✅ by construction (method absent pre-50e38183) |
| W3-IMPL-04 | six-test class + strict xfail pin | ✅ present and green; (b)'s "reversal test" framing is accurate |
| W3-IMPL-04 | xfail promotion path | ✅ probe C proves the promoted pin fails without T-309's bound |
| W3-RECOVERY-05 | tests/backup 81 passed | ✅ [RAN] exact |
| W3-RECOVERY-05 | importer fixes §2.1/§2.3/§2.4 | ✅ [VERIFIED importer.py:353 (restored-form INSERT), :669 (`seen = start + inserted`), :724 (per-table transaction)] |
| W3-RECOVERY-05 | twelve cuts cover the vocabulary | ⚠️ coverage true; enumeration lists 11 of 12 (R-W3-003); `ledger-batch-k` label/predicate mismatch (R-W3-002) |
| W3-RECOVERY-06 | soak drill numbers | ✅ reproduced exactly (done=400 marks=72 ledger=48 blobs=24 page_count=152) |
| W3-RECOVERY-06 | conventions lock 22 passed post-fix | ✅ [RAN] 22 passed |
| W3-RECOVERY-06 | "blobs=24 (all referenced survived)" as the GC interlock in vivo | ❌ **overclaim** — the drill runs `cold_lake_gc: "off"` (drill:81), no GC ran; the assertion is vacuous (R-W3-001). The real interlock pin is the unit test `test_gc_on_deletes_only_unreferenced_blobs` |
| W3-IMPL-07 | 4 unit test files, scoped green | ✅ within my 59-test run |
| W3-IMPL-07 | fail-first by revert (adoption/shape/emit) | ✅ by construction (assertions read the typed field directly; stub design) |
| W3-IMPL-07 | the process-incident disclosure | ✅ candid; no evidence of residue (commits list exactly the 4 files + report) |
| W3-IMPL-09 | adapter switch + recorder + run door in runtime.py:182-357 | ✅ [VERIFIED] read in source |
| W3-IMPL-09 | XPASS(strict) then promotion | ✅ corroborated by probe C (revert -> COMMITTED -> pin fails) |
| W3-IMPL-09 | mypy 315 files / ruff clean on my files | not re-run by me (time budget); the files pass pytest and the code paths read clean — [ASSUMED] from evidence |

## 11. Findings (ID / severity / location / fix)

- **R-W3-001 [MEDIUM]** — scripts/drill_retention_soak.py:81 (+ W3-RECOVERY-06-T-306.md digest
  line 14, §6 line 126): the drill runs `cold_lake_gc: "off"` with no override, so
  "all referenced survived" / "the every-blob-survives reference interlock exercised in vivo"
  is vacuous — no GC ran, nothing was ever at risk. Fix: sketch §9.1 (a `--cold-lake-gc` leg),
  or restate the claim as a growth assertion. The unit-level interlock pin is real and green, so
  this is evidence-wording debt, not a safety hole.
- **R-W3-004 [MEDIUM]** — tests/ledger/test_recovery_sweep_lock.py: the lease is refreshed
  only *between* lineages (recovery.py:1400), so a single slow lineage can outlive the TTL; the
  existing tests cover lapse-detected-at-next-refresh and crashed-holder expiry, but not
  lapse-then-takeover-while-still-sweeping (where the D2 live-message dedupe is the actual
  backstop — that composition is unpinned). Fix: sketch §9.2.
- **R-W3-002 [LOW]** — tests/backup/test_interrupted_import.py:151-154: the `ledger-batch-k`
  note says "crash after batch 1 of 2 committed" but the predicate `int(value) >= 2` fires
  after batch 2 of 2 (the whole ledger durable). The batch-1-committed durable state is covered
  by `ledger-mid-txn`, so coverage is intact; fix the note or the predicate (sketch §9.7).
- **R-W3-003 [LOW]** — W3-RECOVERY-05 report §4: "twelve cuts" then enumerates eleven (the plain
  `ledger` boundary mark is the unnamed twelfth). Report errata for the wave-close digest.
- **R-W3-005 [LOW]** — tests/backup/test_interrupted_import.py: the crash between journal
  creation and the `manifest` mark (fresh journal, zero phases -> re-gate on resume,
  importer.py:579-581) is code-handled but not test-pinned. Fix: sketch §9.3.
- **R-W3-006 [LOW]** — src/paa/agents/orchestrator.py:2478-2483 / tests/ledger/test_mandate.py:
  `_grant_bounded_mode`'s tolerant-parse arm (recorded posture outside the closed vocabulary ->
  live mode unbounded) has no direct pin. Fix: sketch §9.4.
- **R-W3-007 [LOW]** — tests/runtime/test_usage_feeder.py: the member's append-dedup under its
  discriminator is pinned by vocabulary/replay only; the store-level dedup (the ADR-0008
  machinery applied to `subagent-child:<id>:usage-late:<digest>`) is asserted by reasoning.
  Fix: sketch §9.5.
- **R-W3-008 [LOW]** — sleeps: tests/daemon/test_intake_exactly_once.py:327 (`0.5`, justified
  in the negative-probe sense), :380 (`0.2`, **no rationale comment**),
  tests/daemon/test_retention_tick.py:199 (`0.05`, loop observation). All bounded, none
  mask a race; replace :380 with a batch-count assertion when convenient.
- **R-W3-009 [LOW]** — tests/daemon/test_intake_exactly_once.py:262-291:
  `test_two_daemons_never_double_run_one_message` runs the two daemons' passes sequentially;
  the true concurrent composition rests on tests/storage's claim pins. Composition gap only
  (sketch §9.8).
- **R-W3-010 [LOW, known deferral]** — the D3 interlock (retention GC vs an in-flight
  `paa backup export` mid-copy) remains unpinned — documented as coordination-only per D-005
  in both T-305 and T-306 reports; nobody's test asserts a blob listed in an in-flight export
  survives the GC. When D3 is picked up, the pin belongs in tests/retention (a fake export
  holding a census snapshot vs a wet sweep).

## 12. Overall judgment

The wave-3 test surfaces are genuinely strong work product: fail-first claims I could check
were checked and held (4/4 probes reproduced the pre-fix failures); determinism is the default,
with injected clocks and hook-driven interleavings instead of sleeps everywhere it matters; the
interruption matrix and bounded-growth suite assert exact numeric states; and the reports'
self-reported limits (single-loop "processes", fake redis, unrun lanes) are candid and
accurate — the one place the evidence outran the truth is the drill's GC-interlock sentence
(R-W3-001). Nothing found rises to REJECT or blocks the wave; the two MEDIUMs are
evidence-quality and one untested composition, both fixable in well under a day by the sketches
above.

What I did NOT verify: the full `tests/` gate (orchestrator's), ruff/mypy re-runs, the Postgres /
docker / win32 lanes, live-Redis and live-S3 behaviour, and multi-process (forked) sweep
behaviour — matching every sibling report's honest scope lines.
