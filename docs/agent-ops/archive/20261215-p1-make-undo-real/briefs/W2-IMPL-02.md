# Brief — W2-IMPL-02 (implementer) · wave 2 · run 20261215-p1-make-undo-real

## 1. Role and mission
Land the rollback UX and the capture limits (T-105 = plan P-105; T-106 = P-106): `paa rollback` defaults to a dry run (newest-first plan, irreversible calls + owners, drift effects reported unreversed), `--yes` executes, `--coarse` executes snapshot restorations; and the capture side gains its honest limits (per-file cap, over-cap refusal vs irreversible-record, symlink semantics, per-path lock, binary byte-exact). Failure looks like: a UX change that breaks existing rollback scripting, a cap that silently drops captures, or a lock that deadlocks the journal.

## 2. Required reading (in this order)
1. `templates/STANDING-ORDERS.md` (binding) + `00-mission.md`
2. Build specs: `reports/w0-investigation/W0-INV-02-pipelines-rollback.md` P-105 + P-106 blocks IN FULL; `reports/w0-investigation/W0-INV-01-coder-effects.md` §2.2 (the CompensationSpec v2 invariant table) + §3 (the D1-A interplay)
3. The LANDED state: `src/paa/cli/main.py:300-380` (rollback CLI today + W1-FIX-02's STATUS_UNREVERSED walk), `src/paa/effects/rollback.py` (the walk + the snapshot reporting), `src/paa/effects/files.py` (capture_prior + capture_prior_for_delete + apply_compensation), `src/paa/config.py` (config-key conventions), `src/paa/ledger/profiles.py` (profiles), `reports/w1-improve/IMPR-01.md` (deferred list — absorb what is yours)
4. Tests: `tests/cli/test_rollback_cli.py`, `tests/effects/`
5. Report template; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria (two task groups, separate commits)
**T-105 (UX):** `paa rollback` without `--yes` prints the plan (newest-first effects with owners, the irreversible calls + their owners, drift effects as unreversed with the rerun-with---coarse hint) and exits 0 without mutating; `--yes` executes exactly as today; `--coarse` (new flag) additionally executes RESTORE_SNAPSHOT compensations (apply_snapshot_compensation — landed); grep scripts/, CI, docs for existing `paa rollback` scripting and keep backward compatibility honest (the default CHANGED from execute to dry-run — that is the plan's explicit intent; document it in the command help + docs/modules; exit codes 0/1/2 semantics preserved per the landed walk). Fail-first: the dry-run-default test RED before (a rollback without --yes currently mutates), GREEN after.
**T-106 (limits):** per-file capture cap as a config key (config.py conventions; sensible default, e.g. 8 MiB — justify from the investigation); an over-cap mutation under a rollback-required posture is REFUSED with a named reason, otherwise recorded as irreversible with the reason (the profiles.py posture: add the minimal profile flag or use the existing vocabulary per the investigation's recommendation); symlinks captured as links never followed (verify what Wave 1 landed — capture_prior refuses non-regular files; make the tool-level semantics explicit and tested); per-path lock covering concurrent writers (use the repo's existing locking idioms; no new dependency); binary byte-exact capture (verify + pin with a test). Fail-first per item.

Acceptance: `pytest tests/cli/test_rollback_cli.py tests/effects -q` green ×2; the cap/lock/symlink/binary tests RED→GREEN verbatim; ruff/mypy clean; docs/modules updates for the changed CLI behavior (the docs-lock must stay green — re-anchor your shifts).

## 4. Ownership
WRITE-SET: `src/paa/cli/main.py` (rollback section), `src/paa/effects/files.py` (cap/lock/symlink enforcement), `src/paa/config.py` (the new key), `tests/cli/test_rollback_cli.py`, `tests/effects/`, docs/modules you touch with valid citations, your report `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w2-impl/W2-IMPL-02-T-105-106.md` (mkdir -p), COMMS one-liners. READ-ONLY: `src/paa/coder/**` (W2-IMPL-01), README.md (W2-IMPL-03), effects/spec.py + registry.py (landed), push/fetch.

## 5. Parallel siblings
W2-IMPL-01 (coder/shell_tools + loop + tests/coder), W2-IMPL-03 (guard test + README + effects.md). Zero file overlap. §18 retry-once applies.

## 6. Traps
- The dry-run default is a user-visible behavior change the plan mandates — do not add a compat flag that keeps the old default.
- `--coarse` executes ONLY RESTORE_SNAPSHOT compensations; per-file compensations execute under plain `--yes` (the two-layer truth).
- The cap refusal must be deterministic policy behavior (a named reason), never a silent drop.
- Read the LANDED code first — W1-FIX-02 changed the walk's snapshot handling; build on it, don't duplicate.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
