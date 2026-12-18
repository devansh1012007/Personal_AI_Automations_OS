# Wave 7 complete: the evidence moat closed — observe, attest, record, evals, thread, ACP

## What this PR contains

Everything unpushed relative to `f5555b6` — SPEC 2 **Wave 7 closed, all six rows C7.1–C7.6**,
landing on top of the hardened W6/C7.1/C7.2 trees:

| Commit | What |
|---|---|
| `63c5a0e` | **C7.3 `paa record`** — the harness-neutral flight recorder: `paa-record/1` hash-chained NDJSON flight record (append-only, crash-safe, torn-tail reported), the sequential-writer handoff (core ↔ proxy under flock, tail digest verified, one chain), the MCP policy proxy over the shared framing kit (journal → policy → containment; unattended ask = recorded `denied_unattended`), `paa record run\|proxy\|verify`, and two additive validated attest-builder params (`extra_evidence`, `observed_command_rows`) closing the C7.2 command-row finding |
| `287a751` | **merge** of the hardened `origin/main` (105 conflicts; nine files by hand; 24 drifted citations re-anchored) |
| `d004138` | **A1 — the repo-config gate**: host-side git tools refuse config keys that name programs (`core.fsmonitor`, `filter.*.clean/smudge/process`, `diff.external`) before any status/stage/commit runs |
| `8710623` | **the skip sweep** — `scripts/test-env.sh` brings up Redis + PostgreSQL 16 (pg_trgm compiled, pgvector) + two distinct S3 implementations (SeaweedFS + Garage) without root; three real findings fixed (the recorder vs the hardened signed blob index, the P003 corrupt-row contract drift, the torch-load daemon-drain race) |
| `0662027` | **H-1 — the host-git integrity gate**, deny table over the repository's own config (Wave 7-F) |
| `a230b30` | **C7.4 — the cross-harness eval harness**: `src/paa/evals/` (five repository tasks with two designed discriminators, an adapter registry, the matrix runner inside the evidence boundary, four deterministic scoring checks — tests-pass, bundle-verifies, diff-matches-intent, no-forbidden-effects), `paa eval run\|tasks`; the matrix journals `PIPELINE_RUN_COMPLETED` on its own lineage (no new EventType — the ADR-0046 pricing rule); 62 tests |
| `eea1b4f` | **C7.5 — `paa thread`, the local-first control plane**: `src/paa/thread/` (durable ThreadRecord, content-addressed HandoffPacket — mandate + gathered memory + ledger tail + git summary, the harness registry), four new ledger event types (`THREAD_CREATED`, `THREAD_SEGMENT_STARTED` carrying `packet_sha256`, `THREAD_SEGMENT_ENDED`, `THREAD_HARNESS_SWAPPED`), `paa thread new\|run\|swap\|show\|list`; the swap acceptance: start on fake-alpha, swap to fake-beta mid-task — same thread and mandate, the second packet carries the first segment's effects, the packet-hash chain and the ledger unbroken; 99 tests |
| `e4290c4` | **C7.6 — ACP v1** (ADR-0053): the server (`paa acp serve`, stdio — the editor spawns PAA, prompts drive the chat service, cancel wired to the loop's real cancellation) + the mediated client (`paa acp client --`, an external ACP agent behind a `SandboxSession` with its permission asks decided by PAA's deterministic tool policy) on the shared duplex framing kit — one framing codebase, three fronts (MCP server, MCP client, ACP); 90 tests incl. streaming and cancel acceptances over real subprocess pipes |
| `a0d666f` `2e8fa7e` `fa626aa` | **the wave-7f integration merges** (evals → thread → acp; the `cli/main.py` registration union resolved by hand) |
| `d366655` | **42 `cli/main.py` docs citations re-anchored** after the union's line shifts (docs-reference lock green) |
| `6d7c26b` | board: the Wave 7 close gate numbers |

## Gates (all green)

- **Full suite with every environment gate open: 5,242 collected = 5,237 passed / 4 skipped / 1 xfailed / 0 failures, exit 0** (2026-11-25, tree at the close). The 4 skips are the same either-or gates as the skip-sweep run — they must skip precisely because the thing they test for is installed.
- **All six Wave 7 done-whens demonstrated live through the real CLI** — demo artifacts delivered: `paa-observe-demo-bundle.json`, `paa-attest-demo-bundle/`, `paa-record-demo/`, `paa-eval-demo/` (recorded-fake 5/5 mediated, scripted-direct 2/5 tripping all three designed discriminators), `paa-thread-demo/` (the mid-thread harness swap, chain integrity ok), `paa-acp-demo/` (streaming + a cancel that stops the stream in 2 ms and keeps the session usable).
- `mypy src/paa` — 221 files, 0 issues (evals/thread/acp add 24 over the C7.3 close)
- `ruff check src tests` — clean
- Conventions incl. the docs-reference lock — 34 passed (after the 42-citation re-anchor)

## How to push from your machine (sandbox has no GitHub credentials)

```bash
# from the repo root, with the bundle beside it:
git fetch ../paa-wave7-complete.bundle wave-7f:z-wave7
git push origin z-wave7:main        # fast-forward from f5555b6
```

or apply the combined diff:

```bash
git apply --stat paa-wave7-complete.patch   # 196 files, +17,585 / −510
git apply paa-wave7-complete.patch
```

or `git am paa-format-patch-series-w7c/*.patch` (31 patches; the four merges
are unions of already-listed commits, so the sequential am reaches the same
tree without them).

## Reviewer notes

- Wave 7 status after this PR: **closed** — C7.1 ✅ C7.2 ✅ C7.3 ✅ C7.4 ✅ C7.5 ✅ C7.6 ✅.
- The implementation reports are `docs/agent-ops/archive/20261109-next-spec/reports/w7-impl/W7-IMPL-01..07`
  (observe, attest, record, skip-sweep, evals, thread, acp); ADR-0053 records the ACP v1 scope.
- Honest ceilings, stated where they are enforced: the evals adapters and the thread harness
  bindings are scripted fakes (the registry is the plug-in point for real harnesses when keys
  exist); the ACP wire surface is the repo's own minimal subset pending validation against the
  live agentclientprotocol.com spec (no web access in this sandbox — recorded in ADR-0053);
  thread workspace handling is v1 (caller-provided path).
- Next movable item per the spec's own sequencing: P3 (the RPC host/protocol run) — `paa-pipeline/1`
  freezing waits for it.
