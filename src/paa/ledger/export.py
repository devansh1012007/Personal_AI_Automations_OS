"""The ledger's JSONL export — the whole event log, one file, honestly (H2.2).

The ledger is the runtime's only source of truth, and until now the only way
out of it was ``paa ledger <id>`` — one lineage at a time, through a human
table. This module is the machine door: every event (or every event after a
``since`` cursor) written as one JSON object per line, in deterministic
``sequence_id`` order, under a versioned envelope a consumer can pin against.

The envelope is ``paa-export/1`` — one object per line::

    {"schema": "paa-export/1", "seq": 12, "event_type": "TASK_REQUESTED",
     "payload": {…}, "digest": "sha256:…"}

* ``seq`` — the event's global ``sequence_id``. The ordering key, and the
  cursor a consumer feeds back as ``since`` for the next incremental export.
* ``event_type`` / ``payload`` — the row's own vocabulary and payload, as
  persisted (the payload in its canonical form, which is what the digest
  commits to).
* ``digest`` — the event's **stored chain digest** (``event_hash``). It is
  carried verbatim, not recomputed: the export is a faithful *copy* of what
  the ledger says, and a tampered ledger exports tampered rows *with their
  tampered digests*. Tamper-visibility is the consumer's one-step check —
  recompute any line's digest (the construction is
  :func:`paa.ledger.events.compute_event_digest`) or run
  :func:`paa.ledger.store.LedgerStore.verify_all_chains` — against the fact
  that the export carries the chain material, not a re-verification claim
  the export cannot honestly make about a ledger it did not author.

Determinism: the line order is ``sequence_id`` ascending (ties are
impossible — the column is a monotonic rowid), payloads are the canonical
JSON-safe forms, and nothing wall-clock-dependent is added. Two exports of
the same ledger state produce byte-identical files.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from paa.ledger.store import LedgerStore

__all__ = ["EXPORT_SCHEMA", "export_jsonl", "export_line", "parse_since"]

#: The export format's identity. Additive changes only within ``/1`` — a
#: new field must be optional and a consumer must survive it; a shape
#: change is ``/2`` and a new module docstring paragraph.
EXPORT_SCHEMA = "paa-export/1"


def parse_since(since: str | None) -> int:
    """Parse a ``--since`` cursor into the sequence bound, honestly.

    ``None`` or an empty string means "from the beginning" — 0, the strict
    lower bound every real ``sequence_id`` is above. Anything else must be
    a non-negative integer; a non-integer cursor is a refusal (a
    ``ValueError`` naming the value), never a silent "export everything",
    because an operator who passed a cursor meant *from here* and an
    export that ignored the cursor would hand back a file that quietly
    contains rows they already have.
    """
    if since is None or since.strip() == "":
        return 0
    try:
        value = int(since.strip(), 10)
    except ValueError as exc:
        raise ValueError(
            f"--since must be a sequence id (a non-negative integer), got {since!r}"
        ) from exc
    if value < 0:
        raise ValueError(
            f"--since must be a non-negative sequence id, got {since!r}"
        )
    return value


def export_line(event: Any) -> str:
    """The ``paa-export/1`` line for one ledger event.

    A pure function of the event: the envelope's four payload fields plus
    the schema tag, ``json.dumps`` with sorted keys so the bytes depend
    only on the values. The digest is the event's stored ``event_hash``
    (prefixed ``sha256:`` so the algorithm travels with the bytes);
    ``None`` — an unsealed event, which the store never returns but a
    hand-built one can be — exports as ``null`` rather than a fabricated
    digest, the same honesty rule the rest of the ledger layer holds.
    """
    event_hash = getattr(event, "event_hash", None)
    digest = f"sha256:{event_hash}" if event_hash else None
    envelope = {
        "schema": EXPORT_SCHEMA,
        "seq": event.sequence_id,
        "event_type": event.event_type.value
        if hasattr(event.event_type, "value")
        else str(event.event_type),
        "payload": event.payload,
        "digest": digest,
    }
    return json.dumps(envelope, sort_keys=True, ensure_ascii=False, default=str)


async def export_jsonl(
    store: LedgerStore,
    out_path: str | Path,
    *,
    since: str | None = None,
) -> int:
    """Export the ledger (or everything after ``since``) to ``out_path``; return the count.

    One JSON object per line, ``sequence_id`` ascending, the
    ``paa-export/1`` envelope (:func:`export_line`). ``since`` is the
    sequence cursor: rows strictly above it are written, so the common
    incremental loop — export, note the last ``seq``, re-export with
    ``--since <that seq>`` — never repeats a row and never skips one.

    Returns the number of events written, so the caller can state the
    export's coverage as a fact ("N events") instead of leaving the
    consumer to count lines. An empty ledger (or an empty remainder after
    the cursor) writes a zero-byte file and returns 0 — an empty export is
    a fact about the ledger, not an error.

    The write is a single pass over :meth:`LedgerStore.events_after` — one
    read, one write, no snapshot protocol. That is deliberate and stated:
    the export is a *consistent-as-read* copy, the same consistency any
    single SELECT has; an append that commits mid-export may or may not be
    in the file, and the last line's ``seq`` is what makes the next export
    exact.

    The file write itself is a blocking call and deliberately lives in the
    sync :func:`_write_lines` helper: the export's I/O profile is one
    SELECT and one sequential write — streaming a few hundred bytes per
    line through an async file API would add machinery to move work that
    finishes in milliseconds.
    """
    bound = parse_since(since)
    events = await store.events_after(bound)
    lines = [export_line(event) for event in events]
    _write_lines(Path(out_path), lines)
    return len(lines)


def _write_lines(path: Path, lines: list[str]) -> None:
    """The blocking half of the export: create parents, write, LF newlines."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as out:
        for line in lines:
            out.write(line)
            out.write("\n")


def export_jsonl_sync(
    store: LedgerStore,
    out_path: str | Path,
    *,
    since: str | None = None,
) -> int:
    """The synchronous wrapper the CLI's one-shot door calls.

    The CLI commands each run their own ``asyncio.run``; this is the same
    export without asking the caller to own an event loop. Kept out of
    ``__all__`` deliberately: the async function is the library contract,
    this is its CLI adapter.
    """
    return asyncio.run(export_jsonl(store, out_path, since=since))
