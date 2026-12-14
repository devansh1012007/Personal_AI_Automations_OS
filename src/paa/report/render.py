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

from typing import Any, cast

from paa.report.escape import _console_text, _md_scalar
from paa.report.model import REPORT_ITEMS, Item, ItemKey, RunReport
from paa.report.schema import REPORT_SCHEMA, REPORT_VERSION

__all__ = ["render_markdown", "render_text", "report_payload"]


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


def report_payload(report: RunReport) -> dict[str, Any]:
    """The ``paa-report/1`` JSON payload (T-009, W3-DEEP-01 §D1.4.2).

    The wire projection of the model: top-level ``report`` tag,
    ``report_version``, the verdict/state/exit fields the door already
    derived, and the eleven §6.2 blocks as an array — each block the
    model's own ``{value, present, absence_reason, provenance}`` shape
    plus its ``key`` (1..11, in spec order) and verbatim ``label``, so
    JSON, text and Markdown are projections of one object. Pure: no I/O,
    no derivation — the state and exit ride the report as data.
    """
    items: list[dict[str, Any]] = []
    for index, label in enumerate(REPORT_ITEMS, start=1):
        item = report.items.get(cast(ItemKey, str(index)))
        if item is None:
            item = Item(value="", present=False, absence_reason="not derived", provenance="live")
        items.append(
            {
                "key": str(index),
                "label": label,
                "value": item.value,
                "present": item.present,
                "absence_reason": item.absence_reason,
                "provenance": item.provenance,
            }
        )
    return {
        "report": REPORT_SCHEMA,
        "report_version": REPORT_VERSION,
        "generated_at": report.generated_at,
        "state": report.state,
        "bundle_id": report.bundle_id,
        "exit_code": report.exit_code,
        "items": items,
    }


def _md_inert(value: object) -> str:
    """One untrusted scalar as an inert Markdown code span.

    The two canonical helpers compose: :func:`_console_text` first (so the
    format characters a code span still *renders* — ANSI escapes, bidi
    overrides, line/paragraph separators — are flattened, never merely
    hidden), then :func:`_md_scalar` (single line, fence longer than any
    backtick run in the flattened value, lone surrogate refused).
    """
    return _md_scalar(_console_text(value))


def render_markdown(report: RunReport) -> str:
    """The Markdown projection: the state headline, then the eleven items.

    A pure function of a ``RunReport`` (the pr door composes its own
    title, check table and verification fence around this core). Every
    untrusted value — item value, absence reason, the state itself — is
    rendered through :func:`_md_inert`, so a hostile field can never
    become a heading, a link, an HTML block, a fence escape or a terminal
    directionality attack inside the pasted body.
    """
    lines: list[str] = [
        f"**State**: {_md_inert(report.state or 'unknown')} · "
        f"bundle {_md_inert(report.bundle_id or 'unknown')}",
        "",
    ]
    for index, label in enumerate(REPORT_ITEMS, start=1):
        name = label[:-1] if label.endswith(".") else label
        item = report.items.get(cast(ItemKey, str(index)))
        if item is not None and item.present:
            lines.append(f"{index}. **{name}**: {_md_inert(item.value)}")
        else:
            reason = item.absence_reason if item is not None else "not derived"
            lines.append(f"{index}. **{name}**: missing ({_md_inert(reason)})")
    return "\n".join(lines)
