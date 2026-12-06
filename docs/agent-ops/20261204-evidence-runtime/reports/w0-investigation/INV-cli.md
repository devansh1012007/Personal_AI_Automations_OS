<!-- ORCH-DIGEST:START -->
agent: W0-INV-cli | domain: CLI surfaces, reviewer report formats, GitHub Action, run summary states | status: PARTIAL
items: 0 verified EXISTS / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 3 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 4 (SURFACE 2, DEEP 2)
top_risks: No GitHub Action exists (P1.1 MISSING); no stable JSON schema + only a partial Markdown body (P1.3 PARTIAL); no run-summary renderer for the 11 ordered items and no 6-state report vocabulary (§6.2/§6.3 MISSING)
cross_domain_conflicts: INV-capture (verifier internals), INV-policy (doctor/init probe ownership)
out_of_plan_discoveries: 2
confidence: med (evidence gathered from source; no runtime executed per read-only mandate)
last_comms_line_read: 2026-12-04T17:00:35Z
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-cli — P1.1 / P1.3 / §6

## 0. Scope and method

Read-only investigation. No pytest, no containers, no DB, no network. Files
examined: `src/paa/cli/{main,attest,record,observe,init_wizard}.py`,
`src/paa/attest/{verify,format,bundle}.py`, `src/paa/recorder/{record,core}.py`,
`src/paa/observe/{observer,bundle}.py`, `docs/interfaces/attested-bundle-spec.md`,
`docs/modules/cli.md`, `.github/workflows/ci.yml`, `NEW_PRODUCT_SPEC.md`,
`tests/attest/test_cli.py`. Commands: `grep`/`git log`/`git show`/`read` only.

(Appended below as work proceeds.)