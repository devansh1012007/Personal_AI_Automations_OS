# W1-IMPL-205 — Implementation report · issue #205 (P1): critic rejection reason recorded nowhere; stdout-less step ends FAILED

Agent: W1-IMPL-205 (wave 1, task T-205) · worktree /home/z/my-project/work/wt/issue-205 · branch fix/205-critic-rejection-reason · base main @ 91283a9d (per CRITICAL CONTEXT UPDATE; the brief's 593ee0aa is stale).

> Handover note: the implementer (commits' `Agent: 4-d`) died after pushing the branch but before writing sections 3+ and creating the PR. Agent 4-k (task T-205-FINISH) verified the pushed work independently (tests, lint, types, conventions, reversal check), created PR #240, and wrote sections 3–10 below from the committed diffs and its own verification runs. Sections 1–2 are the implementer's verified evidence, kept verbatim.

<!-- ORCH-DIGEST:START -->
agent: 4-k finishing for W1-IMPL-205 | task: T-205 | status: DONE
code_commits: 169ba40d, cefe3bf2, d28c4eb6 | pr: 240
code_commits pushed to origin/fix/205-critic-rejection-reason (HEAD d28c4eb6 == remote, working tree clean)
files_changed: 41 | tests: added 12, changed 1 | scoped_run: pass
contracts_changed: additive payload keys on CRITIQUE_CONCLUDED/VALIDATION_FAILED (findings, source; VALIDATION_FAILED gains the critic's verdict instead of the hardcoded fallback); CriticReviewer message payload gains `step` | status_block_regen: yes (in d28c4eb6; re-verified current by 4-k — no further diff)
ownership_violations: none | deferred_dependencies: Stage 2 triple-rejection policy for stdout-less mutating steps (policy-gated; needs ADR + operator decision, per orchestrator §3 — not a code dependency)
confidence: high
<!-- ORCH-DIGEST:END -->

## 1. Task restated

Stage 1 only (orchestrator decision §3 of the brief): thread the critic's verdict/findings/source into the CRITIQUE_CONCLUDED and VALIDATION_FAILED payloads (bounded, canonical_json-safe, no new EventType, no schema change); make the deterministic empty-artifact refusal carry the engine's skip reasons (CriticValidatorAdapter); surface the reason in `paa run` / `paa status` / `paa ledger show`; give the critic model the step in its prompt (Option B companion). Stage 2 (triple-rejection policy for stdout-less mutating steps) is out of scope — policy-gated, needs an ADR.

## 2. Verification the problem exists (own evidence, against current code @ 91283a9d)

Re-verified every INV-205 path:line claim against current code before editing (drift noted where found):

- `src/paa/pipelines/builtin.py:947-960` — `VALIDATION_FAILED` payload is `{"step_index", "attempt", **(result.error or {"verdict": "FAIL_REJECT_RETRY"})}` — CONFIRMED (line numbers drifted ~0 vs report).
- `src/paa/pipelines/builtin.py:972-1012` — `_critique` extracts only `review.value.get("verdict")`; CRITIQUE_CONCLUDED payload is `{"step_index", "verdict"}` — CONFIRMED at :999-1011.
- `src/paa/agents/reasoning.py:288-335` — `CriticReviewer.handle` returns `{"verdict", "findings", "source"}`; `_prompt` (reasoning.py:351-357) renders only `STEP: {step_index}` — the model never sees the step's action/command — CONFIRMED.
- `src/paa/runtime.py:127-150` — `CriticValidatorAdapter.validate` forwards only failed checks' `to_payload()`; skipped checks never reach findings — CONFIRMED.
- `src/paa/validation/engine.py:261-272` — the honest empty-artifact rule (`checks_run` empty → FAIL, `failed_checks` empty) — CONFIRMED; test-pinned by `tests/validation/test_engine.py::test_an_artifact_with_nothing_to_check_does_not_pass` (now at :221-237, was reported :221-237 — no drift).
- `src/paa/cli/main.py:264-283` — `paa run` prints `phase:` only; `paa status` (:287-309) has no validation row — CONFIRMED.
- Worker output contract `src/paa/agents/reasoning.py:583-599` (`patch=result.stdout`) and adapter mapping `runtime.py:138-144` (`"" or None` → None) — CONFIRMED.

Drift found (noted per standing orders): none material in the code claims above; the docs file `docs/backend/request-lifecycle.md` cites `builtin.py:806/831/418/483` and `reasoning.py:431` which are stale on current main (real: `_execute_steps` at :903, re-project at :968, policy block emit at :880 region / `orchestrator.py:662-675` for EXECUTION_FAILED). The doc regeneration is part of the write-set.

## 3. Approach + per-file changes (4-k, from the committed diffs)

Option A + Option B exactly as INV-205 §4 recommended — no design deviation.

**`src/paa/pipelines/builtin.py`** (+130):
- `_critique` now returns the bounded, ledger-safe review mapping `{verdict, findings, source}` (or `None` when no critic is configured — the documented "skip critique" auto-pass stance) instead of a `bool`; `CRITIQUE_CONCLUDED` payload becomes `{step_index, verdict, source, findings}`.
- `VALIDATION_FAILED` splices the critic's answer when the worker succeeded and the worker's own `result.error` when it failed; the hardcoded `FAIL_REJECT_RETRY` fallback literal becomes the unreachable safety net.
- New module-level bounding machinery: `_ledger_safe` (non-JSON-safe values become truncated `str`; strings cut at 400 chars; lists/dicts capped at 8 items) and `_bounded_findings` (≤10 findings, accumulated canonical bytes kept under `_FINDINGS_BUDGET_BYTES = 6144` — under the ledger's 8 KiB `BLOB_THRESHOLD_BYTES`, so a rejection never becomes a cold-lake blob lookup). The budget is checked on the built list because that is the form the digest commits to.
- The `REVIEW_RESULT` message payload gains `"step": dict(step)`; the critique now runs only for a successful worker (a failed worker's own error is the reason worth recording).

**`src/paa/agents/reasoning.py`** (+36): `CriticReviewer._prompt` renders the step (action + command, each bounded to 300 chars) beside the output — the model can finally compare output to the intent the step stated. Docstring records why the prompt change is bounded.

**`src/paa/runtime.py`** (+24): `CriticValidatorAdapter.validate`, when a report fails with no failed-check findings, synthesises the refusal's accounting: `{"check": "artifact", "message": "no checks ran — the artifact enabled none (<engine skip reasons>)"}` — the same payload shape as the failed checks' `to_payload()`, so consumers see one vocabulary. The engine's honest empty-artifact rule itself is untouched.

**`src/paa/cli/main.py`** (+109): `paa run` prints `reason:` — the most recent `VALIDATION_FAILED` reason (new helpers `_rejection_reason`/`_last_validation_reason`/`_outcome_reason`), falling back to the task-level error message; `paa status` gains a `validation` row (verdict + most recent reason) when `validation_verdict` is set; `paa ledger show` names the most recent rejection after the mandate summary, in the "explain why it did that" view.

**`docs/backend/request-lifecycle.md`** (±81): documents the real payload shapes (CRITIQUE_CONCLUDED `{step_index, verdict, source, findings}`; the VALIDATION_FAILED splice; the REVIEW_RESULT message carrying the step); the phase-5 pseudocode names the "no checks ran" refusal's recorded reason; all of the file's path:line citations re-read and re-pointed.

**~30 other docs files + README.md**: the fix shifts lines in builtin.py/runtime.py/reasoning.py/cli/main.py, which left ~50 citations in other docs (and the docs-reference lock's `PINNED_ANCHORS`) landing on blank lines — each re-pointed to the same verified content (or to an unambiguous named anchor). README status block regenerated (170,371 lines; 10,075 tests).

**Tests** (see §5).

## 4. Blast radius checks (greps run by 4-k)

- `rg -n "^class Test"` over the four touched test files → the 5 new test classes located and enumerated (§5); no other test class was touched.
- `git diff 91283a9d..d28c4eb6 -- src | grep -c max_rejections` → 0: the dead `CriticReviewer.max_rejections` knob is untouched (correctly left as an INV-205 secondary finding, not silently wired).
- `rg -n "BLOB_THRESHOLD" src/paa/ledger/events.py` → `BLOB_THRESHOLD_BYTES: Final = 8192` (events.py:327), confirming the findings budget (6144) sits under the inline/blob boundary as claimed.
- No `EventType`, schema, or idempotency-key change appears in the diff (verified by reading the full src diff); old chains replay identically — the fold ignores unknown payload keys.
- Regression guards confirmed present and green: the pinned event-sequence/attempt tests and the honest empty-artifact rule test all ran inside the scoped suites and `tests/conventions`.

## 5. Tests (fail-before evidence — reversal check by 4-k)

12 new tests; **11 fail on the base commit and all 12 pass on the branch**. Reversal method: `git archive 91283a9d` extracted to a scratch sandbox, the four new/changed test files copied in, run with the same venv — no stash/reset/amend, the worktree untouched.

Failing on base (91283a9d), passing on the branch (d28c4eb6):
- `tests/pipelines/test_builtin.py::TestRejectionReasonRecording` — 4 of 5: CRITIQUE_CONCLUDED carries findings+source; VALIDATION_FAILED carries the critic's reason (not the fallback literal); `FAIL_ESCALATE` recorded verbatim; findings bounded and JSON-safe against a hostile 10k-finding / non-JSON-safe model answer.
- `tests/integration/test_end_to_end.py::TestRejectionReasonIntegrity::test_a_silent_mutating_step_records_its_refusal_reason` — the repro-style test (process sandbox, real runtime): a silent mutating step still ends FAILED — honestly unchanged, Stage 2 — but every VALIDATION_FAILED event carries a machine-readable refusal reason and the artifact stays intact.
- `tests/agents/test_reasoning.py::TestCriticPromptShowsTheStep` — the prompt names the step's action and command.
- `tests/agents/test_reasoning.py::TestCriticValidatorAdapterRefusalReason` — both: the empty-artifact refusal carries its skip reasons; the reason reaches the critic's own answer.
- `tests/cli/test_cli.py::TestFailureReasonSurfacing` — all 3: `paa run` prints the reason; `paa status` shows the validation row; `paa ledger show` names the rejection.

Passing on base *by design*: `TestRejectionReasonRecording::test_a_worker_failure_still_records_the_workers_own_error` — a regression guard for the worker-failure branch the fix deliberately leaves unchanged.

Changed (not added): `tests/conventions/test_docs_references.py` — `PINNED_ANCHORS` re-pointed after the line shifts (a red conventions gate otherwise; §7).

## 6. Long-run test answers (Source/Load/Hostile/Operability/Reversal)

- **Source (reversal):** §5 — 11/12 new tests fail on the base commit.
- **Load:** findings bounding holds under adversarial volume: ≤10 entries, ≤6144 canonical bytes (under the 8192-byte blob threshold), 400-char strings, capped containers — pinned by `test_findings_are_bounded_and_json_safe`.
- **Hostile:** a model returning non-JSON-safe finding values or 10k findings cannot break the event write — `_ledger_safe` coerces to truncated strings, `canonical_json` round-trips (same test).
- **Operability:** `paa run` / `paa status` / `paa ledger show` surface the recorded reason (3 CLI tests); the docs-reference conventions gate passes with the re-pointed citations; README status block current.
- **Reversal:** see Source; also the pinned event-sequence/attempt tests and the honest empty-artifact rule test pass unchanged on the branch — the fix changed payloads, not the state machine.

## 7. Commands run with results (4-k finalization pass, 2026-12-24, worktree clean @ d28c4eb6 == origin)

| Command | Result |
|---|---|
| `PYTHONPATH=src venv-dev/bin/python -m pytest tests/pipelines/test_builtin.py tests/integration/test_end_to_end.py -q` | **36 passed** (16 + 20), 0 failed |
| `venv-dev/bin/python -m ruff check src tests` | **All checks passed** (0 findings) |
| `MYPYPATH=src PYTHONPATH=src venv-dev/bin/python -m mypy src` | **Success: no issues found in 318 source files** |
| `PYTHONPATH=src venv-dev/bin/python -m pytest tests/conventions -q` | **87 passed, 0 skips, exit 0** (~10 min) |
| `PYTHONPATH=src venv-dev/bin/python scripts/status.py --write` | wrote block; **no diff** — already current from d28c4eb6, no commit needed |
| reversal check (§5 method) | **11 failed / 1 passed on base; 12/12 pass on branch** |
| `tools/bin/gh pr create …` | **PR #240** created with labels bug, priority: high, area: agents, ux |

## 8. Deviations

- Base commit: the brief said main @ 593ee0aa; the actual base is 91283a9d (CRITICAL CONTEXT UPDATE — already noted in §0 header; not a deviation of the work).
- The brief's `gh pr create` sketch had a doubled `--label --label "bug"`; the four required labels were passed individually (bug, priority: high, area: agents, ux) — same semantics.
- The pushed commits' trailers read `Agent: 4-d` (the implementer's id). Amending pushed history is forbidden; the trailers are accurate for who authored the code and are left as-is.
- No deviations from the WRITE-SET: every changed file is in INV-205 §5's write-set (src 4 files, docs, the named test files) — plus `tests/conventions/test_docs_references.py`, which is the conventions lock the brief itself mandates keeping green.

## 9. Out-of-scope findings (recorded for the orchestrator, none actioned here)

- Stage 2: the triple rejection of stdout-less mutating steps still occurs (by design) — the repro task ends FAILED, now with an inspectable reason. Evidence plumbing (WorkspaceSnapshot / checkpoint_manifest_hash emission), a NOT_EXAMINED verdict, and retry futility for deterministic refusals all need an ADR + operator decision.
- Secondary defects from INV-205 §2 left as follow-ups: the dead `CriticReviewer.max_rejections` knob; hardcoded `max_step_retries` (2); `checkpoint_manifest_hash` read by the fold but never emitted.
- The issue's other Expected bullet (task should not claim FAILED while the side effect is committed) is the same policy-gated Stage 2 ground.

## 10. Risks

- Payload growth on rejection events: bounded by construction (§6) — old chains replay identically; the idempotency key is unchanged.
- The critic prompt now carries the step text (bounded 300 chars): strictly more information to the model; prompt-sensitive behavior could shift, but the deterministic short-circuit path (the repro's path) is untouched.
- Docs path:line citations were re-pointed to the new line numbers; future edits will drift them again — the docs-reference conventions gate catches that, which is its job.
- PR CI: GitHub reports no checks on the branch as of PR creation (the orchestrator dispatches CI centrally); re-check before merge.
