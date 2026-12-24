"""The ambient intake's ledger boundary — exactly-once trigger journaling.

Spec §6.3 fault class 5 ("duplicate trigger/redelivery and exactly-once
intake effects") at the boundary W0-INV-08 named as unpinned: no test
journals ``TRIGGER_RECEIVED`` / ``ELIGIBILITY_DECIDED`` through the real
:class:`~paa.ledger.store.LedgerStore` under the designed producer
contract. That contract (``paa/core/types.py``, the ADR-0061 §2 wording)
is: the producer journals both events back-to-back per trigger under the
ADR-0008 key — ``attempt=0``, discriminator ``trigger:<trigger_id>:<kind>``
— so a redelivered append dedupes, and a received-without-decided row is
exactly the crash-between marker the digest surfaces.

No production consumer exists yet (D-008, the documented ambient-producer
gap); these tests pin the *store-level contract* through a test-local
reference producer, so the wiring that eventually lands cannot silently
break it. The reference producer's one non-obvious decision: the lineage
id is derived deterministically from the trigger id (uuid5 in a fixed
namespace). A redelivery — including one that arrives after a process
restart, with fresh event ids and a moved clock — must land on the *same*
lineage and the *same* idempotency key, or the append would not dedupe;
a randomly minted correlation id would make every redelivery look novel.
The intake guard's own determinism (``evaluate``, pinned in
``test_intake_guard.py::test_evaluate_is_deterministic_given_the_same_now``)
is the other half: the same trigger re-decides byte-identically, so the
redelivered pair is a genuine duplicate, not a new fact.

The digest fold (``build_digest``) is already pinned over payload
dataclasses (``test_notification_policy.py``); here it closes the loop
over rows read back from the real store.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from paa.ambient.intake import (
    DECISION_TASK_CREATED,
    IntakeDecision,
    IntakePolicy,
    StaticRuleMatcher,
    TriggerPayload,
    TriggerRule,
    evaluate,
)
from paa.ambient.notify import build_digest
from paa.config import AmbientSettings, TelegramChannelSettings
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore

NOW = datetime(2026, 12, 21, 8, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 21, 8, 5, tzinfo=UTC)
"""The clock has moved between the first attempt and the redelivery."""

#: The fixed uuid5 namespace a trigger's ledger lineage is derived in. The
#: value itself is arbitrary (it only has to be constant); what matters is
#: that derivation is a pure function of the trigger id, so the journaling
#: attempt after a restart — with no in-memory state at all — re-derives the
#: same lineage and therefore the same idempotency key.
TRIGGER_NAMESPACE = uuid.UUID("58d29a7e-6d31-4f8b-9a44-1b0c5d3e9f20")


def _lineage_for(trigger_id: str) -> uuid.UUID:
    """One deterministic ledger lineage per trigger (the producer contract)."""
    return uuid.uuid5(TRIGGER_NAMESPACE, trigger_id)


def _settings(**overrides: object) -> AmbientSettings:
    kwargs: dict[str, object] = {
        "enabled": True,
        "telegram": TelegramChannelSettings(allowed_sender_ids=("111",)),
    }
    kwargs.update(overrides)
    return AmbientSettings(**kwargs)


def _rules() -> StaticRuleMatcher:
    """One admitting row for sender 111, one for the scheduler."""
    return StaticRuleMatcher(
        rules=(
            TriggerRule(
                rule_id="tg-digest",
                channel="telegram",
                mandate_template_ref="ambient.telegram-digest",
                sender="111",
            ),
        )
    )


def _trigger(trigger_id: str, *, sender: str = "111") -> TriggerPayload:
    return TriggerPayload.from_bytes(
        trigger_id=trigger_id,
        channel="telegram",
        sender=sender,
        sender_known=True,
        raw=b"compile the weekly digest",
        received_at=NOW,
    )


async def _journal(
    store: LedgerStore,
    payload: TriggerPayload,
    decision: IntakeDecision,
    *,
    crash_after_received: bool = False,
) -> LedgerEvent | None:
    """The reference producer: journal one trigger's two rows (ADR-0061 §2).

    ``TRIGGER_RECEIVED`` then ``ELIGIBILITY_DECIDED``, back-to-back, under
    the ADR-0008 key: attempt 0, discriminator ``trigger:<id>:<kind>``,
    lineage derived from the trigger id alone. ``crash_after_received``
    stops after the first append — the crash-between-the-two-appends
    window whose surviving row the digest must surface as undecided.
    """
    cid = _lineage_for(payload.trigger_id)
    received = await store.append(
        LedgerEvent.create(
            cid,
            EventType.TRIGGER_RECEIVED,
            payload=payload.to_received().to_payload(),
            attempt=0,
            discriminator=f"trigger:{payload.trigger_id}:received",
        )
    )
    if crash_after_received:
        return None
    decided = await store.append(
        LedgerEvent.create(
            cid,
            EventType.ELIGIBILITY_DECIDED,
            payload=decision.to_event_payload().to_payload(),
            attempt=0,
            discriminator=f"trigger:{payload.trigger_id}:decided",
            causation_id=received.event_id,
        )
    )
    return decided


def _fold_rows(
    rows: list[LedgerEvent],
) -> list[object]:
    """Parse journaled rows back into the payload contracts the fold reads.

    The payload dicts travel JSON-safe (ISO strings); the fold wants the
    frozen dataclasses. This is the read-back half of the round trip.
    """
    from paa.core.types import EligibilityDecidedPayload, TriggerReceivedPayload

    parsed: list[object] = []
    for row in rows:
        p = row.payload
        if row.event_type is EventType.TRIGGER_RECEIVED:
            parsed.append(
                TriggerReceivedPayload(
                    trigger_id=p["trigger_id"],
                    channel=p["channel"],
                    sender=p["sender"],
                    sender_known=p["sender_known"],
                    content_digest=p["content_digest"],
                    content_preview=p["content_preview"],
                    received_at=datetime.fromisoformat(p["received_at"]),
                    untrusted_source=p["untrusted_source"],
                    v=p["v"],
                )
            )
        elif row.event_type is EventType.ELIGIBILITY_DECIDED:
            parsed.append(
                EligibilityDecidedPayload(
                    trigger_id=p["trigger_id"],
                    decision=p["decision"],
                    reason=p["reason"],
                    decided_at=datetime.fromisoformat(p["decided_at"]),
                    mandate_id=p.get("mandate_id"),
                    requires_approval=p["requires_approval"],
                    v=p["v"],
                )
            )
    return parsed


async def _rows(store: LedgerStore, trigger_id: str) -> list[LedgerEvent]:
    events = await store.read_correlation(_lineage_for(trigger_id))
    return cast("list[LedgerEvent]", events)


class TestRedeliveredTriggerJournalsOnce:
    """Fault class 5 at the ledger boundary: one trigger, one row of each."""

    async def test_exact_redelivery_dedupes_to_one_pair_on_one_lineage(
        self, ledger: LedgerStore
    ) -> None:
        trigger = _trigger("telegram-101")
        decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        assert decision.decision == DECISION_TASK_CREATED

        decided = await _journal(ledger, trigger, decision)
        assert decided is not None
        # The redelivery: the same trigger journals again, fresh event ids.
        redelivered = await _journal(ledger, trigger, decision)
        assert redelivered is not None

        assert await ledger.count() == 2
        assert redelivered.sequence_id == decided.sequence_id
        rows = await _rows(ledger, "telegram-101")
        assert [r.event_type for r in rows] == [
            EventType.TRIGGER_RECEIVED,
            EventType.ELIGIBILITY_DECIDED,
        ]
        assert [r.state_version for r in rows] == [1, 2]

    async def test_redelivery_with_a_moved_clock_dedupes_and_the_original_wins(
        self, ledger: LedgerStore
    ) -> None:
        """The key excludes payloads, so a later stamp is still a duplicate.

        The idempotency key excludes the payload precisely because payloads
        carry timestamps (ADR-0008); a redelivery that re-stamps decided_at
        (the clock moved) or even re-stamps received_at (the schedule
        adapter renumbers from process start) must still dedupe, and the
        original row must win — last-write-wins would rewrite history.
        """
        trigger = _trigger("schedule-1")
        first = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        await _journal(ledger, trigger, first)

        # The redelivery re-decides at LATER (the real gate, injected clock).
        again = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=LATER)
        assert again.decided_at != first.decided_at
        late = _trigger("schedule-1")
        late = TriggerPayload.from_bytes(
            trigger_id=late.trigger_id,
            channel=late.channel,
            sender=late.sender,
            sender_known=late.sender_known,
            raw=b"compile the weekly digest",
            received_at=LATER,
        )
        await _journal(ledger, late, again)

        rows = await _rows(ledger, "schedule-1")
        assert len(rows) == 2
        assert rows[0].payload["received_at"] == NOW.isoformat()
        assert rows[1].payload["decided_at"] == first.decided_at.isoformat()

    async def test_a_changed_decision_is_suppressed_the_journaled_one_wins(
        self, ledger: LedgerStore
    ) -> None:
        """Class 3 meets class 5: the decision is at-most-once per trigger.

        The allowlist changed between the journaling and the redelivery, so
        the re-decided answer is a refusal — but the trigger was already
        decided, and the ledger does not hold a second truth. This is the
        intake-side form of the mandate rule ("work is not silently applied
        under new rules for a grant made under old ones"
        ``src/paa/runtime.py``): the *decision* stands as journaled; what the
        created task then rides is the ordinary mandate/policy machinery.
        A future producer that wants re-decision must bump ``attempt``,
        which is ADR-0008's own rule for "the work was attempted twice".
        """
        trigger = _trigger("telegram-202")
        admitting = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        await _journal(ledger, trigger, admitting)

        denying = evaluate(
            trigger,
            _settings(telegram=TelegramChannelSettings(allowed_sender_ids=())),
            _rules(),
            IntakePolicy(),
            now=LATER,
        )
        assert denying.decision != DECISION_TASK_CREATED
        suppressed = await _journal(ledger, trigger, denying)
        assert suppressed is not None

        rows = await _rows(ledger, "telegram-202")
        assert len(rows) == 2
        assert rows[1].payload["decision"] == DECISION_TASK_CREATED
        assert suppressed.sequence_id == rows[1].sequence_id


class TestCrashBetweenTheAppendsResumesExactlyOnce:
    """The restart-mid-intake leg: crash after TRIGGER_RECEIVED, resume.

    Recovery decision pinned: **resume** — the producer journals the pair
    again; the received append dedupes onto the incumbent row and the
    decided append lands, so the pair completes with exactly one of each
    and no operator action. The mid-crash state (received without decided)
    is surfaced by the digest as undecided — never dropped, never
    mislabelled — which is the crash-between marker ADR-0061 §2 designs.
    """

    async def test_crash_then_resume_completes_the_pair_exactly_once(
        self, ledger: LedgerStore
    ) -> None:
        trigger = _trigger("telegram-303")
        decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)

        # Crash after the first append: the decided row never landed.
        crashed = await _journal(ledger, trigger, decision, crash_after_received=True)
        assert crashed is None
        mid_rows = await _rows(ledger, "telegram-303")
        assert [r.event_type for r in mid_rows] == [EventType.TRIGGER_RECEIVED]
        mid_digest = build_digest(
            _fold_rows(mid_rows),
            generated_at=NOW,
        )
        assert [e.trigger_id for e in mid_digest.undecided] == ["telegram-303"]

        # Resume: a fresh journaling attempt — new event ids, new clock, no
        # in-memory state — journals the whole pair again.
        resume_trigger = _trigger("telegram-303")
        resume_decision = evaluate(resume_trigger, _settings(), _rules(), IntakePolicy(), now=LATER)
        decided = await _journal(ledger, resume_trigger, resume_decision)
        assert decided is not None

        rows = await _rows(ledger, "telegram-303")
        assert [r.event_type for r in rows] == [
            EventType.TRIGGER_RECEIVED,
            EventType.ELIGIBILITY_DECIDED,
        ]
        # The received append resumed onto the incumbent row, not a new one.
        assert rows[0].sequence_id == mid_rows[0].sequence_id
        assert rows[0].payload["received_at"] == NOW.isoformat()
        # The fold over the completed lineage has no undecided entry left.
        final_digest = build_digest(
            _fold_rows(rows),
            generated_at=LATER,
        )
        assert final_digest.undecided == ()
        assert [e.trigger_id for e in final_digest.created] == ["telegram-303"]

    async def test_the_resume_lands_on_one_lineage_not_two(
        self, ledger: LedgerStore, db: Any
    ) -> None:
        """The lineage is derived from the trigger id alone.

        A producer that minted a fresh random correlation id per attempt
        would file the resume under a second lineage — two TRIGGER_RECEIVED
        rows for one trigger, and dedup that never fires across restarts.
        The derived lineage is what makes restart-mid-intake a resume
        rather than a duplicate.
        """
        trigger = _trigger("telegram-404")
        decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        await _journal(ledger, trigger, decision, crash_after_received=True)
        await _journal(ledger, _trigger("telegram-404"), decision)

        lineages = await db.fetch_all("SELECT DISTINCT correlation_id FROM system_state_ledger")
        assert len(lineages) == 1


class TestDistinctTriggersStayDistinct:
    """Dedup must never over-suppress: different triggers are different facts."""

    async def test_two_triggers_journal_two_lineages_four_rows(self, ledger: LedgerStore) -> None:
        for trigger_id in ("telegram-501", "telegram-502"):
            trigger = _trigger(trigger_id)
            decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
            await _journal(ledger, trigger, decision)

        assert await ledger.count() == 4
        for trigger_id in ("telegram-501", "telegram-502"):
            rows = await _rows(ledger, trigger_id)
            assert [r.event_type for r in rows] == [
                EventType.TRIGGER_RECEIVED,
                EventType.ELIGIBILITY_DECIDED,
            ]


class TestTheDigestFoldReadsTheJournaledRows:
    """The end-to-end read-back: rows from the real store fold correctly."""

    async def test_the_created_group_carries_the_mandate_reference(
        self, ledger: LedgerStore
    ) -> None:
        trigger = _trigger("telegram-601")
        decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        await _journal(ledger, trigger, decision)

        digest = build_digest(
            _fold_rows(await _rows(ledger, "telegram-601")),
            generated_at=LATER,
        )
        assert digest.undecided == ()
        assert [e.trigger_id for e in digest.created] == ["telegram-601"]
        assert digest.created[0].mandate_id == "ambient.telegram-digest"

    async def test_the_refused_group_surfaces_unknown_senders_with_provenance(
        self, ledger: LedgerStore
    ) -> None:
        trigger = _trigger("telegram-602", sender="attacker")
        decision = evaluate(trigger, _settings(), _rules(), IntakePolicy(), now=NOW)
        assert decision.decision != DECISION_TASK_CREATED
        await _journal(ledger, trigger, decision)

        digest = build_digest(
            _fold_rows(await _rows(ledger, "telegram-602")),
            generated_at=LATER,
        )
        assert digest.created == ()
        assert [e.trigger_id for e in digest.refused] == ["telegram-602"]
        assert digest.refused[0].sender == "attacker"
        assert digest.refused[0].decision == decision.decision


@pytest.mark.parametrize("kind", ["received", "decided"])
def test_the_discriminator_separates_the_two_kinds(kind: str) -> None:
    """The key's discriminator names the kind, so the pair never collides."""
    from paa.ledger.events import compute_idempotency_key

    cid = uuid.uuid4()
    received_key = compute_idempotency_key(
        cid, EventType.TRIGGER_RECEIVED, discriminator="trigger:t-1:received"
    )
    decided_key = compute_idempotency_key(
        cid, EventType.ELIGIBILITY_DECIDED, discriminator="trigger:t-1:decided"
    )
    assert received_key != decided_key
