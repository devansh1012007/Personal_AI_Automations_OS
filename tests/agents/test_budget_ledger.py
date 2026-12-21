"""The in-process step-budget ledger — reserve, reconcile, never double-spend.

Every test here pins one rule of :mod:`paa.agents.budget`: the
reserve-before-launch decrease, per-key idempotency (same key is the same
reservation), the unknown-usage charge rule, over/under reconciliation,
monotonicity under concurrency, and the unbounded companion of the
dispatcher's ``internal-unbudgeted-compat-v1`` rule. No refusal semantics
live here — the ledger answers granted or not; naming the refusal is the
dispatcher's job — so every granted/refused answer below is checked
against the remaining view, not against exceptions.
"""

from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

from paa.agents.budget import (
    ABANDONED,
    RECONCILED,
    RELEASED,
    RESERVED,
    UNRESERVED,
    BudgetLedger,
    Reconciliation,
    Reservation,
)


class TestReserveBeforeLaunch:
    def test_a_reservation_within_the_grant_decreases_remaining(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        reservation = ledger.reserve("child-1", 2)
        assert reservation == Reservation(
            invocation_key="child-1", steps=2, granted=True, remaining_after=3
        )
        assert ledger.remaining == 3

    def test_a_reservation_beyond_the_grant_is_refused_without_a_charge(self) -> None:
        ledger = BudgetLedger(total_steps=1)
        reservation = ledger.reserve("child-1", 2)
        assert reservation.granted is False
        assert reservation.remaining_after == 1
        assert ledger.remaining == 1  # a refusal leaves the grant untouched
        assert ledger.invocations == ()  # and records no invocation

    def test_reservations_accumulate_across_children(self) -> None:
        ledger = BudgetLedger(total_steps=3)
        assert ledger.reserve("child-1", 2).granted is True
        assert ledger.reserve("child-2", 1).granted is True
        assert ledger.reserve("child-3", 1).granted is False  # the last step is taken
        assert ledger.remaining == 0

    def test_a_negative_reservation_is_a_caller_breach(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        try:
            ledger.reserve("child-1", -1)
        except ValueError as exc:
            assert "non-negative" in str(exc)
        else:
            raise AssertionError("a negative step count must be refused")

    def test_a_zero_step_invocation_is_granted_and_charges_nothing(self) -> None:
        ledger = BudgetLedger(total_steps=2)
        reservation = ledger.reserve("child-1", 0)
        assert reservation.granted is True
        assert ledger.remaining == 2


class TestSameKeyIsTheSameReservation:
    def test_reserving_the_same_key_twice_never_double_spends(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        first = ledger.reserve("child-1", 2)
        second = ledger.reserve("child-1", 2)
        assert second == first  # same key, same reservation, same answer
        assert ledger.remaining == 3  # one reservation, not two

    def test_a_reconciled_invocation_cannot_reserve_again(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        ledger.reconcile("child-1", 2)
        again = ledger.reserve("child-1", 2)
        assert again.granted is False  # the invocation's budget was settled
        assert ledger.remaining == 3

    def test_a_released_reservation_can_be_taken_again(self) -> None:
        """The dispatcher's release-on-refusal flow: reserve, refuse a gate,
        release, and the next candidate re-takes the same allowance."""
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        assert ledger.release("child-1") is True
        assert ledger.remaining == 5
        retaken = ledger.reserve("child-1", 2)
        assert retaken.granted is True
        assert retaken.steps == 2
        assert ledger.remaining == 3


class TestReconcileAtCompletion:
    def test_an_over_reserve_releases_its_excess(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 3)
        settled = ledger.reconcile("child-1", 1)
        assert settled == Reconciliation(
            invocation_key="child-1",
            reserved_steps=3,
            usage_steps=1,
            charged_steps=1,
            status=RECONCILED,
        )
        assert ledger.remaining == 4  # two reserved steps came back
        assert ledger.committed == 1

    def test_an_exact_reservation_settles_without_a_remainder(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 3)
        settled = ledger.reconcile("child-1", 3)
        assert settled.charged_steps == 3
        assert ledger.remaining == 2

    def test_an_under_reserve_charges_the_remainder_up_to_available(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        settled = ledger.reconcile("child-1", 4)
        assert settled.usage_steps == 4
        assert settled.charged_steps == 4  # 2 reserved + 2 available
        assert ledger.remaining == 1

    def test_an_under_reserve_is_capped_by_what_is_still_available(self) -> None:
        """Two live children: the first's under-reserve may only draw what
        the grant still holds beyond the second's reservation."""
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        ledger.reserve("child-2", 2)  # holds 2 more; 1 step free
        settled = ledger.reconcile("child-1", 5)
        assert settled.charged_steps == 3  # 2 reserved + the 1 free step
        assert ledger.remaining == 0  # child-2's reservation still holds

    def test_unknown_usage_charges_the_reservation_and_is_recorded_so(
        self,
    ) -> None:
        """unknown-usage-charges-the-reservation-v1: an in-process child
        that reports no step count is charged the bound it actually
        launched under — never an invented count, never a retroactive
        widening of the grant."""
        ledger = BudgetLedger(total_steps=5)
        before = ledger.remaining
        ledger.reserve("child-1", 2)
        settled = ledger.reconcile("child-1")
        assert settled.usage_steps is None
        assert settled.charged_steps == 2
        assert settled.status == RECONCILED
        assert ledger.remaining == before - 2  # enforcement unchanged
        assert ledger.unknown_usage == 1

    def test_a_completion_for_an_unreserved_key_is_recorded_as_unknown(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        settled = ledger.reconcile("ghost", 3)
        assert settled.status == UNRESERVED
        assert settled.charged_steps == 0  # no retroactive enforcement
        assert ledger.remaining == 5
        assert ledger.unknown_usage == 1

    def test_reconciling_twice_returns_the_first_settlement(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        first = ledger.reconcile("child-1", 1)
        second = ledger.reconcile("child-1", 4)
        assert second == first
        assert ledger.committed == 1  # one charge, not two


class TestRelease:
    def test_release_is_idempotent_and_refuses_nothing(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        assert ledger.release("child-1") is True
        assert ledger.release("child-1") is False
        assert ledger.release("ghost") is False
        assert ledger.remaining == 5

    def test_a_released_reservation_does_not_leak_on_late_reconcile(self) -> None:
        """A reservation that was released (a refusal after reserving) and
        completed anyway: the known usage charges only what the pool can
        cover — the pool already holds the released allowance."""
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 3)
        ledger.release("child-1")
        settled = ledger.reconcile("child-1", 4)
        assert settled.charged_steps == 4  # capped by the 5-step pool
        assert ledger.remaining == 1

    def test_an_unknown_completion_after_release_charges_the_bound(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 3)
        ledger.release("child-1")
        settled = ledger.reconcile("child-1")
        assert settled.charged_steps == 3
        assert ledger.remaining == 2
        assert ledger.unknown_usage == 1


class TestMonotonicUnderConcurrency:
    async def test_two_concurrent_reserves_cannot_both_take_the_last_step(
        self,
    ) -> None:
        """Reserve-before-launch makes remaining strictly decrease at
        commitment: two children racing for a one-step grant get exactly
        one allowance between them."""
        ledger = BudgetLedger(total_steps=1)

        async def reserve(key: str) -> Reservation:
            return ledger.reserve(key, 1)

        first, second = await asyncio.gather(reserve("child-1"), reserve("child-2"))
        granted = [r for r in (first, second) if r.granted]
        assert len(granted) == 1
        assert ledger.remaining == 0

    async def test_concurrent_reserves_never_oversubscribe_the_grant(self) -> None:
        ledger = BudgetLedger(total_steps=4)

        async def reserve(index: int) -> Reservation:
            return ledger.reserve(f"child-{index}", 1)

        results = await asyncio.gather(*(reserve(index) for index in range(8)))
        granted = sum(1 for r in results if r.granted)
        assert granted == 4  # every step taken exactly once
        assert ledger.remaining == 0


class TestMonotonicUnderRealThreads:
    """Real threads, not gather-shaped coroutines.

    The asyncio tests above cannot fail for the concurrency they claim to
    test: ``reserve`` never awaits, so ``asyncio.gather`` over it runs the
    calls sequentially on one task. The barrier below makes real threads
    actually collide inside the ledger — the shape the single
    ``threading.Lock`` exists for. The asyncio tests are kept: they pin
    the same invariant at the coroutine boundary and cost nothing.
    """

    def test_threads_reserving_concurrently_never_oversubscribe_the_grant(
        self,
    ) -> None:
        """Eight threads released through one barrier against a four-step
        grant: exactly four allowances, each child that passed holding its
        full amount, the grant never oversubscribed."""
        ledger = BudgetLedger(total_steps=4)
        threads = 8
        barrier = threading.Barrier(threads)

        def reserve(index: int) -> Reservation:
            barrier.wait()
            return ledger.reserve(f"child-{index}", 1)

        with ThreadPoolExecutor(max_workers=threads) as pool:
            results = list(pool.map(reserve, range(threads)))

        granted = [r for r in results if r.granted]
        assert len(granted) == 4  # every step taken exactly once
        assert all(r.steps == 1 for r in granted)
        assert ledger.remaining == 0
        assert (
            sum(
                row.reserved_steps
                for row in ledger.invocations
                if row.status == RESERVED
            )
            == 4
        )

    def test_threads_racing_for_one_step_get_exactly_one_allowance(self) -> None:
        """The strongest shape of the invariant: a one-step grant hit by
        six simultaneous reserves yields exactly one granted reservation."""
        ledger = BudgetLedger(total_steps=1)
        threads = 6
        barrier = threading.Barrier(threads)

        def reserve(index: int) -> Reservation:
            barrier.wait()
            return ledger.reserve(f"child-{index}", 1)

        with ThreadPoolExecutor(max_workers=threads) as pool:
            results = list(pool.map(reserve, range(threads)))

        assert sum(1 for r in results if r.granted) == 1
        assert ledger.remaining == 0


class TestTheUnboundedLedger:
    def test_an_unbounded_ledger_records_but_never_refuses(self) -> None:
        """``total_steps=None`` is the companion of the dispatcher's
        ``internal-unbudgeted-compat-v1`` rule: reservations are recorded
        so completions reconcile, but nothing is enforced."""
        ledger = BudgetLedger(total_steps=None)
        assert ledger.remaining is None
        assert ledger.reserve("child-1", 10**6).granted is True
        assert ledger.remaining is None
        settled = ledger.reconcile("child-1", 2)
        assert settled.charged_steps == 2
        assert ledger.remaining is None

    def test_a_negative_total_is_a_caller_breach(self) -> None:
        try:
            BudgetLedger(total_steps=-1)
        except ValueError as exc:
            assert "non-negative" in str(exc)
        else:
            raise AssertionError("a negative total must be refused")

    def test_every_invocation_is_snapshotted_with_its_status(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-2", 1)
        ledger.reserve("child-1", 1)
        ledger.release("child-1")
        snapshot = ledger.invocations
        assert [row.invocation_key for row in snapshot] == [
            "child-1",
            "child-2",
        ]  # sorted, so the evidence is reproducible
        assert snapshot[0].status == RELEASED
        assert snapshot[1].status == RESERVED
        assert snapshot[1].reserved_steps == 1


class TestAbandonBeforeLaunch:
    def test_an_abandoned_reservation_reconciles_without_charge(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 3)

        assert ledger.abandon("child-1") is True
        assert ledger.remaining == 5
        settled = ledger.reconcile("child-1")

        assert settled.status == ABANDONED
        assert settled.reserved_steps == 3
        assert settled.usage_steps is None
        assert settled.charged_steps == 0
        assert ledger.committed == 0
        assert ledger.unknown_usage == 0

    def test_an_abandoned_invocation_key_is_terminal(self) -> None:
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        assert ledger.abandon("child-1") is True

        # The same idempotency key cannot be reused for a later launch.
        assert ledger.reserve("child-1", 2).granted is False
        assert ledger.abandon("child-1") is False
        assert ledger.remaining == 5

