"""Text shaping shared by both chat surfaces — importable without Textual.

The TUI widgets (:mod:`paa.tui.chat.widgets`) and the plain loop
(:mod:`paa.tui.chat.plain`) shape hostile text and format the same numbers.
This module is deliberately free of any Textual import so `paa chat --plain`
works with the `[tui]` extra not installed.

Streaming sanitization is stateful: arbitrary provider chunk boundaries must
not split an escape sequence into printable fragments.
"""

from __future__ import annotations

from typing import Final

__all__ = ["MAX_TEXT_CHARS", "AnsiSanitizer", "TerminalSanitizer", "fmt_tokens", "sanitize"]

MAX_TEXT_CHARS: Final = 100_000


class TerminalSanitizer:
    """Incrementally remove terminal control sequences from untrusted text.

    CSI, OSC, DCS/SOS/PM/APC, two-byte ESC sequences and C1 controls are
    consumed across calls to :meth:`feed`. Newline and tab are retained;
    carriage return and other C0 controls are removed. Incomplete sequences
    are discarded when the stream ends (the caller simply drops this parser).
    """

    __slots__ = ("_emitted", "_state", "_string_kind")

    def __init__(self) -> None:
        self._state = "normal"
        self._string_kind = "string"
        self._emitted = 0

    def feed(self, chunk: str) -> str:
        """Return safe printable text from the next stream chunk."""
        output: list[str] = []

        def emit(char: str) -> None:
            if self._emitted < MAX_TEXT_CHARS:
                output.append(char)
                self._emitted += 1

        for char in chunk:
            code = ord(char)
            state = self._state

            if state == "normal":
                if char == "\x1b":
                    self._state = "escape"
                elif code == 0x9B:
                    self._state = "csi"
                elif code == 0x9D:
                    self._string_kind = "osc"
                    self._state = "osc"
                elif code in {0x90, 0x98, 0x9E, 0x9F}:
                    self._string_kind = "string"
                    self._state = "string"
                elif code == 0x9C or code == 0x7F or 0x80 <= code <= 0x9F:
                    continue
                elif code < 0x20:
                    if char in {"\n", "\t"}:
                        emit(char)
                else:
                    emit(char)
                continue

            if state == "escape":
                if char == "[":
                    self._state = "csi"
                elif char == "]":
                    self._string_kind = "osc"
                    self._state = "osc"
                elif char in {"P", "X", "^", "_"}:
                    self._string_kind = "string"
                    self._state = "string"
                elif 0x20 <= code <= 0x2F:
                    self._state = "escape_intermediate"
                else:
                    # Complete two-byte escape, nested ESC, or invalid byte.
                    self._state = "escape" if char == "\x1b" else "normal"
                continue

            if state == "escape_intermediate":
                if 0x30 <= code <= 0x7E:
                    self._state = "normal"
                elif 0x20 <= code <= 0x2F:
                    continue
                else:
                    self._state = "escape" if char == "\x1b" else "normal"
                continue

            if state == "csi":
                if 0x40 <= code <= 0x7E or code == 0x9C:
                    self._state = "normal"
                elif char == "\x1b":
                    self._state = "escape"
                continue

            if state in {"osc", "string"}:
                if (state == "osc" and char == "\x07") or code == 0x9C:
                    self._state = "normal"
                elif char == "\x1b":
                    self._state = "string_escape"
                continue

            # OSC/DCS/SOS/PM/APC strings terminate on ESC backslash.
            if state == "string_escape":
                if char == "\\":
                    self._state = "normal"
                elif char == "\x1b":
                    self._state = "string_escape"
                else:
                    self._state = self._string_kind

        return "".join(output)

    def finish(self) -> None:
        """Discard any unterminated terminal control sequence at stream end."""
        self._state = "normal"
        self._string_kind = "string"


# Backward-compatible public name retained for existing callers.
AnsiSanitizer = TerminalSanitizer


def sanitize(text: str) -> str:
    """Sanitize one complete value (use TerminalSanitizer for streaming)."""
    return TerminalSanitizer().feed(text)


def fmt_tokens(value: int) -> str:
    """`2300` → `2.3k`, `870` → `870`. The gauge's number format."""
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)
