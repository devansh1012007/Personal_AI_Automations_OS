"""The chat screens' data-derived behaviour, driven by the pilot.

The memory fact table's sort is the screen's headline feature (/memory —
"sortable facts"); its cells carry native values now, because Textual sorts
raw cell values and a stringified count ranks "9" above "10+" while a
``%m-%d`` string inverts across a year boundary and "never" sorts as the
most recently served (MEDIUM W3-A23).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from textual.widgets import DataTable, Input, Static

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings
from paa.core.types import EventType, PermissionMode
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import Fact
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import ChatApp
from paa.tui.chat.screens import (
    InstallSourceModal,
    LedgerScreen,
    MemoryScreen,
    SessionsScreen,
    _ServedAt,
)
from paa.tui.chat.wiring import ChatWiring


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


def _fact(
    name: str, *, confidence: float, use_count: int, served: datetime | None
) -> Fact:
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
        use_count=use_count,
        source_signal_id=None,
        provenance={},
        embedding_status="none",
        created_at=served or datetime(2023, 1, 1, tzinfo=UTC),
        last_queried_at=served,  # type: ignore[arg-type] — runtime NULLs exist
    )


def _snapshot_facts(facts: list[Fact]) -> Any:
    async def memory_snapshot(self: ChatApp) -> tuple[str, str, str, list[Fact]]:
        return (
            "facts 3 · hot 0 / cold 3 (tiers: —) · signals today 0 · quarantine 0",
            "funnel",
            "curator",
            facts,
        )

    return memory_snapshot


class TestServedAtCell:
    """The served cell itself: sortable by the moment, rendered short."""

    def test_never_sorts_as_the_least_recently_served(self) -> None:
        served_2023 = _ServedAt(datetime(2023, 6, 1, 12, 0, tzinfo=UTC))
        served_2024 = _ServedAt(datetime(2024, 6, 1, 12, 0, tzinfo=UTC))
        never = _ServedAt(None)
        assert never < served_2023 < served_2024
        assert not (served_2024 < served_2023)  # year boundaries included

    def test_labels_are_the_display_forms(self) -> None:
        assert _ServedAt(datetime(2024, 1, 2, 3, 4, tzinfo=UTC)).label == "01-02 03:04"
        assert _ServedAt(None).label == "never"


class TestMemoryTableSort:
    async def test_cited_served_and_conf_sort_on_real_values(
        self,
        paa_home: Path,
        db: Database,
        ledger: LedgerStore,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        facts = [
            _fact(
                "nine",
                confidence=0.5,
                use_count=9,
                served=datetime(2024, 1, 2, 3, 4, tzinfo=UTC),
            ),
            _fact(
                "twelve",
                confidence=0.6,
                use_count=12,
                served=datetime(2023, 1, 2, 3, 4, tzinfo=UTC),
            ),
            _fact("never-served", confidence=0.4, use_count=1, served=None),
        ]
        monkeypatch.setattr(ChatApp, "memory_snapshot", _snapshot_facts(facts))
        app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
        async with app.run_test() as pilot:
            app.action_show_memory()
            await pilot.pause()
            assert isinstance(app.screen, MemoryScreen)
            table = app.screen.query_one("#fact-table", DataTable)

            deadline = datetime.now(UTC).timestamp() + 10.0
            while table.row_count < 3 and datetime.now(UTC).timestamp() < deadline:
                await pilot.pause()
            assert table.row_count == 3

            # Initial sort — confidence descending (floats, not strings).
            assert [table.get_row_at(i)[2] for i in range(3)] == [0.6, 0.5, 0.4]

            # `s` once — served descending: 2024, then 2023, "never" last.
            await pilot.press("s")
            await pilot.pause()
            served_cells = [table.get_row_at(i)[4] for i in range(3)]
            assert isinstance(served_cells[0], _ServedAt)
            assert [cell.label for cell in served_cells] == [
                "01-02 03:04",
                "01-02 03:04",
                "never",
            ]

            # `s` again — cited descending: 12 ranks ABOVE 9 (the string
            # sort put "9" first).
            await pilot.press("s")
            await pilot.pause()
            assert [table.get_row_at(i)[3] for i in range(3)] == [12, 9, 1]


async def test_skill_install_modal_tracks_review_for_one_candidate_only(
    paa_home: Path, db: Database, ledger: LedgerStore, tmp_path: Path
) -> None:
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    modal = InstallSourceModal(
        on_source=lambda *_args: None,
        on_install=lambda *_args: None,
    )
    async with app.run_test() as pilot:
        app.push_screen(modal)
        await pilot.pause()
        await modal.show_results(["first skill", "second skill"])
        assert not modal.is_reviewed(0)
        modal.review_candidate(
            0, "first skill trust metadata", confirmation_phrase="INSTALL UNVERIFIED first skill"
        )
        assert modal.is_reviewed(0)
        assert not modal.is_reviewed(1)
        modal.review_candidate(
            1, "second skill trust metadata", confirmation_phrase="INSTALL UNVERIFIED second skill"
        )
        assert modal.is_reviewed(1)
        assert not modal.is_reviewed(0)


def test_sessions_screen_does_not_advertise_an_unimplemented_fork_action() -> None:
    bindings = {binding.key for binding in SessionsScreen.BINDINGS}
    assert "f" not in bindings
    assert not hasattr(SessionsScreen, "action_fork")


# ---------------------------------------------------------------------------
# Issue #125: the ledger screen's fill is bounded, honestly. The filter runs
# over the whole cached lineage, but the table shows only the newest
# DISPLAY_CAP matching rows plus one trailing row that says exactly how many
# older matching rows are hidden — the badge keeps the true total.
# ---------------------------------------------------------------------------


#: Events per fake lineage: enough that the DISPLAY_CAP (1_000) bites, and
#: two kinds so the needle has something real to select — 5 recall events is
#: a below-cap match set (no honest row needed), 4_000 turn events make the
#: uncapped view 4_000-deep.
_LEDGER_TURNS = 4_000
_LEDGER_RECALLS = 5


def _fake_event(version: int, kind: EventType) -> LedgerEvent:
    """A persisted-shaped ledger row; state_version is the sort key."""
    return LedgerEvent(
        correlation_id=uuid.uuid4(),
        event_type=kind,
        state_version=version,
        discriminator=f"row-{version}",
        event_hash=f"{version:064x}",
        recorded_at=datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC),
    )


def _fake_lineage() -> list[LedgerEvent]:
    """Newest-deepest lineage: recall events first, then turn events."""
    events = [
        _fake_event(i, EventType.MEMORY_RECALL_CONSULTED)
        for i in range(1, _LEDGER_RECALLS + 1)
    ]
    events += [
        _fake_event(_LEDGER_RECALLS + i, EventType.CHAT_TURN_PROPOSED)
        for i in range(1, _LEDGER_TURNS + 1)
    ]
    return events


def _badge_text(screen: LedgerScreen) -> str:
    content = screen.query_one("#chain-badge", Static).content
    return content.plain if hasattr(content, "plain") else str(content)


async def _open_ledger(
    app: ChatApp, pilot: Any
) -> tuple[LedgerScreen, DataTable]:
    """Wait for the session, then open the ledger and await its capped fill.

    The session first: the ledger's no-session branch is a one-shot render
    (nothing re-renders it later), so opening before the ChatScreen's mount
    worker has created the session would pin the "no session yet" view.
    """
    deadline = datetime.now(UTC).timestamp() + 10.0
    while app.session_id_or_none is None and datetime.now(UTC).timestamp() < deadline:
        await pilot.pause()
    app.action_show_ledger()
    await pilot.pause()
    screen = app.screen
    assert isinstance(screen, LedgerScreen)
    table = screen.query_one("#ledger-table", DataTable)
    deadline = datetime.now(UTC).timestamp() + 10.0
    while table.row_count < screen.DISPLAY_CAP and datetime.now(UTC).timestamp() < deadline:
        await pilot.pause()
    return screen, table


async def test_the_ledger_fill_is_capped_to_the_newest_matching_rows(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Issue #125: O(cap) fill on the event loop, newest rows kept, honest tail.

    Pre-fix the fill added every matching row synchronously — a
    multi-thousand-event session stalled the loop per open/refresh/keystroke;
    post-fix the table holds the cap plus one row that says exactly how many
    older matching rows are hidden, the newest event is the last data row,
    and the badge keeps the truthful total.
    """
    events = _fake_lineage()
    reads = {"count": 0}

    async def session_events(self: ChatApp) -> list[LedgerEvent]:
        reads["count"] += 1
        return events

    async def verify_chain(self: ChatApp) -> tuple[bool, list[str]]:
        return (True, [])

    monkeypatch.setattr(ChatApp, "session_events", session_events)
    monkeypatch.setattr(ChatApp, "verify_chain", verify_chain)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        screen, table = await _open_ledger(app, pilot)
        cap = screen.DISPLAY_CAP

        # cap data rows + the one honest row, never the whole lineage.
        assert table.row_count == cap + 1
        # The newest matching event is the last DATA row (ledger order is
        # oldest first, so the cap keeps the tail).
        assert table.get_row_at(cap - 1)[0] == str(len(events))
        # The honest row names the exact hidden count and the way out.
        honest = table.get_row_at(cap)[1]
        assert f"{len(events) - cap} older matching events not shown" in str(honest)
        assert "press r" in str(honest)
        # The badge never lies about the lineage size.
        assert f"{len(events)} events" in _badge_text(screen)

        # `r` re-reads the cache (the operator's way past the cap) and the
        # re-render is bounded by the cap again. The refresh action is
        # driven directly — with the filter input focused a literal ``r``
        # keystroke types into the filter instead of reaching the binding.
        reads["count"] = 0
        await screen.action_refresh()
        deadline = datetime.now(UTC).timestamp() + 10.0
        while reads["count"] < 1 and datetime.now(UTC).timestamp() < deadline:
            await pilot.pause()
        assert reads["count"] == 1
        assert table.row_count == cap + 1


async def test_the_ledger_filter_scans_the_whole_cache_but_displays_the_cap(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The needle selects over the full cached lineage, never a window.

    A below-cap match set renders every row and no honest row; a needle
    that matches nothing renders nothing (the filter itself is complete —
    capping the *display* must not quietly drop matches from the count).
    """
    events = _fake_lineage()

    async def session_events(self: ChatApp) -> list[LedgerEvent]:
        return events

    async def verify_chain(self: ChatApp) -> tuple[bool, list[str]]:
        return (True, [])

    monkeypatch.setattr(ChatApp, "session_events", session_events)
    monkeypatch.setattr(ChatApp, "verify_chain", verify_chain)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        screen, table = await _open_ledger(app, pilot)
        cap = screen.DISPLAY_CAP

        # All recall events, matched from the whole cache — under the cap,
        # so every match renders and the honest row is not needed. A pause
        # after each value set lets the spawned debounce worker reach its
        # first await before the next exclusive spawn cancels it (cancelling
        # an unstarted worker leaves an un-awaited coroutine warning behind).
        screen.query_one("#ledger-filter", Input).value = "MEMORY_RECALL"
        await pilot.pause()
        screen._render_filtered_events()
        assert table.row_count == _LEDGER_RECALLS
        assert "older matching events not shown" not in str(
            table.get_row_at(_LEDGER_RECALLS - 1)[1]
        )

        # A needle matching nothing renders nothing and hides nothing.
        screen.query_one("#ledger-filter", Input).value = "no such kind"
        await pilot.pause()
        screen._render_filtered_events()
        assert table.row_count == 0

        # The turn needle matches 4_000 rows from the whole cache: the
        # display is capped, the honest row counts the hidden matches.
        screen.query_one("#ledger-filter", Input).value = "CHAT_TURN"
        await pilot.pause()
        screen._render_filtered_events()
        assert table.row_count == cap + 1
        assert f"{_LEDGER_TURNS - cap} older matching events not shown" in str(
            table.get_row_at(cap)[1]
        )


async def test_a_filter_keystroke_burst_renders_once_with_bounded_work(
    paa_home: Path,
    db: Database,
    ledger: LedgerStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One debounced render per keystroke burst, and that render is capped.

    The debounce itself is the PR #66 behavior; what this pins for #125 is
    the *bounded work per render* — three keystrokes inside the 0.18 s
    debounce window produce exactly one re-render whose fill is the cap
    plus the honest row, not one full-lineage pass per keystroke.
    """
    events = _fake_lineage()
    renders = {"count": 0}
    original_render = LedgerScreen._render_filtered_events

    def counted_render(self: LedgerScreen) -> None:
        renders["count"] += 1
        original_render(self)

    async def session_events(self: ChatApp) -> list[LedgerEvent]:
        return events

    async def verify_chain(self: ChatApp) -> tuple[bool, list[str]]:
        return (True, [])

    monkeypatch.setattr(ChatApp, "session_events", session_events)
    monkeypatch.setattr(ChatApp, "verify_chain", verify_chain)
    app = ChatApp(_wiring(ledger, db, paa_home, tmp_path))
    async with app.run_test() as pilot:
        screen, table = await _open_ledger(app, pilot)
        screen.query_one("#ledger-filter", Input).focus()
        monkeypatch.setattr(LedgerScreen, "_render_filtered_events", counted_render)
        renders["count"] = 0

        # 4 keystrokes inside one debounce window — a pause between keys so
        # each worker's coroutine starts before the next exclusive spawn
        # cancels it mid-sleep (cancelling an unstarted coroutine leaves a
        # RuntimeWarning behind; the burst itself is what we pin).
        for key in "chat":
            await pilot.press(key)
            await pilot.pause()
        await asyncio.sleep(0.4)  # past the 0.18 s debounce
        await pilot.pause()

        assert renders["count"] == 1
        assert table.row_count == screen.DISPLAY_CAP + 1
