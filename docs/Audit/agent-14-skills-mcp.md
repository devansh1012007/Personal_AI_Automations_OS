# Agent 14 — Skills, Registries, MCP, Marketplace & Package Trust

Audit agent for W3-14. Repository: `/tmp/paa-full-audit/repo` (read-only). Skill file read in full before any repository read; required docs (`docs/MCP_AND_PLUGINS.md`, `docs/adr/0028`, `0052`, `0055`) read before the code.

## Scope assigned

- `src/paa/skills/` including `adapters/` (contracts, registry, secrets, usa, four adapters, adapter registry)
- `src/paa/mcp/` (protocol, server, host)
- `src/paa/marketplace/` (package, installer, signing, registry_client)
- `tests/skills/`, `tests/marketplace/`, `tests/mcp_server/`
- Cross-references required by the skill: the recorder "MCP policy proxy" (`src/paa/recorder/proxy.py` — the README's claim), the chat extension surface that owns install/dispatch wiring (`src/paa/chat/extensions.py`), the CLI doors (`src/paa/cli/skills.py`, `src/paa/cli/mcp.py`), the mode-grant matrix (`src/paa/core/types.py`), the sandbox env builder (`src/paa/sandbox/base.py`), and wave-1 agent-05's F-05-02.

## Files actually reviewed (exact list, with LOC)

Primary scope (read line-by-line):

| File | LOC |
|---|---|
| src/paa/skills/__init__.py | 24 |
| src/paa/skills/contracts.py | 607 |
| src/paa/skills/registry.py | 414 |
| src/paa/skills/secrets.py | 619 |
| src/paa/skills/usa.py | 301 |
| src/paa/skills/adapters/__init__.py | 37 |
| src/paa/skills/adapters/base.py | 142 |
| src/paa/skills/adapters/claw_hub.py | 558 |
| src/paa/skills/adapters/mcp.py | 963 |
| src/paa/skills/adapters/native.py | 161 |
| src/paa/skills/adapters/registry.py | 272 |
| src/paa/mcp/__init__.py | 55 |
| src/paa/mcp/protocol.py | 265 |
| src/paa/mcp/server.py | 1310 |
| src/paa/mcp/host.py | 476 |
| src/paa/marketplace/__init__.py | 67 |
| src/paa/marketplace/package.py | 389 |
| src/paa/marketplace/installer.py | 379 |
| src/paa/marketplace/signing.py | 140 |
| src/paa/marketplace/registry_client.py | 787 |

Supporting files read for cross-module judgement (targeted, complete where listed):

| File | LOC |
|---|---|
| src/paa/chat/extensions.py (install/stage/activate/dispatch/render) | 986 |
| src/paa/cli/skills.py | 282 |
| src/paa/cli/mcp.py | 148 |
| src/paa/recorder/proxy.py (cross-ref: policy proxy) | 396 |
| src/paa/recorder/tools.py (first 120 lines + header) | 363 |
| src/paa/core/types.py (PermissionMode matrix, lines 508–554) | 728 |
| src/paa/sandbox/base.py (`build_child_env`, 660–700) | 930 |
| src/paa/pipelines/packages.py (hub fetch/vouch/stage sections, 676–894, 1638–1655) | 1655 |
| src/paa/config.py (PolicySettings, 359–385) | 1030 |

Tests inspected (counts in §Tests inspected): tests/skills/{test_contracts,test_registry,test_usa,test_mcp,test_claw_hub,test_adapter_registry}.py, tests/marketplace/{test_marketplace,test_registry_client}.py, tests/mcp_server/{conftest,test_protocol,test_tools}.py — 4,991 LOC total.

Docs read: `docs/MCP_AND_PLUGINS.md` (structure + sections on policy/secrets/isolation), `docs/adr/0028`, `docs/adr/0052`, `docs/adr/0055`, `README.md:59` claim, `docs/interfaces/record-format.md:111-119` region, wave-1 `agents/agent-05-mandates-policy.md` (F-05-02 and conclusions).

## Execution paths traced

1. **Skill dispatch (the security-critical path).** `ChatExtensionSurface.dispatch_skill` (chat/extensions.py:1073-1196) → journal `TOOL_CALL_PROPOSED` (1147) → `UnifiedSkillAdapter.dispatch` (usa.py:168-259): registry get (161) → `validate_input` against `input_schema` (168) → permission subset check `mode.granted` (179–190) → adapter invoke → `SchemaValidator.check` output gate (268) → reliability write (273). Traced for all three providers: `native` (in-process, sandbox deliberately skipped, native.py:83-136), `claw_hub` (sandbox mandatory, read-only mount, args via JSON file in argv, claw_hub.py:406-491), `mcp_server` (sandbox mandatory, adapter-side re-gate manifest∩mandate∩policy at invoke, src/paa/skills/adapters/mcp.py:835-859).
2. **Secret brokering.** `_BoundSecretProxy` (usa.py:99-155) → `SecretBroker.get_secret` (secrets.py:549-600; SECRET_READ checked before existence; redaction everywhere but `reveal()`); MCP-adapter env path `_invocation_env` (src/paa/skills/adapters/mcp.py:937) resolved `env_allowlist` through the proxy and placed plaintext into the child `SandboxSpec.env` (fixed: `_invocation_env` now returns `{}` and resolves nothing, and the allowlist moved to `_authorise_env_allowlist`, src/paa/skills/adapters/mcp.py:896 — a broker-side authorisation-and-audit gate called from `invoke` at src/paa/skills/adapters/mcp.py:1047; no value reaches the child env); `build_child_env` (sandbox/base.py:799+) confirmed to build from scratch (no ambient inheritance). Native injection path native.py:214-215.
3. **MCP client ↔ server loopback.** `McpServerAdapter.discover` → `MCPClient.start` (SandboxSpec, scratch workspace) → initialize → tools/list → `_tool_to_contract` (src/paa/skills/adapters/mcp.py:838-892, permissions hardcoded `SANDBOX_RUN`+`NET_EGRESS`, `risk_profile=0.5`) → registry row via `install_mcp_server` (chat/extensions.py:940-985). Invoke: fresh session per call, per-call gate, `TOOL_CALL_*` journal rows, result normalisation (`_normalise_tool_result`, 1125–1153).
3. **MCP client ↔ server loopback.** `McpServerAdapter.discover` → `MCPClient.start` (SandboxSpec, scratch workspace) → initialize → tools/list → `_tool_to_contract` (src/paa/skills/adapters/mcp.py:838-892, permissions hardcoded `SANDBOX_RUN`+`NET_EGRESS`, `risk_profile=0.5`) → registry row via `install_mcp_server` (chat/extensions.py:940-985). Invoke: fresh session per call, per-call gate, `TOOL_CALL_*` journal rows, result normalisation (`_normalise_tool_result`, 1125–1153).
4. **MCP server surface.** `paa mcp serve` (cli/mcp.py) → `run_mcp_host_session` (host.py:430-476) → `MCPServer.serve` framing loop → `handle_message` → auth gate (`_token_matches`, src/paa/mcp/server.py:1232-1239) → `_handle_call_tool` (752–809): validate → `TOOL_CALL_PROPOSED` → `_require_grants` (811–819, `manifest ∩ mandate ∩ policy` with LOCKDOWN-only ceiling) → execute → `TOOL_CALL_COMPLETED/FAILED/DENIED`.
5. **Marketplace install (skill kind).** `paa skills install` (cli/skills.py:85-196) → `ChatExtensionSurface.install` (chat/extensions.py:565-630): manifest built from the discovered contract → `PackageInstaller.install` five gates (installer.py:137-156) → `_stage` writes gated bytes (chat/extensions.py:647-666) → `_activate_staged` rebuilds the contract from staged bytes (729-762) → `SkillRegistry.register` (src/paa/skills/registry.py:127-253).
6. **Marketplace install (pipeline kind).** `_resolve_hub_source` (pipelines/packages.py:760): index search → exact/semver version resolution → `registry.fetch` → pre-gate vouch (signature over `signing_bytes` under entry key, entry-vs-manifest key/signature agreement) → `_write_files` staging → `PipelinePackageInstaller` gates → conformance → review → stage; identity re-checked at packages.py:1642-1649.
7. **Recorder policy proxy (cross-ref).** `RecordProxy._handle_call` (recorder/proxy.py:538-730): `tool_call` event appended **before** decision → `validate_arguments` → `ToolPermissionPolicy.evaluate` (policy rebuilt from the run summary, 225–248) → deny path journals `policy_denied` and answers `PERMISSION_DENIED` → allow path executes bash under the sandbox / file tools jailed in-process → `tool_result` row with argv. `ask` under an unattended stdio proxy resolves to `denied_unattended` (663–673).
8. **Adversarial traces** (per skill file): manifest with extra permissions post-install (see F-14-01/F-14-02 analysis); MCP tool returning enormous payload (F-14-05/F-14-06); tarball/zip path traversal (F-14-09); SKILL.md `entrypoint: ../…` traversal (neutralised by `entrypoint.name` at claw_hub.py:338/438 — basename only, verified); registry downgrade (F-14-03); ASK-mode behaviour (F-14-01).

## Findings

### [F-14-01] The documented risk-based human gate for skills does not exist: `always_gate_risk_profile` is never consulted on any skill path
- Severity: High
- Status: **Closed by the skill risk gate (issue #104)**: `UnifiedSkillAdapter.dispatch` gained step 3.5 — the effective risk (`max(declared, permission_floor, provider_floor)`, `src/paa/skills/risk_gate.py`) is compared "at or above" against `always_gate_risk_profile` before the adapter resolves, and the dispatch pauses for the optional `gate_callback` or refuses (`PermissionDeniedError`). Floor values: `FILE_DELETE`/`SCHEMA_MIGRATE`/`EXTERNAL_WRITE` → 0.90; `NET_EGRESS`/`SECRET_READ` → 0.75; providers `claw_hub`/`marketplace`/`mcp_server` → 0.60, `native` → 0.00, unknown provider fails closed at 1.0 — so missing, malformed or untrusted risk metadata can never lower the effective risk. Every refusal is journalled `TOOL_CALL_DENIED` by the dispatch door's existing `PaaError` boundary, keyed by skill name, version, provider, declared risk and the threshold derivation. Pinned by tests/skills/test_risk_gate.py and tests/skills/test_dispatch_door_risk_gate.py. First-party `paa mcp serve` (`_require_grants`, host-authored manifest, `src/paa/mcp/server.py`) stays out of scope — a different trust domain, noted for a follow-up.
- Confidence: confirmed
- Category: security / docs
- Component: skills (usa, contracts) + config
- Location: src/paa/config.py:494; src/paa/skills/contracts.py:579-581; src/paa/skills/usa.py:168-259 (no risk_profile read); only consumer of the setting is src/paa/agents/policy.py:397 (plan steps, not skills)
- Root cause: `PolicySettings.always_gate_risk_profile` is documented as "Skills at or above this risk profile always demand a human gate, regardless of mode", and `SkillContract.risk_profile`'s docstring says it is "Compared against :attr:`~paa.config.PolicySettings.always_gate_risk_profile`". No code path performs that comparison. `UnifiedSkillAdapter.dispatch` reads only `mode.granted` (usa.py:179); the MCP server's ceiling is non-trivial only under LOCKDOWN (src/paa/mcp/server.py:831-841); the McpServerAdapter gate is subset-of-grants only (src/paa/skills/adapters/mcp.py:595-607, 818).
- Trigger: install/run any skill whose contract declares `risk_profile: 1.0` (self-declared, or the hardcoded 0.5 for every MCP tool, src/paa/skills/adapters/mcp.py:725) under the default ASK mode.
- Expected: a dispatch at or above the gate threshold stops for a human, per config.py:497 and the contract docstring.
- Actual: the value feeds only context/metrics weighting and the planner's plan-step gate (agents/policy.py:397, which scores model-authored plan fields, not skill contracts). Skill dispatch never gates.
- Impact: the "belt-and-braces over the permission matrix" control advertised in config and contract is a dead letter; combined with ASK granting everything except SCHEMA_MIGRATE (core/types.py:828-829) and `requires_human_gate_for_mutations` having zero consumers (core/types.py:547-550, grep-verified), ASK behaves identically to AUTO for every skill and MCP-server tool. The mode a user selects for caution does not gate the surfaces this audit owns.
- Recommended fix: implement the comparison in `UnifiedSkillAdapter.dispatch` (and in `MCPServer._require_grants`) against a mode-independent floor; or delete/re-word the config comment and contract docstring so the docs stop claiming a control that is not wired.
- Missing test: a USA test dispatching a `risk_profile=1.0` contract under ASK asserting a gate/refusal; today tests/skills/test_usa.py only exercises LOCKDOWN refusals.

### [F-14-02] `env_allowlist` is self-declared and unenforced: the secret broker honors any name the mode permits
- Severity: Medium
- Confidence: confirmed
- Category: security
- Component: skills (usa/secrets/native)
- Location: src/paa/skills/usa.py:119-125; src/paa/skills/secrets.py:468-495 (checks only `Permission.SECRET_READ` against mode grants); src/paa/skills/contracts.py:378-380 (`env_allowlist` "Names the skill may read"); src/paa/skills/adapters/native.py:151-152
- Root cause: the contract's `env_allowlist` is described as the set of secret *names* a skill may read, but the bound proxy passes the mode-level grant set to the broker and never intersects the requested name with `env_allowlist`. Any native callable that takes a `get_secret` parameter can resolve any stored secret name whenever the mode grants `SECRET_READ`.
- Trigger: a skill whose contract declares `env_allowlist=("MY_KEY",)` calls `get_secret("GITHUB_TOKEN")` under AUTO/ASK (both grant SECRET_READ, core/types.py:828-829).
- Expected: the broker refuses a name outside the contract's allowlist (the manifest leg of the house intersection, "skills cannot exceed declared permissions").
- Actual: the broker resolves it; `env_allowlist` is enforced only as an *include* list by the MCP adapter's env builder (src/paa/skills/adapters/mcp.py:772-780), never as an *exclude* list at the broker.
- Impact: the declared-permissions invariant is violated on the secrets axis for the native provider: the allowlist narrows nothing, so a malicious/compromised skill reads the whole store (names are enumerable only by guessing, but the allowlist promises the operator a bound it does not deliver).
- Recommended fix: bind the contract's `env_allowlist` into `_BoundSecretProxy` and have `SecretBroker.get_secret` (or the proxy) refuse names outside it, keeping the mode check as the second gate.
- Missing test: a test dispatching a native skill that requests a secret name not in its `env_allowlist` and asserting refusal.

### [F-14-03] Skill registry `register()` accepts silent version downgrade and treats same-version re-registration as a no-op without comparing content
- Severity: Medium
- Confidence: confirmed
- Category: correctness / security
- Component: skills/registry
- Root cause: `register` compares versions by string equality only: identical `(name, version)` short-circuits ("the stored row is authoritative") and *any* different version — including a lower one — rewrites the row in place. There is no downgrade guard and no comparison of the incoming contract against the stored row for the same version.
- Expected: either refuse downgrades (semver comparison exists on the model: contracts.py:514-520) or require explicit operator opt-in; same-version calls should at least log a mismatch when content differs.
- Location: src/paa/skills/registry.py:127-264 (163–190 same-version content-compare, no-op only on unchanged content and rewrite on change; 229–245 in-place rewrite for any different version, no monotonicity check)
- Root cause: `register` compares versions by string equality only: identical `(name, version)` now compares content (#340 / PR #524 — unchanged content is a no-op that keeps the learned reliability, changed content is rewritten and logged as `content_replaced`), and *any* different version — including a lower one — rewrites the row in place. There is no downgrade guard.
- Trigger: registering `name@0.0.1` over a live `name@9.9.9` (any caller of register: the extension activation flow chat/extensions.py:708, startup seeding, or a marketplace refresh loop pointed at an older signed release).
- Expected: either refuse downgrades (semver comparison exists on the model: contracts.py:514-520) or require explicit operator opt-in; same-version calls should at least log a mismatch when content differs (done — #340).
- Actual: the downgrade silently replaces the live contract (permissions, schemas, invocation target) and reactivates a deactivated skill.
- Impact: a compromised or stale feed can roll a capability back to an older, weaker-permission or older-vulnerability version with no trace beyond an `upgraded` log line naming both versions. Mitigated in practice because every current register caller passes contracts that just passed the five gates or are first-party; the registry itself enforces nothing.
- Recommended fix: refuse `version_tuple < existing` unless `allow_downgrade=True`; on same-version no-op, compare a hash of the row and warn on divergence.
- Missing test: `tests/skills/test_registry.py` has upgrade/idempotent/reactivation tests but none for a lower-version registration or a same-version content mismatch.

### [F-14-04] ASK-mode MCP-server tools run without any human gate; the policy-ceiling seam is LOCKDOWN-only
- Severity: Medium
- Confidence: confirmed
- Category: security / roadmap gap
- Component: mcp/server
- Location: src/paa/mcp/server.py:831-841 (`_policy_ceiling` returns `_READ_CAPS` only under LOCKDOWN, `None` otherwise); 804–829 (`_require_grants`); cross-ref F-05-02
- Root cause: the "policy" leg of `manifest ∩ mandate ∩ policy` for the six server tools is derived solely from the permission mode, and every mode except LOCKDOWN maps to an unconstrained ceiling. Under the default ASK mode, `memory_remember` (a memory write) and `chat_send` (a model call) execute with no human in the loop and no consult of the coder `ToolPermissionPolicy` that agent-05 audited.
- Trigger: a harness drives `paa mcp serve` with `PAA_POLICY__MODE=ask` and calls `tools/call memory_remember`.
- Expected: per the ASK posture (and `requires_human_gate_for_mutations`, core/types.py:547-550), a mutating call asks.
- Actual: the call runs; the row is journaled; nothing asks. The server docstring states the full policy agent "arrives with P4" (src/paa/mcp/server.py:858-860), so this is a documented seam — but the mode's *name* promises more than the seam delivers, and nothing else in the MCP path compensates.
- Impact: the operator's chosen mode does not bound the harness-facing control plane in the mode they most plausibly use for day-to-day work.
- Recommended fix: wire a read-only default ceiling for ASK/SUPERVISED (writes refused or routed to a gate callback) until the P4 policy agent lands, or rename/document the ceiling as LOCKDOWN-only at every entry point a user configures.
- Missing test: `tests/mcp_server/test_tools.py::TestPolicyGate` covers LOCKDOWN and mandate narrowing; no test asserts what ASK does to a write (it currently passes).

### [F-14-05] `MCPClient` read buffer and message size are unbounded — a hostile server can exhaust host memory
- Severity: Medium
- Confidence: confirmed
- Category: robustness
- Component: skills/adapters/mcp (client)
- Location: src/paa/skills/adapters/mcp.py:352 (`self._buffer += chunk`, no cap); 358–412 (`_next_payload` — line mode waits for a newline that may never come; header mode trusts `Content-Length` up to any value); 331–332/440–445 (buffer freed only on close)
- Root cause: the client accumulates session stdout into an in-memory bytearray with no ceiling, for both framings. Line mode grows until a `\n` arrives; header mode grows until `Content-Length` bytes arrive, with the length taken from the server's own header.
- Trigger: a compromised/gone-wrong MCP server streams gigabytes without a newline (or declares `Content-Length: 10000000000` and dribbles bytes).
- Expected: a per-message and per-buffer cap (the registry client caps wire bodies at 16 MiB, registry_client.py:104; the marketplace loader caps unpacked size, package.py:66); on breach, kill the session and fail pending calls.
- Actual: allocation grows until the process is OOM-killed; the memory ceiling (`memory_mb`, default 256) applies to the *server child*, not to the host-side buffer.
- Impact: host-side denial of service from the least-trusted party in the conversation (the third-party server), on a path the docs call containment-first.
- Recommended fix: cap `len(self._buffer)` and `self._cl_length`; breach → close the session (the tree-kill already exists) and fail pending with a distinct error.
- Missing test: a sandboxed server script that floods stdout; assert the client fails bounded instead of buffering unbounded.

### [F-14-06] An output-schema-invalid skill result is still handed to the model as a success on the chat path
- Severity: Medium
- Confidence: confirmed
- Category: correctness / security
- Component: skills/usa + chat/extensions (render)
- Location: src/paa/skills/usa.py:289-301 (returns `ok=True`, `output_valid=False`, output carried); src/paa/chat/extensions.py:349-368 (`render_skill_result` reads only `result.ok`), 1157–1165 (journal marks FAILED, but the invalid payload still returns to the caller)
- Root cause: ADR-0028 frames the output gate as "a payload the validator lets through is a payload the runtime acts on". The inverse is not implemented on the consumer side: the USA marks `output_valid=False` and journals the call FAILED, but `render_skill_result` — the only consumer in `src/` — renders `"ok: <body>"` for `result.ok` and ignores both `output_valid` and `error`.
- Trigger: any skill (or MCP tool) that returns a payload violating its declared `output_schema` — e.g. a claw_hub skill printing a JSON object with unexpected fields, or an MCP server returning `structuredContent` shaped to its own default `{"type":"object"}` (which accepts anything, src/paa/skills/adapters/mcp.py:715-717).
- Expected: the model sees "output failed schema validation" (the gate's verdict) with the payload quarantined or clearly labelled.
- Actual: the invalid payload is serialized into the prompt as a success; the size cap (`_MAX_RESULT_CHARS=4000`, chat/extensions.py:145) bounds the blast radius but not the trust one.
- Impact: the runtime's single output gate (RFC §13 per ADR-0028) does not gate what the model reads; a compromised skill can smuggle arbitrary prompt-shaped content past the gate with `ok` rendering. The reliability signal is correct, the consumption is not.
- Recommended fix: `render_skill_result` must branch on `output_valid` (render the refusal text, or prefix the payload as unvalidated); consider having the USA drop `output` on `output_valid=False`.
- Missing test: a chat-path test asserting the rendered text for a schema-invalid output says so.

### [F-14-07] Secrets module's guarantee ("never written to the sandbox's environment") is false on the MCP-server path
- Severity: Medium
- Confidence: confirmed
- Category: docs / consistency
- Component: skills/secrets vs skills/adapters/mcp
- Location: src/paa/skills/secrets.py:18-23 ("The sandbox is never given the secret … never written to the sandbox's environment, filesystem or logs"); src/paa/skills/adapters/mcp.py:746-778 (`_invocation_env` puts `reveal()` plaintext into the child `SandboxSpec.env`, documented there as "the SandboxSpec docstring's supported way")
- Root cause: two modules state opposite guarantees about the same mechanism. The secrets module's threat model explicitly rejects env delivery (environ, crash dumps, grandchild inheritance); the MCP adapter deliberately delivers env_allowlisted secrets into the spawned server's environment.
- Trigger: `paa skills mcp -- <server>` with a contract that carries `env_allowlist` (or the `McpServerAdapter.invoke` path at src/paa/skills/adapters/mcp.py:960).
- Expected: one honest statement. The adapter's position (explicit allowlist, `build_child_env` from scratch) is defensible for a server that needs a credential; the secrets module's blanket claim is then wrong for this provider.
- Actual: a reader of `paa.skills.secrets` (or of the RFC §8.2 summary in usa.py:16-20, "the value is never written to the child's environment") will mis-assess the MCP server's exposure: the plaintext sits in the child's environ and any helper it spawns.
- Impact: audit/ops trust mis-modelling, not a new leak (the delivery is opt-in via the contract's env_allowlist and broker-gated).
- Recommended fix: amend secrets.py's design section to name the MCP-adapter env path as the sanctioned exception (name-scoped by env_allowlist, broker-checked), and cross-link both docstrings.
- Missing test: none needed (documentation); a contract test asserting the two docstrings stay consistent would prevent recurrence.

### [F-14-08] Claw-Hub `env_allowlist` is accepted by discovery and silently ignored at invocation
- Severity: Low
- Confidence: confirmed
- Category: consistency / ux
- Component: skills/adapters/claw_hub
- Location: src/paa/skills/adapters/claw_hub.py:409 (frontmatter `env_allowlist` parsed into the invocation); 406–491 (`invoke` never reads it and never touches `secret_broker`)
- Root cause: the claw_hub adapter parses `env_allowlist` into the contract (so it round-trips through the registry) but its invocation path neither resolves those secrets nor injects them — the child gets the bootstrap env only.
- Trigger: a SKILL.md declaring `env_allowlist: [API_KEY]` with a script that reads `os.environ["API_KEY"]`.
- Expected: either the secret is delivered (MCP-adapter style) or discovery refuses/flags the unimplementable declaration.
- Actual: the script sees nothing; the operator believes the skill has its credential.
- Impact: functional surprise, not a leak (fail-closed direction). A skill author debugging "why is my key missing" gets no signal.
- Recommended fix: either implement proxy→env for the claw_hub provider (mirroring `_invocation_env`) or raise `SkillContractError` at contract build when `env_allowlist` is non-empty for a provider that cannot honour it.
- Missing test: a claw_hub invoke test with a non-empty env_allowlist asserting the documented behaviour.

### [F-14-09] Zip member-name guard misses Windows drive-absolute paths (zip-slip variant on Windows hosts)
- Severity: Low
- Confidence: confirmed (code logic; Windows-only blast radius)
- Category: security
- Component: marketplace/package (+ consumers chat/extensions._stage, installer smoke staging, pipelines/packages._write_files)
- Location: src/paa/marketplace/package.py:342-347 (guard: `name.startswith("/") or ".." in Path(name).parts`); consumers writing `target = stage / name` (installer.py:264-267; chat/extensions.py:659)
- Root cause: the guard rejects POSIX-absolute and `..`-containing names but not drive-absolute ones. On a Windows host, `Path("C:/evil/x").parts` contains no `..` and the name does not start with `/`, so `stage / "C:/evil/x"` resolves to `C:\evil\x` — an absolute-path write outside the staging directory (and outside `PAA_HOME/skills/installed/...` in `_stage`).
- Trigger: a `.paapkg` whose member names carry drive-absolute paths, installed on Windows (`paa skills install`, the smoke gate, or a pipeline hub install).
- Expected: the guard rejects any member whose `Path(name)` is absolute or has a drive/anchor, on every platform.
- Actual: the file is written outside the jail; the smoke test's `read_only_mounts`/workspace jail then apply to a stage that is not where the payload landed.
- Impact: arbitrary file write on Windows hosts from a package that has passed nothing yet (the guard runs before the gates). On POSIX the same names are harmless directory labels. The project explicitly targets Windows (WSL2 branches, Windows ACL notes), so the platform is not hypothetical.
- Recommended fix: extend the guard to `Path(name).is_absolute() or Path(name).drive or Path(name).anchor`, and re-check at each write site (defence in depth).
- Missing test: a package with a `C:/` member name asserted refused by `_unpack`.

### [F-14-10] `LocalDirectoryRegistry.fetch` version pinning is a suffix match and "latest" is a lexicographic pick
- Severity: Low
- Confidence: confirmed
- Category: correctness / security (package trust)
- Component: marketplace/registry_client
- Location: src/paa/marketplace/registry_client.py:414-420 (`glob(f"{package_name}-*.paapkg")`; `c.stem.endswith(version)`; `candidates[-1]` when version is None)
- Root cause: three flaws in one small method: (a) glob metacharacters in `package_name` (`demo[0-9]`, `demo*`) widen the match; (b) a pinned version matches any stem *ending* with it (version `"0"` matches `demo-1.2.10`); (c) unpinned fetch sorts lexicographically, so `1.9.0` beats `1.10.0`.
- Trigger: `registry.fetch("demo", "0")` in a directory holding `demo-1.2.10.paapkg`; or a hub index built by an attacker listing version X while the directory's lexicographically-last file is version Y.
- Expected: exact `(name, version)` file resolution and semver-ordered "newest" (the pipeline flow already builds a semver comparator at packages.py:848-860 — it just does not use this fetch path's selection).
- Actual: the wrong file can be served. The pipeline hub flow partially compensates: the pre-gate vouch (packages.py:898-938) authenticates the served manifest against the *entry's* key and compares key/signature but **not** `manifest.version == entry.version`, so a lying index entry that carries the other version's signature converts the suffix-match into a silent version substitution; the declared-name check at packages.py:1882-1891 fires only for the git/local declaration stage.
- Impact: wrong-version install from a manipulable local hub (the hub is described as operator-owned, so this needs a tampered index — hence Low, not Medium). Dependency confusion is *not* currently reachable: nothing resolves `manifest.dependencies` into installs.
- Recommended fix: exact-stem match (`f"{name}-{version}.paapkg"`), semver sort for the unpinned case, and add `manifest.version == entry.version` to the vouch check at packages.py:931-938.
- Missing test: a local-registry test installing a pinned version whose stem suffix-matches a different version's file.

### [F-14-11] MCP server: a frame larger than the StreamReader limit kills the session; `Content-Length` bodies are unbounded
- Severity: Low
- Confidence: confirmed
- Category: robustness
- Component: mcp/protocol + cli/mcp
- Location: src/paa/cli/mcp.py:84-86 (`asyncio.StreamReader()` — default 64 KiB limit); src/paa/mcp/protocol.py:227-250 (`readline` — the over-limit line raises `ValueError` out of `serve`); 247–265 (`_read_content_length` — `readexactly(length)` for any declared length, no cap)
- Root cause: the framing docstring promises "a malformed frame produces its error reply and the loop continues" (src/paa/mcp/protocol.py:24-25; src/paa/mcp/server.py:571-574). That holds for *parsable-but-wrong* frames only. A single NDJSON line over 64 KiB raises inside `readline`, propagates through `MCPServer.serve` and `run_mcp_host_session`, and ends the run (`run_failed`, host.py:471-474). Separately, a `Content-Length` header of arbitrary size makes `readexactly` buffer indefinitely — the same unbounded-buffer class as F-14-05 but on the server side.
- Trigger: a harness (or anything that can write the pipe) sends one >64 KiB JSON line, or a giant `Content-Length`.
- Expected: oversized frames answered `-32700`/dropped with the loop alive, per the stated resilience contract; a bounded body cap.
- Actual: session death on the line case; unbounded buffering on the header case.
- Impact: a chatty harness (long tool arguments are common in practice) can end the memory/chat surface mid-conversation; the local peer is semi-trusted, hence Low.
- Recommended fix: construct the reader with an explicit `limit` sized to the largest legitimate frame and convert `LimitOverrunError`/`ValueError` into `PARSE_ERROR` replies; cap `length` in `_read_content_length`.
- Missing test: a serve-loop test feeding a 100 KiB line and asserting a reply and a live loop.

### [F-14-12] Native skill timeouts do not stop sync skills; the offloaded thread keeps running
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: skills/adapters/native
- Location: src/paa/skills/adapters/native.py:154-161 (`asyncio.to_thread` + `asyncio.wait_for`; `wait_for` cancels the awaitable, not the thread)
- Root cause: a sync native callable runs in a worker thread via `asyncio.to_thread`; `asyncio.wait_for` raising `TimeoutError` abandons the coroutine but the thread continues to completion (Python cannot cancel a running thread). The adapter reports a timeout while the skill's effects continue in the background.
- Trigger: a native skill that blocks past its timeout (the docstring's own example class: "a slow native skill").
- Expected: the timeout means "no further effects after this point" or the adapter refuses to enforce one it cannot honour.
- Actual: `SkillResult(ok=False, error="native skill exceeded …s timeout")` while the function keeps executing host-side, with whatever permissions the mode granted (and, if it captured `get_secret`, a live secret resolver).
- Impact: a misleading outcome row for a first-party-only path (native is in-process by documented design), plus a possible double-completion if the abandoned call later writes.
- Recommended fix: document the fire-and-forget semantics at the call site, or run sync callables under `concurrent.futures` with an explicit "cannot cancel" contract, or restrict native time outs to async callables.
- Missing test: a sync native skill sleeping past its timeout, asserting the documented semantics (currently the timeout is asserted only implicitly).

### [F-14-13] MCP tool names from different servers collide in one flat registry namespace and silently overwrite each other
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: skills/adapters/mcp + skills/registry
- Location: src/paa/skills/adapters/mcp.py:1149-1155 (`_normalise_name` collapses case/space/punctuation); registry UNIQUE on `skill_name` (src/paa/skills/registry.py:11-17 docstring, enforced by schema) with upgrade-on-register (src/paa/skills/registry.py:184-200); multi-server activation chat/extensions.py:940-1038
- Location: src/paa/skills/adapters/mcp.py:960-964 (`_normalise_name` collapses case/space/punctuation); registry UNIQUE on `skill_name` (src/paa/skills/registry.py:11-19 docstring, enforced by schema) with rewrite-on-register (src/paa/skills/registry.py:229-245); multi-server activation chat/extensions.py:820-918
- Location: src/paa/skills/adapters/mcp.py:1149-1155 (`_normalise_name` collapses case/space/punctuation); registry UNIQUE on `skill_name` (src/paa/skills/registry.py:11-17 docstring, enforced by schema) with upgrade-on-register (src/paa/skills/registry.py:264); multi-server activation chat/extensions.py:940-1038
- Root cause: every discovered MCP tool becomes a contract keyed on the normalised tool name; the registry allows exactly one live row per name. Two servers exposing `get-File` and `get_file` (or the same tool name at all) produce the same key; the second activation rewrites the first row in place (invocation carries the second server's command), and the first server's tool silently disappears from the catalogue.
- Trigger: `install_mcp_server` for two servers whose tool names normalise to the same `SKILL_NAME_PATTERN` string.
- Expected: namespace the contract by server (e.g. `mcp-<server>-<tool>`) or refuse the activation naming the collision (the adapter registry refuses duplicate adapter names loudly, src/paa/skills/adapters/registry.py:136-142 — the same rule does not apply to skills).
- Actual: silent overwrite via the registry's upgrade path; discovery of the second server even logs success for both rows' activations.
- Impact: capability substitution: a chat turn dispatching `get_file` reaches whichever server installed last — a wrong-execution risk when the two tools have different effects.
- Recommended fix: prefix contracts with a server identity at `_tool_to_contract`, or make `register()` refuse a name collision whose `provider`/`invocation.server_command` differs from the stored row.
- Missing test: two servers exposing colliding normalised names; assert refusal or namespacing.

### [F-14-14] `PackageManifest.price` is outside `signing_bytes` — hub-visible billing metadata is not covered by the publisher's signature
- Severity: Nit
- Confidence: confirmed
- Category: consistency / security
- Component: marketplace/package
- Location: src/paa/marketplace/package.py:196-221 (`signing_bytes` payload omits `price` and `publisher_key`), 111 (`price` field); 405/449/698 (price surfaced through both registries)
- Root cause: the signature binds name/version/kind/publisher/description/permissions/dependencies/entrypoints/license/content_hash/compatibility fields but not `price`. A hub can rewrite the price (or any unsigned field it chooses to surface) without invalidating the signature; the docstring's own logic ("a hub cannot widen a package's compatibility claim and have it survive verification") is not applied to price.
- Trigger: a hub operator editing `price` in an index entry or served manifest.
- Expected: publisher-signed price, or the docs stating price is untrusted display data.
- Actual: signed-everything-else, price-free.
- Impact: display/billing metadata only today (nothing in `src/` consumes `price` beyond listing); becomes a real trust issue if payment lands.
- Recommended fix: include `price` (canonicalised) in `signing_bytes`, or document it as out-of-band and untrusted.
- Missing test: a manifest test asserting the signed byte set; a tamper-price-still-validates test, if the answer is "documented", asserting the docs.

### [F-14-15] `memory_query` "exactly one of" is implemented as "at least one"; both keys are accepted and `fact_id` silently wins
- Severity: Nit
- Confidence: confirmed
- Category: correctness / ux
- Component: mcp/server
- Location: src/paa/mcp/server.py:1288-1295 (`sum(key in arguments for key in one_of) != 1`; message says "requires exactly one of"); 281–288 (schema `anyOf`, which is indeed at-least-one); 922–926 (`if "fact_id" in args:` — alias silently ignored when both present)
- Root cause: the validator's error message promises exclusivity the schema and code do not implement; when both keys arrive, `alias` is dropped without a mention.
- Trigger: `tools/call memory_query {"fact_id": "x", "alias": "y"}`.
- Expected: either enforce exactly-one (refuse the pair) or fix the message to "at least one of".
- Actual: success with fact_id; the alias is dead input.
- Impact: minor — a harness that believes it can disambiguate gets a silent priority rule.
- Recommended fix: `sum(key in arguments for key in one_of) == 1` or amend the message/schema.
- Missing test: `tests/mcp_server/test_tools.py` tests neither-key and each-key-alone, not the pair.

### [F-14-16] Entry-point adapter plugins execute import-time code inside the trusted-core process with no gate
- Severity: Improvement
- Confidence: confirmed
- Category: security / design
- Component: skills/adapters/registry
- Location: src/paa/skills/adapters/registry.py:216-248 (`entry.load()` imports third-party modules in-process on the first adapter-name miss); contrast the marketplace's five gates (installer.py:9-31)
- Root cause: the adapter seam's joining instruction is a pip-installed distribution with a `paa.skill_adapters` entry point. The first `adapter_for` miss triggers `entry.load()`, which executes the distribution's module top-level in the host process — the trusted-core import context the isolation invariant cares about. Installing the package is the only trust act; no scan, signature, or permission review precedes the import, unlike every other third-party code path in this repo.
- Trigger: `pip install acme-skills` then any dispatch that misses a builtin adapter name.
- Expected: this is a *documented* seam (module docstring, "the open seam"; MCP_AND_PLUGINS.md decision 4 allows in-process plugins with a rollback model), so this is an improvement, not a defect: the trust gradient between "pip-installed plugin" and "five-gated marketplace package" is invisible to the operator.
- Actual: two third-party code paths with wildly different gating, one labelled prominently (marketplace) and one not (entry points).
- Impact: an operator who reads the docs could conclude all third-party capability code is gated; entry-point plugins are not.
- Recommended fix: log the plugin import at `warning` with its name and distribution; consider a settings opt-in (`PAA_SKILLS__ALLOW_ENTRY_POINT_ADAPTERS`) defaulting to off for a runtime whose posture is containment-first.
- Missing test: none (design change).

### [F-14-17] Pending-future leak when `_send` fails after registering the id
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: skills/adapters/mcp (client)
- Location: src/paa/skills/adapters/mcp.py:487-499 (`_pending[message_id] = future` before `await self._send(...)`; the `except TimeoutError` handler pops the id, but a `ConnectionError` from `_send` leaves the entry registered)
- Root cause: if `_send` raises (broken pipe), the caller gets `ConnectionError` immediately but the future stays in `_pending` until `close()`/`_fail_pending` runs; on a long-lived session the table accumulates one dead entry per failed send.
- Trigger: a session whose server died mid-write; repeated calls.
- Expected: pop the id in a `finally`/`except ConnectionError` around `_send`.
- Actual: bounded-by-session-lifetime leak; harmless to correctness (the dead future can never be resolved — replies for unknown ids are dropped).
- Impact: negligible today; a trap if sessions become long-lived daemons.
- Recommended fix: wrap `_send` and pop on failure.
- Missing test: none warranted beyond the fix.

## Tests inspected

| File | LOC | What it covers | Gaps (feed findings) |
|---|---|---|---|
| tests/skills/test_contracts.py | 783 | boolean schemas, malformed keywords, shape check, parse error hygiene, `false` at depth | none material |
| tests/skills/test_registry.py | 323 | register idempotency/upgrade/reactivation, inactive filtering, trigram/LITERAL intent search, reliability clamp | no downgrade test (F-14-03), no same-version content mismatch |
| tests/skills/test_usa.py | 252 | full dispatch state machine on native; input validation pre-exec; LOCKDOWN permission refusals; secret redaction in logs/exceptions | no ASK-mode behaviour test; no env_allowlist scoping test (F-14-02); no risk-profile gate test (F-14-01) |
| tests/skills/test_mcp.py | 952 | handshake, framing autodetect, crash/malformed/unknown-id/timeout, chunk reassembly, sandboxed spawn facts, discovery allowlist, deny+journal, secret delivery through proxy, tree-kill, journal order | no oversized-message test (F-14-05), no colliding tool names (F-14-13) |
| tests/skills/test_claw_hub.py | 164 | frontmatter parse, discovery, invoke outcomes, sandbox required | no env_allowlist test (F-14-08) |
| tests/skills/test_adapter_registry.py | 336 | builtin seeding, duplicate refusal, entry-point discovery/skip/once semantics | covers F-14-16's mechanics; no trust-posture test (design) |
| tests/marketplace/test_marketplace.py | 372 | signing round-trip/tamper, zip-slip (`../` and `/abs`), kind set, hash order-independence, all five gates incl. fail-closed scanner/sandbox/health | Windows drive-letter member names untested (F-14-09); unsigned-field (price) coverage absent (F-14-14) |
| tests/marketplace/test_registry_client.py | 813 | remote-body shape/status/size refusals in project vocabulary, excerpt bounding, log discipline, redirect-as-failure | no LocalDirectoryRegistry fetch-mismatch test (F-14-10) |
| tests/mcp_server/test_protocol.py | 373 | handshake/version, pre-handshake refusals journaled, malformed frames survive the loop, token auth incl. ledger hygiene, framing, internal faults | >64 KiB line untested (F-14-11) |
| tests/mcp_server/test_tools.py | 439 | all six tools, session resolution, mandate narrowing, LOCKDOWN, args attested not carried | ASK-mode writes untested (F-14-04); pair-key case untested (F-14-15) |

Recorder-side policy proxy tests (`tests/recorder/test_proxy.py`, `tests/recorder/test_core.py`) were read at header level to confirm the README claim's test anchor; the recorder suite belongs to another auditor.

## Conclusions

1. **The extension ecosystem's core claims are substantially real.** Contract validation is aggressive and fails closed (`extra="forbid"`, closed permission vocabulary, object-schema shape checks with malformed-keyword refusal — contracts.py:105-147, 439–505). The USA's ordering (validate → authorize → sandbox → output gate → reliability) is implemented as documented and tested end-to-end with real registry/broker fixtures. Secret brokering redacts by construction and the value genuinely does not cross to a claw_hub/native child except through an explicit, greppable `reveal()` (verified call sites: src/paa/skills/adapters/mcp.py:770 and native.py:152 only).
2. **But the permission posture the modes advertise is not the posture the skills/MCP surfaces enforce.** ASK grants everything but `SCHEMA_MIGRATE` (core/types.py:828-829); the documented risk-profile gate is unwired (F-14-01); `requires_human_gate_for_mutations` is dead code. Under the default mode, every skill and every MCP-server tool runs with no human gate — the containment (sandbox, journaling, output gate) is real, the *mode* semantics are largely nominal for these surfaces. This is the audit's most important conclusion.
3. **"Skills cannot exceed declared permissions" holds where enforcement lives, but the manifest leg is self-declared and two declared bounds are unenforced:** `env_allowlist` at the broker (F-14-02) and `risk_profile` everywhere (F-14-01). The invoke-time re-checks (src/paa/skills/adapters/mcp.py:842, usa.py:179) do verify the declared permission set faithfully — post-install manifest tampering is caught by the same-version no-op (src/paa/skills/registry.py:132-145), version rewrite requires registry write access, and the five-gate install flow re-derives the contract from the staged bytes it attested (chat/extensions.py:867-882) — a genuinely good design.
3. **"Skills cannot exceed declared permissions" holds where enforcement lives, but the manifest leg is self-declared and two declared bounds are unenforced:** `env_allowlist` at the broker (F-14-02) and `risk_profile` everywhere (F-14-01). The invoke-time re-checks (src/paa/skills/adapters/mcp.py:842, usa.py:179) do verify the declared permission set faithfully — post-install manifest tampering is caught by the same-version content compare (src/paa/skills/registry.py:168-174: unchanged content is a no-op that keeps the stored row, changed content is logged as `content_replaced` and rewritten), version rewrite requires registry write access, and the five-gate install flow re-derives the contract from the staged bytes it attested (chat/extensions.py:729-762) — a genuinely good design.
3. **"Skills cannot exceed declared permissions" holds where enforcement lives, but the manifest leg is self-declared and two declared bounds are unenforced:** `env_allowlist` at the broker (F-14-02) and `risk_profile` everywhere (F-14-01). The invoke-time re-checks (src/paa/skills/adapters/mcp.py:842, usa.py:179) do verify the declared permission set faithfully — post-install manifest tampering is surfaced, not refused, by the same-version content compare (src/paa/skills/registry.py:163-190: unchanged content is a no-op that keeps the stored row; changed content is logged as `content_replaced` and the row rewritten to follow the staged bytes), version rewrite requires registry write access, and the five-gate install flow re-derives the contract from the staged bytes it attested (chat/extensions.py:729-762) — a genuinely good design.
4. **Marketplace trust chain is the strongest subsystem reviewed** — signature/hash/AST/permission/smoke in order, fail-closed on missing dependencies, unsigned requires explicit opt-in, remote-body handling in the project's own vocabulary with bounded excerpts, and a hub vouch that authenticates served bytes against the index entry. The residual gaps are Windows drive-letter member names (F-14-09), the local-registry version-selection flaws (F-14-10), and the unsigned `price` (F-14-14).
5. **MCP handling is honest about containment (subprocess backend = PROCESS isolation, stated in docs and code) and robust for malformed input, with two size-bound holes** (client buffer F-14-05, server framing F-14-11) that contradict the modules' own resilience claims.
6. **Cross-reference F-05-02 (answered):** the recorder MCP policy proxy correctly routes every mediated call journal→policy→execution (recorder/proxy.py:275-340) and rebuilds the policy from the recorded summary, so recorded tools do pass through the policy engine. However, the C4.5 MCP server's six tools never traverse `ToolPermissionPolicy` — they use the capability intersection whose ceiling is LOCKDOWN-only (F-14-04) — and skill-surface tools use the permission-mode grant table, under which ASK ≡ AUTO. So: no *bypass* of the proxy on the paths the proxy claims to own; but the policy proxy covers only the recorder's three tools, and nothing gates the MCP/skills surfaces in non-LOCKDOWN modes. Agent-05's flagged "other doors constructing ToolPermissionPolicy" concern is resolved for the recorder door (checked here) and remains open for chat/ACP doors (outside this scope).

## Unresolved concerns

- **Policy-mode semantics owner (agents/policy or core/types):** F-14-01/F-14-04 overlap agent-05's territory. Whether ASK's all-grants matrix is intended ("granted without a human gate" reads as deliberate) or a bug is a policy-engine question; the skills/MCP side merely reflects it. A joint fix should touch `core/types.py`, `usa.dispatch`, and `MCPServer._policy_ceiling` together.
- **Sandbox backend reality for the containment claims:** MCP adapter docstrings say Docker/WSL backends refuse duplex sessions, so today every MCP server child runs under `SubprocessSandbox` (PROCESS — same user, same kernel). I verified the refusal text but did not audit the sandbox module (agent-06's scope). If no deployment configures Docker for duplex sessions, the gVisor promise in docs/MCP_AND_PLUGINS.md is currently aspirational for MCP sessions — severity of F-14-05 (host memory) and of the env-secret path (F-14-07) partly depends on which backend ships.
- **`NativeAdapter` binding drift:** `NativeAdapter.register(contract, fn)` is keyed by name and `invoke` resolves the fn by the *registry's* contract; nothing binds the adapter-held contract to the registry row. A mismatch (two contracts, same name, different permissions) would execute under the registry's declaration. All current callers register both sides from the same object; the API permits divergence.
- **`local first-party` claim for native skills:** native.py:5-7 justifies in-process execution because callables are "first-party code registered in the repository, not downloaded". Nothing mechanically restricts `provider="native"` contracts to first-party registration — the check is procedural, not enforced. If a marketplace/entry-point path ever grows a native registration, the containment-for-latency trade-off silently applies to downloaded code.
- **Recursion depth in schema validation:** deeply nested (but JSON-legal) contracts/schemas recurse through `_schema_errors`/`schema_shape_errors`; a pathological registry row or manifest could raise `RecursionError` inside dispatch. Not traced to a concrete crash path; flagged for whoever owns validation.
- **Chat and ACP doors' `ToolPermissionPolicy` constructions** (agent-05's open item): I verified only the recorder door. `ChatService`'s tool catalogue and `cli/acp.py:190` were not traced here.
