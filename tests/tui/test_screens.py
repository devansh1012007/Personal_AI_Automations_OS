"""The chat screens' data-derived behaviour, driven by the pilot.

The memory fact table's sort is the screen's headline feature (/memory —
"sortable facts"); its cells carry native values now, because Textual sorts
raw cell values and a stringified count ranks "9" above "10+" while a
``%m-%d`` string inverts across a year boundary and "never" sorts as the
most recently served (MEDIUM W3-A23).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from textual.widgets import DataTable

from paa.chat.loop import EchoChatModel
from paa.config import ChatSettings
from paa.core.types import PermissionMode
from paa.ledger.store import LedgerStore
from paa.memory.creator import MemoryCreator
from paa.memory.facts import Fact
from paa.storage.coldlake.cas import ContentAddressedStore
from paa.storage.coldlake.signals import SignalRepository
from paa.storage.relational.database import Database
from paa.tui.chat.app import ChatApp
from paa.tui.chat.screens import ConsoleScreen, MemoryScreen, SessionsScreen, _ServedAt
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


def test_skill_install_modal_tracks_review_for_one_candidate_only() -> None:
    """Review authorization is scoped to the candidate selected by the console."""
    screen = ConsoleScreen()

    def discovered(name: str) -> SimpleNamespace:
        contract = SimpleNamespace(
            skill_name=name,
            version="1.0.0",
            required_permissions=["PERM_SANDBOX_RUN"],
            invocation=SimpleNamespace(entrypoint_file="main.py"),
        )
        return SimpleNamespace(
            contract=contract,
            source=f"/sources/{name}",
            skill_dir=f"/sources/{name}/{name}",
        )

    screen._discovered = [discovered("first skill"), discovered("second skill")]
    notes: list[str] = []
    modal = SimpleNamespace(note=notes.append)

    # First Enter reviews the first candidate but does not authorize install.
    screen._install_requested(modal, 0)
    assert screen._pending_install_index == 0
    assert "REVIEW: first skill v1.0.0" in notes[-1]
    assert "Requested permissions: PERM_SANDBOX_RUN" in notes[-1]
    assert "Signature: UNVERIFIED" in notes[-1]

    # Changing the selection moves the pending review to the second candidate.
    # It cannot reuse the first candidate's authorization.
    screen._install_requested(modal, 1)
    assert screen._pending_install_index == 1
    assert "REVIEW: second skill v1.0.0" in notes[-1]


def test_sessions_screen_does_not_advertise_an_unimplemented_fork_action() -> None:
    bindings = {binding.key for binding in SessionsScreen.BINDINGS}
    assert "f" not in bindings
    assert not hasattr(SessionsScreen, "action_fork")
