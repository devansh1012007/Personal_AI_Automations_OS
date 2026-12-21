# Wave-3 source review — W3-REV-01 (code-correctness lens, read-only)

ORCH-DIGEST:START
status: DONE
task: W3-REV-01 (independent review of the wave-3 diff `git diff 5a9cf8e4..HEAD -- src/ tests/ scripts/`)
confidence: high (all four D-item acceptances audited against code; every claim re-run or path-verified; findings carry line-exact evidence)
files_changed: 1 (this report only; zero edits to src/tests/scripts per the reviewer contract)
commits: none (report-only; no code commits reviewed-in)
tests: [RAN `.venv/bin/python -m ruff check src tests` -> All checks passed] [RAN `.venv/bin/python -m mypy src` -> Success, no issues in 315 files] [RAN `.venv/bin/python -m pytest tests/backup tests/retention tests/storage/test_queue_retention.py tests/daemon/test_retention_tick.py --tb=no` -> 134 passed] [RAN `pytest tests/ledger/test_recovery_sweep_lock.py tests/ledger/test_recovery_concurrent_writers.py tests/integration/test_recovery_single_flight.py tests/ledger/test_mandate.py` -> 70 passed] [RAN `pytest tests/runtime/test_usage_feeder.py tests/models/test_provider_usage_honesty.py tests/agents/test_adapter_usage_attestation.py tests/agents/test_child_terminal_usage_row.py tests/agents/test_budget_late_usage.py tests/thread/test_orphan_prune.py` -> 73 passed] [RAN `pytest tests/ambient/test_trigger_journal.py tests/daemon/test_intake_exactly_once.py` -> 14 passed] [RAN `.venv/bin/python scripts/drill_retention_soak.py --iterations 12 --messages 20 --sweep-every 3` -> exit 0, done=160 marks=36 ledger=24 blobs=12, CSV written] [RAN same drill with an under-window config (6 iterations) -> exit 1 with named FAILED convergence — the drill's assertion honestly fails] [RAN `pytest tests/conventions/test_import_conventions.py` -> 22 passed] [RAN `.venv/bin/python scripts/verify_code_map_refs.py` -> 11 broken refs (all wave-3 line shifts; the scheduled re-pin pass)] [RAN `PAA_HOME=/tmp/... python -m paa.cli.main backup --help` -> group + 3 commands]
needs_followup: R-W3-001 (redis requeue rewire, the one MAJOR) + the DO-NOW list below; everything else is MINOR/NIT or already register-owned
contracts_changed: none (reviewer)
ownership_violations: 0
digest_lines: 12
ORCH-DIGEST:END

## Scope and method

Reviewed the full wave-3 diff (~12.9k insertions over 56 files) commit-by-commit
(52bf056f, b509eb66, 50e38183, 5701c7b0, 3176e871/db25c454/214aeec0/9a8933b7/a9e2e7f4/f920cbe6/78d83160/293e86b0/c0d1a444, 2a69cf7a/68042e99, efbc9c3a/88eadca9/720c0ea2/95a44cde, 961ac406/6044d951, e4ad3d53) against the designs (W0-INV-06/08/09/10 read in full), D-005/D-008/D-009/D-010, all nine w3-impl reports, and the landed T-308 register
(docs/operations/2026-12-21-fault-matrix.md). Every acceptance claim below was
re-verified against the tree, not taken from the reports; commands and outcomes
are in the digest. Read-only: zero edits, zero commits, COMMS untouched.

## 1. D-item acceptance audit

### D1 — the ten fault classes

The T-308 register landed (e4ad3d53) and is accurate against the tree: **9/10
PINNED, 1 PARTIAL, 0 MISSING**.

- Class 2 (thread orphan prune, T-303): [VERIFIED src/paa/thread/engine.py:600-712, wired at :859-866] — uuid-shaped+no-record+empty-lineage deleted; record-backed never touched; the real crash window (ledger rows, no record) is *parked*, never deleted (no v1 disposal terminal state); hostile shapes (symlink/non-uuid/traversal-spelling/mode-000) pinned in tests/thread/test_orphan_prune.py (14 tests, all green in my run).
- Class 3 (T-304 + T-309): semantics pinned in tests/ledger/test_mandate.py (TestResumeAfterPolicyChange, 7 tests green); the grant-posture bound landed at `_context_for`/`_grant_bounded_mode` [VERIFIED src/paa/agents/orchestrator.py:709-780, pure fn :2454-2483]; the strict xfail was promoted to a plain BLOCKED assertion [VERIFIED tests/ledger/test_mandate.py:1051-1080]. I hand-checked the subset rule against the real `PermissionMode.granted` matrix (core/types.py `_MODE_GRANTS`): grant-AUTO/live-READ_ONLY → READ_ONLY (tightened wins); grant-READ_ONLY/live-SAFE → READ_ONLY (widening blocked); grant-LOCKDOWN/live-AUTO → LOCKDOWN (mandate preserved); equal rows (AUTO/ASK) pass through live. Correct on every pair I evaluated.
- Class 5 (T-301): store-level journaling contract now executable (tests/ambient/test_trigger_journal.py, redelivery dedup + crash-between-appends resume); daemon seams (tests/daemon/test_intake_exactly_once.py: redelivery no-op, two daemons exactly-once, restart over drained backlog, stranded claim redone). Test-only change is the right disposition — I re-verified no live dedup hole existed (queue claim/creator conditional-update/recovery dedup all pre-pinned).
- Class 6 (T-302): sweep single-flight under `lock:sweep:boot` [VERIFIED recovery.py:1270-1373]; per-lineage lease refresh; ownership-checked release; lease-loss stops with a *truthful* scanned count (`report.scanned -= len(page) - index` is arithmetically right — the sweep states the scan it did); raced-restore detection (class 7) with the post-resume checkpoint suppressed so a raced tree can never become the baseline [VERIFIED recovery.py:1655-1671, 1784-1860].
- Class 10 (T-305): 12 interruption boundaries (7 vocabulary + blobs-mid/files-mid/tables-mid/ledger-mid-txn), each asserting the sentinel fired and convergence to the reference state [VERIFIED tests/backup/test_interrupted_import.py:256-289, SPECIFICATIONS dict = 12 entries].

**Still unpinned / honest residuals:** class 1's *named* fault (kill inside
preparation — between TASK_REQUESTED and enqueue, or mid-manifest-walk) has no
direct fail-first; the produced states are pinned and the register says so with
a named owner (a future wave's tests/ledger+tests/runtime write-set). Class 6's
redis leg: see R-W3-001. D-008's ambient producer (class 5's system-level seam)
remains unbuilt — the contract is pinned so a future producer inherits it.

### D2 — export/import/verify honest

- **No secrets in payloads**: [VERIFIED tests/backup/test_no_secrets.py:66-146] — markers in attest-key.json (private half), credentials/, api-token, .env are absent from *every byte* of the set; a vault marker IS present (non-vacuous); `signing_material` is a sha256 of the public half's base64 only [VERIFIED exporter.py:410-439]; secret-shaped *rows* refuse the export at the source (`_secret_findings_for_row` over every exported table's JSONL, the attest corpus reused). Exclusion list covers attest-key/credentials/api-token/.env/workspace_restore_backups [VERIFIED manifest.py:158-164]. Residual (by design, NIT): carried *file-tree* content is not secret-scanned — a secret an operator parks under vault/ travels.
- **Interruption idempotent at every boundary**: verified above (12 cuts; journal adopted only on matching manifest sha; fresh-journal-with-no-phase residue is deleted on refusal; `ledger-batch-k` counts committed batches; the prefix invariant counts `start + inserted` — the predecessor's double-count defect is genuinely fixed [VERIFIED importer.py:630-672]). Concurrency: flock (LOCK_EX|LOCK_NB, never deleted) + O_EXCL journal; two imports → one refusal, one import [VERIFIED tests/backup/test_import.py:326-342]; the lock precedes the journal, and the journal is opened *after* payload verification (defect 2.2 fixed).
- **SQLite backup-API snapshot correctness**: [VERIFIED exporter.py:150-168] read-only source connection + `backup()`; tables read from the snapshot (mutually consistent by construction); boundary = max sequence_id; blobs after tables (causal-after rule). Under-writes pinned for real (a second-connection appender during a threaded export; exported set is a verifying prefix, boundary = max exported seq) [VERIFIED tests/backup/test_export.py:159-227].
- Atomic publish by staging-sibling rename (refusal leaves nothing shippable) [VERIFIED exporter.py:457-464]; substrate gates fail-closed (postgres/S3 named refusals); exit-code split (1 = verification, 2 = caller-input) ordered correctly in cli/backup.py (subclass matched before base).

### D3 — the ledger is never pruned; deletion gated; dry-run honest; bounded growth

- **Ledger never pruned: VERIFIED.** Zero `DELETE FROM system_state_ledger` anywhere in src/ or scripts/ (I re-ran the full DELETE map: the complete delete set is queue_locks, queue_messages, relationships, recovery_marks, execution_runs, active_facts, marketplace_packages, system_state_snapshots — the ledger is absent). The sweeper's only ledger SQL is the census SELECT [VERIFIED sweeper.py:113-116, 585-600]; the retention docstring states the policy; `test_ledger_census_reports_and_ledger_survives` pins it; the soak drill asserts `ledger == 2*iterations` (linear, never pruned) — held in my own drill run.
- **Content deletion blocked while referenced: enforced at the GC.** Census = cold_lake_signals.blob_uri + artifacts blob_uri + sha256_checksum + ledger blobbed-payload stubs (LIKE-prefiltered, the house rule); double census bracketing deletes; per-blob re-check immediately before the delete; `cas.delete` benign-False; default `cold_lake_gc="off"` [VERIFIED sweeper.py:466-537]. I traced every home-CAS consumer to confirm the census is complete: attest/observe/record bundles use their own CAS roots (attest/bundle.py:719 `ContentAddressedStore(out_dir)` — never the home lake), so the GC cannot orphan signed evidence; other get_blob_store callers flow through SignalRepository (signals rows) or the recovery blob_store (ledger stubs) — both censused. **The backup-blob interlock is D-005's coordination-only ruling implemented as census-superset + GC-off default — there is no lease on an in-flight export, and the exporter does not translate a mid-export NotFound into INV-09's promised "named refusal with a re-run message" (R-W3-002).** Nothing corrupts (staging is discarded); this is crash-polish, not a hole.
- **Dry-run honest**: dry==wet preview pinned; dry leaves every row in place; GC dry-run reports unreferenced without deleting; first-tick forced preview in the daemon (`_retention_preview_done`); vacuum skipped in dry-run. All green in my suite runs.
- **Bounded growth evidenced**: the soak drill is real and honest — my run converged (done=160 within window, marks=36=3/lineage, ledger=24=2/iter, blobs=12, db deceleration) and, usefully, an under-window config *fails loudly with exit 1* (the assertion machinery is not decorative). Bounded-growth tests include the unbounded control leg.

### D4 — usage/cost truth; no double-count

- The feeder: `RouterModelAdapter.complete_structured` switches to `complete_structured_with_usage` and forwards the surfaced `TurnUsage` to `TurnUsageRecorder` exactly once at the call site [VERIFIED runtime.py:182-220]; the run door attaches/detaches the estimator per driven run (finally closes it on the failure path) [VERIFIED runtime.py:720-775]. The router's own `ProviderUsage` aggregate is fed from the same `StructuredTurn` inside the router — one call site feeds two disjoint consumers (per-run estimator vs per-provider aggregate); no path re-feeds a turn. `record_usage` now has exactly one production feed (the runtime recorder) — the recorder *proxy*'s own `record_usage` still has zero, so no second feed exists anywhere. No double-count by construction, and the echo-provider two-identical-samples-are-two-calls pin blocks a content-digest "fix" that would undercount.
- Wave-2 settle semantics preserved: the orchestrator diff does not touch the settle; `_attested_usage_steps` reads the typed field first — the adapters' new `InvocationUsage(provenance="unavailable")` converts to `None` (unknown → reservation charged), byte-identical to the pre-field behavior, and pinned (tests/agents/test_budget_late_usage.py: late-known-changes-nothing, redelivery idempotent, reservation-is-the-bound — all green in my run).
- `SUBAGENT_CHILD_USAGE_LATE` semantics: late usage after settle **does not re-open the settle** (settle-once, pinned) and is *intended* to journal as an evidence-only correction row — the member + payload doc rows + discriminator design landed in core/types.py, but **no code emits it** (grep over src: only types.py + tests) and replay.py's `_NO_PHASE_CHANGE` does not claim it, so a journaled row would ride the unknown_events path with a per-row warning. Both are recorded needs_followup in W3-IMPL-09 and verified real (R-W3-005). The per-child terminal row's additive `usage` key renders the attestation verbatim (never a derived number) [VERIFIED orchestrator.py:2047-2057, 2795-2815].

## 2. Band-aid hunt

No swallowed-exception band-aids found: every broad `except` in the new code is
the repo's documented degrade pattern with a counted/logged outcome (sweeper
per-domain errors+1; daemon retention tick's own try; recovery's
lease-unavailable warning; the thread sweep's park-not-delete). No sleeps mask
races: the sweep-lock and concurrent-writer tests are SQL-state-driven; the
intake tests' sleeps are bounded condition polls plus a post-condition
stability window (documented in situ). No tests were weakened: the only two
modified test files carry single-line import re-formats
(tests/agents/test_policy.py:1, tests/ledger/test_mandate.py:1 deletion each —
verified). No TODO/FIXME/pass/type-ignore additions in the diff. The T-307
process slip (an accidental `git checkout --` of the agent's own three files,
re-applied by hand and re-verified) is honestly disclosed in its report and
reached no commit. Two stale-docstring sentences remain (R-W3-006,
R-W3-008).

## 3. Concurrency

- **Sweep lock staleness/crash**: TTL 120 s evaluated at acquire (lazy expiry — a dead holder's row frees on the next acquire); refresh before every lineage refuses a lapsed lease (cannot resurrect/steal); release is ownership-checked so a lapsed-and-retaken lease is never deleted by its old holder [VERIFIED sqlite_backend.py:578-652]. Mid-sweep lease loss stops the sweep honestly with the truthful scanned count and `lease_lost=True`.
- **CLI vs daemon**: the loser never waits — `skipped_reason` names the holder, the boot proceeds; runtime.py logs `boot_sweep_deferred` [VERIFIED runtime.py:981-993]. Lease unavailable (minimal install) degrades loudly, never silently.
- **Queue purge vs concurrent readers**: purges target `status='done'`/`'dead'` only — never the `ready`/`claimed` rows claimants read; statements are LIMIT-bounded subqueries with a deterministic (completed_at, id) cut; dead purge selects ids *before* deleting (audit trail = WARNING per id) and re-states the predicates at the delete [VERIFIED sqlite_backend.py:468-520]. NULL completed_at rows are never purged (conservative). Delayed sqlite messages are `ready`+`visible_after` — correctly counted as live by the requeue probes.
- **Importer flock/journal under interleaving**: lock before journal; payload verified before *either*; fresh journal + no phase marked → journal deleted on refusal; matching journal adopted as resume; foreign journal refused by manifest sha; concurrent imports deterministically one-winner (flock is per open-file-description — same-process and cross-process contention both hold).
- **Redis requeue scan**: paginated XRANGE with inclusive-cursor skip + delayed-side-table walk — bounded, cold-path; dead letters never live-block. Residual: R-W3-001 (the probe is not wired at the recovery call site).

## 4. Security

- Backup payload: no credential paths travel (verified above); hostile archive handling is real — `safe_relative_path` refuses absolute/`..`/control chars/4096+ [VERIFIED manifest.py:281-301]; caps on manifest bytes/list entries/rows/JSONL line; duplicate digests with contradictory sizes refused; unknown tables carried-not-imported; the ledger chain is *recomputed* (real `compute_event_digest`), so an edited-rows-and-rehashed-manifest set still fails. BLOB and file-tree *content* is never executed or parsed by the importer beyond digest verification. `os.replace` publish; `O_EXCL` journal; 0o600 lock file.
- Residuals: R-W3-002 (mid-export blob-vanish traceback), R-W3-003 (memory before the 5M-row cap on a hostile well-formed set), R-W3-004 (out_dir inside a carried root self-includes the staging sibling mid-walk — surprising, not corrupting), R-W3-010 (a symlinked *root* is followed; only inner symlinks are skipped/counted).

## 5. AGENTS.md conventions

Import-conventions lock: 22 passed (the inherited TYPE_CHECKING violation in
sweeper.py was genuinely hoisted to runtime imports — root-cause, not
classified). mypy strict: 0 issues in 315 files. ruff: clean across src+tests.
`class X(str, enum.Enum)` style held (additive member only). Docstrings carry
RFC/ADR rationale throughout the new modules (recovery, sweeper, backup
package, adapters). The docs-lock/CODE_MAP/status re-pin debt (17 blank
citations + 11 CODE_MAP refs + 2 convention test failures) is the scheduled
wave-close improve pass — verified attributable to wave-3 line shifts only, and
per instruction NOT flagged as a finding.

## 6. Recorded NEEDs/deferrals — real gaps or already fixed?

| NEED (from reports) | Verified state |
|---|---|
| recovery.py 1-line `requeue_if_absent` rewire (T-306 NEED) | **REAL, unfixed** — grep: `requeue_if_absent` has zero references in recovery.py; `_requeue` still uses its own sqlite-substrate probe + unconditional enqueue (recovery.py:1958-1989) → R-W3-001 |
| cli/chat.py runtime.log rotation (INV-10 F-4) | **REAL, unfixed** — chat.py:222 still a plain append open; honestly documented as "no knob in v1" in RetentionSettings |
| replay.py `_NO_PHASE_CHANGE` claim for SUBAGENT_CHILD_USAGE_LATE | **REAL, unfixed** — the frozenset (replay.py:510-565) does not contain it; rides unknown_events with per-row warnings once emission lands → R-W3-005 |
| mandate.py docstring reverse-bound sentence | **REAL, stale** — mandate.py:53 says "not bounded by that posture today"; the bound landed (6044d951) → R-W3-006 |
| Orchestrator-side emission of SUBAGENT_CHILD_USAGE_LATE | **REAL, unfixed** — no emitter in src (contract-only) |
| RouterToolCallingModel switch + AgentResult.tokens_provenance (T-307's NOT-done list) | **REAL, unfixed** — coder-path under-count stands, as reported |
| ADR + operations runbook for paa-backup/1 (T-305 §9) | REAL — deferred; the format docstring in manifest.py is the interim documentation |
| LedgerStore.restore_event() on the store | Deliberate ownership ruling — the raw-insert door lives in importer.py with the designed semantics; reasonable |
| T-308 register | **LANDED** (e4ad3d53) after the reports were written — accurate against the tree |

## 7. Findings

| ID | Severity | Location | Evidence → recommended fix |
|---|---|---|---|
| R-W3-001 | MAJOR | src/paa/ledger/recovery.py:1958-1989 (vs src/paa/storage/queue/base.py:287) | The redis topology's *sequential* requeue dedup is unwired: `_lineage_has_live_message` returns False for any non-SqliteMessageQueue requeuer, so `_requeue` unconditionally enqueues — every fresh boot on `backend_queue=redis` re-enqueues every open lineage (class 6c), guarded only by the sweep lease for the *concurrent* leg. The queue-layer primitive (`requeue_if_absent`, both backends, tested: tests/storage/test_queue_retention.py) landed but is never called; the NEED is real. Fix: the one-line call-site rewire (also deletes the engine's substrate probe) — one `ledger/recovery.py` owner, next wave or wave-close improve pass. |
| R-W3-002 | MINOR | src/paa/backup/exporter.py:280-297 | A blob that vanishes mid-export (GC race, the D3/backup interlock) raises an unhandled `NotFound` out of `export_backup`; cli/backup.py catches BackupRefusal/BackupVerificationError/OSError only → operator sees a traceback, not INV-09 §5's designed "named refusal with a re-run message". Staging is discarded (nothing shippable left), so severity is polish, not corruption. Fix: catch NotFound in `_write_blob` → BackupRefusal naming the digest + re-run advice. |
| R-W3-003 | MINOR | src/paa/backup/verifier.py:100-131; importer.py:560-568 | `read_jsonl_rows` materializes whole JSONL files as parsed dicts (the ledger twice: verify pass + restore pass). Per-line bounds hold, but the row *set* is unbounded in memory; MAX_TABLE_ROWS=5M caps the manifest, not RAM — a hostile well-formed 5M-row set OOMs before the cap trips. Fix (later): a streaming/iterating reader with a running row cap. |
| R-W3-004 | MINOR | src/paa/backup/exporter.py:447-482 | No guard on `out_dir` placed inside a carried tree root (e.g. `~/.paa/vault/backups/`): the files walk then sees the staging sibling `paa-backup-export-*` mid-write and the published set contains a partial self-copy under `files/vault/...` (manifest-honest but surprising and walk-racy). Fix: refuse an out_dir under `settings.home` (or at least under any FILE_TREE_ROOTS/WORKSPACE_ROOT). |
| R-W3-005 | MINOR | src/paa/ledger/replay.py:510-565 + src/paa/core/types.py:472-518 | SUBAGENT_CHILD_USAGE_LATE is neither in `_NO_PHASE_CHANGE` nor emitted by any production code — the late-usage correction row is contract-only (member + doc rows + discriminator design + tests). Both halves are honest needs_followup in W3-IMPL-09 and verified real. Fix: one frozenset line at replay.py:510 + the orchestrator-owner emission site (design already written in types.py's doc rows). |
| R-W3-006 | MINOR | src/paa/ledger/mandate.py:50-55 | The class-3 docstring's reverse-bound sentence ("is not bounded by that posture today — the run context mint owns that seam") is stale: the bound landed at that exact seam (6044d951) and the strict xfail was promoted. Fix: one-paragraph docstring update for the mandate.py owner; fold into the wave-close improve pass. |
| R-W3-007 | MINOR | src/paa/cli/chat.py:222 (INV-10 F-4) | runtime.log is still a plain append open, no rotation; the retention work honestly documents "no knob in v1" rather than shipping a dead knob (the right call). Fix (later, cli owner): RotatingFileHandler at the single open point + the two proposed knobs. |
| R-W3-008 | NIT | src/paa/agents/orchestrator.py:2870 (`_attested_usage_steps` docstring) | Stale clause: "the external children (ACP and command — their adoption is deferred to T-307)" — T-307 landed the adoption; behavior is correct (typed field read first; unavailable → None; pinned). Fix: reword to "landed in T-307; the bridge serves pre-field results only". |
| R-W3-009 | NIT | tests/backup/test_no_secrets.py (design-level) | Carried file-tree *content* is not secret-scanned (by-path + row-shape only, matching INV-09's design) — a secret parked under vault/ or sessions/ travels. Not a regression vs design; worth one line in the eventual backup ADR. |
| R-W3-010 | NIT | src/paa/backup/exporter.py:332-344 | `_iter_tree_files` skips/count *inner* symlinks, but a symlinked *root* (e.g. `workspaces` itself) is followed (`is_dir()`/`rglob` follow it). Operator-controlled input; fix = an `is_symlink()` check on the root before the walk. |
| R-W3-011 | NIT | tests/daemon/test_intake_exactly_once.py:150-163 | `_wait_for` budget widened 10 s→30 s for shared-machine load, rationale in the docstring; condition-polling budget, not assertion weakening; the pre-existing drain_e2e waits were left untouched. No action. |

No BLOCKER findings. One MAJOR (R-W3-001), five MINOR (002-007 + 008 borderline), four NIT.

## 8. Optimization list

- **DO NOW**: R-W3-001 rewire (`_requeue` → `queue.requeue_if_absent`) — one line + protocol shape, closes class 6c on the redis topology, deletes a duplicated probe; the primitive is landed and tested.
- **DO NOW**: R-W3-002 NotFound→BackupRefusal in `_write_blob` (three lines + one test); R-W3-006 + R-W3-008 stale docstrings (docs-only; the wave-close improve pass already has the file-set).
- **DO LATER**: R-W3-005 (`_NO_PHASE_CHANGE` claim + orchestrator emission — orchestrator owner; the discriminator/payload contract is already written); R-W3-007 chat.py rotation (cli owner + the two knobs); R-W3-004 out_dir guard; R-W3-003 streaming JSONL reader; class-1 kill-inside-preparation fail-first (register-owned, next wave's write-set).
- **NOT WORTH IT**: redis dead-purge `<=` vs sqlite `<` millisecond edge on a synthetic entry id (T-306's own note); per-file secret scan of carried trees (R-W3-009 — document instead); Postgres lease-lane drill (no server in this sandbox; the DDL exists in both schemas and the lock class is documented cross-engine); re-running the drain_e2e wait budget (no reproducible failure).

## 9. What I did NOT verify

- The full `tests/` gate (orchestrator's job; I ran ~360 scoped tests across the wave's new suites, all green, plus ruff/mypy/conventions import-lock).
- Postgres lane, docker/win32 sandbox lanes, a live Redis server (the redis leg is driven against the recording fake client — the shipped test tradition); a real multi-*process* sweep drill (both "processes" are tasks on one loop; cross-process claims rest on the substrate's documented write serialisation, same as every sibling's evidence).
- The exporter's snapshot under a real `paa serve` daemon (the pinned second-connection WAL writer is the same mechanism).
- The T-308 register's 83 citations individually (I verified its coverage table + class 1/5/6 entries in depth; its conventions-lock claim was spot-checked).
- Wave-3 bookkeeping in 01-work-ledger.md (task table rows still read "pending" for T-301..T-307 and lack T-309 — orchestrator-owned, noted, not a finding).

## Work log

- [2026-12-21] Read STANDING-ORDERS, ledger (D-005/008/009/010), all nine w3-impl reports, W0-INV-06/08/09/10, the T-308 register; extracted the wave-3 diff and reviewed every src hunk (recovery, runtime, orchestrator, retention, backup×6, queue backends, thread engine, config, daemon, models, adapters, invocation, types, cli).
- [2026-12-21] Re-verified the four D-item acceptances (§1); hunted band-aids/concurrency/security (§2-4); conventions (§5); confirmed the named NEEDs are real (§6).
- [2026-12-21] Ran the scoped verification battery (digest block) — all green; drill + conventions + CODE_MAP verifier; wrote this report. No edits to any reviewed file.
