# AGENTS.md — UI skills orchestration (.opencode)

These rules coordinate the five UI agents in `.opencode/agents/` and the five skills in
`.opencode/skills/`. The repository's root `AGENTS.md` still governs the codebase; this file only
adds the UI-work orchestration. When both speak, the stricter rule wins and the root file's
engineering workflow (context first, atomic phases, independent review) still applies.

## Skill selection

| Agent | Skill ID | Use when |
| --- | --- | --- |
| `ui-assessment` | `tui-web-assessment-and-planning` | Before broad redesigns, multi-screen UI work, ambiguous requests, or any change where user experience is a major concern. |
| `ui-anti-slop` | `anti-ai-slop-ui` | Auditing visual direction or an implementation for generic, decorative, or template-like choices. |
| `ui-ux-engineer` | `ux-engineering-and-user-comfort` | Looking for missing usability, comfort, accessibility, and recovery improvements. It may recommend scope, but must separate required fixes from optional additions. |
| `ui-plan-reviewer` | `tui-web-ui-plan-reviewer` | In fresh context, critiquing the plan before coding, or auditing the finished result. |
| `ui-coder` | `tui-web-ui-coder` | Only after a plan is approved, or when the user explicitly asks for direct implementation. |

Skills are advertised to every agent in this project; an agent loads one by calling the `skill`
tool with the exact ID above. Do not load every skill for trivial changes.

## Repository skills

Eight `paa-*` skills encode this repository's own engineering rules and are available to every
agent alongside the UI pack:

| Skill ID | Use when |
| --- | --- |
| `paa-quality-gate` | Verifying a change (ruff → mypy → pytest), interpreting markers, or a gate failure. |
| `paa-ledger-event` | Adding or changing an `EventType`, its replay projection, recovery, or goldens. |
| `paa-relational-schema` | Schema, migration, or SQL changes - especially `LIKE` patterns and `LIMIT` ordering. |
| `paa-pipeline-change` | Pipelines, declarations, conformance runners, the facade, or the wire protocol. |
| `paa-sandbox-change` | Sandbox backends, container launch, child environment, budgets, image builds. |
| `paa-docs-and-adr` | Docs edits, a new ADR, an RFC deviation, or re-anchoring citations. |
| `paa-coder-agent` | Work in `src/paa/coder`, the agent loop, tool policy, or `paa agent`. |
| `paa-agent-ops` | Multi-agent campaigns, the coordination board, wave reports, green decisions. |

These are reference skills: load the one that matches the work, and the root `AGENTS.md`
workflow (context first, atomic phases, independent review) still governs how the change is made.

## Required sequence for substantial work

1. Read the user's request and the repository-level instructions.
2. `ui-assessment` maps the relevant application and writes the plan.
3. `ui-anti-slop` critiques the visual direction and flags generic or wasteful choices.
4. `ui-ux-engineer` adds and ranks high-value user improvements.
5. `ui-assessment` consolidates the plan without silently accepting every suggestion.
6. `ui-plan-reviewer` checks the consolidated plan against the original request and the repository.
7. Resolve every Blocker and High finding. Re-review if the plan materially changes.
8. `ui-coder` implements in small phases and reports validation after each phase.
9. A fresh-context reviewer checks the diff, interaction states, and visual/terminal behavior.
10. `ui-coder` addresses findings and produces the final implementation report.

## Review and safety rules

- Never let the same agent both author and rubber-stamp a substantial plan.
- Never merge optional UX ideas into committed scope without checking effort, dependencies, and user value.
- Never remove existing functionality to simplify a layout unless the user approves, or the behavior is demonstrably obsolete and removal is in scope.
- Never alter API contracts, permissions, persistence, or destructive workflows as a side effect of styling.
- Ask before deleting user data, removing major functionality, changing security boundaries, or making irreversible architecture decisions.
- Preserve unrelated working-tree changes.
- Record every deviation from the approved plan.
- A passing build is not evidence of visual or interaction correctness.

## Required phase handoff

After each implementation phase, report:

- The user-visible result completed.
- Files and areas changed.
- Tests and checks run, with actual results.
- Screens/viewports or terminal sizes inspected.
- Known defects, limitations, and the next phase.
- Any deviation from the plan and why it was necessary.

## Completion criteria

Work is complete only when the relevant gates in
`.opencode/skills/references/quality-gates.md` pass, or the remaining limitations are explicitly
documented and accepted.

## Layout note

The `SKILL.md` files link to shared material as `../references/...` and `../templates/...`. Those
directories live at `.opencode/skills/references/` and `.opencode/skills/templates/`, so the links
resolve from any skill directory. Keep that adjacency when adding or moving a skill.
`references/interaction-and-ux-patterns.md` is shared too: consult it for interaction, state, and
feedback patterns even though no skill links to it directly.
