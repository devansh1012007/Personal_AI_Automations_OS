"""Terminal input owns the dashboard surface while a command is pending.

These tests cover EOF, a blocked reader, daemon-reader teardown and read errors.
"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace
from typing import Any

import pytest

import paa.tui.runner as runner
from paa.tui.runner import run_tui


class _EmptyLedger:
    """The ledger surface the runner reads when no lineage is open."""

    async def open_correlations(self) -> list[Any]:
        return []


class _FakeRuntime:
    """The runtime surface ``run_tui`` touches when no side-effect runs."""

    def __init__(self) -> None:
        self.sandbox = None
        self.ledger = _EmptyLedger()
        self.db = SimpleNamespace()
        self.orchestrator = SimpleNamespace()
        self.vector_store = None
        self.graph_store = None
        self.queue = None
        self.model_router = None
        self.agents: dict[str, Any] = {}

    async def close(self) -> None:
        pass


def _counting_renders(renders: list[Any]):
    """Wrap ``render_dashboard`` so each dashboard redraw is recorded."""
    original = runner.render_dashboard

    def counting_render(*args: Any, **kwargs: Any) -> Any:
        renders.append(args[0] if args else kwargs.get("snapshot"))
        return original(*args, **kwargs)

    return counting_render


async def test_run_tui_exits_on_eof(paa_home, monkeypatch: pytest.MonkeyPatch) -> None:
    """EOF on the read exits the loop after exactly one dashboard render."""
    renders: list[Any] = []
    monkeypatch.setattr(
        runner, "render_dashboard", _counting_renders(renders)
    )

    def eof_reader() -> str | None:
        return None

    await asyncio.wait_for(run_tui(stdin=eof_reader, rt=_FakeRuntime()), timeout=10.0)
    assert len(renders) == 1


async def test_run_tui_does_not_redraw_while_stdin_is_active(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A blocked input read owns the terminal until a command or EOF arrives."""
    started = threading.Event()
    release = threading.Event()
    renders: list[Any] = []
    monkeypatch.setattr(runner, "render_dashboard", _counting_renders(renders))

    def idle_reader() -> str | None:
        started.set()
        release.wait(timeout=10.0)
        return "q"

    task = asyncio.create_task(run_tui(stdin=idle_reader, rt=_FakeRuntime()))
    try:
        assert await asyncio.to_thread(started.wait, 5.0)
        await asyncio.sleep(0.1)
        assert len(renders) == 1
    finally:
        release.set()
    await asyncio.wait_for(task, timeout=10.0)
    assert len(renders) == 1


async def test_gather_rows_exposes_ledger_read_errors() -> None:
    class _BrokenLedger:
        async def open_correlations(self) -> list[Any]:
            raise OSError("disk unavailable")

    errors: list[str] = []
    rows = await runner._gather_rows(SimpleNamespace(ledger=_BrokenLedger()), errors=errors)
    assert rows == []
    assert errors and "ledger read failed" in errors[0]


async def test_read_line_returns_a_real_stdin_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real-terminal branch of ``_read_line`` returns the typed line."""

    def _line(prompt: str = "") -> str:
        return "status 123"

    monkeypatch.setattr("builtins.input", _line)
    assert await runner._read_line(None, "dim") == "status 123"


async def test_read_line_maps_real_stdin_eof_to_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl-D on the real terminal is EOF: ``None``, and only EOF, means exit."""

    def _eof(prompt: str = "") -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", _eof)
    assert await runner._read_line(None, "dim") is None


async def test_a_blocked_read_runs_on_a_daemon_thread() -> None:
    """A read blocked in flight runs on a thread that can never pin exit.

    The read is cancelled mid-flight — exactly what ``run_tui``'s teardown
    does — and the await must complete promptly even though the reader
    itself is still blocked: cancelling the task cancels the chained
    future, not the thread. The worker is a daemon, so it is never one
    joined at interpreter exit; once released it terminates normally.
    """
    started = threading.Event()
    release = threading.Event()
    threads: list[threading.Thread] = []

    def blocked_reader() -> str | None:
        threads.append(threading.current_thread())
        started.set()
        release.wait(timeout=10.0)
        return "q"

    task = asyncio.create_task(runner._read_line(blocked_reader, "dim"))
    assert await asyncio.to_thread(started.wait, 5.0), "the read never started"
    assert threads[0].daemon is True

    # Cancel mid-flight, matching run_tui's ``finally: read_task.cancel()``.
    task.cancel()
    outcome = await asyncio.wait_for(
        asyncio.gather(task, return_exceptions=True), timeout=5.0
    )
    assert isinstance(outcome[0], asyncio.CancelledError)

    release.set()
    await asyncio.to_thread(threads[0].join, 5.0)
    assert not threads[0].is_alive()


async def test_run_tui_tears_down_while_a_read_is_still_blocked(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancelling ``run_tui`` mid-read tears down promptly; the reader is a daemon.

    A teardown that waited for the reader (an executor worker is joined, twice)
    would hang past the outer timeout — this fails by construction there — and
    a reader parked on an executor thread would be non-daemon, joined at exit.
    The abandoned read is on a daemon thread instead: never one joined at
    exit, dead with the process.
    """
    started = threading.Event()
    release = threading.Event()
    threads: list[threading.Thread] = []

    def blocked_reader() -> str | None:
        threads.append(threading.current_thread())
        started.set()
        release.wait(timeout=10.0)
        return "q"

    renders: list[Any] = []
    monkeypatch.setattr(runner, "render_dashboard", _counting_renders(renders))

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(
            run_tui(stdin=blocked_reader, rt=_FakeRuntime()), timeout=2.0
        )

    assert await asyncio.to_thread(started.wait, 5.0), "the read never started"
    assert threads, "the abandoned reader never surfaced"
    assert threads[0].daemon is True

    release.set()
    await asyncio.to_thread(threads[0].join, 5.0)
    assert not threads[0].is_alive()
