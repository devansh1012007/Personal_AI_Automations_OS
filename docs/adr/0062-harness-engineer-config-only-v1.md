# ADR-0062: The harness engineer — config-scope only in v1

- **Status:** Accepted (operator-delegated, 2026-12-18; code scope deferred)
- **Context:** The operator asked for a coding-plus-config agent that lets them customise the harness. Three blockers were named in the spec: undo without producers (since fixed — P1 landed, PR #24), protected paths not enforced in the shell tool (fixed in this campaign), and no credential broker (v0 lands in this campaign). The spec's own caution stands: the last thing built is the agent that edits the runtime.
- **Decision:**
  1. **One role, two scopes; v1 enables config only.** Config scope: subagent manifests, routing rules, schedules, notification policy, prompts and skills — all in one versioned config file so every change is a reviewable diff. Code scope: `src/paa` minus the deny list below — **not enabled in v1.**
  2. **The deny list is unwritable by any agent, including this one:** `src/paa/ledger/` (event store and recovery), `src/paa/sandbox/` (containment), `src/paa/agents/policy.py` and `src/paa/coder/permissions.py` (policy), mandate and policy-profile code, the protected-path list itself, credential handling, CI workflows, and the harness engineer's own scope definition.
  3. **Every change is a proposal** through the existing `improve.reflection-loop`: propose → validate (tests, ruff, mypy, protected-path check) → human gate → attested commit. No model is in the gate.
  4. **Enablement gate for the code scope:** the adversarial protected-path suite (file tools, shell, git, symlink — 100% refusal) live in CI, `paa rollback` proven against a config-engineer change, and operator review of this ADR's deny list. Config scope is live now; code scope flips only when all three hold.
  5. **Credentials never touch the engineer:** the broker (ROADMAP H2.5, v0 landed) releases scoped secrets to connector processes by allowlist; the config file holds no secrets and the engineer's proposals cannot read credential material.
- **Consequences:** harness customisation starts without self-modification risk; the deny list is testable (a suite asserting every protected write is refused); the code-scope flip is a recorded operator decision, not a silent default.
- **References:** `docs/plans/archive/2026-12-18-ambient-orchestrator.md` §1 item 6 (archived 2026-12-21); ADR-0059, ADR-0061.
