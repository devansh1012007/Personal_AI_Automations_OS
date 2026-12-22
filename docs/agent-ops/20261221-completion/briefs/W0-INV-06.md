# Brief W0-INV-06 — Usage/cost truth residuals (plan items C4 + D4, plus C7 assessment)

## Why
Audit: (a) streamed-usage reconciliation for external children — unknown usage currently charges the reservation; (b) the legacy `complete()` int shape reads missing usage as zero while the structured path is honest; (c) D4 §6.4 remainder: normalized token/cost fields with source provenance (provider-reported vs estimated vs unavailable), separate PAA-enforced vs provider-side spend enforcement, per-run/per-child and aggregate accounting without double counting, reporting missing usage rather than zero, tests for malformed/missing/repeated/late usage records; (d) C7: `validate_blocks_for_adapter` exported but reachable only from tests — assess.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. The master spec §6.4 (uploaded at `/home/z/my-project/upload/2026-12-19-paa-master-completion-spec.md` §6.4) and audit §3 (§6 row)
4. Wave-1 commit `git show --stat 44ffe564` (BudgetLedger reserve/enforce) and Wave-5 `git show --stat 12088ee9` (UsageFidelity)

## Task
1. Map the usage pipeline end-to-end: providers' usage reporting (src/paa/models/ — rg `usage`), `UsageFidelity` (Wave 5), the legacy `complete()` int-shape path vs `complete_structured`, BudgetLedger/spend enforcement (Wave 1), dispatcher reservation for external children (orchestrator/agents dispatch — rg `reservation|budget` in agents/), and any per-run/per-child/aggregate accounting that exists today.
2. Verify each residual precisely with code evidence: where unknown usage charges the reservation; where the int path reads missing usage as zero; what provenance labeling exists (UsageFidelity) vs what D4 asks (reported/estimated/unavailable labels on token AND cost fields).
3. Design the fixes: (a) reconciliation semantics for external children (what happens when streamed usage arrives late/never; how the reservation settles; idempotency); (b) legacy-shape fix without breaking the path (or its deprecation plan — check AGENTS.md model-layer rules first: agents depend on ModelLike.complete_structured); (c) accounting model without double counting (which events are authoritative; how per-child rolls up to per-run; what the ledger records); (d) malformed/late usage-record tests.
4. C7 assessment: is `validate_blocks_for_adapter` production-reachable only from tests a defect or honest v1? The audit says adapters declare honest text-only v1 and growth is gated on a real multimodal use case — evaluate and recommend (likely DEFER disposition; say so with reasoning).
5. Blast radius + write-sets + fail-first test plan. Grep evidence with counts.

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-06-usage-truth.md`. Read-only elsewhere. No commits. Scoped pytest allowed on tests/models, tests/agents (record outcomes).

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; COMMS ≤6 lines; final message ≤8 lines.
