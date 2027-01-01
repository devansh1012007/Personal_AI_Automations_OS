"""Centralized ledger-backed task inbox and agent/question router (#382).

Projects active and blocked task lineages from the immutable ledger into one
unified control-plane inbox with:

- task status, owner/active agent role, next action, blockers, open questions,
  and remaining plan todo items;
- deterministic question/update routing across ``planner``, ``executor``,
  ``reviewer``, ``coder``, and ``human`` roles;
- durable agent-switch handoffs recorded directly on the task's correlation ID
  so chat, CLI, API, and dashboard all read the exact same projection.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.replay import replay
from paa.ledger.store import LedgerStore

__all__ = [
    "VALID_AGENT_ROLES",
    "InboxItem",
    "RouteDecision",
    "list_inbox_items",
    "project_inbox_item",
    "record_agent_switch",
    "route_operator_message",
]

VALID_AGENT_ROLES = frozenset({"planner", "executor", "reviewer", "coder", "orchestrator", "human"})

_PLAN_KEYWORDS = ("plan", "design", "architect", "todo", "roadmap", "scope", "break down", "steps")
_REVIEW_KEYWORDS = ("review", "audit", "verify", "check", "critic", "test", "approve", "validate")
_EXEC_KEYWORDS = ("fix", "implement", "build", "write", "run", "patch", "refactor", "code", "ship")
_STATUS_KEYWORDS = ("status", "update", "progress", "where are we", "blocked", "what's next")


@dataclass(frozen=True)
class InboxItem:
    """One centralized task-inbox row projected from a lineage's ledger events."""

    correlation_id: str
    goal: str
    status: str
    active_role: str
    owner_role: str
    next_action: str
    blockers: tuple[str, ...]
    open_questions: tuple[str, ...]
    todos: tuple[str, ...]
    is_terminal: bool
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "goal": self.goal,
            "status": self.status,
            "active_role": self.active_role,
            "owner_role": self.owner_role,
            "next_action": self.next_action,
            "blockers": list(self.blockers),
            "open_questions": list(self.open_questions),
            "todos": list(self.todos),
            "is_terminal": self.is_terminal,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class RouteDecision:
    """Deterministic routing decision for an operator question, todo, or update."""

    correlation_id: str
    target_role: str
    intent: str  # "status" | "question" | "plan" | "execute" | "review" | "human_gate"
    rationale: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "correlation_id": self.correlation_id,
            "target_role": self.target_role,
            "intent": self.intent,
            "rationale": self.rationale,
        }


def _str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def project_inbox_item(
    events: Sequence[LedgerEvent],
    *,
    correlation_id: str | uuid.UUID | None = None,
) -> InboxItem:
    """Fold one lineage's ledger events into a centralized :class:`InboxItem`."""
    if not events:
        raise ValueError("cannot project inbox item from an empty event stream")

    cid = str(correlation_id) if correlation_id is not None else str(events[0].correlation_id)
    proj = replay(events)
    goal = ""
    active_role = "orchestrator"
    owner_role = "orchestrator"
    blockers: list[str] = []
    open_questions: list[str] = []
    completed_steps = set(proj.completed_steps)

    for ev in events:
        payload = ev.payload or {}
        if ev.event_type is EventType.TASK_REQUESTED and not goal:
            goal = _str_or_none(payload.get("goal")) or ""
            if not goal:
                req = payload.get("request")
                if isinstance(req, dict):
                    goal = _str_or_none(req.get("goal")) or ""
        elif ev.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED:
            role = (
                _str_or_none(payload.get("expertise"))
                or _str_or_none(payload.get("manifest_id"))
                or "executor"
            )
            active_role = role
            owner_role = role
        elif ev.event_type is EventType.SUBAGENT_CHILD_STARTED:
            role = (
                _str_or_none(payload.get("role"))
                or _str_or_none(payload.get("manifest_id"))
                or active_role
            )
            active_role = role
        elif ev.event_type is EventType.SUBAGENT_DISPATCH_REFUSED:
            reason = _str_or_none(payload.get("reason")) or "subagent dispatch refused"
            blockers.append(reason)
        elif ev.event_type is EventType.AWAITING_HUMAN_ATTESTATION:
            reason = _str_or_none(payload.get("reason")) or "awaiting human approval"
            open_questions.append(reason)
            active_role = "human"
        elif ev.event_type in (EventType.HUMAN_GATE_CLEARED, EventType.HUMAN_GATE_REJECTED):
            if open_questions:
                open_questions.pop()
            if ev.event_type is EventType.HUMAN_GATE_CLEARED:
                active_role = owner_role

    if proj.awaiting_reason and proj.awaiting_reason not in blockers:
        blockers.append(proj.awaiting_reason)
    if proj.policy_reason and proj.policy_reason not in blockers:
        blockers.append(proj.policy_reason)

    todos: list[str] = []
    for idx, step in enumerate(proj.plan_steps):
        if idx in completed_steps:
            continue
        action = _str_or_none(step.get("action")) or _str_or_none(step.get("description"))
        if action:
            todos.append(action)

    if proj.is_terminal:
        next_action = f"done ({proj.phase.value.lower()})"
    elif open_questions:
        next_action = f"answer gate: {open_questions[-1]}"
    elif blockers:
        next_action = f"unblock: {blockers[-1]}"
    elif todos:
        next_action = todos[0]
    else:
        next_action = f"continue with {active_role}"

    return InboxItem(
        correlation_id=cid,
        goal=goal or "(untitled task)",
        status=proj.phase.value,
        active_role=active_role,
        owner_role=owner_role,
        next_action=next_action,
        blockers=tuple(blockers),
        open_questions=tuple(open_questions),
        todos=tuple(todos),
        is_terminal=proj.is_terminal,
        updated_at=events[-1].recorded_at.isoformat(),
    )


def route_operator_message(
    item: InboxItem,
    message: str,
    *,
    requested_role: str | None = None,
) -> RouteDecision:
    """Route a human question, todo, or status request to the appropriate agent role."""
    text = message.strip().lower()
    if requested_role is not None and requested_role.strip():
        role = requested_role.strip().lower()
        if role not in VALID_AGENT_ROLES:
            raise ValueError(
                f"unknown role {requested_role!r}; expected one of {sorted(VALID_AGENT_ROLES)}"
            )
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role=role,
            intent="question" if "?" in text else "execute",
            rationale=f"explicit operator target role={role}",
        )

    if any(k in text for k in _STATUS_KEYWORDS):
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role=item.active_role,
            intent="status",
            rationale=f"status query routed to active role {item.active_role}",
        )
    if item.open_questions and ("approve" in text or "reject" in text or "gate" in text):
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role="human",
            intent="human_gate",
            rationale="task has an open human attestation gate",
        )
    if any(k in text for k in _REVIEW_KEYWORDS):
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role="reviewer",
            intent="review",
            rationale="verification/review keywords matched",
        )
    if any(k in text for k in _PLAN_KEYWORDS):
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role="planner",
            intent="plan",
            rationale="planning/todo keywords matched",
        )
    if any(k in text for k in _EXEC_KEYWORDS):
        return RouteDecision(
            correlation_id=item.correlation_id,
            target_role="coder" if item.active_role == "coder" else "executor",
            intent="execute",
            rationale="execution/implementation keywords matched",
        )
    return RouteDecision(
        correlation_id=item.correlation_id,
        target_role=item.active_role,
        intent="question" if "?" in text else "plan",
        rationale=f"defaulted to current active role {item.active_role}",
    )


async def record_agent_switch(
    ledger: LedgerStore,
    correlation_id: uuid.UUID | str,
    *,
    from_role: str,
    to_role: str,
    reason: str | None = None,
) -> LedgerEvent:
    """Record a durable agent-role handoff on ``correlation_id``."""
    role_clean = to_role.strip().lower()
    if role_clean not in VALID_AGENT_ROLES:
        raise ValueError(
            f"unknown role {to_role!r}; expected one of {sorted(VALID_AGENT_ROLES)}"
        )
    cid = (
        correlation_id
        if isinstance(correlation_id, uuid.UUID)
        else uuid.UUID(str(correlation_id))
    )
    handoff_id = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "v": 1,
        "task_id": handoff_id,
        "parent_task_id": str(cid),
        "manifest_id": role_clean,
        "expertise": role_clean,
        "from_role": from_role,
    }
    if reason:
        payload["reason"] = reason
    return await ledger.append(
        LedgerEvent.create(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            attempt=0,
            discriminator=f"inbox-switch:{handoff_id}",
            agent_role=from_role,
            payload=payload,
        )
    )


async def list_inbox_items(
    ledger: LedgerStore,
    *,
    include_terminal: bool = False,
    limit: int = 50,
) -> list[InboxItem]:
    """Build the centralized inbox across task lineages in ``ledger``."""
    from paa.ledger.recovery import is_task_lineage

    if include_terminal:
        rows = await ledger._db.fetch_all(
            (
                "SELECT correlation_id FROM system_state_correlation_head "
                "ORDER BY updated_at DESC LIMIT ?"
            ),
            (max(1, limit * 4),),
        )
        cids = [uuid.UUID(str(r["correlation_id"])) for r in rows]
    else:
        heads = await ledger.open_correlations(limit=max(1, limit * 4), newest_first=True)
        cids = [uuid.UUID(str(h.correlation_id)) for h in heads]
    items: list[InboxItem] = []
    for cid in cids:
        kinds = await ledger.read_correlation_event_types(cid)
        if not is_task_lineage(cid, kinds):
            continue
        events = await ledger.read_correlation(cid)
        if not events:
            continue
        item = project_inbox_item(events, correlation_id=cid)
        if not include_terminal and item.is_terminal:
            continue
        items.append(item)

    # Order: open questions / blockers first, then active, then terminal; newest first within tier.
    def _sort_key(it: InboxItem) -> tuple[int, str]:
        if it.open_questions or it.blockers:
            tier = 0
        elif not it.is_terminal:
            tier = 1
        else:
            tier = 2
        return (tier, it.updated_at)

    items.sort(key=lambda it: (_sort_key(it)[0], it.updated_at), reverse=False)
    return items[: max(1, limit)]
