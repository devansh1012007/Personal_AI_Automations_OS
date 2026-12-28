"""One headless smoke test for the chat TUI: it mounts and it turns.

The full Pilot suite is its own task; this file pins the two properties every
other chat-TUI test leans on — the app mounts under Textual's test harness
with the offline echo model, and a submitted prompt produces one real turn
(user block, streamed assistant block, session lineage on the ledger). If
either of those breaks, every deeper interaction test would fail for the same
root cause, so one test says so cheaply.

The later sections pin the MEDIUM fixes of the P2 wave: the cold-lake scan
window (session matches, not channel rows), the screens' Escape binding
target, and the pre-setup screens' honest empty state.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dotenv import dotenv_values
from rich.cells import cell_len
from rich.text import Text
from textual.color import Color as TextualColor
from textual.strip import Strip
from textual.widgets import Footer, Static

from paa.chat.loop import ChatReply, EchoChatModel
from paa.chat.session import CHAT_CHANNEL, CHAT_EVENT_TYPES
from paa.config import CHAT_MODEL_ENV_KEY, CHAT_THEME_ENV_KEY, ChatSettings
from paa.core.errors import PolicyViolation
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import SLASH_COMMANDS, ChatApp, _context_query, _palette_actions
from paa.tui.chat.errors import (
    ECHO_NOTICE,
    NEW_DURING_SETUP_NOTE,
    SESSION_STARTING_NOTE,
    ErrorKind,
    microcopy,
)
from paa.tui.chat.render import TerminalSanitizer
from paa.tui.chat.screens import (
    ChatScreen,
    ConsoleScreen,
    LedgerScreen,
    MemoryScreen,
    PolicyScreen,
    SessionsScreen,
)
from paa.tui.chat.theme import CHAT_THEME_NAME, HC_THEME_NAME
from paa.tui.chat.widgets import ROLE_SYSTEM
from paa.tui.chat.wiring import ChatWiring
from paa.tui.theme import BUILTIN_THEME_NAMES

_TURN_TIMEOUT_SECONDS = 10.0


async def test_chat_app_mounts_and_processes_one_turn(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Mount headless, submit one prompt, see the echo reply — one turn."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        # The ChatScreen mount worker creates the session; poll for the
        # lineage it writes rather than sleeping past the loop.
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if await wiring.service.list_sessions():
                break
        session_id = app.session_id  # raises if the mount setup never ran
        await _wait_for_setup(app)

        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"hello memory")
        await pilot.press("enter")

        # One echo turn: the reply repeats the message verbatim. Wait for it
        # through the pilot's own pump rather than sleeping past the loop.
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        messages: list[tuple[str, str]] = []
        while time.monotonic() < deadline:
            await pilot.pause()
            chat_screen = app.chat_screen
            if chat_screen is not None:
                messages = chat_screen.stream.messages()
                if any(
                    role == "assistant" and text.strip() for role, text in messages
                ):
                    break

        assert ("user", "hello memory") in messages
        assert ("assistant", "hello memory") in messages

        # The turn is ledgered, not just rendered: the session lineage has
        # chat event rows (STARTED at least, PROPOSED/COMPLETED for the turn).
        events = await ledger.read_correlation(session_id)
        assert any(event.event_type in CHAT_EVENT_TYPES for event in events)

        # The stream may render its final delta before the turn task has
        # finished the rail refresh and completion notification. Do not leave
        # that detached task running when the Pilot app is torn down.
        turn_task = app._turn_task
        assert turn_task is not None
        await asyncio.wait_for(turn_task, timeout=_TURN_TIMEOUT_SECONDS)


# ---------------------------------------------------------------------------
# Cold-lake scan window (MEDIUM cross-A12 / W3-A20): the resume transcript
# and /context must be bounded by *session* matches like the facade's
# episodic read — not by a newest-N window over the shared channel, which
# other sessions' newer turns can empty out.
# ---------------------------------------------------------------------------


def _wiring(
    ledger: LedgerStore, db: Database, paa_home: Path, tmp_path: Path
) -> ChatWiring:
    return ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
    )


async def _wait_for_setup(app: ChatApp) -> ChatScreen:
    """Let the default-screen session worker finish before Pilot teardown."""
    chat = app.chat_screen
    assert chat is not None
    await asyncio.wait_for(
        chat.workers.wait_for_complete(), timeout=_TURN_TIMEOUT_SECONDS
    )
    return chat


async def _record_turn(
    signals: SignalRepository, session_id: uuid.UUID, role: str, text: str
) -> None:
    await signals.record(
        CHAT_CHANNEL,
        {"session_id": str(session_id), "role": role, "text": text},
    )


async def test_transcript_scans_outside_any_row_window(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """This session's turns are found even when other sessions are newer.

    With ``_RESUME_WINDOW`` pinned to 3, the old row-limited scan
    (``limit=_RESUME_WINDOW * 2``) cut the channel at six rows and lost the
    oldest turn of this session; the unbounded, match-bounded scan keeps it.
    """
    monkeypatch.setattr("paa.tui.chat.app._RESUME_WINDOW", 3)
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    signals = wiring.signals
    assert signals is not None
    old_session = uuid.uuid4()
    noise_session = uuid.uuid4()
    for index in range(4):
        # This session's four turns are the OLDEST rows in the channel.
        await _record_turn(signals, old_session, "user", f"old user {index}")
    for index in range(6):
        # Six newer rows from another session: with the row window at 6,
        # the old scan saw only these and lost this session entirely.
        await _record_turn(
            signals, noise_session, "user", f"other session's noise {index}"
        )

    app = ChatApp(wiring)  # never mounted: the scan needs no screen
    app._session_id = old_session

    transcript = await app._load_transcript()
    assert transcript == [("user", "old user 1"), ("user", "old user 2"), ("user", "old user 3")]

    recent = await app._recent_turns(3)
    assert [row["text"] for row in recent] == ["old user 1", "old user 2", "old user 3"]


async def test_transcript_scan_is_bounded_by_the_session_filter(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Issue #107: the transcript read touches at most the window's rows.

    The scan used to walk the whole ``chat.turn`` channel (every row of every
    session) and filter by session in Python; with the session predicate in
    storage, the read is the window it serves — 200 unrelated rows from
    other sessions must not cross the boundary.
    """
    monkeypatch.setattr("paa.tui.chat.app._RESUME_WINDOW", 3)
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    signals = wiring.signals
    assert signals is not None
    session = uuid.uuid4()
    noise = uuid.uuid4()
    for index in range(3):
        await _record_turn(signals, session, "user", f"mine {index}")
    for index in range(200):
        await _record_turn(signals, noise, "user", f"noise {index}")

    rows_read = 0
    original = db.fetch_all

    async def counting(sql: str, params: Any = ()) -> list[Any]:
        nonlocal rows_read
        out = await original(sql, params)
        if "cold_lake_signals" in sql:
            rows_read += len(out)
        return out

    monkeypatch.setattr(db, "fetch_all", counting)

    app = ChatApp(wiring)  # never mounted: the scan needs no screen
    app._session_id = session

    transcript = await app._load_transcript()
    recent = await app._recent_turns(3)

    assert transcript == [("user", "mine 0"), ("user", "mine 1"), ("user", "mine 2")]
    assert [row["text"] for row in recent] == ["mine 0", "mine 1", "mine 2"]
    assert rows_read <= 3 + 3, (
        f"transcript/context reads touched {rows_read} cold-lake rows with "
        "200 unrelated signals in the channel"
    )


# ---------------------------------------------------------------------------
# /context's query derivation (PR #210 review F-5): the reconstructed packet
# is scored by the message of the turn the ledger's last result describes —
# a turn that wrote its user signal and then failed or was cancelled leaves a
# newer user row than that turn, and pairing it with the completed turn's
# recalled facts would score the wrong question against them.
# ---------------------------------------------------------------------------


def test_context_query_follows_the_result_turn_not_the_newest_user_row() -> None:
    """The user row whose turn id matches the result's turn is the query,
    even when a later turn's user row is newer in the cold lake."""
    turns = [
        {"role": "user", "text": "which group owns Atlas?", "turn_id": "t-done"},
        {"role": "assistant", "text": "Cygnus", "turn_id": "t-done"},
        {"role": "user", "text": "what borealis project failed?", "turn_id": "t-failed"},
    ]
    assert _context_query(turns, "t-done") == "which group owns Atlas?"


def test_context_query_falls_back_to_the_newest_user_row() -> None:
    """Rows that carry no turn id (or a turn whose user row never landed) keep
    the pre-#142 approximation — the newest user row; no rows, no query."""
    turns = [
        {"role": "user", "text": "older question", "turn_id": ""},
        {"role": "assistant", "text": "older answer", "turn_id": ""},
        {"role": "user", "text": "newest question", "turn_id": ""},
    ]
    assert _context_query(turns, None) == "newest question"
    assert _context_query(turns, "t-never-landed") == "newest question"
    assert _context_query([], None) is None


# ---------------------------------------------------------------------------
# The screens' Escape binding (MEDIUM W3-A23): the binding targets
# ``app.back_to_chat``, which resolves only through an ``action_`` method.
# ---------------------------------------------------------------------------


async def test_escape_on_a_utility_screen_pops_back_to_the_chat(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await pilot.pause()
        app.action_show_memory()
        await pilot.pause()
        assert isinstance(app.screen, MemoryScreen)
        # The binding's own action — a dead target logged "has no target"
        # before the action method existed.
        assert hasattr(type(app), "action_back_to_chat")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)
        await _wait_for_setup(app)


# ---------------------------------------------------------------------------
# Pre-setup screens (MEDIUM W3-A23): Ledger / Policy are reachable while the
# mount worker is still creating the session; a session read then raised
# PaaError out of the screen and exited the app.
# ---------------------------------------------------------------------------


class _GatedService:
    """A service proxy whose create_session blocks until released."""

    def __init__(self, inner: Any, gate: asyncio.Event) -> None:
        self._inner = inner
        self._gate = gate
        #: Substrate-level create count: the /new guard test pins that no
        #: second ``create_session`` ever reaches the service.
        self.create_calls = 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def create_session(self, *args: Any, **kwargs: Any) -> uuid.UUID:
        self.create_calls += 1
        await self._gate.wait()
        return await self._inner.create_session(*args, **kwargs)


def _static_text(widget: Static) -> str:
    content = widget.content
    return content.plain if isinstance(content, Text) else str(content)


async def test_utility_screens_render_honestly_before_setup_finishes(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    gate = asyncio.Event()
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    gated = dataclasses.replace(wiring, service=_GatedService(wiring.service, gate))
    app = ChatApp(gated)
    async with app.run_test() as pilot:
        await pilot.pause()
        assert app.session_id_or_none is None  # setup is parked mid-flight

        app.action_show_ledger()
        await pilot.pause()
        assert isinstance(app.screen, LedgerScreen)
        assert "no session yet" in _static_text(app.screen.query_one("#chain-badge", Static))

        app.action_show_policy()
        await pilot.pause()
        assert isinstance(app.screen, PolicyScreen)
        assert "no session yet" in _static_text(
            app.screen.query_one("#policy-grants", Static)
        )

        gate.set()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app.session_id_or_none is not None:
                break
        assert app.session_id_or_none is not None

        # Publishing the session id happens before transcript hydration and
        # focus restoration finish. Wait for the full mount worker.
        await _wait_for_setup(app)

    # The Pilot context must leave no asyncio task attached to this test's
    # loop. Report the task and its Python stack here rather than letting
    # pytest-asyncio hang later while cancelling it in its loop finalizer.
    await asyncio.sleep(0)
    current = asyncio.current_task()
    pending = [
        task
        for task in asyncio.all_tasks()
        if task is not current and not task.done()
    ]
    details = []
    for task in pending:
        frames = task.get_stack(limit=4)
        location = " -> ".join(
            f"{frame.f_code.co_name}:{frame.f_lineno}" for frame in frames
        ) or "no Python frames"
        details.append(f"{task.get_name()}: {task.get_coro()!r}; stack: {location}")
    assert not details, "async tasks survived ChatApp.run_test():\n" + "\n".join(details)


# ---------------------------------------------------------------------------
# Issue #125: the live stream is sanitize-once and append-only. The counters
# are characters fed through TerminalSanitizer.feed (sanitize() and the
# per-turn sink share it) — measured work, not wall-clock, so a slow box
# cannot flake the complexity contract.
# ---------------------------------------------------------------------------


class _ScriptedTurnsModel:
    """Serves one scripted chunk list per reply, paced in wall-clock time.

    The pacing is the point: real sleeps put the app's flush gate on the
    0.5 s time-gate — the pre-fix O(n²) shape — where a sleep(0)-paced
    stream would ride the doubling char-gate and only show ~3n. ``park_on``
    parks that turn's reply before returning (30 s) so a test can observe
    the *live* block and then Esc it.
    """

    def __init__(
        self, turns: list[list[str]], *, pace: float, park_on: int | None = None
    ) -> None:
        self._turns = list(turns)
        self._pace = pace
        self._park_on = park_on
        self._turn_index = -1

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        self._turn_index += 1
        chunks = self._turns[self._turn_index]
        for chunk in chunks:
            await asyncio.sleep(self._pace)
            if on_delta is not None:
                await on_delta(chunk)
        if self._turn_index == self._park_on:
            await asyncio.sleep(30.0)
        text = "".join(chunks)
        return ChatReply(text=text, tokens_used=max(1, len(text) // 4))


class _DriftingModel:
    """Streams a suffix that differs from the ledger's authoritative reply."""

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        await asyncio.sleep(0.05)
        if on_delta is not None:
            await on_delta("drifted suffix " * 5)
        return ChatReply(text="the authoritative ledger reply", tokens_used=7)


def _wired(
    ledger: LedgerStore, db: Database, paa_home: Path, tmp_path: Path, model: Any
) -> ChatWiring:
    """The standard wiring with one injected model seam."""
    return ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=model,
    )


async def _turn_done(app: ChatApp, pilot: Any, turn_task: asyncio.Task[None]) -> None:
    """Pump the pilot until the turn task settles (or the deadline fails it)."""
    deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        await pilot.pause()
        if turn_task.done():
            return
    pytest.fail("turn task did not finish within the timeout")


async def test_the_live_stream_sanitizes_each_delta_once(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #125: a turn's sanitize work is O(n), not O(n x flushes).

    A 1440-char reply in 12-char deltas paced at 25 ms (the flushes mix the
    doubling char-gate with the 0.5 s time-gate — ~9 flushes for the turn);
    pre-fix, every flush re-sanitized the whole accumulated text (~4x n over
    the turn — the quadratic the issue filed), while the fix feeds each
    delta through one per-turn sanitizer and appends only clean suffixes.
    The counter is zeroed at the turn's own door (``send_turn``), so the
    setup-time echo notice is out of the accounting: what is left is the
    deltas once, the authoritative finalize once, and the one-shot
    sanitizes of the prompt and the completion note — 2n plus a fixed,
    n-independent overhead, asserted with slack.
    """
    chunk = "0123456789ab"
    n = len(chunk) * 120
    fed = {"chars": 0}
    original_feed = TerminalSanitizer.feed

    def counting_feed(sanitizer: TerminalSanitizer, delta: str) -> str:
        fed["chars"] += len(delta)
        return original_feed(sanitizer, delta)

    monkeypatch.setattr(TerminalSanitizer, "feed", counting_feed)
    model = _ScriptedTurnsModel([[chunk] * 120], pace=0.025)
    app = ChatApp(_wired(ledger, db, paa_home, tmp_path, model))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        fed["chars"] = 0  # the turn's door: setup notes are out of scope
        await app.send_turn("count the sanitize work")
        turn_task = app._turn_task
        assert turn_task is not None
        await _turn_done(app, pilot, turn_task)

        assert ("assistant", chunk * 120) in chat.stream.messages()

    assert fed["chars"] <= 2 * n + 200


async def test_the_stream_sanitizer_is_per_turn(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A turn ending mid-escape never leaks sanitizer state into the next turn.

    Turn 1's reply ends inside a CSI sequence, so the per-turn sanitizer is
    mid-state when the turn completes (and is discarded with the sink);
    turn 2 then streams the sequence's continuation ``31m`` — with leaked
    state it would be swallowed as CSI payload, with a per-turn parser it
    renders as literal text on the live block.
    """
    model = _ScriptedTurnsModel(
        [["a\x1b["], ["31m", "padding " * 11]], pace=0.05, park_on=1
    )
    app = ChatApp(_wired(ledger, db, paa_home, tmp_path, model))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("first turn ends mid escape")
        turn_task = app._turn_task
        assert turn_task is not None
        await _turn_done(app, pilot, turn_task)
        assert ("assistant", "a") in chat.stream.messages()

        await app.send_turn("second turn streams the continuation")
        turn_task = app._turn_task
        assert turn_task is not None
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if chat.stream._blocks[-1].text.startswith("31m"):
                break
        assert chat.stream._blocks[-1].text.startswith("31m")

        await pilot.press("escape")  # the parked turn: stop it
        await _turn_done(app, pilot, turn_task)


async def test_cancel_mid_escape_keeps_the_partial_text_without_leaking_state(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Esc mid-escape: the partial text stays — un-flushed deltas included.

    The stream ends inside a CSI sequence and below the flush threshold, so
    nothing has rendered yet; the cancel path must flush the clean text
    before stopping the block (the ledger attests exactly that partial
    reply, the screen shows it) — and turn 2 proves no state leaked through
    the cancellation into the continuation. The Esc waits for the delta to
    reach the sink first: the turn task starts with the recall/bundle phase,
    so a same-tick Esc would cancel before any delta ever streamed.
    """
    model = _ScriptedTurnsModel(
        [["safe text\x1b["], ["31m", "padding " * 11]], pace=0.05, park_on=0
    )
    app = ChatApp(_wired(ledger, db, paa_home, tmp_path, model))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("cancel me mid escape")
        turn_task = app._turn_task
        assert turn_task is not None
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app._stream_buf:  # the delta is sanitized in, un-flushed
                break
        assert app._stream_buf == ["safe text"]
        await pilot.press("escape")
        await _turn_done(app, pilot, turn_task)
        assert ("assistant", "safe text") in chat.stream.messages()

        await app.send_turn("the continuation after the cancel")
        turn_task = app._turn_task
        assert turn_task is not None
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if _turn_two_assistant(chat).text.startswith("31m"):
                break
        assert _turn_two_assistant(chat).text.startswith("31m")

        await pilot.press("escape")
        await _turn_done(app, pilot, turn_task)


def _turn_two_assistant(chat: ChatScreen) -> Any:
    """Turn 2's assistant block — robust to system notes appended after it."""
    return [b for b in chat.stream._blocks if b.role == "assistant"][-1]


async def test_finalize_streaming_replaces_the_streamed_text_with_the_ledger_reply(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The ledger's reply is authoritative: incremental drift corrects once.

    Regression guard for the append-only path (passes pre-fix as well):
    whatever the suffixes accumulated, ``finalize_streaming(result.reply)``
    is the single writer of the final text — the property the incremental
    path leans on.
    """
    app = ChatApp(_wired(ledger, db, paa_home, tmp_path, _DriftingModel()))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("show me authority")
        turn_task = app._turn_task
        assert turn_task is not None
        await _turn_done(app, pilot, turn_task)

        messages = chat.stream.messages()
        assert ("assistant", "the authoritative ledger reply") in messages
        assert not any("drifted" in text for _, text in messages)


async def test_enter_before_setup_refuses_visibly_and_keeps_the_text(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Issue #120: Enter during the setup window says why it went nowhere.

    The prompt keeping the text was already correct (``_submit`` clears it
    only on acceptance); the missing half was the explanation — the pressed
    key looked dead. One dim system line, one journal row, no turn state. Once
    setup lands, a second Enter submits the kept text as a real turn.
    """
    # The debounced crash-safety draft is orthogonal to this contract, and its
    # restore-at-setup-completion can clobber a prompt typed mid-setup on a
    # slow host (a separate wart, out of scope here); neutralise it so the
    # refusal behaviour under test is measured, not the draft race.
    gate = asyncio.Event()
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    gated = dataclasses.replace(wiring, service=_GatedService(wiring.service, gate))
    app = ChatApp(gated)
    monkeypatch.setattr(app, "note_draft", lambda _text: None)
    async with app.run_test() as pilot:
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert app.session_id_or_none is None  # setup parked mid-flight

        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"hello pre setup")
        await pilot.press("enter")

        # The refusal is visible: exactly the one system note, journaled —
        # and no turn was ever submitted (no user block either).
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        notes: list[str] = []
        while time.monotonic() < deadline:
            await pilot.pause()
            notes = [text for role, text in chat.stream.messages() if role == "system"]
            if SESSION_STARTING_NOTE in notes:
                break
        assert SESSION_STARTING_NOTE in notes
        assert notes == [SESSION_STARTING_NOTE]
        assert not any(role == "user" for role, _ in chat.stream.messages())
        assert any(
            row.get("event") == "chat.turn_refused" and row.get("reason") == "no-session"
            for row in app.journal.ring
        )
        assert not any(row.get("event") == "chat.turn_submitted" for row in app.journal.ring)
        # The prompt kept the text: a refusal destroys nothing.
        assert chat.prompt.value == "hello pre setup"

        # Setup lands; a second Enter submits the kept text as a real turn.
        gate.set()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app.session_id_or_none is not None:
                break
        assert app.session_id_or_none is not None
        await _wait_for_setup(app)

        await pilot.press("enter")
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        messages: list[tuple[str, str]] = []
        while time.monotonic() < deadline:
            await pilot.pause()
            messages = chat.stream.messages()
            if any(role == "assistant" and text.strip() for role, text in messages):
                break
        assert ("user", "hello pre setup") in messages
        assert ("assistant", "hello pre setup") in messages

        turn_task = app._turn_task
        assert turn_task is not None
        await asyncio.wait_for(turn_task, timeout=_TURN_TIMEOUT_SECONDS)

    # The Pilot context must leave no asyncio task attached to this test's
    # loop (same contract as the pre-setup screens test above).
    await asyncio.sleep(0)
    current = asyncio.current_task()
    pending = [
        task
        for task in asyncio.all_tasks()
        if task is not current and not task.done()
    ]
    assert not pending, [task.get_coro() for task in pending]


async def test_new_during_the_setup_window_is_refused_without_a_second_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Review R-W2-001 on issue #120: /new during setup must not double-create.

    The pre-guard /new ran its own ``create_session`` while the mount worker's
    was still in flight — two lineages on the ledger, one orphaned, and the
    announced session could differ from the attached one (reproduced on HEAD
    by this suite's probe: 2 create calls, 2 ``chat.session_created`` rows).
    The guard refuses the premature /new with one note and one journal row;
    exactly one session exists once setup lands, and /new works right after.
    """
    gate = asyncio.Event()
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    gated = _GatedService(wiring.service, gate)
    wiring = dataclasses.replace(wiring, service=gated)
    app = ChatApp(wiring)
    monkeypatch.setattr(app, "note_draft", lambda _text: None)
    async with app.run_test() as pilot:
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert app.session_id_or_none is None  # setup parked mid-flight

        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"/new")
        await pilot.press("enter")

        # The refusal is visible and journaled; no lineage was started.
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        notes: list[str] = []
        while time.monotonic() < deadline:
            await pilot.pause()
            notes = [text for role, text in chat.stream.messages() if role == "system"]
            if NEW_DURING_SETUP_NOTE in notes:
                break
        assert NEW_DURING_SETUP_NOTE in notes
        assert not any("started" in note for note in notes)
        assert any(
            row.get("event") == "chat.session_refused"
            and row.get("reason") == "setup-in-flight"
            for row in app.journal.ring
        )

        # Setup lands: exactly one create reached the substrate, one row,
        # and the attached session is that row's session — no orphan.
        gate.set()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app.session_id_or_none is not None:
                break
        await _wait_for_setup(app)
        assert gated.create_calls == 1
        created = [
            row.get("session_id")
            for row in app.journal.ring
            if row.get("event") == "chat.session_created"
        ]
        assert created == [str(app.session_id_or_none)]

        # The door reopens once setup has landed: /new now starts one. Poll
        # on the *attached session changing*, not the substrate create
        # count: the counter increments before the inner create finishes,
        # so polling it alone can observe the old session still attached.
        setup_sid = app.session_id_or_none
        await pilot.press(*"/new")
        await pilot.press("enter")
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if gated.create_calls == 2 and app.session_id_or_none not in (
                None,
                setup_sid,
            ):
                break
        assert gated.create_calls == 2
        assert app.session_id_or_none is not None
        assert app.session_id_or_none != setup_sid
        notes = [text for role, text in chat.stream.messages() if role == "system"]
        assert any(
            note.startswith(f"session {str(app.session_id_or_none)[:8]} started")
            for note in notes
        )

    # The Pilot context must leave no asyncio task attached to this test's
    # loop (same contract as the tests above).
    await asyncio.sleep(0)
    current = asyncio.current_task()
    pending = [
        task
        for task in asyncio.all_tasks()
        if task is not current and not task.done()
    ]
    assert not pending, [task.get_coro() for task in pending]


def _stale_draft(paa_home: Path, text: str) -> None:
    """A crash-safety draft on disk from a session-less previous run."""
    draft_path = paa_home / "ui" / "chat-draft.json"
    draft_path.parent.mkdir(parents=True, exist_ok=True)
    draft_path.write_text(
        json.dumps({"session_id": None, "draft": text}), encoding="utf-8"
    )


async def test_a_stale_draft_does_not_clobber_text_typed_during_the_setup_window(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Review R-W2-002: "your text is kept" holds against the draft restore.

    The setup note promises the mid-setup text survives; the restore at setup
    completion used to overwrite it with a stale on-disk draft whenever the
    250 ms debounce had not fired (reproduced on HEAD by this suite's probe:
    the typed text became "stale from last run"). The restore now fills only
    an empty prompt.
    """
    gate = asyncio.Event()
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    gated = dataclasses.replace(wiring, service=_GatedService(wiring.service, gate))
    app = ChatApp(gated)
    # Freeze the debounce at "not yet fired" — the deterministic worst case
    # where the on-disk draft predates the typed text at restore time.
    monkeypatch.setattr(app, "note_draft", lambda _text: None)
    _stale_draft(paa_home, "stale from last run")
    async with app.run_test() as pilot:
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert app.session_id_or_none is None

        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"typed during setup")

        gate.set()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app.session_id_or_none is not None:
                break
        await _wait_for_setup(app)
        assert chat.prompt.value == "typed during setup"


async def test_a_stale_draft_still_restores_into_an_empty_prompt(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """The R-W2-002 guard must not kill the restore it guards.

    Crash-safety draft restore is the feature's purpose: an untouched prompt
    at setup completion still takes the persisted draft back.
    """
    gate = asyncio.Event()
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    gated = dataclasses.replace(wiring, service=_GatedService(wiring.service, gate))
    app = ChatApp(gated)
    monkeypatch.setattr(app, "note_draft", lambda _text: None)
    _stale_draft(paa_home, "half-finished thought")
    async with app.run_test() as pilot:
        await pilot.pause()
        gate.set()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app.session_id_or_none is not None:
                break
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert chat.prompt.value == "half-finished thought"


async def test_memory_rail_hides_on_narrow_terminal(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)):
        chat = app.chat_screen
        assert chat is not None
        assert chat.rail.styles.display == "none"
        await _wait_for_setup(app)


async def test_memory_rail_returns_on_wide_terminal(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(140, 40)):
        chat = app.chat_screen
        assert chat is not None
        assert chat.rail.styles.display == "block"
        assert chat.rail.styles.width.value == 36
        await _wait_for_setup(app)


async def test_stop_turn_awaits_active_turn_cancellation(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test():
        await _wait_for_setup(app)
        started = asyncio.Event()

        async def parked_turn() -> None:
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(parked_turn())
        app._turn_task = task
        await started.wait()
        await app._stop_turn()
        assert task.done()
        assert task.cancelled()


async def test_unmount_cancels_and_awaits_an_active_turn(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """App teardown must drain its detached turn, not leave it to the loop."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        started = asyncio.Event()

        async def parked_turn() -> None:
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(parked_turn())
        app._turn_task = task
        await started.wait()

    assert task.done()
    assert task.cancelled()


# ---------------------------------------------------------------------------
# /model attribution and persistence (issue #56): the TUI's /model names the
# source that chose the model, the header carries the same attribution, and
# /model save writes the CWD .env only when the operator opted in.
# ---------------------------------------------------------------------------


def _system_messages(chat: ChatScreen) -> list[str]:
    return [text for role, text in chat.stream.messages() if role == "system"]


async def test_bare_model_shows_the_source_attribution(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    wiring = dataclasses.replace(_wiring(ledger, db, paa_home, tmp_path), model_source="chat-env")
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/model")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "model: echo" in note and "(from PAA_CHAT__MODEL)" in note
            for note in notes
        )
        await _wait_for_setup(app)


async def test_header_shows_the_model_with_its_source(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    wiring = dataclasses.replace(_wiring(ledger, db, paa_home, tmp_path), model_source="cli-flag")
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        header = _static_text(chat.header)
        assert "model:echo" in header
        assert "(from --model)" in header
        await _wait_for_setup(app)


async def test_header_omits_the_parenthetical_without_a_source(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """An untracked wiring invents no attribution (the /model rule)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        header = _static_text(chat.header)
        assert "model:echo" in header
        assert "(from" not in header
        await _wait_for_setup(app)


async def test_model_save_with_opt_in_persists_the_choice(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """/model save writes PAA_CHAT__MODEL to the CWD .env and confirms.

    The write goes through :func:`paa.config.set_env_key`; the confirmation
    names the exact file, and the journal records the save.
    """
    monkeypatch.chdir(tmp_path)
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    settings = wiring.settings.model_copy(
        update={"save_model_choice": True, "model": "ollama"}
    )
    app = ChatApp(dataclasses.replace(wiring, settings=settings))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/model save")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "saved model ollama" in note and f"{CHAT_MODEL_ENV_KEY}" in note
            for note in notes
        )
        assert any(
            event.get("event") == "ui.model_saved"
            for event in app.journal.ring
        )
        await _wait_for_setup(app)

    env = tmp_path / ".env"
    assert env.is_file(), "the opt-in save must write the CWD .env"
    assert dotenv_values(env)[CHAT_MODEL_ENV_KEY] == "ollama"


async def test_model_save_without_opt_in_writes_nothing(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Default off: the door refuses by name and touches no file."""
    monkeypatch.chdir(tmp_path)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/model save")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any("opt-in" in note and "Nothing was written." in note for note in notes)
        assert not any(event.get("event") == "ui.model_saved" for event in app.journal.ring)
        await _wait_for_setup(app)

    assert not (tmp_path / ".env").exists()


# ---------------------------------------------------------------------------
# Issue #53: the echo fallback announces itself, and the empty live block
# names what it is waiting for instead of looking hung.
# ---------------------------------------------------------------------------


class _ParkedModel:
    """A model seam fake whose reply parks before the first delta."""

    def __init__(self, delay: float) -> None:
        self._delay = delay

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        await asyncio.sleep(self._delay)
        text = "the parked reply arrived"
        await on_delta(text)
        return ChatReply(text=text, tokens_used=7)


class _FirstDeltaThenParkModel:
    """Streams one flush-sized delta fast, then parks before completing."""

    def __init__(self, park: float) -> None:
        self._park = park

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        await asyncio.sleep(0.05)
        head = "first delta lands " * 6
        await on_delta(head)  # >64 chars: the app's sink flushes it at once
        await asyncio.sleep(self._park)
        return ChatReply(text=head, tokens_used=7)


async def test_echo_boot_announces_itself(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A fresh boot on the declared default says it is running the echo."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert ("system", ECHO_NOTICE) in chat.stream.messages()


async def test_no_echo_announcement_on_a_non_echo_model(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The guard is the wiring's chat settings model, not the model seam.

    The seam here still resolves to a fake (no registry row is built from
    the settings), which is exactly the point: the notice rides the
    declared model name, so a real-model wiring stays silent even when the
    seam object itself would answer.
    """
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(model="ollama/qwen3:8b"),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
    )
    app = ChatApp(wiring)
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert all(ECHO_NOTICE not in text for _, text in chat.stream.messages())


async def test_pending_indicator_appears_and_the_first_delta_clears_it(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """While the model has not answered, the empty block says what it waits for."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=_FirstDeltaThenParkModel(park=0.5),
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("hello pending")
        assert chat.stream.is_awaiting_first_delta

        # The user-visible form: the live block's one rendered line names
        # the wait instead of showing a bare caret on empty text.
        block = chat.stream._blocks[-1]
        strips = chat.stream._render_plain(block, chat.stream._content_width())
        assert "waiting for the model" in strips[0].text

        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if not chat.stream.is_awaiting_first_delta:
                break
        assert not chat.stream.is_awaiting_first_delta

        turn_task = app._turn_task
        assert turn_task is not None
        await asyncio.wait_for(turn_task, timeout=_TURN_TIMEOUT_SECONDS)
        assert ("assistant", "first delta lands " * 6) in chat.stream.messages()


async def test_escape_clears_the_pending_indicator(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Esc during the wait stops the turn; the block stops claiming a wait."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=_ParkedModel(delay=30.0),
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("hello cancel")
        assert chat.stream.is_awaiting_first_delta

        await pilot.press("escape")
        turn_task = app._turn_task
        assert turn_task is not None
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if turn_task.done():
                break
        assert turn_task.done()
        assert not chat.stream.is_awaiting_first_delta
        assert any(
            "stopped" in text
            for role, text in chat.stream.messages()
            if role == "system"
        )


# ---------------------------------------------------------------------------
# Issue #57: the status row. The loop fires each phase from the code point
# its ledger row lands on; the row above the composer names the phase live
# and empties at every terminal exit. Both tests pin the static path: they
# set animation_level == "none" (the a11y setting), so the rendered form is
# the deterministic "… label" — the animated braille path is pinned by
# tests/tui/test_widgets.py's spinner tests, which watch the frames directly.
# ---------------------------------------------------------------------------


async def test_the_status_row_names_the_live_phase_and_clears_on_completion(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """During the model call the row says what the turn is doing."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=_ParkedModel(delay=0.3),
    )
    app = ChatApp(wiring)
    app.animation_level = "none"
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("hello status")
        line = chat.status_line
        # The parked model parks inside facade.think, so by the time the
        # first delta could land the row names the phase the turn sits in;
        # retrieving and consulting context fire first, within milliseconds.
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if line.render().plain == "… thinking":
                break
        assert line.render().plain == "… thinking"

        turn_task = app._turn_task
        assert turn_task is not None
        await asyncio.wait_for(turn_task, timeout=_TURN_TIMEOUT_SECONDS)
        assert line.render().plain == ""
        assert line.auto_refresh is None


async def test_escape_clears_the_status_row(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Esc mid-turn stops the turn and leaves no phase line dangling."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=_ParkedModel(delay=30.0),
    )
    app = ChatApp(wiring)
    app.animation_level = "none"
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app.send_turn("hello cancel status")
        line = chat.status_line
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if line.render().plain == "… thinking":
                break
        assert line.render().plain == "… thinking"

        await pilot.press("escape")
        turn_task = app._turn_task
        assert turn_task is not None
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if turn_task.done():
                break
        assert turn_task.done()
        assert line.render().plain == ""
        assert line.auto_refresh is None


# ---------------------------------------------------------------------------
# Issue #124: the palette and the slash set are one command table. The
# palette's slash surface must equal SLASH_COMMANDS (so Ctrl+P can discover
# /model — the recovery move when the breaker is open), and /quit must honor
# the same action_quit contract from both surfaces: the turn is drained by
# the dispatch itself, not only by on_unmount teardown.
# ---------------------------------------------------------------------------


def _palette_entry(app: ChatApp, name: str) -> tuple[str, str, Any]:
    """The palette triple whose help column names ``name`` (e.g. "/model")."""
    for entry in _palette_actions(app):
        if entry[1] == name:
            return entry
    raise AssertionError(f"{name} is missing from the command palette")


def _palette_slash_names(app: ChatApp) -> set[str]:
    return {
        help_text for _display, help_text, _action in _palette_actions(app)
        if help_text.startswith("/")
    }


async def test_palette_covers_the_whole_slash_set(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The recurrence lock: palette slash surface == SLASH_COMMANDS, exactly.

    The palette's help column spells the slash command, and the two key
    bindings (F2/F12) do not start with "/", so the set filter is exact.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    assert _palette_slash_names(app) == set(SLASH_COMMANDS)


async def test_palette_lists_model_help_and_fork(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The three commands the issue names are palette entries with actions."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))

    model_display, _model_name, model_action = _palette_entry(app, "/model")
    assert callable(model_action)
    # The palette cannot take an argument: the label says how to set one.
    assert "/model <name>" in model_display

    _help_display, _help_name, help_action = _palette_entry(app, "/help")
    assert help_action == app.show_help  # same renderer as the slash path

    fork_display, _fork_name, fork_action = _palette_entry(app, "/fork")
    assert callable(fork_action)
    assert "not yet" in fork_display  # the palette stays honest about /fork

    _quit_display, _quit_name, quit_action = _palette_entry(app, "/quit")
    assert quit_action == app.action_quit  # both surfaces, one contract


async def test_slash_quit_drains_the_active_turn_before_exit(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Slash /quit runs action_quit: the turn is drained by the dispatch.

    On the old path ``self.exit()`` only *schedules* shutdown — the parked
    turn is still running when ``_dispatch_slash`` returns, and only the
    later on_unmount teardown drains it. The assertion is taken before any
    further pilot pause so it fails on that deferred-drain path.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        started = asyncio.Event()

        async def parked_turn() -> None:
            started.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(parked_turn())
        app._turn_task = task
        await started.wait()

        await app._dispatch_slash("/quit")
        assert task.done()
        assert task.cancelled()


async def test_palette_model_entry_shows_the_model_and_hands_back_the_prompt(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Ctrl+P's /model runs the bare form (no argument to mis-type) and
    focuses the prompt so the operator types ``/model <name>`` there."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.stream.focus()
        await pilot.pause()
        assert not chat.prompt.has_focus

        _display, _name, action = _palette_entry(app, "/model")
        action()
        await pilot.pause()
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if any("model: echo" in note for note in _system_messages(chat)):
                break
        assert any(
            "model: echo" in note and "/model <name>" in note
            for note in _system_messages(chat)
        )
        assert chat.prompt.has_focus


async def test_slash_help_lists_the_whole_slash_set(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/help renders the shared table: every slash command, once each."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/help")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = "\n".join(_system_messages(chat))
        assert notes.count("commands:") == 1
        for name in SLASH_COMMANDS:
            assert name in notes


# ---------------------------------------------------------------------------
# Issue #113: system blocks wrap like user/assistant blocks. The /help
# command list and every errors.py microcopy's "Next:" tail are reachable
# at 80 columns, while short notes keep the dense one-line form.
# ---------------------------------------------------------------------------


def _last_system_strips(chat: ChatScreen) -> list[Strip]:
    """The last system block's rendered strips.

    ``_strips`` is the renderer's own accessor — the same call
    :meth:`render_line` makes per viewport row — so these strips are exactly
    what an operator can scroll to.
    """
    stream = chat.stream
    block = stream._blocks[-1]
    assert block.role == ROLE_SYSTEM
    return stream._strips(block)


def _strips_surface(strips: list[Strip]) -> str:
    """The strips' whole text, joined with no separator.

    No separator, not "\n": a word the wrap moves across two strips still
    has to be findable in the surface (the join is for membership, not
    display — the strips themselves are the display form).
    """
    return "".join(strip.text for strip in strips)


def _normalized(text: str) -> str:
    """Whitespace runs collapsed to single spaces, on both sides of a match.

    A wrap break consumes the space it breaks at, so a raw substring match
    can fail exactly at a strip boundary — /console's entry (77 chars, the
    one longer than the 67-cell wrap width at 80 columns) splits across
    two strips and loses a space to the break. Normalizing entry and
    surface keeps the assertion about content, not about where the wrap
    chose to break.
    """
    return " ".join(text.split())


def _assert_every_entry_reachable(surface: str, columns: int) -> None:
    """Every /help entry's FULL text is a member of the rendered surface.

    Names alone stay green while a description is cut; the whole entry
    ("name  —  help") has to be reachable, else a hard cut or a per-line
    cap that keeps names but drops their tails would pass unnoticed.
    """
    flat = _normalized(surface)
    for name, help_text in SLASH_COMMANDS.items():
        entry = _normalized(f"{name}  —  {help_text}")
        assert entry in flat, f"{name}'s full text is unreachable at {columns} columns"


async def test_help_is_fully_reachable_at_80_cols(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/help's whole list is reachable at 80 columns: wrapped, not ellipsized.

    Issue #113: the ROLE_SYSTEM branch of ``_render_plain`` drew every
    system block as ONE strip truncated with an ellipsis, so 14 commands
    shared one body column and the tail ("/quit  —  leave paa chat") was
    unreachable. The regression asserts the issue's exact demand: every
    entry's FULL text — name, dash and help, not just the command names
    (the 77-char /console entry is the one longer than the wrap width, so
    a hard cut that kept the name but dropped its description has to fail
    too).
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)):
        await _wait_for_setup(app)
        await app._dispatch_slash("/help")
        chat = app.chat_screen
        assert chat is not None
        strips = _last_system_strips(chat)
        _assert_every_entry_reachable(_strips_surface(strips), columns=80)
        assert not any(strip.text.rstrip().endswith("…") for strip in strips)
        assert len(strips) > 1  # wrapped: multi-line like user/assistant blocks
        assert chat.stream.total_lines >= len(SLASH_COMMANDS)
        # The stored text (so /export through messages()) keeps its structure.
        assert "\n" in chat.stream._blocks[-1].text


@pytest.mark.parametrize("columns", [60, 40])
async def test_help_is_fully_reachable_when_narrow(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path, columns: int
) -> None:
    """Every /help entry stays reachable at 60 and 40 columns — the re-wrap.

    The narrower widths re-wrap the same text through the same shared
    ``_wrap_lines``; pinning every entry's full membership there too means
    a regression that only misfires on a narrow re-wrap is caught at the
    width it breaks at, not only at 80.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(columns, 24)):
        await _wait_for_setup(app)
        await app._dispatch_slash("/help")
        chat = app.chat_screen
        assert chat is not None
        surface = _strips_surface(_last_system_strips(chat))
        _assert_every_entry_reachable(surface, columns=columns)


async def test_microcopy_next_action_is_reachable_at_80_cols(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A microcopy's "Next:" tail is inside the wrapped strips at 80 columns.

    Issue #113's second consequence: every errors.py microcopy (~150-220
    chars) lost its next-action tail to the one-line ellipsize. A POLICY
    denial's "Next:" clause has to be reachable, not cut at "(PolicyV…".
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)):
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.stream.system_line(microcopy(ErrorKind.POLICY, PolicyViolation("tool.write")))
        strips = _last_system_strips(chat)
        surface = _strips_surface(strips)
        assert "Next:" in surface
        assert "grant it" in surface  # the tail's actual next action
        assert not any(strip.text.rstrip().endswith("…") for strip in strips)
        assert len(strips) > 1


async def test_short_system_note_still_renders_one_line(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Short notes keep the dense one-line form the issue asked to keep.

    A text that fits the wrap column wraps to exactly one line, so the dense
    form is the degenerate case of the wrap, not a special case — and no
    gap follows a system block, so a burst of short notes keeps its rhythm.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)):
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        stream = chat.stream
        before = stream.total_lines
        stream.system_line("compact density")
        strips = _last_system_strips(chat)
        surface = _strips_surface(strips)
        assert len(strips) == 1
        assert surface.startswith("┄ system:")
        assert "compact density" in surface
        assert stream.total_lines == before + 1


async def test_system_block_count_matches_its_strips(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The prefix-sum invariant holds for wrapped system blocks.

    ``_plain_count`` and ``_render_plain`` must derive from the same
    ``_wrap_lines`` call; if they decouple, ``render_line``'s bisect maps
    rows to the wrong block (the w3_a24 bug class documented in
    tests/tui/test_widgets.py).
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)):
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        stream = chat.stream
        stream.system_line("\n".join(f"/cmd{i}  —  note {i}" for i in range(30)))
        block = stream._blocks[-1]
        assert block.role == ROLE_SYSTEM
        width = stream._content_width()
        count = stream._plain_count(block, width)
        assert count == len(stream._strips(block))
        assert count > 1  # genuinely multi-line: the invariant is exercised



async def test_startup_session_failure_is_reported_without_killing_the_tui(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed session create is actionable UI feedback, not an app crash."""
    wiring = _wiring(ledger, db, paa_home, tmp_path)

    async def fail_create_session() -> uuid.UUID:
        raise OSError("database unavailable")

    monkeypatch.setattr(wiring.service, "create_session", fail_create_session)
    app = ChatApp(wiring)
    async with app.run_test(notifications=True) as pilot:
        await pilot.pause()
        assert app._exception is None
        assert any(
            row.get("event") == "chat.operation_failed"
            and row.get("operation") == "session.create"
            for row in app.journal.ring
        )


@pytest.mark.parametrize(
    ("screen_type", "show_action", "refresh_method", "operation"),
    [
        (SessionsScreen, "action_show_sessions", "_refresh_sessions", "sessions.refresh"),
        (MemoryScreen, "action_show_memory", "_refresh_memory", "memory.refresh"),
        (LedgerScreen, "action_show_ledger", "_refresh_ledger", "ledger.refresh"),
        (PolicyScreen, "action_show_policy", "_refresh_policy", "policy.refresh"),
        (ConsoleScreen, "action_show_console", "_refresh_console", "console.refresh"),
    ],
    ids=["sessions", "memory", "ledger", "policy", "console"],
)
async def test_utility_screen_refresh_failure_is_reported_without_killing_the_tui(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    screen_type: type[Any],
    show_action: str,
    refresh_method: str,
    operation: str,
) -> None:
    """Every substrate-backed utility screen survives and journals a failed refresh."""
    async def fail_refresh(self: Any) -> None:
        raise OSError("substrate unavailable")

    monkeypatch.setattr(screen_type, refresh_method, fail_refresh)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(notifications=True) as pilot:
        await _wait_for_setup(app)
        getattr(app, show_action)()
        await pilot.pause()
        assert isinstance(app.screen, screen_type)
        assert app._exception is None
        assert any(
            row.get("event") == "chat.operation_failed"
            and row.get("operation") == operation
            for row in app.journal.ring
        )


# ---------------------------------------------------------------------------
# Issue #122, modal half: the /context provenance lines and the fact-detail
# sibling lines preview statements through the shared truncate_cells — the
# old ``statement[:60]`` measured codepoints, so a 40-codepoint CJK
# statement (80 display cells) was "under the bound" and served whole,
# and anything longer was hard-cut at 60 codepoints = 120 cells, with no
# ellipsis marking the cut at all. The intended change is pinned here:
# cut at 59 cells + "…", not by codepoints.
# ---------------------------------------------------------------------------


class _CJKFactRepository:
    """FactRepository stand-in serving one CJK fact for every id.

    ``show_context`` reads ``get_fact`` for the ids the last turn recalled;
    the packer then carries the statement into the bundle the modal renders
    from. The CJK statement is what the display-cell bound has to survive.
    """

    def __init__(self, db: Any) -> None:
        self._db = db

    async def get_fact(self, fact_id: str) -> Any:
        return SimpleNamespace(
            id=fact_id,
            statement="界" * 40,
            confidence=1.0,
            importance=0.9,
            domain="semantic",
        )


async def test_context_provenance_previews_cjk_statements_by_display_cells(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The /context modal's provenance line is ≤ 60 cells, not 60 codepoints."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        monkeypatch.setattr("paa.tui.chat.app.FactRepository", _CJKFactRepository)
        app._last_result = SimpleNamespace(
            # A real turn's ceiling — a 0 budget would evict every fact from
            # the reconstructed bundle before the modal ever rendered it.
            recalled_fact_ids=("fact-cjk",), turn_id="turn-1", token_ceiling=4096
        )
        await app.show_context()
        await pilot.pause()

        provenance = _static_text(app.screen.query_one("#context-provenance", Static))
        line = next(text for text in provenance.splitlines() if "▸" in text)
        statement = line.rsplit("  ", 1)[1]
        assert cell_len(statement) <= 60
        assert statement.endswith("…")
        # 29 CJK glyphs + the ellipsis — never all 40 the codepoint slice kept.
        assert statement.count("界") <= 30


class _SiblingFactRepository:
    """FactRepository stand-in serving one CJK sibling for the one signal."""

    def __init__(self, db: Any) -> None:
        self._db = db

    async def supersession_chain(self, fact_id: str) -> list[str]:
        return []

    async def facts_by_source_signal(self, signal_id: str) -> list[Any]:
        return [SimpleNamespace(id="sib-" + "0" * 20, statement="界" * 40)]


async def test_fact_detail_sibling_lines_preview_cjk_statements_by_display_cells(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fact-detail modal's sibling line is ≤ 60 cells, not 60 codepoints."""
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    fact = SimpleNamespace(
        id="fact-1",
        statement="a short fact",
        confidence=1.0,
        initial_confidence=1.0,
        importance=0.9,
        domain="semantic",
        use_count=3,
        created_at=stamp,
        last_queried_at=stamp,
        source_signal_id="signal-1",
    )
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        monkeypatch.setattr("paa.tui.chat.app.FactRepository", _SiblingFactRepository)
        await app.open_fact_detail(fact)
        await pilot.pause()

        lineage = _static_text(app.screen.query_one("#fact-lineage", Static))
        line = next(text for text in lineage.splitlines() if "sib-" in text)
        statement = line.rsplit("  ", 1)[1]
        assert cell_len(statement) <= 60
        assert statement.endswith("…")
        assert statement.count("界") <= 30


# ---------------------------------------------------------------------------
# Main (post-divergence): draft crash-safety (#126) and transcript export
# tests, kept verbatim from the merge — same file, same append point.
# ---------------------------------------------------------------------------


def _draft_path(home: Path) -> Path:
    return home / "ui" / "chat-draft.json"


def _seed_draft(home: Path, payload: dict[str, Any]) -> Path:
    """Write a draft file exactly as a previous run would have left it."""
    path = _draft_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


async def test_a_corrupt_draft_is_dropped_and_the_drop_is_journaled(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A truncated draft is treated as absent — and the drop is journaled.

    The silent part is the bug (issue #126): the crash-safety feature
    failing exactly when needed used to leave no trace anywhere.
    """
    path = _draft_path(paa_home)
    path.parent.mkdir(parents=True)
    path.write_text('{"session_id": null, "draft": "trunc', encoding="utf-8")
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        # Treated as absent: the app booted, the prompt is empty.
        assert chat.prompt.value == ""
        # ...but the drop is no longer silent.
        assert any(
            event.get("event") == "ui.draft_restore_failed"
            for event in app.journal.ring
        )


async def test_a_failed_save_leaves_the_previous_draft_intact(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """The destination is never the file being written.

    A save that fails at its commit point (the rename) must leave the
    previous whole draft on disk, no temp residue, and a journal event —
    the in-place ``write_text`` this replaces had no such point and simply
    truncated the destination.
    """
    seeded = _seed_draft(
        paa_home,
        {"session_id": None, "draft": "old words", "saved_at": "2026-12-23T00:00:00+00:00"},
    )
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        app._pending_draft = "new words"

        def refuse_replace(src: Any, dst: Any) -> None:
            raise OSError("simulated failure at the rename")

        monkeypatch.setattr("os.replace", refuse_replace)
        app._save_draft_now()

        payload = json.loads(seeded.read_text(encoding="utf-8"))
        assert payload["draft"] == "old words"
        assert not list((paa_home / "ui").glob("*.tmp"))
        assert any(
            event.get("event") == "ui.draft_save_failed"
            for event in app.journal.ring
        )


async def test_a_successful_save_is_whole_parses_and_is_owner_only(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """After a save: the file parses, carries the draft and session id,
    leaves no temp residue, and is owner-only (prompt text may carry
    secrets — the .env rule)."""
    path = _draft_path(paa_home)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        app._pending_draft = "unsent words"
        app._save_draft_now()

        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["draft"] == "unsent words"
        assert payload["session_id"] == str(app.session_id)
        assert path.stat().st_mode & 0o777 == 0o600
        assert not list((paa_home / "ui").glob("*.tmp"))


async def test_a_null_session_draft_does_not_restore_into_a_resumed_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Text typed before setup finished is not another lineage's business.

    A draft saved with a null session_id used to restore into ANY session
    the next boot landed in, including ``paa chat --resume <other>``.
    """
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    other = await wiring.service.create_session()
    _seed_draft(
        paa_home,
        {"session_id": None, "draft": "secret-ish", "saved_at": "2026-12-23T00:00:00+00:00"},
    )
    app = ChatApp(wiring, session_id=other)
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert chat.prompt.value == ""


async def test_a_null_session_draft_restores_into_a_fresh_boot(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The preserved half of the feature: typed, crashed, rebooted fresh.

    A fresh boot asked for no session, so the null-session draft is its
    own — the text comes back. (Pinned so the strict binding cannot
    over-tighten into never restoring anywhere.)
    """
    _seed_draft(
        paa_home,
        {
            "session_id": None,
            "draft": "typed then crashed",
            "saved_at": "2026-12-23T00:00:00+00:00",
        },
    )
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert chat.prompt.value == "typed then crashed"


async def test_a_session_draft_restores_only_into_its_own_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A draft bound to session S restores into S and into no other."""
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    mine = await wiring.service.create_session()
    stranger = await wiring.service.create_session()

    app = ChatApp(wiring, session_id=mine)
    async with app.run_test():
        # Re-seed AFTER create_session: teardown saves an empty draft, so
        # each boot below starts from a known file.
        seeded = _seed_draft(
            paa_home,
            {"session_id": str(mine), "draft": "ours", "saved_at": "2026-12-23T00:00:00+00:00"},
        )
        assert seeded.is_file()
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert chat.prompt.value == "ours"

    _seed_draft(
        paa_home,
        {"session_id": str(mine), "draft": "ours", "saved_at": "2026-12-23T00:00:00+00:00"},
    )
    other_app = ChatApp(wiring, session_id=stranger)
    async with other_app.run_test():
        await _wait_for_setup(other_app)
        chat = other_app.chat_screen
        assert chat is not None
        assert chat.prompt.value == ""


async def test_a_draft_with_foreign_field_types_is_refused(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A hand-edited payload with non-string fields restores nothing.

    Pins the shape guards: session_id must be a string (or null), the
    draft itself a string — an int/dict value never round-trips a UUID.
    """
    _seed_draft(paa_home, {"session_id": 12345, "draft": ["not", "text"]})
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        assert chat.prompt.value == ""
# Issue #124: the palette and the slash set are one command table. The
# palette's slash surface must equal SLASH_COMMANDS (so Ctrl+P can discover
# /model — the recovery move when the breaker is open), and /quit must honor
# the same action_quit contract from both surfaces: the turn is drained by
# the dispatch itself, not only by on_unmount teardown.
# ---------------------------------------------------------------------------


async def test_export_refuses_to_overwrite_an_existing_file(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
) -> None:
    """An existing transcript destination is refused without changing bytes."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    destination = tmp_path / "existing-transcript.md"
    original = "user-owned content\nkeep this file intact\n"
    destination.write_text(original, encoding="utf-8")

    async with app.run_test():
        await _wait_for_setup(app)
        await app.export_transcript(str(destination))

    assert destination.read_text(encoding="utf-8") == original
    assert any(
        row.get("event") == "ui.export_refused_exists"
        and row.get("path") == str(destination)
        for row in app.journal.ring
    )


async def test_export_fences_markdown_in_transcript_entries(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
) -> None:
    """Markdown in a transcript entry stays literal inside a longer fence."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    destination = tmp_path / "literal-transcript.md"
    hostile_text = (
        "# forged heading\n\n**bold injection**\n"
        "````python\nprint('still transcript text')\n````\n---"
    )

    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.stream.append_message("user", hostile_text)
        await app.export_transcript(str(destination))

    exported = destination.read_text(encoding="utf-8")
    fence = "`````"
    assert f"**user:**\n{fence}text\n{hostile_text}\n{fence}" in exported
    assert "# forged heading" in exported
    assert "**bold injection**" in exported


# ---------------------------------------------------------------------------
# Issue #64, M1: the post-turn system line names the tools a turn ran, with
# per-call status for the calls that returned, and the journal carries one
# row per dispatched call — the surfaces the extension door's outcomes were
# never rendered on.
# ---------------------------------------------------------------------------


async def test_system_line_names_the_turns_tool_calls(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tool-using turn says so in the system line, failed calls flagged."""
    from paa.chat.service import TurnResult
    from paa.pipelines.base import PipelineStatus

    wiring = _wiring(ledger, db, paa_home, tmp_path)
    outcome = TurnResult(
        turn_id="t-tools",
        status=PipelineStatus.COMPLETED.value,
        reply="done",
        error=None,
        recalled_fact_ids=(),
        signal_ids=(),
        tokens_consumed=1,
        bundle_tokens=0,
        token_ceiling=0,
        skill_calls=("greeter", "echo"),
        skill_outcomes=(("greeter", "completed"), ("echo", "failed")),
    )

    async def fake_send(
        session_id: uuid.UUID,
        text: str,
        on_delta: object = None,
        on_status: object = None,
    ) -> TurnResult:
        return outcome

    monkeypatch.setattr(wiring.service, "send", fake_send)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app.handle_input("use the tools")
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app._turn_task is not None and app._turn_task.done():
                break

        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "tools 2 (greeter, echo: failed)" in note for note in notes
        ), notes
        # One journal row per dispatched call, with its outcome.
        tool_rows = [row for row in app.journal.ring if row.get("event") == "chat.tool_call"]
        assert [(row.get("skill"), row.get("outcome")) for row in tool_rows] == [
            ("greeter", "completed"),
            ("echo", "failed"),
        ]
        assert any(
            row.get("event") == "chat.turn_completed" and row.get("tools") == 2
            for row in app.journal.ring
        )


# Issue #61: the typed input must be visible. The composer and the Footer
# both docked bottom, and Textual 8.2.8 places same-edge docks at the *same*
# row — the footer's opaque row painted over the composer, hiding the typed
# text, the placeholder and the caret on every terminal and theme. These
# pins hold the *rendered* row (the compositor's own strips); the state pins
# elsewhere in this suite (``prompt.value``) never saw the bug.
# ---------------------------------------------------------------------------


async def test_typed_text_is_visible_in_the_prompt_row(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Typing "hello" paints "hello" on the composited screen.

    Two halves of the fix, both pinned: the prompt's row sits strictly
    above the footer's row (no same-edge dock collision), and the
    compositor's strip for the prompt row — what the terminal receives —
    carries the typed text.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"hello")
        await pilot.pause()

        assert chat.prompt.region.y < app.screen.query_one(Footer).region.y
        strips = app.screen._compositor.render_strips()
        assert "hello" in strips[chat.prompt.region.y].text


async def test_the_caret_paints_the_accent_not_the_row(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The caret cell's background differs from the row around it.

    Pre-fix, the theme set no ``input-cursor-*`` variables, so Textual
    derived both from ``ansi_default`` foreground/background and the caret
    rendered exactly like the row (default-on-default — invisible). The
    seam now paints the memory accent as the block; the compositor's style
    at the caret cell is the proof, read through its own accessor. The
    literal accent is the value in a colour terminal; ``NO_COLOR`` runs
    monochrome (Textual's own luma conversion), whose grey is just as
    distinct from the row — both spellings are accepted, either world
    holds the pin.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"hello")
        await pilot.pause()

        row = chat.prompt.region.y
        caret_x = 1 + len("hello")  # the left padding, then the typed text
        text_x = 1  # a cell the typed text occupies, not the caret
        caret = app.screen._compositor.get_style_at(caret_x, row)
        typed = app.screen._compositor.get_style_at(text_x, row)
        assert caret.bgcolor is not None
        assert caret.bgcolor != typed.bgcolor
        # The literal accent is the value in a colour terminal; NO_COLOR
        # runs monochrome (Textual's own luma conversion), whose grey is
        # just as distinct from the row — both spellings accepted.
        accent = TextualColor.parse("#31d0e0")
        assert caret.bgcolor in (accent.rich_color, accent.monochrome.rich_color)


async def test_the_placeholder_is_visible_in_the_prompt_row(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The empty prompt's placeholder reaches the composited screen.

    Pre-fix the footer's row covered it; the state pins (``prompt.value ==
    ""``) said nothing about the row the operator reads.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        strips = app.screen._compositor.render_strips()
        assert "message — or / for commands" in strips[chat.prompt.region.y].text


# ---------------------------------------------------------------------------
# Issue #61's second half: easy theme selection. /theme is a row in the
# single-source command table (so /help and Ctrl+P both carry it), the
# palette adds one picker entry per builtin, and the switch is *live* —
# the next frame renders through the new palette, and F2's pair member
# is re-registered for the new selection exactly as at construction.
# ---------------------------------------------------------------------------


def _palette_by_display(app: ChatApp, display: str) -> tuple[str, str, Any]:
    """The palette triple whose display column is ``display``.

    The theme picker entries share the help column "/theme" with the
    /theme command row, so the help-column finder cannot pick between
    them; the display ("theme: dracula") is the unique key.
    """
    for entry in _palette_actions(app):
        if entry[0] == display:
            return entry
    raise AssertionError(f"{display!r} is missing from the command palette")


async def test_theme_command_switches_the_live_palette(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/theme dracula re-registers the palette and renders through it."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test(size=(80, 24)) as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"hello")
        await pilot.pause()
        caret_x = 1 + len("hello")
        before = app.screen._compositor.get_style_at(
            caret_x, chat.prompt.region.y
        ).bgcolor
        assert before is not None

        await app._dispatch_slash("/theme dracula")
        await pilot.pause()

        assert any(
            "theme set to dracula" in note for note in _system_messages(chat)
        )
        # The primary id carries the new palette; F2's member is the
        # builtin high-contrast palette from the new selection.
        assert app.get_theme(CHAT_THEME_NAME).variables["memory"] == "#8be9fd"
        assert app.get_theme(HC_THEME_NAME).variables["memory"] == "#5ce4f0"
        # Applied, not just registered: the caret cell repaints with the
        # new palette's memory accent — literally in a colour terminal, or
        # as its luma grey under NO_COLOR (Textual's monochrome
        # conversion) — either spelling is the expected value.
        after = app.screen._compositor.get_style_at(
            caret_x, chat.prompt.region.y
        ).bgcolor
        accent = TextualColor.parse("#8be9fd")
        assert after is not None
        assert after != before
        assert after in (accent.rich_color, accent.monochrome.rich_color)
        assert any(
            row.get("event") == "ui.theme_set" and row.get("theme") == "dracula"
            for row in app.journal.ring
        )


async def test_failed_turns_system_line_names_the_attempted_tool(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A refusal raises out of the dispatch: the failed line names the attempt."""
    from paa.chat.service import TurnResult
    from paa.pipelines.base import PipelineStatus

    wiring = _wiring(ledger, db, paa_home, tmp_path)
    outcome = TurnResult(
        turn_id="t-refused",
        status=PipelineStatus.FAILED.value,
        reply="",
        error="PermissionDeniedError: missing ['PERM_SANDBOX_RUN']",
        recalled_fact_ids=(),
        signal_ids=(),
        tokens_consumed=1,
        bundle_tokens=0,
        token_ceiling=0,
        skill_calls=("greeter",),
    )

    async def fake_send(
        session_id: uuid.UUID,
        text: str,
        on_delta: object = None,
        on_status: object = None,
    ) -> TurnResult:
        return outcome

    monkeypatch.setattr(wiring.service, "send", fake_send)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app.handle_input("use the tools")
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if app._turn_task is not None and app._turn_task.done():
                break

        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "turn failed" in note and "tools 1 attempted (greeter)" in note
            for note in notes
        ), notes


async def test_the_bare_theme_command_names_the_current_palette(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/theme alone says what is active and how to switch."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None

        await app._dispatch_slash("/theme")
        await pilot.pause()
        assert any(
            "theme: default (from builtin)" in note
            and "/theme <name>" in note
            for note in _system_messages(chat)
        )


async def test_theme_refusal_names_the_selectable_set_and_switches_nothing(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/theme nope is the loader's refusal; the live palette is untouched."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        primary_before = app.get_theme(CHAT_THEME_NAME)

        await app._dispatch_slash("/theme nope")
        await pilot.pause()
        assert any(
            "theme refused:" in note and "no theme named 'nope'" in note
            for note in _system_messages(chat)
        )
        # Every selectable name the boot-time door lists, live-switchable.
        assert any("dracula" in note for note in _system_messages(chat))
        assert app.get_theme(CHAT_THEME_NAME) is primary_before


async def test_the_palette_theme_picker_switches_the_palette(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Ctrl+P carries one picker entry per builtin — a switch without typing.

    The entries are exactly the builtin set (the same names ``--theme``
    resolves), each spelling ``/theme`` in the help column so the
    palette's slash surface stays the shared table's.
    """
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        picker = [
            entry[0]
            for entry in _palette_actions(app)
            if entry[1] == "/theme" and entry[0].startswith("theme: ")
        ]
        assert picker == [f"theme: {name}" for name in BUILTIN_THEME_NAMES]

        _display, _help, action = _palette_by_display(app, "theme: solarized-dark")
        action()
        await pilot.pause()
        assert app.get_theme(CHAT_THEME_NAME).variables["memory"] == "#2aa198"
        assert any(
            "theme set to solarized-dark" in note for note in _system_messages(chat)
        )


# ---------------------------------------------------------------------------
# Issue #61's persistence half: /theme save writes PAA_CHAT__THEME to the
# CWD .env through the /model save shape (issue #56) — opt-in gate, one key
# via set_env_key, the confirmation naming the file — and the boot door
# (paa.cli.chat.resolve_theme_option) reads the same key, so the saved
# palette is the next start's palette unless a --theme flag overrides it.
# ---------------------------------------------------------------------------


async def test_bare_theme_command_advertises_the_save_door(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The bare form names the persistence door alongside the switch."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/theme")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "theme: default (from builtin)" in note and "/theme save" in note
            for note in notes
        )
        await _wait_for_setup(app)


async def test_the_tool_confirm_modal_answers_an_ask(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The work door's ASK is answered by the modal: one bool out.

    The TUI binds its modal as the door's confirm at mount; the modal
    shows the tool and the policy's reason (never raw args — the ledger's
    redacted preview rides in), ``y`` dismisses True, ``n`` dismisses
    False, and the awaiting dispatch coroutine gets exactly that answer.
    """
    from paa.chat.work_tools import ChatWorkTools
    from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
    from paa.coder.workspace import Workspace
    from paa.tui.chat.screens import ToolConfirmModal

    ws = tmp_path / "workspace"
    ws.mkdir()
    door = ChatWorkTools(ledger, Workspace(ws), policy=CoderPolicy())
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
        work_tools=door,
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if await wiring.service.list_sessions():
                break
        _wait = asyncio.create_task(
            app._confirm_tool_call("bash", {"command": "ls"}, "ask mode")
        )
        await pilot.pause()
        assert isinstance(app.screen, ToolConfirmModal)
        assert (
            str(app.screen.query_one("#tool-confirm-tool", Static).render()) == "bash"
        )
        await pilot.press("y")
        assert await asyncio.wait_for(_wait, 10) is True

        _wait = asyncio.create_task(app._confirm_tool_call("bash", {}, ""))
        await pilot.pause()
        assert isinstance(app.screen, ToolConfirmModal)
        await pilot.press("n")
        assert await asyncio.wait_for(_wait, 10) is False


async def test_tool_confirm_modal_settles_future_when_app_unmounts(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
) -> None:
    """Unmounting ChatApp with ToolConfirmModal open denies and clears futures (#429)."""
    from paa.chat.work_tools import ChatWorkTools
    from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
    from paa.coder.workspace import Workspace
    from paa.tui.chat.screens import ToolConfirmModal

    ws = tmp_path / "workspace"
    ws.mkdir()
    door = ChatWorkTools(ledger, Workspace(ws), policy=CoderPolicy())
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
        work_tools=door,
    )
    app = ChatApp(wiring)
    wait_task: asyncio.Task[bool]
    async with app.run_test() as pilot:
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if await wiring.service.list_sessions():
                break
        wait_task = asyncio.create_task(
            app._confirm_tool_call("bash", {"command": "ls"}, "ask mode")
        )
        await pilot.pause()
        assert isinstance(app.screen, ToolConfirmModal)
        assert len(app._pending_confirm_futures) == 1

    assert await asyncio.wait_for(wait_task, 5) is False
    assert not app._pending_confirm_futures


async def test_tool_confirm_modal_settles_future_when_popped_while_app_stays_mounted(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
) -> None:
    """Popping ToolConfirmModal without dismiss settles its future via modal on_unmount (#429)."""
    from paa.chat.work_tools import ChatWorkTools
    from paa.coder.permissions import ToolPermissionPolicy as CoderPolicy
    from paa.coder.workspace import Workspace
    from paa.tui.chat.screens import ToolConfirmModal

    ws = tmp_path / "workspace"
    ws.mkdir()
    door = ChatWorkTools(ledger, Workspace(ws), policy=CoderPolicy())
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
        work_tools=door,
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if await wiring.service.list_sessions():
                break
        wait_task = asyncio.create_task(
            app._confirm_tool_call("bash", {"command": "ls"}, "ask mode")
        )
        await pilot.pause()
        assert isinstance(app.screen, ToolConfirmModal)
        assert len(app._pending_confirm_futures) == 1

        await app.pop_screen()
        await pilot.pause()
        assert await asyncio.wait_for(wait_task, 5) is False
        assert not app._pending_confirm_futures


async def test_theme_save_with_opt_in_persists_the_choice(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """/theme save writes PAA_CHAT__THEME to the CWD .env and confirms.

    The write goes through :func:`paa.config.set_env_key` — one key,
    atomic, nothing else in the file touched — gated on the opt-in flag;
    the confirmation names the exact file, and the journal records the
    save with the palette and the path.
    """
    monkeypatch.chdir(tmp_path)
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    settings = wiring.settings.model_copy(update={"save_theme_choice": True})
    app = ChatApp(dataclasses.replace(wiring, settings=settings))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/theme dracula")
        await pilot.pause()
        await app._dispatch_slash("/theme save")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "saved theme dracula" in note and CHAT_THEME_ENV_KEY in note
            for note in notes
        )
        assert any(
            row.get("event") == "ui.theme_saved" and row.get("theme") == "dracula"
            for row in app.journal.ring
        )
        await _wait_for_setup(app)

    env = tmp_path / ".env"
    assert env.is_file(), "the opt-in save must write the CWD .env"
    assert dotenv_values(env)[CHAT_THEME_ENV_KEY] == "dracula"


async def test_theme_save_without_opt_in_writes_nothing(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    """Default off: the door refuses by name and touches no file."""
    monkeypatch.chdir(tmp_path)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/theme save")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any(
            "theme persistence is opt-in" in note
            and "Nothing was written" in note
            for note in notes
        )
        await _wait_for_setup(app)

    assert not (tmp_path / ".env").exists()


async def test_the_header_indicator_paints_each_field(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """The header row is the model/session indicator (#61): the session id
    in the session colour, the model in the memory accent, the policy in
    trust, the separators muted.

    The accents are cosmetic — the plain content is unchanged (pinned by
    the header tests above), colour never carrying meaning alone: these
    spans assert the *decoration* the default palette paints, read from
    the header's own Text so the pin is the render's, not the model's.
    """
    from rich.color import Color

    from paa.tui.theme import DEFAULT_THEME

    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test():
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        content = chat.header.content
        assert isinstance(content, Text)
        styled = {content.plain[span.start : span.end]: span.style for span in content.spans}

        def _colour(prefix: str) -> Color:
            style = next(style for text, style in styled.items() if text.startswith(prefix))
            assert style.color is not None
            return style.color

        assert _colour("paa chat ") == Color.parse(DEFAULT_THEME.colours["chat.muted"])
        assert _colour("session ") == Color.parse(
            DEFAULT_THEME.colours["chat.session"]
        )
        assert _colour(" · model:") == Color.parse(DEFAULT_THEME.colours["chat.memory"])
        assert _colour(" · policy:") == Color.parse(DEFAULT_THEME.colours["chat.trust"])
        await _wait_for_setup(app)


# ---------------------------------------------------------------------------
# Session naming (#62, ADR-0064): /rename, /naming, /new <name>, --name at
# boot, the header's name segment, and the auto-naming note a completed turn
# prints once.
# ---------------------------------------------------------------------------


async def test_rename_sets_and_shows_the_name(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/rename <name> renames the live session and the bare form reports it."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/rename apollo planning")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any("session renamed to 'apollo planning'" in note for note in notes)

        await app._dispatch_slash("/rename")
        await pilot.pause()
        notes = _system_messages(chat)
        assert any(
            "session name: apollo planning" in note and "set by you" in note
            for note in notes
        )
        # The ledger carries the row; the record the fold rebuilds reads it.
        record = await app.wiring.service.resume_session(app.session_id)
        assert record.name == "apollo planning"
        await _wait_for_setup(app)


async def test_rename_refuses_whitespace_as_a_name(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Whitespace is the bare form, and the bare form changes nothing."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        before = await ledger.count()
        await app._dispatch_slash("/rename    ")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any("session name: (unnamed)" in note for note in notes)
        assert await ledger.count() == before
        await _wait_for_setup(app)


async def test_new_with_a_name_starts_a_named_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/new <name> — the fresh lineage's first CHAT_SESSION_NAMED row."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/new fresh start")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        notes = _system_messages(chat)
        assert any("named 'fresh start'" in note for note in notes)
        record = await app.wiring.service.resume_session(app.session_id)
        assert record.name == "fresh start"
        assert record.name_source == "user"
        await _wait_for_setup(app)


async def test_the_boot_name_renames_a_resumed_lineage(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """``paa chat --session <id> --name <text>`` is a rename of that lineage."""
    service = _wiring(ledger, db, paa_home, tmp_path).service
    sid = await service.create_session(name="original")
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path), session_id=sid, name="renamed")
    async with app.run_test():
        await _wait_for_setup(app)
        record = await service.resume_session(sid)
        assert record.name == "renamed"
        named = [
            e.payload["name"]
            for e in await ledger.read_correlation(sid)
            if e.event_type.value == "CHAT_SESSION_NAMED"
        ]
        assert named == ["original", "renamed"]


async def test_naming_shows_and_switches_the_mode(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """/naming bare reports the mode; /naming auto switches the wiring."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await app._dispatch_slash("/naming")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert any(
            "session naming: manual" in note for note in _system_messages(chat)
        )

        await app._dispatch_slash("/naming auto")
        await pilot.pause()
        assert app.settings.session_naming == "auto"
        assert any(
            "session naming set to auto" in note for note in _system_messages(chat)
        )

        await app._dispatch_slash("/naming banana")
        await pilot.pause()
        assert any(
            "unknown naming mode 'banana'" in note for note in _system_messages(chat)
        )
        await _wait_for_setup(app)


async def test_the_header_carries_the_name_when_set(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """An unnamed session's header is the bar it always was; a named one
    carries the name beside the id."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        header = _static_text(chat.header)
        assert "session " in header and "· isolated" in header

        await app._dispatch_slash("/rename apollo planning")
        await pilot.pause()
        assert "apollo planning" in _static_text(chat.header)
        await _wait_for_setup(app)


async def test_auto_naming_names_and_announces_once(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Auto mode: the first completed turn names the session, the header and
    one system line say so, and the second turn does not rename."""
    wiring = ChatWiring.from_parts(
        ledger=ledger,
        db=db,
        creator=MemoryCreator(db),
        settings=ChatSettings(session_naming="auto"),
        signals=SignalRepository(db, ContentAddressedStore(tmp_path / "cold")),
        home=paa_home,
        permission_mode=PermissionMode.ASK,
        model=EchoChatModel(),
    )
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press(*"apollo is blocked")
        await pilot.press("enter")

        deadline = time.monotonic() + _TURN_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            await pilot.pause()
            if any(
                "session named" in note for note in _system_messages(chat)
            ):
                break
        notes = _system_messages(chat)
        assert any("(auto)" in note for note in notes)
        assert "apollo is blocked" in _static_text(chat.header)

        record = await app.wiring.service.resume_session(app.session_id)
        assert record.name == "apollo is blocked"
        assert record.name_source == "model"


def test_no_binding_uses_ctrl_m_which_terminals_send_as_enter() -> None:
    """ctrl+m is the carriage return Enter sends, so that binding never fires.

    Issue #317. The footer used to advertise it as "memory". The memory
    screen stays reachable through the /memory slash command and the palette.
    """
    from paa.tui.chat.app import ChatApp

    keys = [getattr(binding, "key", None) for binding in ChatApp.BINDINGS]
    assert "ctrl+m" not in keys
    assert callable(getattr(ChatApp, "action_show_memory", None))
