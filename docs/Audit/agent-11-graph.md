# Agent 11 — Graph Store, Provenance Traversal & Backend Parity

Audit of `/tmp/paa-full-audit/repo` (READ-ONLY, current checkout). Skill: `/tmp/paa-full-audit/skills/agent-11-graph/SKILL.md`.

## Scope assigned

- `src/paa/storage/graph/` (base contract, KuzuDB backend, SQLite recursive-CTE backend, factory)
- `tests/storage/` (graph tests)
- `tests/memory/` (provenance tests)
- Required docs: ADR-0043, ADR-0044, `docs/data/`
- Cross-cutting questions from the skill: backend parity (ordering, limits, ADR-0043), orphaned edges/cascade parity, cycle guards, provenance chains, node identity/ADR-0044, concurrency, deleted-node resurrection, fallback degradation for multi-hop, graph schema migration, empty-graph behavior, edge-count growth.

## Files actually reviewed (exact list, with LOC)

Read line-by-line in full:

| File | LOC |
|---|---|
| `src/paa/storage/graph/base.py` | 388 |
| `src/paa/storage/graph/kuzu_backend.py` | 599 |
| `src/paa/storage/graph/sqlite_backend.py` | 541 |
| `src/paa/storage/graph/__init__.py` | 106 |
| `src/paa/agents/context_agents.py` | 477 (sole production consumer of the graph store) |
| `tests/storage/test_graph.py` | 640 |
| `tests/storage/conftest.py` | 378 |

Read in relevant part (LOC = file total; portion read noted):

| File | LOC | Portion read |
|---|---|---|
| `src/paa/storage/relational/schema_sqlite.sql` | 684 | graph table + CHECK/UNIQUE/FK/index block (330-367) |
| `src/paa/storage/relational/schema_postgres.sql` | 611 | graph table block (285-319) |
| `src/paa/storage/relational/database.py` | 681 | connection/pragmas/write-pool (180-299) |
| `src/paa/storage/relational/dialect.py` | 584 | `fold_case` + Dialect protocol (100-182) |
| `src/paa/memory/curator.py` | 570 | phase loop, prune, orphans, vector reconcile (220-470) |
| `src/paa/memory/facts.py` | 1313 | `upsert_entity` / `_upsert_entity_on` (355-490) |
| `src/paa/runtime.py` | 978 | boot wiring (`_try_graph`, `_build_agents`, `_build_memory_creator`, 600-960) |
| `src/paa/core/types.py` | 729 | `EventType` enum (122-241), `MODALITY_PROFILES` (659-694) |
| `tests/storage/test_errors.py` | 1297 | `TestTheGraphNeighbourRead` (1180-1297) |
| `tests/storage/test_schema_parity.py` | 155 | header + lexer contract (1-50) |
| `tests/test_config_settings.py` | - | T13 edge-set pin (38-43, 237-250) |
| `docs/adr/0043-graph-edge-count-reconciliation.md` | 73 | full |
| `docs/adr/0044-stored-normalisation-closes-adr-0029.md` | 73 | full |
| `docs/data/persistence-and-storage.md` | 187 | graph + degradation sections |
| `docs/deployment/docker.md` | 1003 | `paa doctor` example (265-314) |
| `docs/adr/README.md` | 108 | index (1-60) |

Inspected by targeted search (not line-by-line): `src/paa/ledger/events.py`, `src/paa/ledger/store.py`, `tests/memory/*` (relationship/provenance greps), `tests/storage/test_postgres_contract.py` (test inventory), `pyproject.toml` (extras/markers), `src/paa/config.py` (`backend_graph` defaults).

## Execution paths traced

1. **Boot wiring**: `runtime.py:1634` `_try_graph` -> `get_graph_store` (`src/paa/storage/graph/__init__.py:63-106`): `sqlite` -> `SqliteGraphStore(db)`; `auto`/`kuzu` -> `KuzuGraphStore(settings.kuzu_path)` when `import kuzu` succeeds (`src/paa/storage/graph/__init__.py:49-60`), else log + fallback; explicit `kuzu` without the extra raises (`src/paa/storage/graph/__init__.py:98-102`). The store is passed **only** to `PlannerContextBuilder`/`WorkerContextBuilder` (`runtime.py:1493-1501`); `MemoryCreator` is built without it (`runtime.py:1880`, signature `runtime.py:1810-1818`).
2. **Read path in production**: `PlannerContextBuilder.handle` (`context_agents.py:443-478`) -> `_graph_neighbours` (`context_agents.py:412-441`) -> `GraphStore.traverse` with `max_hops=ctx.profile.graph_hops` (0/1/2/3 per `src/paa/core/types.py:907-1000`), wrapped in `try/except Exception` -> warning (`context_agents.py:438-439`). Worker builder has no graph tier.
3. **SQLite traverse**: CTE at `src/paa/storage/graph/sqlite_backend.py:338-357`. Verified parameter mapping for the 9 fixed binds + rel-type clause; two independent termination guards (`w.depth < hops` and `instr(w.node_path, SEP||to||SEP) = 0`, `_SEP = \x1f` cannot occur in uuid hex); paths rehydrated via two chunked `IN (...)` lookups (`_rehydrate`, `_IN_CHUNK=400` under SQLite's 999-variable ceiling); `sort_paths` total order `(hop_count, -weight, node_ids)` then `limit` slice (`src/paa/storage/graph/sqlite_backend.py:358-360`).
4. **Kuzu traverse**: `*1..{hops}` interpolated after `validate_max_hops` (raise, never clamp; ceiling 8, `src/paa/storage/graph/base.py:92,222-238`); results filtered by `is_simple_path` **after** the engine returns (`kuzu_backend.py:472-479,534-560`); same shared sort/limit.
5. **shortest_path**: SQLite early-stops expansion at the target and takes min-hop candidates (`src/paa/storage/graph/sqlite_backend.py:362-399`); Kuzu uses `ALL SHORTEST 1..{hops}` and applies the shared `pick_canonical_path` tie-break (`kuzu_backend.py:481-506`); `from==to` zero-hop path on both.
6. **Writes**: SQLite `upsert_edge` keyed on `(from,to,rel_type,valid_from)` (UNIQUE `uq_relationship`, `schema_sqlite.sql:366`), incumbent `id` retained; endpoint enforcement via FK -> `ConstraintViolation` -> `StorageError`. Kuzu: endpoints pre-check + `MERGE (a)-[e:T]->(b)` + readback in one `_batch` under the single `asyncio.Lock`; missing endpoints -> `StorageError` after the no-op MERGE (`kuzu_backend.py:326-369`); retraction (`valid_to` set) deletes from the live projection (`kuzu_backend.py:299-303`). Live-edge projection deviation documented at `kuzu_backend.py:19-28`.
7. **Curation**: curator's `PRUNE_EDGES` phase issues raw SQL `DELETE ... WHERE weight < ? AND valid_to IS NULL` directly against `hot_serving_relationships` (`curator.py:286-309`) — not through `GraphStore.prune_edges`. No graph reconciliation phase exists (only vectors, `curator.py:454-527`).
8. **Writer census**: repo-wide search — the only `INSERT INTO hot_serving_relationships` in `src/` is the graph backend's own upsert (`src/paa/storage/graph/sqlite_backend.py:107`); no src caller of `graph.upsert_entity/upsert_edge/delete_edge` outside the module and tests; `EventType` (`types.py:129-248`) has no edge/relationship member; memory emits only `MEMORY_SIGNAL_EXTRACTED`/`MEMORY_RECALL_CONSULTED` (chat session), `TIER_*`, `DRAIN_THROTTLED`, `ATTENTION_ALLOCATED`. The test suite's own docstring confirms "The graph store has no in-tree caller" for writes (`tests/storage/test_errors.py:1324-1328`).
9. **ADR-0044 fold parity**: facts writer stores `canonical_name_norm = fold_case(name)` in-transaction (`facts.py:438-474`); graph backend's upsert writes the same fold and `"[]"` aliases on insert, refreshing only the canonical norm on conflict (`src/paa/storage/graph/sqlite_backend.py:80-104,162-183`) — the R-W4-004 contract; verified by `tests/storage/test_graph.py:561-640`.
10. **Cascade/orphans**: FKs on both from/to with `ON DELETE CASCADE` in both DDLs (`schema_sqlite.sql:354-355`, `schema_postgres.sql:320-321`); `PRAGMA foreign_keys=ON` per connection (`database.py:276`); no src path deletes entities, so the cascade is dormant. Orphaned edges reachable only via FK-off imports/manual edits (the same "import dust" the curator documents for facts, `curator.py:409-414`).
11. **NaN/self-edge adversarial cases (skill list)**: `GraphEdge.weight` is `Field(ge=0.0, le=1.0)` (`src/paa/storage/graph/base.py:139`); verified locally with pydantic 2.12.5 that NaN and inf are rejected at model construction — neither backend can receive a NaN weight; SQLite additionally has `ck_rel_weight` + NOT NULL + STRICT (NaN binds as NULL, rejected). Self-edges insertable but never traversed: SQLite CTE blocks the revisit via the `instr` guard; Kuzu drops non-simple walks in `_paths_from_rows` — parity holds. Deep chains: raising (not silent) at ceiling 8; silent truncation only via explicit `limit`.

## Findings

### [F-11-01] Planner's graph tier traverses from fact ids, never entity ids — the traversal can never return a path
- Severity: High
- Confidence: confirmed
- Category: correctness
- Component: `paa.agents.context_agents` / graph wiring
- Location: `src/paa/agents/context_agents.py:384` (call site), `:355-356` (traverse), `:233` (`id=as_text(row["id"])` is `f.id`), `src/paa/memory/facts.py:1075` (fact id) vs `:467` (entity id); `src/paa/context/gatherer.py:115` (`ContextElement` has no entity_id field)
- Root cause: `_hot_facts` builds `ContextElement.id` from `f.id` (`hot_serving_active_facts.id`, a per-fact uuid4). `PlannerContextBuilder.handle` passes `[e.id for e in hot[:5]]` into `_graph_neighbours`, which calls `graph.traverse(entity_id)`. Graph nodes are keyed on `hot_serving_entity_index.id` — a different uuid4 namespace. `row["entity_id"]` is selected in the SQL (`context_agents.py:212`) but discarded because `ContextElement` cannot carry it.
- Trigger: any planner hydration with `graph_hops > 0` (STANDARD/COMPLEX/MAX) once the graph contains any edges.
- Expected: traversal starts at the hot facts' **entity** ids and returns provenance paths into the planner packet.
- Actual: `traverse(fact_id)` matches no `Entity` node on either backend -> `[]` every time, silently. The graph tier of the planner packet is dead even after edges are written.
- Impact: RFC §5's provenance-bounded context never contributes; masked today only because nothing writes edges (F-11-02). Both backends behave identically (empty), so the cross-backend tests cannot catch it.
- Recommended fix: select `f.entity_id` in `_hot_facts`, carry it on `ContextElement` (or a parallel list), and pass entity ids to `_graph_neighbours`; keep fact ids for `touch_recalled`.
- Missing test: a planner-packet test that seeds the store with an edge anchored at a hot fact's entity and asserts graph-prefixed elements appear; it would have failed immediately (with edges present) or asserted the id namespace.

### [F-11-02] No production path writes edges — the RFC §7.3 provenance graph is unwired, and edge writes would have no ledger event
- Severity: Roadmap gap
- Confidence: confirmed
- Category: roadmap/correctness
- Component: `paa.memory.creator` / `paa.storage.graph` / `paa.ledger`
- Location: `src/paa/runtime.py:1867,793-801,907-918` (creator built without `graph_store`; store passed only to context builders); `src/paa/storage/graph/sqlite_backend.py:107` (only `INSERT INTO hot_serving_relationships` in src); `src/paa/core/types.py:129-248` (no `EventType` member for edge writes); acknowledged at `tests/storage/test_errors.py:1324-1328` and `docs/data/persistence-and-storage.md:105-114` (consumers are readers only)
- Root cause: the memory creator — the component RFC §4/§7.3 charges with emitting provenance edges — has no graph dependency and no relationship-write code; the 12-type edge vocabulary (`EDGE_TYPES`, both backends, both DDL CHECKs) is fully implemented and tested but has no producer.
- Trigger: n/a today (graph permanently empty; every `traverse`/`neighbors` returns `[]`).
- Expected: edges created alongside the facts/entities whose signals produced them, with replay parity.
- Actual: `hot_serving_relationships` and the kuzu projection can only be populated by direct API calls from tests. The invariant "graph is derived state; rebuild from ledger must reproduce it" holds only vacuously (empty graph).
- Impact: the entire multi-hop provenance feature is latent. Not a defect of what exists — the store layer is complete and well tested — but the connecting capability is missing.
- Recommended fix: when wiring the creator, (a) hand it the graph store (or a graph-write port), (b) add an `EventType` member with an ADR-0008 discriminator (like the `TIER_*` contract, `types.py:175-191`) so edge inserts replay, and (c) decide the write order (entity -> edge) that the endpoint-rejection semantics (`src/paa/storage/graph/base.py:328-338`) already assume.
- Missing test: a creator test asserting an edge lands in **both** stores with a ledger event, and that a ledger replay reproduces the edge.

### [F-11-03] Curator prunes edges directly in SQL, bypassing `GraphStore.prune_edges` — the kuzu projection is never pruned or reconciled
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: `paa.memory.curator`
- Location: `src/paa/memory/curator.py:286-309` (raw `DELETE`/`COUNT` on `hot_serving_relationships`), `src/paa/storage/graph/kuzu_backend.py:387-402` (`prune_edges` unused by curation), `src/paa/storage/graph/__init__.py:82-87` (ownership rule: "Whichever component owns edge writes ... is responsible for writing both, or for rebuilding the projection from relational truth")
- Root cause: the PRUNE_EDGES phase talks to the durable table only. No code path propagates a prune (or any edge change) to the kuzu projection, and no rebuild tool exists.
- Trigger: `backend_graph="kuzu"` (or auto with the extra installed) plus a curation tick that removes weak edges.
- Expected: both stores answer identically after curation (the stated contract, `src/paa/storage/graph/base.py:8-14`).
- Actual: pruned edges remain traversable in kuzu forever; the two backends diverge, and the divergence is invisible (no reconciliation, no warning).
- Impact: limited today because the kuzu graph is empty (F-11-02); becomes a real correctness split the moment edge writes land, since the curator is the one edge-deleting component that already runs in production.
- Recommended fix: route the prune through `GraphStore.prune_edges` (it already matches the SQL's strict-`<`/live-only semantics on both backends), or add a graph reconcile phase mirroring `_phase_reconcile_vectors`.
- Missing test: a curator test with a kuzu-backed graph store asserting weak edges disappear from `traverse` after `run_maintenance`.

### [F-11-04] Kuzu `upsert_edge` merge key ignores `valid_from` — edge multiplicity and identity diverge from the SQLite backend
- Severity: Medium
- Confidence: confirmed (single-parallel-edge case; multi-match MERGE behavior likely)
- Category: correctness/parity
- Component: `paa.storage.graph.kuzu_backend`
- Location: `src/paa/storage/graph/kuzu_backend.py:296-309` (MERGE matched on endpoints+type only; `SET e.valid_from = $valid_from`, `e.valid_to = NULL`), `:350-358` (`readback[0]` when several rows match); vs `src/paa/storage/graph/sqlite_backend.py:106-118` + `src/paa/storage/graph/sqlite_backend.py:220-231` (conflict on the 4-tuple, one row per `valid_from`); contract at `src/paa/storage/graph/base.py:328-338` ("keyed on (from, to, rel_type, valid_from)"); `schema_sqlite.sql:366` / `schema_postgres.sql:324` (`uq_relationship` on the 4-tuple)
- Root cause: kuzu cannot express the 4-tuple key: one REL TABLE row per (from,to,type) is all MERGE will bind, and re-upserting the same pair/type at a new `valid_from` rewrites the incumbent's `valid_from`/weight instead of filing a second live edge as SQLite does.
- Trigger: `upsert_edge` twice with the same `(from,to,rel_type)` but different `valid_from`, both live (no retraction between).
- Expected: two live edges on both backends (that is what the documented key and the relational UNIQUE constraint define), returning each call's own stored edge.
- Actual: SQLite -> 2 live rows; kuzu -> 1 row mutated in place; `neighbors("a")` returns different counts, and the returned edge id differs. With several parallel kuzu edges the readback is `readback[0]` — an arbitrary one.
- Impact: silent result divergence between interchangeable backends for a case the ABC explicitly documents; unreachable today (no writers) but reachable the moment F-11-02 is closed, e.g. re-observing a relationship after time passes without retracting the old one.
- Recommended fix: either restrict the contract to one live edge per `(from,to,type)` (retract-then-write, enforced in both backends) or make kuzu key on an explicit edge-id MERGE (`MERGE (a)-[e:T {edge_id: $edge_id}]`) with a pre-insert select; document whichever rule becomes binding in `base.py`.
- Missing test: a cross-backend test upserting the same `(from,to,rel_type)` at two `valid_from` values and asserting equal neighbor counts and returned ids.

### [F-11-05] SQLite graph backend's multi-hop CTE is untested on the PostgreSQL substrate; uuid/text parameter typing inside the recursive CTE is unverified
- Severity: Medium
- Confidence: suspected (mechanism); confirmed (absence of coverage)
- Category: correctness/fallback-degradation
- Component: `paa.storage.graph.sqlite_backend`
- Location: `src/paa/storage/graph/sqlite_backend.py:338-357` and `src/paa/storage/graph/sqlite_backend.py:375-395` (str `start_id`/`from_id`/`to_id` bound inside `WITH RECURSIVE ... r.from_entity_id = w.node_id`, uuid columns on PG per `schema_postgres.sql:321-323`); `schema_postgres.sql:221-222` (readback by str id); documented deployment shape at `docs/deployment/docker.md:290-292` (`relational: postgres` + `graph: SqliteGraphStore`); `tests/storage/test_postgres_contract.py` contains no graph tests (grep-verified); one-hop reads only are covered by a fake backend at `tests/storage/test_errors.py:1255-1297`
- Root cause: the backend is named "Sqlite" but accepts any `RelationalBackend` (placeholder translation `?`->`%s` exists in `postgres.py:13-18`), and the documented server deployment runs exactly this combination. On PG the entity/edge ids are native `uuid`; a text-typed parameter (or a text-inferred CTE column) joined against `uuid` columns raises `operator does not exist: uuid = text` — a plan-time failure that fires even on an empty graph. Whether psycopg3's str OID declaration lets PG infer `uuid` here was not verifiable in the audit sandbox (psycopg not installed; no live server permitted).
- Trigger: kuzu absent + `backend_relational="postgres"` + `backend_graph="auto"` (the documented Docker shape), then any `traverse`/`shortest_path` call.
- Expected: identical answers on the server substrate (the module contract, `src/paa/storage/graph/base.py:8-14`).
- Actual: unknown; if typing fails, the error surfaces only as `context.graph_traversal_failed` warning (`context_agents.py:439`) — silent loss of the graph tier on the deployment that most needs it.
- Impact: the multi-hop fallback — the reason the SQLite backend exists — is proven only against SQLite file databases.
- Recommended fix: add live-server graph tests (`PAA_TEST_POSTGRES_DSN` fixture already exists in `tests/storage/conftest.py:43-79`); if typing bites, cast explicitly via the dialect seam or bind UUID objects through `as_uuid`.
- Missing test: `tests/storage/test_postgres_contract.py::test_traverse_and_shortest_path_on_postgres`.

### [F-11-06] Kuzu traverse materialises every engine walk before the simple-path filter — depth is bounded, width is not; no query timeout
- Severity: Medium
- Confidence: likely
- Category: performance/robustness
- Component: `paa.storage.graph.kuzu_backend`
- Location: `src/paa/storage/graph/kuzu_backend.py:472-479` (untyped var-length `*1..{hops}`), `src/paa/storage/graph/kuzu_backend.py:545-552` (post-hoc `is_simple_path`; documented reason: kuzu 0.11 ignores ACYCLIC/TRAIL), `src/paa/storage/graph/kuzu_backend.py:196` (`kuzu.Connection(self._db)` — no timeout), `src/paa/storage/graph/base.py:85-92` (ceiling rationale), `src/paa/storage/graph/base.py:265-272` (cycle-guard contract)
- Root cause: kuzu's default var-length semantics return walks (revisits included), so the engine expands the full walk tree up to 8 hops — on a dense cyclic graph that is on the order of (out-degree)^8 walks — while the guard runs in Python afterwards, inside the single `asyncio.Lock` and the one engine thread. SQLite enforces the same guard **during** CTE expansion (`src/paa/storage/graph/sqlite_backend.py:352`), so it never materialises a discarded walk.
- Trigger: `traverse(max_hops<=8)` on a graph with high fan-out and cycles, once edges exist.
- Expected: comparable blow-up profiles on both backends under the shared ceiling.
- Actual: kuzu's worst case is exponentially worse than SQLite's for identical data; the module comment "the engine can only ever hand back a finite set of walks" is true but not a resource bound (finite != affordable). Partially documented (`src/paa/storage/graph/base.py:85-92` flags the hang shape; RFC §16 lists graph blow-up as a known unknown) — hence not rated higher.
- Impact: a single pathological traversal stalls every graph operation (lock held) and, via `asyncio.to_thread`, occupies the runtime's thread budget; memory growth is engine-side.
- Recommended fix: try `TRAIL` again per kuzu release (the comment pins 0.11 behavior), and/or cap result size in the Cypher (`LIMIT` over a sane bound) with the shared sort applied afterwards; configure a connection/query timeout if the installed kuzu exposes one.
- Missing test: a synthetic high-fan-out cycle graph traversed at the ceiling with an assertion on wall-clock/row budget on the kuzu side (marked `requires_graph`).

### [F-11-07] Orphaned-edge behavior diverges between backends: SQLite `neighbors` silently drops them, SQLite `traverse` raises, kuzu cannot represent them
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: `paa.storage.graph.sqlite_backend`
- Location: `src/paa/storage/graph/sqlite_backend.py:300-303` (`INNER JOIN hot_serving_entity_index` — far entity missing => neighbor silently dropped), `:449-462` (`_rehydrate` KeyError -> `StorageError("path references a row that vanished mid-traversal")`, marked `# pragma: no cover`), contrast `src/paa/storage/graph/kuzu_backend.py:293-349` (endpoints must exist; projection cannot hold orphans)
- Root cause: the CTE discovers paths through edges alone (no entity join during expansion), so a path touching a row-missing entity survives the CTE and fails rehydration; the one-hop query filters at the join instead.
- Trigger: an edge whose endpoint entity is gone — only reachable via FK-off import or manual edit (FKs cascade on both substrates; `database.py:276`, `schema_sqlite.sql:354-355`), which the curator docstring confirms happens in practice for sibling tables (`curator.py:396-401`).
- Expected: one defined behavior for dangling references in traversal (the checklist's "dangling references" item).
- Actual: neighbors silently lose adjacency; traverse raises `StorageError` (caught and logged by the context builder, so the tier degrades); the `no cover` pragma shows the case was never exercised.
- Impact: inconsistent degradation and an untested error path; low likelihood given FK enforcement.
- Recommended fix: pick one semantics — either LEFT JOIN + skip with a warning in both read paths, or raise from both — and delete the `pragma: no cover`.
- Missing test: insert an edge, delete one endpoint row with `PRAGMA foreign_keys=OFF`, assert neighbors/traverse behavior on both backends.

### [F-11-08] Graph `upsert_entity` skips the facts writer's name normalisation; kuzu `upsert_entity` writes outside the durable record
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: `paa.storage.graph` (both backends) vs `paa.memory.facts`
- Location: `src/paa/storage/graph/sqlite_backend.py:162-183` (no whitespace collapse, no blank-name rejection; `fold_case` only) vs `src/paa/memory/facts.py:413-417` (`" ".join(canonical_name.split())`, blank -> `ValueError`); `src/paa/storage/graph/kuzu_backend.py:276-282` (writes only the kuzu node table — no `hot_serving_entity_index` row)
- Root cause: ADR-0044 aligned the **fold**, not the raw-name hygiene. `fold_case` is `text.lower()` (`dialect.py:156`), so `"  Alpha  "` written by the graph backend stores norm `"  alpha  "` while facts would store `"alpha"`; the exact rung (per ADR-0044, `facts.py:613`) then cannot see the graph's row, and the case-sensitive UNIQUE on `canonical_name` (`facts.py:399-406`) admits near-duplicates differing in whitespace. Kuzu's node upsert leaves no relational row at all, so a kuzu-only entity is invisible to the durable record and to the SQLite backend.
- Trigger: any caller of `GraphStore.upsert_entity` (tests today; future creator later).
- Expected: both writers of `hot_serving_entity_index` produce rows the resolution machinery treats identically (the R-W4-004 goal).
- Actual: fold parity holds; raw-form parity does not; kuzu-side writes are not durable-state projections.
- Impact: low today (no production callers); a trap for the F-11-02 implementation.
- Recommended fix: apply the same `" ".join(split())` + blank rejection in `GraphStore.upsert_entity` (document it in `base.py`), and make kuzu's `upsert_entity` either a no-op-with-log or explicitly dual-write, per the ownership note at `src/paa/storage/graph/__init__.py:82-87`.
- Missing test: `test_graph_upsert_entity_matches_facts_normalisation` (whitespace variant resolves through `FactRepository.resolve_entity`).

### [F-11-09] Kuzu schema has no versioning or migration path — `CREATE ... IF NOT EXISTS` only
- Severity: Low
- Confidence: confirmed
- Category: robustness/schema-migration
- Component: `paa.storage.graph.kuzu_backend`
- Location: `src/paa/storage/graph/kuzu_backend.py:214-227` (`_apply_ddl_sync`), `:103-114` (`_REL_PROPERTIES` property set)
- Root cause: the relational graph tables are migrated by the versioned migration machinery (`storage/relational/migrations.py`, schema v6 per ADR-0044), but the kuzu store relies on idempotent DDL. A future change to `_REL_PROPERTIES` or node properties is silently ignored on an existing database directory, and reads then fail with KeyError -> wrapped `StorageError` (`kuzu_backend.py:618-635`).
- Trigger: upgrade that touches the graph property set on a machine with an existing `kuzu_path`.
- Expected: schema migration parity (checklist item 9) — or a documented "kuzu is disposable, delete and rebuild" contract.
- Actual: no version check, no rebuild tool; the failure arrives as per-query errors.
- Impact: low (12 properties are stable per ADR-0043's change-discipline), but the rebuild-from-relational-truth story that would make the store disposable has no implementation (see F-11-02/F-11-03).
- Recommended fix: store a schema-version scalar in kuzu or document + implement a `rebuild_from(db)` helper.
- Missing test: a test that opens a kuzu store created by the previous property set (fixture-generated) and asserts a clear error or migration.

### [F-11-10] Dangling ADR citations in the kuzu backend (docs/adr/0001 and 0003 do not exist in the checkout)
- Severity: Nit
- Confidence: confirmed
- Category: docs
- Component: `paa.storage.graph.kuzu_backend`
- Location: `src/paa/storage/graph/kuzu_backend.py:7` and `src/paa/storage/graph/kuzu_backend.py:19` ("SPEC DEVIATION (docs/adr/0003)"), `src/paa/storage/graph/kuzu_backend.py:125` ("See ADR-0001"); `docs/adr/README.md:22-24` still links `0001-sqlite-over-postgres.md`, `0002`, `0003-graph-engine.md` — no `0001*`-`0007*` files exist under `docs/` (glob-verified)
- Root cause: the early-ADR files are absent from the checkout while their index entries and inline citations remain.
- Trigger: a reader following either citation.
- Expected: "no silent deviations" requires the cited record to exist (README.md:218).
- Actual: the two spec-deviation justifications that shape this module (one-REL-TABLE-per-type; live-edge projection) cite missing files.
- Impact: documentation integrity only.
- Recommended fix: restore 0001-0007 or renumber citations to the surviving records.
- Missing test: a docs-lint test asserting every `docs/adr/NNNN` citation resolves to a file (the repo already has convention tests under `tests/conventions/`).

### [F-11-11] Parity and adversarial-case test gaps: coverage vanishes without the kuzu extra, and several parity cases have no test at all
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: `tests/storage/test_graph.py`
- Location: `tests/storage/test_graph.py:31-40` (`BACKENDS` skipif), `tests/storage/test_graph.py:503-504` (equivalence test skipif); absent: multi-`valid_from` edges (F-11-04), orphaned endpoints (F-11-07), NaN weight (verified rejected at the model layer — `src/paa/storage/graph/base.py:139` + local pydantic 2.12.5 check — but unpinned by a test), self-edge as an explicit case (only exercised indirectly via cycles), postgres graph tests (F-11-05), and `tests/memory/` contains no graph/provenance tests at all (only `test_curator.py:59-70` inserts raw relationship rows for the prune SQL)
- Root cause: the suite is parametrised across both backends (good) but the kuzu leg is silently skipped wherever the extra is absent, and the parity holes above were never written.
- Trigger: CI/dev machine without `[graph]`; or the first real edge writer.
- Expected: the parity contract ("identical results ... because the runtime is free to swap", `src/paa/storage/graph/base.py:8-14`) enforced for the cases the schema itself permits.
- Actual: `test_backends_return_identical_results` covers the diamond graph well but not the divergent cases.
- Impact: the High/Medium parity findings above would have been caught by named tests.
- Missing test: the ones named in F-11-04, F-11-05, F-11-07; plus a visible warning so a kuzu-extra skip is noticeable rather than silent.

### [F-11-12] Runtime never calls `GraphStore.ensure_schema`, so the SQLite store's early table check is dead in production
- Severity: Nit
- Confidence: confirmed
- Category: robustness/ops
- Component: `paa.runtime` / `paa.storage.graph`
- Location: `src/paa/storage/graph/base.py:319-321` ("safe to call at boot"), `src/paa/storage/graph/sqlite_backend.py:138-158` (the check's stated purpose is failing early), `src/paa/storage/graph/kuzu_backend.py:151-158` (pay DDL cost up front); `src/paa/runtime.py:1507` builds the store, nothing calls `ensure_schema` on it (grep-verified; only tests call it)
- Root cause: boot wiring omitted the call; kuzu self-heals because every `_batch` runs `_connect_sync` -> DDL (`kuzu_backend.py:191-217`), so behavior is unaffected — but the SQLite backend's misconfigured-database diagnostic never runs, and the failure it exists to prevent ("no such table" mid-traversal) arrives late instead.
- Trigger: graph store pointed at an unmigrated database.
- Expected: `await graph_store.ensure_schema()` at boot, next to the vector store's `ensure_rfc_collections()` (`runtime.py:1500-1506`), which *does* run.
- Actual: absent.
- Impact: cosmetic today; the error the method was written to improve is reachable only through the same silent-warning path.
- Recommended fix: call it in `_try_graph` inside the existing try/except (a failure then downgrades to `graph_store=None`, consistent with the factory's degrade-never-raise rule).
- Missing test: a runtime-boot test with an unmigrated db asserting `graph_store is None` after the call is added.

## Tests inspected

- `tests/storage/test_graph.py` (640 LOC, read in full): the load-bearing suite — parametrised across sqlite+kuzu (`BACKENDS`, :30-39); upsert idempotence/incumbent-id/endpoint-and-type rejection (:112-173); neighbors ordering/limit/rel-type filters/unknown-entity/bad-args (:181-232); traverse max-hops, cycle termination at the ceiling, prefix semantics, weight product, payload carry, unbounded refusal, unknown start (:240-334); shortest-path hop preference, tie-break equality (`("a","b","c")` via the shared total order), budget, unreachability, zero-hop self (:342-386); delete/prune incl. strict-below-floor (:394-429); bitemporal retraction (:437-469); factory sqlite/auto (:477-495); direct cross-backend diff `test_backends_return_identical_results` (:505-543); cross-writer fold tests with `FactRepository` (:561-640). These exercise the real implementations (real `Database` fixture + real kuzu when installed).
- `tests/storage/test_errors.py:1255-1297`: UUID-valued fake backend proving the one-hop read returns text ids (the `as_text` boundary).
- `tests/test_config_settings.py:238-251`: T13 — `EDGE_TYPES` equals the ADR-0043 table exactly (the pin behind ADR-0043).
- `tests/storage/test_schema_parity.py` (read 1-50): DDL-lexer lockstep between `schema_sqlite.sql` and `schema_postgres.sql` — covers both graph tables' column parity.
- `tests/memory/test_curator.py:59-70`: raw relationship rows to assert the prune SQL; the only relationship test in `tests/memory/`.
- `tests/memory/test_entity_resolution.py` (test inventory): ADR-0029/0044 parity (exact/alias rungs, stored norm, total order) — entity identity, not graph traversal.
- `tests/storage/test_postgres_contract.py` (inventory): no graph tests (basis of F-11-05).
- Coverage gaps recorded as F-11-11.

## Conclusions

- **Backend parity is strong where it was specified and tested.** Ordering, tie-breaking and limits live in shared helpers (`src/paa/storage/graph/base.py:275-303`) that both backends call; both materialise everything then apply `limit` in Python (no SQL/Cypher LIMIT pushdown asymmetry); cycles, self-edges, empty-graph and unknown-start behavior match, proven by the parametrised suite plus the direct equivalence test. The documented deviations (live-edge projection, post-hoc kuzu cycle filter) are real trade-offs, not defects.
- **ADR-0043, correctly read, is fully implemented on both backends.** It pins the *edge-type set* (12 = RFC §7.3's 11 + `MUTATES`), not row-count reconciliation; enforcement is T13 (`tests/test_config_settings.py:238-251`) plus per-backend validation (`src/paa/storage/graph/sqlite_backend.py:186-191`, `kuzu_backend.py:514-524`) and `ck_rel_type` CHECKs in both DDLs (`schema_sqlite.sql:368-371`, `schema_postgres.sql:326-329`). **Row-count reconciliation between the durable table and the kuzu projection does not exist anywhere** — the nearest analogue is the vector reconcile phase (`curator.py:454-527`) — which is the substance of F-11-03.
- **Provenance chains answer:** edges cannot be created without owner events *because they cannot be created at all* through the runtime (F-11-02). There is no edge `EventType`, so when the writer lands, replay parity needs an explicit event contract; the "rebuild from relational truth" claim (`schema_sqlite.sql:350-351`) is currently unfalsifiable (nothing to rebuild).
- **Cycle guards:** SQLite has genuine belt-and-braces termination (depth + `instr` simple-path guard inside the CTE; verified bind order). Kuzu's guard is post-hoc and depth-only — width unbounded, no timeout (F-11-06). `MAX_HOPS_CEILING=8` raises rather than clamps; deepest legitimate caller asks 3 (`types.py:683-718`).
- **Node identity:** both backends key nodes on the same `entity_id` string; ADR-0044's stored fold is honored by the SQLite graph writer (in-statement `fold_case`, alias-preserving conflict update), with a raw-name-hygiene gap (F-11-08) and kuzu writes outside the durable record.
- **Concurrency:** kuzu — single `asyncio.Lock` around every access, single connection, `max_num_threads=1`, all blocking calls in `asyncio.to_thread`, no public method calls another public method (reentrancy hazard averted by construction, `kuzu_backend.py:42-63,369-375`). SQLite — one write connection + `BEGIN IMMEDIATE` + `busy_timeout`; graph writes share it. No cross-process guard on `kuzu_path` (unresolved).
- **Deleted-node resurrection on replay:** dormant — the contract has no `delete_entity`, no src path deletes entities, and no edges exist; the FK CASCADEs on both substrates are the (unexercised) orphan guard.
- **Growth:** edge-count bounds are currently trivial (zero writers); traversal cost is bounded by the ceiling on SQLite and only partially on kuzu (F-11-06); prune is strictly-below-floor and live-only on both, matching the curator's SQL.
- **Empty-graph behavior:** verified identical on both backends by tests (`test_graph.py:236-249,331-334`).

## Unresolved concerns

1. **Postgres substrate parameter typing (F-11-05)** — whether psycopg3's str OID lets PG resolve the recursive-CTE joins against `uuid` columns needs a live-server run; the audit sandbox could not install/verify. This also affects `upsert_entity`/`upsert_edge`/rehydration `IN (...)` binds, not just traverse.
2. **Cross-process kuzu access** — the single-writer story is per-process. Whether kuzu 0.11 fails fast when two processes open the same `kuzu_path` (file lock) or corrupts is asserted nowhere (`kuzu_backend.py:42-63` cites RFC §16's "known unknown"); the daemon + CLI + TUI can plausibly coexist on one home. Cross-module: needs a runtime-level ownership test or a lock file.
3. **Kuzu `MERGE` multi-match semantics** (F-11-04's confidence qualifier) — whether MERGE with several parallel matched edges SETs all of them or errors should be pinned by an experiment once kuzu is installable; the single-match divergence stands regardless.
4. **Orchestrator checklist wording** — the skill's "edge-count reconciliation per ADR-0043" appears to conflate ADR-0043 (edge *type* pin) with a row-count reconciliation that no ADR mandates; if the plan intended a reconciliation job, that is an additional roadmap item beyond F-11-03's prune-parity fix.
5. **Whether the planner should traverse at all from hot facts** — even with F-11-01 fixed, `_graph_neighbours` ranks every path at a flat `relevance=0.8/confidence=0.9` (`context_agents.py:357-366`) and feeds the gatherer's semantic tier; whether path-derived elements should decay by accumulated weight is a product decision outside this audit.
