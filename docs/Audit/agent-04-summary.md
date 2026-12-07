# Agent 04 Audit Summary — Replay, Projections, Snapshots & Crash Recovery

**Full report:** `agents/agent-04-replay-recovery.md` (40,502 bytes) · **Skill:** `skills/agent-04-replay-recovery/SKILL.md`

## Scope
Audit replay determinism, projection rebuild, snapshot validity/versioning, the recovery sweep, and interrupted-task handling. Replay must reconstruct state without repeating external actions.

## Assigned primary scope
- src/paa/ledger/replay.py
- src/paa/ledger/recovery.py
- src/paa/pipelines/replay.py
- src/paa/memory/tier.py
- tests/core/
- tests/ledger/ (recovery tests)

## Files reviewed (report lists ~27 referenced entries; exact list in full report)

## Findings summary
**Total: 14** — Medium: 5, Low: 5, High: 2, Nit: 1, Improvement: 1

## Key findings
- **F-04-01** — Boot sweep re-scans a forever-growing set of permanently-open audit lineages; the 1,000-row head cut can silently skip real resumable tasks
- **F-04-02** — Workspace reconciliation and checkpointing are unreachable in the composed runtime: no `WorkspaceSnapshotter` is wired and `checkpoint()` has no callers
- **F-04-03** — Every boot verifies every chain and replays every open lineage from genesis; snapshots are never written, so boot cost grows linearly with total ledger history
- **F-04-04** — The head-projection read path is not total: one head row with an unknown or corrupted `latest_event_type` raises and aborts the entire boot sweep (and with it `Runtime.build`)
- **F-04-05** — The replay fold is not total over malformed payloads of known event types — several `int()`/`TaskPhase()` coercions raise, permanently marking the lineage `UNRECOVERABLE`
- **F-04-06** — Recovery has no fencing against live work: the sweep unconditionally re-queues every resumable lineage and can race a live task or a concurrent recovery
- **F-04-07** — Hash-chain integrity failures are reported but do not gate recovery: a lineage with a tampered history is still re-queued on the tampered projection
- **F-04-08** — Snapshot machinery is production-dead and, if ever wired, is version-loose and growth-prone
- **F-04-09** — The coder interrupted-call scan cannot read blobbed `TOOL_CALL_PROPOSED` rows (no `resolve_blobbed_payload`), unlike the pipeline fold — silently unreachable today, a trap if payload bounds ever widen
- **F-04-10** — ADR-0037's "recovery verification" use of `apply_tier_event` is unimplemented: no recovery path rebuilds or verifies tier state
- **F-04-11** — The tier sweeper's single lineage is read twice and replayed in full on every boot, and grows without bound by design
- **F-04-12** — `_record_rollback` restores to `min(completed_steps, default=0)` — recovery redoes *every* completed step, re-executing their external actions

## Tests inspected
- `tests/ledger/test_recovery.py` (622 LOC, full read): boot sweep empty/resume/park/abandon (70-133); sweep idempotency incl. ledger-count invariant (135-152); bad-lineage isolation (154-177); chain-problem reporting (179-189); sweep-event session semantics incl. empty-string session regression (192-319); workspace reconciliation with FakeSnapshotter (366-464); hard-crash DB close/reopen + uncommitted-txn trace (466-589); checkpoint marks (592-622). Real implementations (SQLite DB reopen), not mocks — the strongest crash tests in the suite.
- `tests/ledger/test_replay.py` (314 LOC, full read): purity (51-59), determinism (61-64), prefix/suffix associativity = snapshot soundness (66-76), unknown-type totality (78-89), phase derivation incl. the ADR-0010 partial-plan rule (92-155), rollback...

## Conclusions
The event-sourcing core is genuinely strong: the fold is pure, deterministic for well-formed payloads, total over today's 58-member event registry (every member mapped; unknown types recorded, never fatal); `EXECUTION_COMPLETED` is correctly non-terminal (ADR-0010) and multi-step plans cannot be closed early by replay; terminal classification is consistent with `TERMINAL_EVENTS`; the tier sweeper's event-before-move rule with the conditional row update is a textbook idempotent side-effect protocol; the pipeline replay decision table honors D-6 structurally (serve, diverge, unknown-outcome refusal, pure-method-only re-execution); interrupted-call/turn closes dedupe against the journals' own discriminator families; and the sweep's audit-event suppression keeps repeated boots ledger-neutral. The core invariant "replay reconstructs state, it must not repeat external actions" holds at the fold level and is enforced at the pipeline boundary.

The weaknesses are concentrated at the edges of the composition: the head-projection read path is the only place an unknown event type can still crash recovery outright (F-04-04); the fold's totality claim is falsified by malformed payloads the property test never generates (F-04-05); recovery's two most safety-critical behaviors — workspace reconcile and D-6-enforced non-repetition — are wired only into tests (F-04-02, F-04-14); and the bounded-recovery-index promise of ADR-0010 has been quietly regressed by six families of permanently-open a...
