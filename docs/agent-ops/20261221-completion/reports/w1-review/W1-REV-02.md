# W1-REV-02 — Independent review of Wave 1 (documentation-truth wave)

Reviewer: W1-REV-02, read-only; the only file written is this report. No commits, no edits elsewhere, no COMMS posts (brief: "You write ONLY your report file").
Lens: mechanical consistency, lock integrity, and the open NEED backlog — deliberately complementary to W1-REV-01's whole-diff claims audit; I re-derived the ground truth rather than trusting either the implementer reports or W1-REV-01.
Scope: `git diff 35783ab6..HEAD` (13 commits, 89ce8665..4236b129, branch `ops/20261221-completion`), the wave-1 COMMS NEED/FINDING backlog, and the mechanical link/citation surface of every changed file.
Reading order honored: `templates/STANDING-ORDERS.md` and `00-mission.md` read first [VERIFIED both files in full].

ORCH-DIGEST:START
status: DONE
verdict: APPROVE-WITH-CHANGES
counts: BLOCKER 0 / MAJOR 1 / MINOR 4 / NIT 3
top-3-risks:
  1. R-W1-008: the master completion spec — the live plan-of-record that this wave's own completion links, the archive README and the gap register all route readers to — still carries a dead relative link (:730) and a stale old-live-path mention (:10) to the plan doc this wave itself moved. Known in-wave (W1-IMPL-05 NEED 14:25:45Z), owned by nobody, 2-line fix.
  2. Bare-path rot has no mechanical guard: the archive move out-dated MORE citations than the movers tracked (BOARD.md:360 + 8 archive banners + register :116-117, all verified) — the docs lock only extracts `path:line`, markdown link targets are checked nowhere, and bare backticked paths are invisible; the same class will recur at the next archive move.
  3. The run's own resume source-of-truth is carrying two factual errors: work-ledger D-006 still labels 054a1a3c "W5" (it is the interop campaign's W1 commit) and lists 226963ee as an in-repo W4 anchor while it is a 2026-12-21 commit on the unmerged remote branch origin/fix/post-merge-interop-review-70, NOT an ancestor of HEAD. W1-IMPL-04 flagged it; the ORCH-owned ledger is uncorrected.
ORCH-DIGEST:END

## 1. Gate checks (brief item 1) — all green, no BLOCKER

- `[RAN .venv/bin/python -m pytest tests/conventions -q → exit 0]` — progress output 72 dots @86% + 11 dots @100% = 83 tests, 0 failures; the `-q` summary line is suppressed in this config, exit code is the verdict. (A re-invocation with `tail` pipe hit the 120 s tool ceiling once and was re-run to completion with output redirected to a file — same result, exit 0.)
- `[RAN .venv/bin/python scripts/verify_code_map_refs.py → exit 0]` — stdout: `verify_code_map_refs: every reference verifies` (baseline was 15 broken per 00-mission.md:10; B2 claimed closed — confirmed).
- `[RAN .venv/bin/python scripts/status.py --check → exit 0]` — stdout: `status: README.md block matches the generated block`.
- Nothing red → no BLOCKER findings; the expected failure references need not be captured.

## 2. Open NEED backlog (brief item 2) — enumerated, opened, verified

Wave-1 COMMS NEED/FINDING lines (W1-IMPL-01/03/04/05, W1-RECOVERY-01; W0 recon FINDINGs are out of this backlog by brief wording "wave 1 agents").

**Resolved in-wave (verified on the ground, not trusted):**
- W1-IMPL-03 NEED (13:59:00Z): ADR-0059:11 / 0060:15 / 0061:14 / 0062:12 + `docs/plans/archive/README.md:8` + `scripts/openrouter_free_probe.py:7` old-path citations → RESOLVED by W1-IMPL-05. [VERIFIED all six cite `docs/plans/archive/2026-12-18-ambient-orchestrator.md` with "(archived 2026-12-21)" markers; section anchors exist in the archived doc: §2.1 (ADR-0060) and §2.2 (ADR-0061) at the `### 2.1/2.2` headings, §1 item 6 (ADR-0062) at the numbered §1 list item 6, §0.6 (probe script) at §0 item 6.]
- W1-IMPL-04 NEED (14:22:10Z): `docs/Audit/agent-23-docs-hygiene.md:60` cites BOARD.md:97 (blank) → RESOLVED. [VERIFIED the file now cites `docs/agent-ops/BOARD.md:115 (the W7-C7.6 "ACP v1 … done" row)` and BOARD.md:115 IS that row, non-blank.]
- W1-IMPL-01 FINDING (14:01:14Z) + W1-IMPL-03 FINDING/CORRECTION (13:59/14:01Z) + W1-IMPL-04 FINDING (14:22:10Z "sibling VISION shifts break ~10 line-refs") → all RESOLVED: `git diff --numstat` shows VISION 12/12 and ROADMAP 18/18 — line-count-neutral, so no dependent re-pins were ever needed; conventions suite green at HEAD.
- W1-IMPL-03 DONE note "BOARD.md:370/:373 + PR_BODY.md:108 may need re-pin if sibling BOARD edits shift lines" → [VERIFIED BOARD.md:370/:373 non-blank holding the claimed bullets; PR_BODY.md:108 = "§10.5 credential-backed live OpenCode ACP smoke is NOT in this PR." non-blank].

**Still open (each verified real, exact fix stated):** → findings R-W1-008..013 below.

## 3. Link/citation integrity over the wave-1 changed files (brief item 3)

Method: a script (`/home/z/tmp-w1rev02/sweep.py`, repo untouched) over every `git diff --name-only 35783ab6..HEAD` file that exists at HEAD (48 files): (a) every markdown link target with a relative path resolved against the file's directory; (b) every backticked `path:line` citation checked for file existence, line-in-range, non-blank (repo-root then `src/paa/` fallback for module shorthand); (c) every backticked bare path checked for existence at the repo root. Results: 39 links / 83 citations / 492 bare paths checked; 120 raw flags, triaged by hand into:

- **Real (→ findings)**: master spec :730 link target gone; VISION_GAP_REGISTER :116-117 bare paths gone; BOARD.md:360 bare path gone (new finding, §6); W1-IMPL-05-T-105.md:38 "BOARD.md:97 line is blank" is the report *quoting* the pre-fix state it was dispatched to fix (evidence, not a defect).
- **False positives (repo conventions)**: module shorthand (`coder/loop.py`, `ledger/mandate.py`, `sandbox/watchdog.py`, `cli/main.py`, `paa/evals/routing_corpus.py`, `ledger/replay.py`, …) — all resolve under `src/paa/` [VERIFIED individually with `ls src/paa/...`]; lock rule 2 (test_docs_references.py:69-73). PR_BODY.md:59 `paa/evals/routing_corpus.py` → `src/paa/evals/routing_corpus.py` exists.
- **Run trail quoting rot as evidence** (allowed by AGENTS.md:496-504 / test scope assertion `not any(document.startswith("docs/agent-ops/"))`): W0 investigation reports and briefs citing missing files as their findings (e.g. W0-INV-09's Wave-3 deliverables, W0-INV-02's stale-citation quotes); briefs' `templates/REPORT.md` is run-folder-relative shorthand.
- **By-design mirror rot**: `spec-mirror.md` is a verbatim mirror of the master spec relocated into the run folder — its relative links (`../VISION.md`, `2026-12-18-ambient-orchestrator.md`, etc.) assume the `docs/plans/` location; W1-IMPL-05 already labelled it "run trail, allowed to rot". Observation, no action.
- **Pre-existing, wave-untouched** (agent-23-docs-hygiene.md's hunk was only @@ -57,7 +57,7 @@): its disclosed broken links (`2026-11-12-next-spec-2.md`, `plans and audits/MCP_AND_PLUGINS.md`, `(target)`) are the audit's own documented findings (agent-23:266 names the real file). Not wave defects.

The full-tree markdown-link grep for the two moved filenames across the repo returns exactly: master spec :730 (broken), spec-mirror.md:716 (mirror), and reports quoting them. No run-trail file carries a broken markdown FILE link. `CODE_MAP.md` verifier = 0 broken (§1); I additionally spot-checked 10 re-pinned anchors at HEAD — orchestrator.py:764 `async def mediate_delegation(`, :1318 `BudgetLedger(`, :1617 `_child_task_prompt`, :2142 `_exercised_child_authority`, :2292 `ADAPTER_NOT_REGISTERED`, base.py:376 context-deadline comment, harness.py:270 `class HarnessBinding:`, :542 CLAUDE_CODE row, :634 `_REGISTRY`, dispatch.py:1309 `def _assignment(` — all exact, non-blank [VERIFIED via sed].

## 4. Archive-move integrity (brief item 4)

- `[RAN git show --stat 3cc923a5 → +232 lines: register +72, two archive files +73/+87]`; `[RAN git show --stat 48e3a097 → -72/-86 live sources deleted]`. Within one commit the pair reads add+delete; across the pair rename detection kicks in: `[RAN git diff -M --stat 3cc923a5^..48e3a097 -- docs/plans/ → docs/plans/{ => archive}/2026-11-08-user-guide.md | 1 +, docs/plans/{ => archive}/2026-12-18-ambient-orchestrator.md | 1 +]` — pure R100-ish renames plus exactly ONE inserted line each (the dated banner). No content loss; the pre-move and post-move bodies are byte-identical apart from the banner [VERIFIED by reading the -M diffs; 72→73, 86→87 lines].
- Banner claims spot-verified: ambient banner cites BOARD.md:358 = "### Closed campaign: AMBIENT-ORCHESTRATOR …" ✓; user-guide banner cites BOARD.md:372 (user_guide.md written+indexed row) ✓, README.md:41 = "**New to PAA? Read the [user guide](docs/user_guide.md) first**" ✓, docs/README.md:64 = user_guide index link ✓.

## 5. Leftover sweep (brief item 5)

- TODO/TBD/XXX/FIXME/【 over all changed files: only "TODO" as *document names* ("TODO/VISION/NEW_PRODUCT_SPEC" in the specs, pre-existing) and STANDING-ORDERS.md:18's "TODO instead of a fix" rule text. No markers, no placeholders.
- Double-space artifacts: ASCII box diagrams (VISION), quoted OLD/NEW text blocks (W1-IMPL-04 report:54-55), code-cell indentation (W1-IMPL-01 report:40), file-tree ASCII (W0-INV-09) — all intentional.
- Broken tables: pipe-count sweep flagged 12 rows; all are raw `|` inside inline code spans in cells. The repo's own convention is to escape them (`paa thread new\|run\|…` BOARD.md:114) and one in-range case is unescaped (`session_id: str | None`, W0-INV-01-codemap.md:80) → NIT R-W1-015. All other flags are pre-existing out-of-hunk rows (BOARD.md:112-137/166 — untouched regions of this wave's diff).

## 6. Re-point cross-checks (brief item 6)

All verified live at HEAD: ADR-0059:11, ADR-0060:15, ADR-0061:14, ADR-0062:12 → archived ambient path with section anchors present; archive README:8-10 → links to `docs/ROADMAP.md` and `../2026-12-19-paa-master-completion-spec.md` both resolve, and the "prior holder" parenthetical is truthful; `scripts/openrouter_free_probe.py:7-8` docstring → archived path §0.6 (§0 item 6 exists); agent-23:60 → BOARD.md:115 (the W7-C7.6 row). The probe script diff is citation-only [VERIFIED full diff: path + "(archived 2026-12-21)" marker, no logic change].

## 7. Findings

IDs continue W1-REV-01's register (R-W1-001..007) so the orchestrator can de-duplicate: R-W1-001≡R-W1-008, R-W1-002≡R-W1-009, R-W1-003≡R-W1-011. New this review: R-W1-010, R-W1-012, R-W1-014, R-W1-015.

### R-W1-008 — MAJOR — master completion spec: dead intra-doc link + stale old-path mention (independently confirmed = W1-REV-01 R-W1-001)
- File:line: docs/plans/2026-12-19-paa-master-completion-spec.md:730 (link) and :10 (primary-sources line).
- Evidence: [VERIFIED :730 = `- [Ambient orchestrator execution plan](2026-12-18-ambient-orchestrator.md)` — relative target does not exist (moved to docs/plans/archive/ this wave, commits 3cc923a5+48e3a097); :10 = "Primary sources reconciled: … docs/plans/2026-12-18-ambient-orchestrator.md …"]. Lock-invisible: docs/plans excluded (test_docs_references.py:188), and no check covers markdown link targets.
- Why it matters: this wave edited this file (§5.1-5.7 completion paragraphs) and made it the designated live plan-of-record; a dead link there is the exact defect class the truth wave exists to remove.
- Exact fix: at :730 replace the target with `archive/2026-12-18-ambient-orchestrator.md`; at :10 replace `docs/plans/2026-12-18-ambient-orchestrator.md` with `docs/plans/archive/2026-12-18-ambient-orchestrator.md (archived 2026-12-21)`. Owner: orchestrator at wave close, or first W2 agent with the spec in its write-set.

### R-W1-009 — MINOR — gap-register addendum names the moved docs by their old live paths (= W1-REV-01 R-W1-002)
- File:line: docs/Audit/VISION_GAP_REGISTER.md:116-117.
- Evidence: [VERIFIED the addendum's new text cites `docs/plans/2026-12-18-ambient-orchestrator.md` and `docs/plans/2026-11-08-user-guide.md` — neither path exists — while stating they "were archived to docs/plans/archive/"]. This file IS in lock scope, but bare paths (no `:line`) are not extracted, so the lock stays green.
- Exact fix: re-point both to `docs/plans/archive/…` keeping the "were archived" framing (e.g. "docs/plans/archive/2026-12-18-ambient-orchestrator.md (moved from docs/plans/ on 2026-12-21)"). 2-line edit, same commit as R-W1-008.

### R-W1-010 — MINOR — BOARD.md cites the moved ambient plan by its dead live path (NEW — not in W1-REV-01's findings)
- File:line: docs/agent-ops/BOARD.md:360.
- Evidence: [VERIFIED line = "- Plan: `docs/plans/2026-12-18-ambient-orchestrator.md`; ADRs 0059-0062; campaign …"; `git blame` → 2ac64bf41 (2026-12-18) — pre-existing line, untouched by this wave, but its target was moved BY this wave, so the wave broke it]. BOARD.md is a live truth register (not run trail) in the lock-excluded zone; W1-IMPL-05's repo-wide sweep (`rg` src/tests/README/AGENTS) did not cover BOARD.md.
- Exact fix: re-point to `docs/plans/archive/2026-12-18-ambient-orchestrator.md` (optionally "+ archived 2026-12-21"). 1-line edit; BOARD is orchestrator-owned at wave boundaries. Do together with R-W1-008/009.

### R-W1-011 — MINOR — eight archived-plan banner lines dangle after the ambient move (= W1-REV-01 R-W1-003)
- File:line: docs/plans/archive/2026-11-08-agents-update.md:1, 2026-11-08-memory-residuals-fix.md:1, 2026-11-12-ci-python-interpreter.md:1, 2026-11-09-next-spec.md:1 **and :57**, 2026-11-09-next-spec-revised.md:1, w3-w5.md:1, w6-w7-w9.md:1, w6-w7-w9-legacy-copy.md:1.
- Evidence: [VERIFIED all nine lines — banners dated 2026-12-18 say "see the claim tables in … docs/plans/2026-12-18-ambient-orchestrator.md §0"; that path is dead; the doc now sits beside them in archive/]. Editing archived files violates the verbatim convention (archive README: "kept verbatim for provenance").
- Exact fix: one clarifying line in docs/plans/archive/README.md, e.g. "Banners dated before 2026-12-21 that reference `docs/plans/2026-12-18-ambient-orchestrator.md` mean this directory's own `2026-12-18-ambient-orchestrator.md` (archived 2026-12-21)." DO LATER — maintainer decision.

### R-W1-012 — MINOR — work-ledger D-006 still carries two factual errors (open W1-IMPL-04 FINDING; ORCH-owned file)
- File:line: docs/agent-ops/20261221-completion/01-work-ledger.md:48.
- Evidence: [VERIFIED ledger D-006: "In-repo wave anchors: W1 6308d045, W2 4c5b62b0+62fdf5a1, W3 73c0036a, W4 2058008d/bcad1a9b/8cefbbda/4b751c41/**226963ee**, W5 054a1a3c, W6 a773de7f?"]. (a) 054a1a3c = 2026-12-19 "feat(agents,ledger): mandate-derived delegated authority + budget enforcement" = the campaign's W1 class, not W5 (W1-IMPL-04 report:24/:81). (b) 226963ee = 2026-12-21 "fix(interop): close manifest, budget, and installer rollback gaps" — it RESOLVES in this clone but is NOT an ancestor of 35783ab6 or HEAD; it is the head of unmerged remote branch `origin/fix/post-merge-interop-review-70` [RAN `git merge-base --is-ancestor 226963ee HEAD` → false; `git branch -a --contains` → that branch]. So "in-repo W4 anchor" is wrong twice over. The ledger is the run's declared "source of truth for resume" — waves 2-3 inherit it.
- Exact fix (ORCH only): line 48 — relabel 054a1a3c as W1; drop 226963ee or annotate it "post-PR70 follow-up branch, not merged". While there, resolve the "W6 a773de7f? (verify at doc time)" marker: a773de7f = "fix(models): W6 review findings …" → W6 label correct [VERIFIED].

### R-W1-013 — NIT — audit snapshot inventory lists the moved user-guide at its old path
- File:line: docs/Audit/inventory.json:4421 — `"path": "docs/plans/2026-11-08-user-guide.md", "loc": 72`.
- Evidence: [VERIFIED entry present; file moved to docs/plans/archive/ this wave; no generator script references inventory.json (rg scripts/ → none) — it is a hand/one-off audit snapshot in the agent-23 audit folder, whose entries are data about a past state (total_files 1186).
- Exact fix: none needed for truth (snapshot semantics, same disposition as W1-REV-01). If the Audit folder is ever meant "current", regenerate the snapshot; otherwise leave.

### R-W1-014 — NIT — W1-IMPL-04 report's "226963ee does not resolve in-repo" is inaccurate at HEAD
- File:line: docs/agent-ops/20261221-completion/reports/w1-impl/W1-IMPL-04-T-104.md:81.
- Evidence: [RAN `git log -1 226963ee` at HEAD → resolves, "fix(interop)…"; the truthful statement is "not an ancestor of HEAD (unmerged follow-up branch)"]. A report-level wording slip only; the underlying D-006 correction demand stands (R-W1-012). No doc fix required; superseded by the ledger correction.

### R-W1-015 — NIT — unescaped pipe inside a code span in a table cell (in-range run trail)
- File:line: docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-01-codemap.md:80 — cell text `… class 2060, \`session_id: str | None\` 2082`.
- Evidence: GFM splits table cells on unescaped `|` even inside code spans; the repo's own convention escapes them (BOARD.md:114 `paa thread new\|run\|swap\|show\|list`). [VERIFIED the raw line]. Renders with one extra column in strict GFM renderers; run-trail only.
- Exact fix: escape as `str \| None` next time the file is touched. NOT WORTH IT as a dedicated commit.

### Observations (explicitly NOT findings)
- Run-trail bare paths to the moved ambient doc are now dead (SUMMARY.md:4; usa-ambient-live-tests report :31/:128; key_sweep.py:3 docstring; W0/W1 run-folder narration) — historical narration, rot allowed by design (AGENTS.md:496-504; test scope assertions). No broken markdown FILE links exist in run trail (the only broken ones are spec-mirror.md's relocation-broken mirrors and reports quoting pre-edit state).
- agent-23-docs-hygiene.md's three broken links are the audit's own documented findings (pre-existing; the wave touched only its line-57-63 hunk).
- VISION_GAP_REGISTER.md:11's `agents/agent-24-vision-roadmap.md` bare path predates the wave (append-only addendum starts after :47).
- COMMS discipline observed: W1-IMPL-04's clock slip was self-corrected via CORRECTION (14:06:06Z) per protocol.
- Wave-close artifacts: W1-REV-01.md is committed; my run leaves only this report uncommitted (per my brief: no commits).

## 8. Optimization list

| # | Proposal | Verdict |
|---|---|---|
| 1 | Master spec :10/:730 re-point (R-W1-008) | **DO NOW** (2 lines; owner = ORCH at wave close or first W2 spec-write-set agent) |
| 2 | VISION_GAP_REGISTER.md:116-117 re-point (R-W1-009) | **DO NOW** (2 lines, same commit as #1) |
| 3 | BOARD.md:360 re-point (R-W1-010) | **DO NOW** (1 line, ORCH wave-boundary edit; same commit as #1/#2 closes every dead path the wave left) |
| 4 | Ledger D-006 correction: 054a1a3c W5→W1 + drop/annotate 226963ee (R-W1-012) | **DO NOW** (ORCH-owned; the resume source-of-truth for W2/W3) |
| 5 | Archive-README clarifying line for the 8 pre-2026-12-21 banners (R-W1-011) | **DO LATER** (maintainer decision; preserves verbatim archives) |
| 6 | Extend the conventions lock (or add a check) to markdown link targets + backticked bare paths — would have caught R-W1-008/009/010 mechanically | **DO LATER** (needs design + owner; do not add mid-run) |
| 7 | Wire `scripts/verify_code_map_refs.py` into CI / wave-boundary gate (INV-01 recommendation) | **DO LATER** — operator-gated; this wave proved the failure mode (15 stale refs invisible until a human ran it); also schedule the CODE_MAP re-pin as standing W2/W3 close task (W2 C1 edits orchestrator.py inside the re-pinned region) |
| 8 | inventory.json:4421 / spec-mirror links / run-trail bare paths (R-W1-013, observations) | **NOT WORTH IT** (snapshot data + mirror/run-trail rot by design) |
| 9 | W1-IMPL-04 report:81 wording + W0-INV-01 table pipe (R-W1-014/015) | **NOT WORTH IT** (superseded by #4 / cosmetic rendering nit) |

## 9. Verification log

- `[RAN]` all three gate commands (§1) with exit codes captured.
- `[RAN]` `git log --oneline 35783ab6..HEAD` (13 commits); `git diff --name-only/--stat/--numstat/-M` over the range; `git show --stat` for 3cc923a5 and 48e3a097; `git blame -L 360,360` on BOARD.md.
- `[RAN]` mechanical sweep script over 48 changed files (39 links / 83 citations / 492 bare paths) + hand triage; repo-wide `rg` for markdown links to the two moved filenames; `sed -n` on every NEED-flagged line and ~25 citation targets (CODE_MAP anchor spot-checks listed in §3).
- `[RAN]` `git rev-parse` / `git log -1` / `git merge-base --is-ancestor` for 054a1a3c, 226963ee, 6308d045, a773de7f; `git branch -a --contains 226963ee`.
- COMMS.md tail-40 read and every wave-1 NEED/FINDING cross-checked against the files (§2).
- What I did NOT verify: GitHub-side CI facts (no `gh` CLI; mission B1 record taken as the wave's evidence, per its own sourcing); the full test suite (conventions-only, per standing orders §17); W0 investigation reports' internal claims (used only as hypotheses); whether inventory.json was generated by a one-off command whose source is gone (rg in scripts/ found no writer).
