# Retention / compaction lifecycle (spec §6.2, plan D3) — W0-INV-10 — D3 recon

ORCH-DIGEST:START
status: DONE
task: D3 recon (W0-INV-10)
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-10-retention.md)
commits: none — read-only investigator
tests: [RAN .venv/bin/python -m pytest tests/context/test_compaction.py -q -> 80 passed (context compaction is healthy, orthogonal to retention)]
needs_followup: - Wave-3 D3 implementation per §"Retention policy v1" below; - wire purge_older_than/trace_retention_days into a scheduler; - queue done/dead row retention; - recovery_marks + runtime.log growth; - coordinate archive format with INV-09 (posted NEED)
contracts_changed: none (read-only; proposed new config keys listed as contracts for Wave 3)
ownership_violations: 0
digest_lines: 10
ORCH-DIGEST:END

## Verification of the claim

Spec §6.2 status line: "no complete end-to-end retention/compaction lifecycle was identified in the reconciled sources." — **CONFIRMED**. Evidence:

- The complete set of `DELETE FROM <table>` statements in `src/paa` is 12 sites (see Mechanism map §M8): none touch `system_state_ledger`, `cold_lake_signals`, `cold_lake_artifacts_archive`, `queue_messages` (except an uncalled `purge(stream)`), or `hot_serving_recovery_marks`. [VERIFIED: `rg -n "DELETE FROM [a-z_]+" src/paa -o | sort | uniq -c` full output captured below]
- Two retention primitives exist with **zero production callers**: `RunsStore.purge_older_than` (src/paa/observability/runs.py:536 — only tests/storage/…/test_runs.py:1176-1237 call it) and `Database.vacuum` (src/paa/storage/relational/database.py:613 — only tests/storage/test_errors.py:1609,1619). The declared knob `ObservabilitySettings.trace_retention_days` (src/paa/config.py:862) is read by no code path (docstring at runs.py:539 claims it "Honours" the setting; the parameter is the caller's cutoff). Matches prior audit F-19-09 [docs/Audit/agent-19-observability.md:166].
- `ContentAddressedStore.clear_staging` (crash-orphan `.part` sweep, cas.py:644) is called only by tests/storage/test_coldlake.py:443 — no production scheduler.
- The workspace-mirror GC's own docstring defers retention: "a mirror that survives a failed prune lingers until the retention policy (R-W2-002's DO-LATER) decides otherwise" [VERIFIED src/paa/effects/files.py:721-722, coder/loop.py:634-635].

COMMS last line read at start: `[2026-12-21T13:13:50Z] ORCH -> ALL | DECISION | WAVE-0 ...` (the only line; no peer lines since).

## Terminology discipline (brief §Task 1 note)

"Compaction" names two unrelated things in this repo and they must not be conflated:
1. **Context compaction** — deterministic, mechanical shrinking of the model-facing context packet (whitespace collapse, markdown strip, dedup, truncate; idempotent fixed-point, non-expanding) [VERIFIED src/paa/context/compaction.py:1-34; RAN tests/context/test_compaction.py -q -> 80 passed]. Also coder-session turn compaction (src/paa/coder/session.py:161 `compact(summary, keep_last=2)`) and the TUI's display-density `toggle_compact` (src/paa/tui/chat/app.py:880). **These are context-window management, not data retention; they delete nothing durable.**
2. **Data retention/compaction** (spec §6.2) — deleting/archiving *stored* rows/blobs/files. This report covers only (2) beyond this section.

## Mechanism map — every cleanup/GC/retention-ish mechanism

Legend: Deletes=what it removes, When=schedule/trigger, Obs=observability, Idem=idempotency, Tests=test coverage.

**M1. DecaySweeper (memory facts, hot-set membership)** — src/paa/memory/decay.py:137-319.
- Deletes: rows in `hot_serving_active_facts` below the domain `prune_floor` (mutable domains only; immutable skipped; unknown domains error-and-skip, decay.py:250-258).
- When: inside the daemon maintenance loop's curator DECAY phase, every `maintenance_interval` (6h default, daemon.py:69,249-266); ALSO runs inside `Runtime` boot? No — only via curator tick or explicit calls.
- Archive: `_archive_batch` writes a one-line `memory_eviction` summary via an injected `archive_writer` (decay.py:300-319). **PRODUCTION GAP: the daemon resolves `archive_writer=getattr(self._rt, "archive_writer", None)` (daemon.py:482) and Runtime exposes no such attribute — so production evictions delete without any cold-lake summary** [VERIFIED daemon.py:432-435 "eviction deletes without the cold-lake summary; restore when a writer is wired"]. The decay.py:141-143 docstring claim "nothing is truly lost" is not what the wired daemon does.
- Obs: one `decay.sweep_completed` log with counts (decay.py:297); `DecayReport.summary()`.
- Idem: derived-not-stored confidence makes the sweep idempotent and interruptible (decay.py:5-13); keyset pagination stable under concurrent deletion (decay.py:203-209); dry_run supported (decay.py:193,289).
- Tests: tests/memory/test_decay.py (53 tests).

**M2. TierSweeper (memory facts, survival labelling T0→T4)** — src/paa/memory/tier.py:103-303; policy src/paa/memory/domains.py:285-335 (`T0:4h, T1:24h, T2:2160h, T3:17520h, T4:inf`).
- Deletes: nothing — moves `tier` one rung per tick; T4 is terminal-permanent. Emits `TIER_DEMOTED`/`TIER_ARCHIVED` ledger events *before* the row UPDATE (ADR-0037 crash dedupe by discriminator `fact_id+to_tier`, tier.py:238-259, conditional UPDATE guard at 267-271).
- When: inside curator DECAY phase, same tick (ADR-0037: after decay, no parallel race).
- Gated: `TierSettings.dry_run` default **True** — deleting ticks off by default; first live tick gated on "R3 snapshot-restore check" [VERIFIED config.py:885-897; docs/adr/0037-tier-layer-and-replay.md:82].
- Obs: `tier.sweep_completed` + `TierReport`; per-move `tier.moves` lines.
- Idem: full ADR-0008 idempotency key + lineage-stable correlation id (tier.py:56-65).
- Tests: tests/memory/test_tier_sweeper_p009.py (27), test_tier_vocab_p009.py.

**M3. MemoryCurator (nightly maintenance phases)** — src/paa/memory/curator.py:45-71,292-599.
- Phases: DECAY (M1+M2) → PRUNE_EDGES (`DELETE FROM hot_serving_relationships WHERE weight < floor`, curator.py:311-315; floor `MemorySettings.relationship_prune_floor=0.10`) → CONSOLIDATE (merges exact duplicates via supersession, never hard-delete, curator.py:367-381) → ORPHANS (DELETE facts whose entity is gone, with the empty-index provenance guard, curator.py:385-444) → RECONCILE_VECTORS (drops vector points whose fact is gone, via `retain_only`, curator.py:446-483; both vector backends implement `retain_only` [VERIFIED vector/store.py:626-633, numpy_backend.py:369, qdrant_backend.py:537; the prior audit F-20-05 "silent no-op" is stale — fixed since) → ANALYZE (`db.analyze()` refresh, curator.py:596-598; skipped in dry_run).
- When: daemon maintenance loop; hard budget `curation_max_runtime_hours=2.0` checked *between* phases; in-memory resume cursor (daemon.py:419-427).
- Safety: **first tick is a forced dry-run preview** (`_curate_preview_done`, daemon.py:93-94,473,508,522); a permanently-erroring phase keeps previewing forever (the safe direction, daemon.py:453-461).
- Obs: `daemon.curation_started` / `daemon.curation_completed` carry the full `CurationReport.summary()` (daemon.py:512,539).
- Tests: tests/memory/test_curator.py (11), tests/daemon/test_maintenance_loop.py (15).

**M4. Queue claim reclaim (lease reaping)** — src/paa/storage/queue/sqlite_backend.py:380-420; redis_backend.py:475.
- Deletes/does: moves lapsed-claim messages back to `ready` (attempt+1) or to `dead` when `attempts >= max_attempts`; visibility timeout default 300s (`QueueSettings.visibility_timeout_seconds`, config.py:839).
- When: **top of every dispatch cycle** [VERIFIED daemon.py:179-191] and once at boot after the ledger boot sweep [VERIFIED runtime.py:763-775, "each crash previously left up to claim_batch phantom rows that survived every restart and monotonically inflated depth()"]. The SqliteDistributedLock reaps *lazily at acquire time*, not by a background reaper (sqlite_backend.py:469-476), with ownership-checked `release` (sqlite_backend.py:284,510-524).
- Obs: `queue.reclaimed_expired` warning with redelivered/dead_lettered counts (sqlite_backend.py:415-419); `runtime.queue_reclaimed_at_boot` info.
- Idem: single conditional UPDATE per row-set inside a transaction; a late ack after reclaim still retires via ledger idempotency (sqlite_backend.py:297-305).
- Tests: tests/storage/test_queue.py (61 tests incl. reclaim-expired semantics at 1130-1150; daemon reversal test at tests/daemon/test_maintenance_loop.py:561).

**M5. Queue dead-letter + purge** — `dead_letters()` inspection (sqlite_backend.py:432-434) exists; `purge(stream)` (sqlite_backend.py:436-441) is the only row-deletion and **has no production caller** [VERIFIED `rg '\.purge\(' src/paa` → only definitions]. **done/dead rows accumulate forever** (see Out-of-scope findings).

**M6. Cold-lake CAS primitives** — src/paa/storage/coldlake/cas.py.
- `delete(digest)` exists but "Nothing here counts references; the caller must know" [VERIFIED cas.py:617-642]. No GC sweep exists; a comment mentions "a concurrent delete() or GC sweep" as a tolerated race, but no sweep ships.
- `clear_staging()` sweeps crash-abandoned `.part` files older than `STAGING_GRACE_SECONDS` (cas.py:644-671) — **no production caller** (tests only).
- `purge(store)` deletes the whole archive — "Tests and explicit operator intent only" (cas.py:841-843).
- ArtifactArchive (coldlake/artifacts.py): archive/verify/retrieve only — **no deletion path at all** for artifact rows; `verify()` is the integrity check the sweep would need (artifacts.py:290-347, streams, per-row False-not-raise).

**M7. WAL / DB maintenance** — src/paa/storage/relational/database.py.
- `journal_mode=WAL`, `synchronous=NORMAL` at connect (database.py:307-309); `PRAGMA wal_checkpoint(TRUNCATE)` **only at close** (database.py:262-267, "so a copy of the single .db file is a complete backup"); SQLite's own autocheckpoint (default 1000 pages) is the only in-flight bound.
- `vacuum()` (database.py:613-627) and `integrity_check()` (database.py:634) — no production callers. `analyze()` has exactly one production caller: curator ANALYZE phase (M3).
- Snapshots: `save_snapshot` supersedes older snapshot rows per lineage — "the table holds exactly one row per lineage … cannot grow a second unbounded table beside the ledger" [VERIFIED store.py:600-604]. `save_snapshot`'s production callers: recovery boot sweep only (recovery.py:1270) [contradicts prior audit agent-26 "zero callers" — wired since].

**M8. Complete DELETE map (ground truth of what can be deleted today)**
[VERIFIED `rg -n "DELETE FROM [a-z_]+" src/paa -o`]:
- `queue_locks` (lock release, sqlite_backend.py:519)
- `queue_messages` (purge only, :438 — no production caller)
- `hot_serving_relationships` (curator prune_edges :312; graph backends prune_edges sqlite_backend.py:247,261)
- `hot_serving_execution_runs` (purge_older_than runs.py:545 — no production caller)
- `hot_serving_active_facts` (decay eviction :292; curator orphans :441; contradiction resolution :357)
- `marketplace_packages` (uninstall, installer.py:457 — user action, not GC)
- `system_state_snapshots` (supersede, store.py:601)
- `users` (policy.py:126,140 — these are *pattern-matching strings* for shell-policy scanning, not SQL executed)
**Never deleted anywhere: `system_state_ledger` (append-only by design — correct per spec "ledger is not silently pruned"), `cold_lake_signals`, `cold_lake_artifacts_archive`, `hot_serving_recovery_marks`, `hot_serving_entity_index`, vector/graph doctrine collections ("Never decays, never pruned" vector/store.py:156).**

**M9. Workspace mirrors GC (bounded, event-driven)** — effects/files.py:709-728 `prune_workspace_backup` removes `<paa-home>/workspace-backups/<effect_id>` at the two provably-unreferenced points (DENIED close, settle-clear); called from coder/loop.py:650-655 and the denial path. Failed prunes linger "until the retention policy (DO-LATER) decides otherwise" [files.py:721-722]. FAILED/COMPLETED-carried mirrors are retained deliberately (restore material). Tests: tests/coder/test_shell_drift.py.

**M10. Pipeline run-token registry expiry** — pipelines/run_tokens.py:321-336 `expire_cleanup()` drops expired token registry entries (in-memory registry; revocation set survives). Called by? [VERIFIED only tests reference it: tests/pipelines/…; no src caller] — registry is per-run in-memory so growth is bounded by process lifetime, but a long-lived host process does not self-clean. (W2 C3 territory touches this registry.)

**M11. Context/coder/TUI "compaction"** — explicitly NOT data retention (see Terminology above). Cited for precision only.

**M12. Sandbox process reaping** — subprocess_backend `_reap_all`/`_reap` (subprocess_backend.py:701,1484), watchdog orphan reaping, docker_backend.py:723. Runtime process lifecycle, not data retention; already covered by D1's fault matrix.

**M13. Skills/adapters temp cleanup** — `mcp.py:1058`, `claw_hub.py:596` `_cleanup(path)` remove downloaded temp dirs immediately after install. Event-scoped hygiene, not retention.

**M14. Evidence bundles / CI artifacts** — `paa attest` bundles (`paa-attest-bundle/1`, attest/bundle.py:10-23) are directory artifacts built per run; CI uploads `attested-bundle` via actions/upload-artifact **without `retention-days`** [VERIFIED .github/workflows/bundle-verify.yml:226-230] → GitHub default retention applies. No in-repo accumulation (bundles are built in CI workspace / operator-specified paths), so no unbounded local growth; retention here = CI artifact policy, should be *documented* as part of the policy doc.

## Per-domain classification (spec §6.2's eight domains)

| # | Domain | Verdict | Evidence |
|---|--------|---------|----------|
| 1 | Append-only ledger events | **EXISTS (policy) / MISSING (compaction+archive)** | Ledger is never pruned (no DELETE anywhere, M8) — satisfies "not silently pruned". But there is **no archival/compaction tier at all**: no export-then-truncate, no segmenting, no causal-reference-preserving archive. `paa ledger export <out.jsonl>` exists (cli/main.py:394,397) as a manual dump; nothing verifies or restores it (that's INV-09 D2 territory). Agent-26 audit: boot cost grows O(total events) because every Runtime.build runs full-chain verify. |
| 2 | Cold-lake blobs + references | **PARTIAL** | Reference tracking surfaces exist and are precise: `cold_lake_signals.blob_uri` (schema_sqlite.sql:137-139), `cold_lake_artifacts_archive.sha256_checksum`+`blob_uri` (schema_sqlite.sql:193-196), oversized journal payloads blobbed via the events contract (coder/journal.py:478-485 `maybe_blob_payload`; agent-26 cites events.py 8 KB threshold), attest/observe bundles carry CAS digests (attest/bundle.py:18-23). `delete()` exists but **no reference-counting, no GC sweep, no dry-run** (cas.py:620-622 "the caller must know"). `clear_staging` exists but unscheduled. |
| 3 | Vector + graph indexes | **EXISTS (vector) / PARTIAL (graph)** | Vector: `retain_only` implemented on both backends and wired into curator RECONCILE_VECTORS with best-effort degrade (curator.py:446-483); doctrine collection deliberately never pruned. Graph: `prune_edges(min_weight)` exists on all three backends (graph/base.py:383, sqlite_backend.py:252, kuzu_backend.py:534) and runs in curator PRUNE_EDGES. Gap: no retention *policy/config* for either (floors are hardcoded policy constants), no dry-run counts for vector reconcile (dry_run skips it entirely, curator.py:456). |
| 4 | Queues + expired leases | **PARTIAL** | Reclaim: observable, idempotent, scheduled every dispatch cycle + boot (M4) — the spec's "queue cleanup and lease reaping are observable and idempotent" is **met for reclaim**. Missing: retention for `done`/`dead` rows (never deleted; `purge` uncalled); no dead-letter TTL; no operator config; `expire_cleanup` on token registry unscheduled. |
| 5 | WAL + DB maintenance | **PARTIAL** | WAL bounded by engine autocheckpoint + TRUNCATE at close (M7); `ANALYZE` scheduled via curator. Missing: `VACUUM` and `integrity_check` never scheduled; no config; no documented cadence. |
| 6 | Thread/workspace artifacts | **MISSING (retention)** | Thread events are ledger events (thread/journal.py:85-100 — one door `LedgerStore.append`), so their retention = domain 1. Workspaces under `<paa-home>/workspaces` (config.py:138) have **no cleanup at all**; workspace mirrors GC is the only piece that exists (M9) and explicitly defers the rest. Partial-workspace orphan cleanup is D1 fault-matrix territory. |
| 7 | TUI + local run state | **MISSING** | `runtime.log` opened append-mode, no rotation, every INFO line incl. per-turn events [VERIFIED cli/chat.py:199-225; audit F-19-09]. TUI in-memory message-stream growth is F-20-06 (bounded resume window exists at tui/chat/app.py:116). No retention knobs for logs. |
| 8 | Evidence bundles + CI artifacts | **PARTIAL (CI side OK-ish; no doc)** | Bundles are content-addressed + signed and verified by `bundle-verify` CI; upload lacks explicit `retention-days` (GitHub default applies, ~90d) [VERIFIED bundle-verify.yml:226-230]. Local bundle paths are operator-chosen (no silent accumulation found in src). Missing: documented policy tying CI retention to the product retention doc. |

Bonus domains found: **execution-run traces** (`hot_serving_execution_runs`) — retention primitive + knob exist but unscheduled (M8/F-19-09); **`hot_serving_recovery_marks`** — no retention at all (below); **memory facts** — EXISTS (M1/M2/M3, the most complete lifecycle in the repo, modulo the archive_writer gap).

## Retention policy v1 (Wave-3 design input)

### Configuration surface
Follow `config.py` conventions: nested `BaseModel` settings class, `#:` docstring comments carrying rationale, `Field(default=..., ge=…)` guards, env prefix `PAA_` (Settings is `BaseSettings`; nested classes map to `PAA_<CLASS>__<FIELD>`). Proposed **`RetentionSettings`** (new class → **contract**: new config keys; `config.py` is a shared single-writer file — the D3 implementer owns it that wave, per ownership note):

- `enabled: bool = True` — master switch for the retention daemon tick (off = today's behaviour, exactly).
- `dry_run: bool = True` — **first-tick-preview discipline copied from the curator** (daemon.py:473 is the precedent; default-safe direction).
- `execution_runs_retention_days: int = Field(default=30, ge=1)` — finally gives `trace_retention_days` an enforcer; reuse `ObservabilitySettings.trace_retention_days` value or supersede it (deprecate-and-alias like `minio_*` → `s3_*` precedent, config.py:174-191).
- `queue_done_retention_days: int = Field(default=7, ge=1)` — delete `status='done'` rows older than N; `queue_dead_retention_days: int = Field(default=30, ge=1)` — dead letters are evidence, keep longer (or `None`=forever).
- `recovery_marks_retention_per_correlation: int = Field(default=3, ge=1)` — keep newest K marks per lineage (see finding F-3).
- `vacuum_interval_hours: int = Field(default=24, ge=1)` — schedule `Database.vacuum()` + `integrity_check()` (integrity check must run **before** vacuum; vacuum only if integrity clean).
- `cold_lake_gc: Literal["off", "dry-run", "on"] = "off"` — v1 ships off; enabling requires the blob-reference census (below).
- `log_rotation_mb: int = Field(default=10, ge=1)` + `log_retention_files: int = Field(default=5, ge=1)` — stdlib `RotatingFileHandler` on `runtime.log` (cli/chat.py:222 is the single open point).
- `workspace_retention_days: int | None = None` (None = never; explicit opt-in — workspaces may be the operator's only copy of results).

### Per-domain defaults & safety gates
1. **Ledger events: NEVER deleted in v1.** The spec allows archival, but "the ledger remains the source of truth and is not silently pruned" + the crash-recovery design (boot sweep reads it) make any truncation a large, risky change. v1 = document "append-only, unbounded by design; archival via `paa ledger export` + INV-09 restore (dependency posted in COMMS)". Wave-3 D3 should implement the **retention report row** for the ledger (count, bytes, oldest event) but not deletion.
2. **Cold-lake blobs: GC only in dry-run in v1.** Deletion is gated on a **reference census** assembled from: `cold_lake_signals.blob_uri`, `cold_lake_artifacts_archive.blob_uri`+`sha256_checksum`, blobbed journal payload descriptors (`maybe_blob_payload` stubs in ledger payloads), run-token evidence digests, attest/observe bundle manifests. A blob not in the census is deletable; the census must be computed in the SAME transaction boundary as deletion attempts (TOCTOU: a concurrent artifact archive between census and unlink). Integrity-before-delete: re-hash via `cas.stat`/`get_stream` or accept digest=address (CAS address *is* the sha256, so verification is implicit — but `ArtifactArchive.verify` remains the belt-and-braces pre-check for referenced blobs). **Idempotency: delete-then-recheck (delete returns False benignly on already-gone, cas.py:630-636).**
3. **Queue done/dead: batched DELETE with `completed_at < cutoff`, logged counts (`queue.retention_swept`, removed=X) — mirror the `reclaim_expired` logging shape (sqlite_backend.py:415-419).** Dead-letter deletion must log each removed message id at WARNING first (evidence destroyed — audit trail is the log line; alternative: dead-letter *export* before delete, deferred to v2, flag in COMMS).
4. **Recovery marks: keep newest K per correlation** — `DELETE FROM hot_serving_recovery_marks WHERE correlation_id=? AND state_version < (SELECT MAX…)…` — but only for **terminal** lineages (join `system_state_correlation_head.is_terminal=1`; an open lineage's marks are live restore material — same principle as runs.py:539-542 "an ancient in-flight row is evidence of an unresolved crash").
5. **Exec runs: call the existing `purge_older_than(now - retention_days)`** — unfinished runs never purged (already enforced runs.py:540-542).
6. **WAL/DB: `integrity_check()` then `vacuum()` on interval; never inside a transaction (database.py:613-620 contract).** Log `database.integrity_ok` / `database.vacuumed` (exists).
7. **TUI/logs: RotatingFileHandler at the single open point; graceful degrade preserved (chat.py:223-224's OSError return stays).**
8. **Evidence/CI: document GitHub artifact retention default; add `retention-days` explicit value in bundle-verify upload (small, safe YAML edit — flag to Wave 3 owner of that file).**

### The dry-run report
One structured report per sweep, same shape discipline as `CurationReport`/`DecayReport` (dataclass + `summary()` dict): per-domain `{scanned, would_delete, deleted, kept_live_reference, errors}` + a `ledger_census` row (events, bytes, oldest). Emit ONE log line per domain (never per-row; precedent: `_COST_GATE_SUGGESTION_LIMIT` bounding, curator.py:73-80). Dry-run mode shows exactly what would be deleted, per domain, with the blocking reason for each kept item.

### Where the tick runs
Extend the daemon's maintenance loop with a **fifth tick** (`retention tick`) after curation, serialized behind the same `_curation_lock` is NOT required (retention touches different tables) but must NOT interleave with the curator's own DELETE phases on `hot_serving_active_facts` — it doesn't (retention v1 never touches facts). Supervised by the existing `_supervise` wrapper; first tick dry-run via the preview-flag pattern (daemon.py:93-94 precedent).

### Bounded-growth long-horizon test design
Realistic split:
- **CI (fast, deterministic):** synthetic growth harness `tests/retention/test_bounded_growth.py`: seed N=2000 done queue rows + 500 dead + 300 terminal-lineage recovery marks + 200 finished runs with fixed `now` injection; run the retention tick with `dry_run=False` and injected clock; assert counts shrink to policy bounds and idempotent re-run deletes 0. Fail-first: without the fix the counts never shrink (fails on main today).
- **Soak script:** `scripts/drill_retention_soak.py` modelled on `scripts/drill_kill_resume.py`'s conventions (argparse, `--dry-run` default, ScriptedModel where a model is needed, exit non-zero on assertion): loop k=1..K iterations of {enqueue+ack M messages, archive artifacts, checkpoint workspaces}, run retention tick every j iterations, snapshot `dbstat` page counts + `cold_lake` blob count + `queue_messages` COUNT(*) + file sizes into a CSV; assert per-iteration growth converges (slope → 0) rather than monotonic. Report the CSV path in output for human eyeballing. Multi-day wall-clock is out of scope for CI; the soak script is the "synthetic long-horizon" instrument the spec asks for, run on demand and by the operator.
- **Bounded-growth assertion in unit tests:** reuse the freeze-clock utilities the decay/tier suites already use (tests pass `now=` everywhere; decay.py:193, tier.py:143).

### Write-sets / contract-set / fail-first test plan for Wave 3 D3
- **Write-set (suggested):** `src/paa/config.py` (RetentionSettings — single writer that wave), new `src/paa/retention/` module (sweeper: `src/paa/retention/sweeper.py`), `src/paa/daemon.py` (tick wiring), `src/paa/observability/runs.py` (no change — call it), `src/paa/storage/queue/base.py`+`sqlite_backend.py`+`redis_backend.py` (`purge_done_older_than`), `src/paa/cli/chat.py` (rotation), new `scripts/drill_retention_soak.py`, new `tests/retention/`, docs: `docs/operations/retention.md` (the "documented, configurable defaults" exit criterion) + ADR (retention policy; cites spec §6.2).
- **Contracts (new):** all `RetentionSettings` keys above (env `PAA_RETENTION__*`); the `purge_done_older_than`/`purge_dead_older_than` queue-backend methods (abstract → all three backends must implement — test-queue fakes in tests/context also implement `reclaim_expired`, precedent tests/context/test_allocator.py:121); the retention-tick log event names.
- **Fail-first tests (each fails on main today):** (1) queue done-row count after tick < before (no tick exists); (2) recovery-mark count per terminal lineage ≤ K; (3) execution-run purge actually invoked by daemon (mock the store, assert call); (4) `runtime.log` file count stays ≤ N after M sessions (no rotation exists); (5) dry-run report equals wet-run report on identical DB (dry_run must delete nothing); (6) blob GC refuses to delete a blob referenced by an artifact row (census gate); (7) re-run of tick deletes 0 (idempotency); (8) integrity-failure blocks vacuum (inject corrupt DB in test).
- **Order-of-work note:** retention tick must be *observability-first* — the report alone (no deletes) is a safe, valuable Wave-3 increment even if deletion gates slip.

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- **Source:** the retention sweeper reads the DB and filesystem only; its sources are the six census queries above. Hostile input: malformed `blob_uri` strings (null/foreign-scheme — `_digest_of` already tolerates, artifacts.py:359-369), rows with future timestamps (cutoff comparisons must be timezone-aware — reuse `from_iso`/`utc_now` everywhere, decay.py precedent at 39-58 rejects naive datetimes loudly).
- **Load (100x, concurrency, partial failure):** keyset pagination + batching like DecaySweeper (batch_size>=1 guard, decay.py:170-180); the census DELETE races a concurrent `archive()` on the same digest → benign-already-deleted contract (cas.py:630-636 returns False, not error); partial failure mid-batch is safe because every unit is an independent row/blob (no cross-domain transaction — deliberate).
- **Hostile input:** oversized deletes in one statement → batch like decay; injected failure of `integrity_check` must abort vacuum (fail-closed); a census row with a NULL digest column must be skipped-and-counted, never crash the tick (curator's per-phase error isolation precedent, curator.py:481-483).
- **Operability:** every tick observable (report + one log line per domain); rollback = `RetentionSettings.enabled=False` (no schema migration in v1 — deletion is data-only, restore from INV-09 backup if misconfigured; dead-letter deletion is the one irreversible action → default conservative 30d + WARNING log per id).
- **Reversal:** test (1)-(4) above each fail if the retention tick is reverted/removed; the dry-run report test fails if `dry_run` ever mutates (mutation-detector: row counts unchanged).

## Out-of-scope findings (unbounded growth found while mapping)

1. **F-1 (high): `queue_messages` grows without bound.** `done` and `dead` rows are never deleted; the only deletion is `purge(stream)` with zero production callers [VERIFIED M5/M8]. Every acked task message lives forever in the hot DB. Also flagged by nothing in prior audits I read (agent-19/20/26 don't name it) — new finding.
2. **F-2 (high): production decay evictions delete facts without the cold-lake summary.** `archive_writer` resolves to `None` because Runtime exposes no such attribute [VERIFIED daemon.py:432-435,482]. The documented "evicted facts are compressed to a one-line summary … nothing is truly lost" (decay.py:140-143) is not what runs; the archive path is dead code in production wiring. FIX (W3): wire a real archive writer (the cold-lake signals recorder is the natural candidate — `record(channel="memory_eviction", …)` at decay.py:311-315 expects exactly that protocol).
3. **F-3 (medium): `hot_serving_recovery_marks` grows without bound** — one row (with full manifest JSON) per (correlation_id, state_version), upserted at every pre-mutation checkpoint (recovery.py:1102-1148; schema_sqlite.sql:499-513); no DELETE anywhere [VERIFIED M8].
4. **F-4 (medium): `runtime.log` unbounded, no rotation** [VERIFIED cli/chat.py:222; audit F-19-09]. Plus the two dead knobs (`trace_retention_days`, `purge_older_than`) — enforcement gap, not just doc gap.
5. **F-5 (low): `ContentAddressedStore.clear_staging` never runs in production** — crash-abandoned `.part` files accumulate until a manual call [VERIFIED M6; tests/storage/test_coldlake.py:443 only caller].
6. **F-6 (low): SQLite WAL relies on engine autocheckpoint**; explicit checkpoint only at close (database.py:266). Acceptable for the laptop topology, but a long-lived `paa serve` never TRUNCATEs the WAL; VACUUM never runs (space from the curator's DELETEs is never reclaimed).
7. **F-7 (info): CI bundle upload lacks explicit `retention-days`** (.github/workflows/bundle-verify.yml:226-230) — default GitHub retention applies; should be pinned and documented.
8. **F-8 (info): workspaces under `<paa-home>/workspaces` have no cleanup path at all** (only the drift-mirror GC exists) — partially D1 territory (orphan cleanup), partially D3 (workspace retention knob proposed above, default off).

## Alternatives rejected (design rationale)

- **A single "retention service" process** — rejected: the daemon is the existing supervision point; a separate process doubles the crash surface D1 already covers.
- **Deleting ledger events after archival in v1** — rejected: the boot sweep, idempotency dedupe and chain verification all read the full ledger; truncation breaks replay-by-default until INV-09's restore is proven; v1 documents instead.
- **Background lock-reaper for `queue_locks`** — rejected: lazy expiry at acquire is already correct and documented (sqlite_backend.py:471-476); adding a reaper would race it for no benefit.
- **Storing decayed confidence** — already rejected by decay.py:5-13 (crash safety); the retention design keeps derived-not-stored discipline everywhere.

## What I did NOT verify

- Did not run any soak/multi-day test (none exists; that is the deliverable design above).
- Did not execute the full pytest gate (scoped only, per standing orders §17).
- Postgres substrate paths asserted from code reading only (no server available in this sandbox); the decay/tier keyset fixes cite REV R-W5-002 for the Postgres UUID behaviour but I did not re-verify on a live Postgres.
- Redis queue backend's `reclaim_expired` (redis_backend.py:475) read but not executed.
- Bundle accumulation in CI over time is an account-level GitHub fact, not repo-verifiable.
