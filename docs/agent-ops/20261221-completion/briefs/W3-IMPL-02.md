# Brief W3-IMPL-02 — Sweep lock, concurrent writers, workspace/rollback (Task T-302: D1 classes 6 + 7 + 2-runtime)

## Why
INV-08 found class 6 MISSING: no cross-process sweep lock; `Runtime.build` always runs the boot sweep and requeue has no enqueue dedup → daemon + CLI both booting = the same task driven twice. Class 7 PARTIAL: kill-mid-rollback is pinned, concurrent workspace writers + rollback is untested. Class 2 runtime-side PARTIAL.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md` — §classes 2/6/7 + the design rule in recovery.py's own docstring ("recovery is idempotent; running the sweep twice must produce…")
3. `src/paa/ledger/recovery.py` IN FULL (it is your file this wave), the sweep invocation in `src/paa/runtime.py`, `tests/ledger/test_recovery.py` (49 tests)

## Task
1. **Class 6 root fix:** cross-process sweep mutual exclusion so daemon+CLI cannot double-drive. Design honestly from the storage layer you have (SQLite-backed lease/lock row in the ledger DB, or enqueue-dedup so a requeue of an already-queued lineage is a no-op — read the code, pick the root cause's fix, justify; the sweep must remain idempotent AND now single-flight). Consider: lock staleness (holder crash → lease expiry), no busy-wait, observability (a swept-by-someone-else is visible), and the CLI one-shot case (must not deadlock against the daemon).
2. **Class 7:** fail-first test for concurrent workspace writers + rollback (two writers on one lineage; rollback mid-flight of the other) — pin the invariant the effects/rollback machinery actually guarantees; fix at root if broken.
3. **Class 2 runtime-side:** partial workspace creation orphan cleanup on the runtime/ledger side — if INV-08's map says a hole exists there, pin/fix it; if T-303's thread-side owns it, stay off thread/**.
4. Document per-fault decisions (resume/refuse/reconcile/compensate/park) for T-308's register.

## Ownership
WRITE-SET: `src/paa/ledger/recovery.py`, `src/paa/runtime.py` (sweep invocation only), `tests/ledger/**`, `tests/daemon/**` (sweep-related only — coordinate with T-301 via COMMS if needed), `tests/integration/**` (sweep/concurrency tests), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-02-T-302.md`. FORBIDDEN: thread/**, ambient/**, policy/mandate files, storage/queue*.py, models/adapters, backup.

## Verify
Scoped: `.venv/bin/python -m pytest tests/ledger tests/daemon tests/integration -q` green + new tests; ruff; mypy. Commit code then report (trailers Task: T-302, Agent: W3-IMPL-02, Wave: 3). Final message ≤8 lines.
