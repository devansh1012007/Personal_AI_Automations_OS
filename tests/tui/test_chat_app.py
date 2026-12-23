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
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from rich.text import Text
from textual.widgets import Static

from paa.chat.loop import ChatReply, EchoChatModel
from paa.chat.session import CHAT_CHANNEL, CHAT_EVENT_TYPES
from paa.config import CHAT_MODEL_ENV_KEY, ChatSettings
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import SLASH_COMMANDS, ChatApp, _palette_actions
from paa.tui.chat.errors import ECHO_NOTICE
from paa.tui.chat.screens import ChatScreen, LedgerScreen, MemoryScreen, PolicyScreen
from paa.tui.chat.wiring import ChatWiring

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

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def create_session(self) -> uuid.UUID:
        await self._gate.wait()
        return await self._inner.create_session()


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
# Draft persistence (issue #126): the unsent prompt's file under
# PAA_HOME/ui/chat-draft.json must survive a crash mid-write, restore only
# into the session it was saved with (a null-session draft only into a
# fresh boot, never a --resume one), and be owner-only on disk.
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
