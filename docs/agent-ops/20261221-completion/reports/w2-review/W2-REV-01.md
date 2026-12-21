# W2-REV-01 — Wave-2 source review (code-correctness lens) — 20261221-completion

ORCH-DIGEST:START
status: DONE
task: W2-REV-01 (read-only review of `git diff 35783ab6..HEAD -- src/ tests/`)
verdict: APPROVE-WITH-CHANGES
confidence: high (all claims re-verified in code; scoped suites rerun; D-007 re-grepped)
counts: BLOCKER 0 | MAJOR 3 | MINOR 2 | NIT 1
top_risks: (1) R-W2-002 — C4 note-bridge zero arm releases the step reservation on the legacy default-0 token count (worker-cell children settle free → grant stops drawing down); (2) R-W2-003 — T3 wiring activates the measured killed:closed session race (subprocess_backend) on the production command path; (3) R-W2-001 — no adapter populates InvocationResult.usage (typed C4 root fix is dormant machinery)
files_changed: 1 (this report only — read-only reviewer)
commits: none (reviewer writes no code)
tests: [RAN `pytest tests/marketplace/test_specialist_registry_db.py tests/marketplace/test_specialist_orphan_reconcile.py tests/runtime/test_specialist_wiring.py` -> 28 dots, exit 0] [RAN `pytest tests/agents/test_delegated_budget_settle.py tests/agents/test_orchestrator_gate_sink.py tests/agents/test_acp_transcript_digest.py tests/agents/test_orchestrator_recorder_wiring.py` -> 36 dots, exit 0] [RAN `pytest tests/pipelines -q` -> exit 0 (629 per impl report)] [RAN `pytest tests/agents/test_command_adapter_recorder.py tests/agents/test_command_adapter.py tests/thread/test_harness_rows.py tests/agents/test_child_lifecycle.py` -> 71 + 3 skips, exit 0] [RAN `mypy src` -> Success, 306 files] [RAN `ruff check src tests` -> All checks passed] [RAN `pytest tests/conventions` -> import-conventions GREEN; docs-references 2 FAILED (known wave-close drift, 72 citations, see §9)]
needs_followup: R-W2-002 zero-arm gate (DO NOW, 1-line); R-W2-005 isascii guard; R-W2-004 sync dispose; R-W2-003 subprocess close-path race fix now production-reachable (schedule owner); T-307 must include internal-adapter InvocationUsage adoption explicitly
contracts_changed: none (reviewer)
ownership_violations: 0 (no src/tests edits; report file only)
digest_lines: 15
ORCH-DIGEST:END

Read in full before review: STANDING-ORDERS, 01-work-ledger (D-001..D-010), the four w2-impl
reports, W0-INV-04/05/06/07, COMMS tail (last line: W2-RECOVERY-04 DONE @16:28:12Z), AGENTS.md
conventions. Review object: `git diff 35783ab6..HEAD -- src/ tests/` (37 files, +5663/−168).
Every acceptance claim below was re-verified in code at HEAD (c54b4742..abedeb9c); scoped
suites rerun by me (see ORCH-DIGEST tests). I did NOT run the full suite, any Postgres run,
any live ACP/wire run, or the CODE_MAP verifier (orchestrator owns the gate).

## 1. Acceptance-criteria verification, item by item

### C1 — installer wiring into Runtime.build (T-201, 87b86cd0) — PASS
- `_wire_specialists(db, settings)` [VERIFIED src/paa/runtime.py:1114-1203] builds
  `SpecialistInstallRegistry(path, settings.home)` over the installer's own evidence table,
  `ensure_tables()` (guarded ALTER for `package_digest`, revocations DDL), wraps it in
  `RegistryPackageTrustBoundary` and passes BOTH existing kwargs — `subagent_registry=rows,
  package_trust_boundary=boundary` [VERIFIED runtime.py:974-975] — into `ChiefOrchestrator`
  (orchestrator.py:247-248, pre-existing seams; orchestrator.py untouched by T-201, per D-002).
- Real-installer dispatch ASSIGNS: `test_specialist_wiring.py::TestTheDispatch` drives a real
  `SpecialistInstaller` (real sqlite Database, real Ed25519 pair) then calls the REAL `dispatch`
  with `package_trust=rt.orchestrator._package_trust_boundary` and asserts `not isinstance
  (decision, DispatchRefusal)` + the "check 10" reason [VERIFIED tests/runtime/
  test_specialist_wiring.py:176-210] — i.e. exactly the pre-wave red state
  (UNTRUSTED_PACKAGE) is now green through the real gate.
- Registry reads are per-consult SELECTs on a dedicated autocommit sqlite connection
  [VERIFIED specialist_registry.py:233-258, 260-282]; cross-connection install visibility
  pinned by test (two connections). Fail-closed arms: malformed declaration → None; NULL
  digest rows skipped in the boot projection; `is_revoked` read failure answers True
  [VERIFIED specialist_registry.py:308-330].
- C6 sweep: row-existence decides, positive-answer-only deletion, symlinks never followed,
  idempotent [VERIFIED specialist_registry.py:406-470]; 11 dedicated tests green.
- The digest-framing decision (bare hex64 in the column, framed string kept in-memory) is
  coherent: manifest-layer validation is bare `[0-9a-f]{64}` and gate 10 consults bare
  [VERIFIED dispatch.py:1161-1163 area]; installer INSERT persists `_bare_digest(...)`
  [VERIFIED specialist_installer.py:1436].
- Degrade path: non-sqlite backend (no `Path` attribute) → warning + `(None, None, None)`
  → orchestrator defaults (fail-closed). Wired honestly.

### C2 — OrchestratorGateSink operator rows (T-203 d06c71e6 + T-202 a111448a) — PASS (host-acceptance form)
- `open_gate_with_id` is the single gate authority; `open_gate` delegates; discriminator
  computed before emit from the answered-ordinal scheme [VERIFIED orchestrator.py:1022-1052];
  `_open_gate = open_gate` alias intact (:1052).
- `OrchestratorGateSink.open_gate` routes through `open_gate_with_id` with `_PACKAGE_GATE_ROLE
  = AgentRole.WORKER` (INV-05 §C2 option (a), no vocabulary change), payload = question +
  evidence + verbatim host-derived origin [VERIFIED orchestrator.py:2788-2869]; oversized
  question raises ValueError BEFORE any row is written (:2846-2857) — pinned by test.
- Emission proven end-to-end over the real serving stack: exactly one
  `AWAITING_HUMAN_ATTESTATION` row in the serving run's lineage with full question text,
  evidence, origin, projection parked at `TaskPhase.AWAITING_HUMAN`; id = orchestrator
  discriminator `gate:worker:1`; idempotent duplicate does not re-open; only
  `clear_human_gate` answers [VERIFIED tests/pipelines/test_rpc_gate_wiring.py:102-201 —
  RAN, green].
- Replay safety: redelivery re-mints the same discriminator → ledger idempotency suppresses
  [VERIFIED tests/agents/test_orchestrator_gate_sink.py:85-100].
- GateSink `@runtime_checkable` at the seam pins the out-of-layer class to the protocol
  [VERIFIED rpc_host.py:724-755]. Production emission remains dormant (D-007) — see §6.

### C3a — bearer env channel (1ce5c796) — PASS
- Host restates `BEARER_ENV = "PAA_RUN_BEARER"` [VERIFIED rpc_host.py:318-326]; constructor
  takes `run_bearer` launch fact, blank refused at construction (:1214-1222); `_launch` puts
  it in `SandboxSpec.env` beside `TOKENS_ENV` (:1353-1368). Child SDK declares its own
  `BEARER_ENV` of the same value [VERIFIED paa_pipeline/client.py:51-67], reads it once at
  `pipeline.initialize`, absent/blank → deterministic `-32600` refusal NAMING the variable
  (fail-closed, message carries the name only, never a value) [VERIFIED client.py:781-806],
  then feeds the existing in-memory `ctx.set_token` door (:838-842).
- Value hygiene: never a wire param (Option B stays rejected); never journalled —
  `_TRANSPORT_PARAMS` strips the token before `_redacted_reshaped_params`; negative test
  asserts `_BEARER not in dump` over every run event [VERIFIED test_rpc_reshaped.py:883];
  no env logging in the sandbox backend [RAN rg over subprocess_backend.py → docstring
  mentions only]. Tests: delivery, omission-without-fact, blank-refused, initialize-refusal,
  env-attach, real-handshake — all green [RAN].

### C3b — cross-restart dedup (3a882796) — PASS
- `call_proposed(..., call_id=)` optional payload key [VERIFIED journal.py:346-383]; fold
  reads PROPOSED and COMPLETED/FAILED inherit (:573-601); old rows fold to `None`.
- `IdempotencyView.from_call_records` registers only COMPLETED rows with a call id and a
  Mapping result; PROPOSED/FAILED/legacy skipped (fail-open to today's behavior, per design)
  [VERIFIED replay.py:249-320].
- Host consults it exactly where the in-memory registry sits; same-id/different-journalled-
  fingerprint → `DivergentRepeatError` (halt + FAILED row + `-32016`); same → recorded outcome
  served without re-execution, in-memory registry learns [VERIFIED rpc_host.py:2091-2123].
- Restart tests: new-seq retry served not re-executed (dispatcher count 0, both rows
  COMPLETED, call_id equal on both rows); divergence halts across restart; gate twin does
  not re-open [VERIFIED test_rpc_reshaped.py:1242-1412 — RAN, green].
- Pre-parse derivation `_reshaped_call_id_from_params` agrees with `_reshaped_call_id`
  (drift-pinned test at test_rpc_reshaped.py:1481 area) and only uses fields the parse
  derives the id from — no authority of its own [VERIFIED rpc_host.py:961-1000].

### C3c — O(1) verify (cf6f33d1) — PASS
- Index `self._by_bearer[sha256(bearer)] → _TokenState` [VERIFIED run_tokens.py:205-238];
  on a hit the binding digest is recomputed and constant-time-compared; mismatch falls
  through to `unknown` — the index cannot authenticate alone [VERIFIED run_tokens.py:277-292].
  `expire_cleanup` drops index + registry together (:369-373); revocation deliberately does
  NOT drop (the named `revoked` reason survives).
- Structural pin: sha256 constructions == 2 at N=1/8/64; miss == 1; wrong-entry-under-real-
  key refuses unknown; linear-scan oracle outcome-equality over live/revoked/expired/
  cross-run/malformed bearers; cleanup-drops-index [VERIFIED test_run_tokens.py:309-460 —
  RAN, green]. This is the right kind of test (deterministic count, no timing).

### C4 — attested-usage settlement (1c300345 + c54b4742) — PASS with findings (see R-W2-001/002)
- `mediate_delegation`'s finally reconciles with `_attested_usage_steps(attestation,
  steps_needed)` instead of unconditional None [VERIFIED orchestrator.py:976-986]; the
  single-slot collector is appended by both invoke paths after `adapter.invoke` returns
  (:1844, :2117); `steps_needed` is captured (=1, the DispatchTask default it
  passes) so the settle's bound is the reservation's own number (dispatch.py:373/1095).
- `InvocationUsage` frozen dataclass refuses negatives and counts-under-"unavailable";
  total known only when both sides known [VERIFIED invocation.py:98-150]. Settle reads the
  typed field as authority (provenance/one-sided → honest-unknown), note-parse is the strict
  bridge [VERIFIED orchestrator.py:2698-2776].
- Settlement is settle-once, never above the reservation, runs on every admitted child —
  pinned (14 tests green) [RAN]. The unit-semantics judgment (zero→zero, positive→bound,
  unknown→None) is recorded in the impl report; the zero arm is where I find a defect
  (R-W2-002) and the typed path is where I find dormancy (R-W2-001).

### C5 — ACP transcript digest (ce31ab1b + 61c5614d) — PASS
- Digest = sha256 over `canonical_json(params).encode() + b"\n"` per observed frame, ARRIVAL
  ORDER, folded BEFORE shape filtering (malformed frames hashed, not kept) [VERIFIED
  acp_adapter.py:505-534, 556-576]; honest-None at zero frames (`_frames` counter) (:534);
  carried on COMPLETED/CANCELLED/TIMEOUT/OUTCOME_UNKNOWN/FAILED alike; non-JSON-native frames
  fold deterministically (container-type marker, never repr) (:537-553).
- Terminal row carries the additive key `transcript_digest` when the result attests it;
  honest-absent otherwise; projection unperturbed (payload-only, no phase change)
  [VERIFIED orchestrator.py:1983-1996; core/types.py:461-486 doc block; tests/
  test_child_lifecycle.py:536-606 — RAN, green]. 13 adapter tests incl. two-sequences-
  differ, order-changes-digest, 10k-frames-memory-flat, malformed-hashed-not-kept, preview
  cap — green [RAN]. Uses `canonical_json` from `paa.ledger.events` (the repo's payload
  hashing vocabulary) — convention ✔.

### T3 — recorder-mediated command evidence (ce31ab1b + c54b4742) — PASS with R-W2-003
- `CommandSubagentAdapter` gains `recorder: RecorderCore | None = None` (default None keeps
  T1) [VERIFIED command_adapter.py:141, 127-135, 196-214]; the recorder branch mirrors
  run_segment's record=True branch (attest=False, quiet=True, child_env exactly
  `ctx.env_release`, memory 512); T3 attested only when seam + real bundle bytes on disk +
  binding cap allows [VERIFIED `_achieved_tier` command_adapter.py:435-452]; manifest cap
  still bounds from above; `fake-recorded` row is the registry's only cap above T1 with a
  real-subprocess integration proof [VERIFIED harness.py:635-660; test_command_adapter_
  recorder.py:301-393 — RAN, green incl. TIER_OVERCLAIM refusal on a T1-capped row].
- Production wiring: `_build_adapter_registry` passes `recorder=RecorderCore(sandbox,
  home=get_settings().home)` — same sandbox instance (pinned), ACP slot stays unmediated,
  sandboxless registry keeps refusing placeholders [VERIFIED orchestrator.py:1606-1626;
  tests/agents/test_orchestrator_recorder_wiring.py — RAN, green].
- R-W2-003: this wiring activates a known, measured platform race on the production path
  (see §2).

## 2. Findings

### R-W2-001 — MAJOR — typed C4 attestation has zero production feeders (dormant machinery)
- **Where:** `src/paa/agents/invocation.py:98-150` (`InvocationUsage`), consumed at
  `src/paa/agents/orchestrator.py:2752-2761`.
- **Evidence:** [RAN `rg -n "InvocationUsage\(" src/` → **no hits**; hits only in
  tests/agents/test_delegated_budget_settle.py (13 constructions)]. Every production
  `InvocationResult` construction leaves `usage=None`: internal_adapter.py:316-336
  (note only), acp_adapter.py, command_adapter.py. The impl report is honest
  ("No adapter fills usage today … the field is the seam adapters adopt next"), and ORCH
  D-003 defers models-side/internal-adapter adoption to T-307 (W3) — but the C4 "root fix"
  half is dead code until then: only the note-bridge is live.
- **Why it matters:** the typed authority path (provenance labels, one-sided honesty,
  construction-time refusal of malformed attestations) exercises exactly none of the
  production semantics it was built to enforce; W3 scope drift would leave it dormant
  permanently, and the bridge's zero-arm hazard (R-W2-002) is precisely the gap the typed
  field would close.
- **Recommended fix:** make "internal_adapter fills `usage` (and derives its note from it)"
  an explicit, checked-off acceptance item of T-307 (one if-block + derived rendering, per
  the impl report's own retirement plan); optionally a canary test that at least one src
  constructor passes a non-None `usage` when that lands.

### R-W2-002 — MAJOR — the note-bridge zero arm releases the reservation on the legacy default-0 token count
- **Where:** `src/paa/agents/orchestrator.py:2769-2775` (`_attested_usage_steps` note branch:
  `return 0 if int(value) == 0 else reserved`).
- **Evidence:** `AgentResult.tokens_consumed: int = Field(default=0)` [VERIFIED
  src/paa/agents/base.py:199] is the documented legacy under-count (INV-06 §(b): "missing
  usage reads as zero … TRUE at three layers"). The production **worker cell** builds its
  success results without `tokens_consumed` [VERIFIED src/paa/agents/reasoning.py:544, 589]
  → 0; the internal adapter renders that verbatim into `usage_note`
  [VERIFIED internal_adapter.py:318, 329, 346-352] on every COMPLETED/FAILED result; the
  settle converts "tokens_consumed=0" to `0`, and `BudgetLedger.reconcile(key, 0)` releases
  the whole reservation (charge 0) [VERIFIED budget.py:297-330 — deactivate + charge 0].
  Before the wave, the same child settled unknown → charged its 1-step reservation. The
  impl's own rejected-options analysis names this exact hazard ("a 1-step grant would admit
  unlimited sequential zero-usage children"), and the second re-pin in
  tests/agents/test_manifest_dispatch_runtime.py:296-306 (budget=1 exhaustion premise)
  had to swap in an attesting target precisely because the default `_Target` now settles
  free — the semantic shift is real and production-visible.
- **Why it matters:** the mandate's step budget no longer draws down on worker-cell
  delegations — the most common internal child — so admission control
  (`steps_needed > budget_remaining` refusal) weakens to depth/slot-only bounds; a note
  "0" cannot distinguish attested-zero from unreported-zero, and INV-06's own honesty rule
  says the legacy zero is an under-count, not an observation. The impl report's claim that
  the typed field keeps "production behavior byte-identical" is true for the typed field
  but NOT for the bridge's zero arm — the one charge that changed.
- **Recommended fix (1 line + test):** release-on-zero only when `result.usage` attests it
  (provenance reported/estimated, both sides known); for the note bridge alone, treat 0 as
  honest-unknown (`return None`) — the bound charge, exactly the pre-wave behavior — until
  adapters adopt the typed field. Re-pin the two zero-settle tests accordingly (they pin a
  sanctioned rule, so the re-pin is legitimate; document the rule change in the payload
  doc block if the wave wants to keep zero-release for typed attestations only).

### R-W2-003 — MAJOR — T3 wiring activates the measured `killed:closed` session race on the production command path
- **Where:** `src/paa/sandbox/subprocess_backend.py:486-494` (close: `if
  self._proc.returncode is None and not self._terminated: killed_reason="closed"` — no
  awaited exit observation before deciding), consumed via the newly-wired recorder branch
  `src/paa/agents/command_adapter.py:196-214` + `src/paa/agents/orchestrator.py:1606-1626`.
- **Evidence:** W2-IMPL-04 measured this race (~40% standalone, 3/3 under load) and posted
  a NEED for it (subprocess_backend is outside every W2 write-set) — their integration test
  was deliberately made "race-independent" [VERIFIED report §6.1; COMMS 15:47:45Z FINDING].
  W2-RECOVERY-04 then wired `recorder=RecorderCore(...)` into `_build_adapter_registry`,
  making recorder-mediated execution the **only** path for every production command child.
  `_collect_and_build` does await the exit future (:727-737), but `_killed_reason` was
  already set in close() before it; `_outcome_of_result` maps any kill reason → FAILED
  "killed:closed" even with exit_code 0 [VERIFIED command_adapter.py:455-476]. So a
  fast-exiting successful child (the fake-recorded fixture is exactly that) can journal
  FAILED while its own observe bundle records exit_code 0.
- **Why it matters:** the wave wired a seam while leaving a known, measured, dishonest-
  outcome bug on that exact path unfixed — pre-wave the race was test-only reachable; now
  it is production-reachable for every command child. Not a wave-2 code defect (the fix
  belongs to subprocess_backend.py), but the wiring decision activated it and the wave
  close should not leave it unscheduled.
- **Recommended fix:** schedule the close-path fix with a named owner (await the bounded
  exit observation before the returncode branch — e.g. `await asyncio.wait_for(shield(
  self._exit_future), timeout)` — then decide killed vs exited); until then, consider
  gating the production recorder wiring or keeping the killed:closed mapping honest in
  `_outcome_of_result` when exit_code == 0. ESCALATE to ORCH for wave-3 assignment (it is
  a platform fix outside W2 write-sets, correctly NOT band-aided inside command_adapter).

### R-W2-004 — MINOR — `_wire_specialists` failure path never actually closes the registry connection
- **Where:** `src/paa/runtime.py:1196-1202`.
- **Evidence:** `SpecialistInstallRegistry.close` is `async def` [VERIFIED
  specialist_registry.py:182-193]; in the sync `except Exception` block the code calls
  `registry.close()` without `await` — a coroutine object is created and dropped (no
  exception occurs, so `contextlib.suppress(Exception)` is inert); the sqlite connection
  stays open until GC, and a "coroutine never awaited" warning fires. The docstring says
  "degrade is not degrade-and-leak" — the code does not deliver that.
- **Recommended fix:** give the registry a synchronous dispose (e.g. `def dispose(self):
  self._conn.close()`) and call it here, keeping the async `close()` for the runtime closer
  list (which does `await closer()` correctly [VERIFIED runtime.py:288-301]).

### R-W2-005 — MINOR — the note-bridge parse accepts Unicode digit shapes
- **Where:** `src/paa/agents/orchestrator.py:2771-2775`.
- **Evidence:** `value.isdigit()` is True for non-ASCII digits: `"²".isdigit()` → True but
  `int("²")` raises ValueError — inside `mediate_delegation`'s `finally`, where a raise can
  mask the in-flight exception; Arabic-Indic digits coerce silently (`int("٣") == 3`). The
  note is adapter-authored today (ASCII f-string), so the exposure is a hostile/fake adapter
  or a future adopter — but INV-06 §(d)'s malformed-usage rule wants refused, not crashed.
- **Recommended fix:** `value.isascii() and value.isdigit()` (or wrap `int(value)` in the
  same refusal-as-unknown arm).

### R-W2-006 — NIT — `is_revoked` conflates "revocation store unreadable/missing" with "revoked"
- **Where:** `src/paa/marketplace/specialist_registry.py:308-330`.
- **Evidence:** any `sqlite3.Error` (including `no such table` if a registry is consulted
  before `ensure_tables`) answers `True` — every package then refuses PACKAGE_REVOKED.
  Fail-closed is the right direction, and the boot path always creates the table first;
  the nit is the verdict vocabulary (an operator reading "revoked" for a store problem).
  Note only; no change requested.

## 3. Band-aid doctrine / root-cause audit
- No sleeps/retries masking races anywhere in the diff [RAN rg for `sleep` additions → none].
- Except clauses are narrow and each carries a rationale (registry fail-closed reads,
  guarded ALTER race, sweep per-dir OSError warnings); the two broad `except Exception` in
  `_wire_specialists` are the file's established `_try_*` degrade-never-raise pattern with
  logged warnings — house style, not swallowed errors.
- No suppressed types/lint: mypy strict 0/306 and ruff clean at HEAD [RAN]; no `# noqa`
  additions; no new `if TYPE_CHECKING` blocks (existing blocks extended with classification
  comments, import-conventions lock green [RAN]).
- No test weakened to pass: the two re-pinned `test_manifest_dispatch_runtime` tests
  preserve their designed premises (grant exhaustion by a charging child) and cite the new
  rule in comments; the fake worker was swapped for an attesting one — that is a fixture
  change matching a sanctioned semantic change, not a mask. The C3c sha256-count test
  monkeypatches `hashlib.sha256` with save/restore and the real constructor —
  instrumentation, not mocking the unit under test (the ledger's own logic is unpatched).
- One doctrine observation (not a finding, disclosed honestly by the implementer): the
  killed:closed race was routed around by making the integration test "race-independent"
  rather than fixing the platform — correct call given write-set boundaries, but the
  activation consequence is R-W2-003.

## 4. Concurrency / idempotency / ordering / security / compatibility
- **Concurrency:** two boots racing the guarded ALTER re-check before re-raising; the
  registry's autocommit connection never holds a transaction across a consult; per-consult
  reads make no shared mutable state; `TokenLedger` remains single-loop (documented).
  Concurrent gate opens collapse to one discriminator (ledger idempotency) — pre-existing
  open_gate semantics, unchanged in shape by this wave.
- **Idempotency:** revocation INSERT … DO NOTHING (first event authoritative); sweep
  idempotent; settle settle-once; C3b served-without-re-execution pinned; duplicate gate
  does not re-open the sink (counting instrumentation around the real sink).
- **Ordering:** ACP digest in arrival order (sink is invoked via `create_task` in arrival
  order on one loop; body has no awaits → FIFO execution — deterministic); journal PROPOSED
  before effect unchanged.
- **Security:** bearer value never logged/journalled/echoed (env → in-memory door only;
  error messages name the variable, not the value; `_BEARER not in dump` pin); index key is
  sha256(bearer) (preimage-resistant, no claims); gate wire has no answer vocabulary;
  oversized question refused before any row; revocation reason truncated at 200;
  `GATE_QUESTION_MAX_BYTES`/`EVIDENCE_MAX_BYTES` bounded at parse. All SQL parameterized.
- **Compatibility:** additive-only everywhere — `call_id` (PROPOSED), `transcript_digest`
  (terminal rows), `InvocationResult.usage`/`record_run_dir`/`record_bundle_digest`,
  `run_bearer`/`idempotency` (optional host params), `BEARER_ENV` (additive env key; the
  frozen `TOKENS_ENV` shape untouched), `package_digest` column (nullable, guarded ALTER),
  `marketplace_specialist_revocations` (module-owned, allowlisted with reason), the
  `fake-recorded` row (grow-by-one; registry-content pins updated by the row's owner).
  Old-row replay: fold treats new keys as payload-only; projection-unperturbed tests pin
  it. No contract breaks found.
- **Interleavings tried (the brief's break-it list):** expired token after restart →
  per-process ledger answers unknown (pinned pre-wave; the C3b view is consulted only
  after token verification, so a stale bearer refuses `-32018` before dedup — correct
  order). Concurrent install + dispatch → per-consult read sees the committed row (pinned,
  two connections). Hostile declaration rows → fail-closed None / skipped in projection.
  Oversized payloads → question/evidence bounded at parse + sink; reason truncated.
  Bearer replay across restart → unknown (pinned). New-seq same-id divergence across
  restart → DivergentRepeatError halt (pinned). Same-id different-token retry → in-run
  registry diverges (full-digest comparison), cross-restart serves (journalled-fingerprint
  comparison) — the documented, deliberate asymmetry from INV-05 §C3b, verified in code.

## 5. D-007 — independently verified
[RAN `rg -n "RpcPipelineHost\(" src/` → **zero hits**; `rg "RpcPipelineHost" src tests
scripts examples` → rpc_host.py itself (definition, `__all__`, an error string),
tests/pipelines/{test_rpc_host,test_rpc_reshaped,test_rpc_gate_wiring}.py, and a comment +
function-local `_range_satisfied` import in `src/paa/pipelines/sandboxed.py:235-240` —
confirmed: a comment and a helper import, **not** a constructor call.] The claimed
resolution stands: zero production construction sites; C2's production emission activates
with the facade-adapter run door. Documented honestly at the module docstring
[VERIFIED rpc_host.py:131-146].

## 6. Dormancy status of the wave's machinery (honest ledger)
- C1: live (Runtime.build wires it on every sqlite-backed boot).
- C2: emission dormant (no run door) — sanctioned by D-007/brief fall-through; host-side
  acceptance + end-to-end wiring test landed instead.
- C3a: live channel, no production minting integration yet (TokenLedger still has zero
  production constructors — named follow-up, unchanged by this wave).
- C3b: live mechanism, activated by the same future run door that passes `idempotency=`.
- C3c: live (TokenLedger internal).
- C4: bridge live for internal children; typed field dormant (R-W2-001).
- C5 emit: live; digest computation live in the ACP adapter.
- T3: live in production via the command slot (and that is what activates R-W2-003).

## 7. AGENTS.md conventions
Strict mypy green (0/306) [RAN]; ruff line-length/format green [RAN];
`class X(str, enum.Enum)` pattern untouched; `InvocationUsage` uses `Literal` (no new
enums); docstrings carry RFC/ADR/INV rationale throughout the new code; `canonical_json`
used for the digest (§ payload-hashing rule); TYPE_CHECKING blocks extended with
classification, import-conventions lock green [RAN]; the docs-citation line-neutrality
discipline was actively managed (d09c5792).

## 8. Optimization list
**DO NOW (small, before wave close):**
1. R-W2-002: gate the zero-release arm on the typed attestation; note-bridge zero →
   unknown (restores the pre-wave charge for legacy-zero children). One condition in
   `_attested_usage_steps` + re-pin of the two zero-settle tests.
2. R-W2-005: `value.isascii() and value.isdigit()` in the same function.
3. R-W2-004: sync `dispose()` for the registry, used in `_wire_specialists`'s except arm.
4. Schedule the subprocess_backend close-path race fix (R-W2-003) with a named wave-3
   owner — it is now production-reachable for every command child.
5. Add "internal_adapter fills `usage`" as an explicit T-307 acceptance item (R-W2-001).
**DO LATER:**
6. Sync psycopg read model for the specialist registry on Postgres (named follow-up).
7. `record_run_dir`/`record_bundle_digest` payload keys on terminal rows (ORCH ruling
   pending — W2-IMPL-04 §6.3).
8. Recorder-home forwarding for non-default Settings composition roots (documented gap).
9. Wave-close re-pin (already scheduled): CODE_MAP row-7 + the docs-references citations.
**NOT WORTH IT:**
10. Deterministic ordering for `record_for_package` when two rows share a package digest
    (content-hash identity makes the collision near-impossible; fetchone suffices).
11. Engine-native JSON queries for `records_for_manifest` (Python parse is fine at
    operator-install scale, engine-neutral by design).
12. Hardening the bearer index key beyond sha256 (it has no authority; the binding digest
    is the authenticator).

## 9. Known-expected drift — NOTED, not flagged (per brief)
- CODE_MAP row-7 re-pin and README status-block regeneration: ORCH-scheduled at wave
  close; not run by me.
- The docs-references lock is red on wave-2 line shifts: 2 failing tests citing ~72 lines —
  runtime.py (60), rpc_host.py (8), replay.py (2), evals/harnesses.py (2) [RAN
  tests/conventions → counted]. Same known-drift category (wave-close re-pin), but note
  the impl reports' "2 pre-existing failures" phrasing counts failing *tests*; the
  citation count is an order of magnitude larger — the re-pin pass is bigger than the
  ledger's wording implies.
- COMMS.md shows modified-uncommitted in the working tree (sibling activity); untouched
  by me.

## 10. Long-run test (standing order 8) — reviewer's answer
- **Source:** one authority per fact — gate id minted only in `open_gate_with_id`;
  registry rebuilt from DB rows; idempotency view rebuilt from the journal fold; the
  bearer index is a derived lookup with no authority (mismatch → unknown, pinned).
- **Load:** C3c 2 hashes at any N (structural pin); C3b one fold at startup; ACP digest
  O(1) memory (10k-frame pin); C1 two SELECTs per bound-row consult on local sqlite.
- **Hostile:** malformed declaration/JSON rows, NULL digests, oversized questions,
  non-JSON-native frames, Unicode-digit notes (found R-W2-005), traversal-shaped dir
  names, symlinks — all answered or pinned fail-closed.
- **Operability:** revocation is the rollback door (durable, idempotent); every new
  payload key is additive and replay-tolerant; each C-item is independently revertible
  with a named failing test (impl reports' reversal anchors checked against the code).
- **Reversal:** verified per item in §1 — each fix's tests fail if the fix is reverted
  (the impl reports' fail-first claims are consistent with the code I read; I did not
  re-execute the revert probes myself, except where the tests' red-state comments encode
  them).

## 11. What I did NOT verify
- No full-suite run (orchestrator owns the gate); no Postgres-backend behavior (no DSN in
  sandbox — the postgres arm is code-reading only, as in the impl report); no live ACP
  vendor run; no CODE_MAP verifier run; R-W2-003's ~40% flake rate was not re-measured by
  me (code path read and the implementer's measured evidence accepted as data, consistent
  with the code I verified); the impl reports' "fail-first proven by direct revert" probes
  were not re-executed (their red-state reasoning was audited instead).

## 12. Verdict
Wave 2 is real, root-cause-shaped work: every C-item's machinery exists, is tested
deterministically, and lands additive with fail-closed defaults. Nothing is a band-aid
except the consequences of wiring dormant machinery into production before its dependent
fixes/adopters exist — which is exactly what R-W2-001/002/003 ask the orchestrator to
close. APPROVE-WITH-CHANGES: the three DO NOW code touches are one-file, one-function
fixes that do not reopen the wave's design decisions.
