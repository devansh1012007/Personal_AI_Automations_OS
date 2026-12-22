"""The substrate-error degrade contract on the non-turn paths (issue 115).

The turn path already degrades (``_report_error``); the raw-tracebacks-never-
reach-the-screen contract must hold everywhere else too. Every guarded site —
session setup, switch, archive, the five screen refreshes, the console
workers — is pinned here the same way: inject a raising double through the
suite's own idioms (a wiring service/ledger proxy, a ChatApp-method
monkeypatch, an ``app._console`` substitute), drive the site through the
pilot, and assert the full degrade: the app survives (``app._exception`` is
``None``), one microcopy system note lands in the chat stream, one
``ui.substrate_error`` journal row records the site, and post-error keypresses
still work.

Injection idioms are the suite's own: the service/ledger proxies slot into
``dataclasses.replace(wiring, ...)`` (test_chat_app's ``_GatedService``), the
memory raiser rides ``monkeypatch.setattr(ChatApp, "memory_snapshot", ...)``
(test_screens), and the console substitute is set as ``app._console``
(test_console_app's ``_DuplicateService``).
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
from pathlib import Path
from typing import Any

import pytest
from rich.text import Text
from textual.widgets import DataTable, Input, ListView, Static

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings
from paa.core.errors import StorageError
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import Fact
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import ChatApp
from paa.tui.chat.console import SkillPanelRow
from paa.tui.chat.screens import (
    ChatScreen,
    ConsoleScreen,
    ForkNameModal,
    InstallSourceModal,
    LedgerScreen,
    MemoryScreen,
    PolicyScreen,
    SessionsScreen,
)
from paa.tui.chat.wiring import ChatWiring

_TIMEOUT_SECONDS = 10.0

# -- the fixture skill (the shape test_console_app's greeter hub produces) ----


class _FailService:
    """Chat-service proxy: forwards everything; armed async calls raise.

    Armed (not failing outright) so the same proxy can serve the setup the
    test needs — session creation, listing — and only raise once the
    scenario's site is driven.
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._failures: dict[str, BaseException] = {}

    def arm(self, method: str, exc: BaseException) -> None:
        self._failures[method] = exc

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _armed(self, name: str) -> None:
        exc = self._failures.get(name)
        if exc is not None:
            raise exc

    async def create_session(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("create_session")
        return await self._inner.create_session(*args, **kwargs)

    async def resume_session(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("resume_session")
        return await self._inner.resume_session(*args, **kwargs)

    async def end_session(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("end_session")
        return await self._inner.end_session(*args, **kwargs)

    async def list_sessions(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("list_sessions")
        return await self._inner.list_sessions(*args, **kwargs)

    async def session_record(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("session_record")
        return await self._inner.session_record(*args, **kwargs)


class _FailLedger:
    """Ledger proxy — the same shape, for the Ledger screen's reads."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._failures: dict[str, BaseException] = {}

    def arm(self, method: str, exc: BaseException) -> None:
        self._failures[method] = exc

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _armed(self, name: str) -> None:
        exc = self._failures.get(name)
        if exc is not None:
            raise exc

    async def read_correlation(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("read_correlation")
        return await self._inner.read_correlation(*args, **kwargs)

    async def verify_chain(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("verify_chain")
        return await self._inner.verify_chain(*args, **kwargs)


class _FailConsole:
    """Console-service substitute: forwards to the real service; armed calls
    raise; ``skills`` replaces the extensions panel's rows with canned ones
    (the ``_DuplicateService`` idiom) so fork_skill/activate have a target
    without running the real five-gate installer."""

    def __init__(self, inner: Any, *, skills: list[SkillPanelRow] | None = None) -> None:
        self._inner = inner
        self._failures: dict[str, BaseException] = {}
        self._skills = skills

    def arm(self, method: str, exc: BaseException) -> None:
        self._failures[method] = exc

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def _armed(self, name: str) -> None:
        exc = self._failures.get(name)
        if exc is not None:
            raise exc

    def pipeline_rows(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("pipeline_rows")
        return self._inner.pipeline_rows(*args, **kwargs)

    def fork_pipeline(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("fork_pipeline")
        return self._inner.fork_pipeline(*args, **kwargs)

    def fork_skill(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("fork_skill")
        return self._inner.fork_skill(*args, **kwargs)

    async def run_conformance(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("run_conformance")
        return await self._inner.run_conformance(*args, **kwargs)

    async def discover(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("discover")
        return await self._inner.discover(*args, **kwargs)

    async def install(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("install")
        return await self._inner.install(*args, **kwargs)

    async def activate(self, *args: Any, **kwargs: Any) -> Any:
        self._armed("activate")
        return await self._inner.activate(*args, **kwargs)

    async def skill_rows(self, *args: Any, **kwargs: Any) -> Any:
        if self._skills is not None:
            return list(self._skills)
        return await self._inner.skill_rows(*args, **kwargs)


_STAGED_GREETER = SkillPanelRow(
    name="greeter",
    version="1.0.0",
    provider="claw_hub",
    signature="unverified",
    active=False,
)

_ENTRYPOINT = """\
import json, sys
args_path = sys.argv[sys.argv.index("--paa-args") + 1]
with open(args_path, encoding="utf-8") as fh:
    args = json.load(fh)
print(json.dumps({"greeting": "hello " + args.get("name", "world")}))
"""

_SKILL_MD = """\
---
name: greeter
description: Greets whoever is named in the arguments, in one short line.
version: 1.0.0
permissions: [PERM_SANDBOX_RUN]
input_schema: {"type": "object", "properties": {"name": {"type": "string"}}}
output_schema:
  type: object
  properties:
    greeting:
      type: string
  required: [greeting]
---
You are a greeter. Say hello to the named person.
"""


def _make_hub(root: Path) -> Path:
    """A Claw-Hub-shaped source directory (one greeter skill) for discovery."""
    skill_dir = root / "hub" / "greeter"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(_SKILL_MD, encoding="utf-8")
    (skill_dir / "main.py").write_text(_ENTRYPOINT, encoding="utf-8")
    return root / "hub"


# -- harness -----------------------------------------------------------------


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


def _proxied_wiring(
    ledger: LedgerStore, db: Database, paa_home: Path, tmp_path: Path
) -> tuple[ChatWiring, _FailService]:
    """Wiring whose chat service is an armable proxy from the start."""
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    proxy = _FailService(wiring.service)
    return dataclasses.replace(wiring, service=proxy), proxy


async def _wait_for_setup(app: ChatApp) -> None:
    """Let the default-screen session worker finish before Pilot teardown."""
    chat = app.chat_screen
    assert chat is not None
    await asyncio.wait_for(chat.workers.wait_for_complete(), timeout=_TIMEOUT_SECONDS)


def _system_notes(app: ChatApp) -> list[str]:
    """The chat stream's system lines — where every degrade must land."""
    chat = app.chat_screen
    return (
        [text for role, text in chat.stream.messages() if role == "system"]
        if chat is not None
        else []
    )


def _substrate_rows(app: ChatApp, where: str) -> list[dict[str, Any]]:
    """The journal's ui.substrate_error rows for one guarded site."""
    return [
        row
        for row in app.journal.ring
        if row["event"] == "ui.substrate_error" and row.get("where") == where
    ]


def _static_text(widget: Static) -> str:
    content = widget.content
    return content.plain if isinstance(content, Text) else str(content)


async def _wait_for_note(
    pilot: Any, app: ChatApp, fragment: str, what: str = "the degrade note"
) -> str:
    """Pump the pilot until a system note carries the fragment, then return it."""
    deadline = time.monotonic() + _TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        await pilot.pause()
        for note in _system_notes(app):
            if fragment in note:
                return note
    raise AssertionError(
        f"timed out waiting for {what} containing {fragment!r}; "
        f"notes so far: {_system_notes(app)!r}"
    )


async def _wait_for(predicate: Any, pilot: Any, what: str) -> None:
    """Pump the pilot until the predicate holds, or name what never did."""
    deadline = time.monotonic() + _TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        await pilot.pause()
        if predicate():
            return
    raise AssertionError(f"timed out waiting for {what}")


# -- memory snapshot doubles (the test_screens monkeypatch idiom) ------------


def _fact(name: str, *, confidence: float) -> Fact:
    from datetime import UTC, datetime

    return Fact(
        id=f"{name}-0000-0000-0000-000000000000",
        entity_id="entity",
        predicate="likes",
        object_value="the thing",
        domain="semantic",
        scope="personal",
        initial_confidence=confidence,
        confidence=confidence,
        importance=0.5,
        use_count=1,
        source_signal_id=None,
        provenance={},
        embedding_status="none",
        created_at=datetime(2024, 1, 2, tzinfo=UTC),
        last_queried_at=None,
    )


def _snapshot_with(facts: list[Fact]) -> Any:
    async def memory_snapshot(self: ChatApp) -> tuple[str, str, str, list[Fact]]:
        return ("facts 2", "funnel", "curator", facts)

    return memory_snapshot


def _snapshot_raising(self: ChatApp) -> Any:
    raise OSError("memory read gone")


# -- session lifecycle -------------------------------------------------------


async def test_setup_storage_failure_degrades_to_a_system_note(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """Startup storage failure: the TUI comes up honestly empty (site 1).

    The mount worker's ``create_session`` fails; the app must survive with a
    microcopy note (the plain surface's degrade, restated), a journal row on
    ``where="setup"``, no session, and a prompt that still takes keys.
    """
    wiring, proxy = _proxied_wiring(ledger, db, paa_home, tmp_path)
    proxy.arm("create_session", StorageError("ledger unreachable", substrate="ledger"))
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        note = await _wait_for_note(pilot, app, "storage error")
        assert "StorageError" in note

        assert app._exception is None
        assert app.session_id_or_none is None
        rows = _substrate_rows(app, "setup")
        assert rows, "no ui.substrate_error row for setup"
        assert rows[0]["kind"] == "storage"

        # The app is alive: the worker finished its session-None tail (focus
        # restored), and the prompt still takes keys.
        await _wait_for_setup(app)
        chat = app.chat_screen
        assert chat is not None
        chat.prompt.focus()
        await pilot.pause()
        await pilot.press("x")
        await pilot.pause()
        prompt = chat.query_one("#prompt", Input)
        assert prompt.value == "x"


async def test_switch_session_oserror_degrades_and_keeps_the_live_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A resume fold that raises OSError: microcopy, and the session stays (site 3).

    ``enter`` on the sessions list is consumed by the focused ListView's own
    select binding (its ``Selected`` message has no handler on this screen),
    so the switch is driven through the binding's action method — the same
    direct-action idiom the suite uses for ``app.action_show_memory()``.
    """
    wiring, proxy = _proxied_wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        live = app.session_id_or_none
        assert live is not None
        proxy.arm("resume_session", OSError("storage gone"))

        await pilot.press("ctrl+o")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SessionsScreen)
        listing = screen.query_one("#session-list", ListView)
        await _wait_for(lambda: len(listing.children) == 1, pilot, "the session card")
        # Highlight the card first: action_switch reads highlighted_child, and
        # `enter` is consumed by the focused ListView's select binding, so the
        # switch is driven through the binding's action method — the same
        # direct-action idiom the suite uses for ``app.action_show_memory()``.
        listing.index = 0
        await pilot.pause()

        await screen.action_switch()
        note = await _wait_for_note(pilot, app, "unexpected error")
        assert "OSError" in note

        assert app._exception is None
        rows = _substrate_rows(app, "switch")
        assert rows, "no ui.substrate_error row for switch"
        assert rows[0]["kind"] == "unknown"
        assert rows[0]["error"] == "OSError: storage gone"
        # The live session is exactly what it was, and the screen popped back.
        assert app.session_id_or_none == live
        assert isinstance(app.screen, ChatScreen)
        # Post-error keys still work: the prompt takes text.
        await pilot.press("y")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert chat.query_one("#prompt", Input).value == "y"


async def test_archive_session_failure_degrades_and_keeps_the_session(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """A failed ENDED append: microcopy, session still live, keys alive (site 4)."""
    wiring, proxy = _proxied_wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        live = app.session_id_or_none
        proxy.arm("end_session", OSError("ledger closed"))

        await pilot.press("ctrl+o")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, SessionsScreen)
        listing = screen.query_one("#session-list", ListView)
        await _wait_for(lambda: len(listing.children) == 1, pilot, "the session card")
        # Highlight the card first — what the operator's down-arrow does.
        listing.index = 0
        await pilot.pause()

        await pilot.press("a")
        note = await _wait_for_note(pilot, app, "unexpected error")
        assert "OSError" in note

        assert app._exception is None
        rows = _substrate_rows(app, "archive")
        assert rows, "no ui.substrate_error row for archive"
        # The session stays live and the screen re-renders its truth.
        assert app.session_id_or_none == live
        assert isinstance(app.screen, SessionsScreen)
        await _wait_for(lambda: len(listing.children) == 1, pilot, "the re-render")
        # Post-error keys still work: the refresh key runs.
        await pilot.press("r")
        await pilot.pause()
        assert app._exception is None


# -- the five screen refreshes ------------------------------------------------


async def test_sessions_refresh_failure_degrades_and_the_r_key_still_works(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """list_sessions raising on the mount: note + row, and ``r`` still runs (site 7)."""
    wiring, proxy = _proxied_wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        proxy.arm("list_sessions", OSError("fold gone"))

        await pilot.press("ctrl+o")
        await pilot.pause()
        assert isinstance(app.screen, SessionsScreen)
        await _wait_for_note(pilot, app, "unexpected error")

        assert app._exception is None
        assert _substrate_rows(app, "sessions")
        await pilot.press("r")
        await _wait_for(
            lambda: len(_substrate_rows(app, "sessions")) >= 2,
            pilot,
            "the r-key refresh degrade",
        )
        assert app._exception is None
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_memory_refresh_failure_keeps_the_previous_rows(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """memory_snapshot raising after a good render: stale-but-true rows (site 8)."""
    facts = [_fact("nine", confidence=0.5), _fact("twelve", confidence=0.6)]
    monkeypatch.setattr(ChatApp, "memory_snapshot", _snapshot_with(facts))
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        app.action_show_memory()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, MemoryScreen)
        table = screen.query_one("#fact-table", DataTable)
        await _wait_for(lambda: table.row_count == 2, pilot, "the fact rows")

        monkeypatch.setattr(ChatApp, "memory_snapshot", _snapshot_raising)
        await pilot.press("r")
        note = await _wait_for_note(pilot, app, "unexpected error")
        assert "OSError" in note

        assert app._exception is None
        assert _substrate_rows(app, "memory")
        # The failed refresh left the previous rows exactly as they were.
        assert table.row_count == 2
        assert len(screen._facts) == 2
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_ledger_refresh_failure_keeps_the_previous_cache(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """read_correlation raising after a good render: the cache is kept (site 9)."""
    wiring = _wiring(ledger, db, paa_home, tmp_path)
    ledger_proxy = _FailLedger(wiring.ledger)
    wiring = dataclasses.replace(wiring, ledger=ledger_proxy)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        app.action_show_ledger()
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, LedgerScreen)
        await _wait_for(lambda: screen._ledger_loaded, pilot, "the ledger snapshot")
        cache_before = screen._events_cache
        assert cache_before

        ledger_proxy.arm("read_correlation", OSError("ledger read gone"))
        # The filter input owns focus on mount and eats printable keys, so
        # ``r`` must be pressed the way the operator types it — after moving
        # focus off the filter (the table takes it).
        screen.query_one("#ledger-table", DataTable).focus()
        await pilot.pause()
        await pilot.press("r")
        note = await _wait_for_note(pilot, app, "unexpected error")
        assert "OSError" in note

        assert app._exception is None
        assert _substrate_rows(app, "ledger")
        # Stale-but-true: the previous snapshot is still rendered.
        assert screen._events_cache == cache_before
        assert screen._ledger_loaded
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_policy_refresh_failure_degrades_on_mount_and_on_r(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """session_record raising: the policy mount degrades, ``r`` still runs (site 10)."""
    wiring, proxy = _proxied_wiring(ledger, db, paa_home, tmp_path)
    app = ChatApp(wiring)
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        proxy.arm("session_record", OSError("record gone"))

        app.action_show_policy()
        await pilot.pause()
        assert isinstance(app.screen, PolicyScreen)
        await _wait_for_note(pilot, app, "unexpected error")

        assert app._exception is None
        assert _substrate_rows(app, "policy")
        await pilot.press("r")
        await _wait_for(
            lambda: len(_substrate_rows(app, "policy")) >= 2,
            pilot,
            "the r-key policy degrade",
        )
        assert app._exception is None
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_console_refresh_failure_degrades_on_mount_and_on_r(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """pipeline_rows raising on the console mount: note + row, ``r`` alive (site 11)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service)
    console_proxy.arm("pipeline_rows", OSError("registry scan gone"))
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        assert isinstance(app.screen, ConsoleScreen)
        await _wait_for_note(pilot, app, "unexpected error")

        assert app._exception is None
        assert _substrate_rows(app, "console")
        await pilot.press("r")
        await _wait_for(
            lambda: len(_substrate_rows(app, "console")) >= 2,
            pilot,
            "the r-key console degrade",
        )
        assert app._exception is None
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


# -- the console workers -------------------------------------------------------


async def test_conformance_oserror_degrades_on_the_status_line(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """run_conformance raising out of the ``c`` worker: ✗ + microcopy (site 12)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service)
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        table = screen.query_one("#console-pipelines", DataTable)
        await _wait_for(lambda: table.row_count > 0, pilot, "the registry panel")
        console_proxy.arm("run_conformance", OSError("scratch ledger gone"))

        await pilot.press("c")
        status = screen.query_one("#console-status", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(status),
            pilot,
            "the conformance degrade line",
        )
        assert _static_text(status).startswith("✗")

        assert app._exception is None
        rows = _substrate_rows(app, "conformance")
        assert rows, "no ui.substrate_error row for conformance"
        assert "OSError" in _system_notes(app)[-1]
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_fork_pipeline_valueerror_degrades_in_the_open_modal(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """fork_pipeline raising out of the ``f`` worker: the modal stays open (site 14)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service)
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        table = screen.query_one("#console-pipelines", DataTable)
        await _wait_for(lambda: table.row_count > 0, pilot, "the registry panel")
        console_proxy.arm("fork_pipeline", ValueError("overlay refused"))

        await pilot.press("f")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, ForkNameModal)
        name_input = modal.query_one("#fork-name", Input)
        name_input.focus()
        await pilot.pause()
        await pilot.press(*"my-fork")
        await pilot.press("enter")

        help_line = modal.query_one("#fork-help", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(help_line),
            pilot,
            "the fork degrade note in the modal",
        )
        assert "ValueError" in _static_text(help_line)

        assert app._exception is None
        assert _substrate_rows(app, "fork")
        assert app.screen is modal  # the modal stayed open for the retry
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ConsoleScreen)


async def test_fork_skill_oserror_degrades_on_the_status_line(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """fork_skill raising out of the skills-table ``f``: ✗ + microcopy (site 13)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service, skills=[_STAGED_GREETER])
    console_proxy.arm("fork_skill", OSError("skills dir gone"))
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        skills = screen.query_one("#console-skills", DataTable)
        await _wait_for(lambda: skills.row_count == 1, pilot, "the staged row")
        skills.focus()
        await pilot.pause()

        await pilot.press("f")
        status = screen.query_one("#console-status", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(status),
            pilot,
            "the fork_skill degrade line",
        )
        assert _static_text(status).startswith("✗")

        assert app._exception is None
        assert _substrate_rows(app, "fork_skill")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


async def test_discover_oserror_degrades_in_the_modal(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """discover raising out of the ``d`` worker: the modal stays open (site 15)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service)
    console_proxy.arm("discover", OSError("source walk gone"))
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        table = screen.query_one("#console-pipelines", DataTable)
        await _wait_for(lambda: table.row_count > 0, pilot, "the registry panel")

        await pilot.press("d")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, InstallSourceModal)
        source = modal.query_one("#install-source", Input)
        source.focus()
        await pilot.pause()
        await pilot.press(*str(tmp_path / "hub"))
        await pilot.press("enter")

        help_line = modal.query_one("#install-help", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(help_line),
            pilot,
            "the discover degrade note in the modal",
        )
        assert "OSError" in _static_text(help_line)

        assert app._exception is None
        assert _substrate_rows(app, "discover")
        assert app.screen is modal
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ConsoleScreen)


async def test_install_gated_oserror_degrades_and_releases_the_flag(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """install raising after the consent Enter: note in the modal, flag reset (site 17)."""
    hub = _make_hub(tmp_path)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service)
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        table = screen.query_one("#console-pipelines", DataTable)
        await _wait_for(lambda: table.row_count > 0, pilot, "the registry panel")

        await pilot.press("d")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, InstallSourceModal)
        source = modal.query_one("#install-source", Input)
        source.focus()
        await pilot.pause()
        await pilot.press(*str(hub))
        await pilot.press("enter")
        listing = modal.query_one("#install-found", ListView)
        await _wait_for(lambda: len(listing.children) == 1, pilot, "the candidate")
        await pilot.press("enter")  # review only — no install yet
        review = modal.query_one("#install-review", Static)
        await _wait_for(
            lambda: "SKILL: greeter" in _static_text(review),
            pilot,
            "the consent review",
        )

        console_proxy.arm("install", OSError("staging failed"))
        await pilot.press("enter")  # the explicit consent — install raises

        help_line = modal.query_one("#install-help", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(help_line),
            pilot,
            "the install degrade note in the modal",
        )
        assert "OSError" in _static_text(help_line)

        assert app._exception is None
        assert _substrate_rows(app, "install")
        # The modal stays open, and the finally released the install flag.
        assert app.screen is modal
        await _wait_for(lambda: not screen._installing, pilot, "the flag reset")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ConsoleScreen)


async def test_activate_oserror_degrades_on_the_status_line(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """activate raising out of the ``a`` worker: ✗ + microcopy (site 18)."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    console_proxy = _FailConsole(app.console_service, skills=[_STAGED_GREETER])
    console_proxy.arm("activate", OSError("activation failed"))
    app._console = console_proxy  # type: ignore[assignment]
    async with app.run_test() as pilot:
        await _wait_for_setup(app)
        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        skills = screen.query_one("#console-skills", DataTable)
        await _wait_for(lambda: skills.row_count == 1, pilot, "the staged row")
        skills.focus()
        await pilot.pause()

        await pilot.press("a")
        status = screen.query_one("#console-status", Static)
        await _wait_for(
            lambda: "unexpected error" in _static_text(status),
            pilot,
            "the activate degrade line",
        )
        assert _static_text(status).startswith("✗")

        assert app._exception is None
        assert _substrate_rows(app, "activate")
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, ChatScreen)


# -- the control ---------------------------------------------------------------


async def test_happy_path_writes_no_substrate_rows(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    """No exception anywhere: no ui.substrate_error rows, no error notes."""
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        await _wait_for_setup(app)

        await pilot.press("ctrl+o")
        await pilot.pause()
        listing = app.screen.query_one("#session-list", ListView)
        await _wait_for(lambda: len(listing.children) == 1, pilot, "the session card")
        await pilot.press("escape")
        await pilot.pause()

        await pilot.press("ctrl+b")
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, ConsoleScreen)
        table = screen.query_one("#console-pipelines", DataTable)
        await _wait_for(lambda: table.row_count > 0, pilot, "the registry panel")
        await pilot.press("escape")
        await pilot.pause()

        assert app._exception is None
        substrate = [row for row in app.journal.ring if row["event"] == "ui.substrate_error"]
        assert substrate == []
        notes = _system_notes(app)
        assert not any("unexpected error" in note or "storage error" in note for note in notes)
        # And the surface still answers keys.
        await pilot.press("x")
        await pilot.pause()
        chat = app.chat_screen
        assert chat is not None
        assert chat.query_one("#prompt", Input).value == "x"
