"""Regression tests for bounded in-memory session storage on ACPServer (#347)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import pytest

from paa.acp.protocol import RESOURCE_NOT_FOUND
from paa.acp.server import ACPServer


class _StubChat:
    async def create_session(self, *, scope: str, **kwargs: Any) -> uuid.UUID:
        return uuid.uuid4()


@pytest.mark.asyncio
async def test_acp_server_evicts_oldest_idle_sessions_at_cap(tmp_path: Path) -> None:
    server = ACPServer(chat=_StubChat(), max_sessions=2)  # type: ignore[arg-type]
    await server.handle_message(
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": 1}}
    )
    r1 = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "session/new", "params": {"cwd": str(tmp_path)}}
    )
    r2 = await server.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": str(tmp_path)}}
    )
    r3 = await server.handle_message(
        {"jsonrpc": "2.0", "id": 3, "method": "session/new", "params": {"cwd": str(tmp_path)}}
    )
    assert r1 is not None and r2 is not None and r3 is not None
    sid1 = r1["result"]["sessionId"]
    sid2 = r2["result"]["sessionId"]
    sid3 = r3["result"]["sessionId"]

    assert len(server._sessions) == 2
    assert sid1 not in server._sessions
    assert sid2 in server._sessions and sid3 in server._sessions

    # Evicted session returns -32002
    missing = await server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "fs/read_text_file",
            "params": {"sessionId": sid1, "path": "a.txt"},
        }
    )
    assert missing is not None
    assert missing["error"]["code"] == RESOURCE_NOT_FOUND


@pytest.mark.asyncio
async def test_acp_server_refuses_session_new_when_all_sessions_active(tmp_path: Path) -> None:
    server = ACPServer(chat=_StubChat(), max_sessions=1)  # type: ignore[arg-type]
    await server.handle_message(
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": 1}}
    )
    r1 = await server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "session/new", "params": {"cwd": str(tmp_path)}}
    )
    assert r1 is not None
    sid1 = r1["result"]["sessionId"]

    gate = asyncio.Event()

    async def _busy() -> None:
        await gate.wait()

    task = asyncio.create_task(_busy())
    server._sessions[sid1].prompt_task = task
    try:
        refused = await server.handle_message(
            {"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": str(tmp_path)}}
        )
        assert refused is not None
        assert refused["error"]["code"] == RESOURCE_NOT_FOUND
        assert "session limit reached" in refused["error"]["message"]
    finally:
        gate.set()
        await task
