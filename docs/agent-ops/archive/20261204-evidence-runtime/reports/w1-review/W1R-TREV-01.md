<!-- ORCH-DIGEST:START -->
agent: W1R-TREV-01 | scope: wave 1R / T-002R test-quality review | verdict: APPROVE-WITH-CHANGES
tests_reviewed: 25 | fail-before/pass-after confirmed: 5 / reasoned: 20 / not-possible: 0
findings: BLOCKER 0 | MAJOR 1 | MINOR 3 | NIT 3
flaky_suspects: none
missing_edge_cases: P1 3 | P2 3 | P3 6
mutation_survivors: 5 of 8 plausible bugs not caught (S1 cross-surface digest coherence, S2 precedence pairs, S3 null digest, S4 timed_out/resource_killed arms, S5 non-dict event data)
changed_behavior_without_tests: none
confidence: high (every claim evidence-tagged; fail-before re-proven independently in a removed temp worktree; 25/25 scoped tests passed twice byte-identically; the one MAJOR finding was re-derived from code, not taken from any report)
<!-- ORCH-DIGEST:END -->

# Test quality review — W1R-TREV-01 (T-002R, wave 1R)

Reviewer: W1R-TREV-01 (independent test-quality reviewer, READ-ONLY). Run: 20261204-evidence-runtime. Branch reviewed: `evrt/w1r-reconcile-harden` at `11d2715`.

## 0. Method

1. Read the brief `docs/agent-ops/archive/20261204-evidence-runtime/briefs/W1R-TREV-01.md`, `templates/STANDING-ORDERS.md`, and the implementer brief `briefs/W1-IMPL-01-T-002R.md` (acceptance criteria §3, ORCH decisions A-006/A-007) BEFORE touching the implementer's report.
2. Read all three new test files in full and traced every imported fixture/helper to its definition:
   - `tests/attest/test_report_states.py` → helpers `_observe_a_fake_test_run`, `_observe_a_signalled_run`, `_attest`, `_resign_with_truncated_diff`; imports `paa.attest.bundle.load_or_generate_key/read_manifest`, `paa.attest.format.chain_steps/sign_attestation`, `paa.attest.verify.read_section/verify_bundle`, `paa.cli.main.app`, `paa.ledger.events.canonical_json`. [VERIFIED tests/attest/test_report_states.py:55-60]
   - `tests/attest/test_hostile_classes.py` → helpers `_fake_observe_bundle`, `built` fixture; imports `Approval/build_bundle/load_or_generate_key/read_manifest` (bundle.py), `read_section/verify_bundle`, `ObserveBundle` (observe/bundle.py). [VERIFIED tests/attest/test_hostile_classes.py:48-56]
   - `tests/recorder/test_verifier_policy_digest.py` → helpers `_event_sha/_rechain/_write_events/_read_events/_create/_edit_summary`; imports `GENESIS/RunRecord/verify_record` (recorder/record.py), `canonical_json` (ledger/events.py). [VERIFIED tests/recorder/test_verifier_policy_digest.py:39-44]
3. Read the code under test: `src/paa/recorder/record.py::verify_record` (759-883) + `policy_digest` (145-155) + the append-time stamping (570-603) + summary writer (732-751); `src/paa/attest/verify.py::_derive_state` (451-505), `_consistency_check` (347-448), `_read_blob` (257-294), `verify_bundle` (508-885); `src/paa/cli/attest.py::EXIT_BY_STATE` (52-59) and the `verify` command (349-453).
4. Formed per-test assessments and a mutation table BEFORE opening the implementer's report (brief §3 order).
5. THEN audited `reports/w1-impl/W1-IMPL-05-T-002R.md` (fail-before claim, §7 evidence) against what the tests actually assert, and against `reports/w0r-investigation/W0R-INV-capture.md` §2.5.
6. Scoped runs ONLY after the background gate finished (`/tmp/gate_w1r_1.log` contains `GATE_W1R_DONE`): `pytest tests/attest tests/recorder -q -p no:cacheprovider`, the three new files twice for flakiness, plus an independent fail-before reversal check in a temp worktree.

Evidence tags per STANDING-ORDERS §5. I never edited any repository file other than this report and COMMS.md appends.

## 1. Per test/suite assessment

25 tests across 3 files (12 attest-report/hostile + 8 digest… exact split below). "Fails without fix?" distinguishes (a) tests that pin NEW behavior added by T-002R (the digest recompute) — must fail at `6bb746b`; (b) tests that pin ALREADY-SHIPPED behavior — assessed by mutation (would the assertion notice a plausible regression?).

### 1.1 `tests/attest/test_report_states.py` (7 tests)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `test_a_policy_rejected_bundle_exits_four` (:175) | YES: exit code 4 through real `paa verify` door + `POLICY_REJECTED` in output + `"✗" not in output` (integrity intact) + `verdict.ok` + `verdict.state` | Pins shipped behavior; mutation-verified (swapped exit codes, dropped rejection-grading → caught). Honest producer: real observe + real attest build with `approval="cli:operator:rejected:vetoed"` | YES: tmp_path home, real git ws, subprocess git only | NO — everything through real doors | Strongest test of the file: also proves rejections are recorded, not refused, with integrity green |
| `test_an_unknown_outcome_bundle_exits_six` (:193) | YES: exit 6 + `UNKNOWN_OUTCOME` + state via `verify_bundle` | Pins shipped behavior; caught by same mutations. Honest producer: real `paa observe` child that writes a file then SIGTERMs itself — classification tuple `{"state":"signalled","workspace_changed":true}` comes from the real observer, no fixture faking | YES (signal is synchronous `os.kill(os.getpid(), SIGTERM)`, no timing race) | NO | The honest-producer construction is the right call: it pins the derivation on exactly the tuple the observer emits |
| `test_an_incomplete_bundle_exits_five` (:209) | YES: baseline `VERIFIED_WITH_WARNINGS` → after re-sign `verdict.ok is True` AND `state == "INCOMPLETE"` AND exit 5 + `INCOMPLETE` in output | Pins shipped behavior; caught (exit-code swap, precedence swap truncated→INVALID, dropped truncated trigger). The `ok is True` assertion matters: pins that INCOMPLETE is NOT graded INVALID | YES | Seam judged HONEST (A-007): `_resign_with_truncated_diff` (:238-300) uses the builder's own helpers (`load_or_generate_key`, `chain_steps`, `sign_attestation`, `read_manifest`, `canonical_json`) + the producer's OWN key; the re-signed header field-set (:282-292) matches the verifier's reconstruction byte-for-byte (verify.py:736-748) and house precedent `test_a_forged_resignation_is_intact_but_untrusted` (test_verify.py:651-702). Verifier/CLI/mapping untouched — the A-007 "closest honest seam" contract is met, and the unreachability of an honest producer is itself documented (bundle.py:835 hardcodes `truncated: False`) | |
| `test_a_drifted_head_fails_the_consistency_check` (:328) | YES: `result.ok is False`, `consistency` check failed, prose `"run head"` + `"!= attested head"` named, `state == "INVALID"` | Pins shipped behavior; caught (dropped drift branch, INVALID-state drop). Fixture drifts ws path AND git head AND file count at once — every branch has something to name | YES (function-scoped fixture, rebuilt per test) | NO | |
| `test_a_drifted_workspace_fails_the_consistency_check` (:339) | YES: exact prose "the run's workspace is not the attested workspace" | Caught (dropped workspace branch) | YES | NO | |
| `test_a_drifted_file_count_fails_the_consistency_check` (:347) | YES: prose "run saw … diff attests" | Caught (dropped/off-by-one count comparison — see mutation M6) | YES | NO | |
| `test_a_consistency_failure_is_exit_one_through_the_door` (:355) | YES: exit 1 + `INVALID` + `consistency` in CLI output | Pins the INVALID→exit-1 mapping through the door; caught by exit-swap mutation | YES | NO | |

### 1.2 `tests/attest/test_hostile_classes.py` (10 tests)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `test_a_traversal_digest_in_the_blob_index_is_refused_before_a_path_is_built` (parametrized ×4: `../../etc/passwd`, `z`*64, `…gggg`, `../`*21+`x`) (:151-193) | YES: structured `blobs` check fails, `"malformed content digest"` named, role quoted — NOT "doesn't throw" | Pins shipped behavior; caught (regex removal → path built from hostile name; e.g. `../../etc/passwd` would attempt `blobs/../../etc/passwd.bin` and yield `missing blob`/`unreadable` prose instead of the refusal) | YES | NO | Right length/not-hex + non-ASCII + two traversal shapes covered. Missing: empty digest, 65-hex, uppercase-hex (P3, §6) |
| `test_a_traversal_digest_in_an_evidence_row_is_refused_by_the_consistency_door` (:195) | YES: `consistency` check fails with `"malformed content digest"` AND `evidence:<run_id>` named | Pins the SECOND digest surface (signed evidence rows); caught (dropping the `_read_blob` guard inside `_consistency_check` → path built) | YES | NO | Clever: rewrites the section blob in place so the signed row is the hostile carrier; hash door also fails (acknowledged in docstring) — the point is the consistency door never treated the row as a path |
| `test_a_symlinked_blob_delivering_foreign_bytes_fails_the_hash_door` (:229) | YES: `"content does not hash to its name"` | Pins containment-by-hash; caught (removing the hash re-check in the blobs loop → symlinked foreign bytes verify green) | YES | NO | Symlink to attacker bytes OUTSIDE the bundle; asserts nothing written/mutated implicitly (verifier is read-only) |
| `test_a_symlinked_blob_delivering_the_true_bytes_still_verifies` (:250) | YES: `result.ok is True` — the NEGATIVE space of the hash door | Would catch an over-reaction "fix" (refusing symlinks outright) — a test most suites forget | YES | NO | Documents the design decision (content, not path, is the artifact) |
| `test_a_duplicated_field_with_identical_bytes_verifies_unchanged` (:275) | YES: `ok is True` after byte-level duplicate insertion | Caught by a parser that started rejecting duplicate keys (over-reaction guard) | YES | NO | Byte-level line duplication, not a dict trick — honest fixture |
| `test_a_duplicated_field_with_a_divergent_value_is_a_manifest_edit` (:298) | YES: `signature` check fails with `"signed_over"` named | Caught (any canonicalization/pinning weakening that let last-wins divergence slip) | YES | NO | Divergent value LAST = the actual JSON duplicate-field attack shape |
| `test_an_oversized_evidence_blob_fails_the_consistency_door_naming_the_bound` (:330) | YES: BOTH `blobs` and `consistency` checks fail with `"blob exceeds the verifier's size bound"` | Caught (removing the stat-before-read bound → oversized read proceeds; removing the evidence read path's bound → consistency silent) | YES: `monkeypatch.setattr(verify_module, "MAX_BLOB_BYTES", 1024)` — module attribute patch, restored by monkeypatch | NO (monkeypatch on a constant is not mocking the unit under test; `_read_blob` still runs for real) | Asserting the bound message on the blobs door implicitly proves stat-before-read (a hash failure would have said "does not hash to its name" instead) |

### 1.3 `tests/recorder/test_verifier_policy_digest.py` (8 tests)

| Test | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| `test_the_verifier_recomputes_the_policy_digest` (:113) | YES: `verdict.ok is False`, `summary_ok is False`, `"policy_digest"` named in problems | **THE fix test** — must fail at `6bb746b` (no recompute door). Audited independently: see §4 (confirmed 5 failed / 3 passed at pre-fix tree) | YES: tmp_path, real `RunRecord`, no sleeps/clock dependence beyond `created_at` fields | NO: real `verify_record` door | The attack is the doc's own promise class: summary edited in place with stale digest (record-format.md:93-99) |
| `test_an_honest_record_passes_the_recompute` (:135) | YES: `ok is True` + `summary_ok is True` — the recompute-MATCH path | Pins exactness (a paranoid recompute that flagged honest records would fail this) | YES | NO | Required counterpart; present |
| `test_a_summary_without_the_digest_key_is_not_graded_on_it` (:146) | YES: `summary_ok is True`, no `policy_digest` problem — the additive-compat rule | Caught (a verifier that demanded the key on old records) | YES | NO | Backward-compat pinned explicitly |
| `test_a_non_object_policy_is_named_not_crashed` (:164) | YES: structured problem, `ok False` — not an exception | Caught (isinstance guard removed → `policy_digest(list)` → `canonical_json` works on lists actually… see M4 analysis; the guard that matters is the mapping-shape refusal) | YES | NO | |
| `test_a_rechained_record_with_a_stale_stamp_is_refused` (:187) | YES: `chain_ok is True` (re-chain coherent!) + `ok is False` + `summary_ok is False` + `policy_config` named | **Fix test #2** — must fail at `6bb746b`. Audited: see §4 | YES | NO | `_rechain` re-derives the chain with the record's OWN construction (module `_ENVELOPE` tuple mirrors record.py:134) — honest rewrite helper, not a mock |
| `test_an_event_without_the_stamp_key_is_not_graded_on_it` (:226) | YES: `summary_ok is True`, no `policy_config` problem | Caught (grading absence) | YES | NO | Old events compat, both surfaces covered (summary + event) |
| `test_a_forged_digest_value_is_refused_wherever_it_claims` (param ×2: summary/event) (:250) | YES: `ok False` + `"policy_digest"` named | Caught (comparing to a constant, or only checking one surface) | YES | NO | Event variant honestly notes chain_root also goes stale — assertion tolerant of that |

## 2. Coverage of the changed lines/branches (the T-002R diff)

The fix commit `fa173e3` changes `verify_record` only: the digest door at `src/paa/recorder/record.py:825-869`.

| Branch | record.py line | Covered by |
|---|---|---|
| summary stamped, policy dict, recompute MATCHES | 838→847 (no branch) | `test_an_honest_record_passes_the_recompute` |
| summary stamped, recompute MISMATCHES | 847-853 | `test_the_verifier_recomputes_the_policy_digest` |
| summary stamped, policy NOT a dict | 841-846 | `test_a_non_object_policy_is_named_not_crashed` |
| summary digest key ABSENT | 838-839 (`stamped is not None` false) | `test_a_summary_without_the_digest_key_is_not_graded_on_it` |
| event stamp present, recompute MISMATCHES | 863-869 | `test_a_rechained_record_with_a_stale_stamp_is_refused`, `test_a_forged_digest_value_is_refused_wherever_it_claims[event]` |
| event stamp ABSENT (additive compat) | 858-860 | `test_an_event_without_the_stamp_key_is_not_graded_on_it` |
| event `data` NOT a dict (silent skip) | 858 | **NOT covered** — see finding F-2 / P2 sketch |
| summary digest present but `null` (door skipped) | 838 (`stamped is not None` false) | **NOT covered** — see finding F-1 (MAJOR) / P1 sketch |
| record with ZERO `policy_config` events (summary door still runs) | 854-856 loop no-ops | NOT covered directly (low value, P3) |

Attest-side changed files (`a99b011`) are test-only + a doc table; the code under them was already shipped — coverage assessed via mutation in §3.

## 3. Mutation thinking

Named mutations (each is a plausible single-token or dropped-check bug):

| # | Plausible bug (mutation) | Caught? | By which test |
|---|---|---|---|
| M1 | Swap two exit codes in `EXIT_BY_STATE` (e.g. `POLICY_REJECTED: 5`, `INCOMPLETE: 4`) | **CAUGHT** | `test_a_policy_rejected_bundle_exits_four` + `test_an_incomplete_bundle_exits_five` assert the exact process exit through the door (and the state string in output, so a prose-only swap cannot save it) |
| M2 | Invert state precedence in `_derive_state` (e.g. check `truncated` before `rejected`; or return `INCOMPLETE` when not ok) | **PARTIALLY** — see survivors S1/S2: the pairwise precedence between POLICY_REJECTED / UNKNOWN_OUTCOME / INCOMPLETE is only pinned at single-trigger bundles; no test combines two triggers | `test_an_incomplete_bundle_exits_five` pins truncated→5 only when nothing else fires; the pair-combinations are untested (P1 sketch E-3) |
| M3 | Drop the tamper check in `_read_blob` (`_HEX64_RE` guard removed → hostile digest becomes a path) | **CAUGHT** | traversal parametrized test (`malformed content digest` would disappear; path construction would yield `missing blob` prose instead) + evidence-row variant |
| M4 | Drop the summary-digest recompute (revert `fa173e3`) | **CAUGHT — FAILS BEFORE FIX** | `test_the_verifier_recomputes_the_policy_digest` (audited at `6bb746b`: failed) + `test_a_rechained_record_with_a_stale_stamp_is_refused` (also failed pre-fix) |
| M5 | Wrong canonicalization key order (drop `sort_keys` in `canonical_json`) | **CAUGHT** | `test_an_honest_record_passes_the_recompute` (honest record would no longer recompute), plus every honest-bundle test in the attest suite (signature over canonical bytes) |
| M6 | Off-by-one in the drift comparison (`obs_count != diff_count` → `>=` / `>` mutation) | **CAUGHT (asymmetric)**: the drift-firing direction alone survives `>=` on the drifted fixture (3>=2 still drifts), but the honest direction flips: honest bundles have equal counts, so `>=` fires drift on them and `test_a_policy_rejected_bundle_exits_four` (`"✗" not in output`, `verdict.ok`) fails | honest-side green tests are the guard — this is why `test_an_honest_record_passes_the_recompute` and the exit-4 test's integrity-green assertions matter |
| M7 | Drop the `signed_over` recomputation in the signature door (verify.py:755) | **CAUGHT** | `test_a_duplicated_field_with_a_divergent_value_is_a_manifest_edit` (divergent duplicate would verify green) |
| M8 | Drop the event-stamp door (event half of record.py:854-869) | **CAUGHT — FAILS BEFORE FIX** | `test_a_rechained_record_with_a_stale_stamp_is_refused` (`chain_ok is True` + refusal pins the door exists on a coherent chain) |

**Survivors (plausible bugs NOT caught by the suite as written):**

- **S1 — cross-surface digest disagreement (the summary-only coherent rewrite).** Attacker edits `summary.policy` to a different policy, recomputes `summary.policy_digest` over the edited policy (trivial — no signature on the summary), leaves the chain-protected `policy_config` event intact. Both recompute doors pass individually; the record verifies GREEN while the summary contradicts the chain-protected event stamp. `verify_record` never compares `summary.policy_digest` to the stamped digest of the `policy_config` event (record.py:838-869 has no cross-comparison). The test file's docstring claims a fully coherent rewrite is "indistinguishable from an honest record by any offline check" — that is only true when BOTH surfaces are rewritten; the summary-only rewrite is distinguishable exactly because the event stamp rides the chain. This contradicts the format doc's own "tamper-evident transitively via the chain root" (record-format.md:93-99). **MAJOR finding F-1; P1 sketch E-1 (needs a small code change + test — outside my write-set).**
- **S2 — precedence-pair states:** a bundle that is both rejected AND signalled (expected POLICY_REJECTED/4 today), both rejected AND truncated (4), or both signalled AND truncated (6/UNKNOWN) — no test combines triggers, so any reordering of the middle three precedence branches survives. P1 sketch E-3.
- **S3 — `summary.policy_digest: null` bypass:** `stamped is not None` treats an explicit JSON `null` as absence, so a summary with `policy_digest: null` and an edited policy verifies green; the EVENT door treats null as a mismatch (membership test at record.py:858 then value compare) — the two doors disagree on null. P1 sketch E-2 (needs code decision + test).
- **S4 — `timed_out` / `resource_killed` classification arms** of the UNKNOWN_OUTCOME trigger (verify.py:494) are never driven by any test (only `signalled` is). Dropping `"timed_out"` from the membership tuple survives. P2 sketch E-5.
- **S5 — non-dict `policy_config` event data** silently skips the stamp door (record.py:858). P2 sketch E-4.

Count: **5 survivors of 8 named mutations** (S1–S5), all of which have ready-to-write sketches in §6.

## 4. Fail-before audit and scoped runs (post-gate)

### 4.1 The implementer's fail-before evidence, audited against the artifacts

The implementer's claim (W1-IMPL-05-T-002R.md §7/§11): at pre-fix tree `6bb746b`, `tests/recorder/test_verifier_policy_digest.py` → `5 failed, 3 passed`, the five being exactly the recompute-pinning tests (`test_the_verifier_recomputes_the_policy_digest`, `test_a_non_object_policy_is_named_not_crashed`, `test_a_rechained_record_with_a_stale_stamp_is_refused`, and both `test_a_forged_digest_value_is_refused_wherever_it_claims` params), the three passing being the absence-tolerance tests. Method: temp worktree at `6bb746b` + `PYTHONPATH=/tmp/wt-digest/src` pin (the editable install otherwise shadows the worktree — a trap they caught and documented, with `inspect.getsource(verify_record)` proving the pre-fix code ran).

My independent audit of that claim's components:
- The pre-fix tree is the parent of `fa173e3`: `git log --oneline -3 fa173e3` → parent `6bb746b`. [RAN → confirmed]
- The five/split matches my own reading of which tests depend on the recompute door: the three tolerance tests assert only that ABSENCE is not graded, which the pre-fix code trivially satisfies; the other five assert refusal of digest defects the pre-fix `verify_record` cannot see. [VERIFIED against record.py:825-869 (fix) and the test assertions]
- My own reversal run: see §4.3.

### 4.2 Scoped runs (after `GATE_W1R_DONE` appeared in /tmp/gate_w1r_1.log)

Gate outcome observed (context only — the gate is orchestrator-owned): the full-suite pytest step exited 0 (`PYTEST_EXIT=0` in /tmp/gate_w1r_1.log); the trailing `STATUS_EXIT=1` is the README generated-status block drifting from `scripts/status.py` output (test count 6,804 vs current 6,779) — a docs-staleness signal, not a test failure, and not my write-set.

- [RAN `/home/z/.venv/bin/python -m pytest tests/attest tests/recorder -q -p no:cacheprovider` -> exit 0, 197 collected, zero F/E marks in the progress lines (repo `addopts = "-q --strict-markers --strict-config"`, pyproject.toml:130; the summary line is suppressed in this environment, so the dot-count/exit-code pair is the evidence)]
- [RAN the three new files, run 1: `/home/z/.venv/bin/python -m pytest tests/attest/test_report_states.py tests/attest/test_hostile_classes.py tests/recorder/test_verifier_policy_digest.py -q -p no:cacheprovider` -> exit 0, 25 dots, 0 F]
- [RAN the same three files, run 2, ~2 s later -> exit 0; `diff` of the two output files -> byte-identical (`IDENTICAL_OUTPUT`) — 25/25 passed twice, no ordering or timing sensitivity observed]
- Suite totals reconcile with the implementer's §7 claim: 119 attest + 78 recorder = 197 [VERIFIED against their report line: "tests/recorder 78p, tests/attest 119p"]
- Exit-code mapping coverage is now complete through the door across the attest suite: 0/1/3 pre-existed in tests/attest/test_cli.py (:79, :127, :178, :200, :294), 4/5/6 + the INVALID-via-consistency exit 1 are the new files' contribution.

### 4.3 Independent fail-before reversal (temp worktree, removed after)

- [RAN `git worktree add /tmp/wt-trev 6bb746b` -> detached worktree at the pre-fix tree (parent of `fa173e3`); copied `tests/recorder/test_verifier_policy_digest.py` into the worktree (test files were untracked at 6bb746b)]
- [RAN `PYTHONPATH=/tmp/wt-trev/src … -c "import paa; …; print('policy_digest' in inspect.getsource(verify_record))"` -> `/tmp/wt-trev/src/paa/__init__.py` + `False` — the interpreter provably ran the pre-fix `verify_record` (same PYTHONPATH trap the implementer documented)]
- [RAN `PYTHONPATH=/tmp/wt-trev/src … -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` -> **exit 1, `5 failed, 3 passed in 0.88s`**; the five failures are exactly `test_the_verifier_recomputes_the_policy_digest`, `test_a_non_object_policy_is_named_not_crashed`, `test_a_rechained_record_with_a_stale_stamp_is_refused`, `test_a_forged_digest_value_is_refused_wherever_it_claims[presence0]`, `test_a_forged_digest_value_is_refused_wherever_it_claims[presence1]` — identical split to the implementer's §7 claim (their timing 0.73s, mine 0.88s)]
- [RAN `git worktree remove /tmp/wt-trev --force` -> removed; `git worktree list` -> only the main tree at 11d2715. No repository file was modified by the reversal.]

**Fail-before verdict: CONFIRMED independently.** 5 of 25 new tests fail at the pre-fix tree and pass post-fix; the other 20 pin shipped behavior by design (mutation-checked in §3).

### 4.4 Flakiness assessment

- The three new files: two full runs, byte-identical output, 25/25 both times. No sleeps, no polling, no wall-clock assertions anywhere in them (the only time-sensitive inputs are `created_at`/`started_at` fields that are hashed or echoed, never compared to a bound).
- `test_an_unknown_outcome_bundle_exits_six` uses a real SIGTERM — `os.kill(os.getpid(), signal.SIGTERM)` is synchronous self-delivery, and the observer's classification is read after the child is reaped, so there is no race window in the test itself. POSIX-only semantics [ASSUMED: Linux/macOS CI; the repo is already POSIX-bound — `fcntl.flock` at record.py:206]. On Windows the harness would die without signal semantics; out of scope for this repo's targets.
- The parametrized traversal tests and the monkeypatched `MAX_BLOB_BYTES` oversized test are module-attribute-patched via monkeypatch (auto-restored) — no leakage between tests observed across the ×2 runs.
- flaky_suspects: **none**.

## 5. Findings

| ID | Severity | Location | Evidence | Recommended fix |
|---|---|---|---|---|
| R-W1R-01 | MAJOR | `src/paa/recorder/record.py:838-869` + `tests/recorder/test_verifier_policy_digest.py:24-28` | The digest door recomputes each surface against ITSELF (summary policy vs summary stamp; event payload vs event stamp) but never compares the two surfaces to each other. A summary-only coherent rewrite (edited policy + recomputed summary digest, chain-protected event left intact) verifies GREEN [DERIVED: both doors pass individually; no cross-comparison exists in the cited range]. This contradicts the format doc's own promise "The policy is tamper-evident transitively via the chain root" [VERIFIED docs/interfaces/record-format.md:93-99] — the chain-protected event stamp would expose exactly this edit. The test file's docstring overstates the bound: "a fully coherent rewrite … is indistinguishable from an honest record by any offline check" [VERIFIED test_verifier_policy_digest.py:22-28] is only true when BOTH surfaces are rewritten; the summary-only rewrite is distinguishable because the shipped producer appends `policy_config` with the SAME policy the summary carries [VERIFIED src/paa/recorder/core.py:254-258] and exactly once per run [VERIFIED: sole `append("policy_config", …)` call site in src/paa]. | Small `verify_record` addition: when both surfaces carry a digest, require agreement (design decision needed for hypothetical multi-`policy_config` records — shipped producer emits exactly one). Pair with sketch E-1. Needs an implementer; outside my write-set. |
| R-W1R-02 | MINOR | `src/paa/recorder/record.py:839` vs `:858-863` | Absence semantics disagree between the doors: the summary door tests `stamped is not None` (so an explicit JSON `null` digest SKIPS the door entirely — a summary with `policy_digest: null` and an edited policy verifies green), while the event door tests membership (`"policy_digest" not in data`) and then compares the value (so a `null` stamp is REFUSED as a mismatch). Same tamper, opposite outcomes, keyed by which surface it lands on. | Treat present-but-null/non-string digests as defects on both surfaces. Sketch E-2. |
| R-W1R-03 | MINOR | `src/paa/recorder/record.py:858` | A `policy_config` event whose `data` is not a JSON object silently skips the stamp door (`not isinstance(data, dict) … : continue`). A swapped payload reshaped to a list/string escapes the door that the stale-stamp test otherwise pins; the chain alone cannot see it after a coherent re-chain. | Refuse non-object `policy_config` data as a defect (or, if ORCH rules the skip honest, pin it explicitly). Sketch E-4. |
| R-W1R-04 | MINOR | `src/paa/attest/verify.py:471-505` | State precedence is pinned only at single-trigger bundles: no test combines rejected+signalled, rejected+truncated, or signalled+truncated, so any reordering of the POLICY_REJECTED / UNKNOWN_OUTCOME / INCOMPLETE branches survives the suite (mutation survivor S2). | Sketch E-3 (three pairwise tests). |
| R-W1R-05 | NIT | `tests/attest/test_report_states.py:154-162` | Traversal parametrize omits the empty digest, uppercase hex (`A`*64), and 65-char hex — all refused by the same regex but unpinned shapes of it. | Sketch E-6. |
| R-W1R-06 | NIT | `src/paa/attest/verify.py:494` | The UNKNOWN_OUTCOME trigger's `timed_out` and `resource_killed` arms are never driven; only `signalled` is. Dropping an arm from the membership tuple survives. | Sketch E-5. |
| R-W1R-07 | NIT | `tests/recorder/test_verifier_policy_digest.py:89-98` | The `_create` helper appends `policy_config` with `{"mode": "ask"}` while the summary policy is the four-key dict — the two surfaces legitimately differ, unlike the real producer (`core.py:254-258` appends the SAME `spec.to_json()` the summary carries). Harmless today (no cross-comparison exists), but if R-W1R-01's cross-check lands, `test_an_honest_record_passes_the_recompute` would fail against the honest fix unless this helper is aligned first. | Align `_create`/append payloads with the producer invariant when implementing E-1. |

Severity ledger: BLOCKER 0 | MAJOR 1 | MINOR 3 | NIT 3.

## 6. Missing edge cases and tests (prioritized; ready-to-write sketches for the test-hardening agent)

Conventions observed in the suite and reused below: newspaper-headline English names, module docstring states the pinned contract, `tmp_path` + `monkeypatch.setenv("PAA_HOME", …)` + `reset_settings_cache()` fixtures, `pytestmark = pytest.mark.requires_attest` for attest files, `-p no:cacheprovider` when running. The working interpreter is `/home/z/.venv/bin/python` (the repo `.venv` has no pytest — same fact W0R-INV-capture §3.1 recorded).

### P1 (must add)

**E-1 — cross-surface digest coherence (closes R-W1R-01; needs the paired `verify_record` change).**
- File: `tests/recorder/test_verifier_policy_digest.py`, class `TestTheVerifierRecomputesThePolicyDigest`.
- Name: `test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp`.
- Fixture reuse: `_create`, `_edit_summary`, `_read_events` as-is; FIRST align `_create` to append the same policy dict the summary carries (R-W1R-07): `record.append("policy_config", {"mode": "ask", "allow": [], "deny": [], "ask": []})`.
- Body: create + append policy P1 + finalise. Then:
  ```python
  from paa.recorder.record import policy_digest
  def coherent_rewrite(summary):
      summary["policy"] = {"mode": "bypass", "allow": [], "deny": [], "ask": []}
      summary["policy_digest"] = policy_digest(summary["policy"])
  _edit_summary(record.run_dir, coherent_rewrite)
  verdict = verify_record(record.run_dir)
  assert verdict.chain_ok is True          # the untouched event chain is coherent
  assert verdict.ok is False and verdict.summary_ok is False
  assert any("policy_config" in p for p in verdict.problems)
  ```
- Exact assertion intent: the refusal must name the disagreement between the summary's digest and the `policy_config` event's chain-protected stamp (implementer picks the final prose; assert on `"policy_config" in p` at minimum, on the new prose once written).
- Expected failure mode TODAY: `verdict.ok is True` — both recompute doors pass individually and nothing cross-compares (record.py:838-869). The test RED requires the one-block addition to `verify_record` (compare `summary["policy_digest"]` against every present `policy_config` stamp; shipped producer emits exactly one, equal to the summary policy — core.py:254-258). Flag the code half to the orchestrator: it is a `record.py` change beyond the hardening agent's test-only scope.

**E-2 — null-digest bypass (closes R-W1R-02; needs a one-line code decision).**
- File: `tests/recorder/test_verifier_policy_digest.py`, class `TestTheVerifierRecomputesThePolicyDigest`.
- Name: `test_a_null_digest_is_a_refused_claim_not_an_absent_one`.
- Fixture reuse: `_create` (aligned per E-1), `_edit_summary`.
- Body:
  ```python
  def null_digest_and_edited_policy(summary):
      summary["policy"]["mode"] = "bypass"
      summary["policy_digest"] = None
  _edit_summary(record.run_dir, null_digest_and_edited_policy)
  verdict = verify_record(record.run_dir)
  assert verdict.ok is False and verdict.summary_ok is False
  assert any("policy_digest" in p for p in verdict.problems)
  ```
- Expected failure mode TODAY: `verdict.ok is True` — `summary.get("policy_digest")` returns `None` for both absent and null, so `stamped is not None` skips the door (record.py:838-839); the event door's membership test (record.py:858) shows the intended semantics. Fix: grade a present-but-null/non-string digest as a defect.

**E-3 — state precedence pairs (closes R-W1R-04; pure pinning, passes today).**
- File: `tests/attest/test_report_states.py`, new class `TestTheStatePrecedenceOrder` after `TestTheExitCodeContract`.
- Fixture reuse: `_observe_a_fake_test_run`, `_observe_a_signalled_run`, `_attest`, `_resign_with_truncated_diff` — all existing; no new machinery.
- Three tests:
  1. `test_a_rejected_bundle_that_also_ran_signalled_grades_the_rejection` — `test_bundle = _observe_a_signalled_run(git_ws, home)`; `bundle = _attest(git_ws, home, test_bundle, approval="cli:operator:rejected:vetoed")`; `runner.invoke(app, ["verify", str(bundle)])` → `assert result.exit_code == 4` and `assert "POLICY_REJECTED" in result.output`. (POLICY_REJECTED outranks UNKNOWN_OUTCOME — verify.py:476 precedes the evidence loop at :481.)
  2. `test_a_rejected_bundle_with_a_truncated_manifest_grades_the_rejection` — build rejected as above, then `_resign_with_truncated_diff(bundle, home / "attest" / "attest-key.json")` → exit 4 again (rejected precedes the truncated trigger at verify.py:501).
  3. `test_a_signalled_run_with_a_truncated_manifest_is_still_unknown` — signalled observe bundle, normal approval, then `_resign_with_truncated_diff(...)` → `assert result.exit_code == 6` and `assert "UNKNOWN_OUTCOME" in result.output` (UNKNOWN precedes INCOMPLETE, verify.py:481 vs :501).
- Expected failure mode if regressed: any reordering of the three middle branches flips one of these exits (6↔4↔5), so all three precedence edges are pinned.

### P2 (should add)

**E-4 — non-object `policy_config` data (closes R-W1R-03; needs a code decision).**
- File: `tests/recorder/test_verifier_policy_digest.py`, class `TestTheEventStampInvariant`.
- Name: `test_a_policy_config_event_whose_data_is_not_an_object_is_named`.
- Fixture reuse: `_create`, `_read_events`, `_rechain`, `_write_events`; after rewriting `config["data"] = ["not", "an", "object"]` call `_rechain(lines)`, `_write_events`, and update `summary["chain_root"]` to the new root (the stale-stamp test at :214-218 shows the exact five lines).
- Assertion: `verdict.ok is False` and a problem naming `policy_config` (prose per the chosen fix).
- Expected failure mode TODAY: the stamp door's `not isinstance(data, dict) … continue` (record.py:858) silently skips it → `verdict.ok is True` → test RED until `verify_record` grades non-object data on a `policy_config` event as a defect. If ORCH instead rules the skip honest, write the test green asserting the skip WITH a comment saying so — either way the behavior stops being implicit.

**E-5 — the other UNKNOWN_OUTCOME arms (closes R-W1R-06; pure pinning).**
- File: `tests/attest/test_report_states.py` (or a shared attest helper module if the hardening agent prefers — the `ObserveBundle`-direct pattern already lives in `tests/attest/test_hostile_classes.py:92-103`).
- Name: `test_a_timed_out_run_with_unreconciled_effects_is_unknown` (+ a `resource_killed` twin).
- Body: copy `_fake_observe_bundle` with `classification={"state": "timed_out", "workspace_changed": True}`; `build_bundle(test_bundles=[...], approvals=[Approval(... approved ...)], key=load_or_generate_key(tmp_path/"home"/"attest"/"attest-key.json"))`; `runner.invoke(app, ["verify", str(out)])` → `assert result.exit_code == 6` + `assert "UNKNOWN_OUTCOME" in result.output`.
- Note: needs the `built`-style env fixture (`PAA_HOME` + `reset_settings_cache`) — reuse `test_hostile_classes._isolated_home`. Passes today (verify.py:494); catches the dropped-arm mutation only.

**E-6 — hostile digest shapes (closes R-W1R-05; pure pinning).**
- File: `tests/attest/test_hostile_classes.py`, extend the existing parametrize list at :154-162 with `"A" * 64` (uppercase — regex is `[0-9a-f]` only), `"ab" * 33` (65 chars, right alphabet), and `""` (empty). All must yield the same `malformed content digest` structured refusal; no new fixtures needed.

### P3 (nice to have)

- **E-7** — a record with NO `policy_config` event at all (`_create(tmp_path)` then `finalise()` without any append beyond the automatic `run_started`): `verify_record` → `ok is True`, summary door still grades the stamped digest. Pins the loop no-op path (record.py:854-856). File: same digest test file.
- **E-8** — canonicalization unicode pin: honest record whose policy carries non-ASCII keys/values and nested containers (`{"mode": "ask", "note": "café ☕", "nested": {"键": "值"}}`) appended as `policy_config` AND set as summary policy; verify green. Pins `ensure_ascii=False` canonicalization (events.py:41-54) across both digest surfaces; catches an accidental `ensure_ascii=True` flip or a key-order regression. File: same digest test file.
- **E-9** — byte-level duplicate key in `record.json` (duplicate `"policy"` line, divergent LAST value): with a stale digest it must fail exactly like the edited-summary test (parse-last-wins feeds the recompute). Cheap addition next to `_edit_summary`.
- **E-10** — replay/idempotency: call `verify_record(run_dir)` twice, assert both verdicts equal on `ok/chain_ok/summary_ok/seq_ok/torn_tail/problems` — the door is read-only by contract; a verifier that mutated the record (or cached state) breaks this.
- **E-11** — oversized policy value (a ~2 MB string inside `summary.policy`): recompute stays exact and fast; documents that the summary door has no size bound (read_summary reads the whole file) — informational; if it turns out to hang or misbehave, that is a finding, not a test failure.
- **E-12** — manifest.json itself symlinked to attacker bytes: the manifest door reads through the link; a forged manifest fails signature/`signed_over` exactly like an in-place edit. Optional symmetric companion to the blob-symlink pair.

Clock/timezone: reviewed and NOT a gap for these tests — the digest recompute covers `summary.policy` only (no timestamps inside), and the chain envelope's `at` fields ride the digest they were written with (no re-derivation from wall clock anywhere in the new code paths) [VERIFIED record.py:838-869, verify.py:451-505]. Symlink races (TOCTOU between `stat` and `read` in `_read_blob`): inherent to verifying a local directory once; not unit-testable deterministically and out of scope for a pinning suite — noted, not sketched.

## 7. What I could not verify

- The full suite itself: never run by me (orchestrator-owned gate). I only read its log: `PYTEST_EXIT=0` at completion, and the `STATUS_EXIT=1` README-drift signal (stale generated test count 6,804 vs current 6,779) — the drift itself is the orchestrator's to regenerate; I did not touch README.md. [VERIFIED /tmp/gate_w1r_1.log tail]
- `docs/modules/eval.md` and the docssite corpus: outside my brief (test-quality of T-002R); I did not review their content. Their 65-passed scoped claim is consistent with the gate's full-suite exit 0, which I read but did not run. [UNKNOWN beyond that]
- Windows/macOS behavior of the signalled-run producer (POSIX assumed, see §4.4).
- Whether any future producer could legitimately emit MULTIPLE `policy_config` events — the shipped producer emits exactly one (core.py:258, sole `append("policy_config", …)` call site in src/paa); the cross-surface rule in E-1/R-W1R-01 would need a stated policy if that ever changes [ASSUMED: one-per-run is the format's intent; record-format.md:63 lists `policy_config` without multiplicity language].
- Runtime behavior of E-11 (2 MB policy) — proposed, not executed; it is a sketch, not a run.

## 8. Verdict

**APPROVE-WITH-CHANGES.**

The 25 tests are good work product: behavior-asserted through real doors, honest fixtures (including the difficult A-007 seam, judged honest against house precedent `test_a_forged_resignation_is_intact_but_untrusted`, tests/attest/test_verify.py:651-702), deterministic ×2 (byte-identical output), and the fix-pinned digest tests independently confirmed to fail before `fa173e3` (my own worktree reversal: 5 failed / 3 passed at `6bb746b`). No blocker.

What stands between this suite and complete is the P1 hardening list — above all **R-W1R-01, the cross-surface digest coherence gap**, which is both a missing test AND a missing check in `verify_record` (the fix closes less than the format doc promises at record-format.md:93-99), plus the two one-line refusal decisions (R-W1R-02 null digest, R-W1R-03 non-object event data) and the precedence-pair pins (R-W1R-04). All carry ready-to-write sketches in §6; the three that need `record.py` changes (E-1/E-2/E-4) must be routed to an implementer, not the test-hardening agent alone.

Reviewed tree: `evrt/w1r-reconcile-harden` @ `11d2715`. No repository files were edited by this review (this report + COMMS appends only); the /tmp worktree used for the reversal was removed.
