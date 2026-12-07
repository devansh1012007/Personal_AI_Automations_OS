---
name: paa-relational-schema
description: Use when changing a relational schema, migration, SQL query, or storage backend in this repository - especially when user text reaches a LIKE pattern or a LIMIT follows a non-unique ORDER BY.
---

# Relational storage changes

## The parity lock

`storage/relational/schema_sqlite.sql` and `schema_postgres.sql` must stay table- and
column-identical; only types differ (UUID/JSONB/TIMESTAMPTZ vs TEXT/INTEGER).
`tests/storage/test_schema_parity.py` parses both with a small DDL lexer and fails the
build on any divergence. **If you add a column, add it to both files** - and to the
migration path, with its tests on both substrates.

The substrates are interchangeable only through the dialect seam (ADR-0025). The
factories degrade, they never raise: an unavailable server falls back to the embedded
default (see `runtime.py::_try_vector` / `_try_graph` / `_try_queue`).

## LIKE: one helper, no exceptions

Every `LIKE` pattern that interpolates text comes from
`storage/relational/like.py`: `like_pattern(term)`, `like_predicate(*columns)`, and
`escape_like` underneath. Never an f-string at the call site.

Three facts are stated once there:

- SQLite's `LIKE` has **no default escape character**; PostgreSQL's defaults to a
  backslash. The SQL must declare `ESCAPE '\'`, and the helper derives the clause from
  the same constant so they cannot drift.
- A **NUL truncates the pattern** - it is not a metacharacter, it is the end of the
  string. The policy is the caller's: `memory/facts.py` refuses it (the term is a
  model-supplied tool argument, so the refusal returns as an error value); internal
  recall paths drop it and continue.
- A term with **nothing to search for** is refused, not compiled: `%%` matches every row,
  and no pattern matches nothing.

ADR-0023 has the full reasoning. Escaping losslessness is a Hypothesis property in
`tests/storage/test_like.py`; extend it rather than writing examples.

## LIMIT needs a total order

`ORDER BY` on a non-unique column leaves the cut to an order SQL does not define.
Add a unique secondary key (`f.id`). SQLite happens to be deterministic for a fixed
plan, but that is an implementation detail and PostgreSQL promises nothing about ties.

## Migrations

- Versioned, forward-only, applied on open; keep both dialect renderings working.
- A schema-scoped guard renders through `_render_comparison` - write the placeholder
  unquoted (`table_schema = $schema$`), the renderer supplies the quotes. Writing
  `'$schema$'` yourself produces `''public''` and breaks the whole PostgreSQL chain.
- Test a migration from an old shape forward, not only on a fresh database.
- PostgreSQL tests are marked `requires_postgres` and skip without
  `PAA_TEST_POSTGRES_DSN`; the DSN names a server and the test creates/drops its own
  database.

Also update `docs/modules/storage.md` and the relevant ADR when the change is a
decision, not just a column.
