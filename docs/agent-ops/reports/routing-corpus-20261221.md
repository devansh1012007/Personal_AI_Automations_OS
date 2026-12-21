# Routing corpus eval — 50 labelled subtasks (spec §10.4, ADR-0059)

Every case ran through the REAL §5.3 dispatcher (no selection
mock): registry subsets of the shipped rows with additive
honesty-fact overrides, the labelled task and mandate, and an
optional package-trust answer. Labels pin routing correctness,
refusal correctness, and evidence-tier honesty.

**Result: 50/50 cases match their labels.**

## Per-category verdicts

- **budget_gates**: 5/5 match
- **capability_refused**: 5/5 match
- **capability_route**: 5/5 match
- **delegation_shape**: 5/5 match
- **external_honesty**: 5/5 match
- **mediation_demand**: 5/5 match
- **package_trust**: 5/5 match
- **preferred_pin**: 5/5 match
- **scope_mandate**: 5/5 match
- **tier_floor**: 5/5 match

## Evidence-tier honesty

Every one of the assignment outcomes reports the manifest's own
declared tier — the corpus's assign labels are matched by rows
whose tier is a registry fact (T2 internals, T1 externals), never
a tier a task wished for. The tier-floor cases prove the cap: a
T3 demand over a T2/T1 registry refuses rather than promoting any
row, and a T2 demand over a T1-only registry refuses the same way.

Reproduce: `python scripts/routing_corpus_eval.py` (regenerates
this file and its JSON twin; exits non-zero on any mismatch). The
committed test `tests/agents/test_routing_corpus.py` runs the same
corpus in CI.
