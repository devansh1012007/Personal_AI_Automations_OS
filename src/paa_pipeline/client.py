"""The child side of ``paa-pipeline/1``: an asyncio client over stdio.

See the package docstring for the deliberate no-``paa`` boundary. The
wire is newline-delimited JSON-RPC 2.0 on stdin/stdout, UTF-8, one
message per line; stderr is the child's own free-form logging and never
part of the protocol. Request ids are small integers, monotonic per
direction, and the two directions' id spaces are independent — the same
rule every JSON-RPC stdio transport in this family follows.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, TextIO

__all__ = [
    "BEARER_ENV",
    "CALL_AGENT_INTENTS",
    "CANCELLED",
    "EVIDENCE_MAX_BYTES",
    "GATE_QUESTION_MAX_BYTES",
    "IDEMPOTENCY_KEY_MAX_CHARS",
    "IDENTIFIER_PATTERN",
    "INTENT_MAX_CHARS",
    "INVALID_PARAMS",
    "METHOD_NOT_FOUND",
    "PAYLOAD_MAX_BYTES",
    "PROTOCOL_VERSION",
    "TOKENS_ENV",
    "PipelineCtx",
    "RpcError",
    "serve",
]

#: The protocol this SDK speaks. Copied, not imported — see the package
#: docstring — and pinned equal to ``paa.pipelines.base.PIPELINE_PROTOCOL``
#: by ``tests/pipelines/test_rpc_host.py``.
PROTOCOL_VERSION = "paa-pipeline/1"

#: The environment variable the host delivers the capability tokens in:
#: one JSON object mapping capability name to opaque token string. The
#: tokens are this run's and no one else's; treat them as secrets that
#: must never reach a log, a result or a summary.
TOKENS_ENV = "PAA_PIPELINE_TOKENS"

#: The environment variable the host delivers the run-scoped bearer in
#: (spec §6.3): the §6.3 token's secret, out-of-band like the capability
#: nonces and unlike them bound to the run rather than to a capability.
#: The two variables are different credentials and never interchangeable:
#: ``TOKENS_ENV`` maps capability name → nonce for the legacy methods;
#: this one carries the single bearer the three reshaped methods present
#: as their ``token`` param. It is a secret with the same hygiene rules —
#: never in a log, a result or a summary. ``pipeline.initialize`` refuses
#: to complete when the variable is absent or blank: a host that mints no
#: §6.3 token is a launch contract violation the child names at the
#: handshake, not a run that silently starts without authority (every
#: reshaped call would then be refused ``unknown`` with nothing to point
#: at). Deliberately **not** an initialize param: the bearer rides the
#: environment, off the wire, where no frame logger can capture it.
BEARER_ENV = "PAA_RUN_BEARER"

#: The pipeline-platform error codes this side can emit or recognise.
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
CANCELLED = -32005

_RESULT_STATUSES = frozenset({"completed", "failed", "needs_human"})
_SUMMARY_MAX_CHARS = 500
#: The metrics a final result carries: the host's own fold
#: (:func:`paa.pipelines.sandboxed._metrics_of`) tolerates only a bounded
#: mapping of JSON scalars, so the child applies the same **type** bound
#: before the result ever touches the wire — an SDK nowhere requires metrics
#: to be JSON scalars, and a ``datetime`` or ``Decimal`` metric would raise
#: inside ``json.dumps`` *after* the pipeline had already succeeded, killing
#: the run task and leaving the host's request unanswered. String length and
#: entry count are deliberately not re-capped here: an oversized frame is the
#: transport ceiling's verdict to name (the host's own fold re-caps its side).
_METRICS_MAX_ENTRIES = 32

# ---------------------------------------------------------------------------
# The reshaped method contracts (spec §6.2), copied — not imported
# ---------------------------------------------------------------------------

# The deliberate no-``paa`` boundary (package docstring) forbids importing
# ``paa.pipelines.rpc_contracts``, so the closed request shapes of the three
# reshaped methods are re-stated here, message-for-message: the same
# constants, the same refusal strings, the same check order as the frozen
# contract module's ``parse``. A request the client lets onto the wire is
# therefore one the host's parse cannot refuse on shape — and the copies
# cannot drift silently, because
# ``tests/pipelines/test_client_reshaped.py`` pins every validator's
# refusals equal to the frozen parse's, the same discipline as the
# ``PROTOCOL_VERSION`` copy above. Unknown fields are structurally
# impossible to send (the ``ctx`` methods take no ``**kwargs``); the
# validators still check the closed key sets, because the wire frame is
# built from a mapping and the refusal must be the host's own if one ever
# slipped in.

#: Copied from ``paa.pipelines.rpc_contracts`` (pinned equal by test).
CALL_AGENT_INTENTS: frozenset[str] = frozenset(
    {"research", "review", "planning", "refactor", "coding"}
)
#: Copied bounds (§6.4 request-size limits); pinned equal by test.
PAYLOAD_MAX_BYTES = 32768
GATE_QUESTION_MAX_BYTES = 4096
EVIDENCE_MAX_BYTES = 8192
IDEMPOTENCY_KEY_MAX_CHARS = 128
INTENT_MAX_CHARS = 32
IDENTIFIER_PATTERN = r"[a-z0-9][a-z0-9._-]{0,63}"

_CALL_AGENT_KEYS = frozenset({"target", "intent", "payload", "idempotency_key"})
_GATE_KEYS = frozenset({"question", "evidence"})
_POLICY_KEYS = frozenset({"action", "resource"})


def _contract_refusal(method: str, reason: str) -> ValueError:
    """The one ValueError shape both ends raise for a contract refusal."""
    return ValueError(f"{method}: {reason}")


def _closed_params(
    method: str, params: Mapping[str, Any], allowed: frozenset[str]
) -> dict[str, Any]:
    unknown = set(params) - allowed
    if unknown:
        raise _contract_refusal(
            method, f"unknown field(s) {sorted(unknown)}; allowed: {sorted(allowed)}"
        )
    missing = allowed - set(params)
    if missing:
        raise _contract_refusal(method, f"missing field(s) {sorted(missing)}")
    return dict(params)


def _bounded_text(method: str, key: str, value: Any, max_bytes: int) -> str:
    if not isinstance(value, str) or not value:
        raise _contract_refusal(method, f"{key} must be a non-empty string")
    if len(value.encode("utf-8")) > max_bytes:
        raise _contract_refusal(method, f"{key} exceeds the {max_bytes}-byte bound")
    return value


def _bounded_payload(
    method: str, key: str, value: Any, max_bytes: int
) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise _contract_refusal(method, f"{key} must be a JSON object")
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(encoded) > max_bytes:
        raise _contract_refusal(method, f"{key} exceeds the {max_bytes}-byte bound")
    return value


def _identifier(method: str, key: str, value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(IDENTIFIER_PATTERN, value):
        raise _contract_refusal(
            method, f"{key} is not a valid identifier (pattern {IDENTIFIER_PATTERN})"
        )
    return value


def _validated_call_agent(params: Mapping[str, Any]) -> dict[str, Any]:
    """The closed ``ctx.call_agent`` request, validated exactly as the host will.

    The check order matches the frozen contract's ``parse`` field by field,
    so a multi-fault request is named identically at both ends.
    """
    p = _closed_params("ctx.call_agent", params, _CALL_AGENT_KEYS)
    # Bound the intent BEFORE it is ever quoted (§6.4's bounded-refusal
    # rule): non-strings and over-long values are refused WITHOUT their
    # content; only a value inside the length bound is quoted (truncated
    # to INTENT_MAX_CHARS) by the vocabulary error.
    intent = p["intent"]
    if (
        not isinstance(intent, str)
        or not intent
        or len(intent) > INTENT_MAX_CHARS
    ):
        raise _contract_refusal(
            "ctx.call_agent",
            f"intent must be a 1..{INTENT_MAX_CHARS}-char string from "
            f"the controlled vocabulary {sorted(CALL_AGENT_INTENTS)}",
        )
    if intent not in CALL_AGENT_INTENTS:
        raise _contract_refusal(
            "ctx.call_agent",
            f"intent {intent[:INTENT_MAX_CHARS]!r} is not in the "
            f"controlled vocabulary {sorted(CALL_AGENT_INTENTS)}",
        )
    key = p["idempotency_key"]
    if not isinstance(key, str) or not key or len(key) > IDEMPOTENCY_KEY_MAX_CHARS:
        raise _contract_refusal(
            "ctx.call_agent",
            f"idempotency_key must be 1..{IDEMPOTENCY_KEY_MAX_CHARS} chars",
        )
    # The key is an identifier, not free text (§6.4): it rides journal
    # rows in clear, so it must match the closed identifier pattern.
    key = _identifier("ctx.call_agent", "idempotency_key", key)
    return {
        "target": _identifier("ctx.call_agent", "target", p["target"]),
        "intent": intent,
        "payload": dict(
            _bounded_payload(
                "ctx.call_agent", "payload", p["payload"], PAYLOAD_MAX_BYTES
            )
        ),
        "idempotency_key": key,
    }


def _validated_gate(params: Mapping[str, Any]) -> dict[str, Any]:
    """The closed ``ctx.gate`` request, validated exactly as the host will."""
    p = _closed_params("ctx.gate", params, _GATE_KEYS)
    return {
        "question": _bounded_text(
            "ctx.gate", "question", p["question"], GATE_QUESTION_MAX_BYTES
        ),
        "evidence": dict(
            _bounded_payload("ctx.gate", "evidence", p["evidence"], EVIDENCE_MAX_BYTES)
        ),
    }


def _validated_policy_check(params: Mapping[str, Any]) -> dict[str, Any]:
    """The closed ``ctx.policy.check`` request, validated as the host will."""
    p = _closed_params("ctx.policy.check", params, _POLICY_KEYS)
    return {
        "action": _identifier("ctx.policy.check", "action", p["action"]),
        "resource": _identifier("ctx.policy.check", "resource", p["resource"]),
    }


class RpcError(Exception):
    """The host refused or failed a call; ``code`` is the wire error code."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.data = data


class PipelineCtx:
    """The facade as the child sees it: typed async calls carrying ``{seq, token}``.

    Every capability method increments the sequence counter and attaches
    the token the host minted for that capability (absent when the run
    was not granted it — the host then refuses the call with ``-32006``,
    which surfaces here as :class:`RpcError`). ``now``/``random``/``progress``
    need no token: they are the always-served determinism aids and the
    heartbeat, deliberately outside the capability grant set.

    The three §6.2-reshaped methods (:meth:`call_agent`, :meth:`gate`,
    :meth:`policy_check`) are closed, locally-validated requests that carry
    the **run-scoped** bearer instead of a per-capability token — set on
    the context via :meth:`set_token`, the §6.3 channel. They validate
    against the same closed contracts the host parses, so a malformed
    request never reaches the wire.
    """

    def __init__(
        self,
        request: Callable[[str, dict[str, Any]], Awaitable[Any]],
        tokens: Mapping[str, str],
        recorded_calls: int,
        task: Mapping[str, Any] | None = None,
        params: Mapping[str, Any] | None = None,
    ) -> None:
        self._request = request
        self._tokens = dict(tokens)
        #: The §6.3 run-scoped bearer, set only through :meth:`set_token`.
        #: A secret held in memory on this instance and nowhere else — the
        #: client journals nothing, so there is no durable place for it to
        #: leak into.
        self._bearer: str | None = None
        #: How many calls the host says were already journalled — the
        #: resume fact from ``pipeline.initialize``. A replaying pipeline
        #: re-issues its calls in the same order and the host serves the
        #: recorded results without re-executing them.
        self.recorded_calls = recorded_calls
        #: The task the host handed ``pipeline.initialize`` — the run's
        #: goal, as a mapping (``{"goal": …}`` in v1). The pipeline reads
        #: its work here and nowhere else: argv is the host's business,
        #: and a child that depends on its own argv is a child the wire
        #: cannot resume.
        self.task: dict[str, Any] = dict(task or {})
        #: The run's typed params (the declaration's ``[params]``, coerced
        #: and tightened host-side before the run ever launched).
        self.params: dict[str, Any] = dict(params or {})
        self._seq = 0

    @property
    def seq(self) -> int:
        """The sequence number of the last issued call (0 before any)."""
        return self._seq

    async def _call(self, method: str, capability: str | None, params: dict[str, Any]) -> Any:
        self._seq += 1
        params["seq"] = self._seq
        if capability is not None:
            params["token"] = self._tokens.get(capability)
        return await self._request(method, params)

    # -- the run-scoped bearer (spec §6.3) ------------------------------------

    def set_token(self, bearer: str) -> None:
        """Carry the host-minted run-scoped token's bearer (§6.3) for the reshaped calls.

        Once set, ``call_agent``/``gate``/``policy_check`` attach it as
        their ``token`` param — the host verifies the bearer on every
        request. The bearer is a secret and this class treats it as one:
        it lives only in this instance's memory, the client keeps no
        journal for it to reach, and nothing here str()s or logs it. The
        untouched capability methods (``think``, ``use_skill``, ...) keep
        their env-delivered per-capability tokens; the reshaped surface
        deliberately carries only this one authority form so the two forms
        cannot disagree (§6.3's no-second-authority rule).

        Delivery (wave-2): ``serve()`` reads the reserved ``BEARER_ENV``
        variable once at ``pipeline.initialize`` and feeds the value
        through this door, so the host's ``_launch`` env delivery and the
        child's bearer are one channel — out-of-band like the capability
        nonces, never an initialize param a frame logger could capture.
        The door itself stays: a child may legitimately replace the
        bearer in its own bootstrap, and a tokenless run (the door
        cleared) is an honest shape the contract answers with refusals,
        not a faked one.
        """
        if not isinstance(bearer, str) or not bearer:
            raise ValueError("ctx.token: the bearer must be a non-empty string")
        self._bearer = bearer

    def clear_token(self) -> None:
        """Drop the run-scoped bearer; subsequent reshaped calls ride tokenless.

        A tokenless reshaped call is an honest shape, not a faked one: the
        ``token`` param is absent and the host refuses (ungranted or
        unknown), which is the contract's answer to a run with no authority.
        """
        self._bearer = None

    def _with_run_token(self, params: dict[str, Any]) -> dict[str, Any]:
        """Attach the set bearer to a reshaped call's params, or leave it absent.

        The per-capability env tokens are deliberately **not** a fallback
        here: they are the legacy channel of the untouched methods, and
        injecting one into a run-scoped-governed call would be the second
        authority representation §6.3 forbids.
        """
        if self._bearer is not None:
            params["token"] = self._bearer
        return params

    # -- capabilities (token-carrying) --------------------------------------

    async def think(
        self,
        prompt: str,
        *,
        schema: Mapping[str, Any] | None = None,
        role: str = "worker",
        budget: int | None = None,
    ) -> Any:
        """A model call with role, schema and budget."""
        params: dict[str, Any] = {"prompt": prompt, "role": role}
        if schema is not None:
            params["schema"] = dict(schema)
        if budget is not None:
            params["budget"] = budget
        return await self._call("ctx.think", "think", params)

    async def call_agent(
        self,
        target: str,
        intent: str,
        payload: Mapping[str, Any],
        idempotency_key: str,
    ) -> Any:
        """Request a subagent invocation through the host's dispatcher (§6.2).

        ``target`` is a manifest id or approved agent identity, ``intent``
        one of the controlled vocabulary, ``payload`` the bounded task
        content, ``idempotency_key`` the retry key that makes a repeated
        request resolve to the same invocation instead of double-executing.
        Everything authority-bearing — sender, parent correlation id,
        mandate, permission mode, write scope — is the host's to mint from
        the run: there is no parameter for it, and the closed signature
        leaves no room to smuggle one in. The shape is validated locally
        against the same closed contract the host parses (fail fast, with
        the identical ValueError, before the wire); wire refusals surface
        as :class:`RpcError`.
        """
        params = _validated_call_agent(
            {
                "target": target,
                "intent": intent,
                "payload": payload,
                "idempotency_key": idempotency_key,
            }
        )
        return await self._call("ctx.call_agent", None, self._with_run_token(params))

    async def use_skill(self, name: str, args: Mapping[str, Any]) -> Any:
        """A skill or tool call; policy, sandbox and validation apply host-side."""
        return await self._call(
            "ctx.use_skill", "use_skill", {"skill": name, "args": dict(args)}
        )

    async def recall(self, query: str, *, k: int = 10) -> Any:
        """A bounded memory read."""
        return await self._call("ctx.recall", "recall", {"query": query, "k": k})

    async def remember(self, fact: Mapping[str, Any]) -> Any:
        """A memory write, through the host's memory creator."""
        return await self._call("ctx.remember", "remember", {"fact": dict(fact)})

    async def gate(self, question: str, evidence: Mapping[str, Any]) -> Any:
        """Ask a human: a question plus bounded evidence, nothing else (§6.2).

        The run parks until the operator-facing gate path answers. This
        request can never mark the gate approved, reject it, fabricate a
        human identity or clear it — the contract's result is a gate id
        and its ``parked`` state, and clearing arrives only through the
        operator path whose journal rows this request does not touch. The
        shape is validated locally against the same closed contract the
        host parses; wire refusals surface as :class:`RpcError`.
        """
        params = _validated_gate({"question": question, "evidence": evidence})
        return await self._call("ctx.gate", None, self._with_run_token(params))

    async def plan_submit(self, steps: list[Mapping[str, Any]]) -> Any:
        """Offer a plan; the host validates schema and size."""
        return await self._call(
            "ctx.plan.submit", "plan_submit", {"steps": [dict(s) for s in steps]}
        )

    async def policy_check(self, action: str, resource: str) -> Any:
        """Ask the host policy engine whether a proposed operation is allowed (§6.2).

        ``action`` names the operation from the host's controlled
        vocabulary and ``resource`` the domain identifier it targets. The
        policy context — run, manifest, mandate — is derived host-side, and
        the answer is the same deterministic triple the host's native
        policy path journals, so the wire answer and the native answer
        cannot disagree. There is no parameter for a more permissive
        profile or a self-asserted grant, and the closed signature leaves
        no room to add one; wire refusals surface as :class:`RpcError`.
        """
        params = _validated_policy_check({"action": action, "resource": resource})
        return await self._call(
            "ctx.policy.check", None, self._with_run_token(params)
        )

    async def commit(self, *, steps_completed: int, tokens_consumed: int) -> Any:
        """Commit validated changes; requires a valid clearance."""
        return await self._call(
            "ctx.commit",
            "commit",
            {"steps_completed": steps_completed, "tokens_consumed": tokens_consumed},
        )

    async def sub_run(self, name: str, task_input: Mapping[str, Any]) -> Any:
        """Run another pipeline; the child's budget halves and recursion is guarded."""
        return await self._call(
            "ctx.sub_run", "sub_run", {"name": name, "input": dict(task_input)}
        )

    # -- journalled, capability-less (the declared-effects door) -------------

    async def declare_effects(self, effects: list[Mapping[str, Any]]) -> Any:
        """Declare workspace effects this run created or modified.

        Each entry is ``{"path": <workspace-relative posix path>,
        "action": "created"|"modified"}``. The call is journalled (it
        burns a seq like every other ctx call) but carries no capability:
        declaring is the run's own honesty duty, and the host does the
        trusting work — it validates the whole declare against the run's
        workspace jail and records the effects it mints itself on this
        call's own row, so the child never supplies ids or owners. A
        refused declare answers a named wire error (nothing half-recorded);
        v1 carries one declared effect per declare call, so a run declaring
        K effects issues K calls.
        """
        return await self._call(
            "ctx.effects.declare", None, {"effects": [dict(entry) for entry in effects]}
        )

    # -- determinism aids and heartbeat (always served) ----------------------

    async def now(self) -> str:
        """Recorded time, as an ISO-8601 string. The only clock to read."""
        return str(await self._call("ctx.now", None, {}))

    async def random(self) -> float:
        """Recorded, seeded randomness. The only entropy to read."""
        return float(await self._call("ctx.random", None, {}))

    async def progress(self, status: str) -> None:
        """Heartbeat and status text; not journalled, feeds the watchdog."""
        await self._request("ctx.progress", {"status": status})


#: What a pipeline is: one callable handed the ``ctx`` object, returning
#: the final-result mapping (``status``/``summary``/``metrics``/``artifacts``,
#: and optionally ``effects`` — the declarations the host's declare door
#: validates and journals; see ``PipelineCtx.declare_effects``).
#: Stated after the class it names: a type alias is a runtime assignment,
#: so a forward reference here would be a :class:`NameError` the moment the
#: module is imported — ``from __future__ import annotations`` defers only
#: *annotations*, not alias targets.
Pipeline = Callable[[PipelineCtx], Awaitable[Mapping[str, Any] | None]]


def _final_result(raw: Any) -> dict[str, Any]:
    """Fold the pipeline's return value into a valid final result.

    The closed vocabulary is the protocol's, not the pipeline's: a bad
    status word, a missing mapping or an oversized summary degrades to a
    named failure here, on the child, so the host never has to guess what
    the pipeline meant. Artifacts pass through shape-checked — the wire
    carries ``[{"kind", "sha256"}]`` and nothing else — because an
    artifact the host cannot name is an artifact the run cannot attest.
    The status check is shape-safe (a non-string status — a list, say — is
    a failed result, not an ``unhashable type`` crash) and metrics are
    bounded to the JSON scalars the host's own fold carries, so the folded
    result always encodes.

    The ``effects`` field (P-104) passes through **verbatim, unchecked**:
    the SDK cannot validate declarations — the no-``paa`` boundary puts
    validation at the host's door — so the fold carries the list the wire
    is to carry. What it does check is encodability: a list ``json.dumps`
    cannot encode degrades to a *named* failure here ("effects" in the
    summary) rather than the generic unencodable-reply fold, because "the
    pipeline declared something unspeakable" is a different failure from
    "the reply could not be written". A pipeline that never declares keeps
    the old shape byte-identical: no ``effects`` key on the reply.
    """
    if not isinstance(raw, Mapping):
        return {"status": "failed", "summary": "pipeline returned no result object"}
    status = raw.get("status")
    if not isinstance(status, str) or status not in _RESULT_STATUSES:
        return {"status": "failed", "summary": "pipeline result carries no valid status"}
    summary = raw.get("summary")
    text = summary if isinstance(summary, str) else ""
    out: dict[str, Any] = {"status": status, "summary": text[:_SUMMARY_MAX_CHARS]}
    metrics = raw.get("metrics")
    if isinstance(metrics, Mapping):
        out["metrics"] = _metrics_of(metrics)
    artifacts = raw.get("artifacts")
    if isinstance(artifacts, list):
        kept: list[dict[str, str]] = []
        for artifact in artifacts:
            if not isinstance(artifact, Mapping):
                continue
            kind = artifact.get("kind")
            sha = artifact.get("sha256")
            if not isinstance(kind, str) or not kind:
                continue
            entry: dict[str, str] = {"kind": kind}
            if isinstance(sha, str) and sha:
                entry["sha256"] = sha
            kept.append(entry)
        if kept:
            out["artifacts"] = kept
    effects = raw.get("effects")
    if effects is not None:
        try:
            json.dumps(effects)
        except (TypeError, ValueError):
            return {
                "status": "failed",
                "summary": (
                    "pipeline result carries an effects field that cannot "
                    "encode on the wire"
                ),
            }
        out["effects"] = effects
    return out


def _metrics_of(raw: Mapping[Any, Any]) -> dict[str, Any]:
    """The metrics the wire carries: a mapping of JSON scalars, bounded.

    The host's fold (``paa.pipelines.sandboxed._metrics_of``) keeps string
    keys whose values are JSON scalars and drops everything else; mirroring
    the **type** bound here keeps the child's reply encodable when a
    pipeline's metrics carry a non-JSON value. Sizes are not re-capped: a
    blob riding the wire is the transport ceiling's verdict to name, not a
    silent drop.
    """
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or len(out) >= _METRICS_MAX_ENTRIES:
            continue
        if isinstance(value, str | int | float | bool) or value is None:
            out[key] = value
    return out


async def serve(
    pipeline: Pipeline,
    *,
    name: str,
    version: str,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Run the child side of the protocol until ``pipeline.shutdown`` (or EOF).

    One call at a time per ``pipeline.run``; a ``pipeline.cancel`` cancels
    the running coroutine and the run request is answered with the
    ``-32005`` error. A crashed pipeline folds to a ``failed`` final
    result naming the exception *type*, never its text — a traceback can
    carry a secret, and the summary is not the place to find out.
    """
    loop = asyncio.get_running_loop()
    reader = stdin if stdin is not None else sys.stdin
    writer = stdout if stdout is not None else sys.stdout
    pending: dict[int, asyncio.Future[Any]] = {}
    next_id = 0

    def reply(message: Mapping[str, Any]) -> None:
        # Total over a dead pipe: once the host is gone there is nobody to
        # answer, and a BrokenPipeError unwinding through a cancelled run
        # would be noise on top of the exit that is already happening.
        try:
            writer.write(json.dumps(dict(message), separators=(",", ":")) + "\n")
            writer.flush()
        except OSError:
            pass

    async def request(method: str, params: dict[str, Any]) -> Any:
        nonlocal next_id
        my_id = next_id
        next_id += 1
        future: asyncio.Future[Any] = loop.create_future()
        pending[my_id] = future
        reply(
            {"jsonrpc": "2.0", "id": my_id, "method": method, "params": params}
        )
        try:
            result = await future
        except asyncio.CancelledError:
            # The run task was cancelled while parked here (pipeline.cancel
            # mid-call): pop the entry before re-raising, or it stays in
            # ``pending`` for the child's lifetime — one orphaned future per
            # cancelled run, with a late host reply to the orphaned id set
            # on a future nobody will ever await. The host-side counterpart
            # pops its pending entry on cancel/timeout; this is the same
            # cleanup on the child side.
            pending.pop(my_id, None)
            raise
        if isinstance(result, Mapping) and "error" in result:
            error = result["error"]
            raise RpcError(
                int(error.get("code", -32603)),
                str(error.get("message", "")),
                error.get("data"),
            )
        return result.get("result") if isinstance(result, Mapping) else None

    async def run_and_answer(request_id: Any, ctx: PipelineCtx) -> None:
        try:
            raw = await pipeline(ctx)
        except asyncio.CancelledError:
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": CANCELLED, "message": "cancelled"},
                }
            )
            return
        except Exception as exc:  # fold to a named failure, never a traceback
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "status": "failed",
                        "summary": f"pipeline raised {type(exc).__name__}",
                    },
                }
            )
            return
        # The success reply sits inside the same total fold: the folded
        # result above is built to always encode, and this guard keeps the
        # contract absolute — a reply that cannot encode degrades to a named
        # failure instead of unwinding the run task and leaving the host's
        # request hanging with no answer.
        try:
            reply({"jsonrpc": "2.0", "id": request_id, "result": _final_result(raw)})
        except Exception:
            reply(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "result": {
                        "status": "failed",
                        "summary": "pipeline result not encodable on the wire",
                    },
                }
            )

    run_task: asyncio.Task[None] | None = None
    ctx: PipelineCtx | None = None
    try:
        while True:
            line = await loop.run_in_executor(None, reader.readline)
            if not line:
                break  # EOF: the host is gone; nothing to answer
            text = line.strip()
            if not text:
                continue
            try:
                message: Any = json.loads(text)
            except (ValueError, RecursionError) as exc:
                # ``json.loads`` refuses a str three ways, all caught here: the
                # ``JSONDecodeError`` (a ``ValueError``), the plain ``ValueError`` for
                # an integer past the int-string limit, ``RecursionError`` for depth.
                # The tuple is closed on purpose: skip junk, surface decoder defects.
                if not isinstance(exc, json.JSONDecodeError):
                    try:
                        sys.stderr.write(
                            f"paa_pipeline: dropping malformed frame ({type(exc).__name__})\n"
                        )
                        sys.stderr.flush()
                    except OSError:
                        pass
                continue  # the protocol's frames are JSON; junk is not ours to answer
            if not isinstance(message, dict) or "id" not in message:
                continue  # v1 defines no host->child notifications
            request_id = message["id"]
            method = message.get("method")
            if method is None:
                # A *reply* to a call this child issued: route it to the
                # awaiting future. Requests always carry "method"; replies
                # carry "result" or "error" and echo the caller's id.
                # Conflating the two would answer a reply with a reply
                # (a -32601 loop that deadlocks the wire), and never
                # resolving the future would hang every ctx call.
                try:
                    future = pending.pop(request_id, None)
                except TypeError:
                    # An unhashable id — a JSON object or array the protocol
                    # never defines. Every other junk shape is skipped, not
                    # fatal; a frame whose id routes to nothing is skipped
                    # too, and the loop answers the next frame instead of
                    # dying on ``unhashable type``.
                    continue
                if future is not None and not future.done():
                    future.set_result(message)
                continue
            params = message.get("params")
            if not isinstance(params, dict):
                params = {}
            if method == "pipeline.initialize":
                if run_task is not None and not run_task.done():
                    # One run at a time: a re-initialize during a live run
                    # would replace ``ctx`` (whose sequence counter restarts
                    # at zero, breaking the host's strict seq check) while
                    # the only handle to the running task is kept alive. The
                    # run's answer is the reserved invalid-request refusal,
                    # the same door the run-before-initialize refusal uses.
                    reply(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {
                                "code": -32600,
                                "message": "a pipeline.run is already active",
                            },
                        }
                    )
                    continue
                if params.get("protocol") != PROTOCOL_VERSION:
                    reply(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {
                                "code": INVALID_PARAMS,
                                "message": (
                                    "protocol mismatch: this pipeline speaks "
                                    f"{PROTOCOL_VERSION}"
                                ),
                            },
                        }
                    )
                    continue
                # The §6.3 bearer: read once, out-of-band, at the handshake.
                # Absent or blank is a launch contract violation — a host
                # that minted no run-scoped token — and the child names it
                # here rather than starting a run whose every reshaped call
                # would be refused ``unknown`` with nothing to point at.
                bearer = os.environ.get(BEARER_ENV)
                if not bearer:
                    reply(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {
                                "code": -32600,
                                "message": (
                                    "the launcher delivered no run-scoped "
                                    f"bearer through the reserved {BEARER_ENV} "
                                    "variable; this SDK refuses to initialize "
                                    "a run whose host minted no §6.3 token"
                                ),
                            },
                        }
                    )
                    continue
                try:
                    parsed_tokens: Any = json.loads(
                        os.environ.get(TOKENS_ENV, "{}")
                    )
                except ValueError:
                    # ``json.JSONDecodeError`` is a ``ValueError``; the
                    # launcher's variable is not ours to trust.
                    parsed_tokens = None
                # A valid-JSON-but-not-object value (a shell-quoting bug can
                # write '[]' or '42') folds to {} here rather than dying
                # mid-handshake inside the tokens mapping's constructor —
                # the same shape guard every other host-supplied field gets.
                tokens: dict[str, str] = (
                    parsed_tokens if isinstance(parsed_tokens, dict) else {}
                )
                recorded = params.get("resume", {})
                resume_mapping: Mapping[str, Any] = (
                    recorded if isinstance(recorded, Mapping) else {}
                )
                try:
                    recorded_calls = int(resume_mapping.get("recorded_calls", 0))
                except (TypeError, ValueError):
                    recorded_calls = 0
                ctx = PipelineCtx(
                    request,
                    tokens,
                    recorded_calls,
                    task=params.get("task") if isinstance(
                        params.get("task"), Mapping
                    ) else None,
                    params=params.get("params") if isinstance(
                        params.get("params"), Mapping
                    ) else None,
                )
                # The bearer rides the env, not a param; here it crosses
                # into the in-memory door the reshaped calls read. Nothing
                # between the env read and this assignment logs, copies or
                # serialises it.
                ctx.set_token(bearer)
                reply(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": {"ok": True, "name": name, "version": version},
                    }
                )
            elif method == "pipeline.run":
                if ctx is None:
                    # The protocol's order is initialize, then run; a run
                    # before the handshake is a malformed conversation, and
                    # the honest answer is the reserved invalid-request
                    # refusal rather than a crash of the child.
                    reply(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {
                                "code": -32600,
                                "message": "pipeline.run before pipeline.initialize",
                            },
                        }
                    )
                    continue
                if run_task is not None and not run_task.done():
                    # The stated invariant — one call at a time per
                    # ``pipeline.run`` — enforced, not assumed: a second run
                    # used to overwrite ``run_task``, dropping the only
                    # handle to the live run (uncancellable, racing its
                    # reply). The reserved invalid-request refusal, the same
                    # answer the run-before-initialize refusal gives.
                    reply(
                        {
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {
                                "code": -32600,
                                "message": "a pipeline.run is already active",
                            },
                        }
                    )
                    continue
                run_task = asyncio.create_task(run_and_answer(request_id, ctx))
            elif method == "pipeline.cancel":
                if run_task is not None and not run_task.done():
                    run_task.cancel()
                reply({"jsonrpc": "2.0", "id": request_id, "result": {"ok": True}})
            elif method == "pipeline.shutdown":
                reply({"jsonrpc": "2.0", "id": request_id, "result": {"ok": True}})
                if run_task is not None and not run_task.done():
                    run_task.cancel()
                break
            else:
                reply(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {
                            "code": METHOD_NOT_FOUND,
                            "message": f"unknown method {method!r}",
                        },
                    }
                )
    finally:
        if run_task is not None and not run_task.done():
            run_task.cancel()
        for future in pending.values():
            if not future.done():
                future.set_exception(ConnectionError("host stream closed"))
