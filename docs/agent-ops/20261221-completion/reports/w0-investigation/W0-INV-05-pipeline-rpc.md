# Pipeline RPC residuals (plan items C2 + C3) — W0-INV-05 — W0-INV-05

ORCH-DIGEST:START
status: DONE
task: W0-INV-05
confidence: high
files_changed: 1 (docs/agent-ops/20261221-completion/reports/w0-investigation/W0-INV-05-pipeline-rpc.md)
commits: none — read-only
tests: pytest tests/pipelines/{test_rpc_reshaped,test_run_tokens,test_client_reshaped}.py -q → 115 passed in 3.84s; pytest tests/pipelines/{test_journal,test_replay}.py → 44 passed in 2.71s; 0 failures
needs_followup:
- C2 implementer must wire an orchestrator-backed GateSink (design §C2 below); RpcPipelineHost has zero production callers today, so the wiring owner is whoever lands the facade-adapter/run door
- C3a bearer channel: recommend reserved env var (design §C3a); requires joint change in rpc_host._launch + paa_pipeline.client.serve + the specialist-runtime adapter spawn point
- C3b cross-restart dedup: journal-fold rebuild of the idempotency registry (design §C3b); call_id is recoverable from redacted rows for all three methods — verified
- C3c bearer-indexed verify: O(1) index over sha256(bearer) (design §C3c); no persisted-state migration needed (ledger is per-process memory)
contracts_changed: none
ownership_violations: 0
digest_lines: 17
ORCH-DIGEST:END

## Verification of the claim

Brief corrections first:
- The brief's Wave-3 SHA `ef3e4d1c` does not exist in repo history [RAN `git show --stat ef3e4d1c` -> "unknown revision"]. The pipeline-RPC Wave-3 commit is **`73c0036a`** ("feat(pipelines): serve the reshaped call_agent/gate/policy.check on the RPC wire", +1074/-28 in src/paa/pipelines/rpc_host.py only), verified ancestor of the PR-#70 merge `35783ab6` [RAN `git merge-base --is-ancestor 73c0036a 35783ab6 && echo yes` -> yes].
- The "interop sub-spec §5.3" of the brief is the **master** completion spec §5.3 (docs/plans/2026-12-19-paa-master-completion-spec.md:167-187); the interop spec's own numbering is §6.1-§6.5 (docs/plans/2026-12-19-interop-platform-completion-spec.md:226-282). Both were read; the code docstrings cite §6.2-§6.4.

Scope facts verified against code (all line anchors re-read at HEAD):
- The four residuals are exactly as the plan names them, and each is *self-documented at its seam* in src/paa/pipelines/rpc_host.py module docstring lines 134-140 [VERIFIED src/paa/pipelines/rpc_host.py:134-140].
- `RpcPipelineHost` has **zero production callers**: grep across src/tests/scripts hits only rpc_host.py itself, tests/pipelines/test_rpc_host.py, tests/pipelines/test_rpc_reshaped.py, and a comment in examples/shell-pipeline/pipeline.sh:27 [RAN rg "RpcPipelineHost" across repo, non-docs → 4 files]. Corroborated by docs/Audit/agent-15-pipelines.md:79 and agent-27-challenger.md:48. The RPC host is a tested-but-unflown surface; every residual below is contract debt on a dormant path.
- `TokenLedger` (the §6.3 authority) is production-wired in one place: src/paa/marketplace/specialist_runtime.py:123,363,911-918 [VERIFIED].
- Scoped tests: [RAN `.venv/bin/python -m pytest tests/pipelines/test_rpc_reshaped.py tests/pipelines/test_run_tokens.py tests/pipelines/test_client_reshaped.py -q` -> 115 passed in 3.84s]; [RAN `... test_journal.py test_replay.py` -> 44 passed in 2.71s]. No failures; no full-suite run (orchestrator owns the gate).

## Root cause / design

### C2 — operator gate-row emission

**Where human-gate requests park today.** The reshaped `ctx.gate` call is served by `_open_package_gate` (rpc_host.py:2218-2245): it calls the `GateSink.open_gate(request, origin=…)` seam and always answers the wire with `GateRequestResult(gate_id, state="parked")` — there is no approved/rejected/cleared shape on the wire at all (the contract: rpc_contracts.py:295-308). The *default* sink `_RunScopedGateSink.open_gate` (rpc_host.py:717-734) does nothing but mint `f"gate:{run_id}:{seq}"`; the gate "lives as its journalled call row, state parked" [VERIFIED rpc_host.py:725-727]. So a package gate today produces exactly: one redacted PIPELINE_CALL_* journal row + a deterministic run-scoped id string. No event in any task lineage, no operator-visible anything.

**What "operator-facing row" means in this repo.** One `EventType.AWAITING_HUMAN_ATTESTATION` event in the serving run's task lineage, minted by `ChiefOrchestrator.open_gate` (orchestrator.py:974-1000) — "the one place a gate is opened" — with a stage discriminator whose answered-ordinal scheme (orchestrator.py:1060-1101) is the ledger's redelivery dedup. That row is what every operator surface reads: the CLI status table `awaiting` row (cli/main.py:299-300) and the `paa gate --approve/--reject` verb (cli/main.py:701-714); the TUI `awaiting_gates` panel (tui/runner.py:360-365); the API projection `awaiting_reason` (api/app.py:264, schemas.py:90); recovery's parked-on-human-gate handling (ledger/recovery.py:1419-1427); the builtin sub_run summary "parked awaiting human attestation" (builtin.py:752-776). There is no separate "coordination board" for gates — the lineage projection *is* the board. In-process precedent: `BuiltinPipelineFacade.gate` (builtin.py:409-412) forwards to `self._host.open_gate(self._agent_ctx, role, payload)` — the in-process package gate already emits the operator row this way.

**Root cause of the missing row.** The RPC host's constructor wiring holds no orchestrator and no AgentContext — commit 73c0036a introduced host-owned seams (`CallAgentDispatcher`, `GateSink`, `PolicyCheckEngine`, `TokenVerifier`) precisely because the host "cannot see deeper lineage through its current seams"; the default sink documents the deferral and the reason: minting a look-alike `AWAITING_HUMAN_ATTESTATION` identity anywhere else "would be exactly the second gate authority the spec forbids" [VERIFIED rpc_host.py:719-727]. Since no production caller constructs the host at all, no wiring exists that could hand it an orchestrator-backed sink. The emission is therefore *owned by the facade-adapter integration* (the run door), not fixable inside rpc_host.py without violating the single-gate-authority rule.

**Design of the emission (for the C2 implementer).**
1. Implement `GateSink` over the orchestrator's `open_gate`: constructed by the facade-adapter integration with the serving run's `AgentContext` (the correlation id is available host-side — the verified token's claims already carry `correlation_id`, used the same way for `DispatchAuthority` at rpc_host.py:2199-2207). The sink calls `orchestrator.open_gate(ctx, role, payload)` where payload = the full question (bounded by `GATE_QUESTION_MAX_BYTES` = 4096, rpc_contracts.py:57) + evidence refs + the origin facts the seam already supplies (`kind=package`, run_id, seq, package, package_version — rpc_host.py:2233-2239). The human *must* see the question text — the pipeline call journal keeps it as a digest (§6.4 redaction), but the operator row is the surface whose whole point is readability; the in-process precedent carries the payload verbatim (builtin.py:412).
2. `role`: the gate machinery keys questions per `AgentRole`. A package is not a stage; the honest options are (a) a fixed role for package gates (e.g. the worker role the run serves) or (b) an explicit package-gate role addition. Recommend (a) at v1 (no vocabulary change) and record `kind: package` origin in the payload so the operator path can distinguish a package-created question from a stage question, which is "the only thing that distinguishes a package-created gate in the operator path" (rpc_host.py:2230-2232).
3. Gate identity: the sink returns the discriminator-derived id the orchestrator minted (the ledger's idempotency key is `correlation|event_type|attempt|discriminator` — orchestrator.py:1065-1070), not a self-minted string; the child references it and `clear_human_gate` (orchestrator.py:1103+) answers it — only a real caller (CLI/TUI/API) can clear, per the master spec §5.3 line "human gates are requests, not approvals; only an authorized human decision can clear them" [VERIFIED docs/plans/2026-12-19-paa-master-completion-spec.md:184].
4. Replay safety: (a) redelivery of an unanswered question re-mints the *same* discriminator (ordinal counts answered questions only — orchestrator.py:1085-1093) so the ledger suppresses the duplicate event; (b) within one live run an idempotent duplicate is served the recorded outcome *without re-opening the sink* — pinned by test `test_an_idempotent_gate_duplicate_does_not_reopen` (test_rpc_reshaped.py:639-661, asserts `len(sink.calls) == 1`); (c) same-seq replay serves from the journal record; new-seq retries after restart need C3b below, but even without it a re-open is harmless at the ledger layer (same discriminator → suppressed) — the recorded *pipeline* row is the audit, the lineage row is the operator surface, and neither double-fires.

### C3a — bearer delivery channel

**How packages receive capability tokens today.** Out-of-band, not inline: the host's `_launch` builds the child env with exactly one variable — `PAA_PIPELINE_TOKENS`, a JSON object mapping capability name → minted nonce (rpc_host.py:1256-1274, constant at :296-299) — and the child SDK's `serve()` reads it at `pipeline.initialize` (client.py:766-779), attaching the per-capability token to each legacy call as the `token` param (client.py:285-290). The §6.3 run-scoped bearer is a *different* credential: it rides the same `token` param on the three reshaped calls, and the child SDK holds it only in memory via an explicit `set_token(bearer)` door (client.py:294-317).

**The residual, precisely.** The child-side v1 deferral is documented at client.py:307-313: `serve()` does not auto-populate the bearer from `TOKENS_ENV` because the env mapping's frozen shape is capability→nonce, and "how the run-scoped bearer reaches the child process (a reserved env key, an initialize param, or the package's own trusted bootstrap) is the host side's launch-time decision." Host-side, nothing mints a §6.3 token for the RPC path at all — the host takes only a `token_verifier` (rpc_host.py:1092); minting belongs to the integration. And on the specialist path the mint happens but the bearer is **discarded**: `SpecialistRuntime.start` line 747 calls `self.mint_run_token(record, ctx, run_id=run_id)` and drops the returned `RunScopedToken` — the delivered context (lines 748-752) carries only `granted_capabilities`/`granted_effects`, never the bearer [VERIFIED specialist_runtime.py:747-752]. Net: today there is **no channel that delivers any §6.3 bearer to any package process**; every reshaped call in production would refuse `-32018 unknown`.

**Why a channel is needed (security property).** Spec §6.3: "Every installed package process must receive a host-minted opaque token" (interop spec :248). The bearer is the only thing binding a wire call to one package and one run (rpc_host.py:386-389); fail-closed without a verifier is correct, but *with* a verifier and without delivery the surface is unusable, and the workaround temptation (inlining the bearer in `pipeline.initialize`) would put a secret on the wire where a frame logger could capture it — the exact anti-pattern rpc_host.py:1463-1465 warns about for the legacy tokens.

**Design options.**
- **A (recommended): a reserved env var** (e.g. `PAA_RUN_BEARER` — no such name exists yet [RAN rg "PAA_RUN_BEARER|PAA_PIPELINE_BEARER|BEARER_ENV" -> no matches]), delivered by the host in `_launch`'s `SandboxSpec.env` beside `TOKENS_ENV`, read by `serve()` once at initialize and pushed through `ctx.set_token`. Out-of-band like the nonce channel (nothing to guess on the wire); the frozen env mapping shape is untouched (separate variable); the sandbox's env is the allowlist builder's own, so no widening beyond one more explicit key; additive inside `paa-pipeline/1` (env is not the frozen wire vocabulary). Cost: ~10 lines host + ~6 lines SDK + the launch-facts plumbing (whoever owns the mint passes the bearer into the host constructor as a launch fact).
- **B (rejected): an initialize param.** Puts the bearer inside a protocol frame — visible to any stream/transcript capture; violates the "tokens travel out of band" rule the module opens with (rpc_host.py:42-48).
- **C (rejected for v1): package's own trusted bootstrap** (fd-passing/secret file). Another channel to secure and order; the env channel already exists and is the established precedent for exactly this class of secret (the capability nonces).

### C3b — cross-restart idempotency dedup

**How the idempotent call-ID journal works today.** `_reshaped_outcomes: dict[str, tuple[str, dict[str, Any]]]` — per-host-instance in-memory state (rpc_host.py:1158-1162). Key = call id (`call_agent:{idempotency_key}` / `gate:{sha256(question)}` / `policy_check:{action}:{resource}`, computed at rpc_host.py:2101-2108); value = (request digest = `fingerprint(method, canonical-full-request)`, recorded wire result). Same id + same digest → served the recorded outcome, journals its own row (rpc_host.py:1981-1989); same id + different digest → `DivergentRepeatError` (-32016), FAILED row + divergence audit + run halt (rpc_host.py:1979-1980, 1991-2006).

**What happens after a restart mid-flight.** The journal rows are PROPOSED-before/COMPLETED-or-FAILED-after (rpc_host.py:1951-1957, 2017); the recovery sweep closes interrupted calls with the `interrupted` marker; a resumed run is served through `ReplayView.check(seq, method, params)` (rpc_host.py:1902-1950): same-seq fingerprint match + COMPLETED → SERVE the recorded result; PROPOSED/mutating-unknown → `OUTCOME_UNKNOWN` (-32008, D-6: never auto-reissued). The reshaped methods are **not** in `PURE_METHODS` (frozenset({"think"}) — replay.py:96), so an interrupted reshaped call is answered OUTCOME_UNKNOWN — pinned by `test_a_resumed_unknown_outcome_is_never_auto_reissued` (test_rpc_reshaped.py:1171) and `test_a_completed_row_on_resume_is_served_from_the_record` (:1202).

**The gap.** [VERIFIED rpc_host.py:1878-1885, the deferral docstring] The registry is per-run in-memory; a same-seq retry after restart is covered by the replay table, but **a retry under a new seq re-enters execution**: restart → fresh host → empty `_reshaped_outcomes` → child re-issues `call_agent` with the *same idempotency_key* at seq N+1 → `replay.check(N+1,…)` finds no record at that seq → EXECUTE → the dispatcher runs the delegation **again**. Double execution of a mutating delegation across a restart — exactly what §6.4's idempotency exists to prevent, and what the in-memory registry prevents within one live run.

**Where the dedup must live: journal replay at host startup.** Verified feasibility — the call id is *reconstructible from the redacted journal rows for all three methods*:
- `ctx.call_agent` → `fields.idempotency_key` rides inline in clear (inline field: rpc_host.py:829; written: :908-911);
- `ctx.gate` → `fields.question` = `_body_ref` = `{"len_bytes", "sha256"}` where `sha256` is sha256 over the question bytes (rpc_host.py:848-869) — the *same* digest the call id uses (rpc_host.py:2104-2105);
- `ctx.policy.check` → `fields.action` + `fields.resource` ride inline (rpc_host.py:831).
And the divergence-comparison digest can be the journal row's own `fingerprint` (over the redacted params) — computed identically at record time (`call_proposed(seq, method, journal_params)` — rpc_host.py:1952) and at retry time (both derive from the same request through `_redacted_reshaped_params`), so cross-restart comparison is consistent, and it keeps "the dedup identity and the journalled identity are one and the same computation" (rpc_host.py:2097-2099).

**Design.** Extend the replay fold: beside `ReplayView`, build an idempotency view `dict[call_id, (row_fingerprint, recorded_wire_result)]` from the run's reshaped COMPLETED rows (the wire result is the journalled outcome — `call_completed(seq, spec.method, result)` at rpc_host.py:2017). The driver/integration that today constructs the ReplayView and passes it into `host.run(..., replay=…)` passes the idempotency map too (constructor or run parameter). `_serve_reshaped_call` consults it right where the in-memory registry is consulted (rpc_host.py:1975-1989): same call_id + different fingerprint → `DivergentRepeatError` (identical halt rule, now spanning restarts); same → serve the recorded outcome without re-execution. Rows that cannot yield a call_id (unknown projection schema) are skipped — fail-open to *today's* behavior, never weaker.

**Alternatives rejected.** Persisting the in-memory registry as a separate store — a second store that can disagree with the journal (the platform's own anti-pattern); keying dedup by seq alone — already the replay table, and it is exactly what a new-seq retry evades.

### C3c — O(n) verify-by-digest → bearer-indexed hash

**Locate the loop.** `TokenLedger.verify` (run_tokens.py:216-256): for each live `_TokenState`, compute `sha256(state.canonical + bearer_bytes)` and constant-time-compare via `state.token.verify_digest(candidate)`; first match wins (:244-252). Registry is keyed by token *digest* (:193, :210-211) — the digest binds claims **and** bearer (rpc_contracts.py:397-422), so a presented bearer alone cannot index it. Cost: O(live tokens) sha256 computations per verification (the canonical-bytes re-serialization cost was already cached away — :157-160; the bearer encode-once too — :245). The docstring names the deferral: "a bearer-indexed hash is a named deferral for the day that is not small" (:226-231), scale being one ledger per process, one token per run (:63-72, :226-231).

**Proposed indexed structure.** A second dict `self._by_bearer: dict[str, _TokenState]` keyed by `sha256(bearer).hexdigest()`, maintained on `mint`, dropped on `expire_cleanup` (and on revoke for live entries). `verify` becomes: compute the index key once → one dict lookup → **still recompute the binding digest** `sha256(canonical + bearer)` and constant-time-compare through `token.verify_digest` — a mismatch (hash collision / wrong entry) falls through to `unknown`, so the index can never authenticate on its own. Complexity: O(1) per verification (2 hashes + 1 lookup + 1 compare) vs O(n) hashes. The precedence order (cross_run before state) and the rate window are untouched.

**Why the docstring's "duplicated credential surface" objection does not block this.** The index is memory-only, per-process, exactly where the bearer itself already lives (inside `_TokenState.token` — run_tokens.py:148-153); the ledger persists nothing at all (:34-36), evidence carries digests only (:340-360, pinned by `test_no_bearer_hex_appears_anywhere_in_the_evidence_view`), and `sha256(bearer)` is the same construction `redact_bearer` already uses for log correlation (:107-118). The objection applies to durable/second-authority surfaces; this is a derived lookup structure with no authority of its own — and the design must say exactly that in the docstring that today states the deferral.

**Migration/compat story.** None needed for persisted state — there is none: the registry is per-process, journals never carried bearers (rpc_host.py:782-787, `_TRANSPORT_PARAMS`), and the frozen `TokenVerifier` Protocol signature (rpc_contracts.py:106-121) is unchanged; `_as_verifier` (:370-378) keeps compiling. "Journal replay of old entries" is a non-issue by construction; the only compat surface is the test pinning current behaviour.

**Fail-first test.** A deterministic structural test, not a timing test: monkeypatch/count `hashlib.sha256` calls during one `verify` against a registry of N minted tokens and assert the count is constant (2: index key + binding digest) independent of N; at HEAD the count is ≥ N. Plus existing behaviour pins: TestMintAndVerify/TestRefusals/TestRateLimit/TestLifecycle/TestEvidence (31 tests) and `TestRealTokenLedgerWire` in test_rpc_reshaped.py:1328-1435 all keep holding.

## Changes / findings

No source changes (read-only investigator). Findings summary with counts (grep evidence):
- `gate` in src/paa/pipelines/: 15 files, 256 matches total (rpc_host.py:58, builtin.py:43, packages.py:74, conformance.py:22 …) [RAN rg -c gate src/paa/pipelines].
- "human gate" across src/ and tests/: 33 files (orchestrator.py, policy.py, recovery.py, improve/*, thread/merge_gate.py, tui/runner.py, cli/improve.py …) — the operator-facing surfaces enumerated in §C2 [RAN rg -ci].
- `bearer` in the authority surface: run_tokens.py:39, rpc_host.py:18, client.py:18, rpc_contracts.py:10, specialist_runtime.py:2 [RAN rg -c].
- `RpcPipelineHost` production callers: **zero** (self + 2 test files + 1 example comment) [RAN rg — see Verification].
- Wave-3 footprint re-verified at HEAD: rpc_host.py 2497 lines; run_tokens.py 378; rpc_contracts.py 423; client.py 868.

**Existing negative tests for the spec's list** ("expired, wrong-run, over-scoped, replayed, or malformed tokens" — master spec §5.3:185):
- expired: run_tokens.py:137, :100 (boundary exclusive); reshaped wire: test_rpc_reshaped.py:1417.
- wrong-run: run_tokens.py:154, :161 (cross_run named even when also expired+revoked); wire: :818, :1375.
- over-scoped: test_rpc_reshaped.py:438 (`test_a_target_outside_the_token_allowlist_refuses_before_the_dispatcher`); grant-narrowing intersection tests live in the specialist-runtime suites.
- replayed: run_tokens.py:129 (`test_a_replayed_bearer_across_a_host_restart_is_unknown`), :122 (another ledger), rate-window :207-263; wire flood: test_rpc_reshaped.py:1291.
- malformed: run_tokens.py:172 (never quoted); wire: :805 (missing bearer = unknown), :792 (no verifier → fail-closed -32019), :836 (every reason → one code -32018), :1239 (megabyte intent), :1266 (non-identifier key).
- idempotency/divergence: :487, :518, :639, :663; D-6 replay: :1171, :1202. Journal-redaction pins: :851, :911, :971.

**Gaps found in the negative-test wall (for the C-list implementers' test plans):**
1. No test that a *restart* (new host, new seq) with a repeated idempotency key does not double-execute — the C3b fail-first test to write.
2. No test that the child SDK's `serve()` auto-populates the bearer from the delivery channel — the C3a fail-first test to write (today `set_token` is only tested when hand-set).
3. No test that a package gate on an orchestrator-wired host emits `AWAITING_HUMAN_ATTESTATION` in the serving lineage and parks the projection — the C2 fail-first test to write.
4. (Observation, not a gap in the frozen spec: the C3c scale claim is honest — with zero production RPC callers, O(n) is one token per live run per process.)

## Long-run test (Source/Load/Hostile/Operability/Reversal)

- **Source:** every design above reuses one authority (orchestrator.open_gate for C2; the ledger + env nonce precedent for C3a; the journal fold for C3b; the existing TokenVerifier Protocol for C3c) — no second store, no second authority, per ADR-0051/spec §6.3.
- **Load (100x, concurrency, partial failure):** C3c removes O(n) sha256-per-verify at n=100 tokens (≈100 hash ops → 2); C3b folds the idempotency view once at startup (O(rows), same as the existing ReplayView fold); C2 adds one lineage event per package gate (bounded by GATE_QUESTION_MAX_BYTES); C3a adds one env key. The call lock serialisation and flood-defence (calls-made-before-verify) are untouched by all four.
- **Hostile input:** bearers are constant-time-compared and never logged; the index key is sha256 (preimage-resistant); malformed bearers already map to `unknown`; a gate answer smuggled into params is an unknown-field refusal (-32007, test at :601-637); oversized payloads/questions refused by the contracts.
- **Operability (observe, roll back, migrate):** C2's row is the same vocabulary every operator surface already reads; C3b's registry is rebuilt from the journal (no new durable state to back up); C3c needs no migration (per-process memory); each change is independently revertible — revert C3c → O(n) returns; revert C3b → new-seq retries re-execute (today's behavior); revert C3a/C2 → default seams refuse/park honestly (the defaults stay fail-closed).
- **Reversal (which test fails if the fix is reverted?):** C2 → the new lineage-emission test fails (no AWAITING_HUMAN_ATTESTATION event); C3a → the new serve()-auto-population test fails (bearer absent → -32018); C3b → the new cross-restart duplicate test fails (dispatcher invoked twice); C3c → the new sha256-call-count test fails (count scales with N).

## Out-of-scope findings

1. `SpecialistRuntime.start` discards the minted token outright (specialist_runtime.py:747) — minted-for-evidence-only today; any C3a work should decide whether the specialist (in-process adapter) path needs the bearer at all (it speaks no wire) or only the future wire-adapter spawn does.
2. `RpcPipelineHost` remains production-unwired (zero callers); docs/Audit/agent-15-pipelines.md:75-80 records a separate dormant defect (use_skill not journalled by the transport → resume re-execution gap, F-15-02) — out of this brief's scope but it shares the same "who lands the run door" owner.
3. The brief's SHA `ef3e4d1c` not existing in history suggests the audit's PR-#70 record may carry one more stale anchor — flagged for the B3 docs-truth sweep, not chased here.
4. `cli/main.py` gate verb and TUI panel surface gates per *lineage*, not per gate id list — a package-gate row would surface automatically once emitted (no operator-surface change needed for C2).

## Work log

- 2026-12-21T13:14Z: read brief/standing orders/mission/COMMS (last line at start: ORCH DECISION WAVE-0 @13:13:50Z); branch verified; brief SHA correction (73c0036a).
- 2026-12-21T13:15-13:35Z: read rpc_host.py (full 2497 lines), rpc_contracts.py, run_tokens.py, replay.py, journal.py head, orchestrator gate machinery, builtin facade gate path, specialist_runtime token path, SDK client serve path; both plan specs (§5.3 master / §6.x interop).
- 2026-12-21T13:36Z: scoped pytest: 115 passed (reshaped+tokens+client) in 3.84s; 44 passed (journal+replay) in 2.71s.
- 2026-12-21T13:40Z: COMMS re-read (no new directives affecting this task; last read line = W0-INV-09 START @13:18:24Z). Report finalized.
