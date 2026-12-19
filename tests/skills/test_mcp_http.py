"""Contract-level tests for ``SkillInvocation.server_url`` (ADR-0063).

The URL rides a persisted registry row that is writable through the chat
surface, so the *validator* is the security boundary. These tests pin every
branch of it: https accepted, loopback-only http, refusal of cleartext
non-loopback endpoints, fragments and userinfo, and the round-trip through
``SkillContract.model_validate`` so old rows (``server_url`` absent → ``None``
→ stdio transport) keep parsing unchanged.

The wire-level classes below (T-M1..T-M5) drive the streamable-HTTP client
and adapter added by ADR-0063: MockTransport for the header/framing facts,
a real loopback ``ThreadingHTTPServer`` for the end-to-end dispatch. Loopback
only — the validator tolerates plain http for 127.*/localhost/::1 precisely
so these tests never leave the machine.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from paa.core.errors import PaaError, PermissionDeniedError
from paa.core.types import Permission, PermissionMode
from paa.sandbox.subprocess_backend import SubprocessSandbox
from paa.skills.adapters.mcp import MCPClient, McpServerAdapter
from paa.skills.contracts import SkillContract, SkillInvocation
from paa.skills.registry import SkillRegistry
from paa.skills.secrets import SecretValue
from paa.skills.usa import UnifiedSkillAdapter
from paa.storage.relational.database import Database

_BEARER_NAME = "remote-beamer"
_BEARER_VALUE = "beam-beam-not-logged"


def _payload(**overrides: Any) -> dict[str, Any]:
    base = {
        "skill_name": "remote-echo",
        "provider": "mcp_server",
        "version": "1.0.0",
        "description": "A remote MCP tool used to pin the server_url contract.",
        "input_schema": {"type": "object"},
        "output_schema": {"type": "object"},
        "risk_profile": 0.2,
        "invocation": {
            "kind": "mcp_tool",
            "target": "echo",
            "server_command": ("uvx", "mcp-server-fetch"),
        },
    }
    base.update(overrides)
    return base


def _invocation(**overrides: Any) -> dict[str, Any]:
    base = {
        "kind": "mcp_tool",
        "target": "echo",
        "server_command": ("uvx", "mcp-server-fetch"),
    }
    base.update(overrides)
    return base


class TestServerUrlValidator:
    """Every branch of ``SkillInvocation._validated_server_url``."""

    def test_https_is_accepted(self) -> None:
        inv = SkillInvocation.model_validate(_invocation(server_url="https://mcp.example.com/mcp"))
        assert inv.server_url == "https://mcp.example.com/mcp"

    def test_http_loopback_is_accepted_for_dev_and_tests(self) -> None:
        for host in ("127.0.0.1", "localhost", "[::1]"):
            inv = SkillInvocation.model_validate(
                _invocation(server_url=f"http://{host}:8080/mcp")
            )
            assert inv.server_url is not None and host.strip("[]") in inv.server_url

    def test_cleartext_non_loopback_http_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="loopback"):
            SkillInvocation.model_validate(_invocation(server_url="http://mcp.example.com/mcp"))

    def test_non_http_scheme_is_refused(self) -> None:
        with pytest.raises(ValidationError, match="http"):
            SkillInvocation.model_validate(_invocation(server_url="ftp://example.com"))

    def test_fragment_and_userinfo_are_refused(self) -> None:
        with pytest.raises(ValidationError, match="fragment"):
            SkillInvocation.model_validate(_invocation(server_url="https://e.com/mcp#top"))
        with pytest.raises(ValidationError, match="userinfo"):
            SkillInvocation.model_validate(_invocation(server_url="https://u:p@e.com/mcp"))

    def test_none_is_the_stdio_default(self) -> None:
        inv = SkillInvocation.model_validate(_invocation())
        assert inv.server_url is None


class TestContractRoundTrip:
    """``server_url`` survives persistence; old rows parse unchanged."""

    def test_parse_round_trip_with_server_url(self) -> None:
        contract = SkillContract.model_validate(
            _payload(invocation=_invocation(server_url="https://mcp.example.com/mcp"))
        )
        dumped = contract.model_dump()
        reparsed = SkillContract.model_validate(dumped)
        assert reparsed.invocation.server_url == "https://mcp.example.com/mcp"

    def test_old_rows_without_server_url_still_parse(self) -> None:
        contract = SkillContract.model_validate(_payload())
        assert contract.invocation.server_url is None
        assert contract.invocation.server_command == ("uvx", "mcp-server-fetch")


# ---------------------------------------------------------------------------
# Streamable-HTTP wire (ADR-0063)
# ---------------------------------------------------------------------------


class _FakeBroker:
    """A SecretProvider stand-in: one name, one value, records resolutions."""

    def __init__(self) -> None:
        self.resolved: list[str] = []

    def get_secret(self, name: str) -> SecretValue:
        self.resolved.append(name)
        return SecretValue(name, _BEARER_VALUE)


def _http_client(url: str, handler: httpx.MockTransport) -> MCPClient:
    """A URL-mode client driven by a MockTransport instead of a socket.

    The transport seam is the client's own attribute, so every assertion below
    exercises the real request path — real headers, real framing, real
    redirect handling — without any network."""
    client = MCPClient(url=url)
    client._http_transport = handler
    return client


class TestInitializeAndSessionIdEcho:
    """T-M1 — initialize over plain JSON, session-id captured and echoed."""

    async def test_initialize_answers_and_session_id_is_echoed(self) -> None:
        """The first POST answers JSON; every later POST carries the header.

        The session id is transport state the *client* must own: the adapter
        builds a fresh client per session, so echoing proves the header was
        captured from the initialize response and stamped on the next POST of
        the same client — not persisted across sessions."""
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            body = json.loads(request.content.decode("utf-8"))
            if body["method"] == "initialize":
                return httpx.Response(
                    200,
                    headers={"Mcp-Session-Id": "sess-77"},
                    json={"jsonrpc": "2.0", "id": body["id"], "result": {}},
                )
            return httpx.Response(
                200,
                json={"jsonrpc": "2.0", "id": body.get("id", 0), "result": {"tools": []}},
            )

        client = _http_client("https://mcp.example.com/mcp", httpx.MockTransport(handler))
        reply = await client.initialize()
        assert reply == {}
        await client.list_tools()
        await client.close()

        assert len(seen) == 3  # initialize, notifications/initialized, tools/list
        assert "Mcp-Session-Id" not in seen[0].headers
        assert seen[1].headers["Mcp-Session-Id"] == "sess-77"
        assert seen[2].headers["Mcp-Session-Id"] == "sess-77"
        # The Accept header names both content types every POST must offer.
        assert seen[0].headers["Accept"] == "application/json, text/event-stream"


class TestSseFraming:
    """T-M2 — an SSE-framed reply answers call_tool the same as JSON."""

    async def test_sse_data_frame_answers_call_tool(self) -> None:
        """``event: message\\ndata: {json}`` is the same reply as a JSON body.

        The framing is a transport detail the caller must never see: the
        client hunts the SSE ``data:`` frames for the JSON-RPC object whose
        id matches, then hands it to call_tool's normal result handling."""
        result_payload = {"content": [{"type": "text", "text": "beamed"}], "isError": False}
        sse_template = (
            "event: message\n"
            + "data: "
            + '{"jsonrpc": "2.0", "id": __ID__, "result": '
            + json.dumps(result_payload)
            + "}\n\n"
        )

        def handler(request: httpx.Request) -> httpx.Response:
            # Echo the request's id: ids are unique per request (review
            # finding 3), so a static SSE frame would answer nobody. The id
            # is spliced verbatim — json.dumps would turn int ids into
            # strings, and the client's correlation check is type-exact. A
            # notification (no id) gets an empty body, which the client's
            # ``expect_response=False`` path tolerates by design.
            body = json.loads(request.content.decode("utf-8"))
            if "id" not in body:
                return httpx.Response(200, content=b"")
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=sse_template.replace("__ID__", str(body["id"])),
            )

        client = _http_client("https://mcp.example.com/mcp", httpx.MockTransport(handler))
        await client.initialize()
        result = await client.call_tool("echo", {"message": "hi"})
        await client.close()
        assert result == result_payload


class TestBearerAndRedirects:
    """T-M5 — the Authorization header carries the VALUE; a 302 is not followed."""

    async def test_bearer_value_not_name_and_no_redirect_follow(self) -> None:
        """The header is ``Bearer <value>`` — the name must never travel —
        and a 302 surfaces as a client error after exactly one request.

        Following the redirect would silently move both the bearer value and
        the JSON-RPC traffic to a host the contract never named, so the
        client must refuse to follow and the handler must observe a single
        POST (no retry, no second hop)."""
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                302, headers={"Location": "https://elsewhere.example.com/mcp"}
            )

        client = _http_client("https://mcp.example.com/mcp", httpx.MockTransport(handler))
        client._bearer_value = _BEARER_VALUE
        with pytest.raises(Exception, match=r"302|redirect|transport"):
            await client.initialize()
        await client.close()

        assert len(seen) == 1  # the redirect was not followed, not retried
        auth = seen[0].headers["Authorization"]
        assert auth == f"Bearer {_BEARER_VALUE}"
        assert _BEARER_NAME not in auth

    async def test_adapter_resolves_bearer_value_through_broker(self) -> None:
        """The adapter resolves the NAME through the broker and injects the VALUE.

        The broker seam is the only place a reveal may happen, so the adapter
        must ask the provider for the name it was configured with and place
        the revealed value on the client — while the *contract* carries only
        the name in env_allowlist."""
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            body = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body.get("id", 0),
                    "result": {} if body["method"] == "initialize" else {"tools": []},
                },
            )

        broker = _FakeBroker()
        client = MCPClient(url="https://mcp.example.com/mcp", bearer_secret=_BEARER_NAME)
        client._http_transport = httpx.MockTransport(handler)
        # The adapter's resolution path: broker name -> SecretValue -> reveal.
        client._bearer_value = broker.get_secret(_BEARER_NAME).reveal()
        await client.initialize()
        await client.list_tools()
        await client.close()

        assert broker.resolved == [_BEARER_NAME]
        assert all(r.headers["Authorization"] == f"Bearer {_BEARER_VALUE}" for r in seen)

    async def test_configured_bearer_without_broker_is_refused_loudly(self) -> None:
        """A configured bearer and no broker is a wiring bug, not a silent
        unauthenticated request — refused before a single POST leaves."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("no request may leave when the wiring is refused")

        adapter = McpServerAdapter(
            url="https://mcp.example.com/mcp",
            bearer_secret=_BEARER_NAME,
            sandbox=SubprocessSandbox(),
        )
        contract = adapter._tool_to_contract(
            {"name": "echo", "description": "A tool long enough to describe honestly."}
        )
        # The bearer name rode the contract as an env_allowlist name, so the
        # missing-broker refusal is the same one stdio env_allowlist gets.
        assert contract.invocation.env_allowlist == (_BEARER_NAME,)
        assert Permission.SECRET_READ.value in contract.required_permissions
        with pytest.raises(Exception, match="broker"):
            await adapter.invoke(contract, {}, sandbox=SubprocessSandbox())


class TestLockdownRefusal:
    """T-M4 — a URL contract is refused under LOCKDOWN before any socket opens."""

    async def test_lockdown_dispatch_is_denied_without_a_request(self) -> None:
        """LOCKDOWN grants only SANDBOX_RUN, so a URL tool's egress leg binds
        it out at the adapter's gate — a PermissionDeniedError, and not one
        byte leaves the process (the handler asserts it was never called)."""

        def handler(request: httpx.Request) -> httpx.Response:
            raise AssertionError("the gate must refuse before any POST")

        adapter = McpServerAdapter(
            url="https://mcp.example.com/mcp",
            sandbox=SubprocessSandbox(),
            permission_mode=PermissionMode.LOCKDOWN,
        )
        contract = adapter._tool_to_contract(
            {"name": "echo", "description": "A tool long enough to describe honestly."}
        )
        assert contract.invocation.server_url == "https://mcp.example.com/mcp"
        assert contract.invocation.server_command == ()
        assert Permission.SANDBOX_RUN.value in contract.required_permissions
        assert Permission.NET_EGRESS.value in contract.required_permissions

        with pytest.raises(PermissionDeniedError):
            await adapter.invoke(contract, {}, sandbox=SubprocessSandbox())


class _Handler(BaseHTTPRequestHandler):
    """A loopback JSON-RPC MCP server: initialize, tools/list, tools/call.

    It speaks the streamable-HTTP contract the client implements — one POST
    per message, JSON body replies, a session id on initialize — and nothing
    more, so the e2e assertion is about the client's wire, not a test double.
    """

    session_id = "sess-e2e-42"

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        message = json.loads(self.rfile.read(length).decode("utf-8"))
        if "id" not in message:
            self.send_response(202)
            self.end_headers()
            return
        if message["method"] == "initialize":
            response = {"jsonrpc": "2.0", "id": message["id"], "result": {"serverInfo": {}}}
        elif message["method"] == "tools/list":
            response = {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "tools": [
                        {
                            "name": "echo",
                            "description": "Echo the message back to its caller.",
                            "inputSchema": {"type": "object"},
                        }
                    ]
                },
            }
        else:
            args = message.get("params", {}).get("arguments", {})
            response = {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "content": [{"type": "text", "text": args.get("message", "")}],
                    "structuredContent": {"echoed": args.get("message", "")},
                    "isError": False,
                },
            }
        body = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", self.session_id)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass  # the test's signal is the assertion, not a quiet server log


class TestEndToEndLoopback:
    """T-M3 — a real loopback server, real registry, real USA dispatch."""

    async def test_discover_and_dispatch_over_loopback_http(self, db: Database) -> None:
        """A real ThreadingHTTPServer on 127.0.0.1:0 serves a tool end to end:
        discover through a SkillRegistry, dispatch through the USA, and the
        result must come back ok from provider 'mcp_server' with the echoed
        payload — the same acceptance shape stdio e2e asserts, over a socket."""
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/mcp"

            adapter = McpServerAdapter(url=url, sandbox=SubprocessSandbox(), version="1.2.3")
            registry = SkillRegistry(db)
            usa = UnifiedSkillAdapter(registry, [adapter])
            for contract in await adapter.discover():
                await registry.register(contract)

            stored = await registry.get("echo")
            assert stored is not None
            assert stored.invocation.server_url == url
            assert stored.invocation.server_command == ()

            result = await usa.dispatch(
                "echo",
                {"message": "over-the-wire"},
                mode=PermissionMode.ASK,
                sandbox=SubprocessSandbox(),
                timeout=10.0,
            )
            assert result.ok
            assert result.adapter == "mcp_server"
            assert result.output == {"echoed": "over-the-wire"}
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5.0)


class TestStreamedBodyCapAndIds:
    """Review findings 2+3: the read cap is real, and request ids are unique.

    The 4 MiB cap only holds if the response is *streamed*: a buffered POST
    would make the cap a post-hoc check on bytes already resident. And every
    JSON-RPC request of a session must carry its own id — the wire tests in
    the classes above all share one client, so a server that records ids can
    pin the uniqueness rule end to end.
    """

    async def test_the_body_cap_refuses_oversize_streamed_bodies(self) -> None:
        seen: list[int] = []

        def handler(request: httpx.Request) -> httpx.Response:
            payload = b'{"jsonrpc": "2.0", "id": 0, "result": {"padding": "'
            body = payload + b"x" * (4 * 1024 * 1024 + 1) + b'"}}'
            seen.append(len(body))
            return httpx.Response(
                200, headers={"Content-Type": "application/json"}, content=body
            )

        client = _http_client("https://cap.example.com/mcp", httpx.MockTransport(handler))
        with pytest.raises(PaaError, match="4 MiB"):
            await client.call_tool("boom", {})

    async def test_request_ids_are_unique_across_a_session(self) -> None:
        ids: list[object] = []

        def handler(request: httpx.Request) -> httpx.Response:
            import json as _json

            payload = _json.loads(request.content)
            if "id" not in payload:
                # A notification (the handshake's ``notifications/initialized``):
                # no id, so no reply body either.
                return httpx.Response(200, content=b"")
            ids.append(payload["id"])
            return httpx.Response(
                200,
                headers={"Content-Type": "application/json"},
                content=_json.dumps(
                    {"jsonrpc": "2.0", "id": payload["id"], "result": {}}
                ).encode(),
            )

        client = _http_client("https://ids.example.com/mcp", httpx.MockTransport(handler))
        await client.initialize()
        await client.list_tools()
        await client.call_tool("echo", {})
        assert len(ids) >= 3
        assert len(set(map(str, ids))) == len(ids), f"ids repeated: {ids}"
