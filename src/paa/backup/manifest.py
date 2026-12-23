"""The ``paa-backup/1`` manifest — the portable backup set's contract head.

Spec §6.1 asks for a backup that can be *verified* and *restored* on a
clean machine; INV-09's design (the approved D2 report) settles the shape: a
**directory**, not one file — manifest + per-table JSONL + blobs + files —
because the data set spans a relational DB, a content-addressed blob store
and user-data file trees, and a single archive would lose per-artifact
verifiability. This module is the manifest: the versioned, additive-only
head of that directory set.

Format identity and its rule
----------------------------
``schema`` is ``"paa-backup/1"`` and ``format_version`` is ``1``. Additive
changes only within ``/1``: a new field must be optional and a consumer must
survive encountering it (unknown top-level keys are *collected and
reported*, never fatal — the same discipline ``paa-export/1`` pins
[VERIFIED src/paa/ledger/export.py:46-49]). A shape change is ``/2``, a new
module docstring paragraph, and a refusal here until it exists: a manifest
whose ``format_version`` this build does not know is refused *by name*
("export is from format version 2; this build reads paa-backup/1"), never
best-effort parsed.

What travels and what does not (D-005 rulings, binding)
--------------------------------------------------------
Source-of-truth and user-data tables travel (:data:`EXPORTED_TABLES`).
Derived, telemetry and operational tables do not
(:data:`DERIVED_EXCLUDED_TABLES`): the correlation head and snapshots are
replay products, FTS/vector/graph are rebuildable from relational truth,
``hot_serving_execution_runs`` and ``improvement_*`` are telemetry the ORCH
ruled derived (D-005 [VERIFIED docs/agent-ops/20261221-completion/01-work-ledger.md:49]),
queue state is machine-local (leases expire; in-flight work is recovered by
the boot sweep, never by shipping claimed messages), and
``schema_migrations`` is the *target's* business — the importer's build
brings its own version and refuses mismatches.

The specialist install state travels too (R-FIN-002's ruling, CARRY):
``marketplace_specialist_packages`` and
``marketplace_specialist_revocations`` are *operator* state, not derived
state — the evidence row is the record of a gate-passed install
(``specialist_installer.py``'s own table, module-owned beside its gates) and
the revocation store is audit/trust history (a revoked digest must stay
revoked after a restore) — and the ``specialists/installed`` tree carries
the digest-bound payload bytes those rows resolve to
[VERIFIED src/paa/marketplace/specialist_installer.py:224-227]. Their rows
are plain TEXT and the tree is ordinary files, so they travel exactly like
the sibling marketplace tables and the skills trees. This addition is
*additive within ``/1``* by the format rule above: the two table entries are
new members of an existing list (an older reader collects them as unknown
tables and skips them — exactly the path its parser was built with), and
the tree is new file paths, which no reader rejects.

Secrets never travel: :data:`SECRET_EXCLUDED_PATHS` is the exclusion list
the manifest states (and the exporter enforces through
:func:`is_secret_excluded_path`, the one place the vocabulary is applied —
single-name entries match as path *components* at any depth, so a nested
``workspaces/<task>/.env`` is excluded exactly as a root ``.env`` is);
the attest key's *identity*
(``key_id`` — a SHA-256 over the public half's base64 text, an identifier,
not secret material [VERIFIED src/paa/attest/bundle.py:166-168]) travels in
``signing_material`` so a restored install can report whether its key can
re-verify the source's signed evidence. The specialist evidence rows carry
publisher *public* keys and signatures — evidence material, not credentials,
the same posture ``marketplace_trusted_keys.public_key`` already travels
with — and the exporter's secret-shape row scan applies to them exactly as
to every other row: a secret-shaped value in one is a refusal, never a
shipped backup.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paa.backup.errors import BackupRefusal
from paa.storage.relational.database import SCHEMA_VERSION

__all__ = [
    "BACKUP_SCHEMA",
    "BOUNDARIES",
    "BOUNDARY_BLOBS",
    "BOUNDARY_FILES",
    "BOUNDARY_LEDGER",
    "BOUNDARY_MANIFEST",
    "BOUNDARY_REBUILD",
    "BOUNDARY_TABLES",
    "BOUNDARY_VERIFY",
    "DERIVED_EXCLUDED_TABLES",
    "EXPORTED_TABLES",
    "FILE_TREE_ROOTS",
    "FORMAT_VERSION",
    "LEDGER_TABLE",
    "MAX_JSONL_LINE_BYTES",
    "MAX_LIST_ENTRIES",
    "MAX_MANIFEST_BYTES",
    "MAX_TABLE_ROWS",
    "REBUILD_INSTRUCTIONS",
    "SECRET_EXCLUDED_PATHS",
    "WORKSPACE_ROOT",
    "Manifest",
    "is_hex64_digest",
    "is_secret_excluded_path",
    "load_manifest",
    "manifest_bytes",
    "parse_manifest",
    "safe_relative_path",
    "write_manifest",
]

#: The format's identity. Additive-only within ``/1``; a shape change is
#: ``/2`` and a new module docstring paragraph (mirroring ``EXPORT_SCHEMA``).
BACKUP_SCHEMA = "paa-backup/1"

#: The version of this manifest shape the exporter writes and the importer
#: accepts. A manifest with any other value is refused by name — there is
#: no downgrade or upgrade path inside v1, only refusal.
FORMAT_VERSION = 1

#: Where the manifest lives inside a backup root.
MANIFEST_NAME = "manifest.json"

#: The ledger is its own import phase (chain-verified raw restore), so its
#: name is pinned rather than implied by position in :data:`EXPORTED_TABLES`.
LEDGER_TABLE = "system_state_ledger"

#: Source-of-truth + user-data tables, in the order the exporter writes and
#: the importer restores them. The order is the FK dependency order first
#: (signals before the artifacts that reference them, entities before the
#: facts/relationships/task-vault that reference them), with free tables
#: after; the ledger is first because it is the phase the import's
#: chain-verification and idempotent re-run are built around.
EXPORTED_TABLES: tuple[str, ...] = (
    LEDGER_TABLE,
    "cold_lake_signals",
    "cold_lake_artifacts_archive",
    "hot_serving_entity_index",
    "hot_serving_active_facts",
    "hot_serving_unresolved_buffer",
    "hot_serving_relationships",
    "hot_serving_sessions",
    "hot_serving_task_workspaces_vault",
    "hot_serving_agent_registry",
    "hot_serving_evaluation_results",
    "hot_serving_memory_registry",
    "marketplace_packages",
    "marketplace_trusted_keys",
    # R-FIN-002 (CARRY): the specialist install evidence and the revocation
    # store — operator state, not derived. Free tables (plain TEXT columns,
    # no FK dependencies; module-owned by the installer/registry and created
    # on both sides by the owning module's own idempotent ensure).
    "marketplace_specialist_packages",
    "marketplace_specialist_revocations",
)

#: Tables deliberately NOT exported, and why the import rebuilds or ignores
#: each (this list is carried verbatim into the manifest's ``derived``
#: block so the set is self-describing on a clean machine):
DERIVED_EXCLUDED_TABLES: tuple[str, ...] = (
    "system_state_correlation_head",  # replay of the ledger rebuilds it
    "system_state_snapshots",  # optimisation, replay product
    "hot_serving_recovery_marks",  # crash-window checkpoints, machine-local
    "hot_serving_execution_runs",  # telemetry, D-005: derived
    "hot_serving_policy_rules",  # derived from the repo policy file
    "hot_serving_skill_registry",  # mirror of the skills dirs, rescan
    "improvement_reflections",  # analytics, D-005: derived
    "improvement_skill_weights",  # analytics, D-005: derived
    "queue_messages",  # machine-local operational state, D-005: excluded
    "queue_locks",  # leases, expiry-based, machine-local
    "schema_migrations",  # the target build's own version log
)

#: The rebuild contract for the derived state the manifest excludes —
#: documentation *and* an operative map: the import performs the ledger
#: replay (correlation head) and lands facts with ``embedding_status=
#: 'pending'``; the rest are rebuilt by the runtime's own scans.
REBUILD_INSTRUCTIONS: tuple[str, ...] = (
    "correlation_head:replay-ledger",
    "fts:entity-insert-triggers",
    "vector:reembed-pending-facts",
    "graph:rebuild-from-relationships",
    "skill_registry:rescan-skills-dirs",
    "policy_rules:repo-policy-file",
)

#: Secret material never bundled. The exporter's file walk skips these
#: paths outright — single-name entries (``.env``, ``api-token``,
#: ``credentials/``) as *components* at any depth, rooted entries anchored
#: at the home root (see :func:`is_secret_excluded_path`, the one place
#: the list is applied) — and the manifest states the list so a reader can
#: see the boundary was deliberate, not an omission.
SECRET_EXCLUDED_PATHS: tuple[str, ...] = (
    "attest/attest-key.json",
    "attest-key.json",
    "credentials/",
    "api-token",
    ".env",
    "state/workspace_restore_backups/",
)

#: User-data file trees that travel under ``files/`` (home-relative).
#: ``attest`` is listed *without* its key: the walk skips ``attest-key.json``
#: wherever it appears (in :data:`SECRET_EXCLUDED_PATHS`) and carries the
#: signed evidence bundles only. ``specialists/installed`` is the
#: installer's digest-bound payload tree — the precise sub-root the layout's
#: own constant names [VERIFIED src/paa/marketplace/specialist_installer.py:227]
#: — mirroring ``skills/installed``: the rows above resolve into it, so a
#: backup that carried the rows but not the bytes would restore evidence
#: that cannot execute (R-FIN-002).
FILE_TREE_ROOTS: tuple[str, ...] = (
    "vault",
    "threads",
    "sessions",
    "skills/personal",
    "skills/installed",
    "specialists/installed",
    "pipelines",
    "attest",
    "observe",
    "record",
)

#: Workspaces travel by default (rollback/evidence references point into
#: them) with an export opt-out — they can be huge host-mutated trees.
WORKSPACE_ROOT = "workspaces"

#: The durable-boundary vocabulary of an import (INV-09 §6 / fault class 10).
#: ``ledger-batch-k`` is the ``ledger`` boundary at batch granularity: the
#: journal records how many ledger batches have committed, so the
#: interruption tests can target exactly one batch line.
BOUNDARY_MANIFEST = "manifest"
BOUNDARY_BLOBS = "blobs"
BOUNDARY_LEDGER = "ledger"
BOUNDARY_TABLES = "tables"
BOUNDARY_FILES = "files"
BOUNDARY_REBUILD = "rebuild"
BOUNDARY_VERIFY = "verify"

#: The ordered boundary set, as one nameable object for tests and reports.
BOUNDARIES: tuple[str, ...] = (
    BOUNDARY_MANIFEST,
    BOUNDARY_BLOBS,
    BOUNDARY_LEDGER,
    BOUNDARY_TABLES,
    BOUNDARY_FILES,
    BOUNDARY_REBUILD,
    BOUNDARY_VERIFY,
)

#: Bounds that make a hostile manifest a refusal rather than a memory
#: hazard. Every cap is stated to the operator in the refusal that trips it.
MAX_MANIFEST_BYTES = 64 * 1024 * 1024
MAX_LIST_ENTRIES = 1_000_000
MAX_TABLE_ROWS = 5_000_000
MAX_JSONL_LINE_BYTES = 16 * 1024 * 1024

_HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
_TABLE_NAME = re.compile(r"\A[a-z_][a-z0-9_]*\Z")
_UNSAFE_PATH_CHARS = re.compile(r"[\x00-\x1f\\\:\*\?\`]")


@dataclass(frozen=True)
class TableEntry:
    """One exported table's JSONL file as the manifest pins it."""

    rows: int
    sha256: str
    file: str
    columns: tuple[str, ...] | None = None


@dataclass(frozen=True)
class BlobEntry:
    """One blob as it travels: digest-named file, both sizes stated."""

    sha256: str
    size_bytes: int
    compressed_bytes: int
    file: str


@dataclass(frozen=True)
class FileEntry:
    """One user-data file, home-relative, with its digest and size."""

    path: str
    sha256: str
    size_bytes: int
    file: str


@dataclass(frozen=True)
class Manifest:
    """The parsed, validated manifest.

    ``unknown_top_level`` carries every key this build did not recognise —
    the additive-only rule means those keys survive parsing (this object
    keeps the manifest's own bytes for the identity digest, and the report
    doors surface the names) rather than failing the read.
    """

    format_version: int
    paa_version: str
    created_at: str
    schema_version: int
    snapshot_method: str
    snapshot_boundary: int
    tables: dict[str, TableEntry]
    blobs: tuple[BlobEntry, ...]
    files: tuple[FileEntry, ...]
    unknown_top_level: tuple[str, ...] = field(default=())
    unknown_tables: tuple[str, ...] = field(default=())
    # The manifest's own bytes — identity for the import journal.
    manifest_sha256: str = ""


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------


def safe_relative_path(value: str, *, where: str) -> tuple[str, ...]:
    """Validate ``value`` as a lexically safe relative POSIX path.

    Returns its parts. A path that is absolute, empty, ``..``-bearing, or
    carries a separator/anchor character that means something different to
    a filesystem (``\\``, ``:``, NULs, control chars) is a traversal-shaped
    input and is refused with the artifact named — the manifest's file
    fields become filesystem writes on import, so this is the one place a
    hostile manifest must not reach past.
    """
    if not value or value.startswith("/") or len(value) > 4096:
        raise BackupRefusal(f"{where}: path is not a non-empty relative POSIX path: {value!r}")
    parts = value.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise BackupRefusal(
                f"{where}: path carries an empty or parent-escaping component: {value!r}"
            )
    if _UNSAFE_PATH_CHARS.search(value):
        raise BackupRefusal(
            f"{where}: path carries a character refused in a backup path: {value!r}"
        )
    return tuple(parts)


def _hex64(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _HEX64.match(value):
        raise BackupRefusal(f"{where}: expected a 64-char lowercase hex digest, got {value!r}")
    return value


def is_hex64_digest(value: str) -> bool:
    """Whether ``value`` has the digest shape the format calls an address.

    The one shape rule this module owns (``_HEX64``), as a predicate: the
    importer's blob-reference census needs it to tell a CAS address from a
    checksum-shaped value that is not one — the same distinction the
    manifest's own ``sha256`` validators enforce, stated once.
    """
    return _HEX64.match(value) is not None


def is_secret_excluded_path(rel: str) -> bool:
    """Whether a home-relative path is secret material the set must not carry.

    The one place :data:`SECRET_EXCLUDED_PATHS` is applied, so the export
    walk and any future reader resolve the vocabulary the same way. Two
    shapes of entry, both honored:

    * A *rooted* entry (``attest/attest-key.json``, the restore-backup
      tree under ``state/``) anchors at the home root: an exact match,
      or a prefix for a directory entry.
    * A *single-name* entry (``.env``, ``api-token``, ``attest-key.json``,
      ``credentials/``) declares a *component* name, not a rooted position:
      the file walk excludes the name wherever it appears — a file *named*
      ``.env``, ``api-token`` or ``attest-key.json`` at any depth, and a
      file lying under *any* ``credentials`` component — because untrusted
      work (plan-step commands, git clones) drops credentials exactly
      there, inside the walked trees, where a root-anchored-only read would
      carry them byte-exact. ``attest-key.json`` is a name entry *and* a
      rooted entry: the real signing key (``private_b64`` included) copied
      into a walked tree ships the same secret as a root key would, so it
      is excluded from either position. The root-anchored matches are the
      subset where the component happens to sit at the root.
    """
    parts = rel.split("/")
    parent_parts = parts[:-1]
    for entry in SECRET_EXCLUDED_PATHS:
        if len(entry.rstrip("/").split("/")) > 1:
            # A rooted path: anchored at the home root only.
            if rel == entry or (entry.endswith("/") and rel.startswith(entry)):
                return True
        elif entry.endswith("/"):
            # A directory name: the file lies under a component so named.
            if entry.rstrip("/") in parent_parts:
                return True
        elif entry in parts:
            # A file name: any component so named — the file's own name,
            # or a parent directory the file sits under.
            return True
    return False


def _int_at_least(value: Any, minimum: int, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise BackupRefusal(f"{where}: expected an integer >= {minimum}, got {value!r}")
    return value


def _check_entry_cap(count: int, where: str) -> None:
    if count > MAX_LIST_ENTRIES:
        raise BackupRefusal(
            f"{where}: {count} entries exceeds the {MAX_LIST_ENTRIES} cap — "
            "an oversized manifest is a refusal, not a slow import"
        )


# ---------------------------------------------------------------------------
# Parsing / writing
# ---------------------------------------------------------------------------


def parse_manifest(data: Any) -> Manifest:
    """Parse and validate one manifest object against ``paa-backup/1``.

    Every refusal names the field and the pair of values in play. The
    ``schema_version`` gate is exact-equality in v1 — a newer manifest is
    refused as "from a newer schema", an older one as "from an older
    schema"; there is no silent partial import in either direction
    (mirroring the migration runner's refusal of a newer database
    [VERIFIED src/paa/storage/relational/migrations.py:2139-2143]).
    """
    if not isinstance(data, dict):
        raise BackupRefusal("manifest.json does not hold a JSON object")

    schema = data.get("schema")
    if schema != BACKUP_SCHEMA:
        raise BackupRefusal(
            f"backup schema is {schema!r}, this build reads {BACKUP_SCHEMA!r}"
        )

    format_version = data.get("format_version")
    if format_version != FORMAT_VERSION:
        raise BackupRefusal(
            f"manifest format_version is {format_version!r}, this build reads "
            f"paa-backup/{FORMAT_VERSION} — refusing rather than guessing at a "
            "newer or older shape"
        )

    schema_version = data.get("schema_version")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise BackupRefusal(f"manifest schema_version is not an integer: {schema_version!r}")
    if schema_version != SCHEMA_VERSION:
        newer = "newer" if schema_version > SCHEMA_VERSION else "older"
        raise BackupRefusal(
            f"export is from a {newer} schema (manifest schema_version="
            f"{schema_version}, this build's is {SCHEMA_VERSION}); refusing — "
            "no downgrade or cross-version import exists in v1"
        )

    paa_version = data.get("paa_version")
    if not isinstance(paa_version, str) or not paa_version:
        raise BackupRefusal(f"manifest paa_version is not a non-empty string: {paa_version!r}")
    created_at = data.get("created_at")
    if not isinstance(created_at, str) or not created_at:
        raise BackupRefusal(f"manifest created_at is not a non-empty string: {created_at!r}")

    snapshot = data.get("snapshot")
    if not isinstance(snapshot, dict):
        raise BackupRefusal("manifest.snapshot is not an object")
    snapshot_method = snapshot.get("method")
    if not isinstance(snapshot_method, str) or not snapshot_method:
        raise BackupRefusal(
            f"manifest.snapshot.method is not a non-empty string: {snapshot_method!r}"
        )
    snapshot_boundary = _int_at_least(snapshot.get("boundary", 0), 0, "manifest.snapshot.boundary")

    raw_tables = data.get("tables")
    if not isinstance(raw_tables, dict) or not raw_tables:
        raise BackupRefusal("manifest.tables is not a non-empty object")
    _check_entry_cap(len(raw_tables), "manifest.tables")
    tables: dict[str, TableEntry] = {}
    unknown_tables: list[str] = []
    for name, entry in raw_tables.items():
        if not isinstance(name, str) or not _TABLE_NAME.match(name):
            raise BackupRefusal(f"manifest.tables key is not a table name: {name!r}")
        if not isinstance(entry, dict):
            raise BackupRefusal(f"manifest.tables[{name!r}] is not an object")
        where = f"manifest.tables[{name!r}]"
        rows = _int_at_least(entry.get("rows"), 0, f"{where}.rows")
        if rows > MAX_TABLE_ROWS:
            raise BackupRefusal(
                f"{where}.rows is {rows}, over the {MAX_TABLE_ROWS} cap — refusing "
                "rather than streaming an unbounded table"
            )
        sha = _hex64(entry.get("sha256"), f"{where}.sha256")
        expected_file = f"tables/{name}.jsonl"
        file_value = entry.get("file")
        if file_value != expected_file:
            raise BackupRefusal(
                f"{where}.file must be exactly {expected_file!r}, got {file_value!r}"
            )
        columns_raw = entry.get("columns")
        columns: tuple[str, ...] | None = None
        if columns_raw is not None:
            if (
                not isinstance(columns_raw, list)
                or not columns_raw
                or not all(isinstance(c, str) and c for c in columns_raw)
            ):
                raise BackupRefusal(f"{where}.columns is not a non-empty list of names")
            columns = tuple(columns_raw)
        tables[name] = TableEntry(rows=rows, sha256=sha, file=file_value, columns=columns)
        if name not in EXPORTED_TABLES:
            unknown_tables.append(name)

    raw_blobs = data.get("blobs")
    if not isinstance(raw_blobs, list):
        raise BackupRefusal("manifest.blobs is not a list")
    _check_entry_cap(len(raw_blobs), "manifest.blobs")
    blobs: list[BlobEntry] = []
    seen_blob_sizes: dict[str, tuple[int, int]] = {}
    for i, entry in enumerate(raw_blobs):
        where = f"manifest.blobs[{i}]"
        if not isinstance(entry, dict):
            raise BackupRefusal(f"{where} is not an object")
        sha = _hex64(entry.get("sha256"), f"{where}.sha256")
        size = _int_at_least(entry.get("size_bytes"), 0, f"{where}.size_bytes")
        compressed = _int_at_least(
            entry.get("compressed_bytes"), 0, f"{where}.compressed_bytes"
        )
        suffix = ".zst" if entry.get("file", "").endswith(".zst") else ".bin"
        expected_file = f"blobs/{sha}{suffix}"
        file_value = entry.get("file")
        if file_value != expected_file:
            raise BackupRefusal(
                f"{where}.file must be exactly {expected_file!r} (the digest is the "
                f"name), got {file_value!r}"
            )
        sizes = (size, compressed)
        if sha in seen_blob_sizes and seen_blob_sizes[sha] != sizes:
            raise BackupRefusal(
                f"{where}: digest {sha} appears twice with different sizes "
                f"({seen_blob_sizes[sha]} vs {sizes}) — a contradiction, not a set"
            )
        if sha not in seen_blob_sizes:
            seen_blob_sizes[sha] = sizes
            blobs.append(
                BlobEntry(
                    sha256=sha,
                    size_bytes=size,
                    compressed_bytes=compressed,
                    file=file_value,
                )
            )

    raw_files = data.get("files")
    if not isinstance(raw_files, list):
        raise BackupRefusal("manifest.files is not a list")
    _check_entry_cap(len(raw_files), "manifest.files")
    files: list[FileEntry] = []
    seen_file_paths: set[str] = set()
    for i, entry in enumerate(raw_files):
        where = f"manifest.files[{i}]"
        if not isinstance(entry, dict):
            raise BackupRefusal(f"{where} is not an object")
        path_value = entry.get("path")
        if not isinstance(path_value, str):
            raise BackupRefusal(f"{where}.path is not a string: {path_value!r}")
        safe_relative_path(path_value, where=f"{where}.path")
        if path_value in seen_file_paths:
            raise BackupRefusal(f"{where}.path {path_value!r} appears twice")
        seen_file_paths.add(path_value)
        sha = _hex64(entry.get("sha256"), f"{where}.sha256")
        size = _int_at_least(entry.get("size_bytes"), 0, f"{where}.size_bytes")
        file_value = entry.get("file")
        if file_value != f"files/{path_value}":
            raise BackupRefusal(
                f"{where}.file must be exactly 'files/{path_value}', got {file_value!r}"
            )
        files.append(
            FileEntry(path=path_value, sha256=sha, size_bytes=size, file=file_value)
        )

    known_top_level = {
        "schema", "format_version", "paa_version", "created_at", "schema_version",
        "substrate", "snapshot", "tables", "blobs", "files", "derived",
        "signing_material", "secrets_excluded", "provenance",
    }
    unknown_top_level = tuple(
        name for name in data if name not in known_top_level
    )

    return Manifest(
        format_version=format_version,
        paa_version=paa_version,
        created_at=created_at,
        schema_version=schema_version,
        snapshot_method=snapshot_method,
        snapshot_boundary=snapshot_boundary,
        tables=dict(tables),
        blobs=tuple(blobs),
        files=tuple(files),
        unknown_top_level=unknown_top_level,
        unknown_tables=tuple(unknown_tables),
    )


def manifest_bytes(manifest: dict[str, Any]) -> bytes:
    """The manifest's deterministic serialisation.

    Sorted keys, two-space indent, LF newline — the file is operator-
    readable (a directory backup is inspectable-by-design) and byte-stable
    for a given object. ``created_at`` is deliberately *not* deterministic:
    it is the one field that names when the backup was taken.
    """
    return (json.dumps(manifest, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )


def write_manifest(root: Path, manifest: dict[str, Any]) -> bytes:
    """Write ``root/manifest.json``; return the bytes written.

    The manifest is the LAST artifact the exporter writes: everything it
    names (tables, blobs, files) already exists on disk, so a reader that
    finds a manifest can trust that its subject set is complete.
    """
    payload = manifest_bytes(manifest)
    (root / MANIFEST_NAME).write_bytes(payload)
    return payload


def load_manifest(root: Path) -> Manifest:
    """Read and validate ``root/manifest.json``; refuse loudly otherwise.

    The read is bounded (:data:`MAX_MANIFEST_BYTES`) — an "oversized
    manifest" is a named refusal, never a slow parse.
    """
    path = root / MANIFEST_NAME
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise BackupRefusal(
            f"backup root {str(root)!r} has no {MANIFEST_NAME} — not a paa-backup/1 set"
        ) from exc
    except OSError as exc:
        raise BackupRefusal(f"{MANIFEST_NAME} is not readable: {exc}") from exc
    if len(raw) > MAX_MANIFEST_BYTES:
        raise BackupRefusal(
            f"{MANIFEST_NAME} is {len(raw)} bytes, over the {MAX_MANIFEST_BYTES} cap"
        )
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupRefusal(f"{MANIFEST_NAME} is not valid JSON: {exc}") from exc
    parsed = parse_manifest(data)
    return Manifest(
        format_version=parsed.format_version,
        paa_version=parsed.paa_version,
        created_at=parsed.created_at,
        schema_version=parsed.schema_version,
        snapshot_method=parsed.snapshot_method,
        snapshot_boundary=parsed.snapshot_boundary,
        tables=parsed.tables,
        blobs=parsed.blobs,
        files=parsed.files,
        unknown_top_level=parsed.unknown_top_level,
        unknown_tables=parsed.unknown_tables,
        manifest_sha256=hashlib.sha256(raw).hexdigest(),
    )
