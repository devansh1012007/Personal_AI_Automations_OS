"""The chat journal's rotation contract: size decides, not the calendar.

Every chat app start constructs a :class:`Journal` over the same
``PAA_HOME/logs/chat.log``. Startup rotation is what makes the file
*rotated across runs* — but only when the last run actually crossed the
size budget: a force-free startup call rotated unconditionally, so four
restarts of four short sessions erased every generation no matter how
small they were (MEDIUM W3-A21).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.tui.chat import journal as journal_module
from paa.tui.chat.journal import Journal


@pytest.fixture
def tiny_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 64-byte budget so tests need not write 2 MiB."""
    monkeypatch.setattr(journal_module, "_MAX_BYTES", 64)


def test_startup_keeps_a_small_previous_log(tmp_path: Path) -> None:
    """A log under the budget survives a restart untouched, unrotated."""
    log = tmp_path / "logs" / "chat.log"
    log.parent.mkdir(parents=True)
    log.write_text('{"event": "tiny previous session"}\n', encoding="utf-8")

    Journal(log)  # the startup construction — must not rotate

    assert log.read_text(encoding="utf-8") == '{"event": "tiny previous session"}\n'
    assert not (tmp_path / "logs" / "chat.log.1").exists()


def test_startup_rotates_a_log_that_crossed_the_budget(
    tmp_path: Path, tiny_budget: None
) -> None:
    """A log at/over the budget is moved to .1 by the startup construction."""
    log = tmp_path / "logs" / "chat.log"
    big = "x" * 256
    log.parent.mkdir(parents=True)
    log.write_text(big, encoding="utf-8")

    Journal(log)

    assert not log.exists()  # the active generation was moved, not deleted
    first = tmp_path / "logs" / "chat.log.1"
    assert first.read_text(encoding="utf-8") == big


def test_appends_still_rotate_when_the_budget_is_crossed(
    tmp_path: Path, tiny_budget: None
) -> None:
    """The append-path rotation is unchanged: crossing the budget rotates."""
    log = tmp_path / "logs" / "chat.log"
    log.parent.mkdir(parents=True)
    chat_log = Journal(log)
    chat_log.log("first", small="row")  # under budget: no rotation
    assert log.exists()
    chat_log.log("big", payload="y" * 64)  # crosses the budget on append

    first = tmp_path / "logs" / "chat.log.1"
    assert first.exists()
    assert "first" in first.read_text(encoding="utf-8")
    assert "big" not in first.read_text(encoding="utf-8")
