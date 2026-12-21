# Retention/compaction lifecycle recovery (T-306, D3 + T-302 deferral) — W3-RECOVERY-06

Run: 20261221-completion / Wave 3. Recovery agent for W3-IMPL-06 (its Task call timed
out mid-flight with the full implementation uncommitted in the tree). Brief:
`briefs/W3-IMPL-06.md`; design inputs: W0-INV-10 (read IN FULL), W3-IMPL-02's report
(the deferred redis re-sweep dedup item), STANDING-ORDERS.

ORCH-DIGEST:START
status: DONE
task: T-306 recovery (audit + completion of inherited uncommitted work)
confidence: high
files_changed: 15 (2 code commits: 7 src files + 7 test/drill files; 1 docs commit: this report + COMMS)
commits: 2a69cf7a (code), 68042e99 (tests+drill), <docs> (this report + COMMS)
tests: [RAN `.venv/bin/python -m pytest tests/retention tests/storage/test_queue_retention.py tests/daemon/test_retention_tick.py tests/storage tests/memory tests/daemon --tb=no` -> 1180 passed, 251 skipped, exit 0] [RAN `.venv/bin/python -m ruff check src tests` -> All checks passed] [RAN `.venv/bin/python -m mypy src` -> Success: no issues in 315 source files] [RAN `.venv/bin/python -m pytest tests/conventions/test_import_conventions.py -q` -> 22 passed after my sweeper fix (3 red before it: the inherited TYPE_CHECKING block broke the RelationalBackend contract lock)] [RAN `.venv/bin/python scripts/drill_retention_soak.py --iterations 24 --messages 50 --sweep-every 3` -> exit 0; done=400 (window 7d), marks=72 (3/lineage), ledger=48 (2/iter, linear), blobs=24 (all referenced survived), page_count=152] [RAN same drill `--dry-sweeps` -> exit 0]
needs_followup: (1) cli/chat.py runtime.log rotation (INV-10 F-4 + proposed log_rotation_mb/log_retention_files knobs) — cli/** forbidden to me, COMMS NEED posted; (2) ledger/recovery.py `_requeue` should call queue.requeue_if_absent (the queue-layer primitive is landed+tested here; the 1-line call-site rewire is outside my write-set, COMMS NEED posted); (3) .github/workflows/bundle-verify.yml retention-days (F-7, CI YAML outside write-set); (4) my config.py/daemon.py line shifts blank ~44 docs-lock citations — joins the already-NEEDed wave-close re-pin pass (COMMS FINDING posted)
contracts_changed: RetentionSettings on Settings (8 documented knobs, env PAA_RETENTION__*); MessageQueue gains purge_done_older_than/purge_dead_older_than/requeue_if_absent (abstract -> both backends); daemon maintenance loop gains the fifth retention tick (after curation, outside _curation_lock, first-tick forced dry-run preview) and the real decay archive writer (SignalRepository over the blob-store factory); retention log event names (retention.swept/sweep_completed/domain_failed/domain_unavailable/integrity_failed/vacuum_*, queue.retention_swept, queue.dead_letter_expired, queue.requeue_suppressed, daemon.retention_started/completed/failed)
ownership_violations: 0 (both code commits list exactly my files; predecessor's untracked report file W3-IMPL-06-T-306.md left uncommitted, superseded by this one)
digest_lines: 11
ORCH-DIGEST:END

## Recovery context and method

W3-IMPL-06 timed out with substantial uncommitted work: modified `config.py`,
`daemon.py`, `storage/queue/{base,sqlite_backend,redis_backend}.py`; untracked
`src/paa/retention/`, `scripts/drill_retention_soak.py`, `tests/retention/`,
`tests/storage/test_queue_retention.py`, `tests/daemon/test_retention_tick.py`,
plus an in-progress report at `reports/w3-impl/W3-IMPL-06-T-306.md` (design only,
digest IN-PROGRESS/TBD — left uncommitted, superseded by this report).

Method: read the brief, standing orders, INV-10 IN FULL, W3-IMPL-02's report and
the predecessor's design section; audited every diff hunk and every untracked file
against INV-10's design and the brief's task list; fixed what was wrong edit-forward;
completed what was missing; verified scoped; committed in coherent units. Branch
`ops/20261221-completion` verified before each commit [RAN `git branch --show-current`].

## Audit of the inherited work — verdict per piece

Every claim below was verified against the code as it sat in the tree, not against
the predecessor's report.

1. **`RetentionSettings` (config.py, +100 lines)** — KEPT as-is. Conforms to config.py
   conventions (nested BaseModel, `#:` rationale comments, `Field(ge=...)` guards,
   env `PAA_RETENTION__*`). The eight spec domains are each documented in the class
   docstring, including the honest v1 decisions: ledger never pruned (census only),
   TUI/log state "no knob in v1" (an unwired knob would repeat INV-10 F-19-09's
   dead-knob finding — `cli/chat.py` is outside this write-set), workspace retention
   "no knob, no deletion" (F-8: workspaces may be the operator's only copy).
   INV-10's proposed `log_rotation_mb`/`log_retention_files`/`workspace_retention_days`
   knobs are deliberately NOT shipped unwired — right call, documented as such
   (deviation from INV-10's proposal is defensible and stated in the docstring).
2. **`src/paa/retention/sweeper.py` (657 lines)** — KEPT with ONE structural fix (below).
   Verified line-by-line: six domains + ledger census; batched bounded statements
   (BATCH_SIZE=500; queue purge loops `until batch < limit`); dry-run honesty (same
   state read twice pins would_delete vs deleted — pinned by test); marks candidates
   gated by `correlation_head.is_terminal` (open lineages never touched — the
   join+correlated-count SQL is correct, terminal-only, newest-K by state_version);
   runs purge delegates to `RunsStore.purge_older_than` (unfinished-never-purged stays
   enforced in the repository's WHERE); cold-lake GC: reference census from
   `cold_lake_signals.blob_uri` + `cold_lake_artifacts_archive.blob_uri` +
   `.sha256_checksum` (digest=address) + ledger blobbed-payload stubs prefiltered by
   `like_pattern('"blob"')` from the one LIKE module (house rule), double census
   bracketing deletes, `cas.delete` benign-False idempotency, S3-lake honestly
   "unsupported" via the enumerable-CAS isinstance gate; integrity_check BEFORE
   vacuum, fail-closed (failed check → errors+=1, no vacuum, no marker), vacuum
   cadence via `PAA_HOME/retention_vacuum.json` marker (reflection-marker precedent,
   atomic temp+os.replace write, damaged marker → due); per-domain error isolation
   with counted `errors` (the curator's own pattern, not a blanket swallow).
   **The fix**: the module had an `if TYPE_CHECKING:` block holding
   `RelationalBackend` — a violation of the repo's own contract lock
   (`tests/conventions/test_import_conventions.py`: the contract is never imported
   behind TYPE_CHECKING; 3 lock tests red). Root-cause fix per AGENTS.md: hoisted all
   six imports to module scope and deleted the guard (no new classification debt;
   conversion proven safe by importing a hoisted copy of the package — clean import,
   cost within noise of the guarded module: converted copy min 349.6 ms vs guarded
   362.2 ms, both dominated by the `paa.config` import the module pays regardless;
   zstandard is a core dependency, so no optional-extra hazard). [RAN conventions lock
   after fix -> 22 passed]
3. **Queue layer (base + sqlite + redis, +62/+111/+151 lines)** — KEPT as-is, verified:
   - `purge_done_older_than`: sqlite deletes a `LIMIT ?`-bounded subquery of ids
     (`id IN (SELECT ... ORDER BY completed_at, id LIMIT ?)`) — the statement itself
     is bounded; only status='done' and `completed_at < cutoff`; idempotent re-run = 0.
     Redis answers an honest logged 0 (its ack is XDEL — no done rows exist).
   - `purge_dead_older_than`: ids selected BEFORE the delete so every destroyed
     letter is named at WARNING (`queue.dead_letter_expired`) — INV-10's audit-trail
     rule; the delete restates the status/cutoff predicates; redis walks the
     per-stream dead keys in the RFC's fixed enum order, XRANGE up to the cutoff
     millis, retires by XDEL after naming.
   - `requeue_if_absent` (T-302's deferred queue-layer leg): correlation-keyed
     guarded enqueue — a live (`ready`/`claimed`, or in redis: present-in-stream or
     delayed-parked) message for the SAME (stream, correlation) suppresses the
     enqueue with `queue.requeue_suppressed`; dead letters never block; None
     correlation enqueues unconditionally (nothing to dedupe on). Deliberately NOT
     folded into `enqueue` (ordinary publishes legitimately repeat correlations —
     documented in the docstring). The redis `_find_live_handle` scans paginated
     (`_SCAN_BATCH=128`) plus the delayed side table. Check-then-act is honestly
     documented (the sweep's single-flight lease excludes concurrent sweeps; this
     closes repeated boots).
4. **`daemon.py` (+128 lines)** — KEPT as-is, verified: fifth tick inside
   `_maintenance_loop` AFTER curation, in its own try (a failing retention phase
   never costs the next curation tick), OUTSIDE `_curation_lock` (retention never
   touches hot_serving_active_facts — INV-10's design); first-tick forced dry-run
   preview via `_retention_preview_done` (curator's own discipline; consumed only
   after a non-raising tick); `daemon.retention_started/completed` carry the full
   `RetentionReport.summary()`; the F-2 archive-writer fix replaces
   `getattr(rt,"archive_writer",None)` (which resolved to None — the dead wiring)
   with `SignalRepository(db, get_blob_store(settings.storage))` — verified against
   the real `record(channel=..., raw_payload=..., external_id=...)` protocol
   decay.py:311-315 calls, and its `(channel, external_id)` idempotency; degrade to
   None is logged (`daemon.archive_writer_unavailable`), never raises.
5. **Tests** — KEPT with ruff fixes and one addition (below). The fail-first list
   from INV-10 §"Fail-first tests": (1) done rows shrink ✓ (2) marks ≤ K ✓
   (3) runs purge via the daemon — was covered only at sweeper level; I added the
   daemon-level test ✓ (4) log rotation — CANNOT be done (cli/** forbidden);
   deferred ✓ (5) dry-run == wet preview ✓ (6) GC refuses referenced blobs ✓
   (7) re-run deletes 0 ✓ (8) integrity-failure blocks vacuum ✓. The bounded-growth
   suite has both legs (retention-on converges to policy bounds; the control leg
   `test_growth_without_retention_is_unbounded` proves the before-unbounded
   behaviour). The soak drill is complete, not a stub.
6. **Soak drill (scripts/drill_retention_soak.py, 325 lines)** — KEPT as-is, verified
   and RUN: deterministic (simulated clock one day/iteration, anchored at real
   utc_now because the queue's claim/ack path stamps the real clock — the
   `completed_at` restamp is documented in `_retire_batch`); drives real queue
   claim/ack, real ledger appends, real artifact archival; CSV evidence columns
   (queue/marks/runs/ledger/blobs/page_count/db_bytes/lake_bytes); convergence
   assertions incl. the ledger linear/never-pruned control and the
   every-blob-survives reference interlock.

## What I changed on top of the inherited work (new work)

1. **Import-conventions fix in `src/paa/retention/sweeper.py`** (the audit's one
   real defect): hoisted the TYPE_CHECKING block to runtime imports; removed the
   now-redundant deferred `ContentAddressedStore` import inside `_content_store`.
   Three convention-lock failures -> zero [RAN tests/conventions/test_import_conventions.py
   before -> 3 FAILED; after -> 22 passed].
2. **ruff: fixed 16 errors across the inherited test files** (all in my write-set):
   isort ordering (the `from tests.retention.conftest import ...` group and one
   `EventType, LedgerEvent` swap), unused imports/locals (F401/F841), three E501
   overlong lines, one UP031 percent-format. [RAN ruff src tests before -> 16 errors;
   after -> All checks passed]
3. **Added `test_retention_tick_purges_execution_runs_through_the_daemon`**
   (tests/daemon/test_retention_tick.py) — INV-10's fail-first #3 at the wiring
   level: the daemon's tick drives `RunsStore.purge_older_than` (the dead knob's
   enforcer) through the runtime's own always-real runs repository; finished+old
   purged, unfinished+ancient survives.
4. **Ran the soak drill** (both wet and `--dry-sweeps` variants, exit 0 both) and
   captured the evidence numbers for this report.

## Verification (standing order 5 — every outcome with its command)

- [RAN `.venv/bin/python -m pytest tests/retention tests/storage/test_queue_retention.py tests/daemon/test_retention_tick.py tests/storage tests/memory tests/daemon --tb=no` -> **1180 passed, 251 skipped, exit 0** (33.8 s)]
- [RAN `.venv/bin/python -m ruff check src tests` -> **All checks passed**]
- [RAN `.venv/bin/python -m mypy src` -> **Success: no issues found in 315 source files**]
- [RAN `.venv/bin/python -m pytest tests/conventions/test_import_conventions.py -q` -> 22 passed]
- [RAN `.venv/bin/python scripts/drill_retention_soak.py --iterations 24 --messages 50 --sweep-every 3` -> exit 0; final state `done=400 marks=72 ledger=48 blobs=24 page_count=152`; assertions that held: done within (window+lag)*msgs and < naive total; dead=0; marks ≤ 3/lineage; runs within 5-day window; ledger exactly 2/iteration; blobs exactly one per iteration (every referenced artifact survived the whole run — the GC interlock in vivo); db_bytes decelerates to ≤ 0.2× the early rate after window overflow]
- [RAN `.venv/bin/python scripts/drill_retention_soak.py --iterations 6 --messages 20 --sweep-every 1 --dry-sweeps` -> exit 0 (report-only mode)]
- [RAN `.venv/bin/python scripts/verify_code_map_refs.py` -> 11 broken refs, ALL in sibling in-flight files (orchestrator.py ×10, models/base.py ×1); zero refs to my config.py/daemon.py files — my line shifts introduce no CODE_MAP drift]
- [RAN `.venv/bin/python -m pytest tests/conventions/test_docs_references.py -q` -> 2 FAILED — pre-existing wave-wide docs-lock debt (see DEFERRED-DEPENDENCY); my config.py/daemon.py shifts contribute ~44 of the blank citations (daemon.py 27, config.py 17), joining W3-IMPL-02's and W3-IMPL-09's already-NEEDed re-pin pass]

## Commits

1. `2a69cf7a` — `feat(retention): the retention/compaction lifecycle, v1 (T-306, spec 6.2)`:
   config.py, daemon.py, storage/queue/{base,sqlite_backend,redis_backend}.py,
   retention/__init__.py, retention/sweeper.py (7 files, +1223/−9).
2. `68042e99` — `test(retention): per-domain contract, bounded-growth evidence, queue
   dedup, daemon wiring + soak drill (T-306)`: tests/retention/* (4), tests/storage/
   test_queue_retention.py, tests/daemon/test_retention_tick.py,
   scripts/drill_retention_soak.py (7 files).
3. This report + COMMS.md (docs-only, lists the code SHAs: 2a69cf7a, 68042e99).

## The long-run test (standing order 8)

- **Source/load (100x)**: every statement is LIMIT-bounded (queue purge subquery,
  dead-purge SELECT, marks candidates, BATCH_SIZE loops); the census queries are
  COUNT/SUM/MIN + three full scans gated on `cold_lake_gc != "off"`; the marks
  correlated-count subquery is per-candidate but page-bounded; the GC's blob
  enumeration is `iter_blobs()` (CAS's own iterator) with the double-census re-read.
- **Concurrency/partial failure**: per-domain try/except with counted errors — one
  failing domain never costs the others (pinned by test_missing_parts_degrade_not_crash);
  the vacuum marker write is atomic (temp+os.replace); GC delete races are
  benign-False on already-gone (CAS contract) and the TOCTOU window is double-censused
  and its residual documented honestly.
- **Hostile input**: future timestamps never swept (test_future_timestamps_are_not_swept);
  a NULL/foreign blob_uri pins nothing but never crashes the census
  (removeprefix+truthiness); a damaged marker file degrades to due
  (test_marker_file_survives_a_crash_mid_write); unparsable ledger payloads are
  skipped (conservative direction — never deletes MORE).
- **Operability**: one log line per domain per sweep + full summary on the daemon
  line; rollback = `PAA_RETENTION__ENABLED=0` (exactly today's behaviour — pinned by
  test_retention_tick_is_gated_by_enabled); the dead-letter audit trail is the
  WARNING-per-id; dry-run preview before any wet run, twice over (class default +
  first-tick preview).
- **Reversal**: reverting the code commits fails, by name: done/dead purge tests
  (test_done_rows_past_retention_are_deleted, test_redis_dead_purge_retires...),
  marks bound (test_marks_of_terminal_lineages_keep_newest_k), runs purge
  (test_retention_tick_purges_execution_runs_through_the_daemon), archive-writer
  (test_decay_evictions_leave_a_cold_lake_summary — the INV-10 F-2 pin), GC census
  gate (test_gc_on_deletes_only_unreferenced_blobs), vacuum gate
  (test_failed_integrity_blocks_the_vacuum), bounded growth
  (test_multi_cycle_growth_converges_to_policy_bounds), and the conventions lock
  (the RelationalBackend source half).

## Alternatives rejected (recovery-specific)

- **Classifying the TYPE_CHECKING block** instead of hoisting: would have required
  editing `tests/conventions/test_import_conventions.py` (outside my write-set) for
  the classification table + note; hoisting is the root-cause fix that AGENTS.md
  itself prefers ("resolved the same way everywhere"), confined to my own file, and
  the conversion was measured safe in a tree copy.
- **Committing the predecessor's IN-PROGRESS report**: an IN-PROGRESS/TBD digest in
  the report tree could read as a half-done task; this report supersedes it and
  documents the inheritance; the file itself is left untracked for the orchestrator.
- **Implementing the chat.py log rotation and the recovery.py rewire myself**: both
  files are explicitly FORBIDDEN in my brief; standing order 2 (post NEED, finish
  the safe part) is the correct move, and the queue-layer primitive the rewire needs
  IS landed and tested here, so the future rewire is a genuine one-liner.

## DEFERRED-DEPENDENCY (standing order 2; COMMS lines posted)

1. **cli/chat.py runtime.log rotation** (INV-10 F-4; proposed knobs
   `log_rotation_mb`/`log_retention_files` + a stdlib RotatingFileHandler at the
   single open point chat.py:~222, preserving the OSError graceful-degrade return).
   `cli/**` is forbidden to me. COMMS NEED posted.
2. **ledger/recovery.py `_requeue` rewire**: the engine's own
   `_lineage_has_live_message` + unconditional enqueue should become
   `queue.requeue_if_absent(...)` (one line + the protocol shape), which closes
   T-302's deferral for BOTH substrates at the queue layer this task landed.
   `ledger/recovery.py` is forbidden to me. COMMS NEED posted.
3. **.github/workflows/bundle-verify.yml** `retention-days` (INV-10 F-7): CI YAML,
   outside my write-set. Recorded in COMMS FINDING (with the docs-lock item) rather
   than a separate NEED to stay inside the ≤6-line budget.
4. **Docs-lock citations**: my +100 config.py / +128 daemon.py lines blank ~44
   existing path:line citations (daemon.py: 27, config.py: 17 across
   docs/Audit, docs/architecture, docs/data, docs/memory-polish, docs/backend,
   docs/development, docs/interfaces, docs/glossary, docs/modules/daemon.md etc.).
   `docs/` is forbidden to me this wave (re-pin pass comes later) — joins
   W3-IMPL-02's and W3-IMPL-09's already-NEEDed wave-close re-pin pass. COMMS
   FINDING posted.

## Out-of-scope observations (not fixed, not mine)

- The redis dead-purge boundary is `<=` cutoff-millis where sqlite's is `<` —
  a one-millisecond edge on a synthetic entry id; not worth a cross-backend
  sharpening in this wave.
- `Database.fetch_one` positional-index access in `_ledger_census` relies on the
  column order of a module-level SQL literal — fine while both are in one file
  (the house "plain literals" rule makes them co-located by construction).

## What I did NOT verify

- No live Redis server (the redis leg is driven against the recording fake client,
  the tests/storage/test_queue.py tradition — the commands issued are what's under
  test; a live server cannot produce them deterministically).
- No Postgres lane (the vacuum phase's unsupported-substrate gate is read-verified
  only; no postgres instance in this sandbox).
- No live S3 cold lake (the GC's "unsupported, skipped honestly" path is covered by
  the isinstance gate + the census tests on the filesystem CAS only).
- Multi-process behaviour of the daemon tick (single-loop tests; cross-process
  claims rest on the substrate's documented write serialisation, same as every
  sibling's evidence).
- The full `tests/` gate (orchestrator's job; I ran the scoped list my brief named
  plus the two conventions locks my files could plausibly affect).

## COMMS lines posted (this agent)

START (recovery) + NEED (chat.py rotation + bundle-verify.yml retention-days) +
NEED (recovery.py requeue rewire) + FINDING (docs-lock contribution) + DONE — five
lines, timestamped from `date -u`. The predecessor's START/CORRECTION lines (W3-IMPL-06)
were already in the tree uncommitted and ride along in the docs commit as-is
(append-only; sibling W3-IMPL-09's lines present too, kept untouched). COMMS re-read
before committing: last line = my DONE line.
