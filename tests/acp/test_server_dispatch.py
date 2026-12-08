"""The server's request router in-process: envelopes, handshake, sessions.

The ``mcp_server`` suite's shape applied to the ACP front — every request
gets the honest JSON-RPC answer (a code, a message, no crash), the
handshake pins the protocol version, and a session is a chat session with
the ACP session id as its ledger lineage, so the wire and the journal
cannot disagree about what happened.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import Any

from paa.acp import protocol as wire
from paa.chat.loop import ChatReply
from paa.core.types import EventType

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
    ``drain`` flushes — with a gate across the flush.

    The gate parks a reply write *between* its commit (the frame is in the
    buffer) and its bytes reaching the wire, exactly where a racing cancel
    would have to strike to eat an answer that has already been written.
    """

    def __init__(self) -> None:
        self.buffer: list[dict[str, Any]] = []
        self.flushed: list[dict[str, Any]] = []
        self.gate = asyncio.Event()

    def write(self, data: bytes) -> None:
        self.buffer.append(json.loads(data.decode("utf-8")))

    async def drain(self) -> None:
        await self.gate.wait()
        self.flushed.extend(self.buffer)
        self.buffer.clear()


class _Held:
    """A chat model that turns only when released, and says when it began."""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.stream_first = False

    async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
        self.entered.set()
        if self.stream_first:
            assert on_delta is not None
            await on_delta("a chunk parked in the sink buffer")
        await self.release.wait()
        return ChatReply(text="done", tokens_used=1)


async def _pump_until(predicate: Callable[[], bool], *, timeout_seconds: float = 5.0) -> None:
    """Await until ``predicate`` holds, within a real-time budget.

    The turn pipeline crosses a worker thread (aiosqlite), so a pure
    ``sleep(0)`` spin cannot drive it forward; the polling here only waits
    for the pipeline to reach the state the test aims at. The interleaving
    under test stays deterministic: every cancel is delivered while the
    predicate's state — a reply parked in the gated drain — is stable."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("the awaited server state never arrived")
        await asyncio.sleep(0.001)


class TestHandshake:
    async def test_initialize_pins_the_major_version(self, acp) -> None:
        h = acp()
        result = await h.initialize()
        assert result["protocolVersion"] == wire.PROTOCOL_VERSION
        assert result["agentCapabilities"] == {"loadSession": False}
        assert result["agentInfo"]["name"] == wire.AGENT_NAME
        assert result["agentInfo"]["version"] == wire.AGENT_VERSION
        assert result["authMethods"] == []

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
        """A second cancel of the same never-started turn must not
        double-answer.

        The first cancel wins the race to the first step and writes the
        acknowledgement itself; the second sees the request already settled
        (``prompt_replied``) and stays silent. One request, one answer —
        the guard the double-answer scenario exists to pin.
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
        assert len(replies) == 1, f"the request was answered {len(replies)} times"
        assert replies[0]["result"]["stopReason"] == wire.STOP_CANCELLED

    async def test_a_cancel_racing_the_final_answer_write_still_answers(
        self, acp
    ) -> None:
        """A cancel delivered *after* the turn finished but before its answer
        drained must not eat the answer.

        The final ``end_turn`` answer is written outside the turn's try/except:
        a cancel that lands while that write is parked in the sink's drain
        cancels a task that already committed to answering — and the reply
        (buffered by the real sink, flushed only in ``drain``) never reached
        the wire, so the request hung forever. The answer is the contract:
        it lands exactly once, cancellation or not.
        """
        model = _Held()
        h = acp(model=model)
        await h.initialize()
        session_id = await h.new_session()
        sink = _GatedSink()
        # The sink is bound the way the wire binds it: a serve loop reads the
        # one prompt frame and then parks in read_frame — parked, so the
        # cancels below arrive through the same router the loop calls,
        # exactly when this test delivers them.
        reader = asyncio.StreamReader()
        reader.feed_data(
            wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 42,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": session_id,
                        "prompt": [{"type": "text", "text": "hi"}],
                    },
                }
            )
        )
        serve_task = asyncio.create_task(h.server.serve(reader, sink))

        await _pump_until(lambda: model.entered.is_set())
        model.release.set()
        # The turn completes and its answer is written into the sink buffer,
        # parked in the drain: committed, not yet on the wire.
        await _pump_until(lambda: len(sink.buffer) == 1)

        # The cancel lands mid-write — past the answer's commit, before its
        # flush. The turn had taken its first step, so the cancel path owes
        # no answer itself; it only kills the task that owes this one.
        delivered = await h.server.handle_message(
            {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
        )
        assert delivered is None  # a notification is acknowledged by silence

        sink.gate.set()  # the wire drains
        await h.server.quiesce()

        replies = [f for f in sink.flushed if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"expected exactly one answer, got: {sink.flushed}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_END_TURN

        reader.feed_eof()
        await asyncio.wait_for(serve_task, timeout=10.0)

    async def test_a_second_cancel_racing_the_ack_write_still_answers_once(
        self, acp
    ) -> None:
        """A cancel that wins the race to the *acknowledgement's own write*.

        The first cancel finds the turn mid-stream; its ``except
        CancelledError`` handler owes the ``cancelled`` reply. That reply's
        write is parked in the sink drain when a SECOND cancel lands there,
        cancelling the task in the middle of writing the very
        acknowledgement the first cancel is owed. The reply still goes out,
        exactly once — and the second cancel itself adds no second answer.
        """
        model = _Held()
        model.stream_first = True
        h = acp(model=model)
        await h.initialize()
        session_id = await h.new_session()
        sink = _GatedSink()
        reader = asyncio.StreamReader()
        reader.feed_data(
            wire.encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 42,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": session_id,
                        "prompt": [{"type": "text", "text": "hi"}],
                    },
                }
            )
        )
        serve_task = asyncio.create_task(h.server.serve(reader, sink))

        await _pump_until(lambda: model.entered.is_set())
        # The streamed chunk is written into the buffer and parked in the
        # drain: the turn task is mid-stream, past its first step.
        await _pump_until(lambda: len(sink.buffer) == 1)

        first = await h.server.handle_message(
            {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
        )
        assert first is None
        # Cancel #1 lands: the turn's handler owes the ack; the ack is in
        # the buffer, parked in the drain behind the same closed gate.
        await _pump_until(lambda: len(sink.buffer) == 2)

        second = await h.server.handle_message(
            {"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": session_id}}
        )
        assert second is None
        sink.gate.set()
        await h.server.quiesce()

        replies = [f for f in sink.flushed if f.get("id") == 42 and "method" not in f]
        assert len(replies) == 1, f"expected exactly one answer, got: {sink.flushed}"
        assert replies[0]["result"]["stopReason"] == wire.STOP_CANCELLED

        reader.feed_eof()
        await asyncio.wait_for(serve_task, timeout=10.0)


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
