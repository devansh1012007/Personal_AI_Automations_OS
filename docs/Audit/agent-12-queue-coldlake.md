# Agent 12 — Queue, Cold Lake, CAS Blobs & S3

## Scope assigned

- `src/paa/storage/queue/` (base, sqlite_backend, redis_backend, backpressure, package init)
- `src/paa/storage/coldlake/` (base, cas, errors, signals, artifacts, minio_backend, package init)
- `tests/storage/` (queue + coldlake tests)
- `deploy/` (S3/minio configs)

Cross-reference assigned by the orchestrator: verify wave-2 agent-09's claim that "queue claim/nack exclusivity is SQLite-only — the queue runs on the sqlite substrate even under PG".

## Files actually reviewed (exact list, with LOC)

Primary scope — read in full, line by line (5,205 LOC):

| File | LOC |
|---|---|
| src/paa/storage/queue/__init__.py | 94 |
| src/paa/storage/queue/base.py | 304 |
| src/paa/storage/queue/sqlite_backend.py | 518 |
| src/paa/storage/queue/redis_backend.py | 601 |
| src/paa/storage/queue/backpressure.py | 157 |
| src/paa/storage/coldlake/__init__.py | 99 |
| src/paa/storage/coldlake/base.py | 213 |
| src/paa/storage/coldlake/cas.py | 747 |
| src/paa/storage/coldlake/errors.py | 397 |
| src/paa/storage/coldlake/signals.py | 471 |
| src/paa/storage/coldlake/artifacts.py | 349 |
| src/paa/storage/coldlake/minio_backend.py | 1,255 |

Supporting files — read substantially (the sections bearing on queue/cold-lake correctness), not line-by-line in full:

- src/paa/storage/relational/database.py (681 LOC) — `transaction()` (asyncio lock + `BEGIN IMMEDIATE`, :370-417), `dumps`/`loads` (:657-680), `to_iso`/`from_iso`/`utc_now` (:48-73)
- src/paa/storage/relational/postgres.py (981 LOC) — `transaction()` (:522-555, no lock, no FOR UPDATE), `execute`/`execute_many` (:591-601), `_qmark_to_pyformat` usage
- src/paa/storage/relational/dialect.py — `arrival_seq()` (:392-393, :463-464), `lock_correlation` (:395-404, :466+)
- src/paa/storage/relational/schema_sqlite.sql (:545-597, queue_messages/queue_locks) and schema_postgres.sql (:490-530)
- src/paa/config.py — StorageSettings (:75-149), QueueSettings (:649-671)
- src/paa/runtime.py (:604-690) — `build()` wiring of `get_database` → `_try_queue`
- src/paa/daemon.py (:90-205) — the five supervisor loops, `_claim_and_run`
- src/paa/api/app.py (:106-140, :200-227, :354-392) — `_admit`, `/signals`, `_signal_repo`
- src/paa/agents/orchestrator.py (:303-452) — `submit`, `_apply_backpressure`
- src/paa/ledger/recovery.py (:1-20, :84-87, :1043-1082, :1401-1414) — boot sweep, `_requeue`
- src/paa/context/allocator.py (:240-370) — `allocate_attention`
- src/paa/memory/decay.py (:230-320) — eviction/archive ordering
- docker-compose.yml (:100-150, :320-345), .env.example, deploy/docker/README.md, deploy/docker/daemon.json, deploy/{toolbox,worker,postgres}/ listings
- docs/adr/0019-docker-server-deployment.md, 0026-s3-cold-lake-substrate.md, 0032-blob-error-vocabulary.md, 0033-s3-live-server-suite.md, docs/data/data-lifecycle.md (§4-§8)

## Execution paths traced

1. **Enqueue → claim → ack/nack (SQLite)**: `enqueue` (src/paa/storage/queue/sqlite_backend.py:193-251) → `claim` selects `status='ready'` and marks claimed inside `Database.transaction()` (asyncio lock + `BEGIN IMMEDIATE`, database.py:456-464) → `ack` retires from `'ready'`/`'claimed'` (:334-352) → `nack` bumps attempts and dead-letters at ceiling in one transaction (:354-413).
2. **Crash-recovery path**: `reclaim_expired` (:341-381) moves lapsed claims to ready (attempts+1) or dead-letters them — then searched the whole tree for production callers: **none** (only tests). Daemon loops (daemon.py:109-112), orchestrator boot sweep (recovery.py:1043-1082) and `_requeue` (:1401+) never invoke it.
3. **Daemon dispatch loop**: claim ORCHESTRATOR_CORE → `runtime.run(cid)` → ack, or `except Exception` → nack (daemon.py:177-210). Cancellation (`stop()` at daemon.py:119-128) skips both — stranded claim.
4. **Allocator path**: claim WORKERS_ALLOC → ledger append → notify enqueue → ack; notify-failure path deliberately leaves the message unacked and relies on "one reclaim cycle" (allocator.py:351-363) — a cycle nothing runs.
5. **Backpressure gates**: `BackpressureController.assess/should_accept` (backpressure.py:97-129); API `_admit` reads `depth(ORCHESTRATOR_CORE)` and sheds non-essential ingestion (api/app.py:366-384); orchestrator `_apply_backpressure` degrades modality one rung (orchestrator.py:593). `depth()` counts `ready + claimed` (src/paa/storage/queue/sqlite_backend.py:481-487), so stranded claims permanently inflate the signal.
6. **Boot recovery vs queue**: ledger boot sweep re-enqueues open lineages (src/paa/ledger/recovery.py:1509-1522) but never purges/nacks old claimed rows → zombie rows accumulate alongside fresh messages.
7. **Redis claim**: `_promote_delayed` (redis_backend.py:246-265) → `_autoclaim` (XAUTOCLAIM, server-side idle, :306-320) → `_read_new` (XREADGROUP). Redis self-heals stale PEL entries at claim time — unlike SQLite.
8. **Redis delayed delivery**: `_park_delayed` = hset→zadd (:237-244); promotion = zrem→hget→hdel→xadd (:246-265); both non-atomic crash windows traced.
9. **Redis nack**: xrange → xack → xdel → xadd successor (:371-425) — non-atomic read-modify-write.
10. **CAS write path**: `put` (hash → dedup `_locate` → `_commit` staging + `os.replace`, cas.py:229-257, 365-382); `put_stream` (spool to `staging/`, hash, dedup, `os.replace`, :259-363). No fsync anywhere.
11. **CAS read path**: `get` verifies before returning (:386-403); `get_stream` verifies after the final chunk (:405-453); `stat` reads frame header or falls back to a full streamed count (:483-538).
12. **S3 write path**: `put` → `_locate` (two HEADs) → `put_object` with `raw-size`/`sha256` metadata (:849-874, 961-978); `put_stream` → SpooledTemporaryFile → `upload_fileobj` (:876-959, 980-1005).
13. **S3 absence discrimination**: `_head` returns None on ambiguous 404 → `_require`/`exists`/`stat`/`delete` probe the bucket via `_namespace_is_absent` (head_bucket) before reporting NotFound (:635-734, 750-762, 1133-1212).
14. **Signal intake**: `record()` → CAS put *before* row insert; UniqueViolation race returns the incumbent (signals.py:157-245); offload stub `{"_cas_uri", "_raw_bytes"}` (:155-166).
15. **Artifact intake**: `copy_file_into` (blob first) → row insert; virtual_uri conflict and UniqueViolation handling (artifacts.py:98-192).
16. **Decay eviction**: `_archive_batch` best-effort (decay.py:270-292) then unconditional `DELETE FROM hot_serving_active_facts` (:260-263).
17. **S3 settings construction**: `_blob_store_from_settings` (src/paa/storage/coldlake/minio_backend.py:1319-1352) → `boto3.client` with no region (minio_backend.py:646-655) — traced against compose env (:128-142) and every test construction site (all pass `region_name`).

## Findings

### [F-12-01] Visibility-timeout reaping is dead code in production; stale claims strand forever on the SQLite backend and permanently inflate the backpressure depth
- Severity: High
- Confidence: confirmed
- Category: correctness / consistency
- Component: storage.queue (sqlite_backend + wiring)
- Root cause: `MessageQueue.reclaim_expired` — the only mechanism that returns a lapsed claim to the ready pool on the SQLite backend — has **zero production callers**. The five daemon loops (daemon.py:109-112), the orchestrator boot sweep (recovery.py:1043-1082) and `_requeue` (:1401-1414) never call it. `claim()` reads only `status = 'ready'` (src/paa/storage/queue/sqlite_backend.py:71), so a message stuck in `'claimed'` is invisible to every consumer forever.
- Trigger: (a) daemon `stop()` cancels the dispatch loop mid-run (CancelledError bypasses the `except Exception` nack at daemon.py:170-172); (b) a worker process crash between claim and ack/nack; (c) the allocator's notify-failure path, which *deliberately* leaves the message unacked and documents the cost as "one reclaim cycle" (allocator.py:351-363) — a cycle that does not exist.
- Expected: docs/data/data-lifecycle.md §6 states "`visibility_timeout_seconds` (300) governs redelivery of claimed-but-unacked messages"; src/paa/storage/queue/base.py:243-249 describes reclaim as "the crash-recovery path".
- Location: src/paa/storage/queue/sqlite_backend.py:341-381 (implementation); src/paa/daemon.py:177-210 and src/paa/context/allocator.py:351-363 (consumers that never reap); src/paa/api/app.py:366-384 (depth consumer)
- Root cause: `MessageQueue.reclaim_expired` — the only mechanism that returns a lapsed claim to the ready pool on the SQLite backend — has **zero production callers**. The five daemon loops (daemon.py:109-112), the orchestrator boot sweep (recovery.py:1043-1082) and `_requeue` (:1401-1414) never call it. `claim()` reads only `status = 'ready'` (src/paa/storage/queue/sqlite_backend.py:71), so a message stuck in `'claimed'` is invisible to every consumer forever.
- Trigger: (a) daemon `stop()` cancels the dispatch loop mid-run (CancelledError bypasses the `except Exception` nack at daemon.py:170-172); (b) a worker process crash between claim and ack/nack; (c) the allocator's notify-failure path, which *deliberately* leaves the message unacked and documents the cost as "one reclaim cycle" (allocator.py:351-363) — a cycle that does not exist.
- Expected: docs/data/data-lifecycle.md §6 states "`visibility_timeout_seconds` (300) governs redelivery of claimed-but-unacked messages"; src/paa/storage/queue/base.py:243-249 describes reclaim as "the crash-recovery path".
- Actual: on the default SQLite backend nothing ever redelivers a lapsed claim. The row stays `'claimed'` forever: never re-executed, never dead-lettered, and counted forever by `depth()` (src/paa/storage/queue/sqlite_backend.py:385-391), which feeds both backpressure gates — API shedding (src/paa/api/app.py:514-517) and orchestrator modality degradation (orchestrator.py:429-431). 50 stranded ORCHESTRATOR_CORE messages (`shed_load_depth` default) put the runtime into **permanent SHEDDING**: every task submission and signal ingestion answers 429 forever. The boot sweep's re-enqueue creates fresh messages alongside the zombies; it does not clean them (src/paa/ledger/recovery.py:1509-1522).
- Impact: stranded work on every unclean shutdown; monotonically growing depth that eventually wedges admission; the allocator's accepted at-most-once-notify trade-off actually becomes *never*-notify on SQLite. The Redis backend self-heals (claim-time `XAUTOCLAIM`, redis_backend.py:293,306-320), so the defect is specific to the default backend.
- Recommended fix: call `reclaim_expired()` on a cadence (e.g. top of the daemon dispatch loop, or a dedicated supervisor loop), and/or make SQLite `claim()` consider lapsed claims (`status='ready' OR (status='claimed' AND visible_after <= now)` with the attempts bump). When wiring it, revisit `visibility_timeout_seconds=300` vs real orchestrator run duration — reaping long runs naively will redeliver in-flight tasks to a second consumer (duplicate concurrent execution is only suppressed by ledger idempotency on the *next* write).
- Missing test: a wiring-level test that a production loop reaps (currently only tests/storage/test_queue.py:264-314 and :610-629 call `reclaim_expired` directly); a test asserting a claimed message with a lapsed `visible_after` becomes claimable again **through the production claim path**.

### [F-12-02] The settings-driven S3 store cannot be constructed: no region is configurable or supplied, so the Docker cold-lake topology fails on first use with an unclassified error
- Severity: High
- Confidence: likely
- Category: correctness / ops
- Component: storage.coldlake (minio_backend factory)
- Location: src/paa/storage/coldlake/minio_backend.py:646-655 (`boto3.client(...)` — no `region_name`), src/paa/storage/coldlake/minio_backend.py:1319-1352 (`_blob_store_from_settings` passes none), src/paa/config.py:128-139 (no region setting exists), docker-compose.yml:128-142 (endpoint/bucket/credentials set, no `AWS_DEFAULT_REGION` anywhere in the repo — `rg AWS_DEFAULT_REGION` returns nothing)
- Root cause: `S3BlobStore.__init__` accepts `region` but the only production factory, `_blob_store_from_settings`, has no setting to pass. botocore raises `NoRegionError` when building an S3 client without a region, even with `endpoint_url` supplied. Every other construction site in the repository passes a region explicitly (tests/storage/conftest.py:348, tests/storage/test_s3_live.py:256,379,425 — `region_name="us-east-1"`), which is evidence the authors knew one is required.
- Trigger: `backend_coldlake=s3` (the advertised Docker topology, compose line 131) with the environment compose actually ships.
- Expected: the cold lake comes up with the stack, or fails loudly with an actionable configuration error.
- Actual: `boto3.client` raises `NoRegionError` inside `__init__`'s `except Exception` → `raise_blob_error(..., translate=self._translate_failure)` (minio_backend.py:646-660). `NoRegionError` carries no response and its class names match no table, so it falls to the fallback: `BlobFailure("the substrate failed", driver_error="NoRegionError")` (minio_backend.py:518-523 → src/paa/storage/coldlake/errors.py:329-333). Callers then soften it further: `_signal_repo` catches everything and answers 503 "cold lake not configured" (api/app.py:398-404), logging only the generic message — the cause is invisible.
- Impact: the deployment advertised by ADR-0019/ADR-0026 and compose cannot use its object store; every oversized-signal offload, artifact archive and decay archival fails with a misleading diagnostic.
- Recommended fix: add a `s3_region` setting (default `us-east-1`, which SeaweedFS/RustFS accept) and pass it in `_blob_store_from_settings`; classify a client-construction failure with a driver class like `NoRegionError` as `NotSupported` (it is a configuration condition, not a substrate failure), as `driver_missing`/`endpoint_missing` already are.
- Missing test: a factory test that constructs from settings against a live server (test_minio_backend.py:905-924 only covers the missing-endpoint and missing-driver cases); an error-clause test pinning what a client-construction failure must raise.

### [F-12-03] `SqliteMessageQueue` over `PostgresDatabase` silently loses its claim-exclusivity and nack-atomicity guarantees (cross-reference: F-09-02's substrate claim is wrong for the shipped topology, but a real adjacent defect exists)
- Severity: Medium
- Confidence: confirmed (code); the READ COMMITTED race is likely (not executed against a live PG here)
- Category: consistency
- Component: storage.queue + storage.relational
- Location: src/paa/storage/queue/sqlite_backend.py:207-256 (claim: select then `_MARK_CLAIMED_SQL`, whose WHERE at :76-80 is `id = ?` only — no `status='ready'` predicate, no `SELECT ... FOR UPDATE`), :278-337 (nack read-modify-write); src/paa/storage/relational/postgres.py:522-555 (`transaction()` — no lock, plain `conn.transaction()`, psycopg default READ COMMITTED); `src/paa/storage/queue/__init__.py:59-76` (`get_queue` accepts any `RelationalBackend`); src/paa/runtime.py:627,658 (build passes the configured database)
- Root cause: the claim docstring (src/paa/storage/queue/sqlite_backend.py:215-222) grounds atomicity in "`Database.transaction` holds an in-process asyncio lock *and* opens `BEGIN IMMEDIATE`" — properties of the SQLite `Database` only. `PostgresDatabase.transaction()` does neither. Under READ COMMITTED, two concurrent claimers can both SELECT the same ready rows; the second claimer's UPDATE re-checks only `id = ?` and overwrites the first's claim — both consumers receive the same message. Two concurrent nacks can both read the pre-increment `attempts` — a lost update that grants extra retries past the ceiling, defeating the guarantee the nack docstring claims (:285-291).
- Trigger: `backend_relational=postgres` with the **default** `backend_queue=sqlite`. Nothing validates or warns against this pairing; the postgres schema deliberately carries `queue_messages`/`queue_locks` with an identity `arrival_seq` (schema_postgres.sql:510-546) and the dialect supplies `arrival_seq`, so it reads as supported.
- Expected: the interface contract — "two consumers racing on the same stream must never receive the same message" (src/paa/storage/queue/base.py:207-213).
- Actual: guaranteed only when the carrier is the SQLite `Database`.
- Impact: duplicate delivery and attempts-corruption in a reachable, schema-supported configuration.
- **Cross-reference verdict (F-09-02)**: agent-09's premise that "the queue runs on the sqlite substrate even under PG" is **not true of the shipped topology** — docker-compose.yml:129 sets `PAA_STORAGE__BACKEND_QUEUE: redis`, and ADR-0019's table (docs/adr/0019:30-36) maps the server topology to `RedisMessageQueue`. The finding should be reframed: the genuine defect is that the default queue selector silently pairs `SqliteMessageQueue` with whatever `RelationalBackend` it is handed, where its core guarantees do not hold. The finding ID remains agent-09's per the orchestrator's rule; this report supplies the corrected evidence.
- Recommended fix: either refuse/warn in `get_queue` when `db` is not a SQLite `Database`, or make the claim UPDATE conditional (`SET ... WHERE id = ? AND status = 'ready'`) and use `FOR UPDATE SKIP LOCKED` on the server substrate.
- Missing test: any queue contract test over `PostgresDatabase` (tests/storage/test_queue.py is SQLite-only; test_postgres_contract.py does not cover the queue; no test constructs `SqliteMessageQueue(PostgresDatabase)`).

### [F-12-04] Decay deletes evicted facts even when their cold-lake archival failed, contradicting the documented archive-then-delete lifecycle
- Severity: Medium
- Confidence: confirmed
- Category: consistency / durability
- Component: memory.decay + cold lake write ordering
- Location: src/paa/memory/decay.py:274-277 (`report.archived += await self._archive_batch(doomed)` then unconditional `DELETE FROM hot_serving_active_facts WHERE id = ?`), :270-292 (`_archive_batch` swallows all exceptions, logs, returns count); docs/data/data-lifecycle.md §4 ("below `prune_floor` are archived to cold lake then deleted")
- Root cause: archival is best-effort by explicit in-code decision ("An archive failure must not block eviction", decay.py:275-277), but the deletion is not conditioned on archival success.
- Trigger: a cold-lake outage (S3 unreachable, disk full) during a decay sweep.
- Expected: per the lifecycle doc, eviction preserves evicted facts in the immutable cold lake; per cas.py:9-23 the cold lake is "the immutable history".
- Actual: the facts are deleted with no cold-lake copy — silent permanent data loss of exactly the records the cold lake exists to keep (only an error log marks it).
- Impact: an S3/filesystem outage window converts evicted facts into unrecoverable losses. This is a *documented-in-code* trade-off, but it contradicts the repository-level lifecycle documentation and the cold-lake invariant; the docs/code divergence is the defect.
- Recommended fix: skip deletion for facts whose archival failed (retry next sweep — external_id `evict:<fact_id>` idempotency already makes that safe, signals.py:157-177), or record the un-archived eviction in the ledger.
- Missing test: a decay test with a failing archive store asserting the fact survives deletion.

### [F-12-05] `SqliteDistributedLock.acquire`/`current_holder` would crash with `TypeError` on a non-SQLite carrier (datetime vs str comparison)
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: storage.queue (lock)
- Location: src/paa/storage/queue/sqlite_backend.py:725 (`from_iso(row["expires_at"]) > now`) and :773 (`from_iso(row["expires_at"]) <= utc_now()`)
- Root cause: on PostgreSQL, `expires_at` (TIMESTAMPTZ) comes back as a `datetime`; comparing it to an ISO string raises `TypeError` outside any translation boundary. `refresh` is safe (its comparison is SQL-side, :489-493).
- Trigger: `get_lock(settings, db)` with `backend_relational=postgres`, `backend_queue=sqlite` — latent today: `get_lock` has no production callers (only the export and tests).
- Expected: the lock works on both relational carriers, as the queue and repositories do (from_iso exists precisely for this, database.py:60-74).
- Actual: raw `TypeError` (not even a `StorageError`).
- Impact: none until the lock is wired; then a crash, not an error.
- Recommended fix: run the stored value through `from_iso` before comparing.
- Missing test: lock tests parameterised over the postgres carrier (none exist).

### [F-12-06] Redis delayed-delivery side table is not crash-safe; Redis nack is a non-atomic read-modify-write
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: storage.queue (redis_backend)
- Location: src/paa/storage/queue/redis_backend.py:237-244 (`_park_delayed`: hset **then** zadd — crash between leaves an orphaned body that is never promoted and never swept), :246-265 (`_promote_delayed`: zrem → hget → hdel → xadd — crash between zrem and xadd loses the message; between hdel and xadd loses it silently), :371-425 (`nack`: xrange → xack/xdel → xadd is not atomic; two concurrent nacks on one id publish duplicate successors and both write the same bumped `attempts`, undercounting a poison message's real deliveries)
- Root cause: multi-step Redis operations without transactions/Lua.
- Trigger: process crash mid-promotion or mid-nack; concurrent consumers nacking the same redelivered id.
- Expected: src/paa/storage/queue/base.py:6-10 — "a message leaves the queue only when its consumer commits an ack, so a crash mid-flight redelivers rather than loses".
- Actual: bounded loss/duplication windows. Mitigated by the backend's own contract: Redis is "a transport over a ledger that remains authoritative" (src/paa/storage/queue/base.py:8-10) and losing the whole instance "costs redelivery, not history" (redis_backend.py:7-9) — but these windows lose a message *without* losing the instance, and ledger recovery only re-derives lineage work, not e.g. allocator notifications (documented at-most-once, allocator.py:351-363).
- Impact: rare message loss/duplication in the multi-process topology; poisoned messages can get extra retries under a race.
- Recommended fix: make `_park_delayed` a MULTI/EXEC or Lua pair ordered zadd-then-hset; make promotion recover (xadd before hdel, re-derive from the body); do nack's read-increment-write in one Lua script.
- Missing test: no Redis test covers `_promote_delayed`, delayed delivery, `reclaim_expired`, or `purge` (tests/storage/test_queue.py:724-798 covers only round-trip, concurrency, dead-letter, lock release).

### [F-12-07] CAS writes never fsync — a power loss can persist a rename without content, leaving a corrupt blob at a valid address
- Severity: Low
- Confidence: confirmed
- Category: durability
- Component: storage.coldlake (cas)
- Location: src/paa/storage/coldlake/cas.py:365-382 (`_commit`: `write_bytes` → `os.replace`, no fsync of file or directory), :278-363 (`put_stream`: same shape; the docstring at :271-273 promises "never a corrupt blob at a valid address")
- Root cause: durability stops at the page cache; only process crashes are covered, not OS/power crashes.
- Trigger: power loss/OS crash between write and flush on a filesystem that reorders metadata over data (or `data=writeback` mounts).
- Expected: the docstring's guarantee.
- Actual: a zero-length/partial file can survive at `<hash>.zst`; verify-on-read then correctly raises `Corrupt` (cas.py:394-403) — so the invariant is enforced by detection, not construction.
- Impact: a corrupt-but-addressed blob surfaces as a read failure of an archive entry, not silent wrong data. Small, but the stated design promise is stronger than the code.
- Recommended fix: fsync the staging file before `os.replace` (and the containing directory after) in both write paths.
- Missing test: hard to unit-test; a test pinning the fsync calls (e.g. monkeypatched os.fsync) would at least lock the mechanism in.

### [F-12-08] S3 multipart uploads have no orphan-part cleanup path (no lifecycle rule anywhere)
- Severity: Low
- Confidence: likely
- Category: ops / performance
- Component: storage.coldlake (minio_backend) + deploy
- Location: src/paa/storage/coldlake/minio_backend.py:1074-1090 (`_upload_fileobj` — boto3's managed uploader aborts handled exceptions, but a crashed process leaves orphaned parts); no `AbortIncompleteMultipartUpload` lifecycle configuration exists anywhere in the repo (rg over deploy/, docker-compose.yml, scripts/: nothing; the seaweedfs service, docker-compose.yml:322-345, defines no lifecycle)
- Root cause: multipart failure/orphan handling is delegated to the driver and never closed out at the deployment level.
- Trigger: daemon crash mid-`put_stream` of a large blob.
- Expected: ADR-0026 explicitly names "a large multipart object" as a failure mode the substrate must handle.
- Actual: orphaned parts accumulate invisibly (they never appear in HEAD/`_locate`, `stat`, or `total_bytes` equivalents) until manual operator action.
- Impact: storage leak only; no corruption (the incomplete upload never becomes an object).
- Recommended fix: ship a bucket lifecycle rule (AbortIncompleteMultipartUpload, 7 days) in the compose/bootstrap path, or call `list_multipart_uploads`/`abort_multipart_upload` in a maintenance sweep.
- Missing test: a live-suite test that a failed/crashed multipart upload leaves no billable parts (or that the shipped lifecycle rule is present).

### [F-12-09] `ack`/`nack` are not owner-scoped: any holder of a message id can act on a claim another consumer owns
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: storage.queue (both backends)
- Location: src/paa/storage/queue/sqlite_backend.py:258-276 (`ack` — no `claimed_by` predicate), :278-337 (`nack` — the transaction checks only `status not in ('done','dead')`; a stale consumer's nack resets a message another consumer now holds back to `'ready'`, bumping attempts), redis_backend.py:354-425 (same: no PEL-ownership check)
- Root cause: the interface (src/paa/storage/queue/base.py:216-232) never passes the consumer to ack/nack, so ownership cannot be checked.
- Trigger: consumer A stalls past the visibility window; the claim is reclaimed/re-delivered to B; A wakes and nacks.
- Expected: at-least-once tolerance absorbs this (the duplicate execution is suppressed by ledger idempotency, src/paa/storage/queue/sqlite_backend.py:259-267), and `ack`'s acceptance of `'ready'` is deliberate (a late ack must retire done work).
- Actual: correct under the stated semantics, but the attempts counter is perturbed and a live claim can be visually reset; nothing records which consumer acted.
- Impact: noise in attempts/last_error and extra redeliveries; no lost work.
- Recommended fix: optional `consumer` parameter on ack/nack that, when supplied, constrains the update (`AND claimed_by = ?`).
- Missing test: a test that a non-owner nack cannot reset a live claim (today's tests only cover owner-scoping for *locks*, test_queue.py:396-406).

### [F-12-10] Backend parity nits: `reclaim_expired` return semantics and attempts accounting differ; `purge` counts differ
- Severity: Nit
- Confidence: confirmed
- Category: consistency
- Component: storage.queue
- Location: src/paa/storage/queue/redis_backend.py:429-468 (returns the count of *all* idle pending entries inspected, including ones left in place; SQLite returns messages actually moved, src/paa/storage/queue/sqlite_backend.py:429-477) — and Redis attempts live in the envelope (bumped only by nack) while the PEL's `times_delivered` governs dead-lettering (:454), so `QueueMessage.attempts` means different things per backend; :491-501 (`purge` returns live+delayed only, while SQLite's purge also deletes dead letters and returns that larger count, src/paa/storage/queue/sqlite_backend.py:493-498)
- Root cause: independent implementations of one interface without a parity test for these edges.
- Trigger: monitoring/automation that compares `reclaim_expired()`/`purge()` results across deployments.
- Expected: identical semantics for one interface (src/paa/storage/queue/base.py:243-257).
- Actual: documented nowhere; numbers are not comparable.
- Impact: observability/automation confusion only.
- Recommended fix: align semantics or document the divergence in base.py; add a parity test.
- Missing test: a contract test asserting equal return semantics for reclaim/purge on both backends.

### [F-12-11] No size budgets anywhere in the blob layer
- Severity: Improvement
- Confidence: confirmed
- Category: robustness
- Component: storage.coldlake
- Location: src/paa/storage/coldlake/cas.py:229-257 (`put` holds the whole payload; no cap), src/paa/storage/coldlake/cas.py:259-363 (`put_stream` unbounded), minio_backend.py:943-970 (`put` likewise; boto3 single-put implicitly caps at 5 GiB), config.py:81-208 (no blob-size setting; `max_capture_bytes` at config.py:626 belongs to the sandbox)
- Root cause: ADR-0031 budgets container start/work, not blob sizes; the BlobStore contract (base.py) declares no limit and no error for one.
- Trigger: a caller archiving a pathologically large file (the API's signal path reads the whole body first, so HTTP-layer limits apply upstream, but MCP/chat callers go direct).
- Expected: the skill's checklist item "size limits (ADR-0031 budgets), empty-content blobs". Empty blobs round-trip correctly and are tested (test_s3_live.py:584; oversized-path coverage in test_coldlake.py:402-459); limit+1 bytes has no defined behaviour.
- Actual: unbounded writes; an over-budget blob fails only at the substrate's own limits (ENOSPC → BlobFailure; S3 5 GiB → classified error).
- Impact: memory/disk exhaustion risk bounded only by callers.
- Recommended fix: a `max_blob_bytes` setting checked in both `put`s, raising `MalformedRequest`.
- Missing test: a limit+1 rejection test.

### [F-12-12] Orphan and staging cleanup is unwired: `clear_staging`, blob `delete` and any GC have no production callers (retention "None" is documented, so this is a gap, not a defect)
- Severity: Improvement
- Confidence: confirmed
- Category: ops
- Component: storage.coldlake
- Location: src/paa/storage/coldlake/cas.py:615-626 (`clear_staging` — no caller in src/), :576-593 (`delete` — no caller in src/), signals.py:155-166 (a crash between CAS put and row insert orphans the blob by design); docs/data/data-lifecycle.md §8 ("CAS blobs … Deletion: None (immutable)")
- Root cause: the documented retention policy is "none", so no sweep was built; but the same doc's creation paths can orphan blobs (record/archive crash windows), and crashed `put_stream`s leave `staging/*.part` files that only `clear_staging` can remove.
- Trigger: normal operation over months (each crash window leaks one staging file or blob).
- Expected: skill checklist "when do orphan blobs appear; who removes them".
- Actual: orphans/staging residue accumulate forever; there is also **no TOCTOU risk** — cleanup cannot delete referenced blobs because there is no automated cleanup at all (deletion is operator/`purge()`-only, cas.py:744-746).
- Impact: slow disk growth; acceptable per the documented lifecycle, but the staging sweep is cheap and currently unreachable.
- Recommended fix: wire `clear_staging()` into boot/maintenance; consider a reference-driven orphan report (not auto-delete) built from `blob_uri` columns.
- Missing test: n/a (improvement).

### [F-12-13] Redis backend test coverage is server-optional and thin; several Redis-only paths are untested anywhere
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: storage.queue (redis_backend)
- Location: tests/storage/test_queue.py:724-798 (four tests, each `pytest.skip` without a live server on 127.0.0.1:6379)
- Root cause: Redis tests require a local server; no fakes/stub exists for the Redis path (unlike `StubS3Client` for S3, test_minio_backend.py) and the deployment test (tests/deployment/test_live_server_pass.py:74) only reports the backend class, it does not drive the queue.
- Trigger: any CI/laptop without Redis — the entire Redis claim/nack/reclaim surface runs untested.
- Expected: parity between backends implies parity of tests.
- Actual: untested: `_promote_delayed`, delayed delivery, `reclaim_expired` (dead-lettering of exhausted PEL entries), `purge`, `depth` with delayed entries, nack retry-delay parking, the nack race of F-12-06.
- Impact: the backend the Docker topology actually runs is the least-tested one.
- Recommended fix: a fakeredis-backed unit suite for the structural paths (promotion ownership, park/promote ordering, reclaim) + live coverage in the ADR-0033-style server pass.
- Missing test: the seven named above.

## Tests inspected

- tests/storage/test_queue.py (805 LOC): SQLite round-trip; the load-bearing concurrency test `test_concurrent_claims_deliver_each_message_exactly_once` (:134-160); concurrent claim/ack drain (:162-183); ack effectively-once (:185-190); nack retry → dead-letter, retry delay, no-op on dead, error recorded (:198-262); reclaim (expired → redelivered, in-window ignored, repeated timeouts dead-letter, :264-314); priority/FIFO ordering (:317-350); delayed delivery (:352-376); the full lock suite incl. concurrency, non-holder refusal, expiry, refresh, hold (:378-470); backpressure thresholds, ladder, control-plane never shed, plan (:472-570); durability across restart for messages, in-flight claims (reclaimable — via the direct call, :610-629) and dead letters (:574-663); factory selection (:665-721); Redis live-optional tests (:724-798). **SQLite-Database-only**: nothing exercises the queue over `PostgresDatabase`.
- tests/storage/test_coldlake.py (53 tests): CAS round-trip, raw-not-compressed hashing, dedup, fan-out, corruption (verify at end of stream), missing blob, path-shaped digest refusal, chunked put/get, size-hint checking, staging cleanliness, stat both sizes, iter/total, delete, URI parsing; signals (idempotency incl. cross-channel distinctness, non-JSON rejection, verbatim strings, CAS offload, content_hash == CAS address, exclusive claim, oldest-first, status transitions, release, iter_by_channel, count_by_status); artifacts (round-trip, virtual_uri idempotency, conflict refusal, one blob many archival acts, verify/tamper/missing, restore).
- tests/storage/test_blobstore_contract.py: contract shape/type/keyword conformance for both stores; `TestTheErrorClause` — the seven-member vocabulary raised identically from both implementations (the ADR-0032 heart); cross-backend artifact archive parity (:482-516).
- tests/storage/test_minio_backend.py (42 tests, `StubS3Client`): the S3 dialect table (bucket/object missing, refusals, retryables, class names, statuses), the probe/bucket-namespace resolution incl. recursion-bounded probing, non-numeric content length, `NotSupported` for missing driver/endpoint, `_blob_store_from_settings` endpoint-missing case (:905-924).
- tests/storage/test_s3_live.py (22 tests, two live servers per ADR-0033): lifecycle, dedup/convergence, empty/uncompressed/large-spool payloads, digest rejection, missing bucket vs missing object namespaces, wrong credentials → AccessDenied, unreachable endpoint → Unreachable, out-of-band corruption → Corrupt, both write paths agreeing on a missing bucket (:870), the wrapping upload route (:948), server distinguishability (:1029).
- tests/storage/test_blob_errors.py (3 tests): vocabulary plumbing.
- tests/deployment/test_live_server_pass.py (partial): reports configured backends; does not exercise the Redis queue.

## Conclusions

1. **Cross-reference (F-09-02) — the truth with evidence.** The queue is *not* on the sqlite substrate under PG in the shipped topology: docker-compose.yml:129 sets `PAA_STORAGE__BACKEND_QUEUE: redis`, and ADR-0019 (docs/adr/0019:30-36) maps server → `RedisMessageQueue`. `get_queue` does, however, accept any `RelationalBackend` and `Runtime.build` hands it the configured database (runtime.py:627,658), so `backend_relational=postgres` with the *default* `backend_queue=sqlite` silently runs `SqliteMessageQueue` over PostgreSQL — where its claim exclusivity (F-12-03) and lock arithmetic (F-12-05) do not hold. Agent-09's mechanism was misidentified; the adjacent defect is real and is recorded here as F-12-03/F-12-05 (finding ID stays with agent-09).
2. **Delivery semantics.** At-least-once is honestly documented (src/paa/storage/queue/base.py:12-16) and the ledger-idempotency escape hatch is real (src/paa/storage/queue/sqlite_backend.py:259-267). The reality on the default backend is currently weaker than at-least-once in one direction: **lapsed claims are never redelivered at all** (F-12-01), so the effective semantics for a crashed worker are at-most-once-until-boot-sweep. The Redis backend is genuinely at-least-once via claim-time `XAUTOCLAIM`.
3. **CAS integrity is strong.** Full SHA-256 over raw bytes (never truncated), verify-on-read in both `get` and `get_stream` (with the honest late-verification contract), staging+`os.replace` atomic writes, dedup by address, path-traversal-guarded digests, and identical guarantees on the S3 sibling. The gaps are durability margin (fsync, F-12-07), size budgets (F-12-11) and lifecycle (F-12-12).
4. **Immutability holds.** No code path mutates stored blob content in either backend; the only deletion paths are explicit `delete` (unwired) and `purge` (tests/operator). Decay's delete is of *facts*, not blobs — but it deletes facts whose archival failed (F-12-04), the one ordering defect found.
5. **Write ordering is right where it matters.** Signals and artifacts both make the blob durable *before* the referencing row; the orchestrator appends ledger events *before* enqueueing; recovery re-queues from the ledger, never the queue (recovery.py:9-15). A crash in any gap leaves an orphan blob or a re-derivable lineage — never a dangling reference.
6. **Error vocabulary (ADR-0032) is genuinely earned**: structural classification, idempotent translation, bounded probe recursion, and live-server tests pinning the real codes against two implementations. The two residual classification gaps are the client-construction path (F-12-02) and one latent type error (F-12-05).

## Unresolved concerns

- **F-12-02 needs one live command to become confirmed**: constructing the store from settings against SeaweedFS without `AWS_DEFAULT_REGION` (botocore `NoRegionError` behaviour is well-established but was not executable in this sandbox — boto3 not installed, and installation is out of scope). A one-line addition of `AWS_DEFAULT_REGION: us-east-1` to compose would also mask it silently — worth deciding deliberately.
- **Reaper wiring is a product decision, not just a bug fix** (F-12-01): naively wiring `reclaim_expired` with `visibility_timeout_seconds=300` will redeliver long-running (but alive) orchestrator tasks to a second consumer; the duplicate-execution guard is ledger idempotency at the *next* write, not at run start. Someone must reconcile timeout vs real run duration.
- **Backpressure scope**: both gates read only `depth(ORCHESTRATOR_CORE)`. Whether unbounded growth of other streams (e.g. WORKERS_ALLOC under a stalled allocator) should shed is a cross-module judgement I could not fully settle (RFC §6.2 framing suggests orchestrator depth is the intended signal).
- **`dumps(default=str)`** (database.py:657-659) silently coerces non-JSON-serialisable queue/signal payload values to strings on write; the round-tripped payload differs from the enqueued one with no error. Cross-module (shared helper), low impact, flagged for the storage-wide audit.
- **`S3BlobStore.delete` removes only the located variant** — if both `<hash>.zst` and `<hash>.bin` exist for one digest (only possible via a concurrent same-content different-`compress` race), the digest stays resolvable after a `True` return. Narrow; noted for completeness.
