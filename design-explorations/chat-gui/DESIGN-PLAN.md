# PAA Chat UI — Design plan

## Brief
- Product kind: local-first AI agent runtime and chat host.
- Primary job: let an operator converse with PAA, create/continue sessions, understand when work is running or awaiting approval, and inspect the evidence behind outcomes.
- Trust thesis: **the ledger is truth; models propose, deterministic policy decides.**
- Scope: 8 visual samples only. No API/schema/permission/persistence changes.

## Evidence inspected
- README.md: PAA is local-first and event-sourced; ledger is the source of truth; runtime policy owns authority.
- src/paa/chat/service.py: ChatService owns session lifecycle and turn execution; model selection is configured and echo is available offline.
- src/paa/chat/session.py: a session is a ledger lineage, not an independent mutable index; chat content is handled separately from event payloads.
- src/paa/api/app.py and src/paa/api/schemas.py: existing HTTP API covers health, task submission/status/gates, ledger, signals and memory; no HTTP chat session/turn routes were found in the inspected API.
- Repository UI skills: tui-web-assessment-and-planning, tui-web-ui-coder, tui-web-ui-plan-reviewer, anti-ai-slop-ui.
- Frontend Agent Library: frontend-design, taste, be-ambitious, composition, motion principles, and visual QA guidance.

## Affected-code map
This deliverable is isolated under design-explorations/chat-gui/; it does not touch src/paa, API contracts, runtime policy, TUI, storage, or tests.

## Direction
One comparison gallery with eight distinct design languages rather than eight near-identical color themes. Shared semantic information architecture makes the differences comparable: chat, tasks, memory, event ledger, approvals, settings, runtime status, and context evidence.

## Acceptance criteria
- 8 selectable and visibly distinct concepts.
- Working suggestion-to-composer flow, demo submit response, navigation feedback, reset and motion toggle.
- Responsive composition at desktop/tablet/mobile; no horizontal page overflow.
- Keyboard focus indicators, semantic controls, accessible labels and status announcements.
- prefers-reduced-motion and explicit motion-off state.
- Clear notice that preview data is illustrative and not connected to PAA.
- No production backend claims, fake metrics, or authority controls.

## Known boundary
A production chat integration requires an API/host adapter exposing the existing ChatService lifecycle and streaming contract. That is intentionally not invented as part of a visual concept task.
