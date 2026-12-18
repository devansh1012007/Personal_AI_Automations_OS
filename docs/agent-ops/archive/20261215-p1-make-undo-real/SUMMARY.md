# SUMMARY — run 20261215-p1-make-undo-real (Phase 1: Make undo real)

**Branch:** `ops/20261215-p1-make-undo-real` · **BASE_SHA:** `35def25` (= origin/main at campaign open, the PR #22 merge) · **Close-out:** 2026-12-16 (waves closed; **merged as PR #24**, merge commit `10ae2aac` — CI 16/16 green pre-merge, main CI run 49771581782 success 15m21s post-merge; local post-merge verify: ruff clean / mypy clean 269 files / `scripts/status.py --check` green).

## What this run delivered

The adopted plan's Phase 1 (§3, P-101..P-107) is implemented, reviewed, improved and
gate-green on this branch: **`paa rollback` on a real run now finds real effects, plans
them before touching anything, and — with `--coarse` — restores even shell-driven
workspace drift.** The dead machinery the 2026-12-15 audit named ("machinery without a
producer") has producers, limits, a structural guard, and a coverage matrix that
replaces the general recoverability language.

| Plan item | Delivered | Commits (wave) |
|---|---|---|
| P-101 producer for coder file tools | capture → PROPOSED(effect) → mutate → COMPLETED ordering invariant, journal-ctx seam, v2 payload | 19a1e6d, db6fd68 (W1) |
| P-102 file_delete kind | `file_delete` + `recreate` compensation (bytes AND mode), versioned bump + goldens + replay property | 19a1e6d (W1) |
| P-103 shell drift (D1 option A) | pre-call manifest + capture-time backup mirror; candidate-at-capture / settle-at-outcome; sweep carries the crash window; mirror GC | db6fd68, c261629, 7995d27 (W1/W2/IMPR) |
| P-104 pipeline completion door | both doors accept + jail-validate child-declared effects (protocol additive-only) | d0b3113, ab632e0 (W1) |
| P-105 rollback UX | dry-run default (plan, newest-first, nothing written), `--yes` executes, `--coarse` executes the drift restore inside the one walk | 7f1395c, 4c9bd8a (W2/IMPR) |
| P-106 limits | 1 MiB per-file capture cap (refuse-before-read), two-branch posture seam wired live, symlink-as-link, per-path lock, binary byte-exact | c7c89c1, 1495ddd (W2/IMPR) |
| P-107 structural guard | `src/paa/effect_classification.py` + `tests/conventions/test_tool_effect_guard.py` — an unclassified mutating tool fails CI naming itself; census derived from the factories | d34669d, 1231c5b (W2/IMPR) |
| acceptance-8 coverage matrix | README prose + `docs/modules/effects.md` matrix, rows citing the code that proves them | fdbb158, d5ac236 |

## The campaign's interruption history (the register discipline worked)

This run was hit by the same infra tool-outage class three times, and recovered each
time with nothing lost: (1) the three Wave-2 implementers died 2026-12-15T23:0x — the
partial tree was insured to `download/p1-backup/` and re-applied; the LOST untracked
files (`tests/coder/test_shell_drift.py`, the registry, the guard) were recreated with
fail-first evidence; (2) the improvement pass died twice (W2-IMPR-01, W2-IMPR-01R) —
their partial trees were audited and completed by recovery twins
(W2-IMPL-01R2). Every recovery is documented in the reports' recovery appendices.

## Gates (the authority for merge)

- Final re-gate on the close-out tree: **ruff clean · mypy clean (269 files) · pytest
  7,461 passed / 246 skipped / 2 xfailed / 0 failed (7,709 collected) ·
  `scripts/status.py --check` green · docs citation lock 11/11 · conventions 76/76.**
- CI (17/17) is the authority for the server-backed suites (no service containers this
  session; 246 skips are the documented no-container skips).

## Reviews

- W1-REV-01 / W1-TREV-01 / IMPR-01: closed 2026-12-15 (the wave-1 close commit 2badf6b).
- W2-REV-01: APPROVE-WITH-CHANGES (0 BLOCKER / 2 MAJOR / 4 MINOR / 4 NIT) — every
  DO-NOW landed in the improvement pass (T-IMPR-2).
- W2-TREV-01: APPROVE — 71 tests reviewed; 17 /tmp mutants → 15 caught; both T-103 pin
  flips proven necessary; zero weakened tests.
- **W2-FIN-01 (final integration): verdict GO** — plan acceptance **8/8** + 1 disclosed
  known-gap (the plan's "recorded demo run + verifying bundle" exit criterion is NOT
  landed — an operator-run artifact, disclosed for the PR body); 2 MINOR / 3 NIT, 0
  blockers.

## Honest disclosures (in the PR body by design)

1. **The demo-run exit criterion** (plan §3 exit: "a recorded demo run followed by a
   successful rollback, with a verifying bundle for both") is not landed — the
   end-to-end behaviors are individually pinned by tests (acceptance 1-8), but no
   recorded demo artifact exists; it is an operator-run item (the G1/live-pass class).
2. **Deferred with reasons** (the improvement report): the FAILED-row
   owner-discriminator re-stamp (R-W2-008, a spec decision), the per-path lock registry
   growth bound (R-W2-009, not-worth-it), mirror retention/dedupe (product decision).
3. **Capture overhead**: the implementer measured ≈18.3 ms per shell call at 200 files;
   the reviewer's re-measure landed at 33.8 ms on this host — environment-sensitive;
   the 25 ms envelope is indicative, not contractual (R-W2-010).
4. **The manifest-excluded universe** (`.git`, `__pycache__`, `.venv`, chmod-only) is
   outside drift detection — disclosed in the docstrings (R-W2-003).
5. **Scope-out (A-002)**: external effects (API calls, MCP tools, messages, migrations)
   stay reported-not-fixed by design.

## Next campaign (per the plan)

Phase 2 (§4, "Containment honesty": refuse silent sandbox degrade, record isolation
level, RecursionGuard, quotas, API auth, the two policy decisions) — `P2-1..P2-6`,
with Appendix B amendments.

## Key paths

- Run ledger: `docs/agent-ops/archive/20261215-p1-make-undo-real/01-work-ledger.md`
- Reports: `reports/w0-investigation/`, `reports/w1-impl/`, `reports/w2-impl/`,
  `reports/w2-review/` (REV-01, TREV-01, FIN-01), `reports/w2-improve/IMPR-01.md`
- Insured recovery artifacts: `download/p1-backup/`
- PR body: `docs/agent-ops/archive/20261215-p1-make-undo-real/PR_BODY.md`
