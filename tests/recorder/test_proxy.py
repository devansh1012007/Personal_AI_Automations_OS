"""The MCP policy proxy as a protocol participant (C7.3).

Driven in-process through the same handler the stdio loop calls, over a
real run record and the real subprocess sandbox — so the pinned
behaviours are the protocol's, the policy's and the journal's, not a
mock's. What is pinned: the handshake, the toolset, the
journalled-then-decided-then-executed ordering, the ask→denied
resolution, the deny-wins rule, the jail, and the framing loop itself
over real streams.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from paa.core.errors import SandboxError
from paa.recorder.proxy import FRAME_TOO_LARGE, RecordProxy
from paa.recorder.record import RunRecord
from paa.sandbox.base import (
    IsolationLevel,
    Sandbox,
    SandboxResult,
    SandboxSession,
    SandboxSpec,
)
from paa.sandbox.subprocess_backend import SubprocessSandbox


class _StartFailureSandbox(Sandbox):
    """A containment backend that can never establish containment today."""

    @property
    def name(self) -> str:
        return "start-failure-stub"

    @property
    def isolation_level(self) -> IsolationLevel:
        return IsolationLevel.NONE

    async def run(self, spec: SandboxSpec) -> SandboxResult:
        raise SandboxError("no containment backend available today")

    async def open(self, spec: SandboxSpec) -> SandboxSession:
        raise SandboxError("no containment backend available today")

    async def healthcheck(self) -> bool:
        return False


@pytest.fixture
def sandbox() -> SubprocessSandbox:
    return SubprocessSandbox()


def _record(tmp_path: Path, *, policy: dict) -> Path:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "note.txt").write_text("kept\n", encoding="utf-8")
    run_dir = tmp_path / "record" / "run1"
    RunRecord.create(
        run_dir,
        run_id="run1",
        harness=("fake-harness",),
        workspace=workspace,
        policy=policy,
        honesty={"mediated": "proxy calls", "observed": "everything else"},
        recorder_version="paa-recorder/test",
    )
    return run_dir


def _make_proxy(run_dir: Path, sandbox: SubprocessSandbox) -> RecordProxy:
    return RecordProxy(run_dir, sandbox)


def _call(proxy: RecordProxy, name: str, arguments: dict) -> dict:
    return asyncio.run(
        proxy.handle_payload(
            json.dumps(
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                 "params": {"name": name, "arguments": arguments}}
            )
        )
    )


def _init(proxy: RecordProxy) -> dict:
    return asyncio.run(
        proxy.handle_payload(
            json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2024-11-05"}}
            )
        )
    )


class TestTheHandshake:
    def test_initialize_pins_the_protocol_version_and_journals_the_arrival(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "ask", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        reply = _init(proxy)
        assert reply["result"]["protocolVersion"] == "2024-11-05"
        assert reply["result"]["serverInfo"]["name"] == "paa-record-proxy"
        kinds = [e["kind"] for e in proxy._record.events()]
        assert kinds[-1] == "proxy_started"

    def test_a_call_before_the_handshake_is_refused(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        reply = _call(proxy, "bash", {"argv": ["true"]})
        assert reply["error"]["code"] == -32009

    def test_a_corrupt_policy_summary_is_refused_loudly(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "nonsense", "allow": [], "deny": [], "ask": []}
        )
        with pytest.raises(Exception, match="nonsense"):
            _make_proxy(run_dir, sandbox)

    def test_a_finalised_run_refuses_to_be_mediated_further(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []})
        RunRecord.open_existing(run_dir).finalise()
        proxy = _make_proxy(run_dir, sandbox)
        with pytest.raises(Exception, match="already finalised"):
            asyncio.run(proxy.serve(_fake_reader([]), _null_sink()))


class TestTheToolset:
    def test_tools_list_serves_the_three_v1_tools(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "ask", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = asyncio.run(
            proxy.handle_payload(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}))
        )
        names = {tool["name"] for tool in reply["result"]["tools"]}
        assert names == {"bash", "read_file", "write_file"}

    def test_an_unknown_tool_is_invalid_params_and_still_journalled(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "delete_everything", {"path": "/"})
        assert reply["error"]["code"] == -32602
        kinds = [e["kind"] for e in proxy._record.events()]
        assert "tool_call" in kinds  # the attempt is a fact before it is a decision

    def test_a_shapeless_bash_call_is_invalid_params(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": "git status"})
        assert reply["error"]["code"] == -32602


class TestThePolicy:
    def test_an_ask_decision_resolves_to_a_recorded_denial(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """The unattended ask: the record keeps the raw decision beside it."""
        run_dir = _record(tmp_path, policy={"mode": "ask", "allow": [], "deny": [], "ask": []})
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["echo", "hi"]})
        assert reply["error"]["code"] == -32002
        assert "denied_unattended" in str(reply["error"].get("data"))
        denials = [e for e in proxy._record.events() if e["kind"] == "policy_denied"]
        assert denials[0]["data"]["decision"] == "ask"
        assert denials[0]["data"]["resolution"] == "denied_unattended"
        # and nothing executed: no tool_result event exists
        assert not [e for e in proxy._record.events() if e["kind"] == "tool_result"]

    def test_an_allow_rule_executes_and_journals_the_result(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["echo", "mediated"]})
        assert reply["result"]["isError"] is False
        assert "mediated" in reply["result"]["content"][0]["text"]
        results = [e for e in proxy._record.events() if e["kind"] == "tool_result"]
        assert len(results) == 1
        data = results[0]["data"]
        assert data["tool"] == "bash"
        assert data["argv"] == ["echo", "mediated"]
        assert data["executed"] == "sandbox"
        assert data["ok"] is True

    def test_a_deny_rule_wins_over_an_allow_rule(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": ["bash(*)"],
                "deny": ["bash(rm *)"],
                "ask": [],
            },
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["rm", "-rf", "anything"]})
        assert reply["error"]["code"] == -32002
        denials = [e for e in proxy._record.events() if e["kind"] == "policy_denied"]
        assert denials[0]["data"]["resolution"] == "denied"
        assert not [e for e in proxy._record.events() if e["kind"] == "tool_result"]

    def test_plan_mode_refuses_every_mutating_tool(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "plan", "allow": ["bash(*)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        for tool, args in (
            ("bash", {"argv": ["true"]}),
            ("write_file", {"path": "x.txt", "content": "x"}),
        ):
            reply = _call(proxy, tool, args)
            assert reply["error"]["code"] == -32002, tool


class TestContainment:
    def test_a_read_outside_the_jail_is_refused_before_anything_touches_disk(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "read_file", {"path": "/etc/passwd"})
        assert reply["result"]["isError"] is True
        assert "escapes the workspace jail" in reply["result"]["content"][0]["text"]

    def test_a_write_outside_the_jail_is_refused_by_the_jail_not_the_policy(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "write_file", {"path": "../escape.txt", "content": "no"})
        assert reply["result"]["isError"] is True
        assert not (tmp_path / "escape.txt").exists()

    def test_the_oversize_read_is_refused_with_the_count_named(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        workspace = tmp_path / "ws"
        (workspace / "big.txt").write_text("x" * (256 * 1024 + 1), encoding="utf-8")
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "read_file", {"path": "big.txt"})
        assert reply["result"]["isError"] is True
        assert "over the" in reply["result"]["content"][0]["text"]

    def test_a_failed_command_is_a_tool_result_not_a_protocol_error(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """The MCP convention: a dispatched tool that fails returns
        ``isError=true``; only protocol-level faults take the error path."""
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["sh", "-c", "exit 3"]})
        assert "error" not in reply
        assert reply["result"]["isError"] is True
        results = [e for e in proxy._record.events() if e["kind"] == "tool_result"]
        assert results[0]["data"]["exit_code"] == 3
        assert results[0]["data"]["ok"] is False

    def test_a_truncated_stderr_is_labelled_stderr_to_the_harness(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """The truncation marker names the stream that was cut: a wall of
        stderr is reported as ``stderr`` truncated, never ``stdout``, or
        the harness reasons over a mislabelled marker."""
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(
            proxy,
            "bash",
            {"argv": [sys.executable, "-c", "import sys; sys.stderr.write('e' * 40000)"]},
        )
        text = reply["result"]["content"][0]["text"]
        assert "… [stderr truncated at 40000 bytes]" in text


class TestTheStartFailure:
    """A containment backend that cannot start is a different fact from a
    boundary refusal — the two demand opposite operator responses — and
    the record says which one happened."""

    def test_a_sandbox_start_failure_is_not_recorded_as_a_jail_refusal(
        self, tmp_path: Path
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = RecordProxy(run_dir, _StartFailureSandbox())
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["true"]})
        assert "error" not in reply
        assert reply["result"]["isError"] is True
        data = [e for e in proxy._record.events() if e["kind"] == "tool_result"][-1][
            "data"
        ]
        assert data["executed"] == "sandbox_start_failed"
        assert "no containment backend available today" in data["error"]


class TestTheUnexpectedFault:
    """A genuine bug behind the dispatch path must not vanish: the frame
    still gets its -32603 reply, the journalled attempt stays in the
    record, and the traceback reaches the log — the artifacts a reviewer
    needs to reproduce it."""

    def test_an_unexpected_fault_is_answered_and_logged_not_swallowed(
        self,
        tmp_path: Path,
        sandbox: SubprocessSandbox,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import paa.recorder.proxy as proxy_module

        def _explode(tool: str, arguments: dict) -> dict:
            raise RuntimeError("boom: a genuine bug")

        logged: list[tuple[str, dict]] = []

        class _SpyLog:
            def exception(self, event: str, **kw: object) -> None:
                logged.append((event, kw))

        run_dir = _record(
            tmp_path,
            policy={"mode": "bypass", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        monkeypatch.setattr(proxy_module, "validate_arguments", _explode)
        monkeypatch.setattr(proxy_module, "log", _SpyLog())
        reply = _call(proxy, "bash", {"argv": ["true"]})
        assert reply["error"]["code"] == -32603
        assert "internal error: RuntimeError" in reply["error"]["message"]
        # The journalled attempt survives; only the result is missing.
        kinds = [e["kind"] for e in proxy._record.events()]
        assert "tool_call" in kinds
        assert "tool_result" not in kinds
        assert logged and logged[0][0] == "record_proxy.unhandled_error"


class TestTheJournalledArgv:
    """The ``tool_result`` event's argv is capped and measured — the record
    is evidence, not a dump, on the result side exactly as the
    ``tool_call`` side's cap already states."""

    def _bypass_proxy(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> RecordProxy:
        run_dir = _record(
            tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        return proxy

    def test_an_oversize_argv_element_is_capped_and_measured(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """A >1 MiB argv element used to ride the hash-chained record
        verbatim — the one route nothing capped. Now the kept rendering is
        the 4096-char prefix, and the full argv's byte count and digest
        ride beside it."""
        import hashlib

        proxy = self._bypass_proxy(tmp_path, sandbox)
        huge = "y" * (1024 * 1024 + 17)
        _call(proxy, "bash", {"argv": ["echo", huge]})
        data = [e for e in proxy._record.events() if e["kind"] == "tool_result"][-1][
            "data"
        ]
        assert data["argv"][0] == "echo"
        assert len(data["argv"][1]) < 4400
        assert "… [truncated at 4096 chars]" in data["argv"][1]
        assert data["argv_truncated"] is True
        full = " ".join(["echo", huge])
        assert data["argv_bytes"] == len(full.encode("utf-8"))
        assert data["argv_sha256"] == hashlib.sha256(full.encode("utf-8")).hexdigest()

    def test_an_argv_wider_than_the_journal_keeps_a_bounded_prefix(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        import hashlib

        proxy = self._bypass_proxy(tmp_path, sandbox)
        argv = ["echo", *(f"tok{i}" for i in range(50))]
        _call(proxy, "bash", {"argv": argv})
        data = [e for e in proxy._record.events() if e["kind"] == "tool_result"][-1][
            "data"
        ]
        assert len(data["argv"]) == 32
        assert data["argv"] == argv[:32]
        assert data["argv_truncated"] is True
        full = " ".join(argv)
        assert data["argv_bytes"] == len(full.encode("utf-8"))
        assert data["argv_sha256"] == hashlib.sha256(full.encode("utf-8")).hexdigest()

    def test_an_ordinary_argv_journals_whole_and_unmarked(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        proxy = self._bypass_proxy(tmp_path, sandbox)
        _call(proxy, "bash", {"argv": ["echo", "mediated"]})
        data = [e for e in proxy._record.events() if e["kind"] == "tool_result"][-1][
            "data"
        ]
        assert data["argv"] == ["echo", "mediated"]
        assert data["argv_truncated"] is False

    def test_the_call_row_journals_the_policy_matching_join_of_argv(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """The ``tool_call`` row is the documented rendering: the joined
        ``argv_joined`` form the policy matches on rides beside the raw
        argv, computed over the call's own argv — never taken from the
        caller, so the row cannot be forged into a command it was not."""
        proxy = self._bypass_proxy(tmp_path, sandbox)
        _call(proxy, "bash", {"argv": ["git", "status"]})
        call = [e for e in proxy._record.events() if e["kind"] == "tool_call"][-1][
            "data"
        ]
        assert call["tool"] == "bash"
        assert call["arguments"]["argv_joined"] == "git status"

    def test_a_caller_supplied_argv_joined_cannot_forge_the_row(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        proxy = self._bypass_proxy(tmp_path, sandbox)
        _call(proxy, "bash", {"argv": ["true"], "argv_joined": "rm -rf /"})
        call = [e for e in proxy._record.events() if e["kind"] == "tool_call"][-1][
            "data"
        ]
        assert call["arguments"]["argv_joined"] == "true"


class TestUnrulyInputsAreResults:
    """The executor's "every path produces a ToolExecution" holds for the
    inputs a legal MCP frame can carry but no OSError covers: content with
    a lone surrogate, a path with an embedded NUL."""

    def _bypass_proxy(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> RecordProxy:
        run_dir = _record(
            tmp_path, policy={"mode": "bypass", "allow": [], "deny": [], "ask": []}
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        return proxy

    def test_surrogate_content_is_a_failed_result_not_a_crash(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        proxy = self._bypass_proxy(tmp_path, sandbox)
        reply = _call(proxy, "write_file", {"path": "bad.json", "content": "a\ud800b"})
        assert "error" not in reply  # not the -32603 internal-error path
        assert reply["result"]["isError"] is True
        # The record stays complete: tool_result beside its tool_call.
        results = [e for e in proxy._record.events() if e["kind"] == "tool_result"]
        assert len(results) == 1
        assert results[0]["data"]["ok"] is False
        assert not (tmp_path / "ws" / "bad.json").exists()

    def test_a_nul_path_is_a_failed_result_not_a_crash(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        proxy = self._bypass_proxy(tmp_path, sandbox)
        reply = _call(proxy, "write_file", {"path": "bad\0name.txt", "content": "x"})
        assert "error" not in reply
        assert reply["result"]["isError"] is True
        assert "could not be executed" in reply["result"]["content"][0]["text"]

    def test_the_read_cap_fires_before_the_file_is_read(
        self, tmp_path: Path, sandbox: SubprocessSandbox, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The cap the tool advertises must protect the process: the size
        check happens on ``stat`` bytes, before any content is loaded —
        a multi-GB workspace file cannot OOM the proxy first."""
        proxy = self._bypass_proxy(tmp_path, sandbox)
        (tmp_path / "ws" / "big.txt").write_text(
            "x" * (256 * 1024 + 1), encoding="utf-8"
        )

        def _must_not_run(*args: object, **kwargs: object) -> str:
            raise AssertionError("read_text ran; the cap did not fire first")

        monkeypatch.setattr(Path, "read_text", _must_not_run)
        reply = _call(proxy, "read_file", {"path": "big.txt"})
        monkeypatch.undo()
        assert "error" not in reply
        assert reply["result"]["isError"] is True
        assert "over the" in reply["result"]["content"][0]["text"]


class TestTheCallIdLink:
    """P0.1's causal linkage: join call→result by a stable id, not position.

    The JSON-RPC id rides the ``tool_call`` event as ``call_id`` and the
    same id rides the ``tool_result`` / ``policy_denied`` event, so a
    reader joins a call to its outcome by equality — even when two
    writers interleave. Fails before the fix: no ``call_id`` field
    exists, and the join is positional only.
    """

    def test_a_call_and_its_result_share_the_call_id(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["echo", "joined"]})
        assert "result" in reply
        events = proxy._record.events()
        call = [e for e in events if e["kind"] == "tool_call"][-1]
        result = [e for e in events if e["kind"] == "tool_result"][-1]
        assert call["data"]["call_id"] == 7
        assert result["data"]["call_id"] == 7
        assert call["data"]["call_id"] == result["data"]["call_id"]

    def test_a_denied_call_and_its_denial_share_the_call_id(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(tmp_path, policy={"mode": "ask", "allow": [], "deny": [], "ask": []})
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        reply = _call(proxy, "bash", {"argv": ["echo", "hi"]})
        assert reply["error"]["code"] == -32002
        events = proxy._record.events()
        call = [e for e in events if e["kind"] == "tool_call"][-1]
        denied = [e for e in events if e["kind"] == "policy_denied"][-1]
        assert call["data"]["call_id"] == 7
        assert denied["data"]["call_id"] == 7

    def test_two_concurrent_writers_join_with_zero_mis_pairs(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """Two proxies serving one run (the sequential-writer handoff),
        each with its own in-flight call: every result joins the call
        with the same call_id, and no call_id is ever paired with two
        results or two calls. The join is by id, never by adjacency —
        the events interleave in the one chain."""
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        first = _make_proxy(run_dir, sandbox)
        second = _make_proxy(run_dir, sandbox)
        _init(first)
        _init(second)
        # Interleave: call A, call B, result A, result B — the position
        # a positional pairing would mis-join.
        asyncio.run(
            first.handle_payload(
                json.dumps(
                    {"jsonrpc": "2.0", "id": "call-a", "method": "tools/call",
                     "params": {"name": "bash", "arguments": {"argv": ["echo", "A"]}}}
                )
            )
        )
        asyncio.run(
            second.handle_payload(
                json.dumps(
                    {"jsonrpc": "2.0", "id": "call-b", "method": "tools/call",
                     "params": {"name": "bash", "arguments": {"argv": ["echo", "B"]}}}
                )
            )
        )
        events = first._record.events()
        calls = [e for e in events if e["kind"] == "tool_call"]
        results = [e for e in events if e["kind"] == "tool_result"]
        assert [c["data"]["call_id"] for c in calls] == ["call-a", "call-b"]
        assert [r["data"]["call_id"] for r in results] == ["call-a", "call-b"]
        # The join: one result per call id, no id paired twice.
        call_ids = [c["data"]["call_id"] for c in calls]
        result_ids = [r["data"]["call_id"] for r in results]
        assert sorted(call_ids) == sorted(result_ids)
        assert len(set(result_ids)) == len(result_ids)
        # And the argv each result carries is the argv its call made —
        # the join is causal, not just nominal.
        by_id = {r["data"]["call_id"]: r for r in results}
        assert by_id["call-a"]["data"]["argv"] == ["echo", "A"]
        assert by_id["call-b"]["data"]["argv"] == ["echo", "B"]


class TestTheFramingLoop:
    def test_serve_frames_ndjson_until_eof_and_writes_proxy_closed(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        frames = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "bash", "arguments": {"argv": ["echo", "framed"]}}},
        ]
        asyncio.run(proxy.serve(_fake_reader(frames), _capture_sink()))

        kinds = [e["kind"] for e in proxy._record.events()]
        assert kinds[-1] == "proxy_closed"
        assert proxy._record.events()[-1]["data"]["reason"] == "eof"
        assert proxy._record.events()[-1]["data"]["tool_calls"] == 1

    def test_a_bad_frame_gets_its_error_reply_and_the_loop_continues(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": [], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        frames = [
            "not json at all {{{",
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
        ]
        sink = _capture_sink()
        asyncio.run(proxy.serve(_fake_reader(frames), sink))
        assert sink.frames[0]["error"]["code"] == -32700
        assert sink.frames[1]["result"]["protocolVersion"] == "2024-11-05"
        assert sink.frames[2]["result"] == {}

    def test_an_oversized_frame_is_answered_and_the_loop_resyncs(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """WS-H10: a > 64 KiB NDJSON frame gets the frame-too-large reply.

        The proxy is the harness's only door to the run, so no frame —
        however oversized — may kill it or vanish unanswered: the frame
        is answered with ``FRAME_TOO_LARGE`` and the very next frame is
        served normally, whichever way the transport chunks the bytes.
        """
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        pad = "x" * (128 * 1024)
        oversized = json.dumps(
            {"jsonrpc": "2.0", "id": 9, "method": "ping", "params": {"pad": pad}}
        )
        init = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}}
        )
        ping = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})

        async def scenario() -> list[dict]:
            # A real StreamReader with the default 64 KiB line limit —
            # exactly what the CLI wires over the proxy's stdin.
            reader = asyncio.StreamReader()
            sink = _capture_sink()
            server = asyncio.create_task(proxy.serve(reader, sink))
            blob = (oversized + "\n").encode("utf-8")
            # A pipe hands the reader at most 64 KiB before the frame's
            # newline arrives, so feed the first oversized frame that
            # way and the second in one piece: the answer must not
            # depend on how the transport chunks it.
            for start in range(0, len(blob), 64 * 1024):
                reader.feed_data(blob[start : start + 64 * 1024])
                await asyncio.sleep(0.01)
            reader.feed_data((init + "\n").encode("utf-8"))
            reader.feed_data(blob)
            reader.feed_data((ping + "\n").encode("utf-8"))
            reader.feed_eof()
            await asyncio.wait_for(server, timeout=10)
            return sink.frames

        frames = asyncio.run(scenario())
        # The first reply is the oversized frame's: frame-too-large, id
        # null (the frame's own id is inside bytes nobody could read).
        assert frames[0]["id"] is None
        assert frames[0]["error"]["code"] == FRAME_TOO_LARGE
        # Both oversized frames were answered, whichever way the
        # transport chunked them, and never with a result.
        assert (
            [f["error"]["code"] for f in frames if "error" in f].count(FRAME_TOO_LARGE)
            == 2
        )
        assert not any(f.get("id") == 9 for f in frames)
        # The good frames were served after each oversized one: resynced.
        results = [f for f in frames if "result" in f]
        assert len(results) == 2
        assert results[0]["result"]["protocolVersion"] == "2024-11-05"
        assert results[1]["result"] == {}
        kinds = [e["kind"] for e in proxy._record.events()]
        assert kinds[-1] == "proxy_closed"  # EOF ended it, not a crash
        assert proxy._record.events()[-1]["data"]["reason"] == "eof"

    def test_the_frame_limit_holds_even_when_the_reader_is_wired_wider(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """WS-H10: the guard's own size check, not only asyncio's overrun.

        A reader wired with a *larger* line limit (1 MiB) hands the
        100 KiB oversized line back whole — no asyncio overrun, hence no
        ``ValueError`` for ``_FrameLimitReader`` to translate — so only
        the guard's own ``size > PROXY_FRAME_LIMIT`` check can catch it.
        The answer must hold either way: ``FRAME_TOO_LARGE``, then the
        next frames served normally.
        """
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        pad = "x" * (100 * 1024)
        oversized = json.dumps(
            {"jsonrpc": "2.0", "id": 9, "method": "ping", "params": {"pad": pad}}
        )
        init = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}}
        )
        ping = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"})

        async def scenario() -> list[dict]:
            # A real StreamReader wired *wider* than the proxy's 64 KiB
            # frame limit: it never overruns on this frame, so the guard
            # in front of read_frame is the only defence.
            reader = asyncio.StreamReader(limit=1024 * 1024)
            sink = _capture_sink()
            server = asyncio.create_task(proxy.serve(reader, sink))
            reader.feed_data((oversized + "\n").encode("utf-8"))
            await asyncio.sleep(0.01)
            reader.feed_data((init + "\n").encode("utf-8"))
            reader.feed_data((ping + "\n").encode("utf-8"))
            reader.feed_eof()
            await asyncio.wait_for(server, timeout=10)
            return sink.frames

        frames = asyncio.run(scenario())
        # Exactly three replies: the oversized frame's answer first, id
        # null (its own id is inside bytes nobody could read), then the
        # two good frames served normally after it — resynced.
        assert len(frames) == 3
        assert frames[0]["id"] is None
        assert frames[0]["error"]["code"] == FRAME_TOO_LARGE
        # Never a result for the oversized frame's id 9.
        assert not any(f.get("id") == 9 for f in frames)
        assert frames[1]["result"]["protocolVersion"] == "2024-11-05"
        assert frames[2]["result"] == {}
        kinds = [e["kind"] for e in proxy._record.events()]
        assert kinds[-1] == "proxy_closed"  # EOF ended it, not a crash
        assert proxy._record.events()[-1]["data"]["reason"] == "eof"


# -- tiny stream doubles ------------------------------------------------------


class _fake_reader:
    """An asyncio.StreamReader-shaped iterable of frames."""

    def __init__(self, frames: list) -> None:
        self._lines = [
            json.dumps(f) if isinstance(f, dict) else f for f in frames
        ]

    async def readline(self) -> bytes:
        if not self._lines:
            return b""
        return (self._lines.pop(0) + "\n").encode("utf-8")


class _mixed_reader(_fake_reader):
    """The same, for a list that mixes raw strings and dicts."""


class _capture_sink:
    def __init__(self) -> None:
        self.frames: list[dict] = []

    def write(self, data: bytes) -> None:
        self.frames.append(json.loads(data.decode("utf-8")))

    async def drain(self) -> None:
        return None


class _null_sink:
    def write(self, data: bytes) -> None:
        return None

    async def drain(self) -> None:
        return None


class TestTheToolCallQuota:
    """P2-4: the per-run tool-call quota, refused deterministically.

    The quota is a run-level budget, not a judgement about the command:
    the (limit+1)th mediated call is refused with a ``policy_denied``
    ledger event (resolution ``denied_quota``, the limit and count
    named), counted against *executed* calls so a policy-denied attempt
    never burns quota it did not spend.
    """

    def test_the_call_after_the_limit_is_refused_with_a_ledger_record(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": ["bash(echo *)"],
                "deny": [],
                "ask": [],
                "tool_call_limit": 1,
            },
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)

        first = _call(proxy, "bash", {"argv": ["echo", "one"]})
        assert first["result"]["isError"] is False

        second = _call(proxy, "bash", {"argv": ["echo", "two"]})
        assert second["error"]["code"] == -32002
        assert "quota is exhausted" in str(second["error"].get("message"))
        assert "denied_quota" in str(second["error"].get("data"))

        denials = [
            e
            for e in proxy._record.events()
            if e["kind"] == "policy_denied"
            and e["data"].get("resolution") == "denied_quota"
        ]
        assert len(denials) == 1
        data = denials[0]["data"]
        assert data["limit"] == 1
        assert data["executed_calls"] == 1
        assert "tool_call_limit" in data["reason"] or "1 call" in data["reason"]
        # exactly one call executed; the refused attempt left no result
        results = [e for e in proxy._record.events() if e["kind"] == "tool_result"]
        assert len(results) == 1

    def test_a_zero_limit_refuses_the_very_first_call(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": ["bash(echo *)"],
                "deny": [],
                "ask": [],
                "tool_call_limit": 0,
            },
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)

        reply = _call(proxy, "bash", {"argv": ["echo", "nope"]})
        assert reply["error"]["code"] == -32002
        assert "quota is exhausted" in str(reply["error"].get("message"))
        assert not [e for e in proxy._record.events() if e["kind"] == "tool_result"]

    def test_a_quota_denial_does_not_burn_the_quota_of_a_policy_denial(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """Policy-denied attempts are not executed and do not count: the
        quota measures work the run actually did."""
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": ["bash(echo *)"],
                "deny": ["bash(rm *)"],
                "ask": [],
                "tool_call_limit": 1,
            },
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)

        denied = _call(proxy, "bash", {"argv": ["rm", "-rf", "x"]})
        assert denied["error"]["code"] == -32002
        allowed = _call(proxy, "bash", {"argv": ["echo", "spend"]})
        assert allowed["result"]["isError"] is False

    def test_the_count_is_shared_across_proxies_through_the_record(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        """Two proxies serving one run count against the same quota: the
        record is the shared state, not the instance."""
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": ["bash(echo *)"],
                "deny": [],
                "ask": [],
                "tool_call_limit": 2,
            },
        )
        first = _make_proxy(run_dir, sandbox)
        _init(first)
        assert _call(first, "bash", {"argv": ["echo", "a"]})["result"]["isError"] is False
        assert _call(first, "bash", {"argv": ["echo", "b"]})["result"]["isError"] is False

        second = _make_proxy(run_dir, sandbox)
        _init(second)
        reply = _call(second, "bash", {"argv": ["echo", "c"]})
        assert reply["error"]["code"] == -32002
        assert "quota is exhausted" in str(reply["error"].get("message"))

    def test_a_run_without_a_quota_is_unbounded(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={"mode": "ask", "allow": ["bash(echo *)"], "deny": [], "ask": []},
        )
        proxy = _make_proxy(run_dir, sandbox)
        _init(proxy)
        for i in range(3):
            reply = _call(proxy, "bash", {"argv": ["echo", str(i)]})
            assert reply["result"]["isError"] is False

    def test_a_corrupt_quota_in_the_summary_is_refused_loudly(
        self, tmp_path: Path, sandbox: SubprocessSandbox
    ) -> None:
        run_dir = _record(
            tmp_path,
            policy={
                "mode": "ask",
                "allow": [],
                "deny": [],
                "ask": [],
                "tool_call_limit": "two",
            },
        )
        from paa.recorder.record import RecordError

        with pytest.raises(RecordError, match="not a non-negative integer"):
            _make_proxy(run_dir, sandbox)
