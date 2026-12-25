# Agent 20 — Performance, Scalability & Resource Management

Audit target: /tmp/paa-full-audit/repo @ `5e28be48c0b29ea7bbf744658c4985c8619f46f6` (READ-ONLY). Static analysis only; all complexity claims are Big-O statements tied to a cited line. No benchmarks were run and no numbers are invented; "target machine" = 2 CPUs / 4 GB RAM per AGENTS.md/pyproject.

## Scope assigned

Per `skills/agent-20-performance/SKILL.md`: ledger `store.py` + `replay.py`; `storage/relational/database.py`, `vector/numpy_backend.py`, `graph/sqlite_backend.py`, `queue/sqlite_backend.py`; `context/gatherer.py` + `allocator.py` + `budget.py`; `memory/curator.py` + `facts.py`; `tui/` app-state growth; `scripts/`; perf tests if present. Plus the cross-cutting checklist: fsync/WAL, replay-on-boot, O(n) vector brute force, recursive CTE depth, queue polling/claim indexes, async hygiene (blocking IO in `async def`, zstd on big payloads), ledger-size vs boot, WAL checkpointing / VACUUM / snapshots, cold-lake orphan accumulation, CLI startup import cost, two writers on one SQLite DB, PG pool sizing. Required ADR docs (0031, README performance claims, research notes) were read.

## Files actually reviewed (exact list, with LOC)

Primary scope (read line-by-line, in full unless noted):

| File | LOC | Notes |
|---|---|---|
| `src/paa/ledger/store.py` | 508 | full — append txn, chain tip, head upsert, verify, snapshots |
| `src/paa/ledger/replay.py` | 574 | full — fold, `project()`, snapshot consult |
| `src/paa/storage/relational/database.py` | 680 | full — WAL/NORMAL pragmas, write lock, pools, VACUUM |
| `src/paa/storage/vector/numpy_backend.py` | 536 | full — brute-force rank, upsert/autoflush, delete, flush |
| `src/paa/storage/graph/sqlite_backend.py` | 541 | full — recursive CTE traverse/shortest_path, rehydrate |
| `src/paa/storage/queue/sqlite_backend.py` | 518 | full — claim/ack/nack/reclaim, lock upsert |
| `src/paa/context/gatherer.py` | 618 | full — pool/dedupe/rank/pack/route |
| `src/paa/context/allocator.py` | 423 | full — claim-ack pass, no busy-wait loop |
| `src/paa/context/budget.py` | 380 | full — estimators, `TokenBudget` |
| `src/paa/memory/curator.py` | 570 | full — six phases, budget, keyset pagination |
| `src/paa/memory/facts.py` | 1312 | partial — all query/upsert/supersede paths (lines 360–1170) |
| `src/paa/tui/chat/app.py` | 1162 | full |
| `src/paa/daemon.py` | 483 | full — five loops, intervals, curation tick |

Supporting files (read in full or in the cited sections, to trace dependencies):

| File | LOC | Notes |
|---|---|---|
| `src/paa/ledger/recovery.py` | 1495 | partial — `boot_sweep`, `recover_correlation` (lines 930–1170) |
| `src/paa/runtime.py` | 977 | partial — build/boot_recovery wiring (550–715) |
| `src/paa/agents/orchestrator.py` | 927 | partial — `boot()` (855–905) |
| `src/paa/chat/service.py` | 326 | full |
| `src/paa/chat/session.py` | 577 | partial — `session_record`/`list_sessions` (480–577) |
| `src/paa/chat/loop.py` | 1146 | partial — recall/episodic/turn-drive paths (320–370, 590–810, 955–1035) |
| `src/paa/tui/chat/widgets.py` | 651 | partial — `MessageStream` (140–400) |
| `src/paa/tui/chat/screens.py` | 1116 | partial — SessionsScreen (225–295) |
| `src/paa/tui/chat/wiring.py` | 263 | partial — `memory_snapshot` (200–263) |
| `src/paa/tui/chat/journal.py` | 119 | grep-verified bounded deque ring |
| `src/paa/tui/chat/plain.py` | 592 | grep-verified session/readline-bound behavior |
| `src/paa/storage/vector/embeddings.py` | 450 | full — lazy torch, to_thread, hash embedder |
| `src/paa/storage/coldlake/signals.py` | 471 | partial — claim/iter_by_channel/status lifecycle (1–120, 232–390) |
| `src/paa/storage/relational/schema_sqlite.sql` | 683 | full — every table + index definition |
| `src/paa/storage/relational/postgres.py` | 980 | partial — pool config + boundaries (1–135, 390–490, 550–580) |
| `src/paa/storage/relational/dialect.py` | ~470 | partial — `lock_correlation` both dialects (322–480) |
| `src/paa/memory/decay.py` | 326 | partial — sweep + batch eviction |
| `src/paa/agents/context_agents.py` | 477 | partial — `_hot_facts` (120–250) |
| `src/paa/memory/creator.py` | 2114 | partial — claim/batch/embedding drain (1320–1450) |
| `src/paa/core/types.py` | 728 | partial — `TERMINAL_EVENTS` (463–479) |
| `src/paa/config.py` | 1029 | grep — ChatSettings/QueueSettings/zstd defaults |
| `src/paa/cli/main.py` | 1395 | partial — entry points, `_build_runtime(run_recovery=False)` (105–130, 385–400, 585–600) |
| `src/paa/cli/chat.py` / `acp.py` / `skills.py` / `mcp.py` | 316/… | import-graph traced; `Runtime.build()` default-recovery call sites located |
| `tests/**` (ledger, chat, memory, context) | — | inspected for coverage (see Tests inspected) |

Import-graph traced (top-level import checks, not full reads): all 13 `cli/` submodules, `pipelines/overlay|registry|slots`, `memory/touch`, `sandbox/base`, `models/base`, `tui/chat/wiring`.

Not reviewed (delegated to their owning agents, cited only where cross-cutting): `qdrant_backend.py`, `kuzu_backend.py`, `redis_backend.py`, `minio_backend.py` internals, `migrations.py` detail.

## Execution paths traced

1. **Ledger append (hot path).** `LedgerStore.append` (src/paa/ledger/store.py:143-201): one `BEGIN IMMEDIATE` txn per event under the backend's process-wide asyncio write lock (database.py:390-416) → `lock_correlation` (no-op on SQLite, dialect.py:395-401; advisory xact lock on PG) → dedupe read by unique `idempotency_key` (schema_sqlite.sql:69) → `_chain_tip` = `WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1` (src/paa/ledger/store.py:296-311) — covered by `idx_ledger_correlation_seq` (schema_sqlite.sql:76-77), O(log n) — → `INSERT … RETURNING` inside a savepoint → head upsert (src/paa/ledger/store.py:321-339). Durability: `PRAGMA journal_mode=WAL` + `synchronous=NORMAL` (database.py:307-311) — **no per-append fsync**; commit is a WAL append, checkpointing happens at `wal_autocheckpoint` and once more `wal_checkpoint(TRUNCATE)` at close (database.py:237). Per-append cost is ~5 statements + one WAL commit; the documented per-append fsync fear does **not** materialise in this code. `append_many` loops `append` per event (src/paa/ledger/store.py:268-274), each in its own txn — O(n) txns for n events by design (crash-safe prefix).
<<<<<<< HEAD
2. **Boot/recovery.** `Runtime.build(run_recovery=True)` default (runtime.py:742, 741–742) → `ChiefOrchestrator.boot()` (orchestrator.py:910) → `RecoveryEngine.boot_sweep` (recovery.py:1296-1344, delegating to `_sweep_under_lease` at 1345-1472): `verify_all_chains()` (recovery.py:1372 → src/paa/ledger/store.py:586-600) reads `SELECT DISTINCT correlation_id FROM system_state_ledger` (full index scan of every row) then re-reads **every event of every lineage** and recomputes SHA-256 per event (`verify_chain`, src/paa/ledger/store.py:536-585, `event.verify_digest()` at :552) — O(total ledger rows × hash cost) **per boot**; then for each of up to 1000 open heads (src/paa/ledger/store.py:429-432, partial index `idx_head_open`), `recover_correlation` calls `project()` (recovery.py:1488 → src/paa/ledger/replay.py:581-610, which reads the lineage; snapshot path exists but `save_snapshot` has zero production callers — sole reference src/paa/ledger/store.py:608) and then **reads the same lineage a second time** via `read_correlation` (recovery.py:1530). CLI commands pass `run_recovery=False` (cli/main.py:118), but `paa chat` (cli/chat.py:287), `paa acp` (acp.py:107, 283), `paa skills` (skills.py:79), `paa mcp` (src/paa/cli/mcp.py:128) and the plain REPL (tui/chat/plain.py:811) use the True default — the O(history) sweep runs at every interactive start of the surfaces a user waits on.
3. **Chat turn.** `send()` (chat/service.py:266-328) → `require_session`'s indexed existence probe (service.py:298 — since the #107 fix; the audited revision ran `resume_session` → `session_record` = full `read_correlation` + fold, src/paa/chat/session.py:526-531, **on every send**) → `ChatLoop.run` (src/paa/chat/loop.py:1081-1273): per turn `recall` → `_consult_semantic` (src/paa/chat/loop.py:839-867): up to 1+T probes (`_recall_probes`, src/paa/chat/loop.py:1053-1072: full phrase + every ≥3-char token), each a `search_facts_by_text` LIKE table scan capped at 10k rows (facts.py:1420-1428); then `episodic_turns` (src/paa/chat/loop.py:1103) → `_read_episodic` (src/paa/chat/loop.py:794-837) → since the #107 fix, one bounded `recent_by_session(CHAT_CHANNEL, session, limit=k)` read (signals.py:427); the audited revision walked `iter_by_channel(CHAT_CHANNEL, newest_first=True)` with **no limit** (signals.py:383-422) — the whole chat channel fetched and JSON-parsed until 6 own turns were found; then bundle build (pure), model call, remember path, per-turn ledger events + a cold-lake signal per message.

1. **Ledger append (hot path).** `LedgerStore.append` (src/paa/ledger/store.py:145-231): one `BEGIN IMMEDIATE` txn per event under the backend's process-wide asyncio write lock (database.py:390-416) → `lock_correlation` (no-op on SQLite, dialect.py:395-401; advisory xact lock on PG) → dedupe read by unique `idempotency_key` (schema_sqlite.sql:69) → `_chain_tip` = `WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1` (src/paa/ledger/store.py:296-311) — covered by `idx_ledger_correlation_seq` (schema_sqlite.sql:76-77), O(log n) — → `INSERT … RETURNING` inside a savepoint → head upsert (src/paa/ledger/store.py:321-339). Durability: `PRAGMA journal_mode=WAL` + `synchronous=NORMAL` (database.py:307-311) — **no per-append fsync**; commit is a WAL append, checkpointing happens at `wal_autocheckpoint` and once more `wal_checkpoint(TRUNCATE)` at close (database.py:266). Per-append cost is ~5 statements + one WAL commit; the documented per-append fsync fear does **not** materialise in this code. `append_many` loops `append` per event (src/paa/ledger/store.py:268-274), each in its own txn — O(n) txns for n events by design (crash-safe prefix).
2. **Boot/recovery.** `Runtime.build(run_recovery=True)` default (runtime.py:1377, 1371–1379) → `ChiefOrchestrator.boot()` (orchestrator.py:1286) → `RecoveryEngine.boot_sweep` (recovery.py:1296-1344, delegating to `_sweep_under_lease` at 1345-1472): `verify_all_chains()` (recovery.py:1372 → src/paa/ledger/store.py:586-600) reads `SELECT DISTINCT correlation_id FROM system_state_ledger` (full index scan of every row) then re-reads **every event of every lineage** and recomputes SHA-256 per event (`verify_chain`, src/paa/ledger/store.py:536-585, `event.verify_digest()` at :552) — O(total ledger rows × hash cost) **per boot**; then for each of up to 1000 open heads (src/paa/ledger/store.py:429-432, partial index `idx_head_open`), `recover_correlation` calls `project()` (recovery.py:1488 → src/paa/ledger/replay.py:596-622, which reads the lineage; snapshot path exists but `save_snapshot` has zero production callers — sole reference src/paa/ledger/store.py:608) and then **reads the same lineage a second time** via `read_correlation` (recovery.py:1530). CLI commands pass `run_recovery=False` (cli/main.py:129), but `paa chat` (cli/chat.py:287), `paa acp` (acp.py:120, 296), `paa skills` (skills.py:79), `paa mcp` (src/paa/cli/mcp.py:141) and the plain REPL (tui/chat/plain.py:811) use the True default — the O(history) sweep runs at every interactive start of the surfaces a user waits on.
3. **Chat turn.** `send()` (chat/service.py:266-328) → `require_session`'s indexed existence probe (service.py:298 — since the #107 fix; the audited revision ran `resume_session` → `session_record` = full `read_correlation` + fold, src/paa/chat/session.py:526-531, **on every send**) → `ChatLoop.run` (src/paa/chat/loop.py:1081-1273): per turn `recall` → `_consult_semantic` (src/paa/chat/loop.py:839-867): up to 1+T probes (`_recall_probes`, src/paa/chat/loop.py:1053-1072: full phrase + every ≥3-char token), each a `search_facts_by_text` LIKE table scan capped at 10k rows (facts.py:1420-1428); then `episodic_turns` (src/paa/chat/loop.py:1103) → `_read_episodic` (src/paa/chat/loop.py:794-837) → since the #107 fix, one bounded `recent_by_session(CHAT_CHANNEL, session, limit=k)` read (signals.py:427); the audited revision walked `iter_by_channel(CHAT_CHANNEL, newest_first=True)` with **no limit** (signals.py:383-422) — the whole chat channel fetched and JSON-parsed until 6 own turns were found; then bundle build (pure), model call, remember path, per-turn ledger events + a cold-lake signal per message.
=======
2. **Boot/recovery.** `Runtime.build(run_recovery=True)` default (runtime.py:742, 741–742) → `ChiefOrchestrator.boot()` (orchestrator.py:910) → `RecoveryEngine.boot_sweep` (recovery.py:1296-1344, delegating to `_sweep_under_lease` at 1345-1472): `verify_all_chains()` (recovery.py:1372 → src/paa/ledger/store.py:586-600) reads `SELECT DISTINCT correlation_id FROM system_state_ledger` (full index scan of every row) then re-reads **every event of every lineage** and recomputes SHA-256 per event (`verify_chain`, src/paa/ledger/store.py:536-585, `event.verify_digest()` at :552) — O(total ledger rows × hash cost) **per boot**; then for each of up to 1000 open heads (src/paa/ledger/store.py:429-432, partial index `idx_head_open`), `recover_correlation` calls `project()` (recovery.py:1488 → src/paa/ledger/replay.py:580-607, which reads the lineage; snapshot path exists but `save_snapshot` has zero production callers — sole reference src/paa/ledger/store.py:608) and then **reads the same lineage a second time** via `read_correlation` (recovery.py:1530). CLI commands pass `run_recovery=False` (cli/main.py:118), but `paa chat` (cli/chat.py:268), `paa acp` (acp.py:107, 283), `paa skills` (skills.py:76), `paa mcp` (src/paa/cli/mcp.py:128) and the plain REPL (tui/chat/plain.py:779) use the True default — the O(history) sweep runs at every interactive start of the surfaces a user waits on.
3. **Chat turn.** `send()` (chat/service.py:325-390) → `require_session`'s indexed existence probe (service.py:280 — since the #107 fix; the audited revision ran `resume_session` → `session_record` = full `read_correlation` + fold, src/paa/chat/session.py:526-531, **on every send**) → `ChatLoop.run` (src/paa/chat/loop.py:1081-1273): per turn `recall` → `_consult_semantic` (src/paa/chat/loop.py:839-867): up to 1+T probes (`_recall_probes`, src/paa/chat/loop.py:1053-1072: full phrase + every ≥3-char token), each a `search_facts_by_text` LIKE table scan capped at 10k rows (facts.py:1420-1428); then `episodic_turns` (src/paa/chat/loop.py:1103) → `_read_episodic` (src/paa/chat/loop.py:794-837) → since the #107 fix, one bounded `recent_by_session(CHAT_CHANNEL, session, limit=k)` read (signals.py:427); the audited revision walked `iter_by_channel(CHAT_CHANNEL, newest_first=True)` with **no limit** (signals.py:383-422) — the whole chat channel fetched and JSON-parsed until 6 own turns were found; then bundle build (pure), model call, remember path, per-turn ledger events + a cold-lake signal per message.

1. **Ledger append (hot path).** `LedgerStore.append` (src/paa/ledger/store.py:145-231): one `BEGIN IMMEDIATE` txn per event under the backend's process-wide asyncio write lock (database.py:390-416) → `lock_correlation` (no-op on SQLite, dialect.py:395-401; advisory xact lock on PG) → dedupe read by unique `idempotency_key` (schema_sqlite.sql:69) → `_chain_tip` = `WHERE correlation_id = ? ORDER BY state_version DESC LIMIT 1` (src/paa/ledger/store.py:296-311) — covered by `idx_ledger_correlation_seq` (schema_sqlite.sql:76-77), O(log n) — → `INSERT … RETURNING` inside a savepoint → head upsert (src/paa/ledger/store.py:321-339). Durability: `PRAGMA journal_mode=WAL` + `synchronous=NORMAL` (database.py:307-311) — **no per-append fsync**; commit is a WAL append, checkpointing happens at `wal_autocheckpoint` and once more `wal_checkpoint(TRUNCATE)` at close (database.py:266). Per-append cost is ~5 statements + one WAL commit; the documented per-append fsync fear does **not** materialise in this code. `append_many` loops `append` per event (src/paa/ledger/store.py:268-274), each in its own txn — O(n) txns for n events by design (crash-safe prefix).
2. **Boot/recovery.** `Runtime.build(run_recovery=True)` default (runtime.py:1377, 1371–1379) → `ChiefOrchestrator.boot()` (orchestrator.py:1286) → `RecoveryEngine.boot_sweep` (recovery.py:1296-1344, delegating to `_sweep_under_lease` at 1345-1472): `verify_all_chains()` (recovery.py:1372 → src/paa/ledger/store.py:586-600) reads `SELECT DISTINCT correlation_id FROM system_state_ledger` (full index scan of every row) then re-reads **every event of every lineage** and recomputes SHA-256 per event (`verify_chain`, src/paa/ledger/store.py:536-585, `event.verify_digest()` at :552) — O(total ledger rows × hash cost) **per boot**; then for each of up to 1000 open heads (src/paa/ledger/store.py:429-432, partial index `idx_head_open`), `recover_correlation` calls `project()` (recovery.py:1488 → src/paa/ledger/replay.py:596-622, which reads the lineage; snapshot path exists but `save_snapshot` has zero production callers — sole reference src/paa/ledger/store.py:608) and then **reads the same lineage a second time** via `read_correlation` (recovery.py:1530). CLI commands pass `run_recovery=False` (cli/main.py:133), but `paa chat` (cli/chat.py:268), `paa acp` (acp.py:120, 296), `paa skills` (skills.py:76), `paa mcp` (src/paa/cli/mcp.py:141) and the plain REPL (tui/chat/plain.py:779) use the True default — the O(history) sweep runs at every interactive start of the surfaces a user waits on.
3. **Chat turn.** `send()` (chat/service.py:325-390) → `require_session`'s indexed existence probe (service.py:280 — since the #107 fix; the audited revision ran `resume_session` → `session_record` = full `read_correlation` + fold, src/paa/chat/session.py:526-531, **on every send**) → `ChatLoop.run` (src/paa/chat/loop.py:1081-1273): per turn `recall` → `_consult_semantic` (src/paa/chat/loop.py:839-867): up to 1+T probes (`_recall_probes`, src/paa/chat/loop.py:1053-1072: full phrase + every ≥3-char token), each a `search_facts_by_text` LIKE table scan capped at 10k rows (facts.py:1420-1428); then `episodic_turns` (src/paa/chat/loop.py:1103) → `_read_episodic` (src/paa/chat/loop.py:794-837) → since the #107 fix, one bounded `recent_by_session(CHAT_CHANNEL, session, limit=k)` read (signals.py:427); the audited revision walked `iter_by_channel(CHAT_CHANNEL, newest_first=True)` with **no limit** (signals.py:383-422) — the whole chat channel fetched and JSON-parsed until 6 own turns were found; then bundle build (pure), model call, remember path, per-turn ledger events + a cold-lake signal per message.
>>>>>>> origin/main

4. **Task dispatch.** Daemon loops (daemon.py:91-191): dispatch claims every 0.5 s (each `claim` = `BEGIN IMMEDIATE` txn, src/paa/storage/queue/sqlite_backend.py:236-244, partial index `idx_queue_dispatch` covers the WHERE), ingestion every 1 s (`creator.run_batch` claim txn, src/paa/memory/creator.py:1379-1395 + `drain_pending_embeddings`), allocator every 60 s (gated off by default, allocator.py:253-276), maintenance every 6 h, reflection per weekly due point. All five loops share one write connection via the asyncio lock — in-process contention is serialised, never lost; cross-process contention falls to `busy_timeout=10_000` ms (database.py:275).
5. **Memory recall (task path).** `_hot_facts` (context_agents.py:177-275) — one bounded LIKE query with total order + `LIMIT 60`; `_semantic` — embed via `asyncio.to_thread` (src/paa/storage/vector/embeddings.py:163-167, lazy torch load at :176–216) then `NumpyVectorStore.search` — one BLAS matvec O(n·384) + Python-side payload filter O(n) when filters present (numpy_backend.py:293-305); gatherer `_candidate_pool` O(n) set-dedupe, sort O(n log n), greedy pack O(n) (gatherer.py:418-512).
6. **Vector maintenance.** Creator upserts one batch per consolidation (creator.py:1228); decay evicts fact rows (decay.py:179+) but **no code path deletes the corresponding vector points**; curator `_phase_reconcile_vectors` looks up `retain_only` (curator.py:487) which **neither backend defines** → reconciliation is a silent no-op on both numpy and Qdrant.
7. **Graph traversal.** Recursive CTE (src/paa/storage/graph/sqlite_backend.py:326-360): expansion is bounded by `w.depth < max_hops` (default 2, src/paa/storage/graph/base.py:96) + per-path cycle guard; all simple paths are materialised before Python-side sort/limit — worst case O(fan-out^hops) rows, bounded at depth 2; `_rehydrate` rehydrates the full result set (2 extra queries regardless of path count, :420–463). CTE joins on `idx_rel_from`/`idx_rel_to` (schema_sqlite.sql:365-366).
8. **TUI.** `MessageStream` appends one `_Block` per message and per system line, never trimmed (widgets.py:604-612); streaming flush every ~30 ms calls `_refresh_block`, which since #125 resolves the block's index in O(1) from the tracked live-block index (`_index_of`, widgets.py:453-464 — the `self._blocks.index(block)` walk when filed is gone) + a prefix-sum correction loop over every subsequent block (O(n), widgets.py:614-630). Resume window bounded at 500 turns (src/paa/tui/chat/app.py:130). Journal ring bounded (`deque(maxlen)`, src/paa/tui/chat/journal.py:39-54). Sessions screen folds 100 full lineages per open (screens.py:378-385 → src/paa/chat/session.py:690-721).
9. **Curator.** Phase loop with between-phase budget (curator.py:242-259); consolidate groups via indexed `(entity_id, predicate)` queries then one txn per group (:315–362); cost gate uses keyset pagination (:497–543); `ANALYZE` at the end (:568–570).
10. **CLI startup imports.** `cli/main.py` top-level imports are first-party + typer/rich only (cli/main.py:18-49); textual is imported inside the chat command (cli/chat.py:287-286) after a `find_spec` probe (:426); torch/qdrant/kuzu/psycopg/boto3 are imported lazily at first use (src/paa/storage/vector/embeddings.py:181, :359–368 finds the distribution without importing; postgres.py:120-132; AGENTS.md "never import one at module scope" verified across the traced paths). Heavy deps do **not** sit on the CLI import path.

## Findings

### [F-20-01] Every chat turn scans and JSON-parses the entire chat cold-lake channel to fetch 6 recent turns
- Severity: High
- Confidence: confirmed
- Category: performance
- Component: chat.loop / storage.coldlake.signals
- Location: `src/paa/chat/loop.py:794-837` (`_read_episodic` — since the #107 fix, the bounded `recent_by_session` window; the audited revision called `self._signals.iter_by_channel(CHAT_CHANNEL, newest_first=True)` with no `limit`), `src/paa/chat/loop.py:748-793` (`episodic_turns` breaks only after `k=last_k_turns` (default 6, config.py:1377) own turns are found), `src/paa/storage/coldlake/signals.py:383-422` (`iter_by_channel` appends `LIMIT` to the SQL only when `limit is not None`; `_COLUMNS` includes `raw_payload`, signals.py:69-72), call site `src/paa/chat/loop.py:1103` (every turn).
- Root cause: the episodic "last-k turns" read filters by session **after** fetching rows, and the underlying iterator has no limit, so the scan walks the newest-first index until 6 rows of *this* session are found — everything newer filed by any other session is fetched and parsed first.
- Trigger: any chat deployment with more than one session (every new message in any session increases the scan for every other session's next turn). Single-session users pay O(own recent turns); multi-session users pay O(signals since this session's last turns).
- Expected: per-turn context assembly cost bounded by k (6 turns), independent of total chat history — the same principle the skill's protected invariant states for boot time must also hold for the per-turn path.
- Actual: per-turn cost is O(total chat-channel rows × JSON parse of each ≤64 KB inline payload) in the worst case; on a two-CPU target machine a mature deployment (thousands of interleaved chat signals) turns every message into a multi-millisecond-to-seconds scan that grows forever.
- Impact: user-visible per-turn latency that grows linearly with total chat history, on the surface users interact with most; also repeated work — the same channel is rescanned turn after turn with no cache.
- Recommended fix: pass a bounded `limit` (as the TUI resume loader already does — src/paa/tui/chat/app.py:547-592 bounds its scan by matched session turns, not rows) or persist a per-session cursor (`received_at` of the last k turns served); better, reuse the session lineage (turn events are already in the ledger) instead of re-scanning the cold lake.
- Missing test: a test that files N interleaved turns across two sessions and asserts the row count touched by `_read_episodic` is bounded by k + interleaved-newer-signal bound, not N.

### [F-20-02] Chat send re-reads and re-folds the full session lineage on every message (O(n) per turn, O(n²) per session)
- Severity: High
- Confidence: confirmed
- Category: performance
- Component: chat.service / chat.session
- Location: `src/paa/chat/service.py:298` (`await self.require_session(session_id)` inside `send()` — since the #107 fix, one indexed `latest_event` read; the audited revision called `await self.resume_session(session_id)` here, the full fold, per send), `src/paa/chat/session.py:526-531` (`session_record` = `store.read_correlation(session_id)` + `fold_session(events)` — all events, no `from_version`), also `service.py:252` and `service.py:262` (`end_session` folds the lineage twice).
- Root cause: session state is derived by full replay for every send rather than maintained incrementally or read from the head projection; nothing passes `from_version` or caches the folded record between turns.
- Trigger: every chat message; cost grows with the session's own event count (4+ ledger events per turn).
- Expected: O(1) amortised per-turn state lookup (fold incrementally from the previous record + new events, or consult the correlation head).
- Actual: each send reads and re-materialises the entire lineage — a 10k-turn session reads 10k+ rows and pydantic-validates each one per message.
- Impact: per-turn latency grows linearly with the session's length; long sessions get progressively slower to converse with, on a 2-CPU box; also an O(n) memory spike per send.
- Recommended fix: keep the folded `ChatSessionRecord` in the service per active session and apply only newly appended events per turn (the fold is already pure and incremental-friendly); or seed from `LedgerStore.head` and read only `state_version > cached`.
- Missing test: a two-send test asserting the second send does not re-read events with `state_version <=` the first send's tip.

### [F-20-03] Boot sweep verifies every chain and double-reads every open lineage from genesis, and runs on every `paa chat`/`paa skills`/`paa mcp`/`paa acp` start — boot cost is O(total ledger events), snapshots are never written
- Severity: High (confirms and extends agent-04's F-04-03, which rated it Medium)
- Confidence: confirmed
- Category: performance
- Component: ledger.recovery / ledger.store / ledger.replay / cli entry points
<<<<<<< HEAD
- Location: `src/paa/ledger/recovery.py:1368-1372` (`verify_all_chains()` when `verify_chains=True`, default at src/paa/ledger/recovery.py:1174; `runtime.py:1511-1531` constructs `RecoveryEngine` without disabling it); `src/paa/ledger/store.py:586-589` (`SELECT DISTINCT correlation_id FROM system_state_ledger` — full scan of the entire table) and `src/paa/ledger/store.py:536-585` (`verify_chain` re-reads every event of every lineage and recomputes `event.verify_digest()` per row); `src/paa/ledger/recovery.py:1488` (`project(...)` reads the lineage) **and** `recovery.py:1530` (`read_correlation(cid)` reads the same lineage a second time); `src/paa/ledger/store.py:608-634` (`save_snapshot` has zero production callers — grep-confirmed sole reference), so `project()` (src/paa/ledger/replay.py:596) always replays from v1; interactive entry points run the sweep because `Runtime.build` defaults `run_recovery=True` (runtime.py:1377, :1370–1381) and `src/paa/cli/chat.py:287`, `src/paa/cli/acp.py:120`, `src/paa/cli/acp.py:296`, `src/paa/cli/skills.py:79`, `src/paa/cli/mcp.py:141`, `src/paa/tui/chat/plain.py:775-779` do not pass `False` (only cli/main.py:129, init_wizard.py:626, src/paa/tui/runner.py:876, coder/agent.py:139 opt out).
=======
- Location: `src/paa/ledger/recovery.py:1368-1372` (`verify_all_chains()` when `verify_chains=True`, default at src/paa/ledger/recovery.py:1174; `runtime.py:1511-1531` constructs `RecoveryEngine` without disabling it); `src/paa/ledger/store.py:586-589` (`SELECT DISTINCT correlation_id FROM system_state_ledger` — full scan of the entire table) and `src/paa/ledger/store.py:536-585` (`verify_chain` re-reads every event of every lineage and recomputes `event.verify_digest()` per row); `src/paa/ledger/recovery.py:1488` (`project(...)` reads the lineage) **and** `recovery.py:1530` (`read_correlation(cid)` reads the same lineage a second time); `src/paa/ledger/store.py:608-634` (`save_snapshot` has zero production callers — grep-confirmed sole reference), so `project()` (src/paa/ledger/replay.py:596) always replays from v1; interactive entry points run the sweep because `Runtime.build` defaults `run_recovery=True` (runtime.py:1377, :1370–1381) and `src/paa/cli/chat.py:268`, `src/paa/cli/acp.py:120`, `src/paa/cli/acp.py:296`, `src/paa/cli/skills.py:76`, `src/paa/cli/mcp.py:141`, `src/paa/tui/chat/plain.py:775-779` do not pass `False` (only cli/main.py:133, init_wizard.py:626, src/paa/tui/runner.py:876, coder/agent.py:139 opt out).
>>>>>>> origin/main
- Root cause: verification and recovery are whole-history operations by construction; the snapshot machinery that would make replay sublinear exists and is tested but is wired to no producer; recovery reads each lineage twice because `project()`'s events are discarded and re-fetched.
- Trigger: any deployment whose ledger grows (append-only by design); the cost lands at every interactive startup of the chat/ACP/MCP/skills surfaces, i.e. where a user is waiting.
- Expected: ADR-0010's stated goal (`docs/adr/0010-head-projection-not-partial-index.md:26-29`, echoed by the schema comment at schema_sqlite.sql:88-97) — recovery cost bounded by *open* work, not total history; the skill's protected invariant "boot and recovery time must not grow linearly with total history without mitigation".
- Actual: every `paa chat` start reads O(total rows) + recomputes one SHA-256 per event, then replays up to 1000 open lineages from genesis, reading each lineage twice. Because chat/thread/coder/pipeline audit lineages never reach a `TERMINAL_EVENTS` member (core/types.py:495-503 — agent-04's F-04-01), `open_correlations` (src/paa/ledger/store.py:429-432) returns every session ever started, so the "open work" set itself grows with total history until the `limit=1000` cut saturates.
- Impact: startup latency grows without bound on the flagship interactive surface; on the 2-CPU/4 GB target the sweep also holds every lineage's events in Python memory lineage-by-lineage during verify.
- Recommended fix: (1) wire `save_snapshot` after each successful terminal commit/recovery so `project()` starts from the snapshot it already supports; (2) make `verify_all_chains` incremental (verify lineages touched since the last verified `sequence_id`, persisted); (3) in `recover_correlation`, reuse the events `project()` already read instead of the second `read_correlation` (recovery.py:1530); (4) pass `run_recovery=False` at the four interactive entry points or gate full verify behind an operator flag/`paa doctor`.
- Missing test: a boot-growth test — N events across N sessions, assert rows read and digests recomputed stay sublinear in N (would have caught the never-called `save_snapshot` and the double read).

### [F-20-04] One chat turn's semantic recall runs a 10k-row LIKE table scan per query token
- Severity: Medium
- Confidence: confirmed
- Category: performance
- Component: chat.loop / memory.facts
- Location: `src/paa/chat/loop.py:853-860` (loop over `_recall_probes(query)`, each probe a full `search_facts_by_text` call; `_recall_probes` at src/paa/chat/loop.py:1053-1072 yields the full phrase plus every token of ≥3 chars), `src/paa/memory/facts.py:1420-1428` (`WHERE f.superseded_by IS NULL AND (<LIKE arms>) ORDER BY f.id LIMIT 10000` — the documented unindexed LIKE scan, facts.py:1339-1340: "the SQL cost is the table scan").
- Root cause: recall probes one substring query per token; each probe is an unindexed table scan over up to `max_scan = 10_000` rows plus Python-side ranking of the pool (facts.py:1432-1434).
- Trigger: every chat turn with a normal sentence (10–20 tokens ⇒ 11–21 scans) on every store size.
- Expected: a recall whose cost is roughly independent of token count (one indexed lookup for the resolved entity, a single combined LIKE pass, or an FTS index — the module docstring itself notes only entities have one, facts.py:1319-1320).
- Actual: per-turn SQL cost = T × table scan; on a 10k-fact hot set that is on the order of 10⁵ row reads + 10k pydantic `Fact` constructions per turn before the model is even called.
- Impact: measurable per-turn latency on the target machine that also scales with memory size; the scan ceiling caps the damage but is hit in the common direction (`memory.query_scan_ceiling_hit` warning, facts.py:1303-1304).
- Recommended fix: single combined query for all probes (OR of the patterns, already the shape `_hot_facts` uses at context_agents.py:190-216) or a fact-level FTS/trigram index; short-circuit token probes once the phrase probe fills `k` (partially done — early break exists, src/paa/chat/loop.py:859-860, but only after the full-pool scan already ran).
- Missing test: a test asserting the number of `fetch_all` calls issued by `_consult_semantic` is bounded, independent of token count.

### [F-20-05] Evicted and superseded facts are never deleted from the vector index; curator reconciliation is a silent no-op on both backends, so vector search cost grows with facts-ever-created
- Severity: Medium
- Confidence: confirmed
- Category: performance / consistency
- Component: memory.curator / memory.decay / storage.vector
- Location: `src/paa/memory/curator.py:454-535` (`_phase_reconcile_vectors` fetches the live set, then `reconciler = getattr(self._vectors, "retain_only", None)` at :450 — `retain_only` is defined on **neither** `src/paa/storage/vector/numpy_backend.py` nor `qdrant_backend.py` (grep-confirmed: the only `.delete(` in the vector package is qdrant_backend.py:531, called by nothing in memory/)); `src/paa/memory/decay.py:179+` (sweep deletes fact rows only); `src/paa/memory/facts.py:1172-1232` (`supersede` sets `superseded_by`, no vector delete).
- Root cause: the reconcile protocol expects a `retain_only` method the stores were never given; eviction/supersession paths have no vector hook.
- Trigger: any fact eviction (decay sweeps) or supersession (creator re-extraction) — i.e. normal operation.
- Expected: the phase's own docstring, curator.py:436-441: "Drop vectors whose backing fact was evicted this pass … retrieval returns a hit the relational layer cannot explain, which reads as memory corruption".
- Actual: the numpy matrix (and Qdrant collection) grows monotonically with total facts ever created; `NumpyVectorStore.search` is O(n·384) over that matrix per query (numpy_backend.py:293), and dead hits are returned to callers whose `get_fact` then misses.
- Impact: recall latency and memory grow with history instead of hot-set size, eroding the numpy backend's documented ceiling ("~15 MB at 10k … past roughly 100k points", numpy_backend.py:15-17) well before the fact store is that large; stale hits degrade recall quality.
- Recommended fix: implement `retain_only` on both stores (numpy: boolean-mask the matrix, O(n) inside the existing lock; qdrant: delete-by-filter) — the curator already supplies the live id set; additionally delete the point at supersede/evict time.
- Missing test: evict a fact via the decay sweeper, run maintenance, assert `vector_store.count("active_facts")` equals the live-fact count (would have caught the missing `retain_only` immediately).

### [F-20-06] TUI message stream: unbounded block list plus O(n) work per ~30 ms streaming flush
- Severity: Medium
- Confidence: confirmed
- Category: performance / ux
- Component: tui.chat.widgets / tui.chat.app
- Location: `src/paa/tui/chat/widgets.py:604-612` (`_append_block` — `self._blocks.append(block)`, no trim ever; also `system_line` appends per note, widgets.py:385-395), `widgets.py:429-451` (`_active_block` — linear scan when filed; #125 tracks the live block's index at append, so the scan survives only as the repair fallback), `widgets.py:614-630` (`_refresh_block`: `self._blocks.index(block)` was O(n) when filed — #125 replaced it with the O(1) `_index_of`, widgets.py:453-464 — and the prefix-sum correction `for i in range(index + 1, len(self._starts)): self._starts[i] += delta` is O(n) per call), driven from `src/paa/tui/chat/app.py:1027-1072` (`sink` flushes at `_STREAM_FLUSH_SECONDS = 0.03`, src/paa/tui/chat/app.py:131) and `src/paa/tui/chat/app.py:996-1010`.
- Root cause: the virtualized stream keeps every message block for the session's lifetime, and the streaming refresh path does a linear list search plus a linear prefix-sum fix-up per flush.
- Trigger: one long-running chat session (thousands of messages/notes); every streamed reply.
- Expected: per-flush UI work bounded (constant or O(log n)); resident memory bounded or trimmable.
- Actual: with n blocks, each ~30 ms flush was O(n) twice in Python when filed (a 10k-block session did ~660k list operations per second of streaming; #125 removed both walks); memory holds every message text until `/new` or session switch (`clear()` at widgets.py:390-401).
- Impact: streaming replies get visibly laggier as the conversation grows, and a long-running session's RSS grows without bound on a 4 GB host. The resume path is correctly bounded (`_RESUME_WINDOW = 500`, src/paa/tui/chat/app.py:130) — only the live session is exposed.
- Recommended fix: store the streaming block's index at append instead of `index()`; replace the per-flush prefix-sum fix-up with per-block counts and lazy absolute offsets; optionally trim blocks beyond a window with an elision marker.
- Missing test: a widget test asserting `_refresh_block` performs no `list.index` scan and no O(n) loop as block count grows (or a profile assertion at 5k blocks).

### [F-20-07] Cold-lake signals stranded in `processing` are never reclaimed — permanent intake loss after any mid-batch crash
- Severity: Medium
- Confidence: confirmed
- Category: consistency / performance (orphan accumulation)
- Component: storage.coldlake.signals / memory.creator / daemon
- Location: `src/paa/storage/coldlake/signals.py:118-128` (claim-lifecycle note; the audited revision's module-claimed contract read "a worker that dies mid-claim leaves its rows in `processing` with nothing to time them out against … Recovering those is the queue layer's job" — the note now documents the daemon's `requeue_stranded` sweep, which reclaims exactly those rows), `src/paa/memory/creator.py:1365-1393` (`_claim` selects `WHERE sync_status = 'unprocessed'` only and flips to `'processing'` in the same txn), `src/paa/daemon.py:239-257` (ingestion loop has no recovery for stranded claims), grep-confirmed: the only `'processing'` reset is the coder tool's `release()` on a caught exception (coder/runtime_tools.py:635-641); a process kill releases nothing.
- Root cause: the claim is a state transition with no lease/expiry and no reaper; the module's own docstring delegates recovery to the queue layer, but the queue's visibility timeout governs `queue_messages`, not `cold_lake_signals`.
- Trigger: daemon crash (or OOM kill) between `_claim` and `mark_complete`/`mark_malformed`/`release`.
- Expected: unacked work is eventually redelivered — the same at-least-once guarantee the queue backend provides (src/paa/storage/queue/sqlite_backend.py:341-381 `reclaim_expired`).
- Actual: stranded rows are invisible to every poller forever; their payloads stay in the lake as dead rows (the skill's "cold-lake orphan accumulation"), and the user's signal is silently never turned into memory. Only manual SQL or the coder surface's `release` clears them.
- Impact: silent data loss for ambient intake on every crash; row count grows by up to one batch (25 signals/claim) per crash.
- Recommended fix: add `processed_at`-based stale-claim requeue to the daemon maintenance tick (`UPDATE … SET sync_status='unprocessed' WHERE sync_status='processing' AND processed_at < now - <lease>`), mirroring the queue's `reclaim_expired`, or claim through `queue_messages` where the visibility timeout already exists.
- Missing test: crash-mid-batch chaos test asserting the next maintenance tick requeues stranded signals (pattern exists at tests/ledger crash-reopen tests).

### [F-20-08] TUI memory dashboard materialises up to 10,000 fact rows to display 200
- Severity: Low
- Confidence: confirmed
- Category: performance / ux
- Component: tui.chat.wiring / memory.facts
- Location: `src/paa/tui/chat/wiring.py:250` (`facts = await repo.query_facts(limit=200)` — no `entity_id`, no `max_scan` override), `src/paa/memory/facts.py:1296-1301` (`LIMIT max_scan` = default 10_000) and `:1306–1309` (a pydantic `Fact` built per row before the Python-side cut to `limit`), plus `wiring.py:227` (`ContradictionDetector.open_conflicts()` per dashboard open).
- Root cause: `query_facts` cannot push `min_confidence` or ranking into SQL by design (facts.py:25-26, 1270–1273), so every caller pays the full scan; the dashboard is the only UI-path caller that needs none of the pool.
- Trigger: opening `/memory` (or the plain `/memory` print, plain.py:637) on a mature store.
- Expected: the display query stops at 200 candidates (an importance-ordered SQL `LIMIT` is exactly what `query_facts` refuses for *ranking* reasons, but the dashboard re-sorts in the table anyway).
- Actual: up to 10k row reads + 10k `Fact` validations per dashboard open, on the UI thread's event loop.
- Impact: a perceptible pause when opening the dashboard on a large store; bounded and operator-triggered, hence Low.
- Recommended fix: a dedicated dashboard query (`ORDER BY importance DESC LIMIT 200` with a stable tiebreak, matching the total-order rule AGENTS.md requires for LIMIT cuts) or a `scan_first_n` fast path.
- Missing test: n/a (Improvement-class); a query-shape test would pin the dashboard path to its display limit.

### [F-20-09] No retention, purge, or VACUUM is ever scheduled; done queue messages and processed signals accumulate in the ledger's own database file
- Severity: Low
- Confidence: confirmed
- Category: performance / storage growth
- Component: storage.relational.database / storage.queue / daemon
- Location: `src/paa/storage/relational/database.py:547-555` (`Database.vacuum()` exists; grep-confirmed zero callers in `src/`), `database.py:237` (the only explicit WAL checkpoint is at close — a long-lived process relies on SQLite's default `wal_autocheckpoint`), `src/paa/storage/queue/sqlite_backend.py:258-276` (`ack` flips status to `'done'`; nothing deletes; `purge` at :397–402 is a manual API no caller schedules), curator phases (curator.py:45-71) cover facts/edges only.
- Root cause: retention was never in scope for any loop; the ledger is append-only by design (correct), but its *derived neighbours* (queue rows, signal rows) inherit the same file with no lifecycle.
- Trigger: long-running deployment; growth rate = one row per completed task message and per processed signal.
- Expected: a periodic maintenance step (the curator or daemon) that purges terminal queue rows past a grace period and runs `ANALYZE`/`VACUUM` on an operator cadence.
- Actual: the DB file grows monotonically; only the partial indexes keep hot queries fast (`idx_queue_dispatch` at schema_sqlite.sql:615-617, `idx_cold_signals_unprocessed` at schema_sqlite.sql:171-172), so this is size-on-disk and backup time, not query latency, until something un-indexed scans the table.
- Impact: gradual disk growth and slower file operations; Low because the hot paths are partial-index-covered and single-user volumes are modest.
- Recommended fix: a curator or daemon phase that deletes `status='done'` queue messages older than N days (and optionally processed signals past the lake's retention), plus an operator-invoked VACUUM command reusing `Database.vacuum()`.
- Missing test: a retention test asserting done-message purge removes rows and keeps dispatch correct.

### [F-20-10] Idle daemon polls take a `BEGIN IMMEDIATE` write transaction ~3×/second even when there is nothing to claim
- Severity: Low
- Confidence: confirmed
- Category: performance
- Component: daemon / storage.queue / storage.relational
- Location: `src/paa/daemon.py:174-178` (`_dispatch_loop` → `_claim_and_run` every 0.5 s; `claim` at src/paa/storage/queue/sqlite_backend.py:236-244 always opens `self._db.transaction()` → `BEGIN IMMEDIATE` at database.py:398), `daemon.py:239-257` (ingestion loop every 1.0 s: `run_batch` claim txn at src/paa/memory/creator.py:1379-1395, plus `drain_pending_embeddings` reads even when nothing is pending), allocator tick every 60 s gated off (daemon.py:342-353).
- Root cause: the claim implementations acquire the write connection (and SQLite's writer) before knowing whether any row qualifies.
- Trigger: idle daemon.
- Expected: an idle poll is one cheap indexed read (the partial index `idx_queue_dispatch` answers the SELECT); taking `BEGIN IMMEDIATE` serialises the poll behind every other writer in the process and appends a no-op commit to the WAL.
- Actual: ~3 write transactions/second at idle, each contending on the same `asyncio.Lock` the ledger appends use; while a long commit (creator consolidation, curator phases) holds the lock, dispatch of new work queues behind it.
- Impact: small but constant write churn and lock hand-offs on the target machine.
- Recommended fix: peek with a read (`fetch_all` on the partial index) before taking the write txn in `claim`, or skip the claim entirely when the indexed count is zero.
- Missing test: a lock-contention unit test asserting an empty claim does not acquire the write lock.

### [F-20-11] PostgreSQL pool size is hard-coded (1..8) with no configuration surface; bursty subtask fan-out degrades to PoolTimeout errors
- Severity: Improvement
- Confidence: confirmed
- Category: performance / configuration
- Component: storage.relational.postgres / runtime wiring
- Location: `src/paa/storage/relational/postgres.py:410-415` (`min_size: int = 1, max_size: int = 8` constructor defaults), `src/paa/storage/relational/__init__.py:124` (`PostgresDatabase(storage.postgres_dsn)` — no size arguments passed, and `StorageSettings` has no pool fields — grep-confirmed no `pool_size` in config.py), pool acquisition inside the translated boundary at postgres.py:559-576 (a `psycopg_pool.PoolTimeout` surfaces as `StorageError`).
- Root cause: the seam between `StorageSettings` and the pool was never opened; the defaults fit a single-user runtime but are invisible and unturnable.
- Trigger: a deployment that fans out concurrent subtasks (the skill's 50-concurrent edge case) against the PG substrate: more than 8 concurrent statements queue on the pool and the 30 s default acquisition timeout converts load into errors.
- Expected: pool bounds configurable via `PAA_STORAGE__*` like every other substrate knob, with defaults documented for the target machine.
- Actual: fixed 1..8; operators can only patch code.
- Impact: untested ceiling — a throughput cliff that manifests as storage errors under load rather than graceful queuing.
- Recommended fix: `postgres_pool_min`/`postgres_pool_max` on `StorageSettings`, threaded at `src/paa/storage/relational/__init__.py:124`; document the recommended sizing for 2-CPU hosts.
- Missing test: a settings-parsing test asserting the new fields reach the pool constructor.

### [F-20-12] No scale, growth, or performance test exists anywhere in the suite
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: tests (whole tree)
- Location: grep over `tests/` for `benchmark|performance|10_000|scale` returns only incidental matches (e.g. `tests/memory/test_decay.py`, `tests/context/test_budget.py`); the `slow` marker exists (AGENTS.md: `pytest -m "not slow"`) but no test uses it for growth assertions; the Hypothesis files AGENTS.md lists (tests/context/test_budget.py, test_gatherer.py, tests/ledger/test_replay.py, tests/memory/test_decay.py) pin correctness, never cost; `tests/ledger/test_recovery.py` (622 LOC) and the boot_sweep tests (tests/chat/test_chat_events.py:478-575, tests/coder/test_recovery_chaos.py:384-488, tests/pipelines/test_journal.py:466-528, tests/observe/test_pipeline.py:277-301) all run on toy ledgers (a handful of events).
- Root cause: the invariant "boot and recovery time must not grow linearly with total history without mitigation" is stated (AGENTS.md, ADR-0010) but never asserted, so every O(history) regression above (F-20-01 through F-20-07) is invisible to CI.
- Trigger: n/a — absent coverage.
- Expected: at least (a) a boot/replay growth test (N events ⇒ bounded rows read, snapshot consulted), (b) a vector-recall growth test (dead points reconciled away), (c) a chat-turn cost test (bounded cold-lake rows per turn), (d) one marked-`slow` scale test that builds a 10k-event ledger and asserts the sweep completes within a bounded read volume (count, not wall-clock, to stay machine-independent).
- Actual: nothing.
- Impact: every finding in this report regresses silently; the F-20-03 snapshot machinery stayed un-wired for this exact reason.
- Recommended fix: add the four tests above, counting rows read via a wrapper `RelationalBackend` rather than timing.
- Missing test: this finding *is* the missing tests for F-20-01/02/03/05.

### [F-20-13] `list_sessions` folds up to 100 full session lineages per `/sessions` open, each a complete `read_correlation`
- Severity: Low
- Confidence: confirmed
- Category: performance / ux
- Component: chat.session / tui.chat.screens
- Location: `src/paa/chat/session.py:568-601` (`list_sessions`: one `events_since` scan for starts, then `session_record(store, start.correlation_id)` per start — a full lineage read + fold each), `src/paa/tui/chat/screens.py:355-361` (`refresh_sessions` calls it on every mount and `r` refresh), `src/paa/tui/chat/plain.py:540` (same for the REPL).
- Root cause: the fold "never indexed" design (src/paa/chat/session.py:539-545) is honest, but the per-session cost is the whole lineage, and the screen re-runs it on every refresh.
- Trigger: opening or refreshing `/sessions` on a deployment with long sessions.
- Expected: bounded aggregate work (fold incrementally, or read only the `CHAT_SESSION_*` summary rows each session already writes at start/end).
- Actual: 100 lineages × their full event history per screen open — on a deployment with ten 1k-event sessions that is ~10k rows per keypress of `r`.
- Impact: perceptible screen-open lag on mature stores; bounded at 100 sessions by the `limit`, hence Low.
- Recommended fix: fold from the session's `CHAT_SESSION_ENDED` counters when present (the payload already carries turns/tokens, src/paa/chat/session.py:360-371) and only replay sessions without an ENDED row.
- Missing test: n/a (Improvement-class).

### [F-20-14] numpy vector `upsert` with `autoflush=True` rewrites the whole collection on every mutation batch
- Severity: Nit
- Confidence: confirmed
- Category: performance
- Component: storage.vector.numpy_backend
- Location: `src/paa/storage/vector/numpy_backend.py:110-119` (class docstring: "``autoflush`` rewrites both files after every mutation, which is O(n) in the collection size"), `:250–254` (`np.vstack` copy O(n) + `to_thread(self._flush_one)` serialising all n payloads to JSON), sole caller batches (creator.py:1228).
- Root cause: the persistence design trades write amplification for crash-safety, documented at the site.
- Trigger: per-consolidation batch upserts (batched, so amortised O(n) per cycle — the documented "right default" for this write pattern).
- Expected/actual: as documented; cited only because a future per-fact upsert caller (e.g. instant distillation) would silently make this O(n) per fact — O(n²) per consolidation.
- Impact: none today; a trap for the first per-item writer.
- Recommended fix: none required; if a per-item writer appears, it must pass `autoflush=False` per the class docstring's own instruction.
- Missing test: n/a.

## Tests inspected

- `tests/ledger/` — `test_recovery.py` (1517 LOC), `test_replay.py` (447), `test_recovery_tier_phantom_p009.py`, `test_tier_replay_p009.py`: exercise `boot_sweep` and the fold on small ledgers; associativity/property tests for replay correctness; **no** growth or snapshot-wiring assertion (the `save_snapshot` path is tested only directly, e.g. tests/ledger/test_replay.py:221-243 per agent-04).
- `tests/chat/test_chat_events.py:478-575`, `tests/chat/test_loop.py:282`, `tests/coder/test_recovery_chaos.py:384-488`, `tests/pipelines/test_journal.py:466-528`, `tests/observe/test_pipeline.py:277-301` — boot_sweep behavioural coverage for the per-family exemptions (correct); all on toy ledgers; none counts rows read.
- `tests/chat/test_sessions.py` — episodic fence correctness incl. cross-session refusal (:125) and cross-session allow (:142); no bound asserted on the underlying scan (F-20-01).
- `tests/memory/` — `test_facts.py` (query_facts/search correctness, supersession), `test_curator.py`, `test_decay.py` (Hypothesis), `test_creator.py`, `test_e2e_remember_recall.py`; none covers vector reconciliation or scan-cost bounds (F-20-05).
- `tests/context/` — `test_budget.py`, `test_gatherer.py`, `test_compaction.py`, `test_metrics.py`, `test_allocator.py` (Hypothesis on the ceiling invariant — strong); the gatherer's O(n) is verified behaviourally, not by growth test.
- `tests/storage/` — schema parity, vector backends, queue backends, postgres migrations; no concurrency-under-load or claim-contention test; no test asserts claim-on-empty avoids the write lock (F-20-10).
- `tests/tui/` — 3,348 LOC vs 7,016 src (inventory ratio 0.48): widget behaviour only; no long-session growth test (F-20-06).
- Overall: zero performance/scale tests (F-20-12). For every High finding, the named missing test is in the finding's "Missing test" line.

## Conclusions

The substrate layer is in markedly better shape than the checklist feared: the ledger append path has **no** per-append fsync (WAL + `synchronous=NORMAL`, database.py:307-311), its per-append head lookup is index-covered (schema_sqlite.sql:76-77), the queue claim is atomic and partial-index-covered, the recursive CTE is depth-bounded (default 2 hops), the curator is budgeted and keyset-paginated, the embedder and numpy store keep blocking work off the event loop (`to_thread`), heavy optional deps are nowhere on the CLI import path (textual/torch/qdrant/psycopg all lazy), the SQLite schema indexes cover essentially every hot WHERE (verified table-by-table against the queries), and the gatherer/budget pair is pure, deterministic, and O(n log n). Async hygiene holds across every path traced: no `requests`, no sync sqlite in `async def`, zstd compression stays inside the CAS write path off the loop.

The real cost centre is the **event-sourced state machine's read side**: because every surface derives state by full replay and the cold lake filters sessions after fetching, per-turn and per-boot costs grow linearly with total history on exactly the paths users wait for — boot (`paa chat`), each chat message (full lineage re-fold + unbounded channel scan), and recall (scan-per-token). Three of these (F-20-01, F-20-02, F-20-03) are High and share one root-cause class: state is re-derived from genesis at every touch, while the mitigation machinery (snapshots, head projections, session summary rows) already exists but is un-wired. The invariant the skill protects — "boot and recovery time must not grow linearly with total history without mitigation" — is currently violated, and the same violation pattern has propagated to the per-turn path.

Secondary growth problems are real but slower: vector orphans (F-20-05) undermine the numpy backend's own scale ceiling, stranded `processing` signals (F-20-07) silently lose intake work after any crash, and the TUI stream's per-flush O(n) (F-20-06) only bites long sessions. The testing gap (F-20-12) is the common enabler: the repo's gates (ruff/mypy/pytest at zero findings) verify correctness superbly and cost not at all.

## Unresolved concerns

1. **Cross-agent:** F-20-03 overlaps agent-04's F-04-01 (permanently-open audit lineages) and F-04-03 (boot verify/replay). My added evidence: the double read at recovery.py:1488+1530, the never-called `save_snapshot`, and the fact that four interactive CLI entry points (cli/chat.py:287, cli/acp.py:120/296, cli/skills.py:79, cli/mcp.py:141) run the sweep at every start. The orchestrator should merge these into one remediation workstream.
2. **Correctness edge in the sweep window (not judged here):** `open_correlations(limit=1000)` orders by `updated_at ASC` (src/paa/ledger/store.py:429-486). With >1000 never-terminal audit lineages (every chat session ever, per F-20-03's root cause), a genuinely resumable task lineage with a recent `updated_at` can fall outside the first 1000 rows and never be recovered. This is agent-04's domain; I flag it because my growth findings are what push a deployment into this regime.
3. **Qdrant/Kuzu parity:** I did not audit `qdrant_backend.py`/`kuzu_backend.py` internals (agents 10/11 own them). F-20-05's `retain_only` gap applies to Qdrant too (no such method exists there); whether Qdrant has an independent orphan-cleaning path should be confirmed by agent-10.
4. **Cold-lake retention policy:** processed signals retained forever is stated as the lake's contract (signals.py:3-6), but no archive/prune tier exists anywhere; whether that is a deliberate parked roadmap item (ADR-0026 territory) or a gap should be adjudicated against agent-12's findings. My F-20-09 covers only the un-purged `done` queue rows and the never-called `vacuum()`.
5. **Wall-clock judgement calls:** I deliberately did not report micro-costs that are theoretical at single-user scale (e.g. per-event savepoints in `append`, gatherer sort, `CharEstimator` on every candidate, CTE path materialisation at depth 2). If the orchestrator wants these recorded for a future multi-user story, they are all visible in the traced paths above.
