# Agent 10 Audit Summary — Vector Store, Embeddings & Semantic Retrieval

**Full report:** `agents/agent-10-vector.md` (35,395 bytes) · **Skill:** `skills/agent-10-vector/SKILL.md`

## Scope
Audit Qdrant vs NumPy fallback parity, embedding generation/dimensionality, staleness vs authoritative memory records, deletion, and retrieval correctness.

## Assigned primary scope
- src/paa/storage/vector/
- src/paa/models/embeddings.py
- tests/storage/ (vector tests)
- tests/memory/ (semantic retrieval tests)

## Files reviewed (report lists ~22 referenced entries; exact list in full report)

## Findings summary
**Total: 12** — Medium: 4, Low: 4, High: 2, Nit: 1, Improvement: 1

## Key findings
- **F-10-01** — Vector reconciliation never runs against shipped backends — evicted facts' vectors are retained forever
- **F-10-02** — Embedder provenance is never persisted and there is no re-index path — an embedder switch silently mixes geometries
- **F-10-03** — Duplicate point ids within one `NumpyVectorStore.upsert` batch corrupt the collection persistently
- **F-10-04** — NumpyVectorStore has no cross-process guard; concurrent runtimes silently clobber each other's collections
- **F-10-05** — `auto` keeps an unusable Qdrant wired after boot observes the failure; recall degrades per-call with warnings only
- **F-10-06** — Planner semantic tier serves superseded/deleted facts via payload snapshots; coder tier skips them; reconcile's live set would retain them anyway
- **F-10-07** — Tie-breaking at the limit boundary is unspecified and can differ between backends and even between numpy code paths
- **F-10-08** — Qdrant id mapping canonicalises UUID spellings, so distinct caller ids can collapse on Qdrant but not numpy
- **F-10-09** — `absolute_facts_index` is provisioned every boot but never written or read
- **F-10-10** — `embedding_status` values `'failed'` and `'skipped'` are schema-valid but unreachable
- **F-10-11** — `SentenceTransformerEmbedder._encode` reshape sits outside the error wrapper, so a width surprise escapes as raw `ValueError`
- **F-10-12** — Hash-fallback impact warning omits the anti-goal threshold calibration

## Tests inspected
- `tests/storage/test_vector.py` (1,066 LOC, read in full): dual-backend parametrised contract suite — lifecycle, width changes, zero/wrong-width/limit/threshold edges, filter semantics (equality/membership/AND/empty/bool/float refusals), upsert/delete/count, persistence across reopen, corrupt-sidecar error vocabulary, sidecar HNSW recording, cross-backend row-for-row parity incl. filters/thresholds/limits (`test_backends_agree_row_for_row`), HashEmbedder unit tests (determinism across processes, unit norms, degenerate inputs, no-semantics pinning), factory selection tests, A5b real-embedder selection test. Gaps: no duplicate-id batch test, no tie case in the parity suite, no threshold-exactly-at-score boundary case, no multi-process case.
- `tests/agents/test_semantic_derivation_p002.py` ...

## Conclusions
The vector layer itself is unusually well engineered: shared semantics live in exactly one place (store.py), the numpy math is correct (unit rows ⇒ dot = cosine, clipped, NaN/zero/width refused identically in both backends), embedded-vs-server Qdrant differences are documented honestly, filter semantics are validated upstream precisely where backends could diverge, and a genuinely strong parity suite pins both backends to one behaviour. The numpy persistence and error-vocabulary discipline are solid (atomic replace + corruption surfacing as StorageError, both tested).

The systemic risk is not the backends — it is the **lifecycle gap between the relational truth and the derived index**, which is exactly where ADR-0042's discipline is supposed to hold:

1. Nothing ever deletes a vector in production (F-10-01): the reconcile phase exists but no shipped store implements its only hook.
2. Nothing ever re-embeds (F-10-02): embedder provenance is documented but never persisted, `indexed` rows are never revisited, and no rebuild tool exists — so both an embedder change and any index damage are silent and practically unrecoverable. The invariant "vector index is derived state and reconcilable" is currently aspirational.
3. The two semantic consumers disagree on stale hits (F-10-06): the planner serves superseded statements from payload snapshots while the coder tier skips them.

Additionally, the numpy backend lacks the cross-process protection its Qdrant counterpart documents (F-10-...
