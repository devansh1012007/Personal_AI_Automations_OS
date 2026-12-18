<!-- ORCH-DIGEST:START -->
agent: W0-INV-02 | domain: docs/board/citation-lock (P-006, P-007) | status: DONE
items: 5 verified (P-007 lock mechanics, P-007 docssite, P-007 AGENTS.md map, P-006 targets ×3, status-block/D7 checks) / 0 ALREADY-FIXED / 0 NOT-REPRODUCIBLE / 0 PARTIAL / 0 MISCLASSIFIED
proposed_tasks: 5 (SURFACE 4, DEEP 1) — §5 of this report
top_risks: (1) 4 lock-enforced citations into AGENTS.md ≥566 break mechanically on the board move (all in docs/Audit/) and 1 more (:566-571) can survive wrong-without-broken if the stub is ≥6 lines — keep the stub ≤3 lines; (2) .opencode/skills/paa-agent-ops instructs agents to write the board in AGENTS.md and is NOT in citation-lock scope — it rots silently unless edited in the same change; (3) the two audits' "AGENTS.md line count" claims and F-23-18's quoted anchor are already wrong-without-broken today.
cross_domain_conflicts: none observed (W0-INV-01 owns scripts/test-env.sh, eval-integration.yml, .gitignore — untouched here)
out_of_plan_discoveries: 4 (ROADMAP "Where things stand" stale; VISION.md Horizon 0 ACP wording stale; F-23-18 disposition question; register line-count rows go stale)
confidence: high (every claim carries a command + result or path:line; the only [ASSUMED] is the plan author's H1/H3.1/H3.6→register-row mapping, for which both readings are covered)
last_comms_line_read: [2026-12-15T05:36:00Z] ORCH -> ALL | DECISION | WAVE-START | FACT Wave 0 (read-only) … ev: 01-work-ledger.md#wave-0 (re-read immediately before finishing; no lines after it besides my own START)
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-02 — docs/board/citation-lock (P-006, P-007)

Investigated at HEAD `bfcd61b` (= baseline `1b534b6` + ORCH commits `7cf8bba` init, `bfcd61b` board registration), branch `ops/20261215-p0-safety-hygiene` [RAN git branch --show-current -> ops/20261215-p0-safety-hygiene]. READ-ONLY throughout: the only writes were this report and two COMMS lines.

## 0. Scope and method

**Read in full:** `tests/conventions/test_docs_references.py` (439 lines), `src/paa/docsgraph.py` (666 lines), `src/paa/docssite/__main__.py`, `src/paa/docssite/render_gate.py`, targeted reads of `src/paa/docssite/{layout,render,links}.py`, `tests/conventions/test_markdown_links.py` (scope half), the two `.opencode/skills/{paa-docs-and-adr,paa-agent-ops}/SKILL.md`, `AGENTS.md` (structure + board section + keep-set spot checks), the P-006 target files, `docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md`, `docs/ROADMAP.md` (status + Horizon rows), the adopted plan §2 and appendices.

**Commands run:** the enumeration/simulation scripts below (`paa.docsgraph` over the real tree — read-only), `git log/show` for commit attribution, one scoped test run, size computations with a heredoc python script. Full gate NOT run (out of scope).

**Commands + outcomes (evidence):**
- [RAN /home/z/my-project/venvs/paa/bin/python -m pytest tests/conventions/test_docs_references.py -> 11 passed in 3.02s] — baseline green.
- [RAN python docsgraph enumeration -> 5,073 references in scope; 87 resolve into AGENTS.md; full list captured in §1.1]
- [RAN wc -lc AGENTS.md -> 918 lines / 117,511 bytes]

**Not examined and why:** the full docssite link-checker internals beyond the citation-link path (the board move does not add markdown links except the stub's, which §1.3 covers); `tests/docssite/test_render.py` (suite-side mirror of the gates; render_gate.py documents the shared-implementation contract); `docs/plans and audits/` content beyond citation extraction (in scope for the lock but no AGENTS.md:NN citations from it — the enumeration covers all sources mechanically, which is stronger than reading every file).

## 1. Per plan item

### P-007a — Citation-lock mechanics (`tests/conventions/test_docs_references.py`)

- **Existence verdict:** EXISTS (the lock is real, runs in the suite, and is green at baseline).
- **Mechanics, verified from the file in full:**
  - **Scope:** `SCOPE_DIRECTORIES == ("docs",)`; `SCOPE_FILES == ("README.md", "AGENTS.md")`; `EXCLUDED_DIRECTORIES == {"docs/agent-ops", "docs/plans"}`, each exclusion carrying a reason string the test asserts is non-empty [VERIFIED tests/conventions/test_docs_references.py:186-190]. The scope constants live in `src/paa/docsgraph.py:66-90` and the test re-asserts them (one implementation, two consumers) [VERIFIED src/paa/docsgraph.py:66-105].
  - **Extraction:** regex `_REFERENCE` = path-with-alphabetic-extension `:(\d+)(-\d+)?` over non-fenced lines; inline code spans pair like CommonMark (a backtick may close a span opened on an earlier line; the carried span's on-line tail is scanned) [VERIFIED src/paa/docsgraph.py:147-176, 280-425]. Bare `:NNN` continuations resolve to (1) a full citation on the same line, (2) the nearest preceding heading that names a file, (3) the most recent full citation [VERIFIED src/paa/docsgraph.py:297-304, 404-424].
  - **Resolution:** slash paths are repo-relative then tried under `src/paa/`; bare names resolve root-first, else the unique file with that name in the tree (ambiguity = defect) [VERIFIED src/paa/docsgraph.py:556-582].
  - **Failure conditions (the four lock tests):** path resolves to no file / to >1 file [test:205-228]; cited line past EOF [test:231-247]; cited line blank [test:250-274]; plus non-vacuousness (>500 refs, README+AGENTS in scanned set, known refs present) [test:277-294] and the synthetic-tree negative test [test:343-376].
  - **PINNED_ANCHORS — every entry** [VERIFIED tests/conventions/test_docs_references.py:131-174], 16 tuples `(document, citation, expected line text)`:
    1. `docs/architecture/component-interactions.md` ×9: `runtime.py:334` ("async def submit("), `runtime.py:444` ("async def run("), `src/paa/agents/orchestrator.py:316` ("async def submit("), `src/paa/agents/orchestrator.py:469` ("async def run("), `ledger/store.py:145` ("async def append("), `ledger/replay.py:577` ("async def project("), `context_agents.py:424` ("class PlannerContextBuilder"), `reasoning.py:89` ("class StrategicPlanner"), `policy.py:243` ("async def handle(").
    2. `docs/modules/daemon.md`: `runtime.py:742` ("async def boot_recovery").
    3. `docs/modules/ledger.md`: `runtime.py:772` ("async def build(").
    4. `docs/operations/deployment-and-runtime.md`: `src/paa/runtime.py:772` ("async def build(").
    5. `docs/plans and audits/flexability-audit.md` ×3: `src/paa/runtime.py:334`, `src/paa/runtime.py:444`, `src/paa/marketplace/installer.py:273` ("_gate_smoke_test").
    **None of the 16 pins cites AGENTS.md, and no pinned document cites AGENTS.md by line** — the pin table is untouched by the board move. A pin fails when the citation disappears from its document, is ambiguous, or the expected text is no longer on the cited line [test:297-332]; pins ≥10 and pin documents ⊆ scope [test:335-340].
- **Re-anchor blast radius — every citation pointing INTO `AGENTS.md` from in-scope markdown** [RAN python: all_references() → 5,073 refs; filtered on resolve(path)==AGENTS.md → 87 citations from 25 documents]:

  | Source document | Count | Target lines (into keep-set ≤565 unless noted) |
  |---|---|---|
  | `docs/Audit/agent-22-ci-deps.md` | 19 | 16, 22-28, 32*, 41, 45, 92, 97, 105-108, 124, 144, 173-174, 181*, 182, 192, 268-272, 328-329, 420-444, 454-486, 465-466 |
  | `docs/Audit/agent-23-docs-hygiene.md` | 11 | 97, 323-327, 323-325, 140/144, 228, 270, 308, 488-503, 500-503, 495-498 + **3 into the board: :60→822-823, :294→575, :295→566-571** |
  | `docs/Audit/FINDINGS_REGISTER.md` | 2 | :312→32 (keep) + **:311→575 (board)** |
  | `docs/Audit/agent-01-architecture.md` | 4 | 82, 105-108, 164-165, 323-327 |
  | `docs/Audit/TEST_IMPROVEMENT_PLAN.md` | 1 | 173-174 |
  | `docs/Audit/DOCUMENTATION_DISPOSITION.md` | 1 | 323 |
  | `docs/data/persistence-and-storage.md` | 4 | 51, 54, 59, 60 |
  | `docs/data/data-lifecycle.md` | 1 | 36 |
  | `docs/development/developer-workflow.md` | 3 | 41, 108, 124 |
  | `docs/development/testing-and-quality.md` | 5 | 16, 92, 97, 123, 144, 192 (6 refs at 5 lines) |
  | `docs/interfaces/{api-reference,integrations-and-communication}.md` | 1+4 | 132; 68, 82, 160, 217 |
  | `docs/modules/{agents,coder,ledger,models,observability,storage}.md` | 1+3+2+3+1+4 | 146; 43, 120, 147, 160, 201; 16, 33, 41, 182; 7, 23, 85, 175, 191; 97; 17, 19, 51, 54, 59, 92, 102 |
  | `docs/operations/{configuration-and-environment,deployment-and-runtime}.md` | 3+3 | 8, 11, 97; 10, 22, 28, 132, 135, 192 |
  | `docs/architecture/component-interactions.md` | 1 | 88 |
  | `docs/runtime/background-jobs-and-events.md` | 2 | 33, 97 |
  | `docs/security/security-model-and-trust-boundaries.md` | 5 | 36, 97, 132, 181, 183, 190, 215 |
  | `docs/reviews/documentation-audit.md` | 2 | 84, 117 |
  | `AGENTS.md` (self) | 1 | :396→:33 (the rules section's own example) |

  **Mechanical breakage on the board move (target line ≥566, past the new EOF): exactly 4 citations, all from `docs/Audit/`:**
  1. `docs/Audit/FINDINGS_REGISTER.md:311` → `AGENTS.md:575` (board Environment "Repo:" bullet).
  2. `docs/Audit/agent-23-docs-hygiene.md:294` → `AGENTS.md:575` (same line, F-23-18 "Location:").
  3. `docs/Audit/agent-23-docs-hygiene.md:295` → `AGENTS.md:566-571` (board header framing).
  4. `docs/Audit/agent-23-docs-hygiene.md:60` → `AGENTS.md:822-823` (Known-left C7.6/ACP row; already wrong-without-broken today — 822-823 currently holds the H3.1 row, the C7.6 row now sits at AGENTS.md:658 [VERIFIED grep "C7.6" AGENTS.md → :643, :658, :659, :830, :834, :874]).

  The other 83 citations target lines ≤565 and are untouched by deleting 566-918 (the board is at EOF — nothing above it shifts). **The one silent-survival risk:** `AGENTS.md:566-571` stays "valid-but-wrong" if the pointer stub leaves ≥6 non-blank lines at 566-571 — the lock's admitted blind spot ("wrong without being broken", [VERIFIED test docstring:51-60]). A stub of ≤3 lines makes all four citations break mechanically and force the re-anchor. That is the recommended shape.

  **Source-side effect:** AGENTS.md contributes only 3 citations to the lock [RAN python: refs with document=="AGENTS.md" → 3]: the self-citation at :396→:33 (keep-set, survives) and two citations living in the board's archive rows — `AGENTS.md:679 → core/types.py:419` and `AGENTS.md:732 → migrations.py:559` — which **leave the lock's jurisdiction** when the board moves (docs/agent-ops/ is an excluded *source*, by design: "a reference in it was true when written and is allowed to have rotted"). Total refs 5,073 → ~5,071; the >500 non-vacuousness floor is safe. I read both target lines: `core/types.py:419` and the `migrations.py:559` resolution (unique under src/paa) are ordinary archival evidence lines; losing lock coverage over them is consistent with the exclusion's stated rationale, but W2 should eyeball them once when moving.
  - **Prose references into AGENTS.md (no line number — not lock-enforced, do not break):** `docs/development/testing-and-quality.md:3`, `docs/development/developer-workflow.md:125`, `docs/README.md:176`, `docs/architecture/overview.md:20`, `docs/architecture/repository-map.md:17`, `docs/MCP_AND_PLUGINS.md:256,1293,1650,1676`, `docs/adr/0020…:11,74`, `docs/adr/0022…:24`, `docs/memory-polish/plans/Plan1.md:72,81`, `docs/plans/archive/w3-w5.md:30-32`, plus the audit registers' prose. None names the board or its line numbers except `docs/Audit/agent-23-docs-hygiene.md:41` ("AGENTS.md board W7-C7.6 row + 'Known left' lines 867–868") and `:293/:323/:326` ("AGENTS.md coordination board", "the largest run closed via the board (AGENTS.md)") — prose, re-point at the implementer's discretion for reader-truth, not for the lock. No `AGENTS.md#anchor` references exist anywhere in scope [RAN grep "AGENTS.md#" docs README.md → empty], and AGENTS.md itself has no internal anchor links [RAN grep "](#" AGENTS.md → empty].
  - **docs/plans/ and docs/agent-ops/ contain 7 more `AGENTS.md:NNN` strings** [RAN grep → 7], all in the excluded run-trail/proposal corpus — no action required (that is the exclusion working as designed).
- **Root cause chain (why the blast radius is small):** the board was appended at EOF from the start ("Add to the end" discipline, [VERIFIED AGENTS.md:391-397]), so deleting it cannot shift the rules lines that 83 citations anchor to. The blast radius is the 4 board-internal citations plus the silent-survival case.
- **Fix options:** A) re-point the 4 citations to `docs/agent-ops/BOARD.md:NN` (mapping formula in §1.3) — recommended; B) reword the audit sentences to drop line numbers (they are historical findings registers; "AGENTS.md coordination board (now docs/agent-ops/BOARD.md)") — acceptable for :295/:60 whose sentences describe history, but A is mechanical and verifiable. **Recommended: A for :294/:311 (they name the Environment line's content), A-or-B for :295/:60.** In the same commit, update `.opencode/skills/paa-agent-ops/SKILL.md` ("AGENTS.md carries the live campaign table", [VERIFIED SKILL.md:21-25]) — it is outside the lock, so nothing goes red if forgotten; it just lies.
- **Long-run test:** Source — the enumeration script is the source of truth for the blast radius and is reproducible from `paa.docsgraph` alone. Load — 5,073 refs re-check in the 3-second scoped run; the board move does not change lock cost. Hostile — the carried-span/continuation cases are already test-pinned [test:379-439]. Operability — after the move, `pytest tests/conventions/test_docs_references.py -q` must stay green and the 4 re-pointed citations must be *read* (target text quoted in the commit message), not just renumbered. Reversal — reverting the board move (git) restores AGENTS.md:566+ and the re-pointed citations break again loudly; reverting only the stub length re-opens the silent-survival hole for :566-571.
- **Classification:** DEEP for the move+re-anchor pair (touches the hotspot AGENTS.md, the lock owner file's expectations, and 4 audit docs); SURFACE for each individual citation edit.
- **WRITE-SET (for implementers):** `AGENTS.md`, `docs/agent-ops/BOARD.md` (new), `docs/Audit/{FINDINGS_REGISTER.md, agent-23-docs-hygiene.md}`, `.opencode/skills/paa-agent-ops/SKILL.md`, optionally `tests/conventions/test_docs_references.py` if a pin is ever added. **CONTRACT-SET:** none (no code). **DEPENDS-ON:** ORCH's final board row commit before the move (avoid moving a board that changes underneath). **ENV-SET:** none.

### P-007b — The docssite check (`python -m paa.docssite --check`)

- **Existence verdict:** EXISTS.
- **What it validates** [VERIFIED src/paa/docssite/__main__.py:41-56 → `render_gate.run_gates()`; VERIFIED render_gate.py:1-27, 207-274]: four gates — (1) *defects* (renderer could not resolve something), (2) *determinism* (two identical in-memory renders), (3) *citation-links* (every emitted citation link holds: internal links resolve to rendered pages; external links are the exact `base/blob/ref/path#L{first}` / `#L{first}-L{last}` URL — shape-verified, not existence-verified), (4) *no-prose* (layout.py's module-level string literals are labels, not sentences). Exit 0 held / 1 refused; `--check` writes nothing [VERIFIED __main__.py:9-10, 51-56].
- **Does it read AGENTS.md?** Yes, as a rendered corpus file: `render.py:418` renders `docsgraph.scope_files(root)` — the *same* corpus as the lock (docs/ minus exclusions + README.md + AGENTS.md) [VERIFIED render.py:405-418; docsgraph.py:257-277]. `docssite/__init__.py:3` states it. layout.py contains no AGENTS-specific or board-specific labels [RAN grep AGENTS src/paa/docssite → only __init__.py docstring; layout.py read: labels are SITE_NAME/LABEL_INDEX/LABEL_MATRIX/LABEL_ADR_INDEX/LABEL_SOURCE/LABEL_ROOT_FILES].
- **What breaks when the board moves:** nothing, mechanically. The AGENTS.md page shrinks; BOARD.md is never rendered (docs/agent-ops/ excluded from `scope_files`). A post-move citation to `docs/agent-ops/BOARD.md:NN` from docs/Audit renders as an **external** GitHub blob link (`target not in self._corpus` → external href), which gate 3 verifies by exact-URL recomputation, not by page existence [VERIFIED links.py:590-599 and render_gate.py:167-204]. The stub's relative markdown link `[…](docs/agent-ops/BOARD.md)` is validated by the *markdown-link lock* (`tests/conventions/test_markdown_links.py` — same scope constants, equality-tested against the reference lock at :679-699): the target exists on disk, so it holds; an anchor fragment would have to name a real heading in BOARD.md.
- **Note:** the dead `docs/plans/2026-11-21-pipeline-platform-spec.md:7` link (P-006a) is invisible to both locks (docs/plans/ excluded from both) — that is why it rotted silently and why fixing it cannot break CI.
- **Classification:** SURFACE (acceptance criterion only: `--check` stays green; no code change).

### P-007c — AGENTS.md map, keep-set math, destination and stub

- **Existence verdict:** EXISTS (116.5 KB at baseline → 117.5 KB now; plan §2 P0-7's "116 KB" holds within rounding).
- **Structure map** [VERIFIED grep '^#' AGENTS.md + per-section byte computation [RAN python awk-equivalent over AGENTS.md → table below]; bytes include line terminators]:

  | Lines | Bytes | Section | Disposition |
  |---|---|---|---|
  | 1-5 | 215 | Title + intro pointers | KEEP (rules) |
  | 6-76 | 5,012 | Setup and verification | KEEP |
  | 77-96 | 1,338 | The one invariant: the ledger is the truth | KEEP |
  | 97-139 | 2,861 | Storage parity lock + LIKE helper | KEEP |
  | 140-166 | 2,073 | Config | KEEP |
  | 167-196 | 2,289 | Testing conventions | KEEP |
  | 197-222 | 1,474 | Model layer | KEEP |
  | 223-236 | 1,031 | Conventions that differ from defaults | KEEP |
  | 237-320 | 5,396 | Docker/server topology + image builds | KEEP |
  | 321-333 | 857 | Known-stale references | KEEP |
  | 334-390 | 3,816 | The coder agent | KEEP |
  | 391-517 | 9,047 | The rules this tree holds itself to (incl. the path:line-promise rule 488-504 and the operator-owned policy decisions 505-517) | KEEP |
  | 518-565 | 3,465 | Mandatory Engineering Workflow (5 subsections) | KEEP |
  | 566-572 | 382 | **## Live work state — the coordination board** (header + who-writes) | **MOVE** |
  | 573-612 | 2,875 | **Environment (this development sandbox)** — board's environment-of-record | **MOVE** |
  | 613-887 | 60,798 | **Archived campaigns W6-LOOPS → W9B-POLISH → T-VERIFY → Verified-facts register → Known left → Wave-7 deliverables → "Archive (finished rows)"** (8 subsections; largest single block W8-DEEPEN 23,788 B) | **MOVE** |
  | 888-905 | 1,358 | **Archived campaign: EVRT (2026-12-13, closed)** | **MOVE** |
  | 906-918 | 976 | **Active campaign: P0-SAFETY-HYGIENE** (added by ORCH commit `bfcd61b`; 976 B exactly explains the baseline delta 117,511 − 116,535) | **MOVE** |

  - Rules (keep) = lines **1-565 = 38,204 B = 37.3 KB** [RAN python sum]. Board/archives (move) = lines **566-918 = 79,308 B = 77.4 KB** [RAN python sum]. Total 117,511 B / 918 lines.
  - The brief's "lines ~566–905" assumption is stale by one commit: ORCH's `bfcd61b` appended the active-campaign section (906-918). Moving only 566-905 and keeping 906-918 would leave a 39.2 KB keep-set — under 40 KB but pointless (a board inside AGENTS.md is what P0-7 removes). **Move 566-918 in full; replace with the stub.**
  - Keep-set < 40 KB: **yes, 37.3 KB (≈2.7 KB headroom) with the recommended ≤3-line stub (≈38.7 KB final). No further candidates need moving.** Next candidates if it ever must shrink again, by size: Docker/server topology (5,396 B), Setup and verification (5,012 B), the coder agent (3,816 B) — none are board content; flagging only for completeness.
- **Recommended destination:** `docs/agent-ops/BOARD.md` — one board above the per-run folders. Reasons: (a) it lands in the directory the citation lock excludes *as a category* ("the run trail — a record of what a run found, not a description of the tree", [VERIFIED docsgraph.py:78-83]) which matches the board's semantics exactly (rows rot by design); (b) `python -m paa.docssite` will not render it (excluded corpus), so the site's rules-only AGENTS page matches the file's new role; (c) `.opencode/skills/paa-agent-ops/SKILL.md:28-35` already frames `docs/agent-ops/<run-id>/` as run artifacts — BOARD.md is the cross-run artifact beside them. Do NOT name it inside a run folder (it must survive run close-outs).
- **Pointer stub contents (exact proposal, 3 lines replacing 566-918):**

  ```markdown
  ## Live work state — the coordination board

  The board moved to [docs/agent-ops/BOARD.md](docs/agent-ops/BOARD.md) — live rows, the
  environment-of-record, archived campaigns, the verified-facts and known-left registers all
  live there now. Update rows in that file; this file is rules-only (see the line-number
  discipline under "The rules this tree holds itself to").
  ```

  (Rendered as 5 physical lines incl. blanks; ≤570 total file lines.) Keep the exact H2 text `## Live work state — the coordination board` at line 566 so heading-anchor consumers and the F-23-18 sentence's *subject* survive; the short body makes `AGENTS.md:566-571` break mechanically (571 > ~570 … see caveat: with exactly 5 stub lines the range 566-571 lands inside the file and passes non-blank — use the 3-content-line version so total ≤570 and the range breaks; verify with the scoped test before committing). All four stale citations then fail `test_every_referenced_line_is_within_the_file` and force the re-anchor.
- **BOARD.md layout + re-anchor mapping:** line 1 `# PAA coordination board`, line 2 blank, line 3 a one-line provenance note ("Moved verbatim from AGENTS.md 'Live work state' (566-918) on 2026-12-15; an old AGENTS.md:NNN board citation maps to BOARD.md:NNN−564; verify by reading, per the house rule."), line 4 blank, then 566-918 verbatim. Mapping: `AGENTS.md:575 → BOARD.md:11`; `:566-571 → :2-7`; `:822-823 → :258-259`; `:658 (C7.6 row) → :94` [ARITHMETIC, must be re-verified by reading after the move — the human half of the lock].
- **Long-run test:** Source — the section table above is reproducible from grep+awk. Load — a 37 KB AGENTS.md renders fast in docssite; the lock cost is unchanged. Hostile — n/a (markdown). Operability — the stub keeps the board discoverable from the old entry point; roll back = git revert of the move commit (verbatim content, no transformation). Reversal — reverting the move re-lengthens AGENTS.md and breaks the 4 re-pointed citations loudly.
- **Classification:** DEEP (hotspot file, single writer W2-IMPL-01 per 00-mission.md hotspots table).
- **Conflicts/ordering:** ORCH commits the campaign row to AGENTS.md *before* W2 starts (00-mission.md hotspots) — the move must be rebased on that commit; W0-INV-02 (this agent) touches nothing in the write-set.

### P-006a — Dead reference `docs/plans/2026-11-21-pipeline-platform-spec.md:7`

- **Existence verdict:** EXISTS (still broken).
- **Evidence:** line 7 ends `· Sequenced after [2026-11-12-next-spec-2.md](2026-11-12-next-spec-2.md)*` [VERIFIED read docs/plans/2026-11-21-pipeline-platform-spec.md:1-8]. `2026-11-12-next-spec-2.md` does not exist anywhere in the tree [RAN find . -name "*next-spec-2*" -not -path "./.git/*" → only ./docs/plans/2026-11-21-next-spec-2.md]. The audit already adjudicated it: F-23-16 [VERIFIED docs/Audit/FINDINGS_REGISTER.md:310] and [VERIFIED docs/Audit/agent-23-docs-hygiene.md:266 "the file is actually 2026-11-21-next-spec-2.md"]. The target file itself pre-agreed to the fix: [VERIFIED docs/plans/2026-11-21-next-spec-2.md:5 "…its header cites `2026-11-12-next-spec-2.md`, which was never written — housekeeping task **H-1** repoints that reference here" and :108 (C4.7/H-1) "repoint the pipeline spec's `2026-11-12-next-spec-2.md` reference to this file"].
- **Proposed exact replacement (line 7 tail):** `· Sequenced after [2026-11-21-next-spec-2.md](2026-11-21-next-spec-2.md)*` — no other words change; the target's own status line (PROPOSED-EXECUTED, owner flip pending) stays the authority, so no status language is added here. (D7: the target file's status line must NOT be edited — see §1 "D7 guard".)
- **Lock interaction:** none — docs/plans/ is excluded from both the path:line lock and the markdown-link lock, so this edit cannot break CI; it is pure reader truth. The relative link form `2026-11-21-next-spec-2.md` (same directory) is correct as written.
- **Classification:** SURFACE. WRITE-SET: `docs/plans/2026-11-21-pipeline-platform-spec.md` (one line).

### P-006b — Stale "IN DISCUSSION" header `docs/plans/2026-12-13-evidence-runtime-implementation.md:3`

- **Existence verdict:** EXISTS (stale).
- **Evidence:** line 3 reads exactly `- Status: IN DISCUSSION` [VERIFIED read :1-8]. The campaign it discusses is closed: **all five wave gates merged as PRs #12 (W1R), #13 (W2), #14 (W2.5), #15 (W3), #16 (W4), #17 (W5), close-out PR #18** [VERIFIED docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md:1-39 (coverage table + gate table) and git log: `f4777d7` "Merge pull request #18 … campaign close-out", `e545bed` "campaign close-out — all 5 wave gates merged (PRs #12-#17)"]. Final state main `3d74f34`, ruff 0 / mypy 0 (267 files) / full pytest exit 0 [VERIFIED SUMMARY.md:39]. The plan file is still named as the campaign's plan in the SUMMARY's closing line [VERIFIED SUMMARY.md:75], so the pointer remains true — only the status is false.
- **Proposed replacement (line 3, single line, same bullet style):**
  `- Status: CLOSED — implemented 2026-12-13..14; all five wave gates merged (PRs #12, #13, #14, #15, #16, #17; close-out PR #18); evidence anchor: docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md (coverage table, gate table, final state at 3d74f34).`
  Optional same-commit truth fix on the same file: line 5's "Repo state: branch `main`, commit `d1772bd`, date 2026-12-13" is a point-in-time statement and can stay if prefixed with "(at planning time)" — the plan's own staleness rule at :8 already covers it; recommend leaving line 5 untouched to keep the diff minimal.
- **Lock interaction:** docs/plans/ excluded; no citations into or out of this file's header region in scope [consistent with the P-006c enumeration method; the file carries no in-scope citations — RAN grep "AGENTS.md:[0-9]" docs/plans/2026-12-13-evidence-runtime-implementation.md → none].
- **Classification:** SURFACE. WRITE-SET: `docs/plans/2026-12-13-evidence-runtime-implementation.md` (one line).

### P-006c — `docs/Audit/VISION_GAP_REGISTER.md` rows H1, H3.1, H3.6

- **Existence verdict:** EXISTS (stale rows confirmed), with one **mapping caveat**: the register's condensed table carries no H-numbers; "H1/H3.1/H3.6" are `docs/ROADMAP.md` row IDs [VERIFIED ROADMAP.md:77-83 (H1.x), :117 (H3.1), :122 (H3.6)]. Mapping to register rows [ASSUMED — the only coherent reading]: **H1 → line 37** "Real-model end-to-end task (Horizon 1 exit)"; **H3.1 → line 30** "Attested change bundles + offline verify"; **H3.6 → line 31** "Agent evaluation". A second coherent reading (H1 = H1.7 doc-truth) maps to the register's *paragraph* at line 9, which is independently stale (see below) — both are proposed.
- **Citation-lock interaction:** **0 citations into `docs/Audit/VISION_GAP_REGISTER.md` and 0 out of it** [RAN python docsgraph enumeration → into:0, from:0]. docs/Audit/ IS in scope (it is under docs/ and not excluded) — so any *new* path:line citation the edit adds will be lock-validated (fine), and line-number shifts inside the register cannot break anything. The proposed edits keep each row one table line (no reflow) to be safe for any future citations.
- **Staleness verified against delivered work:**
  - **H3.6 row (line 31)** claims "deterministic scoring, 63 honest tests; **only 2 scripted fakes × 5 tasks**; live frontier run never reached MUTATION_COMMITTED F-24-05/06". Stale: the corpus is now **12 task dirs** (4 from SPEC 2 C7.4 `a230b30` + 8 adversarial from EVRT T-007 `ec04c6f`) [RAN git log --diff-filter=A per evals/tasks/*/ → attribution table], and there are **3 harnesses** incl. the first-party claude-code adapter [RAN ls evals/harnesses → claude_code.py, recorded_fake.py, scripted_direct.py; adapter delivered EVRT P0.2, PR #13]. "Never scored real models" is still true: the only real-harness path is the **opt-in** integration job, named-skipping without the binary/key [VERIFIED .github/workflows/eval-integration.yml:22-45], and no scored real-model run exists in EVRT's coverage table [VERIFIED SUMMARY.md:14-26 — P0.5 is "measured.* pinning … 7-task adversarial corpus", P1.5 metrics via W4]. PR for the eval work: **#14** (W2.5, T-007) [VERIFIED SUMMARY.md:18].
  - **H3.1 row (line 30)** claims "Mechanism excellent; **zero real subjects** | Ed25519 chain solid; observed-row trust gap F-05-07/F-26-15 | one real attested coding session end-to-end". "Zero real subjects" is still true, but the row omits EVRT's **fail-closed bundle-verify GitHub Action** (composite action `.github/actions/paa-verify/` + `pull_request` workflow, live in CI on PRs #16/#17 at 17/17; bootstrap named-skip resolved A-010/W4-FIX-02) [VERIFIED SUMMARY.md:20, 36, 50; RAN ls .github/workflows → bundle-verify.yml, ci.yml, deploy.yml, eval-integration.yml; ls .github/actions → paa-verify]. PR: **#16** (W4, T-011).
  - **H1 row (line 37)** "eval harness ready; provider layer real; G1 pending | one live frontier-model run" — still factually true (G1 unchanged), but its evidence column predates EVRT's harness/adapter/CI work; the missing piece is unchanged. PRs **#13/#14/#16** extended the evidence chain without closing G1.
  - **Line 9 paragraph** (the doc-truth reading of "H1"): cites "README's 'No ACP server or client exists' (F-23-01)" as a live defect — the README was reconciled by `adb5e81` ("docs: reconcile AGENTS.md + README.md to the closed-campaign truth", 2026-12-15, 12 files — README.md and AGENTS.md among them, VISION/ROADMAP not) [VERIFIED git show adb5e81 --stat]. The paragraph should be re-marked: README fixed, ROADMAP ("Where things stand") and VISION Horizon 0 wording still stale.
- **Proposed updated text** (keep each row a single table line; evidence column cites PRs/commits):
  - Line 30 → `| Attested change bundles + offline verify | Mechanism excellent; **zero real subjects**; CI verify path live | Ed25519 chain solid; observed-row trust gap F-05-07/F-26-15; fail-closed bundle-verify GitHub Action merged (EVRT T-011, PR #16), green on PRs #16/#17 CI incl. named-skip bootstrap (A-010) | one real attested coding session end-to-end; workflow-file tampering stays advisory on pull_request (trusted-checkout residual, EVRT SUMMARY) |`
  - Line 31 → `| Agent evaluation | Harness real, **never scored real models** (real-harness job is opt-in and unevaluated) | deterministic scoring; 12-task corpus (4 via C7.4 `a230b30` + 8 adversarial via T-007 `ec04c6f`, PR #14) with `measured.*` pinning excluded from the scoring hash; 3 harnesses incl. first-party claude-code adapter (PR #13); live frontier run never reached MUTATION_COMMITTED F-24-05/06 | G1 decision; real-subject runs |`
  - Line 37 → `| Real-model end-to-end task (Horizon 1 exit) | **The single gate blocking most of the vision** | eval harness extended by EVRT (12 tasks, claude-code adapter PRs #13/#14; CI bundle-verify PR #16); provider layer real; G1 pending | one live frontier-model run through submit → coder → attest → verify |`
  - Line 9 → append after "…(F-24-02).": `README's half was fixed 2026-12-15 (commit adb5e81); ROADMAP "Where things stand" and VISION Horizon 0 wording are still stale.` (or fold into the sentence — implementer's wording choice).
- **Classification:** SURFACE. WRITE-SET: `docs/Audit/VISION_GAP_REGISTER.md` (rows at :30, :31, :37, paragraph :9).

### Status-block interaction (`scripts/status.py` / README)

- **Verdict: no interaction.** [RAN grep -n "AGENTS" scripts/status.py README.md → zero matches] — `status.py` does not read AGENTS.md, and README.md (hand-written or generated block) never mentions AGENTS.md, so neither breaks nor needs edits on the board move. The README block's authority chain is `scripts/status.py --write` → generated block, untouched here [VERIFIED .opencode/skills/paa-docs-and-adr/SKILL.md:47].

### D7 guard — `docs/plans/2026-11-21-next-spec-2.md` status line

- **Current status line, quoted verbatim** [VERIFIED read :3]:
  > `- Status: **PROPOSED-EXECUTED (W4+W5+W6 landed; the approval flip is still the owner's to make).** W4 (chat/MCP MVP) landed in commits `7c2338e`, `d4dfda7`, `65ceaea`, `e954b65`, `fd14ad9`; W5 (SandboxSession, the sandboxed MCP client, the hygiene sweep, the observability suite) landed in its closing commits with the gate in their messages; W6 (loops everywhere: replay/divergence + chaos, slots + the tighten-only overlay loader, the registry v0 + `paa pipeline list/inspect/run/trace`, conformance v0) landed 2026-11-24 with G-LOOPS met — three pipelines on one facade, conformance + chaos + overlay green, the protocol still draft (freezing waits for P3's RPC run, per the spec's own rule). The W4 closing message claimed this line flipped to APPROVED-LANDED — it never did, and that claim is corrected here rather than repeated.`
- **Implementers must NOT touch this file or its status line.** The APPROVED-LANDED flip is explicitly reserved to the owner: adopted plan §2 P0-6 ("owner decides the SPEC 2 APPROVED-LANDED flip") and Appendix A ("P0-6's SPEC 2 flip stays with the owner (D7)"). P-006a's fix *points at* this file without editing it; any implementer tempted to "helpfully" flip the status while repointing the link must not. (The file also documents the prior flip-fraud at :3's last sentence — editing it would destroy the correction record.)

## 2. Duplicates / shared root causes across items

- P-007a's four breaking citations and P-006c's stale rows share one root cause class: **status text written against a tree that has since moved** — exactly the "stale status text, not missing engineering" defect class the register itself names at line 9. The board move is the mechanical half; the doc-truth sweep is the human half of the same lock philosophy ([VERIFIED test docstring:51-60] and [VERIFIED AGENTS.md:488-504]).
- P-006a and P-006b are the same class at proposal granularity: both are docs/plans headers lying about state; both are invisible to every lock (docs/plans excluded), which is *why* they needed a human sweep item.

## 3. Out-of-plan discoveries (not auto-added to scope; FINDING posted to COMMS)

1. **ROADMAP "Where things stand" is materially stale** [VERIFIED docs/ROADMAP.md:28-56]: measured at commit `4ac96db`, "3,145 tests collected", and "The coder loop is not ledger-integrated" / "Tasks do not record who requested them or under which policy" / "Third-party agents cannot be hosted" — three of the four "not true yet" bullets are contradicted by the tree (H1.2/H1.4 landed; external harness hosting landed via EVRT P0.2 `paa record`/`paa thread`). This is F-24-01, still open. Fixing it is a doc-truth task beyond P0-6's named targets — needs an ORCH scope decision.
2. **docs/VISION.md Horizon 0 still calls ACP "experimental"** (F-24-02) — `adb5e81` reconciled README+AGENTS but not VISION/ROADMAP [VERIFIED git show adb5e81 --stat — no VISION.md/ROADMAP.md in the 12 files].
3. **F-23-18's disposition question:** the Environment block F-23-18 complains about was rewritten by `adb5e81`, yet the register row remains OPEN and its quoted anchor content ("branch `wave-7f` @ ebbb439") no longer matches AGENTS.md:575 even before the move [VERIFIED sed 311p FINDINGS_REGISTER.md vs current AGENTS.md:575]. When W2 re-anchors :311/:294 it should also decide the row's disposition (likely FIXED-by-adb5e81) rather than mechanically re-pointing a dead complaint.
4. **Audit line-count claims go stale (harmless):** `docs/Audit/agent-22-ci-deps.md:17` records "AGENTS.md | 919" and `agent-23-docs-hygiene.md:17` "920" as audit-time facts; after the move AGENTS.md is ~570 lines. These are historical registers (in-scope, prose-only, not lock-enforced) — recommend a one-word "(at audit time)" treatment or leave as-is; they describe the audit-time tree.

## 4. Assumptions and unknowns

- [ASSUMED] The plan author's "rows H1, H3.1, H3.6" map to register lines 37/30/31 (reasoning in P-006c); the alternative doc-truth reading (line 9 paragraph) is also proposed, so both readings are covered by the same edit set.
- [ASSUMED] BOARD.md line mapping (old − 564) holds only for the exact layout proposed in P-007c; the implementer must re-derive by reading.
- [UNKNOWN] Whether ORCH wants BOARD.md to carry the active-campaign rows only, with archives moved to a second file (e.g. `docs/agent-ops/ARCHIVE.md`). The plan says "move the board"; the archive is 60+ KB of it. One file is simplest and reversible; splitting is a cheap follow-up. Decision left to ORCH/W2.
- [UNKNOWN] Whether `python -m paa.docssite --check` was ever run on this host (I did not run it: `--check` writes nothing, but render imports the whole corpus and my scoped-check budget covers the docs-references test only; the suite-side equivalent ran green in the baseline gate per 00-mission.md).
- Not verified: that no *other* tooling (evals, CI) reads AGENTS.md sections by line — [RAN grep -rn "AGENTS" scripts/ src/paa/docssite/ → only docssite __init__ docstring; no line-number consumers found].

## 5. Recommended task breakdown and ordering

| # | Task | Type | Owner suggestion | Files | Depends on |
|---|---|---|---|---|---|
| 1 | Board move: create `docs/agent-ops/BOARD.md` (verbatim 566-918 + 4-line preamble), truncate AGENTS.md to 1-565 + ≤5-line stub | DEEP | W2-IMPL-01 | `AGENTS.md`, `docs/agent-ops/BOARD.md` | ORCH's final board-row commit |
| 2 | Re-anchor the 4 board-internal citations (read, then re-point per §1c mapping; decide F-23-18 disposition) | SURFACE | W2-IMPL-01 (same commit as 1) | `docs/Audit/FINDINGS_REGISTER.md`, `docs/Audit/agent-23-docs-hygiene.md` | task 1 merged (needs final BOARD.md lines) |
| 3 | Truth update: `.opencode/skills/paa-agent-ops/SKILL.md` "coordination board" section → point at `docs/agent-ops/BOARD.md` | SURFACE | W2-IMPL-01 | `.opencode/skills/paa-agent-ops/SKILL.md` | task 1 |
| 4 | P-006a + P-006b one-line edits | SURFACE | any W2 implementer | `docs/plans/2026-11-21-pipeline-platform-spec.md`, `docs/plans/2026-12-13-evidence-runtime-implementation.md` | none |
| 5 | P-006c register rows (:30, :31, :37, :9) | SURFACE | any W2 implementer | `docs/Audit/VISION_GAP_REGISTER.md` | none |

Gate for all: `pytest tests/conventions/test_docs_references.py -q` green (11 tests), `pytest tests/conventions/test_markdown_links.py -q` green, `python -m paa.docssite --check` exit 0, `scripts/status.py --check` green. Tasks 1+2+3 must land as one commit (citation remap discipline: re-anchor against the merged tree); 4 and 5 are independent.

**Escalation note:** none of the above requires anything outside the implementers' declared write-sets; no ESCALATE from this investigator.
