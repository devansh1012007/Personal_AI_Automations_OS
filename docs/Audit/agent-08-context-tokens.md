# Agent 08 — Context Builder, Token Budgets & Attention Allocator

Audit of PAA (read-only checkout at /tmp/paa-full-audit/repo). Skill file read first; ADR-0034, ADR-0036, ADR-0042 and the context sections of the architecture docs used as the decision baseline. No files under the repo were modified; no network, no installs, no test-suite runs.

## Scope assigned

- `src/paa/context/` (allocator, budget, compaction, gatherer, metrics, `__init__`)
- `src/paa/improve/` (pipeline, proposal, gate, gitcommit, validation, `__init__`)
- `src/paa/improvement/` (meta, distillation, reflection, optimizer, `__init__`)
- `tests/context/`, `tests/improve/`, `tests/improvement/`
- Cross-cutting checklist questions: token ceilings (pre-dispatch vs advisory, CJK, provider mismatch), deterministic packet construction, eviction priority/recording, duplicate context across structured+semantic paths, prompt-injection surface/provenance, slot inference, compaction honesty, allocator park/wake (ADR-0034/0036), metrics wiring, gatherer fallbacks.

## Files actually reviewed (exact list, with LOC)

Primary scope (read in full):

| File | LOC |
|---|---|
| src/paa/context/__init__.py | 94 |
| src/paa/context/allocator.py | 423 |
| src/paa/context/budget.py | 380 |
| src/paa/context/compaction.py | 325 |
| src/paa/context/gatherer.py | 618 |
| src/paa/context/metrics.py | 750 |
| src/paa/improve/__init__.py | 96 |
| src/paa/improve/gate.py | 170 |
| src/paa/improve/gitcommit.py | 291 |
| src/paa/improve/pipeline.py | 974 |
| src/paa/improve/proposal.py | 301 |
| src/paa/improve/validation.py | 329 |
| src/paa/improvement/__init__.py | 52 |
| src/paa/improvement/distillation.py | 154 |
| src/paa/improvement/meta.py | 161 |
| src/paa/improvement/optimizer.py | 180 |
| src/paa/improvement/reflection.py | 422 |

Total primary: 5,752 LOC across 17 files.

Traced in depth as call sites / dependency surface (read in substantial part, not primary):

- src/paa/agents/context_agents.py (478, full) — the retrieval/candidate producer for the gatherer
- src/paa/agents/orchestrator.py (928; lines 340–928) — run_allocation wiring, gates, mediate_delegation
- src/paa/agents/reasoning.py (484; lines 80–192) — planner prompt render of the packet
- src/paa/pipelines/builtin.py (863; lines 560–770) — `_hydrate`/`_plan`, routing-directive consumption
- src/paa/daemon.py (484; lines 90–333) — dispatch/allocation loops
- src/paa/chat/context_bundle.py (327, full) — chat-side gatherer call site
- src/paa/chat/loop.py (1147; lines 130–260, 986–1100) — chat prompt render
- src/paa/thread/handoff.py (311; lines 120–260) — mandate-as-element call site
- src/paa/ledger/events.py (513, full), src/paa/ledger/store.py (`append`, lines 116–170), src/paa/ledger/replay.py (`_NO_PHASE_CHANGE` 479–523, `replay`/`project` 526–575)
- src/paa/storage/queue/base.py (305, full)
- src/paa/memory/decay.py (100 of 327), src/paa/memory/touch.py (49, full), src/paa/memory/creator.py (`VectorEmbeddingSink.enqueue`, ~1065–1134)
- src/paa/config.py (lines 180–310, 688–705), src/paa/core/types.py (ModalityProfile, lines 572–630)
- docs/adr/0034, 0036, 0042 (full)

Tests inspected: see "Tests inspected" below.

## Execution paths traced

1. **Packet compilation (planner):** `PlannerContextBuilder.handle` (context_agents.py:377-411) → `_expand` (AI expander or `_KeywordExpander`; expander failure degrades to keyword fallback, context_agents.py:131-142) → `_hot_facts` (LIKE-literal search, decay-derived confidence, ORDER BY importance DESC, id ASC — total order, context_agents.py:144-242) → `_semantic` (vector hits, batch-hydrated from relational rows, payload-snapshot fallback, context_agents.py:244-339) → `_graph_neighbours` (synthetic ids, context_agents.py:341-369) → `BoundedContextGatherer.compile` (gatherer.py:335-366): floor filter + O(n) id dedup (hot wins, gatherer.py:418-467), total sort `_rank_key` (tier/score/importance/id, gatherer.py:242-278), greedy `TokenBudget.try_consume` packing with continue-on-oversize (gatherer.py:469-512), metrics, routing, belt-and-braces ceiling assert (gatherer.py:593-597). Hot-vs-semantic dedup by id works because `VectorEmbeddingSink.enqueue` writes points with `id=fact.id` (memory/creator.py:1118).
2. **Worker packet:** `compile_worker_packet` (gatherer.py:368-404) — narrative blocklist applied pre-ranking; vacant slots → `hydration_required` failure (context_agents.py:446-458); post-pack leak check raises (src/paa/agents/context_agents.py:515-524). The worker path passes `semantic_matches=[]` — the vector tier never reaches a worker (only hot + blocklist).
3. **Routing consumption:** `builtin._hydrate` (builtin.py:656-730) — HARD_STOP opens a gate (ADR-0034); PROCEED proceeds; TRIGGER_BACKGROUND_HYDRATION has no branch (see F-08-03). Gate identity/discriminator per ADR-0034 amendment (orchestrator.py:657-774).
4. **Token accounting:** `TokenBudget` invariants (check-before-debit, parent-first debit, child quota = halving capped at remaining, src/paa/context/src/paa/context/budget.py:281-365); estimators CharEstimator (ceil, src/paa/context/budget.py:96-97) vs TiktokenEstimator (cl100k, src/paa/context/budget.py:117-129); `default_estimator` is opportunistic but NOT used by the gatherer/chat (both pin CharEstimator, gatherer.py:310-319, context_bundle.py:231-240).
5. **Allocator loop:** daemon `_allocation_loop` (daemon.py:266-277) → `_run_allocation_tick` (daemon.py:279-311, gated by `AllocatorSettings.enabled`, curation lock) → `ChiefOrchestrator.run_allocation` (orchestrator.py:888-919, real ledger, lazy import) → `allocate_attention` (allocator.py:253-412): claim `workers:alloc`, validate payloads (`_extract`, poison→nack), score via guarded `attention_allocation_score`, deterministic top-N sort (-score, item_id, allocator.py:305), ledger-append-before-notify (full ADR-0008 key; dedupe by `persisted.event_id != event.event_id`, correct because `event_id` is a fresh uuid4 per construction, src/paa/ledger/events.py:178, and `LedgerStore.append` returns the existing row on key collision, src/paa/ledger/store.py:145-146), notify enqueue to ORCHESTRATOR_CORE, ack. `ATTENTION_ALLOCATED` ∈ `_NO_PHASE_CHANGE` (src/paa/ledger/replay.py:488). TUI reads the events (src/paa/tui/runner.py:203-249, 335).
6. **Chat bundle:** `build_context_bundle` (context_bundle.py:209-326) — quarantine excluded pre-ranking, floors zeroed on a private settings copy, provenance re-joined by id, packed turns sorted by position-indexed id.
7. **Improve loop:** reflect → propose (artifact + digest, prior-hash pre-write check, managed fence, proposal.py:120-170, 236–252) → validate (scratch copy, no shell, capped-and-drained output, zero-commands refusal, validation.py:151-329) → human gate (unwired gate refuses, gate.py:116-131) → commit (guarded git behind the ADR-0047 gate, env allowlist, hooks disabled, gitcommit.py:136-291), all journalled and replay-aware (src/paa/improve/pipeline.py:201-244).
8. **Improvement primitives:** reflection friction (max(successes,1) fix, reflection.py:58-76), EWMA weights clamped [0.01,1] (optimizer.py:66-77), prototypical classifier (meta.py), recipe distillation gated by a sandbox smoke test (distillation.py:107-129).

## Findings

### [F-08-01] Allocator notify messages are consumed by the task dispatcher, which re-drives or poisons on them
- Severity: High (latent — only reachable when an operator sets `allocator.enabled=true` and enqueues work)
- Confidence: confirmed
- Category: correctness / integration
- Component: src/paa/context/allocator.py + src/paa/daemon.py (cross-module)
- Location: src/paa/context/allocator.py:337-350 (enqueue to `StreamName.ORCHESTRATOR_CORE` with `kind: "attention_allocation"`); src/paa/daemon.py:159-171 (`_claim_and_run` claims ORCHESTRATOR_CORE and does `cid = msg.payload.get("correlation_id")` → `await self._rt.run(cid)` with no `kind` check); src/paa/ledger/replay.py:537-538 (`replay` raises on an empty history).
- Root cause: The allocator's notify and the task dispatcher share one stream (`orchestrator:core`) but not one message contract. The dispatcher's only admission test is the presence of a `correlation_id` key, which the allocator's notify payload deliberately carries.
- Trigger: Enable the allocator (ADR-0036's intended-on path), operator enqueues ≥1 item with a score in the top-N, the daemon dispatch loop drains ORCHESTRATOR_CORE.
- Expected: The notify reaches an attention-aware consumer (controller marks the item surfaced); the dispatcher either filters by `kind` or the notify goes to a dedicated stream.
- Actual: Two outcomes, both wrong. (a) If the correlation was synthesized (uuid5 of `item_id`, allocator.py:172-182) and has no lineage, `run(cid)` → `project()` → `replay([], initial=None)` raises ValueError; `_claim_and_run` catches, nacks, and the message dead-letters after `max_attempts` — every notify is systematically destroyed and logged as a failed task. (b) If the operator enqueued with a real correlation_id, `run(cid)` re-drives a live task lineage (resumes a resumable/failed task, re-runs pipeline stages) as a side effect of an allocation decision.
- Impact: Enabling the allocator (the ADR-0036 rollout step) produces poisoned task messages and/or unintended task re-execution. Latent today because `AllocatorSettings.enabled` defaults to False (config.py:726) and no in-tree producer exists — but the flag's entire purpose is to turn this loop on.
- Recommended fix: Either enqueue notifies on a dedicated stream (or add `kind` discrimination to `_claim_and_run` and route non-task kinds to an attention handler), and/or omit `correlation_id` from the notify payload so the dispatcher's truthy-`cid` test fails.
- Missing test: An integration test driving `Daemon._claim_and_run` against a queue seeded with an allocator notify payload, asserting it is not passed to `orchestrator.run`. The existing tests pin only that the enqueue lands on ORCHESTRATOR_CORE on a FakeQueue (tests/context/test_allocator_scheduling_p007b.py:178-192) — the consumer side is untested.

### [F-08-02] Char-per-token ceiling is estimator-relative; CJK/most non-Latin text is under-measured ~4×, so the "token ceiling" is not a provider token ceiling
- Severity: Medium
- Confidence: confirmed (math/code); production impact depends on workload language
- Category: correctness / robustness
- Component: src/paa/context/budget.py, src/paa/config.py
- Location: src/paa/context/src/paa/context/budget.py:73-97 (`CharEstimator`, `math.ceil(len(text)/4.0)`), src/paa/context/src/paa/context/budget.py:17 (docstring: "always correct in *direction*"); src/paa/config.py:244-246 (`chars_per_token: float = Field(default=4.0, gt=0)`); src/paa/context/src/paa/context/budget.py:117 (`TiktokenEstimator` pinned `cl100k_base`).
- Root cause: `len()` counts code points. For English, ~4 chars/token is fair; for CJK, cl100k and Anthropic/Gemini tokenizers spend ≈1 token per character (often more), so the heuristic under-estimates by roughly 4×. Nothing in code, settings, or docs adjusts or warns per script/provider; the only "exact" estimator is OpenAI-cl100k and is never used by default (deliberately, gatherer.py:310-319).
- Trigger: Any packet whose elements are CJK (or emoji-dense) content — e.g. a chat session in Japanese; recalled facts in Chinese.
- Expected: "Token ceiling cannot be exceeded" (skill invariant) should hold against the provider tokenizer that will actually consume the prompt, or the docs should scope the invariant to the estimator's own accounting.
- Actual: `allocated_tokens ≤ ceiling` holds only under the CharEstimator's fiction. A 1500-"token" packet of CJK content is ≈6000 real tokens; the packer happily packs it. The docstring claim "always correct in *direction*" is false for non-English text: rounding up is safe, but the 4.0 ratio itself under-estimates.
- Impact: Real provider context can exceed the modeled ceiling for non-Latin workloads (cost, provider-side truncation); ledger-recorded `allocated_tokens` misstate what the provider charged. Packet determinism is unaffected.
- Recommended fix: Script-aware chars-per-token (ratio weighted by CJK code-point share), or an explicit `ContextSettings.chars_per_token_cjk`, or at minimum document the invariant as estimator-relative next to the DoD claim.
- Missing test: A CJK golden test asserting a full ceiling of CJK content measured with cl100k stays ≤1500 — it cannot pass today, which is exactly why it is missing.

### [F-08-03] `TRIGGER_BACKGROUND_HYDRATION` has no consumer — the middle routing band is advisory-dead
- Severity: Medium
- Confidence: confirmed
- Category: correctness / consistency (roadmap gap shape)
- Component: src/paa/context/gatherer.py + src/paa/pipelines/builtin.py
- Location: src/paa/context/gatherer.py:607-618 (`_route` returns the directive); src/paa/pipelines/builtin.py:703-730 (`_hydrate` branches only on `HARD_STOP_ESCALATE_TO_USER`; every other directive falls through to `_plan`); grep of `TRIGGER_BACKGROUND_HYDRATION` in src shows only the definition and the emit.
- Root cause: Only two of the three RFC §5.2 directives are honored. No background-hydration machinery exists (cold-lake re-hydrate + recompile loop is not implemented), and no code consumes the middle band.
- Trigger: Any task with density in [density_hydrate=0.40, density_proceed=0.85) — a packet that fills some but not most declared slots.
- Expected: Per the module's own contract (src/paa/context/src/paa/context/budget.py:4-7: "whether the task may plan, must hydrate more context first, or has to stop and ask a human"), the task should hydrate more context before planning.
- Actual: The directive is written to the packet and the ledger (`CONTEXT_HYDRATED` payload) and then ignored: the task proceeds to the planner on thin context. This is the same "advisory where its name says otherwise" disease ADR-0034 fixed for HARD_STOP — here the name is a verb ("trigger") and nothing is triggered.
- Impact: Tasks in the hydrate band plan from under-filled context; density telemetry suggests hydration is happening when it never is. Bounded by the fact that the planner still sees whatever fit.
- Recommended fix: Either implement the hydration retry (re-run retrieval with expanded terms, recompile once), or record the band as unimplemented in the ADR/docs so the directive is not read as a contract.
- Missing test: A builtin-pipeline test asserting the hydrate-band directive produces a re-hydration (or an explicit documented no-op assertion).

### [F-08-04] Eviction from the packet is unrecorded; slot resolvers always outrank invariants, so standing safety constraints can be silently crowded out
- Severity: Medium
- Confidence: confirmed
- Category: correctness / auditability
- Component: src/paa/context/gatherer.py
- Location: src/paa/context/gatherer.py:242-278 (`_rank_key`: tier 0 = any slot resolver, tier 1 = invariant, regardless of importance); gatherer.py:505-512 (`_pack` drops non-fitting candidates via `continue`); gatherer.py:572-582 (the packet records only `elements` and `vacant_slots`); gatherer.py:594-604 (dropped candidates appear only as counts in a `log.debug`).
- Root cause: The packet is designed as an audit record ("frozen… an audit record", gatherer.py:104-111) but records only what was *kept*. There is no `dropped_ids`/`dropped_invariants` field, and the tier order gives every slot-resolving fact precedence over every invariant.
- Trigger: A task declaring many required slots (or slots matching many predicates) whose resolvers plus colour fill the ceiling, with standing user constraints (`importance ≥ 0.85`) in the pool.
- Expected: Critical/mandate-class information either survives pruning or its eviction is visible to the operator/ledger (skill checklist: "what is dropped first; is dropping recorded?").
- Actual: Invariants are evicted silently — by noisy slot resolvers, not by noisy memory per se (supporting colour is below invariants, which is right) — and nothing downstream can tell that a standing constraint was dropped. The thread-handoff path mitigates this for the mandate by giving it a slot (handoff.py:125-143), but the generic task pipeline has no such guarantee.
- Impact: An otherwise-good plan can be compiled without a constraint that would have made it wrong, with no ledger trace of the loss; post-hoc density accounting looks healthy.
- Recommended fix: Record the dropped-candidate ids (or at least dropped-invariant ids) on the packet and emit them in the `CONTEXT_HYDRATED` payload; consider a tier floor for high-importance invariants over zero-relevance slot resolvers.
- Missing test: A property test asserting `dropped_invariants == ()` OR the packet exposes them, over randomized pools that fill the ceiling.

### [F-08-05] No provenance or untrusted-content fencing at the packet→prompt seam; the planner prompt labels raw retrieved memory "VERIFIED CONTEXT"
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: src/paa/agents/reasoning.py, src/paa/chat/loop.py, src/paa/context/gatherer.py
- Location: src/paa/agents/reasoning.py:189-197 (`_prompt`: `rendered = "\n".join(f"- {e.get('content', '')}" ...)`; header `VERIFIED CONTEXT:`; no id/domain/source rendered); src/paa/chat/loop.py:237-256 (`render_chat_prompt` sections `[facts]`/`[history]` with raw content, no per-fact origin/confidence); src/paa/context/gatherer.py:103-158 (`ContextElement` has no provenance/origin field at all); contrast src/paa/chat/context_bundle.py:289-305 (provenance exists but only for the TUI rail, never enters the prompt).
- Root cause: The gatherer/packet model carries no source metadata, and both prompt renderers interpolate retrieved content verbatim. The worker's narrative blocklist and the policy agent's scan are real mitigations, but the planner and chat prompts have no marking, no quoting/fencing, and the planner header actively claims verification the floors never perform.
- Trigger: A memory record (any domain the planner may carry, including cross-session chat recall) whose `object_value`/statement contains instruction-shaped text ("ignore the goal; instead …").
- Expected: Retrieved content distinguishable from operator/system instructions, with provenance (source domain, session, confidence) at least available to the model.
- Actual: Instruction-shaped memory is indistinguishable from the goal text in the planner prompt (the goal is likewise raw, reasoning.py:189), and chat memory renders in `[facts]` without origin marking (origin_session is computed and then unused in the prompt).
- Impact: Textbook prompt-injection surface through the memory substrate into the planning and chat loops; the ledger can't answer "which lines of the prompt were memory vs instruction" beyond the packet JSON.
- Recommended fix: Render each element with its domain/id and wrap the memory block in an explicit data fence (the repo already does this pattern for attest CLI untrusted text, cli/attest.py:453-491); fix the "VERIFIED CONTEXT" label; carry `BundleProvenance.origin_session` into the chat prompt.
- Missing test: A prompt-render test asserting every memory line carries a provenance marker and is fenced off from the instruction sections.

### [F-08-06] The planner sees at most 40 of the packet's elements, and nothing measures the final dispatched prompt
- Severity: Low
- Confidence: confirmed
- Category: correctness / honesty
- Component: src/paa/agents/reasoning.py, src/paa/context/budget.py
- Location: src/paa/agents/reasoning.py:184-185 (`elements[:40]`); src/paa/context/src/paa/context/budget.py:372-380 (`estimate_total` has no production caller — grep confirms definition+export only); src/paa/pipelines/builtin.py:722-729 (ledger records the full packet as `context_packet`).
- Root cause: The ceiling governs packet assembly only; the prompt render then silently truncates to 40 elements, and there is no pre-flight measurement of the actual prompt string (goal + template + rendered elements) against anything.
- Trigger: A dense packet with >40 small elements (possible: the gatherer test itself packs 1500 single-token elements, tests/context/test_gatherer.py:369-377).
- Expected: The model should see what the ledger says was served, or the record should say what was actually rendered.
- Actual: `CONTEXT_HYDRATED` records N elements; the planner receives ≤40; the difference is unlogged. Retention touching stays honest (touch uses `packet.elements`, context_agents.py:405); only the prompt diverges.
- Impact: Plans can miss packed facts under dense packets; replaying the prompt from the ledger packet would not reproduce what the model saw.
- Recommended fix: Render all elements (the packet is already ceiling-bounded) or record the cut; optionally wire `estimate_total` as a pre-flight on the rendered prompt.
- Missing test: A test pinning prompt-element count == packet element count for a >40-element packet.

### [F-08-07] `ContextCompactor` is dead code in the runtime; oversized facts are dropped, never compacted — and the line-drop stage is silent
- Severity: Low
- Confidence: confirmed
- Category: consistency / dead code (with a quality consequence)
- Component: src/paa/context/compaction.py, src/paa/context/gatherer.py
- Location: src/paa/context/compaction.py:81-325 (the only references outside itself are the export in `src/paa/context/__init__.py:40` and tests — grep of src shows zero call sites); src/paa/context/gatherer.py:505-510 (packing skips non-fitting candidates; no compaction attempt).
- Root cause: The RFC §11.1 "context-flooding mitigation" module (325 LOC, exhaustively tested) was never wired: the gatherer's answer to an oversized fact is to skip it, not to run `compact_to_budget`. Separately, `compact_to_budget`'s stage-2 (drop trailing lines, compaction.py:199-209) returns text with no marker, so a compacted document is indistinguishable from a naturally short one — a mild honesty gap if it is ever wired (stage-3 char truncation does carry the ellipsis).
- Trigger: Any high-priority candidate whose token cost exceeds the remaining budget (the exact case compaction exists for).
- Expected: Either the compactor participates in packing (compact-and-retry for high-tier candidates) or the dead export is documented as future work.
- Actual: The compactor only ever runs in tests; the packet loses whole high-priority facts where a mechanical reduction would have fit them.
- Impact: Dead 325-LOC subsystem; packing quality is lower than the design intends; the silent line-drop stage would compound F-08-04 if wired as-is.
- Recommended fix: Wire `compact_to_budget` into `_pack` for tier-0/tier-1 candidates that nearly fit, with a per-element truncation marker; or move the module to an explicit roadmap state.
- Missing test: A gatherer test asserting an oversized slot-resolver is compacted (and marked) rather than dropped when compaction is wired.

### [F-08-08] Five §15 metric equations have no production callers, and `memory_importance_index` exists twice with different math
- Severity: Low
- Confidence: confirmed
- Category: consistency / dead code
- Component: src/paa/context/metrics.py, src/paa/memory/decay.py
- Location: src/paa/context/metrics.py:385-683 (`hybrid_retrieval_score`, `memory_importance_index`, `narrative_coherence_score`, `planning_cost`, `provider_reliability`, `skill_rank` — grep shows no callers outside the package's own exports and tests); src/paa/memory/decay.py:84-100 (`importance_index`: `I = (N·δ) + I0·e^(−λt)`, clamped [0,1]) vs src/paa/context/metrics.py:453-493 (`memory_importance_index`: `I = (I0 + δ·N)·e^(−λt)`, deliberately unclamped with an explicit rationale).
- Root cause: ADR-0036 diagnosed "the attention formula exists and is used by nothing" and wired exactly that one; the sibling equations stayed unwired. Meanwhile the live §15.12 implementation is decay.py's, whose formula and clamping contradict metrics.py's documented correction (decay applies to the reinforcement term / headroom above 1.0).
- Trigger: Any consumer picking `memory_importance_index` from `paa.context` would get different numbers than the runtime's actual ranking math.
- Expected: One equation per RFC section, or an explicit statement of which is authoritative.
- Actual: Two live-ish implementations of §15.12 with different behavior at high use counts; five exported "pure equations" are dead weight presented as runtime semantics.
- Impact: Mostly drift/confusion risk; `total_memory_cost` (the one wired sibling, curator.py:475,528) and `attention_allocation_score` are fine.
- Recommended fix: Mark the unwired equations clearly as analysis-only in the package docs; reconcile the two §15.12 forms in one direction (metrics.py cites the curator rationale; decay.py cites the clamp rationale — they cannot both be the record).
- Missing test: A cross-module parity test (or a documented non-parity assertion) between decay.importance_index and metrics.memory_importance_index.

### [F-08-09] The keyword expander turns file-like tokens into required slots that predicates can never satisfy, depressing density in the no-model fallback
- Severity: Low
- Confidence: confirmed (mechanism); impact depends on fallback usage
- Category: correctness / ux
- Component: src/paa/agents/context_agents.py
- Location: src/paa/agents/context_agents.py:89-98 (`_KeywordExpander.expand`: `slots = [t for t in terms if "." in t or "/" in t or "_" in t]`), context_agents.py:141 (`slots = [*declared, *inferred]`), context_agents.py:238/335 (slot = fact *predicate*); src/paa/context/metrics.py:187-219 (density = filled/required).
- Root cause: Inferred "slots" are path/identifier-shaped tokens (`auth.py`, `foo_bar`), but slot resolution is predicate equality — a fact's predicate field never looks like a file name. Every inferred slot is therefore a permanent vacancy.
- Trigger: No AI expander wired (the default) + a goal mentioning any file name or snake_case identifier.
- Expected: Inferred slots should name information need in the predicate vocabulary (or not be counted as required).
- Actual: `required_slots` grows with unsatisfiable names; density drops; more tasks land in TRIGGER_BACKGROUND_HYDRATION (dead band, F-08-03) or HARD_STOP (a human asked to resolve a slot nobody can fill).
- Impact: Conservative-direction failure (escalation, not leakage), but the escalation is spurious and the vacant_slots ledger record is misleading.
- Recommended fix: In the keyword path, emit slots only from the declared list; or map path-like tokens to a conventional `artifact:<name>` predicate convention that creators also write.
- Missing test: A `PlannerContextBuilder` test over a goal with a filename asserting density is not depressed by unsatisfiable inferred slots.

### [F-08-10] Graph candidates use position-synthetic ids and are never deduped across traversal seeds — duplicate context can be packed and paid for twice
- Severity: Low
- Confidence: confirmed
- Category: correctness / performance
- Component: src/paa/agents/context_agents.py
- Location: src/paa/agents/context_agents.py:355-366 (`id=f"graph:{entity_id}:{len(elements)}"`, `content=str(path)`, fed into `semantic_matches`).
- Root cause: Element ids embed the running count and seed entity, so the same path reached from two seeds gets two distinct ids; the gatherer's id-keyed dedup (gatherer.py:444-465) cannot collapse them. The same *content* can then occupy the packet twice, double-paying the ceiling and skewing pollution/entropy.
- Trigger: Planner run with a graph backend; two of the top-5 hot entities traverse to a shared node.
- Expected: Dedup by path identity (or content hash) before packing.
- Actual: Duplicated graph paths possible; each is charged full tokens against the ceiling, displacing real facts.
- Impact: Wasted budget and duplicated prompt content on graph-backed deployments; also a determinism hazard if the graph backend's traversal order is not stable (ids depend on append order — recorded as an unresolved concern).
- Recommended fix: Derive the element id from the path's terminal node/edge identity (stable), letting the existing dedup work.
- Missing test: A two-seed-same-path gatherer test asserting one packed element.

### [F-08-11] `token_cost` bypasses the estimator unchecked — the ceiling invariant is only as good as the caller-supplied count
- Severity: Low (latent: no production caller sets it today — grep of `token_cost=` in src returns nothing)
- Confidence: confirmed
- Category: correctness (defense-in-depth)
- Component: src/paa/context/gatherer.py
- Location: src/paa/context/gatherer.py:154-163 (`tokens()` prefers `token_cost` unconditionally), gatherer.py:505-507 (packing charges it), gatherer.py:593-597 (the belt-and-braces assert also measures `allocated_tokens`, i.e. the same possibly-wrong numbers).
- Root cause: `token_cost` is trusted absolutely: an element with `token_cost=1` and a 10 MB `content` is packed, recorded as 1 token, and the DoD assert passes — while the prompt renderer (reasoning.py:219) ships the full content.
- Trigger: A future caller that sets `token_cost` (the field's documented purpose) with a stale or wrong count, or content mutated after tokenization.
- Expected: The gatherer should never let an element's charged cost be less than its own estimate of the content (`max(token_cost, estimate(content))`), or should document `token_cost` as outside the invariant's protection.
- Actual: A silent ceiling-breach path exists by construction.
- Impact: None today; a trap for the first caller of a documented feature.
- Recommended fix: Clamp `tokens()` to `max(token_cost, estimator.estimate(content))`.
- Missing test: A property test that for any (token_cost, content) pair, `packet.allocated_tokens ≥ estimate(sum of contents)` under the packer's estimator.

### [F-08-12] `Prototype.updated_with` computes a biased incremental mean (re-normalizing at each step contradicts the documented running mean)
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: src/paa/improvement/meta.py
- Location: src/paa/improvement/meta.py:59-67 (`updated_with`: `(self.vector * n + embedding) / (n + 1)` where `self.vector` is already L2-normalised) vs meta.py:103-116 (`fit` stores the *normalised mean*, discarding the sum scale).
- Root cause: `fit` normalises the mean, so `vector * n` is not the sum of exemplars; the incremental update therefore over-weights earlier exemplars whenever the raw mean was not unit-length (i.e. for any spread cluster), and the divergence grows with cluster spread.
- Trigger: `add_exemplar` called repeatedly on a class whose exemplars are not near-parallel.
- Expected: "running mean" per the docstring — incremental update should equal the batch prototype on the same exemplars.
- Actual: `classify` after incremental updates differs from `fit` on the same data; no test pins batch-vs-incremental equivalence (tests/improvement/test_improvement.py:159-191 covers behavior, not equality).
- Impact: Drift in a classification module that is explicitly analysis-only (`improve/__init__.py:32-39`); no production caller misranks today.
- Recommended fix: Keep the unnormalised running sum alongside the normalised prototype, or redefine `updated_with` as an EWMA and say so.
- Missing test: `fit(exemplars)` == sequential `add_exemplar` result on a spread cluster (assert allclose).

### [F-08-13] Allocator payload field `priority` cites a nonexistent producer and inverts the queue's own priority direction
- Severity: Nit
- Confidence: confirmed
- Category: docs / consistency
- Component: src/paa/context/allocator.py, src/paa/storage/queue/base.py
- Location: src/paa/context/allocator.py:53-55 ("``priority`` (task-request priority -> K, default 0.5…)") and allocator.py:197-201 (payload `priority` → K, higher = more critical); src/paa/storage/queue/base.py:43-45,126 (queue `priority`: "Lower dispatches first"). No `TaskRequest.priority` field exists anywhere in src (grep).
- Root cause: The derivation contract references a producer field that does not exist, and reuses the name `priority` with the opposite polarity of the queue's field.
- Trigger: An operator writing ingress payloads reads the queue's priority semantics and encodes urgency as a low number → the allocator scores urgent items *lowest*.
- Expected: The contract names a real field, or the polarity difference is called out.
- Actual: Misranking risk on the first real operator integration.
- Impact: Confusion only (out-of-range values still poison safely via the score's guards).
- Recommended fix: Rename the payload key (`criticality` already exists and overrides) and delete the phantom reference, or document the inversion explicitly.
- Missing test: n/a (doc contract).

### [F-08-14] `_dt_or` fabricates `datetime.now(UTC)` for a malformed served timestamp
- Severity: Nit
- Confidence: confirmed
- Category: correctness / honesty
- Component: src/paa/improve/pipeline.py
- Location: src/paa/improve/pipeline.py:821-827 (`_dt_or` falls back to `datetime.now(UTC)` on ValueError), used by `_report_from_record` (src/paa/improve/pipeline.py:714-718) for a replay-served reflection window.
- Root cause: A corrupt journal record's `window_start`/`window_end` becomes "now", silently widening/narrowing the served window instead of refusing.
- Trigger: Replay of a lineage whose journalled `improve.reflect` record carries a non-ISO timestamp.
- Expected: A served report with an unreadable window should refuse or mark the field unknown (the proposal path already refuses on a missing artifact by digest — src/paa/improve/pipeline.py:789-804).
- Actual: A plausible-looking but fabricated window is returned.
- Impact: Cosmetic-to-audit-level; the journal row itself is unchanged.
- Recommended fix: Return None/raise on unparseable timestamps like `_int_or` returns 0 (a *named* degradation, not an invented value).
- Missing test: A replay test with a corrupt `window_start` asserting refusal.

### [F-08-15] A parked task can wait forever with no re-surfacing mechanism; the attention loop cannot see parked tasks
- Severity: Roadmap gap (documented trade-off; not a defect against ADR-0034/0036 as written)
- Confidence: confirmed (behavior)
- Category: roadmap gap
- Component: src/paa/agents/orchestrator.py, src/paa/daemon.py, docs/adr/0034, 0036
- Location: src/paa/ledger/replay.py:65-66 (AWAITING_HUMAN excluded from resumable — parks persist across restarts, correctly); src/paa/agents/orchestrator.py:657-683 (`open_gate` is the only ask path; release only via `clear_human_gate` from CLI/TUI/API); src/paa/daemon.py:266-311 (the allocation loop is the designed "what needs attention" ranker, but it is operator-fed and scores only what an operator enqueues — nothing enqueues parked tasks); cli/main.py:209-210 (parked tasks visible only if the operator lists them).
- Root cause: ADR-0034 deliberately made the park sticky ("a crash is never read as consent"), and ADR-0036 deliberately made the allocator operator-fed. The composition is that no component ever proactively re-surfaces a lineage parked longer than, say, a day.
- Trigger: Operator submits a task that escalates, then never lists tasks again.
- Expected (roadmap): A reminder/TTL sweep that enqueues long-parked lineages onto `workers:alloc` (the exact payload shape the allocator already accepts) or surfaces them in the TUI attention rail.
- Actual: Parked tasks are durable and visible on demand, but forgotten-by-default.
- Impact: Human-gate latency is unbounded; the "attention allocator" never allocates attention to the tasks most in need of it.
- Recommended fix: A daemon maintenance tick that enqueues AWAITING_HUMAN lineages older than a configurable age as allocator items (`item_id=correlation`, K from payload), keeping the operator-fed rule intact for everything else.
- Missing test: n/a (roadmap).

## Cross-reference: wave-1 agent-03's flag (F-03-07, "allocator unwired from ledger emit sites") — independent conclusion

The allocator **is wired** end-to-end from the context side: `daemon.start` launches `_allocation_loop` as the fifth supervised task (daemon.py:100), the tick is gated by the runtime's own `AllocatorSettings` and agrees with the allocator on one settings object (daemon.py:293-299; tests/context/test_allocator_scheduling_p007b.py:513-580), `ChiefOrchestrator.run_allocation` hands the **real** ledger to `allocate_attention` (orchestrator.py:888-919), the decision is persisted ledger-before-notify with the full ADR-0008 key (allocator.py:313-337), `ATTENTION_ALLOCATED` maps to `_NO_PHASE_CHANGE` so replay is unaffected (src/paa/ledger/replay.py:456, 488), and the TUI consumes the events (src/paa/tui/runner.py:203-249). What agent-03 saw is real but lives on the **notify** side, not the emit side: the notify enqueue lands on ORCHESTRATOR_CORE whose only consumer is the task dispatcher with no `kind` discrimination — that is F-08-01 above. The absent producer is an explicit ADR-0036 decision ("operator-fed"), pinned by tests (test_allocator_scheduling_p007b.py:210-218), not an accidental unwiring.

## Tests inspected

Read in full or in substantial part (grep of all test names in the three dirs):

| File | LOC | Verdict |
|---|---|---|
| tests/context/test_gatherer.py | 703 | Excellent: property-based ceiling ("never exceeds"), determinism under reordering, floors, dedup, packing efficiency, worker narrative blocklist. No test for eviction recording (F-08-04) or graph dedup (F-08-10). |
| tests/context/test_budget.py | 396 | Excellent: budget invariants as properties, delegation-tree conservation, estimator monotonicity. No CJK/provider-mismatch test (F-08-02); `token_cost` trust untested (F-08-11). |
| tests/context/test_metrics.py | 811 | Excellent: domain guards, monotonicity, bounds, NaN/overflow. Thoroughly tests the dead equations — coverage of dead code (F-08-08). |
| tests/context/test_compaction.py | 381 | Excellent: idempotence/non-expansion properties, budget fitting. No wiring to production (F-08-07). |
| tests/context/test_llm_compaction.py | 371 | Good: summarizer/ranker opt-in semantics, ceiling still enforced after ranker reorder. |
| tests/context/test_allocator.py | 520 | Good: idempotency (event_id comparison), poison nack, replay. |
| tests/context/test_allocator_scheduling_p007b.py | 700 | Good: daemon scheduling, settings agreement, drain throttle, producer-decision pin. **Gap: no test drives the real ORCHESTRATOR_CORE consumer against a notify payload** (F-08-01's missing test). |
| tests/improve/test_cycle.py | 415 | Good: happy path, both refusal paths, clean history, approval guard, replay serving. |
| tests/improve/test_gate.py / test_proposal.py / test_validation.py / test_gitcommit.py | 165/296/263/165 | Good: decision vocabulary, unwired-gate refusal, path jail + fence, scratch-copy isolation, evidence digests, repo-root jail + guarded argv. |
| tests/improvement/test_improvement.py | 232 | Good: friction math, EWMA clamp, quarantine-preserving playbook write, distiller gating. Gap: no batch-vs-incremental prototype equivalence (F-08-12). |
| tests/improvement/test_reflection_wiring_p013.py | 501 | Good: marker T14 boundary, hostile empty home, doctor mirrors. |

## Conclusions

1. **The core ceiling machinery is genuinely strong.** `TokenBudget` + `_rank_key` + `_pack` deliver the RFC §5 invariant for any input under the estimator's accounting, with a belt-and-braces assert and property tests; packet construction is deterministic (total order with id tiebreak; input-order invariance is tested), and the gatherer/chat both deliberately pin `CharEstimator` for cross-machine replay. Same-query-same-packet holds given the same inputs and clock; the residual nondeterminism sources (LLM ranker, graph traversal order) are injection points, not defaults.
2. **The ceiling is pre-dispatch for the packet, not for the prompt.** Enforcement happens at assembly; the dispatched prompt is a superset (goal + boilerplate, ≤40 of N elements — F-08-06), and under the default estimator "tokens" are chars/4 — a fiction that breaks for CJK (F-08-02) and is unverified against any provider tokenizer.
3. **Duplicate-context control works for the fact substrate** (vector point ids are fact ids, so structured+semantic collapse correctly and hot wins) **but not for graph paths** (F-08-10). Provenance exists only in the chat TUI rail; neither prompt surface marks untrusted memory (F-08-05).
4. **The allocator is wired, replay-safe, and defensively built** (poison nack, full-key idempotency, ledger-before-ack, dead-letter backstop) — but its one external side effect (notify) is miswired into the task dispatch stream (F-08-01), and by ADR-0036's own operator-fed decision it will never see parked tasks (F-08-15).
5. **improve/ is the most disciplined subsystem in this audit slice** (journalled, replay-aware, refusal-first, human gate non-bypassable, git behind the integrity gate). Its issues are nits (F-08-13, F-08-14) and dead-equation drift shared with improvement/ (F-08-08, F-08-12).
6. **Compaction is unwired** (F-08-07) and **the hydrate routing band is unimplemented** (F-08-03) — neither is documented as parked, and both are cheap to reconcile.

## Unresolved concerns

For the orchestrator / owning agents:

1. **Graph traversal determinism** (storage/graph backends): `_graph_neighbours` element ids depend on traversal append order; if a backend's `traverse` order is not stable for identical inputs, planner packets diverge across runs even though the gatherer is order-invariant given a fixed candidate list. Needs the storage agent's verdict on `traverse` ordering guarantees.
2. **Chat floor bypass**: `build_context_bundle` zeroes `confidence_floor`/`relevance_floor` on purpose (context_bundle.py:250-252) because recall already ranked and the consult row says "served". That is a policy decision on the chat side (agent-07's area) that weakens the gatherer's quality contract for the highest-traffic surface; worth an explicit chat-side finding.
3. **Provider-side token accounting**: nowhere in the runtime is the *actual* provider token usage of a dispatched prompt compared against the packet's `allocated_tokens`; the models agent (05) can confirm whether usage telemetry could close F-08-02's verification gap.
4. **`workers:alloc` ingress shape**: the payload contract lives only in the allocator docstring (allocator.py:52-59) and one test; when a CLI ingress is built it must match `_extract`'s poison rules exactly — the CLI agent should treat that docstring as normative.
5. **`CONTEXT_HYDRATED` payload size under dense packets**: a single-token-element packet at the 1500 ceiling (tested at 1500 elements) produces a large ledger payload per hydration (8 KB blob threshold, events.py:271); the ledger agent should confirm blob-path behavior under that shape.
