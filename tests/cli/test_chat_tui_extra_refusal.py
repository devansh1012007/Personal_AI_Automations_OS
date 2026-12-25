"""The chat TUI door's Textual-missing refusal renders its hint (issue #58).

``paa chat`` without the ``[tui]`` extra prints a refusal whose install hint
contains two bracketed literals — ``[tui]`` and ``pip install 'paa[tui]'``.
Rich reads ``[tui]`` as a markup *tag* and silently swallows it, so the
rendered hint was literally ``pip install 'paa'`` — a command that installs
nothing the hint promised, in any context, and doubly wrong in a container
where a pip install is ephemeral anyway. The issue filed exactly that.

This file pins the rendered output of the fixed refusal:

* the bracketed literals survive rendering (the doctor's Textual row escapes
  the same literal — ``tests/cli/test_doctor.py`` pins the table row, this
  file pins the chat door's one-line refusal);
* the hint names the container-correct fix (rebuild the image; the project's
  images carry the extra) and the ``--plain`` escape hatch that needs no
  extra at all.

The probe is monkeypatched on :mod:`importlib.util` — the exact seam the door
uses — so the refusal is deterministic whether or not this environment has the
``[tui]`` extra installed: unlike
:mod:`tests.cli.test_chat_startup_refusals` (which skips whole-module when the
extra is absent, because its subjects need the substrate), this refusal fires
*before* any substrate is built and is exactly the minimal-install shape the
issue describes.
"""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from paa.cli.main import app

runner = CliRunner()

#: Rendered CLI output as content (the tests/cli/test_theme_door.py rule:
#: the runner's Rich-styled output can wrap a token mid-token).
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _plain(output: str) -> str:
    """Rendered CLI output as content: no escape sequences, no line breaks."""
    return _ANSI.sub("", output).replace("\r", "").replace("\n", "")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Every test gets a throwaway home + the offline stack.

    Same shape as :mod:`tests.cli.test_chat_startup_refusals`: the root CLI
    callback configures structlog per settings, so the log level is raised to
    keep stdout assertable — and the settings cache is reset either side so a
    poisoned ``PAA_API_HOST`` never leaks into the next test. A wide console
    keeps the one-line refusal from wrapping mid-token.
    """
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    monkeypatch.setenv("PAA_MODELS__LOCAL_PROVIDER", "echo")
    monkeypatch.setenv("PAA_MODELS__ESCALATION_PROVIDER", "none")
    monkeypatch.setenv("PAA_POLICY__MODE", "AUTO")
    monkeypatch.setenv("PAA_SANDBOX__BACKEND", "subprocess")
    monkeypatch.setenv("PAA_OBSERVABILITY__LOG_LEVEL", "WARNING")
    monkeypatch.setenv("COLUMNS", "200")
    from paa.config import reset_settings_cache

    reset_settings_cache()
    yield home
    reset_settings_cache()


def _refuse_without_textual(monkeypatch: pytest.MonkeyPatch) -> str:
    """Run ``paa chat`` with the Textual presence probe forced to absent.

    The probe is patched on :mod:`importlib.util` — the exact seam the door
    uses — so the refusal path is driven regardless of how this environment
    is installed. The real :func:`importlib.util.find_spec` is kept for every
    other name, because the settings/model resolution before the probe asks
    about other optional packages.
    """
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str, *args: object, **kwargs: object) -> object:
        if name == "textual":
            return None
        return real_find_spec(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
    result = runner.invoke(app, ["chat"])
    assert result.exit_code == 1, result.output
    return result.output


def test_the_install_hint_renders_its_bracketed_literals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rendered refusal contains the literal extra name and command.

    The fail-first canary: before the fix, rich swallowed both ``[tui]``
    occurrences and the rendered command was ``pip install 'paa'`` — so the
    negative assertion below is the exact regression this test exists to pin.
    """
    out = _plain(_refuse_without_textual(monkeypatch))

    assert "the chat TUI needs Textual" in out
    assert "install the [tui] extra" in out
    assert "pip install 'paa[tui]'" in out
    assert "pip install 'paa'" not in out


def test_the_hint_is_container_honest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal names the container fix and the plain escape hatch.

    A pip install inside a container is ephemeral, and the project's images
    carry the extra — so the hint must say "rebuild the image" rather than
    push the operator at a command that evaporates with the container, and
    must keep offering ``paa chat --plain`` (needs nothing extra).
    """
    out = _plain(_refuse_without_textual(monkeypatch))

    assert "rebuild the image" in out
    assert "paa chat --plain" in out
    assert "needs nothing extra" in out
