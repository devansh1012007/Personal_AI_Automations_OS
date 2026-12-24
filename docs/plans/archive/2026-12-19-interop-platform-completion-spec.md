> **Status:** ARCHIVED 2026-12-21 — fully implemented and merged as PR #70 (merged 2026-12-21, merge commit 35783ab6; wave modules dispatch.py, rpc_host.py, specialist_package/installer/runtime, discovery/negotiation, typed multimodal adapter blocks; harness-conformance report CONFORMANT, routing corpus 50/50). Honestly still owed: the §10.5 vendor OpenCode credential smoke and any operator-gated live evidence; the §16 "no stale documentation anchors" item completes with the 2026-12-21 docs truth sweep. See docs/plans/2026-12-19-paa-master-completion-spec.md.
# Interoperability Platform Completion Specification

- **Status:** Executed 2026-12-18 → 2026-12-21 as the interop campaign; merged as PR #70 (merge commit 35783ab6, 2026-12-21; final head ec78ab40, CI green). §5–§10 are implemented with the named residual debt; the live vendor evidence items (§10.5/§16.7) remain operator-gated. Completion links live in the master spec §5.1–§5.7.
- **Prepared:** 2026-12-19.
- **Target branch:** feat/interop-manifest-dispatch-harness-conformance.
- **Current implementation PR:** #49 (merged 2026-12-19) — the platform completion built on it merged as **PR #70** (35783ab6, 2026-12-21).
- **Primary decisions:** ADR-0050 through ADR-0053, ADR-0055, ADR-0059, ADR-0060 and ADR-0062. The accepted ADRs outrank this execution spec if a conflict is found.
- **Purpose:** Give a coding agent and its subagents a bounded, testable plan for finishing the interop platform without weakening PAA's authority, audit, recovery, or evidence guarantees.

---

## 1. Executive summary

PR #49 is the first integration tranche, not the completed interop platform. It connects the deterministic subagent dispatcher to in-process Python agents, makes thread execution require verified harness bindings, and adds a version-pinned OpenCode ACP CLI entrypoint with explicit provider-environment forwarding.

The remaining work is not one large feature. It is six related but independently testable workstreams:

1. **Mandate-aware external subagent dispatch:** make the same deterministic dispatcher able to invoke supported ACP and command harnesses, while enforcing persisted delegated scope, resource budgets, evidence-tier caps and resume semantics.
2. **Complete pipeline RPC authority surface:** serve the missing call-agent, human-gate request and policy-check operations through the existing pipeline RPC host and a run-scoped capability token. A package must never mint or widen its own authority.
3. **Signed specialist implementation packages:** reuse the existing signed .paapkg and marketplace trust pipeline to install versioned specialist implementations, bind them to manifests and run a specialist evaluation gate. Do not create a second archive or signature system.
4. **Model-provider discovery and capability negotiation:** evolve the static provider table into a controlled discovery mechanism while preserving built-in providers, local-first policy and explicit credential release.
5. **Typed multimodal model requests:** introduce backwards-compatible typed content blocks and deterministic capability matching. Unsupported modalities must be refused, never silently discarded or converted into misleading text.
6. **Cross-harness conformance and live OpenCode ACP evidence:** add a reusable harness conformance corpus and complete a real credential-backed smoke for the new ACP entrypoint. Keep offline tests deterministic and make credential-backed checks separately gated.

The work must be sequenced. Persisted mandate scope and budget enforcement are the foundation for external dispatch, pipeline RPC and specialist packages. Provider capability negotiation is a separate dependency chain. Conformance is built incrementally and becomes the final acceptance gate.

## 2. Current state and what is already done

### 2.1 Shipped in PR #49

- ChiefOrchestrator internal delegation selects a manifest through SubagentRegistry and the deterministic dispatcher.
- Name-addressed internal targets are pinned to their exact registered manifest.
- Assignment and refusal are written to the ledger before child execution or refusal is returned.
- Manifest concurrency reservations and delegation graph edges are released in a finally path.
- Unmanifested custom Python agents receive a conservative no-write internal manifest unless an explicit reviewed internal manifest is supplied.
- Thread creation and execution require verified harness facts.
- A harness with a declared version range is probed in a disposable sandbox before a segment-start event is written.
- The paa acp opencode command resolves the OpenCode ACP process, checks its installed version against the verified binding and uses the existing ACP client.
- Provider credentials can be forwarded only by explicit --pass-env names from a fixed allowlist. Ambient environment inheritance is not allowed.
- Focused tests cover internal dispatch assignment/refusal, reservation release, harness version probes, OpenCode resolution and credential forwarding.

### 2.2 Existing platform assets to reuse

- Subagent declarations and selection: src/paa/agents/manifest.py and src/paa/agents/dispatch.py.
- Orchestrator delegation boundary: src/paa/agents/orchestrator.py.
- Thread and external harness boundary: src/paa/thread/harness.py, src/paa/thread/engine.py and the thread journal.
- ACP process mediation and framing: src/paa/acp/client.py, src/paa/acp/protocol.py, src/paa/acp/opencode.py and src/paa/cli/acp.py.
- Pipeline declaration, facade, journal, package and transport: src/paa/pipelines/base.py, builtin.py, journal.py, packages.py, rpc_host.py and conformance.py.
- Signed package infrastructure: src/paa/marketplace/package.py, signing.py and installer.py.
- Model abstractions and static provider registry: src/paa/models/base.py, registry.py and router.py.
- Ledger events, mandates, policy profiles, projections and replay: src/paa/core/types.py, src/paa/ledger/profiles.py, src/paa/ledger/replay.py and the existing mandate producer/consumer paths.

### 2.3 Known limitations that must remain visible

**Post-merge status (2026-12-21, PR #70):** the first eight items below (external dispatch through ChiefOrchestrator, the persisted delegated write-domain, budget enforcement authority, the end-to-end capability contract, call_agent/gate/policy.check on the wire, the specialist package loader, discovery + typed multimodal, and the cross-harness conformance corpus) are implemented and merged; each carries named residual debt — see the master spec §5.1–§5.7 completion links. The last item (live vendor evidence separation) remains operator-gated and unmet.

- ChiefOrchestrator currently dispatches internal Python implementations. External ACP and command harnesses are still launched through thread/ACP paths, not through the orchestrator's manifest dispatch route.
- The current orchestrator adapts write scope from the active PolicyProfile. This is a compatibility bridge, not a substitute for a first-class delegated write-domain set on the persisted mandate.
- DispatchMandate budget_remaining is not yet populated from an authoritative persisted mandate budget. Do not describe current dispatch as budget-enforced.
- The dispatcher does not yet have a complete end-to-end capability contract for every built-in and custom role. Required capabilities must become explicit and testable.
- Pipeline RPC has a host and protocol, but call_agent, gate and policy.check remain unserved/refused over the wire because their request shapes and authority binding are incomplete. The installed-package client is not yet universally connected to the complete host-minted capability facade.
- Signed .paapkg infrastructure already exists. A specialist implementation package loader and the matching manifest/evaluation binding do not yet exist as a complete flow.
- Provider discovery remains a statically declared table. Provider capability negotiation and typed multimodal content are not complete.
- The existing pipeline conformance checks validate pipeline journal semantics. They are not a cross-harness conformance suite.
- The OpenCode thread/harness path has previously completed a real task as recorded in the 2026-12-18 ambient-orchestrator run plan. That evidence does not prove the new paa acp opencode command has completed a live credential-backed ACP session. Keep those claims separate.

## 3. Non-negotiable system invariants

Every workstream must preserve these invariants. A local implementation that violates any of them is not complete even when its happy-path test passes.

### 3.1 Authority and policy

1. Model output, plan content, package metadata and remote harness output are untrusted proposals. Python code makes every authorization decision.
2. Effective authority is the intersection of the parent task's persisted mandate, parent manifest, child manifest, active policy profile, requested capability set, runtime adapter limits and the current user's explicitly granted permissions.
3. No child may receive a broader write domain, permission set, provider credential set, network allowance, data scope or budget than its parent.
4. Unknown, malformed, missing or unverifiable authority facts fail closed for external execution. Legacy in-process behavior may be retained only behind a named, tested compatibility rule.
5. A pipeline or specialist can request a human gate. It cannot approve, clear or fabricate the human decision.
6. A dispatch refusal is deterministic and journalled. The model is never asked to negotiate around it.

### 3.2 Ledger, recovery and idempotency

1. Ledger intent precedes any externally visible side effect.
2. Every invocation has a stable invocation ID, parent correlation ID, child task ID, manifest identity/version and an idempotency key.
3. Unknown outcome is not equivalent to failure and must not trigger automatic duplicate execution.
4. Replay of new event types is additive and deterministic. New subagent lifecycle events must not accidentally advance the main task phase.
5. Recovery resumes only according to the manifest's declared resume policy and the harness evidence available. If the outcome cannot be established, park or require an explicit decision rather than guessing.
6. Do not store secrets, full prompts, raw provider credential values or unbounded tool output in ledger payloads. Store digests, bounded previews, usage summaries and references.

### 3.3 External-harness honesty

Use ADR-0060's evidence tiers:

- **T1 observed:** PAA verifies the binding facts it can observe and records before/after worktree state. It knows bytes on disk, not every action the harness took.
- **T2 mediated:** permission requests and file reads are mediated through an ACP or record-proxy boundary and journalled. Unclear policy decisions are denials.
- **T3 contained:** the process runs within a PAA SandboxSession under the recorder.

A binding declares an evidence_tier_cap and known_bypass_paths. Runtime evidence can be lower than the declared cap, never higher. Native shell, network egress, package-manager operations or other unobserved paths must be disabled, mediated or explicitly reported as bypasses. A CLI is not T2 merely because PAA launched it.

### 3.4 Resource limits

- Start with ADR-0059's v1 concurrency rule: default concurrency 1; hard maximum 2. Do not increase it without measurement and an explicit decision.
- PAA enforces wall-clock deadlines, process lifecycle, concurrency and all budgets it can observe.
- Internal provider token/spend limits can be enforced by PAA when trustworthy usage is returned.
- For external CLI spend that PAA cannot observe, do not claim PAA-enforced spend caps. Require an operator-configured provider-side cap and record the enforcement authority as provider-side/externally enforced.
- A missing budget must not be silently interpreted as unlimited authority.

---

## 4. Target architecture

The target control path is:

1. A trusted stage or agent proposes a subtask with a typed intent, a bounded payload and required capabilities.
2. ChiefOrchestrator resolves the authoritative parent task projection, mandate and policy profile.
3. SubagentRegistry returns eligible manifest candidates. Registry metadata is data; it is not executable authority.
4. The dispatcher computes a deterministic decision using manifest identity/version, declared capabilities, parent mandate, policy, evidence tier, budget, concurrency and runtime availability.
5. The host reserves concurrency and writes an assignment event before starting the child.
6. An adapter invokes the implementation:
   - internal Python adapter for reviewed in-process agents;
   - ACP adapter for a supported mediated external harness;
   - command/thread adapter for a verified command binding with its declared evidence tier.
7. The host mediates filesystem, secrets, policy checks and output validation according to the adapter's actual capabilities.
8. The adapter returns a normalized result containing status, bounded output, usage, evidence references, worktree diff and whether the outcome is known.
9. The host validates the result, writes completion/failure/unknown-outcome evidence and releases reservations in all paths.
10. The parent pipeline receives only the validated result and cannot inherit the child's authority.

The dispatcher chooses a manifest. It does not itself become a second orchestrator, a model router or a process supervisor. Reuse the thread engine, ACP client, pipeline host, package installer and ledger instead of introducing parallel subsystems.

---

## 5. Workstream 1 — Mandate-aware external subagent dispatch

**Priority:** P0 security foundation, then P1 runtime integration.  
**Depends on:** mandate/effect model inspection and the dispatch contract.  
**Primary files:** agents/manifest.py, agents/dispatch.py, agents/orchestrator.py, core/types.py, ledger mandate producer/replay paths, thread/engine.py, thread/harness.py, acp/client.py.

### 5.1 First deliverable: authoritative delegated scope and budgets

Before adding external invocation, inspect the current Mandate model, the MANDATE_GRANTED event payload, mandate projection/replay, and every entrypoint that constructs AgentContext. Produce a field-by-field map; do not assume the mandate can be extended without affecting serialization and old events.

Add a versioned, backwards-compatible representation for delegated authority. At minimum it must express:

- delegated write domains, using the same domain vocabulary the workspace/coder/sandbox enforcement understands;
- allowed capability identifiers;
- maximum delegated children and recursion/depth constraints;
- child wall-clock budget;
- child token budget where measurable;
- spend budget plus an explicit enforcement authority: PAA, provider-side or unavailable;
- whether the child may spawn further children;
- resume policy and maximum retry behavior;
- expiry or validity scope if the parent mandate already carries such a concept.

The effective child authority is the intersection of all relevant parent and child constraints. A child manifest may narrow an authority but never broaden it. Resolve the write-scope shim currently derived from PolicyProfile only after persisted mandate scope is available and replay-tested.

Budget rules:

- Populate DispatchMandate from the authoritative projection/mandate, not from model-authored metadata.
- Make remaining budget accounting monotonic and idempotent. Two concurrent children must not each spend the same remaining budget.
- Reserve a bounded allowance before launch; reconcile actual usage at completion.
- If usage is unavailable from a harness, record it as unknown and enforce only the limits PAA can prove, especially wall clock and concurrency.
- Refuse when a required budget is absent or exceeded. Do not use budget_remaining=None as an implicit unlimited fallback for external dispatch.
- Keep existing event payloads readable. New fields must be additive or explicitly versioned, with fixtures proving old mandate events replay.

### 5.2 Make invocation adapter-neutral

Introduce a narrow host-owned invocation protocol. The exact name is for the implementer to choose, but it must separate dispatch policy from execution mechanics.

Required adapters:

- **InternalPythonAgentAdapter:** wraps today's reviewed Python AgentMessage.run invocation. No regression to existing built-in agents.
- **AcpSubagentAdapter:** starts a supported ACP process through AcpClient, negotiates the protocol version and capabilities, creates a session, streams updates, handles cancel and process teardown, and returns a normalized result.
- **CommandSubagentAdapter:** launches only a verified thread/harness binding through the existing sandbox/thread boundary. Do not accept a free-form shell command from a model or package.

The adapter receives a host-minted invocation context. It must not accept arbitrary caller-supplied correlation IDs, manifest IDs, authority claims or environment variables. The host owns sender identity, child ID, parent ID, mandate, policy, timeout and credential release.

### 5.3 Dispatcher selection and refusal contract

The deterministic candidate filter must check, in this order:

1. exact manifest identity if a name-addressed or explicitly pinned target was requested;
2. manifest schema and version compatibility;
3. required capability subset;
4. harness kind and verified runtime binding;
5. evidence tier cap and mediation mode required by the task;
6. parent mandate delegated capabilities and write domains;
7. active policy profile;
8. budget availability and enforcement authority;
9. manifest concurrency reservation;
10. installed implementation/package digest and trust state, when applicable.

A candidate failure must produce a stable refusal code and a bounded human-readable reason. Do not silently fall through to a lower-trust candidate when the caller explicitly pinned an identity or required a specific evidence tier. Any automatic candidate fallback must be an explicit deterministic policy and be recorded.

Manifest capability declarations must be meaningful. Add explicit required-capability mappings for every built-in role. Custom agents must declare capabilities when they are allowed to perform privileged work; an empty required-capability set must not accidentally bypass checks.

### 5.4 Lifecycle evidence and cleanup

Assignment/refusal events exist today. Extend the existing event vocabulary only where necessary for child-start, child-finished, child-failed and unknown-outcome states. First inspect the existing thread, ACP, pipeline and child-run event vocabulary; reuse it where it already provides sufficient evidence.

Every invocation record should bind:

- invocation ID and parent/child task identities;
- manifest ID, version and digest;
- adapter kind and verified binding version;
- granted capability set and delegated write-domain digest;
- evidence tier actually achieved and known bypass paths;
- budget reservation, budget authority and usage result;
- start/end timestamps, timeout/cancellation state and normalized exit state;
- digest/reference for result and worktree diff.

Reservation release must run on normal completion, refusal after reservation, timeout, cancellation, child crash and parent cancellation. A repeated event or retry must not double-release or double-charge.

### 5.5 Acceptance tests

- Internal Python dispatch behavior remains unchanged for existing supported flows.
- ACP and command manifests execute through the same host dispatcher.
- A missing/unverified/out-of-range binding is refused before a child process starts.
- Read-only parent mandate cannot dispatch a workspace writer even if the child manifest asks for it.
- Child delegated scope cannot exceed the parent's scope.
- Missing/exhausted step, time or observable token budgets refuse deterministically.
- External spend is labelled provider-side/unknown where PAA cannot observe it; no false PAA enforcement claim.
- Concurrency never exceeds 2 and reservations are released after every terminal path.
- Timeout and cancellation kill/reap the process and leave a coherent journal.
- Unknown external outcome is parked and is not automatically re-executed.
- The 50-task labelled routing corpus reaches the ADR-0059 threshold of 95% deterministic routing correctness before an expert capability is treated as trusted.

---

## 6. Workstream 2 — Complete pipeline RPC authority surface

**Priority:** P0 for package parity; P1 implementation.  
**Depends on:** a stable host-side dispatch API from Workstream 1.  
**Primary files:** pipelines/rpc_host.py, pipelines/base.py, pipelines/builtin.py, pipelines/packages.py, src/paa_pipeline/client.py and tests/pipelines/test_rpc_host.py.

### 6.1 Preserve the existing pipeline architecture

Follow ADR-0050 and ADR-0051: pipelines are out-of-process, the host owns the call journal and recovery, the facade is typed and capability-scoped, and packages do not receive ctx.emit or direct ledger access. Do not add an in-process package escape hatch or a second wire protocol. Extend the existing paa-pipeline/1 JSON-RPC framing and client.

### 6.2 Complete the missing methods

Implement the currently refused wire operations as closed, typed requests:

- **call_agent:** request a subagent invocation using Workstream 1. Accept a target manifest or approved agent identity, typed intent, bounded payload and an idempotency key. Do not accept a caller-provided sender, parent correlation ID, mandate, permission mode or write scope. The host supplies them.
- **gate:** request a human decision. A package may ask a question and provide bounded evidence/context. It cannot mark the gate approved, reject the gate, fabricate a human identity or clear the gate itself. The human decision continues through the existing operator-facing gate path.
- **policy.check:** ask the host policy engine whether a proposed operation is allowed. The host derives the policy context from the current run, manifest and mandate. The package cannot pass a more permissive profile or self-assert granted permissions.

Define request and result schemas in one shared contract module used by the host and SDK client. Strictly reject unknown fields, invalid enums, over-sized payloads and malformed identifiers.

### 6.3 Run-scoped capability token

Every installed package process must receive a host-minted opaque token scoped to:

- package identity, version and content digest;
- pipeline declaration digest;
- invocation/run ID and parent correlation ID;
- granted capability set and allowed effects;
- allowed subagent manifest identities/capabilities;
- expiry, revocation and request-rate limits.

The token is not a general credential and does not replace per-method policy checks. The host must verify it on every request. Store only a token identifier or digest in durable evidence, never the bearer secret. Tokens must not survive into unrelated runs, packages or users. A stale, revoked, copied-to-another-run or replayed token is refused.

Use the existing host-minted capability facade and package process boundary. Do not introduce a second authority representation that can disagree with compute_grants or the mandate. If the existing transport cannot safely carry the token, stop and document the required transport change before implementation.

### 6.4 Journal, replay and limits

- Every accepted RPC has a stable call ID and host-owned sequence.
- Mutating operations journal intent before execution and outcome after execution.
- A repeated call ID with a different request digest is a divergence and must halt/refuse.
- An unknown outcome must not be automatically reissued.
- Apply request size, output size, deadline, call-count, recursion and concurrency limits.
- Never put credentials or full prompt bodies in RPC journals. Persist hashes and bounded, redacted summaries.
- Existing pipelines that do not use the new methods continue to operate under the same protocol version. If a wire incompatibility is unavoidable, negotiate a new protocol version and keep the old one readable for its supported compatibility window.

### 6.5 Acceptance tests

- All methods work through the real JSON-RPC host/client path, not only direct Python calls.
- A package cannot spoof sender, parent, mandate, policy profile, human approver or child authority.
- Tokens are scoped to one package and one run; cross-run replay and revocation are refused.
- call_agent goes through the common dispatcher and cannot bypass manifest capability checks.
- gate requests can be created by a package but only the human/operator path can clear them.
- policy.check returns the same deterministic policy result as the host's native policy path.
- Divergent duplicate calls halt; idempotent duplicate calls do not double-execute.
- Cancellation, timeout, process death and host restart leave replayable call-journal state.
- Existing six pipeline conformance checks remain truthful, including n/a with a reason where a pipeline vocabulary cannot express a check.

---

## 7. Workstream 3 — Signed specialist implementation packages

**Priority:** P1 after Workstreams 1 and 2 have stable contracts.  
**Depends on:** signed package trust, manifest registry, host dispatch and specialist evaluation.  
**Primary files:** marketplace/package.py, marketplace/signing.py, marketplace/installer.py, pipelines/packages.py as a precedent, agents/manifest.py and the registry.

### 7.1 Reuse the existing package and signing system

The repository already has a content-addressed .paapkg format, signature verification, package registry and five-gate installation pattern. Extend that infrastructure. Do not create a new ZIP format, a new signing library, an alternate key store or an independent installer.

Ed25519 is the trusted production signing mechanism. The current HMAC fallback is explicitly not real signing and must never be accepted as proof of trusted publisher identity. If secure signing is unavailable, trusted specialist installation must fail closed.

### 7.2 Specialist package contract

Define a closed specialist package manifest with:

- package name, semantic version, package kind and content digest;
- publisher key identity and signature metadata;
- manifest schema version;
- implementation entrypoint and supported runtime/ABI range;
- SubagentManifest identity/version and declared capabilities;
- supported harness kind and mediation mode;
- evidence tier cap and known bypass paths;
- write scope, environment allowlist and required permissions;
- wall-clock/concurrency/token/spend limits and the authority that enforces each;
- input/output schema references;
- resume policy and idempotency semantics;
- evaluation corpus/version and minimum score;
- package dependency pins and compatibility range.

The package metadata is a request for authority, not the authority itself. Effective permissions are derived by the host and current mandate.

### 7.3 Installation flow

Use the existing installer gates and add specialist-specific gates without weakening any current gate:

1. Verify signature and trusted publisher key.
2. Verify content hash and package identity.
3. Validate closed manifest schema and every archive path; refuse traversal, symlinks or unexpected members according to existing package rules.
4. Check runtime/SDK/manifest compatibility and dependency pins.
5. Scan implementation and declared permissions using existing marketplace security gates.
6. Stage in isolation and run a bounded smoke test.
7. Run specialist interface and harness conformance.
8. Run the routing evaluation corpus. An unproven capability remains a claim and is not eligible for trusted routing. Apply ADR-0059's 95% threshold and the operator's Gate 2 decision.
9. Require the existing human review/approval boundary for new publisher trust or elevated capability.
10. Register atomically only after all required gates pass; persist package digest, manifest digest, signer identity and gate evidence.

Failed installation leaves no active registry row. Updating a package creates a new content-addressed version. Do not mutate the implementation behind a stable digest.

### 7.4 Runtime loading

The runtime resolves a specialist by exact package and manifest digest. It verifies the installed artifact is the artifact the registry approved, starts it only through the declared runtime adapter, and supplies only the Workstream 2 run-scoped facade. No package gets direct LedgerStore, policy-agent, filesystem or credential-broker access.

Revocation must make a package ineligible for new dispatches. Existing invocations follow a documented termination/park policy; revocation cannot silently rewrite their evidence.

### 7.5 Acceptance tests

- Valid trusted Ed25519 package installs and dispatches.
- Invalid signature, unknown signer, HMAC-only fallback, digest mismatch, traversal, unsupported ABI, untrusted dependency, over-broad permission and failed smoke all refuse.
- A manifest requesting more than the parent mandate receives no additional rights.
- Package code cannot write directly to the ledger or obtain arbitrary host credentials.
- Package update changes the digest and reruns every required gate.
- A failed install leaves no active registry entry or orphaned executable.
- A routing score below threshold cannot mark the capability trusted.
- Revoked packages cannot be newly dispatched.

---

## 8. Workstream 4 — Model-provider discovery and capability negotiation

**Priority:** P1.  
**Depends on:** a stable provider descriptor contract and existing local-first router policy.  
**Primary files:** models/base.py, models/registry.py, models/router.py, config/settings and provider tests.

### 8.1 Discovery design

Preserve the current static ProviderSpec table as the trusted built-in baseline. Add controlled discovery as an additive layer; do not replace the known provider table with arbitrary automatic imports.

Discovery requirements:

- discover provider metadata first;
- activate provider implementation code only from configured/approved packages;
- use an explicit enabled-provider allowlist and publisher/trust policy;
- keep local and hosted provider classification explicit;
- make discovery deterministic and cacheable;
- isolate a broken optional provider so it does not break core startup;
- provide a clear diagnostic when a provider is discovered but disabled, incompatible or unavailable.

Do not search the filesystem and import every Python module. Do not treat a package's own self-description as proof of its capabilities.

### 8.2 Provider descriptor

Define a typed, versioned provider descriptor with at least:

- provider ID, display name, implementation version and API/protocol version;
- model IDs and model-specific capability overrides;
- locality/privacy class and whether requests leave the machine;
- input modalities and output modalities;
- context-window and output-token limits;
- streaming, structured-output and tool/function-call support;
- usage-reporting fidelity and which usage dimensions are trustworthy;
- credential requirements expressed as secret names/scopes, never values;
- rate-limit, retry and timeout facts where known;
- pricing or spend metadata only when sourced and timestamped;
- verification state, source and last-verified time.

Capability facts need provenance: declared, statically verified, live-probed or assumed. A runtime must not advertise a stronger capability than it can prove.

### 8.3 Negotiation and routing

Before selecting a provider, derive required capabilities from the typed request, caller, mandate, privacy policy and budget. Filter candidates deterministically. Then apply local-first and explicit escalation policy.

- Refuse if no provider supports all required capabilities.
- Do not silently strip an image/audio/video/file block and send a text-only request.
- Fallback is permitted only to a provider that satisfies the same semantic requirements and policy constraints.
- Log provider/model identity, selected capability set, locality tier, usage summary and fallback reason without logging the secret or raw sensitive content.
- If usage is unavailable, mark it unknown and do not claim token/spend enforcement.
- Keep existing built-in providers and request shapes working through a documented compatibility adapter.

### 8.4 Credentials

Provider credentials are released through the existing credential/secret broker. Provider discovery must never read secret values. A provider gets only the explicit credential names required for that invocation and never the operator's ambient environment. Secrets do not enter prompts, ledger events, package metadata or debug output.

### 8.5 Acceptance tests

- Built-in provider names resolve identically to pre-change behavior.
- Disabled third-party provider metadata can be listed without importing or executing its code.
- Untrusted, incompatible or disabled providers cannot activate.
- A provider cannot claim unverified local privacy, usage or modality support.
- Local-first policy refuses unexpected hosted escalation.
- Capability mismatch refuses instead of dropping request content.
- Credential allowlists are enforced and no secret value appears in logs, ledgers, test artifacts or exception strings.
- Usage and spend are labelled according to actual provider reporting fidelity.

---

## 9. Workstream 5 — Typed multimodal request and response contract

**Priority:** P1 after provider descriptors are stable.  
**Depends on:** Workstream 4.  
**Primary files:** models/base.py, provider adapters, router, SDK types and model tests.

### 9.1 Typed content model

Introduce a versioned content-block union that can represent at least:

- text;
- image by an approved content reference or bounded encoded payload;
- audio input and audio output with declared task/format;
- video as a bounded sequence of timestamped frames or an approved video reference;
- file/document references with media type and provenance metadata.

Every non-text block must carry or resolve to explicit metadata: media type, size, digest, source/provenance, and access classification. Do not accept an arbitrary local filesystem path or arbitrary remote URL as a content reference.

Legacy string message content maps to a single text block without changing existing provider behavior. Serialization and replay fixtures must prove backwards compatibility.

### 9.2 Trust and safety

Multimodal input is untrusted data, not an instruction source. Preserve provenance when content enters a model prompt. Do not flatten hidden text, OCR output or audio transcription into trusted system/developer instructions. Apply the same injection boundaries as ordinary external data.

Bound the number of blocks, total bytes, image dimensions, audio duration, video frames and decoded media size before provider invocation. Reject malformed, unsupported or over-limit content before credential release or network I/O.

### 9.3 Provider adapter contract

Provider adapters must explicitly declare accepted input and output blocks. The shared layer performs capability validation and serialization. Provider-specific conversion is isolated inside adapters and covered by tests.

The response contract must represent text, structured data, tool calls and generated media without pretending a tool call is ordinary text. Usage and modality details are normalized when the provider reports them. Missing provider usage is an explicit unknown, not zero.

### 9.4 Acceptance tests

- Old text-only request fixtures serialize and behave unchanged.
- Every block type has strict schema validation, byte limits and provenance checks.
- A provider that does not support a block is refused before the HTTP request is sent.
- Fallback preserves all requested modalities or refuses.
- Malformed media references, path traversal, unbounded URLs and oversized payloads are refused.
- Tool calls and generated media round-trip as typed response blocks.
- Untrusted multimodal content cannot alter system policy or authority.
- No raw media or secret content is copied into the ledger; only approved references/digests and bounded summaries are stored.

---

## 10. Workstream 6 — Cross-harness conformance and live ACP evidence

**Priority:** P0 quality gate; build throughout the prior workstreams.  
**Depends on:** all adapter contracts; the deterministic offline harness can start immediately.

### 10.1 Keep two conformance suites distinct

The existing pipeline conformance suite covers pipeline call-journal semantics such as double-run equality, divergence halt, unknown-outcome behavior, cancellation, budget exhaustion and secret-free journals. Keep it.

Add a separate harness conformance suite for internal, ACP and command/thread adapters. Reuse common assertion helpers where useful, but do not rename existing pipeline checks or make a green pipeline suite imply a green harness suite.

### 10.2 Required harness test dimensions

For each supported adapter and binding, test:

- manifest schema, version pin and verified/assumed facts;
- binary discovery, version probe, handshake and capability negotiation;
- process spawn, bounded startup, session creation and prompt round trip;
- streamed output ordering and bounded buffering;
- file reads and writes against allowed/denied roots;
- policy refusal, permission escalation and human-gate behavior;
- environment allowlist and credential non-disclosure;
- native shell/network bypass declarations and evidence-tier cap;
- wall-clock timeout, cancellation, crash, process kill/reap and cleanup;
- duplicate dispatch, idempotency, unknown outcome and resume policy;
- concurrency cap and budget accounting;
- result schema, worktree diff, usage reporting and spend-authority honesty;
- ledger event order, hash-chain validity and replay after interruption.

Every check is pass, fail or not-applicable-with-a-specific-reason. Never turn missing evidence into a pass.

### 10.3 CI strategy

- Default CI uses deterministic local fake ACP/command agents and real local filesystem/sandbox/ledger behavior. No internet or real credentials are required.
- Run the common suite under all, dev and minimal install shapes.
- Keep version parsing, binding verification, permission boundaries, event ordering and cancellation in default CI.
- Vendor-installed integration checks can run in a dedicated non-default job when the exact CLI version is present.
- Credential-backed live checks run only in a protected self-hosted/manual workflow with explicit secret selection and no secret output. A skipped job is not a live integration pass.
- Publish a machine-readable conformance report artifact with adapter name, version, capability facts, evidence tier, check outcomes and failure reasons. Do not include tokens, prompts or sensitive media.

### 10.4 Routing evaluation

Use the ADR-0059 routing corpus: 50 labelled subtasks with deterministic expected capability/manifest constraints. Score routing correctness, refusal correctness and evidence-tier honesty. The trusted-expert threshold is 95% at the operator's Gate 2. The evaluator must distinguish a capability that is declared from one that is proven.

### 10.5 OpenCode ACP live smoke

The new paa acp opencode entrypoint needs its own live evidence. Use the pinned OpenCode binding version (currently 1.19.6 in the accepted campaign record) and an explicitly selected provider credential.

The live smoke must:

1. resolve the verified binary and pass the version preflight;
2. start the ACP process with only the required child environment;
3. negotiate the expected ACP protocol version and capabilities;
4. create a session and send a bounded, benign task;
5. verify streamed output framing and ordering;
6. exercise one denied operation or permission prompt and confirm policy behavior;
7. cancel a second bounded operation or force a controlled timeout and confirm process teardown;
8. verify no provider credential appears in stdout, stderr, event payloads, reports or workspace artifacts;
9. inspect the before/after worktree diff and confirm all changes are inside the declared workspace;
10. verify the ledger chain and segment evidence after completion.

Use a memory limit appropriate to the observed OpenCode runtime requirement; the 2026-12-18 thread run recorded that 512 MB was insufficient and 2048 MB allowed the real task to complete. Do not infer from the earlier thread success that ACP mediation is proven. Record the actual ACP evidence tier and all uncovered bypasses.

---

## 11. Implementation order and dependency gates

Do not ask subagents to implement all workstreams simultaneously. Their contracts overlap and careless parallelism would create incompatible authority models.

### Phase 0 — Repository and CI baseline

- Read AGENTS.md, TODO/VISION/NEW_PRODUCT_SPEC, the accepted ADRs listed above, the ambient-orchestrator execution plan, existing run records and the modules named in this spec.
- Map actual code paths for mandates, dispatch, pipeline RPC, package install, model routing, ACP and conformance. Produce a concise CODE_MAP.md or equivalent run artifact before editing.
- Confirm the current PR head and CI. The current failing checks were traced to stale documentation line anchors after orchestrator/replay insertions; the test suite itself reached 88.76% coverage against an 84% floor. The anchor corrections in this branch must be verified by a fresh run.
- Preserve the documentation-reference lock. Never weaken, skip or delete it to make CI green.

**Gate 0:** all existing all/dev/minimal checks pass on the intended base/head; generated status is accurate.

### Phase 1 — Mandate and dispatcher contract

- Implement persisted delegated domains and budget derivation.
- Add migrations/event-schema compatibility only where required by the actual mandate representation.
- Add host-owned adapter-neutral invocation context/result types.
- Make all internal role capability requirements explicit.
- Keep external execution disabled until these checks pass.

**Gate 1:** all mandate intersection, budget, replay, refusal and concurrency tests pass.

### Phase 2 — External dispatch adapters

- Add ACP and verified command/thread adapters.
- Connect manifest selection to actual invocation.
- Add T1/T2/T3 evidence-tier computation and bypass reporting.
- Add cancellation, timeout, unknown-outcome and resume behavior.
- Run the routing corpus in offline deterministic mode.

**Gate 2:** no external adapter can execute without verified binding and a valid mandate; routing corpus meets the 95% threshold before capabilities are trusted.

### Phase 3 — Pipeline RPC facade

- Freeze request/response schemas with the dispatch API.
- Add call_agent, gate and policy.check.
- Add run-scoped capability tokens and enforcement in the existing RPC host/client.
- Add replay, duplication, revocation and process-death tests.

**Gate 3:** installed pipeline packages can use the complete intended facade without acquiring authority beyond the host grants.

### Phase 4 — Specialist package installation

- Extend existing .paapkg metadata and installer gates for specialist implementations.
- Tie package digest to SubagentManifest and runtime ABI.
- Add sandbox smoke, manifest capability checks and the routing evaluation gate.
- Implement revocation and atomic activation.

**Gate 4:** only trusted, compatible, evaluated specialists become dispatchable.

### Phase 5 — Provider discovery and typed multimodal

- Freeze ProviderDescriptor and discovery trust model.
- Add discovery as an additive layer over built-in ProviderSpec rows.
- Add deterministic capability negotiation.
- Add typed content blocks with a legacy text adapter.
- Implement modality-aware provider adapters and usage honesty.

**Gate 5:** built-in text paths are regression-free; unsupported modality/provider combinations fail before network access.

### Phase 6 — Conformance, live evidence and release review

- Complete the cross-harness suite and reports.
- Run default offline CI under all/dev/minimal.
- Run installed-CLI version tests where available.
- Run the protected live OpenCode ACP smoke with explicit credentials.
- Run the routing corpus and record Gate 2 result.
- Refresh documentation, ADR status, TODO/VISION and generated status.
- Perform two independent fresh-context PR reviews and resolve every blocker.

**Gate 6:** all required checks pass on final PR head; live evidence is accurately recorded; no unsupported guarantee remains in docs or CLI output.

---

## 12. Subagent operating model for the coding agent

The coordinator must own architecture, integration and final acceptance. Subagents may research or implement bounded units; they do not make cross-workstream authority decisions.

### 12.1 Mandatory discovery pass

Before code changes:

1. Read the complete relevant files, not search snippets alone.
2. Trace each entrypoint to its implementation and tests.
3. Identify schemas, migrations, events, replay behavior, import cycles, CLI entrypoints and install extras.
4. Map all callers and consumers of any public type being changed.
5. Record current behavior and exact test commands.
6. Produce an impact map listing affected files, invariants, dependencies and likely regressions.
7. Stop and report if the current implementation contradicts this spec or an accepted ADR; do not silently invent a third design.

### 12.2 Suggested subagent allocation

After Phase 1 contracts are approved, use non-overlapping ownership:

- **Agent A — mandate and budget model:** mandate payload/types, projection/replay, budget accounting and tests.
- **Agent B — external dispatch adapters:** ACP/command adapters, invocation lifecycle and thread bridge. Consumes Agent A's frozen contract; does not edit mandate schemas.
- **Agent C — pipeline RPC:** host/client request schemas, token verification and tests. Consumes the frozen dispatch and authority contract.
- **Agent D — specialist packaging:** .paapkg kind, installer gates and package registry. Must reuse existing signing and marketplace primitives.
- **Agent E — provider discovery:** descriptors, metadata discovery, activation policy and registry tests.
- **Agent F — multimodal:** typed message blocks and adapter negotiation. Starts after Agent E's descriptor contract is frozen.
- **Agent G — conformance:** offline harness matrix, reports, routing corpus and optional vendor smoke workflow. May research and build test scaffolding early, but final expected behavior comes from the frozen adapter contract.

Only one writer agent owns a given source file in a phase. Other agents review or research it read-only. When a shared type changes, the coordinator announces the new contract and rebases downstream work.

### 12.3 Review discipline

After every atomic phase:

1. Run focused tests for changed behavior.
2. Run the relevant all/dev/minimal type/lint/test subset.
3. Ask one reviewer to inspect the diff for correctness, invariants and missing edge cases.
4. Ask a second reviewer with fresh context to inspect the same diff independently, not from the first review's summary.
5. Address all blocking and high-severity findings before moving to the next phase.
6. Update the code map, TODO and execution record with what changed, what remains and the exact verification result.

Before any destructive schema/data/package operation, ask the operator. Never delete existing compatibility paths, tests, documentation locks or migrations merely to simplify the implementation.

### 12.4 Branch and PR discipline

- Work on feature branches and open PRs. Do not push directly to main.
- Keep commits atomic and messages specific.
- Separate security-model changes from provider/model changes where practical so each can be reviewed in isolation.
- Do not mark a PR ready while mandatory checks are pending or failing.
- Do not report a skipped credentialed check as passing.
- Do not claim a harness is controlled, contained or mediated above its evidence tier.

---

## 13. Test and quality requirements

Every phase must include tests at the correct layer:

- pure unit tests for deterministic selection, capability negotiation, typed payload validation and budget calculations;
- adapter contract tests for ACP/command/process behavior;
- integration tests through the real orchestrator, RPC transport, marketplace installer and provider registry;
- replay tests proving old and new ledger histories remain readable;
- adversarial tests for authority escalation, environment leakage, path traversal, token replay, malformed payloads and untrusted package metadata;
- cancellation/crash tests proving cleanup and unknown-outcome semantics;
- end-to-end tests proving that the event sequence, process behavior and resulting files agree.

Required quality gates on the final PR head:

- ruff check on all supported install shapes;
- mypy on all supported install shapes;
- pytest all/dev/minimal gates;
- coverage remains at or above 84%;
- generated status --check;
- dependency audit;
- package build/twine;
- trusted-bundle verification;
- container image separation;
- docs reference lock;
- harness conformance offline suite.

The CI result is evaluated on the final PR head SHA, not an earlier successful commit. A later push invalidates earlier green results until the latest SHA has completed all required checks.

---

## 14. Required documentation and operator evidence

For every shipped workstream:

- update the relevant module docs and CLI help;
- add/update ADRs only when a new architectural decision is genuinely needed;
- maintain docs/plans and TODO/VISION status without rewriting historical decisions;
- update generated status using the repository's status script;
- document capability provenance and evidence tier;
- state whether spend, mediation and containment are PAA-enforced, provider-enforced, assumed or unavailable;
- record exact tested CLI/provider versions and the test environment for live evidence;
- include a conformance report and known-bypass list;
- state what is not implemented.

Do not turn this spec into a claim that every item is complete. Mark a workstream complete only when its acceptance tests and gate have passed.

---

## 15. Explicit non-goals

This specification does not authorize:

- multi-user tenancy or changing the single-user ambient model;
- enabling external outbound sends or automatic approval of drafts;
- allowing model output to grant capabilities or approve gates;
- direct package access to the ledger, filesystem, credential broker or policy internals;
- claiming native external shell/network actions are mediated when they are not;
- replacing existing pipeline RPC, marketplace, signing or model architecture with parallel implementations;
- weakening sandbox limits, docs locks, type checks, coverage or CI to obtain a green badge;
- claiming dynamic discovery is safe merely because a Python entrypoint can be imported.

---

## 16. Definition of done

The interop platform is complete only when all of the following are true on the final PR head:

1. The same deterministic, mandate-aware dispatcher can select and invoke supported internal, ACP and command specialists.
2. Effective child authority is an enforced intersection of parent mandate, manifest, policy, harness capability and budget.
3. Pipeline packages receive a complete, run-scoped and revocable capability facade for agent dispatch, human-gate requests and policy checks.
4. Specialist implementations install only through the existing signed package trust chain and become routable only after the required conformance/evaluation gate.
5. Provider discovery is controlled, local-first and provenance-aware; capability negotiation is deterministic.
6. Text and multimodal requests use a typed, backwards-compatible contract and unsupported media is refused rather than lost.
7. Offline harness conformance is green across all/dev/minimal; live OpenCode ACP evidence exists and names exact versions, limits, evidence tier and bypasses.
8. All ledger/replay, cancellation, crash, security, budget and secret-isolation tests pass.
9. All required CI checks pass on the latest commit; no stale documentation anchors remain.
10. Documentation, reports and CLI claims match what the runtime can prove.

Anything short of these conditions is a partial milestone and must be labelled as such.
