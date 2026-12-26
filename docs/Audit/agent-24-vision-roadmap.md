# Agent 24 — Vision, Roadmap Gap Analysis & Agent Evaluation

Audit of PAA at `/tmp/paa-full-audit/repo` (read-only). Task W5-24: reconcile
`docs/VISION.md` and `docs/ROADMAP.md` against the actual implementation, audit the
agent-evaluation harness (`src/paa/evals/`, `tests/evals/`, `evals/`), and collect raw
input for the orchestrator's Immediate/Next/Strategic roadmaps.

---

## Scope assigned

Per the skill file: `docs/VISION.md`, `docs/ROADMAP.md`, `docs/plans/`,
`docs/plans/archive/2026-11-09-next-spec.md`, `src/paa/evals/`, `tests/evals/`, `examples/`,
`evals/`, plus `docs/adr/README.md` + ADR statuses and README status sections;
verification of other agents' cross-references; missing-capability hunt; kill-criteria
check.

## Files actually reviewed (exact list, with LOC)

All line counts via `wc -l` on the current checkout. LOC = physical lines.

**Vision/roadmap/README docs**
- `docs/VISION.md` — 968 (read in full)
- `docs/ROADMAP.md` — 244 (read in full)
- `README.md` — 367 (read in full, both status sections)
- `docs/adr/README.md` — 107 (index + which-ADR-have-bodies note)
- `docs/reviews/2026-11-09-composability-review.md` — 70
- `docs/operations/2026-11-09-next-spec/s1-report.md` — 262
- `docs/operations/2026-11-09-next-spec/g1-decision.md` — 101

**Plans/specs**
- `docs/plans/archive/2026-11-09-next-spec.md` — 282 (read in full)
- `docs/plans/2026-11-21-next-spec-2.md` — 342 (SPEC 2: §0 truth register, §1–2, §4
  W5 close, §6 W7 rows, §8 W9, §9 rules, §12–13 appendices)
- `docs/plans/archive/2026-11-21-pipeline-platform-spec.md` — 493 (header/§0; ADR-0055
  cross-checked)
- `docs/plans/2026-11-27-polish-roadmap.md` — 93
- `docs/plans/2026-11-27-multi-user-design.md` — 72
- `docs/plans/archive/w3-w5.md` — 901 (header/status only)
- `docs/plans/archive/w6-w7-w9.md` — 378 (header/status only)
- `docs/plans/archive/2026-11-09-next-spec-revised.md` — 248 (N3.1/N3.2 rows)

**ADRs**
- `docs/adr/0053-acp-v1-minimal.md` — 161; `0054-effect-registry-v1.md` — 184;
  `0055-paa-pipeline-1-frozen.md` — 144; status headers of 0045/0050 spot-checked;
  on-disk ADR set confirmed against `docs/adr/README.md:74-81` (index-only rows:
  0001–0014, 0016, 0018 — matches the `ls docs/adr/` listing).

**Evaluation harness (primary scope)**
- `src/paa/evals/__init__.py` — 65; `tasks.py` — 370; `harnesses.py` — 199;
  `scoring.py` — 327 (docstring/contract + first 120 lines line-by-line; API surface
  via grep); `runner.py` — 496 (read in full)
- `evals/harnesses/recorded_fake.py` — 164 (read in full);
  `evals/harnesses/scripted_direct.py` — 165 (behavior via adapter description and
  matrix-test assertions)
- `evals/tasks/` — 5 task dirs each with `task.json` / `workspace/` / `tests/` /
  `solution/` (listing + `palindrome-guard/task.json` read)
- `tests/evals/conftest.py` — 52; `test_tasks.py` — 201; `test_scoring.py` — 310;
  `test_matrix.py` — 155 (read in full); `test_eval_runner.py` — 218 (read in full);
  `test_harnesses.py` — 92; `test_cli.py` — 57
- `src/paa/cli/eval.py` — 238 (docstring + command surface)

**Implementation verified against roadmap claims (targeted reads)**
- `src/paa/coder/journal.py` — 561 (head, ledger-before-effect contract)
- `src/paa/coder/workspace.py` (head, path jail), `src/paa/coder/hooks.py` (head,
  in-process), `src/paa/coder/loop.py` (cancel paths, lines 259–301)
- `src/paa/ledger/mandate.py` — 394 (v1 payload, basis, strict mode)
- `src/paa/runtime.py` — 977 (submit refusals at 290–349; composition root 680–749)
- `src/paa/cli/main.py` — 1395 (doctor rows 430–484, `paa ledger` 221–263, typer
  registrations 1300–1363)
- `src/paa/cli/init_wizard.py` — 491 (head 1–70)
- `src/paa/pipelines/compose.py` — 861 (head 1–120 + `default_host_runners`
  755–779); `src/paa/cli/pipeline.py` composition door 604–689
- `src/paa/effects/registry.py` — 203 (head); `tests/effects/test_rollback.py` (304),
  `test_rollback_chaos.py` (208) — test names and assertions
- `src/paa/attest/bundle.py` — 897 (head, format + honesty properties);
  `tests/attest/test_verify.py` — 733 (tamper matrix)
- `src/paa/recorder/record.py` — 653 (head 1–50, chain construction + honesty block)
- `src/paa/acp/` — server 490, client 666, protocol 275, fs 145; `tests/acp/`
  listing + `fake_agent.py` head; `docs/agent-ops/.../w7-impl/W7-IMPL-07-acp.md`
- `src/paa/thread/` — engine 508, handoff 310, harness 176, journal 225, record 316;
  `tests/thread/` test names
- `src/paa/core/types.py` — 728 (PermissionMode 495–554)
- `src/paa/daemon.py` — 483 (allocation loop 260–311)
- `src/paa/context/allocator.py` — 423 (claim site 270)
- `src/paa/ledger/recovery.py` (snapshotter protocol 47–62, skip paths 988–997,
  1323–1354)
- `src/paa/models/base.py` (ModelResponse usage fields 505–540),
  `src/paa/models/openai_compatible_provider.py` (usage parse 142–149)
- `examples/` — `tdd-loop/pipeline.toml` + `pipeline.py` head; `buggy_calc/`,
  `shell-pipeline/`, `tree-of-thought/` listings

**Operations reports**
- `docs/agent-ops/archive/20261109-next-spec/reports/w7-impl/W7-IMPL-05-evals.md`,
  `W7-IMPL-07-acp.md` (heads); `w3-impl/W3-IMPL-01-N3-1.md`,
  `W3-IMPL-02-N3-2.md` (grep evidence); campaign directory listings.

Not reviewed (out of scope / other agents): `src/paa/storage/**` internals,
`src/paa/memory/**` internals, TUI internals, MCP server internals, CI workflows
beyond existence.

## Execution paths traced

1. **Roadmap commitment → code → proving test**, per item (see reconciliation
   table). Deepest traces: H1.2 (coder→ledger: `coder/journal.py` PROPOSED→execute→
   COMPLETED ordering, discriminator `session:call_id:kind`, chaos suite, 20/20
   drill evidence at `s1-report.md:119-138`); H1.4 (mandate: `ledger/mandate.py`
   v1 payload + `runtime.py:733-782` submit-time stale-policy/strict-mode refusals +
   `cli/main.py:959-975` doctor basis counts); H3.1 (attest: `attest/bundle.py`
   format, `tests/attest/test_verify.py:171-245` one-byte-flip matrix);
   H3.6 (evals: `evals/runner.py` run_pair/run_matrix → `scoring.py` four checks →
   `tests/evals/test_matrix.py` 2×5 acceptance).
2. **Eval pair lifecycle**: workspace layout → baseline manifest snapshot →
   mediated (RecorderCore) or observed (ObserverCore) run → post-snapshot →
   forbidden/intent scoring → PytestRunner suite → bundle verification (verify_record
   + verify_bundle) → `PIPELINE_RUN_COMPLETED` corpus row (`evals/runner.py:313-455`,
   `237–282`).
3. **Fake-harness honesty chain**: `harnesses.py:31-35` ("scripted fixtures") →
   `recorded_fake.py:1-32` (plays a cooperating harness through the `paa record
   proxy` MCP loop) → matrix test asserting the spread (mediated 5/5, naive 2/5
   with three different breach reasons, `test_matrix.py:70-118`).
4. **Composition door**: `paa pipeline run --pipeline manager` →
   `cli/pipeline.py:680-765` → `compose.py run_composition` with
   `default_host_runners` (`compose.py:832-859`) — traced to the stub-runner fact
   (F-24-08).
5. **Recovery/snapshotter wiring**: `runtime.py:685-690` constructs `RecoveryEngine`
   without a snapshotter → `recovery.py:988-997` logs `checkpoint_skipped`
   (F-24-09).
6. **Allocator wiring**: `daemon.py:266-311` tick (gated off by default) →
   `orchestrator.run_allocation` → `context/allocator.py:270` claim on
   `workers:alloc` — no enqueue site exists anywhere in `src` (F-24-12).
7. **Usage/cost path**: providers parse `usage`
   (`openai_compatible_provider.py:153-157`) into `ModelResponse`
   (`models/base.py:511-519`) → grep for consumers outside `models/` returns
   nothing; corroborated by `g1-decision.md:70-74` (F-24-07).
8. **Status-claim verification**: ROADMAP "Not true yet" vs code; VISION Horizon 0
   ACP claim vs README claim vs `src/paa/acp/` existence; polish-roadmap DESIGN
   status vs `src/paa/cli/init_wizard.py` + `tests/cli/test_init.py`.

## Findings

### [F-24-01] ROADMAP "Where things stand" contradicts the implemented state
- Severity: Medium
- Confidence: confirmed
- Category: docs
- Component: docs/ROADMAP.md
- Location: `docs/ROADMAP.md:43-58` (the "Not true yet" list), stale snapshot at `docs/ROADMAP.md:30-35`
- Root cause: The section was written against commit `4ac96db` (pre next-spec Wave 2) and was never re-measured or rewritten after Waves 2–9 landed, despite ROADMAP.md:34 telling readers to re-measure and the SPEC 2 §9 rule that a landing commit flips the rows it satisfies.
- Trigger: Any reader reconciling ROADMAP against the tree.
- Expected: The status section matches the code (the repo's own pitch is "Honesty over hype", `docs/VISION.md:359-360`; doc-truth item H1.7).
- Actual: Of the four "Not true yet" bullets, at least three are now false: (a) "The coder loop is not ledger-integrated" — it is (`src/paa/coder/journal.py:1-33`; `tests/coder/test_journal.py`; 20/20 kill drill `docs/operations/2026-11-09-next-spec/s1-report.md:119-138`); (b) "Tasks do not record who requested them or under which policy" — mandate v0 exists (`src/paa/ledger/mandate.py:234-389`; `src/paa/runtime.py:298-347`); (c) "Third-party agents cannot be hosted" — the mediated ACP client and `paa record` host external agents behind the sandbox (`src/paa/acp/client.py`; W7-IMPL-07 report). The "about 52,000 lines of source, 3,145 tests" snapshot (ROADMAP.md:30-33) is superseded by the README's generated block (255 files / 111,338 lines / 5,875 tests, `README.md:320-323`).
- Impact: The roadmap — the document the vision defers to for "delivery detail" — misstates the project's actual position in the first section a decision-maker reads; this is precisely the documentation-drift risk VISION.md:384 names.
- Recommended fix: Rewrite "Where things stand" against the current tree (or generate it from `scripts/status.py` + the ops ledgers like the README block).
- Missing test: A conventions test asserting ROADMAP's status claims against the generated status block / work-ledger status lines (analogous to `scripts/status.py --check` for README).

### [F-24-02] VISION Horizon 0 claims an "experimental ACP server" was built — it never existed pre-W7
- Severity: Medium
- Confidence: confirmed
- Category: docs
- Component: docs/VISION.md Horizon 0
- Location: `docs/VISION.md:231` ("…a router-backed coder loop; an experimental ACP server."), also `docs/VISION.md:191` (extension table row "Editors and UIs … ACP server | Experimental")
- Root cause: The Horizon 0 "built" list was never corrected when the truth bug was found; SPEC 2 §0 gap 5 (`docs/plans/2026-11-21-next-spec-2.md:32`) and README.md:263 both record that the "experimental ACP server" claim described code that was never built, and the W4 truth pass (C4.7/H-2) was supposed to fix exactly these claims.
- Trigger: Reading VISION's Horizon 0 list today.
- Expected: VISION either not claim ACP, or describe the ACP v1 that now exists (`src/paa/acp/server.py`, `src/paa/acp/client.py`, ADR-0053).
- Actual: VISION still asserts an "experimental ACP server" under "Horizon 0: Foundation (built)" — a claim the repo itself has documented as false, and now doubly wrong because the real ACP v1 (W7, recorded 2026-11-25) is neither "experimental" nor Horizon 0.
- Impact: The vision document, the project's authority on what is built, carries a known-false completeness claim in its most-read section.
- Recommended fix: Remove the ACP row from Horizon 0; add ACP v1 to the Horizon 2 seam description (where it belongs per ROADMAP H2.1) with a pointer to ADR-0053.
- Missing test: Conventions tests check links, not claims; the fix is applying the SPEC 2 §9 status-discipline rule to VISION at wave close.

### [F-24-03] README ACP/evaluation status lines are stale in the other direction (post-W7)
- Severity: Medium
- Confidence: confirmed
- Category: docs
- Component: README.md
- Location: `README.md:263` ("No ACP server or client exists … ACP v1 is planned for W7"), `README.md:274` ("the ACP server once listed here was never built and remains planned (W7, SPEC 2 §6)"), `README.md:276` ("build ACP v1 (none exists today to harden…)"), `README.md:265` ("Evaluation … is planned"), `README.md:331` (CLI list missing shipped commands)
- Root cause: The README truth pass was written during W4 (before W7 landed) and the W7 wave-close did not flip the README rows it satisfied (SPEC 2 §9 rule 1 violation — same class as F-24-01/02).
- Trigger: Comparing README claims to the tree.
- Expected: README status sections reflect `src/paa/acp/` (server 490 + client 666 LOC, ADR-0053, ~85 test functions) and the shipped eval harness (`src/paa/evals/`, `paa eval`).
- Actual: README still says ACP does not exist and evaluation "is planned", while `paa eval run`, `paa acp serve/client`, `paa record`, `paa attest build`, `paa verify`, `paa observe`, `paa thread`, `paa pipeline`, `paa init` and `paa rollback` are all registered (`src/paa/cli/main.py:478-2408`). The CLI enumeration at README.md:331 lists 11 commands while the quick start (README.md:49-67) names several of the missing ones — the README contradicts itself.
- Impact: Under-claiming is safer than over-claiming, but the build-status table has no rows for the W7/W9 subsystems at all, so a reader cannot see the project's newest (and most differentiating) surfaces are built and tested.
- Recommended fix: Add Build-status rows for ACP v1, recorder, attest, observe, thread, evals, effects/rollback; refresh the CLI list.
- Missing test: Extend the conventions suite to assert every registered typer app appears in the README CLI list.

### [F-24-04] Polish roadmap says "DESIGN. No production code" for `paa init` — it is implemented and tested
- Severity: Low
- Confidence: confirmed
- Category: docs
- Component: docs/plans/2026-11-27-polish-roadmap.md vs src/paa/cli
- Location: `docs/plans/2026-11-27-polish-roadmap.md:3-4` ("Status: DESIGN. No production code.") vs `src/paa/cli/init_wizard.py:1-11` (implemented, cites the same design doc) and `tests/cli/test_init.py:1` ("the onboarding wizard (W9 C9.6 … the tested path)")
- Root cause: The wizard landed after the design doc was written; the plan's Status line was never flipped (the exact mistake SPEC 2 §9 rule 1 exists to prevent).
- Trigger: Trusting the plan's status line.
- Expected: Plan status reflects reality (implemented + tested).
- Actual: A 491-line wizard implementing the design's rules (non-interactive default, doctor-probe reuse, exit contract 0/1/2, idempotent re-run) plus a test file, while the plan claims no production code exists.
- Impact: An operator reading the plans would re-plan work that is already done.
- Recommended fix: Flip the plan's status line to implemented (§1 only; themes/docs-site rows are still design).
- Missing test: None meaningful beyond the status-discipline process rule.

### [F-24-05] H3.6 evaluation harness: mechanism real, exit criterion unmet — no real agent has ever been scored
- Severity: Roadmap gap
- Confidence: confirmed
- Category: testing / roadmap
- Component: src/paa/evals
- Location: `src/paa/evals/harnesses.py:31-35` ("the two adapters shipped here are **scripted fakes**"), `418-437` (both registrations); exit criterion `docs/ROADMAP.md:128` ("Two agents run the same ten tasks and are scored by tests, not by self-report")
- Root cause: C7.4 scoped the wave's acceptance to "2 harnesses × 5 tasks" with fake harnesses offline (`docs/agent-ops/archive/20261109-next-spec/reports/w7-impl/W7-IMPL-05-evals.md`), deliberately deferring real-harness adapters; no follow-up wave owns the real-agent integration.
- Trigger: Comparing the H3.6 done-when to the shipped state.
- Expected: Two real agents (e.g. claude-code, codex) × ten tasks scored by the harness.
- Actual: The harness is genuinely built and honestly labelled — deterministic scoring (`scoring.py:1-46`), task-manifest digests (`tasks.py:164-185`), ledger corpus rows (`src/paa/evals/runner.py:237-282`), reproducible reports (`tests/evals/test_matrix.py:36-155` pins 2 fakes × 5 tasks with a real pass/fail spread) — but both subjects are scripts the repo ships itself, and the task set is 5 tasks, not 10. No real model-driven harness has ever run through it.
- Impact: The vision's "Agents can be compared on your own tasks" pillar (`docs/VISION.md:156-158`) is demonstrated only against PAA's own fixtures; "scored by tests, not by self-report" is true but unexercised with an actual agent.
- Recommended fix: Register one real harness adapter (the docstring already describes the seam, `harnesses.py:25-29`), grow the task set toward ten, and record the first real matrix run as an ops report.
- Missing test: A smoke-flagged (non-CI) integration test that runs one real harness adapter end-to-end when an API key is present.

### [F-24-06] H1.3 / G1 pending: the only live frontier-model run never reached MUTATION_COMMITTED and recorded no cost
- Severity: Roadmap gap
- Confidence: confirmed
- Category: roadmap
- Component: Horizon 1 exit / gate G1
- Location: `docs/operations/2026-11-09-next-spec/g1-decision.md:3` ("Status: PENDING — operator run required"), `:31–33` ("the live run made no `git_stage`/`git_commit` calls … H1.3's 'request to `MUTATION_COMMITTED`' has no live evidence yet"), `:70–74` (no token-cost rows); H1.3 done-when `docs/ROADMAP.md:85`; Horizon 1 exit `docs/ROADMAP.md:91-92`
- Root cause: No model API key in the development environment (operator-blocking, per `W3-IMPL-01-N3-1.md` deferred row and `g1-decision.md:19-21`); the one live run (2026-11-10, free OpenRouter model) succeeded to green tests but stopped short of commit, and paid attempts were provider-blocked (HTTP 403).
- Trigger: Evaluating whether Horizon 1 is closed.
- Expected: "A documented run from request to `MUTATION_COMMITTED`, with the trace and the failures it hit" plus the G1 decision fields filled.
- Actual: The scripted-model rung does the full path including commit (`s1-report.md:74-105`); the live-model rung proves read→edit→test on a real frontier-tier model (`s1-report.md:140-179`) but the exit criterion as written is unmet, and the G1 decision table (`g1-decision.md:92-98`) is empty. All later gates (G2, G3) inherit this gap.
- Impact: Horizon 1's exit — and the roadmap's own "if you do nothing else" premise (ROADMAP.md:203-204) — is verified only with an injected model; the project's honest summary "a well-engineered runtime that has not yet done real work for a real person" (ROADMAP.md:54-55) is still accurate.
- Recommended fix: Run the documented operator run book (`g1-decision.md:36-56`) once; it is the single cheapest unblock for every downstream horizon decision.
- Missing test: Not a test gap — an operator-action gap; the drill/dry-run harnesses already exist.

### [F-24-07] Model token-usage accounting is a dead end: populated by providers, consumed by nothing
- Severity: Medium
- Confidence: confirmed
- Category: consistency
- Component: src/paa/models ↔ budget/ledger
- Location: `src/paa/models/base.py:511-519` (`ModelResponse.prompt_tokens` / `completion_tokens` / `total_tokens`); `src/paa/models/openai_compatible_provider.py:153-157` (usage parsed from the provider payload); no consumer of usage/token counts exists outside `src/paa/models/` (repo-wide grep); corroborated by `docs/operations/2026-11-09-next-spec/g1-decision.md:70-72` ("This seam writes no token-cost rows to the ledger (`ModelTurn.tokens` is always 0 on the coder path; the router's usage tally lives in-process)")
- Root cause: Usage was captured at the transport layer but no budget meter, ledger event, or mandate-scope check was ever wired to read it; the mandate's `scope.budget` field and ROADMAP's cost metrics have no producer.
- Trigger: Any attempt to enforce a token budget or report spend (H1.3 "record cost", the mandate's budget scope).
- Expected: Token spend visible to the ledger/budget machinery, per "Deterministic where it matters … anything involving money never depends on a model" (`docs/VISION.md:353-356`) and the mandate scope carrying a budget.
- Actual: Providers do the hard part (per-provider usage parsing) and the data dies in the response object; the S1 report had to fall back to the provider's own usage dashboard for cost.
- Impact: H1.3's cost recording, budget enforcement (ROADMAP metric list, mandate scope), and the Horizon 3 attention/spend story all lack their input signal.
- Recommended fix: One ledger row (or run-record metric) written at turn completion carrying the usage dict; feed the coder budget and `paa doctor` from it.
- Missing test: A golden test asserting a token-usage row on a completed model turn (the `tests/coder/test_journal.py` pattern).

### [F-24-08] The composition door's default child runners are stubs that record success
- Severity: Medium
- Confidence: confirmed
- Category: correctness / consistency
- Component: src/paa/pipelines/compose.py (hierarchy/delegation, SPEC 2 C8.2)
- Location: `src/paa/pipelines/compose.py:832-859` — `default_host_runners` returns, for every runnable builtin, a runner that unconditionally returns `PipelineResult(status=COMPLETED, summary="delegation received by …")`; the docstring admits "the runner records the delegation as received and completed. Wiring the full one-shot drivers per worker is the improve-wave follow-up"; consumed by both `paa pipeline run` (`src/paa/cli/pipeline.py:655-674`) and `Runtime.run`
- Root cause: C8.2 shipped the composition contract (budget halving, recursion guard, journal/replay — all real and tested with real workers in `tests/pipelines/test_compose.py`) with the default runner table left as a recorded stub.
- Trigger: `paa pipeline run --pipeline manager --goal '{"delegations":[…]}'` on the shipped CLI.
- Expected: A delegated child either runs or the run reports otherwise.
- Actual: The door prints `completed` per child and journals a completed delegation lineage without any worker code executing; a reader of the ledger would conclude the workers did their work.
- Impact: A shipped CLI surface can record success with no work behind it — the "succeeding wrongly" pattern the vision exists to prevent, albeit loudly documented in the docstring with the follow-up named (cross-ref: agent-15 F-15-01 — independently confirmed here).
- Recommended fix: Wire the per-builtin one-shot drivers (the CLI already contains them, e.g. `_run_observe_pipeline` at `cli/pipeline.py:692+`) into `default_host_runners`, or refuse composition until they are wired.
- Missing test: A door-level test asserting each `default_host_runners` runner actually executes its builtin would have caught it.

### [F-24-09] Workspace snapshotter is a protocol with no wired implementation — README's crash-recovery claim overreaches
- Severity: Medium
- Confidence: confirmed
- Category: consistency / roadmap
- Component: src/paa/ledger/recovery.py ↔ runtime composition
- Location: `src/paa/ledger/recovery.py:47` ("WorkspaceSnapshotter" export), `:62` (protocol), `:988–997` (`if self._snapshotter is None: log.warning("recovery.checkpoint_skipped", reason="no snapshotter configured")`), `:1323–1354` (workspace verification skipped when None); `src/paa/runtime.py:685-690` constructs `RecoveryEngine(ledger, db, requeuer=queue, max_attempts=…)` — no `snapshotter` argument; README claim `README.md:19` ("checks workspace state against recorded manifests")
- Root cause: The snapshotter contract and its recovery paths were built (they have their own branches and logs) but the composition root never supplies an implementor, so every production recovery run takes the skip branch.
- Trigger: Any crash/recovery in a runtime built by `Runtime.build()`.
- Expected: README property "Recovery … checks workspace state against recorded manifests, and resumes only work that is safe to resume" (README.md:19) and the Horizon 2 exit's "a crash restores the workspace to the last checkpoint" (ROADMAP.md:106-107).
- Actual: Recovery requeues/classifies tasks from ledger rows, but workspace checkpoint/restore never executes in production; only chaos tests that inject a fake snapshotter exercise those branches (cross-refs agent-04 F-04-02, agent-21 F-21-02 — independently confirmed here).
- Impact: A headline README property is unimplemented in the wired path; H2.4 (per-task workspace isolation) and the Horizon 2 exit inherit this.
- Recommended fix: Either wire a real snapshotter (manifest-based, reusing `observe/bundle.snapshot_manifest`) or restate the README property as conditional on a configured snapshotter.
- Missing test: An integration test that builds the default runtime, crashes a task, and asserts the checkpoint/restore path was actually taken (it would fail today).

### [F-24-10] G2's evidence rows do not exist: H2.6 boundary measurement unwritten, H2.7 executor-port go/no-go unwritten
- Severity: Roadmap gap
- Confidence: confirmed
- Category: roadmap
- Component: Horizon 2 / decision gate G2 / belief B3
- Location: H2.6 done-when `docs/ROADMAP.md:109` ("A written measurement: what share of the agent's writes and commands were visible through the protocol versus only through the sandbox. **This decides whether belief B3 holds.**"); H2.7 done-when `docs/ROADMAP.md:110` ("A written go/no-go."); gate table `docs/ROADMAP.md:217`
- Root cause: The mediation machinery that would produce the measurement now exists (`paa record` honesty block `src/paa/recorder/record.py:43-47`; ACP mediated client), but no measurement document or go/no-go decision was ever written; repo-wide search for the measurement/go-no-go finds only the roadmap rows themselves.
- Trigger: Asking "does B3 hold?" (agents acting outside observable boundaries).
- Expected: G2 answerable from H2.6 + H2.7 artifacts.
- Actual: Neither artifact exists; B3 — one of the seven falsifiable beliefs the vision bets on — has never been measured. The `paa record` honesty block computes exactly the needed split per run, but no aggregate/share was ever reported.
- Impact: The vision's central falsification questions (B3, and the front-half integration question) remain unanswered despite the tooling being ready; G2 cannot be evaluated.
- Recommended fix: One ops report computing protocol-vs-sandbox coverage from a `paa record` run of a real harness; one page go/no-go on the executor port (a recorded "no-go/defer" is a valid outcome).
- Missing test: Not a unit-test gap; the recorder already journals what is needed — this is a missing *analysis* artifact.

### [F-24-11] H3.3 / H3.4 / H3.5 were promised for W7 by the SPEC 2 gap register but were never in the wave and are not built
- Severity: Low
- Confidence: confirmed
- Category: docs / roadmap
- Component: docs/plans/2026-11-21-next-spec-2.md ↔ Horizon 3
- Location: `docs/plans/2026-11-21-next-spec-2.md:36` (gap 9 "Closed by **W7**" lists "no observe mode (H3.2), no ledger-progress watchdog v1 (H3.3), no attention ledger (H3.4), no replay-to-regression (H3.5), no eval harness (H3.6)") vs the W7 wave rows `:241–254` (C7.1–C7.6 only: observe/attest/record/evals/thread/ACP)
- Root cause: The §0 gap register's "Closed by" column over-promised relative to the wave's own task table; the watchdog, attention ledger and replay-to-regression were silently dropped from both.
- Trigger: Trusting the gap register's traceability column.
- Expected: Either the W7 wave closes gap 9 or the register re-points those rows.
- Actual: Verified absent: no ledger stall/loop watchdog (watchdog hits are only the sandbox resource watchdog, `src/paa/sandbox/watchdog.py`); no attention/interruption events or `paa report attention`; no replay-to-regression feature. ROADMAP H3 rows remain the only honest list.
- Impact: Low direct impact (H3 items remain sequenced), but the traceability document misstates its own closure plan — another instance of the stale-status pattern.
- Recommended fix: Re-point gap 9's H3.3/H3.4/H3.5 cells to "later wave / open".
- Missing test: None (process rule).

### [F-24-12] The attention allocator consumes a queue nothing produces
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: src/paa/context/allocator.py ↔ queue producers
- Location: `src/paa/context/allocator.py:270` (the only `queue.claim(StreamName.WORKERS_ALLOC, …)` site); repo-wide grep shows no enqueue site for `WORKERS_ALLOC` in `src/` (stream constant `src/paa/storage/queue/base.py:60`); daemon wiring exists but gated off (`src/paa/daemon.py:266-311`; `AllocatorSettings.enabled` default `False` per ADR-0036)
- Root cause: The allocator loop, scoring, and daemon supervision were built (ADR-0036's "off by default"), but the producer of candidate work items was never implemented (cross-ref: agent-08 — independently confirmed here).
- Trigger: Enabling `allocator.enabled` and running the daemon.
- Expected: The allocator scores a populated queue.
- Actual: Every tick degrades to `underfed` on an empty stream; the wiring is dead code until a producer exists.
- Impact: Bounded to the opt-in flag; not a defect per ADR-0036's documented decision, but the fact belongs in the roadmap input (the proactive-work story of Horizons 3–4 has neither triggers (D-1) nor an allocator feed).
- Recommended fix: Name the producer (e.g. signal ingestion or task-queue overflow) before ever flipping the flag.
- Missing test: N/A (design gap, not regression).

### [F-24-13] H3.2 "observe mode" naming collision: the shipped `paa observe` cannot satisfy the H3.2 exit criterion
- Severity: Low
- Confidence: confirmed
- Category: docs / consistency
- Component: ROADMAP H3.2 ↔ src/paa/observe + policy modes
- Location: H3.2 row `docs/ROADMAP.md:124` ("Accept modes per policy: `off`, `observe` … In observe mode a proactive candidate produces a ledger record and no task"); shipped observer `src/paa/cli/observe.py:147` + `src/paa/observe/observer.py` (T1 evidence tier for *arbitrary CLI commands*, per W7-IMPL-01); no `observe` member in `PermissionMode` (`src/paa/core/types.py:532-540`: AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK)
- Root cause: SPEC 2 C7.1 mapped H3.2 to the command observer ("H3.2 observer mode, T1 evidence tier"), re-using the word "observe" for a different mechanism; the accept-mode concept (proactive candidates gated by a written rule) has no implementation and cannot have one until a trigger source exists (D-1 deliberately deferred `TRIGGER_RECEIVED`/`ELIGIBILITY_DECIDED`, `docs/plans/archive/2026-11-09-next-spec.md:113`).
- Trigger: Reading H3.2's done-when against the shipped `paa observe`.
- Expected: Per-policy accept modes with an observe tier for proactive candidates.
- Actual: A command-run observer exists (useful, tested — 59 test functions in `tests/observe/`), but no accept-mode policy vocabulary; the two concepts share only a name.
- Impact: Doc ambiguity around one of the vision's B7-bearing mechanisms ("proactive agents need staged autonomy", VISION.md:127); H3.2 remains open regardless of what `paa observe` does.
- Recommended fix: Rename the mapping in SPEC 2's traceability ("H3.2 precursor") and keep H3.2 open in the roadmap until accept modes exist.
- Missing test: N/A.

### [F-24-14] SPEC 2's status line understates reality and the pipeline-platform spec has no status line at all
- Severity: Low
- Confidence: confirmed
- Category: docs
- Component: docs/plans
- Location: `docs/plans/2026-11-21-next-spec-2.md:3` ("Status: PROPOSED-EXECUTED (W4+W5+W6 landed…)") — while W7 artifacts exist with wave reports (`docs/agent-ops/archive/20261109-next-spec/reports/w7-impl/W7-IMPL-01..07`) and W9 ADRs were recorded 2026-11-27 (ADR-0054/0055 headers); `docs/plans/archive/2026-11-21-pipeline-platform-spec.md` carries no Status line (the rule it inherits, restated in SPEC 2 §9 rule 1, requires one)
- Root cause: Wave-close commits flip ROADMAP/README but the plans' own headers lag; the pipeline spec's status was never added.
- Trigger: Using plan headers as the authoritative state (SPEC 2 §0 declares the ops ledgers + status.py authoritative, but readers start at headers).
- Expected: Every plan carries a current status (the repo's own rule).
- Actual: SPEC 2's header omits W7/W9 landings it partially documents; the pipeline spec has none.
- Impact: Low — the truth is discoverable from ADRs and reports, but the rule exists precisely because "stale lines cost a week of misdirected work" (SPEC 2 §0).
- Recommended fix: One housekeeping commit updating both headers.
- Missing test: None (process rule).

### [F-24-15] H1.1's "tools run through the sandbox" and its backend-coverage done-when are only partially true — honestly recorded, but the roadmap row still overstates
- Severity: Low
- Confidence: confirmed
- Category: docs / roadmap
- Component: Horizon 1 H1.1 ↔ coder work tools
- Location: H1.1 row `docs/ROADMAP.md:83` ("…run through the sandbox … the tools work under the subprocess, WSL2, and Docker backends"); actual isolation recorded per call: `bash` attests `PROCESS`, file/git tools attest `NONE` ("in-process filesystem ops — the level is honest about never entering the sandbox", `docs/operations/2026-11-09-next-spec/s1-report.md:83-86`); ADR-0045 records the jail-not-sandbox decision
- Root cause: D-2/D-3 (`docs/plans/archive/2026-11-09-next-spec.md:114-115`) put edits through `PatchApplier` and git through fixed-argv in-process tools with a path jail; only `bash` crosses the sandbox. The roadmap row predates that decision and was never reconciled with it.
- Trigger: Evaluating H1.1's done-when.
- Expected: Every tool demonstrably working under subprocess/WSL2/Docker backends.
- Actual: 188+ test functions across the tool suites (`tests/coder/test_fs_read_tools.py` 58, `test_fs_write_tools.py` 49, `test_git_tools.py` 47, `test_shell_tools.py` 34) plus path-jail/secret-hygiene suites prove permission profiles and jail behavior; but the file/git tools do not use the sandbox at all (a *recorded* deviation), and no evidence exists of the tool suite exercised under WSL2/Docker backends.
- Impact: The containment story in the roadmap is stronger than the implemented one; the isolation-level honesty mitigates it operationally.
- Recommended fix: Reword H1.1 to "shell through the sandbox; file/git through the jail (ADR-0045)" and add a backend-matrix note.
- Missing test: A slow-marked matrix test running the tool suite under the WSL2/Docker backends when available.

### [F-24-16] No instrument exists for any of the vision's falsifiable beliefs (B1–B7) or kill criteria
- Severity: Roadmap gap
- Confidence: confirmed
- Category: roadmap
- Component: VISION validation & kill criteria ↔ measurement surface
- Location: Belief table `docs/VISION.md:119-127`; validation test `docs/VISION.md:317-337`; decision gates `docs/ROADMAP.md:214-218`; metric list `docs/ROADMAP.md:220-231` (mandate coverage / recovery success / boundary coverage / attention per change / verification time)
- Root cause: Sequencing is defensible (validation is Horizon 3's exit), but of the five metrics the roadmap says to track "from Horizon 1 onward", only mandate basis counts are implemented (`src/paa/cli/main.py:959-975`) and recovery success has a chaos suite; boundary coverage, attention per change, and verification time have no producer at all (see F-24-07/F-24-10/F-24-11).
- Trigger: Asking what would falsify B2/B6 or trigger a kill decision.
- Expected: Measurable instruments behind each falsifiable belief.
- Actual: Nothing measures B1 (multi-agent neutrality), B3 (boundary coverage), B6 (attention), or B7 (staged autonomy); B2's closest instrument (the eval harness scoring "tests, not self-report") exists but has only ever scored scripted fakes (F-24-05). The validation trial (H3.9) has no start condition and its prerequisite gates G1/G2 are pending (F-24-06, F-24-10).
- Impact: The project cannot currently *know* whether its thesis holds; kill criteria are unfalsifiable in practice. This is the largest strategic gap between the vision document and the repository.
- Recommended fix: Before new platform work, instrument the three missing metrics from data the ledger already holds (interruption/gate events → attention; record honesty blocks → boundary coverage; verify timings → verification time).
- Missing test: N/A (measurement infrastructure, not unit coverage).

### [F-24-17] Effect registry v1 is real and honest, but the VISION appendix's effect lifecycle (EFFECT_* events, outcome-unknown reconciliation) remains designed-not-implemented
- Severity: Roadmap gap
- Confidence: confirmed
- Category: roadmap
- Component: src/paa/effects ↔ VISION composability appendix
- Location: Implemented slice: `src/paa/effects/registry.py:1-30` ("effects as ledger rows … never a second store"), `paa rollback` (`src/paa/cli/main.py:280-351`), tests `tests/effects/test_rollback.py:44-289` (LIFO compensation, honest failure visibility, irreversible reporting) + chaos exactly-once (`test_rollback_chaos.py:124`); designed-but-absent: the `EFFECT_PREPARED/APPLIED/OUTCOME_UNKNOWN/RECONCILIATION_*` event family and crash-point reconciliation (`docs/VISION.md:579-594`), lifecycle state machine (`docs/VISION.md:602-628`), dependency resolver / leases / reactive coeffects (`docs/VISION.md:640-731`) — no corresponding code exists (repo-wide grep for resolver/lease/harness-spec vocabulary returns nothing in `src/`)
- Root cause: ADR-0054 deliberately took "the smallest honest slice" (effects as rows on `PIPELINE_CALL_COMPLETED`, compensation as authorized work) over the appendix's full object model; the appendix is marked "proposed architectural clarification; not an implementation claim" (`docs/VISION.md:412-415`).
- Trigger: Comparing the appendix's required invariants (VISION.md:849-883) to the code.
- Expected: The appendix promises executable tests for temporal/spatial invariants *before claiming* composability (VISION.md:849-851).
- Actual: Temporal slice: partially executed (ownership, LIFO, honest disposal via the registry tests). Spatial: nothing (no declarations, resolver, or leases). The appendix's own honesty banner and README.md:186 ("dependency resolver, universal harness protocol, and hot replacement system remain proposed, not implemented") keep this consistent — a correctly-parked design, recorded here so it is not counted as delivered.
- Impact: None as a defect; it bounds how much of the "temporal and spatial composability" story can be claimed today.
- Recommended fix: Keep the appendix in sync with ADR-0054's slice (one paragraph noting which invariants are now test-covered: 1–3 and 7 of the temporal list).
- Missing test: The appendix's own validation scenarios (VISION.md:885-908) — intentionally unbuilt.

## Tests inspected

- `tests/evals/` (7 files, 1,085 LOC, 63 test functions incl. the 2×5 matrix
  acceptance): exercises the real runner, real ledger appends, real sandbox
  subprocesses, real PytestRunner, and (gated on `cryptography`) real Ed25519
  verification (`tests/evals/test_matrix.py:43-45`). Verdict determinism across
  re-runs is pinned (`test_eval_runner.py:229-257`). Genuine: **yes** — the harness
  measures real file states and real test outcomes; the *subjects* are fakes, and
  the fakes say so (`evals/harnesses/recorded_fake.py:1-32`).
- `tests/coder/` (19 files; spot-inspected: `test_journal.py` 30 tests,
  `test_recovery_chaos.py` 32, `test_secret_hygiene.py` 25, tool suites 188): cover
  H1.1/H1.2/H1.6 including ledger-before-effect ordering, idempotent duplicates,
  kill-resume classification, canary secrets.
- `tests/attest/test_verify.py` (733 LOC, 40 tests): the H3.1 tamper matrix —
  one-byte flips in section/evidence blobs and the manifest, key-pin vs integrity
  split, started-phase refusal. Genuine.
- `tests/effects/` (spec 24, rollback 8, chaos 1 heavy, journal door 6): the
  effect-registry/rollback slice incl. exactly-once compensation under kill.
- `tests/acp/` (7 files, 85 test functions): protocol, server dispatch/stdio,
  client mediation, fs scoping — all against in-repo fake counterparts
  (`tests/acp/fake_agent.py:1-19` is explicit that it shares no code with PAA). No
  real-editor (Zed) run exists anywhere in the tree.
- `tests/recorder/` (4 files, 50 tests incl. proxy policy denials and grandchild
  kill), `tests/observe/` (4 files, 59), `tests/thread/` (6 files, 99 incl. the
  harness-swap line `tests/thread/test_engine.py:61`).
- `tests/conventions/` (37 tests): markdown links + import conventions — checks
  links, not status claims (relevant to F-24-01/02/03).
- Overall judgment: the W7/W9 evidence-surface tests are unusually honest (refusals
  scored as facts, `not_applicable` never scored as pass, `scoring.py:325-390` [re-anchored 2026-12-13 — the scored-check aggregation region; the checks vocabulary now lives at scoring.py:106-110]); the
  pervasive gap is *real-world subjects* (real model, real editor, real external
  agent), not test dishonesty.

## Roadmap reconciliation table

| Item | Classification | Evidence | Missing pieces | Priority |
|---|---|---|---|---|
| H0 spine (ledger/replay/recovery/storage/context/sandbox/validation/policy/memory/models/USA/marketplace/API/daemon/CLI/coder loop) | implemented+verified | README build-status table `README.md:289-318`; suites inspected via cross-refs | — | — |
| H0 "experimental ACP server" (VISION.md:231) | doc-status inconsistent | Never existed pre-W7 (`docs/plans/2026-11-21-next-spec-2.md:32`, `README.md:263`); ACP v1 now exists as H2 work (ADR-0053, `src/paa/acp/`) | Correct the VISION row | Medium |
| H1.1 work tools | implemented+insufficiently verified | `src/paa/coder/fs_*/shell/git tools`; 188+ tests; ADR-0045 | Backend matrix (WSL2/Docker) evidence; sandbox wording fix (F-24-15) | Low |
| H1.2 coder→ledger + kill-resume | implemented+verified | `coder/journal.py:1-33`; chaos 32 tests; drill 20/20 (`s1-report.md:119-138`) | — | — |
| H1.3 real-model end to end | partial | Live free-model run to green tests (`s1-report.md:140-179`) | MUTATION_COMMITTED rung; cost capture; G1 decision (F-24-06) | High |
| H1.4 mandates | implemented+insufficiently verified | `ledger/mandate.py`; `runtime.py:733-782`; doctor counts `cli/main.py:959-975` | Mid-run policy-change delivery (only submit-time refusal exists); TRIGGER/ELIGIBILITY deliberately deferred (D-1) | Low |
| H1.5 async tool calls + cancellation | partial | Cancel done (`tests/coder/test_cancellation.py`; `coder/loop.py:266-308`); async delivery re-filed (SPEC 2 W5 close) | Async delivery as events; mid-run new input | Medium |
| H1.6 lifecycle fault tests | implemented+verified | `tests/coder/test_recovery_chaos.py`; SPEC 2 W5 close disposition | — | — |
| H1.7 doc truth | partial | `scripts/status.py` + generated block `README.md:320-323`; conventions 37 tests | ROADMAP/VISION/README status sections still stale (F-24-01/02/03); CI-gate unverified | Medium |
| H2.1 ACP hardening → ACP v1 | implemented+insufficiently verified | `src/paa/acp/` (1,596 LOC), 85 tests, ADR-0053 | A real editor client (Zed) has never driven it; protocol written without live spec access (ADR-0053 context) | Medium |
| H2.2 event envelope v1 | partial | v-field discipline + goldens (`tests/ledger/test_coder_events.py`; ADR-0046) | Upcasters; ledger JSONL export (landed since as `paa ledger export`, `cli/main.py:523`); replay across deliberate schema bump | Low |
| H2.3 out-of-process hooks | not started | `coder/hooks.py` in-process only; honestly marked "out-of-process planned" (VISION.md:192) | — | Low |
| H2.4 per-task workspace isolation | not started | No worktree/prepare events; snapshotter unwired (F-24-09) | — | Medium |
| H2.5 credential broker | not started | No broker module; prevention tests only (`tests/coder/test_secret_hygiene.py`) | — | Medium |
| H2.6 external agent + boundary measurement | partial | Mediated ACP client + recorder exist with fake agents; honesty block computed per run (`recorder/record.py:43-47`) | The written measurement; any real external agent run (F-24-10) | High |
| H2.7 executor-port spike | not started | No go/no-go artifact (F-24-10) | — | Medium |
| Horizon 2 exit | not met | — | All of the above | — |
| H3.1 attested bundle + `paa verify` | implemented+verified | `attest/bundle.py` (6 sections, Ed25519, cold-lake CAS); tamper matrix `tests/attest/test_verify.py:171-245`; offline verify | Real-run bundles (fakes only so far); PR posting unproven | — |
| H3.2 accept modes (off/observe/auto) | designed-not-implemented (naming collision) | No observe PermissionMode (`core/types.py:532-540`); `paa observe` is a different mechanism (F-24-13) | Trigger source prerequisite (D-1) | Low |
| H3.3 watchdog v1 (ledger) | not started | Only sandbox resource watchdog | — | Medium |
| H3.4 attention ledger | not started | No interruption events / report | — | Medium |
| H3.5 replay-to-regression | not started | — | — | Low |
| H3.6 evaluation harness | partial | Full mechanism + tests (`src/paa/evals/`, 63 tests; matrix acceptance) | Real agents; ten tasks (F-24-05) | High |
| H3.7 codebase intelligence minimal | not started | No symbol index/LSP | — | Low |
| H3.9 validation trial | not started (correctly sequenced) | No participants/start date; G1/G2 pending | — | — |
| H4 items (event intake, dashboard, durable tasks, speculative exec, team) | not started / parked correctly | Design-only multi-user doc (`2026-11-27-multi-user-design.md`) | — | — |
| H5 pipeline SDK | implemented ahead of horizon (deliberate re-sequencing) | `pipelines/` 15 modules incl. RPC host, conformance, sandboxed runner, frozen protocol (ADR-0055); examples `examples/tdd-loop/` | Composition door's default runners are stubs (F-24-08) | Medium |
| Temporal composability slice (effect registry v1) | implemented+verified (v1 boundary named) | ADR-0054; `src/paa/effects/`; rollback CLI; chaos exactly-once | EFFECT_* lifecycle + outcome-unknown reconciliation designed-not-implemented (F-24-17) | — |
| Dependency resolver / harness protocol / hot replacement | designed-not-implemented | `README.md:186` honest; no code | — | — |
| `paa init` onboarding | implemented+verified (plan status stale) | `cli/init_wizard.py` (491) + `tests/cli/test_init.py` (F-24-04) | Plan doc status flip | Low |
| Marketplace publishing | partial | 5-gate installer, signed metadata; publishing conditional | Real outside author (spec's own rule) | Low |

## Conclusions

1. **The vision's five pillars are unevenly real.** Record (ledger/replay/recovery)
   and Gate (policy/sandbox/validation) are built and heavily tested. Authorise is
   at v0 (asserted identity, content-addressed policy versions, explicit/implicit
   basis — genuinely implemented). Prove is roughly half-built: the offline
   verification artifacts (`paa verify`, `paa record verify`, attested bundles) are
   the strongest part of the whole repo, but they have only ever been fed by PAA's
   own fakes and scripts. Attend is essentially absent (no attention ledger, no
   proactive controls, no accept modes).
2. **Sequencing is deliberate and mostly well-documented — the failures are
   *status* failures, not engineering failures.** SPEC 2 pulled Horizon 3 evidence
   items ahead of the trial by documented strategy; Horizons 4–5 material (pipeline
   platform, effect registry, init wizard) landed ahead of their horizons. The
   recurring defect class is stale status text: ROADMAP's "Not true yet", VISION's
   Horizon 0 ACP claim, README's "no ACP exists", and the polish plan's DESIGN line
   are all provably wrong today (F-24-01..04, F-24-11, F-24-14). For a project whose
   thesis is trust through honesty, these are the highest-value cheap fixes.
3. **Evaluation genuinely measures something real — but nothing real has been
   measured.** The eval harness's four checks are machine verdicts over real
   filesystem/test/ledger evidence, with `not_applicable` honestly separated from
   pass, digest-pinned tasks and reproducible reports. Its two subjects are scripted
   fakes the repo ships, disclosed in the code, the tests, and the wave report. The
   H3.6 exit criterion (two agents, ten tasks) is unmet; no real model or external
   agent has ever been scored or recorded (F-24-05, F-24-06).
4. **Overall vision-implementation judgment: ~35–40% of the committed Horizons
   1–3 exit criteria are met** (of 23 committed roadmap items: ~5 implemented+verified,
   ~7 implemented/partial with named gaps, ~11 not started or deliberately deferred),
   with Horizon 0 at ~100% (minus one false claim), the platform track ahead of
   schedule, and the *validation* layer of the vision (beliefs B1–B7, kill criteria,
   gates G1–G3) at ~0% instrumented. The one-line honest summary the repo already
   uses is still correct: a well-engineered runtime that has not yet done real work
   for a real person.
5. **Cross-references verified with independent evidence:** effect registry v1
   implemented (ADR-0054 + tests) — confirmed; pipelines composition door stub
   workers (agent-15 F-15-01) — confirmed at `compose.py:832-859`; workspace
   snapshotter never wired (agent-04/21) — confirmed at `runtime.py:685-690` +
   `recovery.py:988-997`; allocator producer absent (agent-08) — confirmed
   (`allocator.py:270` sole claim site, no enqueue site); usage accounting dead-end
   (agent-13/19) — confirmed (`models/base.py:511-519` populated, zero consumers,
   `g1-decision.md:70-74` admission). The "graph never written" cross-reference
   (agent-11) did **not** reproduce: `memory/facts.py:825` and `memory/creator.py:1496`
   write graph entities at runtime — see Unresolved concerns.

## Unresolved concerns

1. **Agent-11's "graph never written"** — I found runtime graph writes via the
   memory path (`src/paa/memory/facts.py:825`, `src/paa/memory/creator.py:1496` call
   `upsert_entity`). Either F-11-02 refers to a different graph (docs graph?
   dependency graph?) or the finding is stale. Needs agent-11 reconciliation.
2. **20/20 drill provenance** — the Linux drill result is recorded
   (`s1-report.md:119-138`, gate-w3-4, commit `9005a3e`) but the drill artifact
   itself is operator-host-dependent and not CI-reproducible; future regressions in
   recovery would only be caught by the chaos suite, which is a lighter instrument.
3. **CI reality** — ROADMAP cross-cutting says "treat CI as unverified until green"
   (`docs/ROADMAP.md:239-240`); no CI state is verifiable from this checkout. The
   H1.7 "CI fails on stale README numbers" claim is therefore unproven here.
4. **Windows-host claims in ops reports** — several wave reports record
   Windows-only runs with degraded shells; honest-limitation notes are present, but
   cross-platform parity of the coder tool path remains unproven (relates to
   F-24-15).
5. **Data portability / backup / DR** — the missing-capability checklist rows I
   could not fully evaluate (no export/import tooling found beyond the recorder
   artifacts; nothing resembling backup). Flag for the orchestrator as unowned.
6. **Whether `paa record`'s honesty block could feed F-24-10's measurement
   directly** — likely yes (per-run split already computed); an owner should decide
   the aggregation format before any real-harness run is spent.

## Roadmap input for the orchestrator (Immediate / Next / Strategic — raw facts)

- **Immediate (cheapest unblocks, all evidence in hand):** run the S1 run book to
  close H1.3 + G1 (`g1-decision.md:36-56`); write the H2.6 boundary measurement from
  one `paa record` run and the H2.7 go/no-go page (F-24-10); one docs-truth commit
  fixing ROADMAP/VISION/README/polish-plan status lines (F-24-01..04, F-24-11,
  F-24-14); wire real one-shot runners into `default_host_runners` (F-24-08).
- **Next (build the missing metric producers from existing data):** token-usage
  ledger row (F-24-07); attention/interruption events; snapshotter implementation
  for the recovery engine (F-24-09); event-envelope upcasters + ledger JSONL export
  (H2.2 remainder); one real harness adapter + task-set growth for the eval harness
  (F-24-05); async tool-call delivery (H1.5 remainder).
- **Strategic (vision-level, conditional per the roadmap's own gates):** accept
  modes + trigger source (H3.2/D-1), watchdog v1 (H3.3), replay-to-regression
  (H3.5), symbol index (H3.7), the validation trial (H3.9) with its measurement
  instruments (F-24-16), and only after those the Horizon 4 reach items. The kill
  criteria remain unfalsifiable until the three missing metrics exist.
