<!-- ORCH-DIGEST:START -->
agent: W2-TREV-01 | scope: Wave 2 test diff `git diff 2badf6b HEAD -- tests/` (5 files, +1606/−24) | verdict: APPROVE
tests_reviewed: 71 (6 drift + 9 guard + 22 CLI + 22 capture-limits + 12 producer; 57 new/changed, 14 pre-existing in-file) | fail-before/pass-after confirmed: 49 / reasoned: 8 / not-possible: 0
findings: BLOCKER 0 | MAJOR 0 | MINOR 2 | NIT 4
flaky_suspects: none (one 0.3 s negative-wait detection window disclosed, §4)
missing_edge_cases: P1 1 | P2 3 | P3 3
mutation_survivors: 2 of 17 plausible bugs (M16 raise-arm candidate carry; M17 drift-detail logging) — both logged-only/edge-arm contracts, not settled-behavior regressions
changed_behavior_without_tests: 1 (doctor's capture-cap row, cli/main.py:660-664)
confidence: high (blind read first, then reports; 17 /tmp mutants + 2 tests-of-tests probes; scoped runs ×3 orders; pollution experiment on the real ~/.paa)
<!-- ORCH-DIGEST:END -->

# Test quality review — W2-TREV-01

**Run:** 20261215-p1-make-undo-real, branch `ops/20261215-p1-make-undo-real` (verified `git rev-parse HEAD` → `23f568e`, `--abbrev-ref` → the branch; never switched). **Wave 2 diff:** `2badf6b..23f568e -- tests/` = 5 files, +1606/−24 [RAN `git diff 2badf6b HEAD --stat -- tests/` → tests/cli/test_rollback_cli.py +393, tests/coder/test_shell_drift.py +455 (NEW), tests/conventions/test_tool_effect_guard.py +364 (NEW), tests/effects/test_capture_limits.py +339 (NEW), tests/effects/test_producer.py +79]. Reviewed tests NOT written by this agent; no test file was modified in the shared tree (write-set = this report + COMMS only).

## 0. Method

1. **Blind pass first:** all five test files read in full BEFORE any implementer report was opened. Findings below were formed from the tests + the pinned src alone; the reports (W2-IMPL-01-T-103.md §3/§4.3/§10.1/§11, W2-IMPL-02-T-105-106.md §2.3/§3.2, W2-IMPL-03-T-107.md §4) were read only afterwards, to check the implementers' fail-first claims against what I had already derived.
2. **Mutation thinking is the core:** 17 plausible bugs introduced one at a time in `/tmp/trev-mut<N>` full clones (`cp -a` of the repo; the src file edited or reverted in the clone; import verified with `PYTHONPATH=/tmp/trev-mut<N>/src <venv> -c "import paa; print(paa.__file__)"` → the clone's `src/paa/__init__.py` on every run; the scoped test file(s) run there; clone deleted after capture). All 8 brief-mandated mutants (M1-M8) plus 9 of my own (M9-M17). Two tests-of-tests probes (M7/M15) check whether weakened assertions are caught by anything.
3. **Scoped checks only:** each wave file individually and as a group, ×3 runs including reversed order and a duplicate run [RAN → 71 passed each time; zero skips/xfails in the wave files]. `ruff check` on all five files [RAN → `All checks passed!`]. The full suite was NEVER run (orchestrator gate already GREEN: 7,436/246/2/0). Mypy was not run on test files (house practice: mypy on src; the implementers' records cover it).
4. **Flakiness audit:** greps for sleep/time/random/datetime.now/uuid4/threading in the five files; a live pollution experiment on the real `~/.paa` (§4); fixture-chain verification for `PAA_HOME` isolation on every path that drives `BashTool`.
5. Verdict basis: a test suite that cannot fail is not a test suite — every new suite here was made to fail on demand (§3), and the two things that COULD not be made to fail are filed as gaps (§5/§6), not waved through.

## 1. Per test/suite assessment

71 tests in the diff's files (57 new/changed + 14 pre-existing in the same files, re-verified green). "Fails without fix?" cites the mutant that kills it (§3).

### tests/coder/test_shell_drift.py (6 tests, NEW — recreated by W2-IMPL-01R after the recycle)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| TestDriftEffects::…creates_a_file_mints_a_restorable_drift_effect (a) | YES — full effect shape: `v==2`, `kind`, `effect_id_for_tool_call(cid,"sess-1","call-1")`, owner discriminator, COMPLETED payload byte-equal to PROPOSED's candidate, compensation `{action, path:None, manifest_ref/hash}` cross-checked against PROPOSED's manifest fields, the blob fetched and `entries["note.txt"]` digest-pinned, backup tree at `paa_home/workspace-backups/<id>` with `made.txt` absent, registry `[WORKSPACE_DRIFT]` exact-list, `"workspace_manifest_ref" not in completed.payload` | YES — M1, M9, M13, M14 | YES — `tmp_path/ws` root (db sidecars excluded, `_ws_root` :67-79), `paa_home` fixture | NO — real AgentLoop/LedgerToolJournal/store/workspace/ledger db; only the backend is a `MutatingSandbox(DryRunSandbox)` double performing REAL filesystem mutations | The double is the documented dry-run use; the sibling producer pin (below) cross-validates with a REAL SubprocessSandbox |
| TestDriftEffects::…read_only_shell_mints_no_compensable_effect (b) | YES — PROPOSED carries the candidate + manifest pair, COMPLETED `"effect" not in payload`, registry `== []`, file bytes unchanged | YES — M1, M2, M9, M14 | YES | NO | The registry-empty assert is load-bearing (M14); dropped alone it survives (M7) |
| TestDriftEffects::…deleting_shell_call_mints_drift (c) | YES — kind/action/path pinned, registry exact-list; the no-double-mint trap (`rm` via shell = workspace_drift, not file_delete) named in-comment | YES — M1, M9, M14 | YES | NO | |
| TestSnapshotBackupAndRestore::…restores_post_shell_tree_to_pre_call_manifest (d) | YES — `workspace_backup_dir(paa_home, id)` equality, pre-call mirror contents, `MANIFEST_HASH_MARKER` text == compensation hash, `CompensationSpec.from_payload` round-trip, `apply_snapshot_compensation` → `restored_snapshot`, extraneous file removed, post-capture hash == spec hash | YES — M3, M13 | YES | NO | The restore is executed, not described |
| TestCrashWindow::…sweep_carries_effect_exactly_once (e) | YES — drills the producer's own seam (`_build_journal_ctx` → `_capture_for_journal`), candidate on ctx, PROPOSED carries it, real `tool.run`, then `RecoveryEngine.boot_sweep`: `interrupted_count == 1`, FAILED row carries `{kind, action, id == ctx.effect.effect_id}`, `verify_chain` ok, second sweep `interrupted_count == 0` + row-count unchanged + exactly one effect-bearing FAILED | YES — M1 | YES | NO | Registry-visibility of the swept effect is NOT asserted here (T-R-W2-004) |
| TestCaptureRefusal::…backup_target_is_a_file_refuses_before_proposed (f) | YES — `denied_calls == 1`, row list `== [TOOL_CALL_DENIED]` (DENIED alone), `reason.startswith("capture_failed")`, the named substring, `"effect" not in payload`, mutation never landed | YES — M3 (denied_calls 0≠1: without the mirror the call executes) | YES | NO | Strictest form of the recreated pin; W2-IMPL-01 §11.3 shows 6/6 RED on the wave base |

### tests/conventions/test_tool_effect_guard.py (9 tests, NEW — recreated by W2-IMPL-03R)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| test_the_census_is_what_the_factories_build | YES — 20 unique names, `count("bash") == 1`, 9 mutating / 11 read-only | YES (natural RED class: module absent → collection ImportError; a shrunk enumeration moves the counts) | YES — static class attributes; no Runtime constructed | NO | The anti-vacuous anchor for the invariant below |
| test_every_mutating_builtin_has_a_decision | YES — `unclassified_mutating_tools(catalogue)` empty, failure message names tools + fix | YES — M5 (`['git_commit']` in the message) | YES | NO | The P-107 invariant |
| test_every_registry_row_is_a_mutating_name | YES — no rows keyed by non-mutating names | YES (natural RED class + reasoning) | YES | NO | Over-broadening lock |
| test_read_only_builtins_are_not_required_to_decide | YES — 11 read-only names absent from the map | YES (natural RED class) | YES | NO | |
| test_a_deliberately_added_unclassified_mutating_tool_is_detected | YES — plants `danger_delete_many` (glob) + `test_rocket_launch` (tuple patched exactly as the future author's commit), asserts EXACTLY the two reported, read-only plant silent | YES — M5 (real catalogue went unclassified too) | YES — monkeypatch on the module global, read at call time [VERIFIED effect_classification.py:165-167] | NO | The non-tautology self-test |
| test_deferred_rows_cannot_silence_the_guard | YES — no DEFERRED key is a mutating or catalogue name | YES (natural RED class) | YES | NO | The escape-hatch lock |
| test_the_matrix_covers_every_registry_row | YES — every registry key backticked in the effects.md matrix section | YES (natural RED class; docs-side drift) | YES — reads repo `docs/modules/effects.md` | NO | Forward docs parity |
| test_the_matrix_claims_no_unregistered_mutating_tool | YES — Surface-column tokens that are mutating must carry rows | YES — M5 | YES | NO | Restricted to the Surface column: a claim check, not a vocabulary check |
| test_the_guard_reports_names_not_counts | YES — replays the delete-a-row mutant in-place (dict minus `git_commit`), asserts the answer is `["git_commit"]` | YES — self-contained replay of M5 | YES | NO | The fix-in-a-message promise |

### tests/cli/test_rollback_cli.py (22 tests: 13 NEW TestThePlan/TestTheCoarseFlag, 4 modified, 5 pre-existing)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| TestThePlan::…bare_rollback_prints_the_plan_and_mutates_nothing | YES — exit 0, "would compensate"/"dry run" prose, BOTH scope files still mutated on disk, `_total_ledger_rows()` unchanged (the nothing-minted oracle) | YES — M6 (8 plan-class REDs) | YES — autouse `_isolated_home` (:64-76) sets PAA_HOME/tmp home | NO — real CLI, real ledger, real cold-lake seeds | The row-count oracle asserts `< 10_000` saturation itself (:250) |
| TestThePlan::…json_plan_carries_mode_and_statuses | YES — `mode == "plan"`, `rollback_lineage is None`, exact summary dict, entry order by `effect_id_for(scope, seq)`, statuses `would_compensate`, detail contains `remove out/created.txt` | YES — M6 | YES | NO | |
| TestThePlan::…effect_free_scope_plans_nothing_and_mints_nothing | YES — exit 1, "no effects recorded", row-count unchanged | YES — M6 | YES | NO | The no-lineage-for-nothing improvement is pinned |
| TestThePlan::…plan_of_only_irreversibles_mints_no_lineage | YES — exit 1, row-count unchanged | YES — M6 | YES | NO | |
| TestThePlan::…yes_preserves_the_executed_contract | YES — exit 0, prior bytes back, created file gone, the pre-dry-run summary line verbatim, "rollback lineage" prose | reasoned — the walk is W1-era code; the pin guards against the door default leaking into `--yes` | YES | NO | |
| TestThePlan::…plan_maps_one_to_one_onto_what_yes_then_reports | YES — plan statuses all `would_compensate`; under `--yes` same effect_ids + `[compensated, compensated]`; re-plan exit 1 with `{already:2, would:0}` | YES — M6 (falls in the plan-class) | YES | NO | The plan↔execute honesty property |
| TestThePlan::…still_refuses_an_unknown_scope_with_exit_one | YES — exit 1 + "no such task or lineage" | YES — M6 | YES | NO | |
| TestThePlan::…saturated_registry_scan_is_a_named_refusal_exit_two | YES — exit 2, "rollback refused", "saturated", `_SCAN_LIMIT` monkeypatched to 1 [VERIFIED registry.py:207 reads the global at call time] | reasoned — the `EffectRegistryError` handler's absence would let the exception escape the door (implementer's mutant (b); not independently re-run) | YES | NO | The refuse-don't-truncate pin |
| TestTheCoarseFlag::…bare_plan_reports_drift_as_unreversed_with_the_hint | YES — exit 1, `summary.unreversed == 1`, entry `{status: unreversed, kind: workspace_drift}`, "--coarse" in detail | YES — M6 | YES | NO | |
| TestTheCoarseFlag::…coarse_joins_the_drift_restore_into_the_plan | YES — exit 0, summary all-zeros-but-would=1, entry `would_compensate` + "restore_snapshot" | YES — M6 | YES | NO | |
| TestTheCoarseFlag::…coarse_plan_refuses_without_a_workspace | YES — exit 2 + "--workspace" named | YES — M6 | YES | NO | |
| TestTheCoarseFlag::…coarse_with_yes_refuses_with_a_named_reason | YES — exit 2, "--coarse" in prose, row-count unchanged | YES — M10 | YES | NO | Pins the named refusal, not a silent fallthrough |
| TestTheCoarseFlag::…coarse_with_yes_on_a_per_file_scope_executes_nothing | YES — exit 2, the scope's mutation STILL on disk, row-count unchanged | YES — M10 | YES | NO | The two-layer truth from the refusal side |
| TestTheHelp::…verb_names_its_flags (modified) | YES — adds `--yes`/`--coarse` to the flags asserted through `_plain()` | reasoned — flag options exist (M6-class: option absence is exit 2, no output) | YES | NO | |
| TestTheWalk ×3 (modified) | YES — invocations gained `--yes`; all original assertions unchanged (files restored, honest no-op exit 1 + `already_compensated`, JSON summary + `mode == "execute"`) | reasoned — W1-era fail-first; the modification is additive `--yes` (M6 shows the door would execute without it — the tests would fail by being wrong about the default) | YES | NO | Extended, NOT weakened [VERIFIED diff: only `--yes`/`--json --yes` appended to invocations] |
| TestTheHelp::top_level, TestUsageErrors ×2, TestIrreversibleBoundary (5 pre-existing) | YES (unchanged) | n/a (pre-existing, W1-reviewed) | YES | NO | Re-verified green in every scoped run |

### tests/effects/test_capture_limits.py (22 tests, NEW — 21 defs, one parametrized ×2)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| TestTheCaptureCap::…at_the_cap_is_captured | YES — `RESTORE` spec + digest + `puts == [digest]` (the blob spy) | YES (import-error RED class; M4-class) | YES | NO | The boundary is inclusive |
| TestTheCaptureCap::…over_cap_refuses_before_reading | YES — `CaptureCapExceeded` with `details["size"]==9`, `cap==8`, `puts == []` (refused BEFORE reading — data, not prose) | YES — M4 | YES | NO | |
| TestTheCaptureCap::…over_cap_refuses_for_delete_before_reading | YES — same for the delete path | YES (its sibling check at files.py:447 — reasoning: M4 removed only the `capture_prior` check and this stayed green, proving the two checks are independently pinned) | YES | NO | |
| TestTheCaptureCap::…cap_resolves_from_settings_by_default | YES — env cap 6: 7-byte prior refused, 6-byte captured, `puts` exactly one | YES — M4 | YES — monkeypatch env + `reset_settings_cache()` in try/finally | NO | Live config wiring |
| TestThePostureSeam::…under_the_cap_both_postures_capture_identically | YES — both branches: compensation present, `irreversible_reason is None` | YES (import-error RED class) | YES | NO | |
| TestThePostureSeam::…rollback_required_refuses_over_cap | YES — `CaptureCapExceeded` match "mutation refused" + size/cap + `puts == []` | YES — M4, M11 | YES | NO | |
| TestThePostureSeam::…any_other_posture_proceeds_without_capture | YES — `CaptureDecision` with `compensation is None`, reason substring `capture cap exceeded (9 > 8 bytes)`, `puts == []` | YES — M4, M11 | YES | NO | The two-branch decision as data |
| TestSymlinkSemantics ×6 | YES — link captured as `REMOVE` (link itself, `prior_sha256 is None`, `puts == []` — target never read), dangling link, outside-jail `SandboxError` "escapes the workspace jail" (with `finally: outside.unlink()`), delete-target named refusal, seam composition, FIFO non-file refusal (POSIX-guarded skip) | YES (import-error RED class; M12-class for resolution semantics) | YES | NO | |
| TestThePerPathLock::…same_path_writers_serialize | YES — barrier-started threads, events list is one of two EXACT orders | YES — M12-class | YES — barrier, 0.05 s hold, join 10 s | NO | Order-agnostic assertion |
| TestThePerPathLock::…distinct_paths_do_not_block_each_other | YES — b.txt acquirable while a.txt held (`wait(5.0)`) | YES — M12-class | YES | NO | Keyed, not global |
| TestThePerPathLock::…link_aliases_share_one_lock | YES — alias held ⇒ real.txt NOT acquired within 0.3 s, acquired after release | YES — M12 (exactly this test) | YES (one detection window disclosed, §4) | NO | Resolved-path key |
| TestBinaryByteExactness ×2 | YES — NUL/0xFF/high-byte corpus survives capture→mutate→restore byte-for-byte + digest; restored mode == fresh-write mode (umask default), NOT the prior's 0o640 | YES (import-error RED class) | YES | NO | Mode boundary pinned as NOT mode-exact |
| TestTheCapConfig ×3 | YES — default 1 MiB; `ValidationError` for 0/−1; env → `get_settings().effects.max_capture_bytes == 6` | YES (import-error RED class: `EffectsSettings` did not exist at 2badf6b — implementer's collection RED re-verified by reading the diff) | YES — try/finally cache resets | NO | |

### tests/effects/test_producer.py (12 tests; 3 modified — the two T-103 pin FLIPS + one fixture addition)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| TestShellPreManifest::…proposed_carries_pre_manifest_fields (FLIPPED) | YES — PROPOSED half now asserts the candidate `{kind: workspace_drift, compensation.action: restore_snapshot}` PRESENT; COMPLETED half stays effect-free; manifest blob/digest pins unchanged | YES — M1, M2, M8 (Wave-1 text fails against landed code: the flip was necessary), M9 | YES — `_shell_harness` roots at `tmp_path/shell-ws` (:175-186) so db WAL growth is not drift; `paa_home` fixture | NO | |
| TestShellPreManifest::…row_still_keyed_when_manifest_rides (fixture added) | YES — session/call/discriminator identity fields (unchanged pins) | reasoned — W1-era; the change is the `paa_home` fixture so the mirror lands isolated | YES | NO | |
| TestShellPreManifest::…bash_write_via_shell_mints_drift_effect (RENAMED+FLIPPED) | YES — REAL SubprocessSandbox runs `echo x > made.txt`; `made.txt` bytes on disk asserted; COMPLETED carries the effect, byte-equal to PROPOSED's candidate | YES — M1, M8, M9 | YES — real subprocess, real workspace | NO — the REAL backend here is the anti-double bias for the sibling's MutatingSandbox | The rename asserts what it pins; the old name asserted the opposite |
| TestProducerOrderingAndEffects + TestCrashWindows (9 pre-existing) | unchanged | n/a (W1-reviewed; re-verified green — and they provide defense-in-depth: M15 caught by W1's window-1 phantom pin) | YES | NO | |

## 2. Coverage of changed lines/branches, error paths, boundaries

* **T-103 src surface** (`loop.py` `_capture_for_journal` :538-599, `_settle_workspace_drift` :608-676, `_drift_detail` :678-716; `shell_tools.py` backup :400-411, `capture_post_manifest` :426-452): mint ✓ (a,b,c,e + M1), confirm ✓ (a,c + M9), clear ✓ (b + M2), backup-write ✓ (a,d + M3/M13), backup-refusal ✓ (f + M3), sweep-carry ✓ (e + M1). **Uncovered branches:** the raise-arm candidate carry (`loop.py:406-415` — journal FAILED with the candidate) and the CancelledError arm (:431-439) have NO shell-surface pin (M16 survivor; the crash-window drill covers PROPOSED→sweep, not the loop's own raise arm); the post-capture-failure "candidate stays" branch (settle :649-657) and the no-post-capability warning (:641-648) are unpinned; `_drift_detail`'s diff counts are unpinned (M17).
* **T-105 src surface** (`cli/main.py` :318-364 flags, :379-396 refusal, :404-485 plan, :504-510 mode key): plan-default ✓ (M6), exit-0/1/2 classes ✓ (M6 covers 0/1; usage-2 pre-existing), `--yes` pass-through ✓ (reasoned), `--coarse` plan-half ✓ (M6), `--coarse --yes` refusal ✓ (M10), saturation refusal ✓ (reasoned), JSON mode keys both modes ✓. **Uncovered:** the doctor capture-cap row (:660-664) — changed src behavior, zero test mentions (T-R-W2-002).
* **T-106 src surface** (`files.py` cap :312-325, posture seam :341-390, symlink lstat semantics :277-311, lock :148-177, `config.py` EffectsSettings): cap ✓ (M4), posture both branches ✓ (M11), lock keying ✓ (M12), symlink-as-link/outside-jail/delete-target/FIFO ✓, binary ✓, config default/env/validation ✓. **Uncovered:** `capture_prior_for_delete` exactly-at-cap boundary (only over-cap pinned).
* **T-107 src surface** (`effect_classification.py`): registry completeness ✓ (M5, naming the tool), over-broadening locks ✓, deferred-key lock ✓, docs↔registry parity both directions ✓ (M5 kills the reverse direction), census integrity ✓. Boundary honestly documented in-file (F-008 custom-set caveat, :44-56).
* **Boundary discipline across the wave:** negative-wait assertions and exactly-once oracles are stated as data (`_total_ledger_rows` saturation assert :250; the oracle's own guard). The plan tests' row-count oracle is a genuine mutation detector (M6 kills via it).

## 3. Mutation thinking

All mutants in `/tmp/trev-mut<N>` clones; import resolved to the clone in every run (`PYTHONPATH=/tmp/trev-mutN/src … -c "import paa; print(paa.__file__)"` → `/tmp/trev-mutN/src/paa/__init__.py`); clones deleted after capture (`ls /tmp | rg trev` → none remain).

| # | Plausible bug (the mutant) | Caught? | By which test |
|---|---|---|---|
| M1 | Candidate mint reverted (`loop.py` shell branch mints no effect) | CAUGHT 7/8 | drift (a),(b),(c),(d),(e) + both flipped producer pins [RAN → 7 FAILED, KeyError: 'effect' / assert None is not None] |
| M2 | Clear-on-no-drift reverted (`replace(journal_ctx, effect=None)` → keep) | CAUGHT 2 | drift (b) (`'effect' in completed.payload`) + producer pin 1's COMPLETED half |
| M3 | Capture-time backup mirror removed (`shell_tools.py` no `snapshot.backup`) | CAUGHT 3 | drift (a) backup path, (d) restore, (f) refusal (`denied_calls 0≠1` — the call now executes) |
| M4 | Cap check reverted (`capture_prior` never refuses) | CAUGHT 4 | capture-limits: over-cap, settings-wiring, posture ×2 [RAN → 4 FAILED; the for_delete pin stayed green by design — its own check :447 was left intact] |
| M5 | `git_commit` row deleted from `effect_classification.py` | CAUGHT 3 | guard invariant (names `git_commit`), deliberate-add self-test, matrix reverse parity [RAN → 3 FAILED, `assert not ['git_commit']`] |
| M6 | Bare rollback executes (dry-run branch disabled in `cli/main.py`) | CAUGHT 8 | CLI: all 5 TestThePlan fail-first class + 3 coarse plan tests [RAN → 8 FAILED] |
| M7 | WEAKENED TEST probe: read-only test's `assert scope_effects == []` dropped | NOT CAUGHT (18 tests green — no test catches a weakening of itself); load-bearing shown by M14/M15 | — |
| M8 | Both flipped pins textually reverted to the Wave-1 form | CAUGHT 2 | both pins FAIL against the landed T-103 code [RAN → 2 FAILED] — the flip was necessary, not cosmetic |
| M9 | Settle comparison inverted (`!=` clears on drift, keeps on no-drift) | CAUGHT 6 | drift (a),(b),(c),(d) + both pins |
| M10 | `--coarse --yes` refusal removed (falls through to plain `--yes`) | CAUGHT 2 | CLI: named-reason refusal + per-file-scope-executes-nothing |
| M11 | Posture branches swapped (require_rollback ⇒ proceeds irreversibly) | CAUGHT 2 | capture-limits posture seam ×2 |
| M12 | Lock keyed by unresolved path (aliases diverge) | CAUGHT 1 | `test_link_aliases_share_one_lock` [RAN → 1 FAILED exactly there] |
| M13 | Per-effect backup subdir dropped (`workspace-backups` shared) | CAUGHT 2 | drift (a) + (d) location equality asserts |
| M14 | `EFFECT_BEARING_EVENT_TYPES` widened with `TOOL_CALL_PROPOSED` (window-1 phantom) | CAUGHT 3 | drift (a),(c) exact-list + (b) via the registry-empty assert — the assert M7 dropped is exactly what catches this in (b) |
| M15 | M14 + M7 combined (bug + weakened test) | CAUGHT 5 elsewhere | drift (a),(c) + W1's producer ordering/window-1 phantom pins — the bug class is caught even with (b) weakened, but (b) itself goes silent |
| M16 | Raise-arm drops the candidate (`loop.py:406-415` clears effect on FAILED) | **SURVIVOR** | 76 tests green across drift + producer + loop + journal — the "candidate rides FAILED" contract is unpinned for the shell surface |
| M17 | `_drift_detail` removed (drift log loses added/removed/modified) | **SURVIVOR** | 18 green — logging seam unpinned |

**Balance:** 17 src mutants → 15 caught, 2 survivors. Fail-before/pass-after re-confirmed independently for 49 of the 57 new/changed tests (the rest reasoned, §1). The wave's own fail-first records (6/6 drift RED on wave-base, 14 CLI RED + collection ImportError, guard ImportError + row-deletion RED) are consistent with everything I re-derived; no claim failed verification.

## 4. Flakiness evidence and test-suite health

* **Sleeps/waits:** the only `time.sleep` is 0.05 s inside a locked critical section (`test_same_path_writers_serialize`); the lock tests use generous timeouts (5/10 s) and order-agnostic exact-order assertions. `test_link_aliases_share_one_lock`'s negative wait `not acquired.wait(0.3)` can only false-PASS (never false-FAIL) under extreme scheduler delay, and the post-release `assert acquired.is_set()` completes the detection — a disclosed detection window, not a flake.
* **Time-dependence:** none — no `datetime.now/utcnow` assertions anywhere in the five files; the epoch-scan oracles use fixed `datetime(1970,1,1,UTC)` with their own saturation assert [VERIFIED tests/cli/test_rollback_cli.py:266].
* **Order dependence:** [RAN all five files in reversed order and a duplicate back-to-back run → 71 passed, identical counts]. Each CLI test seeds its own scope and asserts on its own rows; `_total_ledger_rows` is read within a single test only. FakeBlobStore/`_PATH_LOCKS` are fresh per test (tmp_path keys never collide; `_PATH_LOCKS` grows per-process but keys are unique per test).
* **Shared mutable fixtures:** none new — FakeBlobStore is function-scoped; monkeypatch seams verified live at call time (registry `_SCAN_LIMIT`, classification `MUTATING_RUNTIME_TOOLS`/`TOOL_EFFECT_DECISIONS`).
* **Real-filesystem writes outside tmp_path — the NEED's mirror-pollution question, answered empirically:** [RAN `find ~/.paa -newer <marker> | wc -l` before/after running tests/coder/test_shell_drift.py + tests/effects/test_producer.py + tests/cli/test_rollback_cli.py → **0 new files under the real ~/.paa; no `workspace-backups` directory created**]. The hazard is real in general — `capture_pre_manifest` writes under `get_settings().home` [VERIFIED shell_tools.py:401] and `Settings.home` defaults to `~/.paa` absent `PAA_HOME` [VERIFIED config.py:63] — but every journalled-loop-with-BashTool test in the tree isolates: all 6 drift tests take `paa_home`; all 3 TestShellPreManifest tests take it (test 2 gained it exactly for the mirror, W2-IMPL-02 §2.3(c)); the CLI suite has the autouse `_isolated_home`. Direct `BashTool.run()` tests never reach the capture seam (its only caller is `loop.py:538`). The one pre-existing hazard shape (a future journalled harness without `paa_home`) is worth a convention pin (§6 P3).
* **Test-suite health:** 71 passed ×3 runs (including reversed order); 0 skips/xfails in the wave files; ruff clean on all five [RAN → `All checks passed!`].

## 5. Findings (T-R-W2-nnn)

* **T-R-W2-001 (MINOR) — the raise/cancel arms' candidate carry is unpinned (M16 survivor).** The landed contract — "tool-raise / cancel → no post-compare is possible, the candidate rides FAILED (refuse-don't-guess)" [VERIFIED loop.py:406-415, :431-439 + report §4.2] — has no shell-surface pin: clearing the effect in the raise arm survives 76 tests. A regression here silently loses the undo record for a shell that raised mid-mutation — the same hole class the wave's own fail-first (e) exists to kill. No code change requested (the code is correct); the gap is a missing test (§6 P1).
* **T-R-W2-002 (MINOR) — doctor's capture-cap row landed untested.** `paa doctor` renders "capture cap / N bytes per prior state" [VERIFIED cli/main.py:660-664]; no test in the tree asserts it (grep over tests/ → only test_capture_limits pins the field, not the doctor row). The config field itself is pinned (TestTheCapConfig), so this is a display contract left unlocked — listed under changed_behavior_without_tests.
* **T-R-W2-003 (NIT) — drift-detail logging unpinned (M17 survivor).** The recovery agent's §11.1 fix (`_drift_detail` added/removed/modified counts) is verified correct by reading but no caplog pin exists; removing it entirely goes green. The W2-IMPL-01 report's "Operability" long-run answer (every drift decision logs) is currently unenforceable.
* **T-R-W2-004 (NIT) — the swept FAILED effect's registry visibility is unasserted in (e).** Test (e) pins the FAILED row's carried `{kind, action, id}` and exactly-once, but not that `EffectRegistry.effects_for_scope` surfaces it — the compensable-surface link for the crash-window record. (M14 shows the registry read path is otherwise well defended.)
* **T-R-W2-005 (NIT) — private-seam coupling in TestCrashWindow._capture_ctx.** The drill calls `loop._build_journal_ctx` / `_capture_for_journal` [VERIFIED tests/coder/test_shell_drift.py:355-365] — the documented house pattern (the W1 file-tool drill), breaks loudly on a rename, but couples the test to private API. Disclosed, not actionable.
* **T-R-W2-006 (NIT) — `capture_prior_for_delete` at-cap boundary untested.** Over-cap is pinned for the delete path; exactly-at-cap is pinned only for `capture_prior`. One-line sibling of `test_a_prior_exactly_at_the_cap_is_captured`.

**Weakening audit (mandated):** zero weakened or deleted tests found. The 4 modified pre-existing CLI tests gained `--yes`/`--coarse`/`mode` assertions only; original assertions unchanged [VERIFIED diff hunks]. The two flipped pins invert stale Wave-1 expectations that the landed T-103 code factually falsifies (M8 proves the old text fails) — a truthfulness flip, not a weakening; each flip re-pins MORE than before (byte-equality to the candidate, the real subprocess mutation).

## 6. Missing edge cases and tests (prioritized, with sketches)

* **P1 — raise-arm/cancel-arm candidate carry (kills M16).** Sketch: in `TestDriftEffects`, a `MutatingSandbox` step writes the file, then `run` raises `SandboxError` after performing the mutation (or a `HangingTool`-style tool that raises); assert `failed_calls == 1`, the FAILED row's `payload["effect"]["kind"] == "workspace_drift"`, and `EffectRegistry(...).effects_for_scope(cid)` surfaces it — the shell twin of the landed file-tool raise-arm pins. Cancel-arm variant: drive a turn that awaits a tool which raises `asyncio.CancelledError` post-mutation, assert the shielded FAILED close carries the candidate.
* **P2 — swept-FAILED registry visibility (completes (e)).** Sketch: after the existing `boot_sweep()` in test (e), add `effects = await EffectRegistry(ledger).effects_for_scope(harness.cid); assert [e.spec.kind for e in effects] == [EffectKind.WORKSPACE_DRIFT]` and `effects[0].spec.effect_id == ctx.effect.effect_id`.
* **P2 — mixed-scope `--coarse` plan.** Sketch: seed one scope with BOTH a file effect (`_seed_file_scope` shape) and a drift effect (`_seed_drift_scope` shape on the same run_id); plan with `--coarse --json` and assert the summary counts both classes and the entries interleave newest-first — today's plan tests exercise one class per scope only.
* **P2 — `capture_prior_for_delete` exactly-at-cap.** Sketch: 8-byte target, `max_bytes=8` → asserts a `recreate` spec with `prior_sha256` set (mirrors `test_a_prior_exactly_at_the_cap_is_captured`, delete vocabulary).
* **P3 — drift-detail caplog pin (kills M17).** Sketch: `structlog.testing.capture_logs()` around a mutating drift call; assert a `coder.bash.drift` event with `added == 1`, `removed == 0`, `modified == 0` (and the no-drift `coder.bash.no_drift` event on the read-only call).
* **P3 — plan rendering of an already-compensated scope.** Sketch: after `test_the_plan_maps_one_to_one…`'s executed run, re-plan WITHOUT `--json` and assert the table's `already_compensated` status word and the exit-1 counts line (the plain-table plan path for the settled case is currently exercised only in JSON).
* **P3 — journalled-bash-without-paa_home convention pin (pollution hard-fence).** Sketch: a conventions-style guard asserting that any test constructing a journalled loop with `build_bash_tool` resolves `get_settings().home` inside a tmp path (or: monkeypatch `Path.home` in the drift harness and assert the mirror lands under tmp) — turning the NEED's pollution hazard from "audited today" into "locked forever".

## 7. What I could not verify

* The original (pre-recycle) `tests/coder/test_shell_drift.py` is unrecoverable — the file was LOST to the sandbox recycle; the recreated file's equivalence to the original is attested only by W2-IMPL-01R's §11.2/§11.3 record (6/6 RED on the wave base, verbatim RED shapes). I verified the recreated file's realness independently (M1/M2/M3/M9/M13/M16/M17 all behave as a faithful pin of the §4.1/§4.2 design), which is the strongest available substitute for the lost original.
* The T-106 producer wiring (fs_write_tools.py `capture_prior_for_mutation` call sites) is deferred to a later wave by NEED — the cap seam is landed and pinned, but no live producer branches on the posture yet; my M4/M11 mutants exercise the seam directly, not through a producer. The saturation pin's handler-removal RED was verified by reasoning + the implementer's mutant record, not re-run (M6's 8 REDs cover the same door's plan path).
* `mypy` on the five test files was not run (house practice runs mypy on src; implementers' records cover the src side). The orchestrator's full-suite gate (7,436/246/2/0) was not re-run per instructions.
* The guard's docs-parity tests depend on `docs/modules/effects.md` content that W2-IMPL-03R re-anchored; I verified the current text satisfies them (9/9 green) but did not audit every matrix row's `path:line` citation against src — that was W2-IMPL-03R's own §3.3 audit, and the docs-lock suite covers citation targets.

— W2-TREV-01, 2026-12-16. Evidence commands re-runnable from the repo root; all mutants executed in `/tmp` clones (removed). The shared tree was never modified by this review (write-set: this report + COMMS).
