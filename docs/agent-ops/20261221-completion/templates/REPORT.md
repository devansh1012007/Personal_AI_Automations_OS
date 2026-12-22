# Report template (all agents)

```
# <TITLE> — <AGENT-ID> — <TASK-ID>

ORCH-DIGEST:START
status: DONE|PARTIAL|BLOCKED|ESCALATE|DEFERRED
task: <TASK-ID>
confidence: high|medium|low
files_changed: <count> (<key paths, comma-separated>)
commits: <sha list or "none — read-only">
tests: <scoped commands + outcomes, or "none — read-only">
needs_followup: <bullet list or "none">
contracts_changed: <list or "none">
ownership_violations: 0
digest_lines: <N>
ORCH-DIGEST:END

## Verification of the claim
<what was verified, with [VERIFIED path:line] / [RAN cmd -> result] / [ASSUMED] / [UNKNOWN] tags>

## Root cause / design
...

## Changes / findings
...

## Long-run test (Source/Load/Hostile/Operability/Reversal)
...

## Out-of-scope findings
...
```
