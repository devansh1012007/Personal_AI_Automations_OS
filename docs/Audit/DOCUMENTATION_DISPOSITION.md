# PAA Full Repository Audit — Documentation Disposition

Author: agent-23 (100% of 559 markdown files triaged programmatically — link checker, LOC inventory, env-key scan, ADR-status extraction, glossary scan — plus ~60 documents read deeply with line-verified anchors). Full detail: `agents/agent-23-docs-hygiene.md`.

## Headline contradictions (fix first — they misstate the product)

| Finding | Where | What to do |
|---|---|---|
| **F-23-01 (High)** README:257/274/276 says "No ACP server or client exists … described code that was never built" while `src/paa/acp/` ships 1,596 LOC (server.py, client.py, protocol.py, fs.py), 7 test files, and ADR-0053 is Accepted | README "Where things stand" + Horizon sections | UPDATE: ACP v1 exists and is tested; rewrite the status rows and Horizon-0 line |
| **F-23-02 (High)** ROADMAP "Where things stand" (2026-11-06, commit 4ac96db) claims "coder not ledger-integrated", "no mandates", "52K lines / 3,145 tests" — all false in the current tree (111,338 src LOC, 309 test files); README:252 still calls ROADMAP the plan of record | docs/ROADMAP.md | UPDATE: regenerate the status section from measured facts |
| **F-24-02 (Medium)** VISION Horizon 0 still claims an "experimental ACP server" built — text referring to code that never existed pre-W7, never reconciled | docs/VISION.md | UPDATE (bundle with F-23-01) |
| **F-23-06 (Medium)** `docs/architecture/repository-map.md` omits ~11 post-W5 subsystems (pipelines, acp, mcp, recorder, thread, effects, evals, docssite…) and carries pre-rollback-insertion line anchors | repository-map.md | UPDATE |
| **F-23-07 (Medium)** `docs/security/` still says "Observability is untested" vs 190+ observability tests; docs/README.md:179 now records observability coverage and the persisted run projection | docs/security/*, docs/README.md | UPDATE |
| **F-23-05 (Medium)** `docs/plans/` vs `docs/plans and audits/`: w3–w5 byte-identical; w6–w9 citation-drifted; docs/README.md:146 links the **stale** "plans and audits" copy of MCP_AND_PLUGINS.md (claims DockerSandbox implements `open()`, contradicting ADR-0006) | both plan trees | MERGE + ARCHIVE the snapshot folder (never delete); fix the index link |

## ADR state

All 37 present ADRs are marked **Accepted** (extracted programmatically). ADR-0001/0003 "missing" is a **documented index-only state** (`docs/adr/README.md:74-76` is correct; the copies at AGENTS.md:323 and docs/README.md:144 are stale — they imply files should exist). 15 broken index links + 1 real broken content link (35 further breakages inside `agent-ops/` run trails are allowed to rot by policy — correct call, leave them).

## Per-document disposition (top-level)

| Document | Disposition | Reason |
|---|---|---|
| README.md | UPDATE | Truthful core architecture; "Where things stand" + ACP rows stale (F-23-01); build-status section otherwise honest about planned-vs-implemented |
| AGENTS.md | UPDATE | Engineering rules match CI (verified by agent-22 — the gates are real); stale ADR-0001/0003 note; 117KB size increasingly hard to navigate — consider splitting per-area rule files |
| docs/VISION.md | UPDATE | Thesis stable; Horizon-0 ACP line (F-24-02); appendix composability text still describes proposed object model — keep marked as proposal |
| docs/ROADMAP.md | UPDATE | F-23-02; sequencing logic still sound |
| docs/README.md | UPDATE | Index links to stale copies (F-23-05), stale staleness pointer (F-23-07) |
| docs/glossary.md | UPDATE | Missing: mandate, fence, overlay, SandboxSession, pipeline vocabulary (used heavily in code) |
| docs/adr/README.md | KEEP | Correct index-only explanation for 0001/0003 |
| docs/adr/0008…0055 (all 35 files + index) | KEEP | All Accepted, current, and — where cross-checked by agents (0008, 0010, 0023, 0024, 0025, 0026, 0031, 0034, 0035, 0037, 0038, 0040, 0043, 0044, 0046, 0047, 0050-0055) — implemented as written. ADR discipline is the strongest documentation practice in the repo |
| docs/architecture/* | UPDATE | repository-map.md (F-23-06); Core Architecture RFC keep as historical design record with header note |
| docs/security/* | UPDATE | F-23-07 observability claim |
| docs/backend/, docs/data/ | KEEP | Current per agents 09/10/11/12 spot-checks |
| docs/modules/ | UPDATE | Check pipelines/models pages against post-W7 reality |
| docs/flows/, docs/runtime/, docs/interfaces/ | KEEP (spot-fix links) | Current per agents 15/17/18 |
| docs/operations/, docs/deployment/, docs/development/ | KEEP | Verified by agents 17/22 (compose/docs claims match reality; AGENTS.md CI gates truthful) |
| docs/memory-polish/ | ARCHIVE | Completed polish wave; keep as history |
| docs/agent-ops/ | ARCHIVE | Deliberate run trails (dated) — preserved engineering history, allowed to rot by policy: correct |
| docs/plans/ | KEEP | Canonical plan tree |
| docs/plans and audits/ | ARCHIVE (dir rename is an owner call) | Snapshot duplicates; w6–w9 citation-drifted; never link from indexes |
| docs/reviews/, docs/research/ | KEEP | Historical analysis, correctly dated |
| docs/plans/archive/2026-11-09-next-spec.md + SPEC 2 | KEEP | Active wave specs |
| .env.example | UPDATE | 3 undocumented keys found in code (`PAA_POLICY__REQUIRE_EXPLICIT_MANDATE`, `PAA_SECRET_PASSPHRASE`, `PAA_EVAL_TASKS_DIR`); and F-13-03/F-17-01: .env-only API keys are ignored by Anthropic/Gemini providers while .env.example and doctor promise the workflow |

## CREATE recommendations

1. `docs/operations/COST_AND_USAGE.md` or truth-in-README: document that usage accounting is currently write-only (F-13-05/F-19-02) so nobody trusts token counters that don't exist.
2. `docs/adr/0056-status-text-generation.md` — decide the mechanism that keeps README/ROADMAP status sections synced with code (the recurring defect class is stale status text: F-23-01, F-23-02, F-24-01, F-23-06, F-23-07).
3. ADR for data portability/backup (currently unowned, F-24 unowned item).

## Disposition counts

KEEP: 20 documents + 35 ADRs + 7 subtrees · UPDATE: 11 documents + 2 subtrees · MERGE/ARCHIVE: 3 (plans-and-audits, memory-polish, agent-ops stays ARCHIVE-as-policy) · DELETE: 0 (nothing is truly redundant or misleading enough to delete; the one misleading doc — the stale "plans and audits" MCP_AND_PLUGINS copy — is fixed by unindexing, not deletion) · CREATE: 3.
