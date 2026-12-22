# Brief W3-IMPL-01 — Intake/idempotency fault-class pinning (Task T-301: D1 class 5 + class 3-adjacent)

## Why
Spec §6.3 fault class 5: "duplicate trigger/redelivery and exactly-once intake effects". INV-08 found: queue exactly-once + ledger dedup + fold are PINNED; the end-to-end intake path is NOT (and the ambient producer has no production consumer — a documented gap, NOT yours to build). Your job: pin duplicate-redelivery behavior on the intake surfaces that exist, fail-first, and fix any real dedup holes at the root.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-08-fault-matrix.md` — §class 5 rows + the ambient-producer finding
3. The intake machinery: trigger/eligibility events (src/paa/ambient/**), the intake guard, daemon queue ingestion (src/paa/daemon/**), and the existing pinned tests INV-08 names (queue exactly-once, ledger dedup) — locate and read them

## Task
1. Map the existing intake surfaces end-to-end (trigger → eligibility → intake → queue → effect) and identify where duplicate delivery can enter TODAY (redelivered trigger, double-ingested signal, daemon restart mid-intake).
2. Write fail-first tests pinning exactly-once intake effects for each real entry point (duplicate trigger redelivery; duplicate signal ingestion; restart mid-intake resume). Each test asserts the no-duplicate-effect invariant (one row, one effect, idempotent re-run).
3. If you find a real dedup HOLE (not just unpinned behavior): fix at the root (idempotency key at the intake boundary, deterministic dedup) — no band-aids.
4. Do NOT build the missing ambient consumer (documented gap, D-008; out of scope).
5. Document the per-fault recovery decision (resume/refuse/reconcile/compensate/park) for what you pinned — T-308 will consolidate into the register.

## Ownership
WRITE-SET: tests/ambient/**, tests/daemon/**, src/paa/ambient/** (root-cause fixes only), src/paa/daemon/** (root-cause fixes only), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-01-T-301.md`. FORBIDDEN: src/paa/storage/queue*.py (reserved for W3b retention work), ledger/recovery.py (T-302), thread/** (T-303), policy/mandate (T-304), models/adapters (T-307), backup (T-305).

## Verify
Scoped: `.venv/bin/python -m pytest tests/ambient tests/daemon -q` green + your new tests; ruff; mypy. Commit code then report (trailers Task: T-301, Agent: W3-IMPL-01, Wave: 3). Final message ≤8 lines.
