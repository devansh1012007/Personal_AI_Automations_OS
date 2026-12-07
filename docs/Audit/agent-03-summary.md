# Agent 03 Audit Summary — Event Ledger, Event Schema & Hash-Chain Integrity

**Full report:** `agents/agent-03-ledger-events.md` (36,357 bytes) · **Skill:** `skills/agent-03-ledger-events/SKILL.md`

## Scope
Audit event creation, canonical serialization, hash chaining, append-only guarantees, uniqueness/idempotency, and event-type registration. This is the highest-priority invariant in the system.

## Assigned primary scope
- src/paa/ledger/events.py
- src/paa/ledger/store.py
- src/paa/ledger/__init__.py
- src/paa/core/types.py (event vocabulary)
- tests/ledger/

## Files reviewed (report lists ~43 referenced entries; exact list in full report)

## Findings summary
**Total: 10** — Medium: 4, Low: 3, High: 1, Improvement: 1, Nit: 1

## Key findings
- **F-03-01** — Payloads carrying datetime/set/BaseModel append successfully but permanently fail chain verification (false tamper alarm)
- **F-03-02** — The digest does not cover envelope metadata; verify_chain is blind to tampering of event_id, session_id, causation_id, agent_role, execution_mode, attempt and discriminator
- **F-03-03** — The replay fold raises on malformed payloads, contradicting its totality contract
- **F-03-04** — Crash-resume reuses the loop-local `attempt=0`, so the dedupe suppresses the resumed step's EXECUTION_STARTED and defeats the recovery retry ceiling
- **F-03-05** — The 8 KB inline payload limit is not enforced at the store; task-lineage payloads are unbounded
- **F-03-06** — One future-vocabulary head row aborts the entire boot sweep (and every `open_correlations` caller), beyond the one-way door's stated blast radius
- **F-03-07** — `apply_event` resets the projection's modality on every event, including phase-inert audit rows that do not carry the lineage's modality
- **F-03-08** — The boot sweep silently truncates at 1,000 open lineages
- **F-03-09** — Append-only is enforced by convention only — no database-level guard on `system_state_ledger`
- **F-03-10** — The head projection's `updated_at` is the last event's construction timestamp, not the append time

## Tests inspected
- `tests/ledger/test_store.py` (713 LOC, read in full): append/version assignment, genesis linkage, payload round-trip, session/causation persistence; ADR-0008 idempotency (redelivery suppressed + original payload wins, genuine retry recorded, discriminator separates concurrent steps, key stability/sensitivity, 20 racing coroutines → 1 row, 25 concurrent distinct appends → dense versions); chain integrity (clean verify, payload tamper, deletion as version gap, verify_all); unsealed-event guard; head projection boundedness; reads; snapshots; racing savepoint/version-collision paths with fake connections (545–714).
- `tests/ledger/test_replay.py` (314): purity/determinism/associativity, unknown event tolerated, phase derivation (happy path, partial plan, policy block, human gate parking, val...

## Conclusions
The ledger core is strong. `store.append` is a genuinely atomic,
correctly-serialized transaction on both substrates (advisory lock /
BEGIN IMMEDIATE + savepoint recovery + two distinct failure diagnoses), the
ADR-0008 key is implemented exactly as specified with original-wins
suppression, sequence numbers are DB-assigned and replay orders on the dense
per-correlation version, `TERMINAL_EVENTS`/`_PHASE_MAP`/`_NO_PHASE_CHANGE`
cover all 58 event types with no gaps, all 18 emit sites respect
ledger-before-side-effect and the ADR-0008 discriminator discipline, and the
test suite is unusually thorough for the paths it covers. The weaknesses
cluster in three places: (1) the digest plane — it is computed over
in-memory objects that storage can round-trip differently (F-03-01), and it
does not cover envelope metadata at all (F-03-02); (2) totality discipline —
the fold raises on malformed payloads (F-03-03) and the ADR-0046 one-way door
escalates to whole-sweep failure (F-03-06); (3) contract-vs-enforcement gaps —
the ADR-0008 attempt contract is misused by the step retry loop in a way that
defeats the recovery ceiling (F-03-04), and the N2.6 payload limit is
documented at the store but enforced only by two journals (F-03-05). None of
these corrupts the chain today; F-03-01 and F-03-04 are the two I would fix
first.
