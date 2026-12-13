<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-05 (completed by W1-IMPL-05R) | task: T-002R | status: DONE
code_commits: fa173e3 (recorder digest fix + test) | a99b011 (attest pinning tests + spec exit-code table) | 4fafd34 (eval.md module doc) | report_commit: the docs-only commit that lands this file (sha on the COMMS DONE line and in git log — a file cannot carry its own sha)
files_changed: 6 (src/paa/recorder/record.py; tests/attest/test_report_states.py; tests/attest/test_hostile_classes.py; tests/recorder/test_verifier_policy_digest.py; docs/interfaces/attested-bundle-spec.md; docs/modules/eval.md)
contracts_changed: none (test-pinning + additive doc; verify_record gains the digest-recompute its own format doc already promises — refusal paths are strictly additive, honest records unaffected by construction)
tests: added 25 (8 recorder digest + 7 report states + 10 hostile incl. parametrized), changed 0; scoped run: pass (tests/recorder 78 passed; tests/attest 119 passed; tests/docssite 65 passed; new files ×2 runs 25 passed both; ruff src+tests clean; mypy src clean)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 2 (INCOMPLETE is defensive-only today — no honest producer can emit exit 5; may warrant a spec-doc note, outside this task's "exit-code table only" scope. Environment finding, pre-existing: click 8.1.8 CliRunner mix_stderr breaks Result.stderr — W0R-INV-cli already reported it, untouched.)
temporary_mitigation: no
deep_issue_flag: no
least_confident_about: the A-007 INCOMPLETE seam fixture (test_an_incomplete_bundle_exits_five) is the one test whose producer side is not a shipped code path — it re-signs a corrected diff section with the builder's own helpers; the construction is documented in-line and in §4, and the verifier/CLI under test are unmocked, but a reviewer should re-derive it independently (§15)
confidence: high (every claim carries [VERIFIED]/[RAN] evidence; fail-before proven against the pre-fix tree at 6bb746b via a temp worktree; no defects found in the inherited work; nothing fixed beyond a defect I found and corrected in W1-IMPL-05's own first drift fixture — recorded in §3.1 by the original agent)
last_comms_line_read: 2026-12-13T16:40:00Z (COMMS.md read in full at recovery start; W1-IMPL-05's START line at 14:51:12Z is the last W1 entry)
<!-- ORCH-DIGEST:END -->

# Implementation report — W1-IMPL-05 — T-002R pin the attest/record contracts (wave 1R)

**Run:** 20261204-evidence-runtime · **Wave:** 1R · **Agent:** W1-IMPL-05 (sole implementer)
**Branch:** `evrt/w1r-reconcile-harden` [RAN `git branch --show-current` -> `evrt/w1r-reconcile-harden`; verified again before every commit]
**Base:** `6bb746b` (T-000 reconciliation docs commit; code identical to `574ed36` per W0R-INV-capture §0)

## 1. Task and acceptance criteria (restated)

T-002R: pin the untested parts of the ALREADY-SHIPPED attest/record contracts:

1. Exit-code tests 4/5/6 through the real `paa verify` door (`EXIT_BY_STATE`, `src/paa/cli/attest.py:52-59`), per ORCH DECISION A-006 (§6.3 contract lives on the attest door only; the record door keeps its 0/1/2 contract).
2. `test_a_drifted_head_fails_the_consistency_check` — `_consistency_check` failure path (`src/paa/attest/verify.py:347-448`).
3. Hostile classes: path-traversal (hex-name regex bypass attempt), symlink escape, duplicate-field, oversized-evidence-payload — hostile input REJECTED/contained, not swallowed.
4. `test_the_verifier_recomputes_the_policy_digest` — FAIL-BEFORE against current `verify_record`, then a surgical change to `verify_record` (recompute `policy_digest` from the recorded policy's canonical JSON; never execute content) makes it PASS.
5. `docs/interfaces/attested-bundle-spec.md` gains the exit-code table the code cites (additive only, no schema bump, pre-existing citations stay true).
6. `docs/modules/eval.md` created (adapters, tasks, scoring incl. the two named-blocker metrics, runner, `paa eval` door); `pytest tests/docssite -q` passes scoped.
7. House style: newspaper-headline test names, module docstring stating the pinned contract, `tmp_path` + monkeypatched `PAA_HOME`, `pytest.importorskip`/`requires_attest` where signing is involved.
8. ORCH DECISION A-007: INCOMPLETE (exit 5) — first attempt an honest signed fixture; if genuinely unreachable from honest producers, pin at the closest honest seam through the public `verify_bundle`/CLI layer and document why.

Scoped gates only (brief §7): `tests/attest`, `tests/recorder`, `tests/docssite`, ruff+mypy on my files, determinism ×2. Full suite is orchestrator-only (it is running in the background against this tree — not touched).

## 2. Verification that the problem exists

Re-verified the W0R-INV-capture claims myself at `6bb746b` before writing any test:

- [RAN `rg -n "== 4|== 5|== 6" tests/attest/` -> no exit-code matches for 4/5/6; the only asserted values in tests/attest are 0/1/2/3] — exits 4/5/6 untested. CONFIRMED.
- [RAN `rg -n "test_a_policy_rejected_bundle_exits_four|test_an_incomplete_bundle_exits_five|test_an_unknown_outcome_bundle_exits_six|test_a_drifted_head_fails_the_consistency_check|test_the_verifier_recomputes_the_policy_digest" tests/` -> 0 hits] — all six plan-H names missing. CONFIRMED.
- [RAN `rg -i "traversal|symlink|duplicate" tests/attest/` -> 0 matches] — hostile classes untested. CONFIRMED.
- [VERIFIED src/paa/recorder/record.py:759-837] — `verify_record` has no `policy_digest` reference; the format doc promises the recompute at `docs/interfaces/record-format.md:93-98`. CONFIRMED.
- [RAN `rg -n "exit|EXIT" docs/interfaces/attested-bundle-spec.md` -> 3 matches (:97,:98 command-row field, :187 `attest pr` exit 2); no exit-code table]. CONFIRMED.
- [RAN `test -e docs/modules/eval.md` -> ABSENT]. CONFIRMED.

*(This report is appended as work proceeds; sections below are filled in order.)*

## 3. Work log — in progress

### 3.1 Exit-code contract tests (exits 4/5/6) + consistency door — WRITTEN, PASSING

New file `tests/attest/test_report_states.py` (7 tests). Module docstring states the pinned contract (§6.3 states on the `paa verify` door; A-006: the record door keeps 0/1/2, untouched).

**Exit 6 (UNKNOWN_OUTCOME) is produced by a fully honest producer path** — no fixture faking on the producer side: a real `paa observe` run whose child writes `side-effect.txt` and then kills itself with SIGTERM leaves classification `{"state": "signalled", "workspace_changed": true}` [VERIFIED src/paa/observe/observer.py:81-108,175 CrashClass.SIGNALLED="signalled", CrashClassification.workspace_changed] — exactly the tuple `_derive_state` reads [VERIFIED src/paa/attest/verify.py:491-497]. The observe door exits 1 (the child's fate) and still writes the bundle [VERIFIED src/paa/cli/observe.py:223-224].

**Exit 5 (INCOMPLETE) — ORCH DECISION A-007 honest-seam investigation:**
- First attempt (honest signed fixture from a real producer): **no honest construction exists.** The derivation's only INCOMPLETE trigger is `diff.manifest.truncated is True` [VERIFIED src/paa/attest/verify.py:498-502], and the shipped builder hardcodes `"truncated": False` in the diff manifest [VERIFIED src/paa/attest/bundle.py:835] with no build parameter that can change it (the `snapshot_manifest` result does not even carry a truncation field — the flag is a builder literal). Verified no alternative trigger: a missing/absent diff section yields an empty mapping (`.get("manifest")` -> `{}`), and the chain door refuses reordered/renamed sections anyway.
- Therefore, per A-007's fallback, the state derivation AND the state→exit mapping are pinned at the closest honest seam: an honestly-built bundle (`paa observe` fake test run + `paa attest build` through the real doors) whose diff section is *corrected to the truncated shape a real producer with a truncation path would have signed*, then re-signed **with the producer's own key** through the builder's own helpers (`chain_steps`, `sign_attestation`, `canonical_json` — chain re-walked, blob index entry re-pointed, `signed_over` recomputed). The verifier and the CLI mapping run **unmocked** on the resulting self-consistent signed bundle; the test first asserts the same bundle grades VERIFIED_WITH_WARNINGS before the correction (so the seam is the only delta). The manipulation is the same class the existing house fixture `test_a_forged_resignation_is_intact_but_untrusted` (tests/attest/test_verify.py:651-702) performs for the integrity-vs-origin pin — re-signing a manifest with a test-owned key is established house style.
- This finding is deliverable evidence: INCOMPLETE is a defensive-only state today (see §Out-of-scope findings — may warrant a spec-doc note; the spec doc edit is outside the "exit-code table only" scope for this file, so it is reported, not done).

**Consistency door (two-workspace build):** ws1 witnesses the fake test run; ws2 (own git history, different file count) is attested — one honest build exercises all three drift branches at once (workspace path, git head, file count). The named test asserts the head-drift prose [VERIFIED verify.py:423-426] and `state == "INVALID"`; siblings pin the workspace-drift and count-drift prose; a fourth pins INVALID = exit 1 through the CLI.

**Evidence:**
- [RAN `.venv/bin/python -m ruff check tests/attest/test_report_states.py` -> "All checks passed!"]
- [RAN `.venv/bin/python -m pytest tests/attest/test_report_states.py -q -p no:cacheprovider` -> `7 passed in 4.26s`; collected 7 items, all `.`]
- Tests: `test_a_policy_rejected_bundle_exits_four`, `test_an_unknown_outcome_bundle_exits_six`, `test_an_incomplete_bundle_exits_five`, `test_a_drifted_head_fails_the_consistency_check`, `test_a_drifted_workspace_fails_the_consistency_check`, `test_a_drifted_file_count_fails_the_consistency_check`, `test_a_consistency_failure_is_exit_one_through_the_door`.
- These are pinning tests of SHIPPED behavior: they pass against current code by design, and each asserts observable door output (CLI exit code + state headline + check detail), not internals. One real defect was found while writing them: my first `drifted` fixture had equal file counts in both workspaces, so the count-drift branch silently did not fire — the test failed (`assert 'run saw' in detail` -> AssertionError, quoted in §11) and the fixture was corrected to make the branch genuinely reachable. That is the failure mode this door's tests exist to prevent: a drift branch that never fires is a test that passes while pinning nothing.

---

*(Sections 4–17 below were completed by W1-IMPL-05R, the recovery implementer, after W1-IMPL-05's session was cut by the deadline; §1–§3.1 above are W1-IMPL-05's authorship, kept intact. The recovery log at the end describes exactly what was audited, what was fixed, and what was re-verified.)*

## 4. Approach chosen and why

Four pinning surfaces, one code change:

1. **Exits 4/5/6 + consistency through the real door** (`tests/attest/test_report_states.py`): per ORCH DECISION A-006 the §6.3 exit contract lives on `paa verify` only; the record door keeps its 0/1/2 contract and was not touched. Every exit assertion goes through the CLI runner (`runner.invoke(app, ["verify", ...])`), never through the `EXIT_BY_STATE` dict — the contract is the process exit code, not the dictionary. Exit 6 is produced by a fully honest producer path (real `paa observe` run, real SIGTERM death, real classification). Exit 5 uses the A-007 fallback (below). Exit 4 uses a real `paa attest build` with a `rejected` approval token.
2. **INCOMPLETE (exit 5) — ORCH DECISION A-007, honest-seam fallback taken after real investigation.** First attempt was an honest signed fixture from a shipped producer path; **no honest construction exists**: the derivation's only INCOMPLETE trigger is `diff.manifest.truncated is True` [VERIFIED src/paa/attest/verify.py:498-502], and the shipped builder hardcodes `"truncated": False` in the diff manifest [VERIFIED src/paa/attest/bundle.py:835] with no build parameter that can change it (the `snapshot_manifest` result does not even carry a truncation field — the flag is a builder literal). Alternative triggers were ruled out: a missing/absent diff section yields an empty mapping (`.get("manifest")` -> `{}`), and the chain door refuses reordered/renamed sections anyway. So the fixture plays the producer a real truncation path would have been: the honestly-built bundle's diff section is corrected to the truncated shape, re-addressed into the blob store, the chain re-walked (`chain_steps`), and the signed header re-signed **with the producer's own key** via the builder's own helpers (`sign_attestation`, `canonical_json`, `signed_over` recomputed). The test first asserts the uncorrected bundle grades `VERIFIED_WITH_WARNINGS` (so the seam is the only delta), then asserts the verifier and the CLI run unmocked on the resulting self-consistent signed bundle derive `INCOMPLETE` and exit 5. Re-signing a manifest with a test-owned key is established house style (`test_a_forged_resignation_is_intact_but_untrusted`, tests/attest/test_verify.py:651-702). **This finding is deliverable evidence: INCOMPLETE is defensive-only today** (§13).
3. **Hostile classes** (`tests/attest/test_hostile_classes.py`): the four classes the W0R matrix had not pinned, each against the shipped `verify_bundle` door with structured-verdict assertions (the verdict object and check detail, not exception-catching). The `MAX_BLOB_BYTES` monkeypatch in the oversized test is the existing house pattern (tests/attest/test_verify.py:543, the bomb test) — an input bound is narrowed, the unit under test is unmocked.
4. **The policy-digest recompute** (`src/paa/recorder/record.py` + `tests/recorder/test_verifier_policy_digest.py`): the summary is the one part of a record the hash chain does not cover (only events ride the `_ENVELOPE` links [VERIFIED src/paa/recorder/record.py:133-134,168-176]), so `verify_record` now recomputes (a) `policy_digest(summary.policy) == summary.policy_digest` when the summary claims one, and (b) for every `policy_config` event, `policy_digest(data minus policy_digest) == data.policy_digest` when the event carries the stamp — exactly the construction the writer stamps at its append choke point [VERIFIED src/paa/recorder/record.py:602-603: `data = {**data, "policy_digest": policy_digest(data)}` — digest over the payload *without* the key; the verifier strips the key the same way]. Presence is verified, absence is honest (the keys are additive inside `paa-record/1`, the format doc's compatibility rule). The verify path stays offline and content-blind: it reads recorded JSON, canonicalises, hashes — it never executes any of it.

## 5. What changed (per file)

| File | Change | Why |
|---|---|---|
| `src/paa/recorder/record.py` | `verify_record` +46 lines, only inside the `if schema_ok:` summary block: recompute the summary's `policy_digest` against `summary.policy` (refusing a non-object policy with a structured problem, not an exception) and recompute every `policy_config` event's stamp against its own payload minus the key | The format doc promises the recompute (`docs/interfaces/record-format.md:93-98`); without it the two tamper classes named in §7 verified green |
| `tests/recorder/test_verifier_policy_digest.py` | New, 8 tests in 2 classes + 1 parametrized: the recompute door (edited summary, honest record, absent digest key, non-object policy), the event-stamp invariant (stale stamp under a coherent re-chain, absent stamp key), and a forged digest refused at whichever surface claims it | Pins the new verify-path behavior; fail-before proven (§7) |
| `tests/attest/test_report_states.py` | New, 7 tests: exits 4/5/6 through `paa verify`, plus the consistency door's three drift branches and its exit-1 projection | Exits 4/5/6 had zero assertions anywhere; the consistency failure path was untested |
| `tests/attest/test_hostile_classes.py` | New, 10 tests (4 parametrized traversal digests + evidence-row traversal + 2 symlink + 2 duplicate-field + 1 oversized evidence) | P0.3 names these hostile classes; four of them were unpinned (W1-IMPL-02's claim they were covered was false per W0R) |
| `docs/interfaces/attested-bundle-spec.md` | +27 lines: `## The exit-code contract (§6.3)` table (0/1/3/4/5/6 with the six states, exit 2 explained as the usage refusal, precedence prose) | `src/paa/cli/attest.py:45-51` says "documented in docs/interfaces/attested-bundle-spec.md" — the doc did not carry it. Additive only: inserted between the workspace-matching section and "The signing key"; no schema bump, no existing section rewritten |
| `docs/modules/eval.md` | New, 87 lines: module doc for `src/paa/evals/` (task set as data, adapters as registered facts, the four machine checks, `paa-eval-report/1` + `scoring_sha256`, the P1.5 quality block with the two named null blockers, known gaps) | The doc was absent; W2 inherits a documented module instead of an undocumented one |

## 6. Blast radius and contracts

- **`verify_record` consumers** [RAN `rg -n "verify_record" src tests` -> 18 hits, none new]: `src/paa/cli/record.py:275-278` (the `paa record verify` door — its 0/1/2 contract unchanged; a record that *now* fails is one that claims a digest that does not recompute, i.e. a tampered record, which is the door working); `src/paa/evals/runner.py:88,475` + `src/paa/evals/scoring.py:16` (W2 territory — honest records are unaffected by construction, see below); `tests/recorder/test_core.py` (×4), `tests/recorder/test_record.py` (×9), `tests/cli/test_cli.py:1058`. All pass scoped: `tests/recorder` 78 passed, `tests/cli` not in my scoped set — but the recorder and attest scopes that exercise `verify_record` directly are green, and honest verdicts cannot change because:
- **Honest records cannot newly fail.** The writer stamps `policy_digest` over the policy dict at summary-write time (`_write_summary`, record.py:743) and over the `policy_config` payload at the append choke point (:602-603) — both from the same `policy_digest` function, both written before any reader can see them. The new checks fire only when a claimed digest does not recompute over the bytes that carry it; the writer's own construction recomputes by definition. The absence paths (old records without the keys) are explicitly ungraded, pinned by `test_a_summary_without_the_digest_key_is_not_graded_on_it` and `test_an_event_without_the_stamp_key_is_not_graded_on_it`.
- **The record door's exit contract** (`src/paa/cli/record.py:267-341`, 0/1/2) was not modified — ORCH DECISION A-006 respected.
- **The spec doc** gained 27 lines between two existing sections; no `path:line` citation into it exists in the citation-locked corpus [RAN `rg "attested-bundle-spec\.md:\d+" --glob '!docs/agent-ops/**' --glob '!docs/plans/**'` -> hits only under `docs/agent-ops/` and `docs/plans/`, both excluded from the lock], and the doc itself cites source files without line numbers, so nothing renumbered. `tests/docssite` (which renders the corpus and checks links/crosslinks/gate) passes: 65 passed.
- **`eval.md`** enters the docssite corpus and the citation lock's scope: all 28 `path:line` refs mechanically verified to resolve to a non-blank line [RAN the script in §11] and each spot-checked to name the symbol the sentence claims (runner.py:511 `run_matrix`, cli/eval.py:64/103 the two doors, tasks.py:78/84/151/225/352/383, harnesses.py:57/61/80/97/113/164/183, scoring.py:81/84/87/117/143/187/264/303/392, runner.py:102/124/159/218/237/252).
- **`EXIT_BY_STATE`** and `src/paa/cli/attest.py` untouched — the table documents them, never redefines them.

## 7. Tests

New: 25 (8 recorder digest; 7 report states; 10 hostile, 4 of them parametrized traversal digests). Determinism: the three files ran twice back-to-back, 25 passed both times (§11).

**Fail-before proof for `test_the_verifier_recomputes_the_policy_digest`** (the fix was already in the tree when recovery started, so the pre-fix tree is HEAD `6bb746b`):

- [RAN `git worktree add /tmp/wt-digest HEAD` -> worktree at detached HEAD 6bb746b, the pre-fix code (committed state; the three new test files are untracked, so the digest test was copied into the worktree's tests/recorder/ — the worktree is the only new git state, removed afterwards)]
- [RAN `cd /tmp/wt-digest && .venv-python -c "import paa; print(paa.__file__)"` -> resolved to the MAIN repo's src (`/home/z/my-project/Personal_AI_Automations_OS/src/paa/__init__.py`) — the editable install wins without help, which would have proved nothing]
- [RAN `cd /tmp/wt-digest && PYTHONPATH=/tmp/wt-digest/src .venv-python -c "import paa; print(paa.__file__)"` -> `/tmp/wt-digest/src/paa/__init__.py`; and `inspect.getsource(verify_record)` contains no `policy_digest` — the interpreter provably ran the pre-fix `verify_record`]
- [RAN `cd /tmp/wt-digest && PYTHONPATH=/tmp/wt-digest/src /home/z/my-project/Personal_AI_Automations_OS/.venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` -> **`5 failed, 3 passed in 0.73s`**]

Actual failing output, verbatim (the headline test):

```
    def swap_policy(summary: dict) -> None:
        summary["policy"]["mode"] = "bypass"

    _edit_summary(record.run_dir, swap_policy)
    verdict = verify_record(record.run_dir)
>   assert verdict.ok is False
E   AssertionError: assert True is False
E    +  where True = RecordVerdict(run_dir=PosixPath('/tmp/pytest-of-z/pytest-68/test_the_verifier_recomputes_t0/record/r1'), schema_ok=Tru...a9c517d19e6878', torn_tail=False, histogram={'run_started': 1, 'policy_config': 1, 'record_finalised': 1}, problems=()).ok
```

The five pre-fix failures are exactly the tests that pin the recompute: `test_the_verifier_recomputes_the_policy_digest`, `test_a_non_object_policy_is_named_not_crashed`, `test_a_rechained_record_with_a_stale_stamp_is_refused`, `test_a_forged_digest_value_is_refused_wherever_it_claims[presence0]`, `test_a_forged_digest_value_is_refused_wherever_it_claims[presence1]`. The three that pass pre-fix are the tolerance tests (honest record; absent summary digest key; absent event stamp key) — they pin absence-tolerance, not the recompute, and passing both before and after is their design. [RAN post-fix, repo tree: the same file -> `8 passed`.]

**The attest pinning tests (exits 4/5/6, consistency, hostile) pin SHIPPED behavior by design** — the brief's standard for them is "assert observable door output", not fail-before: each asserts the process exit code, the state headline and the named check detail through the unmocked CLI/`verify_bundle`, so any regression of `EXIT_BY_STATE`, `_derive_state`, `_consistency_check` or the hostile-refusal doors flips a named assertion. Their one documented internal failure (W1-IMPL-05's equal-file-count drift fixture, §3.1) is the demonstration that they bite when the fixture stops being honest.

## 8. Long-run test

- **Source:** the defect is real and located, not environmental: `verify_record` never referenced `policy_digest` (pre-fix `inspect.getsource` evidence above); the diff manifest's `truncated: False` is a builder literal at bundle.py:835, not a data-driven value; the unpinned exit codes were a coverage hole, not a flaky test. The two tamper classes the digest door closes (edited summary with stale digest; swapped payload with stale stamp under a coherent re-chain) are the exact classes W0R named from the format doc's own promise.
- **Load (100×, concurrency, partial failure):** the recompute is O(events) over already-parsed events, one extra SHA-256 per `policy_config` event — no allocation growth, no unbounded scan (it reuses `scan.events`, parsed once). Concurrency: `verify_record` is a read-only verifier; it takes no lock and mutates nothing, and the writer's stamping happens under the append lock it already held. Partial failure: every defect appends a structured problem and keeps walking (the function's own collecting-not-stopping design), so a record with N defects reports N, verified by the forged-digest test's two-surface parametrization. Not load-tested at 100× (out of scoped-run scope) — the cost is one hash per event over data already in memory.
- **Hostile input:** this is the task's center of mass — traversal digests (including right-length non-hex `"z"*64` and non-ASCII), symlink-delivered bytes, duplicate JSON fields, oversized payloads on the consistency path, non-object policy in a summary, forged digest values at both surfaces. All are refused as structured verdicts naming the defect; the traversal refusal quotes the digest as inert data and never constructs a path; the oversized payload is refused by `stat` before any read.
- **Operability (observe, roll back, migrate):** observable through `paa record verify` (unchanged CLI, verdict now honest) and `paa verify --json` (unchanged schema, states now fully pinned). Roll back = revert the three commits; the tests then fail exactly as the fail-before run shows (5 recorder failures + the pinning tests still pass — reverting the *doc* commits breaks only the docssite corpus/citation expectations, which is the honest failure for a doc revert). Migration: none — the checks are presence-gated, so pre-`policy_digest` records verify as they always did (pinned).
- **Reversal:** revert `fa173e3` (the code fix) and `test_the_verifier_recomputes_the_policy_digest`, `test_a_non_object_policy_is_named_not_crashed`, `test_a_rechained_record_with_a_stale_stamp_is_refused` and `test_a_forged_digest_value_is_refused_wherever_it_claims`[*] fail — proven, quoted above. Revert `a99b011`'s table and the spec-doc promise in `src/paa/cli/attest.py:45-51` becomes false again (a docs lie, caught only by the reviewer — that is why the table went into the versioned contract and not a comment).

## 9. Edge cases and abuse scenarios

Covered by the new tests: right-length non-hex digest (`"z"*64`), non-ASCII digest (`"…gggg"`), deep traversal (`"../" * 21 + "x"`), symlink to bytes outside the bundle both matching and not matching the signed digest, byte-identical duplicate key (inert) vs divergent duplicate key (signature-door edit), oversized blob on both the blobs door and the consistency door, non-object policy, forged digest at summary vs event surface, stale stamp under a fully coherent re-chain (chain_ok stays True — the failure is named as a *summary* problem, which is the honest attribution since the chain itself is coherent).

Not covered (stated): a decompression bomb through the *evidence* path (the blobs door's bomb test covers the mechanism; the size bound is enforced per-read so the consistency path's refusal is the same bound, now pinned); ReDoS (no regex consumes hostile input in the record path); a signature-valid bundle whose `notes` field carries terminal escapes (out of the four hostile classes; the CLI flattens console text via `_console_text`).

## 10. Performance and security considerations

The recompute adds one canonical-JSON serialisation + SHA-256 per `policy_config` event and per summary — microseconds on records of realistic size; `verify_record` is invoked per-run (CLI) or per-row (eval runner), not in a hot loop. Security: the change converts a documented-but-unenforced integrity property into an enforced one; it introduces no new input surface (it hashes bytes already parsed), never executes content, and widens no allow-list. The spec table documents exit codes a CI consumer gates on — the numbers were already the shipped behavior; nothing changed semantically on the attest door.

## 11. Commands run and results (verbatim summaries)

All from repo root `/home/z/my-project/Personal_AI_Automations_OS` unless stated; `-p no:cacheprovider` throughout. Note: `pyproject.toml` carries `addopts = "-q --strict-markers --strict-config"`, so an explicit extra `-q` doubles to `-qq` and suppresses the summary line — commands below omit the redundant `-q`.

- [RAN `.venv/bin/python -m pytest tests/recorder -p no:cacheprovider` -> `78 passed in 8.00s`, exit 0]
- [RAN `.venv/bin/python -m pytest tests/attest -p no:cacheprovider` -> `119 passed in 15.07s`, exit 0]
- [RAN `.venv/bin/python -m pytest tests/docssite -p no:cacheprovider` -> `65 passed in 45.74s`, exit 0]
- [RAN `.venv/bin/python -m pytest tests/attest/test_report_states.py tests/attest/test_hostile_classes.py tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` -> `25 passed in 4.54s`; immediately again -> `25 passed in 4.74s` (determinism ×2)]
- [RAN `.venv/bin/python -m ruff check src tests` -> `All checks passed!`, exit 0]
- [RAN `.venv/bin/python -m mypy src` -> `Success: no issues found in 255 source files`, exit 0]
- Fail-before (in the temp worktree, see §7 for the exact chain of evidence):
  - [RAN `git worktree add /tmp/wt-digest HEAD` -> `Preparing worktree (detached HEAD 6bb746b)`]
  - [RAN `cd /tmp/wt-digest && PYTHONPATH=/tmp/wt-digest/src /home/z/my-project/Personal_AI_Automations_OS/.venv/bin/python -m pytest tests/recorder/test_verifier_policy_digest.py -p no:cacheprovider` -> `5 failed, 3 passed in 0.73s` (failure list + verbatim headline output in §7)]
  - [RAN `git worktree remove /tmp/wt-digest --force` -> worktree gone; `git worktree list` -> only the main tree]
- Citation verification for `docs/modules/eval.md`: [RAN a python one-liner extracting every `` `path.py:NN` `` ref and asserting the file exists, NN ≤ file length, and line NN is non-blank -> `28 py path:line refs found / all refs exist and are non-blank`]
- Citation-shift check for the spec-doc insert: [RAN `rg "attested-bundle-spec\.md:\d+"` over `*.md` -> only `docs/agent-ops/**` (run trail, lock-exempt) and `docs/plans/**` (dated proposal, lock-exempt) cite it by line — nothing renumbered in the locked corpus]
- [RAN `rg -n "verify_record" src tests` -> 18 hits; consumers inventoried in §6]
- [RAN `rg -n "pytestmark|requires_attest" tests/attest/*.py` -> `pytestmark = pytest.mark.requires_attest` in all three existing attest files and both new ones; the `importorskip("cryptography")` guard lives in `tests/attest/conftest.py` at directory level, so the new files follow the house convention rather than repeating the skip per-file]

## 12. Deviations from the plan/brief; ownership issues; deferred dependencies

- None. The plan row's test names all exist (`test_a_policy_rejected_bundle_exits_four`, `test_an_incomplete_bundle_exits_five`, `test_an_unknown_outcome_bundle_exits_six`, `test_a_drifted_head_fails_the_consistency_check`, the four hostile classes, `test_the_verifier_recomputes_the_policy_digest`); the record door was left at its 0/1/2 contract (A-006); the A-007 fallback was taken only after the honest-construction investigation was genuinely exhausted (§4.2); the write-set was respected exactly (the only new git state was the removed /tmp worktree).
- One brief-level note: the brief's §7 asks for `ruff check src/paa/recorder/record.py tests/attest tests/recorder` and `mypy src/paa/recorder/record.py` scoped; the recovery instruction upgraded these to full `ruff check src tests` / `mypy src`, which is the stricter gate and passed (§11).

## 13. Out-of-scope findings

1. **INCOMPLETE (exit 5) is defensive-only today** — no honest producer can reach it: the sole derivation trigger is `diff.manifest.truncated is True` [VERIFIED src/paa/attest/verify.py:498-502] and the shipped builder hardcodes `"truncated": False` [VERIFIED src/paa/attest/bundle.py:835]. The exit-5 test therefore pins the state derivation and the CLI mapping at the A-007 honest seam. **May warrant a spec-doc note** (a reader of the exit-code table deserves to know exit 5 currently has no producer) — but the spec doc's scope in this task was "exit-code table only", so it is reported, not done. Owner: whoever next touches `docs/interfaces/attested-bundle-spec.md` or the bundle builder (W2+ / ORCH decision).
2. **Environment (pre-existing, already reported by W0R-INV-cli, untouched):** click 8.1.8 `CliRunner(mix_stderr=True)` makes `Result.stderr` raise ValueError (`click/testing.py:150`); `test_usage_is_exit_2` fails on it in this env and click is unpinned in pyproject. Not my write-set; my new attest tests assert only `result.exit_code` and `result.output` and do not touch `result.stderr`, so they are immune.

## 14. Known limitations, risks, rollback notes

- **Residual tamper class (stated in the test module docstring, not hidden):** a *fully* coherent rewrite of a record (payload swapped, stamp recomputed, chain re-walked, summary re-stamped) is indistinguishable from an honest record by any offline check — the record chain carries no signature. The recompute closes the *partial* classes; the residual is the format's own and is why the attested bundle signs its record blob at the attestation point. This is a documented bound of the format, not a defect of the fix.
- **Risk:** an operator-written record (a record assembled by hand rather than by `RunRecord.append`) with a mismatched `policy`/`policy_digest` pair would newly fail `paa record verify`. That is the door working, and the writer's single choke point makes a mismatch impossible from any shipped path.
- **Rollback:** revert the three code commits (`fa173e3`, `a99b011`, `4fafd34`) in any order; `git revert` or hand-edits both work (the diff is self-contained: +46 lines in one function, three new test files, +27 doc lines, one new doc). After reverting `fa173e3`, the digest test fails exactly as in §7 — the reversal test is the fail-before evidence, kept on purpose.
- **Diagnostic note:** a full-suite pytest was running in the background during recovery (orchestrator-owned, started before W1-IMPL-05R); it was not touched, and the scoped numbers above are from dedicated runs (`-p no:cacheprovider`, fresh temp dirs).

## 15. Where I am least confident / what the reviewer should scrutinize

1. **The A-007 INCOMPLETE seam fixture** (`_resign_with_truncated_diff`) — the one test whose producer side is not a shipped code path. Scrutinize that it (a) changes exactly one fact (`manifest.truncated`), (b) re-addresses the blob and re-walks the chain correctly (any error there would make the verifier fail for the *wrong* reason and still exit 5 via INVALID — but the test asserts `verdict.ok is True` AND `state == "INCOMPLETE"`, so a wrong-reason exit 5 cannot slip through: INVALID would make `ok` False), (c) signs over exactly the header the builder signs. The strongest check: the test first asserts the uncorrected bundle is `VERIFIED_WITH_WARNINGS` — the seam is provably the only delta.
2. **The event-stamp problem's attribution** — a stale event stamp is reported as a `summary_ok` problem (the only boolean left for post-chain checks), not a new verdict field. A reviewer might prefer a dedicated flag; the additive-contract rule (no `RecordVerdict` field changes) argued for reusing `summary_ok`. The problem text names the surface unambiguously.
3. **eval.md's prose claims** beyond the mechanical citation check — the metrics table (§"The report (`paa-eval-report/1`) and the quality block") restates behavior from `scoring.py`/`runner.py`; the citation *lines* are verified, but the table's characterizations (e.g. "a known-bad outcome is deliberately not missing") are the doc author's reading of the code and should be read once by W2, who owns the module.
4. **The `test_a_duplicated_field_with_identical_bytes_verifies_unchanged` fixture** depends on the manifest being pretty-printed with two-space indent (`json.dumps(..., indent=2)`) so the `original_line` replace works — if the builder's manifest formatting ever changes, the fixture's `assert original_line in manifest_text` fails loudly (a designed tripwire, not a silent skip).

## 16. Self-review checklist

- [x] Root cause, not symptom — the verifier now enforces the property the format doc promises; the builder's `truncated` literal is reported as a finding, not patched around
- [x] No band-aid patterns — no sleeps, no blanket try/catch, no weakened assertions, no `# noqa`/`type: ignore` added (ruff/mypy full: zero findings), no mocking of the unit under test (the one monkeypatch narrows a module constant, the house bomb-test pattern)
- [x] Tests fail without the fix — proven with the pre-fix worktree run (§7, quoted verbatim); the pinning tests assert observable door output so a regression of the shipped mapping/derivation flips them
- [x] Only write-set files changed — `git status --porcelain` before recovery: 3 modified + 4 untracked, all in the brief's write-set plus the report; after recovery: only COMMS.md (protocol appends) remains modified alongside the report, as expected
- [x] No secrets/PII — test keys are throwaway Ed25519 keys generated in `tmp_path`; no tokens, env values or hosts in code, report or commits
- [x] Conventions from AGENTS.md followed — long load-bearing docstrings carry the why; comments explain why not what; canonical_json for hashing; reset_settings_cache in fixtures touching PAA_HOME; headline test names; module docstrings state the pinned contract
- [x] Commits contain only my files; trailers present — three code commits with explicit paths + `Task/Agent/Wave/Report` trailers, then the report as a docs-only commit (§17)

## 17. Commits

code: `fa173e3` (fix(recorder): verify_record recomputes the recorded policy_digest) · `a99b011` (test(attest): pin exits 4/5/6, the consistency door, the hostile classes; spec gains the exit-code table) · `4fafd34` (docs(modules): module doc for the eval harness) | report: the docs-only commit landing this file (sha in git log and on the COMMS DONE line)

## RECOVERY LOG (W1-IMPL-05R, 2026-12-13)

**What I inherited:** W1-IMPL-05's session was cut by the deadline with all code/doc work written but uncommitted, the report stopping mid-way at §3.1, no commits, no COMMS DONE. The orchestrator had verified 25 new tests pass and ruff/mypy scoped green before handing over.

**Audit performed (every brief §3 acceptance criterion mapped to its change, then re-derived from the code):**

1. Exit-code tests 4/5/6 + consistency → `tests/attest/test_report_states.py` — read in full. Verified the exit assertions go through the real CLI door, that the exit-6 producer is genuinely honest (observer classification at src/paa/observe/observer.py matches `_derive_state`'s read at src/paa/attest/verify.py:491-497), and that the A-007 seam construction matches the builder's actual signing recipe (compare `signed_header` in the fixture against `src/paa/attest/format.py`'s signing inputs). Verified against `EXIT_BY_STATE` (src/paa/cli/attest.py:52-59: 0/1/3/4/5/6) and NEW_PRODUCT_SPEC.md §6.3 (lines 359-390: the six states, wording matched).
2. Hostile classes → `tests/attest/test_hostile_classes.py` — read in full. Verified each class against the shipped doors: `_HEX64_RE`/`_read_blob` refusal paths (verify.py), the hash door as the symlink containment (is_file + digest comparison), canonical-JSON signature semantics for duplicate fields, `MAX_BLOB_BYTES` stat-before-read on the consistency path. The `MAX_BLOB_BYTES` monkeypatch matches the existing house pattern at tests/attest/test_verify.py:543 — not over-mocking: a module constant is an input, the unit under test is untouched.
3. Digest recompute → read `verify_record` in full (record.py:759-884). The +46 lines sit only inside the `if schema_ok:` block, after the existing chain_root/events checks; the recompute construction exactly mirrors the writer's stamp at :602-603 (digest over the payload *minus* the stamp key — the fixture `_rechain` helper re-derives the same envelope rule, record.py:133-134); offline (reads + canonicalises + hashes; no subprocess, no eval/exec, no content interpretation); presence-gated on both surfaces (additive keys inside `/1`). The `_MODE_GRANTS` reference in the brief resolves to the same `policy_digest` stamping pattern the diff follows.
4. Spec table → diff read in full; every row checked against `EXIT_BY_STATE` and `_derive_state`'s precedence (verify.py:460-505: INVALID → POLICY_REJECTED → UNKNOWN_OUTCOME → INCOMPLETE → VERIFIED_WITH_WARNINGS/VERIFIED — the table's precedence prose matches the code's order and its rationale line-for-line in substance); exit 2 row checked against attest.py's actual `typer.Exit(2)` sites (:187/:223 attest build refusals + parse, :285 `paa attest pr` refusing to render a non-verifying bundle, plus typer's own usage exit) — accurate, including "the same mapping serves the `--json` door" (exit_code computed once after both output branches, attest.py:452-456). Insertion point verified (between "verify on a clean checkout" prose and "The signing key"); no schema bump; no existing line rewritten; no locked corpus citation into this doc exists to renumber (checked, §11).
5. eval.md → read in full; all 28 `path:line` refs mechanically verified (exists, non-blank) and 22 spot-checked by line content to name what the sentence claims; the two named-blocker metrics (`false_blocks`, `review_time_ms`) verified null-with-reason in scoring.py:392ff; the known-gaps section verified against the shipped adapters (harnesses.py:164/183) — the doc states the gap rather than papering over it, per the module-doc convention.
6. House style → all three test files: module docstring stating the pinned contract ✓; newspaper-headline names matching the plan's H-list ✓; `tmp_path` + monkeypatched `PAA_HOME` + `reset_settings_cache()` ✓; `pytestmark = pytest.mark.requires_attest` matching the three existing attest files, with the cryptography guard at conftest level ✓; no over-mocking (only fixture-level helpers + the one module-constant patch); no band-aids (no skip, no xfail, no sleep, no broad except) ✓.

**Defects found: none requiring a fix.** The inherited work was sound; I changed no test, no line of the record.py diff, no doc line. (W1-IMPL-05's own recorded defect — the equal-file-count drift fixture — was already corrected by the original agent before the deadline; I re-verified all three drift branches fire by reading the fixture: ws1 has README+feature.txt post-commit vs ws2 README+extra+another post-commit, and the test asserts each branch's distinct prose, so a silent non-firing branch would fail the named assertion.)

**What I then verified myself (commands and results verbatim in §11):** the three scoped suites, the ×2 determinism run, full ruff+mypy, the fail-before worktree proof (with the import-resolution trap found and documented: without `PYTHONPATH` the editable install shadows the worktree — a naive fail-before run would have "passed" against post-fix code and proved nothing), the blast-radius grep for `verify_record` consumers, and the citation-shift check for the spec insert.

**Then completed:** this report (§4–§17 + this log), the three code commits, the report commit, and the COMMS DONE line. W1-IMPL-05's §1–§3.1 are untouched above the divider.
