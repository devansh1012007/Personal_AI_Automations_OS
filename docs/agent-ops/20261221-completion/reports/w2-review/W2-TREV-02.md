# W2 test review — W2-TREV-02 (read-only reviewer, wave 2 C-list)

ORCH-DIGEST:START
status: DONE
task: W2-TREV-02 — judge wave-2 tests as work product + verify three ORCH-ruling items (a/b/c)
confidence: high (all three items code-verified; race re-proven stronger than claimed; scoped suites rerun green)
files_changed: 1 (this report only — read-only mandate honored, no commits, no tree edits)
commits: none (read-only)
tests: [RAN `.venv/bin/python -m pytest tests/agents/test_acp_transcript_digest.py tests/agents/test_delegated_budget_settle.py -q` -> 27 passed, exit 0] [RAN `tests/agents/test_orchestrator_gate_sink.py tests/agents/test_orchestrator_recorder_wiring.py tests/agents/test_child_lifecycle.py -q` -> 25 passed] [RAN `tests/pipelines/test_run_tokens.py -q` -> 36 passed] [RAN `tests/marketplace/test_specialist_registry_db.py tests/marketplace/test_specialist_orphan_reconcile.py -q` -> 20 passed] [RAN `tests/runtime/test_specialist_wiring.py tests/agents/test_command_adapter_recorder.py -q` -> 20 passed] [RAN `tests/pipelines/test_rpc_gate_wiring.py "tests/pipelines/test_rpc_reshaped.py::TestCrossRestartDedup" "tests/pipelines/test_rpc_host.py::TestBearerDelivery" -q` -> 17 passed] [RAN `tests/agents/test_specialist_dispatch.py tests/pipelines/test_journal.py tests/pipelines/test_replay.py -q` -> 70 passed] [RAN /home/z/w2-review-tmp/race_probe.py (tree untouched) -> killed:closed 10/10 on an exit-0 fast child]
needs_followup: R-W2-001 close() kill-label race (root fix + fail-first test sketched below, feeds improve wave); R-W2-002 emit-side record_run_dir/record_bundle_digest; R-W2-003 InvocationUsage adapter adoption (internal/ACP/command change list); R-W2-004 sink bounds question but not evidence
contracts_changed: none (review only)
ownership_violations: 0 (report file only; no edits to src/tests; no commits)
digest_lines: 14
ORCH-DIGEST:END

## Scope and method

Read in full: STANDING-ORDERS, the four w2-impl reports (W2-IMPL-01…04, incl. the two
recovery completions folded into 02/03), and every new/changed test file from
`git diff --name-only 35783ab6..HEAD -- tests/` (21 files), each against its source
counterpart (specialist_registry.py, specialist_installer.py, orchestrator.py,
emit/settle/sink sites, acp_adapter.py, command_adapter.py, internal_adapter.py,
invocation.py, subprocess_backend.py, rpc_host.py, rpc_contracts.py, run_tokens.py,
journal.py, replay.py, harness.py). COMMS tail read at start (last line:
W2-RECOVERY-04 DONE @16:28:12Z). Scoped suites rerun per standing order 17 — all green
(digest+settle 27, sink/wiring/lifecycle 25, run-tokens 36, registry+orphan 20,
wiring+recorder 20, gate/dedup/bearer 17, dispatch+journal+replay 70). A race
reproduction probe was run from `/home/z/w2-review-tmp/` (outside the repo; the tree
was never modified).

## Verdict on the tests as work product

The wave-2 test corpus is strong — the best I have reviewed in this run's waves.
Highlights per dimension:

- **Fail-first (dimension 1).** Every report's reversal claims were verified by
  enumeration (below). No test was found that cannot fail: each new suite pins a
  behavior that did not exist at 35783ab6 (isinstance of a boundary that was `None`,
  payload keys that were never written, a recorder seam that did not exist, an index
  that did not exist, call ids that were never folded). Fail-first evidence accepted.
- **Assertion quality (dimension 2).** Assertions are behavior- and value-specific
  (exact digests recomputed with the production recipe `_expected_digest`, exact
  gate ids `gate:worker:1`, exact tier verdicts, exact ledger counters
  `unknown_usage == 0`, `committed == 3`). Determinism discipline is exemplary:
  `SteppedClock` in both adapter suites, gated readers/writers (`_StagedReader`,
  `_FrameWatchingWriter`) that make frame ordering a harness fact rather than a
  scheduler race, `_Clock` in run-tokens. No `sleep`-based tests, no wall-clock reads,
  no order dependence; fixtures are function-scoped `tmp_path` per test. The
  `gate.wait(timeout=10)` calls in the reshaped harness are bounded synchronization
  gates, not sleep-masking — acceptable, though a timeout that fires returns EOF
  silently (`test_rpc_reshaped`-area `_StagedReader.readline`) which can make an
  overloaded CI run fail confusingly rather than loudly (INFO note, not a defect).
- **Over-mocking (dimension 3).** Checked each unit-under-test:
  registry DB tests use a real installer over a real sqlite file on a second real
  connection [VERIFIED tests/marketplace/test_specialist_registry_db.py:83-107];
  the wiring test drives a real `SpecialistInstaller` and a real `Runtime.build`
  [VERIFIED tests/runtime/test_specialist_wiring.py:78-127]; the T3 proof uses a
  real `SubprocessSandbox` + real `RecorderCore` + real child process
  [VERIFIED tests/agents/test_command_adapter_recorder.py:318-381]; the gate sink
  runs a real `ChiefOrchestrator` over a real `LedgerStore` and the end-to-end test
  rides the real serving stack (only the sandbox session is that suite's established
  double); the settle goes through the real `mediate_delegation` finally with one
  real `InternalPythonAgentAdapter` end-to-end; the bearer channel is proven against
  the real in-process SDK child. The unit halves that *do* use doubles (scripted
  `InvocationResult`, `_FakeAcpClient`, `_FakeRecorder`) mock seams, never the unit
  under test — and each has a real-stack twin. No over-mocking findings.
- **Negative wall (dimension 4).** Covered: malformed declaration rows (two shapes),
  NULL-digest legacy rows, unknown digests, wrong-manifest binding, traversal-shaped
  dir names, symlinked version dirs, unreadable orphan (root-skipif, honest),
  unreadable registry (garbage bytes), revoked-after-restart + idempotent re-revoke,
  cross-connection visibility, 10k-frame memory flatness (len-tracking, no memory
  probe), bearer never in journal rows (`assert _BEARER not in dump`), oversized
  question refused before the row, malformed usage notes (5 shapes), 100000-token
  vs 5-step grant clamp, negative/contradictory `InvocationUsage` construction,
  settle-once, sibling-settle independence. Gaps enumerated in the findings below
  (revocation read failure, oversized evidence, FAILED-row cross-restart retry,
  concurrent install-vs-sweep).
- **Mutation thinking (dimension 5)** — per area, would the tests catch it:
  - *registry/boundary:* inverted `is_revoked` (revocation-persistence + verdict tests
    fail); wrong digest spelling (bare-vs-framed: `test_the_row_answers_the_bare_digest…`
    fails); missing NULL-skip in `installed_records` (legacy test fails); sweep
    deleting row-backed dirs (drifted-bytes test fails); sweep raising on hostile
    names (boot-survives-hostile-tree fails); wrong fail-closed direction on unreadable
    registry (deletes-nothing test fails). Not caught: `is_revoked`'s catch-arm
    returning False instead of True (R-W2-005).
  - *gate sink:* id minted at the seam (discriminator equality tests fail); redelivery
    double-row (suppress test fails); origin dropped or caller-supplied (verbatim
    origin assertion fails); oversized question accepted (refusal test fails);
    signature drift (protocol-match test fails). Not caught: oversized *evidence*
    (R-W2-004).
  - *settle:* inverted zero/positive branch (unit derivation tests fail); note-parse
    loosened to regex-ish acceptance (the 5 malformed shapes fail); typed field
    ignored (authority + precedence tests fail); double-charge (settle-once fails);
    missing reservation release (remaining==5 assertions fail). Missing await: N/A
    (sync path). CANCELLED-fate settle not pinned (minor).
  - *digest:* hash-after-filter (malformed-frames test fails); zero-frames lying
    (honest-None test fails); fill only on COMPLETED (3 dying-turn tests fail);
    preview/digest conflation (two preview-cap suites fail); nondeterministic fold
    (replay-determinism test fails). Not caught: exact marker bytes for
    unserializable frames (determinism pinned, recipe not — INFO).
  - *bearer/dedup/index:* index given authority (decoy test fails — `verify` refuses
    on binding-digest mismatch); O(n) regression (hash-count structural pin fails at
    N=8/64); cleanup leaking index entries (cleanup test fails); divergence check
    dropped (same-id/different-request test fails); fold registering FAILED rows
    (view tests fail). Not caught: host-level re-execution of a FAILED-row retry
    (view-level only, R-W2-006).

## Fail-first claim verification (reports' reversal probes)

- **W2-IMPL-04 "9 of 13 digest tests red with the fill reverted"** — VERIFIED by
  enumeration [VERIFIED tests/agents/test_acp_transcript_digest.py]: the 9 that fail
  are TestTheDigestSeesTheWholeStream minus the honest-None pin (4), all 3 of
  TestFramesOnDyingTurns, both of TestThePreviewCap; the 4 that pass are the
  designed honest-None pin plus the 3 sink-level tests that drive the collector
  directly and never touch the adapter's fill. Count matches exactly.
- **W2-IMPL-03 "3 of 4 emit tests fail with the emit line removed"** — VERIFIED:
  filled-reaches-row, timeout-carries, projection-unperturbed fail;
  honest-absent-is-honest-absent passes by design [VERIFIED
  tests/agents/test_child_lifecycle.py:540-606].
- **W2-RECOVERY-04 "structured branch disabled → 3 fail; recorder unwired → 1 fails"**
  — VERIFIED by enumeration: authority/precedence/end-to-end fall back to the note
  bridge and fail [VERIFIED tests/agents/test_delegated_budget_settle.py:515-610];
  the wiring pin fails at construction without the seam [VERIFIED
  tests/agents/test_orchestrator_recorder_wiring.py:78-102].
- **W2-IMPL-03 "settle reverted to None → 7 fail"** — consistent with enumeration of
  the 9-test settle suite plus the re-pinned wave-1 pins (6 settle assertions with
  known-usage expectations + the re-pinned `unknown_usage == 0` premise) — plausible,
  not re-run (would require a tree edit).
- **W2-IMPL-01 wiring red state** — verified by reading: at 35783ab6
  `Runtime.build` passed no `package_trust_boundary`, so the isinstance pin fails;
  the dispatch pin's red state is attested by the sibling dispatch suite, which I
  reran green (part of the 70-dot run) — the pre-change behavior (`UNTRUSTED_PACKAGE`
  refusal) is the documented default that suite pins.

## The three ORCH-ruling items

### (a) record_run_dir / record_bundle_digest emission — CONFIRMED not emitted; emit them

[VERIFIED src/paa/agents/orchestrator.py:1981-2003] `_emit_child_terminal` writes
`evidence_tier_achieved`, `bypass_paths`, `result_digest`?, `transcript_digest`?,
`worktree_before/after_digest`?, `usage_note`? — it never reads
`result.record_run_dir` / `result.record_bundle_digest`. The fields exist
[VERIFIED src/paa/agents/invocation.py:197-198] and the command adapter fills them
on every recorder-mediated run [VERIFIED src/paa/agents/command_adapter.py:280-281]
— including T1-capped rows whose artifacts still landed (:263 pins that). The
payload-contract doc lists no such keys [VERIFIED src/paa/core/types.py:462-484].

**Recommendation (ORCH leaning YES when not None — agreed):** add two additive,
honest-absent payload keys in the `if result is not None:` block, right beside the
`transcript_digest` precedent (orchestrator.py:1986-1995):

```python
if result.record_run_dir is not None:
    # C5/T3 (ADR-0060): the recorder run directory + observe-bundle digest —
    # additive, honest-absent; any terminal row whose result attests them
    # carries them (the emit is result-shaped, like transcript_digest).
    payload["record_run_dir"] = result.record_run_dir
if result.record_bundle_digest is not None:
    payload["record_bundle_digest"] = result.record_bundle_digest
```

Exact key names: `record_run_dir` (str, the run directory) and
`record_bundle_digest` (sha256 hex) — matching the `InvocationResult` field names
and the thread journal's existing `record_run_dir` vocabulary
[VERIFIED src/paa/thread/journal.py:220], so the two audit surfaces name the same
fact the same way. Emit on FINISHED, FAILED and OUTCOME_UNKNOWN alike (result-shaped
rule; the honest-absent design tolerates pre-key rows). Also update the
core/types.py doc block rows (SUBAGENT_CHILD_FINISHED gains
`record_run_dir?, record_bundle_digest?`) — the doc is line-sensitive; restating
within the same line count is the pattern d09c5792 used. No fold change: the keys
are payload-only, the same replay tolerance `test_a_digest_carrying_row_leaves_the_projection_unperturbed`
pins for transcript_digest. Fail-first test (ready to write): the four-line
child-lifecycle pattern — scripted result with `record_run_dir="/x/run",
record_bundle_digest="a"*64` → assert both keys on the FINISHED row, and absent when
None; red at HEAD because the key never lands.

### (b) InvocationUsage adapter adoption — CONFIRMED zero adapters fill `usage`

[VERIFIED by grep: `usage=` appears in no adapter — only orchestrator.py:2752 reads
it; internal_adapter.py:318/329 render `usage_note` from `AgentResult` fields
(internal_adapter.py:345-352); acp_adapter.py and command_adapter.py construct no
attestation.] The settle still runs on the note bridge for every production child.
For C4 to be production-effective, three adapters must adopt the field:

1. **internal — `InternalPythonAgentAdapter._result_from`**
   (internal_adapter.py:303-343). It attests **tokens** (a single total:
   `AgentResult.tokens_consumed`, an int ≥ 0; latency/model stay note-only).
   Because `InvocationUsage` models a prompt/completion split and the in-process
   child attests only a total, the honest fill needs one additive member:
   `total_tokens: int | None = None` on `InvocationUsage` (validated non-negative
   in `__post_init__`; `tokens_consumed` returns the split sum when both sides are
   known, else `total_tokens`), then fill
   `usage=InvocationUsage(total_tokens=result.tokens_consumed)` (provenance
   "reported", the default) on both the ok and error arms, and derive `usage_note`
   from the field so the journal's rendering stays byte-identical while the settle's
   note-bridge branch retires for internal children. Tests to add: typed authority
   end-to-end with the note *removed* (today only the scripted path proves it), and
   `tokens_consumed=0 → total settles zero`.
   (Rejected alternative: `prompt_tokens=None, completion_tokens=N` — a one-sided
   attestation reads as unknown to the existing property and would silently
   regress the settle to unknown; fabricating `prompt_tokens=0` is a count the
   child never attested.)
2. **ACP — `AcpSubagentAdapter`** (acp_adapter.py invoke exit paths, :318 area).
   The v1-minimal ACP wire here carries **no usage vocabulary at all**
   [VERIFIED: no `usage`/`token` match in src/paa/acp/*; session/update emits
   agent_message_chunk only, protocol.py:159-162]. The honest adoption is
   `usage=InvocationUsage(provenance="unavailable")` on every exit path —
   behavior-identical to today's `usage_note=None` settle outcome, but the typed
   vocabulary now says "no usage attested" instead of nothing, and the bridge
   retires per-adapter. When the ACP wire later gains a usage content block, the
   adapter upgrades to reported counts — the seam is already the right shape.
3. **command — `CommandSubagentAdapter._result`** (command_adapter.py:417-432).
   A vendor CLI child attests no tokens; "captured usage" would need a closed
   parse of a structured usage line the child emits — none exists, and inventing
   one is exactly the guessing INV-06 §(d) forbids. Adopt
   `usage=InvocationUsage(provenance="unavailable")` in the one construction site
   so command children also carry the explicit no-attestation claim.

Concrete change list: (i) `invocation.py` — additive `total_tokens` + validation +
property arm; (ii) `internal_adapter.py` — fill the field + derive the note;
(iii) `acp_adapter.py` / `command_adapter.py` — one `unavailable` construction per
result; (iv) `orchestrator._attested_usage_steps` — read `total_tokens` when the
split is unknown (one-line arm); (v) tests: internal typed-authority end-to-end,
one-sided-split + total-only honesty, unavailable-for-both-external-arms settle as
unknown. Optional separate ruling: journal the typed attestation on terminal rows
(`usage` payload key) — today only `usage_note` rides; do not couple it to this list.

### (c) SubprocessSandboxSession.close() race — CONFIRMED, worse than reported

W2-IMPL-04 §6.1 claimed `killed:closed` for an already-exited fast child at ~40%.
[VERIFIED by RAN probe (see digest): in the exact `RecorderCore.record` posture —
drain stdout to EOF, then close() — a `python -c "print('x')"` child produced
`killed_reason="closed"` **10 of 10 runs** in this environment.] Root cause
[VERIFIED src/paa/sandbox/subprocess_backend.py:491-498]: close() decides the kill
label from `self._proc.returncode is None`, but the exit code is set by the
child-watcher callback delivered through `call_soon_threadsafe` — the drain's EOF
read resolves before that callback runs, so close() labels a kill that never
happened while the observe bundle's own child block records `exit_code: 0`
(self-contradicting evidence, exactly W2-IMPL-04's finding).

**Root fix** (mirrors the idiom `_terminate` itself already uses at :668-671 —
bounded wait on the real exit signal, not a sleep mask): in `close()`, before the
label decision, await the exit observation bounded:

```python
if self._proc.returncode is None and not self._terminated:
    # A root that already exited is reported by its own exit code; the
    # watcher may not have delivered the code yet — observe it, bounded,
    # before claiming a kill ("closed" must mean a kill happened).
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(
            asyncio.shield(self._exit_future), timeout=_EXIT_OBSERVE_SECONDS
        )
if self._proc.returncode is None and not self._terminated:
    if self._killed_reason is None:
        self._killed_reason = "closed"
    log.info("sandbox.subprocess.session_closed", pid=self._proc.pid)
```

`_EXIT_OBSERVE_SECONDS` must exceed the `_watch_exit` poll interval
(`_EXIT_POLL_SECONDS = 0.05`, subprocess_backend.py:105); 0.25 is plenty (a
genuinely-alive child still times out and the label is then honest). A
live child never sets `_exit_future`, so the timeout path is the correct
kill-labeling path. Rejected alternative: reconciling the label inside
`_collect_and_build` from `exit_code == 0` — inference after the fact; the
await-first fix implements the docstring's own rule ("reported by its own exit
code instead") at the decision point.

**Fail-first test design** (deterministic, no scheduler dependence):
1. Deferred-delivery pin (the gate): open a real session for a real fast child;
   replace the transport's `_process_exited` bound method with a shim that
   re-schedules the real callback via `loop.call_later(0.05, real, returncode)` —
   the exit-code delivery timing becomes a fact the test owns. Drain stdout to
   EOF, `await session.close()`, assert `result.killed_reason is None` and
   `result.exit_code == 0`. Pre-fix: deterministically red (close labels before
   0.05 s elapses). Post-fix: green whenever `_EXIT_OBSERVE_SECONDS` ≥ the
   deferred delay.
2. Invariant twin (no patching): the same assertions without the shim — 10/10 red
   pre-fix in this environment per my probe, but environment-dependent; keep as
   the documented invariant, gate on (1).
3. After the fix lands, retire the "NOT asserted: result.outcome" comment in
   tests/agents/test_command_adapter_recorder.py:337-345 and assert
   `result.outcome is InvocationOutcome.COMPLETED` — the integration proof then
   pins the whole T3 story including the fate mapping.

## Findings

- **R-W2-001 / HIGH / src/paa/sandbox/subprocess_backend.py:491-498** — close()
  labels `killed_reason="closed"` for an already-exited child (10/10 repro in the
  recorder posture; report claimed ~40% — verified, and worse). Evidence: probe run
  (digest); W2-IMPL-04 §6.1; the committed T3 integration test had to *un-pin*
  `result.outcome` because of it [VERIFIED
  tests/agents/test_command_adapter_recorder.py:337-345]. Recommended fix: the
  bounded exit-observation above + the deferred-delivery fail-first test. Feeds the
  improve wave.
- **R-W2-002 / MEDIUM / src/paa/agents/orchestrator.py:1981-2003** —
  `record_run_dir`/`record_bundle_digest` never journaled on terminal rows (ORCH
  item a). Fix: additive keys as specified above + types.py doc row + fail-first
  lifecycle test. Until then, T3 evidence is adapter-attested only and invisible to
  ledger consumers.
- **R-W2-003 / MEDIUM / src/paa/agents/{internal,acp,command}_adapter.py** — no
  adapter fills `InvocationUsage` (ORCH item b); the typed settle authority is
  production-dormant and the note-parse bridge carries all real traffic. Fix: the
  four-part change list in item (b).
- **R-W2-004 / LOW / src/paa/agents/orchestrator.py:2850-2863** — the sink
  defensively re-bounds the *question* ("a request built directly bypassed [the
  wire parse]") but not `evidence` — the same bypass argument applies
  (`EVIDENCE_MAX_BYTES` is enforced only in GateRequest.parse,
  rpc_contracts.py:289-290). An oversized evidence mapping rides verbatim into the
  operator-facing lineage row. Fix: mirror the question guard for
  `len(canonical_json(request.evidence))` (or the module's own bound constant) +
  a refusal test with no row journalled.
- **R-W2-005 / LOW / src/paa/marketplace/specialist_registry.py:319-328** — the
  fail-closed `is_revoked` catch-arm (unreadable revocation store answers
  `revoked=True`) has no direct test; the garbage-db test exercises only the sweep
  path (`reconcile_staging`), not the verdict. Sketch: build the registry over a
  garbage file, drop the revocations table name into an unreadable state (or
  point the conn at a non-DB file and call `package_trust`), assert the verdict is
  revoked despite the read failure (and the warning logged).
- **R-W2-006 / LOW / src/paa/pipelines/rpc_host.py:2095-2123 + test_rpc_reshaped.py
  TestCrossRestartDedup** — the fail-open half of C3b is pinned at the view level
  (PROPOSED/FAILED/legacy rows don't register) but no host-level test proves a
  cross-restart retry of a previously FAILED call re-executes (rather than, say,
  being served from a stale outcome or refusing). Sketch: journal
  PROPOSED+FAILED for seq 1 with a call id, restart-host, new-seq retry with the
  same id → assert exactly one new dispatch and a new FAILED row.
- **R-W2-007 / INFO / tests/runtime/test_specialist_wiring.py:136,150** — the
  wiring pins read private orchestrator attrs (`_package_trust_boundary`,
  `_subagent_registry`) — the impl report's own out-of-scope note; an accessor
  (or `paa doctor`) is the eventual fix; acceptable for now.
- **R-W2-008 / INFO / src/paa/agents/acp_adapter.py:572-583** — `_text_collector`
  re-joins all kept parts on every frame: O(kept-cap × frames) copying under a
  hostile 10k-frame stream (the flatness pin is len-based, so this is invisible to
  it). Not a correctness bug; a running `kept_len` int would make it O(1).
- **R-W2-009 / INFO / tests/agents/test_acp_transcript_digest.py:356-371** — the
  non-JSON-native fold pins determinism (two identical runs) but not the exact
  marker bytes `{"unserializable_frame": <type>}` recipe; a one-line
  `== _expected_digest`-style pin would lock the fold's vocabulary.
- **R-W2-010 / INFO / test posture** — no test anywhere pins a concurrent
  install-while-consulting at the *dispatch* level (the two-connection test covers
  the registry read path), and the sweep-vs-in-flight-install window is
  boot-scoped by construction — both acceptable v1 bounds, recorded so the improve
  wave knows they are conscious bounds, not oversights.

## Missing-edge-case list (prioritized, ready-to-write sketches)

1. close() race (R-W2-001) — see item (c); the highest-value test in this review.
2. Sink evidence bounds (R-W2-004): `GateRequest(question="q",
   evidence={"blob": "x"* (EVIDENCE_MAX_BYTES+1)})` → `pytest.raises(ValueError)`,
   `_awaiting_rows(...) == []`.
3. Terminal-row record keys (R-W2-002): scripted-adapter lifecycle test asserting
   `payload["record_run_dir"]` / `["record_bundle_digest"]` present-when-set,
   absent-when-None, projection unperturbed.
4. Adapter usage adoption (R-W2-003): the internal typed-authority end-to-end
   (note absent, field set → known settle); one-sided-split honesty; ACP/command
   `unavailable` settles unknown.
5. Revocation-read fail-closed (R-W2-005).
6. Host-level FAILED-row cross-restart retry re-executes (R-W2-006).
7. Cancelled-fate settle: a `CANCELLED` result through the delegation path settles
   unknown and charges the reservation (today only TIMEOUT/no-result are pinned).
8. Sweep with two version dirs under one name (one row-backed, one orphan) —
   partially covered by the real-window test; an explicit both-dirs pin would lock
   the per-version decision independently of the name-level listing.

## What I did NOT verify

- No full-suite run (orchestrator's gate owns it); no ruff/mypy rerun of my own
  (no files of mine to check). The 7-revoke/1-pin C4 reversal counts are
  enumeration-verified, not re-executed (re-running them requires a tree edit,
  which my mandate forbids). The `_process_exited` shim design for test (c) is
  reasoned from the ThreadedChildWatcher delivery path, not yet executed — it is
  written to be implementable by the improve wave as-is. Postgres backend behavior
  untested (no DSN in this sandbox) — same bound the impl reports declared.
