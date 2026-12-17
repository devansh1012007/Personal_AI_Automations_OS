# SUMMARY — run 20261217-p5-integration-spikes (Phase 5)

**Merged as PR #32** (`2f35022d`) together with the P3-runnable run.

## 5A — Factory droid CLI (version-pinned: 1.36.0)

- The installer downloaded and INSPECTED, never piped to a shell (SHA-verified, fail-closed, one file landed, no profile edits).
- The wrap proven live T1: `paa record run -- droid exec` under a SandboxSession, the honest 11-item summary, advisory containment named, `.factory/` written unmediated (T1-visible only).
- The ACP handshake proven to droid's named auth refusal: `paa acp client -- droid acp`.
- The T1/T2 capability matrix with live evidence per row; kill criteria not triggered.
- The deliverable the plan names: **the DROID adapter** (observed/T1, `>=1.36.0,<2.0.0`, `FACTORY_API_KEY` allowlist, bypasses named) + the launcher + 8 stub tests.
- Operator continuation: one FACTORY_API_KEY-authenticated run lifts the specific matrix rows (the wrap with a working agent; the acp client's mediated turn; the MCP wiring).

## 5B — HumanLayer CodeLayer

- The launch-path map from the public sources (riptide daemon + per-agent mirror plugins + oRPC/Hono API).
- The three wrappers evaluated with coverage tiers; the approval-coexistence question stated precisely (a user approval cannot override a PAA hard limit by construction; double prompts need a live session).
- A negative-result deliverable by the plan's own kill criteria: no live session was possible in this sandbox; nothing fuzzed.

Exit: two integration guides (the reports) + one registered adapter — the plan's "or two documented non-integrations" bar is met, with the droid row being a positive-but-T1 integration and the CodeLayer row an honest non-integration-yet.
