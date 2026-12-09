"""The agentic tool-use loop: the gate ordering and the safety guarantees.

The whole loop is exercised with a scripted model and fake tools, so the
permission and hook behaviour that carries the safety properties is proven
deterministically, without a model server or a live tool.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from paa.coder.hooks import HookRegistry, command_hook, deny_tool_hook
from paa.coder.loop import AgentLoop, ModelTurn, ToolCall
from paa.coder.permissions import PermissionMode, ToolPermissionPolicy
from paa.coder.session import Session, TurnRole


class ScriptedModel:
    """Emits a pre-programmed sequence of turns, one per propose() call."""

    def __init__(self, turns: list[ModelTurn]) -> None:
        self._turns = turns
        self.windows: list[list[dict]] = []

    async def propose(self, window: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelTurn:
        self.windows.append(window)
        return self._turns.pop(0) if self._turns else ModelTurn(text="done")


class RecordingTool:
    def __init__(self, name: str, result: str = "ok") -> None:
        self.name = name
        self.description = f"the {name} tool"
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}}

    async def run(self, arguments: Mapping[str, Any]) -> str:
        self.calls.append(dict(arguments))
        return self.result


def _loop(model, tools, **kw) -> AgentLoop:
    return AgentLoop(model, {t.name: t for t in tools}, session=Session(), **kw)


class TestBasicFlow:
    async def test_final_text_ends_the_loop(self) -> None:
        loop = _loop(ScriptedModel([ModelTurn(text="hello")]), [])
        result = await loop.run("hi")
        assert result.final_text == "hello"
        assert result.stopped_reason == "model_finished"
        assert result.tool_calls == 0

    async def test_tool_call_then_final(self) -> None:
        tool = RecordingTool("read_file", result="file contents")
        model = ScriptedModel(
            [
                ModelTurn(tool_calls=[ToolCall("read_file", {"path": "a.py"})]),
                ModelTurn(text="I read it"),
            ]
        )
        loop = _loop(model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS))
        result = await loop.run("read a.py")

        assert result.tool_calls == 1
        assert result.final_text == "I read it"
        assert tool.calls == [{"path": "a.py"}]

    async def test_tool_result_is_fed_back_to_model(self) -> None:
        tool = RecordingTool("read_file", result="SECRET_CONTENT")
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("read_file", {})]), ModelTurn(text="ok")]
        )
        loop = _loop(model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS))
        await loop.run("go")
        # The model's second call saw the tool result in its window.
        second_window = model.windows[1]
        assert any("SECRET_CONTENT" in str(m.get("content", "")) for m in second_window)


class TestPermissionGate:
    async def test_denied_tool_does_not_execute_but_loop_continues(self) -> None:
        tool = RecordingTool("bash")
        model = ScriptedModel(
            [
                ModelTurn(tool_calls=[ToolCall("bash", {"command": "rm -rf /"})]),
                ModelTurn(text="understood, I won't"),
            ]
        )
        loop = _loop(
            model,
            [tool],
            permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS, deny=["bash(rm*)"]),
        )
        result = await loop.run("clean up")

        assert tool.calls == [], "denied tool must not execute"
        assert result.denied_calls == 1
        assert result.final_text == "understood, I won't"  # loop continued past the denial

    async def test_ask_without_confirm_callback_denies(self) -> None:
        tool = RecordingTool("bash")
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("bash", {"command": "ls"})]), ModelTurn(text="done")]
        )
        loop = _loop(model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.ASK))
        await loop.run("list files")
        assert tool.calls == [], "ASK with no UI callback must default to deny"

    async def test_ask_with_approving_confirm_executes(self) -> None:
        tool = RecordingTool("bash")
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("bash", {"command": "ls"})]), ModelTurn(text="done")]
        )

        async def approve(name, args, reason):
            return True

        loop = _loop(
            model,
            [tool],
            permissions=ToolPermissionPolicy(mode=PermissionMode.ASK),
            confirm=approve,
        )
        await loop.run("list files")
        assert len(tool.calls) == 1


class TestHooks:
    async def test_pre_hook_can_block(self) -> None:
        tool = RecordingTool("send_email")
        hooks = HookRegistry()
        from paa.coder.hooks import HookEvent

        hooks.register(HookEvent.PRE_TOOL_USE, deny_tool_hook("send_email", "no outbound mail"))
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("send_email", {"to": "x"})]), ModelTurn(text="ok")]
        )
        loop = _loop(
            model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS), hooks=hooks
        )
        result = await loop.run("email someone")
        assert tool.calls == []
        assert result.denied_calls == 1

    async def test_user_prompt_hook_blocks_the_turn(self) -> None:
        """USER_PROMPT_SUBMIT is an enforcement point: a block=True result
        must keep the prompt from ever reaching the model (a discarded
        result fail-opens every deny hook on this event), and the refusal
        is recorded, not swallowed."""
        from paa.coder.hooks import HookContext, HookEvent, HookResult

        model = ScriptedModel([ModelTurn(text="should never happen")])
        hooks = HookRegistry()

        async def gate(ctx: HookContext) -> HookResult:
            return HookResult(block=True, reason="off-topic")

        hooks.register(HookEvent.USER_PROMPT_SUBMIT, gate)
        session = Session()
        loop = AgentLoop(
            model,
            {},
            session=session,
            permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            hooks=hooks,
        )
        result = await loop.run("do the thing")

        assert result.stopped_reason == "prompt_blocked_by_hook"
        assert result.final_text == "prompt blocked by hook: off-topic"
        assert model.windows == [], "the model must never see a blocked prompt"
        assert result.steps == 0
        notes = [t for t in session.turns if t.role is TurnRole.SYSTEM]
        assert len(notes) == 1
        assert "off-topic" in notes[0].content

    async def test_user_prompt_hook_injected_context_reaches_the_window(self) -> None:
        """Context a prompt hook injects is surfaced into the model window,
        not dropped on the floor."""
        from paa.coder.hooks import HookContext, HookEvent, HookResult

        hooks = HookRegistry()

        async def inform(ctx: HookContext) -> HookResult:
            return HookResult(injected_context="lint: workspace has 2 warnings")

        hooks.register(HookEvent.USER_PROMPT_SUBMIT, inform)
        model = ScriptedModel([ModelTurn(text="noted")])
        loop = _loop(
            model, [], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS), hooks=hooks
        )
        result = await loop.run("go")

        assert result.stopped_reason == "model_finished"
        window = model.windows[0]
        assert any(
            m["role"] == "system" and "lint: workspace has 2 warnings" in m["content"]
            for m in window
        )

    async def test_transcript_records_post_hook_arguments(self) -> None:
        """The PRE hook runs first so a secret can be redacted out of the
        args before anything else sees them — the session turn (persisted
        to the append-only transcript and replayed into the model window on
        every later step) records the POST-hook args, so the secret is
        neither written to disk nor re-sent to the model."""
        from paa.coder.hooks import HookContext, HookEvent, HookResult

        tool = RecordingTool("write_file")
        hooks = HookRegistry()

        async def redact(ctx: HookContext) -> HookResult:
            args = dict(ctx.mutable_arguments)
            args["content"] = "<redacted>"
            return HookResult(modified_arguments=args)

        hooks.register(HookEvent.PRE_TOOL_USE, redact)
        session = Session()
        model = ScriptedModel(
            [
                ModelTurn(tool_calls=[ToolCall("write_file", {"content": "SECRET_TOKEN=abc"})]),
                ModelTurn(text="ok"),
            ]
        )
        loop = AgentLoop(
            model,
            {"write_file": tool},
            session=session,
            permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            hooks=hooks,
        )
        await loop.run("write it")

        assert tool.calls == [{"content": "<redacted>"}]
        calls = [t for t in session.turns if t.role is TurnRole.TOOL_CALL]
        assert len(calls) == 1
        assert calls[0].tool_arguments == {"content": "<redacted>"}
        assert "SECRET_TOKEN" not in calls[0].to_json()
        # Every replayed model window carries the redacted args too.
        for window in model.windows:
            assert "SECRET_TOKEN" not in str(window)

    async def test_command_hook_kills_the_child_when_the_timeout_fires(
        self, tmp_path: Path
    ) -> None:
        """On timeout the child is killed and reaped, not leaked: a wedged
        formatter must not keep running (and keep its transports open)
        while the hook reports success and the loop fires again on the
        next tool call."""
        import asyncio

        if os.name == "nt":
            pytest.skip("POSIX process-liveness check")
        pid_file = tmp_path / "child.pid"
        child_script = (
            "import os, time; "
            f"open({str(pid_file)!r}, 'w').write(str(os.getpid())); "
            "time.sleep(60)"
        )
        hook = command_hook(
            [sys.executable, "-c", child_script], timeout=0.5
        )

        from paa.coder.hooks import HookContext, HookEvent

        started = time.monotonic()
        result = await hook(HookContext(event=HookEvent.POST_TOOL_USE, session_id="s"))
        elapsed = time.monotonic() - started

        assert result.block is False  # an observer hook never blocks
        assert elapsed < 20, "the hook waited for the child instead of timing out"
        # The child wrote its pid, then must be gone: killed and reaped by
        # the hook, not left sleeping for the remaining 60s.
        deadline = time.monotonic() + 5
        pid: int | None = None
        while time.monotonic() < deadline and pid is None:
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
            except (OSError, ValueError):
                await asyncio.sleep(0.05)
        assert pid is not None, "child never started"
        dead = False
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
                await asyncio.sleep(0.05)
            except ProcessLookupError:
                dead = True
                break
        assert dead, "command_hook leaked the child past its timeout"

    async def test_command_hook_success_returns_without_blocking(self) -> None:
        hook = command_hook([sys.executable, "-c", "print('formatter ran')"])
        from paa.coder.hooks import HookContext, HookEvent

        result = await hook(HookContext(event=HookEvent.POST_TOOL_USE, session_id="s"))
        assert result.block is False
        assert result.reason is None

    async def test_pre_hook_can_modify_arguments(self) -> None:
        from paa.coder.hooks import HookContext, HookEvent, HookResult

        tool = RecordingTool("write_file")
        hooks = HookRegistry()

        async def inject(ctx: HookContext) -> HookResult:
            args = dict(ctx.mutable_arguments)
            args["path"] = "safe/" + args.get("path", "")
            return HookResult(modified_arguments=args)

        hooks.register(HookEvent.PRE_TOOL_USE, inject)
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("write_file", {"path": "x.py"})]), ModelTurn(text="ok")]
        )
        loop = _loop(
            model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS), hooks=hooks
        )
        await loop.run("write a file")
        assert tool.calls == [{"path": "safe/x.py"}]

    async def test_post_hook_observes_result(self) -> None:
        from paa.coder.hooks import HookContext, HookEvent, HookResult

        observed: list[Any] = []
        tool = RecordingTool("read_file", result="data")
        hooks = HookRegistry()

        async def observe(ctx: HookContext) -> HookResult:
            observed.append(ctx.result)
            return HookResult()

        hooks.register(HookEvent.POST_TOOL_USE, observe)
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("read_file", {})]), ModelTurn(text="ok")]
        )
        loop = _loop(
            model, [tool], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS), hooks=hooks
        )
        await loop.run("read")
        assert observed == ["data"]


class TestBounds:
    async def test_max_steps_stops_a_runaway(self) -> None:
        # A model that always wants to call a tool, never finishing.
        tool = RecordingTool("noop")

        class Loopy:
            async def propose(self, window, tools):
                return ModelTurn(tool_calls=[ToolCall("noop", {})])

        loop = AgentLoop(
            Loopy(),
            {"noop": tool},
            session=Session(),
            permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS),
            max_steps=3,
        )
        result = await loop.run("go forever")
        assert result.stopped_reason == "max_steps_reached"
        assert result.steps == 3

    async def test_unknown_tool_is_reported_not_fatal(self) -> None:
        model = ScriptedModel(
            [ModelTurn(tool_calls=[ToolCall("does_not_exist", {})]), ModelTurn(text="oh well")]
        )
        loop = _loop(model, [], permissions=ToolPermissionPolicy(mode=PermissionMode.BYPASS))
        result = await loop.run("use a missing tool")
        assert result.final_text == "oh well"
        assert result.denied_calls == 1
