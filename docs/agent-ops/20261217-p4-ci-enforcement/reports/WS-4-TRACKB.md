# WS-4 Track B — the boundary-module MEDIUM disposition (2026-12-17)

The plan's §9 rule 2: "First the MEDIUMs in security-boundary modules:
sandbox, policy, ledger, effects, attest, verify, recorder. Target: zero
open MEDIUMs there by the end of P4." Rule 1 applies first ("fix on
touch"): P4 modifies `attest/` (verify.py, bundle.py's doc surface), so
the attest module's open MEDIUMs were dispositioned in this campaign.

Source: `audit/consolidated.csv` (673 rows; 211 MEDIUM total; 23 MEDIUM in
the boundary modules at the audit's baseline). Verified today, row by row
against the code and the test suite at this branch's HEAD.

## Fixed with pinned test evidence (6 rows)

| Row (module:path:line) | Status | Evidence |
|---|---|---|
| attest bundle.py:111 secret scan misses +/--prefixed diff lines | FIXED (stale at audit) | the pattern carries `[+\-\s]*`; `tests/attest/test_bundle.py::test_diff_prefixed_secret_assignments_are_matched` + `test_a_secret_added_in_the_diff_is_refused` |
| attest bundle.py:585 skeleton overwrites a final manifest | FIXED (stale) | the rebuild refusal ("already holds a final attested bundle… build into a fresh --out"); `test_bundle.py` line ~545 `match="already holds a final"` |
| attest bundle.py:670 extra_evidence without run_id signs an unverifiable bundle | FIXED (stale) | the loud refusal "carries no 'run_id' in its row"; `test_extra_evidence_without_a_run_id_is_refused` |
| attest bundle.py:670/689/698-727 extra_evidence + observed rows bypass the secret scan | FIXED (stale) | `_refuse_secrets` at both doors (bundle.py ~787, ~845); `test_a_secret_in_extra_evidence_bytes_is_refused` + `test_a_secret_in_an_observed_command_row_is_refused` |
| sandbox recursion.py:119 RecursionGuard never wired | FIXED by P2-3 (PR #28, commit 9f1015d) | cross-process session-spawn wiring + refusal test (the P2 campaign's fail-first evidence) |
| ledger recovery.py:1373 rollback restore point doesn't track the restored checkpoint | FIXED (stale) | `restored_step_index` + `restored_manifest_hash` tracked; the in-code comment documents the min(completed_steps) fix |

## Open (17 rows, honestly not zero — the plan's own cap is the reason)

- **sandbox (8):** docker_backend max_capture memory bound (1148),
  dryrun_backend env fidelity (93), subprocess_backend armed-timeout
  mislabel (912), `_collect` output discard (1286), `_collect` cancelled-
  wait swallow (1293), wsl_backend negative-healthcheck cache (156),
  wsl probe leaks (177/329 two rows).
- **ledger (5):** events.py canonical-JSON naive-datetime (60), store.py
  unknown-EventType abort (92), serializer divergence (261),
  open_correlations drop (355), verify_all_chains UUID keying (454).
- **recorder (4):** proxy argv uncapped (328), verify_record chain_ok for
  defect classes (610), read_file before-cap load (305), non-OSError write
  escapes (344).
- **policy / effects / verify (0):** no open MEDIUMs at the audit baseline
  — the P0/P1 campaigns' work closed those modules first.

**Disposition under the plan's rules:** Track B is capped at 15% of
capacity (§9 preamble); this campaign's 15% went to the fix-on-touch attest
row set (all four already fixed — the disposition work itself was the
verification + this record) and the recursion/recovery verifications. The
17 open rows are the P5-era Track B queue, prioritized by boundary (sandbox
first: 8 rows, two of them timeout/cancellation honesty issues adjacent to
the P2-1 refusal semantics). The "zero by end of P4" target is **not met**
and is carried forward with the numbers above — per rule 5, these are the
right numbers to report, not the 599-total.
