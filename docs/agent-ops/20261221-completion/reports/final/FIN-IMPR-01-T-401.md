# FIN-IMPR-01 — final improvement pass (T-401): R-FIN-002, R-FIN-003, R-FIN-004

```text
ORCH-DIGEST:START
status: DONE
task: T-401 — land the FINAL cross-wave review's one MAJOR (R-FIN-002: the specialist
  install state was invisible to paa-backup/1 — neither exported nor excluded-with-reason)
  and its two MINORs (R-FIN-003: fault-matrix register rows 3/6/8 stale vs the in-branch
  improve commits; R-FIN-004: the import's blob-reference census narrower than the
  retention census it claims alignment with)
confidence: high (every decision re-verified against the tree before editing; both
  fail-first pins proven red under the pre-fix behavior by probe runs, not argued)
files_changed: 9 (src/paa/backup/{manifest,exporter,importer}.py;
  tests/backup/{conftest,test_no_secrets,test_specialist_state,test_blob_ref_census}.py;
  docs/operations/2026-12-21-fault-matrix.md; README.md via scripts/status.py --write)
commits: f43f5b04 (code+docs+README), this report (docs-only, follows)
gates: [RAN `.venv/bin/python -m pytest tests/backup tests/marketplace tests/conventions`
  -> 453 passed in 122.79s] [RAN `.venv/bin/python -m ruff check src tests` -> All
  checks passed] [RAN `.venv/bin/python -m mypy src` -> Success: no issues found in
  315 source files] [RAN `.venv/bin/python scripts/status.py --write` then `--check`
  -> README block matches (9,645 tests collected)] [RAN
  `.venv/bin/python scripts/verify_code_map_refs.py` -> every reference verifies, RC 0]
spot-tests: [RAN pytest tests/backup -> 93 passed] [RAN pytest tests/marketplace ->
  277 passed] [RAN pytest tests/conventions -> 83 passed] [RAN the fail-first probes
  described in §1/§3 -> both red pre-fix, RC 1]
findings: 0 open; 2 honest caveats recorded (CODE_MAP run-trail line refs; the census
  superset nuance)
top-risks: none — the format stays paa-backup/1 (additive), the no-secrets rule is
  unchanged and now provably covers the new tables, and every new behavior is pinned
digest_lines: 12
ORCH-DIGEST:END
```

## 0. Scope, method, verification posture

Read first: FINAL-REVIEW.md, STANDING-ORDERS.md, COMMS.md (last line read: the
`W3-IMPR-01 DONE` line at 20:05:30Z; the two FIN-IMPR-01 lines appended by this run at
21:02:00Z/21:15:30Z are mine). Write-set honoured: `src/paa/backup/**`,
`tests/backup/**`, `docs/operations/2026-12-21-fault-matrix.md`, `README.md` (via the
status script only), this report. Two COMMS.md lines were appended per the standing
orders' communication protocol (START + DONE) — the same operation every agent in this
run performed; disclosed here because the brief's write-set enumeration names files,
while the COMMS protocol mandates the append. Nothing else outside the write-set was
touched [RAN `git status` -> only write-set files + this report + the two new test
files, all committed].

Ground truth re-verified before each edit: the specialist modules
(`specialist_installer.py`, `specialist_registry.py` — the evidence-table DDL with
`package_digest` in DDL position, the guarded `ALTER` for legacy tables, the
revocation store DDL, `ensure_tables`, `record_for_package`, `StagedTreeDigests`),
the archive writer (`storage/coldlake/artifacts.py:111-169` — one CAS ref feeds
`sha256_checksum`, `size_bytes` and `blob_uri`), the quarantine writer
(`memory/creator.py:2006-2037` — inline `payload_content`, `blob_uri` NULL, a content
hash that is no CAS address), the retention census (`retention/sweeper.py:468-501`),
and the three improve commits (ea7f4f39, 742fd586, 961ac406).

## 1. R-FIN-002 (MAJOR) — the specialist install state now travels

**The ruling applied: CARRY.** The two tables are operator state, not derived — the
DB row *is* the record of a gate-passed install, and the revocation store is
audit/trust history (a revoked digest must stay revoked after a restore; the FINAL
review named the un-revocation-after-restore consequence explicitly).

### What changed, file by file

- `src/paa/backup/manifest.py`
  - `EXPORTED_TABLES` gains `marketplace_specialist_packages` and
    `marketplace_specialist_revocations` (free tables, after the marketplace
    siblings; FK-free plain TEXT rows). **Format stays `paa-backup/1`** — read the
    module's own versioning rule before deciding: "Additive changes only within
    ``/1``: a new field must be optional and a consumer must survive encountering
    it" [VERIFIED src/paa/backup/manifest.py:13-17 pre-edit]. New table entries are
    new members of an existing list, not new fields: an older reader parses them
    into `unknown_tables` and skips them non-fatally — the exact path its parser
    already had [VERIFIED parse_manifest's unknown-tables collection], and a newer
    reader restores them. No shape change, so no `/2`.
  - `FILE_TREE_ROOTS` gains `"specialists/installed"` — the precise sub-root the
    installer's own layout constant names [VERIFIED
    src/paa/marketplace/specialist_installer.py:227], mirroring the existing
    `"skills/installed"` entry: the rows resolve *into* that tree, so carrying rows
    without bytes would restore evidence that cannot execute. (`specialists/` holds
    nothing else today — only `installed/` exists anywhere in the tree [RAN rg ->
    the three sites, all `specialists/installed`].)
  - Module docstring: the "What travels" section documents the CARRY ruling, the
    additive-within-/1 reasoning, and the no-secrets posture for the rows (publisher
    *public* keys and signatures are evidence material, the same posture
    `marketplace_trusted_keys.public_key` already travels with; the row scan
    applies to them exactly as to every other row).
- `src/paa/backup/exporter.py`
  - New `_ensure_module_owned_tables(snapshot_path, home)`: the owning module's own
    public `SpecialistInstallRegistry(...).ensure_tables()` run **on the snapshot
    copy** (never the live DB) before the table pass. Why needed: a home whose
    specialist wiring never ran has no such tables (they live in no shared schema
    file), and the table pass reads exactly `EXPORTED_TABLES` — without the ensure,
    every pre-specialist home (including the backup suite's own seeded fixture)
    would crash the export at `SELECT * FROM marketplace_specialist_packages`.
    With it, the manifest always names both tables, honestly at zero rows. DDL comes
    from its one owner; nothing is restated here.
- `src/paa/backup/importer.py`
  - `_ensure_module_owned_tables(settings)` — same ensure, on the *target*, run
    inside the lock/journal block **before** `_gate_empty_install` counts the
    exported set (a fresh target has only the shared schema; the gate's `SELECT
    COUNT(*)` and `_table_columns`' `PRAGMA` read would crash rather than answer).
    Idempotent on every resume; a refusal after it leaves two empty tables — the
    state a boot would create anyway, never import state (docstring says so).
  - `_PK_BY_TABLE` gains `"marketplace_specialist_packages": "id"` and
    `"marketplace_specialist_revocations": "package_digest"` (both PKs of their
    DDL).
  - `_table_columns`/`_columns_agree`: exact order for shared-schema tables;
    **name-set** equality for the two module-owned tables — the owner's guarded
    `ALTER ... ADD COLUMN package_digest` appends the digest *last* on a legacy
    table while a fresh create places it in DDL position, so order is an upgrade
    artifact, not the contract, and the INSERT reads columns by name either way.
    Without this rule a legacy-shaped source would be refused against a fresh
    target on column order alone.
  - Empty-install gate and file-tree restore need no code change: the gate already
    counts `EXPORTED_TABLES` and walks `FILE_TREE_ROOTS`, so the new members are
    covered by the constants.
- `tests/backup/conftest.py` — `reset_to_booted_empty` also wipes `specialists/`
  (the import gate now treats that tree as user data); the seeded artifact row
  became production-shaped (see §3 — one CAS ref feeds uri, checksum and size,
  exactly as `ArtifactArchive.archive` writes them).

### The pinning tests (fail-first, per the brief's exact recipe)

`tests/backup/test_specialist_state.py` — the marketplace suite's own fixtures
(real Ed25519 keypair, the real five-gate `SpecialistInstaller`, the real staging
layout, a real revocation via the registry):

- **install → export → wipe → import into a fresh home → resolve:** the evidence
  row, the revocation and the tree all survive *and resolve* — `record_for_package`
  answers post-restore with the right declaration/manifest id/install root/gate
  evidence; the tree files come back byte-exact; `StagedTreeDigests` recomputes the
  approved content digest over the restored bytes; `is_revoked` still answers
  revoked; the trust-boundary verdict is `known and revoked` (the row the gates
  passed, still revoked after the machine change — the audit/trust continuity the
  MAJOR was about).
- **the other direction:** a home without specialists exports both tables at zero
  rows and the import creates them — a later boot consults an install history that
  is empty rather than absent.
- **the contract pins:** both tables in `EXPORTED_TABLES` (and in *neither* excluded
  set), `"specialists/installed"` in `FILE_TREE_ROOTS` — the pin the FINAL review
  called circular before (test_export asserted `set(manifest["tables"]) ==
  set(EXPORTED_TABLES)` while nothing asserted the specialist tables belonged to
  either set).

**Fail-first proven by probe, not argued** [RAN a monkeypatched run with the two
tables removed from `EXPORTED_TABLES`/`FILE_TREE_ROOTS` and the importer's PK entries
dropped -> the pinning test fails at its first assertion, `KeyError:
'marketplace_specialist_packages'`, RC 1 — the state never traveled].

### The no-secrets rule — preserved, verified, extended

- The exporter's per-row secret-shape scan runs over every JSONL line of every
  exported table [VERIFIED `_write_table` → `_secret_findings_for_row`], so the new
  tables are covered with zero code change; the corpus is high-confidence shapes
  (AWS/OpenAI/GitHub/Slack tokens, PEM private-key blocks, `KEY=…` assignments)
  [VERIFIED src/paa/attest/bundle.py:105-118], none of which public-key/signature
  base64 trips. The clean install → export in the pinning test *is* the verification
  (a tripping scan would refuse the export and fail the test).
- `tests/backup/test_no_secrets.py` gained the extension the brief asked for: a
  specialist evidence row carrying an AWS-key shape in `install_evidence` refuses
  the export with the same "secret-looking material" sentence — the new tables get
  no exemption, and the rows' honest fields are documented in the test docstring as
  evidence material, not credentials.

## 2. R-FIN-003 (MINOR) — the fault-matrix register rows 3/6/8

`docs/operations/2026-12-21-fault-matrix.md`, updated to the ground truth with the
register's own citation conventions (single-line `path:line` backticked refs, short
SHA + task tags in the commits cells; every citation re-read against the tree):

- **Class 3** — the stale `mandate.py:51` docstring sentence landed at **742fd586**
  (the docstring now states the reverse bound and points at the promoted pin
  [VERIFIED src/paa/ledger/mandate.py:51-61]). Residual row: retired to "none"; the
  commits cell gains `742fd586 (T-311 mandate docstring truth)`.
- **Class 6** — the redis requeue rewire landed at **ea7f4f39** (R-W3-001):
  `_requeue` calls `queue.requeue_if_absent` through the guarded attribute read
  [VERIFIED src/paa/ledger/recovery.py:1932, call at :1984-1987], the substrate-local
  probe deleted, pinned by `tests/ledger/test_recovery_requeue_wiring.py` (4 tests
  [RAN pytest -> 4 collected, suite green in-branch]). The residual row now records
  the landing and retires the NEED; the "Postgres lane unverified in this sandbox"
  caveat stays. The coverage row/cells gained the pin suite and the commit.
- **Class 8** — the fold claim landed at **742fd586**:
  `_NO_PHASE_CHANGE` claims `SUBAGENT_CHILD_USAGE_LATE` [VERIFIED
  src/paa/ledger/replay.py:571], pinned by `tests/ledger/test_replay_usage_late.py`
  (3 tests [RAN pytest -> 3 collected]). The residual row now says exactly what
  remains and what does not: **no emission site for the USAGE_LATE row yet** — true,
  and honestly stated where the contract lives [VERIFIED
  src/paa/core/types.py:497-511 names the emission site as the orchestrator owner's;
  src/paa/ledger/replay.py:560-565 states the member is contract-only until an
  emitter lands]. The usage-feeder truth (commit 961ac406) was already recorded in
  the register and verified [RAN git show --stat 961ac406].
- Class 1's PARTIAL row untouched, per the review's explicit instruction.

## 3. R-FIN-004 (MINOR) — the import census carries the checksum leg

`src/paa/backup/importer.py` `_verify_restored` now runs the third leg the retention
census has: `cold_lake_artifacts_archive.sha256_checksum`, with **two guards the
sweeper does not need at a report door** (there the finding flips `report.ok` /
CLI exit 1; at the GC it is mere conservatism):

1. *hex64 shape* — a checksum-shaped value that is not a hex64 digest (foreign
   algorithm, case-folded hash) is not a CAS address; skipped, not reported. The
   FINAL review asked for exactly this guard ("one guard").
2. *inline rows* — found while verifying against the real writers: the
   malformed-signal quarantine writer [VERIFIED src/paa/memory/creator.py:2006-2037]
   archives the payload INLINE (`payload_content` holds the bytes, `blob_uri` NULL)
   and hashes that content — a hex64 digest naming no blob. The leg therefore
   selects rows `WHERE blob_uri IS NULL AND payload_content IS NULL` — the review's
   exact scenario ("pins its blob only by checksum, blob_uri never populated") —
   and never demands a blob for inline rows. Without this second guard every real
   home with quarantined signals would have failed its restore report.

The shape predicate is one source of truth: a new public `is_hex64_digest` on
`manifest.py` (the module that owns the `_HEX64` rule), consumed by the importer —
no regex duplication, no private cross-module import (R-FIN-005's direction
respected).

**Fail-first proven by probe** [RAN a monkeypatched run with the checksum leg
disabled (the guard skipping the hex64 value = the pre-fix loop shape) -> the flag
test fails with `missing_blob_refs == []`, RC 1]. The tests
(`tests/backup/test_blob_ref_census.py`): the absent-checksum row is flagged and
`report.ok` goes False; a non-hex64 64-char checksum is skipped; an inline
quarantine-shaped row demands no blob.

**Consequential seed fix (disclosed):** the backup suite's seeded artifact row
carried `sha256_checksum = sha256("artifact body")` while `blob_uri` named the
signal's blob — a shape no production writer produces (the archive writer sets
checksum, size and uri from the one CAS ref [VERIFIED
src/paa/storage/coldlake/artifacts.py:163-166]) and one the widened census rightly
flags. The seed is now production-shaped: one CAS ref feeds uri, checksum and size.
Blast radius: zero pinned counts changed (the row shares the signal's blob, so the
set still carries one blob; every count assertion in the backup suites still passes
as-is).

**Honest nuance recorded:** the two censuses now agree on the reference *set* the
review named (the uri-less row can no longer slip through); the sweeper's census
remains a *superset* in the GC-safe direction (it also counts checksums of
uri-carrying and inline rows as live digests — conservative-keep, never a false
alarm). That asymmetry is the safe direction and is stated in the leg's comment.

## 4. Gates (outcome record)

| Gate | Outcome |
|---|---|
| `pytest tests/backup tests/marketplace tests/conventions -q` | **453 passed** in 122.79s [RAN] |
| `ruff check src tests` | All checks passed [RAN] |
| `mypy src` | Success: no issues found in 315 source files [RAN] |
| `scripts/status.py --write` + `--check` | README block matches (315 files, 165,433 lines, 9,645 tests collected) [RAN] |
| `scripts/verify_code_map_refs.py` | every reference verifies, RC 0 [RAN] |

Per-suite spot-runs: backup 93, marketplace 277, conventions 83 [RAN each].

## 5. Honest caveats (out-of-scope, recorded not fixed)

- **CODE_MAP.md line refs are now soft-stale** (`docs/agent-ops/CODE_MAP.md:57` cites
  `manifest.py :252`, `exporter.py :463`, `importer.py :525` etc. — my line shifts
  moved those anchors). The verifier stays green *genuinely*: its bare
  `manifest.py`/`exporter.py`/`importer.py`/`verifier.py`/`errors.py` tokens do not
  resolve (no such files at `src/paa/<name>`) and are honestly skipped as prose
  [VERIFIED by replicating the script's pairing walk]; the one resolvable token on
  that line (`src/paa/cli/backup.py`) is untouched by me. CODE_MAP is run-trail
  outside my write-set; the map's own header says each wave close re-pins it — the
  next map refresh should update those anchors.
- COMMS.md carries my two protocol lines (START/DONE) — the standing orders'
  required append, disclosed in §0.
- R-FIN-005 (the private verifier→importer imports) was NOT fixed — explicitly a
  NIT for a future cleanup wave per the review; I added no new private imports
  (my cross-module uses are public: `SpecialistInstallRegistry`, `ensure_tables`,
  `is_hex64_digest`).

## 6. Long-run test (standing orders #8)

- **Source/load 100x:** the ensure calls are idempotent `CREATE IF NOT EXISTS` +
  guarded no-op `ALTER`; the exporter runs one extra registry connection on its own
  scratch snapshot; the importer one extra connection before the gate. The
  specialist tables are two plain-TEXT rows-per-install tables (an operator's own
  install history), so table size is installs, not load.
- **Partial failure / reversal:** a refusal mid-import leaves at most the two empty
  module-owned tables (boot-shaped, documented); the journal/resume matrix still
  converges (the 12-cut interruption suite ran green with the new tables in the
  loop). Reverting the fix fails: `test_specialist_state.py` (KeyError — state never
  traveled) and `test_blob_ref_census.py` (missing_blob_refs empty) both go red.
- **Hostile input:** the new tables' names/rows traverse the manifest parser's
  shape rules and the exporter's row scan unchanged; the census leg is bounded by
  the same caps as the rest of the import.
- **Operability:** the export JSON and `paa backup verify` now name both specialist
  tables at their true row counts; an operator restoring on a clean machine keeps
  install evidence, revocation history and dispatchable bytes — and the report now
  *says so* instead of silently dropping them.
