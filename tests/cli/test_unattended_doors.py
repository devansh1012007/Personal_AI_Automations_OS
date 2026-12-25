"""The unattended doors — P2-1's refuse-silent-degrade rule at every entry point.

``paa record run`` held the pattern; the remaining doors (``mcp serve``,
``acp serve``, ``observe``, ``thread run``, ``eval``) must refuse the same
silent advisory-containment degrade the same way: a named, greppable refusal
(``PROCESS_SANDBOX_UNATTENDED``), the escape hatch named in the message,
exit 2 — and interactive runs keep the loud warning.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()


def _no_container_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the auto walk's probes: no docker, no WSL (REV-1 M-10)."""
    from paa.sandbox.docker_backend import DockerSandbox
    from paa.sandbox.wsl_backend import WslSandbox

    async def _unhealthy(self: object) -> bool:
        return False

    monkeypatch.setattr(DockerSandbox, "healthcheck", _unhealthy)
    monkeypatch.setattr(WslSandbox, "healthcheck", _unhealthy)


@pytest.fixture(autouse=True)
def _auto_lands_on_subprocess(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Drop any explicit backend pin; the auto walk lands on subprocess."""
    monkeypatch.delenv("PAA_SANDBOX__BACKEND", raising=False)
    monkeypatch.delenv("PAA_ALLOW_PROCESS_SANDBOX", raising=False)
    monkeypatch.setenv("PAA_HOME", str(tmp_path / "home"))  # type: ignore[attr-defined]
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    _no_container_backends(monkeypatch)
    from paa.config import reset_settings_cache

    reset_settings_cache()


class _NeverAPipeTransport:
    """The teardown path's only demand of the transport: close, quietly."""

    def close(self) -> None:
        pass


async def _stdin_at_eof() -> tuple[asyncio.StreamReader, _NeverAPipeTransport]:
    """A stdin whose client hung up before the server read one frame."""
    reader = asyncio.StreamReader()
    reader.feed_eof()
    return reader, _NeverAPipeTransport()


def _serve_reads_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stop the serve loops' stdin read at once.

    The runner's fake stdin has no file descriptor, so the doors' real
    ``_stdin_reader`` cannot wrap it. On POSIX ``connect_read_pipe`` fails
    fast and the invoke ends with that exception — an empty output the
    absence assertion passes on by accident. On Windows the proactor
    registers the read and waits for an I/O completion that never fires,
    hanging the suite until ``timeout-minutes`` kills the job. A reader
    already at EOF is the honest shape for "an interactive spawn whose
    client hung up immediately": the session serves nothing and exits
    cleanly, so what the test observes is the door actually serving, not
    the crash's empty output.
    """
    monkeypatch.setattr("paa.cli.mcp._stdin_reader", _stdin_at_eof)
    monkeypatch.setattr("paa.cli.acp._stdin_reader", _stdin_at_eof)


class TestMcpServeDoor:
    def test_unattended_refuses_by_name(self) -> None:
        result = runner.invoke(app, ["mcp", "serve", "--unattended"], input="")
        assert result.exit_code == 2, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output

    def test_interactive_keeps_the_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _serve_reads_nothing(monkeypatch)
        result = runner.invoke(app, ["mcp", "serve"], input="")
        assert result.exit_code == 0, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" not in result.output


class TestAcpServeDoor:
    def test_unattended_refuses_by_name(self) -> None:
        result = runner.invoke(app, ["acp", "serve", "--unattended"], input="")
        assert result.exit_code == 2, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output

    def test_interactive_keeps_the_warning(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _serve_reads_nothing(monkeypatch)
        result = runner.invoke(app, ["acp", "serve"], input="")
        assert result.exit_code == 0, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" not in result.output


class TestObserveDoor:
    def test_unattended_refuses_by_name(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app,
            ["observe", "--workspace", str(ws), "--unattended", "--", "true"],
        )
        assert result.exit_code == 2, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output

    def test_interactive_keeps_the_warning(self, tmp_path: Path) -> None:
        ws = tmp_path / "ws"
        ws.mkdir()
        result = runner.invoke(
            app, ["observe", "--workspace", str(ws), "--", "true"]
        )
        assert "PROCESS_SANDBOX_UNATTENDED" not in result.output


class TestThreadRunDoor:
    def test_unattended_refuses_by_name(self, tmp_path: Path) -> None:
        result = runner.invoke(
            app,
            ["thread", "run", "hello thread", "--unattended"],
        )
        assert result.exit_code == 2, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output


class TestEvalDoor:
    def test_unattended_refuses_by_name(self) -> None:
        result = runner.invoke(
            app,
            ["eval", "run", "--harnesses", "recorded-fake", "--unattended"],
        )
        assert result.exit_code == 2, result.output
        assert "PROCESS_SANDBOX_UNATTENDED" in result.output
        assert "PAA_ALLOW_PROCESS_SANDBOX=1" in result.output
