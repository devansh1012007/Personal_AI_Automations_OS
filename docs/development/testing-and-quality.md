# Testing PAA as a product

## Human-centred, end-to-end testing and quality instructions

This is the authoritative product-testing guide for PAA. It supplements the repository engineering rules in [AGENTS.md](../../AGENTS.md), the executable test configuration in [pyproject.toml](../../pyproject.toml), the [user guide](../user_guide.md), and the [CI workflow](../../.github/workflows/ci.yml).

The purpose is not to maximize a test count. The purpose is to establish, with reproducible evidence, that a real person can understand PAA, safely use its capabilities, recover from mistakes and interruptions, and trust what it says happened.

A green unit-test suite is necessary, but it is not proof that the product works well. A passing build does not prove that an onboarding flow is understandable, that a blocked action is explained, that a user can recover from a provider outage, that two interfaces behave consistently, or that a persisted task survives a restart. Test those things deliberately.

**Read this document whenever you change a user-visible feature, an interface, a workflow, a policy decision, persistence, an integration, or the way PAA reports success or failure.** For a change that crosses several subsystems, test the complete journey across those boundaries rather than testing each module in isolation.

---

## 1. The product contract: test what PAA actually ships

PAA is a local-first, event-sourced runtime for authority, evidence, and recoverable work across AI agents. Its central contract is:

- The append-only, hash-chained ledger is the source of truth.
- Models may propose work; deterministic policy decides what is permitted.
- Managed effects cross explicit permission and execution boundaries.
- The system records the authority and evidence behind actions.
- Recovery must be conservative and truthful. It must not invent a successful outcome or repeat an uncertain external side effect.
- Optional backends and integrations must report their actual state. A fallback must not be represented as the stronger backend it replaced.

Before writing a test, confirm the behavior against the current source, command help, module documentation, ADRs, and product/user documentation. The README and roadmap explain direction, but an aspirational statement is not proof that a capability is implemented.

### Current product surfaces to consider

Use this as a discovery checklist, not as a claim that every optional dependency or deployment configuration is available in every environment.

| Product area | User-facing ways to exercise it | Important quality question |
|---|---|---|
| First run and configuration | Installation, **paa init**, **paa version**, **paa doctor**, environment and .env settings | Can a new operator get to a correct, honest diagnosis without guessing? |
| Task lifecycle | **paa submit**, **paa run**, **paa status**, **paa ledger**, **paa recover** | Can a person submit, understand, inspect, and recover work? |
| Authority and consent | Runtime policy modes, coder session modes, allow/deny rules, **paa gate** | Does the system make the permission decision the operator expects, and explain it? |
| Chat and sessions | **paa chat**, plain chat, TUI chat, session and context behavior | Does conversation feel coherent while preserving session isolation and durable memory rules? |
| Memory and context | Signals, drain, facts, search, world model, context gathering, retention and curation | Is information captured, recalled, bounded, traceable, and handled according to policy? |
| Coder agent | **paa agent**, workspace tools, file operations, shell, git, hooks, sessions | Can users delegate real work without escaping permission, sandbox, or protected-path boundaries? |
| Models and providers | Local, OpenAI-compatible, Anthropic, Gemini, other registered providers, routing and escalation | Does provider selection, failure handling, structured output, and fallback remain predictable? |
| Sandbox and validation | Subprocess, WSL, Docker, dry-run, patch validation, AST/schema/workspace checks | Is the actual containment level reported honestly and enforced? |
| Storage and persistence | SQLite, PostgreSQL, vector, graph, queue, cold lake, blob and S3-compatible storage | Do backends preserve the same contract and survive failures? |
| API and daemon | Loopback FastAPI endpoints, background queue and maintenance loops | Can an external local client submit and inspect work while background processing remains reliable? |
| Skills and marketplace | Unified Skill Adapter, MCP/Claw Hub adapters, signed packages, install gates and publishing | Are third-party capabilities treated as untrusted until validated and authorized? |
| Pipelines | Built-in and composed pipelines, conformance, RPC and package flows | Does the declared workflow match what executes, and are failures understandable? |
| Harness interoperability | MCP server, ACP client/server surfaces, thread control plane and connectors | Can an external harness interoperate without bypassing PAA's policy and evidence boundary? |
| Evidence and review | **paa observe**, **paa record**, **paa attest**, **paa verify**, review/report and eval tooling | Can another person independently verify what ran, what changed, and which checks passed? |
| Effects and rollback | Effect classification, **paa rollback**, compensation and irreversible-effect reporting | Does PAA reverse only what it can prove reversible and report the rest honestly? |
| Backup and retention | Backup/restore, retention, snapshots, cold-lake lifecycle and cleanup | Can an operator preserve and restore the data they believe they are protecting? |
| Ambient automation | Triggers, intake guards, channel adapters, digests and notifications | Is proactive behavior opt-in, bounded, visible, and safe when enabled? |
| Observability and docs | Logs, metrics, tracing, execution runs, generated documentation site | Can an operator diagnose the system without leaking secrets or being misled? |
| Packaging and deployment | Editable install, CLI package, Docker/Compose and supported platform paths | Does the documented installation work in a clean environment? |

Some product directions are explicitly not current capabilities: a hosted multi-user service, a general web/mobile dashboard, voice or vision, and unrestricted execution of arbitrary third-party harnesses are not to be treated as shipped features unless the current source and release documentation say otherwise. Do not write tests that falsely imply these exist. Record them as roadmap or product gaps instead.

---

## 2. Test from the person's point of view

A good test starts with a goal a person would have, not with a private method name.

For every important scenario, answer these questions:

1. **Who is using PAA?** A first-time local user, a returning operator, a developer, an agent-harness integrator, or a cautious security-minded user?
2. **What are they trying to accomplish?** Phrase it as a normal task, such as “summarise these notes”, “inspect this task before approving it”, or “let the coding agent change one file in this workspace”.
3. **What do they know at the start?** Do not assume they understand ledger internals, provider terminology, sandbox levels, or the repository layout.
4. **What do they do?** Use the same command, API, TUI, or integration entry point a real user would use.
5. **What feedback do they receive?** Inspect prompts, progress messages, status output, exit codes, errors, and generated artifacts.
6. **Can they tell what happened?** Check both the visible result and the underlying task state, ledger, effect journal, or evidence bundle.
7. **What happens when something goes wrong?** The person must receive a truthful explanation and a practical next step.
8. **Can they recover?** Verify retry, resume, reject, inspect, restore, or safe-stop behavior where supported.
9. **What remains after restart?** Check persistence, session boundaries, replay, and derived indexes as applicable.
10. **Would a reasonable person trust the result?** There must be no false success, invisible permission change, unexplained data loss, or misleading claim of containment.

### Required user perspectives

Cover the perspectives relevant to the feature:

- **New user:** starts with a clean home directory, no API key, no existing database, and little knowledge of PAA.
- **Everyday operator:** returns to existing tasks, chat sessions, memory, and configuration; expects continuity and predictable defaults.
- **Power user/developer:** uses flags, automation, workspaces, APIs, scripts, multiple backends, and structured output.
- **Harness/integration developer:** connects through MCP, ACP, HTTP, skills, pipelines, or other supported adapters.
- **Safety-conscious operator:** expects clear consent, strict policy enforcement, secret hygiene, and honest containment.
- **User under stress:** has a slow terminal, an interrupted process, a provider outage, a confusing error, or an urgent need to know whether an action actually happened.

Do not only test the happy path with a developer who already knows the implementation.

### Human-centred acceptance rule

A scenario is not complete just because an internal function returned the expected value. The user must be able to:

- discover the next reasonable action;
- understand whether work is queued, running, awaiting approval, completed, failed, or safely parked;
- distinguish a warning from a failure and a real success from a partial result;
- understand what PAA did and did not do;
- locate the relevant task, session, evidence, or recovery information;
- correct a mistake without losing unrelated work;
- make an informed decision before an irreversible or external action.

Error messages should describe the problem in user language, identify the affected operation or resource, avoid exposing secrets, and provide a safe next step when one exists. Do not replace an actionable error with a generic “something went wrong”.

---

## 3. Test scenario design and evidence

For every critical workflow and every meaningful user-visible change, create or extend a scenario with this structure:

| Field | What to record |
|---|---|
| Scenario ID and title | Stable, searchable name describing the user's goal |
| Persona and job | Who is testing and what they are trying to accomplish |
| Starting state | PAA home, database, workspace, configuration, session and backend state |
| Preconditions | Required extras, service containers, environment variables and permissions |
| Steps | Exact commands, API requests, key presses or UI actions, in order |
| Expected user experience | Visible prompts, progress, messages, status, output and exit behavior |
| Expected system behavior | State transitions, policy verdict, events, persisted data and effects |
| Failure variant | A realistic mistake, missing dependency, denied action, timeout or interruption |
| Recovery expectation | What the user can safely do next and what state must remain |
| Evidence | Test name, captured output, relevant ledger/effect rows and artifact path |
| Result | Pass, fail, blocked, not run, or skipped, with a reason |

A test must assert the behavior it claims to cover. Examples:

- To prove that a policy block prevents a tool call, assert that the tool was never invoked and that the correct refusal was recorded. Checking only the rendered “blocked” string is insufficient.
- To prove restart recovery, use a real on-disk database, stop the process at a meaningful boundary, reopen it, run recovery, and inspect both the final state and event chain.
- To prove an evidence verifier rejects tampering, modify a byte or a semantically important claim and assert verification fails for the right reason.
- To prove two interfaces are consistent, perform equivalent actions through both interfaces and compare the user-visible result, authorization, persisted state, and ledger semantics.
- To prove an integration works, exercise its real protocol boundary. A mocked adapter unit test does not prove interoperability.

Prefer deterministic assertions over sleeps, arbitrary timing, or tests that pass only on one machine. Use polling with a bounded deadline for asynchronous work. Capture enough context to diagnose a failure without dumping secrets.

---

## 4. Test layers: use the right proof for the claim

Use multiple layers. A single layer cannot prove the entire product contract.

1. **Static and structural checks:** imports, formatting/lint, typing, dependency boundaries, documentation links, schemas, migration shape, forbidden imports, workflow configuration and packaging.
2. **Unit tests:** deterministic functions, parsing, validation, state transitions, policy rules, serializers and edge cases.
3. **Property-based tests:** invariants that must hold across broad or adversarial input spaces, such as bounded context, replay totality, confidence bounds, escaping and normalization.
4. **Contract tests:** provider, storage, queue, sandbox, blob-store, adapter, protocol and pipeline implementations must honor the same declared interface.
5. **Integration tests:** real combinations of the database, ledger, runtime, model seam, sandbox, queue, API and filesystem where those components meet.
6. **End-to-end tests:** a user enters through an actual supported interface and completes a useful workflow, including persistence and evidence.
7. **Exploratory/manual UX tests:** inspect the CLI/TUI in a real terminal, onboarding, confusing or interrupted flows, keyboard behavior, and the quality of messages.
8. **Resilience/security tests:** fault injection, tampering, concurrency, restart, boundary attacks and secret canaries.
9. **Operational tests:** install, package, start, stop, inspect, back up, restore and deploy using supported environments.

Use unit tests for fast feedback, but do not label a subsystem fully covered when its public integration path, real backend, or user workflow has never run.

### Fakes and real systems

- Use the repository's scripted model seam for deterministic agent tests. Assert the model calls and outputs that matter. Do not rely on an unpredictable live model to prove policy correctness.
- Keep deterministic policy independent of the model. A policy test should prove that the policy decision remains correct even when the model is unavailable or returns hostile suggestions.
- Use fakes only at boundaries where they make a condition controllable or genuinely cannot be reproduced. Explain why the fake is faithful.
- For persistence, recovery, concurrency, migrations and backend parity, use the real implementation and a disposable test database or service where practical.
- Do not fake the component whose behavior the test claims to prove.
- Keep a smaller number of high-value end-to-end tests that exercise real wiring; they complement, not replace, focused tests.

---

## 5. Core human journeys that must be covered

Run the journeys relevant to every affected subsystem. For broad releases and major product changes, run the full journey set, not merely the tests for the changed file.

### Journey A — First run without credentials

**Goal:** A new user installs PAA and understands whether it is ready.

1. Start with a clean, isolated PAA home and no provider keys.
2. Install using the documented developer setup.
3. Run **paa version**, **paa --help**, **paa init** where appropriate, and **paa doctor**.
4. Follow the local/offline quick-start path using only capabilities that are documented to work without a cloud key.
5. Submit a harmless, read-only task and inspect its status and ledger.
6. Restart the process and inspect the same task.

**Pass when:** installation and first-run commands are discoverable; defaults are accurately reported; the no-key path does not pretend a cloud provider is configured; the task's actual state is clear; no unrelated repository or user data is modified; diagnostics do not expose credentials.

**Failure variants:** missing optional extra, malformed setting, unwritable home directory, existing but incompatible database, incomplete initialization, wrong working directory for .env, and no writable workspace.

### Journey B — Configure and switch a model provider

**Goal:** A user can choose a supported provider and understand the result.

Exercise the providers actually registered in the current checkout, including local and compatible cloud providers where available.

1. Test configuration through supported environment and .env paths.
2. Verify precedence and that a changed setting takes effect after the documented restart/cache boundary.
3. Test a valid provider, an unknown provider, a missing key, an invalid key, a wrong base URL, and a provider that is unreachable.
4. Exercise timeout, connection reset, rate limit, server error, malformed response, invalid structured output, and a provider that never returns.
5. Test structured-output validation and bounded repair/retry behavior.
6. Test local-to-frontier escalation where configured and permitted.
7. Repeat under a mode that forbids escalation and verify the request does not silently leave the machine.
8. Confirm provider errors and logs redact API keys, bearer tokens, and canary secrets.

**Pass when:** the configured provider is the provider that is actually used; fallbacks and escalations are explicit and policy-compliant; retry limits are bounded; health checks do not crash the diagnostic flow; the user receives a useful error; secrets never appear in terminal output, model context, ledger payloads, evidence, or logs.

Live provider tests should be opt-in, cost-bounded, isolated from mandatory deterministic CI, and never use a personal production key.

### Journey C — Submit, run, inspect and explain a task

**Goal:** A person can request work and understand what PAA did.

1. Submit a harmless, concrete goal using **paa submit**.
2. Repeat using **--no-run**; inspect the returned identifier and current state.
3. Drive queued work using the documented run path.
4. Inspect it using **paa status** and **paa ledger**.
5. Confirm the displayed result matches the actual files or outputs produced.
6. Verify causal links, mandate, policy decision, phase events, terminal event and chain integrity.
7. Try a task that fails validation and one that is intentionally blocked.
8. Submit duplicate or near-duplicate requests and verify idempotency and identity semantics.

**Pass when:** IDs are complete and copyable; states and transitions are truthful; errors are tied to the correct task; no task appears successful before the work and commit are complete; the ledger explains the sequence; repeated requests do not create hidden duplicate effects.

### Journey D — Permission, policy, consent and human gates

**Goal:** A user can predict what PAA will allow before it acts.

Exercise the runtime policy modes and the coder's session modes as separate concepts. Verify their defaults independently.

1. Run a safe read-only operation.
2. Attempt a workspace mutation that should be allowed in the selected mode.
3. Attempt an operation requiring approval.
4. Attempt an explicitly denied operation, including under a mode that bypasses prompts.
5. Exercise protected paths, irreversible operation patterns, network restrictions, anti-goals and operator-defined policy rules that are present in the current implementation.
6. Park a task at a human gate; inspect the reason and policy rows.
7. Reject by default, then explicitly approve a separate safe test task.
8. Restart while a task is awaiting approval and inspect the state.
9. Verify only the intended gate is cleared and that a gate answer is recorded exactly once.

**Pass when:** deny rules cannot be bypassed by convenience flags; model output cannot authorize itself; a human gate is understandable and defaults safely; approval applies only to the intended task and scope; the ledger records the decision; rejected work does not continue.

Use harmless fixtures and disposable workspaces for any destructive-operation test.

### Journey E — Chat, sessions and continuity

**Goal:** A person can have useful conversations without accidental cross-session leakage.

1. Start chat through the documented TUI and plain mode where available.
2. Send a normal request, a follow-up that depends on earlier context, and a request that should not depend on prior context.
3. Create or select separate sessions using supported commands.
4. Verify that the correct session context is loaded and isolated.
5. Exercise long conversations, context compaction, token ceilings, empty messages, multi-line input, Unicode and pasted content.
6. Simulate model failure during a response and inspect whether the partial state is represented honestly.
7. Exit and restart; verify only the expected durable information returns.
8. Check that user-facing commands for inspecting sessions and memory reflect actual state.

**Pass when:** conversation flow is understandable; session identity is stable; unrelated sessions do not bleed into one another; compaction respects context limits; an interrupted response is not shown as a completed answer; the user can tell what was persisted.

### Journey F — Memory capture, recall and lifecycle

**Goal:** A user can understand what PAA remembers and where that information came from.

Exercise the actual memory stages: signal ingestion, cold-lake storage, creator/drain, served facts, recall/search, world-model projection, embeddings, curation, decay and retention.

1. Add synthetic, non-sensitive signals through the supported path.
2. Inspect pending, processed and failed signals.
3. Drain a small batch and inspect the resulting facts and provenance.
4. Search using exact words, paraphrases, mixed case, punctuation and Unicode.
5. Verify relevance, confidence bounds, entity resolution and contradiction handling.
6. Repeat with model extraction unavailable and confirm the documented mechanical fallback.
7. Exercise the vector/embedding/graph paths and their fallbacks separately.
8. Restart and verify facts and derived indexes are reconstructed or reconciled as designed.
9. Exercise retention and curation with a disposable dataset; verify snapshots and the deletion boundary before destructive cleanup.
10. Confirm a user's unrelated session or entity does not receive another subject's facts.

**Pass when:** facts have traceable sources; failed extraction is visible; fallback behavior is labelled honestly; search is bounded and deterministic where promised; derived indexes do not become a second source of truth; retention never deletes outside its declared scope.

Do not use real personal data as fixtures. Use canary records whose expected lifecycle is known.

### Journey G — Coding agent and real workspace work

**Goal:** A developer delegates a bounded change and can verify the result.

1. Run the tool catalogue/help path without making changes.
2. Run a read-only plan/exploration task in a disposable repository.
3. Ask for a one-file change and inspect the proposed tool calls, permission decisions and diff.
4. Exercise file read/write/edit, glob, grep, shell and git tools that exist in the current build.
5. Test ask, plan, accept-edits and bypass session modes, plus allow/deny rules.
6. Attempt writes to protected PAA home and protected repository paths.
7. Test paths with spaces, Unicode, symlinks, traversal segments, nested repositories, case differences and absolute paths.
8. Exercise malformed tool arguments, oversized output, timeouts, non-zero exit, missing executables and a child process that does not exit.
9. Interrupt a run after a recorded tool proposal and after a tool result; recover and inspect whether any tool could be replayed unsafely.
10. Confirm the final diff, validation result and journal match what the agent reports.

**Pass when:** tool calls are journalled before execution; plan mode remains read-only; deny rules still win; protected locations remain unchanged; child execution stays inside the effective sandbox boundary; the agent never claims a change it did not make; failure output gives a next step.

Use a disposable git repository with a known starting commit. Never use the developer's active worktree for destructive tests.

### Journey H — CLI and operator dashboard/TUI

**Goal:** People can operate and diagnose PAA in the terminal.

Test the command catalogue as well as the individual implementation functions.

- Check **--help** and command-specific help for accurate flags, examples, defaults and exit behavior.
- Exercise missing arguments, invalid enum values, unknown task IDs, malformed identifiers and conflicting flags.
- Verify output is copyable, stable enough for automation, and does not print secrets or raw tracebacks for expected user errors.
- Verify non-zero exit codes distinguish failure from success; scripts must not receive a false zero exit.
- Run the dashboard and chat TUI with a normal terminal, a narrow terminal, a short terminal, and a large terminal.
- Exercise keyboard navigation, focus, selection, scrolling, refresh, quit behavior, themes and empty/loading/error states.
- Resize while a view is open; inspect long task names, large ledger histories, long error messages and Unicode.
- Test a terminal without color, with color disabled, and through a non-interactive pipe where supported.
- Verify the plain chat route remains usable when the TUI extra is absent.

**Pass when:** a keyboard-only operator can complete the supported workflows; content is not clipped or hidden; colors are not the only way meaning is conveyed; the terminal remains usable after errors; output does not corrupt a pipe or hang waiting for interactive input.

A screenshot or a passing component test is not enough for a terminal UI. Inspect the real rendered screen and its transitions.

### Journey I — HTTP API and daemon

**Goal:** A local client can submit work and inspect it while the daemon manages background processing.

1. Start the service using the documented command and verify its actual bind address.
2. Exercise health, task submission and task lookup endpoints from the API reference.
3. Send valid, missing, malformed, oversized and unauthorized/unsupported requests as applicable to the actual API contract.
4. Verify request validation, response schemas, status codes, error detail and correlation/task IDs.
5. Submit several tasks, poll status and inspect queue/worker behavior.
6. Exercise duplicate submissions, concurrent clients, service restart and daemon shutdown.
7. Stop or fail a dependency while background work is queued.
8. Verify maintenance jobs such as recovery, signal ingestion, retention and queue draining where configured.
9. Attempt access from outside the permitted loopback boundary and verify the documented network restriction.

**Pass when:** the API exposes the same task semantics as the CLI; it does not leak internal exceptions or secrets; health status does not overstate downstream readiness; queue processing is bounded and recoverable; a client can distinguish accepted, running, awaiting approval, completed and failed tasks.

Do not imply that a loopback-only API is a hosted or multi-user service.

### Journey J — Sandbox, validation and containment honesty

**Goal:** An operator knows what code can access and what safety level is actually in force.

Test each implemented backend independently: subprocess, WSL, Docker, dry-run and any VM/gVisor path present in the checkout.

- Verify backend selection, health checks, launch errors and fallback selection.
- Compare requested isolation with effective isolation in diagnostics and records.
- Test workspace mounts, filesystem boundaries, current directory, environment allowlist, PATH construction, network policy, process limits and cleanup.
- Attempt path traversal, symlink escape, protected-path mutation, command injection, shell quoting edge cases and child-process persistence.
- Test missing backend executables, unavailable daemons, permission-denied sockets, image pull failure, invalid images and timeouts.
- Exercise AST, schema, patch, workspace drift and test validation with valid and invalid fixtures.
- Confirm a validator failure blocks commit when the contract requires it.

**Pass when:** the reported security level is the effective one, not the requested one; a weaker fallback is never silently described as a stronger sandbox; refused operations do not execute; validation failures are actionable and recorded; cleanup removes only resources created by the test.

Platform-specific security code must be tested on the platform it claims to protect. Linux tests do not prove Windows Job Object behavior, and subprocess tests do not prove Docker or WSL isolation.

### Journey K — Storage, queues and backend parity

**Goal:** Changing storage configuration does not change PAA's user-visible correctness.

For every backend enabled by the product or deployment documentation, exercise the same behavioral contract against the real backend.

- SQLite: migration from supported older schemas, WAL behavior, concurrent readers/writers, lock contention, transaction rollback and reopen.
- PostgreSQL: actual query execution, migrations, type differences, JSON/date handling, lock semantics, ordering and concurrency—not only SQL string generation.
- Queue: claim exclusivity, acknowledgement, retry, nack, visibility/lease expiry, duplicate delivery, poison messages and two consumers.
- Vector and graph: insert, update, delete, lookup, fallback behavior, index rebuild and source-of-truth consistency.
- Cold lake/blob store/S3-compatible providers: content addressing, deduplication, integrity checks, pagination, large objects, missing objects and service interruption.
- All backends: wrong credentials, unavailable endpoint, timeout, partial response, disk full, corrupted data and cleanup failure.

**Pass when:** the same domain operation has equivalent results across supported backends, expected type/ordering differences are handled explicitly, derived indexes can be rebuilt, queue work is not silently lost or claimed twice, and the operator is told when a backend has degraded.

A contract test that only runs against SQLite is not evidence that a production PostgreSQL or Redis configuration works. An optional-backend test that is skipped must be reported as not exercised.

### Journey L — Skills, credentials, marketplace and pipelines

**Goal:** A user can extend PAA without granting an untrusted package unrestricted authority.

For every adapter and package flow present in the checkout:

1. Discover and inspect a capability before installing or invoking it.
2. Test valid, missing, malformed and incompatible manifests.
3. Test credential grants with an allowlisted canary secret; verify only the granted names are visible to the intended child process.
4. Test missing, expired, revoked and incorrectly scoped credentials.
5. Attempt package tampering, invalid signatures, publisher mismatch, unsafe paths, dependency confusion and trust-gate bypass.
6. Exercise each installer gate independently and prove a failed gate prevents installation.
7. Test install, update, uninstall, publish and registry/hub failure paths where exposed.
8. For pipelines, test authoring, schema validation, composition, execution, conformance, RPC boundaries and failure propagation.
9. Test that tool and pipeline mutations cross the same permission, sandbox, ledger and effect-classification rules as direct operations.

**Pass when:** untrusted capabilities cannot silently gain authority; signatures and trust decisions are enforced, not just displayed; secret material never appears in logs or task history; the user can see what is installed, what it can do, and why an operation was refused.

### Journey M — MCP, ACP, threads and external harnesses

**Goal:** An external tool or harness can use the supported protocol without bypassing PAA.

- Start and stop the MCP server through stdio; verify clean protocol output with no diagnostic noise on stdout.
- Exercise every advertised MCP tool with valid and invalid arguments, missing auth, invalid token, expired credentials and malformed messages.
- Test child-process launch, environment scoping, session lifecycle, disconnect, restart, timeout and cleanup.
- Exercise ACP initialization, capability negotiation, task/session messages, progress, tool mediation, cancellation/stop semantics where supported, and unsupported duplex behavior.
- Exercise thread creation, status, review/approval and terminal transitions exposed in the current implementation.
- Compare the effective policy and ledger trail for equivalent direct CLI and harness-mediated operations.
- Test incompatible protocol versions and unknown message types.

**Pass when:** protocol framing is valid; stdout/stderr separation is correct; the external client can distinguish unsupported capability from server failure; tool calls cannot escape the policy proxy; sessions and child processes are cleaned up; no duplicate action is caused by reconnect.

Do not claim full compatibility with a third-party harness based only on a protocol parser test.

### Journey N — Evidence, recording, attestation, review and evaluation

**Goal:** A reviewer who did not run the task can independently inspect what happened.

- Exercise **paa observe** with a successful command, a failing command, a command that changes files, and a command that produces no changes.
- Exercise **paa record run**, the policy proxy, close/finalization, and **paa record verify**.
- Test missing, incomplete, reordered, duplicated, truncated and modified event records.
- Build an attested bundle containing the mandate, diff, commands, tests, approvals, hashes and signature as supported.
- Verify the bundle offline on a clean environment without relying on the producer's database.
- Tamper with one byte, a claimed command, an exit code, a test result, a diff or a signature; verify the correct integrity or semantic check fails.
- Exercise review/report generation with missing evidence and conflicting evidence.
- Exercise the eval harness using its deterministic corpus and scoring checks; confirm a failed check cannot be hidden by an aggregate score.
- Verify artifact paths, manifests, schema versions and error messages are understandable to a reviewer.

**Pass when:** verifiers fail closed; integrity checks cover meaning as well as file hashes; a report distinguishes observed facts from claims; evidence never reports a command or test as passed unless it actually ran and passed; verification is reproducible offline where promised.

### Journey O — Effects, rollback, backup and retention

**Goal:** A user can recover or dispose of work without PAA pretending every effect is reversible.

1. Generate representative workspace effects and inspect their classification and ownership.
2. Run rollback in preview/dry-run mode first and verify it is read-only.
3. Execute rollback only in a disposable workspace with explicit authorization.
4. Test reversible, already-reverted, missing, modified-after-effect, conflicting and irreversible effects.
5. Kill the process during compensation and repeat recovery; check idempotency and effect settlement.
6. Verify irreversible external effects are reported, not claimed to be undone.
7. Create a backup with the supported mechanism; verify its manifest and integrity.
8. Restore into a fresh isolated home and verify task, ledger, blob and memory consistency.
9. Test corrupt, incomplete, old-version and wrong-destination backups.
10. Exercise retention/cleanup with a snapshot and records both inside and outside the target scope.

**Pass when:** preview does not mutate; destructive actions require the right authority; compensations verify the expected prior state before writing; recovery is safe to repeat; a restore is independently verified; retention never reaches outside the requested scope.

### Journey P — Ambient and proactive automation

**Goal:** Proactive behavior remains bounded and understandable.

This area may be configured off by default. Test both the disabled default and an explicitly enabled, isolated configuration.

- Verify that disabled automation does not trigger, ingest, send or mutate anything.
- Enable one controlled trigger and inspect its intake validation and policy decision.
- Exercise duplicate, malformed, stale, oversized and adversarial input.
- Test rate limits, quiet hours, notification policy and channel adapter failures where implemented.
- Verify that proactive work is staged through the same mandate, policy, ledger and human-gate mechanisms.
- Test delivery retries and deduplication without sending real notifications to a person.

**Pass when:** enabling the feature requires an intentional configuration change; the operator can see why it triggered; inputs cannot bypass the intake guard; side effects obey the same authority boundary as manually submitted work.

### Journey Q — Observability, documentation and deployment

**Goal:** An operator can install and support the system without reverse-engineering it.

- Verify logs, metrics, traces and execution-run records are emitted for real operations and correlate to the same task/ledger lineage.
- Confirm expected failures are observable without recording secrets or excessive user content.
- Test unavailable telemetry exporters and ensure business work behaves according to the documented degradation policy.
- Build and check the documentation site; verify links, anchors, generated output determinism and code references.
- Install from a clean checkout using the documented commands and committed lockfile.
- Exercise Docker/Compose configurations and declared service health checks where supported.
- Test graceful shutdown, restart, configuration changes, volume persistence, migrations and upgrade/rollback procedures.
- Compare README, user guide, CLI help, config reference and actual behavior after a feature change.

**Pass when:** operators can correlate a user-visible task to its evidence; telemetry failure does not become false business success; documentation reflects current behavior; a clean installation works without undocumented machine state.

---

## 6. Cross-cutting edge cases: apply to every relevant boundary

Do not treat the journeys above as enough on their own. For each touched interface, select the relevant cases from this matrix and add a regression test for each discovered defect.

### Inputs and parsing

- Empty, whitespace-only, very long and multi-line input.
- Unicode, emoji, combining characters, non-Latin scripts, tabs and unusual newlines.
- Quotes, shell metacharacters, markup, terminal escape sequences and control characters.
- Invalid JSON, valid JSON of the wrong shape, missing keys, unknown keys, nulls and wrong types.
- Boundary numeric values, negative values, infinity/NaN where numeric input is accepted, and overflow.
- Duplicate fields, duplicate request IDs, repeated flags and conflicting configuration sources.
- Malformed UUIDs, truncated IDs, unknown IDs and IDs belonging to another session/task.

### State and lifecycle

- Fresh install, partially initialized home, empty database and populated database.
- Supported previous schema, failed migration and a database from a newer unsupported version.
- Missing, stale, corrupt or inconsistent projections and derived indexes.
- Duplicate delivery, out-of-order arrival, replay twice, retry after timeout and terminal task resubmission.
- Restart at each durable boundary: before write, after write, before external call, after external call, before result persistence and during finalization.
- Two processes opening the same home, concurrent recovery, competing queue consumers and simultaneous writes.

### Filesystem and process boundaries

- Relative, absolute, nested, outside-workspace and protected paths.
- Spaces, Unicode, case-only differences, symlinks, hard links where applicable, traversal and path replacement races.
- Missing file, directory instead of file, dangling link, read-only file, permission denied and full disk.
- Large file, binary file, empty file, newline conversion and partial write.
- Missing executable, hostile executable name, non-zero exit, huge stdout/stderr, timeout, orphan child and process cleanup.
- Git worktree config, attributes/filters, nested repositories, dirty worktree and concurrent filesystem changes.

### Models and network

- Offline mode, DNS failure, TLS failure, refused connection, timeout, reset, 429, 5xx and invalid response.
- Empty response, malformed structured output, schema mismatch, repeated invalid response and unexpectedly large output.
- Streaming disconnect, partial stream and provider returning after the deadline.
- Retry exhaustion, provider switching, escalation disabled and simultaneous requests sharing a concurrency limit.
- Credentials missing, invalid, rotated or revoked; secrets must never appear in diagnostic output.

### Resource and long-running behavior

- Context at, just below and just above the token ceiling.
- Maximum plan nodes, delegation depth, recursion cycles, tool-step limit and retry limit.
- Long ledger histories, large task queues, many sessions, many memory facts and large artifacts.
- Slow database, slow filesystem, exporter outage, queue backlog and memory pressure.
- Repeated start/stop cycles and a longer soak run to identify leaks or unbounded growth.

### Cross-platform and installation

- Linux is the primary CI environment; test Windows-specific branches on Windows and WSL-specific behavior under WSL.
- Test the subprocess, Docker and WSL backends separately. Never infer one backend's security or correctness from another.
- Test a clean virtual environment, editable install, package install and container install where claimed.
- Test supported Python versions and platform combinations from the current package metadata and CI matrix.
- Exercise optional dependencies both present and absent, ensuring documented fallbacks are explicit and intended suites do not silently disappear.

---

## 7. UX and accessibility acceptance checklist

For every visible CLI, TUI, API response, prompt, report, error or progress update, inspect the following.

### Clarity and control

- The next action is discoverable without reading source code.
- Defaults are visible and safe; destructive or external actions are not hidden behind ambiguous wording.
- A user can tell whether an operation is previewing, queued, running, waiting, completed, partially completed, failed or cancelled.
- Progress reflects real work. Do not animate success before the underlying operation succeeds.
- A human gate explains why it exists, what is being authorized and what happens after approval or rejection.
- The output identifies the relevant task/session/resource and offers a safe next step.
- A user can inspect the result without parsing debug logs or database internals.

### Recovery and trust

- A failed action says what failed, whether anything may already have happened, and what is safe to retry.
- A timeout does not imply that an external side effect did not occur.
- Partial work is labelled partial; unavailable evidence is labelled unavailable.
- Retry and resume behavior does not create duplicates.
- A fallback is identified as a fallback and does not overstate guarantees.
- The product never says “saved”, “committed”, “verified”, “approved” or “rolled back” before the corresponding durable proof exists.

### Terminal and interaction quality

- Keyboard-only navigation works for supported TUI flows.
- Focus, selection, disabled controls, errors and current state are distinguishable.
- Narrow and short terminal sizes do not hide the important action or state.
- Color is supplementary; meaning remains visible without color.
- Long paths, task IDs, error details, Unicode and wrapped text remain readable.
- Screen refresh, resize, scrolling and exit do not corrupt the terminal.
- Non-interactive CLI commands do not unexpectedly wait for input.
- Standard output remains machine-readable where the command promises it; diagnostics go to the appropriate stream.
- TUI and plain/CLI alternatives remain consistent in behavior even if their presentation differs.

### API and integration ergonomics

- Responses use predictable schemas and useful status codes.
- Validation errors identify the field or protocol problem without exposing internals.
- Clients can correlate requests to task IDs and inspect final state.
- Protocol output is not contaminated by human-readable logging.
- Unsupported capabilities are distinguished from transient failures.

A UI test should record actual interaction and rendered output when practical. Do not use a visual snapshot as a substitute for checking behavior, keyboard navigation, status transitions and recovery.

---

## 8. Security, privacy and adversarial testing

PAA is an authority and execution boundary. Treat security behavior as core product behavior, not as a separate audit performed only before release.

- Use synthetic canary secrets and search every observable output: stdout, stderr, logs, exceptions, ledger events, model messages, traces, evidence bundles, child environments and generated reports.
- Test prompt injection and hostile content in task descriptions, memory signals, files, skills, manifests, provider responses and tool output. Untrusted text must not become authority.
- Try to bypass policy with alternate tool names, aliases, nested arguments, malformed manifests, --bypass, pipeline composition and integration adapters.
- Test path traversal, symlink escapes, shell injection, unsafe git configuration, environment injection and process inheritance.
- Test malformed signatures, modified packages, invalid attestations, replayed evidence and downgrade attempts.
- Verify loopback/network boundaries and credential scope.
- Verify that error messages and telemetry do not reveal environment variables, user home contents or full sensitive prompts.
- Confirm that a failure in a model, adapter or plugin cannot disable deterministic policy.
- Confirm that cleanup and rollback do not delete data outside the declared scope.

Every security test must assert the world state, not only a refusal message. For a denied file write, prove the file remained unchanged. For a denied network action, prove no connection was made. For a rejected package, prove it was not installed or made executable.

Use the adversarial tests already in the repository as examples of boundary-focused tests that verify observable world state.

---

## 9. Test data, fixtures and isolation

- Every test that writes state must use a disposable PAA home and isolated workspace.
- Never point a test at a developer's default PAA home, real memory store, active repository, production database, personal cloud bucket or real notification destination.
- Use unique databases/buckets/prefixes and tear them down safely.
- Keep fixtures function-scoped unless a documented performance reason justifies broader scope.
- Tests that change PAA_HOME must reset the settings cache; tests that change working directory must reset dotenv cache.
- Preserve the byte-oriented snapshot fixture behavior where newline fidelity matters.
- Prefer small, readable fixtures with explicit expected state. Include malformed and adversarial fixtures intentionally.
- A fake must have a comment explaining which real boundary it models and which guarantees it cannot prove.
- Avoid hidden global state, order-dependent tests, sleeps, network dependencies in ordinary unit tests, and test-only production branches.
- Do not weaken an assertion, increase a retry count, skip a test, or broaden an ignore merely to make CI green.
- Do not add xfail, broad noqa, type: ignore, or permissive fallback logic without a precise documented reason and review.
- A skipped test is not a pass. Record the missing extra/service and ensure an appropriate CI job exercises important production paths.

For PostgreSQL and S3-compatible tests, use the server DSNs/endpoints documented by the test fixtures and CI. The PostgreSQL DSN names a server so tests can create their own disposable database. Never reuse a deployment database or bucket.

---

## 10. Running the repository gates

### Install the same developer shape used by the project

From the repository root:

~~~bash
uv venv --python 3.12
uv pip install -e ".[dev]"
~~~

CI also checks the committed lockfile and runs separate minimal, developer and all-extras install shapes. When reproducing CI exactly, follow the current workflow's locked install instructions rather than silently resolving a different dependency set.

### Required local verification order

Run all three gates after changes to application code, test code, dependency configuration or test infrastructure:

~~~bash
.venv/bin/python -m ruff check src tests
.venv/bin/python -m mypy src
.venv/bin/python -m pytest tests/ -q
~~~

The baseline is zero ruff findings and zero mypy errors. Fix the underlying code; do not hide findings with broader ignores, casts or Any. PAA's pytest configuration uses strict markers, automatic asyncio mode, function-scoped fixture loops and treats PAA deprecation warnings as errors.

### Focused iteration

Use the smallest relevant suite while developing, then run the whole suite before declaring the change complete.

~~~bash
.venv/bin/python -m pytest tests/<area> -q
.venv/bin/python -m pytest tests/<area>/test_<module>.py::test_name -q
.venv/bin/python -m pytest -m "not slow" -q
.venv/bin/python -m pytest -m chaos -q
.venv/bin/python -m pytest -m requires_graph -q
.venv/bin/python -m pytest -m requires_postgres -q
~~~

Replace placeholders with real paths and test names. A focused pass is not a substitute for the full gate.

### Optional extras and live services

Read the marker definitions in [pyproject.toml](../../pyproject.toml) before choosing a marker. Current optional-service coverage includes vector, graph, embeddings, API, PostgreSQL, S3, Claude-harness and attestation paths. The relevant service tests need both their dependency extra and any required live service/configuration.

- PostgreSQL tests use PAA_TEST_POSTGRES_DSN. The test fixture creates a disposable database on the named server.
- S3 tests use the PAA_TEST_S3 endpoint/access-key/secret-key settings, including labelled endpoint settings when multiple servers are exercised.
- Set PAA_TEST_VERBOSE=1 when debugging structured logs.
- Do not assume an optional test ran because pytest exited successfully. Inspect the collected, passed, skipped and deselected counts and explain every skip relevant to the change.

The current CI workflow is the authority for which service containers and install shapes are actually exercised on every pull request. It currently defines minimal, dev and all install shapes and provisions real PostgreSQL and S3-compatible services. If a shipped production backend or platform has no live CI coverage, record that as a coverage gap and add a dedicated service-backed or platform-specific gate when the behavior is important. Never describe SQL-string tests as real database execution.

### Useful diagnostics

~~~bash
.venv/bin/python -m pytest --collect-only -q -o addopts=""
.venv/bin/python -m pytest tests/<area> -vv
PAA_TEST_VERBOSE=1 .venv/bin/python -m pytest tests/<area> -vv
~~~

For a failure, preserve the exact command, environment shape, test ID, traceback and relevant sanitized logs. Re-run a flaky failure enough times to distinguish nondeterminism from a deterministic regression; do not repeatedly rerun until it happens to pass and then call it green.

---

## 11. What must be checked before declaring a feature complete

For a user-visible change, the reviewer should verify all applicable points:

- [ ] The original user goal is preserved and the changed flow works from its public entry point.
- [ ] The happy path and at least one realistic failure/recovery path are covered.
- [ ] Input validation and boundary values are tested.
- [ ] Authorization, denial and human approval behavior are tested where relevant.
- [ ] Persisted state and event/ledger evidence match the result shown to the user.
- [ ] Restart, retry and duplicate execution are tested where work can outlive a process.
- [ ] Provider, storage, sandbox or integration behavior is tested at the real boundary when relevant.
- [ ] UX states are inspected: first use, loading, empty, success, warning, blocked, error and recovery.
- [ ] Keyboard and narrow-terminal behavior are checked for TUI changes.
- [ ] Privacy, secret redaction and untrusted input are tested where relevant.
- [ ] Documentation, help text, configuration references and examples match actual behavior.
- [ ] Full ruff, mypy and pytest gates ran, or the exact reason they could not is stated.
- [ ] CI is green for the relevant install/service matrix, or each failure/skip is explained.
- [ ] Tests would fail if the original defect were reintroduced.
- [ ] No test was weakened, skipped or made flaky to achieve a green result.

For broad product changes, include at least one end-to-end scenario per affected user journey and one cross-subsystem regression scenario. A feature that spans a user interface, API, runtime and persistence must be exercised across that full path.

---

## 12. Test report format

Report evidence, not confidence adjectives. Every final test report should include:

1. **Change and user goal:** what capability changed and which user journey it supports.
2. **Environment:** commit SHA, OS/platform, Python version, install shape, optional extras, service versions and relevant configuration (with secrets redacted).
3. **Commands run:** exact commands, exit codes and whether they were local, CI or manual.
4. **Results:** collected, passed, failed, skipped, deselected and xfailed counts; explain every material skip.
5. **Journey coverage:** scenario IDs, persona, entry point and the user-visible states actually inspected.
6. **System evidence:** relevant task IDs, sanitized ledger/effect records, artifacts and database/backend used.
7. **Failures found:** severity, user impact, reproduction steps, root cause and regression test.
8. **Known gaps:** untested platform/backend, manual-only check, flaky behavior, missing instrumentation or unsupported feature.
9. **Conclusion:** what is proven, what is not proven, and whether the change is safe to release.

Use these dispositions precisely:

- **PASS:** the test ran and the expected behavior was observed.
- **FAIL:** the test ran and contradicted the expected behavior.
- **BLOCKED:** the test could not run because a dependency, service, platform or permission was unavailable.
- **SKIPPED:** the test runner intentionally did not execute it; state the exact reason.
- **NOT TESTED:** no test or inspection was performed.

Never turn BLOCKED, SKIPPED or NOT TESTED into PASS. Never claim “fully tested” merely because all currently collected tests pass.

---

## 13. Coverage gaps and honest product boundaries

Maintain a capability-to-test traceability view for major product areas. Update it when a command, endpoint, adapter, backend or user-visible workflow is added, removed or materially changed.

A coverage gap means there is no sufficient proof for a behavior; it does not automatically prove a defect. Conversely, a large test count does not prove coverage of a production wiring path. Prioritize gaps by user harm, data-loss risk, security impact, and likelihood of use.

Keep these distinctions explicit:

- **Implemented and verified:** source exists and relevant tests actually pass on the intended runtime path.
- **Implemented but not verified in this environment:** code exists, but a required backend/platform/service was unavailable.
- **Partially implemented:** only some modes, adapters, providers or deployment shapes work.
- **Documented limitation:** the product intentionally refuses or does not support the behavior.
- **Planned:** roadmap item, not a feature to count as shipped.

Do not hide platform limitations behind a generic “supported” label. Do not invent a test result for a provider, backend, OS, UI or harness that was not exercised.

## 14. Related sources of truth

- [Repository engineering rules](../../AGENTS.md)
- [Executable test and lint configuration](../../pyproject.toml)
- [CI install shapes and service matrix](../../.github/workflows/ci.yml)
- [PAA user guide and real workflows](../user_guide.md)
- [Developer workflow](developer-workflow.md)
- [Architecture overview](../architecture/overview.md)
- [Module and service documentation](../modules)
- [API reference](../interfaces/api-reference.md)
- [Security model and trust boundaries](../security/security-model-and-trust-boundaries.md)
- [Product roadmap](../ROADMAP.md)
