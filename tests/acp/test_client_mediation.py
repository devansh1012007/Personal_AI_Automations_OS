"""The client front: an external agent, contained and mediated (T2).

``AcpClient`` spawns the checked-in fake agent (``fake_agent.py`` — real
child process, real NDJSON, zero paa imports) behind a real
``SubprocessSandbox`` session and mediates the two things an ACP agent can
ask of its client. What is pinned here:

* **containment** — the agent runs in the spawned workspace, its whole tree
  dies with :meth:`AcpClient.close`, and nothing it does escapes the pipe;
* **mediation is deterministic and journalled** — a policy-violating tool
  call is refused *and* leaves ``TOOL_CALL_PROPOSED`` + ``TOOL_CALL_DENIED``
  rows in the ledger; a pre-allowed call is allowed and attested
  ``COMPLETED``; an unattended ``ask`` resolves to a recorded
  ``denied_unattended`` refusal, the recorder proxy's semantics;
* **fs serving is the same jail** — an in-scope read is served, a
  ``.git`` read is refused, both journalled;
* **streaming and cancel** — updates reach the caller's sink while the turn
  runs, and a cancel resolves the turn as ``cancelled`` without killing the
  session or the process.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pytest

from paa.acp.client import (
    AcpClient,
    _journal_session_id,
    _outcome_sha256,
    _result_of,
    _select_permission_option,
)
from paa.acp.protocol import INTERNAL_ERROR, INVALID_PARAMS, AcpError
from paa.coder.fs_read_tools import MAX_READ_BYTES
from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
from paa.core.types import EventType
from paa.sandbox.subprocess_backend import SubprocessSandbox

from .conftest import HERE

#: The fake agent's streamed chunks in the ``stream`` scenario.
STREAM_CHUNKS = ["chunk-0", "chunk-1", "chunk-2", "chunk-3"]


async def _wait_pid_gone(pid: int, *, timeout_seconds: float = 10.0) -> None:
    """Poll until the pid is dead — bounded, because a tree that never dies
    must fail the test rather than hang it."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        if time.monotonic() > deadline:
            pytest.fail(f"agent pid {pid} still alive {timeout_seconds}s after close()")
        await asyncio.sleep(0.05)


class MediatedAgent:
    """One spawned fake agent behind the real client adapter."""

    def __init__(self, client: AcpClient, updates: list[dict[str, Any]]) -> None:
        self.client = client
        self.updates = updates

    async def final_report(self) -> dict[str, Any]:
        """The agent's last message chunk parsed as JSON — its observation
        of the mediation, the only out-of-band channel it has."""
        texts = [
            u["update"]["content"]["text"]
            for u in self.updates
            if u["update"]["sessionUpdate"] == "agent_message_chunk"
        ]
        report = json.loads(texts[-1])
        assert isinstance(report, dict)
        return report


async def drive(
    ledger: Any,
    tmp_path: Path,
    *,
    scenario: str,
    policy: ToolPermissionPolicy | None = None,
    prompt: str = "do the thing",
    tool_name: str = "bash",
    tool_command: str = "curl http://example.invalid/",
    workspace_files: dict[str, str] | None = None,
) -> MediatedAgent:
    """Spawn the fake agent under the sandbox and drive one full turn."""
    workspace = tmp_path / "agent-ws"
    workspace.mkdir()
    for name, content in (workspace_files or {}).items():
        target = workspace / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    updates: list[dict[str, Any]] = []

    async def on_update(update: dict[str, Any]) -> None:
        updates.append(update)

    # An empty tool name cannot ride in the command line — SandboxSpec
    # refuses empty argv elements (rightly: an argv slot that is the empty
    # string is a quoting bug, not a name) — so the fake agent takes it as a
    # flag instead and the *protocol* carries the empty name, which is where
    # an unclassifiable tool call actually lives.
    command: tuple[str, ...] = (
        sys.executable,
        str(HERE / "fake_agent.py"),
        "--scenario",
        scenario,
        "--workspace",
        str(workspace),
        "--tool-command",
        tool_command,
    )
    command += ("--tool-name", tool_name) if tool_name else ("--unnamed-tool",)
    client = AcpClient(
        command,
        policy=policy or ToolPermissionPolicy(mode=PermissionMode.ASK),
        ledger=ledger,
    )
    sandbox = SubprocessSandbox()
    await client.start(sandbox, workspace=workspace, timeout_seconds=None)
    try:
        await client.initialize()
        session_id = await client.new_session()
        stop = await client.prompt(session_id, prompt, on_update=on_update)
        assert stop == "end_turn", f"the turn stopped early: {stop!r}"
    finally:
        await client.close()
    return MediatedAgent(client, updates)


async def tool_events(ledger: Any, kind: EventType) -> list[Any]:
    """Every tool-call row of one kind, newest first (the client journals a
    fresh lineage per mediated call, so the sweep is the only way in)."""
    from datetime import UTC, datetime

    return await ledger.events_since(
        datetime(1970, 1, 1, tzinfo=UTC), event_types=[kind], descending=True
    )


class TestEndToEnd:
    async def test_handshake_session_and_streamed_updates(
        self, ledger, tmp_path
    ) -> None:
        agent = await drive(ledger, tmp_path, scenario="stream")
        assert agent.client.agent_capabilities == {}
        texts = [
            u["update"]["content"]["text"]
            for u in agent.updates
            if u["update"]["sessionUpdate"] == "agent_message_chunk"
        ]
        assert texts == STREAM_CHUNKS
        # Every update names the session the client created with the agent.
        assert {u["sessionId"] for u in agent.updates} == {"fake-agent-session"}

    async def test_close_kills_the_whole_session(self, ledger, tmp_path) -> None:
        """Teardown is the sandbox's whole-tree kill: the pid is gone once
        close() returns, not merely 'reaped eventually'."""
        workspace = tmp_path / "ws"
        workspace.mkdir()
        client = AcpClient(
            (
                sys.executable,
                str(HERE / "fake_agent.py"),
                "--scenario",
                "stream",
                "--workspace",
                str(workspace),
            ),
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
            ledger=ledger,
        )
        await client.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
        session = client._session
        assert session is not None and session.pid is not None
        pid = session.pid
        result = await client.close()
        assert result is not None
        await _wait_pid_gone(pid)
        # close() is idempotent: a second call is a quiet no-op, not an error.
        await client.close()


class TestPermissionMediation:
    async def test_a_policy_violating_call_is_refused_and_journalled(
        self, ledger, tmp_path
    ) -> None:
        """Mode ASK with no rules: an external agent's bash curl ask is an
        unattended ask — denied, recorded as ``denied_unattended``."""
        agent = await drive(ledger, tmp_path, scenario="permission")
        report = await agent.final_report()
        outcome = report["permission"]["result"]["outcome"]
        assert outcome["outcome"] == "selected"
        assert outcome["optionId"] == "reject-1"

        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert proposed and proposed[0].payload["tool"] == "bash"
        assert denied, "the refusal was not journalled"
        assert "denied_unattended" in denied[0].payload["reason"]
        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert not completed, "a refused call must not be attested completed"

    async def test_a_pre_allowed_call_is_allowed_and_attested(
        self, ledger, tmp_path
    ) -> None:
        policy = ToolPermissionPolicy(
            mode=PermissionMode.ASK, allow=["bash(git status*)"]
        )
        agent = await drive(
            ledger,
            tmp_path,
            scenario="permission",
            policy=policy,
            tool_command="git status --short",
        )
        report = await agent.final_report()
        outcome = report["permission"]["result"]["outcome"]
        assert outcome == {"outcome": "selected", "optionId": "allow-1"}

        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert completed and completed[0].payload["tool"] == "bash"
        # The COMPLETED row's hash attests exactly the bytes the agent could
        # have received — the one payload object built once, sent, hashed.
        assert (
            completed[0].payload["result_sha256"]
            == _outcome_sha256(report["permission"]["result"])
        )
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert not denied

    async def test_an_ask_rule_under_bypass_still_resolves_to_a_refusal(
        self, ledger, tmp_path
    ) -> None:
        """Bypass skips prompts, not safety rules: an explicit ask rule
        forces the ask, and an unattended ask is a recorded denial."""
        policy = ToolPermissionPolicy(
            mode=PermissionMode.BYPASS, ask=["bash(curl *)"]
        )
        agent = await drive(ledger, tmp_path, scenario="permission", policy=policy)
        report = await agent.final_report()
        outcome = report["permission"]["result"]["outcome"]
        assert outcome["optionId"] == "reject-1"
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert "denied_unattended" in denied[0].payload["reason"]

    async def test_a_denying_policy_selects_the_reject_option(
        self, ledger, tmp_path
    ) -> None:
        policy = ToolPermissionPolicy(mode=PermissionMode.ASK, deny=["bash(curl *)"])
        agent = await drive(ledger, tmp_path, scenario="permission", policy=policy)
        report = await agent.final_report()
        outcome = report["permission"]["result"]["outcome"]
        assert outcome["optionId"] == "reject-1"
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert "denied by policy" in denied[0].payload["reason"]


class TestOptionSelection:
    """The fail-closed table: never approve through a door the agent did
    not open, never guess when no door exists."""

    def test_an_allow_verdict_prefers_the_allow_option(self) -> None:
        options = [
            {"kind": "reject_once", "optionId": "r"},
            {"kind": "allow_always", "optionId": "a"},
        ]
        assert _select_permission_option(options, allow=True) == (
            "selected", "a", "allow_always"
        )

    def test_a_deny_verdict_takes_the_reject_option(self) -> None:
        options = [
            {"kind": "allow_once", "optionId": "a"},
            {"kind": "reject_once", "optionId": "r"},
        ]
        assert _select_permission_option(options, allow=False) == (
            "selected", "r", "reject_once"
        )

    def test_an_allow_verdict_with_no_allow_option_falls_back_to_reject(self) -> None:
        options = [{"kind": "reject_once", "optionId": "r"}]
        assert _select_permission_option(options, allow=True) == (
            "selected", "r", "reject_once"
        )

    def test_no_usable_option_at_all_is_cancelled(self) -> None:
        assert _select_permission_option([], allow=True) == ("cancelled", None, None)
        assert _select_permission_option(
            [{"kind": "allow_once", "optionId": "a"}], allow=False
        ) == ("cancelled", None, None)

    def test_an_option_without_an_id_is_not_selectable(self) -> None:
        options = [{"kind": "allow_once"}, {"kind": "reject_once", "optionId": "r"}]
        assert _select_permission_option(options, allow=True) == (
            "selected", "r", "reject_once"
        )


class TestFsMediation:
    async def test_in_scope_reads_are_served_and_git_reads_are_refused(
        self, ledger, tmp_path
    ) -> None:
        agent = await drive(
            ledger,
            tmp_path,
            scenario="fs",
            workspace_files={
                "notes.txt": "the agent may read this",
                ".git/config": "[core]\n\trepositoryformatversion = 0\n",
            },
        )
        report = await agent.final_report()
        assert report["fs"]["good"]["result"] == {"content": "the agent may read this"}
        assert report["fs"]["git"]["error"]["code"] == -32602

        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert completed and completed[0].payload["tool"] == "fs/read_text_file"
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert denied and denied[0].payload["tool"] == "fs/read_text_file"


class TestTheFsReadTruncationMarker:
    """A capped read is *marked*, never silent — the server front's rule.

    ``read_scoped_text_file`` caps at 64 KB and returns ``truncated``; the
    ACP result object has no truncation field, so the marker rides ``_meta``
    (the server front marks it there). The client front used to drop the
    marker: an agent reading a large file received a 64 KB prefix believing
    it was the whole file — the exact cross-front drift the shared helper's
    docstring warns about. Since issue #285 the marker travels with its
    continuation cursor (``nextOffset``): the offset the agent passes back
    as ``offset`` to page past the cap.
    """

    @staticmethod
    def _client() -> AcpClient:
        return AcpClient(("true",), policy=ToolPermissionPolicy(mode=PermissionMode.ASK))

    async def test_a_capped_read_is_marked_on_meta(self, tmp_path: Path) -> None:
        client = self._client()
        client._workspace = tmp_path
        (tmp_path / "big.txt").write_text("x" * (MAX_READ_BYTES + 10))
        response = await client._serve_fs_read(1, {"path": str(tmp_path / "big.txt")})
        result = response["result"]
        assert result["content"] == "x" * MAX_READ_BYTES
        assert result["_meta"] == {"truncated": True, "nextOffset": MAX_READ_BYTES}

    async def test_a_whole_read_carries_no_meta(self, tmp_path: Path) -> None:
        client = self._client()
        client._workspace = tmp_path
        (tmp_path / "small.txt").write_text("small")
        response = await client._serve_fs_read(1, {"path": str(tmp_path / "small.txt")})
        assert response["result"] == {"content": "small"}

    async def test_the_offset_parameter_pages_past_the_cap(
        self, tmp_path: Path
    ) -> None:
        client = self._client()
        client._workspace = tmp_path
        (tmp_path / "big.txt").write_text("a" * MAX_READ_BYTES + "b" * 10)
        first = await client._serve_fs_read(1, {"path": str(tmp_path / "big.txt")})
        assert first["result"]["_meta"] == {
            "truncated": True,
            "nextOffset": MAX_READ_BYTES,
        }
        second = await client._serve_fs_read(
            2, {"path": str(tmp_path / "big.txt"), "offset": MAX_READ_BYTES}
        )
        # The paged window reaches the tail, and a whole window carries no
        # ``_meta`` at all — paging simply ends.
        assert second["result"] == {"content": "b" * 10}


class TestTheJournalIdsAreMinted:
    """The journal's ``session:call_id:kind`` discriminator is minted here.

    The agent's ``toolCallId``/``sessionId`` are opaque, spec-legal strings.
    Trusting them in the discriminator meant a ``:`` aborted the journal (and
    the ask died as INTERNAL_ERROR instead of a mediated decision), and a
    *reused* ``toolCallId`` deduped a second, different ask into the first
    call's rows. The MCP server mints its call id; so does this file's fs
    path; now the permission path does too, and the session id is
    neutralised.
    """

    @staticmethod
    def _ask(
        *,
        session_id: str = "agent:session:7",
        tool_call_id: str = "call:1",
        command: str = "curl http://example.invalid/",
        request_id: int = 1,
    ) -> dict[str, Any]:
        return {
            "sessionId": session_id,
            "toolCall": {
                "toolCallId": tool_call_id,
                "name": "bash",
                "rawInput": {"command": command},
            },
            "options": [
                {"kind": "allow_once", "optionId": "allow-1"},
                {"kind": "reject_once", "optionId": "reject-1"},
            ],
        }

    @staticmethod
    def _client(ledger) -> AcpClient:
        return AcpClient(
            ("true",),
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
            ledger=ledger,
        )

    async def test_colons_in_agent_ids_cannot_break_or_steal_the_journal(
        self, ledger, tmp_path
    ) -> None:
        client = self._client(ledger)
        # Pre-fix, ``_validate_ids`` raised on both ids: the ValueError
        # propagated out of journal.before and the ask was answered
        # INTERNAL_ERROR — mediation silently disabled.
        response = await client._mediate_permission(1, self._ask())
        outcome = response["result"]["outcome"]
        assert outcome["outcome"] == "selected"
        assert outcome["optionId"] == "reject-1"  # unattended ask → recorded denial

        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert denied, "the ask was not journalled at all"
        payload = denied[0].payload
        # Neutralised by percent-encoding: no `:`, and reversibly so —
        # distinct agent ids cannot share one key (the class below).
        assert payload["session_id"] == "agent%3Asession%3A7"
        assert payload["call_id"] != "call:1"  # minted, not the agent's
        assert ":" not in payload["call_id"]

    async def test_a_reused_tool_call_id_journals_each_ask(self, ledger, tmp_path) -> None:
        client = self._client(ledger)
        await client._mediate_permission(1, self._ask(command="cmd one", tool_call_id="call-1"))
        await client._mediate_permission(2, self._ask(command="cmd two", tool_call_id="call-1"))

        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        assert len(proposed) == 2, "a second ask was deduped into the first call's rows"
        assert len({e.payload["args_sha256"] for e in proposed}) == 2
        assert len({e.payload["call_id"] for e in proposed}) == 2

    async def test_session_ids_the_sanitiser_used_to_fold_journal_apart(
        self, ledger, tmp_path
    ) -> None:
        """``a:b`` and ``a_b`` are distinct ids; the old ``_``
        substitution wrote both as ``a_b`` — two agents sharing one audit
        namespace, the quiet collapse the issue #284 fix closes."""
        client = self._client(ledger)
        await client._mediate_permission(1, self._ask(session_id="a:b"))
        await client._mediate_permission(2, self._ask(session_id="a_b"))

        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        assert len(proposed) == 2, "the second ask was folded into the first's rows"
        session_ids = {e.payload["session_id"] for e in proposed}
        assert session_ids == {"a%3Ab", "a_b"}
        assert all(":" not in s for s in session_ids)


class TestTheSessionIdEncodingIsInjective:
    """The journal-side session id is a *reversible* encoding, not a rewrite.

    The old sanitiser replaced ``:`` with ``_`` — a many-to-one mapping,
    so ``a:b`` and ``a_b`` shared one journal namespace. The fix is
    percent-encoding with nothing left safe: injective on ids (distinct
    ids stay distinct keys), ``:``-free by construction (the
    discriminator's split stays unambiguous), and reversible through
    :func:`urllib.parse.unquote`, so nothing is lost that the wire still
    carries.
    """

    def test_ids_that_collided_under_the_old_sanitiser_stay_distinct(self) -> None:
        colon = _journal_session_id({"sessionId": "a:b"})
        underscore = _journal_session_id({"sessionId": "a_b"})
        assert colon != underscore  # pre-fix, both sanitised to "a_b"
        assert ":" not in colon and ":" not in underscore

    def test_the_encoding_is_injective_and_reversible(self) -> None:
        ids = ["agent:session:7", "agent_session_7", "a%3Ab", "seän:1", "acp"]
        keys = [_journal_session_id({"sessionId": session_id}) for session_id in ids]
        assert len(set(keys)) == len(ids)
        for session_id, key in zip(ids, keys, strict=True):
            assert unquote(key) == session_id

    def test_a_missing_or_unusable_session_id_keeps_the_default_namespace(self) -> None:
        assert _journal_session_id({}) == "acp"
        assert _journal_session_id({"sessionId": ""}) == "acp"
        assert _journal_session_id({"sessionId": None}) == "acp"


class TestMalformedErrorReplies:
    """The reply's ``error`` is an agent's field, read blind.

    A malformed one used to crash the parsing itself — ``AttributeError``
    out of a ``.get`` on a bare string, ``ValueError`` out of a blind
    ``int()`` on a non-numeric code — so a broken agent turned the
    client's typed fault surface into an unrelated traceback. Every
    malformed shape now resolves to the :class:`AcpError` the callers
    already catch: the code defaults to ``INTERNAL_ERROR``, and whatever
    text the object carried survives as the message.
    """

    def test_a_bare_string_error_is_an_acp_error_not_an_attribute_error(self) -> None:
        with pytest.raises(AcpError) as raised:
            _result_of({"error": "the agent exploded"}, "session/prompt")
        assert raised.value.code == INTERNAL_ERROR
        assert raised.value.message == "the agent exploded"

    def test_a_non_numeric_code_is_internal_error_not_a_value_error(self) -> None:
        with pytest.raises(AcpError) as raised:
            _result_of(
                {"error": {"code": "not-a-code", "message": "no session"}},
                "session/prompt",
            )
        assert raised.value.code == INTERNAL_ERROR
        assert raised.value.message == "no session"

    def test_an_int_like_code_keeps_the_agents_verdict(self) -> None:
        """A numeric string or float code keeps its meaning: only the
        shape it arrived in was wrong, not the code the agent meant."""
        for code in ("-32000", -32000.0):
            with pytest.raises(AcpError) as raised:
                _result_of({"error": {"code": code, "message": "no session"}}, "session/prompt")
            assert raised.value.code == -32000
            assert raised.value.message == "no session"

    def test_a_well_formed_error_passes_through_untouched(self) -> None:
        with pytest.raises(AcpError) as raised:
            _result_of({"error": {"code": -32000, "message": "no session"}}, "session/prompt")
        assert raised.value.code == -32000
        assert raised.value.message == "no session"

    def test_an_error_object_without_usable_text_states_its_shape(self) -> None:
        with pytest.raises(AcpError) as raised:
            _result_of({"error": {"code": -32000}}, "session/prompt")
        assert raised.value.code == -32000
        assert "agent error" in raised.value.message
        assert "-32000" in raised.value.message

    def test_a_non_object_non_string_error_is_stated_not_crashed_on(self) -> None:
        for error in (42, None, ["boom"]):
            with pytest.raises(AcpError) as raised:
                _result_of({"error": error}, "session/prompt")
            assert raised.value.code == INTERNAL_ERROR
            assert "agent error" in raised.value.message

    def test_a_result_reply_still_returns_its_result(self) -> None:
        result = {"stopReason": "end_turn"}
        assert _result_of({"result": result}, "session/prompt") == result


class TestClientEnvelope:
    async def test_a_version_mismatching_agent_is_refused_at_wiring_time(
        self, ledger, tmp_path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        client = AcpClient(
            (
                sys.executable,
                str(HERE / "fake_agent.py"),
                "--scenario",
                "badversion",
                "--workspace",
                str(workspace),
            ),
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
            ledger=ledger,
        )
        await client.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
        try:
            with pytest.raises(AcpError) as raised:
                await client.initialize()
            assert "speaks ACP major version" in str(raised.value)
        finally:
            await client.close()

    async def test_an_unknown_agent_method_gets_the_honest_error(
        self, ledger, tmp_path
    ) -> None:
        agent = await drive(ledger, tmp_path, scenario="unknown")
        report = await agent.final_report()
        assert report["unknown"]["error"]["code"] == -32601


class TestClientCancel:
    async def test_cancel_reaches_the_agent_and_resolves_the_turn(
        self, ledger, tmp_path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        updates: list[dict[str, Any]] = []
        client = AcpClient(
            (
                sys.executable,
                str(HERE / "fake_agent.py"),
                "--scenario",
                "slow",
                "--workspace",
                str(workspace),
            ),
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
            ledger=ledger,
        )
        await client.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
        try:
            await client.initialize()
            session_id = await client.new_session()

            async def on_update(update: dict[str, Any]) -> None:
                updates.append(update)

            turn = asyncio.create_task(
                client.prompt(session_id, "take your time", on_update=on_update)
            )
            deadline = time.monotonic() + 10.0
            while len(updates) < 2:
                assert time.monotonic() < deadline, "the agent streamed no updates"
                await asyncio.sleep(0.05)
            seen_at_cancel = len(updates)
            await client.cancel(session_id)
            stop = await asyncio.wait_for(turn, timeout=10.0)
            assert stop == "cancelled"
            # The agent honoured the cancel: the stream stopped soon after,
            # not 200 ticks later.
            assert len(updates) <= seen_at_cancel + 2

            # The session is still usable for a second, uncancelled turn.
            updates.clear()
            stop = await asyncio.wait_for(
                client.prompt(session_id, "one more", on_update=on_update),
                timeout=10.0,
            )
            assert stop == "end_turn"
        finally:
            result = await client.close()
        assert result is not None


class TestUnattendedPolicyWiring:
    async def test_a_call_with_no_tool_name_fails_closed_without_a_policy_lookup(
        self, ledger, tmp_path
    ) -> None:
        """The unnamed ask never reaches the policy: the refusal is stated
        once, in the journal, without classifying an unclassifiable call."""
        agent = await drive(
            ledger,
            tmp_path,
            scenario="permission",
            policy=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            tool_name="",
        )
        report = await agent.final_report()
        outcome = report["permission"]["result"]["outcome"]
        assert outcome == {"outcome": "selected", "optionId": "reject-1"}
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert denied[0].payload["tool"] == "unnamed"
        assert "cannot classify" in denied[0].payload["reason"]


class TestTheSingleTurnGuard:
    """One turn runs at a time per session (the docstring's stated rule).

    A second concurrent ``prompt()`` used to register over the first turn's
    sink and steal its updates; the guard refuses it with ``INVALID_PARAMS``
    — the same rule the server front enforces — before any state moves.
    """

    async def test_a_second_prompt_while_a_turn_is_in_flight_is_refused(
        self,
    ) -> None:
        client = AcpClient(("true",), policy=ToolPermissionPolicy(mode=PermissionMode.ASK))
        client._live_turns.add("session-1")
        with pytest.raises(AcpError) as raised:
            await client.prompt("session-1", "hello", on_update=None)
        assert raised.value.code == INVALID_PARAMS
        # The refusal does not consume the in-flight registration: the live
        # turn keeps its guard until its own prompt() unwinds it.
        assert "session-1" in client._live_turns


class TestTheLedgerAttestsTheSelectedOption:
    """The journal outcome follows the option actually selected (#274).

    An ALLOW verdict is what the policy wanted, not what the agent got: when
    the agent offered no allow option, the mediator fails closed — onto a
    reject option, or to ``cancelled`` when not even a reject door exists —
    and the agent is told no. The ledger must say what the agent was told:
    a DENIED row whose reason names the actual outcome, never a COMPLETED
    row attesting an approval that never crossed the wire (the pre-fix bug:
    the old journal recorded COMPLETED whenever the verdict was ALLOW,
    whatever option had actually been selected).
    """

    @staticmethod
    def _client(ledger) -> AcpClient:
        return AcpClient(
            ("true",),
            policy=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            ledger=ledger,
        )

    @staticmethod
    def _ask(options: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "sessionId": "agent-session-9",
            "toolCall": {
                "toolCallId": "call-9",
                "name": "bash",
                "rawInput": {"command": "git status --short"},
            },
            "options": options,
        }

    async def test_an_allow_verdict_with_only_reject_options_journals_denied(
        self, ledger
    ) -> None:
        """The no-allow-option case the issue demands: the policy allowed
        the call, the agent offered only reject doors, and the mediator
        failed closed onto one — the journal records the refusal the agent
        actually received, not a completion."""
        client = self._client(ledger)
        response = await client._mediate_permission(
            7, self._ask([{"kind": "reject_once", "optionId": "reject-1"}])
        )
        sent = response["result"]
        assert sent == {"outcome": {"outcome": "selected", "optionId": "reject-1"}}

        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert not completed, "a fail-closed rejection was attested completed"
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert denied, "the fail-closed rejection was not journalled"
        reason = denied[0].payload["reason"]
        # The reason names the actual outcome: the reject option the agent got.
        assert "no allow option" in reason
        assert "reject_once" in reason and "'reject-1'" in reason

    async def test_a_cancelled_allow_journals_denied(self, ledger) -> None:
        """The cancelled-when-nothing-usable case: the agent offered an
        allow-kind door it never really opened (no optionId) and no reject
        door at all, so the allow verdict resolves to ``cancelled`` — a
        refusal on the wire, and the journal says so instead of attesting a
        completion."""
        client = self._client(ledger)
        response = await client._mediate_permission(7, self._ask([{"kind": "allow_once"}]))
        sent = response["result"]
        assert sent == {"outcome": {"outcome": "cancelled"}}

        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert not completed, "the cancelled allow was attested completed"
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert denied, "the cancelled allow was not journalled"
        assert "cancelled" in denied[0].payload["reason"]


async def test_initialize_advertises_read_only_client_capabilities(
    ledger: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``clientCapabilities`` advertises ``fs.readTextFile`` only — no write/terminal (#304)."""
    from paa.acp.protocol import PROTOCOL_VERSION

    captured: dict[str, Any] = {}

    async def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 10.0,
    ) -> dict[str, Any]:
        captured["method"] = method
        captured["params"] = params or {}
        return {
            "jsonrpc": "2.0",
            "id": 0,
            "result": {"protocolVersion": PROTOCOL_VERSION, "agentCapabilities": {}},
        }

    client = AcpClient(
        ("true",),
        policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
        ledger=ledger,
    )
    monkeypatch.setattr(client, "call", fake_call)
    await client.initialize()

    assert captured["method"] == "initialize"
    caps = captured["params"]["clientCapabilities"]
    assert caps == {"fs": {"readTextFile": True}}
    assert "writeTextFile" not in caps["fs"]
    assert "terminal" not in caps


class TestTheWriteResidual:
    """#304's acceptance half the loopback can attest: an agent's write
    crosses PAA's boundary only as ``session/request_permission`` — the one
    ask the client mediates — never as a served fs or terminal method. The
    agent's own half (that it *sends* the ask before writing) is a per-agent
    fact, pinned against the installed build by the opt-in
    ``tests/acp/test_opencode_permission_ask_live.py``.
    """

    async def test_a_write_tool_call_is_mediated_only_through_the_permission_ask(
        self, ledger, tmp_path
    ) -> None:
        """An agent's file-write ask under unattended ASK is denied and
        journalled PROPOSED + DENIED — never attested COMPLETED — and only
        the policy's explicit pre-allow lets a write through."""
        agent = await drive(
            ledger,
            tmp_path,
            scenario="permission",
            tool_name="write",
            tool_command="notes.txt",
        )
        report = await agent.final_report()
        assert report["permission"]["result"]["outcome"] == {
            "outcome": "selected",
            "optionId": "reject-1",
        }
        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        denied = await tool_events(ledger, EventType.TOOL_CALL_DENIED)
        assert proposed and proposed[0].payload["tool"] == "write"
        assert denied and "denied_unattended" in denied[0].payload["reason"]
        assert not await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)

        (tmp_path / "allowed").mkdir()
        allowed = await drive(
            ledger,
            tmp_path / "allowed",
            scenario="permission",
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK, allow=["write*"]),
            tool_name="write",
            tool_command="notes.txt",
        )
        report = await allowed.final_report()
        assert report["permission"]["result"]["outcome"] == {
            "outcome": "selected",
            "optionId": "allow-1",
        }
        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert completed and completed[0].payload["tool"] == "write"

    async def test_a_write_or_terminal_request_cannot_ride_the_fs_door(
        self, ledger, tmp_path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The client serves ``fs/read_text_file`` only: a write or terminal
        request the agent sends as a *method* is answered -32601, so no write
        can be mediated as if it were a read."""
        workspace = tmp_path / "ws"
        workspace.mkdir()
        client = AcpClient(
            (
                sys.executable,
                str(HERE / "fake_agent.py"),
                "--scenario",
                "stream",
                "--workspace",
                str(workspace),
            ),
            policy=ToolPermissionPolicy(mode=PermissionMode.ASK),
            ledger=ledger,
        )
        await client.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
        try:
            await client.initialize()
            sent: list[dict[str, Any]] = []

            async def capture(message: dict[str, Any]) -> None:
                sent.append(message)

            monkeypatch.setattr(client, "_send", capture)
            for method, params in (
                (
                    "fs/writeTextFile",
                    {"path": str(workspace / "out.txt"), "content": "written"},
                ),
                ("terminal/create", {"command": "echo hi"}),
            ):
                await client._serve_agent_request(
                    {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
                )
            assert [reply["error"]["code"] for reply in sent] == [-32601, -32601]
            assert "fs/read_text_file" in sent[0]["error"]["message"]
            assert not (workspace / "out.txt").exists()
        finally:
            await client.close()


class TestJournalLineageCorrelation:
    """Mediated tool calls link to the spawning invocation's correlation_id."""

    @staticmethod
    def _client(
        ledger: Any,
        workspace: Path,
        *,
        correlation_id: uuid.UUID | None = None,
    ) -> AcpClient:
        client = AcpClient(
            ("unused-agent",),
            policy=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            ledger=ledger,
            correlation_id=correlation_id,
        )
        client._workspace = workspace
        return client

    @staticmethod
    def _ask() -> dict[str, Any]:
        return {
            "sessionId": "agent-session-corr",
            "toolCall": {
                "toolCallId": "call-corr",
                "name": "bash",
                "rawInput": {"command": "git status --short"},
            },
            "options": [{"kind": "allow_once", "optionId": "allow-1"}],
        }

    async def test_provided_correlation_id_links_permission_and_fs_read_events(
        self, ledger, tmp_path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "note.txt").write_text("hello")
        lineage = uuid.uuid4()
        client = self._client(ledger, workspace, correlation_id=lineage)

        await client._mediate_permission(1, self._ask())
        await client._serve_fs_read(
            2,
            {"sessionId": "agent-session-corr", "path": str(workspace / "note.txt")},
        )

        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        completed = await tool_events(ledger, EventType.TOOL_CALL_COMPLETED)
        assert len(proposed) == 2
        assert len(completed) == 2
        assert {event.correlation_id for event in proposed} == {lineage}
        assert {event.correlation_id for event in completed} == {lineage}

    async def test_omitted_correlation_id_keeps_fresh_lineage_per_call(
        self, ledger, tmp_path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        (workspace / "note.txt").write_text("hello")
        client = self._client(ledger, workspace)

        await client._mediate_permission(1, self._ask())
        await client._serve_fs_read(
            2,
            {"sessionId": "agent-session-corr", "path": str(workspace / "note.txt")},
        )

        proposed = await tool_events(ledger, EventType.TOOL_CALL_PROPOSED)
        assert len(proposed) == 2
        assert proposed[0].correlation_id != proposed[1].correlation_id

    def test_bind_correlation_id_rejects_conflicting_rebind(self, ledger, tmp_path) -> None:
        first = uuid.uuid4()
        second = uuid.uuid4()
        client = self._client(ledger, tmp_path, correlation_id=first)

        client.bind_correlation_id(first)  # idempotent
        assert client.correlation_id == first

        with pytest.raises(RuntimeError, match="already bound"):
            client.bind_correlation_id(second)
        assert client.correlation_id == first

    async def test_exchange_facade_passes_its_correlation_id_to_acp_client(
        self, ledger, tmp_path, monkeypatch
    ) -> None:
        import paa.acp.client as acp_client_mod
        from paa.pipelines.acp_client import AcpExchangeFacade

        expected = uuid.uuid4()
        captured: dict[str, Any] = {}

        class _FakeJournal:
            run_id = expected

        class _FakeAcpClient:
            def __init__(self, command: tuple[str, ...], **kwargs: Any) -> None:
                self.agent_capabilities: dict[str, Any] = {}
                captured["command"] = command
                captured.update(kwargs)

            async def start(self, *args: Any, **kwargs: Any) -> None:
                return None

            async def initialize(self, **kwargs: Any) -> None:
                return None

            async def new_session(self, **kwargs: Any) -> str:
                return "sess-1"

            async def prompt(self, *args: Any, **kwargs: Any) -> str:
                return "end_turn"

            async def close(self) -> None:
                return None

        monkeypatch.setattr(acp_client_mod, "AcpClient", _FakeAcpClient)
        fake_journal: Any = _FakeJournal()
        facade = AcpExchangeFacade(
            journal=fake_journal,
            sandbox=SubprocessSandbox(),
            workspace=tmp_path,
            ledger=ledger,
        )
        await facade._drive(
            ("agent-bin",),
            prompt="hello",
            on_update=None,
            timeout_s=5,
            memory_mb=64,
        )
        assert captured["correlation_id"] == expected
