"""Tests for headless ``paa exec`` CLI mode."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from typer.testing import CliRunner

from paa.cli.exec_cmd import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_POLICY_DENIED,
    EXIT_TIMEOUT,
    EXIT_USAGE,
    MAX_STDIN_BYTES,
)
from paa.cli.main import app
from paa.coder.loop import LoopResult
from paa.coder.permissions import PermissionMode
from paa.coder.session import Session
from paa.config import Settings
from paa.core.errors import PermissionDeniedError

runner = CliRunner()


@dataclass
class _FakeSession:
    session_id: str = "exec-test-session"


class _FakeBuiltAgent:
    def __init__(
        self,
        *,
        result: LoopResult | None = None,
        delay: float = 0.0,
        error: BaseException | None = None,
        session_id: str = "exec-test-session",
    ) -> None:
        self.result = result or LoopResult(
            final_text="done!",
            steps=1,
            tool_calls=0,
            denied_calls=0,
            stopped_reason="model_finished",
            tokens=12,
        )
        self.delay = delay
        self.error = error
        self.session = _FakeSession(session_id=session_id)
        self.prompts: list[str] = []
        self.closed = False

    async def ask(self, prompt: str) -> LoopResult:
        self.prompts.append(prompt)
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return self.result

    async def close(self) -> None:
        self.closed = True


def _patch_runtime(
    monkeypatch: Any,
    tmp_path: Path,
    built: _FakeBuiltAgent,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}
    settings = Settings(home=tmp_path)

    monkeypatch.setattr("paa.config.get_settings", lambda: settings)

    async def _fake_build(
        cfg: Settings,
        *,
        session: Any = None,
        workspace: Any = None,
        mode: PermissionMode = PermissionMode.ASK,
        confirm: Any = None,
        **kwargs: Any,
    ) -> _FakeBuiltAgent:
        captured["settings"] = cfg
        captured["session"] = session
        captured["workspace"] = workspace
        captured["mode"] = mode
        captured["confirm"] = confirm
        if session is not None:
            built.session = _FakeSession(session_id=session.session_id)
        return built

    monkeypatch.setattr("paa.coder.agent.CoderAgent.build", _fake_build)
    return captured


def _parse_jsonl(stdout: str) -> list[dict[str, Any]]:
    lines = [line for line in stdout.splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def test_exec_one_shot_plain_text(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(
        result=LoopResult(
            final_text="hello world",
            steps=2,
            tool_calls=1,
            denied_calls=0,
            stopped_reason="model_finished",
            tokens=42,
        )
    )
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "say hello"])
    assert res.exit_code == EXIT_OK, res.output
    assert res.stdout.strip() == "hello world"
    assert built.prompts == ["say hello"]
    assert built.closed is True


def test_exec_one_shot_json_events(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(
        result=LoopResult(
            final_text="structured answer",
            steps=3,
            tool_calls=2,
            denied_calls=0,
            stopped_reason="model_finished",
            tokens=99,
        )
    )
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "analyze repo", "--json"])
    assert res.exit_code == EXIT_OK, res.output

    events = _parse_jsonl(res.stdout)
    assert [e["event"] for e in events] == [
        "exec.started",
        "exec.turn.completed",
        "exec.completed",
    ]
    for ev in events:
        assert ev["event_id"]
        assert ev["session_id"] == "exec-test-session"
        assert ev["timestamp"]
        assert isinstance(ev["duration_ms"], int)
        assert ev["status"]

    final = events[-1]
    assert final["status"] == "completed"
    assert final["exit_code"] == EXIT_OK
    assert final["result"]["final_text"] == "structured answer"
    assert final["result"]["steps"] == 3
    assert final["result"]["tool_calls"] == 2
    assert final["result"]["tokens"] == 99


def test_exec_resume_existing_session(monkeypatch: Any, tmp_path: Path) -> None:
    transcript_dir = tmp_path / "sessions"
    transcript_dir.mkdir(parents=True, exist_ok=True)
    existing = Session(session_id="sess-abc-123", transcript_dir=transcript_dir)
    existing.user("first turn")
    existing.assistant("first reply")

    built = _FakeBuiltAgent()
    captured = _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "resume", "sess-abc-123", "follow up", "--json"])
    assert res.exit_code == EXIT_OK, res.output
    assert captured["session"] is not None
    assert captured["session"].session_id == "sess-abc-123"
    assert built.prompts == ["follow up"]

    events = _parse_jsonl(res.stdout)
    assert events[0]["resumed"] is True
    assert events[-1]["session_id"] == "sess-abc-123"


def test_exec_resume_missing_session_returns_error(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "resume", "does-not-exist", "--json"])
    assert res.exit_code == EXIT_ERROR
    events = _parse_jsonl(res.stdout)
    assert events[-1]["event"] == "exec.failed"
    assert events[-1]["exit_code"] == EXIT_ERROR


def test_exec_stdin_only_as_prompt(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "--json"], input="summarize this log line\n")
    assert res.exit_code == EXIT_OK, res.output
    assert built.prompts == ["summarize this log line"]


def test_exec_stdin_prepended_to_positional_prompt(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(
        app,
        ["exec", "explain the failure"],
        input="AssertionError: expected 1 got 2\n",
    )
    assert res.exit_code == EXIT_OK, res.output
    assert built.prompts == [
        "<stdin>\nAssertionError: expected 1 got 2\n</stdin>\n\nexplain the failure"
    ]


def test_exec_stdin_bounded_to_128kb(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    oversized = "x" * (MAX_STDIN_BYTES + 5000)
    res = runner.invoke(app, ["exec"], input=oversized)
    assert res.exit_code == EXIT_OK, res.output
    assert len(built.prompts[0].encode("utf-8")) == MAX_STDIN_BYTES


def test_exec_missing_prompt_and_stdin_returns_usage(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec"], input="")
    assert res.exit_code == EXIT_USAGE


def test_exec_output_file_plain_and_json(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(
        result=LoopResult(
            final_text="saved output",
            steps=1,
            tool_calls=0,
            denied_calls=0,
            stopped_reason="model_finished",
        )
    )
    _patch_runtime(monkeypatch, tmp_path, built)

    plain_out = tmp_path / "nested" / "result.txt"
    res = runner.invoke(app, ["exec", "write file", "-o", str(plain_out)])
    assert res.exit_code == EXIT_OK, res.output
    assert plain_out.read_text(encoding="utf-8") == "saved output"

    json_out = tmp_path / "nested" / "result.json"
    res_json = runner.invoke(
        app,
        ["exec", "write json", "--json", "--output", str(json_out)],
    )
    assert res_json.exit_code == EXIT_OK, res_json.output
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["event"] == "exec.completed"
    assert payload["result"]["final_text"] == "saved output"


def test_exec_invalid_approval_mode_returns_usage(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "hello", "--approval-mode", "yolo"])
    assert res.exit_code == EXIT_USAGE


def test_exec_policy_denial_via_denied_calls(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(
        result=LoopResult(
            final_text="blocked",
            steps=1,
            tool_calls=1,
            denied_calls=1,
            failed_calls=0,
            stopped_reason="model_finished",
        )
    )
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "delete everything", "--json"])
    assert res.exit_code == EXIT_POLICY_DENIED
    events = _parse_jsonl(res.stdout)
    assert events[-1]["event"] == "exec.failed"
    assert events[-1]["status"] == "policy_denied"
    assert events[-1]["exit_code"] == EXIT_POLICY_DENIED


def test_exec_policy_denial_via_exception(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(error=PermissionDeniedError(["write_file"], "ask"))
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "forbidden op"])
    assert res.exit_code == EXIT_POLICY_DENIED


def test_exec_timeout_returns_exit_timeout(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent(delay=0.5)
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "slow task", "--timeout", "0.05", "--json"])
    assert res.exit_code == EXIT_TIMEOUT
    events = _parse_jsonl(res.stdout)
    assert events[-1]["event"] == "exec.failed"
    assert events[-1]["status"] == "timeout"
    assert events[-1]["exit_code"] == EXIT_TIMEOUT


def test_exec_invalid_timeout_returns_usage(monkeypatch: Any, tmp_path: Path) -> None:
    built = _FakeBuiltAgent()
    _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(app, ["exec", "hello", "--timeout", "0"])
    assert res.exit_code == EXIT_USAGE


def test_exec_model_and_cwd_forwarding(monkeypatch: Any, tmp_path: Path) -> None:
    workspace = tmp_path / "proj"
    workspace.mkdir()

    built = _FakeBuiltAgent()
    captured = _patch_runtime(monkeypatch, tmp_path, built)

    res = runner.invoke(
        app,
        [
            "exec",
            "check status",
            "--model",
            "custom/model-x",
            "--cwd",
            str(workspace),
            "--approval-mode",
            "accept_edits",
            "--yes",
        ],
    )
    assert res.exit_code == EXIT_OK, res.output
    assert captured["settings"].models.local_model == "custom/model-x"
    assert captured["workspace"].root == workspace.resolve()
    assert captured["mode"] is PermissionMode.ACCEPT_EDITS
    assert asyncio.run(captured["confirm"]("write_file", {}, "test")) is True
