"""API tests for /inbox, /inbox/{id}/route, and /inbox/{id}/switch (#382)."""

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


async def test_inbox_list_route_and_switch_endpoints(
    runtime: Runtime,
    client: TestClient,
) -> None:
    cid = uuid.uuid4()
    await runtime.ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "ship inbox router"},
            agent_role="orchestrator",
        )
    )

    resp = client.get("/inbox")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["correlation_id"] == str(cid)
    assert body["items"][0]["active_role"] == "orchestrator"

    routed = client.post(
        f"/inbox/{cid}/route",
        json={"message": "please verify and review the PR"},
    )
    assert routed.status_code == 200
    assert routed.json()["decision"]["target_role"] == "reviewer"

    switched = client.post(
        f"/inbox/{cid}/switch",
        json={"to_role": "planner", "reason": "re-scope tasks"},
    )
    assert switched.status_code == 200
    assert switched.json()["active_role"] == "planner"

    bad_role = client.post(f"/inbox/{cid}/switch", json={"to_role": "invalid_role"})
    assert bad_role.status_code == 422


def test_inbox_endpoints_400_404_and_401(runtime: Runtime, client: TestClient) -> None:
    assert client.post("/inbox/not-a-uuid/route", json={"message": "hi"}).status_code == 400
    assert client.post(f"/inbox/{uuid.uuid4()}/route", json={"message": "hi"}).status_code == 404
    miss = client.post(f"/inbox/{uuid.uuid4()}/switch", json={"to_role": "coder"})
    assert miss.status_code == 404

    from fastapi.testclient import TestClient

    from paa.api import create_app

    app = create_app(runtime)
    with TestClient(app) as anon:
        assert anon.get("/inbox").status_code == 401
