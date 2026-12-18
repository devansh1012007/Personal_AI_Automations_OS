# Brief — W0-INV-02 (investigator) · wave 0 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Read-only investigation of the docs/board/citation-lock domain (P-006 doc truth sweep, P-007 AGENTS.md shrink + board move) so the implementers can move 116 KB of AGENTS.md without breaking the citation lock. What failure looks like: the board moves, a dozen `path:line` citations rot silently, and the docs-references tests go red — or worse, stay green while pointing at the wrong line.
Your role: investigator. READ-ONLY on source. You write ONLY your own report file and COMMS one-liners.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-docs-and-adr/SKILL.md` (citation-lock doctrine — binding context)
3. `.opencode/skills/paa-agent-ops/SKILL.md` (board conventions; note it says AGENTS.md carries the board — flag what becomes stale when the board moves)
4. `AGENTS.md` — full structure map
5. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md`
6. Adopted plan: `docs/plans/2026-12-15-paa-next-phases.md` — §2 items P0-6, P0-7 (read verbatim)
7. Report template: `templates/report-investigation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Tasks and acceptance criteria
Full investigation blocks for:

- **P-007 citation-lock mechanics:** read `tests/conventions/test_docs_references.py` in full — which dirs are in scope, what `PINNED_ANCHORS` pins (list every entry), what makes the test fail. Then ENUMERATE every citation pointing INTO `AGENTS.md` from in-scope markdown (grep e.g. `AGENTS\.md:[0-9]`, `AGENTS\.md#`, and prose references without line numbers), each with file:line. This is the re-anchor blast radius of the board move.
- **P-007 docssite check:** find the `python -m paa.docssite --check` implementation (`src/paa/docssite/`), what it validates, whether it reads AGENTS.md, what breaks when the board moves. `[VERIFIED path:line]`.
- **P-007 AGENTS.md map:** section-by-section line ranges + byte sizes; identify "rules" (must stay) vs "board/archives" (move candidates). Compute the keep-set byte size if lines ~566–905 move to `docs/agent-ops/` — is it <40 KB? If not, list the next candidates with sizes. Recommend the destination path (`docs/agent-ops/BOARD.md`?) and what a pointer stub in AGENTS.md must contain.
- **P-006 targets, verified one by one:**
  (a) `docs/plans/2026-11-21-pipeline-platform-spec.md:7` — confirm the cited `2026-11-12-next-spec-2.md` does not exist; propose exact replacement wording;
  (b) `docs/plans/2026-12-13-evidence-runtime-implementation.md:3` — quote the stale "IN DISCUSSION" header; propose truthful replacement (all five wave gates merged, PRs #12–#17, close-out PR #18 — cite the EVRT SUMMARY as the evidence anchor);
  (c) `docs/Audit/VISION_GAP_REGISTER.md` rows H1, H3.1, H3.6 — verify staleness against delivered work (EVRT waves PRs #12–#17; cite commits/PRs), propose updated text; check whether `docs/Audit/` is inside the citation-lock scope and whether these edits shift any `path:line` citations INTO or OUT of the file.
- **Status-block interaction:** does `scripts/status.py` / README's generated block reference AGENTS.md lines? Does any README line cite AGENTS.md?
- **D7 guard:** quote the current status line of `docs/plans/2026-11-21-next-spec-2.md` and state explicitly that implementers must NOT touch it (owner decision).

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-02-docs-board.md` (mkdir -p as needed) + COMMS.md appends.
READ-ONLY: everything else. FORBIDDEN: any source/doc edit; any git commit; push/fetch.

## 5. Parallel siblings this wave
W0-INV-01 (P-002/3/4/5/8), W0-REV-PLAN (plan review). No overlap; `FINDING` for cross-domain observations.

## 6. Skip list and known traps
- `docs/plans/` and `docs/agent-ops/` are excluded from the citation lock — but the FILES THE BOARD MOVE RE-ANCHORS are not.
- AGENTS.md is quoted by line number elsewhere; "add at the end, never insert in the middle" applies to rules text.
- Do not propose moving the operator rules (§ before the board) — the plan says move the BOARD.

## 7. Environment
Read-only. `python` = `/home/z/my-project/venvs/paa/bin/python`. Scoped runs allowed: `pytest tests/conventions/test_docs_references.py -q` (read-only check, safe).

## 8. Deliverables
Report at the path above (ORCH-DIGEST first). COMMS `START` + `DONE`/`BLOCKED`. Final message ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs (none) | blockers`.
