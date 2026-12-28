"""First-class thread/task participant binding for CoderAgent, ACP, and specialists (#384).

Provides a single explicit :class:`ExecutionBinding` identity shared by
in-process :class:`~paa.coder.agent.CoderAgent` instances, external ACP
sessions, and planner/executor/reviewer specialists:

- Carries ``correlation_id`` (the thread or parent task lineage),
  ``parent_task_id``, ``child_task_id``, ``thread_id``, ``role``,
  ``participant_kind``, ``attempt``, and optional ``handoff_packet_sha256``.
- Emits ``SUBAGENT_DISPATCH_ASSIGNED`` + ``SUBAGENT_CHILD_STARTED`` when a
  participant attaches to a lineage, and ``SUBAGENT_CHILD_FINISHED`` or
  ``SUBAGENT_CHILD_FAILED`` when it completes or closes.
- Keeps tool journaling and memory writes on the bound ``correlation_id`` so
  replay and task-hierarchy projections reconstruct the full parent/child
  graph without implicit or orphaned lineages.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore

__all__ = [
    "ExecutionBinding",
    "ParticipantBindingContext",
    "emit_binding_attached",
    "emit_binding_finished",
]


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ExecutionBinding:
    """Explicit parent/thread execution binding for a coder, ACP, or specialist run."""

    correlation_id: uuid.UUID
    role: str = "coder"
    participant_kind: str = "coder_agent"  # "coder_agent" | "acp_client" | "planner" | ...
    parent_task_id: str | None = None
    child_task_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    thread_id: str | None = None
    attempt: int = 1
    handoff_packet_sha256: str | None = None
    invocation_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    from_role: str = "orchestrator"

    def __post_init__(self) -> None:
        if self.attempt < 1:
            raise ValueError(f"attempt must be >= 1, got {self.attempt}")
        if not self.role.strip():
            raise ValueError("role must be non-empty")
        if not self.participant_kind.strip():
            raise ValueError("participant_kind must be non-empty")

    @property
    def effective_parent_id(self) -> str:
        return self.parent_task_id or self.thread_id or str(self.correlation_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": str(self.correlation_id),
            "parent_task_id": self.effective_parent_id,
            "child_task_id": self.child_task_id,
            "thread_id": self.thread_id,
            "role": self.role,
            "participant_kind": self.participant_kind,
            "attempt": self.attempt,
            "handoff_packet_sha256": self.handoff_packet_sha256,
            "invocation_id": self.invocation_id,
            "from_role": self.from_role,
        }


async def emit_binding_attached(
    ledger: LedgerStore,
    binding: ExecutionBinding,
) -> tuple[LedgerEvent, LedgerEvent]:
    """Journal dispatch + start events on ``binding.correlation_id`` before execution."""
    started_at = _utc_now_iso()
    dispatch_payload: dict[str, Any] = {
        "v": 1,
        "task_id": binding.child_task_id,
        "parent_task_id": binding.effective_parent_id,
        "manifest_id": binding.participant_kind,
        "harness_kind": binding.participant_kind,
        "expertise": binding.role,
        "attempt": binding.attempt,
    }
    if binding.thread_id is not None:
        dispatch_payload["thread_id"] = binding.thread_id
    if binding.handoff_packet_sha256 is not None:
        dispatch_payload["handoff_packet_sha256"] = binding.handoff_packet_sha256

    assigned = await ledger.append(
        LedgerEvent.create(
            binding.correlation_id,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            attempt=binding.attempt,
            discriminator=f"binding:{binding.child_task_id}:ASSIGNED",
            agent_role=binding.from_role,
            payload=dispatch_payload,
        )
    )

    started_payload: dict[str, Any] = {
        "v": 1,
        "invocation_id": binding.invocation_id,
        "correlation_id": str(binding.correlation_id),
        "parent_task_id": binding.effective_parent_id,
        "child_task_id": binding.child_task_id,
        "manifest_id": binding.participant_kind,
        "adapter_kind": binding.participant_kind,
        "role": binding.role,
        "attempt": binding.attempt,
        "started_at": started_at,
    }
    if binding.thread_id is not None:
        started_payload["thread_id"] = binding.thread_id
    if binding.handoff_packet_sha256 is not None:
        started_payload["handoff_packet_sha256"] = binding.handoff_packet_sha256

    started = await ledger.append(
        LedgerEvent.create(
            binding.correlation_id,
            EventType.SUBAGENT_CHILD_STARTED,
            attempt=binding.attempt,
            discriminator=f"binding:{binding.child_task_id}:STARTED",
            agent_role=binding.role,
            payload=started_payload,
        )
    )
    return assigned, started


async def emit_binding_finished(
    ledger: LedgerStore,
    binding: ExecutionBinding,
    *,
    success: bool = True,
    detail: str | None = None,
) -> LedgerEvent:
    """Journal terminal completion/failure for a bound participant on its lineage."""
    etype = (
        EventType.SUBAGENT_CHILD_FINISHED if success else EventType.SUBAGENT_CHILD_FAILED
    )
    payload: dict[str, Any] = {
        "v": 1,
        "invocation_id": binding.invocation_id,
        "correlation_id": str(binding.correlation_id),
        "parent_task_id": binding.effective_parent_id,
        "child_task_id": binding.child_task_id,
        "manifest_id": binding.participant_kind,
        "adapter_kind": binding.participant_kind,
        "role": binding.role,
        "attempt": binding.attempt,
        "ended_at": _utc_now_iso(),
    }
    if detail is not None:
        payload["detail"] = detail
    return await ledger.append(
        LedgerEvent.create(
            binding.correlation_id,
            etype,
            attempt=binding.attempt,
            discriminator=f"binding:{binding.child_task_id}:ENDED",
            agent_role=binding.role,
            payload=payload,
        )
    )


class ParticipantBindingContext:
    """Async context manager binding any participant (ACP, coder, specialist) to a lineage."""

    def __init__(self, ledger: LedgerStore, binding: ExecutionBinding) -> None:
        self._ledger = ledger
        self._binding = binding
        self._closed = False

    @property
    def binding(self) -> ExecutionBinding:
        return self._binding

    async def __aenter__(self) -> ExecutionBinding:
        await emit_binding_attached(self._ledger, self._binding)
        return self._binding

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        _tb: Any,
    ) -> None:
        if self._closed:
            return
        self._closed = True
        if exc_type is None:
            await emit_binding_finished(self._ledger, self._binding, success=True)
        else:
            await emit_binding_finished(
                self._ledger,
                self._binding,
                success=False,
                detail=f"{exc_type.__name__}: {exc}" if exc else exc_type.__name__,
            )
