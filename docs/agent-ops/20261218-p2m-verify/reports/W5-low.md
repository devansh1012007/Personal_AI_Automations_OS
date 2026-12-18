# W5 — the LOW sweep, all 388 rows (waves L01-L12, 2026-12-18)

Twelve isolated-worktree batches verified every open LOW row against the live
tree (handling code or test read per row; covering tests run; where no covering
test existed, a cheap regression pin was added — test-only commits, ≤5 findings
per commit, fail-before verified where the harness allowed). The per-batch
verdicts, pins and judgements:

| batch | rows | already-fixed | pins added | REAL | judgement |
|---|---|---|---|---|---|
| L01 tui (PR #42) | 32 | 29 | 0 (3 fixes) | 3 | 0 |
| L02 storage (PR #42) | 29 | 27 | 8 | 0 | 2 |
| L03 cli+docssite (PR #42) | 31 | 30 | 12 | 1 | 0 |
| L04 coder (PR #42) | 31 | 30 | 13 | 0 | 1 |
| L05 pipelines (PR #42) | 25 | 24 | 7 | 0 | 1 |
| L06 skills+agents (PR #42) | 33 | 32 | 13 | 0 | 1 |
| L07 models+thread+validation (PR #42) | 38 | 37 | 8 | 1 | 0 |
| L08 memory+sandbox+evals+recorder (PR #43) | 42 | 39 | 13 | 0 | 3 |
| L09 obs+core+improve+marketplace+mcp+attest (PR #43) | 40 | 37 | 12 | 0 | 3 |
| L10 api+chat+context+improvement+ledger+paa_pipeline+acp (PR #43) | 31 | 30 | 7 | 0 | 1 |
| L11 runtime+daemon+observe+effects (PR #44) | 23 | 23 | 7 | 0 | 0 |
| L12 infra-config + tests-misc (PR #44) | 33 | 31 | 1 | 1 | 1 |
| **total** | **388** | **369** | **~84** | **6** | **12** |

## The REAL rows (fixed in the sweep)

| row | site | what was done | commit |
|---|---|---|---|
| 576 | tui/chat/wiring.py | the second `/model` switch dropped the runtime context ceiling from the rebuilt wiring — the service got `None` (process-wide ceiling); the field now rides the returned wiring; regression test fails pre-fix | `a58f7b6` |
| 577 | tui/chat/wiring.py | the curator settings-degrade log emitted raw `str(exc)` while its twin redacts; now `redact(str(exc))`, test via `structlog.testing.capture_logs` | `70e4aba` |
| 578 | tui/dashboard.py | `_fmt` was dead after the format fix; deleted with its `uuid` import | `54dea32` |
| 339 | cli/init_wizard.py | a non-UTF-8 / unreadable `.env` raised `UnicodeDecodeError` at the settings build, before the walk's guard; the build now refuses `(OSError, UnicodeDecodeError)` named | `1b74b5f` |
| 674 | tests/validation/test_patch.py | the trailing-newline test's docstring described current behavior, not the pre-fix plan; rewritten byte-exactly | `544d389` |
| 293 | docker-compose.gvisor.yml | the NOTE contradicted itself about per-socket spellings that do not exist in gVisor's grammar; rewritten to the all-or-none category truth | `82937d1` |

## The judgement rows (12, all wontfix-documented in the ledger with rationale)

288 (the `--host-uds` least-privilege narrowing — backlog with the full
coordination recipe recorded in the row), 312, 317, 361, 423, 435, 438, 479,
539, 541, 610, 641. Each row's annotation names the owner seam, the documented
deviation, or the recipe. None is a silently dropped finding.

## Pin commits by batch

- L02: `d0cf44b` (517-521), `3b41160` (522-527), `7664e31` (528-533), `0f62f9b` (535), `19a74f9` (536-537), `ab9da02` (538), `4409bbd` (540/542/543/544/545)
- L03: `573fa51`, `204296a`, `106c48b`, `5ddbb09`, `ad62059`, `1b74b5f`, `007f349`, `ca0daad`, `9d1e6a4`, `f78c1c3`
- L04: `428fff1`, `116eda7`, `5b396a1`, `d39b40a`, `804705c`, `dca11ce`
- L05: `2767de9`, `438fbcf`, `f26fccc`, `5390846`, `7ddcee0`
- L06: `ab93f79`, `5015b88`, `9e7c702`, `01239af`
- L07: `6e07aa1`, `53f39e8`, `8f89a83`, `814095a`, `2f0f7ae`, `e933108`, `7d4ad1b`, `544d389`
- L08: `f964058`, `2ca8bf3`, `15b2049`, `5f0a82c`, `4eaaf17`, `14c0bbb`, `c49d9ea`
- L09: `7a62902`, `da4e6e6`, `6a0455a`, `030bafd`, `91f9886`, `fc979f3`
- L10: `9d96dff`, `a6359c5`, `47d39fc`, `32de113`, `39d4abe`
- L11: `aa2a0ee`, `348d3a1`, `963d3e2`
- L12: `3cd56e3`, `82937d1`

The unpinned ALREADY-FIXED rows carry the audit-window commit of their cited
file in the ledger's `fix_commits` column (the same derivation the waves 2-4
bookkeeping used).

## Sweep-wide gate evidence (per batch worktree + both integration branches)

- ruff: All checks passed! in every batch; mypy: Success, 269 files, in every batch.
- PR #42 integration: touched suites 4,090 passed / 251 skipped / 1 xfailed / 0 failed.
- PR #43 integration: touched suites 2,881 passed / 2 skipped / 0 failed.
- PR #44 integration: touched suites 849 passed / 2 skipped / 1 xfailed / 0 failed.
- Conventions: 79 passed in every batch that ran it (76 base + 3 from the
  MEDIUM-wave ruff-floor pin); the docs line-citation lock was kept green
  in-batch (append-at-tail / import hoisting / range-preserving edits).

## CI-only repairs found by the required contexts

- `tests/cli/test_cli.py::TestFlagRefusalsBeforeAnythingIsBuilt::test_a_zero_or_negative_memory_ceiling_is_a_usage_error` — CI's effective console width wraps the flag name inside typer's rich error box; the assertion now checks wording after stripping ANSI/box chrome (commit `c5367c6`, PR #42).
- `tests/sandbox/test_wsl_backend.py::TestTheEnvAssignmentsAreIdentifierChecked::test_windows_bootstrap_keys_never_reach_the_distro_env` — the bare `'64'` value probe false-positived on pytest's tmp counter (`pytest-640/...`) inside the wrapped `HOME=`; the assertion now checks whole `KEY=` assignments (atomic), keeping the distinctive payload probes (commit on `audit/p2l-mem-sandbox-evals-rec`, PR #43).
