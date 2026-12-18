# SUMMARY — campaign 20261204-evidence-runtime (resumed run, CLOSED 2026-12-14)

Campaign: implement `NEW_PRODUCT_SPEC.md` (PAA Evidence Runtime) in verified waves per `docs/plans/2026-12-13-evidence-runtime-implementation.md`.
Operator mandate: "don't stop until all 5 gates are done" — **all five wave gates are DONE and merged.**

## Headline outcome

Every P0 and P1 item of the spec that is executable without a live pilot is implemented, reviewed, gated, and merged. The remaining spec surface is operator-gated by design (§10 pilot criteria, §11 open decisions, P2 paid-demand items, multi-user G1 gate, ROADMAP H4/H5 trial gates).

## Coverage table (plan item → task → status → PR)

| Spec item | Task | Status | PR (merged) |
|---|---|---|---|
| P0.1 golden-path capture | T-001 | DONE (pre-campaign, bcc030c; reconciled by T-000) | — (W1) |
| P0.2 first-party harness | T-006 | DONE (claude-code adapter, version_range/evidence_tier, opt-in CI job) | #13 (W2) |
| P0.3 verifier contract + reviewer output | T-002 (+T-002R) | DONE (six states, exit codes 0/1/3/4/5/6, hostile classes pinned) | #12 (W1R) |
| P0.4 policy profiles | T-005 | DONE (four profiles → real enforcement, `paa profile`, POLICY_* payload) | #13 (W2) |
| P0.5 real-harness evaluation | T-007 | DONE (measured.* pinning excluded from scoring hash; 7-task adversarial corpus; journal-reconciliation check) | #14 (W2.5) |
| P0.6 doctor truth rows | T-004 | DONE (network posture tri-state + named limitations) | — (W1) |
| P1.1 GitHub Action | T-011 | DONE (composite action + trusted-checkout gates + report-side binding; fail-closed; live on PR #16/#17 CI) | #16 (W4) |
| P1.2 repository policy file | T-013 | DONE (TOML/tomllib, `paa-repo-policy/1`, nine groups, authority ceiling enforced) | #17 (W5) |
| P1.3 reviewer report format | T-009 | DONE (`paa-report/1` JSON schema + text + Markdown) | #15 (W3) |
| P1.4 independent review stage | T-010 | DONE (`src/paa/review/`, `paa-review/1`, findings are evidence-only — reversal-tested) | #16 (W4) |
| P1.5 quality & cost metrics | T-003 + T-012 | DONE (all six metrics real: false_blocks via the P0.4 gate-clear join; review_time_ms via the P1.4 seam) | #16 (W4) |
| §6 operator experience | T-008 (+W4 observe-tail) | DONE (11-item run summary in order on record/thread/verify/observe doors; §6.1 wizard step; §6.3 states) | #15 (W3), #16 (W4) |
| P1.5 meta / §10 / §11 | — | operator-gated, recorded (per mission OUT list) | — |

## Waves and gates

| Gate | Wave | Branch → PR | Local gate | CI | Reviews |
|---|---|---|---|---|---|
| 1 | W1R reconcile+pin | evrt/w1r-reconcile-harden → #12 | ruff/mypy/pytest green | green | AWC ×2, delta AWC |
| 2 | W2 authority+harness | evrt/w2-authority-harness → #13 | green (mypy 257) | green | AWC ×2 + delta APPROVE |
| 3 | W2.5 eval pinning | evrt/w25-eval-pinning → #14 | green | green | REVISE→fixed |
| 4a | W3 report layer | evrt/w3-report-layer → #15 | green (mypy 262) | 16/16 | AWC → improved |
| 4b | W4 review+CI+metrics | evrt/w4-review-ci → #16 | green (mypy 266) | **17/17** | AWC ×2 + delta APPROVE |
| 5 | W5 repo policy | evrt/w5-repo-policy → #17 | green (mypy 267) | **17/17** | AWC ×2 → improved |

Final state: main `3d74f34`; ruff 0 findings; mypy 0 findings (267 files); full pytest exit 0 (~7,270 collected; 0 failed; skips are extras/servers by design — CI (all shape) is the authority for service-gated suites); `scripts/status.py --check` green.

## Review findings — dispositions (across waves 4-5 of this session)

All BLOCKER/MAJOR findings were FIXED with live fail-before evidence; every disposition recorded in the ledger:
- W4: 5 MAJORs (findings-cap-at-materialization; surrogate refusal; tampered-section digest verification; trusted-checkout gates; call-level strict pins + real-door round-trip) — all FIXED and root-cause verified by the delta reviewer (APPROVE). Live-CI findings repaired in-session: observe correlation-last regression (W4-FIX-01), A-010 named-skip bootstrap/no-bundle vocabulary (W4-FIX-02), minimal-shape cryptography guards (W4-FIX-03).
- W5: 3 MAJORs (deep-nest TOML → named refusal; empty allow-list refused; 1 MiB bounded read) + report-claim CORRECTION — all FIXED (W5-IMPR-01). The authority ceiling held under 8 live grant attempts by the reviewer.
- Deferred (with reasons, in the ledger): verifier-side `paa verify --expect-head` (designated additive follow-up, A-009); T-W4-009 NIT; conventions _PINS content pin; CRLF/symlink policy-file refusal sketches (platform-variance); 2 W5 NITs.

## Deep-dive spotlight (this session)

- **Trusted-checkout gate design (T-011/R-W4-002)**: on pull_request, GitHub runs the PR's workflow file, so the verdict machinery was moved into a SECOND checkout of the trusted base ref (`paa-verify-trusted/`); the PR's copy of the action never executes. Honest residual (documented): the workflow file itself is still PR-authored — enforcement-grade against bundle tampering, advisory against workflow tampering; the workflow_run/merge-queue pattern is the designated follow-up for full enforcement. Live-runner semantics were [UNKNOWN] at review time and were then resolved by the actual CI runs (bootstrap case surfaced, fixed by A-010 named-skip).
- **Authority ceiling (T-013)**: every policy group is bounded by a verified runtime fact (capture tiers, profile-derived modes, single trust root, budget bounds, manual-only export); the reviewer's 8 adversarial grant attempts all refused by name.

## Verification evidence vs baseline

- Baseline at campaign resume (0669794): ruff All checks passed! / mypy 262 files 0 / full pytest exit 0 / status green (repo venv rebuilt to the documented dev shape; every documented dependency installed — no test skips for a missing dependency; server-gated suites skip by design and CI is their authority).
- Final (3d74f34): same gate green with mypy at 267 files and ~7,270 collected tests; two live CI runs at 17/17 (including the new bundle-verify workflow exercising its named-skip path in production).

## Environment/ops notes

- Two sandbox recycles hit this session (local clones reset); recovery was lossless every time because every green unit was pushed immediately (paa-agent-ops pushed-continuously rule) and the run folder was mirrored to `download/evrt-backup/`.
- Sub-agent runs were repeatedly cut by tool deadlines; the green-unit commit discipline recovered every one (no work lost).
- COMMS corrections recorded: "conventions hangs" → slow-not-hung (3m19s import sweep, measured); T-012 report "196 passed" → 338 (CORRECTION).

## Agent roster (this session)

ORCH (orchestrator); W4-IMPL-01/01R/01R2 (T-010), W4-IMPL-02/02R/02R2 (T-011), W4-FIX-01/02/03, W4-IMPL-03 (T-012), W4-IMPR-A/B/B2, W4-REV-01/02, W4-TREV-01; W5-IMPL-01 (T-013), W5-REV-01, W5-TREV-01, W5-IMPR-01. All reports under `docs/agent-ops/archive/20261204-evidence-runtime/reports/`.

## Residual risks / follow-ups

1. The trusted-checkout residual above (workflow-file tampering is advisory on pull_request; dispatch is enforcement-grade).
2. `paa verify --expect-head` verifier-side binding is the designated additive follow-up (A-009).
3. §10 pilot criteria and §11 open decisions need a real operator/pilot (by design, not automation gaps).
4. P2 / multi-user / H4 / H5 remain behind their own spec gates (paid demand / G1 / trial support).

Run folder: `docs/agent-ops/archive/20261204-evidence-runtime/` (mission, ledger = source of truth, COMMS, briefs, ownership, reports, templates). Plan: `docs/plans/2026-12-13-evidence-runtime-implementation.md`.
