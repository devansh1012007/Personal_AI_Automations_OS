# Agent 08 Audit Summary — Context Builder, Token Budgets & Attention Allocator

**Full report:** `agents/agent-08-context-tokens.md` (42,619 bytes) · **Skill:** `skills/agent-08-context-tokens/SKILL.md`

## Scope
Audit query expansion, slot inference, retrieval scoring, token estimation/ceilings, prioritization, truncation, and the human-attention allocator for correctness and adversarial robustness.

## Assigned primary scope
- src/paa/context/
- src/paa/improve/
- src/paa/improvement/
- tests/context/
- tests/improve/
- tests/improvement/

## Files reviewed (report lists ~36 referenced entries; exact list in full report)

## Findings summary
**Total: 15** — Low: 7, Medium: 4, Nit: 2, High: 1, Roadmap gap: 1

## Key findings
- **F-08-01** — Allocator notify messages are consumed by the task dispatcher, which re-drives or poisons on them
- **F-08-02** — Char-per-token ceiling is estimator-relative; CJK/most non-Latin text is under-measured ~4×, so the "token ceiling" is not a provider token ceiling
- **F-08-03** — `TRIGGER_BACKGROUND_HYDRATION` has no consumer — the middle routing band is advisory-dead
- **F-08-04** — Eviction from the packet is unrecorded; slot resolvers always outrank invariants, so standing safety constraints can be silently crowded out
- **F-08-05** — No provenance or untrusted-content fencing at the packet→prompt seam; the planner prompt labels raw retrieved memory "VERIFIED CONTEXT"
- **F-08-06** — The planner sees at most 40 of the packet's elements, and nothing measures the final dispatched prompt
- **F-08-07** — `ContextCompactor` is dead code in the runtime; oversized facts are dropped, never compacted — and the line-drop stage is silent
- **F-08-08** — Five §15 metric equations have no production callers, and `memory_importance_index` exists twice with different math
- **F-08-09** — The keyword expander turns file-like tokens into required slots that predicates can never satisfy, depressing density in the no-model fallback
- **F-08-10** — Graph candidates use position-synthetic ids and are never deduped across traversal seeds — duplicate context can be packed and paid for twice
- **F-08-11** — `token_cost` bypasses the estimator unchecked — the ceiling invariant is only as good as the caller-supplied count
- **F-08-12** — `Prototype.updated_with` computes a biased incremental mean (re-normalizing at each step contradicts the documented running mean)

## Tests inspected
Read in full or in substantial part (grep of all test names in the three dirs):

| File | LOC | Verdict |
|---|---|---|
| tests/context/test_gatherer.py | 703 | Excellent: property-based ceiling ("never exceeds"), determinism under reordering, floors, dedup, packing efficiency, worker narrative blocklist. No test for eviction recording (F-08-04) or graph dedup (F-08-10). |
| tests/context/test_budget.py | 396 | Excellent: budget invariants as properties, delegation-tree conservation, estimator monotonicity. No CJK/provider-mismatch test (F-08-02); `token_cost` trust untested (F-08-11). |
| tests/context/test_metrics.py | 811 | Excellent: domain guards, monotonicity, bounds, NaN/overflow. Thoroughly tests the dead equations — coverage of dead code (F-08-08). |
| tests/context/test_compactio...

## Conclusions
1. **The core ceiling machinery is genuinely strong.** `TokenBudget` + `_rank_key` + `_pack` deliver the RFC §5 invariant for any input under the estimator's accounting, with a belt-and-braces assert and property tests; packet construction is deterministic (total order with id tiebreak; input-order invariance is tested), and the gatherer/chat both deliberately pin `CharEstimator` for cross-machine replay. Same-query-same-packet holds given the same inputs and clock; the residual nondeterminism sources (LLM ranker, graph traversal order) are injection points, not defaults.
2. **The ceiling is pre-dispatch for the packet, not for the prompt.** Enforcement happens at assembly; the dispatched prompt is a superset (goal + boilerplate, ≤40 of N elements — F-08-06), and under the default estimator "tokens" are chars/4 — a fiction that breaks for CJK (F-08-02) and is unverified against any provider tokenizer.
3. **Duplicate-context control works for the fact substrate** (vector point ids are fact ids, so structured+semantic collapse correctly and hot wins) **but not for graph paths** (F-08-10). Provenance exists only in the chat TUI rail; neither prompt surface marks untrusted memory (F-08-05).
4. **The allocator is wired, replay-safe, and defensively built** (poison nack, full-key idempotency, ledger-before-ack, dead-letter backstop) — but its one external side effect (notify) is miswired into the task dispatch stream (F-08-01), and by ADR-0036's own operator-fed decision it will ne...
