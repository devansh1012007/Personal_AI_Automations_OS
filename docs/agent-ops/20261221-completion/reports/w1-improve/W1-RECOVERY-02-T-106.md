# W1-RECOVERY-02 — Wave-1 improve pass (reviewer citation findings, T-106)

Agent: W1-RECOVERY-02, task T-106, branch `ops/20261221-completion`.
Mission: recover W1-IMPR-01 (ran out of turns mid-task, left uncommitted edits, no
report, no commits). Write-set honored: the five target files + the two archived
docs' banner lines (unneeded — verified already correct) + this report. Nothing
else touched; no COMMS post (write-set says "Nothing else").

ORCH-DIGEST:START
status: DONE
verdict: CLEAN-CLOSE
counts: FIXED 5 (R-W1-001≡008, R-W1-002≡009, R-W1-003≡011, R-W1-010, R-W1-013) / REJECTED 3 (R-W1-004/005/014 — no-action per reviewers' own verdicts) / DEFERRED 5 (R-W1-006/007/012/015 + REV-01 opt #6)
top-3-risks:
  1. R-W1-012 (work-ledger D-006 factual errors) remains ORCH-owned and out of this write-set — it is the declared resume source-of-truth for Waves 2–3.
  2. The inventory.json re-point deviates from REV-02's "no action (snapshot semantics)" disposition — applied per recovery-brief directive (d) ("if static, re-point"); the loc field (72) now describes the pre-banner line count of the 73-line archived file. ORCH may revert if snapshot semantics are preferred.
  3. Wave-close trail (briefs/, 01-work-ledger.md, COMMS.md edits, both review reports, this report's sibling artifacts) still uncommitted — orchestrator wave-boundary commit owed (R-W1-007); markdown-link/bare-path citation class still has no mechanical guard (REV-01 opt #3, DO LATER).
ORCH-DIGEST:END

## 1. Audit of W1-IMPR-01's uncommitted diff (step 1)

`git diff` showed six hunks across the five files. Each audited read-before-write
(AGENTS.md:488-504); **all six kept, zero reverted, zero unverifiable**:

| # | Hunk | Targets | Audit result |
|---|---|---|---|
| 1 | VISION_GAP_REGISTER.md:116-117 old live paths → `docs/plans/archive/…` | R-W1-002≡009 | Both targets exist (LS-verified). "were archived to docs/plans/archive/" framing retained; edits confined to the 2026-12-21 addendum (not historical rows — register's append-only convention respected). No new `path:line` citations introduced (bare paths are lock-invisible by design). KEEP |
| 2 | inventory.json:4421 `"path": "docs/plans/2026-11-08-user-guide.md"` → archive path | Brief item (d) / R-W1-013 | `rg inventory.json` over the whole repo (superset of the brief's `scripts/ docs/ Makefile .github/` scope): 8 hits, all prose mentions in audit reports + run trail — **no generator exists** → static → brief directive: re-point. JSON stays valid. KEEP (see risk 2) |
| 3 | BOARD.md:360 `Plan:` row re-point + "(archived 2026-12-21)" | R-W1-010 | Read :355-379 — :360 was exactly the "- Plan: `docs/plans/2026-12-18-ambient-orchestrator.md`" line; new target file exists; line count unchanged (no sibling citation shift). KEEP |
| 4 | master spec :10 primary-sources line → archive path + "(archived 2026-12-21)" | R-W1-001≡008 (half) | Exact fix text recommended by both reviewers. Target exists. KEEP |
| 5 | master spec :730 link target `2026-12-18-ambient-orchestrator.md` → `archive/2026-12-18-ambient-orchestrator.md` | R-W1-001≡008 (half) | Relative target resolves (file exists in docs/plans/archive/). KEEP |
| 6 | archive/README.md +5 clarifying lines for pre-2026-12-21 banners | R-W1-003≡011 | `rg` over archive/*.md: 9 stale lines confirmed (8 banner line-1s + 2026-11-09-next-spec.md:57 in-body note) all citing the dead live path. §0 claim verified: archived ambient doc line 11 = "## 0. Corrections to the supplied spec (the sweep's findings)" — exact match to the README's parenthetical. KEEP |

Nothing was missing relative to brief items (a)–(e): (a)=hunks 4+5, (b)=hunk 1,
(c)=hunk 3, (d)=hunk 2, (e)=hunk 6 (the write-set-compatible fix — the 8 archived
files themselves stay verbatim). Banner verification bonus: ambient banner's
`BOARD.md:358` = "### Closed campaign: AMBIENT-ORCHESTRATOR …" (non-blank, exact);
user-guide banner's `BOARD.md:372` = "…`docs/user_guide.md` written and indexed.",
`README.md:41` + `docs/README.md:64` = user-guide links — the two archived docs'
banner lines were already truthful; the write-set allowance went unused.

## 2. Reviewer-findings disposition (step 2)

| Finding | Sev | Verdict | Evidence / reason |
|---|---|---|---|
| R-W1-001 ≡ R-W1-008 — master spec :730 dead link + :10 stale path | MAJOR | **FIXED** | Commit 0e30ebc6 (hunks 4+5); targets exist and resolve |
| R-W1-002 ≡ R-W1-009 — register :116-117 dead paths | MINOR | **FIXED** | Commit 0e30ebc6 (hunk 1) |
| R-W1-003 ≡ R-W1-011 — 8 archived banners cite dead path | MINOR | **FIXED** | Via the reviewers' own recommended mechanism: archive/README.md clarifying lines (hunk 6); archived files kept verbatim per convention |
| R-W1-010 — BOARD.md:360 dead cite | MINOR | **FIXED** | Commit 0e30ebc6 (hunk 3) |
| R-W1-013 — inventory.json:4421 old path | NIT | **FIXED** | Per brief (d): no generator found (rg, see §1 hunk 2) → static → re-pointed. NOTE: reviewers' disposition was "no action / NOT WORTH IT (snapshot data)"; brief directive overrode — flagged to ORCH (risk 2). `loc: 72` left as measured (archived file is 73 lines with banner) |
| R-W1-004 — report digest overstated VISION line shifts | NIT | **REJECTED** | Reviewer's own verdict: "no change needed in docs"; `git diff --numstat 35783ab6..4236b129 -- docs/VISION.md` = 12/12 net-zero — nothing to fix |
| R-W1-005 — ROADMAP "not yet done real work" sentence tension | NIT | **REJECTED** | Reviewer's own verdict: "defensible framing; no change recommended this wave"; qualifying bullet 12 lines above |
| R-W1-014 — W1-IMPL-04 report wording on 226963ee | NIT | **REJECTED** | Reviewer's own verdict: "no doc fix required; superseded by the ledger correction" (= R-W1-012, deferred to ORCH) |
| R-W1-006 — "§16.7" notation clarification | NIT | **DEFERRED** | Reviewer: "optional clarification next time the file is touched; not a wave defect" — no current touch in scope |
| R-W1-007 — wave-close artifacts uncommitted | NIT | **DEFERRED** | Orchestrator wave-boundary commit by design; still owed: briefs/, ledger, COMMS.md, review reports (unchanged by me — out of write-set) |
| R-W1-012 — ledger D-006: 054a1a3c W5→W1 + 226963ee not-an-ancestor | MINOR | **DEFERRED** | ORCH-owned file (01-work-ledger.md), explicitly out of this write-set; REV-02 DO-NOW #4 remains for ORCH at wave close |
| R-W1-015 — unescaped pipe in W0-INV-01-codemap.md:80 | NIT | **DEFERRED** | Reviewer verdict "NOT WORTH IT as a dedicated commit"; escape at next touch |
| REV-01 opt #6 (DO NOW) — schedule CODE_MAP re-pin in W2 briefs | — | **DEFERRED** | W2 briefs are ORCH artifacts, out of write-set; restated here as the standing ask |

## 3. Gates (step 3)

- `.venv/bin/python -m pytest tests/conventions -q` → **exit 0** (72 dots @86% + 11 @100% = 83 tests, 0 failures).
- `.venv/bin/python scripts/verify_code_map_refs.py` → **exit 0** — "verify_code_map_refs: every reference verifies" (0 broken).
- `.venv/bin/python scripts/status.py --check` → **exit 0** — "status: README.md block matches the generated block".
- Full suite intentionally not run (standing orders). All gates re-run on the
  working tree containing all six hunks, i.e. they validate the committed state 0e30ebc6.

## 4. Commits

- **0e30ebc6** `docs(ops): W1 improve — fix reviewer citation findings (REV-01/02)` — the five files, +12/−6, trailers Task: T-106 / Agent: W1-RECOVERY-02 / Wave: 1 / Report: this file's path.
- This report committed separately (see `git log -1` after this file lands).

## 5. Notes for the orchestrator

1. W1-IMPR-01 left no report and no COMMS posts; its uncommitted work was exactly
   the six audited hunks — all six survived audit and are now committed.
2. Recovery brief step 2's "DO-NOW" framing included inventory.json, which the
   reviewers had classified NOT-WORTH-IT; I followed the brief's explicit
   conditional (static → re-point). Revert candidate if snapshot purity is
   preferred (single line, `git revert`-able by hand).
3. Wave-close commit still owed: COMMS.md (modified, wave-1 posts),
   briefs/W1-IMPL-01..05 + 01-work-ledger.md, reports/w1-review/ (untracked),
   this report's directory. R-W1-012 ledger correction should ride that commit.
