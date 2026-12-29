<!-- ORCH-DIGEST:START -->
agent: W1-TREV-311 | role: TREV | task: W1-TREV-311 | issue: #311
status: DONE
code_commits: none | files_changed: 1 (this report only)
tests: added 0, changed 0 (reviewer); reviewed PR adds 54 (31 adapter + 23 rows) and edits 2 tests; scoped run: `.venv/bin/python -m pytest tests/acp/test_claude_agent_adapter.py tests/thread/test_harness.py tests/thread/test_harness_rows.py -p no:cacheprovider` in the real worktree -> 142 passed, 3 skipped, 3x identical (no variance)
findings: BLOCKER 0 | MAJOR 2 (R-311-T001 honesty test blind to an overclaiming row = R-001; R-311-T002 R-003 empty/partial identities pass the seam untested) | MINOR 7 (T003 shebang env branch / host-PATH mutant survives; T004 R-005 untested; T005 production ACP door undriven; T006 probe gate weaker than resolver gate; T007 real manifest never exercised, empty manifest -> IndexError; T008 wrong-length digest; T009 identity edges ctime/mid-hash/symlink) | NIT 1 (T010 stale report claims + hygiene)
verdict: APPROVE-WITH-CHANGES (seam and resolver mechanism are well tested — 29 of 40 mutants killed, 4 of them by pre-existing tests; the P1 list must land with the improver: empty + partial identities, behaviour-derived disclosure coverage, host-PATH shebang, the ACP production door, the spaced pin)
ownership_violations: none
deferred_dependencies: none (P3 S39 waits on the DO-LATER #8 manifest cross-check; S37/S36 disclosures wait on the DO NOW row text)
out_of_scope_findings: 2 (pre-existing first-triple probe parser in evals/harnesses.py:127,183 shared with #290's probe work; /var/cache/uv lacks the linkify-it-py wheel so an offline `uv sync` of 2f9408ed fails on this host)
least_confident_about: the shebang positive test S07c assumes `sh` exists under /usr/bin or /bin on the CI image (true on ubuntu-latest; UNVERIFIED here beyond this host) and that ctime coarse-clock behaviour (2 ms, measured on this host's overlay FS) generalises
confidence: high (all 3 test files read in full; fail-before reproduced in a detached scratch worktree; 40 mutations and 37 sketches (43 test cases) executed in scratch against the PR head; 3x flakiness run in the real worktree, left clean at 2f9408ed)
<!-- ORCH-DIGEST:END -->

# W1-TREV-311 · #311 · TEST-quality review (READ-ONLY on source)

Subject: the tests of the pinned Claude Agent ACP bridge — worktree `/home/z/projects/PAA/wt/fix-311-claude-acp-bridge`
(branch `fix/311-claude-code-acp-bridge-pin` @ `2f9408ed`, base `69f76506` = origin/main, 5 commits).

**Fail-before (protocol step 3) — result.** Scratch worktree `/tmp/trev-311/pre` @ origin/main, PR's three test files
copied in, scratch venv (`uv sync --frozen --extra dev --offline`): `test_claude_agent_adapter.py` → collection
error (`ImportError: cannot import name 'claude_agent'`); `test_harness.py` → 2 failed / 17 passed;
`test_harness_rows.py` → 12 failed / 80 passed / 3 skipped, the six padded-version params failing with
`DID NOT RAISE` (the M-2 defect itself). Scratch worktrees removed and `/tmp/trev-311/` deleted afterwards; the real
worktree was never written (FACT).

**Top P1 cases the improver must add** (all validated in scratch on 2f9408ed): empty `identities` `PinnedArgv`
passes `ensure_unchanged` and `prepare` (R-003) · the launched file not among the verified identities passes ·
an interpreter on the operator PATH but not the child PATH is the only untested shebang case (host-PATH mutant
survives) · the ACP production door is never driven with the bridge row (and runs `client.start` with an entry
swapped after `prepare`, unrefused) · a `== X.Y.Z` row refuses a correct install with a false message (R-005) ·
the bypass-path test passes a row claiming "every first-party file is digest-checked" (R-001).

Sections are appended in protocol order: 0 method · 1 test list · 2 per-test table · 3 fail-before proof ·
4 mutation thinking · 5 flakiness (3x) · 6 missing edge cases P1/P2/P3 · 7 honest-verification assertions ·
8 findings · 9 could-not-verify.

Label convention: **FACT** = read in the worktree or reproduced by a command shown here (`[RAN cmd -> result]`);
**INFERENCE** = follows from cited facts but not exercised; **UNVERIFIED** = not checked.
Context given by the launcher and used as-is (not re-derived): R-003 (`PinnedArgv` with EMPTY identities passes
the launch seam unverified), R-005 (resolver does not `.strip()` probe output), R-001 (row `known_bypass_paths`
overclaims what is pinned).

## 0. Method (diff range, files read in context, commands run)

- Blind pass first: full diff `git diff 69f76506..2f9408ed` of `src/paa/acp/claude_agent.py` (new, 408 lines),
  `src/paa/thread/harness.py` (+100: validator line 540, `_claude_agent_acp_argv`, the `CLAUDE_AGENT_ACP` row,
  registry entry), `src/paa/thread/harness_runner.py` (+120: `_Identity`, `file_identity`, `PinnedArgv`,
  the three `prepare`/`execute` rules), the three test files read in full, plus in context:
  `harness.py:95-108` (regexes), `:385-568` (row + `__post_init__`), `:586-665` (`verify_installed_version`),
  `evals/harnesses.py:127-203` (`parse_reported_version` / `version_in_range`), pre-existing
  `tests/thread/test_harness_rows.py:289-400` (`TestTheLaunchTimeVerificationGate`, `TestThirdPartyAcpBridgePinning`),
  `tests/thread/test_harness_runner.py:252-313`, `tests/thread/test_harness_version_probe.py`.
- Launcher context used as given: R-003, R-001 and "R-005" — NOTE (FACT, discrepancy): the REV report's R-311-005 is
  *not* about probe-output `.strip()`; it is the validator/resolver disagreement on `== X.Y.Z` (a correct install
  refused as "outside the pinned range"). The probe output IS stripped — `harness.py:627`
  `output = (result.stdout + "\n" + result.stderr).strip()` (pre-existing, unchanged by this PR). I judge both
  readings below (§4 M-version, §6 probe-whitespace row).
- Scratch: worktrees `/tmp/trev-311/pre` (detached @ origin/main 69f76506) and `/tmp/trev-311/post` (detached @
  2f9408ed, for cheap mutations), venvs via `uv sync --frozen --extra dev --offline -q` (warm cache, no network;
  `[RAN -> 2.9 s, exit 0]`). Only the PR's three test files were copied into `pre`. Real worktree untouched
  (`git status --short` empty before and after; HEAD 2f9408ed).

## 1. Tests added / changed (`git diff origin/main..HEAD --stat -- tests/`)

```
 tests/acp/test_claude_agent_adapter.py | 406 +++++++++++ (new)
 tests/thread/test_harness.py           |   4 +-
 tests/thread/test_harness_rows.py     | 132 ++++++++-
 3 files changed, 538 insertions(+), 4 deletions(-)
```
No `harness_runner` test file changed (`tests/thread/test_harness_runner.py` is byte-identical to main) — the
seam's new rules are tested only from `tests/acp/test_claude_agent_adapter.py::TestTheLaunchSeam`. (FACT)

## 3. Fail-before proof (PR test files copied into `/tmp/trev-311/pre` @ origin/main; scratch venv; `-p no:cacheprovider`)

- `tests/acp/test_claude_agent_adapter.py` → **collection error**: `ImportError: cannot import name 'claude_agent'
  from 'paa.acp'` (file line 28). All 41 of its tests are un-runnable on pre-fix code — the resolver, `PinnedArgv`,
  the seam rules and the `PinnedArgv` re-check do not exist on main. (FACT) This is the expected fail-before for the
  load-bearing tests, but it is a *coarse* one: a single missing import fails the whole file, so it cannot by itself
  show that any individual test would fail against a *partial* fix (that is what the mutation runs in §4 are for).
- `tests/thread/test_harness.py` → **2 failed, 17 passed** (`[RAN]`): `test_ships_the_three_fakes_plus_the_four_real_rows`,
  `test_unknown_name_is_a_refusal_naming_the_options` (the row does not exist); the 17 others pass (pre-existing behaviour).
- `tests/thread/test_harness_rows.py` → **12 failed, 80 passed, 3 skipped** (`[RAN]`). The 12:
  `TestTheRealRowsExist::{test_the_registry_holds_the_real_rows_and_the_bridge_beside_the_fakes,
  test_a_genuinely_unknown_name_still_refuses_naming_everything}` (row absent),
  `TestTheClaudeAgentAcpBridgeRow::{test_the_row_pins_the_package_the_operator_selected,
  test_the_bypass_paths_name_what_the_pin_does_not_cover, test_the_bridge_is_not_a_shipped_subagent_target,
  test_the_row_resolves_only_through_its_pinned_resolver}` (row absent), and
  `test_a_padded_version_range_is_refused_for_bridge_rows[all 6 params]` — these six fail for the *right* reason,
  the M-2 defect itself: `Failed: DID NOT RAISE ThreadError` (main's validator `.strip()`s the pin). That
  reproduces the implementer's sharper fail-before independently. Everything else passes on main — notably the
  padded-digest (8), padded-mode (4) and `== 1.2.3` constructs tests: they pin **pre-existing** validator
  behaviour, not this PR's change (FACT). 3 pre-existing skips (installed vendor CLIs absent on this host).
- Fail-before is "by row absence" for the five row tests: the failure reason read is
  `ThreadError: unknown harness 'claude-agent-acp' (known=(…6 names…))`. So none of the rows tests distinguishes
  "row present and honest" from "row present and overclaiming" — the text tests are shown by mutation in §4 to pass
  against a false row. See §7.

## 2. Per-test table (blind pass — behaviour asserted? fails without fix? deterministic/isolated? over-mocked?)

Legend — **B**: asserts behaviour with specific values; **F**: fails without the fix (from §3, or by mutation in §4);
**D**: deterministic + isolated (no sleep / clock / random / order / shared mutable state / network);
**M**: mocking judgement. Baseline on the PR head: 142 passed, 3 skipped (`[RAN scratch post]`).

### 2a. `tests/acp/test_claude_agent_adapter.py` (new, 31 tests)

Fixture: `installed` builds a synthetic npm tree under `tmp_path` (five files, `package.json` with the REAL row's
name and pin, `bin/claude-agent-acp` symlink → `dist/index.js`), sets `PATH` to its own `bin`, and **replaces
`bridge.ENTRY_FILES` with the digests of the synthetic bytes**. Consequence (FACT): the five real manifest digests
never execute in any test; what is tested is the mechanism, not the manifest (the module docstring says so).

| Test | B | F | D | M | Notes / mutation that kills or survives |
|---|---|---|---|---|---|
| `test_the_right_pin_resolves_the_real_entry_once` | Y (`argv == (realpath'd entry,)`, 5 relative names, name, version, `ensure_unchanged` clean) | collection-err on main | Y | n/a | kills M02, M07, M14. `str(installed/…)` vs a `resolve()`d path — breaks on a host whose `tmp_path` is a symlink (macOS `/tmp`); NIT: compare against `.resolve()` |
| `…_refuses_before_any_file_is_read_when_unverified` | Y (`HARNESS_FACTS_UNVERIFIED`, tree made unreadable first) | collection-err | Y | registry row replaced via `monkeypatch.setitem` (collaborator state, fine) | proves ORDER, kills M15 |
| `…_absent_from_path_is_refused_with_the_install_line` | Y (`details.binary`, exact hint) | collection-err | Y | fine | — |
| `…_version_other_than_the_exact_pin_is_refused[4]` | Y (`observed`, `version_range`, `harness`) | collection-err | Y | fine | kills M01 only through `[0.120.1-preview.1]`; `[v0.120.1]`, `[0.120.01]`, `[0.120.1.0]` absent (S08, P2) |
| `…_another_package_at_the_same_path_is_refused_by_name` | Y (`"belongs to package 'evil-scope/…'"`) | collection-err | Y | fine | kills M03 |
| `…_replaced_entry…_its_bytes_never_enter_the_refusal` | Y (sentinel absent from message/str/details) | collection-err | Y | fine | good hostile-output test |
| `…_modified_dependency_file_is_refused_by_its_own_name` | Y (`dist/serve.js does not match`) | collection-err | Y | fine | kills M06 |
| `…_absent_entry_file`, `…_directory_in_place_of_an_entry_file`, `…_oversized_entry_file` | Y (`is absent`/`not a regular file`/`larger than`, `entry_file`) | collection-err | Y | fine | kill M13, M17; 1 MiB boundary itself untested (S18) |
| `…_unreadable_entry_file_is_refused_by_name` | Y (`cannot be read`, `error_type == PermissionError`) | collection-err | Y | honest skip `geteuid()==0` | under root the `OSError→cannot be read` branch runs nowhere (P3: root-proof variant) |
| `…_shim_pointing_elsewhere_inside_the_package_is_refused` | Y (`is not the package's pinned entry`) | collection-err | Y | fine | kills M14 |
| `…_tree_without_a_package_json`, `…_hostile_package_json[5]`, `…_oversized_package_json` | Y (message per case, `65536`) | collection-err | Y | fine | 64 KiB boundary untested (S18b) |
| `…_interpreter_missing_from_the_sandbox_path…` | Y (`interpreter`, `child_path`) | collection-err | Y | fixture shebang is ABSOLUTE (`#!{sys.executable}`), so the `env` branch has no positive test and the HOST-PATH mutation M09 **survives** (S06/S07c, P1) |
| `…_entry_without_a_shebang_is_refused` | Y | collection-err | Y | fine | kills M10, M11 |
| `…_pinned_argv_refuses_a_file_replaced_after_the_check` | Y (`ACP_BRIDGE_REPLACED…managed-policy.js`) | collection-err | Y | fine | kills M25 (size-based, deterministic) |
| `TestTheLaunchSeam::…_probes_the_resolved_entry_with_no_forwarded_credential` | Y (`env == {}` on the probe, key kept on launch, `(entry,"--version")`) | collection-err | Y | `_StubSandbox(Sandbox)` is a typed collaborator double — contract enforced | kills M22, M28, M41 |
| `…_probes_even_when_the_probe_is_switched_off` | Y (`len(specs) == 1`) | collection-err | Y | fine | kills M21 |
| `…_file_replaced_during_the_probe_refuses_before_anything_returns` | Y | collection-err | Y | the stub's `run()` rewrites the file: deterministic interleaving | kills M23 |
| `…_file_replaced_after_prepare_refuses_at_execute` | Y (+ `specs == 1`: no launch spec) | collection-err | Y | fine | kills M24 — but `execute` is NOT the bridge's production door (R-311-002; S15/S25) |
| `…_bridge_row_with_a_bare_argv_is_refused_before_any_probe` | Y (`specs == []`) | collection-err | Y | fine | kills M20 |
| `…_non_bridge_row_is_untouched_by_the_seam` | Y | n/a (pins pre-existing behaviour of other rows) | Y | fine | kills M29 |

### 2b. `tests/thread/test_harness_rows.py` (new `TestTheClaudeAgentAcpBridgeRow`, 23 tests; 2 tests edited)

| Test | B | F | D | Notes |
|---|---|---|---|---|
| `test_the_row_pins_the_package_the_operator_selected` | Y — every field a literal (name, `==0.120.1`, tarball sha256 + shape regex, `interactive`, `T1`, `verified`, `2026-12-29`, `--version`, allowlist, `host_path_argv`) | row-absent | Y | drift detector between two literals; kills M42. Cannot say whether the literals are TRUE (see §7) |
| `test_the_bypass_paths_name_what_the_pin_does_not_cover` | **N** — substring presence only (`"node_modules/"`, `"not pinned"`, …) | row-absent | Y | **survives M40**: the row may claim "every first-party file is digest-checked" and the test passes (FACT, `[RAN]` 142 passed). This is the R-001 hole (§7) |
| `test_the_bridge_is_not_a_shipped_subagent_target` | Y | row-absent | Y | pins the ORCH routing decision |
| `test_the_row_resolves_only_through_its_pinned_resolver` | Y (`ACP_BRIDGE_UNAVAILABLE`, exact hint, `harness`) | row-absent | Y | with `PATH=""`; good |
| `…_padded_uppercase_or_non_hex_digest_is_refused[8]` | Y | **passes on main** (pre-existing validator) | Y | kills M30; uppercase-hex also killed by the PRE-EXISTING `TestThirdPartyAcpBridgePinning[sha256:AAAA…]`; **63-hex survives (M32)** |
| `…_padded_or_relabelled_approval_mode_is_refused[4]` | Y | passes on main | Y | kills M35, M36 |
| `…_padded_version_range_is_refused_for_bridge_rows[6]` | Y | **fails on main for the right reason** (`DID NOT RAISE`) | Y | kills M34 — the one sharp fail-before in the PR |
| `test_the_space_after_the_operator_is_still_the_grammar` | Y | passes on main | Y | enshrines `== 1.2.3` as constructible while the resolver cannot satisfy it (R-311-005); no test drives the resolver with such a row → M18 survives |

### 2c. `tests/thread/test_harness.py` (2 assertions edited)
`known_harnesses()` sorted tuple gains `"claude-agent-acp"` first; the unknown-name refusal lists it. Literal
snapshots, deterministic; fail on main by row absence. Fine.

### 2d. Mocking, tagging, hygiene summary
- Unit under test never mocked. Two data substitutions: `ENTRY_FILES` (manifest, the one input the tree cannot
  derive) and `_REGISTRY` rows (collaborator state, restored by `monkeypatch`). Sandbox is a typed double.
- Skips: 1 named honest skip (root + mode-000) — on this host (uid 1001) the test RUNS. No xfail, no hides.
- No sleeps, no wall-clock, no random, no network, no session-scoped state. (FACT)
- Ruff/mypy on the tests not re-run by me (REV reports 0; gate file says ruff/mypy clean).

## 4. Mutation thinking (run in `/tmp/trev-311/post` @ 2f9408ed, one exact-string mutation at a time, file restored from the real worktree after each run; `[RAN]`)

"caught" = at least one of the PR's tests fails under the mutation.

| # | Mutation | Where | Caught? | By |
|---|---|---|---|---|
| M01 | version compare → evals parser (first X.Y.Z triple) | resolver :306 | **caught** | `…[0.120.1-preview.1]` only |
| M02 | version compare dropped | resolver | caught | `…[0.120.0]` |
| M03 | name compare scope-insensitive (basename) | resolver :297 | caught | `…another_package…` |
| M04 | `hmac.compare_digest` → `==` | resolver :388 | **not caught** (behaviour-identical; timing only — inherent) | — |
| M05 | digest compared on first 32 hex only | resolver | **not caught** (needs a 2^128 prefix collision; inherent) | — |
| M06 | digest compared for `dist/index.js` only | resolver | caught | `…modified_dependency_file…` |
| M07 | spawn the shim instead of the realpath'd entry | resolver :402 | caught | `…right_pin…` |
| M08 | resolver's mid-hash identity check neutralised | resolver :367 | **not caught** | sketch S08b kills it |
| M09 | shebang `which()` on the HOST PATH, not `child_search_path()` | resolver :254 | **not caught** | sketch S06 kills it |
| M10 | shebang check skipped | resolver :400 | caught | `…interpreter_missing…` |
| M11 | `_ENV_SHEBANG = ()` (env form falls to the absolute branch) | resolver :118 | caught | `…interpreter_missing…` |
| M12 | manifest digest-shape self-check dropped | resolver :348 | **not caught** | sketch S10 kills it |
| M13 | `S_ISREG` check dropped | resolver | caught | `…directory_in_place…` |
| M14 | decoy-entry check dropped | resolver :318 | caught | `…shim_pointing_elsewhere…` |
| M15 | `require_verified=True` dropped | resolver :272 | caught | `…refuses_before_any_file…` |
| M16 | bridge-pin sanity check dropped | resolver :280 | **not caught** (fail-closed anyway: name/version compare still run; `package_name=None` cannot construct) | sketch S12 |
| M17 | entry size cap ×10^9 | resolver | caught | `…oversized_entry…` |
| M18 | R-311-005: resolver with/without `.strip()` | resolver :306 | **not caught either way** (31 passed, 31 passed) | no test drives a `== X.Y.Z` row through the resolver |
| M20 | bare-argv gate removed | runner :227 | caught | `…bare_argv…` |
| M21 | mandatory probe dropped | runner :237 | caught | `…probe_is_switched_off` |
| M22 | probe carries the launch env | runner :239 | caught | `…no_forwarded_credential` |
| M23 | post-probe `ensure_unchanged` removed | runner :245 | caught | `…replaced_during_the_probe` |
| M24 | `execute` re-check removed | runner :261 | caught | `…refuses_at_execute` |
| M25 | `ensure_unchanged` checks `identities[:1]` | runner :127 | caught | `…replaced_after_the_check` (serve.js is index 4) |
| M26 | identity drops `ctime_ns` | runner :63 | **not caught** | sketch S04 kills it |
| M27 | `file_identity` follows symlinks | runner :60 | **not caught** — and **not cleanly killable**: on this host a rename/unlink of the original inode bumps its `ctime` (coarse ~2 ms clock), so the swapped-link case is refused under the mutation too except inside the same tick (`[RAN probe]`: ctime 71605→741603 on rename). S03a is still worth adding as a behaviour pin (mode/ino differ deterministically with `follow_symlinks=False`) | |
| M28 | `PreparedHarness.argv` downgraded to `tuple(argv)` | runner | caught | `…no_forwarded_credential` (`isinstance`) |
| M29 | bare-argv gate applied to ALL rows | runner | caught | `…non_bridge_row_is_untouched` |
| M30 | digest regex `.search` instead of `.fullmatch` | validator :510 | caught | `…[ sha256:…]` |
| M31 | digest hex `[0-9a-fA-F]` | validator :108 | caught | pre-existing `[sha256:AAAA…]` |
| M32 | sha256 length `{63,64}` | validator :108 | **not caught** | P2 param (63/65 hex) |
| M33 | `re.I` on the digest regex | validator | caught | pre-existing |
| M34 | M-2 reverted (`.strip()` back) | validator :540 | caught | all 6 padded params (reproduced on main in §3) |
| M35 / M36 | mode `.strip()` / `.lower()` | validator :520 | caught | `[ interactive]` / `[Interactive]` |
| M37 | bridge may omit `approval_mode` | validator :554 | caught | pre-existing `test_missing_approval_mode_is_refused` |
| M38 | pin regex accepts `>=`/`<=` | validator :105 | caught | pre-existing `[>=1.2.3]` |
| M40 | row claims "every first-party file is digest-checked" | row text | **not caught** (142 passed) | R-001 — §7 |
| M41 | row `version_args=("--version","--debug")` | row | caught | `…no_forwarded_credential` + rows literal |
| M42 | row `verified_at` moved a day | row | caught | rows literal |

Score: 29 caught (M31, M33, M37, M38 — 4 — by PRE-EXISTING tests), 11 not caught (M04, M05 inherent; M08, M09, M12, M16,
M18, M26, M27, M32, M40 actionable → §6). The seam (bare argv, mandatory probe, env-free probe, both re-checks, gate scoped to
bridge rows) is **well covered**: every plausible seam mutation died. The resolver's *tail* (manifest self-check,
mid-hash identity, shebang on the child PATH) and the *row text* are not.

## 5. Flakiness — 3× read-only in the real worktree

`[RAN cd real worktree; PYTHONDONTWRITEBYTECODE=1; .venv/bin/python -m pytest tests/acp/test_claude_agent_adapter.py
tests/thread/test_harness.py tests/thread/test_harness_rows.py -p no:cacheprovider --basetemp=/tmp/trev-311/pytest-real]`
→ run 1 `142 passed, 3 skipped in 0.68s` · run 2 `142 passed, 3 skipped in 0.56s` · run 3 `142 passed, 3
skipped in 0.56s`. **No variance** (FACT). `git status --short` empty before and after; HEAD 2f9408ed; no
`.pytest_cache` created. The 3 skips are pre-existing vendor-binary skips in `test_harness_rows.py`; the root-only
skip of the unreadable test did not fire (uid 1001). Slowest test 0.02 s. The ctime-coincidence hazard that could
make an identity test flaky was measured only for my own sketches (S04 — see the note in 9b), not observed in the
PR's tests: every PR replacement test changes the file's SIZE, which the identity compares exactly. (FACT)

## 6. Missing edge cases — prioritised (P1 must add · P2 should add · P3)

Every sketch below was RUN in the scratch copy of the PR head (`/tmp/trev-311/post`, 32 sketches passed; honesty
sketches 5 passed / 4 failed exactly where a fix is pending). "fails today" = the sketch's assertion fails on
2f9408ed and passes once the named change lands; "passes today" = it pins behaviour the code already has. Sketches
live in the adapter test file next to the existing fixtures (`installed`, `_StubSandbox`, `_request`) unless stated.

### P1 — must add

**P1-A · `PinnedArgv` with EMPTY identities passes the seam (R-003)** — FACT: `ensure_unchanged()` returns `None`
and `prepare` returns a `PinnedArgv` after probing `("/bin/true","--version")` (S01a, S01b). The improver's 3-line
fix MUST land with these two tests.

| Case | Today | After fix |
|---|---|---|
| `PinnedArgv(("/bin/sh",), identities=())` → `ensure_unchanged()` | passes | `ACP_BRIDGE_UNPINNED` |
| bridge row whose factory returns that argv → `prepare` | probe runs, returns | refused, `sandbox.specs == []` (put the gate next to the `isinstance` gate so it costs no probe) |

```python
def test_a_pinned_argv_with_no_verified_file_is_refused(self, tmp_path: Path) -> None:
    argv = PinnedArgv(("/bin/sh",), harness=BINDING, package_root=tmp_path, identities=(),
                      package_name="x", package_version="0.120.1")
    with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED.*no verified file"):
        argv.ensure_unchanged()

async def test_a_bridge_row_whose_pinned_argv_verified_nothing_is_refused_before_any_probe(
    self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    row = get_binding(BINDING)
    def _factory(context: BindingContext) -> PinnedArgv:
        return PinnedArgv(("/bin/true",), harness=row.name, package_root=tmp_path, identities=(),
                          package_name=str(row.package_name), package_version="0.120.1")
    monkeypatch.setitem(harness_module._REGISTRY, BINDING, replace(row, argv_factory=_factory))
    sandbox = _StubSandbox()
    with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED"):
        await HarnessRunner(sandbox=sandbox).prepare(_request(tmp_path))
    assert sandbox.specs == []  # refused before the version probe
```

**P1-B · PARTIALLY-filled identities — the launched file is not one of the verified files** — FACT: passes today
(S02). The seam cannot know a resolver's manifest, but it CAN know this one fact: the file it is about to launch
must be among the files the resolver claims to have hashed. Proposed rule (2 lines in `prepare`): refuse unless
`Path(argv[0]) == package_root / identities[i][0]` for some `i`. The real resolver satisfies it (its decoy-entry
check makes `argv[0] == package_root / ENTRY_FILES[0][0]`). The resolver side is already pinned
(`test_the_right_pin…` asserts the five relative names), so this is the seam-level guard for #303's resolver.

```python
async def test_a_pinned_argv_whose_launched_file_was_not_verified_is_refused(self, installed, tmp_path, monkeypatch):
    row = get_binding(BINDING)
    def _factory(context: BindingContext) -> PinnedArgv:   # verified serve.js only, launches index.js
        return PinnedArgv((str(installed / "dist/index.js"),), harness=row.name, package_root=installed,
                          identities=(("dist/serve.js", file_identity(installed / "dist/serve.js")),),
                          package_name=str(row.package_name), package_version="0.120.1")
    monkeypatch.setitem(harness_module._REGISTRY, BINDING, replace(row, argv_factory=_factory))
    sandbox = _StubSandbox()
    with pytest.raises(ThreadError, match="ACP_BRIDGE_UNPINNED.*launched file"):
        await HarnessRunner(sandbox=sandbox).prepare(_request(tmp_path))
    assert sandbox.specs == []
```

**P1-C · Honest-verification: pin the row text to what the code checks** (see §7 for the full design). The
four behaviour-derived disclosure tests: S30a/b (unpinned first-party files → R-001), S36 (manifest env gate on the
ACP door → R-004), S37 (residual window → R-002), S35 (count binding). S30b/S36/S37 FAIL today and pass once the
DO NOW text fixes land; M40 is the fail-before for the polarity check.

**P1-D · Shebang interpreter: the `env` branch has no positive test and the HOST-PATH mutant survives (M09).**

| Case | Today | Pins |
|---|---|---|
| `#!/usr/bin/env X` where X is on the fixture (operator) PATH but not on `/usr/local/bin:/usr/bin:/bin` | refused `not on the sandbox child PATH` (S06) | kills M09 — the operationally real case (`~/.nvm` node) |
| `#!/nonexistent/dir/node` (absolute, absent) | refused (S07) | the absolute branch's negative |
| `#!/usr/bin/env` (no interpreter) | refused `env with no interpreter` (S07b) | the `len(program) < 2` branch |
| `#!/usr/bin/env sh` (positive, `sh` is on the child PATH on POSIX CI) | resolves (S07c) | kills M09 too |

```python
def test_an_interpreter_on_the_operator_path_but_not_the_child_path_is_refused(self, installed, monkeypatch):
    text = "#!/usr/bin/env trev-fake-node\nconsole.log('x')\n"
    (installed / "dist/index.js").write_text(text, encoding="utf-8")
    manifest = dict(bridge.ENTRY_FILES); manifest["dist/index.js"] = _sha256(text)
    monkeypatch.setattr(bridge, "ENTRY_FILES", tuple(manifest.items()))
    fake = installed.parents[3] / "bin" / "trev-fake-node"          # the fixture's PATH dir
    fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8"); fake.chmod(0o755)
    assert shutil.which("trev-fake-node") is not None               # it IS resolvable on the operator PATH
    with pytest.raises(ThreadError, match="not on the sandbox child PATH") as refused:
        bridge.resolve_claude_agent_acp_command()
    assert refused.value.details["interpreter"] == "trev-fake-node"
    assert refused.value.details["child_path"] == "/usr/local/bin:/usr/bin:/bin"

def test_the_env_form_resolves_when_the_interpreter_is_on_the_child_path(self, installed, monkeypatch):
    text = "#!/usr/bin/env sh\nconsole.log('x')\n"                   # sh lives under /bin or /usr/bin on the CI image
    ...same manifest substitution...
    assert bridge.resolve_claude_agent_acp_command()[0] == str(installed / "dist/index.js")
```

**P1-E · The bridge's PRODUCTION door is never driven with a bridge row.** All seam tests call `prepare`/`execute`
directly; the ACP adapter's path (`AcpSubagentAdapter.invoke` → `prepare` → `client.start`) is exercised with the
bridge only indirectly (a pre-existing probe-mismatch test uses a non-bridge row). S15 proves the chain that
actually runs: the client factory receives the REAL entry (not the shim), the probe runs on it, env-free.

```python
async def test_the_acp_door_hands_the_client_the_resolved_real_entry(self, installed, tmp_path):
    from paa.agents.acp_adapter import AcpSubagentAdapter
    from paa.agents.invocation import AdapterKind
    from paa.coder.permissions import ToolPermissionPolicy
    from tests.thread.test_harness_runner import _FakeAcpClient, _sample_ctx, _sample_manifest
    seen: list[tuple[str, ...]] = []
    def factory(argv): seen.append(tuple(argv)); return _FakeAcpClient()
    sandbox = _StubSandbox()
    adapter = AcpSubagentAdapter(sandbox=sandbox, policy=ToolPermissionPolicy(), client_factory=factory)
    ctx = replace(_sample_ctx(AdapterKind.ACP, tmp_path),
                  manifest=replace(_sample_manifest(AdapterKind.ACP), binding_id=BINDING,
                                   env_allowlist=frozenset({"ANTHROPIC_API_KEY"})),
                  env_release={"ANTHROPIC_API_KEY": "test-anthropic-key"})
    await adapter.invoke(ctx)
    assert seen == [(str(installed / "dist/index.js"),)]
    assert sandbox.specs[0].command == (str(installed / "dist/index.js"), "--version")
    assert sandbox.specs[0].env == {}
```
(The helper lives in `tests/thread/test_harness_runner.py`; either import it or give `tests/acp/conftest.py` the
two tiny builders — the improver's call. The fake key `test-anthropic-key` is the value the existing test uses.)

**P1-F · R-311-005: validator and resolver disagree on `== X.Y.Z`** — FACT (S38): a row `version_range="== 0.120.1"`
against a CORRECT install refuses `ACP_BRIDGE_PIN_MISMATCH: … version 0.120.1 is outside the pinned range` with the
hint `npm i -g @agentclientprotocol/claude-agent-acp@ 0.120.1` (a space in the install line). No test drives the
resolver with such a row (M18 invisible). `test_the_space_after_the_operator_is_still_the_grammar` enshrines the
spelling as constructible without ever running it. Whichever way the REV's one-token fix goes, add:

```python
def test_the_spaced_pin_resolves_a_correct_install(self, installed, monkeypatch):
    row = get_binding(BINDING)
    monkeypatch.setitem(harness_module._REGISTRY, BINDING, replace(row, version_range="== 0.120.1"))
    argv = bridge.resolve_claude_agent_acp_command()          # fails today with the false "outside the pinned range"
    assert argv.package_version == "0.120.1"
```

### P2 — should add

**P2-A · wrong version spellings (make M01 die by seven params, not one).** All refused today by string equality;
a parser-based compare would admit them.

| `package.json` version | Today |
|---|---|
| `v0.120.1` · `0.120.01` · `0.120.1.0` · `0.120.10` · `" 0.120.1"` · `"0.120.1\n"` · `"0.120.1\u00a0"` | `outside the pinned range` (S08, 7/7) |

Add them to the `version` param list of `test_a_version_other_than_the_exact_pin_is_refused`.
**Wrong package with the right version:** add the deprecated predecessor the issue names —
`@zed-industries/claude-code-acp@0.120.1` → `belongs to package '@zed-industries/claude-code-acp'` (S09, refused today).

**P2-B · validator wrong lengths (M32 survives) and the deprecated digest spellings.**
`"sha256:"+"0"*63`, `"sha256:"+"0"*65`, `"sha512:"+"a"*127`, `"sha512:"+"a"*129`, `"sha256:"+"A"*64` (the last is
caught only by the PRE-EXISTING class) → all refused today; add to the new param list so the new class stands alone.

**P2-C · identity re-check edges.** All refused today; each kills a surviving mutant.

| Case | Sketch | Kills |
|---|---|---|
| same-size in-place rewrite, `mtime` restored by `utime` (only `ctime` moves) | S04 | M26 |
| pinned file replaced by a symlink (to its own moved bytes) | S03a | pins behaviour; see the M27 note |
| a file swapped WHILE the resolver hashes it (same digest, identity moved) | S08b | M08 |
| a pinned file that vanished after the check | S22 (`vanished`) | — |

S04 needs one care: `ctime` is a coarse clock here (2 ms steps, `[RAN probe]`), so a write in the same tick as the
capture is invisible. Wait for the tick, bounded, instead of sleeping: `while os.stat(victim).st_ctime_ns == captured:
os.utime(victim, None)` with a monotonic deadline, then rewrite and restore `mtime`. 40/40 stable without it, but the
wait makes it deterministic by construction.
S08b injects the race at the only deterministic point — the hashing helper — by calling the real one and then
appending a byte to the file (size moves, so the identity changes on any clock): acceptable because the logic under
test (the before/after compare) is NOT mocked. Expected: `changed while it was being hashed`, `entry_file ==
"dist/index.js"`.

**P2-D · the real manifest is never exercised by any test** (every resolver test substitutes `ENTRY_FILES`).

| Case | Today | Sketch |
|---|---|---|
| shape of the shipped `ENTRY_FILES`: ≥1 entry, distinct relatives, first is `dist/index.js`, each digest `[0-9a-f]{64}`, relative, no `..`, no `\`, no trailing `/` | holds (S16) | S16 — the only test that reads the real digests |
| duplicated relative path in the manifest | accepted, hashed twice | S16's `len(set(relatives)) == len(relatives)` pins the invariant |
| manifest digest malformed (`"SHA256:"+"0"*64`) | `ACP_BRIDGE_UNPINNED … malformed digest` (S10) | kills M12 |
| EMPTY manifest | **`IndexError`** — an unnamed crash, not a `ThreadError` (S11, FACT) | 2-line code fix (`if not ENTRY_FILES: raise ThreadError("ACP_BRIDGE_UNPINNED…")`) + test |
| half-pinned row (`third_party_acp_bridge=False` registered under the name) | `ACP_BRIDGE_UNPINNED: the bridge row does not carry a package pin` (S12) | kills M16 (fail-closed anyway, low value) |

**P2-E · the mandatory probe's own fail-closed paths for a bridge row** (today all refused, S14/S20):
wrong version printed (`0.120.2` → `outside the verified range`), non-zero exit (127 → `exited unsuccessfully`),
timeout (`timed out`), no triple (`--help text` → `no parseable version`), surrounding whitespace
(`"  0.120.1 \r\n\t"`, `"\n0.120.1\n"` → pass, S20). Decide and pin S13 (§7c): a probe that prints
`0.120.1-preview.1`, `v0.120.1`, `0.120.01` or `0.120.1.0` PASSES `prepare` today because `verify_installed_version`
takes the first `X.Y.Z` triple (`evals/harnesses.py:127,183`; `harness.py:627,639-650`).

**P2-F · size boundaries.** Entry file of exactly 1 MiB accepted (S18, passes), 1 MiB + 1 refused (already tested);
`package.json` of exactly 65,536 B accepted and 65,537 refused (S18b; the PR tests only 70,000 → refused).

**P2-G · tarball-vs-installed: bind the provenance to something checkable.** `package_digest` is never read at
launch (provenance only — stated). The rows test compares one literal with another; a wrong digest in BOTH places
passes. Three cheap bindings:
1. S33: `verified_at` is an ISO date and appears verbatim in the row's "Verification record, <date>" comment and in
   `claude_agent.py`'s "Derived <date>" comment (`inspect.getsource`) — a re-derivation that updates one place fails.
2. S35: the number word in the disclosure equals `len(ENTRY_FILES)` ("five entry files").
3. A provenance test gated on a local tarball, skipped by name otherwise (the repo's server-gated convention):
   `TARBALL = os.environ.get("PAA_TEST_CLAUDE_AGENT_TARBALL")`; `@pytest.mark.skipif(not TARBALL, reason="needs the
   attested tarball locally (never downloaded by the suite)")`; then `sha256sum(file) == row.package_digest.removeprefix("sha256:")`
   and, for each `ENTRY_FILES` pair, `sha256(tar.extractfile("package/"+rel)) == digest` via `tarfile` (no
   subprocess). The implementer's scratch tarball is gone (`/tmp/impl-311` absent, FACT) so I could not run it; it is
   UNVERIFIED but mechanical. The five digests against the attested tarball are FACT only via the REV report (§6).

### P3
- S39 (deferred to the DO-LATER #8 fix): a manifest bound to the bridge that allowlists `CLAUDE_CODE_EXECUTABLE` /
  `NODE_OPTIONS` → today the ACP door RELEASES both into `client.start`'s env while the probe stays `{}` (FACT, S39).
  Once `_check_binding` cross-checks the row allowlist, the test asserts refusal by name.
- S25 (do not add as a passing test): the ACP door ran `client.start` with the entry swapped between `prepare` and
  `client.start` with no refusal (FACT) — R-311-002's window, to be disclosed (S37), not pinned.
- Root-proof variant of the unreadable test (the `OSError → cannot be read` branch runs nowhere under root).
- Sentinel assertion on `package.json` strings: a hostile `name`/`version` flows unbounded into `details`
  (`observed_package`, `observed`; R-311-007) — the sentinel test covers only entry bytes.
- Portability: `assert argv == (str((installed / "dist/index.js").resolve()),)` (a symlinked `tmp_path` on macOS).
- Two interleaved `prepare`s on one tree both succeed (identities travel with the argv; no shared state) and
  `resolve()` twice yields equal argv (idempotence).

## 7. Honest-verification assertions — pinning `verified` / `verified_at` / `approval_mode` / `known_bypass_paths` to what the code checks

What is true today (FACT unless labelled):
- `verified=True`, `verified_at="2026-12-29"`: the only assertion is literal equality with a second literal in the
  test. It detects drift between two copies, not truth. The date is consistent in all three places (S33 passes).
- `approval_mode="interactive"`: literal-equality only. Nothing in PAA enforces a mode; the argv the resolver returns
  carries no flag (S32: `argv == (entry,)`), and the row says "cannot enforce it" — true.
- `known_bypass_paths`: substring presence for seven surfaces. It survives a row that claims "every first-party file
  is digest-checked" (M40, `[RAN]` 142 passed). It cannot fail on an overclaim, which is the failure mode the brief
  defines for this issue.

Proposed design (each line is a test; behaviour first, then the disclosure it obliges):
1. **Behaviour-derived disclosure coverage.** For each surface the resolver demonstrably does NOT check, the row
   MUST carry a sentence naming it with a NEGATION. Run the behaviour with the real resolver against the fixture, then
   assert the sentence — so the disclosure obligation follows the code: if the code starts enforcing (a wider
   manifest, a pinned shim), the behaviour half flips and forces the text to be re-read.
   - S30: write `dist/utils.js` (a first-party file outside the five) with hostile bytes → `resolve()` passes
     (S30a) → assert a sentence containing `first-party` also contains `not digest-checked|unpinned` (S30b FAILS
     today = R-001).
   - S31: `node_modules/zod/index.js` hostile → passes → `node_modules/… not PAA's` (passes today).
   - S05 (shim retargeted after resolve, argv unchanged and `ensure_unchanged()` clean) → `… shim … not pinned`
     (passes today).
   - S32 (no mode flag in the argv) → `approval_mode in disclosed and "cannot enforce" in disclosed` (passes).
   - S36: the ACP door's env is the MANIFEST's allowlist (S39 FACT) → assert `"manifest"` and `"env_allowlist"`
     named (FAILS today = R-004 DO NOW text).
   - S37: the ACP door's last re-check is the end of `prepare` (S25 FACT) → assert the disclosure names the window
     (`re.search(r"after .*probe", disclosed)` and `"client"`; FAILS today = R-002 DO NOW text).
2. **Polarity regex per surface** (the anti-M40 guard): for every surface token the current test looks up, require a
   negation in the SAME sentence: `("node_modules/", r"not PAA's|not digest-checked")`, `("first-party",
   r"not digest-checked|unpinned")`, `("CLAUDE_CODE_EXECUTABLE", r"never|not")`, `("network", r"unmediated")`,
   `("managed settings", r"not see")`, `("settings.json", r"workspace")`, `("bypassPermissions", r"cannot enforce")`,
   `("not pinned", r"not pinned")`. A rewrite that drops the negation from any of them fails the test.
3. **Constants bound to code**: S35 (`five` ↔ `len(ENTRY_FILES)`), S33 (date in three places), and
   `str(len(ENTRY_FILES))`-or-its number word must also appear in `claude_agent.py`'s module docstring ("five entry
   files") — the three prose sites the REV named (`claude_agent.py:74-104`, `harness.py:921-922`, row text) all
   repeat the count; one test can read all three with `inspect.getsource` and require the same number.
4. **Structural honesty of the field** (from its own docstring "each one sentence"): `known_bypass_paths` non-empty
   for a `verified` bridge row, no `\n`, stripped, and every entry ends with `.`. Do NOT assert "one sentence" by
   splitting on `;` — three current entries legitimately use a semicolon (S34 showed that).
5. **`verified_at`**: ISO date (`date.fromisoformat`) + S33 consistency. A "not in the future" check would be a
   wall-clock assertion — leave it out (AGENTS.md: no wall-clock dependence).
6. **`evidence_tier_cap="T1"`** is already pinned twice (the row literal, and the pre-existing
   `test_the_recorded_row_is_the_one_cap_above_t1` which allows exactly one row above T1).
7. **Overclaim tripwire for the ADR/comment prose** (optional, P3): the REV's quoted overclaims ("the chain that
   decides what runs", "before anything else") live in docstrings; a conventions-style test that greps
   `claude_agent.py` and `harness.py` for those two phrases and fails if they return is cheap and prevents the
   R-001 wording from being reintroduced verbatim.

## 8. Findings (test quality; `R-311-Tnnn`)

- **R-311-T001 [MAJOR] the honesty test cannot fail on an overclaiming row — R-001 is invisible to the suite.**
  Where: `tests/thread/test_harness_rows.py:607-618` (`test_the_bypass_paths_name_what_the_pin_does_not_cover`).
  Evidence: FACT — M40 (`only the five entry files are digest-checked` → `every first-party file is digest-checked`)
  leaves the file at 142 passed; S30a proves the behaviour (an unlisted first-party file passes the resolver) and
  S30b shows nothing in the row names it. Why it matters: the brief's definition of failure is "a row that claims
  more than was verified"; the PR's one test for that surface checks seven substrings, none of which can be false.
  Fix: §7 items 1–3 (P1-C). Fail-before for the new assertions: M40 and S30b/S36/S37 on the current head.
- **R-311-T002 [MAJOR] the seam's attestation is untested at its weak points (R-003 and the launched-file rule).**
  Where: `tests/acp/test_claude_agent_adapter.py:362-389` (only the bare-argv half of the structural rule is tested).
  Evidence: FACT — S01a/S01b/S02 pass `ensure_unchanged` and `prepare` on 2f9408ed. Why: the seam is "what #303
  will reuse"; a second resolver with a bug that yields `identities=()` is waved through and no test would notice.
  Fix: P1-A + P1-B in the same commit as the 3-line hardening.
- **R-311-T003 [MINOR] shebang check: `env` branch has no positive test; the HOST-PATH mutant survives.**
  Where: `tests/acp/test_claude_agent_adapter.py:278-291`. Evidence: FACT — M09 (`shutil.which(interpreter)`
  without `path=child_path`) → 31 passed; the fixture's `#!{sys.executable}` is absolute, and the one negative test's
  interpreter is on no PATH at all. Fix: P1-D (S06/S07/S07b/S07c).
- **R-311-T004 [MINOR] R-311-005 has no test; a test enshrines the spelling without exercising it.**
  Where: `test_harness_rows.py:694-699`. Evidence: FACT — M18 passes either way; S38 shows the false refusal and
  the install hint with a space. Fix: P1-F.
- **R-311-T005 [MINOR] the re-check is tested on a door the bridge does not use; the production door is undriven.**
  Where: `TestTheLaunchSeam` (`…refuses_at_execute`). Evidence: FACT — `AcpSubagentAdapter.invoke` never calls
  `execute` (REV R-002; `acp_adapter.py:249-296`); S15 is the first test of the real chain; S25 shows the window.
  Fix: P1-E; S37 disclosure; S39 deferred to #8.
- **R-311-T006 [MINOR] the probe gate is weaker than the resolver gate and nothing pins either.** Evidence: FACT —
  S13: `-preview.1`, `v0.120.1`, `0.120.01`, `0.120.1.0` printed by the probe pass `prepare` (first-triple parser,
  pre-existing). Reachable only with a wrong manifest digest to begin with (the entry bytes are pinned), so
  defence-in-depth only. Fix: decide (recommend exact compare after strip for bridge rows, or document and pin the
  tolerance) — P2-E.
- **R-311-T007 [MINOR] the shipped manifest is never exercised; empty manifest crashes unnamed.** Evidence: FACT —
  every resolver test substitutes `ENTRY_FILES`; M12 survives; S11 `IndexError`. Fix: P2-D (S16, S10, S11 + 2-line
  refusal).
- **R-311-T008 [MINOR] validator wrong-length case missing.** Evidence: FACT — M32 (`{63,64}`) survives; no test has
  a 63/65-hex sha256 or 127/129-hex sha512. Fix: P2-B.
- **R-311-T009 [MINOR] identity edges: `ctime`, mid-hash, symlink swap untested.** Evidence: FACT — M08 and M26
  survive; no test replaces a pinned file with a symlink. Fix: P2-C (S04, S08b, S03a, S22).
- **R-311-T010 [NIT] stale test claims in the implementer report; small hygiene.** FACT: §6 still describes a
  "manifest mirror (kind, mode, tier, binding, bypass set, env set)" test and a `test_dispatch.py` ids edit that the
  ORCH routing decision removed (file is byte-identical to main; no such test exists). Boundaries (1 MiB, 64 KiB)
  untested; sentinel absent for `package.json` strings; `str(installed/…)` vs `.resolve()`. Fix: P2-F, P3.

Claims audit of the implementer's TEST claims (W1-IMPL-311 §6–§7): "added 54" — FACT (31 adapter + 23 rows);
"M-2 reverted → padded test fails for `==1.2.3\n`, `\t==1.2.3`, `== 1.2.3\n` (and the leading/trailing variants)"
— FACT, reproduced on main (all six `DID NOT RAISE`); "seam and resolver tests cannot run against base" — FACT
(ImportError at collection); "each refuses by name … details never carry file bytes" — FACT for the tested cases,
but only entry bytes have a sentinel; "launch-time check fails closed" — FACT on the `execute` door and on `prepare`,
UNVERIFIED on the production ACP door until P1-E lands (and the window after `prepare` is real, S25).

## 9. Could not verify / notes

- The five `ENTRY_FILES` digests and the tarball sha256 against the attested tarball: UNVERIFIED by me (no tarball on
  this host; `/tmp/impl-311` is gone; network forbidden). FACT only through the REV report (§6) — the P2-G
  provenance sketch would make it reproducible.
- The real global-install layout (`bin` shim → `dist/index.js`, exec bit, `package.json` one level up): UNVERIFIED
  (no npm; the fixture encodes the implementer's inference). A host with a real `npm i -g` install should run the
  P2-G tarball test and one live `--version` probe through `prepare` with `SubprocessSandbox`.
- Whether rename/unlink bumps `ctime` on filesystems other than this host's overlay (ext4, APFS, tmpfs): UNVERIFIED —
  it only affects how M27 can be discriminated, not the recommended tests' determinism (S03a relies on mode/ino).
- M04 (`compare_digest` → `==`) and M05 (half-digest compare) are not catchable by black-box tests (inherent).
- Scratch hygiene: my first sketch runs wrote pytest's numbered temp dirs under `/tmp/pytest-of-z/` before I
  switched to `--basetemp=/tmp/trev-311/…`; that directory is shared by number with other agents' runs, so I did not
  delete anything there. Everything else was under `/tmp/trev-311/`.
- Not run: full suite, ruff/mypy on the sketches (they are scratch, not proposals to merge verbatim), `gh`, npm, network.

### 9b. Commands run (all read-only on the real worktree; scratch under /tmp/trev-311)
`git worktree add --detach /tmp/trev-311/pre origin/main` · `… /tmp/trev-311/post 2f9408ed` · `uv sync --frozen
--extra dev --offline -q` in `pre` (2.9 s; `post` could not sync offline — `linkify-it-py` absent from the cache —
so `post` ran with `pre`'s venv and `PYTHONPATH=/tmp/trev-311/post/src`, verified `paa.__file__` under `post/src`);
PR test files copied into `pre` only; `pytest … -p no:cacheprovider` per file (§3); 41 mutations via
`/tmp/trev-311/mut.py` (40 mutations: exact single replacement, file restored from the real worktree each time;
`git status` of `post` clean apart from my sketch file); 37 sketches (S01–S39; 43 test cases) in `post`; 3× flakiness in the real worktree;
`git status --short` of the real worktree empty before/after, HEAD 2f9408ed unchanged.
