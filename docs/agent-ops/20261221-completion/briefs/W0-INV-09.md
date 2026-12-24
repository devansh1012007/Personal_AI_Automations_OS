# Brief W0-INV-09 — Portable backup / export / import / restore (plan item D2, spec §6.1)

## Why
Master spec §6.1 (uploaded at `/home/z/my-project/upload/2026-12-19-paa-master-completion-spec.md`): JSONL ledger export exists, but no complete local data portability: consistent export (ledger events, content-addressed blobs, signing/verification material metadata, required indexes or rebuild instructions), import into an empty install with schema validation and integrity verification, restore verification (ledger chain, blob references, repository/workspace provenance, signing-key availability), backup while writes are active (documented snapshot boundary), interrupted export/import recovery + idempotent re-run, version compatibility and refusal for unsupported migrations, distinction between user data / derived state / caches / secrets, and a clean-machine restore drill. Secrets must never be bundled as ordinary backup payloads.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. The spec §6.1 (the upload file) — full requirements text
4. Existing export: rg `export` in src/paa/ledger/ (JSONL export mentioned in README status table), CLI doors (src/paa/cli/ — `paa ledger` commands), the cold lake blob store (rg `cold_lake|blob|cas` src/paa/storage/), attest signing material (src/paa/attest or evidence code), `paa_home` layout (src/paa/config.py / core paths)

## Task
1. Inventory the on-disk data model precisely: ledger storage (SQLite? file? both — check storage layer), blob store / filesystem CAS layout, indexes/projections, queue/lease state, workspace artifacts, signing keys (where they live, what "verification material metadata" means without exporting keys), evidence bundles. For each: is it source-of-truth (ledger events) or derived (rebuildable)? The export contract must distinguish.
2. Read the existing JSONL export code fully: what it covers, what it omits, its CLI surface.
3. Design the v1 export format (schema + versioning): which artifacts, manifest, digest list, rebuild instructions for derived state, explicit refusal for unsupported versions. Design import: validation steps (schema, chain verification, blob digest check, provenance), into an empty install. Design the snapshot boundary for backup-under-writes (ledger is append-only — what's the consistent cut? copy WAL? use the SQLite backup API if the ledger is SQLite? check how storage works).
4. Interrupted-import recovery: which durable boundaries exist during import (per-step: manifest→ledger→blobs→indexes); idempotent re-run semantics; the "interrupted at every durable boundary" tie-in with fault class 10 (INV-08 owns the test matrix — flag the handoff).
5. CLI surface proposal (e.g. `paa backup export/import` vs extending `paa ledger export` — check CLI conventions in src/paa/cli/ and existing command list in README).
6. Write-sets, contract-set (new file formats = contracts!), fail-first test plan including the clean-machine restore drill as an automated test (fresh tmp paa_home + import + chain verify + replay — see tests/conftest.py paa_home fixture), and security tests (no secrets in payload — grep payload construction for credential paths).

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-09-backup-restore.md`. Read-only elsewhere. No commits. Scoped pytest allowed.

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; a Wave-3 planning input — be complete. COMMS ≤6 lines; final message ≤8 lines.
