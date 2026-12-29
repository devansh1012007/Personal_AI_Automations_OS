# Agent 26 — Adversarial Security & Cross-Subsystem Failure Scenarios

Audit target: `/tmp/paa-full-audit/repo` (read-only). Scenario IDs A–J follow the skill file; findings use the mandated format.

## Scope assigned

Cross-subsystem adversarial scenarios A–J traced through `src/paa/ledger/`, `sandbox/`, `storage/`, `memory/`, `models/`, `coder/`, `pipelines/`, `attest/`, `validation/`, `skills/`, `marketplace/`, `recorder/`, `effects/`, plus `tests/adversarial/`. Required reading (README.md, `docs/security/security-model-and-trust-boundaries.md`, ADR index) done before review. Independence maintained: no other agents' reports read.

## Files actually reviewed (exact list, with LOC)

Full reads unless noted ("partial: lines X–Y"):

| File | LOC | Notes |
|---|---|---|
| src/paa/ledger/events.py | 512 | full |
| src/paa/ledger/store.py | 508 | full |
| src/paa/ledger/recovery.py | 1,495 | full |
| src/paa/ledger/replay.py | 574 | full |
| src/paa/ledger/mandate.py | 394 | full |
| src/paa/agents/orchestrator.py | 927 | full |
| src/paa/pipelines/builtin.py | 862 | full |
| src/paa/runtime.py | 977 | partial: 120–978 (build, submit, dispatch, wiring) |
| src/paa/daemon.py | 483 | full |
| src/paa/storage/queue/base.py | 304 | full |
| src/paa/storage/queue/sqlite_backend.py | 518 | full |
| src/paa/storage/relational/dialect.py | 583 | partial: lock_correlation paths, sqlite/postgres dialects |
| src/paa/models/router.py | 888 | full |
| src/paa/models/base.py | 1,031 | partial: 230–349 (redaction boundary) |
| src/paa/agents/policy.py | 404 | partial: 120–405 (all checks, rules, anti-goals) |
| src/paa/agents/base.py | 398 | partial: 200–319 (AgentContext budget) |
| src/paa/agents/context_agents.py | 477 | partial: 238–337 (semantic tier + fallback) |
| src/paa/storage/vector/store.py | 530 | full |
| src/paa/storage/vector/__init__.py | 152 | full |
| src/paa/storage/graph/sqlite_backend.py | 541 | partial: 1–120 + write-path greps |
| src/paa/memory/creator.py | 2,114 | partial: 1,055–1,647 (sink, MemoryCreator, commit, drain) |
| src/paa/memory/curator.py | 570 | partial: 240–499 (phases) |
| src/paa/skills/registry.py | 414 | full |
| src/paa/skills/contracts.py | 607 | full |
| src/paa/skills/usa.py | 301 | partial: 1–240 (dispatch pipeline) |
| src/paa/skills/adapters/base.py | 142 | full |
| src/paa/skills/adapters/claw_hub.py | 558 | partial: 240–499 (contract build + invoke) |
| src/paa/marketplace/installer.py | 379 | full |
| src/paa/chat/extensions.py | 986 | partial: 560–779 (stage/activate/install_mcp) |
| src/paa/attest/bundle.py | 897 | full |
| src/paa/attest/verify.py | 712 | full |
| src/paa/recorder/core.py | 569 | partial: 380–509 (attested bundle door) |
| src/paa/effects/registry.py | 203 | full |
| src/paa/sandbox/subprocess_backend.py | 1,396 | partial: 807–986 (run_within, cancellation) + structure grep |
| src/paa/coder/loop.py | 519 | partial: 240–319 (cancel arm) |
| src/paa/coder/pipeline.py | 739 | partial: 430–519 (cancel arm) |
| tests/adversarial/test_adversarial_probes.py | 499 | partial: 1–120 + scope |
| tests/ledger/test_recovery.py | 622 | test names + key bodies |
| docs/security/security-model-and-trust-boundaries.md | 206 | full |

Targeted greps verified zero-caller claims (`checkpoint`, `reclaim_expired`, `upsert_edge`, `save_snapshot`, `DistributedLock.hold`, `maybe_blob_payload` callers, `Runtime.build` callers). README.md and REPOSITORY_INVENTORY.md used for orientation.

## Execution paths traced (scenario by scenario)

**(A) Task recovery after provider partial-success + crash-before-ack.**
`submit` writes MANDATE_GRANTED→TASK_REQUESTED→TASK_QUEUED then enqueues (orchestrator.py:331-411). `_execute_steps` emits `EXECUTION_STARTED` (attempt=loop-local, discriminator=`step-{i}`) *before* the worker/provider call (builtin.py:1014-1029). Crash after the provider partially succeeded → ledger holds EXECUTION_STARTED, no COMPLETED. Boot sweep projects phase EXECUTING (`_PHASE_MAP`, src/paa/ledger/replay.py:161), re-queues with `resume_phase`/`resume_step_index` (src/paa/ledger/recovery.py:1509-1542); the daemon claims and calls `rt.run` → pipeline re-drives; `completed_steps` skip guard (builtin.py:981) does not cover "started but outcome unknown", so **the crashed step is re-executed against the provider**. The re-emitted EXECUTION_STARTED carries the same (attempt=0, discriminator=`step-0`) key as the pre-crash row, so `LedgerStore.append` *suppresses* it (src/paa/ledger/store.py:165-173, src/paa/ledger/events.py:104-138) — the second provider invocation is invisible in the ledger. The D-6 "unknown outcome must never auto-repeat" rule is implemented only for coder TOOL_CALL rows (recovery.py:236-259, 708–744), not for task steps.

**(B) Memory: cold-lake ok → fact materialized → vector insert fails → graph update interrupted.**
`MemoryCreator.run_batch` claims signals atomically (creator.py:1365-1393), conflict-quarantines, then commits entities+facts+signal-status in ONE transaction (creator.py:1477-1528) — good. Vector insert runs *after* commit; a sink failure leaves `embedding_status='pending'` (src/paa/memory/creator.py:1708-1734) and `drain_pending_embeddings` (creator.py:1875+) is a durable, non-terminal retry — consistent. The **graph half never runs**: `GraphStore.upsert_edge` (src/paa/storage/graph/base.py:328, kuzu:284, sqlite:185) has zero production callers; `hot_serving_relationships` is written by nothing (only deleted by the curator's prune phase, curator.py:304-308); the MemoryCreator writes entities/facts/vectors only. "Graph update interrupted" cannot occur because graph updates never happen.

**(C) Policy change while task queued.**
Mandate pins `policy_version` (SHA-256 of mode/thresholds only, mandate.py:295-516) at submit; `Runtime.submit` refuses a stale hash (runtime.py:362-384) **but only at submit**. While queued: `PolicyRiskAgent._load_rules` caches `hot_serving_policy_rules` on first use and never invalidates (policy.py:267-278); the permission mode is frozen at orchestrator construction (orchestrator.py:208, src/paa/runtime.py:775). When the task finally executes, `check_policy` (builtin.py:802-869) evaluates under process-boot mode + first-read DB rules, with no re-validation of the mandate's pinned hash and no event recording which rule-set was applied. A policy change while queued is delivered to *no* executing decision until restart, and the ledger cannot tell.
Mandate pins `policy_version` (SHA-256 of mode/thresholds only, mandate.py:581) at submit; `Runtime.submit` refuses a stale hash (runtime.py:823-855) **but only at submit**. While queued: `PolicyRiskAgent._load_rules` caches `hot_serving_policy_rules` on first use and never invalidates (policy.py:508; since given a 30 s TTL, policy.py:37); the permission mode is frozen at orchestrator construction (orchestrator.py:258, src/paa/runtime.py:1665). When the task finally executes, `check_policy` (builtin.py:537) evaluates under process-boot mode + first-read DB rules, with no re-validation of the mandate's pinned hash and no event recording which rule-set was applied. A policy change while queued was, at audit time, delivered to *no* executing decision until restart (since: rules are re-read every 30 s, policy.py:37), and the ledger cannot tell.

**(D) Vector backend unavailable → brute-force fallback.**
Boot: `get_vector_store` auto-falls back Qdrant→numpy with `vector.fallback_to_numpy` warning (`src/paa/storage/vector/__init__.py:133-152`). Runtime: `_semantic` catches any search failure, logs `context.vector_search_failed`, returns `[]` (context_agents.py:249-254) — the semantic tier silently empties; the task proceeds with thinner context. Ranking/limit semantics of the numpy backend are shared with Qdrant via one implementation (src/paa/ledger/store.py:302-418) — correct. But neither the boot downgrade nor the runtime search failure reaches the ledger/evidence: no event or run row records that recall ran degraded, violating the stated invariant "cross-subsystem degradation must be recorded truthfully" (contrast: the policy agent fails *closed* when its anti-goal embedding fails, policy.py:319-326).

**(E) Local model fails → hosted escalation.**
`EscalatingModelRouter._route` (router.py:614-657): LOCKDOWN/forbidden-mode checked first (evaluate, router.py:401-428; config default forbids LOCKDOWN, config.py:787); local failure (`ModelUnavailableError`/`StructuredOutputError`) is the trigger; `MODEL_ESCALATED` is written **before** the frontier call with a uuid4-nonce discriminator (router.py:869-1023) — audit truthfulness here is genuinely good, including redaction of the local error and no exception chaining. Gaps: (1) `complete/complete_structured` default `permission_mode=PermissionMode.ASK` (src/paa/models/router.py:504, 510) — permissive default for any caller that forgets to thread the mode; the task path is saved by `RouterModelAdapter` (runtime.py:163-170) but chat/coder/memory callers that pass nothing escalate. (2) The mandate policy hash omits `models.escalate_at_or_above`/`escalation_forbidden_modes` (mandate.py:276-512) — the authority record cannot answer "under which escalation policy". (3) Usage accounting is a process-local dict (router.py:242, 877-896) — restart loses it; per-lineage token truth lives only in EXECUTION_COMPLETED payloads. (4) The adapter drops `session_id`, so task-run escalations are recorded session-less (src/paa/runtime.py:171-187).

**(F) Cancellation during async subprocess + external tool.**
Subprocess: `run_within`'s CancelledError arm kills the whole tree, reaps readers, re-raises (subprocess_backend.py:1020-1040) — good. External tools: coder loops shield a `TOOL_CALL_FAILED` row inside the cancel and re-raise (coder/loop.py:343-352, src/paa/coder/pipeline.py:544-548); chat writes `CHAT_TURN_CANCELLED` (chat/service.py:285); MCP host has cancel arms (mcp/host.py:227,468). **The task pipeline has no cancel arm at all**: `_execute_steps` (builtin.py:1071-1138) and `ChiefOrchestrator.run` catch only `PaaError` (orchestrator.py:808), so a daemon stop (`daemon.py:123-137` cancels loop tasks) mid-worker leaves EXECUTION_STARTED forever open and the run row IN_FLIGHT; `daemon._claim_and_run`'s `except Exception` (daemon.py:193) misses `CancelledError` (BaseException), so neither ack nor nack fires and the message stays `claimed` — and nothing ever reclaims it (see F-26-08).

**(G) Storage growth (huge ledger).**
No compaction/retention/pruning exists for `system_state_ledger` (no DELETE anywhere in src; retention exists only for memory facts/traces). Snapshots (`save_snapshot`/`load_snapshot`, src/paa/ledger/store.py:608-646) have **zero callers** — replay always re-reads full lineages. Every `Runtime.build` (default `run_recovery=True`) runs `boot_sweep` → `verify_all_chains` = `SELECT DISTINCT correlation_id` + full per-lineage read + SHA-256 re-hash of **every event** (src/paa/ledger/recovery.py:1177-1183, src/paa/ledger/store.py:447-458, 397–445). `Runtime.build` is the constructor for most one-shot CLI commands (cli/main.py:147, cli/skills.py:82, cli/mcp.py:141, cli/chat.py:287, cli/acp.py:124, tui/chat/plain.py:795, coder/agent.py:188) — every `paa` invocation pays O(total ledger events). The 8 KB blob threshold (events.py:271) is wired only for the coder/pipeline journals (coder/journal.py:478, pipelines/journal.py:242); `CONTEXT_HYDRATED` carries the whole context packet inline (builtin.py:987-994) — payloads on task lineages are unbounded.

**(H) Two PAA processes on same PAA_HOME.**
Ledger appends are cross-process safe: SQLite WAL + busy_timeout + BEGIN IMMEDIATE (database.py:328-334, 464), savepoint duplicate recovery (src/paa/ledger/store.py:156-188), Postgres `pg_advisory_xact_lock` per lineage (dialect.py:466-483). Queue claim is a single transaction (src/paa/storage/queue/sqlite_backend.py:255-333). What is *not* protected: (1) `boot_sweep` has no lock — two booting processes (or a CLI one-shot while a daemon runs) both scan the same open lineages and both requeue (`_requeue` enqueues unconditionally, src/paa/ledger/recovery.py:1509-1542); (2) there is no task-level ownership/lease — `SqliteDistributedLock` (src/paa/storage/queue/sqlite_backend.py:650+) and the `DistributedLock.hold` helper (src/paa/storage/queue/base.py:378-390) have **zero production callers**; two consumers can drive the same correlation concurrently (ledger dedup suppresses duplicate events while the *work* — provider calls, sandbox effects — runs twice). (3) Consumer identity is the hardcoded string `"daemon"` (daemon.py:229).

**(I) Corrupt/malicious installed skill.**
Install path is strong: five gates, each fail-closed (installer.py:109-156; signature/AST/permissions/smoke), smoke test under sandbox with read-only mount (installer.py:218-288). Dispatch path: USA permission subset check before any sandbox (usa.py:178-198), input/output schema validation (src/paa/skills/contracts.py:627-661), bound secret proxy (usa.py:70-103). Gaps: (1) `activate()` for a `--no-activate` install rebuilds the contract from the staged directory and records a *fresh* `_directory_hash` as provenance without comparing it to the marketplace row's signed `content_hash`, and never re-runs the AST gate (chat/extensions.py:660-712) — bytes tampered between install and activate-later are activated. (2) The registry serves any parseable row; `source_checksum`/`signature` are never verified on read (src/paa/skills/registry.py:456-484). (3) The read-only-mount TOCTOU defence is a no-op on the default PROCESS backend — `run_within` logs `read_only_mounts_ignored` and proceeds (subprocess_backend.py:843-848), so a skill can rewrite its own code mid-session on the target host; no invocation-time re-scan exists. (4) `SKILL.md` body becomes the worker's `system_prompt` (claw_hub.py:341) with no injection screening at any gate.

**(J) Change bundle claims success for a command that never ran.**
Builder/verifier split is careful: observed vs asserted rows, blob-backed citation rule, signed blob index, chain re-walk, key pinning, workspace equivalence (src/paa/attest/bundle.py:509-527, 691–727; verify.py:15-57, 296–639). The hole: an `observed` command row's *content claims* (command argv, exit_code, state) are never compared to the cited blob's bytes. The builder validates only that `evidence_sha256` names a blob in the bundle (src/paa/attest/bundle.py:697-716); the verifier checks only that the citation is a declared evidence digest (verify.py:991-998). A producer can cite a genuine `paa-record/1` blob of unrelated content in a row claiming `["pytest","-q"], exit_code=0, state="tool_executed"`; the offline verifier returns green. The recorder's own door is honest (recorder/core.py:895-909 builds rows from the witnessed journal), but the format's integrity promise does not extend to row↔evidence agreement, which is exactly what "observed" invites a reviewer to trust.

**Invented scenarios** (from code): (K) recovery during an active recording/live coder session — see F-26-16; (L) timestamp manipulation vs recovery ordering — F-26-17; (M) fold totality violation on HUMAN_GATE_CLEARED — F-26-18; (N) mandate expiry/clock skew — F-26-19 (mandates have no expiry at all); (O) recovery starvation beyond the head-projection limit — F-26-20.

## Findings

*(ID note: F-26-12 was folded into F-26-11 during editing; numbering is otherwise sequential.)*

### [F-26-01] Crashed step is re-executed against the provider and the repeat is invisible in the ledger (A)
- Severity: High
- Confidence: confirmed
- Category: correctness / audit truthfulness
- Component: pipelines/builtin + ledger
- Location: src/paa/pipelines/builtin.py:773-808 (retry loop restarts `attempt` at 0; EXECUTION_STARTED attempt=0/discriminator=`step-{i}` re-emitted), src/paa/ledger/store.py:165-173 (duplicate suppressed), src/paa/ledger/recovery.py:1267 (requeue), src/paa/agents/orchestrator.py:504-572 (re-drive)
- Root cause: The step retry loop's `attempt` is loop-local and the resume path re-enters it from 0; recovery treats "EXECUTION_STARTED with no outcome" as "not done" for task steps, while the D-6 unknown-outcome rule (recovery.py:236-259) exists only for coder tool calls.
- Trigger: Worker/provider call in flight at crash (tokens billed, external effect applied); boot sweep requeues; pipeline re-runs the step.
- Expected: A repeat of work whose outcome is unknown must be either gated on outcome discovery or recorded as a distinct attempt (`attempt=N`, new idempotency key), so the ledger shows every provider invocation.
- Actual: The re-emitted EXECUTION_STARTED collides with the pre-crash idempotency key and is suppressed; the provider is called again with no ledger trace; `projection.attempts` never increments (replay counts rows, not calls), so the recovery retry ceiling (recovery.py:1431) cannot trip either.
- Impact: Duplicate provider spend and duplicate external side effects after every crash-mid-step; audit trail under-counts executions exactly when recovery is doing its job.
- Recommended fix: Thread a resume ordinal (e.g., `projection.attempts` or a per-step recovery counter) into `EXECUTION_STARTED.attempt` on resumed drives; or record an explicit re-drive audit event before re-invoking the worker.
- Missing test: An adversarial test that fails the worker *after* EXECUTION_STARTED is written, resumes the task, and asserts the ledger records two distinguishable executions (or an explicit re-drive event) — no existing test exercises resume-after-partial-provider-success.

### [F-26-02] Workspace drift detection/rollback is dead code: `checkpoint` has no caller and the production RecoveryEngine has no snapshotter (A)
- Severity: High
- Confidence: confirmed
- Category: consistency / docs-vs-code
- Component: ledger/recovery + runtime wiring
- Location: src/paa/ledger/recovery.py:979-1023 (`RecoveryEngine.checkpoint` — only writer of `hot_serving_recovery_marks`), :1326–1331 (`_reconcile_workspace` returns empty when no mark), src/paa/runtime.py:719-724 (`RecoveryEngine(ledger, db, requeuer=queue, ...)` — no `snapshotter`), src/paa/storage/relational/schema_sqlite.sql:526
- Root cause: Nothing in `src/` calls `checkpoint()` (grep: only the definition), and `Runtime.build` wires no snapshotter, so `_latest_mark` is always None and the drift→`STATE_ROLLBACK_TRIGGERED` path never executes in production.
- Trigger: Any crash that leaves the workspace drifted from the last known-good state.
- Expected: README's crash-recovery property: "checks workspace state against recorded manifests, and resumes only work that is safe to resume".
- Actual: Recovery re-queues the task with whatever is on disk; a half-applied edit survives into the resumed run. (Unit tests pass a `FakeSnapshotter` directly — tests/ledger/test_recovery.py:392-481 — so the gap is invisible to the suite.)
- Impact: The half of recovery the docs promise (rollback of half-applied edits) does not happen; resumed tasks build on unverified filesystem state.
- Recommended fix: Wire a snapshotter in `Runtime.build` and call `checkpoint()` before sandbox mutation (the worker's workspace acquisition point), or correct the README until wired.
- Missing test: A composition-root test asserting the production `RecoveryEngine` carries a snapshotter and that `checkpoint()` is invoked on the pre-execution path.

### [F-26-03] Graph edge write path is never driven: memory materialization produces no relationships, ever (B)
- Severity: Medium
- Confidence: confirmed
- Category: consistency / roadmap gap
- Component: memory + storage/graph
- Location: src/paa/storage/graph/base.py:328 / kuzu_backend.py:326 / src/paa/storage/graph/sqlite_backend.py:185 (`upsert_edge` — zero production callers), src/paa/memory/creator.py:1477-1528 (commit writes entities+facts only), src/paa/memory/curator.py:292-315 (prunes an always-empty table)
- Root cause: The memory pipeline's commit transaction never writes `hot_serving_relationships`; only the unused `upsert_edge` API could, and nothing calls it (grep across src: the only `add_edge` is the in-memory delegation graph in sandbox/recursion.py).
- Trigger: Any signal ingestion; any recall via the graph tier.
- Expected: ADR-0029/0043 story — facts land with their entity graph; the curator's edge pruning and edge-count reconciliation operate on real edges.
- Actual: `hot_serving_relationships` stays empty in production; graph-backed context tiers return nothing; the prune phase counts 0 forever.
- Impact: No corruption (nothing writes), but the graph half of memory is structurally absent and its maintenance machinery is a no-op — a silent shortfall against the documented memory model.
- Recommended fix: Drive `upsert_edge` from the creator's commit (same transaction as facts) or state the gap in the memory docs.
- Missing test: An end-to-end ingestion test asserting facts produce relationship rows (would fail today).

### [F-26-04] Policy change while queued is delivered to nothing: rules cached forever, mode frozen, mandate hash never re-validated (C)
- Severity: High
- Confidence: confirmed
- Category: correctness / security / audit truthfulness
- Component: agents/policy + ledger/mandate + orchestrator
- Location: src/paa/agents/policy.py:267-278 (`_rule_cache` set once, never invalidated), src/paa/agents/orchestrator.py:208 + src/paa/runtime.py:742 (`permission_mode` fixed at construction), src/paa/ledger/mandate.py:295-516 (hash covers mode/thresholds only — not DB rules, not model-escalation settings), src/paa/runtime.py:337-359 (stale-hash refusal runs only at submit; the queue/resume path never re-checks)
- Location: src/paa/agents/policy.py:254 (`_rule_cache` set once, never invalidated at audit time; since given a 30 s TTL — `policy.py:37`), src/paa/agents/orchestrator.py:258 + src/paa/runtime.py:1665 (`permission_mode` fixed at construction), src/paa/ledger/mandate.py:581 (hash covers mode/thresholds only — not DB rules, not model-escalation settings), src/paa/runtime.py:823-855 (stale-hash refusal runs only at submit; the queue/resume path never re-checks)
- Root cause: The "effective policy" the mandate pins is not the policy the executing decision actually reads (process-boot mode + first-read DB rules); no mechanism propagates a policy change to queued work or records the applied rule-set on the lineage.
- Trigger: Task queued under policy v1; operator edits `hot_serving_policy_rules` (or `PAA_POLICY__*` with restart); task dequeues/resumes.
- Expected: The task either executes under the recorded policy or is refused with the mismatch recorded (`MANDATE_REFUSED`), per the mandate docstring's own promise ("a mandate whose hash no longer matches the effective policy is refused... rather than applied").
- Actual: Executes under a mixed rule-set; `POLICY_CLEARED` records a decision with no policy identity; the pinned hash in `MANDATE_GRANTED` can no longer be trusted as "the policy it ran under".
- Impact: Operator-added block rules silently miss queued work; audit cannot reconstruct which rules produced a clearance.
- Recommended fix: Re-read rules per check (or cache with an invalidation on write); record a rule-set digest in `POLICY_CLEARED`; re-validate the mandate hash on dequeue/resume.
- Missing test: Enqueue a task, activate a block-rule, run — assert the task is blocked or the lineage records the applied policy digest.

### [F-26-05] Vector degradation is recorded nowhere: boot fallback and runtime search failure are log-only (D)
- Severity: Medium
- Confidence: confirmed
- Category: audit truthfulness
- Component: storage/vector + agents/context_agents
- Location: `src/paa/storage/vector/__init__.py:133-152` (`vector.fallback_to_numpy` log only), src/paa/agents/context_agents.py:249-254 (`_semantic` failure → empty + log), contrast src/paa/agents/policy.py:319-326 (anti-goal embedding failure fails closed)
- Root cause: No ledger event, run-row field, or recall record distinguishes "recalled with vector index" from "recalled degraded/empty"; the memory-consult event exists only on chat lineages.
- Trigger: Qdrant absent at boot (numpy fallback) or the vector store failing mid-run during task hydration.
- Expected: "Cross-subsystem degradation must be recorded truthfully" — a task's evidence should say its context was built without semantic recall.
- Actual: Task proceeds; the ledger shows a normal CONTEXT_HYDRATED; only structlog lines (untested, per the security doc) hint at it.
- Impact: Recall quality regressions are invisible to audit and to `paa doctor`-style forensics; degraded-vs-healthy runs are indistinguishable after the fact.
- Recommended fix: Record recall tier + degraded flag on `MEMORY_RECALL_CONSULTED` (or a task-lineage context event).
- Missing test: A test asserting a vector outage during hydration produces a ledger-visible degraded marker.

### [F-26-06] Escalation policy gaps: permissive default mode, un-pinned escalation settings, ephemeral usage accounting (E)
- Severity: Medium
- Confidence: confirmed
- Category: security / audit truthfulness
- Component: models/router + ledger/mandate
- Location: src/paa/models/router.py:504, 510 (`permission_mode: PermissionMode = PermissionMode.ASK` defaults), :227 + :704–723 (`self._usage` process-local), src/paa/ledger/mandate.py:276-512 (policy hash omits `models.escalate_at_or_above`/`escalation_forbidden_modes`), src/paa/runtime.py:171-187 (adapter drops `session_id` from escalation records)
- Root cause: The router's safety default is only as good as the caller's threading; the authority record pins task policy but not escalation policy; token accounting is in-memory.
- Trigger: Any `complete*` call that omits `permission_mode`; operator changes escalation settings while tasks run; restart.
- Expected: Unknown mode → most restrictive (the constructor itself uses LOCKDOWN when modeless, router.py:216-220); escalation policy identity pinned where the mandate pins task policy; usage survivable.
- Actual: Entry-point default is the permissive ASK; `MODEL_ESCALATED` payloads carry mode+modality but not the floor/forbidden-mode values in effect; usage counters reset on restart.
- Impact: A future caller can re-introduce a silent-escalation path; the ledger cannot prove which escalation policy governed a crossing; spend accounting drifts across restarts.
- Recommended fix: Flip the entry-point default to LOCKDOWN (match the constructor); include escalation settings in the effective-policy hash or stamp them into `MODEL_ESCALATED`; persist usage or derive it from ledger payloads.
- Missing test: A test that calls `complete_structured` without `permission_mode` under a LOCKDOWN deployment and asserts the frontier is never touched.

### [F-26-07] Task-lineage cancellation is unrecorded: no CancelledError arm, queue message stranded (F)
- Severity: Medium
- Confidence: confirmed
- Category: audit truthfulness / consistency
- Component: pipelines/builtin + orchestrator + daemon
- Location: src/paa/pipelines/builtin.py:1071-1138 (no CancelledError arm — contrast coder/loop.py:343-352, src/paa/coder/pipeline.py:544-548 which shield a FAILED row), src/paa/agents/orchestrator.py:808-821 (only `PaaError` handled), src/paa/daemon.py:187-195 (`except Exception` misses `CancelledError`; no nack on the unwind)
- Root cause: `asyncio.CancelledError` is a `BaseException`; neither the pipeline nor the host nor the dispatch loop records or closes anything when a run is cancelled mid-step.
- Trigger: `paa serve` shutdown (daemon.py:123-137 cancels loop tasks) while a worker call is in flight; or Ctrl-C on a foreground run.
- Expected: A cancelled run records a truthful outcome (cancellation/`FAILED(reason=cancelled)` like the coder/chat surfaces do) and releases the queue claim.
- Actual: Lineage stays at EXECUTION_STARTED (non-terminal), run row stays IN_FLIGHT, message stays `claimed` with no attempt bump; only the next boot sweep closes the gap.
- Impact: A deliberate operator cancel is indistinguishable from a crash; resume may re-execute effects the operator meant to stop.
- Recommended fix: Mirror the coder loop's shielded FAILED write in `_execute_steps`; nack (not just drop) the message in a `finally`/BaseException arm in `_claim_and_run`.
- Missing test: Cancel a task mid-worker and assert the lineage gains a terminal/cancel row and the message is nacked.

### [F-26-08] Visibility-timeout machinery is unreachable: `reclaim_expired` has no production caller; long tasks strand claims (F/H)
- Severity: Medium
- Confidence: confirmed
- Category: reliability
- Component: storage/queue + daemon
- Location: src/paa/storage/queue/sqlite_backend.py:341-381 and redis_backend.py:429+ (implementations), grep-verified zero callers in src; src/paa/config.py:700 (`visibility_timeout_seconds=300`); src/paa/daemon.py:175-196 (claims a batch of 4, then runs them sequentially)
- Root cause: The claim/ack contract depends on a reaper that is never scheduled; a task running longer than 300 s leaves its sibling claims expired, and a consumer that dies mid-run leaves its own claim expired — with no path back to `ready` until process restart (and even then only via the ledger sweep, not the queue).
- Trigger: Any task exceeding 300 s while others are claimed; any consumer death.
- Expected: `reclaim_expired` runs periodically (the backend docstrings describe it as the crash-recovery path and the poison-message ceiling).
- Actual: Expired claims sit forever during a daemon's lifetime; `attempts` never bumps on timeout, so the documented dead-letter protection is dead code (tests call `reclaim_expired` directly — tests/storage/test_queue.py:274-304 — masking the wiring gap).
- Impact: Stranded work; dead-letter ceiling unenforceable; operator-visible queue depth drifts from reality.
- Recommended fix: Call `reclaim_expired()` in the dispatch loop (or a dedicated loop); consider per-message visibility budgets derived from modality.
- Missing test: A daemon-level test with a visibility timeout shorter than a task, asserting redelivery/dead-letter happens without a restart.

### [F-26-09] Unbounded ledger growth with O(all-events) boot verification on every CLI invocation (G)
- Severity: High
- Confidence: confirmed
- Category: performance / reliability
- Component: ledger/store + recovery + runtime/cli wiring
- Location: src/paa/ledger/store.py:586-589 (`verify_all_chains` — DISTINCT over whole table + per-lineage full reads) + :536-566 (per-event SHA-256 re-hash), src/paa/ledger/recovery.py:1299 (runs at every `boot_sweep`), src/paa/runtime.py:1403 (default `run_recovery=True`), src/paa/cli/main.py:147, cli/skills.py:79, cli/mcp.py:141, cli/chat.py:287, cli/acp.py:120, tui/chat/plain.py:811 (one-shot commands build a full Runtime), src/paa/ledger/store.py:608-646 (snapshots: zero callers — replay always from genesis)
- Root cause: No compaction/retention/archival for `system_state_ledger`; snapshots unimplemented; chain verification is recomputed from scratch on every process start, and one-shot CLI commands start the full runtime.
- Trigger: A long-lived home (the product's own premise — local-first, years of events).
- Expected: Boot and one-shot commands stay cheap as the ledger grows; old history compacted or snapshot-checked.
- Actual: Every `paa <cmd>` re-hashes every event and re-reads every lineage; `find_interrupted_calls_for_session` is bounded (10k, documented) but chain verification is not.
- Impact: Boot/CLI latency grows linearly forever; eventually the runtime becomes unusable without manual DB surgery (which the hash chain will then report as tampering).
- Recommended fix: Checkpoint digests (a rolling head-hash row) to verify incrementally; wire the existing snapshot API; gate full verification behind an explicit `paa verify` command.
- Missing test: A growth benchmark asserting boot-time/CLI-time bounds at N events (no performance test exists for the sweep).

### [F-26-10] The 8 KB ledger payload limit is not enforced on task lineages; context packets land inline (G)
- Severity: Medium
- Confidence: confirmed
- Category: performance / correctness
- Component: ledger/events + pipelines/builtin
- Location: src/paa/ledger/events.py:271, 440–463 (`BLOB_THRESHOLD_BYTES`, `maybe_blob_payload` — callers only in coder/journal.py:463 and pipelines/journal.py:242), src/paa/ledger/store.py:247-265 (insert writes `dumps(event.payload)` verbatim), src/paa/pipelines/builtin.py:987-994 (`CONTEXT_HYDRATED` payload = whole context packet)
- Root cause: The blobbing subsystem exists but was wired only to the coder/pipeline journals; the orchestrator's `emit` never blobs.
- Trigger: A large hydrated context (big workspace, wide gatherer packet) or a large plan.
- Expected: payloads over 8 KB are stubbed to cold-lake blobs (N2.6).
- Actual: Unbounded inline JSON per lineage row — amplifier for F-26-09 and for the hash-chain re-verification cost.
- Impact: Row bloat, slower replays, larger WAL; the documented limit is false for the main ledger.
- Recommended fix: Blob oversized payloads in `ChiefOrchestrator.emit` (the store already accepts the two-key stub shape).
- Missing test: A store-level test appending an oversized task payload and asserting a stub + blob is written.

### [F-26-11] Concurrent boots double-recover and double-drive tasks: no sweep lock, no task lease, requeue not idempotent (H)
- Severity: High
- Confidence: confirmed
- Category: consistency / correctness
- Component: ledger/recovery + storage/queue + daemon
- Location: src/paa/ledger/recovery.py:1043-1082 (sweep, no lock), :1401–1434 (`_requeue` — unconditional enqueue), src/paa/storage/queue/sqlite_backend.py:672-777 (`SqliteDistributedLock` — zero production callers), src/paa/agents/orchestrator.py:504-525 (`run` guards only on `is_terminal`), src/paa/cli/main.py:137 (one-shot commands run the sweep beside a live daemon)
- Root cause: Task ownership is message-level only; the sweep and the queue can both hand the same correlation to two drivers; the purpose-built lock abstraction is unused.
- Trigger: Two processes starting simultaneously (or `paa chat`/`paa skills list` while the daemon is up) with an open lineage on disk.
- Expected: One owner per lineage; one requeue per sweep per lineage.
- Actual: Both sweeps enqueue; both daemons drive the same task concurrently; ledger dedup hides duplicate events while provider calls and sandbox effects execute twice.
- Impact: Duplicate side effects and spend; interleaved histories; recovery "idempotency" holds for records but not for work.
- Recommended fix: Take a `queue_locks` lease (e.g., `lock:task:<cid>`) around sweep-requeue and around `run`; make `_requeue` idempotent via a discriminator-derived queue key.
- Missing test: Two concurrent `boot_sweep` calls over one open lineage asserting a single requeue, and two concurrent `run(cid)` calls asserting a single driver (both would fail today).

### [F-26-13] Activate-later path and registry reads never re-verify skill bytes or provenance (I)
- Severity: Medium
- Confidence: confirmed
- Category: security
- Component: chat/extensions + skills/registry
- Location: src/paa/chat/extensions.py:660-712 (`activate` → `_activate_staged` rebuilds the contract from staged bytes; `_directory_hash` recorded as provenance but never compared to the marketplace row's signed `content_hash`; AST gate not re-run), src/paa/skills/registry.py:456-484 (`_row_to_contract` serves any parseable row; `source_checksum`/`signature` unverified)
- Root cause: The five gates run once, at install; activation and dispatch trust the disk and the table.
- Trigger: Files modified under `skills/installed/<name>/<version>/` between install and `activate <name>`; or a hand-edited registry row.
- Expected: Activation is provably of the gated bytes (hash equality with the signed manifest) or refused.
- Actual: Tampered bytes activate with a fresh checksum recorded as if it were provenance; the marketplace row still says `signature_state=valid`.
- Impact: A same-user attacker (or a restore from an untrusted backup) swaps skill code post-gate; the audit trail looks legitimate.
- Recommended fix: Compare `_directory_hash(staged)` against the `marketplace_packages.content_hash` of the matching install before activation; fail closed on mismatch.
- Missing test: Install → tamper staged file → activate → assert refusal (no such test exists).

### [F-26-14] Declared read-only skill mount is unenforced on the default PROCESS backend; no invocation-time re-scan (I)
- Severity: Medium
- Confidence: confirmed
- Category: security
- Component: skills/adapters/claw_hub + sandbox/subprocess_backend
- Location: src/paa/skills/adapters/claw_hub.py:447-453 (declares `read_only_mounts`), src/paa/sandbox/subprocess_backend.py:843-848 (logs `read_only_mounts_ignored` and proceeds), src/paa/marketplace/installer.py:190-204 (AST gate runs at install only)
- Root cause: The TOCTOU defence the contract claims ("code that can rewrite itself between the security scan and execution defeats the scan", contracts.py:361-364) is only real on NAMESPACE+ backends; on the target's default backend it is a warning line.
- Trigger: Any installed skill (or same-user process) rewriting its entrypoint between dispatches.
- Expected: Either enforce (containment) or fail closed on backends that cannot honour the mount.
- Actual: Skill code is re-read from disk at each invoke with no integrity check against the installed checksum.
- Impact: The install-time AST gate can be silently defeated on the default backend; partially disclosed by the security doc's "subprocess is not real containment", but this specific declared control degrades silently rather than refusing.
- Recommended fix: Have the adapter verify the entrypoint's digest against `source_checksum` before each invoke (cheap, backend-independent), or refuse dispatch when `is_real_containment` is false and the contract declares read-only mounts.
- Missing test: An adversarial probe asserting a skill cannot mutate its own directory on the active backend, or that dispatch refuses when it did.

### [F-26-15] Observed bundle rows are never checked against their cited evidence bytes (J)
- Severity: High
- Confidence: confirmed
- Category: security / verification integrity
- Component: attest/bundle + attest/verify
- Location: src/paa/attest/bundle.py:738-756 (row accepted if `evidence_sha256` names any blob in the bundle; command/exit_code/state taken from the caller verbatim), src/paa/attest/verify.py:991-998 (verifier checks digest membership only), src/paa/recorder/core.py:895-909 (honest producer path, for contrast)
- Root cause: The observed/asserted split's enforcement is existence-of-citation, not agreement-of-content; the verifier never opens the cited `paa-record/1` blob to confirm the claimed command/exit_code appear in it.
- Trigger: A bundle whose commands section claims `["pytest","-q"], exit_code=0, state="tool_executed"` citing a genuine flight-record blob of different content (or an observe bundle of a different command).
- Expected: `paa verify` on a clean machine catches a claim its own bytes contradict — the docstring's "quietly-false citation" rule taken to content, not just existence.
- Actual: Verdict is green (manifest/blobs/chain/signature all pass); the mislabeled row is presented to the reviewer as observed evidence.
- Impact: The one offline-catchable form of "claims success for a command that never ran" is missed; the observed badge — the format's trust signal — is forgeable without fabricating any bytes.
- Recommended fix: In `verify_bundle`, for each observed row, parse the cited blob (observe summary or paa-record event) and check command/exit_code agreement; in the builder, derive rows only from the cited blob's parsed content.
- Missing test: A verifier test building a bundle whose observed row contradicts its cited blob and asserting `verify_bundle` fails (today it passes).

### [F-26-16] Boot sweep closes the in-flight calls of a live session in another process (invented: recovery during active recording) (K)
- Severity: High
- Confidence: confirmed
- Category: correctness / consistency
- Component: ledger/recovery
- Location: src/paa/ledger/recovery.py:1117-1136 (coder-lineage branch closes every outcome-less PROPOSED), :707–743 (`close_interrupted_calls` — FAILED(reason=interrupted)), :914–916 (safety claim covers only already-closed calls)
- Root cause: The sweep's safety argument ("a turn the loop already closed is in the resolved set") covers only *completed* calls; a call currently executing in process A has a PROPOSED row and no outcome, which the sweep in process B cannot distinguish from a crash — there is no lease/heartbeat/liveness marker on a live session.
- Trigger: `paa record run` (or any coder/chat session) active in process A; process B boots (CLI one-shot, daemon start) and runs its sweep.
- Expected: A live session's in-flight call is left alone (or the sweep is refused while another process is live).
- Actual: The sweep writes `TOOL_CALL_FAILED(reason=interrupted)` for a call that is still running; when the call finishes, the loop's COMPLETED lands after the false FAILED — the audit shows both, and D-6 downstream treats the call as unknown-outcome.
- Impact: False crash records, double-closed calls, and the exact "interrupted" misclassification the sweep exists to avoid; worse the more CLI commands are used beside a live session (widespread given F-26-09's wiring).
- Recommended fix: Stamp a per-session liveness mark (heartbeat row/PID lease) and have the sweep skip lineages with a fresh mark.
- Missing test: Sweep executed while a second "process" holds an in-flight PROPOSED with a fresh heartbeat → assert no close. (No concurrency test exists for the sweep at all.)

### [F-26-17] Caller-supplied `recorded_at` manipulates recovery ordering and head freshness (invented: timestamp manipulation) (L)
- Severity: Low
- Confidence: confirmed
- Category: correctness / robustness
- Component: ledger/events + ledger/store
- Location: src/paa/ledger/events.py:172 (`recorded_at` caller-supplied, only tz-checked), src/paa/ledger/store.py:292-307 (head `updated_at` = event's `recorded_at`), :348–360 (`open_correlations` ordered by `updated_at ASC` with limit), src/paa/memory/tier.py:232 and src/paa/improve/pipeline.py:567 (internal callers already pass synthetic timestamps)
- Root cause: The store never clamps or stamps `recorded_at` server-side; ordering and staleness derive from an unverified field.
- Trigger: Any event written with a far-future `recorded_at` (a bug or a same-user attacker) pushes the lineage's head `updated_at` out; with more than `limit` open lineages it is evicted from every sweep.
- Expected: Append time is the store's clock (like `sequence_id`); recorded_at is display metadata.
- Actual: Future/backdated stamps flow into `updated_at`, `age_seconds` (src/paa/ledger/store.py:98-99), sweep ordering, and the digest (so later "correction" would break the chain).
- Impact: Low in the single-user model (no remote writer), but a one-line bug in any emitter can silently starve recovery; also undermines "when did this happen" audit queries.
- Recommended fix: Stamp `recorded_at` in `LedgerStore.append` (keep the caller's value in a payload field if needed).
- Missing test: A store test asserting the persisted `recorded_at` equals append time regardless of the input event.

### [F-26-18] `HUMAN_GATE_CLEARED` with an unrecognised `resume_phase` breaks the fold's totality guarantee (invented) (M)
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: ledger/replay
- Location: src/paa/ledger/replay.py:378-380 (`TaskPhase(payload.get("resume_phase", ...))` raises `ValueError` on an unknown string), :12–13 (docstring: "it must never raise on an event it does not recognise"), downstream src/paa/ledger/recovery.py:1139-1150 (lineage becomes UNRECOVERABLE)
- Root cause: One `match` arm constructs an enum from payload data; every other unknown/malformed input is absorbed.
- Trigger: A corrupt/foreign/hand-edited `HUMAN_GATE_CLEARED` row (or a future writer bug) with `resume_phase: "GARBAGE"`.
- Expected: The fold records the anomaly and continues (`unknown_events`), per the totality contract.
- Actual: `project()` raises; `run()` and the sweep report the lineage UNRECOVERABLE; a human gate that a human *did* clear can never be resumed.
- Impact: Low likelihood (only `clear_human_gate` writes valid values today), high cost when hit — a corrupted row wedges a parked task permanently.
- Recommended fix: Fall back to `TaskPhase.EXECUTING` and record `unknown_events` on a bad value, matching the fold's own rule.
- Missing test: `apply_event` test with a malformed `resume_phase` asserting no raise.

### [F-26-19] Mandates never expire — no TTL/validity window anywhere (invented: clock skew across mandate expiry) (N)
- Severity: Low
- Confidence: confirmed
- Category: roadmap gap / security
- Component: ledger/mandate
- Location: src/paa/ledger/mandate.py:161-162 (`Scope`: workspace/permission_mode/budget/pipelines — no expiry), :180–228 (`Mandate` — no validity window)
- Root cause: The authority record has a step budget but no time bound; there is no expiry for clock skew to act on.
- Trigger: An approved mandate/gate reused indefinitely; a machine with a skewed clock reordering "granted" vs "executed" is currently meaningless.
- Expected (VISION-direction): authority that lapses; at minimum a recorded validity window the runtime can check on dequeue.
- Actual: A mandate granted once authorises every future dequeue of that lineage, including all recovery re-drives.
- Impact: Broadens the blast radius of any granted authority; blocks the intended "clock skew vs expiry" hardening.
- Recommended fix: Add `expires_at` to Scope, checked at dequeue/resume with a monotonic-vs-wall-clock policy.
- Missing test: n/a (roadmap gap — no test expected until the feature exists).

### [F-26-20] Recovery sweep handles at most 1,000 open lineages; the rest are silently unswept (invented) (O)
- Severity: Low
- Confidence: confirmed
- Category: correctness
- Component: ledger/store + ledger/recovery
- Location: src/paa/ledger/store.py:379-391 (`open_correlations(limit=1000)` default), src/paa/ledger/recovery.py:1043-1061 (`boot_sweep(limit=1000)`; `report.scanned = len(heads)`), :1106–1115 (permanently-open tier lineage permanently occupies a slot)
- Root cause: A capped oldest-first page with no continuation and no signal that lineages were left behind.
- Trigger: More than 1,000 open lineages (a busy home plus chat/coder/system lineages that stay non-terminal by design).
- Expected: The sweep either pages through all open lineages or states how many it skipped.
- Actual: Lineages beyond the cap are never recovered until older ones go terminal; `scanned` reads as if the sweep was complete.
- Impact: Slow starvation of recovery under load; silent (the report has no `truncated` flag).
- Recommended fix: Loop pages to exhaustion, or add `truncated: true` to the report and log it.
- Missing test: A sweep test with >limit open lineages asserting full coverage or an explicit truncation marker.

## Tests inspected

- **tests/adversarial/test_adversarial_probes.py (499)** — the only adversarial suite; scope is *coder tool boundaries only* (scoped allow-rule smuggling, symlink/`..` jail escapes, case-shifted `.ENV`, env canary leak, forged git flags). Excellent within its scope; none of scenarios A–J is represented there.
- **tests/ledger/test_recovery.py (622)** — sweep idempotency, human-gate parking, retry-ceiling abandon, drift/rollback with a *fake snapshotter injected by the test* (lines 367–456), one-bad-lineage isolation. Confirms the drift machinery works when wired — and thereby that the production wiring gap (F-26-02) is untested. No concurrency tests (F-26-11, F-26-16).
- **tests/storage/test_queue.py** — claim atomicity, nack ceilings, `reclaim_expired` called directly (274–304, 629) — machinery proven, wiring never (F-26-08).
- **tests/models/** — `test_router_lockdown.py` (336), `test_router_policy.py` (364), `test_escalation_audit.py` (414), `test_key_secrecy.py` (376), `test_router_concurrency.py` (300): LOCKDOWN-first, pre-frontier audit writes, key redaction all pinned. No test for the permissive entry-point default (F-26-06).
- **tests/attest/test_verify.py (733) / test_bundle.py (461)** — blob/chain/signature/key/workspace doors. No test crosses an observed row's claims against its cited blob (F-26-15).
- **tests/chat/test_chat_events.py** — boot_sweep chat-lineage exemptions; **tests/daemon/test_drain_e2e.py, test_maintenance_loop.py** — ingestion/curation loops, no dispatch-cancellation coverage (F-26-07).
- Inventory-level gaps confirmed by inspection: zero tests for `runtime.py`/`daemon.py` composition wiring (the exact layer where F-26-02/08/11 live), and `tests/adversarial` contains no cross-subsystem (ledger×queue×sandbox×memory) probes.

## Conclusions

The *records* layer is the strongest part of this codebase: the hash chain, per-lineage advisory locking, idempotency-key discipline, the escalation audit event, the five-gate installer, and the attest bundle's integrity doors are all genuinely built and honestly documented, with several failure modes already fixed in-code and pinned by tests (gate discriminators, escalation nonce, unanchored allow rules). The failures found here concentrate in the *wiring* layer: the recovery engine's workspace half, the queue's reclaim half, the graph half of memory, and the payload/blob limit are all implemented-but-never-driven, and every one of them is masked by unit tests that inject the missing dependency directly. The second concentration is *ownership*: nothing in the runtime distinguishes "crashed" from "running elsewhere" (F-26-11, F-26-16), which turns two ordinary operations — a second boot and a CLI one-shot — into duplicate work and false crash records. The attestation format's one offline-catchable falsehood (row↔evidence disagreement) is exactly the check it does not do (F-26-15). Severity discipline: no Blockers; the Highs (F-26-01/02/04/09/11/15/16) are all confirmed in code paths read end to end.

## Unresolved concerns

1. **Postgres substrate untested here**: cross-process conclusions rest on `pg_advisory_xact_lock` and the savepoint recovery code; neither engine was executed. The Redis queue backend (`redis_backend.py`) was not read in full — its claim atomicity and lock TTLs deserve their own pass.
2. **`hot_serving_policy_rules` management path**: the security doc flags that no UI/API writes rules; if rules are written out-of-band, F-26-04's blast radius depends on how often operators do so. The intended write path could not be determined from source.
3. **`attest` trust chain end-to-end**: `load_or_generate_key` stores the private key under `PAA_HOME/attest/` with mode 0600 on POSIX only; whether the CLI transports/pins keys across machines (the `--trust` workflow) could not be traced to real usage beyond the flags.
4. **`marketplace/registry_client.py` and `skills/adapters/mcp.py`** were not read in full; MCP-tool skill permission enforcement (`manifest ∩ mandate ∩ policy`, extensions.py:940-1038) is asserted by docstrings not verified line-by-line.
5. **Windows specifics**: `_WindowsJobObject` and `taskkill` tree-kill paths were read structurally only; a re-cancellation during the cancel handler (`subprocess_backend.py:933` awaits `_kill_tree` unshielded inside `except CancelledError`) looked fragile but the failure shape could not be confirmed on the target OS.
6. **`openai_compatible_provider.py` / `anthropic_provider.py` / `gemini_provider.py`** were not read; Scenario E's secret-handling conclusions rest on `models/base.py` redaction and the router, not on each provider's error surfaces.
