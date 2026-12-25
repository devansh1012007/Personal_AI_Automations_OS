"""Text shaping shared by both chat surfaces — importable without Textual.

The TUI widgets (:mod:`paa.tui.chat.widgets`) and the plain loop
(:mod:`paa.tui.chat.plain`) shape hostile text and format the same numbers.
This module is deliberately free of any Textual import so `paa chat --plain`
works with the `[tui]` extra not installed.

Display-cell truncation (issue #122) lives here for the same reason: it is
the one measurement both surfaces truncate statements through, so the
bound and the helper cannot drift between them the way the codepoint slice
on the plain side did. Rich is a core dependency, so ``rich.cells`` imports
fine on every install shape.

Streaming sanitization is stateful: arbitrary provider chunk boundaries must
not split an escape sequence into printable fragments.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final

from rich.cells import cell_len, set_cell_size

__all__ = [
    "MAX_TEXT_CHARS",
    "RAIL_STATEMENT_WIDTH",
    "AnsiSanitizer",
    "TerminalSanitizer",
    "fmt_tokens",
    "sanitize",
    "tools_note",
    "truncate_cells",
]

MAX_TEXT_CHARS: Final = 100_000

#: The memory rail's statement bound, in display cells. Both surfaces
#: truncate rail statements at this number through :func:`truncate_cells` —
#: the TUI's ``MemoryRail`` and the plain loop's rail — so a wide-glyph
#: statement abbreviates identically on both (issue #122: the plain side
#: used to slice by codepoints and render CJK statements at twice this
#: bound, which is what "both surfaces abbreviate the same fact the same
#: way" had silently stopped meaning).
RAIL_STATEMENT_WIDTH: Final = 34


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


def tools_note(
    skill_calls: Sequence[str],
    skill_outcomes: Sequence[tuple[str, str]],
    *,
    completed: bool,
) -> str:
    """The tools segment both status lines render (issue #64).

    A turn that ran tools must say so in the post-turn status line, with
    per-call status where the turn knows it: a completed turn renders
    ``tools 2 (greeter, echo: failed)`` — only the failed calls carry the
    suffix, a succeeded call is the default — and a failed turn renders
    ``tools 1 attempted (greeter)`` because a refusal raises out of the
    dispatch: the call was attempted, its outcome is the turn's failure.
    No calls, no segment (the line stays byte-identical to the pre-#64
    turn that used no tools).

    Both surfaces shape this one string through this one helper so the TUI
    system line and the plain ``/details`` line cannot disagree about what
    a tool-using turn looks like — the same single-oracle rule
    :func:`truncate_cells` states for rail statements.
    """
    if not skill_calls:
        return ""
    names = ", ".join(skill_calls)
    if completed:
        flagged = [
            f"{name}: {outcome}" if outcome != "completed" else name
            for name, outcome in skill_outcomes
        ]
        # Outcomes cover only the calls that returned; an attempted call
        # whose dispatch raised is the turn's failure, named by the
        # attempted spelling below when the whole turn failed.
        listed = ", ".join(flagged) if flagged else names
        return f" · tools {len(skill_calls)} ({listed})"
    return f" · tools {len(skill_calls)} attempted ({names})"


def truncate_cells(value: str, width: int) -> str:
    """Truncate at terminal-cell boundaries, reserving one cell for an ellipsis.

    This is the one display-cell measurement both chat surfaces truncate
    statements through (the rail bound :data:`RAIL_STATEMENT_WIDTH`, the
    /memory and modal previews' 60). Rich's wcwidth-derived tables are the
    oracle the rest of the surfaces already measure with — the TUI's row
    bound and Rich's own wrapping — so a CJK or emoji statement (one
    codepoint, two cells) is cut by the width it *renders at*, not the
    characters it counts. One measurement function everywhere is the
    single-oracle rule; two copies is how the plain side drifted.

    ``width <= 0`` collapses to the empty string; a value already within
    the bound is returned unchanged; otherwise the cut lands on a cell
    boundary at ``width - 1`` cells and the ellipsis takes the last cell,
    so the result never exceeds ``width`` cells. Newlines are the callers'
    business — both rail surfaces flatten them first (:meth:`PlainChat
    ._print_rail`, ``MemoryRail.set_consulted``) — this helper only
    measures and cuts.
    """
    if width <= 0:
        return ""
    if cell_len(value) <= width:
        return value
    return set_cell_size(value, width - 1).rstrip() + "…"
