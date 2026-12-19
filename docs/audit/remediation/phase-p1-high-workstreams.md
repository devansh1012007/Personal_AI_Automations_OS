# Phase P1 - Remaining High-Severity Findings (33)

Fix approaches, acceptance criteria and effort per workstream. Line numbers
refer to `main @ bb0be34`; re-locate by content after the rebase (ledger titles
are content-addressed). Commit discipline: one finding = one commit = one red-green
test wherever feasible.


## 4.1 WS-H1 - Sandbox isolation hardening (5 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/sandbox/docker_backend.py:883` | Docker backend leaks a Windows PATH into the Linux container (build_child_env integration) | shifted |
| `src/paa/sandbox/subprocess_backend.py:919` | `run_within` awaits `proc.wait()`, which blocks on pipe EOF, not on process exit: a grandchild that inherited stdout/stderr stalls the on... | present |
| `src/paa/sandbox/wsl_backend.py:272` | `cd` failure fails OPEN: workload still execs, `ulimit -v` memory cap silently skipped | shifted |
| `src/paa/sandbox/wsl_backend.py:275` | `unshare --pid --fork --mount-proc` without `--user`/root: EPERM on a stock Ubuntu-24.04 distro makes EVERY run fail instead of degrading | shifted |
| `src/paa/sandbox/wsl_backend.py:377` | timeout "kill" terminates only the Windows `wsl.exe` client; the Linux workload survives while the result claims it was killed | shifted |

1. `docker_backend.py:883` - add `PATH` to the Windows-key strip set (lines 886-887)
   or remap it to a Linux default PATH. Test: no backslash/drive-letter survives into
   the container env.
2. `src/paa/sandbox/subprocess_backend.py:919` - stop relying on pipe EOF: on timeout kill the captured
   process group first (SIGKILL to the pgid recorded at spawn), then reap and collect.
   Test: grandchild holding pipes must not outlive the timeout.
3. `wsl_backend.py:272` - make `cd` failure fatal inside the inner `sh -c`
   (`cd <dir> || exit 127` before the limit chain). Test: nonexistent workspace fails OPEN.
4. `wsl_backend.py:275` - probe unshare capability once; when uid != 0 add
   `--user --map-root-user`; record `memory_enforcement=none` honestly when the probe
   fails instead of silently degrading. Test on a non-root distro image.
5. `wsl_backend.py:377` - on timeout kill the distro-side tree (`wsl.exe -d <distro> --
   pkill -KILL -P <pid>` or by distro-captured pgid) before killing the wsl.exe client.
   Manual checklist: Linux process verified gone.

Effort: 5-6 days (highest risk; platform-dependent testing). Owns the Windows/WSL CI job.

## 4.2 WS-H2 - Agent orchestration correctness (5 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/agents/context_agents.py:384` | planner feeds FACT ids to graph traversal that requires ENTITY ids; graph tier silently always empty | - |
| `src/paa/agents/policy.py:280` | traversal gate cannot see the plan shapes it is documented to scan (unquoted and single-backslash paths) | - |
| `src/paa/agents/reasoning.py:459` | task workspace never reaches the worker sandbox; steps run in the server process's cwd | - |
| `src/paa/agents/reasoning.py:459` | WorkerCell sandbox workspace reads a metadata key nobody ever sets; jail silently becomes the host process CWD | - |
| `src/paa/agents/specialists/coding.py:121` | specialist's model call drops all routing context, breaking escalation policy and audit attribution | - |

1. `context_agents.py:384` - translate FACT ids to ENTITY ids at the planner/graph
   boundary (or accept both id kinds explicitly). Contract test: planner output -> non-empty
   traversal results.
2. `policy.py:280` - normalise plan text (unquoted tokens, single-backslash paths) into
   the canonical shape the traversal gate scans. Tests: each documented bypass shape.
3. `reasoning.py:459` (workspace) - thread the task workspace into WorkerCell sandbox
   construction; fail closed when absent (or allocate a per-task temp dir). Test: steps run
   with the workspace as cwd.
4. `reasoning.py:459` (metadata key) - wire the producer that sets the documented key or
   read the single shared constant. One source of truth, one test.
5. `src/paa/agents/specialists/coding.py:121` - propagate routing context into the specialist's model call
   and the audit attribution payload. Test: captured request carries the context.

Effort: 4-5 days.

## 4.3 WS-H3 - Coder facade policy parity (1 finding)

| Location | Defect | Status |
|---|---|---|
| `src/paa/coder/pipeline.py:174` | the coder pipeline facade path reintroduces the PLAN-mode exemption for the mutating runtime tools that `CoderAgent.build` fixed | - |

`coder/pipeline.py:174` - route facade tool invocations through the same permission gate
as the primary path (share the gate object, do not duplicate the check). Test: PLAN mode +
mutating runtime tool via facade must be denied. Effort: 0.5 day.

## 4.4 WS-H4 - Marketplace & package integrity (4 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/marketplace/installer.py:265` | staging loop writes/execute-trusts unvalidated member names; Windows drive-absolute members escape the smoke sandbox dir | - |
| `src/paa/marketplace/package.py:251` | content-hash framing is ambiguous: two different payloads share one hash, defeating the tamper-detection claim | - |
| `src/paa/marketplace/package.py:386` | non-UTF-8 `.py` is scanned as an empty source, silently bypassing the installer's AST gate | - |
| `src/paa/marketplace/registry_client.py:414` | LocalDirectoryRegistry.fetch can serve a different package/version than requested | - |

1. `installer.py:265` - validate every archive member path before staging (reject
   drive-absolute, absolute, `..`); extract under a sanitised staging root. Test: Windows
   drive-absolute member.
2. `package.py:251` - unambiguous content-hash framing (length-prefixed payload or canonical
   JSON), version bump, backcompat verifier. Test: two different payloads never share a hash.
3. `package.py:386` - decode with `tokenize.open` or refuse non-UTF-8 sources with a clear
   error (never scan empty text). Test: latin-1 `.py`.
4. `registry_client.py:414` - pin the resolved directory per request; verify served manifest
   name/version equals the request. Test: colliding local layout.

Effort: 3-4 days.

## 4.5 WS-H5 - Memory & ledger durability (4 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/ledger/events.py:119` | digest commits to payload shapes the persisted row serialises differently; any payload carrying a `datetime`/`set`/`BaseModel` permanentl... | - |
| `src/paa/ledger/recovery.py:833` | Blobbed `PIPELINE_CALL_COMPLETED` rows are invisible to the interrupted-call scan, so the boot sweep appends a false `PIPELINE_CALL_FAILE... | - |
| `src/paa/ledger/recovery.py:979` | Workspace drift reconciliation is dead wiring: nothing ever checkpoints, so the sweep's restore/rollback path can never fire | - |
| `src/paa/memory/creator.py:1365` | claimed signals stranded in `processing` forever; module docstring claims the opposite | - |

1. `creator.py:1365` - requeue sweep recovering signals stranded in `processing`
   (docstring-conformant). Test: crash-injection then recovery.
2. `events.py:119` - canonicalise the payload once; use the same canonical form for digest
   and persisted row. Round-trip test with a datetime-bearing payload.
3. `recovery.py:833` - include blob-backed PIPELINE_CALL_COMPLETED rows in the boot sweep.
   Test: blobbed row is detected.
4. `recovery.py:979` - implement the missing workspace-drift checkpoint writes (or remove
   the sweep with a documented decision). Test: restore actually fires.

Effort: 3-4 days.

## 4.6 WS-H6 - Model contract layer (1 finding)

| Location | Defect | Status |
|---|---|---|
| `src/paa/models/base.py:700` | model-layer validator silently drops boolean schemas (`items: false`, `anyOf: [false]`) and `additionalProperties: false` without `proper... | - |

`models/base.py:700` - preserve boolean JSON schemas (`items: false`, `anyOf: [false]`)
and `additionalItems` in the model-layer validator. Test: boolean schema survives the round
trip and still rejects everything downstream. Effort: 0.5 day.

## 4.7 WS-H7 - Skills runtime security (2 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/skills/adapters/mcp.py:757` | `_invocation_env` writes revealed secret values into the sandbox child's environment, contradicting the chain's own value-never-leaks inv... | - |
| `src/paa/skills/usa.py:239` | Unified Skill Adapter bypasses the schema gate's unsupported-keyword refusal; `validate_tool_output`/`validate` are dead code | - |

1. `src/paa/skills/adapters/mcp.py:757` - `_invocation_env` must never place revealed secret values into the child
   environment; enforce the never-leaks invariant with an env-scan test.
2. `src/paa/skills/usa.py:239` - route `validate_tool_output` through the same unsupported-keyword refusal
   as the schema gate. Test: unsupported keyword through the adapter.

Effort: 1-1.5 days.

## 4.8 WS-H8 - Storage schema contracts (1 finding)

| Location | Defect | Status |
|---|---|---|
| `src/paa/storage/relational/schema_sqlite.sql:244` | contentless FTS sync contract is broken on the migrate-forward path: raw-text trigrams become permanent ghost entries | - |

`schema_sqlite.sql:244` - add a migration step rebuilding the contentless FTS index from
raw text (full re-population with `(rowid, text)` inserts) so raw-text trigrams are not
permanently missing on the migrate-forward path. Migration test compares pre/post query
results with a fresh build. Effort: 1 day.

## 4.9 WS-H9 - Validation patch parser (1 finding)

| Location | Defect | Status |
|---|---|---|
| `src/paa/validation/patch.py:395` | removed lines starting with `-- ` are misparsed as new file headers; valid patches are rejected | - |

`patch.py:395` - treat a header candidate as a header only outside hunk line runs so
removed lines starting with `-- ` are not misparsed. Test: patch whose removed line begins
with `-- `. Effort: 0.5 day.

## 4.10 WS-H10 - Recorder proxy frame limits (1 finding)

| Location | Defect | Status |
|---|---|---|
| `src/paa/recorder/proxy.py:140` | a > 64 KiB NDJSON frame raises ValueError out of `read_frame` and kills the proxy instead of getting the promised error reply | present |

`proxy.py:140` - catch the oversized-frame condition in the serve loop; raise the
StreamReader limit for the proxy connection or answer a JSON-RPC frame-too-large error and
resync. Test: 128 KiB frame; proxy survives with an error response. Effort: 0.5 day.

## 4.11 WS-H11 - TUI data contracts (2 findings)

| Location | Defect | Status |
|---|---|---|
| `src/paa/tui/runner.py:79-90` | `_gather_rows` passes `CorrelationHead` objects where uuids are expected; against the real `LedgerStore` the task table is always empty a... | - |
| `src/paa/tui/runner.py:391` | 397, 406-411 (with 560-562) — `_read_line` conflates "input timeout" with EOF: the interactive dashboard exits after 20 idle seconds, and... | - |

1. `src/paa/tui/runner.py:164` - convert CorrelationHead to the correlation id the LedgerStore API
   documents before the call. Test against a real LedgerStore (not a mock).
2. `src/paa/tui/runner.py:391` - distinguish input timeout from EOF in `_read_line`: EOF exits,
   timeout continues. Tests: both paths against the real runner.

Effort: 1 day.

## 4.12 WS-H12 - Cross-module HIGH sweep (6 findings)

| Location | Defect | Status |
|---|---|---|
| `scripts/test-env.sh:32` | redislite server is shut down when the heredoc python exits; "redis: up" is false | - |
| `src/paa/acp/server.py:258` | session/cancel racing the prompt task's first step leaves the session/prompt request unanswered forever | - |
| `src/paa/docssite/links.py:601` | markdown link to an absolute or root-escaping destination crashes the render with unhandled ValueError (and diverges from the markdown-li... | - |
| `src/paa/improvement/meta.py:66` | incremental prototype update is not a running mean; diverges from `fit()` on identical data | - |
| `src/paa/pipelines/registry.py:497` | `_scan_installed` silently collapses multiple installed versions; lexicographic sort can register the OLDER one | - |
| `src/paa/runtime.py:260` | `Runtime.close()` never releases the model layer's HTTP sessions: `EscalatingModelRouter` has no `aclose`, so the teardown entry is a per... | - |

1. `src/paa/pipelines/registry.py:497` - register all installed versions or select by explicit rule
   (highest semver). Test: two installed versions.
2. `acp/server.py:258` - answer the session/prompt request when cancel races the first
   step. Test: cancel before first step.
3. `docssite/links.py:601` - absolute/root-escaping destinations become broken-link
   warnings, not unhandled ValueError. Test: root-escaping destination.
4. `improvement/meta.py:66` - true running mean, equivalent to `fit()` on identical data.
   Equivalence test.
5. `runtime.py:260` - `EscalatingModelRouter.aclose()` called from `Runtime.close()`.
   Leak test asserts sessions closed.
6. `scripts/test-env.sh:32` - keep the redislite server alive beyond the heredoc
   (background process, trap-based cleanup) so "redis: up" is real. Script-level test.

Effort: 2-2.5 days.


## 4.13 Sequencing and dependencies

WS-H1 first (its CI jobs are reused by every later sandbox-touching batch).
WS-H2 and WS-H4 next, in parallel. WS-H5 precedes WS-H8 (shared storage fixtures).
WS-H10 merges before WS-H11 (recorder contract the TUI depends on). Remaining small
workstreams fill parallel capacity. One engineer per parallel lane: P1 completes in
about two calendar weeks.
