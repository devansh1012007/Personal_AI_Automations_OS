# Brief — W0R-INV-policy (investigator) · wave 0R · run 20261204-evidence-runtime

## 1. Role and mission
You are a READ-ONLY investigator. Mission: verify, at the current HEAD (`574ed36` on branch `evrt/w1r-reconcile-harden`, code identical to `d1772bd`), the facts that tasks T-005 (P0.4 policy profiles → real enforcement) and T-013 (P1.2 repo policy file, W5) depend on. The original Wave 0 investigation predates the audit campaign (PRs #8–#11); re-verify every claim with evidence.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` (note ledger-event rule: EventType touches core/types.py + ledger/replay.py + emitter; payload `v` field forward-compat ADR-0046; canonical_json hashing)
3. `.opencode/skills/paa-ledger-event/SKILL.md` and `.opencode/skills/paa-relational-schema/SKILL.md` (if schema parity could be touched)
4. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — sections B (glossary), C (policy paragraph), E rows T-005/T-013, I (edge cases), L (Q11/Q12)
5. `NEW_PRODUCT_SPEC.md` lines 244–272 (P0.4 acceptance) and 294–307 (P1.2) — quote the acceptance sentences in your report
6. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-policy.md` (stale baseline to correct)
7. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-investigation.md`

## 3. Claims to verify (from the plan, verbatim)
- "four profile names have zero enforcement points; `rg workspace_write|ask_on_sensitive|ci_verify_only src/` → 0 hits; no `paa profile` verb; no `ledger/profiles.py`" — re-run these greps at HEAD; also `read_only` (careful: it may collide with other uses — count and classify).
- "`POLICY_*` rows lack profile/digest/target/source (only `decision`/`reason`/`released_by` on the cleared path) [pipelines/builtin.py:448-460,497-533]" — verify current field lists and line numbers (the audit shifted lines).
- "`PermissionMode` ... AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK + `_MODE_GRANTS` in `src/paa/core/types.py:508-548` — mode-keyed, NOT profile-keyed" — verify current shape and lines; find every consumer of PermissionMode/_MODE_GRANTS (grep + count) to size the blast radius of adding profile-keyed enforcement.
- `cli/main.py` registration block: "typer `app.add_typer(...)` / `app.command(...)` at ~1406-1454; `init` pinned at file end ~1457-1464" — verify current lines and the docs/PINNED_ANCHORS citations that reference cli/main.py lines (check `tests/conventions/test_docs_references.py` PINNED_ANCHORS and docs citing cli/main.py:NNN).
- Ledger golden-test conventions: find the golden payload tests for POLICY_* events (tests/ledger/), the Hypothesis replay test, and what "additive payload fields" requires per paa-ledger-event (which files, which tests must be updated).
- T-013 prelim: ADR-0030 (no PyYAML) — read it; confirm `tomllib` availability (Python 3.12 venv); how config.py loads config today (pattern to follow); does `.paa/` exist; what the spec P1.2 acceptance sentence requires (schema-validated, refuse unknown keys).
- Design seam for T-005: identify where enforcement decisions actually happen for each capability class (mandate/policy checks in agents/policy.py, sandbox capability facade pipelines/base.py `compute_grants`, recorder policy gate record.py, proxy.py policy_denied) — for each of the four profiles, which existing enforcement point would consume it. This is the core design input for T-005: report the map (profile × enforcement point) with path:line evidence, plus at least two design options with tradeoffs.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-policy.md` + one START/FINDING append to COMMS.md. Nothing else. READ-ONLY elsewhere.

## 5. Parallel siblings
| Agent | Domain | Owns (report only) |
|---|---|---|
| W0R-INV-capture | T-000/T-002R | reports/w0r-investigation/W0R-INV-capture.md |
| W0R-INV-evals | T-006/T-007/T-012 | reports/w0r-investigation/W0R-INV-evals.md |
| W0R-INV-cli | T-008..T-011 | reports/w0r-investigation/W0R-INV-cli.md |
A full pytest run is in progress against the same tree — do NOT run the full suite or any repo-writing command. Scoped read-only commands only (grep, git log/show, python -c introspection in /tmp).

## 6. Deliverables
- Report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-policy.md` (ORCH-DIGEST first, per template; include the profile×enforcement-point map and ≥2 design options).
- COMMS.md: one `START` line + ≤6 `FINDING`/`DONE` lines.
- Final message ≤ 8 lines: STATUS | agent | task | report path | evidence highlights | blockers.
- Do NOT commit anything.
