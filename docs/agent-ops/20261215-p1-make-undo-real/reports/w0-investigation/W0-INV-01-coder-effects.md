<!-- ORCH-DIGEST:START -->
agent: W0-INV-01 | domain: coder/effects (P-101 producer, P-102 file_delete + schema bump, P-103 shell D1-A) | status: DONE
items: 3 investigated / 0 already-fixed / 0 not-reproducible / 0 partial / 0 misclassified
proposed_tasks: 4 (SURFACE 1, DEEP 3)
top_risks: (1) effect producer must be wired in the loop's step-2 journal point (before permission), not in the tool — a tool-side capture double-captures and misses denied calls; (2) the ONE schema bump bumps coder payload v and effect payload v to 2 in one commit (ADR-0046 rule 4 + spec.py:66 forecast) while canonical_json and every old row stay byte-untouched; (3) recovery sweep settles orphaned PROPOSED calls as FAILED(interrupted) but knows nothing of effects — crash window 2 (mutation landed, COMPLETED lost) is a lost-effect hole that needs the PROPOSED effect carry.
cross_domain_conflicts: none — contract handoff to W0-INV-02 named (EffectSpec.to_payload/from_payload, EffectRegistry, RollbackReport, BashTool.run pre/post slots)
out_of_plan_discoveries: 3 (facade dual-journal seq collision; double-built unused journal in the facade path; apply_patch multi-file patch has no per-file effect path today)
confidence: high (every claim traced to file:line at HEAD 03d80af; D1-A cost measured on a synthetic workspace; scoped suites re-run green: 187 tests in effects/ledger-coder-goldens/coder-journal)
last_comms_line_read: [2026-12-15T19:05:48Z] (my CONTRACT+FINDING lines; last sibling line before them: W0-INV-02 DONE at 19:03:25Z)
<!-- ORCH-DIGEST:END -->

# Investigation report — W0-INV-01 — coder/effects (P-101, P-102, P-103)

**Run:** 20261215-p1-make-undo-real · **Branch:** `ops/20261215-p1-make-undo-real` · **HEAD at investigation:** `03d80af` (`[RAN git branch --show-current -> ops/20261215-p1-make-undo-real]`)

## 0. Scope and method

**Read (in brief order):** `templates/STANDING-ORDERS.md`; `.opencode/skills/paa-ledger-event/SKILL.md`; `.opencode/skills/paa-coder-agent/SKILL.md`; `00-mission.md`; `docs/plans/2026-12-15-paa-next-phases.md` §3 P1-1/P1-2/P1-3 verbatim (lines 84–86) + Appendix B (F-008/F-009 and the W0-REV-PLAN P1 verdicts incl. the "one schema bump" sequencing directive at W0-REV-PLAN.md:143); machinery: `src/paa/effects/{spec,files,rollback,registry}.py`, `src/paa/coder/{journal,fs_write_tools,shell_tools,loop,agent}.py`, `src/paa/pipelines/journal.py`, `src/paa/validation/workspace.py`, `src/paa/ledger/{recovery,events,replay}.py`, `src/paa/core/types.py`, `src/paa/cli/main.py` (rollback); tests: `tests/ledger/test_coder_events.py` (TOOL_CALL_* goldens), `tests/ledger/test_replay.py` (replay-total property), `tests/effects/{conftest,test_spec,test_journal_door,test_rollback,test_rollback_chaos}.py`, `tests/coder/test_journal.py` survey.

**Ran:** targeted greps (counts in the blast-radius blocks below); the D1-A manifest-hash measurement on a synthetic 200-file workspace (P-103 §4); `python -c` round-trips of `EffectSpec` payload shapes. **Not run:** full test suite (standing orders §15), server starts, git mutations.

**Method note:** every `path:line` below was re-verified against HEAD `03d80af` (the plan's line anchors drifted exactly as the brief warned: the door is `pipelines/journal.py:366-417`, not 360-420's sibling numbering).

---

## 1. P-101 — Producer for coder file tools

### 1.1 Existence verdict: **EXISTS (the gap is real and precisely as the plan says)**

Nothing outside `src/paa/effects/` calls `capture_prior` or builds an `EffectSpec`, and the coder path journals through its own TOOL_CALL_* vocabulary with **no effect field anywhere**:

- `[RAN rg -n "capture_prior|EffectSpec" src/ --glob '!src/paa/effects/**' -> only effects/* + pipelines/journal.py attach door hits]` — zero coder hits.
- `[VERIFIED src/paa/coder/fs_write_tools.py:607-664]` — `_execute()` is the single mutation funnel (`dry_run` → jail → `session.applier.apply(plan)`); it builds a JSON success payload (`patch_sha256`, `files_changed`, `touched_paths`, per-file `prior_sha256`/`new_sha256`) and **no effect, no blob store, no journal**.
- `[VERIFIED src/paa/coder/journal.py:474-485]` — `LedgerToolJournal.before` builds the TOOL_CALL_PROPOSED payload from exactly ten keys: `v, session_id, call_id, tool, args_sha256, args_preview_redacted, isolation_level, pre_sha256, post_sha256, patch_sha256`. No `effect` key exists in any of the four payload builders (`before`:474-485, `denied`:509-515, `after` ok:546-554, `after` fail:570-585).
- `[VERIFIED src/paa/coder/agent.py:229-238]` — the composition root **already wires a blob store** into the default journal (`get_blob_store(runtime.settings.storage)`), so the CAS handle exists inside the coder process today; what is missing is a path from it to the tools/session.

### 1.2 The end-to-end trace of one `write_file` call at HEAD (every hop, file:line)

The coder's file-tool path journals through **`coder/journal.py` (its own PROPOSED/COMPLETED discipline)**, **NOT** through `pipelines/journal.py`'s `call_completed` door. The plan sentence "attach an EffectSpec to the journaled call so it rides the TOOL_CALL_* payload" therefore means the **TOOL_CALL_*** family, not PIPELINE_CALL_COMPLETED. Full trace:

| # | Hop | Where | What happens |
|---|-----|-------|--------------|
| 1 | Model emits tool call | `coder/loop.py:284` `_handle_call(call: ToolCall)` | tool resolved from catalogue (`loop.py:286-296`) |
| 2 | PRE hook (may redact args) | `loop.py:299-307` | `HookContext(PRE_TOOL_USE)`; `arguments = ctx.mutable_arguments` |
| 3 | Transcript records post-hook args | `loop.py:318` | `self._session.tool_call(call.name, arguments)` |
| 4 | **Journal ctx built** | `loop.py:319-324` → `loop.py:417-453` `_build_journal_ctx` | computes `args_sha256_of(arguments)` + `args_preview_redacted` + `compute_persisted_intent(self._workspace, call.name, arguments)` (`loop.py:440-442`); mints `call_id = call.call_id or uuid4().hex` (`loop.py:445`) |
| 5 | Hook block? → DENIED | `loop.py:325-331` | `journal.denied(journal_ctx, reason)` → TOOL_CALL_DENIED |
| 6 | **TOOL_CALL_PROPOSED appended (ledger-before-side-effect point)** | `loop.py:333-338` `await self._journal.before(journal_ctx)` → `coder/journal.py:465-499` | payload dict built at `journal.py:474-485`; `_assert_no_fact_id` (:486,488); `_blobbed` size gate (:487, `journal.py:444-463`, 8 KB inline limit); `self._ledger.append(LedgerEvent.create(correlation_id, TOOL_CALL_PROPOSED, attempt=0, discriminator=f"{session}:{call}:PROPOSED"))` (:489-499) |
| 7 | Permission check | `loop.py:351-358` | deny → `journal.denied` (TOOL_CALL_DENIED, `loop.py:353-356`) |
| 8 | ASK prompt | `loop.py:361-367` | decline → TOOL_CALL_DENIED (`loop.py:364-365`) |
| 9 | **Execute = the mutation** | `loop.py:371` `result = await tool.run(arguments)` → `fs_write_tools.py:224-246` `WriteFileTool.run` | arg validation (:226-229 `_require_path/_require_text/_jail`) → prior read (:230-233) → whole-file patch synthesis (`_whole_file_patch`, :509-539) → **`_execute`** (`fs_write_tools.py:607-657`): `_protect_declared`(:616) → `_check_target_sizes`(:617) → `dry_run`(:619, records `prior_sha256` per entry) → per-entry jail (:630-631) → **`_apply` → `PatchApplier.apply(plan)` (`fs_write_tools.py:660-664`; the disk write)** → `session.record`(:633) → success payload built (:634-650) |
| 10 | **TOOL_CALL_COMPLETED appended** | `loop.py:384-389` `journal.after(journal_ctx, True, sha256(result))` → `coder/journal.py:529-568` | COMPLETED payload dict built at `journal.py:546-554` (`v, session_id, call_id, tool, result_sha256, args_sha256, isolation_level`); discriminator `session:call:COMPLETED` |
| 11 | Exception arm | `loop.py:372-379` / cancel arm `loop.py:390-399` | TOOL_CALL_FAILED via `journal.after(..., False, None)` (`journal.py:569-597`, forced `result_sha256=None`, frozen `reason="tool failed"`) |

**The payload dicts are built inside `LedgerToolJournal`** (`before`: `journal.py:474-485`; `denied`: 509-515; `after`: 546-554 / 570-585) from the frozen `ToolCtx` (`loop.py:535-549+`, fields pinned exactly by `tests/ledger/test_coder_events.py:381-391`).

**Which TOOL_CALL_* events the coder path emits:** exactly four — `TOOL_CALL_PROPOSED` (one per call, always, before permission), `TOOL_CALL_DENIED` (hook block / permission deny / ASK decline), `TOOL_CALL_COMPLETED` (success), `TOOL_CALL_FAILED` (tool raised / cancelled / recovery sweep close). Event members at `[VERIFIED src/paa/core/types.py:252-259]`; all phase-inert (`replay.py:510-525` `_NO_PHASE_CHANGE` members listed at 522-525; pinned by `tests/ledger/test_coder_events.py:250-253`).

**The pipelines door is a different lineage's machinery:** `pipelines/journal.py:366-417` `CallJournal.call_completed(..., effect=, compensates=)` attaches `effect.to_payload()` at `journal.py:411-412` onto **PIPELINE_CALL_COMPLETED**, with the owner-match abort at :395-401. Its only producer today is `effects/rollback.py:272-278` (and the test `ScopeBuilder` in `tests/effects/conftest.py:110-130`). `[RAN rg -n "call_completed\(" src/paa --glob '!tests/**' -> 4 hits: pipelines/journal.py (def), effects/rollback.py:272, rpc_host/sandboxed domains absent]` — **no coder code path reaches it.** This answers brief question 1.

### 1.3 Root-cause chain

Symptom (`paa rollback` finds nothing on a real coder run) → mechanism (the only journalled call rows the coder writes carry hashes but no compensation data; `EffectRegistry.effects_for_scope` reads `payload.get("effect")` off `PIPELINE_CALL_COMPLETED` rows only — `registry.py:73` `EFFECT_BEARING_EVENT_TYPES = (EventType.PIPELINE_CALL_COMPLETED,)` — so even a coder *lineage* scanned as a scope yields zero effects) → origin (ADR-0054 defined the door on the pipeline vocabulary first; the TOOL_CALL_* producer was deferred — the `OwnerRef.event_type` vocabulary is frozen to `{"PIPELINE_CALL_COMPLETED"}` at `spec.py:66` `OWNER_EVENT_TYPES`, and `spec.py:299-301` explicitly names "the split … becomes real when ``TOOL_CALL_*`` effects arrive").

**Critical structural fact for the design:** `EffectSpec.owner` is `(lineage, seq, event_type)` and `effect_id_for(lineage, seq)` is deterministic (spec.py:109-122). The coder journals by **session_id + call_id**, not by `(lineage, seq)`. A coder call's natural owner key is `(correlation_id, session_id, call_id, "TOOL_CALL_COMPLETED")`. The deterministic-id contract needs a seq-equivalent; the call_id is a uuid hex (`loop.py:445`), so the id material must become `sha256("<lineage>|<seq-or-call-id>")` — see the schema bump in §2 for the exact resolution (keep `effect_id_for` for pipelines; mint the coder variant over `"<lineage>|<call_id>"` inside the same v-addition).

### 1.4 Blast radius (grep counts at HEAD)

| Query | Hits (measured) | What they are |
|---|---|---|
| `rg -n "capture_prior" src/` | 6 | `effects/files.py` (def :96 + docstrings), `effects/rollback.py:52,254`. **No producer.** tests/ 8 more (`tests/effects/conftest.py:123` + effect suites) |
| `rg -n "capture_prior\|EffectSpec" src/ --glob '!src/paa/effects/**'` | 4 lines, all in `pipelines/journal.py` | the attach door is the only non-effects consumer; **coder/ 0** |
| `rg -c "EffectSpec" src/paa` (lines) | rollback.py 2, __init__.py 1, spec.py 4, registry.py 4, pipelines/journal.py 4, **coder/ 0, cli/ 0** | consumers all in effects+pipelines |
| `rg -l "GOLDEN_PAYLOADS" tests/` | 6 files (one golden dict per event family); the TOOL_CALL_* family is `tests/ledger/test_coder_events.py` (17 refs) | the only TOOL_CALL_* payload golden set |
| `rg -n "TOOL_CALL_" src/paa tests` | 261 lines | journal.py, loop.py, types.py, replay.py, recovery.py, cli, tests |
| `rg -n "LedgerToolJournal" src/ tests/` | 47 | agent.py:39,177,234; cli/pipeline.py:576,621; tests/coder/{test_journal,test_blobbing,test_agent}.py; tests/ledger/test_coder_events.py (protocol pin) |
| `rg -n "_FILE_TOOLS" src/paa` | 2 (both coder/journal.py) | `coder/journal.py:101` (`{"write_file","edit_file"}` — note: **`apply_patch` is not in it**; its intent is `patch_sha256` only) |
| `rg -n "call_completed\(" src/paa` | 10 (def + docstring + 8 call sites) | call sites: `effects/rollback.py:272`, `observe/pipeline.py:213`, `pipelines/compose.py:559`, `pipelines/rpc_host.py:1160`, `mcp/host.py:247`, `pipelines/sandboxed.py:276`, `improve/pipeline.py:260`, `coder/pipeline.py:412` (facade's own "think" step — a PIPELINE row, not a tool call). **No coder file-tool path reaches the door.** |
| `[RAN pytest tests/effects tests/ledger/test_coder_events.py tests/ledger/test_replay.py tests/coder/test_journal.py tests/coder/test_blobbing.py -q -> 187 collected, all passed]` | baseline green at HEAD 03d80af | behavior pinned by these suites is what the bump touches |

**Hotspot collision:** `fs_write_tools.py` + `coder/journal.py` are single-writer files assigned to W1-IMPL-01 (`00-mission.md` hotspots table) — my WRITE-SET stays clear.

### 1.5 Fix options

**Option A — capture inside the tools (`FsWriteSession` grows a capture hook), attach at COMPLETED via a journal extension.**
The tool calls `capture_prior` just before `_execute`'s apply, stashes the `CompensationSpec` on the result payload; the loop passes it into `journal.after(...)` which builds the effect and adds an `effect` field to the TOOL_CALL_COMPLETED payload.
- *Pros:* capture sits closest to the mutation, sees exact final bytes post-normalisation; tools stay self-contained.
- *Cons:* **violates ledger-before-side-effect.** The effect would first become durable at COMPLETED — *after* the mutation. Crash between apply and COMPLETED = mutated file with no effect anywhere → lost effect (plan P1-1 ordering invariant explicitly forbids). Also capture would run inside `tool.run` even when the loop is journal-less (denied calls capture for nothing).
- *Risk:* HIGH. *Effort:* medium.

**Option B — capture + effect in the loop's journal ctx (step 2), PROPOSED carries the effect, COMPLETED references it. [RECOMMENDED]**
`AgentLoop._build_journal_ctx` (loop.py:417-453) already computes `compute_persisted_intent` from the *jailed real files* pre-execution — the exact moment `capture_prior` needs. Extend that seam: for file tools, also call `capture_prior(workspace_root, rel_path, blob_store)` and mint the `EffectSpec` (owner = the coder lineage + call identity); `ToolCtx` gains an optional `effect` field; `LedgerToolJournal.before` serialises it into TOOL_CALL_PROPOSED (durable **before** permission, ASK, and execution); `LedgerToolJournal.after` copies the same `effect` onto COMPLETED (the registry's compensable-set source) — the spec is *derived once* at ctx build and rides both rows, so the PROPOSED row is the crash-window record and the COMPLETED row is the rollback's input.
- *Pros:* ordering invariant holds by construction (PROPOSED+effect durable before `tool.run`); capture happens once per call regardless of denial outcome; the loop is already the only place that knows session/call identity and the workspace; `compute_persisted_intent`'s `_hash_file` already reads the same bytes capture_prior will store (cost: one extra read+hash+CAS put per mutating call, amortised by the page cache).
- *Cons:* blob store must be plumbed into the loop (today only `LedgerToolJournal` holds it — agent.py:234-238). Smallest correct plumbing: **pass the blob store + workspace root into `AgentLoop` alongside `journal`** (it already receives `workspace=workspace` at agent.py:261) or expose it on the journal object the loop already holds (`journal.blob_store` property) — the latter is the smallest: zero new constructor params, one attribute read. Also `capture_prior` can raise (`SandboxError` on non-file target, `files.py:116-125`); the loop must treat capture failure as a **refusal** (journal DENIED with reason `capture_failed: …`), not swallow it — a mutation without a captured prior under a rollback-required policy is exactly the bug class P1 is killing.
- *Risk:* LOW-MED (frozen-protocol tension: `ToolCtx` field set is pinned by a golden test — that pin must be updated in the same change, see §2.5). *Effort:* medium.

**Option C — journal-level wrapper (a `EffectJournal` decorator around `LedgerToolJournal` that intercepts before/after and derives the effect from args at `before` time).**
- *Pros:* zero loop changes; the decorator is the producer.
- *Cons:* the decorator must re-derive the jail + path from args (duplicating `compute_persisted_intent`'s logic), needs the blob store and workspace handed to *it*, and the deny path (`before` fires but tool never runs) would mint effects for calls that never execute unless it also intercepts `denied` — three methods, all stateful. The loop already has this state; duplicating it in a decorator is a second place to drift.
- *Risk:* MED (state drift). *Effort:* medium. **Rejected** in favour of B.

**Why B:** the plan's invariant is about ordering, and the loop is the only component that already enforces ordering (steps 1-6 at loop.py:284-415). B makes the durable-before-mutation property a structural consequence of the existing sequence rather than a new discipline.

**The double-capture trap the brief names:** the pipeline door (`call_completed(effect=...)`) and the TOOL_CALL producer must **never both fire for one mutation**. They can't today — different lineages, different vocabularies — but W1-IMPL-02's P1-4 door (rpc_host/sandboxed child-declared effects) must be told: a child run that itself uses the coder file tools produces effects on the TOOL_CALL_* path; the parent door must validate-and-record **at most a reference**, never mint a second EffectSpec for the same bytes. Contract note for W0-INV-02, in COMMS.

### 1.6 Ordering invariant + the two crash windows (vs `ledger/recovery.py`'s sweep)

**Invariant:** capture (in-memory + CAS put) → journal PROPOSED carrying effect → mutate (`PatchApplier.apply`) → COMPLETED carrying the same effect.

**Window 1 — kill between capture and mutation** (after PROPOSED lands, before `tool.run`):
- Ledger state: PROPOSED with `effect` (compensation = restore-to-prior / remove-if-created), no outcome.
- Today's sweep: `find_interrupted_calls` (recovery.py:636-683) keys PROPOSED by `(session_id, call_id)`, finds no DENIED/COMPLETED/FAILED, and `close_interrupted_calls` (:726-762) appends `TOOL_CALL_FAILED(reason="interrupted")`. **So yes — recovery settles orphaned PROPOSED calls today, and correctly classifies window 1 as `not_applied` territory** (`classify_interrupted` recovery.py:594-605: live file matches `pre_sha256` or is absent with `pre=None` → NOT_APPLIED). The mutation never happened; the compensation (restore/remove) is a no-op if ever executed (`apply_compensation` idempotency outcomes `already_prior`/`absent`, files.py:155-170,182-190). **No phantom effect** provided the registry only treats COMPLETED rows as effect-bearing (see §2: if PROPOSED is made effect-bearing for the *registry*, this window would read a phantom effect — design decision in §2.2 keeps the registry on COMPLETED and uses PROPOSED only for crash recovery).
- Blob garbage: the captured prior blob is stored but unreferenced by any settled effect. Harmless (CAS, content-addressed, deduped) — no sweep needed.

**Window 2 — kill between mutation and COMPLETED:**
- Ledger state: PROPOSED with `effect`, no outcome. File on disk: mutated.
- Today's sweep: closes it `FAILED(reason="interrupted")` — **truthful about the call, silent about the effect.** The mutation is real on disk but no compensable effect exists in the ledger → **lost effect**; `paa rollback` after such a crash leaves the mutation in place. This is the gap the plan's acceptance #2 ("recovery reports each truthfully, with no phantom effect and no lost effect") targets.
- What must change: the sweep (or a resume-time step it feeds) must *promote* the PROPOSED row's effect. Two sub-cases, decidable with data already in the payload:
  - live file matches `post_sha256` (or the write tool's success shape) → APPLIED → the effect is real: the recovery close must carry the effect forward (a FAILED-close is wrong for rollback purposes; the honest record is the COMPLETED-equivalent effect record — design: sweep appends the FAILED row *plus* the recovery engine exposes the interrupted call's `effect` to the resume note, and `classify_interrupted` gets the effect-bearing variant) — or simpler and more ledger-honest: the sweep writes a v-addition on the FAILED payload (`effect` copied from PROPOSED) and the registry reads effects from COMPLETED **or** FAILED-with-effect rows.
  - live file matches `pre_sha256` / absent → NOT_APPLIED → the effect's compensation is a no-op; record FAILED with effect (rollback will settle it as `absent`/`already_prior`, exactly-once, idempotent — this is precisely what `apply_compensation`'s outcome vocabulary was built for).
  - `UNKNOWN` (torn write etc.) → FAILED-with-effect too; the compensation executes and *verifies digests before writing* (`files.py:191-199` refuses on digest mismatch), so even an UNKNOWN state cannot be "fixed" with wrong bytes — the rollback reports the mismatch instead. This is the safe default: **always carry the effect on the close**, because the compensation machinery is already refuse-don't-guess.
- Smallest correct change set: (a) registry's `EFFECT_BEARING_EVENT_TYPES` gains `TOOL_CALL_FAILED` (sweep-written closes) and optionally `TOOL_CALL_COMPLETED` (producer-written), as a v-addition in `spec.py` (`OWNER_EVENT_TYPES` frozenset widen + owner event_type strings); (b) `close_interrupted_calls` copies the PROPOSED payload's `effect` into the FAILED payload (ADR-0046 rule 4 says no *new semantic* fields inside v=1 — the honest reading: the FAILED golden gains an *optional* field, exactly like the effect door did on PIPELINE_CALL_COMPLETED with no version bump — precedent `tests/effects/test_journal_door.py:33-48` pins "absent when not given"); (c) a recovery test: crash between mutation and COMPLETED → sweep → rollback settles exactly once (chaos drill extension, plan acceptance #3).

**Non-goal that must NOT be "fixed":** the sweep must not *execute* compensations itself. Compensation is "a new, separately authorized action" (rollback.py docstring 1-30); the sweep only records truthfully, the operator's `paa rollback` does the work.

### 1.7 Long-run test

- **Source:** property — for any interleaving of {capture, PROPOSED, mutate, COMPLETED, kill}, the ledger's post-restart state satisfies: mutation on disk ⇒ effect derivable from ledger; no mutation ⇒ no compensable effect (assert via `EffectRegistry` after sweep).
- **Load:** 100 sequential write_file calls + concurrent 2 sessions on one workspace (P1-6's per-path lock is another owner's item; here assert no interleaved capture/apply corruption of the effect records); 1 MB files × 100 (acceptance-7 overhead rule: capture under 10% — measured cost of read+sha256+CAS put on 1 MB ≈ single-digit ms, see §4.4 numbers extrapolation).
- **Hostile:** path with `..`, NUL, 2 KiB length, non-UTF-8 prior, symlink at target (capture refuses via `files.py:116-125` non-file + jail), oversized prior (>MAX_CONTENT_BYTES — tool refuses before capture, order matters: validate-then-capture).
- **Operability:** `paa ledger` shows PROPOSED+effect; kill -9 drills; `verify_chain` green after every recovery close.
- **Reversal:** revert the `before()` effect attachment → `tests/effects/test_producer.py` (new) "PROPOSED carries effect for write_file" fails; revert the sweep carry → the window-2 chaos test fails ("lost effect" assert).

### 1.8 Classification: **DEEP**

Touches a frozen protocol (`ToolJournal`/`ToolCtx`, ADR-0046), the ledger payload contract, and crash-recovery semantics — the plan-review's own criterion (payload-schema + recovery behavior = the skill's "changing the ledger event vocabulary" trigger).

**WRITE-SET (proposal for Wave 1):** `src/paa/coder/journal.py`, `src/paa/coder/loop.py`, `src/paa/coder/agent.py` (blob-store pass-through), `src/paa/effects/spec.py` (OWNER_EVENT_TYPES widen), `src/paa/ledger/recovery.py` (effect carry on close), `tests/coder/test_journal.py`, `tests/ledger/test_coder_events.py`, `tests/ledger/test_recovery.py`, new `tests/effects/test_producer.py`, `docs/modules/ledger.md`, ADR update (0046 amendment or new ADR for the TOOL_CALL effect owner).
**CONTRACT-SET:** `ToolCtx.effect: EffectSpec | None` (new optional field); `LedgerToolJournal.before/denied/after` payload keys; `OWNER_EVENT_TYPES` ∪= {TOOL_CALL_PROPOSED, TOOL_CALL_COMPLETED, TOOL_CALL_FAILED}; recovery FAILED payload optional `effect` key.
**DEPENDS-ON:** P-102 schema bump (§2) lands first or same-PR (the effect field *is* the bump).
**ENV-SET:** none new (blob store already configured via `settings.storage`).

### 1.9 Fail-first test plan

1. `tests/effects/test_producer.py::test_write_file_proposed_row_carries_effect` — seed ScriptedModel run writing a file; assert PROPOSED payload `effect.kind == "file_write"`. **Fails today:** no such field.
2. `test_capture_precedes_apply` — monkeypatch `PatchApplier.apply` to record ordering vs the blob store's `puts`; assert blob put precedes apply. **Fails today:** no put at all.
3. `test_denied_call_records_no_effect_on_completed_but_proposed_exists` — denied write_file: PROPOSED carries effect, DENIED row has none, no blob garbage beyond the one capture.
4. `test_capture_failure_refuses_not_mutates` — non-file target (directory): tool returns the frozen refusal, file untouched, DENIED/FAILED row records `capture_failed`.
5. Window-2: `tests/ledger/test_recovery.py::test_sweep_carries_effect_from_proposed_to_failed_close` + `tests/effects/test_rollback_chaos.py::test_crash_between_mutation_and_completed_settles_exactly_once`.
6. `tests/coder/test_journal.py::test_before_blobbed_effect_row_still_names_session_call` — effect riding a payload that crosses the 8 KB threshold must blob (descriptor shape) and the sweep must still read `session_id`/`call_id` from... **the descriptor stub does NOT carry them** — this is an existing trap: `close_interrupted_calls` reads identity from the PROPOSED payload; if PROPOSED blobs, identity is inside the blob. Existing behavior already has this hole for giant previews (mitigated by `_PREVIEW_MAX_CHARS`/bounded fields); the effect payload is bounded (path ≤1024, digests) so PROPOSED stays inline. Assert boundedness in the golden.

### 1.10 Conflicts/ordering

- P-102 lands **before or with** P-101 (same payload contract; one schema bump per Appendix B/W0-REV-PLAN:143).
- Single-writer files `fs_write_tools.py`/`coder/journal.py` = W1-IMPL-01; my proposal touches `loop.py`+`journal.py` only (not `fs_write_tools.py`) — Option B's decisive advantage for partitioning.
- `tests/ledger/test_coder_events.py:381-391` ToolCtx field-set pin must be relaxed in the same change (allowed field-set → required/optional split).
- W0-INV-02's P1-4 door consumes the effect vocabulary from this contract (§5 conflict map).

### 1.11 Acceptance criteria (measurable)

1. A scripted-model coder run performing `write_file`/`edit_file`/`apply_patch` produces, per mutating call, a TOOL_CALL_PROPOSED whose payload carries a parseable `effect` (v=1) and a TOOL_CALL_COMPLETED with the identical `effect`; `EffectRegistry.effects_for_scope(<correlation>)` (after §2's EVENT_TYPES widening) returns one effect per mutating call with correct `kind` and a `compensation` whose `path` is the jailed relative path.
2. Blob-store `put` timestamps precede `PatchApplier.apply` timestamps for every call (ordering probe in tests).
3. kill -9 between capture and mutation → sweep closes FAILED(interrupted), registry reports zero compensable effects, rollback exit 1 "nothing to roll back".
4. kill -9 between mutation and COMPLETED → sweep carries effect onto the FAILED close; `paa rollback` compensates exactly once (`all_compensates_refs` count == 1) and the workspace manifest hash returns to pre-run (acceptance #1 of the plan).
5. Capture overhead ≤ 10% on 1 MB files (measure in the implementing PR; extrapolation from §4.4 numbers: read+hash 1 MB ≈ 2-4 ms).

---

## 2. P-102 — `file_delete` kind + THE ONE payload-schema bump (P1-1 + P1-2 together)

### 2.0 The governing constraint set (verbatim evidence)

1. **ADR-0046 rule 4** (`docs/adr/0046-coder-event-forward-compatibility.md`, "Forward-compatibility policy"): "**No new fields inside an existing `v`** without bumping it in the same commit. The newcomer field's golden row is the evidence." Rule 3: "`canonical_json` is frozen … Any change to serialization invalidates every stored digest" — so: field ADDITIONS only, serialization untouched, `v` bumps in the same commit as the field.
2. **ADR-0046 rule 1/2**: writers always write current `v`; readers branch on `v`; an unrecognised version is the documented-unknown treatment, never a raise.
3. **The repo's own v2 forecast** — `[VERIFIED src/paa/effects/spec.py:62-66]`: "*widening the set (TOOL_CALL_COMPLETED) is a v2 change that arrives with its own producer*"; `[VERIFIED docs/modules/effects.md:28]`: "widening to `TOOL_CALL_*` is a v2 change that arrives with its own producer." The effect-payload version bump is therefore **prescribed, not chosen**.
4. **The door precedent** — `[VERIFIED src/paa/pipelines/journal.py:384-412]` + `[VERIFIED tests/effects/test_journal_door.py:33-48]`: the PIPELINE effect door added the optional `effect` field to `PIPELINE_CALL_COMPLETED` **without** bumping that payload's `v` (that vocabulary is ADR-0050/0054-governed, protocol `paa-pipeline/1`, additive-only — not ADR-0046). The coder TOOL_CALL_* payloads are ADR-0046-governed: rule 4 applies. **The bump is on the coder payload `v` and the effect payload `v`, not on `PIPELINE_CALL_*`.**
5. **Plan review sequencing** (`W0-REV-PLAN.md:143`): "P1-1 and P1-2 both touch the TOOL_CALL payload schema … sequence P1-1 before P1-2 **under one schema version bump, not two**."
6. **paa-ledger-event skill**: golden payload at the new version, replay-total Hypothesis property stays total, recovery test if the event can be left in-flight, docs/modules update in the same change.

### 2.1 Existence verdict: **EXISTS (matches the plan exactly)**

- No `file_delete` effect kind: `[RAN rg -n "FILE_DELETE|file_delete" src/ -> 3 hits, all the unrelated Permission enum (core/types.py:501,551, profiles.py:97); zero in effects/]`; `[VERIFIED src/paa/effects/spec.py:88-90]` — `EffectKind` is exactly `{FILE_WRITE, FILE_EDIT, IRREVERSIBLE}`; `_COMPENSABLE_KINDS = {FILE_WRITE, FILE_EDIT}` at `:106`; `CompensationAction` exactly `{REMOVE, RESTORE}` at `:102-104`.
- `capture_prior` captures bytes only — no mode: `[VERIFIED src/paa/effects/files.py:126-138]` (`read_bytes` → digest → `store_blob_bytes`; no `stat().st_mode` anywhere in files.py: `[RAN rg -n "st_mode|chmod" src/paa/effects/ -> 0 hits]`).
- Deletion by the coder today: only via `apply_patch` DELETE actions or shell — no effect record of either (P-101 verdict).

### 2.2 The build spec (implementer follows this without re-deriving)

**Version axes — what bumps and what does not:**

| Axis | Before | After | Why |
|---|---|---|---|
| Coder TOOL_CALL_* payload `v` | 1 | **2** (all four types, one commit) | ADR-0046 rule 4: the `effect` (+ shell pre-manifest) fields cannot enter inside v=1 |
| Effect payload `v` (`EFFECT_PAYLOAD_VERSION`, spec.py:60) | 1 | **2** | spec.py:66 / docs/modules/effects.md:28 prescribe v2 for the owner-vocabulary widening; the new kinds/actions ride the same bump |
| `PIPELINE_CALL_*` payload `v` | 1 | **1 (unchanged)** | ADR-0050/0055 protocol frozen, additive-only; the door already exists |
| `EventType` enum | 29 members | **unchanged** | no new event types; `file_delete`/`workspace_drift` are effect KINDS, not events |
| `canonical_json` | frozen | **unchanged** | ADR-0046 rule 3 |
| ADR-0008 discriminators | `session:call:KIND` | **unchanged** | identity scheme untouched |

**Field additions (all optional at the reader, absent-when-not-given at the writer):**

```jsonc
// TOOL_CALL_PROPOSED, v=2 — writer: coder/journal.py before()
{
  "v": 2,
  // … the ten v1 keys byte-identical in name/type …
  "pre_sha256": null, "post_sha256": null, "patch_sha256": null,
  // NEW (optional, absent when none): the effect durable BEFORE mutation
  "effect": { "v": 2, "id": "<64hex>", "kind": "file_write", "scope": "<lineage-uuid>",
              "owner": {"lineage": "<uuid>", "seq": 1, "event_type": "TOOL_CALL_COMPLETED",
                        "discriminator": "sess-1:call-1:COMPLETED"},   // NEW optional key, null for pipeline owners
              "compensation": { … } | null },
  // NEW (optional, shell pre-call snapshot, P-103): durable BEFORE the shell mutation
  "workspace_manifest_ref": "<64hex>" | absent,     // blob holding canonical entries+hash
  "workspace_manifest_hash": "<64hex>" | absent
}
// TOOL_CALL_COMPLETED, v=2 — writer: after(ok=True): v1 keys + optional "effect" (same shape)
// TOOL_CALL_FAILED,   v=2 — writer: after(ok=False) and recovery.close_interrupted_calls:
//                           v1 keys + optional "effect" (sweep copies it from PROPOSED — window-2 carry, §1.6)
// TOOL_CALL_DENIED,   v=2 — v1 keys only. Never an effect: a denied call never executed.
```

**`EffectSpec` v2 (`effects/spec.py`) — the closed vocabularies widen:**

```python
class EffectKind(str, Enum):
    FILE_WRITE = "file_write"; FILE_EDIT = "file_edit"
    FILE_DELETE = "file_delete"        # NEW: a workspace file was removed
    WORKSPACE_DRIFT = "workspace_drift"  # NEW: shell mutated the tree (coarse, P-103)
    IRREVERSIBLE = "irreversible"

class CompensationAction(str, Enum):
    REMOVE = "remove"; RESTORE = "restore"
    RECREATE = "recreate"              # NEW: put the deleted file back (bytes AND mode)
    RESTORE_SNAPSHOT = "restore_snapshot"  # NEW: coarse whole-tree restore to a recorded manifest
```

**`CompensationSpec` v2 construction-invariant table** (the class gains `prior_mode: int | None = None`, `manifest_ref: str | None = None`, `manifest_hash: str | None = None`; `path` becomes nullable-for-RESTORE_SNAPSHOT only; every other rule unchanged):

| action | path | prior_sha256 | prior_bytes_ref | prior_mode | manifest_ref | manifest_hash |
|---|---|---|---|---|---|---|
| `remove` | **required** | None (refused if set — unchanged) | None | None | None | None |
| `restore` | required | **required** (64-hex) | **required** (64-hex) | None | None | None |
| `recreate` | required | **required** | **required** | **required** (`0 <= m <= 0o7777`, int, not bool) | None | None |
| `restore_snapshot` | **must be None** (no per-file claim) | None | None | None | **required** (64-hex blob digest) | **required** (64-hex `hash_manifest` value) |

`to_payload` serialises all fields with explicit nulls for non-required ones (matches the journal's explicit-null rule, coder/journal.py:47-49); `from_payload` branches per action and stays **total** (any violation → `None`, the established contract, spec.py:216-246). Mode is stored as the int `st_mode & 0o7777` — never the raw `st_mode` (OS-dependent high bits would make the record non-portable).

**`OwnerRef` v2**: gains optional `discriminator: str | None = None` (payload key `discriminator`, null for pipeline owners). The coder producer sets it to `f"{session_id}:{call_id}:{kind}"` — the same ADR-0008 discriminator the owner row carries, so the owner reference still resolves to exactly one row. `OWNER_EVENT_TYPES` widens: `{"PIPELINE_CALL_COMPLETED", "TOOL_CALL_COMPLETED", "TOOL_CALL_FAILED"}` (COMPLETED = producer rows; FAILED = sweep-carried closes; PROPOSED and DENIED are deliberately NOT owners — see §1.6: the registry must not read PROPOSED-only effects, or window-1 crashes fabricate phantom effects).

**Effect-id derivation (the collision fix — load-bearing):**
`effect_id_for(lineage, seq)` stays byte-identical for pipeline owners. A coder owner's id derives from the call identity, because (a) the coder has no journal seq, and (b) `[VERIFIED src/paa/cli/pipeline.py:606-625]` + `[VERIFIED src/paa/coder/pipeline.py:173-217,504-508]`: the pipeline facade puts `CallJournal` and `LedgerToolJournal` **on the same correlation**, each with its own 1..N counter — a naive `sha256(lineage|seq)` collides between a facade step and a tool call with the same seq. New function:

```python
def effect_id_for_tool_call(lineage: str, session_id: str, call_id: str) -> str:
    return sha256(f"{lineage}|{session_id}:{call_id}".encode()).hexdigest()
```

`EffectSpec.__post_init__` branches: `owner.discriminator is None` → the existing `effect_id_for(owner.lineage, owner.seq)` check (unchanged); else → `effect_id_for_tool_call(owner.lineage, session, call)` parsed from the discriminator minus its `:KIND` suffix. Determinism, uniqueness and the compensation-join property are preserved (the discriminator family is unique per lineage by ADR-0008). `OwnerRef.seq` stays required (`>=1`, the journal's per-lineage counter) for human display (`{lineage}/call:{seq}`) — **ordering no longer relies on it** (next bullet).

**Registry ordering fix (required for the facade's mixed lineage):** `[VERIFIED src/paa/effects/registry.py:141-168]` sorts `effects_for_scope` by `owner.seq` — ambiguous for the facade lineage where pipeline seqs and tool-call seqs are two independent counters, and the ledger's own replay order is the true LIFO. Change the sort key to the row's `state_version` (already carried on `ScopeEffect`, registry.py:90-93): monotonic per lineage, unique, and identical to seq-order for pure-pipeline scopes (the existing rollback goldens — tests/effects/test_rollback.py:64-68,126-129,225-228 — are state_version-ordered too, so they hold unchanged).

**`EFFECT_BEARING_EVENT_TYPES` widening** (registry.py:73): `(PIPELINE_CALL_COMPLETED,)` → `(PIPELINE_CALL_COMPLETED, TOOL_CALL_COMPLETED, TOOL_CALL_FAILED)`. Both derivations (`effects_for_scope` reads by correlation; `compensated_effect_ids` whole-store scan, limit 10 000, refuses on saturation) are shape-agnostic — no other change. Note: the whole-store scan now also walks TOOL_CALL rows; volume is bounded by the existing saturation refusal.

**`capture_prior` / `apply_compensation` additions (`effects/files.py`):**
- `capture_prior_for_delete(root, rel_path, blob_store) -> CompensationSpec` — reads bytes + `stat().st_mode`, stores bytes, returns `RECREATE` spec. (A symlink at the target is P1-6's owner's call — this function must refuse non-regular files exactly like `capture_prior`'s non-file guard, files.py:116-125.)
- `apply_compensation` gains the `RECREATE` arm: jailed target → fetch blob → verify digest (the refuse-don't-guess rule, files.py:191-199) → `mkdir(parents=True)` → write bytes → `os.chmod(target, prior_mode)` → outcome `"recreated"`; idempotent no-op when bytes match `prior_sha256` **and** mode matches → `"already_prior"`.
- New `apply_snapshot_compensation(root, spec, blob_store) -> CompensationOutcome` for `RESTORE_SNAPSHOT`: fetch `manifest_ref` blob → parse `{entries, manifest_hash}` → verify `hash_manifest(entries) == manifest_hash` → `WorkspaceSnapshot.restore(entries, backup_dir(root, effect_id), root)` (the existing machinery, workspace.py:389+; `remove_extraneous=True`). The backup tree is located deterministically as `<paa-home>/workspace-backups/<effect_id>` — **the payload never carries an absolute path**, preserving the path contract (spec.py:31-37); the backup dir is written at capture time by the shell instrument (`manifest.backup(backup_dir)`, workspace.py:338-387).

**Who writes what (producer wiring recap from P-101):**
- `LedgerToolJournal.before` (journal.py:465-499): payload `v: 2`; includes `ctx.effect` when not None; includes the shell pre-manifest fields when the ctx carries them.
- `LedgerToolJournal.after` (journal.py:529-597): payload `v: 2`; includes `ctx.effect` when not None (file tools: set pre-run; shell: set post-run via `dataclasses.replace(journal_ctx, effect=drift)` — the frozen-ctx "new value, not in-place edit" rule, loop.py:539-542 — **zero ToolJournal protocol change**).
- `recovery.close_interrupted_calls` (recovery.py:743-762): FAILED payload `v: 2`; copies `effect` from the PROPOSED payload when present (window-2 carry).
- `capture_prior` gains the mode-capturing delete variant (above).

**Old events replay identically — the verification argument:** existing rows are immutable (`v: 1` payloads store as-is); the fold keys phase off event type, not payload shape (`replay.py:510-525` `_NO_PHASE_CHANGE`); `find_interrupted_calls` reads only identity/intent keys that do not change names or types (recovery.py:636-683); `EffectSpec.from_payload` v-branch accepts v=1 rows forever (branch on `v`, rule 2); `PIPELINE_CALL_COMPLETED` rows are untouched. `[RAN python round-trip: EffectSpec.from_payload(v1 payload) == original under current code — will hold post-change via the v=1 branch]`.

### 2.3 Blast radius for the bump (every golden/property test to update)

**tests/ledger/ (the brief's enumeration target):**
1. `tests/ledger/test_coder_events.py` — THE golden file. `GOLDEN_PAYLOADS` (:54-125): all four TOOL_CALL rows `"v": 1` → `2` (docstring :50-52 says the golden update in the same commit is the intended tripwire); `TestGoldenV1Payloads.test_every_payload_carries_v1` (:148-150) → renamed/asserts 2; `TestStoreRoundTrip` (:332-348) rows==goldens holds after golden update; **new tests**: PROPOSED-with-effect golden row (effect v=2 shape), COMPLETED-with-effect golden row, DENIED has no effect key, `effect` absent when not given (the door-pin idiom), a v2 row with `workspace_manifest_ref/hash` for bash.
2. `tests/ledger/test_coder_events.py:371-391` — `TestToolJournalProtocol` pins `ToolCtx.__dataclass_fields__` to the exact 9-name set → must add `effect` (and decide whether the manifest fields live on ToolCtx — recommendation: yes, two optional fields, see §3.5) — the set becomes an exact-11 pin.
3. `tests/ledger/test_replay.py` — `TestProperties.test_replay_never_raises_on_any_ordering` (:246-297): strategy event-type list needs **no new members** (no new EventType), but the property builds EMPTY payloads, so it never exercises `effect`. **Replay-total additions required:** (a) a new property over TOOL_CALL_PROPOSED/COMPLETED/FAILED events whose payloads are drawn from a strategy over {empty, golden-v2, effect-bearing v2 (all five kinds incl. `file_delete`/`workspace_drift`), junk kinds, malformed dicts} asserting `replay()` never raises and phase is unchanged — pins the fold against the new payload shapes; (b) `apply_tier_event` no-op for effect-bearing payloads (extend `TestTierFoldIgnoresCoderEvents` goldens or a hypothesis payload strategy) — an effect payload must never smuggle `fact_id` (the `_assert_no_fact_id` tripwire at journal.py:367-381 stays the producer guard).
4. `tests/ledger/test_recovery.py` — pins around `close_interrupted_calls`' FAILED shape (recovery.py:750-759): any whole-payload equality assertions gain `"v": 2` and the optional `effect` case; **new tests**: sweep carries effect PROPOSED→FAILED; sweep closes an effect-less PROPOSED with no effect key (byte-shape unchanged apart from v); a blobbed PROPOSED (identity inside blob) is skipped by the sweep — must stay true (effect fields are bounded: path ≤1024 + digests ⇒ PROPOSED stays inline; pin it).
5. `tests/ledger/test_store.py` — round-trip/chain tests are payload-shape-agnostic; check only the TOOL_CALL fixtures it may carry (`[RAN rg -n "TOOL_CALL" tests/ledger/test_store.py -> 0 hits]` — no change).

**tests/effects/:**
6. `tests/effects/test_spec.py:184-186` — `test_an_unknown_owner_event_type_is_refused` constructs `OwnerRef(..., "TOOL_CALL_COMPLETED")` expecting refusal → after widening this is VALID; the test must switch its unknown type (e.g. `"NOT_AN_EVENT"`) **and** gain positive cases for TOOL_CALL_COMPLETED/FAILED owners + the discriminator-carrying OwnerRef + the `effect_id_for_tool_call` determinism class.
7. `tests/effects/test_spec.py:210-266` — malformed-payload table: `{"v": 2, "id": _SHA_A}` case remains malformed (missing kind) but the *reason* changes (v=2 is now readable); update to `{"v": 3, ...}` as the unknown-version case; add: file_delete golden round-trip, workspace_drift golden round-trip, `recreate` without mode refused, `restore_snapshot` with path set refused, unknown-kind v2 reads as None, prior_mode out of range refused.
8. `tests/effects/test_journal_door.py:66` — pins `row.payload["effect"]["v"] == 1` → becomes 2 for NEW rows (pipeline door writing post-bump effects); the no-effect byte-shape pin (:33-48, `set(row.payload) == {v, run_id, seq, method, result_sha256, result_json}`) **stays** — pipeline payloads without effects are unchanged (v stays 1 there).
9. `tests/effects/test_rollback.py` / `test_rollback_chaos.py` — walk semantics unchanged for file kinds; **new**: a `file_delete` effect compensates by recreating bytes+mode exactly once (`all_compensates_refs` == 1); a `workspace_drift` effect under plain rollback reports unreversed (no compensates ref); under `--coarse` it restores and records exactly one compensates ref; digest-mismatch recreate refuses (corrupt door, conftest.py:71-79).

**tests/coder/:**
10. `tests/coder/test_journal.py:111-207` — `TestPayloadContracts` pins whole payload dicts (`row.payload == {...}` at :131-142, :154-162, :185-191) → all become v=2; new cases: before(ctx-with-effect) rides the effect; after(replace(ctx, effect=…)) rides it on COMPLETED; DENIED never carries one.
11. `tests/coder/test_blobbing.py:119` — `set(handed) == {"v", "blob"}` stub pin: unaffected (a blobbed v2 payload still stubs the same way) — but add the case "an effect-bearing payload crossing 8 KB blobs, and the blob resolves back to the effect" (`resolve_blobbed_payload` round-trip) since effects ride the blobbed body.

**Docs/ADR (skill-mandated, same change):** `docs/modules/ledger.md` (payload contract section), `docs/modules/effects.md` (kinds/actions/owner vocabulary + the §2.2 table), `docs/modules/coder.md` (producer wiring), ADR amendment to 0046 (the v=2 bump: rule-4 compliance, the newcomer golden row) + ADR amendment to 0054 (effect payload v2, owner widening, new kinds/actions, discriminator owner) — no silent deviations.

### 2.4 Root-cause chain

Symptom (a deleted file is un-rollbackable; the effect vocabulary cannot express deletion) → mechanism (`EffectKind`/`CompensationAction` closed v1 sets + `capture_prior` bytes-only) → origin (ADR-0054 scoped v1 to the two producer-bearing kinds; the delete producer did not exist — the vocabulary was honestly smaller, not wrong).

### 2.5 Fix options for the bump's *shape*

- **Option A [RECOMMENDED] — the single combined bump exactly as §2.2:** one commit/PR: payload v1→2 (four TOOL_CALL types), effect v1→2, owner widening + discriminator, `FILE_DELETE`+`RECREATE` (+`WORKSPACE_DRIFT`+`RESTORE_SNAPSHOT` riding the same bump — P1-3 needs them and the plan forbids two bumps), goldens+property+recovery tests, docs+ADRs. *Pros:* one tripwire, one migration story, spec.py's own v2 forecast honoured, no intermediate state where P1-1 lands without P1-2's kinds. *Cons:* a wide PR (mitigate: the §2.3 checklist is the review order). *Risk:* LOW (additive, old rows untouched).
- **Option B — two bumps (P1-1 then P1-2):** forbidden by the adopted plan review (`W0-REV-PLAN.md:143`) — recorded here as rejected-for-cause.
- **Option C — no v bump; optional fields at v=1 (the pipeline-door precedent applied to coder payloads):** *Cons:* contradicts ADR-0046 rule 4's letter for ADR-0046-governed payloads and contradicts spec.py:66's own recorded forecast; a future reader could not distinguish "no effect" from "v1 writer that predates effects". Rejected.

### 2.6 Long-run test
Source: golden v2 rows byte-identical across two writers (canonical_json stability). Load: 10k-effect ledger — registry scans refuse at saturation (pin stays); replay of 10k mixed rows < memory bounds (payloads bounded: effect ≤ ~1.5 KB, path ≤ 1024). Hostile: every junk-payload shape in the extended property; mode ints from hostile JSON (`true`, `1.0`, negative, `0o10000`+). Operability: verify_chain green over mixed v1/v2 lineages; `paa ledger` renders both. Reversal: revert the enum widening → `test_file_delete_round_trip` fails (unknown kind reads None); revert the v bump → golden v-tests fail (the ADR's intended tripwire).

### 2.7 Classification: **DEEP** (ledger payload contract + replay + recovery + registry — the paa-ledger-event trigger set, wholly).

**WRITE-SET:** `src/paa/effects/spec.py`, `src/paa/effects/files.py`, `src/paa/effects/registry.py`, `src/paa/coder/journal.py`, `src/paa/ledger/recovery.py` (+ P-101's loop.py/agent.py), tests per §2.3, `docs/modules/{effects,ledger,coder}.md`, ADR 0046/0054 amendments.
**CONTRACT-SET:** the §2.2 tables (payload v2 shapes, kind/action vocabularies, owner widening, `effect_id_for_tool_call`, registry ordering key).
**DEPENDS-ON:** nothing upstream; **blocks** P-101 (same payload), P-103 (drift kind), W0-INV-02's P1-4 door validation (validates against the widened vocabulary).
**ENV-SET:** none.

### 2.8 Conflicts/ordering
Single-writer: `spec.py` is W1-IMPL-01's per `00-mission.md` hotspots. P-102 lands **first** in Wave 1 (or one PR with P-101, schema-first commits). W0-INV-02 must treat the effect vocabulary as this contract's output (§5).

### 2.9 Acceptance criteria (measurable)
1. `pytest tests/ledger tests/effects tests/coder -q` green with the §2.3 updates; goldens assert `v == 2` on new rows and v=1 rows replay byte-identically (a mixed-v1/v2 lineage round-trips and `verify_chain` is green).
2. The extended replay-total property (payload-shape strategy incl. `file_delete`) passes ≥150 examples.
3. A scripted delete → `paa rollback` recreates the file byte-identical **and** mode-identical (`stat().st_mode & 0o7777` equal), exactly once across re-runs.
4. `effect_id_for_tool_call` and `effect_id_for` outputs are disjoint for every (lineage, seq, session, call) the tests sample (property), and the facade mixed lineage's rollback walk is LIFO by `state_version`.
5. An old-binary read of a v2 effect row returns None, never raises (from_payload totality case).

---

## 3. P-103 — Shell tool classification, D1 option A (measured)

### 3.1 Existence verdict: **EXISTS (plan premise true; instrument machinery already built, unconnected)**

- `shell_tools.py` today performs **no** manifest work of any kind: `[RAN rg -n "manifest|snapshot|drift" src/paa/coder/shell_tools.py -> 0 hits]`. The shell call path is `BashTool.run` (`shell_tools.py:396-602`): refusal gauntlet (:454-554) → cwd jail-then-protect (:510-541) → `SandboxSpec` build (:556-564) → **`result = await self._sandbox.run(spec)` (:573)** → `_result_payload` (:595-602, shell_tools.py:605-648). Any mutation is invisible to the ledger (drift or otherwise) — matching the plan's "Shell effects are not statically knowable".
- The instrument exists and is production-tested but feeds only the recovery engine's checkpoints: `[VERIFIED src/paa/validation/workspace.py:193-242]` (`WorkspaceSnapshot.capture` — deterministic, sorted, symlink-skipping, exclude-listed); `[VERIFIED src/paa/validation/workspace.py:251-274]` (`manifest_hash` / `hash_manifest` — order-independent, `\0`-separated); `[VERIFIED src/paa/validation/workspace.py:511-640]` (`WorkspaceSnapshotterAdapter` — `manifest(root)` = capture **plus** content-mirrored backup keyed by manifest-hash marker, `restore(root, manifest)` = true restore incl. `remove_extraneous`, with honest no-mirror/partial degradation). The `WorkspaceSnapshotter` protocol it satisfies is declared at `[VERIFIED src/paa/ledger/recovery.py:89-97]`.
- `paa rollback` today has no `--coarse` and no drift awareness: `[VERIFIED src/paa/cli/main.py:309-400]` (options: scope, `--workspace`, `--json` only); `[VERIFIED src/paa/effects/rollback.py:74-78]` — status vocabulary is exactly `{compensated, already_compensated, irreversible, failed}`.

### 3.2 MEASURED — D1-A cost on a synthetic workspace (the plan-review's required input, W0-REV-PLAN.md:180)

`[RAN /home/z/my-project/venvs/paa/bin/python — synthetic workspace, os.urandom content, 10-run medians]`:

| Workspace | Operation | Result |
|---|---|---|
| 200 files / 20 dirs / ~2 KB each | `WorkspaceSnapshot.capture` + `manifest_hash` | **8.8 ms median** (min 8.60 / max 9.15); manifest hash stable across runs |
| same | `hash_manifest` over already-built entries (dict) | **0.063 ms** — the walk+reads dominate; the hash itself is noise |
| **per shell call (D1-A = 2 captures + compare)** | pre + post capture + hash compare | **≈ 17.5 ms** |
| 1 000 files / 100 dirs / ~2 KB | capture + hash | **≈ 42 ms** (≈ 42 µs/file — linear) |
| 1 MB single file | `capture_prior` (read + sha256 + CAS put) | **≈ 13.3 ms** |
| 2 KB single file | `capture_prior` | **≈ 0.11 ms** |

**Verdict against the plan's overhead rule (acceptance 7, "under 10% on files up to 1 MB"):** the per-shell-call D1-A instrument costs ~17.5 ms at 200 files — negligible against real shell latency (a `bash` call is seconds; the sandbox timeout default is 120 s). File-tool capture is ~0.1 ms per 2 KB call (≈1% of a tool round-trip) and ~13.3 ms for a 1 MB write — **the 10% assumption holds only when measured against the call end-to-end, not against the raw `write_bytes`** (a 1 MB `write_bytes` is ~1-3 ms, so capture is 4-10× the raw write but still tiny vs. any model-mediated call). Record the measured numbers; no revision to D1 needed. Scaling is linear; a 10k-file workspace would cost ~420 ms per shell call — if that ever matters, the excludes list and a per-call "manifest only since last call" incremental diff are the levers (out of scope now).

### 3.3 Root-cause chain

Symptom (a `bash` call that rewrites ten files is un-rollbackable and unrecorded) → mechanism (`BashTool` reports exit codes and output but nothing about the tree; the ledger's only shell record is `TOOL_CALL_PROPOSED`/`COMPLETED` with `pre/post/patch_sha256 = null,null,null` — `[VERIFIED coder/journal.py:277-283]`: `apply_patch` gets `patch_sha256` only, shell gets three explicit nulls) → origin (ADR-0046's persisted intent was defined for file tools; shell was honestly classified UNKNOWN by `classify_interrupted`, recovery.py:575-582, and left there).

### 3.4 Blast radius

| Query | Count (measured) | Note |
|---|---|---|
| `rg -l "WorkspaceSnapshot" src/paa tests` | 12 files | validation/, ledger/recovery.py, cli, agents/ (checkpoint), tests/validation/, tests/ledger/test_recovery.py |
| `rg -n "WorkspaceSnapshotterAdapter" src/paa` | 4 | workspace.py (def), runtime wiring (checkpoint), recovery, cli |
| `rg -n "build_bash_tool\|build_shell_tools" src/paa tests` | 6 | runtime_tools.py, cli, tests/coder/test_shell_tools.py |
| `rg -n "DEFAULT_MUTATING_TOOLS" src/paa` | 18 | permissions.py, agent.py, pipeline.py, cli/pipeline.py — `bash*` already matches the mutating globs (shell_tools.py:93-96) |
| `rg -n "\-\-coarse"` | 0 | does not exist yet |

### 3.5 Design

**Where the instrument slots (exact lines):** inside `BashTool.run`, **after** the entire refusal gauntlet and jail-protect (:510-541) — so refused calls pay zero manifest cost — and around `self._sandbox.run(spec)`:
- **pre-call** (before the `SandboxSpec` build at :556): `entries = snapshotter.manifest(root)`; `pre_hash = hash_manifest(entries)`; `blob_ref = put(canonical_json({"entries": entries, "manifest_hash": pre_hash}))` — the **durable pre-call snapshot** (the adapter's mirror is on disk too, workspace.py:511-575); the ctx for this call gains `workspace_manifest_ref=blob_ref`, `workspace_manifest_hash=pre_hash` (ToolCtx fields — see below) so the PROPOSED row is durable before the shell mutation (ledger-before-side-effect, degenerate form: the *reference* is the durable thing pre-call).
- **post-call** (after :573, including the `SandboxError` arm and timeouts — a timed-out child still mutates): `post = capture`; `WorkspaceSnapshot.diff(pre, post)` (set ops, µs); on a non-empty diff → mint the drift effect.
- **the effect channel (zero protocol change):** `ToolCtx` gains optional `effect` (P-101) plus optional `workspace_manifest_ref`/`workspace_manifest_hash`. The shell tool returns its result JSON carrying a reserved key (`"paa_effect": effect.to_payload()` + `"workspace_drift": {"pre_manifest_hash": ..., "added": n, "removed": n, "modified": n}`); the loop parses the result it already holds (loop.py:371's `result`), rebuilds the ctx via `dataclasses.replace(journal_ctx, effect=drift_effect)` (the frozen-ctx sanctioned pattern, loop.py:539-542), and calls `after(ctx2, ...)` — the journal attaches it to COMPLETED. No `ToolJournal` method signature changes; the `after` goldens get one new optional-key case.

**The `workspace_drift` kind — two options with replay/golden implications:**

- **Option A [RECOMMENDED] — new `EffectKind.WORKSPACE_DRIFT` + `CompensationAction.RESTORE_SNAPSHOT` (the §2.2 shape):** the effect is compensable-in-data (`_COMPENSABLE_KINDS` gains it), but its *execution* is authorization-gated: plain `rollback_scope` walks it and reports a new status `unreversed` ("workspace drift recorded; rerun with `--coarse` to restore the pre-call snapshot") without executing; `rollback_scope(..., coarse=True)` executes `apply_snapshot_compensation` (fetch entries blob → verify `hash_manifest` → `snapshotter.restore(root, entries)`), records `compensates=<effect_id>` on its COMPLETED row → **the existing idempotency oracle gives exactly-once coarse restores for free**, and re-runs after a mid-restore crash converge. The restore's own mutation is itself recorded: pre-restore capture + backup mint a new drift effect on the compensation row (mirroring the file-restore own-effect, rollback.py:250-254, so the account stays complete).
  - *Replay/golden implications:* two new enum members inside effect-payload v2 (already bumped for P1-1/P1-2 — **no extra bump**); goldens: drift effect payload + RESTORE_SNAPSHOT compensation shape; from_payload totality cases (path-set-on-snapshot refused, mode-set refused, bad manifest digests refused); replay-total property strategy gains the new kinds; rollback tests gain unreversed/coarse pairs; the registry needs **no** change (drift effects ride the same effect field).
  - *Cons:* CompensationSpec grows three optional fields and one nullable `path` (the §2.2 invariant table); the walk gains a mode gate.
- **Option B — irreversible-with-reference (no new kind):** record `kind=irreversible` and carry the snapshot reference in a NEW payload-level optional field (like `compensates`): `"drift_reference": {"manifest_ref", "manifest_hash"}` on the COMPLETED row. Plain rollback reports the effect as `irreversible` (STATUS_IRREVERSIBLE) — the plan's "reports it as unreversed" maps directly; `--coarse` derives the drift set by scanning the payload field (mirroring `compensated_effect_ids`' derivation) and restores.
  - *Replay/golden implications:* **zero effect-schema change** (no kind, no action, no CompensationSpec growth); one payload-level field + one registry-style derivation + rollback tests for both modes.
  - *Cons:* the restore data lives outside the effect spec — the compensable-walk cannot see it, so `--coarse` needs a second derivation leg, a second apply path, and its own exactly-once wiring; the ownership graph cannot distinguish "unfixable external" from "coarse-fixable drift" (both read `irreversible`) — the plan names a distinct kind, and the kind vocabulary is the module's stated honesty surface (spec.py:81-86). Rejected on those grounds.

**Why A:** it keeps ONE machinery leg (registry → rollback walk → compensates oracle) for every compensable thing, matches the plan's named kind, and makes `--coarse` an *authorization* rather than a separate subsystem — "compensation is a new, separately authorized action" (rollback.py:5-8) with `--coarse` as the authorization.

**`paa rollback --coarse` consumption vs plain rollback:**
- plain: `rollback_scope(store, scope, workspace_root, blob_store, coarse=False)` — drift effects → new `STATUS_UNREVERSED = "unreversed"` entries (detail names the manifest hash and the `--coarse` instruction); they do **not** trigger the pre-walk `RollbackRefused` (that refusal must count only effects this mode will execute — rollback.py:184-190 adjusted accordingly); exit-code semantics unchanged (unreversed is not "compensated", so a scope of only drift still exits 1 — honest).
- `--coarse` (cli/main.py:309 gains the flag → passes `coarse=True`): drift effects become pending compensables; executed newest-first **in walk order**; report records exactly what was reset.
- **Ordering hazard (must be documented in the report to the operator):** a snapshot restore resets the WHOLE tree to pre-call state. If a newer compensable effect (a later `write_file`) was already settled in the same walk, the drift restore lands after it in LIFO order and subsumes it — the report must name every effect the reset overrode (`detail` on the drift entry lists effect ids whose compensation the snapshot made moot). The coarse restore is honest about being coarse; the plan accepts this (its name says so).
- shell PROPOSED rows carry `workspace_manifest_ref`/`workspace_manifest_hash` (§2.2) — a crash between the shell mutation and COMPLETED leaves the pre-snapshot durable; the resume path (`_inject_resume_recovery_note`, agent.py:292+, which already holds the workspace context) can reconstruct the drift effect from the PROPOSED row and close the call truthfully (the boot sweep itself has no workspace and must not try — recovery.py:584-590's ledger-vs-resume split is the established pattern).

**P1-7 guard interplay (F-008 boundary, documented):** the manifest excludes (`.git`, `__pycache__`, `.paa_journal`, …, workspace.py:62-84) and anything outside the workspace root are **invisible to the drift instrument by design**. `bash` is therefore classified "drift-instrumented; mutations under excluded dirs or outside the workspace are recorded-not" — the guard's explicit classification for `bash` must say exactly that (the honest boundary, not a false "fully covered").

### 3.6 Long-run test
Source: property — for any shell call sequence, post-run manifest hash equals the ledger's last recorded post-state; drift detected iff diff non-empty. Load: 200-file workspace × 100 shell calls → instrument cost ≤ ~2 s total (measured 17.5 ms × 100); 1 MB-file workspaces within acceptance-7. Hostile: unreadable file (skipped is surfaced, workspace.py:186-189,566-571), symlink loops (follow_symlinks=False), root deleted mid-walk, 10k-file tree. Operability: `--coarse` re-run after kill mid-restore converges (chaos drill); plain rollback never touches the tree on drift. Reversal: revert the pre/post slots → the drift-detection test fails; revert the kind → the unreversed-status test fails.

### 3.7 Classification: **DEEP** (new effect kind consumed by the registry/rollback/CLI chain; ledger payload fields; recovery semantics).

**WRITE-SET:** `src/paa/coder/shell_tools.py` (instrument slots + result keys), `src/paa/coder/loop.py` (result-extract + ctx replace), `src/paa/coder/{agent,runtime_tools}.py` (snapshotter+blob-store wiring into `build_work_tools`), `src/paa/effects/{spec,files,rollback}.py` (+ `STATUS_UNREVERSED`, coarse gate), `src/paa/cli/main.py` (`--coarse` — coordinate with W2 owner per 00-mission hotspots), tests (`tests/coder/test_shell_tools.py`, `tests/effects/*`, `tests/ledger/test_replay.py`), docs (effects.md §3.5 boundary).
**CONTRACT-SET:** `WORKSPACE_DRIFT`/`RESTORE_SNAPSHOT` vocabulary; `STATUS_UNREVERSED`; `rollback_scope(..., coarse=)`; ToolCtx manifest fields; the shell result's reserved `paa_effect` key.
**DEPENDS-ON:** P-102's bump (rides it); the `WorkspaceSnapshotter` protocol as-is (no change).
**ENV-SET:** a `workspace-backups/` root under PAA home (disk growth ≈ workspace size per distinct tree state; the adapter dedupes by manifest-hash marker — document the retention expectation).

### 3.8 Fail-first test plan
1. `tests/coder/test_shell_tools.py::test_bash_call_that_writes_files_yields_drift_effect` — scripted `bash` writing a file; COMPLETED payload carries `effect.kind == "workspace_drift"`. **Fails today** (no effect).
2. `test_bash_refusal_pays_no_manifest_cost` — refused call (bad args): snapshotter counts zero captures.
3. `test_no_drift_no_effect` — `echo hi`: COMPLETED carries no effect key.
4. `test_plain_rollback_reports_drift_unreversed` / `test_coarse_rollback_restores_and_settles_exactly_once` (+ kill-mid-restore chaos twin).
5. `test_proposed_row_carries_pre_manifest_reference` — PROPOSED for bash has `workspace_manifest_ref` (durable-before-mutation probe).
6. `test_drift_effect_smuggled_path_is_refused` — RESTORE_SNAPSHOT with a path set constructs to None (from_payload totality).

### 3.9 Conflicts/ordering
After P-102 (kind vocabulary). `cli/main.py` rollback section is the W2 owner's hotspot — the `--coarse` flag lands with their UX work or is contract-handed (§5). `shell_tools.py` is in W1-IMPL-01's producer write-set; the loop/result-extract change is shared with P-101 — same owner, same PR series.

### 3.10 Acceptance criteria (measurable)
1. Drift detection true-positive/negative: a bash call writing 1 file yields a drift effect; a read-only call yields none (100/100 in the property).
2. Instrument overhead ≤ 25 ms/shell-call at 200 files (measured 17.5 ms), recorded in the PR.
3. `--coarse` after a drift: manifest hash returns to the recorded `workspace_manifest_hash`; exactly one `compensates` ref per drift effect across any number of re-runs; plain rollback shows `unreversed` and never mutates.
4. Crash after shell mutation, before COMPLETED: resume note names the call applied-unknown and the pre-snapshot ref is recoverable from PROPOSED.

---

## 4. The brief's five questions — explicit answers

**Q1 — Where exactly is the attach point?** The coder's file-tool path journals through **`coder/journal.py`'s own PROPOSED/COMPLETED discipline** (`LedgerToolJournal.before/denied/after`), NOT through `pipelines/journal.py`'s `call_completed` door. Full trace with file:line at every hop: §1.2 (loop.py:284→371→384, fs_write_tools.py:224→607→660, coder/journal.py:465-499/529-597). The payload dicts are built **inside `LedgerToolJournal`** (PROPOSED: journal.py:474-485; COMPLETED: 546-554; FAILED: 570-585; DENIED: 509-515). The emitted vocabulary is exactly `TOOL_CALL_PROPOSED` / `TOOL_CALL_DENIED` / `TOOL_CALL_COMPLETED` / `TOOL_CALL_FAILED` (core/types.py:252-259), all phase-inert. "Attach an EffectSpec to the journaled call" therefore means: new optional `effect` key on the TOOL_CALL_* payloads (P-101 Option B, §1.5) — the PIPELINE door is untouched and must never double-attach for one mutation (facade warning, §1.5 end).

**Q2 — The ONE schema bump:** full build spec at §2.2 (version axes table, exact payload shapes, invariant table, id-derivation fix, registry widening). Test enumeration at §2.3 (11 test files/clusters). Key properties: additive fields only; coder payload `v` 1→2 and effect payload `v` 1→2 in one commit (both prescribed by ADR-0046 rule 4 and spec.py:66/docs/modules/effects.md:28 respectively); `canonical_json` untouched; no new EventType; old rows replay identically (readers branch on `v`; the PIPELINE side does not bump).

**Q3 — capture_prior integration:** the blob store **is reachable inside the coder loop today** — `CoderAgent.build` already constructs `LedgerToolJournal(..., blob_store=get_blob_store(runtime.settings.storage))` (`[VERIFIED src/paa/coder/agent.py:229-238]`); what's missing is only a path to the capture site. Smallest correct plumbing: expose the store on the journal object the loop already holds (one property) or pass it into `AgentLoop` alongside `workspace=` (agent.py:260-261); `capture_prior` needs `(workspace_root, rel_path, blob_store)` — all three available in `_build_journal_ctx` (loop.py:417-453), which already jails the path for the intent hash. Cost: measured — 0.11 ms/2 KB, 13.3 ms/1 MB (§3.2 table). Ordering invariant enforcement: capture inside ctx-build → `before()` serialises the effect onto PROPOSED → permission → `tool.run` mutates → COMPLETED carries the same effect; capture failure = refusal (`journal.denied(ctx, "capture_failed: …")`), never a silent proceed. Crash windows vs `ledger/recovery.py`: window 1 (capture→mutation) — the sweep **already settles orphaned PROPOSED calls** (`find_interrupted_calls` recovery.py:636-683 + `close_interrupted_calls` :726-762, `TOOL_CALL_FAILED(reason="interrupted")`, deduped by discriminator) and the compensation is a verified no-op if ever executed — no phantom effect **provided the registry never reads effects off PROPOSED rows**; window 2 (mutation→COMPLETED) — the sweep closes truthfully but the effect is **lost today**; the fix is the §1.6 carry: `close_interrupted_calls` copies the PROPOSED payload's `effect` onto the FAILED close, `EFFECT_BEARING_EVENT_TYPES` gains `TOOL_CALL_FAILED`, and rollback's refuse-don't-guess digest verification makes even the UNKNOWN class safe to carry.

**Q4 — D1 option A:** slots in `BashTool.run` after the refusal gauntlet (:510-541) and around `self._sandbox.run(spec)` (:573); measured cost ≈ 17.5 ms/shell-call at 200 files, ~42 ms at 1000, linear (§3.2); `WorkspaceSnapshotterAdapter` (workspace.py:511-640) already provides capture+mirror+restore and should be reused, not reimplemented. Kind recommendation: **new `workspace_drift` kind + `RESTORE_SNAPSHOT` compensation, authorization-gated** (§3.5 Option A — one machinery leg, plan-named, exactly-once via the compensates oracle; Option B irreversible-with-reference rejected: a second derivation leg and a dishonest kind vocabulary). `paa rollback --coarse` executes drift effects (newest-first, own-effect recorded, subsumed-effect warning in the report); plain rollback reports a new `unreversed` status and must not trip the compensable-effects pre-walk refusal.

**Q5 — Conflict map for W0-INV-02 (exact symbols):** see §6 below.

---

## 5. Duplicates / shared root causes across items

- **One producer seam serves all three items:** the loop's step-2 journal ctx (`loop.py:417-453`) is where P-101 captures file effects, P-102's kinds ride, and P-103's shell ctx fields are set. One owner (W1-IMPL-01), one PR series, ordered schema-first (P-102 → P-101 → P-103).
- **One window-2 mechanism serves file and shell:** effect-carry on the sweep's FAILED close (file tools: effect from PROPOSED; shell: drift reconstructed at resume from the PROPOSED manifest reference).
- **One registry change serves P-101/P-102/P-103:** `EFFECT_BEARING_EVENT_TYPES` widening + `state_version` ordering.

## 6. Out-of-plan discoveries (not auto-added to scope)

1. **Facade seq collision risk (load-bearing for the bump):** `[VERIFIED src/paa/cli/pipeline.py:606-625]` — the `paa pipeline coder.tool-loop` path puts `CallJournal` (PIPELINE_CALL_*) and `LedgerToolJournal` (TOOL_CALL_*) on the **same correlation** (`run_id`), each with an independent 1..N seq. Any design that derives effect ids from `sha256(lineage|seq)` alone collides across the two journals; any rollback ordering that sorts by `owner.seq` is ambiguous on such a lineage. The §2.2 design (discriminator-based id + `state_version` ordering) resolves it; flagged as a CONTRACT to W0-INV-02 and a Wave-1 test requirement (mixed-lineage LIFO test).
2. **Double-built journal in the facade path (harmless waste, worth knowing):** `_run_coder_pipeline` calls `CoderAgent.build` (:600-603) — which constructs its own journal over a freshly minted correlation — then constructs a *second* `LedgerToolJournal` on `run_id` (:621-625) for the facade's loop; the build-minted journal/correlation goes unused by the facade (the build's `AgentLoop` is not the loop the facade drives — `CoderLoopFacade` re-implements the safety ordering, coder/pipeline.py:18-25, 504-508). No defect; a Wave-1 producer must ensure the facade's loop (not the build's) is the one capturing effects, or the facade path silently loses them. Hand this to W1-IMPL-01 explicitly.
3. `_FILE_TOOLS` omits `apply_patch` (coder/journal.py:101): its intent is `patch_sha256`-only by design (journal.py:254-256) — a multi-file patch produces **no per-file effect** under a naive single-capture producer. P-101's producer must expand patch entries (the plan's `plan.entries` already carries per-file `prior_sha256`, fs_write_tools.py:641-650) into one effect per touched file, or record one effect per file via the patched-plan — decision left to the implementer with the test plan in §1.9 requiring multi-file patch coverage.

## 7. Assumptions and unknowns

- `[ASSUMED]` The plan-review's "one schema version bump" phrase covers both the coder payload `v` and the effect payload `v` bumping in one commit (they are different axes; §2.0 derives each independently from its own governing text — both bump; the conclusion is robust to either reading).
- `[ASSUMED]` `prior_mode` as `st_mode & 0o7777` is sufficient for recreate (no ACL/xattr fidelity on the Windows 11 target — the module targets NTFS-acl-light scenarios; stated in the compensation's honesty boundary).
- `[UNKNOWN]` Whether `WorkspaceSnapshotterAdapter.manifest()`'s mirror-write on first-seen state is acceptable per-shell-call (it copies the tree when the state is new — the common case in an active session). If too heavy, the pre-call instrument can use bare `WorkspaceSnapshot.capture` + explicit backup only on drift — a one-line swap at the §3.5 slot; cost either way measured above.
- `[UNKNOWN]` Long-ledger behaviour of `compensated_effect_ids`' 10k saturation under a drift-heavy workload (many drift effects → many compensates rows). The refusal is the correct failure mode; the P1-6 limits item may want a scan-cursor follow-up (out of scope).
- Not verified: runtime behaviour of `paa agent` end-to-end with a real model (no server starts per standing orders); Windows-specific path/mode semantics (posix-only measurements).

## 8. Recommended task breakdown and ordering (Wave 1)

| Order | Task | Class | Owner | Summary |
|---|---|---|---|---|
| 1 | **P-102a: the ONE schema bump** (§2.2 build spec + §2.3 test list) | DEEP | W1-IMPL-01 | `effects/spec.py` v2 (kinds, actions, owner widening, discriminator id) + `coder/journal.py` v2 payloads + `recovery.py` carry + goldens/property/recovery tests + docs/ADRs. No producer behavior yet. |
| 2 | **P-101: producer** (§1.5 Option B) | DEEP | W1-IMPL-01 | blob-store plumbing → ctx capture (file tools incl. per-file effects for multi-file patches) → PROPOSED/COMPLETED effect ride → sweep-carry tests → kill -9 drills (plan acceptance 2, 3). |
| 3 | **P-103: shell D1-A** (§3.5) | DEEP | W1-IMPL-01 (+W2 for CLI flag) | instrument slots + drift kind wiring + `--coarse`/`unreversed` (coordinate the `cli/main.py` hotspot with the W2 owner). |
| 4 | **Registry ordering contract** (SURFACE): `effects_for_scope` sorts by `state_version`; `test_spec.py` unknown-owner flip + mixed-lineage LIFO test | SURFACE | rides task 1 | two-line change + tests; must precede any facade-scope rollback test. |

Must-run-before: 1 before 2 before 3. `cli/main.py` (task 3's flag) is the W2 owner's hotspot — either sequence the flag into their P1-5 work or hand the contract (§5/§6). `paa rollback --coarse` UX copy belongs to P1-5 (W0-INV-02 domain).

## 9. Cross-domain contract handoff (answer to Q5, for the orchestrator)

W0-INV-02's domain (pipelines/journal door, rollback CLI/UX) **consumes** from this contract — exact symbols/files:

1. **Effect schema (from `src/paa/effects/spec.py`):** `EffectKind` (gains `file_delete`, `workspace_drift`), `CompensationAction` (gains `recreate`, `restore_snapshot`), `CompensationSpec` (fields + §2.2 invariant table), `EFFECT_PAYLOAD_VERSION = 2`, `OWNER_EVENT_TYPES` (widened), `effect_id_for` (unchanged) + `effect_id_for_tool_call` (new). P1-4's door validation (rpc_host/sandboxed child-declared effects) must validate against **this** vocabulary and must never mint a second EffectSpec for bytes a coder tool already covered (§1.5's double-capture trap).
2. **Registry reader (from `src/paa/effects/registry.py`):** `EFFECT_BEARING_EVENT_TYPES` becomes `(PIPELINE_CALL_COMPLETED, TOOL_CALL_COMPLETED, TOOL_CALL_FAILED)`; `effects_for_scope`'s ordering key becomes the row's `state_version`; `ScopeEffect` shape unchanged. The rollback UX (P1-5) renders `RollbackReport` — which gains `STATUS_UNREVERSED` (rollback.py status vocabulary) and the coarse-mode `detail` fields (subsumed-effect list, manifest hash).
3. **Classification registry (from `src/paa/coder/permissions.py` + tools):** the mutating-tool classification the P1-7 guard asserts — `DEFAULT_MUTATING_TOOLS` globs (`write_file`/`edit_file`/`apply_patch`/`bash*`) map to: file tools → compensable effects (P-101), `bash` → drift-instrumented with the §3.5 excluded-dirs boundary stated verbatim, runtime tools (`submit_task`/`run_task`/`remember_fact`) → per `MUTATING_RUNTIME_TOOLS` (unclassified in this report — the guard's docs caveat per F-008). The guard (P1-7, W0-INV-02/W2) must import this mapping, not re-derive it.

Conversely, this domain needs nothing from W0-INV-02 except the `--coarse` flag placement decision on the shared `cli/main.py` hotspot.
