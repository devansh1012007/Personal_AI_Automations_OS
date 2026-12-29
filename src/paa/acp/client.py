"""The PAA ACP client adapter: an external agent, contained and mediated
(C7.6, the T2 front).

The mirror of :mod:`paa.acp.server`. There, PAA *is* the agent and an editor
drives it; here PAA *spawns* an external ACP agent (a coding-agent binary,
or anything that speaks ACP) behind a
:class:`~paa.sandbox.base.SandboxSession` — the same duplex contained-child
contract the sandboxed MCP client (C5.3) and the recorder's harness wrap
(C7.3) use — and mediates the two things an ACP agent can ask of its client:

``session/request_permission``
    The agent's tool-call ask. It is answered by PAA's deterministic
    :class:`~paa.coder.permissions.ToolPermissionPolicy` — the *same* policy
    the coder loop and the recorder's MCP proxy use, never a model, never a
    human on a pipe that has none. An ``ask`` verdict resolves to a
    **denial** recorded as ``denied_unattended`` with the raw decision kept
    in the reason (the recorder proxy's semantics, mirrored exactly); a
    ``deny`` selects the agent's reject option; an ``allow`` selects its
    allow option — and when the agent offered no option of the kind the
    policy's verdict needs, the adapter fails closed (a rejection, or the
    ``cancelled`` outcome when not even that exists), never an approval the
    policy did not grant.

``fs/read_text_file``
    The agent's file read. Answered from the workspace the agent was spawned
    into, through the same jailed, protected reader the server front uses
    (:mod:`paa.acp.fs`) — the containment's client-side half.

Everything mediated is **journalled** through the coder's ADR-0046
tool-call family (``TOOL_CALL_PROPOSED`` → ``DENIED``/``COMPLETED``) on a
per-call lineage, exactly the audit shape the MCP server writes for its own
tool calls — ledger-before-decision, so even a refused call is a fact before
it is a refusal. What is deliberately NOT journalled here: the agent's
streamed transcript. Observing a harness's full flight is the recorder's job
(C7.3); this adapter journals the *boundary* (what it was asked to approve
and serve), which is the part it is accountable for, and does not pretend to
see inside the agent.

v1-minimal: initialize, session/new, session/load, one turn at a time,
streamed updates, cancel. No modes, no elicitation, no terminals — an agent
that asks for those gets ``-32601``, the honest unknown method.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import math
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

import structlog

from paa.acp.fs import read_scoped_text_file
from paa.acp.protocol import (
    INTERNAL_ERROR,
    INVALID_PARAMS,
    METHOD_FS_READ_TEXT_FILE,
    METHOD_INITIALIZE,
    METHOD_NOT_FOUND,
    METHOD_REQUEST_PERMISSION,
    METHOD_SESSION_CANCEL,
    METHOD_SESSION_LOAD,
    METHOD_SESSION_NEW,
    METHOD_SESSION_PROMPT,
    PROTOCOL_VERSION,
    AcpError,
    encode_frame,
    error_response,
    result_response,
    text_content,
)
from paa.coder.journal import (
    LedgerToolJournal,
    args_preview_redacted,
    args_sha256_of,
)
from paa.coder.loop import ToolCtx
from paa.coder.permissions import (
    PermissionDecision,
    PermissionOutcome,
    ToolPermissionPolicy,
)
from paa.core.errors import SandboxError
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent, canonical_json
from paa.ledger.store import LedgerStore
from paa.mcp.protocol import MAX_CONTENT_LENGTH
from paa.models.base import redact
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
)

__all__ = ["AcpClient", "UpdateSink", "handshake_timeout_for"]

log = structlog.get_logger(__name__)

#: How this client renders in the handshake. ``paa-usa`` is the name the MCP
#: client adapter uses for itself; this front names its role instead, so an
#: agent's logs can tell an editor from a mediator.
CLIENT_NAME: Final = "paa-acp-client"

#: Per-call budget on one request/response exchange. The prompt turn's own
#: budget is the caller's (a turn legitimately runs long); this is the
#: handshake/session-exchange clock for standalone callers.
_DEFAULT_TIMEOUT: Final = 10.0

#: Upper bound on the derived ``initialize`` / ``session/new`` budget when
#: computed from a caller's turn budget (issue #420). Wide enough for cold
#: external-agent startup without letting a long turn hang the handshake.
_MAX_HANDSHAKE_TIMEOUT: Final = 30.0


def handshake_timeout_for(turn_timeout_seconds: float) -> float:
    """Derive the ``initialize`` / ``session/new`` timeout from a turn budget.

    The turn budget, capped at :data:`_MAX_HANDSHAKE_TIMEOUT`: an agent
    whose cold start outruns the standalone default (an npm-installed CLI,
    a first-run config compilation) gets the operator's budget to boot in,
    while a long turn never hands a wedged handshake an unbounded wait. A
    budget at or below zero, or a non-finite one, is refused rather than
    propagated as a timeout nothing could honour.
    """
    value = float(turn_timeout_seconds)
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(
            f"turn_timeout_seconds must be positive and finite, got {turn_timeout_seconds!r}"
        )
    return min(_MAX_HANDSHAKE_TIMEOUT, value)

#: Ledger refusal reasons are bounded, exactly as the MCP server bounds its own.
_MAX_REASON_CHARS: Final = 200

#: Streamed ``session/update`` kinds that are journalled in bounded form
#: (issue #417). All other update kinds (notably ``agent_message_chunk``
#: transcript chunks) stay excluded from the ledger per ADR-0046/ADR-0053.
_TOOL_UPDATE_KINDS: Final = frozenset({"tool_call", "tool_call_update"})
_MAX_UPDATE_FIELD_CHARS: Final = 128
_MAX_UPDATE_TITLE_CHARS: Final = 160
_OBSERVED_PAYLOAD_VERSION: Final = 1

#: The permission-option kinds that carry an approval, and the reject kinds
#: an allow verdict fails closed onto when the agent offered no allow door.
#: The journal keys off the *selected* kind — a fail-closed selection is a
#: refusal on the wire whatever the verdict said — so the selector and the
#: journal branch must read one shared table, never two that can drift.
_ALLOW_OPTION_KINDS: Final = ("allow_once", "allow_always")
_REJECT_OPTION_KINDS: Final = ("reject_once", "reject_always")

#: The verdict for a tool call that carried no name: deny, with the reason
#: stated once. A call the policy cannot classify is refused rather than
#: guessed at — fail closed is the only posture a deterministic boundary
#: can hold.
_UNNAMED_DECISION: Final = PermissionDecision(
    PermissionOutcome.DENY,
    "tool call carried no name: the policy cannot classify it",
    "unnamed",
)

#: An async sink for one streamed ``session/update`` payload (the whole
#: ``params`` object, ``sessionId`` included). ``None`` means "collect
#: nothing" — the mediation journal is independent of the update stream.
UpdateSink = Callable[[dict[str, Any]], Awaitable[None]]


#: The largest line buffered from an agent before its newline (issue #278) —
#: the MCP client's own 4 MiB ``Content-Length`` cap, imported (the way
#: ``skills/adapters/mcp.py`` imports it) rather than restated, so a change
#: to the shared cap can never leave this front's line limit behind.
_MAX_LINE_BYTES = MAX_CONTENT_LENGTH
#: Agent-to-client requests served at once. Past this a request is dropped
#: with a backpressure log, not queued — an agent cannot grow the task set (#278).
_MAX_AGENT_REQUESTS = 32


class AcpClient:
    """A mediated ACP conversation with one contained external agent.

    Owns the :class:`~paa.sandbox.base.SandboxSession` and a single
    background read task, exactly like the sandboxed MCP client: requests
    carry monotonically increasing integer ids and resolve through a futures
    table; the agent's own requests (permission asks, file reads) are served
    by handler tasks that answer under the write lock, so a streamed update
    and a permission reply can never interleave bytes.
    """

    _ledger: LedgerStore | None = None
    _tool_update_frames: int = 0

    def __init__(
        self,
        command: tuple[str, ...] | list[str],
        *,
        policy: ToolPermissionPolicy,
        ledger: LedgerStore | None = None,
        correlation_id: uuid.UUID | None = None,
    ) -> None:
        self._command = tuple(command)
        self._policy = policy
        # The journal seam: ``None`` means "mediate without a ledger" (a
        # library caller composing its own evidence); the CLI always passes
        # one, because an unjournalled mediation is exactly the quiet
        # unrecorded action this front exists to prevent.
        self._ledger = ledger
        # Optional parent lineage to correlate mediated tool-call events with.
        # ``None`` preserves the fresh per-call UUID fallback.
        self._correlation_id = correlation_id
        self._session: SandboxSession | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._request_tasks: set[asyncio.Task[None]] = set()
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._update_sinks: dict[str, UpdateSink] = {}
        # Backpressure telemetry (issue #278): the running count of agent
        # requests and streamed updates dropped at the task-set bound, so a
        # flood is counted in the log rather than re-observed line by line.
        self._refused_requests = 0
        self._dropped_updates = 0
        self._tool_update_frames = 0
        # The one-turn-at-a-time rule, enforced: a second concurrent prompt on
        # one session would overwrite the first's update sink (and the first's
        # finally would delete the shared entry). The server front refuses the
        # same shape; this side refuses it too.
        self._live_turns: set[str] = set()
        self._next_id = 0
        self._closed = False
        self._agent_capabilities: dict[str, Any] = {}
        self._write_lock = asyncio.Lock()
        self._buffer = bytearray()
        self._workspace: Path | None = None
        self._session_id: str | None = None

    # -- lifecycle ---------------------------------------------------------

    async def start(
        self,
        sandbox: Sandbox,
        *,
        workspace: Path | str,
        env: dict[str, str] | None = None,
        timeout_seconds: float | None = None,
        memory_mb: int = 256,
        cpu_cores: float = 0.5,
        allow_network: bool = False,
    ) -> None:
        """Open the agent child as a contained duplex session and start reading.

        The workspace is the agent's cwd jail **and** the root every
        ``fs/read_text_file`` answer is scoped to — one root, both halves of
        the containment. Unlike the MCP client this is required, not
        optional: an ACP agent without a working directory is not a thing
        this front mediates.
        """
        if self._session is not None or self._closed:
            raise RuntimeError("ACP client session was already started or closed")
        self._workspace = Path(workspace)
        spec = SandboxSpec(
            command=self._command,
            workspace_path=self._workspace,
            env=dict(env) if env else {},
            timeout_seconds=timeout_seconds,
            memory_mb=memory_mb,
            cpu_cores=cpu_cores,
            allow_network=allow_network,
        )
        self._session = await sandbox.open(spec)
        self._reader_task = asyncio.create_task(self._read_loop())
        log.debug("acp.client.started", command=self._command[0])

    @property
    def workspace(self) -> Path | None:
        """The agent's workspace jail, or ``None`` before :meth:`start`."""
        return self._workspace

    @property
    def agent_capabilities(self) -> dict[str, Any]:
        """The agent's declared capabilities from the handshake (post-init)."""
        return dict(self._agent_capabilities)

    async def close(self) -> SandboxResult | None:
        """Tear the session down — whole-tree kill — and fail pending calls.

        Idempotent. Pending requests are failed with :class:`ConnectionError`
        after the teardown so an awaiting caller unblocks rather than waiting
        out its own timeout.
        """
        self._closed = True
        if self._reader_task is not None:
            self._reader_task.cancel()
            # The task is already unwinding; swallow whatever it raises on join.
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._reader_task
            self._reader_task = None
        for task in list(self._request_tasks):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._request_tasks.clear()
        result = None
        if self._session is not None:
            session, self._session = self._session, None
            result = await session.close()
        self._fail_pending(ConnectionError("ACP client closed"))
        return result

    # -- the conversation ----------------------------------------------------

    async def initialize(
        self, *, timeout_seconds: float = _DEFAULT_TIMEOUT
    ) -> dict[str, Any]:
        """The ACP handshake: version pinned, capabilities recorded.

        The reply's major version must equal this client's pinned one — an
        agent that answers a different major is an agent this mediator
        cannot honestly drive, and the failure is raised here, at wiring
        time, not discovered mid-conversation.
        """
        from paa import __version__

        reply = await self.call(
            METHOD_INITIALIZE,
            {
                "protocolVersion": PROTOCOL_VERSION,
                # Declared exactly: this client answers fs/read_text_file.
                # No write, no terminal, no elicitation — an agent that asks
                # for those gets the honest -32601.
                "clientCapabilities": {"fs": {"readTextFile": True}},
                "clientInfo": {"name": CLIENT_NAME, "version": __version__},
            },
            timeout_seconds=timeout_seconds,
        )
        result = _result_of(reply, METHOD_INITIALIZE)
        version = result.get("protocolVersion")
        if version != PROTOCOL_VERSION:
            raise AcpError(
                INVALID_PARAMS,
                f"the agent speaks ACP major version {version!r}; this mediator "
                f"pins {PROTOCOL_VERSION}",
            )
        capabilities = result.get("agentCapabilities")
        self._agent_capabilities = capabilities if isinstance(capabilities, dict) else {}
        return result

    async def new_session(
        self, *, timeout_seconds: float = _DEFAULT_TIMEOUT
    ) -> str:
        """``session/new`` over the agent's own workspace. Returns the session id."""
        if self._workspace is None:
            raise RuntimeError("start() before new_session()")
        reply = await self.call(
            METHOD_SESSION_NEW,
            {"cwd": str(self._workspace), "mcpServers": []},
            timeout_seconds=timeout_seconds,
        )
        result = _result_of(reply, METHOD_SESSION_NEW)
        session_id = result.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "session/new returned no sessionId")
        self._session_id = session_id
        return session_id

    async def load_session(
        self,
        session_id: str,
        mcp_servers: list[dict[str, Any]] | None = None,
        *,
        timeout_seconds: float = _DEFAULT_TIMEOUT,
    ) -> str:
        """``session/load`` to resume an existing agent session.

        Returns the loaded session id (the agent's echoed ``sessionId`` when
        present, otherwise the requested ``session_id``). Raises
        :class:`~paa.acp.protocol.AcpError` on missing/invalid ``sessionId``
        or agent-side refusal, and :class:`TimeoutError` when the call
        exceeds ``timeout_seconds``.

        The ``cwd`` is always the spawn workspace, exactly as
        :meth:`new_session` sends it: :meth:`start` fixed the agent's cwd
        jail and the ``fs/read_text_file`` root to one directory, and a
        loaded session is not a door around either half — the containment
        is not separable by an argument.
        """
        if not isinstance(session_id, str) or not session_id:
            raise AcpError(INVALID_PARAMS, "load_session requires a non-empty sessionId")
        if self._workspace is None:
            raise RuntimeError("start() before load_session()")
        reply = await self.call(
            METHOD_SESSION_LOAD,
            {
                "sessionId": session_id,
                "cwd": str(self._workspace),
                "mcpServers": list(mcp_servers) if mcp_servers is not None else [],
            },
            timeout_seconds=timeout_seconds,
        )
        result = _result_of(reply, METHOD_SESSION_LOAD)
        returned_id = result.get("sessionId")
        if returned_id is None:
            self._session_id = session_id
            return session_id
        if not isinstance(returned_id, str) or not returned_id:
            raise AcpError(INVALID_PARAMS, "session/load returned an invalid sessionId")
        self._session_id = returned_id
        return returned_id

    @property
    def session_id(self) -> str | None:
        """The agent's id for the live session — new or loaded — or ``None``
        before one exists. The id a later :meth:`load_session` resumes.

        :meth:`close` does not clear it, so a finished run can still read the
        handle it should hand back; it names a session, not a live one.
        """
        return self._session_id

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: UpdateSink | None = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        """Drive one prompt turn to its stop reason.

        ``on_update`` receives every streamed ``session/update`` payload for
        this session while the turn runs. The returned string is the turn's
        ``stopReason`` — ``end_turn`` on success, ``cancelled`` after a
        :meth:`cancel`, whatever the agent reports otherwise. The budget is
        the caller's: a turn legitimately runs long, so it is a parameter
        here rather than a constant the caller cannot widen.
        The update sink is registered only while the turn runs, and one turn
        runs at a time: a second concurrent ``prompt()`` for a session with a
        turn in flight is refused with ``INVALID_PARAMS`` — the same rule the
        server front enforces — because two turns on one session would steal
        each other's sinks.
        """
        if session_id in self._live_turns:
            raise AcpError(
                INVALID_PARAMS,
                "a prompt is already in flight for this session; send session/cancel "
                "first (ACP v1 serves one turn per session at a time)",
            )
        self._live_turns.add(session_id)
        try:
            if on_update is not None:
                self._update_sinks[session_id] = on_update
            try:
                reply = await self.call(
                    METHOD_SESSION_PROMPT,
                    {"sessionId": session_id, "prompt": [text_content(text)]},
                    timeout_seconds=timeout_seconds,
                )
            finally:
                self._update_sinks.pop(session_id, None)
        finally:
            self._live_turns.discard(session_id)
        result = _result_of(reply, METHOD_SESSION_PROMPT)
        stop = result.get("stopReason")
        return stop if isinstance(stop, str) else ""

    async def cancel(self, session_id: str) -> None:
        """Send ``session/cancel``; the in-flight prompt answers ``cancelled``."""
        await self.notify(METHOD_SESSION_CANCEL, {"sessionId": session_id})

    # -- wire primitives -------------------------------------------------------

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = _DEFAULT_TIMEOUT,
    ) -> dict[str, Any]:
        """Send a request and await its correlated reply.

        :raises ConnectionError: the client is not running, the pipe is
            broken, or the agent exited before replying.
        :raises TimeoutError: no reply arrived within ``timeout_seconds``.
        """
        if self._closed or self._session is None:
            raise ConnectionError("ACP client is not running")
        message_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[message_id] = future
        await self._send(
            {"jsonrpc": "2.0", "id": message_id, "method": method, "params": params or {}}
        )
        try:
            return await asyncio.wait_for(future, timeout=timeout_seconds)
        except TimeoutError:
            self._pending.pop(message_id, None)
            raise TimeoutError(
                f"ACP request {method!r} timed out after {timeout_seconds}s"
            ) from None

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a JSON-RPC notification (no id, no reply expected)."""
        await self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    async def _send(self, message: dict[str, Any]) -> None:
        if self._session is None:
            raise ConnectionError("ACP client is not running")
        async with self._write_lock:
            try:
                await self._session.write(encode_frame(message))
            except SandboxError as exc:
                # The session reports a gone pipe as SandboxError (its
                # contract); this client's contract reports ConnectionError.
                raise ConnectionError("ACP agent pipe is broken") from exc

    # -- read side ---------------------------------------------------------------

    async def _read_loop(self) -> None:
        """Chunked reads in, complete lines out — ACP's NDJSON transport."""
        assert self._session is not None
        session = self._session
        try:
            while True:
                chunk = await session.read()
                if not chunk:
                    break  # EOF: the agent exited (crash or clean shutdown)
                self._buffer += chunk
                while (line := self._pop_line()) is not None:
                    if line:
                        self._dispatch(line)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a dead session must not escape and orphan callers
            log.warning("acp.client.read_loop_error", error=str(exc))
        finally:
            self._fail_pending(ConnectionError("ACP agent stream closed"))

    def _pop_line(self) -> str | None:
        """One complete newline-delimited message off the buffer, or ``None``.

        ACP's stdio transport is newline-delimited only (unlike MCP, there is
        no Content-Length mode to autodetect), so the reassembly is a line
        split — the framing *kit* is still shared on the write side
        (:func:`paa.mcp.protocol.encode_frame`); the read side composes the
        session's raw-byte contract with ACP's simpler delimiter.
        """
        newline = self._buffer.find(b"\n")
        if newline < 0:
            if len(self._buffer) > _MAX_LINE_BYTES:
                # The agent is not speaking the protocol: end the read loop, which
                # fails every pending call (issue #278).
                raise ConnectionError("ACP agent sent a line longer than the cap")
            return None
        line = bytes(self._buffer[:newline])
        del self._buffer[: newline + 1]
        return line.decode("utf-8", errors="replace").strip()

    def _dispatch(self, payload: str) -> None:
        """Route one decoded message: reply, agent request, or notification."""
        try:
            message: Any = json.loads(payload)
        except (ValueError, RecursionError):
            # JSONDecodeError is a ValueError; oversized integers and deep nesting
            # raise the others. One bad frame must not kill the stream every other message
            # rides — the same resilience the MCP client's loop holds.
            log.warning("acp.client.malformed_json", preview=payload[:120])
            return
        if not isinstance(message, dict):
            log.warning("acp.client.non_object_message")
            return
        method = message.get("method")
        if method is None:
            message_id = message.get("id")
            # Only int ids can key _pending (this client mints ints); a bool,
            # str, or unhashable id is malformed — dropped, never raised (#277).
            if not isinstance(message_id, int) or isinstance(message_id, bool):
                log.warning("acp.client.malformed_reply_id")
                return
            future = self._pending.pop(message_id, None)
            if future is not None and not future.done():
                future.set_result(message)
            else:
                log.warning("acp.client.unknown_response_id", id=message_id)
            return
        if "id" in message:
            if len(self._request_tasks) >= _MAX_AGENT_REQUESTS:
                # Dropped, not queued and not answered. A refusal reply would
                # need a task in the very set this bound exists to cap, and
                # under a flooded child with a stalled stdin it parks on the
                # write lock forever (issue #278 reopened through the refusal
                # path): the read loop keeps flowing, the drop is counted, and
                # the agent that flooded its own pipe is left to its timeout.
                self._refused_requests += 1
                log.warning(
                    "acp.client.refusal_backpressure",
                    dropped=self._refused_requests,
                    in_flight=len(self._request_tasks),
                )
                return
            # An agent→client request: served by its own task so the read
            # loop keeps flowing (a permission ask must not block the stream
            # that carries the notification that answers it).
            task = asyncio.create_task(self._serve_agent_request(message))
            self._request_tasks.add(task)
            task.add_done_callback(self._request_tasks.discard)
            return
        if method == "session/update":
            params = message.get("params")
            if not isinstance(params, dict):
                return
            summary: dict[str, Any] | None = None
            if self._ledger is not None:
                summary = _summarize_tool_update(
                    params,
                    frame_count=self._tool_update_frames + 1,
                )
            sink = self._update_sinks.get(str(params.get("sessionId") or ""))
            if sink is None and summary is None:
                return
            if len(self._request_tasks) >= _MAX_AGENT_REQUESTS:
                # Streamed updates are lossy data: past the bound the honest
                # behavior is to drop and count, never to queue another sink
                # task (pinning its params payload, up to the line cap, in the
                # set) without limit (issue #278).
                self._dropped_updates += 1
                log.warning(
                    "acp.client.update_backpressure",
                    dropped=self._dropped_updates,
                    in_flight=len(self._request_tasks),
                )
                return
            if summary is not None:
                self._tool_update_frames += 1
            task = asyncio.create_task(self._handle_update(sink, params, summary))
            self._request_tasks.add(task)
            task.add_done_callback(self._request_tasks.discard)

    async def _handle_update(
        self,
        sink: UpdateSink | None,
        params: dict[str, Any],
        summary: dict[str, Any] | None,
    ) -> None:
        """Journal a bounded tool-call observation (if any) and forward to ``sink``."""
        if summary is not None:
            await self._journal_tool_update(params, summary)
        if sink is not None:
            await self._run_update_sink(sink, params)

    async def _journal_tool_update(
        self, params: dict[str, Any], summary: dict[str, Any]
    ) -> None:
        """Append one bounded, redacted ``ACP_TOOL_CALL_OBSERVED`` event.

        Streamed notifications are agent-emitted observations, never
        PAA-mediated tool executions — they carry no ``TOOL_CALL_PROPOSED``
        and never claim ``TOOL_CALL_COMPLETED(ok=True)``. Errors are logged,
        never propagated, so a journal failure cannot kill the update stream.
        """
        if self._ledger is None:
            return
        try:
            session_id = _journal_session_id(params)
            digest = hashlib.sha256(canonical_json(summary).encode("utf-8")).hexdigest()
            payload: dict[str, Any] = {
                "v": _OBSERVED_PAYLOAD_VERSION,
                "session_id": session_id,
                **summary,
                "summary_sha256": digest,
            }
            await self._ledger.append(
                LedgerEvent.create(
                    uuid.uuid4(),
                    EventType.ACP_TOOL_CALL_OBSERVED,
                    attempt=0,
                    discriminator=f"{session_id}:{summary['frame_count']}",
                    payload=payload,
                )
            )
        except Exception as exc:
            log.warning("acp.client.tool_update_journal_error", error=str(exc))

    async def _run_update_sink(self, sink: UpdateSink, params: dict[str, Any]) -> None:
        """One streamed update to the caller's sink; a sink error is logged,
        never propagated — a renderer must not kill the mediation."""
        try:
            await sink(params)
        except Exception as exc:
            log.warning("acp.client.update_sink_error", error=str(exc))

    def _fail_pending(self, exc: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()

    # -- agent→client requests: the mediated surface --------------------------------

    async def _serve_agent_request(self, message: dict[str, Any]) -> None:
        """Answer one agent request under the write lock. Total over input."""
        request_id = message.get("id")
        method = message.get("method")
        params = message.get("params")
        if not isinstance(params, dict):
            params = {}
        try:
            if method == METHOD_REQUEST_PERMISSION:
                response = await self._mediate_permission(request_id, params)
            elif method == METHOD_FS_READ_TEXT_FILE:
                response = await self._serve_fs_read(request_id, params)
            else:
                response = error_response(
                    request_id,
                    METHOD_NOT_FOUND,
                    f"this ACP client does not implement {method!r} (v1: "
                    "session/request_permission, fs/read_text_file)",
                )
        except AcpError as exc:
            response = error_response(request_id, exc.code, exc.message, exc.details or None)
        except Exception as exc:
            log.exception("acp.client.request_handler_error", error=str(exc))
            response = error_response(
                request_id, INTERNAL_ERROR, f"internal error: {type(exc).__name__}"
            )
        try:
            await self._send(response)
        except ConnectionError as exc:
            # A broken pipe while answering is the agent dying mid-ask: this
            # task's only done-callback is set.discard, so an escape here is
            # an exception nobody ever retrieves. The reply dies with the
            # pipe; the read loop's EOF handling does the recovery.
            log.warning("acp.client.reply_unsendable", error=str(exc))

    async def _mediate_permission(
        self, request_id: Any, params: dict[str, Any]
    ) -> dict[str, Any]:
        """One permission ask: journal, decide, answer. Never a model, never
        a silent approval.

        The journal rows land on a per-call lineage (the MCP server's audit
        shape): ``TOOL_CALL_PROPOSED`` before the decision is acted on, then
        ``DENIED`` or ``COMPLETED`` keyed on the option actually selected,
        never on the verdict alone — an allow-kind selection is attested
        ``COMPLETED`` hashing the outcome that was actually sent, while a
        fail-closed reject selection or the ``cancelled`` outcome (an
        unattended ask resolves as ``denied_unattended`` there) journals
        ``DENIED`` with the outcome the agent received named in the reason.
        What the agent does *after* the decision is its own execution
        — this journal attests the boundary, not the agent's internals.
        """
        tool_call = params.get("toolCall")
        if not isinstance(tool_call, dict):
            raise AcpError(
                INVALID_PARAMS, "session/request_permission requires a 'toolCall' object"
            )
        options = params.get("options")
        if not isinstance(options, list) or not options:
            raise AcpError(INVALID_PARAMS, "session/request_permission requires 'options'")
        raw_input = tool_call.get("rawInput")
        arguments = raw_input if isinstance(raw_input, dict) else {}
        raw_name = tool_call.get("name")
        # Narrowed once, then used everywhere: the policy, the journal's
        # tool label and the redacted preview all need the *same* string.
        if isinstance(raw_name, str) and raw_name:
            tool: str = raw_name
            named = True
        else:
            tool = "unnamed"
            named = False
        call_id = uuid.uuid4().hex
        # The agent's ``toolCallId`` is an opaque, spec-legal string; the
        # journal's discriminator is ``session:call_id:kind`` over ids *we*
        # mint. Trusting the agent's id there meant a ``:`` in it aborted the
        # journal (and the ask answered INTERNAL_ERROR instead of mediated),
        # and a *reused* id deduped a second, different ask into the first
        # call's rows — both ways to break or collapse the audit trail. The
        # lineage is minted, like the MCP server's and this file's fs path.

        decision = self._policy.evaluate(tool, arguments) if named else _UNNAMED_DECISION

        ctx = ToolCtx(
            session_id=_journal_session_id(params),
            call_id=call_id,
            tool=tool,
            args_sha256=args_sha256_of(arguments),
            args_preview_redacted=args_preview_redacted(tool, arguments),
            isolation_level=IsolationLevel.NONE,
        )
        journal = self._journal_for(ctx)
        if journal is not None:
            await journal.before(ctx)  # the attempt is a fact before it is a decision

        outcome, option, kind = _select_permission_option(
            options, allow=decision.outcome is PermissionOutcome.ALLOW
        )
        # ONE payload, built once: what is journalled is exactly what is sent
        # on the wire — a COMPLETED row's hash attests bytes the agent could
        # actually have received, never a payload that exists only in the
        # journal.
        if outcome == "cancelled":
            # No option of the needed kind existed (and for an allow verdict,
            # not even a reject one to fail closed with): the only
            # non-approval vocabulary ACP offers here is the cancelled outcome.
            payload: dict[str, Any] = {"outcome": {"outcome": "cancelled"}}
        else:
            payload = {"outcome": {"outcome": "selected", "optionId": option}}
        # The ledger outcome follows the option actually selected, never the
        # verdict alone (#274): an allow verdict that failed closed onto a
        # reject option — or resolved to ``cancelled`` — told the agent no,
        # and the DENIED row says so in the outcome's own words instead of
        # attesting a completion that never crossed the wire.
        if journal is not None:
            if kind in _ALLOW_OPTION_KINDS:
                await journal.after(ctx, ok=True, result_sha=_outcome_sha256(payload))
            else:
                reason = (
                    _fail_closed_reason(kind, option)
                    if decision.outcome is PermissionOutcome.ALLOW
                    else _denial_reason(decision)
                )
                await journal.denied(ctx, reason[:_MAX_REASON_CHARS])
        return result_response(request_id, payload)

    async def _serve_fs_read(
        self, request_id: Any, params: dict[str, Any]
    ) -> dict[str, Any]:
        """One agent file read: jailed to the spawn workspace, protected by
        the coder's own rules, journaled like every other mediated call."""
        if self._workspace is None:  # pragma: no cover - start() gates every path here
            raise AcpError(INTERNAL_ERROR, "the client has no workspace to read from")
        arguments = {
            key: params[key]
            for key in ("path", "line", "limit", "offset")
            if params.get(key) is not None
        }
        ctx = ToolCtx(
            session_id=_journal_session_id(params),
            call_id=uuid.uuid4().hex,
            tool=METHOD_FS_READ_TEXT_FILE,
            args_sha256=args_sha256_of(arguments),
            args_preview_redacted=args_preview_redacted(METHOD_FS_READ_TEXT_FILE, arguments),
            isolation_level=IsolationLevel.NONE,
        )
        journal = self._journal_for(ctx)
        if journal is not None:
            await journal.before(ctx)  # a read attempt is a fact before it is served
        try:
            served = read_scoped_text_file(
                self._workspace,
                params.get("path"),
                line=params.get("line"),
                limit=params.get("limit"),
                offset=params.get("offset"),
            )
        except AcpError as exc:
            if journal is not None:
                await journal.denied(ctx, exc.message[:_MAX_REASON_CHARS])
            raise  # the refusal reaches the agent as its own JSON-RPC error
        if journal is not None:
            await journal.after(
                ctx,
                ok=True,
                result_sha=hashlib.sha256(served.content.encode("utf-8")).hexdigest(),
            )
        result: dict[str, Any] = {"content": served.content}
        if served.truncated:
            # The mirror of the server front's own marker (``_handle_fs_read``):
            # ACP's result carries only ``content``, so a capped read is marked
            # on ``_meta`` — the protocol's extensibility slot — never silent.
            # The ``nextOffset`` cursor beside it is the paging half of the
            # same marker (issue #285): the offset the agent passes back as
            # ``offset`` to read past the 64 KB cap. An agent that believes a
            # 64 KB prefix is the whole file is the exact cross-front drift
            # fs.py's docstring warns about.
            meta: dict[str, Any] = {"truncated": True}
            if served.next_offset is not None:
                meta["nextOffset"] = served.next_offset
            result["_meta"] = meta
        return result_response(request_id, result)

    @property
    def correlation_id(self) -> uuid.UUID | None:
        """The parent ledger lineage correlated with mediated calls, if set."""
        return self._correlation_id

    def bind_correlation_id(self, correlation_id: uuid.UUID) -> None:
        """Attach the spawning invocation's correlation lineage before mediation."""
        if self._correlation_id is not None and self._correlation_id != correlation_id:
            raise RuntimeError(
                f"AcpClient correlation_id already bound to {self._correlation_id}; "
                f"refusing to rebind to {correlation_id}"
            )
        self._correlation_id = correlation_id

    def _journal_for(self, ctx: ToolCtx) -> LedgerToolJournal | None:
        """The per-call journal, when a ledger was wired.

        When a parent ``correlation_id`` was supplied (directly or bound by an
        adapter), mediated permission asks and file reads append to that
        lineage so a single ledger query covers the whole ACP run; each call
        still carries a freshly minted ``call_id`` in its discriminator. When
        omitted, a fresh per-call UUID lineage is minted as before.
        """
        if self._ledger is None:
            return None
        lineage = (
            self._correlation_id if self._correlation_id is not None else uuid.uuid4()
        )
        return LedgerToolJournal(self._ledger, lineage)


def _journal_session_id(params: dict[str, Any]) -> str:
    """The journal-side session id for one agent request.

    The agent's ``sessionId`` is an opaque, spec-legal string that would
    flow into the ledger's ``session:call_id:kind`` discriminator — a ``:``
    there makes the split ambiguous (the journal refuses it outright, and
    the ask would die as an internal error instead of being mediated), and
    two agents reusing one id would collapse their rows together. The id is
    percent-encoded — reversibly, with nothing left safe — so an agent
    string can neither break nor share the audit namespace: the encoding
    is injective (``a:b`` and ``a_b`` stay distinct keys, where a blind
    ``_`` substitution folded them together) and no ``:`` survives it into
    the discriminator. The agent's own value stays visible on the wire, not
    in the journal's key space.
    """
    raw = params.get("sessionId")
    return quote(str(raw) if raw else "acp", safe="")


def _truncate_field(value: Any, max_chars: int) -> str | None:
    """Return a redacted, bounded string representation, or ``None`` if absent."""
    if value is None:
        return None
    text = str(value)
    if not text:
        return None
    scrubbed = redact(text)
    return scrubbed if len(scrubbed) <= max_chars else scrubbed[: max_chars - 1] + "…"


def _summarize_tool_update(
    params: dict[str, Any], *, frame_count: int
) -> dict[str, Any] | None:
    """Extract a bounded summary from a ``tool_call`` / ``tool_call_update`` frame.

    Returns ``None`` for all non-tool update kinds so message chunks and other
    transcript frames are never journalled (ADR-0046/ADR-0053). Raw inputs,
    outputs, and content bodies are intentionally excluded.
    """
    inner = params.get("update")
    if not isinstance(inner, dict):
        return None
    kind = inner.get("sessionUpdate")
    if kind not in _TOOL_UPDATE_KINDS:
        return None
    raw_tool = inner.get("name")
    if not raw_tool:
        raw_tool = inner.get("tool")
    return {
        "session_update": kind,
        "tool_call_id": _truncate_field(inner.get("toolCallId"), _MAX_UPDATE_FIELD_CHARS),
        "tool": _truncate_field(raw_tool, _MAX_UPDATE_FIELD_CHARS),
        "title": _truncate_field(inner.get("title"), _MAX_UPDATE_TITLE_CHARS),
        "status": _truncate_field(inner.get("status"), _MAX_UPDATE_FIELD_CHARS),
        "frame_count": frame_count,
    }


def _select_permission_option(
    options: list[Any], *, allow: bool
) -> tuple[str, str | None, str | None]:
    """Pick the option the verdict needs, failing closed.

    An ``allow`` verdict wants an allow-kind option; a deny wants a reject
    one. If the agent offered none of the wanted kind, an allow verdict
    falls back to a reject option — never approve through a door the agent
    did not open — and a verdict with no usable option at all resolves to
    the ``cancelled`` outcome, the only non-approval answer ACP's permission
    vocabulary has.

    The kind of the option actually selected is returned with it, because
    that — not the verdict — is what the journal must attest: the kind
    cannot be reconstructed from the optionId without re-running this
    selection (an agent may offer one id under two kinds).
    """
    wanted = _ALLOW_OPTION_KINDS if allow else _REJECT_OPTION_KINDS
    fallback = _REJECT_OPTION_KINDS if allow else ()
    for kinds in (wanted, fallback):
        for option in options:
            if isinstance(option, dict) and option.get("kind") in kinds:
                option_id = option.get("optionId")
                if isinstance(option_id, str) and option_id:
                    return "selected", option_id, option.get("kind")
    return "cancelled", None, None


def _denial_reason(decision: PermissionDecision) -> str:
    """The journalled reason for a non-allow verdict, ``denied_unattended``
    made explicit for an ask — the recorder proxy's semantics."""
    if decision.outcome is PermissionOutcome.ASK:
        return (
            f"denied_unattended (policy decision: ask — {decision.reason}); the ACP "
            "client has no interactive door: pre-allow it with an --allow rule on "
            "paa acp client"
        )
    return f"denied by policy: {decision.reason}"


def _fail_closed_reason(kind: str | None, option: str | None) -> str:
    """The journalled reason when an allow verdict could not be delivered.

    The policy said yes; the agent's own option list said no. The DENIED row
    must name the outcome that actually crossed the wire — the reject option
    the mediator failed closed onto, or the ``cancelled`` outcome when not
    even a reject door existed — so a reader reconciling the ledger against
    the agent's report of the ask sees the same refusal on both sides.
    """
    if option is not None:  # a reject-kind option was selected (kind with it)
        return (
            f"policy allowed the call but the agent offered no allow option: "
            f"failed closed onto the {kind} option {option!r} — the agent was told no"
        )
    return (
        "policy allowed the call but the agent offered no usable option: "
        "answered with the cancelled outcome"
    )


def _outcome_sha256(payload: dict[str, Any]) -> str:
    """The result hash a COMPLETED row attests (canonical JSON)."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _result_of(reply: dict[str, Any], method: str) -> dict[str, Any]:
    """The result object of a reply, raising the reply's error if any.

    The reply is an agent's field, read blind: its ``error`` may arrive as
    any shape JSON allows — a bare string, a dict whose ``code`` is not a
    number — and every malformed one still raises the typed
    :class:`AcpError` this module's callers already catch, never the
    ``AttributeError``/``ValueError`` of parsing it (see :func:`_error_of`).
    """
    if "error" in reply:
        raise _error_of(reply["error"])
    result = reply.get("result")
    if not isinstance(result, dict):
        raise AcpError(INTERNAL_ERROR, f"{method} returned no result object")
    return result


def _error_of(error: Any) -> AcpError:
    """One reply ``error`` member as an :class:`AcpError`, defensively.

    A non-object error carries no members to read: it resolves to
    ``INTERNAL_ERROR`` with the object's own text as the message — a bare
    string is a whole failure statement a sloppy agent sent — or a
    statement of the shape when it has no text. An object's ``code``
    survives while it is an integer or int-like (a numeric string, a
    float) and resolves to ``INTERNAL_ERROR`` otherwise, never the cast's
    own exception; the message is the object's text when it carried one,
    and a statement of the object when it did not.
    """
    if not isinstance(error, dict):
        message = error if isinstance(error, str) and error else f"agent error: {error!r}"
        return AcpError(INTERNAL_ERROR, message)
    code = error.get("code", INTERNAL_ERROR)
    if isinstance(code, bool) or not isinstance(code, int):
        try:
            code = int(code)
        except (TypeError, ValueError, OverflowError):
            code = INTERNAL_ERROR
    raw = error.get("message")
    message = raw if isinstance(raw, str) and raw else f"agent error: {error!r}"
    return AcpError(code, message)
