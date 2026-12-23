"""Echo the tail of a failed child's output next to its run summary.

The observe bundle holds the whole transcript, but a report that ends in
``error_exit exit=1`` sends a user nowhere unless they know the layout. The
tail is the child's own text, so it is untrusted: controls are flattened and
credential shapes are redacted before it reaches a terminal.
"""

from __future__ import annotations

from pathlib import Path

from paa.models.base import redact
from paa.observe.bundle import read_bundle
from paa.report.escape import _console_text

__all__ = ["failure_tail"]

_MAX_LINES = 10
_MAX_LINE_CHARS = 300


def failure_tail(bundle_path: Path | str) -> list[str]:
    """Lines to print after a failed run; empty when there is no bundle path."""
    if not str(bundle_path):
        return []
    path = Path(bundle_path)
    try:
        bundle = read_bundle(path)
    except (OSError, ValueError, KeyError, TypeError):
        return [f"child output unavailable: cannot read {_console_text(path)}"]

    for name, stream in (
        ("stderr", bundle.transcript_stderr),
        ("stdout", bundle.transcript_stdout),
    ):
        if stream is None or not stream.text.strip():
            continue
        # Redact the whole text first: cutting lines could split a secret.
        lines = redact(stream.text).rstrip().splitlines()[-_MAX_LINES:]
        note = ", truncated at the capture cap" if stream.truncated else ""
        return [
            f"child {name} (last {len(lines)} line(s){note}):",
            *(f"  {_console_text(line)[:_MAX_LINE_CHARS]}" for line in lines),
            f"full text: {_console_text(path)} -> transcript.{name}.text",
        ]
    return ["the child wrote nothing to stderr or stdout"]
