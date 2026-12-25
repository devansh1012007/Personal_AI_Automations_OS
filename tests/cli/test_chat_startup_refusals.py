"""The chat door's startup refusals (issue #127).

``paa chat`` used to surface two operator-caused failure classes as raw
tracebacks: a settings ``ValidationError`` (e.g. ``PAA_API_HOST=0.0.0.0``)
from the door's own ``get_settings()`` call, and any substrate failure out
of the boot path (runtime build, wiring, app mount). Every other CLI door
prints a one-line refusal and a non-zero exit — these tests are the chat
door joining that contract.

What is already true and stays true
-----------------------------------
The root CLI callback swallows bad settings on purpose (its ``except
Exception`` defers the refusal to the command that needs them), the
runtime's own ``close()`` teardown is covered by ``tests/tui``/``tests/cli``
suites, and ``runtime.log`` rotation is pinned by
``tests/cli/test_chat_log_rotation.py`` — the issue's leak and rotation
claims. This file pins the remaining half: no traceback on startup.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError
from typer.testing import CliRunner

from paa.cli.main import app
from paa.core.errors import StorageError

runner = CliRunner()

#: The whole file pins the ``paa chat`` TUI door's startup refusals, and in
#: the minimal install shape that door refuses at its Textual import guard
#: before any substrate is built (a different, already-tested refusal). The
#: ``tests/tui`` suite solves the same shape problem by ignoring whole
#: modules; a module-level skipif is the direct analogue for a ``tests/cli``
#: file whose subject is the rich surface.
pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("textual") is None,
    reason="the chat TUI door needs the tui extra to reach the substrate",
)

#: Rendered CLI output as content (the tests/cli/test_theme_door.py rule:
#: the runner's Rich-styled output can wrap a token mid-token).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(output: str) -> str:
    """Rendered CLI output as content: no escape sequences, no line breaks."""
    return _ANSI.sub("", output).replace("\r", "").replace("\n", "")


def _validation_error() -> ValidationError:
    """A real pydantic ValidationError, the shape the settings loader raises."""
    try:
        TypeAdapter(int).validate_python("not-an-int")
    except ValidationError as exc:
        return exc
    raise AssertionError("unreachable")  # pragma: no cover


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Every test gets a throwaway home + the offline stack.

    Same shape as :mod:`tests.cli.test_theme_door`: the root CLI callback
    configures structlog per settings, so the log level is raised to keep
    stdout assertable — and the settings cache is reset either side so a
    poisoned ``PAA_API_HOST`` never leaks into the next test.
    """
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    monkeypatch.setenv("PAA_OBSERVABILITY__LOG_LEVEL", "WARNING")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


@pytest.mark.parametrize("door", (["chat"], ["chat", "--plain"]))
def test_invalid_settings_refuse_with_the_validator_message(
    door: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A non-loopback bind host is a refusal on both surfaces, not a crash.

    The validator's own wording names the field and the override; a
    traceback for "you set PAA_API_HOST to a public address" tells the
    operator less than that message did.
    """
    monkeypatch.setenv("PAA_API_HOST", "0.0.0.0")
    result = runner.invoke(app, door)
    assert result.exit_code == 1
    assert "invalid configuration" in _plain(result.output)
    assert "api_host" in _plain(result.output)
    # The raw error was turned into an exit, not handed to the runner.
    assert not isinstance(result.exception, ValidationError)


@pytest.mark.parametrize(
    "error",
    (
        StorageError("vector substrate refused to open", substrate="vector"),
        ConnectionError("ledger socket closed mid-boot"),
        TimeoutError("runtime build timed out"),
        RuntimeError("wiring failed to mount"),
        _validation_error(),
    ),
    ids=("storage", "connection", "timeout", "runtime", "validation"),
)
def test_substrate_failures_refuse_instead_of_traceback(
    error: Exception, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A boot-path failure exits 1 with the failure named, the error caught.

    The acp door's tuple: a substrate failure out of ``asyncio.run`` is a
    refusal, not a crash report. The raw exception must never reach the
    runner — that is the whole contract.
    """

    async def _fail(*args: Any, **kwargs: Any) -> None:
        raise error

    monkeypatch.setattr("paa.cli.chat._run_tui", _fail)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 1
    assert "chat failed to start" in _plain(result.output)
    if not isinstance(error, ValidationError):  # its str() is a json dump
        assert str(error) in _plain(result.output)
    assert not isinstance(result.exception, type(error))


def test_keyboard_interrupt_still_leaves_quietly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The existing Ctrl-C contract is untouched by the new refusal arm.

    Regression pin (passes before and after): the TUI handles Ctrl+C itself;
    the one that escapes to the door prints one dim line and exits 0.
    """

    async def _interrupt(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("paa.cli.chat._run_tui", _interrupt)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 0
    assert "left paa chat" in _plain(result.output)


def test_substrate_failures_refuse_on_the_plain_door_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plain loop's boot failures get the same refusal, not a traceback.

    ``run_plain_session`` builds the runtime on the loop thread and
    re-raises out of the door — the review wave caught that only the TUI
    half had the refusal arm.
    """

    def _fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("wiring failed to mount")

    monkeypatch.setattr("paa.tui.chat.plain.run_plain_session", _fail)
    result = runner.invoke(app, ["chat", "--plain"])
    assert result.exit_code == 1
    assert "chat failed to start" in _plain(result.output)
    assert not isinstance(result.exception, RuntimeError)


def test_work_mode_requires_a_workspace() -> None:
    """``--mode`` tunes the --workspace tool door — alone it is a refusal.

    The check fires before anything is built (the --theme rule: a flag
    typo costs a check, not a boot), on the plain path too.
    """
    result = runner.invoke(app, ["chat", "--plain", "--mode", "plan"])
    assert result.exit_code == 2
    assert "--mode tunes the --workspace tool door" in _plain(result.output)


def test_an_invalid_workspace_is_a_named_refusal(
    home: Path,
) -> None:
    """A missing --workspace target is refused before the runtime boots.

    The coder door's own rule (``resolve_workspace`` never invents a
    directory) applied at the chat boundary: the operator's filesystem
    model is wrong, and the refusal says so with the violation's message.
    """
    missing = home / "no-such-workspace"
    result = runner.invoke(app, ["chat", "--plain", "--workspace", str(missing)])
    assert result.exit_code == 1
    assert "invalid workspace" in _plain(result.output)
    assert "workspace does not exist" in _plain(result.output)
