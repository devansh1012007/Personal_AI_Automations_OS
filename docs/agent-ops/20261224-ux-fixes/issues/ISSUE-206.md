# #206: [P1] The daemon never resumes a task after its human gate is cleared

Labels: bug, priority: high, area: agents

_Found by a black-box terminal campaign on paa 4.2.0 (2026-12-23), from the user side. No repository test suite was used as evidence._

## Summary
When a task parked on a human gate is approved, the daemon never picks it back up. The task stays in `PLANNING` indefinitely until a human drives it by hand with `paa run <id>`.

## Repro
1. Fresh `PAA_HOME`; `paa serve --port 18787` on the default docker sandbox.
2. Submit a task over the API with `run: false` (the daemon executes it).
3. It parks at `AWAITING_HUMAN` (context-density gate).
4. Approve: `POST /tasks/{id}/gate {"approved": true, "note": "..."}` -> HTTP 200, phase `PLANNING`.
5. Wait (30 s, then 5 min): nothing happens.

## Observed
Ledger ends at:

```
HUMAN_GATE_CLEARED  chief_orchestrator  {"gate": "gate:context_builder_planner:1", "resume_phase": "PLANNING", "note": "..."}
```

No further event. `/tasks/{id}` stays `{"phase": "PLANNING", "plan_steps": 0, "attempts": 0, "tokens_consumed": 0}`. `paa run <id>` then drives it normally, so the task itself is fine. Reproduced twice.

## Expected
Clearing a gate re-queues the task and the daemon continues it (that is what `resume_phase` promises).

## Impact
The API + daemon workflow silently stalls after every gate; the user must guess that `paa run` is needed. Nothing in the API response or CLI says so.

## Environment
paa 4.2.0, Linux, docker sandbox (NAMESPACE), model `openrouter/recursive/flint-v1.1:free`.

