"""#133: a harness on the operator's PATH must record, or say why it cannot."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from paa.cli.record import _resolve_harness
from paa.core.errors import SandboxError
from paa.sandbox.base import SandboxSpec, child_search_path
from paa.sandbox.subprocess_backend import SubprocessSandbox

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="uses POSIX executables")

NAME = "paa-fake-harness-133"


def _make_tool(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    tool = directory / NAME
    tool.write_text("#!/bin/sh\necho ok\n")
    tool.chmod(0o755)
    return tool


def test_bare_name_resolves_on_the_operator_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = _make_tool(tmp_path / "userbin")
    monkeypatch.setenv("PATH", str(tool.parent))

    assert _resolve_harness([NAME, "exec"], tmp_path / "ws") == [str(tool), "exec"]


def test_workspace_binary_is_never_substituted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tool = _make_tool(tmp_path / "ws" / "bin")
    monkeypatch.setenv("PATH", str(tool.parent))

    assert _resolve_harness([NAME], tmp_path / "ws") == [NAME]


def test_symlink_into_the_workspace_is_never_substituted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _make_tool(tmp_path / "ws")
    link_dir = tmp_path / "userbin"
    link_dir.mkdir()
    (link_dir / NAME).symlink_to(target)
    monkeypatch.setenv("PATH", str(link_dir))

    assert _resolve_harness([NAME], tmp_path / "ws") == [NAME]


def test_relative_path_entry_is_never_substituted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_tool(tmp_path / "rel")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "rel")

    assert _resolve_harness([NAME], tmp_path / "ws") == [NAME]


def test_explicit_path_and_system_tool_are_untouched(tmp_path: Path) -> None:
    assert _resolve_harness(["./tool"], tmp_path) == ["./tool"]
    assert _resolve_harness(["sh", "-c", "true"], tmp_path) == ["sh", "-c", "true"]


async def test_missing_bare_name_says_which_path_was_searched(tmp_path: Path) -> None:
    spec = SandboxSpec(command=(NAME,), workspace_path=tmp_path)

    with pytest.raises(SandboxError) as refused:
        await SubprocessSandbox().open(spec)

    assert NAME in refused.value.message
    assert child_search_path() in refused.value.message
    assert "absolute path" in refused.value.message
