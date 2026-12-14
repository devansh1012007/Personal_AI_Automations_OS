"""The §6.2 text renderer: pure, colour-free, markup-free.

``render_text`` is the one projection every human door prints — the
eleven labelled lines in :data:`paa.report.model.REPORT_ITEMS` order,
each ``N. <label>: <value>`` or ``N. <label>: missing (<absence_reason>)``.
It is a pure function of a :class:`~paa.report.model.RunReport`: no I/O,
no colour, no rich markup — the doors print it with ``markup=False`` so a
hostile value can never speak rich's markup language.

The local ``_flat_text`` duplicates ``cli/attest.py``'s ``_console_text``
semantics (ANSI escapes, bidi overrides and Unicode line/paragraph
separators are format characters with no place in a report line). The
parity test in ``tests/report/test_render.py`` pins the two
implementations equal until T-009 lifts the canonical helpers into
``paa.report.escape`` and this copy is deleted.
"""

from __future__ import annotations

import unicodedata
from typing import cast

from paa.report.model import REPORT_ITEMS, ItemKey, RunReport

__all__ = ["_flat_text", "render_text"]

_FLATTENED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})


def _flat_text(value: object) -> str:
    """Flatten terminal and format controls in untrusted text.

    Every string that reaches a rendered line goes through here: a
    hostile blob must not clear the terminal, spoof a second verdict line
    or smuggle a bidi override into the block.
    """
    text = "" if value is None else str(value)
    return "".join(
        " " if unicodedata.category(char) in _FLATTENED_CATEGORIES else char
        for char in text
    )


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
            lines.append(f"{index}. {name}: {_flat_text(item.value)}")
        else:
            reason = item.absence_reason if item is not None else "not derived"
            lines.append(f"{index}. {name}: missing ({_flat_text(reason)})")
    return "\n".join(lines)
