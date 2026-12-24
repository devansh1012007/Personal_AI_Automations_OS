"""The multiline chat composer (#121)."""

from __future__ import annotations

from typing import Any, Final

from textual import events
from textual.message import Message
from textual.widgets import TextArea

#: Shift+Enter is only distinguishable on some terminals; Ctrl+J works everywhere.
NEWLINE_KEYS: Final[frozenset[str]] = frozenset({"shift+enter", "alt+enter", "ctrl+j"})


class Composer(TextArea):
    """A TextArea that submits on Enter and keeps pasted newlines."""

    class Submitted(Message):
        def __init__(self, composer: Composer, value: str) -> None:
            super().__init__()
            self.composer = composer
            self.value = value

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(show_line_numbers=False, soft_wrap=True, **kwargs)

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, text: str) -> None:
        self.text = text
        self.move_cursor(self.document.end)

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.stop()
            event.prevent_default()
            self.post_message(self.Submitted(self, self.text))
        elif event.key in NEWLINE_KEYS:
            event.stop()
            event.prevent_default()
            self.insert("\n")
        else:
            await super()._on_key(event)
