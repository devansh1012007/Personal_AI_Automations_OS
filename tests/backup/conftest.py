"""Shared fixtures for the backup suite: a seeded, real-schema home.

The drill is the spec's own exit line made executable, so the seed is the
*real* stack — a connected :class:`Database` (schema applied), a
:class:`~paa.ledger.store.LedgerStore` appending genuine chain-sealed
events, a content-addressed blob written through the CAS, raw rows in the
user-data tables the STRICT schema validates, and user-data files on disk.
Nothing is faked at a boundary the backup crosses.

The seed also carries a **superseded fact** — the incumbent created, the
challenger written through the production :class:`~paa.memory.facts.FactRepository`
door, the incumbent's ``superseded_by`` pointer set by that store's own
``supersede`` — because production supersession points old→new and the
exporter dumps rows in rowid order, so the incumbent line always references
a later line. An import that cannot restore that shape is an import that
cannot restore any install that ever resolved a memory contradiction.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest

from paa.backup.importer import JOURNAL_PATH
from paa.config import get_settings
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.memory.facts import FactRepository
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.relational.database import Database, to_iso

# A distinctive payload whose bytes the no-secrets and drill tests can
# grep for and whose digest they can assert — chosen so no secret-shape
# regex ever matches it (it must export cleanly).
BLOB_MARKER = "the-oversized-signal-attachment-body"
BLOB_BYTES = (BLOB_MARKER * 64).encode("utf-8")
BLOB_DIGEST = hashlib.sha256(BLOB_BYTES).hexdigest()


@dataclass
class SeededHome:
    """Everything the seed created, for assertions on the far side."""

    home: Path
    events: list[LedgerEvent]
    blob_digest: str
    correlation_ids: list[uuid.UUID]
    signal_id: str
    entity_id: str
    incumbent_fact_id: str
    challenger_fact_id: str
    thread_file: Path
    vault_file: Path

    @property
    def head_hashes(self) -> dict[str, str]:
        """The last event's digest per correlation — the head's authority."""
        return {
            str(cid): [e for e in self.events if e.correlation_id == cid][-1].event_hash
            or ""
            for cid in self.correlation_ids
        }


async def reset_to_booted_empty(paa_home: Path) -> None:
    """Reduce a home to the state a fresh boot leaves: schema'd empty DB,
    empty trees — so an import's empty gate passes.

    Shared by the import, interruption and drill suites: every one of them
    needs "an empty install" that still carries the schema an import
    writes into, which is the state ``Database.connect()``'s migration
    run leaves behind, not a bare directory. The import journal goes
    too — a leftover one from an interrupted test would turn the next
    import into a resume against a wiped home.
    """
    for tree in (
        "vault", "threads", "sessions", "pipelines", "attest", "observe",
        "record", "workspaces", "skills", "specialists",
    ):
        shutil.rmtree(paa_home / tree, ignore_errors=True)
    shutil.rmtree(paa_home / "cold_lake", ignore_errors=True)
    (paa_home / "state" / "paa.db").unlink(missing_ok=True)
    for extra in (paa_home / "state").glob("paa.db-*"):
        extra.unlink()
    (paa_home / JOURNAL_PATH).unlink(missing_ok=True)

    settings = get_settings()
    settings.ensure_directories()
    db = Database(settings.storage.sqlite_path)
    await db.connect()
    await db.close()


def _now_iso() -> str:
    return to_iso(datetime.now(UTC))


async def _seed_events(ledger: LedgerStore) -> tuple[list[LedgerEvent], list[uuid.UUID]]:
    """Two lineages, two events each, the second closed terminally."""
    events: list[LedgerEvent] = []
    correlation_ids: list[uuid.UUID] = []
    for i in range(2):
        cid = uuid.uuid5(uuid.NAMESPACE_URL, f"backup-seed-{i}")
        correlation_ids.append(cid)
        events.append(
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.TASK_REQUESTED,
                    payload={"goal": f"backup seed {i}"},
                )
            )
        )
        events.append(
            await ledger.append(
                LedgerEvent.create(
                    cid,
                    EventType.EXECUTION_STARTED,
                    payload={"step": i},
                    discriminator=f"step-{i}",
                )
            )
        )
    return events, correlation_ids


async def _seed_user_data(
    db: Database, store: ContentAddressedStore
) -> tuple[str, str, str, str]:
    """One blob-backed signal, one artifact, one entity, one superseded fact
    pair — the incumbent written raw (indexed, as a drained install holds it),
    the challenger and the supersession pointer through the production
    ``FactRepository`` door so the row the export carries is the row production
    writes."""
    signal_id = str(uuid.uuid4())
    entity_id = str(uuid.uuid4())
    ref = store.put(BLOB_BYTES)

    await db.execute(
        "INSERT INTO cold_lake_signals (id, received_at, channel, external_id, "
        "raw_payload, content_hash, blob_uri, sync_status, arrival_seq) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            signal_id,
            _now_iso(),
            "backup-test",
            "external-1",
            json.dumps({"summary": "an oversized attachment"}),
            ref.sha256,
            ref.uri,
            "processed",
            1,
        ),
    )
    await db.execute(
        "INSERT INTO cold_lake_artifacts_archive (id, signal_id, correlation_id, "
        "virtual_uri, absolute_host_path, sha256_checksum, size_bytes, compression, "
        "blob_uri, payload_content, archived_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            str(uuid.uuid4()),
            signal_id,
            str(uuid.uuid4()),
            "cas://artifact",
            "/tmp/backup-drill/source-workspace/file.txt",
            # Production-shaped (the archive writer sets checksum, size and
            # uri from the one CAS ref): the checksum IS the digest of the
            # blob the row pins, so the import's widened reference census
            # (R-FIN-004 — the checksum is a live CAS address) resolves it.
            # The row shares the signal's blob rather than pinning bytes the
            # lake never held, which the widened census would rightly flag.
            ref.sha256,
            len(BLOB_BYTES),
            "zstd",
            ref.uri,
            json.dumps({"note": "the archived artifact"}),
            _now_iso(),
        ),
    )
    await db.execute(
        "INSERT INTO hot_serving_entity_index (id, class, canonical_name, aliases, "
        "importance_weight, confidence_rating, attributes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            entity_id,
            "person",
            "Backup Seed",
            json.dumps(["seed"]),
            0.5,
            0.9,
            json.dumps({"source": "test"}),
            _now_iso(),
            _now_iso(),
        ),
    )
    incumbent_fact_id = str(uuid.uuid4())
    await db.execute(
        "INSERT INTO hot_serving_active_facts (id, entity_id, predicate, object_value, "
        "memory_domain, memory_scope, initial_confidence, importance, source_signal_id, "
        "provenance, embedding_status, created_at, last_queried_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            incumbent_fact_id,
            entity_id,
            "seeded_by",
            "backup-suite",
            "general",
            "global",
            0.9,
            0.5,
            signal_id,
            json.dumps({"source": "test"}),
            # 'indexed' on the source machine — the import must land it as
            # 'pending' so this machine's vector drain re-embeds it.
            "indexed",
            _now_iso(),
            _now_iso(),
        ),
    )
    # The production supersession shape: the challenger is *materialized*
    # after the incumbent (a later rowid, a later JSONL line), and the
    # incumbent's forward pointer names it — the exact row set a backup of
    # any install that resolved a contradiction carries.
    facts = FactRepository(db)
    challenger_fact_id = await facts.add_fact(
        entity_id,
        "seeded_by",
        "backup-suite-resolved",
        confidence=0.95,
        source_signal_id=signal_id,
    )
    await facts.supersede(incumbent_fact_id, challenger_fact_id)
    return signal_id, entity_id, incumbent_fact_id, challenger_fact_id


@pytest.fixture
async def seeded_home(paa_home: Path) -> AsyncIterator[SeededHome]:
    """A booted-schema home with real ledger, blob and user-data content."""
    settings = get_settings()
    settings.ensure_directories()
    db = Database(settings.storage.sqlite_path)
    await db.connect()
    try:
        ledger = LedgerStore(db)
        events, correlation_ids = await _seed_events(ledger)
        store = ContentAddressedStore(settings.storage.cold_lake_path)
        signal_id, entity_id, incumbent, challenger = await _seed_user_data(db, store)
        await db.execute(
            "INSERT INTO marketplace_trusted_keys (key_id, public_key, owner, added_at) "
            "VALUES (?, ?, ?, ?)",
            ("b" * 64, "public-verification-material", "seed", _now_iso()),
        )
    finally:
        await db.close()

    vault_file = paa_home / "vault" / "governance" / "mission.md"
    vault_file.parent.mkdir(parents=True, exist_ok=True)
    vault_file.write_bytes(b"strategic memory, byte-exact\n")
    thread_file = paa_home / "threads" / f"{uuid.uuid4()}.json"
    thread_file.parent.mkdir(parents=True, exist_ok=True)
    thread_file.write_text(
        json.dumps({"thread_id": "seed", "state": "IDLE"}), encoding="utf-8"
    )

    yield SeededHome(
        home=paa_home,
        events=events,
        blob_digest=BLOB_DIGEST,
        correlation_ids=correlation_ids,
        signal_id=signal_id,
        entity_id=entity_id,
        incumbent_fact_id=incumbent,
        challenger_fact_id=challenger,
        thread_file=thread_file,
        vault_file=vault_file,
    )
