# .opencode

Project-level OpenCode configuration for this repository: five UI agents, the five-skill UI pack
with its shared references and templates, and eight `paa-*` skills that encode the repository's
own engineering rules.

## Layout

```text
.opencode/
├── opencode.json                 # wires AGENTS.md in as a project instruction file
├── AGENTS.md                     # orchestration rules for the five UI agents
├── README.md
├── agents/
│   ├── ui-assessment.md
│   ├── ui-anti-slop.md
│   ├── ui-ux-engineer.md
│   ├── ui-plan-reviewer.md       # subagent: fresh-context review
│   └── ui-coder.md
└── skills/
    ├── tui-web-assessment-and-planning/SKILL.md
    ├── anti-ai-slop-ui/SKILL.md
    ├── ux-engineering-and-user-comfort/SKILL.md
    ├── tui-web-ui-plan-reviewer/SKILL.md
    ├── tui-web-ui-coder/SKILL.md
    ├── paa-agent-ops/SKILL.md
    ├── paa-coder-agent/SKILL.md
    ├── paa-docs-and-adr/SKILL.md
    ├── paa-ledger-event/SKILL.md
    ├── paa-pipeline-change/SKILL.md
    ├── paa-quality-gate/SKILL.md
    ├── paa-relational-schema/SKILL.md
    ├── paa-sandbox-change/SKILL.md
    ├── references/
    │   ├── web-design-playbook.md
    │   ├── tui-design-playbook.md
    │   ├── color-spacing-and-typography.md
    │   ├── interaction-and-ux-patterns.md
    │   └── quality-gates.md
    └── templates/
        ├── assessment-plan-template.md
        ├── plan-review-template.md
        └── implementation-report-template.md
```

OpenCode discovers `.opencode/agents/*.md` and `.opencode/skills/*/SKILL.md` automatically, so
every agent in this project can load these skills. The skill ID is the directory name, not the
display `name` in the frontmatter.

## Agents

| Agent | Mode | Responsibility |
| --- | --- | --- |
| `ui-assessment` | primary or subagent | Understands the product and repository, then writes the UI plan. |
| `ui-anti-slop` | primary or subagent | Removes generic, template-like design decisions. |
| `ui-ux-engineer` | primary or subagent | Finds and ranks UX, comfort, and accessibility improvements. |
| `ui-plan-reviewer` | subagent only | Independently critiques a plan or finished implementation. |
| `ui-coder` | primary or subagent | Implements an approved plan in small verified phases. |

## Repository skills

Besides the UI pack, these eight skills encode this repository's own engineering rules. They are
project-level, so any agent can load them.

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

## How to use

- Pick an agent in the TUI agent picker, or just ask: "Use the ui-assessment agent to audit the
  chat TUI and write a plan."
- Mention a skill explicitly as `@tui-web-assessment-and-planning` (or by ID in prose) when you
  want it loaded without going through an agent.
- The intended pipeline is: assess → anti-slop pass → UX pass → consolidate → review → code →
  fresh-context review. The full sequence and handoff rules are in `AGENTS.md`.

The pack is for both **web GUIs** and **TUIs**; this repository has both surfaces (the FastAPI
front end and the Textual chat TUI), so say which one the work targets.

## Adding a skill or agent

- Skill: create `.opencode/skills/<kebab-case-id>/SKILL.md` with `name` and `description`
  frontmatter. Supporting files go beside it; a directory containing `SKILL.md` is one skill and
  is not searched for more.
- Agent: create `.opencode/agents/<name>.md` with `description` and `mode` frontmatter; the body
  becomes the system prompt.

## Provenance

The five skills, references, and templates were copied on 2026-12-07 from the
"TUI + Web GUI Engineering Skills" pack, keeping the pack's relative links intact. `AGENTS.md` and
this README were rewritten for this project's layout and workflow.

Nothing here contains secrets or machine-specific paths beyond this note.
