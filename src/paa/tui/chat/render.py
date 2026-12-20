"""Text shaping shared by both chat surfaces — importable without Textual.

The TUI widgets (:mod:`paa.tui.chat.widgets`) and the plain loop
(:mod:`paa.tui.chat.plain`) shape hostile text and format the same numbers.
This module is where the shared half lives, deliberately free of any Textual
import so ``paa chat --plain`` works with the ``[tui]`` extra not installed
(the package docstring states the rule: this package is the only place in the
tree that imports Textual, and :mod:`paa.tui.chat.plain` never does).

Input robustness (spec §3.2 "input fuzz: unicode, CJK, ANSI injection on the
renderer"): every text that enters a rendered surface passes through
:func:`sanitize`, which strips ANSI escape sequences and control characters.
Textual renders Segments rather than passthrough bytes and a plain terminal
ignores nothing, but user text is hostile input and is neutralised at the
door anyway on both surfaces.
"""

from __future__ import annotations

from typing import Final

__all__ = ["MAX_TEXT_CHARS", "AnsiSanitizer", "fmt_tokens", "sanitize"]

#: One message is bounded on the screen: the ledger and the cold lake keep
#: the full text, the render surface shows a bounded prefix so one
#: pathological paste cannot stall the render loop.
MAX_TEXT_CHARS: Final = 100_000

class AnsiSanitizer:
    """Incremental parser that consumes terminal escape/control sequences."""

    def __init__(self) -> None:
        self._state = "normal"
        self._emitted_chars = 0

    def feed(self, chunk: str) -> str:
        """Return bounded safe text while retaining incomplete escape state."""
        if self._emitted_chars >= MAX_TEXT_CHARS:
            return ""
        out: list[str] = []
        for char in chunk:
            if self._emitted_chars + len(out) >= MAX_TEXT_CHARS:
                break
            code = ord(char)
            state = self._state
            if state == "normal":
                if char == "\x1b":
                    self._state = "esc"
                elif char == "\x9b":
                    self._state = "csi"
                elif char in ("\x9d", "\x90", "\x98", "\x9e", "\x9f"):
                    self._state = "string"
                elif char == "\x9c" or 0x80 <= code <= 0x9F:
                    continue
                elif code < 0x20 or code == 0x7F:
                    if char in ("\n", "\t"):
                        out.append(char)
                else:
                    out.append(char)
            elif state == "esc":
                if char == "[":
                    self._state = "csi"
                elif char == "]" or char in ("P", "X", "^", "_"):
                    self._state = "string"
                elif 0x20 <= code <= 0x2F:
                    self._state = "esc_intermediate"
                else:
                    self._state = "normal"
            elif state == "esc_intermediate":
                if 0x30 <= code <= 0x7E or not 0x20 <= code <= 0x2F:
                    self._state = "normal"
            elif state == "csi":
                if char == "\x1b":
                    self._state = "esc"
                elif 0x40 <= code <= 0x7E or char == "\x9c":
                    self._state = "normal"
            elif state == "string":
                if char in ("\x07", "\x9c"):
                    self._state = "normal"
                elif char == "\x1b":
                    self._state = "string_esc"
            elif state == "string_esc":
                if char == "\\" or char in ("\x07", "\x9c"):
                    self._state = "normal"
                elif char != "\x1b":
                    self._state = "string"
        result = "".join(out)
        self._emitted_chars += len(result)
        return result

    def finish(self) -> None:
        """Discard any unterminated escape sequence at stream end."""
        self._state = "normal"


def sanitize(text: str) -> str:
    """Strip terminal controls from a complete string."""
    return AnsiSanitizer().feed(text)[:MAX_TEXT_CHARS]


def fmt_tokens(value: int) -> str:
    """``2300`` → ``2.3k``, ``870`` → ``870``. The gauge's number format."""
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)
