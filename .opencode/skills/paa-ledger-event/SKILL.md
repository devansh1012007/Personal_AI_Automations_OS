---
name: paa-ledger-event
description: Use when adding or changing a ledger EventType, its payload, replay projection, recovery behavior, or golden test in this repository. The ledger is the source of truth; every side effect must be replayable.
---

# Changing the ledger event vocabulary

## The invariant

The ledger is the truth. Redis, queues, vector/graph indexes and the filesystem are
derived views rebuilt by replay. Two non-negotiables:

1. **Ledger event before side effect, always.** A crash between event and work is
   recoverable; the reverse is not.
2. **Everything else must be replayable.** New state that is not derivable from events
   needs a snapshot *and* a recovery rule (`ledger/store.py::save_snapshot` /
   `load_snapshot`, plus the sweep in `ledger/recovery.py`).

## Every EventType touches, at minimum

- `core/types.py` - the `EventType` member, plus `TERMINAL_EVENTS` if it ends a lineage.
- `ledger/replay.py` - `_PHASE_MAP` and the projection `match`, or `_NO_PHASE_CHANGE` if
  it is informational.
- Its emitter: `agents/orchestrator.py` for lifecycle events, `pipelines/builtin.py` for
  extracted stages, `ledger/recovery.py` for recovery/rollback events,
  `models/router.py` for `MODEL_ESCALATED`.

Never append outside `ledger/store.py`: it assigns `state_version`, links `prev_hash`,
and updates the head projection in one transaction.

## Payload rules

- `EXECUTION_COMPLETED` fires **per step**, not per task (ADR-0010); it is not terminal.
- Payloads are forward-compatible through the `v` field (ADR-0046). Add fields
  optionally; old events must replay identically.
- Idempotency keys include an attempt counter (ADR-0008).
- Ids are UUID `NewType`s (`CorrelationId`, `SessionId`, `TaskId`) - never bare strings,
  never assumed monotonic.
- Hashing uses `ledger/events.py::canonical_json` (sorted keys, no whitespace). Any
  serialization change is a data migration, because it breaks the hash chain.

## Tests the change must carry

- A golden payload at `v=1` (shape-checked, not event-sniffed).
- Replay coverage: the Hypothesis property over arbitrary event orderings in
  `tests/ledger/test_replay.py` must stay total - no event may crash the fold.
- A recovery test if the event can be left in-flight: a crash between event and work,
  simulated by closing the DB mid-lineage and reopening (committed transactions
  survive, uncommitted vanish), then the sweep must settle it exactly once.
- If it is a skipped/refused lineage (the `SKIPPED_*` exemptions), pin that it never
  re-queues as resumable task work.

Also update `docs/modules/ledger.md` and any ADR if the decision is a deviation from
the RFC - no silent deviations.
