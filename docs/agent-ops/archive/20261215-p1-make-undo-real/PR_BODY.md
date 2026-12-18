# P1: make undo real — effect producers, rollback UX, capture limits, the structural guard (Phase 1 of the next-phases plan)

Run `20261215-p1-make-undo-real` · branch `ops/20261215-p1-make-undo-real` · BASE `35def25` (main at PR #22) · adopted plan `docs/plans/2026-12-15-paa-next-phases.md` §3 (P-101..P-107 + acceptance 1-8; Appendix B amendments binding).

## What lands

**The 2026-12-15 audit's headline undo gap closes:** "no shipped call site registers an effect before mutating files … in practice `paa rollback` on a real run finds nothing to compensate." After this PR:

1. **Producers (P-101/P-102/P-103).** The coder's file tools capture prior bytes before every mutation and journal the effect (capture → PROPOSED carries the effect → mutate → COMPLETED/FAILED carries it; capture failures refuse the call, disk untouched). Deletion gets a `file_delete` kind whose compensation recreates bytes AND mode (payload v2, additive, goldens + the replay-total property — ADR-0046 discipline). The shell tool captures a pre-call workspace manifest + a backup mirror, mints a `workspace_drift` candidate at the capture seam (durable before the mutation — the crash windows), and settles it after the call: confirmed on drift, cleared on no-drift; the boot sweep carries an interrupted candidate to the FAILED close exactly once.
2. **Pipeline completion doors (P-104).** `rpc_host` and `sandboxed` accept child-declared effects and jail-validate them (protocol additive-only; a declared path outside the jail refuses by name).
3. **Rollback UX (P-105).** Bare `paa rollback` is a dry run — the newest-first plan with owners, irreversibles and drift-as-unreversed, touching nothing (no files, no ledger rows, no lineage); `--yes` executes exactly as before (exit 0/1/2 contract preserved); `--coarse --yes` additionally executes the whole-tree drift restores **inside the one walk** (newest-first interleave with per-file compensations, the existing exactly-once `compensates` oracle).
4. **Capture limits (P-106).** A 1 MiB per-file capture cap (`PAA_EFFECTS__MAX_CAPTURE_BYTES`, a settings field in `paa doctor` + the deployment guide) refused **before reading**; the two-branch posture seam wired live at the producer (over cap + rollback-required posture refuses the mutation; otherwise the effect records `irreversible` with the named reason); the rollback walk's own capture records irreversible with the cap reason instead of failing; symlinks captured as links (never followed); a per-path lock; binary byte-exact.
5. **Structural guard + the coverage matrix (P-107 + acceptance-8).** `src/paa/effect_classification.py` + `tests/conventions/test_tool_effect_guard.py`: every mutating built-in must carry a classification (effect / coarse / irreversible with a named reason) or CI fails naming the tool — the census is derived from the five tool factories. README + `docs/modules/effects.md` carry the coverage matrix (reversible / coarse-only / reported-not-fixed / the deferred facade door), every row citing the code that proves it.

## Verification

- **Local final gate** (orchestrator, this session): ruff clean · mypy strict clean (269 files) · **pytest 7,461 passed / 246 skipped / 2 xfailed / 0 failed** (7,709 collected; the 246 skips are the documented no-service-container session — CI's gate (all) job is the authority for those paths) · `scripts/status.py --check` green · docs citation lock 11/11 · conventions 76/76.
- **Independent reviews:** W2-REV-01 (code) APPROVE-WITH-CHANGES — every DO-NOW landed in the improvement pass; W2-TREV-01 (tests) APPROVE — 17 /tmp mutants, 15 caught, zero weakened tests, both T-103 pin flips proven necessary; **W2-FIN-01 (final integration) verdict GO — plan acceptance 8/8**, 0 blockers.
- **Fail-first discipline:** every behavior landed with recorded RED evidence (natural RED pre-fix, or /tmp-mutant RED post-recovery — the campaign's recovery convention).
- **Ledger discipline:** `src/paa/ledger/events.py` zero diff — the payload v2 bump is the governed one; goldens + replay property updated in the same change.

## Disclosed, by design

- **The plan's exit criterion "a recorded demo run + verifying bundle" is NOT landed** — the end-to-end behaviors are pinned test-by-test (acceptance 1-8, each evidenced in `reports/w2-review/FIN-01.md`), but the recorded demo artifact is an operator-run item (the G1/live-pass class), carried as the known gap F-W2-002.
- Deferred with reasons (see `reports/w2-improve/IMPR-01.md`): the FAILED-row owner-discriminator re-stamp (a spec decision), the lock-registry growth bound (not-worth-it), mirror retention/dedupe (product decision).
- Capture overhead: ≈18.3 ms per shell call at 200 files (implementer) vs 33.8 ms (reviewer's re-measure) — environment-sensitive; the 25 ms envelope is indicative, not contractual.
- The manifest-excluded universe (`.git`, `__pycache__`, `.venv`, chmod-only) is outside drift detection — disclosed in the docstrings and the matrix.
- External effects (API calls, MCP tools, messages, migrations) remain reported-not-fixed by design (A-002).

## Campaign record

Full run trail in `docs/agent-ops/archive/20261215-p1-make-undo-real/` (mission, work ledger, per-wave briefs/reports/gates, COMMS, `SUMMARY.md`). The run was interrupted twice by the infra tool-outage class and recovered both times through the insured-backup + recovery-agent discipline — documented in the reports' recovery appendices; nothing was lost.

Checklist: gate green locally (CI to confirm) · reviews dispositioned (2 MAJOR findings fixed in-tree) · no weakened tests (audited) · plan acceptance 8/8 + 1 disclosed operator-run gap · phase 2 is the next campaign.
