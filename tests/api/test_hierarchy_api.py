"""API tests for GET /tasks/{correlation_id}/hierarchy (#383)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.runtime import Runtime

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

pytest.importorskip("fastapi", reason="needs the api extra")


async def test_hierarchy_endpoint_returns_graph_and_role_filter(
    runtime: Runtime,
    client: TestClient,
) -> None:
    cid = uuid.uuid4()
    await runtime.ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "verify hierarchy api"},
            agent_role="orchestrator",
        )
    )
    await runtime.ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.SUBAGENT_DISPATCH_ASSIGNED,
            payload={
                "task_id": "child-planner",
                "manifest_id": "planner-v1",
                "expertise": "planner",
            },
            agent_role="orchestrator",
        )
    )
    await runtime.ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.SUBAGENT_CHILD_STARTED,
            payload={
                "invocation_id": "inv-1",
                "parent_task_id": str(cid),
                "child_task_id": "child-planner",
                "manifest_id": "planner-v1",
                "adapter_kind": "subprocess",
            },
            agent_role="orchestrator",
        )
    )
    await runtime.ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.THREAD_SEGMENT_STARTED,
            payload={"segment_id": "seg-1", "harness": "codex"},
            agent_role="thread",
        )
    )

    resp = client.get(f"/tasks/{cid}/hierarchy")
    assert resp.status_code == 200
    body = resp.json()
    assert body["correlation_id"] == str(cid)
    assert body["child_count"] == 1
    assert body["segment_count"] == 1
    assert body["role_filter"] is None
    assert body["matched_node_ids"] is None
    assert len(body["root"]["children"]) == 2
    assert len(body["handoffs"]) == 1
    assert body["handoffs"][0]["kind"] == "dispatch_assigned"

    filtered = client.get(f"/tasks/{cid}/hierarchy", params={"role": "planner"})
    assert filtered.status_code == 200
    fbody = filtered.json()
    assert fbody["role_filter"] == "planner"
    assert fbody["matched_node_ids"] == ["child-planner"]


def test_hierarchy_endpoint_400_and_404(client: TestClient) -> None:
    bad = client.get("/tasks/not-a-uuid/hierarchy")
    assert bad.status_code == 400

    missing = client.get(f"/tasks/{uuid.uuid4()}/hierarchy")
    assert missing.status_code == 404


def test_hierarchy_endpoint_requires_bearer_auth(runtime: Runtime) -> None:
    from fastapi.testclient import TestClient

    from paa.api import create_app

    app = create_app(runtime)
    with TestClient(app) as anon:
        resp = anon.get(f"/tasks/{uuid.uuid4()}/hierarchy")
        assert resp.status_code == 401
