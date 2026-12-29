# PAA Full Repository Audit — Findings Register

Every finding links to its complete explanation in the corresponding agent report under `AGENT_AUDIT_SUMMARIES/` and `agents/agent-*.md`. Deduplicated canonical IDs are marked with merged aliases from the challenger's map (agents/agent-27-challenger.md) plus the orchestrator's wave-5 merges.

**Total findings: 386** across 27 agent reports.

| ID | Severity | Category | Component | Location | Confidence | Verification | Status |
|---|---|---|---|---|---|---|---|
| F-25-01 | Critical | security | coder/git_integrity + coder/git_tools | src/paa/coder/git_integrity.py:182-204 (probe scope: `git config --local --list` | confirmed | CONFIRMED Critical (orchestrator: --local probe vs config.worktree; docstring admits filter exposure) | OPEN |
| F-02-01 | High | correctness | agents/pipelines (orchestrator → WorkerC | src/paa/agents/reasoning.py:459; src/paa/agents/orchestrator.py:721-729; src/paa | confirmed | CONFIRMED (agent-27; second site agent-16 F-16-09) | OPEN |
| F-03-01 | High | correctness / consistency | paa.ledger.events ↔ paa.storage.relation | src/paa/ledger/events.py:41-66 (`canonical_json` + `_json_fallback`), src/paa/le | confirmed | CONFIRMED, latent (agent-27; downgrade proposed to Medium) | OPEN |
| F-04-01 | High | correctness / performance | ledger.recovery, ledger.store | `src/paa/ledger/store.py:379-391` (`open_correlations`: `WHERE is_terminal = 0 O | confirmed | CONFIRMED (agent-27) | OPEN |
| F-04-02 (merged alias — see canonical) | High | consistency / docs | ledger.recovery, runtime wiring | `src/paa/runtime.py:719-724` (`RecoveryEngine(ledger, db, requeuer=queue, ...)`  | confirmed | CONFIRMED (agent-27; 4 discoverers) | OPEN |
| F-05-01 | High | security | agents/policy.py (gate) + agents/reasoni | src/paa/agents/policy.py:351-354 (`if any(s.get("mutates", True) for s in steps) | confirmed | CONFIRMED (agent-27; structural bypass) | OPEN |
| F-05-02 (merged alias — see canonical) | High | security | coder/permissions.py consumers (cli/pipe | src/paa/cli/pipeline.py:589-596 (`ToolPermissionPolicy(mode=resolved_mode)` — no | confirmed | CONFIRMED (agent-27; production call site agent-16 F-16-02) | OPEN |
| F-07-01 (merged alias — see canonical) | High | correctness / backend-switch survivabili | memory/facts.py | src/paa/memory/facts.py:1406-1411 (statement arm), with DDL src/paa/storage/rela | likely | CONFIRMED likely (agent-27; PG live-check pending) | OPEN |
| F-08-01 | High | correctness / integration | src/paa/context/allocator.py + src/paa/d | src/paa/context/allocator.py:337-350 (enqueue to `StreamName.ORCHESTRATOR_CORE`  | confirmed | CONFIRMED, latent (agent-27; downgrade proposed to Medium) | OPEN |
| F-09-01 | High | correctness / consistency | memory.facts → storage dialect seam | src/paa/memory/facts.py:1406-1411 (arm: `(COALESCE(e.canonical_name_norm, e.canonical_name, | likely | CONFIRMED likely (agent-27) | OPEN |
| F-09-02 (merged alias — see canonical) | High | correctness / consistency | storage.queue (SqliteMessageQueue over R | src/paa/storage/queue/sqlite_backend.py:236-244 (`claim`: `_SELECT_READY_SQL` th | likely | CONFIRMED with corrected premise (agent-12: server topology uses Redis) | OPEN |
| F-10-01 | High | consistency | memory curator ↔ vector stores | `src/paa/memory/curator.py:454-522`; `src/paa/storage/vector/numpy_backend.py:78 | confirmed | CONFIRMED (agent-27) | OPEN |
| F-10-02 | High | consistency | storage.vector.embeddings / memory creat | `src/paa/storage/vector/embeddings.py:21-24`, `:281-282`, `:303-304` (claims); ` | confirmed | CONFIRMED (agent-27) | OPEN |
| F-11-01 | High | correctness | `paa.agents.context_agents` / graph wiri | `src/paa/agents/context_agents.py:384` (call site), `:355-356` (traverse), `:233 | confirmed | CONFIRMED (agent-27) | OPEN |
| F-12-01 | High | correctness / consistency | storage.queue (sqlite_backend + wiring) | src/paa/storage/queue/sqlite_backend.py:341-381 (implementation); src/paa/daemon | confirmed | CONFIRMED (agent-27) | OPEN |
| F-12-02 | High | correctness / ops | storage.coldlake (minio_backend factory) | src/paa/storage/coldlake/minio_backend.py:589-598 (`boto3.client(...)` — no `reg | likely | CONFIRMED, conditional (agent-27; retitle) | OPEN |
| F-13-01 | High | correctness | models/anthropic_provider | `src/paa/models/anthropic_provider.py:321-322` (`if request.temperature is not | confirmed | CONFIRMED (agent-27) | OPEN |
| F-14-01 | High | security / docs | skills (usa, contracts) + config | src/paa/config.py:485-486; src/paa/skills/contracts.py:579-581; src/paa/skills/u | confirmed | CONFIRMED (agent-27) | OPEN |
| F-15-01 | High | consistency / honesty | pipelines.compose / cli / runtime | src/paa/pipelines/compose.py:948-975 (stub runner); src/paa/cli/pipeline.py:749  | confirmed | CONFIRMED (agent-27; code comment acknowledges interim state) | OPEN |
| F-15-02 | High | correctness / replay-integrity | pipelines.rpc_host | src/paa/pipelines/rpc_host.py:270 (`"ctx.use_skill": _WireMethod("use_skill", Ca | confirmed | CONFIRMED, dormant (agent-27; downgrade proposed to Medium) | OPEN |
| F-15-03 | High | consistency / audit-integrity | pipelines.builtin | src/paa/pipelines/builtin.py:1120-1126 (emission has `discriminator=f"step-{index} | confirmed | CONFIRMED (agent-27) | OPEN |
| F-15-04 | High | correctness / recovery | pipelines.builtin + ledger.replay/recove | src/paa/pipelines/builtin.py:1279-1289 (`for attempt in range(self._max_step_retri | confirmed | CONFIRMED, refined (agent-27) | OPEN |
| F-16-01 | High | consistency / audit-trail | coder pipeline door (cli/pipeline.py) +  | src/paa/cli/pipeline.py:589-596; src/paa/coder/pipeline.py:174-179, 451–464; con | confirmed | CONFIRMED (agent-27) | OPEN |
| F-16-02 (merged alias — see canonical) | High | security / policy | coder pipeline door (cli/pipeline.py) +  | src/paa/cli/pipeline.py:587 (`ToolPermissionPolicy(mode=resolved_mode)`); src/pa | confirmed | CONFIRMED (agent-27) | OPEN |
| F-17-01 (merged alias — see canonical) | High | correctness / docs | cli (doctor) + models wiring (cross-ref  | src/paa/cli/main.py:670-688 (doctor key check `os.environ.get(name) or dotenv_va | confirmed | CONFIRMED (agent-27) | OPEN |
| F-17-02 | High | correctness / reliability | cli/acp.py + acp/client.py | src/paa/cli/acp.py:202-223 (`acp.close()` only on the success path, outside any  | confirmed | CONFIRMED (agent-27) | OPEN |
| F-18-01 | High | correctness / security | paa.tui (dashboard runner + dispatcher) | src/paa/tui/runner.py:812 (`approved: bool | None = decision == "y"` | confirmed | CONFIRMED (agent-27) | OPEN |
| F-18-01 | High | correctness / security | paa.tui (dashboard runner + dispatcher) | src/paa/tui/runner.py:38 (`approved: bool | None = args.get("approved") == "y"` | confirmed | CONFIRMED (agent-27) | OPEN |
| F-18-02 | High | consistency / broken core workflow | paa.tui.chat.wiring / paa.chat.service | src/paa/tui/chat/wiring.py:132-189 (`ChatWiring.from_runtime` has no `extensions` | confirmed | CONFIRMED (agent-27) | OPEN |
| F-19-01 | High | consistency / dead-code-in-production | src/paa/observability/metrics.py; runtim | src/paa/observability/metrics.py:98-212 (declarations); src/paa/runtime.py:704 ( | confirmed | CONFIRMED (agent-27) | OPEN |
| F-19-02 | High | consistency / correctness (of the observ | src/paa/observability/runs.py; src/paa/r | src/paa/runtime.py:630-635 (start_run with no tokens/model) and src/paa/runtime.py:582-584 | confirmed | CONFIRMED (agent-27) | OPEN |
| F-20-01 | High | performance | chat.loop / storage.coldlake.signals | `src/paa/chat/loop.py:771` (`self._signals.iter_by_channel(CHAT_CHANNEL, newest_ | confirmed | CONFIRMED (agent-27) | OPEN |
| F-20-02 (merged alias — see canonical) | High | performance | chat.service / chat.session | `src/paa/chat/service.py:279` (`await self.resume_session(session_id)` inside `s | confirmed | CONFIRMED (agent-27) | OPEN |
| F-20-03 (merged alias — see canonical) | High | performance | ledger.recovery / ledger.store / ledger. | `src/paa/ledger/recovery.py:1368-1374` (`verify_all_chains()` when `verify_chain | confirmed | CONFIRMED (agent-27) | OPEN |
| F-21-01 | High | testing (parity) | src/paa/memory/facts.py | src/paa/memory/facts.py:1311-1434; tests absent from tests/memory/ (only referen | confirmed | CONFIRMED (agent-27) | OPEN |
| F-21-02 (merged alias — see canonical) | High | testing / consistency | src/paa/ledger/recovery.py, src/paa/runt | src/paa/runtime.py:719-724 (RecoveryEngine built with no `snapshotter=`); src/pa | confirmed | CONFIRMED (agent-27) | OPEN |
| F-22-01 | High | testing | storage/queue (RedisMessageQueue) + CI + | .github/workflows/ci.yml:120-209 (services: postgres, seaweedfs, rustfs — no red | confirmed | CONFIRMED (orchestrator: ci.yml + compose + agent-21 corroboration) | OPEN |
| F-23-01 | High | docs (truthfulness) | README.md / acp | README.md:263 ("No ACP server or client exists (an earlier "experimental ACP ser | confirmed | CONFIRMED (orchestrator: README lines vs src/paa/acp/) | OPEN |
| F-25-02 | High | security | validation/ast_scanner | src/paa/validation/ast_scanner.py:666 (rules fire only on `Call` nodes whose | confirmed | CONFIRMED (orchestrator: aliases map covers import-only) | OPEN |
| F-25-03 | High | security | validation/ast_scanner | src/paa/validation/ast_scanner.py:639-647 (wildcard import → MEDIUM | confirmed | CONFIRMED (orchestrator: wildcard verdict pinned by test suite) | OPEN |
| F-26-01 | High | correctness / audit truthfulness | pipelines/builtin + ledger | src/paa/pipelines/builtin.py:1038-1073 (retry loop restarts `attempt` at 0; EXECUT | confirmed | CONFIRMED (orchestrator: attempt=0 dedupe + attempts ceiling at recovery.py:1431) | OPEN |
| F-26-02 | High | consistency / docs-vs-code | ledger/recovery + runtime wiring | src/paa/ledger/recovery.py:979-1023 (`RecoveryEngine.checkpoint` — only writer o | confirmed | CONFIRMED (agent-27) | OPEN |
| F-26-04 | High | correctness / security / audit truthfuln | agents/policy + ledger/mandate + orchest | src/paa/agents/policy.py:267-278 (`_rule_cache` set once, never invalidated), sr | confirmed | CONFIRMED (agent-27) | OPEN |
| F-26-09 | High | performance / reliability | ledger/store + recovery + runtime/cli wi | src/paa/ledger/store.py:447-458 (`verify_all_chains` — DISTINCT over whole table | confirmed | CONFIRMED (agent-27) | OPEN |
| F-26-11 | High | consistency / correctness | ledger/recovery + storage/queue + daemon | src/paa/ledger/recovery.py:1043-1082 (sweep, no lock), :1401–1434 (`_requeue` —  | confirmed | CONFIRMED (orchestrator: no lock in sweep; get_lock unwired) | OPEN |
| F-26-15 | High | security / verification integrity | attest/bundle + attest/verify | src/paa/attest/bundle.py:825-860 (row accepted if `evidence_sha256` names any bl | confirmed | CONFIRMED (orchestrator: verify.py checks hash-to-name only) | OPEN |
| F-26-16 | High | correctness / consistency | ledger/recovery | src/paa/ledger/recovery.py:1117-1136 (coder-lineage branch closes every outcome- | confirmed | CONFIRMED (orchestrator: no liveness/lease marker in sweep) | OPEN |
| F-01-01 | Medium | testing / consistency | src/paa_pipeline, tests/conventions | tests/conventions/test_import_conventions.py:81 (`PACKAGE_ROOT = Path(paa.__file | confirmed | not individually verified | OPEN |
| F-01-02 | Medium | consistency / architecture | src/paa/config.py, src/paa/ledger/replay | src/paa/config.py:369-374 (function-local import; comment: "a module-level impor | confirmed | not individually verified | OPEN |
| F-01-04 | Medium | docs | docs/architecture/ | docs/architecture/overview.md:6 ("roughly 28,000 lines with ~755 tests" — actual | confirmed | not individually verified | OPEN |
| F-02-02 (merged alias — see canonical) | Medium | consistency | pipelines/builtin + ledger/replay | src/paa/pipelines/builtin.py:1118-1126 (CRITIQUE_CONCLUDED emitted without `attempt`) | confirmed | not individually verified | OPEN |
| F-02-03 | Medium | correctness (idempotency) | pipelines/builtin `_execute_steps` + rec | src/paa/pipelines/builtin.py:1224-1241 (`for attempt in range(self._max_step_retries + 1)`) | likely | not individually verified | OPEN |
| F-02-07 | Medium | consistency | thread/engine | src/paa/thread/engine.py:687-693 (docstring: "Stateless between calls… so two pr | confirmed | not individually verified | OPEN |
| F-03-02 | Medium | security / consistency | paa.ledger.events, paa.ledger.store | src/paa/ledger/events.py:119-128 (digest material: only `prev`, `correlation_id` | confirmed | not individually verified | OPEN |
| F-03-03 | Medium | correctness / reliability | paa.ledger.replay | src/paa/ledger/replay.py:265 (`TaskPhase(payload.get("resume_phase", ...))` — Va | confirmed | not individually verified | OPEN |
| F-03-04 (merged alias — see canonical) | Medium | consistency / reliability | paa.pipelines.builtin ↔ paa.ledger.store | src/paa/pipelines/builtin.py:1279-1289 (`for attempt in range(self._max_step_retri | likely | not individually verified | OPEN |
| F-03-05 | Medium | consistency | paa.ledger.store, paa.ledger.events | src/paa/ledger/events.py:266-271 (`BLOB_THRESHOLD_BYTES` stated as the payload r | confirmed | not individually verified | OPEN |
| F-04-03 (merged alias — see canonical) | Medium | performance | ledger.recovery, ledger.store, ledger.re | `src/paa/ledger/recovery.py:1368-1374` (`verify_all_chains()` on every sweep; `v | confirmed | not individually verified | OPEN |
| F-04-04 | Medium | correctness / robustness | ledger.store | `src/paa/ledger/store.py:92` (`self.latest_event_type = EventType(row["latest_ev | confirmed | not individually verified | OPEN |
| F-04-05 | Medium | correctness | ledger.replay | `src/paa/ledger/replay.py:266-273` (`int(payload.get("step_index"))` at 222), `2 | confirmed | not individually verified | OPEN |
| F-04-06 | Medium | correctness / concurrency | ledger.recovery | `src/paa/ledger/recovery.py:1263` (`_requeue` unconditional — the `_record_sweep | confirmed | not individually verified | OPEN |
| F-04-07 | Medium | security / consistency | ledger.recovery | `src/paa/ledger/recovery.py:1173-1183` (`chain_problems` recorded, logged, never | confirmed | not individually verified | OPEN |
| F-05-03 | Medium | security | agents/policy.py (LOCKDOWN check) + sand | src/paa/agents/policy.py:86-88 (`_NET_PATTERNS = requests\.|urllib|httpx\.|socke | confirmed | not individually verified | OPEN |
| F-05-04 | Medium | security/consistency | ledger/mandate.py consumers (runtime.py, | src/paa/ledger/mandate.py:161-162 (Scope: workspace, permission_mode, budget, pi | confirmed | not individually verified | OPEN |
| F-05-05 | Medium | security/consistency | ledger/mandate.py + runtime.py + orchest | src/paa/runtime.py:327-335 (the only hash comparison, in `submit`); src/paa/daem | confirmed | not individually verified | OPEN |
| F-05-06 | Medium | security/auditing | agents/orchestrator.py + api/app.py (+ c | src/paa/agents/orchestrator.py:786-857 (`clear_human_gate` payload = `{resume_ph | confirmed | not individually verified | OPEN |
| F-05-07 (merged alias — see canonical) | Medium | security/attestation | attest/bundle.py + observe/bundle.py | src/paa/attest/bundle.py:465-506 (`_observe_evidence` checks phase/tier/resume o | confirmed | not individually verified | OPEN |
| F-05-08 | Medium | auditing/consistency | coder/pipeline.py + cli/pipeline.py | src/paa/cli/pipeline.py:589-596 (facade built with `call_journal` but no `tool_j | confirmed | not individually verified | OPEN |
| F-06-01 | Medium | security / consistency (effective-vs-req | paa.sandbox.wsl_backend | src/paa/sandbox/wsl_backend.py:128-129 (static `isolation_level`), 310–323 (unsh | confirmed | CONFIRMED (agent-27 spot) | OPEN |
| F-06-02 | Medium | security (shell command construction) | paa.sandbox.wsl_backend | src/paa/sandbox/wsl_backend.py:329-331 (`env_assignments = " ".join(f"{k}={_shel | confirmed | not individually verified | OPEN |
| F-06-03 | Medium | security / resource-limit correctness | paa.sandbox.docker_backend, paa.sandbox. | src/paa/sandbox/docker_backend.py:1453 + 1549–1557 (`docker logs` read whole via | confirmed | not individually verified | OPEN |
| F-06-04 | Medium | security / robustness (resource-limit by | paa.skills.adapters.mcp (SandboxedMcpCli | src/paa/skills/adapters/mcp.py:351 (`self._buffer += chunk`), 336–356 (read loop | confirmed | not individually verified | OPEN |
| F-06-10 | Medium | testing | paa.sandbox.wsl_backend, tests/sandbox | tests/sandbox/test_wsl_backend.py:1-33 (whole file asserts `describe()` only); t | confirmed | not individually verified | OPEN |
| F-06-12 | Medium | security / consistency (wave-1 cross-ref | paa.agents.policy, paa.agents.reasoning, | src/paa/sandbox/base.py:8-12 ("The policy layer is expected to refuse high-risk  | confirmed | not individually verified | OPEN |
| F-07-02 | Medium | correctness | memory/creator.py (consumed by chat + mc | src/paa/chat/loop.py:672-700 and src/paa/mcp/server.py:1002-1017 call `process_sig | confirmed | not individually verified | OPEN |
| F-07-03 | Medium | correctness / consistency | memory/contradiction.py + memory/facts.p | src/paa/memory/contradiction.py:151-163 (`find_incumbents` SELECT — selects `las | confirmed | not individually verified | OPEN |
| F-07-04 | Medium | correctness / roadmap gap | memory/contradiction.py | src/paa/memory/contradiction.py:275-340 (`resolve`); buffer schema src/paa/stora | confirmed | not individually verified | OPEN |
| F-07-05 | Medium | consistency (replayability) | memory/contradiction.py + memory/creator | src/paa/memory/contradiction.py:251-255 (in-place `UPDATE ... SET initial_confid | likely | not individually verified | OPEN |
| F-07-06 | Medium | correctness (backend-switch survivabilit | memory/creator.py | src/paa/memory/creator.py:1479-1521 (`_claim`: SELECT + conditional executemany, | likely | not individually verified | OPEN |
| F-07-07 | Medium | correctness / growth | memory/domains.py + memory/decay.py | src/paa/memory/domains.py:139-141 (WORKING λ=0, floor 0.0), 171–177 (TASK, SESSI | confirmed | not individually verified | OPEN |
| F-07-08 | Medium | consistency (provenance) | memory/curator.py | src/paa/memory/curator.py:311-391 (merge picks survivor, absorbs use_count/creat | confirmed | not individually verified | OPEN |
| F-08-02 | Medium | correctness / robustness | src/paa/context/budget.py, src/paa/confi | src/paa/context/budget.py:73-97 (`CharEstimator`, `math.ceil(len(text)/4.0)`), b | confirmed | not individually verified | OPEN |
| F-08-03 | Medium | correctness / consistency (roadmap gap s | src/paa/context/gatherer.py + src/paa/pi | src/paa/context/gatherer.py:607-618 (`_route` returns the directive); src/paa/pi | confirmed | not individually verified | OPEN |
| F-08-04 | Medium | correctness / auditability | src/paa/context/gatherer.py | src/paa/context/gatherer.py:242-278 (`_rank_key`: tier 0 = any slot resolver, ti | confirmed | not individually verified | OPEN |
| F-08-05 | Medium | security / consistency | src/paa/agents/reasoning.py, src/paa/cha | src/paa/agents/reasoning.py:217-225 (`_prompt`: `rendered = "\n".join(f"- {e.get | confirmed | not individually verified | OPEN |
| F-09-03 | Medium | correctness / consistency | storage.queue (SqliteDistributedLock ove | src/paa/storage/queue/sqlite_backend.py:725 (`from_iso(row["expires_at"]) > now`) and  | confirmed | not individually verified | OPEN |
| F-09-04 | Medium | consistency | storage.relational (shared serializer) + | src/paa/storage/relational/database.py:657-659 (`dumps`, implicit `allow_nan=Tru | confirmed | not individually verified | OPEN |
| F-09-05 | Medium | correctness / reliability | storage.relational.migrations | src/paa/storage/relational/migrations.py:2243-2245 (residual named in code: "The | confirmed | not individually verified | OPEN |
| F-09-10 | Medium | testing | tests/storage | tests/storage/test_postgres_contract.py:121-291 (covers `LedgerStore` and `FactR | confirmed | not individually verified | OPEN |
| F-10-03 | Medium | correctness | storage.vector.numpy_backend | `src/paa/storage/vector/numpy_backend.py:239-251` (mutation loop; crash at `:247 | confirmed | not individually verified | OPEN |
| F-10-04 | Medium | reliability | storage.vector.numpy_backend | `src/paa/storage/vector/numpy_backend.py:493-538` (`_flush_one` whole-file `os.r | confirmed | not individually verified | OPEN |
| F-10-05 | Medium | reliability / ux | storage.vector factory + runtime wiring | `src/paa/storage/vector/__init__.py:133-139` (auto picks by importability only)  | confirmed | not individually verified | OPEN |
| F-10-06 | Medium | consistency | agents.context_agents vs coder.runtime_t | `src/paa/agents/context_agents.py:273-284` (hydration filters `superseded_by IS  | confirmed | not individually verified | OPEN |
| F-11-03 | Medium | consistency | `paa.memory.curator` | `src/paa/memory/curator.py:292-315` (raw `DELETE`/`COUNT` on `hot_serving_relati | confirmed | not individually verified | OPEN |
| F-11-04 | Medium | correctness/parity | `paa.storage.graph.kuzu_backend` | `src/paa/storage/graph/kuzu_backend.py:296-309` (MERGE matched on endpoints+type | confirmed | not individually verified | OPEN |
| F-11-05 | Medium | correctness/fallback-degradation | `paa.storage.graph.sqlite_backend` | `src/paa/storage/graph/sqlite_backend.py:338-357` and `:374-394` (str `start_id` | suspected | not individually verified | OPEN |
| F-11-06 | Medium | performance/robustness | `paa.storage.graph.kuzu_backend` | `src/paa/storage/graph/kuzu_backend.py:472-479` (untyped var-length `*1..{hops}` | likely | not individually verified | OPEN |
| F-12-03 (merged alias — see canonical) | Medium | consistency | storage.queue + storage.relational | src/paa/storage/queue/sqlite_backend.py:207-256 (claim: select then `_MARK_CLAIM | confirmed | not individually verified | OPEN |
| F-12-04 (merged alias — see canonical) | Medium | consistency / durability | memory.decay + cold lake write ordering | src/paa/memory/decay.py:274-277 (`report.archived += await self._archive_batch(d | confirmed | not individually verified | OPEN |
| F-13-02 | Medium | correctness / performance | models/anthropic_provider | `src/paa/models/anthropic_provider.py:183-212` (body built once at :183-184, re- | confirmed | not individually verified | OPEN |
| F-13-03 (merged alias — see canonical) | Medium | correctness / docs | models/anthropic_provider, models/gemini | `src/paa/models/anthropic_provider.py:124-132` and `:117-118`; `src/paa/models/g | confirmed | not individually verified | OPEN |
| F-13-04 | Medium | security / consistency | models/router | `src/paa/models/router.py:437` and `:455` (`permission_mode: PermissionMode = Pe | confirmed | not individually verified | OPEN |
| F-13-05 (merged alias — see canonical) | Medium | observability / consistency | models/router, models/base | `src/paa/models/router.py:129-143` (`ProviderUsage`, "consumed by the observabil | confirmed | not individually verified | OPEN |
| F-13-06 | Medium | security / privacy | models/registry, models/__init__ | `src/paa/models/__init__.py:136-153` (fast paths pass `settings.local_base_url`  | confirmed | not individually verified | OPEN |
| F-14-02 | Medium | security | skills (usa/secrets/native) | src/paa/skills/usa.py:119-125; src/paa/skills/secrets.py:468-495 (checks only `Pe | confirmed | not individually verified | OPEN |
| F-14-03 | Medium | correctness / security | skills/registry | src/paa/skills/registry.py:100-207 (132–145 same-version no-op; 184–200 in-place | confirmed | not individually verified | OPEN |
| F-14-03 | Medium | correctness / security | skills/registry | src/paa/skills/registry.py:127-253 (163–190 same-version content-compare, rewrite on change; 229–245 in-place | confirmed | not individually verified | OPEN |
| F-14-03 | Medium | correctness / security | skills/registry | src/paa/skills/registry.py:127-264 (163–190 same-version content-compare, rewrite on change; 229–245 in-place | confirmed | not individually verified | PARTIAL — same-version half FIXED by PR #524 / issue #340 (content compared, row rewritten on change); the downgrade guard is still open |
| F-14-04 | Medium | security / roadmap gap | mcp/server | src/paa/mcp/server.py:858 (`_policy_ceiling` returns `_READ_CAPS` only under | confirmed | not individually verified | OPEN |
| F-14-05 | Medium | robustness | skills/adapters/mcp (client) | src/paa/skills/adapters/mcp.py:358 (`self._buffer += chunk`, no cap); 350–412 (` | confirmed | not individually verified | OPEN |
| F-14-06 | Medium | correctness / security | skills/usa + chat/extensions (render) | src/paa/skills/usa.py:289-301 (returns `ok=True`, `output_valid=False`, output c | confirmed | not individually verified | OPEN |
| F-14-07 | Medium | docs / consistency | skills/secrets vs skills/adapters/mcp | src/paa/skills/secrets.py:18-23 ("The sandbox is never given the secret … never  | confirmed | not individually verified | OPEN |
| F-15-07 | Medium | security / policy | pipelines.builtin / rpc_host | src/paa/pipelines/builtin.py:977-996 (commit = grant check + MUTATION_COMMITTED  | confirmed | not individually verified | OPEN |
| F-15-05 | Medium | security / policy | pipelines.compose / runtime | src/paa/runtime.py:826-832 (`run_composition(...)` without `allowed=`); contrast | confirmed | not individually verified | OPEN |
| F-15-06 | Medium | reliability | pipelines.packages + registry | src/paa/pipelines/packages.py:1434-1455 (`_stage`: `shutil.rmtree(target)` → `mk | confirmed | not individually verified | OPEN |
| F-15-08 | Medium | correctness / resource-limits | pipelines.base / builtin / compose | src/paa/pipelines/base.py:328-343 (`RunLimits` docstring claims "the facade's bu | confirmed | not individually verified | OPEN |
| F-16-03 | Medium | correctness / reliability | coder/session.py | src/paa/coder/session.py:215-221 (`Session.resume` → `Turn.from_json`), :54–81 ( | confirmed | CONFIRMED (agent-27) | OPEN |
| F-16-04 | Medium | correctness / honesty (verification evid | coder/loop.py, coder/pipeline.py, coder/ | src/paa/coder/loop.py:184-198 (`is_final` ⇒ `model_finished`); src/paa/coder/pip | confirmed | CONFIRMED (agent-27) | OPEN |
| F-17-03 | Medium | ux / consistency | cli/main.py (doctor et al.) vs serve/ini | src/paa/cli/main.py:873-874 (`doctor` calls `get_settings()` unguarded), main.py | confirmed | not individually verified | OPEN |
| F-17-04 | Medium | consistency / correctness | cli/main.py, cli/pipeline.py | src/paa/cli/main.py:333-338 (submit prints yellow `phase:` + error, raises nothi | confirmed | not individually verified | OPEN |
| F-17-05 | Medium | correctness / operations | cli/main.py serve + daemon.py | src/paa/cli/main.py:1320-1341 (serve: settings → bind → build → `daemon.start()` → | confirmed | not individually verified | OPEN |
| F-18-03 | Medium | security / ux | paa.tui.chat.screens / paa.tui.chat.cons | src/paa/tui/chat/screens.py:1485 (`await self.service.install(skill, allow_unver | confirmed | not individually verified | OPEN |
| F-18-04 | Medium | security | paa.tui.chat.plain | src/paa/tui/chat/plain.py:330-341 (`sink` -> `self._write_raw(sanitize(delta))`  | confirmed | not individually verified | OPEN |
| F-18-05 | Medium | consistency | paa.tui.chat.app | src/paa/tui/chat/app.py:791-846:786-841 (`switch_session` clears the stream without chec | confirmed | not individually verified | OPEN |
| F-18-05 | Medium | consistency | paa.tui.chat.app | src/paa/tui/chat/app.py:763-818 (`switch_session` clears the stream without chec | confirmed | not individually verified | OPEN |
| F-18-06 | Medium | performance | paa.tui.chat.screens | src/paa/tui/chat/screens.py:449-452 (`on_input_changed` -> `run_worker(self.refr | confirmed | not individually verified | OPEN |
| F-18-07 (merged alias — see canonical) | Medium | performance | paa.chat.service / paa.chat.session | src/paa/chat/service.py:279 (`await self.resume_session(session_id)` at the top  | confirmed | not individually verified | OPEN |
| F-18-08 | Medium | correctness / policy | paa.chat.loop | src/paa/chat/loop.py:757 (`del role, budget` — `facade.think(prompt, budget=faca | confirmed | not individually verified | OPEN |
| F-18-10 | Medium | threading | paa.tui.runner | src/paa/tui/runner.py:522-551 (`_read_line`: `asyncio.wait_for(..., timeout=REFR | confirmed | not individually verified | OPEN |
| F-18-12 | Medium | robustness / ux | paa.tui.chat.screens / app | src/paa/tui/chat/screens.py:197 (`run_worker(setup_session())`, no error guard:  | likely | not individually verified | OPEN |
| F-19-03 | Medium | correctness (tamper-evidence verdict) | src/paa/recorder/record.py | src/paa/recorder/record.py:659-669 (problem→flag classification by keyword subst | confirmed | not individually verified | OPEN |
| F-19-04 | Medium | security / consistency | src/paa/cli/record.py vs src/paa/cli/obs | src/paa/cli/record.py:182-188 (no reserved-key filter) and src/paa/recorder/core.py:293:292 (`e | confirmed | not individually verified | OPEN |
| F-19-05 | Medium | robustness | src/paa/recorder/record.py; src/paa/reco | src/paa/recorder/record.py:292-327 (`window = min(size, 1 << 20)`; the `rsplit`  | confirmed | not individually verified | OPEN |
| F-19-06 | Medium | security (tamper-evidence claim) | src/paa/recorder/record.py; src/paa/reco | src/paa/recorder/proxy.py:36-41 ("a hostile local writer breaks only visibly");  | confirmed | not individually verified | OPEN |
| F-19-07 | Medium | correctness (health/diagnostics) | src/paa/api/app.py; src/paa/daemon.py; s | src/paa/api/app.py:94 (`status="ok"` hardcoded) and src/paa/api/app.py:97-109 (backends repor | confirmed | not individually verified | OPEN |
| F-19-08 | Medium | security (sensitive leakage into logs/ev | src/paa/recorder/proxy.py; src/paa/recor | src/paa/recorder/proxy.py:284-287 (`tool_call` journals arguments, each value ca | confirmed | not individually verified | OPEN |
| F-20-04 | Medium | performance | chat.loop / memory.facts | `src/paa/chat/loop.py:810-816` (loop over `_recall_probes(query)`, each probe a  | confirmed | not individually verified | OPEN |
| F-20-05 (merged alias — see canonical) | Medium | performance / consistency | memory.curator / memory.decay / storage. | `src/paa/memory/curator.py:454-527` (`_phase_reconcile_vectors` fetches the live | confirmed | not individually verified | OPEN |
| F-20-06 (merged alias — see canonical) | Medium | performance / ux | tui.chat.widgets / tui.chat.app | `src/paa/tui/chat/widgets.py:609-616` (`_append_block` — `self._blocks.append(bl | confirmed | not individually verified | OPEN |
| F-20-07 | Medium | consistency / performance (orphan accumu | storage.coldlake.signals / memory.creato | `src/paa/storage/coldlake/signals.py:106-112` (module-claimed contract: "a worke | confirmed | not individually verified | OPEN |
| F-20-12 | Medium | testing | tests (whole tree) | grep over `tests/` for `benchmark|performance|10_000|scale` returns only inciden | confirmed | not individually verified | OPEN |
| F-21-03 | Medium | testing | src/paa/sandbox/wsl_backend.py | tests/sandbox/test_wsl_backend.py:1-33 (single test `test_the_wsl_backend_says_i | confirmed | not individually verified | OPEN |
| F-21-04 | Medium | testing | src/paa/ledger/replay.py | tests/ledger/test_replay.py:23-30 (`make` passes `payload={}`), 246-298 (the pro | confirmed | not individually verified | OPEN |
| F-21-05 (merged alias — see canonical) | Medium | testing (parity) | src/paa/storage/queue/redis_backend.py | tests/storage/test_queue.py:718-731 (skip without `redis://127.0.0.1:6379`), 734 | confirmed | not individually verified | OPEN |
| F-21-06 | Medium | testing (parity) | src/paa/memory/* | tests/memory/ has no conftest.py; every file uses the root `db` fixture (tests/c | confirmed | not individually verified | OPEN |
| F-21-07 | Medium | testing | tests/memory/test_touch_unification.py ( | tests/memory/test_touch_unification.py:42-48 (`inspect.signature` asserts `param | confirmed | not individually verified | OPEN |
| F-22-02 | Medium | testing / consistency | CI + packaging | pyproject.toml:10 (`requires-python = ">=3.11"`), :194 (mypy `python_version = " | confirmed | not individually verified | OPEN |
| F-22-03 | Medium | testing | CI + sandbox/_win32 | .github/workflows/ci.yml:93,578,649,729,780,838,970 (`runs-on: ubuntu-latest` — the only platform) | confirmed | not individually verified | OPEN |
| F-22-04 | Medium | consistency | packaging + deployment images | pyproject.toml:7 (`version = "4.1.0"`) vs `src/paa/__init__.py:10` (`__version__ = "4.1.0"`) | confirmed | not individually verified | OPEN |
| F-22-05 | Medium | dependency compatibility / reproducibili | pyproject + CI + Dockerfile wheelhouse | pyproject.toml:20-33 (core deps: `pydantic>=2.9`, `pydantic-settings>=2.6`, `aio | confirmed | not individually verified | OPEN |
| F-22-06 | Medium | testing / deployment | deploy/worker, deploy/toolbox, CI | .github/workflows/ci.yml:581-622 (embed-image job builds only `Dockerfile` and ` | confirmed | not individually verified | OPEN |
| F-22-07 | Medium | testing | tests/deployment + CI | tests/deployment/test_compose_config.py:15-18 ("No YAML parser is needed — and n | confirmed | not individually verified | OPEN |
| F-23-02 | Medium | docs (staleness/consistency) | docs/ROADMAP.md | docs/ROADMAP.md:30-35 (measured at `4ac96db`: "about 52,000 lines of source, 3,1 | confirmed | not individually verified | OPEN |
| F-23-03 | Medium | docs (consistency) | README.md / docs/README.md | README.md:342 ("The CLI includes `paa submit/run/status/ledger/recover/gate/doct | confirmed | not individually verified | OPEN |
| F-23-04 | Medium | docs (consistency/links) | docs/adr/README.md, AGENTS.md, docs/READ | docs/adr/README.md:22-39 (links to 0001–0007, 0009, 0011–0014, 0016–0018 bodies  | confirmed | not individually verified | OPEN |
| F-23-05 | Medium | docs (duplication/hygiene) | docs/plans, docs/plans and audits | docs/plans/archive/w3-w5.md == "docs/plans/archive/w3-w5.md" (901 LOC, byte-identical | confirmed | not individually verified | OPEN |
| F-23-06 | Medium | docs (staleness) | docs/architecture/repository-map.md | :108 (CLI row lists "version, submit, run, status, ledger, gate, recover, doctor | confirmed | not individually verified | OPEN |
| F-23-07 | Medium | docs (contradiction) | docs/security/security-model-and-trust-b | :182–184 ("**Observability is untested.** Metrics/tracing code exists but is nev | confirmed | not individually verified | OPEN |
| F-23-08 | Medium | docs (contradiction) | docs/runtime/background-jobs-and-events. | docs/runtime/background-jobs-and-events.md:20 (table row: "Maintenance | 6h | `D | confirmed | not individually verified | OPEN |
| F-23-10 | Medium | docs (dated-proposal reads as current) | docs/plans/2026-11-27-polish-roadmap.md | docs/plans/2026-11-27-polish-roadmap.md:3 ("Status: DESIGN. No production code." | confirmed | not individually verified | OPEN |
| F-23-11 | Medium | docs (config completeness) | docs/operations/configuration-and-enviro | src/paa/config.py:423-424 (`require_explicit_mandate: bool = False`, comment nam | confirmed | not individually verified | OPEN |
| F-24-01 | Medium | docs | docs/ROADMAP.md | `docs/ROADMAP.md:43-57` (the "Not true yet" list), stale snapshot at `docs/ROADM | confirmed | not individually verified | OPEN |
| F-24-02 | Medium | docs | docs/VISION.md Horizon 0 | `docs/VISION.md:231` ("…a router-backed coder loop; an experimental ACP server." | confirmed | not individually verified | OPEN |
| F-24-03 | Medium | docs | README.md | `README.md:263` ("No ACP server or client exists … ACP v1 is planned for W7"), ` | confirmed | not individually verified | OPEN |
| F-24-07 | Medium | consistency | src/paa/models ↔ budget/ledger | `src/paa/models/base.py:511-519` (`ModelResponse.prompt_tokens` / `completion_to | confirmed | not individually verified | OPEN |
| F-24-08 | Medium | correctness / consistency | src/paa/pipelines/compose.py (hierarchy/ | `src/paa/pipelines/compose.py:948-975` — `default_host_runners` returns, for eve | confirmed | not individually verified | OPEN |
| F-24-09 (merged alias — see canonical) | Medium | consistency / roadmap | src/paa/ledger/recovery.py ↔ runtime com | `src/paa/ledger/recovery.py:47` ("WorkspaceSnapshotter" export), `:62` (protocol | confirmed | not individually verified | OPEN |
| F-25-04 | Medium | security | validation/ast_scanner | src/paa/validation/ast_scanner.py:125-176 (`_DEFAULT_DENIED_MODULES` lists | confirmed | not individually verified | OPEN |
| F-25-05 | Medium | security / correctness | validation/schema_validator + engine | src/paa/validation/schema_validator.py:483-485 (`check` calls | confirmed | not individually verified | OPEN |
| F-25-06 | Medium | correctness / security | validation/schema_validator + core/json_ | src/paa/core/json_schema.py:269-271 (`_KIND_TYPE` accepts **any** string); | confirmed | not individually verified | OPEN |
| F-25-07 | Medium | correctness | validation/patch | src/paa/validation/patch.py:392-409 (the `line.startswith("--- ")` check runs | confirmed | not individually verified | OPEN |
| F-25-08 | Medium | consistency | validation/engine + runtime | src/paa/runtime.py:119-125 (adapter builds `ValidationArtifact` from five keys | confirmed | not individually verified | OPEN |
| F-25-09 | Medium | correctness | validation/engine + coder/fs_write_tools | src/paa/pipelines/builtin.py:1224-1241 (retry loop re-executes against the mutated | confirmed | not individually verified | OPEN |
| F-25-10 | Medium | security / correctness | agents/policy (ADR-0035 enforcement) | src/paa/agents/policy.py:52 (pattern), :85-98 + :374-393 (`_flatten` | confirmed | not individually verified | OPEN |
| F-26-03 | Medium | consistency / roadmap gap | memory + storage/graph | src/paa/storage/graph/base.py:328 / kuzu_backend.py:326 / src/paa/storage/graph/sqlite_backend.py:185  | confirmed | not individually verified | OPEN |
| F-26-05 | Medium | audit truthfulness | storage/vector + agents/context_agents | `src/paa/storage/vector/__init__.py:133-152` (`vector.fallback_to_numpy` log only) | confirmed | not individually verified | OPEN |
| F-26-06 | Medium | security / audit truthfulness | models/router + ledger/mandate | src/paa/models/router.py:437, 443 (`permission_mode: PermissionMode = Permission | confirmed | not individually verified | OPEN |
| F-26-07 | Medium | audit truthfulness / consistency | pipelines/builtin + orchestrator + daemo | src/paa/pipelines/builtin.py:1071-1138 (no CancelledError arm — contrast coder/loo | confirmed | not individually verified | OPEN |
| F-26-08 | Medium | reliability | storage/queue + daemon | src/paa/storage/queue/sqlite_backend.py:341-381 and redis_backend.py:429+ (imple | confirmed | not individually verified | OPEN |
| F-26-10 | Medium | performance / correctness | ledger/events + pipelines/builtin | src/paa/ledger/events.py:271, 440–463 (`BLOB_THRESHOLD_BYTES`, `maybe_blob_paylo | confirmed | not individually verified | OPEN |
| F-26-13 | Medium | security | chat/extensions + skills/registry | src/paa/chat/extensions.py:660-712 (`activate` → `_activate_staged` rebuilds the | confirmed | not individually verified | OPEN |
| F-26-14 | Medium | security | skills/adapters/claw_hub + sandbox/subpr | src/paa/skills/adapters/claw_hub.py:557-563 (declares `read_only_mounts`), src/p | confirmed | not individually verified | OPEN |
| F-27-01 | Medium | audit-process | /tmp/paa-full-audit/agents, PROGRESS.md | PROGRESS.md:26-30 (agents 22–26 IN_PROGRESS); `ls agents/` shows 21 reports | confirmed | not individually verified | OPEN |
| F-27-02 | Medium | security / consistency | src/paa/agents/policy.py | src/paa/agents/policy.py:397-400 (`float(s.get("risk_profile", 0.0)) >= self._se | confirmed | not individually verified | OPEN |
| F-01-03 | Low | consistency / packaging | src/paa/docssite, pyproject.toml | src/paa/docssite/render.py:30 (`from markdown_it import MarkdownIt`, module scop | confirmed | not individually verified | OPEN |
| F-01-05 | Low | consistency | src/paa/pipelines | src/paa/pipelines/base.py:404-405 ("``requires_runtime`` — the facade's version, | confirmed | not individually verified | OPEN |
| F-01-06 | Low | correctness / robustness | src/paa_pipeline | src/paa_pipeline/client.py:691-692 (`run_task`/`ctx` single slots), :823-840 (`p | confirmed | not individually verified | OPEN |
| F-01-08 | Low | docs / architecture | docs/architecture/overview.md | docs/architecture/overview.md:225 ("sandbox/ <- core errors/types; validation (a | confirmed | not individually verified | OPEN |
| F-02-04 | Low | correctness | agents/delegation | src/paa/agents/delegation.py:104-113 (`projected = self._node_count + 1` on ever | confirmed | not individually verified | OPEN |
| F-02-05 | Low | roadmap gap | thread/engine + thread/record + cli/thre | src/paa/thread/record.py:71-80 (`ThreadStatus`); src/paa/thread/engine.py:1254-1260 | confirmed | not individually verified | OPEN |
| F-02-06 | Low | consistency | thread/engine + thread/journal | src/paa/thread/engine.py:1073-1094 (journal `segment_started` → `open_segment` → ` | confirmed | not individually verified | OPEN |
| F-02-08 | Low | consistency | agents/orchestrator | src/paa/agents/orchestrator.py:646-662 (`STATE_ROLLBACK_TRIGGERED`, `attempt=0`, | confirmed | not individually verified | OPEN |
| F-02-09 (merged alias — see canonical) | Low | correctness | agents/policy | src/paa/agents/policy.py:208 (`self._rule_cache: … | None = None`), 267–278 (`_l | confirmed | not individually verified | OPEN |
| F-02-10 | Low | consistency (migration edge) | agents/orchestrator | src/paa/agents/orchestrator.py:853-868 (release emits `attempt=state.attempts`,  | likely | not individually verified | OPEN |
| F-02-11 | Low | improvement | thread/handoff + cli/thread | src/paa/thread/handoff.py:298-323 (`read_packet`) and docstring claim at 8–11 (" | confirmed | not individually verified | OPEN |
| F-02-12 | Low | correctness | agents/orchestrator | src/paa/agents/orchestrator.py:527-550 (`except PaaError` around the pipeline dr | likely | not individually verified | OPEN |
| F-02-13 | Low | testing | tests/agents, tests/effects, tests/threa | tests/agents/test_orchestrator.py:1314-1328:1313-1327 (`TestResume` runs the task once and | confirmed | not individually verified | OPEN |
| F-03-06 | Low | robustness / consistency | paa.ledger.store, paa.ledger.recovery | src/paa/ledger/store.py:92 (`EventType(row["latest_event_type"])` in `Correlatio | confirmed | not individually verified | OPEN |
| F-03-07 | Low | correctness | paa.ledger.replay, paa.context.allocator | src/paa/ledger/replay.py:180-184 (`updates["modality"] = event.execution_mode`,  | confirmed | not individually verified | OPEN |
| F-03-08 (merged alias — see canonical) | Low | reliability | paa.ledger.recovery, paa.ledger.store | src/paa/ledger/recovery.py:1043 (`boot_sweep(*, limit: int = 1000)`), :1060–1061 | confirmed | not individually verified | OPEN |
| F-04-08 | Low | consistency / testing | ledger.store, ledger.replay | `src/paa/ledger/store.py:608-634` (`save_snapshot` — no callers in `src`; only t | confirmed | not individually verified | OPEN |
| F-04-09 | Low | consistency | ledger.recovery, coder.journal | `src/paa/ledger/recovery.py:675-690` (`_payload_text(payload, "session_id")` on  | confirmed | not individually verified | OPEN |
| F-04-10 | Low | consistency / roadmap gap | ledger.replay, ledger.recovery, memory.t | `src/paa/ledger/replay.py:466-537` (`apply_tier_event` — consumers are tests onl | confirmed | not individually verified | OPEN |
| F-04-11 | Low | performance | ledger.recovery, memory.tier | `src/paa/ledger/recovery.py:1094` (`project()` reads the whole tier lineage), `1 | confirmed | not individually verified | OPEN |
| F-04-12 | Low | correctness | ledger.recovery | `src/paa/ledger/recovery.py:1926` (`"restored_step_index": min(projection.comple | confirmed | not individually verified | OPEN |
| F-05-09 | Low | consistency | coder/runtime_tools.py + memory/touch.py | src/paa/coder/runtime_tools.py:86-97 (`recall_facts` in `READ_ONLY_TOOLS`) and : | confirmed | not individually verified | OPEN |
| F-05-10 | Low | security | agents/policy.py + core/types.py | src/paa/core/types.py:570-571 (SAFE excludes FILE_DELETE/SCHEMA_MIGRATE/EXTERNAL | confirmed | not individually verified | OPEN |
| F-05-11 (merged alias — see canonical) | Low | correctness/robustness | agents/policy.py | src/paa/agents/policy.py:208 (`_rule_cache`), 267-278 (`_load_rules` returns the | confirmed | not individually verified | OPEN |
| F-05-12 | Low | consistency | core/types.py | src/paa/core/types.py:547-550 (property: "every mutating call needs explicit hum | confirmed | not individually verified | OPEN |
| F-05-13 | Low | security | api/app.py + ledger/mandate.py | src/paa/api/app.py:342-345 (`basis=MandateBasis(body.basis)` — client-chosen); s | confirmed | not individually verified | OPEN |
| F-06-05 | Low | security / consistency | paa.sandbox.base | src/paa/sandbox/base.py:365-372 (`if len(self.env) > 40 and "SYSTEMROOT" in uppe | confirmed | not individually verified | OPEN |
| F-06-06 | Low | security (path containment / TOCTOU) | paa.sandbox.base, paa.sandbox.docker_bac | src/paa/sandbox/base.py:625-645 (`resolve_workspace` follows symlinks and return | likely | not individually verified | OPEN |
| F-06-07 | Low | consistency / docs | paa.config.SandboxSettings | src/paa/config.py:619-620 (declaration, docstring "Deny network egress unless th | confirmed | not individually verified | OPEN |
| F-06-08 | Low | correctness (process cleanup) | paa.sandbox.subprocess_backend | src/paa/sandbox/subprocess_backend.py:1329 (early return when `returncode` is se | confirmed | not individually verified | OPEN |
| F-06-09 | Low | correctness (process cleanup) | paa.sandbox.wsl_backend | src/paa/sandbox/wsl_backend.py:367-377 (`proc.kill()` on the wsl.exe client; no  | suspected | not individually verified | OPEN |
| F-07-09 (merged alias — see canonical) | Low | docs / consistency | memory/decay.py + daemon.py | src/paa/memory/decay.py:131-137 ("Evicted facts are compressed to a one-line sum | confirmed | not individually verified | OPEN |
| F-07-10 | Low | ux / correctness | api/app.py | src/paa/api/app.py:246-264 (`query_facts(entity_id=entity)`, no resolution); con | confirmed | not individually verified | OPEN |
| F-07-11 | Low | correctness (dedup) | memory/creator.py + memory/curator.py | divergence=0 when values differ only by case: creator.py:1424-1432 with facts.py | confirmed | not individually verified | OPEN |
| F-07-12 | Low | roadmap gap | memory/facts.py | src/paa/memory/facts.py:1172-1254 (`supersede`, `supersession_chain`, `latest_vers | confirmed | not individually verified | OPEN |
| F-07-13 | Low | consistency | memory/curator.py | src/paa/memory/curator.py:156-161 (injected `MemorySettings` forwarded to DecayS | confirmed | not individually verified | OPEN |
| F-07-14 | Low | correctness (growth) | memory/contradiction.py | src/paa/memory/contradiction.py:130-157 (no exclusion of facts already parked in | confirmed | not individually verified | OPEN |
| F-08-06 | Low | correctness / honesty | src/paa/agents/reasoning.py, src/paa/con | src/paa/agents/reasoning.py:212-213 (`elements[:40]`); src/paa/context/budget.py | confirmed | not individually verified | OPEN |
| F-08-07 | Low | consistency / dead code (with a quality  | src/paa/context/compaction.py, src/paa/c | src/paa/context/compaction.py:81-325 (the only references outside itself are the | confirmed | not individually verified | OPEN |
| F-08-08 | Low | consistency / dead code | src/paa/context/metrics.py, src/paa/memo | src/paa/context/metrics.py:385-683 (`hybrid_retrieval_score`, `memory_importance | confirmed | not individually verified | OPEN |
| F-08-09 | Low | correctness / ux | src/paa/agents/context_agents.py | src/paa/agents/context_agents.py:89-98 (`_KeywordExpander.expand`: `slots = [t f | confirmed | not individually verified | OPEN |
| F-08-10 | Low | correctness / performance | src/paa/agents/context_agents.py | src/paa/agents/context_agents.py:355-366 (`id=f"graph:{entity_id}:{len(elements) | confirmed | not individually verified | OPEN |
| F-08-11 | Low | correctness (defense-in-depth) | src/paa/context/gatherer.py | src/paa/context/gatherer.py:154-163 (`tokens()` prefers `token_cost` uncondition | confirmed | not individually verified | OPEN |
| F-08-12 | Low | correctness | src/paa/improvement/meta.py | src/paa/improvement/meta.py:59-67 (`updated_with`: `(self.vector * n + embedding | confirmed | not individually verified | OPEN |
| F-09-06 | Low | correctness | storage.relational.migrations (SQLite FT | src/paa/storage/relational/migrations.py:1203-1216 (docstring: "each backfilled  | likely | not individually verified | OPEN |
| F-09-07 | Low | reliability / consistency | storage.relational (SQLite migration tra | src/paa/storage/relational/database.py:622-637 (`_SqliteMigrationTransport.aclos | likely | not individually verified | OPEN |
| F-10-07 | Low | correctness / determinism | storage.vector.numpy_backend + qdrant lo | `src/paa/storage/vector/numpy_backend.py:310-314` (argpartition branch) vs `:316 | likely | not individually verified | OPEN |
| F-10-08 | Low | correctness | storage.vector.qdrant_backend | `src/paa/storage/vector/qdrant_backend.py:111-116` (`_encode_id` → `str(uuid.UUI | suspected | not individually verified | OPEN |
| F-10-09 | Low | consistency / roadmap gap | storage.vector.store / agents.policy | `src/paa/storage/vector/store.py:146-158` (spec, "Never decays, never pruned");  | confirmed | not individually verified | OPEN |
| F-10-10 | Low | consistency | memory creator / relational schema | `src/paa/storage/relational/schema_sqlite.sql:333` (CHECK constraint, mirrored i | confirmed | not individually verified | OPEN |
| F-11-07 | Low | consistency | `paa.storage.graph.sqlite_backend` | `src/paa/storage/graph/sqlite_backend.py:300-303` (`INNER JOIN hot_serving_entit | confirmed | not individually verified | OPEN |
| F-11-08 | Low | consistency | `paa.storage.graph` (both backends) vs ` | `src/paa/storage/graph/sqlite_backend.py:162-183` (no whitespace collapse, no bl | confirmed | not individually verified | OPEN |
| F-11-09 | Low | robustness/schema-migration | `paa.storage.graph.kuzu_backend` | `src/paa/storage/graph/kuzu_backend.py:214-227` (`_apply_ddl_sync`), `:103-114`  | confirmed | not individually verified | OPEN |
| F-11-11 | Low | testing | `tests/storage/test_graph.py` | `tests/storage/test_graph.py:31-40` (`BACKENDS` skipif), `:503-504` (equivalence | confirmed | not individually verified | OPEN |
| F-12-05 | Low | correctness | storage.queue (lock) | src/paa/storage/queue/sqlite_backend.py:725 (`from_iso(row["expires_at"]) > now`) and  | confirmed | not individually verified | OPEN |
| F-12-06 | Low | consistency | storage.queue (redis_backend) | src/paa/storage/queue/redis_backend.py:237-244 (`_park_delayed`: hset **then** z | confirmed | not individually verified | OPEN |
| F-12-07 | Low | durability | storage.coldlake (cas) | src/paa/storage/coldlake/cas.py:365-382 (`_commit`: `write_bytes` → `os.replace` | confirmed | not individually verified | OPEN |
| F-12-08 | Low | ops / performance | storage.coldlake (minio_backend) + deplo | src/paa/storage/coldlake/minio_backend.py:980-1005 (`_upload_fileobj` — boto3's  | likely | not individually verified | OPEN |
| F-12-09 | Low | correctness | storage.queue (both backends) | src/paa/storage/queue/sqlite_backend.py:258-276 (`ack` — no `claimed_by` predica | confirmed | not individually verified | OPEN |
| F-12-13 | Low | testing | storage.queue (redis_backend) | tests/storage/test_queue.py:724-798 (four tests, each `pytest.skip` without a li | confirmed | not individually verified | OPEN |
| F-13-07 | Low | consistency | models/router | `src/paa/models/router.py:507-515` (record, then invoke); `:737-744` (write-befo | confirmed | not individually verified | OPEN |
| F-13-08 | Low | performance / docs | models/_http | `src/paa/models/_http.py:375-380` (single float `timeout=min(effective_timeout,  | likely | not individually verified | OPEN |
| F-13-09 | Low | correctness | models/base | `src/paa/models/base.py:762-765` (`if schema.get("additionalProperties") is Fals | confirmed | not individually verified | OPEN |
| F-13-10 | Low | ux / operations | models/__init__, cli | `src/paa/models/__init__.py:134-139` (echo built as the local tier from settings | confirmed | not individually verified | OPEN |
| F-14-08 | Low | consistency / ux | skills/adapters/claw_hub | src/paa/skills/adapters/claw_hub.py:394 (frontmatter `env_allowlist` parsed into | confirmed | not individually verified | OPEN |
| F-14-09 | Low | security | marketplace/package (+ consumers chat/ex | src/paa/marketplace/package.py:342-347 (guard: `name.startswith("/") or ".." in  | confirmed | not individually verified | OPEN |
| F-14-10 | Low | correctness / security (package trust) | marketplace/registry_client | src/paa/marketplace/registry_client.py:414-420 (`glob(f"{package_name}-*.paapkg" | confirmed | not individually verified | REOPENED-FIXED (run 20261224-ux-fixes, PR #232 / issue #85, commit 8bfe4371) |
| F-14-11 | Low | robustness | mcp/protocol + cli/mcp | src/paa/cli/mcp.py:84-86 (`asyncio.StreamReader()` — default 64 KiB limit); src/ | confirmed | not individually verified | OPEN |
| F-14-12 | Low | correctness | skills/adapters/native | src/paa/skills/adapters/native.py:154-161 (`asyncio.to_thread` + `asyncio.wait_f | confirmed | not individually verified | OPEN |
| F-14-13 | Low | correctness | skills/adapters/mcp + skills/registry | src/paa/skills/adapters/mcp.py:1156-1162 (`_normalise_name` collapses case/space/p | confirmed | not individually verified | OPEN |
| F-15-09 | Low | correctness | pipelines.registry | src/paa/pipelines/registry.py:565-608 (`for version_dir in sorted(name_dir.iterd | confirmed | not individually verified | OPEN |
| F-15-10 | Low | correctness / registration lifecycle | pipelines.registry | src/paa/pipelines/registry.py:576-598 (`list()` = builtins + local + installed), | confirmed | not individually verified | OPEN |
| F-15-11 | Low | consistency | pipelines.journal + ledger.recovery | src/paa/pipelines/journal.py:95-105 (`PIPELINE_JOURNAL_EVENT_TYPES`) vs src/paa/ | confirmed | not individually verified | OPEN |
| F-15-12 | Low | consistency / wire parity | pipelines.rpc_host | src/paa/pipelines/rpc_host.py:1104-1111 (returns `{"status", "summary", "metrics | confirmed | not individually verified | OPEN |
| F-15-13 | Low | testing | pipelines.conformance | src/paa/pipelines/conformance.py:148-164 (`_ScriptedModel`), :726-731 (`_FakeAge | confirmed | not individually verified | OPEN |
| F-15-14 | Low | correctness / manifest contract | pipelines.registry | src/paa/pipelines/registry.py:358-366 (only `run.resume` is read/validated; `com | confirmed | not individually verified | OPEN |
| F-16-05 | Low | ux / correctness | cli/coder.py | src/paa/cli/coder.py:280-293:246-259 (result printed; only `except PaaError` ⇒ `Exit(1)` | confirmed | not individually verified | OPEN |
| F-16-06 | Low | consistency | coder/loop.py, coder/pipeline.py, coder/ | src/paa/coder/loop.py:170-176 and src/paa/coder/pipeline.py:291-297 (both discar | confirmed | not individually verified | OPEN |
| F-16-07 | Low | consistency | coder/agent.py, core/types.py, ledger/re | src/paa/core/types.py:252-257 (event types); src/paa/coder/loop.py:854-855 ("Ses | confirmed | not individually verified | OPEN |
| F-16-08 | Low | reliability / ux | coder/loop.py, coder/pipeline.py, cli/co | src/paa/coder/loop.py:262-263 (`await self._journal.before(journal_ctx)` sits be | likely | not individually verified | OPEN |
| F-16-09 | Low | consistency | coder/pipeline.py facade | src/paa/coder/pipeline.py:164, 178, 184–190 (`workspace` stored only as `self._w | confirmed | not individually verified | OPEN |
| F-16-10 | Low | security | coder/git_integrity.py, coder/git_tools. | src/paa/coder/git_integrity.py:244-311 (gate runs once per call, before the verb | suspected | not individually verified | OPEN |
| F-17-06 (merged alias — see canonical) | Low | correctness / ux | api/app.py | src/paa/api/app.py:86-120 (`status="ok"` hardcoded at :83); src/paa/daemon.py:13 | confirmed | not individually verified | OPEN |
| F-17-07 | Low | consistency / security (defense-in-depth | cli/observe.py vs cli/record.py | src/paa/cli/observe.py:41-60 + 174–186 (`_RESERVED_CHILD_ENV` refuses PATH/LD_PR | confirmed | not individually verified | OPEN |
| F-17-08 | Low | consistency | cli (cross-command) | refusal→2: thread.py:271-273,318–320,361–363,386–388; eval.py:73-75,132–159,192– | confirmed | not individually verified | OPEN |
| F-17-09 | Low | ux | cli/main.py | src/paa/cli/main.py:264 (`mod = ComplexityModality(modality.upper()) if modality else None`) | confirmed | not individually verified | OPEN |
| F-17-11 | Low | docs / ux | README + cli/main.py | README.md:66 (`paa memory facts` offered bare) vs src/paa/cli/main.py:1633-1635 | confirmed | not individually verified | OPEN |
| F-17-12 | Low | correctness | cli/main.py + ledger/store.py | src/paa/cli/main.py:966-971 (`events_since(..., limit=100_000)`, ascending defau | likely | not individually verified | OPEN |
| F-17-13 | Low | correctness / reliability | acp/server.py | src/paa/acp/server.py:480-522 (`on_delta` runs inside the turn's try; a `BrokenP | likely | not individually verified | OPEN |
| F-17-15 | Low | security / ux | cli/main.py + api | src/paa/cli/main.py:774-777 (serving banner, no warning), config.py:985-1000 (esc | confirmed | not individually verified | OPEN |
| F-17-17 | Low | correctness | cli/init_wizard.py | src/paa/cli/init_wizard.py:348-349 (`from_environment = os.environ.get(entry.key | suspected | not individually verified | OPEN |
| F-18-09 | Low | consistency | paa.chat.context_bundle | src/paa/chat/context_bundle.py:411-413 (`floorless = gatherer_settings.model_cop | confirmed | not individually verified | OPEN |
| F-18-11 | Low | correctness / docs | paa.tui.dispatcher / runner | src/paa/tui/dispatcher.py:107-113 (`--note=`/`--note ` tokens are parsed then `p | confirmed | not individually verified | OPEN |
| F-18-18 (merged alias — see canonical) | Low | performance | paa.tui.chat.app / widgets | src/paa/tui/chat/app.py:1268-1281:1263-1276 (`_stream_buf` is never cleared on flush; each f | confirmed | not individually verified | OPEN |
| F-18-16 | Low | ux | paa.tui.chat.app | src/paa/tui/chat/app.py:531-546:526-541 (`iter_by_channel(CHAT_CHANNEL, newest_first=Tru | confirmed | not individually verified | OPEN |
| F-18-17 | Low | correctness | paa.chat.loop | `src/paa/chat/loop.py:1140-1148` (each skill result is appended and the accumulated tuple is rendered into the next prompt) | confirmed | superseded by current implementation | SUPERSEDED |
| F-18-13 | Low | ux / consistency | paa.tui.chat.app | src/paa/tui/chat/app.py:1134-1138:1129-1133 (`except Exception` -> `chat.stream.mark_cancell | confirmed | not individually verified | OPEN |
| F-18-14 | Low | consistency | paa.tui.chat.app / paa.chat.loop | src/paa/tui/chat/app.py:1914-1917:1890-1893 (`action_quit` -> `self.exit()` without checki | likely | not individually verified | OPEN |
| F-18-18 (merged alias — see canonical) | Low | performance | paa.tui.chat.app / widgets | src/paa/tui/chat/app.py:1268-1281 (`_stream_buf` is never cleared on flush; each f | confirmed | not individually verified | OPEN |
| F-18-13 | Low | ux / consistency | paa.tui.chat.app | src/paa/tui/chat/app.py:759-763 (`except Exception` -> `chat.stream.mark_cancell | confirmed | not individually verified | OPEN |
| F-18-14 | Low | consistency | paa.tui.chat.app / paa.chat.loop | src/paa/tui/chat/app.py:2150-2153 (`action_quit` -> `self.exit()` without checki | likely | not individually verified | OPEN |
| F-18-15 | Low | ux / continuity | paa.chat.loop / paa.tui.chat.app | src/paa/chat/loop.py:1142-1148 (remember runs only after think completes — a can | confirmed | not individually verified | OPEN |
| F-18-16 | Low | ux | paa.tui.chat.app | src/paa/tui/chat/app.py:553-599:548-594 (`_scan_session_turns` walks `iter_by_channel(CHAT_CHA | confirmed | not individually verified | OPEN |
| F-18-17 | Low | correctness | paa.chat.loop | src/paa/chat/loop.py:1118-1132 (`skill_results=(result_text,)` each iteration —  | confirmed | not individually verified | OPEN |
| F-18-18 (merged alias — see canonical) | Low | performance | paa.tui.chat.app / widgets | src/paa/tui/chat/app.py:805-831:800-826 (`_stream_buf` is never cleared on flush; each f | confirmed | not individually verified | OPEN |
| F-18-16 | Low | ux | paa.tui.chat.app | src/paa/tui/chat/app.py:503-518 (`iter_by_channel(CHAT_CHANNEL, newest_first=Tru | confirmed | not individually verified | OPEN |
| F-18-18 (merged alias — see canonical) | Low | performance | paa.tui.chat.app / widgets | src/paa/tui/chat/app.py:651-664 (`_stream_buf` is never cleared on flush; each f | confirmed | not individually verified | OPEN |
| F-18-16 | Low | ux | paa.tui.chat.app | src/paa/tui/chat/app.py:525-571 (`_scan_session_turns` walks `iter_by_channel(CHAT_CHA | confirmed | not individually verified | OPEN |
| F-18-18 (merged alias — see canonical) | Low | performance | paa.tui.chat.app / widgets | src/paa/tui/chat/app.py:777-803 (`_stream_buf` is never cleared on flush; each f | confirmed | not individually verified | OPEN |
| F-18-19 | Low | ux | paa.tui.runner | src/paa/tui/runner.py:67-96 (`_gather_rows` catches Exception, logs `tui.rows_fa | confirmed | not individually verified | OPEN |
| F-18-20 | Low | robustness | paa.chat.loop / service | src/paa/chat/service.py:276-277 (only an empty-check), src/paa/chat/loop.py:1276-1277 | confirmed | not individually verified | OPEN |
| F-18-21 | Low | consistency | paa.tui.runner | src/paa/tui/runner.py:876 (`rt = await Runtime.build(run_recovery=False)`) | confirmed | not individually verified | OPEN |
| F-19-09 | Low | operations / log growth | src/paa/observability/runs.py; src/paa/c | src/paa/observability/runs.py:506-518 (`purge_older_than` — zero callers in src, | confirmed | not individually verified | OPEN |
| F-19-10 | Low | performance / robustness | src/paa/observe/bundle.py; src/paa/obser | src/paa/observe/bundle.py:182-190 (`ManifestDiff.to_json` — one full `FileFacts` | confirmed | not individually verified | OPEN |
| F-19-11 | Low | consistency | src/paa/observability/logging.py; src/pa | src/paa/runtime.py:439 (the sole `bind_correlation` call site in src); src/paa/c | confirmed | not individually verified | OPEN |
| F-20-08 | Low | performance / ux | tui.chat.wiring / memory.facts | `src/paa/tui/chat/wiring.py:274` (`facts = await repo.query_facts(limit=200)` —  | confirmed | not individually verified | OPEN |
| F-20-09 | Low | performance / storage growth | storage.relational.database / storage.qu | `src/paa/storage/relational/database.py:547-555` (`Database.vacuum()` exists; gr | confirmed | not individually verified | OPEN |
| F-20-10 | Low | performance | daemon / storage.queue / storage.relatio | `src/paa/daemon.py:165-169` (`_dispatch_loop` → `_claim_and_run` every 0.5 s; `c | confirmed | not individually verified | OPEN |
| F-20-13 | Low | performance / ux | chat.session / tui.chat.screens | `src/paa/chat/session.py:690-721` (`list_sessions`: one `events_since` scan for  | confirmed | not individually verified | OPEN |
| F-21-08 | Low | testing | src/paa/ledger/store.py | tests/ledger/test_store.py:153-172 (`asyncio.gather` — interleaving on one event | confirmed | not individually verified | OPEN |
| F-21-09 | Low | testing | tests/conftest.py | tests/conftest.py:110-121 (`ClassVar[dict[str, bytes]]`, docstring says the shar | confirmed | not individually verified | OPEN |
| F-21-10 | Low | testing | tests/conftest.py | tests/conftest.py:160 (`logging.disable(logging.WARNING)` in an autouse fixt | confirmed | not individually verified | OPEN |
| F-21-11 | Low | testing (flakiness) | tests/models/test_http_retry.py | tests/models/test_http_retry.py:276-291 (`elapsed < timeout*attempts + burn*atte | confirmed | not individually verified | OPEN |
| F-22-08 | Low | docs / testing | tests/conventions/test_docs_references.p | instances (all inside the lock's scope, all passing the mechanical checks becaus | confirmed | not individually verified | OPEN |
| F-22-09 | Low | docs | docs/adr/0019-docker-server-deployment.m | docs/adr/0019:88-92 — "The server path is correct-by-construction, **not yet int | confirmed | not individually verified | OPEN |
| F-22-10 | Low | testing / consistency | pyproject pytest config + CI pytest step | pyproject.toml:120 (`addopts = "-q --strict-markers --strict-config"`), :121-132 | confirmed | not individually verified | OPEN |
| F-22-11 | Low | docs / consistency | docs/adr/0042 + CI embed-image job | docs/adr/0042:61-67 — "CI asserts the separation. Inside the embed image, `impor | likely | not individually verified | OPEN |
| F-23-09 | Low | docs (consistency) | docs/VISION.md | Horizon 0 (~line 229): "an experimental ACP server" (contradicts README.md:263 " | confirmed | not individually verified | OPEN |
| F-23-12 | Low | docs (accuracy/completeness) | docs/glossary.md | :48 cites `src/paa/core/types.py:273` for TERMINAL_EVENTS — actual definition at | confirmed | not individually verified | OPEN |
| F-23-13 | Low | docs (accuracy) | docs/README.md, docs/operations/deployme | docs/README.md:47 (`paa serve` → `cli/main.py:639`, def at :573), :48 (doctor `: | confirmed | not individually verified | OPEN |
| F-23-14 | Low | docs (staleness) | docs/architecture/overview.md | :5–6 ("roughly 28,000 lines with ~755 tests") vs README.md:315 generated status  | confirmed | not individually verified | OPEN |
| F-23-16 | Low | docs (links) | docs/plans/2026-11-21-pipeline-platform- | :7 — `[2026-11-12-next-spec-2.md](2026-11-12-next-spec-2.md)` — the file is actu | confirmed | not individually verified | OPEN |
| F-23-18 | Low | docs (stale ops instructions) | AGENTS.md coordination board | docs/agent-ops/BOARD.md:14 (the Environment "Repo:" line — the audit-time compla | confirmed | CONFIRMED FIXED (W2-IMPL-01, 2026-12-15: adb5e81 rewrote the Environment block with current repo/branch truth — read-verified at the board move; disposition decided from content, not a mechanical re-point of a dead complaint) | FIXED (adb5e81, 2026-12-15) |
| F-23-19 | Low | docs (accuracy) | README.md | README.md:289-318 (e.g. "Sandbox … Tested | 201", "Ledger … 71") vs AGENTS.md:32 | confirmed | not individually verified | OPEN |
| F-24-04 | Low | docs | docs/plans/2026-11-27-polish-roadmap.md  | `docs/plans/2026-11-27-polish-roadmap.md:3-4` ("Status: DESIGN. No production co | confirmed | not individually verified | OPEN |
| F-24-11 | Low | docs / roadmap | docs/plans/2026-11-21-next-spec-2.md ↔ H | `docs/plans/2026-11-21-next-spec-2.md:36` (gap 9 "Closed by **W7**" lists "no ob | confirmed | not individually verified | OPEN |
| F-24-12 | Low | consistency | src/paa/context/allocator.py ↔ queue pro | `src/paa/context/allocator.py:270` (the only `queue.claim(StreamName.WORKERS_ALL | confirmed | not individually verified | OPEN |
| F-24-13 | Low | docs / consistency | ROADMAP H3.2 ↔ src/paa/observe + policy  | H3.2 row `docs/ROADMAP.md:123` ("Accept modes per policy: `off`, `observe` … In  | confirmed | not individually verified | OPEN |
| F-24-14 | Low | docs | docs/plans | `docs/plans/2026-11-21-next-spec-2.md:3` ("Status: PROPOSED-EXECUTED (W4+W5+W6 l | confirmed | not individually verified | OPEN |
| F-24-15 | Low | docs / roadmap | Horizon 1 H1.1 ↔ coder work tools | H1.1 row `docs/ROADMAP.md:82` ("…run through the sandbox … the tools work under  | confirmed | not individually verified | OPEN |
| F-25-11 | Low | robustness | validation/schema_validator + engine | src/paa/validation/schema_validator.py:212-218, 221-400 and | confirmed | not individually verified | OPEN |
| F-25-12 | Low | observability / testing | validation/test_runner | src/paa/validation/test_runner.py:203-287 (`parse` reads `exit_code`, `stdout`, | confirmed | not individually verified | OPEN |
| F-25-13 | Low | security (latent) | validation/workspace | src/paa/validation/workspace.py:354-375 (`backup / relative`, `root / relative` | confirmed | not individually verified | OPEN |
| F-25-14 | Low | correctness / security | validation/workspace + engine | src/paa/validation/workspace.py:224-226 (symlinked files are skipped into | confirmed | not individually verified | OPEN |
| F-25-15 | Low | correctness | validation/patch | src/paa/validation/patch.py:692-699 (`_locate`: `if not needle: return | confirmed | not individually verified | OPEN |
| F-25-16 | Low | correctness | validation/patch | src/paa/validation/patch.py:535-550 (DELETE branch checks only | confirmed | not individually verified | OPEN |
| F-25-17 | Low | security (defense-in-depth) | validation/test_runner + engine | src/paa/validation/test_runner.py:178-179 (`command.extend(extra_args); | confirmed | not individually verified | OPEN |
| F-25-18 | Low | security (fail-open posture) | runtime | src/paa/runtime.py:1636-1637 (`except Exception: log.warning("runtime.validator_un | confirmed | not individually verified | OPEN |
| F-26-17 | Low | correctness / robustness | ledger/events + ledger/store | src/paa/ledger/events.py:172 (`recorded_at` caller-supplied, only tz-checked), s | confirmed | not individually verified | OPEN |
| F-26-18 | Low | correctness | ledger/replay | src/paa/ledger/replay.py:378-380 (`TaskPhase(payload.get("resume_phase", ...))`  | confirmed | not individually verified | OPEN |
| F-26-19 | Low | roadmap gap / security | ledger/mandate | src/paa/ledger/mandate.py:161-162 (`Scope`: workspace/permission_mode/budget/pip | confirmed | not individually verified | OPEN |
| F-26-20 | Low | correctness | ledger/store + ledger/recovery | src/paa/ledger/store.py:379-391 (`open_correlations(limit=1000)` default), src/p | confirmed | not individually verified | OPEN |
| F-27-03 | Low | audit-process | agent reports | F-04-03 (Medium) vs F-20-03 (High) — same boot-sweep root cause; F-13-05 (Medium | confirmed | not individually verified | OPEN |
| F-01-10 | Nit | ux | src/paa/cli | src/paa/cli/main.py:1323 (`import uvicorn` inside `_do()`, unguarded) | confirmed | not individually verified | OPEN |
| F-03-10 | Nit | correctness | paa.ledger.store | src/paa/ledger/store.py:292-307 (`now = to_iso(event.recorded_at)` used for both | confirmed | not individually verified | OPEN |
| F-04-13 | Nit | correctness (cosmetic) | ledger.recovery | `src/paa/ledger/recovery.py:1157, 1197, 1213, 1229` (chat/thread/extension/packa | confirmed | not individually verified | OPEN |
| F-05-14 | Nit | consistency | coder/permissions.py | src/paa/coder/permissions.py:140 (`fnmatch.fnmatch(tool_name, self.tool)` — case | confirmed | not individually verified | OPEN |
| F-06-14 | Nit | robustness | paa.sandbox.docker_backend | src/paa/sandbox/docker_backend.py:317, 319, 753–810 (`_healthy` cached under a monotonic TTL), | confirmed | not individually verified | FIXED (PR #525 / issue #341, commit b2fe912: 60 s positive / 10 s negative TTL, stamped when the probe answers; PR #510 / issue #350 adds the bounded cooldown for an indeterminate image probe) |
| F-06-13 | Nit | correctness | paa.sandbox.docker_backend | src/paa/sandbox/docker_backend.py:1286-1288 (`stem = f"paa-{spec.parent_task_id  | confirmed | not individually verified | OPEN |
| F-06-14 | Nit | robustness | paa.sandbox.docker_backend | src/paa/sandbox/docker_backend.py:305, 307, 686–710 (`_healthy` cached under a monotonic TTL), | confirmed | not individually verified | PARTIAL — the `_healthy` half is FIXED by PR #525 / issue #341, commit b2fe912 (60 s positive / 10 s negative TTL, stamped when the probe answers); `_runtime_available` is still cached for the process lifetime once determinate |
| F-07-15 | Nit | ux | cli/main.py | src/paa/cli/main.py:1632-1642 (`resolve_entity(entity)` defaults `fuzzy=True`; `En | confirmed | not individually verified | OPEN |
| F-07-16 | Nit | docs | memory/creator.py | src/paa/memory/creator.py:2029 (signature) — the parameter no longer exists in src/ (removed by 4fae5947); the 1842/1712 anchors were arithmetic drift | confirmed | not individually verified | OPEN |
| F-08-13 | Nit | docs / consistency | src/paa/context/allocator.py, src/paa/st | src/paa/context/allocator.py:53-55 ("``priority`` (task-request priority -> K, d | confirmed | not individually verified | OPEN |
| F-08-14 | Nit | correctness / honesty | src/paa/improve/pipeline.py | src/paa/improve/pipeline.py:860-866 (`_dt_or` falls back to `datetime.now(UTC)`  | confirmed | not individually verified | OPEN |
| F-09-08 | Nit | robustness | storage.relational.database | src/paa/storage/relational/database.py:551-559 (`_reader` finally: `self._read_p | confirmed | not individually verified | OPEN |
| F-10-11 | Nit | correctness | storage.vector.embeddings | `src/paa/storage/vector/embeddings.py:218-235` (try wraps only `model.encode`, ` | confirmed | not individually verified | OPEN |
| F-11-10 | Nit | docs | `paa.storage.graph.kuzu_backend` | `src/paa/storage/graph/kuzu_backend.py:7` and `:19` ("SPEC DEVIATION (docs/adr/0 | confirmed | not individually verified | OPEN |
| F-11-12 | Nit | robustness/ops | `paa.runtime` / `paa.storage.graph` | `src/paa/storage/graph/base.py:319-321` ("safe to call at boot"), `src/paa/stora | confirmed | not individually verified | OPEN |
| F-12-10 | Nit | consistency | storage.queue | src/paa/storage/queue/redis_backend.py:429-468 (returns the count of *all* idle  | confirmed | not individually verified | OPEN |
| F-13-11 | Nit | correctness | models/anthropic_provider | `src/paa/models/anthropic_provider.py:150-155` (attaches the tool) and `:269-284 | confirmed | not individually verified | OPEN |
| F-13-12 | Nit | docs | models/router | `src/paa/models/router.py:297-303` vs `src/paa/models/anthropic_provider.py:287- | confirmed | not individually verified | OPEN |
| F-14-14 | Nit | consistency / security | marketplace/package | src/paa/marketplace/package.py:196-221 (`signing_bytes` payload omits `price` an | confirmed | not individually verified | OPEN |
| F-14-15 | Nit | correctness / ux | mcp/server | src/paa/mcp/server.py:1288-1295 (`sum(key in arguments for key in one_of) != 1`; mess | confirmed | not individually verified | OPEN |
| F-14-17 | Nit | correctness | skills/adapters/mcp (client) | src/paa/skills/adapters/mcp.py:481-482 (`_pending[message_id] = future` before ` | confirmed | not individually verified | OPEN |
| F-15-15 | Nit | security / hygiene | pipelines.publish | src/paa/pipelines/publish.py:168-191 (`path.write_text(...)` then `os.chmod(path | confirmed | not individually verified | OPEN |
| F-15-16 | Nit | maintainability | pipelines.rpc_host | src/paa/pipelines/rpc_host.py:121 (`from paa.pipelines.sandboxed import _bounded | confirmed | not individually verified | OPEN |
| F-16-11 | Nit | dead code / docs | coder/fs_write_tools.py | src/paa/coder/fs_write_tools.py:121-160 (`FsWriteSession`, `record`, `rollback_a | confirmed | not individually verified | OPEN |
| F-16-12 | Nit | correctness | coder/git_tools.py | src/paa/coder/git_tools.py:743-764 | confirmed | not individually verified | OPEN |
| F-17-10 | Nit | docs | cli/pipeline.py | src/paa/cli/pipeline.py:48 (`help="List, inspect, run and trace pipelines."`) vs | confirmed | not individually verified | OPEN |
| F-17-14 | Nit | consistency | api/app.py | src/paa/api/app.py:121-124 (`submit_task` passes `essential=False`), :354–372 (` | confirmed | not individually verified | OPEN |
| F-17-16 | Nit | ux | docssite/__main__.py | `src/paa/docssite/__main__.py:58-65` (`write_site` runs, then defects are reported | confirmed | not individually verified | OPEN |
| F-18-22 | Nit | ux | paa.tui.chat.errors | src/paa/tui/chat/errors.py:123-129 (MODEL_RETRYABLE text: "model error, retrying  | confirmed | not individually verified | OPEN |
| F-18-23 | Nit | correctness | paa.tui.dashboard | src/paa/tui/dashboard.py:407 (`strftime("%H:%:%M:%S")` — stray colon), dashboard. | confirmed | not individually verified | OPEN |
| F-19-12 | Nit | security (log injection) | src/paa/observability/logging.py; src/pa | src/paa/observability/logging.py:106-121 (processor chain — no redaction, no new | likely | not individually verified | OPEN |
| F-20-14 | Nit | performance | storage.vector.numpy_backend | `src/paa/storage/vector/numpy_backend.py:110-119` (class docstring: "``autoflush | confirmed | not individually verified | OPEN |
| F-21-13 | Nit | testing (naming) | tests/ledger/test_recovery.py | tests/ledger/test_recovery.py:493-538 (the "crash" is a clean `await db1.close() | confirmed | not individually verified | OPEN |
| F-23-15 | Nit | docs (typo/corruption) | docs/backend/overview.md | :20 — byte-verified content `` `paa serve ost] [port]` `` (should be `[host] [po | confirmed | not individually verified | OPEN |
| F-23-20 | Nit | docs (broken cross-reference) | docs/README.md, docs/agent-ops/ | docs/agent-ops/archive/20261109-next-spec/ (121 md files — the largest run trail) contai | confirmed | not individually verified | OPEN |
| F-25-19 | Nit | docs / consistency | validation/engine | src/paa/validation/engine.py:28-31 ("Ordinary failures accumulate …") vs | confirmed | not individually verified | OPEN |
| F-25-20 | Nit | robustness | validation/patch | src/paa/validation/patch.py:827-852 (`os.fsync(stream.fileno())` at :844; | confirmed | not individually verified | OPEN |
| F-25-21 | Nit | correctness (cosmetic) | validation/patch | src/paa/validation/patch.py:567-568, 610 (`newline = "\r\n" if "\r\n" in text el | confirmed | not individually verified | OPEN |
| F-01-07 | Improvement | architecture | src/paa/api, src/paa/tui | src/paa/api/app.py:86-93 (function-local `from paa.tui.runner import build_panel | confirmed | not individually verified | OPEN |
| F-01-09 | Improvement | robustness | src/paa/runtime.py | src/paa/runtime.py:1046-1078 (`except Exception` at :1028, :1038, :1048; intent state | confirmed | not individually verified | OPEN |
| F-03-09 | Improvement | security / docs | storage schema, paa.ledger.store | src/paa/storage/relational/schema_sqlite.sql:36-74 and src/paa/storage/relationa | confirmed | not individually verified | OPEN |
| F-04-14 | Improvement | correctness (defense-in-depth) | coder.agent vs pipelines.replay | `src/paa/coder/agent.py:378-384` (guidance strings "do not re-run" injected as a | likely | not individually verified | OPEN |
| F-06-11 | Improvement | security / diagnostics | paa.sandbox.docker_backend | src/paa/sandbox/docker_backend.py:881-949 (`_detect_runtime` = membership in `do | confirmed | not individually verified | OPEN |
| F-09-09 | Improvement | robustness | storage.relational.database | src/paa/storage/relational/database.py:657-659 (`dumps`), contrast src/paa/ledge | confirmed | not individually verified | OPEN |
| F-10-12 | Improvement | ux | storage.vector.embeddings / agents.polic | `src/paa/storage/vector/embeddings.py:420-432` (impact text covers only `context | confirmed | not individually verified | OPEN |
| F-12-11 | Improvement | robustness | storage.coldlake | src/paa/storage/coldlake/cas.py:229-257 (`put` holds the whole payload; no cap), | confirmed | not individually verified | OPEN |
| F-12-12 | Improvement | ops | storage.coldlake | src/paa/storage/coldlake/cas.py:615-626 (`clear_staging` — no caller in src/), : | confirmed | not individually verified | OPEN |
| F-13-13 | Improvement | consistency / performance | memory/creator (consumer of models) | `src/paa/memory/creator.py:1007-1015` (`_is_transient` re-encodes 408/429/>=500  | confirmed | not individually verified | OPEN |
| F-13-14 | Improvement | testing | tests/models | `tests/models/conftest.py:19-21` (`FAKE_KEY = "sk-test-..."` matches `_SECRET_PA | confirmed | not individually verified | OPEN |
| F-14-16 | Improvement | security / design | skills/adapters/registry | src/paa/skills/adapters/registry.py:216-248 (`entry.load()` imports third-party  | confirmed | not individually verified | OPEN |
| F-17-18 | Improvement | ux / safety | cli/main.py | src/paa/cli/main.py:366-599 (rollback acts immediately; its safety is the journa | confirmed | not individually verified | OPEN |
| F-17-19 | Improvement | ux | cli/main.py | src/paa/cli/main.py:790-803 (validates, then prints "Set PAA_POLICY__MODE=… in y | confirmed | not individually verified | OPEN |
| F-20-11 | Improvement | performance / configuration | storage.relational.postgres / runtime wi | `src/paa/storage/relational/postgres.py:410-415` (`min_size: int = 1, max_size:  | confirmed | not individually verified | OPEN |
| F-21-12 | Improvement | testing | ledger/effects/memory/observe | see per-item | confirmed | not individually verified | OPEN |
| F-23-17 | Improvement | testing (docs tooling) | tests/conventions/, scripts | docs/plans/archive/2026-11-09-next-spec-revised.md:102 (N0.1: "add `test_markdown_links. | confirmed | not individually verified | OPEN |
| F-05-15 | Roadmap gap | consistency | pipelines/builtin.py | src/paa/pipelines/builtin.py:978-984 (`commit` docstring: the ADR-0051 "commit r | confirmed | not individually verified | OPEN |
| F-08-15 | Roadmap gap | roadmap gap | src/paa/agents/orchestrator.py, src/paa/ | src/paa/ledger/replay.py:65-66 (AWAITING_HUMAN excluded from resumable — parks p | confirmed | not individually verified | OPEN |
| F-11-02 | Roadmap gap | roadmap/correctness | `paa.memory.creator` / `paa.storage.graph` | `src/paa/runtime.py:1934,793-801,907-918` (creator built without `graph_store`; s | confirmed | not individually verified | OPEN |
| F-24-05 | Roadmap gap | testing / roadmap | src/paa/evals | `src/paa/evals/harnesses.py:31-35` ("the two adapters shipped here are **scripte | confirmed | not individually verified | OPEN |
| F-24-06 | Roadmap gap | roadmap | Horizon 1 exit / gate G1 | `docs/operations/2026-11-09-next-spec/g1-decision.md:3` ("Status: PENDING — oper | confirmed | not individually verified | OPEN |
| F-24-10 | Roadmap gap | roadmap | Horizon 2 / decision gate G2 / belief B3 | H2.6 done-when `docs/ROADMAP.md:108` ("A written measurement: what share of the  | confirmed | not individually verified | OPEN |
| F-24-16 | Roadmap gap | roadmap | VISION validation & kill criteria ↔ meas | Belief table `docs/VISION.md:119-127`; validation test `docs/VISION.md:317-337`; | confirmed | not individually verified | OPEN |
| F-24-17 | Roadmap gap | roadmap | src/paa/effects ↔ VISION composability a | Implemented slice: `src/paa/effects/registry.py:1-30` ("effects as ledger rows … | confirmed | not individually verified | OPEN |
| F-25-22 | Roadmap gap | consistency / docs | attest/verify (Scenario J) | src/paa/attest/verify.py:1620-1624 (`observed == 0` → warning only; `ok` at :627 i | confirmed | not individually verified | OPEN |

## Counts by severity

| Severity | Count |
|---|---|
| Critical | 1 |
| High | 45 |
| Medium | 134 |
| Low | 143 |
| Nit | 37 |
| Improvement | 17 |
| Roadmap gap | 9 |

## Coverage: 255/255 first-party files explicitly cited across agent reports; orchestrator assignment covers 255/255 (see REPOSITORY_COVERAGE.md).

Files never explicitly cited in any agent report (all reviewed implicitly via their owning agents' module passes or trivial `__init__.py`):
