# Agent 15 Audit Summary — Pipeline Runtime: Registry, Slots, Journals, RPC Host, Conformance

**Full report:** `agents/agent-15-pipelines.md` (37,742 bytes) · **Skill:** `skills/agent-15-pipelines/SKILL.md`

## Scope
Deep-audit the largest module (11.6K LOC): pipeline composition, manifest slots/overlays, journals, RPC host, sandboxed execution, conformance, packages/publish, and failure recovery without duplicating or losing work.

## Assigned primary scope
- src/paa/pipelines/
- tests/pipelines/
- tests/runtime/

## Files reviewed (report lists ~26 referenced entries; exact list in full report)

## Findings summary
**Total: 16** — Low: 6, High: 4, Medium: 4, Nit: 2

## Key findings
- **F-15-01** — Production composition runs stub workers; the ledger records COMPLETED for delegations that never executed
- **F-15-02** — The wire transport re-executes `ctx.use_skill` on resume — no journal row, no fingerprint, no D-6 protection (ADR-0050 rule 3 violated by the frozen protocol)
- **F-15-03** — CRITIQUE_CONCLUDED is emitted without `attempt`, so a retried step's PASS verdict is idempotency-suppressed — committed lineages permanently carry FAIL verdicts
- **F-15-04** — Resume restarts step attempts at 0, so a resumed drive's rows dedupe against the crashed run's rows and the recovery retry ceiling can never trip — unbounded requeue/re-execute loop for deterministic early failures
- **F-15-05** — `Runtime.run`'s builtin.manager door enforces no pipeline scope on delegation
- **F-15-06** — Installed-package staging is non-atomic; a crash mid-reinstall silently erases the working pipeline from the registry
- **F-15-07** — `ctx.commit` has no clearance enforcement anywhere, and a wire pipeline cannot even obtain clearance (policy.check/gate answer -32601)
- **F-15-08** — RunLimits are unenforced on every in-process path; ADR-0050's journal-growth bound holds only on the RPC transport
- **F-15-09** — `_scan_installed` picks the last *lexicographic* version, so a multi-version staging can silently downgrade
- **F-15-10** — Cross-source name collisions are silently shadowed, not named
- **F-15-11** — The PIPELINE_* event-type set is maintained as two hand-synced copies
- **F-15-12** — `ctx.sub_run` over the wire drops the child's artifacts

## Tests inspected
- `tests/pipelines/` — all 18 files inventoried (8,450 LOC; test names and asserted behaviors read for coverage mapping; none executed): `test_base.py` (334), `test_builtin.py` (250: extraction equivalence, facade grants, seeded `random`, slot swap, stale-attempts failure path), `test_coder_pipeline.py` (709), `test_compose.py` (801: halving arithmetic, cycle/depth/count guards, capability discipline, child isolation, replay SERVE/DIVERGE, journal shapes — against scripted *real* workers), `test_conformance.py` (243), `test_examples.py` (190), `test_journal.py` (537: golden shapes, dedupe, fold totality incl. property test over all orderings, blob plumbing, sweep interplay), `test_mcp_host.py` (401), `test_overlay.py` (333: every tighten/widen rule + declaration pinning), `test_packages.py...

## Conclusions
The module is unusually disciplined for its size: the ADR-0050 journal/replay machinery is faithful to its ADR (ledger-before-effect, divergence-never-resync, D-6, total folds, hash-only attestation), the overlay loader genuinely enforces tighten-only with named refusals and is pinned by an exhaustive test, and the conformance suite's n/a rows are honesty rather than green-washing. The defects concentrate in the seams the tests do not reach: (1) the *production* composition doors run a stub that records success for work never executed (F-15-01) — the one place the record lies; (2) the frozen wire protocol bakes a resume hole for `use_skill` and an unenforceable commit (F-15-02, F-15-07); (3) the idempotency-key discipline is violated by one emission (F-15-03) and defeated on resume by the per-drive attempt counter (F-15-04) — together these confirm both wave-1 cross-references from this module's side. F-15-03 and F-15-04 are small, surgical fixes (`attempt=attempt` in `_critique`; resume-derived attempt numbering); F-15-01 needs a product decision (wire real workers or stop recording success). The RPC host itself is well-built (framing kit reused, out-of-band tokens, serialized journalled calls, grace-then-tree-kill, dead-stream folding) but has zero production callers — every High finding except F-15-03/F-15-04 is dormant until wiring lands, which is exactly the window in which to fix them.
