# Brief — W0R-INV-cli (investigator) · wave 0R · run 20261204-evidence-runtime

## 1. Role and mission
You are a READ-ONLY investigator. Mission: verify, at the current HEAD (`574ed36` on branch `evrt/w1r-reconcile-harden`, code identical to `d1772bd`), the facts that tasks T-008 (§6.2 11-item run summary + §6.1 first-run), T-009 (P1.3 `paa-report/1`), T-010 (P1.4 independent review stage) and T-011 (P1.1 GitHub Action) depend on. The original Wave 0 investigation predates the audit campaign (PRs #8–#11); re-verify every claim.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` (note: docs cite cli/main.py by line number; status block regenerated via scripts/status.py; gate enforced on push; citation lock rules)
3. `.opencode/skills/paa-docs-and-adr/SKILL.md` (insert-shift discipline; PINNED_ANCHORS)
4. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — sections C (CLI/report/GHA paragraphs), E rows T-008/T-009/T-010/T-011, I, J, K
5. `NEW_PRODUCT_SPEC.md` lines 284–330 (P1.1, P1.3, P1.4, P1.5) and 340–390 (§6.1/§6.2/§6.3) — quote the acceptance sentences verbatim, especially the 11-item list and the six report states with exit codes
6. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-cli.md` (stale baseline to correct)
7. `docs/interfaces/attested-bundle-spec.md` (the versioned contract the report layer must not contradict; note lines 206-230 commented Action template)
8. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-investigation.md`

## 3. Claims to verify (from the plan, verbatim)
- "no `run_summary` symbol anywhere; `paa record run` tail prints state/exit/duration/paths [cli/record.py:205-220]; `paa thread show` prints mandate line + segment table [cli/thread.py:378-419]. Of the 11 items only #1 (partial) and #11 (location only) exist" — re-grep `run_summary`; verify both tails' current output fields and line ranges (audit shifted lines); map the spec §6.2 11 items to what exists (item-by-item EXISTS/PARTIAL/MISSING with evidence).
- "§6.1: `paa init` wizard exists (5 steps: home/storage/sandbox/provider/mode) [cli/init_wizard.py:470-545]; harness/repo selection step absent; capture-tier row absent from operator surfaces" — verify steps and lines; find the operator surfaces (doctor? record run tail? thread show?) that would carry the capture-tier row.
- "`paa-report/1`: no stable JSON schema; only producer-side Markdown" — verify what `paa attest pr` renders today (render path), where a versioned `paa-report/1` schema module would live (existing schema/contract module patterns to follow — how does the repo pin `paa-record/1` and `paa-attest/1`? cite the modules + their golden tests).
- T-010: "no independent analyzer review stage over final diff" — confirm no `src/paa/review/`; identify the seams a review stage would consume (git diff surfaces, attest bundle diff section, models/router for a second model call, evals runner pattern for a harness-shaped analyzer); the spec P1.4 sentence defines it — map it.
- T-011: ".github/ has only ci.yml (6 jobs: gate/status/coverage/audit/packaging/embed-image) + deploy.yml (pages/release/images); no `action.yml` anywhere" — verify job list/count; confirm no action.yml; identify what a composite action consuming `paa-report/1` needs (inputs, trust config binding, exit-code fail-closed behavior per spec P1.1 sentence).
- Hotspot audit inputs: list every docs file with `path:line` citations into cli/main.py, cli/record.py, cli/thread.py, cli/init_wizard.py, attest/verify.py (grep `docs/` + `tests/conventions/test_docs_references.py` PINNED_ANCHORS) — T-008/T-010 will shift lines; the wave must know the citation surface.
- Baseline counts: run `pytest tests/cli tests/attest -q` scoped (cheap) and record result.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-cli.md` + one START/FINDING append to COMMS.md. Nothing else. READ-ONLY elsewhere.

## 5. Parallel siblings
| Agent | Domain | Owns (report only) |
|---|---|---|
| W0R-INV-capture | T-000/T-002R | reports/w0r-investigation/W0R-INV-capture.md |
| W0R-INV-policy | T-005/T-013 | reports/w0r-investigation/W0R-INV-policy.md |
| W0R-INV-evals | T-006/T-007/T-012 | reports/w0r-investigation/W0R-INV-evals.md |
A full pytest run is in progress against the same tree — do NOT run the full suite or any repo-writing command. Scoped read-only commands only.

## 6. Deliverables
- Report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-cli.md` (ORCH-DIGEST first; include the 11-item map, the citation surface list, and ≥2 design options for the report module seam).
- COMMS.md: one `START` line + ≤6 `FINDING`/`DONE` lines.
- Final message ≤ 8 lines: STATUS | agent | task | report path | evidence highlights | blockers.
- Do NOT commit anything.
