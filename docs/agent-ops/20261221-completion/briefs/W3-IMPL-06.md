# Brief W3-IMPL-06 — Retention/compaction lifecycle (Task T-306: D3 + T-302 deferral)

## Why
Spec §6.2 + INV-10's map: no retention policy exists; growth findings are real (queue done/dead rows never deleted; production decay evictions run with archive_writer=None — facts deleted without cold-lake summaries; recovery_marks unbounded; clear_staging/vacuum/purge_older_than unscheduled). Also inherited from T-302: redis-queue re-sweep enqueue dedup (deferred to you — queue files are yours this sub-wave).

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-10-retention.md` — IN FULL (its policy v1 design, RetentionSettings contract-set, growth findings, soak-script design)
3. `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-02-T-302.md` — the deferred redis-queue re-sweep dedup item
4. The mapped machinery: queue store (src/paa/storage/queue*.py), decay sweep (memory/daemon), WAL/vacuum, cold-lake references, `src/paa/config.py` conventions

## Task (per INV-10's design + D-005 interlock ruling)
1. Retention policy v1: `RetentionSettings` config block (documented, configurable defaults per domain — ledger/cold-lake/indexes/queues+leases/WAL/artifacts/TUI-state/bundles) in src/paa/config.py following its conventions; dry-run mode reporting what WOULD be archived/deleted.
2. Implement the safe cleanups: queue done/dead row deletion (bounded, observable, idempotent — and the redis-queue re-sweep enqueue dedup from T-302's deferral); decay-eviction archive gap (production decay must not delete facts without the cold-lake summary — wire the archive_writer honestly or gate the eviction, per INV-10's design); recovery_marks bounds; schedule clear_staging/vacuum/purge_older_than where INV-10's design says.
3. Safety gates: the LEDGER IS NEVER PRUNED (source of truth stays append-only — archives preserve verifiable history with causal references); content deletion blocked while live references require it (the D3 GC interlock with backup/restore: retention must check references — including future backup manifests — before deleting blobs); restore/integrity check before irreversible cleanup; dry-run before run.
4. Bounded-growth long-horizon evidence: the soak/synthetic-growth test INV-10 designed (multi-cycle growth with retention on → resource usage stays bounded; replay + verification still pass). Realistic runtime, deterministic.
5. Fail-first tests for each cleanup (before: unbounded; after: bounded + observable + idempotent).

## Ownership
WRITE-SET: new retention module (src/paa/ops/ or where INV-10 indicates), `src/paa/config.py` (RetentionSettings block), `src/paa/storage/queue*.py` (queue cleanup + redis dedup), `src/paa/memory/**` / decay sweep site (the archive-writer fix), daemon maintenance wiring IF INV-10's design puts it there (tests/daemon coordination via COMMS), the soak script under `scripts/` or `tests/` per design, `tests/**` (your new), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-06-T-306.md`. FORBIDDEN: backup module (recovery agent owns), runtime.py, core/types.py, models, agents/, ledger/recovery.py, thread/**, cli/main.py.

## Verify
Scoped: `.venv/bin/python -m pytest tests/storage tests/memory tests/daemon -q` + your new tests green; ruff; mypy. Commit code then report (trailers Task: T-306, Agent: W3-IMPL-06, Wave: 3). Final message ≤8 lines.
