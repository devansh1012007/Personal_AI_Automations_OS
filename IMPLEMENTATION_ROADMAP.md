# PAA Implementation Roadmap

**Date:** 2026-12-04  
**Starting point:** Repository `main` at `5e28be48c0b29ea7bbf744658c4985c8619f46f6`.  
**Roadmap type:** Sequenced, testable product delivery plan.  
**Status:** Proposed. Items are not marked complete merely because a design or existing partial component exists.

---

## 1. Execution strategy

Build one customer-valued workflow, measure it with real users, and expand only when the evidence justifies the next layer.

**Target sequence:**

1. Verify what is already implemented and correct the docs.
2. Prove one real coding harness can run under PAA with truthful evidence.
3. Make the evidence bundle useful to an independent reviewer.
4. Verify the bundle in GitHub CI.
5. Measure real harnesses and customer outcomes.
6. Add authenticated team policy only after paid demand exists.
7. Consider hosted infrastructure only when customers require it.

The repository's existing architecture is the implementation base. Do not start a rewrite or add a distributed service stack as a prerequisite.

### Delivery rules

- Work in a topic branch; never commit directly to `main`.
- One atomic phase/PR should have one observable outcome.
- Before a coder changes code, read the affected modules, tests, schema/ADR, and call graph.
- Record the dependency and blast-radius map in the PR description.
- Ask the product owner before deleting behavior, changing a security guarantee, changing artifact semantics, or taking an irreversible product decision.
- Prefer existing components and protocols; do not create new abstractions from one use case.
- Every implementation PR gets an independent code review and a test review.
- Reviewers must verify that tests fail when the new behavior is removed or broken.
- Run focused tests, then Ruff, mypy and the full pytest gate from `AGENTS.md`.
- Report environment-gated tests separately. Do not turn an unavailable dependency into a successful test claim.
- Update docs in the same phase as behavior changes.
- Do not mark a phase complete until acceptance criteria and verification evidence are recorded.

---

## 2. Current baseline and readiness

### 2.1 Repository facts

The current repository already contains a substantial local runtime, append-only ledger, mandates, deterministic policy, pluggable sandbox, CLI/TUI/API surfaces, MCP/ACP, recorder/proxy, T1 observer, signed attested bundle and standalone verifier, thread handoff, pipeline packages, evaluation seams and operational instrumentation.

The latest W9B record describes a local full suite of 5,630 passed, 246 environment-gated skips, and 1 xfailed; zero Ruff findings; and zero mypy errors across 255 files. GitHub Actions run `46450751684` on commit `e4857a083adad024d2f3348bc8cae7c6a38271a8` is recorded as successful for the minimal, dev, all, status and image-separation jobs.

This is the repository's recorded baseline, not a fresh test run in this task. The environment used for this analysis could not clone GitHub and did not run the suite. The live Docker deployment path still requires real operator evidence beyond mocked harness tests.

### 2.2 Primary gaps

1. Older architecture/roadmap/vision docs conflict with the latest implementation docs and code.
2. The cross-harness evaluation adapters in source are scripted fakes, not actual model-backed production harnesses.
3. Real-harness mediation coverage and bypass rates are unproven.
4. The strongest user-facing output (portable bundle and reviewer report) needs validation with independent reviewers.
5. Team identity is not authenticated; requester identity is explicitly asserted.
6. Current single-user/local design is not yet a multi-tenant enterprise product.
7. Subprocess sandbox guarantees must not be presented as VM isolation or network filtering.
8. No measured review-time improvement or willingness-to-pay evidence is established by repository tests.

---

## 3. Phase 0 — Product and implementation truth

**Priority:** P0  
**Estimated effort:** 2–4 days  
**Goal:** Ensure the team knows exactly what is already shipped and validate the problem with target users before adding more platform surface.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P0.1 | Source-map the golden path from CLI invocation to recorder, proxy, observer, bundle and verifier | None | Diagram and file/line map cite actual call sites; all unsupported/stale claims are marked |
| P0.2 | Compare docs with current code and CI state | P0.1 | Every “built/planned/not built” statement has a source or is explicitly labelled a hypothesis |
| P0.3 | Interview 5–8 developers/reviewers from teams using coding agents | None | Record current workflow, pain events, frequency, workaround, buyer, budget source and objection; no leading “would you use” questions |
| P0.4 | Run an unmodified PAA demo on one real repository | P0.1 | Capture initial state, run, final diff, recorder and verifier output; log all failures and manual steps |
| P0.5 | Define success baselines for review and investigation | P0.3, P0.4 | Baseline time and task class are recorded; metrics can be repeated for PAA runs |

### Exit gate

Proceed only if interviews reveal recurring pain tied to verification/provenance/review and the unmodified product can produce a meaningful artifact for a real change. Otherwise revise the product thesis before code expansion.

**Do not:** add integrations, SaaS, or a dashboard in this phase.

---

## 4. Phase 1 — One real harness, one trustworthy run

**Priority:** P0  
**Estimated effort:** 1–2 weeks  
**Goal:** Complete the first real, end-to-end supported harness path.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P1.1 | Select one real harness with a design partner | P0 exit | Harness and target versions are named; selection is based on actual use and interception feasibility |
| P1.2 | Audit recorder/proxy/harness lifecycle and known bypasses | P1.1 | Written boundary map: mediated calls, observed effects, direct child process behavior, environment and credential exposure |
| P1.3 | Add a minimal named harness adapter | P1.2 | Adapter launches the pinned harness in the chosen workspace; environment allowlist; timeout/cancel; no secret leakage |
| P1.4 | Configure the harness to use the PAA MCP proxy | P1.3 | At least one real tool operation is recorded through the proxy and denied when policy refuses |
| P1.5 | Add explicit T1-only behavior for non-cooperating paths | P1.2 | Proxy bypass cannot be mislabeled as T2; report names what could not be mediated |
| P1.6 | Bind workspace and Git before/after evidence | P1.3 | Run records initial/final Git identity, manifest diff, changed files and outcome classification |
| P1.7 | Exercise crash, timeout and cancellation | P1.3–P1.6 | Self-SIGKILL, timeout, malformed proxy request, partial write and host interruption lead to deterministic records and no blind retry |
| P1.8 | Execute a real repository task with a real model-backed harness | P1.1–P1.7 | Reproducible run report, source evidence, test results, environment notes and known failure modes are committed as an example |

### Required tests

- proxy allowed / denied / ask-unattended-denied;
- proxy malformed request and malformed result;
- path traversal / symlink / absolute path;
- workspace escape attempts;
- process tree kill and wall-clock timeout;
- direct command that bypasses proxy;
- non-zero test exit;
- file added/removed/renamed;
- Git HEAD changes mid-run;
- torn record tail;
- child crash after possible external action;
- secret redaction and environment allowlist.

### Exit gate

A real harness must complete at least one task with a verifiable bundle. The artifact must distinguish T2 calls from T1 observations and unknown outcomes. A scripted fake is not sufficient to pass this phase.

---

## 5. Phase 2 — Reviewer-grade evidence and verifier contract

**Priority:** P0  
**Estimated effort:** 1 week  
**Goal:** Make the artifact independently useful, not just technically valid.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P2.1 | Audit the current attested bundle spec against the product promise | Phase 1 | List all signed fields, referenced blobs, optional evidence and trust assumptions |
| P2.2 | Bind test evidence to exact repository/diff/commit identity | P2.1 | Verifier detects a test record bound to another revision or workspace digest |
| P2.3 | Standardize verifier machine-readable output and exit states | P2.1 | Valid, warning, incomplete, invalid, rejected and unknown are distinguishable |
| P2.4 | Harden archive/schema parsing | P2.1 | Hostile size, path traversal, symlink, duplicate key, invalid encoding, algorithm confusion and decompression tests pass |
| P2.5 | Verify artifact without settings/network/model | P2.3, P2.4 | Clean machine with minimal install verifies a bundle offline and read-only |
| P2.6 | Improve concise CLI reviewer summary | P2.3 | Summary shows mandate, policy, repository/diff, harness, capture tier, sandbox facts, test results, approvals and gaps |
| P2.7 | Red-team trust semantics | P2.1–P2.6 | Independent reviewer confirms signature, identity, mediation and evidence completeness are not conflated |

### Exit gate

An independent reviewer can answer what happened, what was authorized, what evidence is reliable, and what remains unknown without reading the raw transcript. Modifying a signed byte must fail verification. No archive content is executed.

---

## 6. Phase 3 — GitHub CI evidence verification

**Priority:** P0/P1  
**Estimated effort:** 4–7 days  
**Goal:** Put the artifact into the existing PR workflow.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P3.1 | Define repository trust policy file | Phase 2 | Schema includes trusted keys, required capture tier, repository binding, required commands and policy version; unknown keys fail |
| P3.2 | Build a pinned GitHub Action around standalone verifier | P3.1 | Runs on pull_request/workflow artifact; no PAA cloud account needed |
| P3.3 | Bind evidence to PR HEAD and repository | P3.2 | A bundle for another repo, branch or commit is rejected |
| P3.4 | Publish PR summary/check | P3.2 | Concise output contains verifier state, tests, capture tier and gaps |
| P3.5 | Harden token/fork workflow | P3.2 | Read-only permissions by default; fork artifact is treated as untrusted; summary write permissions are minimal |
| P3.6 | Add end-to-end fixture repository | P3.2–P3.5 | CI proves valid, invalid, warning and policy-rejected examples |

### Exit gate

One pilot repository uses the Action on a real PR and keeps it enabled for at least two weeks. Do not build a hosted GitHub App until a customer demonstrates that the Action is insufficient.

---

## 7. Phase 4 — Real evaluation and measurable utility

**Priority:** P1  
**Estimated effort:** 1–2 weeks, then ongoing  
**Goal:** Establish whether PAA reduces risk/review cost and which harnesses are worth supporting.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P4.1 | Expand existing eval task corpus | Phase 1 | Include code correctness, test omission, forbidden path, extra artifact, unapproved command, proxy bypass and crash tasks |
| P4.2 | Add second real harness adapter | Phase 1 | Version-pinned real harness; same workspace/task/policy; mediation labels verified |
| P4.3 | Add run cost/latency instrumentation | P4.1 | Cost and time reported with provider/source and missing values explicit |
| P4.4 | Produce comparable harness report | P4.1–P4.3 | Deterministic success, test pass, security/policy compliance, mediation coverage, evidence completeness and time/cost per task |
| P4.5 | Pilot with 3–5 teams | Phase 3 | Repeated use on real agent PRs, baseline review time and reviewer feedback captured |
| P4.6 | Evaluate willingness to pay | P4.5 | At least one buyer accepts a paid pilot or states an actual procurement path/budget; no pricing validated by a survey alone |

### Exit gate

The data must show that reviewers use PAA evidence and it reduces review/investigation effort or enables safer autonomy. If PAA adds more friction than value, simplify the workflow or change positioning.

---

## 8. Phase 5 — Team identity and policy (conditional)

**Priority:** P2  
**Estimated effort:** 2–4+ weeks; depends on buyer requirements  
**Goal:** Move from a trusted local single-user tool to a real team assurance system.

### Atomic tasks

| ID | Task | Dependencies | Acceptance criteria |
|---|---|---|---|
| P5.1 | Define authenticated principal and role model | Paid team demand | Requester, executor, signer and approver are distinct principals |
| P5.2 | Add OIDC identity validation | P5.1 | Token issuer, audience, signature, expiry and identity claims validated; fail closed |
| P5.3 | Bind signer identity to trust policy | P5.1, P5.2 | Offline verifier can check trusted identity and repository scope |
| P5.4 | Add organization/repository scope separation | P5.1 | Cross-org/cross-repository access tests prove denial |
| P5.5 | Add shared policy distribution and signed versions | P5.1–P5.4 | Policy change is versioned and immutable for an existing run |
| P5.6 | Add key rotation/revocation and audit exports | P5.3 | Old bundles remain verifiable with historical trust policy; revoked signer behavior is explicit |
| P5.7 | Retention/deletion controls | Buyer requirement | Data retention, deletion and export behavior is tested and documented |

### Exit gate

A paying design partner uses authenticated identity and organization policy in production. No broad claim of compliance readiness without an independent security review.

---

## 9. Phase 6 — Hosted control plane (conditional)

**Priority:** P2/P3  
**Estimated effort:** 4–8+ weeks, not estimable until requirements stabilize  
**Goal:** Add a hosted index or management plane only if customers need one.

### Possible scope

- organization and repository registry;
- signer/trust-root and policy distribution;
- metadata index and evidence lookup;
- run status and operational metrics;
- customer-managed storage or self-hosted verifier;
- SSO/RBAC and audit export.

### Explicit exclusions unless demanded

- central storage of source code and full prompts by default;
- hosted model inference;
- large cloud-agent fleet;
- broad automation marketplace;
- general-purpose workflow editor.

### Exit gate

At least two paid teams request the same hosted capability and have budget for it; self-hosting/local operation remains a viable product path.

---

## 10. Cross-cutting engineering work

These requirements apply to every phase.

### 10.1 Security review

- threat model updated when new adapters or network paths are added;
- malicious repo/issue/tool output test;
- permission escalation test;
- secret-handling test;
- sandbox escape and process tree test;
- artifact parser fuzz/hostile corpus;
- signing key protection review;
- CI permissions and fork PR review.

### 10.2 Reliability

- every side effect has pre-effect intent and durable identity;
- unknown outcomes are not retried automatically;
- crash recovery is tested with process kills and restart;
- test evidence is bound to exact input revision;
- schemas are versioned and backward-compatible;
- actual backend degradation is named;
- no silent fallback crosses a security boundary.

### 10.3 Documentation

- source links point to current code;
- current vs planned vs experimental is explicit;
- test results include commit, environment and skips;
- user-facing limitations are documented at the command that exposes them;
- each feature has one canonical spec/ADR rather than multiple conflicting copies.

### 10.4 Independent review template

Every PR review must answer:

1. What behavior changed?
2. Which files and downstream components are affected?
3. Did the implementation reuse the correct existing boundary?
4. Are permission/identity/evidence semantics preserved?
5. Does a regression test fail if the feature is removed?
6. Are failure, timeout, cancellation and crash cases tested?
7. Do full Ruff, mypy and pytest gates pass?
8. Are environment-gated tests reported honestly?
9. Do schema parity and artifact compatibility hold?
10. Are docs and claims updated?
11. Are there unrequested deletes, broad refactors or unapproved product choices?

---

## 11. Priority matrix

| Work | Priority | Why |
|---|---|---|
| Verify actual current run/bundle path | P0 | Foundation for every product claim |
| Real harness adapter and integration test | P0 | Removes the biggest proof gap |
| Honest T1/T2 and sandbox reporting | P0 | Protects trust and prevents misleading claims |
| Independent verifier and test binding | P0 | Turns implementation into a customer-visible artifact |
| GitHub Action | P0/P1 | Embeds the product in the PR workflow |
| Reviewer-facing report | P0/P1 | Makes evidence usable without a new UI |
| Real-harness evaluation | P1 | Shows product quality against real alternatives |
| Policy profiles/repository policy file | P1 | Makes governance repeatable |
| Second harness | P1 | Tests neutrality and retention |
| Authenticated team identity | P2 | Requires buyer demand and deeper security design |
| Hosted control plane | P2/P3 | Adds operating cost and trust surface; not required to prove local value |
| Multi-channel triggers | P3 | Integration breadth before core value is validated |
| Public marketplace economy | P3 | No evidence this is the first buyer problem |

---

## 12. Kill criteria and pivot logic

Do not keep building because the architecture is elegant. Use explicit decision gates:

| Observation | Decision |
|---|---|
| Real harness actions mostly bypass PAA and cannot be mediated reliably | Reposition as a weaker evidence observer, or choose a better-supported harness; do not promise full control |
| Reviewers ignore bundle and prefer raw PR/CI | Simplify report or stop the evidence-first product thesis |
| Bundle adds review time without lowering investigation time or risk | Rework artifact UX and requirements before team features |
| Only individual hobby users adopt and none pays | Keep it as an open-source tool or refocus on an adjacent developer workflow |
| Customers only want better autonomous coding, not assurance | Do not compete head-on with established agent platforms; reconsider the market |
| Teams want policy but do not trust asserted identity | Prioritize OIDC/signing trust before governance features |
| CI action solves the need without a hosted service | Keep PAA local + CI; do not create a SaaS backend |
| More than one buyer asks for audit indexing/retention and accepts paid terms | Validate hosted control-plane scope with a narrowly defined pilot |

---

## 13. Definition of done

A phase is complete only when:
- implementation and docs are merged to the topic branch;
- acceptance criteria have concrete evidence;
- focused and full tests pass in the supported environment;
- independent reviewer has no unresolved blocking finding;
- limitations are documented and surfaced to the user;
- the roadmap status is updated with commit/test evidence.

**A code path existing, a unit test passing, or a planned interface being documented is not sufficient to mark a customer workflow complete.**


---

## 14. HumanLayer interoperability and workflow lessons

HumanLayer is a high-value reference for task/session organization, collaborative design artifacts, RPI/QRSPI checkpoints, worktree management and live approval UX. It is not a reason to redirect PAA into building a full coding-agent IDE.

### H14.1 Product comparison validation (research only)

**Acceptance criteria**
- Compare PAA's current CLI/threads/pipelines/record/attest flow against HumanLayer's task/session/artifact model.
- Write down which PAA user journeys genuinely require collaboration versus portable assurance.
- Keep the product boundary explicit: workspace owns team collaboration; PAA owns managed execution assurance.
- Do not add UI or collaboration services in this task.

### H14.2 HumanLayer/Factory interoperability spike (conditional, 2–4 days)

**Dependencies:** P1 real-harness adapter and a version-pinned HumanLayer test environment.

**Experiment**
1. Start a supported coding-agent session through a HumanLayer-managed local or remote daemon.
2. Evaluate one supported integration path: process wrapper, supported plugin/hook, or PAA MCP proxy configuration.
3. Run one benign file-edit/test task and one policy-denied task.
4. Capture before/after Git state and PAA record.
5. Identify every action that crossed the PAA proxy and every effect seen only as T1.
6. Kill or disconnect the process and test cancellation/unknown-outcome classification.
7. Verify the resulting bundle independently.

**Acceptance**
- The integration report names exact product/CLI/plugin versions.
- PAA's mediation coverage is measured and labelled honestly.
- HumanLayer's own approval UI cannot override a PAA hard deny.
- No claim of complete mediation is made unless the evidence supports it.
- If double-supervision breaks lifecycle semantics or the useful boundary coverage is too low, stop the adapter experiment and support PAA standalone instead.

### H14.3 Adopt workflow mechanics without rebuilding the workbench

Add to the PAA product backlog only if pilot users validate the need:
- task-level grouping of related PAA thread segments;
- a small set of versioned research/design/plan artifacts;
- comment/decision records associated with those artifacts;
- explicit human-owned checkpoints before execution;
- links between task/workspace, PAA run and final attested bundle.

**Acceptance:** the existing thread/pipeline/ledger abstractions are reused; no separate workflow DSL, collaboration database or web app is created just to imitate HumanLayer.

### H14.4 Commercial-status note

HumanLayer announced its move to Factory on November 4, 2026. Its November 22 release notes say HumanLayer Cloud is shutting down and new-organization creation is blocked. Its hosted pricing page still displays paid tiers, so the page must not be treated as a reliable live offer. There is no exact cloud shutdown date in the reviewed official notice. Future competitive analysis should include Factory's incorporation of HumanLayer's multiplayer workflows.
