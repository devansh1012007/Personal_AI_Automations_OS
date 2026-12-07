# Agent 07 Audit Summary — Memory Architecture & Fact Management

**Full report:** `agents/agent-07-memory.md` (36,108 bytes) · **Skill:** `skills/agent-07-memory/SKILL.md`

## Scope
Audit fact creation, materialization, provenance, deduplication, contradiction handling, decay, confidence, domains, and lifecycle — the actual behavior, not the tables.

## Assigned primary scope
- src/paa/memory/ (tier.py is agent-04's primary; trace its call sites)
- src/paa/cli/ (memory commands: facts/search/signals/drain/world-model)
- tests/memory/

## Files reviewed (report lists ~32 referenced entries; exact list in full report)

## Findings summary
**Total: 16** — Medium: 7, Low: 6, Nit: 2, High: 1

## Key findings
- **F-07-01** — `search_facts_by_text` statement arm is type-invalid on PostgreSQL (COALESCE(text, uuid))
- **F-07-02** — The documented no-cold-lake memory degrade path crashes with `KeyError('id')`
- **F-07-03** — Conflict scoring defends the incumbent with its stored C₀, never its decayed confidence — contradicting the module's own contract
- **F-07-04** — The human tie-break loop is dead code: `ContradictionDetector.resolve` has no caller, and `resolution="challenger"` can never materialise anything
- **F-07-05** — Quarantine mutates stored `initial_confidence` with no replayable record, so the ADR-0022 rebuild procedure does not reproduce memory
- **F-07-06** — The batch claim is only atomic on SQLite; on PostgreSQL two concurrent drains double-process signals into duplicate facts
- **F-07-07** — Zero-floor domains are unevictable by construction, and the declared VOLATILE mechanism is not enforced for relational rows
- **F-07-08** — Nightly consolidation hard-deletes duplicate facts, destroying their provenance links
- **F-07-09** — Decay evictions in production delete without the promised cold-lake archive
- **F-07-10** — `GET /memory/facts?entity=` silently requires the entity UUID; the CLI resolves names but the API does not
- **F-07-11** — Case/formatting near-duplicates defeat both the contradiction gate and consolidation
- **F-07-12** — The supersede chain has no production writer — "facts are never overwritten; new information supersedes" is machinery without a driver

## Tests inspected
- tests/memory/ (7,154 LOC): test_creator.py (extraction, containment, drop counts, sink wiring/drain, first-person mapping, batch isolation — strong); test_decay.py (idle clamping incl. future timestamps, naive rejection, closed-form + hypothesis bounds, keyset batching, archive wiring, explicit-floor env propagation — strong); test_curator.py (phases, empty-index guard, injected floor, budget/resume, phase-failure isolation); test_entity_resolution.py (superset property, fallback-as-gate-decision, alias rung, total order, quoting barrier, NUL/gram refusals, escaped-blob norm, phrase/broad); test_facts.py (upsert idempotence/max-importance/alias-union, decayed min_confidence, NUL refusal, corrupt-row fail-closed, UUID text coercion, supersede chain — test-only, see F-07-12); test_llm_extr...

## Conclusions
- The write-through-cold-lake-then-materialize order is genuinely enforced on every writer traced (API, chat, MCP, coder tool): the lake row is JSON-validated and idempotent before anything interprets it, and facts + status flip commit atomically. The one hole is the *documented* no-lake degrade path, which crashes (F-07-02), and the batch claim's atomicity is SQLite-only (F-07-06).
- ADR-0029/0044 normalisation parity is implemented as documented: stored `*_norm` columns are written by both entity writers, read by all three rungs, indexed by FTS triggers, and backfilled in Python by migration v6; the remaining engine-fold LIKE sites (fact search, gatherer, skills) are ADR-0044's recorded open item — but F-07-01 is a *different*, undocumented breakage at one of those sites.
- Confidence arithmetic is clean where it is reachable: NaN/inf cannot be stored (CHECK constraints + `add_fact` validation; SQLite maps NaN to NULL, PG's BETWEEN CHECK rejects it), `_as_confidence` clamps, decay is derived-only and monotone (property-tested), future timestamps clamp to zero idle. The one real arithmetic defect is the incumbent side of conflict scoring (F-07-03).
- Decay cannot make facts unretrievable-but-undeletable for mutable domains with positive floors (the sweep evicts below-floor rows nightly when the curator runs); it *can* for zero-floor domains (F-07-07), and eviction without the archive writer is quieter than documented (F-07-09).
- True deletion spans relational + vector via t...
