"""The ``paa-backup/1`` importer — restore into an empty install, idempotently.

Fault class 10 (spec §6.3) is this module's spine: an import interrupted
at *any* durable boundary re-runs and converges, with no duplicate
effects. The boundary set is the one INV-09 handed to the fault matrix —
{manifest, blobs, ledger-batch-k, tables, files, rebuild, verify} — and
each phase below is one boundary, driven by one journal:

- **Verify-before-write** — the entire payload (tables, blobs, files) is
  hashed against the manifest and the ledger chain recomputed *before
  anything is written anywhere*, the journal and its lock included: a
  backup that cannot be verified is refused while the target is still
  untouched. INV-09 placed digest verification per-batch; this is the
  stronger placement — a mismatch refuses before half-restoring rather
  than after (INV-09 §4 step 3's own rule).
- **Lock** (``state/backup-import.lock``, ``flock`` held for the run):
  the concurrency gate. Two imports against one home give exactly one
  import and one named refusal; a crash releases the lock with the
  process, so a re-run is never refused by a dead predecessor. The lock
  file is deliberately never deleted — ``flock`` semantics are tied to
  the open file description, and an unlinked-while-held lock file is the
  classic race that lets a second holder in.
- **Journal** (``state/backup-import-journal.json``, created with
  ``O_EXCL``): the *identity* marker. Its identity is the backup
  manifest's own sha256 — a re-run of the *same* backup resumes; a
  *different* backup against a leftover journal is refused by name; a
  successful import deletes it, so "restored" and "interrupted" are
  always distinguishable.
- **Empty-install gate** — a fresh import refuses a home whose ledger,
  exported tables, queue tables, user-data trees or CAS blobs are
  non-empty (never a merge: two ledgers' chain heads and idempotency
  keys make merging a research problem, out of scope for v1). The
  journal is what lets an interrupted import back in — the non-emptiness
  is then *ours*, verified row by row rather than trusted. The module-owned
  specialist tables are ensured *before* the gate counts them: they live
  in no shared schema file, so a target that has only ever connected the
  shared schema does not have them yet, and the gate's count (and the
  restore's column read) would crash rather than answer. The ensure is the
  owning module's own idempotent ``ensure_tables`` — the same call a
  runtime boot makes — so the restore lands the specialist install
  evidence, the revocation store and the ``specialists/installed`` tree
  (R-FIN-002: operator state travels, and survives the restore).
- **Ledger restore** — full-row raw inserts preserving
  ``sequence_id``/``state_version``/``prev_hash``/``event_hash``/
  ``idempotency_key`` exactly. This is the raw-insert door INV-09 named
  ``LedgerStore.restore_event()``: it lives here rather than on the store
  because this module's write-set owns ``paa/backup/**`` only, and the
  semantics are the ones INV-09 specified — the store's own ``append()``
  re-seals digests and reassigns versions, which would break chain
  verification against the source's digests. Each batch is one
  transaction; inside it, the prefix invariant re-checks the ledger
  holds exactly the rows this import put there — a foreign writer (a
  live daemon) appending mid-import is a refusal, not silent
  coexistence. Re-inserting a row that exists verifies it field for
  field and skips; a collision that is not equal is a refusal.
- **Facts land ``embedding_status='pending'``** — the one deliberate
  rewrite. The source's ``indexed`` describes *its* vector store, which
  does not travel; landing it verbatim would tell this machine's drain
  the embedding exists when it does not. ``pending`` is the truth here,
  and the drain re-embeds (INV-09's ``vector:reembed-pending-facts``).
- **Rebuild** — the correlation head is replayed from the restored
  ledger through the same upsert the append transaction performs (the
  FTS index follows from entity inserts via the schema's own triggers).

Import refuses a Postgres-backed target the same way the export does:
v1 is SQLite-first, and the target's column contract is read through the
SQLite engine's own introspection.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import structlog
import zstandard

from paa.backup.errors import BackupRefusal, BackupVerificationError
from paa.backup.manifest import (
    EXPORTED_TABLES,
    FILE_TREE_ROOTS,
    LEDGER_TABLE,
    BlobEntry,
    FileEntry,
    Manifest,
    TableEntry,
    is_hex64_digest,
    load_manifest,
)
from paa.backup.verifier import (
    _key_availability,
    _require_canonical_tables,
    _sha256_file,
    _verify_blobs,
    _verify_files,
    _verify_table_files,
    read_jsonl_rows,
    verify_ledger_rows,
)
from paa.config import Settings
from paa.core.types import TERMINAL_EVENTS
from paa.ledger.store import LedgerStore
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.errors import Corrupt, NotFound
from paa.storage.relational.connection import TransactionConnection
from paa.storage.relational.database import Database

__all__ = ["ImportReport", "import_backup"]

log = structlog.get_logger(__name__)

#: Where the import journal lives, home-relative.
JOURNAL_PATH = "state/backup-import-journal.json"
JOURNAL_SCHEMA = "paa-backup-import-journal/1"

#: The advisory lock that makes "two imports, one home" one import and
#: one refusal. A persistent 0-byte file: ``flock`` is tied to the open
#: file description, so deleting it while held would let a second
#: importer lock a *new* inode and run concurrently — the one property
#: this door must never lose.
LOCK_PATH = "state/backup-import.lock"

#: Ledger rows per restore transaction — bounds one all-or-nothing unit.
DEFAULT_BATCH_SIZE = 1000

#: The one column value the import rewrites (see the module docstring).
_FACTS_TABLE = "hot_serving_active_facts"
_EMBEDDING_COLUMN = "embedding_status"
_EMBEDDING_REWRITE = "pending"

_LEDGER_INSERT_SQL = (
    "INSERT INTO system_state_ledger ("
    "sequence_id, event_id, correlation_id, session_id, causation_id, "
    "state_version, idempotency_key, attempt, discriminator, event_type, "
    "execution_mode, agent_role, allocated_worker_image, payload, prev_hash, "
    "event_hash, recorded_at) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_LEDGER_COLUMNS = (
    "sequence_id", "event_id", "correlation_id", "session_id", "causation_id",
    "state_version", "idempotency_key", "attempt", "discriminator", "event_type",
    "execution_mode", "agent_role", "allocated_worker_image", "payload",
    "prev_hash", "event_hash", "recorded_at",
)
_LEDGER_COLUMNS_SQL = ", ".join(_LEDGER_COLUMNS)

_HEAD_UPSERT_SQL = (
    "INSERT INTO system_state_correlation_head ("
    "correlation_id, session_id, latest_sequence_id, latest_state_version, "
    "latest_event_type, latest_event_hash, execution_mode, is_terminal, "
    "opened_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(correlation_id) DO UPDATE SET "
    "session_id = COALESCE(excluded.session_id, system_state_correlation_head.session_id), "
    "latest_sequence_id = excluded.latest_sequence_id, "
    "latest_state_version = excluded.latest_state_version, "
    "latest_event_type = excluded.latest_event_type, "
    "latest_event_hash = excluded.latest_event_hash, "
    "execution_mode = excluded.execution_mode, "
    "is_terminal = excluded.is_terminal, "
    "updated_at = excluded.updated_at"
)

_QUEUE_TABLES = ("queue_messages", "queue_locks")

#: The module-owned specialist tables (R-FIN-002): created by the owning
#: module's ``ensure_tables`` on both sides, never by a shared schema file.
#: Their column *order* is not part of the contract — the owner's guarded
#: ``ALTER ... ADD COLUMN package_digest`` appends the digest to tables an
#: older build created while a fresh create places it in DDL order, so the
#: name *set* is what the restore compares (the INSERT reads by name).
_MODULE_OWNED_TABLES = frozenset(
    {"marketplace_specialist_packages", "marketplace_specialist_revocations"}
)


@dataclass
class ImportReport:
    """The import's own account, and the restore-verification verdict."""

    backup_root: Path
    ledger_rows: int
    table_rows: dict[str, int]
    blobs_placed: int
    files_restored: int
    chain_problems: dict[str, list[str]]
    missing_blob_refs: list[str]
    provenance_present: list[str]
    provenance_absent: list[str]
    key_report: str
    unknown_tables: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.chain_problems and not self.missing_blob_refs


# ---------------------------------------------------------------------------
# Per-item operations — one function per boundary item, so the interruption
# tests can fail exactly one item's environment and re-run the whole door.
# ---------------------------------------------------------------------------


def place_blob(
    store: ContentAddressedStore, backup_root: Path, entry: BlobEntry
) -> bool:
    """Place one blob into the CAS, idempotently; returns whether it wrote.

    Content addressing makes this boundary trivially idempotent: if the
    object is present it is *verified* by streaming it back through the
    CAS's own digest check (a present-but-wrong blob is a refusal); if it
    is absent, the backup's frame is decompressed into ``put_stream``,
    which re-addresses the raw bytes — and the resulting address must
    equal the manifest's, or the write is refused. Both passes stream in
    chunks; no blob is ever held whole in memory.
    """
    if store.exists(entry.sha256):
        try:
            for _chunk in store.get_stream(entry.sha256):
                pass  # the CAS verifies the digest while streaming
        except Corrupt as exc:
            raise BackupRefusal(
                f"blob {entry.sha256} is present but does not verify against its "
                f"own address ({exc}) — the target install's cold lake is "
                "corrupt; refusing to trust it"
            ) from exc
        except NotFound:
            pass  # raced away between exists() and the read: fall through to place
        else:
            return False
    path = backup_root / entry.file
    with path.open("rb") as handle:
        source: Any = (
            zstandard.ZstdDecompressor().stream_reader(handle)
            if path.suffix == ".zst"
            else handle
        )
        ref = store.put_stream(source, compress=True, size=entry.size_bytes)
    if ref.sha256 != entry.sha256:
        raise BackupRefusal(
            f"blob {entry.sha256}: the CAS addressed the restored bytes as "
            f"{ref.sha256} — the backup and the store disagree"
        )
    return True


def restore_file(backup_root: Path, home: Path, entry: FileEntry) -> bool:
    """Restore one user-data file; idempotent, never an overwrite.

    A file already present with the manifest's digest is left alone (the
    crash-re-run case); a file present with a *different* digest is a
    refusal — never a silent overwrite of something the operator put
    there. The copy lands at a scratch name and is renamed into place
    only after its own digest checks out, so a torn copy never counts as
    done.
    """
    target = home / entry.path
    if target.exists():
        if target.stat().st_size == entry.size_bytes and _sha256_file(target) == entry.sha256:
            return False
        raise BackupRefusal(
            f"file {entry.path} already exists with different content — refusing "
            "to overwrite it; move it aside before importing"
        )
    source = backup_root / entry.file
    target.parent.mkdir(parents=True, exist_ok=True)
    hasher = hashlib.sha256()
    size = 0
    scratch = target.with_name(f"{target.name}.{uuid.uuid4().hex[:8]}.importing")
    try:
        with source.open("rb") as src, scratch.open("wb") as dst:
            while True:
                chunk = src.read(1 << 20)
                if not chunk:
                    break
                hasher.update(chunk)
                size += len(chunk)
                dst.write(chunk)
        if hasher.hexdigest() != entry.sha256 or size != entry.size_bytes:
            raise BackupVerificationError(
                f"file {entry.path}: copied bytes hash {hasher.hexdigest()} — "
                "the manifest names bytes the backup does not hold"
            )
        os.replace(scratch, target)
    finally:
        scratch.unlink(missing_ok=True)
    return True


def _restored_row(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """The row as the import writes it — one documented rewrite, no others."""
    if table == _FACTS_TABLE and _EMBEDDING_COLUMN in row:
        return row | {_EMBEDDING_COLUMN: _EMBEDDING_REWRITE}
    return row


def _row_values(columns: tuple[str, ...], row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(row[column] for column in columns)


_PK_BY_TABLE: dict[str, str] = {
    LEDGER_TABLE: "sequence_id",
    "cold_lake_signals": "id",
    "cold_lake_artifacts_archive": "id",
    "hot_serving_entity_index": "id",
    "hot_serving_active_facts": "id",
    "hot_serving_unresolved_buffer": "id",
    "hot_serving_relationships": "id",
    "hot_serving_sessions": "session_id",
    "hot_serving_task_workspaces_vault": "id",
    "hot_serving_agent_registry": "id",
    "hot_serving_evaluation_results": "id",
    "hot_serving_memory_registry": "domain",
    "marketplace_packages": "id",
    "marketplace_trusted_keys": "key_id",
    "marketplace_specialist_packages": "id",
    "marketplace_specialist_revocations": "package_digest",
}


def _primary_key(table: str) -> str:
    try:
        return _PK_BY_TABLE[table]
    except KeyError as exc:
        raise BackupRefusal(
            f"table {table!r} is unknown to this build's import map — carried, "
            "reported, and deliberately not imported"
        ) from exc


async def insert_row_if_absent(
    conn: TransactionConnection, table: str, columns: tuple[str, ...], row: dict[str, Any]
) -> bool:
    """Insert one row by its primary key, or verify the present one equals it.

    Runs inside the caller's transaction (one per table, so the table is
    an all-or-nothing unit). The equality check is field-for-field over
    the *restored* form (so the facts' ``embedding_status`` rewrite
    compares against the rewritten value, not the source's), and the
    insert writes that same restored form. A present-but-different row
    is a refusal — the empty gate said this table was empty, so a
    differing row means either a foreign writer or a corrupt prior
    import, and both want a name, not a merge.
    """
    pk = _primary_key(table)
    key = row[pk]
    placeholders = ", ".join("?" for _ in columns)
    select = (
        f"SELECT {', '.join(columns)} FROM {table} WHERE {pk} = ?"  # noqa: S608
    )
    existing = await _conn_fetch_one(conn, select, (key,))
    restored = _restored_row(table, row)
    if existing is not None:
        present = dict(zip(columns, tuple(existing), strict=True))
        for column in columns:
            if present[column] != restored.get(column):
                raise BackupRefusal(
                    f"table {table} row {key!r}: column {column} is "
                    f"{present[column]!r} on disk but the backup pins "
                    f"{restored.get(column)!r} — refusing to import over a "
                    "divergent row"
                )
        return False
    insert = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"  # noqa: S608
    # The table name arrives from the manifest parser's shape-validated
    # vocabulary and the columns from the target's own PRAGMA read; the
    # inserted values are the *restored* form, so the one documented
    # rewrite (facts land 'pending') applies to what is written, not just
    # to what is compared.
    await conn.execute(insert, _row_values(columns, restored))
    return True


# ---------------------------------------------------------------------------
# The lock and the journal
# ---------------------------------------------------------------------------


class _ImportLock:
    """The advisory lock that serialises imports against one home.

    ``flock`` on a persistent 0-byte file: acquired non-blocking for the
    whole run, released by process exit or the explicit close, so a
    crashed importer never leaves the door shut. The file is never
    deleted — ``flock`` is held on the open file description, and a
    lock file unlinked while held would let the next importer open a
    fresh inode and run concurrently.
    """

    def __init__(self, fd: int) -> None:
        self._fd = fd

    @classmethod
    def acquire(cls, path: Path) -> _ImportLock:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            raise BackupRefusal(
                "another import is already running against this home "
                f"(the lock {LOCK_PATH} is held); an import interrupted at a "
                "boundary re-runs and converges, but two live imports into one "
                "home is a refusal, never a race"
            ) from exc
        return cls(fd)

    def release(self) -> None:
        os.close(self._fd)


@dataclass
class _Journal:
    """The import's durable position marker.

    ``fresh`` marks a journal this run created: if the import fails
    before any boundary is marked, the journal is removed so the target
    carries no residue of a refused import. A journal with marked phases
    survives failures — it is the resume marker fault class 10 re-runs.
    """

    path: Path
    manifest_sha256: str
    phases: dict[str, Any]
    fresh: bool

    @classmethod
    def open_or_refuse(cls, path: Path, manifest: Manifest) -> _Journal:
        """Create the journal (fresh import) or adopt a matching one.

        ``O_EXCL`` is the identity gate: a leftover journal from a
        *different* backup is refused by name — its outcome is unknown
        and this import will not run over it. A matching journal is
        adopted as a resume.
        """
        payload = json.dumps(
            {
                "schema": JOURNAL_SCHEMA,
                "manifest_sha256": manifest.manifest_sha256,
                "phases": {},
            }
        ).encode("utf-8")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            existing = cls._read(path)
            if existing["manifest_sha256"] != manifest.manifest_sha256:
                raise BackupRefusal(
                    f"an import from a different backup is recorded at {path} — "
                    "its outcome is unknown and this import refuses to run over "
                    "it; finish or clear that import first"
                ) from None
            return cls(
                path=path,
                manifest_sha256=manifest.manifest_sha256,
                phases=dict(existing["phases"]),
                fresh=False,
            )
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        return cls(
            path=path,
            manifest_sha256=manifest.manifest_sha256,
            phases={},
            fresh=True,
        )

    @classmethod
    def _read(cls, path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackupRefusal(
                f"the import journal at {path} is not readable ({exc}); an "
                "interrupted import left an unreadable marker — inspect it by hand"
            ) from exc
        if not isinstance(data, dict) or data.get("schema") != JOURNAL_SCHEMA:
            raise BackupRefusal(f"the import journal at {path} is not a {JOURNAL_SCHEMA} file")
        return data

    def mark(self, phase: str, value: Any = True) -> None:
        """Record a boundary as reached (atomic replace)."""
        self.phases[phase] = value
        payload = json.dumps(
            {
                "schema": JOURNAL_SCHEMA,
                "manifest_sha256": self.manifest_sha256,
                "phases": self.phases,
            },
            sort_keys=True,
        ).encode("utf-8")
        scratch = self.path.with_name(self.path.name + ".new")
        scratch.write_bytes(payload)
        os.replace(scratch, self.path)

    def finish(self) -> None:
        """Remove the journal — the import's completion marker."""
        self.path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# The empty-install gate
# ---------------------------------------------------------------------------


def _ensure_module_owned_tables(settings: Settings) -> None:
    """Create the module-owned specialist tables on the target if absent.

    The two specialist tables live in no shared schema file — the
    installer/registry modules own their DDL and a runtime boot creates them
    through ``ensure_tables`` — so a target that has only ever connected the
    shared schema does not have them yet, and both the empty gate's count and
    the restore's ``PRAGMA`` column read below would crash rather than
    answer. Running the owning module's own public ``ensure_tables`` here
    (idempotent, the same call a boot makes) puts the target on the same
    footing a booted runtime has, with the DDL from its one owner rather
    than restated here. The call is sync and fast (two ``CREATE TABLE IF NOT
    EXISTS`` plus a guarded no-op ``ALTER`` on a second connection to the
    same SQLite file); it runs before the gate and again on every resume,
    where it is a no-op. A refusal *after* it leaves the two empty tables on
    the target — the state a boot would create anyway, never import state.
    """
    from paa.marketplace.specialist_registry import SpecialistInstallRegistry

    registry = SpecialistInstallRegistry(settings.storage.sqlite_path, settings.home)
    try:
        registry.ensure_tables()
    finally:
        registry.dispose()


async def _gate_empty_install(db: Database, settings: Settings, manifest: Manifest) -> None:
    """Refuse a non-empty target, naming what is non-empty."""
    nonempty: list[str] = []
    for table in (LEDGER_TABLE, *EXPORTED_TABLES, *_QUEUE_TABLES, "system_state_correlation_head"):
        count = await db.fetch_value(f"SELECT COUNT(*) FROM {table}")  # noqa: S608
        if int(count or 0) > 0:
            nonempty.append(f"table {table} holds {count} rows")
    home = settings.home
    for tree in FILE_TREE_ROOTS:
        root = home / tree
        if root.is_dir() and any(root.iterdir()):
            nonempty.append(f"tree {tree}/ is not empty")
    if any(entry.path.startswith("workspaces/") for entry in manifest.files):
        root = home / "workspaces"
        if root.is_dir() and any(root.iterdir()):
            nonempty.append("tree workspaces/ is not empty")
    blobs_root = settings.storage.cold_lake_path / "blobs"
    if blobs_root.is_dir() and any(blobs_root.rglob("*")):
        nonempty.append("the cold lake holds blobs")
    if nonempty:
        raise BackupRefusal(
            "the target install is not empty — "
            + "; ".join(nonempty)
            + ". Import is into an empty install only; merging two ledgers "
            "(chain heads, sequence overlap, idempotency clashes) is out of "
            "scope for v1"
        )


# ---------------------------------------------------------------------------
# The import
# ---------------------------------------------------------------------------


async def import_backup(
    settings: Settings, backup_root: Path, *, batch_size: int = DEFAULT_BATCH_SIZE
) -> ImportReport:
    """Import ``backup_root`` into the home ``settings`` roots.

    Raises :class:`~paa.backup.errors.BackupRefusal` for every refusal;
    the returned report's ``ok`` is the restore-verification verdict
    (chains clean and every exported blob present).
    """
    _require_positive_batch_size(batch_size)
    if settings.storage.backend_relational != "sqlite":
        raise BackupRefusal(
            f"storage.backend_relational is {settings.storage.backend_relational!r}; "
            "v1 backup import targets the SQLite substrate only (the target's "
            "column contract is read through the engine's own introspection)"
        )
    manifest = load_manifest(backup_root)
    if LEDGER_TABLE not in manifest.tables:
        raise BackupVerificationError(
            f"manifest has no {LEDGER_TABLE} table — a backup without the "
            "ledger is not a paa-backup/1 set this build can restore"
        )
    # The verify door's own rule, held on the restore side too: a manifest
    # that dropped a canonical table would verify green and restore a
    # partial home (the per-table loop skips the missing entry), so it is
    # refused here — before the journal, the lock, or any write exists.
    _require_canonical_tables(manifest)
    settings.ensure_directories()

    db = Database(settings.storage.sqlite_path)
    await db.connect()
    store = ContentAddressedStore(
        settings.storage.cold_lake_path, zstd_level=settings.storage.zstd_level
    )
    try:
        # The whole payload is verified before anything is written (the
        # journal and its lock included): every table file, blob and file
        # artifact against the manifest's digests, and the ledger chain
        # recomputed. Idempotent on re-run.
        _verify_table_files(backup_root, manifest)
        _verify_blobs(backup_root, manifest)
        _verify_files(backup_root, manifest)
        ledger_rows = read_jsonl_rows(
            backup_root / manifest.tables[LEDGER_TABLE].file, where="ledger"
        )
        if verify_ledger_rows(ledger_rows):
            raise BackupVerificationError(
                "the backup's ledger chain does not verify — refusing to "
                "restore an unverifiable ledger"
            )

        lock = _ImportLock.acquire(settings.home / LOCK_PATH)
        try:
            journal = _Journal.open_or_refuse(settings.home / JOURNAL_PATH, manifest)
            try:
                # The module-owned specialist tables exist on the target
                # before anything counts or reads them (R-FIN-002): they are
                # not in the shared schema, so this ensure — the owning
                # module's own, the same one a boot runs — is what puts the
                # restore on a booted home's footing. Idempotent on resume.
                _ensure_module_owned_tables(settings)
                # A fresh journal, or one that was created but never got a
                # boundary marked (crash between creation and the gate):
                # the empty gate is the entry contract. A journal with
                # marked phases is a resume — the non-emptiness behind it
                # is this import's own, verified row by row below.
                if journal.fresh or not journal.phases:
                    await _gate_empty_install(db, settings, manifest)
                    journal.mark("manifest")
                else:
                    log.info(
                        "backup.import_resume",
                        root=str(backup_root),
                        phases=journal.phases,
                    )

                blobs_placed = sum(
                    1 for entry in manifest.blobs if place_blob(store, backup_root, entry)
                )
                journal.mark("blobs")

                await _restore_ledger(db, ledger_rows, journal, batch_size=batch_size)
                await _restore_tables(db, backup_root, manifest, journal)

                files_restored = sum(
                    1
                    for entry in manifest.files
                    if restore_file(backup_root, settings.home, entry)
                )
                journal.mark("files")

                await _rebuild_heads(db, journal, batch_size=batch_size)

                report = await _verify_restored(
                    db, store, settings, backup_root, manifest, blobs_placed, files_restored
                )
                journal.mark("verify")
                journal.finish()
                log.info(
                    "backup.imported",
                    root=str(backup_root),
                    ledger_rows=report.ledger_rows,
                    ok=report.ok,
                )
                return report
            except BaseException:
                if journal.fresh and not journal.phases:
                    # No boundary was reached: nothing of this import is on
                    # the target, and the journal it created goes with it.
                    journal.finish()
                raise
        finally:
            lock.release()
    finally:
        await db.close()


async def _restore_ledger(
    db: Database, rows: list[dict[str, Any]], journal: _Journal, *, batch_size: int
) -> None:
    """Insert full ledger rows in batches of one transaction each.

    The per-batch prefix invariant: the row count inside the transaction
    must equal exactly what this import has already put there —
    ``start + inserted``, where ``start`` is what a crashed prior run of
    this same import left behind (verified row by row when re-encountered)
    and ``inserted`` what this run has added. A foreign writer (a live
    daemon appending mid-import) surfaces as a refusal.
    """
    start = int(await db.fetch_value(f"SELECT COUNT(*) FROM {LEDGER_TABLE}") or 0)  # noqa: S608
    seen = start
    inserted = 0
    ordered = sorted(rows, key=lambda row: int(row["sequence_id"]))
    for batch_k in range(0, len(ordered), batch_size):
        batch = ordered[batch_k : batch_k + batch_size]
        async with db.transaction() as conn:
            count_now = int(
                await _conn_fetch_value(conn, f"SELECT COUNT(*) FROM {LEDGER_TABLE}")  # noqa: S608
            )
            if count_now != seen:
                raise BackupRefusal(
                    f"ledger prefix invariant violated: {count_now} rows on disk "
                    f"but this import accounted for {seen} — another writer is "
                    "active on the target; refusing"
                )
            for row in batch:
                existing = await _conn_fetch_one(
                    conn,
                    f"SELECT {_LEDGER_COLUMNS_SQL} FROM {LEDGER_TABLE} WHERE sequence_id = ?",  # noqa: S608
                    (row["sequence_id"],),
                )
                if existing is not None:
                    _verify_ledger_row_equal(row, existing)
                    continue
                await conn.execute(_LEDGER_INSERT_SQL, _ledger_params(row))
                inserted += 1
            seen = start + inserted
        journal.mark("ledger-batch-k", batch_k // batch_size + 1)
    journal.mark("ledger")
    if inserted:
        log.info("backup.ledger_restored", rows=inserted, start_rows=start)


def _ledger_params(row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(row[column] for column in _LEDGER_COLUMNS)


def _verify_ledger_row_equal(row: dict[str, Any], existing: Any) -> None:
    present = dict(zip(_LEDGER_COLUMNS, tuple(existing), strict=True))
    for column in _LEDGER_COLUMNS:
        if present[column] != row.get(column):
            raise BackupRefusal(
                f"ledger row sequence_id={row.get('sequence_id')!r}: column "
                f"{column} is {present[column]!r} on disk but the backup pins "
                f"{row.get(column)!r} — refusing to import over a divergent row"
            )


async def _conn_fetch_one(
    conn: TransactionConnection, sql: str, params: tuple[Any, ...]
) -> Any:
    async with conn.execute(sql, params) as cursor:
        return await cursor.fetchone()


async def _conn_fetch_value(conn: TransactionConnection, sql: str) -> Any:
    async with conn.execute(sql) as cursor:
        row = await cursor.fetchone()
    return None if row is None else row[0]


async def _restore_tables(
    db: Database, backup_root: Path, manifest: Manifest, journal: _Journal
) -> dict[str, int]:
    """Restore every non-ledger table, in FK-dependency order.

    Per table: rows are read, their shape validated against the target's
    own column contract, and one transaction — so each table is an
    all-or-nothing unit at its own durable boundary; per row:
    primary-key existence with the field-for-field equality check
    (idempotent re-run), else insert. A table that references *itself*
    (an intra-table forward reference) has SQLite's own deferral armed
    inside that transaction — see :func:`_table_references_itself`.
    Unknown tables (a newer manifest carried one) are reported, never
    imported — this build does not know their shape.
    """
    counts: dict[str, int] = {}
    for table in EXPORTED_TABLES:
        if table == LEDGER_TABLE:
            continue
        entry = manifest.tables.get(table)
        if entry is None:
            continue
        rows = read_jsonl_rows(backup_root / entry.file, where=f"table {table}")
        columns = await _table_columns(db, table, entry)
        _refuse_rows_missing_columns(table, columns, rows)
        self_referential = await _table_references_itself(db, table)
        async with db.transaction() as conn:
            if self_referential:
                # The exporter dumps rows in rowid order and production
                # supersession points old→new, so the parent row of the
                # self-reference — the incumbent's ``superseded_by`` — is
                # always the LATER JSONL line: the incumbent row names a row
                # the export writes after it. Immediate FK enforcement, which
                # every ``Database`` connection arms, refused the incumbent's
                # insert mid-transaction — a backup of any install that ever
                # resolved a memory contradiction was permanently
                # unrestorable, and every re-run failed identically.
                # ``defer_foreign_keys`` is SQLite's own mechanism for exactly
                # this shape: enforcement moves to COMMIT, where every row of
                # the table exists. It is safe here because the deferral is
                # scoped — the pragma resets at COMMIT/ROLLBACK, so it never
                # leaks into a later table's restore — and because the
                # table's *other* foreign keys target tables restored EARLIER
                # in ``EXPORTED_TABLES``'s FK-dependency order, so for them the
                # deferral is a no-op on satisfied rows and the same refusal
                # on a dangling one. The alternative (land ``superseded_by``
                # NULL and backfill) was rejected: a second write path and a
                # second rewrite the idempotent re-run equality check would
                # have to reason about, against SQLite's one-statement
                # mechanism.
                await conn.execute("PRAGMA defer_foreign_keys=ON")
            for row in rows:
                await insert_row_if_absent(conn, table, columns, row)
        journal.mark(f"table:{table}")
        counts[table] = len(rows)
    journal.mark("tables")
    for table in manifest.unknown_tables:
        log.warning("backup.unknown_table_carried_not_imported", table=table)
    return counts


def _refuse_rows_missing_columns(
    table: str, columns: tuple[str, ...], rows: list[dict[str, Any]]
) -> None:
    """Refuse a JSONL row whose keys do not cover the table's columns.

    The manifest pins each file's *bytes*, and the ledger rows already
    have their shape refusal (``verify_ledger_rows`` records a row missing
    columns as a chain problem, refusing before anything is written); the
    table rows had no equivalent, so a row that survived the digest check
    minus one column reached the insert's ``_row_values`` as a raw
    ``KeyError`` mid-transaction. The contract checked here is the one the
    INSERT actually indexes — the target's own column tuple, which
    ``_table_columns`` has already proved agrees with the manifest's
    pinned list whenever the manifest carries one — and the refusal lands
    before the table's transaction opens, so a short row costs no writes.
    """
    for index, row in enumerate(rows):
        missing = [column for column in columns if column not in row]
        if missing:
            raise BackupVerificationError(
                f"table {table} row {index} is missing columns {missing} — the "
                "manifest pins the file's bytes, not each row's shape; "
                "refusing rather than writing a short row"
            )


async def _table_references_itself(db: Database, table: str) -> bool:
    """Whether ``table`` carries a foreign key that targets the table itself.

    Read through the target's live schema
    (``PRAGMA foreign_key_list``) rather than a hardcoded name: the one
    self-FK the exported set holds today is ``hot_serving_active_facts.superseded_by``
    (its other FKs — ``entity_id``, ``source_signal_id`` — target
    earlier-restored tables, which is what makes the deferral safe), and
    the next self-FK someone adds to an exported table gets the same
    restore treatment without this module learning its name.
    """
    parents = await db.fetch_all(f"PRAGMA foreign_key_list({table})")
    return any(str(row["table"]) == table for row in parents)


async def _table_columns(db: Database, table: str, entry: TableEntry) -> tuple[str, ...]:
    """The target table's column contract, read through SQLite introspection.

    The manifest records the exporting build's column list; the target's
    live ``PRAGMA table_info`` is the restore's authority for the INSERT
    shape. The two must agree — a drift means the schema_version gate was
    somehow bypassed, and a wrong-shape insert would be either a failed
    statement or, worse, a silent default. For the shared-schema tables the
    agreement is *exact* (same names in the same order). For the two
    module-owned specialist tables it is the name *set*: the owning module
    appends the ``package_digest`` column with a guarded ``ALTER`` to tables
    an older build created (order: last) while a fresh create places it in
    DDL order — the order is an upgrade artifact, not the contract, and the
    INSERT reads columns by name either way. The name reaches SQL only
    after the manifest parser's table-name shape check has vetted it, and
    it is read through the database's own connection rather than a second
    one opened beside it.
    """
    rows = await db.fetch_all(f"PRAGMA table_info({table})")
    columns = tuple(str(row["name"]) for row in rows)
    if not columns:
        raise BackupRefusal(f"table {table} does not exist in the target install")
    if entry.columns is not None and not _columns_agree(table, columns, entry.columns):
        raise BackupRefusal(
            f"table {table}: the manifest's columns {list(entry.columns)} differ "
            f"from the target's {list(columns)} — the schema_version gate should "
            "have caught this; refusing rather than importing a wrong shape"
        )
    return columns


def _columns_agree(table: str, target: tuple[str, ...], source: tuple[str, ...]) -> bool:
    """Whether the two column lists agree for ``table``.

    Exact order for every shared-schema table; name-set equality for the
    module-owned tables (``_MODULE_OWNED_TABLES`` states why order there is
    an upgrade artifact, not a contract).
    """
    if table in _MODULE_OWNED_TABLES:
        return set(target) == set(source)
    return target == source


def _require_positive_batch_size(batch_size: int) -> None:
    """Refuse a non-positive ``batch_size`` — a caller's bug, so ``ValueError``.

    ``import_backup`` checks it at the door, like every other refusal that
    must land before the journal, the lock, or any write exists: a negative
    size passes through ``range`` in :func:`_restore_ledger` silently and
    restores no ledger row at all, and would otherwise only be noticed when
    the head rebuild refuses it — after the tables and files had landed.
    """
    if batch_size <= 0:
        raise ValueError(f"batch_size must be positive, got {batch_size}")


async def _rebuild_heads(
    db: Database, journal: _Journal, *, batch_size: int = DEFAULT_BATCH_SIZE
) -> None:
    """Rebuild the correlation head by streaming the restored ledger.

    Streams in ascending ``sequence_id`` order with a keyset cursor so peak
    memory stays bounded by ``batch_size`` instead of holding the full ledger
    in memory. Each row is replayed through the same upsert the append
    transaction performs (``paa/ledger/store.py``'s ``_update_head``);
    replaying in ascending order reproduces each lineage's head exactly —
    ``opened_at`` from the first insert, ``session_id`` via ``COALESCE``, and
    everything else from the last upsert. The FTS index was already populated
    by the entity inserts' own triggers. Idempotent: re-running replays the
    same rows over the same upsert.
    """
    _require_positive_batch_size(batch_size)
    # The narrow projection the head needs, one batch of rows in memory at a
    # time and one transaction per batch. ``sequence_id`` is the ledger's
    # primary key, so the cursor never skips or repeats a row; a crash
    # mid-stream replays from the start on resume, over the same upsert.
    head_rows_sql = (
        "SELECT sequence_id, correlation_id, session_id, state_version, "
        "event_type, execution_mode, event_hash, recorded_at "
        "FROM system_state_ledger "
    )
    last_sequence_id: int | None = None
    while True:
        if last_sequence_id is None:
            rows = await db.fetch_all(
                head_rows_sql + "ORDER BY sequence_id ASC LIMIT ?",
                (batch_size,),
            )
        else:
            rows = await db.fetch_all(
                head_rows_sql + "WHERE sequence_id > ? ORDER BY sequence_id ASC LIMIT ?",
                (last_sequence_id, batch_size),
            )
        if not rows:
            break
        async with db.transaction() as conn:
            for row in rows:
                is_terminal = 1 if row["event_type"] in TERMINAL_EVENTS else 0
                await conn.execute(
                    _HEAD_UPSERT_SQL,
                    (
                        str(row["correlation_id"]),
                        row["session_id"],
                        int(row["sequence_id"]),
                        int(row["state_version"]),
                        row["event_type"],
                        row["event_hash"],
                        row["execution_mode"],
                        is_terminal,
                        row["recorded_at"],
                        row["recorded_at"],
                    ),
                )
        last_sequence_id = int(rows[-1]["sequence_id"])
    journal.mark("rebuild")


async def _verify_restored(
    db: Database,
    store: ContentAddressedStore,
    settings: Settings,
    backup_root: Path,
    manifest: Manifest,
    blobs_placed: int,
    files_restored: int,
) -> ImportReport:
    """The restore-verification report — the import's exit door.

    Chain verification on the *restored* rows; every blob reference the
    rows carry resolved against the CAS that now holds them — the same
    census the retention sweeper runs (R-FIN-004): the two ``blob_uri``
    columns, plus the artifact ``sha256_checksum`` leg for rows that pin
    their blob by the checksum alone (``blob_uri`` never populated, content
    not inlined — the digest is the CAS address by construction). The
    provenance report over the host paths the restored rows reference
    (reported, never fatal — a workspace that did not travel is a fact the
    operator needs, not a refusal); the signing-key availability sentence;
    and row counts beside the manifest's.
    """
    ledger = LedgerStore(db)
    chain_problems = await ledger.verify_all_chains()

    missing_refs: list[str] = []
    for table, column in (
        ("cold_lake_signals", "blob_uri"),
        ("cold_lake_artifacts_archive", "blob_uri"),
    ):
        rows = await db.fetch_all(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL")  # noqa: S608
        for row in rows:
            value = str(row[column])
            digest = value.removeprefix("cas://")
            if not store.exists(digest):
                missing_refs.append(f"{table}.{column}={value}")

    # The checksum leg (R-FIN-004): an artifact row with no ``blob_uri``
    # and no inlined ``payload_content`` pins its blob by the checksum
    # alone — the digest is the CAS address by construction, exactly the
    # reference the retention sweeper's census counts live. Rows that
    # carry the payload inline (the malformed-signal quarantine writer
    # [VERIFIED src/paa/memory/creator.py:2022]) hash *content*, not a
    # blob address — demanding a blob for them would be a false alarm —
    # and a checksum-shaped value that is not a hex64 digest (a foreign
    # algorithm, a case-folded hash) is not an address any CAS could
    # resolve, so both are skipped rather than reported.
    rows = await db.fetch_all(
        "SELECT sha256_checksum FROM cold_lake_artifacts_archive "
        "WHERE blob_uri IS NULL AND payload_content IS NULL "
        "AND sha256_checksum IS NOT NULL"
    )
    for row in rows:
        checksum = str(row["sha256_checksum"])
        if is_hex64_digest(checksum) and not store.exists(checksum):
            missing_refs.append(f"cold_lake_artifacts_archive.sha256_checksum={checksum}")

    referenced: set[str] = set()
    for sql, column in (
        (
            "SELECT DISTINCT absolute_host_path FROM cold_lake_artifacts_archive "
            "WHERE absolute_host_path IS NOT NULL",
            "absolute_host_path",
        ),
        (
            "SELECT DISTINCT workspace_path FROM hot_serving_sessions "
            "WHERE workspace_path IS NOT NULL",
            "workspace_path",
        ),
    ):
        for row in await db.fetch_all(sql):
            referenced.add(str(row[column]))
    present = sorted(path for path in referenced if Path(path).exists())
    absent = sorted(path for path in referenced if not Path(path).exists())

    table_rows: dict[str, int] = {}
    for table in manifest.tables:
        if table == LEDGER_TABLE or table in manifest.unknown_tables:
            continue
        count = await db.fetch_value(f"SELECT COUNT(*) FROM {table}")  # noqa: S608
        table_rows[table] = int(count or 0)

    ledger_count = int(
        await db.fetch_value(f"SELECT COUNT(*) FROM {LEDGER_TABLE}") or 0  # noqa: S608
    )

    return ImportReport(
        backup_root=backup_root,
        ledger_rows=ledger_count,
        table_rows=table_rows,
        blobs_placed=blobs_placed,
        files_restored=files_restored,
        chain_problems=chain_problems,
        missing_blob_refs=missing_refs,
        provenance_present=present,
        provenance_absent=absent,
        key_report=_key_availability(settings.home, backup_root),
        unknown_tables=manifest.unknown_tables,
    )
