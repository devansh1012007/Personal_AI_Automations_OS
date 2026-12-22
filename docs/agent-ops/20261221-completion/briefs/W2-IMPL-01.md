# Brief W2-IMPL-01 — Specialist installer wiring into Runtime.build (Task T-201: plan items C1 + C6) — DEEP

## Why
PR #70's Wave-4 delivered the specialist `.paapkg` installer (10 gates, Ed25519 trust, digest-bound runtime, revocation, dispatch gate 10) but it is test-only code: `Runtime.build` (src/paa/runtime.py:936-952) never passes a `package_trust_boundary`, so dispatch gate 10 fails closed (`UNTRUSTED_PACKAGE`) and no production install registry exists. You close that gap.

## Required reading (IN THIS ORDER, before any edit)
1. `docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md` — ALL
2. `docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-04-installer-wiring.md` — IN FULL; it is the approved design. Implement **Option A** (§7) exactly; §8 names the blocker-level digest-column fact; §5 defines C6's sweep; §6 is the test plan.
3. `AGENTS.md` — setup/verification, conventions that differ, the rules (runtime.py is the composition root; strict mypy; ruff 100 cols)
4. Existing tests: `tests/agents/test_specialist_dispatch.py` (esp. `test_a_bound_row_with_no_boundary_refuses_fail_closed` — THE pin, do not weaken), `tests/marketplace/test_specialist_runtime.py`, `tests/marketplace/test_specialist_installer.py`

## Implementation contract (from INV-04, binding)
- New module `src/paa/marketplace/specialist_registry.py`: `SpecialistInstallRegistry` over the DB — `record_for_package` = SELECT by package digest; `records_for_manifest` = scan + parse the `declaration` JSON column in Python; revocation in a NEW module-owned additive table `marketplace_specialist_revocations(package_digest, reason, revoked_at)`; `record_revocation` = INSERT (idempotent re-revoke). Python parse, not json1 (engine-neutral).
- **BLOCKER-level fact (§8):** the evidence table `marketplace_specialist_packages` does NOT persist the .paapkg package digest today — add an additive `package_digest TEXT` column (guarded ALTER per engine; no production rows exist yet; the table is module-owned and absent from schema_sqlite.sql/schema_postgres.sql — check `tests/storage/test_runtime_sql_matches_schema.py:102-108` allowlist implications and keep it green honestly).
- `Runtime.build` gains a `_wire_specialists(db, settings)` step: build registry → `RegistryPackageTrustBoundary(registry)` → pass into `ChiefOrchestrator(package_trust_boundary=...)` (the kwarg EXISTS — orchestrator.py:248 — you pass it from runtime.py, you do NOT edit orchestrator.py) → project installed records into the orchestrator's registry via the EXISTING `SubagentRegistry.register` (manifest.py raised refusals stay operator-facing) → promote the test `_StagedDigests` walk into the production `ArtifactDigestBoundary` (recompute `_payload_digest` over `install_root` excluding `specialist.json` + `specialist-install.json` — see tests/marketplace/test_specialist_installer.py:962-978) → run the C6 `reconcile_staging()` sweep, wrapped degrade-never-raise like every `_try_*` (runtime.py:995-1086 pattern), called after the DB is connected.
- C6 sweep semantics (INV-04 §5): enumerate `PAA_HOME/specialists/installed/*/*/`; delete ONLY dirs with no backing DB row; never touch row-backed dirs (drift is ARTIFACT_DRIFT's business); log each removal; idempotent; safe on hostile dir names (no symlink following out of root); never blocks boot.
- The boundary must refuse (not raise OSError) on unreadable trees — fail-closed.

## Hard boundaries (single-writer discipline this wave)
- You do NOT touch: `src/paa/agents/orchestrator.py`, `src/paa/agents/dispatch.py`, `src/paa/pipelines/**`, `src/paa/core/types.py`, `src/paa/agents/*_adapter.py`, `src/paa/thread/**`. T-203 owns orchestrator.py; T-202 owns pipelines; T-204 owns adapters/thread. If the wiring seems to require an orchestrator.py edit, that is a signal the shape is wrong — STOP and report ESCALATE.
- `src/paa/runtime.py` is YOURS alone this wave. Manifest-row registration goes through the existing registry API, not new orchestrator surface.
- `SpecialistRuntime`/`TokenLedger` construction is explicitly OUT of scope (named follow-up; INV-04 §9). CLI install door is DEFERRED (ORCH decision D-001) — acceptance drives `SpecialistInstaller` directly at composition-root level. State this in your report.

## Tests (fail-first, per INV-04 §6)
- `tests/runtime/test_specialist_wiring.py` (new): install through a real `SpecialistInstaller` (real sqlite Database fixture, real key pair, human-approver fake — marketplace tests already build all this) → `Runtime.build(settings)` → assert the boundary is registry-backed AND a dispatch of the installed manifest id ASSIGNS (today it refuses `UNTRUSTED_PACKAGE` — the red state is current behavior, so it fails first for the right reason). Honest-skip on minimal installs (the installer suite precedent, commit ec78ab40).
- `tests/marketplace/test_specialist_registry_db.py` (new): known/revoked/binding verdicts over real DB rows; malformed `declaration` JSON row → fail-closed known=False; revocation persists across a second registry instance (restart semantics); concurrent install+consult on two connections.
- `tests/marketplace/test_specialist_orphan_reconcile.py` (new): planted orphan (no row) removed; row-backed dir survives; second sweep finds nothing; hostile dir names don't escape the root; boot never raises.
- Keep `tests/agents/test_specialist_dispatch.py` 20/20 green (scoped run) and the marketplace suite green.

## Verification
Scoped runs only (standing orders): `.venv/bin/python -m pytest tests/marketplace tests/agents/test_specialist_dispatch.py tests/runtime -q` plus any new files; `.venv/bin/python -m ruff check src tests`; `.venv/bin/python -m mypy src` (strict). Record commands + outcomes. Never run the full suite.

## Deliverables
Report at `docs/agent-ops/20261221-completion/reports/w2-impl/W2-IMPL-01-T-201.md` (start early, append as you work; ORCH-DIGEST first; include the long-run test answers). COMMS: CONTRACT line when the registry/boundary interface lands (name + signature). Commits: code first (explicit paths), then report separately; trailers Task: T-201, Agent: W2-IMPL-01, Wave: 2, Report: <path>. Final message ≤8 lines.
