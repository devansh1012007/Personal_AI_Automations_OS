# Agent 05 — Mandates, Deterministic Policy, Approvals & Attested Bundles

Audit of /tmp/paa-full-audit/repo (read-only). Task ID W1-05. Central claim under test: "Models propose; deterministic policy decides."

## Scope assigned

Per `skills/agent-05-mandates-policy/SKILL.md`:

- `src/paa/ledger/mandate.py`
- `src/paa/agents/policy.py`
- `src/paa/coder/permissions.py`
- `src/paa/attest/` (bundle, verify, format)
- `tests/attest/`, `tests/adversarial/` (authorization tests)
- ADRs 0015, 0034, 0035, 0038, 0040

Checklist: mandate lifecycle, requester identity, policy versioning under retry-after-queue, fail-closed enumeration, approval-record binding, mutating-vs-read-only classification (tool table enumerated, not assumed), privilege-escalation paths, denied-action auditing, attested bundles (Scenario J), cost-gate advisory-only truthfulness.

## Files actually reviewed (exact list, with LOC)

Primary scope (read in full):

| File | LOC |
|---|---|
| src/paa/ledger/mandate.py | 394 |
| src/paa/agents/policy.py | 404 |
| src/paa/coder/permissions.py | 290 |
| src/paa/attest/__init__.py | 54 |
| src/paa/attest/bundle.py | 897 |
| src/paa/attest/verify.py | 712 |
| src/paa/attest/format.py | 158 |
| tests/attest/conftest.py | 14 |
| tests/attest/test_bundle.py | 461 |
| tests/attest/test_verify.py | 733 |
| tests/attest/test_cli.py | 567 |
| tests/adversarial/test_adversarial_probes.py | 499 |

Supporting files read (dependencies traced, not re-audited for their own scope):

| File | LOC |
|---|---|
| src/paa/agents/orchestrator.py | 927 |
| src/paa/agents/base.py | 398 |
| src/paa/agents/delegation.py | 172 |
| src/paa/agents/reasoning.py | 483 |
| src/paa/pipelines/builtin.py | 862 |
| src/paa/runtime.py (submit/run/refuse paths) | 977 |
| src/paa/coder/loop.py | 519 |
| src/paa/coder/agent.py | 424 |
| src/paa/coder/journal.py | 561 |
| src/paa/coder/pipeline.py | 739 |
| src/paa/coder/runtime_tools.py | 976 |
| src/paa/memory/touch.py | 48 |
| src/paa/memory/facts.py (query/decay paths) | 1312 |
| src/paa/memory/curator.py (cost-gate block) | 570 |
| src/paa/observe/bundle.py | 434 |
| src/paa/cli/attest.py | 501 |
| src/paa/cli/pipeline.py (coder door) | 915 |
| src/paa/api/app.py | 403 |
| src/paa/daemon.py | 483 |
| src/paa/core/types.py (permission model) | 728 |
| tests/agents/test_policy.py | 1078 |
| tests/agents/test_orchestrator.py (gate tests) | 1172 |
| tests/ledger/test_mandate.py | 509 |
| tests/coder/test_new_integration.py | 306 |
| tests/coder/test_journal.py | 602 |
| tests/coder/test_permissions.py | 81 |

ADRs read in full: 0015, 0034 (incl. amendment), 0035, 0038, 0040; ADR-0046 payload contract (relevant sections).

## Execution paths traced

1. **Mandate lifecycle** — CLI/API/coder assert requester -> `explicit_mandate` (mandate.py:339-554, server stamps `effective_policy_version`) -> `Runtime.submit` (runtime.py:312-346) re-checks hash and basis, refuses stale/non-explicit with a `MANDATE_REFUSED` lineage (src/paa/runtime.py:360-376) -> `ChiefOrchestrator.submit` writes `MANDATE_GRANTED` as head event (orchestrator.py:325-336) -> `TASK_REQUESTED` -> queue enqueue. Refusal record carries reason + policy hash, no scope/basis. Basis counting never folds implicit into coverage (mandate.py:381-607).
2. **Policy gate** — plan rendered to one blob (`_render`, src/paa/agents/policy.py:689-726, space-joins argv) -> permissions check (unknown permission refuses, policy.py:215-221) -> LOCKDOWN net scan + declared-egress refusal (213-230) -> SAFE irreversible table (232-239) -> path guard (241-251) -> operator rules from DB (253-278) -> anti-goals, cosine or phrase, embedder failure blocks (280-319) -> risk score (323-334, one shared matcher) -> gate decision per mode (336-370). No model dependency — structural (no provider import; pinned by `TestStructuralModelFreedom`).
3. **Gate -> park -> human -> resume** — `check_policy` (pipelines/builtin.py:371-492): open question held (426-436), human ruling *is* the decision, `released_by: human` + risk score carried (408-425), else `AWAITING_HUMAN_ATTESTATION` via `open_gate` with per-stage discriminator `gate:<role>:<answered+1>` (orchestrator.py:744-784); release names the question (orchestrator.py:889-903); ADR-0034 amendment verified implemented, including redelivery suppression semantics.
4. **Coder loop authorization** — `ToolPermissionPolicy.evaluate` precedence deny > PLAN-mutating > allow > ask > mode default (src/paa/coder/permissions.py:221-267); unknown tool refused before permission check (src/paa/coder/loop.py:257-260); ASK with no confirm callback auto-denies (src/paa/coder/loop.py:153-155, 384-386); journal PROPOSED before any permission decision (src/paa/coder/loop.py:294-299); denials journalled with reason (TOOL_CALL_DENIED). Adversarial probes cover allow-anchoring, deny containment, PLAN glob squatting, jail escapes, git argv smuggling, env isolation — all assert *no side effect*, not just a refusal message.
5. **Attest build/verify** — started skeleton -> evidence blobs (T1/final/resume=none gates, src/paa/attest/bundle.py:465-506) -> observed rows validated against in-bundle digests (697-727) -> six sections, chain, signed header incl. blob index and signature claims (807-840) -> final atomic manifest. Verifier: five named doors + optional workspace equivalence; hostile shapes are structured failures; `self-asserted key` never reported as `trusted`; hmac fallback never verifies unless explicitly allowed (format.py:132-158).
6. **Retry-after-queue** — daemon claims from `ORCHESTRATOR_CORE` and calls `rt.run(cid)` (daemon.py:150-171) -> `orchestrator.run` re-projects and continues; **no mandate re-validation on this path** (see F-05-05). Recovery requeue (`ledger/recovery.py::_requeue`) feeds the same path.
7. **Delegation** — mediated only through `mediate_delegation` (orchestrator.py:577-653); depth/cycle/node bounds before the callee runs; child ctx inherits `permission_mode` (src/paa/agents/base.py:249-267). No mandate object propagates to a delegated child — the mandate is lineage-scoped, and delegation stays on the same correlation, so the grant travels implicitly; the delegation graph carries no scope narrowing of its own.

Tool table enumerated myself: `READ_ONLY_TOOLS` (runtime_tools.py:86-97) = check_runtime, list_tasks, task_status, read_ledger, verify_ledger, recall_facts + FS_READ_TOOLS (read_file, glob, grep) + GIT_READ_ONLY_TOOLS (git_status, git_diff); mutating = `DEFAULT_MUTATING_TOOLS` globs (permissions.py:174-185) + `MUTATING_RUNTIME_TOOLS` (submit_task, run_task, remember_fact, agent.py:82) + GIT_MUTATING_TOOLS (git_stage, git_commit). Classification check found one read-only tool that writes (F-05-09) and one door that loses the runtime mutating set (F-05-02).

## Findings

### [F-05-01] SUPERVISED human gate is decided by the planner-authored `mutates` flag
- Severity: High
- Confidence: confirmed
- Category: security
- Component: agents/policy.py (gate) + agents/reasoning.py (planner schema)
- Location: src/paa/agents/policy.py:519-522 (`if any(s.get("mutates", True) for s in steps)`); src/paa/agents/reasoning.py:72, 155-178 (schema declares `mutates` as a model-writable boolean and the normaliser passes it through untouched); src/paa/core/types.py:548-550.
- Root cause: the SUPERVISED branch of `_needs_gate` consults only the step's declared `mutates` field and never consults the *computed* risk score, even though `_risk_score` (src/paa/agents/policy.py:524-535) already derived a deterministic floor (0.8 for irreversible patterns, 0.5 for net patterns) from the same blob. `mutates` is a model-authored plan field.
- Trigger: under `PermissionMode.SUPERVISED`, a plan step such as `{"action": "rm -rf /data", "mutates": false}` (or any mutating step declared `mutates: false`) — the gate returns `(False, "")` and the plan is approved with no human gate. ADR-0034's hard-won "the gate is a gate" property is bypassed at the plan-check stage by the model's own declaration.
- Expected: "Models propose; deterministic policy decides." Mutation-ness under SUPERVISED should be decided deterministically — e.g. gate when any step declares `mutates`, **or** the computed risk exceeds a floor, **or** the blob matches a mutating signature — never solely on a model-supplied boolean.
- Actual: the model's boolean is the decision. The irreversible/net floors feed only SAFE blocking, ASK's >=0.5 rule and AUTO's confidence floor; the SUPERVISED branch reads none of them.
- Impact: a compromised/injected planner (or a planner that simply mislabels) executes destructive or mutating work in SUPERVISED — the mode whose contract is "gates every mutating step" — with no human in the loop. SAFE and ASK retain their deterministic floors for pattern-shaped actions; SUPERVISED has none.
- Recommended fix: in `_needs_gate`'s SUPERVISED branch, gate when `any(s.get("mutates", True))` **or** the computed `risk >= <floor>` (reuse the shared matcher's verdict); optionally cross-check `mutates: false` against the irreversible table and refuse the contradiction rather than honour it.
- Missing test: in tests/agents/test_policy.py `TestHumanGating` — "a step whose action matches an irreversible pattern but declares `mutates: false` still requires a human gate under SUPERVISED (and scores 0.8 under ASK/AUTO)". Existing tests only pin `mutates: True` gating and `mutates: False` skipping (tests/agents/test_policy.py:922-932), which is exactly the bypass.

### [F-05-02] PLAN-mode guarantee is broken on the `paa pipeline run coder.tool-loop` door
- Severity: High
- Confidence: confirmed
- Category: security
- Component: coder/permissions.py consumers (cli/pipeline.py vs coder/agent.py)
- Location: src/paa/cli/pipeline.py:581-588 (`ToolPermissionPolicy(mode=resolved_mode)` — no `mutating_tools` extension); contrast src/paa/coder/agent.py:244-256 (the `paa agent` door passes `mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS)`); src/paa/coder/permissions.py:174-185, 263-265.
- Root cause: `submit_task`, `run_task` and `remember_fact` match no `DEFAULT_MUTATING_TOOLS` glob; the runtime mutating set exists only as the extension tuple that `CoderAgent.build` adds. The pipeline door builds its facade with the base policy, so those three names are unclassified.
- Trigger: `paa pipeline run coder.tool-loop --mode plan` (cli/pipeline.py:542-592 drives `CoderLoopFacade` over `CoderAgent.build`'s full tool catalogue, which always includes the runtime tools — agent.py:387-417). The model calls `submit_task`/`run_task`/`remember_fact`; `evaluate` finds no deny, PLAN's `_is_mutating` is False, and `_mode_default` returns ALLOW ("plan mode allows read-only tools", permissions.py:263-265).
- Expected: PLAN mode means "this runtime does not change" — the coder agent's own docstring (agent.py:71-82) says exactly this and warns that a mutating tool escaping the tuple becomes plan-mode-exempt by accident.
- Actual: the escape is live on one of the two production doors. A plan-mode run can write task lineages to the ledger, execute queued tasks, and write memory facts.
- Impact: a safety posture the operator selects is silently not enforced on the pipeline door; also asymmetric — this door lacks the READ_ONLY standing-allow, so ASK prompts more (safe) while PLAN allows more (unsafe).
- Recommended fix: hoist the extended mutating tuple into `ToolPermissionPolicy` itself (make `DEFAULT_MUTATING_TOOLS` include the runtime tools) or give `CoderLoopFacade`'s default policy the same extension; add a coverage lock that enumerates every `ToolPermissionPolicy(` construction site.
- Missing test: in tests/coder/test_new_integration.py, construct the policy exactly as cli/pipeline.py:587 does (base tuple) and assert `PLAN` refuses `submit_task`/`run_task`/`remember_fact`. The existing `TestPolicyMatrix` only exercises the extended `_policy()` helper (test_new_integration.py:88-96), so the un-extended construction is untested.

### [F-05-03] LOCKDOWN's declaration-independent network scan misses common egress spellings, and is the only enforcement on hosts whose sandbox cannot sever the network
- Severity: Medium
- Confidence: confirmed
- Category: security
- Component: agents/policy.py (LOCKDOWN check) + sandbox substrate
- Location: src/paa/agents/policy.py:89-91 (`_NET_PATTERNS = requests\.|urllib|httpx\.|socket\.|curl\s|wget\s|aiohttp`); policy.py:413-430 (`_check_lockdown`); src/paa/sandbox/subprocess_backend.py:1124 and 1239 ("NETWORK DENIAL IS NOT ENFORCED HERE"); src/paa/core/types.py:571-573 (the comment claiming the sandbox "additionally severs the network namespace").
- Root cause: the air-gap's in-process enforcement is a fixed regex of HTTP-library tokens. `git push/fetch/pull`, `ssh`, `scp`, `rsync`, `nc`, `pip install`, `npm install`, `Invoke-WebRequest` and friends make network calls and match none of them. The declared-permission check (policy.py:402-405) catches egress only when the planner declares it — the exact "matter of the planner's honesty" the docstring says the scan exists to avoid.
- Location: src/paa/agents/policy.py:86-88 (`_NET_PATTERNS = requests\.|urllib|httpx\.|socket\.|curl\s|wget\s|aiohttp`); policy.py:250-267 (`_check_lockdown`); src/paa/sandbox/subprocess_backend.py:1139 and 1239 ("NETWORK DENIAL IS NOT ENFORCED HERE"); src/paa/core/types.py:571-573 (the comment claiming the sandbox "additionally severs the network namespace").
- Root cause: the air-gap's in-process enforcement is a fixed regex of HTTP-library tokens. `git push/fetch/pull`, `ssh`, `scp`, `rsync`, `nc`, `pip install`, `npm install`, `Invoke-WebRequest` and friends make network calls and match none of them. The declared-permission check (policy.py:239-242) catches egress only when the planner declares it — the exact "matter of the planner's honesty" the docstring says the scan exists to avoid.
- Trigger: LOCKDOWN task whose plan contains `git push origin main` (declared permissions empty) on a deployment whose sandbox backend is `SubprocessSandbox` (the ADR-0015 target machine is Windows, where that is the default): the scan misses it, `_check_permissions` sees nothing, and execution runs on a host network stack that the backend explicitly cannot sever (it logs `network_not_severed`).
- Expected: the air-gap promise ("network egress attempted under LOCKDOWN") enforced against the blob for the egress spellings a reviewable list can name, with the honest caveat that the residual guarantee is the sandbox's.
- Actual: only five HTTP-shaped tokens are covered; Docker/WSL backends do sever the network, so the impact is backend-dependent — but the code and comments present the scan as enforcement, not as a heuristic.
- Impact: on subprocess-backend hosts, LOCKDOWN egress via non-HTTP tools is gated by nothing deterministic. Mitigations exist and are real (docker/wsl `--net` severance, `allow_network=False` default at sandbox/base.py:245) but are not universal.
- Recommended fix: extend `_NET_PATTERNS` with the common egress verbs (`git (push|fetch|pull|ls-remote)`, `ssh`, `scp`, `rsync`, `nc`, `pip install`, `npm install`, `Invoke-WebRequest`), and surface in the LOCKDOWN refusal/log which sandbox backend actually severs the network, mirroring the honesty flags the bash tool already carries.
- Missing test: in tests/agents/test_policy.py `TestLockdown` — a parametrised list of non-HTTP egress spellings (`git push`, `ssh host`, `pip install pkg`) that must be refused under LOCKDOWN without any declared permission.

### [F-05-04] Mandate scope is recorded but only one of its four fields is ever enforced
- Severity: Medium
- Confidence: confirmed
- Category: security/consistency
- Component: ledger/mandate.py consumers (runtime.py, orchestrator.py)
- Location: src/paa/ledger/mandate.py:265-268 (Scope: workspace, permission_mode, budget, pipelines); src/paa/runtime.py:328-332 (only `scope.pipelines` is checked, via `select(..., allowed=...)`); runtime.py:347-357 (`workspace_path` is forwarded to `TaskRequest` without any comparison against `resolved.scope.workspace`); src/paa/agents/orchestrator.py:709-717 (`_context_for` sets `permission_mode=self._mode` — the orchestrator's configured mode, never `scope.permission_mode`; budget comes from `MODALITY_PROFILES`, never `scope.budget`).
- Root cause: the scope dataclass documents four fields as "what the mandate covers", but the only consumption of a `Mandate`'s scope after construction is the pipeline-allowed check. No code path compares the run's workspace, mode or budget to the grant.
- Trigger: submit with a mandate whose `scope.workspace` is `/a` and `workspace_path="/b"`; or a mandate carrying `scope.permission_mode="SAFE"` submitted to a runtime configured AUTO. Both proceed; nothing records the divergence.
- Expected: either the scope is enforced at submit/run (refuse or clamp), or the fields are documented as descriptive-only. The module docstring's own standard ("a claim the ledger cannot defend") argues for enforcement.
- Actual: three of four fields are decorative; a reader of `MANDATE_GRANTED` cannot tell which constraints were real.
- Impact: an operator reading the ledger believes work was confined to the recorded scope. Bounded in practice because the same server stamps the scope at creation (api/app.py:342-351 mirrors the runtime's own mode), but nothing detects or prevents divergence, including mandates constructed programmatically.
- Recommended fix: at `Runtime.submit`, refuse (or emit a `MANDATE_REFUSED`-style divergence event) when `workspace_path` conflicts with `scope.workspace`, and either enforce `scope.permission_mode`/`scope.budget` or rename the fields to make their descriptive status explicit.
- Missing test: in tests/ledger/test_mandate.py — "a submission whose workspace_path differs from the mandate's scope.workspace is refused (or visibly recorded as divergent)".

### [F-05-05] Policy versioning is enforced at submit only; a queued or retried task runs after a policy change with no re-validation and no record of the applied policy
- Severity: Medium
- Confidence: confirmed
- Category: security/consistency
- Component: ledger/mandate.py + runtime.py + orchestrator/pipeline
- Location: src/paa/runtime.py:604-612 (the only hash comparison, in `submit`); src/paa/daemon.py:203-222 and src/paa/runtime.py:781 (queue/requeue run path goes straight to `orchestrator.run`, which re-validates nothing); src/paa/pipelines/builtin.py:481-491 and 408-424 (`POLICY_CLEARED` payload carries decision/risk_score/released_by — no policy hash, no mode); src/paa/ledger/mandate.py:26-31 (docstring: "a mandate whose hash no longer matches the effective policy is refused at submit time rather than applied").
- Root cause: the mandate's policy content-address binds the grant to a policy at creation; nothing re-derives that binding when execution actually happens (queue lag, crash, daemon restart, recovery requeue). The run applies the orchestrator's *current* configured mode (orchestrator.py:569), which may differ from the mandate's recorded policy, and writes no event naming the policy actually applied.
- Trigger: submit task in mode AUTO (mandate hash H1, queued); operator restarts the daemon with `policy.mode=SAFE`; daemon claims the message; the task runs — under SAFE, with a lineage whose head event still says H1 and no event recording the change.
- Expected: per the skill checklist and the module's own claim, a retried queued task either revalidates the mandate hash (refusing stale grants the way submit does) or records the effective policy version on the run's clearance event so the audit trail can answer "under which policy did it run?".
- Actual: neither. The answer is unanswerable from the ledger for any task that did not submit-and-run atomically.
- Impact: silent divergence between the authority record and the applied policy on exactly the path (retry-after-queue) the design's durability story emphasises. Direction of drift can be either way (tightening or loosening — an operator temporarily loosening the mode widens a previously queued task's execution).
- Recommended fix: record `policy_version` (and mode) on `POLICY_CLEARED`; optionally re-run the submit-time check at the top of `orchestrator.run` for lineages whose head event is a mandate.
- Missing test: in tests/ledger/test_mandate.py — "a queued task whose effective policy changes between submit and run is refused, or its clearance records the applied policy version".

### [F-05-06] A human gate release records no approver identity — the ledger cannot say who ruled
- Severity: Medium
- Confidence: confirmed
- Category: security/auditing
- Component: agents/orchestrator.py + api/app.py (+ cli/tui release callers)
- Location: src/paa/agents/orchestrator.py:786-857 (`clear_human_gate` payload = `{resume_phase, note, gate, gate_role}` at 846-851 — no approver field); src/paa/api/app.py:169-172 (the HTTP door passes only `approved` and `note`).
- Root cause: the release event identifies *which question* was answered but not *who* answered it. Contrast the design's own naming discipline elsewhere: mandates carry `requester_asserted` and attest bundles carry `approver_asserted` (attest/bundle.py:278-317) — both explicitly labelled "asserted". The in-runtime human gate has no such field at all.
- Trigger: any `AWAITING_HUMAN_ATTESTATION` cleared via the API/TUI/CLI.
- Expected: per the checklist ("human attestation binding (who, what, when)"), the release should carry at least an *asserted* approver identity, mirroring the mandate's `-asserted` convention; the what and when exist (discriminator, `recorded_at`).
- Actual: `who` is absent — not even asserted. `note` is free text and unstructured.
- Impact: for a lineage that needed a human, the audit trail proves a human-shaped release happened but cannot attribute it; the property "nothing in the automated path calls clear_human_gate" (orchestrator.py:796-799) is enforced by call-graph discipline only, with no identity to audit against.
- Recommended fix: add `approver_asserted: {kind, id}` to the release payload (v-payload rule permitting; ADR-0046's additive policy would need a `v` bump or a sibling field decision), and collect it at the API/TUI/CLI doors even if optional in v0.
- Missing test: in tests/agents/test_orchestrator.py — "the release payload carries the caller-supplied approver identity verbatim".

### [F-05-07] "Observed" provenance in attested bundles rests entirely on unsigned, unvalidated observe bundles (Scenario J)
- Severity: Medium
- Confidence: confirmed
- Category: security/attestation
- Component: attest/bundle.py + observe/bundle.py
- Location: src/paa/attest/bundle.py:465-506 (`_observe_evidence` checks phase/tier/resume only); src/paa/observe/bundle.py:377-434 (`read_bundle` validates the schema tag and nothing else — no signature, no internal hash verification); src/paa/attest/verify.py:748-756 (verifier checks that a row's `evidence_sha256` names a declared evidence digest, but never opens the blob to confirm the row's command/exit_code agree with what the blob witnessed).
- Root cause: the observed/asserted split — the format's core honesty property — is enforced at build time by trusting a plain JSON file on the producer's disk. An observe bundle has no signature and no self-verifying chain; `TranscriptStream.sha256` (observe/bundle.py:229-231) is computed from the same text it is stored beside, so it verifies nothing.
- Trigger: a producer (or anything with write access to the producer's machine) hand-writes `{"schema": "paa-observe-bundle/1", "phase": "final", "run": {"command": ["pytest", "-q"], "evidence_tier": "T1", "resume": "none", ...}, "child": {"exit_code": 0}, ...}` and passes it to `paa attest build --test-bundle`. The builder mints an `observed` test row, the bundle signs, and `paa verify` reports the command as witnessed, exit green, on any machine.
- Expected: either the observe bundle carries an integrity mechanism the attest builder validates (at minimum stream hashes recomputed, ideally an observer signature), or the bundle's honesty warnings state that "observed" means "the producer supplied a file saying so".
- Actual: a bundle can claim a command ran when it did not, and every verifier door is green. The bundle's integrity guarantee (post-signing tamper detection) is real and well-tested; the provenance claim is not.
- Impact: Scenario J is achievable by the producer — which the trust model arguably accepts ("without trusting the producer" is claimed for the *verification*, src/paa/attest/bundle.py:7-9, but the observed/asserted wording implies witnessing). The attest CLI's own help labels `--command` as "asserted" while `--test-bundle` says "witnessed a test run", overstating what a hand-crafted bundle proves.
- Recommended fix: validate the observe bundle's internal consistency at build time (recompute stream sha256 against text, byte_length, child/classification agreement) and/or sign observe bundles at the observer; have the verifier recompute evidence-blob summaries and flag any row whose command/exit_code disagrees with its cited blob.
- Missing test: in tests/attest/test_bundle.py — "an observe bundle whose transcript hash does not match its text (or whose exit_code disagrees with its classification) is refused as evidence".

### [F-05-08] The `paa pipeline run` coder door journals no `TOOL_CALL_*` events — denials and executions on that door are unaudited
- Severity: Medium
- Confidence: confirmed
- Category: auditing/consistency
- Component: coder/pipeline.py + cli/pipeline.py
- Location: src/paa/cli/pipeline.py:581-588 (facade built with `call_journal` but no `tool_journal`); src/paa/coder/pipeline.py:450-505 (every journal call — PROPOSED/DENIED/COMPLETED/FAILED — is gated on `self._tool_journal is not None`); contrast src/paa/coder/agent.py:230-239 (the `paa agent` door builds a `LedgerToolJournal` by default) and src/paa/pipelines/conformance.py:238 (the conformance door passes one).
- Root cause: the facade's `tool_journal` is optional and the CLI pipeline door simply does not pass it.
- Trigger: run any coder.tool-loop turn through `paa pipeline run`. Hook blocks, permission denials, ASK declines, completions and failures of tool calls leave no ledger row; the only record is the on-disk session transcript.
- Expected: ADR-0046's journal contract ("a denied call's DENIED row is proof of non-execution") applied uniformly across doors; the checklist's denied-action auditing invariant.
- Actual: one production door is silent. The run itself is journalled (`PIPELINE_CALL_*` via CallJournal), so the lineage exists, but the tool-call evidence layer is absent.
- Impact: an operator auditing the pipeline door's lineage sees tool calls were made (metrics) but not what they were, whether they were denied, or why.
- Recommended fix: default `tool_journal` in the door (as `CoderAgent.build` does), or refuse to run the pipeline door without one.
- Missing test: in tests/coder — "a permission-denied call on the CoderLoopFacade door appends TOOL_CALL_DENIED".

### [F-05-09] `recall_facts` is classified read-only (standing-allowed in ASK, auto-allowed in PLAN) but mutates memory retention state
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: coder/runtime_tools.py + memory/touch.py
- Location: src/paa/coder/runtime_tools.py:86-97 (`recall_facts` in `READ_ONLY_TOOLS`) and :827 (`await touch_recalled(...)`); src/paa/memory/touch.py:30-48 (writes `use_count`/`last_queried_at` via `DecaySweeper.touch_many`); src/paa/coder/permissions.py:263-265 (PLAN auto-allows read-only tools).
- Root cause: the recall tool advances retention clocks — a write outside the ledger, self-described as "the documented derived-state exception" (touch.py:35-38).
- Trigger: any `recall_facts` call in PLAN mode (or ASK mode with the standing allow): rows in `hot_serving_active_facts` change without a prompt, a journal row, or a ledger event.
- Expected: the plan-mode contract ("Read-only. Every mutating tool is refused", permissions.py:50-52) and the `READ_ONLY_TOOLS` docstring either hold or carry the caveat.
- Actual: the mutation is real but confined to derived retention state, is explicitly documented in touch.py, and does not alter response payloads — hence Low, not Medium. It is nonetheless the one read-only-classified tool that writes, found by enumerating the table rather than trusting the deny list.
- Impact: minimal functional risk; a plan-mode "no changes" guarantee is not byte-true for memory metadata; recall frequency now influences decay outcomes without an authorisation decision.
- Recommended fix: note the exception in the `READ_ONLY_TOOLS` docstring and the PLAN mode docs; optionally gate the touch behind the mode (skip when PLAN).
- Missing test: none strictly required; a doc-pin test asserting the caveat exists would prevent the next derived-state writer from joining silently.

### [F-05-10] SAFE mode's external-write/egress prohibition is only as strong as the planner's declarations
- Severity: Low
- Confidence: confirmed
- Category: security
- Component: agents/policy.py + core/types.py
- Location: src/paa/core/types.py:570-571 (SAFE excludes FILE_DELETE/SCHEMA_MIGRATE/EXTERNAL_WRITE); src/paa/agents/policy.py:196-214 (`_check_permissions` checks only *declared* `required_permissions`); policy.py:46-56 (irreversible table catches force-push but not plain push/scp/curl -T).
- Root cause: mode-level exclusions are enforced through declared permission sets; LOCKDOWN received a content-scan backstop (F-05-03), SAFE's external-write exclusion did not.
- Trigger: under SAFE, a plan step `git push origin main` (or `scp file host:`) with no declared permissions: `_check_permissions` passes (nothing declared), the irreversible table does not match (no `--force`), and the plan is approved; the intended SAFE posture (no external writes) is upheld only if the sandbox severs the network (backend-dependent, see F-05-03).
- Expected: the SAFE guarantee for external writes enforced deterministically or the declaration dependence stated.
- Actual: declaration-dependent. Over-declaration is refused (good); under-declaration sails through.
- Impact: bounded by the same sandbox mitigations as F-05-03 and by SAFE's irreversible blocks for the destructive subset; still a gap between the mode's documented posture and its enforcement.
- Recommended fix: mirror the LOCKDOWN approach — a SAFE-scanned egress/external-write signature list that raises the risk floor (gating under ASK/AUTO) or blocks outright under SAFE.
- Missing test: in tests/agents/test_policy.py — "an undeclared `git push` plan under SAFE is blocked (or at minimum gated)".

### [F-05-11] Operator policy rules are cached forever and a malformed deny rule is silently skipped
- Severity: Low
- Confidence: confirmed
- Category: correctness/robustness
- Component: agents/policy.py
- Location: src/paa/agents/policy.py:211 (`_rule_cache`), 267-278 (`_load_rules` returns the cache unconditionally after first load), 258-264 (malformed regex: `log.error` + skip).
- Root cause: two small decisions compounding: (a) rules are loaded once per agent instance and never invalidated, so rules added or activated mid-process never reach a long-lived orchestrator despite the table's name (`hot_serving_policy_rules`); (b) an active `block` rule whose pattern fails to compile is skipped, so the operator's explicit denial stops denying — the invariant "explicit denial beats permissive default" fails open for exactly that rule. The skip is a reasoned trade-off (comment: failing closed on every task would be worse) and is pinned by a test (test_policy.py:964), so it is documented, but the operator is not surfaced the failure beyond a log line, and no validation exists at rule-write time (no in-code writer for the table; it is ops-seeded).
- Trigger: operator inserts a rule with an invalid regex while a daemon is running (never applied), or with a typo that fails to compile (silently not blocking).
- Expected: at minimum, a loud, queryable signal (doctor/audit) that an active block rule is unparseable; ideally validation at write time and a TTL or invalidation on the cache.
- Actual: log-and-skip; cache frozen for process lifetime.
- Impact: an operator's intended denial silently absent from the gate; discovered only when the thing it was meant to block happens.
- Recommended fix: validate patterns on write; report unparseable active rules in `paa doctor`; give `_rule_cache` a TTL keyed on max(rule row id).
- Missing test: "a rule activated after the first policy check is applied by the same agent instance" (currently false).

### [F-05-12] `PermissionMode.requires_human_gate_for_mutations` is dead code documenting a stronger guarantee than either mode implements
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: core/types.py
- Location: src/paa/core/types.py:547-550 (property: "every mutating call needs explicit human confirmation" for SUPERVISED and ASK); no callers anywhere in src (grep over src confirms the single definition); actual gates: ASK gates at risk >= 0.5 (policy.py:524-527), SUPERVISED at the `mutates` flag (policy.py:519-522, see F-05-01).
- Root cause: the permission-matrix prose and the gate's implementation drifted; nothing consumes the property, so nothing reconciles them.
- Trigger: reading the mode matrix to predict gate behaviour.
- Expected: either the property drives the gate or the docstring reflects the actual rule.
- Actual: misleading self-description on a security-relevant enum.
- Impact: documentation-level, but on the authorization surface this audit is about.
- Recommended fix: delete the property or implement ASK's mutation gate from it; cross-reference F-05-01's fix.
- Missing test: n/a (removal/alignment change).

### [F-05-13] Strict-mode mandate enforcement is satisfied by any caller asserting `basis: "explicit"`
- Severity: Low
- Confidence: confirmed
- Category: security
- Component: api/app.py + ledger/mandate.py
- Location: src/paa/api/app.py:342-345 (`basis=MandateBasis(body.basis)` — client-chosen); src/paa/runtime.py:612-625 (strictness checks `resolved.basis is EXPLICIT` only); src/paa/ledger/mandate.py:9-17, 188-204 (honest "asserted, never authority" design).
- Root cause: `require_explicit_mandate` distinguishes mandates by basis, and basis is a client-supplied enum value. There is no authentication in v0, so "explicit" is a claim, not a credential.
- Trigger: `POST /tasks` with `{"basis": "explicit", "kind": "api", "id": "anything"}` under `require_explicit_mandate=true` or LOCKDOWN: passes the check that is supposed to refuse non-explicit grants.
- Expected: the documented v0 stance is that identity is asserted — the runtime is honest about this — but the flag's *name* ("require explicit mandate") invites operators to read it as an authentication control.
- Actual: it enforces only that the caller said the word "explicit".
- Impact: low in a single-principal local deployment (the API has no auth at all, so any local process can act anyway); the residual risk is operator over-trust in the flag.
- Recommended fix: document the flag's boundary in `PolicySettings.require_explicit_mandate`'s help text ("caller-asserted basis; not authentication in v0").
- Missing test: none required for the documented behaviour; a docs-level pin would suffice.

### [F-05-14] Tool-name rule matching is platform-dependent, and two unrelated enums share the name `PermissionMode`
- Severity: Nit
- Confidence: confirmed
- Category: consistency
- Component: coder/permissions.py
- Location: src/paa/coder/permissions.py:140 (`fnmatch.fnmatch(tool_name, self.tool)` — case-insensitive on Windows, case-sensitive on POSIX) and :40-56 (coder `PermissionMode`: ask/accept_edits/plan/bypass) vs src/paa/core/types.py:532-540 (runtime `PermissionMode`: AUTO/ASK/SUPERVISED/LOCKDOWN/SAFE/HIGH_RISK).
- Root cause: `fnmatch.fnmatch` applies `os.path.normcase`; a deny rule written `deny BASH(*)` behaves differently per host. The name collision is a chronic readability hazard in a codebase whose central concept is a permission mode.
- Trigger: cross-platform deployments; code readers.
- Expected: `fnmatchcase` for rule matching (rules are operator-authored literals, not paths); distinct names for the two vocabularies.
- Actual: platform-dependent matching; shadowed naming.
- Impact: minor; deny rules are the safety backstop and should not vary by OS.
- Recommended fix: switch to `fnmatch.fnmatchcase`; alias one enum (e.g. `CoderPermissionMode`) in docs.
- Missing test: a `fnmatchcase`-behaviour pin.

### [F-05-15] Policy clearance is not bound to the plan it cleared — deferred by ADR-0051, still open
- Severity: Roadmap gap
- Confidence: confirmed
- Category: consistency
- Component: pipelines/builtin.py
- Location: src/paa/pipelines/builtin.py:494-501 (`commit` docstring: the ADR-0051 "commit requires a POLICY_CLEARED covering the plan hash" gating "is enforceable against code the host did not write only once the journal lands (P2/P3); for the built-in, the policy stage having run is the same fact the old code relied on"); plan hash appears nowhere in `POLICY_CLEARED` (481-491) or in the gate payload (474-479).
- Root cause: explicitly recorded deferral, not an oversight — hence Roadmap gap, not a defect. Today a `POLICY_CLEARED` proves the stage ran on the lineage, not that the plan it cleared is the plan that executed (plan mutation between clearance and execution is currently impossible on the built-in because `_plan` skips when `plan_steps` exist, but the ledger record itself does not bind them).
- Trigger: future pipelines/host code that can emit `MUTATION_COMMITTED` without a clearance covering the executing plan hash.
- Expected (when P2/P3 land): commit-time verification that a `POLICY_CLEARED` names the plan hash being committed.
- Actual: deferred with an honest docstring.
- Impact: none today on the built-in; the binding is the missing piece for the attestation story ("what was approved" <-> "what ran").
- Recommended fix: keep the deferral visible in the plan tracking; when the journal lands, implement the hash binding as the first enforcement.
- Missing test: the ADR-0051 enforcement test, when implemented.

## Tests inspected

- **tests/agents/test_policy.py (1078 LOC)** — the strongest suite in scope: every irreversible pattern driven through the gate's own verdict with the inventory read from source (anti-staleness), position-dependence regression for the delete rule (ADR-0035, :567-641), unknown-permission fail-closed (:101), LOCKDOWN egress refusals (:109-210), anti-goal cosine thresholds and embedder-failure blocking (:729-832), human gating (:833-857), structural no-model proof (:860-865), operator rules incl. malformed-skip (:929-976), human-clearance score carry (:977-1078). Gaps: no `mutates:false`-on-destructive-step probe (F-05-01), no undeclared-external-write-under-SAFE probe (F-05-10), no non-HTTP LOCKDOWN egress spellings (F-05-03).
- **tests/agents/test_orchestrator.py (1172 LOC, gate subsets)** — exact event sequences for gate park/clear, escalation directive recorded, unanswered gate cannot be walked past, second-gate identity, redelivery suppression, resume-phase agreement, rejected gate terminality, recovery non-resumability of parked tasks — the ADR-0034 amendment is pinned behaviourally. No approver-identity assertions (none exists to assert).
- **tests/ledger/test_mandate.py (509 LOC)** — golden v1 payloads, content-addressed version determinism, LOCKDOWN-forced strictness, submit-time refusals (stale hash, strict mode), refusal-is-its-own-lineage, head-event ordering, basis counting. Gaps: no run-time revalidation test (F-05-05), no scope-conflict test (F-05-04).
- **tests/coder/test_new_integration.py (306 LOC)** — mutating-coverage lock derived over the real catalogue, read-only union pin, PLAN/ASK policy matrix. All exercise the *extended* policy helper (:88-96); the base-tuple construction other doors use is untested (F-05-02).
- **tests/coder/test_permissions.py (81 LOC) + tests/adversarial/test_adversarial_probes.py (499 LOC)** — deny-wins precedence in every mode, allow-anchoring vs smuggling, PLAN glob squatting, jail escape probes asserting *no side effect*, git argv/identity forgery, env isolation, bash honesty flags. Excellent adversary-seat discipline; scoped to the classic loop door.
- **tests/coder/test_journal.py (602 LOC)** — golden payloads, discriminator distinctness, denied-never-executed, empty-call_id minting, persisted-intent hashing, hook-order provenance.
- **tests/attest/ (conftest 14 + bundle 461 + verify 733 + cli 567 LOC)** — the tamper matrix (byte flips in section/evidence blobs/manifest, swaps, reorders, missing blobs, started manifests, foreign schemas), signed-blob-index attacks (remove/add/relabel/resize), algorithm dispatch (HMAC-labelled-ed25519 refused; fallback never trusted), hostile manifest shapes (deep nesting, lone surrogates, huge integers, bomb bounds), integrity-vs-origin split (forged re-sign is intact and untrusted), clean-checkout acceptance lines, workspace equivalence drift naming. Suite skips honestly without `cryptography` (tests/attest/conftest.py:14; dev extras include `paa[attest]`, pyproject.toml:89). Gap: no negative test on observe-bundle content validation (F-05-07) — the builder performs none.

## Conclusions

1. **The deterministic core is real.** `PolicyRiskAgent` has no model dependency by construction; the permission matrix is explicit and diffable; the coder loop's precedence (deny > plan-mutating > allow > ask > mode default) is enforced and tested; unknown tools, unknown permissions and embedding failures fail closed; denials are journalled with reasons on the doors that journal. The ADR-0034 gate-identity amendment and the ADR-0035 delete-terminator fix are implemented as described, with tests.
2. **The authorization perimeter has two model-decided holes and one door-dependent hole.** The SUPERVISED gate trusts the planner's `mutates` boolean (F-05-01) and the pipeline door's PLAN mode lets the runtime-mutating tools through (F-05-02) — both are exactly the "treated as read-only/gated that actually aren't" class this audit was asked to find, and both have named missing tests.
3. **Authority is recorded more faithfully than it is enforced.** Mandates honestly label identity as asserted and content-address the policy — but scope fields are recorded, not enforced (F-05-04); the policy binding is checked at submit, not at run (F-05-05); human releases carry no identity (F-05-06). The ledger can answer "who claimed to ask for this and under which policy was it granted"; it cannot answer "who approved the gate" or "under which policy did the queued run execute".
4. **Attest bundles: integrity is genuine, provenance is producer-trusted.** The tamper matrix, signed blob index, algorithm dispatch and integrity-vs-origin split are real and well-tested; "observed" rows ultimately rest on an unsigned observe-bundle file the builder never validates (F-05-07). Scenario J is achievable at build time and invisible to the verifier.
5. **ADR-0040's cost gate is truthfully advisory** — log-only suggestions, disabled by default, no deletion/quarantine (curator.py:479-579). ADR-0038/0040's claims hold in the code read.

## Unresolved concerns

- **Sandbox enforcement is backend-dependent** for every network/external-write posture above (F-05-03/10). The docker/WSL backends sever the network; the subprocess backend cannot and says so. Whether the deployment's default backend severs egress decides the real severity of three findings. The sandbox module belongs to another auditor; I did not audit the docker/WSL argv construction.
- **Other doors constructing `ToolPermissionPolicy`** — chat (`ChatService`), ACP client (cli/acp.py:177), recorder proxy (src/paa/recorder/proxy.py:136) — were checked only for the F-05-02 pattern; the ACP and recorder doors have their own tool surfaces, but the chat loop's tool catalogue and its policy construction were not traced and may share the pipeline-door gap or the missing-journal gap.
- **Exec-time enforcement for task-pipeline steps** (worker agent/specialists): my findings are gate-level. Whether a step that passed the gate is refused at execution (protected paths, isolation) was out of reach here; if exec-time checks exist, F-05-01's impact shrinks to audit-trail damage rather than execution damage.
- **`AWAITING_HUMAN_ATTESTATION` events written pre-amendment** (no discriminator) rely on the `_released_question` fallback; correct as far as read, but I did not test mixed-version lineages.
- **`_apply_backpressure` modality degradation after `MANDATE_GRANTED`** (orchestrator.py:363-372): the granted payload is stamped before the degraded modality is chosen, so the recorded grant can describe a modality the run did not use. Judged benign (mandate scope does not carry modality), noted for the mandate-lifecycle owner.
