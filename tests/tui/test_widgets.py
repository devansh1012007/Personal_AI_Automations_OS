"""MessageStream's prefix-sum bookkeeping across a streaming refresh.

Companion to the CRITICAL w3_a24 strips fix (cached strips invalidated on
every text change, committed upstream as cc1d4a4): ``_refresh_block`` must
take the block's *recorded* line count — ``_starts[index + 1] -
_starts[index]`` — as the old count. The pre-fix ``len(block.strips) else
0`` read 0 for plain blocks (their strips render lazily, only when the
scroll touches them), so the whole re-render was added on top of the old
lines: every later ``_starts`` entry and ``_total`` double-counted the
block, ``render_line``'s bisect mapped rows to the wrong block, and
``scroll_to_end`` scrolled past the content. The plain streaming path —
``append_message(role, text, streaming=True)`` for any non-assistant role
followed by ``update_streaming`` — is the documented public API that
exposes it (MEDIUM w3_a24).

The issue #125 section pins the streaming path's complexity contract with
counters, not wall-clock: zero O(B) block-list walks per flush, wrap work
equal to the appended suffix plus the un-settled tail, and — the
Hypothesis property — the incremental append path agreeing with the
full-replace path's prefix-sum table after *every* append, which is the
invariant the w3_a24 fix exists to protect.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from typing import Any

from hypothesis import given, settings
from hypothesis import strategies as st
from rich.cells import cell_len
from textual.app import App, ComposeResult

from paa.tui.chat.render import RAIL_STATEMENT_WIDTH, sanitize, truncate_cells
from paa.tui.chat.theme import CHAT_THEME_NAME, chat_theme
from paa.tui.chat.widgets import (
    _SPINNER_FRAMES,
    _SPINNER_INTERVAL,
    MemoryRail,
    MessageStream,
    RailFact,
    StatusLine,
)


def _detached_stream() -> MessageStream:
    """A MessageStream outside any app: measures at the fallback width 8."""
    return MessageStream()


def test_streaming_update_replaces_the_recorded_count_never_adds_on_top() -> None:
    stream = _detached_stream()
    stream.append_message("user", "Hi", streaming=True)
    assert stream.total_lines == 2  # 1 wrapped line + the comfort gap

    eight_lines = "\n".join(f"line {i}" for i in range(8))
    stream.update_streaming(eight_lines)

    # 8 wrapped lines + gap = 9. The pre-fix table recorded 11 (the old two
    # lines double-counted) and the prefix sums [0, 11].
    assert stream.total_lines == 9
    assert stream._starts == [0, 9]
    # The strips-invalidation half of the companion fix: the lazy plain
    # cache is dropped with the text, so no stale strips survive a refresh.
    assert stream._blocks[0].strips is None


def test_repeated_streaming_updates_stay_consistent() -> None:
    stream = _detached_stream()
    stream.append_message("user", "Hi", streaming=True)
    stream.update_streaming("\n".join(f"line {i}" for i in range(8)))
    stream.update_streaming("\n".join(f"ln {i}" for i in range(4)))
    assert stream.total_lines == 5
    assert stream._starts == [0, 5]
    stream.finalize_streaming("\n".join(f"line {i}" for i in range(8)))
    assert stream.total_lines == 9
    assert stream._starts == [0, 9]


def test_later_blocks_map_through_the_prefix_table_after_a_streaming_update() -> None:
    """Rows after the refreshed block must still resolve to the right block."""
    stream = _detached_stream()
    stream.append_message("user", "Hi", streaming=True)
    stream.append_message("user", "second")
    stream.update_streaming("\n".join(f"line {i}" for i in range(8)))
    # Block 0 grew 2 -> 9; block 1 keeps its recorded 2 lines (1 + gap).
    assert stream._starts == [0, 9, 11]
    assert stream.total_lines == 11


def test_memory_rail_truncation_uses_terminal_cells_for_wide_characters() -> None:
    """The rail's statement truncation, through the shared render helper.

    Issue #122 pinned the helper's home: the TUI rail and the plain rail
    truncate through the one ``render.truncate_cells`` (and the one bound,
    ``RAIL_STATEMENT_WIDTH``), so the two surfaces cannot drift apart again
    — the bug was the TUI's fix never reaching the plain side's copy.
    """
    for source in ("界" * 30, "🙂" * 30):
        truncated = truncate_cells(source, RAIL_STATEMENT_WIDTH)
        assert truncated.endswith("…")
        assert cell_len(truncated) <= RAIL_STATEMENT_WIDTH


def test_memory_rail_truncation_preserves_short_text() -> None:
    assert truncate_cells("short fact", RAIL_STATEMENT_WIDTH) == "short fact"


class _RailHost(App[None]):
    """A one-widget app: MemoryRail's Statics need a running app to update.

    The chat theme is registered and selected in ``__init__`` the way
    ``ChatApp`` does it (app.py:326-332): the rail's own CSS resolves
    ``$memory``/``$surface`` variables, and an unregistered theme would
    drop the widget's stylesheet at mount.
    """

    def __init__(self) -> None:
        super().__init__()
        self.register_theme(chat_theme())
        self.theme = CHAT_THEME_NAME

    def compose(self) -> ComposeResult:
        yield MemoryRail()


async def test_memory_rail_rows_stay_within_the_rail_width_for_wide_glyphs() -> None:
    """The rail's whole rendered row is bounded by display cells (32).

    The statement truncation bounds the statement; this row-level bound is
    the second half of the TUI's overflow defence (a wide-glyph suffix —
    confidence, citations — cannot overflow the rail column either). The
    plain surface has no row bound by design: it is a full-width terminal
    (INV-122 §10), so its bound is the statement's alone.
    """
    async with _RailHost().run_test() as pilot:
        rail = pilot.app.query_one(MemoryRail)
        rail.set_consulted(
            [RailFact(fact_id="f1", statement="界" * 40, confidence=0.5, cited=3)]
        )
        await pilot.pause()

        text = str(rail._consulted.content)
        rows = [line for line in text.splitlines() if "▸" in line]
        assert rows, text
        for row in rows:
            assert cell_len(row) <= 32
            assert row.endswith("…")



# ---------------------------------------------------------------------------
# Issue #57: the status row. One height-1 widget, empty between turns, that
# names the live phase while a turn runs — a static "… label" with
# animations off (the headless default and the a11y setting), a braille
# spinner frame with them on, and a refresh clock that stops the moment the
# row empties.
# ---------------------------------------------------------------------------


class _StatusHost(App[None]):
    """A one-widget app: StatusLine needs a running app for its refresh clock."""

    def __init__(self, animations: str = "none") -> None:
        super().__init__()
        self.animation_level = animations

    def compose(self) -> ComposeResult:
        yield StatusLine()


async def test_the_status_row_is_empty_between_turns() -> None:
    """Mounted and idle the row renders nothing and runs no refresh clock."""
    async with _StatusHost().run_test() as pilot:
        line = pilot.app.query_one(StatusLine)
        await pilot.pause()
        assert line.render().plain == ""
        assert line.auto_refresh is None


async def test_the_status_row_names_the_phase_without_animation() -> None:
    """Animations off: the static "…" form — the a11y and headless path."""
    async with _StatusHost(animations="none").run_test() as pilot:
        line = pilot.app.query_one(StatusLine)
        line.set_status("running skill greeter")
        await pilot.pause()
        assert line.render().plain == "… running skill greeter"
        assert line.auto_refresh is None
        line.clear()
        await pilot.pause()
        assert line.render().plain == ""
        assert line.auto_refresh is None


async def test_the_status_row_spins_when_animations_are_on() -> None:
    """Animations on: a spinner frame prefixes the label and the clock runs."""
    async with _StatusHost(animations="full").run_test() as pilot:
        line = pilot.app.query_one(StatusLine)
        line.set_status("thinking")
        await pilot.pause()
        rendered = line.render().plain
        assert rendered.startswith(_SPINNER_FRAMES[0])
        assert rendered.endswith(" thinking")
        assert line.auto_refresh == _SPINNER_INTERVAL

        # The clock restarts with each phase, so the first frame after a new
        # phase is frame 0 again — the row never renders a stale frame time.
        line._started -= 4 * _SPINNER_INTERVAL
        frame = line.render().plain.split(" ", 1)[0]
        assert frame in _SPINNER_FRAMES
        assert frame != _SPINNER_FRAMES[0]

        line.clear()
        await pilot.pause()
        assert line.render().plain == ""
        assert line.auto_refresh is None



# ---------------------------------------------------------------------------
# Issue #125: the streaming flush path is O(1)-lookup and O(tail)-wrap. The
# counters below are the acceptance criteria's own shape — measured work,
# not wall-clock, so a slow box cannot flake them and a regressing build
# cannot pass them.
# ---------------------------------------------------------------------------


class _CountingBlocks(list):
    """A block list that counts the O(B) walks a flush must never make."""

    def __init__(self, iterable: Iterable[Any] = ()) -> None:
        super().__init__(iterable)
        self.iterations = 0
        self.index_calls = 0

    def __iter__(self):
        self.iterations += 1
        return super().__iter__()

    def index(self, value: Any, *args: Any) -> int:
        self.index_calls += 1
        return super().index(value, *args)


class _CountingWrapStream(MessageStream):
    """Counts the characters ``_wrap_lines`` is asked to wrap.

    That counter is the per-flush wrap work issue #125 is about: pre-fix,
    every flush re-wrapped the whole accumulated text (twice), post-fix only
    the appended suffix plus the un-settled tail.
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.wrapped_chars = 0

    def _wrap_lines(self, text: str, width: int) -> list[str]:
        self.wrapped_chars += len(text)
        return super()._wrap_lines(text, width)

    def _rich_wrap(self, text: str, width: int) -> list[str]:
        self.wrapped_chars += len(text)
        return super()._rich_wrap(text, width)


def test_streaming_flushes_do_not_scan_the_block_list() -> None:
    """A flush resolves the live block in O(1) — zero walks, zero ``index``.

    Pre-fix, every ``update_streaming`` paid *two* O(B) walks:
    ``_active_block``'s linear scan plus ``_blocks.index`` in
    ``_refresh_block`` — on a 10k-block session that is ~20k list hops per
    flush, on the event loop.
    """
    stream = _detached_stream()
    for i in range(10_000):
        stream.append_message("user", f"message {i}")
    counted = _CountingBlocks(stream._blocks)
    stream._blocks = counted

    stream.append_message("assistant", "", streaming=True)
    for i in range(100):
        stream.update_streaming(f"update {i} " * 3)  # old API: fails pre-fix
    assert counted.iterations == 0
    assert counted.index_calls == 0

    for i in range(100):
        stream.append_streaming(f"delta {i} ")  # the app's live path
    assert counted.iterations == 0
    assert counted.index_calls == 0
    # The counters are not passing on a no-op path: the block really holds
    # the last replace text plus every appended delta.
    expected = "update 99 " * 3 + "".join(f"delta {i} " for i in range(100))
    assert stream._blocks[-1].text == expected


def test_append_streaming_wraps_only_the_unsettled_tail() -> None:
    """Per flush the wrap work is the suffix (+ the one tail line), not the text."""
    chunks = [f"line {i} of the streamed reply\n" for i in range(40)]
    n = sum(len(chunk) for chunk in chunks)

    incremental = _CountingWrapStream()
    incremental.append_message("assistant", "", streaming=True)
    for chunk in chunks:
        incremental.append_streaming(chunk)
    # One wrap per newline-terminated chunk: the settled prefix is never
    # re-wrapped, so the total is O(n), not O(n x flushes).
    assert incremental.wrapped_chars <= n + len(chunks)

    # Contrast, same stream shape driven through the pre-fix replace API:
    # the wrap work is the whole accumulated text per flush.
    replacing = _CountingWrapStream()
    replacing.append_message("assistant", "", streaming=True)
    for k in range(1, len(chunks) + 1):
        replacing.update_streaming("".join(chunks[:k]))
    assert replacing.wrapped_chars >= 20 * n


def test_append_streaming_with_an_empty_suffix_is_a_noop() -> None:
    """Nothing to append: the waiting line survives an empty flush."""
    stream = _detached_stream()
    stream.append_message("assistant", "", streaming=True)
    assert stream.is_awaiting_first_delta
    stream.append_streaming("")
    assert stream.is_awaiting_first_delta
    assert stream._blocks[-1].text == ""

    stream.append_streaming("real text")
    assert not stream.is_awaiting_first_delta
    assert stream._blocks[-1].text == "real text"


#: The hostile shapes the property test draws: newlines, tabs, CJK (wide
#: cells), an emoji, and ANSI escape fragments that sanitize must
#: neutralise wherever a chunk boundary splits them. Drawn as multi-char
#: tokens so escape fragments really appear mid-text, then joined.
_STREAM_TOKENS = st.sampled_from(
    ["a", "b", " ", "\n", "\t", "界", "🙂", "wörp", "\x1b[", "31m", "]", "\x1b[0m", "0"]
)
_RAW_STREAM = st.lists(_STREAM_TOKENS, max_size=12).map("".join)


@given(raw=_RAW_STREAM, cuts=st.lists(st.integers(min_value=0, max_value=100), max_size=8))
@settings(max_examples=200, deadline=None)
def test_append_streaming_matches_the_full_replace_path(
    raw: str, cuts: list[int]
) -> None:
    """For arbitrary hostile text, incremental == replace after every append.

    The counts==strips spine the w3_a24 fix protects must hold on the
    append-only path too: the text is sanitized once (the app's per-turn
    sanitizer is the door, as in production), split at arbitrary chunk
    boundaries, and after *each* append the prefix-sum table must equal the
    full-replace stream driven with the same prefix — the merge rule in
    ``_extend_wrap`` is exactly what this property pins.
    """
    clean = sanitize(raw)
    incremental = _detached_stream()
    incremental.append_message("assistant", "", streaming=True)
    reference = _detached_stream()
    reference.append_message("assistant", "", streaming=True)

    boundaries = sorted({cut % (len(clean) + 1) for cut in cuts} | {0, len(clean)})
    pieces = [clean[start:end] for start, end in pairwise(boundaries)]

    consumed = 0
    for piece in pieces:
        incremental.append_streaming(piece)
        consumed += len(piece)
        reference.update_streaming(clean[:consumed])
        assert incremental.total_lines == reference.total_lines
        assert incremental._starts == reference._starts

    # The strips half of the invariant: what renders equals what was
    # counted, on both paths.
    width = incremental._content_width()
    incremental_count = incremental._starts[1] - incremental._starts[0]
    assert len(incremental._render_plain(incremental._blocks[0], width)) == incremental_count
    reference_count = reference._starts[1] - reference._starts[0]
    assert len(reference._render_plain(reference._blocks[0], width)) == reference_count
    # And the two paths agree on the rendered surface itself.
    assert [
        segment.text
        for strip in incremental._render_plain(incremental._blocks[0], width)
        for segment in strip
    ] == [
        segment.text
        for strip in reference._render_plain(reference._blocks[0], width)
        for segment in strip
    ]


# ---------------------------------------------------------------------------
# Session naming display (#62): the header's name segment and the session
# card's name-led first row — one shape, pinned where the widgets live.
# ---------------------------------------------------------------------------


class _HeaderHost(App[None]):
    """A one-widget app for the header (the rail host's shape)."""

    def __init__(self) -> None:
        super().__init__()
        self.register_theme(chat_theme())
        self.theme = CHAT_THEME_NAME

    def compose(self) -> ComposeResult:
        from paa.tui.chat.widgets import ChatHeader

        yield ChatHeader()


async def test_the_header_carries_the_name_beside_the_id() -> None:
    """``set_session(name=...)`` renders the name; ``None`` omits the
    segment so an unnamed session's bar is the bar it always was."""
    import uuid

    from rich.text import Text
    from textual.widgets import Static

    from paa.tui.chat.widgets import ChatHeader

    def _plain(widget: Static) -> str:
        content = widget.content
        return content.plain if isinstance(content, Text) else str(content)

    sid = uuid.uuid4()
    async with _HeaderHost().run_test() as pilot:
        header = pilot.app.query_one(ChatHeader)
        header.set_session(
            session_id=sid, isolated=True, model="echo", policy_mode="ask"
        )
        plain = _plain(header)
        assert "session " in plain
        assert "· isolated" in plain

        header.set_session(
            session_id=sid,
            isolated=True,
            model="echo",
            policy_mode="ask",
            name="apollo planning",
        )
        named = _plain(header)
        assert "apollo planning" in named
        assert str(sid)[:8] in named


async def test_a_session_card_leads_with_its_name() -> None:
    """A named session's card leads with the name (and the auto origin
    marker when the model chose it); an unnamed one is unchanged."""
    import uuid
    from datetime import UTC, datetime

    from rich.text import Text
    from textual.widgets import Static

    from paa.chat.session import NAME_SOURCE_MODEL, NAME_SOURCE_USER, ChatSessionRecord
    from paa.tui.chat.widgets import SessionCard

    def _static_plain(widget: Static) -> str:
        content = widget.content
        return content.plain if isinstance(content, Text) else str(content)

    def _record(**kwargs: object) -> ChatSessionRecord:
        base = dict(
            session_id=uuid.uuid4(),
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            scope="personal",
            mandate_ref=None,
            status="active",
            stopped_reason=None,
            model="echo",
            cross_session_episodic=False,
            turns_proposed=1,
            turns_completed=1,
            turns_failed=0,
            turns_cancelled=0,
            tokens_consumed=7,
            state_version=3,
        )
        base.update(kwargs)
        return ChatSessionRecord(**base)  # type: ignore[arg-type]

    named = SessionCard(
        _record(name="apollo planning", name_source=NAME_SOURCE_USER)
    )
    text = _static_plain(named._body)
    assert text.startswith("▸ apollo planning · session ")
    assert "· auto" not in text.split("\n")[0]

    auto = SessionCard(_record(name="apollo planning", name_source=NAME_SOURCE_MODEL))
    assert "· auto" in _static_plain(auto._body).split("\n")[0]

    unnamed = SessionCard(_record())
    assert _static_plain(unnamed._body).startswith("▸ session ")
