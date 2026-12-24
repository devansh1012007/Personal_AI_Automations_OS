"""Data-retention sweep — spec §6.2's lifecycle, v1 (INV-10's design landed).

One sweep, six bounded domains, one report. The sweep never touches the
ledger (the census below *reads* it and reports a count; no ``DELETE``
anywhere names ``system_state_ledger`` — the source of truth stays
append-only), and never touches ``hot_serving_active_facts`` (the memory
curator's territory; the daemon runs this tick after curation, outside its
lock, precisely because the two never contend on a table).

Safety posture, stated once and enforced in the phases below:

* **Dry-run is honest**: a dry sweep computes exactly what a wet sweep
  would delete and deletes nothing; the same state read twice pins the
  counts (``scanned``/``would_delete`` vs ``deleted``).
* **Evidence is named**: dead-letter rows go only after each removed id is
  logged at WARNING by the queue backend — the log line is the audit trail
  (``queue.dead_letter_expired``).
* **References gate content deletion**: the cold-lake GC deletes a blob
  only when no live row references it — the census is a superset of what
  ``paa backup import`` later verifies, so a GC pass cannot leave a future
  backup unrestorable (the D3/backup interlock, including future backup
  manifests: the exporter walks *every* blob, so a referenced blob must
  survive for the *next* export to stay complete and restorable).
* **Integrity before reclamation**: ``VACUUM`` runs only after
  ``integrity_check`` passes — reclaiming space in a corrupt file destroys
  the evidence the operator needs, so a failed check blocks the vacuum.
* **Idempotent by construction**: every phase deletes fixed sets derived
  from state it re-reads — a re-run finds the same predicate already
  satisfied and removes 0.

The daemon drives this on its maintenance loop; the sweeper itself is
purely substrate-shaped (db, queue, runs, blob store, home) so the tests
and the soak script drive it directly with an injected clock.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog

from paa.config import RetentionSettings
from paa.observability.runs import ExecutionRunRepository
from paa.storage.coldlake.base import BlobStore
from paa.storage.coldlake.cas import BlobRef, ContentAddressedStore
from paa.storage.queue.base import MessageQueue
from paa.storage.relational.base import RelationalBackend
from paa.storage.relational.like import like_pattern, like_predicate

__all__ = [
    "BATCH_SIZE",
    "RETENTION_VACUUM_FILENAME",
    "DomainReport",
    "LedgerCensus",
    "RetentionReport",
    "RetentionSweeper",
]

log = structlog.get_logger(__name__)

#: Rows per bounded work unit, everywhere in this module. The decay sweeper's
#: batch discipline (INV-10's load analysis): no single statement or loop
#: iteration carries an unbounded set, and a large table is paged rather than
#: pinned in memory.
BATCH_SIZE = 500

#: Marker filename under PAA_HOME for the vacuum cadence. File-based for the
#: same reason the reflection marker is (improvement/reflection.py): no
#: retention EventType exists, and inventing one for bookkeeping would drag
#: core/types.py and the replay map into a policy concern. Losing the file
#: costs one early vacuum — idempotent, harmless.
RETENTION_VACUUM_FILENAME = "retention_vacuum.json"

# -- SQL: plain literals like the queue backends (no runtime assembly) -----

_QUEUE_DONE_CENSUS_SQL = (
    "SELECT COUNT(*) FROM queue_messages WHERE status = 'done' AND completed_at < ?"
)

# Marks of terminal lineages beyond the newest K. The correlated COUNT
# subquery ranks a mark within its own lineage by state_version (unique per
# lineage — the schema's uq_recovery_mark), so a mark with K-or-more newer
# siblings is dead weight; the JOIN's is_terminal predicate keeps open
# lineages' marks — live restore material — out of the candidate set
# entirely.
_MARKS_CANDIDATES_SQL = """
SELECT m.correlation_id, m.state_version
FROM hot_serving_recovery_marks m
JOIN system_state_correlation_head h ON h.correlation_id = m.correlation_id
WHERE h.is_terminal = 1
  AND (SELECT COUNT(*) FROM hot_serving_recovery_marks m2
       WHERE m2.correlation_id = m.correlation_id
         AND m2.state_version > m.state_version) >= ?
ORDER BY m.correlation_id ASC, m.state_version ASC
LIMIT ?
"""

_MARKS_CANDIDATES_DRY_SQL = _MARKS_CANDIDATES_SQL + "OFFSET ?"

_MARKS_DELETE_SQL = (
    "DELETE FROM hot_serving_recovery_marks WHERE correlation_id = ? AND state_version = ?"
)

_RUNS_CENSUS_SQL = (
    "SELECT COUNT(*) FROM hot_serving_execution_runs "
    "WHERE started_at < ? AND ended_at IS NOT NULL"
)

_LEDGER_CENSUS_SQL = """
SELECT COUNT(*), COALESCE(SUM(length(payload)), 0), MIN(recorded_at)
FROM system_state_ledger
"""

# Blob-reference census: the three sources are exactly what a future
# `paa backup` export carries and what `paa backup import` then resolves —
# a digest in any of them is live forever so far as retention is concerned.
# `sha256_checksum` is included because artifact rows are retrievable by it
# alone (the digest *is* the CAS address by construction), so a row whose
# blob_uri was never populated still pins its blob.
_CENSUS_SIGNALS_SQL = (
    "SELECT DISTINCT blob_uri FROM cold_lake_signals WHERE blob_uri IS NOT NULL"
)
_CENSUS_ARTIFACTS_SQL = (
    "SELECT blob_uri, sha256_checksum FROM cold_lake_artifacts_archive"
)
# The ledger scan is prefiltered by a fixed LIKE over the stub key: only
# blobbed payloads carry the two-key stub shape (ledger/events.py). The
# pattern half and the SQL half both come from the one LIKE module, per the
# house rule — even for a fixed term, the escape clause stays declared so
# the pattern and the statement cannot drift apart.
_CENSUS_LEDGER_SQL = (
    "SELECT payload FROM system_state_ledger WHERE " + like_predicate("payload")  # noqa: S608
)

#: The literal term the ledger prefilter searches for: the stub's own key.
_BLOB_STUB_TERM = '"blob"'


@dataclass(slots=True)
class DomainReport:
    """One domain's outcome.

    ``scanned`` counts what the sweep examined, ``would_delete`` the
    dry-run's honest preview (equal to ``scanned`` minus what a live
    reference kept), ``deleted`` the wet run's removals, and
    ``kept_live_reference`` the candidates a reference gate refused.
    """

    scanned: int = 0
    would_delete: int = 0
    deleted: int = 0
    kept_live_reference: int = 0
    errors: int = 0

    def summary(self) -> dict[str, int]:
        return {
            "scanned": self.scanned,
            "would_delete": self.would_delete,
            "deleted": self.deleted,
            "kept_live_reference": self.kept_live_reference,
            "errors": self.errors,
        }


@dataclass(slots=True)
class LedgerCensus:
    """The never-deleted domain: reported, not bounded (v1 policy)."""

    events: int = 0
    payload_bytes: int = 0
    oldest_recorded_at: str | None = None

    def summary(self) -> dict[str, int | str | None]:
        return {
            "events": self.events,
            "payload_bytes": self.payload_bytes,
            "oldest_recorded_at": self.oldest_recorded_at,
        }


@dataclass(slots=True)
class RetentionReport:
    """The whole sweep's outcome — one log line per domain carries this."""

    dry_run: bool = True
    queue_done: DomainReport = field(default_factory=DomainReport)
    queue_dead: DomainReport = field(default_factory=DomainReport)
    recovery_marks: DomainReport = field(default_factory=DomainReport)
    execution_runs: DomainReport = field(default_factory=DomainReport)
    cold_lake: DomainReport = field(default_factory=DomainReport)
    db_maintenance: DomainReport = field(default_factory=DomainReport)
    ledger_census: LedgerCensus = field(default_factory=LedgerCensus)
    vacuum_ran: bool = False
    vacuum_due: bool = False

    def summary(self) -> dict[str, Any]:
        return {
            "dry_run": self.dry_run,
            "queue_done": self.queue_done.summary(),
            "queue_dead": self.queue_dead.summary(),
            "recovery_marks": self.recovery_marks.summary(),
            "execution_runs": self.execution_runs.summary(),
            "cold_lake": self.cold_lake.summary(),
            "db_maintenance": self.db_maintenance.summary(),
            "ledger_census": self.ledger_census.summary(),
            "vacuum_ran": self.vacuum_ran,
            "vacuum_due": self.vacuum_due,
        }


class RetentionSweeper:
    """Sweep every retention domain once, bounded and observable.

    The constructor takes the substrate, not the runtime, so the daemon, the
    tests and the soak script all build it the same way from the parts they
    have. ``queue``/``runs``/``blob_store`` are optional the way optional
    backends are optional everywhere in this codebase: the phase reports
    what it could not do and moves on — a degraded tick, never a crashed
    one (the daemon's supervisor would restart the whole loop and lose the
    interval over one missing part).
    """

    def __init__(
        self,
        db: RelationalBackend,
        settings: RetentionSettings,
        *,
        queue: MessageQueue | None = None,
        runs: ExecutionRunRepository | None = None,
        blob_store: BlobStore | None = None,
        home: Path | None = None,
        batch_size: int = BATCH_SIZE,
    ) -> None:
        self._db = db
        self._settings = settings
        self._queue = queue
        self._runs = runs
        self._blob_store = blob_store
        self._home = home
        if batch_size < 1:
            raise ValueError(f"batch_size must be >= 1, got {batch_size}")
        self._batch = batch_size

    async def sweep(
        self, *, now: datetime | None = None, dry_run: bool = False
    ) -> RetentionReport:
        """Run one retention pass; ``now`` injects the clock deterministically."""
        from paa.storage.relational.database import utc_now

        reference = now or utc_now()
        report = RetentionReport(dry_run=dry_run)
        await self._sweep_queue_done(reference, report, dry_run)
        await self._sweep_queue_dead(reference, report, dry_run)
        await self._sweep_recovery_marks(report, dry_run)
        await self._sweep_execution_runs(reference, report, dry_run)
        await self._sweep_cold_lake(report, dry_run)
        await self._sweep_db_maintenance(reference, report, dry_run)
        report.ledger_census = await self._ledger_census()
        for name, domain in (
            ("queue_done", report.queue_done),
            ("queue_dead", report.queue_dead),
            ("recovery_marks", report.recovery_marks),
            ("execution_runs", report.execution_runs),
            ("cold_lake", report.cold_lake),
            ("db_maintenance", report.db_maintenance),
        ):
            # One line per domain, never per row (the curator's logging
            # discipline): a sweep over a million done rows still logs six
            # domain lines plus this sweep's summary.
            log.info("retention.swept", domain=name, dry_run=dry_run, **domain.summary())
        log.info("retention.sweep_completed", **report.summary())
        return report

    # -- queues ------------------------------------------------------------

    async def _sweep_queue_done(
        self, now: datetime, report: RetentionReport, dry_run: bool
    ) -> None:
        """Bound ``queue_messages`` done rows (INV-10 F-1)."""
        domain = report.queue_done
        if self._queue is None:
            log.warning("retention.domain_unavailable", domain="queue_done", reason="no queue")
            return
        cutoff = now - timedelta(days=self._settings.queue_done_retention_days)
        try:
            from paa.storage.relational.database import to_iso

            domain.scanned = int(
                await self._db.fetch_value(_QUEUE_DONE_CENSUS_SQL, (to_iso(cutoff),)) or 0
            )
            domain.would_delete = domain.scanned
            if dry_run:
                return
            removed = 0
            # Loop bounded batches until the backend reports an empty one:
            # the queue method itself caps each statement at ``batch_size``.
            while True:
                batch = await self._queue.purge_done_older_than(cutoff, limit=self._batch)
                removed += batch
                if batch < self._batch:
                    break
            domain.deleted = removed
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="queue_done", error=str(exc))

    async def _sweep_queue_dead(
        self, now: datetime, report: RetentionReport, dry_run: bool
    ) -> None:
        """Bound dead letters; the backend names every removed id at WARNING.

        The census comes from the queue backend, not from SQL over
        ``queue_messages``: the purge deletes through the backend, and on the
        Redis topology the backend never writes that table — a relational
        census there would preview a false zero beside real wet deletions off
        the dead keys, which is exactly the dishonest preview this domain
        exists never to give. ``count_dead_older_than`` mirrors the purge's
        predicate on every substrate, so dry == wet everywhere.
        """
        domain = report.queue_dead
        if self._queue is None:
            log.warning("retention.domain_unavailable", domain="queue_dead", reason="no queue")
            return
        cutoff = now - timedelta(days=self._settings.queue_dead_retention_days)
        try:
            domain.scanned = await self._queue.count_dead_older_than(cutoff)
            domain.would_delete = domain.scanned
            if dry_run:
                return
            removed = 0
            while True:
                batch = await self._queue.purge_dead_older_than(cutoff, limit=self._batch)
                removed += batch
                if batch < self._batch:
                    break
            domain.deleted = removed
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="queue_dead", error=str(exc))

    # -- recovery marks ----------------------------------------------------

    async def _sweep_recovery_marks(self, report: RetentionReport, dry_run: bool) -> None:
        """Keep the newest K marks per *terminal* lineage (INV-10 F-3).

        Open lineages never enter the candidate set: their marks are live
        restore material the boot sweep reconciles workspaces against —
        deleting one would launder drift on the next boot. A terminal
        lineage's older marks are dead weight: the sweep already settled
        that lineage against the newest mark.

        Wet mode pages by mutation (delete a page, re-select — the deleted
        rows cannot reappear); dry mode must not mutate, so it pages by
        OFFSET over the same predicate. The two walk the same candidate set,
        which is what the dry-run-equals-wet-report test pins.
        """
        domain = report.recovery_marks
        keep = self._settings.recovery_marks_retention_per_correlation
        try:
            if dry_run:
                offset = 0
                while True:
                    rows = await self._db.fetch_all(
                        _MARKS_CANDIDATES_DRY_SQL, (keep, self._batch, offset)
                    )
                    domain.scanned += len(rows)
                    if len(rows) < self._batch:
                        break
                    offset += self._batch
            else:
                while True:
                    rows = await self._db.fetch_all(_MARKS_CANDIDATES_SQL, (keep, self._batch))
                    if not rows:
                        break
                    pairs = [
                        (str(row["correlation_id"]), int(row["state_version"])) for row in rows
                    ]
                    domain.scanned += len(pairs)
                    await self._db.execute_many(_MARKS_DELETE_SQL, pairs)
                    domain.deleted += len(pairs)
                    if len(rows) < self._batch:
                        break
            domain.would_delete = domain.scanned
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="recovery_marks", error=str(exc))

    # -- execution runs ----------------------------------------------------

    async def _sweep_execution_runs(
        self, now: datetime, report: RetentionReport, dry_run: bool
    ) -> None:
        """Finally schedule ``RunsStore.purge_older_than`` (INV-10 F-4's dead knob)."""
        domain = report.execution_runs
        if self._runs is None:
            log.warning(
                "retention.domain_unavailable", domain="execution_runs", reason="no runs store"
            )
            return
        cutoff = now - timedelta(days=self._settings.execution_runs_retention_days)
        try:
            from paa.storage.relational.database import to_iso

            domain.scanned = int(
                await self._db.fetch_value(_RUNS_CENSUS_SQL, (to_iso(cutoff),)) or 0
            )
            domain.would_delete = domain.scanned
            if dry_run:
                return
            # Unfinished runs are never purged — enforced inside the
            # repository method's WHERE, restated here for the reader.
            domain.deleted = await self._runs.purge_older_than(cutoff)
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="execution_runs", error=str(exc))

    # -- cold lake ----------------------------------------------------------

    async def _sweep_cold_lake(self, report: RetentionReport, dry_run: bool) -> None:
        """Crash-orphan staging sweep (wet only) + blob GC per ``cold_lake_gc``.

        The staging sweep runs only wet even though its deletions are
        crash-junk by design: the dry-run contract is *nothing* is deleted,
        and honouring it uniformly is worth more than previewing a handful
        of ``.part`` files whose count the CAS exposes no read-only view of.
        """
        domain = report.cold_lake
        if self._blob_store is None:
            log.warning("retention.domain_unavailable", domain="cold_lake", reason="no blob store")
            return
        try:
            store = self._content_store()
            if store is None:
                log.info(
                    "retention.cold_lake_gc_unsupported",
                    reason="blob store is not the enumerable filesystem CAS",
                )
                return
            if not dry_run:
                # F-5: the crash-orphan ``.part`` sweep finally runs in
                # production; the grace window is the CAS's own constant.
                swept = store.clear_staging()
                domain.deleted += swept
                if swept:
                    log.info("retention.staging_swept", removed=swept)
            if self._settings.cold_lake_gc == "off":
                return
            await self._gc_blobs(store, domain, dry_run)
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="cold_lake", error=str(exc))

    def _content_store(self) -> ContentAddressedStore | None:
        """The enumerable CAS, or ``None`` when the lake is not enumerable.

        ``iter_blobs`` is a filesystem-CAS capability (ADR-0032 records that
        the ``BlobStore`` contract deliberately has no list operation); the
        S3 backend cannot enumerate, so GC on that substrate is honestly
        skipped rather than pretended.
        """
        return self._blob_store if isinstance(self._blob_store, ContentAddressedStore) else None

    async def _referenced_digests(self) -> set[str]:
        """Every blob digest a live row requires — the GC's reference census.

        A superset of what ``paa backup import`` verifies: the two
        ``blob_uri`` columns it checks, plus the artifact checksum (the
        address itself) and the ledger's blobbed-payload stubs. A digest in
        this set is not a GC candidate, full stop.
        """
        referenced: set[str] = set()
        for row in await self._db.fetch_all(_CENSUS_SIGNALS_SQL):
            digest = str(row["blob_uri"]).removeprefix("cas://")
            if digest:
                referenced.add(digest)
        for row in await self._db.fetch_all(_CENSUS_ARTIFACTS_SQL):
            for value in (row["blob_uri"], row["sha256_checksum"]):
                if value is None:
                    continue
                digest = str(value).removeprefix("cas://")
                if digest:
                    referenced.add(digest)
        for row in await self._db.fetch_all(_CENSUS_LEDGER_SQL, (like_pattern(_BLOB_STUB_TERM),)):
            payload = row["payload"]
            try:
                data = json.loads(payload) if isinstance(payload, str) else payload
            except ValueError:
                # An unparsable payload pins nothing (no reader can resolve
                # it either); skipping is the conservative direction for a
                # census whose failures must never delete *more*.
                continue
            if isinstance(data, dict) and isinstance(data.get("blob"), dict):
                digest = str(data["blob"].get("sha256") or "")
                if digest:
                    referenced.add(digest)
        return referenced

    async def _gc_blobs(
        self, store: ContentAddressedStore, domain: DomainReport, dry_run: bool
    ) -> None:
        """Delete unreferenced blobs — the reference-gated GC, v1.

        Two censuses bracket the candidate list: the first builds it, the
        second re-checks immediately before the deletes, so a reference
        inserted between census and delete keeps its blob. The residual
        window — a reference inserted *during* the delete loop itself — is
        documented and accepted: the CAS is write-again-idempotent (a digest
        is its content's address), so the worst case is a blob the next
        ``put`` of the same bytes re-creates; the alternative, locking every
        writer in one cross-substrate transaction, does not exist here.
        """
        referenced = await self._referenced_digests()
        refs: list[BlobRef] = list(store.iter_blobs())
        candidates = [ref for ref in refs if ref.sha256 not in referenced]
        domain.scanned = len(refs)
        domain.kept_live_reference = len(refs) - len(candidates)
        domain.would_delete = len(candidates)
        if dry_run or not candidates:
            return
        recheck = await self._referenced_digests()
        for ref in candidates:
            if ref.sha256 in recheck:
                # A reference appeared between the two censuses: the blob is
                # live now. Keep it, name it in the report, delete nothing.
                domain.kept_live_reference += 1
                domain.would_delete -= 1
                continue
            if store.delete(ref.sha256):
                domain.deleted += 1

    # -- db maintenance ----------------------------------------------------

    async def _sweep_db_maintenance(
        self, now: datetime, report: RetentionReport, dry_run: bool
    ) -> None:
        """Schedule ``integrity_check`` + ``VACUUM`` (INV-10 F-6), sqlite only.

        The cadence is stamped in the marker file, not the DB: no retention
        table exists and inventing one is a schema change this policy does
        not need. A missing/unreadable marker means due — one early,
        harmless vacuum, the reflection marker's degrade rule. The Postgres
        substrate runs its own autovacuum regime; ``PRAGMA
        integrity_check`` is a SQLite statement, so the phase reports
        unsupported there rather than issuing it.
        """
        domain = report.db_maintenance
        from paa.storage.relational.database import Database

        if not isinstance(self._db, Database):
            log.info(
                "retention.vacuum_unsupported",
                reason="integrity_check/VACUUM are sqlite Database maintenance",
            )
            return
        last = _read_vacuum_marker(self._home)
        interval = timedelta(hours=self._settings.vacuum_interval_hours)
        due = last is None or (now - last) >= interval
        report.vacuum_due = due
        domain.scanned = 1
        domain.would_delete = 1 if due else 0
        if not due or dry_run:
            return
        try:
            if not await self._db.integrity_check():
                # Fail-closed: reclaiming space in a corrupt file destroys
                # the evidence. The tick reports and moves on.
                domain.errors += 1
                log.error("retention.integrity_failed", vacuum_skipped=True)
                return
            # The check-first-then-reclaim pair, in that order, and the
            # marker is written only after a successful reclaim.
            await self._db.vacuum()
            report.vacuum_ran = True
            domain.deleted = 1
            _write_vacuum_marker(self._home, now)
        except Exception as exc:
            domain.errors += 1
            log.error("retention.domain_failed", domain="db_maintenance", error=str(exc))

    # -- the never-deleted domain -------------------------------------------

    async def _ledger_census(self) -> LedgerCensus:
        """Count the ledger — the one domain reported, never pruned (v1)."""
        from paa.storage.relational.database import from_iso

        row = await self._db.fetch_one(_LEDGER_CENSUS_SQL)
        if row is None:
            return LedgerCensus()
        oldest = row[2]
        oldest_text = from_iso(oldest).isoformat() if oldest is not None else None
        return LedgerCensus(
            events=int(row[0] or 0),
            payload_bytes=int(row[1] or 0),
            oldest_recorded_at=oldest_text,
        )


# -- marker file, the reflection precedent --------------------------------


def _vacuum_marker_path(home: Path | None) -> Path | None:
    if home is None:
        return None
    return Path(home) / RETENTION_VACUUM_FILENAME


def _read_vacuum_marker(home: Path | None) -> datetime | None:
    """The last successful vacuum, or ``None`` when unknown (due)."""
    from paa.storage.relational.database import from_iso

    path = _vacuum_marker_path(home)
    if path is None or not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("last_run_at"), str):
            return None
        return from_iso(data["last_run_at"])
    except (ValueError, OSError) as exc:
        # ValueError covers both JSONDecodeError and UnicodeDecodeError; a
        # damaged marker costs one early vacuum, never a crash.
        log.warning("retention.vacuum_marker_unreadable", error=str(exc))
        return None


def _write_vacuum_marker(home: Path | None, when: datetime) -> None:
    """Record a completed vacuum atomically (temp file + os.replace).

    A crash mid-write leaves the old marker intact (one early vacuum on the
    next tick) rather than a truncated one (a false "fresh").
    """
    from paa.storage.relational.database import to_iso

    path = _vacuum_marker_path(home)
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = when if when.tzinfo else when.replace(tzinfo=UTC)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"last_run_at": to_iso(stamp)}))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
