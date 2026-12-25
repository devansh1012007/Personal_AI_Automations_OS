"""The chat widgets: message stream, memory rail, budget gauge, header, cards.

The performance-critical piece is :class:`MessageStream` — the whole
conversation lives in **one** widget, never one widget per message (spec
§3.2: "virtualized list; do not mount every message forever"). Line *counts*
are computed once per block; rendered strips are computed on demand and
cached, so scrolling renders only the visible rows and a 10k-turn session
scrolls at the same speed as a 10-turn one. The prefix-sum mapping from
scroll line to block line is only correct because counts and strips come
from the same wrap — the two never disagree.

Input robustness (spec §3.2 "input fuzz: unicode, CJK, ANSI injection on the
renderer"): every *full-text* entry point (:meth:`~MessageStream.append_message`,
:meth:`~MessageStream.update_streaming`, :meth:`~MessageStream.finalize_streaming`,
:meth:`~MessageStream.system_line`, :meth:`~MessageStream.load_history`) passes its
text through :func:`sanitize`, which strips ANSI escape sequences and control
characters. Textual renders Segments rather than passthrough bytes, but user
text is hostile input and is neutralised at the door anyway. The one
append-only entry point, :meth:`MessageStream.append_streaming`, receives
suffixes the *app* has already neutralised through its per-turn
:class:`~paa.tui.chat.render.TerminalSanitizer` (issue #125) — the same door,
one layer up, exactly as the plain loop's own sink does. Wrapping goes through
Rich's ``Text.wrap``, which measures display cells — CJK text wraps correctly
instead of overflowing.

Colour rule: widgets never hardcode a semantic hex. Colours resolve from the
app's theme variables at render time (:func:`_var_style`) or from TCSS
classes on the widgets themselves; text and glyphs carry the meaning.
"""

from __future__ import annotations

import io
import uuid
from bisect import bisect_right
from dataclasses import dataclass
from time import time
from typing import TYPE_CHECKING, Any, Final

from rich.console import Console, ConsoleDimensions, ConsoleOptions
from rich.markdown import Markdown
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult, RenderResult
from textual.containers import VerticalScroll
from textual.geometry import Size
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.style import Style as TextualStyle
from textual.widget import Widget
from textual.widgets import ListItem, Static

from paa.chat.session import NAME_SOURCE_MODEL
from paa.tui.chat.render import (
    MAX_TEXT_CHARS,
    RAIL_STATEMENT_WIDTH,
    fmt_tokens,
    sanitize,
    truncate_cells,
)

#: Textual's render filters (``textual.filter.monochrome_style`` and friends)
#: dereference ``Segment.style`` unguarded, so a Segment may never carry
#: ``style=None`` — even a deliberately blank filler one carries this bare
#: rich Style instead.
_NO_STYLE: Final = Style()

if TYPE_CHECKING:
    from paa.chat.session import ChatSessionRecord

__all__ = [
    "BudgetGauge",
    "ChatHeader",
    "MemoryRail",
    "RailFact",
    "SessionCard",
    "StatusLine",
    "sanitize",
]

ROLE_USER: Final = "user"
ROLE_ASSISTANT: Final = "assistant"
ROLE_SYSTEM: Final = "system"

#: Column width of the role label ("assistant: " is the widest). The label is
#: the glyph-first role signifier; colour is not involved.
LABEL_WIDTH: Final = 11

#: The pending-state line the empty live block renders while the model has
#: been called but no delta has landed (issue #53) — never the word
#: "streaming": until a delta arrives, nothing is streaming.
_WAITING_TEXT: Final = "waiting for the model"


#: Upper bound on any block's rendered line count, used for the Markdown
#: render's ConsoleOptions. ``sanitize`` bounds a block's text at
#: MAX_TEXT_CHARS, and a render can add at most one line per character
#: (plus the final line), so this bound never crops a real block — the
#: render's natural line count is what the prefix-sum table records.
_MAX_RENDER_LINES: Final = MAX_TEXT_CHARS + 1

#: The budget gauge's cell count (▱/▰ cells).
_GAUGE_CELLS: Final = 10

#: Shared console for display-cell measurement (CJK-correct wrapping). One
#: instance; ``Text.wrap`` only reads its cell-width helpers.
#:
#: The shared text shaping lives in :mod:`paa.tui.chat.render` — the one
#: textual-free module, so the plain loop neutralises hostile input at the
#: same door with the same rule. ``sanitize`` is re-exported below (it is in
#: this module's ``__all__``) and ``MAX_TEXT_CHARS`` bounds every block.
_WRAP_CONSOLE: Final = Console(width=80, legacy_windows=False, highlight=False)


def _var_style(widget: Widget, name: str) -> Style:
    """A :class:`rich.style.Style` from one theme variable, via the running app.

    Segments carry rich Styles, not Textual's, so the resolved variable is
    converted once here (Textual's ``Style.rich_style`` — the sanctioned
    bridge between the two) and every Segment call site stays type-honest.

    Falls back to a bare style when no app is attached (a widget rendered
    outside :class:`~paa.tui.chat.app.ChatApp`, possible only in isolation) —
    the text still reads, it just loses its accent, which is exactly the
    degrade the design language asks for ("colour never carries meaning
    alone"). ``is_attached`` is checked *first* because ``Widget.app`` raises
    :class:`~textual.app.NoActiveAppError` on a detached widget rather than
    returning ``None`` — asking for the app before asking if there is one
    would make the documented fallback unreachable.

    The ``dim`` *attribute* is deliberately never set here: Textual's dim
    filter (:func:`textual.filter.dim_style`) unpacks the colour triplet of
    every dimmed Segment, and a default/terminal-inherited colour has none —
    a dimmed label on ``ansi_default`` (this theme's foreground) crashes the
    renderer. De-emphasis is carried by the ``muted`` colour variable instead,
    which keeps the "colour never carries meaning alone" rule intact: the
    ``┄`` glyph and the ``system`` role word still name the line kind.
    """
    if widget.is_attached:
        value = widget.app.get_css_variables().get(name)
        if value:
            return TextualStyle.parse(value).rich_style
    return Style()


# ---------------------------------------------------------------------------
# Header — the one-row bar
# ---------------------------------------------------------------------------


class ChatHeader(Static):
    """The single header row: ``paa chat ─ session <id> · isolated · model …``."""

    DEFAULT_CSS = """
    ChatHeader { height: 1; padding: 0 1; color: $foreground; }
    """

    def set_session(
        self,
        *,
        session_id: uuid.UUID,
        isolated: bool,
        model: str,
        policy_mode: str,
        scope: str = "personal",
        model_source: str | None = None,
        name: str | None = None,
    ) -> None:
        """Re-render the bar. Text first: the id, the fence state, the model.

        ``model_source`` is the attribution :func:`paa.config.chat_model_source_label`
        renders (issue #56); ``None``/unknown omits the parenthetical rather than
        inventing one — the same honesty the ``/model`` row applies. ``name``
        (#62) is the session's display name; ``None`` (unnamed) is omitted
        rather than rendered as an empty segment, so an unnamed session's bar
        is exactly the bar it always was.

        The line is also the model/session indicator the surface owes the
        operator (issue #61): the id in the session colour, the model in the
        memory accent, the policy in trust, the separators muted. The
        accents are cosmetic only — every value reads identically without
        colour (the design language's own rule), so a colourless terminal
        loses the decoration and nothing else.
        """
        short = str(session_id)[:8]
        fence = "isolated" if isolated else f"cross-session · scope {scope}"
        from paa.config import chat_model_source_label

        label = chat_model_source_label(model_source)
        model_bit = f"model:{model}"
        if label:
            model_bit += f" ({label})"
        name_bit = f" · {name}" if name else ""
        # A rich Text, never a markup string: the ids and modes here are
        # config-shaped today, but Static.update(str) parses Textual markup,
        # and one stray bracket pair in any interpolated value would crash
        # the render or silently swallow text. Text cannot carry markup.
        self.update(
            Text()
            .append("paa chat ─ ", style=_var_style(self, "muted"))
            .append(f"session {short}", style=_var_style(self, "session"))
            .append(name_bit, style=_var_style(self, "session"))
            .append(f" · {fence}", style=_var_style(self, "muted"))
            .append(f" · {model_bit}", style=_var_style(self, "memory"))
            .append(f" · policy:{policy_mode}", style=_var_style(self, "trust"))
        )


# ---------------------------------------------------------------------------
# The live status row — one dim line under the transcript (issue #57)
# ---------------------------------------------------------------------------

#: The spinner's frame sequence — the braille "dots turning" cycle every
#: terminal font ships. Textual 8.2.8 has no ``Spinner`` widget; its closest
#: stock piece (``LoadingIndicator``) is a full-size overlay that intercepts
#: every input event it sees, so the row animates these frames itself through
#: the widget's own ``auto_refresh`` — the same "no new dependency" rule a
#: stock spinner would have served, in one height-1 row instead of an overlay.
_SPINNER_FRAMES: Final = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

#: One frame every eighth of a second — indistinguishable from smooth at
#: reading distance at a fraction of ``LoadingIndicator``'s 16 Hz clock.
_SPINNER_INTERVAL: Final = 1 / 8


class StatusLine(Widget):
    """The live status row: the current turn phase, one dim animated line.

    The row is the TUI's half of the status channel (issue #57): while a
    turn runs it shows the phase the loop just fired (``⠙ running skill
    greeter`` — :func:`paa.chat.status.format_phase` supplies the wording);
    between turns it renders nothing. The row itself keeps its height-1 box
    in *every* state — an appearing row would shove the transcript and the
    composer around at turn start, and the composer jump is the exact
    "Enter looks dead" signal the input fixes removed.

    Animation runs on the widget's own ``auto_refresh`` clock and stops the
    moment the row empties, so an idle chat repaints nothing. A terminal
    with animations off (``animation_level == "none"`` — the accessibility
    setting; headless test runs default to ``"full"`` like any terminal)
    gets the phase alone with a static ``…`` prefix — the label, never a
    frame that pretends to move.
    """

    DEFAULT_CSS = """
    StatusLine { height: 1; padding: 0 1; color: $text-muted; }
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._label: str | None = None
        self._started: float = 0.0

    def set_status(self, label: str) -> None:
        """Show one phase line and (re)start the animation clock."""
        if self._label == label and self.auto_refresh is not None:
            return
        self._label = label
        self._started = time()
        self.auto_refresh = None if self.app.animation_level == "none" else _SPINNER_INTERVAL
        self.refresh()

    def clear(self) -> None:
        """Empty the row — the turn is over, nothing may linger."""
        if self._label is None and self.auto_refresh is None:
            return
        self._label = None
        self.auto_refresh = None
        self.refresh()

    def render(self) -> RenderResult:
        label = self._label
        if label is None:
            return Text("")
        if self.app.animation_level == "none":
            return Text(f"… {label}")
        elapsed = time() - self._started
        frame = _SPINNER_FRAMES[int(elapsed / _SPINNER_INTERVAL) % len(_SPINNER_FRAMES)]
        return Text(f"{frame} {label}")


# ---------------------------------------------------------------------------
# The message stream — one widget, virtualized by line
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Block:
    """One message: role, text, and its lazily-rendered lines.

    ``markdown`` blocks (fresh assistant replies) render through Rich's
    Markdown eagerly — their line *count* is the render's line count. Plain
    blocks (users, systems, resumed history) keep only the count until the
    scroll actually touches them, which is what makes a resumed 10k-turn
    transcript cheap to load and to scroll. A ``streaming`` block starts
    ``waiting`` (sent to the model, no delta yet) and stays waiting until
    the first delta or a terminal outcome clears it.

    ``wrapped`` is the plain block's wrapped body lines at ``width`` — the
    one wrap cache :meth:`_plain_count` (counts) and :meth:`_render_plain`
    (strips) both read, so the counts==strips invariant keeps a single
    source. ``settled_upto``/``settled_count`` record how much of it is
    *frozen*: lines fully before the last newline can never change under
    appends, so :meth:`append_streaming` re-wraps only the un-settled tail
    instead of the whole reply (issue #125).
    """

    role: str
    text: str
    width: int = 0
    streaming: bool = False
    waiting: bool = False
    markdown: bool = False
    strips: list[Strip] | None = None
    wrapped: list[str] | None = None
    #: Character offset covered by the frozen ``wrapped[:settled_count]``;
    #: zero, or just after a newline (the merge rule in _extend_wrap).
    settled_upto: int = 0
    #: Frozen leading wrapped lines — the prefix re-wrap never touches.
    settled_count: int = 0

    @property
    def is_plain(self) -> bool:
        return not self.markdown


class MessageStream(ScrollView):
    """The virtualized conversation: one widget, strips rendered on demand.

    Blocks are appended one per message. The scroll maps an absolute line to
    (block, offset) through a prefix-sum table rebuilt only when blocks are
    appended, the width changes, or density changes — never per frame.
    """

    DEFAULT_CSS = """
    MessageStream { padding: 0 1; }
    """

    def __init__(self, *, compact: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._blocks: list[_Block] = []
        # ``_starts[i]`` is the absolute first line of block ``i``; the last
        # entry is the total. Rebuilt whenever counts change in bulk.
        self._starts: list[int] = [0]
        self._total: int = 0
        self._widest: int = 0
        self._compact: bool = compact
        self._following: bool = True
        # O(1) live-block lookup (issue #125): the index is recorded where a
        # streaming block is created and cleared where it settles, so a
        # flush never walks the block list (the old linear scan was O(B) per
        # flush, twice — see _active_block).
        self._active_index: int | None = None

    # -- public surface ------------------------------------------------------

    @property
    def compact(self) -> bool:
        return self._compact

    def set_compact(self, compact: bool) -> None:
        """/compact density: no inter-message gap."""
        if compact == self._compact:
            return
        self._compact = compact
        self._invalidate_all()

    def append_message(self, role: str, text: str, *, streaming: bool = False) -> None:
        """Append one message block. ``streaming`` marks the live assistant block.

        The live block starts in the waiting state — sent to the model,
        nothing back yet — so the empty line says what it is doing instead
        of looking hung (issue #53).
        """
        block = _Block(
            role=role,
            text=sanitize(text),
            streaming=streaming,
            waiting=streaming,
            # Stream as plain text; parse Markdown once when the turn completes.
            markdown=role == ROLE_ASSISTANT and not streaming,
        )
        if streaming:
            # Record where the live block lives the moment it is created —
            # the O(1) half of issue #125's active-block fix.
            self._active_index = len(self._blocks)
        self._append_block(block)

    def load_history(self, messages: list[tuple[str, str]]) -> None:
        """Bulk-load a resumed transcript (plain rendering, one rebuild).

        One pass, one prefix-sum rebuild — this is the method that keeps a
        10k-turn resume linear instead of quadratic.
        """
        for role, text in messages:
            self._blocks.append(_Block(role=role, text=sanitize(text)))
        self._rebuild()

    def update_streaming(self, text: str) -> None:
        """Replace the live block's text with the accumulated stream so far.

        The full-text replace path (compat callers, tests, and any consumer
        without per-turn sanitize state). The app's live stream uses
        :meth:`append_streaming` instead — this method re-sanitizes and
        re-wraps the whole text, which is exactly the per-flush O(n) work
        issue #125 exists to remove.
        """
        block = self._active_block()
        if block is None:
            return
        block.text = sanitize(text)
        # The first delta landed: the waiting line gives way to the text.
        block.waiting = False
        self._drop_wrap(block)
        self._refresh_block(block)

    def append_streaming(self, suffix: str) -> None:
        """Append one already-sanitized suffix to the live block (issue #125).

        The streaming path's incremental half: the app's sink owns the
        per-turn :class:`~paa.tui.chat.render.TerminalSanitizer` and feeds it
        each provider delta, so the suffixes arriving here are clean
        printable text and the turn's whole sanitize cost is O(delta), not
        O(accumulated reply) per flush. This method does **not** re-sanitize
        — the caller owns that door (the same rule the plain loop's sink
        holds), and a second sanitizer here would both re-walk every
        character the sink just walked and split escape sequences across
        flush boundaries the sink's state machine already joined.

        Only the un-settled tail is re-wrapped (see :meth:`_extend_wrap`);
        an empty suffix is a no-op, and the waiting line (issue #53) survives
        a flush that produced no clean output.
        """
        block = self._active_block()
        if block is None or not suffix:
            return
        block.text += suffix
        block.waiting = False
        self._extend_wrap(block, self._content_width())
        self._refresh_block(block)

    def finalize_streaming(self, text: str) -> None:
        """Complete the live block: full text, markdown render, caret off.

        The ledger's reply is authoritative, so this replaces whatever the
        incremental appends accumulated — any drift between the streamed
        suffixes and the recorded reply is corrected here, once, at turn
        end (the safety property the incremental path leans on).
        """
        block = self._active_block()
        if block is None:
            return
        block.text = sanitize(text)
        block.streaming = False
        block.waiting = False
        block.markdown = block.role == ROLE_ASSISTANT
        self._drop_wrap(block)
        self._refresh_block(block)
        self._active_index = None

    def mark_cancelled(self) -> None:
        """Stop the live block without replacing its text (Esc mid-stream)."""
        block = self._active_block()
        if block is None:
            return
        block.streaming = False
        block.waiting = False
        self._refresh_block(block)
        self._active_index = None

    def system_line(self, text: str) -> None:
        """One dim system note (recalls, denials, journal notes).

        The text keeps its newlines: system notes are multi-line by design
        (/help's command list, every microcopy's "Next:" tail), and the block
        wraps to its natural line count like a user/assistant body — the old
        newline-flatten here is what let the one-line ellipsize eat the tails
        (issue #113). A short note still renders as one dense line.
        """
        block = _Block(role=ROLE_SYSTEM, text=sanitize(text))
        self._append_block(block)

    def messages(self) -> list[tuple[str, str]]:
        """The conversation so far, as (role, text) pairs — ``/export``'s source."""
        return [(block.role, block.text) for block in self._blocks]

    def clear(self) -> None:
        """Session switch: drop every block."""
        self._blocks.clear()
        # The tracked live block died with the list; a stale index here would
        # point into the empty (or reloaded) list and mis-resolve lookups.
        self._active_index = None
        self._rebuild()

    def scroll_to_end(self) -> None:
        """Follow the stream (used after appends and on resume)."""
        self._following = True
        self.scroll_end(animate=False, duration=0.0)

    @property
    def total_lines(self) -> int:
        """Total rendered line count (the virtual height). For tests."""
        return self._total

    @property
    def is_awaiting_first_delta(self) -> bool:
        """True while the live block has been sent to the model but no delta
        has landed yet — the pending state the empty block renders. Exposed
        for tests (and honest callers); the render itself reads the block."""
        block = self._active_block()
        return block is not None and block.waiting

    # -- internals -------------------------------------------------------------

    def _active_block(self) -> _Block | None:
        """The live block — O(1) through the tracked index (issue #125).

        The index is recorded where a ``streaming`` block is created
        (:meth:`append_message`) and cleared where it settles, so the flush
        hot path never walks the block list. The linear scan survives only
        as the repair half: a tracked index that no longer names a
        streaming block (a stale index after ``clear``/a second live block
        appended out from under the tracker) falls back to the scan once,
        repairs the tracker, and is never taken on the flush path — which
        is what the counting-list test pins at zero iterations.
        """
        index = self._active_index
        if index is not None and index < len(self._blocks):
            block = self._blocks[index]
            if block.streaming:
                return block
        for candidate, block in enumerate(self._blocks):
            if block.streaming:
                self._active_index = candidate
                return block
        self._active_index = None
        return None

    def _index_of(self, block: _Block) -> int:
        """The block's position — O(1) for the tracked live block (issue #125).

        ``list.index`` is the second per-flush O(B) scan the issue filed
        (once via ``_active_block``, once via ``_refresh_block``); the
        identity check against the tracked index answers it without a
        walk, and the fallback stays for blocks the tracker never named.
        """
        index = self._active_index
        if index is not None and index < len(self._blocks) and self._blocks[index] is block:
            return index
        return self._blocks.index(block)

    def _drop_wrap(self, block: _Block) -> None:
        """Invalidate the wrap cache wholesale (replace, finalize, resize)."""
        block.wrapped = None
        block.settled_upto = 0
        block.settled_count = 0

    def _content_width(self) -> int:
        region = self.scrollable_content_region
        width = region.width if region.width > 0 else self.size.width
        return max(8, width - 2)  # padding 0 1

    def _gap(self) -> int:
        """Blank lines after each message (comfortable density default)."""
        return 0 if self._compact else 1

    def _wrap_width(self, width: int) -> int:
        return max(8, width - LABEL_WIDTH)

    def _wrap_lines(self, text: str, width: int) -> list[str]:
        """Display-cell wrap (CJK-correct); the shared count/render source."""
        if not text.strip():
            return [""]
        return self._rich_wrap(text, width)

    def _rich_wrap(self, text: str, width: int) -> list[str]:
        """Raw Rich wrap, no whitespace special case — the merge pieces.

        :meth:`_wrap_lines` collapses whitespace-only text to one line
        (its count contract); the merge algebra in :meth:`_extend_wrap`
        needs Rich's own behaviour on its *pieces* — a lone newline wraps to
        two lines, a lone blank to one — so the pieces go through this
        faithful form instead.
        """
        return [line.plain for line in Text(text).wrap(_WRAP_CONSOLE, width=width)]

    def _wrapped_lines(self, block: _Block, width: int) -> list[str]:
        """The plain block's wrapped body lines — one cache, one source.

        On a miss the cache is filled by the *identical* ``_wrap_lines``
        call at the identical width the count and the strips both need, so
        the counts==strips invariant the prefix-sum table rests on keeps a
        single wrap per block per width (issue #125: a re-render no longer
        re-wraps what the count already wrapped). The append path extends
        the cache instead of missing (``_extend_wrap``).
        """
        if block.wrapped is not None and block.width == width:
            return block.wrapped
        block.wrapped = self._wrap_lines(block.text, self._wrap_width(width))
        # A full recompute re-settles nothing: the markers are advanced
        # lazily by the next append's merge, which is correct because a
        # fresh wrap already describes the whole current text.
        block.settled_upto = 0
        block.settled_count = 0
        return block.wrapped

    def _extend_wrap(self, block: _Block, width: int) -> None:
        """Advance the wrap cache over text appended since the last settle.

        Rich's ``Text.wrap`` (15.0.0, measured, not assumed) ends a wrapped
        line at every newline and yields one trailing empty line for a
        trailing newline — so for any split where the head ``x`` is empty or
        ends with ``"\n"``:  ``wrap(x + y) == wrap(x)[:-1] + wrap(y)``.
        Lines fully before the last newline are therefore *settled* —
        appends cannot rewrite them — and this re-wraps only what the
        suffix actually grew: the segment between the old and the new
        last-newline boundary plus the un-settled final line. Per flush
        that is O(new characters + old un-settled tail) instead of
        O(accumulated reply) (issue #125).

        The pieces go through :meth:`_rich_wrap` (Rich's own behaviour),
        not :meth:`_wrap_lines` (which collapses whitespace-only text): the
        algebra needs a lone ``"\n"`` to wrap to two lines so the trailing
        empty line survives the merge. A whitespace-only accumulated text
        (only newlines/tabs so far) is the one state the algebra cannot
        represent — it resets to the one-line form ``_wrap_lines`` itself
        would return, and the first non-whitespace suffix rebuilds through
        the formula from a clean base. Whitespace-only streams are bounded
        by ``MAX_TEXT_CHARS`` and cannot oscillate back once real text
        lands, so that rebuild happens at most once per turn.
        """
        if block.wrapped is None or block.width != width:
            return  # nothing valid to extend; _plain_count recomputes once
        wrap_width = self._wrap_width(width)
        text = block.text
        if not text.strip():
            # _wrap_lines' own contract for whitespace-only text: one line.
            block.wrapped = [""]
            block.settled_upto = 0
            block.settled_count = 0
            return
        boundary = text.rfind("\n") + 1  # start of the final, un-settled line
        if boundary < block.settled_upto:
            # Unreachable through the API (a settle marker always sits just
            # after a newline that appends cannot remove); treat as stale.
            self._drop_wrap(block)
            return
        segment_lines = self._rich_wrap(text[block.settled_upto : boundary], wrap_width)
        tail_lines = self._rich_wrap(text[boundary:], wrap_width)
        # The segment ends with the newline that just settled, so its own
        # wrap carries one trailing empty line — drop it: the tail's first
        # line is the line that newline's empty slot becomes.
        block.wrapped = (
            block.wrapped[: block.settled_count]
            + segment_lines[:-1]
            + tail_lines
        )
        block.settled_upto = boundary
        block.settled_count += len(segment_lines) - 1

    def _plain_count(self, block: _Block, width: int) -> int:
        # The wrap is computed before the role split because system blocks
        # ride the same shared count/render source as every plain block
        # (issue #113): counts and strips must come from the same wrap, or
        # the prefix-sum bisect maps rows to the wrong block.
        lines = self._wrapped_lines(block, width)
        if block.role == ROLE_SYSTEM:
            return len(lines)  # dense: no gap follows a system block
        return len(lines) + self._gap()

    def _measure(self, block: _Block, width: int) -> int:
        """Sync the block to ``width``; return its line count.

        Markdown renders eagerly (fresh, interactive turns only); plain
        blocks re-wrap only when the width actually changed, so a resize is
        O(conversation) once, not per frame.
        """
        if block.strips is not None and block.width == width:
            return len(block.strips)
        if block.markdown:
            block.strips = self._render_markdown(block, width)
            block.width = width
            return len(block.strips)
        if block.width != width:
            block.strips = None  # lazily rebuilt at the new width
            self._drop_wrap(block)  # the wrap cache is width-bound too
            block.width = width
        return self._plain_count(block, width)

    def _append_block(self, block: _Block) -> None:
        width = self._content_width()
        count = self._measure(block, width)
        self._blocks.append(block)
        self._starts.append(self._starts[-1] + count)
        self._total = self._starts[-1]
        self._touch_layout(max(self._widest, self._block_width(block)))
        if self._following:
            self.scroll_to_end()

    def _refresh_block(self, block: _Block) -> None:
        """Re-render one block in place (streaming flush, finalize, density)."""
        width = self._content_width()
        index = self._index_of(block)
        old = self._starts[index + 1] - self._starts[index]
        block.strips = None  # text or caret changed: cached strips are stale
        # (the wrapped-lines cache survives where the text is unchanged:
        # cancelled blocks re-count from it without any re-wrap)
        count = self._measure(block, width)
        delta = count - old
        if delta:
            for i in range(index + 1, len(self._starts)):
                self._starts[i] += delta
        self._total += delta
        self._touch_layout(max(self._widest, self._block_width(block)))
        if self._following:
            self.scroll_to_end()

    def _invalidate_all(self) -> None:
        """Density or width changed: drop caches, recount, rebuild sums."""
        for block in self._blocks:
            block.strips = None
        self._rebuild()

    def _rebuild(self) -> None:
        """Recompute counts and the prefix-sum table from scratch."""
        width = self._content_width()
        starts = [0]
        widest = 0
        for block in self._blocks:
            count = self._measure(block, width)
            starts.append(starts[-1] + count)
            widest = max(widest, self._block_width(block))
        self._starts = starts
        self._total = starts[-1]
        self._touch_layout(widest)

    def _block_width(self, block: _Block) -> int:
        """The block's rendered width in display cells (the virtual width).

        Plain blocks contribute 0: their strips are the role label plus a
        wrap-width body by construction, so they never exceed the content
        region — measuring their raw *source* lines instead would report a
        single 5 000-cell line for a long unbreakable paste that actually
        wraps to dozens of rows, and ``virtual_size`` would offer a blank
        horizontally-scrollable area. Markdown blocks are measured from
        their rendered strips, which is the real geometry.
        """
        if block.strips:
            return max(strip.cell_length for strip in block.strips)
        return 0

    def _touch_layout(self, widest: int) -> None:
        self._widest = widest
        self.virtual_size = Size(self._widest + 1, self._total)

    # -- rendering ---------------------------------------------------------------

    def render_line(self, y: int) -> Strip:
        """One strip for one viewport row. This is the virtualization hot path."""
        scroll_x, scroll_y = self.scroll_offset
        line_y = scroll_y + y
        width = self.scrollable_content_region.width or self.size.width
        index = bisect_right(self._starts, line_y) - 1
        if index < 0 or index >= len(self._blocks):
            return Strip.blank(width, self.rich_style or _NO_STYLE)
        block = self._blocks[index]
        strips = self._strips(block)
        offset = line_y - self._starts[index]
        if offset >= len(strips):
            return Strip.blank(width, self.rich_style or _NO_STYLE)
        return strips[offset].crop_extend(
            scroll_x, scroll_x + width, self.rich_style or _NO_STYLE
        )

    def _strips(self, block: _Block) -> list[Strip]:
        if block.strips is None or block.width != self._content_width():
            self._measure(block, self._content_width())
            if block.strips is None:
                block.strips = self._render_plain(block, self._content_width())
        assert block.strips is not None  # _measure/_render_plain guarantee it
        return block.strips

    def _label_style(self) -> Style:
        return _var_style(self, "muted")

    def _caret_style(self) -> Style:
        return _var_style(self, "memory")

    def _render_plain(self, block: _Block, width: int) -> list[Strip]:
        """Role-labelled, display-cell-wrapped strips for plain blocks.

        The same wrap that decided the block's count decides these strips —
        the prefix-sum mapping's correctness rests on that equality.
        """
        label_style = self._label_style()
        body_style = _var_style(self, "muted") if block.role == ROLE_SYSTEM else Style()
        wrap_width = self._wrap_width(width)

        if block.role == ROLE_SYSTEM:
            # System blocks ride the same shared wrap as user/assistant
            # bodies (issue #113): a long note — /help's command list, a
            # microcopy's "Next:" tail — renders across as many lines as
            # the wrap says, and a short note still renders as exactly one
            # line, because a text that fits wrap_width wraps to one line:
            # the dense form is the degenerate case of the wrap, not a
            # special case. The count (from _plain_count) and these strips
            # agree by construction — the identical _wrap_lines call at
            # the identical width — and no gap follows, so a burst of
            # short notes keeps the dense rhythm it has always had. The
            # `┄` glyph stays the role signifier on the first line;
            # continuation lines indent to the body column like every
            # other role.
            label = "┄ system:".ljust(LABEL_WIDTH)
            wrapped = self._wrapped_lines(block, width)
            strips = []
            for i, body in enumerate(wrapped):
                head = label if i == 0 else " " * LABEL_WIDTH
                strips.append(Strip([Segment(head, label_style), Segment(body, body_style)]))
            return strips

        if not block.text.strip():
            # An empty block still occupies one line (the caret while live),
            # matching _wrap_lines' own [""] for empty text. While the model
            # has been called but nothing has come back, that one line names
            # the wait (issue #53) instead of a bare caret: truncated to the
            # body column — one line by count, not a wrap candidate like a
            # system body (issue #113) — _plain_count's 1 and this strip agree.
            if block.streaming and block.waiting:
                line = Text(_WAITING_TEXT)
                line.truncate(wrap_width, overflow="ellipsis")
                strips = [
                    Strip(
                        [
                            Segment(line.plain, label_style),
                            Segment("▌", self._caret_style()),
                        ]
                    )
                ]
            else:
                caret = (
                    Segment("▌", self._caret_style())
                    if block.streaming
                    else Segment("", _NO_STYLE)
                )
                strips = [Strip([caret])]
            for _ in range(self._gap()):
                strips.append(Strip.blank(width, _NO_STYLE))
            return strips

        # THE wrap: the identical source _plain_count counts from — the
        # shared wrapped-lines cache — so len(strips) here equals the count
        # the prefix-sum table already recorded for this block, cell for
        # cell, and a re-render after a count re-uses the wrap instead of
        # paying for it a second time (issue #125).
        wrapped = self._wrapped_lines(block, width)
        label = f"{block.role}:".ljust(LABEL_WIDTH)
        strips = []
        for i, body in enumerate(wrapped):
            head = label if i == 0 else " " * LABEL_WIDTH
            segments = [Segment(head, label_style), Segment(body, body_style)]
            if block.streaming and i == len(wrapped) - 1:
                segments.append(Segment("▌", self._caret_style()))
            strips.append(Strip(segments))
        for _ in range(self._gap()):
            strips.append(Strip.blank(width, _NO_STYLE))
        return strips

    def _render_markdown(self, block: _Block, width: int) -> list[Strip]:
        """Rich Markdown lines for an assistant reply (fresh turns only)."""
        if not block.text.strip():
            caret = Segment("▌", self._caret_style()) if block.streaming else Segment("", _NO_STYLE)
            return [Strip([caret])]
        console = Console(
            width=width,
            file=io.StringIO(),
            force_terminal=False,
            legacy_windows=False,
            highlight=False,
        )
        options = ConsoleOptions(
            size=ConsoleDimensions(width, _MAX_RENDER_LINES),
            legacy_windows=False,
            min_width=1,
            max_width=width,
            is_terminal=False,
            encoding="utf-8",
            max_height=_MAX_RENDER_LINES,
        )
        lines = console.render_lines(Markdown(block.text), options, pad=False)
        # Rich's Markdown emits Segments with ``style=None`` (plain paragraphs
        # carry no style at all), but Textual's render filters dereference
        # ``Segment.style`` unguarded — see ``_NO_STYLE`` above — so every
        # segment is normalized to a bare rich Style on the way in.
        strips = [
            Strip(
                [
                    segment
                    if segment.style is not None
                    else Segment(segment.text, _NO_STYLE, segment.control)
                    for segment in row
                ]
            )
            for row in lines
        ]
        if block.streaming:
            strips[-1] = Strip([*strips[-1], Segment("▌", self._caret_style())])
        for _ in range(self._gap()):
            strips.append(Strip.blank(width, _NO_STYLE))
        return strips

    def on_resize(self) -> None:
        """Width changed: recount everything once (never per frame)."""
        self._rebuild()
        if self._following:
            self.scroll_to_end()

    def on_focus(self) -> None:
        """Keyboard focus entering the stream resumes following."""
        self.scroll_to_end()

    def on_blur(self) -> None:
        pass

    def watch_show_vertical_scrollbar(self, show: bool) -> None:
        """Rebuild the layout when the vertical scrollbar appears or leaves.

        The flip is a ``Reactive(layout=True)``, not a resize: the scrollbar
        shrinks ``scrollable_content_region.width`` by its own size without
        an ``events.Resize`` (Textual posts one only when the widget's
        *outer* region changes), which would silently desynchronize the
        prefix-sum table (counts measured at the old width) from the strips
        lazily re-measured at the new one — rows would render the wrong
        block's lines and the bottom of the conversation would become
        unreachable. Dropping the caches here recounts everything at the
        width the scrollbar just set, so counts and strips come from the
        same wrap again — the invariant the module rests on.
        """
        self._invalidate_all()

    def watch_scroll_y(self, old_value: float, new_value: float) -> None:
        """Pause following when the scroll lands away from the bottom.

        The base watcher runs first (scrollbar position, refresh); then the
        pause: a streaming flush's ``scroll_to_end`` must not yank the
        viewport back down while the user reads history mid-stream.
        ``on_focus`` and an explicit ``scroll_to_end()`` remain the resume
        paths — which is what the focus docstring's "resumes" always
        promised.
        """
        super().watch_scroll_y(old_value, new_value)
        if new_value < self.max_scroll_y:
            self._following = False


# ---------------------------------------------------------------------------
# The memory rail — memory made visible
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RailFact:
    """One consulted fact as the rail renders it."""

    fact_id: str
    statement: str
    confidence: float
    cited: int
    origin_session: str | None = None


class MemoryRail(VerticalScroll):
    """The rail: consulted facts, captured signals, the token budget gauge.

    Sections are separate widgets so the accents come from TCSS classes
    ($memory for cognition), never inline markup — and so each section is
    independently addressable in tests by id.
    """

    DEFAULT_CSS = """
    MemoryRail { width: 36; padding: 0 1; background: $surface; }
    MemoryRail .rail-title { color: $memory; text-style: bold; }
    MemoryRail .rail-section { color: $memory; margin-top: 1; }
    MemoryRail .rail-line { color: $foreground; }
    MemoryRail .rail-gauge { color: $memory; margin-top: 1; }
    MemoryRail .rail-hint { color: $foreground-muted; }
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._title = Static("MEMORY  ·  Ctrl+T hides", classes="rail-title")
        self._consulted = Static("consulted  —  none yet", classes="rail-section")
        self._captured = Static("captured this turn  —  none", classes="rail-section")
        self._gauge = BudgetGauge(classes="rail-gauge")
        self._hint = Static(
            "facts consulted are shown with confidence and times cited",
            classes="rail-hint",
        )

    def compose(self) -> ComposeResult:
        yield self._title
        yield self._consulted
        yield self._captured
        yield self._gauge
        yield self._hint

    def set_consulted(self, facts: list[RailFact]) -> None:
        """The facts the last turn served, confidence and times cited shown."""
        if not facts:
            self._consulted.update("consulted  —  none served")
            return
        lines = ["consulted"]
        for fact in facts:
            statement = fact.statement.replace("\n", " ")
            statement = truncate_cells(statement, RAIL_STATEMENT_WIDTH)
            line = f" ▸ {statement}  {fact.confidence:.2f}"
            if fact.cited:
                line += f" · cited {fact.cited}\u00d7"
            # Truncate the complete rendered row by display cells, including
            # the confidence/citation suffix, so wide glyphs cannot overflow.
            line_text = Text(line)
            line_text.truncate(32, overflow="ellipsis")
            lines.append(line_text.plain)
        # A rich Text, never a markup string: statements are free text
        # derived from conversation, and Static.update(str) parses Textual
        # markup — a statement like "use [/] as a separator" would crash the
        # render, "[REDACTED]" would be swallowed as a tag. Text cannot.
        self._consulted.update(Text("\n".join(lines)))

    def set_captured(self, signals: list[str]) -> None:
        """The signals the last turn wrote (ids attested by the ledger)."""
        if not signals:
            self._captured.update("captured this turn  —  none")
            return
        lines = ["captured this turn"]
        for signal in signals:
            lines.append(f" ▸ signal {signal[:12]}… → extracted")
        self._captured.update(Text("\n".join(lines)))

    def set_budget(self, used: int, ceiling: int) -> None:
        """The token budget gauge (used / ceiling)."""
        self._gauge.set_budget(used, ceiling)


class BudgetGauge(Static):
    """The token budget gauge: ``▰▰▰▱▱▱▱▱▱▱ 2.3k/8k tokens``."""

    DEFAULT_CSS = """
    BudgetGauge { height: auto; }
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__("budget  —  no turn yet", **kwargs)

    def set_budget(self, used: int, ceiling: int) -> None:
        """Re-render the gauge. Text first (the numbers), bar second."""
        if ceiling <= 0:
            self.update("budget  —  ceiling not set")
            return
        ratio = min(1.0, used / ceiling)
        filled = round(ratio * _GAUGE_CELLS)
        bar = "▰" * filled + "▱" * (_GAUGE_CELLS - filled)
        # Text, not a markup string — same rule as the rail sections above.
        self.update(Text(f"{bar}  {fmt_tokens(used)}/{fmt_tokens(ceiling)} tokens"))


# ---------------------------------------------------------------------------
# Session cards
# ---------------------------------------------------------------------------


class SessionCard(ListItem):
    """One session in the list: name, id, fence, model, turns, tokens, started."""

    DEFAULT_CSS = """
    SessionCard { padding: 0 1; height: auto; }
    SessionCard > Static { color: $foreground; }
    """

    def __init__(self, record: ChatSessionRecord, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.record = record
        fence = "isolated" if not record.cross_session_episodic else "cross-session"
        cancelled = f", {record.turns_cancelled} cancelled" if record.turns_cancelled else ""
        failed = f", {record.turns_failed} failed" if record.turns_failed else ""
        started = (
            record.created_at.strftime("%Y-%m-%d %H:%M UTC")
            if record.created_at
            else "unknown"
        )
        # The name is the human handle (#62): when the session has one it
        # leads the card and the id stays as the disambiguator; when it does
        # not, the card is exactly the card it always was. The ledger bound
        # already single-lined the name, so the card's first row stays one row.
        if record.name:
            origin = " · auto" if record.name_source == NAME_SOURCE_MODEL else ""
            head = f"▸ {record.name}{origin} · session {str(record.session_id)[:12]}…"
        else:
            head = f"▸ session {str(record.session_id)[:12]}…"
        body = (
            f"{head}  [{record.status}]  {fence}\n"
            f"  model:{record.model or 'unknown'} · turns {record.turns_proposed} "
            f"({record.turns_completed} ok{failed}{cancelled}) · "
            f"{fmt_tokens(record.tokens_consumed)} tok\n"
            f"  started {started}"
        )
        self._body = Static(Text(body), classes="card-body")
        if record.cross_session_episodic:
            self.add_class("-cross")

    def compose(self) -> ComposeResult:
        yield self._body
