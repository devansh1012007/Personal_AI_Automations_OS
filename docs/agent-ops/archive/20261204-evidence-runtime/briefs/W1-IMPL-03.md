# Brief — W1-IMPL-03 (CODER) · wave 1 · run 20261204-evidence-runtime

## 1. Role and mission
Mission: close P1.5's independent half — add a `summary.quality` block with 4 pure-aggregation evidence-quality metrics to the eval report. Why: the spec (P1.5) requires measuring mediation coverage, missing/unknown outcomes, verification completeness, false blocks, test/analysis exec time, review/investigation time. Four of these are pure aggregations over data the eval report already carries; this task adds them (the deferred tail — false_blocks, review_time — is a later task). Failure = the eval report cannot answer "how complete was the evidence" without hand-computing.
Your role: implementer (root cause, tests first-class, no band-aids).

## 2. Required reading (in order)
1. templates/STANDING-ORDERS.md (binding)
2. AGENTS.md (testing conventions, Hypothesis for invariants)
3. 00-mission.md (baseline: 10 pre-existing failures — none in tests/evals; any eval failure you introduce is YOUR regression)
4. NEW_PRODUCT_SPEC.md P1.5 (~322–330)
5. Investigation report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-harness.md §P1.5 (T-C)
6. Template: templates/report-implementation.md
7. COMMS.md from last WAVE-START
8. Code: src/paa/evals/{scoring,runner,harnesses,tasks}.py, tests/evals/*, src/paa/observability/*

## 3. Task and acceptance criteria
Task T-003. Root cause (verified): `summary.quality` absent; 4/6 P1.5 metrics not computed. Recommended approach (INV-harness T-C): add `summary.quality` with 4 pure-aggregation metrics computed from the report's existing rows — (1) mediation coverage, (2) missing/unknown outcome count, (3) verification completeness, (4) evidence completeness. Each metric is a pure function of the report data (deterministic, no new I/O). `false_blocks`/`review_time` are present-but-null this task (filled by T-012). Emit an observability series if the repo has the seam.
Acceptance (measurable):
- `summary.quality` present in the canonical REPORT_SCHEMA with the 4 metrics; `false_blocks`/`review_time` present and null.
- A test asserts each metric equals the hand-computed value for a fixed matrix (fail before fix).
- REPORT_SCHEMA version is additive (no break to existing consumers); all prior eval tests pass (baseline).
- Hypothesis: metrics stay in range for arbitrary matrices (extend the existing eval Hypothesis tests if present).
Tests that must fail without the fix: quality-metrics value test.
Scoped commands: `PYTHONPATH=src .venv/bin/python -m pytest tests/evals -q`; ruff + mypy on src/paa/evals.

## 4. Ownership
WRITE-SET: src/paa/evals/scoring.py, tests/evals/* (the test files you add/extend), src/paa/observability/* (only if a series seam exists).
READ-ONLY: all else. FORBIDDEN: cli/main.py, core/types.py, other agents' files (T-006/T-007 own evals in W2 — you own evals/scoring.py THIS wave; do not touch harnesses/tasks/runner), COMMS edits.
Need something outside? Post NEED; report DEFERRED-DEPENDENCY.

## 5. Parallel siblings
W1-IMPL-01 (T-001 recorder), W1-IMPL-02 (T-002 attest), W1-IMPL-04 (T-004 sandbox+doctor). No write overlap. In W2, T-006/T-007 will touch evals/harnesses + tasks/runner — you touch ONLY scoring.py + tests now.

## 6. Skip list / traps
- Baseline has NO eval failures — any you introduce is yours.
- `summary.quality` is additive to REPORT_SCHEMA; do not break existing keys.
- Do not touch evals/harnesses.py or evals/tasks.py or evals/runner.py this wave (W2 owns those).

## 7. Environment
Scoped checks only. No full suite/containers/DB. Kill anything you start.

## 8. Deliverables
Report at reports/w1-impl/W1-IMPL-03-T-003.md (ORCH-DIGEST first). Commits: code then report; trailers. Final message ≤ 8 lines.