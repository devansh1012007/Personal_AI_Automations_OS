"""The ledger-stall watchdog — is an *active* run still writing? (H3.3).

The ledger is append-only and every run journals its own progress, so
"the run is alive" and "the ledger is moving" are the same fact — which
makes **the ledger going quiet on an open lineage** a detectable failure:
a crash that took the writer down without a terminal event, a wedged
dispatch loop, a worker stuck before its next journal row. The recovery
sweep (:mod:`paa.ledger.recovery`) fixes *known* interruption points; this
watchdog is the honest net for everything the sweep does not model — it
reads only the head projection and answers one question with named
verdicts:

* ``HEALTHY`` — there are open lineages and at least one was touched
  within the stale window. Note what this deliberately does NOT say: not
  "the ledger is healthy", not "no run is stuck". It says the *observed
  activity* is inside the window. A stuck run that still journals
  heartbeats looks healthy here; that is the watchdog's contract, not a
  blind spot to paper over.
* ``STALLED(n_seconds)`` — the *oldest* open lineage's last write is
  ``n_seconds`` old, past the window. The verdict names the lineage and
  its age; it does not speculate about why.
* ``NO_ACTIVE_RUN`` — the head projection holds no non-terminal lineage.
  There is nothing to watch; this is a normal state between runs, and a
  caller that expected work says so itself.

Determinism is the point of the injectable clock: the verdict is a pure
function of (head projection, window, now), so a test drives the same
verdicts a daemon sees by passing a fake ``now`` — no sleeps, no races,
no flaky CI. Nothing here raises on an odd ledger: a lineage it cannot
read degrades to being skipped, and an empty projection is
``NO_ACTIVE_RUN``, not an exception.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from paa.ledger.store import CorrelationHead, LedgerStore

__all__ = ["StallVerdict", "StallWatchdog", "WatchdogStatus"]


class WatchdogStatus(str, enum.Enum):
    """The named verdicts. A caller branches on these, never on prose."""

    HEALTHY = "healthy"
    STALLED = "stalled"
    NO_ACTIVE_RUN = "no_active_run"


@dataclass(frozen=True, slots=True)
class StallVerdict:
    """One watchdog answer, with the evidence the verdict rests on.

    ``status`` is the branch. ``stalled_seconds`` carries the age the
    verdict is about: for ``STALLED`` the stale open lineage's age; for
    ``HEALTHY`` the freshest open lineage's age (the time since the last
    observed event — the number inside the window); ``None`` for
    ``NO_ACTIVE_RUN``. ``correlation_id`` names the lineage the verdict is
    about (the stalest for ``STALLED``, the freshest for ``HEALTHY``);
    ``open_runs`` is the observed open count for both activity verdicts.
    """

    status: WatchdogStatus
    stalled_seconds: float | None = None
    correlation_id: str | None = None
    open_runs: int | None = None

    def render(self) -> str:
        """The one-line form — the ``paa doctor`` row's cell, and a log line."""
        if self.status is WatchdogStatus.NO_ACTIVE_RUN:
            return "no active run (nothing to watch)"
        if self.status is WatchdogStatus.STALLED:
            assert self.stalled_seconds is not None  # narrowed by the constructor paths
            assert self.correlation_id is not None
            return (
                f"STALLED {self.stalled_seconds:.0f}s since the last event on "
                f"{self.correlation_id} ({self.open_runs} open run(s))"
            )
        assert self.correlation_id is not None
        return (
            f"healthy — last event {self.stalled_seconds:.0f}s ago on "
            f"{self.correlation_id} ({self.open_runs} open run(s))"
        )

    def to_json(self) -> dict[str, Any]:
        """The machine form, ``None``s kept (an absent fact stays absent)."""
        return {
            "status": self.status.value,
            "stalled_seconds": self.stalled_seconds,
            "correlation_id": self.correlation_id,
            "open_runs": self.open_runs,
        }


class StallWatchdog:
    """Answers "is an open lineage still writing?" from the head projection.

    Constructed with the store and a stale window; ``check()`` is called
    whenever the answer is wanted (a daemon tick, a ``paa doctor`` row, a
    test). The clock is injected — production passes the default UTC
    ``now``, tests pass whatever time they want the verdict evaluated at.
    """

    def __init__(
        self,
        store: LedgerStore,
        *,
        stale_after_s: float = 300.0,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Wire the watchdog.

        ``stale_after_s`` is the window of silence after which an open
        lineage counts as stalled — 300 s by default, five minutes of no
        journal writes on a lineage that claims to be alive. ``now`` is
        the injectable clock; ``None`` uses the real UTC wall clock, and
        everything else about the verdict is I/O- and time-independent.
        """
        if stale_after_s < 0:
            raise ValueError(
                f"stale_after_s must be non-negative, got {stale_after_s}"
            )
        self._store = store
        self._stale_after_s = float(stale_after_s)
        self._now = now or (lambda: datetime.now(UTC))

    async def check(self) -> StallVerdict:
        """Read the head projection and return the named verdict.

        Total over the projection's states: open lineages inside the
        window → ``HEALTHY`` (reported against the *freshest* open
        lineage, the one whose activity the verdict rests on); any open
        lineage past the window → ``STALLED`` (reported against the
        *stalest* one — the earliest evidence of the problem, not the
        loudest); none open at all → ``NO_ACTIVE_RUN``.
        """
        from paa.ledger.recovery import open_task_correlations

        heads = await open_task_correlations(self._store, limit=None)
        if not heads:
            return StallVerdict(status=WatchdogStatus.NO_ACTIVE_RUN)
        now = self._now()
        freshest: CorrelationHead | None = None
        freshest_age = 0.0
        stalest: CorrelationHead | None = None
        stalest_age = 0.0
        for head in heads:
            age = max(0.0, (now - head.updated_at).total_seconds())
            if freshest is None or age < freshest_age:
                freshest, freshest_age = head, age
            if age > stalest_age:
                stalest, stalest_age = head, age
        assert freshest is not None and stalest is not None  # heads was non-empty
        if stalest_age > self._stale_after_s:
            return StallVerdict(
                status=WatchdogStatus.STALLED,
                stalled_seconds=stalest_age,
                correlation_id=str(stalest.correlation_id),
                open_runs=len(heads),
            )
        return StallVerdict(
            status=WatchdogStatus.HEALTHY,
            stalled_seconds=freshest_age,
            correlation_id=str(freshest.correlation_id),
            open_runs=len(heads),
        )
