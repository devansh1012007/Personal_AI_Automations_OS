<!-- ORCH-DIGEST:START -->
agent: W1-IMPR-290 | role: IMPR | task: W1-IMPR-290 | issue: #290
status: DONE (R-290-005, R-290-007, R-290-008 DEFERRED with reason — all NIT-level, outside the compare site / pre-existing; NEED posted)
code_commits: 6470d24d, 717157f6 (branch fix/290-opencode-probe-hygiene, base 2a42217d) | files_changed: 8 (src/paa/acp/opencode.py, tests/acp/test_opencode_probe.py, tests/thread/test_harness_version_probe.py, tests/evals/test_opencode_adapter.py, tests/evals/test_harnesses.py, docs/interfaces/opencode-support.md, CHANGELOG.md, README.md)
tests: added 52 cases (probe 44->86, thread 11->17, evals adapter 30->33, harnesses 13->14; 11,782 -> 11,834 collected), changed 8 (re-pins strengthened, reader shared); scoped run: `pytest tests/acp tests/thread tests/evals/test_opencode_adapter.py tests/conventions -q -p no:cacheprovider -> 934 passed, 3 skipped in 284.23s`; ruff 0 on the 5 changed .py files; mypy 0 on opencode.py + the two type-clean test files; `scripts/status.py --check -> matches`
findings: BLOCKER 0 | MAJOR 3 | MINOR 6 | NIT 17   (reviewers) — all dispositioned: MAJOR 3/3 FIXED, MINOR 6/6 FIXED, NIT 14 FIXED + 3 DEFERRED (005 pre-existing, 007 + 008 outside the compare site)
verdict: n/a (improver)
ownership_violations: none (8 files, all in the WRITE-SET; `evals/harnesses/claude_code.py` untouched — ticket note in §7)
deferred_dependencies: 3 one-liners outside the write-set (COMMS NEED 2026-12-29T12:37:55Z): escape the `opencode` door's refusal print (`cli/acp.py:419`); exit-2 parity for the spawn-time identity refusal (`client()`); `docs/modules/eval.md:86` stale cites
out_of_scope_findings: 2 (claude_code launcher echo + its echo-pinning test; `cli/acp.py:419` unescaped print)
least_confident_about: the env -S model's reach beyond the shapes I ran against GNU env 9.7 here (`-i`/`-u PATH` inside the string change the child's lookup path to the system default — not modelled, §6); and that every regression pin is evidenced by a mutant rather than by failing on HEAD
confidence: high (every claim is a command+output or a read of the cited line; the 16 fail-before cases were run against HEAD's module in a scratch tree; 14 mutants were run one at a time and all died)
<!-- ORCH-DIGEST:END -->

# W1-IMPR-290 — resolve the review findings on the OpenCode probe hardening (#290)

Worktree `/home/z/projects/PAA/wt/fix-290-opencode-probe`, branch `fix/290-opencode-probe-hygiene`, start HEAD
`2a42217d` (`[RAN git rev-parse HEAD -> 2a42217d72c806eed2a138e3cbd198c4beb153b1]`, `git status --short -> empty`).
Run 20261229-issues, wave 1, improver. No agents spawned. `git branch --show-current` verified before each commit.

Inputs read in the order the brief gives: `briefs/W1-IMPR-290.md`, `W1-COMMON.md`, `templates/STANDING-ORDERS.md`,
both reviews in full (`W1-REV-290.md`, `W1-TREV-290.md`), `reports/w1-impl/W1-IMPL-290.md`, `AGENTS.md`.

## 1. Finding-by-finding disposition

Severity labels are the reviewers'. Every FIXED line carries the test that pins it; "FB" = fails on today's code
(HEAD's `opencode.py`, run in a scratch tree — §3.1); "MK" = passes on HEAD and is shown to fail under a named
mutant (§3.3).

### 1.1 Code review (`W1-REV-290.md`)

| Finding | Sev | Disposition | Where / evidence |
|---|---|---|---|
| R-290-001 FIFO/non-regular file hangs the probe / the pre-spawn compare | MINOR | **FIXED** | `src/paa/acp/opencode.py:145` `_open_regular` (non-blocking open + `fstat` + `S_ISREG`, refusal by name, never an `OSError` path), `:432` pre-probe `S_ISREG`, `:531` one-descriptor read-back; tests §3.2 FB ×6 |
| R-290-002 `#!/usr/bin/env -S NAME=value cmd` falsely refused | MINOR | **FIXED** | `src/paa/acp/opencode.py:272-336` (`_env_command`/`_split_string_command`/`_env_walk`); the end-to-end PAIR + 14 matrix rows, FB ×9 |
| R-290-003 claude_code follow-up ticket under-scoped (`test_claude_code_adapter.py:458` pins the echo) | NIT | **FIXED** (ticket text corrected, §7; no code — file outside the write-set) | `[VERIFIED tests/evals/test_claude_code_adapter.py:458]` `assert "banana" in completed.stderr` |
| R-290-004 digest prose overstates the same-tick case; window is milliseconds | NIT | **FIXED** | `FileIdentity` docstring (`:80`), `refuse_if_replaced` docstring (`:213`), the same-size test's docstring |
| R-290-005 unbounded capture read in the probe (pre-existing) | NIT | **DEFERRED** — pre-existing on main, same trust domain as executing the binary at all (a local memory DoS by a binary the operator chose to install); a bounded reader is a ~20-line change with its own blast radius, not a review-of-#290 item. Ticket text in §7 | `[VERIFIED src/paa/acp/opencode.py:452-460, :498-506]` `capture_output=True` + `communicate()` |
| R-290-006 the two thread re-pins do not assert the remedy | NIT | **FIXED** | `tests/thread/test_harness_version_probe.py:228, :266` `details["hint"] == "required version range: >=4.0.0"` |
| R-290-007 spawn-time identity refusal exits 1, every other `paa acp opencode` refusal exits 2 | NIT | **DEFERRED** — needs a second handler in `client()` (`cli/acp.py`), beyond "the compare site" the write-set allows; the implementer's D4 stands. Exact change in §7; NEED posted | `[VERIFIED src/paa/cli/acp.py:352-357]` |
| R-290-008 the `opencode` door prints resolver refusals unescaped | NIT | **DEFERRED** — `cli/acp.py:419` is not the compare site; one line (`rich.markup.escape(str(exc))`), exact text in §7; NEED posted. The new refusal is bracket-free by construction and pinned at the door | `[VERIFIED src/paa/cli/acp.py:419]` |
| R-290-009 `details["actual"]` disappears from the thread mismatch refusal (not additive) | NIT | **FIXED** as documented — the CHANGELOG bullet now states it | `CHANGELOG.md:28-40` (this PR's own #290 Security bullet) |

### 1.2 Test review (`W1-TREV-290.md`)

| Finding | Sev | Disposition | Where / evidence |
|---|---|---|---|
| R-290-T001 no test for a non-regular file, and the code hangs there | MAJOR | **FIXED** | `tests/acp/test_opencode_probe.py:872-966` (FIFO from the start, during the probe, before the spawn ×2 shapes, directory), `:1044` through the real door; `_bounded` guard `:164`; FB ×6, all with the alarm's message |
| R-290-T002 `env -S NAME=value cmd` falsely refused, no test would notice | MAJOR | **FIXED** | the PAIR `tests/acp/test_opencode_probe.py:516, :535` (assignment + resolvable command passes; + unresolvable command refused naming the COMMAND); matrix `:467-505`; FB ×2 + 7 rows; the skip-the-lookup mutant fails the pair |
| R-290-T003 the digest is asserted to be reported, never decisive | MAJOR | **FIXED** | `test_every_identity_field_is_decisive` `:713` — every field forged one at a time, refused naming exactly that field; kills M1 (stat-half-only), M2 (ctime), M3 (mode) |
| R-290-T004 `st_mode`, `st_ctime_ns`, `st_dev` never shown compared | MINOR | **FIXED** | the same parametrized test + `test_a_real_change_to_the_file_...` `:796` (a real `chmod 700`, the execute bit cleared, a retargeted symlink, a truncation) |
| R-290-T005 "refused BEFORE spawn" is structural; the over-refusal guard is weak | MINOR | **FIXED** | `test_an_unresolvable_shebang_is_refused_before_any_spawn` `:1126` (marker absent, runtime never booted, exit 2; MK M19) + `test_an_env_shebang_the_sandbox_path_resolves_is_spawned_by_the_door` `:1095` (MK over-refusal) + `test_a_python_launcher_..._passes_the_gate` `:557` |
| R-290-T006 hostile banners pinned for the ACP probe only | MINOR | **FIXED** | `tests/thread/test_harness_version_probe.py:317-341` (six banners through the real gate; kills M11) + `tests/evals/test_opencode_adapter.py:343-370` (markup + newlines, newlines, 5000 chars through the real launcher) |
| R-290-T007 `_fingerprint`'s in-read refusal has no test | MINOR | **FIXED** | `test_a_file_changing_while_its_identity_is_read_is_refused` `:821` (the `hashlib.file_digest` seam, labelled; kills M6) |
| R-290-T008 re-pins fail with `KeyError`; thread chain test thinner than the acp reader | NIT | **FIXED** | P3-1: bytes-ABSENT asserted before the length in both re-pins; P3-2: `_chain_text` now breadth-first over `__cause__` AND `__context__` with a seen set (`:187`), shared with the thread file |
| R-290-T009 shebang matrix pins kernel-impossible shapes, omits the ones it can produce | NIT | **FIXED** (P3-3): rows `#! /usr/bin/env sh`, a tab separator, `#!/usr/bin/env python3`, `-S sh`, and 9 `-S` forms; the four kernel-impossible rows KEPT and labelled in the matrix as pinning the parser only. The >256-byte one-char over-read is **DECLINED** (§4) | `tests/acp/test_opencode_probe.py:467-505` |
| R-290-T010 launcher's timed-out refusal does not assert the partial length | NIT | **FIXED** (P3-4) | `tests/evals/test_opencode_adapter.py:482` `"22-char version banner"`; kills M14 |
| R-290-T011 two door tests default the workspace to the real cwd; identity test omits mtime/ctime | NIT | **FIXED** (P3-5) | both routed through `_invoke_door` (`:1161, :1208`); `test_the_probed_command_carries_the_identity...` `:585` compares `st_mtime_ns`/`st_ctime_ns` |
| R-290-T012 two counts in the implementer's report are off | NIT | **FIXED** as a correction of record: three no-version variants fail on main (not two); three tests assert `sha256` (not two). No code | §3.1 of TREV |

Also landed from the TREV's P2/P3 sketches: P2-7 (`-S 'sh --flag'` → one command name with a space — what env 9.7
actually looks up), P2-8 (`test_the_opencode_door_prints_an_unparseable_refusal_with_its_length_only` `:1183`), P3-6
(`tests/evals/test_harnesses.py:201` an empty banner is "0 chars").

## 2. Code changes per file, with rationale

### `src/paa/acp/opencode.py` (the only source file changed)

**The hang (R-290-001 / R-290-T001).** `_fingerprint` and `_read_head` opened the binary with a blocking
`open(path, "rb")`; a FIFO swapped in for it at either read waits for a writer forever. On main the same swap failed
cleanly (execve of a FIFO → `SandboxError`), so the hardening had turned a clean failure into a silent hang.

- `_OPEN_FLAGS` (`:54`) — `O_RDONLY | O_NONBLOCK | O_BINARY` (`getattr` defaults for Windows, which has no
  `O_NONBLOCK` and needs `O_BINARY` so the digested bytes are not translated).
- `_FILE_TYPES` (`:60`) — the stat type bits named: the noun the message uses and the key the details carry. Fixed
  prose, bracket-free, because the `opencode` door prints resolver refusals as rich markup unescaped (`cli/acp.py:419`).
- `_non_regular_refusal(mode)` (`:130`) — the one refusal, by name, for whatever is at the binary's path but is not a
  regular file: `"the OpenCode binary is not a regular file but a FIFO (named pipe) — refusing to read it or to spawn
  it: the probe verifies regular files only, and opening a FIFO waits for a writer; reinstall the verified OpenCode
  build and retry"`, `file_type="fifo"`, `st_mode=<int>`. No path in it, by design: the same refusal is produced at
  resolver time, where the door prints details unescaped.
- `_open_regular(path) -> BufferedReader` (`:145`) — `os.open(path, _OPEN_FLAGS)`, `fstat` on the descriptor,
  `S_ISREG` or the refusal; the descriptor is closed on every failure path. The refusal is raised by name and never
  left to an `OSError` path — a non-regular file opens without one. The callers' `except OSError` branches therefore
  see only vanish/unreadable/socket (`ENXIO`) and the non-regular refusal passes through them untouched (`PaaError`
  is not an `OSError`).
- `_fingerprint(handle) -> tuple[FileIdentity, bytes]` (`:166`) — now takes the OPEN handle and returns the identity
  and the first `_SHEBANG_BYTES`. The stat bracket is taken before the first read and after the last, so the head
  read is bracketed too.
- `resolve_opencode_acp_command` (`:432`, `:531`) — the pre-probe `os.stat` refuses a non-regular file before any
  probe is spawned (a FIFO from the start used to be refused as a generic "capability probe failed /
  `PermissionError`"); the read-back reads the shebang and the identity through ONE descriptor. That also closes a
  small race the two-open read had: a swap between `_read_head` and `_fingerprint` left the interpreter check
  describing one file and the identity another (pinned by the TWO-OPEN mutant, §3.3). `_read_head` is gone.
- `refuse_if_replaced` (`:213`) — opens through `_open_regular`; the docstring now says the residual window is the
  milliseconds of the client's construction and the fork before `execve` (R-290-004), not microseconds.
- `FileIdentity` docstring (`:80`) — R-290-004: what the stat half cannot prove (kernel-tick timestamps; coarse or
  forged ctime), why the same-tick case cannot hide in either real window (the file's ctime is two spawns old), what
  the digest is for (independence from timestamp semantics this code cannot verify), and that every field is decisive.

**The false refusal (R-290-002 / R-290-T002).** GNU `env` treats `NAME=value` words as assignments and runs the
command after them; the kernel passes a shebang's optional argument as ONE argv word, so in
`#!/usr/bin/env -S NAME=value cmd` the options, the assignments and the command all live inside the `-S` string.

- `_env_command` (`:272`) — if the first whitespace word is a short-option cluster containing `-S`, the string is
  the raw remainder of the argument after `-S` (the kernel gives env exactly one word, so `-vS cmd` and
  `-Scmd --flag` are the same string); if it starts with `--split-string=`, the string is the raw remainder after
  `=`; otherwise the whitespace words walk as before.
- `_split_string_command` (`:302`) — `shlex.split` of the string (quotes group words, a backslash escapes the next
  character — what env does; `[RAN fd_facts.py]` `-S 'sh --flag'` makes env look up ONE program named `sh --flag`,
  exit 127). An unterminated quote raises `ValueError` and the read returns `None`: env itself exits 125 on it, so
  the probe never passes and there is nothing to refuse.
- `_env_walk` (`:311`) — the first word that is neither an option nor an assignment is the command. Any word
  containing `=` is an assignment (`[RAN fd_facts.py]` `env '1bad=x' sh`, `'=x' sh`, `'a=b=c' sh` all run `sh`) — so
  it is never the command, except after `--` where everything is the command. `-C DIR`, `-u NAME` and their long
  forms consume the next word. A word containing `${` returns `None`: `${VAR}` is expanded by env before it decides
  anything (`[RAN env_s.py]` `-S ${HOME}` expands; bare `$HOME` is env's own exit 125), so the name is not this
  function's to know and it refuses nothing.
- `#` comments are NOT modelled (`[RAN env_hash.py]`: a `#` opening a word starts a comment; glued to a word it is
  literal). On a shebang line a comment can only follow the command, and a string that opens with one never passes the
  probe (env runs the script itself; the kernel refuses the recursion). Stated in the docstring.
- The four kernel-impossible plain shapes (`-i node`, `-C /tmp node`, `-u NAME node`, `-- node`) keep their
  pre-existing argv reading — they reach env as one word it refuses with 125, so they never reach the check.

No change to `src/paa/evals/harnesses.py`, `evals/harnesses/opencode.py`, `src/paa/thread/harness.py`,
`src/paa/cli/acp.py` or `tests/acp/test_opencode_adapter.py`: the thread gate, the launcher and the parser were
already right; their findings were missing tests, a docstring, or outside the write-set. Their `path:line` cites are
therefore unchanged; `opencode-support.md:28` was re-pointed for `opencode.py`'s new line numbers
(`:273 -> :381`, `:145 -> :213`, both read at the target) and its ACP-door row states the new facts.

### `docs/interfaces/opencode-support.md`, `CHANGELOG.md`, `README.md`

- The ACP-door row now says every identity field is compared with the moved ones named, every read is a non-blocking
  open that refuses a FIFO by name, and `-S NAME=value cmd` strings are read as env reads them.
- The #290 Security bullet (this PR's own) gains the `-S` fact, the FIFO refusal, "every identity field is decisive",
  and the removal of the thread gate's `details["actual"]` (R-290-009). No other bullet touched.
- README: STATUS regenerated with `scripts/status.py --write` in BOTH commits that add tests (11,782 → 11,824 →
  11,834); Build-status rows bumped by this work's deltas only, in place (acp 158 → 200, thread 207 → 213,
  evals 198 → 202); the STATUS markers stay at lines 328/331.

## 3. Test changes

### 3.1 Fail-before on today's code

`[RAN PYTHONPATH=<scratch tree with HEAD's opencode.py> pytest tests/acp/test_opencode_probe.py -o addopts= -q -rfEs
--tb=line -> 16 failed, 70 passed in 48.92s]` (full log: `/tmp/impr-290/out/failbefore-probe-head.log`). The scratch
tree is a symlink farm of `src/paa` with only `opencode.py` replaced by `git show HEAD:…` (no forbidden git command;
the editable install is a `.pth`, so `PYTHONPATH` wins). The hang cases are bounded by the guard and fail with its
own message:

| Test (HEAD's module) | Failure recorded |
|---|---|
| `test_a_fifo_swapped_in_before_the_spawn_..._never_hung[fifo]`, `[symlink to a fifo]` | `AssertionError: the spawn-time compare hung: no answer after 5.0s` |
| `test_a_fifo_swapped_in_while_it_was_being_probed_is_refused_never_hung` | `AssertionError: the post-probe read-back hung: no answer after 10.0s` |
| `test_the_opencode_door_refuses_a_fifo_swapped_in_before_the_spawn_by_name` | `the door died on AssertionError("the door's spawn-time compare hung: no answer after 20.0s")` — through the real door, `CliRunner` |
| `test_an_identity_refusal_carries_no_vendor_bytes_in_its_chain[FIFO swapped in]` | `the spawn-time compare hung: no answer after 5.0s` |
| `test_a_fifo_from_the_start_is_refused_by_name_before_any_probe` | `Regex 'not a regular file' did not match "OpenCode ACP capability probe failed (error_type='PermissionError')"` |
| `test_a_directory_swapped_in_before_the_spawn_is_refused_by_name` | did not match `"…no longer readable before the spawn… (binary='/tmp/…/opencode', error_type='IsADirectoryError')"` |
| `test_a_dash_s_shebang_with_an_assignment_passes_when_its_command_resolves` | `PaaError: installed OpenCode's shebang names an interpreter name of 20 characters through `env`… (interpreter_chars=20…)` |
| `test_a_dash_s_shebang_with_an_assignment_is_still_refused_for_an_unresolvable_command` | `KeyError: 'interpreter'` — refused, but for the assignment, not the command |
| matrix rows `-S NAME=value sh`, `-S NAME=value sh --flag`, `-S -i NAME=value sh` | `assert 'NAME=value' == 'sh'` |
| matrix row `-S -u NAME NAME=value sh` | `assert '-u' == 'sh'` |
| matrix row `-S 'sh --flag'` | `assert "'sh" == 'sh --flag'` |
| matrix rows `-S 'sh`, `-S ${HOME}` | `assert "'sh" == None`, `assert '${HOME}' == None` |

`[RAN PYTHONPATH=<scratch with main's evals/harnesses.py> pytest tests/evals/test_harnesses.py -k
"zero_chars or names_the_input_length" -> 2 failed]` — `test_an_empty_banner_is_refused_as_zero_chars` fails on
main's parser (`Actual message: "no X.Y.Z version found in ''"`) and passes on the branch; relative to this branch's
HEAD it is a regression pin.

### 3.2 What the new tests pin, and how each is shown to matter

| Test | Pins | Evidence it can fail |
|---|---|---|
| `test_a_fifo_swapped_in_before_the_spawn_is_refused_by_name_never_hung[fifo, symlink to a fifo]` | refused by name (`file_type == "fifo"`), cause/context `None`, back within 5 s | FB (hung); MK NONREG, NONREG-door |
| `test_a_fifo_swapped_in_while_it_was_being_probed_is_refused_never_hung` | the fake swaps itself on its `acp` run; the read-back refuses by name within 10 s | FB (hung); MK TWO-OPEN |
| `test_a_fifo_from_the_start_is_refused_by_name_before_any_probe` | refused by name at the pre-probe stat — the refusal names the file, not a probe's `PermissionError` | FB; MK PRE |
| `test_a_directory_swapped_in_before_the_spawn_is_refused_by_name` | `file_type == "directory"`, not `IsADirectoryError` | FB; MK NONREG |
| `test_the_opencode_door_refuses_a_fifo_swapped_in_before_the_spawn_by_name` | through `paa acp opencode`: exit 1, `"not a regular file but a FIFO"`, `file_type='fifo'`, no spawn, door completes | FB (hung, bounded); MK NONREG |
| `test_a_dash_s_shebang_with_an_assignment_passes_when_its_command_resolves` | `-S PAA_PROBE_SENTINEL=1 sh`: the gate passes AND the fake prints the banner only when the assignment reached the shell (exit 3 otherwise) | FB; MK ENV-B, ENV-A, OVER |
| `test_a_dash_s_shebang_with_an_assignment_is_still_refused_for_an_unresolvable_command` | the same shape with a command the sandbox PATH lacks: refused, `details["interpreter"] == <the command>` | FB; MK ENV-B, ENV-A, M19 |
| `test_a_python_launcher_the_sandbox_path_resolves_passes_the_gate` | `#!/usr/bin/env python3` passes (`python3` is on `/usr/local/bin:/usr/bin:/bin`) | MK OVER |
| `test_an_env_shebang_the_sandbox_path_resolves_is_spawned_by_the_door` | `#!/usr/bin/env sh` passes the gate and IS spawned (marker written), exit 1 by the handshake, never a refusal | MK OVER |
| `test_an_unresolvable_shebang_is_refused_before_any_spawn` | exit 2, spawn marker absent, runtime stand-in never booted | MK M19 |
| `test_every_identity_field_is_decisive` ×7 | the file unchanged; a forged identity differing in ONE field is refused, `changed == [field]`, `probed`/`current` carried | MK M1 (`sha256`), M2 (`st_ctime_ns`), M3 (`st_mode`) |
| `test_a_real_change_to_the_file_..._naming_what_moved` ×4 | a real `chmod 700` / cleared execute bit → `changed == ["st_mode", "st_ctime_ns"]` (mtime, size, digest unmoved); a retargeted symlink → `st_ino` moved, mode not; a truncation → size + digest moved, inode/mode not | MK M2, M3 |
| `test_a_file_changing_while_its_identity_is_read_is_refused` | a byte appended mid-read → "changed while its identity was being read", no chain | MK M6 |
| `test_an_identity_refusal_carries_no_vendor_bytes_in_its_chain` ×5 | the banner carried the sentinel; no byte of it in message/details/payload/chain for overwrite, FIFO, chmod, retarget, vanish | FB (the FIFO case); sweep pin otherwise |
| `test_the_opencode_door_prints_an_unparseable_refusal_with_its_length_only` | markup + newlines + prose through the door: exit 2, `output_chars=<len>`, no `[`/`]`, no bytes, no traceback | pin (the shapes that would break the unescaped print) |
| matrix: `python3`, `#! /usr/bin/env sh`, tab, `-S sh`, `--split-string=…`, `-vS sh` | the kernel-producible shapes the code already handled | pin |
| `test_the_gate_refuses_a_hostile_banner_with_its_length_only` ×6 (thread) | markup, LF, CRLF, 5000 ×2, markup + newlines: `output_chars == len(banner.strip())` — the WHOLE banner, raw chars — and no byte anywhere | MK M11 |
| `test_the_launcher_refuses_a_hostile_banner_with_its_length_only` ×3 | markup + newlines (19), newlines (15), 5000 chars (200 — the bounded slice's length) | pin |
| `test_the_launcher_refuses_a_timed_out_probe_without_its_partial_output` (changed) | `"22-char version banner"` — not the 23 a newline would make | MK M14 |
| the two thread re-pins (changed) | bytes ABSENT first, then the length, then the remedy `hint` | order change (R-290-T008) |
| `test_the_opencode_door_refuses_to_spawn_a_binary_replaced_after_its_probe` (changed) | the banner carried the sentinel; `SENTINEL not in result.output` | pin |

Helper changes: `_write_executable` unlinks an existing path before writing (a FIFO left at the path by a swap test
would block the very write — my own smoke script hung exactly there); `_bounded(seconds, what)` is the SIGALRM guard
whose handler raises `AssertionError` (a `TimeoutError` is an `OSError` and the probe's handler absorbed it in
scratch); `_chain_text` walks both links breadth-first with a seen set; `_door_completed` asserts the door ended in
`SystemExit` so a hang inside `CliRunner` reads as "the door died on …", not as a bare `assert in`.

### 3.3 Mutants (one at a time, scratch tree; control 136 passed)

`[RAN /tmp/impr-290/scripts/mutate.py, mutate_m11.py, mutate_siblings.py]` (logs `/tmp/impr-290/out/mutants-*.log`).

| Mutant | Result | Killed by |
|---|---|---|
| M1 decide on the stat half only, digest still reported | 1 failed | `test_every_identity_field_is_decisive[sha256]` |
| M2 `st_ctime_ns` dropped from the decision | 3 failed | the ctime row + both chmod rows |
| M3 `st_mode` dropped | 3 failed | the mode row + both chmod rows |
| M6 in-read check removed | 1 failed | `test_a_file_changing_while_its_identity_is_read_is_refused` |
| M19 shebang check skipped | 5 failed | incl. `test_an_unresolvable_shebang_is_refused_before_any_spawn` |
| ENV-A every `-S` string skips the lookup | 9 failed | incl. the PAIR's second half — exactly the half-fix the pair exists for |
| ENV-B HEAD's `_env_command` restored | 9 failed | 7 matrix rows + both halves of the pair |
| OVER over-refusal: every `env` shebang refused | 3 failed | the pair's first half, the python3 launcher, the spawned `env sh` |
| NONREG blocking `open()`, no `S_ISREG` (the pre-fix read) | 6 failed, each within the guard | every FIFO case + the directory + the door |
| PRE pre-probe `S_ISREG` check removed | 1 failed | FIFO from the start |
| TWO-OPEN head read on a separate blocking open of the path | 1 failed (12 s) | FIFO during the probe |
| M11 thread `output_chars = len(output[:160])` | 2 failed (control 17 passed) | the two 5000-char rows |
| M14 launcher partial length without `.strip()` | 1 failed (control passed) | the timed-out test |

The three surviving mutants the TREV named (M6, M11, M14) and the three the orchestrator's brief named (M1-M3) are
all dead.

## 4. Optimisations applied / declined

| # | Item | Verdict |
|---|---|---|
| 1 | one-descriptor read of shebang + identity | applied — one open instead of two, and the interpreter check and the identity can no longer describe two files |
| 2 | pre-probe `S_ISREG` on the existing stat | applied — 3 lines; the FIFO-from-the-start refusal names the file instead of a probe's `PermissionError` |
| 3 | `--split-string=` long form and `-S` closing a short-option cluster | applied — 2 lines each, same bug class (`--split-string=cmd --flag` mis-parsed to `--flag`) |
| 4 | `${VAR}` in a `-S` string returns `None` | applied — 2 lines; without it `#!/usr/bin/env -S ${FOO}` would be refused as "an interpreter name of 6 characters" |
| 5 | `#` comments in `-S` strings | **declined** — never reachable past the probe on a shebang line; `shlex`'s comment rule differs from env's for a glued `#` |
| 6 | clear `O_NONBLOCK` after the `S_ISREG` check | **declined** — a no-op on a regular file's reads on Linux/macOS/FreeBSD; clearing needs `fcntl`, which Windows does not have; digest parity through the flag verified |
| 7 | fd-based exec (close the ms window) | declined — sandbox backends, outside the write-set (the implementer's deferred dependency) |
| 8 | bounded reader for the probe capture (R-290-005) | deferred — ticket in §7 |
| 9 | `_SHEBANG_BYTES = 256` (one byte more than the kernel can use) | **declined** — a shebang argument ≥ 253 bytes long is not a shape any install ships; the difference can only matter for a command name whose first 244 characters resolve and whose 245th differs; noted as residual |
| 10 | cache the digest / hash once | not worth it — the pre-spawn pass IS the check |

## 5. Scoped commands and results (final tree = HEAD `717157f6`)

- `[RAN pytest tests/acp tests/thread tests/evals/test_opencode_adapter.py tests/conventions -q -p no:cacheprovider -> 934 passed, 3 skipped in 284.23s]` (the 3 skips are the pre-existing extras-gated ones). Run on the working
  tree before the commits; the committed tree is byte-identical (`[RAN cmp]` of all 8 files against snapshots).
- `[RAN pytest tests/acp/test_opencode_probe.py -o addopts= -q -> 86 passed in 3.47s]` (44 at HEAD).
- `[RAN pytest tests/thread/test_harness_version_probe.py -> 17 passed in 1.58s]` (11 at HEAD).
- `[RAN pytest tests/evals/test_opencode_adapter.py -k "hostile_banner or timed_out_probe" -> 4 passed in 18.79s]`;
  the whole file is in the 934.
- `[RAN pytest tests/evals/test_harnesses.py -> 14 passed in 0.17s]`.
- Intermediate commit-1 tree: `[RAN pytest <five test files> tests/conventions/test_docs_references.py -> 170 passed in 107.46s]`.
- `[RAN ruff check <5 changed .py files> -> All checks passed!]`; `[RAN mypy src/paa/acp/opencode.py
  tests/acp/test_opencode_probe.py tests/thread/test_harness_version_probe.py -> Success: no issues found in 3 source files]`
  (the probe file's two pre-existing `exc.details` errors on `BaseException` are gone: the helper now takes `PaaError`).
  `[RAN mypy tests/evals/test_opencode_adapter.py -> 30 errors]` = the 30 that file already had at HEAD (partially
  annotated pre-existing tests; my added test is fully annotated); `mypy src` is the CI gate and is clean.
- `[RAN scripts/status.py --check -> status: README.md block matches the generated block]` after each commit.
- `[RAN git diff -U0 -- src tests | grep -c '# noqa\|cast(\|# type: ignore\|noqa:' -> 0]` on added lines.
- Not run: the full `pytest tests/` (orchestrator's gate), `mypy src` in full, any `gh`, any network, any push.

Commits (explicit paths, `git commit -F <msgfile> -- <paths>`, branch verified before each):

| sha | subject | files |
|---|---|---|
| 6470d24d | fix(acp): the OpenCode probe never blocks on a FIFO swapped in for the binary, and reads env -S shebangs as env does | `src/paa/acp/opencode.py`, `tests/acp/test_opencode_probe.py`, `docs/interfaces/opencode-support.md`, `CHANGELOG.md`, `README.md` |
| 717157f6 | test(thread,evals): pin the siblings' banner-length refusals for hostile banners and partial output | `tests/thread/test_harness_version_probe.py`, `tests/evals/test_opencode_adapter.py`, `tests/evals/test_harnesses.py`, `README.md` |

## 6. Residual risks for the delta reviewer

1. **Regression pins pass on HEAD by nature.** 36 of the 52 new cases assert behaviour that already existed
   (26 in the probe file — the forged-field seven, the real-mutation four, the mid-read one, P1-5, P2-3, the
   python3 launcher, the six kernel-producible matrix rows, P2-8, the four non-FIFO chain-sweep rows — plus the
   thread six, the launcher three and the parser boundary); their evidence is the mutant kill column in §3.3, not a
   failure on HEAD. 16 fail on HEAD (§3.1).
2. **`-S -i` / `-S -u PATH` change the child's lookup path** to the system default (`/bin:/usr/bin`), not the
   sandbox PATH; the check consults the sandbox PATH (a superset). A name present only in `/usr/local/bin` would pass
   the check and exit 127 mid-session. `[RAN fd_facts.py]` `-S -i NAME=x sh` runs `sh` and fails only for the cleared
   PATH. Not modelled; no operator installs a build with `-i` in its shebang (it also drops `HOME`).
3. **The kernel-impossible matrix rows** (`-i node`, `-C /tmp node`, `-u NAME node`, `-- node`) still assert the
   argv reading of a shape the kernel cannot produce. They are labelled as such; the real shapes are pinned around
   them. A `-S` past the first whitespace word is treated as a plain flag — impossible from a kernel shebang.
4. **`#` comments in `-S` strings are not modelled**; reachable only for a probe that cannot pass.
5. **`O_NONBLOCK` stays set on the regular-file descriptor.** No-op for regular-file reads on every platform this
   file can run on; digest parity through the flag verified here. If a future platform made it matter, `file_digest`
   would read short or return `None`, and the stat bracket would catch the size mismatch but the digest would be
   wrong — not refused. Unverified on non-Linux.
6. **Windows.** `O_NONBLOCK` is absent, so the open is blocking there; a FIFO swap is not a Windows shape (named
   pipes are `\\.\pipe\` paths, not `which` results); `O_BINARY` was added so the digest is not CRLF-translated. The
   whole file is POSIX-tested only (the new hang cases skip without `mkfifo`, as does everything else in it).
7. **The SIGALRM guard scopes one synchronous call.** While it is active, anything else that blocks in the same
   thread is reported as the guarded call's hang. pytest-timeout is not installed; the repo passes
   `-o faulthandler_timeout=60` in CI only for visibility.
8. **A private helper crosses test modules**: `tests/thread/test_harness_version_probe.py` imports `_chain_text`
   from `tests.acp.test_opencode_probe` (precedent: `tests/thread/test_merge_gate.py` imports `_crash_mid_stint`
   from `tests.thread.test_crash_truth`). One reader, both files.
9. **The mid-read test monkeypatches `hashlib.file_digest`** — a seam that stands in for the timing only; the unit
   under test is untouched. Labelled in the test.
10. **The 1 MiB banner is not in the thread set**: a `-c` argument is capped at 128 KiB (`MAX_ARG_STRLEN`); 5000
    characters already kill the `[:160]` mutant. The ACP probe covers 1 MiB.
11. **The launcher reports a bounded slice's length** (200 of 5000 characters) — the pre-existing design
    (`_BANNER_PARSE_CHARS`), now pinned as what it is.
12. **R-290-007 / R-290-008 remain**: the spawn-time identity refusal still exits 1, and the `opencode` door still
    prints resolver refusals unescaped. Every resolver-time refusal, the new one included, is bracket-free by
    construction and no path rides in it; the door is pinned for markup, newlines, the shebang refusal and the FIFO
    refusal.
13. **The same-tick window inside one read**: an in-place same-size rewrite between the head read and the digest is
    invisible to the fstat bracket on a tick-granular filesystem; the pre/post probe compare covers it because the
    file's ctime is two spawns old (the reviewer's M1 reasoning).
14. **`chmod` back still refuses** (`changed == ['st_ctime_ns']`): a legitimate metadata change in the window is a
    refusal by design, recoverable by re-running (the implementer's documented trade; my smoke run reproduced it).
15. **README Build-status rows** remain far below measured counts (pre-existing; bumped by deltas only).
16. **Other open reviews share this tree**: `src/paa/thread/harness.py` is unchanged here, so sibling PRs need no
    new re-pointing from this work; `opencode-support.md:28` is the only doc citing `opencode.py` lines.

Long-run test (standing order 9): **Source** — both defects fixed where produced (the one opener every read uses; the
one parser of the shebang argument), not at a call site; no swallow (every failure named by type), no
sleep/retry/timeout added to the product (the alarm is test-only), no flag, no special-cased input. **Load** — per
launch: one fewer open than before, the same two short subprocesses, three stats, two SHA-256 passes; the non-blocking
open adds one flag to a syscall. Nothing accumulates. **Hostile** — FIFO, symlink-to-FIFO, directory, device type
bits (by construction of `_FILE_TYPES`), a socket (`ENXIO` → the existing `OSError` refusal), markup/newlines/5000
chars/1 MiB/CRLF banners at all three siblings, unterminated quotes and `${VAR}` in `-S` strings (refuse nothing,
let the probe decide). **Operability** — every refusal says what and what to do; `changed`/`probed`/`current`/
`file_type` say which field or file type. **Reversal** — revert 6470d24d and the 16 fail-before cases hang (bounded
by the guard) or mis-refuse; revert the `_env_command` hunk alone and ENV-B's 9 failures return; drop the digest from
the decision and the `sha256` row fails; re-block the open and 6 cases fail.

## 7. Ticket-ready notes (outside the write-set; NEED posted `COMMS.md` 2026-12-29T12:37:55Z)

1. **`evals/harnesses/claude_code.py` has the identical banner echo** (R-290-003, corrected scope). Leak sites
   `[VERIFIED]`: `:93` `_BANNER_ECHO_CHARS = 200`, `:133-137` `_bounded_output`, `:140-144` `_unparseable_refusal`
   with `{shaped!r}`, `:164-168` the partial stdout on timeout (`shaped = _bounded_output(exc.stdout)`). Fix shape:
   the launcher's 6612fc3f — `_unparseable_refusal(banner_chars, range_str)`, `len(_parsed_output(exc.stdout).strip())`
   for the partial output, docstrings. **The follow-up MUST re-pin `tests/evals/test_claude_code_adapter.py:458`**
   (`assert "banana" in completed.stderr` — it asserts the echo, not only the prefix): assert the bytes ABSENT, the
   `6-char version banner` length, the range and the `correct the VENDOR FACTS block` remedy; add the markup and
   the timed-out tests the opencode file has.
2. **`src/paa/cli/acp.py:419`** (R-290-008): `console.print(f"[red]opencode ACP refused:[/red] {exc}")` → escape
   `str(exc)` with `rich.markup.escape`, as `client()` does at `:353`; then the resolver refusals may carry a path.
   One line; a door test for a path with a bracket should follow (CI hosts allow such names; this sandbox's
   filesystem refuses to create them).
3. **`src/paa/cli/acp.py` `client()`** (R-290-007): a `PaaError` raised by `refuse_if_replaced` is caught by the
   `except (PaaError, ConnectionError, TimeoutError, RuntimeError)` at `:352` and exits 1 ("acp client failed"); every
   other `paa acp opencode` refusal exits 2 with "opencode ACP refused:". Four lines for parity; a contract decision
   for the orchestrator, not a defect.
4. **Bounded reader for the probe capture** (R-290-005): `src/paa/acp/opencode.py` `capture_output=True` +
   `communicate()` reads everything the binary writes within `timeout_seconds`; the sandbox's own reads are capped
   (`max_capture_bytes`, `_read_capped` in `subprocess_backend.py`). ~20 lines; local memory DoS only.
5. **`docs/modules/eval.md:86`** cites `evals/harnesses/opencode.py:184` (`_run_vendor`), `:267`
   (`_write_mcp_config`), `:79` (VENDOR FACTS); the targets are `:281`, `:260`, `:78` (`[RAN grep]`). Lock-invisible
   (non-blank lines).

Out-of-scope observations, not findings: a `pytest tests/conventions` run from another session was visible in
`pgrep` while this work ran and was left alone; nothing else.

## 8. Scratch

`/tmp/impr-290/` (scripts, the `pre`/`mut` symlink trees, `evals-mut`, snapshots, logs). Nothing was written to the
worktree from scratch: `[RAN git status --short -> empty]` after the two commits; `src/paa/thread/harness.py`
`[RAN cmp]` against HEAD's content, unchanged. One assert in a scratch harness stopped a write that would have gone
through a directory symlink into the worktree (`mut/src/paa/thread` was a symlink to the real directory) — the
directory was rebuilt as per-file symlinks before the M11 mutant ran. No process left running.
