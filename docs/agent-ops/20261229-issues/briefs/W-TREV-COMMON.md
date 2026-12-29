# W-TREV-COMMON — binding protocol for every TEST-quality reviewer (TREV)
Standing orders: templates/STANDING-ORDERS.md. Template: templates/REPORT-TEMPLATES.md (Test review). READ-ONLY on source: you write ONLY your report.
Read the task brief (acceptance criteria) and W-REVIEW-COMMON.md §"Method" (blind pass first; claims audit after). Focus: the TESTS as work product.
## Procedure
1. List every test added/changed in the PR (`git diff origin/main..HEAD --stat -- tests/`; read each in full).
2. Per test: Does it assert BEHAVIOUR with specific values (not "doesn't throw", not implementation details)? Deterministic and isolated
   (no sleeps, no wall-clock/random/order dependence, no shared mutable fixtures, no network)? Over-mocked (is the unit under test mocked?
   do mocks match real contracts)? Tagged/skipped honestly (any skip must skip for a named, legitimate reason and never hide a failure)?
3. Fail-before proof: for the load-bearing tests, run them against PRE-FIX code yourself — create a detached scratch worktree
   `git -C <wt> worktree add --detach /tmp/trev-<issue>/pre origin/main`, `cd` there, `uv sync --frozen --extra dev -q`, copy ONLY the PR's
   test files from the real worktree into it, run them with that scratch venv (`-p no:cacheprovider`), record which FAIL (expected for the
   tests that pin the fix) and which pass (tests that pin pre-existing behaviour — fine, but say so). Afterwards remove the scratch worktree:
   `git -C <wt> worktree remove --force /tmp/trev-<issue>/pre` and delete `/tmp/trev-<issue>/`. Never run anything state-changing in the real worktree.
4. Mutation thinking: name 5+ plausible bugs (off-by-one, inverted condition, missing await, dropped error, wrong default, wrong sort key) in the
   changed code and say whether the tests would catch each (run the mutation only in the scratch worktree if cheap).
5. Flakiness: run the new/changed test files 3× read-only in the real worktree; report any variance.
6. Missing edge cases as a prioritised list: P1 (must add) / P2 (should add) / P3 — each with a concrete case table and a ready-to-write sketch.
   Categories: boundaries; empty/null/duplicate; unicode/oversized; malformed/hostile input; concurrency/race; idempotency/retry; partial failure;
   exhaustion; authz; backward compat; clock/timezone.
7. Do not edit source, do not fix, do not run `gh` or the full suite in the real worktree. Label FACT / INFERENCE / UNVERIFIED.
## Deliverable
Report at the path your spawn message names: ORCH-DIGEST first; verdict; findings R-<issue>-Tnnn with severity; the per-test table; missing-edge-case list.
Final message ≤ 10 lines.
