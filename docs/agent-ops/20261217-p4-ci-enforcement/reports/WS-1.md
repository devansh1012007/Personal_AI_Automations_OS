# WS-1 — the verifier-side expected-head door (P4-1, A-009)

Fail-first at BASE (195fdf1): tests/attest/test_verify.py::TestTheExpectedHeadDoor
→ TypeError: verify_bundle() got an unexpected keyword argument 'expect_head'
(recorded in the run below). The door landed in 75de5d6:

- `src/paa/attest/verify.py`: `verify_bundle(..., expect_head=None)`; the
  `expected-head` CheckResult door (empty/shape-invalid/no-git-head/mismatch
  refusals, mirroring binding_check.py's cmd_check vocabulary verbatim);
  `_FULL_SHA_RE` shared shape (40/64-hex).
- `src/paa/cli/attest.py`: `paa verify --expect-head` (human + --json doors
  carry the row; exit stays in EXIT_BY_STATE).
- Tests: 6 unit (test_verify.py TestTheExpectedHeadDoor) + 4 CLI
  (test_cli.py TestVerifyExpectHeadDoor) — right head binds, wrong head
  refuses by name (the acceptance sentence), shape-invalid refuses, no-git
  bundle refuses, normalization matches the report-side door, absent
  option runs no door (backward compat), the JSON row the action parses.

Result: tests/attest full suite green (76), ruff clean, mypy 269 clean.
