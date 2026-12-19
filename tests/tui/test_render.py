"""Sanitizer contract for the shared text shaping (render.sanitize).

The plain surface writes sanitized model text **raw** to the terminal, so
anything ``sanitize`` lets through is executed by the terminal, not merely
displayed. Newlines and tabs are the documented passthrough set; every
other C0 control — carriage return included — must be dropped, because a
CR rewrites the current line and hostile text could forge a prompt or a
system note over the streamed reply.
"""

from __future__ import annotations

from paa.tui.chat.render import AnsiSanitizer, sanitize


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
