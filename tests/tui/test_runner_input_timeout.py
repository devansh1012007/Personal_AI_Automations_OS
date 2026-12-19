"""WS-H11: an idle input window is not EOF.

``_read_line`` used to fold its read timeout into the EOF return value, so an
operator who thought for twenty idle seconds watched the whole dashboard exit
under them. These tests drive the real :func:`run_tui` loop with an injected
blocking reader and pin the two paths the contract names: EOF exits, an
elapsed input window continues.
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


def _counting_renders(renders: list[Any], on_second: threading.Event | None = None):
    """Wrap ``render_dashboard`` so each dashboard redraw is recorded."""
    original = runner.render_dashboard

    def counting_render(*args: Any, **kwargs: Any) -> Any:
        renders.append(args[0] if args else kwargs.get("snapshot"))
        if on_second is not None and len(renders) >= 2:
            on_second.set()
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


async def test_run_tui_keeps_running_through_idle_input_windows(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An elapsed input window redraws the dashboard; it never exits.

    The reader blocks well past the (shortened) read window before it
    delivers a real command. A runner that mistakes the timeout for EOF
    exits after the first render and never sees the command, so the
    second-render assertion fails by construction.
    """
    monkeypatch.setattr(runner, "REFRESH_SECONDS", 0.05)  # window: 0.5s
    release = threading.Event()

    def idle_reader() -> str | None:
        release.wait(timeout=10.0)
        return "q"

    renders: list[Any] = []
    monkeypatch.setattr(
        runner, "render_dashboard", _counting_renders(renders, on_second=release)
    )

    try:
        await asyncio.wait_for(
            run_tui(stdin=idle_reader, rt=_FakeRuntime()), timeout=10.0
        )
    finally:
        release.set()

    # The window elapsed at least once (redraw) and the line typed after it
    # was still processed: the loop ended by the "q", not by the timeout.
    assert len(renders) >= 2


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

    monkeypatch.setattr(runner, "REFRESH_SECONDS", 0.05)  # window: 0.5s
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
