# Brief W3-IMPL-05 — Portable backup / export / import / restore (Task T-305: D2 + fault class 10) — DEEP

## Why
Spec §6.1: JSONL ledger export exists but there is no portability story. INV-09 designed `paa-backup/1`. ORCH rulings (D-005) are binding: telemetry (`hot_serving_execution_runs`, `improvement_*`) EXCLUDED as derived; queue state EXCLUDED; Postgres backend → export refuses fail-closed in v1 (SQLite-first); D3 GC interlock noted (retention checks references before deleting — coordination only, not yours to build).

## Required reading (IN THIS ORDER)
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-09-backup-restore.md` — IN FULL (299 lines); its data-model inventory, format design, import validation sequence, snapshot boundary, per-boundary idempotent re-run, and CLI proposal are the approved design
3. `src/paa/ledger/` storage layer (how events persist; `LedgerStore.restore_event()` proposal in INV-09), the CAS/blob store, `src/paa/cli/main.py` (command registration conventions), `tests/conftest.py` (paa_home fixture for the clean-machine drill as a test)

## Task (per INV-09's design, plus D-005 rulings)
1. Export v1 (`paa-backup/1` directory format): manifest + per-table JSONL + blobs + files, digest list, rebuild instructions for derived state, version field, explicit refusal for unsupported versions.
2. Import into an EMPTY install with schema validation, ledger-chain verification, blob digest checks, provenance checks, signing-key AVAILABILITY metadata check (never export key material itself).
3. Snapshot boundary for backup-under-writes per INV-09's design (SQLite backup API).
4. Interrupted-import recovery: idempotent re-run at EVERY durable boundary (the boundary set from INV-09: {manifest, blobs, ledger-batch-k, tables, files, rebuild, verify}) — this IS fault class 10; write the fail-first interruption tests (interrupt at each boundary; re-run converges; no duplicate effects).
5. CLI: `paa backup export|import|verify` (registration in `src/paa/cli/main.py` — you are the sole writer of cli/main.py this wave).
6. Security: secrets NEVER bundled (attest keys, credentials, API tokens excluded) — negative test that greps the payload for credential paths/values; Postgres-backed store → deterministic refusal (honest error naming v1's SQLite scope).
7. Clean-machine restore drill as an automated test: fresh tmp paa_home → import → chain verify → replay smoke.

## Ownership
WRITE-SET: new `src/paa/backup/**` (or the location INV-09's design indicates), `src/paa/cli/backup.py`, `src/paa/cli/main.py` (registration lines only), `tests/backup/**` (new), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-05-T-305.md`. FORBIDDEN: ledger/recovery.py, runtime.py, thread/**, ambient/daemon, storage/queue* (queue export is EXCLUDED per D-005), models/adapters.

## Verify
Scoped: `.venv/bin/python -m pytest tests/backup -q` + `tests/ledger/test_export.py` green; ruff; mypy. Commit coherent units early (this is a big build — partial-committed green work beats a lost crash). Final message ≤8 lines.
