# REV-82 — Independent review: PR #238 "fix(agents): stop the docs overclaiming the unwired worker context boundary" (issue #82)

<!-- ORCH-DIGEST:START -->
agent: 7-i | task: T-82-REV | status: DONE
pr: #238 | branch: fix/82-worker-context-builder @ 7d9191d9 (main base 8cb0bbd6)
verdict: REQUEST_CHANGES
counts: 1 BLOCKER, 1 MAJOR, 2 MINOR
blocker: docs-references lock is RED at the PR head — 3 re-anchored citations land on the now-blank `context_agents.py:543` (data-lifecycle.md:172, modules-and-services.md:180, agents.md:92); introduced by incomplete re-anchoring during the two sync merges (code shifted +14 lines; only component-interactions/agents-fetch-tier/runtime refs and the PINNED_ANCHORS pin were re-pinned).
major: 8 further write-set citations are wrong-but-non-blank at HEAD (the lock's blind spot; violates the repo's read-the-line rule) — data-lifecycle :243/:448/:515, agents.md :443/:492, context.md :464/:530/`builtin.py:793`; the merge message "citations per merged tree" and the PR body's "tests/conventions … green" are both false at the merged head.
mission_check: the honesty reword, disclosure tests, and ledger flip are correctly executed (verified below) — the defects are mechanical, introduced by the syncs, and cheap to fix.
confidence: high (every claim below re-derived on 7d9191d9; tests actually run)
<!-- ORCH-DIGEST:END -->

---

## 0. Review scope and method

Read ISSUE-82, INV-82, W1-IMPL-82; then the full diff (`git log --oneline 8cb0bbd6..HEAD` → 5 commits: 5a351cc9 test, b1367045 src reword, 1eacbcc8 docs+ledger, 264ba827 + 7d9191d9 sync merges). Every citation in the write-set docs was checked against the code at HEAD by reading the cited line. Tests actually executed on the shared venv: `tests/agents/test_context_agents.py` (43 passed), `tests/conventions/test_docs_references.py` (1 FAILED — see B1), `scripts/status.py --check` (green), `ruff` on the two changed code files (clean). Read-only respected: nothing in the repo was edited, committed, or pushed.

## 1. Checklist findings

### 1.1 Honesty of the reword (checklist item 1) — PASS

- Module docstring (`context_agents.py:11-13`): "enforces it — when it runs — by dropping every narrative domain outright; the built-in pipeline never dispatches it today." Truly line-count-neutral: the diff swaps exactly 2 lines for 2 (verified in the diff hunk); the 51 in-scope `context_agents.py:NNN` refs elsewhere did not shift from *this* edit.
- RFC §2.1/§2.2 citations preserved; class docstring wiring-status paragraph (`:503-510` → now `:517-524`) and the runtime comment untouched, per the INV's "must not be deleted" constraint.
- All five docs now state available-but-unwired and the vacuous-truth wording ("no retrieved context … is delivered to a sandbox at all" in data-lifecycle.md; "a worker gets its step only" in component-interactions.md:94; "registered, never dispatched" in agents.md:90-94, context.md:61-62, modules-and-services.md:167-180).
- Stale-claim sweep (grep over lock-scope docs for "never enters the sandbox | enforces it by dropping | enforces the boundary | worker context boundary"): no overclaim remains. Remaining `WorkerContextBuilder` mentions are neutral interface/export lists (repository-map.md:58, agents.md:10, modules-and-services.md:174) and the accurate wiring facts in Audit/agent-11-graph.md:52; agent-ops archives are out of lock scope. The investigation's site list was complete.
- ⚠ But see M1: the *citations* attached to the reworded sentences are the part that rotted at HEAD.

### 1.2 The wiring-disclosure test (item 2) — PASS

`TestTheWorkerBuilderWiringDisclosure` (5 tests, all green at HEAD; 43 total in the file):
- **The safety property holds.** `test_no_stage_role_or_slot_reaches_the_worker_builder` asserts `AgentRole.CONTEXT_BUILDER_WORKER not in _STAGE_ROLES` and `"worker_context_builder" not in StageAgents.__dataclass_fields__` — anyone who wires the builder fails this test until the disclosures are updated. That is exactly the TestWiringDisclosure reconciliation pattern (precedent verified at `tests/sandbox/test_recursion.py:226`).
- Red-before verified two ways: (i) W1-IMPL §2 documents `FF...` pre-fix; (ii) re-derived here — main @ 8cb0bbd6's docstring reads "enforces it by dropping every narrative domain outright" (unqualified) and contains neither "when it runs" nor "never dispatches", so tests 1 and 2 must fail on main.
- `test_the_module_docstring_no_longer_overclaims` is the reversal tripwire: the new text "enforces it — when it runs — by dropping" does not contain the substring "enforces it by dropping" (em-dashes break it), so any regression to the old sentence goes red.
- Test 3 pins the class-docstring tokens; test 5 pins delegation-only reachability via `shipped_registry().ids()`. Structural pins verified against code (`_STAGE_ROLES` five roles only; no slot field).

### 1.3 Ledger row 82 + progress.md (item 3) — PASS (with pre-existing m1)

- Row 82: `MEDIUM, src/paa/agents/context_agents.py, 428, 11, <reopened-and-closed title>, w1_a05, 1, FIXED-ON-TOUCH, 5a351cc9 b1367045` — verified by CSV parse. `line_after_pull` 11 = the reworded claim site, consistent with the ledger's re-anchor precedent.
- CSV totals parsed: 673 rows; MEDIUM 211/211 in terminal FIXED* statuses → progress.md's "211 | 211 | 0" ✓; Total fixed 285 (first table) / 661 (all-terminal table) ✓ arithmetic consistent; historical tables untouched (diff shows only the two live tables + the row-82 note).
- Pre-existing (not introduced): progress.md claims 12 wontfix-documented rows; the CSV holds 10 (main held 11 vs 13 claimed). See m1.

### 1.4 Conventions (item 4) — FAIL (B1) / PASS (drift)

- **No uv.lock / pyproject.toml drift**: `git diff 8cb0bbd6..HEAD --name-only` is exactly the 10 files; none are dependency manifests.
- `scripts/status.py --check`: green ("README.md block matches the generated block"); README tests collected 10,158→10,163 = exactly the +5 new tests; src physical lines unchanged (171,753), corroborating the line-neutral claim.
- `ruff check` on the changed files: clean.
- The docs-references lock itself: **RED** — finding B1. The content-pinned `PINNED_ANCHORS` entry for component-interactions.md (`context_agents.py:457` = "class PlannerContextBuilder") was correctly re-pinned during the sync and passes; the blank-line check is what fails.

### 1.5 Long-run test (item 5)

- **Source** — the root cause (the overclaim) is removed from every claim site ✓; but the sync merges reintroduced fresh citation rot of the same honesty class (M1).
- **Load** — no runtime change: docstring-only src edit; tests import what they pin (cheap; `shipped_registry()` constructible).
- **Hostile** — token-anchored docstring tests accept the same tradeoff the repo's own TestWiringDisclosure precedent accepts; a hostile revert of the docs or a stealth wiring both go red (tests 1/2 and test 4 respectively).
- **Operability** — no CLI/API surface touched; status block green.
- **Reversal** — verified: docs regressing to "enforced" fails `test_the_module_docstring_discloses_the_unwired_state` (tokens missing) and `test_the_module_docstring_no_longer_overclaims` (old sentence back).

### 1.6 PR body honesty (item 6) — PASS

Body fetched via `gh pr view 238`: explicitly states option (a) is deliberately out of scope with the concrete reasons (StageAgents slot, mid-execution ledger-event semantics, no sandbox packet-delivery channel, DEEP, deferred to owners per the WS-M6 and wave-3 recorded decisions) — twice (§"option (b)" and §Scope boundaries), plus a disclosed out-of-scope pre-existing rot finding (data-lifecycle.md:171 → orchestrator.py:633). `Fixes #82` present. The body's *numbers* are pre-merge-stale (see m2), but its honesty claims are accurate.

## 2. Numbered findings

**B1 (BLOCKER) — the docs-references lock is red at the PR head.**
Evidence: `pytest tests/conventions/test_docs_references.py -q` on 7d9191d9 → `FAILED test_every_referenced_line_is_not_blank` with exactly:
- `docs/data/data-lifecycle.md:172` cites `context_agents.py:543` — blank
- `docs/backend/modules-and-services.md:180` cites `context_agents.py:543` — blank
- `docs/modules/agents.md:92` cites `:543` — blank
Mechanism: W1 re-anchored the hydration-failure refs against base 91283a9d (failure block then :537-549). Main's advance (91283a9d → 8c628503/8cb0bbd6) inserted 14 lines earlier in the file; the failure block is now :551-563 and line 543 is the blank between the narrative filter (:542) and `compile_worker_packet` (:544). The sync merges re-pinned component-interactions.md (:457/:506), agents.md's fetch-tier row (:177/:277/:426), the runtime refs (:1371/:1951) and the PINNED_ANCHORS pin — but not the :543 family. Main is green (its :224/:377/:436/:446 all land on non-blank lines), so the PR introduces the failure; CI will go red on merge.
Suggested fix: re-point all three to `context_agents.py:551` (`if packet.vacant_slots:`) — or :557/:560 — read each target, re-run `pytest tests/conventions -q` at the merged tip.

**M1 (MAJOR) — 8 more write-set citations are wrong-but-non-blank at HEAD (the lock's documented blind spot; violates AGENTS.md's "a corrected reference must be read, not merely re-numbered" rule, which this PR's own write-set claimed to honor).**
Evidence (each old→actual line content read at HEAD):
- data-lifecycle.md:121 `:243` ("hot facts … decayed confidence at read time") → :243 is the PostgreSQL-ordering comment; the decay read is `confidence = effective_confidence(` at :257 (def/docstring at :177-178).
- data-lifecycle.md:143 `:448` ("`PlannerContextBuilder.handle()`") → :448 = `importance=0.4,` inside `_graph_neighbours`; handle at :462.
- data-lifecycle.md:169 `:515` ("`WorkerContextBuilder.handle()`") → :515 is a class-docstring line; handle at :529.
- agents.md:90 `:443` ("`PlannerContextBuilder`") → :443 = `ContextElement(`; class at :457.
- agents.md:91 `:492` ("`WorkerContextBuilder`") → :492 is a comment inside the planner handle; class at :506.
- context.md:61 `:464` ("`compile()`") → :464 = `declared = …`; the compile call at :478.
- context.md:62 `:530` ("`compile_worker_packet()`") → :530 = `step = …`; the call at :544.
- context.md:64 `builtin.py:793` ("Hydrate phase") → :793 is post-`_execute_steps` code in `run()`; `_hydrate` def at :813.
Borderline (same cause, non-blank and topically adjacent): `context_agents.py:158` (context.md:78, modules-and-services.md:178) now lands on the ctor default `self._expander = expander or _KeywordExpander()` instead of the failure-fallback at :163-172.
All were content-correct at 91283a9d (verified via `git show 91283a9d`) and rotted only via the sync merges. The first merge's message — "docs reword kept; citations per merged tree" — is false for these files, and the PR body's "Scoped gates on the branch tip: … `tests/conventions/test_docs_references.py` … green" is false at the merged head; W1-IMPL §7's green run was pre-merge only. This is exactly the wrong-without-broken rot class the PINNED_ANCHORS docstring calls out, in the very PR that fixes that class of honesty debt.
Suggested fix: one commit re-anchoring the 11 refs (8 + 3 from B1) per the table above, each target read; optionally pin the load-bearing worker-packet chain in `PINNED_ANCHORS` so the next sync cannot silently re-rot it.

**m1 (MINOR) — progress.md wontfix counts don't match the CSV (pre-existing).**
Evidence: progress.md:120-121 claim "12 wontfix-documented"; the CSV parses to 10 `WONTFIX-DOCUMENTED` rows (all LOW). Main @ 8cb0bbd6 had 11 actual vs 13 claimed — the discrepancy predates this PR, which faithfully applied main's 13→12 delta. W1-IMPL §8.3's "5 WONTFIX-DOCUMENTED rows → 4" was itself a miscount. Not introduced here, not fixed here; suggest a one-line follow-up sweep to true-up the parenthetical counts against the CSV.

**m2 (MINOR) — reporting-surface staleness/nits (tree unaffected).**
Evidence: PR body quotes pre-merge numbers (refs `:243/:448/:515/:543`; README "10,063 → 10,068" vs the actual final 10,158→10,163) and repeats the stale gate claim (see B1); W1-IMPL says the new test class was appended "at EOF" while it was inserted before the file's last class (still a pure insertion — no existing test lines modified); the new test class docstring has a garbled sentence ("These tests fail if the disclosure is removed again — and, the reconciliation pattern of `tests/sandbox/test_recursion.py`'s `TestWiringDisclosure`, if the builder is ever wired…" — missing a verb). Update the PR body numbers when B1/M1 land; the docstring nit can ride along or be left.

## 3. Verdict

**REQUEST_CHANGES.** The mission chosen by the orchestrator — reword the overclaim, pin the disclosure, flip the ledger row, leave option (a) documented as deferred — is executed correctly and honestly at every claim site, and the disclosure test has exactly the intended safety property (wiring the builder later cannot happen silently). But the PR head fails the repo's own conventions gate (B1: three blank-line citations, CI-red) and carries ~11 mis-anchored citations introduced by incomplete re-anchoring during the two sync merges (M1) — in a PR whose whole subject is citation-grade honesty. Both findings are mechanical to fix in a single follow-up commit on the same branch; after that, this is an approve.

## 4. Next actions (for the implementer)

1. Re-anchor the 11 citations listed in B1+M1 to the HEAD line numbers given (read each target; re-run `pytest tests/conventions -q` until green at the merged tip).
2. Optionally add `PINNED_ANCHORS` pins for the worker-packet chain (`context_agents.py:529` handle / `:543` narrative filter / `:551` hydration guard) so future syncs can't silently re-rot them.
3. Refresh the PR body's numbers/gate-claims to the post-fix tip.
4. File the follow-up for the pre-existing progress.md/CSV wontfix count drift (m1) and the already-disclosed data-lifecycle.md:171 rot.

*Report complete. Read-only respected: no repo files edited, committed, or pushed; only this review file was written.*
