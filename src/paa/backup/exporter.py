"""The ``paa-backup/1`` exporter — the portable backup set's producer side.

Writes the directory INV-09 designed: ``manifest.json`` + ``tables/*.jsonl``
+ ``blobs/<sha256>.zst`` + ``files/<home-relative path>``, plus the digest
list that makes every artifact independently verifiable. Three properties
are the spine of this module:

**A page-consistent ledger cut.** The runtime may be a live ``paa serve``
daemon writing the SQLite ledger in WAL mode; the export takes the *SQLite
backup API* on its own read-only connection (``sqlite3.Connection.backup``)
to a scratch snapshot file, and every table read comes from that snapshot —
never from the live file. The manifest's ``snapshot.boundary`` is the max
``sequence_id`` the snapshot contains; events appended after the cut are
not in this backup. Blobs and files are captured *after* the cut — they are
causal after-effects of ledger writes, and cold-lake blobs are immutable
once written (content-addressed, staging excluded), so a blob written
mid-copy is simply included or not, never torn. The one inconsistency the
import refuses — a row whose blob is missing — is prevented on the export
side by snapshotting blobs after tables and refusing (with a re-run
message) if a manifest-listed blob vanished mid-export, which normal
operation cannot do (blobs are never deleted; the D3 GC interlock is the
future caveat, handed off).

**The whole set travels, or nothing.** There is no ``--since`` here on
purpose. INV-09's CLI sketch reused the ledger export's incremental cursor,
but a backup whose ledger JSONL carries a *partial* lineage cannot restore:
the import's chain verification (genesis-to-tip) would refuse it, and an
artifact that cannot be restored is worse than none. The incremental door
that already exists — ``paa ledger export --since`` — is the right tool
for cursor-based shipping of *event views*; this door's contract is
restorability.

**Secrets never travel.** The file walk never enters the secret exclusion
list (the attest signing key, broker credentials, the API token, ``.env``) —
read component-wise (:func:`paa.backup.manifest.is_secret_excluded_path`),
so a ``workspaces/<task>/.env`` dropped by an untrusted plan step or a git
clone is excluded exactly as a root ``.env`` is — and every *row* the table
pass writes is scanned with the attest bundle's secret-shape corpus — the
precedent the attestation builder set when it refused to bundle
secret-looking material into a portable artifact
[VERIFIED src/paa/attest/bundle.py:105-127] — so a secret that leaked *into
data* refuses the export at the source rather than shipping. The specialist
evidence rows carry publisher public keys and signatures — evidence
material, not credentials; the scan applies to them like every other row,
so a secret-shaped value in one refuses the export (R-FIN-002's ruling:
the rows travel, the no-secrets rule does not bend for them).

**The module-owned specialist tables travel.** The two specialist tables
live in no shared schema file (the installer/registry modules own their DDL
and create them at boot), so a home whose specialist wiring never ran has
no such tables — and this module's table pass reads exactly
:data:`EXPORTED_TABLES`. The exporter therefore runs the owning module's
own idempotent ``ensure_tables`` **on the snapshot copy** (never on the live
DB) before the table pass: the manifest always names both tables, honestly
at zero rows when the source home never installed a specialist, and the
DDL comes from its one owner rather than being restated here.

D-005, binding: a Postgres-backed relational store refuses fail-closed in
v1 (this build snapshots SQLite pages; pretending the same cut quality over
a server substrate would be a claim the tool cannot verify), and the S3
cold-lake substrate refuses the same way — v1's verified-stream copy path is
the local content-addressed store's.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import tempfile
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog
import zstandard

from paa import __version__
from paa.backup.errors import BackupRefusal
from paa.backup.manifest import (
    BACKUP_SCHEMA,
    DERIVED_EXCLUDED_TABLES,
    EXPORTED_TABLES,
    FILE_TREE_ROOTS,
    FORMAT_VERSION,
    LEDGER_TABLE,
    REBUILD_INSTRUCTIONS,
    SECRET_EXCLUDED_PATHS,
    WORKSPACE_ROOT,
    is_secret_excluded_path,
    write_manifest,
)
from paa.config import Settings
from paa.storage.coldlake.cas import DEFAULT_CHUNK_SIZE, ContentAddressedStore
from paa.storage.coldlake.errors import NotFound
from paa.storage.relational.database import SCHEMA_VERSION

__all__ = ["ExportResult", "export_backup"]

log = structlog.get_logger(__name__)

#: The read-side busy timeout for the snapshot connection, matching the
#: substrate's own patience (``StorageSettings.sqlite_busy_timeout_ms``
#: default 10 s): a writer that holds the lock longer than the export is
#: willing to wait is a refusal, not an unbounded stall.
_SNAPSHOT_BUSY_TIMEOUT_MS = 10_000


@dataclass(frozen=True)
class ExportResult:
    """What the export did, as facts an operator can act on."""

    root: Path
    boundary: int
    ledger_rows: int
    table_rows: dict[str, int]
    blob_count: int
    blob_bytes: int
    file_count: int
    file_bytes: int
    skipped_symlinks: int
    created_at: str


# ---------------------------------------------------------------------------
# Substrate and target gates
# ---------------------------------------------------------------------------


def _gate_substrate(settings: Settings) -> None:
    """Refuse the substrates v1 cannot snapshot honestly (D-005)."""
    storage = settings.storage
    if storage.backend_relational != "sqlite":
        raise BackupRefusal(
            f"storage.backend_relational is {storage.backend_relational!r}; "
            "v1 backup exports the SQLite substrate only (its snapshot is the "
            "SQLite backup API's page-consistent cut — refusing fail-closed "
            "rather than pretending the same cut over a server substrate)"
        )
    if storage.backend_coldlake not in ("filesystem",):
        raise BackupRefusal(
            f"storage.backend_coldlake is {storage.backend_coldlake!r}; "
            "v1 backup exports the local filesystem cold lake only — an "
            "S3-backed lake would need a server-side walk this build does "
            "not verify"
        )


def _gate_output_dir(out_dir: Path) -> None:
    """Refuse to merge into an existing non-empty backup directory."""
    if out_dir.exists() and not out_dir.is_dir():
        raise BackupRefusal(f"export target {str(out_dir)!r} exists and is not a directory")
    if out_dir.is_dir() and any(out_dir.iterdir()):
        raise BackupRefusal(
            f"export target {str(out_dir)!r} is not empty — refusing to merge "
            "into an existing backup set; move it aside or choose a fresh path"
        )


# ---------------------------------------------------------------------------
# The snapshot
# ---------------------------------------------------------------------------


def _snapshot_database(db_path: Path, snapshot_path: Path) -> None:
    """Take a page-consistent copy of the live SQLite file.

    A read-only source connection plus the backup API: WAL-aware, does not
    stop writers, and the copy is a database in its own right — every
    table read below runs against the snapshot, so the manifest's tables
    are mutually consistent by construction.
    """
    uri = f"file:{urllib.parse.quote(db_path.as_posix(), safe='/:')}?mode=ro"
    source = sqlite3.connect(uri, uri=True)
    try:
        source.execute(f"PRAGMA busy_timeout={_SNAPSHOT_BUSY_TIMEOUT_MS}")
        target = sqlite3.connect(snapshot_path)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def _ensure_module_owned_tables(snapshot_path: Path, home: Path) -> None:
    """Create the module-owned specialist tables on the snapshot if absent.

    The two specialist tables are the installer/registry modules' own — they
    live in no shared schema file, so a home whose specialist wiring never
    ran does not have them, and the table pass below reads exactly
    :data:`EXPORTED_TABLES`. Running the owning module's own public
    ``ensure_tables`` (idempotent ``CREATE TABLE IF NOT EXISTS`` plus the
    guarded ``package_digest`` ALTER) on *this snapshot copy* — never on the
    live database — puts the export on the same footing a booted runtime
    has, with the DDL from its one owner rather than restated here. The
    result is honest either way: a home with installed specialists exports
    their rows verbatim, a home without exports the tables at zero rows
    (R-FIN-002 — the set is self-describing again).
    """
    from paa.marketplace.specialist_registry import SpecialistInstallRegistry

    registry = SpecialistInstallRegistry(snapshot_path, home)
    try:
        registry.ensure_tables()
    finally:
        registry.dispose()


def _snapshot_ledger_boundary(conn: sqlite3.Connection) -> int:
    # LEDGER_TABLE is this module's own constant, not caller input.
    sql = f"SELECT COALESCE(MAX(sequence_id), 0) FROM {LEDGER_TABLE}"  # noqa: S608
    row = conn.execute(sql).fetchone()
    return int(row[0])


def _snapshot_provenance(conn: sqlite3.Connection) -> tuple[list[str], list[str]]:
    """Distinct host paths the restored rows will reference.

    Workspace paths from the (dormant) session registry and absolute host
    paths from the artifact archive: the import's provenance report reads
    these and says which references this machine cannot satisfy — the honest
    answer to "did the workspace trees make it?" without guessing.
    """
    workspace_paths = sorted(
        {
            str(row[0])
            for row in conn.execute(
                "SELECT DISTINCT workspace_path FROM hot_serving_sessions "
                "WHERE workspace_path IS NOT NULL"
            )
        }
    )
    host_paths = sorted(
        {
            str(row[0])
            for row in conn.execute(
                "SELECT DISTINCT absolute_host_path FROM cold_lake_artifacts_archive "
                "WHERE absolute_host_path IS NOT NULL"
            )
        }
    )
    return workspace_paths, host_paths


# ---------------------------------------------------------------------------
# The table pass
# ---------------------------------------------------------------------------


def _secret_findings_for_row(table: str, index: int, row_text: str) -> None:
    """Refuse to export a row that carries secret-looking material.

    The corpus is the attest bundle's own (high-confidence shapes only,
    values never echoed in the refusal) — the same precedent, one source
    of truth: duplicating the regexes here would drift from the one place
    that already maintains them.
    """
    from paa.attest.redaction import _secret_findings

    findings = _secret_findings(row_text)
    if findings:
        raise BackupRefusal(
            f"table {table} row {index} carries secret-looking material "
            f"({', '.join(findings)}); the backup is portable — redact the row "
            "before exporting. The value is deliberately not repeated here."
        )


def _write_table(conn: sqlite3.Connection, table: str, tables_dir: Path) -> dict[str, Any]:
    """Write one table's JSONL and return its manifest entry.

    Rows are read from the snapshot in ``rowid`` order (the ledger's
    ``sequence_id`` is its rowid alias, so this is the same ascending
    order the JSONL export pins). Each line is ``json.dumps`` with sorted
    keys — the bytes depend only on the values, so two exports of the same
    snapshot are byte-identical.
    """
    out_path = tables_dir / f"{table}.jsonl"
    hasher = hashlib.sha256()
    rows = 0
    columns: list[str] = []
    with out_path.open("w", encoding="utf-8", newline="\n") as sink:
        # The table name is interpolated from EXPORTED_TABLES — this
        # module's own constant tuple, never caller input — and a name that
        # arrives from a manifest instead is shape-validated by
        # manifest.py's table-name rule before any SQL is built.
        sql = f"SELECT * FROM {table} ORDER BY rowid"  # noqa: S608
        cursor = conn.execute(sql)
        columns = [d[0] for d in cursor.description or ()]
        for index, row in enumerate(cursor):
            record = dict(zip(columns, row, strict=True))
            for value in record.values():
                if isinstance(value, bytes):
                    raise BackupRefusal(
                        f"table {table} row {index} holds a BLOB column value; "
                        "paa-backup/1 carries TEXT/INTEGER/REAL rows only"
                    )
            line = json.dumps(record, sort_keys=True, ensure_ascii=False)
            _secret_findings_for_row(table, index, line)
            encoded = (line + "\n").encode("utf-8")
            sink.write(line)
            sink.write("\n")
            hasher.update(encoded)
            rows += 1
    return {
        "rows": rows,
        "sha256": hasher.hexdigest(),
        "file": f"tables/{table}.jsonl",
        "columns": columns,
    }


# ---------------------------------------------------------------------------
# The blob pass (after tables — see the module docstring's boundary rule)
# ---------------------------------------------------------------------------


def _write_blob(
    store: ContentAddressedStore, digest: str, blobs_dir: Path, *, zstd_level: int
) -> dict[str, Any]:
    """Stream one blob into the backup, compressed, verified as it goes.

    ``get_stream`` verifies the store's own digest while streaming; the
    hasher here re-verifies the raw bytes the frame decoder produces — the
    two checks agree or the export refuses. The backup file is a fresh
    zstd frame over the raw payload (the CAS offers no public stored-path
    accessor, and reaching into its private leaf layout would couple this
    module to an implementation detail): the digest — the address — is
    over the raw bytes and is preserved exactly.
    """
    destination = blobs_dir / f"{digest}.zst"
    hasher = hashlib.sha256()
    size_bytes = 0
    compressor = zstandard.ZstdCompressor(level=zstd_level)
    with destination.open("wb") as sink, compressor.stream_writer(sink) as writer:
        try:
            for chunk in store.get_stream(digest):
                hasher.update(chunk)
                size_bytes += len(chunk)
                writer.write(chunk)
        except NotFound as exc:
            # The blob was enumerated but vanished before its copy — the
            # retention GC's documented coordination window (D-005). INV-09
            # §5's designed surface is a *named refusal with a re-run
            # message*, not a raw NotFound traceback at the operator: the
            # staging sibling is discarded by the caller's finally, so
            # nothing shippable exists; re-running the export once the lake
            # is quiet produces a complete set.
            raise BackupRefusal(
                f"blob {digest} vanished from the cold lake mid-export ({exc}) — "
                "the retention GC or an operator removed it between the "
                "census and the copy; nothing shippable was left behind; "
                "re-run the export once the cold lake is quiet"
            ) from exc
    actual = hasher.hexdigest()
    if actual != digest:
        raise BackupRefusal(
            f"blob {digest} verified as {actual} while streaming — the store "
            "and the backup disagree; refusing rather than writing a "
            "mis-addressed blob"
        )
    return {
        "sha256": digest,
        "size_bytes": size_bytes,
        "compressed_bytes": destination.stat().st_size,
        "file": f"blobs/{digest}.zst",
    }


# ---------------------------------------------------------------------------
# The files pass
# ---------------------------------------------------------------------------


def _iter_tree_files(root: Path) -> Iterator[Path]:
    """Every regular file under ``root``, sorted for a deterministic set.

    The walk is *breadth-agnostic* — symlinks are handled by the caller
    (they are skipped and counted, never followed: the backup's contract
    is byte-exact copies of *this* tree, and a symlink is a pointer whose
    target may live anywhere — materialising it silently would bundle
    bytes the operator did not point at).
    """
    for path in sorted(root.rglob("*")):
        if not path.is_symlink() and path.is_file():
            yield path


def _count_tree_symlinks(root: Path) -> int:
    """How many symlinks the tree walk refused to follow.

    Reported in the :class:`ExportResult` so the skip is a visible fact
    (an operator with a symlinked vault learns the backup did not carry
    it), never a silent one.
    """
    return sum(1 for path in root.rglob("*") if path.is_symlink())


def _copy_file(source: Path, destination: Path) -> tuple[str, int]:
    """Copy byte-exact with the digest computed while writing."""
    hasher = hashlib.sha256()
    size = 0
    with source.open("rb") as src, destination.open("wb") as dst:
        while True:
            chunk = src.read(DEFAULT_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            size += len(chunk)
            dst.write(chunk)
    return hasher.hexdigest(), size


def _write_files_tree(
    home: Path, files_dir: Path, roots: tuple[str, ...]
) -> tuple[list[dict[str, Any]], int]:
    entries: list[dict[str, Any]] = []
    skipped_symlinks = 0
    for root_name in roots:
        root = home / root_name
        if not root.exists():
            continue
        if not root.is_dir():
            raise BackupRefusal(
                f"{root_name!r} under PAA_HOME is not a directory — refusing "
                "to interpret a file as a file-tree root"
            )
        skipped_symlinks += _count_tree_symlinks(root)
        for path in _iter_tree_files(root):
            rel = path.relative_to(home).as_posix()
            if is_secret_excluded_path(rel):
                continue
            destination = files_dir / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            sha256, size = _copy_file(path, destination)
            entries.append(
                {
                    "path": rel,
                    "sha256": sha256,
                    "size_bytes": size,
                    "file": f"files/{rel}",
                }
            )
    entries.sort(key=lambda entry: entry["path"])
    return entries, skipped_symlinks


# ---------------------------------------------------------------------------
# Signing material — identity only, never the key
# ---------------------------------------------------------------------------


def _signing_material(home: Path) -> dict[str, Any]:
    """The attest key's *identity* if one exists, or the honest nulls.

    Reads the key file for its public half only, and writes a digest of
    that half's base64 text — an identifier a verifier can pin
    [VERIFIED src/paa/attest/bundle.py:166-168] — never the material.
    The private half is read into memory by ``json.loads`` and discarded
    here; nothing derived from it is written anywhere.
    """
    key_path = home / "attest" / "attest-key.json"
    if not key_path.is_file():
        return {"attest_key_id": None, "algorithm": None, "secure": None}
    try:
        parsed = json.loads(key_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupRefusal(
            f"{key_path} is not a readable attest key file ({type(exc).__name__}) — "
            "the manifest's signing-material identity cannot be stated; fix or "
            "remove the key before exporting"
        ) from exc
    if not isinstance(parsed, dict):
        raise BackupRefusal(f"{key_path} does not hold a key object")
    public_b64 = parsed.get("public_b64")
    if not isinstance(public_b64, str) or not public_b64:
        raise BackupRefusal(f"{key_path} has no public_b64 field to identify")
    try:
        public_b64_bytes = public_b64.encode("ascii")
    except UnicodeEncodeError as exc:
        # The identity is the digest of base64 *text* — ASCII by definition —
        # so anything else in the field is a hostile key file, and a hostile
        # set is a named refusal, never a traceback. The value itself is
        # deliberately not repeated here.
        raise BackupRefusal(
            f"{key_path} has a non-ASCII public_b64 field ({type(exc).__name__}) — "
            "the manifest's signing-material identity is a digest over base64 "
            "text, which is ASCII by definition; fix or remove the key before "
            "exporting"
        ) from exc
    return {
        "attest_key_id": hashlib.sha256(public_b64_bytes).hexdigest(),
        "algorithm": str(parsed.get("algorithm", "")) or None,
        "secure": bool(parsed.get("secure", False)),
    }


# ---------------------------------------------------------------------------
# The export
# ---------------------------------------------------------------------------


def export_backup(
    settings: Settings, out_dir: Path, *, include_workspaces: bool = True
) -> ExportResult:
    """Write a complete ``paa-backup/1`` set into ``out_dir``.

    Synchronous by design: every operation is a bounded read of the
    snapshot, a streamed blob copy or a streamed file copy — there is no
    await in the shape, and wrapping them would buy nothing (the CAS's
    own posture, ``ContentAddressedStore``).

    The set is built in a scratch sibling of ``out_dir`` and published
    by one rename, so a refusal or a crash mid-export never leaves a
    *manifest-less* directory at ``out_dir`` that looks like a backup:
    a refused export (a secret-shaped row, a vanished blob) leaves
    nothing shippable behind, and the worst an interrupted export leaves
    is a ``paa-backup-export-*`` scratch directory that names itself as
    scratch.
    """
    _gate_substrate(settings)
    _gate_output_dir(out_dir)

    db_path = settings.storage.sqlite_path
    if not db_path.is_file():
        raise BackupRefusal(
            f"no relational store at {str(db_path)!r} — the home has never "
            "booted a runtime; a backup needs the schema to version against"
        )

    home = settings.home
    store = ContentAddressedStore(
        settings.storage.cold_lake_path, zstd_level=settings.storage.zstd_level
    )
    created_at = datetime.now(UTC).isoformat(timespec="seconds")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="paa-backup-export-", dir=out_dir.parent))
    try:
        tables_dir = staging / "tables"
        blobs_dir = staging / "blobs"
        files_dir = staging / "files"
        for directory in (tables_dir, blobs_dir, files_dir):
            directory.mkdir(exist_ok=True)

        scratch = Path(tempfile.mkdtemp(prefix="paa-backup-snapshot-"))
        try:
            snapshot_path = scratch / "snapshot.db"
            _snapshot_database(db_path, snapshot_path)
            # The module-owned specialist tables are ensured on the *snapshot*
            # copy (R-FIN-002): the table pass reads EXPORTED_TABLES, and a
            # home whose specialist wiring never ran simply does not have
            # them — zero rows there, verbatim rows on a home with installs.
            _ensure_module_owned_tables(snapshot_path, home)
            conn = sqlite3.connect(f"file:{snapshot_path.as_posix()}?mode=ro", uri=True)
            try:
                boundary = _snapshot_ledger_boundary(conn)
                workspace_paths, host_paths = _snapshot_provenance(conn)
                table_entries = {
                    table: _write_table(conn, table, tables_dir)
                    for table in EXPORTED_TABLES
                }
            finally:
                conn.close()

            blob_entries = [
                _write_blob(
                    store, ref.sha256, blobs_dir, zstd_level=settings.storage.zstd_level
                )
                for ref in store.iter_blobs()
            ]

            roots = FILE_TREE_ROOTS + ((WORKSPACE_ROOT,) if include_workspaces else ())
            file_entries, skipped_symlinks = _write_files_tree(home, files_dir, roots)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

        manifest = {
            "schema": BACKUP_SCHEMA,
            "format_version": FORMAT_VERSION,
            "paa_version": __version__,
            "created_at": created_at,
            "schema_version": SCHEMA_VERSION,
            "substrate": {"relational": "sqlite", "coldlake": "filesystem"},
            "snapshot": {
                "method": "sqlite-backup-api",
                "boundary": boundary,
                "consistent": True,
            },
            "tables": table_entries,
            "blobs": blob_entries,
            "files": file_entries,
            "derived": {
                "excluded_tables": list(DERIVED_EXCLUDED_TABLES),
                "rebuild": list(REBUILD_INSTRUCTIONS),
            },
            "signing_material": _signing_material(home),
            "secrets_excluded": list(SECRET_EXCLUDED_PATHS),
            "provenance": {
                "workspace_paths": workspace_paths,
                "absolute_host_paths": host_paths,
            },
        }
        write_manifest(staging, manifest)

        # The publish: one rename, on the same filesystem (the staging
        # directory is a sibling of the target). POSIX replaces an empty
        # target directory; a target that appeared non-empty mid-export
        # refuses the publish rather than merging into it.
        try:
            staging.rename(out_dir)
        except OSError as exc:
            raise BackupRefusal(
                f"could not publish the export to {str(out_dir)!r} ({exc}) — the "
                "target appeared or filled up mid-export; nothing was merged "
                "into it and the staged set was discarded"
            ) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    result = ExportResult(
        root=out_dir,
        boundary=boundary,
        ledger_rows=table_entries[LEDGER_TABLE]["rows"],
        table_rows={t: e["rows"] for t, e in table_entries.items()},
        blob_count=len(blob_entries),
        blob_bytes=sum(entry["size_bytes"] for entry in blob_entries),
        file_count=len(file_entries),
        file_bytes=sum(entry["size_bytes"] for entry in file_entries),
        skipped_symlinks=skipped_symlinks,
        created_at=created_at,
    )
    log.info(
        "backup.exported",
        root=str(out_dir),
        boundary=boundary,
        ledger_rows=result.ledger_rows,
        blobs=result.blob_count,
        files=result.file_count,
    )
    return result
