"""Tests for TASK_REQUESTED goal extraction fallback in paa.ledger.inbox."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.inbox import project_inbox_item


def _task_requested_event(payload: dict[str, Any]) -> LedgerEvent:
    return LedgerEvent(
        correlation_id=uuid.uuid4(),
        event_type=EventType.TASK_REQUESTED,
        payload=payload,
        agent_role="orchestrator",
    )


@pytest.mark.parametrize(
    ("payload", "expected_goal"),
    [
        ({"goal": "top-level goal"}, "top-level goal"),
        ({"request": {"goal": "nested submit goal"}}, "nested submit goal"),
        (
            {"goal": "preferred top-level", "request": {"goal": "nested ignored"}},
            "preferred top-level",
        ),
        (
            {"goal": "   ", "request": {"goal": "fallback after blank top-level"}},
            "fallback after blank top-level",
        ),
        ({"request": "not a dict"}, "(untitled task)"),
        ({"request": ["not", "a", "dict"]}, "(untitled task)"),
        ({"request": None}, "(untitled task)"),
        ({"request": {"goal": "   "}}, "(untitled task)"),
        ({}, "(untitled task)"),
    ],
)
def test_project_inbox_item_goal_extraction(
    payload: dict[str, Any], expected_goal: str
) -> None:
    item = project_inbox_item([_task_requested_event(payload)])
    assert item.goal == expected_goal
