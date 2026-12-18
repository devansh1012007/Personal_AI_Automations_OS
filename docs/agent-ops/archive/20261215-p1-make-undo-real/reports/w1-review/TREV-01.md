# W1-TREV-01 — Independent test-quality review (wave 1, run 20261215-p1-make-undo-real)

agent: W1-TREV-01 · scope: `git diff 3c91c00..HEAD -- tests/{ledger,effects,coder,pipelines}/` + the production code they pin · method: templates/review-tests.md (binding) · read-only; all mutation work done in `/tmp/trev-mut` (a full copy); the real tree was never modified (verified clean).

```text
ORCH-DIGEST
verdict: PASS-WITH-GAPS — wave 1's tests are behavior-pinning, mutation-hard, and deterministic;
         no weakening of existing tests; 6 P2/P1-grade edge gaps to file for wave 2 (none block).
tests_reviewed: 13 files (test_producer.py, test_files_delete.py, test_registry_ordering.py,
  test_spec.py, test_journal_door.py, test_coder_events.py, test_replay.py, test_journal.py,
  test_blobbing.py, test_recovery_chaos.py, test_effects_declare.py, test_sandboxed.py,
  test_rpc_host.py) + pinned prod (effects/{spec,files,registry}.py, coder/{journal,fs_write_tools,
  shell_tools,loop}.py, ledger/recovery.py, pipelines/{sandboxed,rpc_host,effects_declare}.py,
  paa_pipeline/client.py)
fail-before: confirmed=6 (independent /tmp mutants, RED→GREEN reproduced) · reasoned=9
  (impl's 13+4 claims re-derived from the diff: M1/M2/M5/M6/M7/M7b/M10/M11/M13 consistent with
  the pins read) · not-possible=0
findings: 1 P1 + 5 P2 + 6 P3 test gaps; 0 weakened/deleted tests; 0 over-mocked tests;
  2 hygiene notes (unraisable resource warning; DOC-cited line anchors)
flaky_suspects: none — 13 files, 425 tests ×3 runs, all green, identical counts (425 collected,
  0 F/E/s markers each run)
missing_edge_cases: P1=1 (failed-child-declares unrecorded) · P2=5 (setuid-mode executor
  semantics, unicode declared path end-to-end, extraneous nested-dir pruning, 1024-char
  path construction-vs-OS divergence, exactly-64 through the one-shot door) · P3=6
mutation_survivors: 1 defense-in-depth survival (parse-layer escape-rule removal in
  effects_declare._validate_declared_path is masked by the jail layer's same-category refusal —
  behaviorally harmless, but the parse-layer pin is not independent) 
changed_behavior_without_tests: 1 (failed child that declares effects still gets them minted +
  journalled — deliberate-looking, unpinned; R-W1-101)
confidence: high on ordering/producer/validator/sweep pins; medium on file-executor boundaries
```

---

## 1. Per-test judgment (behavior vs smoke; fails-without-fix; isolation)

Every new/changed test was read in full against its pinned production code. Summary of the
judgment per area; "behavior" = specific values / payload shapes / digests / exit codes, not
"doesn't throw".

### tests/effects/test_producer.py (12 tests, new)
- **Behavior: strong.** Asserts exact kinds in exact order (`[FILE_DELETE, FILE_EDIT,
  FILE_WRITE]`), descending `state_version`, compensation arithmetic (`recreate` +
  `prior_mode == 0o640` + `prior_sha256 == sha256(b"beta bytes\n")`), outcome words per LIFO
  step (`["recreated", "restored", "removed"]`, re-run `["already_prior", "restored",
  "removed"]`), byte-for-byte pre-run tree hash equality, `refs.count(effect_id) == 1`
  across re-runs (exactly-once), payload dict equality for the v2 rows, the ordering probe
  (`"put" in kinds[:kinds.index("apply")]`) that pins ledger-before-mutation, DENIED
  asymmetry (`"effect" in proposed.payload` / `not in denied.payload`), and the
  capture-refusal discipline (`[TOOL_CALL_DENIED]` alone, `reason.startswith("capture_failed")`,
  marker untouched). Crash-window tests drive the REAL sweep, REAL registry, REAL
  `rollback_scope` with exit codes (`first.exit_code == 0`, `second.exit_code == 1`).
- **Fails without the fix: yes** — M6/M7/M7b/M13-class mutants all have a named pin (impl's
  RED table is consistent with what I read; M7b's `'put' in []` shape reproduced by reasoning
  from `plan_file_effect` → `capture_prior_for_delete` → `store_blob_bytes` ordering).
- **Isolation/over-mock: clean.** Real store/tools/workspace; scripted model is the minimal
  seam; `SpyApplier`/`TraceBlobStore` exist only to make the ordering observable. The
  `_tree_hash` db-sidecar exclusion is documented, not a mock-out of the assertion.

### tests/effects/test_files_delete.py (18 tests, new)
- **Behavior: strong.** `capture_prior_for_delete`: bytes+mode+content-addressing, high-bit
  masking (`S_IMODE`), refuse-on-directory / absent / escaping path. Recreate: bytes AND mode,
  parent creation, `already_prior` idempotency, **mode-drift rewrite** (bytes match but mode
  drifted → outcome `recreated` and mode restored — the mutant that checks bytes alone dies
  here), digest-mismatch refusal with **nothing written** (`assert not target.exists()` after
  the raise), missing-blob refusal, snapshot: whole-tree restore incl. **remove_extraneous
  deleting the NEW file**, hash-mismatch refusal before any touch, missing-backup loud
  failure, v1 pair untouched (`prior_mode is None`, manifest fields `None`).
- **Fails without the fix: yes** — M9/M10 reproduced (M9 verbatim below), M8 reproduced.
- **Isolation: clean** (FakeBlobStore + real tmp trees; the backup mirror helper is honest
  about simulating the capture side's job).

### tests/effects/test_registry_ordering.py (3 tests, new)
- **Behavior: strong.** The mixed-facelineage test pins order by *row replay order*, not
  `owner.seq`: tool row appended after pipeline row with owner seqs `[2, 1]` must walk
  `[tool, pipeline]` — the comment explicitly names the old sort's wrong answer. Rollback
  comp in the same order with on-disk effects; effect-id family disjointness on one lineage.
- **Fails without the fix: yes** — reproduced (MUT-A below).

### tests/effects/test_spec.py (v2 additions, ~40 tests)
- **Behavior: strong.** Version pin (`EFFECT_PAYLOAD_VERSION == 2`), widened owner
  vocabulary enumerated exactly, new kinds require compensation, **v1 payload still reads
  after the bump** (ADR-0046 rule 2, with the input dict asserted unmutated), v3 reads as
  no effect, mismatched/non-string discriminator reads as no effect, hostile prior_mode
  values (bool/float/negative/over-bound/string) read as no effect both at construction
  and via `from_payload`, mode boundary both sides (`0o7777`, `0`, `0o644`, `0o4755` accept;
  `-1, 0o10000, True, False, 1.0, "644", None` refuse), path boundary 1024/1025 both sides,
  the invariant table's cross-action exclusions, tool-call id family disjointness as a
  150-example hypothesis property, and the discriminator round-trip re-derivation.
- **Fails without the fix: yes** — M1/M2/M12 claims consistent; MUT-F reproduced.

### tests/ledger/test_coder_events.py (+~200 lines)
- Golden dicts updated v1→v2 for the four TOOL_CALL families in the same commit (ADR-0046
  rule 4); the renamed tripwire (`test_every_payload_carries_its_current_version`) still
  pins per-family versions — **not a weakening**. New pins: golden v2 rows with `effect`
  store/read back and verify (`verify_chain`), PROPOSED and COMPLETED carry the **identical**
  effect dict, DENIED golden key set exactly `{"v","session_id","call_id","tool","reason"}`,
  absent-not-null rides, mixed v1/v2 lineage replays and verifies, boundedness: effect-bearing
  PROPOSED (incl. a 1021-char worst-legal path) stays under `BLOB_THRESHOLD_BYTES` — the
  sweep reads identity off inline rows, so producer rows must never blob.

### tests/ledger/test_replay.py (+133)
- Replay totality over 20 payload shapes × 4 TOOL_CALL event types (hypothesis sampled,
  150 examples): junk kinds, wrong versions, unhashable effect values (`42`, `[{"v": 2}]`),
  fact_id-smuggling shapes, one-sided manifest fields — `replay` never raises, folds zero
  attempts. Plus the tier fold ignores TOOL_CALL rows whatever they carry (`folded == state
  == {}`). This is the "no payload can crash the fold" pin; **fails without the fix** for any
  future reader that branches on payload shape.

### tests/coder/test_journal.py (+~120), tests/coder/test_blobbing.py (+50), tests/coder/test_recovery_chaos.py (+~170)
- Journal: v2 payload dict-equality for effect-free rows (byte-shaped like v1 modulo `v`),
  effect ride on PROPOSED/COMPLETED/FAILED, DENIED never carries either field *whatever the
  ctx carries* (the pin M13 died against), manifest pair rides PROPOSED only.
- Blobbing: an effect rides the blobbed body and resolves back byte-for-byte.
- Recovery: sweep carries the PROPOSED effect onto the FAILED close (payload equality,
  chain verifies), effect-less close has the key **absent**, a broken/fact-id effect reads as
  absent (never verbatim), blobbed PROPOSED still skipped (interrupted_count == 0).

### tests/pipelines/test_effects_declare.py (24 tests, new), test_sandboxed.py (+9), test_rpc_host.py (+10)
- Validator: parse shape/bound (64 both sides)/strict entry/vocabulary/path rules, jail
  half (missing root, scratch premise, **in-jail symlink collapsing outside**), duplicates,
  all-or-nothing planning, host-minted ids/owners (child supplies facts only), minted
  compensation survives `CompensationSpec.__post_init__` (the drift tripwire),
  owner-must-be-call abort end-to-end, refusal message bounded and **path-free**.
- Doors: real subprocess children (one-shot) and a real wire child (RPC): two real files →
  two effects on two rows, registry walk finds both newest-first; escape/symlink/oversized/
  long-path/scratch all refuse with **one FAILED row, zero effect rows, no path echo into any
  payload**; never-declaring child byte-identical (pinned payload set); SDK passthrough,
  absence, non-encodable named failure; `-32007` reuse; run-reply effects refused.
- **Fails without the fix: yes** — impl's 4 recovery mutants reproduced in spirit; MUT-E
  reproduced (jail resolve check removed → both symlink tests RED).

### Over-mocked? No.
The only stubs are the model script, blob stores, and one PatchApplier marker — each exists to
observe ordering or to remove nondeterminism, and every load-bearing assertion runs against
the real ledger, sweep, registry, rollback, tools, and (for the doors) real child processes.

---

## 2. Mutation spot-checks — 6 independent mutants, 6 RED (in /tmp/trev-mut copy, never the real tree)

| # | Mutant (behavior broken) | Focused run | Result |
|---|---|---|---|
| MUT-A | `registry.effects_for_scope` sort key → `owner.seq` (the old sort) | test_registry_ordering + producer LIFO | **RED ×2**: `test_effects_walk_lifo_by_state_version_not_owner_seq`, `test_rollback_on_mixed_lineage_compensates_in_state_version_order` (matches impl M3's RED shape) |
| MUT-B | recreate arm digest check gutted (`if False`) | `test_refuses_on_digest_mismatch` | **RED**: `DID NOT RAISE SandboxError` (matches impl M9) |
| MUT-C | `denied()` rides the effect when ctx carries one | journal + producer DENIED tests | **RED ×2**: `test_denied_never_carries_effect_or_manifest_fields`, `test_denied_call_proposed_has_effect_denied_has_none` (matches impl M13) |
| MUT-D | `capture_prior_for_delete` records raw `st_mode` (no `& 0o7777`) | TestCapturePriorForDelete | **RED ×2**: `ValueError: compensation prior_mode must be an int in [0, 0o7777], got 33261` (matches impl M8's verbatim RED) |
| MUT-E | `validate_against_jail` skips the resolve-time check (parse-layer only) | TestAgainstJail + symlink door tests | **RED ×2**: `test_a_jail_escape_surviving_parse_refuses`, `test_a_declared_symlink_targeting_outside_refuses` (one-shot door returned COMPLETED for a symlink escape under the mutant) |
| MUT-F | `_SUPPORTED_EFFECT_VERSIONS` drops v1 | `test_a_v1_payload_still_reads_after_the_bump` | **RED**: `assert None is not None` |

All six files restored byte-identical (verified with `cmp` against the real tree); real repo
`git status` clean. The remaining impl-claimed mutants (M1/M2/M5/M6/M7/M7b/M10/M11/M12) were
re-derived from the pins: each has at least one test whose assertion text matches the claimed
RED shape; reasoned **fail-before = yes** for all.

### Mutation-thinking sweep (5+ plausible bugs per area — would the tests catch them?)
- **Inverted v-branch** (spec reader): caught — `test_a_v1_payload_still_reads_after_the_bump`
  + v3-refusal + hostile `v` types (`True`, `1.0` read as no effect).
- **Effect on DENIED**: caught twice (journal dict-equality + producer end-to-end), MUT-C.
- **Window-2 double-carry**: structurally prevented and pinned — PROPOSED is *not* in
  `EFFECT_BEARING_EVENT_TYPES` (only COMPLETED/FAILED are), the sweep closes only outcome-less
  calls, and the FAILED discriminator dedupes; `test_window_1` pins the registry surfaces
  exactly one effect after the carry, `test_window_2` pins exactly-once compensation across
  re-runs (`refs.count == 1`, second-run exit_code 1). A mutant adding PROPOSED to the
  bearing vocabulary dies on both window tests and the producer LIFO list.
- **Registry sort instability**: `state_version` is monotonic-unique per lineage (store
  contract), so ties cannot occur; ascending/reverse/unstable variants all die on MUT-A's
  tests; a `None`-state_version row sorts oldest, not crash (key default `-1`).
- **Validator ordering bug** (bound after per-entry work; mint before jail): the all-or-
  nothing journaling contract is enforced by the *doors* (they journal only after
  `plan_declared_effects` returns), so mint/jail reordering is unobservable and harmless;
  deleting the bound entirely dies on the 65-entry door tests. The only survivor is below.
- **Jail check skipped for absolute paths**: layered — parse refuses `"/etc"`, `"C:…"`,
  `"\etc"` with the jail reason; a parse-layer-only mutant (removing `startswith("/")`) is
  **survived** because the jail layer re-refuses with the same category (see R-W1-108:
  not a hole, but the parse-layer pin is not independent).
- **RECREATE mode lost**: caught three ways — executor mode-drift test, producer rollback
  `S_IMODE == 0o640`, sweep-carried `prior_mode == 0o640`; MUT-D kills the capture-side
  variant.
- **Missing case handling**: closed vocabularies everywhere (`EffectKind(...)`,
  `CompensationAction(...)`, `OWNER_EVENT_TYPES`, discriminator suffix exact-match); any
  case/drift reads as no effect via the total reader, which the malformed-payload pins cover.
- **Capture failure mutating anyway** (loop proceeds past a raised capture): caught — the
  refusal test asserts `[TOOL_CALL_DENIED]` alone and the marker byte-for-byte.
- **Manifest fields on COMPLETED** (double-record crash-window pair): caught —
  `test_completed_does_not_repeat_manifest_fields` + shell test `not in completed.payload`.

---

## 3. Findings (test gaps — ready-to-write sketches)

### P1
- **R-W1-101 — A *failed* child that declares effects: behavior unpinned (one-shot door).**
  In `sandboxed.run()`, `plan_declared_effects` runs regardless of the classified child
  status — a child returning `{"status": "failed", ..., "effects": [...]}` still gets its
  effects minted and journalled (arguably correct: the mutations are real and must stay
  compensable even when the run failed). No test drives this. A regression that gates the
  declare door on `status == "completed"` would silently drop compensable effects for failed
  children — exactly the lost-undo class this wave exists to kill — and nothing would go red.
  Sketch (test_sandboxed.py): add mode `fail-but-declare` to `_DECLARING_ENTRYPOINT`
  (write `leaked.txt`, then return `{"status": "failed", "summary": "died after writing",
  "effects": [{"path": "leaked.txt", "action": "created"}]}`); assert `result.status is
  PipelineStatus.FAILED`, `rows[1]["effect"]["compensation"]["path"] == "leaked.txt"`, and
  `EffectRegistry(ledger).effects_for_scope(run_id)` surfaces one compensable effect. Pin the
  RPC twin too if the wire door shares the semantics.

### P2
- **R-W1-102 — Recreate executor semantics at the high-mode boundary are unexercised.**
  Construction accepts `prior_mode` in `[0, 0o7777]` (incl. `0o4755` setuid) and pins it
  (`test_mode_at_the_boundaries_is_accepted`), but no test executes `apply_compensation`
  with a setuid/setgid/sticky mode, so the executor's `os.chmod` behavior at that boundary
  (and the capture side's `S_IMODE` mask interaction with it) is unpinned. Sketch:
  `TestRecreateCompensation::test_recreate_restores_a_0o4755_mode` — capture a real
  `0o4755` file via `capture_prior_for_delete`, delete it, compensate, assert
  `S_IMODE == 0o4755` (or, if the team decides setuid must never ride, assert the refusal —
  either way the semantics stop being implicit).
- **R-W1-103 — Unicode declared paths end-to-end.** `_validate_declared_path`,
  `CompensationSpec`, and the mint path are all unicode-agnostic, and
  `WorkspaceSnapshot.hash_manifest`/`canonical_json` determinism over non-ASCII names is
  load-bearing for the wave-2 drift restore — nothing pins a non-ASCII declared path or a
  non-ASCII filename through capture → manifest → restore. Sketch: declare
  `{"path": "données/café.txt", "action": "created"}` through the one-shot door (file really
  created by the child); assert minted compensation path round-trips and
  `WorkspaceSnapshot.capture(jail).manifest_hash` is stable across two captures.
- **R-W1-104 — Extraneous nested directories under `remove_extraneous=True`.**
  `test_restores_the_whole_tree` covers an extraneous *file* at the root; an extraneous
  *directory tree* (`root/newdir/deep.txt` created post-capture) is not covered — if
  `WorkspaceSnapshot.restore` prunes files but not dirs, the second-run `already_prior`
  idempotency pin would catch it only if the drift were seeded that way (it isn't). Sketch:
  in `test_restores_the_whole_tree`, add `(root / "newdir" / "deep.txt")` creation to the
  drift step and assert `not (root / "newdir").exists()` after restore plus
  `second-run already_prior` in the rerun test.
- **R-W1-105 — The 1024-char path bound promises compensability the OS may not grant.**
  The bound pins chars (`1024/1025` both sides) but a single path *component* over 255
  UTF-8 bytes raises `ENAMETOOLONG` at any real file op — the construction-accepted
  1022-char component ("d/" + "x"*1018 + ".txt") is never executed. A rollback against such
  a record fails with an OSError, not a named SandboxError, unless the executor wraps it.
  Sketch: `apply_compensation` with a >255-byte single component → assert the failure is
  *named* (SandboxError or an explicitly pinned OSError); likewise one
  `capture_prior_for_delete` call so the producer's refusal path is visible.
- **R-W1-106 — Exactly-64 entries through the one-shot door (accept side).**
  65 refusals are pinned at the door and 64 parses at the validator, but the accept side at
  the door (64 entries → entrypoint row + 63 `effects_declare` rows, seqs 1..64, registry
  walks all 64 newest-first) is unpinned; a `>= MAX` mutant dies only at the validator layer.
  Sketch: mode `at-bound` (64 valid entries) → assert
  `[(seq, method) for records] == [(1, ENTRYPOINT_METHOD)] + [(n, "effects_declare") for n in 2..64]`
  and registry count 64.

### P3
- **R-W1-107 — `"effects": []` through the door** (unit-pinned at the validator only):
  entrypoint returning an empty list must be byte-identical to never declaring; sketch: one
  mode returning `effects: []`, assert the pinned payload set without an `effect` key.
- **R-W1-108 — Parse-layer escape pin is not independent** (mutation survivor):
  removing `startswith("/")`/drive-letter/traversal rules from
  `_validate_declared_path` is masked by `validate_against_jail`'s same-category refusal.
  Harmless today (both layers refuse), but the drift tripwire between layers would be
  stronger with a direct unit pin on `_validate_declared_path` for the escape-shaped classes
  (call it without a jail).
- **R-W1-109 — Bash DENIED asymmetry (PROPOSED with manifest + DENIED without)**: the
  write_file variant is pinned; the shell twin (capture happens before the permission gate,
  so a denied bash call has a PROPOSED carrying the manifest pair and a DENIED without) is
  not driven. Sketch: deny `bash(*)` in the producer harness, assert the PROPOSED/DENIED
  pair's field asymmetry.
- **R-W1-110 — Blobbed COMPLETED(effect) row through the registry**: a large result blobs
  the effect inside the body; `EffectRegistry(ledger)` without a blob store must raise
  `EffectRegistryError` (refuse, never read-as-absent) — untested for COMPLETED rows (the
  sweep-skip test covers PROPOSED). Sketch: blob a COMPLETED payload carrying an effect +
  9 KB result, assert `pytest.raises(EffectRegistryError)` on `effects_for_scope`.
- **R-W1-111 — Unreadable prior (0o000) capture refusal**: `plan_file_effect`'s OSError
  path for a mode-0 file (non-root) is unpinned. Sketch (skipif root): chmod 0o000 target +
  `apply_patch` DELETE → expect `capture_failed` DENIED, target bytes untouched.
- **R-W1-112 — apply_patch CREATE-effect end-to-end**: the producer's CREATE branch
  (`REMOVE` compensation, no capture) is only reached via `write_file` today; one
  apply_patch-CREATE turn through the harness would pin the branch's kind/comp identity.

---

## 4. Flakiness — 13 files × 3 runs

`pytest <13 files> -q --tb=no` (venv python, `-p no:cacheprovider`): **425 collected; runs
1–3 all green (0 F/E/s progress markers each; no FAILED/ERROR lines; identical scope)**.
Determinism runs by the impl agents (×2, 1148 and 457 counts) are consistent with this.
No flaky suspects.

Hygiene (not flaky):
- Run 1 emitted `PytestUnraisableExceptionWarning` (unclosed resource, aiosqlite/WAL side)
  in the combined scoped run; the producer file alone with `-W error` is clean — the source
  is in the pipelines/recovery files' teardown, worth a fixture-level close, P3 hygiene.
- The `[m`-swallowing artifact observed in my own terminal views of test_replay.py
  (`events = ake(...)` / stray `]`) is a display-layer ANSI artifact, **not** a real defect:
  `ast.parse` and `py_compile` pass, and the actual line is `events = [make(...)]`. Recorded
  here so nobody chases the ghost. (No finding against wave 1.)

## 5. Audit — did wave 1 weaken/delete any EXISTING test?

`git diff 3c91c00..HEAD -- tests/` deletes exactly **22 lines** across 6 files, all
accounted for:
- 12 × test_coder_events.py — golden v1→v2 bumps, comment/import updates, and the tripwire
  rename `test_every_payload_carries_v1` → `test_every_payload_carries_its_current_version`
  (still pins `2` for the four TOOL_CALL families and `1` for the rest — the ADR-0046 rule-4
  same-commit discipline).
- 3 × test_journal.py, 1 × test_blobbing.py, 3 × test_recovery_chaos.py — the same v1→v2
  golden bumps (recovery's FAILED-close shape now asserts the v2 dict verbatim).
- 1 × test_journal_door.py — `effect["v"] == 1` → `== 2` **plus a new assertion** that the
  PIPELINE_CALL row's own `v` stays `1` (net strengthening).
- 2 × test_spec.py — import line (`given` → `assume, given`, no property test removed) and
  the "unknown owner" example swapped from `TOOL_CALL_COMPLETED` to `NOT_AN_EVENT`
  (necessitated by the deliberate v2 widening; the same refusal class stays pinned, and the
  widened set is now enumerated exactly by `test_owner_event_types_are_widened`).

**No test was deleted, skipped, or weakened in substance.** `from hypothesis import given`
removals are import reshuffles; all property tests remain and grew.

## 6. Changed behavior without tests
- **R-W1-101 (above)** — the only wave-1 behavior change I could not find a pin for.
- Everything else changed (`TOOL_CALL_PAYLOAD_VERSION = 2`, the loop's capture seam,
  `close_interrupted_calls` v2 + carry, registry widening + re-sort, `workspace=` runner
  parameter, SDK `effects` passthrough, `capture_pre_manifest`) has at least one test that
  fails if the behavior is removed — verified by mutation or by reading the pin against the
  impl's RED table.
- Disclosed boundaries pinned rather than hidden: multi-file patch mints no effect (D-b),
  shell drift detection deferred to W2 (asserted *absent*), scratch-premise refuses declares.

## 7. Verdict
**PASS-WITH-GAPS.** The wave-1 suite is genuinely behavior-pinning (payload dict equality,
digests, modes, orderings, exit codes, exactly-once), reproduces 6/6 independent mutants
RED→GREEN, runs deterministically ×3 (425 tests), and weakens nothing. File R-W1-101 (P1)
for wave 2 together with the P2 boundary pins (R-W1-102..106); P3s are optional hardening.
No blockers for wave progression on test-quality grounds.
COMMS START W1-TREV-01: independent test-quality review of wave-1 diff 3c91c00..HEAD (read-only; mutations in /tmp copy only)
DONE W1-TREV-01: report at docs/agent-ops/archive/20261215-p1-make-undo-real/reports/w1-review/TREV-01.md — verdict PASS-WITH-GAPS; 6/6 independent mutants RED; 425 tests x3 green; 0 weakened tests; 1 P1 + 5 P2 + 6 P3 gaps (R-W1-101..112); no commits, no push.
