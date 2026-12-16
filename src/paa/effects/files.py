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

The capture-side honest limits (P-106) live here too:

* **the per-file capture cap** — :func:`capture_prior` and
  :func:`capture_prior_for_delete` refuse, by name and *before reading
  anything* (``os.lstat`` first), a prior state larger than the
  configured cap (:attr:`paa.config.EffectsSettings.max_capture_bytes`);
  the enforcement is mechanical, and the two-branch *decision* — refuse
  the mutation under a rollback-required posture, otherwise record the
  effect ``irreversible`` with the named reason — is
  :func:`capture_prior_for_mutation`, the seam the producer wiring calls.
* **symlinks are captured as links, never followed** — ``os.lstat`` on
  the target's own directory entry decides; a symlink is the prior state
  (its schema-true undo is ``remove`` of the recorded link path), and a
  link resolving outside the workspace still hits the jail's
  fail-closed refusal, which *is* "never follow" for the dangerous
  direction.
* **a per-path lock** — :func:`per_path_lock`, a keyed
  ``dict[resolved_path, threading.RLock]`` registry (the house
  sync-context idiom; no new dependency), held by the capture and apply
  critical sections so concurrent writers on one path cannot interleave
  their half-states. In-process by design: a process death releases it,
  so there is no stale lock and no sweep; the cross-process ``fcntl``
  seam is the recorder's precedent and remains the named, deferred
  option.
* **binary byte-exact capture** — already true by construction
  (``read_bytes`` → sha256 → content-addressed blob → digest-verified
  ``write_bytes``; no text mode anywhere) and pinned by tests. The file's
  *mode* is the boundary: only ``recreate`` carries it.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paa.core.errors import SandboxError
from paa.effects.spec import CompensationAction, CompensationSpec
from paa.ledger.events import BlobStoreLike, store_blob_bytes
from paa.sandbox.base import assert_inside_workspace, resolve_workspace
from paa.validation.workspace import WorkspaceSnapshot

__all__ = [
    "CaptureCapExceeded",
    "CaptureDecision",
    "CompensationOutcome",
    "apply_compensation",
    "apply_snapshot_compensation",
    "capture_prior",
    "capture_prior_for_delete",
    "capture_prior_for_mutation",
    "per_path_lock",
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


class CaptureCapExceeded(SandboxError):
    """The prior state exceeds the per-file capture cap — refused before
    reading.

    A distinct class so the producer wiring can branch on it with one
    ``except`` (the posture's two branches: refuse the mutation under a
    rollback-required posture; otherwise record the effect irreversible
    with the reason). The details carry ``size`` and ``cap`` so the
    reason is reconstructible data, not prose to be parsed.
    """


@dataclass(frozen=True, slots=True)
class CaptureDecision:
    """The outcome of a posture-aware capture attempt (P-106's two
    branches, as data the producer can act on directly).

    ``compensation`` is the captured spec when the prior state was (or
    need not be) captured. Exactly one of the two fields is meaningful:
    a ``compensation`` implies ``irreversible_reason is None``; an
    ``irreversible_reason`` implies ``compensation is None`` — the
    caller records the effect as
    :attr:`~paa.effects.spec.EffectKind.IRREVERSIBLE` carrying the
    reason verbatim. The refusal branch (rollback-required posture over
    cap) raises :class:`CaptureCapExceeded` instead of returning.
    """

    compensation: CompensationSpec | None
    irreversible_reason: str | None


#: The per-path lock registry: ``resolved path -> reentrant lock``, behind
#: a guardian lock for the (rare) first-registration race. The house
#: sync-context idiom (``threading.Lock`` as in ``observability/metrics.py``):
#: the functions it guards are sync, so an ``asyncio.Lock`` — the async
#: contexts' house pattern — cannot be acquired inside them. The registry
#: grows with the number of *distinct paths touched this process* (tiny
#: objects; no sweep, because a lock held by a dead process no longer
#: exists — the in-process design's stale-lock answer).
_PATH_LOCK_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}


@contextmanager
def per_path_lock(workspace_root: Path, rel_path: str) -> Iterator[None]:
    """Hold one path's lock for the duration of a critical section.

    The key is the *resolved* path (the same jail resolution the capture
    and the apply perform), so two writers reaching one file through
    different link aliases serialize against each other, while writers
    of distinct paths do not (the lock is keyed, not global — pinned by
    test). The exported seam the producer wiring composes its
    capture→mutate window through; the capture and apply functions hold
    it across their own critical sections already.
    """
    root = resolve_workspace(workspace_root)
    key = str(assert_inside_workspace(root / Path(rel_path), root))
    with _PATH_LOCK_GUARD:
        lock = _PATH_LOCKS.setdefault(key, threading.RLock())
    with lock:
        yield


def _resolve_capture_cap(max_bytes: int | None) -> int:
    """The effective cap: an explicit argument wins; otherwise the
    configured one (:attr:`paa.config.EffectsSettings.max_capture_bytes`
    — a settings *field*, read here so the cap is live for every caller
    without per-call-site wiring). Deferred import: config is not an
    effects-layer dependency at module scope."""
    if max_bytes is not None:
        return max_bytes
    from paa.config import get_settings

    return get_settings().effects.max_capture_bytes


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
    workspace_root: Path,
    rel_path: str,
    blob_store: BlobStoreLike,
    *,
    max_bytes: int | None = None,
) -> CompensationSpec:
    """Capture the target's prior state and declare how to put it back.

    Reads the file's bytes (if any), stores them in the blob store, and
    returns the compensation spec for a write about to land on
    ``rel_path``: ``remove`` when the file is being created (nothing
    existed to restore) or is a symlink (the link itself is the prior
    state — its schema-true undo is ``remove``; the target's bytes are
    never read through it), or ``restore`` with the prior digest and blob
    address when it is being replaced. Call this *before* the mutation;
    the spec is only as truthful as the moment it was captured at.

    The target's own directory entry is decided by ``os.lstat`` —
    never followed — and the file's size is checked against the capture
    cap (:func:`_resolve_capture_cap`, or the explicit ``max_bytes``)
    *before anything is read*: an over-cap prior raises
    :class:`CaptureCapExceeded` (a named refusal; the blob store
    receives nothing). The read+store critical section runs under the
    path's :func:`per_path_lock`, so a concurrent paa writer cannot
    interleave its own half-state with this capture's.
    """
    root = resolve_workspace(workspace_root)
    candidate = root / Path(rel_path)
    # The jail resolves first — fail-closed for the dangerous direction:
    # a link resolving outside the workspace is refused here, which is
    # what "never follow" means for an escape. The returned path is the
    # resolved identity (the lock's key, and what a restore would write).
    jailed = assert_inside_workspace(candidate, root)
    try:
        final = os.lstat(candidate)
    except FileNotFoundError:
        final = None
    if final is not None and stat.S_ISLNK(final.st_mode):
        # The link itself is the prior state. The v2 invariant table has
        # no recreate-as-link, so ``remove`` is the exact, schema-true
        # undo (the landed applier writes through temp-file + os.replace,
        # a rename that replaces the link) — and the target's bytes are
        # never read through the link to be mis-stored under the link's
        # recorded path.
        return CompensationSpec(
            action=CompensationAction.REMOVE,
            path=rel_path,
            prior_sha256=None,
            prior_bytes_ref=None,
        )
    if final is None:
        return CompensationSpec(
            action=CompensationAction.REMOVE,
            path=rel_path,
            prior_sha256=None,
            prior_bytes_ref=None,
        )
    if not stat.S_ISREG(final.st_mode):
        # A directory (or a special file) at the target is not a state a
        # file effect can capture honestly: a "restore" of nothing would
        # lie about what was there. Refuse — the call site records the
        # effect as irreversible rather than promising an undo it cannot
        # keep.
        raise SandboxError(
            "cannot capture prior state of a non-file target",
            path=str(jailed),
        )
    cap = _resolve_capture_cap(max_bytes)
    if final.st_size > cap:
        # Refuse before reading: the cap's point is that the bytes are
        # never taken, so the refusal must not store what it claims not
        # to keep. The posture's decision (refuse the mutation vs record
        # irreversible with this reason) belongs to the caller —
        # :func:`capture_prior_for_mutation` is that named decision.
        raise CaptureCapExceeded(
            "prior state exceeds the capture cap — refusing to read it",
            path=str(jailed),
            size=final.st_size,
            cap=cap,
        )
    with per_path_lock(workspace_root, rel_path):
        data = jailed.read_bytes()
        digest = _sha256_bytes(data)
        # Store the prior bytes through the verified put (the digest the
        # descriptor pins is recomputed from the same bytes here, so a
        # store that addressed different bytes fails loudly at capture
        # time, not at restore time).
        descriptor = store_blob_bytes(data, blob_store)
    return CompensationSpec(
        action=CompensationAction.RESTORE,
        path=rel_path,
        prior_sha256=digest,
        prior_bytes_ref=str(descriptor["sha256"]),
    )


def capture_prior_for_mutation(
    workspace_root: Path,
    rel_path: str,
    blob_store: BlobStoreLike,
    *,
    require_rollback: bool,
    max_bytes: int | None = None,
    for_delete: bool = False,
) -> CaptureDecision:
    """The posture-aware capture decision for one mutation (P-106's two
    branches, as named data).

    This is the seam the producer wiring calls with the run's resolved
    posture: over the capture cap, a **rollback-required** posture
    REFUSES the mutation (a named :class:`CaptureCapExceeded` — the
    caller maps it to the call's refusal vocabulary), and any other
    posture proceeds without a captured prior, returning
    ``irreversible_reason`` for the effect it must then record as
    :attr:`~paa.effects.spec.EffectKind.IRREVERSIBLE`. Under the cap the
    posture is not observable: both branches capture identically.

    ``for_delete`` selects the capture *vocabulary* — ``False`` (the
    default) captures the write vocabulary (``remove``/``restore`` via
    :func:`capture_prior`), ``True`` the delete one (``recreate``, bytes
    AND mode, via :func:`capture_prior_for_delete`). The two-branch
    decision is identical either way: only the compensation the
    successful branch returns differs. Every non-cap refusal the
    underlying capture raises (a symlink at a delete target, a non-file
    target) propagates unchanged — the posture decides the cap, never
    the honesty refusals.

    The posture itself is the caller's data — the investigation's
    recommendation (a ``require_rollback`` field on ``ProfileSpec``)
    lands with the profiles module's one-commit digest ceremony; this
    function takes it as an argument so the wiring consumes it verbatim
    once the field exists.
    """
    try:
        compensation = (
            capture_prior_for_delete(
                workspace_root, rel_path, blob_store, max_bytes=max_bytes
            )
            if for_delete
            else capture_prior(workspace_root, rel_path, blob_store, max_bytes=max_bytes)
        )
    except CaptureCapExceeded as exc:
        size = int(exc.details.get("size", -1))
        cap = int(exc.details.get("cap", -1))
        if require_rollback:
            raise CaptureCapExceeded(
                "mutation refused: the prior state exceeds the capture cap and "
                "this run's posture requires rollback — a mutation that cannot "
                "be undone is not taken",
                path=exc.details.get("path"),
                size=size,
                cap=cap,
            ) from exc
        return CaptureDecision(
            compensation=None,
            irreversible_reason=(
                f"capture cap exceeded ({size} > {cap} bytes); the prior state "
                "was not captured — record this effect irreversible"
            ),
        )
    return CaptureDecision(compensation=compensation, irreversible_reason=None)


def capture_prior_for_delete(
    workspace_root: Path,
    rel_path: str,
    blob_store: BlobStoreLike,
    *,
    max_bytes: int | None = None,
) -> CompensationSpec:
    """Capture the target's prior state for a call about to DELETE it.

    Reads the file's bytes and its permission mode (stored as
    ``st_mode & 0o7777`` — the payload never carries the raw ``st_mode``,
    whose OS-dependent high bits would make the record non-portable),
    stores the bytes in the blob store, and returns the ``recreate``
    compensation the effect attaches. Call this *before* the mutation; the
    spec is only as truthful as the moment it was captured at.

    The size is checked against the capture cap before anything is read
    (the same refusal :func:`capture_prior` gives a write), and the
    target's own directory entry is decided by ``os.lstat``: a symlink
    at a delete target is a named refusal — ``recreate`` puts bytes AND
    a mode back as a *regular file*, which would materialize a file
    where a link lived (the silent semantic change the capture refuses
    to record), and the schema has no recreate-as-link to reach for.
    """
    root = resolve_workspace(workspace_root)
    candidate = root / Path(rel_path)
    jailed = assert_inside_workspace(candidate, root)
    try:
        final = os.lstat(candidate)
    except FileNotFoundError:
        final = None
    if final is None:
        # A delete of nothing is not a state a compensation can capture: a
        # recreate here would fabricate a file the workspace never held.
        raise SandboxError(
            "cannot capture the prior state of an absent file for delete",
            path=str(jailed),
        )
    if stat.S_ISLNK(final.st_mode):
        raise SandboxError(
            "cannot capture the prior state of a symlink for delete: recreate "
            "puts a regular file (bytes and mode) back, and the effect schema "
            "has no recreate-as-link — the delete must refuse a symlink target",
            path=str(jailed),
        )
    if not stat.S_ISREG(final.st_mode):
        # A directory (or a special file) at the target is not a state a
        # file effect can capture honestly — the same guard
        # :func:`capture_prior` applies, for the same reason.
        raise SandboxError(
            "cannot capture prior state of a non-file target",
            path=str(jailed),
        )
    cap = _resolve_capture_cap(max_bytes)
    if final.st_size > cap:
        raise CaptureCapExceeded(
            "prior state exceeds the capture cap — refusing to read it",
            path=str(jailed),
            size=final.st_size,
            cap=cap,
        )
    with per_path_lock(workspace_root, rel_path):
        data = jailed.read_bytes()
        digest = _sha256_bytes(data)
        descriptor = store_blob_bytes(data, blob_store)
    return CompensationSpec(
        action=CompensationAction.RECREATE,
        path=rel_path,
        prior_sha256=digest,
        prior_bytes_ref=str(descriptor["sha256"]),
        prior_mode=final.st_mode & 0o7777,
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

    The verify+write critical section runs under the path's
    :func:`per_path_lock`, so a concurrent capture (or another apply)
    on the same path cannot interleave its half-state with this one.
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
    with per_path_lock(workspace_root, spec.path):
        return _apply_per_file(workspace_root, spec, blob_store)


def _apply_per_file(
    workspace_root: Path, spec: CompensationSpec, blob_store: BlobStoreLike
) -> CompensationOutcome:
    """One per-file compensation's arms, inside the path's lock."""
    assert spec.path is not None  # the public door refuses a pathless spec above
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


def prune_workspace_backup(paa_home: Path | str, effect_id: str) -> None:
    """Remove one drift effect's backup mirror tree (R-W2-002's GC arm).

    The prune the loop performs at the two points a mirror is provably
    unreferenced: the settle-clear (a no-drift call's candidate is cleared,
    so no row will ever point at its mirror) and the DENIED close (a
    denied row carries no effect by journal construction). The mirrors of
    FAILED-carried and COMPLETED-carried candidates are compensable
    material — the restore reads them — and are never pruned by this.

    Cleanup discipline: missing-directory tolerant and never raises — a
    GC failure must not fail the call it cleans up after (the mirror
    then lingers, and retention policy — the DO-LATER product decision —
    is the backstop), so every error path is swallowed by name.
    """
    import shutil
    from contextlib import suppress

    with suppress(OSError):
        shutil.rmtree(workspace_backup_dir(paa_home, effect_id), ignore_errors=True)
