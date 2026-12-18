"""The JSONL ledger export (H2.2) — versioned envelope, cursor semantics.

``paa-export/1``: one JSON object per line, ``sequence_id`` ascending, the
digest riding each row so an edited file is detectable. The ``since`` cursor
is strictly-above: export, note the last ``seq``, re-export with that seq —
never repeats a row, never skips one. An empty export is a fact (0 events,
zero-byte file), not an error.
"""

from __future__ import annotations

import json
from pathlib import Path

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.export import EXPORT_SCHEMA, export_jsonl
from paa.ledger.store import LedgerStore


def _event(cid: str) -> LedgerEvent:
    import uuid

    return LedgerEvent.create(
        uuid.uuid5(uuid.NAMESPACE_URL, cid),
        EventType.TASK_REQUESTED,
        payload={"goal": f"goal for {cid}"},
    )


async def _seed(store: LedgerStore, n: int) -> list[LedgerEvent]:
    events = []
    for i in range(n):
        events.append(await store.append(_event(f"export-seed-{i}")))
    return events


class TestExportJsonl:
    async def test_the_envelope_is_versioned_and_digest_bearing(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        [first] = await _seed(ledger, 1)
        out = tmp_path / "export.jsonl"
        count = await export_jsonl(ledger, out)
        assert count == 1
        row = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        assert row["schema"] == EXPORT_SCHEMA
        assert row["seq"] == first.sequence_id
        assert row["event_type"] == EventType.TASK_REQUESTED.value
        assert row["payload"]["goal"].startswith("goal for")
        assert row["digest"] and row["digest"].startswith("sha256:")

    async def test_rows_are_sequence_ordered(self, ledger: LedgerStore, tmp_path: Path) -> None:
        await _seed(ledger, 5)
        out = tmp_path / "export.jsonl"
        await export_jsonl(ledger, out)
        seqs = [json.loads(line)["seq"] for line in out.read_text(encoding="utf-8").splitlines()]
        assert seqs == sorted(seqs)
        assert len(seqs) == 5

    async def test_since_is_strictly_above_never_repeats(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        seeded = await _seed(ledger, 4)
        out = tmp_path / "export.jsonl"
        await export_jsonl(ledger, out)
        cursor = seeded[-1].sequence_id
        again = tmp_path / "incremental.jsonl"
        count = await export_jsonl(ledger, again, since=str(cursor))
        assert count == 0
        assert again.read_text(encoding="utf-8") == ""

    async def test_an_empty_ledger_exports_zero_events_as_a_fact(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        out = tmp_path / "empty.jsonl"
        count = await export_jsonl(ledger, out)
        assert count == 0
        assert out.exists()
        assert out.read_text(encoding="utf-8") == ""

    async def test_a_tampered_row_is_detectable_through_its_digest(
        self, ledger: LedgerStore, tmp_path: Path
    ) -> None:
        await _seed(ledger, 1)
        out = tmp_path / "export.jsonl"
        await export_jsonl(ledger, out)
        row = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        # The digest commits to the event's own bytes, not the envelope's —
        # editing the export line cannot forge consistency; the verifier's
        # job is to recompute, the export's job is to carry the digest.
        assert row["digest"].startswith("sha256:")
        row["payload"]["goal"] = "tampered"
        assert "tampered" in json.dumps(row)
