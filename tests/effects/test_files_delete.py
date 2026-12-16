"""The v2 file-delete and snapshot compensations (W1-IMPL-01, T-101).

What is pinned here
-------------------
* :func:`paa.effects.files.capture_prior_for_delete` — the delete producer's
  capture half: bytes AND mode (``st_mode & 0o7777``), refuse-don't-guess on
  non-regular and absent targets (the same guard shape as ``capture_prior``).
* :func:`paa.effects.files.apply_compensation`'s ``recreate`` arm — jailed,
  digest-verified, parent-creating, mode-restoring, idempotent in outcome.
* :func:`paa.effects.files.apply_snapshot_compensation` — the coarse
  whole-tree restore behind ``workspace_drift``: fetch the manifest blob,
  verify ``hash_manifest``, restore through ``WorkspaceSnapshot.restore`` with
  ``remove_extraneous=True``. The payload never names an absolute path; the
  backup tree is deterministic per effect id.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from paa.core.errors import SandboxError
from paa.effects.files import (
    apply_compensation,
    apply_snapshot_compensation,
    capture_prior,
    capture_prior_for_delete,
    workspace_backup_dir,
)
from paa.effects.spec import CompensationAction, CompensationSpec
from paa.ledger.events import canonical_json
from paa.storage.coldlake.errors import NotFound
from paa.validation.workspace import WorkspaceSnapshot
from tests.effects.conftest import FakeBlobStore


def _sha_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


class TestCapturePriorForDelete:
    def test_captures_bytes_and_mode(self, tmp_path: Path, blob_store: FakeBlobStore) -> None:
        target = tmp_path / "old.txt"
        target.write_bytes(b"prior bytes")
        os.chmod(target, 0o640)
        spec = capture_prior_for_delete(tmp_path, "old.txt", blob_store)
        assert spec.action is CompensationAction.RECREATE
        assert spec.path == "old.txt"
        assert spec.prior_sha256 == _sha_bytes(b"prior bytes")
        assert spec.prior_bytes_ref == spec.prior_sha256  # content-addressed
        assert spec.prior_mode == 0o640
        # The mode is masked: no OS high bits ride the payload.
        assert spec.prior_mode == stat.S_IMODE(target.stat().st_mode)
        assert blob_store.get(spec.prior_bytes_ref) == b"prior bytes"

    def test_strips_high_mode_bits(self, tmp_path: Path, blob_store: FakeBlobStore) -> None:
        target = tmp_path / "script.sh"
        target.write_bytes(b"#!/bin/sh\n")
        os.chmod(target, 0o755)
        spec = capture_prior_for_delete(tmp_path, "script.sh", blob_store)
        assert spec.prior_mode == 0o755
        assert spec.prior_mode == stat.S_IMODE(spec.prior_mode)

    def test_refuses_a_directory_target(self, tmp_path: Path, blob_store: FakeBlobStore) -> None:
        (tmp_path / "adir").mkdir()
        with pytest.raises(SandboxError, match="non-file"):
            capture_prior_for_delete(tmp_path, "adir", blob_store)

    def test_refuses_an_absent_target(self, tmp_path: Path, blob_store: FakeBlobStore) -> None:
        with pytest.raises(SandboxError):
            capture_prior_for_delete(tmp_path, "ghost.txt", blob_store)

    def test_refuses_an_escaping_path(self, tmp_path: Path, blob_store: FakeBlobStore) -> None:
        with pytest.raises(SandboxError):
            capture_prior_for_delete(tmp_path, "../outside.txt", blob_store)


class TestRecreateCompensation:
    def _spec(self, blob_store: FakeBlobStore, data: bytes, mode: int) -> CompensationSpec:
        descriptor = blob_store.put(data)
        return CompensationSpec(
            action=CompensationAction.RECREATE,
            path="gone/file.txt",
            prior_sha256=_sha_bytes(data),
            prior_bytes_ref=str(descriptor.sha256),
            prior_mode=mode,
        )

    def test_recreates_bytes_and_mode(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        data = b"the deleted bytes\n"
        spec = self._spec(blob_store, data, 0o640)
        outcome = apply_compensation(tmp_path, spec, blob_store)
        assert outcome.outcome == "recreated"
        target = tmp_path / "gone" / "file.txt"
        assert target.read_bytes() == data
        assert stat.S_IMODE(target.stat().st_mode) == 0o640

    def test_recreate_restores_a_0o4755_mode(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """R-W1-102: the setuid boundary is executor-tested, not just constructed.

        Construction accepts ``prior_mode`` in ``[0, 0o7777]`` (setuid/setgid/
        sticky included) and the capture side masks with ``st_mode & 0o7777``;
        this drives the whole flow — capture a real ``0o4755`` file, delete it,
        compensate — so the executor's ``os.chmod`` behavior at that boundary
        is pinned: the privileged mode rides the payload and lands on the
        recreated file, byte-identical semantics. If the team ever decides
        privileged modes must NOT ride a compensation, this is the test that
        turns red and forces that decision explicitly.
        """
        target = tmp_path / "privileged.sh"
        target.write_bytes(b"#!/bin/sh\n")
        os.chmod(target, 0o4755)
        spec = capture_prior_for_delete(tmp_path, "privileged.sh", blob_store)
        assert spec.prior_mode == 0o4755
        target.unlink()
        outcome = apply_compensation(tmp_path, spec, blob_store)
        assert outcome.outcome == "recreated"
        assert target.read_bytes() == b"#!/bin/sh\n"
        assert stat.S_IMODE(target.stat().st_mode) == 0o4755

    def test_creates_missing_parent_directories(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = self._spec(blob_store, b"x", 0o600)
        assert not (tmp_path / "gone").exists()
        apply_compensation(tmp_path, spec, blob_store)
        assert (tmp_path / "gone" / "file.txt").is_file()

    def test_rerun_is_already_prior(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = self._spec(blob_store, b"stable", 0o644)
        first = apply_compensation(tmp_path, spec, blob_store)
        second = apply_compensation(tmp_path, spec, blob_store)
        assert first.outcome == "recreated"
        assert second.outcome == "already_prior"

    def test_bytes_matching_but_mode_drifting_rewrites_the_mode(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = self._spec(blob_store, b"stable", 0o600)
        apply_compensation(tmp_path, spec, blob_store)
        os.chmod(tmp_path / "gone" / "file.txt", 0o666)
        outcome = apply_compensation(tmp_path, spec, blob_store)
        assert outcome.outcome == "recreated"
        assert stat.S_IMODE((tmp_path / "gone" / "file.txt").stat().st_mode) == 0o600

    def test_overwrites_a_drifted_target(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = self._spec(blob_store, b"prior", 0o644)
        target = tmp_path / "gone" / "file.txt"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"someone else's bytes")
        outcome = apply_compensation(tmp_path, spec, blob_store)
        assert outcome.outcome == "recreated"
        assert target.read_bytes() == b"prior"

    def test_refuses_on_digest_mismatch(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        data = b"the real prior"
        spec = self._spec(blob_store, data, 0o644)
        blob_store.corrupt(spec.prior_bytes_ref, b"corrupted bytes")
        with pytest.raises(SandboxError, match="does not match"):
            apply_compensation(tmp_path, spec, blob_store)
        assert not (tmp_path / "gone" / "file.txt").exists()

    def test_refuses_a_missing_blob(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RECREATE,
            path="gone.txt",
            prior_sha256=_sha_bytes(b"x"),
            prior_bytes_ref="f" * 64,
            prior_mode=0o644,
        )
        with pytest.raises(NotFound):
            apply_compensation(tmp_path, spec, blob_store)

    def test_a_path_the_os_cannot_name_fails_at_the_os(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """R-W1-105: the 1024-char bound promises what the OS may refuse.

        A single path *component* over 255 UTF-8 bytes passes construction
        (the bound counts chars, not per-component bytes) but cannot exist
        on a posix filesystem: any file op raises ``ENAMETOOLONG``. The
        executor surfaces that OS error raw — it does not wrap, and it does
        not guess. This pins today's behavior honestly: the failure is an
        ``OSError`` with ``errno == ENAMETOOLONG``. If the executor later
        wraps this into a named ``SandboxError``, this pin must be updated
        WITH that decision — not silently.

        The capture side of the same bound is structurally unreachable for
        this class: a >255-byte component cannot be created (the same
        ``ENAMETOOLONG`` fires at write time), so there is never a real
        prior to capture — the absent/non-file refusals own that path.
        """
        long_component = "d/" + "x" * 1022  # construction-legal (1024 chars)
        spec = self._spec(blob_store, b"payload", 0o644)
        broken = CompensationSpec(
            action=CompensationAction.RECREATE,
            path=long_component,
            prior_sha256=spec.prior_sha256,
            prior_bytes_ref=spec.prior_bytes_ref,
            prior_mode=0o644,
        )
        with pytest.raises(OSError) as excinfo:
            apply_compensation(tmp_path, broken, blob_store)
        assert excinfo.value.errno == 36  # ENAMETOOLONG
        # The recreate arm's order is mkdir(parents=True) → write → chmod,
        # so the OS failure leaves the created parent husk behind: an empty
        # "d" directory and nothing in it. Pinned as the honest partial
        # state (the compensation raises; it does not silently clean up
        # after itself mid-step) — a Wave-2 executor polish can wrap or
        # unwind, and this pin will say so then.
        assert (tmp_path / "d").is_dir()
        assert list((tmp_path / "d").iterdir()) == []


class TestSnapshotCompensation:
    def _capture(
        self, root: Path, blob_store: FakeBlobStore
    ) -> tuple[CompensationSpec, dict[str, str]]:
        snapshot = WorkspaceSnapshot.capture(root)
        blob = canonical_json(
            {"entries": dict(snapshot.entries), "manifest_hash": snapshot.manifest_hash}
        ).encode("utf-8")
        descriptor = blob_store.put(blob)
        spec = CompensationSpec(
            action=CompensationAction.RESTORE_SNAPSHOT,
            path=None,
            manifest_ref=str(descriptor.sha256),
            manifest_hash=snapshot.manifest_hash,
        )
        return spec, dict(snapshot.entries)

    def _seed(self, root: Path) -> None:
        (root / "src").mkdir(parents=True)
        (root / "src" / "a.txt").write_bytes(b"alpha\n")
        (root / "src" / "b.txt").write_bytes(b"beta\n")
        (root / "keep.txt").write_bytes(b"kept\n")

    def test_backup_dir_is_deterministic(self, tmp_path: Path) -> None:
        expected = tmp_path / "workspace-backups" / ("e" * 64)
        assert workspace_backup_dir(tmp_path, "e" * 64) == expected
        assert workspace_backup_dir(str(tmp_path), "e" * 64) == expected

    def test_restores_the_whole_tree(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        self._seed(root)
        spec, entries = self._capture(root, blob_store)
        backup_dir = workspace_backup_dir(tmp_path, "e" * 64)
        self._capture_mirror(root, entries, backup_dir)

        # Drift: modify one file, delete another, add a third, and grow a
        # whole extraneous DIRECTORY TREE (R-W1-104: pruning must cover
        # nested dirs, not only root-level extraneous files).
        (root / "src" / "a.txt").write_bytes(b"mutated\n")
        (root / "src" / "b.txt").unlink()
        (root / "extra.txt").write_bytes(b"extraneous\n")
        (root / "newdir" / "deep").mkdir(parents=True)
        (root / "newdir" / "deep" / "deep.txt").write_bytes(b"grown\n")

        outcome = apply_snapshot_compensation(root, spec, blob_store, backup_dir=backup_dir)
        assert outcome.outcome == "restored_snapshot"
        assert (root / "src" / "a.txt").read_bytes() == b"alpha\n"
        assert (root / "src" / "b.txt").read_bytes() == b"beta\n"
        assert (root / "keep.txt").read_bytes() == b"kept\n"
        assert not (root / "extra.txt").exists()  # remove_extraneous=True
        # R-W1-104's truth: the extraneous FILE inside the grown tree is
        # pruned (the manifest lists files), but the now-empty directory
        # husks the drift grew are NOT removed — the restore is a true
        # restore of file content, not of directory topology. The tree's
        # manifest identity converges regardless (entries count files),
        # which is what the idempotency oracle reads. The husk residual is
        # disclosed in effects.md's known gaps (the Wave-2 drift owner's).
        assert not (root / "newdir" / "deep" / "deep.txt").exists()
        assert (root / "newdir").is_dir()  # the husk remains, disclosed
        assert WorkspaceSnapshot.capture(root).manifest_hash == spec.manifest_hash

    def _capture_mirror(self, root: Path, entries: dict[str, str], backup_dir: Path) -> None:
        """Write the capture side's byte mirror (the drift owner's job in
        production; simulated here so the restore half is testable)."""
        snapshot = WorkspaceSnapshot(root=root, entries=entries)
        snapshot.backup(backup_dir)

    def test_rerun_after_full_restore_is_already_prior(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        self._seed(root)
        spec, entries = self._capture(root, blob_store)
        backup_dir = workspace_backup_dir(tmp_path, "e" * 64)
        self._capture_mirror(root, entries, backup_dir)
        (root / "drift.txt").write_bytes(b"drifted\n")  # the tree moved
        (root / "newdir").mkdir()  # ...including a grown directory
        (root / "newdir" / "late.txt").write_bytes(b"late\n")
        first = apply_snapshot_compensation(root, spec, blob_store, backup_dir=backup_dir)
        second = apply_snapshot_compensation(root, spec, blob_store, backup_dir=backup_dir)
        assert first.outcome == "restored_snapshot"
        assert second.outcome == "already_prior"
        # The grown file is gone; the grown dir's husk remains (R-W1-104's
        # disclosed topology residual) — and the idempotency oracle still
        # reads the tree as settled, because manifests count files only.
        assert not (root / "newdir" / "late.txt").exists()
        assert (root / "newdir").is_dir()

    def test_refuses_a_manifest_hash_mismatch(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        self._seed(root)
        snapshot = WorkspaceSnapshot.capture(root)
        blob = canonical_json(
            {"entries": dict(snapshot.entries), "manifest_hash": "0" * 64}
        ).encode("utf-8")
        descriptor = blob_store.put(blob)
        spec = CompensationSpec(
            action=CompensationAction.RESTORE_SNAPSHOT,
            path=None,
            manifest_ref=str(descriptor.sha256),
            manifest_hash="0" * 64,
        )
        backup_dir = workspace_backup_dir(tmp_path, "e" * 64)
        self._capture_mirror(root, dict(snapshot.entries), backup_dir)
        with pytest.raises(SandboxError, match="does not match"):
            apply_snapshot_compensation(root, spec, blob_store, backup_dir=backup_dir)
        # Nothing was touched.
        assert WorkspaceSnapshot.capture(root).manifest_hash == snapshot.manifest_hash

    def test_missing_backup_files_fail_loudly(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        root = tmp_path / "ws"
        root.mkdir()
        self._seed(root)
        spec, entries = self._capture(root, blob_store)
        backup_dir = workspace_backup_dir(tmp_path, "e" * 64)
        self._capture_mirror(root, entries, backup_dir)
        (backup_dir / "keep.txt").unlink()  # the mirror lost a file
        (root / "keep.txt").unlink()  # ...and the live tree lost it too
        with pytest.raises(SandboxError):
            apply_snapshot_compensation(root, spec, blob_store, backup_dir=backup_dir)

    def test_refuses_a_non_snapshot_spec(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        spec = CompensationSpec(
            action=CompensationAction.RESTORE,
            path="a.txt",
            prior_sha256=_sha_bytes(b"x"),
            prior_bytes_ref=_sha_bytes(b"x"),
        )
        with pytest.raises(SandboxError, match="restore_snapshot"):
            apply_snapshot_compensation(
                tmp_path, spec, blob_store, backup_dir=tmp_path / "b"
            )

    def test_capture_prior_is_untouched_for_the_two_v1_kinds(
        self, tmp_path: Path, blob_store: FakeBlobStore
    ) -> None:
        """The v1 capture/restore pair keeps its exact behavior (no mode
        capture, no manifest fields) — the v2 additions are purely additive."""
        target = tmp_path / "a.txt"
        target.write_bytes(b"prior")
        spec = capture_prior(tmp_path, "a.txt", blob_store)
        assert spec.action is CompensationAction.RESTORE
        assert spec.prior_mode is None
        assert spec.manifest_ref is None
        assert spec.manifest_hash is None
