<!-- ORCH-DIGEST:START -->
agent: W1R-REV-02 | scope: wave 1R / T-002R delta review of commits 70571bd, e213e58, 942d430 only | verdict: APPROVE-WITH-CHANGES
findings: BLOCKER 0 | MAJOR 0 | MINOR 1 | NIT 2
claims_audit: 5 claims checked / 1 partial / 0 false (IMPR-01 disposition table)
band_aids_found: none (delta is additive refusals + pins; no suppressions, no weakened assertions found)
top_3_risks: (1) e213e58 silently deleted `class TestTheConsistencyDoor:` (tests still run, class contract lost); (2) cross-surface door is a real behavior tightening for out-of-tree writers (fail-closed, no shipped producer affected); (3) deferred R-W1R-102 writer-side stamp remains open for exotic payloads
optimizations: DO-NOW 1 | DO-LATER 0 | NOT-WORTH-IT 0
reversal_check: done (record.py delta reverted → the three fail-before tests go red; pins reverse silent by design)
confidence: high (blind on the delta first; every code claim traced to the current tree; fail-before independently reproduced in a /tmp clone; two mutation probes executed empirically; scoped runs after GATE_W1R2_DONE)
<!-- ORCH-DIGEST:END -->

# Delta review — W1R-REV-02 (T-002R, wave 1R)

Reviewer: W1R-REV-02 (delta reviewer, READ-ONLY). Run: 20261204-evidence-runtime.
Branch `evrt/w1r-reconcile-harden`; delta under review = `70571bd`, `e213e58`,
`942d430` only (each diffed against its parent). The rest of the wave was
approved by W1R-REV-01 + W1R-TREV-01 and is NOT re-reviewed here.

## 0. Method

1. Read standing orders, briefs, both wave-1R reviews (TREV §6 sketches
   E-1..E-6; REV-01 findings R-W1R-101..106) and the improvement report
   BEFORE forming findings; read COMMS.md (NEED at 16:00:07Z, DONE at 16:14:43Z).
2. Blind pass on the three `git show` diffs first (findings §2 below were
   formed before the IMPR report's §6 "what the delta reviewer should check"
   was re-read), then read every touched region in the current tree:
   `verify_record` whole digest door (record.py:759-930), producer
   `core.py:240-270`, `cli/attest.py` exit sites (:175-187, :211-223,
   :278-285, :349-453, registration main.py:1428-1429), `bundle.py`
   refusal classes, `_derive_state` (verify.py:451-505), the traversal
   regex door (verify.py:265-268), and all three touched test files
   line-by-line (old vs new via `git show <sha>^:<path>`).
3. Claims audit of W1R-IMPR-01 (§3): disposition-table claims re-derived
   from code, fail-before independently reproduced in a /tmp clone, scoped
   runs executed only after `GATE_W1R2_DONE` appeared in /tmp/gate_w1r_2.log.
4. Read-only on the repo: only this report + append-only COMMS lines.
   The /tmp clone used for the fail-before was removed after use.

## 1. Delta scope (what actually changed)

| Commit | Files | Shape |
|---|---|---|
| `70571bd` | `src/paa/recorder/record.py` (+56/-19), `tests/recorder/test_verifier_policy_digest.py` (+160/-34) | 3 refusals added inside the existing P0.1 digest door of `verify_record`; fixture aligned to the producer invariant; 3 fail-before tests + 1 backward-compat check added |
| `e213e58` | `docs/interfaces/attested-bundle-spec.md` (1 row), `tests/attest/test_report_states.py` (+164), `tests/attest/test_hostile_classes.py` (+7) | exit-2 row rewording; 3 precedence pins + 2 UNKNOWN-arm pins + 4 traversal shapes |
| `942d430` | `tests/recorder/test_record.py` (+7/-1) | one fixture special-case (`policy_config` probe payload), resolving IMPR-01's routed NEED |

No other files touched; no commits beyond the three deltas + docs commits
(80bd2bc, 5f550fe) that carry only the improvement report.

## 2. Blind-pass findings on the delta

### R-W1R2-001 [MINOR] e213e58 accidentally deleted `class TestTheConsistencyDoor:` — its tests now live inside TestTheStatePrecedenceOrder
- Location: `tests/attest/test_report_states.py:397-400` (and the class
  member block :398-457). Evidence: the hunk that inserts
  `TestTheStatePrecedenceOrder` replaced the line `class TestTheConsistencyDoor:`
  instead of inserting before it. Mechanical proof —
  `diff <(git show e213e58^:tests/attest/test_report_states.py | sed -n '303,366p')
  <(sed -n '398,457p' tests/attest/test_report_states.py)` differs ONLY by
  the missing `class TestTheConsistencyDoor:` line (+ two trailing blanks):
  the `drifted` fixture and all four consistency tests
  (`test_a_drifted_head_fails_the_consistency_check`,
  `test_a_drifted_workspace_…`, `test_a_drifted_file_count_…`,
  `test_a_consistency_failure_is_exit_one_through_the_door`) are now members
  of `TestTheStatePrecedenceOrder`, and the old class docstring ("Evidence
  bound to the attested identity…") survives as a stray no-op string at
  class-body level (lines 398-400), after the last precedence test.
- Why it matters: coverage is NOT lost — pytest still collects the four test
  methods and the fixture still resolves (all four pass; assertions are
  byte-identical to the approved tree). But the wave's approved test
  organization was silently rewritten: the consistency door no longer exists
  as a named contract unit, `TestTheStatePrecedenceOrder`'s docstring does
  not describe its new members, and the orphaned docstring misleadingly
  documents a class that is not there. This is an unintended structural edit
  of pre-existing tests — exactly the class of change a delta review must
  surface — and a grep for the door's name now finds nothing.
- Recommended fix (one line): restore `class TestTheConsistencyDoor:` between
  line 397 and the orphaned docstring at 398. No assertion changes; scoped
  re-run of the file afterwards.
- Fail-before equivalence: n/a (structural); reversal check = the diff above.

### R-W1R2-002 [NIT] Spec exit-2 row's lead-in "at the attest doors" no longer names the verify door, whose usage errors also exit 2
- Location: `docs/interfaces/attested-bundle-spec.md:172` (the `2` row).
  Evidence: `paa verify` is registered on the main app, not as an attest
  subcommand (src/paa/cli/main.py:1429 `app.command(name="verify")(verify_command)`;
  verify defined in src/paa/cli/attest.py:349), and a malformed command line
  at it exits 2 via typer like every other command. The pre-delta row said
  "a malformed command line at the attest/verify doors"; the reworded row's
  lead-in scopes to "the attest doors", so the verify-door usage case is now
  covered only by a broad reading. The enumerated causes themselves are
  factually exact (see §4, check D): the only explicit `typer.Exit(2)` sites
  are :187 (key load), :223 (build), :285 (`pr` refuse), and `attest refused`
  is printed by exactly the two build-side handlers (:181-186, :217-222) —
  `pr`'s `_refuse` prints its message without that prefix, which the row's
  parenthetical correctly does not claim.
- Recommended fix: one word — "at the attest/verify doors" (or "the attest
  surface, including `paa verify`"). Additive precision on a versioned
  contract; nothing else in the row needs to change.

## 2.1 Mutation probes (empirical, in a /tmp clone at 942d430; clone removed after)

To answer checklist B with evidence, not reasoning alone, two named mutations
were applied to the clone's verifier and the named pins were run against the
mutated code:

- **E-5 (drop the `timed_out` arm from the UNKNOWN_OUTCOME membership tuple,
  verify.py:494):** `test_a_timed_out_run_with_unreconciled_effects_is_unknown`
  FAILS (exit-6 assertion at test_report_states.py:503 flips) — the named
  mutation is caught. The `resource_killed` twin keeps passing under this
  mutation, as designed: each arm test guards ITS arm.
- **E-6 (weaken `_HEX64_RE.fullmatch` → `.match` at verify.py:265):** all 9
  traversal-door tests STILL PASS — the fourth shape (`a`*64+`../../x`) does
  NOT catch this isolated swap, because the shipped pattern is double-anchored
  (`_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")`, verify.py:126) and the `^…$`
  anchors refuse the prefix+garbage shape even under `match`. The shape DOES
  catch the realistic mutation of rewriting the check without the end anchor
  (e.g. `re.match(r"[0-9a-f]{64}", digest)`), which is what its test comment
  honestly says ("only fullmatch (or the shipped ^…$ anchors) refuse it") —
  but the IMPR report's stronger phrasing "fails only if anchoring is dropped"
  overstates the isolated-swap coverage. Logged as claims-audit partial #5
  (R-W1R2-003, NIT). Safety is unaffected either way: the path is built from
  fixed slices of the validated string (verify.py:268), and the other three
  shapes (uppercase/65-char/empty) remain refused under every one-anchor
  mutation — re-probed green.

### R-W1R2-003 [NIT] IMPR-01 overstates the fourth traversal shape's mutation coverage (the shipped regex is double-anchored)
- Location: the claim lives in `reports/w1-improve/W1R-IMPR-01.md` §1 (row
  "REV R-W1R-106"); the landed test itself
  (`tests/attest/test_hostile_classes.py:167-168`) is accurate. Evidence:
  [RAN mutation probe, §2.1] with `_HEX64_RE.fullmatch`→`.match` at
  verify.py:265, the `a`*64+`../../x` shape is still refused because
  `_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")` (verify.py:126) carries its own
  `^…$` anchors; the shape only detects a rewrite that also drops the end
  anchor. Why it matters: future readers of the improve report (or a later
  refactor that "simplifies" to `.match` believing the shape pins it) would
  misjudge what is pinned; the shape's real value is against the anchor-less
  `re.match` idiom, which the test comment states correctly. Recommended fix:
  docs-only — reword the IMPR row to "catches the anchor-less `re.match`
  rewrite; the shipped double anchoring (^…$ + fullmatch) means the isolated
  fullmatch→match swap stays refused". No code or test change required
  (coverage precision, not a hole — same class as R-W1R-106 itself was).

## 3. Claims audit (W1R-IMPR-01 disposition table, after the blind pass)

| # | Claim (report) | Verified? | Evidence / finding |
|---|---|---|---|
| 1 | Fail-before: "3 failed, 9 passed" for the three new digest tests against the pre-fix verifier | **VERIFIED (independently reproduced)** | [RAN] /tmp clone at `1645fad` + the 70571bd test file, `PYTHONPATH=<clone>/src .venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` → the same 3 tests fail (E-1/E-2/E-4, headline `assert True is False`, `problems=()`), 8 pre-existing + the new backward-compat quick check pass = 9 passed. Worktree removed after. (Exact output quoted in §5.) |
| 2 | Producer invariant: "create(policy=P) + one append("policy_config", P), core.py:249-258, sole call site" | **VERIFIED** | [VERIFIED src/paa/recorder/core.py:249-258] `RunRecord.create(..., policy=spec.to_json())` then `record.append("policy_config", spec.to_json())`; [VERIFIED via rg] sole `append("policy_config",` call site in src/paa. The 942d430 fixture appends exactly the dict `test_record.py:_create` passes as `policy` (test_record.py:34-43 vs :405), so the aligned probe is genuinely producer-shaped. |
| 3 | Spec row "verified against cli/attest.py:175-187 and :211-223, both printing `attest refused` then typer.Exit(2)"; "the only exit-2 sites on the attest door" | **VERIFIED** | [VERIFIED src/paa/cli/attest.py:175-187, :211-223] both print `attest refused: …` then `raise typer.Exit(2)`; [VERIFIED via rg] the only explicit Exit(2) sites are :187, :223, :285 (`pr` `_refuse`, message without the prefix). Row examples map to real build refusal classes (secrets: bundle.py:130-137/387; unreadable workspace: bundle.py:383-388 git-failure refusal; unusable evidence: bundle.py:509-514/744-746). One precision nit remains (R-W1R2-002: door scope). |
| 4 | Scoped counts: tests/attest 128 passed ×2, docssite 65, tests/recorder green after the NEED fix, ruff+mypy clean | **VERIFIED (re-run after gate)** | [RAN] my own scoped runs post-`GATE_W1R2_DONE` — results in §5; all green; ruff+mypy scoped to the touched files clean. |
| 5 | R-W1R-106 row: the fourth traversal shape "is exactly the case that fails only if anchoring is dropped" | **PARTIAL** | [RAN mutation probe, §2.1] under the isolated `fullmatch`→`match` swap the shape is still refused (the shipped pattern's own `^…$` anchors do the refusing, verify.py:126), so the shape does not detect that narrow mutation; it does detect the realistic anchor-less `re.match` rewrite, which the test's own comment states accurately. Overstatement is in the report's phrasing, not in the test. |

Result: **5 claims checked, 4 verified, 1 partial (claim 5, wording not
behavior), 0 false.** The disposition table's DEFERRED entries (R-W1R-102
writer-side stamp, R-W1R-104 README regen, R-W1R-105, E-7..E-12 group) are
dispositions, not claims about the delta; E-7's body is indeed covered by the
new backward-compat quick check
(`test_a_record_without_a_policy_config_event_still_verifies`). One
bookkeeping slip, no finding: the report's ORCH-DIGEST says
"tests_added_or_strengthened: 12" while the delta adds 13 test instances
(3 fail-before + 1 compat + 3 E-3 + 2 E-5 + 4 E-6) — the gate's own README
drift (6,804 → 6,817, Δ=13) confirms 13.

## 4. The five delta questions (the task's checklist)

**A. The record.py cross-surface digest door (E-1/E-2/E-4).** PASS.
- *Surgical:* the diff touches only the digest-door block inside
  `verify_record` (record.py:825-916); no other function, no helper, no
  signature change; the three refusals append `problems[]` entries exactly
  like the pre-existing doors.
- *Offline / never executes content:* the new code reads already-parsed
  event/summary dicts and recomputes `policy_digest` (canonical_json +
  sha256) — no subprocess, no network, no eval/exec, no settings load on
  this path (re-checked the whole function; record.py:759-930).
- *Refusal prose names the disagreement:* E-1 "the summary's policy_digest
  disagrees with the policy_config event's chain-protected stamp — the two
  surfaces name different policies"; E-2 "present but is not a string — a
  claimed digest must be one that recomputes, not a null or foreign-typed
  value"; E-4 "data is not a JSON object, so its policy_digest stamp cannot
  be recomputed" (record.py:851-855, 881-884, 912-915).
- *Backward compatibility:* absence stays honest on all four shapes —
  summary without `policy_digest` (key-presence test, :848), event without
  the stamp key (:886-888), no `policy_config` events at all (`event_stamps`
  empty → cross-compare skipped, :906-909), old null-vs-absence asymmetry
  resolved in the refusing direction only for PRESENT keys. Pinned by the
  new no-event quick check and the two pre-existing absence tests, which
  were untouched apart from fixture alignment.
- *No new band-aids/suppressions:* no noqa, no try/except added, no
  special-casing by payload content, no weakened/skipped test. One judgment
  call I verified rather than assumed: non-object event data flips
  `summary_ok` — consistent with the pre-existing event-stamp refusal
  (record.py:891-897 does the same), i.e. `summary_ok` is the policy-claims
  door's verdict field, not literally "the summary file is intact". Coherent.
- *Residual honestly stated:* the fully-coherent rewrite (both surfaces +
  chain re-walked) remains indistinguishable offline — unchanged from the
  approved wave, documented in the module docstring, bounded by the bundle's
  signature, not by this door.

**B. The new pinning tests (E-3/E-5/E-6).** PASS — door-observable; each
catches its named mutation (E-5 and E-6 verified by executed mutation probes,
§2.1; E-3's three pairwise tests pin every ordering of the middle branches
against the linear if-chain at verify.py:471-505 — rejected branch :476, the
UNKNOWN evidence loop :481-497, the INCOMPLETE trigger :500-502 — so any
reorder flips exactly one exit assertion).
- E-3 (3 tests, test_report_states.py:347-397): each asserts integrity
  (`verdict.ok` — so a hidden INVALID cannot masquerade), the exit code
  through the real `paa verify` door, the state prose in output, AND
  `verify_bundle(...).state`. rejected+signalled→4 catches UNKNOWN-above-
  REJECTED; rejected+truncated→4 catches INCOMPLETE-above-REJECTED;
  signalled+truncated→6 catches INCOMPLETE-above-UNKNOWN. All three
  middle-branch order permutations are now pinned.
- E-5 (2 tests, :493-513): `timed_out` and `resource_killed` are real
  CrashClass vocabulary (observer.py:87-88); the fixture plays the producer
  by writing a final ObserveBundle with that classification (the same shape
  the hostile suite uses), and build/sign/verify/CLI all run unmocked.
  Dropping either arm from the membership tuple (verify.py:494) demotes the
  bundle to VERIFIED (exit 0) — the exit-6 assertion flips. Catches.
- E-6 (4 shapes, test_hostile_classes.py:161-168): `A`*64 catches alphabet
  widening, `ab`*33 catches a length-bound loosening, `""` catches
  empty-acceptance, and `a`*64+`../../x` is the only shape that
  discriminates fullmatch anchoring from match (R-W1R-106). All four are
  refused as `malformed content digest` before any path is built
  (verify.py:265-268 raises pre-path; path is built from fixed slices of the
  validated string). Door-observable.

**C. 942d430 (orchestrator-applied fixture alignment).** LEGITIMATE — not a
weakened test.
- The test's written contract ("The histogram a reviewer reads names every
  kind a writer writes", test_record.py:396) is untouched: every EVENT_KIND
  except run_started/record_finalised is still appended exactly once through
  the real append choke point, `verdict.ok` is still asserted, and the
  histogram==1 assertions are unchanged (test_record.py:398-413).
- What changed is one probe payload: `{"probe": "policy_config"}` → the
  record's own policy dict. The old payload made the fixture assert two
  different policies on the two surfaces — a record shape no honest producer
  emits (core.py:258) and precisely the lie the new door refuses. Aligning
  the fixture to the producer invariant is the correct fix class (fixture
  alignment, not assertion weakening); the comment at :401-403 names the
  invariant and cites core.py.
- The NEED was routed properly: IMPR-01 posted it (COMMS 16:00:07Z) with the
  exact change, did not edit the unowned file, and ORCH applied exactly that
  change (no more, no less) as 942d430.

**D. Spec exit-2 row (e213e58).** FACTUALLY EXACT (one precision nit).
Row's every clause checked against the code: key-load refusal → `attest
refused` + Exit(2) (attest.py:175-187); build refusal → same (:211-223);
`pr` refuse → Exit(2) without the prefix (:278-285) — and the row attaches
the `attest refused` parenthetical to the build clause only, correctly;
usage errors → typer exit 2. The example refusal classes (secrets, unreadable
or hostile workspace, unusable evidence) all map to real PaaError/OSError
refusals in bundle.py. Nit: the lead-in dropped "/verify" from the door
scope (R-W1R2-002). Row-only change confirmed: `git show e213e58 --stat`
shows 1 doc line changed; no schema bump, no other section touched.

**E. Scoped checks.** All green, run only after `GATE_W1R2_DONE` appeared in
/tmp/gate_w1r_2.log (gate itself: PYTEST green, RUFF_EXIT=0, MYPY_EXIT=0 —
I read the log, never ran the full suite). Results in §5.

## 5. Commands run and results

| Command | Result |
|---|---|
| (gate, read-only) `tail /tmp/gate_w1r_2.log` until `GATE_W1R2_DONE` | full pytest green, `RUFF_EXIT=0`, `MYPY_EXIT=0` (255 files), `STATUS_EXIT=1` (the known README drift, ORCH-owned R-W1R-104; Δ=+13 tests / +47 lines — this delta), `GATE_W1R2_DONE` present |
| `.venv/bin/python -m pytest tests/recorder tests/attest -q -p no:cacheprovider` | **210 passed** (82 recorder = 78+4, 128 attest = 119+9), exit 0 |
| `.venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py tests/attest/test_report_states.py tests/attest/test_hostile_classes.py tests/recorder/test_record.py -v` | **65 passed** (12 + 12 + 14 + 27) — includes 942d430's `test_every_v1_kind_round_trips_through_the_chain` green |
| `.venv/bin/python -m ruff check src/paa/recorder/record.py tests/attest tests/recorder` | All checks passed! |
| `.venv/bin/python -m mypy src/paa/recorder/record.py` | Success: no issues found in 1 source file |
| fail-before reproduction (`/tmp/rev-w1r2-failbefore` @ 1645fad + the 70571bd test file, `PYTHONPATH=<clone>/src`, single file) | **3 failed, 9 passed in 0.99s** — the same three tests (E-1/E-2/E-4), headline `AssertionError: assert True is False` with `problems=()`; 8 pre-existing + the new backward-compat quick check pass |
| mutation probe 1 (clone @ 942d430, drop `timed_out` from verify.py:494 tuple) | E-5's `test_a_timed_out_run_with_unreconciled_effects_is_unknown` FAILS → mutation caught; file restored |
| mutation probe 2 (clone @ 942d430, `_HEX64_RE.fullmatch`→`.match` at verify.py:265) | all 9 traversal tests still PASS → the isolated swap is NOT caught (pattern's own `^…$` anchors, verify.py:126); see §2.1 / R-W1R2-003; file restored |

The /tmp clone was removed after the probes (`rm -rf`, verified).

## 6. Long-run test (standing orders §8, delta-scoped answers)

- **Source:** the cross-surface guarantee lives in one block of one function
  (`verify_record`, record.py:847-916); stamps are written at the single
  append choke point (record.py:596-603) and the summary writer (record.py:742-743).
  No third copy introduced by the delta.
- **Load:** the cross-compare adds O(#policy_config events) string compares;
  no new hashing beyond the pre-existing per-event recompute; events already
  in memory; verifier stays read-only and lock-free.
- **Hostile input:** null digest, foreign-typed digest, list/string-shaped
  `policy_config` payload, hex-prefix traversal names, empty/oversized
  digest strings — each degrades to a structured refusal naming its surface;
  nothing raises, nothing executes content.
- **Operability:** every new refusal is a named `problems[]` entry (summary
  field vs event stamp vs payload shape); additive keys inside `paa-record/1`,
  no migration; roll back = revert 70571bd, the three fail-before tests go
  red, everything else stays green (empirically re-proven, §3 claim 1).
- **Reversal:** reverting the record.py delta turns
  `test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp`,
  `test_a_null_digest_is_a_refused_claim_not_an_absent_one`, and
  `test_a_policy_config_event_whose_data_is_not_an_object_is_named` red —
  independently reproduced in the /tmp clone. The E-3/E-5/E-6 pins reverse
  the other way (they guard shipped attest behavior; their reversal is the
  mutation argument, which is why they exist).

## 7. Optimization and simplification opportunities

| # | Location | Evidence | Impact | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|
| 1 | test_report_states.py:397-400 | R-W1R2-001 | restores the consistency door as a named contract unit | trivial (1 line) | none | **DO NOW** (fold into the next touched commit of this file) |

## 8. Cross-agent / cross-task interactions observed

- The routed NEED → 942d430 chain is clean: COMMS timestamps, commit
  message, and diff all agree; no ownership violation (IMPR-01 did not
  touch test_record.py; ORCH's commit is fixture-only).
- R-W1R-104 (README status block) remains open and ORCH-owned: this delta
  (+12 tests, record.py +37 net) re-drifted the generated status block after
  the orchestrator's 1645fad regeneration; needs one more
  `scripts/status.py --write` at wave close. Not a delta defect.
- Deferred R-W1R-102 (writer-side stamp over pre-canonicalization payload)
  is untouched by the delta — still fail-closed, still next-wave.

## 9. What I could not verify

- The full suite: never run by me (orchestrator-only); I read its log only.
- Windows/macOS behavior of the new fixtures (repo is POSIX-bound; unchanged
  by the delta).
- Whether a future legitimate producer may emit MULTIPLE `policy_config`
  events — the door handles it (compares every present stamp) but no test
  drives multiplicity; noted by IMPR-01 §6.6 as well; unchanged residual.
- The precise upstream history of WHY the class line was lost in e213e58
  (editing accident presumed from the hunk shape; intent not provable from
  artifacts — the commit message claims only additive pins, which the
  accidental deletion contradicts).
