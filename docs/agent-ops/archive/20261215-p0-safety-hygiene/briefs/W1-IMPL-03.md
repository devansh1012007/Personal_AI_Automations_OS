# Brief — W1-IMPL-03 (implementer) · wave 1 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Land the doc-truth sweep (plan item P-006): three mechanical fixes that make the repo's own documents stop lying about status. Why it matters: a dead citation, a stale plan header, and stale roadmap rows are exactly the "confident sentence nobody verified" class the repo's docs doctrine forbids. Failure looks like: shifting a cited line and rotting the lock, or "fixing" a row with a claim nobody can verify.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding; commit protocol §12/§15)
2. `.opencode/skills/paa-docs-and-adr/SKILL.md` (citation doctrine — binding: a path:line citation is a promise)
3. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md`
4. Plan item (verbatim, `docs/plans/2026-12-15-paa-next-phases.md` §2): "P0-6 Doc truth sweep. Fix the dead citation `docs/plans/2026-11-21-pipeline-platform-spec.md:7`; change the 'IN DISCUSSION' header on `2026-12-13-evidence-runtime-implementation.md`; re-mark the stale rows (H1, H3.1, H3.6) in `VISION_GAP_REGISTER.md`; owner decides the SPEC 2 APPROVED-LANDED flip."
5. Investigation: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-02-docs-board.md` — sections P-006a, P-006b, P-006c IN FULL (they contain the verified staleness evidence and the proposed replacement wording you should follow)
6. Evidence for the new claims: `docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md` (the close-out your replacements cite)
7. Report template: `templates/report-implementation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria
Three edits, one focused commit (or three tiny ones — your call, they are one logical sweep):

**(a) Dead citation** — `docs/plans/2026-11-21-pipeline-platform-spec.md:7` cites `2026-11-12-next-spec-2.md`, a file that does not exist [investigation-verified]. Fix per W0-INV-02's proposed wording: point the sentence at the actual successor (`docs/plans/2026-11-21-next-spec-2.md`) with truthful framing. If you add any `path:line` citation, it must be lock-valid (path exists, line exists, non-blank) — prefer citing the file without a line number when the claim is file-level.

**(b) Stale header** — `docs/plans/2026-12-13-evidence-runtime-implementation.md:3` says "Status: IN DISCUSSION" while all five wave gates merged (PRs #12–#17) and the close-out landed (PR #18). Replace with a truthful status line, e.g. "Status: EXECUTED — all five wave gates merged (PRs #12–#17); close-out PR #18; see docs/agent-ops/archive/20261204-evidence-runtime/SUMMARY.md" (follow W0-INV-02's proposed wording; adjust to what you verify).

**(c) Stale rows** — `docs/Audit/VISION_GAP_REGISTER.md`: the plan's "H1, H3.1, H3.6" are ROADMAP ids, not register row ids. Approved mapping (Appendix B F-003, from W0-INV-02 §2c): **line 37** "Real-model end-to-end task (Horizon 1 exit)" — note in the row that the G1 real-model run remains PENDING operator-run while the surrounding Horizon-1 substrate delivered (do NOT mark the row fully delivered — check its current text first and mark ONLY what the evidence supports); **line 30** "Attested change bundles + offline verify" and **line 31** "Agent evaluation" — delivered by the EVRT waves (PRs #12–#17; re-read each row and cite what actually landed); plus the stale doc-truth paragraph at **line 9** if the investigation's second reading applies. CONTENT-LEVEL ACCEPTANCE: each re-marked row names the delivering wave/PRs, and every claim you write is verifiable from the cited evidence. Keep each row one table line (no reflow). docs/Audit/ IS in citation-lock scope: any new `path:line` citation you add must be lock-valid, and your edits must not shift any existing in-file citations (there are none into this file — investigation-verified — but verify with the scoped tests anyway).

**HARD GUARD:** do NOT touch `docs/plans/2026-11-21-next-spec-2.md` — its approval flip is owner decision D7, deliberately not executed in this run.

Acceptance criteria (measurable):
1. `pytest tests/conventions/test_docs_references.py -q` → green (11 tests).
2. `pytest tests/conventions/test_markdown_links.py -q` → green.
3. `/home/z/my-project/venvs/paa/bin/python -m paa.docssite --check` → exit 0.
4. The three target files contain no remaining stale claims you were briefed to fix (grep evidence in the report: the dead filename absent, "IN DISCUSSION" absent from :3, the three rows carry wave/PR references).
5. Every new citation you introduced passes the lock (proven by 1).

## 4. Ownership
WRITE-SET: `docs/plans/2026-11-21-pipeline-platform-spec.md`, `docs/plans/2026-12-13-evidence-runtime-implementation.md`, `docs/Audit/VISION_GAP_REGISTER.md`, your report `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-03-T-103.md` (mkdir -p as needed), COMMS one-liners.
READ-ONLY: everything else. FORBIDDEN: `docs/plans/2026-11-21-next-spec-2.md` (D7), `AGENTS.md`, `tests/conventions/**`, `docs/roadmap.md` edits beyond none, push/fetch.

## 5. Parallel siblings this wave
W1-IMPL-01 (cli/recorder files), W1-IMPL-02 (hygiene files). No overlaps. The board move (P-007) comes later in Wave 2 — it will re-anchor four board citations; your sweep must NOT touch those.

## 6. Skip list and known traps
- Trap: `docs/plans/` is excluded from the citation lock — but `docs/Audit/` is NOT. New citations in the register must be lock-valid.
- Trap: do not "improve" prose beyond the three briefed fixes (no drive-by rewrites; row reflow forbidden).
- Trap: the register's rows describe roadmap status — mark delivered-vs-pending truthfully per evidence; when a row is partially delivered (H1's real-model run is still PENDING), say exactly that instead of flipping it to done.

## 7. Environment and tests
Scoped commands only (the two conventions test files + docssite --check). python = `/home/z/my-project/venvs/paa/bin/python`. No full suite.

## 8. Deliverables
Report: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w1-impl/W1-IMPL-03-T-103.md` (ORCH-DIGEST first; per-edit before/after quotes + evidence for every new claim).
Commits: code-less docs task — one focused commit (or three) with trailers `Task: T-103 / Agent: W1-IMPL-03 / Wave: 1 / Report: <path>`, explicit paths only; then your report as a docs-only commit listing the commit SHA(s). NEVER push.
Final message (≤ 8 lines): STATUS | agent | task | report path | commit SHAs | blockers.
