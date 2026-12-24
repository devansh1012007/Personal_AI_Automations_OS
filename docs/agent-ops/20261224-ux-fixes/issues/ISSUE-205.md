# #205: [P1] A plan step ends FAILED although its artifact was written, and the critic's rejection reason is recorded nowhere

Labels: bug, priority: high, area: agents, ux

_Found by a black-box terminal campaign on paa 4.2.0 (2026-12-23), from the user side. No repository test suite was used as evidence._

## Summary
A pipeline task ends `FAILED` even though the worker's step actually ran and its artifact is correct on disk. The critic rejects the step on every attempt, the ledger records no `EXECUTION_COMPLETED`, and the rejection reason exists nowhere: not in the ledger payload, not in a session transcript.

## Repro
1. Fresh `PAA_HOME`; `paa serve --port 18787` on the default docker sandbox.
2. `POST /tasks` with `{"goal": "Create a file named api-marker.txt containing exactly 'api works' in the workspace root.", "workspace_path": "<ws>", "run": false}` (bearer token).
3. The task parks on the context-density gate; approve it with `POST /tasks/{id}/gate {"approved": true}`.
4. The daemon does not resume it (see the separate issue); drive it with `paa run <id>`.

## Observed
`paa run` prints only `phase: FAILED`. The ledger for the task:

```
EXECUTION_STARTED   worker  {"step": {"action": "create_file", "command": ["bash","-c","printf 'api works' > api-marker.txt"], ...}}
CRITIQUE_CONCLUDED  critic  {"step_index": 0, "verdict": "FAIL_REJECT_RETRY"}
VALIDATION_FAILED   critic  {"attempt": 0, "step_index": 0, "verdict": "FAIL_REJECT_RETRY"}
... x3 (attempts 1, 2)
EXECUTION_FAILED    chief_orchestrator  {"message": "step exhausted its retry budget", "retries": 2}
```

- No `EXECUTION_COMPLETED` event exists for the step.
- `api-marker.txt` exists in the workspace with the exact requested content (`api works`).
- Reproduced twice with a second goal (`hello.txt` containing `hello`): same 3 rejections, same FAILED, and `hello.txt` was written correctly.

## Expected
- A step whose artifact verifies should not be rejected three times; and if it is rejected, the task should not claim FAILED while the side effect is committed.
- Every rejection should record *why* (the critic's verdict text) in the ledger or a session transcript.

## Impact
A user sees a failed task and a correct file. They cannot trust the phase, cannot tell what to fix, and will re-run work that already succeeded. This is the core plan-execute path of the product.

## Environment
paa 4.2.0, Linux, docker sandbox (NAMESPACE), model `openrouter/recursive/flint-v1.1:free` (FRONTIER). Evidence kept outside the repo.

