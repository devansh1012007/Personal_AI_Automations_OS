# Brief W0-INV-10 — Retention / compaction lifecycle (plan item D3, spec §6.2)

## Why
Master spec §6.2 (uploaded at `/home/z/my-project/upload/2026-12-19-paa-master-completion-spec.md`): no complete end-to-end retention/compaction lifecycle exists. Retention must be defined separately for: append-only ledger events (never silently pruned), cold-lake content blobs and references, vector and graph indexes, queues and expired leases, WAL and database maintenance, thread/workspace artifacts, TUI and local run state, evidence bundles and CI artifacts. Requirements: ledger stays source of truth; archives preserve verifiable history and causal references; content deletion blocked while live ledger/evidence references require it; queue cleanup and lease reaping observable and idempotent; documented, configurable defaults; dry-run mode; restore/integrity checks before irreversible cleanup; long-duration tests show bounded resource growth.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. The spec §6.2 (the upload file)
4. Existing machinery to map: context-engine compaction (tests/context/test_compaction.py — note: this is CONTEXT compaction, a different thing; be precise), memory decay sweep (daemon — rg `decay|sweep` src/paa/), queue cleanup / lease reaping (rg `lease|reap|expired|cleanup` src/paa/), cold lake GC (rg `cold_lake` src/paa/storage/), WAL/maintenance (rg `wal|vacuum|checkpoint` src/paa/), retention of evidence bundles (rg `bundle|evidence` src/paa/ — bundle-verify CI artifacts)

## Task
1. Map EVERY existing cleanup/GC/retention-ish mechanism: what it deletes, when, its observability, idempotency, and test coverage. Distinguish context compaction (bounded context for the model — NOT data retention) from data retention.
2. For each spec-required retention domain (ledger events, cold-lake blobs, vector/graph indexes, queues/leases, WAL/DB, thread/workspace artifacts, TUI run state, evidence bundles/CI artifacts): classify EXISTS / PARTIAL / MISSING with evidence.
3. Design the retention policy v1: configuration surface (where do config defaults live — src/paa/config.py conventions), per-domain defaults, the dry-run report, the safety gates (no ledger event deletion without archive; blob deletion blocked while referenced — find the reference-tracking mechanism), archive format (ties into INV-09's export format — flag the dependency), and the bounded-growth long-horizon test design (synthetic growth harness? what's realistic in CI vs a soak script like scripts/drill_*.py).
4. Write-sets, contract-set (new config keys = contracts; config.py is a shared file — single-writer note), fail-first test plan.
5. Out-of-plan discoveries: any unbounded growth you find while mapping (unbounded queues? WAL growth? bundle accumulation) — report with evidence.

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-10-retention.md`. Read-only elsewhere. No commits. Scoped pytest allowed.

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; a Wave-3 planning input — be complete. COMMS ≤6 lines; final message ≤8 lines.
