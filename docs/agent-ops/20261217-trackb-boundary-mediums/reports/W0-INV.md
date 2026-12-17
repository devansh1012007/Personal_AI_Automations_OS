# W0-INV — verification of the boundary MEDIUMs against live `1edf7c9`

Task 2-a. Read-only: no code was written, no commits made. Method: every cited region read in
current source; shifted code located by its quoted identifiers; adjacent test suites
cross-checked for coverage. Spot-checks re-verified independently by the orchestrator
(policy boundary regex, recursion wiring at `sandbox/base.py`, argv journal cap, secret-scan
diff prefixes, `cli/record.py` decode door).

## Headline

**All 30 boundary MEDIUM rows are fixed in the live code; zero are STILL-LIVE, PARTIAL or
NOT-REPRODUCIBLE.** The ledger's REMAINING rows are stale: the fixes landed in earlier
remediation campaigns (audit waves, SPEC-2 waves, P2-3, P3-runnable — the blame column
below) without the rows being flipped. The first `open_correlations` substring query missed
one row (`src/paa/cli/record.py:272`, the recorder CLI door); the module-path query used
here is the authoritative one — 30 rows, not 29.

## Row-by-row verdicts

Citation shift note (post-door-test): the two door tests committed in `abeda59` inserted
63 lines mid-file in `tests/attest/test_cli.py`, shifting that file's older citations below
line 308 by +63 (row 9's anti-swap tests now live at :616/:591/:654/:666). Blame-pruning
note: where `git blame` over a region also names the repo's initial squash import
(`9631b5e`), the table and the ledger's `fix_commits` record the *fix* commits only — the
squash attribution carries no fix semantics and is deliberately pruned.

| # | finding (path:line in ledger) | verdict | live handling (current lines) | covering tests | fix commit(s) (blame) |
|---|---|---|---|---|---|
| 1 | policy.py:69 forbidden-root bare substring | FIXED | `agents/policy.py:116-119` boundary lookarounds `_FORBIDDEN_ROOT_PATTERNS`, applied `_check_paths:439-441` | `tests/agents/test_policy.py:620-676` (TestPathGuards, :636 long-token case) | 62b8100 |
| 2 | policy.py:248 traversal sees quoted only | FIXED | `agents/policy.py:174-178` `_TRAVERSAL_CANDIDATES` (quoted, bare-slash token, bare `..`), `_flatten:181-194` | `test_policy.py:677-800` (TestTheTraversalScanSeesEveryRenderedShape) | 05d5ee5, 850dfd1 |
| 3 | policy.py:253 gate/warn no-ops | FIXED | `agents/policy.py:479-484` `gate`→`rule_gate`→`requires_human_gate` (`handle:288-294`); `warn` logged `policy.warn_rule_matched` | `test_policy.py:1069-1115` (TestOperatorRules :1085/:1098) | 62b8100 |
| 4 | attest/bundle.py:111 diff-line secret gap | FIXED | `attest/bundle.py:111-117` `^[+\-\s]*` pattern prefix; diff scanned at :387 | `tests/attest/test_bundle.py:415-438` | 64ddae1, f5555b6 |
| 5 | attest/bundle.py:585 skeleton overwrite | FIXED | `attest/bundle.py:664-681` refusal on existing `phase="final"` | `test_bundle.py:540-560` (refusal + artifact untouched) | 64ddae1 |
| 6 | attest/bundle.py:670 extra_evidence run_id | FIXED | `attest/bundle.py:795-802` no-`run_id` refusal; empty-`run_id` observe half :522-531 | `test_bundle.py:487-535` | 64ddae1 |
| 7 | attest/bundle.py:670 evidence bypasses secret scan | FIXED | `attest/bundle.py:786-787` bytes scanned; :845 observed command rows scanned | `test_bundle.py:441-473` | 63c5a0e, 64ddae1 |
| 8 | cli/attest.py:148 PaaError escapes | FIXED | `cli/attest.py:182-206` key load inside the try boundary → `typer.Exit(2)` | unit: `test_bundle.py:600-621`; **CLI-door test absent → W1 adds it** | 9c30f92, be7697c, cc39089 |
| 9 | cli/attest.py:261 anti-swap AttributeError | FIXED | `cli/attest.py:331-350` re-verify wrap catches `AttributeError`; first verify :313-324 | `tests/attest/test_cli.py:616` (+ :591/:654/:606, shifted by the door tests) | 66b4339, be7697c, cc39089 |
| 10 | cli/record.py:272 non-UTF-8 record.json traceback | FIXED | `cli/record.py:396-404` `UnicodeDecodeError` caught in the verify door, "A traceback is not a verdict" | recorder CLI suite | be7697c |
| 11 | ledger/events.py:60 naive datetime env-dependent | FIXED | `ledger/events.py:57-73` naive datetime refused loudly in `_json_fallback` | `tests/ledger/test_store.py:869-911` (host-independence class) | f5d6745, 9631b5e |
| 12 | ledger/recovery.py:1373 restore point resets step 0 | FIXED | `ledger/recovery.py:1617-1647` `restored_step_index` + mark hash; disagreement half :1601-1616; replay fold `replay.py:303-305` | `tests/ledger/test_recovery.py:1150/:1172/:1197` | f5d6745, 03f635a |
| 13 | ledger/store.py:92 strict EventType aborts sweep | FIXED | `ledger/store.py:72-121` tolerant `_UnknownEventType` (str subclass) | `test_store.py:935-984`; `test_recovery.py:1247` | 1c9ffa3, 9631b5e |
| 14 | ledger/store.py:261 serializer divergence | FIXED | `ledger/events.py:259-286` `sealed()` canonicalises once; store persists the canonical form (`events.py:81-104`) | `test_store.py:253-319` (round-trip class) | 9631b5e, c5274c3 |
| 15 | ledger/store.py:355 open_correlations LIMIT drop | FIXED | `ledger/store.py:377-447` newest-first + keyset `after` cursor + window-cut warning; sweep `recovery.py:1195-1238` with `seen` set | `test_store.py:986-1076`; `test_recovery.py:1286` | 0ca52cb, f5d6745 |
| 16 | ledger/store.py:454 UUID report key TypeError | FIXED | `ledger/store.py:534-552` `cid = str(row["correlation_id"])` on both substrates | `test_store.py:1078-1085` | 1c9ffa3, 9631b5e |
| 17 | recorder/proxy.py:328 argv uncapped | FIXED | `recorder/proxy.py:584-610` `_journal_argv` (4096-char/32-element caps + `argv_bytes`/sha/truncated stamps) | `tests/recorder/test_proxy.py:306/:329/:347` | 64ddae1 |
| 18 | recorder/record.py:610 chain_ok lies for 3 classes | FIXED | `recorder/record.py:794-804` structured-code classification (all defect classes break `chain_ok` except `seq`/`torn`) | `tests/recorder/test_record.py:230/:239/:248` (the exact three) | 63c5a0e, 64ddae1 |
| 19 | recorder/tools.py:305 read-before-cap | FIXED | `recorder/tools.py:342-366` on-disk size checked before the read (post-read stays as fallback :379-393) | `test_proxy.py:396` (fires before read), :257 | 64ddae1 |
| 20 | recorder/tools.py:344 non-OSError escape | FIXED | `recorder/tools.py:269-304` `SandboxError`/`ValueError` → ToolExecution results | `test_proxy.py:374/:387` | 1b9d815, 64ddae1 |
| 21 | sandbox/docker_backend.py:1148 unbounded docker logs | FIXED | `docker_backend.py:1685-1745` `_collect_logs` streams via `_read_capped` (:1639-1683), drains-but-not-stores past cap, concurrent reads, wedged-client kill | `tests/sandbox/test_docker_backend.py:2151/:2178/:2201/:2130` | 1df502e, 4a0f761 |
| 22 | sandbox/dryrun_backend.py:93 env divergence | FIXED | `dryrun_backend.py:113-126` `build_child_env` with resolved workspace in the record | `tests/sandbox/test_dryrun_backend.py:44/:75` | 03f635a, 1df502e |
| 23 | sandbox/recursion.py:119 guard unwired | FIXED | wiring in `sandbox/base.py:781-806` (P2-3); the ledger's re-anchored line 27 is this module's own three-homes docstring — the in-file anchor the module carries for the DECIDED split | `tests/sandbox/test_recursion.py:293-394` (7 tests) | 9f1015d |
| 24 | subprocess_backend.py:912 timeout mislabel + grandchild | FIXED | `subprocess_backend.py:1305-1334` poll-based `_await_exit_by_poll`; group killed first unconditionally :974-987; `_kill_tree:1426-1481` no early return | `tests/sandbox/test_subprocess_backend.py:561/:593/:629+/:213` | 7169a50 |
| 25 | subprocess_backend.py:1286 `_collect` data loss | FIXED | `subprocess_backend.py:1393-1422` caller-owned accumulator survives reader cancellation; call sites :740-742, :1027-1029 | `test_subprocess_backend.py:709` | 1df502e |
| 26 | subprocess_backend.py:1293 cancel swallowed | FIXED | `subprocess_backend.py:1410-1414` only `TimeoutError` caught; CancelledError re-raises; call-site handlers :989-1009/:1252-1270 reap-and-reraise | `test_subprocess_backend.py:820`; `test_cancellation.py:178` | 1df502e |
| 27 | wsl_backend.py:156 negative healthcheck cached | FIXED | `wsl_backend.py:343-364` only a positive answer cached; negative re-probed | `tests/sandbox/test_wsl_backend.py:641` | 1df502e |
| 28 | wsl_backend.py:177 probe client leak | FIXED | `wsl_backend.py:366-382` `_stop_probe` kill + bounded reap, wired into every unwind of `_probe`/`_has_tool`/`_distro_uid` | `test_wsl_backend.py:752/:761/:770` | 1df502e |
| 29 | wsl_backend.py:329 unquoted env keys | FIXED | `wsl_backend.py:100-110` `_ENV_KEY_PATTERN` + drop-with-warning :770-791; values `_shell_quote`d | `test_wsl_backend.py:805/:841` | 1df502e |
| 30 | tests/attest/test_verify.py:384 vacuous assertion | FIXED | `test_verify.py:376-398` pristine snapshot before tamper; each scenario rebuilds from it | (the fixed code is itself the test) | 64ddae1, f5555b6 |

## Accepted residuals (recorded, not blockers)

- **Row 3 residual:** `warn` is audible (`policy.warn_rule_matched` event) but deliberately
  decides nothing — documented in the `_check_rules` docstring (`policy.py:453-460`). DECIDED.
- **Row 23 residual:** in-process call sites are intentionally not routed through
  `sandbox/recursion.py` — the three-homes split (DelegationRegistry 2 / MAX_COMPOSITION_DEPTH 8 /
  cross-process guard 4) is documented in `recursion.py:27-52`. DECIDED.

## Coverage gap (the one wave-1 code item)

Row 8's refusal is unit-tested (`test_bundle.py:600-621`) but never driven through the
`paa attest build` CLI door. Wave 1 adds `tests/attest/test_cli.py` door coverage: a
group-readable key at the default key path without `--insecure-fallback-signing` must exit 2
with `attest refused`. Fail-first is not reproducible (the fixing commit predates this
campaign); the door test lands green and says so.

## What wave 1 therefore is

A **ledger-reconciliation wave, not a code wave**: flip the 30 rows (status + re-anchored
`line_after_pull` + blame-cited fix commits), add the one door test, update the README
status table and `progress.md`, and record the two DECIDED residuals here. The Track B
rule-2 target ("zero open MEDIUMs in boundary modules") is then met — and measured against
live code, not stale rows.
