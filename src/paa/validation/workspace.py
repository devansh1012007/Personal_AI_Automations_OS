"""Content-addressed workspace manifests for crash-recovery drift detection.

RFC §1.5 replays the ledger to reconstruct what the runtime *believes* happened.
That belief is only useful if it can be checked against what is actually on
disk. A crash between "patch applied" and "MUTATION_COMMITTED appended" leaves
the filesystem ahead of the log; a crash the other way leaves it behind. Both
are silent, and both corrupt every later decision made from the projection.

:class:`WorkspaceSnapshot` is the comparison point:
``TaskProjection.checkpoint_manifest_hash`` holds the manifest hash at the last
verified checkpoint, and the recovery engine recomputes it after a restart. A
mismatch is never resumed over: the sweep (:mod:`paa.ledger.recovery`) restores
the checkpoint and records a ``STATE_ROLLBACK_TRIGGERED`` event for the human.
:class:`~paa.core.errors.ReplayIntegrityError` has no producer in the tree
today — the class is reserved vocabulary (its own docstring says so) for a
mismatch a caller decides must not be healed silently.

Determinism is the whole contract
---------------------------------
The manifest hash must depend on *content only* — never on directory iteration
order, path separator, filesystem case behaviour, or the order in which files
were written. Every one of those varies between two machines, or between two
runs on the same machine, and a checkpoint hash that varies is a false
corruption alarm on every restart. Three normalisations enforce it:

1. entries are sorted by path before hashing;
2. separators are normalised to ``/`` so a Windows-written manifest matches a
   WSL-read one;
3. files are hashed as **bytes**, with no text-mode newline translation — the
   thing that would otherwise make CRLF and LF versions of one file hash
   identically on Windows and differently on Linux.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import structlog

from paa.core.errors import ValidationError

__all__ = [
    "DEFAULT_EXCLUDES",
    "ManifestDiff",
    "RestoreReport",
    "WorkspaceSnapshot",
    "WorkspaceSnapshotterAdapter",
    "hash_file",
]

log = structlog.get_logger(__name__)

#: Directories and patterns excluded from every manifest.
#:
#: These are all *derived* state: rebuilding them from source is deterministic,
#: so their contents carry no information about whether the workspace drifted.
#: Including them would make the hash change on every interpreter run —
#: ``__pycache__`` alone would guarantee a false drift alarm after any import.
DEFAULT_EXCLUDES: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "venv",
        "node_modules",
        ".idea",
        ".vscode",
        ".DS_Store",
        "Thumbs.db",
        ".paa_journal",
    }
)

#: File suffixes excluded regardless of location.
DEFAULT_EXCLUDE_SUFFIXES: frozenset[str] = frozenset({".pyc", ".pyo", ".pyd", ".so.tmp"})

_CHUNK = 1024 * 1024

#: Marker file ``WorkspaceSnapshot.backup`` drops into every backup directory,
#: naming the manifest hash the mirrored tree was taken from.
MANIFEST_HASH_MARKER = ".paa_manifest_hash"


def hash_file(path: Path) -> str:
    """SHA-256 of a file's exact bytes.

    Binary mode is not incidental. Reading text on Windows translates CRLF to
    LF, so two byte-different files would hash the same — and drift detection
    that cannot see a line-ending change is drift detection that misses a whole
    class of real patch corruption.
    """
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_contained(base: Path, relative: str) -> Path | None:
    """``relative`` joined under ``base`` — or ``None`` if it would escape.

    Manifest keys are data read back from the ledger, not paths this module
    wrote, so each one is checked before it becomes a filesystem operation.
    An absolute key replaces ``base`` outright when joined, and a ``..``
    segment — or a symlink already on disk — escapes only after resolution,
    so the containment decision is made on the *resolved* path: the same
    rule ``patch.safe_relative_path`` applies to agent-authored patch paths.
    The returned path is the unresolved join, so a contained key behaves
    exactly as it did before the check existed.
    """
    if not relative or "\x00" in relative:
        return None
    candidate = base / relative
    resolved = Path(os.path.realpath(candidate))
    if resolved != base and not resolved.is_relative_to(base):
        return None
    return candidate


@dataclass(frozen=True, slots=True)
class ManifestDiff:
    """What changed between two manifests."""

    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    modified: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.added or self.removed or self.modified)

    @property
    def total(self) -> int:
        return len(self.added) + len(self.removed) + len(self.modified)

    def to_payload(self) -> dict[str, Any]:
        return {
            "added": list(self.added),
            "removed": list(self.removed),
            "modified": list(self.modified),
            "total": self.total,
        }

    def __bool__(self) -> bool:
        """Truthy when something changed — reads naturally at call sites."""
        return not self.is_empty


@dataclass(frozen=True, slots=True)
class RestoreReport:
    """Outcome of a restore."""

    restored: tuple[str, ...] = ()
    deleted: tuple[str, ...] = ()
    missing_from_backup: tuple[str, ...] = ()
    hash_mismatches: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    """Paths whose restore copy or verification read raised — recorded, not
    raised: a mid-restore ``OSError`` used to abort the whole restore with no
    report at all (F17), inconsistent with the structured-outcome contract."""

    @property
    def ok(self) -> bool:
        """A restore is only clean if every file came back byte-identical."""
        return (
            not self.missing_from_backup and not self.hash_mismatches and not self.failed
        )


@dataclass(frozen=True, slots=True)
class WorkspaceSnapshot:
    """An immutable ``{relative_path: sha256}`` manifest of a directory tree."""

    root: Path
    entries: dict[str, str] = field(default_factory=dict)
    captured_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    skipped: tuple[str, ...] = ()
    """Paths that could not be hashed (permissions, a file deleted mid-walk).
    Surfaced rather than dropped: an unreadable file is a gap in the integrity
    guarantee and the caller should know the manifest is partial."""

    # -- capture -----------------------------------------------------------

    @classmethod
    def capture(
        cls,
        root: Path | str,
        *,
        excludes: frozenset[str] = DEFAULT_EXCLUDES,
        exclude_suffixes: frozenset[str] = DEFAULT_EXCLUDE_SUFFIXES,
        follow_symlinks: bool = False,
    ) -> WorkspaceSnapshot:
        """Build a manifest of every file under ``root``.

        ``follow_symlinks`` defaults to ``False`` for two independent reasons:
        a symlink loop makes the walk non-terminating, and a symlink pointing
        outside the workspace would pull unrelated host files into the
        manifest — turning an unrelated change elsewhere on the machine into a
        spurious drift alarm, and leaking those paths into the ledger.
        """
        root_path = Path(root).expanduser().resolve()
        if not root_path.is_dir():
            raise NotADirectoryError(f"workspace root is not a directory: {root_path}")

        entries: dict[str, str] = {}
        skipped: list[str] = []

        for dirpath, dirnames, filenames in os.walk(root_path, followlinks=follow_symlinks):
            # In-place mutation is how os.walk is told not to descend; a new
            # list would be ignored and the excluded trees walked anyway.
            dirnames[:] = sorted(d for d in dirnames if d not in excludes)
            current = Path(dirpath)

            for filename in sorted(filenames):
                if filename in excludes:
                    continue
                file_path = current / filename
                if file_path.suffix in exclude_suffixes:
                    continue
                if not follow_symlinks and file_path.is_symlink():
                    skipped.append(cls._relative(file_path, root_path))
                    continue
                try:
                    digest = hash_file(file_path)
                except OSError as exc:
                    log.debug(
                        "validation.workspace.unreadable", path=str(file_path), error=str(exc)
                    )
                    skipped.append(cls._relative(file_path, root_path))
                    continue
                entries[cls._relative(file_path, root_path)] = digest

        return cls(root=root_path, entries=entries, skipped=tuple(sorted(skipped)))

    @staticmethod
    def _relative(path: Path, root: Path) -> str:
        """POSIX-style relative path, so manifests compare across platforms."""
        return path.relative_to(root).as_posix()

    # -- identity ----------------------------------------------------------

    @property
    def manifest_hash(self) -> str:
        """Order-independent digest of the whole manifest.

        Sorting before hashing is what makes this order-independent: two
        captures of identical content produce byte-identical input to the hash
        regardless of the order ``os.walk`` happened to yield files in, which
        differs across filesystems and even across runs on network mounts.

        Length-prefix-free but newline-delimited with an explicit ``\\0``
        separator between path and digest, so a path containing a newline
        cannot be crafted to collide with a different manifest.
        """
        return self.hash_manifest(self.entries)

    @staticmethod
    def hash_manifest(entries: dict[str, str]) -> str:
        digest = hashlib.sha256()
        for path in sorted(entries):
            digest.update(path.encode("utf-8"))
            digest.update(b"\x00")
            digest.update(entries[path].encode("ascii"))
            digest.update(b"\n")
        return digest.hexdigest()

    @property
    def file_count(self) -> int:
        return len(self.entries)

    @property
    def total_bytes(self) -> int:
        """Sum of on-disk sizes. Best-effort; a vanished file counts as zero."""
        total = 0
        for relative in self.entries:
            with_suppress = self.root / relative
            try:
                total += with_suppress.stat().st_size
            except OSError:
                continue
        return total

    def to_payload(self) -> dict[str, Any]:
        """Ledger form. The full manifest is deliberately excluded — a large
        workspace would bloat every event; the hash is what recovery compares."""
        return {
            "root": str(self.root),
            "manifest_hash": self.manifest_hash,
            "file_count": self.file_count,
            "captured_at": self.captured_at.isoformat(),
            "skipped_count": len(self.skipped),
        }

    # -- comparison --------------------------------------------------------

    @staticmethod
    def diff(
        a: WorkspaceSnapshot | dict[str, str],
        b: WorkspaceSnapshot | dict[str, str],
    ) -> ManifestDiff:
        """Compare two manifests: what ``b`` added, removed, and modified.

        Accepts snapshots or bare manifests so the recovery engine can compare
        a live capture against a manifest deserialised from the ledger without
        reconstructing a snapshot object around it.
        """
        left = a.entries if isinstance(a, WorkspaceSnapshot) else a
        right = b.entries if isinstance(b, WorkspaceSnapshot) else b

        left_keys, right_keys = set(left), set(right)
        return ManifestDiff(
            added=tuple(sorted(right_keys - left_keys)),
            removed=tuple(sorted(left_keys - right_keys)),
            modified=tuple(
                sorted(key for key in left_keys & right_keys if left[key] != right[key])
            ),
        )

    def diff_against(self, other: WorkspaceSnapshot | dict[str, str]) -> ManifestDiff:
        """Convenience: ``self`` as the baseline."""
        return WorkspaceSnapshot.diff(self, other)

    def has_drifted(self, expected_manifest_hash: str) -> bool:
        """Whether the live tree disagrees with a recorded checkpoint hash."""
        return self.manifest_hash != expected_manifest_hash

    # -- backup and restore ------------------------------------------------

    def backup(self, backup_dir: Path | str) -> Path:
        """Mirror every manifest file into ``backup_dir``.

        A mirrored tree rather than a content-addressed store: restore has to
        work when the ledger is the only other surviving artifact, and a human
        staring at a backup directory during an incident can read a mirrored
        tree without needing this code to interpret it.
        """
        target = Path(backup_dir).expanduser().resolve()
        target.mkdir(parents=True, exist_ok=True)
        failed: list[str] = []
        for relative in sorted(self.entries):
            source = self.root / relative
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(source, destination)
            except OSError as exc:
                log.warning(
                    "validation.workspace.backup_failed",
                    path=relative,
                    error=str(exc),
                )
                failed.append(relative)
        marker_error: str | None = None
        try:
            (target / MANIFEST_HASH_MARKER).write_text(self.manifest_hash, encoding="utf-8")
        except OSError as exc:
            marker_error = str(exc)
        log.info(
            "validation.workspace.backed_up",
            files=len(self.entries),
            manifest_hash=self.manifest_hash[:12],
            backup_dir=str(target),
        )
        if failed or marker_error:
            # A partial mirror returned as success is worse than no backup:
            # the caller relies on it at restore time, discovers the gap only
            # via missing_from_backup/hash_mismatches, and a truncated copy2
            # (ENOSPC) may not be discoverable at all until then (F16). The
            # marker is still written first so the partial mirror is
            # diagnosable on disk; the raise after it is the API-level signal.
            raise ValidationError(
                "workspace backup is incomplete; the mirror must not be trusted for restore",
                failed=failed,
                failed_count=len(failed),
                backup_dir=str(target),
                marker_error=marker_error,
            )
        return target

    @staticmethod
    def restore(
        manifest: dict[str, str] | WorkspaceSnapshot,
        backup_dir: Path | str,
        target_root: Path | str,
        *,
        remove_extraneous: bool = True,
    ) -> RestoreReport:
        """Restore ``target_root`` to exactly the state ``manifest`` describes.

        Every restored file's hash is verified against the manifest before the
        restore is reported clean. A backup that has itself been corrupted is a
        real possibility during the incident this runs in, and silently
        restoring corrupted bytes would convert a recoverable crash into
        undetected data loss.

        ``remove_extraneous`` deletes files the manifest does not list, which
        is what makes this a true restore rather than an overlay — a
        half-applied patch leaves *new* files behind, and leaving them would
        keep the workspace drifted after a "successful" rollback.
        """
        entries = manifest.entries if isinstance(manifest, WorkspaceSnapshot) else manifest
        backup = Path(backup_dir).expanduser().resolve()
        root = Path(target_root).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)

        restored: list[str] = []
        missing: list[str] = []
        mismatched: list[str] = []
        deleted: list[str] = []
        failed: list[str] = []

        for relative, expected_hash in sorted(entries.items()):
            # An escaped key is recorded and skipped, never turned into a
            # write: a manifest that names somewhere outside the tree being
            # restored is not a manifest this restore will obey.
            source = _resolve_contained(backup, relative)
            destination = _resolve_contained(root, relative)
            if source is None or destination is None:
                log.warning(
                    "validation.workspace.restore_escaped_path",
                    path=relative,
                    backup=str(backup),
                    target_root=str(root),
                )
                missing.append(relative)
                continue
            if not source.is_file():
                missing.append(relative)
                continue
            # Verify the backup *before* touching the target. The live file
            # may be the only good copy left, and overwriting it with bytes
            # this tool already knows are corrupt converts a detected,
            # recoverable problem into committed data loss. A mismatched file
            # is skipped and reported; the post-copy re-verification below
            # stays as the check on what actually landed.
            try:
                source_hash = hash_file(source)
            except OSError as exc:
                # The pre-copy read is part of the same race the copy below
                # is guarded against (F17): a source that turned unreadable
                # between is_file() and the hash must be recorded and the
                # walk continued, not propagate out of restore() and abort
                # the whole report.
                log.warning(
                    "validation.workspace.restore_source_read_failed",
                    path=relative,
                    error=str(exc),
                )
                failed.append(relative)
                continue
            if source_hash != expected_hash:
                mismatched.append(relative)
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(source, destination)
                restored_hash = hash_file(destination)
            except OSError as exc:
                log.warning(
                    "validation.workspace.restore_copy_failed",
                    path=relative,
                    error=str(exc),
                )
                failed.append(relative)
                continue
            if restored_hash != expected_hash:
                mismatched.append(relative)
            else:
                restored.append(relative)

        if remove_extraneous:
            live = WorkspaceSnapshot.capture(root)
            for relative in sorted(set(live.entries) - set(entries)):
                with_path = root / relative
                try:
                    with_path.unlink()
                    deleted.append(relative)
                except OSError as exc:
                    log.warning(
                        "validation.workspace.delete_failed", path=relative, error=str(exc)
                    )

        report = RestoreReport(
            restored=tuple(restored),
            deleted=tuple(deleted),
            missing_from_backup=tuple(missing),
            hash_mismatches=tuple(mismatched),
            failed=tuple(failed),
        )
        log.info(
            "validation.workspace.restored",
            restored=len(restored),
            deleted=len(deleted),
            missing=len(missing),
            mismatched=len(mismatched),
            failed=len(failed),
            ok=report.ok,
        )
        return report


class WorkspaceSnapshotterAdapter:
    """The production :class:`~paa.ledger.recovery.WorkspaceSnapshotter`.

    FX-12's finding was that recovery's drift detection was dead wiring in
    production: ``RecoveryEngine`` was constructed without a snapshotter, no
    class in ``src/`` implemented the protocol, and ``checkpoint()`` was
    therefore never called outside tests — every boot sweep reported
    ``RESUMED`` having compared the filesystem against nothing. This adapter
    closes that gap by **delegating** to :class:`WorkspaceSnapshot`: the
    manifest, its order-independent hash and the verified restore are all the
    existing machinery above, re-presented through the three-method protocol.
    No hashing logic is duplicated — a second implementation of "what is a
    file's identity" is precisely the kind of divergence drift detection
    cannot survive.

    Backup convention
    -----------------
    ``checkpoint()`` hands the engine only a ``{path: hash}`` manifest; the
    bytes a later ``restore()`` needs are captured here, at ``manifest()``
    time, into a mirrored tree under ``backup_root``::

        <backup_root>/<manifest_hash>/<relative path ...>

    Content-addressing by manifest hash is the whole design:

    * ``restore(root, manifest)`` derives the backup directory from the
      manifest's own hash, so it can only ever read a mirror that matches the
      manifest it is restoring — and ``WorkspaceSnapshot.restore`` still
      re-verifies every file's hash against the manifest, so a corrupted or
      truncated mirror is reported rather than silently restored.
    * Multiple checkpoints (per lineage, per ``state_version``) coexist
      without eviction logic, and identical manifests are identical trees, so
      two workspaces that hash the same can safely share one mirror.
    * ``backup_root`` lives in the runtime state area — ``runtime.py`` derives
      it as ``<home>/state/workspace_restore_backups``, beside the SQLite
      database and created by ``Settings.ensure_directories`` — and **never
      inside a workspace**, because ``restore(remove_extraneous=True)`` deletes
      anything under the target root the manifest does not list.

    Retention: a **clean** restore (every file verified) removes the mirror —
    its bytes are live in the workspace again. An unverified one keeps the
    mirror on disk for forensics and says so loudly.

    Degradation
    -----------
    ``manifest()`` propagates ``OSError`` rather than degrading to an empty
    manifest: the manifest it returns becomes the *baseline of record*, and an
    empty lie recorded as truth would later authorise
    ``restore(remove_extraneous=True)`` to delete every file in the tree.
    Callers contain the failure instead — ``runtime.py`` warns and continues
    (a checkpoint must never fail a run), and the boot sweep already confines
    a failed lineage to ``UNRECOVERABLE`` without aborting the sweep.
    ``restore()``, by contrast, never raises and never destroys: with no
    mirror for the manifest it restores nothing rather than letting
    ``remove_extraneous`` delete files it could not put back; with a corrupt
    mirror it returns the paths it *did* verify and restore, warns about the
    rest, and leaves the tree drifted for the next sweep to retry.
    """

    def __init__(self, backup_root: Path | str) -> None:
        self._backup_root = Path(backup_root).expanduser().resolve()

    # -- the WorkspaceSnapshotter protocol ---------------------------------

    def manifest(self, root: Path) -> dict[str, str]:
        """Capture ``root`` and mirror it for a later restore.

        The mirror is written only the first time a given tree state is seen
        (the marker file the backup leaves behind is the cache key), so the
        reconciliation read — ``_reconcile_workspace`` captures the live tree
        purely to compare it — costs one walk and, when the state is new, one
        copy that conveniently preserves the *drifted* bytes for forensics.
        An unreadable file is not fatal — capture skips it — but it is a gap
        in the integrity guarantee, so it is surfaced here rather than
        silently shrinking the manifest.
        """
        snapshot = WorkspaceSnapshot.capture(root)
        if snapshot.skipped:
            log.warning(
                "validation.workspace.manifest_partial",
                root=str(root),
                skipped=len(snapshot.skipped),
                sample=list(snapshot.skipped)[:5],
            )
        self._ensure_backup(snapshot)
        return dict(snapshot.entries)

    def manifest_hash(self, manifest: dict[str, str]) -> str:
        """Delegates to :meth:`WorkspaceSnapshot.hash_manifest` — sorted, so order-independent."""
        return WorkspaceSnapshot.hash_manifest(manifest)

    def restore(self, root: Path, manifest: dict[str, str]) -> list[str]:
        """Force ``root`` back to ``manifest``; returns the paths changed.

        "Changed" is both directions: files copied back from the mirror *and*
        extraneous files deleted, which is what makes this a true restore
        rather than an overlay. Only paths whose live bytes actually
        disagreed with the manifest are reported — a restore that rewrote a
        file with the bytes it already had changed nothing, and the rollback
        audit row should not claim otherwise.
        """
        backup_dir = self._backup_dir_for(manifest)
        if not backup_dir.is_dir():
            # No mirror for this manifest — the one state a restore cannot
            # survive honestly. Degrade instead of letting the extraneous
            # sweep delete files it has no replacement for: the tree stays
            # drifted, which the next sweep will re-detect and re-report.
            log.warning(
                "validation.workspace.restore_no_backup",
                manifest_hash=self.manifest_hash(manifest)[:12],
                backup_dir=str(backup_dir),
            )
            return []

        # The before-state, so the report can distinguish "rewrote with new
        # bytes" from "rewrote with the bytes it already had". A vanished
        # root skips straight to the underlying restore, which re-creates it.
        drifted: set[str] | None = None
        if Path(root).exists():
            live = WorkspaceSnapshot.capture(root).entries
            drifted = {
                path for path in set(live) | set(manifest) if live.get(path) != manifest.get(path)
            }
            if not drifted:
                return []

        try:
            report = WorkspaceSnapshot.restore(manifest, backup_dir, root)
        except OSError as exc:
            log.warning("validation.workspace.restore_failed", error=str(exc))
            return []

        if drifted is None:
            actually_changed = set(report.restored)
        else:
            actually_changed = set(report.restored) & drifted
        changed = sorted(actually_changed | set(report.deleted))
        if not report.ok:
            log.warning(
                "validation.workspace.restore_unverified",
                missing=list(report.missing_from_backup)[:5],
                mismatched=list(report.hash_mismatches)[:5],
            )
            return changed

        # Every file came back byte-identical: the mirror's bytes are live in
        # the workspace again, so the mirror itself is redundant now.
        try:
            shutil.rmtree(backup_dir)
        except OSError as exc:
            log.warning("validation.workspace.backup_cleanup_failed", error=str(exc))
        return changed

    # -- internals ---------------------------------------------------------

    def _backup_dir_for(self, manifest: dict[str, str]) -> Path:
        """The mirror directory that holds exactly this manifest's bytes."""
        return self._backup_root / self.manifest_hash(manifest)

    def _ensure_backup(self, snapshot: WorkspaceSnapshot) -> None:
        """Mirror ``snapshot`` unless a mirror for its hash already exists."""
        backup_dir = self._backup_root / snapshot.manifest_hash
        try:
            if (backup_dir / MANIFEST_HASH_MARKER).is_file():
                return
            snapshot.backup(backup_dir)
        except OSError as exc:
            log.warning(
                "validation.workspace.backup_unavailable",
                manifest_hash=snapshot.manifest_hash[:12],
                error=str(exc),
            )
