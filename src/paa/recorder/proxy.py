"""The MCP policy proxy — the harness's tool calls, routed through PAA (C7.3).

This is the second half of "one deterministic policy across harnesses".
The first half (C5.3) was PAA as a *client* of foreign MCP servers,
sandboxed; this is PAA as the *server* a harness points its tool calls
at. The harness spawns ``paa record proxy --run-dir <dir>`` as its MCP
server (the run's env carries the dir in ``PAA_RECORD_RUN_DIR``, and
the ready-to-paste stanza in ``PAA_RECORD_PROXY_CMD``), and from then
on every tool call it makes is, in order:

1. **journalled** — a ``tool_call`` event lands in the hash-chained
   flight record before anything is decided, so even a refused call is
   a fact about the run;
2. **decided by the run's policy** — the same
   :class:`~paa.coder.permissions.ToolPermissionPolicy` the coder loop
   uses, configured once by the operator (``--mode`` / ``--allow`` /
   ``--deny`` / ``--ask`` at ``paa record run`` time) and recorded in
   the run's summary, so the record proves what policy was in force
   rather than asking the reader to trust a config that is no longer
   there;
3. **executed under containment** — commands through the sandbox's
   one-shot contract, file tools jailed in-process
   (:mod:`paa.recorder.tools` states the split);
4. **answered** — with the result (or the refusal) and a
   ``tool_result`` / ``policy_denied`` event beside it.

An ``ask`` decision is the one place the proxy cannot honour the
policy's intent: there is no human on a stdio pipe. It resolves to a
**denial**, recorded as ``resolution="denied_unattended"`` with the
raw ``decision="ask"`` kept beside it — the record never hides that a
human was needed and absent, and the error message names the fix (a
pre-allow rule).

No auth token, on purpose. The C4.5 server guards a long-lived
daemon's state across clients, so it demands a token before it will
say anything. This proxy is an ephemeral per-run stdio child: whoever
can spawn it already holds local process authority in the workspace,
and a token here would be theatre — the honest integrity boundary for
what the proxy journalled is the record's hash chain and the attested
bundle's signature, both of which a hostile local writer breaks only
visibly.

Framing, error codes and the protocol version are
:mod:`paa.mcp.protocol`'s, verbatim — one framing codebase serves the
MCP server, the MCP client and this proxy, which is the SPEC's own
rule (W7 C7.6's "one framing kit" pulled forward to every surface that
exists today). The one proxy-side addition: a frame too large for the
framing kit's 64 KiB line limit is *answered* with a ``FRAME_TOO_LARGE``
error rather than skipped, because a harness whose call vanished
unanswered has no way to know it must resend smaller.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any, Final

import structlog

from paa.coder.permissions import (
    PermissionMode,
    PermissionOutcome,
    ToolPermissionPolicy,
)
from paa.core.errors import PaaError
from paa.core.types import AcceptMode
from paa.mcp.protocol import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    PERMISSION_DENIED,
    PROTOCOL_VERSION,
    FrameSink,
    McpError,
    encode_frame,
    error_response,
    read_frame,
    result_response,
)
from paa.models.base import redact
from paa.recorder.record import RecordError, RunRecord, policy_digest, read_summary
from paa.recorder.spend import COST_CEILING_EXCEEDED, CostEstimator
from paa.recorder.tools import TOOL_SPECS, execute_tool, validate_arguments
from paa.sandbox.base import Sandbox

__all__ = [
    "COST_CEILING_EXCEEDED",
    "FRAME_TOO_LARGE",
    "PROXY_FRAME_LIMIT",
    "PROXY_NAME",
    "RecordProxy",
    "accept_mode_from_summary",
    "cost_from_summary",
    "policy_from_summary",
]

#: The proxy's own log: the dispatch path's unexpected exceptions reach
#: the (stderr) log with their traceback — never the client frame — and
#: the reply names the exception class, the C4.5 server's own rule.
log = structlog.get_logger(__name__)

#: How the proxy renders in the initialize handshake.
PROXY_NAME = "paa-record-proxy"

#: The largest NDJSON frame the proxy will read — asyncio's default
#: StreamReader line limit, which the CLI's stdin reader wires. A frame
#: over it is answered with :data:`FRAME_TOO_LARGE` and the stream
#: resyncs at the next line boundary; the proxy never dies on one.
PROXY_FRAME_LIMIT: Final = 64 * 1024

#: PAA extension: the frame exceeded :data:`PROXY_FRAME_LIMIT`. The next
#: free slot after :mod:`paa.mcp.protocol`'s ``-32001..-32009`` run,
#: inside the JSON-RPC server-defined range.
FRAME_TOO_LARGE: Final = -32010

#: Cap on the journalled rendering of a call's arguments — the record is
#: evidence, not a dump; the executed tool sees the full arguments.
_ARGS_JOURNAL_CAP = 4096

#: How many argv elements the ``tool_result`` event keeps. The executed
#: tool sees the full argv; the record keeps a bounded rendering of it —
#: the same "evidence, not a dump" rule the ``tool_call`` side's cap
#: states, applied to the result event the attested bundle's command
#: rows are read from.
_ARGV_ELEMENTS_JOURNALLED = 32


def _tool_call_limit_from_summary(summary: dict[str, Any]) -> int | None:
    """The run's per-run tool-call quota (P2-4), read from the summary.

    Stamped by :meth:`PolicySpec.to_json` only when set, so a summary
    without one (every run before Phase 2) reads as unbounded. A malformed
    value is refused loudly, the same corrupt-summary discipline
    :func:`policy_from_summary` applies: the summary is the single source
    of truth, and a truth that cannot be parsed is an error, not a shrug.
    """
    raw = (summary.get("policy") or {}).get("tool_call_limit")
    if raw is None:
        return None
    if not isinstance(raw, int) or isinstance(raw, bool) or raw < 0:
        raise RecordError(
            f"the run's recorded tool_call_limit {raw!r} is not a non-negative "
            "integer — the summary is corrupt"
        )
    return raw


def cost_from_summary(summary: dict[str, Any]) -> CostEstimator:
    """The run's spend ceiling and its price basis, read from the summary (P2-4).

    Rebuilds the :class:`CostEstimator` the enforcement check runs against
    from the same summary the policy is rebuilt from — the prices and the
    ceiling were stamped at spawn time by :meth:`PolicySpec.to_json`, so
    two proxies serving one run estimate against one basis, and the
    ceiling's currency is pinned by the record rather than by a config
    file that may have changed since. A summary without the cost keys
    (every run before the ceiling existed) rebuilds as an estimator with
    no ceiling and no prices — honestly inert, never assumed zero.

    A malformed value is refused loudly, the corrupt-summary discipline:
    a ceiling the record cannot parse is an error, not a ceiling quietly
    not enforced.
    """
    raw = summary.get("policy") or {}
    ceiling = raw.get("cost_ceiling_usd")
    prompt_price = raw.get("cost_prompt_usd_per_mtok", 0.0)
    completion_price = raw.get("cost_completion_usd_per_mtok", 0.0)
    if ceiling is not None:
        if not isinstance(ceiling, (int, float)) or isinstance(ceiling, bool):
            raise RecordError(
                f"the run's recorded cost_ceiling_usd {ceiling!r} is not a "
                "number — the summary is corrupt"
            )
        if ceiling < 0 or not math.isfinite(ceiling):
            raise RecordError(
                f"the run's recorded cost_ceiling_usd {ceiling!r} is not a "
                "finite non-negative number — the summary is corrupt"
            )
    for label, price in (
        ("cost_prompt_usd_per_mtok", prompt_price),
        ("cost_completion_usd_per_mtok", completion_price),
    ):
        if not isinstance(price, (int, float)) or isinstance(price, bool):
            raise RecordError(
                f"the run's recorded {label} {price!r} is not a number — "
                "the summary is corrupt"
            )
        if price < 0 or not math.isfinite(price):
            raise RecordError(
                f"the run's recorded {label} {price!r} is not a finite "
                "non-negative price — the summary is corrupt"
            )
    return CostEstimator(
        prompt_usd_per_mtok=float(prompt_price),
        completion_usd_per_mtok=float(completion_price),
        ceiling_usd=float(ceiling) if ceiling is not None else None,
    )


def accept_mode_from_summary(summary: dict[str, Any]) -> AcceptMode | None:
    """The run's declared ask mode (H3.2), read from the summary.

    ``None`` when the summary carries none — every run before the mode
    existed, which resolves asks exactly as it always did. A malformed
    value is refused loudly, the same corrupt-summary discipline as the
    policy mode above: a mode the record cannot parse is an error, not a
    silently different gate.
    """
    raw = (summary.get("policy") or {}).get("accept_mode")
    if raw is None:
        return None
    try:
        return AcceptMode(str(raw))
    except ValueError as exc:
        raise RecordError(
            f"the run's recorded accept_mode {raw!r} is not one of "
            f"{[m.value for m in AcceptMode]} — the summary is corrupt"
        ) from exc


def policy_from_summary(summary: dict[str, Any]) -> ToolPermissionPolicy:
    """Rebuild the run's policy from the recorded summary.

    The summary is the single source of truth for what policy was in
    force — the proxy reads it rather than accepting policy over its own
    command line, so two proxies serving one run cannot disagree about
    the rules, and a reviewer reading the record sees exactly what the
    proxy saw.
    """
    raw = summary.get("policy") or {}
    mode = str(raw.get("mode") or "ask")
    try:
        parsed_mode = PermissionMode(mode)
    except ValueError as exc:
        raise RecordError(
            f"the run's recorded policy mode {mode!r} is not one of "
            f"{[m.value for m in PermissionMode]} — the summary is corrupt"
        ) from exc
    return ToolPermissionPolicy(
        mode=parsed_mode,
        allow=list(raw.get("allow") or []),
        deny=list(raw.get("deny") or []),
        ask=list(raw.get("ask") or []),
    )


# ---------------------------------------------------------------------------
# The oversize guard — one reader wrapper so the serve loop can answer
# ---------------------------------------------------------------------------


class _FrameTooLarge(Exception):
    """A frame over :data:`PROXY_FRAME_LIMIT`, already off the wire.

    Deliberately *not* a :class:`ValueError`: the shared ``read_frame``
    catches ValueError (its own resilience contract is to skip), and the
    proxy's contract is to answer — so the overrun must slip past that
    catch and reach :meth:`RecordProxy.serve`.
    """


class _FrameLimitReader:
    """A reader that surfaces oversized frames instead of skipping them.

    Wraps the peer reader ``read_frame`` reads from. ``readline`` turns
    the reader's line-limit overrun into :class:`_FrameTooLarge` — and
    refuses any line already over :data:`PROXY_FRAME_LIMIT`, so the
    answer holds even if the reader behind it is wired with a larger
    limit. The reader has already discarded the oversized line by then
    (``readline`` consumes it through its newline when that had arrived,
    else clears the buffer to drain the remainder), so raising resyncs
    the stream at the next line boundary. ``readexactly`` passes through:
    the framing kit's header-framed path reads bodies through it.
    """

    def __init__(self, reader: Any) -> None:
        self._reader = reader

    async def readline(self) -> bytes:
        try:
            line: bytes = await self._reader.readline()
        except ValueError as exc:
            # The reader's line limit overflowed on this frame.
            raise _FrameTooLarge from exc
        size = len(line) - 1 if line.endswith(b"\n") else len(line)
        if size > PROXY_FRAME_LIMIT:
            raise _FrameTooLarge
        return line

    async def readexactly(self, n: int) -> bytes:
        data: bytes = await self._reader.readexactly(n)
        return data


class RecordProxy:
    """One run's MCP server over stdio: journal, decide, execute, answer.

    Constructed against a run directory (the summary supplies the
    workspace and the policy) and a sandbox (the executor). One
    instance serves one client connection, exactly like the C4.5
    server; :meth:`serve` frames NDJSON until the client closes the
    pipe.
    """

    def __init__(self, run_dir: Path, sandbox: Sandbox) -> None:
        self._run_dir = Path(run_dir)
        self._sandbox = sandbox
        self._record = RunRecord.open_existing(run_dir)
        summary = read_summary(run_dir)
        self._summary = summary
        self._workspace = Path(str(summary["workspace"]))
        self._policy = policy_from_summary(summary)
        # The run's per-run tool-call quota (P2-4), read from the same
        # summary the policy is rebuilt from. The *count* is seeded from
        # the run's own hash-chained record — every executed mediated call
        # is a ``tool_result`` event in it — so two proxies serving one
        # run count against the same quota: the record is the shared
        # state, not the instance. ``None`` = the run set no quota.
        self._tool_call_limit = _tool_call_limit_from_summary(summary)
        # The run's spend ceiling and its price basis (P2-4, cost half),
        # rebuilt from the same summary — the prices were stamped at spawn
        # time, so the estimate is pinned to the record, not to live
        # config. The cumulative estimate starts at the floor the run's
        # own record carries (no usage-bearing event exists to seed it
        # from today) and grows only through :meth:`record_usage`.
        self._cost = cost_from_summary(summary)
        # The run's declared ask mode (H3.2): ``None`` = unset, which keeps
        # the ask resolution exactly as every pre-mode run resolved it.
        self._accept_mode = accept_mode_from_summary(summary)
        self._initialized = False
        self._calls = sum(
            1 for event in self._record.events() if event["kind"] == "tool_result"
        )
        self._denied = 0

    # -- the usage seam -------------------------------------------------------

    def record_usage(
        self, prompt_tokens: int | None, completion_tokens: int | None
    ) -> None:
        """Feed one usage sample into the run's spend estimate (P2-4).

        The seam provider usage lands on when something reports it: the
        runtime's own model calls can surface the router's
        :class:`~paa.models.base.TurnUsage` here, and a harness that learns
        to report usage rides the same method. Nothing in v1 calls this on
        the production path — an external CLI reports nothing — so a
        ceiling set on such a run never trips, and the run's
        ``proxy_closed`` event states the inactivity plainly instead of
        implying a check ran. ``None`` for a side the provider did not
        report is the honest unknown and contributes nothing to the floor
        (:mod:`paa.recorder.spend` states the arithmetic's rules).
        """
        self._cost.record_usage(prompt_tokens, completion_tokens)

    # -- the framing loop ---------------------------------------------------

    async def serve(self, reader: Any, sink: FrameSink) -> None:
        """Serve NDJSON requests from ``reader`` until end of stream.

        One frame in, one reply out, in order — the JSON-RPC 2.0 stdio
        shape, identical to the C4.5 server's loop. A frame over
        :data:`PROXY_FRAME_LIMIT` is answered with a
        :data:`FRAME_TOO_LARGE` error and the loop continues: the proxy
        is the harness's only door to the run, so no frame may kill it
        or pass unanswered. On EOF the proxy writes its ``proxy_closed``
        event: the harness hung up, and the record says so.
        """
        if self._record.phase == "final":
            raise RecordError(
                f"{self._run_dir} is already finalised — the proxy serves a "
                "live run, and one that ended has nothing left to mediate"
            )
        # ``Any`` on purpose: the serve loop's readers are duck-typed
        # (the stdio path's StreamReader, the tests' fakes), and so is
        # the guard that now sits in front of one.
        framed: Any = _FrameLimitReader(reader)
        while True:
            try:
                payload = await read_frame(framed)
            except _FrameTooLarge:
                # The guard has already discarded the oversized line, so
                # answering here resyncs at the next frame — the frame's
                # own id is inside bytes nobody could read, so the reply
                # carries none.
                reply = error_response(
                    None,
                    FRAME_TOO_LARGE,
                    "frame exceeds the proxy's "
                    f"{PROXY_FRAME_LIMIT // 1024} KiB NDJSON frame limit",
                )
                sink.write(encode_frame(reply))
                await sink.drain()
                continue
            if payload is None:
                self._record.append(
                    "proxy_closed",
                    {
                        "reason": "eof",
                        "tool_calls": self._calls,
                        "denied": self._denied,
                        # The ceiling's honesty block (P2-4, cost half):
                        # what the estimate reached, whether estimation was
                        # even active, and what the ceiling was — the three
                        # facts a reviewer needs to tell "the ceiling held"
                        # apart from "nothing was there to check". Additive
                        # keys inside /1, the ``profile_digest`` precedent.
                        **self._cost.to_json(),
                    },
                )
                return
            response = await self.handle_payload(payload)
            if response is None:
                continue
            sink.write(encode_frame(response))
            await sink.drain()

    async def handle_payload(self, payload: str) -> dict[str, Any] | None:
        """Parse one raw frame and dispatch it. Parse failures reply ``-32700``."""
        try:
            message: Any = json.loads(payload)
        except json.JSONDecodeError:
            return error_response(None, PARSE_ERROR, "frame is not valid JSON")
        return await self.handle_message(message)

    # -- the request handler -------------------------------------------------

    async def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Route one decoded JSON-RPC message. ``None`` for notifications.

        Total over any input, the C4.5 discipline: a bad frame gets the
        honest protocol answer and the loop continues; only a record
        failure (the chain refusing an append) ends the connection,
        because a proxy that cannot journal must not keep mediating.
        """
        if not isinstance(message, dict):
            return error_response(None, INVALID_REQUEST, "frame is not a JSON object")
        method = message.get("method")
        request_id = message.get("id")
        has_id = "id" in message
        if method is None:
            return error_response(None, INVALID_REQUEST, "request object carries no method")
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            if has_id:
                return error_response(request_id, INVALID_PARAMS, "params must be an object")
            return None
        if not has_id:
            return None  # notifications are acknowledged by silence
        try:
            result = await self._dispatch(method, params, request_id)
        except McpError as exc:
            return error_response(request_id, exc.code, exc.message, exc.details or None)
        except RecordError:
            # The chain refused the append: mediating without journaling
            # would be exactly the quiet unrecorded action this proxy
            # exists to prevent — the honest move is to stop serving.
            raise
        except PaaError as exc:
            return error_response(request_id, PERMISSION_DENIED, redact(str(exc)), None)
        except Exception as exc:  # the loop's total-over-input rule
            # Unexpected: classify internal, keep the message bounded, and
            # let the traceback reach the (stderr) log — never the client
            # frame — the C4.5 server's own discipline; without it a
            # genuine bug behind this ``except`` is invisible and
            # unreproducible from the artifacts.
            log.exception(
                "record_proxy.unhandled_error", method=method, error=redact(str(exc))
            )
            return error_response(
                request_id,
                -32603,
                f"internal error: {type(exc).__name__}",
            )
        return result_response(request_id, result)

    async def _dispatch(
        self, method: str, params: dict[str, Any], request_id: Any
    ) -> dict[str, Any]:
        if method == "initialize":
            return self._handle_initialize(params)
        if not self._initialized:
            raise McpError(
                -32009,
                "handshake not completed: send initialize first",
            )
        if method == "tools/list":
            return {"tools": [dict(spec) for spec in TOOL_SPECS.values()]}
        if method == "tools/call":
            return await self._handle_call(params, request_id)
        if method == "ping":
            return {}
        raise McpError(METHOD_NOT_FOUND, f"unknown method {method!r}")

    # -- the methods ----------------------------------------------------------

    def _handle_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        """The handshake: pin the version, journal the proxy's arrival.

        The version contract is the C4.5 server's own: the client names
        a revision, the reply carries this proxy's pinned one — the
        client decides what to do about the difference.
        """
        version = params.get("protocolVersion")
        if not isinstance(version, str) or not version:
            raise McpError(INVALID_PARAMS, "initialize requires params.protocolVersion")
        self._initialized = True
        self._record.append(
            "proxy_started",
            {
                "proxy": PROXY_NAME,
                "protocol_version": PROTOCOL_VERSION,
                "client_version": version,
                "workspace": str(self._workspace),
                "policy_mode": self._policy.mode.value,
            },
        )
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {
                "name": PROXY_NAME,
                "version": self._summary.get("recorder_version"),
            },
            "instructions": (
                "PAA record proxy: bash, read_file, write_file — every call "
                "journalled in this run's hash-chained record, decided by "
                "the run's policy, executed under containment."
            ),
        }

    async def _handle_call(self, params: dict[str, Any], request_id: Any) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or not name:
            raise McpError(INVALID_PARAMS, "tools/call needs a 'name' string")
        if not isinstance(arguments, dict):
            raise McpError(INVALID_PARAMS, "tools/call 'arguments' must be an object")

        # 1. The attempt is a fact before it is a decision. The JSON-RPC
        # id rides it as ``call_id`` — the stable causal link a reader
        # joins call→result by, even when two writers interleave.
        self._record.append(
            "tool_call",
            {
                "tool": name,
                "arguments": _journal_args(name, arguments),
                "via": "proxy",
                "call_id": request_id,
            },
        )

        # 1.5 The run-level tool-call quota (P2-4): a deterministic refusal
        # with a ledger record, before the policy weighs the call — the
        # quota is the run's budget, not a judgement about this command.
        # Counted against *executed* calls, so a run denied by policy does
        # not burn quota it never spent. The refusal rides the same
        # ``policy_denied`` event the summary counts, with its own
        # resolution, so a reviewer reads the quota's ledger record
        # exactly where every other refusal's record lives.
        if self._tool_call_limit is not None and self._calls >= self._tool_call_limit:
            reason = (
                f"the run's tool-call quota is exhausted: "
                f"{self._tool_call_limit} call(s) were granted and executed; "
                f"this attempt is #{self._tool_call_limit + 1}"
            )
            self._denied += 1
            quota_payload: dict[str, Any] = {
                "tool": name,
                "decision": "QUOTA",
                "resolution": "denied_quota",
                "reason": reason,
                "rule": None,
                "call_id": request_id,
                "executed_calls": self._calls,
                "limit": self._tool_call_limit,
            }
            raw_policy = self._summary.get("policy") or {}
            if (profile_name := raw_policy.get("profile")) is not None:
                quota_payload["profile"] = profile_name
                quota_payload["profile_digest"] = policy_digest(raw_policy)
            self._record.append("policy_denied", quota_payload)
            raise McpError(
                PERMISSION_DENIED, reason, tool=name, resolution="denied_quota"
            )

        # 1.6 The run-level spend ceiling (P2-4, cost half): the same
        # deterministic refusal, against the same record-pinned basis. The
        # check runs only when a ceiling is set AND estimation is active —
        # a ceiling with no prices can never trip, and the honest report
        # of that is the ``proxy_closed`` honesty block, not a refusal of
        # work that might be free. The refusal names
        # ``COST_CEILING_EXCEEDED`` verbatim in the ledger row's ``code``,
        # so a reviewer greps the ledger for the vocabulary and finds every
        # enforcement the same way the quota's ``denied_quota`` rows are
        # found.
        if self._cost.ceiling_usd is not None and self._cost.exceeded():
            estimated = self._cost.estimated_usd
            reason = (
                f"{COST_CEILING_EXCEEDED}: the run's estimated spend "
                f"${estimated:.6f} has crossed the ${self._cost.ceiling_usd:.6f} "
                "ceiling — the estimate is a floor over usage the providers "
                "reported, not the bill"
            )
            self._denied += 1
            cost_payload: dict[str, Any] = {
                "tool": name,
                "decision": "COST",
                "resolution": "denied_cost_ceiling",
                "code": COST_CEILING_EXCEEDED,
                "reason": reason,
                "rule": None,
                "call_id": request_id,
                "estimated_cost_usd": estimated,
                "ceiling_usd": self._cost.ceiling_usd,
                "reported_samples": self._cost.reported_samples,
                "unreported_samples": self._cost.unreported_samples,
            }
            raw_policy = self._summary.get("policy") or {}
            if (profile_name := raw_policy.get("profile")) is not None:
                cost_payload["profile"] = profile_name
                cost_payload["profile_digest"] = policy_digest(raw_policy)
            self._record.append("policy_denied", cost_payload)
            raise McpError(
                PERMISSION_DENIED,
                reason,
                tool=name,
                resolution="denied_cost_ceiling",
            )

        # 2. Shape: nonsense cannot be weighed by policy.
        try:
            normalised = validate_arguments(name, arguments)
        except ValueError as exc:
            raise McpError(INVALID_PARAMS, str(exc)) from exc

        # 3. The deterministic policy.
        decision = self._policy.evaluate(name, normalised)
        if decision.outcome is not PermissionOutcome.ALLOW:
            if decision.outcome is not PermissionOutcome.ASK:
                resolution = "denied"
                reason = decision.reason
            else:
                # The ask resolution (H3.2): the run's declared accept mode
                # gates what an unattended ask becomes. There is no human
                # on a stdio pipe, so no mode here approves — the modes
                # differ in *what the denial says*, which is the whole
                # difference a reviewer can act on.
                if self._accept_mode is AcceptMode.OFF:
                    resolution = "denied_accept_off"
                    reason = (
                        "the run's accept mode is off: every ask is refused "
                        "by configuration — pre-allow it with an --allow rule "
                        "on paa record run, or run with an accept mode that "
                        "declares a human path"
                    )
                else:
                    # ``observe`` and ``auto`` (and every run that declared
                    # no mode, i.e. every run before H3.2): the recorded
                    # denial the proxy has always written — the record
                    # never hides that a human was needed and absent.
                    resolution = "denied_unattended"
                    reason = (
                        "the policy asks for a human on this call and the record "
                        "proxy has no interactive door — pre-allow it with a "
                        "--allow rule on paa record run"
                    )
            self._denied += 1
            denial_payload: dict[str, Any] = {
                "tool": name,
                "decision": decision.outcome.value,
                "resolution": resolution,
                "reason": reason,
                "rule": decision.rule,
                "call_id": request_id,
            }
            # The declared ask mode rides the denial row when the run set
            # one (additive like ``profile``): the row then says what the
            # ask gate was, not only what it did. Absent for pre-H3.2 runs
            # and runs that declared no mode — the same shape discipline.
            if self._accept_mode is not None:
                denial_payload["accept_mode"] = self._accept_mode.value
            # T-005 (ADR-0056 D1.5): a run spawned under a policy profile
            # names it — and its digest — on every denial row, read from
            # the retained summary's policy dict. The digest is recomputed
            # with the same ``record.policy_digest`` over that dict, so the
            # denial row and the summary's stamped digest can never
            # disagree. Additive keys inside /1 (the ``policy_digest``
            # precedent): absent keys mean a mode-only run.
            raw_policy = self._summary.get("policy") or {}
            if (profile_name := raw_policy.get("profile")) is not None:
                denial_payload["profile"] = profile_name
                denial_payload["profile_digest"] = policy_digest(raw_policy)
            self._record.append("policy_denied", denial_payload)
            raise McpError(PERMISSION_DENIED, reason, tool=name, resolution=resolution)

        # 4. Execute, journal, answer. The normalised argv rides the
        # tool_result event itself (not just the tool_call before it):
        # the attested bundle's command rows read tool_result events
        # alone, so a row can never mis-pair a call with another
        # concurrent proxy's result. The journalled argv is capped
        # (:func:`_journal_argv`) — the record is evidence, not a dump,
        # and an uncapped argv here is the one route a >1 MiB element
        # had straight into the hash-chained record.
        # The count increments only after execution returns (REV-1 N-11):
        # a call that dies mid-await leaves no tool_result event, and the
        # quota is spent on work the run actually did — the record-seeded
        # count on restart agrees by construction.
        execution = await execute_tool(self._sandbox, self._workspace, name, normalised)
        self._calls += 1
        self._record.append(
            "tool_result",
            {
                "tool": name,
                **_journal_argv(normalised.get("argv")),
                "policy": decision.reason,
                "call_id": request_id,
                **execution.to_json(),
            },
        )
        return {
            "content": [{"type": "text", "text": _render_execution(name, execution)}],
            "isError": not execution.ok,
        }


# ---------------------------------------------------------------------------
# Rendering helpers — what rides the frames and the journal
# ---------------------------------------------------------------------------


def _journal_args(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The journalable rendering of a call's arguments.

    Each value renders individually and capped. ``bash`` argv — the one
    list the policy matches on — additionally carries ``argv_joined``:
    the joined rendering, exactly the way the policy renders it for
    matching (``git status``, not ``["git", "status"]``) — the
    representation-independence rule — with the capped raw ``argv``
    kept beside it. The joined form is computed over the call's own
    argv, so a caller-supplied ``argv_joined`` key cannot forge the row.
    """
    rendered: dict[str, Any] = {}
    for key, value in arguments.items():
        if isinstance(value, str):
            rendered[key] = _cap(value)
        else:
            try:
                text = json.dumps(value, ensure_ascii=False)
            except (TypeError, ValueError):
                text = str(value)
            rendered[key] = _cap(text)
    if tool == "bash":
        argv = arguments.get("argv")
        if isinstance(argv, list):
            rendered["argv_joined"] = _cap(" ".join(str(part) for part in argv))
    return rendered


def _cap(text: str) -> str:
    if len(text) <= _ARGS_JOURNAL_CAP:
        return text
    return text[:_ARGS_JOURNAL_CAP] + f"… [truncated at {_ARGS_JOURNAL_CAP} chars]"


def _journal_argv(argv: Any) -> dict[str, Any]:
    """The ``tool_result`` event's argv: capped, measured, honest.

    The executed argv rides the record as a list of strings — the shape
    the attested bundle's command-row builder reads — with each element
    capped at :data:`_ARGS_JOURNAL_CAP` (the ``tool_call`` side's own
    cap) and the list itself capped at
    :data:`_ARGV_ELEMENTS_JOURNALLED` entries. The full argv's total
    byte length and digest ride beside the kept rendering (the
    :func:`paa.recorder.tools._stream_fact` pattern), so a capped row is
    an honest prefix of a measured whole, never a guess; non-list argv
    (a malformed normalisation) passes through untouched.
    """
    if not isinstance(argv, list):
        return {"argv": argv}
    full = " ".join(str(part) for part in argv)
    encoded = full.encode("utf-8", errors="replace")
    kept = [_cap(str(part)) for part in argv[:_ARGV_ELEMENTS_JOURNALLED]]
    truncated = len(argv) > _ARGV_ELEMENTS_JOURNALLED or any(
        len(str(part)) > _ARGS_JOURNAL_CAP for part in argv
    )
    return {
        "argv": kept,
        "argv_bytes": len(encoded),
        "argv_sha256": hashlib.sha256(encoded).hexdigest(),
        "argv_truncated": truncated,
    }


def _render_execution(tool: str, execution: Any) -> str:
    """The tool result's text, as the harness sees it."""
    if tool == "bash":
        parts: list[str] = []
        for stream in execution.streams:
            if stream.get("text"):
                parts.append(str(stream["text"]))
                if stream.get("truncated"):
                    # The stream's own name, not a hardcoded one: a
                    # truncated stderr row is labelled "stderr", or the
                    # harness reasons over a mislabelled marker.
                    parts.append(
                        f"… [{stream.get('stream')} truncated at {stream.get('bytes')} bytes]"
                    )
        if execution.error:
            parts.append(str(execution.error))
        if not parts:
            parts.append(f"(no output; exit {execution.exit_code})")
        return "\n".join(parts)
    if tool == "read_file":
        if execution.error:
            return str(execution.error)
        if not execution.streams:
            return ""
        stream = execution.streams[0]
        text = str(stream.get("text", ""))
        if stream.get("truncated"):
            # Unreachable from read_file today — the tool's read path is
            # whole-or-refused at READ_CAP_BYTES — but the renderer can
            # never again emit a silent prefix: the marker names what was
            # kept against the full measured size.
            kept = len(text.encode("utf-8", errors="replace"))
            text += f"… [truncated: kept {kept} of {stream.get('bytes')} bytes]"
        return text
    # write_file
    if execution.error:
        return str(execution.error)
    return f"wrote {execution.bytes_written} bytes to {execution.path}"
