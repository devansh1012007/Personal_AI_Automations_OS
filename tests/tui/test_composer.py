"""The multiline composer and the ``//`` escape (#121)."""

from typing import Any

import pytest
from textual.app import App, ComposeResult

from paa.tui.chat.app import ChatApp
from paa.tui.chat.composer import Composer


class _Harness(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.submitted: list[str] = []

    def compose(self) -> ComposeResult:
        yield Composer(id="prompt")

    def on_composer_submitted(self, event: Composer.Submitted) -> None:
        self.submitted.append(event.value)


@pytest.mark.parametrize("key", ["ctrl+j", "shift+enter", "alt+enter"])
async def test_newline_keys_do_not_submit_and_enter_does(key: str) -> None:
    app = _Harness()
    async with app.run_test() as pilot:
        composer = app.query_one(Composer)
        composer.focus()
        await pilot.press("a", key, "b")
        assert app.submitted == []
        await pilot.press("enter")
        await pilot.pause()
        assert app.submitted == ["a\nb"]


async def test_a_multiline_value_survives_round_trip() -> None:
    app = _Harness()
    async with app.run_test():
        composer = app.query_one(Composer)
        composer.value = "def f():\n    return 1"
        assert composer.value == "def f():\n    return 1"


@pytest.mark.parametrize(
    ("typed", "sent"),
    [("//etc/hosts", "/etc/hosts"), ("  //x\n  y", "  /x\n  y")],
)
async def test_double_slash_sends_a_literal_slash(
    monkeypatch: pytest.MonkeyPatch, typed: str, sent: str
) -> None:
    seen: list[str] = []

    async def fake_send(self: Any, text: str) -> None:
        seen.append(text)

    monkeypatch.setattr(ChatApp, "send_turn", fake_send)
    await ChatApp.handle_input(object.__new__(ChatApp), typed)
    assert seen == [sent]
