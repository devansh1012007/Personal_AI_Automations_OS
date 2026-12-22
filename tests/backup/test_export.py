"""The ``paa-backup/1`` exporter (D2): coverage, boundary, determinism.

Fail-first: none of this exists before ``paa/backup/exporter.py``. The
seeded home is the real stack (schema, sealed events, CAS blob, user-data
tables and files), so these tests exercise exactly the artifact the import
suite consumes.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from tests.backup.conftest import BLOB_DIGEST

from paa.backup.errors import BackupRefusal
from paa.backup.exporter import export_backup
from paa.backup.manifest import (
    BACKUP_SCHEMA,
    DERIVED_EXCLUDED_TABLES,
    EXPORTED_TABLES,
    LEDGER_TABLE,
    REBUILD_INSTRUCTIONS,
    load_manifest,
)
from paa.config import get_settings
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.storage.relational.database import Database


class TestExportCoverage:
    def test_the_manifest_names_every_artifact_with_correct_digests(
        self, seeded_home, tmp_path: Path
    ) -> None:
        out = tmp_path / "backup"
        result = export_backup(get_settings(), out)

        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["schema"] == BACKUP_SCHEMA
        assert set(manifest["tables"]) == set(EXPORTED_TABLES)
        assert manifest["tables"][LEDGER_TABLE]["rows"] == len(seeded_home.events)

        # The ledger JSONL carries FULL rows (all 17 columns) — the restore
        # needs every field the chain digest and idempotency commit to.
        line = (out / "tables" / f"{LEDGER_TABLE}.jsonl").read_text().splitlines()[0]
        row = json.loads(line)
        assert set(row) == {
            "sequence_id", "event_id", "correlation_id", "session_id", "causation_id",
            "state_version", "idempotency_key", "attempt", "discriminator",
            "event_type", "execution_mode", "agent_role", "allocated_worker_image",
            "payload", "prev_hash", "event_hash", "recorded_at",
        }

        # The blob is listed with its digest and its compressed travel form.
        assert manifest["blobs"][0]["sha256"] == BLOB_DIGEST
        assert (out / "blobs" / f"{BLOB_DIGEST}.zst").is_file()

        # The user-data files travel byte-exact.
        assert any(e["path"] == "vault/governance/mission.md" for e in manifest["files"])
        assert any(e["path"].startswith("threads/") for e in manifest["files"])
        assert (out / "files" / "vault" / "governance" / "mission.md").read_bytes() == (
            seeded_home.vault_file.read_bytes()
        )

        # Derived exclusions and rebuild instructions are self-describing.
        assert manifest["derived"]["excluded_tables"] == list(DERIVED_EXCLUDED_TABLES)
        assert list(manifest["derived"]["rebuild"]) == list(REBUILD_INSTRUCTIONS)
        assert result.boundary == max(e.sequence_id for e in seeded_home.events)
        assert result.ledger_rows == len(seeded_home.events)

    def test_re_export_is_byte_identical_for_the_data_artifacts(
        self, seeded_home, tmp_path: Path
    ) -> None:
        """Determinism: same source, same bytes — except ``created_at``.

        The manifest is the one artifact allowed a wall-clock field; the
        *data* (tables, blobs, files) and every digest-bearing field of the
        manifest must be byte-stable, mirroring the JSONL export's
        determinism guarantee.
        """
        first, second = tmp_path / "one", tmp_path / "two"
        export_backup(get_settings(), first)
        export_backup(get_settings(), second)

        for table in EXPORTED_TABLES:
            assert (first / "tables" / f"{table}.jsonl").read_bytes() == (
                second / "tables" / f"{table}.jsonl"
            ).read_bytes()
        assert (first / "blobs" / f"{BLOB_DIGEST}.zst").read_bytes() == (
            second / "blobs" / f"{BLOB_DIGEST}.zst"
        ).read_bytes()
        m1 = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
        m2 = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
        m1.pop("created_at"), m2.pop("created_at")
        assert m1 == m2

    def test_the_exported_backup_round_trips_through_load_manifest(
        self, seeded_home, tmp_path: Path
    ) -> None:
        out = tmp_path / "backup"
        export_backup(get_settings(), out)
        manifest = load_manifest(out)
        assert manifest.tables[LEDGER_TABLE].columns is not None
        assert manifest.files


class TestSubstrateAndTargetGates:
    def test_postgres_backend_refuses_fail_closed(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("PAA_STORAGE__BACKEND_RELATIONAL", "postgres")
        monkeypatch.setenv("PAA_STORAGE__POSTGRES_DSN", "postgresql://u:p@localhost/db")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        try:
            with pytest.raises(BackupRefusal, match="SQLite substrate only"):
                export_backup(get_settings(), tmp_path / "out")
        finally:
            reset_settings_cache()

    def test_s3_coldlake_refuses_fail_closed(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("PAA_STORAGE__BACKEND_COLDLAKE", "s3")
        from paa.config import reset_settings_cache

        reset_settings_cache()
        try:
            with pytest.raises(BackupRefusal, match="local filesystem cold lake"):
                export_backup(get_settings(), tmp_path / "out")
        finally:
            reset_settings_cache()

    def test_a_non_empty_output_dir_is_refused_not_merged(
        self, seeded_home, tmp_path: Path
    ) -> None:
        out = tmp_path / "out"
        out.mkdir()
        (out / "leftover.jsonl").write_text("stale", encoding="utf-8")
        with pytest.raises(BackupRefusal, match="not empty"):
            export_backup(get_settings(), out)
        assert (out / "leftover.jsonl").read_text() == "stale"

    def test_a_never_booted_home_refuses_by_name(self, paa_home: Path, tmp_path: Path) -> None:
        from paa.config import get_settings as settings_now

        with pytest.raises(BackupRefusal, match="never booted"):
            export_backup(settings_now(), tmp_path / "out")


class TestSnapshotBoundary:
    async def test_export_under_concurrent_writes_is_internally_consistent(
        self, paa_home: Path, tmp_path: Path
    ) -> None:
        """Backup-under-writes: the manifest's cut is a consistent prefix.

        A second connection appends events while the export runs in a
        thread. Whatever the interleaving, the exported ledger must (a)
        verify as complete chains per correlation and (b) be a prefix of
        the final ledger — that is what ``snapshot.boundary`` promises.
        """
        settings = get_settings()
        settings.ensure_directories()
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            store = LedgerStore(db)
            for i in range(10):
                await store.append(
                    LedgerEvent.create(
                        _cid(i), EventType.TASK_REQUESTED, payload={"n": i}
                    )
                )

            async def _keep_appending() -> int:
                count = 0
                for i in range(10, 40):
                    await store.append(
                        LedgerEvent.create(
                            _cid(i), EventType.TASK_REQUESTED, payload={"n": i}
                        )
                    )
                    count += 1
                    await asyncio.sleep(0.001)
                return count

            writer = asyncio.create_task(_keep_appending())
            out = tmp_path / "backup"
            with ThreadPoolExecutor(max_workers=1) as pool:
                result = await asyncio.get_running_loop().run_in_executor(
                    pool, export_backup, settings, out
                )
            await writer

            # (a) every exported lineage verifies against its own bytes
            lines = [
                json.loads(line)
                for line in (out / "tables" / f"{LEDGER_TABLE}.jsonl").read_text().splitlines()
            ]
            by_cid: dict[str, list[dict]] = {}
            for row in lines:
                by_cid.setdefault(row["correlation_id"], []).append(row)
            for rows in by_cid.values():
                prev = "0" * 64
                version = 1
                for row in sorted(rows, key=lambda r: r["state_version"]):
                    assert row["prev_hash"] == prev
                    assert row["state_version"] == version
                    prev, version = row["event_hash"], version + 1

            # (b) the exported set is a prefix of the final ledger
            final = await store.events_after(0)
            exported_seqs = {row["sequence_id"] for row in lines}
            assert exported_seqs <= {e.sequence_id for e in final}
            assert max(exported_seqs) == result.boundary
        finally:
            await db.close()


def _cid(i: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"backup-snapshot-{i}")


class TestSecretsNeverTravel:
    def test_secret_files_are_excluded_and_marker_bytes_are_absent(
        self, seeded_home, tmp_path: Path
    ) -> None:
        """The negative test the brief demands: grep the payload for values."""
        home = seeded_home.home
        key = home / "attest" / "attest-key.json"
        key.parent.mkdir(parents=True, exist_ok=True)
        key.write_text(
            json.dumps(
                {
                    "algorithm": "ed25519",
                    "private_b64": "marker-PRIVATE-MATERIAL",
                    "public_b64": "marker-public-half",
                    "created_at": "2026-12-21T00:00:00+00:00",
                    "secure": True,
                }
            ),
            encoding="utf-8",
        )
        creds = home / "credentials" / "broker.json"
        creds.parent.mkdir(parents=True, exist_ok=True)
        creds.write_text('{"token": "marker-CREDENTIAL"}', encoding="utf-8")
        (home / "api-token").write_text("marker-API-TOKEN", encoding="utf-8")
        (home / ".env").write_text("PAA_SECRET=marker-ENV-SECRET\n", encoding="utf-8")

        # The vault marker proves the grep can detect included bytes —
        # otherwise "absent" would be vacuous.
        seeded_home.vault_file.write_bytes(b"strategic memory, marker-VAULT\n")

        out = tmp_path / "backup"
        result = export_backup(get_settings(), out)

        for marker in (
            "marker-PRIVATE-MATERIAL",
            "marker-public-half",
            "marker-CREDENTIAL",
            "marker-API-TOKEN",
            "marker-ENV-SECRET",
        ):
            hits = [
                str(p)
                for p in out.rglob("*")
                if p.is_file() and marker.encode() in p.read_bytes()
            ]
            assert hits == [], f"secret marker {marker!r} leaked into {hits}"

        vault_copy = out / "files" / "vault" / "governance" / "mission.md"
        assert b"marker-VAULT" in vault_copy.read_bytes()

        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["secrets_excluded"]
        # The attest key's *identity* traveled, not its material.
        assert manifest["signing_material"]["attest_key_id"]
        assert "private_b64" not in json.dumps(manifest)
        assert result.skipped_symlinks == 0

    async def test_secret_looking_data_in_a_row_refuses_the_export(
        self, paa_home: Path, tmp_path: Path
    ) -> None:
        settings = get_settings()
        settings.ensure_directories()
        db = Database(settings.storage.sqlite_path)
        try:
            await db.connect()
            await db.execute(
                "INSERT INTO cold_lake_signals (id, received_at, channel, external_id, "
                "raw_payload, content_hash, sync_status, arrival_seq) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "id-1",
                    "2026-12-21T00:00:00+00:00",
                    "test",
                    "x",
                    json.dumps({"note": "leaked key AKIAABCDEFGHIJKLMNOP"}),
                    "0" * 64,
                    "unprocessed",
                    1,
                ),
            )
        finally:
            await db.close()
        with pytest.raises(BackupRefusal, match="secret-looking material"):
            export_backup(settings, tmp_path / "out")
        assert not (tmp_path / "out" / "manifest.json").exists()
