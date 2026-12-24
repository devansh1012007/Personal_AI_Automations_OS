# #104: [Security] Enforce skill risk thresholds before invoking high-risk skills

Labels: bug

## Problem

`SkillContract.risk_profile` is documented as being compared with `PolicySettings.always_gate_risk_profile`, but the current `SkillUserAgent.dispatch()` path only checks whether `required_permissions` are present in the active mode's grants. It does not consult the skill's risk profile or request a human decision before calling the adapter.

As a result, a skill whose contract declares a risk profile above the configured always-gate threshold can still be dispatched when its permissions are granted. The contract exposes a safety control that the execution path does not apply.

Relevant code:
- `src/paa/skills/contracts.py`: `SkillContract.risk_profile`
- `src/paa/skills/usa.py`: `dispatch()`, authorization step before `adapter.invoke()`

## Expected behavior

Apply the configured threshold before any skill process starts or tool call is made. Do not rely solely on publisher-supplied risk metadata: derive a minimum risk floor from required permissions, provider type, and known capability classes. A skill that exceeds the threshold must pause for an explicit human decision or be refused when no gate is available.

## Acceptance criteria

- A skill above `always_gate_risk_profile` cannot reach `adapter.invoke()` without an approval.
- Missing, malformed, or untrusted risk metadata cannot lower the effective risk.
- Approval/denial is recorded with the skill identity, version, capability, and run correlation.
- Tests cover native, MCP-server, and marketplace skill dispatch under each relevant permission mode.
