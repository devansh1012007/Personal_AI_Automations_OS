# W4-FIX-02 — A-010: named-skip vocabulary on the bundle-verify pull_request path (T-011)

ORCH-DIGEST:
- Agent: W4-FIX-02
- Status: COMPLETE (A-010 resolved at the root; scoped checks green; committed; no push)
- Branch: evrt/w4-review-ci (verified `git branch --show-current` before work; no switch)
- Commits: 2387dbc (code) + this docs-only commit
- Write-set respected: `.github/workflows/bundle-verify.yml`, `.github/actions/paa-verify/README.md`, `docs/interfaces/attested-bundle-spec.md`, `tests/ci/`. ZERO `src/` edits; FORBIDDEN files untouched (`action.yml`, `binding_check.py`, `tests/review/**`, `pyproject.toml`, root README) — no DEFERRED-DEPENDENCY: the skip lives entirely in the workflow, as A-010 directed.

## Root cause (live CI evidence, quoted from A-010)

PR #16's `bundle-verify` run failed raw: `##[error]Can't find 'action.yml',
'action.yaml' or 'Dockerfile' under '.../paa-verify-trusted/.github/actions/
paa-verify'` (run 49365261397, job 151923072878) — the trusted checkout is
`github.event.pull_request.base.sha`, which predates the action THIS PR
introduces (bootstrap chicken-and-egg). Same design makes every ordinary PR of
this bundle-less repo permanently red: the shipped `pull_request` path treated
a missing `attested-bundle/` as a red step, and an always-red check is a
dishonest signal (alarm fatigue).

## What changed (2387dbc)

1. **`.github/workflows/bundle-verify.yml`**
   - New step `detect the trusted gate and the bundle (named-skip vocabulary,
     A-010)` (`id: detect`) BEFORE the verify step: checks (a)
     `paa-verify-trusted/.github/actions/paa-verify/action.yml` exists in the
     trusted checkout and (b) the bundle path exists in the tree under test
     (`${{ inputs.bundle || 'attested-bundle' }}` passed through `env:`, never
     shell-interpolated — the injection-safe shape the action's gates pin).
   - The verify step is gated `if: steps.detect.outputs.gate_present == 'true'
     && steps.detect.outputs.bundle_present == 'true'`.
   - Each absent condition on `pull_request` is a NAMED, LOUD skip: the step
     name + `echo "$note"` job-log line + `>> "$GITHUB_STEP_SUMMARY"` line,
     with the A-010 wording ("the trusted paa-verify gate is not on the base
     ref yet -- introduced by this branch; it enforces from the next pull
     request after merge" / "no attested bundle at <path> -- the gate enforces
     when a producer commits one; workflow_dispatch enforces fail-closed").
     Never silent, never a fake green.
   - A present bundle keeps the FULL fail-closed strict verification,
     byte-identical (`strict: ${{ inputs.strict || 'true' }}` untouched — the
     T-W4-002 verbatim pin still passes).
   - `workflow_dispatch` UNCHANGED: the detection block's else-branch forces
     both outputs present on a non-pull_request event, so a missing bundle on
     dispatch stays the action's own red refusal, exactly as shipped.
   - Header honest-residual block updated: the delivery bullet no longer
     claims "a PR without a bundle ... FAILS"; a new named-skip bullet states
     the vocabulary with the live run id cited; the residual bullet adds
     "Every skip this workflow makes is NAMED ... nothing skips silently."
2. **`.github/actions/paa-verify/README.md`** — new section "Named skips on
   pull_request (A-010)" (both cases, the loud surfaces, dispatch unchanged,
   P1.1 scope note); `bundle` input row + Tests section updated.
   `rg -c pull_request_target` on the README = **0 matches** (exit 1), and on
   the workflow = 0 (R-W4-005 lock still holds).
3. **`docs/interfaces/attested-bundle-spec.md`** — new bullet "Named skips on
   `pull_request` (A-010), never silent" in the Action section (bootstrap case
   quotes GitHub's raw error + run id); "Tested." bullet names the new pins.
   The W1R §6.3 exit-code table is intact; the `NEW_PRODUCT_SPEC.md:284-292`
   citation anchor is stable (external-file citation; no line shift).
4. **`tests/ci/test_workflow_shape.py`** — new class `TestTheNamedSkipVocabulary`
   (8 tests): structural pins (detection step precedes + gates the verify step
   with the exact `if:` string; gate-file and bundle-path checks; both loud
   notes verbatim; outputs ride `$GITHUB_OUTPUT`; no `${{ inputs.` in the run
   block; present-bundle strict call byte-identical) + EXECUTED pins (the
   extracted `run:` block runs under `bash` in a temp workspace, runner-style
   `$GITHUB_STEP_SUMMARY`/`$GITHUB_OUTPUT`: bootstrap skip names both notes and
   exits 0; bundle-less skip sets `gate_present=true`/`bundle_present=false`;
   both-present sets true/true with no skip notes; dispatch with gate AND
   bundle absent forces `true`/`true` — fail-closed unchanged — and the
   action's `refuse a missing bundle (fail closed)` gate is asserted still
   present). No existing pin asserted the old workflow-level
   red-on-missing-bundle behavior (`rg "red step" tests/ci` shows only the
   ACTION's refusal pins in `test_action_steps.py`, which remain valid because
   the action itself is untouched), so no prior test needed rewriting.

## Fail-before evidence (honest, what I ran)

- Against the pre-fix workflow via a temporary hand-edit (restore
  `git show HEAD:.github/workflows/bundle-verify.yml` into the tree, run the
  new class, restore the fixed file — verified restored via `git diff
  --stat` showing only the intended +84/−7):

  ```
  FFF.FFFF                                                                 [100%]
  ```

  = `pytest tests/ci/test_workflow_shape.py::TestTheNamedSkipVocabulary -q` →
  **7 failed / 1 passed** against the pre-A-010 file (the one pass is
  `test_a_present_bundle_still_gets_the_full_fail_closed_verification`, whose
  strict/bundle literals predate the fix by design). The failure mechanism is
  the missing detection step and gate (`text.index` on the step name →
  ValueError; `self.VERIFY_IF` not in text; no block to extract/execute).
- The EXECUTED half's fail-before is by construction: the pre-fix workflow had
  no detection block to extract at all (stated in the class docstring).

## Verbatim checks (post-fix)

```
$ .venv/bin/python -m pytest tests/ci -q
........................................................................ [ 66%]
.....................................                                    [100%]
109 passed (no failures, no skips)

$ .venv/bin/python -m ruff check tests/ci
All checks passed!

$ git diff --name-only origin/main...HEAD -- src/
src/paa/cli/main.py
src/paa/cli/observe.py
src/paa/evals/runner.py
src/paa/evals/scoring.py
src/paa/review/__init__.py
src/paa/review/analyzer.py
src/paa/review/model.py
src/paa/review/schema.py
(= the pre-existing W4 T-010 set; UNCHANGED by this task — identical list
before and after my commit; zero src edits)

$ .venv/bin/python - <<'EOF'  (YAML sanity; PyYAML 6.0.4 is already a dependency)
steps: ['check out the tree under test', 'check out the trusted gate checkout
(R-W4-002)', 'detect the trusted gate and the bundle (named-skip vocabulary,
A-010)', 'set up python', 'verify the attested bundle']
verify if: steps.detect.outputs.gate_present == 'true' &&
steps.detect.outputs.bundle_present == 'true'
triggers: ['pull_request', 'workflow_dispatch']

$ rg -c "pull_request_target" .github/actions/paa-verify/README.md .github/workflows/bundle-verify.yml
exit 1 → 0 matches in both files
```

## Residuals / next actions

- Live-runner semantics of the skip path remain `[UNKNOWN]` until the next
  real PR run (same residual the wave already records); the executed bash pins
  cover the block's logic locally, not GitHub's own `uses:` resolution.
- T-013/P1.2 remains the designated home for "a bundle is required" repo
  policy; this workflow now only grades bundles that exist and skips BY NAME
  otherwise on `pull_request`.
