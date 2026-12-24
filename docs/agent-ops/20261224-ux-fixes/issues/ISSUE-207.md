# #207: [P2] The context-density gate parks trivial explicit goals and names the goal's own file as a vacant slot

Labels: bug, priority: medium, area: agents, ux

_Found by a black-box terminal campaign on paa 4.2.0 (2026-12-23), from the user side. No repository test suite was used as evidence._

## Summary
Two trivial, fully explicit goals both parked on the context-density human gate, with `vacant_slots` naming the exact file the goal asks for. Every task therefore needs a human approval before any work starts, and the stated reason is wrong.

## Repro
1. Fresh `PAA_HOME`; `paa serve --port 18787`.
2. `POST /tasks` with goal: `Write a file named hello.txt containing the word hello in the workspace root.` (workspace set, `run: false`).
3. Read the task: `awaiting_reason: "insufficient context density"`.
4. Second attempt with `Create a file named api-marker.txt containing exactly 'api works' in the workspace root.` -> same.

## Observed
`AWAITING_HUMAN_ATTESTATION` from `context_builder_planner`:

```
{"directive": "HARD_STOP_ESCALATE_TO_USER", "reason": "insufficient context density", "vacant_slots": ["hello.txt", "root."]}
```

`hello.txt` is literally in the goal text, and `root.` is the tail of "workspace root." - so the slot extractor reports the goal's own words as missing context. Reproduced 2/2 tasks.

## Expected
A goal that names the file, the content and the directory has no vacant slot; it should proceed to planning. If a gate is genuinely needed, the reason should say what context is missing and how to supply it.

## Impact
Every simple API task needs a human gate round-trip, and the reason given is not actionable (approving it with a note does work, but nothing tells the user that).

## Environment
paa 4.2.0, Linux, docker sandbox (NAMESPACE), model `openrouter/recursive/flint-v1.1:free`.

