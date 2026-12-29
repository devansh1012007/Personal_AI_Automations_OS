<!-- ORCH-DIGEST:START -->
agent: W1-TREV-290 | role: TREV | task: W1-TREV-290 | issue: #290
status: DONE
code_commits: none | files_changed: 1 (/home/z/projects/PAA/download/ops-20261229-issues/reports/w1-review/W1-TREV-290.md)
tests: added 0, changed 0 (reviewer is read-only; PR under review: 45 added, 3 re-pinned, 22 mechanically changed); scoped run: `pytest <5 changed files> -p no:cacheprovider` x6 in the real worktree -> 117 passed, 0 failed, 0 skipped every run, identical per-test outcomes
findings: BLOCKER 0 | MAJOR 3 | MINOR 4 | NIT 5   (reviewers)
verdict: APPROVE-WITH-CHANGES
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 3
least_confident_about: severity of R-290-T003 (digest-decisive pin) — on Linux ctime cannot be forged without root, so the digest is defence in depth; rated MAJOR because the kept design and the test's own name lean on it
confidence: high for the FACTs (every one is a RAN in scratch or the read-only worktree run); med for severities
<!-- ORCH-DIGEST:END -->

# W1-TREV-290 — test-quality review of the OpenCode probe hardening (#290)

Subject: branch `fix/290-opencode-probe-hygiene` @ `2a42217d`, worktree
`/home/z/projects/PAA/wt/fix-290-opencode-probe`, merge-base = `origin/main` = `69f76506`.
Tests under review: `tests/acp/test_opencode_probe.py`, `tests/acp/test_opencode_adapter.py`,
`tests/thread/test_harness_version_probe.py`, `tests/evals/test_harnesses.py`, `tests/evals/test_opencode_adapter.py`
(`git diff origin/main..HEAD --stat -- tests/` → 5 files, +799/−54).

Labels: FACT = read in the tree (`path:line`) or run by me (`[RAN cmd -> result]`); INFERENCE = my reasoning
from facts; UNVERIFIED = not checked by me.

## 0. Method (strict order kept)

1. Read the binding protocol, the task brief, `AGENTS.md`, standing orders, templates, `W-REVIEW-COMMON.md`.
2. BLIND PASS before any implementer report: `git diff origin/main..HEAD -- src/paa/acp/opencode.py`,
   `-- src/paa/cli/acp.py src/paa/evals/harnesses.py evals/harnesses/opencode.py src/paa/thread/harness.py`,
   each of the five test files read in full, and `git show origin/main:<file>` for each to see what main
   asserted. Code read in context: `src/paa/acp/opencode.py:280-435`, `src/paa/cli/acp.py:255-435`,
   `src/paa/thread/harness.py:588-665`, `src/paa/core/errors.py:34-54`, `src/paa/sandbox/base.py:782-796`.
3. Tried to break it in scratch (FIFO/directory/symlink/chmod/truncate/execute-bit swaps; 17 shebang shapes
   through the real resolver; the kernel's shebang-length boundary).
4. Only THEN read `reports/w1-impl/W1-IMPL-290.md` §6–§13 for the claims audit (§2 below).
5. Never ran anything state-changing in the real worktree: `git status --short` is empty and HEAD is still
   `2a42217d` after all runs. No `gh`, no network, no full suite, no agents spawned.

Scratch (all under `/tmp/trev-290/`, removed at the end — §13): worktree `/tmp/trev-290/pre` at `origin/main`
(`git -C <wt> worktree add --detach /tmp/trev-290/pre origin/main`; `uv sync --frozen --extra dev -q` → exit 0;
`.venv/bin/python -c "import paa"` → `/tmp/trev-290/pre/src/paa/__init__.py`, i.e. the PRE-FIX tree).

## 1. Blind-pass findings (tests as work product)

Overall (INFERENCE from §3–§6): this is a strong test set. Every load-bearing test runs the REAL resolver or the
REAL door against a real fake binary written under `tmp_path` and put on `PATH` through `monkeypatch`; the
probes are real subprocesses, the fingerprints are real `fstat`/SHA-256 reads. Assertions are specific values
(sha256 equals an independent `hashlib.sha256(real.read_bytes())`, `output_chars == len(banner)`, the named
`changed` field, the exit code, a spawn marker's exact content). The sentinel chain reader
(`tests/acp/test_opencode_probe.py:127-155`) is the right tool: it walks `__cause__`/`__context__` and the nodes'
`vars()`, which is exactly where main's leak lived (§3.4: on main the sentinel was reachable only through
`TimeoutExpired.stdout` and `UnicodeDecodeError.object`, not through `str()` or the traceback).

Weak points, all confirmed by running (FACT):
- No test anywhere puts a non-regular file where the binary was. The code hangs on it (§5.1, the three FIFO rows).
- No test for `#!/usr/bin/env -S NAME=value cmd`; the branch falsely refuses it (§5.2, first two rows).
- The digest is asserted to be *reported*, never to be *decisive*: mutant M1 (decide on the stat half only,
  still report sha256) passes all 87 fast tests (§6).
- The hostile-banner matrix covers the ACP probe only; the thread gate and the launcher have no long/markup
  `output_chars`/length pin (M11, M14 survive).
- `refuse_if_replaced`'s identity refusals and `_fingerprint`'s in-read refusal have no chain/sentinel sweep
  (benign today: the chained `OSError` carries only the path — INFERENCE from reading
  `src/paa/acp/opencode.py:161-168` (spawn-time), `:314-318` (pre-probe), `:415-419` (post-probe)).

## 2. Claims audit (every implementer test claim)

| Implementer claim (`reports/w1-impl/W1-IMPL-290.md`) | Verdict | Evidence |
|---|---|---|
| Chain tests fail before: parser cause, `TimeoutExpired`, `UnicodeDecodeError`, `OSError(8)` (§6 table) | VERIFIED | §3.1/§3.2: 4 FAILED on main+shims; my pre-fix run shows `cause = TimeoutExpired([...], 1.0)` with `stdout = b'SENTINEL-vendor-banner\n'`, `UnicodeDecodeError('utf-8', b'\xff\xfeSENTINEL…')`, `ValueError("… in 'SENTINEL-vendor-banner no version here'")` |
| `test_the_opencode_door_refuses_to_spawn_a_binary_replaced_after_its_probe` fails before with the marker present | VERIFIED | §3.2: FAILED on main+shims; mutant M4 (`agent_command=list(command)`) caught by exactly this test |
| Door print pins and `…spawns_the_binary_it_probed` are regression pins | VERIFIED | §3.2: all three PASSED on main+shims |
| "the two no-version variants fail before" (6 × hostile) | FALSE (count) | FACT: three fail on main (`1 MiB, no version`, `5000 chars, no version`, `markup and newlines, no version`); the three out-of-range variants pass (main's mismatch refusal was already clean) |
| Same-size test "the digest is the unforgeable field" / fail-before "digest blanked → 'sha256' not in changed" | MISLEADING | The test proves sha256 is *reported*; with the compare ignoring the digest (M1) it still passes (ctime moved). The name `…whatever_the_clock_says` overclaims — R-290-T003 |
| Re-pin evidence: `details["actual"] == "Python 3.99.0"` and `"[bold]3.99.0[/bold]" in details["actual"]` pinned the leak | VERIFIED | §3.4: on main `details['actual'] : 'Python 3.99.0'` / `'[bold]3.99.0[/bold]'`, both in `str(exc)` and the payload |
| Thread fail-before is `KeyError: 'output_chars'` ×3 | VERIFIED | §3.1 — and that is itself a defect of the re-pins (R-290-T008) |
| Launcher fail-before shows `'banana'`, `'['`, the sentinel in stderr | VERIFIED | §3.1: the three assertion messages contain exactly those bytes |
| "A binary that changes while being fingerprinted: refused" (§7, §8) | UNPINNED | No test; mutant M6 (check removed) passes 87/87 — R-290-T007 |
| `_env_command`: an unmodelled shape "never [degrades] to a wrong refusal — except a mis-parse that yields a wrong word" (§13.3) | CONTRADICTED | `-S NAME=value cmd` IS that mis-parse: refused as "an interpreter name of 16 characters" (§5.2); the 16-case matrix has no `NAME=value` case |
| "the two tests that assert `sha256`" (§10 D1) | FALSE (count) | FACT: three — `test_the_probed_command_carries…:456`, `test_an_in_place_overwrite…:473-476`, `test_a_same_size…:502-503` |
| 63 passed for the two acp files; 30 for the evals adapter; ruff clean on changed files | VERIFIED | My runs: 44 + 19 = 63, 30; `[RAN ruff check <5 test files> -> All checks passed!]` |
| Door tests "rely on /usr/bin/env + POSIX shebangs; skip nothing on Linux/macOS" | VERIFIED with a note | GNU env 9.7 here; the file's one skip is `_requires_utf8` (named, locale-driven) |

## 3. Fail-before proof (protocol step 3) — FACT, all RAN in scratch on `69f76506`

### 3.1 As-is: the PR's five test files on pre-fix code
`cd /tmp/trev-290/pre && .venv/bin/python -m pytest <file> -q -p no:cacheprovider --continue-on-collection-errors -rfEs --tb=line`

| File | Result on main | Which fail / which pass |
|---|---|---|
| `tests/acp/test_opencode_adapter.py` | 2 failed, 17 passed | FAIL `test_resolver_checks_the_pinned_version_and_acp_subcommand`, `test_resolver_accepts_opencode_2_4_4` — on the RETURN TYPE only (`('/tmp/…/opencode', 'acp') == [...]`, tuple → list), not on a leak. 17 pass = pre-existing gate pins (fine, said so) |
| `tests/acp/test_opencode_probe.py` | COLLECTION ERROR | `ImportError: cannot import name 'ProbedCommand' from 'paa.acp.opencode'` — all 44 tests unreachable |
| `tests/evals/test_harnesses.py` | 1 failed, 12 passed | FAIL `TestTheVersionParser::test_the_parser_error_names_the_input_length_never_its_bytes` — `Actual message: "no X.Y.Z version found in 'SENTINEL-vendor-banner no version here'"` |
| `tests/evals/test_opencode_adapter.py` | 3 failed, 27 passed | FAIL the unparseable re-pin (`'banana' is contained here: …ion from 'banana' — refusing`), the new markup test (`'[' … from '[bold]banana[/bold]'`), the new timed-out test (sentinel in the partial-echo) |
| `tests/thread/test_harness_version_probe.py` | 3 failed, 8 passed | FAIL the two re-pins + the new chain test, all with `KeyError: 'output_chars'` (see R-290-T008: the key masks the leak) |

### 3.2 Per test for the probe file (scratch-only import shim)
The collection error hides per-test granularity, so I appended four inert names to the SCRATCH copy of main's
`opencode.py` (`class ProbedCommand(list)`, `refuse_if_replaced = lambda c: None`, `_shebang = lambda h: None`,
`_child_path_lookup = lambda s: None`) and nothing else. `[RAN pytest tests/acp/test_opencode_probe.py -v -> 26 failed, 18 passed in 2.17s]`

FAIL on main (26 — the load-bearing set):
- chain (4): `…exception_chain_carries_no_vendor_bytes`, `…timed_out_probe_leaves_its_partial_output_out_of_the_chain`, `…non_utf8_banner_is_a_named_refusal_with_no_bytes_in_its_chain`, `…cannot_run_is_refused_without_a_chain`
- hostile "no version" (3): `1 MiB`, `5000 chars`, `markup and newlines`
- shebang through the resolver (2): `…cannot_resolve_is_refused_by_name`, `…not_a_plain_name_is_refused_without_quoting_it`
- shebang reader, non-None cases (9): `env node`, `env node␠`, `-S node --flag`, `-Snode`, `-i node`, `-C /tmp node`, `-u NAME node`, `-- node`, `/bin/env python3`
- identity/compare (6): `…carries_the_identity…`, `…in_place_overwrite…`, `…same_size_in_place_patch…`, `…rename_replacement…`, `…vanished_binary…`, `…replaced_while_it_was_being_probed…`
- door (2): `…refuses_to_spawn_a_binary_replaced_after_its_probe`, `…prints_a_shebang_refusal_without_markup`

PASS on main (18): the 3 original #290 pins (pre-existing, fine); the 3 out-of-range hostile variants (main's
mismatch refusal was already banner-free — regression pins); `…sandbox_path_resolves_passes_the_gate` and
`…door_spawns_the_binary_it_probed` (over-refusal guards: no refusal existed to over-do); the 7
expected-`None` reader cases and `…unchanged_binary_passes…` / `…plain_argv_passes…` — these nine pass ONLY
against the stubs and mean nothing pre-fix; `…door_prints_a_version_refusal_without_the_banner` (pre-existing).

### 3.3 Reversal (independent): which test fails if a fix is reverted
Parser → `TestTheVersionParser` + both chain tests; probe handler re-chained → 3 acp chain tests (M9: 3 failing);
compare not reached at the door → the ONE door-refuse test (M4: 1 failing); refusal branch → the 3 identity
tests; pre/post compare → `…replaced_while_it_was_being_probed` (M5: 15 failing); shebang check → 3 (M19);
`actual=` restored → the two thread re-pins (M12: 2); `{shaped!r}` restored in the launcher → the three
launcher tests (M15: 1 of the 3 selected). All consistent with §3.1.

### 3.4 Documented evidence that the old assertions pinned the leak (RAN on main, scratch)
- thread gate, prose banner: `details['actual'] : 'Python 3.99.0'`, `str(exc)` ends `(actual='Python 3.99.0', harness='python-probe', …)` → lands verbatim in the ledger payload (`PaaError.to_payload`, `src/paa/core/errors.py:52-54`).
- thread gate, markup banner: `details['actual'] : '[bold]3.99.0[/bold]'`.
- thread gate, unparseable sentinel: `cause : ValueError("no X.Y.Z version found in 'SENTINEL-vendor-banner, no version here'")`, "cause in chain: True".
- ACP probe, timed out: `__cause__ = TimeoutExpired(…, 1.0)` with `stdout = b'SENTINEL-vendor-banner\n'` while `str(exc)` and the traceback are clean — i.e. the sentinel was reachable only via attributes, which is precisely what `_chain_text` reads.
- ACP probe, non-UTF-8: `UnicodeDecodeError('utf-8', b'\xff\xfeSENTINEL-vendor-banner\n', 0, 1, 'invalid start byte')`, `object` attr holds the bytes.

### 3.5 Are the re-pins STRONGER than main's? — YES (FACT)
| Test | main asserted | branch asserts | Stronger? |
|---|---|---|---|
| thread `…quotes_a_banner_with_prose_before_the_version` | `details["actual"] == "Python 3.99.0"` | `details["output_chars"] == 13`; `"Python 3.99.0" not in repr(details)`; `not in repr(to_payload())` | Yes: bytes ABSENT (details + payload), length named |
| thread `…never_carries_probe_output_markup` | `"[bold]3.99.0[/bold]" in details["actual"]` | brackets absent from message, `repr(details)`, `repr(to_payload())`; `output_chars == 19` | Yes |
| evals `…refuses_an_unparseable_version_banner` | `"banana" in stderr` | `"banana" not in stderr`, `"6-char version banner"`, the range, `"correct the VENDOR FACTS block"` | Yes: ABSENT + length + range + remedy |
| acp adapter `…reports_the_banner_length_not_the_banner` (pre-existing on main) | unchanged | unchanged + `"actual" not in details` | Equal (already on main) |

## 4. Per-test table (added / re-pinned / changed tests)

Legend: B = asserts behaviour with specific values; FB = fails on pre-fix code (§3); D = deterministic & isolated; M = over-mocked.

### `tests/acp/test_opencode_probe.py` (44)
| Test | What it pins | B | FB | D | M | Notes |
|---|---|---|---|---|---|---|
| `test_an_unparseable_banner_is_not_copied_into_the_refusal` (kept) | sentinel not in details/str | yes | pass (pre-existing) | yes | no | — |
| `test_a_mismatched_banner_is_not_copied_into_the_refusal` (kept) | + `output_chars == len(banner)` | yes | pass (pre-existing) | yes | no | — |
| `test_the_returned_command_is_the_real_path_the_probe_checked` (kept; banner now derived from the range's floor, stronger than main's `removeprefix('==')`) | `command[0] == realpath(real)`, `command[1] == "acp"` | yes | pass | yes | no | symlink → real file |
| `test_an_unparseable_banners_exception_chain_carries_no_vendor_bytes` | `output_chars`, `__cause__` is `ValueError`, sentinel nowhere in chain/details/payload | yes | FAIL | yes | no | — |
| `test_a_timed_out_probe_leaves_its_partial_output_out_of_the_chain` | `error_type == "TimeoutExpired"`, `__cause__ is None`, `__context__ is None`, no sentinel anywhere | yes | FAIL | yes — inherent ≥1.0 s wait bounded by the probe's own `timeout_seconds` | no | cannot flake to failure (an empty partial output only makes the needle check vacuous; `__cause__ is None` still pins the structure) |
| `test_a_non_utf8_banner_is_a_named_refusal_with_no_bytes_in_its_chain` | `error_type == "UnicodeDecodeError"`, chain empty, no sentinel | yes | FAIL | yes | no | `pytest.skip` under a non-UTF-8 locale — named, honest (1 of 117) |
| `test_a_probe_that_cannot_run_is_refused_without_a_chain` | `error_type == "OSError"`, chain empty | yes | FAIL | yes | no | — |
| `test_a_hostile_banner_is_refused_by_name_with_its_length_only` ×6 | named refusal, `observed == "3.0.0"`, no `[`/`]` in message, `output_chars == len(stripped)` (a 1 MiB banner reports its full length), sentinel/64-x/64-y absent everywhere | yes | 3 FAIL / 3 pass (regression) | yes | no | "5000 chars" is covered for the ACP probe only (R-290-T006) |
| `test_a_shebang_interpreter_the_sandbox_path_cannot_resolve_is_refused_by_name` | `interpreter`, `search_path`, "127" in message, bracket-free | yes | FAIL | yes — precondition `which(name, sandbox)` is None by a unique name | no | — |
| `test_a_shebang_interpreter_the_sandbox_path_resolves_passes_the_gate` | only `"cannot resolve" not in message` on a binary refused anyway (empty banner) | weak | pass (guard) | yes — asserts `sh` is on the system PATH | no | R-290-T005: a stronger guard exists (P2-3) |
| `test_a_shebang_name_that_is_not_a_plain_name_is_refused_without_quoting_it` | `interpreter_chars == len(name)`, no sentinel, bracket-free | yes | FAIL | yes | no | — |
| `test_the_shebang_read_names_the_command_the_child_path_will_be_asked_for` ×16 | `_child_path_lookup(_shebang(bytes)) == expected` | unit pins on a helper | 9 FAIL / 7 stub-pass | yes | no | 4 cases are shapes the kernel cannot produce (R-290-T009); no `NAME=value` case (R-290-T002) |
| `test_the_probed_command_carries_the_identity_of_the_file_it_probed` | dev/ino/size/mode vs `os.stat`, sha256 vs independent `hashlib` | yes | FAIL | yes | no | mtime/ctime not compared to the stat (P3) |
| `test_an_in_place_overwrite_between_probe_and_spawn_is_refused_by_name` | `"sha256" in changed`, `binary`, probed/current digest, remedy text | yes | FAIL | yes | no | — |
| `test_a_same_size_in_place_patch_is_refused_whatever_the_clock_says` | refusal; `"st_mtime_ns" not in changed`; `set(changed) <= {"sha256","st_ctime_ns"}`; `"sha256" in changed` | yes | FAIL | yes (tick-independent by the `<=`) | no | passes with the digest IGNORED (M1) — R-290-T003 |
| `test_a_rename_replacement_between_probe_and_spawn_is_refused` | `"st_ino" in changed` | yes | FAIL | yes | no | — |
| `test_a_vanished_binary_is_refused_by_name_not_a_crash` | `"no longer readable"`, `error_type == "FileNotFoundError"` | yes | FAIL | yes | no | only member of the identity family with an error-type pin |
| `test_an_unchanged_binary_passes_the_spawn_time_compare` / `test_a_plain_argv_passes_the_compare_untouched` | no refusal | guard | stub-pass | yes | no | — |
| `test_a_binary_replaced_while_it_was_being_probed_is_refused` | `"st_ino" in changed` on a self-swapping fake | yes | FAIL | yes (deterministic self-swap on the `acp` run) | no | — |
| `test_the_opencode_door_refuses_to_spawn_a_binary_replaced_after_its_probe` | marker ABSENT, exit 1, `_CHANGED`, remedy | yes | FAIL | yes (`paa_home`, tmp workspace) | `Runtime.build`/`get_sandbox` stand-ins are collaborators, not the unit | THE end-to-end pin; single point of failure for "compare is called at the door" (M4 caught by this one test only) |
| `test_the_opencode_door_spawns_the_binary_it_probed` | `marker == "spawned\n"`, exit 1 (handshake), no `_CHANGED` | yes | pass (guard) | yes | same stand-ins | 0.10 s |
| `test_the_opencode_door_prints_a_version_refusal_without_the_banner` | exit 2, `"opencode ACP refused:"`, token present, sentinel absent, no Traceback | yes | pass (pre-existing) | yes — no `--workspace`, defaults to the real cwd; untouched because the refusal precedes | no | P3: route through `_invoke_door` |
| `test_the_opencode_door_prints_a_shebang_refusal_without_markup` | exit 2, name + PATH printed, no Traceback | yes | FAIL | yes (same cwd note) | no | "before spawn" is structural, not asserted (R-290-T005) |

### `tests/acp/test_opencode_adapter.py` (19, all mechanically changed)
New `fake_bin` fixture (`:34-46`) writes a real 755 file under `tmp_path` and mocks ONLY `shutil.which`;
`subprocess.run` stays scripted per test. The unit (resolver) is not mocked; the stand-ins match the real
contracts (`which(name)`; `CompletedProcess(args, returncode, stdout, stderr)`; `run(cmd, cwd=…, env=…,
capture_output=True, text=True, timeout=…, check=False)`). Pre-existing behaviour pins — 2 fail on main for the
return type alone, 17 pass. B yes for all; D yes; M no. Nothing weakened: `test_mismatch_refusal_reports_the_banner_length_not_the_banner`
and `…still_parsed_and_quoted` keep `output_chars` + `"actual" not in details`.

### `tests/thread/test_harness_version_probe.py` (11: 2 re-pinned, 1 new, 8 untouched)
Real `SubprocessSandbox` running `sys.executable` — not over-mocked. The 2 re-pins and the chain test FAIL on
main (KeyError). The new chain test renders `format_exception` and the payload — thinner than the acp
`_chain_text` (R-290-T008).

### `tests/evals/test_harnesses.py` (13: 1 new)
`TestTheVersionParser::test_the_parser_error_names_the_input_length_never_its_bytes`: `match=r"no X\.Y\.Z version found in 38 chars"`
+ sentinel absent. FAIL on main. B/D yes.

### `tests/evals/test_opencode_adapter.py` (30: 1 re-pinned, 2 new)
All spawn the REAL launcher (`subprocess.run([sys.executable, "-u", <task_set_root>/harnesses/opencode.py], …, timeout=…)`
— the repo's own timeout pattern). The 3 #290 tests FAIL on main; the new timed-out one is honestly
`@pytest.mark.slow` (inherent 15 s `VERSION_PROBE_TIMEOUT_S`). B/D yes; M no.

## 5. Attempts to break it (scratch, branch code)

### 5.1 File-type and metadata swaps (each under `timeout 8`; `[RAN]`, FACT)
| Case | Branch behaviour |
|---|---|
| FIFO as the binary from the start | `shutil.which` RETURNS the FIFO (`/tmp/…/bin/opencode`); execve → `EACCES` → "capability probe failed", `error_type='PermissionError'` — named, no hang |
| FIFO swapped in DURING the probe (fake `os.replace`s a FIFO over itself on the `acp` run) | **HANG** in `_read_head` (killed at 8 s) |
| FIFO swapped in before the spawn | **HANG** in `refuse_if_replaced` → `_fingerprint` (killed at 8 s) |
| symlink → FIFO before the spawn | **HANG** (open follows the link) |
| directory during the probe | refused "could not be read back after its probe", `IsADirectoryError` |
| directory before the spawn | "no longer readable", `IsADirectoryError` |
| symlink retarget (to another real file) | refused, `changed=['st_ino','st_mtime_ns','st_size','st_ctime_ns','sha256']` |
| `chmod 700` before the spawn | refused, `changed=['st_mode','st_ctime_ns']` |
| execute bit cleared | refused, `changed=['st_mode','st_ctime_ns']` |
| truncate to 10 bytes | refused, `changed=['st_mtime_ns','st_size','st_ctime_ns','sha256']` |
| `chmod 000` (as uid 1001) | "no longer readable", `PermissionError` |
| one byte patched, size same, mtime restored with `utime` | refused, `changed=['st_ctime_ns','sha256']` |

So every row is correctly refused EXCEPT the three FIFO rows, which hang — and NO test in the PR exercises any
of these rows. The named-mutation list from the task:
- same-size same-tick rewrite — NOT caught at the decision level (the test passes because ctime moves; the digest is never shown to decide) → R-290-T003
- mtime restored — refused in reality (sha256+ctime); pinned only via `st_mtime_ns not in changed`
- ctime restored — cannot be done unprivileged on Linux (UNVERIFIED on other filesystems); a forged-identity test (P1-7) covers the compare
- mode change — refused in reality; NOT pinned (M3)
- symlink retarget — refused in reality; NOT pinned
- fifo — HANGS; NOT pinned (P1-1)
- unreadable — refused in reality; NOT pinned
- truncated file — refused in reality; pinned only through the "different size" overwrite
- device change — not reproducible without mounts; the compare covers `st_dev` (forged-identity test, P1-7)
- inode reuse — same inode + same size + mtime restored is exactly the same-size test → sha256+ctime decide
- hash computed on a different path than probed — undetectable and harmless: the identity is of the opened INODE (`fstat` on the fd), so hashing the PATH link or the real path gives the same identity (INFERENCE from `src/paa/acp/opencode.py:103-121`); the dangerous variant — the door losing the carrier — is M4, caught
- compare skipped on one path — the only spawn of the probed argv is `client()` (`grep`: one production caller of `resolve_opencode_acp_command` at `src/paa/cli/acp.py:412`); the other two `AcpClient(` constructors (`agents/acp_adapter.py:194`, `pipelines/acp_client.py:327`) never see a `ProbedCommand` (INFERENCE from grep; no test pins that they never receive an `opencode acp` argv — out of scope)

### 5.2 Shebang shapes through the real resolver (`/usr/bin/env` 9.7; FACT)
| Shebang | Branch |
|---|---|
| `#!/usr/bin/env -S PAA_PROBE_FLAG=1 paa-scratch-cmd` (probe passes) | **FALSE REFUSAL**: lookup = `'PAA_PROBE_FLAG=1'` → "names an interpreter name of 16 characters" |
| `#!/usr/bin/env -S PAA_PROBE_FLAG=1 paa-scratch-cmd --flag` (the documented GNU form) | same false refusal |
| `#!/usr/bin/env -S 'paa-scratch-cmd --flag'` / `"…"` | lookup = `"'paa-scratch-cmd"` (no dequoting); moot — the probe itself exits 127 first |
| `#! /usr/bin/env X` (space), `#!/usr/bin/env\tX` (tab) | lookup correct |
| `#!/usr/bin/env sh` | lookup `sh`, no shebang refusal (the probe's own banner refusal follows) |
| `#!/usr/bin/env node` (`node` IS on `/usr/local/bin:/usr/bin:/bin` here) | no shebang refusal |
| `#!/usr/bin/env -i X`, `-C /tmp X`, `-- X` | probe exits 125 — the kernel passes the whole rest as ONE argument, so these never reach the shebang check |
| `#!/usr/bin/env -u X paa-scratch-cmd` | probe → `TimeoutExpired` → named, bounded |
| `#!/usr/bin/env` (no command) / `#!/usr/bin/env PAA_X=1` | probe → `TimeoutExpired` (bounded, named) |
| first line of 100 / 200 bytes | the kernel passes the whole optional argument; `_read_head`/`_shebang` agree (90 / 190 chars for `#!/bin/cat `) |
| first line of 254 / 255 / 256 / 257 / 300 bytes | the kernel passes 244 chars: the full 244-char name at 254 bytes, and truncated to the SAME length from 255 bytes on (measured through `cat`'s own error line, length − 32 overhead); the branch's 256-byte read returns 245 for every line ≥ 255 — ONE character more than the kernel can ever use (its usable line is 255 bytes incl. the newline). A one-char over-read at an absurd boundary: no hang, no leak, no realistic false decision (INFERENCE: a name whose first 244 chars resolve and whose 245th differs) |

## 6. Mutation thinking (protocol step 4) — FACT, RAN in the scratch "post" copy
Setup: the branch's five changed source files copied over the scratch tree (byte-equal to the worktree, `cmp`),
pristine copies kept under `/tmp/trev-290/pristine/`, one mutation applied at a time, the 87 fast tests run
(`tests/acp/test_opencode_probe.py`, `tests/acp/test_opencode_adapter.py`,
`tests/thread/test_harness_version_probe.py`, `tests/evals/test_harnesses.py`), pristine restored after each.
Survivors re-run to confirm they really executed: `[RAN -> 87 passed in ~2.5s]` for each.

| # | Plausible bug | Caught? | By |
|---|---|---|---|
| M1 | compare decides on the stat half only, digest still reported | **NO** | — |
| M2 | `st_ctime_ns` dropped from the decision | **NO** | — |
| M3 | `st_mode` dropped from the decision | **NO** | — |
| M4 | `opencode` door copies `list(command)` (identity lost) | yes (1) | the door-refuse test |
| M5 | resolver's pre/post compare inverted | yes (15) | every success test |
| M6 | `_fingerprint`'s changed-while-reading check removed | **NO** | — |
| M7 | `_SHEBANG_BYTES = 2` | yes (3) | the shebang refusals |
| M8 | interpreter looked up on the operator PATH, not the sandbox's | yes (3) | the interpreter tests (the interpreter is ON the probe PATH) |
| M9 | probe exception chained again (`from exc`) | yes (3) | the chain tests |
| M10 | parser quotes bytes again (`{reported!r}`) | yes (6) | parser + chain tests, 3 hosts |
| M11 | thread `output_chars = len(output[:160])` (bounded) | **NO** | — |
| M12 | thread `actual=output[:160]` restored | yes (2) | the re-pins |
| M13 | launcher length without `.strip()` | yes (1) | "6-char version banner" |
| M14 | launcher timed-out partial length without `.strip()` | **NO** | — |
| M15 | launcher timed-out branch echoes the bytes | yes (1) | the sentinel-absent assert |
| M16 | `ProbedCommand` drops its identity | yes (7) | — |
| M17 | `OSError` swallowed in `refuse_if_replaced` | yes (1) | the vanished-binary test |
| M18 | `changed` computed inverted | yes (5) | — |
| M19 | shebang check skipped | yes (3) | — |
| M20 | every interpreter name quoted (plain-name guard off) | yes (1) | the non-plain-name test |
| M21 | `FileIdentity` field order swapped | yes (14) | — |
| — | the present defect: `-S NAME=value` false refusal | **NO** (it IS the code; 44/44 pass) | — |

Survivors: M1, M2, M3, M6, M11, M14, and the live `-S` defect → R-290-T002, T003, T004, T006, T007, T010.

## 7. Flakiness (protocol step 5) — FACT, read-only in the real worktree
`cd <wt> && PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest <5 files> -p no:cacheprovider` — six runs
(three in one background batch, three with `-rA -o addopts=""` for per-test outcomes):
117 passed, 0 failed, 0 skipped, 0 errors every time; per-test outcome sets identical across the three
`-rA` runs (`diff` of the sorted outcome lines: only the duration line differs).
Wall time varied 70.8 / 71.5 / 71.8 / 79.9 / 97.8 / 117.7 s. `[RAN --durations=12 on the 3 acp/thread files]`:
the slowest NEW test is `test_a_timed_out_probe…` at 1.00 s (the deliberate probe timeout); everything else
≤ 0.10 s. The variance therefore sits in the evals file's pre-existing `slow` tests (15 s probe bounds, the chaos
matrix) on a shared sandbox — not in the new tests.
Determinism/isolation checks: every fake is written under `tmp_path`; `PATH` is replaced wholesale through
`monkeypatch.setenv`; the python fakes name `sys.executable` ABSOLUTELY and the sh fakes `/bin/sh` absolutely, so
nothing is looked up on the real PATH except `/usr/bin/env` itself and `sh` (asserted as a precondition, true on
every POSIX CI image — the whole-suite `gate` job is `ubuntu-latest`; the `platforms` job (`windows-latest`,
`macos-latest`) runs only `tests/sandbox tests/cli tests/coder/test_shell_tools.py` (`ci.yml:641-675`), so these
five files never run there — FACT); no sleeps as synchronisation (the two waits are the
units' own timeouts); no session fixtures; one named skip. `ruff check` on the five test files: `All checks passed!`;
the test diff's added lines contain no `noqa`/`type: ignore`/`cast(`/`xfail` (one `pytest.skip`, named).

## 8. Findings

### R-290-T001 [MAJOR] No test for a non-regular file where the binary was — and the code hangs there
Where: `src/paa/acp/opencode.py:103-121` (`_fingerprint`, the blocking `open(path, "rb")` at `:110`),
`:186-188` (`_read_head`, `open()` at `:187`); reached from `:160` (the spawn-time compare) and `:413-414`
(the post-probe read-back).
Evidence: §5.1 — a FIFO swapped in during the probe or before the spawn (also through a symlink) blocks forever in
`open()`; killed at 8 s in each of three runs. No test in the PR builds a FIFO, a device or a socket
(`[RAN grep -c "mkfifo\|mknod\|socket" <the five files> -> 0 in each]`). pytest-timeout is NOT installed (`find_spec('pytest_timeout') is None` in
both venvs), so a naive test of this case would freeze the suite rather than fail.
Why it matters: the code reviewer kept this as a DO-NOW; a fix that lands without a test that proves the hang is
gone is unverifiable, and the next refactor of `open()` can bring the hang back silently.
Fix: add P1-1/P1-2 (§9) with the hang guard of §10, and the P2-5 "FIFO from the start" regression pin.

### R-290-T002 [MAJOR] `#!/usr/bin/env -S NAME=value cmd` is falsely refused and no test would notice
Where: `_env_command`, `src/paa/acp/opencode.py:205-229`; matrix `tests/acp/test_opencode_probe.py:404-424`.
Evidence: §5.2 (refused as "an interpreter name of 16 characters" while the probe itself passed). The 16-case
matrix has `-S node --flag` and `-Snode --flag` but no `NAME=value` word; all 44 pass with the defect present.
The implementer's own caveat (§13.3 "except a mis-parse that yields a wrong word") is exactly this case.
Why it matters: over-refusal of a legitimate vendor build — fail-closed, but it breaks the door for a documented
GNU shebang form. Factored for the parser: with `-S` as its own word the code takes only the NEXT word as the
string (`"".join(words[index + 1 : index + 2])`, `:219`), so the command is "the first word after -S" — correct only
when nothing precedes it.
Fix: P1-3 (unit) + P1-4 (end-to-end pair). The pair matters: in scratch a half-fix that returned `None` from the
lookup made the end-to-end "not refused" test PASS by skipping the check entirely.

### R-290-T003 [MAJOR] The digest is asserted to be reported, never to be decisive
Where: `tests/acp/test_opencode_probe.py:480-503`, `:459-477`.
Evidence: M1 survives (87 passed). The test named `…whatever_the_clock_says` passes because `utime` bumps ctime;
its docstring ("only the content can tell") describes a property it does not prove. The code reviewer kept the
SHA-256 design on the strength of this field.
Fix: P1-7 (forge one field of a real identity at a time → refused naming exactly that field). Verified: kills M1,
M2 and M3 (each 1 failing of 8 selected) and passes on the branch.

### R-290-T004 [MINOR] `st_mode`, `st_ctime_ns`, `st_dev` are never shown to be compared
Evidence: M2/M3 survive; no chmod case exists although the code refuses it correctly (§5.1).
Fix: P1-7 (same parametrized test) + P2-1 (a real `chmod` between probe and spawn → `changed == ["st_mode", "st_ctime_ns"]`).

### R-290-T005 [MINOR] "Refused BEFORE spawn" is structural, not asserted; the over-refusal guard is weak
Where: `tests/acp/test_opencode_probe.py:364-380` (asserts only the absence of "cannot resolve" on a binary that
is refused anyway for its banner), `:675-693` (no spawn evidence), `:632-650` (the one spawn test uses an
ABSOLUTE python shebang, so no `env`-shebang binary is ever shown to be spawned).
Fix: P1-5 (marker + "runtime never booted") and P2-3 (an `#!/usr/bin/env sh` fake that passes the gate and IS spawned).

### R-290-T006 [MINOR] Hostile banners are pinned for the ACP probe only
Evidence: M11 (thread `output_chars` bounded to 160) survives; the launcher's unparseable test covers markup
but not newlines/5000 chars; the brief's item 5 was applied to one of the three siblings.
Fix: P2-2 (thread gate, same six banners through `verify_installed_version`), P2-6 (launcher).

### R-290-T007 [MINOR] `_fingerprint`'s "changed while its identity was being read" refusal has no test
Evidence: M6 survives; the implementer lists the behaviour as covered (§7, §8) but no test exercises it.
Fix: P2-4 via the one seam that makes the mid-read write deterministic (`hashlib.file_digest`), clearly labelled.

### R-290-T008 [NIT] The re-pinned thread tests fail on main with `KeyError: 'output_chars'`, masking the leak
Evidence: §3.1 (3 × KeyError). The new "length" assertion (`tests/thread/test_harness_version_probe.py:230, :264, :298`)
precedes the "bytes ABSENT" assertion, so a revert reports a missing key rather than the vendor bytes. Also the
file's chain test renders `format_exception` only, while the acp file's `_chain_text` reads node attributes
(`vars(node)`) — where main's leak actually was. And `_chain_text` follows `__cause__ or __context__`
(`:143`), so a `__context__` sibling is not walked when a cause exists.
Fix: P3-1 (order), P3-2 (one shared reader, BFS over both links).

### R-290-T009 [NIT] The shebang matrix pins shapes the kernel cannot produce and omits the ones it can
Evidence: §5.2 — `-i X`, `-C DIR X`, `-- X` as separate words reach `env` as ONE argument (exit 125) so they never
reach the shebang check; `#! /usr/bin/env X` (space), a tab separator and the >256-byte truncation are unpinned
although the code handles them. Fix: P3-3.

### R-290-T010 [NIT] The launcher's timed-out refusal does not assert the partial length
Evidence: M14 survives (`tests/evals/test_opencode_adapter.py:435-450` asserts "timed out", the range, no
sentinel, no config — not "22-char"). Fix: P3-4.

### R-290-T011 [NIT] Two door tests default the workspace to the real cwd; the identity test omits mtime/ctime
`tests/acp/test_opencode_probe.py:664, :685` invoke the door without `--workspace` (harmless today: the refusal
precedes any use); `:453-456` compares dev/ino/size/mode/sha256 but not `st_mtime_ns`/`st_ctime_ns` to the
independent `stat`. Fix: P3-5.

### R-290-T012 [NIT] Two counts in the implementer's report are off
"the two no-version variants" (three: §3.2); "the two tests that assert `sha256`" (three: §2). No effect on code.

## 9. Missing edge cases — prioritised, with sketches

Every sketch below was prototyped in scratch against the BRANCH's code: P1-1/P1-2/P1-4 FAIL on the branch for
the stated reason and PASS against a throw-away scratch-only prototype (restored afterwards; the prototype is
NOT a recommendation); P1-5, P1-7, P2-1 PASS on the branch (regression pins) and P1-7 kills M1–M3.

### P1 — must add
| Case | Sketch |
|---|---|
| P1-1 FIFO swapped in before the spawn → refused by name, never hangs (also through a symlink) | first block below; `pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are a POSIX file type")` |
| P1-2 FIFO swapped in while it was being probed → refused, never hangs | first block below (the fake `os.replace`s a FIFO over itself on the `acp` run — renaming a FIFO over a regular file works) |
| P1-3 `#!/usr/bin/env -S NAME=value cmd` must not be refused — unit | `assert _child_path_lookup(_shebang(b"#!/usr/bin/env -S NAME=value sh\n")) == "sh"` (branch: `'NAME=value'`); plus `-S NAME=value sh --flag`, `#! /usr/bin/env sh`, tab, `-S sh`, and the existing 16 stay |
| P1-4 same, end to end, as a PAIR | second block below |
| P1-5 shebang naming an interpreter absent from `/usr/local/bin:/usr/bin:/bin` → refused BEFORE any spawn | third block below |
| P1-6 chain: `traceback.format_exception` free of the banner, cause AND context | Present and adequate (`:127-155`, four tests). Hardening only: P3-2 |
| P1-7 the digest (and every other field) is DECISIVE in the compare | fourth block below; pair with P2-1 |
| P1-8 banner with markup / newlines / 5000 chars → only a length | Present for the ACP probe (`:297-332`, six banners incl. 1 MiB). Siblings: P2-2, P2-6 |

```python
# -- P1-1 / P1-2 ---------------------------------------------------------------
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are a POSIX file type")
def test_a_fifo_swapped_in_before_the_spawn_is_refused_by_name_never_hung(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, command = _probed(tmp_path, monkeypatch)
    fake.unlink()
    os.mkfifo(fake, 0o755)

    with _bounded(5.0, "the spawn-time compare"), pytest.raises(PaaError, match=r"(?i)fifo|regular file") as refused:
        refuse_if_replaced(command)

    assert refused.value.details["binary"] == command[0]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are a POSIX file type")
def test_a_fifo_swapped_in_while_it_was_being_probed_is_refused_never_hung(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    fifo = tmp_path / "staged-fifo"
    os.mkfifo(fifo, 0o755)
    swap = f"import os\nif 'acp' in sys.argv:\n    os.replace({str(fifo)!r}, sys.argv[0])\n"
    _python_fake(bin_dir, "opencode", _banner_body(_IN_RANGE_BANNER) + swap)
    _on_path(monkeypatch, bin_dir)

    with _bounded(10.0, "the post-probe read-back"), pytest.raises(
        PaaError, match=r"(?i)fifo|regular file|changed while it was being probed"
    ):
        resolve_opencode_acp_command()
```
On the branch both FAIL within the bound with `AssertionError: … hung` (verified); against the prototype
they pass in 0.16 s. A symlink-to-FIFO variant (`fake.symlink_to(fifo)`) hangs too — parametrize P1-1 over
`("fifo", "symlink-to-fifo")`. `match=` is wording-dependent: name the file type in the refusal.

```python
# -- P1-4: the pair (needs an env(1) with -S; /usr/bin/env is on the sandbox PATH) ----
def _env_s_fake(bin_dir: Path, shebang: str) -> Path:   # an `sh` script: banner on --version, 0 otherwise
    return _write_executable(
        bin_dir / "opencode",
        f'{shebang}\ncase "$1" in --version) echo \'{_IN_RANGE_BANNER}\';; esac\nexit 0\n',
    )

def test_a_dash_s_shebang_with_an_assignment_passes_when_its_command_resolves(tmp_path, monkeypatch) -> None:
    bin_dir = tmp_path / "bin"
    assert subprocess.run(["/usr/bin/env", "-S", "PAA_X=1", "true"]).returncode == 0, "env(1) lacks -S"
    _env_s_fake(bin_dir, "#!/usr/bin/env -S PAA_PROBE_SENTINEL=1 sh")
    # `sh` must resolve on the PROBE path too: an explicit fixed PATH, never the operator's own.
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")

    command = resolve_opencode_acp_command()          # branch: refused, interpreter_chars=20

    assert command == [os.path.realpath(bin_dir / "opencode"), "acp"]

def test_a_dash_s_shebang_with_an_assignment_is_still_refused_for_an_unresolvable_command(tmp_path, monkeypatch) -> None:
    bin_dir = tmp_path / "bin"
    _write_executable(bin_dir / _INTERPRETER_NAME, f"#!/bin/sh\necho '{_IN_RANGE_BANNER}'\nexit 0\n")
    _env_s_fake(bin_dir, f"#!/usr/bin/env -S PAA_PROBE_SENTINEL=1 {_INTERPRETER_NAME}")
    _on_path(monkeypatch, bin_dir)

    with pytest.raises(PaaError, match="cannot resolve") as refused:
        resolve_opencode_acp_command()

    assert refused.value.details["interpreter"] == _INTERPRETER_NAME
```
The second half is what stops a "skip the check" fix from passing the first half (verified in scratch).

```python
# -- P1-5: before ANY spawn, through the real door --------------------------------
def test_an_unresolvable_shebang_is_refused_before_any_spawn(tmp_path, monkeypatch, paa_home) -> None:
    bin_dir = tmp_path / "bin"
    marker = tmp_path / "spawn-marker"
    # The interpreter the shebang names: answers the probe; leaves a marker if it is ever SPAWNED
    # (argv: <opencode path> acp --help during the probe; <opencode path> acp at the spawn).
    _write_executable(bin_dir / _INTERPRETER_NAME,
        f"#!/bin/sh\necho '{_IN_RANGE_BANNER}'\n"
        f"[ \"$2\" = acp ] && [ \"$3\" != --help ] && echo spawned > '{marker}'\nexit 0\n")
    _write_executable(bin_dir / "opencode", f"#!/usr/bin/env {_INTERPRETER_NAME}\n")
    _on_path(monkeypatch, bin_dir)
    booted: list[int] = []
    async def _boot(*args: object, **kwargs: object) -> None:
        booted.append(1)
    monkeypatch.setattr("paa.runtime.Runtime.build", _boot)

    result = _invoke_door(tmp_path)

    assert result.exit_code == 2
    assert not marker.exists(), "the binary was spawned despite the shebang refusal"
    assert not booted, "the runtime booted before the refusal"
```

```python
# -- P1-7: every identity field is decisive ---------------------------------------
@pytest.mark.parametrize("field", [f.name for f in dataclasses.fields(FileIdentity)])
def test_every_identity_field_is_compared(tmp_path, monkeypatch, field: str) -> None:
    """The file on disk is unchanged; an identity differing in exactly ONE field is refused, naming it."""
    fake = _fake_opencode(tmp_path / "bin", _IN_RANGE_BANNER)
    _on_path(monkeypatch, tmp_path / "bin")
    real = _fingerprint(str(fake))
    value = real.sha256 + "0" if field == "sha256" else getattr(real, field) + 1
    forged = dataclasses.replace(real, **{field: value})

    with pytest.raises(PaaError, match=_CHANGED) as refused:
        refuse_if_replaced(ProbedCommand([str(fake), "acp"], forged))

    assert refused.value.details["changed"] == [field]
```
This is the same-tick / ctime-restored / device-change / mode-change proof at the compare level: the real
`_fingerprint` of a real file, one field forged by hand — nothing of the unit is mocked. Kills M1 (`sha256`),
M2 (`st_ctime_ns`), M3 (`st_mode`). Needs `import dataclasses` and `_fingerprint` in the import list
(a private name, as `_shebang`/`_child_path_lookup` already are).

### P2 — should add
| Case | Sketch |
|---|---|
| P2-1 real `chmod 700` between probe and spawn | `os.chmod(fake, 0o700)` → `pytest.raises(PaaError, match=_CHANGED)`; `details["changed"] == ["st_mode", "st_ctime_ns"]` (verified on the branch). Same shape for the execute bit cleared (`0o644`) |
| P2-2 the thread gate's hostile banners | the six `_hostile_banners()` through `HarnessBinding.verify_installed_version` with `version_args=("-c", f"print({banner!r})")`: `output_chars == len(banner)` (LF-normalised), sentinel/padding absent from message, `repr(details)`, `repr(to_payload())`, `format_exception`. Kills M11 |
| P2-3 an `env`-shebang binary that passes the gate IS spawned | `#!/usr/bin/env sh` fake whose body writes the spawn marker on `acp`; `PATH = f"{bin_dir}:/usr/bin:/bin"`; through the door with the `_boot`/`_subprocess_sandbox` stand-ins → marker == "spawned\n". Replaces the weak guard at `:364-380` |
| P2-4 `_fingerprint` refuses a file that changes while it is being read | `monkeypatch.setattr(opencode_module.hashlib, "file_digest", mid_read_digest)` where `mid_read_digest(handle, algo)` appends a byte through a SECOND `open(..., "ab")`, flushes, then delegates to the saved real `hashlib.file_digest` → `pytest.raises(PaaError, match="changed while its identity was being read")`. Label the seam in a comment: it stands in for the mid-read moment only; the unit (`_fingerprint`) is untouched. Kills M6 |
| P2-5 non-regular file from the START | `os.mkfifo(bin_dir / "opencode", 0o755)` on PATH → `[RAN]` the branch refuses "capability probe failed" (`PermissionError`) — assert a NAMED refusal and that it happens under `_bounded`; and a directory swapped in before the spawn → `"no longer readable"`, `error_type == "IsADirectoryError"` (both verified on the branch) |
| P2-6 launcher: markup + newlines + 5000 chars | stub `version="[bold]x[/bold]\n\n"` / `"x" * 5000` → `"[" not in stderr`, no sentinel, the `-char version banner` length named |
| P2-7 `-S` with options inside the string | `#!/usr/bin/env -S -i NAME=value sh` → lookup `sh` (branch: `'NAME=value'`); quoted `-S "cmd --flag"` → dequote as env does (UNVERIFIED how common; I observed exit 127 for the quoted form in this sandbox, which makes it moot today) |
| P2-8 the unparseable refusal printed by the real door with a hostile banner | `test_the_opencode_door_prints_a_version_refusal_without_the_banner`'s twin with `[bold]{SENTINEL}[/bold] no version` → exit 2, "no parseable version" in the output, no `[`, no Traceback |

### P3 — nice to have
- P3-1 order: in the two re-pinned thread tests assert `"Python 3.99.0" not in repr(details)` BEFORE `details["output_chars"]`, so a revert names the leak instead of `KeyError`.
- P3-2 one chain reader: move `_chain_text` where both files can use it (or copy it) and walk BOTH `__cause__` and `__context__` breadth-first with a `seen` set.
- P3-3 shebang matrix: add `(b"#! /usr/bin/env sh\n", "sh")`, `(b"#!/usr/bin/env\tsh\n", "sh")`, and the over-long line — pin the KERNEL's view (`len(name) == 255 - len(prefix)`: `#!/usr/bin/env ` + 240 chars of a 300-byte line; the branch returns 241, one more than the kernel passes — settle the bound with the code reviewer); keep the four kernel-impossible cases but say in the docstring they pin the parser only.
- P3-4 launcher timed-out test: add `assert "22-char version banner" in completed.stderr` (`len("SENTINEL-vendor-banner")`).
- P3-5 route the two door tests through `_invoke_door`; compare `st_mtime_ns`/`st_ctime_ns` to the independent `stat` in `…carries_the_identity…`.
- P3-6 `parse_reported_version("")` → "0 chars" (boundary).

## 10. Hang-guard pattern (pytest-timeout is NOT installed)
Repo facts (FACT): the existing timeout pattern is `subprocess.run(..., timeout=...)` (`tests/evals/test_opencode_adapter.py:126-133`)
and `proc.wait(timeout=15.0)` (`:556`), plus `@pytest.mark.slow`; `grep -rn "signal.alarm|SIGALRM|setitimer|faulthandler" tests/ pyproject.toml -> nothing`.
Two forms, both validated in scratch:

(a) in-process, alarm-based — recommended for the two FIFO tests (the unit is a plain synchronous call):
```python
@contextlib.contextmanager
def _bounded(seconds: float, what: str) -> Iterator[None]:
    """Fail a synchronous call that hangs instead of waiting forever (pytest-timeout is not installed).
    The handler raises AssertionError on purpose: TimeoutError is an OSError subclass, and the probe's
    `except OSError` absorbed it in scratch and dressed the hang up as a named refusal."""
    def _expire(signum: int, frame: object) -> None:
        raise AssertionError(f"{what} hung: no answer after {seconds}s")
    previous = signal.signal(signal.SIGALRM, _expire)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
```
`[RAN]` with `raise TimeoutError(...)`: both FIFO tests "passed" `pytest.raises(PaaError)` with the message "…
no longer readable …" — a hang masquerading as the right refusal class; with `AssertionError`: both fail within
the bound with the message. SIGALRM is POSIX-only, and so are FIFOs, so the `mkfifo` skipif covers both.

(b) subprocess-with-timeout — the repo's own pattern, platform-neutral, for an async or thread-entangled unit:
run the probe/swap/compare in `[sys.executable, "-c", snippet]` with `subprocess.run(..., timeout=15)`; on a hang
the `TimeoutExpired` IS the failure. `[RAN]` the FIFO-before-spawn case as a child: `rc=124` under an outer
`timeout 5`. Do NOT use a thread + `future.result(timeout=…)`: the thread stays blocked in `open(2)` for the
rest of the session.
Also worth knowing: pytest's built-in `faulthandler_timeout` option only DUMPS tracebacks after N seconds —
observability, not a bound. The repo already passes `-o faulthandler_timeout=60` in its platform CI job
(`.github/workflows/ci.yml`, step `test platform-sensitive suites`), so the suite's hangs are visible there but
nothing stops them.

## 11. Long-run test (independent)
- Source: every refusal is produced by the real units against real files; mocks only collaborators (`shutil.which`,
  `subprocess.run`, `Runtime.build`, `get_sandbox`); nothing special-cased for the tests (the `_FLOOR` banner is
  derived from the registry, not restated).
- Load: per run two short subprocesses, three stats, two SHA-256 passes; no shared state; 6 × 117 tests leave nothing
  behind (`git status` clean).
- Hostile: covered for the ACP probe (markup, CRLF, 5000, 1 MiB, non-UTF-8, hanging, un-executable, non-plain
  shebang name); NOT covered for non-regular files (hang), `-S NAME=value` (false refusal), the thread gate's
  long banners.
- Operability: the refusals name the remedy; `changed`/`probed`/`current` details are asserted in three tests.
- Reversal: §3.3 — every fix has at least one failing test; the compare-at-the-door is pinned by exactly one
  test, which is enough but is a single point (an extra P2-3 spawn test keeps the honest side covered too).

## 12. Cross-issue interactions, out-of-scope, not verified
- `evals/harnesses/claude_code.py:133-143` still echoes `{shaped!r}` (the same-invariant leak in a sibling
  launcher; outside the write-set, already reported by the implementer as §11.1). No test in `tests/evals` asserts
  that text either way (`grep "could not parse an X.Y.Z version from" tests/evals -> none`) — FACT.
- `src/paa/thread/harness.py` is touched by two sibling PRs: this PR's hunk is one method (`:599-665`, +1 line)
  and its tests pin only that method's details — no cross-hunk test risk seen (INFERENCE).
- README/CHANGELOG not reviewed (out of TREV scope).
- UNVERIFIED: macOS/FreeBSD `env -S` and `st_ctime` semantics; Windows behaviour of the whole file (the sh/python
  fakes assume POSIX shebangs; the files are not in the platform job's subset, so Windows/macOS never exercises
  them — FACT — and would not pass there — INFERENCE); the docker backend; the implementer's `[RAN exp3]`
  same-tick experiment (I reproduced only the "passes with the digest ignored" half, M1).
- Boundary observation for the code reviewer (not a test finding): `_SHEBANG_BYTES = 256` reads one byte more
  than the kernel can use (§5.2 last row: 245 vs 244 chars for an over-long `#!/bin/cat ` line).
- Performance note for the code reviewer (not a test finding): the door hashes the binary twice per run
  (`_fingerprint` at `src/paa/acp/opencode.py:103`, called from `:160` and `:414`); proportional to size, uncapped
  by design (§12 of the implementer's report).

## 13. Scratch cleanup record
Scratch-only artifacts created under `/tmp/trev-290/`: the worktree `pre` (with `uv sync` venv), `pristine/`
copies of the ten changed files, `scripts/` (evidence, mutation-apply, prototypes), logs `failbefore-*.log`,
`pre-pin-evidence.log`, `pre-chain-evidence.log`, `post-edges.log`, `post-shebangs.log`, `mutations-fast.log`,
`pertest-{1,2,3}.log`, `passafter-{1,2,3}.log`. The scratch tree received: the PR's five test files, the branch's
five source files (for the "post" copy), one appended import shim (later overwritten), per-mutation edits (restored
after each), one scratch test module (deleted). Nothing was written to the real worktree: `git status --short`
empty, HEAD `2a42217d`, verified after the last run. Removal per protocol, DONE:
`[RAN git -C /home/z/projects/PAA/wt/fix-290-opencode-probe worktree remove --force /tmp/trev-290/pre -> exit 0]`;
`[RAN rm -rf /tmp/trev-290/ -> /tmp/trev-290 and /tmp/trev-290* no longer exist]`;
`[RAN git -C <wt> worktree list | grep -c trev-290 -> 0]`; `[RAN pgrep -af /tmp/trev-290 -> none]` before removal;
final real-worktree state `[RAN git status --short -> empty; git rev-parse HEAD -> 2a42217d72c806eed2a138e3cbd198c4beb153b1;
git branch --show-current -> fix/290-opencode-probe-hygiene]`. The one file this review created is this report.
