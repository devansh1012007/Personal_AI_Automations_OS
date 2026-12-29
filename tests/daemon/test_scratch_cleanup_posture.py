"""The daemon's startup states the scratch-cleanup posture (issue #412).

The undeclared-workspace fallback jails are no longer solely the platform's
to clean up: each directory is removed when its lineage's run ends (the
worker's release hook, called from the orchestrator's lineage discard) and
the worker caps what it retains with an LRU. The issue asked for the
platform-cleanup assumption to be documented at the daemon's startup — this
pins that the startup event actually says it, so the operator reading a
daemon's first log line sees who owns the lifecycle and who is only the
fallback for the one dir a crash can leak.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import structlog

from paa.daemon import Daemon

pytestmark = pytest.mark.asyncio


async def test_startup_states_the_platform_cleanup_fallback() -> None:
    """``daemon.started`` carries the posture: lineage release, LRU cap, /tmp fallback."""

    async def _noop() -> None:
        return None

    async def _idle() -> None:
        await daemon._stop.wait()

    rt: Any = SimpleNamespace(boot_recovery=_noop)
    daemon = Daemon(rt)  # type: ignore[arg-type]
    for name in (
        "_dispatch_loop",
        "_ingestion_loop",
        "_maintenance_loop",
        "_reflection_loop",
        "_allocation_loop",
        "_ambient_loop",
    ):
        setattr(daemon, name, _idle)

    with structlog.testing.capture_logs() as logs:
        await daemon.start()
    await daemon.stop()

    started = [
        entry
        for entry in logs
        if entry["event"] == "daemon.started" and entry.get("loops") == 6
    ]
    assert len(started) == 1, logs
    note = started[0]["cleanup"]
    assert "removed when their lineage's run ends" in note
    assert "LRU-capped in the worker" in note
    assert "platform /tmp cleanup is the fallback" in note
