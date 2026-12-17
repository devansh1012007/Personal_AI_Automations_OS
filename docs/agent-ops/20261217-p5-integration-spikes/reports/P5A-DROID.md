# P5-A — Factory droid CLI as a harness: the coverage report (2026-12-17, time-boxed)

**Version-pinned test:** droid CLI **1.36.0**, linux/x64, installed from
`https://app.factory.ai/cli` — the installer script was DOWNLOADED AND
INSPECTED, never piped to a shell (the repo's own supply-chain rule, and the
plan's explicit P5-A instruction). Installer findings: fail-closed
SHA256-verified download (no checksum tool → installs nothing), version-pinned
release URL, stages the binary on the destination filesystem with
rename-preserves-running-execs, lands exactly one file
(`~/.local/bin/droid`), and does NOT edit shell profiles itself — it prints
the PATH line. Supply-chain posture: good.

## The capability matrix (T1/T2 per capability, live evidence)

| Capability | Tier | Evidence (live, this sandbox) |
|---|---|---|
| Wrap under a SandboxSession (`paa record run -- droid exec …`) | **T1, proven** | the run completed under the subprocess backend with the honest 11-item summary: harness "(unregistered command; version unclaimed)", sandbox subprocess (PROCESS, advisory containment), "mediated none (unmediated run)", changes detected dirty (1 status line — `.factory/` session dir written OUTSIDE any proxy, visible T1-only), error_exit exit 1 2469 ms |
| droid's auth posture | **named, live** | unwrapped `droid exec "say ok"` → "Authentication failed. Please log in using /login or set a valid FACTORY_API_KEY environment variable." — the BYOK door is the env key; the operator gate for everything below |
| ACP handshake (`paa acp client -- droid acp`) | **protocol proven to the auth gate** | `droid acp` boots the ACP server over stdio; PAA's acp client completes the framing handshake and surfaces droid's refusal verbatim: "acp client failed: Authentication required" — the T2 upgrade path is THIS door, not the wrap |
| Tool calls through the MCP policy proxy (T2) | **NOT proven live** | wiring exists on both sides (droid's settings carry MCP servers — its `--require-folder-trust` help lists "hooks, MCP servers, skills, droids, AGENTS.md and REVIEW.md" as per-folder config it gates; PAA ships `paa record proxy`), but verifying a mediated call needs an authenticated session — the spike's time box ended at the named auth refusal |
| Local FS writes outside any mediation | **T1-visible only** | `.factory/` created unmediated in the workspace during the wrap run — exactly the surface the observe bundle (T1) catches and mediation would not |
| Cancellation / double supervision | **partial** | the wrap run showed the recorder's process-group reaping (session_root_died reaping warnings); a live cancel drill needs an authed session. droid's own help: "--no-telemetry/--no-cloud-sync … A droid the agent starts from its own shell is its own run and is not covered" — droid documents its own supervision boundary honestly |
| AGENTS.md interplay | **documented** | droid's folder-trust model names AGENTS.md among per-folder config; this repo's own AGENTS.md would be fed to droid on a recorded run here — compatible (both are agent instruction files), noted for the operator |
| BYOK / local models | **partial** | FACTORY_API_KEY is the named env door; whether local models work (and which vendors) is a vendor-docs question the sandbox could not answer without auth |

## Deliverables landed

- The harness adapter: **DROID registered in the evals registry**
  (`src/paa/evals/harnesses.py`) — `mediation="observed"`, `evidence_tier="T1"`,
  `version_range=">=1.36.0,<2.0.0"`, env allowlist `FACTORY_API_KEY` +
  the repo seam `PAA_EVAL_HARNESS_BIN`, known_bypasses carrying the T1 status
  and both T2 upgrade doors by name.
- The launcher: `evals/harnesses/droid.py` (the claude-code launcher's shape:
  binary resolution, run markers, version gate, exec hand-off, signal
  forwarding) — pinned offline by `tests/evals/test_droid_adapter.py` (8
  tests, a deterministic stub binary through the PAA_EVAL_HARNESS_BIN seam).

## Kill criteria check

Not triggered: T1 evidence was obtained without breaking droid's own
behavior, and more than T1 is PLAUSIBLE (the ACP handshake proved the
protocol) but operator-gated on auth. The honest register: the adapter is
T1 today; the T2 claim waits for one authenticated run — the exact
boundary the plan's kill criteria describes, published rather than fuzzed.

## The operator's one-command continuation (when a FACTORY_API_KEY exists)

1. `FACTORY_API_KEY=… paa record run -- droid exec "<task>"` — the wrap with
   a working agent;
2. `paa acp client -- droid acp --cwd <ws> --prompt "<turn>"` — the mediated
   T2 door;
3. wire droid's settings `mcpServers` at `paa record proxy` — the MCP
   mediation door.
Each lifts a specific row of the matrix above; nothing else changes.
