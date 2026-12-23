# New Product Specification: PAA Evidence Runtime

**Status:** Proposed product direction  
**Date:** 2026-12-04  
**Supersedes as current product direction:** Older product/vision statements where they conflict with this document.  
**Implementation principle:** Extend the existing PAA runtime; do not rewrite it.

---

## 1. Product definition

### 1.1 One-sentence definition

**PAA is a local-first execution assurance runtime for AI-assisted software changes. It records why an agent was allowed to act, captures what crossed its observable boundaries, verifies the resulting change, and produces portable evidence that another person or machine can inspect independently.**

### 1.2 Product promise

PAA should make the following statement true for every supported run:

> “This artifact tells you what was requested, which policy applied, which execution events PAA actually mediated, what workspace effects it observed, which deterministic checks ran, what remains unknown, and whether the evidence bundle has been altered since it was produced.”

It must not promise that every thought, tool call, network request, or external side effect of every arbitrary harness is visible. It must not equate a valid signature with authenticated identity, or a clean test exit code with proof of correctness.

### 1.3 Working positioning and category

- **Category:** Agent execution assurance / evidence runtime.
- **Working name:** PAA Evidence Runtime (product name remains PAA).
- **Tagline:** Trust the work, not the summary.
- **Primary artifact:** A portable, versioned, offline-verifiable evidence bundle associated with a repository change.
- **Primary distribution surface:** CLI plus CI integration.
- **Primary customer:** Engineering teams adopting multiple coding agents and needing a consistent assurance boundary.

### 1.4 What PAA is not

PAA is not:
- an IDE, terminal emulator, code editor, or replacement shell;
- a new frontier coding model;
- a hosted software factory in the first product phase;
- a generic workflow scheduler;
- an agent marketplace whose value depends on third-party package volume;
- a compliance certification product;
- a guarantee that all behavior of an arbitrary external process is observable;
- a mechanism that makes external actions reversible simply because they were logged.

---

## 2. Customer and problem definition

### 2.1 Primary user and buyer

**Primary user:** a developer, reviewer, or platform engineer who works with AI coding agents.

**Initial buyer hypothesis:** an engineering manager or platform/security lead at a team of approximately 5–50 engineers that:
- uses at least two coding-agent tools or harnesses;
- regularly receives AI-generated diffs or PRs;
- wants to increase agent autonomy while preserving approval and review controls;
- spends time reconstructing what an agent did, which checks it ran, or which permissions it had.

This segment is a hypothesis, not a validated customer list.

### 2.2 Jobs to be done

| User | Job | Desired outcome |
|---|---|---|
| Developer | Run a coding agent without manually reconstructing every action afterward | A reliable run record and clear statement of what PAA did and did not observe |
| Reviewer | Decide whether an agent-created change is safe to review/merge | A concise evidence report linked to the exact diff and tested revision |
| Engineering manager | Let developers use more agents without losing operational control | Consistent policy and evidence requirements across tools |
| Platform/security engineer | Define execution constraints and investigate violations | Deterministic decisions, clear policy provenance, and bounded execution |
| CI owner | Apply repeatable checks to agent-generated changes | Machine-readable verification result and a failing status when required evidence is missing |

### 2.3 Core pain

An agent's final response is not a trusted record. Its transcript, tool output, workspace changes, Git diff, test logs, and human approvals may live in different systems. When an action is suspicious or a PR fails, the reviewer must reconstruct the chain.

PAA's value is to turn those disconnected artifacts into one scoped record tied to the task mandate and final change.

### 2.4 Explicit non-goals for the first release

- General personal assistant or household automations
- Email, messaging and calendar workflows
- Arbitrary browser automation
- Multi-tenant hosted control plane
- Multi-repository global dependency resolver
- Autonomous merge/deploy rights
- All-agent/all-editor compatibility
- Guaranteed mid-thought resumption of third-party harnesses
- Full organization-wide RBAC and compliance policy administration

---

## 3. Product principles and trust model

1. **Evidence over narration.** The agent's summary is untrusted input. Deterministic records and verification take precedence.
2. **Authority is explicit.** Every managed run has a scoped mandate, effective policy version, and a clearly identified requester assurance level.
3. **Deterministic control.** Models may plan, classify, summarize and suggest; they may not override authorization or deterministic verification.
4. **Mediation and observation stay distinct.** A tool call routed through PAA is mediated. A workspace change discovered afterward is observed. Never infer hidden calls from a diff.
5. **Fail closed for guarantees.** Missing scanner, unhealthy sandbox, invalid signature, absent required evidence or unknown policy outcome must not render a green result.
6. **Unknown is a first-class state.** A timeout after an external request may mean the action succeeded but the acknowledgement was lost. It is not automatically a failure and must not be retried blindly.
7. **Portable verification.** A reviewer should verify the bundle offline without executing its contents or trusting the original machine.
8. **Local-first by default.** Repository content, transcripts, model prompts and secrets remain local unless a configured integration explicitly exports a selected artifact.
9. **Least privilege.** Capabilities are granted to one task/workspace scope, not to a global ambient plugin container.
10. **No unsupported security claims.** The CLI and report state actual sandbox level, network controls, capture tier, signer identity assurance and missing evidence.

### 3.1 What each security mechanism proves

| Mechanism | It can support | It does not prove |
|---|---|---|
| Hash-chained ledger | Recorded event order and tamper detection within the chain | That every action was recorded or that a malicious host did not omit events |
| Ed25519 signature | The bundle matches the signed bytes and was signed by the holder of the private key | Human identity, organizational authority, truth of claims or completeness of capture |
| T1 observation | Workspace/Git changes and transcript visible to the observer | The exact hidden tool calls, network requests, or private state transitions that caused them |
| T2 mediation | Tool calls that actually traverse the PAA proxy were subjected to its policy and journal path | Activity performed outside the proxy |
| Deterministic test evidence | A named command ran against a named working tree/revision and returned an observed status | That the tests are adequate, comprehensive, non-malicious, or logically correct |
| Sandbox report | The advertised containment/resource posture of the backend that actually ran | A stronger isolation level than that backend can enforce |

### 3.2 Evidence vocabulary shown to users

The product should standardize these labels in all output:

- **Mediated (T2):** call crossed a PAA-controlled tool boundary and was recorded by that proxy.
- **Observed (T1):** change or process outcome was discovered from the external workspace, transcript, or Git state; exact action sequence is not claimed.
- **Asserted:** supplied by a caller, agent or external source without independent verification.
- **Verified:** checked by a deterministic verifier against explicit input and schema rules.
- **Missing:** required evidence was not supplied or captured.
- **Unknown:** the outcome could not be reconciled safely.
- **Not applicable:** a check does not apply, with a recorded reason.
- **Rejected:** policy or verification refused the operation.

A run's overall evidence grade must never be better than its weakest required evidence component. Do not convert missing fields into “passed” defaults.

---

## 4. Core experience and workflows

### 4.1 Workflow A: run a coding agent under PAA

**Goal:** use an existing harness while PAA records authority, policy and evidence.

1. Developer enters a repository and starts PAA with a selected workspace and harness command.
2. PAA validates the workspace path, actual sandbox backend, configured resource limits and supported capture mode.
3. PAA creates a run ID and records the explicit mandate, requester assurance, goal, workspace, policy profile, policy digest and harness identity/version where available.
4. PAA captures the before-state: Git branch/HEAD/status, tracked and untracked file manifest, relevant environment facts and repository identity.
5. PAA starts the harness inside the selected sandbox session.
6. When the harness uses the configured MCP proxy, each tool request is parsed, validated, checked against the run policy, recorded, executed through the permitted boundary, and paired with a result. An unattended approval request is denied; the run must not silently approve it.
7. When a harness bypasses the proxy, PAA does not invent tool events. It continues T1 observation and states that those actions were not mediated.
8. On exit, timeout, signal or crash, PAA captures the after-state and classifies the outcome.
9. PAA records the final diff, process status, observed/mediated command evidence, policy decisions, approvals, test evidence and unresolved effects.
10. A deterministic verification pass checks the artifact's schema, record chain, hashes, signatures, evidence references and declared requirements.
11. PAA creates an attested bundle and a human-readable summary. The summary identifies gaps and unknowns.
12. The developer inspects or exports the bundle; no automatic commit, push or merge occurs unless a distinct mandate and policy explicitly permit that action.

**Required invariant:** A run cannot display “fully mediated” merely because it was launched with `paa record`. The recorder's actual mediation evidence determines the classification.

### 4.2 Workflow B: reviewer verifies a change

1. Reviewer receives a bundle path or CI artifact.
2. `paa verify` runs without loading user settings, invoking the model, or mutating the bundle.
3. Verifier checks format/schema, content digests, event chain, signed header, key trust input, referenced evidence blobs and consistency requirements.
4. It validates that test records refer to the same final workspace/diff/commit identity where the format can prove that relationship.
5. It prints:
   - what the signer/key proves;
   - what was mediated;
   - what was merely observed;
   - which commands/tests ran and their exit codes;
   - whether required evidence is missing;
   - any unknown effects or policy refusal;
   - the exact diff/commit identity the evidence applies to.
6. CI or reviewer policy decides whether the result is acceptable. PAA verification should return a machine-readable exit code and JSON result.

**Security rule:** never execute a bundle's embedded commands, hooks, scripts or arbitrary payload while verifying it.

### 4.3 Workflow C: GitHub CI verifies the bundle

1. A developer pushes a branch and opens a PR.
2. The PR contains or references a PAA bundle produced by a supported PAA run.
3. A GitHub Action downloads the bundle as an untrusted artifact.
4. It runs the standalone verifier with a repository-configured trust policy.
5. It checks required evidence policy: signature/key, allowed signer, repository/workspace identity, capture tier, required test commands, final HEAD and policy profile.
6. It posts a concise PR summary and fails the required status check if a required condition is not met.
7. The action never merges or deploys. GitHub branch protection and human repository permissions remain the final merge authority.

The first integration should be a GitHub Action, not an always-on hosted GitHub App. An Action is narrower, self-hostable, easier to audit and aligns with PAA's local-first model.

### 4.4 Workflow D: harness handoff

1. A developer starts a PAA thread and runs a segment with one harness.
2. PAA creates a content-addressed handoff packet containing the objective/mandate, bounded relevant memory, recent ledger identities, Git summary, and unresolved items.
3. The developer starts a second supported harness using the same thread.
4. The new harness gets the handoff packet plus a fresh scoped capability grant.
5. PAA records the harness change and packet hash.
6. Reviewer can inspect continuity and know that the new harness is a new segment, not a continuation of the previous process.

**Do not label this “resume” unless the adapter actually resumes the original execution protocol.** It is an explicit handoff.

---

## 5. Functional specification and priorities

### P0: required for a credible first product

#### P0.1 Golden-path run capture

- One documented command starts a real supported agent harness under PAA.
- A run ID, mandate, policy digest, workspace identity, sandbox facts and before/after state are recorded.
- Every mediated tool request and result has stable sequence identity and causal linkage.
- T1 observations remain separate from T2 mediated events.
- Timeouts, signals, crashes and partial records produce explicit, verifiable terminal/unknown classifications.
- Existing record format is reused and evolved additively; do not invent a parallel record framework.

**Acceptance:** a real harness can complete a repository task; a non-cooperating harness is correctly reported as observed-only; killing the harness leaves a verifiable crash/outcome record; a reviewer can distinguish mediated events from T1 observations.

#### P0.2 First-party harness support

Support one or two real harnesses selected by pilot users. Candidate order:
1. Claude Code CLI
2. OpenAI Codex CLI
3. OpenCode

The order is a recommendation, not a compatibility claim. Select by pilot demand and whether the harness provides a reliable tool/protocol interception path.

Each adapter must provide:
- exact command and supported version range;
- environment variable allowlist and secret handling;
- workspace argument semantics;
- MCP/proxy configuration strategy;
- lifecycle and cancellation behavior;
- known bypass paths;
- tests using a real installed harness in an opt-in integration job;
- an explicit capture tier.

Do not claim “works with every ACP/MCP agent” based on protocol support alone.

#### P0.3 Verifier contract and reviewer output

- Read-only verifier with machine-readable JSON.
- Stable exit codes for invalid, valid-with-warnings, valid, and policy-rejected bundles.
- Public key supplied through an explicit trust input or trusted policy file.
- No settings loading, network calls or code execution during offline verification.
- Human summary that is short, consistent and honest about capture limits.
- Exact binding to repository, commit/HEAD, diff hash and tests where supported.
- Malformed archive, oversized payload, decompression bomb, path traversal, symlink, duplicate field, invalid UTF-8 and algorithm confusion tests.

**Acceptance:** an independent verifier on a clean machine checks a bundle from a real run and fails after any signed byte or referenced digest is modified.

#### P0.4 Policy profiles that map to actual enforcement

Ship a small, understandable set of policy profiles:
- `read_only`: no workspace writes, no shell mutation, no Git mutation.
- `workspace_write`: allow workspace-scoped edits and tests; deny writes outside the workspace.
- `ask_on_sensitive`: require a human decision for configured high-impact capabilities; unattended request remains denied.
- `ci_verify_only`: no agent execution; verify bundle and policy only.

Rules must map to specific tool calls and sandbox capabilities. A string label that does not map to enforcement is not a policy profile.

Each policy decision includes:
- rule/profile version and digest;
- capability/action;
- target resource/path;
- decision and reason;
- whether the decision came from a deterministic rule or human gate;
- time and run correlation ID.

#### P0.5 Real-harness evaluation

- Extend existing task/adapter framework rather than create a new evaluator.
- Pin harness version, model/provider, system configuration, workspace baseline and task version.
- Use deterministic checks for required behavior.
- Include adversarial tasks: permission bypass attempts, path traversal, test omission, hidden extra file, diff drift, non-zero command exit, timeout, proxy bypass and crash.
- Report success, policy compliance, mediation coverage, evidence completeness, cost/latency where measurable.
- Keep expected solution/hidden tests out of model-visible context.
- Do not use an LLM judge as the sole acceptance oracle.

**Acceptance:** at least one real harness is measured end-to-end on a fixed task set, with raw machine-readable results and reproducible instructions.

#### P0.6 Security and capability truth in diagnostics

- `paa doctor` reports the actual sandbox implementation and isolation level.
- Show network controls separately from filesystem/process controls.
- Refuse to present process-level confinement as VM isolation.
- Report missing scanner, proxy, signing key, or unsupported adapter as a named limitation.
- Ensure any fallback that weakens a guarantee is explicit and cannot silently pass a policy gate that depends on that guarantee.

### P1: deliver after the golden path works

#### P1.1 GitHub Action

- Verify uploaded bundle using a pinned PAA version or digest.
- Support explicit repository trust configuration.
- Check repository and commit binding.
- Render a concise PR comment/check summary.
- Fail closed for required policy/evidence conditions.
- No automatic merge/deploy.
- Test malicious artifacts and fork PRs.

#### P1.2 Repository policy file

Introduce a small, schema-validated `.paa/policy.yaml` or equivalent only after policy semantics stabilize. It should declare:
- policy version;
- allowed harness identities/versions;
- required capture tier;
- approved signer trust roots;
- required tests and commands;
- file/path exclusions;
- approval requirements;
- maximum run/resource budgets;
- retention/export settings.

The file cannot grant more authority than the local runtime or CI runner actually possesses. Unknown keys and unsupported capabilities must be refused, not ignored.

#### P1.3 Reviewer report format

Produce:
- CLI text summary;
- JSON schema for CI and tooling;
- Markdown summary for PR body/comment.

Do not build a new web app to display these formats in P1.

#### P1.4 Independent review stage

Allow a second harness or deterministic analyzer to inspect the exact final diff and return structured findings. The review result is evidence, not authorization to merge. A model cannot convert a failing test or denied action into a pass.

#### P1.5 Evidence quality and cost metrics

Measure:
- mediation coverage;
- missing/unknown outcomes;
- verification completeness;
- false blocks;
- test/analysis execution time;
- review time and investigation time in pilot workflows.

### P2: conditional on paid demand

- Authenticated organization identities and OIDC/Sigstore-backed provenance.
- Team policy distribution and central signer trust management.
- Team audit retention and controlled artifact storage.
- Hosted run index/control plane, only if local + CI workflows create demand.
- Self-hosted worker fleet or remote execution only if pilot users need it.
- Additional source integrations (GitLab, Azure DevOps, Linear, Slack) based on actual design partners.
- Enterprise SSO, RBAC, retention and analytics after a credible team model exists.

---

## 6. Required operator experience

### 6.1 First-run path

A new user should be able to:
1. Install PAA.
2. Run `paa init` and `paa doctor`.
3. Select a supported harness and repository.
4. Start a run under the default safe profile.
5. View the actual capture tier and sandbox facts.
6. Produce a bundle.
7. Verify the bundle locally or on another machine.

**Target onboarding objective:** first valid bundle in under 10 minutes on a supported machine. This is a product target to test, not a current measured result.

### 6.2 Run summary

A completed run summary must show, in this order:
1. Outcome and run ID.
2. Repository and final commit/diff identity.
3. Mandate basis and requester assurance.
4. Policy profile/version.
5. Harness name/version and sandbox backend/level.
6. Capture tier and mediation coverage.
7. Changes detected.
8. Commands/tests and exact exit statuses.
9. Approvals and policy denials.
10. Unknown/missing evidence.
11. Bundle location, digest and signer/trust status.

A user should not have to read 1,000 lines of logs to understand whether a run is acceptable.

### 6.3 Report states

Use unambiguous states:
- `VERIFIED`: integrity and all configured evidence requirements pass.
- `VERIFIED_WITH_WARNINGS`: integrity holds but some optional evidence is missing or the run is T1-only.
- `POLICY_REJECTED`: a required action was denied or a policy condition failed.
- `INCOMPLETE`: required evidence is missing.
- `UNKNOWN_OUTCOME`: a side effect may have occurred and cannot be reconciled.
- `INVALID`: signature, schema, chain, digest or consistency check fails.

No single green “success” badge should hide a T1-only capture or an unresolved external action.

---

## 7. Architecture and component responsibilities

### 7.1 Reuse existing architecture

Do not replace:
- `Runtime` composition root;
- ledger/event/replay/recovery model;
- mandates and deterministic policy;
- sandbox interface and typed capability facade;
- recorder/proxy/observer pipeline;
- attested-bundle builder and standalone verifier;
- `paa thread` handoff;
- ACP/MCP surfaces;
- pipeline package and evaluation seams.

### 7.2 Target flow

```text
Developer / CI / supported event source
          |
          v
CLI / GitHub Action / narrow adapters
          |
          v
Task + explicit mandate + repository identity
          |
          v
Runtime policy + capability grant
          |
          v
Ledger: intent and policy before effect
          |
          v
Sandbox session + supported harness
          |                   \
          |                    \-- MCP proxy: T2 mediated calls/results
          |
          +-- observer: T1 transcript / manifest / Git deltas
          |
          v
Evidence normalizer + deterministic checks
          |
          v
Existing attested-bundle builder and verifier
          |
          +--> CLI reviewer report
          +--> offline verification
          +--> GitHub Action / PR check
```

### 7.3 Component ownership

| Component | Owns | Must not own |
|---|---|---|
| CLI adapters | Parse user intent, select workspace/harness, display outcome | Authorization logic duplicated outside runtime |
| Runtime | Composition, task lifecycle, policy/capability wiring | Agent-specific hidden state |
| Mandate service | Request basis, scope, policy digest, requester assurance | Authentication claims it cannot prove |
| Policy engine | Deterministic allow/deny/ask decision | Natural-language or model-generated authority |
| Ledger | Durable event truth and replay | Re-executing side effects during replay |
| Sandbox | Enforced process/workspace/resource boundary | Claims about guarantees not provided by backend |
| Recorder/proxy | T2 call/result stream when calls use proxy | Inferring unobserved calls |
| Observer | T1 workspace/transcript/Git evidence | Labeling T1 events as T2 |
| Evidence builder | Normalize existing records into portable artifacts | Changing the meaning of source evidence |
| Verifier | Read-only integrity/consistency/policy checks | Executing artifact code or trusting a run-time model |
| GitHub Action | Verify artifact and render CI result | Automatic merge or elevated repository access |
| Evaluation harness | Deterministic benchmark execution and results | Hidden reference data disclosure or model-only judging |

### 7.4 Extension strategy

- Reuse MCP and ACP as interaction seams.
- Reuse `paa-pipeline/1` for staged procedures.
- Add explicit harness adapters only for real, named use cases.
- Keep integrations out of the trusted core.
- Require extensions to tighten policy, not widen it.
- Require all non-deterministic outputs to be recorded as data.
- Version event and artifact contracts before encouraging third-party dependencies.
- Do not extract another generalized adapter abstraction until at least three concrete integrations prove the interface.

---

## 8. Security, privacy and reliability requirements

### 8.1 Threat model

Assume:
- an agent can be prompt-injected;
- repository content, issue text, package metadata, tool results and external MCP responses are untrusted;
- a harness may make direct system calls or launch child processes;
- a harness may bypass the PAA proxy;
- an extension package may be malicious;
- the process may crash between an external action and its acknowledgement;
- a local user may supply an incorrect identity or key;
- a bundle may be maliciously constructed or oversized;
- a CI artifact may come from an untrusted fork or workflow.

Protect:
- files outside the authorized workspace;
- credentials and environment secrets;
- signing keys and policy configuration;
- ledger integrity and replay behavior;
- package installation and execution;
- CI trust decisions and repository credentials;
- accuracy of capture-tier labels and report states.

### 8.2 Security requirements

1. **Default deny for privileged actions.** Unknown tool names, unsupported actions, schema mismatch and unavailable policy dependencies refuse.
2. **Workspace jail.** Resolve symlinks and path traversal before access; test Windows drive/UNC paths and POSIX symlink attacks.
3. **Process tree lifecycle.** Timeout/cancel kills the whole child tree and records signal/timeout status.
4. **Secret minimization.** The agent must not receive signing private keys, GitHub write tokens or unrelated environment secrets.
5. **Credential broker.** If a provider needs credentials, expose narrowly scoped operations; do not place raw long-lived credentials in prompts or task context.
6. **Network posture.** Show whether network egress is allowed, blocked or unknown. Process-level sandbox does not equal network isolation.
7. **Safe verifier.** Bound compressed size, decompressed size, number of entries, path depth, JSON depth and string lengths. Never execute archive content.
8. **Signature trust.** Bind signature to artifact identity and schema; distinguish key possession, authenticated signer identity and organizational authorization.
9. **Key lifecycle.** Document generation, permissions, backup, rotation, revocation and trust-root distribution. A user's local private key is not automatically an enterprise identity.
10. **Audit completeness.** Every fallback and missing boundary is rendered as a warning or refusal.
11. **No silent resumption.** Unknown outcome after non-idempotent side effect triggers reconciliation or human decision, never blind retry.
12. **No automatic merge.** CI verification and repository branch protection stay separate from PAA task authorization.

### 8.3 Reliability requirements

- Ledger event before each managed effect.
- Idempotency key includes attempt/discriminator wherever a repeated operation is distinct.
- Replay reconstructs state and does not repeat side effects.
- Side-effect outcomes distinguish completed, failed, compensated, unresolved and unknown.
- Each effect belongs to a task/harness/workspace/capability scope.
- Workspace rollback only occurs after digest verification and only for eligible file effects.
- External effects default to irreversible/unresolved unless a specific reconciliation or compensation contract exists.
- `paa doctor` states actual backends and probe health.
- Schema migrations remain parity-checked across SQLite and PostgreSQL.

### 8.4 Privacy requirements

- Local data remains local by default.
- Export is explicit and limited to the evidence artifact fields selected by the user.
- Never include secret values in transcript excerpts, command evidence or PR comments.
- Support redaction before signing, while making it clear that redaction changes the evidence set.
- The bundle should document omissions and redactions; absence is not silently treated as proof of no activity.
- Hosted storage, if later introduced, needs retention, deletion, encryption, access logging and data-processing policy before launch.

---

## 9. Commercial and distribution specification

### 9.1 Packaging sequence

1. **Open-source local runtime:** core CLI, local capture, policy and offline verifier.
2. **CI distribution:** GitHub Action and verifier policy pack.
3. **Team product:** authenticated signer identity, shared repository policy, trust-root management, audit exports, organization controls.
4. **Hosted control plane (conditional):** index metadata and status only; avoid centralizing source code, raw prompts or credentials unless customers explicitly need it.
5. **Enterprise deployment (conditional):** self-hosted or customer-managed storage, SSO, RBAC, retention and formal security review.

### 9.2 Monetization hypothesis

Keep individual local use free or open-source. Candidate paid value:
- team-wide CI policy and required checks;
- authenticated identities and signer trust management;
- shared policy profiles and version distribution;
- audit retention and export;
- organization-level evidence/search/reporting;
- self-hosted deployment and support.

Do not charge primarily for model inference. PAA's differentiation is to be independent of model provider and to work with customer BYOK or local models.

No price is recommended as final before paid pilots. Test a per-seat team plan and a per-repository or per-verified-run plan against actual budgets and usage. Avoid charging both dimensions until there is clear reason; complex usage meters can undermine the simple assurance value proposition.

### 9.3 Distribution

- CLI package registries and GitHub repository examples;
- GitHub Action Marketplace after the action is stable and security-reviewed;
- harness-specific install guides;
- sample PRs showing exactly what a verified and incomplete bundle look like;
- small-team pilot program;
- partnerships with internal developer platform and security engineering communities.

---

## 10. Product acceptance criteria

The first product is ready for a public pilot only when all items below are satisfied:

- [ ] A real, named coding harness completes a task in a real repository under PAA.
- [ ] A run is recorded with explicit mandate and policy digest.
- [ ] T2 mediation events are proven to flow through the proxy; bypass is clearly labelled T1.
- [ ] A forced process kill leaves a valid partial/final record and a truthful outcome classification.
- [ ] The final diff/commit and test evidence are bound to the bundle.
- [ ] The bundle is verified on a clean machine with no settings, network or model dependency.
- [ ] Modifying any signed byte causes verification failure.
- [ ] A non-cooperating harness cannot be misreported as fully mediated.
- [ ] Sandbox facts state actual isolation and network posture.
- [ ] At least one reviewer who did not operate the run can understand the evidence and missing information.
- [ ] One pilot team uses PAA on recurring changes for at least two weeks.
- [ ] Review or investigation time is measured against a baseline.
- [ ] Product claims, README and docs match what the code and tests actually prove.

### Decision gate

Do not expand into multi-user SaaS or broad factory orchestration until at least two design-partner teams use the evidence workflow repeatedly and one is willing to pay for continued use. This is a proposed kill gate, not a claim that two pilots alone establish product-market fit.

---

## 11. Open decisions that require an owner

These are not questions that an implementation agent should silently settle:

1. **Initial harness:** Which actual harness is used most by target pilot teams? Choose by user evidence, not developer preference.
2. **Signing trust model:** Are keys user-managed, organization-managed, or identity-backed through OIDC/Sigstore? Local signatures alone do not solve team identity.
3. **Required capture tier:** Does a team accept T1 for some workflows, or require T2 mediation for privileged changes?
4. **Repository identity:** Which Git remotes, forks, worktrees and submodules define the authoritative repository identity?
5. **Required checks:** Which tests/lint/security checks are required, and who controls their command and version?
6. **Retention:** How long should records and artifacts remain locally and in CI?
7. **Redaction:** Which transcript/output classes are excluded before signing, and how is that disclosed?
8. **Remote execution:** Does a pilot actually require cloud execution, or is local runner + CI sufficient?
9. **Buyer:** Developer productivity, platform engineering, security, or engineering management? The first budget owner determines the paid product.

---

## 12. Reference material

### PAA implementation

- [README](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/README.md)
- [Documentation index](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/docs/README.md)
- [Runtime composition root](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/runtime.py)
- [Mandate model](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/ledger/mandate.py)
- [Recorder core](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/recorder/core.py)
- [Harness adapters and evaluation](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/src/paa/evals/harnesses.py)
- [Attested bundle specification](https://github.com/devansh1012007/Personal_AI_Automations_OS/blob/5e28be48c0b29ea7bbf744658c4985c8619f46f6/docs/interfaces/attested-bundle-spec.md)

### Warp and adjacent standards

- [Warp Agents](https://docs.warp.dev/agents/)
- [Warp Agent CLI](https://docs.warp.dev/agents/cli/)
- [Warp Factories and Blueprints](https://docs.warp.dev/factories/)
- [Warp Triggers](https://docs.warp.dev/platform/triggers/)
- [Warp pricing](https://www.warp.dev/pricing)
- [in-toto](https://in-toto.io/docs/getting-started/)
- [Sigstore/Cosign verification](https://docs.sigstore.dev/cosign/verifying/verify/)
- [Open Policy Agent](https://www.openpolicyagent.org/docs)
- [Cedar policy language](https://docs.cedarpolicy.com/)
- [Temporal durable execution](https://docs.temporal.io/durable-execution)


---

## 13. Competitive boundary: HumanLayer and the collaboration layer

The current HumanLayer product is a multiplayer coding-agent workspace with task grouping, multi-session workflows, collaborative plans/design artifacts, worktrees, remote daemons, approvals and live session visibility. These capabilities are a useful product reference, but they are not the primary PAA product.

### 13.1 PAA's role relative to HumanLayer-like platforms

| Concern | Workspace/orchestration platform (e.g. HumanLayer) | PAA |
|---|---|---|
| Task intake and team collaboration | Owns tasks, users, comments, sessions and workstreams | Accepts a scoped task/mandate or an execution ticket |
| Planning and workflow UX | Owns research/design/plan checkpoints and interactive artifact reviews | Supplies a deterministic execution/policy boundary and records selected artifacts as evidence |
| Agent process lifecycle | Launches and coordinates supported agent sessions on local/remote daemons | Contains and observes the work for which PAA is explicitly responsible |
| Permission prompts | Presents harness-native approvals to users | Applies deterministic policy and scoped capability checks; a user approval cannot bypass hard limits |
| Session visibility | Presents live prompts, tool calls, status and diffs | Records mediated events and observed effects with explicit capture-tier semantics |
| Verification | May show tests, diffs and agent-reported results | Verifies artifact integrity, evidence binding and declared requirements independently |
| Team experience | Owns multi-user UI and collaboration | Exposes stable interfaces and portable bundles for workspace/CI consumers |

PAA should be usable underneath or alongside a team workspace. It should not require customers to abandon their task system or adopt a second collaboration UI.

### 13.2 Integration requirement, not an assumed compatibility claim

HumanLayer's public architecture includes plugins and daemon-launched sessions. Its Claude Code plugin can mirror prompts, tool calls/results and approval requests. That creates a plausible integration experiment, but it does not prove that PAA can transparently mediate all actions inside a HumanLayer-managed daemon.

The first integration spike must establish:
- which exact HumanLayer launch/plugin path is used;
- whether PAA can wrap the process or only observe hooks;
- which calls can be routed through PAA's MCP proxy;
- which filesystem/network operations remain outside that proxy;
- whether double supervision changes cancellation, process ownership or session resume;
- how T1/T2 coverage is reported without interfering with HumanLayer's own permission UX.

Do not advertise a HumanLayer integration until those questions are answered by a real, version-pinned test.

### 13.3 Features PAA should deliberately defer

Do not build a full collaborative agent IDE, multiplayer prompt editor, mobile/web session console, remote daemon fleet, shared design-document editor or an alternative RPI workflow platform in the first product phases. These features are expensive, push PAA into a crowded category, and do not strengthen its primary assurance claim.

PAA may adopt artifact/checkpoint concepts through its existing thread and pipeline abstractions, but should expose a small reviewer/evidence view rather than rebuild a team workspace.

### 13.4 Competitive and ecosystem neutrality

PAA's evidence contract should be independent of the orchestrator that starts a run. A HumanLayer-like platform, Warp, Factory, Claude Code, Codex, OpenCode or a custom harness may initiate work. PAA only claims authority, containment or mediation for effects that cross a boundary it actually controls.

The system must not infer “fully mediated” from the fact that an adapter or workspace platform launched the process.
