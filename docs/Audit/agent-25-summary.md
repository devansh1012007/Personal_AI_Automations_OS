# Agent 25 Audit Summary — Validation Engine, Patch/AST Safety & Verification Integrity

**Full report:** `agents/agent-25-validation-integrity.md` (51,048 bytes) · **Skill:** `skills/agent-25-validation-integrity/SKILL.md`

## Scope
Audit the deterministic validation gate: AST scanning, patch application, schema validation, test-runner honesty, workspace handling — plus Scenario J (a bundle claiming success for work that did not run).

## Assigned primary scope
- src/paa/validation/
- src/paa/coder/git_integrity.py (gate correctness from the validation perspective)
- src/paa/attest/ (verify path only — agent-05 owns the rest)
- tests/validation/
- tests/coder/ (integrity tests)

## Files reviewed (report lists ~34 referenced entries; exact list in full report)

## Findings summary
**Total: 22** — Low: 8, Medium: 7, Nit: 3, High: 2, Critical: 1, Roadmap gap: 1

## Key findings
- **F-25-01** — Host-git integrity gate bypassed via git worktree config: clean/smudge filter executes on the host during `git_stage`
- **F-25-02** — AST scanner is bypassed by ordinary name-aliasing and reflection constructs (verified: zero blocking findings)
- **F-25-03** — `from os import *` reaches `os.system` with only a non-blocking MEDIUM finding
- **F-25-04** — Deny-list gaps: `asyncio.create_subprocess_shell/exec` and `builtins.__import__` are unflagged
- **F-25-05** — The engine's schema gate silently ignores `$ref`/`if`/`then`/`else`/`$dynamicRef` — the only screen is in a method the engine never calls
- **F-25-06** — Unknown `type` names silently disable the type constraint; enum/const conflate bool and int
- **F-25-07** — Patch parser misreads a removed line beginning with `-- ` as a new file header, rejecting valid patches
- **F-25-08** — The wired critic gate can never run the tests or drift checks: `CriticValidatorAdapter` maps neither `run_tests` nor `expected_manifest_hash`, and the engine is built without a sandbox
- **F-25-09** — Failing deterministic validation leaves the worker's already-applied file mutations in the workspace; the rollback path is orphaned
- **F-25-10** — The ADR-0035 unqualified-delete rule is defeated by trailing tokens after the table name in flattened argv lists and by quoted identifiers
- **F-25-11** — A deeply nested worker-supplied `payload_schema` raises `RecursionError` out of the schema gate
- **F-25-12** — `PytestRunner` drops `killed_reason` and `truncated_output` — an OOM/heartbeat kill is recorded as "unexpected pytest exit code None"

## Tests inspected
- tests/validation/test_ast_scanner.py (620 LOC): rule-inventory completeness, per-denied-
  module/attribute/builtin refusal, allowlist-wins, depth limit, hostile-input no-raise,
  serialisation. **No adversarial bypass corpus** (see F-25-02/03/04; the suite even pins
  `from os import *` as non-blocking, test_ast_scanner.py:537-559).
- tests/validation/test_engine.py (429): documented check order (:85), tests-don't-run-after-
  security-failure (:115), CRITICAL short-circuit (:137), accumulation (:158), no-check FAILs
  (:221), drift (:304-325), determinism (:403). Uses `_StubRunner` (subclass of PytestRunner
  with a canned `run`) — exercises real engine logic; no test of sandbox-spawn failure
  propagation; no test that a `$ref` schema fails the *check* path.
- tests/validation/test_pa...

## Conclusions
- The validation package's *engineering quality* is high: honest accounting (`checks_run`,
  skip reasons, empty-artifact FAIL), deterministic-by-construction checks, plan-then-apply
  patch transactionality with hash-reverified TOCTOU protection, and a test runner that
  genuinely refuses to fake a pass (pytest-missing, zero-collected, timeout, unexpected exit
  codes all FAIL; `passed > 0` is required).
- However, the two controls the security documentation advertises most loudly — the
  deny-by-default AST gate and the host-git integrity gate — are both defeatable by
  constructs an LLM worker can emit trivially. F-25-01 is a Critical, empirically
  reproduced host-command-execution bypass of ADR-0047 via git worktree config; F-25-02/03
  are verified scanner bypasses (aliasing, reflection, wildcard imports) with zero blocking
  findings.
- The engine's pipeline order and fail-closed behavior at the critic seam are correct as
  traced; the real ordering gap is *architectural*: the wired gate runs after the coder's
  write tools have already mutated the workspace and has no revert path (F-25-09), and two
  of the five documented checks are unreachable from production wiring (F-25-08).
- Schema-gate weaknesses are mostly *documented* subset limitations (ADR-0028), but the
  `check()` path's missing `$ref` screen (F-25-05) and the silent unknown-type pass
  (F-25-06) let schemas the gate cannot enforce validate as clean — the exact
  "validator accepting schema it cannot enfo...
