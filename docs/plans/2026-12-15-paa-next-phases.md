# PAA Next Phases Spec (P0 to P7)

- **Status:** ADOPTED as the working plan. Phase 0 execution starts immediately; Phases 1+ are sequenced behind it.
- **Baseline:** main @ 1b534b6, 2026-12-15.
- **Sources:** the PAA Repo Audit (2026-12-15, `download/PAA_Repo_Audit_2026-12-15.md`), direct verification against the repo, `NEW_PRODUCT_SPEC.md`, and the repo's own board.
- **Provenance:** supplied by the operator 2026-12-15 together with the subagent role prompts (`investigator.md`, `planner-reviewer.md`, `coder.md`, `code-reviewer.md`, `code-optimizer.md`, `senior-review.md`, `coding-with-subs.md`, `startup-review.md`). Time figures are estimates and assume agent-assisted execution under the repo's mandatory workflow; operator time is the real bottleneck.

---

## 0. Baseline and corrections

[2026-12-18 annotation: §0.1/§0.2 are baseline-historical. P0-2..P0-8, P1 (all), P2 (minus the cost ceiling), P3 drills, P4, P5, Track B landed via PRs #21–#45; the ledger is 673/673 terminal. Open: P0-1 PAT rotation, P2-4 cost ceiling, P3-1/P3-2/P3-5/P3-6 (operator), D5/D6/D7, P6, P7.]

### 0.1 What was verified against the repo

- No effect producers exist. Nothing outside `src/paa/effects/` calls `capture_prior` or `EffectSpec`, and the coder's write tools attach no effect. `paa rollback` therefore finds nothing to compensate on a real run. Confirmed.
- RecursionGuard is unwired. It is defined and exported in `sandbox/`, but no production path uses it. Confirmed.
- No lockfile. Confirmed. `.gitignore` lacks `*.pem`, `*.key`, `credentials*.json`. `eval-integration.yml:36` installs `@anthropic-ai/claude-code` unpinned. Confirmed.
- The findings ledger has 673 rows. 599 are REMAINING, and every one of them is MEDIUM (210) or LOW (389). All 4 CRITICAL and all 69 HIGH are already fixed.

### 0.2 Corrections to the audit

- The audit says a compiled `.coverage` binary is git-tracked. It is not: `.coverage` is in `.gitignore` and absent from `git ls-files`. Drop it from the hygiene list.
  - **ORCHESTRATOR CORRECTION OF THIS CORRECTION (2026-12-15, evidence-based):** at the true baseline `1b534b6`, `git ls-files .coverage` DOES list `.coverage` and `git check-ignore -v .coverage` reports no match. The earlier check that produced "not tracked" ran against a stale local snapshot (PR #7 era checkout, 201 commits behind origin), not the baseline. The untrack fix stays in P0-2.
- The audit ran no tests, and the spec author did not re-run the suite. Test counts remain the board's claims.
- The PAT exposure cannot be verified from inside the repo. Treat it as true and rotate.

### 0.3 What this changes

- The 599-finding backlog is not the dominant risk. It is a triage problem, not a phase gate (Track B).
- The largest gap between claim and proof is undo: the product claims rollback, the machinery exists, and no producer feeds it. That is Phase 1.
- The largest gap between the product and the world is no real run and no real user (spec §10). That is Phases 3 to 6.

## 1. Sequencing logic

1. Fix what makes current claims false or unsafe (P0, P1, P2). These are cheap and unblock honest evidence.
2. Get one real run with a real harness and a real model (P3). Everything after depends on it.
3. Harden the CI enforcement path before real teams rely on it (P4).
4. Integrate with the two products studied instead of cloning them (P5).
5. Run the pilot and apply the kill gate (P6).
6. Only after the gate passes, build team features (P7).

Dependencies: P1 and P2 can run in parallel after P0. P3 needs P1 (so the real run can be rolled back) and a model key. P4 needs P3 evidence. P5 needs P3. P6 needs P3, P4 and recruited teams. P7 needs the P6 gate.

Parallel tracks:

- **Track A, recruitment (start now):** pilot recruitment has the longest lead time. Begin conversations during P1 so two candidate teams exist by the end of P4.
- **Track B, backlog triage (continuous, capped at 15% of capacity):** see section 9.

Definition of done for every phase: the repo's gate (`ruff check src tests`, `mypy src`, `pytest tests/ -q`, `scripts/status.py --check`) green, plus the phase's own acceptance tests, plus the repo's workflow of an investigation pass before and an independent review after each atomic change. A phase also ends with an artifact a third party can verify, not only a green build.

## 2. Phase 0: Safety and hygiene (1 to 2 days)

Objective: remove known exposure and make current docs and config truthful.

Work items:

- **P0-1 Rotate the PAT.** Revoke the classical token pasted into chat. Replace with a fine-grained token scoped to this one repository, contents read/write only. Owner: operator.
- **P0-2 `.gitignore`.** Add `*.pem`, `*.key`, `credentials*.json`, `id_rsa*`.
- **P0-3 Lockfile.** Introduce `uv.lock` (or pip-tools output). CI installs from it; pip-audit stays.
- **P0-4 Pin the npm package** in `eval-integration.yml:36` to an exact version at least two weeks old.
- **P0-5 F-17-07.** Add the reserved-child-env refusal to `paa record run --env` that `observe` already has. Add the parity test.
- **P0-6 Doc truth sweep.** Fix the dead citation `docs/plans/2026-11-21-pipeline-platform-spec.md:7`; change the "IN DISCUSSION" header on `2026-12-13-evidence-runtime-implementation.md`; re-mark the stale rows (H1, H3.1, H3.6) in `VISION_GAP_REGISTER.md`; owner decides the SPEC 2 APPROVED-LANDED flip.
- **P0-7 Shrink AGENTS.md.** It is 116 KB and carries the live work board. Move the board to `docs/agent-ops/`, keep AGENTS.md under 40 KB, and update the citation lock.
- **P0-8 Static test credentials.** Generate the Garage `rpc_secret` and admin token at test-env startup instead of committing them (`scripts/test-env.sh:170-206`).

Acceptance:

- Old token returns 401; new token is repository-scoped.
- CI green from the lockfile on all three install shapes.
- Parity test for P0-5 fails before the fix and passes after.
- `python -m paa.docssite --check` and the docs-references lock green.

Exit: P0 merged, with the rotation recorded in the ledger as an operator action.

## 3. Phase 1: Make undo real (1 to 2 weeks)

Objective: `paa rollback <scope>` on a real run restores the workspace, and the product's rollback claim is backed by a test that would fail if the producers were removed.

Why now: the effect registry, compensation, rollback walk and CLI are built and tested in isolation. Without a producer they are dead machinery, and the README and spec language about recoverability overstates what a user gets.

Scope in: coder file tools, the pipeline completion door, file deletion, the shell tool's honest classification, the rollback UX. Scope out: reversing external effects (API calls, MCP tools, messages, migrations). These stay reported-not-fixed by design.

Work items:

- **P1-1 Producer for coder file tools.** In `fs_write_tools.py`, before `write_file`, `edit_file` and `apply_patch` mutate, capture the prior bytes into the content-addressed store and attach an EffectSpec to the journaled call so it rides the TOOL_CALL_* payload. Ordering invariant: capture, then journal PROPOSED carrying the effect, then mutate, then COMPLETED. The effect must be durable before the mutation (the ledger-before-side-effect rule).
- **P1-2 file_delete kind.** Add the effect kind and a compensation that recreates the file (bytes and mode). This is a payload schema bump: versioned, with goldens and the replay-total property test, per the repo's conventions.
- **P1-3 Shell tool classification (decision D1).** Shell effects are not statically knowable. Recommended: record a workspace manifest hash before and after each shell call; on drift, record a coarse `workspace_drift` effect referencing the pre-call snapshot; `paa rollback --coarse` restores it, and plain `paa rollback` reports it as unreversed. Alternative: classify shell calls as irreversible-unknown and stop there.
- **P1-4 Pipeline completion door.** `rpc_host.py:1160` and `pipelines/sandboxed.py:276` accept optional child-declared effects, validate them against the workspace jail, and refuse any effect pointing outside it.
- **P1-5 Rollback UX.** `paa rollback` defaults to a dry run that prints the plan newest-first, the irreversible calls and their owners; `--yes` executes.
- **P1-6 Limits and edge cases.** Configurable per-file capture cap; an over-cap mutation under a rollback-required profile is refused, otherwise recorded as irreversible with the reason. Symlinks are captured as links, never followed. A per-path lock covers concurrent writers. Binary files are captured byte-exact.
- **P1-7 Structural guard.** A test enumerates every tool flagged mutating and asserts each attaches an effect or is explicitly classified irreversible. A new mutating tool without a decision fails CI.

Acceptance (all testable):

1. End to end: a coder run creates, edits, patches and deletes files; `paa rollback` returns the workspace manifest hash to its pre-run value.
2. `kill -9` between capture and mutation, and between mutation and COMPLETED: recovery reports each truthfully, with no phantom effect and no lost effect.
3. `kill -9` mid-rollback: re-running settles each effect exactly once (extend the existing chaos drill to real producers).
4. A file changed by someone else after the run: compensation refuses with a named digest-mismatch reason and never overwrites.
5. An MCP or skill call in the same scope is listed as irreversible and not attempted.
6. The P1-7 guard fails on a deliberately added unclassified mutating tool.
7. Capture overhead measured and recorded (assumption: under 10% on files up to 1 MB; revise to the measured number).
8. README and docs carry a coverage matrix (what is reversible, what is not) instead of general recoverability language.

Exit: a recorded demo run followed by a successful rollback, with a verifying bundle for both.

## 4. Phase 2: Containment honesty (1 week, parallel with P1)

Objective: every claim about isolation matches the weakest backend in use, and no unattended run silently degrades.

Work items:

- **P2-1 Refuse silent degrade.** When `auto` can only select the subprocess backend and the run is unattended (daemon, CI, automation), refuse unless `PAA_ALLOW_PROCESS_SANDBOX=1` is set explicitly. Interactive runs keep the warning.
- **P2-2 Record the isolation level** in the mandate and the evidence bundle, and render it in `paa doctor` and the report as "advisory containment" for the process backend.
- **P2-3 RecursionGuard.** Wire it into the session spawn path with a depth carried in the child environment, or delete it and state that the delegation graph is the guard. Recommended: wire it, with a test that a child spawning past the limit is refused.
- **P2-4 Quotas.** Add a per-run tool-call rate limit and an optional cost ceiling to the mandate budget, enforced as a deterministic policy refusal.
- **P2-5 API authentication (decision D2).** Recommended: gate-clearing and task-submit endpoints require a bearer token stored at `PAA_HOME` mode 0600, even on loopback, because any local user can otherwise approve a gate. With `PAA_ALLOW_NON_LOOPBACK=1`, refuse to start without `PAA_API_TOKEN`.
- **P2-6 The two open policy decisions** (AGENTS.md, the operator rules section). Recommendations:
  - Reorder the lockdown egress check so it is reachable. The recorded refusal reason is part of the evidence and should be the true one.
  - Adopt the four pattern widenings (`git push -f`, `rm` flag spellings, `DELETE FROM public.users`, `TRUNCATE`), measure the new false_blocks metric on the P3 run, and relax any that produce false blocks.

Acceptance:

- An unattended run with only the process backend refuses by name; with the explicit flag it runs and the bundle says advisory.
- Recursion limit test passes; quota tests refuse deterministically with a ledger record.
- Approving a gate without the token fails; with it succeeds.
- Golden tests updated for the reordered refusal.

## 5. Phase 3: First real run and the open decisions (1 to 2 weeks, operator-gated)

Objective: close the G1 gap with a real harness, a real model and a real repository, and make the nine owner decisions.

Preconditions: P1 merged (so the run can be rolled back); a working model key (the previous attempt was blocked by a 403 on paid models); one of the operator's own active repositories as the target.

Work items:

- **P3-1 Run the G1 run book** (`docs/operations/2026-11-09-next-spec/g1-decision.md`) with the claude-code adapter. Capture cost, the ledger export and the request-to-MUTATION_COMMITTED evidence the board lists as missing.
- **P3-2 Golden path under PAA.** Explicit mandate and policy digest; T2 mediation events proven to flow through the proxy; the final diff and test evidence bound to the bundle.
- **P3-3 Failure drills.** Force a process kill and confirm a valid partial or final record with a truthful outcome. Flip one signed byte and confirm verification fails. Run a non-cooperating harness and confirm it is labelled T1, never fully mediated.
- **P3-4 Clean-machine verification.** Verify the bundle in a fresh container or VM with no PAA settings, network or model.
- **P3-5 Reviewer test.** One person who did not run the task reads the report and answers a fixed set of five questions: what was requested, which policy applied, what was observed, what remains unknown, whether the bundle was altered. Time the reading.
- **P3-6 Live-server pass.** Run `scripts/live_server_pass.py` against the compose stack and file the report.
- **P3-7 Decide the nine §11 questions** (table below), recorded as ADRs.

Recommended defaults for the §11 decisions (owner confirms; each is a hypothesis):

1. Initial harness: Claude Code first (adapter exists); the Factory droid CLI second (see P5). Revisit after pilot-team interviews.
2. Signing trust model: user-managed local keys for the pilot; OIDC/Sigstore deferred to P7.
3. Capture tier: T1 acceptable for exploratory work; T2 required for any change a repository policy marks privileged.
4. Repository identity: origin remote URL plus root commit hash; worktrees resolve to the main repository identity.
5. Required checks: declared in the repository policy file, command and version pinned there.
6. Retention: 90 days local and in CI artifacts, configurable.
7. Redaction: secrets scanner before signing; the redacted classes are listed in the bundle.
8. Remote execution: no. Local runner plus CI until a pilot demonstrates need.
9. Buyer: platform engineering or security lead as the working hypothesis; validate in the P6 interviews before spending on packaging.

Acceptance: spec §10 boxes 1 to 10 closed with evidence links (boxes 11 to 13 close in P6). The evidence pack lives under `docs/operations/<date>-g1-evidence/`.

Gate G-A (go or no-go). Go if a real task completed, the bundle verified on a clean machine, and the reviewer could answer all five questions. If the run fails, the output is a fix list ordered by what broke, and P4 to P6 wait.

## 6. Phase 4: CI enforcement hardening (1 to 1.5 weeks)

Objective: a team can rely on the bundle gate in CI without a PR author being able to bypass it.

Work items:

- **P4-1 `paa verify --expect-head <hash>`** (A-009). The verifier takes the expected ledger head from a trusted source (base-ref file, signed PR annotation or dispatch input). A valid bundle for the wrong run is refused.
- **P4-2 workflow_run pattern.** Run verification from a workflow executing on the trusted default-branch context, consuming the PR's bundle as an artifact, and reporting through a required check. A PR editing its own workflow can no longer bypass the gate.
- **P4-3 Test the shape.** Extend `tests/ci/test_workflow_shape.py` to assert no `pull_request_target`, SHA-pinned actions, least-privilege permissions and the trusted-context property.
- **P4-4 Marketplace readiness checklist** (not publication): security review of the action, versioning and docs. Publish only after P6 shows demand.

Acceptance:

- A bundle with a different head exits non-zero with a named reason.
- A test PR that edits the workflow file still fails the required check.
- Existing CI jobs stay green on all three shapes.

## 7. Phase 5: Integration spikes (3 to 5 days each, time-boxed)

Objective: learn what PAA can actually claim underneath each product, instead of cloning either. Spec §13.2 already requires this before any integration is advertised.

### 5A: Factory droid CLI as a harness

- Install in a scratch environment. Download and inspect the installer instead of piping it to a shell, matching the repo's own supply-chain rule.
- Questions to answer with a version-pinned test: can `paa record run -- droid` wrap the process under a SandboxSession; which tool calls route through the MCP policy proxy; whether BYOK and local models work; which filesystem and network operations stay outside the proxy; how cancellation and process ownership behave under double supervision; how its AGENTS.md handling interacts with PAA's.
- Deliverable: a coverage report stating T1 and T2 per capability, plus a harness adapter with `version_range` and `evidence_tier` if the spike succeeds.

### 5B: HumanLayer CodeLayer

- Identify the exact launch path: the `hld` daemon starting Claude Code sessions, and the plugin that mirrors prompts, tool calls and approvals.
- Evaluate three wrappers: PAA as an MCP server or hook inside a CodeLayer session; wrapping the daemon; wrapping the Claude Code process it launches.
- Confirm whether PAA's deterministic policy and a user's click-approval can coexist without double prompts, and that a user approval cannot override a hard limit.
- Deliverable: a version-pinned test and a one-page statement of what is and is not covered.

Kill criteria (both): if more than T1 evidence cannot be obtained without breaking the host product's own approval or session behavior inside the time box, publish the findings and stop. A negative result is a valid deliverable.

Exit: two integration guides (or two documented non-integrations). These double as distribution assets and design-partner entry points.

## 8. Phase 6: Pilot and the kill gate (2 to 6 weeks)

Objective: find out whether anyone outside this repository uses the evidence workflow repeatedly and will pay for it.

Work items:

- **P6-1 Recruit two design-partner teams** matching spec §2.1 (about 5 to 50 engineers, at least two agent tools in use, regular AI-generated diffs). Outreach starts in Track A, not here.
- **P6-2 Pre-register metrics** before the pilot: median time to review an AI-generated PR (baseline versus with PAA), time to investigate a questionable change, false_blocks, bundle verification failures, and the number of runs per week per team.
- **P6-3 Instrument.** Use the existing six quality and cost metrics and the 11-item run summary; add nothing new unless a pilot team asks.
- **P6-4 Run at least two weeks per team** with weekly check-ins and a recorded interview at the end. Record what they ignored as well as what they used.
- **P6-5 Willingness to pay.** Test a per-seat team price against a per-repository price with each team, per spec §9.2, without charging on both dimensions at once.
- **P6-6 Pilot report** that closes spec §10 boxes 11 to 13.

Gate G-B (kill or continue). Continue only if at least two teams used it repeatedly and at least one is willing to pay. If not, choose before building more: narrow to the CI verifier alone, release the runtime as open-source tooling, or pause. Record the decision and the evidence.

## 9. Track B: backlog triage (continuous, capped at 15% of capacity)

The 599 REMAINING findings (210 MEDIUM, 389 LOW) are a triage problem, not a roadmap. Sweeping all of them is activity that can look like progress.

Rules:

1. Fix on touch. When a phase modifies a module, close that module's open findings in the same change.
2. Prioritize by boundary. First the MEDIUMs in security-boundary modules: sandbox, policy, ledger, effects, attest, verify, recorder. Target: zero open MEDIUMs there by the end of P4.
3. Judgement triage before any sweep. Run the LOW "judgement triage" sweep first and close findings as won't-fix with a stated reason where no user is affected.
4. Generate, do not hand-maintain. The docs-drift lows should be eliminated by generation (the docs site and citation lock already exist), not corrected one by one.
5. Report the right number. Track open MEDIUMs in boundary modules, not total REMAINING.
6. Deferred memory items (summarizer wiring, ranker memoization, extraction observability, `PAA_MEMORY__*` docs, `/memory/signals` parity, config-to-extractor test) wait until a pilot team actually uses memory.

## 10. Phase 7: Team product (conditional on gate G-B)

Entry criteria: G-B passed. Not before.

Candidate scope, in priority order from the spec's P2 list:

1. Authenticated organization identity and OIDC/Sigstore-backed provenance, replacing local-key trust.
2. Team policy distribution and signer trust-root management.
3. Audit retention and export (OpenTelemetry export is a likely first ask, based on what Factory's enterprise docs describe).
4. A small reviewer and evidence view that a reviewer can open from a PR. Not a collaborative workspace.
5. Integrations (GitLab, Linear, Slack) only for design partners that name them.

Explicit non-goals, restated: a collaborative agent IDE, a multiplayer prompt editor, a mobile or web session console, a remote daemon fleet, a shared design-document editor, a marketplace with payments, ambient and multimodal bridges. Each pulls PAA into a crowded category against better-funded products and does not strengthen the evidence claim.

Hosted control plane: only if local plus CI workflows demonstrably create demand, storing index metadata and status, not source, prompts or credentials.

## 11. Decisions owed by the operator

- **D1** Shell tool effects: coarse drift snapshot or irreversible-unknown (P1-3).
- **D2** API gate-token policy (P2-5).
- **D3** Lockdown egress check: reorder or delete (P2-6).
- **D4** The four pattern widenings (P2-6).
- **D5** The nine §11 product decisions (P3-7).
- **D6** Target repository and model for the first real run (P3).
- **D7** SPEC 2 approval flip.

## 12. Risks and what could make this plan wrong

- **Operator capacity.** One person with coursework and other active projects is the constraint. If capacity is under 10 hours a week, expect P0 to P3 to take roughly twice the estimate; do not add scope to compensate.
- **Model access.** G1 stalled once on blocked paid-model access. Secure the key before scheduling P3.
- **Recruitment lead time.** If no pilot team exists by the end of P4, P6 slips regardless of engineering speed. Track A is the mitigation.
- **The real run may fail.** This is the point of P3. A failure is data and produces a fix list; it is not a reason to skip the run.
- **Assumption risk.** The buyer, the harness choice and the capture-tier defaults are hypotheses. The pilot exists to disprove them cheaply.
- **Scope creep toward the clone plan.** Any proposal to build UI, hosted infrastructure or Slack and Jira integrations before gate G-B should be treated as a change to the spec, not as a task.

## 13. Summary timeline (estimate)

- Week 0: P0, and Track A begins.
- Weeks 1 to 2: P1 and P2 in parallel.
- Weeks 3 to 4: P3 and gate G-A.
- Weeks 4 to 5: P4.
- Weeks 5 to 6: P5.
- Weeks 6 to 10: P6 and gate G-B.
- After G-B: P7 only if the gate passes.

About ten weeks to the first real evidence about whether anyone wants this. Every earlier phase exists to make that evidence trustworthy.

---

## Appendix A — orchestrator's evidence reconciliation (2026-12-15)

- Baseline re-verified directly: local main fast-forwarded to `origin/main` @ `1b534b6` (the sandbox had restored a stale local snapshot 201 commits behind; nothing was lost — the remote carried the full campaign history). Tree clean, no stashes.
- AGENTS.md measured 116,535 bytes at the baseline (the "116 KB" claim holds).
- Board-recorded baseline gate (pre-edit, 2026-12-15): ruff → All checks passed; mypy → Success in 267 source files; pytest → 7,353 collected = 7,105 passed / 246 skipped / 2 xfailed / 0 failed; `scripts/status.py --check` green. CI 17/17 on PRs #16/#17.
- `.coverage` tracking: see the correction-of-the-correction note in §0.2. It IS tracked at `1b534b6`; P0-2 untracks it.
- venv: `/home/z/my-project/venvs/paa` (pytest 9.2.0 / mypy 2.4.1 / ruff 0.17.6 — same versions CI resolves). uv 0.13.12 available for P0-3.
- Deviations kept honest: P0-6's SPEC 2 flip stays with the owner (D7); P0-1 stays with the operator.

## Appendix B — plan review objections and resolutions

Independent review: W0-REV-PLAN, 2026-12-15, verdict **APPROVE WITH CHANGES** (0 BLOCKER / 2 MAJOR / 8 MINOR / 2 NIT; 27 claims audited, all load-bearing P0 claims verified true). Full report: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-plan-review/W0-REV-PLAN.md`. Dispositions:

| Finding | Severity | Disposition | Resolution |
|---|---|---|---|
| F-001 P2-3 acceptance can pass today (compose/DelegationGraph already enforce depth) | MAJOR | AMEND for the P2 run | P2-3 re-scoped to the cross-process session-spawn boundary only, fail-first evidence required, one sentence reconciling the guard with `DelegationGraph`/`MAX_COMPOSITION_DEPTH`. Recorded for the future P2 brief. |
| F-002 P0-7 board move de-locks the citation lock | MAJOR | DECIDED: option (c) | Deliberate de-locking with documented reason: `docs/agent-ops/` exclusion is the repo's own category decision ("run trail — rows rot by design"); BOARD.md's semantics are exactly that category. Mitigations: the 4 in-scope board citations are re-anchored to `docs/agent-ops/BOARD.md:NN` (still lock-validated from the docs/Audit side); the AGENTS.md stub is ≤3 content lines so `AGENTS.md:566-571` breaks mechanically and forces re-anchor (fail-loud, per W0-INV-02 §1c); the lock test's exclusion comment names BOARD.md explicitly. Rejected: (a) lock extension (re-anchor cost on every row update defeats the board's purpose); (b) `docs/board.md` (would put run-trail content inside the locked/docssite-rendered corpus). |
| F-003 P0-6 "H1/H3.1/H3.6" are roadmap ids, not register row ids | MINOR | RESOLVED with mapping | Mapping (W0-INV-02 §2c, evidence-carrying): H1 → VISION_GAP_REGISTER line 37 "Real-model end-to-end task (Horizon 1 exit)"; H3.1 → line 30 "Attested change bundles + offline verify"; H3.6 → line 31 "Agent evaluation"; plus the stale doc-truth paragraph at line 9. Content-level acceptance added: each re-marked row names the delivering wave (EVRT, PRs #12–#17). |
| F-004 P0-2 bullet omits the .coverage untrack | MINOR | RESOLVED | T-102 brief carries the untrack explicitly; `.coverage*` (plus `coverage.xml`/`htmlcov/`) added to `.gitignore` so the binary cannot silently return (blessed rider, deviation noted in ledger). |
| F-005 P0-3 "CI installs from it" underdetermined (7+ install sites) | MINOR | DECIDED | T-202 scope: the three gate-matrix shapes + the shared install step consume the lock; the gate-tooling step stays pyproject-derived (recorded exception); `deploy.yml`/`eval-integration.yml`/Dockerfile installs named as explicit exceptions deferred to a later phase. Acceptance extended: "every listed install site consumes the lock or is named as an exception." |
| F-006 P0-8 covers Garage but not SeaweedFS static keys | MINOR | DECIDED: out of scope | Plan P0-8 names Garage only; SeaweedFS keys are localhost-only test-server identity creds — recorded as an out-of-plan discovery for Track B triage, not slipped into T-102. |
| F-007 P2-1 "unattended" undefined | MINOR | AMEND for the P2 run | P2-1 to define the signal as explicit entry-point opt-outs (daemon, `paa record run` in CI, automation mode), not environment sniffing. |
| F-008 P1-7 guard covers built-in registry only | MINOR | AMEND for the P1 run | Guard asserts default-set coverage; docs carry the custom-set caveat. |
| F-009 P1-4 anchor drift (sandboxed.py:276 vs :279) | NIT | Noted | Implementer anchors on the call, not the number. |
| F-010 P0-4 has no catching test | MINOR | RESOLVED | Structural pin test added to T-102 (new `tests/ci/test_eval_workflow_shape.py`, house style of `test_workflow_shape.py`); pin presence enforced, not remembered. |
| F-011 §0.2 first correction factually wrong | NIT | Already annotated | Appendix A + §0.2 carry the final truth; no action. |
| F-012 P4-3 lists assertions that already exist | MINOR | AMEND for the P4 run | P4-3 rewritten to target the `workflow_run` pattern's new properties (workflow-file authenticity, artifact provenance, required-check reporting); the existing four stay as regression guards. |

Investigation-sourced decisions (W0-INV-01 §5): T-101 = Option A (CLI-door parity mirroring `observe` byte-for-byte, using the canonical `paa.sandbox.base.RESERVED_CHILD_ENV`) **plus blessed Option B** (refusal belt inside `RecorderCore.record` before the merge at `core.py:291`, write-set expanded accordingly); Option C (`build_child_env` choke point) deferred to its own DEEP task — it changes behavior for every sandbox consumer and needs its own caller audit. T-102 = Option A for P0-2 with the `.coverage*`/`coverage.xml`/`htmlcov/` rider; Option A + structural pin test for P0-4; Option A (write-once generated Garage secrets under `/tmp/paa-test-env/`, preserving the data-survives-`down` invariant) for P0-8.
