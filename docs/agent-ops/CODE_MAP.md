# CODE_MAP — interop completion campaign (run artifact, 2026-12-19)

Working map of the subsystems this campaign touches. Line refs are accurate at main `a882c541`; re-verify before editing (staleness rule).

## WS1 — dispatch / mandate / orchestrator

- `src/paa/agents/dispatch.py` — `DispatchMandate` (:102-119: policy, allowed_write_scope, budget_remaining=None = unbounded); `EnforcementObligations` (:122-135, external spend = provider-enforced); `SubagentAssignment` (:139-157); refusal vocabulary (:52-67: NO_CAPABLE_SUBAGENT, SCOPE_EXCEEDED, POLICY_REFUSED, CONCURRENCY_EXCEEDED, BUDGET_EXCEEDED); candidate filter (:175-300): pinned target = single candidate (:199-214), gates scope→policy→concurrency→budget (:241-300); multi-candidate fallback implicit default.
- `src/paa/agents/manifest.py` — `SubagentManifest` (:76); capabilities free-string frozensets (:311-450); `TIER_OVERCLAIM`/`UNKNOWN_BINDING` registration refusals (:195-231, tiers :68, :125-131); concurrency cap 1..2 (:132-138); `SubagentRegistry._live` in-process reservations (:179-180), acquire/release (:255-290).
- `src/paa/agents/orchestrator.py` — `mediate_delegation` (:750-905): required caps from `_AGENT_REQUIRED_CAPABILITIES` (:78-83), write-scope shim from PolicyProfile (:824-830) — the intersection slot; emits ASSIGNED (:873-882) / REFUSED (:848-853); executes Python `agent.run` only (:901); releases slot+edge in finally (:902-905); auto-manifest for unmanifested agents (:349-367, empty caps+scope); doc-citation pins import placement (:1174-1179).
- `src/paa/agents/base.py` — `AgentContext` (:218-295), `ctx.child()` (:267-292): no mandate/delegated-scope/capability facts today.
- `src/paa/ledger/mandate.py` — `MANDATE_SCHEMA_VERSION=1` (:73); `Scope` (:126-157: workspace, permission_mode, budget, pipelines, tool_call_limit, cost_ceiling_usd); `granted_payload` (:245-266), additive-only `scope_payload` (:188-215); `Mandate` (:218-231); policy_version sha256 (:299-321).
- `src/paa/core/types.py` — `MANDATE_GRANTED/REFUSED` (:265-266); `SUBAGENT_DISPATCH_ASSIGNED/REFUSED` (:429-432); thread events :466-469.
- `src/paa/ledger/replay.py` — `_NO_PHASE_CHANGE` (:323-329, 527-528, 553-554); replay ignores payload content, records unknown event types (:206-214).
- Tests: tests/agents/test_dispatch.py, tests/agents/test_manifest_dispatch_runtime.py, tests/ledger/test_mandate.py (golden v1 :133-190), tests/ledger/test_replay.py.

## WS2 — pipeline RPC / packages

- `src/paa/pipelines/base.py` — `PIPELINE_PROTOCOL="paa-pipeline/1"` (:98); `FACADE_RUNTIME_VERSION="4.1"` (:81); `Capability` 10 members (:101-122); manifest-requestable 7 (registry.py:98-100); `CapabilityToken` (:214-227), `CapabilitySet` (:229-275), `compute_grants` tighten-only (:278-295), profile ceiling (:308-310); `RunLimits` (:344-359).
- `src/paa/pipelines/rpc_host.py` — `_WIRE_METHODS` 11 served (:361-373); `_RESHAPED_METHODS` = {ctx.call_agent, ctx.gate, ctx.policy.check} refused -32601 (:378, :1028-1041); token env `PAA_PIPELINE_TOKENS` (:206, :667-681); `_require_token` -32006 (:1256-1269); frame cap 1 MiB (:193, oversized = -32015 :197-214); seq strict :1077-1091; fingerprint journaling, transport params stripped (:383, :1092-1096); divergence halt (:1108-1129); host = test-only constructor.
- `src/paa_pipeline/client.py` — SDK already exposes ctx.call_agent (:138), ctx.gate (:158), ctx.policy_check (:168); fold mirrors host (:234-317).
- `src/paa/pipelines/journal.py` — event vocab (:95-105); fingerprint = sha256 canonical {method, params} (:149-160); params_shape (:163-194).
- `src/paa/pipelines/replay.py` — decision table (:169-229); PURE_METHODS={think} (:96); D-6 OUTCOME_UNKNOWN for mutating.
- `src/paa/pipelines/conformance.py` — six checks, `CHECK_NAMES` (:80-87); installed_conformance (:2822-3122). No RPC-transport entry, no harness suite.
- `src/paa/pipelines/sandboxed.py` — installed runner one-shot `--paa-args` (:29-39, :376-392); no facade/tokens.
- `src/paa/cli/pipeline.py` — installed pipelines refused at run door (:465-470).
- `src/paa/marketplace/package.py` — kinds closed {skill,agent,playbook,config,bundle,pipeline} (:73); content hash v2 (:113-130); zip-slip rules (:83-111, :310-358); signing_bytes (:237-262).
- `src/paa/marketplace/signing.py` — Ed25519 or HMAC dev fallback (:102-148); `signing_is_secure()` (:55-59).
- `src/paa/marketplace/installer.py` — 5 gates SIGNATURE→CONTENT_HASH→AST_SCAN→PERMISSIONS→SMOKE_TEST (:82-88, :138-202); signature gate fail-closed on fallback (:217-221); registry upsert (:387-436); trusted keys (:464-482).
- `src/paa/pipelines/packages.py` — flow stages source→declaration→compatibility→5 gates→conformance→capability_review→stage (:161-165, :1044-1323); installed packages get no facade v1 (:66-75).
- Tests: tests/pipelines/test_rpc_host.py (1275 lines), tests/pipelines/test_packages.py, tests/marketplace/*.

## WS4/WS5 — models / providers

- `src/paa/models/registry.py` — `ProviderSpec` frozen (:80-113: name, kind literal, default_model/base_url, api_key_env tuple, tier, is_local, aliases, chat paths); `_SPECS` 19 built-ins (:159-288); resolve/build (:312, :320-476); `resolved_api_key` env→CWD .env (:115-129).
- `src/paa/models/base.py` — `ModelTier` LOCAL/FRONTIER (:444-456); `Message` role+content:str (:459-477); `CompletionRequest` (:480-526); `CompletionResponse` text/tokens/finish_reason, no tool_calls/media (:529-570); 0=unreported convention (:529-536); `TurnUsage` honest None (:573-659); `StructuredTurn` (:662-689); `describe()` (:1307-1314); stream default fake (:1287-1305).
- `src/paa/models/router.py` — `EscalatingModelRouter` 2 slots (:166); block_reasons (:387-414); evaluate (:416-442); decision order (:585-628); MODEL_ESCALATED before frontier call (:856-1017); LOCKDOWN fail-closed (:217-221); max_concurrent_streams=2.
- `src/paa/config.py` — ModelSettings knobs (:739-777).
- `src/paa/credentials/broker.py` — `release(consumer, name, requested_scopes)` strict containment (:383-423); env_key prefix PAA_CREDENTIAL_ (:135-142); store 0600 (:186-354); not wired into model layer.
- Tests: tests/models/ (19 files), tests/credentials/test_broker.py.

## ACP / thread harness (WS1 adapters, WS6)

- `src/paa/acp/client.py` — start via SandboxSpec (:174-207); initialize protocolVersion=1 (:247-281); new_session (:283-298); prompt one turn (:300-344); cancel (:346-348); close idempotent (:219-243); permission mediation deterministic policy (:525-600, ask→denied_unattended :698-707); fs read scoped 64KB (:602-648).
- `src/paa/acp/protocol.py` — PROTOCOL_VERSION=1 (:140); agent_message_chunk only (:160-163); parse_prompt_text refuses resource_link (:251-275).
- `src/paa/acp/opencode.py` + `src/paa/cli/acp.py` — binary resolve + `==1.19.6` probe + acp --help (:23-95; cli :316-372); `--pass-env` allowlist 12 provider keys (:159-174), `_provider_environment` refuses unset/non-allowlisted (:177-194).
- `src/paa/thread/harness.py` — `HarnessBinding` (:234-360: evidence_tier_cap default T1, known_bypass_paths, env_allowlist, version_range, host_path_argv); verification vocabulary T1/T2/T3 (:66); `verify_installed_version` sandbox probe (:368-424); `HARNESS_FACTS_UNVERIFIED` (:426-443); vendor rows claude-code/codex/opencode all T1 (:507-594); static registry (:599-605).
- `src/paa/thread/engine.py` — `run_segment` (:651-849): verified binding, probe, handoff packet, workspace manifest, sandbox/recorder run; resume refusals RESUME_WORKSPACE_{CLEAN,DRIFTED,UNKNOWN} (:958-970).
- Tests: tests/acp/ (offline fake_agent), tests/thread/test_harness*.py, tests/credentials/.

## Docs/CI facts

- Gate: `ruff check src tests` → `mypy src` → `pytest tests/ -q`; CI matrix minimal/dev/all (ci.yml:99-122, commands :498-543); status job `scripts/status.py --check` (ci.yml:572-629); coverage 84 (ci.yml:643-710); audit/packaging/embed jobs follow.
- Docs lock: tests/conventions/test_docs_references.py (scope docs/** excl. agent-ops+plans, README, AGENTS); markdown links test_markdown_links.py; AGENTS.md rules at :391-516 (append-only), workflow :518-562.
- Archive convention: docs/plans/archive/README.md; banner `> **Status:** ARCHIVED <date> — <reason>.` at line 1.
