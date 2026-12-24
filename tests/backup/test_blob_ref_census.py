"""The import's blob-reference census agrees with the retention census (R-FIN-004).

Fail-first: the importer's restore-verification loop used to check only the
two ``blob_uri`` columns, while the retention sweeper's reference census —
the interlock the two are documented to share — deliberately treats
``cold_lake_artifacts_archive.sha256_checksum`` as a live CAS address too
("the digest *is* the address"): an artifact row that pins its blob only by
checksum (``blob_uri`` never populated) whose blob is absent from the
backup therefore survived the import's ``missing_blob_refs`` check unflagged
— the exact hole the retention census was written to avoid. The import now
carries the same third leg, with two guards the sweeper's census does not
need at the import door, because there the finding is a verdict
(``report.ok`` False, exit 1) rather than GC conservatism: a
checksum-shaped value that is not a hex64 digest (a foreign algorithm, a
case-folded hash) is not a CAS address, and a row that carries its payload
inline (the malformed-signal quarantine writer's shape) hashes *content*,
not a blob — neither may be reported as a missing blob.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from pathlib import Path

from tests.backup.conftest import reset_to_booted_empty as _reset_to_booted_empty

from paa.backup.exporter import export_backup
from paa.backup.importer import import_backup
from paa.config import get_settings
from paa.storage.relational.database import Database, to_iso


async def _insert_archive_row(
    db: Database, checksum: str, blob_uri: str | None, payload: str | None = None
) -> str:
    """One artifact row pinned exactly as the test wants it pinned."""
    row_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO cold_lake_artifacts_archive (id, signal_id, correlation_id, "
        "virtual_uri, absolute_host_path, sha256_checksum, size_bytes, compression, "
        "blob_uri, payload_content, archived_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            row_id,
            None,
            None,
            f"cas://census-{row_id[:8]}",
            "/tmp/backup-census/nowhere.txt",
            checksum,
            11,
            "zstd",
            blob_uri,
            payload,
            to_iso(datetime.now(UTC)),
        ),
    )
    return row_id


class TestTheChecksumLeg:
    async def test_an_artifact_pinned_only_by_its_checksum_is_flagged_when_absent(
        self, paa_home: Path, seeded_home, tmp_path: Path
    ) -> None:
        """A row whose ``blob_uri`` is NULL pins its blob by the checksum
        alone — the digest is the address. The import must name it in the
        missing-blob report, not wave it through."""
        settings = get_settings()
        # A hex64-shaped digest no CAS ever held: the blob this row pins is
        # absent from the backup by construction.
        absent = "a" * 64
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            await _insert_archive_row(db, absent, blob_uri=None)
        finally:
            await db.close()

        out = tmp_path / "census-backup"
        export_backup(settings, out)

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(settings, out)
        assert (
            f"cold_lake_artifacts_archive.sha256_checksum={absent}"
            in report.missing_blob_refs
        )
        assert not report.ok, "a row whose blob did not travel is not a clean restore"

    async def test_a_non_digest_checksum_shape_is_not_a_cas_reference(
        self, paa_home: Path, seeded_home, tmp_path: Path
    ) -> None:
        """The one guard: ``sha256_checksum`` is a TEXT column whose shape
        only the code that wrote it vouches for. A 64-char value that is not
        a hex64 digest is not a CAS address — skipping it is the honest read,
        not a hole: no CAS the format knows could ever resolve it."""
        settings = get_settings()
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            await _insert_archive_row(db, "Z" * 64, blob_uri=None)
        finally:
            await db.close()

        out = tmp_path / "shape-backup"
        export_backup(settings, out)

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(settings, out)
        assert report.missing_blob_refs == []
        assert report.ok

    async def test_an_inline_quarantine_row_demands_no_blob(
        self, paa_home: Path, seeded_home, tmp_path: Path
    ) -> None:
        """The second guard, against a false alarm the widened leg would
        otherwise raise on real homes: the malformed-signal quarantine
        writer archives the payload INLINE (``payload_content`` holds the
        bytes, ``blob_uri`` stays NULL) and hashes that content — its hex64
        checksum names no CAS address, and the import must not report one."""
        settings = get_settings()
        inline = "not json at all — a malformed signal's raw body"
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            await _insert_archive_row(
                db, hashlib.sha256(inline.encode()).hexdigest(),
                blob_uri=None, payload=inline,
            )
        finally:
            await db.close()

        out = tmp_path / "quarantine-backup"
        export_backup(settings, out)

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(settings, out)
        assert report.missing_blob_refs == []
        assert report.ok
