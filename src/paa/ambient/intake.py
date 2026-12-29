"""The ambient intake guard — data is never instructions (ADR-0061).

The ambient layer (schedules, channel messages, file/git watchers) is the
producer decision D-1 of the 11-09 spec deferred, and an inbox is the most
hostile input PAA will ever hold. The defence is structural; prompt wording
is not a defence. This module is the guard the whole layer leans on, and it
holds four invariants, stated once and enforced everywhere:

1. **Typed intake.** Inbound content is a :class:`TriggerPayload` —
   structured data with channel, sender, the SHA-256 of the exact received
   bytes and the ``untrusted_source`` provenance tag. It is never
   string-interpolated into a prompt as an instruction and never executed;
   the only text the guard itself derives from content is the bounded
   ``content_preview``, which is operator display data and never reaches a
   model. A task exists only if the deterministic eligibility policy creates
   it under a mandate.
2. **Eligibility is code.** A trigger becomes a task only when the sender
   clears the config allowlist, a trigger rule matches, and the policy
   profile admits. The gates run in that order and every refusal names the
   gate that refused (``refused_unknown_sender``, ``refused_no_matching_rule``,
   ``refused_policy``) — the ledger shows which boundary held, never a bare
   "no". An unknown sender creates nothing: the message is surfaced to the
   digest only (:mod:`paa.ambient.notify`).
3. **Refusals are records, not exceptions.** :func:`evaluate` never raises
   on hostile input and never returns ``None``; it returns an
   :class:`IntakeDecision` — a total, deterministic function of its inputs.
   The caller journals the decision; nothing here touches the ledger, the
   network, or a task queue.
4. **The decision carries no content.** :class:`IntakeDecision` names the
   trigger, the gate, and — only on ``task_created`` — the mandate template
   reference. It has no field a payload's bytes could reach, so a task
   *cannot* be constructed from the content through the intake API: the
   guard's answer is a reference to authority, never a quote of the input.

Every trigger that arrives is journalled as ``TRIGGER_RECEIVED`` and its
decision as ``ELIGIBILITY_DECIDED`` (the payload contracts live in
:mod:`paa.core.types`), closing the D-1 deferral with a real producer.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Protocol

from paa.config import AmbientSettings
from paa.core.types import (
    AMBIENT_CHANNELS,
    AMBIENT_CONTENT_PREVIEW_CHARS,
    AMBIENT_DECISIONS,
    EligibilityDecidedPayload,
    TriggerReceivedPayload,
)

__all__ = [
    "DECISION_REFUSED_NO_MATCHING_RULE",
    "DECISION_REFUSED_POLICY",
    "DECISION_REFUSED_UNKNOWN_SENDER",
    "DECISION_TASK_CREATED",
    "REASON_MODULE_DISABLED",
    "REASON_NO_MATCHING_RULE",
    "REASON_POLICY_REFUSED",
    "REASON_SENDER_NOT_ALLOWLISTED",
    "SCHEDULE_SENDER",
    "IntakeDecision",
    "IntakePolicy",
    "RuleMatch",
    "RuleMatcher",
    "StaticRuleMatcher",
    "TriggerPayload",
    "TriggerRule",
    "build_rule_matcher",
    "content_digest_of",
    "content_preview_of",
    "evaluate",
]

# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

DECISION_TASK_CREATED: Final = "task_created"
DECISION_REFUSED_UNKNOWN_SENDER: Final = "refused_unknown_sender"
DECISION_REFUSED_NO_MATCHING_RULE: Final = "refused_no_matching_rule"
DECISION_REFUSED_POLICY: Final = "refused_policy"

#: The bounded, ledger-safe reason each gate writes. A reason is the *name*
#: of the gate that refused — a classification, never a raw exception and
#: never a quote of the content.
REASON_MODULE_DISABLED: Final = "module_disabled"
REASON_SENDER_NOT_ALLOWLISTED: Final = "sender_not_allowlisted"
REASON_NO_MATCHING_RULE: Final = "no_matching_rule"
REASON_POLICY_REFUSED: Final = "policy_refused"

#: The scheduler's own identity on the ``schedule`` channel. The schedule
#: tick is the one trusted producer in v1 — it is the operator's own config
#: firing — so its sender is a constant, not a per-message claim.
SCHEDULE_SENDER: Final = "operator-scheduler"


# ---------------------------------------------------------------------------
# Content handling — digest is identity, preview is display
# ---------------------------------------------------------------------------


def content_digest_of(raw: bytes) -> str:
    """SHA-256 of the exact received bytes. The attestation of what arrived.

    The digest is taken over the bytes as they arrived — before any
    decoding, normalisation or repair — because two different byte strings
    that decode to the same text are two different triggers as far as the
    audit is concerned.
    """
    return hashlib.sha256(raw).hexdigest()


def content_preview_of(raw: bytes) -> str:
    """A bounded, sanitised excerpt of the received bytes, for display only.

    Decoding is lossy (``errors="replace"``) and every control character is
    blanked, so the preview cannot smuggle terminal or protocol tricks into
    an operator's terminal; it is truncated to
    :data:`paa.core.types.AMBIENT_CONTENT_PREVIEW_CHARS` with an ellipsis
    rather than ending in a partial character that looks complete. The
    preview orients a human triaging the digest; the identity of the
    content is :func:`content_digest_of`, never the preview.
    """
    text = raw.decode("utf-8", errors="replace")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in text)
    if len(cleaned) <= AMBIENT_CONTENT_PREVIEW_CHARS:
        return cleaned
    return cleaned[: AMBIENT_CONTENT_PREVIEW_CHARS - 1] + "…"


# ---------------------------------------------------------------------------
# The typed trigger
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TriggerPayload:
    """One inbound ambient trigger, as data.

    Frozen and hashable: the same trigger dedupes by value, and a trigger
    is a fact that arrived, never something to edit after the fact. The
    guards mirror the ledger contract
    (:class:`paa.core.types.TriggerReceivedPayload`) so a malformed trigger
    is refused at the boundary — it never reaches the gate half-typed.
    """

    trigger_id: str
    channel: str
    sender: str
    sender_known: bool
    content_digest: str
    content_preview: str
    received_at: datetime
    untrusted_source: bool = True

    def __post_init__(self) -> None:
        if not self.trigger_id or not self.sender:
            raise ValueError(
                "a trigger names its id and its sender: an anonymous trigger "
                "cannot be audited, allowlisted or refused by name"
            )
        if self.channel not in AMBIENT_CHANNELS:
            raise ValueError(
                f"unknown ambient channel {self.channel!r}; the vocabulary "
                f"is {sorted(AMBIENT_CHANNELS)}"
            )
        digest = self.content_digest
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(
                "content_digest must be the lowercase sha256 hex of the "
                "exact received bytes; anything else is not an attestation"
            )
        if len(self.content_preview) > AMBIENT_CONTENT_PREVIEW_CHARS:
            raise ValueError(
                "content_preview exceeds the operator-display cap; the "
                "producer truncates, the contract refuses"
            )
        if self.received_at.tzinfo is None:
            raise ValueError(
                "received_at must be timezone-aware: a naive timestamp would "
                "make the record depend on the host's local-time rules"
            )

    @classmethod
    def from_bytes(
        cls,
        *,
        trigger_id: str,
        channel: str,
        sender: str,
        sender_known: bool,
        raw: bytes,
        received_at: datetime,
        untrusted_source: bool = True,
    ) -> TriggerPayload:
        """Build a trigger from the exact bytes a channel handed over.

        The bytes are digested as-received (:func:`content_digest_of`) and
        previewed lossily (:func:`content_preview_of`); the bytes themselves
        are not kept on the payload — v1 journals the digest and the
        preview, and the channel source is re-read at task time.
        """
        return cls(
            trigger_id=trigger_id,
            channel=channel,
            sender=sender,
            sender_known=sender_known,
            content_digest=content_digest_of(raw),
            content_preview=content_preview_of(raw),
            received_at=received_at,
            untrusted_source=untrusted_source,
        )

    def to_received(self) -> TriggerReceivedPayload:
        """The ledger contract this trigger journals as (ADR-0061 §2)."""
        return TriggerReceivedPayload(
            trigger_id=self.trigger_id,
            channel=self.channel,
            sender=self.sender,
            sender_known=self.sender_known,
            content_digest=self.content_digest,
            content_preview=self.content_preview,
            received_at=self.received_at,
            untrusted_source=self.untrusted_source,
        )


# ---------------------------------------------------------------------------
# Trigger rules — matching keys on identity, never on content
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RuleMatch:
    """The rule a payload matched, and the authority it carries.

    ``mandate_template_ref`` is the mandate the created task will be
    granted under — a *template reference*, because the intake guard never
    grants a mandate itself; the task-creation step does, under the same
    mandate/policy/permission machinery every other task rides (ADR-0061
    §3). ``requires_approval`` marks tasks that wait on the operator
    before running.
    """

    rule_id: str
    mandate_template_ref: str
    requires_approval: bool = False


class RuleMatcher(Protocol):
    """The matching seam. Deterministic, config-driven, content-blind.

    A matcher may key on anything the trigger's *provenance* carries —
    channel, sender, trigger id — and on nothing its *content* carries:
    a matcher that read the preview would let the payload argue its own
    admission, which is exactly the hole the guard exists to keep shut.
    """

    def match(self, payload: TriggerPayload) -> RuleMatch | None: ...


@dataclass(frozen=True, slots=True)
class TriggerRule:
    """One explicit config row (ADR-0061 §6: nothing runs until it is one)."""

    rule_id: str
    channel: str
    mandate_template_ref: str
    sender: str | None = None
    """``None`` matches any allowlisted sender on the channel; a value pins
    the rule to one sender."""

    requires_approval: bool = False

    def __post_init__(self) -> None:
        if not self.rule_id or not self.mandate_template_ref:
            raise ValueError(
                "a trigger rule names itself and its mandate template: an "
                "unnamed rule cannot be refused by name or audited"
            )
        if self.channel not in AMBIENT_CHANNELS:
            raise ValueError(
                f"unknown ambient channel {self.channel!r}; the vocabulary "
                f"is {sorted(AMBIENT_CHANNELS)}"
            )


@dataclass(frozen=True, slots=True)
class StaticRuleMatcher:
    """The v1 matcher: first matching rule in declaration order wins.

    Deterministic and content-blind, per the :class:`RuleMatcher` contract.
    """

    rules: tuple[TriggerRule, ...] = ()

    def match(self, payload: TriggerPayload) -> RuleMatch | None:
        for rule in self.rules:
            if rule.channel != payload.channel:
                continue
            if rule.sender is not None and rule.sender != payload.sender:
                continue
            return RuleMatch(
                rule_id=rule.rule_id,
                mandate_template_ref=rule.mandate_template_ref,
                requires_approval=rule.requires_approval,
            )
        return None


def build_rule_matcher(settings: AmbientSettings) -> StaticRuleMatcher:
    """Build a :class:`StaticRuleMatcher` from ``settings.rules``.

    Preserves the ADR-0061 §6 nothing-runs-until-config-row posture: an
    empty ``settings.rules`` tuple yields an empty matcher that refuses
    every trigger with ``refused_no_matching_rule``.
    """
    return StaticRuleMatcher(
        rules=tuple(
            TriggerRule(
                rule_id=row.rule_id,
                channel=row.channel,
                mandate_template_ref=row.mandate_template_ref,
                sender=row.sender,
                requires_approval=row.requires_approval,
            )
            for row in settings.rules
        )
    )


# ---------------------------------------------------------------------------
# The policy profile — the third gate
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IntakePolicy:
    """The deterministic eligibility policy's own posture (ADR-0061 §2).

    The allowlist and the rule table are config; this is the *profile* gate
    on top: a posture (today just on/off plus an admitted-channel set; the
    seam a future LOCKDOWN-style profile narrows without touching the
    guard) that must also say yes before a task exists.
    """

    enabled: bool = True
    admitted_channels: frozenset[str] = AMBIENT_CHANNELS

    def admits(self, payload: TriggerPayload) -> bool:
        return self.enabled and payload.channel in self.admitted_channels


# ---------------------------------------------------------------------------
# The decision
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class IntakeDecision:
    """What the intake gate decided about one trigger, and why.

    Frozen and hashable like the trigger it decides. **The decision carries
    no content**: its fields name the trigger, the gate, the matched rule
    and — only on ``task_created`` — the mandate template reference. There
    is no field a payload's bytes could reach, so the intake API cannot be
    made to construct a task from the content, whatever the content says.
    """

    trigger_id: str
    decision: str
    reason: str | None
    decided_at: datetime
    rule_id: str | None = None
    mandate_template_ref: str | None = None
    requires_approval: bool = False

    def __post_init__(self) -> None:
        if not self.trigger_id:
            raise ValueError("a decision names the trigger it decided")
        if self.decision not in AMBIENT_DECISIONS:
            raise ValueError(f"unknown eligibility decision {self.decision!r}")
        if self.decision == DECISION_TASK_CREATED:
            if not self.mandate_template_ref:
                raise ValueError(
                    "a task_created decision names its mandate template: an "
                    "eligibility grant without an authority reference is "
                    "not a record the ledger can defend"
                )
            if not self.rule_id:
                raise ValueError(
                    "a task_created decision names the rule that matched"
                )
        elif self.mandate_template_ref is not None:
            raise ValueError(
                "a refused decision carries no mandate: a refusal is a "
                "boundary, not a grant"
            )
        if self.decided_at.tzinfo is None:
            raise ValueError(
                "decided_at must be timezone-aware: a naive timestamp would "
                "make the record depend on the host's local-time rules"
            )

    def to_event_payload(self) -> EligibilityDecidedPayload:
        """The ledger contract this decision journals as (ADR-0061 §2)."""
        return EligibilityDecidedPayload(
            trigger_id=self.trigger_id,
            decision=self.decision,
            reason=self.reason,
            decided_at=self.decided_at,
            mandate_id=self.mandate_template_ref,
            requires_approval=self.requires_approval,
        )


# ---------------------------------------------------------------------------
# The gate itself
# ---------------------------------------------------------------------------


def _allowlisted(payload: TriggerPayload, settings: AmbientSettings) -> bool:
    """Whether the payload's sender is a config-row sender (ADR-0061 §2).

    The allowlist is config, not the payload's own claim:
    ``sender_known`` is the channel's *authentication* statement (the
    telegram API authenticated the chat id; the scheduler is the
    operator's own config firing), and this check is the runtime's
    *authorisation* — both must hold before a sender is known to the
    guard. Channels v1 carries no config rows for admit nobody: the
    operator enables them by adding rows, never by flipping a global
    (ADR-0061 §6).
    """
    if payload.channel == "schedule":
        return payload.sender == SCHEDULE_SENDER
    if payload.channel == "telegram":
        return payload.sender in settings.telegram.allowed_sender_ids
    # file-watch / git-watch / api: no v1 config rows — fail closed.
    return False


def evaluate(
    payload: TriggerPayload,
    settings: AmbientSettings,
    rule_matcher: RuleMatcher,
    policy: IntakePolicy,
    *,
    now: datetime | None = None,
) -> IntakeDecision:
    """Decide one trigger's eligibility. Pure, total, deterministic.

    The four gates run in order, and every refusal names the gate that
    refused. Given the same payload, settings, rules, policy and ``now``
    the answer is byte-identical — the gate's judgement is a function of
    the config and the trigger's provenance, never of the content and
    never of the wall clock beyond the decision stamp (``now`` is
    injectable for exactly that reason).

    1. **Master switch** — the module is off unless ``enabled`` is
       explicitly True; a disabled module refuses everything
       (``refused_policy``), whatever the sender claims. Nothing runs
       unattended until the operator says so (ADR-0061 §6).
    2. **Sender identity** — the channel must have authenticated the
       sender (``sender_known``) *and* the config allowlist must contain
       it, else ``refused_unknown_sender``. No task object is constructed
       past this gate for an unknown sender — the message is surfaced to
       the digest only.
    3. **Trigger rule** — a rule must match on the trigger's provenance
       (channel, sender); content never sways matching. No match is
       ``refused_no_matching_rule``.
    4. **Policy profile** — the profile must admit the channel, else
       ``refused_policy`` (naming the rule it overruled, so the record
       shows the rule existed and the policy still said no).

    Only the last branch constructs the grant, and what it constructs is a
    reference to authority (the mandate template), not an instruction.
    """
    decided_at = now if now is not None else datetime.now(UTC)

    if not settings.enabled:
        return IntakeDecision(
            trigger_id=payload.trigger_id,
            decision=DECISION_REFUSED_POLICY,
            reason=REASON_MODULE_DISABLED,
            decided_at=decided_at,
        )

    if not payload.sender_known or not _allowlisted(payload, settings):
        return IntakeDecision(
            trigger_id=payload.trigger_id,
            decision=DECISION_REFUSED_UNKNOWN_SENDER,
            reason=REASON_SENDER_NOT_ALLOWLISTED,
            decided_at=decided_at,
        )

    match = rule_matcher.match(payload)
    if match is None:
        return IntakeDecision(
            trigger_id=payload.trigger_id,
            decision=DECISION_REFUSED_NO_MATCHING_RULE,
            reason=REASON_NO_MATCHING_RULE,
            decided_at=decided_at,
        )

    if not policy.admits(payload):
        return IntakeDecision(
            trigger_id=payload.trigger_id,
            decision=DECISION_REFUSED_POLICY,
            reason=REASON_POLICY_REFUSED,
            decided_at=decided_at,
            rule_id=match.rule_id,
        )

    return IntakeDecision(
        trigger_id=payload.trigger_id,
        decision=DECISION_TASK_CREATED,
        reason=None,
        decided_at=decided_at,
        rule_id=match.rule_id,
        mandate_template_ref=match.mandate_template_ref,
        requires_approval=match.requires_approval,
    )
