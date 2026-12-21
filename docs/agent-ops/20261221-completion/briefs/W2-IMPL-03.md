# Brief W2-IMPL-03 — Orchestrator-owner triple change (Task T-203: plan items C2-sink + C5-emit + C4-settle)

## Why
You are the single writer of `src/paa/agents/orchestrator.py` this wave (hotspot; CODE_MAP row 7). Three named PR #70 acceptance-debt residuals live in this file: (C2) human-gate requests from the RPC host park with no operator-facing row — the fix is an orchestrator-backed GateSink; (C5) the SUBAGENT_CHILD_FINISHED terminal row never reads `result.transcript_digest` even when an adapter fills it (orchestrator.py:1896-1908); (C4) the settle site reconciles every child with `None` usage even when the internal adapter attested real tokens (orchestrator.py:958 area).

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-05-pipeline-rpc.md` — §C2 design in full (you implement its orchestrator side)
3. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-07-acp-evidence.md` — §Option A (the digest contract you emit) + fail-first list
4. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-06-usage-truth.md` — the C4 settle-fix design (read its fix design section carefully; it names the single settle site, the units mismatch (steps vs token attestation), and the exact semantics)
5. `AGENTS.md` — model layer + conventions; the ledger's redelivery dedup scheme (orchestrator.py:1060-1101)

## Implementation contract
1. **C2 — `OrchestratorGateSink`** (INV-05 §C2, binding): new class in orchestrator.py implementing the pipelines `GateSink` protocol (import the protocol from src/paa/pipelines — import direction per AGENTS.md import-conventions rules: check how orchestrator already references pipelines, if at all; if importing the protocol from pipelines creates a cycle or violates convention, define the sink to match the protocol structurally without importing it, and say so in the report). Constructor: `(orchestrator, agent_ctx)`. `open_gate(request, origin)` → calls `orchestrator.open_gate(ctx, role, payload)` with payload = full question text (bounded by GATE_QUESTION_MAX_BYTES=4096) + evidence refs + the origin facts the seam supplies (kind=package, run_id, seq, package, package_version); role = fixed worker role at v1 (NO vocabulary change — record `kind: package` origin in the payload so the operator path can distinguish); returns the DISCRIMINATOR-minted id (never self-mint). Replay safety per the design: redelivery re-mints the same discriminator (ordinal counts answered questions only) so the ledger suppresses duplicates. Sibling W2-IMPL-02 consumes this from the host side — post a COMMS CONTRACT line with the exact class name + signature when it lands.
2. **C5-emit — transcript digest in the terminal row**: `_emit_child_terminal` gains the additive payload key `transcript_digest` (include when `result.transcript_digest is not None`; omit otherwise — additive optional key, old rows replay unchanged; the replay fold treats SUBAGENT_CHILD_* as no-phase-change payload-only rows, verified INV-07). Add the key to the payload-contract doc block in `src/paa/core/types.py` (you own types.py this wave for THIS doc addition only). Timeout/OUTCOME_UNKNOWN rows also carry the digest when frames were observed (consistent with sibling W2-IMPL-04's adapter behavior — INV-07 recommends yes).
3. **C4-settle — attested usage to reconcile**: apply INV-06's fix design for the settle site (orchestrator.py:958): reconcile the child's reservation with the internal adapter's attested token usage instead of unconditional `None`, preserving the paa.agents.budget unknown-usage rule for genuinely-unknown cases (external children without attestation still reconcile None — do not fake usage that was not attested). Watch the units mismatch INV-06 documents (steps-ledger vs token attestation) — its design section is the authority; if the design is ambiguous on a detail, choose the honest-visible option and record it.

## Tests (fail-first)
- C2: sink emits an AWAITING_HUMAN_ATTESTATION row in the serving run's lineage (question text visible, kind:package recorded); gate id is discriminator-minted; redelivery re-mints the same discriminator → ledger suppresses duplicate; `clear_human_gate` answers it; replay of the lineage reproduces the row exactly.
- C5: a filled `transcript_digest` reaches the FINISHED row payload; absent → key omitted; replay unchanged for old rows (additive tolerance); timeout rows with observed frames carry it.
- C4: internal child with attested usage reconciles the attested amount (reservation settles to the attested value — not None); external child without attestation stays None (existing behavior preserved); idempotent reconcile (no double-settle); the units path INV-06 designs.
- Keep the existing child-lifecycle/budget/mediation tests green: scoped runs `tests/agents/test_child_lifecycle.py`, the budget tests INV-06 names, `tests/agents` — record outcomes.

## Ownership
WRITE-SET: `src/paa/agents/orchestrator.py`, `src/paa/core/types.py` (payload-contract doc block ONLY), `tests/agents/**` (your new/edited tests), + your report. FORBIDDEN: dispatch.py, adapters (acp/command/internal — W2-IMPL-04 owns), pipelines/** (W2-IMPL-02 owns), runtime.py, marketplace/**, thread/**, CODE_MAP.md (ORCH re-pins at wave close).

## Verification
Scoped: `.venv/bin/python -m pytest tests/agents -q` (313 at recon + new), ruff, mypy. Record outcomes. Do not run the full suite.

## Deliverables
Report `docs/agent-ops/20261221-completion/reports/w2-impl/W2-IMPL-03-T-203.md` (ORCH-DIGEST; long-run test answers). Commits: code then report; trailers Task: T-203, Agent: W2-IMPL-03, Wave: 2. Final message ≤8 lines.
