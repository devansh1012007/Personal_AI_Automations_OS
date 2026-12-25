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
"""

from __future__ import annotations

from rich.cells import cell_len
from textual.app import App, ComposeResult

from paa.tui.chat.render import RAIL_STATEMENT_WIDTH, truncate_cells
from paa.tui.chat.theme import CHAT_THEME_NAME, chat_theme
from paa.tui.chat.widgets import MemoryRail, MessageStream, RailFact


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
