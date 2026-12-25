"""The background daemon: boot recovery, queue drain, graceful stop."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest

from paa.config import Settings, reset_settings_cache
from paa.core.types import ComplexityModality, CorrelationId, PermissionMode
from paa.daemon import Daemon
from paa.ledger.replay import TaskPhase, TaskProjection
from paa.runtime import Runtime
from paa.storage.queue import StreamName
from tests.api.conftest import ScriptedModel

pytestmark = pytest.mark.requires_api  # shares the runtime fixture in this dir


async def _poll(
    runtime: Runtime,
    cid: CorrelationId,
    predicate: Callable[[TaskProjection], bool],
    *,
    attempts: int = 300,
    interval: float = 0.05,
) -> TaskProjection:
    """Bounded poll of a lineage's projection — this file's 200x0.02 pattern, factored.

    Returns the last projection seen, reached or not, so the caller's assert
    names the phase the task actually stopped at.
    """
    proj = await runtime.project(cid)
    for _ in range(attempts):
        if predicate(proj):
            break
        await asyncio.sleep(interval)
        proj = await runtime.project(cid)
    return proj


async def _wait_for_the_ack(runtime: Runtime, *, attempts: int = 100) -> None:
    """Wait until the dispatch loop has acked the message whose run parked.

    The projection flips to ``AWAITING_HUMAN`` *before* the daemon acks the
    message that carried the run, so a machine-speed clear racing that ack
    would be suppressed by the guarded re-queue's live-message check — a
    human timescale never sees that window. The queue's depth (zero live
    messages on this suite's fresh single-task runtimes) is the ack's own
    observable, so the wait is on state, not on a timer.
    """
    assert runtime.queue is not None
    for _ in range(attempts):
        if await runtime.queue.depth(StreamName.ORCHESTRATOR_CORE) == 0:
            return
        await asyncio.sleep(0.02)


class _RiskyStepModel(ScriptedModel):
    """The conftest model, but its one plan step trips the policy's always-gate.

    Adds ``risk_profile: 0.95`` to the scripted step so the *real* policy
    agent asks its own question — the second park a gate-clear must survive.
    """

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        out = await super().complete_structured(prompt, schema, **kw)
        if "execution_steps" in schema.get("properties", {}):
            out["execution_steps"][0]["risk_profile"] = 0.95
        return out


@pytest.fixture
async def runtime_full_risky(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Runtime]:
    """``runtime_full``'s wiring, but with the one risky plan step.

    Local to this file because the shared fixture hardcodes the conftest's
    model; the second-gate e2e below needs a plan whose step carries
    ``risk_profile: 0.95`` so the real policy agent parks the task a second
    time after the context gate is cleared.
    """
    monkeypatch.setattr(
        "paa.storage.vector.embeddings._sentence_transformers_available",
        lambda: False,
    )
    home = tmp_path / "paa_home_risky"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    settings = Settings(home=home)
    settings.policy.mode = PermissionMode.AUTO
    settings.sandbox.backend = "subprocess"
    rt = await Runtime.build(
        settings,
        model_adapter=_RiskyStepModel(),
        run_recovery=False,
        enable_optional_backends=True,
    )
    try:
        yield rt
    finally:
        await rt.close()
        reset_settings_cache()


class TestDaemon:
    async def test_start_runs_boot_recovery_then_stops_cleanly(self, runtime: Runtime) -> None:
        daemon = Daemon(runtime, dispatch_interval=0.05, ingestion_interval=0.05)
        await daemon.start()
        assert runtime._boot_report is not None  # recovery ran on start
        await daemon.stop()

    async def test_dispatch_loop_drains_a_queued_task(self, runtime_full: Runtime) -> None:
        runtime = runtime_full
        # Submit without running — it lands on the queue for the daemon.
        cid = await runtime.submit("do it")
        assert runtime.queue is not None

        daemon = Daemon(runtime, dispatch_interval=0.02, ingestion_interval=10)
        await daemon.start()
        try:
            # Poll until the daemon drives the task to a terminal phase.
            for _ in range(200):
                proj = await runtime.project(cid)
                if proj.is_terminal:
                    break
                await asyncio.sleep(0.02)
            proj = await runtime.project(cid)
            assert proj.phase is TaskPhase.COMMITTED
        finally:
            await daemon.stop()

    async def test_gate_clear_resumes_via_daemon(self, runtime_full: Runtime) -> None:
        """The issue's repro, as a test: a parked task resumes with no ``paa run``.

        Submit without running (the daemon executes it), let it park on the
        context-density gate, clear the gate — and the daemon, not a human,
        drives the lineage to a terminal phase. Before the fix the
        ``HUMAN_GATE_CLEARED`` event had no consumer: the message that
        carried the task in was acked when the run parked, the queue was the
        daemon's only intake, and the task sat at ``PLANNING`` forever.
        """
        runtime = runtime_full
        # Unfillable slots + COMPLEX modality give the real context builder's
        # density a hard 0 — the deterministic park, no model cooperation.
        cid = await runtime.submit(
            "do something risky",
            modality=ComplexityModality.COMPLEX,
            required_slots=["slot_a", "slot_b"],
        )
        assert runtime.queue is not None

        daemon = Daemon(runtime, dispatch_interval=0.02, ingestion_interval=10)
        await daemon.start()
        try:
            proj = await _poll(runtime, cid, lambda p: p.phase is TaskPhase.AWAITING_HUMAN)
            assert proj.phase is TaskPhase.AWAITING_HUMAN
            await _wait_for_the_ack(runtime)

            await runtime.orchestrator.clear_human_gate(cid, approved=True)

            proj = await _poll(runtime, cid, lambda p: p.is_terminal)
            assert proj.phase is TaskPhase.COMMITTED
        finally:
            await daemon.stop()

    async def test_a_second_gate_cycle_completes_under_the_daemon(
        self, runtime_full_risky: Runtime
    ) -> None:
        """The re-admission loop terminates instead of re-queueing forever.

        Park on the context gate, clear it, and the re-admitted run parks
        *again* — on the real policy agent's own question (the scripted step
        carries ``risk_profile: 0.95``). Clear that one too and the daemon
        drives the lineage to ``COMMITTED``: two parks, two clears, one
        terminal phase, and no human running ``paa run`` at any point.
        """
        runtime = runtime_full_risky
        cid = await runtime.submit(
            "needs two humans",
            modality=ComplexityModality.COMPLEX,
            required_slots=["slot_a", "slot_b"],
        )
        assert runtime.queue is not None

        daemon = Daemon(runtime, dispatch_interval=0.02, ingestion_interval=10)
        await daemon.start()
        try:
            proj = await _poll(runtime, cid, lambda p: p.phase is TaskPhase.AWAITING_HUMAN)
            assert proj.phase is TaskPhase.AWAITING_HUMAN
            await _wait_for_the_ack(runtime)
            await runtime.orchestrator.clear_human_gate(cid, approved=True)

            proj = await _poll(runtime, cid, lambda p: p.phase is TaskPhase.AWAITING_HUMAN)
            assert proj.phase is TaskPhase.AWAITING_HUMAN
            await _wait_for_the_ack(runtime)
            await runtime.orchestrator.clear_human_gate(cid, approved=True)

            proj = await _poll(runtime, cid, lambda p: p.is_terminal)
            assert proj.phase is TaskPhase.COMMITTED
        finally:
            await daemon.stop()

    async def test_ingestion_loop_processes_a_signal(self, runtime: Runtime) -> None:
        from paa.storage.coldlake.cas import ContentAddressedStore
        from paa.storage.coldlake.signals import SignalRepository

        cas = ContentAddressedStore(runtime.settings.storage.cold_lake_path)
        repo = SignalRepository(runtime.db, cas)
        await repo.record(
            "email", {"facts": [{"subject": "Alpha", "predicate": "status", "object": "live"}]}
        )

        daemon = Daemon(runtime, dispatch_interval=10, ingestion_interval=0.02)
        await daemon.start()
        try:
            for _ in range(200):
                n = await runtime.db.fetch_value(
                    "SELECT COUNT(*) FROM hot_serving_active_facts"
                )
                if n and n > 0:
                    break
                await asyncio.sleep(0.02)
            facts = await runtime.db.fetch_value(
                "SELECT COUNT(*) FROM hot_serving_active_facts"
            )
            assert facts >= 1
        finally:
            await daemon.stop()

    async def test_stop_is_idempotent(self, runtime: Runtime) -> None:
        daemon = Daemon(runtime)
        await daemon.start()
        await daemon.stop()
        await daemon.stop()  # must not raise

    @pytest.mark.slow
    async def test_a_crashed_loop_is_restarted(
        self, runtime: Runtime, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A loop that raises must be started again, and the others must live on.

        The daemon's promise is that one failing loop cannot silently take
        the daemon down, so the supervisor restarts the loop that crashed
        (after a one-second backoff) and leaves the remaining loops running.
        The test waits for the *second* attempt rather than sleeping a fixed
        amount, so it asserts the restart happened without depending on how
        fast the machine is.
        """
        daemon = Daemon(runtime, dispatch_interval=0.05, ingestion_interval=0.05)
        attempts = 0
        restarted = asyncio.Event()

        async def flaky_dispatch() -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("dispatch blew up")
            restarted.set()
            # Park, so the supervisor does not spin the loop hot while the
            # test asserts on it.
            await asyncio.sleep(3600)

        monkeypatch.setattr(daemon, "_dispatch_loop", flaky_dispatch)
        await daemon.start()
        try:
            await asyncio.wait_for(restarted.wait(), timeout=10)
            # The other two loops are untouched by their sibling's crash.
            # Checked before ``stop()``, which empties the task list.
            assert all(not task.done() for task in daemon._tasks)
        finally:
            await daemon.stop()

        assert attempts >= 2  # the crash was survived, not terminal
