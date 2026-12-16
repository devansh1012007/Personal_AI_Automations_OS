# Work ledger — run 20261217-p2-containment-honesty

| task | plan item | area | wave | status | commits | evidence |
|---|---|---|---|---|---|---|
| T-0 (W0-INV) | all | investigation | 0 | DONE — recon: six surfaces mapped file:line (sandbox auto walk + probe fallback, mandate/bundle isolation gap, RecursionGuard unwired + 3 ceilings, no quota consumer, zero API auth, lockdown dead half + pattern gaps) | — | reports/W0-INV.md |
| T-201 (WS-1) | P2-6 | policy | 1 | IN PROGRESS | — | reports/WS-1-policy.md |
| T-202 (WS-2) | P2-2 | mandate/attest/doctor | 1 | IN PROGRESS | — | reports/WS-2-isolation.md |
| T-203 (WS-3) | P2-1 | sandbox/cli | 1 | IN PROGRESS | — | reports/WS-3-degrade.md |
| T-204 (WS-4) | P2-3 | sandbox spawn | 1 | IN PROGRESS | — | reports/WS-4-recursion.md |
| T-205 (WS-5) | P2-4 | recorder proxy | 1 | IN PROGRESS | — | reports/WS-5-quotas.md |
| T-206 (WS-6) | P2-5 | api | 1 | IN PROGRESS | — | reports/WS-6-auth.md |
| T-REV-1 | all | review | 2 | pending | — | reports/REV-1.md |
| T-IMPR-1 | all | improve | 2 | pending | — | reports/IMPR-1.md |
| T-GATE-FINAL | all | gate | 2 | pending | — | gates/gate-final.md |
| T-MERGE | all | ops | 2 | pending | — | SUMMARY.md |

## Rules

House discipline: investigation before, independent review after every atomic change; fail-first evidence for new behavior; path-scoped commits; scoped suite green before each commit; no COMMS edits before the commit lands (rule 8); every claim in a report names its command + result.
