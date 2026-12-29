<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-311 | role: IMPR | task: W1-IMPR-311 | issue: #311
status: DONE (after the ORCH follow-up: acp_adapter.py re-check added, R-006 kept, manifest cross-check deferred with a ticket note)
code_commits: aa87a79c (seam + resolver + row + tests + README STATUS), eb2664cf (ADR-0060 note + CHANGELOG), a1dbc15b (acp_adapter.py re-check before client.start + ACP-door swap test + prose; the ORCH follow-up) | files_changed: 9 (src/paa/agents/acp_adapter.py [WRITE-SET EXTENDED by ORCH], src/paa/acp/claude_agent.py, src/paa/thread/harness_runner.py, src/paa/thread/harness.py, tests/acp/test_claude_agent_adapter.py, tests/thread/test_harness_rows.py, docs/adr/0060-external-harness-boundary-honesty.md, CHANGELOG.md, README.md)
tests: added 71 test cases (59 acp + 12 rows incl. 7 new params), changed 3 (one replaced, one strengthened, one retargeted); 30 failed on 2f9408ed before any src edit and the ACP-door swap test failed on eb2664cf before the adapter line (recorded in §3); gate `pytest tests/acp tests/thread tests/agents tests/conventions -q -p no:cacheprovider` -> all pass (§5); ruff 0; mypy 0; status --check OK
findings: BLOCKER 0 | MAJOR 0 open (R-311-001, R-311-T001, R-311-T002 FIXED) | MINOR 0 open (R-311-002 FIXED — ACP-door re-check landed under the granted write-set extension + the check-to-exec residual disclosed; R-311-004 FIXED at the launch seam, manifest-time cross-check DEFERRED by ORCH with a ticket note; R-311-006 FIXED, kept by ORCH decision) | NIT 0 open (R-311-009 partly REJECTED — the implementer's report text and the earlier commit trailers are not mine to edit)
ownership_violations: none (acp_adapter.py edited ONLY after the ORCH granted the extension, minimal hunk; manifest.py and command_adapter.py READ ONLY — the cross-check is deferred, a FINDING posted)
deferred_dependencies: 1 (manifest.py _check_binding env cross-check — DEFERRED by ORCH to a follow-up; ticket-ready note in §9). The acp_adapter.py re-check NEED was granted and is DONE
out_of_scope_findings: 2 (command_adapter maps a named pre-spawn refusal to OUTCOME_UNKNOWN; the tarball provenance test is gated and UNVERIFIED here — no tarball on this host)
least_confident_about: the ACP-door re-check narrows the window to the check-to-exec stretch and cannot close it (no fd-verified exec); the first-line-exact probe rule tolerates stderr noise by construction, not observed on a real install
confidence: high on the mechanism (every fix-carrying test failed before its fix; 15 of 16 mutants killed, the 16th inherent); med on real-host operability (no npm install here; the ORCH QUERY on R-006 is ANSWERED: keep)
<!-- ORCH-DIGEST:END -->

# W1-IMPR-311 — Improvement: issue #311 (pinned Claude Agent ACP bridge) — dispositions, fixes, tests

Worktree `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`, branch `fix/311-claude-code-acp-bridge-pin`,
start `2f9408ed` (base `69f76506`). [RAN `git branch --show-current` -> `fix/311-claude-code-acp-bridge-pin`;
`git status --short` -> empty at start; `git config user.email` -> `100227472+devansh1012007@users.noreply.github.com`]

Read in the ordered way: the brief, W1-COMMON, STANDING-ORDERS, W1-REV-311 and W1-TREV-311 in full,
W1-IMPL-311, AGENTS.md (573 lines). No agents spawned (brief rule 7). Every `path:line` below was re-read in
THIS worktree; reviewers' `path:line` values matched the tree at `2f9408ed` (no mismatch to report, except
that the resolver is 408 lines as the REV said and 372 as the IMPL report said — the REV was right).

Labels: FACT = read in the worktree or produced by a shown command; INFERENCE = reasoned; UNVERIFIED = not checked.

## 1. Finding-by-finding disposition table

| Finding | Severity | Disposition | Where / evidence |
|---|---|---|---|
| R-311-001 row overclaims the first-party chain | **MAJOR** | **FIXED** | `claude_agent.py` module docstring + `ENTRY_FILES` comment, `harness.py` row comment + `known_bypass_paths[0]` now say exactly what is checked (five entry files, name, exact version) and what is not (the rest of `dist/*.js`, most in the entry's import closure and evaluated before `--version` is answered; `node_modules`; the spawned CLI; `node`). "Chain that decides what runs" and "before anything else" are gone. Pinned by behaviour-derived tests (§3 S30a/b), the polarity test (§4), and the count-word binding to `len(ENTRY_FILES)`. Counts (183/177/172) deliberately NOT written into the row — they come from the reviewer's tarball analysis, not re-derivable here, and would rot. |
| R-311-002 TOCTOU residual on the ACP door | MINOR | **FIXED** (re-check landed under the ORCH-granted write-set extension; residual named precisely) | `acp_adapter.py::invoke`: `if isinstance(prepared.argv, PinnedArgv): prepared.argv.ensure_unchanged()` immediately before `client.start` (inside the existing `try`, so a replaced file is the adapter's `FAILED` outcome with `ACP_BRIDGE_REPLACED` + the file name in the detail and the `finally` teardown runs; the client never starts). Test `TestTheAcpDoor::test_a_file_swapped_between_prepare_and_the_client_start_is_refused_by_name` — swap injected in the client factory, the one point the door has between `prepare` and the spawn — **failed on `eb2664cf` without the line** (`InvocationOutcome.COMPLETED`, the client started) and passes with it; the mutant "re-check moved back before the client factory" is killed (so the test pins the placement, not just the call). What remains — the stretch from that check to the execve, which no stat-based check can close — is named in the seam docstring, `prepare`'s comment, the row comment, `known_bypass_paths[9]`, the ADR note and the CHANGELOG; pinned by `test_the_acp_door_rechecks_right_before_its_spawn…` (behaviour + `immediately before` + `unchecked`) and the `("--version probe", "unchecked")` polarity. "Again before the spawn" is true again, in the order the code performs it. |
| R-311-003 empty `identities` passes the seam | MINOR | **FIXED** | `PinnedArgv.__new__` refuses `identities=()` (`ACP_BRIDGE_UNPINNED: … carries no verified file`), an empty argv, and an `argv[0]` that is not one of the identities (R-311-T002). Construction-time, not `ensure_unchanged`-time: the type is the seam's attestation, so the malformed value cannot exist and the `isinstance` gate means what it says. Tests: `…cannot_be_built` ×3 and two `prepare`-level tests (all `DID NOT RAISE` before). Mutants "empty-identities rule dropped" and "launched-file rule dropped" killed. |
| R-311-004 env gate = manifest allowlist, never cross-checked | MINOR | **FIXED at the launch seam + DEFERRED at registration (ORCH: follow-up, do not touch — ticket note §9)** | `HarnessRunner.prepare`: for a bridge row with `env_override`, `sorted(set(release) − set(row.env_allowlist))` non-empty → `ACP_BRIDGE_ENV_UNLISTED` before any probe (`harness_runner.py`, details `env_allowlist`, `unlisted`). This closes the hole for this row on both adapter doors without touching `manifest.py` (which the routing decision keeps byte-identical to main): the row is the ceiling on every door. The manifest-time refusal (`_check_binding` cross-check) is DEFERRED by ORCH to a follow-up; `manifest.py` untouched (byte-identical to main). The row now states which allowlist is authoritative (entry 9: "the child env is the selecting manifest's release … the launch seam refuses a release carrying any name outside this row's env_allowlist"). Tests: seam ×3 params, adapter-level (no client built), disclosure (env is the manifest's release, row says so). Mutant "env release rule dropped" killed. |
| R-311-005 `== X.Y.Z` refuses a correct install | MINOR | **FIXED** | New `exact_pin(version_range)` in `harness_runner.py` (`removeprefix("==").strip()`; exported) used by the resolver (compare), the install hint, and the seam (probe). Test `test_the_spaced_pin_resolves_a_correct_install_and_hints_without_the_space` — before: `ACP_BRIDGE_PIN_MISMATCH: installed … version 0.120.1 is outside the pinned range == 0.120.1` with hint `…@ 0.120.1` (both recorded). The rows test that enshrines the spelling stays. Mutant "exact_pin without strip" killed. |
| R-311-006 `execute` door spawns the stdio bridge unguarded | MINOR | **FIXED — kept by ORCH decision (QUERY answered)** | `HarnessRunner.execute` refuses a `PinnedArgv` outright: `ACP_BRIDGE_DOOR_REFUSED` before either launch path (Sandbox.run / recorder), with the hint "an ACP-kind manifest". This also retires the dead `execute` re-check from R-002's wording. Tests: seam-level (no launch spec), `CommandSubagentAdapter` end to end (no launch spec, refusal named in the detail). Both `DID NOT RAISE` before. Mutant "command-door refusal dropped" killed. ORCH: keep the refusal ("an ACP bridge launched as a one-shot thread segment would hang; refusing by name is the correct fail-closed behaviour"); the opt-in wording now says "an ACP-kind manifest … today (the thread-run door for ACP-kind segments arrives with #303)" in the row comment, the ADR note and the CHANGELOG. |
| R-311-007 unbounded installed strings in refusals | NIT | **FIXED** | `_MAX_OBSERVED_CHARS = 128`: `observed_package` / `observed` are cut in message and details; past the name/version gate the loop quotes the pinned `package_name`/`pin` (proven equal) instead of the installed strings. Test ×2 (sentinel tail absent; every str detail ≤ 128) — failed before. `verify_installed_version`'s `actual=output[:160]` is pre-existing and untouched (harness.py above line 748 is docs-locked; #290's). |
| R-311-008 `PinnedArgv` not copy-safe | NIT | **FIXED** | `__copy__` / `__deepcopy__` rebuild the value with its facts (every field immutable). Test inside `test_the_right_pin_resolves…` (`copy.deepcopy`) — before: `TypeError: PinnedArgv.__new__() missing 5 required keyword-only arguments`. The docstring states the fact that matters: `AcpClient` stores `tuple(command)`, so the facts do not survive into the client. |
| R-311-009 report and prose inaccuracies | NIT | **PARTLY FIXED / PARTLY REJECTED** | FIXED: CHANGELOG #311 bullet and ADR-0060 note reflowed to their neighbours' ~115-char width and reworded for R-001/002/004/006; the adapter test's stale comment "answered before the entry reads anything" corrected. REJECTED (not mine): the implementer's report text (files_changed 10 vs 9, "372 lines", §6's removed manifest-mirror test) and the literal-`\n` trailers on the five earlier commits — standing orders forbid rewriting history; the orchestrator's call. My commits use `-F` with real newlines. |
| R-311-010 missing edge tests | NIT | **FIXED** | (a) shebang host-PATH: `test_an_interpreter_on_the_operator_path_but_not_the_child_path…` + the `env sh` positive test + absolute-absent + bare-env (kills M09 — verified); (b) symlink swap at the resolver and at `ensure_unchanged`; (c) mid-hash swap (kills M08 — verified); (d) vanished file; (e) empty identities (see R-003). |
| R-311-T001 honesty test blind to an overclaiming row | **MAJOR** | **FIXED** | The substring test is replaced by `…with_its_negation` (each surface token must share a sentence with its negation; entries must be one non-empty sentence each) and the behaviour-derived `TestTheDisclosureFollowsTheCode` (run the resolver / drive the door, then read the row). M40 ("every first-party file is digest-checked") now fails three tests (mutation run, §4). |
| R-311-T002 seam attestation untested at its weak points | **MAJOR** | **FIXED** | P1-A + P1-B landed with the hardening (see R-003), construction-level and `prepare`-level. |
| R-311-T003 shebang env branch untested, host-PATH mutant survives | MINOR | **FIXED** | Four shebang tests added (R-010a). M09 killed (mutation run). |
| R-311-T004 R-005 untested | MINOR | **FIXED** | P1-F landed (see R-005). |
| R-311-T005 re-check tested on a door the bridge does not use | MINOR | **FIXED** | `TestTheAcpDoor` drives `AcpSubagentAdapter.invoke → prepare → client factory → client.start` with the bridge row: real entry, one env-free probe, the manifest's release, refusal with no client built, command-kind manifest refused. The `execute`-re-check test was replaced by the door-refusal test (the re-check it pinned no longer exists — R-006; the refusal is the stronger behaviour and its reversal fails the test). |
| R-311-T006 probe gate weaker than resolver gate | MINOR | **FIXED (decision: exact)** | `prepare` holds the probe's first output line to `exact_pin` (`ACP_BRIDGE_PIN_MISMATCH`, details `observed`). First *line*: node may warn on stderr after the version line; whitespace around it is tolerated. 5 wrong-spelling params (all passed before) + 3 whitespace params (tolerance pinned). `verify_installed_version`'s own refusals (timeout, non-zero exit, unparseable, out-of-range) keep their pre-existing names. |
| R-311-T007 shipped manifest never exercised; empty crashes unnamed | MINOR | **FIXED** | `_require_valid_manifest` hoisted to the top of the resolver: empty, duplicate relative, malformed digest, non-relative path — refused `ACP_BRIDGE_UNPINNED` before `which()`. `TestTheShippedManifest`: shape of the real manifest (distinct, first is `dist/index.js`, 64-hex, relative) + 5 broken manifests with `PATH=""` (before: `ACP_BRIDGE_UNAVAILABLE` / `IndexError` depending on PATH). M12 killed. |
| R-311-T008 validator wrong-length case missing | MINOR | **FIXED** | 5 params added to the digest test (63/65 hex, 127/129 sha512, uppercase sha256). Pins the validator (passes before, as the other validator pins do; M32 is a validator mutant). |
| R-311-T009 identity edges untested | MINOR | **FIXED** | ctime-only rewrite (kills M26 — verified, deterministic by waiting for a later coarse tick, bounded, no sleep), mid-hash swap (kills M08), symlink swap (resolver + seam), vanished file. M27 (`follow_symlinks`) survives: a rename/unlink bumps the target inode's ctime, so the swapped-link case refuses even under the mutant — inherent, as TREV judged. |
| R-311-T010 stale report claims, hygiene, boundaries | NIT | **FIXED (the test-side items)** | 1 MiB entry accepted / 64,536 B package.json accepted and one more refused; `str(installed/…)` vs `.resolve()` fixed in the three places it mattered; fake key `test-anthropic-key` (one of the four gitleaks values). The implementer-report staleness is R-009's (not mine). |

Brief's P1/P2 case list — every item: empty identities ✓, partially-filled identities ✓, symlink swap after the
check ✓, replacement between probe and spawn (disclosed + seam re-check after the probe pinned; the ACP-door
window itself not pinned as passing — see R-002) ✓, trailing whitespace in probe output ✓, wrong package/right
version (`@zed-industries/claude-code-acp@0.120.1`) ✓, right package/wrong version (+7 spellings) ✓, unreadable
entry file (existing; runs here as uid 1001) ✓, interpreter absent from the sandbox PATH ✓ (+ on the operator
PATH), duplicated entry paths ✓ (manifest refused by name), tarball-vs-installed mismatch ✓ (two
`PAA_TEST_CLAUDE_AGENT_TARBALL`-gated tests: tarball sha256 = row digest and member digests = `ENTRY_FILES`;
a tree unpacked from it resolves under the real manifest) — **UNVERIFIED here, no tarball on this host** —,
assertions that pin the row text to what the code checks ✓.

## 2. Code changes per file, with rationale

- `src/paa/thread/harness_runner.py`
  - `exact_pin()` (new, exported): one definition of "the version a `==X.Y.Z` pin names", with the grammar's optional space stripped (R-005 at the resolver, the hint and the seam).
  - `PinnedArgv.__new__`: three construction invariants — non-empty argv, ≥1 identity, `argv[0]` is one of the identities under `package_root` (R-003, R-T002). Refusal prefix `ACP_BRIDGE_UNPINNED`. Rationale for construction over `prepare`: the type is the seam's attestation ("a resolver that hashed nothing" must not be able to build the value); a factory that tries raises inside `command_for`, and `prepare` refuses before any probe (tested). `__copy__`/`__deepcopy__` (R-008).
  - `prepare`: (i) bridge row + `env_override` → release ⊆ `row.env_allowlist`, else `ACP_BRIDGE_ENV_UNLISTED` before the probe (R-004). Scoped to bridge rows: for every other row the manifest's release stays the adapter doors' contract (pre-existing, `test_a_non_bridge_row_is_untouched_by_the_seam` now passes `NODE_OPTIONS` through to prove it). (ii) bridge row → the probe's first output line must equal `exact_pin` (R-T006). (iii) the one identity re-check after the probe; comment and module docstring now say what the ACP door does next.
  - `execute`: refuses a `PinnedArgv` (`ACP_BRIDGE_DOOR_REFUSED`) before either launch path; the former re-check there is gone (dead once the door refuses).
- `src/paa/agents/acp_adapter.py` (WRITE-SET EXTENDED by ORCH, granted 11:5xZ) — the minimal hunk: the existing lazy import line gains `PinnedArgv`, and inside the `try` immediately before `client.start` a 3-line `isinstance` + `ensure_unchanged()` (R-311-002). Inside the `try` on purpose: the adapter's contract is that in-run failures become an outcome (here `FAILED` with the refusal name in the detail) and the `finally` teardown closes the client; a `prepare`-time refusal still raises as before. No docs-locked `acp_adapter.py:line` references exist (`grep` over docs/README/AGENTS: none outside the excluded `docs/agent-ops`).
- `src/paa/acp/claude_agent.py`
  - Module docstring and `ENTRY_FILES` comment: what is covered / not covered, no "chain"/"before anything" (R-001). Both keep "five entry files" and "Derived 2026-12-29" because tests bind them to the code.
  - `_require_valid_manifest()` (new, called before `which()`): the manifest self-check is hoisted out of the loop so a repo defect is refused before the installed tree is read; it now also refuses an empty manifest, a duplicate relative, and a non-relative path (R-T007; the brief's "duplicated entry paths"). The per-file digest-shape check moved here unchanged in wording.
  - `exact_pin` for the compare and the hint (R-005); `_MAX_OBSERVED_CHARS` bounding and the loop quoting the pinned values (R-007). `PurePosixPath` import added.
- `src/paa/thread/harness.py` (only lines after 906; `741`/`748` byte-identical — [RAN `sed -n 741p;748p` vs the docs lock, and `git diff -U0` hunks start at 914])
  - Row comment: honest coverage, the probe-after-import-closure fact, the seam's re-check and the ACP adapter's re-check right before the spawn (the check-to-exec stretch unchecked), the manifest-release env rule, and the opt-in path "an ACP-kind manifest … today (the thread-run door for ACP-kind segments arrives with #303)".
  - `known_bypass_paths`: 10 entries — entry 1 rewritten (first-party coverage), entries 9–10 new (env gate; re-checks on both doors and the residual stretch). Every entry one sentence, no newlines; no terminal periods (the field's existing convention — my first draft demanded them and was wrong).
- `docs/adr/0060-…md`, `CHANGELOG.md`: the #311 note/bullet rewritten for the same facts and reflowed to their neighbours' width (R-009). Nothing else in either file touched.
- `README.md`: STATUS block regenerated (`11,791 → 11,855` tests; `190,077 → 190,301` lines) in the same commit as the tests; Build-status row "Harness seams" updated in place to the measured `655 (acp 305 + thread 350)`.

## 3. Test changes and the fail-before record

All new tests were run on `2f9408ed` **before any src edit** [RAN `pytest tests/acp/test_claude_agent_adapter.py -p no:cacheprovider -o addopts="" -q -rfEs --tb=line` -> `30 failed, 56 passed, 2 skipped`; `…test_harness_rows.py -k ClaudeAgentAcpBridgeRow` -> `2 failed, 29 passed`].

Second fail-first, on `eb2664cf` before the adapter line existed [RAN the four retargeted/added tests -> `4 failed`]: `TestTheAcpDoor::test_a_file_swapped_between_prepare_and_the_client_start_is_refused_by_name` (`InvocationOutcome.COMPLETED` — the swapped tree reached the client), the retargeted window-disclosure test and both polarity tests (the row said "no further check"). All pass after the adapter line and the re-wording.

Failed on today's code (the fix-carrying tests) — 32 cases, first pass: R-008 copy (`TypeError: PinnedArgv.__new__() missing 5 required keyword-only arguments`); R-005 (`… version 0.120.1 is outside the pinned range == 0.120.1 … hint='npm i -g @agentclientprotocol/claude-agent-acp@ 0.120.1'`); R-007 ×2 (sentinel tail in the message); manifest ×5 (`ACP_BRIDGE_UNAVAILABLE` with `PATH=""` — the manifest was never checked first); R-006 seam + command-kind adapter (`DID NOT RAISE`); R-003 construction ×3 and `prepare` ×2 (`DID NOT RAISE`); R-004 seam ×3 and ACP-door ×1 (`DID NOT RAISE`); R-T006 ×5 (`DID NOT RAISE`); disclosure ×5 (`the row never names 'first-party' / 'manifest' / the window`); rows: polarity + prose-site (both `AssertionError`).

Mutants after the follow-up: 16 total, 15 killed (the new one: "ACP-door re-check moved back before the client factory" -> the swap test fails). Survivors: M27 only (inherent).

Passed on today's code — behaviour pins, each with the mutant it kills (reported honestly as pins, not fail-befores): shebang ×4 (M09 — verified killed), mid-hash swap (M08 — killed), ctime rewrite (M26 — killed), symlink swap ×2, vanished file, 1 MiB / 64 KiB boundaries ×2, 7 wrong-version spellings, deprecated predecessor, probe whitespace ×3, release-within-allowlist, shipped-manifest shape, non-bridge row untouched (strengthened with `NODE_OPTIONS`), 5 wrong-length digests, date consistency, count-word binding (passed before for the three prose sites).

Test changes in the follow-up: one new test (`TestTheAcpDoor`, the swap between `prepare` and `client.start`), one retargeted (the window-disclosure test now runs the door — an untouched tree reaches the spawn — then reads the row for `immediately before` + `unchecked`), the `_NEGATIONS` entry in both files (`no further check` → `unchecked`). Test hygiene: no sleeps (the ctime test busy-waits for a later coarse tick with a 5 s monotonic bound and fails loudly — it is a wait for a deterministic precondition, not a mask); the `env sh` test skips by name if no `sh` is on the child PATH; the two tarball tests skip by name without `PAA_TEST_CLAUDE_AGENT_TARBALL` (the repo's server-gated convention; no network, no marker added — `--strict-markers` untouched); `CommandSubagentAdapter` and the ACP door are driven with a typed recording client, the unit under test never mocked (the mid-hash injection wraps the hashing helper and runs the real hash).

## 4. Mutation run (after the fixes) [RAN `/tmp/impr-311/mutate.py` — one exact-string mutation at a time, file restored]

KILLED 14 / 15: M09 (shebang `which()` on the host PATH), M08 (mid-hash check), M26 (ctime dropped), M12 (digest-shape check), "manifest self-check not called", R-005 (`exact_pin` without strip), env release rule, exact probe gate, command-door refusal, empty-identities rule, launched-file rule, R-001 overclaim (M40 — three tests fail), R-002 window un-named, R-004 gate un-named. SURVIVED 1 / 15: M27 (`file_identity` follows symlinks) — inherent: a rename/unlink bumps the target inode's ctime, so the swapped-link case refuses even under the mutant except inside one coarse tick (TREV's own note). `git status --short` after the run: only my six edited files.

## 5. Scoped commands and results

- Baseline at `2f9408ed`: [RAN `pytest tests/acp/test_claude_agent_adapter.py tests/thread/test_harness.py tests/thread/test_harness_rows.py -p no:cacheprovider -o addopts="" -q` -> `142 passed, 3 skipped in 0.89s`] (31 + 19 + 95 collected; matches both reviews).
- After the fixes: [RAN same four files + `tests/thread/test_harness_runner.py` -> `210 passed, 5 skipped in 0.88s`] (adapter 88, rows 102, harness 19, runner 6; the 5 skips = 2 tarball-gated + 3 pre-existing vendor-CLI skips).
- Required gate: [RAN `pytest tests/acp tests/thread tests/conventions -q -p no:cacheprovider` -> `927 passed, 5 skipped in 137.64s`] and [RAN `scripts/status.py --check` -> `README.md block matches the generated block`].
- [RAN `ruff check --no-cache src tests` -> 0] · [RAN `mypy --cache-dir /tmp/impr-311-mypy src` -> 0] · [RAN `ruff check --no-cache` on the three changed src modules -> `All checks passed!`; `mypy` on them -> `Success: no issues found in 3 source files`].
- Docs lock: `harness.py:741`/`:748` unchanged; `tests/conventions/test_docs_references.py` in the gate run.
- Not run: the full `pytest tests/` suite (orchestrator's gate), `gh`, `npm`, any network. Scratch: `/tmp/impr-311/{mutate.py,gate.log}` and `/tmp/impr-311-mypy` (caches only); nothing written under `/tmp/impl-311` or `/tmp/rev-311`.

### Gate log [RAN in the worktree after the last source edit, `/tmp/impr-311/gate.log`]
```
pytest tests/acp tests/thread tests/conventions -q -p no:cacheprovider -> 927 passed, 5 skipped in 137.64s
ruff check --no-cache src tests                                 -> All checks passed!
mypy src (338 source files)                                     -> Success: no issues found in 338 source files
scripts/status.py --check                                       -> status: README.md block matches the generated block
pytest tests/conventions/test_docs_references.py                -> 11 passed in 3.25s
```
Re-checked after the final docstring edit (same line count): ruff 0, mypy 0 (338 files), the four scoped files
`210 passed, 5 skipped`, status `--check` OK.

### ORCH follow-up — gate after the adapter re-check (commit `a1dbc15b`)
```
pytest tests/acp tests/thread tests/agents tests/conventions -q -p no:cacheprovider -> 1673 passed, 5 skipped in 153.14s
ruff check --no-cache src tests                                   -> All checks passed!
mypy src (338 source files)                                      -> Success: no issues found in 338 source files
scripts/status.py --write then --check                           -> README.md block matches (11,856 tests; 190,308 lines)
pytest tests/conventions/test_docs_references.py                  -> 11 passed in 3.36s
```
Touched modules typed individually: `mypy acp_adapter.py claude_agent.py harness_runner.py harness.py` ->
`Success: no issues found in 4 source files`. Scoped suites after the adapter edit: adapter + rows + harness +
runner + `tests/agents` -> `956 passed, 5 skipped in 9.60s`.

## 7. Commits
- `aa87a79c` `fix(acp): harden the pinned-bridge launch seam and make the row say what it checks` —
  `src/paa/acp/claude_agent.py`, `src/paa/thread/harness_runner.py`, `src/paa/thread/harness.py`,
  `tests/acp/test_claude_agent_adapter.py`, `tests/thread/test_harness_rows.py`, `README.md` (STATUS regenerated in
  the same commit as the tests + the Build-status row in place).
- `eb2664cf` `docs(adr): state the pinned bridge's real coverage, door and opt-in path` —
  `docs/adr/0060-external-harness-boundary-honesty.md`, `CHANGELOG.md`.
- `a1dbc15b` `fix(acp): re-check the pinned identities right before the ACP client's spawn` (the ORCH follow-up) —
  `src/paa/agents/acp_adapter.py` (granted extension), `src/paa/thread/harness_runner.py`, `src/paa/thread/harness.py`,
  `tests/acp/test_claude_agent_adapter.py`, `tests/thread/test_harness_rows.py`, the ADR note, `CHANGELOG.md`,
  `README.md` (STATUS regenerated in the same commit as the test change + the Build-status row `656 (acp 306 + thread 350)`).
  `acp_adapter.py` hunk: +6/−1 — the lazy import line gains `PinnedArgv`; one `isinstance` + `ensure_unchanged()`
  immediately before `client.start`.
All three: branch verified before the commit, explicit paths only, `-F` message file, trailers on real lines
(`git log -3 --format='%(trailers:key=Task,valueonly)'` -> `W1-IMPR-311` three times). No history rewritten; the
earlier five commits' literal-`\n` trailers are untouched for the orchestrator. `git status --short` after the
third commit: clean. [RAN `git diff origin/main --stat -- src/paa/agents/manifest.py tests/agents/test_dispatch.py`
-> empty] — the routing decision (no shipped manifest row) is untouched.

## 8. COMMS lines posted (6 of the 6 allowed)
START 2026-12-29T11:16:47Z · NEED 11:39:17Z (acp_adapter.py re-check + manifest.py cross-check) · QUERY 11:39:17Z (R-006
opt-in path narrowed) · FINDING 11:39:17Z (command_adapter maps the named pre-spawn refusal to OUTCOME_UNKNOWN —
observed by running it) · DONE 11:44:23Z · CORRECTION/DONE after the ORCH follow-up (a1dbc15b). ORCH decisions
applied: (1) R-006 kept; (2) write-set extended to `acp_adapter.py` — done with a fail-first test; (3) `manifest.py`
deferred — untouched, ticket note below.

## 9. Deferred dependency — ticket-ready note (ORCH decision: follow-up, do not touch `manifest.py`)

**Title:** `manifest._check_binding` should refuse a manifest whose `env_allowlist` carries names outside its bridge row's `env_allowlist`

**What.** `src/paa/agents/manifest.py::_check_binding` (lines 231–264 at base) checks that the `binding_id` resolves in
the thread registry and that the manifest's `evidence_tier` does not exceed the binding's cap. It never compares
`manifest.env_allowlist` with `binding.env_allowlist`. For a `third_party_acp_bridge` row it should refuse
`set(manifest.env_allowlist) − set(binding.env_allowlist)` by name at registration (`reason=…` a new
`PaaError` reason or an existing one), so an operator learns at `SubagentManifest` construction time, not at launch.

**Why.** On both adapter doors the child env is the *manifest's* release (`orchestrator._release_env_for`: the
manifest's `env_allowlist` resolved from the host), never the row's `env_for`; the row's allowlist would gate
nothing on that path. A manifest that names `NODE_OPTIONS` (not in `RESERVED_CHILD_ENV`) would let `--require` /
`--import` load code before the pinned entry's body; `CLAUDE_CODE_EXECUTABLE` redirects the Claude CLI the bridge
spawns. The launch seam now refuses such a release for bridge rows (`ACP_BRIDGE_ENV_UNLISTED`, tested on both doors —
`aa87a79c`), so the hole is closed at launch; what the registration-time check adds is *when* the operator finds out.

**Risk / scope.** Small: one refusal branch in a scope-locked file that is byte-identical to main today
(`git diff origin/main -- src/paa/agents/manifest.py` -> empty) — the #311 routing decision deliberately left it
untouched, so it needs its own PR. Touch only bridge rows (`binding.third_party_acp_bridge`); non-bridge rows keep
the manifest's allowlist as their door. Add `tests/agents/test_manifest*.py` cases: a manifest bound to
`claude-agent-acp` with `env_allowlist={"ANTHROPIC_API_KEY"}` registers; with `{"NODE_OPTIONS"}` or
`{"CLAUDE_CODE_EXECUTABLE"}` it refuses by name. Related (separate issue): reserving `NODE_OPTIONS`/`NODE_PATH`
in `RESERVED_CHILD_ENV` affects every node child and is the sandbox owner's call.

## 6. Residual risks for the delta reviewer, and the long-run test

- **The ACP door's window is narrowed, not closed**: the adapter now re-checks immediately before `client.start`; the stretch from that stat to the execve is the residual (an attacker who can write the package directory in those microseconds), named in the row, the ADR and the CHANGELOG. An fd-verified exec is still not worth it (REV #13).
- **The thread/command doors refuse the bridge** (R-006) — kept by ORCH decision; the thread-run door for ACP-kind segments arrives with #303 and the wording says "today". Default routing untouched: `manifest.py` and `test_dispatch.py` are byte-identical to main [RAN `git diff origin/main -- src/paa/agents/manifest.py tests/agents/test_dispatch.py` -> empty].
- **First-line-exact probe**: `verify_installed_version` returns `(stdout + "\n" + stderr).strip()`; the rule reads the first line only, so a node warning on stderr after `0.120.1` is tolerated while any stdout prefix/suffix spelling is refused. On a host where the pinned entry prints a warning to *stdout before* the version the probe would refuse — INFERENCE says it does not (the implementer observed stdout `0.120.1` only); UNVERIFIED on a real install.
- **`CommandSubagentAdapter` records the named pre-spawn refusal as `OUTCOME_UNKNOWN`** (observed) — FINDING posted for the adapter's owner; my test pins only "no launch spec" and the name in the detail.
- **Manifest-time env cross-check still absent** (`_check_binding`): a manifest allowlisting `NODE_OPTIONS` for the bridge registers and is refused only at launch — DEFERRED by ORCH; ticket-ready note in §9. The launch refusal is tested on both adapter doors.
- **Numbers from the reviews not re-derived here** (183 `dist/*.js`, 177 in the closure, 172 unpinned; the five digests = tarball): the row text deliberately carries no such counts; the provenance tests reproduce them on a host with the tarball.
- Long-run: **Source** — the pin's source is the attested tarball (provenance; never re-derived at launch), the manifest is repo-owned and self-checked before use; **Load** — per launch five small hashes + ten stats + one probe, no shared mutable state (identities ride the argv), 100× concurrent launches independent, a half-installed tree refuses in O(5) stats; **Hostile** — padded/uppercase/non-hex/wrong-length digests, padded mode and pin, 11 wrong version spellings, long installed strings (bounded), symlink/directory/absent/unreadable/oversized entry, hostile and oversized `package.json`, broken manifests, unlisted env release, non-exact probe output, replacement before/during/after the probe — each refused by name; **Operability** — refusals name harness, file, observed (bounded), the install line and a hint; roll back = revert these commits (no schema, ledger or state change); **Reversal** — revert the seam commit and 30 tests fail (§3); revert only `exact_pin`'s strip and the spaced-pin test fails; revert only the manifest hoist and five manifest tests fail; revert the row text and three honesty tests fail.
