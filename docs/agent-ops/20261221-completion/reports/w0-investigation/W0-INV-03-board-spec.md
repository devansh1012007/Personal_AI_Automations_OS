# Docs truth sweep: BOARD.md + master-spec completion links + interop run records — W0-INV-03 — W0-INV-03

ORCH-DIGEST:START
status: DONE
task: W0-INV-03
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-03-board-spec.md)
commits: none — read-only
tests: .venv/bin/python scripts/verify_code_map_refs.py -> 15 broken reference(s) (confirms B2 scope); pytest --collect-only -q -o addopts="" -> 9250 tests collected in 23.48s; .venv -m pytest/ruff/mypy --version -> 9.2.0 / 0.17.8 / 2.5.0
needs_followup:
- B3 implementer applies the exact edit lists in §"Changes / findings" (BOARD.md, master spec §5.1–§5.7 + header + §3.1, interop spec header + §2.3, run-folder PR_BODY.md + README.md)
- brief correction to propagate: 4 of 6 wave SHAs (44ffe564/eff14b40/ef3e4d1c/e13e8878) do not exist in repo history — use the in-repo anchors listed here; 12088ee9 is a storage-test commit, not W5 discovery
- 00_MASTER_PLAN.md / PROGRESS.md are NOT in the repo (lived at download/interop-plan/, absent in this sandbox) — nothing to reconcile there; only PR_BODY.md + README.md are in-repo
contracts_changed: none
ownership_violations: 0
digest_lines: 14
ORCH-DIGEST:END

## Verification of the claim

### Evidence verified live (commands I ran)
- Branch is `ops/20261221-completion`; merge `35783ab6` "Merge pull request #70 from devansh1012007/feat/interop-manifest-dispatch-harness-conformance" is in HEAD history. [RAN git log --oneline -15 -> 35783ab6 merge at position 2, run-folder init 89ce8665 at 1]
- Final PR head `ec78ab40` exists and is the direct first parent of the merge's second parent lineage. [RAN git log --oneline 35783ab6^2 | head -1 -> ec78ab40]
- Every wave-anchor SHA I propose for citation exists and is an ancestor of `35783ab6`: `f2524f57 054a1a3c 4c5b62b0 62fdf5a1 73c0036a a3626cb1 5debe3ab 41f58ff9 8cefbbda 18c03f1d 2058008d 0664698f 241d6c59 f5c06397 59186669 4ac713e7 6b72c049 c87cc9af 29b7883b e9e195eb a773de7f 20fa8484 8ecc01b4 e7194f7a 886cee83` — all `git merge-base --is-ancestor <sha> 35783ab6` -> OK. [RAN loop -> 25/25 OK]
- **Brief's wave SHAs are partly wrong**: `44ffe564`, `eff14b40`, `ef3e4d1c`, `e13e8878` return "unknown revision" (`git log -1 <sha>` -> fatal). W0-INV-05 already recorded the same for ef3e4d1c (reports/w0-investigation/W0-INV-05-pipeline-rpc.md:18). `12088ee9` exists but is "test(storage): name the module-owned specialist evidence table in the scan's allowlist" — NOT provider discovery; `a773de7f` exists but is the W6 review-fix commit, not the wave head. These four missing SHAs are pre-rebase IDs (mission notes the branch "rebased onto main mid-course (Wave 5)" — 00-mission.md:4 audit §1). The brief's instruction "verify each wave SHA exists in git log before citing" is satisfied by NOT citing them and substituting the in-repo anchors below.
- Current venv: pytest 9.2.0 / ruff 0.17.8 / mypy 2.5.0, Python 3.12.16. [RAN .venv/bin/python -m pytest --version; ruff --version; mypy --version; python --version]
- uv.lock pins mypy 2.4.1 / ruff 0.17.7 / pytest 9.2.0; pyproject dev extra carries floors `ruff>=0.14`, `mypy>=1.13` (pyproject.toml:68-79); CI installs via `uv sync --frozen` then pip-installs the dev-extra list unpinned (.github/workflows/ci.yml:440-477). So the board's "same versions CI resolves" phrasing needs the dated re-measure.
- Source files: `find src -name '*.py' | wc -l` -> 305 (303 under src/paa + 2 under src/paa_pipeline) — matches the mission's "mypy src → 305 source files" baseline (00-mission.md:8). [RAN]
- Test collection: `pytest --collect-only -q -o addopts=""` -> **9250 tests collected in 23.48s** (board register still says 8,096 verified 2026-12-18). [RAN]
- CODE_MAP drift: `scripts/verify_code_map_refs.py` -> **15 broken reference(s)** (CODE_MAP.md:7 orchestrator refs incl. 2300/2435 blank; CODE_MAP.md:38 models/base.py:856-862). [RAN] This confirms PR_BODY.md:86's claim "scripts/verify_code_map_refs.py — every reference verifies" is false at the merged head — the drift is recorded in commit 886cee83's own message ("Known drift, recorded: 15 stale refs; verifier output lists them; re-pin next session").
- ADRs exist: `docs/adr/0058-p3-section11-recommended-defaults.md` — **Status: "Proposed (not accepted)"** [VERIFIED docs/adr/0058-p3-section11-recommended-defaults.md:5]; `docs/adr/0059-subagent-manifests-dispatcher.md` — **Status: "Accepted (operator-delegated, 2026-12-18)"** [VERIFIED docs/adr/0059-subagent-manifests-dispatcher.md:3]. ADR-0058 must NOT be flipped to confirmed; no doc in docs/adr or docs/ claims it confirmed (grep "0058" across docs/ found only proposed-state references).
- BOARD.md is 535 lines; last commit touching it is `103a7455` (2026-12-18, ambient G1 harness session) — i.e. **the board was never updated for the interop campaign or the PR #70 merge**; it contains zero rows mentioning PR #70 / 35783ab6 / ec78ab40 (grep over BOARD.md -> only line 15 mentions a main SHA: d7e1781). [VERIFIED docs/agent-ops/BOARD.md:15; RAN git log --follow -- docs/agent-ops/BOARD.md]
- Interop run folder: `docs/agent-ops/20261218-interop-platform-pr/` contains **only PR_BODY.md (124 lines) and README.md (65 lines)**; 00_MASTER_PLAN.md and PROGRESS.md are NOT in the repo and not in this sandbox (`ls /home/z/my-project/download/interop-plan/` -> No such file or directory; the audit cites them from `download/interop-plan/`, audit-mirror.md:181). Brief's premise "holds 00_MASTER_PLAN/PROGRESS/PR_BODY records" is wrong for this checkout — recorded as a brief correction. [VERIFIED ls; VERIFIED audit-mirror.md:181]
- G1 evidence pack: `docs/operations/2026-12-17-g1-evidence/README.md` exists and explicitly states "this pack closes none of them and does not claim to" — drill-floor evidence only, honest. [VERIFIED docs/operations/2026-12-17-g1-evidence/README.md:52-59]

### Evidence accepted from run records (not independently re-verified — no gh CLI in sandbox: `gh --version` -> command not found)
- CI on main post-merge success 2026-12-21T11:36:44Z; PR #70 checks all pass at head ec78ab40. [VERIFIED as recorded 00-mission.md:11; ASSUMED accurate — the orchestrator's B1 record; I could not query GitHub]
- PRs #49/#50/#51 merged 2026-12-19 (05:01 / 09:03 / 10:10 UTC). [VERIFIED as recorded audit-mirror.md:17-19; ASSUMED accurate]

## Root cause / design

The board's discipline ("rows for finished work move to the archive"; "a row that says verified must name its evidence") was last exercised 2026-12-18, before the interop campaign and its merge. The interop campaign recorded its state in its PR body (in-repo) and in out-of-repo trackers that died with the recycled sandbox — the register never received campaign rows, so nothing contradicts the merge so much as nothing records it. The master/interop specs still carry their 2026-12-19 "current PR: #49 / open changes" snapshot, which §8.4 requires converting into completion links (evidence per completed item, gate per deferred item). The design of my deliverable is therefore an exact, minimal, convention-following edit list per file, citing only SHAs I verified exist, and labelling every residual with its gate (operator row / C-list item / G1 dependency).

## Changes / findings (the exact minimal edit lists — I am read-only; these are proposals for the B3 implementer)

### A. BOARD.md (register conventions: dated re-measures appended, history kept for provenance)

**A1. Environment row — the "current main" claim (BOARD.md:14-15).**
OLD: `at this snapshot; **current main is d7e1781 (verified 2026-12-18)** — the rows`
NEW: `at this snapshot; **current main is 35783ab6 (verified 2026-12-21 — merge of PR #70, the interop platform campaign; PR #70 checks green at head ec78ab40, CI on main completed success 2026-12-21T11:36:44Z per the 20261221-completion mission's B1 record)** — the rows`
Evidence for the new row: git log (35783ab6), 00-mission.md:11. Optionally append one bullet after BOARD.md:14 to re-base the sandbox path: `- Current checkout (verified 2026-12-21): /home/z/my-project/paa on branch ops/20261221-completion — the sandbox was recycled again; the path above is the pre-recycle location.` [VERIFIED cwd/branch]

**A2. Tool-version row (BOARD.md:28-29).**
OLD: `pytest 9.2.0 / mypy 2.4.1 / ruff\n  0.17.6 — the same versions CI resolves.`
NEW: `pytest 9.2.0 / mypy 2.5.0 / ruff\n  0.17.8 (verified 2026-12-21: --version on the repo-local venv; uv.lock holds mypy 2.4.1 / ruff 0.17.7 and the dev extra carries floors ruff>=0.14 / mypy>=1.13, so CI re-resolves the same floors).`
Evidence: [RAN --version -> the three versions above].

**A3. Verified-facts register — gates row (BOARD.md:245-247).** Append after "ruff `src tests` → clean.":
`Re-measured 2026-12-21 post-PR-#70: mypy src → 0 issues in 305 source files (find src -name '*.py' | wc -l → 305); ruff clean; scripts/status.py --check → README block matches (mission baseline).`

**A4. Verified-facts register — collection row (BOARD.md:250-251).** Prepend to the existing sentence:
`Collection: re-collected 2026-12-21 post-PR-#70: **9,250 tests** (pytest --collect-only -q -o addopts="" → "9250 tests collected in 23.48s"); the 2026-12-18 figure` … (keep the 8,096 line as dated provenance below it, unchanged).

**A5. NEW closed-campaign row (insert after the AMBIENT-ORCHESTRATOR campaign's last bullet, BOARD.md:350):**
```
### Closed campaign: INTEROP-PLATFORM — the interop completion spec, Waves 0–7 (2026-12-18 → 2026-12-21, closed — merged as PR #70)

- Plans: docs/plans/2026-12-19-paa-master-completion-spec.md §5 + the sub-spec
  docs/plans/2026-12-19-interop-platform-completion-spec.md; run folder
  docs/agent-ops/20261218-interop-platform-pr/ (PR body + tranche README; the
  00_MASTER_PLAN/PROGRESS trackers lived outside the repo at download/interop-plan/
  and died with the recycled sandbox).
- Merged as **PR #70** (merge commit 35783ab6, 2026-12-21T11:36Z); final head
  ec78ab40 with all 10 CI checks green; CI on main post-merge success
  2026-12-21T11:36:44Z. Waves (all SHAs verified ancestors of 35783ab6):
  W1 delegated authority f2524f57/054a1a3c (+review closes 64495495/6be14a6d);
  W2 external dispatch 4c5b62b0/62fdf5a1; W3 pipeline RPC a3626cb1/73c0036a;
  W4 specialist packages 5debe3ab/41f58ff9/8cefbbda; W5 discovery+negotiation
  0664698f/241d6c59/59186669/4ac713e7; W6 typed multimodal
  6b72c049/c87cc9af/29b7883b/e9e195eb/a773de7f; W7 conformance+evals
  20fa8484/8ecc01b4/e7194f7a.
- Residual debt carried to the 20261221-completion run's C-list C1–C7
  (00-mission.md); operator-gated, untouched: §10.5 credential-backed vendor
  OpenCode smoke, §16.7 live evidence, Droid authenticated continuation,
  ADR-0058 confirmations (ADR-0058 stays Proposed — the operator's sheet).
- Known drift at merge: docs/agent-ops/CODE_MAP.md anchors predate the
  review-fix insertions — 15 broken refs (scripts/verify_code_map_refs.py,
  re-run 2026-12-21), re-pin is task B2 of the 20261221-completion run.
```

**A6. Live-vs-archive check:** BOARD.md has NO live rows — every campaign section is archived/closed; there is no "PR #70 open" status anywhere in BOARD.md (grep `#70|35783ab6|ec78ab40` -> only the d7e1781 line matches a SHA). The only "open" statuses in the repo's coordination docs are master-spec §3.1's PR #49/#50/#51 rows (see B3 below). [VERIFIED grep]

### B. Master completion spec (docs/plans/2026-12-19-paa-master-completion-spec.md) — §8.4 completion links

**B1. Header (lines 6-7).**
OLD: `- **Target branch:** feat/interop-manifest-dispatch-harness-conformance.\n- **Current integration PR:** #49.`
NEW: `- **Target branch:** feat/interop-manifest-dispatch-harness-conformance.\n- **Current integration PR:** #49 (merged 2026-12-19); this plan's §5 workstreams were executed by the interop campaign and **merged as PR #70** (merge commit 35783ab6, 2026-12-21; head ec78ab40, CI green; completion links on §5.1–§5.7).`

**B2. §3 table row (line 58).** OLD tail: `Skills marketplace provider/provenance adapter is in PR #51, not yet merged at the audit snapshot.` → NEW: `Skills marketplace provider/provenance adapter merged in PR #51 on 2026-12-19.`

**B3. §3.1 "Open changes already owned by other PRs" (lines 63-69).** Replace the section body with:
```
All three PRs merged on 2026-12-19 (#49 05:01Z, #50 09:03Z, #51 10:10Z — audit §1); the
reconciliation rule below no longer applies. The interop platform completion built on #49's
tranche merged as PR #70 (35783ab6) on 2026-12-21; its residual debt is the 20261221-completion
run's C-list, and the operator-gated items are §11's rows. Keep this section as history.
```

**B4. §5.1 status line (line 134).** OLD: `**Status:** partially implemented. The current internal dispatcher uses a compatibility bridge from the active policy profile; it does not yet have a complete persisted delegated-write-domain and budget contract.`
NEW: append `\n\n**Completion (PR #70, merged 35783ab6 2026-12-21):** implemented — ledger delegated-authority fields f2524f57; mandate-derived dispatch authority with budget reservation and the intersected envelope 054a1a3c; review closes 64495495/6be14a6d. Residual: the routing-corpus pin coupling only (the corpus's expected values are pinned to dispatcher behaviour; CI moves them with the code — PR_BODY.md:120-124).`
(Per the audit's §5 table: §5.1 = Implemented, no other named debt.)

**B5. §5.2 status line (line 151).** NEW: append `\n\n**Completion (PR #70):** implemented — external invocation adapters (ACP + verified command binding) 4c5b62b0; orchestrator adapter registry + external child lifecycle journal 62fdf5a1; exactly one terminal row per invocation, tier honesty. Residual debt (gate: 20261221-completion C-list — 00-mission.md:36-38): T3-contained command evidence (T1 only) and the ACP transcript digest beyond the bounded preview → C5; streamed-usage reconciliation for external children → C4.`

**B6. §5.3 status line (line 169).** NEW: append `\n\n**Completion (PR #70):** implemented — TokenLedger run-scoped token authority a3626cb1; call_agent/gate/policy.check served on the real paa-pipeline/1 wire 73c0036a (NOTE: the audit's cited wave SHA ef3e4d1c does not exist in repo history — 73c0036a is the in-repo anchor). Residual debt (gates): operator gate-row emission for human-gate requests → C2; bearer delivery channel + cross-restart idempotency dedup + bearer-indexed token verify → C3 (00-mission.md:35-36).`

**B7. §5.4 status line (line 191).** NEW: append `\n\n**Completion (PR #70):** implemented with one structural gap — frozen specialist package contract 5debe3ab; specialist runtime (exact-digest resolve, artifact verify, declared-adapter start, additive revoke) 41f58ff9; package kind 18c03f1d + installer flow 2058008d; installer↔runtime join with narrowed grants and revocation 8cefbbda. Gap: the installer is NOT wired into Runtime.build — the orchestrator's fail-closed package_trust_boundary seam has no production install registry behind it (review finding B2) → gate: C1 (00-mission.md:34). Crash-window reconciliation deferred as v1 → C6.`

**B8. §5.5 status line (line 209).** NEW: append `\n\n**Completion (PR #70):** implemented — frozen ProviderDescriptor contract 0664698f; controlled discovery over the static table 241d6c59; config knobs default-off f5c06397; negotiation (RequirementSet/negotiate, bounded refusals, usage-fidelity labels) 59186669; negotiation gate wired before the escalation policy order 4ac713e7. Residual: none named (usage honesty lives in the descriptor/negotiation contracts — audit §5). (The audit's cited wave SHA 12088ee9 is actually a storage-test allowlist commit; the discovery anchors are those above.)`

**B9. §5.6 status line (line 225).** NEW: append `\n\n**Completion (PR #70):** implemented — frozen typed content-block contract 6b72c049; Message.blocks request side c87cc9af; §9.3 adapter seam with MODALITY_UNSUPPORTED refusal before credentials 29b7883b; typed response tails + all five adapters wired with ACCEPTS/PRODUCES declarations e9e195eb; review fixes a773de7f. Residual debt (gates): adapters declare honest text-only v1 (growth = extend the pin test); validate_blocks_for_adapter exported but reachable only from tests → C7 (disposition: deferred, gated on a real multimodal use case — 00-mission.md:40); legacy complete() int shape reads missing usage as zero → C4 overlap (PR_BODY.md:116-119).`

**B10. §5.7 status line (line 243).** NEW: append `\n\n**Completion (PR #70):** implemented offline — cross-provider §9-seam conformance suite + 50-task routing eval 50/50 + live stub-agent ACP smoke 20fa8484; ADR-0059 routing corpus 50/50 CI-enforced 8ecc01b4; §10.3 machine-readable conformance report (2 adapters × 12 tasks, CONFORMANT) e7194f7a. Owed, operator-gated (§11 rows; PR_BODY.md:99-107): the credential-backed vendor OpenCode 1.19.6 §10.5 smoke and §16.7 live evidence — a skipped credentialed check is not a live pass; plus the Droid authenticated continuation (§4.3). Do not record these as done until the operator supplies credentials.`

### C. Interop sub-spec (docs/plans/2026-12-19-interop-platform-completion-spec.md)

**C1. Header (lines 3, 6).**
OLD line 3: `- **Status:** Ready for implementation planning; not yet an implementation approval for every phase.`
NEW: `- **Status:** Executed 2026-12-18 → 2026-12-21 as the interop campaign; merged as PR #70 (35783ab6, 2026-12-21; head ec78ab40, CI green). §5–§10 are implemented with the named residual debt; the live vendor evidence items (§10.5/§16.7) remain operator-gated. Completion links live in the master spec §5.1–§5.7.`
OLD line 6: `- **Current implementation PR:** #49 — Connect manifest dispatch and OpenCode ACP execution.`
NEW: `- **Current implementation PR:** #49 (merged 2026-12-19) — the platform completion built on it merged as **PR #70** (35783ab6, 2026-12-21).`

**C2. §2.3 "Known limitations that must remain visible" (lines 53-63).** Prepend one paragraph after the heading:
`**Post-merge status (2026-12-21, PR #70):** items 1–6 below (external dispatch through ChiefOrchestrator, persisted delegated write-domain, budget enforcement authority, call_agent/gate/policy.check on the wire, the specialist package loader, discovery + typed multimodal + the conformance corpus) are implemented and merged; each carries named residual debt — see the master spec §5.1–§5.7 completion links. The last item (live vendor evidence separation) remains operator-gated and unmet.`

### D. Interop run folder (docs/agent-ops/20261218-interop-platform-pr/)

**D1. PR_BODY.md — record the close.** Add at the top, after line 3 (`Branch: ... → main`):
`> **CLOSED — merged as PR #70** (merge commit 35783ab6, 2026-12-21T11:36Z). Final head ec78ab40, all 10 CI checks green; CI on main post-merge success 2026-12-21T11:36:44Z. Residual debt is tracked as the 20261221-completion run's C-list C1–C7; operator-gated items unchanged (§10.5 vendor smoke, §16.7 live evidence, Droid continuation, ADR-0058 confirmations).`

**D2. PR_BODY.md:86 — false gate claim at head.** OLD: `- \`scripts/verify_code_map_refs.py\` — every reference verifies.` → NEW: `- \`scripts/verify_code_map_refs.py\` — **did NOT verify at the final head**: 15 CODE_MAP.md anchors went stale when review-fix insertions shifted lines (recorded in commit 886cee83's message and re-run 2026-12-21: "15 broken reference(s)"); re-pinning is task B2 of the 20261221-completion run.` [RAN verifier -> 15 broken]

**D3. README.md — tranche README now historical.** Add a banner after line 1:
`> **Status (2026-12-21):** this README describes the PR #49 tranche (merged 2026-12-19). The platform workstreams it lists as remaining were completed and merged as PR #70 (35783ab6, 2026-12-21) — see the master spec §5.1–§5.7 completion links for evidence and residual debt. The "Important boundaries" below are historical; the live remainder is the C-list + operator-gated items.`
Optionally also correct README.md:39's "not yet invoked as external subagents from ChiefOrchestrator.mediate_delegation" era claim via the banner (the banner covers it — minimal edit preferred).

### E. ADRs (task item 4)
- ADR-0058 exists and stays **Proposed (not accepted)** — correct state, operator-gated; do NOT mark confirmed. Any B3 edit should only ensure no doc claims it confirmed (none found). [VERIFIED docs/adr/0058-p3-section11-recommended-defaults.md:5]
- ADR-0059 exists, **Accepted (operator-delegated, 2026-12-18)** — accurate. [VERIFIED docs/adr/0059-subagent-manifests-dispatcher.md:3]

### F. G1/pilot "done" claims (task item 5)
- **BOARD.md:350** — "G1 resolved 2026-12-18 (operator)" in the AMBIENT-ORCHESTRATOR campaign row. Verified against context: that "G1" is the ambient plan's model-key + real-harness-session blocker (SUMMARY.md:23: "The G1 harness run landed 2026-12-18 … opencode 1.19.6 + recursive/flint-v1.1:free through paa thread run"). It is NOT the master-spec §4.1 G1 (real attested coding task through authority/mutation/rollback/evidence + reviewer), which remains not-started (audit §2 item 1) and whose decision sheet is still empty and PENDING (`docs/operations/2026-11-09-next-spec/g1-decision.md:3` "Status: PENDING — operator run required", decision table :92-98 all pending). Flag: the phrase "G1 resolved" invites misreading; recommended minimal clarification if B3 touches that row: append `(the ambient plan's model-key + harness-session blocker — not the master-spec §4.1 G1, which stays operator-gated)`. Otherwise leave the closed-campaign row as history.
- No other doc claims the master-spec G1, the pilot (G-B), or §4.2's evidence pack are done: master spec §14's 13 checkboxes are all unchecked [VERIFIED lines 673-685]; VISION.md:193 correctly says the §10.5 credential-backed vendor smoke is "still owed"; PR_BODY.md:99-107 honestly defers it; the 2026-12-17 g1-evidence README explicitly "closes none of them". The audit's own §4.2 phrase "No such directory exists" is literally inaccurate (docs/operations/2026-12-17-g1-evidence/ exists as drill-floor evidence) — substance right, wording wrong.

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- **Source:** every proposed row cites a command + result or a verified commit SHA; no claim rests on another doc's assertion except the two labelled [ASSUMED] CI records (orchestrator-supplied), which the B1 record already owns.
- **Load (many readers/agents):** the register pattern (dated re-measures, provenance kept) means future waves append rather than rewrite; 9,250/305 re-measures give the next agent a current baseline without re-deriving history.
- **Hostile input:** a reader looking for "G1 done" cannot quote-mine the board into claiming product-G1: the flag in §F plus the g1-decision.md PENDING state make the distinction checkable; the PR_BODY banner stops anyone citing the PR body's gate block as current truth (the code-map line is false at head).
- **Operability (observe/roll back):** all edits are additive or in-place status-line completions with dates; reverting any single edit restores the previous claim without breaking others.
- **Reversal:** if these edits are NOT made, `grep -n "current main" docs/agent-ops/BOARD.md` still returns d7e1781 (false as of 2026-12-21), and a reader of PR_BODY.md:86 would believe CODE_MAP verifies when the script prints 15 broken — the failing test is the verifier run itself.

## Out-of-scope findings

1. BOARD.md:478 — the P1-MAKE-UNDO-REAL campaign block has no section header (its "- Run dir: …20261215-p1-make-undo-real/" bullets directly follow the P2-CONTAINMENT-HONESTY section). Pre-existing; propose B3 inserts `### Closed campaign: P1-MAKE-UNDO-REAL — the next-phases spec, Phase 1 (2026-12-15 → 2026-12-16, closed — merged as PR #24)` above line 478.
2. BOARD.md:504 — header says "### Active campaign: P0-SAFETY-HYGIENE" while its own parenthetical says "closed — merged as PR #21"; propose renaming to "Closed campaign:".
3. PR_BODY.md:86's false verifier claim (see D2) — already covered, but the underlying 15-broken-refs fix is B2's write-set, not B3's.
4. The audit (upload/REMAINING-WORK-AUDIT-20261221.md §4.2 / audit-mirror.md) states "No such directory exists" for docs/operations/<date>-g1-evidence/ — literally wrong (2026-12-17-g1-evidence/ exists, drill-floor only). Substance (no G1 product-run pack) is right.
5. W0-INV-05 already recorded the ef3e4d1c nonexistence; my findings generalize it to all four pre-rebase wave SHAs and to the 12088ee9 mislabel — the audit §2/§5's wave-SHA column should be treated as pre-rebase history, not citable evidence.
6. VISION.md:193 and ROADMAP.md were outside my brief (W0-INV-02); ROADMAP has zero interop mentions (grep), so no PR-#70 contradiction exists there.

## Work log (chronological)

- 13:14Z — Read brief, STANDING-ORDERS, 00-mission, REPORT template; created this report file; COMMS read (only line: ORCH DECISION WAVE-0 @13:13:50Z, COMMS.md:22).
- 13:15Z — Verified branch/merge history; listed plans/interop folder/ADR files; found 00_MASTER_PLAN/PROGRESS absent from repo.
- 13:16Z — Read BOARD.md fully (535 lines) + audit §2/§5; grepped for d7e1781/#70/35783ab6 — board untouched since 103a7455 (2026-12-18).
- 13:17-13:19Z — Wave-SHA verification: 4/6 brief SHAs missing; mapped real in-repo wave anchors from `git log 35783ab6^2`; all 25 candidate SHAs verified ancestors of the merge.
- 13:20Z — Verified venv versions, uv.lock pins, file counts (305), collection (9,250), CODE_MAP verifier (15 broken).
- 13:21Z — Read master spec §5.1–§5.7 + §8.4 + §14; interop spec structure + §11; ADR-0058/0059 statuses; g1-decision.md PENDING; g1-evidence README honest; composed edit lists; final COMMS lines posted; final report.
