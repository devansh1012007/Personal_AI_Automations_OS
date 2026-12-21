"""R-W3-002: a blob that vanishes mid-export is a named refusal, not a traceback.

INV-09 §5's designed surface for the export side of the D-005 backup/GC
coordination window: the blob was enumerated by the export's census but is
gone by its copy — the retention GC (or an operator) deleted it in between.
The exporter must translate the CAS's ``NotFound`` into a ``BackupRefusal``
that names the digest and tells the operator to re-run once the lake is
quiet, and the staging-sibling publish rule means the refusal leaves nothing
shippable behind.

The mid-copy race itself cannot be reproduced deterministically against a
real GC — the window is between two awaits inside one export — so the
export-level test drives the race at the one seam that owns it
(``ContentAddressedStore.get_stream``), while the unit-level test
reproduces the *real* CAS outcome (delete → stream raises ``NotFound``)
with no seam at all.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from tests.backup.conftest import SeededHome

from paa.backup.errors import BackupRefusal
from paa.backup.exporter import _write_blob, export_backup
from paa.config import get_settings
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.errors import NotFound


class TestWriteBlob:
    def test_a_blob_deleted_before_its_copy_is_a_named_refusal(self, tmp_path: Path) -> None:
        """The real CAS, no seams: put a blob, delete it (the GC's act),
        and the export's blob writer must refuse *by name* with re-run
        advice — not surface the storage layer's raw ``NotFound``."""
        store = ContentAddressedStore(tmp_path / "lake", zstd_level=3)
        ref = store.put(b"the-oversized-signal-attachment-body" * 8)
        assert store.delete(ref.sha256) is True, "the GC must actually take it"
        blobs_dir = tmp_path / "blobs"
        blobs_dir.mkdir()

        with pytest.raises(BackupRefusal) as excinfo:
            _write_blob(store, ref.sha256, blobs_dir, zstd_level=3)

        message = str(excinfo.value)
        assert ref.sha256 in message, "the refusal must name the digest"
        assert "re-run" in message, "the refusal must carry the re-run advice"

    def test_an_intact_blob_still_streams_through(self, tmp_path: Path) -> None:
        """The refusal is the race's answer only: a present blob still
        writes its compressed frame and reports its own digest."""
        store = ContentAddressedStore(tmp_path / "lake", zstd_level=3)
        ref = store.put(b"still-here-body" * 8)
        blobs_dir = tmp_path / "blobs"
        blobs_dir.mkdir()

        entry = _write_blob(store, ref.sha256, blobs_dir, zstd_level=3)

        assert entry["sha256"] == ref.sha256
        assert entry["size_bytes"] == len(b"still-here-body" * 8)
        assert (blobs_dir / f"{ref.sha256}.zst").is_file()


class TestExportLevel:
    async def test_an_export_whose_blob_races_away_refuses_and_leaves_nothing(
        self,
        seeded_home: SeededHome,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The full export, race at the owning seam: the census enumerated
        the blob (the seed's real, referenced blob), the copy finds it gone
        — the export refuses by name and the staging sibling is discarded,
        so no partial set can present itself as a backup."""
        out_dir = tmp_path / "backup-out"

        def _vanished(self: ContentAddressedStore, digest: str) -> Iterator[bytes]:
            raise NotFound("blob not found", substrate="filesystem", sha256=digest)

        monkeypatch.setattr(ContentAddressedStore, "get_stream", _vanished)

        with pytest.raises(BackupRefusal) as excinfo:
            export_backup(get_settings(), out_dir)

        message = str(excinfo.value)
        assert seeded_home.blob_digest in message, "the refusal must name the digest"
        assert "re-run" in message
        assert not out_dir.exists(), "a refusal must publish nothing"
        assert not list(tmp_path.glob("paa-backup-export-*")), "staging is discarded"
        assert not list(tmp_path.glob("paa-backup-snapshot-*")), "the snapshot scratch too"
