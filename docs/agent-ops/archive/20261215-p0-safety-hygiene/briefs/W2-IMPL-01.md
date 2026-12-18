# Brief — W2-IMPL-01 (implementer, DEEP) · wave 2 · run 20261215-p0-safety-hygiene

## 1. Role and mission
Execute T-201 (plan P-007): move the ~77.4 KB live work board out of AGENTS.md into `docs/agent-ops/BOARD.md`, shrink AGENTS.md under 40 KB with a ≤3-content-line stub that BREAKS the stale citations mechanically (fail-loud), re-anchor the four in-scope citations, and update the skill text that still says AGENTS.md carries the board. Failure looks like: the lock going green because content silently left its scope (the exact hygiene regression F-002 warns about), a mis-mapped citation, or a rotting mapping table.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p0-safety-hygiene/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-docs-and-adr/SKILL.md` (citation doctrine — binding) + `.opencode/skills/paa-agent-ops/SKILL.md` (board conventions — you will truth-update it)
3. `docs/agent-ops/archive/20261215-p0-safety-hygiene/00-mission.md` + the ORCH decision in `docs/plans/2026-12-15-paa-next-phases.md` Appendix B (F-002: option (c) deliberate de-locking, with the mitigations)
4. Investigation: `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w0-investigation/W0-INV-02-docs-board.md` — §1 (layout, mapping, stub design, breaking citations) IN FULL; this is your build spec
5. The design record requirement (DEEP task): write the D1 design-decision block (per `templates/report-deepdive-addendum.md`) into your report BEFORE editing
6. Report template: `templates/report-implementation.md` + the deep-dive addendum; `COMMS.md` (from the last WAVE-START)

## 3. Task and acceptance criteria (build order — tasks 1+2+3 are ONE commit)
1. **BOARD.md**: create `docs/agent-ops/BOARD.md` = line 1 `# PAA coordination board` / line 2 blank / line 3 the provenance note (per W0-INV-02 §1: "Moved verbatim from AGENTS.md 'Live work state' (566-918) on 2026-12-15; an old AGENTS.md:NNN board citation maps to BOARD.md:NNN−564; verify by reading, per the house rule.") / line 4 blank / then AGENTS.md lines 566-918 VERBATIM (including the Environment section and the P0-SAFETY-HYGIENE active-campaign row — update ONLY the active row's status line to reflect the branch state at move time; archived rows untouched).
2. **AGENTS.md stub**: truncate to lines 1-565 + a stub that keeps the exact H2 text `## Live work state — the coordination board` at line 566, followed by at most 2 content lines (the pointer, per W0-INV-02 §1's rendered stub example — `[…](docs/agent-ops/BOARD.md)` relative link is validated by the markdown-link lock; an anchor fragment must name a real heading). TOTAL FILE ≤570 lines so `AGENTS.md:566-571` breaks mechanically. Verify final byte size <40 KB (`wc -c AGENTS.md` — expect ≈38.7 KB).
3. **Re-anchor the four breaking citations** (mapping old−564, then VERIFY EACH BY READING — the human half of the lock): `docs/Audit/FINDINGS_REGISTER.md:311` (AGENTS.md:575 → BOARD.md:11) — and decide the F-23-18 row's disposition (likely FIXED-by-adb5e81; do not mechanically re-point a dead complaint, fix the row's truth); `docs/Audit/agent-23-docs-hygiene.md:60,294,295` (per the mapping; re-verify each range by reading). NOTE: a fifth citation was broken by the wave-1 improvement commit and repaired by W1-FIX-01 (FINDINGS_REGISTER.md:136, record.py shift) — do not double-touch it; your re-anchor pass re-runs the lock and must leave it green.
4. **Skill truth update** (separate commit): `.opencode/skills/paa-agent-ops/SKILL.md` — the "coordination board" section must say the board lives at `docs/agent-ops/BOARD.md` (run artifacts stay in `docs/agent-ops/<run-id>/`).
5. **Lock exclusion comment** (same or separate commit): `tests/conventions/test_docs_references.py` — extend the `docs/agent-ops/` exclusion comment with one line naming BOARD.md as deliberately excluded (ORCH decision F-002 option (c)); no behavior change to the lock.

Acceptance criteria (measurable):
1. Demonstrate fail-loud: BEFORE landing the re-anchor, show (scratch verification in /tmp or a pre-commit run) that the lock fails on exactly the stale citations once the board leaves AGENTS.md — record the evidence in the report. Land the ONE commit containing 1+2+3 such that the lock is GREEN at that commit's end.
2. `pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py -q` → green (all tests).
3. `/home/z/my-project/venvs/paa/bin/python -m paa.docssite --check` → exit 0 (BOARD.md must NOT be rendered; citation-links count changes only by your re-anchors).
4. `wc -c AGENTS.md` → <40960 bytes; `wc -l AGENTS.md` → ≤570.
5. Verbatim-preservation evidence: diff the moved block against the original AGENTS.md 566-918 (status-line edit excepted) — record diff-is-empty in the report.
6. `scripts/status.py --check` → green (verify nothing else drifted; ORCH owns the regeneration if the collected count changed).

## 4. Ownership
WRITE-SET: `AGENTS.md`, `docs/agent-ops/BOARD.md` (new), `docs/Audit/FINDINGS_REGISTER.md`, `docs/Audit/agent-23-docs-hygiene.md`, `.opencode/skills/paa-agent-ops/SKILL.md`, `tests/conventions/test_docs_references.py` (comment only), your report `docs/agent-ops/archive/20261215-p0-safety-hygiene/reports/w2-impl/W2-IMPL-01-T-201.md` (mkdir -p as needed), COMMS one-liners.
READ-ONLY: everything else. FORBIDDEN: `README.md`, `ci.yml`, `uv.lock`, `src/**`, any run-folder file except your report, push/fetch. ORCH owns all COMMS/ledger commits.

## 5. Parallel siblings this wave
W2-IMPL-02 owns `uv.lock` + `.github/workflows/ci.yml` + README install sentence + its own test file. Zero file overlap with you. You cannot see its uncommitted work.

## 6. Skip list and known traps
- Do NOT renumber or reflow anything in the moved board block (verbatim + the one status-line edit).
- Do NOT extend the lock's scope to BOARD.md (decision (c) — rejected option (a)).
- Do NOT touch `docs/plans/2026-11-21-next-spec-2.md` (D7) or the plan Appendix B (ORCH's).
- The mapping old−564 is arithmetic — the authority is READING each re-anchored line after the move (house rule).
- AGENTS.md setup-section line about the lockfile: NOT yours (W2-IMPL-02 owns README only; AGENTS.md setup text is a recorded follow-up — leave untouched).

## 7. Environment and tests
Scoped commands only (the two conventions test files, docssite --check, wc/diff verifications). python = `/home/z/my-project/venvs/paa/bin/python`. No full suite.

## 8. Deliverables
Report (ORCH-DIGEST first + deep-dive addendum D1-D7) at the path above; commits: ONE commit for 1+2+3 (citation remap discipline) + one for the skill truth update + one for the lock comment, trailers `Task: T-201 / Agent: W2-IMPL-01 / Wave: 2 / Report: <path>`, explicit paths only; then your report as a docs-only commit listing the code SHA(s). NEVER push.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
