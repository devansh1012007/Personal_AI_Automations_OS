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
  — the crash window between "staged bytes on disk" and "evidence row
  committed" leaves a directory nothing resolves to; the sweep deletes
  exactly those, at boot, and nothing else.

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
    _SPECIALIST_REGISTRY_DDL,
    REVIEW_ARTIFACT_NAME,
    SPECIALIST_REGISTRY_TABLE,
    _payload_digest,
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

    # -- the C6 sweep ----------------------------------------------------------

    def reconcile_staging(self) -> int:
        """Delete orphaned staging directories; return how many went.

        The crash window (§7.3's named deferral): registration writes the
        staged bytes *before* the evidence row is inserted, and the
        zero-trace cleanup covers raised exceptions only — so a process
        dying between the two leaves a directory with no row. Such a
        directory is inert (nothing resolves to it; gate 10 answers
        ``known=False`` for it), and this sweep reclaims it:

        * only directories at the layout's own two components
          (``installed/<name>/<version>/``) are examined;
        * a directory whose ``(name, version)`` has a backing row is never
          touched — a row-backed tree whose bytes drifted is
          ``ARTIFACT_DRIFT``'s business at verify time, not the sweep's;
        * the installer's own hidden-named working trees
          (``.<version>.staging-<hex>`` / ``.<version>.backup-<hex>``) are
          never touched — they belong to a live install, or to a freshly
          crashed one whose rollback the registration path owns; the
          sweep's business is the layout's plain ``<version>`` shape;
        * a directory with no row is removed, and the removal is logged
          (disk-occupancy events are observable);
        * a read that cannot be answered is not a deletion: the directory
          survives until a sweep can positively say no row backs it;
        * symlinks are never followed and never removed through — the
          sweep's reach ends at the installed root, the same containment
          every other filesystem walk in this tree enforces.

        Idempotent: the second sweep finds nothing. Never raises on
        hostile directory names — the paths come from listing the root, not
        from any string a package supplied.
        """
        root = self.installed_root
        if not root.is_dir():
            return 0
        removed = 0
        for name_dir in sorted(root.iterdir()):
            if name_dir.is_symlink() or not name_dir.is_dir():
                continue
            for version_dir in sorted(name_dir.iterdir()):
                if version_dir.is_symlink() or not version_dir.is_dir():
                    continue
                if version_dir.name.startswith("."):
                    # The installer's in-flight trees (``.<version>.
                    # staging-<hex>``, ``.<version>.backup-<hex>``) are
                    # deliberately hidden-named siblings of the plain
                    # ``<version>`` directory — deleting one would kill a
                    # concurrent install or destroy the incumbent backup
                    # mid-rollback. Dot-prefixed is not the layout's shape.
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
                removed += 1
                log.info(
                    "specialist_registry.orphan_removed",
                    package=name_dir.name,
                    version=version_dir.name,
                )
        return removed

    def _row_exists(self, package_name: str, version: str) -> bool | None:
        """Whether a row backs ``(package_name, version)``; ``None`` if unreadable.

        The layout's own keys parameterise the lookup — the names came from
        listing the root, never from a package, and the statement has no
        interpolated parts.
        """
        try:
            row = self._conn.execute(
                # The table name is this module family's own constant's table,
                # spelled out in the SQL literal: the statement has no
                # interpolated parts.
                "SELECT 1 FROM marketplace_specialist_packages "
                "WHERE package_name = ? AND version = ?",
                (package_name, version),
            ).fetchone()
        except sqlite3.Error as exc:
            log.warning(
                "specialist_registry.sweep_read_failed",
                error=str(exc),
                package=package_name,
            )
            return None
        return row is not None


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
