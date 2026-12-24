# INV-82 — Investigation report: WorkerContextBuilder unreachable; worker-context boundary docs overclaim

Run: 20261224-ux-fixes · wave 0 · read-only investigator · repo: /home/z/my-project/work/PAA @ main (BASE_SHA 593ee0aa)

<!-- ORCH-DIGEST:START -->
agent: INV-82 | task: T-82 | status: DONE
existence: EXISTS
classification: SURFACE
root_cause: WorkerContextBuilder is constructed+registered but the P1.2 pipeline has no worker-context stage slot, so no runtime path dispatches it, while the module docstring and 5 docs still assert the planner/worker context split as an enforced security boundary.
write_set: src/paa/agents/context_agents.py (module docstring, line-count-neutral), docs/data/data-lifecycle.md, docs/architecture/component-interactions.md, docs/modules/context.md, docs/modules/agents.md, docs/backend/modules-and-services.md, docs/Audit/remediation/findings-ledger.csv (row 82), docs/Audit/remediation/progress.md, tests/agents/test_context_agents.py (disclosure test), README.md (status block if counts move)
contracts_changed: none
recommended_fix: Option (b) — reword the module docstring + 5 docs to state the builder is available-but-unwired (worker receives no context packet at all today), flip audit ledger row 82 open→closed, add a wiring-disclosure test modeled on tests/sandbox/test_recursion.py::TestWiringDisclosure; do NOT attempt (a) wiring in this PR.
top_risks: (1) src docstring line-shift invalidates up to 51 in-scope path:line refs — keep the edit line-count-neutral or re-anchor/re-read all; (2) scope creep into option (a), which is DEEP (StageAgents schema + ledger-event semantics + no packet-delivery channel into the sandbox exists); (3) audit-ledger/progress.md totals must be kept consistent when row 82 leaves WONTFIX-DOCUMENTED.
confidence: high
<!-- ORCH-DIGEST:END -->

---

## 1. EXISTENCE — verdict: EXISTS (documentation overclaim; wiring gap real and real-verified)

The GitHub issue's factual core is confirmed on current main, with one precision the issue lacks:

**Claim 1 — "WorkerContextBuilder is wired in but never reached at runtime": TRUE.**
- [VERIFIED src/paa/runtime.py:1635-1637] `worker_ctx = WorkerContextBuilder(db=..., vector_store=..., graph_store=..., embedder=...)` — constructed on every `Runtime.build`.
- [VERIFIED src/paa/runtime.py:1665] registered as `"context_builder_worker"` in the agents dict.
- [VERIFIED src/paa/runtime.py:1229] forwarded to `ChiefOrchestrator(worker_context_builder=agents["context_builder_worker"])`.
- [VERIFIED src/paa/agents/orchestrator.py:285-297] the orchestrator `register()`s it (delegation-addressable; `register()` with no manifest auto-mints a conservative read-only manifest `internal.context_builder_worker` — [VERIFIED src/paa/agents/orchestrator.py:351-382]).
- **Nothing dispatches it.** [VERIFIED src/paa/pipelines/builtin.py:231-245] `StageAgents` has exactly five slots (`context_builder, planner, policy, worker, critic`) — no worker-context slot. [VERIFIED src/paa/pipelines/builtin.py:133-139] `_STAGE_ROLES` maps exactly those five roles; every other role is a dispatch refusal. [VERIFIED src/paa/pipelines/builtin.py:903-970] `_execute_steps` dispatches `AgentRole.WORKER` with payload `{"step": step, "index": index}` only. [RAN `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/paa/api src/paa/cli src/paa/coder src/paa/pipelines` -> no hits] — no API/CLI/coder/pipeline surface addresses it. The only theoretical runtime path is an explicit `mediate_delegation(target="context_builder_worker")` [VERIFIED src/paa/agents/orchestrator.py:795-811 resolves registered agents by name], and no shipped agent ever issues one [RAN grep over src/ → zero call sites].
- The issue's "~line 428" has drifted: the class is at [VERIFIED src/paa/agents/context_agents.py:492-568]; line 428 today is inside `_graph_neighbours`.

**Claim 2 — "the docs still describe the boundary as a security property": TRUE, and this is the actual defect.**
The honest disclosures exist and are accurate:
- [VERIFIED src/paa/agents/context_agents.py:503-510] class docstring "Wiring status" paragraph: "nothing in the wired runtime sends it a message … the boundary is available rather than exercised, and must not be read as a runtime-enforced guarantee."
- [VERIFIED src/paa/runtime.py:1672-1683] runtime-side comment of the same fact ("WS-M6 routed … wiring it is a `paa.pipelines.builtin.py` change this module cannot make").
- [VERIFIED docs/Audit/remediation/findings-ledger.csv:82] audit row: MEDIUM, status `WONTFIX-DOCUMENTED`, title states "WorkerContextBuilder is wired but unreachable; the worker context boundary is never enforced at runtime", dispositioned 2026-12-18 wave 3.

But these sites still assert enforcement in the present tense with no caveat:
- [VERIFIED src/paa/agents/context_agents.py:11-13] **module docstring**: "So the split is a security boundary, not an optimisation, and :class:`WorkerContextBuilder` enforces it by dropping every narrative domain outright rather than trusting a prompt to stay on topic." — the very first thing a reader of the module sees; contradicts the class docstring 490 lines later.
- [VERIFIED docs/data/data-lifecycle.md:173-178] "**Worker packet** — `WorkerContextBuilder.handle()` … drops all narrative domains … This is a security boundary: strategy/identity never enters the sandbox." — presented as live data-lifecycle behavior.
- [VERIFIED docs/architecture/component-interactions.md:94] component inventory row lists `PlannerContextBuilder / WorkerContextBuilder` with Consumers "Orchestrator (`_hydrate`)" — false for the worker builder: `_hydrate` calls only `CONTEXT_BUILDER_PLANNER` [VERIFIED src/paa/pipelines/builtin.py:793-839].
- [VERIFIED docs/modules/context.md:61-64] dependency table: "`ChiefOrchestrator` → context builders | `handle()` | Hydrate phase" — implies both builders run at hydrate.
- [VERIFIED docs/modules/agents.md:89-92] and [VERIFIED docs/backend/modules-and-services.md:167-177] describe the two hard rules as current behavior ("fails on vacant slots (`hydration_required` …) rather than dispatching an unprepared worker") without the wiring caveat.

**Precision the issue misses (important for wording the fix):** the boundary is *vacuous*, not *violated*. The worker today receives **no retrieved context at all** — `_execute_steps` passes only the plan-step dict; `WorkerCell` turns the step's `command` into a `SandboxSpec` with `env={}` ("never inherit the host environment", [VERIFIED src/paa/agents/reasoning.py:555]) and a jailed/scratch workspace. No narrative can leak into a sandbox *via a worker packet* because no worker packet is ever built. The overclaim is that docs present a filtered delivery that does not happen — the true statement is "nothing is delivered, so nothing is filtered." Also note the *gatherer-side* worker rules are live and tested independent of the builder ([VERIFIED src/paa/context/gatherer.py:386-401] `compile_worker_packet` narrative-drop + `worker_token_ceiling` default; [VERIFIED src/paa/config.py:233] `worker_token_ceiling` is a real settings field; [VERIFIED tests/context/test_gatherer.py:506-564] four worker-packet tests). Only the *builder's invocation* is dead.

**Prior fix attempts (git history):** the wiring-status paragraph was added by commit 62b8100e (2026-12-09, WS-M6 wave) which explicitly routed the actual wiring as "NOT_FEASIBLE in-scope (wiring in runtime.py/router.py) — routed to owners" [RAN `git show 62b8100e` -> diff adds the docstring paragraph only]. The ledger row was dispositioned WONTFIX-DOCUMENTED by commit 8264fb38 (2026-12-17, wave-3 reconciliation). No commit ever attempted the wiring itself. Classification: **EXISTS** (not MISCLASSIFIED — but the issue's headline "boundary documented as enforced" is exactly right only for the sites above; the class docstring, runtime comment and ledger are honest, which the issue itself concedes).

## 2. ROOT CAUSE

- **Symptom:** security documentation (one source docstring + five docs) asserts a planner/worker context boundary that is never exercised; the audit ledger simultaneously records the opposite and calls it closed.
- **Mechanism:** `WorkerContextBuilder` exists to satisfy RFC §2.1 agent 5 (worker context builder; hydration-token halt — [VERIFIED "docs/Core Architecture Specification and Production Runtime RFC.md":299-308]). The runtime constructs and registers it, but the execution strategy — the built-in pipeline — was rebuilt on `StageAgents` slots (P1.2), whose slot set (planner/policy/worker/critic/context_builder) predates and never included a worker-context stage; the orchestrator deliberately dropped its direct per-stage references in favor of that single holder [VERIFIED src/paa/agents/orchestrator.py:302-317]. Consequently `_execute_steps`'s dispatch shape `{"step", "index"}` never consults any builder, and `WorkerCell`'s contract has no context input at all.
- **Origin (why it persists):** the WS-M6 remediation wave hit the boundary from the *agents* slice, found the wiring point in another module (`pipelines/builtin.py`), and — per the wave's judgement-item rule — disclosed instead of wiring, adding the class-docstring paragraph. The 2026-12-18 audit wave 3 then dispositioned the ledger row WONTFIX-DOCUMENTED, treating "stated in its own docstring" as closure. The disclosure was written into the class docstring and the runtime comment, but the **module docstring** (the primary claim site) and the five docs that restate the enforcement claim were never reconciled. The docs-references lock cannot catch this class of rot: a `path:line` that lands on a non-blank wrong line passes [VERIFIED tests/conventions/test_docs_references.py:27-48 scope; AGENTS.md:488-503 documents exactly this blind spot], and indeed all the refs in these docs have drifted to wrong-but-non-blank lines (e.g. `context_agents.py:436`/`:446` now point into unrelated code — [RAN `sed -n '436p;446p'` -> graph-element construction / planner role assignment]).

## 3. BLAST RADIUS

Queries run and counts (all [RAN]):
- `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/` → 11 hits / 5 files (context_agents.py, runtime.py ×3, orchestrator.py ×2 via constructor+register loop, dispatch.py:234 `BUILTIN_ROLE_REQUIRED_CAPABILITIES` entry, core/types.py:1112 enum).
- `rg "worker_context_builder" src/` → 3 hits (orchestrator.py:232 ctor param, :288 register loop; runtime.py:1229 pass-in).
- `rg "WorkerContextBuilder" docs/` → 9 non-agent-ops files: backend/modules-and-services.md:169,172; modules/agents.md:10,90; modules/context.md:62; data/data-lifecycle.md:174; architecture/component-interactions.md:94; architecture/repository-map.md:58 (neutral export list); backend/overview.md:38 (neutral); Audit/agent-11-graph.md:52 (wiring facts, accurate). Plus run-trail files under docs/agent-ops/ (excluded from the docs lock).
- `rg "context_agents\.py:\d+" docs/ README.md AGENTS.md` excluding agent-ops/plans → **51 references in 20 files** point into `src/paa/agents/context_agents.py` (top: docs/Audit/agent-10-vector.md 6, agent-11-graph.md 5, agent-08-context-tokens.md 5, modules/context.md 4, data/persistence-and-storage.md 4, data/data-lifecycle.md 4). Any line-count change in that source file shifts a subset of these → re-anchor + *read* each (the lock's blind half).
- Tests covering the area: [RAN `pytest tests/agents/test_context_agents.py tests/pipelines/test_builtin.py tests/agents/test_orchestrator.py --collect-only -q` → 29 / 11 / 43 collected]. `rg "WorkerContextBuilder|context_builder_worker" tests/` → 12 hits in tests/agents/test_context_agents.py + 1 in test_coding_specialist_p011.py (role-set enumeration only) + test_orchestrator.py:79 (harness passes the slot through, asserts nothing about it).
- Blast radius of option (a) (wiring) if attempted: `rg "CONTEXT_HYDRATED|CONTEXT_HYDRATION_REQUESTED" tests/` → 24 + 14 occurrences across 8 test files (test_orchestrator.py exact-sequence suites, integration/test_end_to_end.py, pipelines/test_builtin.py, ledger replay/recovery/store/sweep tests) — all of which pin event order and would need re-pinning; plus `TestStageAgents.test_every_slot_is_none_by_default` [VERIFIED tests/pipelines/test_builtin.py:384-391]; plus the phase-map constraint [VERIFIED src/paa/ledger/replay.py:153-154] (`CONTEXT_HYDRATION_REQUESTED→HYDRATING`, `CONTEXT_HYDRATED→PLANNING`) which forbids emitting those events mid-execution without corrupting the projection; plus replay/recovery idempotency for per-step worker packets; plus recovery-sweep re-dispatch of worker-context for resumed steps.
- Consumers of the honest disclosures (must not be deleted by the fix): class docstring paragraph, runtime comment, audit ledger row — none is contractually consumed by code; only the ledger CSV is (potentially) parsed as data.

## 4. FIX OPTIONS

**Option (a) — the issue's first alternative: wire the builder into the worker path + "worker cannot read out-of-scope context" test. NOT RECOMMENDED in this PR.**
What it actually requires (verified against current shapes):
1. `StageAgents` gains a `worker_context_builder` slot [src/paa/pipelines/builtin.py:231-245] and `ChiefOrchestrator.__init__` forwards it [src/paa/agents/orchestrator.py:309-317]; `TestStageAgents` updated.
2. `_execute_steps` must, per step, call the builder before dispatch and define failure semantics for its two hard outcomes: `hydration_required` (park the step? burn a retry? new park reason?) and the narrative-leak `ValueError`. Each choice changes ledger-visible behavior.
3. Ledger events: the planner hydrate emits `CONTEXT_HYDRATION_REQUESTED`/`CONTEXT_HYDRATED` [builtin.py:820-866]; the phase map maps those to HYDRATING/PLANNING [replay.py:153-154], so a worker-context stage cannot reuse them mid-execution — new informational EventTypes (each requiring `core/types.py` + `replay.py` `_NO_PHASE_CHANGE` + emitter, per AGENTS.md's EventType checklist) or no events at all (which strains "ledger is truth" for a stage whose `touch_recalled` side effect advances derived state).
4. **The unsolved design hole: there is no delivery channel for a worker packet.** `WorkerCell` builds `SandboxSpec(command=argv, env={}, workspace)` [reasoning.py:547-568]; the sandbox command cannot receive a Python dict. Delivering packet content means writing files into the jail (a pre-commit side effect needing its own ledger treatment and workspace-drift reconciliation) or argv-passing. Until that design exists, wiring the builder produces a packet that is built, filtered, and *delivered to nobody* — enforcement theater that would itself be an honesty problem, and the requested test ("a worker cannot read out-of-scope context") would pass vacuously because the worker still reads no context at all.
5. Cost/risk: exact-sequence tests across 8 files re-pinned; replay/recovery/resume semantics per step; token accounting per step against modality ceilings; concurrency of per-step dispatch.
Estimate: cross-domain (pipelines + orchestrator + core/types + ledger/replay + recovery + reasoning + many test files), contract changes (StageAgents schema, possible EventType set, EXECUTION_REQUEST payload shape, possible park reason) → **DEEP**, and it contradicts two prior, recorded owner decisions (WS-M6 "routed to owners"; wave-3 WONTFIX-DOCUMENTED with the wiring point named). The repo's own convention says a deviation from the RFC without an ADR is a review failure — wiring would also demand an ADR (none exists today; [RAN `rg -l "worker context|WorkerContextBuilder" docs/adr/` → no ADR covers it]).

**Option (b) — the issue's second alternative: reword the security docs so they stop claiming runtime enforcement. RECOMMENDED.**
- Reword the module docstring sentence [context_agents.py:11-13] to carry the same caveat the class docstring already carries ("enforces … *when it runs*; the built-in pipeline does not dispatch a worker-context stage, so the boundary is available, not exercised"). Prefer a **line-count-neutral reword** so the 51 in-scope refs into this file don't shift (or re-anchor them all, reading each).
- Reword the five docs sites (§1 list) to state the available-but-unwired truth precisely — not "no boundary exists" (the class rules are real and tested; the gatherer's worker-packet rules are live code) but "the builder is constructed and registered, is reachable only by explicit delegation by name, and the built-in pipeline's execute stage never requests a worker packet; the worker today receives only its step — no retrieved context is delivered at all."
- Re-open → close the audit ledger row: findings-ledger.csv row 82 flips from `WONTFIX-DOCUMENTED` to its terminal fixed status with the fix commit in `fix_commits`, title updated; progress.md:88-90 note + the MEDIUM totals text ("0 (1 wontfix-documented)", line 96) updated consistently. CSV itself is not scanned by the docs lock (markdown-only scope — [VERIFIED test_docs_references.py:27-48]); progress.md is.
- Add a **wiring-disclosure test** in tests/agents/test_context_agents.py modeled on the repo's own precedent `tests/sandbox/test_recursion.py::TestWiringDisclosure` [VERIFIED :226-271]: assert (i) the *module* docstring discloses the unwired state (red on current main — the module docstring lacks any caveat — so it is a genuine must-fail-before-fix pin), and (ii) a structural pin that `_STAGE_ROLES` contains no `CONTEXT_BUILDER_WORKER` mapping and `StageAgents` has no worker-context field — so a future wiring attempt fails the test until the disclosure is updated (the TestWiringDisclosure pattern exactly).
- Tradeoffs: leaves the RFC §2.1 agent-5 behavior unimplemented (already the recorded state; the RFC is a spec, not a runtime claim, and should not be edited); the honesty debt is paid in prose, not code. This matches the issue's own "or" clause and both recorded owner decisions.

**Recommendation: (b).** Evidence-based reasons: invasiveness asymmetry (5 doc files + comment-only source + 1 test file + ledger row vs. a cross-module contract change with an unsolved delivery design); the (a) security payoff today is zero-to-negative (no context is delivered to workers at all, so there is nothing for the boundary to filter, and a filtered-but-undelivered packet adds no real containment); and two prior waves explicitly deferred the wiring to owners — attempting it inside a UX-fix PR would violate the repo's atomic-phase and blast-radius discipline.

## 5. WRITE-SET / CONTRACT-SET / DEPENDS-ON / ENV-SET

**Write-set (option b, recommended):**
- `src/paa/agents/context_agents.py` — module docstring reword (lines 5-13 zone), line-count-neutral preferred.
- `docs/data/data-lifecycle.md` — "Worker packet" section (173-178) + re-anchor its rotted refs (`context_agents.py:436`, `:446`).
- `docs/architecture/component-interactions.md` — row 94 consumers column + ref `agents/context_agents.py:296` (rotted).
- `docs/modules/context.md` — rows 61-64 + refs (`context_agents.py:310`, `:297`, `builtin.py:656` — all rotted).
- `docs/modules/agents.md` — context_agents section 89-92 + refs (`:236`, `:287`, `:446` rotted; live anchors: PlannerContextBuilder class 443 / handle 448; WorkerContextBuilder class 492 / handle 515 / narrative filter 527 / hydration failure 543-549 / leak raise 551-560).
- `docs/backend/modules-and-services.md` — section 167-177 + refs (`:123`, `:446` rotted; expander fallback lives at 147-161).
- `docs/Audit/remediation/findings-ledger.csv` — row 82 (status, title, fix_commits).
- `docs/Audit/remediation/progress.md` — row-82 note (88-90) + MEDIUM totals line.
- `tests/agents/test_context_agents.py` — new `TestTheWorkerBuilderWiringDisclosure` (2-3 tests).
- `README.md` — regenerate status block via `scripts/status.py --write` if src/test line counts change (CI `status --check`).
- NOT touched: RFC spec doc, docs/agent-ops/** (run trail, lock-excluded), docs/plans/**, the class docstring and runtime comment (already honest — keep), archives under docs/Audit (historical audit reports; leave).

**Contract-set: none.** No signatures, schemas, ledger events, config, or API surfaces change. The audit CSV row is documentation state, not a runtime contract. (Option (a) would have changed: `StageAgents` schema, possibly `EventType`, the `EXECUTION_REQUEST` payload shape, and step-retry/park semantics.)

**Depends-on:** nothing new (no dependencies; uv.lock frozen; no new extras). No other wave task overlaps these files (mission table: no other task touches context_agents.py or the audit ledger row 82).

**ENV-SET:** the shared dev venv `/home/z/my-project/work/venv-dev` with `PYTHONPATH=src` suffices for `pytest tests/agents tests/conventions tests/pipelines`, `ruff check src tests`, `mypy src`, and `python scripts/status.py --write`. No servers (no postgres/S3 needed).

## 6. TEST PLAN

New tests (belong in `tests/agents/test_context_agents.py`, beside the existing worker-builder suites):
1. `TestTheWorkerBuilderWiringDisclosure::test_the_module_docstring_discloses_the_unwired_state` — asserts the module docstring states the builder is not dispatched by the built-in pipeline / boundary not runtime-enforced. **Must FAIL on current main** (module docstring carries only the unqualified "enforces" claim at lines 11-13) and pass after the reword. This is the red→green proof the issue's checkbox is discharged by (b).
2. `TestTheWorkerBuilderWiringDisclosure::test_the_class_docstring_keeps_its_wiring_status` — pins the existing class-docstring paragraph (guards against a future edit deleting the honest disclosure; mirrors `TestWiringDisclosure`'s "fails if the disclosure is removed" intent).
3. `TestTheWorkerBuilderWiringDisclosure::test_no_stage_role_reaches_the_worker_builder` — structural: `AgentRole.CONTEXT_BUILDER_WORKER not in _STAGE_ROLES` (import from `paa.pipelines.builtin`) and `"worker_context_builder" not in StageAgents.__dataclass_fields__`. Fails if someone wires the stage without updating the disclosures — the same reconciliation lock the sandbox module uses.
4. (Optional, cheap, high-value) `test_the_runtime_registers_the_builder_for_delegation_only` — asserts the shipped manifest registry (`shipped_registry().ids()`) contains no `context_builder_worker` row (so delegation to it can only ever hit the auto-minted read-only manifest — pinning that no dispatch vocabulary grants it write authority). [VERIFIED src/paa/agents/manifest.py:478-486 shipped rows: worker, coding_specialist, critic, strategic_planner + 3 external; no context_builder_worker.]

Existing tests that must stay green: `tests/agents/test_context_agents.py` (29 collected — includes `TestTheWorkerPacketCarriesNoNarrative` and the touch-side-effect suite), `tests/conventions/test_docs_references.py` (docs-references lock over every re-anchored ref), `tests/pipelines/test_builtin.py` (11), `tests/agents/test_orchestrator.py` (43), plus the full gate (`ruff`, `mypy`, `pytest tests/`).

Edge/hostile cases for the doc reword itself: every touched `path:line` ref must be *read* at its new target (the lock only proves non-blank — AGENTS.md:500-503); if the module-docstring edit changes line count, all 51 in-scope refs into `context_agents.py` must be re-anchored in the same PR; docs/Audit markdown (in lock scope, unlike agent-ops) must keep its refs valid after progress.md edits. Concurrency: N/A for (b) (comment/doc/test-only change).

If the orchestrator later chooses (a) despite the recommendation, the test plan must add: pipeline-level test seeding a narrative-domain fact and asserting the worker's dispatched payload carries no narrative element and that `hydration_required` parks/fails the step without side effects (touch-count zero — pattern exists at test_context_agents.py:639-706), plus re-pinning of all exact-sequence suites (8 files, 24+14 event refs) and the StageAgents slot test.

## 7. CLASSIFICATION

**SURFACE** (for the recommended fix (b)): one domain (documentation honesty + disclosure pins), ~9 files, no runtime contracts, no schema/event/config change, no concurrency/auth/data-loss surface; single test file addition. — Had option (a) been chosen: **DEEP** (cross-module pipelines/orchestrator/ledger/recovery/reasoning; StageAgents schema change; likely new EventTypes; per-step replay/recovery idempotency; unresolved sandbox delivery design; 8 test files re-pinned). The classification above is for the work actually recommended.

## 8. CONVENTIONS THAT CONSTRAIN THE FIX (AGENTS.md + mission)

- **path:line references are promises** (`tests/conventions/test_docs_references.py`): docs/ + README + AGENTS.md in scope; docs/agent-ops and docs/plans excluded; `docs/Audit/**.md` IS in scope. A corrected reference must be *read*, not merely re-numbered (AGENTS.md:488-503). Prefer a line-count-neutral module-docstring reword; otherwise re-anchor all 51 refs into context_agents.py the same commit.
- **README status block**: every PR changing src/tests file or line counts must run `PYTHONPATH=src scripts/status.py --write` and commit README.md; CI runs `status --check` (mission 00-mission.md:33-34, 52).
- **Gate**: `ruff check src tests` = 0 findings, `mypy src` = 0 errors (strict + warn_unreachable) — comment/docstring-only edits preserve both; do not add noqa/type: ignore.
- **Docstrings are load-bearing** (RFC/ADR citations; AGENTS.md:231-233): keep RFC §2.1/§2.2 citations in the reworded docstring; do not delete the class-docstring wiring paragraph or the runtime.py comment.
- **No new dependencies**; uv.lock frozen; pyproject.toml is a hotspot (untouched).
- **tests/conventions/** locks must not be weakened; conventions tests are the enforcement of the docs-promise rule.
- **Ledger-first invariant**: (b) touches no ledger events, no replay, no snapshots — no migration concerns; the audit findings CSV is a docs artifact, not the runtime ledger.
- **AGENTS.md line-number discipline**: documentation quotes AGENTS.md by line number; no AGENTS.md edit is needed for (b) — don't add rules mid-file if it ever were.
- **Workflow**: investigate (this report) → implement in atomic phases → independent reviewer per phase → final reviewer → green gate before PR (AGENTS.md:518-562). One branch `fix/82-worker-context-builder`, one PR, signed devansh1012007.

## 9. ACCEPTANCE CRITERIA (measurable; implementer knows done)

For the recommended option (b):
1. `rg -n "enforces it by dropping every narrative domain outright" src/paa/agents/context_agents.py` returns a sentence now qualified with the wiring caveat (or the claim is removed) — no unqualified present-tense enforcement claim remains in the module docstring.
2. `docs/data/data-lifecycle.md` "Worker packet" section states the builder is constructed/registered but never dispatched by the built-in pipeline, and no sentence asserts "strategy/identity never enters the sandbox" as a present, builder-enforced boundary.
3. `docs/architecture/component-interactions.md` row 94 and `docs/modules/context.md` dependency rows no longer name `Orchestrator (_hydrate)` / "Hydrate phase" as a consumer of the *worker* builder; `docs/modules/agents.md` and `docs/backend/modules-and-services.md` worker-builder descriptions carry the available-but-unwired caveat.
4. Every `path:line` ref touched or shifted by the edit resolves to a line that actually holds what the sentence claims (spot-verified by reading; the lock only proves non-blank) — and `tests/conventions/test_docs_references.py` is green.
5. `docs/Audit/remediation/findings-ledger.csv` row 82 status is no longer `WONTFIX-DOCUMENTED` (flipped to the ledger's fixed-status with the fix commit recorded; title updated to the docs-reconciliation outcome); `docs/Audit/remediation/progress.md` row-82 note and MEDIUM totals updated consistently.
6. New disclosure tests in `tests/agents/test_context_agents.py` pass, and the module-docstring disclosure test is demonstrated red on pre-fix code (red→green evidence in the PR).
7. Full gate green: `ruff check src tests` 0 findings; `mypy src` 0 errors; `pytest tests/ -q` green (same skips as main); `python scripts/status.py --check` green (README regenerated if line counts moved).
8. The RFC spec document, the class docstring paragraph, the runtime comment, and docs/agent-ops run-trail are untouched.

For option (a) (only if the operator explicitly overrides the recommendation — NOT this PR): StageAgents gains the slot; a pipeline-level test proves a dispatched worker's payload contains no narrative-domain element and that `hydration_required` fails/parks the step with zero side effects; all exact-sequence suites re-pinned; a new ADR records the design (delivery channel included) per the RFC-deviation rule.

---

## Appendix A — evidence index (queries and results)

- [RAN `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/` → 11 hits: dispatch.py:234, context_agents.py:12,66,492,504,513; runtime.py:37,1229,1635,1665; core/types.py:1112]
- [RAN `rg "worker_context_builder" src/` → orchestrator.py:232,288; runtime.py:1229]
- [RAN `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/paa/api src/paa/cli src/paa/coder src/paa/pipelines` → no hits (nothing dispatches it)]
- [RAN `pytest tests/agents/test_context_agents.py tests/pipelines/test_builtin.py tests/agents/test_orchestrator.py --collect-only -q` → 29 / 11 / 43 collected]
- [RAN `rg "context_agents\.py:\d+" docs/ README.md AGENTS.md` (excl. agent-ops, plans) → 51 refs / 20 files]
- [RAN `rg "CONTEXT_HYDRATED" tests/` → 24 occurrences / 8 files; `rg "CONTEXT_HYDRATION_REQUESTED" tests/` → 14]
- [RAN `git log --oneline -12 -- src/paa/agents/context_agents.py`; `git show 62b8100e` (WS-M6, 2026-12-09 — added the class-docstring wiring-status paragraph; commit message says wiring routed to owners); `git log --follow findings-ledger.csv` (row 82 dispositioned by 8264fb38, 2026-12-17; CSV last touched 708dfe5e, 2026-12-23)]
- [RAN `rg -l "worker context|WorkerContextBuilder" docs/adr/` → no ADR covers the worker-context wiring/deviation]
- [RAN `sed -n '236p;287p;436p;446p' src/paa/agents/context_agents.py` → all cited doc line-refs land on unrelated code (rotted-but-non-blank, passing the lock)]
- Key verified anchors: builder class `context_agents.py:492`; handle `:515`; narrative filter `:527`; hydration-required failure `:537-549`; leak raise `:551-560`; module-docstring enforcement claim `:11-13`; class wiring caveat `:503-510`; runtime construction `runtime.py:1635-1637`; registration `:1665`; orchestrator pass-in `:1229`; register loop `orchestrator.py:285-297`; StageAgents `builtin.py:231-245`; `_STAGE_ROLES` `:133-139`; `_execute_steps` dispatch `:903-970` (payload `{"step","index"}` at `:926-929`); `_hydrate` planner-only `:793-839`; phase map `replay.py:153-154`; shipped manifest rows `manifest.py:478-486`; WorkerCell spec `reasoning.py:547-568` (`env={}` at `:555`); worker_token_ceiling `config.py:233`; audit row `findings-ledger.csv:82`; progress note `progress.md:88-90,96`.

*Report complete. Read-only respected: no source files were modified; only this report file was created/updated.*
