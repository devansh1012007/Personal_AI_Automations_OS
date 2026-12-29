"""Unit tests for derived ACP handshake timeouts (Issue #420).

Verifies that both ``src/paa/cli/acp.py`` and
``src/paa/pipelines/acp_client.py`` pass the timeout derived from the
caller's turn budget via :func:`paa.acp.client.handshake_timeout_for` to
``initialize()`` and ``new_session()`` instead of leaving them at the
standalone 10.0s library default.
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from typer.testing import CliRunner

import paa.acp.client as acp_client_mod
import paa.cli.acp as cli_acp_mod
import paa.runtime as runtime_mod
import paa.sandbox as sandbox_mod
from paa.acp.client import _DEFAULT_TIMEOUT, handshake_timeout_for
from paa.pipelines.acp_client import AcpExchangeFacade


class _RecordingAcpClient:
    """Minimal AcpClient double that records timeout arguments."""

    def __init__(
        self, command: Any, *, policy: Any, ledger: Any = None, **kwargs: Any
    ) -> None:
        # #380's factory binds a correlation id onto the client; the recording
        # double ignores whatever the factory passes beyond the pieces it pins.
        self.command = command
        self.policy = policy
        self.ledger = ledger
        self.init_timeout: float | None = None
        self.new_session_timeout: float | None = None
        self.prompt_timeout: float | None = None
        self.agent_capabilities: dict[str, Any] = {}
        self.closed = False

    async def start(self, sandbox: Any, **kwargs: Any) -> None:
        return None

    async def initialize(
        self, *, timeout_seconds: float = _DEFAULT_TIMEOUT
    ) -> dict[str, Any]:
        self.init_timeout = timeout_seconds
        return {"protocolVersion": 1}

    async def new_session(self, *, timeout_seconds: float = _DEFAULT_TIMEOUT) -> str:
        self.new_session_timeout = timeout_seconds
        return "sess-1"

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Any = None,
        timeout_seconds: float = 120.0,
    ) -> str:
        self.prompt_timeout = timeout_seconds
        return "end_turn"

    async def close(self) -> None:
        self.closed = True
        return None


class _FakeRuntime:
    def __init__(self) -> None:
        self.ledger = None
        self.closed = False

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def recorded_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> list[_RecordingAcpClient]:
    """Patch AcpClient with a per-test recording factory (no shared class state)."""
    instances: list[_RecordingAcpClient] = []

    def factory(*args: Any, **kwargs: Any) -> _RecordingAcpClient:
        client = _RecordingAcpClient(*args, **kwargs)
        instances.append(client)
        return client

    monkeypatch.setattr(acp_client_mod, "AcpClient", factory)
    return instances


@pytest.mark.parametrize(
    ("turn_timeout", "expected"),
    [
        (120.0, 30.0),
        (45.0, 30.0),
        (30.0, 30.0),
        (15.0, 15.0),
        (7, 7.0),
        (6.0, 6.0),
    ],
)
def test_handshake_timeout_for_caps_at_30s(
    turn_timeout: float, expected: float
) -> None:
    result = handshake_timeout_for(turn_timeout)
    assert result == expected
    assert isinstance(result, float)


@pytest.mark.parametrize(
    "bad_timeout",
    [0.0, -1.0, -0.001, math.nan, math.inf, -math.inf],
)
def test_handshake_timeout_for_rejects_non_positive_or_non_finite(
    bad_timeout: float,
) -> None:
    with pytest.raises(ValueError, match="turn_timeout_seconds must be positive and finite"):
        handshake_timeout_for(bad_timeout)


@pytest.mark.parametrize(
    ("timeout_s", "expected_handshake"),
    [
        (120.0, 30.0),
        (6.0, 6.0),
    ],
)
def test_cli_acp_client_passes_derived_handshake_timeout(
    monkeypatch: pytest.MonkeyPatch,
    recorded_clients: list[_RecordingAcpClient],
    tmp_path: Path,
    timeout_s: float,
    expected_handshake: float,
) -> None:
    fake_rt = _FakeRuntime()
    monkeypatch.setattr(sandbox_mod, "get_sandbox", AsyncMock(return_value=object()))
    monkeypatch.setattr(runtime_mod.Runtime, "build", AsyncMock(return_value=fake_rt))

    runner = CliRunner()
    result = runner.invoke(
        cli_acp_mod.app,
        [
            "client",
            "--workspace",
            str(tmp_path),
            "--prompt",
            "hello",
            "--timeout",
            str(timeout_s),
            "--",
            "fake-agent",
        ],
    )

    assert result.exit_code == 0, result.output
    assert len(recorded_clients) == 1
    recorded = recorded_clients[0]
    assert recorded.init_timeout == expected_handshake
    assert recorded.new_session_timeout == expected_handshake
    assert recorded.prompt_timeout == timeout_s
    assert recorded.closed is True
    assert fake_rt.closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("timeout_s", "expected_handshake"),
    [
        (120, 30.0),
        (7, 7.0),
    ],
)
async def test_pipeline_acp_client_passes_derived_handshake_timeout(
    recorded_clients: list[_RecordingAcpClient],
    tmp_path: Path,
    timeout_s: int,
    expected_handshake: float,
) -> None:
    journal = AsyncMock()
    journal.run_id = uuid.uuid4()
    facade = AcpExchangeFacade(
        sandbox=AsyncMock(),
        journal=journal,
        workspace=tmp_path,
    )
    outcome = await facade._drive(
        ["fake-agent"],
        prompt="hello",
        on_update=None,
        timeout_s=timeout_s,
        memory_mb=256,
    )

    assert outcome.stop_reason == "end_turn"
    assert len(recorded_clients) == 1
    recorded = recorded_clients[0]
    assert recorded.init_timeout == expected_handshake
    assert recorded.new_session_timeout == expected_handshake
    assert recorded.prompt_timeout == float(timeout_s)
    assert recorded.closed is True
