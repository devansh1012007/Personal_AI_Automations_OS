# Agent 11 Audit Summary — Graph Store, Provenance Traversal & Backend Parity

**Full report:** `agents/agent-11-graph.md` (36,732 bytes) · **Skill:** `skills/agent-11-graph/SKILL.md`

## Scope
Audit KuzuDB vs SQLite-recursive-CTE parity, node/edge consistency, orphaned edges, traversal cycles, recursion limits, and provenance integrity.

## Assigned primary scope
- src/paa/storage/graph/
- tests/storage/ (graph tests)
- tests/memory/ (provenance tests)

## Files reviewed (report lists ~29 referenced entries; exact list in full report)

## Findings summary
**Total: 12** — Medium: 4, Low: 4, Nit: 2, High: 1, Roadmap gap: 1

## Key findings
- **F-11-01** — Planner's graph tier traverses from fact ids, never entity ids — the traversal can never return a path
- **F-11-02** — No production path writes edges — the RFC §7.3 provenance graph is unwired, and edge writes would have no ledger event
- **F-11-03** — Curator prunes edges directly in SQL, bypassing `GraphStore.prune_edges` — the kuzu projection is never pruned or reconciled
- **F-11-04** — Kuzu `upsert_edge` merge key ignores `valid_from` — edge multiplicity and identity diverge from the SQLite backend
- **F-11-05** — SQLite graph backend's multi-hop CTE is untested on the PostgreSQL substrate; uuid/text parameter typing inside the recursive CTE is unverified
- **F-11-06** — Kuzu traverse materialises every engine walk before the simple-path filter — depth is bounded, width is not; no query timeout
- **F-11-07** — Orphaned-edge behavior diverges between backends: SQLite `neighbors` silently drops them, SQLite `traverse` raises, kuzu cannot represent them
- **F-11-08** — Graph `upsert_entity` skips the facts writer's name normalisation; kuzu `upsert_entity` writes outside the durable record
- **F-11-09** — Kuzu schema has no versioning or migration path — `CREATE ... IF NOT EXISTS` only
- **F-11-10** — Dangling ADR citations in the kuzu backend (docs/adr/0001 and 0003 do not exist in the checkout)
- **F-11-11** — Parity and adversarial-case test gaps: coverage vanishes without the kuzu extra, and several parity cases have no test at all
- **F-11-12** — Runtime never calls `GraphStore.ensure_schema`, so the SQLite store's early table check is dead in production

## Tests inspected
- `tests/storage/test_graph.py` (640 LOC, read in full): the load-bearing suite — parametrised across sqlite+kuzu (`BACKENDS`, :30-39); upsert idempotence/incumbent-id/endpoint-and-type rejection (:112-173); neighbors ordering/limit/rel-type filters/unknown-entity/bad-args (:181-232); traverse max-hops, cycle termination at the ceiling, prefix semantics, weight product, payload carry, unbounded refusal, unknown start (:240-334); shortest-path hop preference, tie-break equality (`("a","b","c")` via the shared total order), budget, unreachability, zero-hop self (:342-386); delete/prune incl. strict-below-floor (:394-429); bitemporal retraction (:437-469); factory sqlite/auto (:477-495); direct cross-backend diff `test_backends_return_identical_results` (:505-543); cross-writer fold tests wit...

## Conclusions
- **Backend parity is strong where it was specified and tested.** Ordering, tie-breaking and limits live in shared helpers (`src/paa/storage/graph/base.py:275-303`) that both backends call; both materialise everything then apply `limit` in Python (no SQL/Cypher LIMIT pushdown asymmetry); cycles, self-edges, empty-graph and unknown-start behavior match, proven by the parametrised suite plus the direct equivalence test. The documented deviations (live-edge projection, post-hoc kuzu cycle filter) are real trade-offs, not defects.
- **ADR-0043, correctly read, is fully implemented on both backends.** It pins the *edge-type set* (12 = RFC §7.3's 11 + `MUTATES`), not row-count reconciliation; enforcement is T13 (`tests/test_config_settings.py:237-250`) plus per-backend validation (`src/paa/storage/graph/sqlite_backend.py:186-191`, `kuzu_backend.py:514-524`) and `ck_rel_type` CHECKs in both DDLs (`schema_sqlite.sql:359-362`, `schema_postgres.sql:311-314`). **Row-count reconciliation between the durable table and the kuzu projection does not exist anywhere** — the nearest analogue is the vector reconcile phase (`curator.py:425-455`) — which is the substance of F-11-03.
- **Provenance chains answer:** edges cannot be created without owner events *because they cannot be created at all* through the runtime (F-11-02). There is no edge `EventType`, so when the writer lands, replay parity needs an explicit event contract; the "rebuild from relational truth" claim (`schema_sqlite.sql:341-342`) is currently unfalsifiable (nothing to r...
