# W4-FIX-03 — minimal-shape guards for the signed-bundle suites

## ORCH-DIGEST

- Finding: CI run 49367611045, job gate (minimal) — dozens of `ERROR at setup`
  in the minimal install shape (`pip install -e "."`, no cryptography) across
  `tests/review` classes (TestTheGoldenDoor, TestTheGoldenReview,
  TestTheRefusalDoors, TestTheReversalProperty, TestTheRoundTrip, …) and
  `tests/ci`'s TestTheRealDoorContract.
- Root cause: those suites build/verify **real** attested bundles through the
  `golden_bundle` fixture chain (conftest → `build_bundle` +
  `load_or_generate_key`). The signing backend lives behind the `attest`
  extra; on a minimal install `find_spec("cryptography")` is `None`, signing
  falls back to insecure, and `build_bundle` refuses — the fixture dies with a
  traceback instead of a named skip.
- Fix (root-cause, house pattern): the mission/`tests/attest` idiom —
  module-level `pytest.importorskip("cryptography", reason="needs the attest
  extra (paa[attest])")` right after the imports — applied to exactly the
  modules whose tests/fixtures need signing, so they skip (counted, named)
  instead of erroring.
- Reproduction: a meta-path blocker simulating "cryptography absent" (not
  committed) reproduced the CI failures verbatim pre-fix (ERROR at setup on
  TestTheGoldenReview / TestTheGoldenDoor / TestTheRefusalDoors /
  TestTheReversalProperty / TestTheNamedAbsences / TestTheStructuredRefusals /
  TestTheTruncationContract / TestTheRoundTrip / TestTheRealDoorContract), and
  post-fix produced `80 passed, 5 skipped`, zero errors.

## Modules guarded (2 lines each: guard + blank; 4 files, 8 insertions)

- `tests/review/test_cli_door.py` — `build_bundle` callers
  (TestTheGoldenDoor, TestTheRefusalDoors, TestTheReversalProperty).
- `tests/review/test_review_stage.py` — module-level
  `paa.attest.bundle/verify` imports + `golden_bundle` consumers.
- `tests/review/test_schema.py` — TestTheRoundTrip consumes `golden_bundle`.
- `tests/ci/test_binding_check.py` — TestTheRealDoorContract consumes
  `golden_bundle`. Its module skip also carries
  `tests/ci/test_summary.py`, which imports `_report`/`_load_binding` from
  it (skip propagates as a named skip; both counted under
  `SKIPPED [2] tests/ci/test_binding_check.py:39`).

Deliberately **not** guarded (pass without cryptography — no blanket guard):

- `tests/review/conftest.py` / `tests/ci/conftest.py` — fixtures are lazy;
  guarding the consumers suffices, and a conftest guard would blanket-skip
  the whole directory (violates "only guard what needs the extra").
- `tests/review/test_analyzer.py`, `tests/review/test_observe_tail.py`,
  `tests/ci/test_action_steps.py`, `tests/ci/test_workflow_shape.py`,
  `tests/ci/test_summary.py` — pure workflow/file/subprocess shapes.

## Verbatim checks

Crypto present (unchanged counts — collected, not skipped):

```
$ .venv/bin/python -m pytest tests/review tests/ci -q
........................................................................ [ 36%]
........................................................................ [ 73%]
....................................................                     [100%]
exit=0        (196 passed, identical to pre-fix baseline)
```

```
$ .venv/bin/python -m ruff check tests/review tests/ci
All checks passed!
```

Minimal shape simulated (cryptography blocked via meta-path finder, not a
committed change) — the finding's classes now skip, named and counted:

```
SKIPPED [1] tests/review/test_cli_door.py:29: needs the attest extra (paa[attest])
SKIPPED [1] tests/review/test_review_stage.py:39: needs the attest extra (paa[attest])
SKIPPED [1] tests/review/test_schema.py:47: needs the attest extra (paa[attest])
SKIPPED [2] tests/ci/test_binding_check.py:39: needs the attest extra (paa[attest])
=================== 80 passed, 5 skipped in 71.32s (0:01:11) ===================
```

Guard confirmation (`rg -n "importorskip" tests/review tests/ci`):

```
tests/review/test_schema.py:47:pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")
tests/ci/test_binding_check.py:39:pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")
tests/review/test_review_stage.py:39:pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")
tests/review/test_cli_door.py:29:pytest.importorskip("cryptography", reason="needs the attest extra (paa[attest])")
```

## Write-set discipline

- `git diff` scope: only the 4 test modules above (`2 ++` each). No
  `src/**`, `.github/**`, docs, README, or test-logic changes; no test
  weakened. Branch `evrt/w4-review-ci`, not pushed.
- Full suite intentionally not run (FORBIDDEN); verification limited to
  `tests/review tests/ci` as instructed.

Task: T-010/T-011
Agent: W4-FIX-03
Wave: 4
