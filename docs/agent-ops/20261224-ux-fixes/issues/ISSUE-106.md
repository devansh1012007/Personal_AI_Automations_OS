# #106: [Correctness] Do not report stub composition workers as COMPLETED

Labels: bug

## Problem

`default_host_runners()` in `src/paa/pipelines/compose.py` currently returns a `PipelineResult(status=COMPLETED)` for every child, while also setting `metrics["stub"] = True` and saying "delegation recorded, not executed" in the summary.

That distinction is visible to a human reading the summary, but it is lost by machine consumers:
- `paa pipeline run` prints a green `COMPLETED` result and exits successfully.
- `Runtime._run_recorded()` maps `PipelineStatus.COMPLETED` to exit code 0 for the execution-run record.
- A CI workflow or caller checking only the status can treat unexecuted work as a successful result.

## Expected behavior

A delegation that was recorded but never executed must not have a successful terminal status. Either wire the real one-shot worker drivers into the composition runner, or use an explicit non-success state such as `NOT_IMPLEMENTED`/`INCOMPLETE` and propagate it to the aggregate result, CLI exit code, and run record.

## Acceptance criteria

- Any composition containing a stub child cannot return `COMPLETED` or exit 0.
- Child and aggregate statuses distinguish "recorded", "skipped", "failed", and "executed successfully".
- The CLI and `Runtime.run()` agree on the terminal result.
- Tests prove that a stub-only composition is never green, including the run-row exit-code path.
