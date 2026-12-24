"""Offline verification of a ``paa-backup/1`` set against its own manifest.

Spec §6.1's refusal — "a backup containing data but no way to verify or
restore it" — made operational. The ``paa backup verify`` door runs this
against a directory with no home and no runtime; the importer runs the
same checks *before writing anything*, so a backup that cannot be verified
is refused rather than half-restored.

Three layers of verification, in order:

1. **Payload identity** — every ``tables/*.jsonl``, ``blobs/*`` and
   ``files/*`` artifact is hashed and compared to the manifest's list. A
   mismatch names the artifact and stops there.
2. **Ledger chain** — the ledger JSONL's rows are recomputed event by
   event (``compute_event_digest`` over the row's own fields, the
   genesis-to-tip ``prev_hash`` linkage, dense ``state_version``) exactly
   as :meth:`~paa.ledger.store.LedgerStore.verify_chain` does on the live
   store. The JSONL carries the full 17-column row precisely so this is
   possible — the consumer-view export (``paa-export/1``) deliberately
   cannot support it.
3. **Counts and shapes** — rows per table match the manifest, JSONL lines
   are bounded, and every read is capped so a hostile set is a named
   refusal rather than a memory hazard.

With a home (``--against-home``), the report adds the signing-key
availability check: whether this machine's attest key matches the
identity the manifest records — reported, never fatal, because the key is
meant to move out of band.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import zstandard

from paa.backup.errors import BackupVerificationError
from paa.backup.manifest import (
    EXPORTED_TABLES,
    LEDGER_TABLE,
    MAX_JSONL_LINE_BYTES,
    MAX_TABLE_ROWS,
    Manifest,
    load_manifest,
)
from paa.core.types import EventType
from paa.ledger.events import GENESIS_HASH, compute_event_digest
from paa.storage.relational.database import from_iso

__all__ = ["VerifyReport", "read_jsonl_rows", "verify_backup", "verify_ledger_rows"]

#: How many chain problems are reported per lineage before the rest are
#: summarised by count — a tampered file should name its damage, not print
#: a thousand near-identical lines.
_MAX_REPORTED_PROBLEMS = 20

_LEDGER_COLUMNS = frozenset(
    {
        "sequence_id", "event_id", "correlation_id", "session_id", "causation_id",
        "state_version", "idempotency_key", "attempt", "discriminator",
        "event_type", "execution_mode", "agent_role", "allocated_worker_image",
        "payload", "prev_hash", "event_hash", "recorded_at",
    }
)

@dataclass
class VerifyReport:
    """What the verification found — facts first, verdicts derived."""

    root: Path
    boundary: int
    table_rows: dict[str, int]
    blobs_verified: int
    files_verified: int
    chain_problems: dict[str, list[str]] = field(default_factory=dict)
    chain_problems_total: int = 0
    unknown_top_level: tuple[str, ...] = ()
    unknown_tables: tuple[str, ...] = ()
    key_report: str | None = None

    @property
    def ok(self) -> bool:
        return not self.chain_problems


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def read_jsonl_rows(path: Path, *, where: str) -> list[dict[str, Any]]:
    """Read a table JSONL, bounded: line cap, row cap, corrupt-line refusal.

    The exporter wrote one JSON object per line; a line longer than
    :data:`MAX_JSONL_LINE_BYTES` is a hostile set, not a big row — the
    value is refused by name rather than parsed. The row cap is enforced
    *while reading*, on the same principle: a file of millions of small
    lines is refused at the :data:`MAX_TABLE_ROWS` cap, not after it has
    been materialized and counted.
    """
    rows: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            for index, line in enumerate(handle, start=1):
                if len(line) > MAX_JSONL_LINE_BYTES:
                    raise BackupVerificationError(
                        f"{where}: line {index} is {len(line)} bytes, over the "
                        f"{MAX_JSONL_LINE_BYTES} line cap — refusing rather than "
                        "reading an unbounded row"
                    )
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise BackupVerificationError(
                        f"{where}: line {index} is not valid JSON: {exc}"
                    ) from exc
                if not isinstance(row, dict):
                    raise BackupVerificationError(
                        f"{where}: line {index} is not a JSON object"
                    )
                if len(rows) == MAX_TABLE_ROWS:
                    raise BackupVerificationError(
                        f"{where}: line {index} takes the table past the "
                        f"{MAX_TABLE_ROWS} row cap — refusing rather than "
                        "reading an unbounded table"
                    )
                rows.append(row)
    except FileNotFoundError as exc:
        raise BackupVerificationError(f"{where}: {path.name} is missing") from exc
    return rows


def verify_ledger_rows(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Recompute the ledger chain from full-row JSONL dicts.

    Returns correlation id -> problems (empty dict = clean). This is the
    same triple check :meth:`~paa.ledger.store.LedgerStore.verify_chain`
    performs on the live store — digest recompute, ``prev_hash`` linkage,
    dense versions — done here on the *backup's own bytes* before anything
    is written anywhere.
    """
    problems: dict[str, list[str]] = {}
    suppressed = {"total": 0}

    def _record(cid: str, message: str) -> None:
        items = problems.setdefault(cid, [])
        if len(items) < _MAX_REPORTED_PROBLEMS:
            items.append(message)
        suppressed["total"] += 1

    by_cid: dict[str, list[dict[str, Any]]] = {}
    seen_sequences: set[Any] = set()
    for index, row in enumerate(rows):
        where = f"ledger row {index}"
        missing = _LEDGER_COLUMNS - set(row)
        if missing:
            _record(
                str(row.get("correlation_id", "?")),
                f"{where}: missing columns {sorted(missing)}",
            )
            continue
        version = row["state_version"]
        if isinstance(version, bool) or not isinstance(version, int):
            # The lineage sort below orders by this value before any
            # per-row conversion guards it; a non-integer (a string, a
            # null, a float) would crash the sort out of the door. It is
            # a named row refusal instead — refused, never a traceback.
            _record(
                str(row["correlation_id"]),
                f"{where}: state_version {version!r} is not an integer — the "
                "lineage is ordered by it, and this build refuses to sort a "
                "value it cannot compare",
            )
            continue
        if row["sequence_id"] in seen_sequences:
            _record(
                str(row["correlation_id"]),
                f"{where}: duplicate sequence_id {row['sequence_id']}",
            )
        seen_sequences.add(row["sequence_id"])
        by_cid.setdefault(str(row["correlation_id"]), []).append(row)

    for cid, lineage in by_cid.items():
        expected_prev = GENESIS_HASH
        expected_version = 1
        for row in sorted(lineage, key=lambda r: r["state_version"]):
            where = f"v{row['state_version']}/{row['event_type']}"
            try:
                event_type = EventType(row["event_type"])
            except ValueError:
                _record(
                    cid,
                    f"{where}: event_type {row['event_type']!r} is not known to this "
                    "build — the digest cannot be verified and the row is refused",
                )
                expected_prev, expected_version = str(row["event_hash"]), expected_version + 1
                continue
            try:
                payload = json.loads(row["payload"])
                if not isinstance(payload, dict):
                    raise BackupVerificationError(f"{where}: payload is not a JSON object")
                recomputed = compute_event_digest(
                    prev_hash=str(row["prev_hash"]),
                    correlation_id=uuid.UUID(str(cid)),
                    event_type=event_type,
                    state_version=int(row["state_version"]),
                    payload=payload,
                    recorded_at=from_iso(str(row["recorded_at"])),
                )
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                _record(cid, f"{where}: digest could not be recomputed ({exc})")
            else:
                if recomputed != row["event_hash"]:
                    _record(
                        cid,
                        f"{where}: digest mismatch — payload or metadata was altered",
                    )
            if str(row["prev_hash"]) != expected_prev:
                _record(
                    cid,
                    f"{where}: broken chain link (expected prev "
                    f"{expected_prev[:12]}…, got {str(row['prev_hash'])[:12]}…)",
                )
            if int(row["state_version"]) != expected_version:
                _record(
                    cid,
                    f"{where}: version gap — expected {expected_version}, "
                    f"got {row['state_version']}",
                )
            expected_prev = str(row["event_hash"])
            expected_version = int(row["state_version"]) + 1
    if suppressed["total"] > _MAX_REPORTED_PROBLEMS:
        first = next(iter(problems))
        problems[first].append(
            f"… {suppressed['total']} problems total, report bounded to "
            f"{_MAX_REPORTED_PROBLEMS} per lineage"
        )
    return problems


def _require_canonical_tables(manifest: Manifest) -> None:
    """Refuse a manifest that dropped a canonical table.

    The exporter writes an entry for every table in
    :data:`EXPORTED_TABLES` — an empty table travels as a zero-row
    entry, so a set that is *missing* one is not an older or leaner set
    (the schema_version gate pins the version): it is a partial one that
    would pass the per-file checks green and restore a partial home.
    Both doors run this — the verifier's and the importer's — before
    anything is written anywhere.
    """
    missing = [name for name in EXPORTED_TABLES if name not in manifest.tables]
    if missing:
        raise BackupVerificationError(
            f"manifest is missing the canonical table(s) {', '.join(missing)} — "
            "the exporter always writes every one of them, so a set that drops "
            "any is partial and would restore a partial home; refusing"
        )


def _verify_table_files(root: Path, manifest: Manifest) -> dict[str, int]:
    """Hash every table JSONL against the manifest; count the rows."""
    counts: dict[str, int] = {}
    for name, entry in manifest.tables.items():
        path = root / entry.file
        if not path.is_file():
            raise BackupVerificationError(f"table {name}: {entry.file} is missing")
        digest = _sha256_file(path)
        if digest != entry.sha256:
            raise BackupVerificationError(
                f"table {name}: sha256 mismatch — manifest pins "
                f"{entry.sha256[:12]}…, file hashes {digest[:12]}…"
            )
        rows = read_jsonl_rows(path, where=f"table {name}")
        if len(rows) != entry.rows:
            raise BackupVerificationError(
                f"table {name}: manifest pins {entry.rows} rows, file holds {len(rows)}"
            )
        counts[name] = len(rows)
    return counts


def _verify_blobs(root: Path, manifest: Manifest) -> int:
    """Decompress and hash every blob against its manifest digest.

    A corrupt zstd frame is the same verdict as a digest mismatch — the
    manifest names bytes the file does not hold — and is *translated*,
    never leaked: a caller catching :class:`BackupVerificationError` must
    not need to know which codec the backup compressed with.
    """
    for entry in manifest.blobs:
        path = root / entry.file
        if not path.is_file():
            raise BackupVerificationError(f"blob {entry.sha256}: {entry.file} is missing")
        hasher = hashlib.sha256()
        size = 0
        try:
            with path.open("rb") as handle:
                source: Any = (
                    zstandard.ZstdDecompressor().stream_reader(handle)
                    if path.suffix == ".zst"
                    else handle
                )
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    hasher.update(chunk)
                    size += len(chunk)
        except zstandard.ZstdError as exc:
            raise BackupVerificationError(
                f"blob {entry.sha256}: the compressed frame is not readable "
                f"({exc}) — the manifest names bytes the file does not hold"
            ) from exc
        digest = hasher.hexdigest()
        if digest != entry.sha256:
            raise BackupVerificationError(
                f"blob {entry.sha256}: raw content hashes {digest} — the manifest "
                "names bytes the file does not hold"
            )
        if size != entry.size_bytes:
            raise BackupVerificationError(
                f"blob {entry.sha256}: manifest pins {entry.size_bytes} raw bytes, "
                f"file holds {size}"
            )
    return len(manifest.blobs)


def _verify_files(root: Path, manifest: Manifest) -> int:
    for entry in manifest.files:
        path = root / entry.file
        if not path.is_file():
            raise BackupVerificationError(f"file {entry.path}: {entry.file} is missing")
        digest = _sha256_file(path)
        if digest != entry.sha256:
            raise BackupVerificationError(
                f"file {entry.path}: sha256 mismatch — manifest pins "
                f"{entry.sha256[:12]}…, file hashes {digest[:12]}…"
            )
        if path.stat().st_size != entry.size_bytes:
            raise BackupVerificationError(
                f"file {entry.path}: manifest pins {entry.size_bytes} bytes, "
                f"file holds {path.stat().st_size}"
            )
    return len(manifest.files)


def _key_availability(home: Path, root: Path) -> str:
    """The signing-key availability sentence for a known home.

    The manifest's identity travels in its own ``signing_material`` block
    (re-read from the manifest's own bytes — the object holds parsed
    fields only); the home's key is read through the exporter's
    identity-only reader, which never returns material.
    """
    from paa.backup.exporter import _signing_material

    material = _signing_material(home)
    key_id = material["attest_key_id"]
    raw = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest_key = (raw.get("signing_material") or {}).get("attest_key_id")
    if key_id is None:
        return (
            "attest key: missing — signed evidence from the source install "
            "cannot be re-verified here until the operator restores the key "
            "out of band"
        )
    if manifest_key == key_id:
        return f"attest key: available (key_id {key_id[:12]}… matches the backup)"
    return (
        f"attest key: present but key_id {key_id[:12]}… differs from the backup's "
        "— the source's signed evidence cannot be re-verified with this key"
    )


def verify_backup(root: Path, *, home: Path | None = None) -> VerifyReport:
    """Verify a backup set offline; raise :class:`BackupVerificationError`
    on any payload mismatch, and report chain problems in the result.
    """
    manifest = load_manifest(root)
    table_rows = _verify_table_files(root, manifest)
    blobs_verified = _verify_blobs(root, manifest)
    files_verified = _verify_files(root, manifest)

    chain_problems: dict[str, list[str]] = {}
    if LEDGER_TABLE in manifest.tables:
        rows = read_jsonl_rows(root / manifest.tables[LEDGER_TABLE].file, where="ledger")
        chain_problems = verify_ledger_rows(rows)
    else:
        raise BackupVerificationError(
            f"manifest has no {LEDGER_TABLE} table — a backup without the ledger "
            "is not a paa-backup/1 set this build can verify"
        )
    _require_canonical_tables(manifest)

    report = VerifyReport(
        root=root,
        boundary=manifest.snapshot_boundary,
        table_rows=table_rows,
        blobs_verified=blobs_verified,
        files_verified=files_verified,
        chain_problems=chain_problems,
        unknown_top_level=manifest.unknown_top_level,
        unknown_tables=manifest.unknown_tables,
    )
    if home is not None:
        report.key_report = _key_availability(home, root)
    return report
