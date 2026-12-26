"""AcpClient reply routing must survive hostile agent frames (issue #277)."""

from __future__ import annotations

import asyncio

from paa.acp.client import AcpClient


def test_reply_routing_survives_unhashable_ids_and_hostile_numbers() -> None:
    client = object.__new__(AcpClient)
    loop = asyncio.new_event_loop()
    try:
        pending = loop.create_future()
        client._pending = {7: pending}
        for frame in (
            '{"id": [1], "result": {}}',
            '{"id": {"nested": true}, "result": {}}',
            "[" * 70_000,
            "1" * 5_000,
        ):
            client._dispatch(frame)
        assert not pending.done()
        client._dispatch('{"id": 7, "result": {"ok": true}}')
        assert pending.result()["result"] == {"ok": True}
    finally:
        loop.close()
