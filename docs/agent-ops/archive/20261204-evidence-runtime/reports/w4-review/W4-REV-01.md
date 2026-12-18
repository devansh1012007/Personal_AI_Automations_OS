<!-- ORCH-DIGEST:START -->
agent: W4-REV-01 | task: T-010,T-011 | scope: wave 4a (ed708d5 review stage; 5fe6425+596fabb fail-closed action; 2b68f5a observe-tail repair) | status: COMPLETE | verdict: APPROVE-WITH-CHANGES
findings: BLOCKER 0 | MAJOR 2 | MINOR 4 | NIT 2
claims_audit: 27 claims checked / 3 unsupported-or-false (R-W4-005 verbatim-token claim false; conventions "hang" contradicted by ORCH correction 16:49:59Z; citation-lock claim true-but-insufficient, see R-W4-006)
band_aids_found: none of the banned classes (no sleeps, no blanket try/except — every catch enumerates named classes and lands in a named absence/refusal; no weakened/skipped tests; no TODO-instead-of-fix); one unbounded-growth issue filed as R-W4-001 (pre-truncation finding list)
top_3_risks: (1) R-W4-002 on pull_request the fail-closed gates themselves are PR-authored, so the tampered-bundle→red guarantee holds only against honest PR authors and the action's own "PR must never run its own code as the verifier" sentence overclaims; (2) R-W4-001 a hostile 16 MiB diff yields ~640k Finding objects (~1 GB RSS, ~20 s) before the 512 cap truncates, contradicting model.py's own "the analyzer stops naming findings" docstring; (3) R-W4-003 a lone-surrogate escape in a signed/section JSON crashes `paa review` (and can escape binding_check's Refusal-only catch) with a traceback instead of the promised named refusal
optimizations: DO-NOW 3 | DO-LATER 3 | NOT-WORTH-IT 2
reversal_check: done (structural greps + import-direction analysis + the wave's own reversal suites re-run green; each finding names the test that fails when its fix reverts)
files_changed: 1 (this report only — reviewer is read-only)
contracts_changed: none
ownership_violations: none (per-commit stats show every wave-4a commit inside its write-set)
confidence: high on T-010 (read every new file end-to-end, import graph swept, scoped suites run twice, flood measured, surrogate crash reproduced) / med-high on T-011 (code and gates read and executed locally; real-runner semantics — `if: always()` on composite steps, remote digest/tag validity — are UNKNOWN until a first live run)
last_comms_line_read: 2026-12-14T17:44:00Z (W4-TREV-01 DONE line)
<!-- ORCH-DIGEST:END -->

# Code review — W4-REV-01 (wave 4a: T-010 review stage + T-011 fail-closed action)

## 0. Method

Blind-first: I read the brief, STANDING-ORDERS, the spec sentences (P1.1 `NEW_PRODUCT_SPEC.md:284-292`, P1.4 `:318-320`, §6.3 states `:378-386`), then every new/changed file in `git diff 144ce52..HEAD -- . ':!docs/agent-ops'` before opening either implementer report. I attacked both structural guarantees from the code, ran the allowed scoped suites, reproduced one hostile crash, measured one load amplification, and only then read `W4-IMPL-01-T-010.md`, `W4-IMPL-02-T-011.md` and `W4-FIX-01.md` for the claims audit. All file content treated as data. Evidence tags used throughout; `[RAN …]` lines are my own runs on branch `evrt/w4-review-ci` at HEAD `01888ce`.

```
[RAN git branch --show-current → evrt/w4-review-ci]
[RAN git diff --stat 144ce52..HEAD -- . ':!docs/agent-ops' → 29 files, +5524/−32]
[RAN .venv/bin/python -m pytest tests/review tests/ci tests/observe -q → exit 0, 246 passed (83 review + 92 ci + 71 observe), dot progress only, no F/E; run twice, deterministic]
[RAN .venv/bin/python -m pytest tests/review -q --collect-only → 23+13+8+16+23 = 83; tests/ci → 15+45+13+19 = 92]
[RAN .venv/bin/python -m ruff check src/paa/review src/paa/cli tests/review tests/ci → "All checks passed!"]
[RAN .venv/bin/python -m mypy src/paa/review src/paa/cli/observe.py → "Success: no issues found in 5 source files"]
[RAN .venv/bin/python -m pytest tests/conventions -q → NOT-RUN (brief forbids; ORCH owns this suite; see claims audit #24)]
```

Note: the repo's pytest prints no final summary line under `-q` (output ends at `[100%]`); I verified `exit=0` and zero `F`/`E` progress marks instead — the pass claim rests on the exit code, stated plainly.

## 1. Blind-pass findings (before reading implementer reports)

Formed from diff + code only:

1. **T-010 structural guarantee — HOLDS.** Import direction is one-way: `grep paa.review src/` matches only `src/paa/review/*` (internal) and the two lazy imports inside the door body (`src/paa/cli/main.py:1566,1572`). Nothing in `attest/verify.py`, `attest/bundle.py`, `cli/attest.py`, `cli/record.py`, `cli/observe.py`, `report/*`, `evals/*` imports review; `EXIT_BY_STATE` (`src/paa/cli/attest.py:53-60`) is unreachable from the review stage. The door's exit is execution-local: 0 whenever a validated `paa-review/1` artifact was produced, 1 on refusal or self-contract failure, 2 usage. The stage writes nothing (pinned by `test_the_review_stage_writes_nothing_during_a_review`, tree-hash before/after). Two independent reversal pins (byte-identical verify with a damning planted artifact; `EXIT_BY_STATE` survives `importlib.reload(paa.review)`) plus a source-level grep pin make a silent wire-in fail CI before it ships.
2. **T-010 gap A (load/hostile):** `analyze_diff` emits one `Finding` per matching pattern per added line with **no emission cap**; `from_attested_bundle` truncates to 512 only *after* the full list exists (`src/paa/review/model.py:283-288`), while `model.py:98-101` claims "the analyzer stops naming findings here". Measured amplification below (R-W4-001).
3. **T-010 gap B (hostile):** a diff section that is *valid* UTF-8 JSON carrying a lone-surrogate escape (`"\ud800"`) passes `read_section` and then crashes `analyze_diff` at `src/paa/review/analyzer.py:168` (`diff_text.encode("utf-8")`) with a raw `UnicodeEncodeError` — a traceback, not the promised `ReviewRefused` (R-W4-003, reproduced).
4. **T-010 gap C (consistency):** `read_review` (`src/paa/review/schema.py:427-430`) uses plain `json.loads` — duplicate JSON keys silently collapse last-wins — while T-011's `binding_check.py:184-199` refuses duplicate keys *by name* for the sibling artifact, calling a collapsed duplicate "exactly the shape a tamperer wants" (R-W4-004).
5. **T-011 walk of every green path:** empty trust → step 1 refusal (exit 1) before anything runs; missing bundle/foreign path → refusal; bad pin (`main`, short sha, metachars) → refusal; pinned install; `paa verify --json` exit captured with `set +e` (127/2/anything → verdict gate "unknown verify exit code" refusal); strict default refuses exit 3/1/4/5/6; verdict state derived **only** from the exit code via the script's own `STATE_EXITS` (never report data); refusal lines never match the `exit=[0-9]+ state=` sed, so outputs stay unset as documented; binding check requires a full 40/64-hex expected head, an exactly-once full sha in a *present, `signed`, verbatim-labeled* item 2, refusing ambiguity, absence, drift, mismatch; duplicate-key/foreign-tag/oversized/non-UTF8 reports refuse. I could not construct a tampered/missing/foreign bundle→green path *against an honest tree* (the reservation that became R-W4-002 is about whose code the gates are, not their logic).
6. **T-011 gap (provenance):** on `pull_request` the checkout *is the PR tree*, so `uses: ./.github/actions/paa-verify` runs the PR's own `action.yml` and `binding_check.py` — the gates that decide green/red are PR-authored. The pinned verifier is honest; the policy layer over it is not (R-W4-002).
7. **Docs drift:** `docs/modules/cli.md:79` still cites `cli/main.py:1526` for the `paa init` registration, which moved to `main.py:1658-1659` when the review door was inserted above it (R-W4-006); the audit remaps (`observe.py` +1 shift) checked out correct.
8. **Token compliance:** `.github/actions/paa-verify/README.md:46` still carries `pull_request_target` verbatim; `paa record` survives as `` `paa record` `` + "verify door" in `action.yml:221`/`README.md:7` (the guard phrase dodged by the backtick — inert prose, per tests/ci's own doctrine, but the R2 claim of "no verbatim tokens anywhere in shipped .github/" is false) (R-W4-005).

## 2. Claims audit

| # | Implementer claim | Verified? | Evidence / finding |
|---|---|---|---|
| 1 | IMPL-01: no `src/paa/review` existed at base; P1.4 unimplemented | ✅ | `git show 144ce52` has no review paths; W0R-INV-cli.md:116 corroborates |
| 2 | Builder reads the **signed diff section** via `read_section`, never a live recompute | ✅ | [VERIFIED src/paa/review/model.py:232-276] manifest → declared sha → `read_section` only |
| 3 | Analyzer is pure, linear, never executes diff content; `split("\n")` not `splitlines()` | ✅ | [VERIFIED src/paa/review/analyzer.py:158-320, 222-231] — with the R-W4-001 caveat on the unbounded finding list |
| 4 | Excerpts inert via **reused** `paa.report.escape._console_text`; paths defanged; gate refuses remaining traversal | ✅ | [VERIFIED analyzer.py:47,141-155; schema.py:332-336]; tests pin both |
| 5 | Door: exit 0/1/2 execution-local, lazy imports, own `Console(emoji=False, highlight=False)` + `markup=False` | ✅ | [VERIFIED src/paa/cli/main.py:1515-1645]; import sweep in §1.1; `test_a_missing_bundle_argument_is_usage` pins exit 2 |
| 6 | Observe tail: §6.2 block, named absences, hostile bundle never a traceback, correlation stays last | ✅ | [VERIFIED src/paa/cli/observe.py:200-390]; 2b68f5a repair + `test_the_observe_tail_keeps_the_correlation_last…` pin it; IMPL-01's "appends … after" wording is superseded by W4-FIX-01 (documented there) |
| 7 | tests/review = 82 tests, green | ✅(stale count) | [RAN collect → 83 post-repair (82 at ed708d5 + 1 repair test)]; my two full runs green |
| 8 | ruff clean; mypy src clean (266 files) | ✅ scoped | [RAN ruff → passed; RAN mypy on review+observe → 5 files clean]; full-src mypy NOT-RUN by me — two reports claim it, consistent with scoped result |
| 9 | Citation remaps keep the citation lock green | ⚠️ true-but-insufficient | observe.py remaps correct (+1 shift); **`docs/modules/cli.md:79` main.py:1526 drifted** (R-W4-006); the generic lock checks exists+non-blank only (tests/conventions/test_docs_references.py:15-16), so green ≠ correct |
| 10 | README status regen via `scripts/status.py --write` | ✅ | [VERIFIED README.md:315] 266 files / 128,539 lines / 7,236 tests — consistent with +4 src files |
| 11 | IMPL-02: P1.1 b1 pinned verifier, `main` not installable, tag-vs-digest tradeoff stated | ✅ | [VERIFIED action.yml pin gate + install step; `git tag -l` shows v4.2.0 locally]; default matches `paa.__version__` 4.2.0 |
| 12 | b2 explicit trust; empty trust = named refusal (fork posture) | ✅ | [VERIFIED action.yml step 1 `if:` + refusal text; test_action_steps executes the gate] |
| 13 | b3 A-009 report-side binding; item 2 verbatim label + `signed` + exactly one full sha | ✅ | [VERIFIED binding_check.py:294-356]; label matches `paa/report/model.py:60` verbatim; drift-guard tests pin constants against live `paa` |
| 14 | b4 summary inert/bounded; posts nothing | ✅ | [VERIFIED binding_check.py:406-485; `_md_scalar` fence > longest backtick run; 200-char bound]; escaping tests incl. newline/backtick/ANSI/bidi/oversize |
| 15 | b5 strict default fails exit 3; every refusal named twice | ✅ | [VERIFIED action.yml verdict step + binding_check.py:364-398]; verdict state from `STATE_EXITS` only, refusal lines don't match the output sed → outputs unset as documented |
| 16 | b6 no merge/deploy | ✅ | structural (composite action) + FORBIDDEN_TOKENS lock on code lines |
| 17 | b7 malicious artifacts/fork PRs tested | ✅ / ⚠️ | tests/ci mirrors the attest hostile classes; **the fork-PR gate provenance gap (R-W4-002) is neither tested nor stated** |
| 18 | Zero src edits at T-011 | ✅ | `git show --stat 5fe6425 596fabb` touch no `src/` |
| 19 | §12 "forbidden capability tokens do not appear verbatim anywhere in shipped .github/ files" | ❌ | `.github/actions/paa-verify/README.md:46` carries `pull_request_target` verbatim (R-W4-005); their own §11 grep only covered the two `.yml` files |
| 20 | "grep -r 'paa record verify' .github/ → 0 hits" | ⚠️ misleading | true for that exact phrase, but `` `paa record` `` + "verify door" remains at action.yml:221/README.md:7 — compliant with the raw guard and with tests/ci's comment doctrine, yet the prose still names the door; R2's framing ("name the doors without the verbatim invocation token") is accurate for action.yml, overstated for README |
| 21 | tests/conventions **HANGS** at test 13 | ❌ | contradicted by ORCH CORRECTION 16:49:59Z: the import-sweep takes 3m19s (22 passed, timed); 02R2's 120-200 s caps killed it mid-sweep. The reviewer brief's "slow, not hung" agrees. Their out-of-scope finding should be retracted |
| 22 | tests/ci = 92 collected (13 action_steps / 12 summary / 45 binding / 19 shape) | ✅ total, ⚠️ split | [RAN collect → 92 total; actual split 15/13/45/19] — digest numbers stale, total correct |
| 23 | "the verifier is never the code under test: a PR must never run its own code as the verifier" (action.yml:12-14, spec doc) | ⚠️ overclaims | true for the pinned `paa` install; **false for the verdict machinery** (binding_check.py + action.yml come from the PR checkout) — R-W4-002 |
| 24 | Bundle on PR path = PR tree at `attested-bundle/`; missing bundle = red | ✅ | [VERIFIED bundle-verify.yml:96 + bundle gate + tests] |
| 25 | W4-FIX-01: block moved above pointer lines; correlation-last restored; test additive only | ✅ | [VERIFIED observe.py:201-206 + test_observe_tail.py:132-155]; pre-repair gate failure matches ORCH COMMS 17:13:07Z |
| 26 | IMPL-01 §5 "tests/cli + tests/report + tests/conventions green" | ⚠️ unverifiable | I did not run those scopes (brief); consistent with #21's correction (conventions is slow-not-hung, so their green claim predating 02R2's timeouts is plausible) |
| 27 | ORCH-DIGEST file lists match the actual diffs | ✅ | per-commit `--stat` audited for all four code commits |

**Claims audit total: 27 checked / 3 unsupported-or-false** (#19 false, #21 contradicted by ORCH's own repro, #9 true-but-insufficient), plus two stale-number notes (#7, #22) that do not change any conclusion.

## 3. Long-run test (independent answers)

- **Source:** the analyzer is a pure closed-vocabulary function (determinism pinned twice: `test_equal_input_yields_equal_output`, `test_two_reviews_of_one_bundle_agree_except_their_clock`); the review artifact is tied to the bundle's signed section identity, and the CI gate is tied to the door's own exit contract restated as data, drift-guarded against the live package by `tests/ci/test_binding_check.py::TestTheContractPins`.
- **Load (100×):** ordinary 100× load is fine (600-binary-file diff scans to completion; over-budget diff refuses through the real seam with both numbers, tested). The **hostile-shape load** is the problem: measured `[RAN analyzer on a 4 MiB all-six-patterns diff → 160,000 findings, 5.06 s, 299 MiB peak RSS]` ⇒ extrapolated at the 16 MiB budget ≈ 640k findings ≈ 1 GB RSS / ~20 s before the builder truncates to 512 (R-W4-001). T-011 side: report capped at 1 MiB, summary values bounded at 200 chars, one verify invocation per run — bounded.
- **Hostile:** traversal-shaped diff paths flagged with defanged labels and gate-refused in payloads; duplicate finding ids / unknown patterns / oversized arrays / non-object blocks refused by name; non-UTF8 blobs refuse; **lone-surrogate JSON escapes crash instead of refusing** (R-W4-003, reproduced); duplicate JSON keys collapse silently in `read_review` (R-W4-004) while being refused next door in `binding_check`. T-011: tampered/foreign/missing/oversized/duplicate-key reports, symlinked/oversized report paths, prefix heads, ambiguous identities, state/exit disagreement — all refused with named reasons (executed, not grepped).
- **Operability:** every T-011 refusal names itself in the step log and in `$GITHUB_STEP_SUMMARY` (tested); the verify door's captured exit and stderr are echoed; a refused verdict sets no outputs. `paa review` prints the artifact's identity, budget, truncation flag and time; a refusal is one red sentence. Debugging a red `bundle-verify` step starts with the named gate line — good.
- **Reversal:** reverting the wave fails `tests/review` collection (new imports) and re-breaks the correlation-last gate test; wiring findings into verify would trip `test_the_verifier_imports_nothing_from_the_review_stage` / the EXIT_BY_STATE pin; widening triggers/permissions or unpinning actions trips `tests/ci/test_workflow_shape.py`; drifting `EXIT_BY_STATE` trips both the workflow-shape exit-table pin and `TestTheContractPins`. Each finding below names what its fix reverts to.

## 4. Findings

### R-W4-001 [MAJOR] Analyzer builds the entire finding list before the 512 cap; docstring claims otherwise
- Location: `src/paa/review/analyzer.py:186-196` (`_emit` appends unconditionally), `src/paa/review/model.py:283-288` (builder truncates after the fact), `src/paa/review/model.py:98-101` (false claim).
- Evidence: `[RAN analyze_diff on a 4.0 MiB diff whose every added line matches all six secret shapes → 160,000 findings, 5.06 s, 299 MiB peak RSS]`; linear extrapolation to the reachable 16 MiB budget (a hand-crafted bundle needs no signature — `read_manifest`/`read_section` never check one) ≈ 640k `Finding` objects, ~1 GB RSS, ~20 s. `analyzer.py`'s own docstring (36-38) is accurate ("truncated by the builder"), but `model.py:98-101` states "The analyzer stops naming findings here and sets findings_truncated" — it never stops.
- Why it matters: standing orders ban unbounded growth; the stage's own contract is "a diff over budget is refused, not a long hang", yet a diff *under* budget produces a ~75× memory-amplified spike on the local review door (operator machines, constrained CI). It also contradicts the module's stated honesty contract, which a future reader will trust.
- Recommended fix: stop emission at the cap inside `analyze_diff` (keep counting matches past the cap; return the truncation flag in stats; builder sets `findings_truncated` from it), then fix `model.py:98-101`. Revert test: `test_a_100x_diff_is_scanned_to_completion_with_truncation_named_later`'s "engine must return every finding" comment/assertion changes meaning — rewrite it to pin *counted, named* truncation at the engine seam instead of full materialization.

### R-W4-002 [MAJOR] On pull_request, the fail-closed gates themselves are PR-authored — the headline guarantee holds only against honest PR authors
- Location: `.github/workflows/bundle-verify.yml:78-92` (checkout of the merge ref + `uses: ./.github/actions/paa-verify`), `.github/actions/paa-verify/action.yml:12-14` (the overclaim), `docs/interfaces/attested-bundle-spec.md` ("the verifier is never the code under test: a pull request must not run its own checkout as the verifier").
- Evidence: for `pull_request` events GitHub runs the workflow file *and* resolves local `uses:` from the PR's merge-ref checkout. A hostile PR can rewrite `binding_check.py` (`cmd_verdict` → unconditional success) or `action.yml` itself, then submit an unsigned/tampered bundle: the honest pinned verifier writes exit 1 into the exit file, but the PR-authored gate ignores it and the step goes green — including a green-looking summary and outputs. Everything downstream of the pinned install (verdict gate, binding check, summary, and even the bash that invokes `paa verify`) is attacker text on this trigger.
- Why it matters: the wave's core promise ("a tampered/missing/foreign bundle yields a red step") and P1.1's fail-closed bullet are enforced *by code the adversary ships* on exactly the fork-PR path the design calls out. The pinned `paa` install is real, but the policy layer above it is not — and neither the action's comment, the spec doc, nor either implementer report acknowledges this boundary.
- Recommended fix (docs+design, no contract change): (a) state the boundary honestly — the fail-closed guarantees are enforcement-grade only when the workflow/action files are trusted (dispatch, trusted branches); on a hostile PR the check is advisory; (b) close the main vector cheaply: fetch `binding_check.py` from a trusted ref (`git show ${BASE_SHA}:…` or checkout of `github.event.pull_request.base.sha` into a second path) and run *that* copy; (c) keep the designated follow-ups visible for true enforcement: verifier-side `paa verify --expect-head` (already recorded, A-009) plus a trusted-ref enforcement pattern (workflow_run / merge queue). Revert test: a `test_workflow_shape` assertion pinning the trusted-gate fetch (or, minimally, the doc sentence) fails if the boundary is re-overclaimed.

### R-W4-003 [MINOR] Lone-surrogate escapes crash with a traceback instead of the promised named refusal
- Location: `src/paa/review/analyzer.py:168` (`diff_text.encode("utf-8")`), `src/paa/review/model.py:296` (same encode), `.github/actions/paa-verify/binding_check.py:519-527` (`main()` catches only `Refusal`; `_plain_text` raises `ValueError` on surrogates at `:145-148`).
- Evidence: `[RAN json.loads of a valid-UTF-8 section blob containing "\\ud800" → analyze_diff raised UnicodeEncodeError: 'utf-8' codec can't encode character '\ud800'…]`. The blob passes `read_section` (it decodes and parses fine), so neither the "unreadable blob" nor the "review budget" refusal fires; `paa review` dumps a traceback (exit still 1 — red direction, local door, no data damage). The same class escapes `cmd_check`/`cmd_summary` as an uncaught `ValueError` traceback if a report value carries a surrogate (reachable only via a surrogate-bearing signed report — exotic, but the same missing class).
- Why it matters: the review stage's contract is "every foreseen hostile shape raises `ReviewRefused`… never a traceback"; tests/attest's hostile suite mirrors non-UTF8 *bytes* but misses valid-JSON-with-surrogate-escapes. A crash report teaches operators to ignore tracebacks from this tool.
- Recommended fix: wrap the encode in `analyze_diff`/`from_attested_bundle` (or pre-flatten via a `_plain_text`-style surrogate refusal) and map it to `ReviewRefused`; in `binding_check.py`, catch `ValueError` alongside `Refusal` in `main()` and print it as a named refusal. Revert test: add the surrogate-section class to `tests/review/test_review_stage.py::TestTheStructuredRefusals` (it fails before the fix).

### R-W4-004 [MINOR] `read_review` silently collapses duplicate JSON keys; the sibling CI door refuses them by name
- Location: `src/paa/review/schema.py:427-430` (plain `json.loads`) vs `.github/actions/paa-verify/binding_check.py:184-199` (`_no_duplicate_keys` object-pairs hook).
- Evidence: `{"findings":[…A…], "findings":[…B…]}` reads as B with no signal; the T-011 script's own docstring calls a collapsed duplicate "exactly the shape a tamperer wants" and refuses it.
- Why it matters: two readers of the same artifact family hold different tamper postures; a consumer of `paa-review/1` (CI tooling per P1.4) inherits the weaker one silently. Impact is bounded (review artifacts are evidence-only), so MINOR, but the inconsistency is a doctrine drift the repo explicitly fights elsewhere.
- Recommended fix: reuse the duplicate-refusing loader (stdlib-only, as binding_check does) in `read_review`. Revert test: add the duplicate-key class to `tests/review/test_schema.py` (fails before the fix).

### R-W4-005 [MINOR] Verbatim `pull_request_target` still shipped in the action's README; the R2 compliance claim is false as stated
- Location: `.github/actions/paa-verify/README.md:46`.
- Evidence: `[RAN rg -n "pull_request_target" .github/ → 1 hit: README.md:46]`; IMPL-02 §12 claims the tokens "do not appear verbatim anywhere in shipped .github/ files"; their §11 grep covered only `bundle-verify.yml` and `action.yml` (0/0 there — true). `paa record` also remains at `action.yml:221` / `README.md:7` as `` `paa record` `` + "verify door" (guard phrase dodged by the backtick — inert prose under tests/ci's own doctrine, but not what "name the doors without the verbatim token" implies for the README).
- Why it matters: the orchestrator's guard is a raw grep across `.github/` (per 596fabb's own message); the wave's stated goal was passing it everywhere, and the repo's own lint can't catch it (`FORBIDDEN_TOKENS` checks only WORKFLOW+ACTION, and `_code_text` strips only full-line `#` comments — README lines are neither).
- Recommended fix: one-line README reword (e.g. "no privileged-fork trigger"); optionally add the action README to the shape-lint's file list. Revert test: extend `TestNoMergeOrDeployCapability` to the README.

### R-W4-006 [MINOR] Citation drift: `docs/modules/cli.md:79` points the `paa init` registration at the review door's comment block
- Location: `docs/modules/cli.md:79` (cites `cli/main.py:1526`); actual registration now `src/paa/cli/main.py:1647-1659` (`# ``paa init`` …` block; `def init(` at 1659); line 1526 now sits inside the review door's own comment.
- Evidence: `[RAN sed -n '1524,1528p' src/paa/cli/main.py → review-door comment lines]; [RAN rg -n "app.command\(\)\(init\)|def init\(" → 1659]`; `git show 144ce52:docs/modules/cli.md` line 79 cited 1526 correctly pre-insertion.
- Why it matters: the repo treats `path:line` citations as promises ("go there and this is what you will find" — tests/conventions/test_docs_references.py:3-4); the wave remapped the `observe.py` +1 shift but missed the one citation *below* its insertion point, and the generic lock (exists + non-blank) cannot see it. Ironically both the review-door comment and cli.md:79 assert "no cited line above it moves".
- Recommended fix: remap `docs/modules/cli.md:79` to `cli/main.py:1659`. Revert test: add a content pin (`("docs/modules/cli.md", "main.py:1659", "def init(")`) to the conventions lock's `_PINS`.

### R-W4-007 [NIT] `paa review` absent from the command tables and repository map
- Location: `docs/modules/cli.md` command table, `docs/README.md` entry-point list, `docs/architecture/repository-map.md` command table.
- Evidence: `rg "paa review" docs/ --glob '!docs/agent-ops/**'` → no doc tables list it, while every other door (`observe`, `record`, `attest`, `recover`, `ledger`…) is listed with its `file:line`.
- Why it matters: the wave's write-set scoped those docs to "citation remaps", so this may be deliberate deferral — flagging for ORCH: the new public door is discoverable only via `--help`. Fix: one row per table in the next docs wave.

### R-W4-008 [NIT] Three `# type: ignore[arg-type]` in the review test fixture
- Location: `tests/review/test_schema.py:87-89` (`_model` helper).
- Evidence: the helper builds typed models from deliberately-dynamic dict payloads; `rg -c "type: ?ignore" tests/` shows the same pattern is house-consistent (tests/skills ×3+, tests/chat), and `src/paa/review/` itself carries **zero** suppressions (checked).
- Why it matters: none materially; noted because the doctrine bans suppressed types and the reviewer must state where they exist and why they are acceptable. Fix (optional): `cast()` or construct via `model_validate`.

## 5. Attempts to break it

T-010 (each attacked, outcome):
- Plant a damning `paa-review/1` next to a bundle → `paa verify` byte-identical (suite) + no import path (my sweep) + nothing written to the bundle tree (tree-hash test). **Holds.**
- Foreign manifest / missing diff section / non-UTF8 blob / over-budget diff / clean tree / git-less workspace → named `ReviewRefused` or named absence, exit 1/0 as contracted (suite + read). **Holds** except the surrogate class (R-W4-003).
- 16 MiB hostile diff → refused over budget; under budget → R-W4-001 amplification (measured).
- Path-shaped findings as filesystem instructions → `..` defanged at emit, gate refuses remaining traversal, verbatim shape stays in the inert excerpt. **Holds.**
- Sneak a pattern past the scanner → bare-CR line smuggling blocked by `split("\n")` discipline; multi-pattern lines named per pattern; no regex has nested quantifiers (read all six; linear).
- Exit-code laundering → the door's exit encodes only its own execution; findings-bearing bundles exit 0 by design with the sentence "`paa verify` owns the verdict" printed.

T-011 (each attacked, outcome):
- Empty trust on a fork PR → step-1 named refusal (executed in tests). Missing bundle → refusal (executed). `main`/short-sha/metachar pin → refusal, `PIN_REF` never exported (executed).
- Tampered report: foreign tag, wrong version, missing fields, duplicate keys, >1 MiB, symlink/dangling/oversized paths, non-object, 12/10 items, duplicate item keys, unknown state, state/exit disagreement, string/bool exit code → all refuse by name (suite). **Holds vs an honest tree.**
- Head games: 7-char prefix, prefix binding, two `head <sha>` occurrences, control-char-wrapped second sha, uppercase sha, sha256-repo heads → prefix/ambiguity refuse; case/space handled (suite).
- Strict bypass: exit 3 under default → refusal naming the policy (executed); `strict: "banana"` → refusal; non-strict adds *only* exit 3 (executed).
- Green-from-chaos: verify crashed (127) / killed / stderr noise / report file absent → verdict or binding refuses; outputs stay empty on refusal (refusal lines don't match the sed; read). **Holds vs an honest tree.**
- The one I could not break *logically* but must flag: **break the tree itself** — the gates are PR-authored on `pull_request` (R-W4-002). This is the path a tampered bundle takes to green on a hostile PR; it is a provenance/design gap, not a gate-logic bug.

## 6. Dimension checklist

- Correctness of both structural guarantees: T-010 ✅ (verified structurally and by re-running the reversal suites); T-011 ✅ against an honest tree / ⚠️ provenance on hostile PRs (R-W4-002).
- Spec coverage: P1.1 seven bullets → each maps to a named mechanism + test (claims #11-#17); P1.4 → analyzer/door/artifact/reversal complete; §6.3 six states consumed read-only as data.
- Tests: 175 new tests across the two tasks (83+92), behavior-focused, deterministic (ran twice), hostile classes enumerated; missing: surrogate class (R-W4-003), duplicate-key class for `read_review` (R-W4-004), trusted-gate provenance pin (R-W4-002), strict-default literal pin in the YAML (corroborates TREV's T-W4-002).
- Doctrine: no sleeps, no blanket excepts (observe.py's 5-class catch lands in a named absence — acceptable), no mocked units under test, no weakened tests (W4-FIX-01 was purely additive), no special-cased inputs. One unbounded-growth issue (R-W4-001). Three test-only type suppressions, house-consistent (R-W4-008).
- Duplicated code: `binding_check.py` *copies* `_plain_text`/`_md_scalar` deliberately ("copied, not imported, on purpose" — the pinned-release constraint) with a drift-guard test byte-comparing the copies against the canonical module — a defensible, tested duplication, not a band-aid.
- Long-run answers: §3. Reversal pins are in place for both tasks.

## 7. Optimization and simplification opportunities

| # | Location | Evidence | Impact | Effort | Risk | Verdict |
|---|---|---|---|---|---|---|
| 1 | `analyzer.py:_emit` | R-W4-001 measurement | removes ~GB hostile spike; honors own docstring | small | low (pin rewrite) | **DO-NOW** |
| 2 | `README.md:46` + `cli.md:79` | R-W4-005/006 | guard-clean; citation promise kept | trivial | none | **DO-NOW** |
| 3 | `review/schema.py:read_review` | R-W4-004 | one tamper posture across artifact readers | small | low | **DO-NOW** (next wave) |
| 4 | trusted-gate fetch / docs boundary | R-W4-002 | restores the advertised guarantee vs hostile PRs | medium | medium (runner semantics) | **DO-LATER** (with the `--expect-head` follow-up) |
| 5 | surrogate refusal helper | R-W4-003 | closes the traceback class in both artifacts | small | low | **DO-LATER** |
| 6 | command-table rows for `paa review` | R-W4-007 | docs parity | trivial | none | **DO-LATER** (docs wave) |
| 7 | promote `_console_text` to public API (analyzer imports a private name) | `analyzer.py:47` | hygiene only | trivial | none | **NOT-WORTH-IT** now (drift-guarded ecosystem already touches privates by design) |
| 8 | `Console(emoji=False)` on the observe console for bundle-derived strings | `observe.py:38` vs main.py door | cosmetic consistency; markup already off; values pre-flattened | trivial | low | **NOT-WORTH-IT** (render_text output is pre-flattened; no verdict channel) |

## 8. Cross-agent / cross-task interactions observed

- A-009 held cleanly: T-011 zero-src-edits is real, and T-010's sole-writer claim over `cli/main.py`/docs citations is consistent with the per-commit stats. The one interaction cost — T-010's insertion drifting `cli.md:79` below it — is exactly the collision class A-009 tried to avoid, and it slipped (R-W4-006).
- T-011's binding contract is load-bearing coupled to T-009/W3's `paa-report/1` shape; the drift-guard tests (constants pinned against the live package, escape helpers byte-compared) are the right seam discipline and passed.
- W4-FIX-01's repair is root-cause (ordering contract restored, invariant pinned additively; the pre-existing gate test unmodified) — no band-aid.
- W4-TREV-01 (parallel test reviewer) converged with me on scope and counts (83/92, both green twice) and corroborates the strict-default YAML pin gap; my R-W4-002 (gate provenance) is distinct from their top findings.

## 9. What I could not verify

- `tests/conventions` (brief forbids; ORCH owns it). Both implementer claims about it are therefore audited only against ORCH's own repro (slow-not-hung, 3m19s, 22 passed).
- Full-suite status and the full-src `mypy` run (orchestrator's gate; I ran scoped equivalents — both clean).
- Real GitHub runner behavior: `if: always()` on composite-step failure paths (IMPL-02's own stated uncertainty), the remote validity of `v4.2.0` and of the two pinned digests (the 40-hex pins match ci.yml's by test, but I cannot verify the digests against GitHub's real commit SHAs offline) — all need a first live run; none can flip a step from red to green except as analyzed in R-W4-002.
- Whether `attested-bundle/` bundles will exist on real PRs (producer workflow choice; missing = red by design).
