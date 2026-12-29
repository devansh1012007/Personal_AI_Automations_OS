# Agent 27 — Independent Challenger, Verifier & Deduplication

Audit of /tmp/paa-full-audit/repo (read-only). Report written 2026-11-28 by audit agent W5-27. No repo file was modified; only read-only shell/python commands were used and this report file was written.

## Scope assigned

- Read all 26 specialist reports, build the full findings list (IDs, severity, location).
- Verify every Blocker/Critical/High finding against the cited source at the cited lines; verdict CONFIRMED / PARTIALLY CONFIRMED / REFUTED.
- Challenge severity (inflation, documented trade-offs, parked roadmap items reported as defects).
- Deduplicate cross-agent findings (same root cause) into a canonical merge map.
- Coverage audit: inventory.json `first_party_src` (255 files) vs the union of agent-reviewed files.
- Spot-verify 5 Medium findings; record my own findings as F-27-xx.

**Material caveat discovered at start:** only 21 of the 26 reports exist (`agent-01` ... `agent-21`). PROGRESS.md marks agents 22 (ci-deps), 23 (docs-hygiene), 24 (vision-roadmap), 25 (validation-integrity), 26 (adversarial) as **IN_PROGRESS with no report files**. Every statement below about "all agents" means the 21 available reports. Recorded as F-27-01.

## Agent reports reviewed

All 21 existing reports read in full (6,162 lines total): agent-01-architecture, agent-02-task-lifecycle, agent-03-ledger-events, agent-04-replay-recovery, agent-05-mandates-policy, agent-06-sandbox-security, agent-07-memory, agent-08-context-tokens, agent-09-relational, agent-10-vector, agent-11-graph, agent-12-queue-coldlake, agent-13-models, agent-14-skills-mcp, agent-15-pipelines, agent-16-coder-loop, agent-17-cli-api-acp, agent-18-chat-tui, agent-19-observability, agent-20-performance, agent-21-test-quality.

Findings inventory extracted programmatically (every `### [F-..-..]` block parsed): **294 findings total** — 0 Blocker, 0 Critical, **34 High**, 96 Medium, 113 Low, 32 Nit, 16 Improvement, 3 Roadmap-gap.

Repo files opened for verification (targeted reads at cited lines): agents/reasoning.py, agents/orchestrator.py, agents/policy.py, agents/base.py, agents/context_agents.py, pipelines/builtin.py, pipelines/compose.py, pipelines/rpc_host.py, pipelines/replay.py, cli/pipeline.py, cli/main.py, cli/acp.py, cli/chat.py, cli/skills.py, cli/mcp.py, coder/pipeline.py, coder/agent.py, coder/permissions.py, ledger/events.py, ledger/store.py, ledger/replay.py, ledger/recovery.py, memory/facts.py, memory/curator.py, memory/creator.py, context/allocator.py, context/gatherer.py, daemon.py, runtime.py, chat/loop.py, chat/service.py, chat/session.py, tui/runner.py, tui/dispatcher.py, tui/chat/wiring.py, api/app.py, storage/queue/sqlite_backend.py, storage/queue/__init__.py, storage/relational/database.py, storage/relational/postgres.py, storage/relational/schema_postgres.sql, storage/vector/numpy_backend.py, storage/vector/qdrant_backend.py, storage/vector/embeddings.py, storage/coldlake/minio_backend.py, storage/coldlake/signals.py, models/anthropic_provider.py, models/gemini_provider.py, models/base.py, models/registry.py, observability/metrics.py, observability/tracing.py, observability/runs.py, improvement/optimizer.py, skills/usa.py, skills/secrets.py, skills/contracts.py, mcp/server.py, sandbox/wsl_backend.py, sandbox/subprocess_backend.py, acp/client.py, core/types.py, config.py, docssite/render.py, docssite/links.py, plus grep sweeps for: `workspace_path`, `metadata[`, `retain_only`, `reclaim_expired`, `FOR UPDATE`, `save_snapshot`, `checkpoint(`, `MetricsRegistry`, `model_name`, `reindex`, `always_gate_risk_profile`, `DELETE FROM system_state_correlation_head`, `AWS_DEFAULT_REGION`, `run_recovery`, `search_facts_by_text` in tests, `start_new_session`, `pidfile|flock`, `Runtime.build(` call sites.

## Verification table (finding ID | severity claimed | verdict | one-line reason)

All 34 High findings verified by opening the cited code. No Blocker/Critical findings exist to verify.

| Finding | Severity claimed | Verdict | One-line reason |
|---|---|---|---|
| F-02-01 | High | RESOLVED-AT-HEAD (re-anchored 2026-12-13) | At the audit snapshot (474d457) reasoning.py line 459 defaulted `workspace_path` to `"."` and nothing populated `AgentContext.metadata`. At HEAD the declared workspace rides metadata via `WORKSPACE_METADATA_KEY` (reasoning.py:834 [re-anchored 2026-12-27 — the worker's subtask delegation producer (#402) landed above the key read; mechanism unchanged]; `_context_for` orchestrator.py:600-608 [re-anchored]; `AgentContext.child` src/paa/agents/base.py:267-286 [re-anchored]). Resolution verified 2026-12-13 by W2-REV-02-delta. |
| F-02-01 | High | RESOLVED-AT-HEAD (re-anchored 2026-12-13) | At the audit snapshot (474d457) reasoning.py line 459 defaulted `workspace_path` to `"."` and nothing populated `AgentContext.metadata`. At HEAD the declared workspace rides metadata via `WORKSPACE_METADATA_KEY` (reasoning.py:765 [re-anchored 2026-12-26 — #412's scratch-lifecycle fix shifted the class body]; `_context_for` orchestrator.py:600-608 [re-anchored]; `AgentContext.child` src/paa/agents/base.py:267-286 [re-anchored]). Resolution verified 2026-12-13 by W2-REV-02-delta. |
| F-03-01 | High | CONFIRMED (latent) | Digest uses `canonical_json` (`_json_fallback`: datetime→T-form isoformat), storage column uses `dumps(..., default=str)` (database.py:657-659, space-form/str-repr); `verify_digest` recomputes over the round-tripped payload (src/paa/ledger/events.py:254-266) → permanent mismatch once datetime/set/BaseModel enters a payload; no current emitter does. Latent — severity challenged. |
| F-04-01 | High | CONFIRMED | src/paa/ledger/store.py:379-391 (`WHERE is_terminal=0 ORDER BY updated_at ASC LIMIT ?`); boot_sweep limit=1000 (recovery.py:1043-1066); TERMINAL_EVENTS (types.py:495-503) lacks every chat/coder/pipeline/thread/extension event; no `DELETE FROM system_state_correlation_head` anywhere in src. |
| F-04-02 | High | CONFIRMED | runtime.py:719-724 builds `RecoveryEngine` with no `snapshotter=`; checkpoint degrades to `""` (recovery.py:1228-1230); `_reconcile_workspace` returns `[], []` when snapshotter None (:1323-1331); `checkpoint(` zero src callers; `snapshotter=` in tests only. |
| F-05-01 | High | CONFIRMED | policy.py:351-354 SUPERVISED branch reads only `s.get("mutates", True)`; the pre-branch always-gate (policy.py:397-400) compares the **model-authored** `risk_profile` field, not the computed `_risk_score`; `mutates` model-writable (src/paa/agents/reasoning.py:72, :171). Sharpening recorded as F-27-02. |
| F-05-02 | High | CONFIRMED | cli/pipeline.py:587 `ToolPermissionPolicy(mode=resolved_mode)` (no `mutating_tools`, no allow); agent.py:255 extends with `MUTATING_RUNTIME_TOOLS=("submit_task","run_task","remember_fact")`; base globs (permissions.py:176-187) match none of the three; PLAN `_mode_default` returns ALLOW (permissions.py:263-265). |
| F-07-01 | High | CONFIRMED (static) | facts.py:1406-1411 `COALESCE(e.canonical_name_norm, e.canonical_name, CAST(f.entity_id AS TEXT))` (the audited revision quoted `COALESCE(e.canonical_name, f.entity_id)`; CAST-fixed since); schema_postgres.sql:229-231 entity_id UUID vs canonical_name TEXT (l.190); SQLSTATE 42804 absent from all four postgres.py classification sets (l.141-193). Static type-resolution argument sound; correctly claimed "likely". |
| F-08-01 | High | CONFIRMED (latent) | allocator.py:337-350 enqueues `kind:"attention_allocation"` + `correlation_id` to ORCHESTRATOR_CORE; daemon.py:171-183 dispatches on presence of `correlation_id` with no `kind` check; src/paa/ledger/replay.py:682-683 raises on empty history. Latent: `AllocatorSettings.enabled=False` default (config.py:937), no in-tree producer — severity challenged. |
| F-09-01 | High | CONFIRMED (static) | Same statement arm as F-07-01 (dedup); caller list (chat/loop.py:824, coder/runtime_tools.py:855, mcp/server.py:935) verified present. |
| F-09-02 | High | CONFIRMED | src/paa/storage/queue/sqlite_backend.py:236-244 select-then-update with `UPDATE ... WHERE id = ?` only (:76-80); no `FOR UPDATE`/`SKIP LOCKED` anywhere in src; PostgresDatabase.transaction (postgres.py:522-555) explicitly documents "no application-side write lock"; `src/paa/storage/queue/__init__.py:73-75` passes the shared db, so a postgres deployment with default `backend_queue="sqlite"` hits this. |
| F-10-01 | High | RESOLVED BY PR #65 | Vector reconciliation now delegates to `retain_only`: curator calls it at `src/paa/memory/curator.py:524-532`; the contract defines it at `src/paa/storage/vector/store.py:627`, with concrete implementations in `numpy_backend.py:369` and `qdrant_backend.py:611-617`. |
| F-10-02 | High | CONFIRMED | src/paa/storage/vector/embeddings.py:21-24/:285-286 contract claims "written into the ledger"; `model_name` used only in log lines (runtime.py:2029-2030); creator.py:1134-1143 VectorPoint payload has no model key; no `reindex|re-embed` in src; both embedders default 384-dim so width checks pass. |
| F-11-01 | High | RESOLVED BY PR #65 | The context builder now translates fact ids to graph entity ids before traversal (`src/paa/agents/context_agents.py:384-410`); `handle()` passes those translated ids to `_graph_neighbours` (`:469-476`). |
| F-12-01 | High | CONFIRMED | `reclaim_expired` (src/paa/storage/queue/sqlite_backend.py:341) has **zero src callers**; daemon loops never reap; `depth()` (src/paa/storage/queue/sqlite_backend.py:386-406) counts `'claimed'` → stranded rows feed API shedding (src/paa/api/app.py:367-370) and modality degradation (orchestrator.py:444-448) forever; CancelledError bypasses the `except Exception` nack (daemon.py:169-171). |
| F-12-02 | High | CONFIRMED (conditional) | `_blob_store_from_settings` (src/paa/storage/coldlake/minio_backend.py:1225) passes no region; config.py:127 has no region setting; no `AWS_DEFAULT_REGION` in repo; boto3 raises NoRegionError without ambient AWS config. "Cannot be constructed" holds for the shipped/compose env (ambient `~/.aws/config` would mask it) — caveat, not refutation; correctly claimed "likely". |
| F-13-01 | High | CONFIRMED | anthropic_provider.py:321-322 `if request.temperature is not None:` (the audited revision quoted `if request.temperature:`; send-0.0 fixed since); src/paa/models/base.py:714-718 documents the 0.0 determinism contract; gemini/openai/ollama send it unconditionally (verified at cited lines). |
| F-14-01 | High | CONFIRMED | `always_gate_risk_profile` consumers are exactly policy.py:397 (plan steps, self-declared field), mandate.py:555 (snapshot recording), config.py:412 (definition); `UnifiedSkillAdapter.dispatch` reads only `mode.granted` (usa.py:179); contracts.py:579-581 docstring promises a comparison no code performs. |
| F-15-01 | High | CONFIRMED | compose.py:937-955 stub `_runner` returns `COMPLETED, "delegation recorded, not executed (stub runner): {run.name}"`; both production doors use it (runtime.py:983, src/paa/cli/pipeline.py:771); docstring admits "improve-wave follow-up" while cli/pipeline.py claims real drivers. |
| F-15-02 | High | CONFIRMED (dormant) | rpc_host.py:270 `use_skill` journalled=False; :937 replay check runs for all calls; src/paa/pipelines/replay.py:155-157 `record is None → EXECUTE`; `RpcPipelineHost` has no production caller (grep: self-references only) — severity challenged. |
| F-15-03 | High | CONFIRMED | builtin.py:1120-1126 CRITIQUE_CONCLUDED carries `discriminator=f"step-{index}"`, no `attempt=` (other emissions pass `attempt=attempt` at :984/:805/:821); key = correlation\|type\|attempt\|discriminator (events.py:98-102); duplicate append returns the existing row (src/paa/ledger/store.py:183-191); src/paa/pipelines/replay.py:251 last-write wins `validation_verdict` → FAIL shadows later PASS. |
| F-15-04 | High | CONFIRMED (one sentence imprecise) | builtin.py:1279 `for attempt in range(self._max_step_retries + 1)` (default 2, :1023) restarts at 0 per drive; src/paa/pipelines/replay.py:219-220 increments `attempts` only on new EXECUTION_STARTED rows; deduped appends add no row (src/paa/ledger/store.py:183-191); ceiling check recovery.py:1431-1437. Unbounded-requeue conclusion holds for the stated trigger (crash before any new row lands each drive); "attempts never grows past 1" overgeneralizes to drives that complete (my trace: attempts can reach the ceiling when a resumed drive exhausts retries and goes terminal). Core mechanism and trigger correct. |
| F-16-01 | High | CONFIRMED | cli/pipeline.py:589-596 passes no `tool_journal`; CoderLoopFacade defaults it None (coder/pipeline.py:163/:177); `before/denied/after` all gated on `self._tool_journal is not None` (:451-506); conformance.py:238 and agent.py:230-239 do wire it. |
| F-16-02 | High | CONFIRMED | Same construction site as F-05-02 (dedup); agent-16 adds the production line (cli/pipeline.py:587), the glob non-match proof, and the missing READ_ONLY standing-allow asymmetry — all verified. |
| F-17-01 | High | CONFIRMED | cli/main.py:670-688 doctor checks `os.environ.get(name) or dotenv_value(name)`; anthropic_provider.py:116-130 and gemini_provider.py:131-147 read `os.environ` only; src/paa/models/registry.py:105-119 `resolved_api_key` consults dotenv but src/paa/pipelines/registry.py:444 uses it only on the openai-kind path. |
| F-18-01 | High | CONFIRMED | dispatcher.py:103-123 accepts flag-less `gate` (approved `""`); src/paa/tui/runner.py:38 `args.get("approved") == "y"` collapses `""`→False; orchestrator.py:1025-1032 emits HUMAN_GATE_REJECTED with `approved=False`. |
| F-17-02 | High | CONFIRMED | cli/acp.py:202-223 `await acp.close()` only on the success path; `finally` closes runtime only; client.call raises TimeoutError (acp/client.py:472-484); `start_new_session=True` at subprocess_backend.py:871/:1065 → orphaned session leader. |
| F-18-01 | High | CONFIRMED | dispatcher.py:103-123 accepts flag-less `gate` (approved `""`); src/paa/tui/runner.py:809-812 `args.get("approved") == "y"` collapses `""`→False; orchestrator.py:1025-1032 emits HUMAN_GATE_REJECTED with `approved=False`. |
| F-18-01 | High | CONFIRMED | dispatcher.py:103-123 accepts flag-less `gate` (approved `""`); src/paa/tui/runner.py:38 `args.get("approved") == "y"` collapses `""`→False; orchestrator.py:1025-1032 emits HUMAN_GATE_REJECTED with `approved=False`. |
| F-18-02 | High | CONFIRMED | `rg extensions src/paa/tui/chat/wiring.py` → zero hits; `ChatWiring.from_runtime` (wiring.py:132-189) builds ChatService without `extensions`; cli/chat.py:187-191 is the only production construction; src/paa/chat/loop.py:552-561 `skill_dispatch_granted` False → directive ignored. |
| F-18-01 | High | CONFIRMED | dispatcher.py:103-123 accepts flag-less `gate` (approved `""`); src/paa/tui/runner.py:809-812 `args.get("approved") == "y"` collapses `""`→False; orchestrator.py:845-852 emits HUMAN_GATE_REJECTED with `approved=False`. |
| F-18-01 | High | CONFIRMED | dispatcher.py:103-123 accepts flag-less `gate` (approved `""`); src/paa/tui/runner.py:38 `args.get("approved") == "y"` collapses `""`→False; orchestrator.py:845-852 emits HUMAN_GATE_REJECTED with `approved=False`. |
| F-19-01 | High | CONFIRMED | `MetricsRegistry` instantiated nowhere in src (docstring example + tests only); runtime.py:704 `Tracer(settings)` without `metrics=`; the one wired update path (tracing.py:307-313) never fires. |
| F-19-02 | High | CONFIRMED | runtime.py:630-635 start_run minimal fields; runs.py:286-289 writes 0/None/`{}`; `query_runs`/`get_run`/`skill_stats` zero production consumers; optimizer.py:118-125 reads `WHERE skill_name IS NOT NULL` — no writer ever sets it. |
| F-20-01 | High | CONFIRMED | src/paa/chat/loop.py:794-825 `_read_episodic` iterates `iter_by_channel(CHAT_CHANNEL, newest_first=True)` with no limit, filters by session in Python after json.loads per row; signals.py:383-385 appends LIMIT only when `limit is not None`. |
| F-20-02 | High | CONFIRMED | service.py:269 `resume_session` on every send; src/paa/chat/session.py:526-531 `session_record` = full `read_correlation` + `fold_session`; `rg from_version src/paa/chat/` → zero hits. |
| F-20-03 | High | CONFIRMED | boot_sweep calls verify_all_chains (src/paa/ledger/recovery.py:1368-1372) which `SELECT DISTINCT correlation_id FROM system_state_ledger` (src/paa/ledger/store.py:586-589) + re-reads every event per lineage (src/paa/ledger/store.py:536-585); recover_correlation reads each lineage twice (project :1488, read_correlation :1530); `save_snapshot` zero src callers; `Runtime.build()` without `run_recovery=False` at cli/chat.py:287, cli/acp.py:120/:296, cli/skills.py:79, cli/mcp.py:141, tui/chat/plain.py:775-779 (default True, runtime.py:1403/:1371). |
| F-21-01 | High | CONFIRMED | `search_facts_by_text` in tests only via tests/coder/test_runtime_tools.py:739-812 (SQLite); no tests/memory or PG-parity coverage; facts.py:1311-1434 as cited. |
| F-21-02 | High | CONFIRMED | Same wiring gap as F-04-02 plus test-side proof: FakeSnapshotter (tests/conftest.py:56-130) is the only snapshotter any recovery test uses; its digest-registry `restore` differs from the real WorkspaceSnapshot's backup-tree restore, as claimed. |

**Verdict totals: 34 CONFIRMED (5 with explicit caveats: F-03-01 latent, F-08-01 latent, F-12-02 conditional, F-15-02 dormant, F-15-04 imprecise supporting sentence), 0 REFUTED, 0 fabricated citations found.** Fabrication spot-checks on lower tiers (F-01-03 src/paa/tui/chat/render.py:30 / links.py:41; F-13-11 `with_schema(None)` flow; F-12-13 redis test files) all matched the cited code exactly.

## Severity challenges

1. **F-08-01 (High → Medium proposed).** Latent by the finding's own admission and my verification: `AllocatorSettings.enabled = False` (config.py:940), no in-tree producer. Not a significant production defect today; broken integration on a documented rollout path. Keep High only if allocator rollout is imminent.
2. **F-15-02 (High → Medium proposed).** Verified real, but `RpcPipelineHost` has zero production callers — the defect is baked into a frozen protocol nothing drives yet. Fix-before-freeze priority, Medium severity.
3. **F-03-01 (High → Medium proposed, flagged fix-before-more-emitters).** Dual-serializer divergence verified, but no current emitter passes datetime/set/BaseModel (agent-03 checked all 18 sites; I re-checked the surface). One natural future line trips it permanently and poisons the tamper-evidence plane — Medium latent, must-fix cheap.
4. **Rating conflict adjudicated: F-20-03 (High) vs F-04-03 (Medium)** — same root cause. Adjudication: keep **High** for the merged canonical (interactive `paa chat`/`paa acp`/`paa skills`/`paa mcp` startup cost, user-waiting path, unbounded; the five entry points verifiably do not opt out). Register should note the inconsistency.
5. **F-12-02 title overstatement.** "Cannot be constructed" holds only without ambient AWS config; the body's precise claim (no region configurable or supplied) is what is true. Keep High — the advertised Docker topology fails with a lying diagnostic — but retitle.
6. **No other inflation found.** Checked specifically for documented trade-offs reported as defects: agent-01's F-01-09 is correctly Improvement; the allocator at-most-once notify cost is an in-code documented acceptance that F-08-01 does not contradict (it attacks the dispatch side); F-05-15 and F-11-02 are correctly Roadmap, not defects. The surviving Highs are live defects (31) or one-line latent defects in production-wired code (3, flagged above).

## Deduplication map

Canonical ID first; aliases share the root cause and become one register entry with the strongest evidence.

| Merge group | Canonical | Aliases | Root cause (verified) |
|---|---|---|---|
| G1 | F-15-03 (High) | F-02-02 (Medium) | CRITIQUE_CONCLUDED emitted without `attempt` → retry PASS deduped onto FAIL row (builtin.py:1120-1126) |
| G2 | F-15-04 (High) | F-03-04 (Medium), F-02-03 (Medium) | attempt counter is loop-local, restarts at 0 on resume → dedupe suppresses resumed rows, abandonment ceiling never trips |
| G3 | F-16-02 (High) | F-05-02 (High) | pipeline coder door builds `ToolPermissionPolicy(mode=...)` without MUTATING_RUNTIME_TOOLS → PLAN auto-allows submit_task/run_task/remember_fact |
| G4 | F-17-01 (High) | F-13-03 (Medium) | .env key resolution exists only on the openai build path; Anthropic/Gemini read os.environ only; doctor lies |
| G5a | F-04-02 (High) | F-21-02 (High) | WorkspaceSnapshotter/checkpoint never wired in the composed runtime; tests green on a fake |
| G5b | F-20-03 (High) | F-04-03 (Medium) | boot sweep = whole-history verify + replay-from-genesis + double read + save_snapshot never called; runs on interactive entry points |
| G6 | F-09-02 (High) | F-12-03 (Medium) | queue claim/nack atomicity grounded in SQLite-only BEGIN IMMEDIATE; UPDATE lacks status guard; no FOR UPDATE on PG |
| G7 | F-19-02 (High) | F-13-05 (Medium) | usage accounting dead-ends: ProviderUsage/token_usage/to_payload unconsumed; run-row cost/model columns never written |
| G8 | F-09-01 (High) | F-07-01 (High), F-21-01 (High, testing-side) | COALESCE(TEXT, UUID) statement arm breaks keyword fact search on PostgreSQL; unowned by any PG test |
| G9 | F-10-01 (High) | F-20-05 (Medium) | `retain_only` reconcile hook has no implementation in src; vector index never reconciled |
| G10 | F-20-02 (High) | F-18-07 (Medium) | chat send re-folds the whole session lineage every turn |
| G11 | F-20-06 (Medium) | F-18-18 (Low) | TUI streaming: unbounded block list + full-buffer re-render per ~30 ms flush |
| G12 | F-02-09 (Medium) | F-05-11 (Low) | operator policy-rule cache never invalidates (src/paa/agents/policy.py:208/:267-278) |
| G13 | F-19-07 (Medium) | F-17-06 (Low) | /health hardcoded "ok", no liveness channel |
| G14 | F-04-01 (High) | F-03-08 (Low) | 1,000-head cut + never-pruned non-terminal audit lineages |
| G15 (partial) | F-12-04 (Medium) | F-07-09 (Low) | decay hard-deletes without cold-lake archive (daemon passes archive_writer=None; deletion not conditioned on archival success) |
| Related, not merged | F-12-01 (High) | F-08-01 (High) | F-08-01's "costs one reclaim cycle" depends on F-12-01's missing reaper; distinct defects (dead reaper vs foreign message contract) |
| Related, not merged | F-06-03 (Medium) | F-14-05 (Medium) | same unbounded-buffering class, different components (sandbox backends vs MCP client) |

Orchestrator-suggested pairings all confirmed, with one refinement: **F-04-02 ~ F-20-03 ~ F-21-02** splits into G5a (wiring unreachable) and G5b (cost never bounded), cross-linked.

## Coverage audit result

Union of every `src/...py` path mentioned across the 21 reports (generous standard: a path counts if it appears anywhere in a report — review table, context-traced list, or finding citation) = **245 of 255** inventory `first_party_src` files.

**10 files no agent claims to have reviewed:**

| File | LOC | Explanation |
|---|---|---|
| src/paa/docsgraph.py | 633 | docs tooling; maps to agent-23 (docs-hygiene) — no report exists |
| src/paa/validation/__init__.py | — | agent-25 scope (validation-integrity) — no report exists |
| src/paa/validation/schema_validator.py | — | agent-25 scope — no report exists |
| src/paa/validation/ast_scanner.py | — | agent-25 scope — no report exists |
| src/paa/agents/__init__.py | — | trivial init; no owner claimed it |
| src/paa/evals/__init__.py | — | evals package; agent-24 (vision/roadmap/eval) — no report exists |
| src/paa/evals/scoring.py | — | agent-24 scope |
| src/paa/evals/tasks.py | — | agent-24 scope |
| src/paa/evals/harnesses.py | — | agent-24 scope |
| src/paa/storage/__init__.py | — | trivial init; no owner claimed it |

Every uncovered file maps to a wave-5 agent whose report is IN_PROGRESS (22–26) or to a trivial package `__init__`. Coverage is 245/255 (96%) among the 21 delivered reports; complete only after agents 22–26 deliver. `src/paa_pipeline` (2 files in inventory) was covered by agents 01 and 15.

## New findings (F-27-xx in the standard format)

### [F-27-01] Five of six wave-5 agent reports missing at verification time
- Severity: Medium (audit-process; not a repo defect)
- Confidence: confirmed
- Category: audit-process
- Component: /tmp/paa-full-audit/agents, PROGRESS.md
- Location: PROGRESS.md:26-30 (agents 22–26 IN_PROGRESS); `ls agents/` shows 21 reports
- Root cause: verification (W5-27) launched while agents 22 (CI/deps), 23 (docs), 24 (vision/evals), 25 (validation-integrity), 26 (adversarial) had not delivered.
- Trigger: any dedup/verification decision made now.
- Expected: the challenger sees all 26 reports before deduplication is final.
- Actual: 21 of 26 available; their scopes (validation engine, evals, docs, CI, adversarial security) contribute zero findings to the register.
- Impact: dedup map and coverage audit are provisional; wave-5 areas (notably the validation/ast_scanner seam F-01-08 defers, and the evals package) are unrepresented.
- Recommended fix: re-run dedup/coverage deltas when 22–26 land; treat this report's merge map as v1.
- Missing test: n/a (process).

### [F-27-02] The deterministic "always-gate" floor consumes a model-authored field, not the computed risk score
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency
- Component: src/paa/agents/policy.py
- Location: src/paa/agents/policy.py:397-400 (`float(s.get("risk_profile", 0.0)) >= self._settings.always_gate_risk_profile`); contrast computed floor at src/paa/agents/policy.py:356-367 (`_risk_score`); `risk_profile` model-writable (src/paa/agents/reasoning.py:72, :171)
- Root cause: the mode-independent "belt-and-braces" gate compares each step's **self-declared** `risk_profile` against the 0.90 threshold. A planner that under-declares (`risk_profile: 0.0`, `mutates: false`) defeats the always-gate and the SUPERVISED branch simultaneously; only ASK (computed `risk >= 0.5`) uses the deterministic matcher.
- Trigger: any plan step whose action matches an irreversible pattern but declares `risk_profile: 0.0` under SUPERVISED.
- Expected: the always-gate uses the deterministic `_risk_score` floor (or both).
- Actual: self-declared values only, on the gate that is supposed to be mode-independent.
- Impact: sharpens F-05-01 — adding an always-gate check to SUPERVISED would not close the bypass unless the computed floor feeds it.
- Recommended fix: fold `_risk_score` into the always-gate comparison; treat declared/computed divergence as a refusal signal.
- Missing test: `test_policy.py` — a step with `action: "rm -rf ...", risk_profile: 0.0, mutates: false` still gates under SUPERVISED.

### [F-27-03] Severity-rating conflict for identical root causes was never reconciled (register-level)
- Severity: Low (audit-process)
- Confidence: confirmed
- Category: audit-process
- Component: agent reports
- Location: F-04-03 (Medium) vs F-20-03 (High) — same boot-sweep root cause; F-13-05 (Medium) vs F-19-02 (High); F-07-01 vs F-09-01 both High for one defect
- Root cause: independent agents rated the same defect differently with no cross-agent reconciliation before the challenger.
- Trigger: final register assembly.
- Expected: one canonical severity per merged finding.
- Actual: six-plus divergent severity pairs in the raw corpus (see merge map).
- Impact: without the merge map the register double-counts and contradicts itself.
- Recommended fix: adopt the canonical IDs/severities in the dedup map; note alias severities in the entry.
- Missing test: n/a.

## Conclusions

1. **Evidence quality is unusually high.** All 34 High findings verified at the cited lines; every citation opened said what its finding claimed. No fabricated citations in the High tier or the spot-checked lower tiers (F-01-03, F-13-11, F-12-13) or the five sampled Mediums (F-09-03, F-06-02, F-14-02, F-17-05, F-08-03 — all CONFIRMED). Verdicts: 34 CONFIRMED (5 with caveats), 0 REFUTED.
2. **No Blocker or Critical exists in the 21 delivered reports** — and none is warranted by what I verified. The two closest candidates (F-04-02/F-21-02: drift→rollback recovery unwired in production; F-15-01: ledger records COMPLETED for stub delegations) are honesty/consistency defects, not data-loss or security-compromise events, and both fail safe.
3. **Three severity downgrades proposed** (F-08-01, F-15-02 → Medium latent/dormant; F-03-01 → Medium latent) and **one rating conflict adjudicated** (F-04-03/F-20-03 → High, merged). No inflation beyond these.
4. **Deduplication collapses 294 raw findings into ~280 distinct root causes** via 15 merge groups (+2 related-not-merged) removing 17 alias entries; canonical IDs in the map (F-16-02 over F-05-02, F-17-01 over F-13-03, F-09-01 over F-07-01, F-15-03/F-15-04 over their agent-02/03 aliases, etc.).
5. **Coverage is 245/255 (96%)** for the 21 delivered reports; the 10 uncovered files are wave-5 scopes whose agents have not reported (validation engine, evals, docsgraph) plus two trivial `__init__` files.
6. **Top integrity risks that survived verification:** (a) F-02-01 — every sandboxed worker step jails to the process CWD, so executed scope != authorized scope on every plan step; (b) F-05-01 + F-27-02 — SUPERVISED gating decided by planner-authored booleans on both the mode branch and the always-gate floor; (c) F-15-01 — the composition surface records COMPLETED for delegations that never executed, attacking the "ledger says what happened" invariant.
7. For every High finding, the owning agent already named the missing test; spot-checks (F-15-03, F-16-02, F-18-01, F-20-03, F-12-01 test-gap claims against the cited suites) confirm each named test would have caught its finding.

## Unresolved concerns

1. **Agents 22–26 reports pending.** CI/dependency compatibility, documentation hygiene, evals/vision, validation engine & AST safety, and adversarial cross-subsystem scenarios are absent from the register; F-01-08 explicitly defers the validation/sandbox edge to agent-25. The merge map must be re-diffed when they land.
2. **Two High findings rest on PostgreSQL behavior I could not execute** (F-07-01/F-09-01 SQLSTATE 42804; F-09-02 READ-COMMITTED claim race). Static analysis is unambiguous and both agents correctly claimed "likely"; a live PG smoke test would convert them to confirmed.
3. **F-12-02's failure depends on ambient AWS configuration** (boto3 also consults `~/.aws/config`/`AWS_DEFAULT_REGION`). An operator with a global AWS config masks the defect; the shipped compose topology does not.
4. **F-15-04's exact loop count depends on `_max_step_retries` vs recovery `max_attempts` interplay**; the unbounded-requeue conclusion is verified for crash-before-new-row triggers, but a full recovery-loop simulation (test runs forbidden here) would pin the precise attempt arithmetic.
5. **F-08-01/F-12-01 merge-vs-separate** is a register-design call: kept separate (dead reaper vs foreign message contract), cross-linked.
6. **paa.improve vs paa.improvement coherence** (flagged unresolved by agent-01) received no owner among the 21 reports — still unadjudicated.
