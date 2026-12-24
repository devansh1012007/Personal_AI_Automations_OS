# Brief W0-INV-07 — ACP transcript digest + T3 command evidence (plan item C5)

## Why
PR #70 Wave 2 (commit eff14b40) delivered internal/ACP/command external dispatch adapters with one terminal row per invocation and tier honesty. Named residuals: (a) ACP transcript digest is deferred to a bounded preview — no full-digest artifact; (b) T3-contained command evidence not recorded (only T1) for the command adapter.

## Read first
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md`
2. `docs/agent-ops/20261221-completion/00-mission.md`
3. The interop sub-spec §5.2 (external subagent invocation) — `docs/plans/2026-12-19-interop-platform-completion-spec.md` or archived
4. `git show --stat eff14b40` — the Wave-2 footprint

## Task
1. Find the dispatch adapters (rg for the ACP adapter and command adapter under src/paa/agents/ or wherever the dispatcher lives; also `ThreadAdapter`/command/thread adapters). Read the invocation lifecycle: stable invocation IDs, terminal row, evidence-tier declaration.
2. ACP transcript digest: what the bounded preview currently holds (code + tests), what a full transcript digest would require (size bounds, streaming digest computation, where stored — ledger event? bundle? cold lake?), replay/journal safety, and privacy boundaries (no secrets/raw prompts beyond the evidence contract — see the master spec §4.2 note). Design options + recommendation.
3. T3-contained command evidence: understand the evidence tiers (T1/T2/T3 declarations — rg `evidence_tier|tier` in the harness/thread/ACP code); what T3-contained means (command adapter runs through sandbox containment?); what evidence a T3 claim would require (sandbox mediation proof, command journal, process-tree evidence). Why is only T1 recorded today — is T3 not reachable in the current command adapter path, or reachable but unrecorded? Root-cause.
4. Blast radius, write-sets, fail-first test plan for both fixes. Grep evidence with counts.

## Ownership
WRITE-SET: only your report file `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-07-acp-evidence.md`. Read-only elsewhere. No commits. Scoped pytest allowed on tests/acp, tests/thread, tests/agents (record outcomes).

## Deliverable
Report per `templates/REPORT.md` with ORCH-DIGEST; COMMS ≤6 lines; final message ≤8 lines.
