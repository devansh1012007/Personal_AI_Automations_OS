## P4 — CI enforcement hardening (P4-1..P4-4): the bundle gate a PR author cannot bypass

Adopted plan: `docs/plans/2026-12-15-paa-next-phases.md` §6. Campaign dir: `docs/agent-ops/archive/20261217-p4-ci-enforcement/` (mission, work ledger, reports W0-INV / WS-1 / WS-2-3 / WS-4-TRACKB / REV-1, COMMS).

### What this PR delivers

- **P4-1 `paa verify --expect-head` (A-009, verifier side):** the verify door binds the signed diff head to a caller-supplied 40/64-hex sha; missing head / shape-invalid / mismatch each refuse by name (vocabulary mirrors the report-side binding — one language, two doors). Backward-compatible: absent option runs no check row. The composite action now passes `--expect-head` so BOTH doors bind, and the default `paa_pin` moves from the `v4.2.0` tag to this branch's WS-1 digest (`75de5d64…`, the stronger pin) because the tagged release predates the door. Fail-first: 6+4 tests RED at BASE (TypeError), green after.
- **P4-2 the trusted workflow_run gate:** `bundle-verify-required.yml` triggers on completion of the PR-side `bundle-verify` run; its file always comes from the default branch (the residual named in bundle-verify.yml's own header — a PR that edits the pull_request workflow can no longer bypass the gate — closes). Delivery: the PR-side run uploads the tree's bundle as the `attested-bundle` artifact (gated on the detection step's `bundle_present`, digest-pinned upload-artifact); the trusted gate consumes it BY RUN ID, verifies with the pinned paa + `expected_head = workflow_run.head_sha`, and posts the `bundle-verify (trusted)` check run on the PR head. Named-skip vocabulary travels: an honestly-absent bundle is a named neutral check; a broken delivery run or a refused verify is RED, never self-asserted green. Fork deliveries carry their verdict in the job itself (named).
- **P4-3 the shape lock grows:** trigger authenticity, no PR context in the trusted file, the single default-branch checkout, run-id consumption, the three named permission scopes (contents: read, actions: read, checks: write), conclusion-mapping literals, upload gating, door wiring — plus the executed-script tests (`tests/ci/test_trusted_gate_steps.py`: 16 tests with a stubbed curl driving the probe branches, the full posting matrix, the job-verdict step and the injection-clean payload).
- **P4-4 marketplace readiness checklist (not publication):** `docs/operations/2026-12-17-p4-marketplace-readiness.md` — security items each mapped to a pinned test, versioning mechanics, listing docs, and the publication gate itself (G-B).
- **Track B boundary disposition:** the 23 boundary-module MEDIUM rows dispositioned — 6 fixed with pinned test evidence (the 4 attest rows were stale at the audit baseline; recursion wired by P2-3; recovery's restored step tracked), 17 open and carried as the P5-era queue under the plan's 15% cap; the zero-by-P4 target honestly not met (`reports/WS-4-TRACKB.md`).
- **REV-1 (APPROVE-WITH-CHANGES, both majors fixed here):** the probe's pipe|heredoc fed python's stdin twice (a present artifact would silently probe absent-honest in every real run — found by EXECUTING the script); the posting mapped artifact+skipped to a green check. Both fixed with executed-test pins.

### Acceptance (the plan's lines)

- **"A bundle with a different head exits non-zero with a named reason"** — pinned at the unit, CLI and JSON seams (wrong head → exit 1, `head mismatch … produced on a different commit`).
- **"A test PR that edits the workflow file still fails the required check"** — the tamper drill runs post-merge (the trusted file only exists on the default branch after this merge; recorded in the mission's wave plan), with the branch-protection context added in the same step.
- **"Existing CI jobs stay green on all three shapes"** — this PR's own CI is the evidence.

### Local gate

ruff clean · mypy strict clean (269 files) · full suite green · `status --check` green (regen committed) · conventions 76/76 · docs lock green. Full-suite numbers in the campaign SUMMARY (with the chunked-run caveat for server-gated skips; CI's gate (all) is the authority).

### Disclosed

- The workflow_run file takes effect for the NEXT PR after merge (the trigger's own bootstrap rule, named in its header).
- Whether a `neutral` check-run conclusion satisfies branch protection is a GitHub behavior verified live in the post-merge drill (fallback recorded: post `skipped`/`success` with the named-skip title).
- The P3 sequencing deviation (P4 before the P3 real run) is stated in the mission: P3 is operator-gated on a model key; every P4 acceptance item is independently testable without it.
