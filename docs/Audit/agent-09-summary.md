# Agent 09 Audit Summary — Relational Storage: SQLite, PostgreSQL, Migrations & Parity

**Full report:** `agents/agent-09-relational.md` (33,601 bytes) · **Skill:** `skills/agent-09-relational/SKILL.md`

## Scope
Audit the relational layer: schema parity, migrations, transactions, locking, connection handling, dialect seams, and fallback-vs-server behavioral equivalence.

## Assigned primary scope
- src/paa/storage/relational/
- tests/storage/
- deploy/postgres/

## Files reviewed (report lists ~48 referenced entries; exact list in full report)

## Findings summary
**Total: 10** — Medium: 4, High: 2, Low: 2, Nit: 1, Improvement: 1

## Key findings
- **F-09-01** — `search_facts_by_text` concatenates TEXT with UUID — the memory text-search always fails on PostgreSQL
- **F-09-02** — Queue claim/nack exclusivity is a SQLite-only property — double delivery on PostgreSQL
- **F-09-03** — `SqliteDistributedLock` compares a TIMESTAMPTZ `datetime` to an ISO string — `TypeError` on every acquire on PostgreSQL
- **F-09-04** — Non-finite floats: `dumps` emits invalid JSON, and only SQLite refuses it — acceptance diverges per substrate
- **F-09-05** — A corrupt `attributes` blob still wedges the v6 migration forever on SQLite (acknowledged residual), and the same class wedges v5
- **F-09-06** — v6 FTS trigger swap + backfill leaves stale token postings in the contentless FTS index on migrated SQLite databases
- **F-09-07** — Concurrent start-up on SQLite is bounded by `busy_timeout`, not by a migration lock — the second process can fail its start-up where PostgreSQL waits
- **F-09-08** — `_reader()` finally block can raise `AttributeError` when `close()` races an in-flight read
- **F-09-09** — `dumps(default=str)` silently stringifies unserialisable values in non-hashed payloads
- **F-09-10** — The server-gated contract suite covers 2 of the runtime's relational consumers; the queue, the lock and the text search have none

## Tests inspected
- **tests/storage/test_schema_parity.py** — table/column lockstep via the shared lexer; compares sets only (order and types are *not* compared here; my mechanical diff found order identical today, and the migrations' `arrival_seq`-is-last discipline is separately pinned at test_migrations.py:839).
- **tests/storage/test_migrations.py** (SQLite, 1,591 LOC) — fresh-vs-migrated shape equality (columns in order, types, defaults, PKs, CHECKs, triggers, FKs), six-outcome refusals, partial-step repair, atomic DDL application, arrival_seq ordering/no-reuse, trace-id reformat, tier backfill, the W4-FIX-01 alias wedge, contiguous-version and gap refusals, too-old-SQLite refusal, no-driver-leak. The strongest file in the suite.
- **tests/storage/test_postgres_migrations.py** (gated, 860 LOC) — the sa...

## Conclusions
The relational layer is unusually disciplined: the parity contract is real and *measured*. My independent mechanical diff of the two DDL files found table set, column names, column order, indexes, FKs and CHECKs identical except the documented, deliberately-listed asymmetries (FTS5↔pg_trgm, `json_valid` CHECKs SQLite-only per ADR-0025 §4, arrival_seq rowid-trigger↔identity, boolean INTEGER↔SMALLINT, identity flavors for `sequence_id`/`arrival_seq`). The migration machinery matches its ADR's claims on both engines, including concurrent start-up on the server and the guard-on-effect discipline. The LIKE/ADR-0023 contract is honoured at every user-text call site, and no SQL-injection surface exists: interpolations are dialect constants, column constants and count-derived placeholder lists.

What the layer does not do is *finish* the parity job at the consumers. Three of the four highest-severity findings are the same species: code written against the SQLite substrate's extra guarantees (single writer, TEXT affinity, always-ISO strings) that the PostgreSQL path accepts silently and then breaks — `COALESCE(text, uuid)` (F-09-01), the claim/nack exclusivity (F-09-02), the datetime-vs-string lock comparison (F-09-03). The contract suite that exists to catch exactly this stopped at the ledger and entity resolution. The NaN finding (F-09-04) is the mirror image: a documented schema asymmetry (`json_valid`) that makes acceptance substrate-dependent — for that one the fix belongs in the...
