"""The DRIVE command as a non-blocking, cancellable loop-owned task (issue #119).

The pre-fix loop awaited ``rt.run(cid)`` inline inside ``_execute``: the
dashboard froze for the whole agent run — no redraw, no command served, no
cancel — the first Ctrl+C killed the dashboard instead of cancelling the run,
and GATE guarded its id with a bare ``assert``. These tests pin the fixed
contract: the drive is a task the loop owns; commands and redraws keep
happening mid-drive; ``cancel`` and the first Ctrl+C abort the run; Ctrl+C at
the prompt quits cleanly; a cancelled lineage is re-drivable.

No test sends a real signal — the SIGINT contract is driven by invoking the
registered interrupt callback directly, and the installer's own paths (loop
handler, OS-signal fallback, degrade) are pinned in isolation.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import signal
import threading
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console

import paa.tui.runner as runner
from paa.core.errors import PaaError
from paa.ledger.replay import TaskPhase
from paa.tui.dispatcher import CommandKind, CommandResult
from paa.tui.runner import run_tui

_CID = "12345678-1234-1234-1234-123456789012"


class _Settings:
    """The Settings surface ``_build_info`` reads on the loop path."""

    def __init__(self) -> None:
        self.home = "/tmp/paa-tui-drive-test"
        self.policy = SimpleNamespace(mode=SimpleNamespace(value="ask"))


class _EmptyLedger:
    """The ledger surface the runner reads when no lineage is open."""

    async def open_correlations(self) -> list[Any]:
        return []


class _DriveRuntime:
    """Runtime fake whose ``run`` blocks until released or cancelled.

    The blocking run is the exact shape that froze the pre-fix dashboard.
    Records the two facts the tests assert on: the run saw its CancelledError
    (the cancel actually reached the awaited coroutine) and whether it ever
    completed.
    """

    def __init__(self) -> None:
        self.settings = _Settings()
        self.ledger = _EmptyLedger()
        self.db = SimpleNamespace()
        self.orchestrator = SimpleNamespace()
        self.sandbox = None
        self.vector_store = None
        self.graph_store = None
        self.queue = None
        self.model_router = None
        self.agents: dict[str, Any] = {}
        self.release = asyncio.Event()
        self.run_started = threading.Event()
        self.run_done = threading.Event()
        self.saw_cancel = threading.Event()
        self.run_calls: list[Any] = []
        self.closed = False

    async def run(self, cid: Any) -> Any:
        self.run_calls.append(cid)
        self.run_started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.saw_cancel.set()
            raise
        self.run_done.set()
        return SimpleNamespace(ok=True, phase=TaskPhase.COMMITTED, error=None)

    async def close(self) -> None:
        self.closed = True


class _ScriptedReader:
    """Serves scripted lines, one per command; lines can be gated.

    The dashboard reads one line per command on a daemon thread, so "when the
    operator types the next line" is exactly a gate the test opens once the
    loop has reached the state under test (the run started, finished, was
    cancelled...).
    """

    def __init__(
        self, lines: list[str], gates: dict[int, threading.Event] | None = None
    ) -> None:
        self._lines = list(lines)
        self._gates = gates or {}
        self._index = 0

    def __call__(self) -> str | None:
        index = self._index
        self._index += 1
        gate = self._gates.get(index)
        if gate is not None:
            gate.wait(timeout=30.0)
        if index >= len(self._lines):
            return None
        return self._lines[index]


def _counting_renders(renders: list[Any]) -> Any:
    """Wrap ``render_dashboard`` so each dashboard redraw is recorded."""
    original = runner.render_dashboard

    def counting_render(*args: Any, **kwargs: Any) -> Any:
        renders.append(args[0] if args else kwargs.get("snapshot"))
        return original(*args, **kwargs)

    return counting_render


def _captured_console(monkeypatch: pytest.MonkeyPatch) -> Console:
    """Swap the runner's Console for a captured one; return it for asserts."""
    buf = io.StringIO()
    captured = Console(file=buf, width=200, force_terminal=False)
    monkeypatch.setattr("paa.tui.runner.Console", lambda: captured)
    return captured


async def _wait_output(console: Console, marker: str, budget: float = 30.0) -> None:
    """Poll the captured console until ``marker`` has been printed.

    The loop prints on its own thread, so the only cross-thread-safe way to
    observe progress is polling the (GIL-atomic) in-memory buffer.
    """

    async def _poll() -> None:
        # A bounded probe sequence rather than an unguarded while: the
        # wait_for below owns the budget, and this never spins faster
        # than the console can render a line.
        for _ in range(int(budget / 0.01)):
            if marker in console.file.getvalue():
                return
            await asyncio.sleep(0.01)

    await asyncio.wait_for(_poll(), timeout=budget)


# 1 — the exact repro of the freeze, inverted into the fixed contract.
async def test_commands_are_served_and_frames_render_while_a_drive_is_pending(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    renders: list[Any] = []
    monkeypatch.setattr(runner, "render_dashboard", _counting_renders(renders))
    console = _captured_console(monkeypatch)
    rt = _DriveRuntime()
    reader = _ScriptedReader(
        [f"drive {_CID}", f"status {_CID}", "q"],
        # The quit is typed only once the run has completed: quitting with a
        # drive in flight cancels it at teardown, and the point of this test
        # is the completed outcome echo.
        gates={2: rt.run_done},
    )
    task = asyncio.create_task(run_tui(stdin=reader, rt=rt))
    # `status` is only served because the loop is NOT parked inside rt.run —
    # the pre-fix loop never reads a second line until the fake run returns,
    # so this wait is the fail-before (it times out there).
    await _wait_output(console, "no task projection found")
    assert len(renders) >= 2  # redrew while the drive was in flight
    rt.release.set()  # let the run finish — the loop is free to observe it
    await asyncio.wait_for(task, timeout=30.0)
    out = console.file.getvalue()
    assert f"ran {_CID} -> COMMITTED" in out
    # The command was served *before* the run finished, not after it.
    assert out.index("no task projection found") < out.index(f"ran {_CID}")
    assert rt.closed is True


# 2 — the cancel key aborts the run and shows a status line.
async def test_cancel_aborts_the_in_flight_drive_and_the_loop_survives(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    rt = _DriveRuntime()
    reader = _ScriptedReader(
        [f"drive {_CID}", "cancel", "q"],
        # Cancel only once the run is actually parked inside the fake.
        gates={1: rt.run_started},
    )
    await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=30.0)
    out = console.file.getvalue()
    assert rt.saw_cancel.is_set()  # the CancelledError reached rt.run itself
    assert not rt.run_done.is_set()  # the run never completed
    assert f"cancelled {_CID}" in out  # the status line the operator sees
    assert f"ran {_CID}" not in out
    assert rt.closed is True  # the loop survived to the quit


# 2b — a cancel that loses the race to a completing drive reports the
# completion, not a cancellation that never happened (R-W2-005).
async def test_a_cancel_that_loses_the_race_reports_the_drive_outcome(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _RacingRuntime(_DriveRuntime):
        async def run(self, cid: Any) -> Any:
            self.run_calls.append(cid)
            self.run_started.set()
            # The raced shape (R-W2-005): by the time the cancel is
            # delivered, the run's outcome is already determined — a task
            # past its last await completes instead of cancelling, exactly
            # like a real drive finishing as CANCEL checks it. Suppressing
            # the delivered cancellation at the final await replays that
            # state deterministically: the task ends with its result, not
            # CancelledError.
            with contextlib.suppress(asyncio.CancelledError):
                await self.release.wait()
            self.run_done.set()
            return SimpleNamespace(ok=True, phase=TaskPhase.COMMITTED, error=None)

    console = _captured_console(monkeypatch)
    rt = _RacingRuntime()
    reader = _ScriptedReader(
        [f"drive {_CID}", "cancel", "q"],
        gates={1: rt.run_started},
    )
    await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=30.0)
    out = console.file.getvalue()
    assert f"ran {_CID} -> COMMITTED" in out  # the truth: it completed
    assert f"cancelled {_CID}" not in out  # not misreported as cancelled
    assert rt.closed is True


# 3 — one drive at a time is enforced at the UI level.
async def test_a_second_drive_while_one_runs_is_refused(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    rt = _DriveRuntime()
    reader = _ScriptedReader(
        [f"drive {_CID}", f"drive {_CID}", "q"],
        gates={1: rt.run_started},
    )
    await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=30.0)
    out = console.file.getvalue()
    assert "already driving" in out
    assert len(rt.run_calls) == 1  # the refusal stopped a second rt.run


# 4 — the first Ctrl+C mid-drive cancels the run, dashboard stays.
async def test_the_first_interrupt_cancels_the_drive_and_keeps_the_dashboard(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    interrupts: dict[str, Any] = {}

    def _capture(loop: Any, on_interrupt: Any) -> Any:
        interrupts["on_interrupt"] = on_interrupt
        return None  # the test drives the callback directly

    monkeypatch.setattr(runner, "_install_interrupt_handler", _capture)
    rt = _DriveRuntime()
    reader = _ScriptedReader([f"drive {_CID}", "q"], gates={1: rt.saw_cancel})
    task = asyncio.create_task(run_tui(stdin=reader, rt=rt))
    await _wait_output(console, f"driving {_CID}")
    # Exactly the callback add_signal_handler would run on the loop thread.
    interrupts["on_interrupt"]()
    await asyncio.wait_for(task, timeout=30.0)
    out = console.file.getvalue()
    assert rt.saw_cancel.is_set()
    assert f"cancelled {_CID}" in out
    assert rt.closed is True


# 4b — Ctrl+C at the prompt quits cleanly (no drive in flight).
async def test_an_interrupt_at_the_prompt_quits_cleanly(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    interrupts: dict[str, Any] = {}

    def _capture(loop: Any, on_interrupt: Any) -> Any:
        interrupts["on_interrupt"] = on_interrupt
        return None

    monkeypatch.setattr(runner, "_install_interrupt_handler", _capture)
    rt = _DriveRuntime()
    started = threading.Event()
    release = threading.Event()

    def idle_reader() -> str | None:
        started.set()
        release.wait(timeout=30.0)
        return "q"

    task = asyncio.create_task(run_tui(stdin=idle_reader, rt=rt))
    assert await asyncio.to_thread(started.wait, 5.0)  # the prompt owns stdin
    interrupts["on_interrupt"]()
    await asyncio.wait_for(task, timeout=30.0)  # returns: quit, never raises
    release.set()
    assert rt.closed is True
    out = console.file.getvalue()
    assert "driving" not in out


# 4c — `cancel` with nothing in flight is a friendly usage line, loop alive.
async def test_cancel_with_no_drive_in_flight_is_a_usage_line(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    rt = _DriveRuntime()
    reader = _ScriptedReader(["cancel", "q"])
    await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=30.0)
    out = console.file.getvalue()
    assert "no drive in flight" in out
    assert rt.closed is True


# 4d — an interrupt in the between-reads window (during the gather/render
# pass, when no read exists to cancel) quits at the end of that pass instead
# of parking on the next read and deferring the quit to the next typed line
# (R-W2-001: the first Ctrl+C must wake the loop, not wait for input).
async def test_an_interrupt_between_reads_quits_without_waiting_for_a_line(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    console = _captured_console(monkeypatch)
    interrupts: dict[str, Any] = {}

    def _capture(loop: Any, on_interrupt: Any) -> Any:
        interrupts["on_interrupt"] = on_interrupt
        return None

    monkeypatch.setattr(runner, "_install_interrupt_handler", _capture)
    rt = _DriveRuntime()
    reads: list[int] = []
    never = threading.Event()

    def idle_reader() -> str | None:
        reads.append(1)
        never.wait(timeout=30.0)  # no line ever arrives
        return None

    original_render = runner.render_dashboard

    def _interrupting_render(*args: Any, **kwargs: Any) -> Any:
        # SIGINT lands mid-render: between reads, with no read to cancel.
        interrupts["on_interrupt"]()
        return original_render(*args, **kwargs)

    monkeypatch.setattr(runner, "render_dashboard", _interrupting_render)
    try:
        await asyncio.wait_for(run_tui(stdin=idle_reader, rt=rt), timeout=30.0)
    finally:
        never.set()
    assert reads == []  # the loop never parked on the operator's input
    assert rt.closed is True
    assert "driving" not in console.file.getvalue()


# 5 — the bare GATE assert is a usage error now (drives direct-_execute).
async def test_gate_without_a_correlation_id_is_a_usage_error_not_an_assert() -> None:
    result = CommandResult(kind=CommandKind.GATE, args={"approved": "y"})
    output = await runner._execute(SimpleNamespace(), result, runner._DriveSlot())
    assert output is not None
    assert "gate requires a correlation id" in output.text
    assert output.style == "dashboard.error"


# 5b — the refused-drive shape survives as a task: refusal printed, loop alive.
async def test_a_refused_drive_prints_its_error_and_keeps_the_loop(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _RefusingRuntime(_DriveRuntime):
        async def run(self, cid: Any) -> Any:
            self.run_calls.append(cid)
            raise PaaError("task is not queued")

    console = _captured_console(monkeypatch)
    rt = _RefusingRuntime()
    reader = _ScriptedReader([f"drive {_CID}", "q"])
    await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=30.0)
    out = console.file.getvalue()
    assert "task is not queued" in out
    assert rt.closed is True


# 5c — a drive that finished WITH an exception is still reaped and echoed on
# the interrupt-quit path, which breaks the loop before the post-read reap
# (R-W2-004: the refusal must not be dropped just because the operator quits).
async def test_a_failed_drive_is_reaped_on_the_interrupt_quit_path(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _RefusedRuntime(_DriveRuntime):
        async def run(self, cid: Any) -> Any:
            self.run_calls.append(cid)
            self.run_done.set()  # the drive task is finished — it failed
            raise PaaError("task is not queued")

    console = _captured_console(monkeypatch)
    interrupts: dict[str, Any] = {}

    def _capture(loop: Any, on_interrupt: Any) -> Any:
        interrupts["on_interrupt"] = on_interrupt
        return None

    monkeypatch.setattr(runner, "_install_interrupt_handler", _capture)
    rt = _RefusedRuntime()
    served_drive = threading.Event()
    started = threading.Event()
    release = threading.Event()

    def reader() -> str | None:
        # First read serves the DRIVE command; the read after it is the
        # parked prompt the interrupt will land on.
        if not served_drive.is_set():
            served_drive.set()
            return f"drive {_CID}"
        started.set()
        release.wait(timeout=30.0)
        return None

    task = asyncio.create_task(run_tui(stdin=reader, rt=rt))
    await _wait_output(console, f"driving {_CID}")
    # The drive's task fails on its first step; wait until it is done, then
    # until the prompt owns stdin — that is the R-W2-004 window: the slot
    # holds a finished-with-exception drive while the read is parked.
    for _ in range(500):
        if rt.run_done.is_set():
            break
        await asyncio.sleep(0.01)
    assert rt.run_done.is_set()
    assert await asyncio.to_thread(started.wait, 5.0)
    interrupts["on_interrupt"]()
    await asyncio.wait_for(task, timeout=30.0)  # quits, never raises
    release.set()
    out = console.file.getvalue()
    assert "task is not queued" in out  # the refusal is echoed, not dropped
    assert rt.closed is True


# 6 — the interrupt installer: loop bridge, OS fallback, degrade — no signals.
async def test_the_interrupt_installer_bridges_and_degrades() -> None:
    loop = asyncio.get_running_loop()
    calls: list[str] = []

    # Unix path: a real handler on the loop, removed by the uninstaller.
    uninstall = runner._install_interrupt_handler(loop, lambda: calls.append("loop"))
    try:
        assert uninstall is not None
        assert signal.getsignal(signal.SIGINT) is not signal.default_int_handler
    finally:
        if uninstall is not None:
            uninstall()
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler

    # Fallback path: a loop without signal support (the Windows shape)
    # bridges via signal.signal + call_soon_threadsafe.
    class _NoSignalLoop:
        def add_signal_handler(self, sig: int, callback: Any) -> None:
            raise NotImplementedError

        def call_soon_threadsafe(self, callback: Any) -> None:
            calls.append("threadsafe")

    stub: Any = _NoSignalLoop()
    previous = signal.getsignal(signal.SIGINT)
    uninstall_fallback = runner._install_interrupt_handler(
        stub, lambda: calls.append("fallback")
    )
    assert uninstall_fallback is not None
    handler = signal.getsignal(signal.SIGINT)
    assert callable(handler) and handler is not previous
    handler(signal.SIGINT, None)  # the OS handler hops to the loop thread
    assert calls[-1] == "threadsafe"
    uninstall_fallback()
    assert signal.getsignal(signal.SIGINT) is previous

    # Degrade path: installation that cannot happen returns None, never raises.
    class _BrokenLoop:
        def add_signal_handler(self, sig: int, callback: Any) -> None:
            raise RuntimeError("no wakeup fd")

    broken: Any = _BrokenLoop()
    assert runner._install_interrupt_handler(broken, lambda: None) is None


# 7 — integration: a real orchestrator drive completes inside the loop, and a
# cancelled drive is re-drivable to the committed phase (the recovery contract).
async def _build_real_runtime(paa_home: Any, model: Any) -> Any:
    from paa.config import Settings
    from paa.core.types import PermissionMode
    from paa.runtime import Runtime

    settings = Settings(home=paa_home)
    settings.policy.mode = PermissionMode.AUTO
    # Subprocess sandbox keeps the run off the Docker/WSL probe path.
    settings.sandbox.backend = "subprocess"
    return await Runtime.build(settings, model_adapter=model, run_recovery=False)


class _SlowScriptedModel:
    """ScriptedModel with a per-call delay, so a cancel lands mid-run.

    The ScriptedModel in tests/integration/conftest.py is the reference
    scripted model; the delay makes the run's duration deterministic relative
    to the test's scripted input, which is the only timing this needs.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def complete_structured(
        self, prompt: str, schema: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        await asyncio.sleep(0.25)
        return await self._inner.complete_structured(prompt, schema, **kwargs)


async def test_a_real_drive_completes_inside_the_loop_and_echoes_the_phase(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.integration.conftest import ScriptedModel

    console = _captured_console(monkeypatch)
    rt = await _build_real_runtime(paa_home, ScriptedModel())
    try:
        cid = str(await rt.submit("summarise today's notes"))
        release = threading.Event()

        async def _open_when_committed() -> None:
            while True:
                projection = await rt.project(cid)
                if projection.phase is TaskPhase.COMMITTED:
                    # Grace for the COMMITTED-visible -> run-returned race:
                    # project() can report COMMITTED while rt.run is still
                    # unwinding. Releasing the gated "q" read at that exact
                    # instant can beat the runner's post-read reap echo
                    # ("ran … -> COMMITTED"), so QUIT tears the loop down and
                    # the finally block cancels the still-in-flight drive
                    # instead of echoing it. Sleep briefly so rt.run returns
                    # first and the reap echo lands.
                    await asyncio.sleep(0.25)
                    release.set()
                    return
                await asyncio.sleep(0.05)

        poller = asyncio.create_task(_open_when_committed())
        reader = _ScriptedReader([f"drive {cid}", "q"], gates={1: release})
        await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=120.0)
        await asyncio.wait_for(poller, timeout=5.0)
        out = console.file.getvalue()
        assert f"ran {cid} -> COMMITTED" in out
    finally:
        await rt.close()


async def test_a_cancelled_real_drive_is_re_drivable_to_committed(
    paa_home: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.integration.conftest import ScriptedModel

    console = _captured_console(monkeypatch)
    rt = await _build_real_runtime(paa_home, _SlowScriptedModel(ScriptedModel()))
    try:
        cid = str(await rt.submit("summarise today's notes"))
        release = threading.Event()

        async def _open_when_committed() -> None:
            while True:
                projection = await rt.project(cid)
                if projection.phase is TaskPhase.COMMITTED:
                    # Grace for the COMMITTED-visible -> run-returned race
                    # (see the sister test above): release the gated "q"
                    # read only after rt.run has had time to return, so the
                    # runner's reap echo ("ran … -> COMMITTED") lands before
                    # QUIT tears the loop down.
                    await asyncio.sleep(0.25)
                    release.set()
                    return
                await asyncio.sleep(0.05)

        poller = asyncio.create_task(_open_when_committed())
        # drive -> cancel (mid-run, the slow model guarantees it) -> re-drive.
        reader = _ScriptedReader(
            [f"drive {cid}", "cancel", f"drive {cid}", "q"],
            gates={3: release},
        )
        await asyncio.wait_for(run_tui(stdin=reader, rt=rt), timeout=120.0)
        await asyncio.wait_for(poller, timeout=5.0)
        out = console.file.getvalue()
        assert f"cancelled {cid}" in out
        assert f"ran {cid} -> COMMITTED" in out
    finally:
        await rt.close()
