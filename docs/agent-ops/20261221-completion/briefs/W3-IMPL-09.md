# Brief W3-IMPL-09 — Usage feeder completion + grant-posture bound (Task T-309: T-307's NEEDs + T-304's NEED)

## Why
Two sibling NEEDs from wave 3a, on files they could not own: (a) W3-IMPL-07 (T-307) posted NEED @17:46Z: the runtime feeder — `RouterModelAdapter` drops the usage the router surfaces (so `CostEstimator` ceiling stays dead in production, `record_usage` has zero callers) — and a `SUBAGENT_CHILD_USAGE_LATE` EventType member in core/types.py (design ready in its report); (b) W3-IMPL-04 (T-304) posted NEED: the grant-posture bound on resume lives in `ChiefOrchestrator._context_for` (orchestrator.py:729) — currently pinned only by a strict xfail with a promotion path in tests/ledger + tests/agents.

## Required reading
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. The three reports: `reports/w3-impl/W3-IMPL-07-T-307.md` (its needs_followup + the NEED designs), `reports/w3-impl/W3-IMPL-04-T-304.md` (its Decision section + the xfail's promotion path), and `reports/w0-investigation/W0-INV-06-usage-truth.md` §the runtime feeder design
3. COMMS NEED lines @17:46Z and T-304's NEED

## Task
1. **Usage feeder:** wire the runtime model adapter so surfaced usage actually reaches the recording path (per INV-06's design + T-307's report): RouterModelAdapter must not drop usage; the CostEstimator/record_usage path becomes production-reachable; the late-usage event member `SUBAGENT_CHILD_USAGE_LATE` lands in core/types.py exactly per T-307's design (closed vocabulary, additive). Keep D-009 honesty: unknown stays unknown; no double counting (T-307's tests pin the settle; your feeder feeds the same attestation stream).
2. **Grant-posture bound:** implement the `_context_for` bound per T-304's promotion path (read its Decision section carefully — the semantics it pinned: resume under the original mandate's authority trail, but the resumed context's enforcement posture must honor the CURRENT policy for new effects). Then promote the strict xfail to a real passing test (fail-first satisfied: it fails today, passes after).
3. Scoped tests: run the suites your files feed: tests/runtime, tests/models usage tests, tests/agents policy/mandate tests, tests/integration (Runtime.build wiring unaffected). Keep T-307's and T-304's new tests green (they are in tests/agents + tests/ledger — read-only for you unless the promotion edits them: the xfail promotion IS yours).

## Ownership
WRITE-SET: `src/paa/runtime.py` (the adapter feeder), `src/paa/core/types.py` (the additive event member), `src/paa/agents/orchestrator.py` (_context_for bound only), the xfail test files T-304 named (promotion), `tests/runtime/**` (feeder tests), + your report `docs/agent-ops/20261221-completion/reports/w3-impl/W3-IMPL-09-T-309.md`. FORBIDDEN: backup/**, storage/queue*, memory/**, config.py, models/, agents/adapters, ledger/recovery.py, thread/**, cli/**.

## Verify
Scoped: `.venv/bin/python -m pytest tests/runtime tests/models tests/agents tests/ledger/test_mandate.py -q` green; ruff; mypy. Commit code then report (trailers Task: T-309, Agent: W3-IMPL-09, Wave: 3). Final message ≤8 lines.
