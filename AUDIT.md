# PAA Codebase Audit — 2026-12-07

Automated multi-agent audit of the full source tree (`src/paa`, tests, deploy/config, evals/examples).

## Method

- **206 audit agents** in total: 4 waves x 48 file-audit agents (max 2 files each, full coverage of
  all 255 `src/paa` modules, all infra/config files, evals/examples and the 96 largest test files),
  plus **14 cross-file/integration agents** covering subsystem contracts (storage backends, model
  providers, sandbox escape safety, pipeline framework, ledger/recorder event flow, skills/marketplace
  trust chain, API/TUI/daemon consistency, tests-vs-src drift, ACP/MCP/agents protocols).
- Every reported bug was verified by its agent against the actual code (many reproduced empirically)
  before being written to the findings ledger. Findings were deduplicated and severity-ranked.

## Results

- Raw findings across all agents: **723**
- Unique (deduplicated) findings: **673**
  - CRITICAL: 4
  - HIGH: 69
  - MEDIUM: 211
  - LOW: 389

## Critical findings (all fixed)

- `src/paa/coder/git_integrity.py:197` — integrity gate blind past 64 KB of probe output (host-side command-execution bypass)
- `src/paa/tui/chat/widgets.py:327` — assistant replies never render: `_measure`'s cached-strips branch ignores text changes
- `src/paa/tui/runner.py:778-789` — any display command or a blank line crashes the whole TUI (`_execute` raises for STATUS/LEDGER/DOCTOR/IGNORE)
- `src/paa/validation/ast_scanner.py:614` — `import os.path` alias mangling defeats all `os.*` denied-attribute rules

## High findings (36 verified fixes committed on this branch)

- `scripts/test-env.sh:32` — redislite server is shut down when the heredoc python exits; "redis: up" is false
- `src/paa/acp/server.py:258` — session/cancel racing the prompt task's first step leaves the session/prompt request unanswered forever
- `src/paa/agents/base.py:244` — zero token budget silently disables all spend enforcement (0 means "unlimited" here but "no tokens" everywhere else)
- `src/paa/agents/context_agents.py:384` — planner feeds FACT ids to graph traversal that requires ENTITY ids; graph tier silently always empty
- `src/paa/agents/policy.py:44` — SAFE-mode block on `rm -rf` bypassed by combined short flags and long forms (`rm -rfv`, `rm -rv`, `rm --recursive --force`)
- `src/paa/agents/policy.py:241` — traversal gate cannot see the plan shapes it is documented to scan (unquoted and single-backslash paths)
- `src/paa/agents/reasoning.py:451` — task workspace never reaches the worker sandbox; steps run in the server process's cwd
- `src/paa/agents/reasoning.py:451` — WorkerCell sandbox workspace reads a metadata key nobody ever sets; jail silently becomes the host process CWD
- `src/paa/agents/specialists/coding.py:121` — specialist's model call drops all routing context, breaking escalation policy and audit attribution
- `src/paa/cli/acp.py:191` — `acp.close()` skipped on every error path: spawned agent leaks as an orphan process
- `src/paa/cli/pipeline.py:581` — `--yes` never reaches the coder facade; every ASK-gated tool call is silently auto-denied
- `src/paa/coder/fs_write_tools.py:527` — apply_patch reads protected files and leaks a content-match oracle before the protected-path check
- `src/paa/coder/model_adapter.py:188` — crash-recovery note (`role: "system"`) is silently dropped from the model's window
- `src/paa/coder/permissions.py:89` — allow-rule glob tail lets shell process substitution and redirection through, so a scoped allow authorizes arbitrary chained execution
- `src/paa/coder/pipeline.py:174` — the coder pipeline facade path reintroduces the PLAN-mode exemption for the mutating runtime tools that `CoderAgent.build` fixed
- `src/paa/context/allocator.py:337` — allocation notify enqueued onto the task-dispatch stream is consumed as a "run this correlation" command
- `src/paa/docssite/links.py:601` — markdown link to an absolute or root-escaping destination crashes the render with unhandled ValueError (and diverges from the markdown-link 
- `src/paa/improve/gitcommit.py:270` — unscoped `git commit` sweeps pre-staged index content into the attested improve commit
- `src/paa/improve/proposal.py:199` — prior digest computed over newline-normalized text but verified against raw bytes; any CRLF target always refuses to apply
- `src/paa/improve/validation.py:244` — gate timeout not enforced end-to-end; killed gate's orphaned grandchild can hang `run_validation` indefinitely
- `src/paa/improvement/meta.py:66` — incremental prototype update is not a running mean; diverges from `fit()` on identical data
- `src/paa/ledger/events.py:119` — digest commits to payload shapes the persisted row serialises differently; any payload carrying a `datetime`/`set`/`BaseModel` permanently f
- `src/paa/ledger/recovery.py:833` — Blobbed `PIPELINE_CALL_COMPLETED` rows are invisible to the interrupted-call scan, so the boot sweep appends a false `PIPELINE_CALL_FAILED` 
- `src/paa/ledger/recovery.py:979` — Workspace drift reconciliation is dead wiring: nothing ever checkpoints, so the sweep's restore/rollback path can never fire
- `src/paa/marketplace/installer.py:264` — staging loop writes/execute-trusts unvalidated member names; Windows drive-absolute members escape the smoke sandbox dir
- `src/paa/marketplace/package.py:251` — content-hash framing is ambiguous: two different payloads share one hash, defeating the tamper-detection claim
- `src/paa/marketplace/package.py:386` — non-UTF-8 `.py` is scanned as an empty source, silently bypassing the installer's AST gate
- `src/paa/marketplace/registry_client.py:414` — LocalDirectoryRegistry.fetch can serve a different package/version than requested
- `src/paa/mcp/protocol.py:241` — one frame >64 KiB kills the whole MCP session (readline limit overrun unhandled)
- `src/paa/mcp/server.py:937` — memory_remember "degrade-never-raise" path crashes with KeyError('id') on every call
- `src/paa/memory/creator.py:1350` — claimed signals stranded in `processing` forever; module docstring claims the opposite
- `src/paa/memory/decay.py:201` — keyset sweep's first page uses `cursor=""` sentinel, which fails on the Postgres substrate (UUID ids), so the decay sweep never runs there
- `src/paa/memory/tier.py:166` — Postgres sweep dies on first keyset page (`cursor = ""` vs UUID id)
- `src/paa/memory/world_model.py:246` — fence-marker "SECURITY" guard only rejects the current section's markers; cross-section marker smuggling passes
- `src/paa/models/anthropic_provider.py:235` — `if request.temperature:` silently drops temperature 0.0, so every default Anthropic request runs at the server default of 1.0
- `src/paa/models/base.py:694` — model-layer validator silently drops boolean schemas (`items: false`, `anyOf: [false]`) and `additionalProperties: false` without `propertie
- `src/paa/models/registry.py:345` — `tier` override silently ignored for the `ollama` kind; escalation audit reports a remote provider as local
- `src/paa/models/registry.py:357` — `.env` credentials silently unsupported for `anthropic`/`gemini` kinds (default escalation route broken on laptop installs)
- `src/paa/observe/observer.py:294` — git_after ignores every git exit code; a failed `git status`/`git diff` is reported as a "clean worktree"
- `src/paa/pipelines/packages.py:1319` — installed-package staging traverses paths via an unvalidated declaration name/version

The complete machine-readable ledger of all 673 deduplicated findings is in
`docs/Audit/remediation/findings-ledger.csv`
(columns: severity, path, line, line_after_pull, title, agents, cluster_count, status, fix_commits).
The former `audit/consolidated.csv` snapshot was removed as a stale duplicate of that live
ledger (issue #99).

## Fixes applied

- **36 commits** on this branch, one logical fix per commit, each verified with focused regression
  suites (`pytest` green on agents/models/validation/memory/pipelines/improve/recorder/mcp/observe/
  thread/storage/coder; one pre-existing, unrelated failure remains in `tests/cli/test_pipeline_new_cli.py`).
- 8 commits add regression tests alongside the source fix.
- Remaining MEDIUM/LOW findings are listed in `docs/Audit/remediation/findings-ledger.csv` for follow-up work.
