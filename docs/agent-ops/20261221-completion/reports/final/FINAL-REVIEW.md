# FINAL-REVIEW — cross-wave integration review, run `20261221-completion` (read-only)

```text
ORCH-DIGEST:START
status: DONE (verdict: SHIP-WITH-FIXES)
task: FINAL reviewer — cross-wave integration review of `git diff 35783ab6..HEAD` excluding
  docs/agent-ops/20261221-completion/** (the run trail); read STANDING-ORDERS.md +
  01-work-ledger.md first; zero edits outside this report, zero commits
confidence: high (every finding re-verified against the tree or by command; the BLOCKER is
  proven from committed-tree contents, not inference)
files_changed: 1 (this report only)
commits: none (reviewer contract: no edits, no commits)
gates: [RAN `.venv/bin/python -m ruff check src tests` -> All checks passed] [RAN
  `.venv/bin/python -m mypy src` -> Success: no issues found in 315 source files] [RAN
  `.venv/bin/python scripts/status.py --check` -> README block matches] [RAN
  `.venv/bin/python scripts/verify_code_map_refs.py` -> every reference verifies] [RAN
  `.venv/bin/python -m pytest tests/conventions -q --tb=no` -> 83 dots, exit 0 — CAVEAT:
  green only because the working tree carries an UNCOMMITTED fix, see R-FIN-001]
spot-tests: [RAN pytest tests/backup/test_export.py tests/runtime/test_specialist_wiring.py
  -> 18 passed] [RAN pytest tests/ledger/test_recovery_sweep_lock.py
  tests/retention/test_sweeper.py tests/agents/test_child_terminal_usage_row.py -> 36 passed]
findings: 1 BLOCKER (R-FIN-001), 1 MAJOR (R-FIN-002), 2 MINOR, 3 NIT
top-risks: (1) R-FIN-001 the pushed branch's conventions gate is RED at HEAD — the wave-3
  re-pin pass committed the docs but left the PINNED_ANCHORS companion update in the working
  tree uncommitted; (2) R-FIN-002 W2's specialist tables/tree are invisible to W3's
  paa-backup/1 contract (neither exported nor excluded-with-reason)
digest_lines: 12
ORCH-DIGEST:END
```

## Scope and method

Reviewed the whole-branch diff `35783ab6..HEAD` (~20.7k insertions / 175 files) excluding
the run trail, after
`templates/STANDING-ORDERS.md` [VERIFIED docs/agent-ops/20261221-completion/templates/STANDING-ORDERS.md:1-49]
and `01-work-ledger.md` [VERIFIED docs/agent-ops/20261221-completion/01-work-ledger.md:1-86].
Focus was what per-wave reviews cannot see: W2×W3 seams (installer/backup schema +
Runtime.build area; terminal-row additive keys vs SUBAGENT_CHILD_USAGE_LATE; the three
sweeps; contract drift across queue/usage/GateSink), duplicated helpers, conventions,
test-suite seams, whole-branch gates, and the honesty audit (W1 docs vs W2/W3 delivery;
fault-matrix register vs tests on the ground — classes 3/6/8/10 spot-checked). Read-only:
zero edits outside this file, zero commits, COMMS untouched. The working tree was found
DIRTY on arrival (`tests/conventions/test_docs_references.py` modified, unstaged) —
inspected, not touched; it is the evidence behind R-FIN-001.

## 0. Whole-branch gates (outcome record)

| Gate | Outcome |
|---|---|
| `ruff check src tests` | green [RAN -> "All checks passed!"] |
| `mypy src` | green [RAN -> "Success: no issues found in 315 source files"] |
| `scripts/status.py --check` | green [RAN -> "README.md block matches the generated block"] |
| `scripts/verify_code_map_refs.py` | green [RAN -> "every reference verifies"] |
| `pytest tests/conventions -q` | 83 passed, exit 0 **on the dirty working tree only** — at HEAD as committed the load-bearing-citations pin test fails (R-FIN-001) |

## 1. Findings

### R-FIN-001 — BLOCKER — the branch's conventions gate is red at HEAD; the fix exists only as an uncommitted working-tree change

- **Where:** `tests/conventions/test_docs_references.py:131` (`PINNED_ANCHORS`), asserted
  by `test_load_bearing_citations_are_pinned_to_their_content` at
  `tests/conventions/test_docs_references.py:297-315`.
- **Evidence:** `git status` shows `modified: tests/conventions/test_docs_references.py`
  (unstaged, 5 hunks re-pinning `runtime.py:355→544`, `:465→654`, `:763→973`,
  `:793→1014`, `replay.py:589→596`). At HEAD the committed pins still expect the docs to
  cite `runtime.py:355` [VERIFIED `git show HEAD:tests/conventions/test_docs_references.py:133`],
  but the committed docs were re-pinned by 37282749 to cite `runtime.py:544`
  [VERIFIED `git show HEAD:docs/architecture/component-interactions.md:114`]. The pin test's
  first guard is `if quoted not in text: broken.append("the citation is gone; re-pin it")`
  [VERIFIED tests/conventions/test_docs_references.py:311-313] — so `pytest
  tests/conventions` fails at HEAD as committed; my green run above proves it passes only
  with the dirty file present. The wave-3 gate record claims "pytest tests/conventions
  green (full suite)" through 37282749 [VERIFIED
  docs/agent-ops/20261221-completion/gates/gate-w3-1.md:9] — true of the tree the gate ran
  on, not of the committed tree.
- **Root cause:** the wave-3 re-pin pass (37282749, finalized by ORCH after the agent
  timeout) committed the docs citations but the PINNED_ANCHORS companion table — the same
  lock's test-side pins — stayed in the working tree uncommitted.
- **Recommended fix:** commit exactly the one file (`git add --
  tests/conventions/test_docs_references.py` per the standing orders' explicit-path rule)
  with a re-pin message, then re-run `.venv/bin/python -m pytest tests/conventions -q` and
  record the clean-tree outcome. One file, zero code risk. Nothing else in the tree is
  dirty [RAN `git status` -> only this file modified].

### R-FIN-002 — MAJOR — W2's specialist install state is invisible to W3's `paa-backup/1` contract (neither exported nor excluded-with-reason)

- **Where:** `src/paa/backup/manifest.py:108` (`EXPORTED_TABLES`),
  `:128` (`DERIVED_EXCLUDED_TABLES`), `:170` (`FILE_TREE_ROOTS`).
- **Evidence:** W2 landed the DB-backed install registry — evidence table
  `marketplace_specialist_packages` (`specialist_installer.py:162`, DDL at :167), the
  additive `package_digest` column, and the module-owned revocation store
  `marketplace_specialist_revocations` (`specialist_registry.py:87`, DDL :94-100) — plus
  staged trees under `PAA_HOME/specialists/installed` (`specialist_installer.py:227`).
  W3's backup module never names any of it: grep for `specialist` across `src/paa/backup/**`
  returns nothing [RAN rg -> no matches]. The two tables are in neither `EXPORTED_TABLES`
  (which does carry the sibling `marketplace_packages` / `marketplace_trusted_keys`) nor
  `DERIVED_EXCLUDED_TABLES`; `specialists` is absent from `FILE_TREE_ROOTS` (vault/threads/
  sessions/skills/pipelines/attest/observe/record). The manifest's own docstring claims the
  excluded set is "carried verbatim into the manifest's derived block so the set is
  self-describing on a clean machine" (`manifest.py:125-127`) — a claim the silent omission
  breaks. Consequence: a backup of a home with installed specialists, restored on a clean
  machine, silently loses the install evidence rows, the staged implementation trees, and
  the *revocation history* (audit/trust state — a revoked digest is un-revoked after
  restore). Post-restore dispatch is fail-closed (gate 10 answers UNTRUSTED_PACKAGE), so
  no corruption, but the operator gets no signal at all that install state did not travel.
  No test sees it: `tests/backup/conftest.py` homes never install a specialist
  [VERIFIED tests/backup/test_export.py:46 pins only `set(manifest["tables"]) ==
  set(EXPORTED_TABLES)` — circular; test_manifest.py:275-289 pins banned/excluded pairs
  for the shared-schema tables only]. This is precisely the seam a per-wave review could
  not see: W2's reviewer reviewed before backup existed; W3's reviewer saw the specialist
  tables as W2's business.
- **Recommended fix:** decide and land one of: (a) add
  `marketplace_specialist_packages` + `marketplace_specialist_revocations` to
  `EXPORTED_TABLES` (both plain-TEXT rows; they travel fine; the manifest's
  additive-unknown-tables path already tolerates them on older readers) and add
  `specialists` to `FILE_TREE_ROOTS`; or (b) record a *deliberate* exclusion row in
  `DERIVED_EXCLUDED_TABLES` with its reason (e.g. re-installable operator state) so the
  set is self-describing again. Either way add one test exporting a home with an
  installed (and a revoked) specialist so the decision is pinned. The
  empty-install gate (`importer.py` `_QUEUE_TABLES` at :160 and the empty-home gate)
  should stay consistent with the same decision.

### R-FIN-003 — MINOR — fault-matrix register's residual rows are stale against the in-branch improve pass (understates landed work)

- **Where:** `docs/operations/2026-12-21-fault-matrix.md:195` (class 6), `:248`
  (class 8), `:116` (class 3).
- **Evidence:** class 6's residual says the redis requeue rewire is future work
  ("`recovery.py _requeue` should call `queue.requeue_if_absent` … owner: the next wave")
  — it landed in-branch at ea7f4f39 (R-W3-001) and is pinned by
  `tests/ledger/test_recovery_requeue_wiring.py` (4 tests, green)
  [VERIFIED src/paa/ledger/recovery.py:1984-1987]. Class 8's residual says
  "`ledger/replay.py`'s `_NO_PHASE_CHANGE` should claim the new
  `SUBAGENT_CHILD_USAGE_LATE` … in a future wave" — landed at 742fd586
  [VERIFIED src/paa/ledger/replay.py:571]. Class 3's residual says the
  `mandate.py:51` docstring sentence is stale — fixed in the same 742fd586
  [VERIFIED commit 742fd586 diff]. The register (e4ad3d53) predates the improve pass and
  was not refreshed at wave close; a future wave following it would redo landed work.
  (The second half of class 8's residual — no emission site for the USAGE_LATE row — is
  TRUE and honestly stated in `core/types.py:497-511` and `replay.py:560-565`.)
- **Recommended fix:** one consolidation paragraph updating the three residual rows with
  the closing commits (ea7f4f39, 742fd586); keep class 1's PARTIAL row as-is (honest —
  the kill-inside-preparation test is genuinely absent).

### R-FIN-004 — MINOR — the import's blob-reference verification is narrower than the retention census it claims alignment with

- **Where:** `src/paa/backup/importer.py:820-837` vs `src/paa/retention/sweeper.py:124-143`.
- **Evidence:** the sweeper's reference census deliberately treats
  `cold_lake_artifacts_archive.sha256_checksum` as a live CAS address ("the digest *is*
  the address", sweeper.py:127-129) and also scans blobbed ledger payload stubs; the
  importer's restore-verification checks only `cold_lake_signals.blob_uri` and
  `cold_lake_artifacts_archive.blob_uri`. An artifact row that pins its blob only by
  checksum (blob_uri never populated) whose blob is absent from the backup therefore
  survives the import's `missing_blob_refs` check unflagged — the exact hole the retention
  census was written to avoid. The exporter is not at fault (it walks every blob present),
  so this is verify-side narrowness, and the retention side is the *superset* (safe
  direction), but the interlock sentence in sweeper.py:19-23 leans on a parity that is not
  exact.
- **Recommended fix:** add `("cold_lake_artifacts_archive", "sha256_checksum")` to the
  import's reference loop (checksum-shaped values that are not hex64 digests should be
  skipped as non-CAS columns — one guard), with one fail-first test.

### R-FIN-005 — NIT — three chunked-sha256 file loops and private cross-module imports inside `paa/backup`

- **Where:** `src/paa/backup/verifier.py:80` (`_sha256_file`, `1024*1024`),
  `src/paa/backup/exporter.py:372-384` (`_copy_file`, `DEFAULT_CHUNK_SIZE`),
  `src/paa/backup/importer.py:253-260` (`restore_file` inner loop, `1 << 20`);
  `src/paa/backup/importer.py:87-95` imports `_key_availability`, `_sha256_file`,
  `_verify_blobs`, `_verify_files`, `_verify_table_files` — private names — from
  `verifier.py`.
- **Evidence:** one idiom ("stream a file in 1 MiB chunks while hashing") implemented three
  times with three spellings of the same constant. Not a copy-paste bug today (all three
  correct), but the private imports mean a rename in `verifier.py` breaks `importer.py`'s
  import line, and the constant spellings can drift.
- **Recommended fix (fast-follow):** promote the verify helpers the importer consumes to
  public names (or move the shared ones to `manifest.py`/a small `_bytes.py`), and share
  one chunked-hash helper. Verdict on the rest of the suspected duplication: NOT
  duplicated — the JSONL writer (exporter `_write_table`) vs `ledger/export.py` is a
  different contract (full rows vs consumer view); the vacuum marker
  (`retention/sweeper.py:630-659`) deliberately mirrors the reflection-marker pattern
  (`improvement/reflection.py:167-199`) and says so; the backup import journal's O_EXCL
  discipline is its own contract, not a copy of any W2 journal.

### R-FIN-006 — NIT — timing-based negative assertions in the new daemon suites

- **Where:** `tests/daemon/test_intake_exactly_once.py` (`asyncio.sleep(0.5)` "…~25
  batches…", `await asyncio.sleep(0.2)` before a no-more-effects assert),
  `tests/daemon/test_retention_tick.py` (`asyncio.sleep(0.05)`).
- **Evidence:** read from the diff hunks. Bounded, small, and fail-open only in the
  false-negative direction (they cannot produce a false failure); the run ledger already
  owns them ("tests/daemon sleep cleanup" in the wave-3 close addendum's open list
  [VERIFIED 01-work-ledger.md:85]). The `_wait_for` polling helper used elsewhere in the
  same files is the sanctioned bounded-poll pattern.
- **Recommended fix:** none this run — recorded as the ledger's own open item.

### R-FIN-007 — NIT — two parallel usage vocabularies (`TurnUsage` / `InvocationUsage`)

- **Where:** `src/paa/models/base.py` (`TurnUsage`) vs `src/paa/agents/invocation.py:98`
  (`InvocationUsage`).
- **Evidence:** both implement the same three-way honesty (known/None/unknown→`unavailable`
  or unreported) with per-seam validation; each docstring references the other
  (invocation.py:98-104 cites the TurnUsage precedent). The feeder
  (`runtime.py` `TurnUsageRecorder`) consumes `TurnUsage`; the settle
  (`orchestrator.py:2820`) consumes `InvocationUsage`. No drift found in behavior — the
  two are wired to disjoint seams. Verdict: deliberate parallel vocabulary, documented;
  acceptable. Watch-item only if a future unification is attempted: the provenance label
  exists only on the child seam.

## 2. Cross-wave integration audit — what was checked and PASSED

- **W2 installer wiring × W3 backup module (schema/DDL + Runtime.build area):** the
  additive DDL is module-owned and guarded (specialist_registry.py `ensure_tables`
  :208-242, race-safe ALTER); the schema-parity test's module-owned allowlist covers both
  tables with reasons [VERIFIED tests/storage/test_runtime_sql_matches_schema.py:106-119]
  and is honest — the shared schema files are untouched (diff over
  `src/paa/storage/relational/schema_*.sql` is empty). The one seam miss is R-FIN-002.
  `Runtime.build` ordering is sound: `_wire_specialists` (runtime.py:1354) is
  degrade-never-raise with the sync `dispose` close for the degrade arm (the dropped-
  coroutine trap W2-REV caught is fixed), the registry is closed via the closer list
  (runtime.py:481), and the backup CLI door never goes through Runtime.build at all —
  the two never contend.
- **Terminal-row additive keys × SUBAGENT_CHILD_USAGE_LATE — one coherent contract:** the
  five additive keys (`transcript_digest`, `record_run_dir`, `record_bundle_digest`,
  `usage`, legacy `usage_note`) all ride any result-bearing terminal row, honest-absent,
  from ONE emission block [VERIFIED orchestrator.py:2014-2055]; `core/types.py:461-518`'s
  doc rows match the emission exactly (order, optionality, no duplicate keys); the fold
  claims all five SUBAGENT_CHILD_* members [VERIFIED ledger/replay.py:552-576]; the
  USAGE_LATE row's payload contract (`usage`, `usage_digest`, `received_at`,
  digest-carrying discriminator) is stated once and honestly marked emitter-less.
- **InvocationUsage across adapters + settle + feeder:** internal adapter fills the typed
  field (or explicit `unavailable`), ACP and command adapters attest the explicit
  `unavailable` claim on every exit path [VERIFIED acp_adapter.py:335,
  command_adapter.py:441, internal_adapter.py:333/345/379-380]; the settle reads the typed
  field first with the legacy note-bridge gated (orchestrator.py:2820-2900). No adapter
  parses another adapter's vocabulary.
- **The three sweeps — same discipline, no divergent conventions:** C6
  `reconcile_staging` (specialist_registry.py:419-505), thread `prune_orphan_worktrees`
  (thread/engine.py:600, docstring explicitly "the discipline the C6 specialist sweep
  established"), and the retention tick (daemon.py:427-512; retention/sweeper.py) all:
  delete only provably-orphaned state (unknown never deletes — `_row_exists` None → keep;
  unreadable ledger → park), park crash-window leftovers with a named WARNING log,
  degrade-never-raise at their wiring sites, log under module-prefixed structlog event
  names, and are idempotent. Naming/log/degrade conventions match.
- **`queue.requeue_if_absent`:** defined once on the `MessageQueue` protocol with the
  deliberate-not-folded-into-enqueue rationale [VERIFIED storage/queue/base.py:287-320];
  real implementations on both backends (sqlite_backend.py:515; redis_backend.py:632 — a
  genuine paginated scan + delayed-table check, not a stub); consumed at the one call site
  that wants it via the documented getattr guard (recovery.py:1984-1987). Consistent.
- **GateSink:** defined as a `runtime_checkable` Protocol in the wire-transport module
  (rpc_host.py:725-747) with the out-of-layer implementer accepted by an isinstance pin +
  the end-to-end wiring test (tests/pipelines/test_rpc_gate_wiring.py); the
  orchestrator-side `OrchestratorGateSink` (orchestrator.py:2936) matches the protocol's
  single `open_gate(request, *, origin) -> str` shape, mints no second gate authority,
  and enforces the wire's own question bound. Consumed as defined.
- **Sweep-lock (DB lease) × importer (flock):** two lock protocols coexist on disjoint
  resources — `lock:sweep:boot` in `queue_locks` (recovery.py:1148) vs
  `state/backup-import.lock` flock (importer.py:117, never-unlinked inode discipline) —
  and cannot intersect: the importer demands an *empty* home (no daemon to contend with),
  while the exporter's snapshot is page-consistent against a live writer. No seam hole
  found; both are documented in place.
- **Config-block style:** `RetentionSettings` (config.py:911-1001) follows the house
  pattern exactly (BaseModel, `Field(default=…, ge=…)`, rationale docstrings, Literal
  posture, `retention: RetentionSettings = Field(default_factory=…)` beside its
  siblings); the vacuum marker deliberately mirrors the reflection marker (documented
  rationale for no new EventType — ADR-0008's warning). CLI registration follows the
  add_typer group pattern with the door-contract comment (cli/main.py:1868-1877); exit
  codes follow the tree's 0/1/2 door contract (cli/backup.py:28-32).
- **Honesty audit (W1 docs vs W2/W3 delivery):** no overstatement found. W1's
  ROADMAP/VISION rows are dated to the 2026-12-18 campaign and cite existing code;
  BOARD's INTEROP row forward-claims C1–C6 for this run and they landed (C7 honestly
  deferred, D-004); the master spec's §6.x rows were left as honest "status: no
  complete…" snapshots rather than back-dated completions; CODE_MAP re-pin (37282749) and
  the README status block verify green [RAN verify_code_map_refs.py / status.py --check].
  The USAGE_LATE member is claimed contract-only in three places consistently. The
  understatement direction (fault-matrix residuals, R-FIN-003) is the only drift.
- **Fault-matrix vs tests on the ground (3 classes spot-checked):** class 6 —
  `tests/ledger/test_recovery_sweep_lock.py` (8 tests) +
  `tests/integration/test_recovery_single_flight.py` (2) exist and pass [RAN 36 passed
  across sweep-lock+retention+usage-row suites]; class 10 —
  `tests/backup/test_interrupted_import.py` (12 cuts) + drill exist, suites green
  [RAN test_export 18 passed]; class 8 — `tests/agents/test_budget_late_usage.py` +
  `test_child_terminal_usage_row.py` exist and pass [RAN]. Coverage claims in the
  register's table match the tests; the register's 9/10 PINNED + class-1 PARTIAL tally is
  honest.

## 3. Verdict

**SHIP-WITH-FIXES.**

Must land before push/merge:
1. R-FIN-001 — commit the one-file PINNED_ANCHORS re-pin and re-run the conventions gate
   on the clean tree (without this, the pushed branch is red on its own gate and the
   wave-3 gate record is not reproducible).
2. R-FIN-002 — decide the specialist-state disposition for `paa-backup/1` and land it
   (either carry both module-owned tables + the `specialists/` tree, or record the
   deliberate exclusion) with one pinning test; the current silent omission contradicts
   the format's own self-describing-exclusion contract.

Should land shortly after (doc-truth + verify parity):
3. R-FIN-003 — refresh the three stale residual rows in the fault-matrix register.
4. R-FIN-004 — widen the import's blob-reference check to the checksum address.

NITs R-FIN-005..007 are recorded for a future cleanup wave; none block.

Everything else the cross-wave lens was asked to examine — terminal-row payload
coherence, InvocationUsage consumption, GateSink, requeue_if_absent, the three sweeps'
discipline, lock-protocol disjointness, conventions/config/CLI style, and the whole-branch
gates — came back clean, with the specific evidence above.
