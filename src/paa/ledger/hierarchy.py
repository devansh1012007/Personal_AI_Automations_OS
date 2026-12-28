"""Parent/child task-graph projection from delegation and thread ledger events (#383).

The orchestrator already journals delegation assignments, child lifecycle
transitions (``SUBAGENT_DISPATCH_*``, ``SUBAGENT_CHILD_*``), human gates, and
thread segments (``THREAD_*``) on the lineage's ledger stream. This module
folds those immutable events into a stable, navigable parent/child tree:

    root task -> delegated children (planner / executor / critic / ...)
              -> thread segments (harness stints + swaps)

Design constraints:
- Pure read-side projection: ``project_task_hierarchy(events)`` performs no
  I/O and never mutates the ledger or database.
- Cycle-safe: malformed parent pointers cannot loop; any cycle falls back to
  attaching under the root node.
- Honest status vocabulary: active, terminal, blocked (awaiting gate /
  parked / refused / outcome_unknown), and handoff history are derived
  directly from recorded events without inventing unrecorded transitions.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import replay

__all__ = [
    "HandoffRecord",
    "TaskHierarchyNode",
    "TaskHierarchyProjection",
    "project_task_hierarchy",
    "project_task_hierarchy_from_ledger",
]

_ACTIVE_CHILD_STATUSES = frozenset({"assigned", "running"})
_BLOCKED_CHILD_STATUSES = frozenset({"refused", "outcome_unknown", "parked"})
_TASK_EVENT_TYPES = frozenset(
    {
        EventType.TASK_REQUESTED,
        EventType.TASK_QUEUED,
        EventType.CONTEXT_HYDRATION_REQUESTED,
        EventType.CONTEXT_HYDRATED,
        EventType.PLAN_COMPILED,
        EventType.POLICY_CLEARED,
        EventType.POLICY_BLOCKED,
        EventType.SECURITY_VIOLATION,
        EventType.EXECUTION_STARTED,
        EventType.EXECUTION_COMPLETED,
        EventType.EXECUTION_FAILED,
        EventType.CRITIQUE_CONCLUDED,
        EventType.MUTATION_COMMITTED,
        EventType.TASK_ABANDONED,
        EventType.AWAITING_HUMAN_ATTESTATION,
        EventType.HUMAN_GATE_CLEARED,
        EventType.HUMAN_GATE_REJECTED,
        EventType.STATE_ROLLBACK_TRIGGERED,
    }
)


@dataclass(frozen=True)
class HandoffRecord:
    """One recorded ownership transition, dispatch, harness swap, or gate."""

    kind: str
    sequence_id: int | None
    recorded_at: str
    from_role: str | None = None
    to_role: str | None = None
    target_id: str | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "sequence_id": self.sequence_id,
            "recorded_at": self.recorded_at,
            "from_role": self.from_role,
            "to_role": self.to_role,
            "target_id": self.target_id,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class TaskHierarchyNode:
    """One node in the projected parent/child task hierarchy."""

    node_id: str
    parent_id: str | None
    node_kind: str  # "root_task" | "root_thread" | "delegated_child" | "thread_segment"
    role: str
    status: str
    is_active: bool
    is_blocked: bool
    blocked_reason: str | None = None
    manifest_id: str | None = None
    harness_kind: str | None = None
    adapter_kind: str | None = None
    mediation_mode: str | None = None
    evidence_tier: str | None = None
    invocation_id: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    detail: str | None = None
    children: tuple[TaskHierarchyNode, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "parent_id": self.parent_id,
            "node_kind": self.node_kind,
            "role": self.role,
            "status": self.status,
            "is_active": self.is_active,
            "is_blocked": self.is_blocked,
            "blocked_reason": self.blocked_reason,
            "manifest_id": self.manifest_id,
            "harness_kind": self.harness_kind,
            "adapter_kind": self.adapter_kind,
            "mediation_mode": self.mediation_mode,
            "evidence_tier": self.evidence_tier,
            "invocation_id": self.invocation_id,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "detail": self.detail,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass(frozen=True)
class TaskHierarchyProjection:
    """Full parent/child task graph projected from one lineage's ledger events."""

    correlation_id: str
    root: TaskHierarchyNode
    nodes: tuple[TaskHierarchyNode, ...]
    handoffs: tuple[HandoffRecord, ...]
    active_node_ids: tuple[str, ...]
    blocked_node_ids: tuple[str, ...]
    child_count: int
    segment_count: int
    role_summary: dict[str, int] = field(default_factory=dict)

    def nodes_by_role(self, role: str) -> list[TaskHierarchyNode]:
        """Return all nodes matching ``role`` (role, manifest_id, or harness_kind)."""
        needle = role.strip().lower()
        if not needle:
            return []
        matched: list[TaskHierarchyNode] = []
        for node in self.nodes:
            candidates = (
                node.role,
                node.manifest_id or "",
                node.harness_kind or "",
            )
            if any(c.strip().lower() == needle for c in candidates if c):
                matched.append(node)
        return matched

    def format_tree(self) -> str:
        """Render a concise, deterministic ASCII tree summary for CLI or chat."""
        lines: list[str] = []

        def _render(node: TaskHierarchyNode, prefix: str, is_last: bool, is_root: bool) -> None:
            connector = "" if is_root else ("`-- " if is_last else "|-- ")
            flags: list[str] = []
            if node.is_active:
                flags.append("active")
            if node.is_blocked:
                reason = f": {node.blocked_reason}" if node.blocked_reason else ""
                flags.append(f"blocked{reason}")
            flag_str = f" ({', '.join(flags)})" if flags else ""
            extra_parts: list[str] = []
            if node.manifest_id and node.manifest_id != node.role:
                extra_parts.append(f"manifest={node.manifest_id}")
            if node.harness_kind and node.harness_kind != node.role:
                extra_parts.append(f"harness={node.harness_kind}")
            extra = f" [{' '.join(extra_parts)}]" if extra_parts else ""
            lines.append(
                f"{prefix}{connector}[{node.role}] {node.node_id} — {node.status}{flag_str}{extra}"
            )
            child_prefix = "" if is_root else (prefix + ("    " if is_last else "|   "))
            for idx, child in enumerate(node.children):
                _render(child, child_prefix, idx == len(node.children) - 1, False)

        _render(self.root, "", True, True)
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "root": self.root.to_dict(),
            "nodes": [n.to_dict() for n in self.nodes],
            "handoffs": [h.to_dict() for h in self.handoffs],
            "active_node_ids": list(self.active_node_ids),
            "blocked_node_ids": list(self.blocked_node_ids),
            "child_count": self.child_count,
            "segment_count": self.segment_count,
            "role_summary": dict(self.role_summary),
        }


@dataclass
class _MutableNode:
    node_id: str
    parent_id: str | None
    node_kind: str
    role: str
    status: str
    order: int
    blocked_reason: str | None = None
    manifest_id: str | None = None
    harness_kind: str | None = None
    adapter_kind: str | None = None
    mediation_mode: str | None = None
    evidence_tier: str | None = None
    invocation_id: str | None = None
    started_at: str | None = None
    ended_at: str | None = None
    detail: str | None = None
    parked: bool = False


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def project_task_hierarchy(
    events: Sequence[LedgerEvent],
    *,
    correlation_id: str | uuid.UUID | None = None,
) -> TaskHierarchyProjection:
    """Fold a lineage's ledger events into a navigable parent/child task graph."""
    if not events and correlation_id is None:
        raise ValueError(
            "cannot project hierarchy from an empty event stream without correlation_id"
        )

    cid = str(correlation_id) if correlation_id is not None else str(events[0].correlation_id)
    has_task_events = any(e.event_type in _TASK_EVENT_TYPES for e in events)
    has_thread_events = any(
        e.event_type
        in (
            EventType.THREAD_CREATED,
            EventType.THREAD_SEGMENT_STARTED,
            EventType.THREAD_SEGMENT_ENDED,
            EventType.THREAD_HARNESS_SWAPPED,
        )
        for e in events
    )

    root_kind = "root_task" if (has_task_events or not has_thread_events) else "root_thread"
    root_role = "orchestrator" if root_kind == "root_task" else "thread"
    root_status = "UNKNOWN"
    root_blocked_reason: str | None = None
    root_is_terminal = False
    root_started_at = events[0].recorded_at.isoformat() if events else None
    root_ended_at: str | None = None

    if events and has_task_events:
        proj = replay(events)
        root_status = proj.phase.value
        root_is_terminal = proj.is_terminal
        root_blocked_reason = proj.awaiting_reason or proj.policy_reason
        if root_is_terminal:
            root_ended_at = events[-1].recorded_at.isoformat()
    elif events and has_thread_events:
        root_status = "ACTIVE"

    nodes_map: dict[str, _MutableNode] = {
        cid: _MutableNode(
            node_id=cid,
            parent_id=None,
            node_kind=root_kind,
            role=root_role,
            status=root_status,
            order=0,
            blocked_reason=root_blocked_reason,
            started_at=root_started_at,
            ended_at=root_ended_at,
        )
    }
    handoffs: list[HandoffRecord] = []
    next_order = 1

    def _get_or_create(
        node_id: str,
        *,
        parent_id: str,
        node_kind: str,
        role: str,
        status: str,
    ) -> _MutableNode:
        nonlocal next_order
        existing = nodes_map.get(node_id)
        if existing is not None:
            return existing
        created = _MutableNode(
            node_id=node_id,
            parent_id=parent_id,
            node_kind=node_kind,
            role=role,
            status=status,
            order=next_order,
        )
        next_order += 1
        nodes_map[node_id] = created
        return created

    for event in events:
        etype = event.event_type
        payload = event.payload or {}
        ts = event.recorded_at.isoformat()

        if etype is EventType.SUBAGENT_DISPATCH_ASSIGNED:
            child_id = _str_or_none(payload.get("task_id"))
            if not child_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            manifest_id = _str_or_none(payload.get("manifest_id"))
            expertise = _str_or_none(payload.get("expertise"))
            harness_kind = _str_or_none(payload.get("harness_kind"))
            role = expertise or manifest_id or harness_kind or "subagent"
            node = _get_or_create(
                child_id,
                parent_id=parent_id,
                node_kind="delegated_child",
                role=role,
                status="assigned",
            )
            node.parent_id = parent_id
            node.role = role
            node.manifest_id = manifest_id or node.manifest_id
            node.harness_kind = harness_kind or node.harness_kind
            node.mediation_mode = _str_or_none(payload.get("mediation_mode")) or node.mediation_mode
            node.evidence_tier = _str_or_none(payload.get("evidence_tier")) or node.evidence_tier
            handoffs.append(
                HandoffRecord(
                    kind="dispatch_assigned",
                    sequence_id=event.sequence_id,
                    recorded_at=ts,
                    from_role=event.agent_role or "orchestrator",
                    to_role=role,
                    target_id=child_id,
                    detail=manifest_id,
                )
            )

        elif etype is EventType.SUBAGENT_DISPATCH_REFUSED:
            child_id = _str_or_none(payload.get("task_id"))
            if not child_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            manifest_id = _str_or_none(payload.get("manifest_id"))
            reason = _str_or_none(payload.get("reason"))
            role = manifest_id or "subagent"
            node = _get_or_create(
                child_id,
                parent_id=parent_id,
                node_kind="delegated_child",
                role=role,
                status="refused",
            )
            node.status = "refused"
            node.manifest_id = manifest_id or node.manifest_id
            node.blocked_reason = reason or "dispatch refused"
            node.detail = reason
            node.ended_at = ts
            handoffs.append(
                HandoffRecord(
                    kind="dispatch_refused",
                    sequence_id=event.sequence_id,
                    recorded_at=ts,
                    from_role=event.agent_role or "orchestrator",
                    to_role=role,
                    target_id=child_id,
                    detail=reason,
                )
            )

        elif etype is EventType.SUBAGENT_CHILD_STARTED:
            child_id = _str_or_none(payload.get("child_task_id"))
            if not child_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            manifest_id = _str_or_none(payload.get("manifest_id"))
            adapter_kind = _str_or_none(payload.get("adapter_kind"))
            node = _get_or_create(
                child_id,
                parent_id=parent_id,
                node_kind="delegated_child",
                role=manifest_id or adapter_kind or "subagent",
                status="running",
            )
            node.parent_id = parent_id
            node.status = "running"
            node.manifest_id = manifest_id or node.manifest_id
            node.adapter_kind = adapter_kind or node.adapter_kind
            node.invocation_id = _str_or_none(payload.get("invocation_id")) or node.invocation_id
            node.evidence_tier = (
                _str_or_none(payload.get("evidence_tier_cap")) or node.evidence_tier
            )
            node.started_at = _str_or_none(payload.get("started_at")) or ts

        elif etype in (
            EventType.SUBAGENT_CHILD_FINISHED,
            EventType.SUBAGENT_CHILD_FAILED,
            EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
        ):
            child_id = _str_or_none(payload.get("child_task_id"))
            if not child_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            manifest_id = _str_or_none(payload.get("manifest_id"))
            adapter_kind = _str_or_none(payload.get("adapter_kind"))
            parked = bool(payload.get("parked", False))
            if etype is EventType.SUBAGENT_CHILD_FINISHED:
                status = "finished"
            elif etype is EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN:
                status = "parked" if parked else "outcome_unknown"
            else:
                status = "parked" if parked else "failed"
            node = _get_or_create(
                child_id,
                parent_id=parent_id,
                node_kind="delegated_child",
                role=manifest_id or adapter_kind or "subagent",
                status=status,
            )
            node.parent_id = parent_id
            node.status = status
            node.parked = parked
            node.manifest_id = manifest_id or node.manifest_id
            node.adapter_kind = adapter_kind or node.adapter_kind
            node.invocation_id = _str_or_none(payload.get("invocation_id")) or node.invocation_id
            node.evidence_tier = (
                _str_or_none(payload.get("evidence_tier_achieved")) or node.evidence_tier
            )
            node.started_at = node.started_at or _str_or_none(payload.get("started_at"))
            node.ended_at = _str_or_none(payload.get("ended_at")) or ts
            detail = _str_or_none(payload.get("detail")) or _str_or_none(payload.get("exit_state"))
            node.detail = detail
            if status in _BLOCKED_CHILD_STATUSES:
                node.blocked_reason = detail or status

        elif etype is EventType.THREAD_SEGMENT_STARTED:
            seg_id = _str_or_none(payload.get("segment_id"))
            if not seg_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            harness = _str_or_none(payload.get("harness")) or "harness"
            node = _get_or_create(
                seg_id,
                parent_id=parent_id,
                node_kind="thread_segment",
                role=harness,
                status="running",
            )
            node.harness_kind = harness
            node.status = "running"
            node.started_at = ts

        elif etype is EventType.THREAD_SEGMENT_ENDED:
            seg_id = _str_or_none(payload.get("segment_id"))
            if not seg_id:
                continue
            parent_id = _str_or_none(payload.get("parent_task_id")) or cid
            harness = _str_or_none(payload.get("harness")) or "harness"
            reason = _str_or_none(payload.get("reason")) or "completed"
            node = _get_or_create(
                seg_id,
                parent_id=parent_id,
                node_kind="thread_segment",
                role=harness,
                status=reason,
            )
            node.harness_kind = harness
            node.status = reason
            node.ended_at = ts
            exit_code = payload.get("exit_code")
            timed_out = bool(payload.get("timed_out", False))
            if timed_out:
                node.detail = "timed_out"
            elif exit_code is not None:
                node.detail = f"exit_code={exit_code}"

        elif etype is EventType.THREAD_HARNESS_SWAPPED:
            from_h = _str_or_none(payload.get("from_harness"))
            to_h = _str_or_none(payload.get("to_harness"))
            after_seg = _str_or_none(payload.get("after_segment"))
            handoffs.append(
                HandoffRecord(
                    kind="harness_swapped",
                    sequence_id=event.sequence_id,
                    recorded_at=ts,
                    from_role=from_h,
                    to_role=to_h,
                    target_id=after_seg,
                    detail=f"{from_h} -> {to_h}" if (from_h and to_h) else to_h,
                )
            )

        elif etype is EventType.AWAITING_HUMAN_ATTESTATION:
            reason = _str_or_none(payload.get("reason")) or _str_or_none(payload.get("gate"))
            handoffs.append(
                HandoffRecord(
                    kind="gate_awaiting",
                    sequence_id=event.sequence_id,
                    recorded_at=ts,
                    from_role=event.agent_role or "orchestrator",
                    to_role="human",
                    target_id=_str_or_none(payload.get("gate_id")) or cid,
                    detail=reason,
                )
            )

        elif etype in (EventType.HUMAN_GATE_CLEARED, EventType.HUMAN_GATE_REJECTED):
            kind = "gate_cleared" if etype is EventType.HUMAN_GATE_CLEARED else "gate_rejected"
            handoffs.append(
                HandoffRecord(
                    kind=kind,
                    sequence_id=event.sequence_id,
                    recorded_at=ts,
                    from_role="human",
                    to_role="orchestrator",
                    target_id=_str_or_none(payload.get("gate_id")) or cid,
                    detail=_str_or_none(payload.get("note")),
                )
            )

    # Normalize parent links (attach missing/cyclic parents to root cid).
    children_by_parent: dict[str, list[str]] = {nid: [] for nid in nodes_map}
    for nid, mnode in nodes_map.items():
        if nid == cid:
            continue
        parent = mnode.parent_id or cid
        if parent not in nodes_map or parent == nid:
            parent = cid
        else:
            # Guard against multi-hop cycles.
            seen = {nid}
            cursor: str | None = parent
            while cursor is not None and cursor != cid:
                if cursor in seen:
                    parent = cid
                    break
                seen.add(cursor)
                cursor = nodes_map[cursor].parent_id if cursor in nodes_map else None
        mnode.parent_id = parent
        children_by_parent[parent].append(nid)

    for child_ids in children_by_parent.values():
        child_ids.sort(key=lambda nid: nodes_map[nid].order)

    flat_nodes: list[TaskHierarchyNode] = []

    def _freeze(nid: str) -> TaskHierarchyNode:
        m = nodes_map[nid]
        frozen_children = tuple(_freeze(child_id) for child_id in children_by_parent[nid])
        if nid == cid:
            if m.node_kind == "root_thread":
                is_active = any(c.is_active for c in frozen_children) or m.status == "ACTIVE"
                is_blocked = False
            else:
                is_blocked = m.status in ("AWAITING_HUMAN", "BLOCKED")
                is_active = not root_is_terminal and not is_blocked
        elif m.node_kind == "thread_segment":
            is_active = m.status == "running"
            is_blocked = False
        else:
            is_active = m.status in _ACTIVE_CHILD_STATUSES
            is_blocked = m.status in _BLOCKED_CHILD_STATUSES or m.parked

        node = TaskHierarchyNode(
            node_id=m.node_id,
            parent_id=m.parent_id,
            node_kind=m.node_kind,
            role=m.role,
            status=m.status,
            is_active=is_active,
            is_blocked=is_blocked,
            blocked_reason=m.blocked_reason if is_blocked else None,
            manifest_id=m.manifest_id,
            harness_kind=m.harness_kind,
            adapter_kind=m.adapter_kind,
            mediation_mode=m.mediation_mode,
            evidence_tier=m.evidence_tier,
            invocation_id=m.invocation_id,
            started_at=m.started_at,
            ended_at=m.ended_at,
            detail=m.detail,
            children=frozen_children,
        )
        return node

    root_node = _freeze(cid)

    def _collect(node: TaskHierarchyNode) -> None:
        flat_nodes.append(node)
        for child in node.children:
            _collect(child)

    _collect(root_node)

    active_ids = tuple(n.node_id for n in flat_nodes if n.is_active)
    blocked_ids = tuple(n.node_id for n in flat_nodes if n.is_blocked)
    child_count = sum(1 for n in flat_nodes if n.node_kind == "delegated_child")
    segment_count = sum(1 for n in flat_nodes if n.node_kind == "thread_segment")
    role_summary: dict[str, int] = {}
    for n in flat_nodes:
        role_summary[n.role] = role_summary.get(n.role, 0) + 1

    return TaskHierarchyProjection(
        correlation_id=cid,
        root=root_node,
        nodes=tuple(flat_nodes),
        handoffs=tuple(handoffs),
        active_node_ids=active_ids,
        blocked_node_ids=blocked_ids,
        child_count=child_count,
        segment_count=segment_count,
        role_summary=role_summary,
    )


async def project_task_hierarchy_from_ledger(
    ledger: Any,
    correlation_id: uuid.UUID | str,
) -> TaskHierarchyProjection | None:
    """Read ``correlation_id`` from ``ledger`` and return its hierarchy, or ``None`` if absent."""
    cid = (
        correlation_id
        if isinstance(correlation_id, uuid.UUID)
        else uuid.UUID(str(correlation_id))
    )
    events = await ledger.read_correlation(cid)
    if not events:
        return None
    return project_task_hierarchy(events, correlation_id=cid)
