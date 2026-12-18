# Brief — W1-IMPL-02 (implementer, DEEP) · wave 1 · run 20261215-p1-make-undo-real

## 1. Role and mission
Open the pipeline completion door to child-declared effects (T-104 = plan P-104): a pipeline child that mutates its workspace becomes honest in the effect ledger — declared `created` files gain compensable effects, declared `modified` files record honestly-irreversible rows, and anything pointing outside the workspace jail refuses the whole declare fail-closed. Why it matters: today both completion doors pass `effect=None`, the sandboxed adapter silently drops unknown result keys, and `paa rollback` finds nothing for a pipeline run. Failure looks like: unvalidated child-supplied data riding the ledger, a jail escape declared and recorded, or a broken frozen-protocol pin.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p1-make-undo-real/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-pipeline-change/SKILL.md` (binding: protocol frozen at `paa-pipeline/1`, additive-only — ADR-0055 §2 permits new optional methods/fields; D-6 check; docs/modules/pipelines.md must be updated) + `.opencode/skills/paa-ledger-event/SKILL.md`
3. `docs/agent-ops/archive/20261215-p1-make-undo-real/00-mission.md`
4. **Your build spec: `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w0-investigation/W0-INV-02-pipelines-rollback.md` — the P-104 block IN FULL (evidence 1-11, root cause, Option A design: host-side validator + host-minted specs, two shapes — the sandboxed one-shot extraction/validation and the RPC `ctx.effects.declare` journalled wire method; the v1 honesty rule: created→file_write/remove, modified→irreversible with reason; the scratch-workspace premise fix: `SandboxedPipelineRunner.workspace` constructor param; the D-6 interplay and the two-layer truth for docs; the fail-first test plan (1)-(10); the acceptance criteria 1-5)**. Follow Option A; deviate only with evidence.
5. Deep-dive requirement: write the D1 design-decision record (templates/report-deepdive-addendum.md) into your report BEFORE editing.
6. Report template: `templates/report-implementation.md` + addendum; `COMMS.md` (from the last WAVE-START).

## 3. Task and acceptance criteria
Implement Option A. Anchors (verify before editing — the investigation verified them at HEAD, confirm each):
- `src/paa/pipelines/sandboxed.py`: extract an optional bounded `effects` list from the child's parsed result (bound: ≤64 entries, path length capped); validate BEFORE `call_completed`; the recorded result shape stays exactly `{status, summary, metrics}` (the existing pin at tests/pipelines/test_sandboxed.py:186-190 must stay green); pass host-minted specs as `effect=` to the existing call at :276 (anchor the call symbol, not the number).
- `src/paa/pipelines/rpc_host.py`: new optional journalled wire method `ctx.effects.declare` (additive per ADR-0055; params `{seq?, effects: [...]}`; own seq; PROPOSED → validate → COMPLETED with the effect riding that row — owner-must-be-call trivially preserved). The `pipeline.run` reply stays effect-free.
- `src/paa/pipelines/effects_declare.py` (new): the ONE shared validator both doors import — dict shape, legal kind/action (`created`→file_write+remove; `modified`→irreversible with reason in v1), CompensationSpec-grade path validation (spec.py:125-161 rules — read them), jail enforcement via `resolve_workspace` + `assert_inside_workspace` (symlink-to-outside fails closed), bound enforcement; any violation → the WHOLE declare refused with a named reason (`DeclaredEffectRefused(reason=..., path=...)` / wire error), the door writes `call_failed` with the bounded reason, zero partial effect rows. Host mints every EffectSpec (child never supplies ids/owners).
- `src/paa_pipeline/client.py`: optional `effects` passthrough in the child SDK's final result (additive; today `_final_result` strips it).
- `SandboxedPipelineRunner` gains `workspace: Path | None = None` (scratch when None — the premise sub-fix; conformance + tests keep the default).
- Conformance: IF you add a seventh check (`declared-effects-validated` per the investigation §5), register it in `NAMED_CONFORMANCE_RUNNERS` with an honest pinned row — all six existing checks stay green. Otherwise document why not.
- Docs: `docs/modules/pipelines.md` documents the `effects` field + `ctx.effects.declare` with valid citations (docs-lock green — re-anchor anything your insertions shift); the ADR-0055 additive-compliance note (one paragraph in the module docstring or the ADR's conformance section — additive, no ADR edit unless needed); state the two-layer truth (the door does not cover unknown outcomes; D1's manifest layer backstops) rather than overclaiming.

Acceptance criteria (measurable):
1. The investigation's test plan (1)-(10) implemented and green, each with fail-first evidence (RED verbatim before the fix): child-declared created files gain compensable effects; out-of-jail/symlink-escape refuses the whole declare with `call_failed` + named reason; modified→irreversible with owner; wrong-call declare aborts; recorded result shape unchanged; `ctx.effects.declare` journals its own call; a child that never declares is byte-identical; SDK carries the field; hostile oversized declares bounded.
2. All pre-existing pins green: `pytest tests/pipelines/test_sandboxed.py tests/pipelines/test_rpc_host.py tests/effects/test_journal_door.py -q` unchanged.
3. `paa pipeline trace` shows declare rows; the acceptance-1 scenario verifiable end-to-end.
4. ruff + mypy clean on touched files; docs-lock green (`pytest tests/conventions/test_docs_references.py tests/conventions/test_markdown_links.py -q`).
5. All six existing conformance checks stay green (plus your honest seventh row if added).

## 4. Ownership
WRITE-SET: `src/paa/pipelines/sandboxed.py`, `src/paa/pipelines/rpc_host.py`, `src/paa/pipelines/effects_declare.py` (new), `src/paa_pipeline/client.py`, `src/paa/pipelines/conformance.py` (only if the seventh check), `tests/pipelines/test_sandboxed.py`, `tests/pipelines/test_rpc_host.py`, `tests/pipelines/test_effects_declare.py` (new), `docs/modules/pipelines.md`, your report `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w1-impl/W1-IMPL-02-T-104.md` (mkdir -p), COMMS one-liners.
READ-ONLY: everything else — especially `src/paa/effects/spec.py` (W1-IMPL-01's; you CONSUME `EffectSpec.for_call`/`CompensationSpec` path-validation rules as they exist, you do NOT change the schema or any kind), `src/paa/coder/**`, README.md, push/fetch.

## 5. Parallel siblings this wave
W1-IMPL-01 owns `src/paa/effects/{spec,files,registry}.py`, `src/paa/coder/**`, `src/paa/ledger/recovery.py`, `tests/{ledger,effects,coder}/`, `docs/modules/effects.md`. Zero file overlap. Your design consumes only the v1 kinds (FILE_WRITE/IRREVERSIBLE) whose semantics do not change — if a scoped test of yours fails because of their mid-wave edits, wait, retry once, then post FINDING (standing orders §18). Commit green units promptly.

## 6. Skip list and known traps
- Do NOT widen the recorded result shape (the `{status, summary, metrics}` pin) — effects ride the `effect` field, not `result_json`.
- Do NOT let the child supply effect ids or owners (host-minted only — the determinism invariant spec.py:309-332).
- No partial declares: one bad entry refuses the whole declare (a partially validated declare is a silently wrong ledger).
- PIPELINE_CALL_* payload `v` stays 1 — you only USE the door's existing `effect` parameter.
- The declared-effect blind spot for unknown outcomes is BY CONSTRUCTION (an effect must ride a completed row) — document the two-layer truth, do not paper over it.
- `capture` handshake over RPC is a listed follow-up, NOT v1 scope.

## 7. Environment and tests
Scoped checks only: `pytest tests/pipelines tests/effects/test_journal_door.py -q` (plus focused names), conventions docs-lock, ruff/mypy on touched files. python = `/home/z/my-project/venvs/paa/bin/python`. No full suite; no servers.

## 8. Deliverables
Report (ORCH-DIGEST + D1-D7 addendum) at the path above; start early. Commits: focused code commits with trailers (Task: T-104 / Agent: W1-IMPL-02 / Wave: 1 / Report: <path>), explicit paths only, then a docs-only report commit. NEVER push.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
