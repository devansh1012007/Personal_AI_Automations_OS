# PAA Architecture: Current System and Evidence Runtime Direction

**Date:** 2026-12-04  
**Repository baseline:** `main` at `5e28be48c0b29ea7bbf744658c4985c8619f46f6`  
**Purpose:** Consolidate the current architecture with a target architecture for the proposed PAA Evidence Runtime.  
**Status labels:** **Current** = inspected as implemented; **Target** = recommendation, not yet a claim of implementation.

---

## 1. Executive architecture decision

**Preserve the existing local-first runtime and make the recorder → evidence → verifier path the product's narrow waist.**

PAA already has most of the core subsystems required:
- Runtime composition root;
- append-only, hash-chained event ledger and replay/recovery;
- mandate and deterministic policy;
- capability facades and sandbox interfaces;
- MCP/ACP protocol surfaces;
- T1 observer and T2 mediated recorder/proxy;
- attested bundle builder and offline verifier;
- thread handoff;
- pipeline package protocol and evaluation harness.

The architecture work should be integration and hardening, not a rewrite or an expansion into an all-purpose orchestration suite.

### Target architecture invariant

Every externally meaningful claim in a PAA evidence report must point to a source artifact and a defined verification rule. If PAA did not observe or mediate an action, it must say so. If an outcome cannot be reconciled, the system must preserve the unknown state rather than retry or report failure as fact.

---

## 2. Current architecture (verified from inspected source/docs)

### 2.1 High-level topology

```text
                 CLI / TUI / ACP / MCP / local API
                              |
                              v
                       Runtime.build()
                              |
                +-------------+-------------+
                |                           |
                v                           v
         ChiefOrchestrator              ChatService
                |                           |
                +-------------+-------------+
                              |
                   deterministic policy
                   + capability grants
                              |
           +------------------+------------------+
           |                  |                  |
           v                  v                  v
       Agents /            Sandbox            Pipelines /
       coder loop          backends            skills
           |                  |                  |
           +------------------+------------------+
                              |
                              v
                   append-only LedgerStore
                              |
                         deterministic
                           replay
                              |
                +-------------+-------------+
                |             |             |
                v             v             v
            projections    queue/indexes   recovery
                              |
               workspace / CAS / vector / graph
```

The architecture overview identifies the ledger as the source of truth and the runtime as the composition root. Queues, vector and graph indexes, caches and workspaces are derived or separately reconciled state.

### 2.2 Core components and responsibilities

| Component | Current responsibility | Main source |
|---|---|---|
| `Runtime` | Dependency composition, backend selection, shared database/ledger, agents, orchestration, recovery | [runtime.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/runtime.py) |
| `LedgerStore` | Append-only events, idempotency, hash chaining, per-correlation state versions, snapshots and chain verification | [ledger/store.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/ledger/store.py) |
| Replay/recovery | Rebuild projections, reconcile workspace/manifest, recover or park open lineages | [ledger/replay.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/ledger/replay.py), [ledger/recovery.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/ledger/recovery.py) |
| `ChiefOrchestrator` | Task lifecycle, policy gate, stage execution, delegation and event emission | [orchestrator.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/agents/orchestrator.py) |
| Mandate | Request basis, asserted requester, policy version and bounded scope | [mandate.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/ledger/mandate.py) |
| Policy/permissions | Deterministic policy decisions and explicit capability grants | [policy.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/agents/policy.py), [coder permissions](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/coder) |
| Sandbox | Process/workspace/resource isolation via pluggable backends | [sandbox package](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/sandbox) |
| Recorder/proxy | External harness lifecycle, T2 MCP tool proxy, hash-chained record | [recorder/core.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/recorder/core.py) |
| Observer | T1 transcript, file manifest/Git deltas and outcome classification | [observe package](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/observe) |
| Attestation | Bundle assembly, signed evidence and read-only verification | [attest package](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/attest) |
| Thread handoff | Content-addressed handoff between harness segments | [thread package](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/thread) |
| MCP/ACP | Tool and agent/client protocol entry points | [CLI](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/cli) |
| Pipeline packages | Versioned out-of-process stage extensions behind typed capabilities | [pipelines](https://github.com/devansh1012007/Personal_AI_Automations_OS/tree/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/pipelines) |
| Evaluation | Task corpus, registered harness adapters and deterministic checks | [evals/harnesses.py](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/evals/harnesses.py) |

### 2.3 Storage and execution posture

- SQLite WAL is the default local relational store.
- SQLite and PostgreSQL schemas are expected to remain structurally in parity.
- Vector, graph, queue and blob storage have pluggable or optional implementations with local fallbacks.
- The FastAPI edge is loopback-only by default and consumes an injected runtime.
- Heavy optional dependencies are not imported in core paths.
- The Windows subprocess sandbox uses process/resource controls and workspace restriction; it is not equivalent to gVisor/VM isolation.
- Stronger Docker/WSL2 backends exist as optional deployment paths, and diagnostics are intended to report the actual backend.

This is a sensible laptop-first design. Do not introduce mandatory Postgres, Redis, Qdrant or cloud services just to make the product appear enterprise-ready.

---

## 3. Target architecture

### 3.1 Product flow

```text
        Developer / CLI / supported harness / CI
                         |
                         v
                Intake + repository identity
                         |
                         v
                Mandate creation / validation
                         |
                         v
             Deterministic policy + capability grant
                         |
                         v
                Ledger: INTENT BEFORE EFFECT
                         |
                         v
             Sandbox session + external harness
                  |                 |
                  |                 +-------------------------+
                  v                                           |
           T2 MCP proxy                                       |
      request -> validate ->                                  |
       policy -> execute -> result                            |
                  |                                           |
                  +------------------+------------------------+
                                     |
                              T1 observer
                     transcript + manifest + Git
                                     |
                                     v
                          Evidence normalization
                                     |
                    +----------------+----------------+
                    |                |                |
                    v                v                v
                Diff identity   Test evidence   Policy/authority
                    |                |                |
                    +----------------+----------------+
                                     |
                                     v
                       Deterministic verifier
                                     |
                                     v
                          Signed portable bundle
                                     |
                       +-------------+-------------+
                       |             |             |
                       v             v             v
                     CLI         Offline verify   GitHub Action
                                     |
                                     v
                              Human merge decision
```

### 3.2 Narrow waist

The stable product contract should be the existing, versioned record and attested-bundle formats plus a documented verifier interface. New UIs, integrations and harnesses should consume that contract.

The architecture should not couple the final artifact to:
- one model provider;
- one agent framework;
- one terminal or editor;
- one cloud execution vendor;
- one database implementation;
- one user's local directory layout.

### 3.3 Target module boundaries

| Boundary | Inputs | Outputs | Trust level |
|---|---|---|---|
| Intake | User task, repository, harness argv, trigger metadata | Normalized request | Untrusted until validated |
| Mandate | Requester assertion/identity evidence, task scope, policy version | Scoped mandate | Authority claim explicitly labelled |
| Policy | Principal assurance, capability, resource, context | Allow/deny/ask + reason | Deterministic |
| Harness adapter | Explicit command, version, workspace, env allowlist | Spawn plan + known mediation mode | Untrusted adapter code, host-controlled |
| Sandbox | Spawn plan, resource limits, path jail, backend settings | Child process/session + facts | Enforced only to backend's documented level |
| MCP proxy | Tool request, run policy, capability lease | Tool result or policy denial | T2 only when request actually crosses proxy |
| Observer | Process output, workspace manifests, Git state | T1 artifacts | Observational, not causal completeness |
| Evidence normalizer | Recorder, observer, mandate, tests, diff | Typed evidence rows and references | Validated input, preserves source labels |
| Bundle builder | Evidence set, sign key | Signed artifact | Trust depends on key custody and verifier input |
| Verifier | Artifact bytes, trust roots, repository policy | Valid/invalid/warning result | Read-only and offline-capable |
| CI consumer | Verifier result and policy file | Status check + PR report | Repository-scoped runner identity |

### 3.4 Keep the runtime and evidence artifact separate

The local runtime is responsible for governing execution. The portable artifact is responsible for communicating what the runtime recorded and what a verifier can independently validate.

Do not force a reviewer to run the full runtime merely to verify a bundle. Conversely, do not imply that a standalone artifact can control an agent after the fact.

---

## 4. Authority and identity architecture

### 4.1 Current limitation

The existing mandate code explicitly labels requester identity as `requester_asserted` and `identity_assurance="asserted"`. It is a recorded claim from a CLI/API/coder/runtime surface, not authenticated provenance. This distinction is correct and must be preserved until identity is actually verified.

### 4.2 Target principal model

Use separate concepts:

- **Requester assertion:** who the caller says requested the task.
- **Authenticated principal:** identity proven by a trusted authentication mechanism.
- **Signer:** key that signed the bundle.
- **Approver:** person or policy system that recorded an approval.
- **Executor:** process/harness identity that performed the run.
- **Repository identity:** canonical repository and commit context associated with the work.

These identities can differ. A local user starts the task, a harness executes it, a CI runner verifies it, and another reviewer approves the PR.

### 4.3 Phased identity

**Local pilot:** use local OS account/key information as a local assurance signal, but continue to label it accurately. Do not market it as organizational identity.

**Team pilot:** introduce OIDC-authenticated principals and a trust policy mapping identity claims to repository scope. Bind the resulting identity and signer identity into the signed evidence artifact.

**Enterprise:** add SSO, org membership, RBAC, retention, audit export and key rotation only when a paying buyer requires them.

Consider interoperating with Sigstore/Cosign for identity-backed signing rather than inventing a competing trust ecosystem. Integrate after PAA's artifact semantics and trust policy are stable.

---

## 5. Evidence and capture architecture

### 5.1 Capture tiers

The current recorder deliberately distinguishes two levels:

| Tier | Meaning | Evidence | Limitation |
|---|---|---|---|
| T1 observed | Harness was launched and its effects were watched, but tool calls did not all cross the PAA proxy | Child transcript, before/after file manifest, Git changes, outcome classification | Does not prove which hidden tool calls, network requests or reasoning steps caused the final state |
| T2 mediated | Harness routed tool requests through PAA's MCP policy proxy | T2 request/result events, deterministic policy decision, tool execution result, plus T1 workspace/manifest evidence | Applies only to calls that actually use the proxy; bypass remains possible |

Do not add an implicit “T3 fully trusted” label. Higher assurance should be earned through additional verified controls and clearly specified semantics, not marketing labels.

### 5.2 Evidence record contents

Use the existing versioned records as the baseline. A bundle should reference, with hashes and explicit provenance:

- run ID and schema versions;
- mandate payload and policy digest;
- requester assurance level;
- repository identity, initial/final Git refs and diff hash;
- harness identity/version and launch settings (redacted);
- actual sandbox backend and isolation level;
- network posture and credential boundary (allow/deny/unknown);
- T1 observation bundle;
- T2 mediated tool request/result rows, if present;
- approvals and denials, preserving asserted/authenticated status;
- commands and tests, including exact argv, working directory, relevant environment fingerprint, target revision, started/ended time and exit status;
- final outcome and any unresolved side effects;
- signature metadata and verification requirements.

Do not put signing secrets, bearer tokens or raw environment variables into the artifact.

### 5.3 Evidence binding

Tests should be bound to a target identity (at least repository, workspace/diff digest or commit SHA, plus the exact test command and result). If the tested tree differs from the attested diff, the verifier should report that mismatch rather than claiming a green verification.

A zero exit code proves that a command returned zero. It does not prove that it was the correct test, ran on the final tree, or exercised the relevant behavior. Those claims require separate policy and binding checks.

### 5.4 Unknown outcomes

Model the lifecycle of each external effect explicitly:

```text
INTENDED -> STARTED -> ACKNOWLEDGED_SUCCESS
                    -> ACKNOWLEDGED_FAILURE
                    -> UNKNOWN_OUTCOME
UNKNOWN_OUTCOME -> RECONCILED_SUCCESS
                -> RECONCILED_FAILURE
                -> COMPENSATION_REQUIRED
```

The exact event vocabulary should reuse existing events where possible and be versioned before adding new event types. A timeout after sending a request is not proof the request failed. Recovery queries the target system or a stable idempotency key; it does not blindly re-send a non-idempotent operation.

---

## 6. Deterministic policy and capability model

### 6.1 Authorization request

Every action should be checked using structured inputs:

```text
principal + assurance
action/capability
resource/workspace
context (run, policy version, isolation, network, budget)
```

The decision returns:
- allow / deny / ask;
- rule ID and policy digest;
- scope and resource matched;
- decision explanation;
- required human action;
- timestamp and run ID.

The policy engine must not ask an LLM whether an action is safe. Models may produce a suggested risk assessment as non-authoritative evidence, but the final policy decision is deterministic.

### 6.2 Policy engine evolution

Keep the current Python deterministic policy while the action set is small. Do not import OPA or Cedar simply to make a policy module look more sophisticated.

If customer requirements grow to multiple services or externally managed policies, define a narrow decision API and evaluate an OPA/Cedar adapter with:
- fail-closed error semantics;
- versioned policy snapshots;
- deterministic test vectors;
- explainable decision results;
- no ability for an external policy service to relax a local hard-coded safety limit.

OPA and Cedar are adjacent policy technologies, not replacements for PAA's ledger, sandbox or evidence model.

### 6.3 Capability grants

Each task receives only capabilities it needs. A capability client is scoped to:
- a task/run;
- a workspace/resource;
- an expiry/lease where appropriate;
- a specific policy version;
- a specific set of actions.

Plugins cannot acquire more power by editing their manifest. Package installation and execution remain separate gates.

---

## 7. Sandbox and execution boundaries

### 7.1 Backend truth table

PAA must report the backend actually in use, not the backend requested in configuration.

| Backend posture | What PAA may report | What it must not imply |
|---|---|---|
| Dry run | No real child execution; validation only | That a real action was contained or completed |
| Subprocess/process limits | Process lifecycle/resource limits, workspace controls where enforced | VM isolation, kernel boundary or network firewall |
| WSL2/Docker | The configured container/WSL boundary and resource settings actually probed | gVisor-level guarantees unless present and verified |
| gVisor/runsc | Only the guarantees of the tested, healthy runsc configuration | Protection from host/kernel/configuration compromise |

### 7.2 Required hardening

- Verify symlink, junction, UNC, drive-letter and path traversal behavior on Windows and POSIX.
- Ensure the process tree dies on timeout and cancellation.
- Constrain environment variables and executable search paths.
- Bound stdout/stderr, temp files, workspace size and runtime.
- Do not expose private signing keys to child processes.
- Make network egress explicitly denied, constrained or allowed; "unknown" must be visible.
- Test sandbox escapes with adversarial fixtures and independent review.
- Ensure package scanner and sandbox health are mandatory for package smoke tests; a missing security dependency must refuse, not pass.

### 7.3 Credential broker

Use a broker or narrow delegated operation for secrets. The model/harness receives only an operation-scoped capability, not the raw credential. Credentials must be scoped to the intended repository/service and expire quickly.

---

## 8. Artifact verification and key trust

### 8.1 Verifier design

The verifier is a small, read-only component with no dependency on:
- model providers;
- current PAA home/settings;
- external network access;
- database or queue services;
- the original agent process.

It validates:
1. outer artifact format and supported schema version;
2. size/entry/decompression limits;
3. event sequence and hash chain;
4. content digests for all referenced blobs;
5. signature algorithm and signed-header semantics;
6. key identity against caller-supplied trust;
7. repository/diff/commit relationships;
8. evidence requirements from the selected policy;
9. test-run binding and result semantics;
10. capture tier, approvals, unknown/missing evidence and redaction disclosures.

Malformed or hostile artifacts must fail before any unsafe processing.

### 8.2 Signature semantics

A valid Ed25519 signature means the signed payload matches the signature under a public key. It does not, by itself, prove:
- who controls that key;
- whether the key was authorized for the repository;
- whether the capture host was compromised;
- whether a command result was truthful;
- whether the harness bypassed the proxy;
- whether all activity was captured.

The verification output should separate:
- **Integrity:** signed bytes match.
- **Key trust:** the key is trusted under the supplied key policy.
- **Identity:** the signer is bound to an authenticated identity, if supported.
- **Authorization:** that identity was allowed to produce the relevant artifact.
- **Evidence completeness:** required records are present.
- **Capture tier:** T1/T2 with explicit bypass disclosure.

---

## 9. Integrations and workflow seams

### 9.1 First integration

Build a GitHub Action that runs PAA's standalone verifier and publishes a machine-readable check. It should not require a PAA cloud account.

The action should take:
- artifact location;
- trusted public keys or configured trust-root bundle;
- repository policy file;
- expected repository and commit identity;
- required capture tier and test policy;
- a pinned verifier version.

It should produce:
- verification JSON;
- concise Markdown PR summary;
- non-zero exit status for invalid or policy-rejected evidence.

Fork PRs and untrusted artifacts need explicit tests. The action must not receive write-capable repository tokens unless publishing the summary requires the minimum documented permission.

### 9.2 Harness integrations

Start with 1–2 real agent CLIs picked from pilot demand. For each adapter, document:
- versions tested;
- supported operating systems;
- proxy configuration;
- tool calls that are mediated;
- behavior outside proxy coverage;
- workspace and process lifecycle;
- credential handling;
- known bypasses.

ACP/MCP compatibility is a protocol integration surface, not proof that every tool call is captured. Avoid claiming generic compatibility without a real test matrix.

### 9.3 Event sources

Defer general Slack/Linear/email/schedule trigger ingestion. External triggers create a new authentication and authorization surface and are not needed to prove the first PR assurance workflow.

---

## 10. Deployment topology

### 10.1 Local developer

```text
Developer machine
  ├─ PAA CLI / TUI
  ├─ Runtime + SQLite WAL ledger
  ├─ local workspace and sandbox backend
  ├─ local signer key
  ├─ selected model/harness
  └─ signed evidence bundle
```

No mandatory cloud service, database service or web dashboard.

### 10.2 CI verification

```text
GitHub runner
  ├─ checked-out repository / PR metadata
  ├─ untrusted evidence artifact
  ├─ pinned PAA verifier
  ├─ repository policy + trusted keys
  └─ check result + PR summary
```

CI verifies; it does not need to run the agent or access the local signing key.

### 10.3 Future team control plane (conditional)

If customers require it:
- host policy distribution and artifact metadata;
- store encrypted bundles only when requested;
- authenticate principals through OIDC/SSO;
- isolate tenants and repositories;
- keep source code, transcripts and credentials local unless explicitly uploaded;
- support customer-managed storage and keys;
- implement retention, deletion, audit and access control before general availability.

Do not make a hosted service the core dependency before local evidence and CI verification are valuable.

---

## 11. Observability and operations

Use OpenTelemetry for runtime operational traces/metrics/logs, but keep the hash-chained ledger and signed evidence as a distinct assurance mechanism. Telemetry can be sampled, dropped, routed or transformed; it is not the canonical record of authorization and execution.

Required metrics:
- run start/completion/failure/unknown counts;
- T1 vs T2 runs and per-adapter mediation coverage;
- proxy calls allowed/denied/asked;
- sandbox backend and probe results;
- process timeouts/cancellation;
- test command status and duration;
- evidence completeness and verifier outcomes;
- bundle/signing failures;
- crash recovery reconciliation results;
- storage/ledger growth and retention.

Logs and telemetry must redact secrets and avoid raw source code by default.

---

## 12. Migration and compatibility rules

1. Do not change the meaning of existing `paa-record/1`, observer or attested bundle fields in place.
2. Add fields only when the current schema's compatibility rules permit additive changes.
3. If semantics change, introduce a new schema version and retain a reader for earlier bundles.
4. Old bundles remain verifiable offline.
5. The verifier must reject unknown critical fields or algorithms when ignoring them could weaken trust.
6. Keep event-envelope changes additive and versioned.
7. Maintain SQLite/PostgreSQL schema parity.
8. Add an Architecture Decision Record before changes that affect the ledger invariant, security boundary, trust model or artifact compatibility.

---

## 13. Implementation dependency map

| Proposed work | Existing code to read/reuse | Likely affected areas | Main risk |
|---|---|---|---|
| Real harness adapter | recorder core/proxy, ACP/MCP, eval adapter registry | `recorder/`, `cli/record.py`, `evals/`, integration tests | False claim of mediation or unsupported CLI protocol |
| More complete evidence binding | observer bundles, recorder records, attested bundle spec | `observe/`, `recorder/`, `attest/`, schemas and verifier tests | Artifact compatibility and incorrect "tested revision" assertion |
| GitHub Action | standalone verifier CLI and JSON output | new `action.yml`/action code, docs, verifier CLI | CI token scope, fork PR trust and artifact path traversal |
| Policy profiles | mandate/policy/capability facade | config, core types only if necessary, policy tests | Policy drift and capability widening |
| Identity-backed signer | bundle signer/verifier and mandate model | `attest/`, key provider, config, trust policy | Confusing key possession with identity/authentication |
| Team tenancy | storage, API, mandate and audit model | schema, API, config, auth, isolation tests | Large cross-cutting security rewrite |
| Reviewer UX | CLI report, bundle schema, docs | CLI/TUI/report renderer | Report complexity and unverified summary logic |

---

## 14. Architectural decisions to record as ADRs

Before implementing the associated phase, create/review ADRs for:
- evidence schema and test-to-diff binding;
- harness identity/version semantics and capture-tier reporting;
- GitHub Action trust root and permission model;
- OIDC/Sigstore integration and identity assurance;
- network isolation guarantees for each sandbox backend;
- artifact retention and redaction;
- whether/when a hosted team control plane is justified.

### Explicitly reject these architectural changes for now

- Replacing SQLite with a mandatory distributed database.
- Rewriting the runtime around Kubernetes or a cloud scheduler.
- Building a generic dependency resolver before three real provider needs exist.
- Adding a new event bus beside the ledger.
- Creating a second workflow DSL beside `paa-pipeline/1`.
- Allowing models to decide policy.
- Treating OpenTelemetry traces as the canonical audit record.
- Centralizing all source code and raw prompts in a hosted control plane.

---

## 15. Verification expectations

All code work must follow the repository's existing engineering gate, as defined in [AGENTS.md](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/AGENTS.md):

```bash
.venv/bin/python -m ruff check src tests
.venv/bin/python -m mypy src
.venv/bin/python -m pytest tests/ -q
```

Focused tests should be run first, then the full gate. Service-dependent tests need the corresponding service and must not be silently counted as passed when skipped. A reviewer should independently inspect:
- changed files and dependency blast radius;
- tests that fail if the behavior is removed;
- failure/timeout/kill paths;
- permission denial and bypass behavior;
- schema compatibility;
- docs/source consistency.

**This architecture document is a target design, not proof that the target integrations or team service have been implemented.**


---

## 16. Interoperability with HumanLayer-like workspaces

### 16.1 Product boundary

HumanLayer's current product is a task/session/artifact collaboration workspace. Its public repository describes a desktop/web app, daemon, CLI, API, task sync, plugins and cloud services. This is a different architectural centre from PAA's runtime/ledger/verifier.

PAA should accept work from an external workspace rather than own its user/task collaboration layer. The external platform remains the source of:
- organization/user membership and task collaboration;
- comments, design documents and workflow selections;
- agent session launch and team-facing session UX.

PAA remains the source of:
- PAA mandate and policy snapshots for managed work;
- capability grant and sandbox facts;
- T1/T2 capture record;
- effect ownership/reconciliation state;
- PAA evidence bundle and independent verification result.

### 16.2 Candidate integration seams

| Seam | Candidate mechanism | What must be verified first |
|---|---|---|
| Launch | Wrap an agent CLI or daemon-started process with `paa record run` | Process ownership, stdout/TTY behavior, child process tree, host/session lifecycle and cancellation |
| Tool mediation | Configure harness MCP tools through PAA's proxy | Which tools truly route through the proxy; what direct shell/network calls bypass it |
| Workspace evidence | Observe a HumanLayer-managed task worktree with PAA's T1 observer | Correct task/repo identity, before/after manifest, Git state and exclusion of task metadata/secrets |
| Human approvals | Keep workspace approval UX while PAA applies its own deterministic policy | The workspace's approval signal must not override local hard denies or expand the mandate |
| Artifact handoff | Export a PAA bundle and link it from the workspace task/PR | Stable API/export mechanism and authenticated artifact association |
| CI | Verify PAA bundle against repository/PR head | Trust roots, commit binding, artifact origin and fork-safe workflow |

### 16.3 Do not share a trust boundary by accident

A task comment, workspace permission, agent approval card or remote-daemon launch token is not automatically a PAA mandate or capability grant. An external workspace identity is an assertion until PAA verifies it through a trusted authentication integration. A workspace launch does not prove the launched process is sandboxed.

PAA's integration adapter must map external task/session identifiers to local run IDs, preserve the external identity claim and its assurance level, and mint PAA authority separately. If no authenticated identity binding exists, the bundle must say that the requester was asserted.

### 16.4 Implementation constraint

Do not parse or depend on HumanLayer's internal Postgres schema, Electric sync stream or private API as a required PAA integration. Prefer documented CLI, protocol, plugin or export seams. If the only practical option is an unstable private implementation detail, label the adapter experimental and pin it to exact versions.
