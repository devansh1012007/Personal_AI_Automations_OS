# PAA Documentation Index

PAA — Personal Autonomous Cognitive Operating System Runtime. A local-first,
event-sourced substrate for running autonomous agents on personal hardware.

> **Status of this documentation:** It describes the implementation as it exists
> in `src/paa/`. Every implementation claim carries a repository-relative source
> reference (file and, where practical, line). Behaviours marked *inferred* or
> *unresolved* are not verified against the code — treat them as questions, not
> facts. The application source code and behaviour were **not** modified while
> producing these documents.

## A. Repository overview

PAA is a Python (≥3.11) application with `src`-layout under `src/paa/`. Its
spine is an **append-only, hash-chained event ledger** (SQLite WAL by default)
that is the only source of truth; every other substrate (queues, caches, vector
and graph indexes, the filesystem) is a derived view rebuilt by replay.

Major subsystems:

| Subsystem | Home | What it owns |
|---|---|---|
| Ledger | `src/paa/ledger/` | Event envelope, append-only store, deterministic replay, crash recovery |
| Runtime / composition root | `src/paa/runtime.py` | Wires DB, ledger, storage, model router, agents, orchestrator |
| Orchestrator | `src/paa/agents/orchestrator.py` | Task lifecycle: submit → hydrate → plan → policy → execute → commit |
| Agents (base) | `src/paa/agents/base.py` | `Agent`, `AgentContext`, `AgentMessage`, `AgentResult`, delegation |
| Reasoning agents | `src/paa/agents/reasoning.py` | Strategic planner, critic reviewer, task router, worker cell |
| Policy gate | `src/paa/agents/policy.py` | Deterministic risk gating (no model consulted) |
| Context engine | `src/paa/context/`, `src/paa/memory/` | Bounded context gatherer, memory domains, decay, creator/curator |
| Storage | `src/paa/storage/` | Relational, cold lake, vector, graph, queue (all pluggable, degrading) |
| Model layer | `src/paa/models/` | Provider registry, escalation router, structured output |
| Sandbox | `src/paa/sandbox/` | Pluggable containment backends (subprocess, WSL, Docker, dryrun) |
| Validation | `src/paa/validation/` | AST scan, patch dry-run, schema, drift, pytest |
| Coder agent | `src/paa/coder/` | Tool-use loop over the runtime (permissions, hooks, sessions) |
| Skills | `src/paa/skills/` | Unified Skill Adapter, contracts, secrets broker, adapters |
| Marketplace | `src/paa/marketplace/` | Signed packages, five-gate installer, registry clients |
| Observability | `src/paa/observability/` | Logging, metrics, tracing, execution runs |
| Daemon | `src/paa/daemon.py` | Dispatch, ingestion, maintenance loops |
| CLI | `src/paa/cli/main.py` | `paa init/version/submit/run/status/ledger/rollback/gate/recover/doctor/serve/mode/tui/review/verify/agent/observe/improve/runs/memory/chat/mcp/pipeline/attest/record/eval/thread/acp/skills/profile` |
| API | `src/paa/api/` | FastAPI ingestion edge (loopback only, port 8787) |
| TUI | `src/paa/tui/` | Interactive dashboard |

Primary entry points:

* `paa submit "goal"` — submit and run one task to completion (`cli/main.py:244`)
* `paa serve` — FastAPI API + background daemon (`cli/main.py:1258`)
* `paa doctor` — report live backends/sandbox plus the chat model, MCP token env and TUI extra (`cli/main.py:873`)
* `paa recover` — post-crash boot sweep (`cli/main.py:855`)
* `paa ledger <id>` — walk a task's event chain (`cli/main.py:454`)
* `paa runs list` / `paa runs show <trace-id>` — inspect execution telemetry and detailed run records (`src/paa/cli/main.py:1524-1617`)
* `paa memory <subcommand>` — facts/search/signals/drain/world-model (`cli/main.py:1622`)
* `paa observe -- <cmd>` — run any CLI under observation, leave the T1 evidence bundle (`src/paa/cli/observe.py:136`)
* `paa record run -- <cmd>` — the flight recorder: the harness under the evidence boundary, tool calls through the MCP policy proxy, the attested bundle at close (`src/paa/cli/record.py:83`)
* `paa record verify <run-dir>` — the flight record's own chain: schema, sequence, every link (`src/paa/cli/record.py:534`)
* `paa attest build` / `paa verify` — the attested change bundle and its offline verifier (H3.1): mandate, diff, commands, tests, approvals, hash chain, Ed25519 signature (`src/paa/cli/attest.py:124`)
* `paa chat` — the chat surface: TUI, or `--plain` (`src/paa/cli/chat.py:334`)
* `paa mcp serve` — the stdio MCP server (`src/paa/cli/mcp.py:152`)
* `paa agent "prompt"` — tool-using coder loop (`src/paa/cli/coder.py:113`)

The composition root is `Runtime.build()` (`src/paa/runtime.py:1465`).

## B. Start here

- [user_guide.md](user_guide.md) — the beginner path: install, first run, the five
  commands that matter, modes, memory, inspecting work, safety rails, evidence,
  troubleshooting.
- [Architecture overview](architecture/overview.md) — design patterns, the ledger-is-truth invariant, degradation philosophy.
- [Repository map](architecture/repository-map.md) — directory tree, module ownership, entry points.
- [Component interactions](architecture/component-interactions.md) — how major subsystems connect and depend on one another.
- [Configuration and environment](operations/configuration-and-environment.md) — every `PAA_*` setting, defaults, precedence, consumers.
- [Developer setup and workflow](development/developer-workflow.md) — install, lint/typecheck/test commands.
- [Execution flows](flows) — traced workflows: submit-and-run, human gate, crash recovery.

## C. Documentation map (by area)

Architecture
- [architecture/overview.md](architecture/overview.md)
- [architecture/repository-map.md](architecture/repository-map.md)
- [architecture/component-interactions.md](architecture/component-interactions.md)

Backend (agents, orchestration, policy, validation)
- [backend/overview.md](backend/overview.md)
- [backend/modules-and-services.md](backend/modules-and-services.md)
- [backend/request-lifecycle.md](backend/request-lifecycle.md)

Module-specific deep dives
- [modules/ledger.md](modules/ledger.md)
- [modules/agents.md](modules/agents.md)
- [modules/context.md](modules/context.md)
- [modules/memory.md](modules/memory.md) — VectorEmbeddingSink wired with drain of the pending-embedding backlog, touch-on-recall retention (`last_queried_at`/`use_count`), `MemoryCurator` scheduled in the daemon, extractor drop counters, explicit-only `prune_confidence_floor` / deprecated `decay_lambda`; end-to-end (restart + paraphrase recall) proof in `tests/memory/test_e2e_remember_recall.py`. Run summary in [SUMMARY.md](agent-ops/archive/20261106-memory-remembering-agent/SUMMARY.md); operator runbook *Memory curation* in [deployment-and-runtime](operations/deployment-and-runtime.md).
- [modules/models.md](modules/models.md)
- [modules/sandbox.md](modules/sandbox.md)
- [modules/validation.md](modules/validation.md)
- [modules/coder.md](modules/coder.md)
- [modules/improve.md](modules/improve.md)
- [modules/skills.md](modules/skills.md)
- [modules/marketplace.md](modules/marketplace.md)
- [modules/storage.md](modules/storage.md)
- [modules/observability.md](modules/observability.md)
- [modules/daemon.md](modules/daemon.md)
- [modules/cli.md](modules/cli.md), [modules/chat.md](modules/chat.md) — `PAA_CHAT__TOOLS_ENABLED` read-only built-in catalogue and the separate `--workspace`/`--mode` coder work-tools door.
- [modules/console.md](modules/console.md)
- [modules/pipelines.md](modules/pipelines.md)
- [modules/effects.md](modules/effects.md) — the effect registry v1 (ADR-0054): effects as ledger rows on `PIPELINE_CALL_COMPLETED`, the reader-derived index, and `paa rollback` as new authorized work — compensation as data, irreversible effects reported, never "fixed".
- [modules/authoring.md](modules/authoring.md) — the pipeline authoring kit (P7): `paa pipeline new` writes the four files a new pipeline starts from — manifest, entrypoint, README, test skeleton — proven through the closed parser before success is reported, plus the two worked examples (`tdd-loop`, `tree-of-thought`) and the `paa-pipeline/1` compatibility matrix.
- [modules/eval.md](modules/eval.md) — the cross-harness eval harness (C7.4): *same tasks, N harnesses, machine-scored* — the task set as data, named registered adapters (mediated or observed), deterministic machine checks with no LLM judge, and the canonical `paa-eval-report/1` report.

Data and storage
- [data/data-models-and-relationships.md](data/data-models-and-relationships.md)
- [data/persistence-and-storage.md](data/persistence-and-storage.md)
- [data/data-lifecycle.md](data/data-lifecycle.md)

APIs and integrations
- [interfaces/api-reference.md](interfaces/api-reference.md)
- [interfaces/integrations-and-communication.md](interfaces/integrations-and-communication.md)
- [interfaces/mcp-server.md](interfaces/mcp-server.md) — `paa mcp serve`: spawn config, token auth, the six tools, scripted smoke.
- [interfaces/observe-bundle.md](interfaces/observe-bundle.md) — the T1 observation bundle format (`paa-observe-bundle/1`).
- [interfaces/record-format.md](interfaces/record-format.md) — the flight record format (`paa-record/1`): the hash-chained event journal, the MCP policy proxy, the three CLI doors.
- [interfaces/attested-bundle-spec.md](interfaces/attested-bundle-spec.md) — the attested change bundle format (`paa-attest-bundle/1`): sections, chain, signature, the five verification doors, the GitHub Action template.

Execution flows
- [flows/workflow-01-submit-and-run.md](flows/workflow-01-submit-and-run.md)
- [flows/workflow-02-human-gate.md](flows/workflow-02-human-gate.md)
- [flows/workflow-03-crash-recovery.md](flows/workflow-03-crash-recovery.md)

Security
- [security/security-model-and-trust-boundaries.md](security/security-model-and-trust-boundaries.md)

Operations
- [operations/configuration-and-environment.md](operations/configuration-and-environment.md)
- [operations/deployment-and-runtime.md](operations/deployment-and-runtime.md) — authoritative *Memory curation* runbook (full curator, first-tick preview, snapshot-before-delete, cold-lake replay restore).
- [runtime/background-jobs-and-events.md](runtime/background-jobs-and-events.md) — daemon loops and event wiring.

Glossary
- [glossary.md](glossary.md)

Testing and development
- [development/testing-and-quality.md](development/testing-and-quality.md)
- [development/developer-workflow.md](development/developer-workflow.md)

Review
- [reviews/documentation-audit.md](reviews/documentation-audit.md)

Existing (pre-existing) documents retained in `docs/`:
- [coder-agent.md](coder-agent.md) — the `paa agent` tool loop.
- [EXTENSIBILITY_PIPELINES.md](EXTENSIBILITY_PIPELINES.md) — pluggable agentic loops design.
- [ROADMAP.md](ROADMAP.md), [VISION.md](VISION.md).
- [deployment/docker.md](deployment/docker.md)
- [adr/README.md](adr/README.md) — ADR index (0001–0026, 0028–0047, 0050–0064; 0027 reserved, 0048–0049 unassigned); bodies on disk: 0008, 0010, 0015, 0019–0026, 0028–0047, 0050–0064.
- [memory-polish/plans/Plan1.md](memory-polish/plans/Plan1.md) — dated memory-polish proposal (in scope for the `path:line` lock).
- [MCP_AND_PLUGINS.md](MCP_AND_PLUGINS.md), [flexability-audit.md](plans-and-audits/flexability-audit.md) — dated proposals/audits (in scope for the `path:line` lock). The executed wave plans `w3-w5.md` and `w6-w7-w9.md` were archived 2026-12-18 to [plans/archive/](plans/archive/README.md) — executed plans are provenance, excluded from the lock, and excluded from `docs/plans` scope by the same rule. The #99 dedup removed the duplicates: the stale pre-Wave-5 `plans-and-audits/MCP_AND_PLUGINS.md` snapshot (a redirect note remains at [plans-and-audits/MCP_AND_PLUGINS.md](plans-and-audits/MCP_AND_PLUGINS.md)) and the `w6-w7-w9-legacy-copy.md` divergent snapshot, and renamed the folder from `plans and audits/` to drop the spaces.

Aspirational RFC proposals at `docs/` root (vision docs, not normative build specs; no ADR adopts them):
- [disciplined-system-for-computational-attention-allocation.md](disciplined-system-for-computational-attention-allocation.md) — attention-allocation vision; its scorer formula deviates from the live implementation per ADR-0012 (index-only; see [SUMMARY.md](agent-ops/archive/20261106-memory-remembering-agent/SUMMARY.md) §8, do not treat the doc's formula as normative). Renamed from `A Disciplined System for Computational Attention Allocation.md` to drop the spaces (#378).
- [core-architecture-specification-and-production-runtime-rfc.md](core-architecture-specification-and-production-runtime-rfc.md) — runtime RFC v4.0+v4.1 in one file; not fully integrated (21 specialists empty, markdown vault 11/13 missing; see [SUMMARY.md](agent-ops/archive/20261106-memory-remembering-agent/SUMMARY.md) §8, do not treat the doc as a normative spec). Renamed from `Core Architecture Specification and Production Runtime RFC.md` to drop the spaces (#378).

Agent-ops run 20261106-memory-remembering-agent (run trail, excluded from the `path:line` conventions lock):
- [SUMMARY.md](agent-ops/archive/20261106-memory-remembering-agent/SUMMARY.md) — run outcome (C01–C07 closed; §K install/launch not done at summary time).
- [01-work-ledger.md](agent-ops/archive/20261106-memory-remembering-agent/01-work-ledger.md) — per-wave dispositions; gates under `agent-ops/archive/20261106-memory-remembering-agent/gates/`.

## D. How to trace a feature

1. Find the entry point: a CLI command (`src/paa/cli/main.py`), an API route
   (`src/paa/api/app.py`), or `Runtime.submit`/`Runtime.run` (`src/paa/runtime.py`).
2. Follow the call into `ChiefOrchestrator` (`src/paa/agents/orchestrator.py`), which writes
   the ledger event *before* doing the work.
3. Identify which agent handles the phase (`context_builder`, `planner`, `policy`,
   `worker`, `critic`, `router`) and what it calls downstream (storage, model router,
   sandbox, validator).
4. Note what is persisted (ledger event, recovery mark, queue message) and what is
   derived (context packet, projection, indexes).
5. Follow errors: every `PaaError` subclass carries structured `details` written to the
   ledger; terminal events close a lineage (`core/types.py:495`).

When modifying a component, check its [module page](modules) for upstream callers and
downstream consumers, then update the corresponding flow trace and this index.

## E. Verification and known gaps

- Observability has unit and integration coverage in `tests/observability/` and runtime composition coverage in `tests/integration/test_runtime_build_wiring.py`; production run telemetry is persisted in the execution-run projection.
- `src/paa/agents/specialists/` ships the coding specialist (`coding.py`, ADR-0041), now passed to the orchestrator by `Runtime.build` (`src/paa/runtime.py:1695`) with its tool_calls bound to an executor over the runtime's own tool catalogue (issue #410).
- `docs/adr/README.md` indexes ADRs 0001–0026, 0028–0047 and 0050–0064 (0027 reserved, 0048–0049 unassigned) but only 0008, 0010, 0015, 0019–0026, 0028–0047 and 0050–0064 have bodies on disk ("Known-stale references" in AGENTS.md).
- `src/paa/agents/specialists/` ships the coding specialist (`coding.py`, ADR-0041), now passed to the orchestrator by `Runtime.build` (`src/paa/runtime.py:1648`).
- The skills layer imports cleanly but is not yet wired into the orchestrator's main
  task path (no built-in file-edit/bash/web skills). The marketplace and coder halves
  of this old gap have since been wired: `Runtime.build` feeds the orchestrator the
  specialist install registry's package-bound manifest rows and its trust boundary
  (`src/paa/runtime.py:1635`), and the coding specialist is passed to the orchestrator
  (`src/paa/runtime.py:1593`).
- Windows-host baseline for the 20261106-memory-remembering-agent run: `mypy` 3 pre-existing errors (`sandbox/subprocess_backend.py:1320`, win32) and 12 pre-existing pytest failures (see `00-mission.md` in the run folder; Linux CI gate is zero per AGENTS.md). Scoped gates for C01–C07 were green; the full `pytest tests/` suite was not run to completion in the final gate (see the run [SUMMARY.md](agent-ops/archive/20261106-memory-remembering-agent/SUMMARY.md) §5/§14).

The [documentation audit](reviews/documentation-audit.md) records coverage, unresolved
questions, and remaining gaps.

## F. The rendered site

This tree's markdown is the source of truth; the rendered view of it is one
command away — `python -m paa.docssite --out site/` writes the HTML site
(generated, git-ignored, never a second copy of any content), and
`python -m paa.docssite --check` runs the render gates: defects,
determinism, citation links, and the no-prose boundary that keeps the site
layer a layout view only (`src/paa/docssite/render_gate.py`).
