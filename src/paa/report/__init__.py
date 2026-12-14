"""``paa.report`` — the reviewer-report seam (spec P1.3, §6.2).

One model of the eleven §6.2 run-summary facts (:mod:`paa.report.model`)
and pure projections over it (:mod:`paa.report.render` for text; JSON and
Markdown renderers plus the ``paa-report/1`` contract land in T-009).
The layer never imports from ``paa.cli.*`` — CLI doors import this
package, never the reverse.
"""

from paa.report.model import (
    REPORT_ITEMS,
    Item,
    ItemKey,
    ItemProvenance,
    RunReport,
    from_record_outcome,
    from_thread_record,
    from_verification,
)
from paa.report.render import render_text

__all__ = [
    "REPORT_ITEMS",
    "Item",
    "ItemKey",
    "ItemProvenance",
    "RunReport",
    "from_record_outcome",
    "from_thread_record",
    "from_verification",
    "render_text",
]
