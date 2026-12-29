"""The ambient task-creation producer (ADR-0061 §2-§3, Issue #428).

Exchanges a :data:`~paa.ambient.intake.DECISION_TASK_CREATED` intake
decision's ``mandate_template_ref`` for an explicit
:class:`~paa.ledger.mandate.Mandate` and submits the task through
:meth:`paa.runtime.Runtime.submit`.

Four invariants hold at this boundary:

1. **Data is never instructions.** The submitted task's ``goal`` comes
   strictly from the operator-declared :class:`MandateTemplate` — never
   from the trigger's raw bytes or ``content_preview``.
2. **Fail-closed template resolution.** An unknown, empty, or unregistered
   ``mandate_template_ref`` never submits a task and never widens a
   mandate; it returns :data:`OUTCOME_FAILED_TEMPLATE` with an explicit
   reason. Template resolution runs *even* when ``requires_approval`` is
   ``True`` so a broken rule cannot enter the operator's approval queue.
3. **Approval gating is real.** When ``decision.requires_approval`` is
   ``True``, :meth:`AmbientTaskProducer.create_task` records a
   :class:`PendingApproval` and does **not** call ``Runtime.submit`` until
   :meth:`AmbientTaskProducer.approve` is explicitly called. The
   producer exposes :meth:`AmbientTaskProducer.approval_states` so
   :func:`paa.ambient.notify.build_digest` reflects real approval state.
4. **Operator misconfiguration is a record, not a crash.** A template
   whose ``pipeline`` is outside its own ``pipelines`` scope, or names
   an unregistered pipeline, is refused by ``Runtime.submit``'s
   pre-event selection; the producer answers with
   :data:`OUTCOME_FAILED_PIPELINE` (an explicit reason, nothing
   submitted, nothing reserved) instead of letting
   :class:`~paa.pipelines.registry.PipelineSelectionError` escape, so a
   future ambient loop never crashes on operator config.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Literal, Protocol

from paa.ambient.intake import DECISION_TASK_CREATED, IntakeDecision, TriggerPayload
from paa.config import PolicySettings, Settings
from paa.core.types import CorrelationId
from paa.ledger.mandate import Mandate, explicit_mandate
from paa.pipelines.registry import PipelineSelectionError

__all__ = [
    "APPROVAL_STATUS_APPROVED",
    "APPROVAL_STATUS_PENDING",
    "APPROVAL_STATUS_REJECTED",
    "OUTCOME_FAILED_PIPELINE",
    "OUTCOME_FAILED_TEMPLATE",
    "OUTCOME_PENDING_APPROVAL",
    "OUTCOME_SKIPPED_REFUSED",
    "OUTCOME_SUBMITTED",
    "REASON_APPROVAL_REQUIRED",
    "REASON_DECISION_NOT_TASK_CREATED",
    "REASON_PIPELINE_SELECTION",
    "REASON_TEMPLATE_MISSING",
    "REASON_TEMPLATE_UNKNOWN",
    "AmbientTaskProducer",
    "ApprovalState",
    "MandateTemplate",
    "MandateTemplateRegistry",
    "PendingApproval",
    "TaskCreationResult",
    "TaskSubmitter",
    "UnknownMandateTemplateError",
]

OUTCOME_SUBMITTED: Final = "submitted"
OUTCOME_PENDING_APPROVAL: Final = "pending_approval"
OUTCOME_SKIPPED_REFUSED: Final = "skipped_refused"
OUTCOME_FAILED_TEMPLATE: Final = "failed_template"
OUTCOME_FAILED_PIPELINE: Final = "failed_pipeline"

APPROVAL_STATUS_PENDING: Final = "pending"
APPROVAL_STATUS_APPROVED: Final = "approved"
APPROVAL_STATUS_REJECTED: Final = "rejected"

REASON_DECISION_NOT_TASK_CREATED: Final = "decision_not_task_created"
REASON_TEMPLATE_MISSING: Final = "mandate_template_missing"
REASON_TEMPLATE_UNKNOWN: Final = "mandate_template_unknown"
REASON_APPROVAL_REQUIRED: Final = "requires_approval"
REASON_PIPELINE_SELECTION: Final = "pipeline_selection_refused"

ApprovalState = Literal["pending", "approved", "rejected"]
_VALID_APPROVAL_STATES: Final[frozenset[str]] = frozenset(
    {APPROVAL_STATUS_PENDING, APPROVAL_STATUS_APPROVED, APPROVAL_STATUS_REJECTED}
)


class UnknownMandateTemplateError(ValueError):
    """Raised when a mandate template reference cannot be resolved."""


class TaskSubmitter(Protocol):
    """The narrow Runtime seam this producer submits tasks through."""

    settings: Settings

    async def submit(
        self,
        goal: str,
        *,
        workspace_path: str | None = None,
        mandate: Mandate | None = None,
        pipeline: str | None = None,
    ) -> CorrelationId: ...


@dataclass(frozen=True, slots=True)
class MandateTemplate:
    """Operator-declared template exchanged for an explicit Mandate.

    The ``goal`` is static config: untrusted trigger content never flows
    into the submitted task goal.
    """

    template_ref: str
    goal: str
    requester_kind: str = "ambient"
    workspace: str | None = None
    permission_mode: str | None = None
    budget: int | None = None
    pipelines: tuple[str, ...] | None = None
    pipeline: str | None = None
    tool_call_limit: int | None = None
    cost_ceiling_usd: float | None = None

    def __post_init__(self) -> None:
        if not self.template_ref or not self.template_ref.strip():
            raise ValueError("template_ref must be a non-empty string")
        if not self.goal or not self.goal.strip():
            raise ValueError("goal must be a non-empty string")
        if not self.requester_kind or not self.requester_kind.strip():
            raise ValueError("requester_kind must be a non-empty string")

    def to_mandate(self, *, trigger: TriggerPayload, policy: PolicySettings) -> Mandate:
        """Build an explicit Mandate stamped with the effective policy."""
        return explicit_mandate(
            kind=self.requester_kind,
            requester_id=f"{trigger.channel}:{trigger.sender}",
            policy=policy,
            workspace=self.workspace,
            permission_mode=self.permission_mode,
            budget=self.budget,
            pipelines=list(self.pipelines) if self.pipelines is not None else None,
            tool_call_limit=self.tool_call_limit,
            cost_ceiling_usd=self.cost_ceiling_usd,
        )


@dataclass(frozen=True, slots=True)
class MandateTemplateRegistry:
    """Immutable, fail-closed registry of operator mandate templates."""

    templates: Mapping[str, MandateTemplate]

    @classmethod
    def from_templates(
        cls, templates: Iterable[MandateTemplate]
    ) -> MandateTemplateRegistry:
        """Construct a registry, refusing duplicate template references."""
        by_ref: dict[str, MandateTemplate] = {}
        for template in templates:
            if template.template_ref in by_ref:
                raise ValueError(
                    f"duplicate mandate template ref: {template.template_ref!r}"
                )
            by_ref[template.template_ref] = template
        return cls(templates=by_ref)

    def resolve(
        self,
        template_ref: str | None,
        *,
        trigger: TriggerPayload,
        policy: PolicySettings,
    ) -> tuple[MandateTemplate, Mandate]:
        """Resolve a template ref into ``(template, explicit_mandate)``."""
        if not template_ref or not template_ref.strip():
            raise UnknownMandateTemplateError("mandate_template_ref is missing")
        template = self.templates.get(template_ref)
        if template is None:
            raise UnknownMandateTemplateError(
                f"unknown mandate template ref: {template_ref!r}"
            )
        return template, template.to_mandate(trigger=trigger, policy=policy)


@dataclass(frozen=True, slots=True)
class PendingApproval:
    """One ambient task gated on operator approval before submission."""

    trigger_id: str
    rule_id: str
    mandate_template_ref: str
    channel: str
    sender: str
    content_digest: str
    requested_at: datetime
    status: ApprovalState = "pending"
    decided_at: datetime | None = None
    correlation_id: CorrelationId | None = None

    def __post_init__(self) -> None:
        if not self.trigger_id or not self.rule_id or not self.mandate_template_ref:
            raise ValueError(
                "PendingApproval must name trigger_id, rule_id, and mandate_template_ref"
            )
        if self.status not in _VALID_APPROVAL_STATES:
            raise ValueError(f"unknown approval status {self.status!r}")
        if self.requested_at.tzinfo is None:
            raise ValueError("requested_at must be timezone-aware")
        if self.decided_at is not None and self.decided_at.tzinfo is None:
            raise ValueError("decided_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class TaskCreationResult:
    """Outcome of attempting to materialize one intake decision as a task."""

    trigger_id: str
    outcome: str
    correlation_id: CorrelationId | None = None
    mandate_template_ref: str | None = None
    approval: PendingApproval | None = None
    reason: str | None = None


class AmbientTaskProducer:
    """Materializes ``DECISION_TASK_CREATED`` decisions via ``Runtime.submit``."""

    def __init__(
        self,
        *,
        templates: MandateTemplateRegistry,
        runtime: TaskSubmitter,
    ) -> None:
        self._templates = templates
        self._runtime = runtime
        self._approvals: dict[str, PendingApproval] = {}
        self._triggers: dict[str, TriggerPayload] = {}
        self._submitted: dict[str, CorrelationId] = {}
        # One gate for the whole decide->submit->record sequence in
        # :meth:`create_task` and :meth:`approve`. The correlation is
        # recorded only *after* ``Runtime.submit`` returns, so without the
        # gate an await sits between the ``_submitted``/``_approvals``
        # guards and the record: two concurrent calls for the same
        # trigger (redelivery is the ambient norm) would both pass the
        # guards and both submit, minting two task lineages for one
        # operator decision. Holding the gate across the submit makes
        # concurrent calls behave exactly like sequential ones — the
        # second caller sees the state the first recorded. The gate is
        # an ``asyncio.Lock`` (never held across a failed submit: the
        # context manager releases it on the way out, exception or not,
        # and a failed submit records nothing, so a retry starts clean).
        self._submit_gate = asyncio.Lock()

    async def create_task(
        self,
        payload: TriggerPayload,
        decision: IntakeDecision,
    ) -> TaskCreationResult:
        """Process one intake decision, submitting or gating on approval.

        Idempotent per ``trigger_id``: a trigger already submitted or
        already recorded in the approval queue returns its existing state
        without calling ``Runtime.submit`` a second time. The guards, the
        submit, and the correlation record run under the producer's
        submit gate, so the promise holds under concurrency too — two
        calls racing for the same trigger submit exactly once, and the
        loser returns the winner's state instead of a second lineage.
        """
        async with self._submit_gate:
            return await self._create_task_locked(payload, decision)

    async def _create_task_locked(
        self,
        payload: TriggerPayload,
        decision: IntakeDecision,
    ) -> TaskCreationResult:
        """The gated :meth:`create_task` body; caller holds ``_submit_gate``."""
        if decision.trigger_id != payload.trigger_id:
            raise ValueError(
                f"trigger_id mismatch: payload={payload.trigger_id!r}, "
                f"decision={decision.trigger_id!r}"
            )

        if decision.decision != DECISION_TASK_CREATED:
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_SKIPPED_REFUSED,
                reason=REASON_DECISION_NOT_TASK_CREATED,
            )

        existing_corr = self._submitted.get(payload.trigger_id)
        if existing_corr is not None:
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_SUBMITTED,
                correlation_id=existing_corr,
                mandate_template_ref=decision.mandate_template_ref,
                approval=self._approvals.get(payload.trigger_id),
            )

        existing_approval = self._approvals.get(payload.trigger_id)
        if existing_approval is not None:
            outcome = (
                OUTCOME_PENDING_APPROVAL
                if existing_approval.status == APPROVAL_STATUS_PENDING
                else OUTCOME_SKIPPED_REFUSED
            )
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=outcome,
                mandate_template_ref=existing_approval.mandate_template_ref,
                approval=existing_approval,
                reason=(
                    REASON_APPROVAL_REQUIRED
                    if existing_approval.status == APPROVAL_STATUS_PENDING
                    else f"approval_{existing_approval.status}"
                ),
            )

        template_ref = decision.mandate_template_ref
        if not template_ref or not template_ref.strip():
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_FAILED_TEMPLATE,
                reason=REASON_TEMPLATE_MISSING,
            )

        try:
            template, mandate = self._templates.resolve(
                template_ref,
                trigger=payload,
                policy=self._runtime.settings.policy,
            )
        except UnknownMandateTemplateError:
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_FAILED_TEMPLATE,
                mandate_template_ref=template_ref,
                reason=REASON_TEMPLATE_UNKNOWN,
            )

        if decision.requires_approval:
            # decision.rule_id is guaranteed non-empty by IntakeDecision.__post_init__
            rule_id = decision.rule_id or ""
            approval = PendingApproval(
                trigger_id=payload.trigger_id,
                rule_id=rule_id,
                mandate_template_ref=template_ref,
                channel=payload.channel,
                sender=payload.sender,
                content_digest=payload.content_digest,
                requested_at=decision.decided_at,
                status=APPROVAL_STATUS_PENDING,
            )
            self._approvals[payload.trigger_id] = approval
            self._triggers[payload.trigger_id] = payload
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_PENDING_APPROVAL,
                mandate_template_ref=template_ref,
                approval=approval,
                reason=REASON_APPROVAL_REQUIRED,
            )

        try:
            correlation_id = await self._runtime.submit(
                template.goal,
                workspace_path=template.workspace,
                mandate=mandate,
                pipeline=template.pipeline,
            )
        except PipelineSelectionError:
            # ``Runtime.submit`` validates the pipeline name against the
            # registry and the mandate's own scope *before any event is
            # emitted*, so nothing was submitted and zero trace was left.
            # A template whose pipeline cannot run under it is operator
            # misconfiguration — a record, not a crash (invariant 4) —
            # and the trigger is not recorded as submitted, so a fixed
            # template can retry.
            return TaskCreationResult(
                trigger_id=payload.trigger_id,
                outcome=OUTCOME_FAILED_PIPELINE,
                mandate_template_ref=template_ref,
                reason=REASON_PIPELINE_SELECTION,
            )
        self._submitted[payload.trigger_id] = correlation_id
        return TaskCreationResult(
            trigger_id=payload.trigger_id,
            outcome=OUTCOME_SUBMITTED,
            correlation_id=correlation_id,
            mandate_template_ref=template_ref,
        )

    async def approve(
        self,
        trigger_id: str,
        *,
        decided_at: datetime | None = None,
    ) -> TaskCreationResult:
        """Approve a pending ambient task and submit it under its template.

        Runs under the producer's submit gate for the same reason as
        :meth:`create_task`: two concurrent approves cannot double-submit;
        the second sees the approval already resolved and raises, exactly
        as a sequential double-approve would.
        """
        async with self._submit_gate:
            return await self._approve_locked(trigger_id, decided_at=decided_at)

    async def _approve_locked(
        self,
        trigger_id: str,
        *,
        decided_at: datetime | None,
    ) -> TaskCreationResult:
        """The gated :meth:`approve` body; caller holds ``_submit_gate``."""
        approval = self._approvals.get(trigger_id)
        if approval is None:
            raise KeyError(f"no approval record for trigger_id {trigger_id!r}")
        if approval.status != APPROVAL_STATUS_PENDING:
            raise ValueError(
                f"approval for {trigger_id!r} is already {approval.status!r}"
            )
        trigger = self._triggers[trigger_id]
        stamp = decided_at if decided_at is not None else datetime.now(UTC)
        if stamp.tzinfo is None:
            raise ValueError("decided_at must be timezone-aware")

        try:
            template, mandate = self._templates.resolve(
                approval.mandate_template_ref,
                trigger=trigger,
                policy=self._runtime.settings.policy,
            )
        except UnknownMandateTemplateError:
            return TaskCreationResult(
                trigger_id=trigger_id,
                outcome=OUTCOME_FAILED_TEMPLATE,
                mandate_template_ref=approval.mandate_template_ref,
                approval=approval,
                reason=REASON_TEMPLATE_UNKNOWN,
            )

        try:
            correlation_id = await self._runtime.submit(
                template.goal,
                workspace_path=template.workspace,
                mandate=mandate,
                pipeline=template.pipeline,
            )
        except PipelineSelectionError:
            # Same rule as ``_create_task_locked``: a selection refusal is
            # operator misconfiguration answered with a record, and the
            # approval stays pending so a fixed template can approve later.
            return TaskCreationResult(
                trigger_id=trigger_id,
                outcome=OUTCOME_FAILED_PIPELINE,
                mandate_template_ref=approval.mandate_template_ref,
                approval=approval,
                reason=REASON_PIPELINE_SELECTION,
            )
        resolved = PendingApproval(
            trigger_id=approval.trigger_id,
            rule_id=approval.rule_id,
            mandate_template_ref=approval.mandate_template_ref,
            channel=approval.channel,
            sender=approval.sender,
            content_digest=approval.content_digest,
            requested_at=approval.requested_at,
            status=APPROVAL_STATUS_APPROVED,
            decided_at=stamp,
            correlation_id=correlation_id,
        )
        self._approvals[trigger_id] = resolved
        self._submitted[trigger_id] = correlation_id
        return TaskCreationResult(
            trigger_id=trigger_id,
            outcome=OUTCOME_SUBMITTED,
            correlation_id=correlation_id,
            mandate_template_ref=approval.mandate_template_ref,
            approval=resolved,
        )

    def reject(
        self,
        trigger_id: str,
        *,
        decided_at: datetime | None = None,
    ) -> PendingApproval:
        """Reject a pending ambient task without calling ``Runtime.submit``."""
        approval = self._approvals.get(trigger_id)
        if approval is None:
            raise KeyError(f"no approval record for trigger_id {trigger_id!r}")
        if approval.status != APPROVAL_STATUS_PENDING:
            raise ValueError(
                f"approval for {trigger_id!r} is already {approval.status!r}"
            )
        stamp = decided_at if decided_at is not None else datetime.now(UTC)
        if stamp.tzinfo is None:
            raise ValueError("decided_at must be timezone-aware")
        resolved = PendingApproval(
            trigger_id=approval.trigger_id,
            rule_id=approval.rule_id,
            mandate_template_ref=approval.mandate_template_ref,
            channel=approval.channel,
            sender=approval.sender,
            content_digest=approval.content_digest,
            requested_at=approval.requested_at,
            status=APPROVAL_STATUS_REJECTED,
            decided_at=stamp,
        )
        self._approvals[trigger_id] = resolved
        return resolved

    def get_approval(self, trigger_id: str) -> PendingApproval | None:
        """Return the approval record for ``trigger_id``, if any."""
        return self._approvals.get(trigger_id)

    def list_pending_approvals(self) -> tuple[PendingApproval, ...]:
        """Return all currently pending approval records in insertion order."""
        return tuple(
            record
            for record in self._approvals.values()
            if record.status == APPROVAL_STATUS_PENDING
        )

    def approval_states(self) -> dict[str, str]:
        """Map ``trigger_id`` to current approval state for digest folding."""
        return {
            trigger_id: record.status
            for trigger_id, record in self._approvals.items()
        }
