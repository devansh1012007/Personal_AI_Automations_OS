"""The production specialist install-registry (C1) and the C6 orphan sweep.

Wave 4 shipped the specialist installer and the §7.4 runtime as test-only
code: ``Runtime.build`` never passed a ``package_trust_boundary``, so
dispatch gate 10 answered ``UNTRUSTED_PACKAGE`` for every package-bound row
(the honest fail-closed default), and no production
:class:`~paa.marketplace.specialist_runtime.SpecialistInstallRegistry`
existed to answer it any other way. This module is that registry — the
read model over the installer's own evidence table
(``marketplace_specialist_packages``, module-owned beside its gates) — plus
the two pieces the crash-window analysis (interop §7.3's named deferral)
said the boot path owes it:

* **the digest column** — the evidence table never persisted the .paapkg
  package digest, so a DB-backed ``record_for_package`` could not answer
  from the row as persisted (W0-INV-04 §8, the blocker-level fact). The
  column is added here, additively, on a module-owned table that lives in
  no shared schema file;
* **the revocation store** — ``marketplace_specialist_revocations``, one
  row per package digest, additive and idempotent, because a revocation is
  evidence and evidence is never rewritten;
* **the reconcile sweep (:func:`SpecialistInstallRegistry.reconcile_staging`)**
  — at boot, recovers abandoned replacement transactions (guarded by the
  per-package ``flock`` lock and ``.<version>.tx.json`` marker, verified
  by digest against the registry row before restoring a backup or finalizing
  a swap) and deletes orphaned plain ``<version>`` directories with no row.

Engine scope, stated honestly: this registry serves the embedded SQLite
backend — the evidence lives in a local file the standard library can read
synchronously, and the
:class:`~paa.marketplace.specialist_runtime.SpecialistInstallRegistry`
Protocol is synchronous (dispatch gate 10 cannot await). A PostgreSQL
backend has no such synchronous path in this tree, so the composition root
wires no boundary there and dispatch keeps its documented fail-closed
default; a synchronous psycopg read model is the named follow-up.

The digest framing: the installer registers a package under its
version-prefixed content hash (``v2:<hex64>``, ``SkillPackage.hash_files``),
while the manifest layer's ``source_package_digest`` is validated to the
bare ``[0-9a-f]{64}`` shape the §7.2 closed contract mandates — the exact
string gate 10 consults and revocation keys. The evidence row therefore
stores the digest with its framing prefix stripped (the same strip
:func:`paa.marketplace.specialist_installer._payload_digest` performs), so
one column serves the one key the dispatch side actually holds. The
installer's in-memory records keep the verbatim prefixed string — the
§7.4 runtime's contract with records is untouched.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import Final

import structlog

from paa.agents.manifest import SubagentManifest
from paa.core.errors import PaaError
from paa.marketplace.specialist_installer import (
    _DECLARATION_MEMBER,
    _INSTALLED_SUBPATH,
    _LOCK_DIR_NAME,
    _SPECIALIST_REGISTRY_DDL,
    _TX_MARKER_SUFFIX,
    REVIEW_ARTIFACT_NAME,
    SPECIALIST_REGISTRY_TABLE,
    TX_MARKER_SCHEMA,
    _payload_digest,
    _release_package_lock,
    _remove_tx_marker,
    _try_package_lock,
)
from paa.marketplace.specialist_package import InstallGateEvidence, SpecialistDeclaration
from paa.marketplace.specialist_runtime import (
    ARTIFACT_DRIFT,
    SpecialistInstallRecord,
)

__all__ = [
    "SPECIALIST_REVOCATIONS_TABLE",
    "SpecialistInstallRegistry",
    "StagedTreeDigests",
    "manifest_row",
]

log = structlog.get_logger(__name__)

#: The revocation store's home. One table, owned by this module, additive
#: beside the evidence table — the same ownership rule the evidence table
#: itself follows (module-owned, absent from the shared schema files, named
#: in the storage scan's allowlist with its reason).
SPECIALIST_REVOCATIONS_TABLE: Final = "marketplace_specialist_revocations"

#: DDL for the revocation store. ``package_digest`` is the primary key, so a
#: re-revoke is a no-op rather than a second opinion: the first event stays
#: authoritative, exactly the way gate evidence stays authoritative over the
#: row it cleared. Plain TEXT columns, so the same statement serves both
#: relational engines.
_REVOCATIONS_DDL: Final = (
    f"CREATE TABLE IF NOT EXISTS {SPECIALIST_REVOCATIONS_TABLE} ("
    " package_digest TEXT PRIMARY KEY,"
    " reason TEXT NOT NULL,"
    " revoked_at TEXT NOT NULL"
    ")"
)

#: The additive column (W0-INV-04 §8): the .paapkg digest the runtime
#: resolves, revokes and gate-10-checks by, with the framing prefix stripped
#: so the column holds the bare hex64 the manifest layer consults with.
_ADD_PACKAGE_DIGEST_DDL: Final = (
    f"ALTER TABLE {SPECIALIST_REGISTRY_TABLE} ADD COLUMN package_digest TEXT"
)

#: The longest reason a revocation may carry into the store — the same
#: budget every journal reason in this tree uses.
_MAX_REASON_CHARS: Final = 200


def _parse_evidence(raw: object) -> tuple[InstallGateEvidence, ...]:
    """The persisted gate-evidence list, parsed defensively.

    The column is JSON the installer wrote; a row that cannot be parsed back
    is a row whose evidence cannot be trusted, and the caller refuses the
    record (fail-closed) rather than guessing at a partial reading.
    """
    entries = json.loads(raw) if isinstance(raw, (str, bytes)) else None
    if not isinstance(entries, list):
        raise ValueError("gate_evidence is not a list")
    parsed: list[InstallGateEvidence] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("a gate-evidence entry is not an object")
        gate = entry.get("gate")
        passed = entry.get("passed")
        if not isinstance(gate, str) or not isinstance(passed, bool):
            raise ValueError("a gate-evidence entry lacks its gate/outcome pair")
        digests = entry.get("digests", {})
        if not isinstance(digests, dict):
            raise ValueError("a gate-evidence entry's digests are not an object")
        parsed.append(
            InstallGateEvidence(
                gate=gate,
                passed=passed,
                detail=str(entry.get("detail", "")),
                digests={str(k): str(v) for k, v in digests.items()},
            )
        )
    return tuple(parsed)


class SpecialistInstallRegistry:
    """The production install-registry over the evidence table + revocations.

    The four-method surface the §7.4 runtime and dispatch gate 10 consult
    (the :class:`~paa.marketplace.specialist_runtime.SpecialistInstallRegistry`
    Protocol, satisfied structurally), implemented over the installer's own
    table through a dedicated synchronous SQLite connection to the same
    file the runtime's async backend owns. Reads are per-consult — a
    package installed by another connection (the installer's) after this
    registry was built is still answered, because the installer commits
    before this connection reads; WAL permits the second reader.

    Every read is fail-closed: a row whose declaration or evidence cannot
    be parsed back answers ``None``/unknown — never a raise, and never a
    verdict that pretends to knowledge the table does not carry. A revoked
    read that itself fails answers *revoked* (with a warning): an
    unanswerable revocation question is not "not revoked", it is closed.
    """

    def __init__(self, db_path: Path | str, home: Path | str) -> None:
        # Autocommit (``isolation_level=None``): every statement is its own
        # transaction, so a second writer (the installer's async backend)
        # never observes this connection holding a read it finished with,
        # and this connection never holds a write open across a consult.
        self._conn = sqlite3.connect(str(db_path), isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._home = Path(home)

    @property
    def installed_root(self) -> Path:
        """``PAA_HOME/specialists/installed`` — the installer's staged root."""
        root = self._home
        for part in _INSTALLED_SUBPATH:
            root = root / part
        return root

    def dispose(self) -> None:
        """Release the dedicated connection — synchronously.

        The sync counterpart of :meth:`close`: callers that are themselves
        synchronous cannot ``await`` the async entry point, and calling it
        without awaiting drops a coroutine object that closes nothing —
        exactly the leak the ``_wire_specialists`` degrade arm had (its
        sync ``except`` arm held a connection it must close *now*, not a
        coroutine to abandon to GC). One implementation serves both entry
        points: ``close`` delegates here.
        """
        self._conn.close()

    async def close(self) -> None:
        """Release the dedicated synchronous connection.

        Async to sit in :meth:`paa.runtime.Runtime.close`'s closer list
        beside the substrate's own async teardowns; the body is the plain
        driver close of :meth:`dispose`. The runtime that built this
        registry is the one that closes it — a test or host that
        constructs one directly owns it itself.
        """
        self.dispose()

    # -- schema (module-owned, additive) -------------------------------------

    def ensure_tables(self) -> None:
        """Create the module-owned tables and add the digest column if absent.

        ``CREATE TABLE IF NOT EXISTS`` is a no-op on the second boot. The
        digest column is guarded: a table created by code that predates the
        column gets it added here; a table that already has it is left
        exactly as it is (the ALTER would be the only statement that could
        fail on a fresh shape, so it runs only when the column is missing).
        """
        self._conn.execute(_SPECIALIST_REGISTRY_DDL)
        columns = {
            row["name"]
            for row in self._conn.execute(
                # The table name is the module's own constant's table, spelled
                # out in the SQL literal: the statement has no interpolated
                # parts.
                "PRAGMA table_info(marketplace_specialist_packages)"
            )
        }
        if "package_digest" not in columns:
            try:
                self._conn.execute(_ADD_PACKAGE_DIGEST_DDL)
            except sqlite3.OperationalError:
                # Two boots raced the same guard; the column exists if the
                # loser of that race re-checks — and if it does not, the
                # read below is the honest failure, not a silent one.
                columns = {
                    row["name"]
                    for row in self._conn.execute(
                        "PRAGMA table_info(marketplace_specialist_packages)"
                    )
                }
                if "package_digest" not in columns:
                    raise
        self._conn.execute(_REVOCATIONS_DDL)

    # -- the Protocol surface (dispatch gate 10's questions) ------------------

    def record_for_package(self, package_digest: str) -> SpecialistInstallRecord | None:
        """The record registered under exactly ``package_digest``, or ``None``.

        The key is the bare hex64 digest (the manifest layer's consultation
        shape). A row written before the column existed answers ``None``
        — ``NULL`` never equals a digest — which is the fail-closed answer:
        a package whose digest the table never persisted is not a package
        this registry can vouch for.
        """
        row = self._fetch_one(
            # The table name is this module family's own constant's table,
            # spelled out in the SQL literal: the statement has no
            # interpolated parts.
            "SELECT declaration, gate_evidence, publisher_key_id, package_digest "
            "FROM marketplace_specialist_packages WHERE package_digest = ?",
            (package_digest,),
        )
        if row is None:
            return None
        record = self._record_from_row(row)
        if record is None:
            log.warning(
                "specialist_registry.row_unreadable",
                package_digest=package_digest[:12],
            )
        return record

    def records_for_manifest(self, subagent_manifest_id: str) -> tuple[
        SpecialistInstallRecord, ...
    ]:
        """Every record binding the named manifest id.

        The scan parses the ``declaration`` column in Python — the column is
        TEXT on both engines, and a json1/JSONB query would fork the engines
        over a filter one ``json.loads`` answers for a table whose row count
        is the operator's own install history.
        """
        rows = self._fetch_all(
            # The table name is this module family's own constant's table,
            # spelled out in the SQL literal: the statement has no
            # interpolated parts.
            "SELECT declaration, gate_evidence, publisher_key_id, package_digest "
            "FROM marketplace_specialist_packages"
        )
        records: list[SpecialistInstallRecord] = []
        for row in rows:
            record = self._record_from_row(row)
            if record is not None and record.manifest_id == subagent_manifest_id:
                records.append(record)
        return tuple(records)

    def installed_records(self) -> tuple[SpecialistInstallRecord, ...]:
        """Every readable install record — the boot projection's source.

        Rows whose ``package_digest`` is NULL (written before the column
        existed) are skipped: a record with no digest cannot bind a
        package-bound manifest row, and projecting it as unbound would
        dispatch it with no trust check at all.
        """
        rows = self._fetch_all(
            # The table name is this module family's own constant's table,
            # spelled out in the SQL literal: the statement has no
            # interpolated parts.
            "SELECT declaration, gate_evidence, publisher_key_id, package_digest "
            "FROM marketplace_specialist_packages"
        )
        records: list[SpecialistInstallRecord] = []
        for row in rows:
            if row["package_digest"] is None:
                continue
            record = self._record_from_row(row)
            if record is not None:
                records.append(record)
        return tuple(records)

    def is_revoked(self, package_digest: str) -> bool:
        """Whether the package digest is in the revocation set."""
        try:
            row = self._conn.execute(
                # The table name is this module's own constant's table,
                # spelled out in the SQL literal: the statement has no
                # interpolated parts.
                "SELECT 1 FROM marketplace_specialist_revocations "
                "WHERE package_digest = ?",
                (package_digest,),
            ).fetchone()
        except sqlite3.Error as exc:
            # Fail CLOSED: an unanswerable revocation question is not "not
            # revoked" — the verdict would then be a pass over a registry
            # the operator cannot read.
            log.warning(
                "specialist_registry.revocation_read_failed",
                error=str(exc),
                package_digest=package_digest[:12],
            )
            return True
        return row is not None

    def record_revocation(self, package_digest: str, reason: str) -> None:
        """Append one revocation event (additive; a re-revoke is a no-op).

        The first event stays authoritative — the same reason the gate
        evidence on the row it cleared does. Raises nothing a caller must
        catch to stay consistent: a revocation that cannot be persisted is
        a storage error the operator sees, not a silently-kept trust.
        """
        from paa.storage.relational.database import to_iso, utc_now

        self._conn.execute(
            # The table name is this module's own constant's table, spelled
            # out in the SQL literal: the statement has no interpolated parts.
            "INSERT INTO marketplace_specialist_revocations "
            "(package_digest, reason, revoked_at) VALUES (?,?,?) "
            "ON CONFLICT(package_digest) DO NOTHING",
            (package_digest, reason[:_MAX_REASON_CHARS], to_iso(utc_now())),
        )

    # -- row → record ---------------------------------------------------------

    def _record_from_row(self, row: sqlite3.Row) -> SpecialistInstallRecord | None:
        """The record one evidence row projects to, or ``None`` if unreadable.

        A NULL ``package_digest`` (a row written before the column existed)
        is unreadable in this sense too: stringifying it would fabricate a
        "None" digest that binds no package, and a fabricated binding is
        exactly what the manifest-digest-only resolve door must never start
        on. The install root is reconstructed from the layout's own keys
        (the row stores the installer's ``(package_name, version)``, and the
        installer stages at exactly those two components under
        ``installed_root``) — the row never persisted a path, so the path
        cannot drift from the layout that produced it.
        """
        digest = row["package_digest"]
        if not isinstance(digest, str):
            return None
        try:
            declaration = SpecialistDeclaration.parse(json.loads(row["declaration"]))
            gate_evidence = _parse_evidence(row["gate_evidence"])
        except (ValueError, TypeError, json.JSONDecodeError):
            return None
        install_root = (
            self.installed_root / declaration.package_name / declaration.package_version
        )
        return SpecialistInstallRecord(
            package_digest=digest,
            declaration=declaration,
            install_root=str(install_root),
            publisher_key_id=str(row["publisher_key_id"]),
            signature_algorithm=declaration.signature_algorithm,
            gate_evidence=gate_evidence,
        )

    def _fetch_one(self, sql: str, params: tuple[str, ...]) -> sqlite3.Row | None:
        try:
            row = self._conn.execute(sql, params).fetchone()
        except sqlite3.Error as exc:
            log.warning(
                "specialist_registry.read_failed", error=str(exc), sql=sql[:120]
            )
            return None
        # The connection's row factory is sqlite3.Row; the isinstance is the
        # honest narrowing mypy needs (a factory that stopped producing Row
        # is a registry that answers nothing, not a registry that guesses).
        return row if isinstance(row, sqlite3.Row) else None

    def _fetch_all(self, sql: str) -> list[sqlite3.Row]:
        try:
            return [
                row
                for row in self._conn.execute(sql)
                if isinstance(row, sqlite3.Row)
            ]
        except sqlite3.Error as exc:
            log.warning(
                "specialist_registry.read_failed", error=str(exc), sql=sql[:120]
            )
            return []

    # -- the C6 sweep & replacement crash recovery ----------------------------

    def reconcile_staging(self) -> int:
        """Recover abandoned replacement transactions and delete orphaned staging dirs.

        Two boot-time passes run under ``installed_root``:

        1. **Transaction recovery** (``.<version>.tx.json`` markers): acquires
           the per-package non-blocking ``flock`` lock first so a live
           installer is never touched. For an abandoned transaction, reads the
           DB row digests and verifies the actual tree digests before acting:
           if ``target`` already matches the row, stale staging/backup dirs and
           the marker are removed; if ``backup`` matches the row, it is
           atomically restored to ``target``; if ``staging`` matches both the
           row and the marker's recorded staged digests, it is promoted; if no
           tree matches (or the DB is unreadable), nothing is deleted or
           promoted and a warning is logged.
        2. **Orphan sweep** (plain ``<version>`` dirs): deletes any plain
           directory at ``installed/<name>/<version>/`` with no backing row.
           Dot-prefixed siblings without a transaction marker (``.staging-*``,
           ``.backup-*``) are never blindly promoted or deleted by name alone.

        Symlinks are never followed and never removed through. Idempotent: a
        second sweep finds nothing. Never raises out of boot.
        """
        root = self.installed_root
        if not root.is_dir():
            return 0
        reconciled = 0
        for name_dir in sorted(root.iterdir()):
            if (
                name_dir.is_symlink()
                or not name_dir.is_dir()
                or name_dir.name == _LOCK_DIR_NAME
            ):
                continue
            for entry in sorted(name_dir.iterdir()):
                if (
                    entry.is_symlink()
                    or not entry.is_file()
                    or not entry.name.startswith(".")
                    or not entry.name.endswith(_TX_MARKER_SUFFIX)
                ):
                    continue
                if self._recover_transaction(name_dir, entry):
                    reconciled += 1
            for version_dir in sorted(name_dir.iterdir()):
                if version_dir.is_symlink() or not version_dir.is_dir():
                    continue
                if version_dir.name.startswith("."):
                    # Bare hidden working trees without a transaction marker
                    # are never promoted or deleted by name alone.
                    continue
                backed = self._row_exists(
                    str(name_dir.name), str(version_dir.name)
                )
                if backed is None:
                    # Unknown is not "no row": deleting on an unreadable
                    # registry could delete a row-backed tree. Keep it.
                    continue
                if backed:
                    continue
                try:
                    shutil.rmtree(version_dir)
                except OSError as exc:
                    log.warning(
                        "specialist_registry.orphan_removal_failed",
                        path=str(version_dir),
                        error=str(exc),
                    )
                    continue
                reconciled += 1
                log.info(
                    "specialist_registry.orphan_removed",
                    package=name_dir.name,
                    version=version_dir.name,
                )
        return reconciled

    def _recover_transaction(self, name_dir: Path, marker: Path) -> bool:
        """Recover one abandoned replacement transaction described by ``marker``.

        Returns ``True`` when the transaction was resolved and its marker was
        removed, or ``False`` when it was live, invalid, unreadable, or
        ambiguous (leaving all files untouched for fail-closed handling).
        """
        try:
            payload = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            log.warning(
                "specialist_registry.tx_marker_unreadable",
                path=str(marker),
                error=str(exc),
            )
            return False
        if not isinstance(payload, dict) or payload.get("schema") != TX_MARKER_SCHEMA:
            log.warning(
                "specialist_registry.tx_marker_invalid",
                path=str(marker),
            )
            return False
        package_name = payload.get("package_name")
        version = payload.get("version")
        staging_name = payload.get("staging_dir")
        backup_name = payload.get("backup_dir")
        staged_content = payload.get("staged_content_digest")
        staged_manifest = payload.get("staged_manifest_digest")
        if (
            not isinstance(package_name, str)
            or package_name != name_dir.name
            or not isinstance(version, str)
            or not version
            or version.startswith(".")
            or "/" in version
            or "\\" in version
            or ".." in version
            or marker.name != f".{version}{_TX_MARKER_SUFFIX}"
            or not isinstance(staged_content, str)
            or not isinstance(staged_manifest, str)
        ):
            log.warning(
                "specialist_registry.tx_marker_invalid",
                path=str(marker),
            )
            return False
        staging = (
            _safe_sibling(name_dir, staging_name, f".{version}.staging-")
            if isinstance(staging_name, str)
            else None
        )
        if staging_name is not None and staging is None:
            log.warning(
                "specialist_registry.tx_marker_invalid",
                path=str(marker),
                field="staging_dir",
            )
            return False
        backup = (
            _safe_sibling(name_dir, backup_name, f".{version}.backup-")
            if isinstance(backup_name, str)
            else None
        )
        if backup_name is not None and backup is None:
            log.warning(
                "specialist_registry.tx_marker_invalid",
                path=str(marker),
                field="backup_dir",
            )
            return False
        target = name_dir / version
        if target.is_symlink():
            log.warning(
                "specialist_registry.tx_target_symlink",
                path=str(target),
            )
            return False

        try:
            lock_fd = _try_package_lock(self.installed_root, package_name, version)
        except OSError as exc:
            log.warning(
                "specialist_registry.tx_lock_failed",
                package=package_name,
                version=version,
                error=str(exc),
            )
            return False
        if lock_fd is None:
            # A live installer holds the lock; leave this transaction alone.
            log.debug(
                "specialist_registry.tx_live_skipped",
                package=package_name,
                version=version,
            )
            return False
        try:
            row_digests = self._row_digests(package_name, version)
            if row_digests is _DB_UNREADABLE:
                return False
            target_digest = _tree_digest(target)
            backup_digest = _tree_digest(backup) if backup is not None else None
            staging_digest = _tree_digest(staging) if staging is not None else None

            if isinstance(row_digests, tuple):
                row_content, row_manifest = row_digests
                if target_digest == row_content:
                    _remove_tree(staging)
                    _remove_tree(backup)
                    _remove_tx_marker(marker)
                    log.info(
                        "specialist_registry.tx_finalized",
                        package=package_name,
                        version=version,
                    )
                    return True
                if backup is not None and backup_digest == row_content:
                    try:
                        if target.exists():
                            shutil.rmtree(target)
                        backup.replace(target)
                    except OSError as exc:
                        log.warning(
                            "specialist_registry.tx_restore_failed",
                            package=package_name,
                            version=version,
                            error=str(exc),
                        )
                        return False
                    _remove_tree(staging)
                    _remove_tx_marker(marker)
                    log.info(
                        "specialist_registry.tx_backup_restored",
                        package=package_name,
                        version=version,
                    )
                    return True
                if (
                    staging is not None
                    and staging_digest == row_content
                    and staged_content == row_content
                    and staged_manifest == row_manifest
                ):
                    try:
                        if target.exists():
                            shutil.rmtree(target)
                        staging.replace(target)
                    except OSError as exc:
                        log.warning(
                            "specialist_registry.tx_promote_failed",
                            package=package_name,
                            version=version,
                            error=str(exc),
                        )
                        return False
                    _remove_tree(backup)
                    _remove_tx_marker(marker)
                    log.info(
                        "specialist_registry.tx_staging_promoted",
                        package=package_name,
                        version=version,
                    )
                    return True
                log.warning(
                    "specialist_registry.tx_recovery_ambiguous",
                    package=package_name,
                    version=version,
                )
                return False

            # No DB row exists: the replacement never committed. Clean up the
            # uncommitted artifacts (and target only if it holds the staged
            # uncommitted payload).
            _remove_tree(staging)
            _remove_tree(backup)
            if target_digest == staged_content:
                _remove_tree(target)
            _remove_tx_marker(marker)
            log.info(
                "specialist_registry.tx_uncommitted_cleaned",
                package=package_name,
                version=version,
            )
            return True
        finally:
            _release_package_lock(lock_fd)

    def _row_digests(
        self, package_name: str, version: str
    ) -> tuple[str, str] | object | None:
        """Return ``(content_digest, manifest_digest)``, ``None``, or ``_DB_UNREADABLE``."""
        try:
            row = self._conn.execute(
                # The table name is this module family's own constant's table,
                # spelled out in the SQL literal: the statement has no
                # interpolated parts.
                "SELECT content_digest, manifest_digest "
                "FROM marketplace_specialist_packages "
                "WHERE package_name = ? AND version = ?",
                (package_name, version),
            ).fetchone()
        except sqlite3.Error as exc:
            log.warning(
                "specialist_registry.sweep_read_failed",
                error=str(exc),
                package=package_name,
            )
            return _DB_UNREADABLE
        if row is None:
            return None
        return str(row["content_digest"]), str(row["manifest_digest"])

    def _row_exists(self, package_name: str, version: str) -> bool | None:
        """Whether a row backs ``(package_name, version)``; ``None`` if unreadable.

        The layout's own keys parameterise the lookup — the names came from
        listing the root, never from a package, and the statement has no
        interpolated parts.
        """
        result = self._row_digests(package_name, version)
        if result is _DB_UNREADABLE:
            return None
        return result is not None


_DB_UNREADABLE: Final = object()


def _safe_sibling(name_dir: Path, name: str, expected_prefix: str) -> Path | None:
    """Validate that ``name`` is a direct, non-symlink dot-sibling under ``name_dir``."""
    if (
        not name
        or not name.startswith(expected_prefix)
        or "/" in name
        or "\\" in name
        or ".." in name
    ):
        return None
    candidate = name_dir / name
    if candidate.parent != name_dir or candidate.is_symlink():
        return None
    return candidate


def _tree_digest(path: Path) -> str | None:
    """Compute the payload digest of a staged/backup/target tree, or ``None``."""
    if path.is_symlink() or not path.is_dir():
        return None
    try:
        return StagedTreeDigests().implementation_digest(str(path), "")
    except PaaError:
        return None


def _remove_tree(path: Path | None) -> None:
    """Remove a non-symlink directory tree if it exists, logging OSError."""
    if path is None or path.is_symlink() or not path.is_dir():
        return
    try:
        shutil.rmtree(path)
    except OSError as exc:
        log.warning(
            "specialist_registry.tx_cleanup_failed",
            path=str(path),
            error=str(exc),
        )


class StagedTreeDigests:
    """The production :class:`~paa.marketplace.specialist_runtime.
    ArtifactDigestBoundary` over the installer's real staged tree.

    The promoted walk: recompute the payload digest exactly the way gate 2
    did — every staged file except the two root members the digest never
    covered (the declaration member and the installer's own review
    artifact), excluded by *exact relative POSIX path* the way gate 2
    excluded the declaration by exact member name — a nested
    ``docs/specialist.json`` is payload the approved digest covered, and
    so is in the walk. On a tree that cannot be read it *refuses*
    (``ARTIFACT_DRIFT``) rather than raising the ``OSError`` out of the
    filesystem: an unreadable artifact is a drifted artifact, fail-closed,
    not a crash in the verifier.
    """

    def implementation_digest(self, install_root: str, entrypoint: str) -> str:
        root = Path(install_root)
        if not root.is_dir():
            # A missing root is a drifted artifact, not an empty one: an
            # empty-payload digest would be a claim about bytes that are
            # not on disk at all. Refuse, the same way the unreadable walk
            # below refuses — fail-closed, never a crash in the verifier.
            raise PaaError(
                "the staged implementation tree is missing",
                reason=ARTIFACT_DRIFT,
                install_root=install_root,
            )
        files: dict[str, bytes] = {}
        try:
            for path in sorted(root.rglob("*")):
                if not path.is_file():
                    continue
                # Gate 2's member set, exactly: the approved digest covered
                # every archive member except the declaration member itself
                # (an exact-name exclusion at the archive root), and the
                # review artifact is the installer's own addition at the
                # staged root — both live at the root, spelled by their
                # exact relative POSIX path. ``as_posix`` keys the dict the
                # way the archive named its members (``str()`` separates with
                # backslashes on Windows and changes the digest); a nested
                # ``docs/specialist.json`` is payload the digest covered.
                rel = path.relative_to(root).as_posix()
                if rel in (_DECLARATION_MEMBER, REVIEW_ARTIFACT_NAME):
                    continue
                files[rel] = path.read_bytes()
        except OSError as exc:
            raise PaaError(
                "the staged implementation tree is unreadable",
                reason=ARTIFACT_DRIFT,
                install_root=install_root,
                error=str(exc),
            ) from exc
        return _payload_digest(files)


def manifest_row(record: SpecialistInstallRecord) -> SubagentManifest:
    """The dispatchable manifest row one install record projects to.

    Every authority-asking field projects straight from the approved
    declaration — capabilities, scopes, harness, mediation, resume — because
    the declaration is the contract the gates passed, and a row wider than
    its package's declaration would be authority the gates never approved.
    The package binding is the record's own digest and version, so gate 10
    consults over the exact package that backs the row. ``expertise`` is
    ``labelled``: expertise above "labelled" needs the routing and outcome
    evals to have agreed, and an install is a claim, not an agreement.
    """
    declaration = record.declaration
    return SubagentManifest(
        id=declaration.subagent_manifest_id,
        version=declaration.subagent_manifest_version,
        capabilities=declaration.declared_capabilities,
        harness_kind=declaration.harness_kind,
        mediation_mode=declaration.mediation_mode,
        evidence_tier=declaration.evidence_tier_cap,
        resume=declaration.resume_policy,
        write_scope=declaration.write_scope,
        env_allowlist=declaration.env_allowlist,
        known_bypass_paths=declaration.known_bypass_paths,
        expertise="labelled",
        source_package_digest=record.package_digest,
        source_package_version=declaration.package_version,
    )
