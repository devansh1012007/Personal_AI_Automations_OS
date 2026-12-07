# Agent 16 Audit Summary — Coder Loop, Work Tools & Git Integrity

**Full report:** `agents/agent-16-coder-loop.md` (42,445 bytes) · **Skill:** `skills/agent-16-coder-loop/SKILL.md`

## Scope
Audit the router-backed coder loop end to end: planning, tool execution, workspace management, git integrity gate, hooks, and recoverability of the loop after crashes or partial success.

## Assigned primary scope
- src/paa/coder/ (permissions.py is agent-05's primary; model_adapter.py is agent-13's primary)
- tests/coder/

## Files reviewed (report lists ~32 referenced entries; exact list in full report)

## Findings summary
**Total: 12** — Low: 6, High: 2, Medium: 2, Nit: 2

## Key findings
- **F-16-01** — Pipeline CLI door runs the coder loop with no tool journal — TOOL_CALL_* rows never written there
- **F-16-02** — Pipeline CLI door policy omits MUTATING_RUNTIME_TOOLS — PLAN mode auto-allows submit_task/run_task/remember_fact
- **F-16-03** — `Session.resume` crashes on a torn final transcript line — a crash mid-turn makes the session unresumable
- **F-16-04** — No verification gate anywhere: the coding fallback reports COMPLETED on the model's word alone
- **F-16-05** — `paa agent` exits 0 when the loop stops unfinished (max_steps / token budget)
- **F-16-06** — Hook contract gaps: USER_PROMPT_SUBMIT block is discarded; four hook events can never fire
- **F-16-07** — `CODER_SESSION_STARTED` / `CODER_SESSION_ENDED` have no production emitter
- **F-16-08** — A `journal.before` failure aborts the whole run with a non-`PaaError` traceback
- **F-16-09** — `CoderLoopFacade` mints an `AgentContext` with empty metadata while holding a workspace — the F-02-01 propagation hole exists on this minting site too
- **F-16-10** — Git integrity gate residuals: probe-vs-act window and a possible worktree-config blind spot
- **F-16-11** — `FsWriteSession.journals` / `rollback_all` have no production caller
- **F-16-12** — `git_commit` reports HEAD via a second `rev-parse` that can race

## Tests inspected
Read in full or in relevant part: `tests/coder/test_recovery_chaos.py` (851 — classification matrix, sweep idempotence, kill/reopen simulation, resume-note injection and per-state guidance, bound-eviction ordering), `tests/coder/test_new_integration.py` (307 — mutating-coverage lock, read-only union pin, PLAN/ASK/BYPASS policy matrix, build-merge regressions), `tests/coder/test_session_and_commands.py` (124), `tests/coder/test_agent.py` (369 — CLI validations, newest-transcript selection incl. torn-line recency). Test-name inventory for the remaining fourteen: `test_loop.py` (final ends loop, denied-not-fatal, hooks modify/block, max_steps), `test_cancellation.py` (cancel journals FAILED + re-raises, bash re-raises promptly), `test_journal.py` (golden payloads, dedupe, id validation, inten...

## Conclusions
- **Can the loop report success without verification passing? Yes — by construction.** Both doors return success on the model's word: `model_finished` (src/paa/coder/loop.py:183-191) / `PipelineStatus.COMPLETED` (src/paa/coder/pipeline.py:690-698), with no requirement that any check ran, and a malformed model turn collapses into the same success (F-16-04). This is the single most important behavioural answer of this audit.
- **Cross-reference confirmations.** (a) **F-05-02 (agent-05) confirmed** with production evidence: `cli/pipeline.py:587` builds the coder-loop facade's policy without `MUTATING_RUNTIME_TOOLS`, so PLAN auto-allows `submit_task`/`run_task`/`remember_fact` (F-16-02); the `paa agent` door is correct (agent.py:255) and is pinned by `test_new_integration.py`. (b) **F-02-01 (agent-02) mechanism confirmed on a second minting site**: the coder facade holds a workspace and still mints `AgentContext` with empty `metadata` (src/paa/coder/pipeline.py:219-225), while the consumer pattern `metadata.get("workspace_path", ".")` lives at `agents/reasoning.py:451` (F-16-09). The coder loop itself does *not* run worker sandbox steps — it jails via its own tools — so F-02-01's blast radius on the coder path is via delegated/submitted work, not `use_skill`.
- **Recovery story is strong where it is wired.** The ledger-before-side-effect journal, the interrupted-call sweep, D-6 never-auto-repeat for UNKNOWN (shell/git/apply_patch), and the resume note's applied/not_applied/unknown guidance (with an idempotent note) form ...
