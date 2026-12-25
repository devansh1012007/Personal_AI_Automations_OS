# W1-IMPL-82 — Implementation report: WorkerContextBuilder wiring disclosure + boundary docs reconciliation

Run: 20261224-ux-fixes · wave 1 · implementer 4-i · repo: /home/z/my-project/work/wt/issue-82 (branch fix/82-worker-context-builder, based on main @ 91283a9d — NOT 593ee0aa as the brief stated; all INV-82 anchors were re-verified against current code before editing)

<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-82 | task: T-82 | status: DONE
code_commits: 5a351cc9 b1367045 1eacbcc8 | pr: #238 (https://github.com/devansh1012007/Personal_AI_Automations_OS/pull/238)
files_changed: 10 | tests: added 5, changed 0 | scoped_run: pass
contracts_changed: none | status_block_regen: yes
ownership_violations: none | deferred_dependencies: none
confidence: high
<!-- ORCH-DIGEST:END -->

## 1. Task restated

Issue #82: `WorkerContextBuilder` is constructed+registered but unreachable at runtime (the built-in pipeline has no worker-context stage slot), while the module docstring and five docs still present the planner/worker context split as an enforced security boundary; audit ledger row 82 was `WONTFIX-DOCUMENTED`. Chosen fix (INV-82 option (b), orchestrator decision): reword the module docstring + 5 docs to state the builder is available-but-unwired (the worker receives no retrieved-context packet at all today), add a wiring-disclosure test modeled on `tests/sandbox/test_recursion.py::TestWiringDisclosure`, flip ledger row 82 open→closed (`FIXED-ON-TOUCH`) and keep `progress.md` totals consistent. No wiring (option (a)) in this PR.

## 2. Verification the problem exists (my own evidence, on 91283a9d)

All load-bearing INV-82 anchors re-verified before editing (INV was verified against 593ee0aa; drift found and noted):
- `runtime.py:1635` WorkerContextBuilder construction; `:1229` `worker_context_builder=agents["context_builder_worker"]`; `:1665` `"context_builder_worker"` registration; runtime WS-M6 wiring comment present — all ✓.
- `orchestrator.py:232` ctor param, `:288` register loop ✓.
- `pipelines/builtin.py`: `_STAGE_ROLES :133` (exactly five roles), `StageAgents :231` (exactly five slots), `_execute_steps` dispatches WORKER with `{"step","index"}` only, `_hydrate :793` ✓.
- `context_agents.py`: module docstring unqualified enforcement claim at `:11-13` (the defect); WorkerContextBuilder class `:492`, handle `:515`, narrative blocklist `:527-528`, hydration failure `:537-549`, leak raise `:551-560`, honest class-docstring wiring paragraph `:503-510` ✓.
- `manifest.py shipped_registry().ids()` = `('claude-code','codex','coding_specialist','critic','opencode','strategic_planner','worker')` — no context_builder row (constructed fine in the sandbox venv).
- Ledger row 82 = `WONTFIX-DOCUMENTED` ✓; progress.md row-82 note `:88-90`, MEDIUM "0 (1 wontfix-documented)" at `:96` and `:115`, Total "(13 wontfix-documented)" at `:117` ✓.
- `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/` → only construction/registration/enum sites; nothing in api/cli/coder/pipelines dispatches it ✓ (matches INV).

Red proof (fail-before evidence): after adding the new tests and BEFORE the src reword, `pytest tests/agents/test_context_agents.py::TestTheWorkerBuilderWiringDisclosure -q` reported `FF...` — `test_the_module_docstring_discloses_the_unwired_state` and `test_the_module_docstring_no_longer_overclaims` FAILED on un-fixed main; the other three pins (class docstring, stage roles/slots, shipped manifest) passed, pinning the already-honest state.

## 3. Approach + alternatives

Option (b) per INV-82 recommendation (docs honesty + disclosure pins + ledger flip), over option (a) wiring: (a) is DEEP — StageAgents slot, mid-execution ledger-event semantics (phase map forbids reusing hydration events), no sandbox delivery channel exists, 8 exact-sequence test files re-pinned, ADR required — and its security payoff today is zero (no context is delivered to workers at all, so there is nothing for the boundary to filter). The src edit is line-count-neutral (2 lines swapped) so the 51 in-scope `context_agents.py:NNN` citations elsewhere do not shift; every ref I touched/rotted-and-fixed was re-anchored by reading the target line.

## 4. Per-file changes

- `src/paa/agents/context_agents.py` — module docstring `:11-13` reworded, line-count-neutral: "…enforces it — when it runs — by dropping every narrative domain outright; the built-in pipeline never dispatches it today." RFC §2.1/§2.2 citations and the class docstring untouched.
- `tests/agents/test_context_agents.py` — new `TestTheWorkerBuilderWiringDisclosure` (5 tests; see §6).
- `docs/data/data-lifecycle.md` — Worker packet section: available-but-unwired statement; "security boundary: strategy/identity never enters the sandbox" claim removed, replaced by "no retrieved context … is delivered to a sandbox at all"; refs re-anchored by reading: `:224`→`:243` (hot-facts decay), `:377`→`:448` (planner handle), `:436`→`:515` (worker handle), `:446`→`:543` (hydration failure).
- `docs/architecture/component-interactions.md` — row 94: consumers column scoped to the planner builder (`_hydrate`); worker builder "delegation-addressable only"; ref `:296`→`:443`/`:492`.
- `docs/modules/context.md` — dependency rows: worker builder "registered, never dispatched"; hydrate consumer named the *planner* builder; refs `:310`→`:464` (compile), `:297`→`:530` (compile_worker_packet), `builtin.py:656`→`:793` (_hydrate), expander fallback `:123`→`:158`.
- `docs/modules/agents.md` — context-builder section caveat; refs `:236`→`:443`, `:287`→`:492`, `:446`→`:543`, fetch-tier row `:144/:244/:341`→`:163/:263/:412` (hot facts/semantic/graph methods).
- `docs/backend/modules-and-services.md` — responsibility caveat; hydration failure scoped "when the builder runs"; refs `:123`→`:158`, `:446`→`:543`.
- `docs/Audit/remediation/findings-ledger.csv` — row 82: `WONTFIX-DOCUMENTED`→`FIXED-ON-TOUCH`, title records the reopen-and-close outcome, `line_after_pull` 428→11 (the reworded claim site), fix_commits `5a351cc9 b1367045`.
- `docs/Audit/remediation/progress.md` — row-82 note rewritten (reopen-and-close with fix commits + branch); MEDIUM rows at :96 and :115: 210 fixed + "0 (1 wontfix-documented)" → 211 fixed, 0 remaining; Total rows :98 284→285 fixed and :117 660→661 fixed, "(13 wontfix-documented)"→"(12 wontfix-documented)". Historical tables at :5-11/:42-48/:64-70 untouched.
- `README.md` — status block regenerated (`scripts/status.py --write`): tests collected 10,063→10,068; src physical lines unchanged (170,104) — the src edit is line-count-neutral.

## 5. Blast radius checks (greps/runs)

- `rg "WorkerContextBuilder|CONTEXT_BUILDER_WORKER|context_builder_worker" src/` — 11 hits / 5 files, all construction/registration/enum — no new dispatch introduced, none removed.
- `git diff --stat 91283a9d..HEAD` — exactly 10 files: the 9 write-set files + README; RFC spec, class docstring, runtime comment, `docs/agent-ops/**` untouched (INV AC #8 ✓).
- `pytest tests/conventions -q` (full conventions dir, run once at the end) — green (exit 0), including the docs-references lock over every re-anchored ref and the `PINNED_ANCHORS` table (`component-interactions.md` `context_agents.py:443` pin unaffected — the src edit is line-neutral).
- Sibling-overlap note: `tests/agents/test_context_agents.py` is shared with sibling #207 per the brief; my change is append-only (new class at EOF), minimizing textual collision risk.

## 6. Tests

Added `TestTheWorkerBuilderWiringDisclosure` in `tests/agents/test_context_agents.py`:
1. `test_the_module_docstring_discloses_the_unwired_state` — **RED on main** → green after the reword (asserts "when it runs" + "never dispatches" appear in the module docstring).
2. `test_the_module_docstring_no_longer_overclaims` — **RED on main** → green (asserts the pre-#82 unqualified "enforces it by dropping" sentence is gone).
3. `test_the_class_docstring_keeps_its_wiring_status` — pins the WS-M6 wiring-status paragraph tokens ("Wiring status", "context_builder_worker", "available rather than exercised", "runtime-enforced guarantee") against future deletion.
4. `test_no_stage_role_or_slot_reaches_the_worker_builder` — structural reconciliation pin: `AgentRole.CONTEXT_BUILDER_WORKER not in _STAGE_ROLES`; no `worker_context_builder` field on `StageAgents.__dataclass_fields__`. A future wiring attempt fails this test until the disclosures are updated.
5. `test_the_builder_is_delegation_only_not_a_shipped_manifest_row` — no shipped manifest id contains "context_builder" (delegation-only reachability).

Long-run answers: **Source** — no code paths changed (comment/docstring/test-only; `StageAgents`/`_STAGE_ROLES` unchanged). **Load** — nothing at runtime changes; the tests import the modules they pin (cheap; `shipped_registry()` verified constructible in the sandbox venv). **Hostile** — the disclosure tests assert on docstrings and static structures; a hostile edit that reverts the docs or wires the stage without disclosure goes red. **Operability** — no CLI/API surface touched; `scripts/status.py --check` green. **Reversal** — demonstrated: 2 of 5 tests fail without the fix (documented in §2 and in commit 5a351cc9's test-first ordering, following the repo's `bb7d502` test-first precedent).

## 7. Commands run and results

- `PYTHONPATH=src venv-dev python -m pytest tests/agents/test_context_agents.py -q` — 34 passed (29 pre-existing + 5 new), exit 0.
- Red check pre-fix: `...::TestTheWorkerBuilderWiringDisclosure -q` → 2 FAILED (module-docstring tests), 3 passed.
- `pytest tests/conventions/test_docs_references.py -q` — green after every docs edit (11 tests).
- `pytest tests/agents/test_context_agents.py tests/conventions/test_docs_references.py tests/pipelines/test_builtin.py tests/agents/test_orchestrator.py -q` — green, exit 0.
- `pytest tests/conventions -q` (full dir, once, at the end) — green, exit 0.
- `venv-dev python -m ruff check src tests` — "All checks passed!" (one E501 found in the new test, fixed before commit).
- `MYPYPATH=src PYTHONPATH=src venv-dev python -m mypy src` — "Success: no issues found in 318 source files".
- `PYTHONPATH=src venv-dev python scripts/status.py --write` → README block updated (10,063→10,068 collected); `--check` green at the tip.
- `git push -u origin fix/82-worker-context-builder` — pushed (3 commits) before PR creation, per push-early instruction.
- PR created: #238, labels security / area: agents / priority: medium, body carries root cause, per-file changes, fail-before evidence, scope boundaries, `Fixes #82`.

Full local suite NOT run (brief §6 forbids; orchestrator + CI gate it).

## 8. Deviations from the brief/INV (with evidence)

1. Base is main @ 91283a9d (brief said 593ee0aa) — per critical context update; all anchors re-verified, one drift found (below).
2. Extra rotted refs re-anchored in my write-set docs beyond the INV's named list, each re-read at target: `data-lifecycle.md:126` `:224`→`:243`; `data-lifecycle.md:148` `:377`→`:448`; `context.md:78` `:123`→`:158`; `agents.md:114` `:144/:244/:341`→`:163/:263/:412`. Evidence: each old line lands on unrelated non-blank code (the lock's documented blind spot); the new targets were read and hold what the sentences claim. In-write-set honesty debt paid while re-reading citations of the file I edited, per AGENTS.md's re-read rule.
3. progress.md: INV named only line 96 ("0 (1 wontfix-documented)") for the MEDIUM totals; I also updated the identical MEDIUM row at :115 and the Total rows at :98/:117 — without those, the file's own restated totals would contradict the flipped CSV (5 WONTFIX-DOCUMENTED rows → 4, all LOW).
4. Commit order: test-first (red) commit then fix commit — the repo's own precedent (row 88's `bb7d502`, "Fixed test-first"); preserves in-history red→green evidence. Push happened only with the tip green.

## 9. Out-of-scope findings (drift found, not fixed — follow-ups)

- `docs/data/data-lifecycle.md:171` cites `src/paa/agents/orchestrator.py:633` for the HARD_STOP → `AWAITING_HUMAN_ATTESTATION` park; line 633 now lands on unrelated code; the directive handling lives in `pipelines/builtin.py:844+`. Pre-existing rot in a Consumption section outside the named Worker-packet write-set — left for a docs sweep (noted in the PR body as a follow-up).
- The `line_after_pull` semantics for row 82 re-anchored to `context_agents.py:11` per the track-B precedent (rows re-anchored to current handling lines).

## 10. Risks

- Low: docstring-wording tests are token-anchored ("when it runs", "never dispatches"); a stylistic reword of the module docstring that keeps the caveat but drops exact tokens would need a token update. This is the same tradeoff the repo's TestWiringDisclosure precedent accepts.
- Low: sibling #207 shares `tests/agents/test_context_agents.py` and `context_agents.py`; my edits are append-only/swap-only to minimize merge friction.
- None: no contracts, schemas, events, config, or dependencies changed.

*Report complete. Read-only outside the worktree respected; only this report file and the worktree's own files were written.*

---

## SYNC note (2026-12-25, merger 12-h, wave 3) — main-sync merge of 0c30a60d

- Merge: origin/main @ 0c30a60d (platform-fix wave: verify-fence/as_posix + drain-word platform word; plus the big docs citation re-pin wave) into fix/82-worker-context-builder @ a782bfab → merge commit **c4a92aaa** on the branch, pushed (no force).
- Conflict: 1 file, `README.md` (STATUS:BEGIN block only — HEAD 171,753/10,163 vs main 171,886/10,161). Resolved content-honestly by regenerating the block from the merged tree: `PYTHONPATH=src venv-dev python scripts/status.py --write` → 320 files, 171,886 physical lines, 10,166 tests collected; `--check` green. No hand-typed numbers kept.
- PINNED_ANCHORS held: the platform wave did not touch `src/paa/agents/context_agents.py` (no diff vs HEAD); pins re-verified on the merged tree — `:457` `class PlannerContextBuilder(`, `:529` `async def handle(`, `:544` `compile_worker_packet`, `:551` `if packet.vacant_slots:` all still on their pinned lines. No re-pointing needed; the branch's a782bfab pins plus main's entries coexist in `tests/conventions/test_docs_references.py` (merged clean, no conflict in that file).
- Verify on merged tree: `pytest tests/agents/test_context_agents.py tests/conventions/test_docs_references.py tests/docssite/test_crosslinks.py -q` → **63 passed** (pinned anchors included); `ruff check src tests` → 0 findings; `mypy src` → Success, 320 files.
- CI: pull_request run 51691440097 (ci.yml) on c4a92aaa auto-triggered (no dispatch needed) → **completed/success**, all 13 jobs success incl. `status (--check)`; bundle-verify run 51691440147 also success. No fix cycles needed, no blockers.
