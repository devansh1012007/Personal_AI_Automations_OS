"""Tests for centralized ledger-backed task inbox and question router (#382)."""

from __future__ import annotations

import uuid

import pytest

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.inbox import (
    list_inbox_items,
    project_inbox_item,
    record_agent_switch,
    route_operator_message,
)
from paa.ledger.store import LedgerStore


async def test_inbox_projection_list_route_and_agent_switch(ledger: LedgerStore) -> None:
    cid_active = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_active,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "migrate auth service"},
            agent_role="orchestrator",
        )
    )
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_active,
            event_type=EventType.PLAN_COMPILED,
            payload={
                "execution_steps": [
                    {"index": 0, "action": "add jwt middleware"},
                    {"index": 1, "action": "write auth tests"},
                ]
            },
            agent_role="planner",
        )
    )

    cid_blocked = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_blocked,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "deploy release"},
            agent_role="orchestrator",
        )
    )
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_blocked,
            event_type=EventType.AWAITING_HUMAN_ATTESTATION,
            payload={"reason": "approve production deploy"},
            agent_role="orchestrator",
        )
    )

    cid_done = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_done,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "old completed task"},
            agent_role="orchestrator",
        )
    )
    await ledger.append(
        LedgerEvent(
            correlation_id=cid_done,
            event_type=EventType.MUTATION_COMMITTED,
            payload={},
            agent_role="orchestrator",
        )
    )

    # Active-only inbox excludes terminal tasks and orders blocked/awaiting first.
    items = await list_inbox_items(ledger, include_terminal=False)
    assert [it.correlation_id for it in items] == [str(cid_blocked), str(cid_active)]
    assert items[0].active_role == "human"
    assert items[0].open_questions == ("approve production deploy",)
    assert items[1].todos == ("add jwt middleware", "write auth tests")
    assert items[1].next_action == "add jwt middleware"

    # Including terminal tasks surfaces completed item too.
    all_items = await list_inbox_items(ledger, include_terminal=True)
    assert len(all_items) == 3

    # Routing decisions
    r_plan = route_operator_message(items[1], "break down the next steps into a roadmap")
    assert r_plan.target_role == "planner"
    assert r_plan.intent == "plan"

    r_review = route_operator_message(items[1], "please review and verify the tests")
    assert r_review.target_role == "reviewer"
    assert r_review.intent == "review"

    r_exec = route_operator_message(items[1], "implement the jwt middleware now")
    assert r_exec.target_role == "executor"
    assert r_exec.intent == "execute"

    r_gate = route_operator_message(items[0], "approve this gate")
    assert r_gate.target_role == "human"
    assert r_gate.intent == "human_gate"

    r_explicit = route_operator_message(items[1], "check this?", requested_role="coder")
    assert r_explicit.target_role == "coder"
    assert r_explicit.intent == "question"

    with pytest.raises(ValueError, match="unknown role"):
        route_operator_message(items[1], "hello", requested_role="wizard")

    # Agent switch persists on ledger and updates active_role
    await record_agent_switch(
        ledger,
        cid_active,
        from_role="orchestrator",
        to_role="coder",
        reason="handoff to coder for implementation",
    )
    refreshed = project_inbox_item(
        await ledger.read_correlation(cid_active), correlation_id=cid_active
    )
    assert refreshed.active_role == "coder"
    assert refreshed.owner_role == "coder"
    assert route_operator_message(refreshed, "fix the bug").target_role == "coder"
