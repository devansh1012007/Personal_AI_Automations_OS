"""Sanitizer contract for the shared text shaping (render.sanitize).

The plain surface writes sanitized model text **raw** to the terminal, so
anything ``sanitize`` lets through is executed by the terminal, not merely
displayed. Newlines and tabs are the documented passthrough set; every
other C0 control — carriage return included — must be dropped, because a
CR rewrites the current line and hostile text could forge a prompt or a
system note over the streamed reply.

The truncate_cells half of the module is the one display-cell truncation
oracle both chat surfaces share (issue #122): the plain rail used to slice
by codepoints while the TUI rail measured display cells, so the same
CJK statement rendered at twice the bound on the plain side. The helper's
contract is pinned here, at the shared home, so the surfaces cannot drift
apart again — the failure mode the issue reports is exactly "two copies,
one fixed, one not".
"""

from __future__ import annotations

from rich.cells import cell_len

from paa.tui.chat.render import (
    RAIL_STATEMENT_WIDTH,
    AnsiSanitizer,
    sanitize,
    truncate_cells,
)


def test_carriage_return_is_stripped() -> None:
    """0x0D cannot rewrite the terminal line (MEDIUM W3-A22)."""
    assert sanitize("honest\rEVIL: ") == "honestEVIL: "
    assert sanitize("line one\r\nline two") == "line one\nline two"


def test_newline_and_tab_still_pass_through() -> None:
    assert sanitize("a\nb") == "a\nb"
    assert sanitize("a\tb") == "a\tb"


def test_other_c0_controls_and_escapes_still_stripped() -> None:
    # NUL is in the strip range, so it is dropped outright.
    assert sanitize("a\x00b") == "ab"
    assert sanitize("a\x07b") == "ab"
    assert sanitize("a\x1b[31mred\x1b[0m") == "ared"


def test_incremental_sanitizer_rejects_escape_sequences_split_between_chunks() -> None:
    """No split point may let a terminal command survive."""
    payloads = (
        "before\x1b[2Jafter",
        "before\x1b]52;c;clipboard\x07after",
        "before\x1bP1;2|device-control\x1b\\after",
        "before\x9b2Jafter",
    )
    for payload in payloads:
        for split in range(len(payload) + 1):
            sanitizer = AnsiSanitizer()
            output = sanitizer.feed(payload[:split]) + sanitizer.feed(payload[split:])
            sanitizer.finish()
            assert output == "beforeafter", (repr(payload), split, repr(output))


def test_incremental_sanitizer_discards_incomplete_escape_at_end() -> None:
    sanitizer = AnsiSanitizer()
    assert sanitizer.feed("safe\x1b[") == "safe"
    sanitizer.finish()
    assert sanitizer.feed("next") == "next"


# ---------------------------------------------------------------------------
# truncate_cells — the shared display-cell truncation (issue #122)
# ---------------------------------------------------------------------------


def test_truncate_cells_bounds_wide_glyphs_to_the_width_in_cells() -> None:
    """CJK and emoji are one codepoint but two cells; the bound is cells."""
    for source in ("界" * 30, "🙂" * 30, "a界b" * 20):
        truncated = truncate_cells(source, 34)
        assert cell_len(truncated) <= 34
        assert truncated.endswith("…")


def test_truncate_cells_preserves_text_within_the_bound() -> None:
    """Short text is returned unchanged — no ellipsis, no padding."""
    assert truncate_cells("short fact", 34) == "short fact"
    assert truncate_cells("界" * 17, 34) == "界" * 17  # exactly 34 cells
    assert truncate_cells("", 34) == ""


def test_truncate_cells_collapses_non_positive_widths() -> None:
    assert truncate_cells("anything", 0) == ""
    assert truncate_cells("anything", -3) == ""


def test_truncate_cells_bounds_the_memory_statement_preview() -> None:
    """The /memory and modal previews are 60 cells, not 60 codepoints."""
    assert cell_len(truncate_cells("界" * 40, 60)) <= 60


def test_truncate_cells_leaves_newlines_to_the_callers() -> None:
    """Both rail surfaces flatten newlines themselves; the helper only measures."""
    assert truncate_cells("a\nb", 10) == "a\nb"


def test_rail_statement_width_is_the_bound_both_surfaces_share() -> None:
    """The rail's bound lives in render once — 34 cells, the TUI rail's own."""
    assert RAIL_STATEMENT_WIDTH == 34
