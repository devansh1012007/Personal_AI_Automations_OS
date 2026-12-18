# ownership.md — write-set governance (concept; mechanical check = ownership/W<N>.tsv)

Resolution ladder per wave-orchestrator §8: merge tasks → re-partition → sequence → single-writer hotspot → worktree.

| Agent | Files it may create/modify | Notes |
|---|---|---|
| orchestrator | `docs/plans/2026-12-15-paa-next-phases.md`, `docs/agent-ops/archive/20261215-p0-safety-hygiene/**` (ledger, COMMS, gates, SUMMARY), AGENTS.md campaign row (append-at-end, BEFORE W2-IMPL-01 starts), git push/merge | registration + close-out + all push/merge |
| W0-INV-01 | own report only (`reports/w0-investigation/W0-INV-01-hygiene-code.md`) | read-only investigation |
| W0-INV-02 | own report only (`reports/w0-investigation/W0-INV-02-docs-board.md`) | read-only investigation |
| W0-REV-PLAN | own report only (`reports/w0-plan-review/W0-REV-PLAN.md`) | read-only plan review |
| W1-IMPL-01 | `src/paa/cli/**` (the `record run --env` path), its parity test under `tests/` | must not touch other CLI surfaces |
| W1-IMPL-02 | `.gitignore`, `.github/workflows/eval-integration.yml`, `scripts/test-env.sh`, `.coverage` (untrack) | three focused commits |
| W1-IMPL-03 | `docs/plans/2026-11-21-pipeline-platform-spec.md`, `docs/plans/2026-12-13-evidence-runtime-implementation.md`, `docs/Audit/VISION_GAP_REGISTER.md` | `docs/plans/` excluded from citation lock; re-check `docs/Audit/` scope per W0-INV-02 |
| W2-IMPL-01 | `AGENTS.md`, board destination under `docs/agent-ops/`, `tests/conventions/test_docs_references.py` (PINNED_ANCHORS), citation re-anchors in citers | runs AFTER orchestrator's registration commit AND after Wave 1 closes; sequencing, not parallel with orchestrator AGENTS.md edits |
| W2-IMPL-02 | `uv.lock` (new), `pyproject.toml` (only if lock tooling requires), `.github/workflows/ci.yml`, `.github/workflows/deploy.yml` (only if it installs deps) | keep pip-audit; three install shapes |
| reviewers (REV/TREV/FINAL) | NOTHING on source (own report files only) | scratch only in `/tmp`, listed in report |

Sequence constraints:
- W2-IMPL-01 starts only after the orchestrator's registration commit exists on the branch and Wave 1 is closed.
- Coders push nothing; the orchestrator commits + pushes every green unit.
- Max 3 parallel jobs on this 2-core host.
