# Audit Remediation Plan - Personal_AI_Automations_OS

Companion workspace for the audit remediation plan. Generated 2026-12-08 against `main @
bb0be34` after the post-pull re-validation. The plan's content lives in the markdown files in
this directory; the generated `PAA_Audit_Remediation_Plan.docx` / `.pdf` binaries were removed
from the repository for clone-size reasons (#100) — regenerate a rendered copy from
`plan-data.json` when one is needed.

## Status at a glance

| Severity | Total | Fixed (PR #5) | Fixed (P1) | Fixed (on-touch) | Remaining | Planned in |
|---|---|---|---|---|---|---|
| CRITICAL | 4 | 4 | 0 | 0 | 0 | Phase P0 (integration) — done |
| HIGH | 69 | 36 | 33 | 0 | 0 | Phase P1 - 12 workstreams — done |
| MEDIUM | 211 | 1 | 0 | 209 | 0 | Phase P2 - module batches — done (1 wontfix-documented) |
| LOW | 389 | 0 | 0 | 376 | 0 | Phase P3 - themed sweeps — done (12 wontfix-documented) |
| **Total** | **673** | **41** | **33** | **586** | **0** | 8-week roadmap — **complete** |

- The 38 commits already on this branch (`audit/automated-fixes`, PR #5) resolve
  41 findings: 4 CRITICAL, 36 HIGH, 1 MEDIUM. Mapping: see `plan-data.json` ->
  `fixed_findings`.
- The post-pull re-validation checked the 44 findings whose files changed
  upstream: **none was fixed upstream**, all remain actionable with shifted line
  numbers (see `findings-ledger.csv` columns `line_after_pull` / `status`).
- **`FIXED-ON-TOUCH` (2026-12-17, the Track B rule-2 reconciliation):** the 31 rows
  (30 boundary MEDIUMs + the LOW sharing the dryrun site) were verified fixed in the
  live tree by the campaign `docs/agent-ops/archive/20261217-trackb-boundary-mediums/`
  (W0-INV report: row-by-row live file:line evidence, covering tests, blame-cited
  fix commits) — the fixes had landed in earlier campaigns without the rows being
  flipped. The `line_after_pull` column now carries the current line of the handling
  code. Boundary MEDIUMs remaining: **zero** (the plan §9 rule-2 target).
- **`FIXED-ON-TOUCH` (2026-12-18, the P2 wave-1 reconciliation):** 51 more rows
  (storage 222-241, tui 246-262, coder 116-129) verified fixed in the live tree by
  the campaign `docs/agent-ops/archive/20261218-p2m-verify/` — the earlier P2 wave series
  (WS-M1 `ff05510`, WS-M2 `036ac0a`, WS-M4 `ec66b76`) had closed them without the
  rows being flipped. Row-by-row live file:line evidence and the covering tests:
  `docs/agent-ops/archive/20261218-p2m-verify/reports/W1-*.md`. MEDIUMs remaining: **129**.
- **`FIXED-ON-TOUCH` (2026-12-18, the P2 waves 2-4 reconciliation):** the last 128
  open MEDIUM rows verified fixed live (`reports/W2.md`, `W3.md`, `W4.md`); two
  real gaps were found and closed: row 88 (the planner never charged its model
  call against the budget — `bb7d502`) and four missing covering-test pins
  (rows 75/77/134/202, PR audit/p2m-small) plus row 111's door-level pin and
  row 149's newest-window pin. Row 82 is `WONTFIX-DOCUMENTED` (available-but-unwired
  builder, stated in its own docstring). **MEDIUMs remaining: zero**.
- **`FIXED-ON-TOUCH` (2026-12-18, the P3 LOW sweep):** all 388 open LOW rows
  dispositioned by twelve worktree batches (`reports/W5-low.md`, PRs #42/#43/#44):
  369 verified fixed live (≈84 covering-test pins added), 6 REAL fixed in the
  sweep (the second `/model` wiring ceiling, the curator redaction twin, the dead
  `_fmt`, the init-wizard unreadable-.env refusal, two doc truths), 12
  `WONTFIX-DOCUMENTED` with rationale (row 288 carries the full `--host-uds`
  narrowing recipe as backlog). **Every one of the 673 findings now carries a
  terminal status — the remediation campaign is complete.**
- Branch integration (PR #5 onto updated main) is milestone M0 and must precede
  new fix work.

## Phase P1 workstreams (33 remaining HIGH)

| WS | Name | Findings | Files |
|---|---|---|---|
| WS-H1 | Sandbox isolation hardening | 5 | src/paa/sandbox/docker_backend.py; src/paa/sandbox/subprocess_backend.py; src/paa/sandbox/wsl_backend.py |
| WS-H2 | Agent orchestration correctness | 5 | src/paa/agents/context_agents.py; src/paa/agents/policy.py; src/paa/agents/reasoning.py; src/paa/agents/specialists/coding.py |
| WS-H3 | Coder facade policy parity | 1 | src/paa/coder/pipeline.py |
| WS-H4 | Marketplace & package integrity | 4 | src/paa/marketplace/installer.py; src/paa/marketplace/package.py; src/paa/marketplace/registry_client.py |
| WS-H5 | Memory & ledger durability | 4 | src/paa/memory/creator.py; src/paa/ledger/events.py; src/paa/ledger/recovery.py |
| WS-H6 | Model contract layer | 1 | src/paa/models/base.py |
| WS-H7 | Skills runtime security | 2 | src/paa/skills/adapters/mcp.py; src/paa/skills/usa.py |
| WS-H8 | Storage schema contracts | 1 | src/paa/storage/relational/schema_sqlite.sql |
| WS-H9 | Validation patch parser | 1 | src/paa/validation/patch.py |
| WS-H10 | Recorder proxy frame limits | 1 | src/paa/recorder/proxy.py |
| WS-H11 | TUI data contracts | 2 | src/paa/tui/runner.py |
| WS-H12 | Cross-module HIGH sweep | 6 | src/paa/pipelines/registry.py; src/paa/acp/server.py; src/paa/docssite/links.py; src/paa/improvement/meta.py; src/paa/runtime.py; scripts/test-env.sh |

## Files in this directory

- `README.md` - this overview
- `phase-p0-integration.md` - branch integration recipe (M0)
- `phase-p1-high-workstreams.md` - per-workstream fix approaches, acceptance, effort
- `phase-p2-p3-medium-low.md` - module batches (210 MEDIUM) and themed sweeps (389 LOW)
- `verification-and-rollout.md` - regression matrix, CI gates, risks, rollback
- `progress.md` - weekly fixed/remaining snapshot
- `findings-ledger.csv` - all 673 findings with post-pull coordinates, status and fix commits
- `plan-data.json` - machine-readable mapping used to generate the plan document
- `PAA_Audit_Remediation_Plan.docx` / `.pdf` - the generated full plan document, removed from
  the repository for clone-size reasons (#100); the markdown files above are the source of record

## Definition of done (every finding)

1. Regression test reproduces the defect (red on pre-fix code).
2. Minimal fix restoring the documented contract; public APIs unchanged.
3. Focused module suite + shared regression matrix green.
4. Ledger row annotated with the fix commit (status `FIXED-*`).
5. Commit message references the finding (path:line + short title).
