# P4-4: the paa-verify GitHub Action — marketplace readiness checklist

Status: **readiness documented, publication deferred** (the plan's own rule:
publish only after P6 shows demand). This file exists so that when the gate
passes, publication is a checklist walk, not a scramble.

The artifact under review: `.github/actions/paa-verify/` — the composite
action that verifies an attested change bundle with a pinned paa release and
binds it to the CI event's commit.

## 1. Security review of the action (the pre-publication gates)

Every item below must be true the day the action is published. Each maps to
a mechanism that exists today and a test that pins it:

- [x] **No fork-PR trust grant.** No `pull_request_target` trigger anywhere
  in either workflow; the shape test refuses the token. Consumers get the
  same refusal when they copy the workflows. (tests/ci/test_workflow_shape.py,
  `test_no_pull_request_target_anywhere`)
- [x] **The verifier is never the code under test.** A pinned paa release
  (tag or 40-hex digest) is installed; `main` is not installable through the
  input. The digest default is the stronger pin (P4-1 moved it there).
  (resolve step + `test_the_paa_pin_default_is_an_immutable_pin_not_a_mutable_ref`)
- [x] **The verdict machinery is not PR-authored.** The pull_request path
  runs the composite action out of a second checkout of the base-ref tip;
  the workflow_run path runs this file's own default-branch checkout. Both
  named, both shape-pinned. (R-W4-002 countermeasure; `TestTheTrustedGate`
  classes)
- [x] **Empty trust material refuses.** A fork PR with no secrets gets a
  named red "trust material unavailable" step, never a self-asserted green.
  (action step 1 + `test_action_steps.py`)
- [x] **Least privilege.** `contents: read` on the pull_request gate;
  `contents: read, actions: read, checks: write` on the trusted gate, each
  capability named. No pull-requests/issues scopes; the gate posts verdicts,
  never comments. (shape tests)
- [x] **Every third-party action digest-pinned.** checkout, setup-python,
  upload/download-artifact. (shape tests)
- [x] **Commit binding cannot be skipped.** Both doors bind: the
  verifier-side `paa verify --expect-head` (P4-1) and the report-side
  binding_check. (P4-1 tests + `test_the_action_passes_the_expect_head_door`)
- [x] **Fail-closed verdict vocabulary.** Every skip is named (A-010);
  strict mode reds exit 3; a broken delivery reds, an honestly-absent bundle
  is a named neutral skip. (shape tests + the probe step)
- [ ] **A security review pass by someone who did not write the action**
  (P3-5's reviewer discipline applied to the action itself; scheduled with
  the P6 pilot's security-minded design partner).
- [ ] **Secret scanning of the action's own repo surface** — verified by
  the repo's own secret hygiene today; re-run against the published tag.

## 2. Versioning (the publication mechanics)

- **Semver the action** (`v0.y.z` until the interface is trusted): the
  inputs (`bundle`, `signer_public_key_b64`, `expected_head`, `paa_pin`,
  `strict`) are the public interface; additions minor, removals/remames
  major. The `v1` major tag moves only after two pilot teams verify bundles
  with it without a workaround (G-B evidence).
- **The default `paa_pin` is a moving-target decision**: the digest default
  advances with each paa release that the action depends on, recorded in the
  action README's changelog line. A consumer pinning the action by digest is
  immune; a consumer using the moving `v0` tag accepts that advance.
- **Release hygiene**: each published action version names the pinned paa
  door it requires (e.g. "--expect-head exists from <digest>"), so a
  consumer's failure mode is a named version incompatibility, not a silent
  behavior change.

## 3. Docs the listing requires

- [ ] The action README's "Trust boundary (stated honestly)" section is
  the listing's front page: the fork model, the tag-vs-digest tradeoff, the
  bootstrap windows, and the neutral-skip vocabulary all stated in the
  listing body, not only the repo.
- [ ] A minimal consumer walkthrough (commit a bundle, copy the two
  workflows, set `ATTEST_SIGNER_PUBLIC_KEY_B64`, merge a bundle-less PR,
  watch the named skip) — one screen, one command sequence.
- [ ] The §6.3 exit contract table (VERIFIED 0 … UNKNOWN_OUTCOME 6) in the
  listing body: CI integrators read exit codes before prose.
- [ ] A `CHANGELOG.md` for the action seeded at v0.1.0 when published.

## 4. The publication gate itself

Publication happens only when **G-B passes** (the plan's Phase 6: at least
two teams used the evidence workflow repeatedly and at least one is willing
to pay). Until then the action is this repository's own gate, exercised by
every PR in this repo — which is itself the hardening evidence the
checklist above cites. If G-B fails, this checklist retires with the plan's
kill decision, and the action stays an internal gate.
