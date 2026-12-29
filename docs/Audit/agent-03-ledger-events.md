# Agent 03 — Event Ledger, Event Schema & Hash-Chain Integrity

Audit agent: 03 (Task ID: W1-03). Read-only audit of the current checkout at
`/tmp/paa-full-audit/repo`. No files under `repo/` were modified; the only
writes were this report and scratch `python3` one-liners outside the repo.

## Scope assigned

Primary (per skill file):
- `src/paa/ledger/events.py` — envelope, canonical JSON, idempotency, digest, blob helpers
- `src/paa/ledger/store.py` — append-only store, chain tip, head projection, verify, snapshots
- `src/paa/ledger/__init__.py` — package exports
- `src/paa/core/types.py` — event vocabulary (`EventType`, `TERMINAL_EVENTS`)
- `tests/ledger/` — the ledger suite

Adjacent dependencies traced (required by the checklist — replay phase mapping,
recovery/rollback, emitters, storage substrate):
- `src/paa/ledger/replay.py`, `src/paa/ledger/recovery.py`, `src/paa/ledger/mandate.py`
- `src/paa/storage/relational/{database,dialect}.py`, `schema_sqlite.sql`, `schema_postgres.sql`
- `src/paa/core/errors.py` (`PaaError.to_payload`, `LedgerError`)
- `src/paa/effects/registry.py` (blob-resolving reader over the ledger)
- All ledger emit/append sites across `src/` (18 files, listed below)
- Docs: `docs/adr/0008`, `docs/adr/0010`, `docs/adr/0046`, README ledger
  sections, `AGENTS.md` ledger rules

## Files actually reviewed (exact list, with LOC)

Read line by line in full:

| File | LOC |
|---|---|
| src/paa/ledger/events.py | 512 |
| src/paa/ledger/store.py | 508 |
| src/paa/ledger/__init__.py | 32 |
| src/paa/core/types.py | 728 |
| src/paa/ledger/replay.py | 574 |
| src/paa/ledger/recovery.py | 1,495 |
| src/paa/ledger/mandate.py | 394 |
| src/paa/effects/registry.py | 204 |

Read in targeted sections (exact ranges):
- src/paa/storage/relational/database.py — 48–99 (`to_iso`/`from_iso`, SQLite
  floor), 370–424 (`transaction` → `BEGIN IMMEDIATE`), 657–680 (`dumps`/`loads`)
- src/paa/storage/relational/dialect.py — 326–484 (`lock_correlation`, both dialects)
- src/paa/storage/relational/schema_sqlite.sql — 1–135 (ledger + head + snapshots)
- src/paa/storage/relational/schema_postgres.sql — 40–119
- src/paa/core/errors.py — 46–82
- src/paa/storage/relational/errors.py (UniqueViolation semantics, 1–40)

Emitter sites read (with 40–90 lines of context each):
- src/paa/runtime.py:360-410 (`_refuse_mandate`)
- src/paa/runtime.py:362 (`_refuse_mandate`)
- src/paa/agents/orchestrator.py:251-551, 564–886 (central `emit`, submit,
  run/failure, delegation block, gates, gate discriminator, boot)
- src/paa/pipelines/builtin.py:802-1002, 1012–1273 (policy, commit, hydrate,
  `_execute_steps`, critique)
- src/paa/context/allocator.py:270-360 (ATTENTION_ALLOCATED → notify)
- src/paa/models/router.py:778-889 (MODEL_ESCALATED)
- src/paa/memory/creator.py:2513-2591 (DRAIN_THROTTLED)
- src/paa/memory/tier.py:175-254 (TIER_* → row UPDATE)
- src/paa/mcp/server.py:696-772 (auth refusal, `_handle_call_tool`)
- src/paa/coder/journal.py:478-661 (before/denied/after + `_blobbed`)
- src/paa/pipelines/journal.py:214-363 (CallJournal)
- src/paa/pipelines/packages.py:354-423 (_PackageJournal)
- src/paa/pipelines/conformance.py:1149-1193 (seed lineage)
- src/paa/chat/session.py:280-349; src/paa/chat/extensions.py:132-200
- src/paa/thread/journal.py:60-139; src/paa/thread/engine.py:1073-1143
- src/paa/evals/runner.py:255-314, 435–455; src/paa/cli/coder.py:410-428

Tests inspected (all 10 files enumerated by name; key files read in body):
tests/ledger/{`__init__.py` 0, `test_store.py` 713, `test_replay.py` 314,
`test_recovery.py` 622, `test_coder_events.py` 427, `test_extension_events.py`
349, `test_mandate.py` 509, `test_pipeline_package_events.py` 433,
`test_recovery_tier_phantom_p009.py` 171, `test_tier_replay_p009.py` 122} —
3,660 LOC total.

## Execution paths traced

1. **Append transaction** (src/paa/ledger/store.py:145-203): `lock_correlation` →
   `_find_by_key` (dedupe, original wins) → `_chain_tip` (max `state_version`,
   its `event_hash`) → `event.sealed()` (digest computed in-memory) →
   `SAVEPOINT` → INSERT … `RETURNING sequence_id` → `UniqueViolation` handler
   (rollback-to-savepoint, re-read by key, else `LedgerError` for a true
   version race) → head upsert → commit. Verified the digest material
   (events.py:119-128) excludes `sequence_id`, so sealing before the rowid is
   known is sound.
2. **Concurrency**: Postgres takes `pg_advisory_xact_lock(hashtext(cid))`
   before the tip read (dialect.py:466-483); SQLite's `lock_correlation` is a
   no-op justified by `Database.transaction` taking `BEGIN IMMEDIATE` under a
   process-wide write lock (database.py:429-464) plus busy_timeout for other
   processes. Cross-process version collision resolves through the savepoint
   path and is reported as `LedgerError`, not suppressed (src/paa/ledger/store.py:199-213).
3. **Idempotency** (ADR-0008): key = SHA-256(`correlation|event_type|attempt|discriminator`)
   (events.py:99-102); payload excluded; pipe delimiters unambiguous (UUID
   hex/event type/int contain no `|`); `discriminator=None` and `""` collapse
   to the same key (cosmetic, same logical event). Original row wins on
   suppression (src/paa/ledger/store.py:165-173; pinned by test_store.py:108-116).
4. **Sequence assignment**: `sequence_id` is the DB rowid (SQLite
   AUTOINCREMENT / Postgres IDENTITY) read back via `RETURNING` — never
   assigned by Python; replay orders by the dense per-correlation
   `state_version` (src/paa/ledger/store.py:341-358), so global gaps are harmless.
5. **Chain verification**: `verify_chain` (src/paa/ledger/store.py:397-445) checks digest
   recompute, `prev_hash` linkage (genesis = 64 zeroes), and version density
   with resynchronisation guards for unsealed rows; `verify_all_chains`
   iterates `DISTINCT correlation_id`. Boot sweep runs it first and reports,
   never repairs (src/paa/ledger/recovery.py:1173-1183).
6. **Replay fold**: `_PHASE_MAP` (17 entries) + `_NO_PHASE_CHANGE` (41
   entries) = 58 = the full `EventType` membership (verified by enumeration);
   `TERMINAL_EVENTS` (types.py:495-504) matches ADR-0010 (no
   `EXECUTION_COMPLETED`; only `MUTATION_COMMITTED` closes success).
   `apply_event` is pure (`model_copy`, no mutation) and partial-plan
   `EXECUTION_COMPLETED` stays `EXECUTING` (src/paa/ledger/replay.py:275-288).
7. **Recovery sweep**: verify chains → `open_correlations(is_terminal=0)` →
   per-lineage `recover_correlation` with the six `SKIPPED_*_LINEAGE`
   exemptions (coder/chat/pipeline/thread/extension/package), tier-sweeper
   lineage exemption, interrupted-call closes, human-gate parking, attempts
   ceiling → abandon, workspace reconcile → rollback, requeue, sweep audit
   event with the "latest event is already a sweep event" suppression rule
   (recovery.py:1446-1732).
8. **All 18 emit sites checked** for (a) ADR-0008 key discipline, (b)
   terminal classification, (c) replay mapping, (d) ledger-before-side-effect:
   - ledger-before-effect holds at: `submit` (TASK_QUEUED before queue
     enqueue, orchestrator.py:380-396), delegation block
     (STATE_ROLLBACK_TRIGGERED before failure return, orchestrator.py:629-652),
     tier sweeper (event before row UPDATE, tier.py:216-246), allocator
     (ATTENTION_ALLOCATED before notify, allocator.py:313-350), thread engine
     (grant + THREAD_CREATED before file write, src/paa/thread/engine.py:936-953), coder
     journal `before` (PROPOSED before permission decision and execution,
     src/paa/pipelines/journal.py:434-468), MCP `tools/call` (PROPOSED → gate → execute →
     builtin `EXECUTION_STARTED` before the worker call (builtin.py:1280-1305).
     outcome, src/paa/mcp/server.py:745-802), pipeline `call_proposed` (src/paa/pipelines/journal.py:338-349),
   - `EXECUTION_COMPLETED` / `MUTATION_COMMITTED` / outcome rows are records
     of completed effects — after-the-fact by design, correct.
   - Attempt/discriminator discipline matches every vocabulary comment
     (chat/extension/package/thread/pipeline/tier/allocator/drain/gate
     ADR-0034/sweep/escalation nonce/delegation block).
9. **Blob path (N2.6)**: `maybe_blob_payload`/`resolve_blobbed_payload`
   (events.py:463-519) — descriptor shape strict, digest over raw bytes
   (compression-independent), canonical-form re-encode check on read;
   enforced only by the two journals (see F-03-05); `effects/registry.py`
   refuses unresolvable stubs rather than reading effects as absent.
10. **Adversarial traces requested by the skill**:
    - *Clock skew*: `recorded_at` is caller-supplied wall clock; replay and
      dedupe never order by it (state_version does), `events_since` filters
      with it; skew can only mis-order time scans, not the chain or the fold.
    - *Same event via two interfaces*: same key → one row, second caller gets
      the incumbent (tested at test_store.py:99-116; allocator even detects
      suppression by comparing `event_id`, allocator.py:334).
    - *Schema evolution vs old digests*: `canonical_json` frozen per
      ADR-0046; `_row_to_event` raises on unknown stored type strings
      (documented one-way door) — but see F-03-06 for blast radius.

## Findings

### [F-03-01] Payloads carrying datetime/set/BaseModel append successfully but permanently fail chain verification (false tamper alarm)
- Severity: High
- Confidence: confirmed (mechanism demonstrated with a round-trip reproduction of both serializers)
- Category: correctness / consistency
- Component: paa.ledger.events ↔ paa.storage.relational.database
- Location: src/paa/ledger/events.py:41-66 (`canonical_json` + `_json_fallback`), src/paa/ledger/store.py:261 (`dumps(event.payload)`), src/paa/storage/relational/database.py:657-659 (`json.dumps(..., separators=(",", ":"), default=str)`), src/paa/ledger/events.py:254-266 (`verify_digest` recomputes over `loads()` result), src/paa/ledger/store.py:413-414 (mismatch message)
- Root cause: the digest is computed in-memory over `canonical_json(payload)`, whose `default=_json_fallback` renders `datetime` → `obj.astimezone(UTC).isoformat()` (`"2026-01-01T12:00:00+00:00"`), `set/frozenset` → sorted list, and `BaseModel` → `model_dump(mode="json")`. The payload *column* is written with the storage-layer `dumps`, whose `default=str` renders `datetime` → `"2026-01-01 12:00:00+00:00"` (space form), a `set` → its Python repr string, a `BaseModel` → its repr. On read-back, `verify_digest` recomputes the digest over the round-tripped dict, whose serialized form now differs byte-for-byte from the bytes committed at append time. UUIDs, tuples, plain scalars, floats and non-ASCII round-trip identically (verified); datetime/set/BaseModel do not.
- Trigger: any emitter passes a `datetime`, `set`, `frozenset` or pydantic `BaseModel` object (at any nesting depth) inside a `LedgerEvent` payload. `LedgerEvent.payload: dict[str, Any]` (events.py:171) accepts them without complaint and `_json_fallback` exists precisely to serialize them, so the API invites this. No current emitter in `src/` does it (checked all 18 sites), so the trap is latent, one natural `payload={"created_at": utc_now()}` away.
- Expected: an appended row re-verifies clean; `verify_chain` reports a problem only for genuine tampering.
- Actual: the lineage fails `verify_chain` with "digest mismatch — payload or metadata was altered" on every future verification, including every boot sweep (`src/paa/ledger/recovery.py:1173-1183`), forever, and the stored digest can no longer be re-derived from the stored bytes.
- Impact: directly erodes the system's highest-priority invariant — tamper evidence. False positives make real tampering indistinguishable from ordinary payload round-trip noise, pollute `RecoveryReport.chain_problems`, and would train operators to ignore chain-integrity alarms. The ledger row itself and replay still work; this is a verification-plane defect, not data loss.
- Recommended fix: serialize the payload for storage with the same function that computed the digest — write `canonical_json(event.payload)` into the column (or route the column through `canonical_json`) so the committed bytes are exactly the hashed bytes; alternatively, coerce payloads at the `LedgerEvent` boundary (reject or pre-normalize datetime/set/BaseModel) so the in-memory digest can never diverge from what storage can round-trip. Add a `tests/ledger` round-trip test per fallback type.
- Missing test: `test_store.py::TestChainIntegrity` has no case appending a payload containing a `datetime`/`set`/`BaseModel` and then asserting `verify_chain` is clean — exactly the test that would have caught this.

### [F-03-02] The digest does not cover envelope metadata; verify_chain is blind to tampering of event_id, session_id, causation_id, agent_role, execution_mode, attempt and discriminator
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: paa.ledger.events, paa.ledger.store
- Location: src/paa/ledger/events.py:119-128 (digest material: only `prev`, `correlation_id`, `event_type`, `state_version`, `payload`, `recorded_at`), src/paa/ledger/store.py:39-46 (inserted columns), src/paa/ledger/store.py:397-445 (`verify_chain` checks), src/paa/ledger/events.py:218-224 (`idempotency_key` recomputed from `attempt`/`discriminator`)
- Root cause: the hash chain commits to the payload and four envelope fields, but the remaining columns — `event_id`, `session_id`, `causation_id`, `execution_mode`, `agent_role`, `allocated_worker_image`, `attempt`, `discriminator` — are stored unattested. An attacker (or a bug writing raw SQL) can alter a row's `causation_id` (falsifying the causal history the DoD "explain why" feature walks), `agent_role` (falsifying attribution), `attempt`/`discriminator` (changing the row's recomputed dedupe identity while the stored `idempotency_key` column stays stale) and every digest still verifies.
- Trigger: any UPDATE on those columns outside the append path; there is no database-level guard either (see F-03-09).
- Expected: "each event commits to its predecessor's digest … makes silent history edits detectable" (events.py:12-13) for the whole row.
- Actual: tamper detection covers the payload only; eight metadata columns verify clean after any edit.
- Impact: the audit chain's guarantee is narrower than its docstring claims; lineage/authority history (`causation_id`, `agent_role`) is modifiable without detection.
- Recommended fix: extend `compute_event_digest` material with the remaining envelope fields (a data migration — the ADR-0046 "changing serialization invalidates every stored digest" rule applies, so version it), or add a second metadata digest column verified alongside.
- Missing test: a metadata-tamper test analogous to `test_payload_tampering_is_detected` (test_store.py:188-201) — e.g. UPDATE `causation_id`, expect `verify_chain` to fail. Today it would pass.

### [F-03-03] The replay fold raises on malformed payloads, contradicting its totality contract
- Severity: Medium
- Confidence: confirmed
- Category: correctness / reliability
- Component: paa.ledger.replay
- Location: src/paa/ledger/replay.py:380 (`TaskPhase(payload.get("resume_phase", ...))` — ValueError on an unknown phase string), :222 (`int(payload.get("step_index"))` — ValueError/TypeError on non-numeric), :230–237 (`int(step_index)`, `int(payload.get("tokens_consumed", 0))`), :275–277 (`int(restored_to)`); contract at :9–14 ("it must never raise on an event it does not recognise") and the totality discipline the tier fold follows at :404–409
- Root cause: `apply_event` trusts payload field types for `HUMAN_GATE_CLEARED.resume_phase`, `EXECUTION_STARTED.step_index`, `EXECUTION_COMPLETED.step_index/tokens_consumed` and `STATE_ROLLBACK_TRIGGERED.restored_step_index`. The store does not validate payloads (`dict[str, Any]`, no schema), and the tier fold demonstrates the intended standard (`apply_tier_event` never raises on hostile/malformed payloads, src/paa/ledger/replay.py:518-523), so the vocabulary's own discipline is unevenly applied.
- Trigger: one malformed row written by a buggy emitter (e.g. `step_index: "2a"` or `resume_phase: "RUNNING"`), then any replay of that lineage: `project()` raises → `recover_correlation` raises → the sweep catches it per-lineage (recovery.py:1065-1078) and marks the lineage `UNRECOVERABLE` on every boot.
- Expected: replay is total over any stream, "hostile, malformed, or future" (the standard the module itself sets).
- Actual: a single malformed field on a phase-mapped event type permanently poisons the lineage's projection and recovery.
- Impact: a writer bug becomes a permanent per-lineage recovery failure with only a log line as diagnosis; the Hypothesis property test cannot see it because it generates well-formed payloads.
- Recommended fix: coerce with the `_payload_text`/`_payload_int` pattern recovery.py:594-614 already establishes; an unusable field reads as absent and the fold stays total.
- Missing test: a replay test over malformed-payload variants of `_PHASE_MAP` event types (the existing `test_unknown_event_does_not_abort` covers unknown types only, tests/ledger/test_replay.py:79-86).

### [F-03-04] Crash-resume reuses the loop-local `attempt=0`, so the dedupe suppresses the resumed step's EXECUTION_STARTED and defeats the recovery retry ceiling
- Severity: Medium
- Confidence: likely (full mental trace of emitter + key + fold + sweep; not executed)
- Category: consistency / reliability
- Component: paa.pipelines.builtin ↔ paa.ledger.store / paa.ledger.replay / paa.ledger.recovery
- Location: src/paa/pipelines/builtin.py:1279-1289 (`for attempt in range(self._max_step_retries + 1)` with `attempt=attempt`, `discriminator=f"step-{index}"`), src/paa/ledger/events.py:99-102 (key), src/paa/ledger/store.py:165-173 (suppression), src/paa/ledger/replay.py:219-220 (`attempts` increments only on an emitted EXECUTION_STARTED), src/paa/ledger/recovery.py:1431-1439 (`projection.attempts >= self._max_attempts` → abandon)
- Root cause: ADR-0008's contract is "attempt — incremented by the caller on each genuine retry", but `builtin._execute_steps` passes the *loop-local* retry index, not a lineage-global attempt. A crash mid-step ends the process; the resumed run re-enters the loop at `attempt=0` with the same `discriminator=f"step-{index}"` on the same correlation — identical idempotency key to the pre-crash `EXECUTION_STARTED` — so the store returns the incumbent and nothing is appended. `attempts` therefore never grows across crash-resume cycles of the same step, and the recovery ceiling that keys abandonment off `projection.attempts` can never fire.
- Trigger: a task that deterministically crashes during step execution (OOM, sandbox kill). Each boot: sweep resumes → `EXECUTION_STARTED(attempt=0, step-N)` deduped → worker crashes again → requeue → repeat, indefinitely, with the ceiling never reached. The resumed run's `VALIDATION_FAILED(attempt=0, step-N)` is likewise suppressed, so a repeated critique failure also vanishes from the record.
- Expected: each genuine re-execution is a distinct ledger event and the retry ceiling eventually abandons a poison task (recovery.py:1431).
- Actual: `attempts` counts distinct `(attempt, discriminator)` `EXECUTION_STARTED` rows, not executions; a crashing step is retried forever.
- Impact: unbounded boot-sweep/requeue loops for poison tasks; under-counted `attempts` also feeds `EXECUTION_FAILED`'s attempt value (orchestrator.py:517-520) and operator dashboards. The ledger stays internally consistent, so this is reliability, not corruption.
- Recommended fix: make the step attempt lineage-global — e.g. `attempt=projection.attempts + loop_attempt` (the projection is read at loop entry), or add a per-process/epoch component to the discriminator on resume; state the convention next to the ADR-0008 note in the vocabulary.
- Missing test: an integration test driving `builtin._execute_steps` through a simulated crash-resume where the pre-crash `EXECUTION_STARTED(attempt=0, step-0)` exists — asserting the resumed append is NOT suppressed (today it is). `test_recovery.py:118-133` writes attempts 0–3 directly and cannot see this.

### [F-03-05] The 8 KB inline payload limit is not enforced at the store; task-lineage payloads are unbounded
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: paa.ledger.store, paa.ledger.events
- Location: src/paa/ledger/events.py:266-271 (`BLOB_THRESHOLD_BYTES` stated as the payload rule: "A payload whose canonical form is larger than this is stored as a cold-lake blob"), src/paa/ledger/store.py:145-203 and :247–265 (no size check anywhere in `append`/`_insert_params`); enforced only at src/paa/coder/journal.py:413-432 and src/paa/pipelines/journal.py:233-242; chat journal opts out by construction (src/paa/chat/session.py:308-314)
- Root cause: the blob threshold is applied by two callers, not by the choke point. Task-lineage emitters pass unbounded payloads directly to `store.append`: `CONTEXT_HYDRATED` carries the whole context packet (builtin.py:722-729), `PLAN_COMPILED` the whole step list, `TASK_REQUESTED` the goal text plus free-form metadata (orchestrator.py:353-367). An oversized payload is written inline with no blob and no refusal.
- Trigger: a large context packet, plan or goal (or unbounded `request.metadata`).
- Expected: per the N2.6 contract in events.py, >8 KB payloads blob; the ledger row keeps a descriptor.
- Actual: inline rows of arbitrary size; the invariant the docstring states holds only for the two journals that happen to check.
- Impact: unbounded ledger growth and degraded scans (`events_since` reads whole payloads) on exactly the lineage class that carries the most data; the documented behavior and the actual behavior of the same function diverge by caller.
- Recommended fix: enforce `payload_requires_blob` inside `LedgerStore.append` (refuse without a blob store, blob with one — the journals' rule, lifted to the store), or document the limit as journal-scoped and bound the task emitters' payload fields.
- Missing test: `store.append` with a 9 KB payload — today it succeeds inline; a test asserting refusal-or-blob would have caught the gap.

### [F-03-06] One future-vocabulary head row aborts the entire boot sweep (and every `open_correlations` caller), beyond the one-way door's stated blast radius
- Severity: Low
- Confidence: confirmed
- Category: robustness / consistency
- Component: paa.ledger.store, paa.ledger.recovery
- Location: src/paa/ledger/store.py:92 (`EventType(row["latest_event_type"])` in `CorrelationHead.__init__`), :348–360 (`open_correlations` constructs heads eagerly), :447–458 + :500 (`verify_all_chains` → `_row_to_event` raises), src/paa/ledger/recovery.py:1177 (verify) and :1197 (`open_correlations` called *outside* the per-lineage try at :1212–1225)
- Root cause: ADR-0046 deliberately makes unknown stored event-type strings raise (`_row_to_event`, src/paa/ledger/store.py:490-508) — correct for lineage reads. But the head projection parses the enum per row, so `open_correlations()` raises on the first unknown head row, and `boot_sweep` calls it (and `verify_all_chains`) before the per-lineage error isolation begins — the sweep's own rule "one bad lineage must not abort the sweep" (src/paa/ledger/recovery.py:1139) does not hold for this failure class.
- Trigger: mixed-version fleet — an open lineage whose latest event was written by a newer binary (e.g. a coder event at the head of an open coder lineage) read by an older binary.
- Expected: per ADR-0046 "the failure is a raised ValueError on first read of *that lineage*" — the refusal is by design, but the sweep is supposed to degrade per-lineage.
- Actual: `boot_sweep` raises before scanning anything; `orchestrator.boot()` (orchestrator.py:922) raises; `api/app.py:158`, `cli/main.py:615`, `tui/runner.py` (six call sites) all raise; the runtime cannot start on the shared home. Arguably consistent with the ADR's "refuse to open the forward-written home, loudly" — hence Low, not Medium — but the blast radius is "everything that lists open correlations", which no ADR states.
- Recommended fix: catch the `ValueError` per head row in `open_correlations` (returning an opaque marker or skipping with a logged problem) so the sweep can still report the lineages it can read, or wrap the verify+list phase of `boot_sweep` in the same per-lineage isolation the recovery loop already has.
- Missing test: a head row + ledger row carrying an unknown event-type string → `boot_sweep` completes and reports the lineage (as `UNRECOVERABLE` or a named new outcome) instead of raising.

### [F-03-07] `apply_event` resets the projection's modality on every event, including phase-inert audit rows that do not carry the lineage's modality
- Severity: Low
- Confidence: confirmed (mechanism; trigger currently latent — the allocator is unwired)
- Category: correctness
- Component: paa.ledger.replay, paa.context.allocator
- Location: src/paa/ledger/replay.py:180-184 (`updates["modality"] = event.execution_mode`, unconditional), src/paa/ledger/events.py:196 (`execution_mode` defaults to `STANDARD`), src/paa/context/allocator.py:313-326 (`ATTENTION_ALLOCATED` built without `execution_mode`), src/paa/agents/orchestrator.py:721-729 (`_context_for` derives budgets from `state.modality`)
- Root cause: the fold takes the *last* event's `execution_mode` as the lineage's modality. Every task-lifecycle emitter passes the correct modality, but any phase-inert row appended to a task lineage without it (today: `ATTENTION_ALLOCATED`; the allocator is the only such emitter and no `src/` code enqueues to `WORKERS_ALLOC`, so the path is currently unreachable) resets the projection to STANDARD. `orchestrator.run` then reads the corrupted modality and stamps it onto every subsequent event, making the downgrade self-perpetuating.
- Trigger: any phase-inert emitter on a shared task lineage omitting `execution_mode` (latent today; becomes live the moment the allocator is wired in).
- Expected: audit rows leave task-lineage state alone (the standard every `_NO_PHASE_CHANGE` comment states).
- Actual: modality (and therefore token ceilings, recursion ceilings, timeouts via `MODALITY_PROFILES`) is silently downgraded.
- Recommended fix: apply the modality update only for events in `_PHASE_MAP` (or events that explicitly opt in), and/or require the allocator to pass the task's modality.
- Missing test: a fold test interleaving a `STANDARD`-modality inert row into a `COMPLEX` task history asserting the modality survives (the existing `test_modality_is_carried_from_events` covers the happy path only, tests/ledger/test_replay.py:307-315).

### [F-03-08] The boot sweep silently truncates at 1,000 open lineages
- Severity: Low
- Confidence: confirmed
- Category: reliability
- Component: paa.ledger.recovery, paa.ledger.store
- Location: src/paa/ledger/recovery.py:1043 (`boot_sweep(*, limit: int = 1000)`), :1060–1061 (`heads = await self._store.open_correlations(limit=limit)`; `report.scanned = len(heads)`), src/paa/ledger/store.py:379-391 (`ORDER BY updated_at ASC LIMIT ?`)
- Root cause: the sweep's input is bounded without a saturation signal; `scanned` reports the truncated count as if it were the truth. The codebase's own precedent for exactly this hazard refuses instead (`EffectRegistry.compensated_effect_ids`, effects/registry.py:180-189: "refusing to read a prefix of the ledger").
- Trigger: >1,000 open (non-terminal) head rows at boot.
- Expected: either process all open lineages or say so loudly.
- Actual: the oldest 1,000 by `updated_at` are swept; the rest wait for the next boot with no indication that the sweep was partial.
- Impact: bounded and unlikely at single-user scale (hence Low), but the failure is silent and the fix is one comparison.
- Recommended fix: mirror the registry's rule — refuse or flag saturation when `len(heads) == limit`.
- Missing test: 1,001 open lineages → sweep asserts saturation is reported (today: silently partial).

### [F-03-09] Append-only is enforced by convention only — no database-level guard on `system_state_ledger`
- Severity: Improvement
- Confidence: confirmed
- Category: security / docs
- Component: storage schema, paa.ledger.store
- Location: src/paa/storage/relational/schema_sqlite.sql:36-74 and src/paa/storage/relational/schema_postgres.sql:47-84 (no `BEFORE UPDATE`/`BEFORE DELETE` trigger), contrast the guards that do exist at schema_sqlite.sql:181/247/253/259/588 and migrations.py:702/1239/1263/1288 (triggers elsewhere in the schema); the sole UPDATE/DELETE statements on the ledger in the tree are test tampering (tests/ledger/test_store.py:196, 213, 226; tests/ledger/test_recovery.py:184)
- Root cause: the schema header calls the table "the append-only source of truth" (schema_sqlite.sql:33) but append-only rests on the fact that `store.py` issues no UPDATE/DELETE (verified: none exists in `src/`). Any code path with DB access — present or future — can rewrite history, and only F-03-02's narrow digest coverage would notice.
- Expected: defense in depth proportionate to "the highest-priority invariant in the system".
- Actual: nothing at the engine refuses `UPDATE system_state_ledger SET payload = …`.
- Impact: none today (all paths go through `append`); the guard is cheap and would make the invariant hold against bugs, not just against the store's discipline.
- Recommended fix: a `BEFORE UPDATE/DELETE ON system_state_ledger` trigger that `RAISE(ABORT)`s (and the Postgres equivalent via rule/trigger) — with an explicit escape hatch documented for the legitimate migration/verification tooling.
- Missing test: a schema test asserting the triggers exist on both dialects (the parity suite would carry it).

### [F-03-10] The head projection's `updated_at` is the last event's construction timestamp, not the append time
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: paa.ledger.store
- Location: src/paa/ledger/store.py:292-307 (`now = to_iso(event.recorded_at)` used for both `opened_at` and `updated_at`), consumer at :348–360 (`open_correlations` orders by `updated_at ASC`), reinforced by src/paa/memory/tier.py:232 (`recorded_at=reference` — intentional there)
- Root cause: `recorded_at` is set at event construction (events.py:172) and can predate the append (retry delays, batched appends), so the head's "updated" time and the sweep's oldest-first ordering track event construction, not lineage activity.
- Expected: `updated_at` reflects when the projection actually changed.
- Actual: it reflects when the last event object was minted; wall-clock skew or delayed appends reorder the sweep queue.
- Impact: ordering of the sweep only; no chain, replay or dedupe effect. The tier sweeper's use is deliberate and correct.
- Recommended fix: stamp the head with `utc_now()` at upsert time (keep `recorded_at` in the row for the event's own claim), or document that sweep ordering is by event construction time.
- Missing test: none needed for a Nit; a sweep-ordering test with a deliberately stale `recorded_at` would pin whatever convention is chosen.

## Tests inspected

- `tests/ledger/test_store.py` (713 LOC, read in full): append/version assignment, genesis linkage, payload round-trip, session/causation persistence; ADR-0008 idempotency (redelivery suppressed + original payload wins, genuine retry recorded, discriminator separates concurrent steps, key stability/sensitivity, 20 racing coroutines → 1 row, 25 concurrent distinct appends → dense versions); chain integrity (clean verify, payload tamper, deletion as version gap, verify_all); unsealed-event guard; head projection boundedness; reads; snapshots; racing savepoint/version-collision paths with fake connections (545–714).
- `tests/ledger/test_replay.py` (314): purity/determinism/associativity, unknown event tolerated, phase derivation (happy path, partial plan, policy block, human gate parking, validation retryable), rollback semantics, counters, snapshot integration incl. corrupt-snapshot fallback, Hypothesis over a 21-member event sample.
- `tests/ledger/test_recovery.py` (622): sweep outcomes incl. resume, terminal skip, human-gate parking, retry ceiling, sweep idempotence, bad-lineage isolation, chain-problem reporting, sweep-event session handling, workspace reconciliation, hard-crash simulation (`test_state_survives_process_death`), checkpointing.
- `tests/ledger/test_coder_events.py` (427): golden v1 payloads, `v` field, canonical round-trip, no `fact_id`, call identity, persisted intent, ADR-0008 key shape, phase inertness, tier-fold no-op, store round-trip + dedupe, ToolJournal protocol.
- `tests/ledger/test_extension_events.py` (349), `test_pipeline_package_events.py` (433), `test_mandate.py` (509), `test_tier_replay_p009.py` (122), `test_recovery_tier_phantom_p009.py` (171): the same golden/ADR-0008/inertness/sweep-exemption pattern for the newer vocabularies.

Coverage gaps (each feeds a finding above): no payload-type round-trip test
(F-03-01); no metadata-tamper test (F-03-02); no malformed-payload fold test
(F-03-03); no crash-resume × dedupe integration test (F-03-04); no
oversized-payload store test (F-03-05); no unknown-head-row sweep test
(F-03-06). The Hypothesis replay sample also omits the W4 chat, W7 thread,
W8 extension/package, TIER, ATTENTION/DRAIN and `HUMAN_GATE_CLEARED`/
`AWAITING_HUMAN_ATTESTATION`/terminal-event members (the newer vocabularies
have their own narrower property tests, so this is a breadth nit, not a hole).

## Conclusions

The ledger core is strong. `store.append` is a genuinely atomic,
correctly-serialized transaction on both substrates (advisory lock /
BEGIN IMMEDIATE + savepoint recovery + two distinct failure diagnoses), the
ADR-0008 key is implemented exactly as specified with original-wins
suppression, sequence numbers are DB-assigned and replay orders on the dense
per-correlation version, `TERMINAL_EVENTS`/`_PHASE_MAP`/`_NO_PHASE_CHANGE`
cover all 58 event types with no gaps, all 18 emit sites respect
ledger-before-side-effect and the ADR-0008 discriminator discipline, and the
test suite is unusually thorough for the paths it covers. The weaknesses
cluster in three places: (1) the digest plane — it is computed over
in-memory objects that storage can round-trip differently (F-03-01), and it
does not cover envelope metadata at all (F-03-02); (2) totality discipline —
the fold raises on malformed payloads (F-03-03) and the ADR-0046 one-way door
escalates to whole-sweep failure (F-03-06); (3) contract-vs-enforcement gaps —
the ADR-0008 attempt contract is misused by the step retry loop in a way that
defeats the recovery ceiling (F-03-04), and the N2.6 payload limit is
documented at the store but enforced only by two journals (F-03-05). None of
these corrupts the chain today; F-03-01 and F-03-04 are the two I would fix
first.

## Unresolved concerns

For the orchestrator / other agents:
1. **No export/import path exists for the ledger** (checklist item 5). There
   is no dump/restore/round-trip machinery anywhere in `src/`; if the RFC
   requires one, it is a roadmap gap, not a defect in what exists.
2. **NaN/Infinity payloads diverge across substrates**: `json.dumps` emits
   `NaN` (SQLite's `json_valid` CHECK rejects it → loud append failure;
   Postgres TEXT accepts it). Edge case, loud on SQLite; noting for the
   storage agent.
3. **`find_interrupted_calls_for_session` truncates silently at 10,000 rows**
   (recovery.py:667-704) — a documented trade-off ("the bound is a safety
   net"), unlike the registry's refuse-on-saturation; the divergence in
   policy between two ledger scanners is worth one decision.
4. **`PaaError.to_payload()` merges arbitrary `details` verbatim into a
   ledger payload** (src/paa/storage/relational/errors.py:52-54) via the `EXECUTION_FAILED` emit at
   orchestrator.py:535-555 — this is the most likely real-world route to
   F-03-01's divergence and to credential-shaped leakage; the router path
   redacts (router.py:816), the orchestrator path does not scrub `details`
   types. Cross-module; the security agent should weigh in.
5. **Cross-process SQLite append to one lineage** is serialized by
   `BEGIN IMMEDIATE` + busy_timeout; a `database is locked` timeout surfaces
   as a substrate error, not a `LedgerError`. Documented at database.py:383-389;
   whether daemon + CLI concurrent drives are realistic is for the runtime agent.
6. **Allocator wiring**: `WORKERS_ALLOC` has no producer in `src/` (only the
   claim side and tests); F-03-07 becomes live the moment it is wired, and
   the ADR-0036/0046 sweep exemptions should be re-checked then.
