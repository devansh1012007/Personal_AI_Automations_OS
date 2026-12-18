<!-- ORCH-DIGEST:START -->
agent: W4-IMPR-A | task: T-010 | scope: wave-4a improvement lane (R-W4-001, R-W4-003, R-W4-006/cli.md:79, T-W4-001, T-W4-004 + TREV sketches for tests/review) | status: COMPLETE
findings_assigned: 5 (R-W4-001 MAJOR, R-W4-003 MAJOR, T-W4-001 MAJOR, T-W4-004 MAJOR, cli.md:79 citation drift MINOR/R-W4-006) — all FIXED
tests_added: 5 new + 1 rewritten in tests/review (test_analyzer 2, test_review_stage 2, test_schema 1; 87 collected in tests/review, was 83)
fail_before: every behavior fix's test was run against the pre-fix code and FAILED (mechanisms verbatim in §3): tamper → `DID NOT RAISE ReviewRefused`; surrogate → `UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800' in position 71`; dup-keys → `DID NOT RAISE ValueError`; cap → `assert 600 == 512` + `KeyError: 'findings_total'`
files_changed: 9 (src/paa/review/{analyzer,model,schema}.py; tests/review/{test_analyzer,test_review_stage,test_schema}.py; docs/modules/cli.md; README.md (status regen); this report)
commits: 27aed5d (code+tests) → f6e7809 (citation fix + README regen) → this report (docs-only; names the two code SHAs)
contracts_changed: none (paa-review/1 wire shape additive only: `diff_stats.findings_total` rides the documented /1 additionalProperties extension point; tag, version, required fields, caps unchanged)
ownership_violations: none (explicit-path adds only; the uncommitted sibling-lane files tests/ci/test_binding_check.py + tests/ci/conftest.py present in the tree were left untouched, not committed)
out_of_scope_findings: R-W4-002 (T-011 PR-authored gates — sibling lane, not touched), T-W4-002/003/005/006/007 (tests/ci lane), R-W4-004 is FIXED here (same dup-key class, review side), R-W4-005 (action README, forbidden path), T-W4-008/009 (NITs — deferred, see §6)
confidence: high (all five dispositions carry run evidence; scoped suites green twice across the session; no full-suite run per orchestrator gate)
<!-- ORCH-DIGEST:END -->

# Improvement report — W4-IMPR-A (wave-4a T-010 lane)

Repo `/home/z/my-project/Personal_AI_Automations_OS` · branch `evrt/w4-review-ci` (verified before every commit; never switched; not pushed) · venv `.venv/bin/python`.

## 1. What and why (per finding)

### R-W4-001 [MAJOR] — FIXED: findings are materialized only up to the cap; overflow is counted, not built
- **Where:** `src/paa/review/analyzer.py` (`_emit`, stats), `src/paa/review/model.py` (builder + the false `MAX_FINDINGS` docstring).
- **Root cause:** `_emit` appended unconditionally, so a hostile 16 MiB diff (every added line matching all six secret shapes) built ~640k `Finding` objects (~1 GB RSS) *before* the builder truncated to 512 — contradicting `model.py`'s own "the analyzer stops naming findings here" docstring.
- **Fix:** `_emit` now returns after counting once `len(findings) >= MAX_FINDINGS` — the match is still counted, the object is never built. The engine returns the counted total in `stats["findings_total"]`; the builder sets `findings_truncated = findings_total > len(findings)` and keeps the count on the wire in `diff_stats` (additive /1 key, schema `additionalProperties: True`), so the overflow is a *number* on the artifact, never a silent drop. The builder's post-hoc `findings[:MAX_FINDINGS]` slice is deleted. The `model.py` docstring now states the real contract ("stops *materializing* … matches past the cap are still counted").
- **Scale note:** the reviewer's measured 4 MiB → 160k objects case now builds 512 objects and counts 160000; memory no longer scales with match count.

### R-W4-003 [MAJOR] — FIXED: lone-surrogate JSON escape is a named refusal, never a traceback
- **Where:** `src/paa/review/analyzer.py:168` (`diff_text.encode("utf-8")`), protecting `model.py`'s diff-sha encode (which runs strictly after `analyze_diff` and is annotated as such).
- **Root cause:** a section blob can be *valid* UTF-8 JSON while its parsed `git.diff` carries a lone surrogate (`"\ud800"`) — JSON allows it, Python `str` holds it, and UTF-8 cannot encode it. The blob passed `read_section`, so neither the unreadable-blob nor the budget refusal fired; `paa review` dumped a raw `UnicodeEncodeError`.
- **Fix:** a named `_utf8_bytes` helper wraps the engine's first encode; `UnicodeEncodeError` → `ReviewRefused("the diff text is not UTF-8 encodable (a lone-surrogate escape in the section JSON: …); review not performed")`. The CLI door already prints `ReviewRefused` as a named refusal with exit 1.

### T-W4-001 [MAJOR] — FIXED: a diff section whose integrity does not verify is refused
- **Where:** `src/paa/review/model.py::_read_diff_section`.
- **Root cause:** `read_section` (the public seam) deliberately returns parsed JSON *without* verifying the blob digest (its own docstring: consumers needing certainty must call `verify_bundle` first), and `from_attested_bundle` never did. A JSON-preserving tamper (`git.diff` rewritten inside the blob at its content-addressed path) was reviewed, with the artifact recording the manifest-declared sha as `target.diff_section_sha256` — an identity claim that was false under tamper.
- **Fix:** the builder now reads through the verifier's own `_load_section` seam (the one that returns the raw bytes *for hashing*; `analyzer.py` already imports a sibling's private seam helper, `_console_text`, so the pattern is in-house) and refuses by name when `sha256(bytes) != manifest-declared sha`: *"the bundle's diff section does not verify: its bytes hash to sha256:…, not the manifest-declared sha256:… — the section was tampered with after signing, and it is not reviewed"*. Docstrings updated so the identity claim is described as *checked, not trusted* (the signature over the digest chain remains the verify door's job).

### T-W4-004 [MAJOR] — FIXED: `read_review` refuses duplicate JSON keys
- **Where:** `src/paa/review/schema.py::read_review`.
- **Root cause:** plain `json.loads` silently keeps the LAST value for a duplicated key (demonstrated by TREV: a doctored `findings` array replaces the real one with no signal), while the CI binding script refuses duplicates by name — two tamper postures in one artifact family.
- **Fix:** a `_no_duplicate_keys` `object_pairs_hook` (mirroring `binding_check.py`'s shape) raises `ValueError("duplicate JSON key: 'findings' (a review with duplicate keys is refused, not collapsed)")`; `read_review` wraps it into its existing "not a readable review" ValueError contract. The `except` clause collapsed to the named classes it actually maps: `(OSError, ValueError)` (JSONDecodeError and UnicodeDecodeError are both ValueError subclasses).

### cli.md:79 citation drift (R-W4-006) — FIXED
- `docs/modules/cli.md:79` promised `cli/main.py:1526` for the `paa init` registration; since the review door's insertion, 1526 sits inside the review door's comment and the registration is at `src/paa/cli/main.py:1659` (verified: `sed -n '1659p'` → `def init(`). Remapped. The conventions lock's own `_PINS` content pin was NOT added — `tests/conventions/**` is outside this lane's write-set (would be a NEED; noted in §6). Scoped lock run: `…/test_docs_references.py` → 11 passed.
- `main.py` was NOT edited (all refusals surface as `ReviewRefused` from the review package), so no citation above 1659 moved.

## 2. Tests added (TREV sketches landed)

| Sketch (W4-TREV-01 §7) | Landed as |
|---|---|
| P1 `test_a_tampered_diff_section_is_refused_or_honestly_recorded … then tighten to refuse` | `tests/review/test_review_stage.py::TestTheStructuredRefusals::test_a_tampered_diff_section_is_refused_naming_the_digest_mismatch` (refusal tightened, mismatch + both digest prefixes asserted) |
| P2 `test_a_review_file_with_duplicate_keys_is_refused` | `tests/review/test_schema.py::TestTheReader::test_a_review_file_with_duplicate_keys_is_refused` (duplicate key named in the refusal) |
| R-W4-003 revert test (REV §R-W4-003: "add the surrogate-section class to TestTheStructuredRefusals") | `…::test_a_lone_surrogate_escape_in_the_section_is_a_named_refusal` — the tamper helper `_rewrite_diff_section` re-addresses the blob *and* the manifest, so integrity verifies and ONLY the surrogate class is under test |
| R-W4-001 revert test (REV: rewrite the 100x load test to pin counted/named truncation at the engine seam) | `tests/review/test_analyzer.py::TestTheLoadAnswer::test_a_100x_diff_stops_materializing_at_the_cap_and_counts_the_overflow` (rewritten) + new boundary test `test_the_cap_counts_matches_not_materialized_objects` (512 → all materialized; 513 → 512 + counted overflow of one) |

Correlation-last / summary invariants: already pinned by the landed `tests/review/test_observe_tail.py` (`test_the_observe_tail_keeps_the_correlation_last_and_renders_the_summary` + the 11-item contract) — unchanged by this lane; no regression (suite green). The P3 flood-bounded item-10 sketch (T-W4-009) is DEFERRED (§6) — NIT, not in the assigned findings.

## 3. Fail-before evidence (run against the pre-fix tree, then fixed; no hand-revert needed — the tests were written first)

```
[RAN .venv/bin/python -m pytest "tests/review/test_review_stage.py::TestTheStructuredRefusals::test_a_tampered_diff_section_is_refused_naming_the_digest_mismatch" … -q]
FAILED …::test_a_tampered_diff_section_is_refused_naming_the_digest_mismatch - Failed: DID NOT RAISE ReviewRefused
FAILED …::test_a_lone_surrogate_escape_in_the_section_is_a_named_refusal - UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800' in position 71: surrogates not allowed  (src/paa/review/analyzer.py:168)
FAILED tests/review/test_schema.py::TestTheReader::test_a_review_file_with_duplicate_keys_is_refused - Failed: DID NOT RAISE ValueError
FAILED tests/review/test_analyzer.py::TestTheLoadAnswer::test_a_100x_diff_stops_materializing_at_the_cap_and_counts_the_overflow - AssertionError: assert 600 == 512
FAILED tests/review/test_analyzer.py::TestTheLoadAnswer::test_the_cap_counts_matches_not_materialized_objects - KeyError: 'findings_total'
```

Door-level demonstration (post-fix, real bundle, real `paa review` subprocess): before tamper exit 0; after a JSON-preserving tamper of the diff blob → exit 1, zero traceback lines, stdout `review refused: the bundle's diff section does not verify: its bytes hash to …`.

## 4. Verbatim check outputs (post-fix)

- `[RAN .venv/bin/python -m pytest tests/review -q]` → 87 dots, all pass: `........................................................................ [ 82%] / ...............                                                          [100%]`
- `[RAN .venv/bin/python -m pytest tests/observe tests/cli tests/report -q]` → 359 dots, all pass (no door regressions).
- `[RAN .venv/bin/python -m ruff check src/paa/review src/paa/cli tests/review]` → `All checks passed!`
- `[RAN .venv/bin/python -m mypy src]` → `Success: no issues found in 266 source files` (0 findings).
- `[RAN .venv/bin/python -m pytest tests/conventions/test_docs_references.py -q]` → 11 dots, all pass (citation lock, scoped).
- `[RAN .venv/bin/python scripts/status.py --write]` → `status: wrote generated block to …/README.md` (266 files, 128,542 → 128,652 physical lines; 7,237 → 7,247 tests collected).
- Full suite NOT run (orchestrator's gate). Suite determinism: tests/review run twice this session (fail-before run + green runs), identical output shape.

## 5. Wire-contract note (additive, declared)

`diff_stats` gains `findings_total` (the counted matches, incl. overflow). `REVIEW_JSON_SCHEMA.diff_stats` has `additionalProperties: True` and the schema's own comment declares additive keys as the /1 extension point that consumers must tolerate; tag/version/required-fields/caps unchanged. `contracts_changed: none`.

## 6. Deferred / out of scope

- T-W4-009 (P3, NIT): item-10 manifest-error flood bound test — not in this lane's assigned findings; candidate for a follow-up lane.
- R-W4-006's revert pin (content pin in `tests/conventions/test_docs_references.py::_PINS`) — `tests/conventions/**` is outside this lane's write-set (NEED-class edit); the citation itself is fixed and the scoped lock is green.
- R-W4-002, T-W4-002/003/005/006/007, R-W4-005: sibling T-011 lanes (`.github/**`, `tests/ci/**`, `src/paa/cli/attest.py` forbidden for this agent).

## 7. Reversal answer (brief §6 style, one line per fix)

If the bounded-accumulation guard reverts, `test_a_100x_diff_stops_materializing_at_the_cap_and_counts_the_overflow` fails (600 materialized ≠ 512); if the digest check reverts, `test_a_tampered_diff_section_is_refused_naming_the_digest_mismatch` fails (DID NOT RAISE); if the surrogate refusal reverts, `test_a_lone_surrogate_escape_in_the_section_is_a_named_refusal` fails (UnicodeEncodeError); if the dup-key hook reverts, `test_a_review_file_with_duplicate_keys_is_refused` fails (DID NOT RAISE); if the citation drifts again, the lock's remap row goes stale (exists+non-blank still passes — the residual gap R-W4-006 names, covered only by a future `_PINS` content pin).
