# Agent 04 — Replay, Projections, Snapshots & Crash Recovery

## Scope assigned

Per `skills/agent-04-replay-recovery/SKILL.md`: `src/paa/ledger/replay.py`, `src/paa/ledger/recovery.py`, `src/paa/pipelines/replay.py`, `src/paa/memory/tier.py`, `tests/core/`, recovery tests in `tests/ledger/`. Required ADR reading: 0010, 0037, 0043; README recovery sections.

## Files actually reviewed (exact list, with LOC)

Primary scope (read line by line, in full):

| File | LOC (wc -l) |
|---|---|
| `src/paa/ledger/replay.py` | 574 |
| `src/paa/ledger/recovery.py` | 1,495 |
| `src/paa/pipelines/replay.py` | 307 |
| `src/paa/memory/tier.py` | 278 |
| `tests/core/test_types.py` | 88 |
| `tests/ledger/test_recovery.py` | 622 |
| `tests/ledger/test_replay.py` | 314 |
| `tests/ledger/test_recovery_tier_phantom_p009.py` | 171 |
| `tests/ledger/test_tier_replay_p009.py` | 122 |

Supporting files (read in full or in the cited sections, to trace context):

| File | LOC | Notes |
|---|---|---|
| `src/paa/ledger/events.py` | 512 | full (idempotency key, blob stubs, hash chain) |
| `src/paa/ledger/store.py` | 508 | full (append txn, head projection, snapshots, verify_chain) |
| `src/paa/core/types.py` | 729 | event registry, `TERMINAL_EVENTS`, all audit vocabularies |
| `src/paa/pipelines/journal.py` | 595 | call journal write + `fold_call_journal` + blob handling |
| `src/paa/coder/journal.py` | 562 | `TOOL_CALL_*` payload contract, discriminators, blob path, preview cap |
| `src/paa/coder/agent.py` (lines 270–425) | 425 total | resume-time reconciliation (`_inject_resume_recovery_note`, `_resume_entry`) |
| `src/paa/memory/domains.py` (TierPolicy, lines 283–336) | — | tier vocabulary + `resolve`/`ttl_for` |
| `src/paa/agents/orchestrator.py` (lines 276–305, 840–928) | 927 total | `emit`, `boot()` |
| `src/paa/runtime.py` (lines 565–751) | 978 total | `RecoveryEngine` wiring, `boot_recovery` |
| `src/paa/cli/main.py` (recover command, lines 388–403) | — | `paa recover` |
| `src/paa/storage/queue/base.py` (lines 140–210) | — | at-least-once claim/ack contract |
| `tests/ledger/test_store.py` (TestSnapshots/TestHeadProjection sections) | 713 total | snapshot + head tests |
| `tests/conftest.py` (FakeSnapshotter, RecordingRequeuer) | — | test doubles |
| `docs/adr/0010`, `docs/adr/0037`, `docs/adr/0043`, `README.md` (recovery sections) | — | required reading |

Cross-checks by targeted grep (caller/wiring verification, not full reads): `save_snapshot`/`load_snapshot` callers, `snapshotter=` wiring, `.checkpoint(` callers, `apply_tier_event` consumers, `verify_chains=`, chat/coder/pipeline discriminator families, `maybe_blob_payload` call sites.

## Execution paths traced

Crash matrix (each cell traced to code):

1. **Before event commit** — nothing persisted; uncommitted txn vanishes (`tests/ledger/test_recovery.py:650-683`, `test_uncommitted_transaction_leaves_no_trace`). Truncated tail = digest/version-gap detected by `verify_chain` (`src/paa/ledger/store.py:397-445`, resync at 433-443), reported not repaired (`src/paa/ledger/recovery.py:1120-1130`).
2. **After commit, before external op** — lineage non-terminal, replayed phase resumable (`src/paa/ledger/replay.py:75-86`), sweep requeues (`recovery.py:1264`).
3. **Before external op** — the ledger-before-side-effect points: coder `before()` (`coder/journal.py:434-468`), pipeline `call_proposed` (`pipelines/journal.py:338-364`), tier sweep (`memory/tier.py:216-234`). All journal intent first.
4. **During external op / after-op-before-ack** — the unknown-outcome core. Sweep closes outcome-less proposals as `FAILED(reason=interrupted)` (`recovery.py:707-743`, `845-880`, `905-938`); classification at sweep time is always `UNKNOWN` (`src/paa/ledger/recovery.py:582-583`, `live_checked=False`); pipeline re-run answers from the journal — COMPLETED served (`pipelines/replay.py:169-182`), mutating-unknown → `OUTCOME_UNKNOWN` never auto-repeat (`pipelines/replay.py:215-224`), pure `think` may re-execute (`pipelines/replay.py:90`, `187-188`); coder resume computes the precise APPLIED/NOT_APPLIED/UNKNOWN verdict and injects a do-not-re-run note (`coder/agent.py:310-384`).
5. **During projection update (head upsert)** — insert + head upsert share one transaction (`src/paa/ledger/store.py:155-221`), so head lag is only possible via external corruption; `ALREADY_TERMINAL` repair is defensive (`recovery.py:1100-1104`, `1394-1399`).
6. **During snapshot** — `save_snapshot` is a single atomic UPSERT (`src/paa/ledger/store.py:530-543`) — but has **zero production callers** (see F-04-08); the path is dormant.
7. **During tier move** — event before row move, conditional `WHERE id = ? AND tier = ?` (`memory/tier.py:216-246`); crash between leaves event-without-move which the next tick completes via store dedupe (`fact_id+to_tier` discriminator, `src/paa/memory/tier.py:245`). Verified idempotent, no double-archive.
8. **During recovery itself** — closes dedupe by ADR-0008 key (discriminators match the journals: `session:call_id:FAILED` `recovery.py:740` vs `coder/journal.py:124`; `call:<seq>:FAILED` `src/paa/ledger/recovery.py:934` vs `pipelines/journal.py:429`; `<turn_id>:FAILED` `recovery.py:929` vs `chat/session.py:126-140`); audit event gated on "latest is already a recovery event" (`recovery.py:1291-1295`) plus discriminator `sweep-v{state_version}` (`recovery.py:1308`); `_requeue` is NOT gated (see F-04-06). Sweep idempotency test `tests/ledger/test_recovery.py:135-152`.

Other traced paths: exemption ladder for tier/coder/chat/pipeline/thread/extension/package lineages (`recovery.py:1106-1230`); retry-ceiling abandon (`recovery.py:1246-1254`); human-gate parking (`recovery.py:1234-1244` — a crash is never consent); drift detection/restore (`recovery.py:1321-1363`); `project()` snapshot fallback (`src/paa/ledger/replay.py:577-605`); `apply_tier_event` totality (`src/paa/ledger/replay.py:375-446`); `find_interrupted_calls` order-independence (`recovery.py:617-664`); `fold_call_journal` precedence and blob recovery (`pipelines/journal.py:494-583`).

Registry cross-check (checklist item 2): 58 `EventType` members (`core/types.py:122-457`); 17 in `_PHASE_MAP` (`src/paa/ledger/replay.py:150-168`), 41 in `_NO_PHASE_CHANGE` (`src/paa/ledger/replay.py:510-554`) — **every current member is mapped; none silently falls into `unknown_events`**. All six `TERMINAL_EVENTS` members (`core/types.py:471-480`) map to terminal phases in `_PHASE_MAP`; `EXECUTION_COMPLETED` correctly not terminal (ADR-0010). Unknown event types are recorded in `TaskProjection.unknown_events` and warned, never fatal (`src/paa/ledger/replay.py:189-197`).

## Findings

### [F-04-01] Boot sweep re-scans a forever-growing set of permanently-open audit lineages; the 1,000-row head cut can silently skip real resumable tasks
- Severity: High
- Confidence: confirmed
- Category: correctness / performance
- Component: ledger.recovery, ledger.store
- Location: `src/paa/ledger/store.py:379-391` (`open_correlations`: `WHERE is_terminal = 0 ORDER BY updated_at ASC LIMIT ?`); `src/paa/ledger/recovery.py:1043-1066` (`boot_sweep(limit=1000)`); `src/paa/core/types.py:471-480` (`TERMINAL_EVENTS` has no chat/coder/pipeline/thread/extension/package/tier members); `src/paa/ledger/recovery.py:121-242` (every `SKIPPED_*` outcome leaves the head open); `tests/ledger/test_recovery_tier_phantom_p009.py:81-87` (asserts the tier lineage "stays in open_correlations").
- Root cause: ADR-0010 replaced the unbounded partial index with a head projection "bounded by in-flight work", but every audit-lineage kind added since (chat sessions, coder sessions, pipeline runs, threads, extension installs, package installs, the tier sweeper lineage) emits only `_NO_PHASE_CHANGE` events, so its head row is **non-terminal forever**. Nothing ever closes or prunes those rows (no `DELETE FROM system_state_correlation_head` exists anywhere in `src`).
- Trigger: an installation with more than 1,000 open head rows — i.e., any long-lived deployment with >~1,000 cumulative chat sessions / coder sessions / pipeline runs. The sweep processes the 1,000 **oldest** `updated_at` heads; audit lineages' `updated_at` freezes at their last event, so they occupy the front of the scan, and a real resumable task beyond position 1,000 is never recovered.
- Expected: boot sweep cost bounded by in-flight work (ADR-0010: `docs/adr/0010-head-projection-not-partial-index.md:53-78`), and every resumable lineage scanned.
- Actual: every boot replays every audit lineage's full history (each `SKIPPED_*` still costs `project()` at `recovery.py:1098` + a second `read_correlation` at `recovery.py:1117`), and with >1,000 open heads recovery silently skips newer real tasks — the exact "recovery skips work" failure the sweep exists to prevent.
- Impact: degraded and eventually incorrect crash recovery on long-lived installs; unbounded boot-time growth that defeats ADR-0010's core decision.
- Recommended fix: give audit lineages a terminal or parked head state (mark the head terminal/parked when a lineage is determined to be audit-only, keeping the ledger append-only), or filter `open_correlations` by a `kind` column on the head; scan resumable task phases first, audit lineages last (or never re-scan them once classified).
- Missing test: a test that seeds >1,000 open head rows (audit + one mid-execution task with the newest `updated_at`) and asserts the task is still recovered; plus a growth test asserting sweep work does not scale with lifetime chat/coder lineage count.

### [F-04-02] Workspace reconciliation and checkpointing are unreachable in the composed runtime: no `WorkspaceSnapshotter` is wired and `checkpoint()` has no callers
- Severity: High
- Confidence: confirmed
- Category: consistency / docs
- Component: ledger.recovery, runtime wiring
- Location: `src/paa/runtime.py:685-690` (`RecoveryEngine(ledger, db, requeuer=queue, ...)` — no `snapshotter` argument); `src/paa/ledger/recovery.py:965-975` (default `snapshotter=None`), `992-994` (`checkpoint` degrades to `""`), `1323-1324` (`_reconcile_workspace` returns `[], []` when snapshotter is None), `1327-1331` (no recovery marks → no drift ever); grep: `snapshotter=` appears only in tests (`tests/conftest.py:56-87` FakeSnapshotter; `tests/ledger/test_recovery.py:42-49`); `checkpoint(` has zero callers in `src/` beyond its definition at `recovery.py:979`.
- Root cause: the protocol, the marks table (`hot_serving_recovery_marks`, `storage/relational/schema_sqlite.sql:499-512`) and a real implementation (`paa.validation.workspace.WorkspaceSnapshot`, `validation/workspace.py:146+`, incl. `restore` at 335+) all exist, but the composition root never connects them, and no producer ever writes a recovery mark.
- Trigger: any production crash with half-applied edits on a task lineage's workspace.
- Expected: README's contract — "Replays the ledger, checks workspace state against recorded manifests, and resumes only work that is safe to resume" (`README.md:19`); recovery module docstring steps 3–4 (`recovery.py:13-15`).
- Actual: `report.recoveries[*].drifted_paths` is always empty in production; `ROLLED_BACK` outcomes are impossible; only the coder resume note (advisory) stands between a crash and half-applied disk state.
- Impact: the documented core crash-recovery behavior for filesystem drift is unimplemented in the wired system; the README overclaims. (The tests pass because they inject `FakeSnapshotter` — passing tests prove wiring that does not exist.)
- Recommended fix: wire a snapshotter in `Runtime.build` (workspace validation already computes manifests), and call `checkpoint()` at the ledger-before-side-effect point before a sandbox mutates a workspace; or correct the README/tests to state reconcile is not yet composed.
- Missing test: an integration test that builds the runtime via `Runtime.build`, checkpoints, corrupts the workspace, and asserts `ROLLED_BACK` — impossible today precisely because the wiring is absent.

### [F-04-03] Every boot verifies every chain and replays every open lineage from genesis; snapshots are never written, so boot cost grows linearly with total ledger history
- Severity: Medium
- Confidence: confirmed
- Category: performance
- Component: ledger.recovery, ledger.store, ledger.replay
- Location: `src/paa/ledger/recovery.py:1120-1124` (`verify_all_chains()` on every sweep; `verify_chains: bool = True` default at `968`/`975`, and `runtime.py:685-690` does not disable it); `src/paa/ledger/store.py:447-458` (full scan of every correlation's events); `src/paa/ledger/replay.py:577-605` (`project()` replays from genesis or a snapshot — but `save_snapshot` (`src/paa/ledger/store.py:530-543`) has zero production callers, so always genesis); `Runtime.build` runs the sweep on every CLI/API start (`runtime.py:772-773`, `run_recovery=True` default).
- Root cause: snapshot infrastructure exists and is proven sound by tests (`tests/ledger/test_replay.py:220-242`, `66-76` associativity) but is not invoked anywhere in `src`; chain verification is O(total ledger) per boot with no incremental/age cutoff.
- Trigger: any deployment whose ledger grows (it is append-only by design).
- Expected: ADR-0010's goal — "boot recovery … must stay fast" (`docs/adr/0010-head-projection-not-partial-index.md:26-29`) — boot cost proportional to open work.
- Actual: every `Runtime.build` (including `paa status`, `paa submit`, API server start) reads and re-verifies the entire ledger and replays every open lineage from v1.
- Impact: boot time grows without bound; the operation that "runs when the user is waiting" (`ADR-0010:29`) degrades exactly as the RFC defect it replaced did.
- Recommended fix: save a projection snapshot after each successful recovery/commit and replay from `load_snapshot` (the `project()` path already supports it); make chain verification incremental (verify only lineages touched since the last verified sequence id).
- Missing test: a boot-time growth test (N events → boot read volume) asserting snapshot use keeps recovery sublinear.

### [F-04-04] The head-projection read path is not total: one head row with an unknown or corrupted `latest_event_type` raises and aborts the entire boot sweep (and with it `Runtime.build`)
- Severity: Medium
- Confidence: confirmed
- Category: correctness / robustness
- Component: ledger.store
- Location: `src/paa/ledger/store.py:92` (`self.latest_event_type = EventType(row["latest_event_type"])` — no guard); `src/paa/ledger/store.py:379-391` (list comprehension, no per-row handling); `src/paa/ledger/recovery.py:1060-1066` (`heads = await self._store.open_correlations(...)` outside the per-lineage `try` at 1064-1078); `src/paa/runtime.py:772-773` (boot failure prevents startup).
- Root cause: `replay.py`'s totality rule ("must never raise on an event it does not recognise", `src/paa/ledger/replay.py:10-14`) is not mirrored in the head read: `EventType(...)` raises `ValueError` on an unrecognized string. The ledger row path degrades gracefully (`src/paa/ledger/store.py:500` → per-lineage `UNRECOVERABLE`, caught at `src/paa/ledger/recovery.py:1139-1150`), but the head path aborts everything. The head table is also outside hash-chain verification, so corruption there is not detected before use.
- Trigger: a downgrade after a newer binary wrote a new event type to the head, or any corruption/hand-edit of `system_state_correlation_head.latest_event_type`.
- Expected: an uninterpretable head row is skipped/repaired (rebuild from replay, as ADR-0010 says the head "can be dropped and rebuilt by replay at any time", `docs/adr/0010:59-60`) and the rest of the sweep proceeds.
- Actual: `open_correlations` raises; `boot_sweep` has no try around it; the runtime cannot boot.
- Impact: a single bad row turns a recoverable state into an unbootable runtime — the worst possible time for recovery to fail.
- Recommended fix: guard `CorrelationHead` construction per row (skip + warn unknown `latest_event_type`, or fall back to replay-derived phase), and/or rebuild the head from replay when it cannot be parsed.
- Missing test: a test writing an unknown `latest_event_type` string into the head and asserting the sweep still recovers the other lineages.

### [F-04-05] The replay fold is not total over malformed payloads of known event types — several `int()`/`TaskPhase()` coercions raise, permanently marking the lineage `UNRECOVERABLE`
- Severity: Medium
- Confidence: confirmed
- Category: correctness
- Component: ledger.replay
- Location: `src/paa/ledger/replay.py:219-226` (`int(payload.get("step_index"))` at 222), `228-241` (`int(payload.get("step_index", ...))` at 230; `int(payload.get("tokens_consumed", 0))` at 235-237 — `None` raises `TypeError`), `262-265` (`TaskPhase(payload.get("resume_phase", ...))` at 265 raises on an unknown phase string), `267-277` (`int(restored_to)` at 275/277); contract at `src/paa/ledger/replay.py:10-14`; per-lineage blast radius `src/paa/ledger/recovery.py:1139-1150`.
- Root cause: totality was implemented for unknown event *types* (`src/paa/ledger/replay.py:189-197`) but not for malformed *payloads* of recognized types; the tier fold docstring (`src/paa/ledger/replay.py:435-440`) promises "the fold is total: it never raises", which holds for `apply_tier_event` but not `apply_event`.
- Trigger: any lineage whose `EXECUTION_STARTED`/`EXECUTION_COMPLETED`/`HUMAN_GATE_CLEARED`/`STATE_ROLLBACK_TRIGGERED` payload carries a non-numeric `step_index`/`tokens_consumed: null` (e.g., a provider without usage metrics, an older writer, or a hand-edited row). Hash-chain verification (`src/paa/ledger/store.py:397-445`) validates digests, not payload semantics, so a malformed payload verifies clean.
- Expected: a malformed known-type event degrades like an unknown type — recorded, skipped, replay completes.
- Actual: `apply_event` raises; `recover_correlation` marks the lineage `UNRECOVERABLE` on **every** boot; a recoverable task is stranded forever.
- Impact: recovery deadlock for the affected lineage (bounded to it by `src/paa/ledger/recovery.py:1139-1150`, but permanent).
- Recommended fix: wrap the per-type payload coercions with the same tolerant readers used at `recovery.py:594-614` (`_payload_text`/`_payload_int` style); on unusable values, skip the event-specific update (the phase map still applies).
- Missing test: extend `tests/ledger/test_replay.py:245-297`'s Hypothesis strategy with malformed payload values (`step_index: "abc"`, `tokens_consumed: None`, `resume_phase: "BOGUS"`) asserting `replay` never raises. The current property test builds only empty payloads, so the totality claim is untested exactly where it fails.

### [F-04-06] Recovery has no fencing against live work: the sweep unconditionally re-queues every resumable lineage and can race a live task or a concurrent recovery
- Severity: Medium
- Confidence: confirmed
- Category: correctness / concurrency
- Component: ledger.recovery
- Location: `src/paa/ledger/recovery.py:1264` (`_requeue` unconditional — the `_record_sweep` suppression gate at `1291-1295` gates only the audit event, never the requeue), `1401-1434` (`_requeue`); no lease/freshness check in `recover_correlation` (1084-1268) despite `CorrelationHead.age_seconds` existing (`src/paa/ledger/store.py:98-99`); `src/paa/cli/main.py:395-410` (`paa recover` builds a full runtime and sweeps with no lock/daemon liveness check); `src/paa/storage/queue/base.py:165-177` (queue is at-least-once; duplicate `enqueue` yields duplicate messages).
- Root cause: idempotency was built at the ledger-event layer (closes and audit events dedupe by ADR-0008 key) but the queue message is not a ledger event, so requeue duplication is unconstrained; there is no "is a worker currently processing this correlation" check.
- Trigger: (a) `paa recover` (or any second `Runtime.build`) while the daemon is actively executing a task → the in-flight task is re-queued and driven twice; (b) two concurrent sweeps → duplicate requeues and a sweep close racing a live completion (a `TOOL_CALL_FAILED(interrupted)` lands after the live `TOOL_CALL_COMPLETED`; the pipeline fold's precedence rule then conservatively reads FAILED, `pipelines/journal.py:508-515`).
- Expected: recovery only re-queues lineages no live worker holds (lease/fencing or head-age guard), and requeue is deduped or journaled.
- Actual: duplicate queue messages for one correlation; ledger-recorded effects dedupe via ADR-0008 keys, but the model/external work between events still duplicates, and an in-flight coder call can be mislabeled FAILED.
- Impact: duplicate external/model work and misleading audit rows whenever recovery overlaps live processing (an operator running `paa recover` beside a live daemon is a normal act).
- Recommended fix: gate `_requeue` (and `close_interrupted_calls`) on head freshness/lease (skip lineages whose head `updated_at` is younger than a visibility window, or take a per-correlation advisory lock as `append` does at `src/paa/ledger/store.py:161`).
- Missing test: a test running `boot_sweep` concurrently with a synthetic "live" task appending events, asserting no duplicate requeue and no post-completion FAILED close.

### [F-04-07] Hash-chain integrity failures are reported but do not gate recovery: a lineage with a tampered history is still re-queued on the tampered projection
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: ledger.recovery
- Location: `src/paa/ledger/recovery.py:1120-1130` (`chain_problems` recorded, logged, never consulted again), `1064-1068` (sweep proceeds over all heads unfiltered), `1098` (projection built from the tampered payloads drives requeue/rollback decisions).
- Root cause: the design rule "reported, never auto-repaired" (`recovery.py:1049-1051`) covers repair but not consumption: nothing prevents recovery from *acting* on a history that just failed verification. The fold trusts payloads (`src/paa/ledger/replay.py:203-308`), so a tampered `EXECUTION_COMPLETED`/`STATE_ROLLBACK_TRIGGERED` payload changes `completed_steps`/`current_step_index` and thus what recovery re-executes.
- Trigger: any digest/chain failure on an open lineage (tampering, partial corruption) followed by a boot.
- Expected: a lineage whose chain failed verification is parked (`UNRECOVERABLE`/manual) rather than auto-resumed.
- Actual: the sweep resumes/rolls back exactly as if the chain were clean; the failure surfaces only in `report.chain_problems`.
- Impact: the tamper-evidence guarantee does not protect the one consumer that acts on the record — recovery can repeat or skip external work based on a history known to be untrustworthy.
- Recommended fix: pass `chain_problems` into the sweep loop and route affected lineages to a parked outcome.
- Missing test: a test tampering an open lineage's payload and asserting the sweep does not requeue it (the current test `tests/ledger/test_recovery.py:188-198` asserts only that the problem is reported).

### [F-04-08] Snapshot machinery is production-dead and, if ever wired, is version-loose and growth-prone
- Severity: Low
- Confidence: confirmed
- Category: consistency / testing
- Component: ledger.store, ledger.replay
- Location: `src/paa/ledger/store.py:530-543` (`save_snapshot` — no callers in `src`; only tests call it, `tests/ledger/test_replay.py:227,235,266`, `tests/ledger/test_recovery.py:237,266,302`), `477-487` (`load_snapshot` picks highest version with no bound check); `src/paa/ledger/replay.py:587-605` (snapshot compatibility = pydantic validation failure only, `560-569`; a snapshot whose `state_version` exceeds the ledger tip is returned verbatim via `571-573`); UPSERT per `(correlation_id, state_version)` means one row per save version with no pruning anywhere.
- Root cause: the snapshot path was built and tested but never connected to any producer (see F-04-03); no explicit schema-version marker exists inside the snapshot payload, so an older-but-valid snapshot is silently accepted and only *newer-shaped* snapshots fall back to genesis.
- Trigger: dormant today; becomes live the moment someone wires `save_snapshot` (the obvious fix for F-04-03).
- Expected: a snapshot carries a schema version; a snapshot is not trusted past the ledger tip; old snapshot rows are pruned.
- Actual: none of the three (silent shape-compat only, no tip validation, unbounded per-lineage rows).
- Impact: a latent correctness/perf trap for the first implementer who wires snapshots; stale-snapshot misprojections are possible if a field's semantics cannot be re-derived from post-snapshot events.
- Recommended fix: add a `schema_version` field to the snapshot payload checked in `project()`; validate `snapshot.state_version <= head.latest_state_version`; prune superseded rows on save.
- Missing test: a snapshot-ahead-of-ledger test and a cross-version snapshot test.

### [F-04-09] The coder interrupted-call scan cannot read blobbed `TOOL_CALL_PROPOSED` rows (no `resolve_blobbed_payload`), unlike the pipeline fold — silently unreachable today, a trap if payload bounds ever widen
- Severity: Low
- Confidence: confirmed (mechanism) / unreachable trigger today
- Category: consistency
- Component: ledger.recovery, coder.journal
- Location: `src/paa/ledger/recovery.py:629-644` (`_payload_text(payload, "session_id")` on the raw payload; a blobbed stub `{"v":1,"blob":{...}}` yields `None` → row skipped), `667-704` (`find_interrupted_calls_for_session`, same gap); contrast `src/paa/pipelines/journal.py:519-535` (fold resolves blobs, recovers `seq` from the discriminator); `src/paa/coder/journal.py:413-432` (`_blobbed` can stub a PROPOSED payload when a blob store is configured); today's payloads are bounded (`coder/journal.py:103-107`, `_PREVIEW_MAX_CHARS = 240`), so >8 KB PROPOSED payloads cannot currently occur; `src/paa/ledger/events.py:479-481` states replay/verification "must go through" `resolve_blobbed_payload`.
- Root cause: N2.6 blobbing was applied to the write path and to the pipeline fold, but the recovery scan reads payloads directly.
- Trigger: none today; any future payload field that can exceed 8 KB (e.g., richer `args_shape`) makes interrupted calls invisible to the sweep and to the resume note.
- Expected: the scan resolves stubs (or recovers identity from the sealed discriminator, as the pipeline fold does).
- Actual: a blobbed proposal is silently skipped — never closed, never reported.
- Impact: none today; a hidden future regression in the exact path (interrupted-call closure) the sweep exists for.
- Recommended fix: accept an optional `blob_store` in `find_interrupted_calls`/`_for_session` and resolve stubs, mirroring `fold_call_journal`.
- Missing test: a blobbed-PROPOSED round-trip through `find_interrupted_calls` (would fail once blobbing becomes reachable).

### [F-04-10] ADR-0037's "recovery verification" use of `apply_tier_event` is unimplemented: no recovery path rebuilds or verifies tier state
- Severity: Low
- Confidence: confirmed
- Category: consistency / roadmap gap
- Component: ledger.replay, ledger.recovery, memory.tier
- Location: `src/paa/ledger/replay.py:375-446` (`apply_tier_event` — consumers are tests only: `tests/ledger/test_tier_replay_p009.py`, `tests/chat/test_chat_events.py:412-420`, `tests/memory/test_tier_vocab_p009.py`); `src/paa/ledger/recovery.py:1441-1466` (recovery's only tier knowledge is the sweeper-CID exemption; it never folds `TIER_*` events into tier state and never compares a rebuilt tier dict to the live `hot_serving_active_facts.tier` column); ADR-0037 decision "The helper is used by the sweeper, by recovery verification and by the T10b replay test" (`docs/adr/0037-tier-layer-and-replay.md:34-40`).
- Root cause: the helper and the fold tests exist; the recovery-verification consumer was never written (nor the fold-vs-live-column equality check).
- Trigger: a hot-row tier UPDATE lost to a crash that also leaves the row drifted (the event-before-move rule covers the normal case, but nothing *verifies* convergence as the ADR planned).
- Expected: recovery (or the sweep) folds the tier lineage and reconciles it against the hot column.
- Actual: only the sweeper's own re-issue handles drift; no verification exists.
- Impact: low today (the sweeper's conditional UPDATE is self-healing), but the ADR-promised invariant check is absent.
- Recommended fix: add the fold-vs-column check to recovery verification (or supersede the ADR sentence).
- Missing test: a test that corrupts a fact's `tier` column out of sync with its `TIER_*` history and asserts the verification detects it.

### [F-04-11] The tier sweeper's single lineage is read twice and replayed in full on every boot, and grows without bound by design
- Severity: Low
- Confidence: confirmed
- Category: performance
- Component: ledger.recovery, memory.tier
- Location: `src/paa/ledger/recovery.py:1098` (`project()` reads the whole tier lineage), `1106` + `1441-1466` (`_is_system_tier_lineage` reads it again — and a third time at `1117` when not exempt); `src/paa/memory/tier.py:62-65` (one deterministic lineage forever), `216-234` (every move appends to it; no compaction/pruning anywhere).
- Root cause: the exemption's cost is O(full tier history) per boot, twice, and the lineage is the only one that accumulates every tier move for all facts forever.
- Trigger: any deployment with a large lifetime count of tier moves (dry_run off for a while).
- Expected: exempted lineages are cheap to identify.
- Actual: three full reads of the largest lineage in the ledger per boot.
- Impact: boot latency growth concentrated on one lineage; no correctness risk.
- Recommended fix: decide exemption from the head's event-type set or a marker column before replaying; compact the tier lineage into periodic snapshot events.
- Missing test: a sweep-cost test over a tier lineage with many events.

### [F-04-12] `_record_rollback` restores to `min(completed_steps, default=0)` — recovery redoes *every* completed step, re-executing their external actions
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: ledger.recovery
- Location: `src/paa/ledger/recovery.py:1373` (`"restored_step_index": min(projection.completed_steps, default=0)`); fold effect at `src/paa/ledger/replay.py:267-277` (keeps only steps `< restored_to`, resets `current_step_index`); the restored manifest is the **latest** checkpoint (`recovery.py:1025-1039`, `1326`), which may post-date some completed steps.
- Root cause: the rollback payload rewinds to the earliest completed step rather than the checkpoint's own step index, so completed steps whose effects are still present (checkpoint taken after them) are re-run; for non-file effects inside steps that means re-executing external actions — the thing replay must not do by default. D-6-style unknown-outcome reconciliation is applied to coder tool calls (`recovery.py:537-591`, `coder/agent.py:370-384`) but not to task-step redo.
- Trigger: a drift rollback on a multi-step lineage with completed steps and a mid-plan checkpoint (dormant in production only because checkpointing is unwired, F-04-02).
- Expected: resume from the checkpoint's step (the manifest's own position), redoing only work the restore actually erased.
- Actual: all completed steps are marked undone and re-executed.
- Impact: repeated external/model work after a rollback; harmless only while steps are idempotent workspace-contained operations.
- Recommended fix: record the checkpoint's step index in the mark and use it for `restored_step_index`; or state explicitly that task steps must be idempotent and reconcile unknowns per step.
- Missing test: a rollback test with a checkpoint taken between steps asserting only post-checkpoint steps are redone.

### [F-04-13] Nit: `interrupted` is attached to skip outcomes where it is provably always empty
- Severity: Nit
- Confidence: confirmed
- Category: correctness (cosmetic)
- Component: ledger.recovery
- Location: `src/paa/ledger/recovery.py:1157, 1197, 1213, 1229` (chat/thread/extension/package skip returns carry `interrupted=interrupted` from `find_interrupted_calls` at 1118) — a lineage containing any `TOOL_CALL_PROPOSED` would fail `_is_chat_only_lineage`/`_is_thread_only_lineage`/etc. (746-816), so the list is structurally always empty there.
- Root cause: copy-paste of the ordinary-path return shape.
- Trigger: none (dead value).
- Expected/Actual: misleading field on four outcome kinds; the coder and pipeline skip paths correctly compute their own lists (1125, 1169).
- Impact: reader confusion only.
- Recommended fix: drop the field (or default it to `[]`) on the four exempt returns.
- Missing test: not warranted.

### [F-04-14] Improvement: coder unknown-outcome reconciliation is advisory (a note the model is asked to obey), not enforced; the pipeline path is host-enforced
- Severity: Improvement
- Confidence: likely
- Category: correctness (defense-in-depth)
- Component: coder.agent vs pipelines.replay
- Location: `src/paa/coder/agent.py:378-384` (guidance strings "do not re-run" injected as a SYSTEM turn; nothing blocks a subsequent identical tool call), contrast `src/paa/pipelines/replay.py:215-224` (the host *refuses*: `-32008 OutcomeUnknown`, D-6 enforced structurally) and `src/paa/ledger/recovery.py:245-249` ("``unknown`` … must never auto-repeat").
- Root cause: the coder path's enforcement point is the model's compliance with a note; the ledger records `args_sha256`, so a repeat *could* be detected and denied at the journal/hook layer (a second PROPOSED with the same `args_sha256` after an `interrupted` close).
- Trigger: a resumed coder session whose model ignores the note and re-runs a shell/git call with unknown outcome.
- Expected: the D-6 rule holds regardless of model behavior.
- Actual: enforced only for pipeline runs; advisory for coder sessions.
- Impact: a duplicate commit/network call is one disobedient model away; the mitigation is real (the note is precise) but not structural.
- Recommended fix: deny a `TOOL_CALL_PROPOSED` whose `(session_id, args_sha256)` matches a closed `interrupted` call unless a new attempt discriminator is present (hook-level gate).
- Missing test: a resumed-session test re-proposing an identical interrupted call and asserting the gate denies it.

## Tests inspected

- `tests/ledger/test_recovery.py` (622 LOC, full read): boot sweep empty/resume/park/abandon (70-133); sweep idempotency incl. ledger-count invariant (135-152); bad-lineage isolation (154-177); chain-problem reporting (179-189); sweep-event session semantics incl. empty-string session regression (192-319); workspace reconciliation with FakeSnapshotter (366-464); hard-crash DB close/reopen + uncommitted-txn trace (466-589); checkpoint marks (592-622). Real implementations (SQLite DB reopen), not mocks — the strongest crash tests in the suite.
- `tests/ledger/test_replay.py` (314 LOC, full read): purity (51-59), determinism (61-64), prefix/suffix associativity = snapshot soundness (66-76), unknown-type totality (78-89), phase derivation incl. the ADR-0010 partial-plan rule (92-155), rollback semantics (158-184), counters (187-214), snapshot integration + corrupt fallback (220-242), Hypothesis total-over-orderings (245-297 — **empty payloads only**, see F-04-05).
- `tests/ledger/test_recovery_tier_phantom_p009.py` (171 LOC, full read): tier-lineage exemption, idempotency (ledger-count invariant), mixed TIER types, exact-CID control, non-TIER-event guard (66-171). Line 83's comment explicitly acknowledges the open-head growth ("see the report FINDING") — consistent with F-04-01.
- `tests/ledger/test_tier_replay_p009.py` (122 LOC, full read): interleaved TIER events don't perturb task replay; tier fold associativity; discriminator-contract pins (94-122, marked W3 PLACEHOLDER — superseded by the now-existing sweeper at `memory/tier.py`, whose construction is tested in `tests/memory/`).
- `tests/ledger/test_store.py` (TestSnapshots 340-356, TestHeadProjection 268-303): snapshot round-trip/latest/missing; head bounded-growth (`test_head_does_not_grow_with_history` 283) — which measures one *task's* history, not the audit-lineage accumulation F-04-01 describes.
- `tests/core/test_types.py` (88 LOC, full read): modality node-budget arithmetic only — **no coverage of `TERMINAL_EVENTS`/`EventType` registry invariants** (e.g., "every TERMINAL_EVENTS member maps to a terminal phase") — a cheap pin worth adding; today that invariant is enforced only implicitly by `replay.py`'s maps.
- Cross-cutting recovery tests outside assigned scope inspected for coverage claims: `tests/chat/test_chat_events.py` (SKIPPED_CHAT + turn closes), `tests/chat/test_replay_chaos.py`, `tests/coder/test_recovery_chaos.py` (SKIPPED_CODER + closes), `tests/pipelines/test_replay_chaos.py` and `tests/effects/test_rollback_chaos.py` (pipeline closes run twice = idempotency), `tests/observe/test_pipeline.py` (SKIPPED_PIPELINE). Coverage of the exemption ladder and interrupted-close dedupe is good.

## Conclusions

The event-sourcing core is genuinely strong: the fold is pure, deterministic for well-formed payloads, total over today's 58-member event registry (every member mapped; unknown types recorded, never fatal); `EXECUTION_COMPLETED` is correctly non-terminal (ADR-0010) and multi-step plans cannot be closed early by replay; terminal classification is consistent with `TERMINAL_EVENTS`; the tier sweeper's event-before-move rule with the conditional row update is a textbook idempotent side-effect protocol; the pipeline replay decision table honors D-6 structurally (serve, diverge, unknown-outcome refusal, pure-method-only re-execution); interrupted-call/turn closes dedupe against the journals' own discriminator families; and the sweep's audit-event suppression keeps repeated boots ledger-neutral. The core invariant "replay reconstructs state, it must not repeat external actions" holds at the fold level and is enforced at the pipeline boundary.

The weaknesses are concentrated at the edges of the composition: the head-projection read path is the only place an unknown event type can still crash recovery outright (F-04-04); the fold's totality claim is falsified by malformed payloads the property test never generates (F-04-05); recovery's two most safety-critical behaviors — workspace reconcile and D-6-enforced non-repetition — are wired only into tests (F-04-02, F-04-14); and the bounded-recovery-index promise of ADR-0010 has been quietly regressed by six families of permanently-open audit lineages plus an O(total-history) boot verify (F-04-01/F-04-03). Chain-integrity failures being advisory to the sweep (F-04-07) is the sharpest conceptual gap: tamper-evidence exists but the one consumer that acts on the record ignores it.

## Unresolved concerns (for the orchestrator)

1. **Duplicate requeue vs. queue consumer dedupe (cross-module, needs the storage/queue reviewer):** `_requeue` emits one message per sweep per resumable lineage with no dedupe token (`recovery.py:1417-1428`). I confirmed the queue is at-least-once and that consumers "write through the ledger's idempotency key" per `storage/queue/base.py:14-15`, but I did not trace whether the orchestrator's claim loop collapses two messages for the same correlation into one execution. If it does not, F-04-06's duplicate-execution impact is larger than stated.
2. **Rollback/checkpoint granularity:** with checkpointing unwired (F-04-02), the `restored_step_index = min(completed_steps)` semantics (F-04-12) are unexercisable; if checkpointing is wired per-step later, the two must be reconciled (manifest position vs. rewind index).
3. **Head table integrity:** no verification or rebuild path exists for `system_state_correlation_head` (it is outside hash-chain verification). F-04-04 covers the crash; I found no head-rebuild-from-replay tool anywhere in `src`.
4. **`paa chat`/`paa agent` lineage lifetime:** I confirmed audit lineages never become terminal from the registry and the sweep's exemptions, but I did not audit the chat/coder modules for any head-closing mechanism outside `ledger/` — if one exists there, F-04-01's growth rate is slower than stated (the skip logic in `recovery.py` suggests it does not).
5. **`_due_move` IndexError on a finite T4 TTL** (`src/paa/memory/tier.py:288-289`, `_LADDER[index + 1]`): unreachable with the canonical table (`ttl_for(T4) = inf`, `domains.py:302`) and the default tier is a ClassVar; only a hand-built `TierPolicy` with a finite T4 reaches it. Noted for the "R-W2-006 do-later" policy-mutation item, not filed as a defect.
6. **Snapshot-version semantics for future fields** (F-04-08): if a future projection field's value cannot be re-derived from post-snapshot events, silently accepting an old-shaped snapshot would misproject; needs a decision when snapshots are wired.
