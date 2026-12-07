# Agent 02 Audit Summary — Task Lifecycle, Threads, Delegation & Effect Ownership

**Full report:** `agents/agent-02-task-lifecycle.md` (33,045 bytes) · **Skill:** `skills/agent-02-task-lifecycle/SKILL.md`

## Scope
Audit the task/thread state machine, agent delegation, and the effect-ownership/rollback registry for logic errors, wrong state transitions, and lost invariants.

## Assigned primary scope
- src/paa/thread/
- src/paa/agents/ (policy.py is agent-05's primary; you still trace its call sites)
- src/paa/effects/
- src/paa/cli/thread.py
- tests/thread/
- tests/agents/
- tests/effects/

## Files reviewed (report lists ~36 referenced entries; exact list in full report)

## Findings summary
**Total: 13** — Low: 9, Medium: 3, High: 1

## Key findings
- **F-02-01** — Worker steps execute in the process CWD, not the task's declared workspace
- **F-02-02** — A retried step's passing critique is suppressed by the idempotency key — a COMMITTED projection carries a FAIL verdict
- **F-02-03** — A resumed run restarts the per-step attempt counter at 0, so post-crash retries collide with the original run's ledger keys
- **F-02-04** — DelegationGraph's node budget counts proposals, not live nodes — `release()` cannot refund it
- **F-02-05** — No verb can close or pause a thread — the thread lifecycle has no reachable terminal state
- **F-02-06** — Thread crash recovery is file-driven, so a ledger STARTED row whose file write was lost is never closed
- **F-02-07** — Two concurrent writers to one thread record lose updates (no lock, no CAS)
- **F-02-08** — Delegation-refusal audit events collapse distinct refusals onto one idempotency key
- **F-02-09** — The policy agent's operator-rule cache never invalidates
- **F-02-10** — A legacy (pre-discriminator) lineage's second human-gate release can collide with the first and park the task forever
- **F-02-11** — The handoff packet's integrity check exists only in tests — no production reader verifies `packet_sha256`
- **F-02-12** — `ChiefOrchestrator.run` records failures only for `PaaError` — any other exception escapes unrecorded

## Tests inspected
- `tests/thread/` (7 files, 1,672 LOC): `test_engine.py` (read in full — real-ledger, real-subprocess swap acceptance, interrupted close, worktree, refusals incl. hand-closed thread), `test_record.py`, `test_journal.py` (golden payloads, title non-disclosure, redelivery dedupe, boot-sweep exemption), `test_handoff.py` (round-trip + hash stability), `test_cli.py`, `test_harness.py`, `conftest.py`.
- `tests/agents/` (10 files, 5,325 LOC): `test_orchestrator.py` (read in substantial part — exact event sequences, gate identity/amendment pins, retry exhaustion, `TestRetry`, `TestResume`), `test_delegation.py` (read in full — cycle/depth/node/release/mediated-cycle at MAX vs STANDARD), `test_base.py`, `test_policy.py` (all class names reviewed; SAFE/LOCKDOWN/anti-goal/operator-rule/clearance cov...

## Conclusions
The task state machine, human-gate machinery and effects registry are in notably good shape: transitions are ledger-first, gates genuinely hold (the ADR-0034 amendment is implemented and pinned), the effects v1 walk is idempotent-in-outcome with loud refusals where silence would double-compensate, and the chaos drill is exemplary. The defects found cluster where the design's own guarantees are not yet wired through: the worker's workspace is never propagated (F-02-01, the one High), retry/resume idempotency keys conflate distinct executions (F-02-02/03), the thread control plane's recovery and concurrency claims outrun what the code enforces (F-02-06/07), and the delegation guard — correct but caller-less — carries a bounds mismatch that will surface when specialists go live (F-02-04). Nothing found is a Blocker or Critical; no effect-ownership invariant is violated; the "terminal tasks cannot acquire new work" invariant holds for tasks but is vacuous for threads (F-02-05).
