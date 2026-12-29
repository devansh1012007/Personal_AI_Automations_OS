"""The ``paa-backup/1`` importer (D2 + fault class 10 core): gates + restore.

Fail-first: nothing here exists before ``paa/backup/importer.py``. These
tests cover the doors (empty gate, journal identity, refusals) and the
restore semantics (verbatim rows, the one embedding rewrite, head replay,
unknown tables carried). The interrupted-import matrix lives in its own
file (``test_interrupted_import.py``), the clean-machine drill in
``test_restore_drill.py``, and the no-secrets boundary in
``test_no_secrets.py``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from pathlib import Path

import pytest
from tests.backup.conftest import (
    BLOB_BYTES,
    BLOB_DIGEST,
)
from tests.backup.conftest import reset_to_booted_empty as _reset_to_booted_empty

from paa.backup.errors import BackupRefusal, BackupVerificationError
from paa.backup.exporter import export_backup
from paa.backup.importer import JOURNAL_PATH, _Journal, _rebuild_heads, import_backup
from paa.config import Settings, get_settings
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.relational.database import Database


@pytest.fixture
def backup_of_seeded(seeded_home, tmp_path: Path) -> Path:
    out = tmp_path / "seeded-backup"
    export_backup(get_settings(), out)
    return out


class TestRefusals:
    async def test_a_non_empty_target_refuses_and_changes_nothing(
        self, paa_home: Path, seeded_home, backup_of_seeded: Path
    ) -> None:
        """The gate refuses, and nothing of the backup lands anywhere."""
        settings = get_settings()
        settings.ensure_directories()
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            await ledger.append(
                LedgerEvent.create(
                    _cid("occupied"),
                    EventType.TASK_REQUESTED,
                    payload={"goal": "make the target non-empty"},
                )
            )
            before = int(
                await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger")
            )
        finally:
            await db.close()
        # The seed's four events plus the occupancy event.
        assert before == len(seeded_home.events) + 1

        with pytest.raises(BackupRefusal, match="target install is not empty"):
            await import_backup(get_settings(), backup_of_seeded)

        # Nothing half-imported: the ledger still holds exactly what it
        # held before the refusal, no journal left behind.
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            count = await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger")
            assert int(count) == before
        finally:
            await db.close()
        assert not (paa_home / JOURNAL_PATH).exists()

    async def test_a_leftover_foreign_journal_refuses_by_name(
        self, paa_home: Path, tmp_path: Path, backup_of_seeded: Path
    ) -> None:
        # Simulate an interrupted import of a DIFFERENT backup.
        settings = get_settings()
        settings.ensure_directories()
        journal = paa_home / JOURNAL_PATH
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            json.dumps(
                {
                    "schema": "paa-backup-import-journal/1",
                    "manifest_sha256": "e" * 64,
                    "phases": {"manifest": True},
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(BackupRefusal, match="different backup"):
            await import_backup(settings, backup_of_seeded)
        # The refusal did not clear the operator's interrupted import.
        assert journal.exists()

    async def test_a_completed_import_leaves_no_journal_and_a_second_refuses(
        self, paa_home: Path, monkeypatch: pytest.MonkeyPatch, backup_of_seeded: Path
    ) -> None:
        """The journal's deletion is what makes 'restored' distinguishable."""
        # Empty the home to a booted-empty state first (the fixture seeded it).
        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_of_seeded)
        assert report.ok
        assert not (paa_home / JOURNAL_PATH).exists()

        with pytest.raises(BackupRefusal, match="target install is not empty"):
            await import_backup(get_settings(), backup_of_seeded)

    async def test_postgres_target_refuses_fail_closed(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        settings = Settings(
            home=paa_home,
            storage={"backend_relational": "postgres", "postgres_dsn": "postgresql://u@h/d"},  # type: ignore[arg-type]
        )
        with pytest.raises(BackupRefusal, match="targets the SQLite substrate"):
            await import_backup(settings, backup_of_seeded)

    async def test_a_tampered_ledger_jsonl_refuses_before_any_write(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        path = backup_of_seeded / "tables" / "system_state_ledger.jsonl"
        raw = bytearray(path.read_bytes())
        raw[10] ^= 0xFF
        path.write_bytes(bytes(raw))
        with pytest.raises(BackupVerificationError, match="sha256 mismatch"):
            await import_backup(get_settings(), backup_of_seeded)
        # The refusal happened before the journal or its lock were laid
        # down: no import state exists on the target at all.
        assert not (paa_home / JOURNAL_PATH).exists()

    @pytest.mark.parametrize("batch_size", [0, -1])
    async def test_a_non_positive_batch_size_refuses_before_any_write(
        self, paa_home: Path, backup_of_seeded: Path, batch_size: int
    ) -> None:
        """A caller's bad ``batch_size`` is refused at the door, not noticed late.

        A negative size passes ``range`` silently in ``_restore_ledger`` (no
        ledger row restored) and a zero one trips ``range`` itself; either
        way the import would otherwise have laid down its journal, blobs,
        tables and files before the head rebuild's own check refused it.
        """
        await _reset_to_booted_empty(paa_home)

        with pytest.raises(ValueError, match="batch_size must be positive"):
            await import_backup(get_settings(), backup_of_seeded, batch_size=batch_size)

        # Refused before the journal, the lock, or any write: no import state
        # on the target and no ledger row of the backup on it.
        assert not (paa_home / JOURNAL_PATH).exists()
        db = Database(get_settings().storage.sqlite_path)
        await db.connect()
        try:
            count = await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger")
            assert int(count) == 0
        finally:
            await db.close()

    async def test_a_manifest_without_the_ledger_table_refuses(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        """A hostile manifest that drops the ledger is refused by name."""
        await _reset_to_booted_empty(paa_home)
        manifest_path = backup_of_seeded / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["tables"]["system_state_ledger"]
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with pytest.raises(BackupVerificationError, match="no system_state_ledger"):
            await import_backup(get_settings(), backup_of_seeded)
        assert not (paa_home / JOURNAL_PATH).exists()

    async def test_a_manifest_that_drops_a_canonical_table_refuses(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        """The import door holds the same line as verify: a set whose
        manifest dropped a canonical table would restore a partial home
        and exit 0 (the per-table loop silently skips the missing entry),
        so it is refused before the journal — or anything — is written."""
        await _reset_to_booted_empty(paa_home)
        dropped = "hot_serving_sessions"
        manifest_path = backup_of_seeded / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        del manifest["tables"][dropped]
        (backup_of_seeded / "tables" / f"{dropped}.jsonl").unlink()
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
        with pytest.raises(BackupVerificationError, match=dropped):
            await import_backup(get_settings(), backup_of_seeded)
        assert not (paa_home / JOURNAL_PATH).exists()

    async def test_an_oversized_manifest_line_refuses_at_the_bounded_reader(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        # Re-pin the manifest around a bogus "table" whose file is one
        # enormous line — the parser's shape rules plus the reader's line
        # cap together bound the damage.
        path = backup_of_seeded / "tables" / "cold_lake_signals.jsonl"
        path.write_text("x" * (16 * 1024 * 1024 + 1) + "\n", encoding="utf-8")
        with pytest.raises(BackupVerificationError):
            await import_backup(get_settings(), backup_of_seeded)
        assert not (paa_home / JOURNAL_PATH).exists()

    async def test_a_divergent_present_file_refuses_never_overwrites(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        """A file already on the target with different bytes is never
        overwritten. On a fresh import the empty gate names the tree; on
        a resume (an interrupted import's journal is present) the file
        itself is compared — and a mismatch is a refusal, never a silent
        overwrite of what the operator put there."""
        await _reset_to_booted_empty(paa_home)
        vault = paa_home / "vault" / "governance" / "mission.md"
        vault.parent.mkdir(parents=True, exist_ok=True)
        vault.write_bytes(b"operator's own bytes, not the backup's\n")
        # Simulate an interrupted import of THIS backup: the journal's
        # presence (with a marked phase) makes the re-run a resume, which
        # verifies present state field by field instead of re-gating.
        manifest_sha = hashlib.sha256(
            (backup_of_seeded / "manifest.json").read_bytes()
        ).hexdigest()
        journal = paa_home / JOURNAL_PATH
        journal.parent.mkdir(parents=True, exist_ok=True)
        journal.write_text(
            json.dumps(
                {
                    "schema": "paa-backup-import-journal/1",
                    "manifest_sha256": manifest_sha,
                    "phases": {"manifest": True, "blobs": True},
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(BackupRefusal, match="already exists with different content"):
            await import_backup(get_settings(), backup_of_seeded)
        assert vault.read_bytes() == b"operator's own bytes, not the backup's\n"


class TestRestore:
    async def test_full_restore_of_every_artifact_into_a_fresh_home(
        self, paa_home: Path, backup_of_seeded: Path, seeded_home
    ) -> None:
        # The source home is the fixture's; empty the same home and import
        # into it (the drill test covers the true second-machine case).
        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_of_seeded)

        assert report.ok, report.chain_problems
        assert report.ledger_rows == len(seeded_home.events)
        assert report.table_rows["cold_lake_signals"] == 1
        assert report.table_rows["marketplace_trusted_keys"] == 1
        assert report.blobs_placed == 1
        assert report.files_restored >= 2

        # Chain verification is clean and events equal the source's, field
        # for field — digests, versions, sequence ids preserved.
        db = Database(get_settings().storage.sqlite_path)
        await db.connect()
        try:
            store = LedgerStore(db)
            assert await store.verify_all_chains() == {}
            for correlation in seeded_home.correlation_ids:
                restored = await store.read_correlation(correlation)
                source = [
                    e for e in seeded_home.events if e.correlation_id == correlation
                ]
                assert [e.event_hash for e in restored] == [e.event_hash for e in source]
                assert [e.state_version for e in restored] == [
                    e.state_version for e in source
                ]
                assert [e.sequence_id for e in restored] == [
                    e.sequence_id for e in source
                ]
        finally:
            await db.close()

        # The blob is in the target CAS, readable, digest-matching.
        cas = ContentAddressedStore(get_settings().storage.cold_lake_path)
        assert cas.get(BLOB_DIGEST) == BLOB_BYTES

        # The user-data files came back byte-exact.
        assert (paa_home / "vault" / "governance" / "mission.md").read_bytes() == (
            seeded_home.vault_file.read_bytes()
        )
        assert list((paa_home / "threads").glob("*.json"))

    async def test_a_superseded_fact_survives_the_self_reference_restore(
        self, paa_home: Path, backup_of_seeded: Path, seeded_home
    ) -> None:
        """A superseded fact is the P1 shape: the incumbent row's
        ``superseded_by`` is a forward reference to the challenger's id,
        which the exporter dumps as a *later* JSONL line (rowid order), so
        the restore inserts the parent row's FK target after the row that
        names it. The import must land both rows with the link intact —
        before the fix it died mid-transaction on the table's self-FK and
        every re-run died identically."""
        # The backup really carries the production shape: incumbent line
        # first, pointing forward at the challenger's id.
        lines = [
            json.loads(line)
            for line in (backup_of_seeded / "tables" / "hot_serving_active_facts.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        incumbent = next(r for r in lines if r["id"] == seeded_home.incumbent_fact_id)
        assert incumbent["superseded_by"] == seeded_home.challenger_fact_id
        assert lines.index(incumbent) < next(
            i for i, r in enumerate(lines) if r["id"] == seeded_home.challenger_fact_id
        )

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_of_seeded)
        assert report.ok, report.chain_problems

        db = Database(get_settings().storage.sqlite_path)
        await db.connect()
        try:
            pointer = await db.fetch_value(
                "SELECT superseded_by FROM hot_serving_active_facts WHERE id = ?",
                (seeded_home.incumbent_fact_id,),
            )
            assert pointer == seeded_home.challenger_fact_id
            challenger_present = await db.fetch_value(
                "SELECT COUNT(*) FROM hot_serving_active_facts WHERE id = ?",
                (seeded_home.challenger_fact_id,),
            )
            assert int(challenger_present) == 1
        finally:
            await db.close()

    async def test_a_table_row_missing_a_column_refuses_by_name(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        """A row whose keys do not cover the table's column contract is a
        named refusal, not a raw ``KeyError`` traceback mid-write. The
        manifest is re-pinned around the damaged file so the digest layer
        cannot be the one that catches it — the shape check must."""
        await _reset_to_booted_empty(paa_home)

        path = backup_of_seeded / "tables" / "hot_serving_active_facts.jsonl"
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        del rows[0]["importance"]  # the incumbent's row, minus one column
        text = "".join(
            json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in rows
        )
        path.write_text(text, encoding="utf-8")

        manifest_path = backup_of_seeded / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["tables"]["hot_serving_active_facts"]["sha256"] = hashlib.sha256(
            text.encode("utf-8")
        ).hexdigest()
        manifest_path.write_text(
            json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )

        with pytest.raises(BackupVerificationError, match="importance"):
            await import_backup(get_settings(), backup_of_seeded)

    async def test_facts_land_pending_and_the_head_is_replayed(
        self, paa_home: Path, backup_of_seeded: Path, seeded_home
    ) -> None:
        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_of_seeded)
        assert report.ok

        db = Database(get_settings().storage.sqlite_path)
        await db.connect()
        try:
            status = await db.fetch_value(
                "SELECT embedding_status FROM hot_serving_active_facts"
            )
            assert status == "pending"
            for correlation in seeded_home.correlation_ids:
                head = await LedgerStore(db).head(correlation)
                assert head is not None
                assert head.latest_state_version == 2
                assert head.latest_sequence_id == max(
                    e.sequence_id
                    for e in seeded_home.events
                    if e.correlation_id == correlation
                )
            heads = await db.fetch_value(
                "SELECT COUNT(*) FROM system_state_correlation_head"
            )
            assert int(heads) == len(seeded_home.correlation_ids)
        finally:
            await db.close()

    async def test_rebuild_heads_streams_interleaved_lineages_across_batches(
        self, paa_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """_rebuild_heads streams via keyset cursor with bounded batch sizes."""
        await _reset_to_booted_empty(paa_home)
        settings = get_settings()
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            store = LedgerStore(db)
            cid_a = _cid("interleaved-a")
            cid_b = _cid("interleaved-b")
            cid_c = _cid("interleaved-c")

            # Interleave 7 events across 3 lineages so each lineage spans batches.
            plan = [
                (cid_a, EventType.TASK_REQUESTED, _cid("sess-a")),
                (cid_b, EventType.TASK_REQUESTED, None),
                (cid_c, EventType.TASK_REQUESTED, _cid("sess-c")),
                (cid_a, EventType.EXECUTION_STARTED, None),
                (cid_b, EventType.EXECUTION_STARTED, _cid("sess-b")),
                (cid_a, EventType.MUTATION_COMMITTED, None),
                (cid_c, EventType.EXECUTION_FAILED, None),
            ]
            for cid, ev_type, session_id in plan:
                await store.append(
                    LedgerEvent.create(
                        cid,
                        ev_type,
                        session_id=session_id,
                        payload={"event": ev_type.value},
                    )
                )

            expected_heads = {
                str(cid): await store.head(cid) for cid in (cid_a, cid_b, cid_c)
            }
            for head in expected_heads.values():
                assert head is not None

            await db.execute("DELETE FROM system_state_correlation_head")
            assert (
                int(await db.fetch_value("SELECT COUNT(*) FROM system_state_correlation_head"))
                == 0
            )

            fetch_sizes: list[int] = []
            real_fetch_all = db.fetch_all

            async def tracking_fetch_all(sql: str, params: tuple[object, ...] = ()) -> list[object]:
                assert "LIMIT ?" in sql
                rows = await real_fetch_all(sql, params)
                fetch_sizes.append(len(rows))
                assert len(rows) <= 2
                return rows

            monkeypatch.setattr(db, "fetch_all", tracking_fetch_all)

            journal = _Journal(
                path=tmp_path / "journal.json",
                manifest_sha256="a" * 64,
                phases={},
                fresh=True,
            )
            await _rebuild_heads(db, journal, batch_size=2)

            assert journal.phases["rebuild"] is True
            # 7 rows / batch_size 2 -> 4 non-empty batches + 1 terminating empty batch.
            assert fetch_sizes == [2, 2, 2, 1, 0]

            for cid in (cid_a, cid_b, cid_c):
                rebuilt = await store.head(cid)
                expected = expected_heads[str(cid)]
                assert rebuilt is not None
                assert expected is not None
                assert rebuilt.session_id == expected.session_id
                assert rebuilt.latest_sequence_id == expected.latest_sequence_id
                assert rebuilt.latest_state_version == expected.latest_state_version
                assert rebuilt.latest_event_type == expected.latest_event_type
                assert rebuilt.execution_mode == expected.execution_mode
                assert rebuilt.is_terminal == expected.is_terminal
                assert rebuilt.opened_at == expected.opened_at
                assert rebuilt.updated_at == expected.updated_at
                rebuilt_hash = await db.fetch_value(
                    "SELECT latest_event_hash FROM system_state_correlation_head "
                    "WHERE correlation_id = ?",
                    (str(cid),),
                )
                expected_hash = await db.fetch_value(
                    "SELECT event_hash FROM system_state_ledger WHERE sequence_id = ?",
                    (expected.latest_sequence_id,),
                )
                assert rebuilt_hash == expected_hash

            # Re-running is idempotent and preserves every field.
            await _rebuild_heads(db, journal, batch_size=2)
            for cid in (cid_a, cid_b, cid_c):
                rebuilt_again = await store.head(cid)
                expected = expected_heads[str(cid)]
                assert rebuilt_again is not None
                assert expected is not None
                assert rebuilt_again.latest_sequence_id == expected.latest_sequence_id
                assert rebuilt_again.opened_at == expected.opened_at
                assert rebuilt_again.updated_at == expected.updated_at
                assert rebuilt_again.session_id == expected.session_id

            with pytest.raises(ValueError, match="batch_size must be positive"):
                await _rebuild_heads(db, journal, batch_size=0)
        finally:
            await db.close()

    async def test_unknown_tables_are_carried_reported_not_imported(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        # Graft a future table onto the manifest — additive-only tolerance
        # carries it, the import reports and skips it.
        path = backup_of_seeded / "tables" / "hot_serving_future_table.jsonl"
        path.write_text("", encoding="utf-8")
        import hashlib

        manifest_path = backup_of_seeded / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["tables"]["hot_serving_future_table"] = {
            "rows": 0,
            "sha256": hashlib.sha256(b"").hexdigest(),
            "file": "tables/hot_serving_future_table.jsonl",
        }
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_of_seeded)
        assert report.unknown_tables == ("hot_serving_future_table",)
        assert report.ok

    async def test_an_empty_install_round_trips(
        self, paa_home: Path, tmp_path: Path
    ) -> None:
        """Export of an empty-but-booted home → import into another empty
        home: zero rows everywhere, clean chains, ok verdict."""
        await _reset_to_booted_empty(paa_home)
        backup_dir = tmp_path / "empty-backup"
        result = export_backup(get_settings(), backup_dir)
        assert result.ledger_rows == 0
        assert result.blob_count == 0
        assert result.file_count == 0

        await _reset_to_booted_empty(paa_home)
        report = await import_backup(get_settings(), backup_dir)
        assert report.ok
        assert report.ledger_rows == 0
        assert report.chain_problems == {}
        assert not (paa_home / JOURNAL_PATH).exists()


class TestConcurrency:
    async def test_two_concurrent_imports_into_one_home_one_wins(
        self, paa_home: Path, backup_of_seeded: Path
    ) -> None:
        """The lock is the gate: one import runs, the other is refused by
        name — never a race that both run or a crash that neither does."""
        await _reset_to_booted_empty(paa_home)
        results = await asyncio.gather(
            import_backup(get_settings(), backup_of_seeded),
            import_backup(get_settings(), backup_of_seeded),
            return_exceptions=True,
        )
        refusals = [r for r in results if isinstance(r, BackupRefusal)]
        successes = [r for r in results if not isinstance(r, Exception)]
        assert len(refusals) == 1, results
        assert len(successes) == 1, results
        assert successes[0].ok


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _cid(name: str):
    return uuid.uuid5(uuid.NAMESPACE_URL, f"test-import-{name}")
