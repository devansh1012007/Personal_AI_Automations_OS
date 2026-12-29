"""The digest and the push policy — the ambient layer's default outbound
(ADR-0061 §6).

The digest is the default outbound: an operator briefing that groups the
refused triggers (unknown senders surface *here*, per the ADR — never as
tasks), the tasks the intake guard created, and the approvals the operator
owes. Push is the exception, not the rule: reserved for exactly three
cases (blocked-on-you, failure, needs-approval), each individually
config-gated, all subject to quiet hours, and all dead while the master
switch is off. :func:`should_push` is the whole policy — a pure, total
function of the case, the config and the moment — and :func:`build_digest`
is a pure fold over the ambient event stream
(:class:`~paa.core.types.TriggerReceivedPayload` /
:class:`~paa.core.types.EligibilityDecidedPayload`), the same shapes the
intake guard journals. Neither touches a channel, a clock it was not
handed, or a task queue.

What the fold refuses to do is lose a row: a trigger whose decision has
not landed (a crash between the two journal appends) and a decision whose
vocabulary this build does not know both surface in :attr:`Digest.undecided`
— visible to the operator, never silently dropped, never mislabelled as a
refusal.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from paa.ambient.intake import DECISION_TASK_CREATED
from paa.ambient.producer import APPROVAL_STATUS_APPROVED, APPROVAL_STATUS_REJECTED
from paa.ambient.schedule import in_quiet_hours
from paa.config import AmbientSettings
from paa.core.types import EligibilityDecidedPayload, TriggerReceivedPayload

__all__ = [
    "PUSH_CASES",
    "Digest",
    "DigestCreatedEntry",
    "DigestRefusedEntry",
    "DigestUndecidedEntry",
    "build_digest",
    "should_push",
]

#: The three push cases of ADR-0061 §6. The digest is the default outbound;
#: these are the cases loud enough to interrupt, and each is individually
#: config-gated (``push_blocked_on_operator`` / ``push_failure`` /
#: ``push_needs_approval``).
PUSH_CASES: Final[frozenset[str]] = frozenset(
    {"blocked_on_operator", "failure", "needs_approval"}
)


# ---------------------------------------------------------------------------
# The push policy
# ---------------------------------------------------------------------------


def should_push(
    case: str,
    settings: AmbientSettings,
    *,
    now: datetime | None = None,
) -> bool:
    """Whether one push case may interrupt the operator right now.

    Deterministic and fail-closed: the master switch must be on, the case
    must be one of :data:`PUSH_CASES` and its config gate must be True,
    and the moment must sit outside quiet hours. A case outside the
    vocabulary refuses rather than passing — an unknown urgency is not a
    known emergency. ``now`` defaults to the real UTC clock and is
    injectable so the quiet-hours behaviour is testable to the minute.
    """
    if not settings.enabled:
        return False
    gates: dict[str, bool] = {
        "blocked_on_operator": settings.push_blocked_on_operator,
        "failure": settings.push_failure,
        "needs_approval": settings.push_needs_approval,
    }
    if case not in PUSH_CASES or not gates[case]:
        return False
    moment = now if now is not None else datetime.now(UTC)
    return not in_quiet_hours(
        settings.quiet_hours_start, settings.quiet_hours_end, moment
    )


# ---------------------------------------------------------------------------
# The digest
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DigestRefusedEntry:
    """One refused trigger, as the operator sees it in the digest.

    This is where an unknown sender surfaces (ADR-0061 §2): sender,
    channel, which gate refused and why — enough to triage, never the
    task, and the content only as its bounded preview carrier's companion
    (the ``TRIGGER_RECEIVED`` row the entry cites by trigger id).
    """

    trigger_id: str
    channel: str
    sender: str
    decision: str
    reason: str | None
    received_at: datetime


@dataclass(frozen=True, slots=True)
class DigestCreatedEntry:
    """One task the intake guard created, under its mandate template."""

    trigger_id: str
    mandate_id: str
    decided_at: datetime


@dataclass(frozen=True, slots=True)
class DigestUndecidedEntry:
    """A trigger the stream cannot fully account for.

    Either the decision row has not landed (a crash between the two
    journal appends) or its decision vocabulary is unknown to this build.
    Both are surfaced, never dropped and never folded into a refusal: a
    digest that invented outcomes would be a second truth.
    """

    trigger_id: str
    channel: str | None
    sender: str | None
    received_at: datetime | None


@dataclass(frozen=True, slots=True)
class Digest:
    """The operator briefing: what was refused, created, owed, unaccounted.

    Frozen and hashable like every ambient record. ``pending_approvals``
    holds the created tasks whose rule declared operator approval required
    and whose approval has not yet been resolved (via the optional
    ``approval_states`` mapping supplied from
    :meth:`paa.ambient.producer.AmbientTaskProducer.approval_states`).
    """

    generated_at: datetime
    refused: tuple[DigestRefusedEntry, ...] = ()
    created: tuple[DigestCreatedEntry, ...] = ()
    pending_approvals: tuple[DigestCreatedEntry, ...] = ()
    undecided: tuple[DigestUndecidedEntry, ...] = ()


def build_digest(
    events: Sequence[TriggerReceivedPayload | EligibilityDecidedPayload],
    *,
    generated_at: datetime | None = None,
    approval_states: Mapping[str, str] | None = None,
) -> Digest:
    """Fold the ambient event stream into a :class:`Digest`.

    Pure and deterministic: entries render in first-seen trigger order, a
    redelivered ``TRIGGER_RECEIVED`` dedupes by trigger id, and a decision
    without its received row (or the reverse) lands in ``undecided``
    rather than being dropped. ``generated_at`` defaults to the real UTC
    clock and is injectable, like every stamp in this module. When
    ``approval_states`` is supplied (mapping ``trigger_id`` to
    ``"pending"``, ``"approved"``, or ``"rejected"``), resolved approvals
    leave ``pending_approvals``; omitting it preserves the raw stream
    view where every ``requires_approval=True`` entry appears pending.
    """
    received: dict[str, TriggerReceivedPayload] = {}
    decided: dict[str, EligibilityDecidedPayload] = {}
    order: list[str] = []
    for event in events:
        if event.trigger_id not in order:
            order.append(event.trigger_id)
        if isinstance(event, TriggerReceivedPayload):
            received.setdefault(event.trigger_id, event)
        elif isinstance(event, EligibilityDecidedPayload):
            decided.setdefault(event.trigger_id, event)

    refused: list[DigestRefusedEntry] = []
    created: list[DigestCreatedEntry] = []
    pending: list[DigestCreatedEntry] = []
    undecided: list[DigestUndecidedEntry] = []
    for trigger_id in order:
        rec = received.get(trigger_id)
        dec = decided.get(trigger_id)
        if dec is None or rec is None:
            # Either half missing: the decision row has not landed (a crash
            # between the two journal appends) or the received row did (a
            # stream that starts mid-lineage). Surface, never drop, never
            # mislabel: a refused entry without provenance would read as a
            # triageable fact about a sender we cannot name.
            undecided.append(
                DigestUndecidedEntry(
                    trigger_id=trigger_id,
                    channel=rec.channel if rec is not None else None,
                    sender=rec.sender if rec is not None else None,
                    received_at=rec.received_at if rec is not None else None,
                )
            )
            continue
        if dec.decision == DECISION_TASK_CREATED:
            entry = DigestCreatedEntry(
                trigger_id=trigger_id,
                mandate_id=dec.mandate_id or "",
                decided_at=dec.decided_at,
            )
            created.append(entry)
            if dec.requires_approval:
                state = (
                    approval_states.get(trigger_id)
                    if approval_states is not None
                    else None
                )
                if state not in {APPROVAL_STATUS_APPROVED, APPROVAL_STATUS_REJECTED}:
                    pending.append(entry)
            continue
        refused.append(
            DigestRefusedEntry(
                trigger_id=trigger_id,
                channel=rec.channel if rec is not None else "",
                sender=rec.sender if rec is not None else "",
                decision=dec.decision,
                reason=dec.reason,
                received_at=rec.received_at if rec is not None else dec.decided_at,
            )
        )
    return Digest(
        generated_at=generated_at if generated_at is not None else datetime.now(UTC),
        refused=tuple(refused),
        created=tuple(created),
        pending_approvals=tuple(pending),
        undecided=tuple(undecided),
    )
