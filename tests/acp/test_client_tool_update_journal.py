"""Regression tests for bounded journalling of ACP tool_call updates (#417)."""

from __future__ import annotations

import asyncio
import json
from typing import Any, cast

from paa.acp.client import (
    _MAX_AGENT_REQUESTS,
    _MAX_UPDATE_FIELD_CHARS,
    _MAX_UPDATE_TITLE_CHARS,
    AcpClient,
    _summarize_tool_update,
)
from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent


class _RecordingLedger:
    """Minimal async ledger sink capturing appended LedgerEvent rows."""

    def __init__(self, *, error: Exception | None = None) -> None:
        self.events: list[LedgerEvent] = []
        self._error = error

    async def append(self, event: LedgerEvent) -> LedgerEvent:
        if self._error is not None:
            raise self._error
        self.events.append(event)
        return event


def _make_client(ledger: _RecordingLedger) -> AcpClient:
    return AcpClient(
        ("true",),
        policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
        ledger=cast(Any, ledger),
    )


def _update_frame(session_id: str, update: dict[str, Any]) -> str:
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": session_id, "update": update},
        }
    )


async def _drain_tasks(client: AcpClient) -> None:
    if client._request_tasks:
        await asyncio.gather(*list(client._request_tasks))
    await asyncio.sleep(0)


async def test_tool_call_and_tool_call_update_journalled_as_observed_events() -> None:
    ledger = _RecordingLedger()
    client = _make_client(ledger)
    long_title = "Reading file " + ("A" * 300)
    secret_input = "RAW_INPUT_SECRET_SENTINEL"
    secret_output = "RAW_OUTPUT_SECRET_SENTINEL"
    secret_content = "CONTENT_BODY_SECRET_SENTINEL"

    # Dispatch WITHOUT any on_update sink: journalling must still run.
    client._dispatch(
        _update_frame(
            "sess-1",
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tc-1",
                "name": "read_file",
                "title": long_title,
                "status": "in_progress",
                "rawInput": {"secret": secret_input},
                "rawOutput": {"secret": secret_output},
                "content": [{"type": "text", "text": secret_content}],
            },
        )
    )
    client._dispatch(
        _update_frame(
            "sess-1",
            {
                "sessionUpdate": "tool_call_update",
                "toolCallId": "tc-1",
                "name": "read_file",
                "title": "Failed reading file",
                "status": "failed",
                "rawOutput": {"secret": secret_output},
            },
        )
    )
    await _drain_tasks(client)

    assert len(ledger.events) == 2
    assert all(e.event_type is EventType.ACP_TOOL_CALL_OBSERVED for e in ledger.events)

    first = ledger.events[0].payload
    second = ledger.events[1].payload
    assert first["v"] == 1
    assert first["session_id"] == "sess-1"
    assert first["session_update"] == "tool_call"
    assert first["tool_call_id"] == "tc-1"
    assert first["tool"] == "read_file"
    assert first["status"] == "in_progress"
    assert first["frame_count"] == 1
    assert len(str(first["title"])) == _MAX_UPDATE_TITLE_CHARS
    assert str(first["title"]).endswith("…")
    assert isinstance(first["summary_sha256"], str) and len(first["summary_sha256"]) == 64

    assert second["session_update"] == "tool_call_update"
    assert second["status"] == "failed"
    assert second["frame_count"] == 2
    assert second["title"] == "Failed reading file"

    # Raw payloads / transcripts must never reach the ledger.
    serialized = json.dumps([e.payload for e in ledger.events])
    assert secret_input not in serialized
    assert secret_output not in serialized
    assert secret_content not in serialized
    assert "A" * 200 not in serialized


async def test_secret_tokens_in_title_and_tool_are_redacted() -> None:
    ledger = _RecordingLedger()
    client = _make_client(ledger)
    leaked_token = "sk-proj-" + "1234567890abcdef" * 2
    client._dispatch(
        _update_frame(
            "sess-sec",
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tc-sec",
                "name": f"curl {leaked_token}",
                "title": f"Calling API with {leaked_token}",
                "status": "pending",
            },
        )
    )
    await _drain_tasks(client)

    assert len(ledger.events) == 1
    serialized = json.dumps(ledger.events[0].payload)
    assert leaked_token not in serialized


async def test_raising_ledger_append_is_swallowed_and_sink_still_runs() -> None:
    ledger = _RecordingLedger(error=RuntimeError("ledger unavailable"))
    client = _make_client(ledger)
    received: list[dict[str, Any]] = []

    async def sink(params: dict[str, Any]) -> None:
        received.append(params)

    client._update_sinks["sess-err"] = sink
    client._dispatch(
        _update_frame(
            "sess-err",
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tc-err",
                "name": "bash",
                "title": "Running test",
                "status": "in_progress",
            },
        )
    )
    await _drain_tasks(client)

    assert len(received) == 1
    assert received[0]["sessionId"] == "sess-err"
    assert ledger.events == []


async def test_non_tool_updates_are_not_journalled() -> None:
    ledger = _RecordingLedger()
    client = _make_client(ledger)
    received: list[dict[str, Any]] = []

    async def sink(params: dict[str, Any]) -> None:
        received.append(params)

    client._update_sinks["sess-2"] = sink
    for update in (
        {"sessionUpdate": "agent_message_chunk", "content": {"text": "hello world"}},
        {"sessionUpdate": "plan", "entries": [{"content": "step 1"}]},
        {"sessionUpdate": "thought", "content": {"text": "thinking"}},
    ):
        client._dispatch(_update_frame("sess-2", update))
    await _drain_tasks(client)

    assert len(received) == 3
    assert ledger.events == []
    assert client._tool_update_frames == 0


def test_summarize_tool_update_truncates_title_and_excludes_raw_fields() -> None:
    summary = _summarize_tool_update(
        {
            "sessionId": "s",
            "update": {
                "sessionUpdate": "tool_call",
                "toolCallId": "id-" + "x" * 200,
                "name": "bash",
                "title": "t" * 300,
                "status": "pending",
                "rawInput": {"cmd": "secret"},
            },
        },
        frame_count=7,
    )
    assert summary is not None
    assert set(summary) == {
        "session_update",
        "tool_call_id",
        "tool",
        "title",
        "status",
        "frame_count",
    }
    assert summary["frame_count"] == 7
    assert len(summary["title"]) == _MAX_UPDATE_TITLE_CHARS
    assert summary["title"].endswith("…")
    assert len(summary["tool_call_id"]) == _MAX_UPDATE_FIELD_CHARS


async def test_tool_update_past_backpressure_bound_is_dropped() -> None:
    ledger = _RecordingLedger()
    client = _make_client(ledger)
    client._request_tasks = {cast(Any, object()) for _ in range(_MAX_AGENT_REQUESTS)}

    client._dispatch(
        _update_frame(
            "sess-3",
            {
                "sessionUpdate": "tool_call",
                "toolCallId": "tc-flood",
                "name": "bash",
                "status": "pending",
            },
        )
    )
    await asyncio.sleep(0)

    assert ledger.events == []
    assert client._dropped_updates == 1
    assert client._tool_update_frames == 0
