"""NativeAdapter: the in-process fast path and its honest limits.

The adapter's fast path trades containment for latency, and the one thing it
cannot trade away is what a thread is: a timed-out sync skill keeps running —
``asyncio.wait_for`` cancels only the awaiter — so the adapter's job is to say
so plainly (the timeout releases the caller, not the work) and to bound the
damage (the hung call occupies a worker of the adapter's own executor, never a
thread of the process-wide default pool every other ``asyncio`` offload
shares). These tests pin both halves.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from typing import Any

from paa.skills.adapters.native import NativeAdapter
from paa.skills.contracts import SkillContract, SkillInvocation


def _contract(name: str) -> SkillContract:
    return SkillContract(
        skill_name=name,
        provider="native",
        version="1.0.0",
        description=f"A native skill called {name} used to exercise the adapter.",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        risk_profile=0.2,
        invocation=SkillInvocation(kind="native_callable", target=name),
    )


class TestTimeout:
    async def test_timeout_releases_the_caller_and_reports_failure(self) -> None:
        adapter = NativeAdapter()
        release = threading.Event()

        def _slow(args: dict[str, Any]) -> dict[str, Any]:
            release.wait(2.0)  # bounded, so the test never leaks a blocked thread
            return {}

        adapter.register(_contract("slow"), _slow)
        started = time.monotonic()
        result = await adapter.invoke(_contract("slow"), {}, sandbox=None, timeout=0.05)
        elapsed = time.monotonic() - started
        release.set()

        assert result.ok is False
        assert "exceeded" in (result.error or "")
        assert elapsed < 1.0, f"caller waited {elapsed:.2f}s for a 0.05s budget"

    async def test_timed_out_work_runs_on_the_adapters_own_executor(self) -> None:
        """The hung work costs this adapter a worker, not the shared default pool.

        The work cannot be stopped (threads cannot be killed) — what the
        adapter controls is where it runs. The worker thread's name is the
        witness: a blocking skill executes on a ``paa-native-skill_*`` worker,
        never on the default executor's threads.
        """
        adapter = NativeAdapter()
        release = threading.Event()
        seen: dict[str, str] = {}

        def _hung(args: dict[str, Any]) -> dict[str, Any]:
            seen["thread"] = threading.current_thread().name
            release.wait(2.0)
            return {}

        adapter.register(_contract("hung"), _hung)
        result = await adapter.invoke(_contract("hung"), {}, sandbox=None, timeout=0.05)
        assert result.ok is False
        release.set()
        # The worker keeps running after the caller was released; give it its
        # moment, bounded, before reading what it recorded.
        for _ in range(200):
            if seen.get("thread"):
                break
            await asyncio.sleep(0.01)
        assert seen.get("thread", "").startswith("paa-native-skill"), seen

    async def test_async_skill_timeout_cancels_the_coroutine(self) -> None:
        """An async callable is genuinely cancelled — no orphan work at all."""
        adapter = NativeAdapter()
        events: list[str] = []

        async def _slow(args: dict[str, Any]) -> dict[str, Any]:
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                events.append("cancelled")
                raise
            return {}

        adapter.register(_contract("aslow"), _slow)
        result = await adapter.invoke(_contract("aslow"), {}, sandbox=None, timeout=0.05)
        assert result.ok is False
        assert "exceeded" in (result.error or "")
        assert events == ["cancelled"]


class TestExecutorSemantics:
    async def test_sync_skill_sees_the_caller_contextvars(self) -> None:
        """The dedicated executor is a drop-in for ``asyncio.to_thread``.

        ``run_in_executor`` does not propagate contextvars on its own; the
        adapter copies the caller's context explicitly, so a skill reading a
        contextvar sees the dispatching context exactly as it did on the
        ``to_thread`` path this executor replaced.
        """
        adapter = NativeAdapter()
        probe: contextvars.ContextVar[str] = contextvars.ContextVar("probe")

        def _read(args: dict[str, Any]) -> dict[str, Any]:
            return {"value": probe.get()}

        adapter.register(_contract("ctx"), _read)
        probe.set("from-caller")
        result = await adapter.invoke(_contract("ctx"), {}, sandbox=None, timeout=5.0)
        assert result.ok
        assert result.output == {"value": "from-caller"}

    async def test_concurrent_blocking_skills_all_complete(self) -> None:
        """Several blocking skills at once all run to completion."""
        adapter = NativeAdapter()
        started = threading.Barrier(4)

        def _parallel(args: dict[str, Any]) -> dict[str, Any]:
            started.wait(timeout=2.0)
            return {"n": args.get("n")}

        for index in range(4):
            adapter.register(_contract(f"parallel-{index}"), _parallel)
        results = await asyncio.gather(
            *(
                adapter.invoke(_contract(f"parallel-{index}"), {"n": index}, sandbox=None)
                for index in range(4)
            )
        )
        assert all(result.ok for result in results)
        assert sorted(result.output["n"] for result in results) == [0, 1, 2, 3]
