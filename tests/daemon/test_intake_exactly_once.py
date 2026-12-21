"""The daemon's intake surfaces, exactly-once — T-301, spec §6.3 class 5.

Two boundaries the W0-INV-08 matrix named as unpinned at the *daemon* seam
(queue exactly-once claims and the memory creator's stranded-claim recovery
are pinned in their own homes — ``tests/storage/test_queue.py`` and
``tests/memory/test_creator.py`` — but not through the loops that drive
them in production):

1. **Dispatch**: a crash between ``runtime.run(cid)`` and the ack leaves a
   lapsed claim; the next pass reclaims and re-runs the message. The
   pinned invariant: a redelivered message for a lineage whose run already
   completed is *re-run as a no-op* — the orchestrator answers the
   terminal projection without emitting a single new ledger row
   (``ChiefOrchestrator.run``'s first branch), the message is acked, and
   the effect happened exactly once. Recovery decision: **resume** (the
   redelivery completes the delivery, it never repeats the work).

2. **Ingestion**: the loop claims only ``unprocessed`` rows and the
   requeue sweep touches only ``processing`` rows, so a processed signal
   is never resurrected. The pinned invariants: a daemon restart over a
   drained backlog re-ingests *nothing* (one fact row stays one), and a
   crash-stranded claim (row stranded ``processing`` with zero facts —
   the one-transaction-per-signal guarantee) is redone exactly once by
   the restarted loop's first batch. Recovery decision: **resume** for
   the stranded claim, **refuse** (no-op) for the already-processed row.

Both legs run the real ``Daemon`` loop machinery over a real Runtime and
an isolated SQLite home; the scripted model is the same shape the API
conftest uses (a plan whose one step emits a well-formed new-file patch
the validation engine can actually check), so the dispatch leg drives a
genuine ``MUTATION_COMMITTED`` lineage rather than a hand-built one.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any, cast
from uuid import uuid4

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import PermissionMode
from paa.daemon import Daemon
from paa.runtime import Runtime

#: The sandbox command the default scripted step runs. It prints a minimal,
#: well-formed new-file patch — ``/dev/null`` source, one hunk, one insertion —
#: which the validation engine can actually check (the patcher's own
#: CREATE/DELETE/MODIFY vocabulary), so a scripted "full run" exercises the
#: same mutating-step path a real diff-producing step takes (the same shape
#: ``tests/api/conftest.py`` uses; kept local because that conftest is
#: import-guarded behind the api extra).
_SUMMARY_PATCH_COMMAND = (
    "import sys; sys.stdout.write('--- /dev/null\\n"
    "+++ b/summary.txt\\n"
    "@@ -0,0 +1 @@\\n"
    "+notes: three items\\n"
    "')"
)


class _ScriptedModel:
    """Deterministic ModelLike returning valid structured outputs."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        self.calls += 1
        props = schema.get("properties", {})
        if "execution_steps" in props:
            return {
                "execution_steps": [
                    {
                        "index": 0,
                        "action": "write the summary file",
                        "agent": "worker",
                        "mutates": True,
                        "command": ["python3", "-c", _SUMMARY_PATCH_COMMAND],
                    }
                ],
                "step_requirements": {},
            }
        if "verdict" in props:
            return {"verdict": "PASS", "findings": []}
        if "sub_requests" in props:
            return {"modality": "STANDARD", "sub_requests": [prompt], "candidate_agents": []}
        return {}


async def _build_runtime(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, *, queue: bool) -> Runtime:
    home = tmp_path / ("paa_home_queued" if queue else "paa_home")
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    if queue:
        # The dispatch leg's subject is the queue, not the encoder: pin the
        # hash fallback so the real encoder's lazy first embed cannot turn
        # the test into a model-load race on hosts that installed the extra.
        monkeypatch.setattr(
            "paa.storage.vector.embeddings._sentence_transformers_available",
            lambda: False,
        )
    reset_settings_cache()
    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=_ScriptedModel(),
        run_recovery=False,
        enable_optional_backends=queue,
    )
    return rt


@pytest.fixture
async def runtime(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A real Runtime, no optional backends — the ingestion leg's runtime."""
    rt = await _build_runtime(tmp_path, monkeypatch, queue=False)
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


@pytest.fixture
async def runtime_queued(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A real Runtime with the queue backend — the dispatch leg's runtime."""
    rt = await _build_runtime(tmp_path, monkeypatch, queue=True)
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


async def _wait_for(
    condition: Any,
    *,
    timeout_seconds: float = 30.0,
    period: float = 0.02,
) -> None:
    """Poll ``condition`` until true; bounded, so a stuck loop fails not hangs.

    The budget is generous because the loop's subject (a sandbox-driven
    dispatch or a cold-lake ingest) shares this machine with sibling test
    processes; a tight budget would time out on load, not on defects.
    """
    attempts = max(1, int(timeout_seconds / period))
    for _ in range(attempts):
        if await condition():
            return
        await asyncio.sleep(period)
    raise AssertionError("condition did not become true before timeout")


async def _seed_signal(rt: Runtime, *, signal_id: str = "") -> str:
    """Insert one cold-lake signal row with an extractable triple payload."""
    signal_id = signal_id or str(uuid4())
    now = datetime.now(UTC).isoformat()
    payload = {"facts": [{"subject": "Alpha", "predicate": "status", "object": "live"}]}
    raw = json.dumps(payload)
    await rt.db.execute(
        "INSERT INTO cold_lake_signals "
        "(id, received_at, channel, external_id, raw_payload, content_hash, "
        "blob_uri, sync_status, processed_at, error_detail) "
        "VALUES (?, ?, ?, ?, ?, ?, NULL, 'unprocessed', NULL, NULL)",
        (
            signal_id,
            now,
            "test",
            None,
            raw,
            sha256(raw.encode()).hexdigest(),
        ),
    )
    return signal_id


async def _signal_status(rt: Runtime, signal_id: str) -> str | None:
    value = await rt.db.fetch_value(
        "SELECT sync_status FROM cold_lake_signals WHERE id = ?", (signal_id,)
    )
    return cast("str | None", value)


async def _facts_for(rt: Runtime, signal_id: str) -> int:
    return (
        await rt.db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_active_facts WHERE source_signal_id = ?",
            (signal_id,),
        )
        or 0
    )


# ---------------------------------------------------------------------------
# Dispatch: a lost ack redelivers the message; the work never repeats
# ---------------------------------------------------------------------------


class TestDispatchRedeliveryIsANoop:
    """Crash between the run and its ack: exactly once, then a no-op."""

    async def test_a_redelivered_message_for_a_completed_run_emits_no_new_rows(
        self, runtime_queued: Runtime
    ) -> None:
        from paa.storage.queue.base import StreamName

        rt = runtime_queued
        assert rt.queue is not None
        # Submit without running: the durable lineage exists and the message
        # waits on ORCHESTRATOR_CORE (the orchestrator's own enqueue leg).
        cid = await rt.submit("do it")

        # The first consumer claims the message and runs the task to a
        # terminal phase — then dies before the ack (the crash window).
        claimed = await rt.queue.claim(StreamName.ORCHESTRATOR_CORE, "first-consumer")
        assert [m.payload.get("correlation_id") for m in claimed] == [str(cid)]
        await rt.run(cid)
        projection = await rt.project(cid)
        assert projection.phase.value == "COMMITTED"
        before = await rt.ledger.read_correlation(cid)
        assert len(before) >= 10  # the full happy-path trace is on disk

        # The claim lapses while the process is down (the deadline ages out).
        from datetime import timedelta

        from paa.storage.relational.database import to_iso, utc_now

        await rt.db.execute(
            "UPDATE queue_messages SET visible_after = ? WHERE id = ?",
            (to_iso(utc_now() - timedelta(seconds=3600)), claimed[0].id),
        )

        # The next daemon pass: reap -> re-claim -> re-run -> ack.
        daemon = Daemon(rt)
        assert await daemon._claim_and_run() == 1

        after = await rt.ledger.read_correlation(cid)
        assert [e.event_type for e in after] == [e.event_type for e in before]
        assert len(after) == len(before), (
            "the redelivered message re-ran a completed lineage: "
            f"{len(before)} rows became {len(after)}"
        )
        # The delivery itself is settled: acked, not nacked into retry.
        row = await rt.db.fetch_one(
            "SELECT status FROM queue_messages WHERE id = ?", (claimed[0].id,)
        )
        assert row is not None
        assert row["status"] == "done"
        # And the queue is empty for the next pass — nothing redelivers twice.
        assert await rt.queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon") == []

    async def test_two_daemons_never_double_run_one_message(self, runtime_queued: Runtime) -> None:
        """Two dispatch passes over one message run it exactly once.

        The queue's exactly-once claim is pinned in ``tests/storage``; this
        is the daemon-side composition of that guarantee: the first pass
        claims, runs the task to terminal and acks; the second pass — a
        second daemon over the same home, the two-sweep shape INV-08 class
        6 names — finds nothing claimable, and the lineage's trace is
        exactly one happy-path run.
        """
        from paa.storage.queue.base import StreamName

        rt = runtime_queued
        assert rt.queue is not None
        cid = await rt.submit("also do this")

        first = Daemon(rt)
        second = Daemon(rt)
        assert await first._claim_and_run() == 1
        # The second daemon's pass sees an empty ready set: the message was
        # acked by the first, so nothing is claimable — no double run.
        assert await second._claim_and_run() == 0

        projection = await rt.project(cid)
        assert projection.phase.value == "COMMITTED"
        rows = await rt.ledger.read_correlation(cid)
        types = [e.event_type.value for e in rows]
        assert types.count("EXECUTION_STARTED") == 1
        assert types.count("MUTATION_COMMITTED") == 1
        assert await rt.queue.claim(StreamName.ORCHESTRATOR_CORE, "daemon") == []


# ---------------------------------------------------------------------------
# Ingestion: restart over a drained backlog re-ingests nothing
# ---------------------------------------------------------------------------


class TestIngestionRestartIsANoop:
    """A processed signal is never resurrected by a restarted loop."""

    async def test_a_restarted_daemon_does_not_re_ingest_a_drained_signal(
        self, runtime: Runtime
    ) -> None:
        rt = runtime
        signal_id = await _seed_signal(rt)

        first = Daemon(rt, dispatch_interval=10.0, ingestion_interval=0.02)
        await first.start()
        try:

            async def drained() -> bool:
                return (
                    await _facts_for(rt, signal_id) == 1
                    and await _signal_status(rt, signal_id) == "processed"
                )

            await _wait_for(drained)
        finally:
            await first.stop()

        # A whole new daemon over the same database (the restart): its
        # ingestion loop runs many batches over the drained backlog.
        restarted = Daemon(rt, dispatch_interval=10.0, ingestion_interval=0.02)
        await restarted.start()
        try:
            await asyncio.sleep(0.5)  # ~25 batches at a 20 ms cadence
        finally:
            await restarted.stop()

        # One row, one effect: the fact count did not move.
        assert await _facts_for(rt, signal_id) == 1
        assert await _signal_status(rt, signal_id) == "processed"

    async def test_a_crash_stranded_claim_is_redone_exactly_once_by_the_restarted_loop(
        self, runtime: Runtime
    ) -> None:
        """Restart mid-intake: the stranded claim resumes, never repeats."""
        from datetime import timedelta

        from paa.memory.creator import MemoryCreator
        from paa.storage.relational.database import to_iso, utc_now

        rt = runtime
        signal_id = await _seed_signal(rt)

        # Crash injection: the claim commits (row -> 'processing') and the
        # process dies before the per-signal transaction runs. Zero facts
        # are on disk — the one-transaction-per-signal guarantee.
        victim = MemoryCreator(rt.db)
        claimed = await victim._claim(10)
        assert [e.id for e in claimed] == [signal_id]
        assert await _signal_status(rt, signal_id) == "processing"
        assert await _facts_for(rt, signal_id) == 0
        # The claim's lease expired while the process was down.
        await rt.db.execute(
            "UPDATE cold_lake_signals SET processed_at = ? WHERE id = ?",
            (to_iso(utc_now() - timedelta(minutes=10)), signal_id),
        )

        # The restarted daemon's loop: its first batch requeues the stranded
        # claim, re-claims it, and ingests it — once.
        daemon = Daemon(rt, dispatch_interval=10.0, ingestion_interval=0.02)
        await daemon.start()
        try:

            async def ingested() -> bool:
                return (
                    await _facts_for(rt, signal_id) == 1
                    and await _signal_status(rt, signal_id) == "processed"
                )

            await _wait_for(ingested)
        finally:
            await daemon.stop()

        assert await _facts_for(rt, signal_id) == 1
        assert await _signal_status(rt, signal_id) == "processed"
        # The redo never repeated the effect while the loop kept running.
        await asyncio.sleep(0.2)
        assert await _facts_for(rt, signal_id) == 1
