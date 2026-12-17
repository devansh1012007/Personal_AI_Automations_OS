# Mission — run 20261217-trackb-boundary-mediums (Track B, rule 2)

**Plan:** `docs/plans/2026-12-15-paa-next-phases.md` §9 (Track B: backlog triage) — rule 2: "zero open MEDIUMs in security-boundary modules by the end of P4". This campaign executes that rule.
**Branch:** `ops/20261217-trackb-boundary-mediums` · BASE_SHA `1edf7c9` (= main at PR #34, the all-phases close-out).
**Objective:** every open MEDIUM finding in the security-boundary modules (sandbox, policy, ledger, attest, verify, recorder — `effects` has no REMAINING MEDIUMs) is either fixed with fail-first test evidence, or dispositioned with a stated reason. The ledger rows close with fix commits.

## Scope (from the findings ledger, 30 REMAINING MEDIUMs in boundary paths — the first substring query said 29 and missed the recorder CLI door row; see W0-INV)

- **WS-1 policy** — `src/paa/agents/policy.py` ×3 (bare-substring forbidden-root block; quoted-only traversal check; `gate`/`warn` severities no-op).
- **WS-2 attest** — `src/paa/attest/bundle.py` ×4 (diff-line secret-scan gap; skeleton overwrite; extra_evidence `run_id`; extra_evidence bypass of the secret scan) + `src/paa/cli/attest.py` ×2 (late try block; anti-swap AttributeError) + `tests/attest/test_verify.py` ×1 (vacuous second assertion).
- **WS-3 ledger** — `src/paa/ledger/events.py` ×1 (naive-datetime env dependence), `store.py` ×4 (boot-sweep abort; serialization divergence; open_correlations LIMIT; UUID report key), `recovery.py` ×1 (restore-point reset to step 0).
- **WS-4 recorder** — `src/paa/recorder/proxy.py` ×1 (argv uncapped), `record.py` ×1 (chain_ok=True for defect classes), `tools.py` ×2 (read-before-cap; non-OSError escape).
- **WS-5 sandbox** — `docker_backend.py` ×1 (unbounded logs buffering), `dryrun_backend.py` ×1 (env divergence), `subprocess_backend.py` ×3 (armed-timeout mislabel; `_collect` data loss; cancellation swallowed), `wsl_backend.py` ×3 (negative healthcheck cached; child leak; unquoted env keys), `recursion.py` ×1 (unwired guard — suspected already fixed on touch by P2-3).
- **The recorder CLI door** — `src/paa/cli/record.py` ×1 (non-UTF-8 traceback), surfaced by the module-path query after the mission was first drafted.

## Wave plan

- Wave 0 (read-only): verify each of the boundary MEDIUMs against the live tree (`1edf7c9`) — the ledger's line numbers predate P1/P2/P3/P4; classify STILL-LIVE / FIXED-ON-TOUCH / STALE, with file:line evidence. Report `reports/W0-INV.md`. **Result: all 30 fixed in live code.**
- Wave 1 (as executed — the reconciliation wave): the W0 verdict made a code-fix wave moot — flip the 31 ledger rows (30 MEDIUM + the co-site LOW) with re-anchored citations, add the one missing CLI-door test (row 8), update the README table and `progress.md`, record the two DECIDED residuals.
- Wave 2: independent review of the whole delta, improvement pass, full gate (ruff 0 / mypy 0 / pytest full / `scripts/status.py --check` / conventions), PR, CI green, merge, close-out (SUMMARY + board row + ledger closure).

## Rules (house discipline, restated)

Investigation before, independent review after; fail-first evidence for every behavior change; path-scoped commits; scoped suite green before each commit; no COMMS edits before the commit lands; every claim names its command + result. Judgement triage is allowed — a finding closed as won't-fix needs a stated reason, not silence.

## Acceptance

- `python3 -c` count over the ledger: zero REMAINING MEDIUMs in boundary modules (each row either FIXED-<commit> or dispositioned with a reason recorded in the campaign report).
- Full gate green on the head; CI green on the PR; merge to main; deploy green.
