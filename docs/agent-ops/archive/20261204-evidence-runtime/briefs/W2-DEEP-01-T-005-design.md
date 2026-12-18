# Brief — W2-DEEP-01 (design, T-005) · wave 2 · run 20261204-evidence-runtime

## 1. Role and mission
You are the DEEP design agent for T-005 (P0.4 policy profiles). You write the DESIGN DECISION RECORD before any code exists. You are read-only on source. This task becomes a public vocabulary contract (the four profile names), so the design must be complete, honest about tradeoffs, and grounded in the investigator's verified map. The operator pre-approved the default direction (investigator Option A) — your job is to turn it into a precise, implementable, test-first design, and to CHALLENGE it: if you find a better option or a blocker, say so with evidence (the implementation agent will follow your record verbatim).

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-ledger-event/SKILL.md` ( EventType/payload/replay/golden-test rules — binding for the POLICY_* payload additions)
3. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-policy.md` IN FULL (your design input: the profile×15-enforcement-point map, 3 options with tradeoffs, recommendation A, the dual-taxonomy discovery, POLICY_* emitter line evidence)
4. `NEW_PRODUCT_SPEC.md` lines 244–260 (P0.4 acceptance — quote every acceptance sentence in the record and map each to a design element)
5. `src/paa/core/types.py` (PermissionMode, `_MODE_GRANTS`), `src/paa/agents/policy.py` (enforcement), `src/paa/pipelines/builtin.py:440-540` (POLICY_* emitters), `src/paa/pipelines/base.py` (`compute_grants`, CapabilitySet), `src/paa/coder/permissions.py` (the second taxonomy), `src/paa/recorder/` POLICY_MODES, `src/paa/cli/main.py:1400-1470` (registration block), `src/paa/config.py`
6. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — rows T-005 (E table), J (blast radius), L (R3 assumption)
7. `docs/adr/README.md` (ADR conventions — your record cites the ADR the implementer will write)
8. Report template: `templates/report-deepdive-addendum.md` (D1 design record section) + `templates/report-implementation.md` (for the digest)

## 3. What the design record must contain (D1..D7)
- **D1 Design decision record:** the four profiles (`read_only`, `workspace_write`, `ask_on_sensitive`, `ci_verify_only`) mapped to REAL enforcement points (name every function/file that will consume them); the chosen option (A or a better one, with why); the PermissionMode wiring (incl. whether a new mode row is added and why; the dual-taxonomy treatment: coder/permissions.py + recorder POLICY_MODES); the refusal semantics ("a label that doesn't map is not a profile" — NPS:252; the ci_verify_only dual admission refusal via empty compute_grants → −32006 + admission-time POLICY_BLOCKED); config wiring; the `paa profile` CLI verb shape (show/list/set? where the profile persists — config.py); POLICY_* payload additive fields (exact field names per event, `v` bump rules per ADR-0046 — additive only, old events replay identically); the profile digest stamping (what exactly is hashed; canonical_json); what is explicitly NOT done.
- **D2 Failure-mode table** (before/after/test): unknown profile name; profile without enforcement; tampered profile digest; ci_verify_only bypass attempts; ASK-mode interplay; LOCKDOWN precedence.
- **D3 Load analysis:** profile resolution cost per call (cache?), replay cost.
- **D4 Security/threat model:** profile as a security boundary — who can set it, downgrade attacks (workspace_write → read_only is safe, reverse is not — how is escalation prevented/audited), the digest binding.
- **D5 Rollout/rollback:** additive-only; how old records/events replay; how to revert.
- **D6 Observability:** what the ledger rows / doctor rows surface.
- **D7 Test strategy:** the golden payload tests (per paa-ledger-event: shape-checked golden at v=1; Hypothesis replay totality; recovery test if in-flight possible; SKIPPED_* pinning if applicable), the profile-mapping table test (4 profiles × denied/allowed capabilities), the `paa profile` verb door tests, refusal tests. Name exact file paths for each new test and which must fail before implementation.
- **Write-set declaration for the implementer:** exact files (including `src/paa/pipelines/builtin.py` POLICY_* emitters at :448-464/:493-504/:521-536 and whether `mcp/server.py:703-718` needs the fields — verify), docs to update (modules/ledger.md per paa-ledger-event; the ADR number), and the ADR to write (ADR title + which section cites it inline as SPEC DEVIATION if any).

## 4. Ownership and limits
- WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w2-deep/W2-DEEP-01-T-005-design.md` + append-only COMMS lines. Everything else read-only. No commits.
- The full gate/CI is running for PR #12 — do NOT run test suites; read-only commands only (grep/read/git show). You may run `.venv/bin/python -c` introspection snippets that only read and print (to /tmp if needed).

## 5. Deliverables
- The design record (start early, append as you go; ORCH-DIGEST first; be extensive — the implementer codes from this alone).
- Final message ≤ 8 lines: STATUS | agent | task | design-record path | chosen option + 1-line why | top 3 risks | open questions for ORCH.
