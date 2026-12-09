"""Sanitizer contract for the shared text shaping (render.sanitize).

The plain surface writes sanitized model text **raw** to the terminal, so
anything ``sanitize`` lets through is executed by the terminal, not merely
displayed. Newlines and tabs are the documented passthrough set; every
other C0 control — carriage return included — must be dropped, because a
CR rewrites the current line and hostile text could forge a prompt or a
system note over the streamed reply.
"""

from __future__ import annotations

from paa.tui.chat.render import sanitize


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
