# Portable backup / export / import / restore — W0-INV-09 — D2 (spec §6.1)

ORCH-DIGEST:START
status: DONE
task: D2 recon (W0-INV-09)
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-09-backup-restore.md)
commits: none — read-only (report uncommitted in worktree per recon-wave convention)
tests: .venv/bin/python -m pytest tests/ledger/test_export.py -q -> 5 passed; scratch boot probe (fresh PAA_HOME) -> clean verify_all_chains
needs_followup:
- Wave-3 implements: src/paa/backup/{manifest,exporter,importer}.py + cli/backup.py + LedgerStore.restore_event() + ADR + tests/backup/ (6 files)
- ORCH decisions: Open questions 1-5 (§ Open questions) — telemetry/workspaces inclusion, queue non-export, D3 GC interlock, postgres snapshot strength
- Handoff: INV-08/D1 fault-class-10 boundary vocabulary {manifest, blobs, ledger-batch, tables, files, rebuild, verify}
contracts_changed: none in repo — design proposes 4 new contracts (paa-backup/1 format, paa backup CLI doors, restore_event(), ADR)
ownership_violations: 0
digest_lines: 12
ORCH-DIGEST:END

## Working log

- 13:14Z — Brief, STANDING-ORDERS, 00-mission, spec §6.1 read. COMMS last line read: ORCH WAVE-0 DECISION @ 2026-12-21T13:13:50Z.
- Read in full: ledger/export.py, ledger/store.py, storage/relational/schema_sqlite.sql (all 683 lines), storage/relational/__init__.py, runtime.py build section, cli/main.py ledger doors, tests/ledger/test_export.py, config.py storage section.
- ~13:17Z — Scoped test run (test_export.py: 5 passed) + fresh-home boot probe (tree + clean chains). START posted to COMMS 13:18:24Z.
- ~13:20-13:30Z — Additional reads: events.py digest construction, coldlake cas/signals/artifacts outlines, queue backend, migrations runner refusals, doctor/serve doors, ADR index format, conftest fixtures. Design sections §3-§9 + alternatives + open questions written.
- 13:32Z — Final COMMS read before finishing (last line: own START 13:18:24Z; no new directives). DONE line posted. Report finalized.

## 1. On-disk data model inventory (the export contract's subject)

All state roots derive from `PAA_HOME` (`config.py:59-67`, default `~/.paa`; env override; `Settings.home` field at `config.py:1235`).

### 1.1 Relational DB — `state/paa.db` (SQLite, WAL) or Postgres

Single substrate choice via `StorageSettings.backend_relational` [VERIFIED config.py:83; relational/__init__.py:76-130]. SQLite opened in WAL mode + `synchronous=NORMAL` [VERIFIED database.py:307-311]; on clean close the WAL is checkpointed **TRUNCATE** so "a copy of the single .db file is a complete backup" [VERIFIED database.py:262-268]. Schema applied on boot via `MigrationRunner` (fresh = whole `.sql` file in one transaction; existing = stepwise migrations; **newer-than-build version refused by name** — `SchemaVersionError` [VERIFIED migrations.py:2139-2143, 2219]). Current `SCHEMA_VERSION = 7`, MIGRATIONS = versions 2..7 [RAN `.venv/bin/python -c "...print(SCHEMA_VERSION, [m.version...])"` -> `7, [2,3,4,5,6,7]`].

Tables (schema_sqlite.sql, with source-of-truth classification):

| Table | Lines | Class | Notes |
|---|---|---|---|
| `system_state_ledger` | 36-83 | **source of truth** | append-only, hash-chained, STRICT, idempotency-key unique |
| `system_state_correlation_head` | 99-114 | **derived** | head projection, rebuilt by replay of ledger (updated in append txn) |
| `system_state_snapshots` | 117-124 | **derived** | replay checkpoints (optimization only) |
| `cold_lake_signals` | 130-185 | **source of truth** (intake record) | raw signal payloads; `blob_uri` → CAS for oversized |
| `cold_lake_artifacts_archive` | 187-205 | **user data** (archive metadata) | `virtual_uri`, `absolute_host_path`, `sha256_checksum`, `blob_uri` → CAS |
| `hot_serving_entity_index` + FTS + triggers | 211-265 | **user data** (curated memory) | truth for entities; FTS derived by triggers |
| `hot_serving_active_facts` | 271-316 | **user data** | truth; embeddings derived in vector store (`embedding_status`) |
| `hot_serving_unresolved_buffer` | 320-339 | **user data** | human tie-break queue |
| `hot_serving_relationships` | 343-367 | **user data** | "durable record so the graph can always be rebuilt from relational truth" [VERIFIED schema_sqlite.sql:341-342] |
| `hot_serving_sessions` | 372-389 | **user data** | session registry |
| `hot_serving_task_workspaces_vault` | 391-404 | **user data** | task vault file mirror |
| `hot_serving_skill_registry` | 406-434 | **derived** (mirror of installed skills dirs + marketplace) | |
| `hot_serving_agent_registry` | 436-452 | **user data** | agent definitions |
| `hot_serving_execution_runs` | 457-482 | **derived** (telemetry) | observability |
| `hot_serving_evaluation_results` | 484-496 | **user data** (evidence) | eval verdicts |
| `hot_serving_recovery_marks` | 499-512 | **derived** | crash-drift checkpoints |
| `hot_serving_memory_registry` | 515-524 | **user data** (policy-ish config) | memory domain registry |
| `hot_serving_policy_rules` | 526-539 | **derived** (from repo policy file; `source_file` column) | |
| `queue_messages` | 551-592 | **operational state** | durable queue (ADR-0005); sqlite backend in same DB |
| `queue_locks` | 594-601 | **operational state** (leases) | reaped by expiry |
| `marketplace_packages` | 607-634 | **user data** | installed packages, signature, content_hash |
| `marketplace_trusted_keys` | 636-642 | **verification material** (public keys only — not secret) | |
| `improvement_reflections` / `improvement_skill_weights` | 648-673 | **derived** (analytics) | |
| `schema_migrations` | 679-683 | derived (version log) | |

### 1.2 Cold lake CAS — `cold_lake/`

`ContentAddressedStore` [VERIFIED cas.py:159-199]: blobs at `blobs/<hash[:2]>/<hash[2:4]>/<hash>.zst` (compressed, default) or `.bin` (raw); `staging/` for `.part` files with 1h grace [VERIFIED cas.py:88-97]. Every read verifies sha256 and raises `Corrupt` on mismatch [VERIFIED cas.py:422-430]. Content-addressed → dedup, no refcount; **garbage-collectible only via reference scan** (D3's problem). S3 backend (`minio_backend.py`) is the alternate substrate behind the same contract [VERIFIED config.py:88-100].

### 1.3 Derived indexes on disk

- `state/qdrant` — vector index (embeddings of facts; fact table is the truth, `embedding_status` column is the drain queue) [VERIFIED config.py:105, schema_sqlite.sql:288].
- `state/graph` — Kuzu graph mirror of `hot_serving_relationships` (rebuildable from relational truth) [VERIFIED config.py:108, schema_sqlite.sql:341-342].
- FTS5 virtual table + triggers — inside the DB, derived.

### 1.4 Other PAA_HOME roots (from full sweep [RAN rg 'home / "' src/paa -> all sites])

| Path | Class | Evidence |
|---|---|---|
| `vault/` (+ `vault/governance/`, `.paa-managed-hashes.json`) | **user data** (markdown strategic memory, RFC §9) | [VERIFIED world_model.py:21,37,73] |
| `workspaces/` | **user data** (host workspaces; effect rollback targets) | [VERIFIED config.py:138] |
| `state/workspace_restore_backups/` | derived (rollback prior-state captures) | [VERIFIED runtime.py:1052] |
| `threads/<id>.json` | **user data** (durable thread records) | [VERIFIED thread/record.py:285-302] |
| `sessions/` | **user data** (coder/pipeline transcripts) | [VERIFIED coder/agent.py:206, cli/pipeline.py:675] |
| `attest/attest-key.json` | **SECRET** (signing key, mode 0600; Ed25519 or HMAC dev fallback) | [VERIFIED cli/attest.py:163-191, attest/bundle.py:146-238] |
| `attest/<stamp>/`, `attest/record-<run_id>/` | **user data** (signed evidence bundles) | [VERIFIED cli/attest.py:214, recorder/core.py:602] |
| `observe/<run_id>/bundle.json` | **user data** (T1 observation bundles) | [VERIFIED observe/observer.py:441] |
| `record/<run_id>/` | **user data** (recorder artifacts) | [VERIFIED recorder/core.py:285] |
| `eval/<eval_id>/` | derived (eval artifacts) | [VERIFIED evals/runner.py:582] |
| `improve/` | derived (improvement artifacts) | [VERIFIED cli/improve.py:102] |
| `skills/personal/`, `skills/installed/` | **user data** (skills) | [VERIFIED chat/extensions.py:478-483] |
| `pipelines/` (+ `installed/`, forks) | **user data** (pipeline declarations) | [VERIFIED pipelines/registry.py:450, packages.py:992] |
| `credentials/<name>.json` | **SECRET** (broker-held credentials) | [VERIFIED credentials/broker.py:187-203] |
| `api-token` | **SECRET** (0600 bearer token) | [VERIFIED api/app.py:67-74] |
| `logs/` | derived (chat/runtime logs) | [VERIFIED cli/chat.py:220, tui/chat/journal.py:118] |
| `ui/chat-draft.json`, `exports/` | derived (TUI state) | [VERIFIED tui/chat/app.py:800,961] |

Secrets also live outside home: provider keys via `.env`/env (ADR-0020 [VERIFIED config.py:125-130 for S3; models use env names]), never in config values or ledger payloads. Attest bundle builder *actively refuses* secret-looking content (AKIA/sk-/PRIVATE KEY regexes) [VERIFIED attest/bundle.py:106-141] — precedent for the backup payload's no-secrets rule.

## 2. Existing JSONL export — exactly what it is and is not

`paa ledger export <out.jsonl> [--since N] [--json]` [VERIFIED cli/main.py:394-463]:
- Envelope `paa-export/1`: `{schema, seq, event_type, payload, digest}` per line, `sequence_id` asc, `json.dumps(sort_keys=True)` — byte-deterministic [VERIFIED export.py:49-100].
- `digest` = the **stored** `event_hash`, carried verbatim, *not* recomputed — the export is a copy, tamper-visibility is the consumer's check (`verify_all_chains` / recompute per line) [VERIFIED export.py:19-27].
- `--since` strict-above cursor for incremental export; non-integer refused [VERIFIED export.py:52-75].
- Empty ledger → zero-byte file, count 0 (a fact) [VERIFIED export.py:119-121; tests/ledger/test_export.py:73-80].
- Snapshot boundary is **"consistent-as-read"**: one SELECT over `events_after`, no snapshot protocol — an append committing mid-export may or may not be included; last `seq` makes the next incremental exact [VERIFIED export.py:123-128].

**Omissions (why D2 exists):** only ledger events — no blobs/CAS content or refs, no `cold_lake_signals`/`artifacts_archive`, no `marketplace_trusted_keys` (verification material), no vault/threads/sessions/skills/pipelines trees, no workspace artifacts, no signing-key *metadata* (key_id/algorithm — key itself must NOT travel), no derived-state rebuild instructions, no manifest/digest list, no import door at all (no CLI command consumes `paa-export/1` anywhere [RAN rg 'paa-export' src/ -> only export.py + cli/main.py producers; tests/ledger/test_export.py]). Export omits per-event fields `idempotency_key`, `attempt`, `discriminator`, `session_id`, `causation_id`, `agent_role`, `execution_mode`, `allocated_worker_image`, `recorded_at`, `state_version` [VERIFIED export.py:91-99 vs _SELECT_COLUMNS store.py:65-69] — an import from today's export could not rebuild chain digests (digest commits to those fields, see events.py below) nor preserve idempotency suppression. This is the concrete gap.

Supporting facts for the design:

- `compute_event_digest` commits to `{prev, correlation_id, event_type, state_version, payload, recorded_at}` via `canonical_json` (sorted keys, no whitespace, tz-aware datetimes) [VERIFIED events.py:152-187, 41-54]. `compute_idempotency_key` = sha256 of `correlation_id|event_type|attempt|discriminator` [VERIFIED events.py:148-149]. A restore-grade export therefore needs the **full row** (all 17 columns), not the `paa-export/1` view.
- Blob reference chain: `cold_lake_signals.blob_uri` / `cold_lake_artifacts_archive.blob_uri` hold `cas://<sha256>` [VERIFIED cas.py:127-156, signals.py:159-175]; oversized signal payloads (> 64 KiB `DEFAULT_INLINE_THRESHOLD_BYTES` [VERIFIED signals.py:54]) are offloaded to CAS with `content_hash` == the CAS digest — one value identifies the payload in both places [VERIFIED signals.py:160-169].
- Fresh-install baseline (the import target): [RAN scratch boot probe (Runtime.build on fresh tmp PAA_HOME, run_recovery=False) -> schema v7 applied, ledger count 0, `verify_all_chains` = {} (clean), tree = `state/paa.db` (438 KB post-checkpoint), `state/qdrant/`, `state/vectors/*.{json,npy}` (numpy fallback), `cold_lake/{blobs,staging}/`, `vault/`, `workspaces/`]. An "empty install" is therefore: schema present, zero rows, empty trees.
- `paa serve` is the long-running path where writes are active [VERIFIED cli/main.py:1043-1075 "Start the API and the background daemon over one shared runtime"]. Backup-under-writes must assume this.
- `hot_serving_sessions` currently has no writer in `src/paa` (only schema/migrations reference it) — dormant table [RAN rg 'hot_serving_sessions' src/paa -> migrations.py + schema only]. Export should still carry it (shape travels), row count will be 0 today.
- No ADR covers backup/portability [RAN rg 'backup' docs/adr/*.md -> no matches] — a new ADR is part of the contract-set.

## 3. v1 export format design — `paa-backup/1`

**Shape: a directory, not one file.** The data set spans a relational DB, a CAS of blobs, and file trees; a single archive file would force an in-memory or streaming tar format and lose per-artifact verifiability. A directory with a manifest and per-table JSONL mirrors `paa-export/1`'s inspectable-by-design posture and streams naturally.

```
<backup-root>/
  manifest.json           # the contract's head — see below
  tables/
    system_state_ledger.jsonl      # FULL row per line (all 17 columns), seq asc
    cold_lake_signals.jsonl
    cold_lake_artifacts_archive.jsonl
    hot_serving_entity_index.jsonl
    hot_serving_active_facts.jsonl
    hot_serving_unresolved_buffer.jsonl
    hot_serving_relationships.jsonl
    hot_serving_sessions.jsonl
    hot_serving_task_workspaces_vault.jsonl
    hot_serving_agent_registry.jsonl
    hot_serving_evaluation_results.jsonl
    hot_serving_memory_registry.jsonl
    marketplace_packages.jsonl
    marketplace_trusted_keys.jsonl
    improvement_reflections.jsonl
    improvement_skill_weights.jsonl
  blobs/<sha256>.zst              # stored CAS objects, copied as stored
  files/<home-relative-path>      # user-data trees, copied byte-exact
```

**`manifest.json` (versioned, additive-only within `/1`, same rule as export.py:46-49):**

```json
{
  "schema": "paa-backup/1",
  "format_version": 1,
  "paa_version": "<__version__>",
  "created_at": "<UTC ISO>",
  "schema_version": 7,
  "substrate": {"relational": "sqlite", "coldlake": "filesystem"},
  "snapshot": {"method": "sqlite-backup-api" | "checkpointed-file",
               "boundary": "<max sequence_id included>", "consistent": true},
  "tables": {"system_state_ledger": {"rows": 12, "sha256": "…", "file": "tables/….jsonl"}, …},
  "blobs":  [{"sha256": "…", "size_bytes": n, "compressed_bytes": m, "file": "blobs/<sha256>.zst"}],
  "files":  [{"path": "vault/governance/…", "sha256": "…", "size_bytes": n, "file": "files/…"}],
  "derived": {"excluded_tables": ["system_state_correlation_head", "system_state_snapshots",
                                   "hot_serving_recovery_marks", "hot_serving_execution_runs",
                                   "hot_serving_policy_rules", "hot_serving_skill_registry",
                                   "schema_migrations"],
              "rebuild": ["correlation_head:replay-ledger", "fts:entity-insert-triggers",
                          "vector:reembed-pending-facts", "graph:rebuild-from-relationships",
                          "skill_registry:rescan-skills-dirs", "policy_rules:repo-policy-file"]},
  "signing_material": {"attest_key_id": "<sha256-of-public-key-b64 | null>",
                        "algorithm": "ed25519" | "hmac-dev-fallback", "secure": true},
  "secrets_excluded": ["attest/attest-key.json", "credentials/", "api-token",
                        ".env", "state/workspace_restore_backups/"],
  "provenance": {"workspace_paths": [...distinct workspace_path values...],
                  "absolute_host_paths": [...from artifacts archive...]}
}
```

Decisions and rationale:

- **Full-row ledger JSONL, not `paa-export/1` lines.** The chain digests commit to `state_version`, `recorded_at`, `prev_hash` etc. [VERIFIED events.py:152-187]; the idempotency suppression needs `idempotency_key`/`attempt`/`discriminator` [VERIFIED events.py:107-149]. A separate full-fidelity stream keeps `paa-export/1` (a *consumer view*, deliberately digest-carrying-not-recomputing [VERIFIED export.py:19-27]) unchanged; conflating them would break the existing envelope's additive-only contract. Both doors can share `events_after`.
- **Derived tables are NOT exported; the manifest carries rebuild instructions.** `system_state_correlation_head` is written in the append transaction and rebuilt by replay [VERIFIED store.py:48-63, 321-337]; `system_state_snapshots` is an optimization [VERIFIED store.py:585-611]; Kuzu/graph and FTS are declared rebuildable from relational truth [VERIFIED schema_sqlite.sql:341-342, 242-245]; vector index is drained from `embedding_status='pending'` rows [VERIFIED schema_sqlite.sql:315-316, runtime.py:852-871]; `hot_serving_skill_registry` mirrors the skills dirs [VERIFIED chat/extensions.py:478-483]; `hot_serving_policy_rules` derives from a repo policy file (`source_file` column [VERIFIED schema_sqlite.sql:526-539]); `hot_serving_execution_runs` is telemetry (rebuildable from observe/journal artifacts, and telemetry loss is not data loss — but see Open question 2); `hot_serving_recovery_marks` are crash-window checkpoints, meaningless on another machine. Queue state (`queue_messages`, `queue_locks`) is deliberately NOT exported: leases are machine-local and expiry-based; in-flight work is recovered by the boot sweep from the ledger, not by shipping claimed messages. `schema_migrations` is the *target's* business — the importer's build brings its own version (and refuses mismatches).
- **User data in the DB travels as table JSONL** (`cold_lake_signals`, `artifacts_archive`, entities/facts/relationships/sessions/task-vault/agent-registry/evaluation-results/memory-registry, marketplace packages + trusted keys, improvement reflections/weights). All are TEXT/REAL/INTEGER columns with `json_valid` CHECKs — a JSON round-trip is faithful; STRICT tables refuse malformed rows at insert, so import gets schema validation for free at the SQL layer, on top of the manifest's row-count + digest check.
- **Blobs travel as stored (`.zst`), listed in the manifest by digest + both sizes.** The digest is the name; import verifies by recomputing after decompress (or by CAS read, which already verifies [VERIFIED cas.py:422-430]). Copying the stored bytes preserves compression and dedup. Raw (`.bin`) blobs travel as `.bin` — the manifest's per-blob entry carries the suffix.
- **User-data trees travel under `files/` with a digest list** — vault, threads, sessions, skills, pipelines, attest bundles (bundle dirs, NOT the key), observe/record bundles. Workspaces: included by default with an opt-out (`--exclude workspaces`): they can be huge and are host-mutated trees, but rollback/evidence references point into them — the manifest's `provenance` block records every `workspace_path`/`absolute_host_path` the DB references so restore verification can report which references are unsatisfiable (see §4).
- **Signing material metadata only.** `signing_material` carries the attest key's `key_id` (SHA-256 of the public key's base64 — an identifier, not secret material [VERIFIED attest/bundle.py:151-170]) + algorithm + secure flag. The private key file is in `secrets_excluded` and never written. `marketplace_trusted_keys` (public keys) travels as data — it *is* verification material, and public keys are not secrets.
- **Version compatibility / refusal.** `schema_version` in the manifest is compared against the importing build's `SCHEMA_VERSION` (import side) exactly as `MigrationRunner` refuses a newer database [VERIFIED migrations.py:2139-2143]: newer manifest → named refusal, "export is from a newer schema, refusing"; older manifest → refused too in v1 (no downgrade path exists; no silent partial import). `format_version` > 1 → refusal naming the version. Unknown future fields are *survivable* (additive-only rule), unknown *tables* are carried but reported (the runner's extra-table precedent [VERIFIED migrations.py:86-89]).

## 4. Import design (into an empty install)

Door: `paa backup import <backup-root>` — steps, each a durable boundary (§5 of the report elaborates failure semantics):

1. **Manifest parse + version gate.** Refusals (exit 2, `import refused:` prefix, matching the CLI refusal conventions [VERIFIED cli/main.py:423, cli/attest.py:200-212]): missing/corrupt manifest, `schema` ≠ `paa-backup/1`, `format_version` unknown, `schema_version` ≠ this build's. Each refusal names the version pair.
2. **Precondition gate: the install must be empty.** Ledger `count() == 0` and the user-data trees empty (vault/threads/sessions/skills/pipelines absent-or-empty, CAS `blobs/` empty). A non-empty target is a named refusal — never a merge (merging two ledgers is a research problem: chain heads, sequence overlap, idempotency clashes; explicitly out of scope for v1, recorded as refusal text). This satisfies "import into an empty PAA installation".
3. **Digest verification of the payload itself.** Every `tables/*.jsonl`, `blobs/*`, `files/*` entry is hashed and compared to the manifest list before anything is written. A mismatch is a named refusal with the artifact named — a backup that cannot be verified is refused rather than half-restored ("A backup containing data but no way to verify or restore it does not satisfy this item" — spec §6.1).
4. **Blob placement (idempotent).** Copy each blob into the CAS at its content-addressed path; if the path exists with the right digest, skip. Content addressing makes this step trivially idempotent — a re-run after a crash at this boundary does nothing for the blobs already placed.
5. **Ledger restore.** Insert full rows preserving every stored field **including `prev_hash`/`event_hash`/`state_version`/`idempotency_key`** — via a dedicated `LedgerStore.restore_event()` raw-insert door (the existing `append()` re-seals and reassigns versions [VERIFIED store.py:145-230], which would break chain verification). Before commit: per-batch, recompute each event's digest with `compute_event_digest` and compare to the stored `event_hash`; then run `verify_chain` per correlation inside the import transaction. A mismatch is a refusal, not a partial import. Sequence ids are preserved (explicit rowid insert; global order matters to the incremental-export cursor semantics). `append_many`'s "valid prefix" logic does not apply — restore is all-or-nothing per batch, batch = one transaction, N configurable (default e.g. 1000 rows) to bound transaction size.
6. **Other tables.** Straight inserts in table-dependency order (FKs: entities before facts/relationships). STRICT + CHECK constraints validate shape; `queue_locks`-style operational tables are never imported (not exported).
7. **Derived-state rebuild.** Rebuild the correlation head by replaying ledger events per correlation (same upsert the append transaction performs [VERIFIED store.py:321-337]); FTS follows from entity inserts via the schema triggers [VERIFIED schema_sqlite.sql:247-265]; facts land with `embedding_status='pending'` → the vector drain re-embeds; graph mirrors rebuild from `hot_serving_relationships`; skill registry re-scans `skills/`; policy rules re-derive on next repo-policy load. The manifest's `derived.rebuild` list is documentation of exactly this contract.
8. **File trees.** Copy `files/*` into home-relative paths (recreate parents), verifying digests.
9. **Restore verification report** (the exit door prints; `--json` emits machine form): `verify_all_chains` result; blob reference check (every `blob_uri` in signals+artifacts resolves to an existing CAS object); provenance check (distinct `workspace_path`/`absolute_host_path` values — report which exist/absent on this machine); signing-key availability (`home/attest/attest-key.json` present? key_id matches manifest's? → "available" | "missing — signed evidence from the source install cannot be re-verified here until the operator restores the key out of band"); row counts vs manifest. Exit 0 only when the ledger chain verifies and every exported blob is present; provenance gaps are *reported* (workspaces may legitimately be absent — that's why the manifest records them), never silently dropped.

## 5. Snapshot boundary for backup-under-writes

The ledger is SQLite in WAL mode; the runtime may be a live `paa serve` daemon. The consistent cut options, verified against the code:

- **(A) SQLite backup API** — `sqlite3.Connection.backup(target)` on a *separate read connection* while the daemon writes: gives a page-consistent snapshot without stopping writes, WAL-aware. This is the recommended default for the SQLite substrate. The export must ALSO capture the other stores at a compatible boundary — but they are causal *after* the ledger cut, so the boundary rule is: **"ledger cut = sequence_id N (from the backup API snapshot); everything else captured at t ≥ cut"**. For cold lake blobs: blobs are immutable once written (content-addressed, `.part` staging excluded — sweep grace 1h [VERIFIED cas.py:88-97]), so copying the blob set is monotone: a blob written mid-copy is simply included or not, never torn. A signal row referencing a blob written *after* the ledger cut is harmless (import restores rows and blobs independently); the only inconsistency to refuse is a *row present without its blob* — caught by import's blob-reference check, and prevented on the export side by snapshotting **blobs after tables** and refusing (with a named re-run message) if a manifest-listed blob vanished (it cannot — blobs are never deleted by normal operation; D3's GC is the future caveat and must coordinate with backup: GC must not delete blobs between manifest listing and copy — flag as a D3 handoff).
- **(B) Checkpointed file copy** — the runtime's own close path does `PRAGMA wal_checkpoint(TRUNCATE)` so the single `.db` file is complete [VERIFIED database.py:262-268]; an operator shutting the daemon down can copy the file directly. The manifest's `snapshot.method` records which was used, and `boundary` records the max sequence_id included.
- **Postgres substrate:** the table JSONL path is substrate-neutral (read via the same `RelationalBackend`), so `paa-backup` works there; the "consistent cut" is a repeatable-read transaction over the read connection (single `SELECT` per table inside one transaction gives the same consistent-as-read semantics the JSONL export documents [VERIFIED export.py:123-128] — for v1 document this honestly rather than pretend SERIALIZABLE; a `pg_dump`-style consistent snapshot is future work if the postgres topology needs it).
- The documented boundary text (goes in the ADR + command help): *"The backup's ledger cut is the max `sequence_id` present in the snapshot; events appended after the cut are not in this backup; re-export is incremental for the ledger (`--since <cut>`) but v1 exports blobs and tables whole."*

## 6. Interrupted import recovery + idempotent re-run

Durable boundaries during import (in order): manifest-verify → blobs → ledger → other tables → files → rebuild → verify. Re-run semantics per boundary:

- **Interrupted during manifest/blob phase:** nothing DB-visible; re-run repeats verification and blob placement (content-addressed → skip-if-exists).
- **Interrupted during ledger restore:** committed batches persist; the next batch's transaction never started. Re-run: for each row, if `idempotency_key` exists → verify stored row equals backup row byte-for-byte (field-wise) and skip; else insert. The UNIQUE constraints (`uq_ledger_idempotency`, `uq_ledger_version`, `event_id UNIQUE` [VERIFIED schema_sqlite.sql:69-70]) make re-insert either a no-op-equivalent (suppressed-and-verified) or a loud collision → refusal. **No partial-batch ambiguity exists** because each batch is one transaction.
- **Interrupted during other-tables/files:** PK-idempotent (insert-if-absent + digest check) same as above; file copy is re-copy (idempotent by content).
- **Import never "converts unknown outcome to failure and blindly retries"**: every retry step first reads what is present and *verifies* it against the manifest; a mismatch between present state and backup is a refusal, not an overwrite (spec §6.3's discipline, applied at the import boundary).

**Handoff to INV-08 (fault class 10 — "restore/import interrupted at every durable boundary"):** D1's fault matrix owns the fail-first *tests* for interruption at each boundary; D2's implementation must expose the boundary list so the tests can target them. The boundary set above is the shared vocabulary: {manifest, blobs, ledger-batch-k, tables, files, rebuild, verify}. Flagged in COMMS as FINDING for INV-08/ORCH.

## 7. CLI surface proposal

**New `paa backup` typer group** (three doors), registered like `ledger_app` [VERIFIED cli/main.py:335-340, 1865]:

- `paa backup export <dir> [--since N] [--exclude workspaces] [--json]` — creates the `paa-backup/1` set. `--since` reuses `parse_since` refusal semantics for incremental ledger coverage (documented boundary caveat above).
- `paa backup import <dir> [--json]` — §4; refusals exit 2 with `import refused:`; the verification report is printed even on success.
- `paa backup verify <dir>` — offline check of a backup set against its own manifest (no home needed) + optionally against a home (`--against-home`): chain digests recomputed from the JSONL, blob digests, file digests, key-availability report. This is the "backup containing data but no way to verify" refusal made operational.

Rationale vs extending `paa ledger export`: the two doors have *different contracts* (consistent-as-read consumer view vs snapshot-boundary portability set); `paa ledger export`'s envelope is additive-only frozen at `paa-export/1` and must not grow blob/manifest semantics; `paa backup` names the operator's noun. CLI conventions followed: one-shot command builds Runtime, prints, closes [VERIFIED cli/main.py:3-5]; refusals use the `[red]… refused:[/red]` door + `typer.Exit(2)` for caller-input errors [VERIFIED cli/main.py:423-443]; `--json` for machine output [VERIFIED cli/main.py:447-457]. Implementation split: `src/paa/backup/{__init__,manifest,exporter,importer}.py` + `src/paa/cli/backup.py`; the SQLite backup-API snapshot lands in the exporter via a dedicated read connection.

## 8. Write-set, contract-set, fail-first test plan (Wave-3 input)

**WRITE-SET (proposed for the implementing agent):**
- `src/paa/backup/__init__.py`, `manifest.py`, `exporter.py`, `importer.py`
- `src/paa/cli/backup.py` + registration lines in `src/paa/cli/main.py` (near `ledger_app` add_typer at main.py:1865 — hotspot awareness: `cli/main.py` is not single-writer listed, but registration touches shared file; flag for ORCH sequencing)
- `src/paa/ledger/store.py`: add `restore_event()` (raw-insert door; ~40 lines, new method only — `store.py` is not a listed hotspot)
- `docs/adr/00XX-portable-backup-format.md` + `docs/adr/README.md` index row
- `docs/operations/` runbook page for export/import/restore (exists dir: `docs/operations/`)
- `tests/backup/` (new): `test_manifest.py`, `test_export.py`, `test_import.py`, `test_interrupted_import.py`, `test_restore_drill.py`, `test_no_secrets.py`
- `README.md` status block — via `scripts/status.py` only (hotspot rule [VERIFIED 00-mission.md:20-21]); `docs/agent-ops/CODE_MAP.md` row (hotspot, wave writer)

**CONTRACT-SET (new public contracts):**
1. `paa-backup/1` directory format + `manifest.json` schema (additive-only within /1; `/2` = new module docstring paragraph, mirroring `EXPORT_SCHEMA` discipline [VERIFIED export.py:46-49]).
2. CLI: `paa backup export|import|verify` command names + refusal exit codes (2 for input refusals, 1 for operational, matching `ledger export`).
3. `LedgerStore.restore_event()` — a new library door (documented: preserves digests; refuses on any constraint violation).
4. ADR: snapshot boundary semantics (backup-API cut, blobs-after-tables rule, secrets exclusion list, provenance reporting contract).

**Fail-first test plan (each test must fail without the implementation):**

- **Export determinism/coverage:** seeded home (events + one oversized signal blob + one archived artifact + vault file + thread record) → export → manifest lists all artifacts with correct digests/counts; re-export → byte-identical files (determinism, mirroring export.py's promise [VERIFIED export.py:30-32]).
- **Clean-machine restore drill (the automated §6.1 exit):** home A (seeded as above) → `paa backup export A-dir` → **fresh** tmp PAA_HOME B (`paa_home` fixture [VERIFIED tests/conftest.py:22-30]) → boot Runtime (schema applied) → close → `paa backup import A-dir` → assert: `verify_all_chains()` clean ({}), `read_correlation` events equal source events field-for-field (incl. `state_version`, `event_hash`, `sequence_id`), CAS blob readable via `get()` with digest match, `head()` projection rebuilt and equals source head, vault file bytes equal, thread record equal, `marketplace_trusted_keys` rows equal, vector/graph rebuild hooks ran (facts at `embedding_status='pending'` post-import).
- **Interrupted import at every durable boundary:** parametrized fault injection at {after manifest, mid-blobs, mid-ledger-batch (kill after batch 1 of 3), after-ledger, mid-tables, mid-files} — each: re-run import → completes; final state equals the uninterrupted drill's state; no duplicate rows (counts equal manifest); no lost rows.
- **Version refusal:** manifest with `schema_version: 8` → import refuses with a message naming 8 vs 7, exit 2, target home still empty (nothing half-imported). Manifest `format_version: 2` → refusal.
- **Non-empty target refusal:** home with 1 ledger event → import refuses (named), ledger unchanged.
- **Tamper refusal:** flip one byte in `tables/system_state_ledger.jsonl` → import refuses at digest verification naming the artifact; flip a payload field to break the chain → import refuses at digest recompute (this is the fail-first for `restore_event`'s verification).
- **Snapshot boundary (backup-under-writes):** open a Database + LedgerStore, begin appending from a *second* connection while `paa backup export` runs (the exporter's own read connection + backup API) → manifest is internally consistent: every event in the ledger JSONL satisfies its chain; `snapshot.boundary` = max seq present; no torn rows. (Postgres substrate path: env-gated, skipped like the existing server suites [ASSUMED, consistent with A-003 posture].)
- **No-secrets security tests:** seed home with (a) `attest/attest-key.json` containing a marker byte-string, (b) `credentials/x.json` with marker, (c) `api-token` with marker, (d) `.env` with marker — export → **grep the entire backup dir bytes for each marker → absent**; `secrets_excluded` lists all four; marker for a *deliberately included* file (vault) IS present (proves the test can detect, not vacuous). Additionally scan exported DB rows for the markers (signals' `raw_payload`, artifacts' `payload_content`) — catches accidental secret leakage *into data* on the export side, reusing the attest bundle's secret-regex precedent [VERIFIED attest/bundle.py:106-141].
- **Hostile input:** manifest with unknown top-level keys → survives (additive rule) but reports; `blobs/` entry with traversal path (`../escape`) in `file` → refusal (path joining must be lexical-path-validated — write the test adversarially); oversized manifest (`files` list with 10⁶ entries) → bounded, refused; duplicate `sha256` entries with different sizes → refusal; JSONL line with 10 MB single field → refused by bounded reader. Concurrency: two imports into the same home from the same dir in two processes → exactly one succeeds, other refuses on the empty-precondition gate (the gate must re-check inside the first write transaction).
- **Idempotent export re-run:** export twice → same digests (source unchanged) — trivially true but pins the contract.

## 9. Long-run test (Source/Load/Hostile/Operability/Reversal)

- **Source:** 100x scale — export of a ledger with ~10⁵ events + 10³ blobs must stream (per-table JSONL one-pass writes, bounded memory; batched restore transactions; the 10-min CI ceiling forces chunked design from day one).
- **Load:** backup export concurrent with an appending daemon (test above); import concurrent with nothing (empty precondition refuses early).
- **Hostile input:** the tamper/traversal/oversized/regex-secret tests above.
- **Operability:** observe (manifest is the operator's map: counts, digests, provenance report), roll back (import is additive into an empty home; a failed import leaves the target either empty or at a durable boundary that re-runs cleanly — no destructive path on the *target*; the *source* is never written by export), migrate (schema_version refusal gate is the migration story; no silent downgrades).
- **Reversal:** delete the exporter/importer → every test in `tests/backup/` fails (they import the modules); delete only `restore_event` → drill + interrupted tests fail on the raw-insert door; weaken the no-secrets filter → marker tests fail. The drill test is the spec's exit line made executable.

## Open questions for Wave-3 (decisions needed)

1. **`hot_serving_execution_runs` (telemetry) & `improvement_*`:** excluded as derived (my recommendation) or included for completeness? Excluding loses per-run telemetry history that is NOT rebuildable from the ledger alone (observability runs come from OTel spans; the `observe/` + `record/` bundles in `files/` carry the durable evidence). Recommendation stands (telemetry ≠ user data; evidence bundles travel via `files/`), but the implementing agent should confirm with ORCH.
2. **Workspaces in or out by default:** in (with `--exclude workspaces`) preserves evidence references; out keeps backups small. Recommendation: in, opt-out, because `absolute_host_path` references make restore verification honest only when the trees exist.
3. **Redis queue substrate:** queue not exported at all (my design) — correct per "Redis must never be the source of truth" [VERIFIED schema_sqlite.sql:544-548], confirm no one expects queue shipping.
4. **D3 (retention/compaction) interlock:** GC must not delete blobs referenced by an in-progress backup; needs a shared rule (backup takes a "blob lease" or GC reads manifest listing order). HANDOFF to the D3 owner when that wave starts.
5. **Postgres consistent-snapshot quality:** v1 documents consistent-as-read; a stronger cut (single snapshot transaction) is cheap to add later — decide whether §6.1's "documented snapshot boundary" wording is satisfied by the honest weaker cut (my reading: yes, because the boundary is *documented*, not claimed-stronger-than-it-is).

## Alternatives considered and rejected

1. **Extend `paa ledger export` to carry blobs/manifest** — rejected: `paa-export/1` is a frozen additive-only consumer-view contract [VERIFIED export.py:46-49]; grafting portability semantics onto it breaks the envelope's documented honesty rule (digest carried, not recomputed) and the incremental cursor semantics. Two doors, two contracts.
2. **Export the raw `state/paa.db` file (plus `pg_dump` for Postgres)** — rejected as the *primary* format: substrate-specific (a `.db` copy cannot restore into a Postgres install or a newer/older SQLite with confidence), opaque to inspection, and unversioned (no place for `schema_version` refusal metadata — the DB's own migration machinery would be the only gate, and it cannot refuse a *data* set older than this build's schema once the file is copied in place). A file copy remains the documented *operator* fallback for a stopped daemon (snapshot method B).
3. **Import by replaying events through `LedgerStore.append()`** — rejected: `append()` assigns new `state_version`s and re-seals digests [VERIFIED store.py:145-230]; the restored chain would not verify against the source's digests and idempotency-key suppression semantics would silently change. Hence the dedicated `restore_event()` raw-insert door with digest verification inside the import transaction.
4. **One tarball archive format** — rejected: no per-artifact digest verification without streaming machinery; directories keep the inspectable-by-design posture and let `paa backup verify` check offline without extraction.
5. **Include queue state in the export** — rejected: leases/claims are machine-local, expiry-based, and in-flight work is recovered by the boot sweep from the ledger [VERIFIED schema_sqlite.sql:544-548's "must never be the source of truth" + store.py:406-476 sweep entry]; shipping claimed messages would resurrect work the source machine may have completed.

## Verification of the claim (evidence index)

- Full-file reads: `ledger/export.py` (165), `ledger/store.py` (644), `storage/relational/schema_sqlite.sql` (683), `storage/relational/__init__.py`, `tests/ledger/test_export.py` (95), `tests/conftest.py` (191), `ledger/events.py` (§1-190), `cli/main.py` ledger+serve sections, `config.py` storage section, `runtime.py` build section, `database.py` connect/close/pragma sections, `coldlake/cas.py` (§1-200), `coldlake/signals.py` (§140-229), `coldlake/__init__.py` (99), brief + STANDING-ORDERS + 00-mission + spec §6.1.
- [RAN `.venv/bin/python -m pytest tests/ledger/test_export.py -q` -> 5 passed] (scoped, per standing order 17).
- [RAN scratch boot probe -> fresh-home tree + clean verify_all_chains; probe script written under /tmp only, process exited, nothing left running].
- [RAN rg sweeps for: paa-export consumers (producers only), `home / "` path sites (all of src/paa), `hot_serving_sessions` writers (none), `backup` in docs/adr (none)].
- What I did NOT verify: postgres substrate behaviors (no server, A-003); S3 cold-lake backup path beyond reading the contract (`minio_backend.py` read only in outline); the actual behavior of `sqlite3.Connection.backup` under concurrent WAL writers on this build (design-level claim, stdlib-documented); `docs/operations/` content beyond confirming the directory exists; the TUI `ui/`, `logs/`, `exports/` roots beyond locating their write sites; whether any `paa-*` tooling outside `src/paa` (scripts/) already manipulates PAA_HOME backups (scripts/ not swept — noted as residual gap; `scripts/status.py --check` untouched).

## Out-of-scope findings

1. `cold_lake_signals` rows are never deleted by current code and have no retention sweep — the `sync_status` lifecycle exists but D3 (retention) is the owner; backup's blob-reference check will surface dangling rows if D3 ever deletes signals without blobs. [VERIFIED signals.py read; classification only].
2. `hot_serving_sessions` is a dormant table (schema-only, no writer in src/paa) — either dead weight or future wiring; flag to the owner of sessions work.
3. `paa ledger export` CLI reads events twice (once for the summary, once inside `export_jsonl` — `cli/main.py:431-432` calls `events_after` then `export_jsonl` re-reads). Harmless at current scale; not my file to touch.
4. Fault class 10 overlap: INV-08 (D1) owns the interruption test matrix; my boundary list ({manifest, blobs, ledger-batch, tables, files, rebuild, verify}) is proposed as the shared vocabulary — posted as COMMS FINDING.
5. D3 interlock: blob GC vs in-flight backup needs a coordination rule (lease or manifest-order) — see Open question 4.
