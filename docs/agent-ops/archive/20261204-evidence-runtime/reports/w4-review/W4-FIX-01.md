# W4-FIX-01 — repair the observe-tail regression (T-010)

ORCH-DIGEST:
- Agent: W4-FIX-01
- Status: COMPLETE (gate regression fixed at the root; scoped checks green; committed)
- Branch: evrt/w4-review-ci (verified before work; no push)

## Root cause

`ed708d5` (T-010's observe-tail wiring) appended the 11-item §6.2 run-summary
block to the `paa observe` human tail **after** the `correlation: <run_id>`
line. That broke the pinned observable contract "the correlation id is printed
last": the gate test
`tests/observe/test_cli.py::TestObserveCommand::test_the_pipeline_trace_sees_the_observe_lineage`
takes the last non-empty output line (`lines[-1].split()[-1]`) as the
correlation id, got the block's last token instead, and fed it to
`paa pipeline trace` which refused it (exit 1 → `assert 1 == 0`).

## Fix

`src/paa/cli/observe.py` — moved the `console.print(render_text(...))` block
so the §6.2 summary renders **above** the `bundle:`/`correlation:` pointer
lines (order now: state/exit line → 11-item block → `bundle:` → `correlation:`
last). Every existing line is preserved; honesty properties untouched (named
absences, no traceback on a hostile bundle, `markup=False`). The invariant
guarded: the correlation id stays the tail's last line, which the
pipeline-trace door parses.

`tests/review/test_observe_tail.py` — additive strengthening only:
- new test `TestTheObserveTailBlock::test_the_observe_tail_keeps_the_correlation_last_and_renders_the_summary`
  asserting (a) the 11-item block renders on the tail (numbered 1..11, plus
  block-content markers) and (b) the last non-empty line is
  `correlation: <uuid>` and parses as a UUID (guards the restored invariant);
- module docstring phrase corrected to match the restored ordering (no
  assertion weakened; the existing tests pass unmodified).

`tests/observe/test_cli.py` was used read-only as reference and is untouched.

## Files changed

- `src/paa/cli/observe.py`
- `tests/review/test_observe_tail.py`

## Commits

- `2b68f5a` fix(observe): render the run-summary block before the correlation line (T-010 repair)
- (docs-only commit follows this report)

## Check outputs (verbatim)

```
$ .venv/bin/python -m pytest tests/observe -q
.......................................................................  [100%]
exit=0

$ .venv/bin/python -m pytest tests/review -q
........................................................................ [ 86%]
...........                                                              [100%]
exit=0

$ .venv/bin/python -m ruff check src/paa/cli/observe.py tests/review
All checks passed!
exit=0

$ .venv/bin/python -m mypy src
Success: no issues found in 266 source files
exit=0
```

Full suite deliberately not run (orchestrator's gate owns it).
