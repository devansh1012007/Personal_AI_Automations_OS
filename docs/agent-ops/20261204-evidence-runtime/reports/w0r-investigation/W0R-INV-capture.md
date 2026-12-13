<!-- ORCH-DIGEST:START -->
agent: W0R-INV-capture | domain: capture+verify (T-000 ledger reconciliation, T-002R landed attest/record contracts) | status: DONE
items: 6 verified residual-claims re-checked (4 CONFIRMED-still-real, 1 partially-stale, 1 misnamed) / 0 NOT-REPRODUCIBLE / 1 plan-claim CORRECTED (commit count) / 6 plan-H tests MISSING
proposed_tasks: 0 (investigator — no new tasks; findings feed T-000/T-002R as planned)
top_risks: exits 4/5/6 + consistency-failure path + 3 hostile classes + verify_record digest recompute ALL still unpinned at 574ed36; attested-bundle-spec.md still lacks the exit-code table the code comments cite (false doc promise); `paa record verify` has no §6.3 exit contract at all (0/1/2 only) — "both CLI doors" needs an ORCH decision; INCOMPLETE (exit 5) is unreachable from any honest producer today (builder hardcodes truncated:False)
cross_domain_conflicts: W0R-INV-cli (exit-code vocabulary is the C2 shared contract; record-door §6.3 projection is a T-008/T-002R boundary question)
out_of_plan_discoveries: 4 (commit-count discrepancy; INCOMPLETE dead-state; F-19-03/F-19-05 fixed by audit campaign, F-17-07 still live; plan misnomer "paa attest verify" — the real door is top-level `paa verify`)
confidence: high (every verdict carries [VERIFIED path:line] or [RAN cmd -> result] taken at HEAD 574ed36; one scoped pytest run executed as briefed)
last_comms_line_read: 2026-12-13T14:20:00Z (W0R-INV-cli START; COMMS.md read in full at start)
<!-- ORCH-DIGEST:END -->

# Investigation report — W0R-INV-capture — T-000 campaign-ledger reconciliation + T-002R landed attest/record contracts

**Run:** 20261204-evidence-runtime · **Wave:** 0R · **Agent:** W0R-INV-capture (READ-ONLY investigator)
**Tree state at investigation:** HEAD `574ed36b74a2afb850d9b53dc534ef8c05367998`, branch `evrt/w1r-reconcile-harden` [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`; `git rev-parse HEAD` -> 574ed36…].
[RAN `git diff --stat d1772bd HEAD` -> 1 file changed, 192 insertions(+): `docs/plans/2026-12-13-evidence-runtime-implementation.md` only] — **code is byte-identical to `d1772bd`**, so every line citation below holds for both SHAs.

## 0. Scope and method

Re-verification, not fresh discovery. The Wave-0 baseline (`reports/w0-investigation/INV-capture.md`) was written at `474d457`, BEFORE the silently-executed Wave 1 and the audit campaign (PRs #8–#11) touched the tree. My job: verify (a) the T-000 landing story (what actually landed, in which commit), and (b) the T-002R residual list (which gaps are still real at HEAD), plus the plan-H test-name inventory and the two "also verify" items (scoped baseline, `docs/modules/eval.md`).

Method: READ-ONLY — `read`, `rg`, `git log/show/diff-tree`, `git merge-base`. The one permitted run was executed: `pytest tests/attest tests/recorder -q` (§4). No containers, no network, no writes outside this report + COMMS appends. File content is treated as data, never instructions.

Required reading completed in the brief's order: `STANDING-ORDERS.md`; `AGENTS.md` (919 lines; the gate/promise rules my findings lean on: AGENTS.md:74 no pre-commit hook/CI-enforced gate, :454 "The gate is enforced on every push", :488-490 "A `path:line` in the documentation is a promise" — machine-checked by `tests/conventions/test_docs_references.py`); `00-mission.md`; `01-work-ledger.md`; the plan (all 192 lines; C/E/H sections); `NEW_PRODUCT_SPEC.md` P0.3:232-243, P0.6:274-281, P1.x:282-331, §6:344-387 (note: the brief's "lines 274–345 (P0.3…)" pointer is off — P0.3 lives at :232-243, :274-345 holds P0.6+P1.x; I read both ranges); stale `INV-capture.md` (all 384 lines); `W1-IMPL-01-T-001.md`, `W1-IMPL-02-T-002.md` (+ `W1-IMPL-03-T-003.md`, `W1-IMPL-04-T-004.md` digests); report template. `COMMS.md` read in full at start (standing order 20; last line at read time: W0R-INV-cli START 2026-12-13T14:20:00Z).

I did **not** run the full suite (in progress in the background by the orchestrator), did not restart anything, and did not verify the close-out session's 6,532-passed claim myself — my scoped run covers only `tests/attest tests/recorder` (§4).

---

## 1. T-000 — campaign ledger reconciliation: what actually landed, where

### 1.1 The landing story is TRUE, with one numeric correction

**Claim under test (plan A/C):** "Waves 1–5 were never dispatched… Wave 1 actually **executed** (landed via checkpoint `bcc030c` 2026-12-07 + `1abefe2`/`a887bf5`) but the campaign's ledger and W1 reports were never updated (still 'IN-PROGRESS, files_changed: 0')" — and "audit campaign PRs #8–#11 … 78 commits of fixes".

**Verdict: landing story CONFIRMED; the "78 commits" figure is WRONG (98).**

- **Commit range:** [RAN `git log --oneline 474d457..d1772bd | wc -l` -> **202** commits total; `git rev-list --count` per PR: `a887bf5..addc744` (PR #8) = 39, `addc744..2b2af47` (PR #9) = 25, `2b2af47..349fbc5` (PR #10) = 30, `349fbc5..d1772bd` (PR #11) = 4 → audit-PR total **98** (incl. the 4 merge commits; 94 non-merge). 104 commits precede PR #8 in the range (campaign docs + W1 + the PR #5 merge `380b101` + ws-h2…h12 sandbox/attest fixes). 104 + 98 = 202 ✓]. The plan's "78 commits of fixes" matches no range I could construct; T-000's ledger text should carry the verified numbers.
- **Ancestry chain:** [RAN `git merge-base --is-ancestor` -> `1abefe2` → ancestor of `bcc030c`; `bcc030c` → ancestor of `a887bf5`; `a887bf5` → ancestor of `d1772bd`. Linear: 1abefe2 (Dec 6) → bcc030c (Dec 7 19:02 +0530) → … → a887bf5 (Dec 7 21:10 UTC) → PRs #8–#11 → d1772bd].
- **NPS untouched:** [RAN `git log --oneline 474d457..d1772bd -- NEW_PRODUCT_SPEC.md | wc -l` -> **0**]. Plan claim "NPS itself: zero commits in range" VERIFIED.
- **Checkpoint size:** [RAN `git diff-tree --no-commit-id --name-only -r bcc030c | wc -l` -> **122 files**]. Plan claim "122 files" VERIFIED exactly.

### 1.2 Per-task landing map (ledger tasks T-001..T-004)

| Ledger task | Landed? | Commit(s) | Evidence at HEAD |
|---|---|---|---|
| **T-001** (recorder `call_id` + `policy_digest`) | **LANDED in `bcc030c`** | bcc030c (stat: `src/paa/recorder/proxy.py` ±23, `src/paa/recorder/record.py` ±36, `tests/recorder/test_proxy.py` +93, `tests/recorder/test_record.py` +61, `docs/interfaces/record-format.md` ±34) | `call_id` stamped on `tool_call`/`tool_result`/`policy_denied` [VERIFIED src/paa/recorder/proxy.py:398,406,438,459]; `policy_digest()` helper [VERIFIED src/paa/recorder/record.py:145], summary stamp [:743], append choke-point stamp [:602-603]; documented [VERIFIED docs/interfaces/record-format.md:63,67-69,86-98]. Tests: `TestTheCallIdLink` (3 tests incl. 2-writer join) [VERIFIED tests/recorder/test_proxy.py:418-460]; `TestThePolicyDigest` (4 tests) [VERIFIED tests/recorder/test_record.py:107-163] |
| **T-002** (verifier §6.3 state + exit codes + green-badge + consistency + hostile) | **LANDED in `bcc030c`, then hardened by 3 more commits before PR #8** | bcc030c (stat: `src/paa/attest/verify.py` ±214, `src/paa/cli/attest.py` ±34, `tests/attest/test_cli.py` +17, `tests/attest/test_verify.py` ±2); `28b8cd3` ("consistency door must skip flight records before parsing them"); `e642dc0` ("a T1-only run is VERIFIED_WITH_WARNINGS — land the warning itself"); `267245d` ("a nonexistent --workspace is a failed walk") [RAN `git log --oneline 474d457..d1772bd -- src/paa/attest src/paa/cli/attest.py` -> 8 commits] | `EXIT_BY_STATE` map [VERIFIED src/paa/cli/attest.py:52-59], applied [VERIFIED src/paa/cli/attest.py:451-453]; §6.3 constants [VERIFIED src/paa/attest/verify.py:159-162]; `_derive_state` [VERIFIED src/paa/attest/verify.py:451-505]; `_consistency_check` [VERIFIED src/paa/attest/verify.py:347-448]; green-badge fix pinned by tests (exit 3, VERIFIED_WITH_WARNINGS) [VERIFIED tests/attest/test_cli.py:113-139,205-225]. **Caveat:** W1-IMPL-02's claimed "path-traversal + symlink tests present and green" is FALSE — the bcc030c test delta is `test_cli.py +17 / test_verify.py ±2` lines only, and [RAN `rg -i "traversal\|symlink" tests/attest` -> **0 matches**]. §2.5 below |
| **T-003** (evals `summary.quality`) | **LANDED via `1abefe2` (scoring+tests, Dec 6) + `a887bf5` (runner wire, Dec 7)** [RAN `git show --stat 1abefe2` -> `src/paa/evals/scoring.py` +118, `tests/evals/test_scoring.py` +179; `git show --stat a887bf5` -> `src/paa/evals/runner.py` +8/-1] | `a887bf5`'s message literally matches W1-IMPL-03's deferred NEED ("land the deferred summary.quality wire in the report"); COMMS line 2026-12-06T07:24:40Z said the wire was folded into W2, but it actually landed pre-audit. W1-IMPL-03's digest (status PARTIAL, code_commits: 1abefe2) is the only accurate W1 report [VERIFIED reports/w1-impl/W1-IMPL-03-T-003.md:3,5] |
| **T-004** (doctor network row + named limitations) | **LANDED in `bcc030c`** | bcc030c (stat: `src/paa/sandbox/base.py` +47, `docker/dryrun/subprocess/wsl_backend.py` +11/+13/+8/+10, `src/paa/cli/main.py` ±60, `tests/sandbox/*` +100) | network tri-state `_network_posture` [VERIFIED src/paa/sandbox/base.py:863-901], row appended [VERIFIED src/paa/sandbox/base.py:945]; P0.6 named-limitation rows (ast scanner / mcp proxy / signing key / sandbox adapter) [VERIFIED src/paa/cli/main.py:598-634]. Plan-C line citations (base.py:866-901,945; cli/main.py:598-634) hold at HEAD within ±3 lines |
| **T-005, T-006, T-007, T-008, T-009, T-010, T-011, T-012, T-013** | **NOT-LANDED** | — | [RAN existence probes -> ABSENT: `src/paa/ledger/profiles.py`, `src/paa/report/`, `src/paa/review/`, `.github/actions/`, `docs/modules/eval.md`; `.github/workflows/` contains only `ci.yml` + `deploy.yml`] — Waves 2–5 were indeed never dispatched; plan claim VERIFIED |

### 1.3 The "ledger and reports never updated" claim — CONFIRMED, with the exact stale entries T-000 must fix

- `W1-IMPL-01-T-001.md` digest still says `status: IN-PROGRESS`, `code_commits: <pending>`, `files_changed: 0 (<pending>)`, `tests: added 0 … scoped run: NOT-RUN(yet)` [VERIFIED reports/w1-impl/W1-IMPL-01-T-001.md:2-6] — while `bcc030c` contains the code, tests and doc it describes.
- `W1-IMPL-02-T-002.md` digest still `status: IN-PROGRESS`, `files_changed: 0`, `tests: added 0 … NOT-RUN(started)` [VERIFIED reports/w1-impl/W1-IMPL-02-T-002.md:2-7]; its §4 even pre-announces exit codes 0/3/4/1/5/6 — which DID land — but its claimed hostile tests did NOT (§2.5).
- `W1-IMPL-04-T-004.md` digest still `status: IN-PROGRESS`, `files_changed: 0 (<pending>)` [VERIFIED reports/w1-impl/W1-IMPL-04-T-004.md:2-4] — same story as 01.
- `W1-IMPL-03-T-003.md` is `status: PARTIAL` and names its commit — but its `deferred_dependencies` (the runner wire) has since landed via `a887bf5`; its one out-of-scope finding (`no docs/modules/eval.md`) is still true (§4).
- `01-work-ledger.md`: Wave 1 section lists the four tasks with no status/commit pointers [VERIFIED 01-work-ledger.md:53-56]; "Deep dives" table all dashes [:69-75]; Wave 0 section still says "Baseline: … pytest baseline pending (full suite running)" [:51].
- `00-mission.md` baseline block still pins `BASE_SHA 474d457… (main)` + branch `ops/20261204-evidence-runtime` + the 10-failure pre-existing baseline [VERIFIED 00-mission.md:44-60] — all three are stale for the resume (current base `d1772bd`/`574ed36`, branch `evrt/w1r-reconcile-harden`, baseline per the close-out session 6,532 passed / 0 failed — that last number I could NOT re-verify myself; the background full run will supply the fresh figure [UNKNOWN]).

### 1.4 Contract-touching commits the plan does NOT mention (re-verified because they change what T-002R pins)

The audit campaign modified the very surfaces T-002R targets, so residuals were re-derived from HEAD code, not from bcc030c-era code:
- attest surface: `9c30f92`, `223b73b`, `64ddae1` (verify probes), `be7697c` (cli refusal boundaries/redaction), `267245d`, `e642dc0`, `28b8cd3` [RAN `git log --oneline 474d457..d1772bd -- src/paa/attest src/paa/cli/attest.py docs/interfaces/attested-bundle-spec.md` -> 8 commits incl. bcc030c].
- recorder surface: `1b9d815`, `59c26db`, `64ddae1` (proxy journal caps), `d93dd9b` (frame-too-large), `607758d` (abort-path sandbox close), `720d30d` (oversized tail = the F-19-05 wedge fix) [RAN `git log --oneline 474d457..d1772bd -- src/paa/recorder docs/interfaces/record-format.md` -> 7 commits].
- `docs/interfaces/attested-bundle-spec.md`: **zero** commits in the range — the exit-code table gap predates the campaign and was never closed (§2.3).

### 1.5 bcc030c hygiene (context for T-000's narrative)

`bcc030c` also committed non-work artifacts: `$HOME/.paa-s1/attest/…/manifest.json` + 4 `.bin` blobs, `.opencode-gate/{baseline.txt,pytest-baseline.txt,…}` + staged fix snapshots (`w1-impl-01/proxy.py.fixed`, `record.py.fixed`), `.opencode/` skills, `docs/Audit/*` (the audit's own registers), `PR-BODY-W7C.md` [VERIFIED via `git show --stat bcc030c`]. The accidental `$HOME` tree was removed by the follow-up `3804f0f` ("remove literal $HOME runtime-artifact directory committed by mistake"). `.opencode-gate/w1-impl-01/*.fixed` files are the pre-checkpoint working copies of T-001's code — corroborating that W1-IMPL-01's implementation existed before the checkpoint even though its report says "0 files changed".

---

## 2. T-002R — residual-by-residual re-verification at HEAD

### 2.1 Residual "exits 4/5/6 untested" — **CONFIRMED STILL REAL (attest door); record door has no §6.3 contract at all**

- The contract exists: `EXIT_BY_STATE = {VERIFIED:0, VERIFIED_WITH_WARNINGS:3, POLICY_REJECTED:4, INVALID:1, INCOMPLETE:5, UNKNOWN_OUTCOME:6}` [VERIFIED src/paa/cli/attest.py:52-59]; the verify command applies it [VERIFIED src/paa/cli/attest.py:451-453 `exit_code = EXIT_BY_STATE.get(result.state, 1)`]. `_derive_state` produces all six states [VERIFIED src/paa/attest/verify.py:451-505; state constants :159-162].
- **Door identification (brief asked for "the actual doors"):**
  1. `paa verify <bundle>` — the §6.3 door. Registered as a top-level verb, NOT `paa attest verify`: `app.command(name="verify")(verify_command)` [VERIFIED src/paa/cli/main.py:1428], alongside `app.add_typer(attest_app, name="attest")` [:1427] for the producer group `attest build|pr`; main.py's own comment says the reviewer door is "a verb a reviewer types on a clean machine, not a subcommand of the producer's attest group" [VERIFIED src/paa/cli/main.py:1424-1427]. The plan/brief's "`paa attest verify`" is a misnomer — tests invoke `runner.invoke(app, ["verify", str(bundle_dir)])` [VERIFIED tests/attest/test_cli.py:126].
  2. `paa record verify <run_dir>` — the record door [VERIFIED src/paa/cli/record.py:267-271 registration, :278 verdict, :340-341 exit]. It exits **0 / 1 / 2 only** (0 verdict.ok, 1 judged-and-failed, 2 unreadable, per the in-code rationale at :286-287). It has **no state field and no EXIT_BY_STATE** — `verify_record` returns a boolean-doors `RecordVerdict` [VERIFIED src/paa/recorder/record.py:437-466], not a §6.3 state. **Consequence for T-002R:** "pin exits 4/5/6 on BOTH CLI doors" is not implementable as stated — the record door would need a contract decision (project §6.3 states onto 0/1/2? add 4/5/6?) before tests can be written. Flagged as a cross-domain question for ORCH/W0R-INV-cli; not silently assumed.
- **Coverage today** [RAN `rg -n "exit_code" tests/attest/` -> 37 assertions; values asserted: 0, 1, 2, 3 only]:
  - exit 3 (VERIFIED_WITH_WARNINGS): pinned at tests/attest/test_cli.py:127,137,151,193,223 (T1-only and asserted-only paths).
  - exit 1 (INVALID): pinned at :178 (flipped byte), :200 (`--workspace` checkout drift), :294-395 (hostile inputs).
  - exit 2 (usage/refusals): pinned at :239-282, :508-625.
  - exit 0: pinned at :79,105,217,410,425,448,482.
  - **exit 4 / 5 / 6: ZERO assertions anywhere in tests/attest** [RAN `rg -n "== 4|== 5|== 6" tests/attest/` -> no exit-code matches; `rg "POLICY_REJECTED|UNKNOWN_OUTCOME|INCOMPLETE" tests/` -> **0 matches**]. Gap REAL.
- **Fixture reachability (differs per state — matters for the implementer):**
  - **Exit 4 (POLICY_REJECTED):** reachable with a one-knob honest build — `_derive_state` grades `POLICY_REJECTED` when any approval entry has `decision == "rejected"` [VERIFIED src/paa/attest/verify.py:476-477]; `Approval(approver_kind=…, decision="rejected")` is in the closed vocabulary the producer accepts [VERIFIED src/paa/attest/bundle.py:74-90 `_parse_approval` + `APPROVAL_DECISIONS`; the `built` fixture at tests/attest/test_verify.py:91-110 already passes an `Approval`]. Reuse `built`-style fixture + `runner.invoke(app, ["verify", …])` → assert exit 4.
  - **Exit 6 (UNKNOWN_OUTCOME):** reachable honestly — `_derive_state` grades UNKNOWN_OUTCOME when an embedded observe bundle's `classification.state ∈ {signalled, timed_out, resource_killed}` AND `workspace_changed is True` [VERIFIED src/paa/attest/verify.py:481-497]. The existing helper `_fake_observe_bundle(ws, run_id)` constructs an `ObserveBundle` with an arbitrary `classification` dict [VERIFIED tests/attest/test_verify.py:77-88] — parameterize it to `{"state": "signalled", "workspace_changed": True}` and feed it through `build_bundle(test_bundles=[…])` exactly as `built` does. These are realistic states the real observer emits (`classify_outcome`, src/paa/observe/observer.py).
  - **Exit 5 (INCOMPLETE):** **currently UNREACHABLE from any honest producer** — the single `_derive_state` trigger is `diff.manifest.truncated is True` [VERIFIED src/paa/attest/verify.py:498-502], and the only producer hardcodes `"truncated": False` [VERIFIED src/paa/attest/bundle.py:835]. A test would have to hand-craft a signed bundle (mutate the diff section blob + re-index + re-sign with the test's own key) — heavy, and it pins a state that today is defensive-only. **Recommendation:** either (a) pin exit 5 via a crafted-signed fixture, or (b) treat "no producer can emit INCOMPLETE" as the finding and pin the *defensive* path at the `_derive_state` unit level. This is a genuine design note for T-002R, discovered by this investigation; see §6 out-of-scope findings.
  - **Consistency-failure fixture (for `test_a_drifted_head_fails_the_consistency_check`):** the honest way is a two-workspace build — `build_bundle(workspace=ws2, test_bundles=[observe-bundle-built-in-ws1])` puts a `git.head_after`/`workspace`/`manifest.after_count` from ws1 next to a diff section attesting ws2, driving `_consistency_check`'s drift branches [VERIFIED src/paa/attest/verify.py:420-434]. All helpers exist: `git_ws` fixture pattern (test_verify.py:63-74 / test_cli.py:53-66), `_fake_observe_bundle`, `build_bundle`, `_check(result, "consistency")` helper [VERIFIED tests/attest/test_verify.py:131-132]. Note the post-build mutation route does NOT work cleanly: evidence blobs are chain-hashed + index-signed, so byte-flipping an observe blob fails the *blobs* door before consistency can grade it (that's what the existing tamper matrix does) — the two-workspace build is the clean fixture.

### 2.2 Residual "`_consistency_check` failure path untested" — **CONFIRMED STILL REAL**

- The door: `_consistency_check(bundle_dir, parsed_sections, evidence_rows)` cross-checks every embedded `paa-observe-bundle/1` evidence blob's workspace / `git.head_after` / `manifest.after_count` against the diff section's `workspace` / `git.head` / `manifest.count` [VERIFIED src/paa/attest/verify.py:347-448]; failure branches: unreadable blob (:394-398), non-UTF-8 JSON (:399-403), lying row (`not a paa-observe-bundle/1 blob as its row claims`, :404-411), workspace drift (:421-422), head drift (:423-426), count drift (:427-432); non-observe kinds (recorder `paa-record/1` flight records) are skipped by signed kind BEFORE parsing (:386-393 — the `28b8cd3` fix).
- What IS pinned: the check name in the happy-path check list [VERIFIED tests/attest/test_verify.py:153, tests/attest/test_cli.py:155]; the flight-record skip on the happy path (`test_extra_evidence_with_a_run_id_builds_a_self_verifying_bundle` asserts `verify_bundle(...).ok` with a `paa-record/1` row present) [VERIFIED tests/attest/test_bundle.py:501-521].
- What is NOT: [RAN `rg -n "evidence.bundle|head_after|workspace_changed|signalled|timed_out|resource_killed|truncated|row claims" tests/attest/` -> only build-side matches (test_bundle.py:217,452-491) and zero verify-side failure matches]. **No test drives any `_consistency_check` failure branch.** Gap REAL. (The similarly-named `--workspace` checkout-drift test at test_cli.py:181-201 exercises the *manifest walk* door, a different code path — easy to mistake for coverage.)

### 2.3 Residual "`attested-bundle-spec.md` lacks the exit-code table the code cites" — **CONFIRMED STILL REAL (a false doc promise, machine-checked by the conventions suite)**

- The code cites the doc: `EXIT_BY_STATE`'s comment block says "The stable exit-code contract (P0.3) … the numbers are distinct and never reused, and they are **documented in docs/interfaces/attested-bundle-spec.md**" [VERIFIED src/paa/cli/attest.py:45-51 — the plan's :46-47 pointer is exact].
- The doc does not carry it: [RAN `rg -n "exit|EXIT" docs/interfaces/attested-bundle-spec.md` -> 3 matches: :97 and :98 are the command-row `exit_code` field descriptions; :187 is `attest pr`'s "refuses with exit 2". **No exit-code table.**] File is 238 lines; zero commits touched it in 474d457..d1772bd.
- AGENTS.md:488-490 makes path/pointer promises machine-enforced ("A `path:line` in the documentation is a promise"; `tests/conventions/test_docs_references.py` extracts every `path:line` reference); a prose promise of a table that does not exist is precisely the class of drift the repo says it will not carry. The fix is additive documentation (the six numbers from cli/attest.py:52-59 + the door semantics), inside a hotspot file (00-mission.md:70-71: versioned contract, ADR + version-bump discipline) — since this is documentation of *already-shipped* verifier output (not a bundle-format change), no `paa-attest-bundle/1` bump is implied; still, the implementer must follow the hotspot's discipline.

### 2.4 Residual "`verify_record` never recomputes the digest [record.py:759-837]" — **CONFIRMED STILL REAL (both the code gap and the test gap)**

- [VERIFIED src/paa/recorder/record.py:759-837] `verify_record` checks: summary readable (schema), event scan (chain/seq/torn classification, :785-804), summary `chain_root` == last event digest + event count (:806-823), `phase` crash marker. **No reference to `policy_digest` in the verification path.** The plan's line pointer is exact.
- The producer side is fully landed and tested: `policy_digest()` helper [VERIFIED record.py:145], stamping [VERIFIED record.py:602-603, :743], four producer tests [VERIFIED tests/recorder/test_record.py:107-163 `TestThePolicyDigest`], and the record-format doc promises the reviewer "recomputes and compares, never trusts" [VERIFIED docs/interfaces/record-format.md:93-98: "`sha256(canonical_json(summary.policy)) == summary.policy_digest`"]. **The doc promise is exactly the test T-002R names (`test_the_verifier_recomputes_the_policy_digest`) — currently nothing in the verifier honors it.** A tampered `policy_config` event IS caught today, but only as a generic chain break (test_record.py:153-163), not as a digest-identity check, and a *coherently re-chained* record with a policy swapped before stamping would pass both doors — that is the hole the recompute closes. Small additive change to `verify_record` + the plan-H test; house fixture `_create(tmp_path)` [VERIFIED tests/recorder/test_record.py:34-43] is the base.

### 2.5 Plan-H test names for T-002R — all six MISSING; hostile-class inventory

[RAN `rg -n "test_a_policy_rejected_bundle_exits_four|test_an_incomplete_bundle_exits_five|test_an_unknown_outcome_bundle_exits_six|test_a_drifted_head_fails_the_consistency_check|test_the_verifier_recomputes_the_policy_digest" tests/` -> **0 hits** (plan doc + brief only).]

| Plan-H name / class | Status | Evidence + fixture sketch (existing helpers a new test reuses) |
|---|---|---|
| `test_a_policy_rejected_bundle_exits_four` | **MISSING** | §2.1 exit-4 fixture: `built` fixture pattern (tests/attest/test_verify.py:91-110) with `Approval(…, decision="rejected")`; assert via `runner.invoke(app, ["verify", …])` (CLI door, matching the exit-code assertions' style at test_cli.py:126-128) |
| `test_an_incomplete_bundle_exits_five` | **MISSING** | Needs a crafted signed bundle — no honest producer emits `truncated: true` (bundle.py:835). Either re-sign a mutated diff section with the test's key (imports `load_or_generate_key` + signing internals), or pin the `_derive_state` INCOMPLETE branch at unit level [VERIFIED verify.py:498-502] and record the unreachable-through-producer fact in the test docstring. ORCH should pick (§6) |
| `test_an_unknown_outcome_bundle_exits_six` | **MISSING** | Parameterize `_fake_observe_bundle` (test_verify.py:77-88) → `classification={"state": "signalled", "workspace_changed": True}`; build via `build_bundle(test_bundles=[…])` as `built` does; assert exit 6 |
| `test_a_drifted_head_fails_the_consistency_check` | **MISSING** | Two-workspace build (§2.1): `git_ws` fixture shape ×2 (different commits), observe bundle from ws1 into `build_bundle(workspace=ws2, …)`; assert `_check(result, "consistency").ok is False` and head-drift prose [VERIFIED verify.py:423-426] |
| hostile: path-traversal (hex-name regex bypass attempt) | **MISSING** (mechanism present: `_read_blob` refuses non-hex64 digests [VERIFIED verify.py:265-266 `_HEX64_RE.fullmatch`], blob path built only from digest chars [:268]) | Precedent for asserting one door's failure despite a manifest tamper breaking others: `TestSignedBlobIndex` style [VERIFIED test_verify.py:257-289] — write an evidence row with `sha256: "../../etc/passwd"` (or `A"*64`), `_write_manifest` [VERIFIED test_verify.py:135-138], assert `result.ok is False` and the "malformed content digest" detail surfaces rather than a crash/leak |
| hostile: symlink | **MISSING** (mechanism bounded-but-unpinned: `candidate.is_file()` follows symlinks [VERIFIED verify.py:269]; a symlinked blob is read then hash-checked, so a symlink pointing elsewhere fails the hash door) | Build `built`, replace one blob file with a symlink to attacker bytes → assert blobs-door hash failure; then a symlink pointing at the original bytes → assert verify still green (pins the hash-bound behaviour, not the link itself). `_blob_path` helper [VERIFIED test_verify.py:113-114] |
| hostile: duplicate field | **MISSING** | Two readings: (a) duplicate JSON *key* in manifest bytes — spec P0.3:240's "duplicate field"; fixture: raw-write manifest.json bytes with a duplicated key (python `json.loads` silently keeps the last) and assert a structured refusal, not a crash (precedent `TestHostileManifestShapes` [VERIFIED test_verify.py:401-561]); (b) byte-identical duplicate *blob index entry* — mechanism detects it [VERIFIED verify.py:626-629 "duplicate blob index entry"] but no test pins it (the existing `test_an_extra_index_entry_fails` uses a distinct role [VERIFIED test_verify.py:275-289]). Recommend pinning both readings in one hostile class pair |
| hostile: oversized-payload | **PARTIALLY covered** | Decompression-bomb bound IS pinned [VERIFIED test_verify.py:536-543, monkeypatches `verify_module.MAX_BLOB_BYTES = 1024`; bounds enforced at verify.py:275-276, :281-282, :291-292]. Missing: an oversized *evidence* blob riding the consistency door (the plan-H class in T-002R context) — same monkeypatch pattern + a fat evidence blob → assert the size-bound refusal names the bound on the consistency/evidence path |
| `test_the_verifier_recomputes_the_policy_digest` | **MISSING (and the code does not do it yet)** | Record door: `_create(tmp_path)` helper [VERIFIED tests/recorder/test_record.py:34-43] + `RunRecord.append("policy_config", …)`/`finalise`; the tamper model is `test_a_tampered_policy_breaks_the_recompute`'s mutation pattern [VERIFIED test_record.py:153-163] — but the new test must assert the *verifier* (not the producer) flags a digest/policy mismatch, which requires the small `verify_record` change first (§2.4). Fails before the fix either way |

**Hostile-class ledger against spec P0.3:240** (malformed archive, oversized payload, decompression bomb, path traversal, symlink, duplicate field, invalid UTF-8, algorithm confusion): malformed ✅ (test_verify.py:402), oversized ✅/:536, bomb ✅/:536, invalid UTF-8 ✅/:410, algorithm confusion ✅/:326-374, deep nesting/huge-int/surrogate ✅/:425-483. **Missing: path traversal, symlink, duplicate field** (+ the oversized-evidence variant). The stale W0 report said "2 of 8 not covered"; at HEAD it is **3 of 8 (+1 variant)** — the audit campaign closed none of them, and W1-IMPL-02's report claims ("path-traversal + symlink tests present and green") are contradicted by the tree.

---

## 3. T-000 supporting facts (for the ledger rewrite)

1. Baseline counts at HEAD for the campaign's own keystone suites: [RAN `/home/z/.venv/bin/python -m pytest tests/attest tests/recorder -q -p no:cacheprovider --junit-xml=/tmp/w0r-capture-scoped.xml` -> **tests=172, failures=0, errors=0, skipped=0, exit code 0**, ~18s]. Interpreter note: the repo's `.venv/` is a bare bootstrap (no pytest installed — [RAN `ls .venv/bin` -> no pytest]); the environment's working interpreter is `/home/z/.venv/bin/python` (pytest 9.0.2) with `paa` installed editable against THIS repo (`import paa -> …/Personal_AI_Automations_OS/src/paa/__init__.py` [RAN]). `-p no:cacheprovider` was added to avoid cache contention with the background full run (which uses the same flag, observed via `ps`). 0 skipped also means `paa[attest]` (cryptography) is installed, so the attest suite is fully exercised, not skip-green.
2. `docs/modules/eval.md` does **not exist** [RAN existence check -> ABSENT]. This confirms BOTH W1-IMPL-03's out-of-scope finding and plan-F's row (new file, T-002R/T-006). It belongs to the docssite corpus (in-scope for the citation lock) — the implementer should follow docs/modules/* sibling conventions.
3. Branch for the resume: `evrt/w1r-reconcile-harden` (not `ops/20261204-evidence-runtime` as STANDING-ORDERS.md:11 and mission say — the orchestrator's W0R WAVE-START line in COMMS already names the new branch; the mission's baseline block is stale on this too).
4. Per-suite shape for T-002R bookkeeping (counts derived from test functions, not runs): tests/attest = 99 test functions (test_verify 40 [RAN `rg -c "def test"` -> 40], test_cli 26, test_bundle 33); tests/recorder = 73. Sum 172 = the junit `tests=172` ✓ (no parametrization in either suite).

---

## 4. Corrections to the stale W0 baseline (entry-by-entry, for the implementer's citation hygiene)

| Stale W0-INV-capture claim (at 474d457) | Status at 574ed36 |
|---|---|
| P0.1 partial (a): "no standalone policy digest" | **FIXED** (T-001): `policy_digest` helper+stamps [VERIFIED record.py:145,602-603,743] |
| P0.1 partial (b): "JSON-RPC id dropped at dispatch; no call_id" | **FIXED** (T-001): `call_id` stamped on both call and result/denial [VERIFIED proxy.py:398-459] |
| P0.3 partial (a): "only exit 0/1/2; no POLICY_REJECTED state; warnings exit 0" | **FIXED as code** (T-002): six-state map + non-zero 3 for warnings [VERIFIED cli/attest.py:52-59,451-453]; **residual**: exits 4/5/6 + doc table untested/absent (§2.1, §2.3) |
| P0.3 partial (b): "no test→diff consistency cross-check" | **FIXED as code** (T-002): `_consistency_check` [VERIFIED verify.py:347-448]; **residual**: failure path untested (§2.2) |
| P0.3 hostile: "path traversal and symlink not covered; 2 of 8 missing" | **STILL MISSING, and wider**: traversal/symlink/duplicate-field all unpinned (§2.5) |
| Out-of-plan: F-19-03 "verify_record ok ignores problems" | **FIXED by audit**: `RecordVerdict.ok` requires every door AND finalised [VERIFIED record.py:457-466] |
| Out-of-plan: F-19-05 "1 MiB wedge" | **FIXED by audit** (`720d30d`): oversized complete tail is a chain link [VERIFIED record.py:390-406 docstring; test_record.py:308 `test_an_oversized_but_complete_tail_is_not_a_torn_write`] |
| Out-of-plan: F-19-08 "argv redaction" | **Addressed in proxy error paths** [VERIFIED proxy.py:82,317,325 `redact(…)`] — full-claim status not audited by me (out of my residual list) [UNKNOWN beyond these lines] |
| Out-of-plan: F-17-07 "`record run --env` lacks the reserved-key refusal `observe` has" | **STILL LIVE**: observe refuses reserved child keys [VERIFIED src/paa/cli/observe.py:189]; record's `--env` loop only checks KEY=VAL shape [VERIFIED src/paa/cli/record.py:139-148] |

---

## 5. Out-of-plan discoveries (not auto-added to scope; flagged for ORCH)

1. **Plan commit-count error:** "78 commits of fixes" (plan A/C) vs verified 98 across PRs #8–#11 (§1.1). T-000's rewrite should quote the verified numbers, not the plan's.
2. **INCOMPLETE (exit 5) is dead-state today:** the only trigger is `diff.manifest.truncated is True` [VERIFIED verify.py:498-502] and the only producer hardcodes `False` [VERIFIED bundle.py:835]. Either a producer needs a real truncation path (out of T-002R scope) or the test must craft a signed bundle / pin the unit branch. An ORCH decision is needed because "pin exit 5" is otherwise unimplementable as an honest-fixture test.
3. **`paa record verify` has no §6.3 contract** (0/1/2 only, §2.1). The plan's "exit codes 4/5/6 (both CLI doors)" cannot be satisfied without either (a) projecting §6.3 onto the record door (a contract change on a shipped surface — belongs with T-008's report-state work, not silently inside T-002R), or (b) re-scoping T-002R's exit tests to the `paa verify` door. Cross-domain: W0R-INV-cli.
4. **W1-IMPL-02's report claims tests that do not exist** (path-traversal + symlink "present and green") — T-000's reconciliation should mark those acceptance lines FALSE so the next reader does not inherit them as true.
5. **`docs/interfaces/attested-bundle-spec.md` had zero commits in the campaign** while `cli/attest.py` grew the doc-citing comment — the false promise was introduced by the (unreported) W1 landing and survived the whole audit campaign unnoticed; worth a conventions-suite-level note (the citation lock checks path:line pointers, not prose promises).

## 6. Assumptions and unknowns

- [ASSUMED] The background full-suite run will supply the fresh repo-wide baseline (the plan's 6,532/0 at d1772bd is a close-out-session claim I did not re-run, per orders).
- [ASSUMED] Exit-code *numbers* (0/3/4/1/5/6) are final: they are shipped, tested for 0/1/2/3, and cited by the code comment; T-002R pins, not renumbers.
- [UNKNOWN] Whether F-19-08 redaction is complete beyond the three proxy lines I checked (outside my residual list).
- [UNKNOWN] Whether any consumer outside `cli/attest.py` reads `result.state` today: [RAN `rg -l "state" src/paa/evals/` not exhaustive] — evals consume `.ok` per the stale W0 report; a full consumer census is W0R-INV-cli's domain.
- [NOT-RUN] Any test beyond the one scoped command; no container, no network.

## 7. Long-run test answers (standing order 8, for the T-002R implementer)

- **Source:** every new test is deterministic — states are pure functions of checks+warnings+evidence (verify.py:451-505); the digest is a pure function of canonical JSON (record.py:145).
- **Load:** verify is single-shot per bundle; the two-writer join test already covers recorder concurrency (test_proxy.py:460).
- **Hostile:** the three missing classes (traversal/symlink/duplicate) + oversized-evidence variant complete the spec's P0.3:240 list; all fixtures reuse `built`/`git_ws`/`_fake_observe_bundle`/`_write_manifest`/`_blob_path`/`_check` and the `TestSignedBlobIndex` assert-one-door style.
- **Operability:** exit codes are already the CI surface (`paa verify` non-zero ⇒ CI fails closed); the doc table makes the numbers citable.
- **Reversal:** revert the `_consistency_check` drift branches → drifted-head test fails; revert the digest recompute → recompute test fails; revert any EXIT_BY_STATE row → the corresponding exit test fails; revert `_HEX64_RE` refusal → traversal test fails.

## 8. Recommended T-002R implementation shape (hand-off; no code written by this agent)

1. Tests first (house style, must fail pre-fix): `test_a_policy_rejected_bundle_exits_four`, `test_an_unknown_outcome_bundle_exits_six` (cheap honest fixtures), `test_a_drifted_head_fails_the_consistency_check` (two-workspace build), traversal/symlink/duplicate-field/oversized-evidence hostiles, `test_the_verifier_recomputes_the_policy_digest` (record door; requires the small `verify_record` change — the only source change in T-002R's write-set).
2. Exit 5: take the ORCH decision (§5.2) before writing `test_an_incomplete_bundle_exits_five`.
3. Record-door §6.3: take the ORCH decision (§5.3) or explicitly descope "both doors" to the `paa verify` door in the brief.
4. Docs: add the exit-code table to `docs/interfaces/attested-bundle-spec.md` (hotspot discipline; additive; no format bump); create `docs/modules/eval.md`.
5. Ledger: T-000 applies §1.3's stale-entry list + §1.1's verified commit numbers + §4's corrections.
