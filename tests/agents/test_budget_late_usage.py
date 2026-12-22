"""Late and repeated usage records at the budget settle (T-307).

INV-06 §(a)3's rule for a usage record that arrives after the settle: it must
not re-open it. ``BudgetLedger.reconcile`` is settle-once by construction —
the first settlement stands and a re-charge would double count — and these
pins hold that invariant at the exact shapes a late/repeated record takes:

* a child settled as unknown (the v1 state) whose late record arrives with a
  known actual — the first settlement (the reservation charged, usage
  unknown) is returned unchanged, nothing re-charges;
* the same late record delivered again — still unchanged;
* a late record for a key the ledger never reserved — no retroactive
  enforcement, charged nothing;
* the orchestrator's conversion rule (``_attested_usage_steps``) applied
  twice — the settle consumes the attestation once, never twice.

The *journal* half of the late-usage design (INV-06 §(a)3: an additive
correction row keyed by a fresh discriminator, deduped by usage digest)
needs a new ``EventType`` member (``SUBAGENT_CHILD_USAGE_LATE``) in
``paa/core/types.py`` — outside this task's write-set; the NEED is posted
in COMMS and recorded in the report. These ledger-level pins are the
charge-safety half: whatever journaling lands later, the ledger must keep
settling once.
"""

from __future__ import annotations

from paa.agents.budget import RECONCILED, BudgetLedger
from paa.agents.invocation import (
    InvocationOutcome,
    InvocationResult,
    InvocationUsage,
)
from paa.agents.orchestrator import _attested_usage_steps


class TestLateUsageDoesNotReopenTheSettle:
    def test_a_late_known_record_after_an_unknown_settle_changes_nothing(
        self,
    ) -> None:
        # The v1 state, then the late record: the first settlement is the
        # settlement — unknown usage charged the reservation, and the late
        # known actual cannot re-open it (a re-charge would double count).
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        first = ledger.reconcile("child-1")  # unknown — the child attested nothing
        late = ledger.reconcile("child-1", 4)  # the record arrived late, with a count
        assert late == first
        assert late.status == RECONCILED
        assert late.usage_steps is None
        assert late.charged_steps == 2
        assert ledger.committed == 2  # one charge, never two
        assert ledger.unknown_usage == 1
        assert ledger.remaining == 3

    def test_a_repeated_late_record_still_changes_nothing(self) -> None:
        # Redelivery of the same late record: idempotent, the same way the
        # first redelivery was.
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        first = ledger.reconcile("child-1")
        for _ in range(3):
            again = ledger.reconcile("child-1", 4)
            assert again == first
        assert ledger.committed == 2
        assert ledger.unknown_usage == 1

    def test_a_late_record_for_an_unreserved_key_charges_nothing(self) -> None:
        # There was no reservation to settle and no enforcement happened —
        # charging one retroactively would invent an enforcement that never
        # ran (the ledger's own rule, pinned for the late shape too). The
        # unreserved key never holds a row, so each late arrival is
        # recorded as a fresh unknown — charged nothing, ever.
        ledger = BudgetLedger(total_steps=5)
        settled = ledger.reconcile("ghost")
        late = ledger.reconcile("ghost", 3)
        assert settled.charged_steps == 0
        assert late.charged_steps == 0
        assert ledger.committed == 0
        assert ledger.remaining == 5
        assert ledger.unknown_usage == 2

    def test_the_unknown_charge_is_the_reservation_not_the_late_count(self) -> None:
        # The bound the child launched under is the charge — a late actual
        # larger than the reservation cannot widen it retroactively either.
        ledger = BudgetLedger(total_steps=5)
        ledger.reserve("child-1", 2)
        settled = ledger.reconcile("child-1")
        ledger.reconcile("child-1", 99)
        assert settled.charged_steps == 2
        assert ledger.remaining == 3


class TestTheSettleConsumesTheAttestationOnce:
    def test_the_conversion_rule_is_pure_over_repeated_reads(self) -> None:
        # The orchestrator's units rule (INV-06 §(a)2) is a pure function of
        # the attestation and the reservation: reading it twice — a
        # redelivered journal replay feeding the settle twice, say —
        # produces the same answer, and only the ledger's settle-once
        # guarantees the charge happens once. The pair of pins together is
        # the no-double-count accounting rule.
        result = InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved="T1",
            usage=InvocationUsage(prompt_tokens=3, completion_tokens=9),
        )
        first = _attested_usage_steps([result], reserved=5)
        again = _attested_usage_steps([result], reserved=5)
        assert first == again == 5

        unavailable = InvocationResult(
            outcome=InvocationOutcome.COMPLETED,
            evidence_tier_achieved="T1",
            usage=InvocationUsage(provenance="unavailable"),
        )
        assert _attested_usage_steps([unavailable], reserved=5) is None
        assert _attested_usage_steps([unavailable], reserved=5) is None

    def test_an_empty_attestation_is_honest_unknown(self) -> None:
        # No result ever returned — a refusal, a crash, a cancellation:
        # the late record never arrives, and the settle stays unknown.
        assert _attested_usage_steps([], reserved=5) is None
