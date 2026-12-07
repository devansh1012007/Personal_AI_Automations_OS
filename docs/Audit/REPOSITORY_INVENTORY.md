# PAA Repository Inventory (measured on current checkout)

- Total tracked files (non-.git): 1186
- First-party source files (src/**.py): 255 files, 111,338 LOC
- Test/eval files (tests/**, evals/**): 309 files, 111,837 LOC
- Documentation (*.md): 559 files, 98,113 LOC
- Test-to-source LOC ratio: 1.00:1

## LOC by language

| Language | Files | LOC |
|---|---|---|
| Python | 577 | 227,270 |
| Markdown | 559 | 98,113 |
| Shell | 3 | 1,653 |
| SQL | 3 | 1,301 |
| YAML | 3 | 1,130 |
| Other | 28 | 608 |
| Dockerfile | 3 | 454 |
| TOML | 3 | 343 |
| JSON | 7 | 158 |

## src module LOC

| Module | Files | LOC |
|---|---|---|
| src/paa/storage | 32 | 15,373 |
| src/paa/pipelines | 15 | 11,578 |
| src/paa/coder | 17 | 7,865 |
| src/paa/tui | 18 | 7,016 |
| src/paa/cli | 15 | 6,206 |
| src/paa/memory | 10 | 5,873 |
| src/paa/sandbox | 9 | 5,540 |
| src/paa/models | 11 | 4,297 |
| src/paa/skills | 11 | 4,098 |
| src/paa/validation | 7 | 3,541 |
| src/paa/ledger | 6 | 3,515 |
| src/paa/chat | 6 | 3,423 |
| src/paa/agents | 9 | 3,009 |
| src/paa/context | 6 | 2,590 |
| src/paa/improve | 6 | 2,161 |
| src/paa/mcp | 4 | 2,106 |
| src/paa/recorder | 5 | 2,035 |
| src/paa/observability | 5 | 1,875 |
| src/paa/attest | 4 | 1,821 |
| src/paa/marketplace | 5 | 1,762 |
| src/paa/thread | 10 | 1,745 |
| src/paa/docssite | 6 | 1,729 |
| src/paa/acp | 5 | 1,596 |
| src/paa/evals | 5 | 1,457 |
| src/paa/core | 4 | 1,437 |
| src/paa/observe | 4 | 1,356 |
| src/paa/effects | 5 | 1,166 |
| src/paa/config.py | 1 | 1,029 |
| src/paa/runtime.py | 1 | 977 |
| src/paa/improvement | 5 | 969 |
| src/paa/docsgraph.py | 1 | 633 |
| src/paa/api | 3 | 583 |
| src/paa/daemon.py | 1 | 483 |
| src/paa_pipeline/client.py | 1 | 438 |
| src/paa_pipeline/__init__.py | 1 | 44 |
| src/paa/__init__.py | 1 | 12 |

## Test coverage distribution (tests/<area> LOC vs src/paa/<area> LOC)

| Area | src LOC | tests LOC | Ratio |
|---|---|---|---|
| __init__.py | 12 | 0 | 0.00 |
| acp | 1,596 | 2,174 | 1.36 |
| agents | 3,009 | 5,178 | 1.72 |
| api | 583 | 1,237 | 2.12 |
| attest | 1,821 | 1,775 | 0.97 |
| chat | 3,423 | 2,639 | 0.77 |
| cli | 6,206 | 4,820 | 0.78 |
| client.py | 0 | 0 | 0.00 |
| coder | 7,865 | 8,901 | 1.13 |
| config.py | 1,029 | 0 | 0.00 |
| context | 2,590 | 3,882 | 1.50 |
| core | 1,437 | 88 | 0.06 |
| daemon.py | 483 | 0 | 0.00 |
| docsgraph.py | 633 | 0 | 0.00 |
| docssite | 1,729 | 922 | 0.53 |
| effects | 1,166 | 1,084 | 0.93 |
| evals | 1,457 | 1,085 | 0.74 |
| improve | 2,161 | 1,492 | 0.69 |
| improvement | 969 | 733 | 0.76 |
| ledger | 3,515 | 3,660 | 1.04 |
| marketplace | 1,762 | 1,185 | 0.67 |
| mcp | 2,106 | 0 | 0.00 |
| memory | 5,873 | 7,154 | 1.22 |
| models | 4,297 | 4,684 | 1.09 |
| observability | 1,875 | 4,444 | 2.37 |
| observe | 1,356 | 1,141 | 0.84 |
| pipelines | 11,578 | 8,450 | 0.73 |
| recorder | 2,035 | 1,167 | 0.57 |
| runtime.py | 977 | 0 | 0.00 |
| sandbox | 5,540 | 4,401 | 0.79 |
| skills | 4,098 | 2,810 | 0.69 |
| storage | 15,373 | 17,092 | 1.11 |
| thread | 1,745 | 1,672 | 0.96 |
| tui | 7,016 | 3,348 | 0.48 |
| validation | 3,541 | 2,953 | 0.83 |

src areas with ZERO tests dir mapping: ['__init__.py', 'client.py', 'config.py', 'daemon.py', 'docsgraph.py', 'mcp', 'runtime.py']

test dirs without matching src area (may cover cross-cutting behavior): ['adversarial', 'conventions', 'daemon', 'deployment', 'harnesses', 'integration', 'mcp_server', 'runtime', 'tasks']

## Largest source files (top 25)

| File | LOC |
|---|---|
| src/paa/pipelines/conformance.py | 2,691 |
| src/paa/storage/relational/migrations.py | 2,380 |
| src/paa/memory/creator.py | 2,114 |
| src/paa/pipelines/packages.py | 1,654 |
| src/paa/sandbox/docker_backend.py | 1,633 |
| src/paa/ledger/recovery.py | 1,495 |
| src/paa/sandbox/subprocess_backend.py | 1,396 |
| src/paa/cli/main.py | 1,395 |
| src/paa/memory/facts.py | 1,312 |
| src/paa/mcp/server.py | 1,310 |
| src/paa/storage/coldlake/minio_backend.py | 1,255 |
| src/paa/pipelines/rpc_host.py | 1,179 |
| src/paa/tui/chat/app.py | 1,162 |
| src/paa/chat/loop.py | 1,146 |
| src/paa/tui/chat/screens.py | 1,116 |
| src/paa/models/base.py | 1,031 |
| src/paa/config.py | 1,029 |
| src/paa/chat/extensions.py | 986 |
| src/paa/storage/relational/postgres.py | 980 |
| src/paa/runtime.py | 977 |
| src/paa/coder/runtime_tools.py | 976 |
| src/paa/improve/pipeline.py | 974 |
| src/paa/skills/adapters/mcp.py | 963 |
| src/paa/sandbox/base.py | 930 |
| src/paa/agents/orchestrator.py | 927 |
