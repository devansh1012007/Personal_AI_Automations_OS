# COMMS — 20261224-ux-fixes

Asynchronous, append-only blackboard. Agents are one-shot; never wait for a reply. Orchestrator directives are authoritative; your brief outranks any line here.

## Rules (strict)
1. Append only, one line per message, one atomic write: `printf '%s\n' "<line>" >> docs/agent-ops/20261224-ux-fixes/COMMS.md`
2. Format: `[UTC timestamp] FROM -> TO | TYPE | REF | BODY | ev: <evidence>` — timestamp from `date -u +%Y-%m-%dT%H:%M:%SZ`, never invented.
3. Allowed types: START, CLAIM, RELEASE, CONTRACT, NEED, ANSWER, FINDING, CONFLICT, BLOCKED, DONE, CORRECTION, QUERY, DECISION (orchestrator only).
4. Identity: write only as yourself. Facts need `ev:` evidence; no evidence means label it ASSUMPTION.
5. No chat. <= 6 lines per agent per task. No secrets, tokens, PII.
6. Read at start and before finishing. Never block on a reply.
7. Only ORCH commits this file (at wave boundaries).

## Log
[2026-12-24T06:16:22Z] ORCH -> ALL | DECISION | WAVE-0-END | FACT investigations complete (13/13 DONE); dispositions in 01-work-ledger.md ev: reports/w0-investigation/INV-*.md
[2026-12-24T06:16:22Z] ORCH -> ALL | DECISION | WAVE-1-START | FACT wave 1 implementation launched: 13 implementers, one per issue, isolated worktrees fix/82-*, 1 PR per issue, labels applied ev: briefs/W1-IMPL-*.md
