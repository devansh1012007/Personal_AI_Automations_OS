"""Terminal input owns the dashboard surface while a command is pending.

These tests cover EOF, a blocked reader, daemon-reader teardown, read errors,
and the redraw contract of issue #211: on a terminal every redraw erases
exactly the previous render's rows before printing the next one (pinned —
it fails on any revert of d665f26df's clear), a non-terminal console never
receives a single control code, and command output printed below the dashboard
survives the next refresh instead of being wiped by a screen clear.
"""

from __future__ import annotations

import asyncio
import io
import threading
from itertools import pairwise
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console
from rich.control import Control

import paa.tui.runner as runner
from paa.tui.runner import run_tui
from paa.tui.theme import DEFAULT_THEME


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


class _RecordingConsole(Console):
    """A forced-terminal console that records control events in call order.

    The runner writes erases through ``Console.control`` / ``Console.clear``
    and prints through ``Console.print``; recording every control call (with
    the in-memory buffer's length at call time) gives the write order the
    final stream keeps, because rich flushes buffered control codes ahead of
    the print that follows them. ``color_system=None`` keeps every byte in
    the capture textual except the control codes under test.
    """

    def __init__(self, events: list[tuple[str, int]]) -> None:
        self._events = events
        self.buf = io.StringIO()
        super().__init__(
            file=self.buf, force_terminal=True, width=100, color_system=None
        )

    def clear(self, home: bool = True) -> None:
        self._events.append(("erase", len(self.buf.getvalue())))
        super().clear(home)

    def control(self, *controls: Control) -> None:
        self._events.append(("erase", len(self.buf.getvalue())))
        super().control(*controls)


def _scripted_reader(lines: list[str]):
    """Serve the scripted lines, then EOF (the reader contract of the suite)."""
    remaining = iter(lines)

    def reader() -> str | None:
        try:
            return next(remaining)
        except StopIteration:
            return None

    return reader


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


# ---------------------------------------------------------------------------
# The issue #211 redraw contract: erase in place, keep the output reachable.
# ---------------------------------------------------------------------------


async def test_terminal_redraws_erase_before_every_render(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every dashboard redraw on a terminal is preceded by an erase.

    This is the regression pin for d665f26df: the pre-fix loop printed each
    snapshot with no clear between reads, so ten refreshes left ten tables.
    Reverting the erase (or the original ``console.clear()``) makes the first
    render below fail its "preceded by an erase" assertion.
    """
    # rich refuses every control code on a dumb terminal (TERM=dumb), so the
    # terminal tests must name a real one — a CI shell without TERM sees the
    # same degradation the operator's dumb terminal would.
    monkeypatch.setenv("TERM", "xterm-256color")
    events: list[tuple[str, int]] = []
    console = _RecordingConsole(events)
    monkeypatch.setattr(runner, "Console", lambda: console)
    original = runner.render_dashboard

    def recording_render(snapshot: Any, theme: Any = DEFAULT_THEME) -> Any:
        events.append(("render", len(console.buf.getvalue())))
        return original(snapshot, theme)

    monkeypatch.setattr(runner, "render_dashboard", recording_render)

    await asyncio.wait_for(
        run_tui(stdin=_scripted_reader(["refresh", "refresh", "q"]), rt=_FakeRuntime()),
        timeout=30.0,
    )

    render_positions = [pos for kind, pos in events if kind == "render"]
    assert len(render_positions) == 3  # initial + one per refresh — no extra
    last_render: int | None = None
    for index, (kind, _pos) in enumerate(events):
        if kind != "render":
            continue
        lower = 0 if last_render is None else last_render + 1
        assert any(k == "erase" for k, _ in events[lower:index]), (
            "a redraw was issued without a preceding erase — the "
            "d665f26df clear (or the in-place erase) is gone"
        )
        last_render = index
    capture = console.buf.getvalue()
    # One full-screen clear in the whole session: the first frame. Every
    # later redraw erases its own rows in place instead.
    assert capture.count("\x1b[2J") == 1


async def test_band_erase_covers_exactly_the_previous_renders_rows(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each in-place erase spans exactly the rows the previous render printed.

    The erase count is driven by ``Console.render_lines``, which counts
    soft-wrapped rows. If that measurement ever drifted from what print
    actually emits (a changed Panel layout, a wrap rule), the redraw would
    leave stale rows behind or eat the rows the operator's output lives on —
    this test pins the two numbers together.
    """
    monkeypatch.setenv("TERM", "xterm-256color")
    events: list[tuple[str, int]] = []
    console = _RecordingConsole(events)
    monkeypatch.setattr(runner, "Console", lambda: console)
    original = runner.render_dashboard

    def recording_render(snapshot: Any, theme: Any = DEFAULT_THEME) -> Any:
        events.append(("render", len(console.buf.getvalue())))
        return original(snapshot, theme)

    monkeypatch.setattr(runner, "render_dashboard", recording_render)

    await asyncio.wait_for(
        run_tui(stdin=_scripted_reader(["refresh", "refresh", "q"]), rt=_FakeRuntime()),
        timeout=30.0,
    )

    capture = console.buf.getvalue()
    indices = [i for i, (kind, _pos) in enumerate(events) if kind == "render"]
    assert len(indices) == 3
    for previous, current in pairwise(indices):
        # The control calls between two render calls are the frame's erase:
        # one per row of the renderable it is about to print, plus the
        # final cursor park.
        group = sum(1 for kind, _ in events[previous + 1 : current] if kind == "erase")
        assert group > 0, "a redraw was issued without a preceding erase"
        # The bytes captured between the two render calls are exactly the
        # previous frame's print (erases carry no newline; the injected
        # reader prints no prompt and `refresh` prints no output).
        rows = capture[events[previous][1] : events[current][1]].count("\n")
        assert group == rows + 1


async def test_command_output_survives_the_next_refresh(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The help panel stays on screen across the next refresh (#211).

    The pre-fix behavior wiped it ~0.25 s after printing: the next loop
    iteration cleared the whole screen before redrawing the dashboard, so
    every command's output was replaced by a screen clear a beat later. The
    fixed redraw erases only the dashboard's own rows — the panel bytes are
    followed by line erases, never by a screen clear.
    """
    monkeypatch.setenv("TERM", "xterm-256color")
    events: list[tuple[str, int]] = []
    console = _RecordingConsole(events)
    monkeypatch.setattr(runner, "Console", lambda: console)

    await asyncio.wait_for(
        run_tui(stdin=_scripted_reader(["help", "refresh", "q"]), rt=_FakeRuntime()),
        timeout=30.0,
    )

    capture = console.buf.getvalue()
    marker = "command reference"
    assert capture.count(marker) == 1  # printed once — never re-echoed
    after = capture[capture.index(marker) :]
    assert "\x1b[2J" not in after, "a screen clear still wipes the printed output"
    assert "\x1b[2K" in after, "the next refresh erased the dashboard band, not the panel"
    assert capture.count("\x1b[2J") == 1  # first frame only


async def test_non_terminal_console_never_emits_control_codes(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A piped (non-terminal) console appends redraws and stays control-free.

    That is the load-bearing is_terminal guard: `paa tui | tee log` must
    keep a readable transcript with no cursor or erase codes in it. The
    appends themselves are the sane piped behaviour, not a defect — the
    clear exists only for the interactive screen.
    """
    buf = io.StringIO()
    console = Console(file=buf, width=100, force_terminal=False)
    monkeypatch.setattr(runner, "Console", lambda: console)
    renders: list[Any] = []
    monkeypatch.setattr(runner, "render_dashboard", _counting_renders(renders))

    await asyncio.wait_for(
        run_tui(stdin=_scripted_reader(["refresh", "refresh", "q"]), rt=_FakeRuntime()),
        timeout=30.0,
    )

    capture = buf.getvalue()
    assert len(renders) == 3
    assert capture.count("paa — command dashboard") == 3  # appended, by design
    assert "\x1b[" not in capture, "control codes leaked into a piped stream"


async def test_a_new_commands_output_retires_the_previous_output_region(
    paa_home, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second command's output replaces the first's, in place.

    The region below the prompt row is bounded by design — exactly the newest
    command's output is on screen — so the first output print of a turn
    erases the previous turn's rows before printing, leaving no stale tail
    when the new output is shorter. Without that retirement this test's
    help panel would still be on screen under the status output, half
    overwritten, and on pre-fix main the whole screen was cleared instead.
    """
    monkeypatch.setenv("TERM", "xterm-256color")
    console = _RecordingConsole([])
    monkeypatch.setattr(runner, "Console", lambda: console)

    await asyncio.wait_for(
        run_tui(
            stdin=_scripted_reader(
                ["help", "status 12345678-1234-1234-1234-123456789012", "q"]
            ),
            rt=_FakeRuntime(),
        ),
        timeout=30.0,
    )

    capture = console.buf.getvalue()
    help_at = capture.index("command reference")
    status_at = capture.index("no task projection found")
    between = capture[help_at:status_at]
    assert capture.count("command reference") == 1
    assert capture.count("no task projection found") == 1
    # Between the two outputs: the region retirement's erase-lines (and the
    # dashboard band erases of the frames in between) — but never a screen
    # clear: the help panel is replaced by line erases, not wiped by ED2.
    assert "\x1b[2K" in between
    assert "\x1b[2J" not in between
    assert capture.count("\x1b[2J") == 1
