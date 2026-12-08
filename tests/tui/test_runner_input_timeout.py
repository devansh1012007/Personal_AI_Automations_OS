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


async def _wait_until(predicate, budget: float = 5.0) -> None:
    """Bounded poll for a condition set from another thread."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def test_a_blocked_read_runs_on_a_daemon_thread() -> None:
    """The blocking read never runs on a joined-at-exit executor thread.

    The read used to be dispatched to the default executor, whose workers are
    non-daemon and are joined at interpreter shutdown — so a read still
    blocked in ``input()`` pinned process exit forever after the dashboard
    quit. The reader must therefore be a daemon thread: it can never be
    joined against a dead loop.
    """
    entered = threading.Event()
    release = threading.Event()
    seen: dict[str, threading.Thread] = {}

    def blocked_reader() -> str | None:
        seen["thread"] = threading.current_thread()
        entered.set()
        release.wait(timeout=10.0)
        return None

    read_task = asyncio.create_task(runner._read_line(blocked_reader, "dim"))
    try:
        await _wait_until(entered.is_set)
        assert seen["thread"].daemon is True
        # Cancelling the read (what run_tui's finally does) completes the
        # await promptly — the blocked thread stays behind unjoined, so it
        # must be a daemon or process exit would hang on it.
        read_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(read_task, timeout=5.0)
    finally:
        release.set()
    seen["thread"].join(timeout=5.0)
    assert not seen["thread"].is_alive()


async def test_run_tui_tears_down_while_a_read_is_still_blocked(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tearing the dashboard down with a read in flight must never hang.

    The outer cancel stands in for any shutdown (upstream KeyboardInterrupt
    handling, loop teardown) that fires while the operator is being thought
    at by ``input()``: run_tui's finally cancels the read task and closes the
    runtime, and the loop must come back — leaving the still-blocked reader
    as a daemon thread that dies with the process.
    """
    monkeypatch.setattr(runner, "REFRESH_SECONDS", 0.05)
    entered = threading.Event()
    release = threading.Event()
    seen: dict[str, threading.Thread] = {}

    def blocked_reader() -> str | None:
        seen["thread"] = threading.current_thread()
        entered.set()
        release.wait(timeout=10.0)
        return None

    renders: list[Any] = []
    monkeypatch.setattr(runner, "render_dashboard", _counting_renders(renders))

    tui_task = asyncio.create_task(run_tui(stdin=blocked_reader, rt=_FakeRuntime()))
    try:
        await _wait_until(lambda: bool(renders) and entered.is_set)
        tui_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(tui_task, timeout=5.0)
    finally:
        release.set()
    # The read was still in flight when the loop ended; it must never be a
    # thread anyone joins at exit.
    assert seen["thread"].daemon is True
    seen["thread"].join(timeout=5.0)
    assert not seen["thread"].is_alive()
