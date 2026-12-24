# Agent 10 — Vector Store, Embeddings & Semantic Retrieval

Audit of W2-10 (PAA full-repository audit). Read-only; no files under the repo were modified. All path:line references are from the current checkout at `/tmp/paa-full-audit/repo`.

## Scope assigned

- Primary: `src/paa/storage/vector/` (store.py, qdrant_backend.py, numpy_backend.py, embeddings.py, `__init__.py`), `src/paa/models/embeddings.py`, `tests/storage/` (vector tests), `tests/memory/` (semantic retrieval tests).
- Checklist from SKILL.md: dimensionality/mixed-dimension index, hash-vs-real embedder marking, stale vector data vs relational deletions, Qdrant embedded/server failure handling and parity, NumPy brute-force math, payload/filter parity, re-indexing, ranking determinism, duplicate embeddings, ADR-0042 derived-image discipline.

## Files actually reviewed (exact list, with LOC)

Primary scope — read line by line (6/6 files, 2,302 LOC):

| File | LOC |
|---|---|
| `src/paa/storage/vector/store.py` | 531 |
| `src/paa/storage/vector/numpy_backend.py` | 537 |
| `src/paa/storage/vector/qdrant_backend.py` | 557 |
| `src/paa/storage/vector/embeddings.py` | 451 |
| `src/paa/storage/vector/__init__.py` | 153 |
| `src/paa/models/embeddings.py` | 73 |

Secondary scope — consumers and lifecycle paths traced (cited regions read in full, structure reviewed):

| File | LOC | Regions read |
|---|---|---|
| `src/paa/memory/creator.py` | 2,114 | VectorEmbeddingSink (1070–1134), `_enqueue_embeddings`/drain (1530–1693), conflict path (1396–1440) |
| `src/paa/memory/facts.py` | 1,312 | supersede/supersession_chain (894–947), `search_facts_by_text` (1003–1104), pending_embeddings/mark_embedded (1108–1144) |
| `src/paa/memory/curator.py` | 570 | consolidate/orphans/reconcile/analyze (330–460, 457–571) |
| `src/paa/memory/decay.py` | 326 | eviction sweep (210–289) |
| `src/paa/agents/context_agents.py` | 477 | full (both builders, `_semantic` hydration) |
| `src/paa/coder/runtime_tools.py` | 976 | `_RecallFacts` + `_vector_fallback` (742–907) |
| `src/paa/agents/policy.py` | 404 | `_check_anti_goals` (280–329) |
| `src/paa/runtime.py` | 977 | build/_try_vector/_build_memory_creator (595–770, 798–855) |
| `src/paa/daemon.py` | 483 | curation tick (340–470) |
| `src/paa/config.py` | 1,030 | storage/model settings (56–98, 190–300, 625–648) |
| `src/paa/cli/main.py` | 1,395 | `memory drain` command (920–965) |
| `src/paa/api/app.py` | 403 | drain endpoint (300–316) |
| `docs/adr/0042-embeddings-derived-image.md` | 96 | full |
| `docs/adr/README.md` | 108 | full (ADR-0001/0002/0003 are documented index-only; not treated as defects) |
| `docs/data/persistence-and-storage.md` | 187 | full |
| `docs/data/data-lifecycle.md` | 261 | vector/deletion sections |

## Execution paths traced

1. **Ingest→index:** signal → `MemoryCreator.process_signal` → `_commit` → `_enqueue_embeddings` (src/paa/memory/creator.py:1708-1734) → `VectorEmbeddingSink.enqueue` (creator.py:1083-1134): embeds `Fact.statement`, builds `VectorPoint` (id = fact id; payload = entity_id/predicate/memory_domain/memory_scope/statement/object_value/confidence/importance — no model identifier), `store.upsert("active_facts", …)` → `mark_embedded(indexed)`. Failure → rows stay `pending` (never `failed`).
2. **Backlog drain:** daemon (~1 Hz, daemon.py:184-188), `paa memory drain` (cli/main.py:1681), API drain (api/app.py:464) → `drain_pending_embeddings` (creator.py:1875-2002): rate window, `pending_embeddings()` (facts.py:1458-1473, filters `superseded_by IS NULL`), sink enqueue, `mark_embedded`. Idempotent via upsert-by-id.
3. **Planner recall:** `PlannerContextBuilder._semantic` (context_agents.py:244-339): embed goal, `search("active_facts", vector, limit)` — **no filters, no score_threshold** — then batch-hydrate live rows (`superseded_by IS NULL`, context_agents.py:281), derive confidence at query time; hits with no live row fall back to the payload snapshot (context_agents.py:324-327). `relevance_floor` 0.75 is applied later in `BoundedContextGatherer.compile` (gatherer.py:460), backend-independently.
4. **Coder recall:** `_RecallFacts` (runtime_tools.py:742-907): entity → keyword → vector tier; `_vector_fallback` searches, then `get_fact` per hit and **skips** `superseded_by is not None` (runtime_tools.py:903-905).
5. **Policy:** `_check_anti_goals` (policy.py:280-319) embeds blob+anti-goals per check and dots them; never touches `absolute_facts_index`.
6. **Deletion:** decay sweep (decay.py:259-264), curator duplicate-merge (curator.py:385-390), orphan purge (curator.py:449-451), contradiction quarantine (contradiction.py:266) all `DELETE FROM hot_serving_active_facts`; supersession only sets `superseded_by`. Vector cleanup exists solely in `_phase_reconcile_vectors` (curator.py:454-535), which requires a `retain_only` method no shipped store implements.
7. **Backend math:** `as_unit_vector` (src/paa/storage/vector/store.py:333-375) enforces width/finite/non-zero and L2-normalises; numpy `matrix @ query` = cosine over unit rows, clipped to [-1,1] (numpy_backend.py:293-294); threshold/filter applied before the top-`limit` cut (numpy_backend.py:297-316); Qdrant path passes `score_threshold`/`query_filter` to `query_points` (qdrant_backend.py:461-469) after locally re-validating width (qdrant_backend.py:457-459).
8. **Selection/wiring:** `get_vector_store` (`src/paa/storage/vector/__init__.py:100-168`) — auto prefers Qdrant (server if `qdrant_url`) else numpy with warning; `get_embedder` (src/paa/storage/vector/embeddings.py:386-433) — sentence-transformers if importable, else HashEmbedder with a loud warning (or StorageError when `allow_hash_embedder_fallback=false`). Boot: `_try_vector` + `ensure_rfc_collections` (runtime.py:636-656), failure warns and stays wired.
9. **Edge cases traced:** empty-string embedding → HashEmbedder `_degenerate` deterministic basis vector (src/paa/storage/vector/embeddings.py:347-351, unit norm guaranteed, tested); width-mismatch query → StorageError, swallowed by `_semantic` catch into `[]` with a warning (context_agents.py:252-254), not silent zeros; zero vector refused at both write and query (src/paa/storage/vector/store.py:292-299); NaN/inf refused (src/paa/storage/vector/store.py:285-290); numpy empty collection → `[]` (numpy_backend.py:280-281); Qdrant embedded restart → lazy `_connect` with StorageError on failure (qdrant_backend.py:224-245); corrupt numpy sidecar → StorageError with version check (numpy_backend.py:430-472).

## Findings

### [F-10-01] Vector reconciliation never runs against shipped backends — evicted facts' vectors are retained forever
- Severity: High
- Confidence: confirmed
- Category: consistency
- Component: memory curator ↔ vector stores
- Location: `src/paa/memory/curator.py:454-468`; `src/paa/storage/vector/numpy_backend.py:78` and `src/paa/storage/vector/qdrant_backend.py:73` (neither class defines `retain_only`)
- Root cause: `_phase_reconcile_vectors` resolves the reconciler via `getattr(self._vectors, "retain_only", None)` (curator.py:524) and skips silently when absent. No `VectorStore` implementation in `src/` implements `retain_only` — the only implementation in the repository is a test fake (`tests/daemon/test_maintenance_loop.py:160`). The docstring's justification ("Stores that cannot enumerate ids skip silently", curator.py:454-468) is false for both shipped stores: numpy holds `ids`/`index` in memory (numpy_backend.py:98-104) and Qdrant supports `retrieve`/`scroll`.
- Trigger: daemon maintenance tick (daemon.py:420-426 wires the real runtime vector store) after any of the three relational deletion paths (decay.py:262, curator.py:385/449, contradiction.py:266).
- Expected: per the phase's own docstring (curator.py:457-468) and the ADR-0042/data-lifecycle invariant that the vector index is derived state, vectors whose backing fact was evicted are dropped; `report.vectors_reconciled` reflects real work.
- Actual: with `NumpyVectorStore` or `QdrantVectorStore` the phase always no-ops (`vectors_reconciled == 0`); the index grows monotonically and dead points remain searchable.
- Impact: semantic recall drifts from authoritative memory. The coder tier filters dead hits, but the planner tier serves them (see F-10-06), and duplicate-merged facts leave duplicate vectors inflating the hit list. The maintenance phase that exists to prevent "a hit the relational layer cannot explain" (curator.py:457-468) never prevents it in production.
- Recommended fix: implement `retain_only(name, live_ids)` on `NumpyVectorStore` (drop rows not in the live set; flush once) and on `QdrantVectorStore` (retrieve/scroll ids, diff, delete), matching the curator's contract; keep the `getattr` hook for test doubles.
- Missing test: a curator reconcile test using a **real** `NumpyVectorStore` seeded with one evicted id, asserting the point disappears and `vectors_reconciled == 1`; plus a contract test that both shipped backends satisfy the reconcile hook.

### [F-10-02] Embedder provenance is never persisted and there is no re-index path — an embedder switch silently mixes geometries
- Severity: High
- Confidence: confirmed
- Category: consistency
- Component: storage.vector.embeddings / memory creator / schema
- Location: `src/paa/storage/vector/embeddings.py:21-24`, `src/paa/storage/vector/embeddings.py:281-282`, `src/paa/storage/vector/embeddings.py:286-287` (claims); `src/paa/memory/creator.py:1134-1143` (payload keys, no model); `src/paa/storage/relational/schema_sqlite.sql:306` (only `embedding_status`); `src/paa/memory/facts.py:1470-1473` (drain selects `pending` only)
- Root cause: `Embedder.model_name` is documented as "meant to be written into the ledger alongside any recall result" (src/paa/storage/vector/embeddings.py:21-24) and `HashEmbedder.MODEL_PREFIX` as "marks the mode in ledger payloads. Grep-able after the fact" (src/paa/storage/vector/embeddings.py:303-304). A repo-wide read shows `model_name` is used only in log lines (runtime.py:1509, src/paa/storage/vector/embeddings.py:423); it is written to no payload, no fact column, and no ledger event. Both embedders emit 384-dim unit vectors by default (config.py:819-821), so a hash→real (or MiniLM→other-384d-model) switch passes every width check (`ensure_collection`, `as_unit_vector`). `drain_pending_embeddings` re-embeds only `embedding_status='pending'` rows; `'indexed'` rows are never revisited, and no CLI/code path re-indexes (grep for `reindex|re-embed` in `src/` returns nothing).
- Trigger: operator adopts ADR-0042's derived image (the documented path out of the hash-embedder recall gap) and restarts; or changes `models.embedding_model` between 384-dim models.
- Expected: per embeddings.py's own contract, the embedding mode is recorded per point/recall and old vectors are identifiable and re-runnable ("A retrieval that happened under the fallback should be identifiable — and re-runnable — after the real model is installed", src/paa/storage/vector/embeddings.py:22-24).
- Actual: old points keep hash-geometry vectors with no marker; queries run under MiniLM; cross-geometry cosines are near-random, so the pre-switch corpus silently vanishes below the 0.75 floor (or occasionally surfaces as confident nonsense), and nothing in the system can detect or repair the state. Even deleting the vector directory does not trigger re-embedding — rows stay `'indexed'` and semantic recall is permanently empty.
- Impact: ADR-0042's adoption workflow delivers none of its promised recall improvement for existing memory, silently; violates the "derived and reconcilable" invariant because there is no reconcile/rebuild mechanism at all.
- Recommended fix: (a) write `model_name` into each point payload (like `__paa_point_id`, via a reserved key) and/or an `embedding_model` column; (b) on boot, if the recorded payload model differs from the live embedder, log a loud warning and expose a `paa memory reindex` command that resets `embedding_status='pending'` for affected rows and rebuilds.
- Missing test: an integration test that ingests with `HashEmbedder`, re-wires `get_embedder` to a different-geometry fake of the same width, and asserts the system detects/reports the mismatch instead of serving mixed results.

### [F-10-03] Duplicate point ids within one `NumpyVectorStore.upsert` batch corrupt the collection persistently
- Severity: Medium
- Confidence: confirmed
- Category: correctness
- Component: storage.vector.numpy_backend
- Location: `src/paa/storage/vector/numpy_backend.py:239-251` (mutation loop; crash at `:247`), `:451-459` (row-count corruption check), `:136-144` (close flushes anyway)
- Root cause: the docstring promises "Validate the whole batch before mutating anything" (numpy_backend.py:224-226) but only vectors are pre-validated. In the mutation loop, the first occurrence of an id takes the append branch and updates `target.index[point_id] = len(target.ids)` *before* the matrix is extended (the vstack happens after the loop, numpy_backend.py:250-251). A second occurrence in the same batch finds `row = N` while `target.matrix` still has `N` rows, so `target.matrix[row] = vector` raises `IndexError` (replicated standalone against the exact branch logic: `IndexError: index 0 is out of bounds for axis 0 with size 0`), leaving `ids`/`payloads`/`index` one row ahead of `matrix`.
- Trigger: any caller passing one batch containing the same id twice (public API surface; current in-repo callers pass distinct fact ids, so the defect is latent).
- Expected: a batch-level error with no mutation (per the stated invariant), or idempotent last-write-wins like `QdrantVectorStore` (duplicate ids produce two `PointStruct`s with the same encoded UUID; Qdrant upserts them as one point and the backend still returns `len(structs)`, qdrant_backend.py:416-445 — itself a divergent count).
- Actual: in-memory inconsistency; on `close()` (which flushes all dirty collections unconditionally) the `.npy` (N rows) and sidecar (N+1 points) are persisted, and every subsequent open raises "vector matrix and payload sidecar disagree on row count; the collection is corrupt" (numpy_backend.py:464-472) — the collection is permanently unloadable.
- Impact: latent data-destroying path from a public method; recovery requires manual file surgery because no rebuild exists (F-10-02).
- Recommended fix: dedup/validate ids within the batch before mutating (apply points in order, last-wins, in memory), or buffer appends and only commit `index`/`ids`/`payloads` after the vstack; also decide and document the duplicate-id return-count parity with Qdrant.
- Missing test: `test_upsert_with_a_duplicate_id_in_one_batch` asserting either StorageError or idempotent replacement, with a reopen proving the collection still loads.

### [F-10-04] NumpyVectorStore has no cross-process guard; concurrent runtimes silently clobber each other's collections
- Severity: Medium
- Confidence: confirmed
- Category: reliability
- Component: storage.vector.numpy_backend
- Location: `src/paa/storage/vector/numpy_backend.py:493-538` (`_flush_one` whole-file `os.replace`, no lock file), contrast `src/paa/storage/vector/qdrant_backend.py:20-22` ("Local mode takes an exclusive file lock… A second QdrantVectorStore on the same path will fail to open")
- Root cause: the numpy backend persists each collection as two whole files replaced atomically per flush, with no advisory lock and no stale-cache detection. Two live `NumpyVectorStore` instances on the same directory each keep their own in-memory matrix; whichever flushes last replaces the other's writes wholesale.
- Trigger: realistic multi-process wiring that already exists — the daemon holds `runtime.vector_store` open (daemon.py:480) while `paa memory drain` (cli/main.py:1680-1731) or the API drain (api/app.py:445-467) builds a second full Runtime with its own store on the same `<home>/state/vectors` path.
- Expected: parity with the Qdrant embedded contract the repo itself documents (second opener fails loudly), or at minimum a lockfile/staleness warning.
- Actual: silent last-writer-wins; facts stay `embedding_status='indexed'` in the relational table, so the durable pending-queue never re-embeds what was lost — the loss is unrecoverable without manual intervention (compounded by F-10-02's missing rebuild path).
- Impact: silent loss of derived index data in a supported deployment shape (CLI/API concurrent with the daemon).
- Recommended fix: take an exclusive lock file in `NumpyVectorStore` (fail like Qdrant embedded), or stat-compare on load and reload on mtime change; document single-process ownership in `from_settings`.
- Missing test: two store instances on one path where instance A upserts+flushes then instance B upserts+flushes; assert A's point survives (fails today) or that B refused to open.

### [F-10-05] `auto` keeps an unusable Qdrant wired after boot observes the failure; recall degrades per-call with warnings only
- Severity: Medium
- Confidence: confirmed
- Category: reliability / ux
- Component: storage.vector factory + runtime wiring
- Location: `src/paa/storage/vector/__init__.py:143-153` (auto picks by importability only) and `:26-29` (documented fallback promise); `src/paa/runtime.py:650-656` (`ensure_rfc_collections` failure → warning, store stays wired); `src/paa/agents/context_agents.py:252-254` (per-call swallow → `[]`)
- Root cause: `backend_vector="auto"` selects Qdrant purely on `qdrant_available()` (import probe). Boot *does* observe unreachability — `ensure_rfc_collections()` fails and logs `runtime.vector_collections_unavailable` — but nothing acts on it: no numpy fallback, no degraded flag. Every later search/upsert fails; `_semantic` swallows each into `[]`, the sink leaves rows `pending` and every drain tick logs `memory.embedding_drain_failed`.
- Trigger: `qdrant_url` set (or embedded dir locked/corrupt) and the substrate down at boot.
- Expected: the module's own contract — "auto … prefers Qdrant and falls back to the brute-force numpy store with a warning" (`src/paa/storage/vector/__init__.py:26-29`) — reads as an availability fallback, not an importability fallback.
- Actual: the runtime boots with a vector store it has already proven unusable, and semantic recall degrades indefinitely with log-only signals.
- Impact: on a server deployment with a dead Qdrant, the numpy backend (which would work fine) is never used; operators get degraded recall with no surfaced state.
- Recommended fix: on boot failure of `ensure_rfc_collections` in auto mode, log and swap to `NumpyVectorStore.from_settings` (different path, so no lock clash); at minimum record a `vector_degraded` runtime flag surfaced in `paa doctor`.
- Missing test: boot with a factory whose `ensure_rfc_collections` raises, asserting the runtime ends with a working vector store (or an explicitly queryable degraded marker).

### [F-10-06] Planner semantic tier serves superseded/deleted facts via payload snapshots; coder tier skips them; reconcile's live set would retain them anyway
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: agents.context_agents vs coder.runtime_tools vs memory.curator
- Location: `src/paa/agents/context_agents.py:273-284` (hydration filters `superseded_by IS NULL`), `src/paa/agents/context_agents.py:324-327` (no-live-row → payload fallback), `:331` (content from `payload["object_value"]`); `src/paa/coder/runtime_tools.py:903-905` (skips superseded); `src/paa/memory/curator.py:511-516` (reconcile live set has no `superseded_by` filter)
- Root cause: `_semantic` treats hydration as an *upgrade* only: a hit whose fact row is gone or superseded is still emitted as a `ContextElement`, using the enqueue-time payload snapshot (`object_value`, frozen confidence defaulting to 0.8, importance 0.5). The coder fallback deliberately does the opposite ("Superseded and deleted hits are skipped", runtime_tools.py:884-886). Separately, the reconcile live set (`WHERE embedding_status = 'indexed'`, curator.py:511-515) includes superseded rows, so even once `retain_only` exists (F-10-01) superseded vectors would be deliberately retained.
- Trigger: any fact supersession (the normal correction path, facts.py:1172-1232) followed by a semantic recall whose query lands near the old statement.
- Expected: one policy for stale hits across consumers; the relational tiers' stated discipline is "Superseded rows are excluded: resurrecting a supersession tail would hand back beliefs a newer version replaced" (facts.py:1343-1344).
- Actual: the planner's context can contain a belief the memory layer has already replaced, ranked by a stale confidence snapshot — the exact failure the relational tiers refuse.
- Impact: planner decisions grounded on stale assertions; divergent behaviour between the two semantic consumers makes the derived-image invariant unverifiable.
- Recommended fix: in `_semantic`, drop hits absent from the hydrated live set (or flag them for the gatherer); decide explicitly whether superseded vectors are retained, and align the reconcile live-set query (`superseded_by IS NULL`) with that decision.
- Missing test: `_semantic` test where the hit's fact is superseded between upsert and query, asserting the element is not returned (or is explicitly flagged), symmetric with `TestRecallVectorFallback`'s superseded test.

### [F-10-07] Tie-breaking at the limit boundary is unspecified and can differ between backends and even between numpy code paths
- Severity: Low
- Confidence: likely
- Category: correctness / determinism
- Component: storage.vector.numpy_backend + qdrant local
- Location: `src/paa/storage/vector/numpy_backend.py:310-314` (argpartition branch) vs `numpy_backend.py:330-335` (argsort branch); `tests/storage/test_vector.py:557-601` (parity suite uses distinct vectors, never ties)
- Root cause: when `subset.size > limit`, `argpartition(-subset, limit-1)[:limit]` selects the boundary members by introselect internals, so which of several equal scores makes the cut is not row order; the `<= limit` branch uses a stable argsort that does preserve row order. Qdrant (local brute force or server HNSW) has its own unspecified tie order. Scores themselves are identical across backends (verified by the parity suite), but *membership at tie boundaries* is not.
- Trigger: duplicate/near-identical content — common under `HashEmbedder` (identical statements produce identical vectors) and after duplicate-merge leaves duplicate vectors (F-10-01) — queried with a small `limit`.
- Expected: invariant from SKILL.md — "Backend swap must not silently change ranking semantics"; the repo's own hot-tier fix (context_agents.py:203-215) shows the project's standard is a total order with an explicit tiebreaker.
- Actual: same query, same data, different backend (or different `limit`) can return a different set of tied facts.
- Impact: non-reproducible recall at boundaries; ledger-replay-style reproducibility claims weaken for the semantic tier.
- Recommended fix: in `_rank`, break ties deterministically by row index (e.g. stable ordering over `(-score, row)`), and document Qdrant's tie behaviour in the store contract; add a tie case to `test_backends_agree_row_for_row`.
- Missing test: a parity test seeding two identical vectors plus one distinct, querying with `limit=2` on both backends and asserting identical id sets under a documented tie rule.

### [F-10-08] Qdrant id mapping canonicalises UUID spellings, so distinct caller ids can collapse on Qdrant but not numpy
- Severity: Low
- Confidence: suspected
- Category: correctness
- Component: storage.vector.qdrant_backend
- Location: `src/paa/storage/vector/qdrant_backend.py:111-116` (`_encode_id` → `str(uuid.UUID(raw))`)
- Root cause: `uuid.UUID()` accepts braced, `urn:`, and uppercase forms and normalises them; two different caller ids that are spellings of the same UUID map to one Qdrant point (silent last-wins on upsert) while `NumpyVectorStore` stores them as two points.
- Trigger: only a caller passing non-canonical UUID spellings; in-repo fact ids are canonical `str(uuid.uuid4())` (facts.py:1075), so currently unreachable.
- Expected: identical id semantics on both backends.
- Actual: divergence exists in the API surface, unreachable from current call sites.
- Impact: none today; a future caller with external (non-canonical) ids would see cross-backend disagreement.
- Recommended fix: in `_encode_id`, pass through only strings already in canonical lowercase-hyphenated form, else uuid5-map; document in the docstring.
- Missing test: `test_qdrant_id_mapping_is_injective_for_distinct_ids` over case/brace variants.

### [F-10-09] `absolute_facts_index` is provisioned every boot but never written or read
- Severity: Low
- Confidence: confirmed
- Category: consistency / roadmap gap
- Component: storage.vector.store / agents.policy
- Location: `src/paa/storage/vector/store.py:146-158` (spec, "Never decays, never pruned"); `src/paa/runtime.py:651` (provisioned via `ensure_rfc_collections`); `src/paa/agents/policy.py:319-337` (anti-goals embedded from config per check, store never consulted)
- Root cause: RFC §3.2's doctrine collection is defined, tested for shape (test_vector.py:613-628), and created at every boot, but no writer or reader exists; the policy agent re-embeds anti-goals from settings on every check instead.
- Trigger: every boot.
- Expected: the collection backs doctrine/anti-goal vectors per RFC §9 (src/paa/storage/vector/store.py:142-146).
- Actual: an always-empty collection; policy pays an embed round-trip (serialized behind the embedder lock) per evaluation.
- Impact: dead infrastructure and wasted per-check compute; misleading for operators inspecting the collection. Not a correctness defect — the anti-goal check works without it.
- Recommended fix: either wire anti-goals into `absolute_facts_index` at boot (embed once, search per check) or stop provisioning it until the RFC item lands.
- Missing test: n/a (roadmap gap).

### [F-10-10] `embedding_status` values `'failed'` and `'skipped'` are schema-valid but unreachable
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: memory creator / relational schema
- Location: `src/paa/storage/relational/schema_sqlite.sql:333` (CHECK constraint, mirrored in schema_postgres.sql:303); `src/paa/memory/creator.py:1534-1535` ("``failed`` is a terminal state"); `src/paa/memory/facts.py:1477-1481` (`mark_embedded` accepts the statuses); the only writers pass the default `'indexed'` (creator.py:1556, :1673)
- Root cause: the documented state machine (pending → indexed | failed | skipped) is half-implemented: failures intentionally stay `pending` (a reasonable decision, creator.py:1568-1570), leaving `failed`/`skipped` as dead enum states with no writer.
- Trigger: an operator queries facts by `embedding_status='failed'` expecting terminal failures.
- Expected: states that exist in the schema and `EMBEDDING_STATUSES` are reachable or removed.
- Actual: unreachable; dashboards built on the enum will never see failures (they look like an ever-growing pending backlog).
- Impact: minor observability mismatch; the backlog gauge is honest, the enum is not.
- Recommended fix: either drop the two states from the CHECK constraint and `EMBEDDING_STATUSES`, or write a distinct status (e.g. `failed` for permanently unembeddable content such as width mismatches) so terminal failures are distinguishable from retryable ones.
- Missing test: n/a (state-machine design).

### [F-10-11] `SentenceTransformerEmbedder._encode` reshape sits outside the error wrapper, so a width surprise escapes as raw `ValueError`
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: storage.vector.embeddings
- Location: `src/paa/storage/vector/embeddings.py:218-235` (try wraps only `model.encode`, `:235` reshapes outside)
- Root cause: `_load` validates the model dimension once at load (src/paa/storage/vector/embeddings.py:201-212), so a mismatched reshape should be impossible — but if `encode` ever returned an inconsistent width for a batch, the `reshape(len(texts), self._dimensions)` raises a bare `ValueError`, breaking the module's contract that encoding failures are `StorageError` (src/paa/storage/vector/embeddings.py:63-65).
- Trigger: hypothetical; guarded today by the load-time check.
- Expected: `StorageError(substrate="embeddings")` for any encode-path failure.
- Actual: `ValueError` would propagate; all current callers catch broad `Exception`, so nothing breaks in practice.
- Impact: error-vocabulary inconsistency only.
- Recommended fix: move the reshape inside the try (or wrap it in its own StorageError conversion).
- Missing test: a fake model returning wrong-width arrays asserting `StorageError`.

### [F-10-12] Hash-fallback impact warning omits the anti-goal threshold calibration
- Severity: Improvement
- Confidence: confirmed
- Category: ux
- Component: storage.vector.embeddings / agents.policy
- Location: `src/paa/storage/vector/embeddings.py:420-432` (impact text covers only `context.relevance_floor`); `src/paa/agents/policy.py:311-318` + `src/paa/config.py:412` (`anti_goal_threshold = 0.82`, applied to hash vectors when the store exists but the embedder is the fallback)
- Root cause: under the hash embedder the anti-goal semantic check silently becomes lexical-overlap matching against a threshold calibrated for a sentence model; the fallback warning's impact statement does not mention it (unlike the relevance_floor, which it does cover).
- Trigger: base-image deployment with anti-goals configured.
- Expected: the "read this before shipping on it" discipline (src/paa/storage/vector/embeddings.py:281-301) applied consistently to every cosine-threshold consumer.
- Actual: policy degradation is invisible in the warning stream.
- Impact: operators can misread degraded anti-goal coverage as full semantic coverage.
- Recommended fix: extend the impact string to name `policy.anti_goal_threshold`; optionally have the policy agent log a one-time degraded-mode line when the live embedder's `model_name` starts with `hash-embedder`.
- Missing test: n/a (message content).

## Tests inspected

- `tests/storage/test_vector.py` (1,066 LOC, read in full): dual-backend parametrised contract suite — lifecycle, width changes, zero/wrong-width/limit/threshold edges, filter semantics (equality/membership/AND/empty/bool/float refusals), upsert/delete/count, persistence across reopen, corrupt-sidecar error vocabulary, sidecar HNSW recording, cross-backend row-for-row parity incl. filters/thresholds/limits (`test_backends_agree_row_for_row`), HashEmbedder unit tests (determinism across processes, unit norms, degenerate inputs, no-semantics pinning), factory selection tests, A5b real-embedder selection test. Gaps: no duplicate-id batch test, no tie case in the parity suite, no threshold-exactly-at-score boundary case, no multi-process case.
- `tests/agents/test_semantic_derivation_p002.py` (752 LOC): real `NumpyVectorStore` + synonym embedder roundtrip for query-time confidence derivation; hydration-failure resilience; unknown-domain handling; touch discipline.
- `tests/agents/test_context_agents.py` (660 LOC): semantic tier via fake vector stores; relevance floor and touch semantics.
- `tests/daemon/test_maintenance_loop.py` (545 LOC): all curator phases; reconcile exercised **only with a fake** exposing `retain_only` (the file itself documents at :125-130 that no shipped store implements it); no-hook skip pinned at :438-455.
- `tests/coder/test_runtime_tools.py` (1,456 LOC, `TestRecallVectorFallback`): real NumpyVectorStore + real VectorEmbeddingSink; degrade halves; keyword-first ordering; superseded hit skipped.
- `tests/memory/test_creator.py` (976 LOC): sink/drain lifecycle incl. short-batch defence, embedder/store raise → stays pending, idempotency, throttle.
- `tests/memory/test_e2e_remember_recall.py` (866 LOC, structure + `_SynonymEmbedder`): e2e remember→recall with real store.
- `tests/daemon/test_drain_e2e.py` (281 LOC): daemon loop drains pending embeddings to `indexed`.

## Conclusions

The vector layer itself is unusually well engineered: shared semantics live in exactly one place (store.py), the numpy math is correct (unit rows ⇒ dot = cosine, clipped, NaN/zero/width refused identically in both backends), embedded-vs-server Qdrant differences are documented honestly, filter semantics are validated upstream precisely where backends could diverge, and a genuinely strong parity suite pins both backends to one behaviour. The numpy persistence and error-vocabulary discipline are solid (atomic replace + corruption surfacing as StorageError, both tested).

The systemic risk is not the backends — it is the **lifecycle gap between the relational truth and the derived index**, which is exactly where ADR-0042's discipline is supposed to hold:

1. Nothing ever deletes a vector in production (F-10-01): the reconcile phase exists but no shipped store implements its only hook.
2. Nothing ever re-embeds (F-10-02): embedder provenance is documented but never persisted, `indexed` rows are never revisited, and no rebuild tool exists — so both an embedder change and any index damage are silent and practically unrecoverable. The invariant "vector index is derived state and reconcilable" is currently aspirational.
3. The two semantic consumers disagree on stale hits (F-10-06): the planner serves superseded statements from payload snapshots while the coder tier skips them.

Additionally, the numpy backend lacks the cross-process protection its Qdrant counterpart documents (F-10-04) in a deployment shape (daemon + CLI/API) the repo itself ships, and a same-batch duplicate id can permanently corrupt a numpy collection (F-10-03).

No Blocker/Critical findings: there is no security exposure, no authoritative-data loss (relational facts are untouched; the ledger spine is independent), and every failure degrades rather than crashes — but the two High findings represent broken core workflows for ADR-0042 adoption and memory correction.

## Unresolved concerns

(for the orchestrator; not verifiable in this environment)

1. **Qdrant server-side `score_threshold` inclusivity and tie order** could not be verified (qdrant-client is not installed here and running the project's tests is out of scope). The parity suite covers thresholds -1.0..1.0 but never a score exactly at the boundary; `src/paa/storage/vector/store.py:22` asserts inclusive behaviour "matching Qdrant's server-side behaviour" — worth one pinned test when the `vector` extra is available.
2. **Embedded Qdrant behaviour under a crash mid-upsert** (local-mode durability) is untestable here; the numpy backend's atomic-replace story does not transfer to Qdrant's own storage.
3. **Skills semantic discovery is dormant**: `SkillRegistry.search` accepts a `SkillVectorStore` protocol (src/paa/skills/registry.py:73-80, 233-262) whose `search(intent, limit=…)` signature no `VectorStore` can satisfy directly, and no production caller passes one. If a skills vector path is planned, it needs an adapter (embed intent → search a skills collection) — cross-module judgement left to the skills auditor.
4. **`_semantic` passes no payload filters** (no `memory_scope` session filter, context_agents.py:259) although the wiring example (`src/paa/storage/vector/__init__.py:18-24`) shows scope filtering; the keyword tier is likewise unscoped, so this looks deliberate — but session-scoped facts from *all* sessions flow into planner context. Flagging for the memory/context auditor to confirm intent.
5. **Score-threshold placement**: the 0.75 relevance floor is applied in the gatherer, not at the store, so both backends always return the raw top-`limit`; consistent across backends, but the `score_threshold` parameter is currently used by no production caller — confirm whether it is contract surface or dead weight.
