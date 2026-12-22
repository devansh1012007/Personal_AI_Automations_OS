# Brief W3-IMPL-07 — Usage/cost truth remainder + adapter adoption (Task T-307: D4 + wave-2 deferral)

## Why
D4 §6.4 remainder per INV-06 + the wave-2 deferred item (TREV R-W2-003 concrete change list): (a) ACP and command adapters must adopt the typed `InvocationResult.usage` (provenance-labelled); (b) normalized token/cost fields with source provenance (reported/estimated/unavailable) at the sample level; (c) per-run/per-child/aggregate accounting without double counting; (d) malformed/missing/repeated/late usage-record tests; (e) the legacy `complete()` int-shape zero-fidelity fix in models/base.py.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-06-usage-truth.md` — IN FULL; its fix designs are the approved designs
3. `docs/agent-ops/20261221-completion/reports/w2-review/W2-TREV-02.md` — the "(b) InvocationUsage adapter adoption" concrete change list (internal done in wave 2; ACP + command now yours)
4. Current state after wave 2: `src/paa/agents/invocation.py` (typed `InvocationResult.usage` exists; internal adapter fills it), the settle site in orchestrator.py (READ ONLY — works), `src/paa/models/base.py` (CompletionResponse 0-defaults, legacy int shape), `src/paa/agents/budget.py`

## Task
1. **Adapter adoption:** ACP + command adapters fill `InvocationResult.usage` with honest provenance ("unavailable" where they cannot attest; attested values where they can — e.g. command adapter's captured usage if the binding reports any; ACP's streamed usage if the wire carries it) per TREV's change list. No fake numbers.
2. **Legacy int-shape fidelity (models/base.py):** per INV-06's design — the legacy `complete()` path currently reads missing usage as zero; make it honest (missing → unknown/unavailable semantics, not zero) without breaking the ModelLike contract; keep `complete_structured` path as-is (already honest).
3. **Provenance-labelled sample fields:** per INV-06 — normalized token/cost fields with reported/estimated/unavailable labels where usage is recorded (usage surfacing layer). CostEstimator ceiling dead in production (record_usage zero callers): either wire it where INV-06 says or remove it honestly with a note — follow INV-06's recommendation.
4. **Accounting:** per-run/per-child/aggregate roll-up without double counting, derived from the authoritative events (which INV-06 identifies). Fail-first tests including malformed/missing/repeated/late usage records.
5. Keep wave-2's settle semantics untouched (typed authority; unknown-usage charges the reservation).

## Ownership
WRITE-SET: `src/paa/agents/acp_adapter.py`, `src/paa/agents/command_adapter.py`, `src/paa/agents/invocation.py`, `src/paa/models/base.py`, `src/paa/models/router.py` (if the int-shape fix needs it), `src/paa/agents/budget.py`, `src/paa/agents/orchestrator.py` ONLY IF the accounting roll-up must record at the terminal row (post COMMS CONTRACT first — nobody else owns it this wave), `tests/models/**`, `tests/agents/**` (your new usage tests), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-07-T-307.md`. FORBIDDEN: ledger/recovery.py, runtime.py, thread/**, ambient/daemon, storage/queue*, backup, pipelines.

## Verify
Scoped: `.venv/bin/python -m pytest tests/models tests/agents -q` green + new; ruff; mypy. Commit code then report (trailers Task: T-307, Agent: W3-IMPL-07, Wave: 3). Final message ≤8 lines.
