# Brief — W0-INV-01 (investigator) · wave 0 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Read-only investigation of the Phase 0 code/config targets (P-002, P-003, P-004, P-005, P-008) so implementers edit from evidence, not guesses. What failure looks like: an implementer "fixes" the wrong thing, or breaks a consumer, because the investigation was wrong or shallow.
Your role: investigator. READ-ONLY on source. You write ONLY your own report file and COMMS one-liners.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding)
2. `AGENTS.md` — skim the Environment section (baseline gate numbers) and the operator-rules sections relevant to your items
3. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md` (commands, hotspots, assumptions — note A-004)
4. Adopted plan: `docs/plans/2026-12-15-paa-next-phases.md` — §2 items P0-2, P0-3, P0-4, P0-5, P0-8 (read verbatim)
5. Report template: `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/report-investigation.md`
6. `COMMS.md` (from the last WAVE-START)
7. `.opencode/skills/paa-quality-gate/SKILL.md` (what must stay true after any change)
8. `docs/agent-ops/archive/20261204-evidence-runtime/01-work-ledger.md` — the F-17-07 deferred-item text

## 3. Tasks and acceptance criteria
For EACH item produce a full investigation block per the template (existence verdict with `[VERIFIED path:line]`/`[RAN cmd -> result]` evidence, root-cause chain, blast radius with the grep queries and result counts, ≥2 fix options with a recommendation, long-run test answers, SURFACE/DEEP classification, WRITE-SET/CONTRACT-SET/DEPENDS-ON/ENV-SET, test plan including the fail-first test, conflicts/ordering, measurable acceptance criteria):

- **P-002 (P0-2) `.gitignore` + untrack `.coverage`:** current `.gitignore` content; confirm `.coverage` is tracked (`git ls-files .coverage`) and not ignored; exact patterns to add; blast radius: does any workflow/test/doc depend on `.coverage` being committed? Untrack mechanics (`git rm --cached`) and effect on existing clones.
- **P-003 (P0-3) lockfile:** `pyproject.toml` build system + extras; enumerate every install step across `.github/workflows/*.yml` and identify the "three install shapes" the plan's acceptance mentions (which jobs, which commands, which extras); how `uv.lock` plugs in (`uv sync --frozen` vs `uv export | pip install -r`; what each requires); keep pip-audit steps working unchanged; caching-key and Python-matrix implications.
- **P-004 (P0-4) npm pin:** `eval-integration.yml` context (what uses the claude-code binary downstream); method to pick an exact version ≥2 weeks old (npm registry query); whether `tests/ci/test_workflow_shape.py` asserts anything that must be extended for the pin; blast radius on the eval workflow (dispatch-only, secret usage).
- **P-005 (P0-5) F-17-07 parity:** locate `observe`'s reserved-child-env refusal in `src/` (exact file:line, the reserved-names list, error wording); locate the `paa record run --env` handling in `src/paa/cli/` (exact file:line); CONFIRM the gap (record accepts reserved names today — quote the code path); find existing tests pinning `observe`'s refusal (patterns the parity test must follow, fail-first design).
- **P-008 (P0-8) dynamic test creds:** `scripts/test-env.sh:150-210` static Garage `rpc_secret`/admin token; who consumes them (services, tests, CI, docs); propose startup-time generation (e.g. `openssl rand -hex 32`) preserving within-run idempotency and any cross-run determinism tests actually need; blast radius across CI services and docs that name the fixed values.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-01-hygiene-code.md` (mkdir -p the dir if needed) + COMMS.md appends (single `printf '%s\n'` lines).
READ-ONLY: everything else. FORBIDDEN: any source edit; any git commit (the orchestrator commits reports); push/fetch.

## 5. Parallel siblings this wave
| Agent | Task | Owns |
|---|---|---|
| W0-INV-02 | T-003 | docs/board items P-006, P-007 |
| W0-REV-PLAN | T-001 | the plan review |
No overlap. Findings in their domain → COMMS `FINDING`, not your report's fix proposals.

## 6. Skip list and known traps
- Plan §0.2 claims `.coverage` is untracked — 00-mission A-004 corrects it: tracked at baseline. Verify yourself.
- venv is `/home/z/my-project/venvs/paa` (no repo-local `.venv` in this sandbox).
- Do NOT run the full test suite. Scoped reads/greps only.

## 7. Environment
Read-only commands, `rg`/grep, file reads. `python` = `/home/z/my-project/venvs/paa/bin/python`.

## 8. Deliverables
Report at the path above (ORCH-DIGEST first, extensive body). COMMS: one `START` line and one `DONE`/`BLOCKED` line with the report anchor. Final message ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs (none — Wave 0) | blockers`.
