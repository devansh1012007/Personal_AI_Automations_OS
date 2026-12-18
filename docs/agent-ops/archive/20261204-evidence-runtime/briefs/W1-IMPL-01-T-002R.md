# Brief — W1-IMPL-01 (implementer) · task T-002R · wave 1R · run 20261204-evidence-runtime

## 1. Role and mission
You are the sole implementer of Wave 1R. Mission: pin the untested parts of the ALREADY-SHIPPED attest/record contracts so that later waves can build on them safely, and close the documentation gaps the shipped code cites. Why this matters: T-002's exit-code + six-state vocabulary is the contract every later task (T-008/T-009/T-010/T-011) consumes; its untested branches are where a silent regression would do the most damage. Failure looks like: a test that passes for the wrong reason, a weakened assertion, or a band-aid around an unreachable producer path.

This task exists because Wave 0R re-verification proved ALL of the following residuals are still real at `574ed36` (report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-capture.md` — read it in full first):
1. CLI exit codes 4/5/6 have ZERO test assertions (only a comment mentions the contract).
2. `_consistency_check` failure path (drifted head/manifest) untested.
3. `docs/interfaces/attested-bundle-spec.md` lacks the exit-code table that `src/paa/cli/attest.py:45-51` cites.
4. `verify_record` (`src/paa/recorder/record.py:759-837`) never recomputes the `policy_digest` — a tampered digest goes uncaught.
5. All six plan test names MISSING (see §3).
6. Hostile classes path-traversal / symlink / duplicate-field untested; W1-IMPL-02's claim "traversal+symlink tests green" is FALSE.
7. `docs/modules/eval.md` ABSENT.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` (repo conventions; test house style, citation lock, gate)
3. `.opencode/skills/paa-quality-gate/SKILL.md` and `.opencode/skills/paa-docs-and-adr/SKILL.md`
4. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-capture.md` (your investigation; verify its claims yourself where you rely on them)
5. `NEW_PRODUCT_SPEC.md` lines 274–292 (P0.3 acceptance) and 359–390 (§6.2/§6.3: the six states with exit codes 4/5/6)
6. `docs/interfaces/attested-bundle-spec.md` (the versioned contract you extend with the exit-code table — additive doc, no schema bump)
7. `src/paa/attest/verify.py` (`_derive_state` ~158-163, `_consistency_check` ~347-448), `src/paa/cli/attest.py` (`EXIT_BY_STATE` ~52-59), `src/paa/recorder/record.py` (`verify_record` ~759-837), `src/paa/attest/bundle.py` (~835 `truncated` flag)
8. Existing test style to follow: `tests/attest/test_cli.py`, `tests/attest/` fixtures/helpers, `tests/recorder/test_core.py`
9. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-implementation.md`

## 3. Task and acceptance criteria
Task T-002R (plan row: "pin exits 4/5/6, consistency failure path, 4 hostile classes, policy_digest recompute; doc table; eval module doc").

**ORCH DECISION A-006 (scope of "both doors"):** the §6.3 six-state exit contract (incl. 4/5/6) lives on the `paa verify` door (`src/paa/cli/attest.py`, `EXIT_BY_STATE`). The `paa record verify` door verifies the `paa-record/1` chain and has its own 0/1/2 contract — do NOT add 4/5/6 to it (that would be a contract change outside this task; the record tail already points operators at `paa verify` for the bundle). Pin 4/5/6 on the attest door; for the record door pin only its EXISTING contract if your new tests touch it anyway.

**ORCH DECISION A-007 (exit 5 / INCOMPLETE producer):** Wave 0R found INCOMPLETE is unreachable from honest producers (`bundle.py:835` hardcodes `truncated: False`). First attempt: construct an honest signed fixture that genuinely derives INCOMPLETE (read `verify.py::_derive_state` to find which real bundle defect yields it — e.g. a missing required manifest section after signature verification). If after real investigation no honest construction exists, pin the state derivation AND the state→exit mapping at the closest honest seam (e.g. the derivation function + CLI mapping tested through the public `verify_bundle`/CLI layer with the minimal honest manipulation that reaches that branch), and DOCUMENT in your report why the honest fixture is unreachable — that finding is itself deliverable evidence (it may warrant a spec-doc note). No mocking of the unit under test; no weakening.

Acceptance criteria (measurable):
- [ ] `test_a_policy_rejected_bundle_exits_four`, `test_an_incomplete_bundle_exits_five`, `test_an_unknown_outcome_bundle_exits_six` exist and pass, asserting the CLI exit code through the real attest door.
- [ ] `test_a_drifted_head_fails_the_consistency_check` exists and passes (drifted head/manifest vs diff section → consistency failure → INVALID path).
- [ ] Hostile: path-traversal (hex-name regex bypass attempt), symlink escape, duplicate-field, oversized-payload tests exist and pass — hostile input is REJECTED/contained, not swallowed.
- [ ] `test_the_verifier_recomputes_the_policy_digest` exists and fails against the current `verify_record` (prove fail-before), then PASSES after your small code change to `verify_record` (recompute `policy_digest` from the recorded policy_config canonical JSON and fail the record when it does not match — follow the existing `_MODE_GRANTS`/policy_digest stamping pattern at `record.py:145-155,602-603`; the verify path must never execute content).
- [ ] `docs/interfaces/attested-bundle-spec.md` gains the exit-code table the code cites (0/1/3/4/5/6 with the six states, per `EXIT_BY_STATE`), inserted consistent with the doc's structure; every pre-existing `path:line` citation in that doc still true.
- [ ] `docs/modules/eval.md` created (module doc for `src/paa/evals/`: adapters, tasks, scoring metrics incl. the 2 named-blocker metrics, runner, `paa eval` door). It enters the docssite corpus — `pytest tests/docssite -q` must pass scoped after your change.
- [ ] House style: newspaper-headline English test names, module docstring stating the pinned contract, `tmp_path` + monkeypatched `PAA_HOME` fixtures, `pytest.importorskip("cryptography")` where attest signing needs it.
- [ ] Scoped gate commands pass (§7). You may run ONLY scoped test files/subdirs — the full suite is orchestrator-only.

## 4. Ownership
WRITE-SET (may edit):
- `tests/attest/**` (new tests)
- `tests/recorder/**` (new tests)
- `src/paa/recorder/record.py` (ONLY the `verify_record` digest-recompute change — surgical)
- `docs/interfaces/attested-bundle-spec.md` (exit-code table only)
- `docs/modules/eval.md` (new)
- your report + one COMMS append
READ-ONLY: everything else. FORBIDDEN (hotspots / other waves): `src/paa/cli/main.py`, `src/paa/cli/attest.py` (if the exit mapping needs a change you believe is required, STOP and report ESCALATE — it should not), `src/paa/attest/verify.py` (same), `pyproject.toml`, `src/paa/evals/**` (W2 territory), `docs/plans/**`, other agents' files.
If `verify_record`'s fix genuinely requires a signature in `attest/` or a shared helper, do not edit it — post `NEED` in COMMS and report `DEFERRED-DEPENDENCY`.

## 5. Parallel siblings this wave
None — you are the sole implementer in Wave 1R. (T-000 ledger/mission reconciliation is the orchestrator's, docs-only, different files.)

## 6. Skip list and known traps
- The 10 pre-existing baseline failures listed in `00-mission.md` §Baseline are STALE (from 474d457). The refreshed baseline at `574ed36` is being captured by the orchestrator right now; if the full-suite baseline still shows `test_usage_is_exit_2` failing (click `mix_stderr`, environment-sensitive), it is a pre-existing environment finding owned by the orchestrator — do NOT touch it, do NOT "fix" it, note it if your scoped runs hit it.
- Do not re-run or "fix" anything in `tests/evals/` — W2 owns it.
- The spec doc is a versioned contract: additive table only, no schema-version bump, no rewrite of existing sections.
- `verify_record` must stay offline-verifying: never execute bundle/record content during verification (spec "must not" list).
- Traps from Wave 0R: `test_harnesses.py:45-47` pins `get_adapter("claude-code")` raising — that is W2's to change, leave it.

## 7. Environment and tests
Scoped commands (all with the repo venv, from repo root, on branch `evrt/w1r-reconcile-harden`):
- `.venv/bin/python -m pytest tests/attest -q`
- `.venv/bin/python -m pytest tests/recorder -q`
- `.venv/bin/python -m pytest tests/docssite -q` (after eval.md + spec table)
- `.venv/bin/python -m ruff check src/paa/recorder/record.py tests/attest tests/recorder` and `.venv/bin/python -m mypy src/paa/recorder/record.py` (scoped; the orchestrator runs the full gate)
- New tests ×2 runs to check determinism (no sleeps/shared state).
Do NOT: run the full suite, restart containers, bind ports, modify shared dev data, write outside your write-set.

## 8. Deliverables
- Report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-05-T-002R.md` — start it EARLY, append as you work; ORCH-DIGEST block first; answer the long-run test (Source/Load/Hostile/Operability/Reversal); include the fail-before/pass-after evidence for every new test (quote the actual command + result).
- Commits: on branch `evrt/w1r-reconcile-harden`; explicit paths only (`git add -- <paths>` then `git commit -m "<msg>" -- <paths>`); code commit(s) first, then your report as a separate docs-only commit; trailers:
  ```
  Task: T-002R
  Agent: W1-IMPL-01
  Wave: 1R
  Report: docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-05-T-002R.md
  ```
- COMMS.md: one `START` line at the beginning, ≤6 lines total (append-only, protocol header rules).
- Final message to orchestrator ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
- Stop conditions: same approach fails 3×; a needed edit is outside ownership; the plan contradicts the code; a destructive action seems needed → stop, report BLOCKED with full analysis.
