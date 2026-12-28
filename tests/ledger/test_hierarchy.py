"""Tests for parent/child task-graph projection from delegation and thread events (#383)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.hierarchy import (
    project_task_hierarchy,
    project_task_hierarchy_from_ledger,
)
from paa.ledger.store import LedgerStore


def _ev(
    cid: uuid.UUID,
    etype: EventType,
    payload: dict[str, object],
    *,
    seq: int,
    agent_role: str | None = "orchestrator",
) -> LedgerEvent:
    return LedgerEvent(
        correlation_id=cid,
        event_type=etype,
        payload=payload,
        agent_role=agent_role,
        sequence_id=seq,
        recorded_at=datetime(2026, 12, 28, 10, 0, 0, tzinfo=UTC) + timedelta(seconds=seq),
    )


def test_root_only_task_active_and_completed() -> None:
    cid = uuid.uuid4()
    active_events = [
        _ev(cid, EventType.TASK_REQUESTED, {"goal": "audit repo"}, seq=1),
        _ev(cid, EventType.TASK_QUEUED, {}, seq=2),
    ]
    proj_active = project_task_hierarchy(active_events)
    assert proj_active.correlation_id == str(cid)
    assert proj_active.root.node_kind == "root_task"
    assert proj_active.root.role == "orchestrator"
    assert proj_active.root.is_active is True
    assert proj_active.root.is_blocked is False
    assert proj_active.active_node_ids == (str(cid),)
    assert proj_active.blocked_node_ids == ()
    assert proj_active.child_count == 0
    assert proj_active.segment_count == 0

    completed_events = [
        *active_events,
        _ev(cid, EventType.MUTATION_COMMITTED, {}, seq=3),
    ]
    proj_done = project_task_hierarchy(completed_events)
    assert proj_done.root.status == "COMMITTED"
    assert proj_done.root.is_active is False
    assert proj_done.active_node_ids == ()
    assert proj_done.root.ended_at is not None


def test_human_gate_blocks_root_and_records_handoff_history() -> None:
    cid = uuid.uuid4()
    events = [
        _ev(cid, EventType.TASK_REQUESTED, {"goal": "deploy"}, seq=1),
        _ev(
            cid,
            EventType.AWAITING_HUMAN_ATTESTATION,
            {"gate_id": "gate-1", "reason": "confirm prod rollout"},
            seq=2,
        ),
    ]
    proj = project_task_hierarchy(events)
    assert proj.root.is_blocked is True
    assert proj.root.is_active is False
    assert proj.root.blocked_reason == "confirm prod rollout"
    assert proj.blocked_node_ids == (str(cid),)
    assert len(proj.handoffs) == 1
    assert proj.handoffs[0].kind == "gate_awaiting"
    assert proj.handoffs[0].to_role == "human"
    assert proj.handoffs[0].detail == "confirm prod rollout"

    cleared = [
        *events,
        _ev(
            cid,
            EventType.HUMAN_GATE_CLEARED,
            {"gate_id": "gate-1", "note": "approved"},
            seq=3,
            agent_role="human",
        ),
    ]
    proj_cleared = project_task_hierarchy(cleared)
    assert proj_cleared.root.is_blocked is False
    assert [h.kind for h in proj_cleared.handoffs] == ["gate_awaiting", "gate_cleared"]


def test_multilevel_delegation_tree_and_role_filtering() -> None:
    cid = uuid.uuid4()
    events = [
        _ev(cid, EventType.TASK_REQUESTED, {"goal": "refactor auth"}, seq=1),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            {
                "task_id": "child-plan",
                "manifest_id": "planner-v1",
                "expertise": "planner",
                "harness_kind": "codex",
                "mediation_mode": "sandboxed",
                "evidence_tier": "observed",
            },
            seq=2,
        ),
        _ev(
            cid,
            EventType.SUBAGENT_CHILD_STARTED,
            {
                "invocation_id": "inv-1",
                "parent_task_id": str(cid),
                "child_task_id": "child-plan",
                "manifest_id": "planner-v1",
                "adapter_kind": "subprocess",
            },
            seq=3,
        ),
        _ev(
            cid,
            EventType.SUBAGENT_CHILD_FINISHED,
            {
                "invocation_id": "inv-1",
                "parent_task_id": str(cid),
                "child_task_id": "child-plan",
                "manifest_id": "planner-v1",
                "evidence_tier_achieved": "verified",
            },
            seq=4,
        ),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            {
                "task_id": "child-exec",
                "parent_task_id": "child-plan",
                "manifest_id": "executor-v1",
                "expertise": "executor",
                "harness_kind": "claude-code",
            },
            seq=5,
            agent_role="planner",
        ),
        _ev(
            cid,
            EventType.SUBAGENT_CHILD_STARTED,
            {
                "invocation_id": "inv-2",
                "parent_task_id": "child-plan",
                "child_task_id": "child-exec",
                "manifest_id": "executor-v1",
                "adapter_kind": "subprocess",
            },
            seq=6,
            agent_role="planner",
        ),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            {
                "task_id": "child-critic",
                "parent_task_id": "child-exec",
                "manifest_id": "critic-v1",
                "expertise": "critic",
            },
            seq=7,
            agent_role="executor",
        ),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_REFUSED,
            {
                "task_id": "child-critic",
                "parent_task_id": "child-exec",
                "manifest_id": "critic-v1",
                "reason": "missing capability: fs.read",
            },
            seq=8,
            agent_role="executor",
        ),
    ]

    proj = project_task_hierarchy(events)
    assert proj.child_count == 3
    assert proj.segment_count == 0
    assert len(proj.root.children) == 1
    plan_node = proj.root.children[0]
    assert plan_node.node_id == "child-plan"
    assert plan_node.status == "finished"
    assert plan_node.is_active is False
    assert plan_node.evidence_tier == "verified"

    assert len(plan_node.children) == 1
    exec_node = plan_node.children[0]
    assert exec_node.node_id == "child-exec"
    assert exec_node.parent_id == "child-plan"
    assert exec_node.status == "running"
    assert exec_node.is_active is True

    assert len(exec_node.children) == 1
    critic_node = exec_node.children[0]
    assert critic_node.node_id == "child-critic"
    assert critic_node.parent_id == "child-exec"
    assert critic_node.status == "refused"
    assert critic_node.is_blocked is True
    assert critic_node.blocked_reason == "missing capability: fs.read"

    assert "child-exec" in proj.active_node_ids
    assert "child-critic" in proj.blocked_node_ids
    assert proj.role_summary == {"orchestrator": 1, "planner": 1, "executor": 1, "critic": 1}

    # Role targeting matches role, manifest_id, and harness_kind case-insensitively.
    assert [n.node_id for n in proj.nodes_by_role("EXECUTOR")] == ["child-exec"]
    assert [n.node_id for n in proj.nodes_by_role("planner-v1")] == ["child-plan"]
    assert [n.node_id for n in proj.nodes_by_role("claude-code")] == ["child-exec"]
    assert proj.nodes_by_role("nonexistent") == []

    tree = proj.format_tree()
    assert "[orchestrator]" in tree
    assert "[planner] child-plan" in tree
    assert "[executor] child-exec" in tree
    assert "[critic] child-critic — refused (blocked: missing capability: fs.read)" in tree


def test_parked_and_outcome_unknown_children_marked_blocked() -> None:
    cid = uuid.uuid4()
    events = [
        _ev(cid, EventType.TASK_REQUESTED, {"goal": "batch"}, seq=1),
        _ev(
            cid,
            EventType.SUBAGENT_CHILD_FAILED,
            {
                "child_task_id": "c-parked",
                "parent_task_id": str(cid),
                "manifest_id": "worker",
                "parked": True,
                "detail": "budget exhausted",
            },
            seq=2,
        ),
        _ev(
            cid,
            EventType.SUBAGENT_CHILD_OUTCOME_UNKNOWN,
            {
                "child_task_id": "c-unknown",
                "parent_task_id": str(cid),
                "manifest_id": "worker",
                "exit_state": "lost_heartbeat",
            },
            seq=3,
        ),
    ]
    proj = project_task_hierarchy(events)
    assert set(proj.blocked_node_ids) == {"c-parked", "c-unknown"}
    by_id = {n.node_id: n for n in proj.nodes}
    assert by_id["c-parked"].status == "parked"
    assert by_id["c-parked"].blocked_reason == "budget exhausted"
    assert by_id["c-unknown"].status == "outcome_unknown"
    assert by_id["c-unknown"].blocked_reason == "lost_heartbeat"


def test_thread_segments_and_harness_swaps() -> None:
    cid = uuid.uuid4()
    events = [
        _ev(cid, EventType.THREAD_CREATED, {"title": "migration"}, seq=1, agent_role="thread"),
        _ev(
            cid,
            EventType.THREAD_SEGMENT_STARTED,
            {"segment_id": "seg-1", "harness": "codex"},
            seq=2,
            agent_role="thread",
        ),
        _ev(
            cid,
            EventType.THREAD_SEGMENT_ENDED,
            {"segment_id": "seg-1", "harness": "codex", "reason": "completed", "exit_code": 0},
            seq=3,
            agent_role="thread",
        ),
        _ev(
            cid,
            EventType.THREAD_HARNESS_SWAPPED,
            {"from_harness": "codex", "to_harness": "claude-code", "after_segment": "seg-1"},
            seq=4,
            agent_role="thread",
        ),
        _ev(
            cid,
            EventType.THREAD_SEGMENT_STARTED,
            {"segment_id": "seg-2", "harness": "claude-code"},
            seq=5,
            agent_role="thread",
        ),
    ]
    proj = project_task_hierarchy(events)
    assert proj.root.node_kind == "root_thread"
    assert proj.root.role == "thread"
    assert proj.root.is_active is True
    assert proj.segment_count == 2
    assert proj.child_count == 0
    assert [c.node_id for c in proj.root.children] == ["seg-1", "seg-2"]
    assert proj.root.children[0].status == "completed"
    assert proj.root.children[0].detail == "exit_code=0"
    assert proj.root.children[1].status == "running"
    assert proj.root.children[1].is_active is True
    assert len(proj.handoffs) == 1
    assert proj.handoffs[0].kind == "harness_swapped"
    assert proj.handoffs[0].from_role == "codex"
    assert proj.handoffs[0].to_role == "claude-code"


def test_cycle_guard_attaches_cyclic_nodes_under_root() -> None:
    cid = uuid.uuid4()
    events = [
        _ev(cid, EventType.TASK_REQUESTED, {"goal": "cycle"}, seq=1),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            {"task_id": "a", "parent_task_id": "b", "expertise": "worker"},
            seq=2,
        ),
        _ev(
            cid,
            EventType.SUBAGENT_DISPATCH_ASSIGNED,
            {"task_id": "b", "parent_task_id": "a", "expertise": "worker"},
            seq=3,
        ),
    ]
    proj = project_task_hierarchy(events)
    assert len(proj.nodes) == 3
    assert {n.node_id for n in proj.nodes} == {str(cid), "a", "b"}
    assert proj.root.children[0].node_id == "a"
    assert proj.root.children[0].parent_id == str(cid)
    assert proj.root.children[0].children[0].node_id == "b"


def test_empty_stream_without_correlation_id_raises() -> None:
    with pytest.raises(ValueError, match="empty event stream"):
        project_task_hierarchy([])


async def test_project_task_hierarchy_from_sqlite_ledger(ledger: LedgerStore) -> None:
    missing = uuid.uuid4()
    assert await project_task_hierarchy_from_ledger(ledger, missing) is None

    cid = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "run pipeline"},
            agent_role="orchestrator",
        )
    )
    await ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.SUBAGENT_DISPATCH_ASSIGNED,
            payload={
                "task_id": "child-1",
                "manifest_id": "researcher",
                "expertise": "researcher",
            },
            agent_role="orchestrator",
        )
    )
    proj = await project_task_hierarchy_from_ledger(ledger, cid)
    assert proj is not None
    assert proj.child_count == 1
    assert [n.node_id for n in proj.nodes_by_role("researcher")] == ["child-1"]
