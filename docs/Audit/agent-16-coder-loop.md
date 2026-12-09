# Agent 16 — Coder Loop, Work Tools & Git Integrity

Audit date: 2026-12-03 (current checkout at /tmp/paa-full-audit/repo). Read-only audit; nothing under the repo was modified. All findings cite `path:line` in the current checkout.

## Scope assigned

Primary: `src/paa/coder/` (17 files) and `tests/coder/` (18 files). `permissions.py` is agent-05's primary and `model_adapter.py` is agent-13's — I traced their call sites (read fully anyway) rather than owning their findings. Supporting dependencies read to trace coder call paths: `paa/ledger/recovery.py` (interrupted-call machinery), `paa/validation/patch.py` (PatchApplier — the only write path fs tools use), `paa/cli/coder.py` and `paa/cli/pipeline.py` (the two production doors), `paa/memory/touch.py`, `paa/agents/base.py` + `paa/agents/reasoning.py` (AgentContext consumer), `paa/chat/extensions.py` (CODING_FALLBACK consumer), `paa/pipelines/registry.py`.

Required docs read first: `docs/coder-agent.md`, `docs/adr/0045-coder-work-tools.md`, `docs/adr/0047-host-git-integrity-gate.md`, `docs/adr/0022-coder-memory-writes.md`, `docs/adr/0041-coding-specialist-pilot.md`, plus `docs/adr/0050/0051` (pipeline/capability journal decisions) where the pipeline door's behaviour is pinned.

## Files actually reviewed (exact list, with LOC)

Full reads (every line):

| File | LOC |
|---|---|
| src/paa/coder/__init__.py | 91 |
| src/paa/coder/hooks.py | 177 |
| src/paa/coder/commands.py | 197 |
| src/paa/coder/git_integrity.py | 227 |
| src/paa/coder/model_adapter.py | 262 |
| src/paa/coder/permissions.py | 290 |
| src/paa/coder/session.py | 347 |
| src/paa/coder/workspace.py | 362 |
| src/paa/coder/agent.py | 424 |
| src/paa/coder/loop.py | 519 |
| src/paa/coder/journal.py | 561 |
| src/paa/coder/fs_write_tools.py | 581 |
| src/paa/coder/shell_tools.py | 653 |
| src/paa/coder/fs_read_tools.py | 687 |
| src/paa/coder/pipeline.py | 739 |
| src/paa/coder/git_tools.py | 770 |
| src/paa/coder/runtime_tools.py | 976 |
| **Subtotal src/paa/coder (all 17 files)** | **7,863** |
| src/paa/cli/coder.py (full) | 441 |

Partial reads (targeted sections, traced call paths):

| File | Read | Total LOC | Sections |
|---|---|---|---|
| src/paa/ledger/recovery.py | ~760 | 1,496 | InterruptedCall/classify/find/find_for_session/close (l.235–760) |
| src/paa/validation/patch.py | ~470 | 869 | safe_relative_path (270–322), PatchApplier.apply/_verify_prior/rollback/_atomic_write (690–869) |
| src/paa/cli/pipeline.py | ~230 | 916 | run command options (255–284), _run_coder_pipeline (542–601) |
| src/paa/chat/extensions.py | ~160 | 987 | resolve_coding_pipeline + activation (355–424, 640–740) |
| src/paa/pipelines/registry.py | ~80 | 599 | CODING_FALLBACK_PIPELINE (60–140) |
| src/paa/memory/touch.py | 80 | 80 | full |
| src/paa/agents/base.py (AgentContext) | ~40 | — | l.208–248 |
| src/paa/agents/reasoning.py (sandbox step ctx) | ~40 | 484 | l.430–470 |
| docs: coder-agent.md, ADR-0041, 0045, 0047, 0022, 0050, 0051 | ~1,000 | — | full |

## Execution paths traced

1. **`paa agent` door end-to-end**: `cli/coder.py::agent` → workspace resolve (`src/paa/coder/workspace.py:198-236`) → `CoderAgent.build` (`agent.py:119-277`) → tool catalogues merged with collision check (`agent.py:387-425`) → policy built with `mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS)` and `allow=[*READ_ONLY_TOOLS, …]` (`agent.py:244-256`) → default `LedgerToolJournal` with blob store (`agent.py:230-239`) → resume-recovery note when the session has turns (`agent.py:269-270, 280–325`) → `AgentLoop.run` → mandate recorded (`cli/coder.py:218-244`) → result printed (`cli/coder.py:246-252`).
2. **`AgentLoop.run` step order and every except branch** (`src/paa/coder/loop.py:160-322`): user turn → USER_PROMPT_SUBMIT hook (return value discarded) → per step `propose` → `is_final` short-circuit → per call `_handle_call`: session tool_call → unknown-tool → PRE hook → journal ctx built from post-hook args → hook-block DENIED → `journal.before` (outside any try) → permission DENY / ASK decline → execute with `except Exception` (FAILED journal + error value) → `except asyncio.CancelledError` (shielded FAILED, re-raise) → COMPLETED journal → session tool_result → POST hook. Exit conditions: `model_finished` (any turn with no tool calls — including an empty/unreadable one), `token_budget_exhausted` (dead on the router adapter — tokens always 0, documented), `max_steps_reached`.
3. **Pipeline door**: `cli/pipeline.py::_run_coder_pipeline` → `CoderAgent.build` (journal built, but…) → `CoderLoopFacade` construction (`cli/pipeline.py:581-588`: **no `tool_journal`, no workspace, plain `ToolPermissionPolicy(mode=…)`**) → `CoderToolLoopPipeline.run` (`src/paa/coder/pipeline.py:668-721`) → `think` (CallJournal PIPELINE_CALL_*, replay table) → `use_skill` (served-tools replay → PRE hook → PROPOSED if journal present → permission → execute → COMPLETED → POST hook, `src/paa/coder/pipeline.py:434-554`).
4. **Resume after crash**: `Session.resume` (`src/paa/coder/session.py:211-222`) → `_inject_resume_recovery_note` (`agent.py:280-325`) → `find_interrupted_calls_for_session` across lineages by payload `session_id` (`recovery.py:667-704`) → `close_interrupted_calls` (idempotent FAILED `reason=interrupted`, `recovery.py:707-743`) → per-call classification joining ledger hashes to transcript paths (`agent.py:328-384`) → `classify_interrupted` (`recovery.py:537-591`: only `write_file`/`edit_file` classifiable; bash/git/apply_patch always UNKNOWN; D-6 never auto-repeat) → `Session.inject_recovery_note` (idempotent by content, `src/paa/coder/session.py:173-207`).
5. **Every mutation path in fs_write_tools**: `write_file`/`edit_file` (arg validation → `_jail` = jail-then-protect → prior read with NUL/UTF-8/size refusals → content validation → whole-file patch synthesis) and `apply_patch` → `_execute` (`src/paa/coder/fs_write_tools.py:586-635`): `UnifiedDiffValidator.dry_run` → **jail-then-protect every plan entry before any write** (539–540) → `PatchApplier.apply` (prior_sha256 re-verified per entry at apply time, `patch.py:700-752`; atomic same-dir temp + fsync + `os.replace`, `patch.py:827-852`; full unwind on failure) → session journal record. Symlink escape handled at resolve time in `workspace.py` (resolve() on both sides, `is_relative_to`, control/UNC/drive-relative pre-checks).
6. **shell tool**: argument validation (unknown-arg refusal, NUL, 100k chars) → timeout/env/bool parsing → cwd jail-then-protect → severance demand check → fixed argv `("bash","-c",script)` / `("pwsh","-NoProfile","-Command",script)` → `Sandbox.run` → CancelledError re-raised, SandboxError → error value; combined 64 KB truncation marked; `ok=True` with `exit_code`/`timed_out` for command failures (non-zero exit is not a tool fault).
7. **Git integrity gate (ADR-0047)**: every git tool call → `_preflight` (`git_tools.py:320-363`): `rev-parse --show-toplevel` must equal `ws.root` → `repo_config_gate` (`git_integrity.py:167-227`): `git config --local --list -z --no-includes` under hardened env, exit≠0/1 refuses, deny-table classification (`_DENY_EXACT`/`_DENY_PREFIXES`/last-segment default-refuse/`url.*.insteadOf`), bounded refusal naming keys not values, root attributes `filter=` scan; then per-call hardening `-c core.fsmonitor=false` + `GIT_CONFIG_NOSYSTEM=1` (`git_tools.py:186-189, 283`); commit adds `-c core.hooksPath=` + `--no-gpg-sign` + message-as-`-m` (`git_tools.py:716-725`); identity gate refuses unauthored commits (`git_tools.py:366-396`).
8. **remember_fact (ADR-0022)**: `runtime_tools.py:540-569` — cold-lake row with `coder:<sha256(text)>` external id → single-row conditional claim → creator commit (row+facts one transaction) → release on exception → settle-wait for a lost race → honest `pending` report.
9. **Coder journal vs ledgers**: session JSONL transcript (per-turn, pre-hook args), ledger `TOOL_CALL_*` rows (post-hook args + persisted intent, `src/paa/coder/journal.py:434-561`), and the pipeline `CallJournal` (`PIPELINE_CALL_*`) are three records on two substrates; resume joins ledger↔transcript by `(tool, args_sha256)`.

## Findings

### [F-16-01] Pipeline CLI door runs the coder loop with no tool journal — TOOL_CALL_* rows never written there
- Severity: High
- Confidence: confirmed
- Category: consistency / audit-trail
- Component: coder pipeline door (cli/pipeline.py) + coder/pipeline.py facade
- Location: src/paa/cli/pipeline.py:581-588; src/paa/coder/pipeline.py:174-179, 451–464; contrast src/paa/pipelines/conformance.py:238 and src/paa/coder/agent.py:230-239
- Root cause: `CoderLoopFacade.__init__` defaults `tool_journal=None` (`self._tool_journal = tool_journal` stays `None` at src/paa/coder/pipeline.py:212), and the only production construction site — `_run_coder_pipeline` (`cli/pipeline.py:581-588`) — passes `model/tools/session/run_id/call_journal/permissions` but **not** `tool_journal`. In `use_skill`, `journal_ctx` stays `None`, so `before`/`denied`/`after` are all skipped (`src/paa/coder/pipeline.py:486-499, 471–506`). ADR-0051 (`docs/adr/0051-facade-and-capability-tokens.md`, l.59 and 75–77) decides `ctx.use_skill` reuses the coder journal's `TOOL_CALL_*` rows; the facade docstring (`src/paa/coder/pipeline.py:17-21, 142–145`) claims the same ordering "exactly".
- Trigger: `paa pipeline run coder.tool-loop …` — the registered `CODING_FALLBACK_PIPELINE` (pipelines/registry.py:84) — executes any tool call.
- Expected: every tool call on the pipeline door is preceded by a `TOOL_CALL_PROPOSED` row (ledger-before-side-effect, ADR-0046) and closed with COMPLETED/FAILED/DENIED, as on the `paa agent` door (built by default at agent.py:230-239) and in the conformance harness (conformance.py:238).
- Actual: tool calls execute with zero `TOOL_CALL_*` rows on that lineage. Only the model `think` calls are journalled (`PIPELINE_CALL_*`).
- Impact: the invariant "a call that cannot be journalled cannot execute" (src/paa/coder/journal.py:27-40) silently does not hold on the pipeline door; crash-recovery classification (`find_interrupted_calls_for_session`) can never see the door's calls; `paa ledger` traces of a fallback coding run omit every effect the model caused. The equivalence story between the two coder paths ("the same TOOL_CALL_* rows on the session lineage", src/paa/coder/pipeline.py:30-31) is unmet in production.
- Recommended fix: in `_run_coder_pipeline`, construct `LedgerToolJournal(runtime.ledger, run_id, blob_store=get_blob_store(settings.storage))` and pass it as `tool_journal=` (mirroring conformance.py:238); or make the facade refuse `use_skill` on a live tool with no journal. Optionally assert journal presence in `CoderLoopFacade.__init__` when `tools` is non-empty.
- Missing test: a CLI-door test running `coder.tool-loop` with a scripted model that calls one tool, asserting a `TOOL_CALL_PROPOSED`+outcome pair exists on the run lineage (existing pipeline tests all hand-build their facade with `tool_journal=`, tests/pipelines/test_coder_pipeline.py:162-166, 534–539 — none pins the CLI wiring).

### [F-16-02] Pipeline CLI door policy omits MUTATING_RUNTIME_TOOLS — PLAN mode auto-allows submit_task/run_task/remember_fact
- Severity: High
- Confidence: confirmed
- Category: security / policy
- Component: coder pipeline door (cli/pipeline.py) + permissions classification
- Location: src/paa/cli/pipeline.py:587 (`ToolPermissionPolicy(mode=resolved_mode)`); src/paa/coder/permissions.py:174-185, 232–237, 263–265; correct contrast: src/paa/coder/agent.py:255
- Root cause: the facade's policy is built with the default `mutating_tools=_MUTATING_TOOLS`. None of `submit_task`, `run_task`, `remember_fact` matches any of the ten globs (`write* edit* bash* shell* apply_patch* *delete* *write* send_* *_commit* git_stage*`), so `_is_mutating()` is False for all three, and PLAN mode's mode-default (`permissions.py:263-265`) returns **ALLOW** ("plan mode allows read-only tools").
- Trigger: `paa pipeline run coder.tool-loop --mode plan "…"` (mode is operator-selectable, cli/pipeline.py:261-263) with a model that emits `run_task`/`submit_task`/`remember_fact`.
- Expected: PLAN refuses every tool that changes runtime state; `docs/coder-agent.md` states "`--mode plan` has to mean *this* runtime does not change", and `MUTATING_RUNTIME_TOOLS` exists precisely for this (agent.py:71-82).
- Actual: on the pipeline door, a plan-mode run can submit tasks, drive them to terminal state (`run_task` executes work), and write long-term memory — all auto-allowed. The same door also omits the `allow=[*READ_ONLY_TOOLS]` standing allow (agent.py:253), so ASK prompts for `check_runtime` (friction) while allowing the state-changers above in PLAN — the inverse of the intended posture.
- Impact: the plan-mode guarantee — the one mode advertised as read-only — is broken on the fallback coding pipeline door. This is the coder-side confirmation of wave-1 **F-05-02** (agent-05): the bug is real, and here is the concrete production construction site that omits the tuple (`cli/pipeline.py:587`); `src/paa/recorder/proxy.py:128` and `cli/acp.py:177` build policies the same way for their own tool sets (out-of-scope observations).
- Recommended fix: extract a shared `build_coder_policy(mode, allow, deny)` helper next to `MUTATING_RUNTIME_TOOLS` and use it in both `agent.py:244` and `cli/pipeline.py:587`; add a coverage lock test that introspects the facade's policy the way `tests/coder/test_new_integration.py:100-131` does for the agent's.
- Missing test: a policy-matrix test over the pipeline door's facade policy (`PLAN denies the nine mutating names; ASK prompts only for them`) — `test_new_integration.py` pins only the policy `CoderAgent.build` constructs.

### [F-16-03] `Session.resume` crashes on a torn final transcript line — a crash mid-turn makes the session unresumable
- Severity: Medium
- Confidence: confirmed
- Category: correctness / reliability
- Component: coder/session.py
- Location: src/paa/coder/session.py:215-221 (`Session.resume` → `Turn.from_json`), :54–81 (`Turn.from_json` → `json.loads`); contrast :299–324 (`_last_turn_created_at` explicitly tolerates torn lines "because a crash can leave a torn final line")
- Root cause: `append` writes one JSON line without fsync (`src/paa/coder/session.py:104-109`); a crash between writes can truncate the final line. `Session.resume` replays every non-empty line through `Turn.from_json`, and `json.loads` on a torn line raises `JSONDecodeError`, which nothing catches — `--resume`/`--continue` die with a traceback. The module's own recency reader treats exactly this situation as normal ("a line that does not parse is skipped rather than raised", src/paa/coder/session.py:299-303), and the module docstring promises "A crash loses at most the turn in flight, never the history, and resume is a straight replay of the file" (src/paa/coder/session.py:8-12).
- Trigger: any hard kill (power loss, `kill -9`, OOM) while a turn line is partially written; then `paa agent --resume <id>` or `--continue`.
- Expected: resume replays the good prefix, drops (or repairs) the torn tail, and the session is usable — consistent with the recency reader's contract.
- Actual: `Session.resume` raises; the operator's only remedy is hand-editing `$PAA_HOME/sessions/<id>.jsonl`. Recovery of the loop after a mid-session crash — the invariant "Coder loop is recoverable" — fails at exactly the crash it is designed for. (`Turn.from_json` also raises on an unknown future `role` value, src/paa/coder/session.py:73 — same forward-compat exposure.)
- Impact: the primary crash-recovery entry point is broken for the crash shape its own docs describe; `--continue` (newest session) is likewise poisoned because it resolves to the torn transcript.
- Recommended fix: in `Session.resume`, skip a final line that fails to parse (log it, mirroring `_last_turn_created_at`), or truncate the file at the last good line on first resume; catch `ValueError`/`KeyError` per line with a logged warning.
- Missing test: `Session.resume` after appending a torn line — `tests/coder/test_agent.py:319` covers only the recency reader, and `test_session_and_commands.py:38` never simulates a torn write.

### [F-16-04] No verification gate anywhere: the coding fallback reports COMPLETED on the model's word alone
- Severity: Medium
- Confidence: confirmed
- Category: correctness / honesty (verification evidence)
- Component: coder/loop.py, coder/pipeline.py, coder/model_adapter.py
- Location: src/paa/coder/loop.py:177-191 (`is_final` ⇒ `model_finished`); src/paa/coder/pipeline.py:685-698 (empty `tool_calls` ⇒ `PipelineStatus.COMPLETED`); src/paa/coder/model_adapter.py:220-243 (malformed turn degrades to "no tool calls" — read as finished)
- Root cause: the loop's only success condition is the model emitting a turn without tool calls. Nothing requires that any test/verification command ran, that `bash` exited 0, or that the ledger attests any check; a run that edited code and never ran a test is indistinguishable from a verified one at the `PipelineResult` level. Compounding it, `RouterToolCallingModel._to_turn` deliberately degrades an unreadable provider response (wrong types, missing fields) to a zero-tool-call turn, which the loop returns as `stopped_reason="model_finished"` with whatever partial text survived — an unparseable model turn and a deliberate finish are the same success.
- Trigger: `paa pipeline run coder.tool-loop` (the CODING_FALLBACK consumed by `chat/extensions.py:371-392` when no harness is attached) with a model that answers "done" after writing an untested patch — or a provider that returns garbage once.
- Expected: for the interactive `paa agent` door, "model finished" is a legitimate success (operator watches). For the *pipeline* door, the invariant "Verification evidence reflects what actually ran" has no mechanism: `metrics` (`src/paa/coder/pipeline.py:733-743`) count calls but carry no verification signal, and `docs/coder-agent.md`'s known-limitations list does not record this gap.
- Actual: `PipelineStatus.COMPLETED` with `stopped_reason=model_finished` is emitted regardless of what was verified; the malformed-turn case produces the same status with empty text.
- Impact: an orchestrator/chat flow acting on the fallback's COMPLETED can take unverified code as done; the ledger cannot distinguish "verified" from "model said done". (Not High because the registry/ADR framing positions this loop as the deliberately-small fallback and the CLI surfaces `stopped_reason` to a human — but the pipeline status is machine-consumed.)
- Recommended fix: at minimum record verification honesty in metrics (`tests_run`, `last_bash_exit_code`) or gate `COMPLETED` behind a configurable `require_verification_command` param; separately, have `_to_turn`/the loop distinguish "model produced nothing usable" (`stopped_reason="model_unreadable"`, non-success) from a deliberate final answer.
- Missing test: a pipeline test asserting a run whose scripted model finishes without ever calling a verification tool does not report a "verified"-grade result — nothing today exercises `stopped_reason` semantics for the empty/malformed turn at the pipeline level.

### [F-16-05] `paa agent` exits 0 when the loop stops unfinished (max_steps / token budget)
- Severity: Low
- Confidence: confirmed
- Category: ux / correctness
- Component: cli/coder.py
- Location: src/paa/cli/coder.py:246-259 (result printed; only `except PaaError` ⇒ `Exit(1)`)
- Root cause: `LoopResult.stopped_reason` (`max_steps_reached`, `token_budget_exhausted`) is printed as a dim footnote but does not influence the process exit code; only a raised `PaaError` exits non-zero.
- Trigger: unattended `paa agent --yes --mode bypass --max-steps 5 "fix the failing tests"` that burns its step budget.
- Expected: automation driving `paa agent` should be able to distinguish "finished" from "stopped mid-task"; exit status is the standard channel.
- Actual: exit 0 in both cases; `final_text` may be empty ("(no final text)").
- Impact: scripted/cron use of the agent treats a truncated run as success. Interactive use is unaffected (the reason is on screen).
- Recommended fix: exit 1 (or a distinct code) when `stopped_reason != "model_finished"`, keeping the transcript line.
- Missing test: a CLI test asserting the exit code for a scripted model that never finishes within `max_steps`.

### [F-16-06] Hook contract gaps: USER_PROMPT_SUBMIT block is discarded; four hook events can never fire
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: coder/loop.py, coder/pipeline.py, coder/hooks.py
- Location: src/paa/coder/loop.py:163-169 and src/paa/coder/pipeline.py:283-289 (both discard the `HookResult` of `USER_PROMPT_SUBMIT`); src/paa/coder/hooks.py:36-45 (`SESSION_START`, `SESSION_END`, `STOP`, `SUBAGENT_STOP` defined); the only `fire` call sites in the package are src/paa/coder/loop.py:163, 235, 313 and src/paa/coder/pipeline.py:318, 448, 510
- Root cause: `HookRegistry.fire` returns a blocking `HookResult`, and hooks.py:95-107 documents block semantics ("the first one that returns block=True stops the action"); but for `USER_PROMPT_SUBMIT` both the loop and the facade ignore the returned block, so a hook that tries to suppress a prompt has no effect. Conversely `SESSION_START`/`SESSION_END`/`STOP`/`SUBAGENT_STOP` are registerable events with no emitter anywhere in `paa.coder` — an operator hook registered for them silently never runs.
- Trigger: registering `HookEvent.USER_PROMPT_SUBMIT` returning `block=True`, or any hook on the four dead events, via `CoderAgent.build(hooks=…)` (agent.py:202-204 registers whatever pairs are passed).
- Expected: a block at a supported event blocks, and every registerable event fires somewhere.
- Actual: prompt-run proceeds; dead events never fire. No error, no warning.
- Impact: an operator's policy hook can be silently inert — the failure direction for an enforcement mechanism is open, not closed. (The fail-open on a *raising* hook is documented at hooks.py:102-107; these two gaps are different — the contract is not merely fail-open, it is disconnected.)
- Recommended fix: either honour the block for `USER_PROMPT_SUBMIT` (feed a refusal back / skip the run) or refuse registration of events the loop does not fire; fire `SESSION_START`/`SESSION_END` in `CoderAgent.build`/`close` or delete the members until wired.
- Missing test: a hook-registry test asserting every `HookEvent` member has at least one production `fire` site, and a loop test asserting a blocking prompt hook's observable effect.

### [F-16-07] `CODER_SESSION_STARTED` / `CODER_SESSION_ENDED` have no production emitter
- Severity: Low
- Confidence: confirmed
- Category: consistency
- Component: coder/agent.py, core/types.py, ledger/recovery.py
- Location: src/paa/core/types.py:252-257 (event types); src/paa/coder/loop.py:436-438 ("Session start/end … are emitted by the composition root that builds the agent"); src/paa/coder/agent.py:119-277 and src/paa/cli/coder.py:145-275 (no emission anywhere); consumers at src/paa/ledger/recovery.py:372-384 and src/paa/ledger/replay.py:286-295, 490–495
- Root cause: ADR-0046's eight-event coder vocabulary assigns the session bookends to the composition root; `CoderAgent.build` (the only composition root) emits neither, nor does the CLI. The types are exercised only by tests that hand-build events (`tests/coder/test_recovery_chaos.py:372,445`).
- Trigger: any `paa agent` run.
- Expected: the session's lineage carries STARTED/ENDED bookends so a ledger reader can see session boundaries, and recovery's coder-lineage exemption has its full vocabulary in real data.
- Actual: a session's TOOL_CALL_* rows appear with no session-start/end record; the boundary is implicit only via the recovery-note mechanism.
- Impact: mostly audit-readability; functionally benign today because `TOOL_CALL_*` alone already keeps a lineage coder-exempt (`recovery.py:372-384`). But the frozen comment in `loop.py` describes behaviour that does not exist — a drift trap for the next editor.
- Recommended fix: emit both events in `CoderAgent.build`/`close` (or at the CLI), or amend the loop.py protocol comment to "not implemented".
- Missing test: an integration test asserting the session lineage's first/last coder rows are STARTED/ENDED.

### [F-16-08] A `journal.before` failure aborts the whole run with a non-`PaaError` traceback
- Severity: Low
- Confidence: likely
- Category: reliability / ux
- Component: coder/loop.py, coder/pipeline.py, cli/coder.py
- Location: src/paa/coder/loop.py:255-256 (`await self._journal.before(journal_ctx)` sits before/outside the try at :266); src/paa/coder/pipeline.py:462-464 (same shape in `use_skill`); src/paa/cli/coder.py:253-259 (CLI catches only `PaaError`)
- Root cause: fail-closed is the design ("If the journal refuses … it raises and the tool does not execute", src/paa/coder/loop.py:251-254), but the raise is deliberately uncaught — a `ValueError` from `_validate_ids`/`_blobbed` (src/paa/coder/journal.py:127-145, 413–432) or any ledger fault from `LedgerStore.append` propagates out of `AgentLoop.run`/`facade.use_skill` and kills the run. The CLI's only handler is `except PaaError`, so the operator sees a raw traceback rather than the structured failure rendering every other failure gets.
- Trigger: a ledger write fault at the exact PROPOSED moment (disk-full, DB closed by an external actor); `_blobbed`'s ValueError is reachable only with a journal built without a blob store and an oversized payload (possible for test/caller-supplied journals; agent.py:230-239 always supplies one).
- Expected: the run stops (fail-closed is right) but reports the cause the way a model-router failure does — one rendered error and exit 1.
- Actual: `ValueError`/storage exception surfaces as a Python traceback.
- Impact: operator-facing diagnosis only; no wrong-state risk (the tool did not execute, and PROPOSED-without-outcome is recoverable by design).
- Recommended fix: wrap the `journal.before` call in a `PaaError` (e.g. `tool_call_not_journalled`) at the loop, or add a catch-all render at the CLI boundary.
- Missing test: a loop test with a journal whose `before` raises, asserting the surfaced error type and that no tool executed.

### [F-16-09] `CoderLoopFacade` mints an `AgentContext` with empty metadata while holding a workspace — the F-02-01 propagation hole exists on this minting site too
- Severity: Low (latent — nothing consumes it today)
- Confidence: confirmed
- Category: consistency
- Component: coder/pipeline.py facade
- Location: src/paa/coder/pipeline.py:164, 178, 184–190 (`workspace` stored only as `self._workspace`; `AgentContext(...)` with default empty `metadata`); consumer pattern at src/paa/agents/reasoning.py:459 (`ctx.metadata.get("workspace_path", ".")`)
- Root cause: the facade keeps `workspace` solely for `compute_persisted_intent` (`src/paa/coder/pipeline.py:636-638`) and builds its `AgentContext` without it. Any future consumer reading `agent_ctx.metadata["workspace_path"]` off this facade (the way `reasoning.py`'s sandbox step does off its contexts) falls back to `"."` — the process CWD — exactly the mechanism wave-1 recorded as F-02-01.
- Trigger: wiring a delegating/worker stage under the coder facade's `agent_ctx`, with `workspace` set.
- Expected: the facade that knows the jailed tree propagates it in the context it mints.
- Actual: `metadata` is `{}`; `session_id` is also hardwired `None` (`src/paa/coder/pipeline.py:221, 205–206`) though the facade holds a real session.
- Impact: latent; recorded as the coder-side confirmation that F-02-01's root cause (workspace never put into `AgentContext.metadata`) is a pattern across minting sites, not a one-off in the worker path.
- Recommended fix: set `metadata={"workspace_path": str(self._workspace.root)}` when `self._workspace` is not None (and pass the session id), or delete the unused `agent_ctx` surface until consumed.
- Missing test: a facade test asserting `facade.agent_ctx.metadata["workspace_path"] == str(ws.root)` for a workspace-bound facade.

### [F-16-10] Git integrity gate residuals: probe-vs-act window and a possible worktree-config blind spot
- Severity: Low
- Confidence: suspected (needs a git-behaviour test to settle)
- Category: security
- Component: coder/git_integrity.py, coder/git_tools.py
- Location: src/paa/coder/git_integrity.py:167-227 (gate runs once per call, before the verb); src/paa/coder/git_tools.py:283 (only `core.fsmonitor` force-disabled in-code), :186–189 (env hardening); deny table :41–87 (no `extensions.*` entries)
- Root cause: (a) **Window.** The gate probes config, then the verb runs as a second process. A concurrent writer of `.git/config` (another agent's `bash`, a hostile daemon) can install `filter.<x>.clean` / `diff.<x>.command` / `core.pager` in the window between probe and `git add`/`git diff`; only `core.fsmonitor` is neutralised in that window by the forced `-c`. ADR-0047 §6 acknowledges exactly this for fsmonitor; the same window exists for every other key and is not discussed. Within one loop, tool calls are sequential, so the window is only exploitable by a second process sharing the workspace. (b) **Worktree config.** `git config --local --list` may not list `.git/worktrees/<id>/config.worktree` (read when `extensions.worktreeConfig` is set); that file is bash-writable, `extensions.worktreeconfig` itself matches no deny rule (last segment `worktreeconfig`, no prefix match), and a filter driver defined only there would run on `git add` while the probe reports clean. I could not verify git's exact `--local`-listing behaviour without running a crafted repo (outside this audit's read-only tooling rules).
- Trigger: two agents (or an agent + an external process) sharing one workspace; or a repo with `extensions.worktreeConfig=true` plus a per-worktree filter definition.
- Expected: "the repository's local config is probed … Any match raises" (git_integrity.py:10-12) holds for the config git will actually read at verb time.
- Actual: probe-and-act are not atomic; worktree config is unclassified (suspected).
- Impact: narrow (needs a concurrent local writer or an unusual extension), but the ADR's honesty line ("refuse, never execute") has these two seams unstated.
- Recommended fix: re-probe after the verb and journal a mismatch (detect-and-record, since prevention without locking is impossible); add `extensions.worktreeconfig` to the deny table (refusing a worktree-config repo fails safe) once the listing behaviour is confirmed; add a git-behaviour test with a crafted `config.worktree`.
- Missing test: a concurrency test (gate probe racing a config writer) and a `config.worktree` fixture test in `tests/coder/test_git_integrity.py`.

### [F-16-11] `FsWriteSession.journals` / `rollback_all` have no production caller
- Severity: Nit
- Confidence: confirmed
- Category: dead code / docs
- Component: coder/fs_write_tools.py
- Location: src/paa/coder/fs_write_tools.py:108-147 (`FsWriteSession`, `record`, `rollback_all`); the only `rollback` call in src is the applier's internal unwind (`validation/patch.py:747`); `rollback_all` callers are tests only (`tests/coder/test_fs_write_tools.py:175-182`)
- Root cause: the module docstring says the session journal list is "the recoverable record" until "Ledger persistence of the `patch_sha256` is Wave 2" — but Wave 2 shipped (`LedgerToolJournal` persists intent, and `compute_persisted_intent` records `patch_sha256` for `apply_patch`), and nothing in production reads or unwinds the in-memory list. It is lost on every crash, so it cannot be the recovery record its docstring claims.
- Trigger: reading the recovery story for file edits.
- Expected: either a consumer (an operator command to unwind a session's patches) or a docstring that names the ledger as the record.
- Actual: dead-but-documented state, with a stale claim.
- Impact: confusion risk only; two-agent rollback hazards (a stale `rollback_all` clobbering a newer concurrent write) are unreachable because nothing calls it.
- Recommended fix: reword the docstring to name the ledger as the record, or wire `rollback_all` into an operator command with a prior-hash re-check per file.
- Missing test: n/a (doc fix).

### [F-16-12] `git_commit` reports HEAD via a second `rev-parse` that can race
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: coder/git_tools.py
- Location: src/paa/coder/git_tools.py:743-764
- Root cause: after a successful commit, the tool runs `git rev-parse HEAD` in a separate process; a concurrent commit (two agents on one repo) can move HEAD between the two invocations, and the payload's `commit` field then names a commit the tool did not create. The code comments only about the near-impossible OSError case, not the race.
- Trigger: concurrent committers on the same repository.
- Expected: the created commit sha should come from the commit invocation itself (e.g. a `%H`-bearing porcelain format), not a second process.
- Actual: `commit` may misattribute.
- Impact: cosmetic misattribution in the tool payload (git's own history is the real record; the ledger row hashes the tool *result string*, not repo state).
- Recommended fix: use `git commit --porcelain` / a `%H`-bearing format to get the created sha in one process.
- Missing test: hard to test deterministically; document instead.

## Tests inspected

Read in full or in relevant part: `tests/coder/test_recovery_chaos.py` (851 — classification matrix, sweep idempotence, kill/reopen simulation, resume-note injection and per-state guidance, bound-eviction ordering), `tests/coder/test_new_integration.py` (307 — mutating-coverage lock, read-only union pin, PLAN/ASK/BYPASS policy matrix, build-merge regressions), `tests/coder/test_session_and_commands.py` (124), `tests/coder/test_agent.py` (369 — CLI validations, newest-transcript selection incl. torn-line recency). Test-name inventory for the remaining fourteen: `test_loop.py` (final ends loop, denied-not-fatal, hooks modify/block, max_steps), `test_cancellation.py` (cancel journals FAILED + re-raises, bash re-raises promptly), `test_journal.py` (golden payloads, dedupe, id validation, intent hashing, isolation attestation, secret previews), `test_blobbing.py` (8 KB threshold, CAS round-trip, tamper), `test_secret_hygiene.py` (canary-live, child-env allowlist, protected-path denials clean), `test_fs_write_tools.py` (exact bytes, CRLF/BOM, jail/protected refusals, oversized refusals, rollback), `test_fs_read_tools.py`, `test_shell_tools.py` (argv shape, timeout caps + process-tree kill, combined cap, honest preflight), `test_git_tools.py` (real git on temp repos: root checks, protected/pathspec refusals, hostile-input flag-smuggling), `test_git_integrity.py` (deny-table classes, bounded refusal, unreadable-config refusal, attributes scan, forced fsmonitor flag), `test_git_host_exec_gate.py` (fsmonitor/clean-filter/commit-hook not executed), `test_runtime_tools.py` (catalogue, cold-lake ADR-0022 suite incl. daemon-no-reprocess), `test_permissions.py`, `test_model_adapter.py`.

Coverage gaps recorded as findings: no test pins the CLI pipeline door's facade wiring (journal/policy) — F-16-01/F-16-02's missing tests; no `Session.resume`-after-torn-line test — F-16-03; no `stopped_reason`/exit-code semantics test — F-16-04/F-16-05; no hook-event coverage lock — F-16-06; no session-bookend emission test — F-16-07. Everything else in the coder surface is tested against real implementations (real ledger, real sandbox, real git), per the `CoderAgent.build(settings, model=ScriptedModel(...))` pattern in `docs/coder-agent.md`.

## Conclusions

- **Can the loop report success without verification passing? Yes — by construction.** Both doors return success on the model's word: `model_finished` (src/paa/coder/loop.py:183-191) / `PipelineStatus.COMPLETED` (src/paa/coder/pipeline.py:690-698), with no requirement that any check ran, and a malformed model turn collapses into the same success (F-16-04). This is the single most important behavioural answer of this audit.
- **Cross-reference confirmations.** (a) **F-05-02 (agent-05) confirmed** with production evidence: `cli/pipeline.py:587` builds the coder-loop facade's policy without `MUTATING_RUNTIME_TOOLS`, so PLAN auto-allows `submit_task`/`run_task`/`remember_fact` (F-16-02); the `paa agent` door is correct (agent.py:255) and is pinned by `test_new_integration.py`. (b) **F-02-01 (agent-02) mechanism confirmed on a second minting site**: the coder facade holds a workspace and still mints `AgentContext` with empty `metadata` (src/paa/coder/pipeline.py:219-225), while the consumer pattern `metadata.get("workspace_path", ".")` lives at `agents/reasoning.py:459` (F-16-09). The coder loop itself does *not* run worker sandbox steps — it jails via its own tools — so F-02-01's blast radius on the coder path is via delegated/submitted work, not `use_skill`.
- **Recovery story is strong where it is wired.** The ledger-before-side-effect journal, the interrupted-call sweep, D-6 never-auto-repeat for UNKNOWN (shell/git/apply_patch), and the resume note's applied/not_applied/unknown guidance (with an idempotent note) form a genuinely recoverable loop for `paa agent`. The crash-after-patch-before-test-results scenario lands honestly: the patch reads UNKNOWN ("inspect, never assume"), the test run (bash) reads UNKNOWN — nothing auto-repeats. The two soft spots are the torn-transcript resume crash (F-16-03) and the fact that enforcement on resume is advisory (the note says "do not re-run"; nothing mechanically prevents it). That advisory posture is the documented D-6 trade-off, verified but not counted as a defect: the tools' own stale-prior refusals make blind retries of edits fail loudly rather than double-apply, and bash is exactly the tool the note marks most dangerous.
- **The pipeline door is the weak seam.** The same loop, tools and journal code behave correctly behind `CoderAgent.build`, but `_run_coder_pipeline` does not wire the journal (F-16-01) and builds the policy without the mutating tuple (F-16-02) — both are "the new door forgot the composition root's wiring", and neither has a test, while the agent door has locks.
- **Workspace and write tools hold up.** One jail (`workspace.py`), resolve-before-compare, protected set after jail, applied before every fs/git tool and every patch-plan entry (`fs_write_tools.py:539-540`); all writes go through dry-run → prior-hash re-verify at apply → atomic replace with fsync → unwind-on-failure; read tools cap, mark truncation, never follow symlinked dirs. Exit-code honesty in `bash` (non-zero is a value, not a fault) is right. The accepted residual (documented, not a defect): a shell script can reach protected paths, stated in the payload (`PROTECTED_PATHS_ENFORCED=False`), the tool description, and the operator prompt (`cli/coder.py:412-430`).
- **Git integrity gate is solid for its stated threat model.** Fixed argv, deny-table + last-segment default-refuse, key-not-value refusals, unreadable-config refusal, identity gate, hooks dead by forced empty `hooksPath`, fsmonitor force-disabled, `GIT_*` stripped from the child env; tested against real git. Residuals: the probe-vs-act window and the worktree-config question (F-16-10, suspected). On the adversarial question "can a fabricated git result pass the gate": within the loop, the model cannot fabricate tool results — the loop records what the tool returned and the gate probes the repo before git runs — so a *fabricated result* is not reachable; the reachable seams are the two timing/coverage residuals above.
- **Memory writes (ADR-0022): replay-safe, yes; mandate-scoped, no.** `remember_fact` is idempotent on the assertion digest, claim-scoped exactly as the ADR specifies, releases on failure, and reports honest pending/quarantine states — verified against `runtime_tools.py:540-739` and its test suite. There is no mandate scoping anywhere in the write path (the fact rows are global; the CLI's `MANDATE_GRANTED` record names the session but nothing scopes facts to it), which ADR-0022 does not require — recorded under Unresolved rather than as a finding.
- **Three journals, low divergence risk where the join is honest.** Transcript (pre-hook args), ledger `TOOL_CALL_*` (post-hook args + intent), pipeline `CallJournal` — the resume join matches ledger post-hook hashes against transcript pre-hook args, which equals a no-op match when no hook redacts and an honest UNKNOWN when one does (agent.py:296-301). The real divergence risk is operational: the pipeline door writes no `TOOL_CALL_*` rows at all (F-16-01), so on that door the "coder journal" leg is absent, not divergent.

## Unresolved concerns

1. **Worktree config vs the gate (F-16-10b)**: needs a git-behaviour experiment (`extensions.worktreeConfig=true` + `config.worktree` filter driver + `git config --local --list`) to confirm or refute; the fix direction differs depending on whether `--local` lists it.
2. **Recorder/ACP policy construction**: `src/paa/recorder/proxy.py:128` and `src/paa/cli/acp.py:177` also build `ToolPermissionPolicy` without `mutating_tools` — their tool surfaces differ from the coder's, so the blast radius is theirs to assess (proxy replays a recorded policy; ACP gates its own tool set). Flagged for the owning agents; not counted here.
3. **Mandate scoping of coder memory writes**: `remember_fact` has no mandate/lineage scoping (facts are global; the CLI's `MANDATE_GRANTED` record on its own lineage names the session but nothing enforces fact scope against it). ADR-0022 does not require it; if the runtime's mandate model expects memory to be scoped, that is a cross-module decision for the memory/mandate owners.
4. **Chat-door facade**: `chat/extensions.py` resolves `coder.tool-loop` for `kind: coding` skills and journals the selection, but I found no production site that *runs* that pipeline from the chat surface; whether the chat dispatcher (another agent's scope) constructs its own `CoderLoopFacade` — and whether it repeats F-16-01/F-16-02 — could not be traced from the coder side.
5. **Scenario J (attested change bundle)**: `paa record`'s change-bundle claims-vs-reality lives in `recorder/`/`attest/` (H3.1 roadmap), outside `coder/`; the coder-side input to that story (ledger intent rows) is audited above, but the bundle itself is not.
6. **`Session.window()` post-compaction resume**: compaction rebuilds the in-memory list as `[summary, *tail]` and appends the summary to disk (`src/paa/coder/session.py:151-165`); a resume replays summary + originals, so `window()` on a resumed compacted session can differ from the live one. Traced only shallowly; left to the session owner.
