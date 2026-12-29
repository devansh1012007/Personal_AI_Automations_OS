# Agent 06 — Sandbox, Process Isolation & Platform Security

Audit target: /tmp/paa-full-audit/repo (PAA, read-only). Task ID: W2-06.
All line numbers below are from the current checkout.

## Scope assigned

- `src/paa/sandbox/` (all 9 files: base, subprocess, docker, wsl, dryrun, _win32, watchdog, recursion, __init__)
- `Dockerfile`, `Dockerfile.embed`
- `docker-compose.yml`, `docker-compose.gvisor.yml`
- `deploy/` (fetch-images.sh, worker/Dockerfile, toolbox/Dockerfile, docker/daemon.json, docker/README.md)
- `tests/sandbox/`, `tests/deployment/`
- Required reading: ADR-0024, ADR-0030, ADR-0031, `docs/security/`
- Cross-reference (from wave-1): the SUPERVISED human gate and policy enforcement points that depend on sandbox backend behaviour.

## Files actually reviewed (exact list, with LOC)

Primary scope — read line by line in full:

| File | LOC |
|---|---|
| src/paa/sandbox/base.py | 930 |
| src/paa/sandbox/subprocess_backend.py | 1,396 |
| src/paa/sandbox/docker_backend.py | 1,633 |
| src/paa/sandbox/wsl_backend.py | 409 |
| src/paa/sandbox/watchdog.py | 492 |
| src/paa/sandbox/_win32.py | 94 |
| src/paa/sandbox/dryrun_backend.py | 146 |
| src/paa/sandbox/recursion.py | 276 |
| src/paa/sandbox/__init__.py | 164 |
| Dockerfile | 266 |
| Dockerfile.embed | 120 |
| docker-compose.yml | 393 |
| docker-compose.gvisor.yml | 77 |
| deploy/fetch-images.sh | 1,363 |
| deploy/worker/Dockerfile | 67 |
| deploy/toolbox/Dockerfile | 121 |
| deploy/docker/daemon.json | 10 |

Required documentation read: `docs/adr/0024-docker-socket-and-gvisor-containment.md` (274), `docs/adr/0031-container-start-and-work-budgets.md` (226), `docs/adr/0030-deployment-image-contract.md` (partial, headers + merge/pin rules), `docs/security/security-model-and-trust-boundaries.md` (206, sandbox claims cross-checked against code).

Cross-referenced enforcement/caller code (targeted reads, not whole files): `src/paa/config.py` SandboxSettings block (387–510+), `src/paa/agents/policy.py` (404, full), `src/paa/coder/shell_tools.py` (653, full), `src/paa/coder/workspace.py` jail helpers (excerpt), `src/paa/runtime.py` `_acquire_sandbox` (855–900), `src/paa/agents/reasoning.py` plan-step executor (435–470), `src/paa/skills/adapters/mcp.py` session client (180–420), `src/paa/validation/test_runner.py` (165–200), `src/paa/marketplace/installer.py` (255–300), `src/paa/skills/adapters/claw_hub.py` (430–470), `src/paa/acp/client.py` (165–200), `src/paa/pipelines/rpc_host.py` (545–575), `src/paa/recorder/core.py` (240–265, 134–141), `src/paa/observe/observer.py` (SandboxSpec sites, grep).

Tests inspected (see §Tests inspected): tests/sandbox/ (9 files + conftest, 4,401 LOC — conftest and test_wsl_backend.py read in full; the rest read at test-name level with selected bodies), tests/deployment/ (grep + structural reads: socket/gvisor-flag assertions in test_daemon_config.py, structure of test_compose_config.py).

## Execution paths traced

1. **Spec construction → backend run.** `SandboxSpec` (src/paa/sandbox/base.py:194-392): argv-only command (no shell on the *host* side; WSL composes a *distro-side* shell string, see F-06-02), env allowlist + splat tripwire (337–354), exec-tmpfs path validation against `_SHADOWED_CONTAINER_PATHS` (134–174, 300–335), `from_profile` modality wiring. `build_child_env` (660–713) builds from empty — Windows bootstrap keys, POSIX minimal PATH, `HOME`/`TMPDIR` pointed at the workspace, `spec.env` merged last.
2. **Subprocess one-shot** (`SubprocessSandbox.run`, subprocess_backend.py:1244-1316): routes through `open()` → `SubprocessSandboxSession`; stdin sealed (639–652); stdout drained by the capped reader; exit awaited under the spec budget (`_await_exit_under_budget`, 1303–1336); timeout kills the tree (`_terminate(grace=0)`, 668–730); cancellation reaps and re-raises (1283–1301). Whole-tree kill: Windows Job Object → `taskkill /F /T` → POSIX `killpg` on the session created by `start_new_session` (1457–1513). POSIX orphan reaping after root death via the remembered pgid (`_watch_exit`, 497–548).
3. **Windows Job Object** (161–284): PROCESS_MEMORY + JOB_MEMORY + KILL_ON_JOB_CLOSE + ACTIVE_PROCESS(64); assign-after-spawn race documented (182–187); any ctypes failure degrades to watchdog with `memory_enforcement="watchdog"` recorded honestly (361, 885). Non-Windows builds take `create()==False` (199) — the branch stays live via `IS_WINDOWS` (_win32.py:48).
4. **Watchdog** (sandbox/watchdog.py:228-354): tiered RSS sampling (psutil tree → Win32 peak working set → /proc VmHWM → unavailable); kernel peak counters used so a spike between samples is caught; breach fires once, kill is fire-and-forget with the task pinned (336–342). Honest limits documented (236–248): without psutil only the parent is measured.
5. **Docker lifecycle** (docker_backend.py:1148-1466): `docker create` (argv built in `_build_args`/`_container_flags`, 714–879 — no shell; `--network none` on deny; `--read-only`; `--tmpfs /tmp:rw,noexec,nosuid,size=64m`; `--memory` = `--memory-swap`; `--cpus`; `--pids-limit 128`; `--cap-drop ALL`; `no-new-privileges`; always `--user` from workspace owner / image user / 10001 fallback, never uid 0) → `docker start` (start grace) → `docker inspect StartedAt` → work deadline in the daemon's clock capped at the caller's ask (`_work_budget`, 1493–1530) → `docker wait` → `docker logs` (demultiplexed) → final inspect → `docker rm -f` in `finally` (1369–1370). `isolation_level` returns VM only when runsc is *confirmed registered* (391–393); `--runtime` is passed only when available (830–831); `memory_enforcement` is `"cgroup"` under either runtime (942–978, measured per ADR-0024). Start-timeout is classified before the 137⇒memory inference (1340–1346).
6. **Runtime probe / honesty states**: `_detect_runtime` tri-state (registered / not registered / probe failed, 644–712); `diagnose()` re-reads facts after the probe (471–476); image presence never claimed when the daemon is unreachable (477–489); doctor renders one vocabulary (`sandbox_report_rows`, src/paa/sandbox/base.py:1143-1241).
7. **WSL run** (src/paa/sandbox/wsl_backend.py:488-625): workspace charset gate (62, 303–307), UNC refusal (65–83), unshare probe (194–218), layered inner command (`ulimit -v/-t/-c`, `unshare --pid --fork --mount-proc [--net]`, `_build_inner_command` 220–270), `env -i` allowlist (328–335), timeout kills the wsl.exe client (367–377).
8. **Fallback chain**: `get_sandbox("auto")` docker → wsl → subprocess (`sandbox/__init__.py:74`, 133–164); an explicit backend is returned without probing (loud failure, 117–131); weak-isolation warning when auto lands on PROCESS (143–153). Boot-time bound falls back to subprocess after 40 s (runtime.py:1971-2000, `_SANDBOX_PROBE_BOUND_SECONDS=40`). `DockerSandbox.open`/`WslSandbox.open`/`DryRunSandbox.open` refuse loudly (docker_backend.py:1293-1317, wsl_backend.py:272-291, dryrun_backend.py:127-143) — a duplex downgrade is impossible, and the only session implementation is the subprocess one.
9. **Recursion** (recursion.py): depth ≤ min(profile ceiling, absolute 4) (143), node budget, DFS cycle detection with atomic check-then-record under an RLock (212–233); edges released on exit; node budget intentionally not refunded (235–244).
10. **Enforcement points above the sandbox** (wave-1 cross-reference): `PolicyRiskAgent` (policy.py) checks permissions, LOCKDOWN/SAFE patterns, paths, operator rules, anti-goals and the human gate — it never reads the sandbox's isolation level. The plan-step executor (reasoning.py:445) passes `allow_network=False` and runs on whatever backend the runtime holds; on the subprocess backend the network is not severed and the result honestly records PROCESS. The only per-call opt-in gate is the coder bash tool's `require_network_severance` (shell_tools.py:565-617). See F-06-12.
11. **Deployment**: socket mount + `group_add: ${DOCKER_GID:-999}` + loopback-only port publish (docker-compose.yml:225-231, 197–199); backend pinned to docker so an auto-probe failure cannot silently downgrade to host processes (157); host-path map `/data=${PAA_DATA_DIR}` (163); three networks (paa_net / paa_tools internal / paa_tools_egress, 355–388); gvisor override sets `runtime: runsc` on the daemon and defaults `PAA_SANDBOX__CONTAINER_RUNTIME=runsc` (docker-compose.gvisor.yml:52-65); daemon.json carries `--host-uds=all` and the old `--hostuds` spelling is absent (daemon.json:1-13, matches ADR-0024:86–99); worker/toolbox images non-root (uid 10001), no ENTRYPOINT, digest-pinned bases (worker/Dockerfile:31–67; toolbox/Dockerfile:66–121); Dockerfile installs only the digest-verified static Docker client, never the daemon (Dockerfile:184–232); fetch-images.sh enforces digest pins, refuses unpinned/variable/empty references, tags only across a mirror (789–937, 1156–1211).

## Findings

### [F-06-01] WSL backend records NAMESPACE and lets callers derive `network_severed=True` even when unshare is missing and the network was never severed
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency (effective-vs-requested isolation)
- Component: paa.sandbox.wsl_backend
- Location: src/paa/sandbox/wsl_backend.py:128-129 (static `isolation_level`), 310–323 (unshare-missing warning, run continues), 393–394 (result records the static level); src/paa/coder/shell_tools.py:603-605 and 605–608 (`network_severed` derived from `isolation_level >= NAMESPACE`)
- Root cause: the backend's `isolation_level` property is a constant `NAMESPACE`, but the containment actually delivered is conditional on `unshare` being present in the distro (`_build_inner_command` builds the plain `sh -c` form without `--net`/`--pid` when absent). The degradation is logged (`sandbox.wsl.unshare_missing`, `network_not_severed`) but never recorded on the `SandboxResult`.
- Trigger: Windows host, Docker unavailable, WSL backend selected, distro without util-linux `unshare` (the code itself calls minimal images out at wsl_backend.py:197-201), a step with `allow_network=False` that opens a socket.
- Expected: per the package's own invariant ("Effective isolation level is recorded truthfully", base.py docstring; ADR-0024's "the mechanism follows the **effective** runtime"), the result should record the degraded facts, and consumers that branch on isolation (coder bash tool's `network_severed`, preflight) should not report severance that did not happen.
- Actual: `SandboxResult.isolation_level=NAMESPACE` and `memory_enforcement="ulimit"` are returned unconditionally; `BashTool` computes `network_severed=True` from that level and reports it to the model and the Wave-2 ledger. The model is told the network was severed while the workload had full distro egress.
- Impact: a contained-workload guarantee is claimed but not delivered; downstream consumers (ledger attestation, model reasoning, severance checks keyed on isolation) are misled. Contrast with the Docker backend, which resolves the level from the *effective* runtime per run.
- Recommended fix: make the WSL result carry the effective facts — e.g. set backend-specific flags (`network_severed`, `pid_namespace`) on `SandboxResult`, or record a degraded level/`memory_enforcement`-style key when unshare is absent; make `BashTool` read the result's effective flags rather than re-deriving from the enum.
- Missing test: tests/sandbox/test_wsl_backend.py (33 lines) never touches `run()`; a test that fakes `_has_tool("unshare") → False` and asserts the result/payload records the degraded containment would have caught this.

### [F-06-02] WSL backend interpolates `spec.env` keys into a shell string unquoted — a command-injection site guarded only by caller discipline
- Severity: Medium
- Confidence: confirmed
- Category: security (shell command construction)
- Component: paa.sandbox.wsl_backend
- Location: src/paa/sandbox/wsl_backend.py:329-331 (`env_assignments = " ".join(f"{k}={_shell_quote(v)}" ...)`) and 334–335 (concatenated into the `sh -c` string)
- Root cause: values are POSIX-quoted (`_shell_quote`, 399–409) but **keys** are interpolated raw. `SandboxSpec.env` is `dict[str, str]` with no key validator (src/paa/sandbox/base.py:224; the tripwire at 337–354 checks size/Windows-keys only). The module's own docstring says every unquoted interpolation into this string is a command-injection site (wsl_backend.py:498-505).
- Trigger: any caller of `SandboxSpec(env=...)` that reaches `WslSandbox.run()` with a key containing shell metacharacters. Today the only first-party caller that validates key shape is the coder bash tool (`_ENV_NAME`, shell_tools.py:149, 235–267); other `run()`-path callers (validation/test_runner.py:184, marketplace smoke tests, recorder) pass config-derived keys, and the session-path callers (MCP/ACP) cannot reach WSL because it refuses `open()`.
- Expected: keys validated (identifier shape) at `SandboxSpec` level, or quoted/escaped like values.
- Actual: `FOO;rm -rf /` as a key becomes shell syntax inside the distro.
- Impact: defence-in-depth break on one backend; exploitability requires a hostile caller or a config/registry source that emits env keys, which no current first-party path does — hence Medium, not High.
- Recommended fix: validate env keys once in `SandboxSpec` (identifier regex — the coder tool's `_ENV_NAME` pattern already exists), or build the WSL env so the key is also single-quoted.
- Missing test: a WSL command-construction test with a metacharacter env key asserting refusal or inertness (the entire `run()`/`_build_inner_command` path is untested — see F-06-10).

### [F-06-03] Docker and WSL backends buffer the workload's entire output before applying the capture cap
- Severity: Medium
- Confidence: confirmed
- Category: security / resource-limit correctness
- Component: paa.sandbox.docker_backend, paa.sandbox.wsl_backend
- Location: src/paa/sandbox/docker_backend.py:1453 + 1549–1557 (`docker logs` read whole via `proc.communicate()`) and 1147–1153 (`truncated = len(...) > cap`; `stdout[:cap]` applied after the fact); src/paa/sandbox/wsl_backend.py:362-366 (`proc.communicate()` whole) and 379–385 (`[:cap]` after the fact). Contrast: src/paa/sandbox/subprocess_backend.py:1249-1291 (drain-with-cap, with the explicit rationale "Storing without bound lets a workload that prints in a loop exhaust host RAM")
- Root cause: the cap (`SandboxSettings.max_capture_bytes`, default 8 MiB) is enforced post-hoc on already-buffered bytes; during the run the container also writes an unbounded json-file log that `docker logs` then streams into client memory.
- Trigger: a workload inside its wall-clock budget that emits gigabytes of output (e.g. a loop printing to stdout for 30 s).
- Expected: the same "keep draining, stop storing" invariant the subprocess backend implements and documents.
- Actual: host RAM (and disk, daemon-side) grow with output volume within the budget; the cap only bounds what is *returned*.
- Impact: a contained workload can exhaust host memory/disk — the exact failure the capture cap exists to prevent, closed on one backend, open on the other two.
- Recommended fix: stream `docker logs`/`wsl.exe` stdout through the subprocess backend's `_read_capped` (already a static helper), and bound the container's log size (e.g. `--log-opt max-size=`) so the post-mortem read is bounded too.
- Missing test: a docker-backend test with a chatty fake daemon asserting the client stops storing past `max_capture_bytes` during the wait/logs phase.

### [F-06-04] Sandboxed MCP stdio client re-buffers the child's stream without a cap
- Severity: Medium
- Confidence: confirmed
- Category: security / robustness (resource-limit bypass around the sandbox)
- Component: paa.skills.adapters.mcp (SandboxedMcpClient)
- Location: src/paa/skills/adapters/mcp.py:352 (`self._buffer += chunk`), 336–356 (read loop runs for the session's life), 378–380 (line framing waits for a newline that may never come), 243–247 + 267 (session `timeout_seconds` defaults to `None`)
- Root cause: the sandbox caps the *transcript* (`_record_stdout`, subprocess_backend.py:777-794) and drains pipes, but the MCP client layers its own unbounded reassembly buffer above the session. A contained MCP server that streams bytes containing no newline (or a huge `Content-Length` body trickled slowly) grows host memory without bound; the session has no lifetime deadline by default.
- Trigger: a hostile or broken MCP server spawned through the adapter (the adapter exists precisely to contain untrusted servers).
- Expected: a buffer ceiling with session teardown when exceeded, mirroring the capture-cap philosophy.
- Actual: unbounded `bytearray` growth in the host runtime.
- Impact: host memory exhaustion reachable from a contained child, outside every recorded limit.
- Recommended fix: cap `_buffer` (e.g. at `max_capture_bytes`), kill the session and fail pending calls with a typed error when the ceiling is hit.
- Missing test: a fake server that streams newline-free garbage; assert the buffer is bounded and the session is torn down.

### [F-06-05] The ambient-env tripwire only recognises the Windows shape of an environment splat
- Severity: Low
- Confidence: confirmed
- Category: security / consistency
- Component: paa.sandbox.base
- Location: src/paa/sandbox/base.py:365-372 (`if len(self.env) > 40 and "SYSTEMROOT" in upper and "USERPROFILE" in upper`)
- Root cause: the heuristic requires both `SYSTEMROOT` and `USERPROFILE`, which a POSIX `dict(os.environ)` copy does not contain. A >40-variable Linux env splat — the same mistake the tripwire exists to catch — passes silently into `build_child_env` (src/paa/sandbox/base.py:799 merges the allowlist last, so every secret in the copy reaches the child).
- Trigger: a caller doing `SandboxSpec(env=dict(os.environ))` on a POSIX host. The coder bash tool is protected by its own 64-entry bound (shell_tools.py:139, 235–236); `SandboxSpec` callers without their own bound are not.
- Expected: a platform-neutral tripwire signal (e.g. large env containing `PATH`/`HOME` with an explicit override), or the same refusal on both platforms.
- Actual: Windows-shaped tripwire only.
- Impact: reduced protection against the one failure mode the field docstring names as the real threat (src/paa/sandbox/base.py:202-208).
- Recommended fix: key the tripwire on platform-neutral signals or require an explicit `allow_ambient=True` for deliberate copies.
- Missing test: `test_whole_environment_splat_is_refused` (tests/sandbox/test_subprocess_backend.py:362) builds a Windows-shaped splat; a POSIX-shaped splat case would have caught this.

### [F-06-06] A symlinked workspace relocates the jail to its target instead of being refused (and is re-read at spawn/mount time — TOCTOU window)
- Severity: Low
- Confidence: likely
- Category: security (path containment / TOCTOU)
- Component: paa.sandbox.base, paa.sandbox.docker_backend
- Location: src/paa/sandbox/base.py:625-645 (`resolve_workspace` follows symlinks and returns the target), 635–649 (`assert_inside_workspace` compares resolved-to-resolved, so the target passes); src/paa/sandbox/docker_backend.py:1239 (workspace resolved once at run start) and 851–862 (`--user` from `workspace.stat()` and `--volume host_path(...)` both derived from that resolved path); src/paa/sandbox/subprocess_backend.py:1061-1068 (cwd handed to the child as a *path string*, resolved at open, re-followed by the OS at spawn)
- Root cause: resolution is treated as strengthening the check (the docstring says a "symlink pointing at /etc becomes its true target"), but nothing refuses a workspace that resolves outside any trusted root — the jail is simply re-centred on the target. The resolved path is also used non-atomically: `resolve()` → later `stat()`/mount/`cwd=` — a workspace swapped to a symlink between provisioning and run changes which directory is mounted into the container and which owner `--user` derives from.
- Trigger: any writer with control over the workspace's parent directory (a previous workload on a shared parent, or a colluding local process) swapping the workspace path to a symlink before a run.
- Expected: a workspace that resolves outside the caller-declared root refused, or the mount/cwd re-validated immediately before use against the first resolution.
- Actual: the sandbox runs with cwd/HOME/TMPDIR at the symlink target; on Docker the bind-mount source follows it, so the container receives the target directory.
- Impact: bounded by the attacker already needing a write primitive outside the workspace — but on the Docker backend it is mount-source control rather than mere cwd confusion, which is why it is recorded. The subprocess backend is explicitly not a filesystem boundary, so its exposure is unchanged.
- Recommended fix: `lstat` the workspace and refuse a symlink whose target is not inside the caller-declared root; re-validate immediately before `create_subprocess_exec`/`docker create`.
- Missing test: a test that replaces the workspace with a symlink after `resolve_workspace` and asserts the run refuses or re-resolves consistently.

### [F-06-07] `SandboxSettings.default_deny_network` is dead configuration
- Severity: Low
- Confidence: confirmed
- Category: consistency / docs
- Component: paa.config.SandboxSettings
- Location: src/paa/config.py:619-620 (declaration, docstring "Deny network egress unless the skill holds ``PERM_NET_EGRESS``"); no reader anywhere (grep over src: the only occurrence is the definition). Actual denial is carried by `SandboxSpec.allow_network=False` default (src/paa/sandbox/base.py:255) and the Docker backend's `--network none` (docker_backend.py:939-941).
- Trigger: an operator sets `PAA_SANDBOX__DEFAULT_DENY_NETWORK=false` expecting allow-by-default (or documents reliance on it).
- Expected: either the setting participates in spec construction or it is removed/renamed with a docstring pointing at the real mechanism.
- Actual: flipping it changes nothing; network denial is structural, not configured.
- Impact: a misleading operator knob on a security-relevant surface.
- Recommended fix: delete the field or wire it as the default for `SandboxSpec.allow_network` where specs are built without an explicit value.
- Missing test: a config test asserting every SandboxSettings field is read somewhere (none exists; `tests/test_config_settings.py` does not cover it).

### [F-06-08] POSIX `_kill_tree` re-derives the process group from the live PID instead of the remembered pgid
- Severity: Low
- Confidence: confirmed
- Category: correctness (process cleanup)
- Component: paa.sandbox.subprocess_backend
- Location: src/paa/sandbox/subprocess_backend.py:1329 (early return when `returncode` is set), 1332–1336 (`os.killpg(os.getpgid(proc.pid), signal.SIGKILL)`); contrast the session path, which remembers the pgid exactly because "``os.getpgid`` stops answering once the leader is reaped" (362–367, 651–654, 680–685)
- Root cause: `_kill_tree` is the enforcement path for the watchdog breach and the `run_within` one-shot timeout. If the root exits between the `returncode` check (1314) and `os.getpgid`, the group kill is skipped (ProcessLookupError suppressed), the belt-and-braces `proc.kill()` is a no-op, and the root's descendants survive until the session's `_watch_exit` (which only covers the *session root*, not `run_within` children) or the caller's teardown notices.
- Trigger: watchdog breach firing in the same instant the workload root exits naturally with grandchildren still alive.
- Expected: use the remembered pgid (the child was spawned with `start_new_session`, so its pid *is* the pgid), as the session teardown does.
- Actual: a narrow race can orphan a grandchild tree inside the envelope.
- Impact: orphan holding the workspace open; bounded by the session lifetime and the fact the breach path usually fires while the tree is alive.
- Recommended fix: use `proc.pid` as the pgid for each registered child (the `Process` objects are already stored) and drop `os.getpgid`.
- Missing test: a `run_within` test that exits the root while a grandchild sleeps, asserting the grandchild is reaped (the session-root variant is tested at test_session.py:563; the run_within variant is not).

### [F-06-09] WSL timeout kill targets the wsl.exe client only; the Linux process tree's death is not enforced or verified
- Severity: Low
- Confidence: suspected
- Category: correctness (process cleanup)
- Component: paa.sandbox.wsl_backend
- Location: src/paa/sandbox/wsl_backend.py:367-377 (`proc.kill()` on the wsl.exe client; no `wsl --terminate`, no in-distro kill); backstop is `ulimit -t` CPU-seconds only (254–256)
- Root cause: on timeout the client is killed and the result reported; whether the distro-side process tree dies with the client is a platform behaviour the code neither enforces nor records. A wall-clock overrun of an *idle* (sleeping/blocked) process is bounded only by `ulimit -t` (CPU time), which a sleeping process never exhausts.
- Trigger: `timeout_seconds` expires while the workload is blocked on I/O inside the distro.
- Expected: a documented kill chain (e.g. in-distro pkill / `wsl --terminate <distro>` on the timeout path) or an explicit docstring caveat like the network one.
- Actual: client-only kill; residual-process risk is unaddressed in code and untested (no WSL host in CI — the 33-line test file never executes a run).
- Impact: possible orphan holding the workspace inside the VM until the distro shuts down. Suspected because WSL2 client-death semantics cannot be verified from code; flagged as an enforcement gap rather than a proven leak.
- Recommended fix: after killing the client, issue a bounded in-distro kill of the tracked pid/tree, or state the residual risk in the module docstring.
- Missing test: none possible without a WSL host — the honest fix is documentation plus a manual gate script; the absence of any run-path test is filed separately (F-06-10).

### [F-06-10] The WSL backend's entire execution path is untested
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: paa.sandbox.wsl_backend, tests/sandbox
- Location: tests/sandbox/test_wsl_backend.py:1-33 (whole file asserts `describe()` only); the tested surface is src/paa/sandbox/wsl_backend.py:135-154 of a 409-LOC backend
- Root cause: every security-critical behaviour of this backend — `_shell_quote` correctness, `_build_inner_command` layering, `to_wsl_path` drive/UNC translation and refusal, the `_UNSAFE_PATH_CHARS` gate, `env -i` assembly, `memory_enforcement="ulimit"` honesty, the unshare-missing degradation (F-06-01), the env-key injection site (F-06-02) — is pure string/code logic that runs identically on any host, yet none of it is exercised. The file's own docstring says only the *report* can be checked, which is not true for the command builder.
- Trigger: any change to the quoting or layering logic; nothing fails.
- Expected: parity with the docker backend's test discipline (1,919 test LOC against 1,633 source LOC), at least for the pure functions.
- Actual: 33 test LOC against 409 source LOC (ratio ≈ 0.08 vs the repo sandbox average 0.79).
- Impact: the injection site in F-06-02 and the honesty gap in F-06-01 are exactly the classes of bug this gap hides.
- Recommended fix: add pure-function tests for `_shell_quote` (metacharacter round-trip), `to_wsl_path` (UNC refusal, drive-only, lowercase drive, trailing slash), `_build_inner_command` (with/without unshare, timeout None, argv quoting), `_decode_wsl`, and a fake-`_has_tool` run-path test asserting the result records the degraded containment.
- Missing test: named above (this finding *is* the missing-test record for F-06-01/F-06-02/F-06-09).

### [F-06-11] gVisor evidence is a registration probe, not a working container — the doctor can report VM for a runtime that cannot start one
- Severity: Improvement
- Confidence: confirmed (mechanism); documented trade-off in ADR-0024
- Category: security / diagnostics
- Component: paa.sandbox.docker_backend
- Location: src/paa/sandbox/docker_backend.py:881-949 (`_detect_runtime` = membership in `docker info` Runtimes), 391–393 (`isolation_level` = VM when registered), vs docs/adr/0024:86–94 ("A registration that lists a runtime is therefore not evidence that the runtime works; the evidence is a container that starts under it")
- Root cause: ADR-0024 itself establishes that `docker info` listing `runsc` proves nothing (the mis-spelled-flag failure mode), yet the code's only evidence is that same listing. Honesty is preserved on the run path — a broken runsc fails `docker create` and the daemon error is passed through verbatim (1215–1225), so no *completed run* ever records VM falsely — but `paa doctor`/`diagnose()` will present VM as the level an operator will get, on a host where every container would fail.
- Trigger: runsc registered with broken `runtimeArgs` (the exact failure the ADR documents), or a daemon restarted without the runtime after the probe cached `_runtime_available=True` (cached per instance, 668–669).
- Expected: a canary probe (create+start+remove a trivial container under the requested runtime, TTL-cached) as the evidence for `runtime_available=True`, matching the ADR's own standard of evidence.
- Actual: registration listing only.
- Impact: an operator is told containment is VM-level on a host where nothing can start; the failure surfaces only at the first real run.
- Recommended fix: as above; keep the registration probe as the cheap first check and the canary as the deciding one.
- Missing test: a diagnose test with a runtime that is listed but fails a canary start, asserting the doctor says "registered but not usable".

### [F-06-12] No dispatch-path check ties a step's risk to the backend's isolation level — the containment gate documented in the sandbox contract is unimplemented
- Severity: Medium
- Confidence: confirmed
- Category: security / consistency (wave-1 cross-reference: policy enforcement per backend)
- Component: paa.agents.policy, paa.agents.reasoning, paa.sandbox.base (contract text)
- Location: src/paa/sandbox/base.py:8-12 ("The policy layer is expected to refuse high-risk skills when the available level is below what the skill's risk profile demands") and 97–104 (`is_real_containment`, "callers can branch"); src/paa/agents/policy.py:202-225 (verdict pipeline — permissions, LOCKDOWN, irreversible, paths, rules, anti-goals, gate; no isolation input anywhere); src/paa/agents/reasoning.py:445 (plan-step executor builds `allow_network=False` and runs on whatever backend the runtime holds); the only consumers of `is_real_containment` are `sandbox/__init__.py:143` (factory warning log), cli/init_wizard.py:427 (wizard display) and coder/shell_tools.py:383/474–526 (per-call opt-in `require_network_severance`)
- Root cause: the design sentence in the sandbox contract was never wired: `PolicyRiskAgent` is constructed without a sandbox reference and its verdicts never mention containment. A step that requires NAMESPACE-or-better (e.g. one whose safety argument depends on network severance or filesystem confinement) is dispatched identically on a PROCESS backend; the only protections are (a) the factory's one-time warning log, (b) the per-run honest `isolation_level` in the result, and (c) the coder bash tool's *opt-in* `require_network_severance` flag a model may simply not pass.
- Trigger: a plan step whose safety depends on severance/confinement dispatched under any mode on a host where only the subprocess backend is healthy (the documented target machine), or on the skill paths where `allow_network=False` is asserted but not enforced on subprocess.
- Expected: `PolicyRiskAgent` (or the orchestrator between verdict and dispatch) refusing or gating steps requiring NAMESPACE-or-better when `runtime.sandbox.isolation_level.is_real_containment` is False — or an explicit, recorded waiver.
- Actual: no such refusal exists; the SUPERVISED/ASK/AUTO gates all operate on plan text and mode only.
- Impact: this is the concrete answer to agent-05's open question: for findings whose severity depended on sandbox behaviour, **enforcement does not harden with the backend at the policy layer** — the honest per-run recording is the only compensating control, plus the AST pre-scan for inspectable code. On the subprocess backend, `allow_network=False` is a code-review property, not containment (subprocess_backend.py:1162-1183), and nothing above the sandbox compensates by requiring a stronger backend.
- Recommended fix: thread the runtime's sandbox (or a cached isolation level) into `PolicyRiskAgent.handle` via `AgentContext`, and add a rule: steps requiring real containment with a PROCESS-level backend ⇒ blocked or `requires_human_gate=True, reason="PROCESS-level sandbox"`.
- Missing test: a policy test asserting a containment-requiring step is refused/gated when the runtime's sandbox is a `SubprocessSandbox` (today no test can even express that, because the agent takes no sandbox).

### [F-06-13] Docker container name embeds `parent_task_id` without charset validation
- Severity: Nit
- Confidence: confirmed
- Category: correctness
- Component: paa.sandbox.docker_backend
- Location: src/paa/sandbox/docker_backend.py:1290 (`stem = f"paa-{spec.parent_task_id or 'task'}"`, truncated but never charset-checked; Docker requires `[a-zA-Z0-9][a-zA-Z0-9_.-]*`)
- Trigger: a task id containing `/`, `:`, or whitespace (ids elsewhere are free-form strings).
- Expected: sanitize or hash the id into the name.
- Actual: `docker create` fails with the daemon's error passed through verbatim (legible but misattributed to the workload).
- Impact: cosmetic; a run fails with a confusing error.
- Recommended fix: `re.sub(r"[^a-zA-Z0-9_.-]", "-", stem)`.
- Missing test: a `_container_name` test with a hostile id.

### [F-06-14] Docker backend caches `_healthy`/`_runtime_available` for the process lifetime; a daemon reconfiguration mid-process is invisible until a run fails
- Severity: Nit
- Confidence: confirmed
- Category: robustness
- Component: paa.sandbox.docker_backend
- Location: src/paa/sandbox/docker_backend.py:317, 753–767 (`_healthy` cached under a monotonic TTL, an indeterminate probe under a bounded cooldown), 321, 905 (`_runtime_available` cached once probed)
- Location: src/paa/sandbox/docker_backend.py:305, 307 (`_healthy` and its stamp), 686–710 (cached under a monotonic TTL since PR #525 / issue #341: 60 s positive, 10 s negative), 805–849 (`_runtime_available` cached once determinate — still open)
- Trigger: operator registers/unregisters runsc or restarts the daemon while the runtime process is up.
- Expected: TTL-based re-probe (the image-presence check already uses a TTL, 634–661 — the asymmetry is visible in the same file).
- Actual: stale states; the failure surfaces as a verbatim daemon error on the next run (honest, but late).
- Impact: minor; diagnostic staleness, not a containment claim (the run path re-fails loudly).
- Recommended fix: reuse the image-presence TTL pattern for the runtime probe.
- Missing test: a TTL-expiry test mirroring `test_the_image_presence_check_is_cached` (test_docker_backend.py:460) — written for `healthcheck` (`test_healthcheck_caches_negative_then_recovers_after_ttl`, test_docker_backend.py:2294), not for the runtime probe.

## Tests inspected

- **tests/sandbox/** — 4,401 LOC total (inventory). Read in full: conftest.py (77 — the `WaitForRecorder` budget-recording fixture; budgets are asserted, not clocks), test_wsl_backend.py (33). Inspected at test-name + selected-body level: test_docker_backend.py (1,919 LOC, ~90 tests: runsc arg selection, effective-runtime honesty, containment flags, `--user` invariants including numeric-root refusal for `--user 00` (:637), exec_tmpfs shadowing, network existence checks, host-path map, work-budget separation, start-timeout ≠ work-timeout, 137-start-kill ≠ memory, removal on every path, state-query degradation, removal-overrun reaping); test_subprocess_backend.py (424: real-process env isolation, PATH, tree kill with orphan check, output cap, jail refusals, splat tripwire, work-budget-only wait, grace-not-applied preflight/describe); test_session.py (747: duplex contract, EOF, kill -9 reaping, idle lifetime timeout, envelope breach kill, allowlist env, run_within envelope enforcement, refusing backends); test_win32.py (375: Job Object branch degrades on non-Windows (:153), WSL probe degrades (:258), one platform constant); test_auto_selection.py (163: order, degradation warning, explicit-no-probe); test_recursion.py (223: depth/node/cycle, stack safety); test_cancellation.py (221: cancel kills tree, re-raises, no resource warnings); test_base.py (219: doctor rows vocabulary).
- **tests/deployment/** — grep + structural reads: test_daemon_config.py (143: daemon.json valid JSON, known keys only, `--host-uds=all` present and `--hostuds` absent, override agreement), test_compose_config.py (433: every compose `PAA_*` variable maps to a real settings field; build/image pairing), test_fetch_images.py (2,541, not read in depth — pin/merge/refusal coverage), test_compose_env.py (478), test_dockerfile_embed.py (80), test_live_server_pass.py (407).
- **Gaps** (filed as findings): WSL execution path entirely untested (F-06-10); no test asserts policy refuses weak-isolation dispatch (F-06-12); no streaming-cap test for docker/wsl output (F-06-03); no MCP read-buffer bound test (F-06-04); no symlink-swap/TOCTOU test (F-06-06); `default_deny_network` untested because unread (F-06-07).

## Conclusions

1. **The honesty architecture is real and mostly honoured.** `IsolationLevel` is declared per backend and recorded per run; the Docker backend resolves VM/NAMESPACE from the *effective* runtime, keys `memory_enforcement` to the measured mechanism (`"cgroup"` under either OCI runtime, per the ADR-0024 measurement), separates start-timeout from work-timeout, refuses duplex sessions it cannot deliver (docker/wsl/dryrun all raise rather than degrade), and `build_child_env` builds from empty rather than subtracting. The Windows Job Object path records `"job_object"` honestly and degrades to `"watchdog"` with the degradation visible; it is never claimed equivalent to gVisor anywhere in code or docs — the base docstring states the opposite explicitly.
2. **The fallback chain does not silently weaken containment while reporting the stronger mode — with one exception.** `auto` degrades strongest-first with a warning; explicit backends fail loudly; boot's probe-timeout fallback to subprocess logs a named downgrade; per-run results carry the true level. The exception is the WSL backend: its unshare-missing degradation changes the delivered containment without changing the recorded one, and the coder bash tool then derives `network_severed=True` from the recorded level (F-06-01). That is the exact invariant violation the skill flags, on a conditional trigger.
3. **The strongest gaps are on the WSL backend and the layer just above the sandbox.** WSL combines the only string-built command surface (env-key injection site, F-06-02), the untested execution path (F-06-10), and the honesty gap (F-06-01) in one 409-LOC file. Above the sandbox, the containment-vs-risk check the contract promises does not exist (F-06-12); the per-run honest recording and the opt-in bash-tool flag are the only compensating controls.
4. **ADR-0024's socket decision is implemented as documented and is the accepted weakest link.** The socket mount, `group_add`, digest-pinned static client, non-root daemon, hardened worker flags, loopback-only API publish, and three-network split are all present in the compose files and enforced by tests; the socket proxy / executor-sidecar alternative remains future work by design (documented trade-off, not a defect). Nothing in the current tree pins `paa_tools`/`paa_tools_egress` — the tool layer that would use them is not built yet (roadmap, matches ADR-0024's "the creation is the tool layer's job").
5. **Recursion containment is delegation-level, not sandbox-nesting.** `RecursionGuard` bounds depth/breadth/cycles of delegation and is race-safe; there is no sandbox-in-sandbox execution path to bound (worker containers carry no Docker client, and the toolbox image deliberately omits the `paa` package), so the nesting question reduces to the delegation guard, which is sound.

## Unresolved concerns

1. **F-06-01's real-world trigger width** depends on which distros operators can actually point `WslSandbox` at (`distro` is a constructor default `Ubuntu-24.04`; I did not find a config field exposing it — only tests and the factory construct it with defaults). If no configuration path can select a minimal distro, the trigger narrows to a broken distro; the orchestrator should confirm.
2. **WSL2 client-death semantics** (F-06-09) need one manual experiment on a Windows host (kill wsl.exe mid-sleep, inspect the distro process table) to upgrade or dismiss the suspected orphan risk.
3. **`rpc_host.py`'s `asyncio.StreamReader()` reassembly buffer** (rpc_host.py:1407) sits above a session the same way the MCP client's buffer does; I did not trace the framing kit's line-length behaviour (`LimitOverrunError` handling) far enough to say whether it is bounded — flagged for the pipelines owner as the same pattern as F-06-04.
4. **AST scanner bypass surface** (comprehensions, lambdas, dunder access) is the other half of the subprocess backend's network/fs story; scanner internals are validation-domain (another agent's scope), but F-06-12's severity assessment assumed the scanner is the pre-execution gate — if the scanner has easy bypasses, F-06-12's impact on the subprocess backend rises accordingly.
5. **Agent-05's three findings, answered as far as my scope allows:** (a) the SUPERVISED human gate does *not* depend on backend behaviour — it is decided in `PolicyRiskAgent._needs_gate` (policy.py:336-370) from mode + risk + step flags, before any sandbox exists; (b) what *does* depend on the backend is whether an approved step's declared denials (network, filesystem) are enforceable, and nothing above the sandbox checks that (F-06-12); (c) the effective-vs-requested recording is honest on subprocess/docker, conditional on WSL (F-06-01), and trivially honest on dryrun (NONE, nothing runs).
