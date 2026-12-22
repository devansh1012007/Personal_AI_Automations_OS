"""The composition root's single-flight sweep contract (fault class 6).

INV-08's concrete hazard lived here, at ``Runtime.build``: every boot ran the
sweep unconditionally, so a ``paa serve`` daemon plus any CLI command on the
same home was two concurrent sweeps — and the re-queue had no dedupe, so the
same open task was enqueued twice and driven twice. The ledger-level lease is
pinned in ``tests/ledger/test_recovery_sweep_lock.py``; these tests pin the
wiring-level statements: a boot that finds the daemon's sweep in flight
*completes* (the CLI one-shot cannot deadlock against the daemon), says so in
its boot report, and leaves the sweep to the holder.
"""

from __future__ import annotations

import structlog.testing

from paa.config import Settings
from paa.runtime import Runtime
from paa.storage.queue.sqlite_backend import SqliteDistributedLock
from paa.storage.relational.database import Database
from tests.integration.conftest import ScriptedModel

SWEEP_LOCK_KEY = "lock:sweep:boot"


def _boot_settings(home: object) -> Settings:
    settings = Settings(home=home)  # type: ignore[arg-type]
    settings.sandbox.backend = "subprocess"
    return settings


async def test_a_boot_beside_a_live_daemon_sweep_defers_visibly_and_completes(
    integration_home: object,
) -> None:
    """The CLI one-shot against a daemon mid-sweep.

    The daemon's sweep is simulated by a lease row held under a different
    holder id on the same substrate file the runtime boots against — the
    shape of a second process's in-flight sweep. The boot must (a) come
    back — there is no wait loop to hang on — (b) report that it deferred
    and to whom, and (c) still be a fully usable runtime, not a half-boot.
    """
    settings = _boot_settings(integration_home)
    holder_db = Database(settings.storage.sqlite_path)
    await holder_db.connect()
    try:
        daemon_lock = SqliteDistributedLock(holder_db)
        assert await daemon_lock.acquire(SWEEP_LOCK_KEY, "sweep:4242:daemon", 60.0)

        with structlog.testing.capture_logs() as logs:
            rt = await Runtime.build(
                settings,
                model_adapter=ScriptedModel(),
                run_recovery=True,
                enable_optional_backends=False,
            )
        try:
            report = rt._boot_report
            assert report is not None
            assert report.scanned == 0
            assert "sweep:4242:daemon" in (report.skipped_reason or "")
            assert any(
                event["event"] == "runtime.boot_sweep_deferred" for event in logs
            ), "the runtime boundary must state the deferral, not just the ledger"
        finally:
            await rt.close()

        # The daemon finishes; the next boot sweeps normally — the lease
        # is the only thing that deferred, nothing was lost or wedged.
        assert await daemon_lock.release(SWEEP_LOCK_KEY, "sweep:4242:daemon")
    finally:
        await holder_db.close()

    rt2 = await Runtime.build(
        _boot_settings(integration_home),
        model_adapter=ScriptedModel(),
        run_recovery=True,
        enable_optional_backends=False,
    )
    try:
        assert rt2._boot_report is not None
        assert rt2._boot_report.skipped_reason is None
    finally:
        await rt2.close()


async def test_a_normal_boot_runs_its_sweep_and_releases_the_lease(
    integration_home: object,
) -> None:
    """The default boot is unchanged by the lease: the sweep runs, and the
    lease row does not survive it — a wedged lease would break the
    idempotent re-sweep design rule on every subsequent boot."""
    settings = _boot_settings(integration_home)
    rt = await Runtime.build(
        settings,
        model_adapter=ScriptedModel(),
        run_recovery=True,
        enable_optional_backends=False,
    )
    try:
        assert rt._boot_report is not None
        assert rt._boot_report.skipped_reason is None
    finally:
        await rt.close()

    db = Database(settings.storage.sqlite_path)
    await db.connect()
    try:
        row = await db.fetch_one(
            "SELECT holder FROM queue_locks WHERE lock_key = ?", (SWEEP_LOCK_KEY,)
        )
        assert row is None, "a finished boot must not leave its sweep lease behind"
    finally:
        await db.close()
