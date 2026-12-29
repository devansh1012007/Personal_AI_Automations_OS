# Deployment and runtime

PAA has two deployment topologies documented and implemented:

1. **Laptop/default** — SQLite WAL + embedded fallbacks (Qdrant embedded,
   Kuzu/SQLite CTE, SQLite queue, local CAS). Idles at ~0MB RAM. No Docker
   required (`README.md:82`).
2. **Docker/server** — Postgres + Qdrant + Redis + S3 via compose; only the
   ingestion API on `127.0.0.1:8787` publishes a port (`docs/deployment/docker.md`,
   `AGENTS.md:132`).

## Docker deployment (verified against docs/deployment/docker.md)

```
cp .env.example .env && docker compose up -d --build
```

- Postgres, Redis, Qdrant and the object store publish **no host ports**.
- gVisor opt-in, Linux-only:
  `docker compose -f docker-compose.yml -f docker-compose.gvisor.yml up -d`.
- Runtime reports `NAMESPACE` instead of `VM` when `runsc` isn't registered
  (`AGENTS.md:135`).

The Docker topology is **built** but, per the README build-status table, the
live-server run still needs a pass (parity + backend verification pending).

## Runtime startup

Programmatic: `Runtime.build()` (`src/paa/runtime.py:1465`):
1. `Settings()` → `ensure_directories()` creates all state dirs
   (`config.py:1777`).
2. `Database` connects + applies `schema_sqlite.sql`.
3. `LedgerStore(db)`.
4. Model router built (or a `model_adapter` injected); `RouterModelAdapter`
   wraps it.
5. Optional backends: `_try_vector`, `_try_graph`, `_try_queue` — degrade, never
9. The coding specialist's tool_calls executor is bound once the runtime
   exists (`runtime.py:1734`).
10. `boot_recovery()` runs `RecoveryEngine.boot_sweep()` before accepting work
   raise (`runtime.py:1653-1678`).
6. `_build_agents()` constructs planner, policy, worker, critic, context
   builders, router (`runtime.py:1997`).
7. `_acquire_sandbox()` — 40s bounded probe, falls back to subprocess (`runtime.py:2080`).
8. `ChiefOrchestrator` assembled with all collaborators (`runtime.py:1602`).
9. `boot_recovery()` runs `RecoveryEngine.boot_sweep()` before accepting work
   (`runtime.py:1465`).

CLI one-shot commands build a `Runtime`, do one thing, print, and close
(`cli/main.py:133`). `paa serve` builds one `Runtime`, starts the `Daemon` and
FastAPI app over it (`cli/main.py:803`).

## Daemon loops

`Daemon(runtime)` (`src/paa/daemon.py:79`):
- Boot recovery first, before any new work is accepted (`src/paa/daemon.py:127`).
- Dispatch loop (0.5s): claims `StreamName.ORCHESTRATOR_CORE` messages, runs via
  `runtime.run(cid)`, `ack`/`nack` (`src/paa/daemon.py:237`).
`Daemon(runtime)` (`src/paa/daemon.py:73`):
- Boot recovery first, before any new work is accepted (`src/paa/daemon.py:108`).
- Dispatch loop (0.5s): claims `StreamName.ORCHESTRATOR_CORE` messages, runs the
  batch's lineages concurrently via `runtime.run(cid)`, `ack`/`nack`
  (`src/paa/daemon.py:203`).
- Ingestion loop (1.0s): `MemoryCreator.run_batch(limit=25)` drains signals
  into hot serving (`src/paa/daemon.py:929`). After each batch it also drains
  the pending-embedding backlog (`src/paa/daemon.py:953`).
- Maintenance loop (6h): `MemoryCurator.run_maintenance` — decay, prune-edges,
  consolidate, orphans, reconcile-vectors, analyze (`src/paa/daemon.py:293`,
  `src/paa/memory/curator.py:176`). This is the **runbook home** for the
  curator: first-tick preview, snapshot, and rollback live here (see
  *Memory curation* below); `docs/modules/daemon.md` and
  `docs/modules/memory.md` link to it.
- Supervised: one loop crashing doesn't stop others (`src/paa/daemon.py:149`).
- Cooperative shutdown via `asyncio.Event` (`src/paa/daemon.py:123`).

## Memory curation (authoritative runbook)

The daemon maintenance loop runs the full curator
(`src/paa/daemon.py:315`, `src/paa/memory/curator.py:176`), not a bare decay
sweep. It fires once per `maintenance_interval` (6h default): the loop sleeps
one interval first, so the first tick runs ~6h after boot
(`src/paa/daemon.py:321`).

**First tick is a dry-run preview; the second deletes.** The first tick runs
with `dry_run=True` — counts are logged, nothing is deleted — and only a
clean, complete, error-free preview consumes the flag so the *next* tick
actually deletes (`src/paa/daemon.py:822`,
`src/paa/daemon.py:670`). Watch `daemon.curation_started` and
`daemon.curation_completed(dry_run=True)` for the would-delete counts
(`src/paa/daemon.py:660`, `src/paa/daemon.py:687`). A budget stop or a
phase error keeps the daemon in preview (the safe direction) and logs
`daemon.curation_preview_incomplete` loudly — that is not a stuck daemon,
it is the liveness trap firing because one phase is erroring; fix the phase
rather than disabling preview (`src/paa/daemon.py:678`).

**Snapshot before the first deleting tick.** The daemon wires the decay-eviction
archive writer (`_archive_writer`, `src/paa/daemon.py:623`): evicted facts are
compressed to one-line `memory_eviction` signals in the cold lake *before*
deletion (the retention wave's F-2 fix), degrading to no summary only when the
lake itself is unavailable (`daemon.archive_writer_unavailable`). A snapshot
before the second (deleting) tick is still cheap insurance — copy `PAA_HOME`
(`state/paa.db` plus `cold_lake/`), or a Postgres dump plus the S3 bucket
snapshot on the Docker topology. There is a real window to do this — the first
preview tick plus ~6h of cadence — but only if you know to look.

**Restore is cold-lake replay, not code revert.** Reverting the curator code
changes future behaviour; it does not bring deleted facts back. To restore a
deleted fact, re-run the creator over its persisted signal: facts carry
`source_signal_id` into `cold_lake_signals` (`src/paa/memory/facts.py:852`),
and `MemoryCreator.run_batch` claims `unprocessed` signals
(`src/paa/memory/creator.py:1442`). The operator steps are: set the affected
signal(s) back to `unprocessed`, then `paa memory drain` (or
`POST /memory/drain`, `src/paa/api/app.py:280`). The creator is
deterministic and replay-stable (`src/paa/memory/creator.py:196`), so the
fact is recreated from the same payload; contradiction and quarantine rules
still apply on replay. Code revert restores neither the facts nor the
retention clocks — `use_count`/`last_queried_at` reset on replay.

**Backlog watch (no throttle dial).** `drain_pending_embeddings` moves one
batch of 100 per call (`src/paa/memory/creator.py:1875`) and the daemon
drain-calls back-to-back while signals keep arriving
(`src/paa/daemon.py:953`), so a large backlog drains at embedder speed with
no rate dial — observe `memory.embedding_drain` `pending_count`
(`src/paa/memory/creator.py:1656`) for backlog size and batch/indexed
progress. If ingestion starves under a backlog, the backlog size and the
embedder speed bound the drain time; there is currently no sleep/backoff
knob to turn.

## Process model

- Single process, single user, single machine.
- Asyncio throughout (`asyncio_mode = "auto"` in pytest; `async def` everywhere
  in the runtime).
- No thread pool for CPU-bound work; sandbox subprocesses are awaited via
  `asyncio.create_subprocess_exec`-style patterns.
- The model router semaphore (`max_concurrent_streams=2`) bounds concurrent
  model memory (`models/router.py:227`).

## State location

All state under `PAA_HOME` (default `~/.paa`, outside the repo):
- `state/paa.db` — SQLite (ledger + hot serving + queue + marketplace + improvement)
- `state/qdrant` — embedded Qdrant
- `state/graph` — Kuzu/SQLite graph
- `cold_lake/` — CAS blobs
- `vault/` — markdown world-model documents
- `workspaces/` — sandbox workspaces
- `sessions/` — coder agent JSONL transcripts

## Health / observability

- `paa doctor` reports live backends and sandbox isolation level
  (`cli/main.py:354`).
- `GET /health` returns backend type names and open task count
  (`api/app.py:77`).
- `src/paa/observability/` (logging, metrics, tracing, runs) is wired into
  the runtime's run door (`runtime.py:1594` builds the tracer), queryable with
  `paa runs list/show`, and tested —
  the SPAN-to-EVENT correspondence asserted against the ledger's own rows,
  runtime telemetry persistence, and the OTLP egress bridge over a real wire
  (extra-gated on `paa[otel]`).

## The live-server pass (the operator-run confirmation)

CI's `gate (all)` proves the tests pass against live postgres, seaweedfs and
rustfs. It cannot prove the deployment: that the compose stack as the
operator configured it boots the runtime, the runtime binds the server
backends rather than the laptop's embedded fallbacks, the ingestion API
answers on the host's loopback, and real work flows through the daemon over
the live substrate. That confirmation is `scripts/live_server_pass.py`,
run on the Docker host after `docker compose up -d --build`:

```bash
.venv/bin/python scripts/live_server_pass.py            # the model-free pass
.venv/bin/python scripts/live_server_pass.py --with-task "summarise the notes"
```

The checks, each named in the report with its evidence: compose-up (every
service up/healthy), health (`GET /health` answers `ok`), backends (the
live substrate is `PostgresDatabase`/`RedisMessageQueue`/`QdrantVectorStore`
— not the laptop fallbacks), daemon-loop (one well-formed signal reaches a
terminal sync_status through the daemon's own 1.0s ingestion loop, not a
forced drain — the one thing no API door can prove on its own), memory-read
(the drained signal's fact is readable through `/memory/facts`), and sandbox
(`paa doctor` inside the container reports the container sandbox backend, so
a silent degradation to subprocess isolation cannot look healthy). The
`--with-task` door adds a real task driven to `COMMITTED` — opt-in because
it needs the operator's model provider, and a deployment without one is a
legitimate configuration.

A check that cannot run refuses (exit 1, named); the pass never passes
silently. `--no-compose` restricts to the API surface;
`--no-sandbox` documents a deliberate subprocess-isolation deployment.
The harness itself is tested against fakes
(`tests/deployment/test_live_server_pass.py`) — the deployment is the
operator's to prove, on the host only the operator has.

## Gaps / unverified

- Docker live-server pass: the harness ships
  (`scripts/live_server_pass.py`, above); the operator's pass run on a real
  Docker host is the remaining step (README build-status table).
- No CI config, Makefile, or pre-commit hook (`AGENTS.md:28`).
- No systemd unit, no Kubernetes manifests.
- `PAA_ALLOW_NON_LOOPBACK=1` is the only escape hatch for the loopback API; no
  production-grade TLS/auth story exists (single-user by design).

## Related documents

- [`docs/deployment/docker.md](../deployment/docker.md) — Docker deployment details.
- [`operations/configuration-and-environment.md`](configuration-and-environment.md) — all `PAA_*` settings.
- [`architecture/overview.md`](../architecture/overview.md) — degradation philosophy.
- [`runtime/background-jobs-and-events.md`](../runtime/background-jobs-and-events.md) — daemon loops.
