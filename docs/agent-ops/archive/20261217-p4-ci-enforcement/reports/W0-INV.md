# W0-INV — Phase 4 investigation (read-only, at BASE 195fdf1)

Date: 2026-12-17. Scope: the six surfaces P4-1..P4-4 name. All file:line
evidence read directly at BASE; nothing modified in this wave.

## 1. The verify door (P4-1)

- `src/paa/cli/attest.py:371` — `verify()` takes `--trust`, `--workspace`,
  `--json` only. No `--expect-head` exists. The exit contract
  (`EXIT_BY_STATE` at `src/paa/cli/attest.py:53`) maps VERIFIED→0,
  VERIFIED_WITH_WARNINGS→3, INVALID→1, POLICY_REJECTED→4, INCOMPLETE→5,
  UNKNOWN_OUTCOME→6.
- `src/paa/attest/verify.py:508` — `verify_bundle(bundle_dir, *, trust_key,
  workspace)`. The diff section's git head is already parsed inside:
  `_consistency_check` reads `diff.git.head` (`src/paa/attest/verify.py:375`)
  and compares it to embedded observe bundles' `head_after`. The signed
  identity the new door needs is therefore already in `parsed_sections` —
  the check is additive, no new parsing.
- `src/paa/attest/bundle.py:428` — the builder writes `"head": head.strip()`
  into the diff section (git unavailable → `available: false`, head absent).
- The report-side binding lives in `.github/actions/paa-verify/binding_check.py:340`
  (`cmd_check`): refusal vocabulary for a missing expected head, a
  shape-invalid head (`_FULL_SHA_RE` = 40/64-hex, line 110), no sha in item
  2, ambiguous identity, and the mismatch line
  "head mismatch: bundle head X != expected Y -- the bundle was produced on a
  different commit than the CI event". The verifier-side door should mirror
  this vocabulary exactly (one refusal language, two doors).
- `ok = all(c.ok for c in checks)` (`src/paa/attest/verify.py` end of
  verify_bundle) — a new failed `CheckResult` automatically drives ok=False
  → the §6.3 state machinery → non-zero exit. No exit-contract change.

## 2. The workflow trust boundary (P4-2)

- `.github/workflows/bundle-verify.yml` — `on: pull_request +
  workflow_dispatch` only; the header names the honest residual: on
  pull_request the workflow FILE is PR-authored (merge ref), so a PR that
  edits this file can bypass every gate; workflow_dispatch is enforcement
  grade end to end; "the designated follow-up for full trusted-ref
  enforcement on forks is the workflow_run / merge-queue pattern; verifier-
  side paa verify --expect-head stays recorded (A-009 follow-up)". P4 closes
  both named follow-ups.
- The trusted-checkout countermeasure (second checkout of
  `github.event.pull_request.base.sha` into `paa-verify-trusted/`, the verify
  step runs `uses: ./paa-verify-trusted/.github/actions/paa-verify`) already
  makes the verdict MACHINERY trusted on pull_request — the residual is only
  the workflow FILE itself.
- The detection step (`id: detect`) emits `gate_present` / `bundle_present`
  outputs and the A-010 named-skip vocabulary (loud, never silent) — the new
  trusted gate must preserve this vocabulary for bundle-less PRs (a check
  that is ALWAYS red is a dishonest signal).
- The composite action (`.github/actions/paa-verify/action.yml`) already
  takes an `expected_head` INPUT but only the report-side binding consumes it
  (action.yml's own §3 comment: "the verifier-side paa verify --expect-head
  option is the designated follow-up (backward-compatible when it lands)").
- `paa_pin` default `v4.2.0` (a tag) in both the workflow dispatch input
  and the action default; pins resolve as tag or 40-hex digest
  (`.github/actions/paa-verify/action.yml`, resolve step). The v4.2.0 release
  predates `--expect-head`, so wiring the door into the action REQUIRES moving
  the default pin to a digest that carries it — the action docs themselves
  name the digest as the stronger pin.
- Branch protection (API read at BASE): `strict: true`, 8 required contexts
  (gate minimal/dev/all, status --check, coverage floor 84, pip-audit,
  packaging, embed separation), admins enforced, no required reviews. The new
  `bundle-verify (trusted)` context joins only after the workflow is on main.
- Third-party actions currently digest-pinned in bundle-verify.yml:
  checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 (v7.0.1),
  setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 (v7.1.0). The
  workflow_run gate adds upload/download-artifact — must carry the same
  digest discipline (tests/ci pins it).

## 3. The shape tests (P4-3)

- `tests/ci/test_workflow_shape.py` (531 lines) already asserts: the two
  allowed triggers, no `pull_request_target` anywhere, quoted "on" key,
  contents: read declared, no wider permissions, no forbidden capability
  tokens, the `paa verify --json --trust` door, no record-verify door, every
  third-party action digest-pinned, digest house convention
  (`[0-9a-f]{40}`), the paa_pin default not a mutable ref, strict fail-closed
  wiring, the composite-action input set, binding script stdlib-only, the
  only-secret rule, expected_head wiring (`pull_request.head.sha || sha`),
  the trusted-checkout mechanics, the detection-step gating and the
  named-skip vocabulary (including tmp_path-simulated detection script
  tests). Plan-review F-012 (already reflected in the plan's P4-3 text): the
  four existing assertions stay as regression guards; the new properties
  target the workflow_run gate: trigger authenticity (file from the default
  branch), artifact provenance (run-id consumption), required-check
  reporting (the posted check run), least privilege for the new permission
  set (checks: write + actions: read are new capabilities the shape test must
  whitelist BY NAME).

## 4. Marketplace readiness (P4-4)

- No pre-publication checklist exists anywhere in docs/ — P4-4 is a new
  doc. The action's README (`​.github/actions/paa-verify/README.md`) already
  carries the trust-boundary section; the checklist extends it or lives in
  `docs/operations/`.

## 5. Track B (the boundary-module MEDIUM sweep target)

- The plan's §9 rule 2: "First the MEDIUMs in security-boundary modules:
  sandbox, policy, ledger, effects, attest, verify, recorder. Target: zero
  open MEDIUMs there by the end of P4." Ledger: `audit/` + the audit
  campaign's findings CSV (599 REMAINING = 210 MEDIUM + 389 LOW at plan
  baseline). Fix-on-touch applies to attest/verify rows this campaign touches;
  the rest of the sweep is capped per §9 and recorded honestly if not zero.

## 6. Feasibility notes for the drill (acceptance item 2)

- "A test PR that edits the workflow file still fails the required check":
  after merge, a drill branch edits `bundle-verify.yml` (delete the upload
  step) AND carries an invalid bundle; the trusted workflow (from main)
  still verifies the tree-bundle... no — the artifact IS the delivery; a
  deleted upload step yields a named neutral skip, not a red. The drill that
  exercises the red path: a PR that carries a bundle whose head is WRONG for
  the PR head (the P4-1 door refuses it in both gates) while ALSO editing
  `bundle-verify.yml` to try to suppress the pull_request-side gate. The
  trusted gate is file-from-main, so its verdict cannot be edited by the PR:
  red stands. Recorded as the drill design in the work ledger.

## 7. Fail-first plan (the honest RED at BASE)

- WS-1: `pytest tests/attest/test_verify.py -k expect_head` → collection
  error (option does not exist) / assertion failures at BASE. Run recorded
  in `reports/WS-1.md`.
- WS-2: `pytest tests/ci/test_workflow_shape.py -k trusted` → fails at BASE
  (no `bundle-verify-required.yml`, no upload step).
