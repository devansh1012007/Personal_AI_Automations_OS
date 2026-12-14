<!-- ORCH-DIGEST:START -->
agent: W4-TREV-01 | task: T-010,T-011 | scope: wave-4a independent TEST review | status: COMPLETE
verdict: APPROVE-WITH-CHANGES
tests_reviewed: 175 collected (83 tests/review + 92 tests/ci) | fail-before/pass-after confirmed: 1 / reasoned: 5 / not-possible(new-file): documented per module
findings: BLOCKER 0 | MAJOR 3 | MINOR 3 | NIT 3
top_3_risks: (1) T-W4-001 review stage reviews a JSON-preserving TAMPERED diff section while recording the manifest-declared sha — class untested, mechanism demonstrated by reviewer; (2) T-W4-002 the fail-closed strict DEFAULT is unpinned at the workflow/action level — flipping `strict: ${{ inputs.strict || 'true' }}` to `'false'` greens exit-3 on every PR and NO test fails; (3) T-W4-003 binding_check.py is only ever fed hand-shaped fixtures — the real `paa verify --json` item-2 value format is pinned nowhere, so a rendering drift reds every real PR run and no repo test catches it.
files_changed: 1 (this report)
mutation_survivors: 3 of 15 plausible bugs not caught (strict-default flip; review-side tampered section; review-reader duplicate-key collapse — caught CI-side, uncaught review-side)
flaky_suspects: none (two full runs identical, all-dot, no F/E/S)
changed_behavior_without_tests: none
confidence: high (counts re-collected, suites run twice green, three mechanisms demonstrated live; severity calls argued from code reads)
last_comms_line_read: [2026-12-14T17:13:07Z] ORCH -> ALL | DECISION | W4 | gate w4a-1 RED … repair W4-FIX-01 landed 2b68f5a … reviewers W4-REV-01 + W4-TREV-01 dispatched read-only in parallel
<!-- ORCH-DIGEST:END -->

# Test quality review — W4-TREV-01 (wave 4a: T-010 review stage, T-011 paa-verify action)

## 0. Method

Blind-first honored: all 9 test files, all code under test (`src/paa/review/{model,analyzer,schema,__init__}.py`, the `paa review` door in `src/paa/cli/main.py`, `src/paa/cli/observe.py`, `.github/actions/paa-verify/{action.yml,binding_check.py}`, `.github/workflows/bundle-verify.yml`) plus the spec sentences (`NEW_PRODUCT_SPEC.md:284-292` P1.1, `:318-320` P1.4, `:378-386` six states) were read BEFORE the implementer reports. Findings below were formed first; the reports were then claims-audited (§5). Runs (all read-only, scoped):

- [RAN `.venv/bin/python -m pytest tests/review tests/ci -q` → 175 progress dots, all pass, exit 0 (run 1, run 2: identical output — determinism confirmed)]
- [RAN `.venv/bin/python --collect-only -q` → tests/review: analyzer 23, cli_door 13, observe_tail 8, review_stage 16, schema 23 = **83**; tests/ci: action_steps 15, binding_check 45, summary 13, workflow_shape 19 = **92**]
- [RAN tamper mechanism demo (reviewer's own script, /tmp, no repo writes): JSON-preserving tamper of a real bundle's diff blob → `from_attested_bundle` returns findings over tampered text, no refusal — T-W4-001 evidence]
- [RAN duplicate-key demo: a `paa-review/1` file with a duplicated `findings` key → `read_review` keeps the LAST value silently — T-W4-004 evidence]
- [RAN binding mutation demo (copy of binding_check.py in /tmp with the head comparison deleted): mismatched head binds with exit 0 → `test_a_foreign_head_refuses_naming_the_mismatch` would fail → the report's fail-before mechanism claim is real]

Note on evidence integrity: literal fake tokens inside test fixtures (e.g. `ghr_…`, `AKIA…`, `-----BEGIN … PRIVATE KEY-----`) are displayed to this agent as `[REDACTED:*]` placeholders by the sandbox's secret scanner; on-disk content was confirmed real via byte counts (`ghr_`×3 in conftest, `AKIA`×4/`BEGIN`×1/`xox`×1/`sk-ant`×1 in test_analyzer) and by the suites passing — the fixtures genuinely match the analyzer patterns they claim to trip.

## 1. Per-suite assessment

| Suite | Asserts behavior? | Fails without fix? | Deterministic/isolated? | Over-mocked? | Notes |
|---|---|---|---|---|---|
| tests/review/test_analyzer.py (23) | Yes — findings/severity/refusals/ids, not internals | New-file: pins are the enforcement (docstring states it; literal vocab/caps) | Yes — pure function, no I/O; budget-boundary test ~16 MiB in memory, bounded | No | Best-in-file: boundary is inclusive (`test_a_diff_at_the_budget_is_reviewed_not_refused`), bytes-not-chars budget pin |
| tests/review/test_review_stage.py (16) | Yes — golden findings, identity recomputed independently, refusals by name | New-file pins; identity pin is genuinely load-bearing (recomputed from disk) | Yes — real bundles via `build_bundle`, isolated PAA_HOME, tmp_path | No — REAL `read_section` seam, real crypto, real git | Oversize test builds a real ~17 MiB bundle through the whole path — the right way |
| tests/review/test_schema.py (23) | Yes — tag/version refusal, hostile gate, strict loader | New-file pins | Yes | No | Traversal near-misses (`a..b`, `…/x`) stay accepted — good negative testing |
| tests/review/test_cli_door.py (13) | Yes — exit codes 0/1/2, output sentences, tree-hash no-write | Revert → collection error; reversal tests are property guards | Yes — CliRunner, real bundle | No | `test_the_review_stage_writes_nothing_during_a_review` hashes the whole tree — excellent |
| tests/review/test_observe_tail.py (8) | Yes — 11 numbered items, correlation-last, exit 1 on failed subject | TRUE fail-before: at 0669794 the tail printed only three dim lines [VERIFIED git show 0669794:src/paa/cli/observe.py:194-206] | Yes — real e2e observe runs, isolated home | No | Correlation-last test (2b68f5a) is the live regression test for the actual gate failure |
| tests/ci/test_binding_check.py (45) | Yes — exit codes + named refusal sentences | New-file; mechanism validated by reviewer's mutation run | Yes — module-scoped read-only load; one real subprocess | No — the REAL action script, loaded from its repo path | The pin class (constants vs live `paa`) is the right drift guard |
| tests/ci/test_action_steps.py (15) | Yes — bash gates EXECUTED, not grepped | New-file | Yes — minimal env, GITHUB_STEP_SUMMARY at tmp files, timeout=30 | No | Extracts the literal `run:` block; asserts gates read inputs from env, never `${{ inputs.* }}` interpolation — injection-safe shape pinned |
| tests/ci/test_summary.py (13) | Yes — inert rendering, bound, named absences, unwritable target → 1 | New-file | Yes | No — escape helpers pinned EQUAL to the canonical `paa.report.escape` implementation | Fence-length arithmetic asserted, not assumed |
| tests/ci/test_workflow_shape.py (19) | Yes (structural) — triggers, permission floor, digest pins, token lock | New-file; the interface-doc test has a true pre-state violation | Yes | n/a | `main`-pin default, quoted `"on":`, head-wiring pin all hard-coded |

House style: newspaper-headline names throughout ✓; module docstrings pin contracts (incl. honest FAIL-BEFORE statements) ✓; tmp_path everywhere ✓; `COLUMNS` pinned against rich wrapping ✓.

## 2. Coverage of changed lines/branches, error paths, boundaries

- T-010: every pattern in the analyzer's closed vocabulary trips (incl. both binary markers); defang/inert-excerpt/determinism/ids pinned; 16 MiB budget at +1 and at-boundary; builder golden, identity, wall-time, two-run agreement, self-contract; refusals: absent dir, foreign/non-JSON manifest, no-sections, no-diff-section, missing blob, non-UTF-8 blob, over-budget (through the REAL seam, under the verifier's 64 MiB cap — the budget is reachable, exactly as the analyzer docstring promises); truncation 512 over a REAL 520-finding bundle; door: human/JSON/empty-diff/usage-2/four refusal doors; reversal: hostile planted artifact, exit-table import pin, no-import-graph grep, tree-hash no-write. Observe tail: wiring, correlation-last, failed subject, JSON contract, healthy/hostile/foreign/absent bundles.
- T-011: constants drift-pinned against the live package; happy/mismatch/case/sha256/superset bindings; mismatch, missing/short/ambiguous head; absent item 2, git-unavailable, live provenance, drifted label; missing file/dir/dangling-symlink/symlink-to-oversize/traversal/oversize/foreign/missing tag/duplicate keys/unparseable/non-object/12±1 items/bad state/exit-state disagreement/string+bool exit_code/duplicate item key/control-char identity/spoofed second head; verdict: strict-only-0, allow-warnings adds exactly 3, policy sentence, unknown code, non-integer, missing file; summary: 7 injection classes, bound, named absences, GITHUB_STEP_SUMMARY write, unwritable → 1, bounded note; gates: trust/bundle/pin executed for real; workflow: triggers, permissions, tokens, door, pins, digest-vs-ci.yml, input surface, stdlib-only imports, secret wiring, head wiring, interface-doc replacement.

## 3. Mutation thinking (15 plausible bugs)

| # | Plausible bug | Caught? | By which test |
|---|---|---|---|
| 1 | binding_check strict default inverted (no-flag argv accepts warnings) | YES | test_binding_check::test_strict_mode_allows_only_verified (no-flag argv must refuse 1/3/4/5/6) |
| 2 | Workflow strict fallback flipped: `strict: ${{ inputs.strict \|\| 'true' }}` → `\|\| 'false'` (every PR runs --allow-warnings; exit-3 T1-only bundles read green) | **NO — T-W4-002** | none (grep confirms `strict` appears in tests/ci only as an input-name check) |
| 3 | Exit-3 read as success anywhere in the verdict path | YES | test_strict_mode… + test_exit_three_refuses_in_strict_mode_naming_the_policy + test_allow_warnings_adds_exactly_exit_three |
| 4 | Binding compares the wrong field (item 1, wrong label, live provenance) | YES | test_a_drifted_label_refuses / test_a_live_provenance_identity_refuses / test_an_absent_item2_refuses |
| 5 | Head comparison deleted / always-bind | YES (mechanism demonstrated) | test_a_foreign_head_refuses_naming_the_mismatch — reviewer ran the exact mutation: mismatch binds exit 0 → test fails |
| 6 | Empty trust self-asserted pass (gate becomes a skip) | YES | test_action_steps::test_empty_trust_refuses_naming_the_missing_material (executed bash, exit 1) + test_the_refusal_step_is_gated_on_the_empty_trust_input (exact `if:` pin) + workflow secret-wiring pin |
| 7 | Analyzer executes bundle content (eval/exec on diff text) | YES, incidentally | golden diff text would crash execution → door/review tests error; no explicit no-exec pin (T-W4-009, NIT) |
| 8 | Findings leak into exit codes (door exits ≠0 on critical findings) | YES | test_the_human_door_reports_findings_as_evidence_and_exits_zero (golden bundle carries a critical finding, exit 0 asserted) + JSON-door twin |
| 9 | Unescaped untrusted string into $GITHUB_STEP_SUMMARY | YES | test_summary.py: newline/fence/ANSI/bidi/bound + equivalence pin vs canonical escape; gates' own lines are constants |
| 10 | Oversized payload accepted | YES (both tasks) | review: maxItems gate + builder truncation + 16 MiB budget (+1/boundary/bytes); CI: 1 MiB bound + symlink-to-oversize |
| 11 | Duplicate JSON keys collapsed | SPLIT | CI: YES (test_duplicate_json_keys_refuse_instead_of_collapsing, real `object_pairs_hook`). Review reader: **NO — T-W4-004** (demonstrated: last value silently wins) |
| 12 | Correlation-last invariant broken again | YES | test_observe_tail::test_the_observe_tail_keeps_the_correlation_last_and_renders_the_summary — this exact bug happened (gate w4a-1 RED) and the repair added this test |
| 13 | Mutable pin accepted (`main`, 7-char sha, metachars) | YES | test_the_paa_pin_shape_gate (executed: refusal + `PIN_REF` not exported) |
| 14 | Foreign version tag reinterpreted | YES | review: paa-review/2 + missing tag + reader tag refusal; CI: paa-report/2 + missing tag |
| 15 | Tampered section blob reviewed as if signed | **NO — T-W4-001** | none (reviewer demonstrated acceptance) |

3 survivors of 15 — none BLOCKER (every core behavior has a test; survivors are edge classes / defaults), three MAJOR.

## 4. Determinism/isolation, over-mocking, reversal

- **Determinism/isolation**: [RAN twice → identical all-dot output]. No sleeps, no network, no wall-clock assertions beyond a 60 s ceiling on `review_time_ms`; `generated_at`/clock excluded from equality pins (`test_two_reviews_of_one_bundle_agree_except_their_clock`); autouse `_isolated_home` (tmp PAA_HOME + settings-cache reset before/after); COLUMNS pinned. Cost: ~2 m22 s for the combined scope (real Ed25519 + git + two full `paa observe` e2e runs) — acceptable, honest weight. One impurity (T-W4-007 NIT): `test_a_traversal_path…` writes `escape.json` into the shared pytest tmp root via `tmp_path/".."/"escape.json"` instead of staying inside its own `tmp_path`.
- **Over-mocking**: none found. T-010 tests build REAL bundles (real crypto, real git) and read them through the real `read_section` seam; the door tests run the real CLI. T-011 loads the REAL `binding_check.py` from its repo path, plus one real `subprocess` CLI invocation, and executes the REAL bash gate blocks under bash with runner-shaped env. The only "stub-adjacent" surface — runner semantics (`if: always()`, GITHUB_ENV propagation, sed output parsing) — is honestly declared structural/untested in the implementer report and cannot be unit-tested without a runner.
- **Reversal**: T-010 reverted → `tests/review` fails at import; observe-tail tests fail on the missing block (true fail-before, verified at wave base). T-011 reverted → `tests/ci` fails (BINDING/action/workflow files absent → load/read errors); the surviving property guards (`verify_is_byte_identical…`, exit-table pin) intentionally do not fail — they are guards, not feature tests.

## 5. Claims audit (implementer reports)

| Claim | Verdict |
|---|---|
| IMPL-01: "tests/review (82 tests)" | STALE-but-honest: 82 at ed708d5; the W4-FIX-01 repair added the correlation-last test → 83 collected today, and W4-FIX-01's verbatim output shows 83 dots. Counts reconcile. |
| IMPL-01: scoped run "ALL GREEN" | [RAN] — 83/83 pass, twice. |
| IMPL-01: fail-before "rg 'paa-review' src/ → 0 hits" at pre-wave HEAD | [VERIFIED git show 0669794:src/paa/review → path did not exist]; the stated mechanism (collection fails on revert) is sound. |
| IMPL-01: reversal tests prove identical verify exits with/without a review artifact | [VERIFIED test_cli_door.py:237-271] — planted hostile artifact, byte-identical exit/state asserted; exit-table + import-graph + tree-hash pins present. |
| IMPL-01: "`read_section` … the tamper-evident read seam" | OVERSTATED: `read_section` (verify.py:888-896) does NOT verify the blob digest (its own docstring: consumers needing certainty must call `verify_bundle` first; `from_attested_bundle` never does). This wording fed the test plan's blind spot (T-W4-001). |
| IMPL-02: "89 functions / 92 collected" with per-file counts | [VERIFIED] — 15+45+13+19 = 92 collected (two parametrized loops expand 13→15, 12→13); exactly matches disk. |
| IMPL-02: tests/ci 92 passed, exit 0 | [RAN] — 92/92 pass, twice. |
| IMPL-02: fail-before = new-file-only, mechanism stated | Sound; and the ONE mechanism the report names for the binding tests ("a copy of the script with the head comparison deleted fails the mismatch/identity classes") I reproduced live — real. |
| IMPL-02: "tests/conventions HANGS" | SUPERSEDED by ORCH's 16:49:59Z correction: the import-sweep is SLOW (~3 m20 s), not hung; per my brief I did not run it. |
| IMPL-02: hostile classes covered list (§9) | Mostly true; two listed classes are thinner than claimed: "traversal" (CI) is really just "non-JSON file refused" (T-W4-007), and non-UTF-8 report bytes are handled by the loader but never tested (T-W4-005). |

## 6. Findings

- **T-W4-001 (MAJOR)** — tests/review/test_review_stage.py + src/paa/review/model.py: the review stage never checks that the diff blob's bytes hash to the manifest-declared `diff_section_sha256`; a JSON-preserving tamper (rewrite `git.diff` in the blob at the content-addressed path) is reviewed without refusal and the artifact records the DECLARED sha as `target.diff_section_sha256` while the findings are over tampered text. [RAN demo: tampered bundle → `github-token` finding over tampered line, `diff_section_sha256 == declared sha == True`, no refusal]. No test covers the class. Damage bounded (evidence-not-authorization; `diff_sha256` of the actually-reviewed text is the honest tell) but the artifact's identity claim is false under tamper, and the brief names "tampered head" as a required hostile class.
- **T-W4-002 (MAJOR)** — tests/ci/test_workflow_shape.py: the fail-closed DEFAULT is unpinned at the workflow/action level. The workflow's `strict: ${{ inputs.strict || 'true' }}` fallback (bundle-verify.yml:110) and the action's `strict` input `default: "true"` (action.yml:123) are asserted nowhere; flipping the fallback to `'false'` greens `VERIFIED_WITH_WARNINGS` (e.g. T1-only captures — precisely what §6.3's non-zero exit-3 exists to prevent) on every pull_request and no test fails. This is a stated-claim edge (P1.1 bullet 5; the action header says "strict mode (the default)").
- **T-W4-003 (MAJOR)** — tests/ci/test_binding_check.py: producer↔consumer seam untested. Item 2's VALUE format is hand-mirrored in the fixture (`"ws · head {head} · 2 commits"`, :107) and pinned nowhere against the real door (only the LABEL and constants are drift-guarded; the real builder at src/paa/report/model.py:673-683 happens to match today). If the door's item-2 rendering drifts (sha truncated, token renamed), `binding_check check` refuses every real report — the action becomes always-red in production — and no repo test catches it. Both sides are unit-perfect against hand-made fixtures of each other; one integration test closes it.
- **T-W4-004 (MINOR)** — tests/review/test_schema.py / src/paa/review/schema.py:428: `read_review` parses with plain `json.loads`, so duplicate JSON keys in a `paa-review/1` file collapse silently (last wins) — demonstrated. The CI binding script refuses duplicates by name; the review contract (evidence surface) does not, and no test pins either behavior for it.
- **T-W4-005 (MINOR)** — tests/ci/test_binding_check.py: no non-UTF-8 report-file test. The loader handles `UnicodeError → "report is unreadable"` (binding_check.py:216-218) but the class (mirrored on the review side) is unpinned here.
- **T-W4-006 (MINOR)** — tests/ci/test_binding_check.py: the "missing required field" loop (generated_at/state/bundle_id/exit_code/items) is only partially exercised (tag/state/exit-code shapes yes; deleting `generated_at`/`bundle_id`/`items` never asserted).
- **T-W4-007 (NIT)** — tests/ci/test_binding_check.py:315-327: `test_a_traversal_path_outside_the_workspace_refuses_by_name` misleads: the path resolves INSIDE the shared pytest tmp root, the file is fully read, and the refusal reason is "not parseable JSON" (the loader has no traversal rule on an operator-supplied path — arguably correct, but the name oversells; also writes outside its own tmp_path subdir).
- **T-W4-008 (NIT)** — tests/review/test_analyzer.py: the "never executes bundle content" rule is enforced only incidentally (hostile input would crash). A cheap explicit pin (no `subprocess`/`eval` reachable; or a side-effect-free scan over a payload that would detonate if executed) would make the §4.2 claim structural.
- **T-W4-009 (NIT)** — tests/review/test_observe_tail.py: the item-10 flood bound (`[:5]` manifest errors, "> N more not shown", observe.py:348-353) is code-pinned but untested; a bundle with 100 manifest errors is unexercised.

No BLOCKERs: every core behavior (golden review, exit contracts, fail-closed gates, trust refusal, binding match/mismatch, correlation-last) has a load-bearing test. No critical/major issue with the passing tests' own correctness: none passes for the wrong reason on its own terms — the MAJORs are missing classes/pins, not broken assertions.

## 7. Missing edge cases — prioritized, ready-to-write

| P | Sketch | File:assertion |
|---|---|---|
| P1 | `test_a_tampered_diff_section_is_refused_or_honestly_recorded` — build golden bundle; rewrite the diff blob's JSON `git.diff` in place (JSON-preserving); assert `from_attested_bundle` either raises `ReviewRefused` naming the digest mismatch, OR returns a result whose `diff_sha256 != manifest-declared sha` AND does not claim the section identity — then tighten the code to refuse. | tests/review/test_review_stage.py::TestTheStructuredRefusals |
| P1 | `test_the_strict_default_is_fail_closed_in_both_files` — assert `'strict: ${{ inputs.strict \|\| 'true' }}'` verbatim in bundle-verify.yml and `re.search(r'  strict:\n(?:.*\n)*?    default: "true"', ACTION)` (mirror the paa_pin-default test); both must refuse `default: "false"` / `\|\| 'false'`. | tests/ci/test_workflow_shape.py |
| P1 | `test_the_real_verify_door_output_binds` — reuse the conftest `golden_bundle`; run `paa verify <bundle> --trust <key> --json`; write payload to tmp report; assert `binding_check.main(["check", "--report", rpt, "--expected-head", <head from the bundle>]) == 0`. Pins the item-2 VALUE contract producer↔consumer in one seam. | tests/ci/test_binding_check.py |
| P2 | `test_a_review_file_with_duplicate_keys_is_refused` — write `{"review": "paa-review/1", …, "findings": [benign], "findings": [doctored]}` as raw text; assert `read_review` raises `ValueError` naming the duplicate key (requires an `object_pairs_hook` gate mirroring binding_check.py). | tests/review/test_schema.py::TestTheReader |
| P2 | `test_a_non_utf8_report_refuses_by_name` — `path.write_bytes(b'{"report": "paa-report/1", \xff\xfe}')`; assert exit 1 + "unreadable". | tests/ci/test_binding_check.py::TestTheHostilePayload |
| P2 | `test_every_required_report_field_is_refused_when_missing` — loop `("generated_at", "state", "bundle_id", "exit_code", "items")`, delete each, assert exit 1 + `missing required field: <f>`. | tests/ci/test_binding_check.py |
| P3 | `test_analyze_diff_never_executes_its_input` — feed a diff whose added lines are `import os, subprocess; os.environ['PAA_Detonated']='1'`-shaped text; assert findings emitted, no side effects (env unchanged), no exceptions other than findings. | tests/review/test_analyzer.py |
| P3 | `test_a_manifest_error_flood_is_bounded_in_item_10` — synthetic bundle with 100 manifest_errors; assert exactly 5 named + one "> 95 more not shown" row. | tests/review/test_observe_tail.py::TestTheTailBuilder |
| P3 | Rename/reshape T-W4-007's traversal test to `test_a_report_path_that_is_not_a_report_refuses` (keep inside tmp_path; assert the real reason). | tests/ci/test_binding_check.py |

## 8. What I could not verify

- GitHub-runner semantics (`if: always()` summary on refusal paths, GITHUB_ENV propagation, sed-based output parsing in the verdict step) — structural greps only; needs a first real run [UNKNOWN].
- `tests/conventions` / full suite — forbidden by brief (slow import-sweep, ~3 m20 s, per ORCH 16:49:59Z correction).
- The pip-install step's behavior against a real pinned release — network surface, not unit-testable here [UNKNOWN].
- Whether my `[REDACTED:*]` view hid any additional fixture nuance beyond token literals — mitigated by on-disk byte counts and green runs [ASSUMED residual risk: low].
