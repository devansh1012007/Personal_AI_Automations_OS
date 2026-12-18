# Brief — W1-IMPL-01 (implementer, DEEP) · wave 1 · run 20261215-p1-make-undo-real

## 1. Role and mission
Build the effect producers (T-101 = plan P-101 + P-102 under ONE schema bump): make the coder's file tools capture prior state and attach effects to the journaled calls so `paa rollback` finally has something to compensate, add the `file_delete` and `workspace_drift` effect kinds with honest compensations, and carry effects through recovery's sweep. Why it matters: the product claims rollback; the machinery exists; nothing feeds it. Failure looks like: an effect recorded AFTER the mutation (the ledger-before-side-effect rule broken), a schema bump that breaks the hash chain or replay totality, or old events no longer replaying identically.

## 2. Required reading (in this order)
1. `docs/agent-ops/archive/20261215-p1-make-undo-real/templates/STANDING-ORDERS.md` (binding)
2. `.opencode/skills/paa-ledger-event/SKILL.md` (binding — this change is squarely in its trigger set) + `.opencode/skills/paa-coder-agent/SKILL.md`
3. `docs/agent-ops/archive/20261215-p1-make-undo-real/00-mission.md`
4. **Your build spec: `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w0-investigation/W0-INV-01-coder-effects.md` — §1 (producer wiring, ordering invariant, crash windows) and §2.2 (the schema-bump build spec) IN FULL, plus §2.3 (the golden/property blast radius) and §3 (P-103's workspace_drift design — you implement the KIND + the payload fields; the shell-tool instrumentation itself is W2-IMPL-01's, NOT yours)**. The build spec is verified against HEAD and includes the version-axes table, field additions, CompensationSpec v2 invariant table, OwnerRef discriminator, the effect-id collision fix (`effect_id_for_tool_call` — load-bearing), the registry state_version ordering fix, the `EFFECT_BEARING_EVENT_TYPES`/`OWNER_EVENT_TYPES` widenings, the `capture_prior_for_delete`/`apply_compensation` RECREATE arm/`apply_snapshot_compensation` additions, the writer table (before/after/close_interrupted_calls), and the old-events-replay-identically verification argument. Follow it; deviate only with evidence in your report.
5. The deep-dive requirement: write the D1 design-decision record (templates/report-deepdive-addendum.md) into your report BEFORE editing.
6. Report template: `templates/report-implementation.md` + addendum; `COMMS.md` (from the last WAVE-START).

## 3. Task and acceptance criteria
Implement the build spec. Anchors (verify each before editing):
- `src/paa/effects/spec.py`: `EFFECT_PAYLOAD_VERSION` 1→2; `EffectKind` gains FILE_DELETE + WORKSPACE_DRIFT; `CompensationAction` gains RECREATE + RESTORE_SNAPSHOT; `CompensationSpec` gains `prior_mode`/`manifest_ref`/`manifest_hash` with the build-spec's invariant table (mode stored as `st_mode & 0o7777`, never raw); `OwnerRef` gains optional `discriminator`; `OWNER_EVENT_TYPES` → {PIPELINE_CALL_COMPLETED, TOOL_CALL_COMPLETED, TOOL_CALL_FAILED}; `effect_id_for_tool_call` + the `__post_init__` branch; `from_payload` stays total and accepts v=1 forever.
- `src/paa/effects/files.py`: `capture_prior_for_delete` (refuses non-regular files like capture_prior's guard); `apply_compensation` RECREATE arm (jail → fetch → digest verify refuse-don't-guess → mkdir → write → chmod → idempotent outcomes); `apply_snapshot_compensation` (fetch manifest blob → verify hash → WorkspaceSnapshot.restore with `remove_extraneous=True`; backup tree at `<paa-home>/workspace-backups/<effect_id>` — never an absolute path in the payload).
- `src/paa/effects/registry.py`: `EFFECT_BEARING_EVENT_TYPES` widening; sort key `state_version` (not owner.seq) — verify the existing rollback goldens stay green (the investigation says they are state_version-ordered already).
- `src/paa/coder/journal.py`: `before`/`after` payloads v=2 with optional `effect` (+ shell pre-manifest fields when the ctx carries them); TOOL_CALL_DENIED stays effect-free.
- `src/paa/coder/fs_write_tools.py` + the loop seam (`src/paa/agents/loop.py`, frozen-ctx `dataclasses.replace` rule — zero ToolJournal protocol change): file tools capture prior bytes/mode BEFORE the mutation and set `ctx.effect`; ordering capture → PROPOSED(effect) → mutate → COMPLETED.
- `src/paa/coder/shell_tools.py`: ONLY the pre-call manifest capture into the ctx (`workspace_manifest_ref`/`workspace_manifest_hash` fields durable before the shell runs) — the post-run drift effect creation is W2-IMPL-01's; do not create drift effects here. If the build spec's §3 assigns post-run drift to the shell tool and you disagree after reading, implement only the pre-capture and note the boundary in your report — the Wave 2 brief resolves the rest.
- `src/paa/ledger/recovery.py`: `close_interrupted_calls` writes FAILED payload v=2 copying `effect` from PROPOSED (window-2 carry); sweep still settles exactly once.
- Tests per §2.3's blast radius: goldens for all four TOOL_CALL_* payloads at v=2; the replay-total Hypothesis property extended to the new kinds (file_delete/workspace_drift events fold without crashing); `EffectSpec.from_payload` v=1/v=2 round-trips; producer tests (a coder file tool run produces PROPOSED with effect → COMPLETED with the same effect; a delete produces a RECREATE compensation with bytes+mode); crash-window tests (kill between capture and mutation: no phantom effect; between mutation and COMPLETED: sweep carries the effect exactly once) following the existing chaos/recovery drill patterns; registry ordering test for a mixed facade lineage.

Acceptance criteria (measurable):
1. Every golden updated and green; the replay-total property extended and green (Hypothesis, no crash on any ordering).
2. Fail-first evidence: the new producer/kind tests RED before the code (capture verbatim), GREEN after.
3. An end-to-end coder-tool test: write → edit → delete files through the journal, then `effects_for_scope` returns the three effects newest-first (state_version order) with compensations that `apply_compensation` executes idempotently.
4. Old-events-replay argument verified by a test: a stored v=1 TOOL_CALL_COMPLETED payload replays identically after the bump (the build spec's §2.2 argument, made executable).
5. `pytest tests/ledger tests/effects tests/coder -q` green; ruff + mypy clean on touched files; docs/modules/effects.md updated in the same change (the skill requires it).

## 4. Ownership
WRITE-SET: `src/paa/effects/spec.py`, `src/paa/effects/files.py`, `src/paa/effects/registry.py`, `src/paa/coder/journal.py`, `src/paa/coder/fs_write_tools.py`, `src/paa/coder/shell_tools.py` (pre-capture only), `src/paa/ledger/recovery.py`, `src/paa/agents/loop.py` (ctx seam), `docs/modules/effects.md`, tests under `tests/ledger/`, `tests/effects/`, `tests/coder/`, your report `docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w1-impl/W1-IMPL-01-T-101.md` (mkdir -p), COMMS one-liners.
READ-ONLY: everything else — especially `src/paa/pipelines/**` (W1-IMPL-02's), `src/paa/cli/main.py`, README.md, push/fetch.

## 5. Parallel siblings this wave
W1-IMPL-02 owns `src/paa/pipelines/**`, `src/paa_pipeline/client.py`, `tests/pipelines/`, `docs/modules/pipelines.md`. Zero file overlap. Its design consumes only v1 effect kinds — you must NOT break `from_payload`'s totality or the v1 branch, or its mid-wave scoped tests will flake (standing orders §18 applies both ways). You cannot see each other's uncommitted work; commit green units promptly.

## 6. Skip list and known traps
- PIPELINE_CALL_* payload `v` stays 1 (frozen protocol — do not touch pipelines/**).
- No new EventType: file_delete/workspace_drift are KINDS. `canonical_json` untouched. ADR-0008 discriminators untouched.
- TOOL_CALL_DENIED never carries an effect; the registry must not read PROPOSED-only effects (window-1 phantom rule from the build spec).
- Mode is `st_mode & 0o7777`, never raw.
- The known dual-journal seq-collision hazard (facade + tool journal on one correlation) is SOLVED BY the `effect_id_for_tool_call` discriminator derivation + the registry state_version sort — implement both, do not "simplify" them away.
- The facade dual-journal out-of-plan discovery (W0-INV-01 §out-of-plan) — read it; your ordering fix is the mitigation; do not expand scope beyond it.

## 7. Environment and tests
Scoped checks only: `pytest tests/ledger tests/effects tests/coder -q` (plus focused names while iterating), ruff/mypy on touched files. python = `/home/z/my-project/venvs/paa/bin/python`. No full suite; no servers.

## 8. Deliverables
Report (ORCH-DIGEST + D1-D7 addendum) at the path above; start it early. Commits: focused code commits with trailers (Task: T-101 / Agent: W1-IMPL-01 / Wave: 1 / Report: <path>), explicit paths only, then a docs-only report commit listing code SHAs. NEVER push.
Final message ≤ 8 lines: STATUS | agent | task | report path | commit SHAs | blockers.
