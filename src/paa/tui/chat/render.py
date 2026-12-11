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

import re
from typing import Final

__all__ = ["MAX_TEXT_CHARS", "fmt_tokens", "sanitize"]

#: One message is bounded on the screen: the ledger and the cold lake keep
#: the full text, the render surface shows a bounded prefix so one
#: pathological paste cannot stall the render loop.
MAX_TEXT_CHARS: Final = 100_000

#: ANSI CSI/OSC escapes and C0 controls except newline/tab. The CSI
#: parameter class includes ``:`` (ITU T.516 colon-separated SGR
#: sub-parameters, e.g. ``\x1b[38:2::255:0:0m``) and the ``<``/``=``/``>``
#: private-mode prefixes, so none of those survive as bracket junk.
_ANSI_RE: Final = re.compile(
    r"\x1b\[[<=>]?[0-9;:?]*[ -/]*[@-~]"  # CSI … final byte
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"  # OSC … BEL/ST (unterminated too)
    r"|\x1b[@-Z\\-_]"  # two-byte escapes
)
#: C0 controls except newline (0x0A) and tab (0x09). Carriage return (0x0D)
#: is stripped like the rest: the plain surface writes sanitized text raw to
#: the terminal, where a CR would rewrite the current line — hostile text
#: could forge prompts and system notes over the streamed reply. ``\r\n``
#: degrades to ``\n``, which passes through anyway.
_CTRL_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0d\x0e-\x1f\x7f]")


def sanitize(text: str) -> str:
    """Neutralise ANSI escapes and control characters in user-visible text.

    Newlines and tabs pass through (real content); everything a terminal
    would *execute* rather than *display* is dropped in place. A NUL byte
    is an ordinary control byte here — dropped in place like the rest of
    the C0 range, so the text after it still renders; the C-string
    truncation reading would discard the tail, which is not what a
    renderer should do with hostile input.
    """
    return _CTRL_RE.sub("", _ANSI_RE.sub("", text))[:MAX_TEXT_CHARS]


def fmt_tokens(value: int) -> str:
    """``2300`` → ``2.3k``, ``870`` → ``870``. The gauge's number format."""
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)
