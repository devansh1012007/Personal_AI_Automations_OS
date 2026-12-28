"""The ACP client's host-side buffers and task set are bounded (issue #278)."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
import structlog.testing

from paa.acp.client import AcpClient


def test_a_line_longer_than_the_cap_with_no_newline_ends_the_session() -> None:
    client = object.__new__(AcpClient)
    client._buffer = bytearray(b"x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ConnectionError):
        client._pop_line()


async def test_a_flood_past_the_bound_spawns_no_task_even_on_a_stalled_write_side(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The #278 failure reopened through the refusal path, closed.

    A refusal reply needs a send task in the very set the bound caps: under a
    flooded child that never reads its own stdin, every refusal parks on the
    write lock forever and the set grows without limit. Past the bound the
    honest behavior is a drop and a counted log line — nothing spawned, nothing
    queued, the read loop still flowing.
    """
    client = object.__new__(AcpClient)
    client._pending = {}
    client._refused_requests = 0
    client._request_tasks = {object() for _ in range(32)}  # the bound the fix sets
    served: list[dict] = []

    async def stalled_send(message: dict[str, Any]) -> None:
        # The child never reads its stdin: the write side never completes.
        await asyncio.Event().wait()

    async def record_serve(message: dict[str, Any]) -> None:
        served.append(message)

    monkeypatch.setattr(client, "_send", stalled_send)
    monkeypatch.setattr(client, "_serve_agent_request", record_serve)

    with structlog.testing.capture_logs() as logs:
        for request_id in range(100):  # a flood, not one request
            client._dispatch(
                json.dumps(
                    {"jsonrpc": "2.0", "id": request_id, "method": "fs/read_text_file"}
                )
            )

    assert served == []
    assert len(client._request_tasks) == 32  # unchanged: nothing parked, nothing queued
    backpressure = [
        entry for entry in logs if entry["event"] == "acp.client.refusal_backpressure"
    ]
    assert len(backpressure) == 100
    assert backpressure[-1]["dropped"] == 100
    assert backpressure[-1]["in_flight"] == 32


async def test_an_update_past_the_bound_is_dropped_not_queued() -> None:
    """The update-sink spawn carries the same bound the requests carry.

    A streamed update is lossy data; a slow sink behind a fast stream must not
    grow the task set (each task pinning its params payload) without limit.
    """
    client = object.__new__(AcpClient)
    client._pending = {}
    client._dropped_updates = 0
    client._request_tasks = {object() for _ in range(32)}  # the bound the fix sets
    received: list[dict[str, Any]] = []

    async def sink(params: dict[str, Any]) -> None:
        received.append(params)

    client._update_sinks = {"session-1": sink}

    with structlog.testing.capture_logs() as logs:
        client._dispatch(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "method": "session/update",
                    "params": {"sessionId": "session-1", "update": {}},
                }
            )
        )

    assert received == []
    assert len(client._request_tasks) == 32  # no sink task was spawned
    backpressure = [
        entry for entry in logs if entry["event"] == "acp.client.update_backpressure"
    ]
    assert len(backpressure) == 1
    assert backpressure[0]["dropped"] == 1
    assert backpressure[0]["in_flight"] == 32


async def test_an_update_below_the_bound_reaches_the_sink() -> None:
    """The bound drops updates only past it — below it the stream still flows."""
    client = object.__new__(AcpClient)
    client._pending = {}
    client._dropped_updates = 0
    client._request_tasks = set()
    received: list[dict[str, Any]] = []

    async def sink(params: dict[str, Any]) -> None:
        received.append(params)

    client._update_sinks = {"session-1": sink}

    client._dispatch(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {"sessionId": "session-1", "update": {}},
            }
        )
    )
    await asyncio.sleep(0)
    await asyncio.sleep(0)  # let the done-callback discard the finished task

    assert len(received) == 1
    assert received[0]["sessionId"] == "session-1"
    assert len(client._request_tasks) == 0  # served and discarded
