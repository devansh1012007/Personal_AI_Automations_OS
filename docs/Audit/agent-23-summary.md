# Agent 23 Audit Summary — Documentation Audit & Repository Hygiene

**Full report:** `agents/agent-23-docs-hygiene.md` (49,309 bytes) · **Skill:** `skills/agent-23-docs-hygiene/SKILL.md`

## Scope
Triage the entire documentation tree (559 md files): staleness, contradiction, duplication, broken links, claims that code does not support, and per-document disposition (KEEP/UPDATE/MERGE/ARCHIVE/DELETE/CREATE).

## Assigned primary scope
- README.md
- AGENTS.md
- docs/**
- evals/ (docs side)
- examples/ (doc accuracy)
- .env.example

## Files reviewed (report lists ~58 referenced entries; exact list in full report)

## Findings summary
**Total: 20** — Medium: 9, Low: 7, Nit: 2, High: 1, Improvement: 1

## Key findings
- **F-23-01** — README asserts "No ACP server or client exists" while ACP v1 is implemented, tested, and ADR-accepted
- **F-23-02** — ROADMAP "Where things stand" is three waves stale and contradicts the current tree
- **F-23-03** — CLI inventory lines are stale and mutually inconsistent; both omit commands the README's own Quick start uses
- **F-23-04** — ADR index hygiene: 15 broken index links (documented as "index-only"), while AGENTS.md and docs/README.md carry a stale existence list; ADR-0048/0049 numbers unexplained
- **F-23-05** — docs/plans/ vs "docs/plans and audits/": three overlapping pairs with citation drift; the index links the stale copy of MCP_AND_PLUGINS.md
- **F-23-06** — docs/architecture/repository-map.md omits every post-Wave-5 subsystem and carries pre-rollback-insertion anchors
- **F-23-07** — Security model doc says "Observability is untested" — contradicting README, deployment doc, and the test suite
- **F-23-08** — Two operations docs disagree on what the daemon's 6-hour maintenance loop runs
- **F-23-09** — VISION.md keeps a third ACP position and pre-narrowing mandate vocabulary
- **F-23-10** — Dated proposal states "DESIGN. No production code" for work that has since shipped
- **F-23-11** — Undocumented configuration surface: `require_explicit_mandate`, `PAA_SECRET_PASSPHRASE`, `PAA_EVAL_TASKS_DIR`
- **F-23-12** — Glossary: two wrong line anchors and no entries for the Wave-6–9 vocabulary

## Tests inspected
n/a — docs tooling. Inspected instead:
- `tests/conventions/test_docs_references.py` (the docs path:line lock): scope = all `docs/**` + README + AGENTS.md; exclusions `{"docs/agent-ops", "docs/plans"}` asserted at :187; three assertions (path names exactly one file, line exists, not blank); self-documented blind spot "wrong without being broken". This lock is real, runs in the suite, and explains why none of the anchor-drift findings fail CI.
- `src/paa/docssite` render gate (`python -m paa.docssite --check`: defects, determinism, 1,669 citation links, no-prose walk; referenced docs/README.md:185-192, AGENTS.md W9B-5 row) — not executed (read-only rule; would modify `site/`), existence and gate doors verified from code/board.
- `scripts/status.py --check` wired into CI (.github/workflows/c...

## Conclusions
- The docs tree is unusually disciplined for its size: a real path:line lock with stated scope/exclusions, a machine-checked README status block, a current ADR index that honestly discloses index-only records (all 37 bodies on disk read "Accepted", none Superseded/Open — the ADR status field discipline is intact), superseded banners where plans were superseded (EXTENSIBILITY_PIPELINES.md), well-structured run trails excluded from the lock by stated reasons, and a docs index that self-reports known gaps (docs/README.md §E).
- The systematic failure mode is **write-time honesty without read-time maintenance**: every major staleness finding (F-23-01/02/06/07/08/10/13/14) is a document that was true when written and was not re-visited when Waves 6–9 changed the reality it describes. The repo's own tooling (status generator, re-anchor tooling, lock tests) covers the mechanical half; the semantic half is admitted to be "human work" and has clearly not been done for README's ACP lines, ROADMAP's baseline, repository-map's coverage, and the security doc's observability claim.
- The README's ACP claim (F-23-01) is the one finding rated High: it is a flatly false implementation-status statement in the document whose entire status section is about not making such statements, and it contradicts two sibling top-level docs in both directions.
- Duplication hygiene (F-23-05): "docs/plans and audits/" is the frozen historical snapshot (pre-execution copies; the name, contents, and drifted ci...
