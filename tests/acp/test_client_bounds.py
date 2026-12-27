"""The ACP client's host-side buffers and task set are bounded (issue #278)."""

from __future__ import annotations

import asyncio

import pytest

from paa.acp.client import AcpClient


def test_a_line_longer_than_the_cap_with_no_newline_ends_the_session() -> None:
    client = object.__new__(AcpClient)
    client._buffer = bytearray(b"x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ConnectionError):
        client._pop_line()


async def test_an_agent_request_past_the_bound_is_refused_not_queued(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = object.__new__(AcpClient)
    client._pending = {}
    client._request_tasks = {object() for _ in range(32)}  # the bound the fix sets
    sent: list[dict] = []
    served: list[dict] = []

    async def record_send(message: dict) -> None:
        sent.append(message)

    async def record_serve(message: dict) -> None:
        served.append(message)

    monkeypatch.setattr(client, "_send", record_send)
    monkeypatch.setattr(client, "_serve_agent_request", record_serve)

    client._dispatch('{"jsonrpc": "2.0", "id": 99, "method": "fs/read_text_file", "params": {}}')
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    assert served == []
    assert [message["id"] for message in sent] == [99]
    assert "error" in sent[0]
