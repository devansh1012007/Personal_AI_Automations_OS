# Track B rule-2: zero open MEDIUMs in the security-boundary modules

The plan §9 (Track B: backlog triage) rule 2: "First the MEDIUMs in security-boundary
modules: sandbox, policy, ledger, effects, attest, verify, recorder. Target: zero open
MEDIUMs there by the end of P4." This campaign executes that rule.

## What the investigation found (W0-INV)

The W0 read-only verification (`docs/agent-ops/20261217-trackb-boundary-mediums/reports/W0-INV.md`)
checked every one of the 30 boundary-module REMAINING MEDIUMs in the findings ledger
against the live tree at `1edf7c9` — row by row, with the current handling code, the
covering test, and the blame-cited fix commit:

**All 30 were already fixed in the live code.** The fixes landed in earlier remediation
campaigns (the audit waves, the SPEC-2 waves, P2-3's RecursionGuard wiring) without the
ledger rows being flipped — the ledger was stale, not the code. The module-path query also
found the row the first substring query missed (`cli/record.py` — the recorder CLI door),
plus a LOW row sharing the dryrun site, equally fixed.

## What this PR does

1. **Flips the 31 ledger rows** (30 MEDIUM + the co-site LOW) `REMAINING → FIXED-ON-TOUCH`
   with `line_after_pull` re-anchored to the handling code's current lines and
   `fix_commits` blame-cited per row (`docs/audit/remediation/findings-ledger.csv`).
   **Boundary MEDIUMs remaining: zero** — the rule-2 target, now measured against live
   code instead of stale rows.
2. **Closes the one coverage gap the verification found** (`tests/attest/test_cli.py`):
   the ledger row-8 refusal (a group-readable attest key) was unit-tested but never driven
   through the `paa attest build` CLI door. Two new door tests: exit 2, `attest refused`,
   `group/world accessible`, no traceback — and `--insecure-fallback-signing` never
   softens a file-permission refusal (the flag accepts a forgeable algorithm, never a
   readable key).
3. **The ledger's README status table + `progress.md`** now carry the
   `FIXED-ON-TOUCH` column: 673 total → 105 fixed / 568 remaining (180 MEDIUM, all
   outside the boundary modules; 388 LOW for the P3 themed sweeps).
4. **The campaign docs** (`docs/agent-ops/20261217-trackb-boundary-mediums/`): mission,
   work ledger, W0-INV report (row-by-row evidence), SUMMARY with the T-REV-1 verdict
   (APPROVE-WITH-CHANGES — all 31 citations independently verified, "zero boundary
   MEDIUMs" independently re-counted at 0, CSV hygiene pass) and the improvement pass.

## Gates

- `ruff check src tests` → 0 findings; `mypy src` → 0 errors (the gate chain).
- Full suite green (the campaign SUMMARY names the count).
- The two DECIDED residuals (row 3 `warn`-decides-nothing; row 23's three-homes
  recursion split) are recorded in W0-INV as accepted design, not open defects.
- Note for reviewers: a local `status.py --check` read 7,817 twice while the full suite
  ran concurrently; every isolated rerun (idle / under mypy load / concurrent ruff)
  reads 7,819 = the README's current value, so no README change was made — CI's
  status job is the arbiter.

Small, honest, and ledger-only: no production code changes in this PR.
