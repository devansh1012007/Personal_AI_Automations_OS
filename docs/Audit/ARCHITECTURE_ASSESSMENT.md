# PAA Full Repository Audit — Architecture Assessment

Authors: agent-01 (architecture), agent-15 (pipelines), agent-26 (cross-subsystem), orchestrator consolidation.

## 1. Actual architecture (as built)

PAA is a two-package Python runtime (111,338 LOC src): `paa` (29 modules) plus the frozen child SDK `paa_pipeline` (ADR-0055). The declared narrow-waist design — ledger as sole source of truth, deterministic policy in front of every mutation, derived state below — is **real in the dependency graph**: agent-01 verified `paa_pipeline` imports nothing from `paa`, `core/` imports nothing upward, no undeclared cycles, optional extras guarded, token enforcement genuine over the wire. This is far above the usual agent-framework standard and is the project's greatest strength.

The event-ledger pipeline (append → hash chain → replay fold over 58 event types → projections → recovery sweep) is implemented, event-before-side-effect holds at **all 18 emit sites** (agent-03 traced each), and the ledger store uses real concurrency controls (advisory locks + BEGIN IMMEDIATE + savepoints). ADR-0054's effect registry, ADR-0035's unqualified-delete rule, ADR-0034's hard-stop-parks-task amendment: implemented as documented.

## 2. Intended vs implemented — where the architecture is NOT yet whole

The README/VISION describe a runtime; the tree implements the **ledger + policy skeleton** of it, with several headline guarantees structurally present but operationally dead:

| Intended guarantee | Implementation status (evidence) |
|---|---|
| "Crash recovery: checks workspace state against recorded manifests, resumes only safe work" | **Half-dead.** `WorkspaceSnapshotter` never wired (`runtime.py:685`), `checkpoint()` zero callers (F-04-02/F-21-02/F-24-09/F-26-02, four independent discoverers); recovery sweep truncates at 1,000 oldest open lineages (F-04-01); no sweep lock so concurrent boots double-drive (F-26-11); resume restarts attempt counters → provider re-invocation invisible in ledger (F-15-04 + F-26-01) |
| "Queues, caches, indexes are derived state" | **Aspirational.** Vector `retain_only` implemented by no backend (F-10-01); graph has zero production edge writers — planner's graph tier passes fact IDs so it can never return a path (F-11-01/F-11-02, adjudicated: nodes written, edges never); snapshots never written (F-04-03/F-20-03) so replay-from-genesis is O(total history) on every CLI start |
| "Deterministic policy decides" | **Bypassable at three seams.** SUPERVISED gate decided by planner-authored `mutates:false` (F-05-01); pipeline door builds policy without `MUTATING_RUNTIME_TOOLS` (F-05-02/F-16-02); skill risk-gate unwired so ASK ≡ AUTO on skill/MCP surfaces (F-14-01); policy cache never invalidated, mode frozen at first use (F-02-09/F-05-11/F-26-04) |
| "Every managed effect has an owner and evidence" | **Both composition doors record COMPLETED for stub delegations that never execute** (F-15-01, `compose.py:755-779` returns `PipelineStatus.COMPLETED` from a runner that does nothing); coder.tool-loop door runs without a tool journal (F-16-01) — the ledger can record success for work never done |
| "Token ceiling enforced" | Estimator-relative, not provider-relative: 4.0 chars/token under-measures CJK ~4× (F-08-02); chat deliberately bypasses the floor (F-18-09) |
| "Usage/cost accounting" | Write-only: `ProviderUsage`/`token_usage()`/run-row columns have zero consumers; metrics registry never instantiated — 17/17 series dead (F-13-05 + F-19-01/F-19-02) |
| "Offline verification catches fabrication" | Verifier checks blobs hash-to-name, not that bytes agree with the claimed command/exit (F-26-15/F-05-07); observe rows trusted unsigned (F-05-07) |

## 3. Dependency boundaries — findings

- **Boundary erosion by heavy `__init__`:** foundation layers reach memory vocabulary through the full `paa.memory` package import; `ledger/replay.py:28` pays a memory-subsystem import at module scope; `config.py:341-346` dodges a package cycle with a function-local import (F-01-02, Medium).
- **Frozen-SDK axis conflation (latent):** `requires_runtime` checked against product `__version__` at install/publish but against `FACADE_RUNTIME_VERSION` at run (F-01-05, Low).
- **Undeclared runtime dependency:** `markdown_it` imported by docssite, satisfied only transitively via `rich` (F-01-03, Low).
- **The queue's substrate story is incoherent:** the SQLite queue can be paired with any relational backend where its exclusivity guarantees don't hold (F-09-02, corrected by agent-12: the server topology defaults to Redis — but Redis is never exercised by any gate, F-21-05/F-22-01). Either way, no configuration's queue guarantees are proven.

## 4. Sources of truth — audit

Ledger is the single write-once authority: no UPDATE/DELETE exists in src (agent-03). But three journals coexist (coder journal, thread journal, pipeline call journal) and each has known divergence windows (F-16 journal findings, F-15-02: `ctx.use_skill` re-executed on resume because it is never journalled — frozen-wire duplicate-effect risk). Memory's quarantine writes degrade stored confidence outside any replayable record (F-07-05), so ADR-0022's wipe-and-replay rebuild diverges — a direct violation of the "derived state must be rebuildable" architecture rule.

## 5. Cross-subsystem inconsistencies (top)

1. **Effective-vs-requested honesty is not enforced anywhere** (F-06-12): no dispatch check ties step risk to isolation level; WSL backend can report `network_severed=True` when `unshare` is missing (F-06-01).
2. **Serializer asymmetry:** digest canonicalization vs storage `dumps` diverge on datetime/set/BaseModel payloads → false tamper alarms (F-03-01, latent); NaN accepted by SQLite `dumps`, refused by PG CHECK — same event valid on laptop, refused on server (F-09-04).
3. **Verification trust chain gaps:** unsigned observe rows (F-05-07), `verify_record().ok` ignoring its own problems list (F-19-03), one >1 MiB event wedging a record forever (F-19-05).

## 6. Architectural risks

1. **The ledger-as-truth invariant is undercut by evidence-recording holes** (F-15-01, F-16-01, F-26-01) — the single most dangerous architectural trend: a truthful-sounding ledger that records unexecuted success.
2. **Boot cost grows with total history and nothing prunes** (ledger verify+replay per start, F-20-03; vector never pruned F-10-01; queue zombies inflate backpressure permanently F-12-01; chat O(n²) per session F-20-02) — months of use make every surface slower simultaneously.
3. **Frozen protocol carries a live bug** (F-15-02 use_skill re-execution) — fixing it later becomes a protocol version bump.
4. **Docs claim the architecture is further along than the code** (README "No ACP server or client exists" vs 1,596 LOC of shipped ACP, F-23-01; ROADMAP "not true yet" list 3/4 stale, F-24-01) — status text is now the least trustworthy artifact in the repo.

## 7. Recommended simplifications (smallest architecture that supports the vision)

1. Wire the snapshotter + sweep lock + attempt-counter fix before any new capability — recovery is the product's core promise and is currently half-dead.
2. Record effective isolation and refused-risk as ledger facts; delete the "requested" field from evidence surfaces.
3. Make `default_host_runners` either execute workers or record an explicit `DELEGATION_PARKED` (never `COMPLETED`).
4. Collapse the three journals into ledger-backed reads where possible, or define reconciliation invariants per journal.
5. Ship one live-model end-to-end eval before more surfaces — the eval harness exists and is honest; it has only ever scored scripted fakes (F-24-05/06).
6. Regenerate status text (README/ROADMAP/VISION status sections) from code facts; stop hand-maintaining them.
