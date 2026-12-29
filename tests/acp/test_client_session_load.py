"""Unit tests for AcpClient.load_session() (ACP session/load, issue #416)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from paa.acp.client import AcpClient
from paa.acp.protocol import INVALID_PARAMS, METHOD_SESSION_LOAD, RESOURCE_NOT_FOUND, AcpError


def _make_client(workspace: Path | None = None) -> AcpClient:
    client = object.__new__(AcpClient)
    client._workspace = workspace
    client._session_id = None
    return client


async def test_load_session_success_echoed_id_and_params(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path)
    recorded: dict[str, Any] = {}

    async def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        recorded["method"] = method
        recorded["params"] = params
        recorded["timeout_seconds"] = timeout_seconds
        return {"jsonrpc": "2.0", "id": 1, "result": {"sessionId": "agent-sess-42"}}

    monkeypatch.setattr(client, "call", fake_call)
    servers = [{"name": "docs", "command": "npx", "args": ["docs-mcp"]}]
    loaded = await client.load_session(
        "agent-sess-42",
        mcp_servers=servers,
        timeout_seconds=12.5,
    )

    assert loaded == "agent-sess-42"
    assert recorded["method"] == METHOD_SESSION_LOAD
    assert recorded["params"] == {
        "sessionId": "agent-sess-42",
        "cwd": str(tmp_path),
        "mcpServers": servers,
    }
    assert recorded["params"]["mcpServers"] is not servers
    assert recorded["timeout_seconds"] == 12.5


async def test_load_session_accepts_empty_result_and_sends_the_workspace_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path)
    recorded: dict[str, Any] = {}

    async def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        recorded["params"] = params
        return {"jsonrpc": "2.0", "id": 1, "result": {}}

    monkeypatch.setattr(client, "call", fake_call)
    loaded = await client.load_session("sess-99")

    assert loaded == "sess-99"
    assert recorded["params"] == {
        "sessionId": "sess-99",
        "cwd": str(tmp_path),
        "mcpServers": [],
    }


async def test_load_session_requires_start() -> None:
    client = _make_client(None)
    with pytest.raises(RuntimeError, match="start\\(\\) before load_session\\(\\)"):
        await client.load_session("sess-1")


def test_load_session_has_no_cwd_parameter() -> None:
    """The containment halves are not separable by an argument: there is no
    ``cwd`` to point the agent somewhere other than the spawn workspace."""
    import inspect

    parameters = inspect.signature(AcpClient.load_session).parameters
    assert "cwd" not in parameters
    assert list(parameters) == ["self", "session_id", "mcp_servers", "timeout_seconds"]


async def test_the_live_session_id_is_kept_for_a_later_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path)
    assert client.session_id is None

    async def new_call(method: str, params: Any = None, *, timeout_seconds: float = 0.0):
        return {"jsonrpc": "2.0", "id": 1, "result": {"sessionId": "fresh-1"}}

    monkeypatch.setattr(client, "call", new_call)
    assert await client.new_session() == "fresh-1"
    assert client.session_id == "fresh-1"

    async def load_call(method: str, params: Any = None, *, timeout_seconds: float = 0.0):
        return {"jsonrpc": "2.0", "id": 2, "result": {}}

    monkeypatch.setattr(client, "call", load_call)
    assert await client.load_session("resumed-2") == "resumed-2"
    assert client.session_id == "resumed-2"


@pytest.mark.parametrize("bad_id", ["", None, 123])
async def test_load_session_rejects_missing_or_invalid_session_id(
    tmp_path: Path, bad_id: Any
) -> None:
    client = _make_client(tmp_path)
    with pytest.raises(AcpError) as exc_info:
        await client.load_session(bad_id)
    assert exc_info.value.code == INVALID_PARAMS


@pytest.mark.parametrize("bad_returned_id", ["", 42, {}])
async def test_load_session_rejects_invalid_returned_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_returned_id: Any
) -> None:
    client = _make_client(tmp_path)

    async def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": 1, "result": {"sessionId": bad_returned_id}}

    monkeypatch.setattr(client, "call", fake_call)
    with pytest.raises(AcpError) as exc_info:
        await client.load_session("sess-1")
    assert exc_info.value.code == INVALID_PARAMS


async def test_load_session_propagates_agent_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path)

    async def fake_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": RESOURCE_NOT_FOUND, "message": "unknown session"},
        }

    monkeypatch.setattr(client, "call", fake_call)
    with pytest.raises(AcpError) as exc_info:
        await client.load_session("missing-sess")
    assert exc_info.value.code == RESOURCE_NOT_FOUND
    assert "unknown session" in str(exc_info.value)


async def test_load_session_propagates_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path)

    async def slow_call(
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout_seconds: float = 0.0,
    ) -> dict[str, Any]:
        raise TimeoutError(f"ACP request {method!r} timed out after {timeout_seconds}s")

    monkeypatch.setattr(client, "call", slow_call)
    with pytest.raises(TimeoutError, match="session/load"):
        await client.load_session("sess-slow", timeout_seconds=0.05)


async def test_a_loaded_session_resumes_across_client_processes(
    ledger: Any, tmp_path: Path
) -> None:
    """The loopback shape of #416: the id the first client printed is the
    one the second client loads, over the real wire, against the same
    jailed workspace; an unknown id is the agent's "resource not found"."""
    import sys

    from paa.sandbox.subprocess_backend import SubprocessSandbox

    from .conftest import HERE

    workspace = tmp_path / "agent-ws"
    workspace.mkdir()
    command = (
        sys.executable,
        str(HERE / "fake_agent.py"),
        "--scenario",
        "stream",
        "--workspace",
        str(workspace),
    )
    first = AcpClient(command, policy=None, ledger=ledger)
    await first.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
    try:
        await first.initialize()
        fresh = await first.new_session()
    finally:
        await first.close()
    assert fresh == "fake-agent-session"

    second = AcpClient(command, policy=None, ledger=ledger)
    await second.start(SubprocessSandbox(), workspace=workspace, timeout_seconds=None)
    try:
        await second.initialize()
        assert await second.load_session(fresh) == fresh
        with pytest.raises(AcpError) as raised:
            await second.load_session("never-created")
        assert raised.value.code == RESOURCE_NOT_FOUND
    finally:
        await second.close()


def test_opencode_cli_passes_string_session_id_not_option_info(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``paa acp opencode`` forwards a real string ``session_id`` to ``client()`` (#416)."""
    from typer.testing import CliRunner

    from paa.cli import acp as acp_cli

    captured: list[dict[str, Any]] = []

    def fake_client(**kwargs: Any) -> None:
        captured.append(kwargs)

    monkeypatch.setattr(
        "paa.acp.opencode.resolve_opencode_acp_command",
        lambda: ("/usr/bin/opencode", "acp"),
    )
    monkeypatch.setattr(acp_cli, "client", fake_client)

    runner = CliRunner()
    res_default = runner.invoke(
        acp_cli.app,
        ["opencode", "--prompt", "hello", "--workspace", str(tmp_path)],
    )
    assert res_default.exit_code == 0, res_default.output
    assert len(captured) == 1
    assert captured[0]["session_id"] == ""
    assert isinstance(captured[0]["session_id"], str)

    res_resume = runner.invoke(
        acp_cli.app,
        [
            "opencode",
            "--prompt",
            "follow up",
            "--workspace",
            str(tmp_path),
            "--session-id",
            "sess-123",
        ],
    )
    assert res_resume.exit_code == 0, res_resume.output
    assert len(captured) == 2
    assert captured[1]["session_id"] == "sess-123"
