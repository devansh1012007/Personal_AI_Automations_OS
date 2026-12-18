# Brief — W4-TREV-01 — independent TEST review of Wave 4a (T-010 + T-011)

Repo: `/home/z/my-project/Personal_AI_Automations_OS` · Branch: `evrt/w4-review-ci` · READ-ONLY: you write ONLY your report file and append-only COMMS lines. You never fix, never commit.

## Mission

You are the independent test reviewer for Wave 4a. Judge the TESTS as work product — not whether they pass, but whether they would catch the real bugs. The wave added:
- `tests/review/` (T-010, 82 tests claimed): conftest.py, test_analyzer.py, test_cli_door.py, test_observe_tail.py, test_review_stage.py, test_schema.py — testing `src/paa/review/` (P1.4 review stage, `paa-review/1` artifact) + the review door in `src/paa/cli/main.py` + the observe tail in `src/paa/cli/observe.py`.
- `tests/ci/` (T-011, 92 tests claimed): test_action_steps.py, test_binding_check.py, test_summary.py, test_workflow_shape.py — testing `.github/actions/paa-verify/` + `.github/workflows/bundle-verify.yml` (P1.1).

## Required reading (order)

1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md`
2. The spec sentences the tests must enforce: `NEW_PRODUCT_SPEC.md:284-292` (P1.1), `:318-320` (P1.4), `:378-386` (six states)
3. The test files themselves + the code they test (`src/paa/review/*.py`, the `main.py`/`observe.py` diffs via `git show ed708d5`, `.github/actions/paa-verify/binding_check.py`, `action.yml`, `bundle-verify.yml`)
4. Only AFTER forming findings (blind-first): `reports/w4-impl/W4-IMPL-01-T-010.md`, `reports/w4-impl/W4-IMPL-02-T-011.md` — then claims-audit their test claims ("82 passed", "92 passed", fail-before evidence, hostile classes covered).

## Review method (binding)

- **Reversal check**: would each load-bearing test fail if the feature were reverted or broken? Name 5+ plausible bugs across the two tasks (e.g. inverted strict-mode default; exit-3 treated as success; binding compares the WRONG field; trust-empty → self-asserted pass; analyzer executes bundle content; findings leak into exit codes; unescaped untrusted string into the summary; oversized payload accepted; duplicate JSON keys silently collapsed) and say, per bug, which test catches it — or that NONE does.
- **Behavior vs implementation**: do tests assert behavior (exit codes, artifact shapes, refusal reasons) or implementation details?
- **Determinism/isolation**: sleeps, wall-clock, network, shared fixtures, order dependence. You may RUN `.venv/bin/python -m pytest tests/review tests/ci -q` twice and compare (read-only; do NOT run the full suite; the conventions import-sweep takes ~3m20s by design — slow, not hung).
- **Over-mocking**: is the thing under test mocked out? Do mocks match real contracts (e.g. does the action test exercise the REAL binding_check.py, not a stub)?
- **Hostile coverage**: oversized payloads, traversal paths, non-UTF8, duplicate keys, foreign version tags, tampered head, missing fields, empty trust, mutable-ref pins. Which classes are missing? For each gap give a CONCRETE ready-to-write test sketch (name + assertion) in a prioritized table.
- **Mutation thinking** as above; **fail-before evidence**: audit the reports' fail-before claims — are they real (run the mechanism yourself if cheap) or asserted?
- **House style**: newspaper-headline English names, module docstrings pinning contracts, tmp_path fixtures.

## Severity

`BLOCKER` (a core behavior with NO test) · `MAJOR` (missing edge class for a stated hostile claim; test that passes for the wrong reason) · `MINOR` · `NIT`. Finding IDs `T-W4-<nnn>` with file:test evidence.

## Report

Write `docs/agent-ops/archive/20261204-evidence-runtime/reports/w4-review/W4-TREV-01.md` starting with the ORCH-DIGEST block (agent, task, status, verdict `APPROVE`/`APPROVE-WITH-CHANGES`/`REJECT`, counts per severity, top 3 risks, files_changed: 1 report only, confidence, last_comms_line_read). Then the body: mutation table, hostile-coverage table with ready-to-write sketches, claims audit. Template: `templates/review-tests.md`.

Also append ONE DONE line to `COMMS.md` (single-line printf append): `[UTC] W4-TREV-01 -> ORCH | DONE | T-010,T-011 | FACT <verdict> <counts> | ev: reports/w4-review/W4-TREV-01.md`.

Final message ≤ 8 lines: `STATUS | W4-TREV-01 | T-010,T-011 | <report path> | <verdict + counts> | none`.
