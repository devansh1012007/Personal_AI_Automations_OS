# Module: Ledger (`src/paa/ledger/`)

## Module identity

- **Name:** Ledger
- **Path:** `src/paa/ledger/`
- **Main responsibility:** The append-only, tamper-evident event log — the runtime's only source of truth. Every state transition is recorded here before any side effect.
- **Architectural layer:** Data (spine)
- **Entrypoints:** `LedgerStore.append()`, `LedgerStore.read_correlation()`, `project()` (replay), `RecoveryEngine.boot_sweep()`
- **Public interfaces:** `LedgerEvent`, `canonical_json`, `compute_idempotency_key`, `compute_event_digest`, `GENESIS_HASH` (`events.py`); `LedgerStore`, `CorrelationHead` (`store.py`); `TaskProjection`, `TaskPhase`, `apply_event`, `replay`, `project` (`replay.py`); `RecoveryEngine`, `RecoveryReport`, `RecoveryOutcome` (`recovery.py`)
- **Other modules that depend on it:** `agents/orchestrator.py` (emits every event), `runtime.py` (builds `LedgerStore`, `RecoveryEngine`), `api/app.py` (`/ledger/{id}`, `/tasks/{id}`), `cli/main.py` (`paa ledger`, `paa recover`, `paa status`), `daemon.py` (boot recovery), `ledger/recovery.py`, `ledger/replay.py`

## Purpose and responsibilities

The ledger is the spine. Redis, queues, vector/graph indexes, and the
filesystem are all derived views rebuilt by replay (`AGENTS.md:33`). Two rules:

1. **Ledger event before side effect, always.** A crash between the event and
   the work is recoverable; the reverse is not.
2. **Everything else must be replayable.** State not derivable from events needs
   a snapshot and a recovery rule.

Responsibilities:
- Immutable, ordered event storage with per-correlation `state_version`.
- Idempotent append (at-least-once → effectively-once).
- Hash chain for tamper evidence.
- Head projection for efficient recovery scans.
- Deterministic replay into a `TaskProjection`.
- Post-crash boot sweep with workspace reconciliation.

## Internal implementation

### `events.py` — event envelope
`LedgerEvent` is a frozen pydantic model (`events.py:132`). Chain fields
(`sequence_id`, `state_version`, `prev_hash`, `event_hash`) are `None` until
the store assigns them inside the append transaction; the sealed copy is
returned (`sealed()`, `events.py:201`).

`canonical_json()` (`src/paa/ledger/events.py:41`): sorted keys, no whitespace, non-ASCII
preserved — any serialization change breaks the hash chain (data migration).

`compute_idempotency_key()` (`src/paa/ledger/events.py:104`):
`SHA-256(correlation_id|event_type|attempt|discriminator)`. `attempt` permits
genuine retries; `discriminator` distinguishes concurrent same-typed events
(e.g. step index). This is ADR-0008 — the RFC's original key (without attempt)
made retries impossible under a UNIQUE constraint.

`compute_event_digest()` (`events.py:117`): binds `prev_hash`,
`correlation_id`, `event_type`, `state_version`, `payload`, `recorded_at`.

`is_terminal` property (`events.py:219`): membership in `TERMINAL_EVENTS`
(`core/types.py:273`).

### Policy decision payloads (P0.4)
The POLICY_*/gate emitters stamp the decision vocabulary NEW_PRODUCT_SPEC.md
asks for ("Each policy decision includes: rule/profile version and digest;
capability/action; target resource/path; decision and reason; whether the
decision came from a deterministic rule or human gate"). The additive keys,
on every new emission (ADR-0056):

- `v` (1), `source` (`deterministic_rule` or `human_gate`), `action`,
  `target` (`{"kind": "plan", "digest": …}`, the plan content address —
  `plan_digest_of()`, `src/paa/pipelines/builtin.py:82`) — always;
- `profile`, `profile_digest`, `profile_version` — present iff a policy
  profile is configured on the run (`_profile_evidence_keys()`,
  `src/paa/pipelines/builtin.py:166`); absent keys mean "no profile", and
  the fold reads only `decision`/`reason` for these types, so old events
  replay identically.

The digest is the profile's content address over its *effective* spec —
the grants column is read from the mode's matrix row, so the digest cannot
drift from enforcement (`profile_digest()`, `src/paa/ledger/profiles.py:182`;
the frozen table `src/paa/ledger/profiles.py:125`; precomputed at import,
`src/paa/ledger/profiles.py:199`). The vocabulary is the four NPS strings
(the `PolicyProfile` enum, `src/paa/core/types.py:1063`, re-exported by the
profiles module); nothing normalizes a label (NPS:252).
The golden file is `tests/ledger/test_policy_events.py:53` — a version bump
updates those rows in the same commit (ADR-0046's rule).

### Coder tool-call payloads (T-101, v2)

The four `TOOL_CALL_*` payload schemas are at **v = 2** since the T-101
effect producer landed (`TOOL_CALL_PAYLOAD_VERSION`,
`src/paa/coder/journal.py:107`). The bump is ADR-0046 rule 4 in its
intended form: the optional `effect` field (and the shell pre-manifest
pair) could not enter inside v=1, so the field additions and the version
bump landed in the same commit, and the golden rows in
`tests/ledger/test_coder_events.py:67` are the tripwire. Readers branch on
`v` and accept 1 and 2 forever; the replay fold keys phase off event type,
not payload shape (`ledger/replay.py:154`), so a mixed v1/v2 lineage
replays, stores and `verify_chain`s unchanged. `canonical_json` and the
ADR-0008 discriminator scheme are untouched.

Key sets, per type (the optional fields are **absent, never null**, when
the call carries nothing — an effect-free v2 row is byte-shaped like its
v1 row modulo the version):

- `TOOL_CALL_PROPOSED` (writer `before`, `src/paa/coder/journal.py:499`):
  the ten v1 keys (`v`, `session_id`, `call_id`, `tool`, `args_sha256`,
  `args_preview_redacted`, `isolation_level`, `pre_sha256`, `post_sha256`,
  `patch_sha256`) plus, optionally, the `effect` the call will carry —
  durable **before** any mutation, the ledger-before-side-effect point —
  and, for a shell call, the pre-call manifest pair
  `workspace_manifest_ref` + `workspace_manifest_hash` (both or neither).
- `TOOL_CALL_COMPLETED` (writer `after`, `src/paa/coder/journal.py:580`):
  identity + `result_sha256` + `args_sha256` + `isolation_level`, plus the
  **same** `effect` the PROPOSED row carried. The manifest pair does not
  repeat on the outcome row (PROPOSED is the crash-window record).
- `TOOL_CALL_FAILED`: the COMPLETED shape with `result_sha256: null` and
  `reason`; recovery's sweep writes this type too.
- `TOOL_CALL_DENIED` (writer `denied`, `src/paa/coder/journal.py:548`):
  `v`, `session_id`, `call_id`, `tool`, `reason` — never an `effect` and
  never manifest fields, whatever the ctx carries: a denied call never
  executed.

The `effect` field is the effect payload v2 (kind/action/owner vocabulary
and the construction invariant table: [`effects.md`](effects.md)). The
registry reads effects off `TOOL_CALL_COMPLETED` / `TOOL_CALL_FAILED` rows
only (`src/paa/effects/registry.py:83`) and orders them by the row's
`state_version`, never by `owner.seq` — on the facade lineage the two
journals' seq counters are independent. The boot sweep's window-2 carry is
the payload-contract consequence: `close_interrupted_calls`
(`src/paa/ledger/recovery.py:822`) writes the v2 FAILED shape and copies
the PROPOSED's `effect` through the total reader (`_carried_effect`,
`src/paa/ledger/recovery.py:711`) — a malformed or fact-id-smuggling
effect reads as absent and is never copied verbatim.

The producer's capture seam and the loop ordering live in
[`coder.md`](coder.md); this section pins what the rows look like.

### `store.py` — append-only store
`LedgerStore.append()` (`ledger/store.py:143`) inside one transaction:
1. Suppress duplicates by idempotency key → return existing event (`ledger/store.py:173`).
2. Read chain tip (highest `state_version` + its `event_hash`) → `state_version
   + 1`, `prev_hash` (`ledger/store.py:146`).
3. `event.sealed()` then `INSERT` (`ledger/store.py:176`).
4. On `sqlite3.IntegrityError` (concurrent writer in another process), re-read
   by key and return whatever landed (`ledger/store.py:203`).
5. `sequence_id = cursor.lastrowid`; `_update_head()` upserts
   `system_state_correlation_head` (`ledger/store.py:192`).

`read_correlation()` orders by `state_version` (dense), not `sequence_id`
(which can gap on rollback) (`ledger/store.py:326`).

`open_correlations()` (`ledger/store.py:379`) reads `WHERE is_terminal = 0` from the
head projection — the recovery sweep's entry point; replaces the RFC's partial
index (ADR-0010).

`verify_chain()` (`ledger/store.py:397`): per event, checks digest recomputes,
`prev_hash` matches predecessor, versions dense/monotonic.

Snapshots: `save_snapshot`/`load_snapshot` (`ledger/store.py:450`) checkpoint a
`TaskProjection` as a replay optimisation; safe to delete.

### `replay.py` — deterministic projection
`TaskProjection` (`ledger/replay.py:89`) is the derived read model. `TaskPhase`
(`ledger/replay.py:35`) is the coarse lifecycle position (`CREATED`…`ABANDONED`).

`apply_event()` (`ledger/replay.py:175`) is pure and total: never raises on unknown
events (records them in `unknown_events`). `_PHASE_MAP` (`ledger/replay.py:154`) maps
each `EventType` to a phase; event-specific state (plan steps, policy decision,
attempts, completed steps, tokens) applied in the `match` block.

`EXECUTION_COMPLETED` fires per step and updates `completed_steps`; the phase
stays `EXECUTING` until all steps are done (`ledger/replay.py:267`). This is ADR-0010
— treating `EXECUTION_COMPLETED` as terminal would skip remaining steps.

`project()` (`ledger/replay.py:634`) loads a snapshot (if compatible) then replays
from that version.

### `recovery.py` — crash recovery
`RecoveryEngine.boot_sweep()` (`recovery.py:1167`):
1. `verify_all_chains()` — reports chain problems, never auto-repairs
   (`recovery.py:1173-1183`).
2. `open_correlations()` from head projection (never the queue — `recovery.py:
   11`).
3. Per lineage: `project()`; terminal → `ALREADY_TERMINAL`;
   `AWAITING_HUMAN` → `PARKED_HUMAN` (crash is never consent);
   `attempts >= max` → `TASK_ABANDONED`; else reconcile workspace, re-queue.
4. `_reconcile_workspace()` compares disk vs `hot_serving_recovery_marks`
   checkpoint manifest; drift → `STATE_ROLLBACK_TRIGGERED` + restore.
5. `_requeue()` enqueues to `StreamName.ORCHESTRATOR_CORE`; failure logged,
   non-fatal (`recovery.py:1699-1704`).
6. `_record_sweep()` appends `RECOVERY_REPLAY_COMPLETED`, suppressed if the
   latest event is already one (idempotent sweeps; `src/paa/ledger/recovery.py:1478`).

`RecoveryOutcome`: `RESUMED`, `ROLLED_BACK`, `PARKED_HUMAN`, `ABANDONED`,
`UNRECOVERABLE`, `ALREADY_TERMINAL` (`src/paa/ledger/recovery.py:162-178`).

## Inputs and outputs

| Operation | Input | Output | Side effects |
|---|---|---|---|
| `LedgerStore.append(event)` | `LedgerEvent` | sealed `LedgerEvent` | writes `system_state_ledger` + `system_state_correlation_head` |
| `read_correlation(cid, from_version)` | correlation id | list of `LedgerEvent` | read only |
| `project(store, cid)` | store + correlation id | `TaskProjection` | read only (snapshot load optional) |
| `RecoveryEngine.boot_sweep()` | — | `RecoveryReport` | writes recovery events; restores workspace; re-queues |
| `apply_event(state, event)` | projection + event | new projection | pure |

## Dependencies and connections

| Component | Relationship | Why it connects | Source |
|---|---|---|---|
| `ChiefOrchestrator` | calls `LedgerStore.append` | Emits every state transition | `src/paa/agents/orchestrator.py:420` |
| `Runtime.build` | constructs `LedgerStore`, `RecoveryEngine` | Composition root | `runtime.py:1464` |
| `RecoveryEngine` | uses `LedgerStore`, `Database` | Replay and reconcile | `recovery.py:1142` |
| `replay.project` | reads `LedgerStore.read_correlation` | Build TaskProjection | `ledger/replay.py:698` |
| `replay.project` | reads `LedgerStore.read_correlation` | Build TaskProjection | `ledger/replay.py:698` |
| `API /ledger/{id}` | calls `read_correlation` | Explainability endpoint | `api/app.py:304` |
| `CLI paa ledger` | calls `read_correlation` + `verify_chain` | Terminal explainability | `cli/main.py:454` |
| `Database` | used by `LedgerStore` | SQLite persistence | `storage/relational/database.py:111` |

## Runtime behavior

- Initialized by `Runtime.build()`; `boot_recovery()` runs at startup
  (`runtime.py:1444`).
- All writes are async, inside `Database.transaction()` (`BEGIN IMMEDIATE`).
- Termination: append returns the sealed event; no long-running loop.

## Failure behavior

- Duplicate idempotency key → returns existing event (not an error)
  (`ledger/store.py:173`).
- Concurrent writer race → re-read by key, return what landed
  (`ledger/store.py:203`).
- Chain verification failure → reported, not repaired (`recovery.py:1363-1373`).
- One bad lineage in recovery → logged as `UNRECOVERABLE`, sweep continues
  (`recovery.py:1426-1437`).

## Modification impact

- Adding an `EventType`: touch `core/types.py` (`EventType`, `TERMINAL_EVENTS`
  if terminal), `ledger/replay.py` (`_PHASE_MAP` / `_NON_PHASE_EVENTS`), and
  `agents/orchestrator.py` emitter (`AGENTS.md:41`).
- Changing `canonical_json` serialization breaks the hash chain — data
  migration (`src/paa/ledger/events.py:41`).
- Tests: `tests/ledger/` (71 tests per README).

## Known gaps

- `EXECUTION_COMPLETED` is per-step, not terminal — a common misreading
  (`ADR-0010`, `types.py:242`).
- `open_correlations` reads the head projection, which can lag if a crash
  lands between ledger insert and head upsert; recovery repairs it
  (`recovery.py:1284-1288`).

## Related documents

- [`architecture/overview.md`](../architecture/overview.md) — ledger-is-truth invariant.
- [`architecture/component-interactions.md`](../architecture/component-interactions.md) — ledger connections.
- [`data/data-models-and-relationships.md`](../data/data-models-and-relationships.md) — `system_state_ledger` schema.
- [`runtime/background-jobs-and-events.md`](../runtime/background-jobs-and-events.md) — recovery sweep.
- [`flows/workflow-03-crash-recovery.md`](../flows/workflow-03-crash-recovery.md) — recovery trace.
- [`docs/adr/0008-idempotency-key-with-attempt.md`](../adr/0008-idempotency-key-with-attempt.md)
- [`docs/adr/0010-head-projection-not-partial-index.md`](../adr/0010-head-projection-not-partial-index.md)
- [`docs/adr/0056-policy-profiles-over-mode-taxonomy.md`](../adr/0056-policy-profiles-over-mode-taxonomy.md) — the POLICY payload vocabulary.
