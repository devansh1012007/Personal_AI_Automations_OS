# Agent 26 Audit Summary — Adversarial Security & Cross-Subsystem Failure Scenarios

**Full report:** `agents/agent-26-adversarial.md` (50,245 bytes) · **Skill:** `skills/agent-26-adversarial/SKILL.md`

## Scope
Independently attack cross-subsystem scenarios A-J from the audit spec plus your own: find failures that only appear when modules interact. Do NOT read other agents' reports — investigate from source only.

## Assigned primary scope
- Cross-cutting by design: trace scenarios through src/paa/ledger/, sandbox/, storage/, memory/, models/, coder/, pipelines/, attest/, validation/ and tests/adversarial/

## Files reviewed (report lists ~42 referenced entries; exact list in full report)

## Findings summary
**Total: 19** — Medium: 8, High: 7, Low: 4

## Key findings
- **F-26-01** — Crashed step is re-executed against the provider and the repeat is invisible in the ledger (A)
- **F-26-02** — Workspace drift detection/rollback is dead code: `checkpoint` has no caller and the production RecoveryEngine has no snapshotter (A)
- **F-26-03** — Graph edge write path is never driven: memory materialization produces no relationships, ever (B)
- **F-26-04** — Policy change while queued is delivered to nothing: rules cached forever, mode frozen, mandate hash never re-validated (C)
- **F-26-05** — Vector degradation is recorded nowhere: boot fallback and runtime search failure are log-only (D)
- **F-26-06** — Escalation policy gaps: permissive default mode, un-pinned escalation settings, ephemeral usage accounting (E)
- **F-26-07** — Task-lineage cancellation is unrecorded: no CancelledError arm, queue message stranded (F)
- **F-26-08** — Visibility-timeout machinery is unreachable: `reclaim_expired` has no production caller; long tasks strand claims (F/H)
- **F-26-09** — Unbounded ledger growth with O(all-events) boot verification on every CLI invocation (G)
- **F-26-10** — The 8 KB ledger payload limit is not enforced on task lineages; context packets land inline (G)
- **F-26-11** — Concurrent boots double-recover and double-drive tasks: no sweep lock, no task lease, requeue not idempotent (H)
- **F-26-13** — Activate-later path and registry reads never re-verify skill bytes or provenance (I)

## Tests inspected
- **tests/adversarial/test_adversarial_probes.py (499)** — the only adversarial suite; scope is *coder tool boundaries only* (scoped allow-rule smuggling, symlink/`..` jail escapes, case-shifted `.ENV`, env canary leak, forged git flags). Excellent within its scope; none of scenarios A–J is represented there.
- **tests/ledger/test_recovery.py (622)** — sweep idempotency, human-gate parking, retry-ceiling abandon, drift/rollback with a *fake snapshotter injected by the test* (lines 367–456), one-bad-lineage isolation. Confirms the drift machinery works when wired — and thereby that the production wiring gap (F-26-02) is untested. No concurrency tests (F-26-11, F-26-16).
- **tests/storage/test_queue.py** — claim atomicity, nack ceilings, `reclaim_expired` called directly (274–304, 629) — mac...

## Conclusions
The *records* layer is the strongest part of this codebase: the hash chain, per-lineage advisory locking, idempotency-key discipline, the escalation audit event, the five-gate installer, and the attest bundle's integrity doors are all genuinely built and honestly documented, with several failure modes already fixed in-code and pinned by tests (gate discriminators, escalation nonce, unanchored allow rules). The failures found here concentrate in the *wiring* layer: the recovery engine's workspace half, the queue's reclaim half, the graph half of memory, and the payload/blob limit are all implemented-but-never-driven, and every one of them is masked by unit tests that inject the missing dependency directly. The second concentration is *ownership*: nothing in the runtime distinguishes "crashed" from "running elsewhere" (F-26-11, F-26-16), which turns two ordinary operations — a second boot and a CLI one-shot — into duplicate work and false crash records. The attestation format's one offline-catchable falsehood (row↔evidence disagreement) is exactly the check it does not do (F-26-15). Severity discipline: no Blockers; the Highs (F-26-01/02/04/09/11/15/16) are all confirmed in code paths read end to end.
