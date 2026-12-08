# Remediation progress snapshot (2026-12-08)

Generated from `plan-data.json` (itself generated from the consolidated audit ledger).

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 1 | 210 |
| LOW | 389 | 0 | 389 |
| **Total** | **673** | **74** | **599** |

Branch state: main @ bb0be34 (post-pull), fix branch `audit/automated-fixes` @ 1338fb9
(38 commits: 36 fix/test + 2 docs), PR #5 open. Re-validation of 44 pull-affected
findings: 0 fixed upstream, 0 new CRITICAL/HIGH.


## P1 completion (2026-12-08)

All 33 remaining HIGH findings are fixed (12 workstreams, WS-H1..WS-H12,
one branch each, merged as merge commits preserving per-finding history;
ledger rows annotated FIXED-P1 with the fix commit). The full suite on
merged main: 5773 passed, 245 skipped, 0 failed; coverage 86% (floor 84
in CI). Wave 3 additionally cleared the 11 known pre-existing failures
(evidence chain x4, docs conventions x4 + docssite x2, TUI x1) that
surfaced after the upstream evidence-runtime merge and the audit-docs
corpus. Strict CI now gates every push: lint/type/tests x3 install
shapes, coverage floor, pip-audit, packaging (build + twine), README
status lock, embed-image parity. Deployment (deploy.yml) publishes the
docssite to GitHub Pages on main, and on v* tags: dist + SBOM + GitHub
Release, and GHCR images with pinned-tag parity assertions.


## Re-validation wave (2026-12-09, FX-01..FX-22)

A 22-agent parallel swarm re-audited every remaining HIGH finding of
WS-H1..WS-H12 (one agent per at most two files, briefs and reports kept
outside the tree) against the live tree. Result: the P1 fixes held —
32 of the 33 findings verified FIXED with red-on-baseline regression
proofs added; the swarm closed the residual gaps the re-audit surfaced:

- sandbox: residual Windows-only env keys stripped; `run_within` polls
  returncode (grandchild-inherited pipes can no longer stall it);
  WSL cd/unshare/timeout-kill locked with behavior tests.
- agents: bare `..` traversal candidate added (fail-closed); workspace
  plumbing and routing-context forwarding pinned by tests.
- marketplace: per-segment drive checks, NUL bytes and zip dir entries
  refused in staging; hash framing and pinning regressions added.
- models: empty combinator lists (`anyOf: []`) now agree with the gate.
- acp: the answer path is cancellation-proof (a cancel during a reply
  write can no longer eat the response).
- docssite: `_resolve_target` mirrors the markdown-link lock.
- runtime: `_version_scan_key` hardened (isdecimal guard, pre-release
  ordering, shadowed versions recorded); model-layer teardown is
  explicit and observable (`_close_model_layer`).
- tui: info panel maps heads to uuids; input reads on a daemon thread.

The one PARTIAL: `WorkspaceSnapshotter` has no implementation and
`runtime.py` still constructs `RecoveryEngine` without `snapshotter=` —
the recovery-side wiring is complete and tested; the producer side is
the recorded follow-up (FX-12 #2).

Follow-up commits on `audit/high-ws-fixes`: b5ce822..08ba2f8 (11
commits: 9 fix/test groups, 1 citation re-point across 53 corpus
citations + 9 PINNED_ANCHORS, 1 test-env seam fix). Full suite re-run
after the wave: see the run log appended to the audit workspace.
