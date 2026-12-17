# Mission — run 20261217-p4-ci-enforcement (Phase 4: CI enforcement hardening)

**Plan:** `docs/plans/2026-12-15-paa-next-phases.md` §6 (P4-1..P4-4) — this campaign executes Phase 4.
**Branch:** `ops/20261217-p4-ci-enforcement` · BASE_SHA `195fdf1` (= main at PR #29, the P2 close-out).
**Objective:** a team can rely on the bundle gate in CI without a PR author being able to bypass it.

## Sequencing deviation, stated honestly

The plan sequences P4 behind P3 ("P4 needs P3 evidence"). P3's real run is
operator-gated (no model key in this sandbox; the G1 403 history) — the same
parallel-run deviation the P2 campaign recorded. P4's own acceptance items
are all independently testable without a real run (below), so the engineering
proceeds now; the false_blocks measurement the P2 campaign owes remains
scheduled for the P3 run.

## Scope (work items)

- **P4-1 `paa verify --expect-head <hash>` (A-009, verifier side).** The verify
  door takes the expected commit sha and refuses by name when the bundle's
  signed diff head does not carry it (missing head, shape-invalid expectation,
  or mismatch — each a named failed check). Backward-compatible: absent
  option, no check row. The composite action passes the option, so the door
  and the report-side binding (binding_check.py) agree by construction.
- **P4-2 workflow_run pattern.** A trusted-context workflow
  (`bundle-verify-required.yml`, file always from the default branch) triggers
  on completion of the PR-side `bundle-verify` run, downloads the PR's bundle
  artifact (added upload step in `bundle-verify.yml`, gated on the detection
  step's `bundle_present`), verifies with a pinned paa and
  `expected_head = workflow_run.head_sha`, and reports through a manually
  posted check run (`bundle-verify (trusted)`) on the PR head. Absent artifact
  is a named neutral skip (the A-010 vocabulary), a present-but-invalid
  bundle is a red check — never a self-asserted green.
- **P4-3 Test the shape.** `tests/ci/test_workflow_shape.py` extended with
  the trusted-gate assertions: the workflow_run trigger is the authenticity
  property; no `pull_request_target` anywhere (regression, kept); every
  third-party action digest-pinned; permissions least-privilege
  (contents: read, actions: read, checks: write); no checkout of untrusted
  refs in the trusted workflow; artifact consumed by run id; the upload step
  gated on the detection output.
- **P4-4 Marketplace readiness checklist (not publication).** A doc that
  states the pre-publication gates: security review of the action, versioning
  and docs; publish only after P6 shows demand.

## Acceptance (from the plan)

- A bundle with a different head exits non-zero with a named reason.
- A test PR that edits the workflow file still fails the required check
  (live drill after merge, before close-out).
- Existing CI jobs stay green on all three shapes.

## Wave plan

- Wave 0 (read-only investigation): DONE — recon report `reports/W0-INV.md`.
- Wave 1: WS-1 the verifier-side expect-head door (fail-first RED at BASE).
- Wave 2: WS-2 the trusted workflow_run gate + artifact upload + check-run
  posting; WS-3 the shape tests for both.
- Wave 3: WS-4 the marketplace readiness doc + Track B boundary-module
  MEDIUM sweep (capped, fix-on-touch first).
- Wave 4: independent review, full gate, PR, CI green, merge, branch-protection
  update, live tamper drill, close-out.

## Operator decisions (recorded, not made here)

- The required-check context `bundle-verify (trusted)` is added to branch
  protection only AFTER the workflow exists on main (else every open PR
  waits forever) — an orchestrator action on the operator's behalf, recorded
  in COMMS.
- The default `paa_pin` moves from the `v4.2.0` tag to this campaign's head
  digest (the stronger pin named in the action's own docs) because the pinned
  release does not carry the new `--expect-head` door.
