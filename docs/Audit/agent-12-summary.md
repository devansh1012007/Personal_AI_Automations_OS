# Agent 12 Audit Summary — Queue, Cold Lake, CAS Blobs & S3

**Full report:** `agents/agent-12-queue-coldlake.md` (38,319 bytes) · **Skill:** `skills/agent-12-queue-coldlake/SKILL.md`

## Scope
Audit durable-vs-volatile queue state, lease/claim correctness, content-addressed blob integrity, deduplication, partial uploads, orphan cleanup, and S3 compatibility.

## Assigned primary scope
- src/paa/storage/queue/
- src/paa/storage/coldlake/
- tests/storage/ (queue+coldlake tests)
- deploy/ (S3/minio configs)

## Files reviewed (report lists ~34 referenced entries; exact list in full report)

## Findings summary
**Total: 13** — Low: 6, High: 2, Medium: 2, Improvement: 2, Nit: 1

## Key findings
- **F-12-01** — Visibility-timeout reaping is dead code in production; stale claims strand forever on the SQLite backend and permanently inflate the backpressure depth
- **F-12-02** — The settings-driven S3 store cannot be constructed: no region is configurable or supplied, so the Docker cold-lake topology fails on first use with an unclassified error
- **F-12-03** — `SqliteMessageQueue` over `PostgresDatabase` silently loses its claim-exclusivity and nack-atomicity guarantees (cross-reference: F-09-02's substrate claim is wrong for the shipped topology, but a real adjacent defect exists)
- **F-12-04** — Decay deletes evicted facts even when their cold-lake archival failed, contradicting the documented archive-then-delete lifecycle
- **F-12-05** — `SqliteDistributedLock.acquire`/`current_holder` would crash with `TypeError` on a non-SQLite carrier (datetime vs str comparison)
- **F-12-06** — Redis delayed-delivery side table is not crash-safe; Redis nack is a non-atomic read-modify-write
- **F-12-07** — CAS writes never fsync — a power loss can persist a rename without content, leaving a corrupt blob at a valid address
- **F-12-08** — S3 multipart uploads have no orphan-part cleanup path (no lifecycle rule anywhere)
- **F-12-09** — `ack`/`nack` are not owner-scoped: any holder of a message id can act on a claim another consumer owns
- **F-12-10** — Backend parity nits: `reclaim_expired` return semantics and attempts accounting differ; `purge` counts differ
- **F-12-11** — No size budgets anywhere in the blob layer
- **F-12-12** — Orphan and staging cleanup is unwired: `clear_staging`, blob `delete` and any GC have no production callers (retention "None" is documented, so this is a gap, not a defect)

## Tests inspected
- tests/storage/test_queue.py (805 LOC): SQLite round-trip; the load-bearing concurrency test `test_concurrent_claims_deliver_each_message_exactly_once` (:134-160); concurrent claim/ack drain (:162-183); ack effectively-once (:185-190); nack retry → dead-letter, retry delay, no-op on dead, error recorded (:198-262); reclaim (expired → redelivered, in-window ignored, repeated timeouts dead-letter, :264-314); priority/FIFO ordering (:317-350); delayed delivery (:352-376); the full lock suite incl. concurrency, non-holder refusal, expiry, refresh, hold (:378-470); backpressure thresholds, ladder, control-plane never shed, plan (:472-570); durability across restart for messages, in-flight claims (reclaimable — via the direct call, :610-629) and dead letters (:574-663); factory selection (:665-...

## Conclusions
1. **Cross-reference (F-09-02) — the truth with evidence.** The queue is *not* on the sqlite substrate under PG in the shipped topology: docker-compose.yml:129 sets `PAA_STORAGE__BACKEND_QUEUE: redis`, and ADR-0019 (docs/adr/0019:30-36) maps server → `RedisMessageQueue`. `get_queue` does, however, accept any `RelationalBackend` and `Runtime.build` hands it the configured database (runtime.py:618,658), so `backend_relational=postgres` with the *default* `backend_queue=sqlite` silently runs `SqliteMessageQueue` over PostgreSQL — where its claim exclusivity (F-12-03) and lock arithmetic (F-12-05) do not hold. Agent-09's mechanism was misidentified; the adjacent defect is real and is recorded here as F-12-03/F-12-05 (finding ID stays with agent-09).
2. **Delivery semantics.** At-least-once is honestly documented (src/paa/storage/queue/base.py:12-16) and the ledger-idempotency escape hatch is real (src/paa/storage/queue/sqlite_backend.py:259-267). The reality on the default backend is currently weaker than at-least-once in one direction: **lapsed claims are never redelivered at all** (F-12-01), so the effective semantics for a crashed worker are at-most-once-until-boot-sweep. The Redis backend is genuinely at-least-once via claim-time `XAUTOCLAIM`.
3. **CAS integrity is strong.** Full SHA-256 over raw bytes (never truncated), verify-on-read in both `get` and `get_stream` (with the honest late-verification contract), staging+`os.replace` atomic writes, dedup by address, path-traversal-guarded digests, and identical guarantee...
