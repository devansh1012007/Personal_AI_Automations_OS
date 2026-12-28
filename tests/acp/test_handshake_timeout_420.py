"""Tests for ACP handshake timeout propagation in CLI and pipeline facade (#420)."""

from __future__ import annotations

import inspect
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paa.cli.acp import app as acp_cli_app


def test_acp_client_cli_exposes_handshake_timeout_option() -> None:
    cmd = next(c for c in acp_cli_app.registered_commands if c.name == "client")
    assert cmd.callback is not None
    sig = inspect.signature(cmd.callback)
    assert "handshake_timeout_s" in sig.parameters


@pytest.mark.asyncio
async def test_pipelines_acp_client_passes_derived_handshake_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, float] = {}

    class _StubClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.agent_capabilities: dict[str, Any] = {}

        async def start(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def initialize(self, *, timeout_seconds: float = 10.0) -> dict[str, Any]:
            seen["initialize"] = timeout_seconds
            return {}

        async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
            seen["new_session"] = timeout_seconds
            return "sess-1"

        async def prompt(
            self, session_id: str, prompt: str, *, on_update: Any = None, timeout_seconds: float
        ) -> str:
            seen["prompt"] = timeout_seconds
            return "end_turn"

        async def close(self) -> None:
            return None

    import paa.acp.client as acp_client_mod
    from paa.pipelines.acp_client import AcpExchangeFacade

    monkeypatch.setattr(acp_client_mod, "AcpClient", _StubClient)
    stub_sandbox: Any = SimpleNamespace()
    stub_journal: Any = SimpleNamespace(run_id=uuid.uuid4())
    facade = AcpExchangeFacade(
        sandbox=stub_sandbox,
        journal=stub_journal,
        workspace=tmp_path,
        ledger=None,
    )
    await facade._drive(
        ["fake-agent"], prompt="hello", on_update=None, timeout_s=120, memory_mb=256
    )
    assert seen["initialize"] == 30.0
    assert seen["new_session"] == 30.0
    assert seen["prompt"] == 120.0

    seen.clear()
    await facade._drive(
        ["fake-agent"], prompt="hello", on_update=None, timeout_s=15, memory_mb=256
    )
    assert seen["initialize"] == 15.0
    assert seen["new_session"] == 15.0
    assert seen["prompt"] == 15.0
