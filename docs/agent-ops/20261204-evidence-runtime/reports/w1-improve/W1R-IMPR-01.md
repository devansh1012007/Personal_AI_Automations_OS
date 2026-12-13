<!-- ORCH-DIGEST:START -->
agent: W1R-IMPR-01 | scope: wave 1R improvement pass on T-002R review findings (E-1..E-6, R-W1R-07, R-W1R-101; R-W1R-102/104/105 deferred) | status: DONE (with one DEFERRED-DEPENDENCY surfaced)
findings: FIXED 9 | REJECTED 0 | DEFERRED 4 (R-W1R-102 writer-side stamp, R-W1R-104 README status, R-W1R-105 sparse-file variant, P3 E-7..E-12 as a group)
blockers_major_open: test_record.py:398-401 vocabulary fixture needs a one-line producer-invariant alignment (outside write-set; NEED posted)
code_commits: 70571bd (recorder digest door + digest tests), e213e58 (attest pins + spec exit-2 row) | report_commit: <pending>
tests_added_or_strengthened: 12 (E-1, E-2, E-4 fail-before-proven; E-3 ×3, E-5 ×2, E-6 ×4 shapes + backward-compat quick check pin today)
ownership_violations: none
confidence: high (every behavior change fail-before proven by [RAN]; pins pass today and were run twice; the one cross-file conflict is reproduced, root-caused, and routed)
<!-- ORCH-DIGEST:END -->

# Improvement report — W1R-IMPR-01 (T-002R, wave 1R)

Improvement implementer for run 20261204-evidence-runtime, branch
`evrt/w1r-reconcile-harden` at `1645fad` (the reviews' tree `11d2715` plus the
orchestrator's docs commit). This report is appended as work proceeds; the
ORCH-DIGEST block above is finalized last.

## 0. Inputs and method

1. Read, in order: `templates/STANDING-ORDERS.md` (binding), the original
   brief `briefs/W1-IMPL-01-T-002R.md` (house style, A-006/A-007, commit
   protocol), `reports/w1-review/W1R-TREV-01.md` (§6 sketches E-1..E-6 are the
   implementation spec), `reports/w1-review/W1R-REV-01.md` (4 MINOR + 2 NIT),
   then the current code: `src/paa/recorder/record.py` (`verify_record`
   759-884, `policy_digest` 145-155, append stamping 596-603, summary writer
   732-751), `tests/recorder/test_verifier_policy_digest.py`,
   `tests/attest/test_report_states.py`, `tests/attest/test_hostile_classes.py`.
2. Cross-checked the reviews' claims against the code myself before editing
   (standing orders §4): the summary door's `stamped is not None` null hole
   [VERIFIED record.py:838-839], the event door's silent non-dict skip
   [VERIFIED record.py:857-860], the absence of any cross-surface comparison
   [VERIFIED record.py:838-869], the `_derive_state` precedence order and
   UNKNOWN arm tuple [VERIFIED verify.py:471-505], the `paa attest build`
   refusal exits 2 [VERIFIED cli/attest.py:175-187 and :211-223, both printing
   `attest refused` then `typer.Exit(2)`], and the producer invariant
   `create(policy=P)` + `append("policy_config", P)` exactly once
   [VERIFIED core.py:249-258].
3. Tests-first for the three behavior changes (E-1, E-2, E-4): tests written
   and run to RED against the current `verify_record` before the code change;
   pins (E-3, E-5, E-6) written and run to GREEN against shipped behavior,
   stated plainly per test.

## 1. Finding-by-finding disposition

| Finding | Severity | Disposition | What I did / why deferred (with evidence) | Commit |
|---|---|---|---|---|
| TREV E-1 / R-W1R-01 (cross-surface digest coherence) | MAJOR | FIXED (code + test) | `verify_record` now compares the summary's `policy_digest` against every present, self-consistent `policy_config` event stamp and refuses on disagreement, naming the disagreement (record.py, digest door). Test `test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp` fails before the change ([RAN] §3.1), passes after. Offline: the comparison only reads already-parsed JSON and recomputes SHA-256 — no content execution. | 70571bd (E-1/E-2/E-4, R-W1R-07) |
| TREV R-W1R-07 (`_create` fixture alignment) | NIT | FIXED | `_create` in the digest test file now mirrors the producer invariant (core.py:249-258): it appends the `policy_config` event with the same dict the summary carries, so the two surfaces legitimately agree and the per-test appends (which created a second, divergent event) are gone. Required for E-1's honest path. | 70571bd (E-1/E-2/E-4, R-W1R-07) |
| TREV E-2 / R-W1R-02 (null / non-string digest) | MINOR | FIXED | Summary door now keys on **presence** (`"policy_digest" in summary`), not value-inequality with None: a present-but-null or foreign-typed digest is a refused claim ("not an absence"). Test `test_a_null_digest_is_a_refused_claim_not_an_absent_one` fails before ([RAN] §3.2), passes after. | 70571bd (E-1/E-2/E-4, R-W1R-07) |
| TREV E-3 / R-W1R-04 (state precedence pairs) | MINOR | FIXED (3 pins, pass today) | `TestTheStatePrecedenceOrder` pins all three pairwise precedences of POLICY_REJECTED > UNKNOWN_OUTCOME > INCOMPLETE through the real door: rejected+signalled→4, rejected+truncated→4, signalled+truncated→6. Pure pinning of shipped `_derive_state` (verify.py:471-505); each passes today by design, run twice. | e213e58 (attest pins) |
| TREV E-4 / R-W1R-03 (non-object `policy_config` data) | MINOR | FIXED (code + test) | The event stamp door now refuses a `policy_config` event whose `data` is not a JSON object instead of silently skipping it (the swap-the-payload-shape escape). Test `test_a_policy_config_event_whose_data_is_not_an_object_is_named` fails before ([RAN] §3.3), passes after. | 70571bd (E-1/E-2/E-4, R-W1R-07) |
| TREV E-5 / R-W1R-06 (`timed_out` / `resource_killed` arms) | NIT | FIXED (2 pins, pass today) | `TestTheUnknownOutcomeArms` drives both remaining arms of the UNKNOWN_OUTCOME membership tuple (verify.py:494) with real T1 observe bundles through `build_bundle` + the `paa verify` door → exit 6 + `UNKNOWN_OUTCOME`. Pure pinning; passes today, run twice. | e213e58 (attest pins) |
| TREV E-6 / R-W1R-05 (hostile digest shapes) | NIT | FIXED (4 shapes pinned, pass today) | Traversal parametrize gains uppercase hex (`A`*64), 65-char hex (`ab`*33), the empty digest, and the `a`*64+`../../x` anchoring case — all refused as `malformed content digest` before any path is built. Passes today (the shipped `_HEX64_RE.fullmatch` already refuses them); run twice. | e213e58 (attest pins) |
| REV R-W1R-106 (fullmatch-anchoring discriminating case) | NIT | FIXED (absorbed into E-6) | The fourth shape above is exactly the case that fails only if anchoring is dropped; added while editing the same parametrize list. Passes today. | e213e58 (attest pins) |
| REV R-W1R-101 (spec exit-2 row omits `attest build` refusals) | MINOR | FIXED (doc) | Exit-2 row extended additively to name the `attest build` refusal exit ("attest refused" — key load and build refusals), verified against cli/attest.py:175-187/:211-223 before writing. Row only; no other doc change; docssite scoped run green. | e213e58 (attest pins) |
| REV R-W1R-102 (stamp over pre-canonicalization payload) | MINOR | DEFERRED | Writer-side fix (`RunRecord.append` must stamp the sealed JSON-safe form) — outside this task's surgical verify-side write-set per triage; fail-closed today (the shipped producer passes JSON-native `spec.to_json()`, core.py:258, so no honest record hits it); exactly the fix class ledger already made with `canonical_payload` (ledger/events.py:79-92). Next-wave ticket. | — |
| REV R-W1R-104 (README status block stale → gate STATUS_EXIT=1) | MINOR | DEFERRED | README is not in my write-set; owner is ORCH (`python scripts/status.py --write`). Note: the orchestrator's `1645fad` already regenerated the status block — my +12 tests and record.py delta will re-drift it; the regeneration needs re-running after this wave's commits. | — |
| REV R-W1R-105 (sparse-file oversized variant) | NIT | DEFERRED | Reviewer's own verdict: acceptable as-is (bound tuning ≠ mocking); the sparse variant is a strictly-stronger nice-to-have, not a defect. | — |
| TREV P3 E-7..E-12 | P3 | DEFERRED | Nice-to-have per triage. Note: E-7's exact body (a record with no `policy_config` event verifies green) is covered by the backward-compat quick check E-1 required (`test_a_record_without_a_policy_config_event_still_verifies`), so the loop-no-op path is pinned even with the sketch itself deferred. | — |
| NEW: test_record.py vocabulary fixture conflict | CONFLICT | DEFERRED-DEPENDENCY | E-1's mandated rule (refuse summary/event digest disagreement) refuses the record built by `test_every_v1_kind_round_trips_through_the_chain` (tests/recorder/test_record.py:393-407): its loop appends `policy_config` with `{"probe": kind}`, whose stamp disagrees with the summary policy's digest — a record that genuinely asserts two different policies. The file is outside my write-set; NEED posted with the exact one-line change (§5). | — |

Severity of the wave's own output: no new findings opened against the shipped
code beyond the routed conflict above.

## 2. Code changes (per file, with rationale)

### `src/paa/recorder/record.py` — the digest door (surgical, verify-side only)

Three refusals added to the P0.1 digest door inside `verify_record`; no other
line of the function touched; the door stays offline (reads already-parsed
JSON, recomputes SHA-256 over `canonical_json`, never executes content):

1. **Cross-surface coherence (E-1).** The summary is the one part of the
   record the hash chain does not cover; the `policy_config` event's stamp
   rides the chain. Each pre-existing door recomputed a surface against
   itself, so a summary rewritten under a *recomputed* digest while the
   chain-protected event stamp said otherwise verified green — the
   summary-only coherent rewrite (TREV S1). The door now collects every
   present event stamp that recomputes over its own payload and refuses when
   any disagrees with the summary's stamp: "the two surfaces name different
   policies". Stamps that fail their own recompute are already named by the
   event door and are not cross-compared (no duplicate problems); absence of
   either stamp stays honest (the format doc's /1 additive rule). Multiple
   `policy_config` events: compared against **every** present stamp, per
   triage; the shipped producer emits exactly one (core.py:258, sole call
   site).
2. **Null/non-string digest is a claim, not an absence (E-2).** The summary
   door keyed on `stamped is not None`, which is False for an explicit JSON
   `null` — a summary with `policy_digest: null` and an edited policy
   verified green (TREV S3), while the same tamper on the event surface was
   refused. Presence is now keyed with `in`; a present non-string is refused
   as a claimed digest that cannot recompute, before the recompute runs.
3. **Non-object `policy_config` data is a defect (E-4).** The event loop's
   `not isinstance(data, dict) … : continue` silently skipped a swapped
   payload reshaped to a list/string (TREV S5); the shape-shedding escape is
   now named as a defect. Absence of the stamp *key* on a dict payload stays
   honest (old-event compat, pinned by the existing test).

Alternatives rejected: comparing the two surfaces' *policies* directly
(summary.policy vs event payload) instead of their stamps — equivalent given
both doors, but it recomputes a third digest per event for no extra
detection; grading a non-recomputing event stamp as a cross-disagreement too —
rejected as duplicate reporting; any data-shape heuristic ("has a `mode` key")
to spare divergent honest writers — rejected as special-casing (banned) and
as weakening the invariant the format doc promises (record-format.md:93-99).

### `docs/interfaces/attested-bundle-spec.md` — exit-2 row only

The `2` row of the exit-code table now reads "Usage/refusal exit at the attest
doors: a malformed command line, an `attest build` refusal (the signing key
cannot load, or the build refuses the material — secrets, an unreadable or
hostile workspace, unusable evidence — printed as `attest refused`), and
`paa attest pr` refusing to render a bundle that does not verify." Verified
factually exact before writing: the only exit-2 sites on the attest door are
the key-load handler (cli/attest.py:175-187), the build handler (:211-223) —
both print `attest refused` — and `attest pr`'s `_refuse` (:278-285); usage
errors exit 2 via typer at every attest subcommand. No other row or section
touched; no schema bump.

## 3. Test changes

### `tests/recorder/test_verifier_policy_digest.py`

- **R-W1R-07:** `_create` now appends `policy_config` with the same dict the
  summary carries (producer invariant, core.py:249-258) and the per-test
  policy_config appends are removed — each record carries exactly one,
  producer-shaped policy_config event. Module docstring updated to state the
  cross-surface door and the two new grading rules.
- **E-1** `test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp`
  (fail-before required): edit summary policy to a different four-key policy
  AND recompute `summary["policy_digest"]` over it (the coherent rewrite);
  assert `chain_ok is True`, `ok is False`, `summary_ok is False`, and a
  problem naming `policy_config`.
- **E-2** `test_a_null_digest_is_a_refused_claim_not_an_absent_one`
  (fail-before required): edited policy + `summary["policy_digest"] = None`;
  assert refusal with `policy_digest` named.
- **E-4** `test_a_policy_config_event_whose_data_is_not_an_object_is_named`
  (fail-before required): event `data` swapped to a list, chain honestly
  re-chained, summary chain_root updated; assert refusal with `policy_config`
  named.
- **Backward-compat quick check** (required by the E-1 non-negotiable; also
  covers E-7's body): `test_a_record_without_a_policy_config_event_still_verifies`
  — create + finalise with no policy_config append; `ok is True`.

### `tests/attest/test_report_states.py`

- **E-3** `TestTheStatePrecedenceOrder` (pins, pass today):
  `test_a_rejected_bundle_that_also_ran_signalled_grades_the_rejection`,
  `test_a_rejected_bundle_with_a_truncated_manifest_grades_the_rejection`,
  `test_a_signalled_run_with_a_truncated_manifest_is_still_unknown` — each
  asserts the exit code AND the state string AND (new fixtures) `verdict.ok`
  with `verify_bundle(...).state`, so a hidden INVALID cannot masquerade as a
  precedence result.
- **E-5** `TestTheUnknownOutcomeArms` (pins, pass today):
  `test_a_timed_out_run_with_unreconciled_effects_is_unknown` and the
  `resource_killed` twin — ObserveBundle-direct producer shape (the pattern
  test_hostile_classes.py:92-103 uses), real `build_bundle`, real `paa verify`
  door.

### `tests/attest/test_hostile_classes.py`

- **E-6 + R-W1R-106** (pins, pass today): four parametrize additions to the
  blob-index traversal test (`A`*64, `ab`*33, empty, `a`*64+`../../x`).

## 4. Fail-before / pass-after evidence

All runs: repo venv, repo root, `-p no:cacheprovider`, branch
`evrt/w1r-reconcile-harden`. Tests were written and run to RED **before** the
`record.py` change; the code change landed after the failures were captured;
the same commands then ran green.

**Fail-before (pre-fix `verify_record`, aligned fixtures, 3 new tests):**

```
[RAN .venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider
 -> 3 failed, 9 passed in 0.82s]
FAILED ...TestTheVerifierRecomputesThePolicyDigest::test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp
FAILED ...TestTheVerifierRecomputesThePolicyDigest::test_a_null_digest_is_a_refused_claim_not_an_absent_one
FAILED ...TestTheEventStampInvariant::test_a_policy_config_event_whose_data_is_not_an_object_is_named
```

Each of the three failed with the headline `E  AssertionError: assert True is
False` — `verdict.ok` was True where refusal is required — and the verdict
repr shows `problems=()`: the pre-fix door had no cross-surface comparison, no
null grading, no shape grading. The 9 passing are the 8 pre-existing tests
(green under the R-W1R-07-aligned fixture against the pre-fix code, proving
the alignment itself changes no pre-fix outcome) plus the backward-compat
quick check.

**Pass-after (same file, post-fix):**

```
[RAN .venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider
 -> 12 passed in 0.75s]
```

**Determinism (all three touched test files, twice, ~2 s apart):**

```
[RAN (×2) .venv/bin/python -m pytest tests/attest/test_report_states.py tests/attest/test_hostile_classes.py tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider
 -> 38 passed in 6.06s / 38 passed in 6.39s; diff of the verbose PASSED/FAILED
    order across two further runs -> byte-identical (VERBATIM_ORDER_IDENTICAL)]
```

**Pins that pass today, stated plainly (no fail-before — they pin shipped
behavior):** E-3's three precedence tests, E-5's two arms tests and E-6's four
digest shapes all pass against the unmodified verifier/CLI/mapping; their
value is mutation detection (any reordering of the middle precedence
branches, any dropped UNKNOWN arm, any regex-anchoring or alphabet loosening
flips at least one assertion). The backward-compat quick check
(`test_a_record_without_a_policy_config_event_still_verifies`) likewise pins
the shipped no-op path the cross-surface door must not break.

## 5. Commands run and results (scoped)

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` (pre-fix) | `3 failed, 9 passed in 0.82s` (fail-before, §4) |
| `.venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` (post-fix) | `12 passed in 0.75s` |
| `.venv/bin/python -m pytest tests/attest/test_report_states.py -p no:cacheprovider` | `12 passed in 5.51s` (7 existing + E-3 ×3 + E-5 ×2) |
| `.venv/bin/python -m pytest tests/attest/test_hostile_classes.py -p no:cacheprovider` | `14 passed in 1.15s` (10 existing + E-6/R-W1R-106 ×4) |
| `.venv/bin/python -m pytest tests/attest -q -p no:cacheprovider` | `128 passed in 14.78s` / `128 passed in 16.50s` (×2) |
| `.venv/bin/python -m pytest tests/recorder -q -p no:cacheprovider` | `1 failed, 81 passed in 8.15s` — the ONE failure is `tests/recorder/test_record.py::TestTheVocabulary::test_every_v1_kind_round_trips_through_the_chain`, a file outside my write-set; disposition below |
| `.venv/bin/python -m pytest tests/recorder --ignore=tests/recorder/test_record.py -p no:cacheprovider` | `55 passed in 7.89s` (every file I own or that is uninvolved is green) |
| `.venv/bin/python -m pytest tests/docssite -q -p no:cacheprovider` | `65 passed in 46.07s` (spec-doc edit corpus-clean) |
| `.venv/bin/python -m ruff check src tests` | `All checks passed!` (after folding the cross-compare's nested `if` into one guard — ruff SIM102 caught the first draft) |
| `.venv/bin/python -m mypy src` | `Success: no issues found in 255 source files` |

Full pytest was NOT run (orchestrator-only), per standing orders.

**The one red scoped test, root-caused and routed (DEFERRED-DEPENDENCY).**
`test_every_v1_kind_round_trips_through_the_chain`
(tests/recorder/test_record.py:393-407) builds its round-trip record by
appending `policy_config` with `{"probe": kind}` (line 401). The record it
builds therefore carries a summary claiming policy `{"mode": "ask", …}`
(digest D₁) and a chain-protected event stamping policy `{"probe":
"policy_config"}` (digest D₂) — two different policies asserted as "what was
in force", which is precisely the disagreement the triage-mandated E-1 door
exists to refuse. [RAN] the failure headline quotes the new prose verbatim:
`"policy_digest disagrees with the policy_config event's chain-protected
stamp — the two surfaces name different policies"`. The test's *purpose* (the
closed-vocabulary histogram round-trip) does not depend on the probe payload;
the fix is a one-line producer-invariant alignment in a file I do not own:

> tests/recorder/test_record.py:398-401 — special-case the loop for
> `kind == "policy_config"` to append the record's own policy
> (`{"mode": "ask", "allow": [], "deny": [], "ask": []}`, the same dict
> `_create` puts in the summary), mirroring `core.py:258`; the histogram
> assertions are unaffected.

NEED posted in COMMS with exactly this change. I did not edit the file
(standing orders §1/§2); no other test in the repository build records whose
surfaces disagree — every other `verify_record` consumer either uses the real
producer (test_core.py, whose records carry the same policy on both surfaces
and verify green) or, in `test_record.py` itself, appends `{"mode": "ask"}`
only in tests that assert non-green outcomes or check only `chain_ok`/`seq_ok`
fields the cross-surface door does not touch (all verified by reading each of
the file's verify sites, and by the suite result: 81 passed).

### 5.1 Long-run test (standing orders §8)

- **Source.** The guarantee lives in exactly one place: the digest door inside
  `verify_record` (record.py:825-916). One producer surface (the append choke
  point, record.py:596-603, plus the summary writer, record.py:742-743), one
  verifier surface, no third copy; the pins assert through the real
  `verify_record` door, so a verifier-side regression cannot hide behind a
  helper.
- **Load.** The cross-compare adds O(#policy_config events) string
  comparisons and nothing else — no extra hashing on the summary side, one
  canonical_json+sha256 per event as before; records carry exactly one
  `policy_config` event in practice (core.py:258, sole call site). No new
  reads, no unbounded buffers (events are already in memory from
  `_scan_events`); the verifier stays read-only and lock-free.
- **Hostile input.** Null digest, foreign-typed digest, list-shaped
  `policy_config` data, forged stamps, summary-only coherent rewrites — each
  degrades to a structured `problems[]` entry naming the surface; nothing
  raises, nothing executes (the door touches parsed JSON and SHA-256 only —
  no subprocess, no network, no settings load, unchanged from the shipped
  door's offline guarantee).
- **Operability.** Observe: every new refusal names its surface in
  `problems[]`, so an operator sees *which* claim broke (summary field vs
  event stamp vs payload shape). Migrate: none needed — the graded keys are
  additive inside `paa-record/1`, no schema bump; old records without the keys
  or without any `policy_config` event verify exactly as before (pinned by
  three absence tests and the new no-policy_config quick check). Roll back:
  revert the code commit — the three fail-before tests then fail, everything
  else keeps passing; nothing else depends on the new refusals.
- **Reversal.** Reverting the recorder fix turns
  `test_a_summary_edited_under_a_recomputed_digest_is_refused_by_the_event_stamp`,
  `test_a_null_digest_is_a_refused_claim_not_an_absent_one` and
  `test_a_policy_config_event_whose_data_is_not_an_object_is_named` red
  (empirically proven at §4). The E-3/E-5/E-6 pins reverse the other way: they
  guard shipped attest behavior, so reverting *them* is silent (which is why
  they were added — the reviews' mutation analysis S2/S4/S5 showed exactly
  that silence).

## 6. Residual risks and anything the delta reviewer should check

1. **The routed conflict is the wave's only red.** `pytest tests/recorder -q`
   ends `1 failed, 81 passed` until the NEED above is executed. The failing
   test is in a read-only-for-me file; if the next agent misreads it as a
   regression of the digest door, point them at §5. The change the NEED asks
   for is fixture-only — no production code involved.
2. **Cross-surface door strictness is a real behavior tightening.** Records
   whose two surfaces carry different policies were previously verifiable
   green; they are now refused. The shipped producer cannot emit such a
   record (one call site, same payload, core.py:249-258), so no honest
   producer path changes — but any *out-of-tree* writer that stamped a
   policy_config with a payload differing from the summary's will now be
   refused. That is the format doc's promise enforced
   (record-format.md:93-99), not a new contract; if ORCH wants it stated in
   the record-format doc explicitly, that is a docs-only follow-up outside my
   write-set (docs/interfaces/record-format.md).
3. **E-2 grading is intentionally stricter than absence.** A summary with
   `policy_digest: null` (or any non-string) is now a refused claim even if
   the policy was never edited. The event door already graded a null stamp as
   a mismatch pre-change, so the two surfaces now agree on semantics (the
   asymmetry was the finding). Old records that never carried the key are
   untouched (pinned).
4. **R-W1R-102 (deferred)** stays open writer-side: an exotic (non-JSON-native)
   `policy_config` payload from a future caller can still produce an honest
   record the stamp door refuses (fail-closed). No shipped producer hits it.
   Next-wave ticket, with the ledger's `canonical_payload` as the model.
5. **README status block** will have re-drifted by this wave's +12 tests /
   record.py delta after the orchestrator's `1645fad` regeneration — the
   regeneration needs one more `scripts/status.py --write` at wave close
   (R-W1R-104, ORCH-owned).
6. **What I did not verify:** the full suite (orchestrator-only); Windows
   behavior of anything (repo is POSIX-bound); whether any future producer
   could legitimately emit multiple `policy_config` events — the door handles
   it (compares every present stamp) but no test drives the multiplicity, per
   the reviewer's own §7 note.
