"""The §6.2 text renderer: pure, colour-free, markup-free.

``render_text`` is the one projection every human door prints — the
eleven labelled lines in :data:`paa.report.model.REPORT_ITEMS` order,
each ``N. <label>: <value>`` or ``N. <label>: missing (<absence_reason>)``.
It is a pure function of a :class:`~paa.report.model.RunReport`: no I/O,
no colour, no rich markup — the doors print it with ``markup=False`` so a
hostile value can never speak rich's markup language.

Untrusted values are flattened through the canonical escape helpers in
:mod:`paa.report.escape` (lifted there from ``cli/attest.py`` in T-009,
W3-DEEP-01 §D1.4.4): ANSI escapes, bidi overrides and Unicode
line/paragraph separators are format characters with no place in a
report line.
"""

from __future__ import annotations

from typing import cast

from paa.report.escape import _console_text
from paa.report.model import REPORT_ITEMS, ItemKey, RunReport

__all__ = ["render_text"]


def render_text(report: RunReport) -> str:
    """The eleven labelled lines, in ``REPORT_ITEMS`` order.

    Present items render ``N. <label>: <value>``; absent items render
    ``N. <label>: missing (<absence_reason>)`` — a named absence, never a
    blank. The label's verbatim trailing full stop is dropped where the
    colon composes the line.
    """
    lines: list[str] = []
    for index, label in enumerate(REPORT_ITEMS, start=1):
        name = label[:-1] if label.endswith(".") else label
        item = report.items.get(cast(ItemKey, str(index)))
        if item is not None and item.present:
            lines.append(f"{index}. {name}: {_console_text(item.value)}")
        else:
            reason = item.absence_reason if item is not None else "not derived"
            lines.append(f"{index}. {name}: missing ({_console_text(reason)})")
    return "\n".join(lines)
