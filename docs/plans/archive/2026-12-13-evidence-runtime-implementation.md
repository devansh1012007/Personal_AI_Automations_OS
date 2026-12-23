> **Status:** ARCHIVED 2026-12-19 — fully executed; all five wave gates merged (PRs #12-#18); see docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md.
# Plan: Implement the PAA Evidence Runtime specs — resume campaign 20261204-evidence-runtime

- Status: CLOSED — all five wave gates merged (PRs #12, #13, #14, #15, #16, #17); close-out PR #18; evidence anchor: docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md (coverage table, gate table, final gate state main `3d74f34`, ruff 0 / mypy 0 (267 files) / pytest exit 0).
- Tier: L
- Repo state: branch `main`, commit `d1772bd`, date 2026-12-13 (local clone fast-forwarded from stale `8f9ff37`; clean tree; matches origin/main)
- Spec: `NEW_PRODUCT_SPEC.md` (repo root, 677 lines, 2026-12-04) — primary; later-phase specs mapped gated: `docs/plans/2026-11-27-multi-user-design.md`, `docs/ROADMAP.md` H4/H5, NPS P2/§10/§11/§13.3
- Operator / agent: operator / Z.ai following the `repo-planning-discussion` skill (planning-only; no code changes inside this skill)
- Staleness rule: if the repo has moved on the files listed in section F, re-verify sections C and F before acting. Baseline facts below were verified at `d1772bd` on 2026-12-13.

## A. Problem, goal, success criteria

- Problem (why now): `NEW_PRODUCT_SPEC.md` (NPS) is the current product direction; its implementation campaign (`docs/agent-ops/archive/20261204-evidence-runtime/`) stalled after Wave 1 when the audit+remediation campaign took the tree (2026-12-05..12, PRs #8–#11, all merged, campaign CLOSED). Recon found Wave 1 actually **executed** (landed via checkpoint `bcc030c` 2026-12-07 + `1abefe2`/`a887bf5`) but the campaign's ledger and W1 reports were never updated (still "IN-PROGRESS, files_changed: 0") — the campaign's own registration is stale, and Waves 2–5 were never dispatched. [FACT docs/agent-ops/archive/20261204-evidence-runtime/01-work-ledger.md; reports/w1-impl/*]
- Goal: close the remaining NPS P0/P1 gaps in verified waves (per the repo's paa-agent-ops protocol), reconcile the stalled campaign's registration, and map the later-phase specs (P2, multi-user, ROADMAP H4/H5) behind their stated gates.
- Success criteria (observable, per NPS acceptance lines):
  - P0.2: a real named harness adapter registered with version range, env allowlist, capture tier, known-bypass notes, and an opt-in integration job. [NPS:212-231]
  - P0.4: the four profile names map to actual enforcement points; policy decisions record profile/digest/target/source. [NPS:244-260]
  - P0.5: eval pinning (harness version, model/provider/system) + scored adversarial tasks. [NPS:262-272]
  - P1.1: a GitHub Action that verifies a bundle, fails closed, never merges. [NPS:284-292]
  - P1.3: versioned `paa-report/1` (CLI text + JSON schema + Markdown). [NPS:309-316]
  - P1.4: an independent review stage over the final diff producing structured findings. [NPS:318-320]
  - P1.5: `false_blocks` and `review_time_ms` measured (the 2 remaining of 6 metrics). [NPS:322-330]
  - §6.2: the 11-item run summary renderer exists in order; §6.1 first-run path completes its 7 steps; §6.3 six states fully pinned incl. exit codes 4/5/6. [NPS:359-386]
  - Every wave: `ruff` 0, `mypy` 0, full pytest green, `scripts/status.py --write` regenerated, CI green on main.
- Non-goals (D7, mission OUT list verbatim): IDE/editor; hosted factory; generic scheduler; agent-marketplace value; compliance cert; guaranteed all-agent compatibility; guaranteed mid-thought resume; full RBAC/compliance admin; collaborative IDE / multiplayer editor / remote daemon fleet; NPS §10 pilot criteria and §11 open decisions (operator-gated, recorded not implemented); P2 items (paid-demand-gated); multi-user (G1-gated); ROADMAP H4/H5 (trial-gated).
- Constraints: extend-not-rewrite (NPS §0, §7.1 reuse list); ledger-before-effect; record formats evolve additively (`paa-record/1` keys only); `cli/main.py` exactly one writer per wave; ≤3 parallel agent jobs; repo gate order `ruff → mypy → pytest` (`.opencode/skills/paa-quality-gate`); CI is authority for service-gated suites (postgres/s3); no new dependency without a decision (no YAML lib exists; ADR-0030).
- Reversibility: two-way for tests/docs/modules (revert commits); one-way-ish for versioned contracts — exit-code/state vocabulary (already shipped), `paa-report/1`, profile vocabulary, `paa-review/1` — consumers bind to them, so they get schema-version discipline and golden tests before any consumer lands.

## B. Glossary

- T1 / T2: T1 = observed evidence (observer: manifest, git deltas, transcripts); T2 = mediated evidence (calls through PAA's proxy). Never infer T2 from T1. [NPS:20-22; src/paa/recorder/core.py:95-108]
- Capture tier: declared per-adapter label of what mediation is actually possible (T1-only vs mediated).
- Evidence bundle: portable, offline-verifiable artifact (`paa-attest/1`, signed; verify never executes content).
- PermissionMode (today): AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK + `_MODE_GRANTS` in `src/paa/core/types.py:508-548` — mode-keyed, NOT profile-keyed.
- Policy profile (spec P0.4): a named, versioned bundle of enforcement rules (read_only / workspace_write / ask_on_sensitive / ci_verify_only) that must map to real enforcement points.
- Campaign / wave / ledger: the repo's agent-ops protocol — run dir `docs/agent-ops/<run-id>/` with `00-mission.md`, `01-work-ledger.md` (source of truth for resume), per-task briefs/reports, disjoint write-sets per wave.

## C. Architecture of the codebase (the part that matters, verified at d1772bd)

- Recorder (T2): `src/paa/recorder/` — `record.py` stamps `policy_digest` (sha256 canonical JSON) on summary + `policy_config` at the `append` choke point [record.py:145-155,602-603]; `proxy.py` threads JSON-RPC `id` into `call_id` on `tool_call`/`tool_result`/`policy_denied` [proxy.py:294,406,438,459]. Residual: `verify_record` never recomputes the digest [record.py:759-837].
- Verifier: `src/paa/attest/verify.py` — six states `_derive_state` [verify.py:158-163,451-505]; CLI `src/paa/cli/attest.py` `EXIT_BY_STATE = {VERIFIED:0, VERIFIED_WITH_WARNINGS:3, POLICY_REJECTED:4, INVALID:1, INCOMPLETE:5, UNKNOWN_OUTCOME:6}` [cli/attest.py:52-59,451-453]; `_consistency_check` binds observe-bundle workspace/head/manifest vs diff [verify.py:347-448]. Residuals: exits 4/5/6 untested; consistency failure path untested; `attested-bundle-spec.md` lacks the exit-code table the code cites [cli/attest.py:46-47].
- Doctor (P0.6 landed): network-posture tri-state row [sandbox/base.py:867-902,945] + named limitation rows (ast scanner / mcp proxy / signing key / sandbox adapter) [cli/main.py:598-634]. `SubprocessSandbox.preflight()` has zero production callers (stale docstring).
- Evals: `src/paa/evals/` — `HarnessAdapter` has NO `version_range`/`evidence_tier` fields [harnesses.py:60-68]; only `recorded-fake` + `scripted-direct` registered [harnesses.py:164-201]; 5 tasks, adversarial corpus = 2 scored kinds + structural guards [evals/tasks]; `quality_summary()` measures 4/6 metrics, `false_blocks`/`review_time_ms` null with named blockers [scoring.py:355-460]; runner wire landed [runner.py:237, commit a887bf5]. `paa eval` CLI exists [cli/eval.py].
- Policy (P0.4 open): four profile names have zero enforcement points; `rg workspace_write|ask_on_sensitive|ci_verify_only src/` → 0 hits; no `paa profile` verb; no `ledger/profiles.py`; `POLICY_*` rows lack profile/digest/target/source (only `decision`/`reason`/`released_by` on the cleared path) [pipelines/builtin.py:448-460,497-533].
- CLI registration: typer `app.add_typer(...)` / `app.command(...)` at `src/paa/cli/main.py:1406-1454`; `init` pinned at file end because docs cite line numbers [main.py:1457-1464]. Single-writer rule documented in the campaign mission [00-mission.md:66-68].
- Run/summary surfaces (§6.2 open): no `run_summary` symbol anywhere; `paa record run` tail prints state/exit/duration/paths [cli/record.py:205-220]; `paa thread show` prints mandate line + segment table [cli/thread.py:378-419]. Of the 11 items only #1 (partial) and #11 (location only) exist.
- First-run (§6.1): `paa init` wizard exists (5 steps: home/storage/sandbox/provider/mode; why-comments in .env) [cli/init_wizard.py:470-545]; harness/repo selection step absent; capture-tier row absent from operator surfaces; bundle+verify work end-to-end.
- GitHub Action (P1.1 open): `.github/` has only ci.yml (6 jobs: gate/status/coverage/audit/packaging/embed-image) + deploy.yml (pages/release/images); no `action.yml` anywhere; the "Action" is a commented template in `docs/interfaces/attested-bundle-spec.md:206-230`.
- Docs conventions: `docs/plans/` and `docs/agent-ops/` are EXCLUDED from the citation lock and docssite corpus [src/paa/docsgraph.py:77-90] — a new plan .md there breaks no test. Root `NEW_PRODUCT_SPEC.md` is also outside scope_files. `scripts/status.py --check` machine-enforces the README status block (regenerate, never hand-edit).
- Conventions: gate = `.venv/bin/python -m ruff check src tests` → `mypy src` → `pytest tests/ -q`; zero-findings baseline; quote actual command+result, never claim untested passes; ≤3 parallel jobs; push green branches immediately (branches have been lost to sandbox recycle); test house style = newspaper-headline English names, module docstring stating the pinned contract, tmp_path + monkeypatch PAA_HOME fixtures, `pytest.importorskip("cryptography")` for attest.
- History: `474d457` (spec merge) → `bcc030c` (2026-12-07 checkpoint: T-001/T-002/T-004 code, 122 files, W1-IMPL reports) → audit campaign PRs #8–#11 (2026-12-09..12; 78 commits of fixes; gap-closing exceptions: `a887bf5` T-003 wire, `b8e5136` RX-12B, `9363451` FX-12) → `d1772bd`. NPS itself: zero commits in range (unchanged since 474d457).

## D. Proposed design (draft — pending Q8/Q9/Q10/Q12 answers)

Resume campaign `20261204-evidence-runtime` in place, reconcile W1, then execute the remaining waves with the original write-set discipline (re-verified):

- **W1R — reconcile + harden** (new tasks T-000, T-002R; no cli/main.py writer)
  - T-000: update `01-work-ledger.md` + `reports/w1-impl/*` + `00-mission.md` baseline block to reflect landed reality (T-001/T-002/T-004 DONE via bcc030c; T-003 DONE via 1abefe2+a887bf5; baseline refreshed to d1772bd, 6,532 passed/0 failed).
  - T-002R: pin the untested parts of the landed contracts: exit codes 4/5/6 (both CLI doors); `_consistency_check` failure path (drifted head/manifest); hostile classes path traversal / symlink / duplicate field / oversized payload; `verify_record` recomputes `policy_digest` (small code change); add the exit-code table to `attested-bundle-spec.md`; create `docs/modules/eval.md`.
- **W2 — authority + harness**: T-005 (P0.4 profiles, sole cli/main.py writer: `paa profile` verb; new `ledger/profiles.py`; POLICY_* payload additive fields; paa-ledger-event golden tests), then T-006 ∥ (P0.2 real adapter + `version_range`/`evidence_tier` on `HarnessAdapter` + opt-in CI job), then T-007 (P0.5 pinning fields `measured.*` + 7 scored adversarial tasks).
- **W3 — report layer**: T-008 (§6.2 11-item renderer in new `src/paa/report/`; wire into `record run`/`thread show`; capture-tier row; §6.1 step 3 harness selection; sole cli/main.py writer), then T-009 (`paa-report/1` versioned JSON schema + text + Markdown).
- **W4 — review + CI + tail**: T-010 (P1.4 review stage `paa-review/1`, sole cli/main.py writer), then T-011 (P1.1 GitHub Action consuming paa-report/1; fork-PR + malicious-artifact tests), T-012 (P1.5 `false_blocks` + `review_time_ms`).
- **W5 — deferred**: T-013 (P1.2 repo policy file) stays deferred until P0.4 semantics stabilize + operator go-ahead (Q11 records format as an open decision).
- **Gated-phase map (no tasks)**: P2 / multi-user / H4 / H5 recorded with their gate sentences and P0/P1 dependencies (section L).

Each wave: paa-agent-ops discipline (briefs → disjoint write-sets → per-task reports → gate `ruff→mypy→pytest` with quoted output → `scripts/status.py --write` → push green branch → PR → CI green → merge → ledger update committed). Test-count bookkeeping: baseline 6,532 passed / 245 skipped / 2 xfailed at d1772bd [FACT close-out run 2026-12-12 on this exact commit].

## E. Change list (atomic, ordered — draft; final after round 2)

| ID | File and symbol | WHAT changes | HOW | WHY (ref) | Depends | Verified by | Risk | Revert |
|---|---|---|---|---|---|---|---|---|
| T-000 | `docs/agent-ops/archive/20261204-evidence-runtime/{01-work-ledger.md, reports/w1-impl/*, 00-mission.md}` | ledger/reports updated to landed reality; baseline block refreshed | manual edit + commit | paa-agent-ops: ledger is source of truth for resume | none | review + git log | none | git revert |
| T-002R | `tests/attest/*`, `tests/recorder/*`, `src/paa/recorder/record.py::verify_record`, `docs/interfaces/attested-bundle-spec.md`, `docs/modules/eval.md` (new) | pin exits 4/5/6, consistency failure path, 4 hostile classes, policy_digest recompute; doc table; eval module doc | new tests in house style; small verify-path change | D5 tier-L: shipped contracts must be pinned | T-000 | new tests named below (H) | low | revert commit |
| T-005 | `src/paa/ledger/profiles.py` (new), `core/types.py`, `config.py`, `cli/main.py` (sole writer) | four profiles map to enforcement; POLICY_* rows gain profile/digest/target/source; `paa profile` verb | new module + additive payload fields + CLI verb | NPS P0.4 [244-260] | T-002R | profile mapping tests + ledger golden tests | med (public vocabulary) | revert |
| T-006 | `src/paa/evals/harnesses.py`, `evals/harnesses/<real>.py` (new), `.github/workflows/` (opt-in job), `docs/modules/eval.md` | real harness adapter: version_range, evidence_tier, env allowlist, MCP proxy strategy, lifecycle/cancel, known bypasses | extend HarnessAdapter dataclass + register adapter + workflow_dispatch job | NPS P0.2 [212-231] | Q8 answer | opt-in integration job + adapter unit tests | med (env/secrets) | revert |
| T-007 | `evals/{tasks,runner,scoring}.py`, `evals/tasks/*/task.json` | `measured.*` pinning (harness_version, model/provider/system) excluded from scoring hash; 7 scored adversarial tasks | additive fields + new task fixtures | NPS P0.5 [262-272] | T-006 | matrix test extension + adversarial task tests | low-med | revert |
| T-008 | `src/paa/report/` (new), `cli/main.py` (sole writer), `cli/{record,thread}.py` tails, `cli/init_wizard.py` | 11-item run summary renderer in order; capture-tier row; §6.1 step 3 | new module consumed by existing CLI tails | NPS §6.2 [359-374], §6.1 [346-357] | T-006 | renderer golden test + CLI door tests | low | revert |
| T-009 | `src/paa/report/schema*` , `attest pr` render path | versioned `paa-report/1` (JSON schema + text + Markdown) | schema file + renderer | NPS P1.3 [309-316] | T-008 | schema round-trip tests | med (versioned contract) | revert |
| T-010 | `src/paa/review/` (new), `cli/main.py` (sole writer) | independent review stage over final diff → structured findings artifact `paa-review/1`; CLI review door | new module + CLI door | NPS P1.4 [318-320] | T-002R, T-006 | review-stage tests | med | revert |
| T-011 | `.github/actions/paa-verify/action.yml` (new), docs | GitHub Action: pinned version/digest, repo trust config, commit binding, PR comment from paa-report/1, fail-closed, no merge | composite/docker action + workflow tests | NPS P1.1 [284-292] | T-009 | malicious-artifact + fork-PR tests | med-high (CI trust) | revert |
| T-012 | `evals/scoring.py` | `false_blocks` (gate-clear data) + `review_time_ms` | fill the two null metrics | NPS P1.5 [322-330] | T-005, T-010 | metric tests | low | revert |
| T-013 | `ledger/repo_policy.py` (new), `.paa/policy.*` schema | repo policy file loader (format = open decision Q11) | DEFERRED until P0.4 stable + operator go-ahead | NPS P1.2 [294-307] | T-005 + operator | schema tests | med | revert |

Trace tag convention: `PLAN:evrt:T-005` etc. in commit messages, per repo practice of task-tagged commits.
Ordering rationale: W1R pins the already-shipped contracts before anything builds on them; T-005/T-006 unblock T-007/T-012 (P0.4 gate-clear data, P0.2 adapter); report layer (W3) consumes the state contract and feeds the Action (W4); single cli/main.py writer per wave by construction.

## F. Files affected

| File | Type | Change IDs | Why | Who depends on it |
|---|---|---|---|---|
| `docs/agent-ops/archive/20261204-evidence-runtime/*` | modify | T-000 | campaign registration (excluded from citation lock) | future waves |
| `tests/attest/*`, `tests/recorder/*` | modify | T-002R | pin shipped contracts | CI gate |
| `src/paa/recorder/record.py` | modify | T-002R | policy_digest recompute in verify path | record verify CLI |
| `docs/interfaces/attested-bundle-spec.md` | modify | T-002R | exit-code table (code already cites it) | docs citation lock (in scope — must stay accurate) |
| `docs/modules/eval.md` | new | T-002R/T-006 | module doc for evals | docssite corpus (in scope) |
| `src/paa/ledger/profiles.py` | new | T-005 | profile→enforcement mapping | T-007, T-012, T-013 |
| `src/paa/core/types.py`, `src/paa/config.py` | modify | T-005 | PermissionMode/profile wiring | all policy checks |
| `src/paa/cli/main.py` | modify | T-005, T-008, T-010 (one per wave) | new verbs (profile; report wiring; review door) | docs cite line numbers (status block re-gen) |
| `src/paa/evals/harnesses.py`, `evals/harnesses/<real>.py` | modify/new | T-006, T-007 | adapter fields + real adapter | T-007, T-010, T-008 (§6.1 step 3) |
| `.github/workflows/*` (opt-in job) | new/modify | T-006, T-011 | integration job + verify Action | CI |
| `src/paa/report/` | new | T-008, T-009 | summary renderer + report contract | T-011 |
| `src/paa/review/` | new | T-010 | review stage | T-012 |
| `src/paa/evals/scoring.py` | modify | T-012 | tail metrics | eval reports |

## G. Alternatives and decisions

| ID | Decision | Options considered | Chosen | Why chosen | Why others rejected | What would change our mind |
|---|---|---|---|---|---|---|
| D1 | Scope | NPS P0+P1 / NPS all / all remaining specs | All remaining specs, anchored on root NPS; P0+P1 executable, later phases gated map | Operator choice + remark "use the spec in root of the dir" | P0+P1-only omits the operator's chosen breadth; building gated items now violates the spec's own gates | — |
| D2 | Baseline | ff-pull / read-only git show / worktree | ff-pull to d1772bd (done) | Clean tree, no local work to lose; recon needs the current tree | Read-only too slow for subagents; worktree adds scaffolding | — |
| D3 | Trigger | resume / pilot prep / roadmap only | Resume the stalled campaign | Campaign is the repo's own unit of work; its ledger says "source of truth for resume" | — | — |
| D4 | Execution | agent waves / sequential / later | Agent waves (paa-agent-ops) | Repo's enforced protocol; campaign already structured for it | Sequential wastes the wave discipline | — |
| D5 | Rigor tier | S / M / L | L | Cross-module CLI/CI/security surfaces, versioned contracts, hard-to-reverse parts | — | — |
| D6 | Plan path | docs/plans / campaign dir / custom | `docs/plans/2026-12-13-evidence-runtime-implementation.md` | Repo convention; excluded from citation lock (verified docsgraph.py:77-90) | Campaign dir would mix plan with run artifacts | — |
| D7 | Non-goals | keep mission OUT list / adjust | Keep OUT verbatim | Operator confirmed | — | — |
| D8 (pending Q9) | Campaign resume mechanics | resume in place / new dir | — | — | — | — |
| D9 (pending Q8) | First real harness | Claude Code / OpenCode / Codex / defer | — | — | — | — |

## H. Tests and validation (draft)

- Baseline (given, from the close-out session on this exact commit d1772bd, 2026-12-12): ruff "All checks passed!", mypy "Success: no issues found in 255 source files", pytest 6,532 passed / 245 skipped / 2 xfailed / 0 failed (6,779 collected), `scripts/status.py --check` green, CI ci+deploy double-green. Not re-run during planning (skill: ask first; implementation campaign re-baselines anyway).
- New tests (house style, English headline names), keyed to risks:
  - T-002R: `test_a_policy_rejected_bundle_exits_four` (exit 4), `test_an_incomplete_bundle_exits_five`, `test_an_unknown_outcome_bundle_exits_six`, `test_a_drifted_head_fails_the_consistency_check`, hostile: path-traversal (hex-name regex bypass attempt), symlink, duplicate-field, oversized-payload; `test_the_verifier_recomputes_the_policy_digest` (tampered digest → INVALID).
  - T-005: profile→enforcement mapping table (each of 4 profiles × denied/allowed capability), POLICY_* payload golden (profile digest/target/source present), `paa profile` verb doors.
  - T-006: adapter registration + version_range parse + env allowlist jail + opt-in CI job (skipped locally by design, authoritative in CI).
  - T-007: pinning fields present in report and excluded from `scoring_sha256`; each adversarial task scored deterministically.
  - T-008: 11-item order golden (exact order asserted), capture-tier row present.
  - T-009: `paa-report/1` schema round-trip + version field.
  - T-010: review stage returns structured findings for a known diff; findings are evidence, not authorization.
  - T-011: malicious-artifact + fork-PR simulations; fail-closed on missing policy conditions.
  - T-012: `false_blocks` counts a human-cleared denial; `review_time_ms` nonzero after a review stage.
- Non-test validation: `scripts/status.py --write` after each wave; CI green on the PR; the spec §10 acceptance checklist remains the operator's pilot gate (not automated here).

## I. Edge cases and failure modes (derived from this code)

| Case | Where | Expected | Handled by |
|---|---|---|---|
| Drifted git head between observe bundle and diff section | attest/verify.py `_consistency_check` | failed check → INVALID path | T-002R test |
| Policy digest tampered post-hoc | recorder record summary | verify recomputes → fail | T-002R |
| Real harness absent on machine | evals get_adapter | named refusal, never silent fake | T-006 |
| Harness bypasses proxy (direct net) | adapter known-bypass doc | labelled T1, not T2 | T-006 + existing honesty tests |
| Profile string without enforcement | profiles.py | refuse (a label that doesn't map is not a profile — NPS:252) | T-005 |
| Fork PR with crafted artifact | Action | fail closed, no merge | T-011 |
| OOM/slow gate on 2-core host | waves | ≤3 parallel jobs | wave discipline |

## J. Impact, second-order effects, compatibility

- Blast radius: `cli/main.py` line numbers shift (docs citations + README status block must regenerate — the repo already machines this); `POLICY_*` payload additive fields (ledger replay golden tests must be updated per paa-ledger-event); new modules add to mypy's 255-file count and the status block; new CI jobs extend run time.
- Backward compatibility: `paa-record/1` additive-only (no schema bump — W1 pattern proven); old bundles must still verify (verifier tests keep old fixtures green); exit codes already shipped — 4/5/6 get pinned, not changed.
- Security/privacy: P1.1 Action handles untrusted artifacts (bounded reads only, never execute — verifier already bounds); harness adapter env allowlist minimizes secret exposure; policy.yaml (deferred) refuses unknown keys.
- Second-order: profile vocabulary becomes a public contract (lock-in — mitigated by version+digest); the review stage introduces a second model call path (cost — measured by P1.5 metrics themselves); more CI jobs increase wall time.

## K. Rollout, rollback, observability

- Rollout order: W1R → W2 → W3 → W4 (each wave = branch → gate → PR → CI → merge → ledger commit); W5 only after operator go-ahead.
- Rollback: every task is a revertible commit series on its branch; the point of no return is publishing the GitHub Action to the Marketplace (explicitly NOT in scope) and any external consumer binding to `paa-report/1` (none exist yet — contract lands before consumers by construction).
- Observability: per-wave gate output quoted in task reports (repo rule: never claim untested passes); CI is the authority for service-gated suites; `paa doctor` rows (landed) are the operator's live truth surface; campaign `01-work-ledger.md` is the progress register.

## L. Risks, assumptions, open questions

| ID | Type | Description | L×I | Mitigation / verify | Owner | Status |
|---|---|---|---|---|---|---|
| Q8 | question | Which real harness first (NPS §11.1)? | blocking | operator decision; default Claude Code CLI (spec order #1) | operator | OPEN |
| Q9 | question | Resume in place vs new campaign dir? | blocking | default resume in place + reconcile | operator | OPEN |
| Q10 | question | Fold W1-residual hardening into its own W1R task? | important | default yes | operator | OPEN |
| Q11 | question | P1.2 policy file format (YAML dep vs JSON vs TOML)? | deferred to T-013 | decide when T-013 ungated; ADR-0030 says no PyYAML | operator | DEFERRED |
| Q12 | question | Opt-in CI job shape (workflow_dispatch + secret vs local-only)? | important | default workflow_dispatch + repo secret | operator | OPEN |
| R1 | risk | W1 reports/ledger stale → resume confusion | med | T-000 reconciliation first | plan | MITIGATED-BY-DESIGN |
| R2 | risk | Real harness needs credentials in CI | med | env allowlist + opt-in job + secret naming; never log values | campaign | OPEN |
| R3 | assumption | `paa-record/1` additive pattern extends to POLICY_* fields | low | W1 proved the pattern; golden tests will pin | plan | VERIFY-AT-T-005 |
| R4 | risk | cli/main.py line-number citations churn docs | low | regenerate status block per wave; keep `init` last | campaign | KNOWN |
| R5 | assumption | §6.1 step 3 (harness selection) can extend init_wizard without breaking W9B tests | low-med | read wizard tests before T-008 | plan | VERIFY-AT-T-008 |

Gated-phase map (no tasks — each behind its own gate sentence):
- NPS P2 (org identities, team policy, retention, hosted index, integrations, SSO/RBAC): gate = "conditional on paid demand" [NPS:332-340] + §10 Decision gate [NPS:585-587]. Depends on P0.1/P0.3/P0.4, P1.1/P1.2/P1.5. [FACT NPS:332-340]
- Multi-user: gate = "no team features before single-user daily use is proven (G1's spirit)" [multi-user-design.md:3-5]; lift conditions G1 green + real workload + two-user proof [:56-63]. Depends on P0/P1 golden path. Top costs: memory (high), ledger (medium), policy mode (medium) [:21-25].
- ROADMAP H4 "Reach": gate = "Start only if the trial supports it" [ROADMAP.md:133]; bullets are intent-lists with NO exit tests [:131-143]. GitHub event source additionally gated on H2.7 [ROADMAP.md:137].
- ROADMAP H5 "Platform": pipeline SDK LANDED [src/paa/pipelines/rpc_host.py:1-4; docs/modules/pipelines.md:7]; package loading + marketplace LANDED; strong-isolation-as-default + third-party security review UNDETERMINED [ROADMAP.md:145-150].
- NPS §10: 13 unchecked pilot criteria [NPS:567-583] — operator-gated, not automated.
- NPS §11: 9 open decisions [NPS:595-603] — recorded; Q8 resolves #1 for P0.2 purposes.
- NPS §13.3 deferred: no collaborative IDE/multiplayer/remote fleet/RPI platform [NPS:667-671].

## M. Decision log and discussion changelog

- D1–D7: see section G (intake round, 2026-12-13, operator via structured questions; D2 executed: ff-pull to d1772bd done).
- 2026-12-13 round 2 pending: Q8/Q9/Q10/Q12 + teach-back Q15; Q13/Q14 carry defaults (new `src/paa/report/` module; gated-map-only tail) unless overridden.
- Rejected so far: none beyond intake options recorded in G.

## N. Approval record

- Readiness checklist result: PENDING (plan not yet final; cold-read and red-team not yet run).
- Accepted risks (explicit): none recorded yet.
- Operator approval: none yet — gate not reached.
