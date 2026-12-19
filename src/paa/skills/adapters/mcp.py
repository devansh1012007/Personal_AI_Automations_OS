"""An embedded MCP client — ``provider='mcp_server'``.

This is the "self-hosted MCP server to MCP" half of the user's request: the
runtime speaks the Model Context Protocol (JSON-RPC 2.0 over stdio) to a server
it spawns **under a sandbox session** (C5.3), discovers that server's tools, and
exposes each as a :class:`~paa.skills.contracts.SkillContract`.

Containment, honestly
---------------------
The server child is spawned through :meth:`paa.sandbox.base.Sandbox.open` and
speaks over the resulting :class:`~paa.sandbox.base.SandboxSession`:

* the child environment is the :class:`~paa.sandbox.base.SandboxSpec` **explicit
  allowlist** plus the backend's bootstrap set — the host environment is never
  inherited, so an ambient ``ANTHROPIC_API_KEY`` in the parent's ``os.environ``
  cannot reach the server process;
* the child's cwd is the session's resolved workspace jail, a fresh scratch
  directory per session unless the caller supplies one;
* the resource envelope (memory ceiling, CPU share) is whatever the chosen
  backend enforces, and the containment level is the backend's own honest
  :class:`~paa.sandbox.base.IsolationLevel` — a ``SubprocessSandbox`` is
  ``PROCESS`` (same kernel, same user: it stops runaway resources and
  accidental writes outside the workspace, not a hostile syscall), a Docker
  backend would be ``NAMESPACE``;
* teardown is the session's whole-**tree** kill, so an MCP server that spawned
  helper processes leaves no orphan behind.

A backend that cannot open a duplex session (the dry-run backend, Docker and
WSL today) refuses at ``open()`` with a :class:`~paa.core.errors.SandboxError`
naming itself; that refusal propagates — a containment failure is not a
workload failure, and collapsing the two would hide it.

The adapter refuses to run without a sandbox at all (the
:class:`~paa.skills.adapters.claw_hub.ClawHubAdapter` rule): an MCP server is
out-of-process code, and the bare ``create_subprocess_exec`` spawn this module
used to perform — ambient environment inherited, no jail, no ceiling, no tree
kill — was the audit's #1 trust gap. There is no unsandboxed path left to
label, because there is no unsandboxed path.

Policy at the boundary
-----------------------
Every tool crosses the deterministic intersection ``manifest ∩ mandate ∩
policy`` before it can run — the same house gate :mod:`paa.mcp.server` applies
to its own tools and :mod:`paa.skills.usa` applies to skill dispatch:

* **manifest** — each discovered tool's contract declares
  ``required_permissions`` (``PERM_SANDBOX_RUN`` because the tool spawns a
  sandboxed child, ``PERM_NET_EGRESS`` because an MCP server process can reach
  out of process);
* **mandate** — a constructor seam (``mandate_permissions``), ``None`` imposing
  no constraint, tighten-only when present;
* **policy** — the active :class:`~paa.core.types.PermissionMode`'s grants.

A tool that does not survive the intersection is **not exposed** by
:meth:`McpServerAdapter.discover`, and a contract that reaches
:meth:`McpServerAdapter.invoke` anyway (registered under an older policy,
dispatched by a caller that skipped discovery) is refused **before the server
child is ever spawned**: the gate raises
:class:`~paa.core.errors.PermissionDeniedError`, and the refusal is journalled
as a ``TOOL_CALL_DENIED`` ledger row through the coder's
:class:`~paa.coder.journal.LedgerToolJournal` — proof the tool never executed.
When a ledger is bound, every call is journalled in the ADR-0046 order
(``PROPOSED`` before the gate and any effect; ``DENIED`` / ``COMPLETED`` /
``FAILED`` after), so a crash, timeout or cancel mid-call leaves a row the
recovery sweep classifies as an outcome, never as an unknown to repeat.

Transport
---------
MCP frames JSON-RPC messages over stdio in one of two ways, and servers in the
wild use both:

* **newline-delimited JSON** — one compact JSON object per line;
* **``Content-Length`` headers** — an LSP-style header block, a blank line, then
  exactly that many bytes of body.

:class:`MCPClient` **autodetects the framing per message on read** (a line that
begins ``Content-Length:`` switches that message to header framing; anything else
is treated as a whole-line JSON object), so a server may even mix the two. The
write framing is chosen once at construction because the *first* thing we send —
``initialize`` — precedes any reply we could learn the framing from.

The session's :meth:`~paa.sandbox.base.SandboxSession.read` hands back raw
chunks, not lines — the sandbox transports bytes and line framing is the
caller's business — so the client reassembles messages itself, preserving the
autodetect above across chunk boundaries (a body may span chunks; several
messages may share one).

Robustness is the point
-----------------------
A subprocess speaking a line protocol fails in specific, distinct ways, and each
must be handled as its own path rather than collapsed into a generic "error":

* **server crash mid-request** — stdout hits EOF; the read loop fails every
  in-flight request with :class:`ConnectionError` so an awaiting call unblocks
  immediately instead of waiting out its timeout;
* **malformed JSON line** — logged and skipped; one bad line must not kill the
  read loop and orphan every other pending request;
* **response with an unknown id** — logged and dropped; a reply we never asked
  for cannot resolve a request and must not raise;
* **request timeout** — the pending entry is abandoned and :class:`TimeoutError`
  is raised, distinct from a crash because the remedy differs (retry vs. respawn).

Correlation is by JSON-RPC ``id`` through a pending-futures table, so replies may
arrive out of order — which, over a duplex pipe with an async server, they will.

The session's own wall clock is deliberately not armed (``timeout_seconds=None``
by default): a session's silence is not idleness — an MCP server legitimately
waits between requests — so the per-call JSON-RPC budget is the real clock on
each exchange, and the session's memory ceiling and tree-kill hold the line
while it waits. Callers that want a lifetime budget pass one.

Stderr, honestly: the session contract carries no ``read_stderr`` — the backend
captures it in the background (so a chatty child cannot wedge on a full pipe)
and reports it in the final :class:`~paa.sandbox.base.SandboxResult` that
``close()`` returns. This client follows that contract: stderr is a teardown
fact, not a stream it can consume.

HTTP transport (ADR-0063)
-------------------------
The same client/adapter also speaks MCP **streamable-HTTP** (ADR-0063): each
JSON-RPC message is its own ``POST`` to the server URL, the reply is either a
``application/json`` body or a ``text/event-stream`` whose ``data:`` frames
carry JSON-RPC objects (the SSE framing is a *transport* detail, not a stream
the client keeps open). The facts that shape this half:

* **no GET stream, no server-initiated requests** — the plugins plan §7B
  decision: this runtime is the sole initiator, so a client-side GET stream
  would exist only to receive requests this client refuses to service anyway.
  Only the POST reply stream is read, and it ends when the matching response
  arrives;
* **session-id echo** — a server may answer ``initialize`` with an
  ``Mcp-Session-Id`` header; the client captures it and echoes it on every
  later POST of that session, exactly once per session lifetime;
* **https-only, loopback excepted** — :class:`SkillInvocation.server_url`
  enforces it at the contract boundary (cleartext is a dev/tests affordance
  for ``127.*`` / ``localhost`` / ``::1`` only), because the URL rides a
  persisted registry row writable through the chat surface;
* **bearer resolved host-side** — the client stores the secret *name*
  (informational only); the adapter resolves the *value* through the bound
  secret broker once per session and hands it to the client as an internal
  kwarg that exists only for the duration of the HTTP call. The name is never
  a credential; the value is never logged;
* **remote code is still gated** — an HTTP tool executes *outside* sandbox
  containment by construction (no local child exists to contain), which is
  exactly why the manifest leg still demands ``PERM_NET_EGRESS``
  (ADR-0063) and the sandbox refusal surface is unchanged: a sandbox must be
  bound (dispatch refuses without one, uniformly with stdio), but in URL mode
  it is never *opened* — no child, no workspace jail, no env allowlist.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import shutil
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import structlog

from paa.coder.journal import (
    LedgerToolJournal,
    args_preview_redacted,
    args_sha256_of,
)
from paa.coder.loop import ToolCtx
from paa.core.errors import PaaError, PermissionDeniedError, SandboxError, SkillContractError
from paa.core.types import Permission, PermissionMode
from paa.ledger.events import canonical_json
from paa.sandbox.base import SandboxSpec
from paa.skills.adapters.base import SkillAdapter, SkillResult
from paa.skills.contracts import SkillContract, SkillInvocation

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from paa.ledger.store import LedgerStore
    from paa.sandbox.base import Sandbox, SandboxResult, SandboxSession
    from paa.skills.adapters.base import SecretProvider

__all__ = ["MCPClient", "McpServerAdapter"]

log = structlog.get_logger(__name__)

_PROTOCOL_VERSION = "2024-11-05"
_CLIENT_INFO = {"name": "paa-usa", "version": "4.1.0"}
_DEFAULT_TIMEOUT = 10.0
_INVALID_NAME_CHARS = re.compile(r"[^a-z0-9_.\-]+")

#: Ledger refusal reasons are bounded, exactly as the MCP server bounds its own.
_MAX_REASON_CHARS = 200

#: Upper bound on ``tools/list`` pages one discovery follows. A server that
#: always returns a fresh ``nextCursor`` must not turn discovery into an
#: unbounded loop; a real catalogue never needs anywhere near this many pages.
_MAX_TOOL_PAGES = 100

#: Upper bound on a ``Content-Length`` body (4 MiB). A header above the cap is
#: refused like a malformed one: honouring it would park the read state machine
#: in ``_CL_AWAITING_BODY`` forever (every in-flight call times out) while the
#: host-side buffer grows without limit as the server keeps streaming.
_MAX_CONTENT_LENGTH = 4 * 1024 * 1024

#: Upper bound on one HTTP response body (4 MiB) — the same figure the stdio
#: side caps a ``Content-Length`` body at. A response stream larger than this
#: is refused rather than buffered: the reply to a single JSON-RPC message has
#: no honest reason to approach it, and an unbounded read would let a hostile
#: or broken server pin host memory on every call.
_MAX_HTTP_BODY = 4 * 1024 * 1024

#: Read-side framing states. ``None`` (line mode) means the next complete line
#: is a payload unless it opens a ``Content-Length`` header block; the other two
#: states are *inside* such a block, held open across chunk boundaries by
#: :meth:`MCPClient._next_payload` until the body's bytes arrive.
_CL_DRAINING_HEADERS = "headers"
_CL_AWAITING_BODY = "body"


class MCPClient:
    """A JSON-RPC 2.0 client over a contained duplex session to one MCP server.

    Owns the :class:`~paa.sandbox.base.SandboxSession` and a single background
    read task. Requests are sent with monotonically increasing integer ids and
    resolved by :meth:`call` through a futures table, so the client is safe to
    drive concurrently. There is no unsandboxed spawn: :meth:`start` requires
    the containment backend, and the child is its session's — env allowlist,
    workspace jail, resource envelope, whole-tree kill on close.

    HTTP transport (ADR-0063): constructed with ``url`` instead of
    ``command``, the same handshake/list/call methods run over MCP
    streamable-HTTP — one ``POST`` per JSON-RPC message — instead of a spawned
    child, and the sandbox is never opened. Exactly one of ``command`` /
    ``url`` must be given: the two transports share the id/futures machinery
    but not the wire.
    """

    def __init__(
        self,
        command: Sequence[str] | None = None,
        *,
        url: str | None = None,
        bearer_secret: str | None = None,
        write_framing: str = "line",
    ) -> None:
        if write_framing not in ("line", "content-length"):
            raise ValueError(
                f"write_framing must be 'line' or 'content-length', got {write_framing!r}"
            )
        if (command is None) == (url is None):
            raise PaaError(
                "MCPClient needs exactly one of command (stdio) or url (HTTP), "
                f"got command={command!r} url={url!r}"
            )
        self._command = tuple(command) if command is not None else None
        #: The MCP streamable-HTTP endpoint, or ``None`` in stdio mode. The
        #: URL itself is policy-checked upstream (SkillInvocation.server_url);
        #: this client is the dumb wire.
        self._url = url
        #: The *name* of the bearer secret — informational only, never a
        #: credential. The adapter resolves the value through the bound
        #: secret broker and passes it via ``bearer_value``; it exists only
        #: for the duration of each HTTP call and is never logged.
        self._bearer_secret = bearer_secret
        self._bearer_value: str | None = None
        #: ``Mcp-Session-Id`` captured from the ``initialize`` response and
        #: echoed on every later POST of this client's lifetime — one
        #: logical session per client, no re-binding.
        self._session_id: str | None = None
        #: The per-call JSON-RPC budget the adapter armed for this session —
        #: ``None`` means the :data:`_DEFAULT_TIMEOUT` default. Kept here so
        #: every HTTP exchange (handshake included) runs under the caller's
        #: one clock, the same contract the stdio ``call`` honours.
        self._call_timeout: float | None = None
        self._write_framing = write_framing
        self._session: SandboxSession | None = None
        #: The root child's PID, captured at open and kept after teardown: the
        #: callers that most need it are the post-mortem ones ("is anything
        #: from that tree still running?"), and the session reference is
        #: dropped on close.
        self._pid: int | None = None
        self._workspace: Path | None = None
        self._owns_workspace = False
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._closed = False
        #: Read-side reassembly state: the not-yet-complete bytes, plus the
        #: ``Content-Length`` block state when a header block is mid-flight.
        self._buffer = bytearray()
        self._cl_state: str | None = None
        self._cl_length = 0

    # -- lifecycle ---------------------------------------------------------

    async def start(
        self,
        sandbox: Sandbox,
        *,
        workspace: Path | str | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float | None = None,
        memory_mb: int = 256,
        cpu_cores: float = 0.5,
        allow_network: bool = False,
    ) -> None:
        """Open the server child as a contained duplex session and start reading.

        The :class:`SandboxSpec` is built here from the server definition: the
        command is argv (never a shell string), the workspace is the child's
        cwd jail — a fresh scratch directory the client owns and removes on
        close, unless the caller supplies one (then the caller owns it) — and
        ``env`` is the **explicit allowlist** merged over the backend's
        bootstrap set by :func:`~paa.sandbox.base.build_child_env`, never a
        copy of ``os.environ``. It is not a secret channel: the
        value-never-leaks invariant (:mod:`paa.skills.secrets`) forbids the
        child's environment as a delivery channel for credentials, and the
        adapter places no secret material in ``env`` at all — see
        :meth:`McpServerAdapter._invocation_env`.

        ``timeout_seconds`` is the session's **lifetime** wall clock and
        defaults to ``None`` (no deadline): an MCP server legitimately waits
        between requests, so the per-call budget on :meth:`call` is the real
        clock on each exchange. The memory ceiling and the tree-kill on close
        hold the line regardless.

        :raises paa.core.errors.SandboxError: the backend refused the session
            (it cannot deliver a duplex child) or could not start the process —
            a containment failure, kept distinct from a workload failure.
        """
        if self._session is not None or self._closed:
            raise RuntimeError("MCP client session was already started or closed")
        if self._url is not None:
            # The HTTP transport has no child to contain: a start() here would
            # silently be a no-op that callers mistake for a live session.
            # Refuse loudly instead — the adapter's HTTP path never calls it.
            raise RuntimeError("MCP HTTP client needs no start; use call/notify directly")

        if workspace is None:
            ws = Path(tempfile.mkdtemp(prefix="paa-mcp-"))
            self._owns_workspace = True
        else:
            ws = Path(workspace)
        self._workspace = ws

        spec = SandboxSpec(
            command=self._command,
            workspace_path=ws,
            env=dict(env) if env else {},
            timeout_seconds=timeout_seconds,
            memory_mb=memory_mb,
            cpu_cores=cpu_cores,
            allow_network=allow_network,
        )
        try:
            self._session = await sandbox.open(spec)
        except BaseException:
            # A failed open leaves the scratch directory (and nothing else)
            # behind — clean it up before letting the containment failure
            # propagate as itself, not as a workload failure.
            if self._owns_workspace:
                _cleanup(ws)
                self._owns_workspace = False
            raise
        assert self._session is not None
        self._pid = self._session.pid
        self._reader_task = asyncio.create_task(self._read_loop())
        assert self._command is not None  # start() is stdio-only; URL mode refuses above
        log.debug("skills.mcp.started", command=self._command[0])

    @property
    def workspace(self) -> Path | None:
        """The session's workspace jail, or ``None`` before :meth:`start`."""
        return self._workspace

    @property
    def pid(self) -> int | None:
        """The session's root child PID, or ``None`` before :meth:`start`.

        Kept readable after teardown, deliberately — the orphan check ("is
        anything from that tree still running?") runs after the kill.
        """
        return self._pid

    async def close(self) -> SandboxResult | None:
        """Tear the session down — whole-tree kill — and fail pending calls.

        Idempotent. The session's final
        :class:`~paa.sandbox.base.SandboxResult` is returned (``None`` if no
        session was ever established): it carries the backend's own
        classification of how the tree ended — ``killed_reason="closed"`` when
        the caller closed a live tree, the exit code when the root died on its
        own — which is the fact a caller journals or logs, not a guess. An
        owned scratch workspace is removed with it.

        Pending calls are failed with :class:`ConnectionError` after the
        teardown so an awaiting caller unblocks rather than waiting out their
        own timeout.

        In URL mode there is no child to kill: closing just fails the pending
        futures (the per-POST transports close with their own responses) and
        still returns ``None``.
        """
        self._closed = True
        if self._reader_task is not None:
            self._reader_task.cancel()
            # The task may end via cancellation or a pipe error; either way it is
            # already being torn down, so swallow whatever it raises on join.
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader_task
            self._reader_task = None
        result: SandboxResult | None = None
        if self._session is not None:
            session, self._session = self._session, None
            result = await session.close()
        if self._owns_workspace and self._workspace is not None:
            _cleanup(self._workspace)
            self._owns_workspace = False
        self._fail_pending(ConnectionError("MCP client closed"))
        return result

    # -- read side ---------------------------------------------------------

    async def _read_loop(self) -> None:
        assert self._session is not None
        session = self._session
        try:
            while True:
                chunk = await session.read()
                if not chunk:
                    break  # EOF: the server exited (crash or clean shutdown)
                self._buffer += chunk
                # One chunk may hold several messages, or half of one; keep
                # popping until the buffer holds no complete message.
                while (payload := self._next_payload()) is not None:
                    self._dispatch(payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a dead session must not escape and orphan callers
            log.warning("skills.mcp.read_loop_error", error=str(exc))
        finally:
            # Whatever ended the loop, no further replies are coming: unblock
            # every awaiting caller rather than let them wait out their timeouts.
            self._fail_pending(ConnectionError("MCP server stream closed"))

    def _next_payload(self) -> str | None:
        """Pop one complete wire message off the read buffer.

        Returns ``None`` when the buffer holds no complete message yet (the
        caller waits for more chunks), the message text otherwise. Blank lines
        are skipped; a ``Content-Length`` header line switches this message to
        header framing — the remaining header lines are drained, the blank
        separator line is consumed, then exactly ``Content-Length`` bytes of
        body are collected, across chunk boundaries if the body spans them.
        """
        while True:
            if self._cl_state == _CL_AWAITING_BODY:
                if len(self._buffer) < self._cl_length:
                    return None
                needed = self._cl_length
                body = bytes(self._buffer[:needed])
                del self._buffer[:needed]
                self._cl_state = None
                return body.decode("utf-8", errors="replace")

            newline = self._buffer.find(b"\n")
            if newline < 0:
                return None
            line = bytes(self._buffer[:newline])
            del self._buffer[: newline + 1]
            header = line.decode("utf-8", errors="replace").strip()

            if not header:
                if self._cl_state == _CL_DRAINING_HEADERS:
                    # The blank separator line: the body follows.
                    self._cl_state = _CL_AWAITING_BODY
                continue

            if self._cl_state == _CL_DRAINING_HEADERS:
                # A further header line — consumed and ignored, exactly the
                # drain the stream-based reader performed before the session.
                continue

            if header.lower().startswith("content-length:"):
                try:
                    length = int(header.split(":", 1)[1].strip())
                except (IndexError, ValueError):
                    length = -1
                if length < 0 or length > _MAX_CONTENT_LENGTH:
                    log.warning(
                        "skills.mcp.bad_content_length",
                        header=header,
                        cap=_MAX_CONTENT_LENGTH,
                    )
                    # Same treatment the stream-based reader gave a bad header:
                    # hand the dispatcher an unparsable payload so the
                    # malformed-line path skips it and the loop lives on. The
                    # framing state stays line mode, so the reader resyncs on
                    # the next line-framed message instead of parking in
                    # AWAITING_BODY behind a body that will never arrive.
                    return ""
                self._cl_length = length
                self._cl_state = _CL_DRAINING_HEADERS
                continue

            # Line framing: the whole line is one JSON object.
            return header

    def _dispatch(self, payload: str) -> None:
        """Route one raw message to its pending future, or drop it."""
        try:
            message = json.loads(payload)
        except json.JSONDecodeError:
            # Malformed line: skip it. Killing the loop here would orphan every
            # other in-flight request over a single bad frame.
            log.warning("skills.mcp.malformed_json", preview=payload[:120])
            return
        if not isinstance(message, dict):
            log.warning("skills.mcp.non_object_message")
            return

        message_id = message.get("id")
        if message_id is None:
            # A notification or a server-initiated request. This client does not
            # service server requests; ignore rather than misroute.
            return
        future = self._pending.pop(message_id, None)
        if future is None:
            # A reply to a request we never sent (or already timed out on).
            log.warning("skills.mcp.unknown_response_id", id=message_id)
            return
        if not future.done():
            future.set_result(message)

    def _fail_pending(self, exc: Exception) -> None:
        self._closed = True
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    # -- write side --------------------------------------------------------

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float = _DEFAULT_TIMEOUT,  # noqa: ASYNC109 - JSON-RPC per-call budget
    ) -> dict[str, Any]:
        """Send a request and await its correlated reply.

        :raises ConnectionError: the client is not running, the pipe is broken,
            or the server exited before replying (HTTP: the endpoint refused,
            answered non-2xx, or the body never matched the request id).
        :raises TimeoutError: no reply arrived within ``timeout`` seconds. The
            pending slot is abandoned so a late reply is treated as an unknown id
            rather than resolving a caller that has already given up.
        """
        if self._url is not None:
            # Same uniqueness rule as the stdio branch below: every request
            # of a session carries its own id, so a deduping or logging server
            # never sees two requests share one id.
            message_id = self._next_id
            self._next_id += 1
            return await self._http_call(
                {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}},
                expect_response=True,
            )  # type: ignore[return-value]
        if self._closed or self._session is None:
            raise ConnectionError("MCP client is not running")

        message_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[message_id] = future
        try:
            await self._send(
                {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}}
            )
            return await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError:
            # ``wait_for`` cancelled the future before raising: drop the entry
            # so a late reply is an unknown id, not a resolution of a caller
            # that has already given up.
            self._pending.pop(message_id, None)
            raise TimeoutError(f"MCP request {method!r} timed out after {timeout}s") from None
        finally:
            # A failed ``_send`` (broken pipe) or a caller cancelled mid-exchange
            # must not leak a dead entry the success path would never clean (the
            # dispatcher pops its own slot on resolution): drop the future unless
            # a reply actually resolved it.
            if not future.done() or future.cancelled():
                self._pending.pop(message_id, None)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a JSON-RPC notification (no id, no reply expected)."""
        if self._url is not None:
            # A notification has no id to correlate: the POST's 2xx (with any
            # body) is the whole exchange, exactly the spec's "server MAY
            # return 202". ``expect_response=False`` also tolerates a server
            # that answers with an empty body.
            await self._http_call(
                {"jsonrpc": "2.0", "method": method, "params": params or {}},
                expect_response=False,
            )
            return
        await self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    # -- HTTP transport (ADR-0063) -------------------------------------------

    async def _http_call(
        self,
        payload: dict[str, Any],
        *,
        expect_response: bool,
    ) -> dict[str, Any] | None:
        """One MCP streamable-HTTP exchange: POST ``payload``, find its reply.

        Each call builds and closes its own :class:`httpx.AsyncClient` — a
        session is a handful of POSTs per adapter operation, so pooling buys
        nothing and a per-call client guarantees no connection (and no bearer
        header) outlives the exchange. Redirects are refused
        (``follow_redirects=False``): a 3xx would silently move the bearer
        value and the JSON-RPC traffic to a host the contract never named, so
        it must surface as an error, not be followed.

        The reply hunt: ``application/json`` bodies are one JSON-RPC object;
        ``text/event-stream`` bodies are scanned for ``data:`` frames, each
        parsed, and the first JSON-RPC object whose ``id`` matches the request
        (or any id-less ``error`` object for a failed correlation) is the
        answer. A server that frames its replies in SSE is answered the same
        as one that does not — the framing is a transport detail. The read is
        capped at :data:`_MAX_HTTP_BODY` bytes.

        :raises PaaError: non-2xx status (the endpoint itself spoke, and
            what it said is "no").
        :raises ConnectionError: transport-level failure (DNS, refused, TLS,
            redirect — anything httpx could not or would not complete).
        :raises TimeoutError: no matching reply within ``timeout`` seconds —
            the same per-call budget the stdio side arms.
        """
        assert self._url is not None
        headers: dict[str, str] = {"Accept": "application/json, text/event-stream"}
        if self._bearer_value is not None:
            # The VALUE, resolved by the adapter from the broker, never the
            # name; it exists for this call only and is not logged.
            headers["Authorization"] = f"Bearer {self._bearer_value}"
        if self._session_id is not None:
            headers["Mcp-Session-Id"] = self._session_id

        request_id = payload.get("id")
        effective_timeout = _DEFAULT_TIMEOUT if self._call_timeout is None else self._call_timeout
        try:
            # The same per-call budget the stdio side arms via ``wait_for``:
            # an endpoint that accepts the connection but never finishes its
            # reply stream must cost the caller their budget, not hang the
            # dispatch on httpx's own defaults.
            #
            # ``stream`` — not ``post``: a plain POST buffers the entire
            # response inside httpx before returning, which would make the
            # incremental 4 MiB read cap in ``_http_json_messages`` a
            # post-hoc check on bytes already resident. Streaming makes the
            # cap real: the read is cut the moment the cap is crossed.
            async with httpx.AsyncClient(
                transport=self._http_transport,
                follow_redirects=False,
                timeout=effective_timeout,
            ) as client, client.stream(
                "POST", self._url, json=payload, headers=headers
            ) as response:
                session_header = response.headers.get("mcp-session-id")
                if session_header:
                    # Capture once per client (== per MCP session): every later
                    # POST of this session echoes it.
                    self._session_id = session_header
                if response.status_code // 100 != 2:
                    body_excerpt = (await response.aread())[:200]
                    raise PaaError(
                        f"MCP HTTP endpoint answered {response.status_code}",
                        url=self._url,
                        status=response.status_code,
                        body_excerpt=body_excerpt.decode("utf-8", "replace"),
                    )
                messages = await self._http_json_messages(response)

                if not expect_response:
                    # A notification: a 2xx is success even with no (or a
                    # non-matching) body. Best effort: if a body did arrive
                    # and it is a JSON-RPC error object, surface it rather
                    # than swallowing it.
                    for message in messages:
                        _raise_on_rpc_error(
                            message, str(payload.get("method", "notification"))
                        )
                    return None

                for message in messages:
                    if message.get("id") == request_id:
                        _raise_on_rpc_error(message, str(payload.get("method", "request")))
                        return message
                # A 2xx whose body never answered *this* request is
                # indistinguishable from the server hanging up mid-exchange:
                # fail as a connection failure, not a timeout the caller
                # might retry into the same void.
                raise ConnectionError(
                    f"MCP HTTP response never answered request id {request_id!r}"
                )
        except TimeoutError:
            raise TimeoutError(
                f"MCP HTTP request timed out after {effective_timeout}s"
            ) from None
        except httpx.HTTPError as exc:
            raise ConnectionError(f"MCP HTTP transport failed: {exc}") from exc

    async def _http_json_messages(self, response: httpx.Response) -> list[dict[str, Any]]:
        """Every JSON-RPC object in one response body, JSON or SSE framed.

        The body cap is enforced on the accumulated bytes of ``aiter_bytes`` —
        the *async* iterator, which streams incrementally so the cap cuts the
        read the moment it is crossed rather than after the bytes are resident
        (the sync ``iter_bytes`` would either buffer through a sync/async seam
        or raise on an async-only stream). SSE parsing is line-based:
        ``data:`` lines accumulate until a blank line dispatches them as one
        event's data (the spec's framing); ``event:`` and comment lines are
        ignored. Malformed JSON in a frame is skipped — one bad frame must
        not kill the exchange, the same leniency the stdio read loop gives a
        malformed line.
        """
        body = b""
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > _MAX_HTTP_BODY:
                raise PaaError(
                    "MCP HTTP response exceeds the 4 MiB read cap",
                    url=self._url,
                )
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()

        messages: list[dict[str, Any]] = []
        if content_type == "text/event-stream":
            data_lines: list[str] = []
            for line in body.decode("utf-8", errors="replace").splitlines():
                if not line.strip():
                    if data_lines:
                        self._http_append_data("\n".join(data_lines), messages)
                        data_lines = []
                    continue
                if line.startswith("data:"):
                    data_lines.append(line[len("data:"):].lstrip())
            if data_lines:
                self._http_append_data("\n".join(data_lines), messages)
        else:
            # ``application/json`` — or anything else with a body: a single
            # JSON-RPC object.
            self._http_append_data(body.decode("utf-8", errors="replace"), messages)
        return messages

    def _http_append_data(self, data: str, messages: list[dict[str, Any]]) -> None:
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError:
            log.warning("skills.mcp.http_malformed_json", preview=data[:120])
            return
        if isinstance(parsed, dict):
            messages.append(parsed)

    #: Test seam: a pre-built httpx transport (``httpx.MockTransport``) so the
    #: wire tests can drive the real client code without a socket. Production
    #: leaves it ``None`` and httpx builds its own.
    _http_transport: httpx.AsyncBaseTransport | None = None

    async def _send(self, message: dict[str, Any]) -> None:
        if self._session is None:
            raise ConnectionError("MCP client is not running")
        data = json.dumps(message)
        if self._write_framing == "content-length":
            frame = f"Content-Length: {len(data.encode('utf-8'))}\r\n\r\n{data}".encode()
        else:
            frame = (data + "\n").encode("utf-8")
        try:
            await self._session.write(frame)
        except SandboxError as exc:
            # The session reports a gone pipe as SandboxError (its contract);
            # this client's contract reports it as ConnectionError, which the
            # adapter turns into an ok=False sample rather than a raise.
            raise ConnectionError("MCP server pipe is broken") from exc

    # -- MCP handshake -----------------------------------------------------

    async def initialize(self, *, timeout: float = _DEFAULT_TIMEOUT) -> dict[str, Any]:  # noqa: ASYNC109
        """Perform the MCP ``initialize`` handshake and confirm readiness."""
        reply = await self.call(
            "initialize",
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": _CLIENT_INFO,
            },
            timeout=timeout,
        )
        _raise_on_rpc_error(reply, "initialize")
        await self.notify("notifications/initialized")
        result = reply.get("result")
        return result if isinstance(result, dict) else {}

    async def list_tools(self, *, timeout: float = _DEFAULT_TIMEOUT) -> list[dict[str, Any]]:  # noqa: ASYNC109
        """Every tool the server exposes, following ``nextCursor`` pagination.

        The MCP spec permits ``tools/list`` responses to carry a ``nextCursor``;
        the remaining pages are fetched by sending ``{"cursor": ...}`` back.
        Stopping after the first page used to silently drop every tool beyond
        it — discovery reported a complete catalogue that wasn't one. Each
        page costs one request under the same ``timeout``.
        """
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _page in range(_MAX_TOOL_PAGES):
            params: dict[str, Any] = {} if cursor is None else {"cursor": cursor}
            reply = await self.call("tools/list", params, timeout=timeout)
            _raise_on_rpc_error(reply, "tools/list")
            result = reply.get("result") or {}
            page = result.get("tools") if isinstance(result, dict) else None
            if isinstance(page, list):
                tools.extend(page)
            next_cursor = result.get("nextCursor") if isinstance(result, dict) else None
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
        else:
            # The page budget ran out with the server still promising more.
            # Name it rather than hand back a quietly truncated catalogue.
            log.warning("skills.mcp.tool_pages_exhausted", pages=_MAX_TOOL_PAGES)
        return tools

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout: float = _DEFAULT_TIMEOUT,  # noqa: ASYNC109 - JSON-RPC per-call budget
    ) -> dict[str, Any]:
        reply = await self.call(
            "tools/call", {"name": name, "arguments": arguments}, timeout=timeout
        )
        _raise_on_rpc_error(reply, f"tools/call:{name}")
        result = reply.get("result")
        return result if isinstance(result, dict) else {}


class McpServerAdapter(SkillAdapter):
    """Exposes a self-hosted MCP server's tools as skills.

    Each public operation runs a full session — start, ``initialize``, do the
    work, close — over one contained duplex session, so a discovery and an
    invocation are each self-contained and leave no process behind.

    The policy gate is bound at construction: ``permission_mode`` (the active
    mode whose grants are the policy leg of ``manifest ∩ mandate ∩ policy``;
    ``ASK`` by default, the :class:`~paa.mcp.server.MCPServer` seam's default),
    ``mandate_permissions`` (``None`` imposes no constraint, tighten-only when
    present — the same seam semantics), and ``ledger`` (bound ⇒ every call is
    journalled in the ADR-0046 order; unbound ⇒ no rows, the gate still runs).
    ``sandbox`` is the backend used for discovery and as the fallback for
    invocation; a per-call ``sandbox`` on :meth:`invoke` overrides it.
    """

    def __init__(
        self,
        server_command: tuple[str, ...] | list[str] | None = None,
        *,
        url: str | None = None,
        bearer_secret: str | None = None,
        write_framing: str = "line",
        version: str = "0.1.0",
        sandbox: Sandbox | None = None,
        permission_mode: PermissionMode = PermissionMode.ASK,
        mandate_permissions: frozenset[Permission] | None = None,
        ledger: LedgerStore | None = None,
    ) -> None:
        if (server_command is None) == (url is None):
            raise PaaError(
                "McpServerAdapter needs exactly one of server_command (stdio) "
                f"or url (HTTP), got server_command={server_command!r} url={url!r}"
            )
        self._server_command: tuple[str, ...] = (
            tuple(server_command) if server_command is not None else ()
        )
        if server_command is not None and not self._server_command:
            raise ValueError("server_command must name an executable")
        #: MCP streamable-HTTP endpoint (ADR-0063), or ``None`` for stdio.
        #: Not re-validated here: ``SkillInvocation.server_url`` is the policy
        #: boundary (https-only except loopback, no fragment/userinfo), and the
        #: adapter's own contracts go through it; a caller wiring the adapter
        #: directly is trusted like any other host-side constructor caller.
        self._url = url
        #: The *name* of the bearer secret (never a value). In URL mode the
        #: adapter resolves it through the bound secret broker once per
        #: session — the broker's own ``PERM_SECRET_READ`` gate, audit record
        #: and unknown-name refusal fire host-side, exactly as for stdio
        #: env_allowlist names — and hands the client the revealed value as
        #: an internal kwarg that exists only for the HTTP call duration.
        self._bearer_secret = bearer_secret
        self._write_framing = write_framing
        self._version = version
        self._sandbox = sandbox
        self._permission_mode = permission_mode
        self._mandate_permissions = mandate_permissions
        self._ledger = ledger

    @property
    def provider(self) -> str:
        return "mcp_server"

    # -- policy ------------------------------------------------------------

    def _grants(self) -> frozenset[Permission]:
        """The ``mandate ∩ policy`` legs of the intersection, tighten-only.

        The manifest leg is each contract's own ``required_permissions``
        (:meth:`SkillContract.missing_permissions` intersects it with what this
        returns). A ``None`` mandate imposes no constraint — the same semantics
        :func:`paa.pipelines.base.compute_grants` states for its constraint
        sources.
        """
        granted = self._permission_mode.granted
        if self._mandate_permissions is not None:
            granted &= self._mandate_permissions
        return granted

    def _journal_ctx(
        self, backend: Sandbox, contract: SkillContract, arguments: Mapping[str, Any]
    ) -> tuple[ToolCtx, uuid.UUID]:
        """The per-call context and lineage a tool-call lineage journals from.

        ``isolation_level`` is the backend's *actual* level (never requested),
        and the lineage is a fresh correlation per call — the same shape
        :class:`~paa.mcp.server.MCPServer` journals session-less tool calls
        with, so each call's rows are recovered and swept independently.
        """
        tool_name = contract.invocation.target
        lineage = uuid.uuid4()
        ctx = ToolCtx(
            session_id=str(lineage),
            call_id=uuid.uuid4().hex,
            tool=tool_name,
            args_sha256=args_sha256_of(arguments),
            args_preview_redacted=args_preview_redacted(tool_name, arguments),
            isolation_level=backend.isolation_level,
        )
        return ctx, lineage

    # -- sessions ----------------------------------------------------------

    @asynccontextmanager
    async def _session(
        self,
        backend: Sandbox,
        *,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 - session clock deliberately not armed; docstring
        bearer_value: str | None = None,
    ) -> AsyncIterator[MCPClient]:
        """One contained server session: start, initialize, yield, close.

        The session's wall clock is deliberately unbounded (the per-call
        JSON-RPC budget is the real clock on each exchange; see the module
        docstring); the memory ceiling and the whole-tree kill on close hold
        the containment regardless. ``env`` is the invocation's deliberate
        allowlist — never the ambient environment. ``timeout`` is the budget
        for the ``initialize`` handshake itself, and defaults to
        :data:`_DEFAULT_TIMEOUT`: a caller's per-call budget (``invoke``'s
        ``timeout``) covers the handshake too — a server that takes longer
        than the caller's whole budget to boot is unusable at any budget, and
        the old fixed 10 s hid that from the caller's clock.

        ``allow_network`` is derived from the same intersection the policy gate
        enforces: the server child reaches the network only when
        ``PERM_NET_EGRESS`` survives ``mandate ∩ policy``. A LOCKDOWN discovery
        session's spec honestly declares no egress (the mode's promise is not
        contradicted by the spawn), and a call the gate granted is not spawned
        severed on backends that enforce the flag.

        **URL mode never spawns.** The HTTP transport has no child, so there is
        no ``sandbox.open``, no workspace jail and no env allowlist to apply —
        containment is simply not a fact of this transport (the module
        docstring's ADR-0063 section says why the gate still runs). The
        ``backend`` argument is still accepted and its isolation level still
        journalled, because the refusal surface is deliberately uniform: a
        bound sandbox is required by :meth:`discover`/:meth:`invoke` in both
        transports, it is just never opened over HTTP. ``bearer_value`` carries
        the broker-resolved bearer for this session — it is passed to the
        client, used in HTTP headers and dropped with the client at teardown;
        it must never be journalled or logged.
        """
        client = self._new_client(bearer_value)
        if self._url is not None:
            client._call_timeout = timeout
            try:
                await client.initialize(
                    timeout=_DEFAULT_TIMEOUT if timeout is None else timeout
                )
                yield client
            finally:
                await client.close()
            return
        await client.start(
            backend, env=env, allow_network=Permission.NET_EGRESS in self._grants()
        )
        try:
            await client.initialize(timeout=_DEFAULT_TIMEOUT if timeout is None else timeout)
            yield client
        finally:
            await client.close()

    def _new_client(self, bearer_value: str | None) -> MCPClient:
        """Build the transport-appropriate :class:`MCPClient`.

        Stdio gets the server argv; HTTP gets the endpoint and the session's
        bearer *value* (resolved by :meth:`_resolve_bearer`, existing only for
        the client's call headers — never stored on the adapter, never logged).
        """
        if self._url is not None:
            client = MCPClient(url=self._url, bearer_secret=self._bearer_secret)
            client._bearer_value = bearer_value
            return client
        assert self._server_command
        return MCPClient(self._server_command, write_framing=self._write_framing)

    async def discover(self) -> list[SkillContract]:
        """Handshake, list the server's tools, and map each *granted* one.

        The tool allowlist is ``manifest ∩ mandate ∩ policy``: a tool whose
        ``required_permissions`` are not granted by the bound mode (and
        mandate) is **not exposed** — discovery must never surface a capability
        the runtime would then refuse to dispatch. A skipped tool is logged,
        not hidden: the mode and the missing permissions are both named.
        """
        if self._sandbox is None:
            raise SkillContractError(
                "mcp discovery requires a sandbox; none was provided",
            )
        granted = self._grants()
        try:
            async with self._session(self._sandbox) as client:
                tools = await client.list_tools()
        except TimeoutError as exc:
            # A slow-starting server is a discovery miss, not a crash. invoke
            # converts the same TimeoutError into an ok=False sample; callers
            # drive discover() unshielded (paa.chat.extensions), so the same
            # failure class must not raise from one path and not the other.
            # An empty catalogue plus a warning names what happened.
            log.warning("skills.mcp.discover_handshake_timeout", error=str(exc))
            return []
        contracts: list[SkillContract] = []
        for tool in tools:
            try:
                contract = self._tool_to_contract(tool)
            except SkillContractError as exc:
                log.warning(
                    "skills.mcp.tool_skipped",
                    tool=tool.get("name") if isinstance(tool, dict) else None,
                    detail=str(exc),
                )
                continue
            missing = contract.missing_permissions(granted)
            if missing:
                log.warning(
                    "skills.mcp.tool_not_granted",
                    tool=contract.skill_name,
                    mode=self._permission_mode.value,
                    missing=[p.value for p in missing],
                )
                continue
            contracts.append(contract)
        return contracts

    def _tool_to_contract(self, tool: dict[str, Any]) -> SkillContract:
        raw_name = tool.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            raise SkillContractError("MCP tool has no name")
        name = _normalise_name(raw_name)

        raw_desc = tool.get("description")
        description = (
            raw_desc.strip()
            if isinstance(raw_desc, str) and len(raw_desc.strip()) >= 20
            else f"MCP tool '{raw_name}' served by a self-hosted MCP server."
        )

        input_schema = tool.get("inputSchema")
        if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
            input_schema = {"type": "object"}
        output_schema = tool.get("outputSchema")
        if not isinstance(output_schema, dict) or output_schema.get("type") != "object":
            output_schema = {"type": "object"}

        url_mode = self._url is not None
        invocation = SkillInvocation(
            kind="mcp_tool",
            target=raw_name,  # the server's exact tool name, not the normalised id
            server_command=() if url_mode else self._server_command,
            server_url=self._url,
            # A bearer-authenticated HTTP server resolves its credential by
            # NAME through the host-side broker on every invoke; the name is
            # the same list-of-names rule env_allowlist already carries.
            env_allowlist=(self._bearer_secret,) if (url_mode and self._bearer_secret) else (),
        )
        permissions = [Permission.SANDBOX_RUN.value, Permission.NET_EGRESS.value]
        if url_mode and self._bearer_secret:
            # Reading the named secret is part of the call's own manifest:
            # the broker's gate fires once, host-side, before the HTTP POST.
            permissions.append(Permission.SECRET_READ.value)
        return SkillContract.parse(
            {
                "skill_name": name,
                "provider": "mcp_server",
                "version": self._version,
                "description": description,
                "input_schema": input_schema,
                "output_schema": output_schema,
                "risk_profile": 0.5,
                # The manifest leg of the intersection. A sandboxed tool always
                # needs PERM_SANDBOX_RUN — the claw_hub rule: an author who
                # forgets it gets a contract that can never be dispatched —
                # and MCP servers reach out of process, so egress is the
                # honest default. In URL mode the tool executes outside the
                # sandbox by construction, so egress (ADR-0063) and — when a
                # bearer is configured — the secret the call itself must
                # read are the honest manifest.
                "required_permissions": permissions,
                "invocation": invocation.model_dump(mode="json"),
            }
        )

    # -- invocation --------------------------------------------------------

    def _invocation_env(
        self, contract: SkillContract, secret_broker: SecretProvider | None
    ) -> dict[str, str]:
        """The deliberate child env — and it carries no secret material.

        ``invocation.env_allowlist`` names the secrets the server may *read
        through the bound secret proxy* (the contracts' rule: a list of
        names, never values). Resolving each name here keeps the broker's
        gate host-side — the ``PERM_SECRET_READ`` check, the audit record
        and the fail-loud unknown-name refusal all fire before the server
        child is spawned — but the redacting handle is never revealed: the
        chain's value-never-leaks invariant (:mod:`paa.skills.secrets`, the
        USA's step 5) forbids the child's environment as a delivery channel
        outright, because an env var is readable by every line of
        agent-authored code in the server, sits in ``/proc/<pid>/environ``
        and is inherited by every grandchild. No value — revealed or not —
        is ever placed in the returned env; a server that genuinely needs a
        credential obtains it through the proxy, one operation at a time.
        The parent environment is never a source either: nothing ambient
        reaches the child by construction.

        Called only after the policy gate has passed, so a refused call
        never resolves — never even touches — a secret value.
        """
        names = contract.invocation.env_allowlist
        if not names:
            return {}
        if secret_broker is None:
            raise SkillContractError(
                "the invocation names env_allowlist secrets but no secret broker "
                "was bound to this dispatch",
                skill_name=contract.skill_name,
            )
        for secret_name in names:
            if secret_name == self._bearer_secret and self._url is not None:
                # The bearer name is the one env_allowlist entry the HTTP
                # transport genuinely needs the VALUE of — for the
                # Authorization header, not the child env (there is no child).
                # Resolved here keeps it inside the same post-gate,
                # broker-gated window as every other name, and
                # ``_resolve_bearer`` drops it straight into the session.
                continue
            # Resolved for the broker's gate (permission, audit record,
            # unknown-name refusal) and dropped unrevealed: there is no
            # ``reveal()`` on this path, and no value is ever placed in the
            # env the child will see.
            secret_broker.get_secret(secret_name)
        return {}

    def _resolve_bearer(
        self, contract: SkillContract, secret_broker: SecretProvider | None
    ) -> str | None:
        """Resolve this adapter's bearer to a VALUE for one session, or ``None``.

        Only meaningful in URL mode with a configured ``bearer_secret``. The
        value is resolved **once per session** through the bound broker — the
        broker's ``PERM_SECRET_READ`` gate, requester audit trail and
        fail-loud unknown-name refusal all fire host-side — and revealed only
        here: the plaintext exists for the HTTP call headers' duration and is
        dropped with the client at session teardown. It is never stored on the
        adapter, never journalled, never logged. The broker itself must be
        bound when a bearer is configured: a configured bearer with no broker
        is a wiring bug, and it is refused loudly rather than silently sending
        the request unauthenticated.
        """
        if not (self._url is not None and self._bearer_secret):
            return None
        if secret_broker is None:
            raise SkillContractError(
                "the HTTP server is configured with a bearer secret but no "
                "secret broker was bound to this dispatch",
                skill_name=contract.skill_name,
            )
        # The name rode the contract's env_allowlist, so ``_invocation_env``
        # has already resolved it for the gate; resolve again here for the
        # value (the broker's cache makes the second resolution cheap).
        return secret_broker.get_secret(self._bearer_secret).reveal()

    async def invoke(
        self,
        contract: SkillContract,
        arguments: dict[str, Any],
        *,
        sandbox: Sandbox | None = None,
        timeout: float | None = None,  # noqa: ASYNC109 - deliberate per-call budget
        secret_broker: SecretProvider | None = None,
    ) -> SkillResult:
        """Call one tool over a fresh contained session and normalise its result.

        ``sandbox`` is the containment backend for this call, falling back to
        the adapter's own bound sandbox; with neither, the call is refused —
        an MCP server is out-of-process code and this repo does not run that
        unsandboxed.

        The deterministic gate runs **before the server child is spawned**: the
        contract's ``required_permissions`` (the manifest leg) must survive
        ``mandate ∩ policy``. A refusal is journalled as a ``TOOL_CALL_DENIED``
        row — proof the tool never executed — and raised as
        :class:`~paa.core.errors.PermissionDeniedError`, the same refusal the
        Unified Skill Adapter raises at its own gate, so the reliability
        optimiser is never fed a policy refusal as a skill failure.
        """
        backend = sandbox if sandbox is not None else self._sandbox
        if backend is None:
            raise SkillContractError(
                "mcp tools require a sandbox; none was provided",
                skill_name=contract.skill_name,
            )
        tool_name = contract.invocation.target
        call_timeout = timeout if timeout is not None else _DEFAULT_TIMEOUT
        started = time.perf_counter()

        # An unformable call costs no lineage: the env-formability *pre-check*
        # (an env_allowlist with no broker bound at all) precedes the PROPOSED
        # row. The broker's own authorization fires later, inside
        # ``_invocation_env`` — after the row exists — so that refusal is
        # journalled ``denied`` below (ADR-0046: the sweep never sees a bare
        # PROPOSED, the same treatment the gate's denial gets).
        if contract.invocation.env_allowlist and secret_broker is None:
            raise SkillContractError(
                "the invocation names env_allowlist secrets but no secret broker "
                "was bound to this dispatch",
                skill_name=contract.skill_name,
            )

        ctx, lineage = self._journal_ctx(backend, contract, arguments)
        journal = (
            LedgerToolJournal(self._ledger, lineage) if self._ledger is not None else None
        )
        if journal is not None:
            # Ledger-before-effect: the PROPOSED row precedes the gate and any
            # spawn, so a crash after it leaves a row the sweep classifies.
            await journal.before(ctx)

        missing = contract.missing_permissions(self._grants())
        if missing:
            reason = (
                f"permissions not granted in {self._permission_mode.value}: "
                f"{sorted(p.value for p in missing)}"
            )
            if (
                self._mandate_permissions is not None
                and missing != contract.missing_permissions(self._permission_mode.granted)
            ):
                # The mode alone would have granted these: the mandate leg is
                # what bound them out, and the ledger row says so rather than
                # attributing the refusal to the mode.
                reason += " — the mandate allowlist omits them"
            if journal is not None:
                await journal.denied(ctx, reason[:_MAX_REASON_CHARS])
            log.warning(
                "skills.mcp.permission_denied",
                skill=contract.skill_name,
                mode=self._permission_mode.value,
                missing=[p.value for p in missing],
            )
            raise PermissionDeniedError(
                missing=[p.value for p in missing], mode=self._permission_mode.value
            )

        try:
            env = self._invocation_env(contract, secret_broker)
            # URL mode: the bearer VALUE for this session's headers, resolved
            # post-gate (a refusal never touches it) and dropped at teardown.
            bearer_value = self._resolve_bearer(contract, secret_broker)
            async with self._session(
                backend, env=env, timeout=call_timeout, bearer_value=bearer_value
            ) as client:
                result = await client.call_tool(tool_name, arguments, timeout=call_timeout)
        except asyncio.CancelledError:
            # The cancel is an outcome, not a silent death: the FAILED row
            # lands before the CancelledError reaches the caller, the session
            # teardown (already run by the context manager) has killed the
            # tree, and the sweep never sees an outcome-less PROPOSED.
            if journal is not None:
                await journal.after(ctx, ok=False, result_sha=None)
            raise
        except TimeoutError as exc:
            if journal is not None:
                await journal.after(ctx, ok=False, result_sha=None)
            return SkillResult(
                ok=False,
                error=f"MCP tool timed out: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
        except ConnectionError as exc:
            if journal is not None:
                await journal.after(ctx, ok=False, result_sha=None)
            return SkillResult(
                ok=False,
                error=f"MCP server connection failed: {exc}",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )
        except PermissionDeniedError as exc:
            # The broker's own gate refused inside ``_invocation_env`` — after
            # the PROPOSED row exists. Journal the denial before re-raising so
            # the refusal never leaves a bare PROPOSED the sweep would have to
            # classify as an unknown outcome (ADR-0046).
            if journal is not None:
                reason = f"secret broker refused: {exc.message}"
                await journal.denied(ctx, reason[:_MAX_REASON_CHARS])
            raise
        except SkillContractError as exc:
            if journal is not None:
                await journal.after(ctx, ok=False, result_sha=None)
            return SkillResult(
                ok=False,
                error=f"MCP tool returned an error: {exc.message}",
                latency_ms=(time.perf_counter() - started) * 1000.0,
            )

        latency_ms = (time.perf_counter() - started) * 1000.0
        output, is_error = _normalise_tool_result(result)
        result_sha = None if is_error else _result_sha256(output)
        if journal is not None:
            # A COMPLETED row attests the result hash; an ``isError`` result is
            # still a completed *protocol* operation whose tool failed, so it
            # gets FAILED with no result hash — the coder journal's contract.
            await journal.after(ctx, ok=not is_error, result_sha=result_sha)
        if is_error:
            return SkillResult(
                ok=False,
                output=output,
                error="MCP tool reported isError=true",
                latency_ms=latency_ms,
            )
        return SkillResult(ok=True, output=output, latency_ms=latency_ms, exit_code=0)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _raise_on_rpc_error(reply: dict[str, Any], context: str) -> None:
    """Turn a JSON-RPC ``error`` object into a :class:`SkillContractError`."""
    error = reply.get("error")
    if error is not None:
        message = error.get("message") if isinstance(error, dict) else str(error)
        code = error.get("code") if isinstance(error, dict) else None
        raise SkillContractError(f"MCP {context} failed: {message}", detail={"code": code})


def _normalise_tool_result(result: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Reduce an MCP ``tools/call`` result to ``(output_dict, is_error)``.

    Prefers ``structuredContent`` when the tool provides it — that is already the
    structured output a contract's ``output_schema`` describes. Otherwise the
    ``content`` blocks are carried through under a ``content`` key so nothing is
    lost, and a single text block that itself parses as a JSON object is unwrapped
    (many tools return their real payload as a JSON string in one text block).
    """
    is_error = bool(result.get("isError", False))

    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured, is_error

    content = result.get("content")
    if isinstance(content, list) and len(content) == 1:
        block = content[0]
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text")
            if isinstance(text, str):
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    parsed = None
                if isinstance(parsed, dict):
                    return parsed, is_error

    return {"content": content if isinstance(content, list) else []}, is_error


def _normalise_name(raw: str) -> str:
    """Coerce an MCP tool name toward ``SKILL_NAME_PATTERN`` (lower, dash-safe)."""
    lowered = raw.strip().lower().replace(" ", "-").replace("/", ".")
    cleaned = _INVALID_NAME_CHARS.sub("-", lowered).strip("-.")
    return cleaned or "mcp-tool"


def _result_sha256(payload: dict[str, Any]) -> str:
    """The result hash a COMPLETED row attests (canonical JSON).

    The same computation :mod:`paa.mcp.server` uses for its own COMPLETED rows,
    so an MCP tool call is attested identically whichever side of the pipe
    journalled it.
    """
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _cleanup(path: Path) -> None:
    """Best-effort scratch-workspace removal (the claw_hub teardown rule)."""
    shutil.rmtree(path, ignore_errors=True)
