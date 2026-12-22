"""The ``paa backup`` CLI doors, end to end through Typer's CliRunner.

Export → verify → import into a *second* fresh home → the second import's
non-empty refusal → tamper refusal at exit 1 → the Postgres substrate's
fail-closed refusal at exit 2 → the interrupted-import resume through the
door. The doors run the real library calls against a real seeded home;
the only thing under test here is the wiring: arguments in, exit codes
and human sentences out.

These tests are synchronous on purpose (the ``tests/cli`` convention):
the doors call ``asyncio.run`` internally, and an async test would give
that call a loop it is forbidden to nest into. The home seeding therefore
runs through one ``asyncio.run`` driver of its own.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from pathlib import Path

import pytest
from tests.backup.conftest import (
    _now_iso,
    _seed_events,
    _seed_user_data,
    reset_to_booted_empty,
)
from typer.testing import CliRunner

from paa.cli.main import app
from paa.config import get_settings, reset_settings_cache
from paa.ledger.store import LedgerStore
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.relational.database import Database

runner = CliRunner()

_VAULT_BYTES = b"strategic memory, byte-exact\n"


def _boot_seeded_home(paa_home: Path) -> int:
    """Seed the real stack (ledger, blob, user-data rows, files) and
    return the event count — the same shape the async ``seeded_home``
    fixture builds, driven synchronously for these sync tests."""

    async def _do() -> int:
        settings = get_settings()
        settings.ensure_directories()
        db = Database(settings.storage.sqlite_path)
        await db.connect()
        try:
            ledger = LedgerStore(db)
            events, _ = await _seed_events(ledger)
            store = ContentAddressedStore(settings.storage.cold_lake_path)
            await _seed_user_data(db, store)
            await db.execute(
                "INSERT INTO marketplace_trusted_keys (key_id, public_key, owner, added_at) "
                "VALUES (?, ?, ?, ?)",
                ("b" * 64, "public-verification-material", "seed", _now_iso()),
            )
        finally:
            await db.close()
        vault = paa_home / "vault" / "governance" / "mission.md"
        vault.parent.mkdir(parents=True, exist_ok=True)
        vault.write_bytes(_VAULT_BYTES)
        thread = paa_home / "threads" / f"{uuid.uuid4()}.json"
        thread.parent.mkdir(parents=True, exist_ok=True)
        thread.write_text(json.dumps({"thread_id": "seed"}), encoding="utf-8")
        return len(events)

    return asyncio.run(_do())


@pytest.fixture
def seeded(paa_home: Path) -> int:
    return _boot_seeded_home(paa_home)


@pytest.fixture
def backup_of_seeded(seeded: int, tmp_path: Path) -> Path:
    out = tmp_path / "cli-backup"
    result = runner.invoke(app, ["backup", "export", str(out)])
    assert result.exit_code == 0, result.output
    assert (out / "manifest.json").is_file()
    return out


def test_export_verify_and_import_through_the_cli(
    paa_home: Path,
    seeded: int,
    backup_of_seeded: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Verify the set offline through the door.
    result = runner.invoke(app, ["backup", "verify", str(backup_of_seeded)])
    assert result.exit_code == 0, result.output
    assert "chain integrity: ok" in result.output

    # Machine B: a fresh home the import door restores into.
    home_b = tmp_path / "machine-b"
    home_b.mkdir()
    monkeypatch.setenv("PAA_HOME", str(home_b))
    reset_settings_cache()

    result = runner.invoke(app, ["backup", "import", str(backup_of_seeded)])
    assert result.exit_code == 0, result.output
    assert "restored" in result.output
    assert (home_b / "state" / "paa.db").is_file()
    assert (home_b / "vault" / "governance" / "mission.md").read_bytes() == _VAULT_BYTES

    # The completed home refuses a second import (non-empty target).
    result = runner.invoke(app, ["backup", "import", str(backup_of_seeded)])
    assert result.exit_code == 2, result.output
    assert "refused" in result.output


def test_the_json_door_shapes(
    paa_home: Path, seeded: int, backup_of_seeded: Path, tmp_path: Path
) -> None:
    result = runner.invoke(app, ["backup", "export", str(tmp_path / "json-out"), "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["schema"] == "paa-backup/1"
    assert payload["ledger_rows"] == seeded
    assert payload["blobs"] == 1

    result = runner.invoke(app, ["backup", "verify", str(backup_of_seeded), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["ok"] is True


def test_a_tampered_set_fails_verification_with_exit_one(
    paa_home: Path, seeded: int, backup_of_seeded: Path
) -> None:
    blobs = sorted((backup_of_seeded / "blobs").iterdir())
    blobs[0].write_bytes(b"tampered frame bytes")
    result = runner.invoke(app, ["backup", "verify", str(backup_of_seeded)])
    assert result.exit_code == 1, result.output
    assert "backup verify failed" in result.output


def test_an_import_of_garbage_refuses_with_exit_two(
    paa_home: Path, tmp_path: Path
) -> None:
    empty = tmp_path / "not-a-backup"
    empty.mkdir()
    result = runner.invoke(app, ["backup", "import", str(empty)])
    assert result.exit_code == 2, result.output
    assert "refused" in result.output


def test_the_postgres_substrate_refuses_fail_closed_through_the_door(
    paa_home: Path, seeded: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-005: the honest error naming v1's SQLite scope, exit 2."""
    monkeypatch.setenv("PAA_STORAGE__BACKEND_RELATIONAL", "postgres")
    monkeypatch.setenv("PAA_STORAGE__POSTGRES_DSN", "postgresql://u@h/d")
    reset_settings_cache()
    try:
        result = runner.invoke(app, ["backup", "export", str(tmp_path / "pg-out")])
    finally:
        reset_settings_cache()
    assert result.exit_code == 2, result.output
    assert "SQLite substrate only" in result.output


def test_the_against_home_key_report(
    paa_home: Path, seeded: int, backup_of_seeded: Path
) -> None:
    """No attest key on this home → the availability sentence says the
    operator must restore the key out of band."""
    result = runner.invoke(
        app, ["backup", "verify", str(backup_of_seeded), "--against-home"]
    )
    assert result.exit_code == 0, result.output
    assert "key availability" in result.output
    assert "attest key: missing" in result.output


def test_the_import_door_resumes_an_interrupted_import(
    paa_home: Path, seeded: int, backup_of_seeded: Path
) -> None:
    """Fault class 10 through the CLI: an interrupted import's journal is
    adopted by the re-run, which converges — the completed restore is
    indistinguishable from an uninterrupted one."""
    from paa.backup.importer import JOURNAL_PATH

    asyncio.run(reset_to_booted_empty(paa_home))
    # The crash residue: a journal for THIS backup that got as far as the
    # blobs boundary, then died.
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

    result = runner.invoke(app, ["backup", "import", str(backup_of_seeded)])
    assert result.exit_code == 0, result.output
    assert "restored" in result.output
    # The journal is gone: the re-run finished what the crash started.
    assert not journal.exists()
    assert (paa_home / "vault" / "governance" / "mission.md").is_file()
