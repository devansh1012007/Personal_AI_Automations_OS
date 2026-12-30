"""AcpClient reply routing must survive hostile agent frames (issue #277)."""

from __future__ import annotations

import asyncio

import structlog.testing

from paa.acp.client import AcpClient


def _routing_client() -> AcpClient:
    """A bare client whose pending table is the test's to fill — no session, no I/O."""
    client = object.__new__(AcpClient)
    client._pending = {}
    return client


async def test_reply_routing_survives_unhashable_ids_and_hostile_numbers() -> None:
    """A malformed reply must not end the read loop (issue #277).

    An unhashable reply id raised ``TypeError`` at the pending-table pop, and
    an oversized integer or deep nesting escaped ``json.loads``. Either one
    ended the read loop and failed every in-flight call; each is logged and
    dropped, and the in-flight call still resolves on its own reply.
    """
    client = _routing_client()
    pending = asyncio.get_running_loop().create_future()
    client._pending = {7: pending}
    with structlog.testing.capture_logs() as logs:
        for frame in (
            '{"id": [1], "result": {}}',
            '{"id": {"nested": true}, "result": {}}',
            "[" * 70_000,
            "1" * 5_000,
        ):
            client._dispatch(frame)
    assert not pending.done()
    assert [entry["event"] for entry in logs] == [
        "acp.client.malformed_reply_id",
        "acp.client.malformed_reply_id",
        "acp.client.malformed_json",
        "acp.client.malformed_json",
    ]
    client._dispatch('{"id": 7, "result": {"ok": true}}')
    assert pending.result()["result"] == {"ok": True}


async def test_bool_and_float_reply_ids_do_not_alias_the_integer_ids() -> None:
    """``True`` and ``1.0`` hash to the same key as ``1`` (issue #277).

    ``isinstance(True, int)`` is true, which is why the int-only gate refuses
    ``bool`` by name; a string id is malformed the same way. Before the gate a
    reply carrying one of them resolved pending call ``1`` — another call's
    answer. Each is logged and dropped, and the real reply for ``1`` still lands.
    """
    client = _routing_client()
    loop = asyncio.get_running_loop()
    first, seventh = loop.create_future(), loop.create_future()
    client._pending = {1: first, 7: seventh}
    with structlog.testing.capture_logs() as logs:
        for frame in (
            '{"id": true, "result": {"who": 1}}',
            '{"id": 1.0, "result": {"who": 1}}',
            '{"id": "1", "result": {"who": 1}}',
        ):
            client._dispatch(frame)
    assert not first.done() and not seventh.done()
    assert [entry["event"] for entry in logs] == ["acp.client.malformed_reply_id"] * 3
    client._dispatch('{"id": 1, "result": {"ok": true}}')
    assert first.result()["result"] == {"ok": True}
    assert not seventh.done()
