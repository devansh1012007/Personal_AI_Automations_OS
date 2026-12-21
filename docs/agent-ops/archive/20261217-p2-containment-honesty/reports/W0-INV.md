# W0-INV — Phase 2 recon (read-only, 2026-12-17)

Six surfaces, file:line evidence (branch main @ 5f8b2c9). No files modified.

## A — sandbox "auto" degrade
- `src/paa/sandbox/__init__.py:74` `_AUTO_ORDER = ("docker","wsl","subprocess")`; `get_sandbox` (107-171) probes healthchecks, "auto never fails, it degrades"; `SubprocessSandbox.healthcheck()` unconditionally True (`subprocess_backend.py:1071-1073`).
- Degrade warning is a structlog event only: `sandbox.weak_isolation_selected` (`__init__.py:150-160`).
- Second degrade path: `runtime.py:1152-1193` `_acquire_sandbox` (40s probe bound at runtime.py:93) → `runtime.sandbox_probe_fell_back_to_subprocess` → forced subprocess.
- Unattended doors: `paa serve` (`cli/main.py:871-913`), `paa record run` (`cli/record.py:84-258`, sandbox at 228-231), `paa record proxy` (308-343); direct `get_sandbox` callers also `cli/acp.py:187`, `cli/eval.py:189`, `cli/observe.py:82`, `cli/thread.py:127`.
- Tests: `tests/sandbox/test_auto_selection.py` (order, loud degradation assertions, no-warn-on-real-containment).

## B — mandate/bundle isolation gap
- `src/paa/ledger/mandate.py` — `Scope` (124-157) has NO sandbox/isolation field; `granted_payload` (206-227) golden ADR-0046 v1; writers never widen golden shape with nulls (scope_payload 160-176).
- `src/paa/attest/bundle.py:812-827` mandate section — no isolation anywhere in attest/.
- The flight record DOES carry it: `recorder/core.py:303-313` `child_spawned` with backend+isolation_level; run summaries repeat (366-367, 409-410, 428-429); `SandboxResult.to_payload` (`sandbox/base.py:479-494`).
- `paa doctor` sandbox block: `cli/main.py:633-651` via `sandbox_report_rows` (`sandbox/base.py:942-1021`).

## C — RecursionGuard unwired + the three ceilings
- `src/paa/sandbox/recursion.py` — `RecursionGuard` (135-292): `check_depth` 187-201, `register`/`release`/`snapshot`; module docstring 27-42 admits no production path constructs it.
- Cross-process spawn: `SubprocessSandbox.open` (`subprocess_backend.py:1075-1170`), `build_child_env` (`base.py:704-757`, from scratch, `RESERVED_CHILD_ENV` `base.py:675-701`), `asyncio.create_subprocess_exec` at 1129-1141.
- In-process guards to reconcile: `DelegationGraph`/`DelegationRegistry` defaults 2/32 (`agents/delegation.py:46-213`, wired orchestrator.py:244/669); `MAX_COMPOSITION_DEPTH=8` (`pipelines/compose.py:132`).
- Existing ceiling knob: `absolute_recursion_ceiling=4` (`config.py:608`), read only by the unwired guard.

## D — quotas
- `Scope.budget: int|None` (`mandate.py:143`) — emitted but NO consumer enforces it.
- Tool dispatch: `recorder/proxy.py:389-467` `_handle_call` — journalled → policy `evaluate` → execute; refusal shape exists (`policy_denied` at proxy.py:449).
- Limit infra to reuse: `RunLimits` (`pipelines/base.py:344-359`) with max_calls enforced at `rpc_host.py:1170-1175`; `PolicyVerdict.blocked(reason)` (`agents/policy.py:202-212`).

## E — API auth: none
- `src/paa/api/app.py:54-67` `create_app` — no middleware/dependencies/token of any kind; routes `POST /tasks` (124-157), `POST /tasks/{cid}/gate` (181-192), correction (194), signals (245), `GET /ledger/{cid}` (218), memory (299-367).
- `PAA_HOME`: `config.py:57-63`, `Settings.home` 1031, `_normalise_home` 1073-1106.
- Knob exemplar: `allow_non_loopback` (`config.py:1086-1101` + `_enforce_loopback` validator 1108-1123, error names `PAA_ALLOW_NON_LOOPBACK=1`); bind path `cli/main.py:1018-1057`; tests `tests/cli/test_cli.py:368-429`, compose env table `tests/deployment/test_compose_config.py:48-72`.

## F — lockdown dead half + pattern gaps
- `agents/policy.py:249-258` checks tuple: `_check_permissions` FIRST → `_check_lockdown`'s declared-permission half (319-322, "egress/external-write requested under LOCKDOWN") UNREACHABLE (LOCKDOWN grants only SANDBOX_RUN). Strict xfail `tests/agents/test_policy.py:176-210` names the fix: move `_check_lockdown` ahead.
- `_IRREVERSIBLE_PATTERNS` (`policy.py:50-67`), 9 patterns: `git push --force` only (NOT `-f` short form); `DELETE FROM \w+;` (NOT schema-qualified `public.users`); `TRUNCATE TABLE` only (NOT bare `TRUNCATE users`); rm flag cluster already covers `-fr`/`-rfv`/`--recursive` (w1_a06 HIGH fix).
- Inventory completeness sweep `tests/agents/test_policy.py:500-517` — every new pattern row must land with a `_COVERED` case (284-349) or CI goes red by design.

## Settings house style
- `SandboxSettings` (`config.py:525-717`) etc.; `PAA_<SUB>__<FIELD>` env; `#:` doc comments naming env + default + failure mode; `tests/test_config_settings.py:120-179` env-override round-trips with `reset_settings_cache()`.
