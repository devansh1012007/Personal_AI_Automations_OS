# W2-REV-03 — delta review of the wave-2 improvement commits (read-only)

```text
ORCH-DIGEST
status: DONE (verdict: APPROVE — all three improvement commits verified, no blockers)
reviewer: W2-REV-03 (read-only; code SHAs reviewed: 6bc933d9, a08d1737, d3323270)
counts: findings 5 total — 0 BLOCKER, 0 MAJOR, 2 MINOR, 3 NIT (see Findings)
scoped-tests: tests/sandbox/test_session.py::TestCloseLabelsAKilledSession 2P;
  test_specialist_registry_db.py -k "RevocationFailClosed or ClosesTheConnection" 2P;
  test_delegated_budget_settle.py + test_internal_adapter.py 39P;
  test_child_lifecycle.py -k recorder/record/absent 3P; test_manifest_dispatch_runtime.py 25P;
  conventions/test_docs_references.py 11P; scripts/verify_code_map_refs.py -> "every reference verifies"
fail-first: RAN out-of-tree probe (fix disabled, _EXIT_OBSERVE_SECONDS=0.0, exact test
  interleaving) -> FAILED with killed_reason='closed' on an exit-0 child (pre-fix posture red, proven)
top-risks: (1) MINOR-1 residual dishonesty window: exited child whose watcher delivery
  starves >0.25s is still labelled killed:closed (bounded, scheduler-starvation only);
  (2) MINOR-2 latent crash: >4300-digit ASCII digit string in a legacy usage_note raises
  uncaught ValueError out of the settle bridge (pre-existing, not live today — no
  production adapter renders that note; retires at T-307; COMMS FINDING posted)
deferred-verified: TREV R-W2-006 DEFERRED + ACP/command usage -> Wave-3 T-307 both
  recorded in W2-IMPR-02-T-212.md (not silently dropped)
```

Reviewed exactly `git show 6bc933d9 a08d1737 d3323270` (not the whole wave), after
`templates/STANDING-ORDERS.md`. All file:line citations below were read in the current
tree unless tagged otherwise.

## 1. 6bc933d9 — sandbox close-race, registry dispose, revocation fail-closed

### 1.1 The bounded wait is correct and mirrors `_terminate`'s idiom

`SubprocessSandboxSession.close()` now runs, before the killed:closed decision
[VERIFIED src/paa/sandbox/subprocess_backend.py:509-515]:

```python
if self._proc.returncode is None and not self._terminated:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(asyncio.shield(self._exit_future), timeout=_EXIT_OBSERVE_SECONDS)
```

- **Idiom mirror**: byte-for-byte the same shape `_terminate` uses
  [VERIFIED src/paa/sandbox/subprocess_backend.py:692-695
  (`suppress(TimeoutError)` + `wait_for(shield(self._exit_future), timeout=grace)`)],
  at the decision point instead of after it, as the commit message claims.
- **No swallowed-consequential-error**: the only thing suppressed is `TimeoutError`,
  which *is* the "still unobserved" signal; the label is then decided by the
  re-check `self._proc.returncode is None and not self._terminated` on the following
  line, not by the try's success. `shield` keeps `_exit_future` pending for
  `_watch_exit` to resolve later, so the timeout cannot corrupt the future.
  `asyncio.TimeoutError` is the builtin `TimeoutError` on this interpreter
  [RAN `.venv/bin/python -V` -> 3.12.16; `requires-python >=3.11`], so the suppress
  catches the raised class. If the *caller* of `close()` is cancelled inside the
  `wait_for`, `shield` protects the future and `CancelledError` propagates normally.
- **Is the label honest when wait_for times out?** For a genuinely live child: yes —
  the kill that follows is real. For an *exited* child whose watcher delivery is
  starved past 0.25 s: no — it gets `killed_reason="closed"` while its observe bundle
  will record the real exit code. This residual window is bounded (5×
  `_EXIT_POLL_SECONDS`, itself the poll that resolves the future) and only opens under
  extreme scheduler starvation; the pre-fix window was *unbounded* (any delivery lag).
  MINOR-1 below — comment states the live-child case but not this dead-but-slow case.

### 1.2 The fail-first test's interleaving is the real race window

`test_a_deferred_exit_delivery_is_not_labeled_a_kill`
[VERIFIED tests/sandbox/test_session.py:384-424] replaces `transport._process_exited`
and defers the real delivery 0.05 s via `loop.call_later`. This is the correct lever:
every child-watcher kind (threaded and pidfd) funnels the exit into
`BaseSubprocessTransport._process_exited`, which is what sets `returncode` — the one
fact `close()` reads. Deferring it defers `returncode`; the drain-then-close posture
afterwards is `RecorderCore.record` verbatim. I proved the fail-first claim
empirically without touching the repo [RAN out-of-tree probe at
/home/z/w2rev03/test_w2_probe.py, replicating the test with
`sb._EXIT_OBSERVE_SECONDS = 0.0` (the pre-fix posture) -> FAILED, `killed_reason='closed'`
on an exit-0 child, 1 failed in 0.89s; with the fix, the repo test passes:
RAN `pytest tests/sandbox/test_session.py -k TestCloseLabelsAKilledSession -q` -> 2P].

### 1.3 Deadlock analysis

No deadlock path: the observation is bounded (0.25 s); `close()` holds `_close_lock`
for a bounded time so a concurrent second closer waits bounded; an already-dead child
with a dead watcher simply times out into the kill-label path, and `_terminate`'s
reaps are themselves bounded (`_reap_all` / `_REAP_TIMEOUT_SECONDS`). Deadline interplay:
`_closing=True` is set before the wait, so an expiring `_deadline` stands down
[VERIFIED subprocess_backend.py:639-643 guard `if self._closing ...: return`]; a
deadline that fired before `_closing` was set kills and labels timeout, and close()'s
second check then sees `_terminated` and does not overwrite the label. Consistent
either way.

### 1.4 Registry dispose (REV MINOR-1 / R-W2-004) — correct root fix

The degrade arm in `_wire_specialists` called async `registry.close()` from a *sync*
`except` — a dropped coroutine that closed nothing. Now `SpecialistInstallRegistry`
gains sync `dispose()`; `close()` delegates to it
[VERIFIED src/paa/marketplace/specialist_registry.py:182-204, docstring explains the
dropped-coroutine leak]; the sync arm calls `registry.dispose()`
[VERIFIED src/paa/runtime.py:1197-1204]. One implementation serves both entry points.
sqlite `Connection.close()` is idempotent, so double-close is safe. Test pins the
closed connection (`sqlite3.ProgrammingError` on the probe)
[VERIFIED tests/marketplace/test_specialist_registry_db.py:247-249]
[RAN scoped `-k "RevocationFailClosed or ClosesTheConnection"` -> 2P]. The
`contextlib.suppress(Exception)` around the dispose call remains — degrade-never-raise
by design; sqlite close effectively never raises; acceptable.

### 1.5 Revocation fail-closed test (TREV R-W2-005)

Pins the catch arm directly: revocation table dropped post-boot, evidence table still
consultable → `is_revoked` answers `True`, one `specialist_registry.revocation_read_failed`
warning, and the boundary composes a revoked verdict
[VERIFIED tests/marketplace/test_specialist_registry_db.py:343-365]. Sound; matches the
fail-closed contract. [RAN scoped -> 2P].

## 2. a08d1737 — settle gate on typed attestation

### 2.1 Mapping verified end-to-end [VERIFIED src/paa/agents/orchestrator.py:2798-2821]

- Legacy note bridge: zero now returns `None` (unknown → the reservation is the
  charge), positive still `reserved`; the structured arm is consulted first and the
  internal adapter always fills `usage`, so internal children never reach the bridge.
- Typed: `provenance="unavailable"` → None; total unknown → None; typed zero → 0
  (release); positive → bound [VERIFIED orchestrator.py:2798-2806].
- Internal adapter: `tokens_consumed == 0` → `InvocationUsage(provenance="unavailable")`;
  positive → `total_tokens` [VERIFIED src/paa/agents/internal_adapter.py:359-380, both
  ok and error arms]. `usage_note` rendering untouched in the diff — byte-identical
  journal rendering preserved as claimed.
- `InvocationUsage` grows additive `total_tokens`: negative refused,
  unavailable-with-count refused for all three fields, all-three-present
  split/total disagreement refused at construction
  [VERIFIED src/paa/agents/invocation.py:158-201]; `tokens_consumed` property prefers
  the split's sum (equal by construction) else the total, else unknown
  [RAN construction probes: one-sided split + total=10 -> 10; total_tokens=0 -> 0].

### 2.2 Is the zero/“unavailable” mapping complete and honest? Yes, with a stated seam limit

At `AgentResult.tokens_consumed` (int, default 0) an attested zero is *not*
distinguishable from "never attested" — that is INV-06 §(b)'s documented seam fact, not
a review gap. The adapter therefore maps 0 → `unavailable` (fail-closed: charge the
reservation, never a free release), and a *genuinely* attested zero is expressible only
through the typed field — `InvocationUsage(total_tokens=0)` settles 0, and that arm is
test-pinned [VERIFIED tests/agents/test_delegated_budget_settle.py:598-602]. So:
0-attested vs unavailable are distinguishable *at the typed layer*, indistinguishable
*at the int seam* — which is exactly the honest statement the code and commit make.
The cost is conservative over-charging of truly-zero in-process children until T-307's
models-side provenance sibling; overcharge is recoverable, free-release is not —
correct direction. (NIT-2 below notes the in-flight-T3-recorder asymmetry for command
children.)

### 2.3 ASCII-exact digits

`key != "tokens_consumed" or not value.isascii() or not value.isdigit()`
[VERIFIED orchestrator.py:2807-2812]. Closes the non-ASCII hole the commit names
(`isdigit` alone admitted `٣`/`²`, where `int()` folds or raises — the raise was a
latent pre-fix ValueError). Test rows added for both
[VERIFIED tests/agents/test_delegated_budget_settle.py:517-518]. This hardening
missed one adjacent case — see MINOR-2.

### 2.4 Double-settle idempotency preserved

`reconcile` is documented and implemented as first-settlement-wins under the ledger
lock [VERIFIED src/paa/agents/budget.py:291 ("Reconciling twice returns the first
settlement"), :295-298]; the commit does not change the reconcile call site, count, or
key (still the single-slot `attestation[0]` read in the `finally`). The dedicated test
is untouched and passed [RAN test_delegated_budget_settle.py + test_internal_adapter.py
-> 39P].

### 2.5 Terminal-row keys (TREV R-W2-002)

`record_run_dir` / `record_bundle_digest` emit is additive-optional-honest-absent on
any result-bearing row, FINISHED and FAILED alike
[VERIFIED src/paa/agents/orchestrator.py:1996-2010, guarded by `is not None` exactly
like `transcript_digest`]. Replay safety: the fold treats `SUBAGENT_CHILD_*` payload
keys as payload-only (no phase change) — pinned by
`test_a_record_carrying_row_leaves_the_projection_unperturbed` and
`test_absent_recorder_keys_are_honest_absent` [VERIFIED
tests/agents/test_child_lifecycle.py:631-677; RAN -k selection -> 3P]. Doc rows in
`core/types.py` are line-neutral (13+/13− in the commit stat) and restate the additive
keys [VERIFIED src/paa/core/types.py:462-472]. Tests updated consistently
(`test_manifest_dispatch_runtime.py`'s default-worker expectations flip from
known-usage to unknown-usage — semantically required by the gate, not a weakening).

## 3. d3323270 — citation-only verified

Commit touches only README/docs/CODE_MAP/COMMS(+28 appended lines)/
`tests/conventions/test_docs_references.py` PINNED_ANCHORS — zero `src/` changes, so
"citation-only" holds [VERIFIED `git show --stat d3323270`]. Spot-checked anchors
(read the target line, not just re-numbering):

| anchor | target line read | verdict |
|---|---|---|
| `src/paa/runtime.py:148` | `class RouterModelAdapter:` | ✓ |
| `src/paa/agents/orchestrator.py:2713` | `def _attested_usage_steps(` | ✓ |
| `src/paa/agents/orchestrator.py:1940` | `async def _emit_child_terminal(` | ✓ |
| `src/paa/marketplace/specialist_registry.py:146` | `class SpecialistInstallRegistry:` | ✓ |
| `src/paa/thread/harness.py:647` | `FAKE_RECORDED = HarnessBinding(` | ✓ |
| `src/paa/pipelines/rpc_host.py:326` | `BEARER_ENV = "PAA_RUN_BEARER"` | ✓ |
| `src/paa/agents/orchestrator.py:2829` | `class OrchestratorGateSink:` | ✓ |

Plus pinned-anchor constants (`runtime.py:355` `async def submit(`, `runtime.py:465`
`async def run(...)`) verified by the repo's own gates [RAN
`pytest tests/conventions/test_docs_references.py -q` -> 11P;
RAN `python scripts/verify_code_map_refs.py` -> "every reference verifies"].

## 4. Deferred items — recorded, not dropped [VERIFIED in the improve reports]

- **TREV R-W2-006** (FAILED-row retry gap): W2-IMPR-02-T-212.md line 15 counts it
  ("DEFERRED 1 (TREV R-W2-006 — real test gap, fix+test live in tests/pipelines +
  rpc_host.py, both outside write-set; pipelines/** forbidden)"); section 2.5
  (lines 155-168) carries the evidence and the pipelines-owner handoff.
- **ACP/command usage adoption → Wave-3 T-307**: W2-IMPR-02-T-212.md line 116
  ("ACP and command adoption: **DEFERRED to Wave-3 T-307** per the brief") and
  `needs_followup` line 23; also restated in the settled docstrings
  [VERIFIED orchestrator.py:2777-2779, invocation.py:215-220] so the deferral is
  discoverable from the code, not only the report.

## Findings

| # | sev | where | finding | recommended fix |
|---|---|---|---|---|
| MINOR-1 | MINOR | src/paa/sandbox/subprocess_backend.py:509-515 | Residual label dishonesty: an *exited* child whose watcher delivery starves >0.25 s is still journalled `killed_reason="closed"` while its observe bundle records the real exit code. Bounded (5× poll interval) and vastly narrower than the pre-fix unbounded race; only opens under scheduler starvation. | Extend the `_EXIT_OBSERVE_SECONDS` comment to state this residual window explicitly (the comment covers only the live-child case). Optionally have `_collect_and_build` prefer the finally-observed exit code over the label. Low priority; no action required to approve. |
| MINOR-2 | MINOR | src/paa/agents/orchestrator.py:2814-2820 | Latent crash: a legacy `usage_note` first field `tokens_consumed=<more than 4300 ASCII digits>` passes `isascii()+isdigit()` but `int(value)` raises `ValueError` (CPython int-max-str-digits) — uncaught out of `_attested_usage_steps`, which sits in `mediate_delegation`'s `finally`, so it would replace the delegation outcome. Pre-existing before this commit (same `int()` behind `isdigit()`-only); not live today (internal children are typed now; ACP/command adapters render no `tokens_consumed=` note — rg found none in acp_adapter.py/command_adapter.py). | At the bridge's malformed rule: `if len(value) > 32: return None` (honest-unknown) — or catch `ValueError` → `None`. Bridge retires at T-307 anyway. Out of my read-only scope → COMMS FINDING posted for the orchestrator/bridge owner. |
| NIT-1 | NIT | tests/sandbox/test_session.py:298-311 | The deterministic gate monkeypatches asyncio-private `transport._process_exited`. Intentional and the only deterministic lever; brittle across future asyncio internals. | None needed; the un-instrumented twin covers the invariant if the private hook moves. |
| NIT-2 | NIT | src/paa/agents/internal_adapter.py:359-380 | Command children are recorder-mediated (T3) yet still settle through the note bridge until T-307 — the same int-seam ambiguity (their real usage reads as 0) means recorder-mediated command runs charge unknown today. Consistent with the deferral; noted for T-307 sizing. | Fold into T-307's adoption scope (already recorded in W2-IMPR-02's needs_followup). |
| NIT-3 | NIT | tests/sandbox/test_session.py:326-348 | The un-instrumented twin is environment-dependent pre-fix (its own docstring says so); post-fix it is deterministic. | None; keep as invariant twin. |

## Out-of-scope findings (per standing orders)

- MINOR-2 above is the only one; posted to COMMS.md as a FINDING line for the bridge
  owner (orchestrator.py is outside this reviewer's read-only scope; no code was
  modified by this review).

## Verification log (commands and outcomes)

- [RAN] `pytest tests/sandbox/test_session.py -k TestCloseLabelsAKilledSession -q` → 2P
- [RAN] `pytest tests/marketplace/test_specialist_registry_db.py -k "RevocationFailClosed or ClosesTheConnection" -q` → 2P
- [RAN] `pytest tests/agents/test_delegated_budget_settle.py tests/agents/test_internal_adapter.py -q` → 39P
- [RAN] `pytest tests/agents/test_child_lifecycle.py -k "recorder_run_dir or record_carrying or absent_recorder" -q` → 3P
- [RAN] `pytest tests/agents/test_manifest_dispatch_runtime.py -q` → 25P
- [RAN] `pytest tests/conventions/test_docs_references.py -q` → 11P
- [RAN] `python scripts/verify_code_map_refs.py` → "verify_code_map_refs: every reference verifies"
- [RAN] out-of-tree fail-first probe `/home/z/w2rev03/test_w2_probe.py` (repo untouched;
  `sb._EXIT_OBSERVE_SECONDS = 0.0`, exact test interleaving) → FAILED with
  `killed_reason='closed'` on an exit-0 child — the fix is load-bearing and the test
  genuinely fails without it.
- [RAN] `python -c` probes of `InvocationUsage` construction edges (one-sided+total,
  typed zero, giant total) and of `_attested_usage_steps` with giant digit strings
  (→ ValueError escapes; basis of MINOR-2).

## Long-run test (standing orders §8)

- Source: both fixes are root-cause (observe-before-label at the decision point;
  typed authority instead of string parsing); no band-aids, no sleeps masking races
  (the 0.25 s bound is a *decision input*, not a retry).
- Load/concurrency: close() under concurrent callers serialises on `_close_lock`
  (bounded extra 0.25 s); the settle path adds no locks or loops.
- Hostile input: MINOR-2 is the one remaining hostile-input hole in the bridge
  (oversized digits); malformed/foreign/non-ASCII shapes are refused honestly.
- Operability: dispose() is observable (closed connection refuses `execute`);
  terminal-row keys are additive with old-ledger replay tolerance pinned.
- Reversal: reverting 6bc933d9's observation re-opens the red probe (proven); reverting
  a08d1737's gate makes `test_a_legacy_zero_note_settles_unknown_not_a_free_release`
  and the internal-adapter zero test fail (pre-fix free-release), and the
  `record_run_dir` emit tests fail (keys never landed).

## Uncertainty / not verified

- I did not re-run the full wave-2 suite (orchestrator's gate per standing orders);
  only the scoped selections above.
- The commit message's "README regenerated only via scripts/status.py --write" is
  taken on trust (the README diff is a status table; I verified no logic in it).
- MINOR-1's starvation window is reasoned, not reproduced (no way to starve a watcher
  thread deterministically here).
- COMMS.md gained 28 appended lines inside d3323270 (the wave's entries swept in with
  the docs commit) — docs-only, but the batch-commit of COMMS lines by W2-IMPR-03
  rather than each author is an orchestration-style observation, not a defect.
