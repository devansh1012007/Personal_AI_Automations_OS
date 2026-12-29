"""The server's request router in-process: envelopes, handshake, sessions.

The ``mcp_server`` suite's shape applied to the ACP front — every request
gets the honest JSON-RPC answer (a code, a message, no crash), the
handshake pins the protocol version, and a session is a chat session with
the ACP session id as its ledger lineage, so the wire and the journal
cannot disagree about what happened.

The parse family and the notification arm are pinned here too (#275): a
line ``json.loads`` refuses — malformed JSON, an integer over CPython's
conversion limit (``ValueError``), nesting past the scanner's recursion
guard (``RecursionError``) — answers ``-32700`` without ending the
session, and a fault *while handling* a notification is logged and
answered with the silence a notification is owed.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from paa.acp import protocol as wire
from paa.acp.server import ACPServer
from paa.chat.loop import ChatReply
from paa.coder.fs_read_tools import MAX_READ_BYTES
from paa.core.types import EventType
from paa.ledger.store import LedgerStore

LONG_TEXT = "stream me across several twelve-character chunks, please. " * 3


class _MemSink:
    """The in-memory :class:`wire.FrameSink` the serve loop writes into."""

    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    def write(self, data: bytes) -> None:
        self.frames.append(json.loads(data.decode("utf-8")))

    async def drain(self) -> None:
        return None


class _GatedSink:
    """A frame sink shaped like the real ``_StdoutSink`` — ``write`` buffers,
    ``drain`` flushes — with a gate across the flush: a committed reply can
    be parked between its write and its bytes on the wire, which is the
    exact window a racing cancel strikes."""

    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []
        self._buffer: list[bytes] = []
        self.gate_open = asyncio.Event()
        self.gate_open.set()
        #: A drain is waiting on a closed gate right now — the stable state
        #: a cancel under test is delivered against.
        self.parked = False

    def write(self, data: bytes) -> None:
        self._buffer.append(data)  # the real sink buffers here too

    async def drain(self) -> None:
        if not self.gate_open.is_set():
            self.parked = True
            try:
                await self.gate_open.wait()
            finally:
                self.parked = False
        while self._buffer:
            self.frames.append(json.loads(self._buffer.pop(0).decode("utf-8")))

    def close_gate(self) -> None:
        self.gate_open.clear()

    def open_gate(self) -> None:
        self.gate_open.set()


class _Held:
    """A chat model that announces when it began (``entered``), streams one
    delta when ``stream_first`` is set, and only turns when ``release``d —
    so a test can park a turn in a known state and deliver a cancel exactly
    there."""

    def __init__(self, *, stream_first: bool = False) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self._stream_first = stream_first

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        self.entered.set()
        if self._stream_first and on_delta is not None:
            await on_delta("one streamed delta, on the wire while the gate is open")
        await self.release.wait()
        return ChatReply(text="done", tokens_used=1)


async def _pump_until(
    predicate: Callable[[], bool], *, timeout_seconds: float = 5.0
) -> None:
    """Spin the loop until ``predicate`` holds, within a time budget.

    A pure ``sleep(0)`` spin cannot drive the turn pipeline — it crosses an
    aiosqlite worker thread, whose completions re-enter the loop only as
    scheduled callbacks — so the wait steps real time, and the budget turns
    a wedged interleaving into a named failure instead of a hung suite. The
    interleavings under test stay deterministic: every cancel below is
    delivered while the predicate's state (a reply parked in the gated
    drain) is stable.
    """
    deadline = time.monotonic() + timeout_seconds
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError("the waited-for state never arrived within 5s")
        await asyncio.sleep(0.01)


async def _run_serve(server: Any, frames: bytes) -> list[dict[str, Any]]:
    """Feed ``frames`` through one ``serve()`` run; return the decoded replies."""
    reader = asyncio.StreamReader()
    reader.feed_data(frames)
    reader.feed_eof()
    sink = _MemSink()
    await server.serve(reader, sink)
    return sink.frames


class TestHandshake:
    async def test_initialize_pins_the_major_version(self, acp) -> None:
        h = acp()
        result = await h.initialize()
        assert result["protocolVersion"] == wire.PROTOCOL_VERSION
        assert result["agentCapabilities"] == {
            "loadSession": False,
            "_meta": {"mode": "chat-only", "workspaceTools": False},
        }
        assert result["agentInfo"]["name"] == wire.AGENT_NAME
        assert result["agentInfo"]["version"] == wire.AGENT_VERSION
        assert result["authMethods"] == []

    def test_serve_help_documents_chat_only_no_workspace_tools(self) -> None:
        from typer.testing import CliRunner

        from paa.cli.acp import app

        result = CliRunner().invoke(app, ["serve", "--help"])
        assert result.exit_code == 0
        output = " ".join(result.output.lower().split())
        assert "chat-only" in output
        assert "no workspace tools" in output

    async def test_a_different_client_version_still_gets_our_pinned_one(self, acp) -> None:
        """ACP's negotiation contract: the reply carries OUR version; the
        client decides what to do about the mismatch."""
        h = acp()
        result = await h.initialize(protocolVersion=99)
        assert result["protocolVersion"] == wire.PROTOCOL_VERSION

    async def test_no_version_is_malformed_params(self, acp) -> None:
        h = acp()
        response = await h.call("initialize", {"clientInfo": {}})
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_a_non_integer_version_is_malformed_params(self, acp) -> None:
        h = acp()
        response = await h.call("initialize", {"protocolVersion": "1"})
        assert response["error"]["code"] == wire.INVALID_PARAMS


class TestPromptCancellation:
    async def test_a_cancel_that_wins_the_race_to_the_first_step_answers(
        self, acp
    ) -> None:
        """A cancel before the prompt task's first step still gets an answer.

        The prompt turn runs as its own task so the read loop stays free
        for ``session/cancel`` — but a cancel processed before that task
        has taken its first step cancels a coroutine that never began,
        whose ``except CancelledError`` acknowledgement can therefore
        never run. The request still owes the client the ACP
        acknowledgement: the wire gets the ``cancelled`` stop reason, not
        silence forever. Both frames are pre-fed so the read loop
        processes them back-to-back, without ever yielding to the task —
        the deterministic shape of the race.
        """
        h = acp()
        await h.initialize()
        session_id = await h.new_session()

        prompt = {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "session/prompt",
            "params": {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "hi"}],
            },
        }
        cancel = {
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        }
        reader = asyncio.StreamReader()
        reader.feed_data(wire.encode_frame(prompt))
        reader.feed_data(wire.encode_frame(cancel))
        reader.feed_eof()

        sink = _MemSink()
        await h.server.serve(reader, sink)

        replies = [f for f in sink.frames if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"the prompt request was never answered: {sink.frames}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_CANCELLED

    async def test_two_cancels_before_the_first_step_answer_exactly_once(
        self, acp
    ) -> None:
        """Two cancels fed back-to-back before the prompt task's first step
        answer exactly once.

        The first cancel owes the wire the acknowledgement (the task never
        began, so its handler can never write it); the second must be
        answered by silence, not by a second reply — the ``prompt_replied``
        guard, pinned by feeding the cancel twice.
        """
        h = acp()
        await h.initialize()
        session_id = await h.new_session()

        prompt = {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "session/prompt",
            "params": {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "hi"}],
            },
        }
        cancel = {
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        }
        reader = asyncio.StreamReader()
        reader.feed_data(wire.encode_frame(prompt))
        reader.feed_data(wire.encode_frame(cancel))
        reader.feed_data(wire.encode_frame(cancel))
        reader.feed_eof()

        sink = _MemSink()
        await h.server.serve(reader, sink)

        replies = [f for f in sink.frames if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"expected exactly one answer, got: {replies}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_CANCELLED

    async def test_a_cancel_racing_the_final_answer_write_still_answers(
        self, acp
    ) -> None:
        """A cancel delivered while the turn's ``end_turn`` answer is in
        flight must not eat the reply.

        The turn completes; its final answer is committed (``prompt_replied``
        is set) and parked in the gated drain — written to the real sink's
        buffer but not yet flushed to the wire, the exact window a racing
        cancel strikes. A cancellation raised inside the drain used to kill
        the turn task with the reply buffered but unflushed: the request was
        answered never. The reply lands first; the cancellation is honoured
        after.
        """
        model = _Held()
        h = acp(model=model)
        await h.initialize()
        session_id = await h.new_session()

        prompt = {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "session/prompt",
            "params": {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "hi"}],
            },
        }
        cancel = {
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        }
        reader = asyncio.StreamReader()
        reader.feed_data(wire.encode_frame(prompt))
        sink = _GatedSink()
        sink.close_gate()  # the final answer is the only frame; park it in the drain
        serve_task = asyncio.create_task(h.server.serve(reader, sink))

        await _pump_until(model.entered.is_set)
        model.release.set()  # the turn completes; its answer parks in the drain
        await _pump_until(lambda: sink.parked)

        session = h.server._sessions[session_id]
        assert session.prompt_task is not None
        reader.feed_data(wire.encode_frame(cancel))  # delivered mid-write
        await _pump_until(lambda: session.prompt_task.cancelling() >= 1)
        sink.open_gate()  # the write completes; the cancellation is honoured after
        await _pump_until(session.prompt_task.done)

        reader.feed_eof()
        await serve_task

        replies = [f for f in sink.frames if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"expected exactly one answer, got: {replies}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_END_TURN

    async def test_a_second_cancel_racing_the_ack_write_still_answers_once(
        self, acp
    ) -> None:
        """The ack write itself is the race window.

        The first cancel lands mid-stream: the turn's ``except
        CancelledError`` owes the wire the ``cancelled`` acknowledgement.
        That ack parks in the gated drain; a second cancel delivered inside
        that write used to destroy the answer the first cancel was owed.
        Exactly one ``cancelled`` answer still reaches the wire.
        """
        model = _Held(stream_first=True)
        h = acp(model=model)
        await h.initialize()
        session_id = await h.new_session()

        prompt = {
            "jsonrpc": "2.0",
            "id": 42,
            "method": "session/prompt",
            "params": {
                "sessionId": session_id,
                "prompt": [{"type": "text", "text": "hi"}],
            },
        }
        cancel = {
            "jsonrpc": "2.0",
            "method": "session/cancel",
            "params": {"sessionId": session_id},
        }
        reader = asyncio.StreamReader()
        reader.feed_data(wire.encode_frame(prompt))
        sink = _GatedSink()  # the gate starts open: the streamed delta must land
        serve_task = asyncio.create_task(h.server.serve(reader, sink))

        await _pump_until(model.entered.is_set)
        await _pump_until(
            lambda: any(f.get("method") == wire.NOTIFY_SESSION_UPDATE for f in sink.frames)
        )
        sink.close_gate()  # park the ack the turn is about to owe

        session = h.server._sessions[session_id]
        assert session.prompt_task is not None
        reader.feed_data(wire.encode_frame(cancel))  # the first cancel: mid-stream
        await _pump_until(lambda: sink.parked)  # the ack, committed and parked

        reader.feed_data(wire.encode_frame(cancel))  # the second cancel: inside the write
        await _pump_until(lambda: session.prompt_task.cancelling() >= 2)
        sink.open_gate()
        await _pump_until(session.prompt_task.done)

        reader.feed_eof()
        await serve_task

        replies = [f for f in sink.frames if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"expected exactly one answer, got: {replies}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_CANCELLED


class TestEnvelopes:
    async def test_a_request_before_the_handshake_is_an_invalid_request(self, acp) -> None:
        h = acp()
        response = await h.call("session/new", {"cwd": str(h.workspace)})
        assert response["error"]["code"] == wire.INVALID_REQUEST

    async def test_an_unknown_method_is_method_not_found(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call("session/load", {"sessionId": "x"})
        assert response["error"]["code"] == wire.METHOD_NOT_FOUND

    async def test_invalid_json_is_a_parse_error(self, acp) -> None:
        h = acp()
        response = await h.server.handle_payload("{not json")
        assert response is not None
        assert response["error"]["code"] == wire.PARSE_ERROR

    async def test_an_oversized_integer_is_a_parse_error(self, acp) -> None:
        """A ~5000-digit integer makes ``json.loads`` raise plain ``ValueError``
        (CPython's int string-conversion limit), not ``JSONDecodeError`` — the
        parse guard must catch the whole family and answer ``-32700``, never
        let the exception end the serve loop (#275)."""
        h = acp()
        response = await h.server.handle_payload("1" * 5000)
        assert response is not None
        assert response["error"]["code"] == wire.PARSE_ERROR

    async def test_deep_nesting_is_a_parse_error(self, acp) -> None:
        """``"[" * 70000`` makes ``json.loads`` raise ``RecursionError`` — the
        third parse failure, same ``-32700``, same loop survival (#275)."""
        h = acp()
        response = await h.server.handle_payload("[" * 70000)
        assert response is not None
        assert response["error"]["code"] == wire.PARSE_ERROR

    async def test_a_non_object_frame_is_an_invalid_request(self, acp) -> None:
        h = acp()
        response = await h.server.handle_message([1, 2, 3])
        assert response is not None
        assert response["error"]["code"] == wire.INVALID_REQUEST

    async def test_a_frame_with_no_method_is_an_invalid_request(self, acp) -> None:
        h = acp()
        response = await h.server.handle_message({"jsonrpc": "2.0", "id": 1})
        assert response is not None
        assert response["error"]["code"] == wire.INVALID_REQUEST

    async def test_non_object_params_on_a_request_is_invalid_params(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.server.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "session/new", "params": [1]}
        )
        assert response is not None
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_an_unknown_notification_is_silence(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.server.handle_message(
            {"jsonrpc": "2.0", "method": "workspace/didChangeConfiguration"}
        )
        assert response is None

    async def test_a_malformed_notification_is_silence_not_a_crash(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.server.handle_message(
            {"jsonrpc": "2.0", "method": "session/cancel", "params": [1]}
        )
        assert response is None

    async def test_an_oversized_integer_line_does_not_end_the_session(self, acp) -> None:
        """A 5000-digit line is well under the 64 KiB line cap, so it reaches
        the parser — where CPython's int string-conversion limit raises
        ``ValueError`` past the old ``JSONDecodeError``-only guard and used to
        end the session. The reply must be ``-32700`` with a null id, and the
        request after it must still be served (#275)."""
        h = acp()
        frames = await _run_serve(
            h.server,
            ("1" * 5000).encode() + b"\n"
            + wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": 1, "clientInfo": {}},
                }
            ),
        )
        assert [f.get("id") for f in frames] == [None, 1]
        assert frames[0]["error"]["code"] == wire.PARSE_ERROR
        assert "error" not in frames[1]

    async def test_a_deeply_nested_line_under_the_cap_does_not_end_the_session(
        self, acp
    ) -> None:
        """Nesting deep enough to trip the C scanner's recursion guard, on a
        line still under the reader's 64 KiB limit: ``RecursionError`` reaches
        ``handle_payload``, answers ``-32700``, and the loop serves the next
        request. (The issue's ``"[" * 70000`` alone is over the line cap and
        would be dropped by the framing layer before the parser; 60000
        brackets stay under it while still tripping the guard.)"""
        h = acp()
        frames = await _run_serve(
            h.server,
            b"[" * 60000 + b"\n"
            + wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": 1, "clientInfo": {}},
                }
            ),
        )
        assert [f.get("id") for f in frames] == [None, 1]
        assert frames[0]["error"]["code"] == wire.PARSE_ERROR
        assert "error" not in frames[1]

    async def test_a_notification_shaped_malformed_line_does_not_end_the_session(
        self, acp
    ) -> None:
        """A notification-shaped line whose body CPython cannot decode — here
        a session/cancel carrying a 5000-digit sessionId — never reaches the
        notification arm: it is a parse failure like any other, answered
        ``-32700``, and the session lives on to serve the next request (#275)."""
        h = acp()
        await h.initialize()
        hostile = (
            '{"jsonrpc":"2.0","method":"session/cancel","params":{"sessionId":'
            + "1" * 5000
            + "}}"
        ).encode() + b"\n"
        frames = await _run_serve(
            h.server,
            hostile
            + wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session/new",
                    "params": {"cwd": str(h.workspace)},
                }
            ),
        )
        assert [f.get("id") for f in frames] == [None, 2]
        assert frames[0]["error"]["code"] == wire.PARSE_ERROR
        assert "error" not in frames[1]

    async def test_a_fault_in_notification_handling_does_not_end_the_session(
        self, acp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The notification arm used to run outside any try block: a fault
        while handling a notification escaped ``serve()`` and ended the
        session. It now owes the wire the same totality the request arm does —
        diagnosed on stderr, answered with the silence a notification is
        owed (JSON-RPC forbids replying to one) — and the request after it is
        served (#275)."""
        h = acp()
        await h.initialize()

        async def exploding(method: str, params: dict[str, Any]) -> None:
            raise RuntimeError("boom")

        monkeypatch.setattr(h.server, "_handle_notification", exploding)
        frames = await _run_serve(
            h.server,
            wire.encode_frame({"jsonrpc": "2.0", "method": "session/cancel", "params": {}})
            + wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session/new",
                    "params": {"cwd": str(h.workspace)},
                }
            ),
        )
        # The faulted notification was answered by silence; the request after
        # it was served normally — the session lived through both.
        assert [f.get("id") for f in frames] == [2]
        assert "error" not in frames[0]

    async def test_the_router_survives_garbage_and_keeps_serving(self, acp) -> None:
        """Totality over input: junk frames answer errors, and the very
        next request still works — no read loop dies on a bad message."""
        h = acp()
        for junk in ("null", '"a string"', "42", "{bad", "[]"):
            response = await h.server.handle_payload(junk)
            assert response is not None
            assert "error" in response
        result = await h.initialize()
        assert result["protocolVersion"] == wire.PROTOCOL_VERSION


class TestSessions:
    async def test_session_new_binds_the_chat_lineage_to_the_acp_id(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        assert uuid.UUID(session_id)  # the ACP id IS the chat session id
        events = await h.events(uuid.UUID(session_id))
        started = [e for e in events if e.event_type is EventType.CHAT_SESSION_STARTED]
        assert started, "no CHAT_SESSION_STARTED row for the wire session"
        assert started[0].payload["scope"] == "acp"

    async def test_session_new_without_a_cwd_is_invalid_params(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call("session/new", {})
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_session_new_with_a_missing_cwd_is_invalid_params(self, acp, tmp_path) -> None:
        h = acp()
        await h.initialize()
        response = await h.call("session/new", {"cwd": str(tmp_path / "not-there")})
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_session_new_with_a_file_cwd_is_invalid_params(self, acp, tmp_path) -> None:
        h = acp()
        target = tmp_path / "a-file"
        target.write_text("not a directory")
        await h.initialize()
        response = await h.call("session/new", {"cwd": str(target)})
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_malformed_mcp_servers_are_refused_for_shape(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call(
            "session/new", {"cwd": str(h.workspace), "mcpServers": [{"name": "x"}]}
        )
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_well_shaped_mcp_servers_are_accepted_and_ignored(self, acp) -> None:
        """v1 connects none of them, but mis-declared config must still be
        heard about now (the handshake declares no mcpCapabilities)."""
        h = acp()
        await h.initialize()
        response = await h.call(
            "session/new",
            {
                "cwd": str(h.workspace),
                "mcpServers": [{"name": "x", "command": "run-x", "args": []}],
            },
        )
        assert "error" not in response

    async def test_an_unknown_session_is_resource_not_found_with_the_id(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call(
            "fs/read_text_file", {"sessionId": "nope", "path": "/etc/hostname"}
        )
        assert response["error"]["code"] == wire.RESOURCE_NOT_FOUND
        assert response["error"]["data"]["sessionId"] == "nope"

    async def test_an_absent_session_id_names_no_session(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call("fs/read_text_file", {"path": "/etc/hostname"})
        assert response["error"]["code"] == wire.RESOURCE_NOT_FOUND


class TestFsReadPaging:
    """fs/read_text_file pages past the 64 KB cap (issue #285).

    ``offset`` moves the read window forward from byte 0, and a capped
    window's ``_meta`` carries the ``nextOffset`` continuation cursor beside
    the truncation marker — the offset the client passes back to read on
    instead of re-reading the same prefix.
    """

    async def test_a_capped_read_carries_the_next_offset_cursor(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        big = h.workspace / "big.txt"
        big.write_text("a" * (MAX_READ_BYTES + 10))
        response = await h.call(
            "fs/read_text_file",
            {"sessionId": session_id, "path": str(big)},
        )
        result = response["result"]
        assert result["content"] == "a" * MAX_READ_BYTES
        assert result["_meta"] == {"truncated": True, "nextOffset": MAX_READ_BYTES}

    async def test_an_offset_window_serves_the_rest_of_the_file(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        big = h.workspace / "big.txt"
        big.write_text("a" * MAX_READ_BYTES + "b" * 10)
        response = await h.call(
            "fs/read_text_file",
            {"sessionId": session_id, "path": str(big), "offset": MAX_READ_BYTES},
        )
        # The whole tail fits in one window: no marker, no cursor — the
        # paging walk simply ends.
        assert response["result"] == {"content": "b" * 10}

    async def test_a_malformed_offset_is_invalid_params(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        small = h.workspace / "small.txt"
        small.write_text("small")
        response = await h.call(
            "fs/read_text_file",
            {"sessionId": session_id, "path": str(small), "offset": "65536"},
        )
        assert response["error"]["code"] == wire.INVALID_PARAMS


class TestPromptValidation:
    async def test_a_non_text_prompt_block_is_invalid_params(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        response = await h.call(
            "session/prompt",
            {"sessionId": session_id, "prompt": [{"type": "image", "data": "x"}]},
        )
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_an_empty_prompt_array_is_invalid_params(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        response = await h.call("session/prompt", {"sessionId": session_id, "prompt": []})
        assert response["error"]["code"] == wire.INVALID_PARAMS

    async def test_a_prompt_for_an_unknown_session_is_resource_not_found(self, acp) -> None:
        h = acp()
        await h.initialize()
        response = await h.call(
            "session/prompt",
            {"sessionId": "nope", "prompt": [{"type": "text", "text": "hi"}]},
        )
        assert response["error"]["code"] == wire.RESOURCE_NOT_FOUND

    async def test_one_prompt_per_session_at_a_time(self, acp) -> None:
        """v1's stated contract: a second prompt while one is in flight is
        refused, and the refusal names the cure (session/cancel)."""
        release = asyncio.Event()

        class Held:
            async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
                await release.wait()
                return ChatReply(text="done", tokens_used=1)

        h = acp(model=Held())
        await h.initialize()
        session_id = await h.new_session()
        first = await h.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "session/prompt",
                "params": {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": LONG_TEXT}],
                },
            }
        )
        assert first is None  # the turn task owns this request's reply
        second = await h.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "session/prompt",
                "params": {
                    "sessionId": session_id,
                    "prompt": [{"type": "text", "text": "too soon"}],
                },
            }
        )
        assert second is not None
        assert second["error"]["code"] == wire.INVALID_PARAMS
        release.set()
        await h.server.quiesce()


class TestTheHarnessFactoryBuildsTwice:
    """The ``acp`` fixture's ``build()`` is a factory so one test can wire a
    second harness (a different model or extensions): the second build must
    not die on the first build's workspace directory.
    """

    async def test_a_second_build_does_not_crash_on_the_workspace(self, acp) -> None:
        first = acp()
        second = acp()
        assert first.workspace == second.workspace
        # Both harnesses are usable: each answers a handshake of its own.
        await first.initialize()
        await second.initialize()


async def _chat_sessions_started(ledger: LedgerStore) -> int:
    """How many chat sessions the ledger has seen opened — the orphan check
    for a ``session/new`` that was refused."""
    rows = await ledger.events_since(
        datetime(1970, 1, 1, tzinfo=UTC), event_types=[EventType.CHAT_SESSION_STARTED]
    )
    return len(rows)


class TestSessionBounds:
    """Issue #347: ``ACPServer._sessions`` is bounded with LRU idle eviction
    and ``-32002`` refusal when every slot has an in-flight turn."""

    async def test_rejects_non_positive_max_sessions(self, acp) -> None:
        h = acp()
        with pytest.raises(ValueError, match="max_sessions"):
            ACPServer(chat=h.service, max_sessions=0)

    async def test_evicts_lru_idle_session_when_cap_reached(self, acp) -> None:
        h = acp(max_sessions=2)
        await h.initialize()
        s1 = await h.new_session()
        s2 = await h.new_session()

        target = h.workspace / "note.txt"
        target.write_text("ok")
        # Touch s1 so s2 becomes the least-recently-used idle session.
        read_s1 = await h.call(
            "fs/read_text_file", {"sessionId": s1, "path": str(target)}, request_id=4
        )
        assert "error" not in read_s1

        created = await h.call("session/new", {"cwd": str(h.workspace)}, request_id=5)
        s3 = created["result"]["sessionId"]
        assert len(h.server._sessions) == 2
        assert s1 in h.server._sessions
        assert s3 in h.server._sessions
        assert s2 not in h.server._sessions

        evicted_events = await h.events(uuid.UUID(s2))
        ended = [e for e in evicted_events if e.event_type is EventType.CHAT_SESSION_ENDED]
        assert ended, "evicted session must record CHAT_SESSION_ENDED"
        assert ended[-1].payload["stopped_reason"] == "acp-evicted"

        missing = await h.call(
            "fs/read_text_file", {"sessionId": s2, "path": str(target)}, request_id=6
        )
        assert missing["error"]["code"] == wire.RESOURCE_NOT_FOUND
        assert missing["error"]["data"]["sessionId"] == s2

    async def test_refuses_new_session_when_all_sessions_have_inflight_prompts(
        self, acp
    ) -> None:
        held = _Held()
        h = acp(model=held, max_sessions=2)
        await h.initialize()
        s1 = await h.new_session()
        s2 = await h.new_session()

        for req_id, sid in ((4, s1), (5, s2)):
            resp = await h.server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "method": "session/prompt",
                    "params": {"sessionId": sid, "prompt": [{"type": "text", "text": "hold"}]},
                }
            )
            assert resp is None

        sessions_before = await _chat_sessions_started(h.ledger)
        refused = await h.call("session/new", {"cwd": str(h.workspace)}, request_id=6)
        assert refused["error"]["code"] == wire.RESOURCE_NOT_FOUND
        assert "session limit reached" in refused["error"]["message"]
        assert set(h.server._sessions) == {s1, s2}
        # The refusal is decided before ``create_session``: no orphan lineage.
        assert await _chat_sessions_started(h.ledger) == sessions_before

        held.release.set()
        await h.server.quiesce()
        assert h.server._sessions[s1].prompt_task is None
        assert h.server._sessions[s2].prompt_task is None

        created = await h.call("session/new", {"cwd": str(h.workspace)}, request_id=7)
        s3 = created["result"]["sessionId"]
        assert len(h.server._sessions) == 2
        assert s3 in h.server._sessions
        assert s1 not in h.server._sessions
        assert s2 in h.server._sessions

    async def test_refusal_after_create_ends_the_newborn_session(
        self, acp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The last idle slot turns busy while ``create_session`` awaits: the newborn
        chat session is ended (``acp-evicted``), never left open with no session on
        the wire naming it — and the busy session survives the refusal."""
        held = _Held()
        h = acp(model=held, max_sessions=1)
        await h.initialize()
        s1 = await h.new_session()
        real_create = h.service.create_session
        born: list[uuid.UUID] = []

        async def _create_while_the_slot_turns_busy(*, scope: str) -> uuid.UUID:
            chat_id = await real_create(scope=scope)
            born.append(chat_id)
            # A concurrent driver of ``handle_message`` occupies the only idle
            # slot while ``session/new`` is suspended in ``create_session``.
            resp = await h.server.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "session/prompt",
                    "params": {"sessionId": s1, "prompt": [{"type": "text", "text": "hold"}]},
                }
            )
            assert resp is None
            return chat_id

        monkeypatch.setattr(h.service, "create_session", _create_while_the_slot_turns_busy)
        refused = await h.call("session/new", {"cwd": str(h.workspace)}, request_id=3)
        assert refused["error"]["code"] == wire.RESOURCE_NOT_FOUND
        assert "session limit reached" in refused["error"]["message"]
        assert set(h.server._sessions) == {s1}
        assert len(born) == 1
        newborn_events = await h.events(born[0])
        ended = [e for e in newborn_events if e.event_type is EventType.CHAT_SESSION_ENDED]
        assert [e.payload["stopped_reason"] for e in ended] == ["acp-evicted"]
        assert not any(
            e.event_type is EventType.CHAT_SESSION_ENDED for e in await h.events(uuid.UUID(s1))
        )

        held.release.set()
        await h.server.quiesce()

    async def test_completed_prompt_clears_done_task_reference(self, acp) -> None:
        h = acp()
        await h.initialize()
        session_id = await h.new_session()
        resp = await h.server.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "session/prompt",
                "params": {"sessionId": session_id, "prompt": [{"type": "text", "text": "hi"}]},
            }
        )
        assert resp is None
        await h.server.quiesce()
        session = h.server._sessions[session_id]
        assert session.prompt_task is None
        assert session.prompt_request_id is None

    async def test_failed_create_session_preserves_existing_sessions(
        self, acp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        h = acp(max_sessions=1)
        await h.initialize()
        s1 = await h.new_session()

        async def _boom(*, scope: str) -> uuid.UUID:
            raise RuntimeError("ledger unavailable")

        monkeypatch.setattr(h.service, "create_session", _boom)
        failed = await h.call("session/new", {"cwd": str(h.workspace)}, request_id=3)
        assert failed["error"]["code"] == wire.INTERNAL_ERROR
        assert list(h.server._sessions) == [s1]
        events = await h.events(uuid.UUID(s1))
        assert not any(e.event_type is EventType.CHAT_SESSION_ENDED for e in events)

    async def test_eviction_writes_the_ended_row_before_dropping_the_entry(
        self, acp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Ledger event before side effect: the evicted session's table entry is
        dropped only after its ``CHAT_SESSION_ENDED`` row has landed, so a crash
        between the two leaves a session the ledger says ended — never one still
        open."""
        h = acp(max_sessions=1)
        await h.initialize()
        s1 = await h.new_session()
        still_listed_when_ended: list[bool] = []
        real_end = h.service.end_session

        async def _record_end(session_id: uuid.UUID, *, stopped_reason: str = "user") -> Any:
            record = await real_end(session_id, stopped_reason=stopped_reason)
            # Observed once the ENDED row has landed: the entry must outlive the write.
            still_listed_when_ended.append(str(session_id) in h.server._sessions)
            return record

        monkeypatch.setattr(h.service, "end_session", _record_end)
        await h.call("session/new", {"cwd": str(h.workspace)}, request_id=3)

        assert still_listed_when_ended == [True]
        assert s1 not in h.server._sessions

