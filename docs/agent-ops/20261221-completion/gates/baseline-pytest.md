# Baseline pytest (pre-implementation, branch ops/20261221-completion @ 35783ab6)

Full suite split into 4 chunks (2-core sandbox; 10-min tool ceiling). All run 2026-12-21 BEFORE any source change (wave 1 was docs-only; no src/ or tests/ files touched in 35783ab6..HEAD — verified by reviewers).

| Chunk | Scope | Result |
|---|---|---|
| 1 | tests/ledger tests/models tests/memory tests/context tests/core tests/conventions tests/ci tests/test_config_settings.py | exit 0, all dots green |
| 2 | tests/storage tests/agents tests/pipelines tests/sandbox tests/acp tests/thread tests/connectors tests/skills tests/credentials tests/harness_engineer | exit 0, all dots green |
| 3a | tests/api tests/chat tests/tui tests/mcp_server tests/daemon tests/cli tests/observability tests/validation tests/docssite | exit 0 |
| 3b | tests/effects tests/recorder tests/observe tests/review tests/report tests/attest tests/ambient tests/adversarial tests/evals tests/improve tests/improvement tests/integration tests/runtime tests/coder tests/deployment | exit 0 |

Other baseline gates @ 35783ab6: ruff → all passed; mypy → no issues in 305 files; scripts/status.py --check → matches; scripts/verify_code_map_refs.py → 15 broken (expected, task B2).

Note: pytest's addopts + manual -q suppress the per-chunk summary counts; exit code + dots were recorded. Collected total per README generated block: 9,250.
