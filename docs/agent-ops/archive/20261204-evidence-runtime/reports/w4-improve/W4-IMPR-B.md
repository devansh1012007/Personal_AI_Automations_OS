<!-- ORCH-DIGEST:START -->
agent: W4-IMPR-B | task: T-011 | scope: wave 4a improvement pass on the T-011 lane findings (R-W4-002 + the action-README `pull_request_target` claims-audit item, T-W4-002, T-W4-003, plus the two P1 TREV sketches for this lane) | status: COMPLETE
findings: FIXED 3 (R-W4-002, T-W4-002, T-W4-003) | REJECTED 0 | DEFERRED 0 | also-fixed: R-W4-005's verbatim-token README item (assigned inside R-W4-002)
commits: 0d5e4ba (trusted-checkout gates + honest boundary text, R-W4-002/R-W4-005), 228e629 (strict-default call-level pins, T-W4-002), ebd29f8 (real-door binding tests, T-W4-003) | report_commit: see git log (docs-only, names the code SHAs)
files_changed: 7 (.github/workflows/bundle-verify.yml, .github/actions/paa-verify/action.yml, .github/actions/paa-verify/README.md, docs/interfaces/attested-bundle-spec.md, tests/ci/test_workflow_shape.py, tests/ci/test_binding_check.py, tests/ci/conftest.py NEW) + this report
contracts_changed: none (ORCH A-009 report-side binding preserved verbatim; zero src edits — `git diff --name-only origin/main...HEAD -- src/` before this wave's work: 6 files, after: the same 6)
tests_added: 8 (TestTheTrustedGate ×3 true fail-before [RAN: 3 failed against the pre-fix workflow]; TestTheStrictDefaultIsFailClosed ×3, mutation-proven [RAN: each pinned default flipped → named test failed → reverted]; TestTheRealDoorContract ×2 real-door integration, no mocks) | scope: tests/ci 92 → 100 collected, `100 passed in 1.42s`
per_finding: R-W4-002 FIXED (gates now run from a trusted base-ref checkout; overclaim corrected in action.yml/README/spec doc; honest residual named: workflow file itself stays PR-authored on pull_request); T-W4-002 FIXED (three yaml lines pinned: uses-fallback, dispatch input default, action input default); T-W4-003 FIXED (the full round-trip the brief allowed deferring was achieved cheaply — real `paa verify --json` payload bound by the real script); README `pull_request_target` FIXED (reword + forbidden-token lint extended to the action README)
ownership_violations: none (per-commit --stat audited; sibling IMPR-A's parallel commits untouched)
out_of_scope_findings: T-W4-001 (review stage, sibling lane), T-W4-004/T-W4-005/T-W4-006/T-W4-007 (tests/ci MINOR/NIT classes not assigned to this lane; the P2 sketches stay with their owners), R-W4-003 (touches binding_check.py but is not this lane's finding — its `ValueError`-alongside-`Refusal` catch is left for its owner)
confidence: high for everything runnable here ([RAN] evidence for every behavior pin); one honest residual: the GitHub-runner resolution semantics behind the trusted checkout are documentation-verified, not runner-executed — first real run is the remaining check [UNKNOWN: live-runner]
<!-- ORCH-DIGEST:END -->

# Improvement report — W4-IMPR-B (T-011, wave 4a, campaign 20261204-evidence-runtime)

Improvement agent for the T-011 lane (the fail-closed GitHub Action). Branch
`evrt/w4-review-ci` verified before every commit (`git branch --show-current`).
Inputs read in order: `reports/w4-review/W4-REV-01.md` (R-W4-002 + the README
token item), `reports/w4-review/W4-TREV-01.md` (T-W4-002, T-W4-003 + §7
sketches), `briefs/W4-IMPL-02.md` (original acceptance; ORCH A-009
report-side binding — still binding, zero src edits), then the code
(`action.yml`, `binding_check.py`, action `README.md`, `bundle-verify.yml`,
`tests/ci/`, `docs/interfaces/attested-bundle-spec.md`).

Baseline before any edit [RAN]: `pytest tests/ci -q` → 92 passed (twice in the
TREV review, once here); `ruff check tests/ci` clean;
`git diff --name-only origin/main...HEAD -- src/` → 6 files (T-010's review
stage — the sibling lane's legitimate work; my lane must add none).

## 1. The GitHub-semantics facts this fix relies on

R-W4-002's fix changes *where the gate code is loaded from*, which only works
if the platform resolution semantics are stated and sourced. Four facts, each
marked with how it was verified — no claim here is runner-executed; this
sandbox cannot run GitHub runners, and saying so is part of the fix:

1. **On `pull_request`, the workflow file itself is PR-authored.** GitHub
   runs the workflow definition from the PR's merge ref (head merged into
   base); `GITHUB_SHA` is the last merge commit on that ref. Source:
   GitHub Docs, *Events that trigger workflows* → `pull_request`
   (docs.github.com/actions/using-workflows/events-that-trigger-workflows#pull_request).
   [DOC-VERIFIED — page fact; corroborated by the finding's own evidence.]
   Consequence stated honestly: no change *inside* the workflow can make the
   workflow file trusted on that trigger — only the action-code vector is
   closable from here; the rest is labelling + designated follow-ups
   (`workflow_run` / merge queue, required approvals).
2. **A local `uses: ./path` action is resolved against the job workspace at
   runtime.** The runner combines the relative path with `GITHUB_WORKSPACE`;
   the workflow-syntax docs define local action paths as relative paths
   starting with `./` (docs.github.com/actions/reference/workflows-and-actions/workflow-syntax,
   `jobs.<job_id>.steps.uses`). [DOC-VERIFIED.] Consequence: a *second*
   checkout placed under the workspace is addressable —
   `uses: ./paa-verify-trusted/.github/actions/paa-verify` runs the trusted
   ref's `action.yml`/`binding_check.py`, not the merge ref's.
3. **`actions/checkout` `path:` places a checkout in a workspace
   subdirectory** (its README: "Repository path … relative to
   `$GITHUB_WORKSPACE`"; the "Checking out multiple repositories" example).
   [DOC-VERIFIED.] Together with (2) this is the trusted-checkout pattern.
4. **`github.event.pull_request.base.sha` is the event-time tip of the
   target branch** — a commit in the base repository's history, authored and
   pushed only by base-repo writers; a PR author cannot rewrite it (they can
   only *choose* which base branch to target, and the content at that sha is
   still base-repo history). Source: GitHub webhook payload docs,
   `pull_request.base.sha`. [DOC-VERIFIED.] On `workflow_dispatch` the
   fallback `github.sha` is the operator-dispatched commit.

Supporting facts already pinned by the wave and left intact: fork PRs get no
secrets on `pull_request` (docs: *Security hardening for GitHub Actions*),
and same-repo PRs DO get secrets — which now ride into trusted action code
only (workflow header note).

**Honest residual, stated in every edited doc** (`bundle-verify.yml` header,
`action.yml` header, action README "Trust boundary" section, interface spec):
on `pull_request` the workflow *file* is still PR-authored, so a PR that edits
this workflow bypasses every gate — the mode is **enforcement-grade against
bundle tampering** (the verdict machinery now runs trusted code) and
**advisory against workflow tampering**; `workflow_dispatch` is
enforcement-grade end to end. The old claim — "a PR must never run its own
code as the verifier" / "a pull request must not run its own checkout as the
verifier" — is gone everywhere; it overclaimed exactly what R-W4-002 named.

## 2. Finding-by-finding disposition

| Finding | Sev | Disposition | What was done (with evidence) | Commit |
|---|---|---|---|---|
| **R-W4-002** (gates are PR-authored on `pull_request`; overclaiming text) | MAJOR | **FIXED** (root, within the composite-action design) | `bundle-verify.yml` now has a second, digest-pinned checkout: `ref: ${{ github.event.pull_request.base.sha \|\| github.sha }}` into `paa-verify-trusted/` (fetch-depth 0 so the sha is reachable, persist-credentials false), and the verify step runs `uses: ./paa-verify-trusted/.github/actions/paa-verify` — the PR-authored action copy never executes (facts §1.2–1.4). The PR's bundle stays the artifact under test (relative bundle paths resolve against the workspace root = the PR tree). The overclaim is corrected in `action.yml` (header rewritten: pinned package is not the code under test; the verdict machinery is trusted *by the caller's checkout*, residual named), the action README (new "Trust boundary (stated honestly)" section), and `docs/interfaces/attested-bundle-spec.md` (the "must not run its own checkout" sentence replaced with the enforcement/advisory split). Designated follow-ups kept visible: `workflow_run`/merge-queue trusted-ref pattern; verifier-side `paa verify --expect-head` (A-009). | 0d5e4ba |
| **R-W4-005 item** (verbatim `pull_request_target` in the action README, claims-audit #19) | MINOR | **FIXED** | README reworded ("no privileged-fork trigger"); `TestNoMergeOrDeployCapability`'s forbidden-token loop extended to the action README so the raw orchestrator guard class is also repo-tested. `rg -n "pull_request_target" .github/` → 0 hits [RAN, exit 1]. | 0d5e4ba |
| **T-W4-002** (fail-closed strict default unpinned at the workflow/action call level) | MAJOR | **FIXED** (3 call-level pins) | New `TestTheStrictDefaultIsFailClosed` pins: (1) the workflow's `strict: ${{ inputs.strict \|\| 'true' }}` verbatim + `\|\| 'false'` absent, (2) the `workflow_dispatch` input `default: "true"`, (3) the action's `strict` input `default: "true"` (regex mirrors the shipped `paa_pin` default pin). Mutation-proven both directions [RAN §3.2]. | 228e629 |
| **T-W4-003** (binding_check fed only hand-shaped fixtures; real item-2 contract unpinned) | MAJOR | **FIXED** (full round-trip; the DEFER option was not needed) | `tests/ci/conftest.py` (new) carries the `tests/review` fixture chain with *explicit* (non-autouse) isolation so the pre-existing file/subprocess units gain no hidden env dependency. `TestTheRealDoorContract` runs the **real** `paa verify --json` door (typer CliRunner, `--trust <key file>`) over a **real** bundle (`build_bundle`, real Ed25519 + git), writes the door's real stdout to a file, and feeds it to the **real** `binding_check.py` → binds, exit 0. Second test pins the real item-2 value shape (`<workspace> · head <sha> · N commits`, `signed`, present) against the loader's own `_HEAD_RE` extraction. Nothing mocked: producer = real CLI door, payload = real bytes, consumer = the repo-path script. | ebd29f8 |
| **TREV §7 P1 sketches** (`test_the_strict_default_is_fail_closed_in_both_files`, `test_the_real_verify_door_output_binds`) | P1 | **ADDED** | Both sketches landed as real tests in `tests/ci/` (the strict sketch grew one extra pin for the dispatch-input default; the real-door sketch grew one shape pin for the real item-2 value). | 228e629, ebd29f8 |

Not done, on purpose: the P2/P3 `tests/ci` sketches (non-UTF-8 report,
missing-required-field loop, traversal-test reshape) — they belong to
T-W4-005/T-W4-006/T-W4-007, which are not this lane's findings. No
gold-plating inside the window.

## 3. Fail-before evidence (all [RAN]; mechanisms stated, nothing claimed without a run)

1. **Trusted-gate pins (R-W4-002) — true fail-before.** The tests were added
   and run against the shipped pre-fix workflow BEFORE any workflow edit:

   ```
   $ .venv/bin/python -m pytest "tests/ci/test_workflow_shape.py::TestTheTrustedGate" -q
   FAILED tests/ci/test_workflow_shape.py::TestTheTrustedGate::test_the_verifier_action_runs_from_the_trusted_checkout
   FAILED tests/ci/test_workflow_shape.py::TestTheTrustedGate::test_the_trusted_checkout_is_a_second_pinned_checkout_of_the_base_ref
   FAILED tests/ci/test_workflow_shape.py::TestTheTrustedGate::test_the_trusted_checkout_holds_the_real_action_files
   3 failed, …
   ```

   Mechanism: the pre-fix workflow ran `uses: ./.github/actions/paa-verify`
   (the merge-ref copy) and had no trusted checkout step — both the positive
   and the negative trusted-checkout assertions fail on it. After the fix the
   same tests pass, and the merged-ref `uses:` is asserted ABSENT so a revert
   re-fails the lock.

2. **Strict-default pins (T-W4-002) — mutation demonstration.** The files
   already carry honest defaults (the pins pass immediately), so the
   failure mechanism is the TREV mutation #2, executed and reverted:
   - Workflow fallback flipped to `'false'`:
     ```
     $ sed -i "s|strict: \${{ inputs.strict || 'true' }}|…'false'…|" .github/workflows/bundle-verify.yml
     $ rg -n "strict: " .github/workflows/bundle-verify.yml | tail -1
     163:          strict: ${{ inputs.strict || 'false' }}
     $ pytest …::test_the_strict_fallback_is_fail_closed_at_the_uses_call -q
     FAILED …test_the_strict_fallback_is_fail_closed_at_the_uses_call
     $ git checkout -- .github/workflows/bundle-verify.yml   # RESTORED
     ```
   - Action input default flipped to `"false"`:
     ```
     $ pytest …::test_the_action_strict_input_defaults_to_true -q
     FAILED …test_the_action_strict_input_defaults_to_true
     $ git checkout -- .github/actions/paa-verify/action.yml # RESTORED
     ```
   After both reverts: `default: "true"` verified present in both files
   [RAN], class green again.

3. **Real-door seam (T-W4-003) — honest new-file statement.** The seam was
   unpinned: no repo test read a real door payload before `ebd29f8` (the
   hand fixture's `"ws · head {head} · 2 commits"` shape is asserted in
   `test_binding_check.py`'s own `_report`, never against the producer).
   There is no pre-fix run to show; the mechanism that makes the pin
   load-bearing is stated in the class docstring and is real: the test
   asserts the producer's actual item-2 bytes against the consumer's
   extraction regex, so a rendering drift fails it while every mirror stays
   green. The failure direction was cross-checked without touching `src/`
   [RAN, /tmp demo over a freshly built real bundle]: the real payload with
   the item-2 sha truncated to 7 chars is refused by name —

   ```
   real item2: /tmp/…/ws · head 285d668d8c5e421909e9a43e2960c6c7bc45a945 · 0 commits …
   check refused: no full commit sha in item 2's diff identity (value='/tmp/…/ws · head 285d668 · 0 commits')
   exit: 1
   ```

   — exactly the producer-drift refusal the new pin now guards against.

## 4. What changed, per file

- `.github/workflows/bundle-verify.yml` — honest trust-boundary header (who
  runs the gates; the residual named where it lives); second trusted
  checkout; `uses:` retargeted to the trusted checkout; strict fallback kept
  verbatim `|| 'true'` and labelled as the pinned default. Same digest pins
  for both checkout invocations; permissions/concurrency/secrets/head wiring
  unchanged.
- `.github/actions/paa-verify/action.yml` — header bullet 1 rewritten: the
  *pinned package* is not the code under test (install pin unchanged), and
  the verdict machinery is trusted by the caller's trusted checkout; residual
  named. No step, input, or output changes — the run blocks the action-steps
  tests execute are byte-identical.
- `.github/actions/paa-verify/README.md` — "Trust boundary (stated
  honestly)" section (dispatch vs pull_request modes, enforcement vs
  advisory); verbatim `pull_request_target` token removed from the Tests
  paragraph; test inventory updated.
- `docs/interfaces/attested-bundle-spec.md` — the "Pinned verifier" bullet's
  overclaiming sentence replaced with the caller-checkout construction and
  the enforcement/advisory split. All existing citations untouched; **no new
  path:line citations added**; the edit sits below every live line-numbered
  citation target into this doc, and `docs/modules/` cites it without line
  numbers. `tests/conventions` NOT run (slow import-sweep ~3m20s; the brief
  permits skipping when citations are stable — they are, by the two checks
  above; noted as not-run).
- `tests/ci/test_workflow_shape.py` — `TestTheTrustedGate` (3),
  `TestTheStrictDefaultIsFailClosed` (3), `ACTION_README` added to the
  forbidden-token loop, the local-action `uses:` pin retargeted, module
  docstring's fail-before paragraph updated (it now names the trusted-gate
  class as a true fail-before).
- `tests/ci/conftest.py` (NEW) — fixture chain for real-bundle tests,
  isolation explicit (non-autouse) with the reason stated.
- `tests/ci/test_binding_check.py` — `TestTheRealDoorContract` (2).

## 5. Acceptance (verbatim)

```
$ .venv/bin/python -m pytest tests/ci -q
........................................................................ [ 72%]
............................                                             [100%]
100 passed in 1.42s

$ .venv/bin/python -m pytest tests/ci --collect-only -q   (tail)
tests/ci/test_workflow_shape.py: 25
→ 100 collected (92 shipped + 3 trusted-gate + 3 strict pins + 2 real-door)

$ .venv/bin/python -m ruff check tests/ci
All checks passed!

$ git diff --name-only origin/main...HEAD -- src/
src/paa/cli/main.py
src/paa/cli/observe.py
src/paa/review/__init__.py
src/paa/review/analyzer.py
src/paa/review/model.py
src/paa/review/schema.py
→ 6 files, exactly the pre-wave T-010 set; zero added by this lane (A-009 holds)

$ rg -n "pull_request_target" .github/   → no matches (exit 1)
```

Full suite FORBIDDEN per brief — not run. `tests/conventions` not run (see
§4). Sibling IMPR-A landed `27aed5d`/`f6e7809` on this branch mid-window;
their `src/paa/review` files are the same 6-file set (their lane), untouched
by me, and `tests/ci` is green on top of their tree.

## 6. Long-run test (brief §7 questions, answered for the improved surface)

- **Source / Load:** unchanged machinery — the report loader keeps its 1 MiB
  bound and the action's subprocess shape; the trusted checkout adds one
  full-history fetch (bounded by `fetch-depth: 0` on a second checkout only).
- **Hostile input:** the improved surface *is* the hostile-input answer — a
  PR-authored `action.yml`/`binding_check.py` (the strongest artifact an
  adversary ships) is no longer the code that judges the PR's evidence;
  the loader's own refusal classes are unchanged and now also proven against
  real door bytes.
- **Operability:** a red step still prints its named refusal line; the new
  workflow comments name which checkout each step runs from, so the first
  human debugging a red trusted-checkout step reads the reason in place.
- **Reversal:** deleting the trusted checkout step (or retargeting `uses:`
  to the merge-ref root) fails `TestTheTrustedGate` (3 tests); flipping any
  strict default fails `TestTheStrictDefaultIsFailClosed`; drifting the
  producer's item-2 rendering fails `TestTheRealDoorContract`; restoring the
  README token fails the extended forbidden-token loop.

## 7. What I could not verify here

- Live-runner execution of the trusted-checkout resolution (§1.2/1.3) —
  documentation-verified only; the first real `pull_request`/dispatch run on
  GitHub is the remaining check. If the runner were ever to resolve local
  action paths against something other than the job workspace, the failure
  mode is loud (a missing `action.yml` at the referenced path), not silent.
- `github.event.pull_request.base.sha` reachability on a fork with
  `fetch-depth: 0` — the sha is a base-branch tip (ref-reachable), the
  documented case for full-history fetch; not runner-executed here.
