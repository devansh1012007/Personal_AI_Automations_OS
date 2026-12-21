# Routing eval — 50-task corpus (Wave 7)

Offline, deterministic run of the real escalation policy over a
50-task corpus (10 categories x 5): local success, failover on
local failure, forced escalation, the LOCKDOWN air-gap, the
SIMPLE-cannot-force floor, and session-scoped escalation. Both
tiers are EchoProviders; the point is the POLICY, not the models.

**Result: 50/50 tasks match their expected outcome.**

| task | category | modality | mode | expected | actual | match |
|---|---|---|---|---|---|---|
| simple-local-01 | simple_local | SIMPLE | ASK | local | local | yes |
| standard-local-01 | standard_local | STANDARD | ASK | local | local | yes |
| complex-failover-01 | complex_failover | COMPLEX | ASK | frontier | frontier | yes |
| max-forced-01 | max_forced | MAX | ASK | frontier | frontier | yes |
| lockdown-forced-01 | lockdown_forced_serves_local | MAX | LOCKDOWN | local | local | yes |
| simple-forced-01 | simple_forced_serves_local | SIMPLE | ASK | local | local | yes |
| airgap-01 | complex_lockdown_airgap | COMPLEX | LOCKDOWN | refused | refused | yes |
| auto-failover-01 | auto_mode_failover | COMPLEX | AUTO | frontier | frontier | yes |
| reason-recorded-01 | reason_recorded | COMPLEX | ASK | frontier | frontier | yes |
| session-scoped-01 | session_scoped | COMPLEX | AUTO | frontier | frontier | yes |
| simple-local-02 | simple_local | SIMPLE | ASK | local | local | yes |
| standard-local-02 | standard_local | STANDARD | ASK | local | local | yes |
| complex-failover-02 | complex_failover | COMPLEX | ASK | frontier | frontier | yes |
| max-forced-02 | max_forced | MAX | ASK | frontier | frontier | yes |
| lockdown-forced-02 | lockdown_forced_serves_local | MAX | LOCKDOWN | local | local | yes |
| simple-forced-02 | simple_forced_serves_local | SIMPLE | ASK | local | local | yes |
| airgap-02 | complex_lockdown_airgap | COMPLEX | LOCKDOWN | refused | refused | yes |
| auto-failover-02 | auto_mode_failover | COMPLEX | AUTO | frontier | frontier | yes |
| reason-recorded-02 | reason_recorded | COMPLEX | ASK | frontier | frontier | yes |
| session-scoped-02 | session_scoped | COMPLEX | AUTO | frontier | frontier | yes |
| simple-local-03 | simple_local | SIMPLE | ASK | local | local | yes |
| standard-local-03 | standard_local | STANDARD | ASK | local | local | yes |
| complex-failover-03 | complex_failover | COMPLEX | ASK | frontier | frontier | yes |
| max-forced-03 | max_forced | MAX | ASK | frontier | frontier | yes |
| lockdown-forced-03 | lockdown_forced_serves_local | MAX | LOCKDOWN | local | local | yes |
| simple-forced-03 | simple_forced_serves_local | SIMPLE | ASK | local | local | yes |
| airgap-03 | complex_lockdown_airgap | COMPLEX | LOCKDOWN | refused | refused | yes |
| auto-failover-03 | auto_mode_failover | COMPLEX | AUTO | frontier | frontier | yes |
| reason-recorded-03 | reason_recorded | COMPLEX | ASK | frontier | frontier | yes |
| session-scoped-03 | session_scoped | COMPLEX | AUTO | frontier | frontier | yes |
| simple-local-04 | simple_local | SIMPLE | ASK | local | local | yes |
| standard-local-04 | standard_local | STANDARD | ASK | local | local | yes |
| complex-failover-04 | complex_failover | COMPLEX | ASK | frontier | frontier | yes |
| max-forced-04 | max_forced | MAX | ASK | frontier | frontier | yes |
| lockdown-forced-04 | lockdown_forced_serves_local | MAX | LOCKDOWN | local | local | yes |
| simple-forced-04 | simple_forced_serves_local | SIMPLE | ASK | local | local | yes |
| airgap-04 | complex_lockdown_airgap | COMPLEX | LOCKDOWN | refused | refused | yes |
| auto-failover-04 | auto_mode_failover | COMPLEX | AUTO | frontier | frontier | yes |
| reason-recorded-04 | reason_recorded | COMPLEX | ASK | frontier | frontier | yes |
| session-scoped-04 | session_scoped | COMPLEX | AUTO | frontier | frontier | yes |
| simple-local-05 | simple_local | SIMPLE | ASK | local | local | yes |
| standard-local-05 | standard_local | STANDARD | ASK | local | local | yes |
| complex-failover-05 | complex_failover | COMPLEX | ASK | frontier | frontier | yes |
| max-forced-05 | max_forced | MAX | ASK | frontier | frontier | yes |
| lockdown-forced-05 | lockdown_forced_serves_local | MAX | LOCKDOWN | local | local | yes |
| simple-forced-05 | simple_forced_serves_local | SIMPLE | ASK | local | local | yes |
| airgap-05 | complex_lockdown_airgap | COMPLEX | LOCKDOWN | refused | refused | yes |
| auto-failover-05 | auto_mode_failover | COMPLEX | AUTO | frontier | frontier | yes |
| reason-recorded-05 | reason_recorded | COMPLEX | ASK | frontier | frontier | yes |
| session-scoped-05 | session_scoped | COMPLEX | AUTO | frontier | frontier | yes |

## Per-category verdicts

- **auto_mode_failover**: 5/5 match
- **complex_failover**: 5/5 match
- **complex_lockdown_airgap**: 5/5 match
- **lockdown_forced_serves_local**: 5/5 match
- **max_forced**: 5/5 match
- **reason_recorded**: 5/5 match
- **session_scoped**: 5/5 match
- **simple_forced_serves_local**: 5/5 match
- **simple_local**: 5/5 match
- **standard_local**: 5/5 match

## What the corpus proves

- Local tier serves SIMPLE and STANDARD work without leaving the
  machine (10/10).
- A local failure escalates to the frontier under ASK and AUTO
  (15/15 failover tasks). The MODEL_ESCALATED ledger write itself
  is exercised by the Wave 4-5 ledger tests — THIS run is
  ledger-less (see the limitation below), so it proves the
  escalation DECISIONS, not the audit write.
- MAX modality may be forced straight to the frontier under ASK
  (5/5); a forced escalation that the policy refuses (LOCKDOWN, or
  SIMPLE below the COMPLEX floor) never crosses — the local tier
  serves the task instead (10/10 local).
- LOCKDOWN keeps both promises: forced egress is refused outright
  and a failed local call on reasoning material is NOT escalated —
  the task fails rather than crossing the boundary (10/10).

- Known limitation of this run: the eval routers run WITHOUT a
  ledger sink, so every failover crossing is honestly flagged
  model.escalation_unlogged / unaudited=True by the router. In
  production the MODEL_ESCALATED event is what makes the crossing
  auditable (Wave 3); the corpus proves the POLICY DECISIONS, not
  the ledger wiring.

Reproduce: `python scripts/routing_eval.py` (regenerates this file
and its JSON twin; exits non-zero on any mismatch).
