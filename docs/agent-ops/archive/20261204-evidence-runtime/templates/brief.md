# Brief — <AGENT-ID> (<ROLE>) · wave <N> · run 20261204-evidence-runtime

## 1. Role and mission
Mission (2 sentences): …  Why this task matters / what failure looks like: …
Your role: <investigator | implementer | deep-dive | code reviewer | test reviewer | improver | final reviewer>

## 2. Required reading (in this order)
1. docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (+ nested AGENTS.md nearest your files)
3. docs/agent-ops/archive/20261204-evidence-runtime/00-mission.md (commands, hotspots, baseline, assumptions)
4. Plan: NEW_PRODUCT_SPEC.md — items <P-xxx>, quoted verbatim: "<short excerpt>"
5. Investigation report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/<file>
6. Template for your report: docs/agent-ops/archive/20261204-evidence-runtime/templates/<file>
7. COMMS.md from the last WAVE-START
8. <other: ADRs, architecture docs, related code entry points with path:line>

## 3. Task and acceptance criteria
Task <T-xxx>: … Root cause: … Recommended approach: …
Acceptance criteria (measurable): …
Tests that must exist and fail without the fix: …
Commands that must pass (scoped): <exact commands>

## 4. Ownership
WRITE-SET (may edit): <exact paths>
READ-ONLY: <paths>
FORBIDDEN (hotspots / other agents' files): <paths>
Need something outside? Don't edit; post NEED; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings this wave
| Agent | Task | Owns | Contracts it changes |

## 6. Skip list and known traps
## 7. Environment and tests
Scoped commands: … · Do NOT: full suite, container restarts, shared-DB migrations, fixed ports.
## 8. Deliverables
Report path (start early; ORCH-DIGEST first) · Commits: code first then report · Final message ≤ 8 lines.
## 9. Role-specific notes