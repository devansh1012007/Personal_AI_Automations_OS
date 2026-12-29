# Brief — W1-IMPR-307 (improver) · wave 1 · issue #307
Read W1-COMMON.md + templates/STANDING-ORDERS.md. Worktree/branch: /home/z/projects/PAA/wt/fix-307-listing-surface · fix/307-listing-surface @ 0328a1cc.
Mission: resolve every review finding on the #307 close PR — each ends FIXED / REJECTED (evidence) / DEFERRED (reason) — and strengthen the tests.
Inputs: reports/w1-review/W1-REV-307.md and W1-TREV-307.md (read both in full); the implementer's report; the task brief.
## Must address
- R-307-001 `policy_version` is a sha256 string, not an object (listing.py + api-reference.md:115-116). R-307-002 api-reference `/health` stale citations
  (:25-28, :42) re-pointed by READING the lines. R-307-003 pin the `/tasks` `limit` cap (surviving mutant G21). The last-grant-wins survivor (G24): pin WHICH
  grant's mandate fields the listing reflects when a correlation has two MANDATE_GRANTED events (or make the listing deterministic and pin that).
  R-307-006 CHANGELOG redaction wording must be exactly true. R-307-004 WRITE-SET EXTENDED: `src/paa/api/schemas.py` `MandateRequestBody.id` bounded
  to 256 like the filter (keep compat: check existing tests/clients for longer ids first).
- Every TREV P1 (must add) and P2 (should add) case with the ready-to-write sketches; P3 only if trivial.
- MINOR/NIT from the code review: fix those that are ≤5 lines; otherwise DEFER with reason.
## Rules
Same ownership rules as the implementer (WRITE-SET = the #307 files + schemas.py). No band-aids; no test weakening; every added test fails on today's code (record it).
`scripts/status.py --write` in the SAME commit as test changes; `pytest tests/conventions -q -p no:cacheprovider`; `git commit -F <file> -- <paths>` (trailers, Refs #307).
Report: /home/z/projects/PAA/download/ops-20261229-issues/reports/w1-improve/W1-IMPR-307.md (disposition table; per-file changes; commands+results; residual risks).
