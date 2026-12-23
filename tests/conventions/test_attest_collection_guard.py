"""The attest collection guard skips per item, never at import time.

``tests/attest/conftest.py`` used to call ``pytest.importorskip`` at module
scope, and a ``Skipped`` escaping a conftest import is a ``BaseException``
nothing catches on a short-circuited run — ``pytest tests/attest`` on a
minimal install died with a raw traceback (issue #97). The guard now marks
the directory's items skipped in ``pytest_collection_modifyitems``. This
lock holds the guard to that shape: the old failure mode returns the moment
a module-scope ``importorskip`` does, and no minimal-install gate would
notice (the developer venv has the extra, so CI's whole-run never sees the
crash either).
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
ATTEST_CONFTEST = REPO_ROOT / "tests" / "attest" / "conftest.py"


class _FakeItem:
    """The item shape the hook touches: a path and marker recording."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.markers: list[Any] = []

    def add_marker(self, marker: Any) -> None:
        self.markers.append(marker)


def _load_conftest() -> Any:
    """The conftest as a module, loaded by path (conftests have no package)."""
    spec = importlib.util.spec_from_file_location(
        "attest_conftest_under_test", ATTEST_CONFTEST
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_guard_has_no_module_scope_importorskip() -> None:
    """The crash shape itself (issue #97): importorskip at conftest import.

    A ``Skipped`` raised while pytest imports the conftest escapes as a
    ``BaseException``; the whole point of the guard's rewrite is that this
    call does not exist at module scope.
    """
    tree = ast.parse(ATTEST_CONFTEST.read_text(encoding="utf-8"))
    calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "importorskip"
    ]
    assert not calls, (
        "tests/attest/conftest.py must not call pytest.importorskip at module "
        "scope — a minimal install invoked on tests/attest dies with a raw "
        "Skipped traceback (issue #97)"
    )


def test_absent_extra_skips_only_attest_items(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With the extra absent, the skip reaches this directory's items only."""
    conftest = _load_conftest()
    monkeypatch.setattr(conftest, "_cryptography_available", lambda: False)
    attest = _FakeItem(REPO_ROOT / "tests" / "attest" / "test_bundle.py")
    foreign = _FakeItem(REPO_ROOT / "tests" / "cli" / "test_cli.py")

    conftest.pytest_collection_modifyitems(config=None, items=[attest, foreign])

    assert len(attest.markers) == 1, "the attest item must be skipped exactly once"
    reason = attest.markers[0].mark.kwargs.get("reason")
    assert reason == "needs the attest extra (pip install 'paa[attest]')"
    # The hook sees the whole session's items: a foreign suite's test must
    # never inherit this directory's skip.
    assert foreign.markers == []


def test_present_extra_marks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the extra installed the hook is a no-op (the dev shape)."""
    conftest = _load_conftest()
    monkeypatch.setattr(conftest, "_cryptography_available", lambda: True)
    items = [_FakeItem(REPO_ROOT / "tests" / "attest" / "test_bundle.py")]

    conftest.pytest_collection_modifyitems(config=None, items=items)

    assert items[0].markers == []


def test_every_attest_module_declares_the_requires_attest_mark() -> None:
    """The skip and the modules' own requirement marker stay aligned.

    Each attest test module carries ``pytest.mark.requires_attest``; a
    module that stopped declaring it would still be skipped here (the
    conftest is directory-scoped) but would silently no longer be counted
    by anything that selects on the marker — two spellings of one fact
    drifting apart.
    """
    modules = sorted((REPO_ROOT / "tests" / "attest").glob("test_*.py"))
    assert modules, "tests/attest has no test modules — the guard guards nothing"
    for path in modules:
        assert "requires_attest" in path.read_text(encoding="utf-8"), (
            f"{path.name} does not declare pytest.mark.requires_attest — the "
            "conftest's directory-wide skip and the marker disagree"
        )
