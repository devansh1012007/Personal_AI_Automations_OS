"""The ``paa mcp serve`` door: config failure and Ctrl-C are not tracebacks.

stdout is the JSON-RPC wire, so the door's failures must be one named line
and a clean exit — never a traceback a client would try to parse, and never
a KeyboardInterrupt spilling over a session the operator ended on purpose.

The two seams both live at the door: ``get_settings`` (the one call that can
fail before the server starts) and ``asyncio.run`` (the one call Ctrl-C
interrupts). Both are patched here; nothing in this file touches the wire.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every serve test gets a throwaway home, so the config is valid."""
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_OBSERVABILITY__LOG_LEVEL", "WARNING")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield
    reset_settings_cache()


class TestServeConfigFailure:
    """A broken configuration refuses by name before the server starts."""

    def test_a_bad_config_is_a_named_exit_not_a_traceback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import pydantic

        import paa.cli.mcp as mcp_module
        from paa.config import MCPSettings

        try:
            MCPSettings.model_validate({"token_env": 123})
        except pydantic.ValidationError as exc:
            validation_error = exc

        def _broken_settings() -> object:
            raise validation_error

        monkeypatch.setattr(mcp_module, "get_settings", _broken_settings)

        result = runner.invoke(app, ["mcp", "serve"])

        assert result.exit_code == 1
        assert not isinstance(result.exception, pydantic.ValidationError)
        assert "paa mcp serve: invalid configuration" in result.output


class TestServeCtrlC:
    """Ctrl-C ends the server; the operator's keyboard is not a crash."""

    def test_a_keyboard_interrupt_is_suppressed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import paa.cli.mcp as mcp_module

        async def _interrupted(*args: object, **kwargs: object) -> None:
            raise KeyboardInterrupt

        monkeypatch.setattr(mcp_module, "_serve", _interrupted)

        result = runner.invoke(app, ["mcp", "serve"])

        assert result.exit_code == 0, result.output
        assert result.exception is None
