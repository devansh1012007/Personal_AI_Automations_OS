"""The multiline chat composer (#121)."""

from __future__ import annotations

from typing import Any, Final

from textual import events
from textual.message import Message
from textual.widgets import Static, TextArea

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
        self._slash_commands: tuple[str, ...] = ()
        self._slash_matches: tuple[str, ...] = ()

    def set_slash_commands(self, commands: tuple[str, ...]) -> None:
        """Set the command vocabulary used by the inline completion row."""
        self._slash_commands = tuple(sorted(commands))
        self.refresh_suggestions()

    def refresh_suggestions(self) -> tuple[str, ...]:
        """Refresh and return slash matches for the current prompt value."""
        text = self.text.lstrip()
        if not text.startswith("/") or text.startswith("//") or " " in text or "\n" in text:
            self._slash_matches = ()
        else:
            self._slash_matches = tuple(
                command for command in self._slash_commands if command.startswith(text)
            )
        return self._slash_matches

    def accept_slash_completion(self) -> bool:
        """Insert the first matching slash command, returning whether it changed text."""
        matches = self.refresh_suggestions()
        if not matches:
            return False
        self.value = matches[0] + " "
        return True

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, text: str) -> None:
        self.text = text
        self.move_cursor(self.document.end)

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "tab" and self.accept_slash_completion():
            event.stop()
            event.prevent_default()
        elif event.key == "enter":
            event.stop()
            event.prevent_default()
            self.post_message(self.Submitted(self, self.text))
        elif event.key in NEWLINE_KEYS:
            event.stop()
            event.prevent_default()
            self.insert("\n")
        else:
            await super()._on_key(event)


class SlashSuggestionBar(Static):
    """A compact, keyboard-first hint row for slash commands."""

    DEFAULT_CSS = """
    SlashSuggestionBar {
        height: 1;
        padding: 0 1;
        color: $text-muted;
        background: $panel;
        display: none;
    }
    SlashSuggestionBar.visible { display: block; }
    """

    def show_matches(self, matches: tuple[str, ...]) -> None:
        """Render at most six matches and hide the row when there are none."""
        if not matches:
            self.remove_class("visible")
            self.update("")
            return
        shown = matches[:6]
        suffix = f"  +{len(matches) - len(shown)} more" if len(matches) > len(shown) else ""
        self.update("  ".join(f"[bold]{name}[/bold]" for name in shown) + suffix)
        self.add_class("visible")
