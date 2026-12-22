# Usage/cost truth residuals (plan items C4 + D4, plus C7 assessment) — W0-INV-06 — W0-INV-06

ORCH-DIGEST:START
status: DONE
task: W0-INV-06
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-06-usage-truth.md)
commits: none — read-only
tests: pytest tests/models/test_adapter_blocks.py+test_negotiation.py+tests/agents/test_internal_adapter.py -> 83 passed; tests/agents/test_dispatch.py -> 95 passed; tests/agents/test_budget_ledger.py+tests/models/test_usage_surfacing.py+test_usage_counts.py -> 51 passed
needs_followup:
- W2 C4: wire adapter-attested usage into reconcile; structured usage on InvocationResult
- W3 D4: provenance labels (reported/estimated/unavailable) on token+cost fields; wire router TurnUsage -> recorder proxy.record_usage (currently zero production feeders); late/repeated usage-record tests
- C7: DEFER disposition (reasoning in report)
- brief's commit SHAs 44ffe564/12088ee9 do not match repo history (see §Brief discrepancies)
contracts_changed: none (read-only investigation)
ownership_violations: 0
digest_lines: 13
ORCH-DIGEST:END

## Brief discrepancies (verified, not blockers)

- Brief says `git show --stat 44ffe564` (BudgetLedger reserve/enforce) — that SHA does not exist in this checkout: [RAN `git show --stat 44ffe564` -> `fatal: ambiguous argument '44ffe564': unknown revision`]. The BudgetLedger commits actually are `6308d045` (reservation) and `054a1a3c` (enforcement) [RAN `git log --oneline --grep=budget` -> both present].
- Brief says `12088ee9` is the Wave-5 UsageFidelity commit — it is a storage test allowlist commit [RAN `git show --stat 12088ee9` -> tests/storage/test_runtime_sql_matches_schema.py only]. UsageFidelity landed in `59186669` (src/paa/models/negotiation.py) [VERIFIED git show 59186669 -> negotiation.py +1031 lines].
- Content conclusions of the brief are unaffected; only the SHAs were wrong.

## Verification of the claim

COMMS read at start; last line read: `[2026-12-21T13:13:50Z] ORCH -> ALL | DECISION | WAVE-0 ...` (the only line present at start; nothing posted since).

### 1. Usage pipeline end-to-end map (all verified in source)

**Providers -> responses.** Each HTTP provider parses its dialect's usage into `CompletionResponse.prompt_tokens/completion_tokens` (int, default 0): openai_compatible [VERIFIED src/paa/models/openai_compatible_provider.py:177-184], anthropic [VERIFIED src/paa/models/anthropic_provider.py:349-355, and structured path 254-259], gemini [VERIFIED src/paa/models/gemini_provider.py:184-185], ollama [VERIFIED src/paa/models/ollama_provider.py:134-135]. Malformed counts are coerced by per-provider `_as_count` to 0 (bool/NaN/Infinity/strings/negatives -> 0) [VERIFIED all four `_as_count` definitions; openai_compatible_provider.py:279-295, ollama_provider.py:202-218, anthropic_provider.py:401-404, gemini_provider.py:320-323]. Echo provider fabricates deterministic estimates (`prompt_tokens=int(prompt_chars/_CHARS_PER_TOKEN)`) [VERIFIED echo_provider.py:132-133] — an explicitly estimated source with no label.

**Model layer honesty seam (Wave 5).** `ModelProvider.complete_structured_with_usage` returns `StructuredTurn` with `usage: TurnUsage | None` (None = nothing reported across all attempts, cumulative merge over repair attempts) [VERIFIED src/paa/models/base.py:1586-1656, TurnUsage 944-1030]. `TurnUsage.from_response` maps the 0/0 pair to None/None (unknown) [VERIFIED base.py:1013-1030]. The router surfaces the same `StructuredTurn` and feeds its own `ProviderUsage` aggregates from it [VERIFIED src/paa/models/router.py:547-585, 905-918].

**Legacy int path.** `ModelProvider.complete` returns `CompletionResponse` whose token fields are `int = Field(default=0)` [VERIFIED base.py:859-860]; the module docstring calls this "the provider layer's documented under-count" [VERIFIED base.py:953, 1016-1023]. Router aggregate on the plain path: `usage.prompt_tokens += response.prompt_tokens` unconditionally [VERIFIED router.py:900-902] — an unreported call adds a measured-looking 0. `ProviderUsage` [VERIFIED router.py:128-142] has no unreported-call counter. `token_usage()` has NO production consumer (grep: only router.py itself + 2 test files) [RAN `rg '\.token_usage' src` -> no matches; `rg -l token_usage` -> router.py + 2 tests]. The coder path is documented as always-zero: `ModelTurn.tokens` stays 0 because `complete_structured` returns a dict and drops usage [VERIFIED src/paa/coder/model_adapter.py:32-38; AGENTS.md:358-359].

**Agent layer.** `AgentResult.tokens_consumed: int = Field(default=0)` [VERIFIED src/paa/agents/base.py:199] — int shape, no unknown. `Agent.run` charges it into the per-context `TokenBudget` via `ctx.spend` and fails structured on BudgetExceededError [VERIFIED agents/base.py:411-427]. The planner's charge is a character-estimate: `_plan_call_tokens` estimates prompt+plan with `CharEstimator` because `ModelLike.complete_structured` returns one dict and cannot carry usage [VERIFIED src/paa/agents/reasoning.py:671-694] — ESTIMATED tokens enter `AgentResult.tokens_consumed` with no provenance label, indistinguishable from provider-reported. Context agents report `packet.allocated_tokens` [VERIFIED agents/context_agents.py:487,566].

**Dispatch/children (Wave 1).** `BudgetLedger` is a steps ledger (reserve/release/reconcile, idempotent per invocation key, single lock) [VERIFIED src/paa/agents/budget.py:1-353]. `dispatch()` reserves `task.steps_needed` between its gates and slot acquire, released on every post-reserve refusal [VERIFIED src/paa/agents/dispatch.py:1088-1116]; `steps_needed` defaults to 1 ("a dispatch that cannot say what it costs should assume the least it can defend") [VERIFIED dispatch.py:350-373]. Unknown usage (`actual_steps=None`) charges the reservation — the `unknown-usage-charges-the-reservation-v1` rule [VERIFIED budget.py:22-30, 320-333].

**Orchestrator settle.** `mediate_delegation`'s finally reconciles every child — internal AND external alike — with `budget_ledger.reconcile(str(child_ctx.task_id), None)` [VERIFIED src/paa/agents/orchestrator.py:950-958]. This is the single `reconcile` call site in src [RAN `rg 'budget_ledger\.reconcile\(' src` -> 1 match, orchestrator.py:958].

**Child adapters.** Internal adapter attests `usage_note` as a free-text string `tokens_consumed=N latency_ms=M model_used=K` [VERIFIED src/paa/agents/internal_adapter.py:345-352, 318, 329], journaled on terminal rows when present [VERIFIED orchestrator.py:1905-1908]. ACP adapter v1: "usage is unknown (external children report no step counts; the orchestrator reconciles the reservation as the charge)" [VERIFIED acp_adapter.py:43-48]; the ACP client surface carries no usage fields at all [RAN `rg 'usage|token|cost' src/paa/acp` -> no matches]. Command adapter: no usage attestation (same None path).

**Spend enforcement.** `CostEstimator` (recorder/spend.py): floor-over-reported-samples, `unreported_samples` counter, `estimation_active` off at zero prices, bad samples refused loudly [VERIFIED src/paa/recorder/spend.py:1-183]. The recorder proxy owns the ceiling check and rebuilds the estimator from the run summary's spawn-time prices [VERIFIED src/paa/recorder/proxy.py:152-330]. **Critical gap: `record_usage` has zero production callers** — its own docstring says "Nothing in v1 calls this on the production path" [VERIFIED proxy.py:342-358; RAN `rg 'record_usage\(' src` -> only the two definitions + the internal delegation at proxy.py:358]. The router's surfaced TurnUsage never reaches the CostEstimator, so a PAA-enforced cost ceiling can only trip on manually fed samples.

**Enforcement-place honesty.** `SpendAuthority` {paa, provider_side, unavailable} [VERIFIED dispatch.py:252-266]; journaled per ASSIGNED row and every terminal child row [VERIFIED orchestrator.py:926-929, 1894, and `_journaled_spend_enforcement` at 2170-2191: external -> provider_side, internal -> paa]. Routing-side: `UsageFidelity` (descriptor-level, read through the trusted_supports provenance gate) with `spend_enforcement` in {"reported-cost","none"} [VERIFIED src/paa/models/negotiation.py:553-611]; descriptor `usage_fidelity` string constrained to ''/none/reported-cost [VERIFIED negotiation.py:772-784].

### 2. Residual verification (the audit's claims, precisely)

**(a) C4 — unknown usage charges the reservation for external children: TRUE and broader.** Every child — external and internal — settles via `reconcile(key, None)` [VERIFIED orchestrator.py:953-958]. For external children no usage stream exists today (ACP/protocol has none) so None is honest-absent; but even the internal adapter's attested `usage_note` (with real token counts) is never fed into the settle — the reservation is charged wholesale. The budget is in STEPS while the only attested usage is TOKENS — units don't meet anywhere today. [VERIFIED budget.py units: steps; internal_adapter usage_note: tokens.]

**(b) Legacy int shape reads missing usage as zero: TRUE at three layers.** `CompletionResponse` defaults 0/0 [VERIFIED base.py:859-860]; router `ProviderUsage` adds them unconditionally with no unreported counter [VERIFIED router.py:900-902]; `ModelTurn.tokens`/`AgentResult.tokens_consumed` default 0 and the coder path documents "Token counts are reported as zero" [VERIFIED model_adapter.py:32-38; agents/base.py:199; AGENTS.md:358-359]. The structured path is honest (`StructuredTurn.usage=None`) [VERIFIED base.py:1636-1641]. One subtlety: `TurnUsage.from_response` treats a provider that reports one malformed side (prompt garbage->0, completion 50) as a measured 0 on that side — the malformed value is silently folded into a real-looking count [VERIFIED base.py:1013-1030 + _as_count coercion].

**(c) D4 §6.4 remainder: mostly OPEN, with named pieces done.**
- "normalized input/output token and cost fields with source provenance": NOT DONE at the sample level. TurnUsage has reported-vs-unknown (None) but no estimated-vs-reported label; estimated tokens (planner `_plan_call_tokens`, echo provider) enter the same int fields as reported ones [VERIFIED reasoning.py:671-694; echo_provider.py:132-133]. Descriptor-level provenance exists (UsageFidelity) but it labels a PROVIDER's capability, not any individual sample.
- "provider-reported vs estimated vs unavailable labels": only reported-vs-unavailable exists (None), and only on the structured path; estimated is nowhere labelled.
- "separate PAA-enforced and provider-side spend enforcement": DONE (SpendAuthority journaled + UsageFidelity.spend_enforcement) [VERIFIED as above].
- "per-run, per-child and aggregate accounting without double counting": PARTIAL. Per-child: terminal rows (usage_note string). Per-run: router ProviderUsage (tests-only consumer). Aggregate spend: CostEstimator (no production feeder). BudgetLedger: steps, per grant, in-process only, not journaled [VERIFIED budget.py:32-39 "its reservations and charges are not journaled"]. No piece double counts today because their scopes are disjoint, but nothing rolls per-child up to per-run — the roll-up the spec asks for does not exist.
- "reporting of missing usage rather than treating it as zero": DONE on structured path and CostEstimator (`unreported_samples`) [VERIFIED spend.py:105-113, 155-157]; NOT done on the int paths (router aggregate, ModelTurn, AgentResult).
- "tests for malformed, missing, repeated and late usage records": malformed at provider layer (tests/models/test_usage_counts.py, 10 tests) and recorder seam (test_usage_surfacing.py `test_a_bad_sample_is_refused_loudly...`) exist [RAN pytest -> 51 passed across budget_ledger+usage suites]; missing-sample honesty pinned (test_usage_surfacing.py:28-57, 59-99); repeated = reconcile idempotency pinned (test_budget_ledger.py) [RAN pytest -> passed]; LATE has no test and no seam (a usage record arriving after the terminal row/settle has nowhere to land — reconcile is settle-once [VERIFIED budget.py:306-313]).

**(d) C7 — `validate_blocks_for_adapter` reachable only from tests: TRUE, but not a defect in enforcement.** All five adapters call `validate_request_blocks` (7 call sites: echo 114, ollama 113, gemini 156, openai_compatible 150, anthropic 161 and 238) [VERIFIED grep — `rg 'validate_request_blocks\(request' src` -> 7 matches]; `validate_request_blocks` is the adapter-resolving wrapper [VERIFIED adapter_blocks.py:236-251] and `validate_blocks_for_adapter` is the declaration-level primitive it duplicates [VERIFIED adapter_blocks.py:204-233]. The exported primitive's only caller is tests/models/test_adapter_blocks.py:242 (the text-only-validates pin) [RAN `rg validate_blocks_for_adapter src tests` -> 1 src definition + 2 test-file lines]. The refusal semantics ARE production-reachable on every provider; what is test-only is the declaration-level entry point.

## Root cause / design

The root cause across all four residuals is the same: **the honest usage representation (`TurnUsage`/`None`) exists only on the structured-with-usage seam, and every other accounting surface (CompletionResponse ints, ProviderUsage, AgentResult.tokens_consumed, InvocationResult.usage_note string, BudgetLedger steps) is int-shaped or unit-mismatched, so unknown/estimated/reported are indistinguishable anywhere except that one seam — and nothing production-side even consumes that seam into enforcement.**

### Fix designs (for W2/W3 implementers — write-sets NOT owned here)

**(a) C4 — streamed-usage reconciliation for external children.**
1. Make the adapter attestation structured and typed: add `usage: InvocationUsage | None` to `InvocationResult` (frozen dataclass: `prompt_tokens`, `completion_tokens` ints-or-None + `provenance: "reported"|"estimated"|"unavailable"`); keep `usage_note` as the legacy journal rendering, derived from it (additive, journal rows unchanged).
2. Settle semantics stay settle-once: the orchestrator's finally calls `reconcile(key, actual)` with actual = the adapter's attested count (converted to the ledger's unit) when present, `None` otherwise. Unknown still charges the reservation — that rule is right (the bound the child launched under); what changes is that a child that DOES attest no longer settles as unknown.
3. Late usage: a usage record arriving after the terminal row does NOT re-open the settle (reconcile is and must stay idempotent — a re-charge would double count). It is journaled as a new additive event (`SUBAGENT_CHILD_USAGE_LATE` or a `usage_note` correction row) keyed by a fresh discriminator, carrying the provenance label. Repeated late records for one invocation are deduped by content digest or simply journaled each (they are evidence, not charges). Never arriving = today's honest-absent.
4. Idempotency: reservation key = child task id (already); reconcile idempotent (already); the correction row's discriminator includes the usage digest so a redelivery dedupes.
5. Units: the BudgetLedger stays steps (its grant unit); token/cost usage rides the journal (terminal row + correction rows), NOT the steps ledger. Do not bolt tokens onto the steps ledger — that changes the grant semantics.

**(b) Legacy-shape fix without breaking the path.** Do NOT widen `ModelLike.complete_structured` or deprecate `complete()` — AGENTS.md:199-202 pins agents to the narrow dict protocol, and `CompletionResponse` is the wire contract of every provider. Instead:
1. `RouterToolCallingModel` (coder/model_adapter.py:181) switches to `router.complete_structured_with_usage` and sets `ModelTurn.tokens` from `turn.usage` when reported (None stays 0 — unknown must not become a fake number). Document in the module docstring that the under-count rule flips to reported-only.
2. `ProviderUsage` gains `unreported_calls: int` (additive field) incremented when `response.prompt_tokens<=0 and completion_tokens<=0` on the plain path / `structured.usage is None`, so `token_usage()` can say "N calls, M unreported" (the CostEstimator rule stated at the router aggregate).
3. `AgentResult.tokens_consumed` stays int (agents depend on it), but gains a sibling additive `tokens_provenance: "reported"|"estimated"|"unavailable"` (default `"unavailable"` when 0 — never guess); the planner's `_plan_call_tokens` path sets `"estimated"`.
4. Deprecation plan: none needed — the fix is additive at every seam; the docstring at base.py:953/1016 gets updated to point at where honesty now lives.

**(c) Accounting model without double counting.** State the authoritative owner per scope, one each: per-child = the SUBAGENT_CHILD_* terminal row (usage + provenance); per-run model calls = router ProviderUsage (fed exactly once per call in `_invoke` — already single-source); per-run spend = CostEstimator on the recorder proxy (the ONLY spend enforcer). Roll-up rule: per-run journal events roll up per-child rows by replay (the ledger is the roll-up; no second aggregation of the same numbers). Enforce the no-double-count invariant by construction: the router aggregate and the CostEstimator must be fed from the SAME `StructuredTurn.usage` object at the same call site (router._invoke already holds it; the missing piece is a production feeder from router to proxy.record_usage — e.g. the runtime wiring a thin observer that forwards surfaced TurnUsage to the active run's proxy, or the proxy polling a usage queue at `serve()` boundaries; recommend the former — one observer, keyed by correlation id, journaled `usage_reported` rows optional).

**(d) Malformed/late tests (fail-first plan for W3).**
- Late: settle with None, then deliver a late usage record -> charge unchanged (reservation), correction row journaled once, second delivery deduped; revert the journaling -> test fails on missing row.
- Repeated: same usage sample delivered twice to proxy.record_usage -> either refused as duplicate (needs sample id) or additive-with-count; decide and pin (recommend: additive is WRONG for spend (double charge) — dedupe by (correlation, attempt, digest) or refuse re-feed of identical sample; CostEstimator today is additive by design for attempts; the dedup belongs at the feeder, not the estimator).
- Malformed at the child boundary: usage_note/structured usage with negative/bool/NaN -> refused loudly (mirror `_as_count` and CostEstimator.record_usage ValueError).
- Missing: internal adapter with `tokens_consumed=0` -> terminal row carries `unavailable` provenance, never "0 reported".
- Hostile: oversized usage payload on the adapter path -> bounded by the existing `_MAX_*` constants pattern.

**Blast radius for (a)-(d):** src/paa/agents/invocation.py (InvocationResult tail), internal_adapter.py, acp_adapter.py (+command adapter if it gains usage), orchestrator.py:950-958 (single reconcile site), models/router.py (ProviderUsage + feeding), recorder/proxy.py (feeder), coder/model_adapter.py, agents/base.py (AgentResult tail field), plus tests/agents/{test_internal_adapter,test_acp_adapter,test_command_adapter,test_orchestrator,test_budget_ledger}, tests/models/{test_router_*,test_usage_*}, tests/coder. Hotspot warning: orchestrator.py is a single-writer hotspot (00-mission.md "Hotspots") — the W2 implementer must be its one writer that wave.

### C7 assessment — recommended disposition: DEFER

`validate_blocks_for_adapter` exported-but-test-only is honest v1, not a defect:
1. The refusal it performs IS production-reachable — every adapter's `complete` opens with `validate_request_blocks`, which resolves the declaration and runs the identical check [VERIFIED 7 call sites].
2. The declaration-level primitive is the seam a NON-adapter caller needs (the negotiation gate, a specialist runtime holding an `AdapterBlockDeclaration` without an adapter instance); deleting it now would only re-add it later.
3. The audit's own gate for this area is "growth is gated on a real multimodal use case" — until one exists, the v1 text-only declarations make both entry points behaviourally identical (text-only requests validate on every adapter), so reachability is untestable in production terms by construction.
4. Cost of keeping: one exported name + one pin test; cost of removing now: breaking the exported surface (`__all__` at adapter_blocks.py:75) and churn in a frozen-adjacent module for zero behavioural gain.
Recommend DEFER with a note in the gap register; revisit when a multimodal path lands (at which point a real caller decides which entry point survives).

## Changes / findings

No source changes (read-only wave). Report file only. Scoped pytest outcomes (all green, recorded):
- [RAN `pytest tests/models/test_adapter_blocks.py tests/models/test_negotiation.py tests/agents/test_internal_adapter.py` -> 83 passed in 1.34s]
- [RAN `pytest tests/agents/test_dispatch.py` -> 95 passed in 1.21s]
- [RAN `pytest tests/agents/test_budget_ledger.py tests/models/test_usage_surfacing.py tests/models/test_usage_counts.py` -> 51 passed in 1.75s]

Grep evidence with counts (rg):
- `budget_ledger\.reconcile\(` in src -> 1 match (orchestrator.py:958) — the only settle site.
- `record_usage` in src -> 5 lines total: spend.py (def + internal call), proxy.py (def + internal call) — zero external production callers.
- `validate_request_blocks\(request` in src -> 7 matches (5 providers).
- `validate_blocks_for_adapter` in src+tests -> src: 1 definition (adapter_blocks.py:204); tests: 1 usage file (test_adapter_blocks.py, 2 textual occurrences).
- `token_usage` -> router.py + 2 test files; no production consumer.
- `tokens_consumed` in src -> 72 lines (int-shaped accounting spread).
- `TurnUsage` referenced in 6 src files (base, negotiation, anthropic, proxy, spend, models/__init__).

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- **Source**: every usage number must carry a birthplace — provider-reported, PAA-estimated, or unavailable — currently only reported/unavailable exists on one seam; the design adds provenance at the sample level and forbids fabricated zeros.
- **Load (100x, concurrency, partial failure)**: BudgetLedger is lock-guarded and idempotent per key [VERIFIED budget.py:141, 197-260]; reconcile settle-once makes late/malformed arrivals non-recharging. CostEstimator is pure arithmetic (no I/O) [VERIFIED spend.py:19-22]. The missing production feeder means ceilings cannot trip under load today — the fix's reversal test is exactly that: feed reported usage through the wired path and assert `policy_denied/resolution=denied_cost_ceiling` fires.
- **Hostile input**: malformed counts already coerced at providers (NaN/bool/garbage -> 0) and refused at the estimator; the residual hostile gap is the child-terminal boundary (usage_note string is free-text — the structured `usage` field fixes parsing without regex-over-string hacks).
- **Operability**: spend facts are journaled (`proxy_closed` honesty block, `spend_enforcement` per row); rollback = additive-only payloads; no data migration needed since all new fields default to absent/None.
- **Reversal**: which test fails if each fix is reverted? (a) C4: "adapter that attests usage settles with actual, not the reservation" fails; (b) legacy: "ModelTurn.tokens is nonzero when provider reported" fails; (c) accounting: "router-reported usage reaches the estimator and trips the ceiling" fails; (d) late-usage: "late record journals a correction row and does not recharge" fails.

## Out-of-scope findings (for COMMS/orchestrator)

- FINDING: the recorder proxy's cost ceiling is dead code in production — `record_usage` has no production caller, so a configured `cost_ceiling_usd` can never trip on real model usage [VERIFIED proxy.py:342-358 docstring admits it]. This is the single most load-bearing gap behind D4's "without double counting" bullet and should be W3's first wiring decision.
- FINDING: `Router.token_usage()` (per-provider accounting) is consumed only by tests — not surfaced by `describe()` or any metrics path [VERIFIED router.py:293-301; grep no consumers].
- FINDING: brief's commit SHAs for Wave-1/Wave-5 are wrong (see Brief discrepancies) — other briefs citing them should re-verify.
- NOTE: `AgentResult.tokens_consumed` default-0 + planner's estimated charges mean `AgentContext.tokens_spent` mixes estimated and reported with no label [VERIFIED reasoning.py:671-694] — feeds the D4 provenance work.
