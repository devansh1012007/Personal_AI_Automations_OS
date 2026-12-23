# Agent 07 — Memory Architecture & Fact Management

## Scope assigned

- `src/paa/memory/` (tier.py primary is agent-04's; traced call sites here)
- `src/paa/cli/` memory commands (`facts`/`search`/`signals`/`drain`/`world-model`)
- `tests/memory/`
- Cross-cutting traces required by the skill: cold-lake→materialization order, dedup/normalisation parity (ADR-0029/0044), contradiction correctness, decay boundaries, confidence arithmetic, domain routing, provenance, true deletion, retrieval determinism, backend switch, drain/growth semantics.

## Files actually reviewed (exact list, with LOC)

Fully read (line by line):

| File | LOC |
|---|---|
| src/paa/memory/facts.py | 1312 |
| src/paa/memory/creator.py | 2114 |
| src/paa/memory/contradiction.py | 281 |
| src/paa/memory/curator.py | 570 |
| src/paa/memory/decay.py | 326 |
| src/paa/memory/domains.py | 335 |
| src/paa/memory/tier.py | 278 |
| src/paa/memory/touch.py | 48 |
| src/paa/memory/world_model.py | 508 |
| src/paa/memory/__init__.py | 101 |
| src/paa/storage/coldlake/signals.py | 471 |
| src/paa/storage/relational/like.py | 227 |
| src/paa/storage/relational/errors.py | 181 |

Read in the relevant parts (cited regions read directly; rest skimmed for context):

| File | LOC (whole file) |
|---|---|
| src/paa/storage/relational/dialect.py | 583 |
| src/paa/storage/relational/database.py | 680 |
| src/paa/storage/relational/postgres.py | 980 |
| src/paa/storage/relational/migrations.py | 2380 (v6 stored-normalisation backfill region) |
| src/paa/storage/relational/schema_sqlite.sql | (hot serving + cold lake DDL) |
| src/paa/storage/relational/schema_postgres.sql | (hot serving DDL) |
| src/paa/storage/graph/sqlite_backend.py | 542 (entity second-writer region) |
| src/paa/storage/vector/store.py | 531 (collection specs) |
| src/paa/coder/runtime_tools.py | 976 (`remember_fact`, `recall_facts`, helpers) |
| src/paa/cli/main.py | 1395 (memory command block 760–1008) |
| src/paa/api/app.py | 404 (memory routes 203–318) |
| src/paa/chat/loop.py | 1147 (`remember`, `_consult_semantic`, quarantine filter) |
| src/paa/chat/service.py | 327 (signal-repo construction) |
| src/paa/mcp/server.py | 1310 (`_tool_memory_remember`, memory_search) |
| src/paa/runtime.py | 977 (`_build_memory_creator`) |
| src/paa/daemon.py | 483 (loops + `_run_curation_tick`) |
| src/paa/config.py | 1029 (Memory/Tier/VaultSync settings) |
| src/paa/agents/context_agents.py | 478 (hot-facts tier query) |

Docs read as required: ADR-0022, ADR-0029, ADR-0038, ADR-0044, docs/memory-polish/plans/Plan1.md.

## Execution paths traced

1. **Write-through-cold-lake order**: `api/app.py:203-222` → `SignalRepository.record` (idempotent on `(channel, external_id)`, JSON-validated pre-insert, CAS offload >64 KB) → daemon `_ingestion_loop` (`daemon.py:239-257`) → `MemoryCreator.run_batch` → `_claim` (SELECT+UPDATE in one tx) → extract → resolve → conflict check → `_commit` (entities + facts + `sync_status='processed'` in **one** transaction) → `_enqueue_embeddings` (pending = durable queue). Order is enforced; the coder tool path (`runtime_tools.py:540-646`) additionally takes a single-row claim, releases on failure, and waits out a lost race — matches ADR-0022 exactly.
2. **Chat remember**: `chat/loop.py:618-689` — lake row per turn; assistant turns episodic-only (marked processed without extraction); degrade path when the signal repo is absent (see F-07-02).
3. **MCP memory_remember**: `mcp/server.py:909-958` — same shape, same degrade path.
4. **Entity resolution ladder**: exact (`canonical_name_norm`) → alias (`aliases_norm` expansion) → fuzzy (phrase pass, then broad pass as a *gate* decision; count-proxy order, Python Jaccard gate, `>=` last-max tie-break over a total order) — both dialects verified against ADR-0029 decisions 1–9 and ADR-0044 stored normalisation (norm columns written by `facts.py:446-447`, read at `facts.py:594/636`; FTS triggers index norm text, `schema_sqlite.sql:247-264`; v6 Python backfill `migrations.py:1343-1420`; graph second writer honours the fold, `src/paa/storage/graph/sqlite_backend.py:95-104`).
5. **Contradiction**: `creator._detect_conflicts` → `find_incumbents` → `assess` (similarity pinned 1.0, value divergence from trigram) → `quarantine` (buffer insert + incumbent degrade in one tx). `resolve`/`open_conflicts` traced — see F-07-03/04/05.
6. **Decay/eviction**: derived-confidence read path (`_to_fact`), keyset-paginated sweep, strict `<` floor comparison, archive-before-delete, `touch`/`touch_many` recall clocks — see F-07-07/09.
7. **Tier sweeper call sites**: `curator.py:166-171` (construction, dry-run from global settings) and `curator.py:272-274` (decay-phase composition); ledger-before-move and one-rung-per-tick verified; tier tests noted under agent-04's scope.
8. **Curator phases**: decay→prune-edges→consolidate→orphans→reconcile-vectors→analyze; budget-between-phases; dry-run preview gating; empty-index orphan guard; cost-gate keyset cursor fix for PG.
9. **Retrieval surfaces**: CLI `facts`/`search`, API `/memory/facts|search|signals|drain`, coder `recall_facts` (3 tiers), chat `_consult_semantic`, context `_hot_facts`; `touch_recalled` unified; ranking determinism (id-ordered pool + Python sort) verified.
10. **World model fence**: marker hygiene, hash-record conflict check (adopt-on-first-write trade-off), atomic write, marker-injection rejection at the boundary; `_MARKER_INJECTION` scan in the creator keeps signal text from carrying fence markers.

## Findings

### [F-07-01] `search_facts_by_text` statement arm is type-invalid on PostgreSQL (COALESCE(text, uuid))
- Severity: High
- Confidence: likely (static analysis; not executable here — no PG, no test run)
- Category: correctness / backend-switch survivability
- Component: memory/facts.py
- Location: src/paa/memory/facts.py:1155-1160 (statement arm), with DDL src/paa/storage/relational/schema_postgres.sql:236-237 (id UUID, entity_id UUID, canonical_name TEXT)
- Root cause: the third LIKE arm renders the fact statement as `COALESCE(e.canonical_name, f.entity_id) || ' ' || ...`. On SQLite both are TEXT so it works; on PostgreSQL `COALESCE` cannot match TEXT and UUID (only explicit casts are allowed between them), so the server raises a type-resolution error (SQLSTATE 42804) before the query runs. 42804 is in none of `postgres.py`'s classification sets (`postgres.py:141-193`), so it surfaces as an unclassified `StorageError`, not even a fail-closed `QueryRejected`. (Since the audit: the re-pinned arm at `facts.py:1155-1160` now renders `COALESCE(e.canonical_name_norm, e.canonical_name, CAST(f.entity_id AS TEXT)) || ' ' || ...` — the CAST fix and migration v8's stored folds landed after the snapshot, so the quote above is the audited revision's shape.)
- Trigger: any keyword fact search on the server substrate: CLI `paa memory search` (cli/main.py:1431-1435), API `GET /memory/search` (api/app.py:260), coder `recall_facts` tier 2 (runtime_tools.py:820), chat `_consult_semantic` (chat/loop.py:796), MCP memory search (mcp/server.py:889).
- Expected: keyword recall answers on both substrates (ADR-0029's core promise: same answer on both).
- Actual: on PostgreSQL every keyword search raises; on coder recall the exception propagates past the vector-fallback guard (only `_vector_fallback` is guarded, runtime_tools.py:897), so the tool errors instead of degrading.
- Impact: a backend switch to Postgres breaks keyword recall across every surface; only entity-name recall and (if wired) the vector tier survive. CI cannot see it: every test that exercises this path (tests/coder/test_runtime_tools.py:739-812, tests/memory/test_facts.py) runs SQLite only; `tests/storage/test_entity_parity.py` covers entity resolution, not fact search.
- Recommended fix: `COALESCE(e.canonical_name, f.entity_id::text)` (SQLite ignores the no-op on TEXT ids, or gate it via the dialect seam like `scalar_max`). Add a PG-gated parity test asserting `search_facts_by_text` returns the same rows on both substrates.
- Missing test: `tests/storage/test_entity_parity.py::TestFactSearchParity` (requires_postgres) running one search over a seeded corpus on both engines.

### [F-07-02] The documented no-cold-lake memory degrade path crashes with `KeyError('id')`
- Severity: Medium
- Confidence: confirmed
- Category: correctness
- Component: memory/creator.py (consumed by chat + mcp)
- Location: src/paa/chat/loop.py:672-700 and src/paa/mcp/server.py:977-992 call `process_signal(payload_mapping)`; src/paa/memory/creator.py:1834 → 1712–1730 (`_envelope_from_row`, `signal_id = str(row["id"])` at 1730)
- Root cause: `process_signal` accepts `Mapping`, but `_load` treats every non-envelope mapping as a *cold-lake row*: it reads `row["id"]` unconditionally. The chat/MCP degrade payloads (`{"session_id","turn_id","role","text"[,"provenance"]}`) have no `id` key, so the call raises `KeyError('id')` before extraction ever runs.
- Trigger: any remember when `SignalRepository` construction failed (`chat/service.py:158-164`) or the MCP server was built without signals — the exact "degrade-never-raise" branch both callers document.
- Expected: per the docstrings, "the semantic path still runs on the bare payload envelope" — text extracted, facts written, outcome reported.
- Actual: the memory write dies with an unexpected KeyError; chat turn / MCP tool errors; the assertion is lost.
- Impact: silent memory loss plus a confusing crash precisely in the degraded configuration where operators have no cold lake; contradicts the degrade-never-raise contract both call sites state.
- Recommended fix: give `_load`/`process_signal` a real bare-payload contract (build a `SignalEnvelope(id=ephemeral, persisted=False, payload=mapping, raw=canonical_json(mapping), ...)`), or have the callers wrap the payload as `{"raw_payload": dumps(payload)}`. Then extraction and the quarantined/malformed containment rules apply unchanged.
- Missing test: `tests/chat` harness already accepts `signals=None` (tests/chat/conftest.py:98) but no test passes it; a `test_remember_without_cold_lake_writes_facts` would have caught this immediately.

### [F-07-03] Conflict scoring defends the incumbent with its stored C₀, never its decayed confidence — contradicting the module's own contract
- Current status: **Fixed by PR #65**. `find_incumbents` now computes effective confidence using the injected clock and each fact's domain decay policy. The root-cause notes below preserve the original audit finding.
- Severity: Medium
- Confidence: confirmed
- Category: correctness / consistency
- Component: memory/contradiction.py + memory/facts.py
- Location: src/paa/memory/contradiction.py:151-188 (`find_incumbents` SELECT — selects `last_queried_at` but computes no decayed confidence), 191–205 (`assess` falls back to `initial_confidence`); contract stated at src/paa/memory/facts.py:326-332 (`Fact.as_dict`: "the *decayed* value wins — a stale incumbent should not defend its position with a confidence it no longer has")
- Root cause: `find_incumbents` returns raw rows with `initial_confidence` only; `assess` reads `incumbent.get("confidence", incumbent.get("initial_confidence", 1.0))`. The challenger dict (`src/paa/memory/creator.py:2163-2173`) carries both keys, but the incumbent never gets a decayed `confidence`, so the fallback key wins. `last_queried_at` is even selected — evidently for exactly this derivation — and then ignored.
- Trigger: any signal whose candidate shares (entity_id, predicate) with a stale incumbent (long `last_queried_at`, decayed effective confidence well below C₀).
- Expected: per the documented contract, the harmonic mean uses the incumbent's *current* confidence, so a long-idle belief pages fewer humans.
- Actual: the incumbent defends its position at full C₀ forever; e.g. a tool-domain fact with C₀=0.95 unrecalled for 90 days (λ=0.05) has effective confidence ≈0.004 yet still scores `0.95 × divergence` and quarantines the challenger.
- Impact: over-quarantine grows with corpus age: old unrecalled facts block new assertions indefinitely; the RFC's "confidence scores the contradiction" intent is not realised on the live path.
- Recommended fix: compute `effective_confidence(initial_confidence, last_queried_at, memory_domain)` in `find_incumbents` (or `assess`) and put it under the `confidence` key, honouring `Fact.as_dict`'s stated precedence.
- Missing test: a `test_creator.py` case with an incumbent aged past its decay horizon asserting the conflict score uses the decayed value.

### [F-07-04] The human tie-break loop is dead code: `ContradictionDetector.resolve` has no caller, and `resolution="challenger"` can never materialise anything
- Severity: Medium
- Confidence: confirmed (no callers anywhere in src or tests)
- Category: correctness / roadmap gap
- Component: memory/contradiction.py
- Location: src/paa/memory/contradiction.py:275-340 (`resolve`); buffer schema src/paa/storage/relational/schema_sqlite.sql:329-345; only live consumers of the buffer are read-only (chat/loop.py:820-841, tui/chat/wiring.py:227-235)
- Root cause: the third LIKE arm renders the fact statement as `COALESCE(e.canonical_name, f.entity_id) || ' ' || ...`. On SQLite both are TEXT so it works; on PostgreSQL `COALESCE` cannot match TEXT and UUID (only explicit casts are allowed between them), so the server raises a type-resolution error (SQLSTATE 42804) before the query runs. 42804 is in none of `postgres.py`'s classification sets (`postgres.py:141-193`), so it surfaces as an unclassified `StorageError`, not even a fail-closed `QueryRejected`. (Since the audit: the re-pinned arm at `facts.py:1155-1160` now renders `COALESCE(e.canonical_name_norm, e.canonical_name, CAST(f.entity_id AS TEXT)) || ' ' || ...` — the CAST fix and migration v8's stored folds landed after the snapshot, so the quote above is the audited revision's shape.)
- Trigger: any keyword fact search on the server substrate: CLI `paa memory search` (cli/main.py:1431-1435), API `GET /memory/search` (api/app.py:260), coder `recall_facts` tier 2 (runtime_tools.py:820), chat `_consult_semantic` (chat/loop.py:796), MCP memory search (mcp/server.py:889).
- Root cause: quarantine writes both records into `hot_serving_unresolved_buffer` and degrades the incumbent, but no CLI command, API route, TUI action or curator phase ever calls `resolve`. The buffer only ever drains if someone edits the DB by hand. Worse, `resolve`'s `"challenger"` branch (and the challenger half of `"both"`) restores/deletes the incumbent but **never writes the challenger fact** — the challenger exists only as a JSON blob in the buffer row (`_challenger_of` gives it `id=None`, src/paa/memory/creator.py:2163-2173), so even a manual tie-break for the challenger leaves memory with the incumbent degraded to 0.2 and no challenger anywhere.
- Trigger: any quarantined contradiction (the RFC §4.2 protocol's step 4).
- Expected: a human can enact the tie-break; the chosen record ends up in hot serving.
- Actual: the human has no tool; the buffer grows unboundedly; the degraded incumbent sits at 0.2 forever; quarantined-incumbent ids are excluded from chat semantic recall (chat/loop.py:772-779) while remaining visible to every other recall surface.
- Impact: the contradiction protocol terminates only outside the system; "the runtime never picks a winner" is honoured, but nobody can pick one either — quarantine becomes a one-way trap.
- Recommended fix: wire `resolve` to a CLI command (`paa memory conflicts`/`resolve`) or an API route; implement the `challenger`/`both` branches by re-materialising the challenger through the creator (which also re-runs containment), not by raw SQL.
- Missing test: any test calling `resolve` — there are none.

### [F-07-05] Quarantine mutates stored `initial_confidence` with no replayable record, so the ADR-0022 rebuild procedure does not reproduce memory
- Severity: Medium
- Confidence: likely
- Category: consistency (replayability)
- Component: memory/contradiction.py + memory/creator.py
- Location: src/paa/memory/contradiction.py:251-255 (in-place `UPDATE ... SET initial_confidence = 0.20`); rebuild procedure promised in docs/adr/0022-coder-memory-writes.md ("wipe hot serving, put the cold-lake rows back to `unprocessed` and replay them through the creator, and the same facts come back") and creator.py:7-12 (determinism claim)
- Root cause: extraction is deterministic, but materialisation is gated on mutable relational state. Quarantine degrades the incumbent's stored C₀ *outside* the cold-lake/ledger record (the buffer row snapshots the pre-degradation JSON, but replay never reads the buffer). On a replay, either the incumbent is already degraded (conflict score now `harmonic(0.2, C_new) × divergence` — usually below the 0.75 threshold → the challenger is *written*, where the first run quarantined it) or evicted/merged by the curator (same divergence).
- Trigger: wipe-and-replay of a hot set containing any historical quarantine; or the documented manual rebuild.
- Expected: replayed cold-lake rows re-derive the same hot state (ADR-0022's consequence paragraph).
- Actual: post-quarantine signals flip from quarantined to processed on replay; the fact set differs and nothing reconciles it.
- Impact: the "hot serving is derived" invariant has a real exception exactly where the system says humans are in the loop; operators auditing a rebuild will see silently different memory.
- Recommended fix: record the quarantine durably where replay can find it (e.g. stamp the degraded row's provenance with the buffer id and have the creator honour it, or persist a quarantine-decision record keyed by the extracted (entity,predicate,value)), or document in ADR-0022 that quarantined history is not replay-faithful.
- Missing test: a rebuild test that quarantines a signal, wipes hot serving, resets statuses and replays, asserting the outcome set matches.

### [F-07-06] The batch claim is only atomic on SQLite; on PostgreSQL two concurrent drains double-process signals into duplicate facts
- Current status: **Fixed by PR #65**. `_claim` returns only candidates whose conditional status update reports exactly one affected row; the root-cause notes below preserve the original audit finding.
- Severity: Medium
- Confidence: likely
- Category: correctness (backend-switch survivability)
- Component: memory/creator.py
- Location: src/paa/memory/creator.py:1479-1521 (`_claim`: SELECT + conditional executemany, rowcount never checked; SQLite takes `BEGIN IMMEDIATE` at database.py:398; PostgreSQL uses pool-default isolation, postgres.py:522-553)
- Root cause: the docstring's atomicity argument ("Under `BEGIN IMMEDIATE` that makes the claim atomic against any other writer") is SQLite-only. On PostgreSQL, two `run_batch` callers (the daemon's 1 Hz loop plus operator `POST /memory/drain` or `paa memory drain`) can both SELECT the same `unprocessed` rows under READ COMMITTED; the loser's conditional UPDATE then matches 0 rows — and that rowcount is never verified — so the loser proceeds to extract and commit **all** of them again (facts are append-only; `add_fact` mints new UUIDs).
- Trigger: two drains racing on the server substrate; the daemon makes one contender run permanently.
- Expected: exactly one writer per signal (ADR-0022: "Whoever wins writes the facts; the loser writes nothing").
- Actual: duplicated facts with identical provenance; both sets enqueued for embedding; self-heals only when the nightly consolidation merges exact duplicates (curator.py:301-362) — and vector recall can serve both copies until then.
- Impact: duplicate memory under concurrent load on the server substrate; the same two-substrates-one-answer class ADR-0029 exists to prevent.
- Recommended fix: verify the claim per row (the coder tool already does this at runtime_tools.py:602-607) and drop the rows it did not win; or use `SELECT ... FOR UPDATE SKIP LOCKED` via the dialect seam.
- Missing test: a two-creator concurrent `run_batch` test on the server substrate (the SQLite case is safe by locking, so the default suite cannot see this).

### [F-07-07] Zero-floor domains are unevictable by construction, and the declared VOLATILE mechanism is not enforced for relational rows
- Severity: Medium
- Confidence: confirmed (semantics); limited scope (needs those domains written)
- Category: correctness / growth
- Component: memory/domains.py + memory/decay.py
- Location: src/paa/memory/domains.py:139-141 (WORKING λ=0, floor 0.0), 171–177 (TASK, SESSION), 235–237 (OPERATIONAL λ=1.0, floor 0.0), 238–247 (ENVIRONMENTAL, WORKSPACE); eviction comparison src/paa/memory/decay.py:258-261 (`if confidence < threshold`); creator admits these domains from payloads (creator.py:819-835 validates the name, then `add_fact` writes the row)
- Root cause: two things. (1) `prune_floor=0.0` with a strict `<` comparison can never fire (confidence ≥ 0 always), so WORKING/TASK/SESSION/ENVIRONMENTAL/WORKSPACE rows are immortal in `hot_serving_active_facts` even though their declared mechanism is VOLATILE ("vanishes on restart, by design"), and OPERATIONAL rows decay to ~0 but can never be evicted. (2) Nothing maps declared mechanism to storage: every domain lands in the same relational table + vector sink, so "volatile" memory is durable and survives restarts.
- Trigger: any signal declaring `domain: "working"` (the ingestion API accepts arbitrary payload mappings; `_domain_of` admits it).
- Expected: domain policies decide lifecycle; volatile domains should not accumulate durable rows.
- Actual: they accumulate forever; nothing errors, the sweep reports nothing, query_facts returns them at min_confidence=0.
- Impact: unbounded growth channel plus a policy table that misleads operators; OPERATIONAL zombies at ~0 confidence permanently cost scan time.
- Recommended fix: either forbid VOLATILE-mechanism domains in `add_fact` (mechanism-aware write gate) or make floor 0 evict at exactly 0 (`<=`), and document the mechanism as vocabulary-only if enforcement is out of scope.
- Missing test: a decay test asserting a WORKING/OPERATIONAL fact's lifecycle ends somewhere (test_decay.py pins only immutable domains).

### [F-07-08] Nightly consolidation hard-deletes duplicate facts, destroying their provenance links
- Current status: **Fixed by PR #65**. Duplicate rows are now retained and linked to the survivor with `superseded_by`; the root-cause notes below preserve the original audit finding.
- Severity: Medium
- Confidence: confirmed
- Category: consistency (provenance)
- Component: memory/curator.py
- Location: src/paa/memory/curator.py:317-383 (merge picks survivor, absorbs use_count/created_at, `DELETE` losers at 357–360); invariant stated at src/paa/memory/facts.py:3-8 ("the old row stays addressable, so the chain of evidence ... can always be walked backwards")
- Root cause: the merge deletes loser rows rather than superseding them (`FactRepository.supersede` exists for exactly this shape, facts.py:896-927, but is never called — see F-07-12). Each deleted loser's `source_signal_id` → cold-lake link vanishes from hot serving; the merged fact carries only the survivor's provenance.
- Trigger: any exact-duplicate pair (the creator never dedupes; ADR-0022 documents this).
- Expected: "why did you think that?" stays answerable for merged memory.
- Actual: the survivor's evidence chain is walkable, the losers' signals become unreachable from memory (the lake rows still exist, but no fact points at them); the losers' embedding points are dropped only at the later reconcile phase, and never if no vector store is attached.
- Impact: provenance holes proportional to duplicate volume; the invariant "every fact carries source provenance" is weakened for the merged row's history.
- Recommended fix: supersede losers into the survivor instead of DELETE (keeps rows addressable, reuses the cycle-checked machinery), or at minimum record the absorbed signal ids in the survivor's provenance blob.
- Missing test: a consolidation test asserting the merged fact can still answer for all source signals (current tests, test_curator.py:75-107, assert counts only).

### [F-07-09] Decay evictions in production delete without the promised cold-lake archive
- Severity: Low
- Confidence: confirmed
- Category: docs / consistency
- Component: memory/decay.py + daemon.py
- Location: src/paa/memory/decay.py:131-137 ("Evicted facts are compressed to a one-line summary in the cold lake before deletion, so nothing is truly lost"); src/paa/daemon.py:377-379 and 425 (`archive_writer=getattr(self._rt, "archive_writer", None)` — Runtime has no such attribute; verified)
- Root cause: the sweeper's archive hook is correctly optional, but the daemon — the only production caller — passes `None` and says so. Eviction therefore hard-DELETEs rows with no eviction summary anywhere (test coverage exists only for the wired case, test_decay.py:299-330).
- Trigger: every decay eviction in daemon mode.
- Expected / Actual: as above. The raw evidence survives via `source_signal_id` → cold lake, so this is doc-honesty rather than data loss; the eviction decision (final confidence) is likewise unrecoverable.
- Impact: an operator reading decay.py believes there is an eviction archive; there is none.
- Recommended fix: wire a real archive writer (SignalRepository-backed) into Runtime, or reword the docstring to "when an archive writer is attached".
- Missing test: a daemon-level test asserting eviction archiving would have forced the wiring decision.

### [F-07-10] `GET /memory/facts?entity=` silently requires the entity UUID; the CLI resolves names but the API does not
- Severity: Low
- Confidence: confirmed
- Category: ux / correctness
- Component: api/app.py
- Location: src/paa/api/app.py:234-252 (`query_facts(entity_id=entity)`, no resolution); contrast cli/main.py:1150-1170 (resolve then query); Plan1.md's success criterion "GET /memory/facts?entity=..." implies a name
- Root cause: the query parameter is bound straight into `f.entity_id = ?`. Entity ids are UUIDs; an entity *name* matches nothing, and the route returns `[]` rather than an error.
- Trigger: any API caller passing a name (the natural reading, and what the CLI teaches).
- Expected: name accepted (or a 404/400 naming the mismatch).
- Actual: silently empty list.
- Impact: integrations get false "no memory" answers; the test fixture masks it (`tests/api/test_memory.py:42-58` seeds canonical_name == entity_id, so name==id in every test).
- Recommended fix: resolve via `resolve_entity` like the CLI (documenting match kind in the response), or rename the parameter to `entity_id` and document the UUID requirement.
- Missing test: an API test seeding a *named* entity (name ≠ id) and querying by name.

### [F-07-11] Case/formatting near-duplicates defeat both the contradiction gate and consolidation
- Severity: Low
- Confidence: confirmed (mechanism)
- Category: correctness (dedup)
- Component: memory/creator.py + memory/curator.py
- Location: divergence=0 when values differ only by case: creator.py:1424-1432 with facts.py:158-211 (trigram_similarity folds case → 1.0); consolidation groups on exact `object_value`: curator.py:330-333
- Trigger: the same assertion arriving as "acme" and "Acme" (verbatim object values; predicates are normalised at creator.py:2172-2180 but values are not).
- Expected: near-duplicates bounded (checklist item 2).
- Actual: both facts stay live forever: contradiction says "identical, no conflict" and consolidation says "different values, not a duplicate". Only byte-identical duplicates merge.
- Impact: slow unbounded near-dup growth; recall ranks both.
- Recommended fix: fold a canonical comparison key (e.g. `fold_case` of the object value) for consolidation grouping, while keeping the raw value for contradiction divergence.
- Missing test: consolidation test with case-differing duplicate values.

### [F-07-12] The supersede chain has no production writer — "facts are never overwritten; new information supersedes" is machinery without a driver
- Severity: Low (Roadmap gap)
- Confidence: confirmed
- Category: roadmap gap
- Component: memory/facts.py
- Location: src/paa/memory/facts.py:921-1003 (`supersede`, `supersession_chain`, `latest_version`); only callers are tests (tests/memory/test_facts.py:461, tests/memory/test_counts_p006.py:39, tests/coder/test_runtime_tools.py:789,1444)
- Root cause: the creator writes append-only or quarantines; the curator deletes; nothing supersedes. The chain-of-evidence-via-`superseded_by` mechanism the module docstring leads with is unreachable from production code.
- Impact: superseded tails can never form (so no recall bug), but the documented behaviour ("new information supersedes old information") does not exist; contradictions below the conflict threshold simply coexist as two live facts.
- Recommended fix: either wire supersede into creator/curator for refinement-type updates (same entity+predicate, similar value → supersede rather than append), or state plainly in facts.py's docstring that supersession is currently test-only infrastructure.
- Missing test: n/a (roadmap).

### [F-07-13] Curator builds the TierSweeper from global settings while memory settings are injectable — settings-source mixing
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: memory/curator.py
- Location: src/paa/memory/curator.py:156-161 (injected `MemorySettings` forwarded to DecaySweeper — the R-W3-002 fix) vs 166–171 (`TierSweeper(db, LedgerStore(db), dry_run=get_settings().tier.dry_run, ...)` — always the global singleton)
- Trigger: a runtime built with non-global Settings whose `tier.dry_run` differs from the process-global.
- Expected: one settings source per constructed subsystem (the codebase's own stated rule, R-W3-002).
- Actual: decay follows the injected settings; tier follows the global.
- Impact: an injected-settings deployment can run the tier sweeper live (or dry) contrary to the Settings its caller holds; no data loss (tier moves are ledger-recorded).
- Recommended fix: accept optional `TierSettings` alongside `settings` and default it to the global only when absent.
- Missing test: curator test with injected settings asserting the tier sweeper's dry_run matches.

### [F-07-14] Repeated conflicts against the same incumbent append duplicate buffer rows
- Severity: Low
- Confidence: confirmed
- Category: correctness (growth)
- Component: memory/contradiction.py
- Location: src/paa/memory/contradiction.py:130-157 (no exclusion of facts already parked in the unresolved buffer) and 191–206 (insert without dedup)
- Trigger: a second challenger for the same (entity,predicate) while the first conflict is still open (likely, given F-07-04 means it stays open).
- Expected: one open conflict per incumbent.
- Actual: a new buffer row per challenger; incumbent re-degraded (idempotent at 0.2).
- Impact: buffer growth; TUI/dashboard quarantine counts inflated; `resolve("neither")` deleting the incumbent leaves sibling rows dangling.
- Recommended fix: skip candidates whose incumbent id already has an unresolved row (`resolved_at IS NULL`).
- Missing test: double-quarantine test.

### [F-07-15] `paa memory facts` fuzzy-resolves silently — facts of a differently-spelled entity are shown as the queried one
- Severity: Nit
- Confidence: confirmed
- Category: ux
- Component: cli/main.py
- Location: src/paa/cli/main.py:1150-1170 (`resolve_entity(entity)` defaults `fuzzy=True`; `Entity.match`/`score` are discarded; the table title echoes the user's spelling)
- Trigger: a typo'd entity name clearing the 0.34 floor.
- Expected: the operator can tell an exact hit from a fuzzy guess (`Entity.match` exists precisely so a fuzzy resolution "does not silently look identical to an exact one", src/paa/memory/facts.py:286-291).
- Actual: no indication; rows may belong to another entity.
- Impact: minor mis-attribution risk in an operator surface.
- Recommended fix: print `match=fuzzy (0.xx)` in the title when `resolved.match != "exact"`.
- Missing test: CLI test asserting the fuzzy disclosure.

### [F-07-16] `_envelope_from_row`'s `check_persistence` parameter is dead
- Severity: Nit
- Confidence: confirmed
- Category: docs
- Component: memory/creator.py
- Location: src/paa/memory/creator.py:1834 (caller passes `check_persistence=True`) and 1712 (signature) — the body never references it
- Trigger: reading the code.
- Expected: a parameter named for a behavioural contract does something (the `persisted` flag is instead inferred from row keys at 1748).
- Actual: dead argument implying a check that does not happen.
- Impact: none at runtime; misleading to maintainers (adjacent to F-07-02's confusion about what `_load` accepts).
- Recommended fix: remove the parameter or implement it.
- Missing test: n/a.

## Tests inspected

- tests/memory/ (7,154 LOC): test_creator.py (extraction, containment, drop counts, sink wiring/drain, first-person mapping, batch isolation — strong); test_decay.py (idle clamping incl. future timestamps, naive rejection, closed-form + hypothesis bounds, keyset batching, archive wiring, explicit-floor env propagation — strong); test_curator.py (phases, empty-index guard, injected floor, budget/resume, phase-failure isolation); test_entity_resolution.py (superset property, fallback-as-gate-decision, alias rung, total order, quoting barrier, NUL/gram refusals, escaped-blob norm, phrase/broad); test_facts.py (upsert idempotence/max-importance/alias-union, decayed min_confidence, NUL refusal, corrupt-row fail-closed, UUID text coercion, supersede chain — test-only, see F-07-12); test_llm_extractor.py (containment + retries); test_tier_sweeper_p009.py + test_tier_vocab_p009.py (ledger-before-move, boundary, crash recovery, dry-run discipline — agent-04's area, read here); test_touch_unification.py; test_counts_p006.py; test_cost_gate_p008.py; test_dual_vault_p010.py; test_world_model.py; test_e2e_remember_recall.py (paraphrase recall, restart, pending gauges, preview gating).
- tests/api/test_memory.py (576 LOC): shaped responses, 429 backpressure, drain isolation, touch-on-recall, invalid status 400 — all against `entity` == id fixtures (see F-07-10).
- tests/cli/test_memory.py (515 LOC): table output, NUL refusal, drain report.
- tests/coder/test_runtime_tools.py (excerpts): cold-lake order, daemon-cannot-reprocess, LIKE-escaping, supersede usage.
- tests/chat/conftest.py: harness accepts `signals=None`; no test uses it (F-07-02's missing test).

Coverage gaps that matter: no PostgreSQL execution of `search_facts_by_text` (F-07-01), no concurrent-drain test (F-07-06), no quarantine-replay test (F-07-05), no `resolve()` test at all (F-07-04), no bare-payload degrade test (F-07-02).

## Conclusions

- The write-through-cold-lake-then-materialize order is genuinely enforced on every writer traced (API, chat, MCP, coder tool): the lake row is JSON-validated and idempotent before anything interprets it, and facts + status flip commit atomically. The one hole is the *documented* no-lake degrade path, which crashes (F-07-02), and the batch claim's atomicity is SQLite-only (F-07-06).
- ADR-0029/0044 normalisation parity is implemented as documented: stored `*_norm` columns are written by both entity writers, read by all three rungs, indexed by FTS triggers, and backfilled in Python by migration v6; the remaining engine-fold LIKE sites (fact search, gatherer, skills) are ADR-0044's recorded open item — but F-07-01 is a *different*, undocumented breakage at one of those sites.
- Confidence arithmetic is clean where it is reachable: NaN/inf cannot be stored (CHECK constraints + `add_fact` validation; SQLite maps NaN to NULL, PG's BETWEEN CHECK rejects it), `_as_confidence` clamps, decay is derived-only and monotone (property-tested), future timestamps clamp to zero idle. The one real arithmetic defect is the incumbent side of conflict scoring (F-07-03).
- Decay cannot make facts unretrievable-but-undeletable for mutable domains with positive floors (the sweep evicts below-floor rows nightly when the curator runs); it *can* for zero-floor domains (F-07-07), and eviction without the archive writer is quieter than documented (F-07-09).
- True deletion spans relational + vector via the reconcile phase and the pending queue; graph edges cascade on entity delete; the cold lake is append-only by design. The unhealed deletions are consolidation losers' provenance (F-07-08) and the quarantine loop that nothing completes (F-07-04/05).
- Cross-references: agent-04's tier replay findings are consistent with what I traced (tier call sites in curator.py:166-171/272–274 behave as the sweeper's contract says; the ledger-before-move discipline is intact here); agent-03's NaN-payload divergence concerns raw_payload JSON — I verified NaN cannot enter `initial_confidence`/`importance` on either substrate, so that divergence is confined to payload/provenance text handling, which is agent-03's report.

## Unresolved concerns

1. **F-07-01 needs one live PostgreSQL query to move from likely → confirmed** (`SELECT ... COALESCE(text_col, uuid_col)`); everything else in the finding is verified in code and DDL.
2. **F-07-06's PG race** depends on psycopg pool isolation defaults (READ COMMITTED); a maintainer may know of an isolation setting applied elsewhere that I did not find.
3. **Whether any deployment writes WORKING/SESSION/TASK-domain facts** (F-07-07's exposure) — the creator admits them, but the chat/API/coder paths I traced never declare those domains; a corpus audit on a live deployment would settle impact.
4. **`WorldModel.update_belief_state` production callers** — ADR-0038 asserts the reflection engine delegates to it; I did not audit the reflection engine (outside scope) and could not verify the delegation; the covering agent should confirm ADR-0038's "dead writer wired" decision landed.
5. **`MemorySettings.decay_sweep_interval_hours` / `curation_window_start_hour` are declared but unwired** in the daemon maintenance loop (daemon.py:197-199 admits this) — flagged for the orchestrator's config-hygiene sweep.
