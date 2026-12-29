"""MCP protocol conformance: handshake, framing, error codes, token refusal.

What is pinned here
-------------------
* The ``initialize`` handshake: the pinned protocol version
  (``2024-11-05`` — the exact string the client adapter pins, so PAA-client
  ↔ PAA-server loopback is symmetric), server info, tools capability; a
  missing version is invalid params; an unsupported-but-present version gets
  the server's pinned version back (the MCP contract — the client decides).
* The auth gate: every method before an ``initialize`` handshake is refused
  ``-32009`` BEFORE anything executes, token configured or not; with a token
  configured, ``initialize`` itself is refused until the token matches. The
  first refusal of each ``(method, reason)`` pair is a ledger event
  (``POLICY_BLOCKED`` on its own lineage) that never carries the token
  value; repeats are counted in-process, never journaled, and distinct
  pairs are capped per connection (#346).
* The error table: parse/request/params/method-not-found, per
  :mod:`paa.mcp.protocol`.
* Notifications answer nothing; the loop keeps serving after malformed
  frames (one bad line must not end the connection — the client adapter's
  own resilience contract, mirrored), where "malformed" is the full parse
  family: malformed JSON, an integer over CPython's string-conversion
  limit (``ValueError``), and nesting past the scanner's recursion guard
  (``RecursionError``) all reply ``-32700`` (#275).
* Framing: NDJSON out; NDJSON and ``Content-Length`` both read (per-message
  autodetect, the client adapter's framing inverted); a frame over the
  reader's 64 KiB line limit is dropped without ending the session, and its
  inbound tail — the bytes after the overflow, newline included — is
  discarded with it, so nothing of an oversized line is ever dispatched
  (#276).
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paa.config import ChatSettings, ContextSettings, MCPSettings, PolicySettings
from paa.core.errors import PaaError
from paa.ledger.events import canonical_json
from paa.mcp.protocol import (
    AUTH_REQUIRED,
    INTERNAL_ERROR,
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PERMISSION_DENIED,
    PROTOCOL_VERSION,
    SERVER_NAME,
    encode_frame,
    read_frame,
    wire_code_for,
)
from paa.mcp.server import _MAX_AUTH_REFUSALS_PER_CONNECTION, _MAX_REASON_CHARS, MCPServer
from paa.memory.creator import MemoryCreator
from tests.mcp_server.conftest import error_code, structured

INITIALIZE = {
    "protocolVersion": PROTOCOL_VERSION,
    "capabilities": {},
    "clientInfo": {"name": "test-harness", "version": "0"},
}


class TestHandshake:
    async def test_initialize_pins_the_protocol_version(self, mcp) -> None:
        h = mcp()
        result = await h.initialize()
        assert result["protocolVersion"] == PROTOCOL_VERSION
        assert result["serverInfo"]["name"] == SERVER_NAME
        assert result["capabilities"]["tools"]["listChanged"] is False

    async def test_missing_protocol_version_is_invalid_params(self, mcp) -> None:
        h = mcp()
        response = await h.call("initialize", {"clientInfo": {}})
        assert error_code(response) == INVALID_PARAMS

    async def test_unsupported_version_gets_the_pinned_version_back(self, mcp) -> None:
        h = mcp()
        response = await h.call("initialize", {**INITIALIZE, "protocolVersion": "1900-01-01"})
        assert "error" not in response
        # The MCP contract: the server answers with its own version and the
        # *client* decides whether it can live with that.
        assert response["result"]["protocolVersion"] == PROTOCOL_VERSION

    async def test_reinitialize_is_idempotent(self, mcp) -> None:
        h = mcp()
        first = await h.initialize()
        second = await h.initialize()
        assert first["serverInfo"] == second["serverInfo"]


class TestSurface:
    async def test_every_method_before_handshake_is_refused_and_journaled(self, mcp) -> None:
        h = mcp()
        for method in ("tools/list", "tools/call", "ping"):
            response = await h.call(method, {"name": "sessions_list", "arguments": {}})
            assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == 3
        assert all(row.payload["surface"] == "mcp" for row in refusals)
        assert all(row.payload["authenticated"] is False for row in refusals)

    async def test_tools_list_serves_the_six_contract_tools(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call("tools/list")
        tools = response["result"]["tools"]
        assert [t["name"] for t in tools] == [
            "memory_query",
            "memory_search",
            "memory_remember",
            "context_bundle",
            "chat_send",
            "sessions_list",
        ]
        for tool in tools:
            assert tool["inputSchema"]["type"] == "object"
            # The client adapter needs a description it can carry verbatim.
            assert len(tool["description"]) >= 20

    async def test_ping_after_handshake(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call("ping")
        assert response["result"] == {}

    async def test_unknown_method_is_method_not_found(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call("resources/list")
        assert error_code(response) == METHOD_NOT_FOUND

    async def test_unknown_tool_is_invalid_params_without_a_journal_row(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        before = await h.ledger.count()
        response = await h.call("tools/call", {"name": "not_a_tool", "arguments": {}})
        assert error_code(response) == INVALID_PARAMS
        # An unknown tool never formed a call, so nothing was proposed.
        assert await h.ledger.count() == before

    async def test_notification_produces_no_response(self, mcp) -> None:
        h = mcp()
        assert (
            await h.server.handle_message(
                {"jsonrpc": "2.0", "method": "notifications/initialized"}
            )
            is None
        )
        # An unknown notification is likewise silently accepted: a
        # notification has no id, so there is nothing to reply to.
        assert (
            await h.server.handle_message({"jsonrpc": "2.0", "method": "notifications/other"})
            is None
        )


class TestMalformedInput:
    async def test_parse_error(self, mcp) -> None:
        h = mcp()
        response = await h.server.handle_payload("this is not json")
        assert response is not None
        assert error_code(response) == PARSE_ERROR

    async def test_an_oversized_integer_is_a_parse_error(self, mcp) -> None:
        """A ~5000-digit integer makes ``json.loads`` raise plain ``ValueError``
        (CPython's int string-conversion limit), not ``JSONDecodeError`` — the
        parse guard must catch the whole family and answer ``-32700``, never
        let the exception end the serve loop (#275)."""
        h = mcp()
        response = await h.server.handle_payload("1" * 5000)
        assert response is not None
        assert error_code(response) == PARSE_ERROR

    async def test_deep_nesting_is_a_parse_error(self, mcp) -> None:
        """``"[" * 70000`` makes ``json.loads`` raise ``RecursionError`` — the
        third parse failure, same ``-32700``, same loop survival (#275)."""
        h = mcp()
        response = await h.server.handle_payload("[" * 70000)
        assert response is not None
        assert error_code(response) == PARSE_ERROR

    async def test_non_object_frame_is_invalid_request(self, mcp) -> None:
        h = mcp()
        response = await h.server.handle_message(["not", "an", "object"])
        assert response is not None
        assert error_code(response) == INVALID_REQUEST

    async def test_response_shaped_object_is_invalid_request(self, mcp) -> None:
        h = mcp()
        response = await h.server.handle_message({"jsonrpc": "2.0", "id": 3, "result": {}})
        assert response is not None
        assert error_code(response) == INVALID_REQUEST

    async def test_non_object_params_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.server.handle_message(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": ["x"]}
        )
        assert response is not None
        assert error_code(response) == INVALID_PARAMS

    async def test_the_loop_survives_malformed_frames(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        first = await h.server.handle_payload("{oops")
        assert first is not None
        assert error_code(first) == PARSE_ERROR
        second = await h.call("ping")
        assert second["result"] == {}


class TestTokenAuth:
    async def test_missing_token_is_refused_before_anything_executes(self, mcp) -> None:
        h = mcp(expected_token="t-opaque")
        response = await h.call("initialize", INITIALIZE)
        assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == 1
        assert refusals[0].payload["method"] == "initialize"

    async def test_wrong_token_is_refused_and_journaled(self, mcp) -> None:
        h = mcp(expected_token="t-opaque")
        response = await h.call("initialize", {**INITIALIZE, "token": "t-wrong"})
        assert error_code(response) == AUTH_REQUIRED
        # A refused handshake never opens the surface.
        follow_up = await h.call("tools/list")
        assert error_code(follow_up) == AUTH_REQUIRED
        assert len(await h.refusal_lineages()) == 2

    async def test_correct_token_opens_the_surface(self, mcp) -> None:
        h = mcp(expected_token="t-opaque")
        await h.initialize(token="t-opaque")
        response = await h.call("tools/list")
        assert len(response["result"]["tools"]) == 6

    async def test_token_value_never_enters_the_ledger(self, mcp) -> None:
        secret = "t-opaque"
        h = mcp(expected_token=secret)
        await h.call("initialize", INITIALIZE)  # refused: missing
        await h.call("initialize", {**INITIALIZE, "token": "t-wrong"})  # refused: wrong
        await h.initialize(token=secret)  # accepted
        await h.call("sessions_list")  # one real tool call on top
        events = await h.ledger.events_since(datetime(1970, 1, 1, tzinfo=UTC))
        assert events, "the run wrote events"
        for event in events:
            blob = canonical_json(event.payload)
            assert secret not in blob
            assert "t-wrong" not in blob

    async def test_no_token_configured_means_open_spawn_pipe(self, mcp) -> None:
        h = mcp()  # no expected_token
        await h.initialize()  # no token param needed
        response = await h.call("ping")
        assert response["result"] == {}
        assert await h.refusal_lineages() == []

    async def test_stdio_without_token_remains_allowed(self, mcp) -> None:
        h = mcp(transport="stdio", expected_token=None)
        await h.initialize()
        response = await h.call("ping")
        assert response["result"] == {}
        assert await h.refusal_lineages() == []

    @pytest.mark.parametrize("transport", ["tcp", "http", "sse", "HTTP", ""])
    @pytest.mark.parametrize("token", [None, "", "   "])
    def test_non_stdio_transport_without_token_fails_closed(
        self, mcp, transport: str, token: str | None
    ) -> None:
        with pytest.raises(PaaError, match="requires an auth token"):
            mcp(transport=transport, expected_token=token)

    def test_the_refusal_names_the_configured_token_env_not_the_default(
        self, mcp
    ) -> None:
        """The remediation hint names the env var THIS instance consults.

        ``--token-env`` / ``MCPSettings.token_env`` is configurable, so a
        deployment that renamed the variable must not be told to set the
        default ``PAA_MCP_TOKEN`` — an env var nothing reads there.
        """
        with pytest.raises(PaaError, match="PAA_CUSTOM_MCP_TOKEN"):
            mcp(
                transport="tcp",
                mcp_settings=MCPSettings(token_env="PAA_CUSTOM_MCP_TOKEN"),
            )
        # The default settings still name the default variable.
        with pytest.raises(PaaError, match="PAA_MCP_TOKEN"):
            mcp(transport="tcp", mcp_settings=MCPSettings())

    @pytest.mark.parametrize("transport", ["tcp", "http", "sse"])
    async def test_non_stdio_transport_with_token_passes_guard_and_enforces_auth(
        self, mcp, transport: str
    ) -> None:
        h = mcp(transport=transport, expected_token="t-non-stdio")
        refused = await h.call("initialize", INITIALIZE)
        assert error_code(refused) == AUTH_REQUIRED
        await h.initialize(token="t-non-stdio")
        response = await h.call("ping")
        assert response["result"] == {}

    async def test_from_runtime_non_stdio_without_token_fails_closed(
        self, db, ledger
    ) -> None:
        settings = SimpleNamespace(
            chat=ChatSettings(),
            context=ContextSettings(),
            policy=PolicySettings(),
            mcp=MCPSettings(),
            storage=None,
        )
        fake_runtime: Any = SimpleNamespace(
            db=db,
            ledger=ledger,
            memory_creator=MemoryCreator(db),
            settings=settings,
        )
        with pytest.raises(PaaError, match="requires an auth token"):
            await MCPServer.from_runtime(fake_runtime, transport="tcp")

    def test_security_md_documents_mcp_trust_boundary(self) -> None:
        text = (Path(__file__).resolve().parents[2] / "SECURITY.md").read_text(encoding="utf-8")
        assert "stdio spawn pipe is the trust boundary" in text
        assert "Non-stdio transports fail closed" in text
        assert "PAA_MCP_TOKEN" in text
    async def test_repeated_initialize_probes_journal_only_once(self, mcp) -> None:
        """Token probing loop returns AUTH_REQUIRED every time but writes 1 row (#346)."""
        h = mcp(expected_token="t-opaque")
        for attempt in range(25):
            response = await h.call("initialize", {**INITIALIZE, "token": f"guess-{attempt}"})
            assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == 1
        assert refusals[0].payload["method"] == "initialize"
        assert refusals[0].payload["reason"] == "token missing or invalid"
        assert h.server._auth_refusals_journaled[("initialize", "token missing or invalid")] == 24

    async def test_repeated_pre_handshake_method_calls_journal_only_once(self, mcp) -> None:
        """Looping the same unauthenticated method writes 1 POLICY_BLOCKED row (#346)."""
        h = mcp()
        for _ in range(10):
            response = await h.call("tools/list")
            assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == 1
        assert refusals[0].payload["method"] == "tools/list"
        key = ("tools/list", "request before the initialize handshake")
        assert h.server._auth_refusals_journaled[key] == 9

    async def test_distinct_method_spray_is_capped_per_connection(self, mcp) -> None:
        """Arbitrary unknown method names before initialize cannot flood the ledger (#346)."""
        h = mcp()
        total = _MAX_AUTH_REFUSALS_PER_CONNECTION + 15
        for idx in range(total):
            response = await h.call(f"probe/{idx}")
            assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == _MAX_AUTH_REFUSALS_PER_CONNECTION
        assert len(h.server._auth_refusals_journaled) == _MAX_AUTH_REFUSALS_PER_CONNECTION
        assert h.server._auth_refusal_overflow_suppressed == 15

    async def test_overlong_method_is_bounded_in_row_and_key(self, mcp) -> None:
        """A method over the bound is truncated in the ledger row, and that truncation is the key.

        Two distinct method names sharing a ``_MAX_REASON_CHARS`` prefix are one key
        to the dedup — so neither an unbounded method value nor unbounded distinct
        keys can reach the ledger (#346).
        """
        h = mcp()
        prefix = "probe/" + "x" * _MAX_REASON_CHARS  # longer than the bound on its own
        for suffix in ("one", "two"):
            response = await h.call(prefix + suffix)
            assert error_code(response) == AUTH_REQUIRED
        refusals = await h.refusal_lineages()
        assert len(refusals) == 1
        assert refusals[0].payload["method"] == prefix[:_MAX_REASON_CHARS]
        assert len(h.server._auth_refusals_journaled) == 1
        assert h.server._auth_refusal_overflow_suppressed == 0

    async def test_same_method_distinct_reasons_each_journaled(self, mcp) -> None:
        """Dedup key is ``(method, reason)``: distinct reasons on one method both land (#346)."""
        h = mcp()
        await h.server._journal_auth_refusal("tools/call", "reason A")
        await h.server._journal_auth_refusal("tools/call", "reason A")
        await h.server._journal_auth_refusal("tools/call", "reason B")
        refusals = await h.refusal_lineages()
        assert len(refusals) == 2
        assert {r.payload["reason"] for r in refusals} == {"reason A", "reason B"}


class _Recorder:
    """An in-memory :class:`paa.mcp.protocol.FrameSink` for the framing tests."""

    def __init__(self) -> None:
        self.frames: list[bytes] = []

    def write(self, data: bytes) -> None:
        self.frames.append(data)

    async def drain(self) -> None:
        return None


def _feed(frames: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(frames)
    reader.feed_eof()
    return reader


async def _drip(reader: asyncio.StreamReader, payload: bytes, size: int = 4096) -> None:
    """Feed ``payload`` one pipe-sized chunk per event-loop tick.

    A real stdin pipe delivers data in bounded reads, so the framing reader
    sees an oversized line arrive piecewise — the shape in which #276's bug
    shows: the 64 KiB limit trips while the line's own newline is still
    chunks away. One ``sleep(0)`` per chunk keeps the reader's scans in step
    with the feeder, chunk by chunk.
    """
    for start in range(0, len(payload), size):
        reader.feed_data(payload[start : start + size])
        await asyncio.sleep(0)  # one tick: the reader consumes the chunk


class TestFraming:
    async def test_ndjson_round_trip_through_serve(self, mcp) -> None:
        h = mcp()
        reader = _feed(
            encode_frame(
                {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": INITIALIZE}
            )
            + encode_frame({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            + encode_frame({"jsonrpc": "2.0", "method": "notifications/initialized"})
            + encode_frame(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "sessions_list", "arguments": {}},
                }
            )
        )
        sink = _Recorder()
        await h.server.serve(reader, sink)

        received = [json.loads(frame.decode("utf-8")) for frame in sink.frames]
        # One reply per request, in order; the notification stays silent.
        assert [r.get("id") for r in received] == [0, 1, 2]
        assert received[0]["result"]["protocolVersion"] == PROTOCOL_VERSION
        assert len(received[1]["result"]["tools"]) == 6
        payload = structured(received[2]["result"])
        assert payload["sessions"] == []

    async def test_content_length_framed_request_is_read(self, mcp) -> None:
        h = mcp()
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": INITIALIZE}
        )
        frame = f"Content-Length: {len(body.encode())}\r\n\r\n{body}".encode()
        sink = _Recorder()
        await h.server.serve(_feed(frame + b"\n"), sink)
        assert len(sink.frames) == 1
        reply = json.loads(sink.frames[0].decode("utf-8"))
        assert reply["id"] == 7
        assert reply["result"]["protocolVersion"] == PROTOCOL_VERSION

    async def test_replies_are_valid_ndjson_frames(self, mcp) -> None:
        frame = encode_frame({"jsonrpc": "2.0", "id": 1, "result": {}})
        assert frame.endswith(b"\n")
        assert json.loads(frame.decode("utf-8"))["id"] == 1

    async def test_malformed_line_inside_a_stream_still_gets_its_reply(
        self, mcp
    ) -> None:
        h = mcp()
        sink = _Recorder()
        await h.server.serve(_feed(b"{oops\n" + encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )), sink)
        assert len(sink.frames) == 2
        assert json.loads(sink.frames[0].decode("utf-8"))["error"]["code"] == PARSE_ERROR
        assert json.loads(sink.frames[1].decode("utf-8"))["id"] == 1

    async def test_an_oversized_integer_line_does_not_end_the_session(
        self, mcp
    ) -> None:
        """A 5000-digit line is well under the 64 KiB line cap, so it reaches
        the parser — where CPython's int string-conversion limit raises
        ``ValueError`` past the old ``JSONDecodeError``-only guard and used to
        end the session. The reply must be ``-32700`` with a null id, and the
        frame after it must still be served (#275)."""
        h = mcp()
        hostile = ("1" * 5000).encode() + b"\n"
        sink = _Recorder()
        await h.server.serve(_feed(hostile + encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )), sink)
        replies = [json.loads(f.decode("utf-8")) for f in sink.frames]
        assert [r.get("id") for r in replies] == [None, 1]
        assert replies[0]["error"]["code"] == PARSE_ERROR
        assert replies[1]["result"]["protocolVersion"] == PROTOCOL_VERSION

    async def test_a_deeply_nested_line_under_the_cap_does_not_end_the_session(
        self, mcp
    ) -> None:
        """Nesting deep enough to trip the C scanner's recursion guard, on a
        line still under the reader's 64 KiB limit: ``RecursionError`` reaches
        ``handle_payload``, answers ``-32700``, and the loop serves the next
        frame. (The issue's ``"[" * 70000`` alone is over the line cap and
        would be dropped by the framing layer before the parser; 60000
        brackets stay under it while still tripping the guard.)"""
        h = mcp()
        hostile = b"[" * 60000 + b"\n"
        sink = _Recorder()
        await h.server.serve(_feed(hostile + encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )), sink)
        replies = [json.loads(f.decode("utf-8")) for f in sink.frames]
        assert [r.get("id") for r in replies] == [None, 1]
        assert replies[0]["error"]["code"] == PARSE_ERROR
        assert replies[1]["result"]["protocolVersion"] == PROTOCOL_VERSION

    async def test_a_negative_content_length_does_not_end_the_session(
        self, mcp
    ) -> None:
        """A parseable-but-negative ``Content-Length`` is skipped, not fatal.

        ``readexactly(-5)`` raises ``ValueError`` — the one parse outcome the
        malformed-length guard missed — and a buggy or hostile client could
        end the session with one header. The client adapter guards the
        negative case explicitly; the server keeps the same parity and
        keeps serving the next frame.
        """
        h = mcp()
        hostile = b"Content-Length: -5\r\nContent-Type: application/json\r\n\r\nhello\n"
        sink = _Recorder()
        await h.server.serve(_feed(hostile + encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )), sink)
        # The hostile header block was skipped without ending the session:
        # its empty body and the leftover header/garbage lines each get the
        # honest parse-error reply (id None), and the real request that
        # follows is still served — the session is alive.
        replies = [json.loads(f.decode("utf-8")) for f in sink.frames]
        assert [r.get("id") for r in replies[:-1]] == [None, None, None]
        assert replies[-1]["id"] == 1
        assert replies[-1]["result"]["protocolVersion"] == PROTOCOL_VERSION

    async def test_a_frame_over_the_reader_limit_does_not_end_the_session(
        self, mcp
    ) -> None:
        h = mcp()
        # A ~70 KB chat_send: valid NDJSON, but over the StreamReader's
        # default 64 KiB line limit. The read loop must drop the oversized
        # frame and keep serving — the same resilience the malformed-line
        # test pins, at the framing limit (one overrun must not kill the
        # whole session).
        oversized = encode_frame(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "tools/call",
                "params": {"name": "chat_send", "arguments": {"message": "x" * 70000}},
            }
        )
        sink = _Recorder()
        await h.server.serve(_feed(oversized + encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )), sink)
        # The oversized frame is unreadable past the limit and is dropped;
        # the stream resynced at its newline, so the next frame is served.
        assert [json.loads(f.decode("utf-8"))["id"] for f in sink.frames] == [1]
        assert (
            json.loads(sink.frames[0].decode("utf-8"))["result"]["protocolVersion"]
            == PROTOCOL_VERSION
        )

    async def test_the_tail_of_a_chunked_oversized_line_is_never_a_frame(
        self,
    ) -> None:
        """#276: the overflow's leftover tail must never come back as a frame.

        The reader's 64 KiB line limit trips while the line's own newline is
        still chunks away, so the overflow drains only a prefix — and the
        rest of the line (spaces, then a *valid* ping request, then the
        newline) lands after the overflow. ``readline``'s buffer-clear
        drains nothing of it, so without the discard state that tail parses
        as a fresh, dispatchable request. Fed 4 KiB at a time — the size a
        pipe reads — the reader must discard the line whole: only the
        well-formed frame after the newline is ever returned.
        """
        reader = asyncio.StreamReader()
        hostile = b" " * 70000 + encode_frame({"jsonrpc": "2.0", "id": 0, "method": "ping"})
        follow = encode_frame({"jsonrpc": "2.0", "id": 1, "method": "ping"})
        feeding = asyncio.create_task(_drip(reader, hostile + follow))
        await asyncio.sleep(0)  # the reader is awaiting before the first chunk
        payload = await asyncio.wait_for(read_frame(reader), timeout=2.0)
        assert payload is not None
        # Only the frame after the oversized line's newline surfaced: the
        # ping hidden in the line's tail never did.
        assert json.loads(payload)["id"] == 1
        await feeding
        reader.feed_eof()
        assert await read_frame(reader) is None

    async def test_a_chunked_oversized_line_dispatches_nothing_and_keeps_serving(
        self, mcp
    ) -> None:
        """#276's demanded test: nothing is dispatched for an oversized line.

        The serve loop runs while the issue's repro arrives 4 KiB at a time:
        70,000 spaces, then a valid JSON-RPC ping request, then the newline.
        The tail of that line must not be dispatched — no reply at all, not
        even a parse error, and no auth refusal journaled (a pre-handshake
        ping would be refused ``-32009`` and leave a ``POLICY_BLOCKED``
        row) — while the reader stays alive for the well-formed frame that
        follows the newline.
        """
        h = mcp()
        reader = asyncio.StreamReader()
        sink = _Recorder()
        serving = asyncio.create_task(h.server.serve(reader, sink))
        await asyncio.sleep(0)  # the serve loop is awaiting before the first chunk
        hostile = b" " * 70000 + encode_frame({"jsonrpc": "2.0", "id": 0, "method": "ping"})
        follow = encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )
        await _drip(reader, hostile + follow)
        reader.feed_eof()
        await serving
        replies = [json.loads(f.decode("utf-8")) for f in sink.frames]
        # One reply — the well-formed frame after the newline — and only it.
        assert [r.get("id") for r in replies] == [1]
        assert replies[0]["result"]["protocolVersion"] == PROTOCOL_VERSION
        # The ping hidden in the tail never reached the auth gate.
        assert await h.refusal_lineages() == []

    async def test_an_oversized_line_whose_newline_is_already_buffered_keeps_the_next_frame(
        self, mcp
    ) -> None:
        """The other overrun shape: the discard must end AT the newline.

        When the boundary-crossing chunk carries the oversized line's own
        newline, the overrun's separator is already buffered and the
        overflow consumes the line through it — the stream is resynced at
        the next line boundary right there. The discard state must know the
        difference (this is the shape a naive drop-the-next-line fix would
        break): the frame *after* the oversized line is served, not
        swallowed by an over-eager discard.
        """
        h = mcp()
        reader = asyncio.StreamReader()
        sink = _Recorder()
        serving = asyncio.create_task(h.server.serve(reader, sink))
        await asyncio.sleep(0)
        # 66,001 bytes: the 17th 4 KiB chunk crosses the 64 KiB limit and
        # carries the line's newline with it.
        hostile = b" " * 66000 + b"\n"
        follow = encode_frame(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INITIALIZE}
        )
        await _drip(reader, hostile + follow)
        reader.feed_eof()
        await serving
        replies = [json.loads(f.decode("utf-8")) for f in sink.frames]
        assert [r.get("id") for r in replies] == [1]
        assert replies[0]["result"]["protocolVersion"] == PROTOCOL_VERSION


class TestInternalFault:
    async def test_internal_fault_is_internal_error_not_a_crash(
        self, mcp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        h = mcp()
        await h.initialize()

        async def exploding() -> tuple[dict[str, Any], bool]:
            raise RuntimeError("boom")

        # A handler that explodes unexpectedly must come back as -32603 with
        # the connection intact, never as a hung or dropped request.
        monkeypatch.setattr(h.server, "_tool_sessions_list", exploding)
        response = await h.call("tools/call", {"name": "sessions_list", "arguments": {}})
        assert error_code(response) == INTERNAL_ERROR
        # The call's FAILED row landed: the ledger shows the attempt, not a
        # silent exception.
        lineage = await h.tool_call_lineage()
        assert await h.kinds(lineage) == ["TOOL_CALL_PROPOSED", "TOOL_CALL_FAILED"]

    async def test_ledger_rows_for_one_call_carry_the_payload_contract(
        self, mcp
    ) -> None:
        h = mcp()
        await h.initialize()
        await h.call("tools/call", {"name": "sessions_list", "arguments": {}})
        lineage = await h.tool_call_lineage()
        events = await h.events(lineage)
        proposed = next(e for e in events if e.event_type.value == "TOOL_CALL_PROPOSED")
        completed = next(e for e in events if e.event_type.value == "TOOL_CALL_COMPLETED")
        for row in (proposed, completed):
            payload = row.payload
            # v2 since the T-101 effect bump (ADR-0046 rule 4: field additions
            # cannot enter inside v=1; the golden bump in the same commit is
            # the intended tripwire).
            assert payload["v"] == 2
            assert payload["tool"] == "sessions_list"
            assert ":" not in payload["call_id"]
        # The v2 contract, pinned key-set-exact on the MCP door: the v1 key
        # sets are byte-identical in name and type, and the optional ``effect``
        # / manifest fields are ABSENT — never null — on this effect-free call
        # (the MCP journal builds a bare ToolCtx with no capture seam, so
        # nothing rides). A regression that loses a key, nulls the optional
        # fields, or grows a phantom effect fails here; the *present*-side
        # shape of those fields is the ledger goldens' pin
        # (tests/ledger/test_coder_events.py GOLDEN_PROPOSED_WITH_EFFECT et al.).
        assert set(proposed.payload) == {
            "v",
            "session_id",
            "call_id",
            "tool",
            "args_sha256",
            "args_preview_redacted",
            "isolation_level",
            "pre_sha256",
            "post_sha256",
            "patch_sha256",
        }
        assert set(completed.payload) == {
            "v",
            "session_id",
            "call_id",
            "tool",
            "result_sha256",
            "args_sha256",
            "isolation_level",
        }
        assert proposed.payload["isolation_level"] == "NONE"
        assert completed.payload["result_sha256"]
        # One call, one lineage, proposed strictly before the outcome.
        assert proposed.sequence_id is not None
        assert completed.sequence_id is not None
        assert proposed.sequence_id < completed.sequence_id

    async def test_denial_never_executes_the_tool(self, mcp) -> None:
        """A policy refusal is a journaled DENIED row, not a half-run."""
        from paa.core.types import PermissionMode

        h = mcp(permission_mode=PermissionMode.LOCKDOWN)
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        response = await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": "should never land", "session_id": str(sid)},
            },
        )
        assert error_code(response) == PERMISSION_DENIED
        lineage = await h.tool_call_lineage()
        assert await h.kinds(lineage) == ["TOOL_CALL_PROPOSED", "TOOL_CALL_DENIED"]
        # ...and no signal exists: the refusal preceded the write.
        signals = [s async for s in h.signals.iter_by_channel("chat.turn", newest_first=True)]
        assert signals == []


class TestTheFrozenPipelineWireCodes:
    """The pipeline table's frozen codes survive the hop through this module.

    ``wire_code_for`` is the one map between the pipeline vocabulary and
    this wire: dropping a frozen code (-32003/-32004/-32005/-32008) would
    misclassify that fault as an internal error — a message-redacted
    -32603 a harness cannot distinguish from a genuine crash.
    """

    @pytest.mark.parametrize(
        ("exception_type", "expected_code"),
        [
            ("GateRejectedError", -32003),
            ("PipelineDivergedError", -32004),
            ("PipelineCancelledError", -32005),
            ("OutcomeUnknownError", -32008),
        ],
    )
    def test_each_frozen_pipeline_code_maps_to_itself(
        self, exception_type: str, expected_code: int
    ) -> None:
        from paa.pipelines import base as pipeline_base

        if exception_type == "PipelineDivergedError":
            exc = pipeline_base.PipelineDivergedError(3, "aa", "bb")
        else:
            exc = getattr(pipeline_base, exception_type)("the fault")
        assert wire_code_for(exc) == expected_code

    def test_an_unmapped_paa_error_is_still_an_internal_error(self) -> None:
        assert wire_code_for(PaaError("not in the table")) == INTERNAL_ERROR
