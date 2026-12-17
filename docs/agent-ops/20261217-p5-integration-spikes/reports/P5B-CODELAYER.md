# P5-B — HumanLayer CodeLayer: the coverage statement (2026-12-17, time-boxed)

A documentation-and-protocol spike: CodeLayer's surface is its public repo
and docs (read 2026-12-17); no live session could be driven in this sandbox
(the product launches and steers real coding-agent sessions on the
operator's machines). The statement below is what the plan asks for — "a
version-pinned test and a one-page statement of what is and is not covered"
— with the version pins the sources themselves carry and the live half
named as operator-run.

## The launch path, as documented

HumanLayer (the repo names the product family; CodeLayer is the IDE-level
face) runs coding agents — Claude Code, Codex, OpenCode, Pi — on host
machines and steers them from one workspace:

- a per-host **daemon** (the repo's `riptide-daemon`; the `humanlayer` CLI
  also ships it) runs the agent sessions on each machine;
- **per-agent plugins mirror sessions** into the workspace:
  `riptide-claude-code-plugin` mirrors Claude Code sessions (prompts, tool
  calls, approvals), with siblings for OpenCode and Pi;
- a desktop app (Electron/Tauri) + an oRPC/Hono API form the team control
  plane;
- their own approvals layer already does rule-based auto-approve/deny on
  tool-call input values ("more expressive rules than the coding agent's
  default" — their engineering blog).

Version pins: none of the sources name a stable pinned version for the
daemon/plugin surfaces; the repo is a Turborepo/Bun monorepo. A version-
pinned test therefore pins what it CAN: the repo
(`humanlayer/humanlayer`), read 2026-12-17, and the behaviors its docs
state — recorded here as the spike's provenance, with the live
verification explicitly operator-run.

## The three wrappers, evaluated

1. **PAA inside a CodeLayer session (MCP server / hook):** CodeLayer
   launches the user's own Claude Code — which supports MCP servers and
   hooks. PAA's `paa record proxy` (MCP) or an ACP hook could ride inside
   the launched session; the mirroring plugin sees what Claude Code did
   (including PAA's mediated calls). Coverage: potentially T2 for the
   calls routed through PAA, T1 for everything else. Feasibility: medium —
   depends on CodeLayer launching sessions with the user's config intact
   (their folder-trust/hook model must be respected, not bypassed).
2. **Wrapping the daemon:** supervising the per-host daemon under PAA's
   SandboxSession gives containment for every session the daemon runs —
   coarse (one containment domain for many agents) and double-supervision
   (the daemon's own process management vs PAA's). Coverage: T1 at the
   daemon level; no per-call mediation. Feasibility: mechanically possible,
   semantically weak — the evidence claim PAA sells is per-run, not
   per-host.
3. **Wrapping the Claude Code process it launches:** the existing
   claude-code adapter path (P3-1's run book) — PAA wraps the harness the
   daemon launches, if CodeLayer's launch config allows a wrapper. Coverage:
   the adapter's own T2/T1 split. Feasibility: highest of the three — it
   reuses the adapter that exists; the integration question is only the
   launch seam.

**Can a user approval override a PAA hard limit?** In every wrapper the
answer must be no by construction (PAA's policy is deterministic and
refusing), and CodeLayer's own approvals layer (auto-approve/deny rules)
sits UPSTREAM of the harness — the two coexist without double prompts only
if CodeLayer's rules treat PAA's mediated refusals as final answers, which
needs a live session to confirm.

## What is and is not covered (the one-page statement)

- NOT covered (nothing PAA-side can claim without a live operator run):
  the daemon's actual process topology, the plugin's exact mirror
  granularity, double-prompt behavior, and whether CodeLayer's launch path
  accepts an external wrapper. All are operator-run verifications, one
  session each.
- Covered by this spike: the launch-path map (daemon + plugins + API), the
  three wrapper designs with their coverage tiers, the approval-coexistence
  question stated precisely, and the version/provenance pins above.

## Kill criteria check

Not triggered — but honestly: the time box ended before any live evidence
at all. This is the plan's own "negative result is a valid deliverable"
case: what is publishable is the wrapper map and the precise questions for
the design-partner conversation, not an integration claim.

## The operator's continuation (one session each)

1. Run CodeLayer on a host; launch one Claude Code session through it with
   PAA's MCP config injected — observe the mirror (does the plugin see PAA's
   mediated calls?);
2. Try the wrapper (3) in CodeLayer's launch config — the claude-code
   adapter's run book, one command;
3. Record what the approvals layer does when PAA's policy refuses a call
   the user then approves in CodeLayer's UI — the coexistence answer.
