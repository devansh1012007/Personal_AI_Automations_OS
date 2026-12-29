# Agent 23 — Documentation Audit & Repository Hygiene

Audit date: current checkout `/tmp/paa-full-audit/repo`, HEAD `5e28be4` ("W9B-CI closed green", 2026-11-30). READ-ONLY audit; nothing under the repo was modified. All shell/python tooling ran inline (heredoc) or against /tmp only.

## Scope assigned

- `README.md`, `AGENTS.md`, `docs/**` (all 22 docs/ subdirectories and 10 docs-root documents), evals/ and examples/ (doc-accuracy side), `.env.example`.
- Per skill: README truthfulness vs CLI registry; AGENTS.md accuracy; ADR status/sequence hygiene; docs/plans vs "docs/plans and audits" duplication; dated proposals vs current implementation; run-trail classification; broken relative links; stale commands/flags; contradiction hunt (sandbox guarantees; implementation status); .env.example vs code-read keys; glossary completeness; per-document disposition.

## Files actually reviewed (exact list, with LOC)

Read fully (content + line anchors verified):

| File | LOC |
|---|---|
| README.md | 367 |
| AGENTS.md | 920 (read in 4 passes; board rows 683–810 sampled via persisted chunk) |
| .env.example | 205 |
| docs/README.md | 193 |
| docs/adr/README.md | 107 |
| docs/ROADMAP.md | 245 |
| docs/glossary.md | 168 |
| docs/plans/archive/2026-11-09-next-spec.md | 283 |
| docs/security/security-model-and-trust-boundaries.md | 207 |
| docs/architecture/repository-map.md | 183 |
| docs/reviews/documentation-audit.md | 133 |
| src/paa/cli/acp.py (code, full) | 243 |
| tests/conventions/test_docs_references.py (code, head + exclusion contract) | 60 of 300+ |

Read structurally (heads/sections/anchors verified, targeted greps):

docs/operations/configuration-and-environment.md (311; Settings tables + Policy/Memory sections), docs/operations/deployment-and-runtime.md (203; startup + daemon + greps), docs/architecture/overview.md (258, head), docs/backend/overview.md (83, head + byte-verify), docs/interfaces/mcp-server.md (222, head), docs/development/developer-workflow.md (126, head), docs/development/testing-and-quality.md (129, head), docs/runtime/background-jobs-and-events.md (146, head + code cross-check), docs/research/2026-11-deepseek-super-agent.md (207, head), docs/reviews/2026-11-09-composability-review.md (70, head), docs/data/data-lifecycle.md (264, head), docs/flows/workflow-01-submit-and-run.md (209, head), docs/deployment/docker.md (1002, head), docs/EXTENSIBILITY_PIPELINES.md (330, head+banner), docs/coder-agent.md (223, head), docs/VISION.md (968, structure + Horizons 220–260), docs/MCP_AND_PLUGINS.md root (1785, head + diff vs plans-and-audits copy), docs/Core Architecture Specification and Production Runtime RFC.md (2750, head), docs/A Disciplined System for Computational Attention Allocation.md (1784, head), docs/adr/0024-docker-socket-and-gvisor-containment.md (head 40), docs/modules/{ledger,sandbox,cli,effects,observability,pipelines}.md (heads of 19-file dir), docs/plans/*.md (all 11 files, status heads; w3-w5 901 + w6-w7-w9 378 diffed), docs/plans and audits/*.md (all 4 files, 3522 LOC, diffed), docs/agent-ops/ (all 5 run dirs surveyed: 435 files/64,069 LOC, directory layouts + gates/reports structure), docs/memory-polish/plans/Plan1.md (274, counted/skimmed), examples/tdd-loop/README.md (100, head), deploy/docker/README.md (80, counted).

Code consulted for truth checks: src/paa/cli/main.py (registry extraction, 1395), src/paa/cli/{coder,attest,record,observe,mcp,chat,thread,eval,skills,pipeline}.py (command registration greps), src/paa/runtime.py:598-633 + anchor lines, src/paa/config.py (384/405/679/830 targeted), src/paa/core/types.py (45–47/199/273–281/466–483), src/paa/ledger/store.py (13/313–317/397), src/paa/daemon.py:294-321, src/paa/skills/secrets.py:382-402, src/paa/evals/tasks.py:50/328, src/paa/acp/*.py (1,596 LOC counted), pyproject.toml (extras/markers), .github/workflows/ci.yml (status job), scripts/ (ls).

Programmatic full-corpus passes over all **559** md files (98,113 LOC): relative-link checker (regex link extraction + fs resolution), per-directory LOC inventory, `PAA_*` env-key cross-scan (src/tests vs .env.example/compose/configuration doc), glossary-term coverage scan, ADR Status extraction (all 37 bodies).

## Execution paths traced

1. **README Quick start → CLI registry**: every command in README.md:41-73 traced to `src/paa/cli/main.py` and cli/ submodules: init (main.py:2572-2580), doctor (:936), submit (:274), ledger (:515), recover (:918), serve (:1321), chat (chat.py:354 callback), observe (src/paa/cli/observe.py:146), record run (src/paa/cli/record.py:128), record verify (:532), attest build (attest.py:124), verify (main.py:2374), mcp serve (src/paa/cli/mcp.py:162), memory facts (main.py:1715), agent (coder.py:112). Extras `vector/graph/embeddings/api/tui` verified in pyproject.toml:40-67. `paa rollback` (main.py:650) verified for README:192's effect-registry claim; `runtime.py:875-877` span/execution-run claim verified at runtime.py:856-892. [Re-anchored 2026-12-14 — the wave-3 registry shifts and the misses the mechanical-delta remap left; re-anchored 2026-12-25 at the #256 merge (main's #252/#254 shifts beside the #87 rollup), every anchor re-read against the merged tree; re-anchored again 2026-12-26 at the #385 merge (the dashboard/chat registry shifts), every anchor re-read against the merged tree.]
2. **ACP claim audit**: README.md:263/274/276 ("no ACP server or client exists", "planned W7") → src/paa/cli/acp.py (serve:83, client:132) → src/paa/acp/{server 490, client 666, protocol 275, fs 145}.py → ADR-0053 (docs/adr/0053-acp-v1-minimal.md:1-17, "Accepted", "Recorded 2026-11-25 by Wave 7 task C7.6") → tests/acp/ (7 test files, 2,174 LOC per inventory) → AGENTS.md board W7-C7.6 row + "Known left" lines 867–868.
3. **Docs path:line lock**: tests/conventions/test_docs_references.py (scope: docs/** + README + AGENTS; exclusions {"docs/agent-ops","docs/plans"} asserted at :187; admits "wrong without being broken" blind spot). Sampled cited anchors in docs/README.md §A, repository-map.md entry-points, deployment-and-runtime.md startup, glossary.md, security doc against actual files.
4. **Duplication**: byte-diff of docs/plans/archive/w3-w5.md vs "docs/plans/archive/w3-w5.md" (identical), plans/w6-w7-w9.md vs plans-and-audits copy (6 drift hunks, citation-line drift), docs/MCP_AND_PLUGINS.md root vs plans-and-audits copy (143 diff lines; root = post-C5.3 updated, plans-and-audits = pre-W5 snapshot claiming `DockerSandbox` implements `open()`).
5. **Env keys**: regex scan of all src/tests for `PAA_*` vs .env.example + compose files + docs/operations/configuration-and-environment.md; verified `require_explicit_mandate` (config.py:443-444, ledger/mandate.py:494), `PAA_SECRET_PASSPHRASE` (skills/secrets.py:426), `PAA_EVAL_TASKS_DIR` (evals/tasks.py:50,328) against code reads; classified pydantic-nested keys and deploy/fetch-images.sh host knobs to avoid false positives.
6. **Sandbox contradiction hunt**: README.md:209/268 vs docs/security doc (§5, Known limitations) vs ADR-0024 vs docs/MCP_AND_PLUGINS.md (both copies) vs modules/sandbox.md — consistent except the stale plans-and-audits copy and the security doc's stale observability claim.
7. **Daemon maintenance**: docs/runtime/background-jobs-and-events.md vs docs/operations/deployment-and-runtime.md vs daemon.py:294-321 (_run_curation_tick) and :429 (DecaySweeper fallback), reflection loop at :216+.
8. **Link checker**: inlined python over 559 files; 384 relative links resolve, 17 broken outside docs/agent-ops, 35 inside. Byte-verified the two non-ADR-index hits (real break vs example-syntax).

## Findings

### [F-23-01] README asserts "No ACP server or client exists" while ACP v1 is implemented, tested, and ADR-accepted
- Severity: High
- Confidence: confirmed
- Category: docs (truthfulness)
- Component: README.md / acp
- Location: README.md:263 ("No ACP server or client exists (an earlier "experimental ACP server" claim described code that was never built); ACP v1 is planned for W7 (SPEC 2 §6)"), README.md:274 ("the ACP server once listed here was never built and remains planned (W7, SPEC 2 §6)"), README.md:276 ("build ACP v1 (none exists today to harden; SPEC 2 §6)")
- Root cause: README's honesty campaign (deleting an earlier false claim) was not revisited after Wave 7 actually shipped ACP v1 (C7.6, closed 2026-11-25).
- Trigger: a reader (or harness) trusts the README's implementation-status section.
- Expected: status claims match the checkout (the README itself promises at :9 that status lines describe "implementation boundaries").
- Actual: ACP v1 exists: `paa acp serve`/`paa acp client` (src/paa/cli/acp.py:97,132), full implementation src/paa/acp/ (1,596 LOC), ADR-0053 Accepted ("Recorded 2026-11-25 by Wave 7 task C7.6"), tests/acp/ (7 files), docs/agent-ops/BOARD.md:115 (the W7-C7.6 "ACP v1 … done" row; the audit-time pointer quoted "C7.6 ACP v1 … done in Wave 7" but had already drifted to the H3.1 bullet — wrong-without-broken; re-anchored by reading at the 2026-12-15 board move, re-pointed again at the 2026-12-21 board edit). VISION.md Horizon 0 (~line 229) and ROADMAP.md:38 say an ACP server exists — three top-level docs, three positions, README's is the false one.
- Impact: README is the doc most readers trust first; this inverts reality for a headline feature and undermines the README's own "honest status" contract.
- Recommended fix: rewrite the three README lines to reflect ACP v1 shipped (ADR-0053), keep the honest note that gVisor duplex containment for MCP/ACP sessions remains open; align VISION/ROADMAP wording to one position.
- Missing test: a conventions test asserting that every "X does not exist / is planned" claim in README's status sections names no registered CLI group that exists (`paa acp` is registered at main.py:2392) — a semantic claim lock, which the mechanical path:line lock cannot provide.

### [F-23-02] ROADMAP "Where things stand" is three waves stale and contradicts the current tree
- Severity: Medium
- Confidence: confirmed
- Category: docs (staleness/consistency)
- Component: docs/ROADMAP.md
- Location: docs/ROADMAP.md:30-33 (measured at `4ac96db`: "about 52,000 lines of source, 3,145 tests collected"), :38–39 ("an experimental ACP server exist[s]"), :48–49 ("The coder loop is not ledger-integrated"), :50–51 ("Tasks do not record who requested them or under which policy")
- Root cause: ROADMAP last reviewed 2026-11-06; Waves 6/7/8/9 (2026-11-24→30) landed coder ledger integration (ADR-0046), mandates, pipelines, observe/attest/record/eval/thread/acp, but the roadmap was never re-baselined.
- Trigger: README.md:252 directs readers to ROADMAP for "The detailed, ordered plan and exit criteria".
- Expected: a document README calls the plan of record reflects the tree.
- Actual: all four "not true yet" bullets are now false or superseded (coder is on the facade with TOOL_CALL_* events; MANDATE_GRANTED exists; tree is 111,338 lines / 5,875 tests per README.md:315); even the intermediate SPEC-1 baseline (57,300 lines at b8570a6, docs/plans/archive/2026-11-09-next-spec.md:36) post-dates it. The operative plan actually lives in docs/plans/2026-11-21-next-spec-2.md + AGENTS.md's board — not stated anywhere in ROADMAP.
- Impact: readers plan against a fiction; the doc README endorses contradicts the README's own build-status table.
- Recommended fix: re-baseline the "Where things stand" section against `scripts/status.py` output, add a pointer that SPEC 2 + the AGENTS board are the operative sequencing, or banner it as horizon-history like EXTENSIBILITY_PIPELINES.md does.
- Missing test: extend the status `--check` job to ROADMAP's "Where things stand" numbers (H1.7 "Documentation truth" already asked for this pattern; it covers README only).

### [F-23-03] CLI inventory lines are stale and mutually inconsistent; both omit commands the README's own Quick start uses
- Severity: Medium
- Confidence: confirmed
- Category: docs (consistency)
- Component: README.md / docs/README.md
- Location: README.md:338 ("The CLI includes `paa submit/run/status/ledger/recover/gate/doctor/serve/mode/tui/agent/memory/chat/mcp`") vs docs/README.md:40 ("`paa submit/run/status/ledger/recover/doctor/serve/agent/mode/tui/memory/chat/mcp/pipeline/observe/attest/verify/rollback`") vs actual registry (src/paa/cli/main.py:244-2498)
- Root cause: hand-maintained lists; Wave 7/8/9 registrations (observe, attest, verify, record, eval, thread, acp, skills, improve, pipeline, init, rollback) never fully propagated.
- Trigger: any reader checking CLI surface; the README's Quick start itself (README.md:56-74) uses `paa observe`, `paa record`, `paa attest`, `paa verify` — none of which README.md:338 lists, and `paa acp` (a whole top-level group, main.py:2392) is absent from both lists.
- Expected: one accurate inventory, or a generated one.
- Actual: two contradictory partial lists; real surface is 18 commands/groups including init (main.py:2572-2580) and rollback (main.py:650).
- Impact: low per-instance but it is the first touchpoint for every new user/agent; also feeds F-23-01's confusion.
- Recommended fix: generate the list from the Typer app (or a test pinning the inventory to a golden set).
- Missing test: a conventions test that renders `paa --help`-equivalent command names and diffs them against the README/docs inventory strings.

### [F-23-04] ADR index hygiene: 15 broken index links (documented as "index-only"), while AGENTS.md and docs/README.md carry a stale existence list; ADR-0048/0049 numbers unexplained
- Severity: Medium
- Confidence: confirmed
- Category: docs (consistency/links)
- Component: docs/adr/README.md, AGENTS.md, docs/README.md
- Location: docs/adr/README.md:22-39 (links to 0001–0007, 0009, 0011–0014, 0016–0018 bodies that do not exist on disk), :83–95 (honest "index-only" disclosure — this line IS current, listing 0036–0047 and 0050–0055), AGENTS.md:323-327 and docs/README.md:146 ("only 0008, 0010, 0015, 0019–0026 and 0028–0035 exist on disk" — stale: docs/adr/ also holds 0036–0047 and 0050–0055, verified by ls)
- Root cause: the "known-stale references" note was written before the 0036+ ADRs landed and was never updated; the note now itself contains stale references.
- Trigger: another audit agent (W5) reported "ADR-0001/0003 missing" — the report is explained by docs/adr/README.md:83-95 (deliberate index-only rows, decisions recorded in README + source `SPEC DEVIATION` citations; ROADMAP cross-cutting Docs item tracks the debt).
- Expected: one consistent statement of which ADR bodies exist.
- Actual: adr/README current; AGENTS.md + docs/README.md stale; 15 broken relative links from the index table; ADR numbers 0048/0049 have no file, no index row, and no reservation note (unlike 0027, reserved at docs/adr/README.md:97-103).
- Impact: minor navigation breakage; audit noise; the stale lists erode trust in the "known-stale" section's purpose.
- Recommended fix: update AGENTS.md:323-325 and docs/README.md:146; render index-only rows as plain text (not links) or write the bodies; add a reservation note for 0048/0049 or reuse them.
- Missing test: none needed for the disclosed state (the link checker below covers it); a test asserting the three "existence list" statements agree with `ls docs/adr` would have caught the stale copies.

### [F-23-05] docs/plans/ vs "docs/plans and audits/": three overlapping pairs with citation drift; the index links the stale copy of MCP_AND_PLUGINS.md
- Severity: Medium
- Confidence: confirmed
- Category: docs (duplication/hygiene)
- Component: docs/plans, docs/plans and audits
- Location: docs/plans/archive/w3-w5.md == "docs/plans/archive/w3-w5.md" (901 LOC, byte-identical); docs/plans/archive/w6-w7-w9.md vs "plans/archive/w6-w7-w9-legacy-copy.md" (378 LOC, drift hunks at :71/:74/:103-104/:134/:237-238 — e.g. `src/paa/storage/coldlake/cas.py:64` vs `:65`, `api/app.py:45` vs `:47`, `src/paa/agents/orchestrator.py:349` vs `builtin.py:796`+ADR-0034); docs/MCP_AND_PLUGINS.md (root, 1785 LOC, updated post-Wave-5: "Both have since changed (C5.3, Wave 5)") vs "plans and audits/MCP_AND_PLUGINS.md" (1768 LOC, pre-W5 snapshot still claiming `SandboxSession` "implemented on `DockerSandbox` as `docker run --runtime=runsc`", which contradicts modules/sandbox.md and ADR-0006); docs/README.md:152 links `[MCP_AND_PLUGINS.md](MCP_AND_PLUGINS.md)` — post-audit, the #99 dedup retired the stale snapshot and the legacy copy (a 5-line redirect note remains at `plans-and-audits/MCP_AND_PLUGINS.md`, the folder renamed from "plans and audits/" to drop the spaces)
- Location: docs/plans/archive/w3-w5.md == "docs/plans/archive/w3-w5.md" (901 LOC, byte-identical); docs/plans/archive/w6-w7-w9.md vs "plans/archive/w6-w7-w9-legacy-copy.md" (378 LOC, drift hunks at :71/:74/:103-104/:134/:237-238 — e.g. `src/paa/storage/coldlake/cas.py:64` vs `:65`, `api/app.py:46` vs `:44`, `src/paa/agents/orchestrator.py:344` vs `builtin.py:607`+ADR-0034); docs/MCP_AND_PLUGINS.md (root, 1785 LOC, updated post-Wave-5: "Both have since changed (C5.3, Wave 5)") vs "plans and audits/MCP_AND_PLUGINS.md" (1768 LOC, pre-W5 snapshot still claiming `SandboxSession` "implemented on `DockerSandbox` as `docker run --runtime=runsc`", which contradicts modules/sandbox.md and ADR-0006); docs/README.md:148 links `[MCP_AND_PLUGINS.md](<plans and audits/MCP_AND_PLUGINS.md>)`
- Root cause: "plans and audits/" is a frozen pre-execution snapshot folder (w3-w5, w6-w7-w9, MCP_AND_PLUGINS, flexability-audit); docs/plans/ became the living plan dir; the root MCP_AND_PLUGINS.md was refreshed in place but the index still points at the snapshot.
- Trigger: a reader following the docs index gets the outdated containment claims (gVisor duplex "implemented" — false per ADR-0006/README:209).
- Expected: the index links the authoritative copy; historical snapshots are clearly dated/labelled.
- Actual: authoritative root copy is absent from docs/README.md's map (neither §C nor the pre-existing list names docs/MCP_AND_PLUGINS.md); directory name contains spaces (render/citation friction, needs `<>` quoting everywhere).
- Impact: readers inherit false containment claims from the stale copy; double-maintenance already produced citation drift between copies.
- Recommended fix: point docs/README.md:148 at the root MCP_AND_PLUGINS.md; add a "frozen snapshot of <date>" banner line to the three files in "plans and audits/"; rename the directory to `plans-and-audits/` (with a commit note, per AGENTS.md's citation discipline) or accept and document the space. Do not delete: it is deliberate history (and in-scope for the path:line lock).
- Missing test: a duplicate-content detector (same-slug file in two dirs ⇒ require a banner) would have flagged the drift.

### [F-23-06] docs/architecture/repository-map.md omits every post-Wave-5 subsystem and carries pre-rollback-insertion anchors
- Severity: Medium
- Confidence: confirmed
- Category: docs (staleness)
- Component: docs/architecture/repository-map.md
- Location: :108 (CLI row lists "version, submit, run, status, ledger, gate, recover, doctor, serve, mode, tui" only), :20–111 (src map has no rows for `pipelines/` 11.6K LOC, `mcp/`, `acp/`, `recorder/`, `thread/`, `effects/`, `evals/`, `docssite/`, `attest/`, `observe`, `improve/`, or the 14 cli/ submodules), :117–126 (entry points: serve cited `cli/main.py` line 477, now line 573; doctor line 311, now line 407; recover line 293, now line 389; gate line 266, now line 362 — line 266 is now `rollback`; tui line 540, now line 636), :161 ("`docs/ROADMAP.md` | 10-phase roadmap" — ROADMAP.md:7-8 explicitly replaced the phase-based roadmap)
- Root cause: the map predates the W6–W9 package additions; insert-shift drift moved every later anchor without re-anchoring this file.
- Trigger: docs/README.md §B sends every newcomer to this "directory-by-directory map" first.
- Expected: map covers src/paa as it exists; anchors land on the described symbols.
- Actual: ~11 subsystems absent; four entry-point anchors wrong-but-not-broken; ROADMAP description contradicts its target.
- Impact: the single most load-bearing orientation doc understates the product surface by roughly a third of its source LOC.
- Recommended fix: regenerate the src table from the tree (or add rows for the 11 packages), re-anchor entry points, fix the ROADMAP row.
- Missing test: the path:line lock only proves lines exist/non-blank; a test asserting every `src/paa/*` package appears in repository-map.md would have caught the omissions.

### [F-23-07] Security model doc says "Observability is untested" — contradicting README, deployment doc, and the test suite
- Severity: Medium
- Confidence: confirmed
- Category: docs (contradiction)
- Component: docs/security/security-model-and-trust-boundaries.md
- Location: :182–184 ("**Observability is untested.** Metrics/tracing code exists but is never validated (`AGENTS.md:97`)") vs README.md:312 ("Observability … Tested — … the wire proof", "190"), docs/operations/deployment-and-runtime.md:147-155 ("wired into … 190 tests in `tests/observability/`"), tests/observability/ (4,444 LOC per inventory)
- Root cause: the security doc and the reviews audit predate W9B-2 (2026-11-30), which wired observability into Runtime.run and added the 190-test suite plus the OTLP wire proof; docs/README.md:181 now reflects the corrected state.
- Trigger: a security reviewer reading the trust-boundaries doc will under-credit the system's audited behaviour.
- Expected: security claims track reality (this doc's whole premise is "confirmed controls (verified in source)").
- Actual: stale claim; also its `AGENTS.md:97` anchor now lands on the "Storage is a polyglot" header, not any observability statement. The audit's former README pointer was itself stale: docs/README.md:181 now states the corrected observability coverage and telemetry projection.
- Impact: material mis-statement in the security narrative; cross-doc contradiction on a gate-relevant claim.
- Recommended fix: replace :182–184 with the wired/190-test statement (keeping the honest note that AST/policy coverage of security-relevant log emission is partial); keep the corrected §E coverage statement at docs/README.md:181; update the security page and this audit record.
- Missing test: none — this is the "wrong without being broken" class; needs a human truth pass or a claims checklist test for the security doc.

### [F-23-08] Two operations docs disagree on what the daemon's 6-hour maintenance loop runs
- Severity: Medium
- Confidence: confirmed
- Category: docs (contradiction)
- Component: docs/runtime/background-jobs-and-events.md
- Location: docs/runtime/background-jobs-and-events.md:20 (table row: "Maintenance | 6h | `DecaySweeper(db).sweep()` — evicts stale facts per domain decay policy (`daemon.py:294`)") vs docs/operations/deployment-and-runtime.md:58-63, 67–80 ("runs the full curator … first tick is a dry-run preview; the second deletes") vs src/paa/daemon.py:294-321 (`_maintenance_loop` → `_run_curation_tick` under `_curation_lock`), :429 (bare `DecaySweeper.sweep()` is only the documented fallback), :216+ (`_reflection_loop`, weekly, missing from the background doc entirely)
- Root cause: background-jobs-and-events.md was written before the 20261107-integration-fix/memory-polish runs made the curator the maintenance path; docs/README.md:131 names deployment-and-runtime.md the "authoritative" runbook, but the stale doc was never demoted or updated.
- Trigger: an operator reading the shorter doc deletes nothing but also never learns the first-tick dry-run/delete safety rule.
- Expected: one description of a destructive-adjacent loop.
- Actual: the non-authoritative doc describes the fallback as the behaviour and omits the reflection loop and the curation lock.
- Impact: operator surprise around a loop that deletes facts on its second tick.
- Recommended fix: update background-jobs-and-events.md to the curator + dry-run-first + reflection-loop model, or replace its maintenance row with a pointer to the authoritative runbook.
- Missing test: none (prose contradiction); a doc-side rule "the maintenance loop is described in exactly one place" would need human enforcement.

### [F-23-09] VISION.md keeps a third ACP position and pre-narrowing mandate vocabulary
- Severity: Low
- Confidence: confirmed
- Category: docs (consistency)
- Component: docs/VISION.md
- Location: Horizon 0 (~line 229): "an experimental ACP server" (contradicts README.md:263 "no ACP server" and understates the shipped v1); Horizon 1 (~lines 240–243): mandates include "`TRIGGER_RECEIVED`, `ELIGIBILITY_DECIDED` … `MANDATE_GRANTED`" — SPEC 1 D-1 (docs/plans/archive/2026-11-09-next-spec.md:113) deliberately narrowed v0 to `MANDATE_GRANTED`/`MANDATE_REFUSED`, and N2.1 landed only those.
- Root cause: vision doc last reviewed 2026-11-06; the wave specs that amended the plan never wrote back.
- Trigger: reader cross-checking VISION (which README.md:252 also endorses) against the ledger's `EventType` set.
- Expected: vision vocabulary marked as amended where specs overrode it.
- Actual: reads as if TRIGGER_RECEIVED/ELIGIBILITY_DECIDED are the committed design.
- Impact: low (vision doc, labelled working draft), but it is part of the three-way ACP contradiction (F-23-01).
- Recommended fix: one-line status notes on the Horizon 0/1 bullets ("narrowed per SPEC 1 D-1", "ACP v1 shipped, see ADR-0053").
- Missing test: n/a (prose).

### [F-23-10] Dated proposal states "DESIGN. No production code" for work that has since shipped
- Severity: Medium
- Confidence: confirmed
- Category: docs (dated-proposal reads as current)
- Component: docs/plans/2026-11-27-polish-roadmap.md
- Location: docs/plans/2026-11-27-polish-roadmap.md:3 ("Status: DESIGN. No production code.") vs shipped reality: `paa init` (src/paa/cli/main.py:196; AGENTS.md W9B-1 row), themes (`paa chat --theme`/`paa tui --theme`; W9B-4), docs site (`python -m paa.docssite --check`; W9B-5), observability wiring (W9B-2)
- Root cause: the W9B campaign executed the polish roadmap's rows but the roadmap's own status line was never flipped (unlike plans/2026-11-21-next-spec-2.md, which honestly reads "PROPOSED-EXECUTED (W4+W5+W6 landed…)").
- Trigger: a reader triaging docs/plans/ by status lines concludes the roadmap rows are unbuilt.
- Expected: plan status matches its execution state (the tree's own convention).
- Actual: stale status on a plan whose four rows all landed within 3 days.
- Impact: wasted triage; risk of re-implementing shipped work.
- Recommended fix: flip the status line to "EXECUTED (W9B: init, observability, live-server harness, themes, docs site)" — multi-user-design.md's "DESIGN" status is correct and stays.
- Missing test: n/a (dated plans are excluded from the docs lock by design; this is a human truth pass).

### [F-23-11] Undocumented configuration surface: `require_explicit_mandate`, `PAA_SECRET_PASSPHRASE`, `PAA_EVAL_TASKS_DIR`
- Severity: Medium
- Confidence: confirmed
- Category: docs (config completeness)
- Component: docs/operations/configuration-and-environment.md, .env.example
- Location: src/paa/config.py:443-444 (`require_explicit_mandate: bool = False`, comment naming `PAA_POLICY__REQUIRE_EXPLICIT_MANDATE`) + src/paa/ledger/mandate.py:494 — absent from the doc's PolicySettings table (docs/operations/configuration-and-environment.md:141-146, which lists only mode/anti_goal_threshold/auto_confidence_floor/always_gate_risk_profile/latency_budget_ms); src/paa/skills/secrets.py:426 (`os.environ.get("PAA_SECRET_PASSPHRASE")` — the secrets-store passphrase; when unset "a random key was written next…" at :402) — absent from both the configuration doc and .env.example; src/paa/evals/tasks.py:50,328 (`PAA_EVAL_TASKS_DIR`) — absent from both.
- Root cause: the configuration doc is otherwise impressively complete (verified: `container_runtime` :149, `otlp_endpoint` :197, `cross_session_episodic` :221 all present), but Wave-7/9 fields post-date it.
- Trigger: an operator relying on the doc's promise ("every `PAA_*` setting", docs/README.md:67) — in particular the mandate strict mode (a policy behaviour) and the secret-store passphrase (a security-adjacent knob whose default behaviour is non-obvious).
- Expected: claimed-complete config doc covers all Settings fields and named env reads.
- Actual: three gaps, one of them security-adjacent.
- Impact: misconfigured mandate enforcement or an unknowingly ephemeral secrets passphrase.
- Recommended fix: add the PolicySettings row, a Secrets-store paragraph, and an evals note; decide whether `PAA_SECRET_PASSPHRASE` belongs in .env.example's Docker section (it is laptop-relevant too).
- Missing test: a conventions test diffing `Settings` model fields (and literal `os.environ.get("PAA_…")` reads) against the configuration doc's table rows.

### [F-23-12] Glossary: two wrong line anchors and no entries for the Wave-6–9 vocabulary
- Severity: Low
- Confidence: confirmed
- Category: docs (accuracy/completeness)
- Component: docs/glossary.md
- Location: :48 cites `src/paa/core/types.py:273` for TERMINAL_EVENTS — actual definition at types.py:495 (273 is a chat-session comment); :34 cites `src/paa/ledger/store.py:315` for verify_chain — actual :397; term coverage scan: 0 hits for mandate, fence, overlay, slot, pipeline, effect, vault, SandboxSession, duplex, thread, eval — against code usage MANDATE_GRANTED (10 src files), SandboxSession (17 files), EffectSpec (5), Overlay (4), SlotDeclaration (2), CapabilityToken (2)
- Root cause: glossary written at the doc-generation run (pre-W6); insert-shift moved the anchors; new subsystem vocabulary never added.
- Trigger: reader looks up any Wave-6+ term (fence, overlay, facade, capability token, effect registry — the vocabulary three ADRs and two docs speak).
- Expected: glossary covers "terms used in code" per its own header.
- Actual: pre-W6 vocabulary only; anchors rotted.
- Impact: low but it is the designated terminology map; docs/README.md:132 lists it as the glossary.
- Recommended fix: add entries (mandate, tier layer, fence, overlay, slot, pipeline facade, capability token, effect registry, SandboxSession/duplex, thread, eval, observe/record/attest bundles) and re-anchor the two drifted citations.
- Missing test: the docs-reference lock already covers anchors mechanically; term coverage needs a curated checklist.

### [F-23-13] Anchor-drift class across the docs index and ops docs (wrong-but-not-broken)
- Severity: Low
- Confidence: confirmed
- Category: docs (accuracy)
- Component: docs/README.md, docs/operations/deployment-and-runtime.md, docs/backend/overview.md
- Location: docs/README.md:47 (the `paa serve` row named `cli/main.py` line 477, def at line 573), docs/README.md:48 (doctor named line 311, def at line 407), docs/README.md:49 (recover named line 293, def at line 389), docs/README.md:56 (`paa chat` named `chat.py` line 211, callback at line 219); docs/operations/deployment-and-runtime.md:36-41 (cited `runtime.py` lines 760-780 for `_try_*` — actually 858+; line 901 lands in a docstring; lines 598/575 mis-aimed); docs/backend/overview.md:17-27 (the gate row's line 266 is rollback's def; the serve row's line 477)
- Root cause: CLI/runtime insert-shifts (W7 union re-anchored 42+59 citations in some files; these files' §A/§startup tables were not in that pass, or were re-anchored against different lines).
- Trigger: reader follows the citation and lands on unrelated code.
- Expected: per AGENTS.md:488-503 ("A `path:line` in the documentation is a promise"), the sentence and the line agree.
- Actual: lock passes (line exists, non-blank); content disagrees — the lock's own documented blind spot (AGENTS.md:500-503).
- Impact: reader trust erosion; each instance costs a lookup.
- Recommended fix: one re-anchor sweep over docs/README.md §A, repository-map.md, backend/overview.md, deployment-and-runtime.md §Runtime startup (the W9B-INT merge already built the mechanical re-anchor tooling).
- Missing test: impossible mechanically by design; a periodic "re-read every §A anchor" checklist item in the docs runbook is the mitigation.

### [F-23-14] architecture/overview.md opens with "roughly 28,000 lines with ~755 tests" — off by 4x/8x
- Severity: Low
- Confidence: confirmed
- Category: docs (staleness)
- Component: docs/architecture/overview.md
- Location: :5–6 ("roughly 28,000 lines with ~755 tests") vs README.md:315 generated status ("255 `src/**/*.py` files, 111,338 physical lines; 5,875 tests collected")
- Root cause: overview written at the doc-generation run; the generated-status discipline (H1.7/N0.4) was applied to README only.
- Trigger: first paragraph of the primary architecture doc.
- Expected: size claims either generated or hedged.
- Actual: contradicts the README one click away.
- Impact: small but embarrassing on the most-linked architecture page.
- Recommended fix: replace the sentence with a pointer to `scripts/status.py` output or drop the numbers.
- Missing test: extend the status `--check` job's scope to this line (a simple regex assertion).

### [F-23-15] backend/overview.md has a corrupted CLI synopsis
- Severity: Nit
- Confidence: confirmed
- Category: docs (typo/corruption)
- Component: docs/backend/overview.md
- Location: :20 — byte-verified content `` `paa serve ost] [port]` `` (should be `[host] [port]`; `[h` is missing from the file bytes)
- Root cause: editing accident (likely a lost bracket during a paste/replace).
- Trigger: rendered docs show "paa serve ost] [port]".
- Expected: correct synopsis.
- Actual: corrupted.
- Impact: cosmetic.
- Recommended fix: one-character repair.
- Missing test: n/a.

### [F-23-16] One real broken relative link outside the ADR index and the run trail
- Severity: Low
- Confidence: confirmed
- Category: docs (links)
- Component: docs/plans/archive/2026-11-21-pipeline-platform-spec.md
- Location: :7 — `[2026-11-12-next-spec-2.md](2026-11-12-next-spec-2.md)` — the file is actually `2026-11-21-next-spec-2.md`
- Root cause: filename drifted after the spec was renamed (plan written 2026-11-21; link says 2026-11-12).
- Trigger: reader follows the supersession chain.
- Expected: link resolves.
- Actual: broken (link checker: 559 files scanned, 384 resolved, 17 broken outside agent-ops — 15 are the disclosed index-only ADR rows at docs/adr/README.md:22-39 (F-23-04), 1 is example syntax `[text](target)` inside a plan (false positive), 1 is this; 35 further broken links inside docs/agent-ops/, which the tree's own convention (docs lock exclusion, AGENTS.md:495-498) allows to rot).
- Impact: minor; the supersession chain is a common entry point.
- Recommended fix: correct the filename; optionally write the long-proposed markdown-link lock (next finding).
- Missing test: `tests/conventions/test_markdown_links.py` — proposed by SPEC-1 N0.1 (docs/plans/archive/2026-11-09-next-spec-revised.md:102) and never built; it would have caught this and the ADR-index links.

### [F-23-17] No markdown-link lock exists (proposed twice, never built)
- Severity: Improvement
- Confidence: confirmed
- Category: testing (docs tooling)
- Component: tests/conventions/, scripts
- Location: docs/plans/archive/2026-11-09-next-spec-revised.md:102 (N0.1: "add `test_markdown_links.py` … fail on any broken relative link in `README.md` and `docs/*.md`"); docs/reviews/documentation-audit.md:108 ("Internal Markdown links … were not programmatically validated") and :128 ("Programmatically validate internal Markdown links"); SPEC-1 §2 baseline table (docs/plans/archive/2026-11-09-next-spec.md:59-68) documented the earlier broken-link crop and noted "none of this failed a build"
- Root cause: the path:line lock (tests/conventions/test_docs_references.py) was built; the companion link lock was not.
- Trigger: any file move/rename (e.g., VISION.md's move, ADR numbering).
- Expected: relative md links in lock-scope docs resolve.
- Actual: 17 broken links outside the run trail sit in a repo whose own spec asked for the lock.
- Impact: cumulative reader friction; silent breakage on every doc move.
- Recommended fix: implement N0.1's test over the docs-reference lock's scope, excluding docs/agent-ops (rot-by-design) and treating "plans and audits/" per its banner policy.
- Missing test: this finding is the missing test.

### [F-23-18] AGENTS.md "Environment (this development sandbox)" presents a two-campaigns-stale session as the live environment
- Severity: Low
- Confidence: confirmed
- Category: docs (stale ops instructions)
- Component: AGENTS.md coordination board
- Location: docs/agent-ops/BOARD.md:14 (the board's Environment "Repo:" line; audit-time content: "Repo: `/home/z/my-project/paa`, branch `wave-7f` @ ebbb439 (pushed to `origin/main` — the Wave 7 close)" — rewritten by adb5e81 and moved out of AGENTS.md on 2026-12-15; the line now states branch `main` @ f4777d7), :585–592 (C7.3-close gate numbers: 4,769 collected), :593–603 (W7-IMPL-04 gate), :604–616 (Wave 8 gate) vs HEAD `5e28be4` = W9B close (board rows :770–795: "5,630 passed / 246 env-gated skips") and board lines :646/:668/:694/:717/:751/:770 showing five newer campaigns; :883–915 deliverables reference `/home/z/my-project/download/…` artifacts outside the repository
- Root cause: the board's Environment section is updated per-session but the newest sessions appended rows without replacing the header block; "Live work state" framing (docs/agent-ops/BOARD.md:5-10 since the 2026-12-15 board move) makes the stale block read as current.
- Trigger: a new agent session (the board's declared audience) adopts the W7-era venv, branch, and gate numbers.
- Expected: the live-state header matches HEAD or is explicitly dated.
- Actual: branch/commit/gate numbers are two campaigns old; numbers also disagree internally (4,769 vs 5,343 vs 5,630) because each entry is a different session's snapshot.
- Impact: agent onboarding friction; minor, since campaign rows carry authoritative per-wave evidence and the board declares itself "tracking state, not product" (:916).
- Recommended fix: mark the Environment block with its as-of date and move superseded environment snapshots into the archive section (the board already has one), keeping only the current session's environment at top. Classification: UPDATE, not delete — this is deliberate run history.
- Missing test: n/a (deliberate human-maintained state).

### [F-23-19] README build-status table's per-subsystem test counts are approximate and uncorroborated by any doc
- Severity: Low
- Confidence: confirmed
- Category: docs (accuracy)
- Component: README.md
- Location: README.md:289-318 (e.g. "Sandbox … Tested | 201", "Ledger … 71") vs AGENTS.md:328-329 ("its per-subsystem test counts in the build-status table are approximate — the total line is stale too, so reconcile neither against it") vs docs/architecture/repository-map.md:139-153 (a third, different set: "tests/sandbox/ 39 tests", "tests/ledger/ 71")
- Root cause: the generated-status discipline (scripts/status.py, CI `status --check` at .github/workflows/ci.yml:538) covers only the `<!-- STATUS:BEGIN/END -->` block, not the hand-maintained table above it.
- Trigger: anyone quoting per-subsystem numbers.
- Expected: one set of numbers, generated.
- Actual: two divergent hand-maintained sets plus a self-admitted disclaimer.
- Impact: low (the honest disclaimer exists and the file-level total is machine-checked), but the disclaimer has itself become a licence for staleness.
- Recommended fix: have scripts/status.py emit per-directory collected counts and generate the table rows; or replace counts with "suite" pointers.
- Missing test: the status generator already exists; extending its `--check` scope to the table would close it.

### [F-23-20] The 20261109-next-spec run trail has no SUMMARY.md (asymmetric closure evidence)
- Severity: Nit
- Confidence: confirmed
- Category: docs (broken cross-reference)
- Component: docs/README.md, docs/agent-ops/
- Location: docs/agent-ops/archive/20261109-next-spec/ (121 md files — the largest run trail) contains no SUMMARY.md (00-mission.md, 01-work-ledger.md, COMMS.md, briefs, gates, ownership, reports, templates only), while the sibling runs (20261022-w6-w7-w9, 20261024-memory-polish, 20261106-memory-remembering-agent, 20261107-integration-fix) all have one; docs/README.md:154-156 indexes only the 20261106 run's SUMMARY.md, and docs/README.md:182 cites "the run [SUMMARY.md] §5/§14" for that run only
- Root cause: the largest run closed via the board (AGENTS.md) instead of a run-folder SUMMARY; not a defect of the others.
- Trigger: an auditor walking all five run trails for closure evidence.
- Expected: uniform run-trail closure shape (the tree's own template convention).
- Actual: 4 of 5 runs have summaries; the 121-file run relies on AGENTS.md board rows.
- Impact: negligible operationally; asymmetric audit surface.
- Recommended fix: either add a SUMMARY.md to 20261109-next-spec (ARCHIVE-compatible: it is history) or note in docs/README.md that this run's closure evidence lives in the AGENTS board.
- Missing test: n/a.

## Tests inspected

n/a — docs tooling. Inspected instead:
- `tests/conventions/test_docs_references.py` (the docs path:line lock): scope = all `docs/**` + README + AGENTS.md; exclusions `{"docs/agent-ops", "docs/plans"}` asserted at :187; three assertions (path names exactly one file, line exists, not blank); self-documented blind spot "wrong without being broken". This lock is real, runs in the suite, and explains why none of the anchor-drift findings fail CI.
- `src/paa/docssite` render gate (`python -m paa.docssite --check`: defects, determinism, 1,669 citation links, no-prose walk; referenced docs/README.md:187-194, AGENTS.md W9B-5 row) — not executed (read-only rule; would modify `site/`), existence and gate doors verified from code/board.
- `scripts/status.py --check` wired into CI (.github/workflows/ci.yml:538) — README's generated block is machine-enforced; nothing else numeric is.
- Gap (recorded as F-23-17): no markdown-link lock; gap (F-23-11): no settings-field coverage lock.

## Conclusions

- The docs tree is unusually disciplined for its size: a real path:line lock with stated scope/exclusions, a machine-checked README status block, a current ADR index that honestly discloses index-only records (all 37 bodies on disk read "Accepted", none Superseded/Open — the ADR status field discipline is intact), superseded banners where plans were superseded (EXTENSIBILITY_PIPELINES.md), well-structured run trails excluded from the lock by stated reasons, and a docs index that self-reports known gaps (docs/README.md §E).
- The systematic failure mode is **write-time honesty without read-time maintenance**: every major staleness finding (F-23-01/02/06/07/08/10/13/14) is a document that was true when written and was not re-visited when Waves 6–9 changed the reality it describes. The repo's own tooling (status generator, re-anchor tooling, lock tests) covers the mechanical half; the semantic half is admitted to be "human work" and has clearly not been done for README's ACP lines, ROADMAP's baseline, repository-map's coverage, and the security doc's observability claim.
- The README's ACP claim (F-23-01) is the one finding rated High: it is a flatly false implementation-status statement in the document whose entire status section is about not making such statements, and it contradicts two sibling top-level docs in both directions.
- Duplication hygiene (F-23-05): "docs/plans and audits/" is the frozen historical snapshot (pre-execution copies; the name, contents, and drifted citations all say so); docs/plans/ is the living plan directory. Nothing should be deleted; the index should stop pointing at the stale copy of MCP_AND_PLUGINS.md.
- Dispositions below honour the invariant that dated run trails are deliberate history: every dated proposal and run trail is KEEP/ARCHIVE, never DELETE.

## Documentation disposition table

### Top-level repository docs

| Document | Disposition | Rationale / key evidence |
|---|---|---|
| README.md | UPDATE | Strong overall (generated status block, honest limitations); fix F-23-01 (ACP x3), F-23-03 (:319 CLI list), F-23-19 (table counts) |
| AGENTS.md | UPDATE | Rules sections current and load-bearing; fix F-23-04 (:323–325 stale ADR list), F-23-18 (Environment block as-of date); board = deliberate history, keep |
| docs/README.md | UPDATE | Best index in the tree; fix :40 CLI list, :144 ADR list, :175 double-stale bullet, :146 link target (F-23-05) |
| docs/VISION.md | UPDATE | Thesis/non-goals fresh; Horizon notes for ACP + mandate narrowing (F-23-09); composability appendix already carries UNVERIFIED banner + review note |
| docs/ROADMAP.md | UPDATE | Horizons/items still valid; re-baseline "Where things stand" (F-23-02) or banner as history |
| docs/EXTENSIBILITY_PIPELINES.md | KEEP | Correctly superseded-bannered (2026-11-21) with pointer to pipeline-platform-spec + ADRs 0050–0052; retained as design history by its own text |
| docs/MCP_AND_PLUGINS.md (root) | KEEP | The authoritative, post-Wave-5-updated copy; add to docs/README map (F-23-05) |
| docs/Core Architecture Specification and Production Runtime RFC.md | KEEP (ARCHIVE-labelled) | Aspirational v4.0 RFC; already caveated at docs/README.md:150-152 ("not normative", deviations tracked); never DELETE — it is the deviation baseline every ADR cites |
| docs/A Disciplined System for Computational Attention Allocation.md | KEEP (ARCHIVE-labelled) | Vision essay; already caveated at docs/README.md:151 (scorer deviates per ADR-0012) |
| docs/plans/archive/2026-11-09-next-spec.md | KEEP (ARCHIVE-labelled) | Executed SPEC 1; status-dated at :3; its baseline table (:28–40) is explicitly historical |
| docs/coder-agent.md | KEEP | Current (SPEC 2 C8.3 position, registry pin, W9 era) |
| docs/glossary.md | UPDATE | F-23-12 (anchors + missing Wave-6–9 vocabulary) |
| .env.example | UPDATE (minor) | Accurate and well-commented for its Docker/laptop scope; add PAA_SECRET_PASSPHRASE note or pointer (F-23-11); scope statement at :10–18 is honest |
| evals/tasks/*/TASK.md (5) | KEEP | Task fixtures for `paa eval`; content matches evals/tasks.py's loader contract |
| examples/*/README.md (4) | KEEP | Verified sample (tdd-loop) is current (`paa pipeline new`, pipeline.toml contract) |

### ADRs (docs/adr/ — all 37 bodies + index)

| Group | Disposition | Rationale |
|---|---|---|
| adr/README.md | UPDATE (minor) | Index and "index-only" disclosure current (:74–76); render index-only rows as non-links or write bodies; add 0048/0049 reservation note |
| 0008, 0010, 0015, 0019–0026, 0028–0047, 0050–0055 (37 bodies) | KEEP | All "Accepted", class-labelled, cross-referenced (0044→0029, 0019→0001/0004); no superseded-but-unmarked cases found; ADR-0019's "partially reverses ADR-0001" is properly recorded |
| 0001–0007, 0009, 0011–0014, 0016–0018 (15 index-only rows) | CREATE (bodies) or UPDATE (index to plain text) | Decisions taken and cited from source (`SPEC DEVIATION (docs/adr/NNNN)`); ROADMAP cross-cutting Docs item already tracks this; keeping rows without links is the minimal honest fix |
| 0027 (reserved), 0048–0049 (unexplained gap) | CREATE (reservation note) | 0027's reservation is documented; 0048/0049 are not |

### docs/ subdirectories (summarized)

| Subdirectory (files/LOC) | Disposition | Notes |
|---|---|---|
| adr/ (38 / 7,317) | see above | Status discipline confirmed across all bodies |
| agent-ops/ (435 / 64,069) | ARCHIVE (KEEP as deliberate history) | 5 run trails (20261022-w6-w7-w9, 20261024-memory-polish, 20261106-memory-remembering-agent, 20261107-integration-fix, 20261109-next-spec), uniform layout (00-mission/01-work-ledger/COMMS/gates/reports/ownership); excluded from the docs lock by stated reason; 35 rotting links acceptable per policy; 20261109-next-spec lacks SUMMARY.md (F-23-20). Never DELETE |
| architecture/ (3 / 694) | UPDATE | overview.md size claim (F-23-14); repository-map.md coverage + anchors (F-23-06); component-interactions.md sampled, structure sound |
| backend/ (3 / 761) | UPDATE | overview.md corrupted synopsis + stale anchors (F-23-15/13); modules-and-services.md and request-lifecycle.md sampled, sound |
| data/ (3 / 696) | KEEP | data-lifecycle.md head verified against orchestrator flow; lifecycle narrative current |
| deployment/ (1 / 1,002) | KEEP | docker.md current (ADR-0019/0026 aligned, laptop/server table, SeaweedFS naming) |
| development/ (2 / 255) | UPDATE (minor) | Commands correct; "71 tests per README" echoes the approximate-count pattern (F-23-19) |
| flows/ (3 / 510) | KEEP | workflow-01 anchors spot-checked (submit path) |
| interfaces/ (6 / 1,118) | KEEP | mcp-server.md current (W9-C9.4 pipeline registration); record/attest/observe bundle specs match CLI doors |
| memory-polish/ (1 / 274) | ARCHIVE (KEEP) | Dated plan (20261106 run); superseded behaviour documented in operations runbook |
| modules/ (19 / 3,002) | KEEP (spot-fixes) | 19 files incl. effects.md and pipelines.md (W9-current); cli.md/observability.md current; per F-23-19 adjacency keep counts out of prose |
| operations/ (4 / 875) | UPDATE | configuration-and-environment.md add 3 keys (F-23-11); deployment-and-runtime.md re-anchor §Runtime startup (F-23-13); it is the authoritative runbook and is the *fixed* side of F-23-07/08 |
| plans/ (11 / 2,862) | UPDATE (statuses) / ARCHIVE (dated) | Dated proposals; flip polish-roadmap status (F-23-10); next-spec-2 status line is the model to follow; fix one broken link (F-23-16) |
| plans and audits/ (4 / 3,522) | ARCHIVE (KEEP) + banner | Frozen pre-execution snapshots (F-23-05); add "frozen as of" banner; index should link root MCP_AND_PLUGINS.md instead; never DELETE |
| research/ (1 / 207) | KEEP | Dated research note; evidence base for VISION/ROADMAP, honestly scoped |
| reviews/ (2 / 203) | ARCHIVE (KEEP) | Dated audit trail (2026-11-09); its "gaps" (marketplace.md missing) are since closed — history, not current claims |
| runtime/ (1 / 146) | UPDATE | background-jobs-and-events.md contradicts the authoritative runbook (F-23-08) |
| security/ (1 / 206) | UPDATE | One stale claim + one stale anchor (F-23-07); otherwise the most honest doc in the tree |

## Unresolved concerns

1. **Which MCP_AND_PLUGINS.md copy is canonical cannot be proven from git** — the repo's history is a single squashed commit (`5e28be4`, 2026-11-30), so the root-vs-"plans and audits" ordering is inferred from content (post-Wave-5 language in the root copy vs the snapshot's false `DockerSandbox` open() claim). Content evidence is strong; commit-order evidence is absent. Orchestrator may want to confirm with the owner.
2. **README per-subsystem test counts** were not recounted (out of time budget; AGENTS.md itself says to reconcile neither). Agent-22 (CI/gates) can confirm what `status --check` actually pins.
3. **docs/plans-and-audits naming/renaming**: a directory rename would break the `<>`-quoted links in docs/README.md:148 and the docs-reference lock's assumptions; flagged, but the owner should decide (reference-line locks are invariants to respect).
4. **Cross-module**: the proposed additions to the conventions suite (markdown-link lock, settings-coverage lock, CLI-inventory pin) belong to agent-22's CI scope; the semantic truth passes (README ACP lines, ROADMAP baseline, security doc observability) belong to whatever agent owns docs truth sweeps.
5. **agent-ops rotted links (35)**: per policy they may rot; whether any are load-bearing for future runs is an owner call that could not be judged from docs alone.
