"""Workspace-file compensation: capture prior state, restore, remove, recreate.

The compensable surface's two halves, both deterministic:

* :func:`capture_prior` / :func:`capture_prior_for_delete` — called *before*
  a mutating call's effect lands: they read the target's current bytes
  (and, for a delete, its permission mode), store them in the
  content-addressed blob store, and return the
  :class:`~paa.effects.spec.CompensationSpec` the call site attaches to the
  effect-bearing row. A file that does not yet exist yields ``remove`` (the
  write creates it; compensating removes it); a file that exists yields
  ``restore`` (compensating puts the prior bytes back, fetched by address
  and verified by digest); a file about to be deleted yields ``recreate``
  (compensating puts the bytes AND the ``st_mode & 0o7777`` mode back).
* :func:`apply_compensation` — called by the rollback to execute one file
  compensation. The workspace jail applies exactly as it does to any file
  op (:func:`paa.sandbox.base.assert_inside_workspace` — both sides fully
  resolved, so a ``..`` segment or a symlink in the recorded path cannot
  escape), and every execution is *idempotent in outcome*: a restore onto
  a file that already holds the prior bytes reports ``already_prior`` and
  writes nothing, a remove of an absent file reports ``absent`` and
  unlinks nothing, a recreate onto bytes-and-mode already matching reports
  ``already_prior``. That is what makes crash-resume safe — a kill between
  the file work and the completion row re-runs into a no-op, not a
  double-write.
* :func:`apply_snapshot_compensation` — the coarse whole-tree restore
  behind ``workspace_drift``: fetch the recorded manifest blob, verify its
  ``hash_manifest`` digest, then restore through the existing
  :class:`~paa.validation.workspace.WorkspaceSnapshot` machinery with
  ``remove_extraneous=True``. The backup tree lives at a deterministic,
  payload-free location (:func:`workspace_backup_dir` —
  ``<paa-home>/workspace-backups/<effect_id>``); the payload itself never
  carries an absolute path.

The boundary, stated: only workspace files (and the recorded manifest) are
compensable here. External effects are the caller's to declare — an
un-declared external call site records
:attr:`~paa.effects.spec.EffectKind.IRREVERSIBLE`, and the rollback reports
those rather than inventing an undo the provider never promised.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.core.errors import SandboxError
from paa.effects.spec import CompensationAction, CompensationSpec
from paa.ledger.events import BlobStoreLike, store_blob_bytes
from paa.sandbox.base import assert_inside_workspace, resolve_workspace
from paa.validation.workspace import WorkspaceSnapshot

__all__ = [
    "CompensationOutcome",
    "apply_compensation",
    "apply_snapshot_compensation",
    "capture_prior",
    "capture_prior_for_delete",
    "workspace_backup_dir",
]

#: Outcome vocabulary of one executed compensation, as recorded in the
#: compensation row's result. ``restored`` / ``removed`` / ``recreated`` /
#: ``restored_snapshot`` did work; ``already_prior`` / ``absent`` found the
#: world already in the compensated state (the idempotent resume case); the
#: rollback report carries the same words so it never overstates what
#: happened.
_OUTCOME_RESTORED = "restored"
_OUTCOME_ALREADY_PRIOR = "already_prior"
_OUTCOME_REMOVED = "removed"
_OUTCOME_ABSENT = "absent"
_OUTCOME_RECREATED = "recreated"
_OUTCOME_RESTORED_SNAPSHOT = "restored_snapshot"


@dataclass(frozen=True, slots=True)
class CompensationOutcome:
    """What one executed compensation did, as plain data.

    ``path`` is ``None`` for a ``restore_snapshot`` outcome: a whole-tree
    reset names no single file, and the outcome must not invent one.
    """

    outcome: str
    action: CompensationAction
    path: str | None
    bytes_sha256: str | None
    """Digest of the bytes written (a restore), or of the file removed."""

    def to_result(self) -> dict[str, Any]:
        """The compensation call's recorded result (ledger-safe: no content)."""
        return {
            "outcome": self.outcome,
            "action": self.action.value,
            "path": self.path,
            "bytes_sha256": self.bytes_sha256,
        }


def workspace_backup_dir(paa_home: Path | str, effect_id: str) -> Path:
    """The deterministic backup tree for one drift effect's pre-call snapshot.

    ``<paa-home>/workspace-backups/<effect_id>`` — derived from data the
    caller already holds, so the effect payload never has to carry an
    absolute path (the payload contract), and a re-run or a resumed process
    derives the same location without state.
    """
    return Path(paa_home).expanduser().resolve() / "workspace-backups" / effect_id


def _jailed_target(workspace_root: Path, rel_path: str) -> Path:
    """Resolve a recorded compensation path inside the workspace jail.

    The recorded path was validated as relative and normalized at
    construction; this is the *enforcement* half, on the operator-named
    root, at execution time — the same jail every file op passes, so a
    compensation can never write where the original call could not.
    """
    root = resolve_workspace(workspace_root)
    return assert_inside_workspace(root / Path(rel_path), root)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def capture_prior(
    workspace_root: Path, rel_path: str, blob_store: BlobStoreLike
) -> CompensationSpec:
    """Capture the target's prior state and declare how to put it back.

    Reads the file's bytes (if any), stores them in the blob store, and
    returns the compensation spec for a write about to land on
    ``rel_path``: ``remove`` when the file is being created (nothing
    existed to restore) or ``restore`` with the prior digest and blob
    address when it is being replaced. Call this *before* the mutation;
    the spec is only as truthful as the moment it was captured at.
    """
    target = _jailed_target(workspace_root, rel_path)
    if not target.exists():
        return CompensationSpec(
            action=CompensationAction.REMOVE,
            path=rel_path,
            prior_sha256=None,
            prior_bytes_ref=None,
        )
    if not target.is_file():
        # A directory (or a special file) at the target is not a state a
        # file effect can capture honestly: a "restore" of nothing would
        # lie about what was there. Refuse — the call site records the
        # effect as irreversible rather than promising an undo it cannot
        # keep.
        raise SandboxError(
            "cannot capture prior state of a non-file target",
            path=str(target),
        )
    data = target.read_bytes()
    digest = _sha256_bytes(data)
    # Store the prior bytes through the verified put (the digest the
    # descriptor pins is recomputed from the same bytes here, so a store
    # that addressed different bytes fails loudly at capture time, not at
    # restore time).
    descriptor = store_blob_bytes(data, blob_store)
    return CompensationSpec(
        action=CompensationAction.RESTORE,
        path=rel_path,
        prior_sha256=digest,
        prior_bytes_ref=str(descriptor["sha256"]),
    )


def capture_prior_for_delete(
    workspace_root: Path, rel_path: str, blob_store: BlobStoreLike
) -> CompensationSpec:
    """Capture the target's prior state for a call about to DELETE it.

    Reads the file's bytes and its permission mode (stored as
    ``st_mode & 0o7777`` — the payload never carries the raw ``st_mode``,
    whose OS-dependent high bits would make the record non-portable),
    stores the bytes in the blob store, and returns the ``recreate``
    compensation the effect attaches. Call this *before* the mutation; the
    spec is only as truthful as the moment it was captured at.
    """
    target = _jailed_target(workspace_root, rel_path)
    if not target.exists():
        # A delete of nothing is not a state a compensation can capture: a
        # recreate here would fabricate a file the workspace never held.
        raise SandboxError(
            "cannot capture the prior state of an absent file for delete",
            path=str(target),
        )
    if not target.is_file():
        # A directory (or a special file) at the target is not a state a
        # file effect can capture honestly — the same guard
        # :func:`capture_prior` applies, for the same reason.
        raise SandboxError(
            "cannot capture prior state of a non-file target",
            path=str(target),
        )
    data = target.read_bytes()
    digest = _sha256_bytes(data)
    descriptor = store_blob_bytes(data, blob_store)
    mode = os.stat(target).st_mode & 0o7777
    return CompensationSpec(
        action=CompensationAction.RECREATE,
        path=rel_path,
        prior_sha256=digest,
        prior_bytes_ref=str(descriptor["sha256"]),
        prior_mode=mode,
    )


def apply_compensation(
    workspace_root: Path, spec: CompensationSpec, blob_store: BlobStoreLike
) -> CompensationOutcome:
    """Execute one file compensation and report what actually happened.

    Deterministic and idempotent in outcome. ``restore`` verifies the
    fetched bytes against the recorded digest before writing (a blob that
    holds the wrong bytes is a broken record, not a restore); ``remove``
    unlinks only what exists; ``recreate`` restores the deleted file's
    bytes AND permission mode, refusing bytes that do not match the
    recorded digest. The returned outcome names the no-op cases
    (``already_prior``, ``absent``) as no-ops, so a re-run after a crash
    between the file work and its completion row records the truth: the
    world was already in the compensated state.
    """
    if spec.path is None:
        # A restore_snapshot spec has no per-file path (and must go through
        # apply_snapshot_compensation); a hand-built record that skips the
        # construction table is refused by name, never guessed at.
        raise SandboxError(
            "apply_compensation is for per-file compensations; a "
            "restore_snapshot goes through apply_snapshot_compensation",
            path=str(workspace_root),
        )
    target = _jailed_target(workspace_root, spec.path)
    if spec.action is CompensationAction.REMOVE:
        if not target.exists():
            return CompensationOutcome(
                outcome=_OUTCOME_ABSENT,
                action=spec.action,
                path=spec.path,
                bytes_sha256=None,
            )
        removed_sha = _sha256_bytes(target.read_bytes())
        target.unlink()
        return CompensationOutcome(
            outcome=_OUTCOME_REMOVED,
            action=spec.action,
            path=spec.path,
            bytes_sha256=removed_sha,
        )

    # recreate: put the deleted file back, byte- and mode-identically. The
    # digest check runs before anything is written (refuse-don't-guess — a
    # blob holding the wrong bytes must never be "recreated" onto disk),
    # and the idempotency check requires bytes AND mode to match: bytes
    # alone would skip a mode the compensation exists to restore.
    if spec.action is CompensationAction.RECREATE:
        recreate_sha = spec.prior_sha256
        recreate_ref = spec.prior_bytes_ref
        if recreate_sha is None or recreate_ref is None or spec.prior_mode is None:
            # Unreachable for a spec that passed construction validation
            # (recreate requires all three); a hand-built record that skips
            # validation is refused here rather than guessed at.
            raise SandboxError(
                "recreate compensation lacks prior content or mode", path=spec.path
            )
        if target.is_file():
            current_sha = _sha256_bytes(target.read_bytes())
            if (
                current_sha == recreate_sha
                and os.stat(target).st_mode & 0o7777 == spec.prior_mode
            ):
                return CompensationOutcome(
                    outcome=_OUTCOME_ALREADY_PRIOR,
                    action=spec.action,
                    path=spec.path,
                    bytes_sha256=current_sha,
                )
        data = blob_store.get(recreate_ref)
        actual = _sha256_bytes(data)
        if actual != recreate_sha:
            raise SandboxError(
                "compensation blob does not match the recorded prior digest",
                path=spec.path,
                expected=recreate_sha,
                actual=actual,
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        os.chmod(target, spec.prior_mode)
        return CompensationOutcome(
            outcome=_OUTCOME_RECREATED,
            action=spec.action,
            path=spec.path,
            bytes_sha256=actual,
        )

    # restore
    prior_sha = spec.prior_sha256
    prior_ref = spec.prior_bytes_ref
    if prior_sha is None or prior_ref is None:
        # Unreachable for a spec that passed construction validation
        # (restore requires both fields); a hand-built record that skips
        # validation is refused here rather than guessed at.
        raise SandboxError(
            "restore compensation lacks prior content", path=spec.path
        )
    if target.is_file():
        current_sha = _sha256_bytes(target.read_bytes())
        if current_sha == prior_sha:
            return CompensationOutcome(
                outcome=_OUTCOME_ALREADY_PRIOR,
                action=spec.action,
                path=spec.path,
                bytes_sha256=current_sha,
            )
    data = blob_store.get(prior_ref)
    actual = _sha256_bytes(data)
    if actual != prior_sha:
        raise SandboxError(
            "compensation blob does not match the recorded prior digest",
            path=spec.path,
            expected=prior_sha,
            actual=actual,
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return CompensationOutcome(
        outcome=_OUTCOME_RESTORED,
        action=spec.action,
        path=spec.path,
        bytes_sha256=actual,
    )


def apply_snapshot_compensation(
    workspace_root: Path,
    spec: CompensationSpec,
    blob_store: BlobStoreLike,
    *,
    backup_dir: Path,
) -> CompensationOutcome:
    """Execute one coarse whole-tree restore (the ``workspace_drift`` undo).

    Fetches the pre-call manifest blob, verifies the fetched entries
    against the recorded ``hash_manifest`` digest, then restores through
    the existing :meth:`WorkspaceSnapshot.restore` machinery with
    ``remove_extraneous=True`` — a true restore, not an overlay. The backup
    tree at ``backup_dir`` (the caller derives it deterministically via
    :func:`workspace_backup_dir`; the payload never carries the absolute
    path) is verified file-by-file before anything is copied, so a
    corrupted mirror is a named failure, never silently restored bytes.

    Idempotent in outcome: a tree whose live manifest already hashes to the
    recorded one reports ``already_prior`` and touches nothing; a re-run
    after a mid-restore crash converges (the restore itself is a no-op
    once the tree matches).
    """
    if spec.action is not CompensationAction.RESTORE_SNAPSHOT:
        raise SandboxError(
            "apply_snapshot_compensation requires a restore_snapshot compensation",
            path=str(spec.path),
        )
    assert spec.manifest_ref is not None and spec.manifest_hash is not None
    root = resolve_workspace(workspace_root)
    live = WorkspaceSnapshot.capture(root)
    if live.manifest_hash == spec.manifest_hash:
        return CompensationOutcome(
            outcome=_OUTCOME_ALREADY_PRIOR,
            action=spec.action,
            path=None,
            bytes_sha256=None,
        )
    raw = blob_store.get(spec.manifest_ref)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SandboxError(
            f"the recorded manifest blob is not readable JSON: {exc}",
            path=str(root),
        ) from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), dict):
        raise SandboxError(
            "the recorded manifest blob is not an entries manifest",
            path=str(root),
        )
    entries = manifest["entries"]
    if any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in entries.items()
    ):
        raise SandboxError(
            "the recorded manifest blob carries non-string entries",
            path=str(root),
        )
    actual_hash = WorkspaceSnapshot.hash_manifest(entries)
    if actual_hash != spec.manifest_hash:
        # Refuse-don't-guess: entries that disagree with their recorded hash
        # are a broken record — restoring them would "undo" with wrong data.
        raise SandboxError(
            "the recorded manifest does not match its recorded hash",
            path=str(root),
            expected=spec.manifest_hash,
            actual=actual_hash,
        )
    report = WorkspaceSnapshot.restore(entries, backup_dir, root, remove_extraneous=True)
    if not report.ok:
        # A partial restore that reported success would overstate recovery;
        # the named failure is the per-effect failure path's input.
        raise SandboxError(
            "the snapshot restore did not verify clean",
            path=str(root),
            missing_from_backup=list(report.missing_from_backup[:5]),
            hash_mismatches=list(report.hash_mismatches[:5]),
            failed=list(report.failed[:5]),
        )
    return CompensationOutcome(
        outcome=_OUTCOME_RESTORED_SNAPSHOT,
        action=spec.action,
        path=None,
        bytes_sha256=None,
    )
