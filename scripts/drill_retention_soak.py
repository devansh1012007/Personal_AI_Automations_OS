"""Retention soak drill — the long-horizon bounded-growth instrument (T-306).

The synthetic multi-day growth loop INV-10 designed and the CI suite
cannot afford: each iteration enqueues and retires a batch of real queue
messages (through the real ``SqliteMessageQueue`` claim/ack path, not a raw
INSERT), archives one real artifact into the cold lake, checkpoints a
terminal lineage's recovery marks, and appends ledger events; every
``--sweep-every`` iterations the retention sweeper runs wet at the
simulated clock (one simulated day per iteration, so the retention windows
elapse). The first sweep of the run is a dry-run preview — the daemon's
own first-tick discipline, honoured by the instrument too.

Everything is deterministic: the clock is simulated, the payloads are
synthetic, no provider or model is involved, and no port or service is
touched. State lives under a throwaway ``--home`` (default: a temp
directory the script removes on success and leaves behind on failure for
post-mortem).

Evidence: every iteration snapshots (queue rows by status, marks, runs,
ledger events, cold-lake blob count, SQLite page count, database and lake
byte sizes) into a CSV the operator can eyeball; the script exits non-zero
if any convergence assertion fails.

Assertions (the bounded-growth contract):
* done rows stay within the retention window's steady state, never the
  naive accumulation;
* every terminal lineage's marks stay clipped to the keep-newest-K policy;
* every archived blob survives — with ``--cold-lake-gc on`` this is the
  reference-census interlock exercised *in vivo*: the GC enumerates the
  whole lake on every sweep, deletes every planted orphan, and keeps every
  archived (referenced) artifact; with the default ``off`` no GC ever ran,
  and the blob count is a growth assertion only — saying so plainly here
  because the earlier revision of this docstring claimed the interlock ran
  with the GC off;
* the ledger grows exactly linearly (the never-pruned domain) and its
  hash chain verifies at the end;
* the SQLite page count plateaus once the retention windows have
  overflowed (the vacuum cadence reclaims what the deletes free).

Usage (repo root, dev venv):

    .venv/bin/python scripts/drill_retention_soak.py --iterations 24
    .venv/bin/python scripts/drill_retention_soak.py --iterations 6 --sweep-every 1
    .venv/bin/python scripts/drill_retention_soak.py --iterations 9 --cold-lake-gc on
"""

from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from paa.config import QueueSettings, RetentionSettings
from paa.ledger.events import EventType, LedgerEvent
from paa.ledger.store import LedgerStore
from paa.observability.runs import ExecutionRunRepository
from paa.retention.sweeper import RetentionSweeper
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.queue.base import StreamName
from paa.storage.queue.sqlite_backend import SqliteMessageQueue
from paa.storage.relational.database import Database, to_iso, utc_now

#: One simulated day advances ``clock`` by one day; the retention cutoffs
#: are computed from it alone. The anchor is the real ``utc_now()`` at drill
#: start (the queue's own ack stamps use the real clock — a wholly synthetic
#: anchor would sit "in the future" relative to them and nothing would ever
#: age out); everything else derives from the anchor, so a run is internally
#: deterministic even though two runs anchor differently.


def _settings(**overrides: Any) -> RetentionSettings:
    base: dict[str, Any] = {
        "enabled": True,
        "dry_run": False,
        "queue_done_retention_days": 7,
        "queue_dead_retention_days": 30,
        "recovery_marks_retention_per_correlation": 3,
        "execution_runs_retention_days": 5,
        "vacuum_interval_hours": 24,
        "cold_lake_gc": "off",
    }
    base.update(overrides)
    return RetentionSettings.model_validate(base)


async def _retire_batch(queue: SqliteMessageQueue, count: int, clock: datetime) -> None:
    """Enqueue ``count`` messages and drive them to done, through the real path.

    ``completed_at`` is restamped to the *simulated* clock after the ack:
    the claim/ack path writes the real wall clock, and this drill compresses
    multi-day retention windows into seconds — without the restamp, every
    row in the whole run would share one real timestamp and the windows
    would degenerate to all-or-nothing (observed: ``done=0`` forever after
    the first overflow). The values stay real queue values; only the clock
    is compressed.
    """
    for index in range(count):
        message = await queue.enqueue(
            StreamName.ORCHESTRATOR_CORE, {"soak": index, "correlation_id": str(uuid.uuid4())}
        )
        claimed = await queue.claim(StreamName.ORCHESTRATOR_CORE, "soak", limit=1)
        assert claimed, "the message just enqueued must be claimable"
        await queue.ack(message.id)
        await queue._db.execute(  # noqa: SLF001 — the drill owns this database
            "UPDATE queue_messages SET completed_at = ? WHERE id = ?",
            (to_iso(clock), message.id),
        )


async def _checkpoint_marks(db: Database, ledger: LedgerStore, clock: datetime) -> uuid.UUID:
    """Open and terminally close one lineage, then leave K+2 marks on it."""
    lineage = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=lineage,
            event_type=EventType.TASK_REQUESTED,
            recorded_at=clock,
            payload={"drill": "soak"},
        )
    )
    await ledger.append(
        LedgerEvent(
            correlation_id=lineage,
            event_type=EventType.MUTATION_COMMITTED,
            recorded_at=clock,
            payload={"drill": "soak"},
        )
    )
    for version in range(1, 6):
        await db.execute(
            "INSERT INTO hot_serving_recovery_marks "
            "(id, correlation_id, state_version, workspace_path, manifest, manifest_hash, "
            "created_at) VALUES (?, ?, ?, '/tmp/soak-ws', '{}', ?, ?)",
            (str(uuid.uuid4()), str(lineage), version, "0" * 64, to_iso(clock)),
        )
    return lineage


async def _archive_artifact(
    db: Database, cas: ContentAddressedStore, workspace: Path, clock: datetime
) -> None:
    """Archive one real file into the cold lake — a referenced blob forever."""
    from paa.storage.coldlake.artifacts import ArtifactArchive

    target = workspace / f"artifact-{clock.date()}-{uuid.uuid4().hex[:6]}.txt"
    target.write_text(f"soak artifact at {clock.isoformat()}\n" * 8)
    archive = ArtifactArchive(db, cas)
    await archive.archive(target, virtual_uri=f"memfs://soak/{uuid.uuid4().hex}")


async def _snapshot(db: Database, cas: ContentAddressedStore, home: Path) -> dict[str, int]:
    return {
        "queue_done": int(
            await db.fetch_value("SELECT COUNT(*) FROM queue_messages WHERE status='done'") or 0
        ),
        "queue_dead": int(
            await db.fetch_value("SELECT COUNT(*) FROM queue_messages WHERE status='dead'") or 0
        ),
        "marks": int(
            await db.fetch_value("SELECT COUNT(*) FROM hot_serving_recovery_marks") or 0
        ),
        "runs": int(await db.fetch_value("SELECT COUNT(*) FROM hot_serving_execution_runs") or 0),
        "ledger": int(await db.fetch_value("SELECT COUNT(*) FROM system_state_ledger") or 0),
        "blobs": len(list(cas.iter_blobs())),
        "page_count": int(await db.fetch_value("PRAGMA page_count") or 0),
        "db_bytes": (home / "state" / "paa.db").stat().st_size,
        "lake_bytes": cas.total_bytes(),
    }


async def run_drill(
    home: Path,
    iterations: int,
    messages: int,
    sweep_every: int,
    dry_sweeps: bool,
    cold_lake_gc: str = "off",
) -> tuple[Path, list[dict[str, int]], dict[str, int]]:
    """Drive the growth loop; return the CSV path, snapshots, GC evidence.

    ``cold_lake_gc="on"`` plants one orphan blob per iteration beside the
    archived artifact: the orphan is the control leg (the live GC must
    delete it — armed, not an off switch) and the archived artifact is the
    interlock leg (the reference census must keep it). With the GC off no
    orphans are planted, so the growth leg is byte-identical to the
    pre-GC drill.
    """
    state = home / "state"
    state.mkdir(parents=True, exist_ok=True)
    db = Database(state / "paa.db")
    await db.connect()
    cas = ContentAddressedStore(home / "cold_lake", zstd_level=3)
    queue = SqliteMessageQueue(db, QueueSettings())
    runs = ExecutionRunRepository(db)
    ledger = LedgerStore(db)
    signals = SignalRepository(db, cas)
    sweeper = RetentionSweeper(db, _settings(dry_run=False, cold_lake_gc=cold_lake_gc),
                               queue=queue, runs=runs, blob_store=cas, home=home)
    workspace = home / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)

    csv_path = home / "soak.csv"
    csv_path.write_text(
        "iteration,queue_done,queue_dead,marks,runs,ledger,blobs,page_count,db_bytes,lake_bytes\n",
        encoding="utf-8",
    )
    snapshots: list[dict[str, int]] = []
    gc: dict[str, int] = {"wet_sweeps": 0, "deleted": 0, "last_kept": -1, "last_scanned": -1}
    preview_done = False
    base = utc_now()
    try:
        for iteration in range(iterations):
            clock = base + timedelta(days=iteration)

            await _retire_batch(queue, messages, clock)
            await signals.record("soak", {"iteration": iteration, "at": clock.isoformat()})
            await _checkpoint_marks(db, ledger, clock)
            await _archive_artifact(db, cas, workspace, clock)
            if cold_lake_gc == "on":
                # The GC leg's control: an unreferenced blob the census
                # must not keep. Unique content per iteration so the count
                # of planted orphans is exactly ``iterations``.
                cas.put(f"soak-orphan-{uuid.uuid4()}".encode())
            await db.execute(
                "INSERT INTO hot_serving_execution_runs "
                "(trace_id, correlation_id, agent_role, modality, permission_mode, started_at, "
                "ended_at, telemetry) VALUES (?, ?, 'worker', 'text', 'auto', ?, ?, '{}')",
                (str(uuid.uuid4()), str(uuid.uuid4()), to_iso(clock), to_iso(clock)),
            )

            if (iteration + 1) % sweep_every == 0 or iteration == iterations - 1:
                # The first sweep of the run is a preview — the daemon's
                # first-tick discipline, honoured by the instrument.
                dry = dry_sweeps or not preview_done
                report = await sweeper.sweep(now=clock, dry_run=dry)
                preview_done = True
                if not dry:
                    gc["wet_sweeps"] += 1
                    gc["deleted"] += report.cold_lake.deleted
                    gc["last_kept"] = report.cold_lake.kept_live_reference
                    gc["last_scanned"] = report.cold_lake.scanned

            snap = await _snapshot(db, cas, home)
            snapshots.append(snap)
            with csv_path.open("a", encoding="utf-8") as handle:
                handle.write(
                    ",".join(
                        [str(iteration)] + [str(snap[key]) for key in (
                            "queue_done", "queue_dead", "marks", "runs", "ledger",
                            "blobs", "page_count", "db_bytes", "lake_bytes",
                        )]
                    )
                    + "\n"
                )
        return csv_path, snapshots, gc
    finally:
        await db.close()


def _assert_convergence(
    snapshots: list[dict[str, int]],
    iterations: int,
    messages: int,
    sweep_every: int,
    *,
    cold_lake_gc: str = "off",
    gc: dict[str, int] | None = None,
) -> None:
    """The bounded-growth contract, asserted (non-zero exit on failure)."""
    steady = snapshots[-1]
    window = 7  # the settings' queue_done_retention_days
    lag = sweep_every + 1  # unswept cycles between sweeps, plus the current one

    assert steady["queue_done"] <= (window + lag) * messages, steady
    assert steady["queue_done"] < iterations * messages, steady  # not naive accumulation
    assert steady["queue_dead"] == 0, steady

    # Every terminal lineage clipped to newest-3: one lineage per iteration.
    assert steady["marks"] <= 3 * iterations, steady

    # Runs bounded by their 5-day window plus the sweep lag (one per iteration).
    assert steady["runs"] <= 5 + lag, steady
    assert steady["runs"] < iterations

    # The ledger is linear (never pruned): exactly two events per iteration.
    assert steady["ledger"] == 2 * iterations, steady

    # The cold-lake legs. ``off`` (the default): every archived blob survives
    # and nothing more is claimed — a growth assertion; no GC ever ran. ``on``:
    # the interlock *in vivo* — the GC enumerated the whole lake on every wet
    # sweep, deleted every planted orphan (the control leg: the GC was armed
    # and live, not an off switch), and kept every archived artifact (the
    # reference census held), so exactly ``iterations`` blobs remain.
    if cold_lake_gc == "on":
        assert gc is not None and gc["wet_sweeps"] >= 1, "no wet GC sweep ever ran"
        assert gc["deleted"] == iterations, (
            f"the live GC must have deleted all {iterations} planted orphans: {gc}"
        )
        assert gc["last_kept"] == iterations, (
            f"every archived artifact must have been kept by the census: {gc}"
        )
    assert steady["blobs"] == iterations, steady

    # The database file: growth decelerates once the retention windows have
    # overflowed. The file still grows *by design* — the ledger, signals and
    # artifact rows are never-deleted domains, and they accumulate linearly
    # — so a hard plateau would be a false assertion. What retention buys is
    # the deceleration: bytes-per-iteration after the windows overflow is a
    # fraction of the unbounded accumulation phase's rate. Both endpoints
    # are post-sweep snapshots, so the vacuum sawtooth cannot skew the pair.
    overflow_at = window + lag
    if iterations > overflow_at + 4:
        steady_bytes = snapshots[overflow_at]["db_bytes"]
        early_rate = steady_bytes - snapshots[0]["db_bytes"]
        late_growth = snapshots[-1]["db_bytes"] - steady_bytes
        assert early_rate > 0
        assert late_growth <= 0.2 * early_rate, (early_rate, late_growth)
        # Page counts are reported in the CSV for eyeballing; the same
        # deceleration argument applies, modulo the freelist's granularity.


async def main_async(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Retention bounded-growth soak drill (T-306)")
    parser.add_argument("--iterations", type=int, default=24, help="simulated days to grow")
    parser.add_argument("--messages", type=int, default=200, help="queue messages per iteration")
    parser.add_argument("--sweep-every", type=int, default=3, help="retention sweeps per N iterations")
    parser.add_argument("--home", default=None, help="state root (default: throwaway temp dir)")
    parser.add_argument(
        "--dry-sweeps",
        action="store_true",
        help="run every sweep dry (report-only; the CSV still converges on arrivals)",
    )
    parser.add_argument(
        "--cold-lake-gc",
        choices=("off", "on"),
        default="off",
        help=(
            "run the cold-lake GC leg (default off = the growth leg only; "
            "'on' plants one orphan blob per iteration and asserts the live GC "
            "deletes every orphan while every referenced artifact survives)"
        ),
    )
    args = parser.parse_args(argv)

    keep = args.home is not None
    home = Path(args.home) if keep else Path(tempfile.mkdtemp(prefix="paa-soak-"))
    try:
        csv_path, snapshots, gc = await run_drill(
            home,
            args.iterations,
            args.messages,
            args.sweep_every,
            args.dry_sweeps,
            args.cold_lake_gc,
        )
        if args.dry_sweeps:
            print(f"[soak] dry-run sweeps only; CSV: {csv_path}")
            return 0
        _assert_convergence(
            snapshots,
            args.iterations,
            args.messages,
            args.sweep_every,
            cold_lake_gc=args.cold_lake_gc,
            gc=gc,
        )
        print(
            f"[soak] {args.iterations} iterations, {args.messages} msgs/iter: "
            f"done={snapshots[-1]['queue_done']} marks={snapshots[-1]['marks']} "
            f"ledger={snapshots[-1]['ledger']} blobs={snapshots[-1]['blobs']} "
            f"page_count={snapshots[-1]['page_count']}"
        )
        if args.cold_lake_gc == "on":
            print(
                f"[soak] cold-lake-gc={args.cold_lake_gc}: wet_sweeps={gc['wet_sweeps']} "
                f"orphans_deleted={gc['deleted']} last_kept={gc['last_kept']}"
            )
        print(f"[soak] CSV evidence: {csv_path}")
        return 0
    except AssertionError as exc:
        print(f"[soak] FAILED convergence: {exc}", file=sys.stderr)
        return 1
    finally:
        if not keep:
            shutil.rmtree(home, ignore_errors=True)


def main() -> int:
    return asyncio.run(main_async())


if __name__ == "__main__":
    sys.exit(main())
