"""The SDK client's reshaped methods under test (spec §6.2, wave 3).

The ``paa_pipeline`` SDK cannot import the frozen contract module (the
deliberate no-``paa`` boundary), so its closed-shape validation is a copied
re-statement. This file owns both halves of keeping that copy honest: the
client refuses exactly what the host's parse refuses — same message, same
check order — and the reshaped wire frames carry the closed fields, the
sequence number and the §6.3 run-scoped bearer and nothing else.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any

import pytest

from paa.pipelines.rpc_contracts import (
    CallAgentRequest,
    GateRequest,
    PolicyCheckRequest,
)
from paa_pipeline import client as client_module
from paa_pipeline.client import (
    PipelineCtx,
    RpcError,
    _validated_call_agent,
    _validated_gate,
    _validated_policy_check,
)

_VALIDATORS: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "ctx.call_agent": _validated_call_agent,
    "ctx.gate": _validated_gate,
    "ctx.policy.check": _validated_policy_check,
}
_PARSE = {
    "ctx.call_agent": CallAgentRequest.parse,
    "ctx.gate": GateRequest.parse,
    "ctx.policy.check": PolicyCheckRequest.parse,
}

#: Every malformed request the contract module refuses, fed to both ends:
#: the client validator and the frozen parse must name the refusal with the
#: identical string (and in the same order for multi-fault inputs).
_BAD: list[tuple[str, str, dict[str, Any]]] = [
    (
        "call_agent.unknown_field",
        "ctx.call_agent",
        {
            "target": "sub.a",
            "intent": "research",
            "payload": {},
            "idempotency_key": "k",
            "sender": "me",
        },
    ),
    (
        "call_agent.missing_field",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "research", "payload": {}},
    ),
    (
        "call_agent.bad_intent",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "sushi", "payload": {}, "idempotency_key": "k"},
    ),
    (
        "call_agent.bad_target",
        "ctx.call_agent",
        {"target": "NOT VALID", "intent": "research", "payload": {}, "idempotency_key": "k"},
    ),
    (
        "call_agent.target_wins_over_payload",
        "ctx.call_agent",
        {
            "target": "BAD",
            "intent": "research",
            "payload": {"x": "x" * 40000},
            "idempotency_key": "k",
        },
    ),
    (
        "call_agent.oversized_payload",
        "ctx.call_agent",
        {
            "target": "sub.a",
            "intent": "research",
            "payload": {"x": "x" * 40000},
            "idempotency_key": "k",
        },
    ),
    (
        "call_agent.payload_not_an_object",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "research", "payload": [], "idempotency_key": "k"},
    ),
    (
        "call_agent.empty_idempotency_key",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "research", "payload": {}, "idempotency_key": ""},
    ),
    (
        "call_agent.oversized_idempotency_key",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "research", "payload": {}, "idempotency_key": "x" * 129},
    ),
    (
        "gate.unknown_field",
        "ctx.gate",
        {"question": "q", "evidence": {}, "approver": "me"},
    ),
    (
        "call_agent.oversized_intent",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "x" * 1_000_000, "payload": {}, "idempotency_key": "k"},
    ),
    (
        "call_agent.bad_idempotency_key",
        "ctx.call_agent",
        {"target": "sub.a", "intent": "research", "payload": {}, "idempotency_key": "BAD KEY!"},
    ),
    ("gate.missing_field", "ctx.gate", {"question": "q"}),
    ("gate.empty_question", "ctx.gate", {"question": "", "evidence": {}}),
    ("gate.oversized_question", "ctx.gate", {"question": "x" * 5000, "evidence": {}}),
    ("gate.evidence_not_an_object", "ctx.gate", {"question": "q", "evidence": [1]}),
    (
        "gate.oversized_evidence",
        "ctx.gate",
        {"question": "q", "evidence": {"blob": "x" * 9000}},
    ),
    (
        "policy.unknown_field",
        "ctx.policy.check",
        {"action": "fs.read", "resource": "doc", "mode": "permissive"},
    ),
    ("policy.missing_field", "ctx.policy.check", {"action": "fs.read"}),
    (
        "policy.bad_action",
        "ctx.policy.check",
        {"action": "FS.READ", "resource": "doc"},
    ),
    (
        "policy.empty_resource",
        "ctx.policy.check",
        {"action": "fs.read", "resource": ""},
    ),
    ("policy.non_string_action", "ctx.policy.check", {"action": 7, "resource": "doc"}),
]


def _ctx(
    tokens: dict[str, str] | None = None,
) -> tuple[PipelineCtx, list[tuple[str, dict[str, Any]]]]:
    """A ctx over a recording request double; every frame it would send is kept."""
    frames: list[tuple[str, dict[str, Any]]] = []

    async def request(method: str, params: dict[str, Any]) -> Any:
        frames.append((method, dict(params)))
        return {"ok": True}

    return PipelineCtx(request, tokens or {}, 0), frames


class TestCopiedContracts:
    """The SDK restates the frozen contract constants; a test holds them one."""

    def test_the_sdk_restates_the_frozen_contract_constants(self) -> None:
        import paa.pipelines.rpc_contracts as contracts

        assert client_module.CALL_AGENT_INTENTS == contracts.CALL_AGENT_INTENTS
        assert client_module.PAYLOAD_MAX_BYTES == contracts.PAYLOAD_MAX_BYTES
        assert client_module.GATE_QUESTION_MAX_BYTES == contracts.GATE_QUESTION_MAX_BYTES
        assert client_module.EVIDENCE_MAX_BYTES == contracts.EVIDENCE_MAX_BYTES
        assert client_module.IDEMPOTENCY_KEY_MAX_CHARS == contracts.IDEMPOTENCY_KEY_MAX_CHARS
        assert client_module.INTENT_MAX_CHARS == contracts.INTENT_MAX_CHARS
        assert client_module.IDENTIFIER_PATTERN == contracts.IDENTIFIER_PATTERN


class TestMessageParity:
    """A request the client refuses is named identically to the host's parse."""

    @pytest.mark.parametrize(("name", "method", "params"), _BAD, ids=[b[0] for b in _BAD])
    def test_the_client_refusal_is_the_frozen_parse_refusal(
        self, name: str, method: str, params: dict[str, Any]
    ) -> None:
        with pytest.raises(ValueError) as client_exc:
            _VALIDATORS[method](params)
        with pytest.raises(ValueError) as contract_exc:
            _PARSE[method](params)
        assert str(client_exc.value) == str(contract_exc.value)
        assert str(contract_exc.value).startswith(f"{method}: ")

    async def test_a_refusal_through_the_ctx_names_the_same_refusal(self) -> None:
        ctx, frames = _ctx()
        params = {"target": "sub.a", "intent": "sushi", "payload": {}, "idempotency_key": "k"}
        with pytest.raises(ValueError) as ctx_exc:
            await ctx.call_agent(
                params["target"], params["intent"], params["payload"], params["idempotency_key"]
            )
        with pytest.raises(ValueError) as contract_exc:
            CallAgentRequest.parse(params)
        assert str(ctx_exc.value) == str(contract_exc.value)
        assert frames == []  # never reached the wire


class TestBoundedRefusal:
    """A caller-controlled value never rides a refusal unbounded (§6.4)."""

    def test_a_megabyte_intent_is_refused_without_quoting_it(self) -> None:
        marker = "x" * 1_000_000
        with pytest.raises(ValueError) as client_exc:
            _VALIDATORS["ctx.call_agent"](
                {"target": "sub.a", "intent": marker, "payload": {}, "idempotency_key": "k"}
            )
        assert len(str(client_exc.value)) <= 200
        assert marker not in str(client_exc.value)

    async def test_a_megabyte_intent_refusal_through_the_ctx_stays_bounded(self) -> None:
        ctx, frames = _ctx()
        marker = "x" * 1_000_000
        with pytest.raises(ValueError) as ctx_exc:
            await ctx.call_agent("sub.a", marker, {}, "k")
        assert len(str(ctx_exc.value)) <= 200
        assert marker not in str(ctx_exc.value)
        assert frames == []  # refused before the wire

class TestCallAgent:
    """The reshaped ``ctx.call_agent``: closed shape, fail fast, no smuggling."""

    async def test_the_wire_frame_is_the_closed_request_plus_seq(self) -> None:
        ctx, frames = _ctx()
        reply = await ctx.call_agent("sub.researcher", "research", {"task": "dig"}, "idem-1")
        assert reply == {"ok": True}
        assert frames == [
            (
                "ctx.call_agent",
                {
                    "target": "sub.researcher",
                    "intent": "research",
                    "payload": {"task": "dig"},
                    "idempotency_key": "idem-1",
                    "seq": 1,
                },
            )
        ]

    async def test_the_payload_travels_as_a_copy_not_the_caller_object(self) -> None:
        ctx, frames = _ctx()
        payload = {"task": "dig"}
        await ctx.call_agent("sub.researcher", "research", payload, "idem-1")
        assert frames[0][1]["payload"] is not payload

    async def test_a_locally_refused_call_never_reaches_the_wire_or_burns_a_seq(self) -> None:
        ctx, frames = _ctx()
        with pytest.raises(ValueError, match=re.escape("ctx.call_agent: intent")):
            await ctx.call_agent("sub.researcher", "sushi", {}, "k")
        assert frames == []
        assert ctx.seq == 0
        await ctx.policy_check("fs.read", "doc")  # the next call is still seq 1
        assert ctx.seq == 1

    async def test_an_unknown_field_cannot_even_be_constructed_client_side(self) -> None:
        ctx, frames = _ctx()
        with pytest.raises(TypeError):
            await ctx.call_agent("sub.a", "research", {}, "k", sender="me")
        assert frames == []


class TestGate:
    """The reshaped ``ctx.gate``: question plus evidence, nothing else."""

    async def test_the_wire_frame_carries_question_and_evidence_only(self) -> None:
        ctx, frames = _ctx()
        await ctx.gate("shall we deploy?", {"risk": "low"})
        assert frames == [
            (
                "ctx.gate",
                {"question": "shall we deploy?", "evidence": {"risk": "low"}, "seq": 1},
            )
        ]

    async def test_an_oversized_question_is_refused_before_the_wire(self) -> None:
        ctx, frames = _ctx()
        with pytest.raises(ValueError, match=re.escape("ctx.gate: question exceeds")):
            await ctx.gate("x" * 5000, {})
        assert frames == []


class TestPolicyCheck:
    """The reshaped ``ctx.policy.check``: action and resource, host-derived context."""

    async def test_the_wire_frame_carries_action_and_resource_only(self) -> None:
        ctx, frames = _ctx()
        await ctx.policy_check("fs.read", "doc.2")
        assert frames == [
            ("ctx.policy.check", {"action": "fs.read", "resource": "doc.2", "seq": 1})
        ]

    async def test_a_non_identifier_action_is_refused_before_the_wire(self) -> None:
        ctx, frames = _ctx()
        with pytest.raises(
            ValueError, match=re.escape("ctx.policy.check: action is not a valid")
        ):
            await ctx.policy_check("FS.READ", "doc")
        assert frames == []


class TestRunScopedTokenChannel:
    """set_token/clear_token: the §6.3 bearer rides the reshaped calls only."""

    async def test_a_set_token_rides_every_reshaped_call(self) -> None:
        ctx, frames = _ctx()
        ctx.set_token("run-bearer-hex")
        await ctx.call_agent("sub.a", "research", {}, "k")
        await ctx.gate("q", {})
        await ctx.policy_check("fs.read", "doc")
        assert [params.get("token") for _, params in frames] == ["run-bearer-hex"] * 3

    async def test_clear_token_removes_the_bearer_and_the_param_goes_absent(self) -> None:
        ctx, frames = _ctx()
        ctx.set_token("run-bearer-hex")
        await ctx.policy_check("fs.read", "doc")
        ctx.clear_token()
        await ctx.policy_check("fs.read", "doc")
        assert frames[0][1]["token"] == "run-bearer-hex"
        assert "token" not in frames[1][1]

    async def test_the_env_capability_tokens_are_not_a_fallback_for_reshaped_calls(
        self,
    ) -> None:
        """No second authority representation: the reshaped surface carries
        only the run-scoped bearer, never a legacy per-capability token."""
        ctx, frames = _ctx(tokens={"call_agent": "legacy-capability-token"})
        await ctx.call_agent("sub.a", "research", {}, "k")
        assert "token" not in frames[0][1]

    async def test_untouched_methods_keep_their_env_token_channel(self) -> None:
        ctx, frames = _ctx(tokens={"think": "env-think-token"})
        await ctx.think("hello")
        assert frames[0][1]["token"] == "env-think-token"
        ctx.set_token("run-bearer-hex")
        await ctx.remember({"fact": "f"})  # ungranted capability: unchanged shape
        assert frames[1][1]["token"] is None
        assert "run-bearer-hex" not in json_of(frames[1])

    async def test_the_bearer_is_a_secret_the_client_never_strs(self) -> None:
        """Hygiene: the client journals nothing; the bearer never reaches a repr."""
        ctx, frames = _ctx()
        bearer = "deadbeef" * 8
        ctx.set_token(bearer)
        await ctx.call_agent("sub.a", "research", {}, "k")
        assert bearer not in repr(ctx)
        assert bearer not in str(ctx)
        # the only place it exists is the token param of the reshaped frame:
        assert [(params.get("token")) for _, params in frames] == [bearer]

    def test_set_token_refuses_an_empty_or_non_string_bearer(self) -> None:
        ctx, _ = _ctx()
        for bad in ("", None, 7):
            with pytest.raises(ValueError):
                ctx.set_token(bad)


class TestWireErrors:
    """Wire refusals keep mapping to RpcError through the reshaped methods.

    The wire frame → :class:`RpcError` mapping itself lives in ``serve``'s
    request closure (a reply carrying an ``error`` object raises before the
    ``ctx`` ever sees it) and is pinned end-to-end through the real
    host/child wire by ``tests/pipelines/test_rpc_host.py``'s ungranted-
    capability test. What this file owns: a mapped refusal delivered to the
    reshaped methods propagates as-is — the closed-shape validation must not
    mask it, and the code/message/data must ride along.
    """

    @staticmethod
    def _refusing_transport(
        frames: list[tuple[str, dict[str, Any]]],
    ) -> Callable[[str, dict[str, Any]], Awaitable[Any]]:
        """The transport as ``serve`` delivers it: a mapped refusal, raised."""

        async def request(method: str, params: dict[str, Any]) -> Any:
            frames.append((method, dict(params)))
            raise RpcError(
                -32006,
                "capability is not granted to this run",
                {"capability": "call_agent"},
            )

        return request

    async def test_a_wire_refusal_propagates_through_call_agent(self) -> None:
        frames: list[tuple[str, dict[str, Any]]] = []
        ctx = PipelineCtx(self._refusing_transport(frames), {}, 0)
        with pytest.raises(RpcError) as excinfo:
            await ctx.call_agent("sub.a", "research", {}, "k")
        assert excinfo.value.code == -32006
        assert excinfo.value.data == {"capability": "call_agent"}
        assert frames[0][0] == "ctx.call_agent"
        assert frames[0][1]["seq"] == 1  # the call was issued, then refused

    async def test_a_wire_refusal_propagates_through_gate_and_policy_check(self) -> None:
        frames: list[tuple[str, dict[str, Any]]] = []
        ctx = PipelineCtx(self._refusing_transport(frames), {}, 0)
        with pytest.raises(RpcError):
            await ctx.gate("q", {})
        with pytest.raises(RpcError):
            await ctx.policy_check("fs.read", "doc")
        assert [method for method, _ in frames] == ["ctx.gate", "ctx.policy.check"]


def json_of(frames: list[tuple[str, dict[str, Any]]], index: int = -1) -> str:
    """Serialize one recorded frame — the grep target of the hygiene test."""
    return json.dumps(frames[index])


def _init_frame() -> str:
    return json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "pipeline.initialize",
            "params": {"protocol": client_module.PROTOCOL_VERSION},
        }
    )


async def _serve_text(monkeypatch: pytest.MonkeyPatch, text: str) -> list[dict[str, Any]]:
    """Run ``serve()`` over ``text`` with a no-op pipeline; the replies it wrote."""
    monkeypatch.setenv(client_module.BEARER_ENV, "tok-test")

    async def noop_pipeline(
        ctx: PipelineCtx, objective: str, context: dict[str, Any]
    ) -> dict[str, Any]:
        return {"status": "completed", "summary": objective}

    writer = io.StringIO()
    await client_module.serve(
        noop_pipeline,
        name="test-pipe",
        version="0.1.0",
        stdin=io.StringIO(text),
        stdout=writer,
    )
    return [json.loads(line) for line in writer.getvalue().splitlines() if line.strip()]


@pytest.mark.parametrize(
    ("bad_frame", "expected_exc"),
    [
        (f'{{"jsonrpc":"2.0","id":1,"value":{"9" * 5000}}}', "ValueError"),
        # 70000 is the depth the #275 tests (test_protocol.py, test_server_dispatch.py)
        # use: 2000 levels still parses without RecursionError on Python 3.12+ C stacks.
        ("[" * 70000, "RecursionError"),
    ],
    ids=["oversized-int", "deeply-nested"],
)
async def test_serve_skips_malformed_json_frame_and_continues(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad_frame: str,
    expected_exc: str,
) -> None:
    """Non-JSONDecodeError failures (ValueError, RecursionError) must not kill serve()."""
    replies = await _serve_text(monkeypatch, f"{bad_frame}\n{_init_frame()}\n")

    assert len(replies) == 1
    assert replies[0]["id"] == 2
    assert replies[0]["result"]["name"] == "test-pipe"
    stderr = capsys.readouterr().err
    assert expected_exc in stderr
    assert bad_frame[:40] not in stderr


async def test_serve_does_not_swallow_a_failure_that_is_not_a_parse_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The loop tolerates exactly the documented parse refusals. Anything else
    raised while decoding a frame is a defect to surface, not junk to skip —
    the same closed tuple the MCP and ACP serve loops hold to (#275)."""

    def _broken_loads(_text: str) -> Any:
        raise RuntimeError("decoder is broken")

    monkeypatch.setattr(
        client_module,
        "json",
        SimpleNamespace(
            dumps=json.dumps, loads=_broken_loads, JSONDecodeError=json.JSONDecodeError
        ),
    )
    with pytest.raises(RuntimeError, match="decoder is broken"):
        await _serve_text(monkeypatch, f"{_init_frame()}\n")

