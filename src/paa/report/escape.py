"""The untrusted-text escape helpers — the one canonical implementation.

Lifted **verbatim** (bodies and docstrings) from ``src/paa/cli/attest.py``
in T-009 (W3-DEEP-01 §D1.4.4). Every surface that prints a value an
adversary may have influenced — a bundle field, a harness argv, an
attest error, a warning — flattens terminal/format controls through
:func:`_console_text` before the string reaches a console, and renders
markdown-bound scalars through :func:`_md_scalar` (an inert single-line
code span whose fence is longer than any backtick run in the value).

They live here, not in the CLI module, because the layering rule
(W3-DEEP-01 §D1.1) forbids ``paa.report`` from importing ``paa.cli.*``:
a renderer that imported its escaping from a CLI module would point the
report layer upward. The CLI imports the helpers back from this module
— one implementation, two consumers, pinned by
``tests/report/test_render.py::test_the_flattener_matches_the_attest_escape_discipline``.
"""

from __future__ import annotations

__all__ = ["_console_text", "_longest_backtick_run", "_md_scalar", "_plain_text"]


def _console_text(value: object) -> str:
    """Flatten terminal and format controls in untrusted CLI text."""
    import unicodedata

    text = "" if value is None else str(value)
    # ANSI escapes, bidi overrides and Unicode line/paragraph separators
    # are all format characters with no place in a refusal line: a hostile
    # blob role must not clear the terminal or spoof a second verdict.
    return "".join(
        " " if unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} else char
        for char in text
    )


def _plain_text(value: object) -> str:
    """One untrusted scalar as one line of text, with no controls."""
    text = "" if value is None else str(value)
    # One scalar must never become a new markdown line, a reference
    # definition or an HTML block: flatten every C0 control (including
    # NUL and newlines), DEL and the C1 range before it reaches a
    # template — the same Cc coverage _console_text applies, so the
    # markdown-bound path is never the more permissive one.
    text = "".join(
        " " if ord(char) < 0x20 or 0x7F <= ord(char) <= 0x9F else char for char in text
    )
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as exc:
        # A lone surrogate can come out of a JSON escape; writing it to
        # --out would fail with a traceback, so refuse it here instead.
        raise ValueError("a bundle field is not UTF-8 encodable") from exc
    return text


def _longest_backtick_run(text: str) -> int:
    longest = 0
    run = 0
    for char in text:
        if char == "`":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    return longest


def _md_scalar(value: object) -> str:
    """Render one untrusted value as an inert, single-line code span."""
    text = _plain_text(value)
    # A delimiter longer than any backtick run in the value cannot be
    # closed by the value. CommonMark strips one space at each end, so
    # padding keeps leading/trailing backticks inert without changing how
    # ordinary text renders.
    fence = "`" * (_longest_backtick_run(text) + 1)
    return f"{fence} {text} {fence}"
