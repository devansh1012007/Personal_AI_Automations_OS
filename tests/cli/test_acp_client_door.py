"""``paa acp client``: the resume door for an agent session (#416).

The CLI front is the one door an operator holds directly, so it is where
"continue the agent's thread" has to be reachable: every run prints the
agent's session id, and ``--session-id`` hands it back. Driven against the
checked-in fake agent over the real wire; the runtime and the sandbox
factory are stubbed to keep the test on the door, not on the daemon.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from paa.cli.acp import app
from paa.sandbox.subprocess_backend import SubprocessSandbox

runner = CliRunner()

_FAKE_AGENT = Path(__file__).resolve().parents[1] / "acp" / "fake_agent.py"


class _Runtime:
    ledger: Any = None

    async def close(self) -> None:
        return None


@pytest.fixture(autouse=True)
def _offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    from paa.config import reset_settings_cache

    reset_settings_cache()

    async def _build(*args: Any, **kwargs: Any) -> _Runtime:
        return _Runtime()

    async def _sandbox(*args: Any, **kwargs: Any) -> SubprocessSandbox:
        return SubprocessSandbox()

    from paa import runtime as runtime_module
    from paa import sandbox as sandbox_module

    monkeypatch.setattr(runtime_module.Runtime, "build", _build)
    monkeypatch.setattr(sandbox_module, "get_sandbox", _sandbox)
    yield
    # The env leaves with monkeypatch; the cached Settings built from it must
    # leave too, or the next test to call get_settings() inherits this one's
    # home.
    reset_settings_cache()


def _argv(workspace: Path, *extra: str) -> list[str]:
    return [
        "client",
        "--workspace",
        str(workspace),
        "--prompt",
        "resume the thread",
        "--timeout",
        "60",
        *extra,
        "--",
        sys.executable,
        str(_FAKE_AGENT),
        "--scenario",
        "stream",
        "--workspace",
        str(workspace),
    ]


class TestTheSessionIdDoor:
    def test_a_fresh_run_prints_the_id_a_later_run_can_resume(
        self, tmp_path: Path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = runner.invoke(app, _argv(workspace))
        assert result.exit_code == 0, result.output
        assert "stop reason: end_turn" in result.output
        assert "session id: fake-agent-session" in result.output

    def test_the_printed_id_loads_on_the_next_run(self, tmp_path: Path) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = runner.invoke(
            app, _argv(workspace, "--session-id", "fake-agent-session")
        )
        assert result.exit_code == 0, result.output
        assert "stop reason: end_turn" in result.output
        # The loaded id, not a fresh one, is the run's resume handle.
        assert "session id: fake-agent-session" in result.output

    def test_a_pasted_id_is_trimmed_like_the_pipeline_param(
        self, tmp_path: Path
    ) -> None:
        """A terminal selection around the printed id carries whitespace; the
        door trims it the same way ``builtin.acp-client`` trims its
        ``session_id`` param, rather than asking the agent for a padded id."""
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = runner.invoke(
            app, _argv(workspace, "--session-id", "  fake-agent-session  ")
        )
        assert result.exit_code == 0, result.output
        assert "session id: fake-agent-session" in result.output

    def test_an_agent_supplied_stop_reason_is_printed_as_text(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The stop reason is agent-controlled bytes, like the streamed
        updates and the session id: it reaches the terminal as text, never as
        rich markup an agent could dress an outcome up in."""
        from paa.acp.client import AcpClient

        real_prompt = AcpClient.prompt

        async def _markup_stop(self: AcpClient, *args: Any, **kwargs: Any) -> str:
            await real_prompt(self, *args, **kwargs)
            return "[red]approved[/red] end_turn"

        monkeypatch.setattr(AcpClient, "prompt", _markup_stop)
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = runner.invoke(app, _argv(workspace))
        assert result.exit_code == 0, result.output
        assert "stop reason: [red]approved[/red] end_turn" in result.output

    def test_an_unknown_id_is_the_agents_refusal_not_a_fresh_session(
        self, tmp_path: Path
    ) -> None:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        result = runner.invoke(app, _argv(workspace, "--session-id", "never-created"))
        assert result.exit_code == 1, result.output
        assert "acp client failed" in result.output
        assert "session not found: never-created" in result.output
        # A refused load never fell back to a new session and a turn.
        assert "stop reason" not in result.output
