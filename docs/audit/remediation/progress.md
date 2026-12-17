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

## Track B rule-2 reconciliation (2026-12-17)

Campaign `docs/agent-ops/20261217-trackb-boundary-mediums/` (W0-INV + ledger flip):
all 30 open boundary-module MEDIUMs (sandbox, policy, ledger, attest/verify, recorder —
`effects` had none) — plus the LOW sharing the dryrun site — verified fixed in the live
tree with row-by-row file:line evidence and covering tests (see the campaign's W0-INV
report; fix commits blame-cited per row). Rows flipped to `FIXED-ON-TOUCH` with
`line_after_pull` re-anchored to the handling code's current lines.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 31 | 180 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **105** | **568** |

**Boundary MEDIUMs remaining: zero** — the plan §9 rule-2 target, now measured against
live code instead of stale rows. The 180 open MEDIUMs sit outside the security boundary
modules; the 388 open LOWs stay for the P3 themed sweeps / judgement triage.

## P2 wave-1 reconciliation (2026-12-18)

Campaign `docs/agent-ops/20261218-p2m-verify/` (wave 1: storage, tui, coder —
three isolated-worktree subagent verifications, row-by-row evidence in
`reports/W1-*.md`): all 51 open MEDIUM rows in those modules (storage 222-241,
tui 246-262, coder 116-129) verified fixed in the live tree by the earlier P2
wave series (WS-M1 `ff05510`, WS-M2 `036ac0a`, WS-M4 `ec66b76`); every covering
test run and passing; rows flipped to `FIXED-ON-TOUCH`. No production or test
file changed — the reconciliation is the deliverable.

| Severity | Total | Fixed | Remaining |
|---|---|---|---|
| CRITICAL | 4 | 4 | 0 |
| HIGH | 69 | 69 | 0 |
| MEDIUM | 211 | 82 | 129 |
| LOW | 389 | 1 | 388 |
| **Total** | **673** | **156** | **517** |
