# PAA Full Repository Audit — Orchestrator Final Assessment

## How the audit was run

27 specialist agents (26 reviewers + 1 challenger) were deployed in 5 waves with 28 purpose-built skill files (`skills/*/SKILL.md`, generated per the audit spec's mandatory skill requirement). Every first-party file was assigned an owner; core integrity, security, and data-lifecycle paths received two to four independent reviewers. Waves: 1) architecture/lifecycle/ledger/replay/mandates; 2) sandbox/memory/context/relational/vector; 3) graph/queue-coldlake/models/skills-MCP/pipelines; 4) coder/CLI-API/chat-TUI/observability/performance/test-quality; 5) CI/docs/vision/validation/adversarial/challenger. All access to GitHub was via the `gh` CLI only (no MCP), as required; the repository was cloned read-only and never modified; no commits, pushes, or PRs; the test suite was never executed (2-CPU/4GB constraint, disclosed in coverage).

## Coverage completeness

- **255/255 first-party source files explicitly cited** across agent reports (script-verified against `inventory.json`).
- Tests: 12 suites audited file-by-file by agent-21 (60/60 visited); CI/integration/conventions by agent-22 (47 files).
- Docs: 100% of 559 markdown files triaged programmatically (link checker, ADR statuses, env keys, glossary) + ~60 deep reads (agent-23).
- Cross-cutting: scenarios A–J plus five invented scenarios (K–O) traced end-to-end by agent-26 (~25,000 LOC).
- Findings: **386 total** — 1 Critical, 45 High, 134 Medium, 143 Low, 37 Nit, 17 Improvement, 9 Roadmap gaps, all deduplicated by the challenger's merge map plus orchestrator wave-5 merges.

## Verification integrity (the part I hold myself to)

- Agent-27 independently verified **all 34 High findings from waves 1–4: 34 CONFIRMED, 0 partially confirmed, 0 refuted, 0 fabricated citations** — every cited file:line matched the claim. It proposed three severity downgrades (F-03-01, F-08-01, F-15-02 → latent/dormant Mediums) which I accept and record in the register.
- Because the challenger ran concurrently with waves 5, I personally verified all wave-5 Blocker/High findings against source (F-25-01 Critical git-worktree bypass; F-25-02/03 scanner bypasses; F-26-01/11/15/16; F-22-01; F-23-01) — all CONFIRMED with the evidence quoted in the register.
- Convergence corroboration: the most consequential findings were independently discovered by 2–4 agents (COALESCE PG break ×3; snapshotter-unwired ×4; attempt-counter restart ×3; policy hole ×3), which is the strongest evidence quality signal available without executing the suite.

## Agent effectiveness

- **Best signal generators:** agent-15 (pipelines — 4 Highs in the largest module), agent-26 (adversarial — 7 Highs, scenarios verified by replicating verdict logic), agent-25 (validation — the only Critical, empirically probed), agent-18 (chat/TUI — 23 findings incl. a destructive one-line mapping bug), agent-05 (mandates — the structural gate bypass).
- **Corrections between agents (healthy challenge):** agent-12 refuted agent-09's substrate premise (server topology uses Redis, not the SQLite queue over PG) with compose-line evidence; agent-08 refuted agent-03's "allocator unwired" suspicion (wired and replay-safe; the real defect is the notify consumer); agent-27's fabrication probes on three Low findings all came back accurate.
- **One dispute adjudicated by the orchestrator:** agent-11 (graph never written) vs agent-24 (did not reproduce). Verified directly: memory writes graph *nodes* (facts.py, domains.py, curator.py) but `upsert_edge` has zero production callers — agent-11's edge finding stands, agent-24's node observation was also true. Recorded in the register and VISION_GAP_REGISTER.

## Important disagreements (resolved, recorded)

1. **Queue substrate** (09 vs 12): resolved — default selector can still pair the SQLite queue with any relational backend (F-09-02 stands, reframed); server topology uses Redis (F-12-03 corrected framing); Redis unproven by any gate (F-21-05/F-22-01).
2. **Graph emptiness** (11 vs 24): resolved as above.
3. **Severity inflation**: challenger's three downgrades accepted; F-15-01 kept High despite the code comment acknowledging the interim state (the ledger still records unexecuted success).
4. **Agent-27 coverage caveat**: it could only verify reports that existed at its start (21 of 26) — flagged by itself as F-27-01; the orchestrator's wave-5 verification pass closes the gap.

## Unresolved areas (disclosed)

- PostgreSQL behavioral confirmation requires a live server for two Highs (F-07-01/F-09-01, F-09-03) — evidence is code-level and three-agent-converged, but SQLSTATE-level confirmation is pending.
- Qdrant score-threshold parity and embedded-crash durability are runtime-unverifiable without the optional dependency.
- WSL2 client-death semantics need a Windows-host experiment (agent-06).
- Whether `paa/base_worker:v4.1` / `paa/toolbox:v1` images build at all (agent-22 unresolved).
- Three large test suites were outline-skimmed (disclosed in TEST_IMPROVEMENT_PLAN); the thematic conclusion does not depend on them.
- No execution of the project's test suite or any benchmark — all performance claims are Big-O with code citations, not measured numbers (per audit rules on constrained environments).

## Overall confidence

**High (85%)** in the audit's central conclusions:
1. The architecture skeleton (ledger, policy, sandbox interfaces, evidence bundles) is real and unusually disciplined; the discipline does NOT yet extend to what the evidence records about execution (F-15-01, F-16-01, F-26-01) or to recovery (half-dead snapshotter, bounded sweep, unlocked boots).
2. The deterministic-safety story has three structural bypass seams (planner-authored flags, pipeline-door policy, unwired skill risk gate) — all confirmed independently at exact call sites.
3. The single Critical (git worktree-config filter bypass) is real, reproduced by agent-25, and survives my own verification.
4. Documentation status text is currently the least trustworthy artifact in the repository — fixing it is cheap and high-value.
5. ~35–40% of committed Horizon 1–3 exit criteria are met; one live-model end-to-end attested task is the gate that unblocks most of the rest.

Confidence is capped below 95% only by the disclosed runtime-unverified items (PG/Qdrant/WSL/images), each of which has a named one-command check in its finding.
