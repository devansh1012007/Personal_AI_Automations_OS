# Brief — W0R-INV-evals (investigator) · wave 0R · run 20261204-evidence-runtime

## 1. Role and mission
You are a READ-ONLY investigator. Mission: verify, at the current HEAD (`574ed36` on branch `evrt/w1r-reconcile-harden`, code identical to `d1772bd`), the facts that tasks T-006 (P0.2 real harness adapter), T-007 (P0.5 eval pinning + adversarial tasks) and T-012 (P1.5 tail metrics) depend on. The original Wave 0 investigation predates the audit campaign (PRs #8–#11); re-verify every claim.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261204-evidence-runtime/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` (conventions; note the coder-agent section: external harnesses arrive through `paa record`, never by growing the coder loop)
3. `docs/plans/2026-12-13-evidence-runtime-implementation.md` — sections B, C (evals paragraph), E rows T-006/T-007/T-012, I, L (Q8/Q9/R2)
4. `NEW_PRODUCT_SPEC.md` lines 206–231 (P0.2 acceptance) and 262–272 (P0.5) and 322–330 (P1.5) — quote the acceptance sentences verbatim
5. `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0-investigation/INV-harness.md` (stale baseline to correct)
6. `docs/agent-ops/archive/20261204-evidence-runtime/COMMS.md` (the T-003 NEED decision: quality_summary is computed+tested in scoring.py; wiring into EvalReport.to_json() was folded into W2)
7. Report template: `docs/agent-ops/archive/20261204-evidence-runtime/templates/report-investigation.md`

## 3. Claims to verify (from the plan, verbatim)
- "`HarnessAdapter` has NO `version_range`/`evidence_tier` fields [harnesses.py:60-68]; only `recorded-fake` + `scripted-direct` registered [harnesses.py:164-201]" — verify shape/lines at HEAD; list every field and every registry entry; find `get_adapter` resolution logic and its error paths (named refusal vs silent fake).
- "5 tasks, adversarial corpus = 2 scored kinds + structural guards [evals/tasks]" — enumerate the tasks, the adversarial kinds, the structural guards; verify what "scored" means per task.json shape.
- "`quality_summary()` measures 4/6 metrics, `false_blocks`/`review_time_ms` null with named blockers [scoring.py:355-460]; runner wire landed [runner.py:237, commit a887bf5]" — verify the 4 measured metrics, the 2 null ones and their blocker strings; confirm the runner wire at current lines; confirm whether `summary.quality` is now in `EvalReport.to_json()` (it was folded into W2 per COMMS — check if a887bf5 or later actually wired it).
- `scoring_sha256` mechanics: what exactly enters the hash today; where a `measured.*` pinning block (harness_version, model/provider/system) would have to be excluded — cite the hashing call sites.
- Environment allowlist precedent: find how the repo jails environment variables elsewhere (sandbox env handling in src/paa/sandbox/, recorder --env reserved-key refusal per docs/Audit/VISION_GAP_REGISTER.md F-17-07) — the adapter env allowlist should follow an existing pattern; cite it.
- Opt-in CI job precedent: read `.github/workflows/ci.yml` + `deploy.yml` — confirm no workflow_dispatch jobs exist today for integration; describe the job shape a new opt-in job should follow (runner, secrets naming convention if any, concurrency groups).
- Mission A-005/Q8 default: the real adapter row is `claude-code` (Claude Code CLI). Report what a claude-code adapter must implement against HarnessAdapter's interface (lifecycle hooks, cancel, MCP proxy strategy hooks — name the abstract methods with path:line) and what an opt-in integration test would need (binary presence check, key env names per spec §11.1 if listed).
- Baseline counts: run `pytest tests/evals -q` scoped (cheap) and record result.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-evals.md` + one START/FINDING append to COMMS.md. Nothing else. READ-ONLY elsewhere.

## 5. Parallel siblings
| Agent | Domain | Owns (report only) |
|---|---|---|
| W0R-INV-capture | T-000/T-002R | reports/w0r-investigation/W0R-INV-capture.md |
| W0R-INV-policy | T-005/T-013 | reports/w0r-investigation/W0R-INV-policy.md |
| W0R-INV-cli | T-008..T-011 | reports/w0r-investigation/W0R-INV-cli.md |
A full pytest run is in progress against the same tree — do NOT run the full suite or any repo-writing command. Scoped read-only commands only.

## 6. Deliverables
- Report: `docs/agent-ops/archive/20261204-evidence-runtime/reports/w0r-investigation/W0R-INV-evals.md` (ORCH-DIGEST first; include adapter-interface map and ≥2 design options for the real adapter + env allowlist).
- COMMS.md: one `START` line + ≤6 `FINDING`/`DONE` lines.
- Final message ≤ 8 lines: STATUS | agent | task | report path | evidence highlights | blockers.
- Do NOT commit anything.
