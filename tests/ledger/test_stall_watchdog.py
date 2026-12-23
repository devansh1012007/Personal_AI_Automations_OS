"""The ledger-stall watchdog (H3.3) — deterministic verdicts on an injectable clock.

``HEALTHY`` — open lineages exist and the freshest was touched inside the
window; ``STALLED(n)`` — the stalest open lineage went silent past the window;
``NO_ACTIVE_RUN`` — nothing is open. The clock is injected, so every verdict
is a fact about the projection at a chosen instant, not a sleep in a test.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.ledger.watchdog import StallVerdict, StallWatchdog, WatchdogStatus


def _open_event(cid: str) -> LedgerEvent:
    return LedgerEvent.create(
        uuid.uuid5(uuid.NAMESPACE_URL, cid),
        EventType.TASK_REQUESTED,
        payload={"goal": f"watchdog seed {cid}"},
    )


class TestStallWatchdog:
    async def test_no_open_lineage_is_no_active_run_not_an_exception(
        self, ledger: LedgerStore
    ) -> None:
        dog = StallWatchdog(ledger)
        verdict = await dog.check()
        assert verdict.status is WatchdogStatus.NO_ACTIVE_RUN
        assert verdict.stalled_seconds is None
        assert verdict.render().startswith("no active run")

    async def test_a_fresh_open_lineage_is_healthy(
        self, ledger: LedgerStore
    ) -> None:
        await ledger.append(_open_event("watchdog-fresh"))
        base = datetime.now(UTC)
        dog = StallWatchdog(ledger, stale_after_s=300.0, now=lambda: base)
        verdict = await dog.check()
        assert verdict.status is WatchdogStatus.HEALTHY
        assert verdict.correlation_id is not None
        assert verdict.open_runs == 1
        assert verdict.stalled_seconds is not None and verdict.stalled_seconds < 300.0

    async def test_silence_past_the_window_is_stalled_against_the_stalest(
        self, ledger: LedgerStore
    ) -> None:
        await ledger.append(_open_event("watchdog-stale"))
        base = datetime.now(UTC)
        later = base + timedelta(seconds=600)
        dog = StallWatchdog(ledger, stale_after_s=300.0, now=lambda: later)
        verdict = await dog.check()
        assert verdict.status is WatchdogStatus.STALLED
        assert verdict.stalled_seconds is not None and verdict.stalled_seconds >= 600.0
        assert "STALLED" in verdict.render()

    async def test_the_stalest_lineage_is_named_not_the_loudest(
        self, ledger: LedgerStore
    ) -> None:
        await ledger.append(_open_event("watchdog-a"))
        # A second, fresher lineage: the verdict must still name the stale one.
        import asyncio

        await asyncio.sleep(0.02)
        await ledger.append(_open_event("watchdog-b"))
        base = datetime.now(UTC)
        dog = StallWatchdog(ledger, stale_after_s=10.0, now=lambda: base + timedelta(seconds=60))
        verdict = await dog.check()
        assert verdict.status is WatchdogStatus.STALLED
        assert verdict.correlation_id is not None
        assert str(verdict.correlation_id).endswith(
            str(uuid.uuid5(uuid.NAMESPACE_URL, "watchdog-a")).lower()[-12:]
        ) or "watchdog-a" in str(verdict.correlation_id)

    async def test_a_stale_chat_audit_lineage_does_not_create_a_stalled_task(
        self, ledger: LedgerStore
    ) -> None:
        audit_id = uuid.uuid5(uuid.NAMESPACE_URL, "watchdog-chat-audit")
        await ledger.append(
            LedgerEvent.create(
                audit_id,
                EventType.CHAT_SESSION_STARTED,
                payload={"v": 1, "session_id": str(audit_id), "scope": "personal"},
            )
        )

        verdict = await StallWatchdog(
            ledger,
            stale_after_s=0.0,
            now=lambda: datetime.now(UTC) + timedelta(days=30),
        ).check()

        assert verdict.status is WatchdogStatus.NO_ACTIVE_RUN
        assert verdict.open_runs is None

    async def test_to_json_keeps_the_absent_facts_absent(self, ledger: LedgerStore) -> None:
        dog = StallWatchdog(ledger)
        verdict = await dog.check()
        payload = verdict.to_json()
        assert payload["status"] == WatchdogStatus.NO_ACTIVE_RUN.value
        assert payload["stalled_seconds"] is None

    def test_a_negative_window_is_refused_at_construction(
        self, ledger: LedgerStore
    ) -> None:
        with pytest.raises(ValueError, match="non-negative"):
            StallWatchdog(ledger, stale_after_s=-1.0)

    def test_the_verdict_is_a_plain_datacarrier(self) -> None:
        verdict = StallVerdict(status=WatchdogStatus.HEALTHY, stalled_seconds=1.0)
        assert verdict.status is WatchdogStatus.HEALTHY
