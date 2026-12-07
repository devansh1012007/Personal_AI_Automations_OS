# Agent 01 Audit Summary — Overall Architecture & Dependency Boundaries

**Full report:** `agents/agent-01-architecture.md` (30,716 bytes) · **Skill:** `skills/agent-01-architecture/SKILL.md`

## Scope
Judge whether the real dependency graph matches the declared narrow-waist architecture, and find layering violations, hidden coupling, and boundary erosion.

## Assigned primary scope
- src/paa/__init__.py
- src/paa/core/
- src/paa_pipeline/
- pyproject.toml
- tests/conventions/

## Files reviewed (report lists ~35 referenced entries; exact list in full report)

## Findings summary
**Total: 10** — Low: 4, Medium: 3, Improvement: 2, Nit: 1

## Key findings
- **F-01-01** — The paa_pipeline->paa independence invariant has no enforcement test
- **F-01-02** — Foundation layers depend on memory vocabulary through the heavy `paa.memory` package `__init__`
- **F-01-03** — `markdown_it` is a direct import but an undeclared dependency
- **F-01-04** — docs/architecture/ describes roughly a quarter of the tree, with stale counts and wrong facts
- **F-01-05** — `requires_runtime` (facade axis) is checked against the product version at install/publish time
- **F-01-06** — Child SDK accepts a second `pipeline.run` while one is in flight, orphaning the first run
- **F-01-08** — The documented module boundary summary misstates several real edges
- **F-01-09** — `_try_vector/_try_graph/_try_queue` convert any backend-factory bug into silent degradation
- **F-01-10** — `paa serve` without the `api` extra dies with a raw ModuleNotFoundError traceback
- **F-01-07** — The API layer renders panels through the TUI package's builder

## Tests inspected
- **tests/conventions/test_import_conventions.py** (1711 LOC, 21 tests, read in full) — the architecture lock. Verified strengths: fresh-interpreter subprocess sweep with *counted* coverage (:887–919), cycle-proof-in-a-copy for class-A blocks (:1043–1070, :1442–1499), tolerance-list entries verified by blocked import (:1217–1236), TYPE_CHECKING classification checked against the AST in both directions (:1347–1439), keyword-table leaf + single-object identity (:1558–1632), model-layer-does-not-drag-validation/sandbox probe (:1635–1667), one-edge-one-number prose lock (:1683–1710). Gaps recorded as F-01-01/F-01-02: walks `src/paa` only (no `paa_pipeline`), and no boundary lock for `paa.core` or the declared layering directions.
- **tests/conventions/test_docs_references.py** (376 LOC, 8 test...

## Conclusions
1. **The declared narrow-waist architecture is substantially real.** Verified, not just claimed: `paa.core.*` imports nothing first-party; `paa_pipeline` imports nothing from `paa` (both AST-checked); `LedgerEvent` vocabulary is enum-typed and frozen; optional heavy deps are never imported at module scope in core paths (every guarded import located; the two intentionally-unguarded optional modules — kuzu backend, 4 textual chat modules — are exactly the verified tolerance list); capability tokens over the wire are genuinely enforced (mint -> out-of-band env -> per-call nonce check), and the in-process "correlation, not containment" honesty is stated in code and ADR alike.
2. **The import-hygiene machinery is unusually strong** — fresh-interpreter sweeps, self-invalidating cycle classifications, verified tolerance lists, measured import-edge prices — and it holds the module-level graph acyclic. The two gaps are what the machinery does *not* look at: `paa_pipeline` (F-01-01) and package-level direction (F-01-02, F-01-08).
3. **The documentation is the weakest boundary.** docs/architecture/ + README still describe the pre-platform tree (F-01-04), including one inverted layering rule (F-01-08). Given this repo's convention that docs are locks, stale architecture docs are a higher-than-usual risk.
4. **Two-packages-one-wheel (pyproject.toml:106-113) is safe as shipped**: one artifact means no version skew between `paa` and `paa_pipeline`; the wire constants are pinned by test; the...
