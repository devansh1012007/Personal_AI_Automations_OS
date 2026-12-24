# Brief W0-INV-05 — Pipeline RPC residuals (plan items C2 + C3)

## Why
PR #70 Wave 3 (commit ef3e4d1c) delivered call_agent / gate request / policy.check over real `paa-pipeline/1` framing with RunScopedToken digest binding, fail-closed token gate, idempotency, redaction projection. Named residual debt: (a) operator gate-row emission — human gate requests currently park without an operator-facing row; (b) bearer delivery channel; (c) cross-restart idempotency dedup; (d) O(n) verify-by-digest (bearer-indexed hash deferred).

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. The interop sub-spec §5.3 (pipeline RPC authority surface) — `docs/plans/2026-12-19-interop-platform-completion-spec.md` or archived location
4. `git show --stat ef3e4d1c` — the Wave-3 footprint

## Task — verify each residual against code, then design
1. **Gate-row emission (C2):** find where human-gate requests park today (rg `gate` in the RPC host / pipelines code under src/paa/pipelines/), what "operator-facing row" means in this repo (the coordination board? an ambient notification? a CLI door? check how other human gates are surfaced — rg `human gate` src/ tests/ and the evidence/review workflow). Root-cause why no row is emitted; design the emission (which surface, which event type, replay safety). Respect the spec: "human gates are requests, not approvals; only an authorized human decision can clear them."
2. **Bearer delivery channel (C3a):** how do packages receive capability tokens today (inline in the call? environment?); what would a bearer channel change and why is it needed (security property). Design options.
3. **Cross-restart idempotency dedup (C3b):** how does the idempotent call-ID journal work; what happens after a restart mid-flight (replay path); where the dedup must live (journal replay at host startup?). Verify with code + tests.
4. **O(n) verify-by-digest → bearer-indexed hash (C3c):** locate the O(n) token verification loop; propose the indexed structure with complexity, and the migration/compat story (journal replay of old entries).
5. Blast radius per fix: files, callers, tests. Grep evidence with counts.
6. Test plans: fail-first tests for each; negative tests for expired/wrong-run/over-scoped/replayed/malformed tokens already exist? (rg in tests/pipelines/) — name them.

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-05-pipeline-rpc.md`. Read-only elsewhere. No commits. Scoped pytest allowed on tests/pipelines (record outcomes).

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; COMMS ≤6 lines; final message ≤8 lines.
