"""The production snapshotter — recovery's protocol, backed by the real manifest.

``RecoveryEngine`` reconciles a workspace through the
:class:`~paa.ledger.recovery.WorkspaceSnapshotter` protocol; FX-12's finding
was that nothing in ``src/`` implemented it, so production recovery ran with
drift detection structurally impossible. The adapter in
``paa.validation.workspace`` closes that by delegating to
:class:`~paa.validation.workspace.WorkspaceSnapshot` — these tests pin the
delegation, not a second manifest implementation: the manifest contents, the
order-independent hash, the changed-paths contract of restore, the verified
restore against a corrupted mirror, and the two safety degradations (no
mirror → restore nothing rather than delete; clean restore → mirror retired).
"""

from __future__ import annotations

from pathlib import Path

from paa.ledger.recovery import WorkspaceSnapshotter
from paa.validation.workspace import (
    MANIFEST_HASH_MARKER,
    WorkspaceSnapshot,
    WorkspaceSnapshotterAdapter,
    hash_file,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tree(root: Path, files: dict[str, str]) -> Path:
    """Write ``files`` under ``root`` and return the root."""
    root.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return root


def adapter(tmp_path: Path) -> WorkspaceSnapshotterAdapter:
    """An adapter over a throwaway backup area, mirroring the runtime's layout."""
    return WorkspaceSnapshotterAdapter(backup_root=tmp_path / "state" / "restore_backups")


# ---------------------------------------------------------------------------
# The protocol surfaces the real manifest machinery
# ---------------------------------------------------------------------------


def test_the_manifest_is_the_snapshot_manifest(tmp_path: Path) -> None:
    """Every entry is the file's real sha256, exactly as the snapshot computes."""
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n", "pkg/b.txt": "beta\n"})

    entries = adapter(tmp_path).manifest(root)

    assert entries == WorkspaceSnapshot.capture(root).entries
    assert entries["a.txt"] == hash_file(root / "a.txt")
    assert entries["pkg/b.txt"] == hash_file(root / "pkg/b.txt")


def test_manifesting_captures_a_content_addressed_mirror(tmp_path: Path) -> None:
    """The bytes a later restore needs are captured at manifest() time.

    The engine's checkpoint stores only the manifest; without this mirror a
    restore would have hashes to compare but nothing to copy back.
    """
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n"})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)
    manifest_hash = snap.manifest_hash(manifest)

    mirror = tmp_path / "state" / "restore_backups" / manifest_hash
    assert (mirror / "a.txt").read_text(encoding="utf-8") == "alpha\n"
    assert (mirror / MANIFEST_HASH_MARKER).read_text(encoding="utf-8") == manifest_hash


def test_a_second_manifest_of_the_same_tree_does_not_recopy(tmp_path: Path) -> None:
    """The mirror is content-addressed: the same tree state is copied once.

    ``_reconcile_workspace`` calls ``manifest()`` on the live tree purely to
    compare it; that read must not re-mirror the whole tree on every sweep.
    """
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n"})
    snap = adapter(tmp_path)
    first = snap.manifest(root)
    mirror = tmp_path / "state" / "restore_backups" / snap.manifest_hash(first)
    before = (mirror / "a.txt").stat().st_mtime_ns

    snap.manifest(root)

    assert (mirror / "a.txt").stat().st_mtime_ns == before


def test_the_hash_is_order_independent_and_matches_the_snapshot(tmp_path: Path) -> None:
    """The adapter's hash *is* the snapshot's hash — one identity, not two.

    The engine compares a checkpoint's stored hash against a freshly computed
    one; if the adapter's digest differed from the snapshot's own by even a
    byte of framing, every comparison would be a false drift alarm.
    """
    forward = {"a.txt": "1", "b.txt": "2", "pkg/c.txt": "3"}
    backward = {"pkg/c.txt": "3", "b.txt": "2", "a.txt": "1"}
    snap = adapter(tmp_path)

    assert snap.manifest_hash(forward) == snap.manifest_hash(backward)
    root = _tree(tmp_path / "ws", {"a.txt": "1", "b.txt": "2", "pkg/c.txt": "3"})
    snapshot = WorkspaceSnapshot.capture(root)
    assert snap.manifest_hash(snapshot.entries) == snapshot.manifest_hash


def test_the_adapter_satisfies_the_recovery_protocol(tmp_path: Path) -> None:
    """Structurally: the adapter is what ``RecoveryEngine(snapshotter=)`` asks for.

    The import direction matters as much as the isinstance: the adapter
    (validation) never imports recovery — the dependency points from the
    runtime's wiring to both, keeping the graph acyclic. The isinstance here
    lives in a test, which may look at both sides.
    """
    assert isinstance(adapter(tmp_path), WorkspaceSnapshotter)


# ---------------------------------------------------------------------------
# Restore: the changed-paths contract
# ---------------------------------------------------------------------------


def test_restore_returns_the_changed_paths(tmp_path: Path) -> None:
    """Modified, re-materialised and extraneous-deleted are all "changed"."""
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n", "pkg/b.txt": "beta\n"})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)

    (root / "a.txt").write_text("clobbered\n", encoding="utf-8")
    (root / "pkg" / "b.txt").unlink()
    (root / "extra.txt").write_text("left over\n", encoding="utf-8")

    changed = snap.restore(root, manifest)

    assert changed == ["a.txt", "extra.txt", "pkg/b.txt"]
    assert snap.manifest(root) == manifest


def test_a_restore_to_an_unchanged_tree_changes_nothing(tmp_path: Path) -> None:
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n"})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)

    assert snap.restore(root, manifest) == []


def test_a_clean_restore_retires_the_mirror(tmp_path: Path) -> None:
    """A verified restore puts the bytes live again — the mirror is redundant.

    Keeping it would double-store every workspace after every rollback; a
    later checkpoint of the same tree state re-mirrors on demand.
    """
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n"})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)
    (root / "a.txt").write_text("clobbered\n", encoding="utf-8")

    snap.restore(root, manifest)

    assert not (tmp_path / "state" / "restore_backups" / snap.manifest_hash(manifest)).exists()


def test_an_empty_baseline_restores_to_an_empty_tree(tmp_path: Path) -> None:
    """A workspace that was empty at checkpoint time restores to empty.

    The empty-manifest restore is legitimate (a task's fresh workspace), and
    it is also the shape an attacker would want: the adapter only reaches it
    through a mirror it captured itself, never by fabricating a manifest.
    """
    root = _tree(tmp_path / "ws", {})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)
    (root / "arrived.txt").write_text("after checkpoint\n", encoding="utf-8")

    assert snap.restore(root, manifest) == ["arrived.txt"]
    assert not (root / "arrived.txt").exists()


# ---------------------------------------------------------------------------
# Restore: the degraded paths
# ---------------------------------------------------------------------------


def test_a_corrupted_mirror_is_never_reported_as_restored(tmp_path: Path) -> None:
    """A mirror file whose bytes lie is caught by the hash verification.

    Same-length corruption, so a size check could not catch it — the
    per-file hash re-verification is what does. The corrupted path is not
    reported as restored, the honest one is, and the mirror is retained for
    forensics instead of being retired like a clean restore's.
    """
    root = _tree(tmp_path / "ws", {"good.txt": "keep\n", "bad.txt": "original\n"})
    snap = adapter(tmp_path)
    manifest = snap.manifest(root)
    mirror_file = tmp_path / "state" / "restore_backups" / snap.manifest_hash(manifest) / "bad.txt"
    mirror_file.write_bytes(b"flippe\x64\n")  # same length, different bytes

    (root / "good.txt").write_text("clobbered\n", encoding="utf-8")
    (root / "bad.txt").write_text("clobbered\n", encoding="utf-8")

    changed = snap.restore(root, manifest)

    assert "good.txt" in changed
    assert "bad.txt" not in changed
    assert (tmp_path / "state" / "restore_backups" / snap.manifest_hash(manifest)).exists()


def test_a_missing_mirror_restores_nothing_and_deletes_nothing(tmp_path: Path) -> None:
    """No mirror for the manifest: degrade to a no-op, never a half-destroy.

    The underlying restore deletes extraneous files even when it cannot put
    the originals back; without this guard, a lost backup directory would
    turn "cannot restore" into "guaranteed data loss". The tree keeps its
    drifted state — which the next sweep re-detects and re-reports.
    """
    root = _tree(tmp_path / "ws", {"a.txt": "alpha\n"})
    snap = adapter(tmp_path)
    snap.manifest(root)

    unknown = {"gone.txt": "0" * 64}
    assert snap.restore(root, unknown) == []
    assert (root / "a.txt").exists()
