# Agent 06 Audit Summary — Sandbox, Process Isolation & Platform Security

**Full report:** `agents/agent-06-sandbox-security.md` (41,731 bytes) · **Skill:** `skills/agent-06-sandbox-security/SKILL.md`

## Scope
Audit the complete containment boundary across backends (subprocess, Docker, gVisor, WSL, Windows Job Objects, dry-run), fallback honesty, and effective-vs-requested isolation recording.

## Assigned primary scope
- src/paa/sandbox/
- Dockerfile
- Dockerfile.embed
- docker-compose.yml
- docker-compose.gvisor.yml
- deploy/
- tests/sandbox/
- tests/deployment/

## Files reviewed (report lists ~39 referenced entries; exact list in full report)

## Findings summary
**Total: 14** — Medium: 6, Low: 5, Nit: 2, Improvement: 1

## Key findings
- **F-06-01** — WSL backend records NAMESPACE and lets callers derive `network_severed=True` even when unshare is missing and the network was never severed
- **F-06-02** — WSL backend interpolates `spec.env` keys into a shell string unquoted — a command-injection site guarded only by caller discipline
- **F-06-03** — Docker and WSL backends buffer the workload's entire output before applying the capture cap
- **F-06-04** — Sandboxed MCP stdio client re-buffers the child's stream without a cap
- **F-06-05** — The ambient-env tripwire only recognises the Windows shape of an environment splat
- **F-06-06** — A symlinked workspace relocates the jail to its target instead of being refused (and is re-read at spawn/mount time — TOCTOU window)
- **F-06-07** — `SandboxSettings.default_deny_network` is dead configuration
- **F-06-08** — POSIX `_kill_tree` re-derives the process group from the live PID instead of the remembered pgid
- **F-06-09** — WSL timeout kill targets the wsl.exe client only; the Linux process tree's death is not enforced or verified
- **F-06-10** — The WSL backend's entire execution path is untested
- **F-06-11** — gVisor evidence is a registration probe, not a working container — the doctor can report VM for a runtime that cannot start one
- **F-06-12** — No dispatch-path check ties a step's risk to the backend's isolation level — the containment gate documented in the sandbox contract is unimplemented

## Tests inspected
- **tests/sandbox/** — 4,401 LOC total (inventory). Read in full: conftest.py (77 — the `WaitForRecorder` budget-recording fixture; budgets are asserted, not clocks), test_wsl_backend.py (33). Inspected at test-name + selected-body level: test_docker_backend.py (1,919 LOC, ~90 tests: runsc arg selection, effective-runtime honesty, containment flags, `--user` invariants including numeric-root refusal for `--user 00` (:637), exec_tmpfs shadowing, network existence checks, host-path map, work-budget separation, start-timeout ≠ work-timeout, 137-start-kill ≠ memory, removal on every path, state-query degradation, removal-overrun reaping); test_subprocess_backend.py (424: real-process env isolation, PATH, tree kill with orphan check, output cap, jail refusals, splat tripwire, work-budget-only w...

## Conclusions
1. **The honesty architecture is real and mostly honoured.** `IsolationLevel` is declared per backend and recorded per run; the Docker backend resolves VM/NAMESPACE from the *effective* runtime, keys `memory_enforcement` to the measured mechanism (`"cgroup"` under either OCI runtime, per the ADR-0024 measurement), separates start-timeout from work-timeout, refuses duplex sessions it cannot deliver (docker/wsl/dryrun all raise rather than degrade), and `build_child_env` builds from empty rather than subtracting. The Windows Job Object path records `"job_object"` honestly and degrades to `"watchdog"` with the degradation visible; it is never claimed equivalent to gVisor anywhere in code or docs — the base docstring states the opposite explicitly.
2. **The fallback chain does not silently weaken containment while reporting the stronger mode — with one exception.** `auto` degrades strongest-first with a warning; explicit backends fail loudly; boot's probe-timeout fallback to subprocess logs a named downgrade; per-run results carry the true level. The exception is the WSL backend: its unshare-missing degradation changes the delivered containment without changing the recorded one, and the coder bash tool then derives `network_severed=True` from the recorded level (F-06-01). That is the exact invariant violation the skill flags, on a conditional trigger.
3. **The strongest gaps are on the WSL backend and the layer just above the sandbox.** WSL combines the only string-built command ...
