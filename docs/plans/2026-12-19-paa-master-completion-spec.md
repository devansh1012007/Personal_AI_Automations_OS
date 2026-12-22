# PAA Master Completion Specification

- **Status:** Consolidated backlog and implementation contract. This document does not authorize work that the existing roadmap gates reserve for an operator or pilot.
- **Prepared:** 2026-12-19.
- **Repository:** devansh1012007/Personal_AI_Automations_OS.
- **Target branch:** feat/interop-manifest-dispatch-harness-conformance.
- **Current integration PR:** #49 (merged 2026-12-19); this plan's §5 workstreams were executed by the interop campaign and **merged as PR #70** (merge commit 35783ab6, 2026-12-21; final head ec78ab40, all 10 CI checks green; completion links on §5.1–§5.7).
- **Baseline references:** main at 836051bee5b0ebd0f20978c17d10828d5aa603b6; PR #49 head before this document at 22f56469ce205ce1b8c39082c2df528227153126.
- **Detailed sub-spec:** [Interop Platform Completion Specification](archive/2026-12-19-interop-platform-completion-spec.md).
- **Primary sources reconciled:** docs/VISION.md, docs/ROADMAP.md, docs/agent-ops/BOARD.md, docs/Audit/VISION_GAP_REGISTER.md, docs/plans/2026-12-15-paa-next-phases.md, docs/plans/archive/2026-12-18-ambient-orchestrator.md (archived 2026-12-21), PRs #49–#51, and the implementation evidence recorded in the board.
- **Purpose:** Identify the remaining work across PAA, distinguish code gaps from evidence gaps and gated product work, and provide one ordered plan with testable exit criteria.

---

## 1. Executive summary

PAA has a substantial runtime foundation. The ledger, replay, policy and mandate core, sandbox backends, coder tools, rollback/effect registry, pipelines, signed packages, MCP/ACP surfaces, ambient intake, evaluation harness, evidence bundles, verification workflow, credential broker v0, and deterministic subagent dispatcher have all received meaningful implementation and test coverage.

That does **not** mean the product is complete. The remaining work clusters into six categories:

1. **Prove the core product claim on real work.** The repository has a successful real OpenCode thread session and live model probes. It still needs the full product-level coding run with an authoritative mandate, real project mutation, rollback demonstration, attested bundle, clean-machine verification, and an independent reviewer.
2. **Finish authority-safe interoperability.** PR #49's detailed sub-spec covers delegated mandate scope and budgets, external subagent adapters, the missing pipeline RPC operations, signed specialist packages, provider discovery, typed multimodal content, and cross-harness conformance.
3. **Make recovery and operational lifecycle claims complete.** Undo and containment work has landed, but portable backup/restore, import, retention/compaction, long-running recovery/soak evidence, and several lifecycle proofs remain.
4. **Close integration seams selectively.** Zed-driven ACP compatibility, out-of-process hooks, remote MCP transport, broker-backed skill credentials, and measured support for more harness ecosystems remain unproven or incomplete.
5. **Validate demand before expanding the product.** The two-team pilot, attention/review metrics, willingness-to-pay test, and kill/continue decision have not been completed.
6. **Keep conditional platform work conditional.** Multi-user tenancy, team identity, hosted control plane, outbound actions, and broader collaboration features must wait for their documented gates.

The goal is not to make every idea in the repository real. The goal is to close the commitments that establish PAA's authority-and-evidence value, gather real-world evidence, and deliberately defer the rest.

## 2. How to interpret status

Use these labels throughout the plan:

- **Implemented:** code exists and has focused tests or CI evidence.
- **Partially implemented:** a meaningful implementation exists, but a contract, security boundary, integration, or acceptance criterion remains incomplete.
- **Evidence pending:** implementation exists, but the required real-world, adversarial, live-service, or independent verification has not been performed.
- **Not implemented:** the repository describes the capability, but no complete implementation was found in the reconciled sources.
- **Operator-gated:** requires an operator decision, credential, machine, approval, or target selection. Do not silently replace the operator's decision with an agent assumption.
- **Conditional / parked:** only starts after a product or technical gate passes.
- **In-flight elsewhere:** another open PR already owns the implementation. Do not duplicate it; review, merge, or reconcile it first.

A task is not complete because a README says it exists, a type is defined, or a unit test passes. Completion requires the relevant contract, fail-closed behavior, tests, and the stated runtime evidence.

## 3. Already delivered: do not rebuild

The following items are treated as delivered based on the current coordination board and implementation records. The next implementation wave should verify any dependency it touches, but must not restart these projects without new contradictory evidence.

| Area | Delivered scope | Remaining qualification |
|---|---|---|
| Ledger and event spine | Append-only hash-chained ledger, replay, task projections, recovery machinery, mandates, event types | Operational recovery under long-running/concurrent failure still needs stronger end-to-end evidence; portability and retention are separate gaps. |
| Coder tool loop | Permissioned file, shell, and Git tools; tool-call journaling; crash-aware loop | Full product-level real coding run and independent evidence review are still required. |
| Effects and rollback | Effect registry, file-tool effect producers, file deletion compensation, shell workspace-drift classification, rollback CLI, dry-run and explicit execution | External effects remain irreversible/report-only by design. One operator-run demo/acceptance artifact remains part of the real proof. |
| Containment | Protected-path enforcement and adversarial tests; unattended advisory-containment refusal; isolation labels; cross-process recursion guard; tool-call quotas; API bearer auth | Maintain honest tier declarations and re-test any new adapter. |
| Pipeline platform | Host/facade, call journal/replay, registry, slots, overlays, conformance v0, pipeline fork/diff and explicit pipeline selection, ACP client adapter, TypeScript client SDK | The separate interop spec covers missing RPC operations and specialist-package runtime integration. |
| Evidence runtime | Observe/record, attested bundles, offline verify, report schema, independent review stage, fail-closed trusted CI verification and expected-head binding | Real product-level attested coding run and pilot usage remain open. |
| Ambient layer | Trigger and eligibility events, injection guard, scheduler/digest/notification policy, Telegram adapter configured off | Single-user and configured-off boundaries remain; outbound side effects are separately gated. |
| Harnesses | Verified or honestly assumed bindings for Claude Code, Codex, OpenCode and Droid; evidence-tier and bypass declarations | Each provider/harness still needs its own conformance and live evidence. An adapter row is not evidence of full mediation. |
| Marketplace/package infrastructure | Signed package infrastructure, pipeline package installation, package trust gates, marketplace publishing foundation | Skills marketplace provider/provenance adapter merged in PR #51 on 2026-12-19. |
| Credential broker v0 | File-backed broker, scoped release design, connector manifests that declare broker requirements | Consumers such as ClawHub skills must be wired to broker-mediated secret release; never expose credential values to prompts or the ledger. |
| Runtime honesty | Usage surfacing where providers report it, cost ceiling, tool-call limit grant path, unattended refusal on the relevant doors, JSONL ledger export, ledger-stall watchdog | Provider-reported usage is not universal spend observability. Ledger import/restore and long-term retention are separate work. |
| Audit remediation | All 673 recorded audit findings have terminal dispositions; boundary MEDIUM target reached zero; remaining LOWs were dispositioned | Do not reopen the old finding count as an undifferentiated backlog. Reopen a finding only with current reproducible evidence. |

### 3.1 Open changes already owned by other PRs

- **PR #51 — Marketplace Skill Adapter:** owns the marketplace skill provider and provenance-restamp implementation. Merged 2026-12-19 10:10Z.
- **PR #50 — Unified Skill Adapter and ambient live-test report:** contains 67/67 live checks and records remaining integration gaps. It is an evidence/report PR, not the implementation of all those gaps. Merged 2026-12-19 09:03Z.
- **PR #49 — Interop integration tranche:** adds internal manifest dispatch, verified harness gating, and the OpenCode ACP entrypoint. Its remaining implementation scope was detailed in the linked interop sub-spec. Merged 2026-12-19 05:01Z.

**Merged-state note (2026-12-21):** all three PRs are merged (times above from the 2026-12-21 audit mirror, docs/agent-ops/20261221-completion/audit-mirror.md:17-19), so the branch-reconciliation rule that was here no longer applies. The interop platform completion built on #49's tranche was executed as the interop campaign and merged as **PR #70** (merge commit 35783ab6, 2026-12-21); its residual debt is the 20261221-completion run's C-list C1–C7 (docs/agent-ops/20261221-completion/00-mission.md:34-40), and the operator-gated items are §11's rows. Keep this section as history.

## 4. P0 — Complete the real product proof

**Priority:** P0. This is the first product-level exit gate.  
**Purpose:** Establish that PAA can perform and prove a real coding task, not merely that its components can be tested independently.

### 4.1 Run one real attested coding task

Use the adopted G1 runbook and the already verified model/harness path. Choose one real repository and a bounded task with a deterministic test oracle.

The run must exercise:

1. Request intake with an explicit requester and basis.
2. Persisted mandate and policy digest.
3. Repository identity and starting Git head.
4. A supported real harness and real model/provider.
5. The coder's actual file, shell, and Git tool path through the relevant permission and sandbox boundaries.
6. Tool-call, approval, command, and mutation evidence in the ledger.
7. A real test/validation run.
8. A recorded mutation/commit or a truthful failure outcome.
9. Rollback of reversible workspace effects, with irreversible effects clearly listed.
10. Attested bundle creation and offline verification.
11. Verification from a clean machine/container with no PAA database, settings, model, or network dependency.
12. A reviewer who did not run the task independently answering the five questions in the existing reviewer sheet.

The existing OpenCode thread smoke is evidence that a harness session can run. The free-model battery is evidence that provider rows can respond. Neither, alone or together, substitutes for this complete product-level task.

### 4.2 Required evidence package

Store a dated evidence pack under docs/operations/<date>-g1-evidence/ containing:

- exact repository identity, initial head, final head, and task request;
- mandate and policy digest;
- model/provider and harness version;
- ledger export and chain verification;
- bundle and verification output;
- command and test results;
- rollback plan and rollback result;
- observed evidence tier and all known bypass paths;
- cost/usage data where returned by the provider, with unknown values labelled unknown;
- failure and recovery notes;
- independent reviewer answers and elapsed review time.

Do not include secrets, raw credentials, or private model prompts that are outside the evidence contract.

### 4.3 Remaining operator-gated acceptance

- Run the live-server pass against a real Docker service environment and commit its report.
- Complete the reviewer sheet with a person who did not execute the task.
- Confirm the proposed ADR-0058 defaults or record explicit alternatives.
- Confirm the exact target repository, task, and harness for this run.
- Complete the Droid authenticated continuation only when the operator supplies and authorizes the relevant credential. The existing T1 Droid adapter is not proof of authenticated ACP support.

**Exit:** a real task reaches a truthful terminal state, its evidence bundle verifies on a clean machine, rollback is demonstrated for the reversible effects, and an independent reviewer can answer all five questions from the evidence.

## 5. P1 — Complete authority-safe interoperability

**Priority:** P1.  
**Detailed implementation contract:** [Interop Platform Completion Specification](archive/2026-12-19-interop-platform-completion-spec.md).

The interop sub-spec is normative for implementation details. This master plan tracks the six workstreams and the dependencies that must be satisfied.

### 5.1 Persisted mandate scope and delegated budgets

**Status:** partially implemented. The current internal dispatcher uses a compatibility bridge from the active policy profile; it does not yet have a complete persisted delegated-write-domain and budget contract.

**Completion (PR #70, merged 35783ab6 2026-12-21):** implemented — ledger delegated-authority scope fields f2524f57; mandate-derived dispatch authority with budget reservation and the intersected envelope 054a1a3c; review closes 64495495/6be14a6d. Residual: the routing-corpus pin coupling only (the corpus's expected values are pinned to dispatcher behavior; CI moves them with the code — PR_BODY.md:129-133).

Deliver:

- versioned delegated write domains and allowed capability IDs on the persisted mandate;
- authoritative mandate projection/replay support and old-event compatibility;
- parent/child authority intersection, where a child can only narrow scope;
- maximum depth, child count, recursion, and child-spawn authority;
- wall-clock, token, and spend budgets with explicit enforcement authority;
- atomic reservation and monotonic reconciliation so concurrent children cannot double-spend;
- deterministic refusal when required authority or budget data is absent;
- tests for policy changes, replay, expiry if applicable, and concurrent child reservations.

**Exit:** dispatch authority and remaining budgets come from the persisted mandate, replay identically, and cannot be widened by a manifest, model, package, or child.

### 5.2 External subagent invocation

**Status:** internal Python dispatch exists; external CLI/ACP subagent execution is not yet integrated end to end through ChiefOrchestrator.

**Completion (PR #70):** implemented — external invocation adapters (ACP + verified command binding) 4c5b62b0; orchestrator adapter registry + external child lifecycle journal 62fdf5a1; exactly one terminal row per invocation, tier honesty. Residual debt (gates — the 20261221-completion run's C-list, Waves 2–3; docs/agent-ops/20261221-completion/00-mission.md:34-40): T3-contained command evidence (T1 only) and the ACP transcript digest beyond the bounded preview → C5; streamed-usage reconciliation for external children → C4.

Deliver adapter-neutral invocation through the existing runtime:

- internal Python adapter preserving current behavior;
- ACP adapter using the existing ACP client and its permission mediation;
- command/thread adapter using verified harness bindings and declared evidence-tier caps;
- stable invocation IDs, idempotency keys, parent/child correlation and manifest/version provenance;
- bounded output, usage and evidence normalization;
- unknown-outcome handling and resume rules;
- reservation and process cleanup on all exits.

A harness binding is not automatically T2/T3. Actual observability and containment determine the evidence tier.

**Exit:** one eligible external specialist is dispatched from ChiefOrchestrator with mandate-constrained capabilities, evidence-tier honesty, cancellation, and replay-safe lifecycle behavior.

### 5.3 Complete the pipeline RPC authority surface

**Status:** host and protocol exist; the full installed-package capability facade remains incomplete.

**Completion (PR #70):** implemented — TokenLedger run-scoped token authority a3626cb1; call_agent/gate/policy.check served on the real paa-pipeline/1 wire 73c0036a (NOTE: the audit's cited Wave-3 SHA ef3e4d1c does not exist in repo history — 73c0036a is the in-repo anchor). Residual debt (gates — the 20261221-completion run's C-list, Wave 2): operator gate-row emission for human-gate requests → C2; bearer delivery channel + cross-restart idempotency dedup + bearer-indexed token verify → C3.

Implement the missing operations:

- call_agent;
- gate request / human approval request;
- policy.check.

Requirements:

- host-minted, run-scoped, bounded capability tokens;
- packages cannot mint tokens or widen grants;
- host-side request validation and policy decisions;
- durable journal-before-effect ordering;
- idempotent call IDs, bounded output, deadlines, quotas and replay semantics;
- human gates are requests, not approvals; only an authorized human decision can clear them;
- negative tests for expired, wrong-run, over-scoped, replayed, or malformed tokens.

**Exit:** an installed package can use the supported RPC contract only through host-issued authority, and the host can replay the call journal without re-executing external effects.

### 5.4 Signed specialist implementation packages

**Status:** signed package infrastructure exists; specialist implementation loading and dispatch binding remain incomplete.

**Completion (PR #70):** implemented with one structural gap — frozen specialist package contract 5debe3ab; specialist runtime (exact-digest resolve, artifact verify, declared-adapter start, additive revoke) 41f58ff9; package kind 18c03f1d + installer flow 2058008d; installer↔runtime join with narrowed grants and revocation 8cefbbda. Gap: the installer is NOT wired into Runtime.build — the orchestrator's fail-closed package_trust_boundary seam has no production install registry behind it (the campaign's final-review finding, recorded in the PR body and the 2026-12-21 audit) → gate C1 (20261221-completion Wave 2). Crash-window reconciliation deferred as v1 → C6.

Reuse the existing .paapkg, signature, installer and marketplace trust pipeline. Do not create a second archive, manifest, or signature ecosystem.

Deliver:

- package-to-manifest identity and version binding;
- trusted signing and revocation behavior;
- isolated package inspection and installation;
- specialist interface and capability declaration validation;
- conformance and evaluation gate before registry activation;
- safe upgrade, rollback and uninstall semantics;
- no package code execution during untrusted inspection.

**Exit:** a signed specialist package passes trust, schema, capability, conformance and evaluation gates before it can be selected for dispatch.

### 5.5 Controlled provider discovery and capability negotiation

**Status:** static provider registry exists; dynamic discovery/negotiation is not complete.

**Completion (PR #70):** implemented — frozen ProviderDescriptor contract 0664698f; controlled discovery over the static table 241d6c59; config knobs default-off f5c06397; negotiation (RequirementSet/negotiate, bounded refusals, usage-fidelity labels) 59186669; negotiation gate wired before the escalation policy order 4ac713e7. Residual: none named (usage honesty lives in the descriptor/negotiation contracts). (The audit's cited Wave-5 SHA 12088ee9 is actually a storage-test allowlist commit; the discovery anchors are those above.)

Deliver controlled discovery without converting provider discovery into authority:

- versioned provider descriptors with provenance and verified capability facts;
- typed support for models, tools, streaming, structured output and modalities;
- deterministic negotiation against task requirements, policy, locality, trust and budget;
- local-first routing where configured;
- credential broker integration and explicit release policies;
- health and availability checks that never silently downgrade security or data handling;
- operator-visible routing evidence and deterministic unavailable-provider refusal.

**Exit:** provider selection is reproducible from declared requirements and verified metadata, with no hidden fallback that changes the task's privacy or authority.

### 5.6 Typed multimodal model requests

**Status:** text-oriented request/response abstraction exists; a complete typed multimodal contract is not implemented.

**Completion (PR #70):** implemented — frozen typed content-block contract 6b72c049; Message.blocks request side c87cc9af; §9.3 adapter seam with MODALITY_UNSUPPORTED refusal before credentials 29b7883b; typed response tails + all five adapters wired with ACCEPTS/PRODUCES declarations e9e195eb; review fixes a773de7f. Residual debt (gates): adapters declare honest text-only v1 (growth = extend the pin test); validate_blocks_for_adapter exported but reachable only from tests → C7 (disposition: deferred, gated on a real multimodal use case — the mission's C7 row and the run's D-004 decision); legacy complete() int shape reads missing usage as zero → C4 overlap (PR_BODY.md:125-128).

Deliver backwards-compatible content blocks for text and supported media types, with:

- stable type and schema versions;
- explicit modality metadata, content references and size limits;
- provider capability negotiation;
- provenance and untrusted-input marking for every block;
- deterministic refusal for unsupported media, malformed content or exceeded limits;
- response normalization that preserves typed output and provider provenance;
- redaction and no accidental expansion of untrusted media into trusted instructions.

Do not silently drop images/audio/video or stringify them as if the model processed them.

**Exit:** text-only providers remain compatible, multimodal-capable providers pass typed contract tests, and unsupported modalities fail clearly.

### 5.7 Cross-harness conformance and OpenCode ACP proof

**Status:** pipeline conformance v0 exists; a reusable conformance suite across all supported external harnesses is incomplete. The new OpenCode ACP entrypoint lacks its own live credential-backed ACP proof.

**Completion (PR #70):** implemented offline — cross-provider §9-seam conformance suite + 50-task routing eval 50/50 + live stub-agent ACP smoke 20fa8484; ADR-0059 routing corpus 50/50 CI-enforced 8ecc01b4; §10.3 machine-readable conformance report (2 adapters × 12 tasks, CONFORMANT) e7194f7a. Owed, operator-gated (§11 rows; PR_BODY.md:108-116): the credential-backed vendor OpenCode 1.19.6 §10.5 smoke and §16.7 live evidence — a skipped credentialed check is not a live pass; plus the Droid authenticated continuation (§4.3). Do not record these as done until the operator supplies credentials.

Deliver:

- a shared corpus for initialization, streaming, cancellation, process exit, timeout, permission asks, filesystem access, environment allowlists, evidence tiers, version drift and crash/unknown outcomes;
- deterministic offline adapters for CI;
- explicit per-harness capability and bypass matrix;
- version-pinned real integration runs behind an opt-in secret gate;
- separate evidence for the OpenCode thread path and the OpenCode ACP command;
- no automatic promotion of a binding to a stronger evidence tier after a successful smoke.

**Exit:** every supported harness has a recorded conformance report, offline tests are deterministic, and the new OpenCode ACP command has an independently identifiable live session result.

## 6. P1 — Remaining lifecycle, recovery, portability and operations

**Priority:** P1/P2 depending on data-loss risk.  
**Rule:** implement only after a read-only investigation maps the current code and existing test coverage. Older audit findings are leads, not automatically current defects.

### 6.1 Portable backup, export/import and disaster recovery

**Status:** JSONL ledger export exists; a complete local data portability and recovery story was not found.

Specify and implement:

- consistent export of ledger events, content-addressed blobs, signing/verification material metadata, and required indexes or rebuild instructions;
- import into an empty PAA installation with schema validation and integrity verification;
- restore verification for ledger chain, blob references, repository/workspace provenance and signing-key availability;
- backup while writes are active, with a documented snapshot boundary;
- interrupted export/import recovery and idempotent re-run;
- version compatibility and explicit refusal for unsupported migrations;
- clear distinction between user data, derived state, caches and secrets;
- restore drill on a clean machine with no access to the source installation.

Secrets must not be bundled as ordinary backup payloads. A backup containing data but no way to verify or restore it does not satisfy this item.

**Exit:** an operator can export, move, restore and verify a PAA data set on a clean installation, and a failed import can be safely retried.

### 6.2 Retention and compaction lifecycle

**Status:** no complete end-to-end retention/compaction lifecycle was identified in the reconciled sources.

Define retention separately for:

- append-only ledger events;
- cold-lake content blobs and references;
- vector and graph indexes;
- queues and expired leases;
- WAL and database maintenance;
- thread/workspace artifacts;
- TUI and local run state;
- evidence bundles and CI artifacts.

Requirements:

- the ledger remains the source of truth and is not silently pruned;
- any archive/compaction preserves verifiable history and causal references;
- content deletion is blocked while live ledger/evidence references require it;
- queue cleanup and lease reaping are observable and idempotent;
- retention defaults are documented and configurable;
- dry-run mode shows what would be archived/deleted;
- restore and integrity checks run before irreversible cleanup;
- long-duration tests show bounded resource growth.

**Exit:** a documented retention policy, safe compaction/cleanup implementation, and a multi-day or synthetic long-horizon test demonstrate bounded growth without breaking replay or evidence verification.

### 6.3 Recovery and lifecycle fault matrix

**Status:** several recovery drills exist; the complete product-level fault matrix and operational concurrency evidence remain to be closed.

Audit and pin at least:

- crash during task/workspace preparation;
- partial workspace creation and orphan cleanup;
- retry after authorization or policy changes;
- torn journal/NDJSON tail and interrupted session resume;
- duplicate trigger/redelivery and exactly-once intake effects;
- concurrent recovery sweeps and sweep-lock behavior;
- concurrent workspace writers and rollback;
- provider success followed by lost acknowledgement;
- child-process cancellation and process-tree cleanup;
- restore/import interrupted at every durable boundary.

The expected result must be explicit: resume, refuse, reconcile, compensate, or park for human decision. Unknown outcome must never be converted to failure and blindly retried.

**Exit:** each fault class has a fail-first test, a documented recovery decision, and no duplicate external side effect in the tested replay/restart path.

### 6.4 Usage and cost truth

**Status:** usage surfacing and deterministic cost ceiling were added for providers that return usage; not every provider/harness returns trustworthy usage.

Deliver:

- normalized input/output token and cost fields with source provenance;
- provider-reported vs estimated vs unavailable labels;
- separate PAA-enforced and provider-side spend enforcement;
- per-run, per-child and aggregate accounting without double counting;
- reporting of missing usage rather than treating it as zero;
- tests for malformed, missing, repeated and late usage records.

**Exit:** the report can distinguish known cost, estimated cost and unknown cost without implying that PAA enforced limits it could not observe.

## 7. P2 — Remaining integration seams and ecosystem coverage

These items add compatibility, not a new core product. Implement only when a real integration or user need justifies the extra boundary surface.

### 7.1 ACP client compatibility

**Status:** ACP v1 has streaming and cancellation coverage on real subprocess pipes; a real editor-driven session is still unverified.

Deliver one Zed-driven session and one second independent ACP client session, proving:

- initialization/version negotiation;
- streaming updates;
- cancellation stops work and reaps children;
- session remains usable after cancellation;
- editor context is correctly scoped and journalled;
- permission refusals remain authoritative;
- harness/evidence tier is not overstated.

**Exit:** two independent clients complete a documented session, including a mid-flight cancellation test.

### 7.2 Out-of-process lifecycle hooks

**Status:** planned seam; no complete out-of-process hook runtime was identified.

Implement narrowly scoped JSON input/output hooks around tool calls, commit, and human gates:

- third-party hooks execute out of process;
- hooks may add restrictions or refuse;
- hooks cannot approve a denied action, clear a human gate, or relax the active policy;
- input/output size, runtime and environment are bounded;
- hook identity/version and result are journalled;
- timeout, crash and malformed output fail closed.

**Exit:** adversarial tests prove a hook can tighten policy but cannot loosen it.

### 7.3 Remote MCP transports

**Status:** MCP stdio path is live-tested; the current live-test report identifies remote HTTP/SSE/streamable transport support as missing.

Do not build every transport merely for protocol completeness. Start with a transport decision based on a concrete remote-server use case. If adopted, deliver:

- one supported remote transport (prefer the current standard transport supported by the relevant MCP client/server contract);
- explicit endpoint identity and TLS requirements;
- authentication via brokered credentials;
- request deadlines, bounded streaming and cancellation;
- origin/SSRF restrictions and network policy;
- replayable request metadata without storing secrets;
- conformance tests for reconnect, timeout, malformed frames and server identity changes.

**Exit:** one real remote MCP server can be discovered and invoked under the same deterministic policy and evidence rules as stdio.

### 7.4 Broker-backed credentials for installed skills

**Status:** credential broker v0 exists; PR #50's live test identifies that ClawHub skills cannot yet receive secrets through the adapter contract. The marketplace adapter is separately being implemented in PR #51.

Wire broker-backed release into skill invocation:

- a skill declares required secret references, never raw values;
- deterministic policy and mandate authorize the exact secret scope;
- the host injects values only into the child process environment or supported credential channel;
- no values appear in prompts, skill arguments, event payloads, logs, errors or output;
- release is time- and scope-bounded;
- allowlist changes require a validated contract update;
- revocation and child cleanup are covered.

**Exit:** a canary credential is usable by an authorized skill while tests prove it never appears in any observable PAA record or model context; an unauthorized skill cannot request it.

### 7.5 Additional harness ecosystems

**Status:** command/ACP adapters exist for named providers; plugin ecosystems are not portable just because their parent CLI is supported.

For each proposed ecosystem, run a time-boxed measurement spike before implementing an adapter. Record:

- supported launch/handshake/version path;
- what file, shell, network and tool operations cross PAA's boundary;
- whether native plugins can be disabled or routed through PAA;
- evidence tier per operation;
- authentication and secret behavior;
- cancellation and process ownership;
- workspace and context behavior;
- exact unsupported paths.

A negative integration result is acceptable and should be documented. Do not claim general plugin compatibility from a successful CLI launch.

**Exit:** each advertised harness has a tested capability/bypass matrix and a version-pinned conformance report.

### 7.6 Pipeline ecosystem decisions

The pipeline registry, signed package format, fork/diff commands, ACP-client row and TypeScript client SDK are delivered. The coordination board still records these as open design choices:

- wire framing choice for the pipeline protocol (NDJSON vs LSP-style framing);
- first supported non-Python pipeline language;
- first outside pipeline author / authoring feedback gate.

Resolve these only when a second language or outside author is ready to test the contract. Do not freeze a protocol based on hypothetical users.

**Exit:** an ADR records the framing decision, a real second-language client or explicit no-go result, and feedback from an outside author before broad protocol stability is claimed.

## 8. P2 — Evidence quality, attention and developer experience

### 8.1 Attention ledger and reporting

**Status:** attention allocation mechanisms exist in part; complete human-interruption metrics and reporting remain open in the roadmap.

Deliver events for human interruptions, including questions, approvals, denials, notifications and reviewer effort. Provide a report that can compute:

- interruptions per task;
- time waiting for human action;
- review time per accepted change;
- false blocks / unnecessary interruptions;
- accepted changes per unit of human attention.

Avoid inferring human effort from model tokens or tool-call counts.

**Exit:** a reproducible report is generated from ledger events for real tasks, with a clear definition for each metric and no missing values silently treated as zero.

### 8.2 Replay failures into regression tests

**Status:** pipeline and ledger replay exist; a general failure-to-regression-test workflow remains a roadmap item.

Deliver an operator-controlled export that turns a selected failed run into a deterministic fixture:

- preserve only necessary, redacted inputs and recorded external results;
- no network calls or side-effect re-execution during replay;
- explicit fixture provenance and expected failure signature;
- stable update/review flow when the expected result changes.

**Exit:** one real failure from the G1 run can be replayed as a deterministic regression test with no live provider dependency.

### 8.3 Minimal codebase intelligence

**Status:** not identified as a shipped capability.

Only implement the minimum needed for useful evidence:

- symbol index or equivalent source map;
- deterministic changed-symbol extraction;
- affected-symbol/blast-radius report for an attested diff;
- invalidation on changed files and toolchain version;
- clear statement of unsupported languages and dynamic behavior.

Do not build a general semantic code search engine as part of this requirement.

**Exit:** an attested bundle for a supported-language change lists the changed symbols and tested impact scope, with an explicit unknown result where extraction is incomplete.

### 8.4 Documentation and generated status

**Status:** docs truth sweep and generated README status machinery exist; the canonical roadmap contains stale status statements and review dates.

Update VISION, ROADMAP, the gap register and this master spec after the current implementation sequence. Keep generated status fields generated from scripts. Do not copy test counts or claim roadmap closure by hand. Link each completed item to its implementation evidence and each deferred item to its gate.

**Exit:** a clean documentation review finds no status claim contradicted by code, CI or current board records.

## 9. P3 — Product validation and conditional team platform

### 9.1 Pilot / kill gate G-B

**Status:** not completed. It is operator- and recruitment-gated by design.

After G1 is complete:

1. Recruit two design-partner teams matching the product thesis (small engineering teams using at least two agent systems).
2. Pre-register metrics before onboarding.
3. Measure baseline and PAA-assisted review time, investigation time, false blocks, verification failures and recurring usage.
4. Run at least two weeks per team with weekly check-ins.
5. Record what participants ignored as well as what they used.
6. Test willingness to pay using either per-seat or per-repository pricing, not both at once.
7. Publish a report and close the decision.

**G-B continue condition:** at least two teams use the workflow repeatedly and at least one is willing to pay. Otherwise choose a deliberate path: narrow to the CI verifier, keep the runtime as open-source tooling, or pause. Do not continue building team features by default.

### 9.2 Team product and multi-user tenancy

**Status:** design-only / gated. PAA remains single-user; ambient v1 is single-user, multi-input.

Only after G-B passes, consider in order:

1. authenticated organization identity and OIDC/Sigstore-backed provenance;
2. team policy distribution and signer trust-root management;
3. audit retention and export;
4. a small reviewer/evidence view linked from a PR;
5. integrations requested by design partners (for example GitLab, Linear or Slack).

Do not start full RBAC, collaborative editing, a multiplayer agent IDE, mobile console, or remote daemon fleet as implied follow-ons.

**Exit:** a separate approved team-product spec, threat model, identity model, migration plan and pilot-backed demand evidence exist before implementation starts.

### 9.3 Outbound actions

**Status:** external sends are not part of ambient v1. Notifications and drafts are the current safe boundary.

Any future send, write, payment, invite or external mutation must require per-action approval bound to the exact action payload/hash, with:

- target and recipient validation;
- mandate and deterministic policy;
- brokered credentials;
- idempotency key and duplicate-send protection;
- ledger intent before effect;
- explicit irreversible/compensation classification;
- post-action evidence and reconciliation.

**Exit:** only after the ambient read-only gate and pilot gate pass, with an action-specific approval test. No broad “allow outbound” switch.

## 10. Conditional work that is explicitly not part of the committed completion path

Do not silently add these to active implementation:

- hosted control plane or remote daemon fleet;
- general collaborative IDE, multiplayer prompt editor or shared design editor;
- mobile session console;
- marketplace payments, reputation economy or generalized plugin store;
- broad integrations without named design-partner demand;
- speculative execution before recovery and isolation are proven;
- model-based watchdog v2 unless the deterministic watchdog demonstrably misses real stalls;
- full graph/memory expansion before pilot users demonstrate a need;
- universal dependency resolution or hot replacement before concrete provider diversity justifies the abstraction;
- multi-user/team mode before G-B;
- external sends before the explicit approval gate;
- claiming all external harness actions are contained or fully mediated.

A parked item can become active only through a documented decision that names the user problem, evidence, owner, dependency and opportunity cost.

## 11. Operator decisions and external dependencies

The following cannot be silently completed by an implementation agent:

| Item | Why it is gated | Required output |
|---|---|---|
| Rotate the previously exposed repository token | Credential hygiene requires owner-controlled revocation and replacement | Operator action confirmation; do not include token material in the repo or evidence pack. |
| Confirm ADR-0058 proposed defaults | Product/security policy defaults belong to the operator | Accepted values or replacement ADR decisions. |
| Select real G1 target repository/task and reviewer | The operator owns repository access and the task's acceptable risk | Named target, bounded task, reviewer assignment. |
| Provide Docker-capable live-test host | The service-stack pass requires an actual supported runtime | Committed live-server report. |
| Droid authenticated continuation | Requires an authorized provider credential | Opt-in live run and T1/T2 coverage report, or documented no-go. |
| Pipeline protocol framing and non-Python language | Premature standardization is a compatibility cost | ADR based on a concrete second implementation. |
| First outside pipeline author | Needs a real external author, not an internal simulation | Author feedback report and conformance result. |
| Pilot participants and commercial test | Requires real teams and interviews | G-B evidence report. |

## 12. Recommended execution sequence

The following sequence is dependency-driven. It is not a promise that every phase should be implemented regardless of evidence.

### Phase 0 — Reconcile current branches and secure the baseline

- Review PR #50 and PR #51, merge or disposition them, and update the feature branch from the agreed base.
- Rotate the outstanding repository token through the owner-controlled process.
- Confirm the current main SHA, CI state, required checks and generated status block.
- Reconcile the older VISION_GAP_REGISTER claims against current code; do not resurrect already closed audit rows.
- Update roadmap status and evidence links.

**Gate:** no overlapping implementation is started while an existing PR owns the same files or behavior.

### Phase 1 — G1 real product proof

- Complete Section 4's live task and evidence package.
- Demonstrate rollback and clean-machine verification.
- Get the independent reviewer answers.
- Run the Docker live-server pass.

**Gate:** G1 evidence complete and independently understandable.

### Phase 2 — Authority-safe interop core

Execute the interop sub-spec in dependency order:

1. persisted delegated mandate scope and budget;
2. adapter-neutral external dispatch;
3. pipeline RPC authority facade;
4. signed specialist package integration;
5. provider discovery/capability negotiation;
6. typed multimodal messages;
7. cross-harness conformance and live OpenCode ACP evidence.

Some tracks may proceed independently only after a code map proves no shared write-surface conflict. Keep the ledger, policy, mandate and capability-token contracts single-owner.

**Gate:** all security invariants and acceptance criteria in the interop sub-spec pass.

### Phase 3 — Recovery and data lifecycle

- Complete the lifecycle fault matrix.
- Design and implement portable backup/import/restore.
- Design retention/compaction with verifiable archives.
- Run long-horizon resource-growth tests.

**Gate:** a clean-machine restore and interrupted-recovery drill pass.

### Phase 4 — Selective integration seams and evidence metrics

- Zed + second ACP client test.
- Out-of-process hooks, if still required by a named integration.
- Remote MCP transport, if a real remote use case is selected.
- Broker-backed ClawHub/marketplace skill credentials.
- Harness ecosystem measurement spikes.
- Attention report, replay-to-test and minimal symbol-impact extraction.

**Gate:** each new seam has a real use case, security review and capability/bypass report.

### Phase 5 — Pilot and product decision

- Recruit two partner teams.
- Run the two-week minimum pilot.
- Evaluate G-B and publish the decision.

**Gate:** continue only on the pre-registered criteria.

### Phase 6 — Team product, only if approved

Start a separate product spec and threat model for identity, trust roots, retention/export and PR evidence view. Integrate only what pilot users request.

## 13. Global engineering rules

These apply to every implementation phase:

1. Read the relevant ADRs and trace all affected code paths before editing.
2. Produce a code map and identify the ledger events, projections, CLI/API doors, tests, schemas and docs affected.
3. Make changes in atomic phases. One owner per contested file; do not run concurrent writers against the same path.
4. Run fail-first tests for new behavior. Add replay, negative, concurrency and crash tests when changing authority or lifecycle behavior.
5. Require two independent fresh-context reviews after each substantial phase; resolve blockers and majors before proceeding.
6. Preserve old event replay and public protocol compatibility, or introduce explicit versioned migrations.
7. Never weaken policy, evidence tier, CI, tests, branch protection or human approvals to force a green result.
8. Ask before destructive deletions, irreversible migrations or scope changes that contradict an ADR.
9. Update the coordination board and implementation evidence after each phase. A “done” row must cite commands/results or CI run IDs.
10. Run the full documented quality gate and wait for the exact current PR head's CI. Green CI is necessary, not a substitute for live evidence.
11. Open a PR with a clear scope, tests, limitations and evidence. Do not push directly to main.
12. Do not report an unknown provider cost, unobserved harness action or unavailable recovery path as if it were proven.

## 14. Definition of complete

PAA's committed completion path is complete only when all of the following are true:

- [ ] G1 real coding task completed through the complete authority, mutation, rollback and evidence path.
- [ ] Evidence bundle verifies offline on a clean machine and an independent reviewer can interpret it.
- [ ] Persisted delegated scope and budget enforcement are authoritative and replay-safe.
- [ ] External subagent dispatch uses supported adapters and honest evidence tiers.
- [ ] Pipeline RPC operations are bound to host-minted, run-scoped capabilities.
- [ ] Specialist packages pass signature, capability, conformance and evaluation gates.
- [ ] Provider discovery and typed message contracts fail closed and preserve local-first policy.
- [ ] Cross-harness conformance and the new OpenCode ACP path have distinct evidence.
- [ ] Recovery fault matrix, export/import/restore and retention lifecycle have acceptance evidence.
- [ ] ACP/editor and selected remote integration seams have measured support or documented no-go decisions.
- [ ] Attention and review metrics are derived from real ledger events.
- [ ] Documentation and board status match the actual code, CI and operator evidence.
- [ ] G-B pilot decision is recorded before any team-product work begins.

The team-product and multi-user checklist is deliberately not part of this definition unless G-B passes. The conditional product is not a hidden prerequisite for proving the local-first runtime.

## 15. Known uncertainty and audit discipline

This plan consolidates the gaps found in the current source documents and open PRs. It is not a claim that every line of the 673-row audit or every historical roadmap bullet remains an active defect.

The earlier gap register contains findings that were later fixed, dispositioned, or superseded. The coordination board records that all 673 audit findings have terminal dispositions, including documented won't-fix decisions. Treat those statuses as closed unless a current reproducer demonstrates otherwise.

Before starting a workstream, the investigation phase must verify:

- current main and target branch SHAs;
- whether an open PR already owns the gap;
- the live implementation and all call sites;
- the accepted ADR and any superseding decision;
- exact missing acceptance behavior;
- current tests and CI results;
- whether the item is required for the product thesis or merely an optional extension.

When a claim cannot be verified, label it **unverified** and make the first task a bounded investigation, not an implementation guess.

---

## Source map

- [Vision](../VISION.md)
- [Roadmap](../ROADMAP.md)
- [Coordination board](../agent-ops/BOARD.md)
- [Vision gap register](../Audit/VISION_GAP_REGISTER.md)
- [PAA next phases P0–P7](2026-12-15-paa-next-phases.md)
- [Ambient orchestrator execution plan](archive/2026-12-18-ambient-orchestrator.md)
- [Interop platform completion sub-spec](archive/2026-12-19-interop-platform-completion-spec.md)
- [PR #49](https://github.com/devansh1012007/Personal_AI_Automations_OS/pull/49)
- [PR #50](https://github.com/devansh1012007/Personal_AI_Automations_OS/pull/50)
- [PR #51](https://github.com/devansh1012007/Personal_AI_Automations_OS/pull/51)
