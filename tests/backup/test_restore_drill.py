"""The clean-machine restore drill — spec §6.1's exit line, executable.

Home A (seeded, with an attest key whose private half stays behind) →
``export_backup`` → a *fresh* ``PAA_HOME`` on "machine B" that has never
booted → ``import_backup`` → chain verification on B → replay smoke
(lineage replays, the head is the replay's product) → the blob readable
through B's own CAS → files byte-exact → provenance reported honestly →
key availability reported as missing (the key never travels; the
operator restores it out of band).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.backup.conftest import BLOB_BYTES, BLOB_DIGEST

from paa.backup.exporter import export_backup
from paa.backup.importer import import_backup
from paa.config import get_settings, reset_settings_cache
from paa.ledger.store import LedgerStore
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.relational.database import Database

#: The public half of a drill signing key. Base64 text, deliberately not
#: secret-shaped: the *identity* (its sha256) travels in the manifest,
#: the private half stays on machine A.
_DRILL_PUBLIC_B64 = "ZHJpbGwtcHVibGljLWhhbGY="
#: Machine A's private half — must NEVER appear in the backup set.
_DRILL_PRIVATE_MARKER = "DRILL-ATTEST-PRIVATE-HALF-MARKER"


def _install_attest_key(home: Path) -> None:
    key = home / "attest" / "attest-key.json"
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text(
        json.dumps(
            {
                "algorithm": "hmac-dev-fallback",
                "public_b64": _DRILL_PUBLIC_B64,
                "private_b64": _DRILL_PRIVATE_MARKER,
                "secure": False,
            }
        ),
        encoding="utf-8",
    )


async def test_clean_machine_restore_drill(
    paa_home: Path, seeded_home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup_dir = tmp_path / "drill-backup"
    _install_attest_key(paa_home)

    # Machine A exports the portable set (the key's private half is
    # excluded by path; its identity is all that travels).
    result = export_backup(get_settings(), backup_dir)
    assert result.ledger_rows == len(seeded_home.events)
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    import hashlib

    assert manifest["signing_material"]["attest_key_id"] == hashlib.sha256(
        _DRILL_PUBLIC_B64.encode("ascii")
    ).hexdigest()

    # Machine B: a fresh PAA_HOME that has never booted — the import's
    # own ensure_directories + schema application is its first boot.
    home_b = tmp_path / "machine-b"
    home_b.mkdir()
    monkeypatch.setenv("PAA_HOME", str(home_b))
    reset_settings_cache()

    report = await import_backup(get_settings(), backup_dir)
    assert report.ok, report.chain_problems
    assert report.ledger_rows == len(seeded_home.events)

    # Chain verification on machine B, and the replay smoke: every
    # lineage replays in order and the head row — the replay's own
    # product — carries the last event's digest and version.
    db = Database(get_settings().storage.sqlite_path)
    await db.connect()
    try:
        store = LedgerStore(db)
        assert await store.verify_all_chains() == {}
        for correlation in seeded_home.correlation_ids:
            events = await store.read_correlation(correlation)
            source = [e for e in seeded_home.events if e.correlation_id == correlation]
            assert [e.event_hash for e in events] == [e.event_hash for e in source]
            assert [e.state_version for e in events] == [
                e.state_version for e in source
            ]
            head_row = await db.fetch_one(
                "SELECT latest_event_hash, latest_state_version "
                "FROM system_state_correlation_head WHERE correlation_id = ?",
                (str(correlation),),
            )
            assert head_row is not None
            assert head_row["latest_event_hash"] == events[-1].event_hash
            assert head_row["latest_state_version"] == events[-1].state_version
    finally:
        await db.close()

    # The blob is present in machine B's own CAS and readable through it.
    cas = ContentAddressedStore(get_settings().storage.cold_lake_path)
    assert cas.get(BLOB_DIGEST) == BLOB_BYTES

    # User data arrived byte-exact.
    assert (home_b / "vault" / "governance" / "mission.md").read_bytes() == (
        seeded_home.vault_file.read_bytes()
    )
    assert (home_b / "threads").glob("*.json")

    # Provenance is reported honestly: the source machine's workspace
    # reference is absent here — a fact the operator needs, not a refusal.
    assert report.provenance_absent, "the drill seed references a host path"
    assert "/tmp/backup-drill/source-workspace/file.txt" in report.provenance_absent
    assert report.provenance_present == []

    # Key availability: machine B has no attest key, and the report says
    # exactly what that means — the identity traveled, the key did not.
    assert "attest key: missing" in report.key_report

    # The private half never traveled: the whole backup set does not
    # contain machine A's key material, on any byte of it.
    for path in backup_dir.rglob("*"):
        if path.is_file():
            assert _DRILL_PRIVATE_MARKER.encode() not in path.read_bytes(), path

    # Machine B's home is restored: a second import refuses as non-empty.
    from paa.backup.errors import BackupRefusal

    with pytest.raises(BackupRefusal, match="target install is not empty"):
        await import_backup(get_settings(), backup_dir)
