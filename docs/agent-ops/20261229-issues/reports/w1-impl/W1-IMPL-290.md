<!-- ORCH-DIGEST:START -->
agent: W1-IMPL-290 | role: IMPL | task: W1-IMPL-290 | issue: #290
status: DONE
code_commits: f12e33ae, ef341091, 9c3b52ab, 39c0c9a2, 6612fc3f, ad99d8a1, 2a42217d (branch fix/290-opencode-probe-hygiene, base 69f76506) | files_changed: 13 (src/paa/acp/opencode.py, src/paa/cli/acp.py, src/paa/evals/harnesses.py, src/paa/thread/harness.py, evals/harnesses/opencode.py, tests/acp/test_opencode_probe.py, tests/acp/test_opencode_adapter.py, tests/thread/test_harness_version_probe.py, tests/evals/test_opencode_adapter.py, tests/evals/test_harnesses.py, docs/interfaces/opencode-support.md, CHANGELOG.md, README.md)
tests: added 45 (11,737 -> 11,782 collected), changed 17 (re-pins: 14 mocked adapter tests moved onto a real scratch file, 2 thread assertions, 1 launcher assertion); scoped run: `pytest tests/acp tests/thread -p no:cacheprovider -> 574 passed, 3 skipped`; `pytest tests/evals/test_opencode_adapter.py -> 30 passed`; `pytest tests/conventions -> 277 passed`; `ruff check <8 changed .py files under src+tests> -> All checks passed`; `mypy <4 src files> -> Success`; `scripts/status.py --check -> matches`
findings: BLOCKER 0 | MAJOR 0 | MINOR 0 | NIT 0   (implementer; out-of-scope findings listed below, 7)
verdict: n/a (implementer)
ownership_violations: none (13 files, all in the WRITE-SET; the brief's `src/paa/evals/harnesses/opencode.py` does not exist and was read as `evals/harnesses/opencode.py`)
deferred_dependencies: none blocking — fd-based exec to close the microsecond window before execve needs `src/paa/acp/client.py` + sandbox backends (outside write-set); optional: an exit-2 handler for the spawn-time identity refusal (4 lines in `client()`)
out_of_scope_findings: 7 (claude_code launcher has the identical banner echo; docs/modules/eval.md:86 stale launcher citations; opencode-support.md rows 8-18 a stale duplicate block; README Build-status rows far below measured counts; docker-backend host-path refusal still absent; unbounded banner read; the door's unescaped print safe by convention only)
least_confident_about: the digest + ctime added to the brief's stat identity (required to make "provably" true on a kernel-tick filesystem, measured; a cost the brief did not ask for), and the `list[str]`-subclass carrier chosen under typer's parameter constraint
confidence: high (every claim below is a command+output; the two things reasoned rather than run on the real build are the native-ELF install shape — fetched read-only from unpkg, not installed — and the docker backend)
<!-- ORCH-DIGEST:END -->

# W1-IMPL-290 — Close the OpenCode probe hardening (#290): no raw banner in any exception chain, binary identity probe-to-spawn, interpreter refusal, sibling leaks

Run 20261229-issues, wave 1, implementer. Started 2026-12-29T09:28Z.
Worktree `/home/z/projects/PAA/wt/fix-290-opencode-probe`, branch `fix/290-opencode-probe-hygiene`
at `69f7650631bea056c449781ab1c1585f84a4bc75` (main 69f76506, as the brief requires).

(Sections 1-14 follow the Implementation template and are appended as work lands.)

## 1. Task and acceptance criteria (restated)

Brief `briefs/W1-IMPL-290.md` (mission: "no raw vendor banner anywhere in exception chains, and the binary that was
probed is provably the binary that is spawned"). Acceptance criteria, as I read them:

- **AC1 Cause chain** — `traceback.format_exception(exc)` of every refusal on the OpenCode probe path
  (`src/paa/acp/opencode.py`) contains no vendor output; fixed at the source (the shared parser's message and/or no
  `from exc` of the raw `ValueError`). Test with a sentinel banner, failing before the fix.
- **AC2 Identity check** — a stat identity captured right after the probe, compared immediately before
  `AcpClient.start`; mismatch → refusal by name (in-place replacement). Resolve once; never re-`which`.
  Test: overwrite between resolve and spawn → refused (fails before the fix).
- **AC3 Interpreter** — if the target's shebang names an interpreter the sandbox PATH
  (`/usr/local/bin:/usr/bin:/bin`) cannot resolve, refuse by name BEFORE spawn instead of exiting 127 mid-session.
- **AC4 Same-invariant leaks elsewhere** — `src/paa/thread/harness.py` (mismatch refusal `actual=output[:160]`) and
  `evals/harnesses/opencode.py` (banner echo into refusal text) stop putting raw vendor output in error details;
  `tests/thread/test_harness_version_probe.py` re-pinned with evidence (new assertion must be stronger).
- **AC5 Hostile inputs** — banner with markup/newlines/5000 chars → only a length reported; oversized/unparseable →
  a named refusal.
- Hygiene: no `# noqa`/`cast`/`# type: ignore`; ruff 0 / mypy 0 on my files; `pytest tests/conventions` green;
  README STATUS regenerated in the commit that adds tests; CHANGELOG Security bullet; report with long-run test.

## 2. Verification that the problem/gap exists (my own evidence, before any edit)

Worktree state: `[RAN git -C <wt> branch --show-current -> fix/290-opencode-probe-hygiene]`,
`[RAN git rev-parse HEAD -> 69f7650631bea056c449781ab1c1585f84a4bc75]` (= main 69f76506, as the brief requires),
`git status --short` empty; `git config user.email` prints the noreply address. venv present (`.venv/bin/python`
= cpython 3.12.16).

Baselines (pre-change): `[RAN .venv/bin/python -m pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py
tests/thread/test_harness_version_probe.py -p no:cacheprovider -> 32 passed]`;
`[RAN .venv/bin/python -m pytest tests/evals/test_opencode_adapter.py -p no:cacheprovider -> 28 passed in 55.80s]`;
`[RAN .venv/bin/python -m pytest tests/conventions -p no:cacheprovider -> 277 passed in 161.15s]`.
(Note: `pyproject.toml` already has `addopts = "-q"`; adding `-q` again suppresses the summary line.)

Every INV-01 `path:line` in my scope re-read in this worktree and confirmed (the brief's `src/paa/evals/harnesses/opencode.py`
does not exist — the launcher is repository DATA at the repo root, `evals/harnesses/opencode.py`; I treat that file
as the one the brief means, which is also what INV-01 §3 cites).

Scratch experiments (scripts under `/tmp/w1-290/scratch/`, nothing in the repo; vendor facts fetched read-only
into `/tmp/w1-290/vendor-facts/`):

- **AC1 gap.** `[RAN .venv/bin/python -I /tmp/w1-290/scratch/exp1_cause_chain.py <wt>]`
  - unparseable banner: `format_exception has sentinel: True`; cause `ValueError`;
    `str(cause): no X.Y.Z version found in 'SENTINEL-vendor-banner no version here'` (`[VERIFIED src/paa/evals/harnesses.py:185]`
    embeds `{reported!r}`; `[VERIFIED src/paa/acp/opencode.py:95-102]` raises `from exc`).
  - timeout with partial output (`#!/bin/sh; echo SENTINEL; /bin/sleep 5`, `timeout_seconds=0.4`): the refusal is
    `OpenCode ACP capability probe failed {'error_type': 'TimeoutExpired'}`; `format_exception` is clean (`str()` of
    `TimeoutExpired` omits its output) but the chained object carries the vendor bytes in its attributes
    (`vars(cause)` has keys `cmd, output, stderr, timeout`; sentinel present in the chain once attributes are rendered).
  - non-UTF-8 banner (`[RAN exp2_nonutf8.py]`): refusal `capability probe failed {'error_type': 'UnicodeDecodeError'}`;
    cause is a `UnicodeDecodeError` whose `object` attribute holds the raw bytes (its slots are C-level, so `vars()`
    is empty but `repr()` shows them) — the chain carries vendor bytes again.
  - `from None` vs raising outside the `except` block: `raise_inside_from_none: cause=None context=TimeoutExpired([...])
    suppress=True` vs `raise_outside: cause=None context=None suppress=False`. So `from None` still leaves the
    vendor-bearing exception reachable through `__context__`; only raising outside the handler purges the chain.
- **AC2 gap.** Demonstrated by INV-01 (`exp2_spawn_gaps.py A -> REPLACED-BINARY-RAN exit 99`); no identity capture
  exists in `src/paa/acp/opencode.py:47-141` or `src/paa/cli/acp.py:405-427` (`[VERIFIED]`, re-read).
  Additional fact that shapes the design `[RAN exp3_stat_identity.py on /tmp and on the worktree, both overlayfs]`:
  a same-size in-place rewrite done within the same kernel tick leaves **every** stat field unchanged
  (`mtime delta 0 ns, ctime delta 0 ns`), and `write_text` of the same size too; `os.replace` (new inode) and
  `chmod` are detected. So a stat-only identity cannot make "the probed binary is the spawned binary" provable on
  this very host: a same-size in-place patch whose mtime is restored with `utime` inside one timestamp tick is
  invisible to it. (Details under §3.)
- **AC3 gap.** INV-01 exp2 B (probe passed with operator PATH; spawn `exit=127`, `env: ‘inv290-interp’: No such
  file or directory`); re-read `[VERIFIED src/paa/acp/opencode.py:60-61]` (probe PATH = operator PATH) vs
  `[VERIFIED src/paa/sandbox/base.py:782-796,846,850]` (`child_search_path()` = `/usr/local/bin:/usr/bin:/bin`,
  reserved, set by `build_child_env`).
- **AC4 gap.** `[VERIFIED src/paa/thread/harness.py:661]` `actual=output[:160]` (and its docstring :600-603 says so);
  pinned by `[VERIFIED tests/thread/test_harness_version_probe.py:214,243]`. `[VERIFIED evals/harnesses/opencode.py:113,157-170,191-196,211-216]`
  (`_BANNER_ECHO_CHARS = 200`, `_bounded_output`, `{shaped!r}` in `_unparseable_refusal`, partial stdout on timeout);
  pinned by `[VERIFIED tests/evals/test_opencode_adapter.py:303]` (`assert "banana" in completed.stderr`).
- **Vendor fact obtained read-only** (INV-01 §10 said not attempted): fetched `https://unpkg.com/opencode-ai@1.19.6/package.json`,
  `postinstall.mjs`, `bin/opencode.exe` → `[RAN curl ... -> http=200 x3]`. `bin.opencode = ./bin/opencode.exe`; the
  published `bin/opencode.exe` is a 479-byte shell script that only prints "postinstall script was not run"; the
  postinstall `copyBinary` **hard-links** (`fs.linkSync`, fallback `copyFileSync`) the platform package's native
  binary (`opencode-linux-x64/bin/opencode`) to `<pkg>/bin/opencode.exe`, chmod 0755, and `verifyBinary()` runs
  `--version`. **So INV-01's `[ASSUMED]` "`#!/usr/bin/env node` launcher" is false for 1.19.6 on Linux: the file
  `which opencode` resolves to (through npm's symlink) is the native ELF binary; node is needed only at install
  time.** Consequences: the interpreter refusal must not fire on a shebang-less ELF (it must pass), and npm's
  hard-link is fine for a `(st_dev, st_ino)` identity.

## 3. Approach chosen and why (alternatives rejected)

(Being written as the work lands — see commits section for the final shape.)

## 3. Approach chosen and why (alternatives rejected)

**AC1 (cause chain) — fixed at the source, plus a boundary rule.**
- Source: `src/paa/evals/harnesses.py::parse_reported_version` — the `ValueError` message now names `len(reported)`
  instead of `{reported!r}`. Chosen over "stop chaining at the call sites" because three doors chain that one error
  (`[VERIFIED]` `src/paa/acp/opencode.py`, `src/paa/thread/harness.py::verify_installed_version`, and the launchers'
  own `except ValueError`), and a fourth consumer (`src/paa/report/model.py:252`) catches it silently; the
  standing orders forbid fixing one call site when the invariant breaks at the source. The edit is **line-neutral**
  (3 lines replaced by 3): `docs/modules/eval.md` (not in my write-set) cites ~30 `path:line`s in this file, locked by
  `tests/conventions/test_docs_references.py`. What tests pin: only the prefix (`tests/evals/test_claude_code_adapter.py:233`
  `match=r"no X\.Y\.Z version found"`), which is kept.
- Boundary: the probe's `except (OSError, subprocess.TimeoutExpired, ValueError)` handler used to `raise ... from exc`
  inside the handler. Now it records `type(exc).__name__` and the refusal is raised **outside** the handler
  (`try/except/else` then `if failure is not None: raise`). Rejected: `raise ... from None` — it hides the cause from the
  traceback but leaves it reachable through `__context__` (`[RAN exp1]`: `raise_inside_from_none: cause=None
  context=TimeoutExpired([...])`). Rejected: chaining `OSError` only — two rules at one boundary buy nothing; the
  refusal already names the type, and no door on this path ever rendered the chain.

**AC2 (identity) — stat identity as specified, plus a content digest.**
- Brief asked for `(st_dev, st_ino, st_mtime_ns, st_size, mode)`. Implemented those five **plus `st_ctime_ns` and the
  SHA-256 of the content**, read through one open descriptor (`os.fstat` before and after the read, so the digest and the
  stat describe the same inode and a file that changes mid-read is refused). **Deviation, with evidence:** `[RAN exp3]`
  on this very host (overlayfs) a same-size in-place rewrite done within one kernel tick leaves *every* stat field
  unchanged (`mtime delta 0 ns, ctime delta 0 ns`), and `os.utime` restores the mtime exactly; so a stat-only identity
  cannot make "the probed binary is the spawned binary" true by construction, which is the mission's own bar. Cost:
  sha256 of a 100 MiB binary from page cache measured at 0.09–0.25 s on this host, paid twice per door run (once at
  probe end, once before the spawn). ctime is included because a writer cannot put it back, unlike mtime.
- The identity is also taken **before** the probes (stat only) and compared with the post-probe identity, so a swap
  between the `--version` check and the `acp --help` check is refused (INV-01's NIT-2) instead of pinning the newcomer.
- Carrier: `ProbedCommand(list[str])`. Rejected alternatives: (i) a new parameter on `client()` — `client` is a typer
  command and a parameter without `typer.Option` becomes a CLI option (`[VERIFIED .venv/.../typer/main.py:1449-1466]`
  `_get_param`: a non-`ParameterInfo` default becomes `OptionInfo`), and an unresolvable annotation would break the
  whole `paa acp` app at import; (ii) a `tuple[str, ...]` subclass — `client()`'s `agent_command` is annotated
  `list[str]` for typer, so mypy would reject it; (iii) a module-level table or `ContextVar` keyed by path — hidden
  state and lifecycle. A `list[str]` subclass is explicit data flow, type-compatible with the existing parameter, and
  `AcpClient.__init__` copies it to a plain tuple (`tuple(command)`), so the client stays ignorant of identities.
- Where the compare sits: `src/paa/cli/acp.py::_run`, immediately before `AcpClient(...)`, i.e. after
  `get_sandbox()` and `Runtime.build()` — the window INV-01 named. The refusal propagates through the door's existing
  `except (PaaError, ...)` handler ("acp client failed: …", exit 1, rich-escaped). Not changed to an exit-2 refusal
  because that would add a second handler to `client()`, outside "only the identity capture/compare call".
- Honest residual: this is a check, not a lock. The kernel resolves the path again at `execve`; the remaining window is
  the microseconds between the compare and the exec. Closing it fully needs an fd-based exec (`/proc/self/fd/N`)
  in `src/paa/acp/client.py` / the sandbox backends — outside my write-set (DEFERRED-DEPENDENCY, see §10).

**AC3 (interpreter) — refuse at probe time, by name.**
- Read the first 256 bytes (`BINPRM_BUF_SIZE`) of the post-probe file; parse the shebang as `binfmt_script` does
  (interpreter = first token, the rest of the line = one optional argument). A native binary (no `#!`) and an absolute
  interpreter path need no lookup. `env` is the one interpreter that resolves *its* argument on `PATH`: take the first
  word past its options (`-S`'s string split, `-C DIR`/`-u NAME` consuming the next argument, `--`). If that word
  has no slash and `shutil.which(word, path=child_search_path())` is `None` → refusal naming the interpreter, the
  sandbox PATH and three remedies. Decided at probe time, not re-checked at spawn: the sandbox PATH is a constant and
  its directories are system directories; the shebang itself is identity-pinned afterwards.
- The interpreter name is quoted in the message only if it matches `[A-Za-z0-9_.+-]+` (a portable command name);
  otherwise its length is reported — a shebang is bytes of the probed file and the `opencode` door prints resolver
  refusals as rich markup *unescaped* (`[VERIFIED src/paa/cli/acp.py:413]`). For the same reason every new resolver
  refusal is bracket-free by construction (no filesystem path in a resolver-time message; the spawn-time compare
  refusal may carry the path because it is printed through the escaping handler).
- **Vendor fact changes the framing:** the verified install channel's `opencode` is a native ELF (hard-linked by the
  npm postinstall, §2), so for the build of record this refusal never fires; it protects the other install shapes
  (a `#!/usr/bin/env node` launcher, a wrapper script) that INV-01 had assumed to be THE shape.

**AC4 (siblings)** — see §4 below as each lands.

## 4. What changed (per file, why)

### Commit f12e33ae — `fix(evals): the version parser's error names the input's length, never its bytes`
- `src/paa/evals/harnesses.py` — `parse_reported_version`: `ValueError(f"no X.Y.Z version found in {len(reported)} chars of output")`;
  two docstring lines say why (the error rides `__cause__` in every gate that parses vendor output). Line-neutral.
- `tests/evals/test_harnesses.py` — `TestTheVersionParser::test_the_parser_error_names_the_input_length_never_its_bytes`
  (new class; imports `parse_reported_version`).
- `README.md` — STATUS regenerated (11,737 → 11,738).

### Commit ef341091 — `fix(acp): the OpenCode probe never chains a subprocess exception into its refusal`
- `src/paa/acp/opencode.py` — the probe handler records the failure type and the refusal is raised outside the
  handler; module docstring gains the hygiene paragraph.
- `tests/acp/test_opencode_probe.py` — rewritten around real fakes under `tmp_path` (helpers `_write_executable`,
  `_fake_opencode` (sh), `_python_fake` (python shebang, exact bytes), `_banner_fake`, `_on_path`; the chain reader
  `_chain_text` = `traceback.format_exception` + every reachable node's `repr` and `vars`, walking `__cause__` *and*
  `__context__`; `_assert_no_vendor_bytes` = chain + `str` + `repr(details)` + `repr(to_payload())`). The three
  original #290 pins kept verbatim. New: 4 chain tests, 6 hostile-banner tests.
- `README.md` — STATUS regenerated (11,738 → 11,748; lines 189,457 → 189,473).

### Commit 9c3b52ab — `fix(acp): the OpenCode door spawns only the binary its probe verified, and refuses an unresolvable shebang`
- `src/paa/acp/opencode.py` — `FileIdentity` (frozen slots dataclass), `_stat_fields`, `_fingerprint`, `ProbedCommand`,
  `refuse_if_replaced`, `_read_head`, `_shebang`, `_env_command`, `_child_path_lookup`, `_refuse_unresolvable_interpreter`;
  `resolve_opencode_acp_command` returns `ProbedCommand`, takes the pre-probe stat, reads the shebang and the
  fingerprint after the probes, refuses on pre/post mismatch and on an unresolvable interpreter. `__all__` exports the
  four public names. Imports `child_search_path` from `paa.sandbox.base` (the one home of the sandbox PATH; never restated).
- `src/paa/cli/acp.py` — three edits, nothing else: (1) `from paa.acp.opencode import refuse_if_replaced` beside the
  other lazy imports in `client()`; (2) the compare call (with a 4-line comment) immediately before `AcpClient(...)`
  in `_run()`; (3) the `opencode` door passes `agent_command=command` instead of `list(command)` (a plain copy would
  drop the identity) with a 2-line comment.
- `tests/acp/test_opencode_adapter.py` — fixture re-pin only: `fake_bin` writes a real executable scratch file and
  stubs `which` to it; `_real()` gives the pinned path. Every assertion on the gate's decisions is unchanged; the
  returned argv is now asserted as a list (`[_real(fake_bin), "acp"]`). `test_resolver_refuses_when_opencode_is_not_installed`
  untouched. (Was `which → "/opt/opencode"`, a path that does not exist; with the identity capture the resolver
  correctly refuses such a binary before the probe, so the 14 scripted-banner tests could no longer reach the gate.)
- `tests/acp/test_opencode_probe.py` — new: the shebang matrix (16 cases on `_shebang`/`_child_path_lookup`), 3
  shebang end-to-end tests, 8 identity tests, 2 door-level end-to-end tests (`CliRunner` through `paa acp opencode`
  with `Runtime.build`/`get_sandbox` stood in: the swap lands inside the window, the spawn goes through the real
  `SubprocessSandbox`).
- `README.md` — STATUS regenerated (11,748 → 11,777; lines → 189,758).

## 6. Tests — what each proves, fail-before / pass-after evidence

Every fail-before run below was made on this worktree with the fix under test reverted *only* (other fixes in place),
then restored byte-identical (`cmp` against the saved copy). Commands: `.venv/bin/python -m pytest <file> -p no:cacheprovider [-k ...]`.

| Test (file) | Proves | Fail-before | Pass-after |
|---|---|---|---|
| `TestTheVersionParser::…length_never_its_bytes` (tests/evals/test_harnesses.py) | parser message = length | `[RAN] 1 failed — Actual message: "no X.Y.Z version found in 'SENTINEL-vendor-banner no version here'"` | 13 passed in tests/evals/test_harnesses.py |
| `test_an_unparseable_banners_exception_chain_carries_no_vendor_bytes` | parser cause clean | `[RAN against HEAD's parser + HEAD's resolver] FAILED — "vendor bytes 'SENTINEL-vendor-banner' ride in the refusal's chain … The above exception was the direct cause of the following exception" | passes (2 passed with the parser test) |
| `test_a_timed_out_probe_leaves_its_partial_output_out_of_the_chain` | TimeoutExpired not reachable | `[RAN chain tests vs HEAD's resolver] FAILED — cause = TimeoutExpired([...], 1.0)` | 13 passed |
| `test_a_non_utf8_banner_is_a_named_refusal_with_no_bytes_in_its_chain` | decode error not reachable | FAILED — cause = `UnicodeDecodeError('utf-8', b'\xff\xfeSENTINEL-vendor-banner\n', …)` (raw bytes visible in the chain) | 13 passed |
| `test_a_probe_that_cannot_run_is_refused_without_a_chain` | exec OSError not chained | FAILED — cause = `OSError(8, 'Exec format error')` | 13 passed |
| 6 × `test_a_hostile_banner_is_refused_by_name_with_its_length_only` | markup/newlines/5000/1 MiB: named refusal, `output_chars` = stripped length, no bytes anywhere | the two no-version variants fail before the parser+chain fixes (chain); the three out-of-range variants and the empty-chain property are regression pins (they pass before: the earlier #290 commits fixed `details`) | 13 passed |
| `test_the_opencode_door_refuses_to_spawn_a_binary_replaced_after_its_probe` | **the issue's window, end to end**: swap during boot → refused, replacement never runs | `[RAN with the compare call removed from cli/acp.py] FAILED — "the replaced binary was spawned"` (marker exists) | 61 passed |
| `test_the_opencode_door_spawns_the_binary_it_probed` | over-refusal guard: unchanged binary IS spawned | regression pin (passes before: no compare to refuse) | 61 passed |
| `test_an_in_place_overwrite_…refused_by_name` | size+digest+inode fields, remedy named | `[RAN with the refusal disabled] FAILED` | 61 passed |
| `test_a_same_size_in_place_patch_is_refused_whatever_the_clock_says` | the digest is the unforgeable field | `[RAN with the digest blanked (stat-only identity)] FAILED — "assert 'sha256' in ['st_ctime_ns']" (that run the tick happened to advance; exp3 shows the same-tick case where nothing moves)` | 61 passed |
| `test_a_rename_replacement_…refused` | inode field | `[RAN refusal disabled] FAILED` | 61 passed |
| `test_a_vanished_binary_is_refused_by_name_not_a_crash` | OSError → named refusal | new API (ImportError before) | 61 passed |
| `test_an_unchanged_binary_passes_the_spawn_time_compare` / `test_a_plain_argv_passes_the_compare_untouched` | guards | regression pins (new API) | 61 passed |
| `test_a_binary_replaced_while_it_was_being_probed_is_refused` | pre/post compare | `[RAN with the pre/post compare removed] FAILED — DID NOT RAISE PaaError` | 61 passed |
| `test_the_probed_command_carries_the_identity_of_the_file_it_probed` | fields vs independent `os.stat` + `hashlib` | `[RAN digest blanked] FAILED — '' != 'd77113cb…'` | 61 passed |
| `test_a_shebang_interpreter_the_sandbox_path_cannot_resolve_is_refused_by_name` | AC3 | `[RAN with the shebang check removed] FAILED — DID NOT RAISE` (HEAD returns a command; INV-01 exp2 B showed the spawn then exits 127) | 61 passed |
| `test_a_shebang_name_that_is_not_a_plain_name_is_refused_without_quoting_it` | shebang bytes never quoted | `[RAN shebang check removed] FAILED — DID NOT RAISE` | 61 passed |
| `test_a_shebang_interpreter_the_sandbox_path_resolves_passes_the_gate` / 16 × `test_the_shebang_read_names_…` | over-refusal guard / parser matrix | regression pins (new API) | 61 passed |

Final scoped runs after commit 9c3b52ab: `[RAN pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py
-p no:cacheprovider -> 61 passed in 4.00s]`; `[RAN ruff check <all changed files> -> All checks passed!]`;
`[RAN mypy src/paa/acp/opencode.py src/paa/cli/acp.py src/paa/evals/harnesses.py -> Success: no issues found]`.

### Commits 39c0c9a2 (thread harness), 6612fc3f (eval launcher), ad99d8a1 (docs), 2a42217d (door-print pins)
- `src/paa/thread/harness.py` — `verify_installed_version`: the mismatch refusal's `actual=output[:160]` →
  `output_chars=len(output)`; the unparseable refusal gains `output_chars=len(output)` too (the acp resolver's own
  shape); 4 docstring lines rewritten in place (line-neutral); the unparseable refusal's `from exc` chain is kept
  — the parser's message is clean now, and the chain says *which* parser refused. Net +1 line (`[VERIFIED]` the
  `output_chars` line). The brief's "minimal hunks" holds: one hunk, the version-probe method only.
- `evals/harnesses/opencode.py` (repository DATA at the repo root — the brief's `src/paa/evals/harnesses/opencode.py`
  does not exist; this is the file INV-01 §3 cites) — `_BANNER_ECHO_CHARS`/`_bounded_output` →
  `_BANNER_PARSE_CHARS`/`_parsed_output` (the bound is a parse bound now, not an echo bound; the parsed input is
  unchanged); `_unparseable_refusal(banner_chars, range_str)` reports the length; the timeout branch counts the
  partial stdout instead of echoing it (`[VERIFIED before: :190-196]` `shaped = _bounded_output(exc.stdout)` →
  `{shaped!r}`); module docstring step 4 and `_version_gate`'s docstring say the refusals quote lengths only.
- `tests/evals/test_opencode_adapter.py` — **re-pin with evidence:** `test_the_launcher_refuses_an_unparseable_version_banner`
  asserted `"banana" in completed.stderr` (`[VERIFIED tests/evals/test_opencode_adapter.py:303 at 69f76506]`) —
  it pinned the echo; it now asserts the bytes are ABSENT and the length, the range and the remedy (`"correct the
  VENDOR FACTS block"`) are named. New: `test_the_launcher_refuses_a_markup_banner_without_echoing_its_markup`
  (brackets must not ride bracket-for-bracket) and the slow
  `test_the_launcher_refuses_a_timed_out_probe_without_its_partial_output` (a `_hanging_banner_fake` that prints
  a sentinel and hangs; refused for the bound with the range named, no sentinel, no config written, so the vendor
  child never launched). `test_the_launcher_bounds_the_version_probe` (slow) is untouched: the timeout refusal's
  wording kept its "could not parse … and the version probe timed out" shape on purpose.
- `docs/interfaces/opencode-support.md` — the ACP door row states the hygiene, identity and shebang facts with
  re-pointed citations (`src/paa/acp/opencode.py:273/:145`, `src/paa/thread/harness.py:838`); every
  `evals/harnesses/opencode.py:NN` citation re-pointed by reading the target (`:181`, `:78`, `:260`, `:281`,
  `:106`); the current block's thread-row comment citation `:741` → `:837`. Two of the OLD launcher citations
  landed on blank lines after the launcher edit and failed the lock (`[RAN pytest tests/conventions/test_docs_references.py
  -> FAILED 'evals/harnesses/opencode.py:238' / ':280' is blank]`), so the duplicate block's launcher citations
  were re-pointed as well.
- `CHANGELOG.md` — ONE bullet under `## Unreleased` → `### Security` (after the first bullet).
- `README.md` — Build-status rows bumped by this work's deltas only, in place (no line added/removed before the
  STATUS block): "323 (acp 117 + thread 206)" → "365 (acp 158 + thread 207)"; "227 (evals 195 + adversarial 32)"
  → "230 (evals 198 + adversarial 32)". Generated STATUS block regenerated by `scripts/status.py --write` in every
  commit that added a test (11,737 → 11,738 → 11,748 → 11,777 → 11,778 → 11,780 → 11,782).
- `tests/acp/test_opencode_probe.py` (2a42217d) — two door-level pins of the `opencode` door's UNESCAPED refusal
  print (INV-01: "No test exercises this print path"): a markup mismatch banner and the shebang refusal both render
  through `paa acp opencode` with exit 2, no traceback, no banner bytes. Regression pins.

**Fail-before / pass-after (thread):** `[RAN pytest tests/thread/test_harness_version_probe.py -> 3 failed, 8 passed]`
before the fix — `KeyError: 'output_chars'` ×3 (the two re-pinned tests and the new chain test);
`[RAN the chain test with the parser's message reverted to {reported!r} -> FAILED: 'SENTINEL-vendor-banner' is
contained in "…The above exception was the direct cause of the following exception"]`; after: `[RAN -> 11 passed in 0.79s]`.
**Fail-before / pass-after (launcher):** `[RAN pytest tests/evals/test_opencode_adapter.py -k "unparseable_version_banner
or markup_banner or timed_out_probe" -> 3 failed]` — `'banana' is contained here: …ion from 'banana' — refusing`,
`'[' is contained here: …from '[bold]banana[/bold]'`, and the sentinel from the timed-out probe's partial stdout;
after: `[RAN same -k -> 3 passed in 16.87s]`; whole file `[RAN -> 30 passed in 85.76s]`.

## 5. Blast radius and contracts

Greps (`[RAN grep -rn … src tests evals scripts docs]`):
- `resolve_opencode_acp_command` → 1 production caller (`src/paa/cli/acp.py:412`) + tests. Return type changed
  `tuple[str, ...]` → `ProbedCommand` (a `list[str]`): `list(c)`/`tuple(c)`/iteration/`== [...]` all keep working;
  the one comparison against a tuple was in tests (re-pinned).
- `refuse_if_replaced|ProbedCommand|FileIdentity` → `src/paa/acp/opencode.py`, `src/paa/cli/acp.py`,
  `tests/acp/test_opencode_probe.py`, `docs/interfaces/opencode-support.md` only. `src/paa/acp/client.py` untouched.
- `parse_reported_version(` → 7 call sites (`src/paa/evals/harnesses.py:196`, `src/paa/report/model.py:252`,
  `src/paa/acp/opencode.py:359`, `src/paa/thread/harness.py:639`, `evals/harnesses/{opencode:222,droid:112,claude_code:186}.py`);
  only the error message changed; every consumer either catches `ValueError` silently or chains it.
- `details["actual"]` consumers under `src/paa/thread`/`tests/thread` → none in src; only the two re-pinned tests.
  `cli/thread.py` renders `exc.message` only (`[VERIFIED]` per the test comment at test_harness_version_probe.py:60).
- `_BANNER_ECHO_CHARS|_bounded_output` → only `evals/harnesses/claude_code.py` now (its own copy; out of scope, §11).
- Imports: `src/paa/acp/opencode.py` now imports `child_search_path` from `paa.sandbox.base` (stdlib-only core module;
  the import-conventions sweep passes — see §9). `cli/acp.py` imports `refuse_if_replaced` lazily inside `client()`.

Contracts preserved:
- Ledger-before-side-effect: nothing on this path writes to the ledger; `PaaError.details` stay JSON-serialisable
  (ints, `str`, a `list[str]`, `asdict` of ints/str).
- `build_child_env` untouched: the child PATH stays the sandbox's; the probe still runs on the operator PATH by
  design, and the shebang refusal is what reconciles the two.
- The `opencode` door's unescaped print stays bracket-free by construction: no resolver-time refusal quotes a
  path or a raw shebang token (the spawn-time refusal, printed through the escaping handler, may carry the path).
- AGENTS.md gate: no `# noqa`/`cast`/`# type: ignore` added (the two pre-existing `# noqa: S603` on the
  `subprocess.run` lines are untouched and remain the house convention for S603); no per-file ignore added; no
  `if TYPE_CHECKING:` block; ruff 0 / mypy 0 on every changed file (commands in §9); `path:line` lock green.
- README: no line added or removed before the STATUS block (markers at 328/331 throughout).

## 7. Long-run test

- **Source.** The cause-chain leak is fixed where it is produced (the one parser every gate chains) and at the one
  boundary where subprocess exceptions enter (the probe handler); the sibling gates are fixed in their own files,
  not at a call site. Not band-aids: no swallow (every failure is a named refusal with the exception's type), no
  retry/timeout/sleep added, no special-casing of test inputs (the `_PLAIN_NAME_RE` guard is input validation for
  anything quoted into an unescaped message, the same discipline as the digits-and-dots token), nothing disabled
  behind a flag.
- **Load (100x, concurrency, partial failure).** Per door run: two short subprocesses, three `stat`s, two SHA-256
  passes over the binary (`[RAN hashlib.file_digest on a 100 MiB file -> 0.092–0.252 s]`; the build of record is
  ~90 MiB `[ASSUMED from the package shape]`). No queues, no shared mutable state, no caching: 100 sequential runs
  cost 100× that and nothing accumulates; concurrent runs share only read access to the file. Partial failure:
  a binary that changes while being fingerprinted is refused (`_fingerprint` compares fstat before/after the
  read); one that vanishes is refused by name (`FileNotFoundError`); a probe that hangs is bounded by
  `timeout_seconds` as before. The subprocess backend's own caps are untouched.
- **Hostile input.** Banner with rich markup / CRLF / 5000 chars / 1 MiB / no version → one of the two named
  refusals, `output_chars` only, parser token quoted, nothing in chain/details/payload (6 parametrized tests);
  non-UTF-8 banner → `capability probe failed (error_type='UnicodeDecodeError')` with the raw buffer unreachable;
  a hanging banner after printing → `TimeoutExpired`, partial output unreachable; an un-executable file → named
  `OSError`; a shebang whose name is not a plain portable name → refused, name reported by length only; a plain
  name → quoted. (A note for anyone writing such a test: this sandbox's filesystem refuses to CREATE filenames
  matching `[...]`, so the non-plain-name test uses a `!` in the name instead of brackets — `[RAN]` ENOENT on
  `open('/tmp/.../[red]x[/red]')`; CI hosts allow such names.)
- **Operability (observe, roll back, migrate).** Observe: every refusal says what happened and what to do —
  re-run (`--version` shows the banner), re-run the command (a mid-upgrade settles), reinstall the verified build,
  install the interpreter in a directory on the sandbox PATH or re-point the shebang; `details` carry
  `changed`/`probed`/`current` so a ledger row says which field moved, and `interpreter`/`search_path` for the
  shebang case. Roll back: `git revert` of the 7 commits in reverse order; no state, no schema, no persisted
  format changes (`ProbedCommand` is an in-memory carrier; the thread `details` key change is additive). Migrate:
  nothing to do; callers that compared the resolver's result to a tuple must compare to a list (tests only).
- **Reversal (which test fails if a fix is reverted).** Measured, not argued — each run made with the one fix
  under test reverted and then restored byte-identical:
  - parser message → `test_an_unparseable_banners_exception_chain_carries_no_vendor_bytes` (acp) and
    `test_an_unparseable_probe_output_leaves_no_vendor_bytes_in_the_refusals_chain` (thread) fail with the sentinel
    in `format_exception`; `TestTheVersionParser` fails on the message.
  - probe handler re-chained → the three acp chain tests fail on `__cause__`/`__context__` (`TimeoutExpired([...])`,
    `UnicodeDecodeError(... b'\xff\xfeSENTINEL...')`, `OSError(8, 'Exec format error')`).
  - the `refuse_if_replaced(agent_command)` call removed from `cli/acp.py` → `test_the_opencode_door_refuses_to_spawn_a_binary_replaced_after_its_probe`
    fails: "the replaced binary was spawned".
  - the refusal branch removed → the three acp identity tests fail; the pre/post compare removed →
    `test_a_binary_replaced_while_it_was_being_probed_is_refused` fails (`DID NOT RAISE`); the shebang check removed
    → the two shebang tests fail (`DID NOT RAISE`); the digest blanked → `test_a_same_size_in_place_patch_is_refused_whatever_the_clock_says`
    and `test_the_probed_command_carries_the_identity_of_the_file_it_probed` fail.
  - `actual=` restored in `thread/harness.py` → the two re-pinned tests fail (`KeyError: 'output_chars'`);
  `{shaped!r}` restored in the launcher → the three launcher tests fail (bytes/markup/sentinel in stderr).

## 8. Edge cases and abuse scenarios

- Same-size in-place patch + `os.utime` restoring mtime, inside one kernel tick: every stat field unchanged
  (`[RAN exp3]`); the digest catches it (test pins `sha256` in `changed`, `st_mtime_ns` not).
- Replace-by-rename (new inode, same name) — what `npm`'s postinstall does on upgrade: `st_ino` moves → refused.
- npm's `fs.linkSync` hard-link: the pinned realpath and the platform package's file share an inode; identity is
  inode-based, so a legit hard-link shape passes.
- A binary swapped between the `--version` and `acp --help` probes: the pre/post compare refuses (the fake swaps
  itself on its second run).
- A binary that changes while being fingerprinted: refused under neither of its two shapes (`_fingerprint`).
- A vanished binary before the spawn: named refusal (`error_type='FileNotFoundError'`), not a traceback.
- Shebang shapes: `#!/usr/bin/env node` (refused when `node` is not on `/usr/local/bin:/usr/bin:/bin`),
  `-S node --flag` / `-Snode` (parsed to `node`), `-i`/`-C DIR`/`-u NAME` skipped, `-- node`, a name with a slash
  (exec'd by path, no lookup → pass), `env` with no command (pass), an absolute interpreter (pass: the kernel opens
  it by name), a native ELF (no `#!` → nothing to look up: the build of record), `#!/usr/bin/env sh` (resolves → pass).
  16-case matrix on the reader.
- Shebang token with whitespace: `env` takes the first whitespace-delimited word, so a "name with spaces" is
  really its first word — the non-plain-name test uses `SENTINEL!`.
- Non-UTF-8 banner, CRLF banners (text-mode translation makes `output_chars` the LF length; the test computes
  it the same way), a banner that hangs after printing, a file that cannot be exec'd.
- Resolver refusals printed unescaped by the door: markup in a banner cannot ride (the message quotes the
  digits-and-dots token only), a markup interpreter name is never quoted, a path never appears in a resolver message.
- NOT covered (by design or by scope): the interpreter disappearing between probe and spawn (checked at probe time
  only; the sandbox PATH is a constant of system directories); the docker backend, where the pinned host path is
  not in the image (INV-01 MINOR-3, unchanged); a relative shebang interpreter (cannot pass the probe in the empty
  scratch cwd, so unreachable).

## 9. Commands run and results (final tree, HEAD 2a42217d unless noted)

- `[RAN .venv/bin/python -m pytest tests/acp tests/thread -p no:cacheprovider -> 574 passed, 3 skipped in 108.46s]`
  (run at ad99d8a1; the 3 skips are the pre-existing extras-gated ones).
- `[RAN .venv/bin/python -m pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py -p no:cacheprovider -> 63 passed]`
  (44 + 19).
- `[RAN .venv/bin/python -m pytest tests/thread/test_harness_version_probe.py tests/thread/test_harness.py tests/thread/test_harness_rows.py tests/thread/test_harness_runner.py tests/evals/test_harnesses.py -p no:cacheprovider -> 107 passed, 3 skipped, +11]`.
- `[RAN .venv/bin/python -m pytest tests/evals/test_opencode_adapter.py -p no:cacheprovider -> 30 passed in 85.76s]`;
  `[RAN .venv/bin/python -m pytest tests/evals/test_claude_code_adapter.py -p no:cacheprovider -k "parse_reported_version or banner or parser" -> passed]` (its `match=r"no X\.Y\.Z version found"` prefix pin).
- `[RAN .venv/bin/python -m pytest tests/conventions/test_docs_references.py -p no:cacheprovider -> 11 passed in 16.54s]`.
- `[RAN .venv/bin/python -m pytest tests/conventions -p no:cacheprovider -> 277 passed in 298.91s]` on the final tree
  2a42217d with a clean working tree (baseline 277 passed); `[RAN scripts/status.py --check -> matches]`, `[RAN ruff/mypy on the
  changed files -> clean]`, `[RAN pytest the four owned test files -> 87 passed]` on the same tree; `[RAN git diff 69f76506 HEAD -- src
  | grep -c '# noqa|cast(|# type: ignore' on added lines -> 0]`.
- `[RAN .venv/bin/python scripts/status.py --check -> status: README.md block matches the generated block]` (at ad99d8a1; the later commits regenerated with `--write` and were re-checked the same way).
- `[RAN .venv/bin/python -m ruff check <8 changed .py files> -> All checks passed!]`;
  `[RAN .venv/bin/python -m mypy src/paa/acp/opencode.py src/paa/cli/acp.py src/paa/evals/harnesses.py src/paa/thread/harnesses.py -> Success: no issues found in 4 source files]`.
- Not run: the full `pytest tests/` suite (orchestrator's gate), `ruff check src tests` in full, any `gh`, any push.

## 10. Deviations and deferred dependencies

- **D1 (deliberate, flagged):** identity = the brief's five stat fields **plus `st_ctime_ns` and a SHA-256 of the
  content**. Reason: `[RAN exp3]` same-tick same-size rewrite leaves every stat field unchanged on this host and
  `utime` restores mtime, so the brief's tuple cannot make the mission's "provably the binary that is spawned" true.
  Cost ~0.1–0.25 s per 100 MiB, twice per run. A reviewer who wants the brief's exact tuple drops `sha256` from
  `FileIdentity` (one field, one `file_digest` line, and the two tests that assert `sha256`).
- **D2:** "resolve once via `Path.resolve()`" — kept the existing `os.path.realpath(found)`: in 3.12 `Path.resolve()`
  delegates to `os.path.realpath` for an existing path; the existing pin (`command[0] == os.path.realpath(real)`)
  stays. Never re-`which`-ed: one `shutil.which` in the function, as before.
- **D3:** the brief's `src/paa/evals/harnesses/opencode.py` does not exist; edited `evals/harnesses/opencode.py`.
- **D4:** the spawn-time identity refusal exits **1** through `client()`'s existing handler ("acp client failed: …"),
  not the refusal code 2, because an exit-2 handler around the compare call is a second edit to `client()` beyond
  "only the identity capture/compare call". The change is 4 lines if the orchestrator wants it.
- **D5:** `thread/harness.py` is +1 line (the unparseable refusal's `output_chars`), not line-neutral; the only
  citations into that file (`docs/interfaces/opencode-support.md`) are re-pointed.
- **D6:** Build-status rows bumped by this work's deltas only (they were already far below the measured counts, §11).
- **DEFERRED-DEPENDENCY (not a blocker):** closing the residual window between the compare and `execve` needs an
  fd-based exec (open once, `fstat`/hash on the descriptor, spawn `/proc/self/fd/N`) in `src/paa/acp/client.py` and
  the sandbox backends — outside my write-set. What ships narrows the window from "the sandbox+runtime boot" to
  "the microseconds before exec".

## 11. Out-of-scope findings

1. **`evals/harnesses/claude_code.py` has the identical banner echo** — `_BANNER_ECHO_CHARS = 200` (`:93`),
   `_bounded_output` (`:133-137`), `_unparseable_refusal` with `{shaped!r}` (`:140-144`), partial stdout on timeout
   (`:164-168`), parse of the bounded echo (`:184-189`). Same leak class, same fix shape as 6612fc3f;
   `tests/evals/test_claude_code_adapter.py:457,484` pin only the "could not parse an X.Y.Z version" prefix, so
   they would not need re-pinning beyond the length sentence. Not in my write-set.
2. **`docs/modules/eval.md:86` cites the launcher by stale lines** (`evals/harnesses/opencode.py:184` for
   `_run_vendor`, `:267` for `_write_mcp_config`, `:79` for VENDOR FACTS); after this work the targets are `:281`,
   `:260`, `:78`. Lock-invisible (non-blank lines), file outside my write-set.
3. **`docs/interfaces/opencode-support.md` rows 8-18 duplicate rows 19-27** with stale values (`==1.19.6`,
   `src/paa/evals/harnesses.py:702`, `src/paa/thread/harness.py:741`) — a merge artifact predating this work. I
   re-pointed the launcher citations the lock forced and the current block's thread-row citation; the duplicate
   block's other cells are untouched (deduplicating is a docs-hygiene task of its own).
4. **README Build-status rows are far below the measured collection** (`[RAN pytest --collect-only] tests/acp 256,
   tests/thread 321, tests/evals 255 today`) — the rows said 117/206/195 before me and 158/207/198 after my delta
   bump. The rows are unenforced by design (W1-COMMON #2); a reconciliation against a measured collection is due.
5. **INV-01 MINOR-3 is still open:** the ACP door has no host-path-on-container refusal for the docker backend
   (`src/paa/thread/harness.py::ensure_backend_can_run` is the precedent); the pinned host path is not in the image.
6. **Unbounded banner read:** `subprocess.run(capture_output=True)` reads whatever the binary prints for up to
   `timeout_seconds`; a hostile binary can make the probe allocate that much. Low severity (the binary is being
   executed anyway), unchanged, noted for a bounded-reader follow-up.
7. **The `opencode` door's unescaped print is safe only by convention** (every resolver refusal bracket-free); now
   pinned by two door tests. Escaping at the print (`rich.markup.escape(str(exc))`, as `client()` does) would remove
   the convention dependency — one line, outside "only the compare call".

## 12. Known limitations, rollback

- Residuals: the microseconds between the compare and `execve` (fd-exec would close it); the docker backend; the
  interpreter is checked at probe time only; an execute-only (unreadable) binary is refused by name
  (`error_type='PermissionError'`) because its content cannot be fingerprinted — a deliberate trade (an
  unverifiable binary is not spawned); hashing is proportional to the binary's size and deliberately uncapped.
- Platform notes: `st_ctime` is the creation time on Windows; `ctime` can move on legitimate metadata changes
  (a chmod in the window refuses — recoverable by re-running).
- Rollback: revert 2a42217d, ad99d8a1, 6612fc3f, 39c0c9a2, 9c3b52ab, ef341091, f12e33ae in that order (or just
  the latter five and the two docs/test commits). No data migration; nothing persisted changed shape.

## 13. Least-confident areas for the reviewer

1. D1 — the digest (and ctime) beyond the brief's stat tuple: I believe it is required by the mission's "provably",
   but it is a cost the brief did not ask for.
2. The `list[str]`-subclass carrier — chosen under the typer constraint; a reviewer may prefer restructuring
   `client()` into a wrapper around a shared `_drive()` (more diff in `cli/acp.py` than the brief allows).
3. `_env_command`'s option parsing is a best-effort model of GNU `env`'s argv (16 pinned cases); an unmodelled
   option shape degrades to the pre-existing behaviour (exit 127 mid-session), never to a wrong refusal — except a
   mis-parse that yields a wrong *word*.
4. The door-level tests stand in for `Runtime.build` and `get_sandbox` (not the units under test) and rely on
   `/usr/bin/env` + POSIX shebangs; they skip nothing on Linux/macOS and would not hold on Windows (the file's
   other sh fakes do not either).
5. The brief's wording "Hostile inputs: … oversized/unparseable → named refusal" I read as "a huge banner is
   handled as a banner — refused by name with its length when unparseable, passed when in range"; no size cap was
   added (a cap would be a new refusal for a legit verbose banner; see §11.6 for the memory note).

## 14. Commits

| sha | subject | files |
|---|---|---|
| f12e33ae | fix(evals): the version parser's error names the input's length, never its bytes | harnesses.py, test_harnesses.py, README |
| ef341091 | fix(acp): the OpenCode probe never chains a subprocess exception into its refusal | opencode.py, test_opencode_probe.py, README |
| 9c3b52ab | fix(acp): the OpenCode door spawns only the binary its probe verified, and refuses an unresolvable shebang | opencode.py, cli/acp.py, both acp tests, README |
| 39c0c9a2 | fix(thread): the harness version gate reports the probe output's length, never its bytes | thread/harness.py, test_harness_version_probe.py, README |
| 6612fc3f | fix(evals): the opencode launcher's version refusals report the banner's length, never its bytes | evals/harnesses/opencode.py, test_opencode_adapter.py, README |
| ad99d8a1 | docs(opencode): record the probe's hygiene, identity and shebang refusals; re-point the launcher's citations | opencode-support.md, CHANGELOG.md, README |
| 2a42217d | test(acp): pin the opencode door's unescaped refusal print through the real door | test_opencode_probe.py, README |
