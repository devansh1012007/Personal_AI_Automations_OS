"""The ambient layer — schedules, channel messages, watchers (ADR-0061).

The producer decision D-1 deferred, and the most hostile input PAA will
ever hold. The layer's shape is one guard, many doors, one default
outbound:

* :mod:`paa.ambient.intake` — the intake guard: typed triggers, the
  deterministic eligibility policy, and refusals that are records, never
  exceptions. Data is never instructions here.
* :mod:`paa.ambient.channels` — the channel adapters: poll-based,
  config-gated, network behind an injectable seam, unconfigured means
  silent.
* :mod:`paa.ambient.schedule` — the wall clock: digest tick arithmetic and
  quiet hours, pure to the minute.
* :mod:`paa.ambient.notify` — the digest fold and the three-case push
  policy; the digest is the default outbound and unknown senders surface
  there, never as tasks.

The ledger payload contracts the guard journals against
(``TRIGGER_RECEIVED`` / ``ELIGIBILITY_DECIDED``) live in
:mod:`paa.core.types` — the vocabulary module, so the ledger, the digest
and the gate name one vocabulary without importing each other. The layer
ships configured-off: nothing runs unattended until the master switch is
explicitly True and each trigger is an explicit config row (ADR-0061 §6).
"""

from __future__ import annotations

from paa.ambient.channels import (
    CHANNEL_UNCONFIGURED,
    TRANSPORT_ERROR,
    ChannelAdapter,
    FileWatchAdapter,
    HttpxTelegramTransport,
    ScheduleAdapter,
    SendResult,
    TelegramAdapter,
    TelegramApiResponse,
    TelegramTransport,
)
from paa.ambient.intake import (
    DECISION_REFUSED_NO_MATCHING_RULE,
    DECISION_REFUSED_POLICY,
    DECISION_REFUSED_UNKNOWN_SENDER,
    DECISION_TASK_CREATED,
    REASON_MODULE_DISABLED,
    REASON_NO_MATCHING_RULE,
    REASON_POLICY_REFUSED,
    REASON_SENDER_NOT_ALLOWLISTED,
    SCHEDULE_SENDER,
    IntakeDecision,
    IntakePolicy,
    RuleMatch,
    RuleMatcher,
    StaticRuleMatcher,
    TriggerPayload,
    TriggerRule,
    build_rule_matcher,
    content_digest_of,
    content_preview_of,
    evaluate,
)
from paa.ambient.notify import (
    PUSH_CASES,
    Digest,
    DigestCreatedEntry,
    DigestRefusedEntry,
    DigestUndecidedEntry,
    build_digest,
    should_push,
)
from paa.ambient.schedule import in_quiet_hours, next_digest_run, parse_hhmm

__all__ = [
    "CHANNEL_UNCONFIGURED",
    "DECISION_REFUSED_NO_MATCHING_RULE",
    "DECISION_REFUSED_POLICY",
    "DECISION_REFUSED_UNKNOWN_SENDER",
    "DECISION_TASK_CREATED",
    "PUSH_CASES",
    "REASON_MODULE_DISABLED",
    "REASON_NO_MATCHING_RULE",
    "REASON_POLICY_REFUSED",
    "REASON_SENDER_NOT_ALLOWLISTED",
    "SCHEDULE_SENDER",
    "TRANSPORT_ERROR",
    "ChannelAdapter",
    "Digest",
    "DigestCreatedEntry",
    "DigestRefusedEntry",
    "DigestUndecidedEntry",
    "FileWatchAdapter",
    "HttpxTelegramTransport",
    "IntakeDecision",
    "IntakePolicy",
    "RuleMatch",
    "RuleMatcher",
    "ScheduleAdapter",
    "SendResult",
    "StaticRuleMatcher",
    "TelegramAdapter",
    "TelegramApiResponse",
    "TelegramTransport",
    "TriggerPayload",
    "TriggerRule",
    "build_digest",
    "build_rule_matcher",
    "content_digest_of",
    "content_preview_of",
    "evaluate",
    "in_quiet_hours",
    "next_digest_run",
    "parse_hhmm",
    "should_push",
]
