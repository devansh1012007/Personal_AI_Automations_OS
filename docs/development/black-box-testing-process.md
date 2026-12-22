# Black-box testing of `paa`

This document records the process used to test the `paa` runtime from the **user side**:
terminal commands, TUI and API surfaces only. It is not about the unit or integration
suites - those live under `tests/`. The point of a black-box pass is to find what a user
meets: silent no-ops, refusals without remedies, wrong exit codes, and anything that
takes more than two commands to work.

The campaign this process comes from ran on 2026-12-21 against `paa` 4.2.0 and filed its
findings as GitHub issues #128-#146. The raw evidence (`findings.md`, per-task logs,
record bundles) lives outside the repository, in the campaign directory.

## 1. Principles

- **Observe, don't infer.** Every conclusion comes from a command's output or a file it
  produced. Source is read only to provision (env var names, protocol shapes), never as
  proof that something works.
- **Never use the repository's test suite as evidence** for a capability claim. A green
  suite says the tests pass; the campaign asks whether the product works when driven by
  hand. A test run that happens as a side effect of exercising a feature (for example the
  gates `paa improve` runs) is part of the feature under test, and is labelled as such.
- **Isolate state.** Test against a fresh `PAA_HOME` and workspace, never the operator's
  real state. Their ledger, memory and parked tasks are data, not fixtures.
- **Reproduce twice before reporting.** A finding is filed only when it happened again,
  unless it is deterministic by construction (a refused gate, a schema error).
- **Count the commands.** Anything that needs more than two commands, a manual file edit,
  or hidden knowledge to work is a finding, even if it eventually works.

## 2. Environment

What the campaign used, and why each piece matters:

| Piece | Used for | Notes |
|---|---|---|
| `paa` from `.venv/bin` | every surface | symlinked into a campaign `tools/` dir on `PATH` |
| Docker daemon | the default sandbox backend | `docker info` must answer; the worker image must exist |
| Model credentials | `paa agent`, `paa submit`, chat | `.env` in the working directory; the process `PATH` alone is not enough |
| `gh` authenticated | filing issues | needs `repo` scope |
| External harnesses (`codex`, `opencode`) | attach tests | each brings its own auth and its own version range |
| `script` | driving TUIs | a PTY without `tmux`/`expect` |
| `jq`, `curl` | API surfaces | `paa serve` exposes JSON over loopback |

`paa doctor` is the pre-flight: read every row and note anything degraded
(`vector`, `graph`, `sandbox`, `model router`, `ledger watchdog`). Degraded is not
failed - record it, because it changes what a result means (a hash embedder makes
semantic-recall findings weaker).

## 3. The campaign home

```bash
ROOT=/tmp/paa-campaign-$(date +%Y%m%d-%H%M%S)
mkdir -p "$ROOT"/{home,ws,evidence,tools,npm,data}
export PAA_HOME="$ROOT/home"          # never the operator's ~/.paa
export PATH="$ROOT/tools:$PATH"       # paa, and wrappers for harnesses
```

- `home/` - the isolated runtime state (ledger, memory, sessions, records, threads).
- `ws/` - the workspace the agent and harnesses are jailed to.
- `evidence/` - one directory per task; every command is `tee`d here.
- `tools/` - `paa` symlink plus wrapper scripts (for example an `opencode` wrapper
  pointing at the real install when the PATH shim is broken).
- Run `paa` from the directory that holds `.env` (provider keys are read from the
  current directory), and pass the campaign workspace with `--workspace`.

## 4. Task design

Three end-to-end scenarios, each carrying a capability checklist. Scenarios surface UX
problems that isolated probes miss; the checklist keeps coverage honest.

### Task A - cognition

Capabilities: tool use, concept mapping, memory relevance, learning from mistakes.

1. Record the tool catalogue: `paa agent --list-tools` and again with `--workspace`.
2. One file turn: create a file, read it back, derive a second file. Check the workspace
   afterwards - the agent's own summary is not evidence that a file exists.
3. Seed linked facts across turns, then ask a multi-hop question. Repeat with
   distractors present.
4. Store a contradicting fact, then an explicit negation. Watch for quarantine,
   silent overwrite, or a dropped statement.
5. Force a failing step (a missing file, a bad path) and see whether the agent adapts.

### Task B - ecosystem

Capabilities: Claw Hub tools, attaching `codex` and `opencode`.

1. Install the hub CLI, pull a real skill, and feed it to `paa skills install`.
   Inspect what the hub actually ships (usually `SKILL.md` plus `scripts/`).
2. Attach each harness through every documented route and compare:
   `paa record run -- <harness> ...`, `paa thread new/run --harness <name>`, and
   `paa acp opencode` / `paa acp client`.
3. Give the harness one concrete task (write a marker file) and verify the artifact,
   not the exit code.

### Task C - autonomy

Capabilities: subagents, ambient reports, recovery.

1. `paa serve --port <free port>` in the background; poll `/health`, `/tasks/{id}`,
   and `paa ledger <id>` while work runs.
2. Submit a task and watch the daemon pick it up; open the TUI in a PTY to see what it
   reports, and whether reports are live or need manual refresh.
3. Spawn delegations: `paa pipeline run builtin.manager --allow builtin.manager
   --allow <worker> --goal '{"delegations": [...]}'` and read the ledger afterwards.
4. Interrupt work (`kill -9`, outer `timeout`), then run `paa recover` and `paa status`.
5. Run `paa improve` against a scratch repo to exercise the self-improvement cycle.

## 5. Driving each surface

```bash
# Agent loop (bounded runs; --yes auto-approves ASK, --mode plan is read-only)
paa agent --workspace "$ROOT/ws" --mode accept_edits --yes --max-steps 10 "<prompt>"

# Resuming a session (tests session memory and continuation)
paa agent --resume <session-id> --workspace "$ROOT/ws" ... "<follow-up>"

# Memory through the CLI
paa memory facts <entity>; paa memory search <text>; paa memory signals; paa memory drain

# Memory through the MCP server, as an external harness would (deterministic seeding)
paa mcp serve   # JSON-RPC over stdio: initialize, tools/list, tools/call

# Chat, deterministically and then with a real model
paa chat --plain --model echo
paa chat --plain

# Daemon + API (ambient reports are pull surfaces)
paa serve --port 18787 &
curl -s localhost:18787/health | jq .
curl -s localhost:18787/tasks/<id> | jq .

# TUI without tmux: a PTY via script, keys fed on a delay
( sleep 6; printf 'q'; sleep 2 ) | TERM=xterm-256color script -qec "paa tui" /dev/null

# Harness attach routes
paa record run -w "$ROOT/ws" --timeout-s 200 --no-attest -- <harness argv...>
paa thread new --harness codex --workspace "$ROOT/ws" "<task brief>"
paa thread run <thread-id> --record --timeout-s 200
paa acp opencode --prompt "<prompt>" --workspace "$ROOT/ws"

# Self-improvement on a scratch repo (never the operator's tree)
paa improve --repo "$ROOT/improve-repo" --gate "true" --insecure-fallback-signing
```

## 6. Capturing evidence

- `tee` every command into `evidence/task-x/NN-name.txt`. Include the exit code
  (`PIPESTATUS[0]`, not the pipeline's).
- Agent transcripts are not printed in full by the CLI; the session JSONL under
  `PAA_HOME/sessions/` has every tool call and result. It is the only way to audit what
  the agent did.
- The ledger (`paa ledger <id>`) is the record for tasks, pipelines and sub-runs.
- Record bundles keep the harness's real stdout/stderr - for example
  `observe-bundle.json` under `PAA_HOME/record/<run-id>/` - when the terminal shows only
  `error_exit`.
- For sandbox questions, ask the container directly:
  `docker run --rm --entrypoint sh paa/base_worker:v4.1 -c '...'`.

## 7. Classifying what you find

| Severity | Meaning |
|---|---|
| P0 | The capability cannot be exercised at all on the default setup |
| P1 | It works only after more than two commands, a manual workaround, or it silently gives a wrong result |
| P2 | UX friction: confusing output, misleading help, unreadable tables, slow feedback, docs that do not match |

Also record the **positives** - honest refusals, clear errors, live reports - because the
final report should say what to keep, not only what to fix.

## 8. Filing issues

- Search before filing: `gh issue list --state open --search "<keyword>"`. Fold into an
  existing issue instead of duplicating it.
- One issue per finding. Title: `[P<severity>] <one sentence>`. Labels from the repo's
  existing taxonomy (`bug`, `priority: high|medium|low`, `area: ...`, `ux`).
- Body: summary, repro (numbered commands), observed (verbatim output), expected,
  impact. State the environment (paa version, backend, harness versions).
- Make the filing rerunnable: a script with a progress file, so a network failure
  halfway does not duplicate the issues already created.

## 9. Pitfalls learned the hard way

- `pkill -f '<pattern>'` matches the shell running it. Kill by port or PID instead
  (`ss -ltnp | grep <port>`), or you will SIGTERM your own command.
- `head` on a binary dumps garbage into the transcript. Check with `file` first.
- Provider stalls are not crashes. A free model can hang for minutes; distinguish
  "paa is frozen" from "the provider is slow" by retrying a trivial prompt later.
  The missing timeout and feedback is a paa finding either way.
- A harness that runs is not a task that succeeded. Always verify the artifact.
- Harnesses write state into whatever `HOME` they see. If the sandbox drops `HOME`,
  they will write into your workspace and lose their credentials.
- The sandbox child `PATH` is deliberately minimal. Host-installed tools need absolute
  paths (or a binding that resolves them).
- Interactive TUIs without `tmux` need `script`; keys can be fed on a `sleep` pipeline.
- Credentials copied into a workspace for a test must be mode 600, removed in the same
  command, and verified gone afterwards.

## 10. Wrap-up checklist

- [ ] Stop the background daemon (kill by port PID) and confirm the port is free.
- [ ] Remove any copied credentials; verify with `find`.
- [ ] Verify every filed issue exists (`gh issue list`).
- [ ] Write the summary: capability matrix, issues with numbers, positives, limits,
      and anything that was not exercised (say "unproven", not "failed").
- [ ] Keep the evidence directory until the issues are resolved.
