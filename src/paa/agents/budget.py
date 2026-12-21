"""The in-process step-budget ledger for delegated dispatch (spec §5.1, v1).

The dispatcher's budget gate is a *comparison* — ``steps_needed <=
budget_remaining`` — and a comparison is only as good as the number it
compares against. This module owns that number for delegated work: a
:class:`BudgetLedger` turns one grant's step budget into a reserve /
reconcile cycle so two concurrent children can never both spend the same
remaining steps.

**Reserve before launch.** A child's allowance is taken from the grant
*before* the child starts (the dispatcher reserves between its gates and
the slot acquire), so the remaining view strictly decreases at the moment
of commitment. A budget checked only after the work would be a budget
that has already been spent when it is consulted.

**Same key is the same reservation.** ``reserve`` is idempotent per
invocation key: reserving the same key twice returns the same
reservation and never double-spends. A redelivered dispatch decision
therefore cannot take a second allowance, and a released reservation can
be re-taken (the dispatcher's release-on-refusal is idempotent too).

**Unknown usage is recorded, never invented (unknown-usage-charges-the-
reservation-v1).** ``reconcile`` with ``actual_steps=None`` — the v1
state, because an in-process child does not report step counts — charges
the reservation it was granted and records the usage as unknown. PAA
does not invent a step count it did not observe, and it does not
retroactively widen the grant either: the reservation the child actually
launched under is the bound that held, so that is what the ledger keeps.
Known actuals are charged exactly, with an over-reserve released and an
under-reserve charged only up to what is still available.

**v1 scope, stated plainly.** The ledger is in-process: its reservations
and charges are not journaled (no new event types in this wave), so a
crash-resumed lineage rebuilds its accounting from the persisted grant
and starts unspent. Persisting reservations is a later wave's decision.
Thread-safety is a single :class:`threading.Lock`: every mutating method
is synchronous (no ``await`` inside the lock), so an event loop never
interleaves a half-applied update, and the lock additionally covers
threaded callers.

**Orthogonal to concurrency.** Budgets and the registry's concurrency
slots (:mod:`paa.agents.manifest`) bound different things: a slot bounds
how many invocations of one manifest may run *at once*, the budget bounds
how many steps they may *collectively spend*. Neither implies the other —
one slot may hold a child that spends the whole grant, and a whole budget
may be spent one slot at a time. The dispatcher spends both
independently, and this module knows nothing of slots.

Refusal semantics do not live here. The ledger answers ``granted`` or
not; *naming* a refusal (``BUDGET_EXCEEDED``) and journaling it is the
dispatcher's job (:mod:`paa.agents.dispatch`).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Final

__all__ = [
    "ABANDONED",
    "RECONCILED",
    "RELEASED",
    "RESERVED",
    "UNRESERVED",
    "BudgetLedger",
    "Reconciliation",
    "Reservation",
]

#: The lifecycle status of one invocation's record. ``reserved`` holds an
#: active allowance; ``released`` returns it for dispatch-gate retries;
#: ``abandoned`` records a proven no-launch refusal and is terminal;
#: ``reconciled`` settles launched work. ``unreserved`` is a completion
#: reported for an invocation this ledger never reserved.
RESERVED: Final = "reserved"
RELEASED: Final = "released"
ABANDONED: Final = "abandoned"
RECONCILED: Final = "reconciled"
UNRESERVED: Final = "unreserved"


@dataclass(frozen=True, slots=True)
class Reservation:
    """The outcome of one :meth:`BudgetLedger.reserve` call.

    ``granted`` is the enforcement answer the dispatcher turns into a
    refusal or an assignment. ``remaining_after`` is the ledger's
    remaining view *after* the call (unchanged on a refusal), or ``None``
    when the ledger is unbounded.
    """

    invocation_key: str
    steps: int
    granted: bool
    remaining_after: int | None


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """The outcome of one :meth:`BudgetLedger.reconcile` call.

    ``usage_steps`` is the observed step count, or ``None`` when the
    usage is unknown (the v1 default). ``charged_steps`` is what the
    ledger actually charged — the reservation when usage is unknown, the
    observed count (capped by availability for an under-reserved
    reservation) otherwise. ``status`` is ``reconciled`` for a settled
    invocation and ``unreserved`` for a completion this ledger never
    reserved, which is recorded as unknown usage and charged nothing.
    """

    invocation_key: str
    reserved_steps: int
    usage_steps: int | None
    charged_steps: int
    status: str


@dataclass(slots=True)
class _Invocation:
    """One invocation's mutable accounting row (behind the ledger's lock)."""

    steps: int
    status: str
    usage_steps: int | None = None
    charged_steps: int = 0


class BudgetLedger:
    """One grant's step budget, enforced by reservation (spec §5.1).

    Constructed with the grant's total step budget — ``None`` for the
    unbounded companion of the dispatcher's internal-unbudgeted compat
    rule, which records reservations but enforces nothing. Every state
    touch happens under one lock; the public methods are synchronous, so
    a caller on an event loop gets atomic updates without yielding.
    """

    def __init__(self, total_steps: int | None = None) -> None:
        if total_steps is not None and total_steps < 0:
            raise ValueError(f"total_steps must be non-negative, got {total_steps}")
        self._total: int | None = total_steps
        self._lock = threading.Lock()
        self._invocations: dict[str, _Invocation] = {}
        self._committed = 0
        self._unknown = 0

    # -- the remaining view -------------------------------------------------

    @property
    def remaining(self) -> int | None:
        """Steps still spendable: the total minus committed charges and
        active reservations. ``None`` when the ledger is unbounded."""
        with self._lock:
            return self._remaining_locked()

    @property
    def committed(self) -> int:
        """Steps irrevocably charged by reconciled invocations."""
        with self._lock:
            return self._committed

    @property
    def unknown_usage(self) -> int:
        """How many completions were recorded with unknown usage."""
        with self._lock:
            return self._unknown

    @property
    def invocations(self) -> tuple[Reconciliation, ...]:
        """A frozen snapshot of every invocation this ledger holds."""
        with self._lock:
            return tuple(
                Reconciliation(
                    invocation_key=key,
                    reserved_steps=row.steps,
                    usage_steps=row.usage_steps,
                    charged_steps=row.charged_steps,
                    status=row.status,
                )
                for key, row in sorted(self._invocations.items())
            )

    def _remaining_locked(self) -> int | None:
        if self._total is None:
            return None
        active = sum(
            row.steps
            for row in self._invocations.values()
            if row.status == RESERVED
        )
        return self._total - self._committed - active

    def _fits_locked(self, steps: int) -> bool:
        return self._total is None or steps <= (self._remaining_locked() or 0)

    # -- reserve / release / reconcile --------------------------------------

    def reserve(self, invocation_key: str, steps: int) -> Reservation:
        """Take ``steps`` from the grant for one invocation, before launch.

        Idempotent per key: an active reservation is returned as-is (same
        key, same steps, never a second spend); a released reservation is
        re-taken if it still fits; a reconciled or abandoned invocation is refused —
        its budget was already settled, and re-reserving it would spend
        the same invocation twice. A new reservation is granted only when
        it fits the remaining view, which is what makes the remaining
        strictly decrease at commitment: two concurrent children cannot
        each take the last step.
        """
        if steps < 0:
            raise ValueError(f"steps must be non-negative, got {steps}")
        with self._lock:
            existing = self._invocations.get(invocation_key)
            if existing is not None:
                if existing.status == RESERVED:
                    return Reservation(
                        invocation_key=invocation_key,
                        steps=existing.steps,
                        granted=True,
                        remaining_after=self._remaining_locked(),
                    )
                if existing.status in (RECONCILED, ABANDONED):
                    return Reservation(
                        invocation_key=invocation_key,
                        steps=existing.steps,
                        granted=False,
                        remaining_after=self._remaining_locked(),
                    )
                # released: the allowance is back in the pool; re-take it
                # at the newly requested size if it still fits.
                if not self._fits_locked(steps):
                    return Reservation(
                        invocation_key=invocation_key,
                        steps=steps,
                        granted=False,
                        remaining_after=self._remaining_locked(),
                    )
                existing.steps = steps
                existing.status = RESERVED
                return Reservation(
                    invocation_key=invocation_key,
                    steps=steps,
                    granted=True,
                    remaining_after=self._remaining_locked(),
                )
            if not self._fits_locked(steps):
                return Reservation(
                    invocation_key=invocation_key,
                    steps=steps,
                    granted=False,
                    remaining_after=self._remaining_locked(),
                )
            self._invocations[invocation_key] = _Invocation(
                steps=steps, status=RESERVED
            )
            return Reservation(
                invocation_key=invocation_key,
                steps=steps,
                granted=True,
                remaining_after=self._remaining_locked(),
            )

    def release(self, invocation_key: str) -> bool:
        """Give back one invocation's active reservation.

        Idempotent: releasing an unknown, already-released or already-
        reconciled key is a no-op returning ``False`` — only a live
        reservation returns ``True``. The dispatcher calls this when a
        refusal follows a reservation, so a refused dispatch never leaks
        the allowance it took.
        """
        with self._lock:
            existing = self._invocations.get(invocation_key)
            if existing is None or existing.status != RESERVED:
                return False
            existing.status = RELEASED
            return True

    def abandon(self, invocation_key: str) -> bool:
        """Settle a reservation for a child proven not to have launched.

        Unlike ``release()``, abandonment is terminal for this invocation
        key: a later unknown-usage reconciliation is a zero-charge no-op,
        and the same key cannot be re-reserved. A retry must mint a new
        invocation key so a stale completion cannot settle a newer launch.
        """
        with self._lock:
            existing = self._invocations.get(invocation_key)
            if existing is None or existing.status != RESERVED:
                return False
            existing.status = ABANDONED
            return True

    def reconcile(
        self, invocation_key: str, actual_steps: int | None = None
    ) -> Reconciliation:
        """Settle one invocation at completion.

        Unknown usage (``actual_steps=None``) charges the reservation and
        is recorded as unknown — the bound the child actually launched
        under, never an invented count. A known actual is charged
        exactly: an over-reserve releases its excess back to the grant,
        and an under-reserve charges the remainder only up to what is
        still available. Settling an unknown key records unknown usage
        and charges nothing — there is no reservation to settle, and
        charging one retroactively would invent an enforcement that never
        happened. Reconciling twice returns the first settlement.
        """
        if actual_steps is not None and actual_steps < 0:
            raise ValueError(f"actual_steps must be non-negative, got {actual_steps}")
        with self._lock:
            existing = self._invocations.get(invocation_key)
            if existing is None:
                self._unknown += 1
                return Reconciliation(
                    invocation_key=invocation_key,
                    reserved_steps=0,
                    usage_steps=actual_steps,
                    charged_steps=0,
                    status=UNRESERVED,
                )
            if existing.status == RECONCILED:
                return Reconciliation(
                    invocation_key=invocation_key,
                    reserved_steps=existing.steps,
                    usage_steps=existing.usage_steps,
                    charged_steps=existing.charged_steps,
                    status=RECONCILED,
                )
            if existing.status == ABANDONED:
                return Reconciliation(
                    invocation_key=invocation_key,
                    reserved_steps=existing.steps,
                    usage_steps=None,
                    charged_steps=0,
                    status=ABANDONED,
                )
            reserved = existing.steps
            was_active = existing.status == RESERVED
            # Deactivate first: the reservation rejoins the pool, so the
            # views below exclude this invocation's own allowance and never
            # draw into another live child's reservation.
            existing.status = RECONCILED
            if actual_steps is None:
                if was_active:
                    charge = reserved  # the bound the child launched under
                else:
                    # Released earlier: charge the bound only as far as the
                    # pool still covers it.
                    remaining_view = self._remaining_locked()
                    charge = (
                        min(reserved, remaining_view)
                        if remaining_view is not None
                        else reserved
                    )
                usage: int | None = None
                self._unknown += 1
            else:
                remaining_view = self._remaining_locked()
                if remaining_view is None:
                    # Unbounded ledger: every observed step is chargeable;
                    # there is no pool to cap against.
                    charge = actual_steps
                else:
                    free_beyond_own = remaining_view - reserved
                    charge = min(actual_steps, reserved + max(0, free_beyond_own))
                usage = actual_steps
            existing.usage_steps = usage
            existing.charged_steps = charge
            self._committed += charge
            return Reconciliation(
                invocation_key=invocation_key,
                reserved_steps=reserved,
                usage_steps=usage,
                charged_steps=charge,
                status=RECONCILED,
            )
