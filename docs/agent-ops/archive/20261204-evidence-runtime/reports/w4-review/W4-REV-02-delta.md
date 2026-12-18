<!-- ORCH-DIGEST:START -->
agent: W4-REV-02 | task: delta T-010,T-011 | scope: improvement commits 27aed5d f6e7809 5499586 (W4-IMPR-A) + 0d5e4ba 228e629 ebd29f8 644f765 (W4-IMPR-B); base wave already reviewed (W4-REV-01/W4-TREV-01) | status: COMPLETE | verdict: APPROVE
findings: BLOCKER 0 | MAJOR 0 | MINOR 1 | NIT 2 (R-W4D-001 open R-W4-003 CI-side half is PRE-EXISTING and ownerless, not delta-introduced)
root_cause_audit: all five MAJOR fixes verified at the root — R-W4-001 cap enforced DURING emission (measured: 16 MiB all-six-pattern hostile diff → 512 objects, 180,395 counted, ~0 MiB scan RSS vs the old ~640k/~1 GB projection; residual O(input) line-split working set ~100 MiB, bounded by budget, noted R-W4D-003); T-W4-001 digest check over the verifier's own `_load_section` byte seam (bounded, tamper-tested, honest signature layering; only bypass = re-address manifest too, which makes the claim true and stays the verify door's job); R-W4-002 trusted checkout of base.sha||github.sha into paa-verify-trusted/, binding_check runs via $GITHUB_ACTION_PATH = trusted copy, bundle still resolves against the workspace root = PR tree, overclaim text gone from .github/ and docs (greps clean), residual wording honest in all four docs, true fail-before re-verified by me (3 failed against the pre-fix workflow); T-W4-003 round trip REAL (real CliRunner door, real bundle, real stdout bytes → real binding_check from repo path; nothing mocked)
claims_audit: 14 delta claims checked / 1 imprecise (IMPR-A digest "5 new" tests is actually 4 new + 1 rewritten; §2 table and the 87 count are correct — NIT R-W4D-002); IMPR-B fail-before re-verified live (pre-fix workflow → TestTheTrustedGate 3 failed), strict-fallback mutation reproduced live (flip → pin failed → restored); deferred dispositions (T-W4-009 NIT, conventions _PINS content pin) acceptable with stated reasons
scoped_suites: [RAN pytest tests/review tests/ci tests/observe -q → 258 passed (87 review + 100 ci + 71 observe), exit 0; ruff clean on delta paths; mypy src/paa/review clean]
band_aids_found: none (named catches only; no suppressions added; no weakened tests — the rewritten 100x test pins the STRONGER counted-truncation contract per REV-01's own prescription)
top_2_risks: (1) R-W4D-001 R-W4-003 is only HALF fixed: binding_check.py still catches only `Refusal` (:221, :455, :525), so a surrogate-carrying signed report value still escapes as a raw ValueError traceback — the improvement pass split the finding across lanes and neither owner landed this half; needs assignment (MINOR, red direction, local); (2) live-runner semantics of the trusted checkout are DOC-verified only [UNKNOWN: first real pull_request/dispatch run] — failure mode is loud, not silent
files_changed: 1 (this report only — reviewer is read-only)
contracts_changed: none (diff_stats.findings_total rides the schema's declared additionalProperties extension point; verified schema.py:136)
ownership_violations: none (per-commit stats audited: IMPR-A inside src/paa/review+tests/review+docs; IMPR-B inside .github+tests/ci+spec doc; zero src edits by IMPR-B; A-009 6-file src set unchanged)
confidence: high (every binding check executed or measured, two mutations reproduced live, both fail-before mechanisms re-verified; only residuals are the runner-UNKNOWN and the ownerless CI-side surrogate catch)
last_comms_line_read: [2026-12-14T17:36:40Z] ORCH -> ALL | DECISION | W4 | gate w4a-2 GREEN … improves are the last code change of wave 4a, then delta review + final gate
<!-- ORCH-DIGEST:END -->

# Delta review — W4-REV-02 (wave-4a improvement pass: W4-IMPR-A + W4-IMPR-B)

## 0. Method

Read-only delta review of seven commits (27aed5d, f6e7809, 5499586; 0d5e4ba, 228e629, ebd29f8, 644f765) on `evrt/w4-review-ci`. Inputs in order: the two review reports (findings R-W4-001…008, T-W4-001…009), the two improvement reports, then `git show` of every commit. The two report commits (5499586, 644f765) are docs-only (verified by `--stat`: 91 and 251 insertions, one file each) and were claims-audited, not line-reviewed. All claims below tagged; `[RAN]` lines are my own runs at HEAD `644f765`.

```
[RAN git branch --show-current → evrt/w4-review-ci; git status → clean except the two untracked reviewer reports]
[RAN .venv/bin/python -m pytest tests/review tests/ci tests/observe -q → 258 progress dots, all pass, exit 0 (87 review + 100 ci + 71 observe; collect-only verified per file)]
[RAN .venv/bin/python -m ruff check src/paa/review tests/review tests/ci → All checks passed!]
[RAN .venv/bin/python -m mypy src/paa/review → Success: no issues found in 4 source files]
[RAN hostile-load measurement (below) + two live mutation checks (below)]
```

## 1. Root-cause audit of each fixed finding (the four binding checks)

### (a) R-W4-001 — cap enforced during materialization, honest overflow. **ROOT-CAUSE FIXED.**
`_emit` (analyzer.py:200-207) increments the pattern counter **first**, then returns before constructing the `Finding` when `len(findings) >= MAX_FINDINGS` — the expensive object (pydantic model + excerpt work) is never built for overflow matches. `analyze_diff` returns `stats["findings_total"] = sum(counters.values())`; the builder derives `findings_truncated = findings_total > len(findings)` and keeps the count on the wire in `diff_stats` (`additionalProperties: True` verified at schema.py:136 — the declared /1 extension point, so `contracts_changed: none` is honest). The builder's post-hoc `[:MAX_FINDINGS]` slice is deleted. The false model.py docstring now states the real contract.

- `[RAN measurement]`: a 16 MiB hostile diff whose every added line matches all six secret shapes → **512 Finding objects, findings_total = 180,395, 6.0 s, ~0 MiB RSS growth attributable to the scan** (vs REV-01's measured 4 MiB → 299 MiB and the ~640k-object/~1 GB projection). A no-match dense 16 MiB diff (max line count) → 0 findings, 1.4 s, ~100 MiB peak. Memory no longer scales with match count.
- Residual (filed as R-W4D-003 NIT): the scan's working set is O(input) — the `split("\n")` list is ≈6× the input at the budget — bounded by MAX_DIFF_BYTES and inherent to line-scanning, but nobody should overclaim "zero amplification".
- Reversal pinned: `test_a_100x_diff_stops_materializing_at_the_cap_and_counts_the_overflow` (asserts 512/600) + exact-boundary test (512 → all materialized; 513 → 512 + counted 513).

### (b) T-W4-001 — tampered-but-JSON-valid section refused. **ROOT-CAUSE FIXED, seam cannot be silently bypassed.**
`_read_diff_section` (model.py:369-409) now reads through the verifier's own `_load_section` (verify.py:297-311) — the seam that returns the raw bytes **for hashing**, bounded by `MAX_BLOB_BYTES` including the decompressed-size re-check — and refuses by name when `sha256(bytes) != manifest-declared sha` (both 12-char prefixes in the message). The refusal message says the section "was tampered with after signing, and it is not reviewed". Test: real JSON-preserving tamper (`app.py`→`evil.py` in the blob, manifest untouched) → `ReviewRefused match="does not verify"` with the declared sha named. The surrogate-class test correctly isolates itself by re-addressing blob **and** manifest, so integrity verifies and only the surrogate is under test.

- Bypass analysis: a tamperer who re-addresses the blob **and** the manifest passes this check — but then `diff_section_sha256` is genuinely true (bytes match the declaration) and the manifest forgery is the signature chain's job (verify door), exactly the layering the rewritten docstrings now state ("checked, not trusted"). The builder has no trust key at review time; this is the strongest check available at this seam. No other reader of the diff section exists in `from_attested_bundle` — the verified `section` is the only source of `git.diff`.
- Honest note: the residual signature-layer gap was already the design's stated division of labor; nothing overclaims.

### (c) R-W4-002 — trusted base-ref checkout executes the gates. **ROOT-CAUSE FIXED within the composite-action design; overclaims gone.**
Resolution logic audited end-to-end (bundle-verify.yml): second checkout `ref: ${{ github.event.pull_request.base.sha || github.sha }}` into `path: paa-verify-trusted` (digest-pinned actions/checkout, `persist-credentials: false`, `fetch-depth: 0` so the base sha is reachable); the verify step runs `uses: ./paa-verify-trusted/.github/actions/paa-verify`; `binding_check.py` is invoked as `$GITHUB_ACTION_PATH/binding_check.py` (action.yml:274/296/310), and for a local action that path is the trusted checkout's copy — so action.yml, the bash gates and the binding script are all trusted-ref code. On a fork PR `actions/checkout` fetches `github.repository` (= the base repo on `pull_request`) at base.sha — base-repo history a PR author cannot rewrite. The PR's bundle path resolves against the workspace root (run-step cwd), so the tree under test stays the PR tree. The PR-authored action copy is never referenced (asserted absent by test).

- `[RAN true fail-before re-verification]`: I restored the pre-fix workflow (`git show 89dd455:…` into the working tree, run, then `git checkout HEAD --`) → `TestTheTrustedGate` **3 failed** exactly as IMPR-B claims; restored cleanly.
- Overclaim audit: greps for "must never run its own code as the verifier" / "must not run its own checkout" across `.github/` and `docs/` → only the reviewer-report quotes and IMPR-B's own quote of the old sentence; `action.yml:218`'s remaining "PINNED release, never the code under test" is accurate (it is about the install pin). The replacement wording — enforcement-grade against bundle tampering, advisory against workflow tampering, dispatch end-to-end trusted, `workflow_run`/merge-queue + `--expect-head` (A-009) as designated follow-ups — is stated consistently in all four docs and matches what the construction actually guarantees (any workflow-file edit, including a step that overwrites the trusted checkout, still bypasses everything — and the residual says exactly that).
- Honest residual `[UNKNOWN: live-runner]`: the local-action-path and `path:`-checkout semantics are documentation-verified, not runner-executed; IMPR-B says so in four places and the failure mode (missing action.yml at the referenced path) is loud. The `base.sha || github.sha` fallback is dispatch-only in practice (base.sha is always present on `pull_request`), and any fallback concern is subsumed by the named workflow-tampering residual.

### (d) T-W4-003 — the round-trip test is REAL. **REAL, no mocks of the units under test.**
`tests/ci/conftest.py` (new, explicit non-autouse isolation with the reason stated) carries the real-bundle chain: isolated PAA_HOME, real git workspace, real generated key, real `build_bundle` (real Ed25519). `TestTheRealDoorContract` runs the **real** `paa verify <bundle> --trust <key> --json` door (typer CliRunner), asserts the payload against the live `REPORT_SCHEMA`/`REPORT_VERSION`, writes the door's **real stdout** to a file, and feeds it to the **real** `binding_check.main(["check", …])` loaded from its repo path (`_load_binding`, the same loader the 45 pre-existing units use) → binds, exit 0, "binding ok". The second test pins the real item-2 value (`<workspace> · head <sha> · N commits`, `signed`, present) and feeds it through the loader's own `_HEAD_RE` (`findall == [head]`). Nothing is hand-shaped: producer = real CLI, payload = real bytes, consumer = the real script. This is precisely TREV's P1 sketch, plus the extra value-shape pin.
- IMPR-B's fail-before for this one is an honest new-file statement (no pre-fix run possible for an absent seam) **with** the drift direction demonstrated live (/tmp demo: truncated item-2 sha refused by name). Acceptable and consistent with TREV's own fail-before taxonomy.

### Also fixed in this delta (audited, not binding-checked)
- **R-W4-003 review-side half** — `_utf8_bytes` wraps the engine's first encode; `UnicodeEncodeError` → `ReviewRefused("the diff text is not UTF-8 encodable …")`; the builder's later encode is annotated as unreachable for surrogates (analyze_diff refused first). Test isolates the class through a re-addressed (integrity-verifying) bundle. **But the CI-side half named in R-W4-003 is NOT fixed — see R-W4D-001.**
- **T-W4-004 / R-W4-004** — `_no_duplicate_keys` `object_pairs_hook` in `read_review`, wrapped into the existing "not a readable review" ValueError contract; except-clause narrowed to `(OSError, ValueError)` with the subclass rationale stated (JSONDecodeError/UnicodeDecodeError are ValueError subclasses). Test asserts the duplicate key is named.
- **R-W4-006** — `cli.md:79` remapped to `main.py:1659`; `[RAN sed -n '1659p' src/paa/cli/main.py → def init(]`. README status block regenerated (+110 src lines, +10 tests — consistent with the delta).
- **R-W4-005** — `[RAN rg pull_request_target .github/ → 0 matches]`; the forbidden-token loop now covers the action README (`_code_text` on it — the README has no code lines, so prose is scanned raw, which is the point).
- **T-W4-002** — three call-level pins (uses-fallback verbatim + `|| 'false'` absent, dispatch input default, action input default). `[RAN mutation]`: I flipped the workflow fallback to `'false'` → `test_the_strict_fallback_is_fail_closed_at_the_uses_call` FAILED; restored (`git checkout --`), verbatim line back, tree clean. The action-default half failed in IMPR-B's own mutation demo; regex shape mirrors the shipped `paa_pin` pin.

## 2. Delta-introduced issues scan

- **Band-aids**: none. Both new catches are named classes (`UnicodeEncodeError`, `ValueError` with the subclass rationale) landing in named refusals; no blanket excepts, no sleeps, no TODO-instead-of-fix.
- **Type suppressions**: zero added (`grep type: ignore|noqa` over the delta paths → only the three pre-existing R-W4-008 fixtures).
- **Weakened tests**: none. The rewritten 100x test drops "engine must return every finding" — that was the false expectation REV-01 prescribed rewriting; the replacement pins 512-materialized + counted-overflow, strictly closer to the real contract. Stats-equality assertions updated (not loosened) for `findings_total`. Tests/review 83→87 and tests/ci 92→100, no test deleted (collect-only verified).
- **Workflow surface**: both checkouts digest-pinned; `fetch-depth: 0` only on the second (bounded single-repo fetch); permissions/secrets/head wiring unchanged; the action's executed `run:` blocks are untouched by 0d5e4ba (header/comment-only edit there — confirmed by diff).
- **Tree state after my checks**: clean; both mutations restored; only the two untracked reviewer reports remain.
- **Observation (not a finding)**: mid-review, uncommitted edits appeared in the shared working tree under `src/paa/evals/` (runner.py/scoring.py, a P1.5/T-012-shaped false-block count importing `paa.review`). They are concurrent in-flight work in the sandbox, NOT part of the seven delta commits, untouched by this reviewer, and outside this review's scope — flagged so ORCH's file-set accounting for the final gate does not attribute them to wave-4a improves.

## 3. Claims audit

| # | Claim (report) | Verdict |
|---|---|---|
| 1 | IMPR-A fail-before: 5 named failures against pre-fix code | ✅ mechanisms verified against the pre-fix code state in the diff (no digest check / raw encode at analyzer.py:168 / plain `json.loads` / uncapped `_emit` / stats without `findings_total`); counts and names reconcile |
| 2 | IMPR-A "tests_added: 5 new + 1 rewritten … 87 collected (was 83)" | ⚠️ R-W4D-002: actually **4 new + 1 rewritten** (measured 87 = 83+4; per-file +1/+2/+1); §2's table is accurate — digest line overcounts by one |
| 3 | IMPR-A "mypy src → 266 files clean" | ✅ scoped equivalent clean (4 review files); full-src plausible, not re-run by me |
| 4 | IMPR-A "contracts_changed: none (additive findings_total on the /1 extension point)" | ✅ schema.py:136 `additionalProperties: True` verified; tag/version/required/caps unchanged |
| 5 | IMPR-A "all five findings FIXED" | ⚠️ four fully; R-W4-003 fixed **review-side only** (the finding's own text named binding_check.py too) — see R-W4D-001; everything else as claimed |
| 6 | IMPR-B fail-before: TestTheTrustedGate 3 failed pre-fix | ✅ **re-verified live** (restored pre-fix workflow → 3 failed → restored) |
| 7 | IMPR-B strict mutation demo (both directions) | ✅ workflow-fallback half reproduced live by me; action-default half consistent with pin shape (regex + verbatim asserts) |
| 8 | IMPR-B "8 tests added; tests/ci 92 → 100" | ✅ measured (shape 19→25, binding 45→47; 15+47+13+25 = 100) |
| 9 | IMPR-B "nothing mocked: real door, real bytes, real script" | ✅ read the test — CliRunner over real bundle, real stdout written to file, real binding_check.main; only runner-adjacent piece is in-process main() (the unit itself, loaded from repo path) |
| 10 | IMPR-B "zero src edits; A-009 6-file set unchanged" | ✅ per-commit stats touch no `src/`; `origin/main...HEAD -- src/` set unchanged |
| 11 | IMPR-B GitHub-semantics facts §1.1–1.4 | ✅ internally consistent and correctly sourced as DOC-VERIFIED; residual [UNKNOWN: live-runner] honestly named in four docs |
| 12 | IMPR-B "overclaim gone everywhere" | ✅ greps clean across .github/ + docs/ (only report files quote the old sentence) |
| 13 | IMPR-B "rg pull_request_target .github/ → 0" | ✅ re-run by me (0 matches) |
| 14 | IMPR-B R-W4-003 "left for its owner" | ⚠️ true as stated, but **no owner exists** — R-W4D-001 files this |

**Total: 14 checked / 1 imprecise (R-W4D-002) / 2 partial-scope flags that fold into R-W4D-001.** No false claims; the one imprecision is a digest-line counting nit with the accurate number present in the same report.

## 4. Deferred dispositions (audit)

- **T-W4-009 (NIT, item-10 flood bound)** deferred by IMPR-A — **acceptable**: not in the assigned five; P3 sketch; no behavior change shipped untested.
- **R-W4-006's `_PINS` content pin** not added — **acceptable**: `tests/conventions/**` is outside both lanes' write-sets (NEED-class edit); the citation itself is fixed and the scoped lock is green; the residual (exists+non-blank lock can't see content drift) stays named in R-W4-006. Should ride with the next lane that legitimately touches `tests/conventions`.
- **T-W4-005/006/007 P2/P3 sketches** not landed by IMPR-B — **acceptable**: explicitly not its findings; no gold-plating inside the window.
- **R-W4D-001 (below)** is the one deferral I do **not** accept as "handled": it is nobody's named follow-up yet — ORCH must assign it.

## 5. Findings

### R-W4D-001 [MINOR] R-W4-003 is only half fixed: the CI-side surrogate catch is still open and ownerless
- Location: `.github/actions/paa-verify/binding_check.py:221, :455, :525` (`except Refusal` only; `_plain_text` raises `ValueError` on surrogates).
- Evidence: grep of the shipped script (unchanged by the delta — verified per-commit). A report value carrying a lone surrogate still escapes `cmd_check`/`cmd_summary` as a raw `ValueError` traceback (exit 1 — red direction, local, no data damage) — the exact class R-W4-003's recommended fix named for this file ("in `binding_check.py`, catch `ValueError` alongside `Refusal` … print it as a named refusal").
- Why it matters: not introduced by the delta and never in either lane's assignment — the finding was split across lanes and the CI half fell between them. IMPR-A claims "R-W4-003 FIXED" (true for its lane) while IMPR-B's out-of-scope note assigns it to "its owner", which does not exist. A tracked-but-unowned refusal class.
- Recommended fix: one-line class fix by whoever next legitimately touches `binding_check.py` (or a micro-lane): catch `(Refusal, ValueError)` at the three sites and print named refusals. Revert test: the mirror of IMPR-A's surrogate test in `tests/ci/test_binding_check.py`.

### R-W4D-002 [NIT] IMPR-A digest overcounts its test additions
- `tests_added: 5 new + 1 rewritten` — measured 4 new + 1 rewritten (87 = 83 + 4). The report's own §2 table and fail-before list are accurate; only the digest line overcounts by one. Fix: none required; noted so downstream counts are quoted from §2/collect-only.

### R-W4D-003 [NIT] The bounded residual: O(input) scan working set in `analyze_diff`
- Measured ~100 MiB peak for a maximally line-dense 16 MiB diff (the `split("\n")` list + string objects, ≈6× input), plus eager `_defang_path`/`_excerpt` argument evaluation per overflow match (small bounded CPU, no retention). Bounded by MAX_DIFF_BYTES and inherent to line-scanning — honest, no action required — recorded so no future claim says "zero amplification".

## 6. What I could not verify

- Live GitHub-runner behavior of the trusted checkout (local-action path resolution, `path:`-relative checkout, `base.sha` reachability on a fork with `fetch-depth: 0`) — documentation-verified by IMPR-B with the failure mode loud; first real run remains the check [UNKNOWN: live-runner].
- `tests/conventions` and the full suite (brief forbids); the docs-only spec edit's citation-lock safety is argued from "no new path:line citations" (verified in the diff: none added) + the two greps.
- IMPR-A's full-src `mypy` (266 files) and the `tests/observe tests/cli tests/report` 359-dot run — scoped equivalents clean on my side; plausible, not re-run.

## 7. Verdict

**APPROVE.** All five MAJOR findings the improvement pass targeted are root-cause fixed and verified (measured load, live mutation and fail-before re-verification, real round trip, honest residual wording); scoped suites green (258 passed); no band-aid, suppression, weakened test, or contract change introduced. The delta leaves one pre-existing MINOR (R-W4D-001, the ownerless CI-side surrogate catch) that needs an ORCH assignment, two NITs, and the standard live-runner UNKNOWN for the trusted checkout. Nothing in the delta blocks the final gate.
