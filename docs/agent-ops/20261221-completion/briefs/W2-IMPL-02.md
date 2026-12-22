# Brief W2-IMPL-02 — Pipeline RPC residuals (Task T-202: plan item C3 + host-side C2 wiring)

## Why
PR #70 Wave 3 (real in-repo commit `73c0036a`) delivered the reshaped pipeline RPC (call_agent/gate/policy.check) with named residual debt: no bearer delivery channel for the run-scoped bearer; cross-restart idempotency dedup missing (per-instance `_reshaped_outcomes` dies with the process, so a new-seq retry after restart double-executes); O(n) verify-by-digest at run_tokens.py:244; and no orchestrator-backed GateSink (human-gate requests park without an operator-facing row).

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-05-pipeline-rpc.md` — IN FULL; its §C2/C3a/C3b/C3c designs are the approved designs you implement.
3. `src/paa/pipelines/rpc_host.py` module docstring :134-140 (the self-documented deferrals), the GateSink seam (`_open_package_gate` :2218-2245, `_RunScopedGateSink` :717-734), `_launch` env build :1256-1274
4. The redaction/idempotency tests: tests/pipelines/test_rpc_reshaped.py (esp. `test_an_idempotent_gate_duplicate_does_not_reopen` :639-661), test_journal.py, test_replay.py

## Implementation contract
1. **C3a bearer delivery channel** (INV-05 §C3a): the run-scoped bearer is a different credential from the per-capability `PAA_PIPELINE_TOKENS` JSON. Deliver it through a RESERVED ENV VAR set by `rpc_host._launch` alongside the existing one, read by the child SDK at `pipeline.initialize` (client.py:766-779 area), feeding the existing in-memory `set_token(bearer)` door (client.py:294-317) — no persistence, no logging of the bearer value anywhere (redaction contract). `src/paa/marketplace/specialist_runtime.py` is OUT of your write-set and OUT of scope (named follow-up; only read it for the contract).
2. **C3b cross-restart idempotency dedup** (INV-05 §C3b): rebuild the idempotency registry in the JOURNAL FOLD so a restart + new-seq retry of the same call_id is recognized and served/idle-refused rather than double-executed; call_id is recoverable from redacted rows for all three methods (verified by INV-05).
3. **C3c O(1) bearer-indexed verify** (INV-05 §C3c): index tokens by `sha256(bearer)` in run_tokens.py so verification is O(1) instead of the O(n) rescan at :244; no persisted-state migration (per-process memory only).
4. **C2 host-side wiring** (INV-05 §C2 design — read it fully): sibling agent W2-IMPL-03 is implementing `OrchestratorGateSink` in `src/paa/agents/orchestrator.py` (class implementing the pipelines GateSink protocol over `ChiefOrchestrator.open_gate`, constructed with (orchestrator, agent_ctx), fixed worker role v1, `kind: package` origin in payload, discriminator-minted id, replay-safe). Your part: (a) first RESOLVE ledger D-007 — read `src/paa/pipelines/sandboxed.py`'s RpcPipelineHost reference precisely: constructor call or comment? If a real production construction site exists (serve door/sandboxed facade), wire the orchestrator-backed sink there; if the host genuinely has zero production construction sites, land the host-side acceptance (the host takes a `gate_sink` seam ALREADY — verify) + a test wiring the sink end-to-end proving the operator row emits, and document honestly that production emission activates when the run door lands. Do NOT create a new production surface/door yourself (scope discipline).
5. CONTRACT line in COMMS when your env var name / journal-fold key / index name lands, so W2-IMPL-03's tests can align.

## Tests (fail-first, per INV-05's enumerated wall)
- Bearer: child-side initialize reads the reserved var and attaches the bearer to the three reshaped calls; hostile: bearer value never appears in journal rows/logs (grep-based negative test); missing var → the child fails closed at initialize (deterministic refusal, not silent).
- Restart dedup: simulate restart (new host instance, replayed journal) → same call_id new-seq retry does NOT double-execute external effects; journal-fold rebuilds the registry; existing reshaped/outcomes tests stay green.
- O(1) index: existing token tests green (115 passed at recon) + a test pinning verification outcome equality across indexed/linear paths (expired, wrong-run, over-scoped, replayed, malformed negative cases already exist — keep them).
- Gate wiring: the operator row (AWAITING_HUMAN_ATTESTATION in the serving run's lineage) appears when the sink is wired; `test_an_idempotent_gate_duplicate_does_not_reopen` semantics preserved.

## Ownership
WRITE-SET: `src/paa/pipelines/**` (rpc_host.py, run_tokens.py, journal/fold files, client-related module `paa_pipeline` — locate exact file paths from INV-05), `tests/pipelines/**`, + your report file. FORBIDDEN: orchestrator.py, core/types.py, runtime.py, marketplace/**, agents adapters, thread/**. `src/paa/marketplace/specialist_runtime.py` = read-only.

## Verification
Scoped: `.venv/bin/python -m pytest tests/pipelines -q` (was 115+44 green at recon + your new tests), ruff, mypy. Record outcomes.

## Deliverables
Report `docs/agent-ops/20261221-completion/reports/w2-impl/W2-IMPL-02-T-202.md` (ORCH-DIGEST first; include D-007's resolution with evidence). Commits: code then report, trailers Task: T-202, Agent: W2-IMPL-02, Wave: 2. Final message ≤8 lines.
