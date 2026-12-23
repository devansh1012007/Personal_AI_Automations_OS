"""A failed run echoes the end of the child's own output."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from paa.observe.bundle import TranscriptStream
from paa.report import failure


def _bundle(monkeypatch: pytest.MonkeyPatch, stdout: str, stderr: str) -> None:
    fake = SimpleNamespace(
        transcript_stdout=TranscriptStream("stdout", stdout, len(stdout)),
        transcript_stderr=TranscriptStream("stderr", stderr, len(stderr)),
    )
    monkeypatch.setattr(failure, "read_bundle", lambda _path: fake)


def test_stderr_tail_is_shown_with_the_json_path(monkeypatch: pytest.MonkeyPatch) -> None:
    _bundle(monkeypatch, "", "\n".join(f"line {i}" for i in range(30)) + "\nNot logged in\n")
    lines = failure.failure_tail(Path("observe-bundle.json"))
    assert "  Not logged in" in lines
    assert "  line 0" not in lines
    assert lines[-1].endswith("transcript.stderr.text")


def test_stdout_is_used_when_stderr_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    _bundle(monkeypatch, "boom\n", "")
    assert "  boom" in failure.failure_tail("b.json")


def test_terminal_controls_are_flattened(monkeypatch: pytest.MonkeyPatch) -> None:
    _bundle(monkeypatch, "", "\x1b[2Jspoof\n")
    assert not any("\x1b" in line for line in failure.failure_tail("b.json"))


def test_an_unreadable_bundle_is_named(tmp_path: Path) -> None:
    assert "cannot read" in failure.failure_tail(tmp_path / "missing.json")[0]
