# Agent 21 — Test Quality: Backend, Integrity & Adversarial Suites

Audit of PAA test quality (read-only, static review; the suite was **not** executed per rules of engagement). Everything below cites the current checkout at `/tmp/paa-full-audit/repo`.

## Scope assigned

`tests/ledger/`, `tests/core/`, `tests/effects/`, `tests/attest/`, `tests/adversarial/`, `tests/memory/`, `tests/storage/`, `tests/models/`, `tests/runtime/`, `tests/recorder/`, `tests/observe/`, `tests/observability/` — plus the shared fixtures in `tests/conftest.py` and the pyproject/CI configuration that governs them. Cross-reference verification took me into `tests/sandbox/`, `tests/validation/` and `src/` wiring (read-only).

## Files actually reviewed (exact list, with LOC)

Legend: **F** = read fully line-by-line; **P** = read substantially (head/patterns + targeted deep sections); **S** = skimmed (docstring/structure outline).

Root / shared:
- **F** tests/conftest.py (160)

tests/ledger (3,660):
- **F** test_recovery.py (622); **F** test_store.py (713); **F** test_replay.py (314)
- **P** test_tier_replay_p009.py (122); **P** test_recovery_tier_phantom_p009.py (171)
- **S** test_coder_events.py (427); test_extension_events.py (349); test_mandate.py (509); test_pipeline_package_events.py (433)

tests/core (88):
- **F** test_types.py (88)

tests/effects (1,084):
- **F** conftest.py (180); **F** test_journal_door.py (126); **F** test_rollback.py (304); **F** test_rollback_chaos.py (208); **F** test_spec.py (266)

tests/attest (1,775):
- **F** conftest.py (14); **P** test_verify.py (733); **P** test_bundle.py (461); **P** test_cli.py (567)

tests/adversarial (499):
- **F** test_adversarial_probes.py (499)

tests/memory (7,154):
- **F** test_touch_unification.py (167); **P** test_creator.py (976); **P** test_tier_sweeper_p009.py (510); **P** test_e2e_remember_recall.py (866); **P** test_world_model.py (135)
- **S** test_facts.py (639); test_entity_resolution.py (1,182); test_llm_extractor.py (741); test_dual_vault_p010.py (520); test_decay.py (529); test_curator.py (231); test_cost_gate_p008.py (393); test_counts_p006.py (46); test_tier_vocab_p009.py (219)

tests/storage (17,092):
- **F** conftest.py (377); **F** test_queue.py (804); **P** test_schema_parity.py (154); **P** test_blobstore_contract.py (529); **P** test_vector.py (1,065); **P** test_entity_parity.py (1,347)
- **S** test_errors.py (1,297); test_blob_errors.py (797); test_coldlake.py (731); test_minio_backend.py (1,069); test_s3_live.py (1,078); test_dialect.py (494); test_like.py (396); test_migrations.py (1,591); test_postgres_migrations.py (860); test_postgres_contract.py (291); test_entity_normalisation_p003.py (922); test_tier_migration_p009.py (912); test_marketplace_kind_migration.py (369); test_runtime_sql_matches_schema.py (830); test_schema_parser.py (394); test_factory.py (145); test_graph.py (640)

tests/models (4,684):
- **F** test_router_concurrency.py (300); **F** test_streaming.py (37); **P** conftest.py (96); **P** test_http_retry.py (622); **P** test_gemini.py (153)
- **S** test_backward_compat.py (142); test_embeddings.py (92); test_escalation_audit.py (414); test_key_secrecy.py (376); test_model_errors.py (1,170); test_openai_platforms.py (164); test_registry.py (169); test_router_lockdown.py (336); test_router_policy.py (364); test_settings_resolution.py (249)

tests/runtime (739):
- **F** test_redaction_p001.py (164); **P** test_memory_creator.py (384); **P** test_pipeline_selection.py (191)

tests/recorder (1,167):
- **F** test_core.py (339); **P** test_cli.py (190); **P** test_record.py (267); **P** test_proxy.py (371)

tests/observe (1,141):
- **P** test_observer.py (425); **P** test_pipeline.py (304); **S** test_bundle.py (233); test_cli.py (179)

tests/observability (4,444):
- **P** test_otlp_wire.py (308); **S** test_runs.py (1,502); test_metrics.py (1,140); test_tracing.py (661); test_logging.py (554); test_correspondence.py (279)

Supporting source/config read to judge tests: src/paa/ledger/recovery.py (1,495, targeted), src/paa/runtime.py (targeted 675-705), src/paa/memory/facts.py (targeted 1003-1086), src/paa/sandbox/wsl_backend.py (targeted), src/paa/validation/workspace.py (head), pyproject.toml (extras, markers, pytest opts), .github/workflows/ci.yml (matrix, services), docs/development/testing-and-quality.md, AGENTS.md.

Coverage statement: all 12 assigned directories were visited; every file was at minimum skimmed; 30 files were read fully or substantially. Skim-only files are large suites whose outlines, docstrings, and spot-reads showed the same house pattern (real backends + one fake at the boundary) as their fully-read siblings; residual risk is concentrated there and noted under Unresolved concerns.

## Execution paths traced

1. **Ledger append → savepoint duplicate-recovery → version-collision refusal** (tests/ledger/test_store.py:43-780 against src/paa/ledger/store.py): real SQLite through `Database`; the unreachable cross-writer race is injected by `_RacingConnection`/`_VersionCollisionConnection` (tests/ledger/test_store.py:456-601) which wrap the real backend and count the three savepoint statements (586-611). Verified the fakes drive *real* `LedgerStore.append` logic, not call wiring.
2. **Crash simulation → boot sweep → resume/park/abandon → re-sweep idempotency** (test_recovery.py:72-180, 466-589): "crash" = `db.close()` + reopen on the same file; chain tamper via direct SQL UPDATE (179-189); uncommitted-tx via a raised exception inside `db1.transaction()` (556-589).
3. **Workspace drift → rollback** (test_recovery.py:371-469): driven entirely through `FakeSnapshotter` (tests/conftest.py:56-130). Traced the production wiring: `src/paa/runtime.py:685-690` constructs `RecoveryEngine` **without** a snapshotter; `RecoveryEngine.checkpoint` has **zero callers in src/** (rg over src/). `_reconcile_workspace` returns `([], [])` immediately when `snapshotter is None` (recovery.py:1323).
4. **Kill -9 mid-rollback → startup sweep ×2 → re-run → exactly-once settlement** (tests/effects/test_rollback_chaos.py:117-208): `Kill9(BaseException)` injected at module seams of the real `paa.effects.rollback` walk; real ledger, real workspace jail; only the blob store is faked (tests/storage/conftest.py:34-71, documented rationale; the real blob stores have their own suites in tests/storage/test_blobstore_contract.py / test_blob_errors.py / test_s3_live.py).
5. **Fact search SQL** (src/paa/memory/facts.py:1003-1086): traced every test reference — `rg search_facts_by_text tests/` hits only `tests/coder/test_runtime_tools.py:739-792` (SQLite). No test in `tests/memory/`; no `requires_postgres` file calls it; `test_entity_parity.py` covers `resolve_entity` only.
6. **Replay fold totality property** (tests/ledger/test_replay.py:246-297): `make(cid, et, i+1)` (line 22-29) — every generated event has `payload={}`.
7. **WSL backend** (src/paa/sandbox/wsl_backend.py:399-509): traced its tests — `tests/sandbox/test_wsl_backend.py` (33 LOC, 1 test: "says it has no start phase"), `tests/sandbox/test_session.py:657-659` (only that `open()` refuses), `test_auto_selection.py` (healthcheck faked). `_build_inner_command` and `to_wsl_path` (pure logic, Linux-testable) have no test.
8. **Model escalation under concurrency** (tests/models/test_router_concurrency.py:138-300): real router + real ledger; `EchoProvider` spy holds calls so overlap is observed; `==` cap asserted, not `<=`.
9. **Recorder end-to-end** (tests/recorder/test_core.py): real subprocess harness → real `paa record proxy` subprocess → real hash chain → real Ed25519 → `verify_bundle`; chaos = self-SIGKILL and wall-clock timeout.
10. **Redis queue backend** (tests/storage/test_queue.py:718-804 + .github/workflows/ci.yml): live section targets `redis://127.0.0.1:6379`; CI defines services only for postgres:16, seaweedfs, rustfs (ci.yml:120-243). No redis service anywhere; section skips on every machine, including CI.

## Findings

### [F-21-01] Keyword fact search (`search_facts_by_text`) is unowned by its own suite and never executes on PostgreSQL
- Severity: High
- Confidence: confirmed
- Category: testing (parity)
- Component: src/paa/memory/facts.py
- Location: src/paa/memory/facts.py:1003-1086; tests absent from tests/memory/ (only references: tests/coder/test_runtime_tools.py:739-792, sqlite); PG suites (tests/storage/test_entity_parity.py, tests/storage/test_postgres_contract.py) do not touch it
- Root cause: the three-arm LIKE fallback was added to `FactRepository` but its behavioral tests live only in the coder tool suite; the parity machinery built for entity resolution was never extended to it.
- Trigger: any deployment whose `StorageSettings.backend_relational = "postgres"`.
- Expected: the keyword-recall half of memory recall gives the same answers and same ordering on both substrates, and has a dedicated suite pinning its own invariants (scan ceiling, supersession exclusion, statement arm).
- Actual: SQLite coverage is indirect (through `recall_facts` tool tests); zero PostgreSQL execution anywhere (CI runs `PAA_TEST_POSTGRES_DSN`, ci.yml:237, but no test drives this method with it). A dialect divergence in the `ESCAPE '\'` clause, the `COALESCE` statement arm, or the `ORDER BY f.id` cut would pass the whole gate.
- Impact: a wave-1..3 claim verified and strengthened — on the server substrate, the model-facing fact search path is completely unproven; recall could silently return nothing or wrong-ranked rows.
- Recommended fix: move/extend the coder-suite cases into `tests/memory/` (they test repository behavior, not tool behavior) and add a `requires_postgres` parity twin mirroring `test_entity_parity.py`'s corpus design.
- Missing test: `tests/storage/test_fact_search_parity.py` — same corpus into both substrates in opposite orders, compare `(id, confidence, importance, order)` triples; plus a `tests/memory/test_fact_search.py` for NUL refusal, scan-ceiling logging, and superseded exclusion.

### [F-21-02] The workspace drift→rollback half of crash recovery is only proven against a fake, and is never wired in the composed runtime
- Severity: High
- Confidence: confirmed
- Category: testing / consistency
- Component: src/paa/ledger/recovery.py, src/paa/runtime.py, tests/ledger/test_recovery.py
- Location: src/paa/runtime.py:685-690 (RecoveryEngine built with no `snapshotter=`); src/paa/ledger/recovery.py:979-1000 (`checkpoint` degrades to `""` when snapshotter is None; **no caller in src/**), recovery.py:1321-1327 (`_reconcile_workspace` no-ops without a snapshotter); tests/conftest.py:56-130 (FakeSnapshotter is the only snapshotter any recovery test ever uses)
- Root cause: the recovery-marks subsystem (RFC §1.5 drift detection) was built and tested, but the composition root never passes the real `paa.validation.workspace.WorkspaceSnapshot`, and nothing calls `checkpoint()`.
- Trigger: production boot after a crash that left the workspace ahead of the ledger.
- Expected: the DoD line the suite's own docstring claims — "forcing a hard system termination mid-execution resolves perfectly on boot to the exact pre-crash state" — includes restoring a half-written workspace.
- Actual: in the assembled runtime, `boot_sweep` can resume/requeue/abandon, but drift detection can never fire: no marks exist (no checkpoint caller) and the engine has no snapshotter anyway. The drift→rollback tests (test_recovery.py:387-439) prove the behavior of a configuration production never creates, and the fake's `restore` semantics (digest registry) are not the real implementation's (mirrored backup tree) — the real one is tested only standalone (tests/validation/test_workspace.py:313-358).
- Impact: the flagship integrity guarantee of the product is, in the shipped wiring, dead code; the tests are green because they inject the dependency production doesn't have. Not a data-loss defect today (the no-op is safe), but the safety property the docs advertise does not exist at runtime.
- Recommended fix: either wire `snapshotter=WorkspaceSnapshot(...)` (and call `checkpoint()` where a workspace is handed to a sandbox), or move the drift machinery behind an explicit opt-in and correct the DoD/docs; either way add one integration test that drives `RecoveryEngine` with the **real** `WorkspaceSnapshot` over a tampered tree.
- Missing test: `tests/ledger/test_recovery_workspace_real.py` — `RecoveryEngine(ledger, db, snapshotter=WorkspaceSnapshot())`, checkpoint → corrupt file → boot_sweep asserts byte-identical restore and `STATE_ROLLBACK_TRIGGERED`.

### [F-21-03] The WSL sandbox backend (409 LOC, production NAMESPACE isolation tier) has one trivial test
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: src/paa/sandbox/wsl_backend.py
- Location: tests/sandbox/test_wsl_backend.py:1-33 (single test `test_the_wsl_backend_says_it_has_no_start_phase`, line 17); tests/sandbox/test_session.py:657-659 (only that `open()` refuses); tests/sandbox/test_auto_selection.py:56-111 (healthcheck faked)
- Root cause: the backend's behavioral logic — `to_wsl_path` (src/paa/sandbox/wsl_backend.py:87-106), shell-quoting of workspace paths (comment block after line 60), `_build_inner_command` unshare/ulimit assembly (220-269), the `run()` drain/timeout path (293+) — is Windows-gated at the `wsl.exe` boundary, so it was never given Linux-executable unit tests.
- Trigger: any Windows machine without Docker, where auto-selection order `("docker","wsl","subprocess")` lands on `WslSandbox` (the containment tier the docs call "better than subprocess").
- Expected: isolation-level NAMESPACE behavior (PID/net namespace flags, address-space cap, env rebuild) proven somewhere.
- Actual: verified wave claim "WSL backend untested, 33 LOC vs 409": the only test asserts a metadata string; zero coverage of the containment command construction that is pure logic and could be tested on Linux.
- Impact: a regression in the quoting of a workspace path (the file's own docstring says a quote in the path is the threat) would ship untested.
- Recommended fix: unit-test `to_wsl_path` and `_build_inner_command` (quoting matrix incl. quotes/spaces/unicode, `have_unshare` true/false, `--net` flag) — no Windows required.
- Missing test: `tests/sandbox/test_wsl_command_build.py` parametrized over hostile workspace names.

### [F-21-04] The replay-totality Hypothesis property guarantees ordering coverage but always generates empty payloads
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: src/paa/ledger/replay.py
- Location: tests/ledger/test_replay.py:23-30 (`make` passes `payload={}`), 246-298 (the property builds `make(cid, et, i+1)` — no payload, no attempt, no discriminator)
- Root cause: the strategy generates *event types* only; payloads are fixed empty dicts.
- Trigger: replaying a real lineage whose rows were written by another version, or a corrupted row: `EXECUTION_COMPLETED` without `step_index`, `STATE_ROLLBACK_TRIGGERED` without `restored_step_index`, non-int counters, huge strings.
- Expected: "replay never raises on any ordering" to include the payload dimension — recovery meets malformed histories, and the property's docstring (tests/ledger/test_replay.py:291) claims exactly that.
- Actual: totality over *malformed payloads* is never sampled; only the happy payloads of the example tests (`HAPPY_PATH`) exercise payload handling.
- Impact: a `KeyError`/`TypeError` on a payload-shape regression would pass the property suite and surface only as an unrecoverable boot sweep in production.
- Recommended fix: extend the strategy with `st.dictionaries(st.sampled_from(payload_keys), st.one_of(st.integers(), st.text(), st.none(), st.lists(...)))` so hostile payloads are guaranteed, not maybe-sampled.
- Missing test: same property with a payload-mutation strategy and the invariant `isinstance(state.phase, TaskPhase)` plus no raise.

### [F-21-05] The Redis queue backend is never executed by any test run, including CI
- Severity: Medium
- Confidence: confirmed
- Category: testing (parity)
- Component: src/paa/storage/queue/redis_backend.py
- Location: tests/storage/test_queue.py:718-731 (skip without `redis://127.0.0.1:6379`), 734-805 (5 behavioral tests, all behind `_redis_queue_or_skip`); .github/workflows/ci.yml:120-243 (services: postgres, seaweedfs, rustfs only — no redis)
- Root cause: the live Redis tests require a server on loopback 6379; neither the documented dev install nor CI provides one.
- Trigger: an operator sets `PAA_STORAGE__BACKEND_QUEUE=redis` (selectable via `get_queue`, tested only as far as factory type-checks, test_queue.py:696-718).
- Expected: the same exactly-once claim the SQLite backend proves under concurrency (test_queue.py:134-160) to hold on the backend the RFC originally specified.
- Actual: `enqueue/claim/ack/nack/dead-letter/lock` behavior of `RedisMessageQueue`/`RedisDistributedLock` has never run in any gate; only import and factory selection are proven.
- Impact: the alternate dispatch fabric can rot silently; the ADR-0005 deviation is documented, but the backend is still selectable production config.
- Recommended fix: add a redis service to the CI `[all]` job, or contract-test against `fakeredis`.
- Missing test: the 5 already-written tests merely need a reachable server; plus the distributed-lock TTL-expiry path.

### [F-21-06] The memory behavior suites are SQLite-only; the tier/decay pipeline never runs on PostgreSQL
- Severity: Medium
- Confidence: confirmed
- Category: testing (parity)
- Component: src/paa/memory/*
- Location: tests/memory/ has no conftest.py; every file uses the root `db` fixture (tests/conftest.py:41-48, SQLite). PG execution exists only for entity resolution (tests/storage/test_entity_parity.py), normalisation migration (test_entity_normalisation_p003.py), and DDL/migrations (test_postgres_migrations.py, test_tier_migration_p009.py)
- Root cause: the parity program covered schema, migrations, error vocabulary, and entity resolution; the *behavioral* memory machinery (tier sweeper event-before-row-move, decay half-lives, dual-vault fencing) was left single-substrate.
- Trigger: PostgreSQL deployment running the tier sweeper or decay sweep.
- Expected: the parity lock AGENTS.md declares ("a behaviour that holds only on SQLite is a latent production bug") applied to the memory pipeline.
- Actual: `TierSweeper.sweep`, `DecaySweeper.sweep`, curator phases, and the dual-vault fence run only on SQLite. The tier sweeper's crash-between test (tests/memory/test_tier_sweeper_p009.py:302-329) proves the ordering discipline on one engine only.
- Impact: dialect-sensitive SQL inside these sweeps (e.g. `to_iso` timestamps, ON CONFLICT clauses) is unproven on the server substrate.
- Recommended fix: parametrize the tier-sweeper and decay suites over the existing `postgres` fixture the way `tests/storage/test_graph.py:24-31` parametrizes backends.
- Missing test: `@pytest.mark.requires_postgres` twin of `TestCrashBetween` and one decay-sweep parity test.

### [F-21-07] Structural source assertions: annotation-string pins and AST call-wiring proofs (enumerated per checklist item 2)
- Severity: Medium
- Confidence: confirmed
- Category: testing
- Component: tests/memory/test_touch_unification.py (and siblings, listed)
- Location: tests/memory/test_touch_unification.py:42-48 (`inspect.signature` asserts `params["db"].annotation == "RelationalBackend | None"` and `"list[str]"` as *strings*), :51-53 (exactly one definition of `touch_recalled` under src, pinned to a file path), :86-98 (AST walk asserting 4 consumer files import-and-call the helper)
- Root cause: deliberate "structural lock" (T05) against the historical four-drifted-copies layout; the file documents the intent. But the annotation *string* equality (47-48) and the file-path pin (53) prove nothing about behavior and break on any rewording/move.
- Expected: a structural lock asserts the invariant (one definition, all recall surfaces touch through it); incidental details (exact annotation spelling, file path) should not be pinned.
- Actual: renaming `touch.py`, or rephrasing the annotation without changing semantics, fails tests that have no behavioral content.
- Impact: refactoring friction and false-red risk; the behavioral half of the file (dedupe/no-op/redaction, 101-167) is genuinely good.
- Recommended fix: keep the definition-count and consumer-wiring locks if the team values them, drop the annotation-string equality in favor of runtime behavior.
- Missing test: n/a (this is a pin-removal, plus the existing behavior tests already cover the real contract).
- Full inventory of source-reading assertions in scope (judged): tests/memory/test_touch_unification.py:31-98 (structural, above); tests/storage/test_runtime_sql_matches_schema.py:247-248, 623-629 (scans all src SQL against the schema DDL — deliberate, powerful, every skip carries a stated reason and the skip path is itself tested, :782-828); tests/storage/test_blobstore_contract.py:258 (docstring must name the error vocabulary — documentation coupling, backed by behavioral error tests in test_blob_errors.py); tests/storage/test_schema_parity.py:29-31 (DDL lexer over the two .sql files — legitimate contract); tests/storage/test_schema_parser.py (lexer fuzz/regression — legitimate). No `inspect.getsource` substring assertions found anywhere in scope.

### [F-21-08] Concurrent-append is proven single-process only; the cross-writer race exists only as a scripted fake
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: src/paa/ledger/store.py
- Location: tests/ledger/test_store.py:153-172 (`asyncio.gather` — interleaving on one event loop, one connection); :380-525 (`_RacingConnection`/`_RacingBackend` fakes; the fake itself supplies the incumbent row, :506-525)
- Root cause: two real connections contending for one SQLite file (or two PG sessions) is not reproducible in-process, and no test spins up a second `Database` handle on the same path.
- Trigger: two PAA processes appending to one lineage (the exact scenario the fake simulates).
- Expected: at least one deliberate test with two real connections (SQLite WAL busy-timeout path) or two PG sessions under `requires_postgres`.
- Actual: none; the fake drives real `append` logic and asserts the savepoint statements (which mitigates the "both sides share a mock" trap the skill warns about — the incumbent row the fake returns is exercised through the real row mapper), but mapper-vs-server row-shape drift is only covered for the single-connection path (test_store.py:77-82).
- Impact: modest — the product is local-first single-process; the server deployment is covered by the advisory-lock design, not by a test.
- Recommended fix: one two-`Database`-handles-on-one-file append storm test.
- Missing test: `test_two_connections_append_one_lineage` (sqlite, two `Database(tmp_path/"x.db")`).

### [F-21-09] `FakeSnapshotter._contents` is a session-global mutable registry shared across every test
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: tests/conftest.py
- Location: tests/conftest.py:110-121 (`ClassVar[dict[str, bytes]]`, docstring says the sharing is deliberate; never cleared)
- Root cause: content registered by `remember()` in one test remains visible to every later test in the session.
- Trigger: any recovery test calling `restore` with a digest another test registered.
- Expected: function-scoped isolation per the project's own convention ("fixtures are function-scoped … order-independence is expected", docs/development/testing-and-quality.md:42-44).
- Actual: keyed by sha256 so cross-test *content* bleed requires a hash collision; the real cost is unbounded session memory and a shared-state pattern the codebase's own docs discourage.
- Impact: cosmetic-to-minor; noted because it is the only session-scope mutable state in the shared fixtures.
- Recommended fix: make the registry an instance attribute and use `remember_tree` before the checkpoint that needs it.
- Missing test: n/a.

### [F-21-10] The autouse `_quiet_logs` fixture globally disables stdlib warnings and never restores them
- Severity: Low
- Confidence: confirmed
- Category: testing
- Component: tests/conftest.py
- Location: tests/conftest.py:160 (`logging.disable(logging.WARNING)` in an autouse fixture, no `logging.disable(logging.NOTSET)` teardown)
- Root cause: `logging.disable` is process-global; the fixture sets it per-test but the disable persists from the first test onward for the whole run (only `PAA_TEST_VERBOSE=1` avoids ever setting it).
- Trigger: any current or future test that asserts on stdlib `logging` records below WARNING, or a library that routes structlog through stdlib.
- Expected: teardown restores the logging state, or the filter is scoped to structlog's level.
- Actual: order-independent today only because nothing in the suite asserts on stdlib log records; a future log-assertion would silently see nothing (the failure mode AGENTS.md itself calls "the quietest way to not test something").
- Impact: latent, not current.
- Recommended fix: `yield` then `logging.disable(logging.NOTSET)`.
- Missing test: n/a.

### [F-21-11] Wall-clock retry-budget assertions carry only 0.1 s of slack
- Severity: Low
- Confidence: confirmed
- Category: testing (flakiness)
- Component: tests/models/test_http_retry.py
- Location: tests/models/test_http_retry.py:276-291 (`elapsed < timeout*attempts + burn*attempts`), :313-322 (`elapsed < budget + burn + 0.1`)
- Root cause: real `time.sleep(burn)` under a mock transport plus `time.monotonic` upper bounds with 0.1 s headroom on machines the repo itself acknowledges are slow (AGENTS.md documents 6 host-dependent failures).
- Trigger: a loaded 2-CPU box or CI runner jitter.
- Expected: generous margins on wall-clock upper bounds.
- Actual: three back-to-back 0.12 s sleeps plus loop scheduling must land within 0.1 s of nominal.
- Impact: occasional false reds, not false greens.
- Recommended fix: widen to 0.5 s; keep the lower bound strict.
- Missing test: n/a.

### [F-21-12] Residual fault-injection gaps in an otherwise strong crash matrix
- Severity: Improvement
- Confidence: confirmed
- Category: testing
- Component: ledger/effects/memory/observe
- Location: see per-item
- Root cause: n/a — inventory of the skill's four crash-matrix items as actually covered, and what remains:
  - **crash-between-event-and-effect**: covered deliberately for pipeline *compensation* effects (tests/effects/test_rollback_chaos.py:117-208, kill at every reachable boundary), for the tier row-move (tests/memory/test_tier_sweeper_p009.py:302-329), and for observe calls (tests/observe/test_pipeline.py:281-293). **Missing**: a kill-point drill for the builtin pipeline's mutation-commit boundary (patch applied → `MUTATION_COMMITTED`) — the recovery resume is tested (tests/ledger/test_recovery.py:85-100) but not the exactly-once property at that boundary.
  - **recovery-twice**: covered — boot sweep idempotency (test_recovery.py:135-152, dedupe asserted by event count), sweep run twice in the chaos drill (test_rollback_chaos.py:164-165), migration re-run idempotency (tests/storage/test_tier_migration_p009.py docstring item).
  - **corrupt-ledger-tail**: covered — payload tamper (test_store.py:188-201), deletion-as-gap (203-219), torn/rolled-back tail (tests/ledger/test_recovery.py:650-683); flight-record torn-tail and tampered-tail-refusal (tests/recorder/test_record.py:157-237).
  - **concurrent-append**: single-process coverage + scripted fakes (see F-21-08).
  - Also missing: any fault drill that runs `RecoveryEngine` with the real snapshotter (see F-21-02).
- Recommended fix: add the mutation-commit kill-point test to the C6.3-style matrix.
- Missing test: as listed per item.

### [F-21-13] `test_state_survives_process_death` does not kill a process
- Severity: Nit
- Confidence: confirmed
- Category: testing (naming)
- Component: tests/ledger/test_recovery.py
- Location: tests/ledger/test_recovery.py:468-513 (the "crash" is a clean `await db1.close()` then reopen; the module docstring at :6-8 states this honestly)
- Root cause: name promises kill -9 semantics; body delivers close/reopen.
- Expected: a name matching the mechanism (e.g. `test_committed_events_survive_reopen`).
- Actual: an honest, documented simulation of power loss at the SQLite/WAL level, but "process death" would additionally lose in-memory state a `close()` does not.
- Impact: none functionally; slight over-claim in the name.
- Recommended fix: rename.
- Missing test: n/a.

## Tests inspected

- **Suites that exercise fakes instead of the real implementation**: the *only* structural case is F-21-02 (recovery × FakeSnapshotter; real implementation never composed in any test, and unwired in production). Everywhere else the fake sits at a documented boundary with the real thing covered elsewhere: FakeBlobStore in effects (real stores: test_blobstore_contract/test_blob_errors/test_s3_live), `EchoProvider`/httpx `MockTransport` in models (real provider wire-format code asserted on request bytes), `ScriptedLLMExtractor`/`_FakeEmbedder`/`_FakeVectorStore` in memory (real DB + real `NumpyVectorStore` in the e2e tests, tests/memory/test_e2e_remember_recall.py:152-210), `DryRunSandbox` in adversarial probe 6 (deliberately, to assert honesty flags). `tests/storage/test_minio_backend.py` uses a boto3 stub and says so; the live path is `test_s3_live.py` against two real servers in CI.
- **Source-string assertions**: full list in F-21-07. No `inspect.getsource` usage in scope. One `inspect.getdoc` contract check (test_blobstore_contract.py:258).
- **Over-mocked paths**: none found in scope. The mock-heavy files (models/*) use `httpx.MockTransport` so the code under test is the real request builder; `call_count` assertions are always paired with outcome assertions. The recorder and attest suites are the opposite of over-mocked (real subprocesses, real crypto).
- **Fault injection**: see F-21-12 (matrix largely covered; named gaps).
- **Hypothesis strategies**: 10 files use `@given` (ledger/replay, ledger/extension + pipeline_package + coder events, effects/spec, memory/decay, models/settings_resolution, observability/metrics + runs, storage/like). All guarantee their generated dimension except the replay property's missing payload dimension (F-21-04). No strategy merely maybe-samples its named adversarial case; `sampled_from` lists are closed vocabularies and the interesting values are included in fixed parametrize lists (e.g. NUL, `../`, case shifts in tests/effects/test_spec.py:106-124).
- **Shared state / order dependence**: FakeSnapshotter._contents (F-21-09), `_quiet_logs` (F-21-10). All `db` fixtures are per-test tmp files (tests/conftest.py:41-48, tests/storage/conftest.py:33-40); `asyncio.sleep` uses are bounded drains or explicit window lapses (test_queue.py:272-429 — 0.1-0.2 s visibility windows are timing-sensitive but assert reclaimed-not-lost); `time.sleep(30)` children are killed by their own `timeout_s` budgets (test_core.py:285, test_observer.py:268). The s3 bucket fixture is session-scoped but emptied per test with an explicit rationale (tests/storage/conftest.py:309-377).
- **Weak assertions**: no `try/except pass` in scope; no mock-called-only assertions found; `assert x is not None` occurrences (158) are all guard-narrowing before substantive assertions on the fetched object. House style asserts outcomes (event types, world state, row values), verified across the deeply-read files.
- **Skip/xfail inventory** (no `xfail` anywhere in scope — verified by rg): `importorskip("cryptography")` (tests/attest/conftest.py:14 — whole attest dir; recorder test_core.py:147,233 and tests/recorder/test_cli.py:76 [re-anchored 2026-12-13] — the Ed25519 artifacts); `importorskip("opentelemetry…")` (tests/observability/test_otlp_wire.py:50-56 — whole OTLP wire proof); `importorskip("redis")` (tests/storage/test_queue.py:696); qdrant/kuzu skipif (test_vector.py:35-41, test_graph.py:24-30); `PAA_TEST_POSTGRES_DSN` skip (tests/storage/conftest.py:51-52 + test_postgres_migrations.py:83, test_entity_normalisation_p003.py:838, test_tier_migration_p009.py, test_entity_parity.py:165); S3 env skip (tests/storage/conftest.py:182-223); `psycopg._queries` importorskip (test_errors.py:1207). Which skip disables an important path on common machines: the **OTLP wire proof** skips on the documented dev install because `paa[otel]` is not in the `dev` extra (pyproject.toml:63-96 vs 54-58) — it runs only in the CI `[all]` job; the **Redis backend behavioral suite** skips everywhere including CI (F-21-05). All skips are loud and named (reasons in the skip text), none is a silent pass.
- **Parity gaps**: SQLite-only behavioral suites: all of tests/memory (F-21-06), all of tests/ledger and tests/effects, recorder, observe (acceptable — product-default substrate; the cross-substrate contracts are covered by the PG suites). Vector: numpy+qdrant parametrized (test_vector.py:33-41) — embedded-only gap: none. Graph: sqlite+kuzu parametrized (test_graph.py:22-31). Relational: postgres covered for migrations/parity/errors/entity search — but not for fact keyword search (F-21-01) or memory behavior (F-21-06). Queue: redis never executed (F-21-05).
- **Platform gaps**: `src/paa/sandbox/_win32.py` (94 LOC) has a 375-LOC suite (tests/sandbox/test_win32.py) including live-degrade assertions on Linux — good. The inverse gap is WSL (F-21-03). No platform guards in the assigned directories; nothing in scope is Linux-only-guarded.
- **Names vs assertions**: only one over-claiming name found (F-21-13); conversely, many names *under*-promise relative to what they assert (e.g. test_router_concurrency asserts the memory bound with `==`, docstring-explained). Not a finding.
- **Does tests/adversarial/ actually attack boundaries?** Yes. It attacks real implementations with world-state assertions after every refusal — symlink jail escape with byte-compare of the outside victim (test_adversarial_probes.py:206-219), NUL-in-path (:261-271), real-git pathspec magic / `--upload-pack` / identity forgery with "nothing staged / no commit / hook did not run" checks (:300-405), GIT_*/LD_PRELOAD env family (:415-456). It does not merely rename happy paths. Its scope is the coder tool surface only; the ledger/attest adversarial surface lives in test_verify.py's tamper matrix and hostile-manifest classes (TestHostileManifestShapes, TestTheTamperMatrix) which are equally genuine.

## Cross-reference verification (wave-1..3 claims)

1. **"No PG execution of fact search"** — CONFIRMED and strengthened (F-21-01): also no dedicated tests/memory suite at all.
2. **"WSL backend untested, 33 LOC vs 409"** — CONFIRMED (F-21-03): test file is 33 LOC / one metadata assertion; the backend's pure command-assembly logic is untested.
3. **"Resume-attempt-counter untested"** — PARTIALLY REFUTED: the recovery-side attempt ceiling → `ABANDONED` is deliberately tested (tests/ledger/test_recovery.py:118-133, `max_attempts=3`, projection asserted `ABANDONED`), and the sweep-exemption regression for the tier/extension/pipeline-package lineages is tested (test_recovery_tier_phantom_p009.py, test_extension_events.py:287-320). What I could not verify inside my scope is the orchestrator-side `attempt=` threading on `EXECUTION_FAILED` (src/paa/agents/orchestrator.py:497-503) — tests/agents is outside my assignment; left under Unresolved concerns.

## Conclusions

This is an unusually strong test suite judged on the dimension this audit cares about: the deep-read files overwhelmingly drive **real implementations** (real SQLite ledger, real subprocesses, real git, real Ed25519, real httpx request bytes, real workspace filesystems) and fake only leaf collaborators at documented boundaries; assertions target outcomes and world state, not call wiring; the fault-injection discipline (Kill9 seams, injected `db.execute` crashes, torn tails, tamper matrices) is deliberate and idempotency is asserted, not hoped for. The adversarial suite genuinely attacks. The quality problems that remain are concentrated in one theme: **the suite proves several guarantees against configurations the composed product never creates** — the recovery snapshotter (F-21-02), the WSL containment tier (F-21-03), the Redis dispatch fabric (F-21-05), the server substrate for fact search and memory behavior (F-21-01, F-21-06) — and one property suite that guarantees less than its docstring claims (F-21-04). None of these is a demonstrated runtime defect; all are gaps between "the tests are green" and "the system is proven".

## Unresolved concerns

1. `src/paa/agents/orchestrator.py:497-503` reads `task.projection.attempts` when emitting `EXECUTION_FAILED`; whether the pipeline's live-projection write-back is pinned for the *failure* path (the docstring cites tests/pipelines/test_builtin.py) could not be verified without leaving my assigned suites.
2. Whether `paa[otel]` being absent from the `dev` extra is a deliberate cost trade-off (heavy extras were avoided elsewhere) or an oversight mirroring the api/s3/attest/tui pattern AGENTS.md describes fixing — the pyproject comments fix the other four and do not mention otel.
3. The residual skim-only files (largest: tests/storage/test_migrations.py 1,591; tests/memory/test_entity_resolution.py 1,182; tests/models/test_model_errors.py 1,170) received outline-level review; their docstrings and spot-reads match the house pattern, but line-level defects there cannot be ruled out.
4. Cross-module: whether any *external* entry point (CLI, daemon, ACP) constructs `RecoveryEngine` with a snapshotter — `rg` over `src/` shows exactly one construction site (runtime.py:685), but if a deployment script passes one via monkeypatching or a future wiring, F-21-02's severity drops; the finding stands for the current checkout.
