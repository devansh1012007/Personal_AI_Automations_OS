# Work ledger — run 20261217-p2-containment-honesty

| task | plan item | area | wave | status | commits | evidence |
|---|---|---|---|---|---|---|
| T-0 (W0-INV) | all | investigation | 0 | DONE — recon: six surfaces mapped file:line (sandbox auto walk + probe fallback, mandate/bundle isolation gap, RecursionGuard unwired + 3 ceilings, no quota consumer, zero API auth, lockdown dead half + pattern gaps) | — | reports/W0-INV.md |
| T-201 (WS-1) | P2-6 | policy | 1 | DONE — D3 reorder + 3 D4 widenings, 8 RED pre-fix, commit bb1eb77 | bb1eb77 | reports/WS-1-policy.md |
| T-202 (WS-2) | P2-2 | mandate/attest/doctor | 1 | DONE — isolation fact in the signed bundle + advisory doctor row, 510+274 passed, commit 86d2063 | 86d2063 | reports/WS-2-isolation.md |
| T-203 (WS-3) | P2-1 | sandbox/cli | 1 | DONE — ProcessSandboxRefused + PAA_ALLOW_PROCESS_SANDBOX + serve/record doors, 770 passed, commit 9c10768 | 9c10768 | reports/WS-3-degrade.md |
| T-204 (WS-4) | P2-3 | sandbox spawn | 1 | DONE — RecursionGuard wired at the cross-process env builder, 12 RED pre-fix, 567 passed, commit 9f1015d | 9f1015d | reports/WS-4-recursion.md |
| T-205 (WS-5) | P2-4 | recorder proxy | 1 | DONE — tool_call_limit end-to-end (Scope vocabulary + proxy refusal with ledger record), 8 RED pre-fix, 162 passed, commit a32e5a6; cost ceiling disclosed-not-landed (no cost signal at the seam) | a32e5a6 | reports/WS-5-quotas.md |
| T-206 (WS-6) | P2-5 | api | 1 | DONE — bearer auth on 5 mutating routes + 0600 token + non-loopback validator, 673 passed, ~80 citation re-anchors, commit 5908e2e | 5908e2e | reports/WS-6-auth.md |
| T-REV-1 | all | review | 2 | DONE — APPROVE-WITH-CHANGES (1B/2M/7m/4n; A-E CONFIRMED), dispositioned | — | reports/REV-1.md |
| T-IMPR-1 | all | improve | 2 | DONE — BLOCKER+2 MAJOR fixed, 5 minors fixed/disclosed (598f408) | 598f408 | reports/REV-1.md |
| T-GATE-FINAL | all | gate | 2 | DONE — ruff clean / mypy clean 269 / full suite 7,522+246+1/0 / status --check green / conventions 76/76 | — | SUMMARY.md |
| T-MERGE | all | ops | 2 | DONE — merged as PR #28 (9c8f818) 2026-12-16T22:41:53Z; CI 16/16 green pre-merge on head 751593d (gate minimal after the api-extra skip guard, dev/all, status, coverage, pip-audit, packaging, embed separation) | 9c8f818 | SUMMARY.md |

## Rules

House discipline: investigation before, independent review after every atomic change; fail-first evidence for new behavior; path-scoped commits; scoped suite green before each commit; no COMMS edits before the commit lands (rule 8); every claim in a report names its command + result.
