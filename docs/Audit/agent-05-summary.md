# Agent 05 Audit Summary — Mandates, Deterministic Policy, Approvals & Attested Bundles

**Full report:** `agents/agent-05-mandates-policy.md` (44,157 bytes) · **Skill:** `skills/agent-05-mandates-policy/SKILL.md`

## Scope
Audit whether authorization is real: mandate creation/propagation, requester identity, policy versioning, approval records, fail-closed behavior, and the attestation/verify evidence chain.

## Assigned primary scope
- src/paa/ledger/mandate.py
- src/paa/agents/policy.py
- src/paa/coder/permissions.py
- src/paa/attest/
- tests/attest/
- tests/adversarial/ (authorization tests)

## Files reviewed (report lists ~39 referenced entries; exact list in full report)

## Findings summary
**Total: 15** — Medium: 6, Low: 5, High: 2, Nit: 1, Roadmap gap: 1

## Key findings
- **F-05-01** — SUPERVISED human gate is decided by the planner-authored `mutates` flag
- **F-05-02** — PLAN-mode guarantee is broken on the `paa pipeline run coder.tool-loop` door
- **F-05-03** — LOCKDOWN's declaration-independent network scan misses common egress spellings, and is the only enforcement on hosts whose sandbox cannot sever the network
- **F-05-04** — Mandate scope is recorded but only one of its four fields is ever enforced
- **F-05-05** — Policy versioning is enforced at submit only; a queued or retried task runs after a policy change with no re-validation and no record of the applied policy
- **F-05-06** — A human gate release records no approver identity — the ledger cannot say who ruled
- **F-05-07** — "Observed" provenance in attested bundles rests entirely on unsigned, unvalidated observe bundles (Scenario J)
- **F-05-08** — The `paa pipeline run` coder door journals no `TOOL_CALL_*` events — denials and executions on that door are unaudited
- **F-05-09** — `recall_facts` is classified read-only (standing-allowed in ASK, auto-allowed in PLAN) but mutates memory retention state
- **F-05-10** — SAFE mode's external-write/egress prohibition is only as strong as the planner's declarations
- **F-05-11** — Operator policy rules are cached forever and a malformed deny rule is silently skipped
- **F-05-12** — `PermissionMode.requires_human_gate_for_mutations` is dead code documenting a stronger guarantee than either mode implements

## Tests inspected
- **tests/agents/test_policy.py (1078 LOC)** — the strongest suite in scope: every irreversible pattern driven through the gate's own verdict with the inventory read from source (anti-staleness), position-dependence regression for the delete rule (ADR-0035, :567-641), unknown-permission fail-closed (:101), LOCKDOWN egress refusals (:109-210), anti-goal cosine thresholds and embedder-failure blocking (:729-832), human gating (:833-857), structural no-model proof (:860-865), operator rules incl. malformed-skip (:929-976), human-clearance score carry (:977-1078). Gaps: no `mutates:false`-on-destructive-step probe (F-05-01), no undeclared-external-write-under-SAFE probe (F-05-10), no non-HTTP LOCKDOWN egress spellings (F-05-03).
- **tests/agents/test_orchestrator.py (1172 LOC, gate subsets)** ...

## Conclusions
1. **The deterministic core is real.** `PolicyRiskAgent` has no model dependency by construction; the permission matrix is explicit and diffable; the coder loop's precedence (deny > plan-mutating > allow > ask > mode default) is enforced and tested; unknown tools, unknown permissions and embedding failures fail closed; denials are journalled with reasons on the doors that journal. The ADR-0034 gate-identity amendment and the ADR-0035 delete-terminator fix are implemented as described, with tests.
2. **The authorization perimeter has two model-decided holes and one door-dependent hole.** The SUPERVISED gate trusts the planner's `mutates` boolean (F-05-01) and the pipeline door's PLAN mode lets the runtime-mutating tools through (F-05-02) — both are exactly the "treated as read-only/gated that actually aren't" class this audit was asked to find, and both have named missing tests.
3. **Authority is recorded more faithfully than it is enforced.** Mandates honestly label identity as asserted and content-address the policy — but scope fields are recorded, not enforced (F-05-04); the policy binding is checked at submit, not at run (F-05-05); human releases carry no identity (F-05-06). The ledger can answer "who claimed to ask for this and under which policy was it granted"; it cannot answer "who approved the gate" or "under which policy did the queued run execute".
4. **Attest bundles: integrity is genuine, provenance is producer-trusted.** The tamper matrix, signed blob index, algo...
