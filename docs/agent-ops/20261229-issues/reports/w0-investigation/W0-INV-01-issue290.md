<!-- ORCH-DIGEST:START -->
agent: W0-INV-01 | role: INV | task: W0-INV-01 | issue: #290
status: DONE (investigation complete; the issue itself is PARTIAL on main)
code_commits: none | files_changed: 0 (read-only investigator)
tests: added 0, changed 0; scoped run: `.venv/bin/python -m pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py -p no:cacheprovider -v -> 20 passed in 1.74s`
findings: BLOCKER 0 | MAJOR 1 | MINOR 3 | NIT 0   (investigator; see section 11)
verdict: n/a (investigator)
ownership_violations: none
deferred_dependencies: none
out_of_scope_findings: 4
least_confident_about: real npm `opencode` shebang and the docker-backend behaviour were reasoned from code, not run (no opencode/docker in sandbox)
confidence: high for (a)/(b) and the test analysis (code read, tests run, scratch experiments run); med for (c) residuals that depend on the real install shape
<!-- ORCH-DIGEST:END -->

# W0-INV-01 — Investigation of GitHub issue #290 (OpenCode probe: raw vendor banner in exception details, PATH-resolved binary, probe-to-spawn gap)

Run 20261229-issue-sweep, wave 0. Read-only investigator. Started 2026-12-29T07:04:53Z.

## 1. Question and scope

Mission (brief §1): establish with evidence which parts of #290 are fixed on `main` and which remain,
and produce implementation-ready facts for the rest. Repo state used for every `[VERIFIED]` below:
`/home/z/projects/PAA/Personal_AI_Automations_OS`, branch `main`
`[RAN git rev-parse HEAD -> 8eeaf8978aba16b82bf1e946db237e22d61aaf46]`, clean tree before and after
(`git status --short` empty). No git state change, no edit in the repo, no `gh`.

Missing inputs and how handled: no `opencode` binary and no Docker in this sandbox
(`[RAN which opencode -> nothing]`), so real-vendor behaviour is either read from code, demonstrated with
fake shell binaries, or tagged `[ASSUMED]`/`[UNKNOWN]`. The npm package shape (`#!/usr/bin/env node`
launcher) was not fetched (step budget); it is `[ASSUMED]`.

## 2. Summary

1. The issue's two `actual=output[:160]` sites are gone from `src/paa/acp/opencode.py` (commits 6697ea0a,
   1891403a); both refusals now report `output_chars`. DONE-ON-MAIN for details/message/`str()`/payload.
2. The binary is resolved once with `shutil.which` and pinned with `os.path.realpath`; both probes and the
   returned argv use that one path, and the subprocess backend execs it with no second `which`. DONE-ON-MAIN.
3. Nothing re-verifies the pinned file before spawn. An in-place replacement between probe and spawn is
   still not detected (demonstrated). The issue's "replacement not detected" sentence is narrowed, not closed.
4. Residual leak: the unparseable refusal's `__cause__` (`ValueError` from `parse_reported_version`) still
   carries the full raw banner in its message and therefore in any rendered exception chain.
5. Sibling paths still echo raw vendor output: `src/paa/thread/harness.py:638` (`actual=output[:160]`,
   pinned by tests) and `evals/harnesses/opencode.py` (200-char banner echo into refusal text).
6. Spawn-side divergence not in the issue: a shebang interpreter is resolved at spawn on the sandbox
   PATH (`/usr/local/bin:/usr/bin:/bin`), not the operator PATH the probe used; and on the docker backend
   the pinned host path does not exist in the container image.
7. Tests: 20 pass; the three tests the commits added fail without the fixes by reasoning from the diff.

## 3. Per acceptance item of the issue

Issue text verbatim (`issues/290.md`), found at commit dfd358f8 — the cited lines match that revision exactly
`[RAN git show dfd358f8:src/paa/acp/opencode.py | cat -n -> :43 binary = shutil.which(binary_name); :66 and
:107 the two subprocess.run sites; :91 and :103 actual=output[:160]]`.

History `[RAN git log --oneline -- src/paa/acp/opencode.py -> 1891403a (#290), 6697ea0a (#290), db78f6b3,
4bccf894]`. 6697ea0a changed the unparseable site + realpath pin (+55-line new `tests/acp/test_opencode_probe.py`);
1891403a changed the mismatch site + `src/paa/cli/acp.py` rendering + tests. 1649c474 is
"Merge remote-tracking branch 'origin/main' into upd-fix/290-opencode-probe-hygiene" and touches
README.md, `src/paa/pipelines/rpc_host.py`, `tests/pipelines/test_rpc_host.py` only — not the adapter
`[RAN git show 1649c474 --stat]`. `[UNKNOWN]` whether that branch has/had a PR; not checked (no `gh`).

### (a) "Lines 91 and 103 put `actual=output[:160]` (the raw banner) into `PaaError` details."

**DONE-ON-MAIN** for the named file, **PARTIAL** for "raw vendor output must not reach logs/ledger".
- Unparseable refusal `[VERIFIED src/paa/acp/opencode.py:93-102]`: `raise PaaError("...no parseable version",
  version_range=..., output_chars=len(output)) from exc`.
- Mismatch refusal `[VERIFIED src/paa/acp/opencode.py:103-118]`: details are `expected`, `observed`,
  `output_chars`, `hint`; no `actual`.
- `[RAN /tmp/inv-290/exp1_relative_path_and_cause.py ->]` unparseable: `SENTINEL in str/details/to_payload:
  False False False`; mismatch: same, and `output_chars == len(banner): True`.
- Why details matter (the issue's premise) `[VERIFIED src/paa/core/errors.py:37-38,52-54]`: docstring
  "``details`` is merged into the ledger event payload verbatim"; `to_payload()` returns
  `{"error_type", "message", **self.details}`; `__str__` (46-50) renders every detail with `!r`.
  Ledger consumer `[VERIFIED src/paa/agents/orchestrator.py:705-718]` (`EXECUTION_FAILED` payload `exc.to_payload()`),
  `[VERIFIED src/paa/agents/base.py:213]`. The ACP door itself does not journal: `src/paa/cli/acp.py:384-391`
  prints and exits 2.
- CLI rendering changed too: `[VERIFIED src/paa/cli/acp.py:385-390]` prints `{exc}` unescaped (was
  `rich.markup.escape(str(exc))`); safe because `observed` is digits-and-dots by construction
  `[VERIFIED src/paa/evals/harnesses.py:127,183-186]` and `version_range` is the registry row `==1.19.6`
  `[VERIFIED src/paa/thread/harness.py:828]`. No test exercises this print path (see §8).

**Residual (MAJOR-1), in the named file:** the cause chain still carries the raw banner.
`[VERIFIED src/paa/evals/harnesses.py:185]` `raise ValueError(f"no X.Y.Z version found in {reported!r}")`;
`[VERIFIED src/paa/acp/opencode.py:95,102]` re-raises `from exc`. `[RAN exp1 -> __cause__ type: ValueError |
SENTINEL in str(cause): True | str(cause): no X.Y.Z version found in 'SENTINEL-vendor-banner no version here'
| SENTINEL in traceback.format_exception(exc): True]`. The mismatch refusal has no cause (chain clean).
The timeout branch `[VERIFIED opencode.py:129-133]` chains `TimeoutExpired`, whose `.stdout/.stderr` can hold
partial output — `[UNKNOWN]`: my scratch fake exited 127 before the timeout (`sleep` not on the test PATH), so
this branch was NOT exercised.
Not a ledger leak today (no code on this door renders the chain: `[RAN grep -rn "format_exception|exc_info|log.exception"
src/paa -> no site on the acp-opencode path]`), but the comment at `opencode.py:96-97` ("The raw banner stays
out of the error") is true of the `PaaError`, not of the exception it is raised from.

**Other paths that still put raw vendor output into details/messages (out of the issue's file):**
- `[VERIFIED src/paa/thread/harness.py:633-640]` `HarnessBinding.verify_installed_version` mismatch refusal:
  `actual=output[:160]`; its docstring (579-580) says "the raw output keeps riding in the error's details,
  exactly where it always has". Pinned by `[VERIFIED tests/thread/test_harness_version_probe.py:214,243]`.
  Reached from `[VERIFIED src/paa/thread/harness_runner.py:94-97]` when `request.verify_version`.
- `[VERIFIED evals/harnesses/opencode.py:113,157-170,191-196,211-216]`: `_BANNER_ECHO_CHARS = 200`,
  `_unparseable_refusal` embeds `{shaped!r}` in the refusal text, for the unparseable and timeout cases;
  printed to stderr at `:352`. The mismatch text (`:219-224`) quotes only the parsed token.
- The harness gate also re-raises `from exc` for the unparseable case `[VERIFIED src/paa/thread/harness.py:615-622]`,
  so it has the same cause-chain residual.

### (b) "Line 43: `shutil.which(binary_name)` resolves the binary through PATH."

**DONE-ON-MAIN** as the issue's Fix asks ("Resolve the binary to an absolute path once, verify the probe
against that exact path, and spawn that same path").
- `[VERIFIED src/paa/acp/opencode.py:47-52]` `found = shutil.which(binary_name)`; refusal when `None`.
- `[VERIFIED :56]` `binary = os.path.realpath(found)` — absolute, symlinks resolved, non-strict
  (existence already established by `which`).
- Both probes run `[binary, "--version"]` `[VERIFIED :74-82]` and `[binary, "acp", "--help"]` `[VERIFIED :120-128]`;
  return `(binary, "acp")` `[VERIFIED :141]`. Resolved exactly once; `[RAN grep -rn "shutil.which" src/paa/acp
  -> only opencode.py:47]`.
- Relative PATH entry: `[RAN exp1 -> shutil.which with PATH='.' -> './opencode'; resolver OK ->
  ('/tmp/inv-290/exp1/relbin/opencode', 'acp'); isabs True]`. Before 6697ea0a the relative argv[0] would be
  exec'd relative to the scratch cwd `[VERIFIED :76 cwd=scratch]` and refuse as a capability failure.
- Caller trace (where the returned path goes): `[VERIFIED src/paa/cli/acp.py:383]` `command =
  resolve_opencode_acp_command()` -> `:393-394` `client(agent_command=list(command), ...)` -> `:298`
  `AcpClient(agent_command, ...)` -> `[VERIFIED src/paa/acp/client.py:168]` `self._command = tuple(command)`
  -> `:221-222` `SandboxSpec(command=self._command, ...)` -> `:230` `sandbox.open(spec)` ->
  `[VERIFIED src/paa/sandbox/subprocess_backend.py:1166-1171]` `build_child_env(...)`, `:1185-1187`
  `asyncio.create_subprocess_exec(*spec.command, cwd=str(workspace), env=env, ...)`. An absolute argv[0]
  with a directory component gets no PATH lookup, so the exec'd path is the probed path. **No second `which`
  and no re-resolution between probe and spawn on the subprocess backend.** Window between them: `get_sandbox`
  `[VERIFIED src/paa/cli/acp.py:289-293]` (auto mode probes docker health) and `Runtime.build()` `:296`.
- Not re-resolved, but not the same *program* either (see (c)): the child env is built from scratch with
  `PATH=/usr/local/bin:/usr/bin:/bin` `[VERIFIED src/paa/sandbox/base.py:782-796,850]`, and PATH is a reserved
  key a caller cannot override `[:889-908]`; the probe instead used the operator PATH `[VERIFIED opencode.py:61]`.

### (c) "A replacement between probe and spawn is not detected."

**PARTIAL — the gap is narrowed, not closed; the issue's wording is not fully satisfied.**
- There is no identity check (inode/mtime/size/hash) anywhere between the probe and the spawn: nothing in
  `opencode.py` after `:56`, nothing in `src/paa/cli/acp.py:383-404`, `src/paa/acp/client.py:199-232`. The
  only verification is the version probe itself; the binary is also run a second time (`acp --help`, `:120-128`).
- Demonstrated: `[RAN /tmp/inv-290/exp2_spawn_gaps.py A -> resolved ('/tmp/inv-290/exp2/pathbin/opencode','acp');
  overwrite same path; spawn through SubprocessSandbox.run (same create_subprocess_exec + build_child_env
  mechanism as open()) -> exit=99 stdout='REPLACED-BINARY-RAN\n']`. Nothing refuses or warns.
- What the fix closed: a symlink in a PATH directory retargeted after the probe, or a relative PATH entry,
  no longer changes what is spawned — the realpath target is what is exec'd.
- What remains open, honestly: (1) in-place replacement of the realpath target; (2) the interpreter named by
  the target's shebang — `[RAN exp2 B -> probe PASSED with operator PATH; spawn -> exit=127 stderr
  "env: ‘inv290-interp’: No such file or directory"]`. For the verified install channel
  (`npm i -g opencode-ai@1.19.6`, `[VERIFIED src/paa/cli/acp.py:376-377]`) the launcher is `[ASSUMED]` to be a
  `#!/usr/bin/env node` script, so under the subprocess backend the spawn resolves `node` on
  `/usr/local/bin:/usr/bin:/bin` while the probe resolved it on the operator PATH — a different interpreter
  or none (exit 127 surfaces as a failed handshake, not a named refusal). (3) The native binary that launcher
  then execs is never pinned `[ASSUMED]`. (4) Docker backend: `[VERIFIED src/paa/sandbox/docker_backend.py:872-876]`
  appends `spec.command` after the image, default `paa/base_worker:v4.1` `[:104]`; default backend is `auto`
  `[VERIFIED src/paa/config.py:554]` preferring docker `[VERIFIED src/paa/sandbox/__init__.py:78]`. The pinned
  host path is not in the image, so the ACP door cannot work there; the thread harness refuses this case by
  name (`ensure_backend_can_run`, `[VERIFIED src/paa/thread/harness.py:662-686]`) but the ACP door has no
  equivalent. `[UNKNOWN]` — not run (no docker here).
- Verdict on the wording: the Fix paragraph's three verbs are DONE; the "Where" bullet's "replacement … not
  detected" is PARTIAL.

### (d) Tests that pin each behaviour — see §8.

### `priority: low`

The label fits the residual: the pinned path is exec'd directly, so the remaining attacker needs write access
to the realpath target (or to a directory on the sandbox PATH for the interpreter) *during* a sub-second to
few-second window, and anyone with that access can already replace the binary before the probe. Residuals worth
a small follow-up: cause-chain banner (MAJOR-1), pre-spawn identity check (MINOR-1), sibling leaks (MAJOR-2 is
the same class the issue filed, in another file). None justifies reopening as a blocker.

## 4. Root cause / mechanism for what is still missing

- Cause chain: the shared parser puts the whole input in its `ValueError` message
  (`src/paa/evals/harnesses.py:185`); the resolver fixes its own `details` but chains that exception.
- No pre-spawn check: the resolver returns a `tuple[str, ...]` of argv only; no file identity travels with it,
  and `AcpClient`/`SandboxSpec` accept a generic `command`. The spawn layer execs whatever is at the path then.
- Interpreter/PATH divergence: `build_child_env` deliberately does not inherit the operator PATH (security
  property, AGENTS.md "the host, not the code"), while the probe inherits it.

## 5. Affected files and flows

`src/paa/acp/opencode.py:23-141` (resolver) <- `src/paa/cli/acp.py:336-404` (`opencode` door) ->
`src/paa/cli/acp.py:214-333` (`client`) -> `src/paa/acp/client.py:161-232` (`AcpClient.__init__/start`) ->
`src/paa/sandbox/subprocess_backend.py:1126-1212` / `docker_backend.py:851-876` -> spawn.
Siblings: `src/paa/thread/harness.py:249-271,563-641`, `src/paa/thread/harness_runner.py:77-98`,
`evals/harnesses/opencode.py:136-224`, parser `src/paa/evals/harnesses.py:172-199`.

## 6. Patterns to follow

- Sibling already fixed the same way: `opencode.py:98-102` (length, not bytes). Apply to `thread/harness.py:638`.
- Cause-free refusal precedent: raising without `from exc` where the cause text would leak — but prefer fixing
  the parser message to carry the length (`len(reported)`), since two consumers share it.
- Pre-spawn identity: `os.stat(path)` -> `(st_dev, st_ino, st_mtime_ns, st_size)` captured in the resolver right
  after the probe and compared immediately before `AcpClient.start`; refuse by name on mismatch.
- Host-path-on-container refusal precedent: `HarnessBinding.ensure_backend_can_run`.

## 7. Invariants to preserve

- Ledger-before-side-effect; `PaaError.details` are JSON-serialisable and land verbatim in payloads.
- Message may only quote the parser's digits-and-dots token (unescaped rich print at `cli/acp.py:390`).
- `build_child_env` must keep not inheriting the operator PATH (AGENTS.md).
- Existing tests must keep passing unless the behaviour is intentionally changed: `tests/thread/test_harness_version_probe.py:214,243` pin the sibling's `actual`.
- No `# noqa`/`type: ignore`/`cast`; ruff 0, mypy 0.

## 8. Test landscape

Covering files: `tests/acp/test_opencode_probe.py` (3 tests, real fake binaries through real subprocess),
`tests/acp/test_opencode_adapter.py` (17 tests, `which`/`subprocess.run` monkeypatched). Sibling:
`tests/thread/test_harness_version_probe.py` (pins `actual`), `tests/evals` for the launcher `[UNKNOWN]` specifics.

Pin / fail-before reasoning:
- `test_an_unparseable_banner_is_not_copied_into_the_refusal` `[VERIFIED probe.py:34-44]` — before 6697ea0a,
  `actual=output[:160]` holds the 38-char SENTINEL line -> `repr(details)` contains it -> fails.
- `test_a_mismatched_banner_is_not_copied_into_the_refusal` `[VERIFIED probe.py:47-64]` — before 1891403a,
  `actual` held the 38-char banner -> fails; also `details["output_chars"]` would KeyError.
- `test_the_returned_command_is_the_real_path_the_probe_checked` `[VERIFIED probe.py:67-85]` — before 6697ea0a
  `command[0]` was the symlink path, `!= os.path.realpath(real)` -> fails.
- `test_mismatch_refusal_reports_the_banner_length_not_the_banner` `[VERIFIED adapter.py:113-121]` — KeyError on
  `output_chars` before 1891403a -> fails; `test_version_reported_only_on_stderr...` `[VERIFIED :153-160]` same.
- `test_resolver_checks_the_pinned_version_and_acp_subcommand` `[VERIFIED adapter.py:32-50]` pins that both
  probes use the same argv[0] (passes before and after; `realpath("/opt/opencode")` is identity here).

Missing tests: CLI print path of a refusal (banner absent, no MarkupError); relative PATH entry; relative/empty
PATH entry with a later cwd change; spawn receives the probed path end to end (`AcpClient.start` -> argv);
cause chain free of the banner; timeout partial output; pre-spawn replacement refusal (if implemented);
interpreter resolution divergence.

Exact scoped commands (run from the repo root):
- `.venv/bin/python -m pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py -q -p no:cacheprovider`
- after touching the sibling: `.venv/bin/python -m pytest tests/thread/test_harness_version_probe.py -q -p no:cacheprovider`

## 9. Baseline

`[RAN .venv/bin/python -m pytest tests/acp/test_opencode_probe.py tests/acp/test_opencode_adapter.py
-p no:cacheprovider -v -> collected 20 items; 20 passed in 1.74s]` (3 probe + 17 adapter). No pre-existing failures.
Sibling suite and the CLI-rendering path: NOT-RUN.

## 10. External facts needed

- Real `opencode-ai@1.19.6` launcher shebang and whether it execs a platform binary: fetch
  `https://unpkg.com/opencode-ai@1.19.6/package.json` and `.../bin/opencode` (read-only GET) on a host that has
  it, or run `head -1 "$(realpath "$(which opencode)")"` on the operator host. NOT attempted here (budget).
- Docker backend behaviour for the ACP door: run `PAA_SANDBOX__BACKEND=docker paa acp opencode ...` on a host
  with the daemon. NOT attempted (no docker).

## 11. Risks (ranked), unknowns, out-of-scope, scratch

- MAJOR-1 Cause chain carries the raw banner (`opencode.py:95-102` + `harnesses.py:185`).
- MAJOR-2 (out of scope of the filed file) Sibling gate `thread/harness.py:638` still files the raw banner into
  `ThreadError.details`, and the evals launcher echoes 200 chars into its refusal text.
- MINOR-1 No pre-spawn identity check; in-place replacement undetected.
- MINOR-2 Shebang interpreter resolved on the sandbox PATH at spawn (exit 127 / different node).
- MINOR-3 ACP door has no host-path-on-container refusal for the docker backend.
- NIT-1 Docstring/comment at `opencode.py:38-42,96-97` overstates: "Neither … copies the raw probe output into
  its details" is true; "The raw banner stays out of the error" is not, given the cause.
- NIT-2 Second execution of the binary (`acp --help`) is unverified between the two runs.
- Unknowns: timeout cause chain; PR status of `upd-fix/290-opencode-probe-hygiene`; tests pinning the parser
  message; `tests/evals` coverage of the launcher's banner echo.
- Out-of-scope docs: `docs/modules/eval.md:86` and `docs/interfaces/opencode-support.md:8,14,17` cite
  `evals/harnesses/opencode.py:NN` as `src/paa/evals/harnesses/opencode.py`-style paths (`:184`, `:282`) while the
  file on main is 374 lines at the repo root `evals/harnesses/opencode.py` and those line numbers do not match
  (`_run_vendor`/`_write_mcp_config` not found at those lines) — stale references, not chased.
- Scratch files created (all under /tmp/inv-290/): `exp1_relative_path_and_cause.py`, `exp2_spawn_gaps.py`,
  and their data dirs `home/`, `exp1/`, `exp2/`. Nothing written in the repo.

## Recommended change list (if the orchestrator opens a follow-up)

1. `src/paa/acp/opencode.py:93-102` — stop chaining the parser's `ValueError` (or change
   `src/paa/evals/harnesses.py:185` to report `len(reported)` instead of `{reported!r}`; check tests pin the
   message first). Test: `traceback.format_exception(exc)` must not contain the sentinel (fails today).
2. `src/paa/acp/opencode.py` + `src/paa/cli/acp.py` — return/capture a stat identity after the probe and compare
   right before `AcpClient.start`; refuse by name. Tests: overwrite between resolve and spawn -> refused (fails
   today per exp2 A).
3. Decide and test the interpreter question: either refuse by name when the target's shebang names an
   interpreter absent from the sandbox PATH, or document it. Test: shebang `#!/usr/bin/env <not-on-sandbox-PATH>`
   -> named refusal before spawn (today: exit 127 mid-session).
4. Out of scope, COMMS FINDING: `src/paa/thread/harness.py:638` and `evals/harnesses/opencode.py:164-170`
   same leak class; fixing (4) requires changing `tests/thread/test_harness_version_probe.py:214,243` (a
   deliberate re-pin, not a weakening).

Long-run test for any fix: Source (root cause at the parser/chain, not the symptom); Load (probe is one
short subprocess, no queue); Hostile input (banner with markup/newlines/5000 chars -> only length reported);
Operability (refusal names the remedy; `--version` reproduces the banner); Reversal (revert 6697ea0a ->
`test_the_returned_command_is_the_real_path_the_probe_checked` and the unparseable test fail; revert
1891403a -> `test_a_mismatched_banner_is_not_copied_into_the_refusal` and the two adapter length tests fail).
