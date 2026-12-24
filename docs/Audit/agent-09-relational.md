# Agent 09 — Relational Storage: SQLite, PostgreSQL, Migrations & Parity

## Scope assigned

- `src/paa/storage/relational/` (all 12 files: two backends, dialect seam, errors, connection contract, LIKE helper, schema parser, migrations, both `.sql` schema files)
- `tests/storage/` (24 test files + conftest)
- `deploy/postgres/`
- Plus the required reading: `docs/adr/0025-postgres-dialect-seam.md`, `docs/adr/0023-like-pattern-escaping.md`, `docs/backend/`, `docs/data/` — and, as the wave-1 cross-reference demands, the ledger store (`src/paa/ledger/store.py`, `events.py`) and the consumers that exercise the substrate seam (queue, cold-lake signals, memory facts).

## Files actually reviewed (exact list, with LOC)

Primary scope — read in full unless noted:

| File | LOC |
|---|---|
| src/paa/storage/relational/database.py | 681 |
| src/paa/storage/relational/postgres.py | 981 |
| src/paa/storage/relational/migrations.py | 2,381 |
| src/paa/storage/relational/schema_parser.py | 740 |
| src/paa/storage/relational/dialect.py | 583 |
| src/paa/storage/relational/connection.py | 322 |
| src/paa/storage/relational/errors.py | 182 |
| src/paa/storage/relational/like.py | 227 |
| src/paa/storage/relational/base.py | 89 |
| src/paa/storage/relational/__init__.py | 130 |
| src/paa/storage/relational/schema_sqlite.sql | 684 |
| src/paa/storage/relational/schema_postgres.sql | 611 |
| deploy/postgres/initdb/01-extensions.sql | 8 |

Supporting files (read in full or the sections that touch the substrate):

| File | LOC | Note |
|---|---|---|
| src/paa/storage/queue/sqlite_backend.py | 518 | full |
| src/paa/storage/queue/__init__.py | 94 | full |
| src/paa/storage/coldlake/signals.py | 471 | insert/claim/status paths |
| src/paa/ledger/store.py | 508 | full |
| src/paa/ledger/events.py | 512 | digest/canonical_json/payload paths |
| src/paa/memory/facts.py | 1,312 | LIKE call site, resolve_entity, query paths |
| src/paa/memory/creator.py | 2,114 | `_commit_with_retry` only |
| src/paa/agents/context_agents.py | 477 | LIKE call site |
| src/paa/skills/registry.py | 414 | LIKE call site |
| src/paa/core/types.py | 728 | `as_uuid`/`as_text` coercions |
| src/paa/runtime.py | 977 | composition root (`get_database`, no silent fallback) |
| src/paa/config.py | 1,029 | storage settings only |
| src/paa/coder/runtime_tools.py, src/paa/mcp/server.py, src/paa/chat/loop.py | 3,432 | memory-search tool callers |

Tests inspected:

| File | LOC |
|---|---|
| tests/storage/test_migrations.py | 1,591 |
| tests/storage/test_postgres_migrations.py | 860 |
| tests/storage/test_errors.py | 1,297 |
| tests/storage/test_entity_parity.py | 1,347 |
| tests/storage/test_entity_normalisation_p003.py | 922 |
| tests/storage/test_runtime_sql_matches_schema.py | 830 |
| tests/storage/test_dialect.py | 494 |
| tests/storage/test_postgres_contract.py | 291 |
| tests/storage/test_schema_parser.py | 394 |
| tests/storage/test_like.py | 396 |
| tests/storage/test_marketplace_kind_migration.py | 369 |
| tests/storage/test_tier_migration_p009.py | 912 |
| tests/storage/test_schema_parity.py | 154 |
| tests/storage/test_factory.py | 145 |
| tests/storage/conftest.py | 377 |

Docs read: `docs/adr/0025-postgres-dialect-seam.md`, `docs/adr/0023-like-pattern-escaping.md`, `docs/data/persistence-and-storage.md` (+ heads of `docs/backend/overview.md`, `docs/data/data-lifecycle.md`).

## Execution paths traced

1. **Fresh SQLite connect** → `Database.connect` (`database.py:168-220`) → `_require_supported_sqlite` (3.35 floor) → `_open` (WAL, synchronous=NORMAL, busy_timeout, foreign_keys=ON, cache_size, temp_store) → `MigrationRunner.run()` → catalog probe → FRESH → `_apply_ddl` (`BEGIN IMMEDIATE; <ddl>; COMMIT;` via `executescript`, rollback on failure, `database.py:328-360`) → version rows in a *following* transaction → read pool of 4 opened only after the schema.
2. **Upgrade path (SQLite, v1→v7)** — `MigrationRunner._run`: log-gap/refusal checks, `pending()`, per-migration transaction (steps + version row in one transaction), guarded statements with `_still_needed`, the Python backfills (`_pre_repair_corrupt_aliases`, `_backfill_entity_norm`), the v7 table rebuild, the six-outcome refusal rules (`SchemaVersionError`).
3. **PG connect** — `PostgresDatabase.connect` (`postgres.py:436-477`): pool open=False + explicit open, schema failure closes the pool; `_PostgresMigrationTransport` opens a **dedicated** autocommit connection, takes `pg_advisory_lock(classid, hashtext(current_database()))` (`postgres.py:731-748`), resolves `current_schema()`, applies the DDL in one transaction with the pg_trgm savepoint dance, renders `$schema$` as identifier (statements) or quoted literal (comparisons).
4. **Ledger append** (`src/paa/ledger/store.py:143-237`): `lock_correlation` (PG advisory xact lock per lineage / SQLite no-op under the process-wide lock) → tip read → sealed event → `SAVEPOINT ledger_append_insert` → INSERT…RETURNING → on `UniqueViolation` rollback-to-savepoint + re-read → head upsert (`ON CONFLICT DO UPDATE`).
5. **Queue claim / nack / lock acquire** on both substrates (`src/paa/storage/queue/sqlite_backend.py:207-337, 430-503`) — traced against `Database.transaction()` (BEGIN IMMEDIATE + asyncio lock) and `PostgresDatabase.transaction()` (psycopg `conn.transaction()`, READ COMMITTED, no lock).
6. **Signal ingest/claim** (`signals.py:128-254`) incl. `arrival_seq` via `dialect.arrival_seq()` and the `(channel, external_id)` partial-unique race handling.
7. **Entity resolution ladder** (`facts.py`) with the dialect seam's `entity_candidates_sql` (FTS5 phrase/grams vs pg_trgm LIKE counts), `_MAX_TERM_GRAMS` pre-refusal, NUL refusal, `MalformedDocument`/`QueryRejected` fail-closed handling.
8. **`search_facts_by_text`** (`facts.py:1311-1434`) — the statement arm with `COALESCE(e.canonical_name, f.entity_id) || …` (since CAST-fixed to `COALESCE(e.canonical_name_norm, e.canonical_name, CAST(f.entity_id AS TEXT)) || …`, each part COALESCE'd with its stored fold), traced to callers (`chat/loop.py:796`, `coder/runtime_tools.py:855`, `mcp/server.py:921`, `api/app.py:397-398`, `cli/main.py:1531-1544`).
9. **Error translation** both directions (`connection.py:233-302`, `postgres.py:252-334`), contention pattern, malformed-JSON mapping, translation idempotence, driver-boundary narrowing.
10. **`_qmark_to_pyformat`** (`src/paa/storage/relational/postgres.py:875-980`) against every statement shape the repositories and schema files contain (quotes, comments, `%` doubling, documented blind spots).
11. **LIKE escaping** at every call site: `rg LIKE` across `src/` — three user-text sites (facts.py:1390/1425, context_agents.py:179-196, src/paa/skills/registry.py:300-303) all build patterns via `like_pattern` and SQL via `like_predicate`/`like_count_expression` with `ESCAPE '\'` derived from one constant; remaining LIKEs are static catalog patterns (`database.py:575`, `migrations.py:288,1232,1256,1281,1574,1633`, `JSONB_DEFAULT_PATTERN` bound as a parameter). ADR-0023 is implemented as specified.
12. **Injection surface**: f-string SQL across `src/paa` — interpolations are dialect constants (`arrival_seq()`), module-constant column names, and placeholder strings built from counts (`",".join("?"*len(ids))`); all user text is bound. Migration SQL interpolates only the step's own table/column constants and the schema rendered through `_quote_identifier`/`_quote_literal`. No injection surface found.

**Mechanical schema diff** (scripted with the shipped `schema_parser.py` lexer; every difference judged):

- Tables: 25 in both, identical sets; SQLite additionally declares the FTS5 virtual table `hot_serving_entity_fts` (PG uses `idx_hot_entity_trgm_*` GIN instead) — documented ADR-0025 §8 / schema_postgres.sql:32-35,216-223.
- Columns: identical names **and order** in all 25 tables (order verified pairwise).
- Type map, each difference judged: `TEXT↔UUID` (ids), `TEXT↔TIMESTAMPTZ` (timestamps), `REAL↔DOUBLE PRECISION`, booleans `INTEGER 0/1 ↔ SMALLINT 0/1` (both engines return Python ints; `CHECK (x IN (0,1))` on both), counters `INTEGER↔BIGINT`, `system_state_ledger.sequence_id AUTOINCREMENT ↔ GENERATED BY DEFAULT AS IDENTITY` (explicit-insert semantics preserved for recovery replay), `arrival_seq … DEFAULT 0 + rowid-capture trigger ↔ GENERATED ALWAYS AS IDENTITY` (ADR-0025 §7).
- CHECK constraints: every constraint identical except the 20 `CHECK (json_valid(…))` constraints that exist only on SQLite — the deliberate ADR-0025 §4 trade-off.
- Indexes: all 32 shared indexes identical (uniqueness, table, columns, `DESC`, partial `WHERE`); SQLite-only: 5 triggers (3 FTS sync + 2 arrival) + virtual table; PG-only: 2 trgm GIN indexes + `CREATE EXTENSION pg_trgm`. All documented.
- Foreign keys: identical set and `ON DELETE` actions.
- ON CONFLICT parity: `INSERT OR IGNORE` vs `ON CONFLICT (version) DO NOTHING` for version rows; `ON CONFLICT … DO UPDATE` used portably for head/snapshot/queue-lock upserts; `RETURNING` gated by the SQLite 3.35 floor (`database.py:88-107`).

## Findings

### [F-09-01] `search_facts_by_text` concatenates TEXT with UUID — the memory text-search always fails on PostgreSQL
- Severity: High
- Confidence: likely (PG type-resolution rules are unambiguous; not executed against a live server in this audit)
- Category: correctness / consistency
- Component: memory.facts → storage dialect seam
- Location: src/paa/memory/facts.py:1406-1411 (arm: `(COALESCE(e.canonical_name, f.entity_id) || ' ' || f.predicate || ' ' || f.object_value)` — since CAST-fixed to `COALESCE(e.canonical_name_norm, e.canonical_name, CAST(f.entity_id AS TEXT)) || ' ' || …`, each part COALESCE'd with its stored fold; the quote above is the audited revision's shape); callers at src/paa/chat/loop.py:811, src/paa/coder/runtime_tools.py:820, src/paa/mcp/server.py:889
- Root cause: on SQLite every column is TEXT-affine and `||` coerces, so the arm works. On PostgreSQL `f.entity_id` is `UUID` (schema_postgres.sql:231) and `e.canonical_name` is `TEXT`; `COALESCE` requires a common type and there is no implicit `uuid→text` cast (only the explicit I/O conversion cast), so planning fails with `COALESCE types text and uuid cannot be matched` (SQLSTATE 42804). 42804 is not in `_POSTGRES_UNDEFINED` (`postgres.py:162-169`) nor in the retryable/malformed sets, so the failure arrives as a generic `StorageError` — not even a `QueryRejected` the fail-closed handler would catch.
- Trigger: any call of the memory text search on the server substrate — MCP `memory_search`, chat recall probes, `paa memory search`, the API. Every call, not an edge case.
- Expected: the same literal-substring search on both substrates (ADR-0025's "same logical behavior on both backends").
- Actual: on SQLite it answers; on PostgreSQL the statement never plans and the tool call errors out.
- Impact: a core recall workflow is broken on the entire Docker/server topology; the failure is unclassified so it surfaces as an infrastructure fault in the tool result instead of a graceful empty result.
- Recommended fix: coerce the UUID arm to text (`f.entity_id::text`) through the dialect seam (a `cast_text()`/`coalesce_text()` member), not a branch at the call site; SQLite accepts `CAST(x AS TEXT)` too, so one portable spelling suffices.
- Missing test: a `tests/storage/test_postgres_contract.py` case that writes a fact and asserts `search_facts_by_text` returns it on the live server — the current contract file covers `resolve_entity` but never this method.

### [F-09-02] Queue claim/nack exclusivity is a SQLite-only property — double delivery on PostgreSQL
- Severity: High
- Confidence: likely
- Category: correctness / consistency
- Component: storage.queue (SqliteMessageQueue over RelationalBackend)
- Location: src/paa/storage/queue/sqlite_backend.py:236-244 (`claim`: `_SELECT_READY_SQL` then unconditional `_MARK_CLAIMED_SQL`), :67-74 (no `FOR UPDATE`/`SKIP LOCKED` anywhere in `src/paa`), :76-80 (no `AND status='ready'` guard), :285-314 (`nack` read-modify-write)
- Root cause: the atomicity argument ("``Database.transaction`` holds an in-process asyncio lock *and* opens ``BEGIN IMMEDIATE``", src/paa/storage/queue/sqlite_backend.py:221-227) holds only for the SQLite backend. `PostgresDatabase.transaction()` (`postgres.py:522-555`) is an ordinary READ COMMITTED transaction with no row locks. Two consumers both SELECT the same `ready` rows; consumer B's `UPDATE … WHERE id = ?` re-evaluates only the id predicate after A commits and overwrites `claimed_by` — both consumers get the message. The same shape lets two concurrent `nack`s both read `attempts=n` and grant a retry past the ceiling the docstring at :285-291 claims is impossible.
- Trigger: `backend_relational=postgres` + `backend_queue=sqlite` — a configuration nothing prevents (`get_queue` accepts any `RelationalBackend`, `src/paa/storage/queue/__init__.py:59-76`) and that schema_postgres.sql:502-505 explicitly provisions ("These tables remain defined so that the SQLite-compatible durable queue can also run against PostgreSQL").
- Expected: "two consumers racing on the same stream can never both be handed the same message" (module contract, src/paa/storage/queue/sqlite_backend.py:10-16).
- Actual: guaranteed only on the laptop substrate; on the server it duplicates delivery exactly under load.
- Impact: duplicated work, double-counted attempts, premature dead-lettering; the ledger idempotency mitigation (:261-266) suppresses duplicate *effects*, not the duplicate execution.
- Recommended fix: `SELECT … FOR UPDATE SKIP LOCKED` on the server half (dialect seam), or dialect-neutrally make `_MARK_CLAIMED_SQL` conditional (`AND status='ready'`) and re-check rowcount per row; give `nack` an atomic `attempts = attempts + 1` with a status guard.
- Missing test: a server-gated contract test firing two concurrent `claim()` calls against a `PostgresDatabase` and asserting disjoint message sets.

### [F-09-03] `SqliteDistributedLock` compares a TIMESTAMPTZ `datetime` to an ISO string — `TypeError` on every acquire on PostgreSQL
- Severity: Medium
- Confidence: confirmed (psycopg returns `datetime` for `timestamptz`)
- Category: correctness / consistency
- Component: storage.queue (SqliteDistributedLock over RelationalBackend)
- Location: src/paa/storage/queue/sqlite_backend.py:457 (`row["expires_at"] > now_iso`) and :501 (`row["expires_at"] <= to_iso(utc_now())`)
- Root cause: on PostgreSQL `queue_locks.expires_at` is `TIMESTAMPTZ` (schema_postgres.sql:541) and psycopg returns a `datetime`; `now_iso` is a `str`. `datetime > str` raises `TypeError`. Server-side SQL comparisons (`refresh` :491, the `_ACQUIRE_LOCK_SQL` upsert) are fine — the break is in Python, after the row is read.
- Trigger: first `acquire()` of the durable lock on the server substrate (same supported configuration as F-09-02).
- Expected: lock acquire returns a bool on both substrates.
- Actual: `TypeError` — loud, but the lock facility is dead on the server topology.
- Impact: anything relying on `get_lock()` with the sqlite lock backend cannot run against PostgreSQL.
- Recommended fix: read the column through `from_iso` (database.py:60-74) before comparing, or compare inside the SQL that already runs.
- Missing test: any test exercising `SqliteDistributedLock` against a `PostgresDatabase` (none exists).

### [F-09-04] Non-finite floats: `dumps` emits invalid JSON, and only SQLite refuses it — acceptance diverges per substrate
- Severity: Medium
- Confidence: confirmed (verified locally: `json.dumps({'x': float('nan')})` → `{"x":NaN}`; `json_valid('{"a":NaN}')` → 0)
- Category: consistency
- Component: storage.relational (shared serializer) + schema parity
- Location: src/paa/storage/relational/database.py:657-659 (`dumps`, implicit `allow_nan=True`); schema_sqlite.sql:71,154,572 etc. (20 `json_valid` CHECKs) vs schema_postgres.sql (none — documented ADR-0025 §4)
- Root cause: the shared `dumps` serialises `float('nan')`/`inf` as `NaN`/`Infinity` — not RFC JSON. On SQLite the `ck_ledger_payload_json` / `ck_queue_payload_json` / `ck_signal_json` CHECKs reject the row (the append fails with `CheckViolation`); on PostgreSQL, which deliberately has no JSON validity CHECK, the same bytes are stored. This is the substrate layer's role in the wave-1 (agent-03) NaN-payload divergence: the divergence is not in the writer — `dumps` and the digest's `canonical_json` (`src/paa/ledger/events.py:41-48`, same implicit `allow_nan`) produce identical bytes on both engines, and `json.loads` accepts them back, so the hash chain stays verifiable on PG — it is in the **schema**: the same event is *accepted* by one substrate and *refused* by the other.
- Trigger: any payload (ledger event, queue message, signal, telemetry blob) containing a non-finite float.
- Expected: identical acceptance on both substrates.
- Actual: SQLite refuses the write (event lost, append raises); PostgreSQL stores it (and reads it back as a NaN float the hash chain tolerates).
- Impact: a data-dependent hard failure on the laptop substrate that silently succeeds on the server — the inverse of the usual divergence, invisible to a one-substrate suite.
- Recommended fix: decide the policy once — reject non-finite floats at the serialization boundary (`allow_nan=False` in `dumps`, same guard in `canonical_json`) so both substrates refuse the same payload, or normalise them to `null` in both. Fix the serializer, not the schema, so it is dialect-neutral.
- Missing test: a round-trip test appending an event with a NaN payload asserting the same outcome on both substrates.

### [F-09-05] A corrupt `attributes` blob still wedges the v6 migration forever on SQLite (acknowledged residual), and the same class wedges v5
- Severity: Medium
- Confidence: confirmed (SQLite ADD COLUMN re-validation verified empirically on SQLite 3.53: a nullable `ADD COLUMN` on a STRICT table fails with "CHECK constraint failed" when any existing row violates a CHECK)
- Category: correctness / reliability
- Component: storage.relational.migrations
- Location: src/paa/storage/relational/migrations.py:2079-2081 (residual named in code: "The ``attributes`` CHECK (``ck_entity_attrs_json``) … wedges identically and is a recorded residual out of scope of this step until investigated — this repair covers ``aliases`` only"); steps at :1797-1834, :1837-1880; schema_sqlite.sql:236 (`ck_entity_attrs_json`), :316 (`ck_fact_prov_json`)
- Root cause: W4-FIX-01 added `_entity_norm_pre_repair_step` to rewrite blobs failing `json_valid(aliases)` *before* the v6 `ADD COLUMN`s, because SQLite re-validates every CHECK over existing rows during `ALTER TABLE … ADD COLUMN` on a STRICT table. The repair covers `aliases` only. A row whose `attributes` — or whose `provenance` on `hot_serving_active_facts` in v5's tier step (which adds a NOT NULL DEFAULT column and rewrites that table, migrations.py:996-1001) — bypassed the CHECK (`PRAGMA ignore_check_constraints`, an external editor, a restored dump) fails re-validation; the single migration transaction rolls back; every subsequent start fails identically — the database is pinned one version below the build and the runtime refuses to boot on it.
- Trigger: a corrupt JSON blob on the remaining CHECK-covered columns of tables v5/v6 alter. Narrow (normal writes cannot create such a row) but unrecoverable when it happens.
- Expected: either the migration repairs every blob its ALTERs re-validate, or the refusal names the offending row/column so the operator can fix it.
- Actual: a bare "CHECK constraint failed" inside `StorageError("schema migration to version N failed")` (migrations.py:2688-2692) — no column, no row id.
- Impact: a permanently unstartable runtime on an unrepaired corrupt row; the code itself concedes the gap.
- Recommended fix: extend the pre-repair pattern to `attributes` (v6) and `provenance`/`telemetry`/`metadata` (v5) with the same guard-on-effect shape, or catch and re-raise a `SchemaVersionError` naming the table, column and first offending row id.
- Missing test: the existing W4-FIX-01 test pins `aliases`; the missing twin pins `attributes` — write a corrupt blob behind `PRAGMA ignore_check_constraints`, run v6, assert the migration completes (it currently cannot).

### [F-09-06] v6 FTS trigger swap + backfill leaves stale token postings in the contentless FTS index on migrated SQLite databases
- Severity: Low
- Confidence: likely
- Category: correctness
- Component: storage.relational.migrations (SQLite FTS5 half)
- Location: src/paa/storage/relational/migrations.py:1203-1216 (docstring: "each backfilled row's ``UPDATE`` fires these triggers and the index is rebuilt row by row"), :1276-1305 (update trigger's 'delete' command passes `old.canonical_name_norm`/`old.aliases_norm`), schema_sqlite.sql:244-245 (FTS5 table is `content=''`, contentless)
- Root cause: on a database upgraded v5→v6, rows written before the swap were indexed by the *raw* `canonical_name`/`aliases` (v5 triggers). The backfill's `UPDATE` fires the new update trigger, whose 'delete' command supplies the row's `old.*_norm` values — still `NULL` at that moment for exactly those rows. A contentless FTS5 'delete' removes only the tokens of the values supplied; with NULL it removes nothing, silently. The pre-swap postings for that rowid are never removed, so "rebuilt row by row" is accurate only for the insert half. The index cannot be repaired afterwards: a contentless table supports no `rebuild`.
- Trigger: any entity row that existed before v6 whose raw text differs from its folded text beyond ASCII case (FTS5's simple fold makes raw/folded token sets coincide for ASCII; the residual population is characters whose Python fold differs from the simple fold, e.g. `İ`).
- Expected: MATCH returns only rows whose indexed text is the row's stored-normalised text.
- Actual: migrated databases can return a rowid for a token the row no longer contains (a superset ghost); the join and the Python gate re-score it, so no wrong resolution is produced — extra candidates and a slowly growing stale posting set.
- Impact: bounded; superset-direction only, and the gate is the check.
- Recommended fix: in the backfill, delete the FTS entry with the *raw* values before updating the norms (one extra DELETE per row in the same transaction), or document the ghost postings as part of ADR-0029's recorded superset limitation.
- Missing test: a migration test that inserts an entity with a fold-divergent raw name at v5, migrates, and asserts `hot_serving_entity_fts` returns no rowid for the raw token.

### [F-09-07] Concurrent start-up on SQLite is bounded by `busy_timeout`, not by a migration lock — the second process can fail its start-up where PostgreSQL waits
- Severity: Low
- Confidence: likely
- Category: reliability / consistency
- Component: storage.relational (SQLite migration transport)
- Location: src/paa/storage/relational/database.py:622-637 (`_SqliteMigrationTransport.aclose` docstring: "SQLite already does, by waiting"), database.py:130,275 (busy_timeout 10s default; src/paa/config.py:151), migrations.py:156-157 ("On SQLite no lock is needed: every write the runtime opens is an exclusive one")
- Root cause: PostgreSQL serialises migrations with a session advisory lock that waits indefinitely (`postgres.py:731-748`); SQLite relies on `BEGIN IMMEDIATE` + `busy_timeout` (10s default). The v6 backfill is a row-by-row Python loop with per-row UPDATEs that re-fire FTS triggers; a corpus large enough to run longer than the busy timeout means a second process starting at the same moment fails its connect with `SerializationFailure` ("write contention") rather than waiting. The docstring's claim holds only within the 10-second window.
- Trigger: two processes starting simultaneously against one SQLite file during a long migration.
- Expected: the second process waits and then converges, as on the server.
- Actual: wait bounded by `busy_timeout`; on expiry the start-up fails with a retryable-but-unhandled contention error (`connect()` has no retry, database.py:168-220).
- Impact: operational only, self-healing on the next start; nothing is corrupted (guards are on effects).
- Recommended fix: raise the busy timeout for the migration transaction (per-connection `PRAGMA busy_timeout` for the migration connection's lifetime), or hold the process-wide write lock around `MigrationRunner.run()`.
- Missing test: `tests/storage/test_postgres_migrations.py:744-797` proves the PG case; the SQLite twin (two `Database`s connecting concurrently mid-migration) does not exist.

### [F-09-08] `_reader()` finally block can raise `AttributeError` when `close()` races an in-flight read
- Severity: Nit
- Confidence: confirmed by code reading
- Category: robustness
- Component: storage.relational.database
- Location: src/paa/storage/relational/database.py:551-559 (`_reader` finally: `self._read_pool.put_nowait(conn)`) vs :222-231 (`close()` sets `self._read_pool = None`)
- Root cause: `close()` clears the pool while a borrowed reader may still be returning it; the finally then dereferences `None`.
- Trigger: shutdown while a fetch is in flight (cancellation storm, task teardown order).
- Expected: teardown never raises over the caller's error.
- Actual: `AttributeError` from the finally, masking whatever the body raised.
- Impact: cosmetic except during failure storms, where it can hide the real fault.
- Recommended fix: capture the queue in a local before the `try`, or guard `if self._read_pool is not None`.
- Missing test: not warranted for a Nit.

### [F-09-09] `dumps(default=str)` silently stringifies unserialisable values in non-hashed payloads
- Severity: Improvement
- Confidence: confirmed
- Category: robustness
- Component: storage.relational.database
- Location: src/paa/storage/relational/database.py:657-659 (`dumps`), contrast src/paa/ledger/events.py:63-66 (`_json_fallback` refuses unknown types loudly)
- Root cause: the ledger's digest path refuses a non-JSON-native payload value with `TypeError`; every other `dumps` call site (queue payloads, telemetry, `aliases`, snapshot projections) falls back to `str(value)` — a datetime becomes `"2026-02-13 10:15:30.123456+00:00"` (space-separated, non-ISO), a custom object becomes its str. Same bytes on both engines (no parity divergence), but a type bug in a payload is laundered into plausible-looking text instead of raised.
- Trigger: any non-JSON-native value reaching a non-hashed payload.
- Expected: the strict policy the ledger path already uses.
- Actual: `default=str` quietly.
- Recommended fix: mirror `events._json_fallback` (UUID/datetime handled, everything else raised) in `dumps`; let callers that genuinely want `str` ask for it.
- Missing test: a dumps round-trip asserting a datetime lands as ISO text (it currently lands as `str(datetime)`).

### [F-09-10] The server-gated contract suite covers 2 of the runtime's relational consumers; the queue, the lock and the text search have none
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: tests/storage
- Location: tests/storage/test_postgres_contract.py:121-291 (covers `LedgerStore` and `FactRepository` only); tests/storage/conftest.py:43-79 (the `postgres_dsn`/`postgres` fixtures exist and are reusable)
- Root cause: the only suite that can see cross-substrate divergence is gated on `PAA_TEST_POSTGRES_DSN` — correctly — but its coverage stopped at the ledger and entity resolution. Findings F-09-01/02/03 all live in code the gated suite never touches and the SQLite-only suite cannot falsify.
- Trigger: any change to queue/lock/text-search SQL.
- Expected: each consumer of `RelationalBackend` has at least one server-gated parity case (the pattern the contract file itself establishes and documents at :54-80).
- Actual: `SqliteMessageQueue`, `SqliteDistributedLock`, `SignalRepository` and `search_facts_by_text` have zero server-substrate tests.
- Impact: exactly the failure mode the contract suite was built to prevent (its own docstring names it: "a postgres-gated test that never runs is a contract nobody checks", :222-225).
- Recommended fix: add contract cases for the queue claim race (F-09-02), the lock (F-09-03) and the text search (F-09-01); run the gated module in the deployment CI where a server exists.
- Missing test: the three named above.

## Tests inspected

- **tests/storage/test_schema_parity.py** — table/column lockstep via the shared lexer; compares sets only (order and types are *not* compared here; my mechanical diff found order identical today, and the migrations' `arrival_seq`-is-last discipline is separately pinned at test_migrations.py:839).
- **tests/storage/test_migrations.py** (SQLite, 1,591 LOC) — fresh-vs-migrated shape equality (columns in order, types, defaults, PKs, CHECKs, triggers, FKs), six-outcome refusals, partial-step repair, atomic DDL application, arrival_seq ordering/no-reuse, trace-id reformat, tier backfill, the W4-FIX-01 alias wedge, contiguous-version and gap refusals, too-old-SQLite refusal, no-driver-leak. The strongest file in the suite.
- **tests/storage/test_postgres_migrations.py** (gated, 860 LOC) — the same invariants against a live server, including the two concurrent-migration tests and the decoy-schema guard test (744-860) — the strongest evidence the advisory-lock design works.
- **tests/storage/test_postgres_contract.py** (gated) — error-vocabulary narrowing, NUL-in-term, corrupt-row fail-closed with a positive control, idempotency suppression, identifier shape. Scope gap recorded as F-09-10.
- **tests/storage/test_errors.py** (1,297 LOC) — translation tables, contention wording shapes, malformed-JSON parity, placeholder-count classification, boundary narrowness on both sides, `_qmark_to_pyformat` cases.
- **tests/storage/test_runtime_sql_matches_schema.py** — the runtime's own INSERT/UPDATE/DELETE/SELECT columns checked against the parsed schema, skips-with-reasons; a real guard against the *column* class of F-09-01 (though not its *type* class — every column the COALESCE names exists).
- **tests/storage/test_entity_parity.py / test_entity_normalisation_p003.py / test_like.py / test_dialect.py / test_schema_parser.py / test_factory.py / test_tier_migration_p009.py / test_marketplace_kind_migration.py** — the seam, the fold, the parity corpus, the LIKE policy, parser refusal rules, factory laziness, tier and marketplace migrations.
- Tests exercise real implementations: real SQLite files (tmp_path), real psycopg against a created-and-dropped database when gated; only the exception-translation table tests are synthetic. The gaps are coverage of consumers, not faking.

## Conclusions

The relational layer is unusually disciplined: the parity contract is real and *measured*. My independent mechanical diff of the two DDL files found table set, column names, column order, indexes, FKs and CHECKs identical except the documented, deliberately-listed asymmetries (FTS5↔pg_trgm, `json_valid` CHECKs SQLite-only per ADR-0025 §4, arrival_seq rowid-trigger↔identity, boolean INTEGER↔SMALLINT, identity flavors for `sequence_id`/`arrival_seq`). The migration machinery matches its ADR's claims on both engines, including concurrent start-up on the server and the guard-on-effect discipline. The LIKE/ADR-0023 contract is honoured at every user-text call site, and no SQL-injection surface exists: interpolations are dialect constants, column constants and count-derived placeholder lists.

What the layer does not do is *finish* the parity job at the consumers. Three of the four highest-severity findings are the same species: code written against the SQLite substrate's extra guarantees (single writer, TEXT affinity, always-ISO strings) that the PostgreSQL path accepts silently and then breaks — `COALESCE(text, uuid)` (F-09-01), the claim/nack exclusivity (F-09-02), the datetime-vs-string lock comparison (F-09-03). The contract suite that exists to catch exactly this stopped at the ledger and entity resolution. The NaN finding (F-09-04) is the mirror image: a documented schema asymmetry (`json_valid`) that makes acceptance substrate-dependent — for that one the fix belongs in the shared serializer, which is where the wave-1 cross-reference lands.

## Unresolved concerns

1. **F-09-01's SQLSTATE classification** — PostgreSQL could not be executed in this audit. If the COALESCE mismatch arrives as 42804 (as expected), it is an unclassified `StorageError`; if it surfaces as a psycopg client-side error instead, the classification changes but the breakage does not. Needs a one-line check against a live server.
2. **Reachability policy for F-09-02/03** — the durable queue + distributed lock over PostgreSQL is provisioned by `schema_postgres.sql` and accepted by `get_queue()`, but the deployment docs steer the server topology to Redis. If the intended answer is "never run the sqlite queue on the server", a guard in `get_queue` (refuse or warn on `backend_queue == "sqlite"` + `backend_relational == "postgres"`) is cheaper than fixing the concurrency. That is an orchestrator-level call (cross-module with config/policy).
3. **`search_path` coupling (PG)** — the runtime's repository SQL uses unqualified names, resolving through each pooled connection's search_path, while the migration runner pins the schema on its dedicated connection. Both use the same DSN, so they agree today; a DSN that omits `options=-csearch_path=…` while the role's default schema differs would split them. Traced the agreement but could not test role-default drift.
4. **FTS ghost postings magnitude (F-09-06)** — bounded to migrated databases and fold-divergent text; not measured on a real corpus. The ADR-0029 W3 track ("candidate set is a proven superset") would absorb it if it lands.
5. **Corrupt-blob wedge surface beyond v5/v6 (F-09-05's sibling)** — any future migration that adds a column with a default to a STRICT table re-validates that table's `json_valid` CHECKs; the repair pattern exists but is not generalised. Flagged for the migration playbook rather than as a defect today.
