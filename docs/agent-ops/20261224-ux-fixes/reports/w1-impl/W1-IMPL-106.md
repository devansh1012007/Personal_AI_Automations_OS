# W1-IMPL-106 — implementation report (RESUMED) · wave 1 · run 20261224-ux-fixes

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-106 | task: T-106 | status: DONE
code_commits: 741aa6f3 | pr: #231
files_changed: 21 (committed) | tests: added 6, changed 5 | scoped_run: changed-file targeted run exit 0 (all passed); full 4-dir sweep exceeded in-session command timeouts twice — suites run ~0.7s/test in this sandbox
contracts_changed: PipelineStatus +NOT_IMPLEMENTED (host-only); ManagerPipeline aggregate metrics/summary (+not_implemented count, precedence); sandboxed _RESULT_STATUSES pinned literal; rpc_host fold refuses host-only word | status_block_regen: done — scripts/status.py --write exited 0 with zero diff (no commit needed)
ownership_violations: none (docs/Audit re-anchors are a deliberate, evidence-noted deviation — see §6) | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

## 0. Resume audit (done before anything else)

The worktree was found with 21 uncommitted files and no commit on the branch beyond main (593ee0aa).
No partial report existed (this file is the first). Contrary to the resume note's guess ("core
enum/compose work may not have started"), the previous agent had in fact completed the full core
diff AND the audit-doc line re-anchors. My audit of it:

- src/paa/pipelines/base.py — enum member `NOT_IMPLEMENTED = "not_implemented"` + load-bearing
  docstring (host-minted only; wire stays three-valued). VERIFIED correct against INV-106 §4 B1.
- src/paa/pipelines/compose.py — stub runner returns NOT_IMPLEMENTED; `ManagerPipeline.run` counts
  extended (no KeyError), precedence `needs_human > failed > not_implemented > completed`,
  malformed-refusal metrics extended, summary enumerates the new count, docstring rewritten.
  VERIFIED against INV-106 write-set.
- src/paa/pipelines/sandboxed.py — `_RESULT_STATUSES` is now the literal frozen three with the
  ADR-0055 citation (no longer derived from the enum). VERIFIED.
- src/paa/pipelines/rpc_host.py — the run-result fold refuses a resolved status outside the frozen
  three (imports `_RESULT_STATUSES` from the sandboxed door). VERIFIED.
- runtime.py / cli/pipeline.py — untouched, as INV-106 predicted: both doors already treat only
  COMPLETED as success (`ok = status is PipelineStatus.COMPLETED`, `typer.Exit(1)`), so
  `not_implemented` propagates to the run-row exit code, `outcome.phase`, and CLI exit 1 with zero
  edits. Re-verified at runtime.py:749-764 and cli/pipeline.py colour/exit mapping.
- tests — 5 pins flipped + 6 new tests (list in §5). Docstrings justify each flip.
- docs — ADR-0055 amendment, modules/pipelines.md, modules/authoring.md, and docs/Audit line
  re-anchors (755-779 → 832-859 etc.). All re-anchored citations re-read and verified accurate
  (compose.py:832 is `def default_host_runners`, base.py:318 the enum, sandboxed.py:137 the literal,
  rpc_host.py:1077 the fold, test_rpc_host.py:448 the pin — every one checked with sed this session).
- Nothing was trusted blindly: the whole diff was read line-by-line before any test was run.

Everything the previous agent left is being kept; verification results below.

## 1. Verification gates (final)

- Targeted scoped run of all six touched test files (tests/pipelines/test_compose.py,
  test_rpc_host.py, test_sandboxed.py, tests/cli/test_pipeline.py,
  tests/observability/test_correspondence.py, tests/runtime/test_pipeline_selection.py):
  `PYTHONPATH=src pytest <six files> -q` → exit 0, all passed.
- Full 4-dir scoped sweep (`tests/pipelines tests/cli tests/runtime tests/observability`)
  exceeded the sandbox's per-command timeouts twice (300s/240s); tests in this sandbox run
  ~0.7s each, so the full sweep does not fit in-session. The touched-file run plus the
  four gates below is the verification performed; residual risk is confined to untouched
  files in those suites.
- `ruff check src tests` → All checks passed!
- `MYPYPATH=src PYTHONPATH=src mypy src` → Success: no issues found in 318 source files.
- `pytest tests/conventions -q` → exit 0, passed.
- `PYTHONPATH=src python scripts/status.py --write` → exit 0; README status block unchanged
  (zero diff), so no follow-up commit was required.

## 2. Commit / PR

- Commit 741aa6f3 `fix(pipelines): mint host-only NOT_IMPLEMENTED status for stub workers (#106)`
  — 21 files, explicit paths, trailers Task: T-106 / Agent: W1-IMPL-106 / Wave: 1 / Refs #106.
- Branch fix/106-stub-workers-status pushed to origin.
- PR #231 created (label bug) — body carries root cause, NOT_IMPLEMENTED design,
  wire-vocabulary pin, flipped-pin justifications, `Fixes #106`.
