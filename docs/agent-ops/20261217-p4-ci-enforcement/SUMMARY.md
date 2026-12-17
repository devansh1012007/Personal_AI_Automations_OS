# SUMMARY — run 20261217-p4-ci-enforcement (Phase 4: CI enforcement hardening)

**Branch:** `ops/20261217-p4-ci-enforcement` · **BASE_SHA:** `195fdf1` · **Close-out:** merged as **PR #31** (merge commit `eac791f3`, 2026-12-17) after CI 16/16 green.

## What this run delivered

The adopted plan's Phase 4 (§6, P4-1..P4-4) is implemented, reviewed, improved and merged: **a PR author can no longer bypass the bundle gate by editing their own workflow file, and the verifier itself now binds a bundle to the commit it claims.**

| Plan item | Delivered | Commits |
|---|---|---|
| P4-1 `paa verify --expect-head` (A-009) | the verifier-side door: missing head / shape-invalid / mismatch each refuse by name (the vocabulary mirrors binding_check.py — one language, two doors); the composite action passes the option so BOTH doors bind; the default paa_pin moved v4.2.0 → the WS-1 digest `75de5d64…` (the stronger pin); backward-compatible by construction (absent option, no check row) | 75de5d6 |
| P4-2 the workflow_run pattern | `bundle-verify-required.yml`: the file always comes from the default branch; the delivery artifact consumed BY RUN ID; the verdict posted as the `bundle-verify (trusted)` check run on the PR head; the A-010 named-skip vocabulary travels (absent-honest → neutral; absent-broken or a refused verify → RED); fork deliveries carry the verdict in the job's own result; branch protection now requires the context (9 checks, added post-merge) | e6c0766 |
| P4-3 test the shape | trigger authenticity, no PR context in the trusted file, single default-branch checkout, run-id consumption, three named permission scopes, conclusion-mapping literals, upload gating, door wiring — plus the executed-script tests (`test_trusted_gate_steps.py`, 16 tests, stubbed curl) | e6c0766, ffd6a45 |
| P4-4 marketplace readiness | `docs/operations/2026-12-17-p4-marketplace-readiness.md`: the pre-publication gates each mapped to a pinned test, versioning mechanics, listing docs, the publication gate itself (G-B) | 30c7b70 |
| Track B boundary disposition | the 23 boundary MEDIUMs: 6 fixed with pinned test evidence (4 attest rows stale at the audit baseline — verified each; recursion wired by P2-3; recovery's restored step tracked), 17 open and carried as the P5-era queue under the plan's 15% cap — the zero-by-P4 target honestly not met | 30c7b70 |

## The review (REV-1: APPROVE-WITH-CHANGES, both majors fixed in-campaign)

MAJOR 1: the probe's `pipe | python3 <<heredoc` fed python's stdin twice — a present artifact would silently probe absent-honest in every real CI run (found by EXECUTING the script, the test_action_steps discipline extended to the workflow). Fixed: the index rides argv.
MAJOR 2: the posting mapped `artifact + skipped` (upstream failure, verify never ran) to a GREEN check — a red job posting a green required check. Fixed: success only on an explicit success outcome.
Both pinned by executed tests; the full matrix (probe branches, posting conclusions, job verdict) runs against a stubbed curl — no network, the scripts' own logic.

## Live evidence after merge

PR #32 (the next PR) exercised the trusted gate for real: its bundle-verify completed (bundle-less tree → the named skip, no artifact), the workflow_run event fired, the trusted gate probed (absent-honest), posted the `bundle-verify (trusted)` check run on the PR head with conclusion `neutral` and the title "named skip: no attested bundle delivered", job green. The REV-1 residual (does neutral satisfy branch protection?) resolves with that merge. The tamper drill (the plan's acceptance line 2) is the drill PR that follows: a PR that carries a wrong-head bundle AND edits bundle-verify.yml — the trusted gate grades the artifact from the DEFAULT-BRANCH file, red stands.

## Local gate (final, on the merged branch)

ruff clean · mypy strict clean (269 files) · full suite green (7,560 passed / 248 skipped / 1 xfailed / 0 failed — the 246+ skips are the documented no-service-container session; CI's gate (all) is the authority) · `status --check` green (regen committed) · conventions 76/76 pre-merge (the P3 PR re-anchored the verify.py citations the merge shifted) · docs lock green.

## Disclosed

- The workflow_run file gates from the FIRST PR after merge (the trigger's own bootstrap rule) — PR #32 is that PR, and its run is cited above.
- The trusted gate consumes the artifact the PR-side run uploaded; a PR that deletes its own upload step makes the delivery absent-honest (neutral) — the tree-side pull_request gate still names the tree's bundle in its own check; neither gate claims to verify what was not delivered (the A-010 stance, now in two files).
- false_blocks measurement (the P2 campaign's owed item) still waits for the P3 real run.
