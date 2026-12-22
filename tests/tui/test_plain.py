"""The plain surface's REPL contract: degrade, and wait out the cancel.

Two MEDIUM findings live here:

* slash-command (and setup) substrate failures used to escape ``run()`` as
  raw tracebacks, killing the whole REPL — while a *turn* hitting the same
  error renders as one line of microcopy. The degrade-never-raise rule now
  covers the slash path too.
* Ctrl+C during a stream used to return to the prompt before the service's
  shielded cancel had completed: ``turn.cancel()`` on the concurrent future
  is instantaneous and ``turn.result()`` on a cancelled future raises at
  once, so a new turn could be submitted while the old one was still
  unwinding. The cancel now waits out the loop-thread task's unwind.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from io import StringIO
from types import SimpleNamespace
from typing import Any

import pytest
from rich.console import Console

from paa.core.errors import StorageError
from paa.pipelines.base import PipelineStatus
from paa.tui.chat.journal import Journal
from paa.tui.chat.plain import PlainChat
from paa.tui.chat.render import TerminalSanitizer, sanitize


@pytest.fixture
def loop_thread() -> Any:
    """A real event loop on a daemon thread — the production shape."""
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, name="paa-chat-test", daemon=True)
    thread.start()
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()


class _FakeWiring:
    """The wiring surface PlainChat touches (no substrate behind it)."""

    def __init__(self, service: Any) -> None:
        self.service = service
        self.settings = SimpleNamespace(model="echo", cross_session_episodic=False)
        self.permission_mode = SimpleNamespace(value="ask")
        self.home = None
        self.db = None
        self.resilient = SimpleNamespace(breaker_open=False, reset=lambda: None)


def _chat(loop: Any, service: Any) -> PlainChat:
    wiring = _FakeWiring(service)
    console = Console(file=StringIO(), width=120, markup=False, force_terminal=False)
    return PlainChat(wiring, loop, journal=Journal(None), console=console)


def _feed(monkeypatch: pytest.MonkeyPatch, lines: list[str]) -> None:
    source = iter(lines)
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: next(source))


def _events(chat: PlainChat) -> list[str]:
    return [str(row.get("event")) for row in chat._journal.ring]


class _FoldingService:
    """create_session works; the /sessions ledger fold fails."""

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def list_sessions(self) -> list[Any]:
        raise StorageError("the ledger fold exploded", substrate="ledger")


class _BrokenSetupService:
    """The session create itself fails (a read-only ledger at boot)."""

    async def create_session(self) -> uuid.UUID:
        raise StorageError("the ledger is read-only", substrate="ledger")

    async def list_sessions(self) -> list[Any]:
        return []


class _ParkingService:
    """A turn that parks mid-stream and unwinds slowly on cancel."""

    def __init__(self) -> None:
        self.parked = threading.Event()
        self.unwind_done = threading.Event()

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(self, session_id: Any, text: str, on_delta: Any = None) -> Any:
        if on_delta is not None:
            await on_delta("partial reply")
        self.parked.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            # The service's own shielded CHAT_TURN_CANCELLED write: awaited
            # work on the loop thread before the task actually dies.
            await asyncio.sleep(0.25)
            self.unwind_done.set()
            raise


def test_slash_failure_degrades_and_the_repl_survives(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = _chat(loop_thread, _FoldingService())
    _feed(monkeypatch, ["/sessions", "/quit"])

    chat.run()  # must return; a raw traceback here killed the whole REPL

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    assert "storage error" in out.lower()
    assert "chat.slash_error" in _events(chat)
    # The REPL ran on after the failure: the session was created, the slash
    # was dispatched, and /quit (a later line) is what ended the run.
    assert "chat.session_created" in _events(chat)
    assert "ui.exit" in _events(chat)


def test_setup_failure_degrades_and_the_repl_still_opens(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = _chat(loop_thread, _BrokenSetupService())
    _feed(monkeypatch, ["/quit"])

    chat.run()  # must return; the setup error must not end the session

    out = chat._console.file.getvalue()  # type: ignore[attr-defined]
    assert "storage error" in out.lower()
    assert "paa chat — plain surface" in out  # the header still rendered
    assert "chat.setup_error" in _events(chat)


def test_cancel_waits_out_the_shielded_unwind(loop_thread: Any) -> None:
    """The Ctrl+C sequence (cancel, then wait) returns only after the unwind.

    ``turn.cancel()`` on the concurrent future is instantaneous and waiting
    on that cancelled future raises at once — the old code's "awaited:
    the service's shielded cancel completes" comment was false. The wait
    must ride the loop-thread task to completion instead.
    """
    service = _ParkingService()
    chat = _chat(loop_thread, service)
    chat._session_id = uuid.uuid4()

    worker = threading.Thread(target=chat._run_turn, args=("hello",), daemon=True)
    worker.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if service.parked.is_set() and chat._turn_task is not None:
            break
        time.sleep(0.01)
    assert service.parked.is_set(), "the turn never started streaming"
    assert chat._turn_task is not None
    assert chat._turn_fut is not None

    # The two statements of the KeyboardInterrupt branch, in order:
    chat._turn_fut.cancel()
    # cancel() alone does not unwind the task — the shielded write is still
    # pending (the old bug: the prompt returned here).
    assert not service.unwind_done.is_set()
    chat._wait_turn_unwound(timeout=10)
    # ... and the wait returns only once the unwind has completed.
    assert service.unwind_done.wait(timeout=0.0)

    worker.join(timeout=10)
    assert not worker.is_alive()
    # The finally reset both handles: the one-turn-at-a-time guard can fire
    # again (and does, since _turn_fut is None) — but only after the unwind.
    assert chat._turn_fut is None and chat._turn_task is None


def test_wait_turn_unwound_is_a_noop_without_a_live_turn(loop_thread: Any) -> None:
    chat = _chat(loop_thread, _ParkingService())
    chat._wait_turn_unwound()  # no task: returns at once
    assert True


def test_wait_turn_unwound_times_out_instead_of_hanging(loop_thread: Any) -> None:
    """A stuck loop must not hold the prompt forever — the wait is bounded."""
    service = _ParkingService()
    chat = _chat(loop_thread, service)
    chat._session_id = uuid.uuid4()

    worker = threading.Thread(target=chat._run_turn, args=("hello",), daemon=True)
    worker.start()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if service.parked.is_set() and chat._turn_task is not None:
            break
        time.sleep(0.01)

    started = time.monotonic()
    chat._wait_turn_unwound(timeout=0.05)
    assert time.monotonic() - started < 5.0
    # The task is still unwinding (it was never cancelled here) — the wait
    # simply gave up. Clean up: cancel the turn and let the worker finish.
    assert chat._turn_fut is not None
    chat._turn_fut.cancel()
    worker.join(timeout=10)
    assert not worker.is_alive()


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[2J",
        "\x1b[31m",
        "\x1b]0;hostile title\x07",
        "\x1bPdevice control\x1b\\",
        "\x1bM",
        "\x9b2J",
        "\x9dhostile title\x9c",
        "\x90device control\x9c",
    ],
)
def test_terminal_sanitizer_handles_every_chunk_boundary(sequence: str) -> None:
    for boundary in range(len(sequence) + 1):
        sanitizer = TerminalSanitizer()
        rendered = (
            sanitizer.feed("before " + sequence[:boundary])
            + sanitizer.feed(sequence[boundary:] + " after")
        )
        assert rendered == "before  after", (sequence, boundary, rendered)


# ---------------------------------------------------------------------------
# Issue #53: the plain surface names the echo fallback at boot, and a slow
# first delta owns its silence on the reply line instead of a bare hanging
# label.
# ---------------------------------------------------------------------------


class _StreamShapeService:
    """create_session works; send streams one delta after ``delay`` seconds."""

    def __init__(self, delay: float) -> None:
        self._delay = delay

    async def create_session(self) -> uuid.UUID:
        return uuid.uuid4()

    async def send(self, session_id: Any, text: str, on_delta: Any = None) -> Any:
        await asyncio.sleep(self._delay)
        if on_delta is not None:
            await on_delta("the late reply")
        return SimpleNamespace(
            turn_id="turn-1",
            status=PipelineStatus.COMPLETED.value,
            reply="the late reply",
            error=None,
            recalled_fact_ids=(),
            signal_ids=(),
            tokens_consumed=1,
            bundle_tokens=0,
            token_ceiling=0,
        )


def _chat_with_output(loop: Any, service: Any) -> tuple[PlainChat, StringIO]:
    """The same harness ``_chat`` builds, with the output buffer handed back."""
    wiring = _FakeWiring(service)
    buffer = StringIO()
    console = Console(file=buffer, width=120, markup=False, force_terminal=False)
    return PlainChat(wiring, loop, journal=Journal(None), console=console), buffer


def test_echo_boot_note_prints_on_the_plain_surface(
    loop_thread: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Right after the header, the plain surface says it is on the echo."""
    chat, out = _chat_with_output(loop_thread, _FoldingService())
    _feed(monkeypatch, ["/quit"])

    chat.run()

    rendered = out.getvalue()
    assert "echo model" in rendered
    assert "PAA_CHAT__MODEL" in rendered


def test_slow_first_delta_prints_the_thinking_prefix(loop_thread: Any) -> None:
    """A provider call past the threshold owns its silence on the reply line."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.4))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    reply_line = next(line for line in rendered.splitlines() if "the late reply" in line)
    assert reply_line.startswith("assistant: thinking… the late reply")


def test_instant_first_delta_stays_clean(loop_thread: Any) -> None:
    """A fast first delta never shows the wait (echo turns stay clean)."""
    chat, out = _chat_with_output(loop_thread, _StreamShapeService(delay=0.0))
    chat._session_id = uuid.uuid4()

    chat._run_turn("hello")

    rendered = out.getvalue()
    assert "thinking" not in rendered
    assert "assistant: the late reply" in rendered


def test_sanitize_removes_c1_controls_and_keeps_readable_whitespace() -> None:
    assert sanitize("alpha\r\nbeta\t\x00\x1b[2Jgamma\x9b2Jdelta") == (
        "alpha\nbeta\tgammadelta"
    )


def test_terminal_sanitizer_bounds_the_whole_stream() -> None:
    sanitizer = TerminalSanitizer()
    assert len(sanitizer.feed("a" * 60_000)) == 60_000
    assert len(sanitizer.feed("b" * 60_000)) == 40_000
    assert sanitizer.feed("overflow") == ""
