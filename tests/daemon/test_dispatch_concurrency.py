"""The daemon's claimed batch runs concurrently — issue #406.

``_claim_and_run`` claims up to ``claim_batch=4`` messages and used to
``await self._rt.run(cid)`` one after another: four independent
lineages — each with its own correlation id and ledger lineage —
serialised into 4x the latency of the slowest sandbox step. The fix runs
the whole batch as concurrent tasks (``asyncio.create_task`` per message,
``asyncio.gather`` for the pass), and this file pins the three properties
that concurrency must not cost:

1. **Overlap** — a batch of N claimed messages is genuinely in flight at
   once (a slow fake runtime records enter/exit timestamps; every run
   enters before the first one exits, and the pass's wall clock is well
   under the N x sleep a sequential loop would take). Reversal: reverting
   to the sequential for-loop fails both the overlap and the wall-clock
   assertion.
2. **Settlement isolation** — one failing lineage nacks *only its own*
   message and its batch-mates still ack; a payload with no
   correlation_id is still nacked into the dead-letter path (F06), not
   silently acked away by a batch-mate's failure.
3. **Substrate failure still surfaces** — an ack/nack refusal from the
   queue itself propagates to the supervisor exactly as the sequential
   loop let it, only after the whole batch has drained (no orphaned
   half-run task is left behind by the restart) — and when *several*
   settlements refuse in one batch, every refusal is logged before the
   first is raised, so a multi-failure pass is fully diagnosable.

The queue is the real SQLite one over an isolated tmp_path home, so the
ack/nack bookkeeping asserted here is the production substrate's.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
import structlog.testing

import paa.daemon as daemon_module
from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.daemon import Daemon
from paa.runtime import Runtime

pytestmark = pytest.mark.asyncio

#: One slow "sandbox step" the fake run sleeps through. Long enough that
#: four sequential runs are unmistakable (4 x 0.3 = 1.2 s) and short
#: enough that the concurrent pass stays well under the suite's budget.
_STEP_SECONDS = 0.3


class _ScriptedModel:
    """Stand-in model so ``Runtime.build`` never touches a provider."""

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        return {}


@pytest.fixture
async def runtime(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A real Runtime against an isolated tmp_path SQLite DB, no backends."""
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=_ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=False,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


async def _queue_up(rt: Runtime, payloads: list[dict[str, Any]]) -> list[str]:
    """Enqueue ``payloads`` on ORCHESTRATOR_CORE and return their message ids."""
    from paa.storage.queue.base import StreamName
    from paa.storage.queue.sqlite_backend import SqliteMessageQueue

    queue = SqliteMessageQueue(rt.db)
    rt.queue = queue
    return [
        (await queue.enqueue(StreamName.ORCHESTRATOR_CORE, payload)).id for payload in payloads
    ]


async def _status(rt: Runtime, message_id: str) -> tuple[str | None, int, str | None]:
    """One message's ``(status, attempts, visible_after)`` snapshot."""
    row = await rt.db.fetch_one(
        "SELECT status, attempts, visible_after FROM queue_messages WHERE id = ?",
        (message_id,),
    )
    assert row is not None, message_id
    return (row["status"], row["attempts"], row["visible_after"])


class TestClaimedBatchRunsConcurrently:
    """#406: the whole claimed batch is in flight at once, not queued up."""

    async def test_a_batch_of_four_runs_overlaps_and_beats_sequential_wall_clock(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        n = 4
        ids = await _queue_up(
            runtime, [{"correlation_id": str(uuid4())} for _ in range(n)]
        )
        entered: list[float] = []
        exited: list[float] = []

        async def slow_run(cid: Any) -> None:
            entered.append(time.monotonic())
            await asyncio.sleep(_STEP_SECONDS)
            exited.append(time.monotonic())

        # The daemon hands the queue payload's correlation_id straight
        # through as a JSON string (the shape the usage feeder pins); the
        # fake run only sleeps and records, so no sandbox or model is
        # ever reached.
        monkeypatch.setattr(runtime, "run", slow_run)
        daemon = Daemon(runtime)
        started = time.monotonic()
        assert await daemon._claim_and_run() == n
        wall = time.monotonic() - started

        # Every claimed message was run exactly once and acked.
        assert len(entered) == n, entered
        for message_id in ids:
            status, attempts, _ = await _status(runtime, message_id)
            assert (status, attempts) == ("done", 0), (message_id, status, attempts)

        # Overlap: all four runs entered before the first one exited —
        # a sequential loop has exactly one run in flight at a time, so
        # the third and fourth enters land strictly after the first exit.
        assert max(entered) < min(exited), (entered, exited)

        # And the wall clock beats the sequential bound by the full
        # factor: N sequential sleeps would cost n * _STEP_SECONDS, the
        # concurrent pass one sleep plus task-start overhead.
        assert wall < n * _STEP_SECONDS, (
            f"the batch took {wall:.3f}s — sequential latency "
            f"({n * _STEP_SECONDS:.3f}s for {n} runs) is back"
        )

    async def test_one_failing_lineage_nacks_only_its_own_message(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A poison lineage cannot cost its batch-mates their settlement.

        Reversal: a shared try/except around the whole batch (the shape
        gather-without-per-task-handlers would produce) nacks or drops
        every message when one fails; the per-task handler keeps the
        good messages' acks landing independently of the failure.
        """
        import paa.storage.queue.sqlite_backend as sqlite_backend
        from paa.storage.relational.database import utc_now

        fail_cid = str(uuid4())
        good = [str(uuid4()) for _ in range(2)]
        ids = await _queue_up(
            runtime,
            [{"correlation_id": fail_cid}, *[{"correlation_id": c} for c in good]],
        )
        fail_id, good_ids = ids[0], ids[1:]

        async def selective_failure(cid: Any) -> None:
            if cid == fail_cid:
                raise RuntimeError("this task always fails")

        monkeypatch.setattr(runtime, "run", selective_failure)
        # The queue substrate's clock, pinned: the F07 delay is an exact
        # offset off the nack instant, and a frozen ``utc_now`` turns
        # ``visible_after`` into a deterministic value. Against the real
        # clock the check below would have one second of wall time to run
        # in — the delay a first failure rides — which a stalled runner
        # can spend.
        frozen = utc_now()
        monkeypatch.setattr(sqlite_backend, "utc_now", lambda: frozen)

        daemon = Daemon(runtime)
        assert await daemon._claim_and_run() == 3

        # The batch-mates acked and their delivery is settled for good.
        for message_id in good_ids:
            status, attempts, _ = await _status(runtime, message_id)
            assert (status, attempts) == ("done", 0), (message_id, status)

        # The failing message alone was nacked: back to ready with its
        # attempt count bumped and the F07 deferred retry on top — for a
        # first failure (``attempts=0`` at the claim snapshot) exactly
        # ``2.0 ** 0`` seconds, never dead-lettered, never visible again
        # at once.
        status, attempts, visible_after = await _status(runtime, fail_id)
        assert status == "ready", (fail_id, status)
        assert attempts == 1, (fail_id, attempts)
        assert visible_after is not None, (fail_id, "no visible_after stored")
        deferred = datetime.fromisoformat(visible_after)
        assert deferred == frozen + timedelta(seconds=2.0**0), (
            f"visible again at {deferred.isoformat()}, not the F07 delay "
            f"({frozen.isoformat()} + 1 s) — the failed task hot-loops "
            "if its nack rode no retry delay"
        )

    async def test_a_missing_correlation_id_still_nacks_inside_a_live_batch(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """F06 survives the concurrency change: the payload-corrupt message
        is nacked while its batch-mates run and settle normally."""
        fail_cid = str(uuid4())
        good_cid = str(uuid4())
        ids = await _queue_up(
            runtime,
            [
                {},  # the corrupt payload: no correlation_id at all
                {"correlation_id": good_cid},
                {"correlation_id": fail_cid},
            ],
        )
        corrupt_id, good_id, fail_id = ids

        async def selective_failure(cid: Any) -> None:
            if cid == fail_cid:
                raise RuntimeError("this task always fails")

        monkeypatch.setattr(runtime, "run", selective_failure)

        daemon = Daemon(runtime)
        assert await daemon._claim_and_run() == 3

        status, attempts, _ = await _status(runtime, good_id)
        assert (status, attempts) == ("done", 0)
        status, attempts, _ = await _status(runtime, corrupt_id)
        assert (status, attempts) == ("ready", 1), (
            "the corrupt payload was not nacked onto its DLQ path (F06)"
        )
        status, attempts, _ = await _status(runtime, fail_id)
        assert (status, attempts) == ("ready", 1)

    async def test_a_settlement_refusal_surfaces_after_the_batch_drained(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An ack/nack refusal from the queue substrate reaches the
        supervisor (the loop-crash path the sequential loop had), only
        after every other message in the batch has settled — the restart
        orphans no half-run task, and the refused message's own claim
        lapses to be reaped and redelivered on the next pass (F01/F02).
        """
        fail_cid = str(uuid4())
        good_cid = str(uuid4())
        ids = await _queue_up(
            runtime,
            [{"correlation_id": good_cid}, {"correlation_id": fail_cid}],
        )
        good_id, fail_id = ids
        queue = runtime.queue
        assert queue is not None

        async def selective_failure(cid: Any) -> None:
            if cid == fail_cid:
                raise RuntimeError("this task always fails")

        real_nack = queue.nack

        async def refusing_nack(
            message_id: str, error: Any, *, retry_delay_seconds: float = 0.0
        ) -> Any:
            if message_id == fail_id:
                raise RuntimeError("the queue refused the nack")
            return await real_nack(message_id, error, retry_delay_seconds=retry_delay_seconds)

        monkeypatch.setattr(runtime, "run", selective_failure)
        monkeypatch.setattr(queue, "nack", refusing_nack)

        daemon = Daemon(runtime)
        with pytest.raises(RuntimeError, match="the queue refused the nack"):
            await daemon._claim_and_run()

        # The batch-mate drained first: its ack landed before the refusal
        # surfaced, so the supervisor restart costs it nothing.
        status, attempts, _ = await _status(runtime, good_id)
        assert (status, attempts) == ("done", 0)
        # And the refused message was left claimed — never acked, never
        # nacked — the exact state a crashed consumer leaves behind.
        status, _, _ = await _status(runtime, fail_id)
        assert status == "claimed", (fail_id, status)

    async def test_every_failing_settlement_is_logged_before_the_first_is_raised(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A multi-failure pass logs every settlement failure, not just the
        first (PR #461 review): a substrate that refuses one ack/nack (SQLite
        under disk pressure) usually refuses several in the same batch, and
        a loop that raises on the first outcome leaves the rest unlogged —
        the exact failure class ``daemon.batch_settlement_failed`` was
        added to surface. Reversal: `raise outcome` inside the loop logs
        only the first failing message and this test fails on the second.
        """
        fail_a_cid = str(uuid4())
        fail_b_cid = str(uuid4())
        ids = await _queue_up(
            runtime,
            [{"correlation_id": fail_a_cid}, {"correlation_id": fail_b_cid}],
        )
        fail_a_id, fail_b_id = ids
        queue = runtime.queue
        assert queue is not None

        async def always_failing(cid: Any) -> None:
            raise RuntimeError("this task always fails")

        async def refusing_nack(
            message_id: str, error: Any, *, retry_delay_seconds: float = 0.0
        ) -> Any:
            raise RuntimeError(f"the queue refused the nack of {message_id}")

        monkeypatch.setattr(runtime, "run", always_failing)
        monkeypatch.setattr(queue, "nack", refusing_nack)

        daemon = Daemon(runtime)
        # Raise-first: the outcome the supervisor sees is the *first*
        # failing settlement in message order, not the last.
        with (
            structlog.testing.capture_logs() as logs,
            pytest.raises(RuntimeError, match=f"the queue refused the nack of {fail_a_id}"),
        ):
            await daemon._claim_and_run()

        # And every failing settlement got its own log line — both
        # messages, in message order, before the raise.
        settled = [e for e in logs if e["event"] == "daemon.batch_settlement_failed"]
        assert [e["message_id"] for e in settled] == [fail_a_id, fail_b_id], (
            f"the multi-failure pass logged only {len(settled)} of its "
            "failing settlements"
        )
        # Both refused messages were left claimed — never acked, never
        # nacked — the exact state a crashed consumer leaves behind, to
        # be reaped and redelivered on the next pass (F01/F02).
        for message_id in (fail_a_id, fail_b_id):
            status, _, _ = await _status(runtime, message_id)
            assert status == "claimed", (message_id, status)

    async def test_stop_mid_batch_cancels_every_in_flight_child(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Shutdown tears off the whole in-flight batch, not only its first run.

        F05's cooperative drain waits the grace period and then cancels the
        loops; a straggler batch's gathered children inherit the dispatch
        task's cancellation. Every claimed message's run must be cancelled
        — one orphaned child would keep driving a lineage against a runtime
        the caller closes the moment ``stop()`` returns — and none may
        settle: each stays claimed, the state the next pass's reap
        redelivers (F01/F02).
        """
        n = 4
        ids = await _queue_up(runtime, [{"correlation_id": str(uuid4())} for _ in range(n)])
        entered: list[Any] = []
        cancelled: list[Any] = []

        async def hanging_run(cid: Any) -> None:
            entered.append(cid)
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.append(cid)
                raise

        monkeypatch.setattr(runtime, "run", hanging_run)
        # No grace: the batch is a straggler the moment stop() looks at it.
        monkeypatch.setattr(daemon_module, "_DRAIN_GRACE_SECONDS", 0.0)
        daemon = Daemon(runtime, ingestion_interval=60.0)
        await daemon.start()
        # Every child is in flight before the stop: the loop starts each
        # task before the next, so a bounded spin reaches all n of them.
        for _ in range(100):
            if len(entered) == n:
                break
            await asyncio.sleep(0)
        assert len(entered) == n, entered

        await daemon.stop()

        assert set(cancelled) == set(entered), (sorted(cancelled), sorted(entered))
        for message_id in ids:
            status, _, _ = await _status(runtime, message_id)
            assert status == "claimed", (message_id, status)
