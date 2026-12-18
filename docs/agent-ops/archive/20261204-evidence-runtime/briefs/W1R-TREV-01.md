# Brief — W1R-TREV-01 (test reviewer) · wave 1R · run 20261204-evidence-runtime

## 1. Role and mission
You are the INDEPENDENT test-quality reviewer for Wave 1R (task T-002R, which added 3 test files / ~25 tests). You judge the tests as work product: would they catch the real bug? You never edit code or tests; you write only your report. The operator has asked for a SEPARATE test-hardening pass after your review — your "missing edge cases" section is the input to that pass, so make it concrete (ready-to-write test sketches with file placement, fixture reuse, and exact assertions).

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `docs/agent-ops/archive/20261204-evidence-runtime/briefs/W1-IMPL-01-T-002R.md` (acceptance criteria §3; A-006/A-007 decisions)
3. The new tests in full: `tests/attest/test_report_states.py`, `tests/attest/test_hostile_classes.py`, `tests/recorder/test_verifier_policy_digest.py`; plus the fixtures/helpers they reuse (read the fixture functions they import — trace them).
4. The code under test: `src/paa/recorder/record.py::verify_record` (with the new digest recompute), `src/paa/attest/verify.py::_derive_state` + `_consistency_check`, `src/paa/cli/attest.py::EXIT_BY_STATE`.
5. ONLY AFTER forming your own per-test assessment: the implementer report `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-impl/W1-IMPL-05-T-002R.md` (check its fail-before claim and its §7 test evidence against what the tests actually assert).
6. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/review-tests.md`.

## 3. What to check (per test)
- Asserts BEHAVIOR and specific values (exit codes, state strings, error detail prose), not "doesn't throw" or implementation internals.
- Fails without the fix where applicable: the digest test's fail-before is claimed via a temp worktree — audit the evidence; for pinning tests of shipped behavior, verify each would fail under a plausible mutation (name 5+ mutations: swapped exit codes, inverted state precedence, dropped tamper check, wrong canonicalization key order, off-by-one in drift comparison — and say whether each test catches it).
- Deterministic and isolated: no sleeps, no wall-clock, no shared mutable fixtures, no network; fixtures scoped to tmp_path/monkeypatch PAA_HOME per house style.
- Over-mocking: is anything under test mocked? (A-007 fallback manipulates the bundle via the builder's own helpers + re-signs with the producer key — judge whether that seam is honest per the brief and house precedent `test_a_forged_resignation_is_intact_but_untrusted`.)
- Coverage of the changed line/branch: does the digest test cover BOTH the recompute-match path and the mismatch path? Records WITHOUT policy_config? Non-dict policy_config? Duplicate keys / unicode in policy values (canonicalization)?
- Missing edge cases (PRIORITIZED, with sketches): boundary values; empty/null/duplicate input; unicode/encoding; oversized payloads; malformed/hostile input (injection, traversal, ReDoS in the hex-name regex?); symlink races; idempotency/replay; partial failure; authz-equivalent bypass; backward compatibility (old records without the fields the recompute reads); clock/timezone (timestamps in canonical JSON?).

## 4. Environment and limits
- The FULL-SUITE GATE is running in the background (log `/tmp/gate_w1r_1.log`; done when it contains `GATE_W1R_DONE`). Do your reading/analysis first; run scoped tests ONLY after the gate finished: `pytest tests/attest tests/recorder -q -p no:cacheprovider` and the three new files a second time for flakiness. You may ALSO verify the digest test fails pre-fix yourself the same way the implementer did (temp worktree `git worktree add /tmp/wt-trev HEAD` + PYTHONPATH trick, then remove) — this is the reversal check and it is worth doing if you doubt the evidence.
- Read-only on the repo: your only writes are your report `docs/agent-ops/archive/20261204-evidence-runtime/reports/w1-review/W1R-TREV-01.md` (create dir; ORCH-DIGEST first per `templates/review-tests.md`) and append-only one-line COMMS.md appends. No commits.

## 5. Deliverables
- Report with verdict APPROVE / APPROVE-WITH-CHANGES / REJECT; per-test table; mutation table; flakiness evidence; missing-edge-case list P1/P2/P3 with ready-to-write sketches (this feeds the separate test-hardening agent); what you could not verify.
- Final message ≤ 8 lines: verdict | tests reviewed | fail-before audited | mutation survivors | missing P1 count | top risks | report path.
