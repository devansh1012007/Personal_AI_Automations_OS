# Agent 01 — Overall Architecture & Dependency Boundaries

Audit of /tmp/paa-full-audit/repo (read-only). Report written 2026-11-28 by audit agent W1-01.

## Scope assigned

Per `skills/agent-01-architecture/SKILL.md`:

- `src/paa/__init__.py`, `src/paa/core/`, `src/paa_pipeline/`
- `pyproject.toml`, `tests/conventions/`
- Whole-repo import graph (`from paa.` / `import paa` edges), `docs/architecture/`, ADR-0051, ADR-0055
- Checklist items: layering violations, paa_pipeline independence (ADR-0055), capability-token/facade enforcement reality (ADR-0051), two-packages-one-wheel drift risks, optional-extra guarding, cycles/import-time side effects, core/types.py as shared vocabulary, pyproject deps vs actual imports, and whether tests/conventions enforces what it claims.

## Files actually reviewed (exact list, with LOC)

Full reads unless noted:

| File | LOC |
|---|---|
| src/paa/__init__.py | 12 |
| src/paa/core/__init__.py | 0 |
| src/paa/core/types.py | 728 |
| src/paa/core/errors.py | 295 |
| src/paa/core/json_schema.py | 414 |
| src/paa_pipeline/__init__.py | 44 |
| src/paa_pipeline/client.py | 438 |
| pyproject.toml | 203 |
| tests/conventions/__init__.py | 0 |
| tests/conventions/test_import_conventions.py | 1711 |
| tests/conventions/test_docs_references.py | 376 (first ~120 lines in full; scope/extraction model verified against its `paa.docsgraph` imports) |
| tests/conventions/test_markdown_links.py | 713 (docstring/header + test inventory; the link-lock mechanics, not every assertion body) |
| tests/core/test_types.py | ~105 |
| docs/architecture/overview.md | 259 |
| docs/architecture/repository-map.md | 184 |
| docs/architecture/component-interactions.md | partial (first 60 lines: top-level graph) |
| docs/adr/0051-facade-and-capability-tokens.md | 173 |
| docs/adr/0055-paa-pipeline-1-frozen.md | 145 |
| AGENTS.md | partial (invariants, storage/config/testing/known-stale sections, lines 30–196, 315–335, 400–430) |
| README.md | partial (architecture diagrams, ADR lessons, known-limitations table) |

Context traced (imports read, not full-file reviews — flagged so the orchestrator can route): src/paa/pipelines/base.py (537, full), src/paa/pipelines/rpc_host.py (targeted: 170–244, 500–560, 980–1095), src/paa/runtime.py (755–874 + boot call sites), src/paa/config.py (300–379), src/paa/api/app.py (55–124), src/paa/memory/__init__.py (full), src/paa/storage/graph/__init__.py (1–110), src/paa/storage/vector/__init__.py (header), src/paa/tui/runner.py (header), src/paa/ledger/replay.py (20–40, 380–445), src/paa/ledger/events.py (LedgerEvent model), src/paa/cli/main.py (470–600), src/paa/agents/specialists/coding.py (existence/imports only), src/paa/observability/logging.py (structure only).

Import-graph tooling: AST parse of all 255 files under `src/` (module-level + package-area edges, runtime vs TYPE_CHECKING split), plus targeted `rg` for env-var/token handling and third-party imports.

## Execution paths traced

1. **Whole-repo first-party import graph.** Area-level edges (30 packages + root modules) and module-level edges for every boundary-suspect module. Verified: `paa.core.*` imports **nothing** first-party (docs/architecture/overview.md:232 claim TRUE); `paa_pipeline` imports **nothing** from `paa` (ADR-0055 invariant currently TRUE); no module-level import cycle exists outside the two declared ones (`paa.tui.chat.screens`<->`app`, `paa.storage.coldlake.cas`<->`base`, both confirmed: cas.py:64-65, screens.py:52-54); package-level cycles exist between `config`<->`memory`, `memory`<->`agents`, and `agents`<->`pipelines` (see F-01-02, F-01-08).
2. **`paa-pipeline/1` wire path (ADR-0051/0055).** Child SDK `serve()` loop (src/paa_pipeline/client.py:242-438: handshake protocol check :352–366, tokens read from `PAA_PIPELINE_TOKENS` :368–372, request/reply correlation :337–347, crash folded to named failure :305–316) against host `rpc_host.py`: launch gate on facade version :516, token mint into child env :545–559, per-call `_require_token` :989/:1028–1039 (absent-token and forged-token are the same refusal). Capability-token boundary is **real enforcement over the wire**, not naming; in-process correlation-only honesty is stated in src/paa/pipelines/base.py:214-235 and ADR-0051:107–117.
3. **Version axes.** `__version__` "4.1.0" (`src/paa/__init__.py:10`) == pyproject version (pyproject.toml:7); `FACADE_RUNTIME_VERSION` "4.1" (src/paa/pipelines/base.py:80) consumed only by rpc_host.py:1218/:1459; `PIPELINE_PROTOCOL` "paa-pipeline/1" (src/paa/pipelines/base.py:97) pinned equal to the SDK's copy by tests/pipelines/test_rpc_host.py:413-416. Install/publish path conflates the facade axis with the product axis (F-01-05).
4. **Optional-backend degrade paths.** runtime.build -> `_try_vector/_try_graph/_try_queue` (runtime.py:1045-1077, `except Exception` degrade-never-raise) -> `get_graph_store` auto->kuzu_available()->sqlite fallback (`storage/graph/__init__.py:49-105`). Minimal-install import failures are exactly the 5 modules in the lock's tolerance table, and each entry is *verified* by a blocked-import probe (test_import_conventions.py:393-399, :1217–1236).
5. **Foundation->memory vocabulary path.** config.py's `MemorySettings` validator -> function-local `from paa.memory.domains import MemoryDomain` (config.py:399-404, comment names the package-`__init__` cycle) vs ledger/replay.py's module-scope `from paa.memory.domains import TierPolicy` (src/paa/ledger/replay.py:28) — the latter drags the whole `paa.memory` package (creator -> agents.reasoning + storage.vector; curator -> config + ledger.store) into every replay import (F-01-02).
6. **api/TUI shared-builder path.** `/health` handler -> function-local `from paa.tui.runner import build_panel_fields` (api/app.py:86-93); tui/runner.py imports no textual, so the edge is safe on a core install (documented trade-off inline).
7. **Third-party dependency audit.** All 24 third-party roots imported under `src/` cross-checked against pyproject: every declared dep is used; `tiktoken` (context/budget.py:104-126) and `psutil` (sandbox/watchdog.py:105-124) are undeclared *with documented fallbacks* (trade-offs); `markdown_it` is undeclared and undocumented (F-01-03); `uvicorn` is lazily imported in the `serve` command body (cli/main.py:1323).
8. **Import-time side effects.** No module-level executable side effects found besides the documented `get_settings()` `lru_cache` singleton (AGENTS.md:164-165, reset discipline in tests/conftest.py) and CLI registration calls. `LedgerEvent` is a frozen pydantic model with enum-typed `event_type` (ledger/events.py:132-163) — the core vocabulary is not stringly mutated elsewhere.

## Findings

### [F-01-01] The paa_pipeline->paa independence invariant has no enforcement test
- Severity: Medium
- Confidence: confirmed
- Category: testing / consistency
- Component: src/paa_pipeline, tests/conventions
- Location: tests/conventions/test_import_conventions.py:81 (`PACKAGE_ROOT = Path(paa.__file__).parent` — the lock walks only `paa`); src/paa_pipeline/client.py:31-34 and `src/paa_pipeline/__init__.py:5` (invariance stated in prose only); tests/pipelines/test_rpc_host.py:450-451 (pins only `PROTOCOL_VERSION` and `TOKENS_ENV` strings, not the import boundary)
- Root cause: The conventions suite's module sweep, TYPE_CHECKING classification, and leaf tests all iterate `src/paa` only. ADR-0055 (§4, docs/adr/0055-paa-pipeline-1-frozen.md:93-103) and both SDK docstrings declare "imports nothing from `paa`" a deliberate boundary, but the only mechanical check is the two-constant pin.
- Trigger: Anyone adds `from paa.core.types import ...` (or any `paa` import) to a `src/paa_pipeline` module. Nothing in the suite goes red; the child process would then drag the host runtime's import graph into every untrusted pipeline child — the exact coupling ADR-0055 §4 says the wire exists to remove.
- Expected: An architecture test fails on any first-party `paa` import under `src/paa_pipeline`.
- Actual: No such test exists (grep over `tests/` shows `paa_pipeline` referenced only by tests/pipelines/test_rpc_host.py, which asserts the two strings).
- Impact: The repo's single most load-bearing dependency invariant is protected by a docstring. Silent erosion is possible via an innocent-looking "reuse" refactor.
- Recommended fix: Add a convention test (AST-based, same style as `test_the_keyword_table_lives_in_a_leaf`, test_import_conventions.py:1648-1686) asserting zero `paa`/`paa.` imports in `src/paa_pipeline/**`; optionally also lock `paa.core.*` imports-nothing-first-party (docs/architecture/overview.md:232's "true foundation" claim is currently verified only by this review, not by the suite).
- Missing test: `tests/conventions/test_package_boundaries.py` — AST sweep: no `paa*` import inside `paa_pipeline`; no first-party import inside `paa.core`.

### [F-01-02] Foundation layers depend on memory vocabulary through the heavy `paa.memory` package `__init__`
- Severity: Medium
- Confidence: confirmed
- Category: consistency / architecture
- Component: src/paa/config.py, src/paa/ledger/replay.py, src/paa/memory/__init__.py
- Location: src/paa/config.py:397-402 (function-local import; comment: "a module-level import of paa.memory.domains would execute the memory package __init__, which imports curator -> config, and cycle"); `src/paa/memory/__init__.py:25-62` (eager re-export of creator/curator/facts/world_model); src/paa/ledger/replay.py:28 (module-scope `from paa.memory.domains import TierPolicy`, used at :438–442); src/paa/ledger/recovery.py:1457 (function-local `from paa.memory.tier import TIER_SWEEPER_CORRELATION_ID`)
- Root cause: The tier/domain vocabulary (`MemoryDomain`, `TierPolicy`, `DOMAINS`) is consumed by the two bottom layers (config, ledger) but lives inside the `memory` package whose `__init__` eagerly imports the full subsystem (creator -> `paa.agents.reasoning` + `paa.storage.vector`; curator -> `paa.config` + `paa.ledger.store`). The shared-vocabulary rule ("core/types is the vocabulary", docs/architecture/overview.md:232) has silently leaked: part of the shared vocabulary now lives in a subsystem package.
- Trigger: `import paa.ledger.replay` executes `paa.memory.__init__`, pulling creator/curator/facts/world_model/storage.vector/agents.reasoning into sys.modules. Consequences today: (a) every lower-layer consumer must use a function-level import to dodge the package cycle (config.py:397-402, recovery.py:1457 do; src/paa/ledger/replay.py:28 pays the full import); (b) any new module-level consumer of `memory.domains` in a lower layer re-creates the cycle; (c) the "pure, total" replay fold is not import-light.
- Expected: Bottom layers reach shared vocabulary through a leaf (the pattern the repo already established for `paa.core.json_schema`, protected by test_import_conventions.py:1561-1610).
- Actual: The vocabulary sits behind a heavy package `__init__`; one consumer dodges with a lazy import (documented inline), one pays the cost, and none is locked by a test.
- Impact: Latent-cycle fragility in the foundation layer, import-weight coupling in a core path, and a standing exception to the declared layering that the docs do not record.
- Recommended fix: Either move `domains.py`/`tier.py` (or just `TierPolicy`) to a leaf home (e.g. `paa/core/tiers.py`) and re-export from `paa.memory` for compatibility, or make `paa/memory/__init__.py` lazy (`__getattr__`-based) so `paa.memory.domains` is reachable without the subsystem. Add a loaded-modules probe asserting `import paa.ledger.replay` does not load `paa.memory.creator/curator/facts/world_model`.
- Missing test: fresh-interpreter `_loaded_modules`-style check (the lock already has the machinery, test_import_conventions.py:459-467, :1655) for `paa.ledger.replay`.

### [F-01-03] `markdown_it` is a direct import but an undeclared dependency
- Severity: Low
- Confidence: confirmed
- Category: consistency / packaging
- Component: src/paa/docssite, pyproject.toml
- Location: src/paa/docssite/render.py:30 (`from markdown_it import MarkdownIt`, module scope) and src/paa/docssite/links.py:41 (`from markdown_it.token import Token`); pyproject.toml:20-101 (absent from `dependencies` and every extra)
- Root cause: markdown-it-py reaches the environment only transitively — it is a hard dependency of `rich` (declared, pyproject.toml:28). The import works today because `rich>=13.9` ships it.
- Trigger: Install/render `paa.docssite` in an environment where rich's renderer dependency changes (or a resolver prunes the transitive package).
- Expected: A directly imported third-party package is declared (the pyproject even declares `python-dotenv` for exactly this "imported directly" reason, pyproject.toml:30-32).
- Actual: Undeclared and undocumented (no mention in pyproject or docs; unlike `tiktoken` at context/budget.py:104-126 and `psutil` at sandbox/watchdog.py:105-112, which are undeclared *with* explicit documented fallbacks).
- Impact: Silent breakage risk for the docssite subsystem; packaging hygiene drift.
- Recommended fix: Add `markdown-it-py` to core dependencies (it is tiny) or document it as a rich-restated dependency next to the import.
- Missing test: none meaningful (an import probe passes today); the fix is declarative.

### [F-01-04] docs/architecture/ describes roughly a quarter of the tree, with stale counts and wrong facts
- Severity: Medium
- Confidence: confirmed
- Category: docs
- Component: docs/architecture/
- Location: docs/architecture/overview.md:6 ("roughly 28,000 lines with ~755 tests" — actual: 111,338 src LOC / 242 test files per the measured inventory); docs/architecture/repository-map.md:164 ("only `0008`, `0010`, `0015`, `0019`, `0020` exist" — actual: 37 ADR bodies on disk incl. 0021–0047, 0050–0055); docs/architecture/repository-map.md:59 ("`src/paa/agents/specialists/` | Empty package (placeholder)" — actual: coding.py exists and runtime.py:39 imports it); docs/architecture/overview.md:210-232 boundary summary and docs/architecture/component-interactions.md:11-62 graph omit `pipelines` (11.6K LOC — the largest package), `chat`, `mcp`, `thread`, `attest`, `recorder`, `effects`, `observe`, `acp`, `evals`, `improve`, `docssite`; README.md:263 ("No ACP server or client exists … ACP v1 is planned for W7" — actual: src/paa/acp/ = 1,596 LOC, ADR-0053 accepted, tests/acp/ present)
- Root cause: The architecture docs were written against the pre-SPEC-2 (~28K LOC) tree and were not updated as the platform waves (W4–W9) landed. AGENTS.md:323-327 sanctions the *ADR-index* staleness explicitly ("known-stale references (don't chase these)") but does not cover these documents' own claims.
- Trigger: Any reader using the docs to navigate or to bound a review (as this audit did).
- Expected: Documents that open with "explains the architecture as it is actually implemented" (docs/architecture/overview.md:8-9) match the tree.
- Actual: The subsystem map, the boundary summary, LOC/test counts, the ADR inventory, and at least one known-limitations row are materially out of date; a reader would conclude the repo is a quarter its real size and that ACP/pipelines do not exist.
- Impact: Wrong onboarding model; architecture reviews and dependency judgments anchored to a stale graph; the docs-trust the repo otherwise works hard to earn (path:line locks, pinned anchors) is undermined by unmechanized factual drift.
- Recommended fix: One sweep over docs/architecture/ + README limitations: update docs/architecture/overview.md:6, repository-map.md:59/:164, add the 12 missing packages to repository-map.md and the boundary summary (with their measured import directions, see F-01-08), correct README.md:263's ACP row. Consider extending the docs-reference lock's pinned-anchor table (test_docs_references.py:115+) with a few factual pins.
- Missing test: the locks explicitly cannot see "wrong without being broken" (test_docs_references.py:52-60); a small pinned-content table for the boundary summary would catch the next drift.

### [F-01-05] `requires_runtime` (facade axis) is checked against the product version at install/publish time
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: src/paa/pipelines
- Location: src/paa/pipelines/base.py:404-405 ("``requires_runtime`` — the facade's version, never the product's") and :80 (`FACADE_RUNTIME_VERSION = "4.1"`); src/paa/pipelines/packages.py:1572 (`requires_paa=declaration.requires_runtime`) with :1071/:773 (`compatibility_refusal(..., __version__)` — product version, `src/paa/__init__.py:10` = "4.1.0"); contrast src/paa/pipelines/rpc_host.py:1332 (run-time gate correctly uses `FACADE_RUNTIME_VERSION`)
- Root cause: The package manifest has only one compatibility field (`requires_paa`), and the publish flow copies the declaration's facade-axis range into it (packages.py:1572, documented at src/paa/marketplace/package.py:179-185 as "checked against the running version at install").
- Trigger: The two axes move independently — which ADR-0055 §5 (docs/adr/0055-paa-pipeline-1-frozen.md:114-117) states is the design ("FACADE_RUNTIME_VERSION … is a separate axis"). If the product bumps to 4.2.0 while the facade stays 4.1 (or the facade bumps while the product does not), install-time and run-time refusals disagree: an install refuses a package the host would serve, or installs one the host then refuses at launch.
- Expected: One range, one version axis end to end (or two distinct manifest fields).
- Actual: Facade-axis range compared against the product version at install/publish, against the facade version at run.
- Impact: Latent inconsistency only; today "4.1.0" satisfies ">=4.1,<5" so both gates agree, and both failures are conservative refusals.
- Recommended fix: Check `requires_runtime` against `FACADE_RUNTIME_VERSION` in the `compatibility_refusal` call sites too, or rename the manifest field to make the axis explicit.
- Missing test: a test where product version and facade version diverge (monkeypatched `__version__`) asserting the install gate refuses on the facade axis.

### [F-01-06] Child SDK accepts a second `pipeline.run` while one is in flight, orphaning the first run
- Severity: Low
- Confidence: confirmed
- Category: correctness / robustness
- Component: src/paa_pipeline
- Location: src/paa_pipeline/client.py:691-692 (`run_task`/`ctx` single slots), :823-840 (`pipeline.run` handler — the audited overwrite of `run_task` with no in-flight check is closed: a second concurrent run is now refused), :842-845 (`pipeline.cancel` cancels only the latest handle)
- Root cause: The protocol is one-run-at-a-time (ADR-0055 §2; client.py docstring "One call at a time per ``pipeline.run``"), and the conforming host never sends a second `pipeline.run`, so the SDK never guards the case.
- Trigger: A nonconforming or buggy host (or a third-party host the freeze anticipates) sends `pipeline.run` twice. Two `run_and_answer` coroutines then share one `PipelineCtx`: `_seq` increments interleave (src/paa_pipeline/client.py:285-292), so journal fingerprints mismatch and the host stops the run with `-32004` divergence; the orphaned first task is uncancellable via `pipeline.cancel`.
- Expected: The SDK either refuses the second run (JSON-RPC `-32600`-style error, the pattern it already uses for run-before-initialize at :396–411) or cancels the previous task.
- Actual: Silent overwrite; failure surfaces later as a divergence error that names the pipeline, not the cause.
- Impact: Bounded (fail-stop divergence, no corruption), SDK-side only, conforming hosts unaffected — but this is frozen-protocol code where a defensive refusal is cheap now and expensive after the freeze.
- Recommended fix: In the `pipeline.run` branch, if `run_task` is not done, reply with an error instead of overwriting.
- Missing test: a child-side test in tests/pipelines/test_rpc_host.py's child-script harness sending two `pipeline.run` requests and asserting the second is refused.

### [F-01-08] The documented module boundary summary misstates several real edges
- Severity: Low
- Confidence: confirmed
- Category: docs / architecture
- Component: docs/architecture/overview.md
- Location: docs/architecture/overview.md:221 ("sandbox/ <- core errors/types; validation (ast_scanner)" — actual: `paa.sandbox` imports only config+core; the direction is validation -> sandbox, src/paa/validation/engine.py:52); docs/architecture/overview.md:218-219 ("context/ <- storage (db), memory, models (embedder)" — actual: `paa.context` imports config/core/ledger/storage only; the real edge is memory -> context, memory/curator.py -> context.metrics); edges that exist but are undocumented: memory -> agents (memory/creator.py:66 `from paa.agents.reasoning import ModelLike`), models -> ledger (models/router.py imports ledger.events/store for the `MODEL_ESCALATED` audit) and models -> storage.vector (models/embeddings.py), agents -> pipelines (agents/orchestrator.py:48-49) alongside pipelines -> agents (pipelines/conformance.py), ledger -> memory (src/paa/ledger/replay.py:28, recovery.py:1457), api -> tui (api/app.py:96)
- Root cause: The summary was written for the pre-platform tree (see F-01-04) and its arrow directions were never re-derived from imports.
- Trigger: A reviewer or agent trusting the printed DAG to judge a proposed dependency ("is memory allowed to import agents?") — the printed answer is wrong in both directions for several rows.
- Expected: The boundary summary matches `rg "from paa\." src/`.
- Actual: At least one edge inverted (sandbox/validation), one phantom (context<-memory/models), and ~6 real cross-layer edges missing.
- Impact: The document that defines "what a layering violation is" is itself wrong; changes judged against it can be approved or rejected incorrectly.
- Recommended fix: Regenerate the table from the AST graph (a small script could emit it) and pin it with a conventions test that diffs doc vs AST for the listed rows.
- Missing test: a lock comparing each summary row to the actual package-level edge set.

### [F-01-09] `_try_vector/_try_graph/_try_queue` convert any backend-factory bug into silent degradation
- Severity: Improvement
- Confidence: confirmed
- Category: robustness
- Component: src/paa/runtime.py
- Location: src/paa/runtime.py:1045-1077 (`except Exception` at :1028, :1038, :1048; intent stated at :1014–1017)
- Root cause: The degrade-never-raise philosophy (AGENTS.md:105-108) is implemented with a bare `except Exception`, so a `TypeError`/`AttributeError` bug inside a factory — not an ImportError or connection failure — is logged as `runtime.vector_unavailable` (one warning line, no stack) and the substrate silently disappears for the run.
- Trigger: Any code defect in `get_vector_store`/`get_graph_store`/`get_queue` or their backends.
- Expected: Degrade on *expected* failures (ImportError, StorageError/connection), let programming errors raise; or log with `log.exception` and include the backend name.
- Actual: One structlog warning with `error=str(exc)`; an operator sees "unavailable" and cannot distinguish "extra missing" from "factory crashed".
- Impact: Hard-to-diagnose performance/recall degradation; contradicts the tree's own "a symptom is sometimes a lie" hygiene.
- Recommended fix: Catch `(ImportError, StorageError)` (plus connection errors) explicitly; let everything else propagate or log a traceback. Documented trade-off today, so Improvement rather than defect.
- Missing test: a test asserting a factory bug (monkeypatched raise of `TypeError`) surfaces rather than degrading.

### [F-01-10] `paa serve` without the `api` extra dies with a raw ModuleNotFoundError traceback
- Severity: Nit
- Confidence: confirmed
- Category: ux
- Component: src/paa/cli
- Location: src/paa/cli/main.py:1323 (`import uvicorn` inside `_do()`, unguarded)
- Root cause: The lazy import keeps `paa --help` light (the pattern the TYPE_CHECKING_NOTES table records for other CLI commands), but the failure mode for a missing extra is an interpreter traceback instead of the repo's usual named refusal.
- Trigger: `pip install -e .` (no extras) then `paa serve`.
- Expected: A message naming the missing extra (the convention pyproject.toml:70-97 applies to the test side: "needs the api extra").
- Actual: `ModuleNotFoundError: No module named 'uvicorn'` traceback.
- Impact: Cosmetic-to-minor; dev installs carry the extra (pyproject.toml:75).
- Recommended fix: try/except ImportError -> typer.BadParameter/Exit with "needs the paa[api] extra".
- Missing test: a CLI test probing `serve` on an api-less import environment (the blocked-import pattern already exists in the conventions lock).

### [F-01-07] The API layer renders panels through the TUI package's builder
- Severity: Improvement
- Confidence: confirmed
- Category: architecture
- Component: src/paa/api, src/paa/tui
- Location: src/paa/api/app.py:86-93 (function-local `from paa.tui.runner import build_panel_fields`, with inline rationale)
- Root cause: The health panels' data builder lives in the TUI package and the API imports it (lazily, documented inline: "both surfaces read the same runtime fact the same way"). tui/runner.py imports no textual, so it is safe on a core install, and no cycle exists (tui.runner does not import api).
- Trigger: none (works); the cost is a top-layer<->top-layer edge in the import graph and a TUI-package import on every API deployment.
- Expected (opportunity): The shared builder is data assembly, not presentation — a neutral module (e.g. `paa/observability/panels.py` or a small `paa/panels.py`) would remove the edge and make the "shared" claim structural rather than directional.
- Impact: Minor coupling; would matter if tui.runner ever grows textual dependencies.
- Recommended fix: relocate `build_panel_fields` when the package layout is next touched; no urgency.
- Missing test: n/a (improvement).

## Tests inspected

- **tests/conventions/test_import_conventions.py** (1711 LOC, 21 tests, read in full) — the architecture lock. Verified strengths: fresh-interpreter subprocess sweep with *counted* coverage (:887–919), cycle-proof-in-a-copy for class-A blocks (:1043–1070, :1442–1499), tolerance-list entries verified by blocked import (:1217–1236), TYPE_CHECKING classification checked against the AST in both directions (:1347–1439), keyword-table leaf + single-object identity (:1558–1632), model-layer-does-not-drag-validation/sandbox probe (:1635–1667), one-edge-one-number prose lock (:1683–1710). Gaps recorded as F-01-01/F-01-02: walks `src/paa` only (no `paa_pipeline`), and no boundary lock for `paa.core` or the declared layering directions.
- **tests/conventions/test_docs_references.py** (376 LOC, 8 tests) — path:line citation lock with content-pinned anchors; explicitly documents its own blind spot ("wrong without being broken", :52–60). F-01-04 lives in that blind spot.
- **tests/conventions/test_markdown_links.py** (713 LOC, 8 tests) — link/anchor lock incl. the sanctioned index-only ADR allowlist.
- **tests/core/test_types.py** (~105 LOC) — pins `ModalityProfile.max_plan_nodes`/`token_quota_at_depth` arithmetic incl. the negative-depth refusals; covers the core envelope's contract only (errors.py/json_schema.py are exercised indirectly via validators; json_schema also by the three-validator lock).
- **tests/pipelines/test_rpc_host.py** (targeted) — `TestProtocolPins` (:282–288) pins SDK/host protocol+token strings; `TestHappyPath`/`TestCancelWithinGrace`/`TestUngrantedCapability`/`TestStderrCapture`/`TestDeterminism`/`TestShellLanguageProof` (:309–467+) exercise a real SDK child over real pipes through a real sandbox (loopback pair builder :260–279), i.e. the ADR-0055 "strongest mechanism available offline" is actually implemented.
- Coverage gap relevant to my scope (also noted in inventory: core=0.06 test ratio): no suite-owned assertion that `paa.core.*` stays import-free (docs/architecture/overview.md:232's invariant) or that `paa_pipeline` stays paa-free.

## Conclusions

1. **The declared narrow-waist architecture is substantially real.** Verified, not just claimed: `paa.core.*` imports nothing first-party; `paa_pipeline` imports nothing from `paa` (both AST-checked); `LedgerEvent` vocabulary is enum-typed and frozen; optional heavy deps are never imported at module scope in core paths (every guarded import located; the two intentionally-unguarded optional modules — kuzu backend, 4 textual chat modules — are exactly the verified tolerance list); capability tokens over the wire are genuinely enforced (mint -> out-of-band env -> per-call nonce check), and the in-process "correlation, not containment" honesty is stated in code and ADR alike.
2. **The import-hygiene machinery is unusually strong** — fresh-interpreter sweeps, self-invalidating cycle classifications, verified tolerance lists, measured import-edge prices — and it holds the module-level graph acyclic. The two gaps are what the machinery does *not* look at: `paa_pipeline` (F-01-01) and package-level direction (F-01-02, F-01-08).
3. **The documentation is the weakest boundary.** docs/architecture/ + README still describe the pre-platform tree (F-01-04), including one inverted layering rule (F-01-08). Given this repo's convention that docs are locks, stale architecture docs are a higher-than-usual risk.
4. **Two-packages-one-wheel (pyproject.toml:106-113) is safe as shipped**: one artifact means no version skew between `paa` and `paa_pipeline`; the wire constants are pinned by test; the remaining drift risk is the facade/product axis conflation at install time (F-01-05, latent).
5. No Blocker/Critical/High findings in scope. The declared invariants hold in everything traced; ledger-event-before-side-effect ordering was verified at the boundary level only (see Unresolved concerns).

## Unresolved concerns

1. **Ledger invariant depth**: "ledger event before side effect, always" (AGENTS.md:82) — I verified the journal `PROPOSED`-before-effect ordering only in the RPC host (:913, :989) and base.py's ladder; the orchestrator/coder/chat emit sites need the ledger agent's full pass.
2. **`paa.improve` vs `paa.improvement`**: two similarly-named packages (improve -> improvement; tui -> improvement) — I traced the edges but not whether the split is coherent; suggest the improve-area agent confirms the boundary is intentional and not a half-migration.
3. **`paa.docssite` ships in the wheel** (pyproject packages = src/paa) but is an internal docs renderer reached only via `python -m paa.docssite`; whether it belongs in the distributed artifact (vs dev tooling) is a packaging call above this agent's remit.
4. **F-01-05 fix touches the packaging/registry surface** (packages.py/publish.py/marketplace/package.py) which another agent owns; this report documents the axis conflation, the fix design should be coordinated there.
5. **Thread/record/acp/observe subsystem dependency directions** are traced at package level only (edges listed under F-01-08's fix data); module-level review of those subsystems belongs to their area agents.
