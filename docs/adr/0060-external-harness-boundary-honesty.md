# ADR-0060: External-harness boundary honesty — the tier cap and the bypass list

- **Status:** Accepted (operator-delegated, 2026-12-18)
- **Context:** Using external CLIs (Claude Code, Codex, OpenCode) as subagents gives PAA their output, not their reasoning or their tool calls — unless those calls route through PAA's mediation seams (the ACP client, `paa record proxy`, the eval harness adapters). Promising "the orchestrator controls them" overstates the guarantee; the spec's §9 flagged this and asked for a real solution.
- **Decision:**
  1. The product promise is: **PAA holds the thread and records what crossed the boundary.** Every harness segment records an evidence tier with a cap the binding can *prove*:
     - **T1 observed** — manifest facts (argv, env allowlist, version) plus the worktree diff before/after. What crossed: bytes on disk.
     - **T2 mediated** — the harness's permission asks and file reads crossed the ACP or record-proxy boundary and were journaled; an unclear policy verdict is a denial.
     - **T3 contained** — the run executed inside `SandboxSession` under the recorder.
  2. A binding declares `evidence_tier_cap` (the highest tier it can honestly claim) and `known_bypass_paths` (native shell, network egress, package managers, and any other surface PAA does not see). The thread journal records the per-segment tier; a conformance test refuses any binding claiming above its cap; reports and product copy name the tier and list bypass paths as uncovered surfaces.
  3. The harness's native shell never passes through PAA's shell policy silently: it is disabled in the harness config or routed through `paa record proxy`. Where neither is possible, the tier statement is T1 and means it.
  4. Budget honesty: PAA sees no token counts from external CLIs, so spend caps for those segments are enforced at the provider dashboard and recorded as such; wall-clock and concurrency are enforced in PAA.
  5. Vendor facts are verified per installed version before a row loses its ASSUMED marking; unverified facts carry `verified=false` and the row says what is assumed. ACP field names are checked against the current ACP spec and each installed CLI before any T2 claim (ADR-0053's wire format was written without the live spec).
- **Consequences:** docs and reports stop claiming control they do not have; the boundary becomes legible per segment; the gate for upgrading a tier is an integration test, not a docstring.
- **References:** `docs/plans/archive/2026-12-18-ambient-orchestrator.md` §2.1 (archived 2026-12-21); ADR-0053, ADR-0059.
