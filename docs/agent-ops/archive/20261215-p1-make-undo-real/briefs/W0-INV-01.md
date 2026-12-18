# Brief — W0-INV-01 (investigator) · wave 0 · run 20261215-p1-make-undo-real

## 1. Role and mission
Read-only investigation of the coder/effects domain so Phase 1's core work (the effect producers) is built on evidence: where mutations happen, what is journaled today, how the existing-but-dead compensation machinery expects to be fed, and the exact shape of the ONE payload-schema bump that carries effects. What failure looks like: producers wired at the wrong layer (after the mutation, or outside the journal), a schema bump that breaks the hash chain or replay totality, or a design that double-captures with the pipeline door.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p1-make-undo-real/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-ledger-event/SKILL.md` (binding for any payload change: ledger-before-side-effect, `v`-field forward compat ADR-0046, goldens, replay-total Hypothesis property, recovery tests)
3. `.opencode/skills/paa-coder-agent/SKILL.md` (coder stays small; ScriptedModel test patterns; mutating-tools policy globs)
4. `docs/agent-ops/archive/20261215-p1-make-undo-real/00-mission.md` + adopted plan `docs/plans/2026-12-15-paa-next-phases.md` §3 items P1-1, P1-2, P1-3 VERBATIM + Appendix B amendments (one schema bump for P1-1/P1-2; D1 option-A cost measured; guard boundary)
5. The machinery as it exists: `src/paa/effects/spec.py` (EffectSpec kinds file_write/file_edit/irreversible, CompensationSpec, for_call), `src/paa/effects/files.py` (capture_prior, apply_compensation), `src/paa/effects/rollback.py` + `registry.py` (what rollback reads), `src/paa/coder/journal.py` (PROPOSED→execute→COMPLETED discipline, payloads), `src/paa/coder/fs_write_tools.py` (write_file/edit_file/apply_patch mutation sites), `src/paa/pipelines/journal.py:360-420` (the `call_completed(effect=..., compensates=...)` attach door), `src/paa/validation/workspace.py` (content-addressed manifest hashing — D1-A's instrument), `src/paa/coder/shell_tools.py` (the shell call path D1-A instruments)
6. Tests pinning today's behavior: `tests/ledger/` goldens for TOOL_CALL_* payloads, `tests/effects/` (conftest fixtures that already exercise capture/compensation), `tests/coder/` journal tests, the replay-total property in `tests/ledger/test_replay.py`
7. Report template: `templates/report-investigation.md`; `COMMS.md` (from the last WAVE-START)

## 3. Tasks and acceptance criteria
Full investigation blocks per the template for **P-101 (producer for coder file tools)**, **P-102 (file_delete kind + schema bump)**, **P-103 (shell classification, D1 option A)**. For each: existence verdict on the plan's premises AT CURRENT HEAD (`[VERIFIED path:line]` / `[RAN cmd → result]`), root-cause chain, blast radius (grep queries + counts: every consumer of the TOOL_CALL_* payload, every golden, every registry reader), ≥2 design options with tradeoffs + recommendation, long-run test, SURFACE/DEEP classification, WRITE-SET/CONTRACT-SET/DEPENDS-ON/ENV-SET, fail-first test plan, conflicts/ordering, measurable acceptance criteria.

Specific questions you must answer with evidence:
1. **Where exactly is the attach point?** Does the coder's file-tool path journal through `coder/journal.py` (its own PROPOSED/COMPLETED discipline) or through `pipelines/journal.py`'s `call_completed`? Trace one `write_file` call end-to-end: tool → policy → journal → execution, with file:line at each hop. The plan says "attach an EffectSpec to the journaled call so it rides the TOOL_CALL_* payload" — verify which TOOL_CALL_* events the coder path emits and where the payload dict is built.
2. **The ONE schema bump (P1-1+P1-2 together):** design the versioned payload extension that (a) attaches an optional effect to TOOL_CALL_PROPOSED (durable BEFORE mutation — the ledger-before-side-effect rule), (b) adds the `file_delete` kind with recreate-compensation (bytes AND mode), (c) keeps old events replaying identically (additive `v` field per ADR-0046; `canonical_json` hashing unchanged — field ADDITIONS only, verify). Enumerate every golden/property test that must be updated (`tests/ledger/`), and design the replay-total additions (file_delete events must fold without crashing the projection).
3. **capture_prior integration:** what does `capture_prior` need at the call site (workspace root resolution, blob-store handle availability inside the coder loop, cost) — is the blob store reachable from `fs_write_tools.py` today, and if not, what is the smallest correct plumbing? Design the ordering invariant enforcement (capture → journal PROPOSED carrying effect → mutate → COMPLETED) and the crash windows (kill between capture and mutation; between mutation and COMPLETED) against `ledger/recovery.py`'s existing sweep — does recovery already settle orphaned PROPOSED calls, and what must change?
4. **D1 option A:** where in `shell_tools.py` do pre/post shell-call manifests hash (`validation/workspace.py` — is it fast enough? measure the hash cost on a synthetic workspace now, report numbers), what the `workspace_drift` effect kind looks like (new kind in spec.py? an irreversible-with-reference? — recommend, with the replay/golden implications of each), and how `paa rollback --coarse` consumes it vs plain rollback reporting it unreversed.
5. **Conflict map:** what W0-INV-02's domain (pipelines/journal.py door, rollback CLI) needs from your contract — name the exact symbols/files so the orchestrator can partition Wave 1 cleanly.

## 4. Ownership
WRITE-SET: `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w0-investigation/W0-INV-01-coder-effects.md` (mkdir -p as needed) + COMMS one-liners.
READ-ONLY: everything else. No commits (ORCH commits reports). No push/fetch.

## 5. Parallel siblings
W0-INV-02 investigates the pipelines/rollback/UX domain (P-104..P-107). Post cross-domain FINDINGs to COMMS, not into your fix proposals.

## 6. Skip list and traps
- The plan's line anchors may have drifted post-P0 — re-verify every `path:line` you cite.
- `capture_prior` is currently referenced only by rollback.py itself and tests — that absence IS the gap; do not assume hidden producers exist.
- The Replay-total property test must include YOUR new kinds — check `tests/ledger/test_replay.py`'s strategy shape now.
- Scoped reads only; no full suite; `python` = `/home/z/my-project/venvs/paa/bin/python`.

## 7. Deliverables
Report at the path above (ORCH-DIGEST first, extensive body per the investigation template). COMMS: one START + one DONE/BLOCKED line. Final message ≤ 8 lines: `STATUS | agent | task | report path | commit SHAs (none) | blockers`.
