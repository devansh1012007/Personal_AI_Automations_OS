"""A snapshot of everything the dashboard needs to render right now.

The dispatcher is pure: it takes a :class:`Snapshot` and returns a
:class:`CommandResult`. The runner rebuilds a snapshot after each completed command, so a command
never touches a concurrently refreshed view.

PLAN:integration-fix:P006 — the five named panels live here as nullable
fields. Empty panel values are omitted until populated. Panels are dashboard
render content, not dispatcher commands.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from paa.core.types import ComplexityModality, CorrelationId
from paa.ledger.replay import TaskPhase

__all__ = [
    "CorrelationRow",
    "Snapshot",
    "parse_correlation_id",
]


@dataclass(frozen=True)
class CorrelationRow:
    """A lightweight projection summary for one open task lineage."""

    correlation_id: CorrelationId
    phase: TaskPhase
    modality: ComplexityModality
    attempts: int
    tokens_consumed: int
    created_at: str | None = None
    goal_preview: str | None = None


@dataclass
class Snapshot:
    """Point-in-time view of the runtime, rebuilt after each command.

    PLAN:integration-fix:P006
    """

    rows: list[CorrelationRow] = field(default_factory=list)
    runtime_info: dict[str, Any] = field(default_factory=dict)
    # PLAN:integration-fix:P006 — five named panels, each independently
    # nullable. Empty values are omitted; populated values render their rows.
    # Types are deliberately left open
    # (``Any``): ``attention_top`` fills when the P-07 allocator lands, and
    # pinning a wider type today would couple the snapshot to a shape the
    # allocator has not chosen yet. Test constructors use ``rows=`` only, so
    # the ``None`` defaults keep existing call sites green.
    attention_top: Any = None
    memory_browser_counts: Any = None
    decision_tracker: Any = None
    autonomy_state: Any = None
    agent_monitor: Any = None
    tasks_error: str | None = None

    def row_for(self, correlation_id: CorrelationId | str) -> CorrelationRow | None:
        cid_str = str(correlation_id)
        for row in self.rows:
            if str(row.correlation_id) == cid_str:
                return row
        return None


def parse_correlation_id(value: str) -> CorrelationId:
    """Parse a correlation id string, returning a typed CorrelationId."""
    try:
        return CorrelationId(uuid.UUID(value))
    except ValueError as exc:
        raise ValueError(f"invalid correlation id: {value!r}") from exc
