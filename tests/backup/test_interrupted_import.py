"""Fault class 10 — an import interrupted at *every* durable boundary.

INV-08's boundary vocabulary {manifest, blobs, ledger-batch-k, tables,
files, rebuild, verify} is the shared contract; INV-09 §6 says each
boundary's re-run "first reads what is present and *verifies* it against
the manifest; a mismatch is a refusal, not an overwrite". These tests pin
that: for each boundary (plus the two mid-item and mid-transaction cuts
that matter — a blob placed, a file restored, a ledger batch rolled
back), the import is interrupted *after the boundary's durable write*,
re-run, and must converge to *exactly* the state an uninterrupted import
produces — no duplicate rows, no duplicate blobs, no duplicated journal
effects (it is gone), byte-identical files.

Fail-first: every injection arm targets a real seam of
``paa/backup/importer.py`` — a journal phase mark, a per-item placement
call, a row-params call inside a batch transaction. If the
implementation loses a boundary mark or an idempotent re-check, the
armed run stops raising (the test expects the sentinel) or the re-run
diverges (state comparison), and the test goes red.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tests.backup.conftest import BLOB_DIGEST, reset_to_booted_empty

from paa.backup.importer import JOURNAL_PATH, import_backup
from paa.config import get_settings
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.relational.database import Database

#: The seeded ledger is four events; two batches of two makes the
#: ``ledger-batch-k`` boundary land between them.
BATCH = 2


class _Interrupted(RuntimeError):
    """The injected crash — distinct from every refusal the door raises."""


class _Armed:
    """One injection's on/off switch: armed for the first run, disarmed
    for the re-run (the machine restarted; the fault is gone)."""

    def __init__(self) -> None:
        self.on = True


_Install = Callable[[pytest.MonkeyPatch, _Armed], None]


def _patch_mark_after(
    predicate: Callable[[str, Any], bool], note: str
) -> _Install:
    """Crash right AFTER a journal phase was durably marked."""
    from paa.backup import importer

    def install(monkeypatch: pytest.MonkeyPatch, armed: _Armed) -> None:
        real = importer._Journal.mark

        def wrapped(self: Any, phase: str, value: Any = True) -> None:
            real(self, phase, value)
            if armed.on and predicate(phase, value):
                raise _Interrupted(note)

        monkeypatch.setattr(importer._Journal, "mark", wrapped)

    return install


def _patch_after_item(function_name: str, note: str) -> _Install:
    """Crash right AFTER the first per-item call (blob placed, file
    restored) — the mid-blob / mid-files cut."""
    from paa.backup import importer

    def install(monkeypatch: pytest.MonkeyPatch, armed: _Armed) -> None:
        real = getattr(importer, function_name)
        seen: list[int] = []

        def wrapped(*args: Any, **kwargs: Any) -> bool:
            wrote = real(*args, **kwargs)
            seen.append(1)
            if armed.on and len(seen) >= 1:
                raise _Interrupted(note)
            return wrote

        monkeypatch.setattr(importer, function_name, wrapped)

    return install


def _patch_ledger_params_mid_transaction() -> _Install:
    """Crash INSIDE the second batch's transaction, after its first row
    insert — the transaction must roll back whole, leaving exactly the
    first batch durable."""
    from paa.backup import importer

    def install(monkeypatch: pytest.MonkeyPatch, armed: _Armed) -> None:
        real = importer._ledger_params

        def wrapped(row: dict[str, Any]) -> tuple[Any, ...]:
            if armed.on and int(row["sequence_id"]) >= 3:
                raise _Interrupted(
                    "ledger: crash inside batch 2's transaction; it rolls back whole"
                )
            return real(row)

        monkeypatch.setattr(importer, "_ledger_params", wrapped)

    return install


def _patch_finish_interrupt() -> _Install:
    """Crash after 'verify' was marked, before the journal's deletion —
    the last boundary: the re-run must re-verify idempotently and clear."""
    from paa.backup import importer

    def install(monkeypatch: pytest.MonkeyPatch, armed: _Armed) -> None:
        real = importer._Journal.finish

        def wrapped(self: Any) -> None:
            if armed.on:
                raise _Interrupted("verify: crash before the journal was cleared")
            real(self)

        monkeypatch.setattr(importer._Journal, "finish", wrapped)

    return install


#: One injector per durable boundary (INV-09 §6's set, plus the
#: mid-item/mid-transaction cuts that exercise the per-item idempotency
#: and the batch transaction's all-or-nothing).
SPECIFICATIONS: dict[str, _Install] = {
    "manifest": _patch_mark_after(
        lambda phase, value: phase == "manifest",
        "manifest: crash after the gate marked the journal",
    ),
    "blobs": _patch_mark_after(
        lambda phase, value: phase == "blobs",
        "blobs: crash after the blob boundary was marked",
    ),
    "blobs-mid": _patch_after_item(
        "place_blob", "blobs: crash after the first blob was placed"
    ),
    "ledger-batch-k": _patch_mark_after(
        lambda phase, value: phase == "ledger-batch-k" and int(value) >= 1,
        "ledger: crash after batch 1 of 2 committed",
    ),
    "ledger-mid-txn": _patch_ledger_params_mid_transaction(),
    "ledger": _patch_mark_after(
        lambda phase, value: phase == "ledger",
        "ledger: crash after the whole ledger boundary was marked",
    ),
    "tables-mid": _patch_mark_after(
        lambda phase, value: phase.startswith("table:"),
        "tables: crash after the first table's transaction committed",
    ),
    "tables": _patch_mark_after(
        lambda phase, value: phase == "tables",
        "tables: crash after the tables boundary was marked",
    ),
    "files-mid": _patch_after_item(
        "restore_file", "files: crash after the first file was restored"
    ),
    "files": _patch_mark_after(
        lambda phase, value: phase == "files",
        "files: crash after the files boundary was marked",
    ),
    "rebuild": _patch_mark_after(
        lambda phase, value: phase == "rebuild",
        "rebuild: crash after the head replay was marked",
    ),
    "verify": _patch_finish_interrupt(),
}


async def _capture_state(paa_home: Path) -> dict[str, Any]:
    """Everything the interrupted run must converge to: rows, digests,
    heads, trees, blob presence — the whole restored shape."""
    db = Database(get_settings().storage.sqlite_path)
    await db.connect()
    try:
        ledger = await db.fetch_all(
            "SELECT sequence_id, event_hash FROM system_state_ledger "
            "ORDER BY sequence_id"
        )
        heads = await db.fetch_all(
            "SELECT correlation_id, latest_sequence_id, latest_state_version, "
            "latest_event_hash FROM system_state_correlation_head "
            "ORDER BY correlation_id"
        )
        counts = {
            table: int(
                await db.fetch_value(f"SELECT COUNT(*) FROM {table}") or 0
            )
            for table in (
                "system_state_ledger",
                "cold_lake_signals",
                "cold_lake_artifacts_archive",
                "hot_serving_entity_index",
                "hot_serving_active_facts",
                "hot_serving_relationships",
                "marketplace_trusted_keys",
                "system_state_correlation_head",
            )
        }
        embedding = await db.fetch_value(
            "SELECT embedding_status FROM hot_serving_active_facts"
        )
    finally:
        await db.close()

    tree: dict[str, str] = {}
    for root in ("vault", "threads"):
        for path in sorted((paa_home / root).rglob("*")):
            if path.is_file():
                tree[str(path.relative_to(paa_home))] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    cas = ContentAddressedStore(get_settings().storage.cold_lake_path)
    return {
        "ledger": [(r["sequence_id"], r["event_hash"]) for r in ledger],
        "heads": [
            (
                r["correlation_id"],
                r["latest_sequence_id"],
                r["latest_state_version"],
                r["latest_event_hash"],
            )
            for r in heads
        ],
        "counts": counts,
        "embedding": embedding,
        "tree": tree,
        "blob_present": cas.exists(BLOB_DIGEST),
        "blob_files": len(list((paa_home / "cold_lake" / "blobs").rglob("*"))),
    }


@pytest.fixture
def backup_of_seeded(seeded_home, tmp_path: Path) -> Path:
    from paa.backup.exporter import export_backup

    out = tmp_path / "seeded-backup"
    export_backup(get_settings(), out)
    return out


@pytest.mark.parametrize("boundary", list(SPECIFICATIONS))
async def test_interrupted_at_every_boundary_the_re_run_converges(
    boundary: str,
    paa_home: Path,
    seeded_home,
    backup_of_seeded: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reference: the uninterrupted import's final state."""
    await reset_to_booted_empty(paa_home)
    reference = await import_backup(get_settings(), backup_of_seeded, batch_size=BATCH)
    assert reference.ok, reference.chain_problems
    reference_state = await _capture_state(paa_home)

    # The crash: interrupt at this boundary, mid-import into a fresh home.
    await reset_to_booted_empty(paa_home)
    armed = _Armed()
    SPECIFICATIONS[boundary](monkeypatch, armed)
    with pytest.raises(_Interrupted):
        await import_backup(get_settings(), backup_of_seeded, batch_size=BATCH)
    armed.on = False  # the machine restarted; the fault is gone

    # The re-run converges to exactly the reference state — no duplicate
    # effects anywhere.
    report = await import_backup(get_settings(), backup_of_seeded, batch_size=BATCH)
    assert report.ok, report.chain_problems
    assert report.ledger_rows == len(seeded_home.events)
    assert await _capture_state(paa_home) == reference_state
    assert not (paa_home / JOURNAL_PATH).exists()
    # A converged import is complete: a third run refuses as a non-empty
    # target, not as a resume.
    from paa.backup.errors import BackupRefusal

    with pytest.raises(BackupRefusal, match="target install is not empty"):
        await import_backup(get_settings(), backup_of_seeded, batch_size=BATCH)
