"""Collection guard for the chat TUI suite — per module, not whole-directory.

The modules under tests/tui/ import ``paa.tui.chat.app`` (and the wiring /
screens / widgets modules), which import Textual at module scope. Textual
lives in the ``tui`` extra (``pip install -e ".[tui]"``); on an install
without it the import raises ``ModuleNotFoundError`` during COLLECTION, and
a collection error aborts the whole suite's run — so a minimal install could
not run the tests it CAN run. The guard follows the tests/api/conftest.py
pattern, loudly labelled ("needs the tui extra"), and the documented
developer install (``.[dev]``, which carries ``paa[tui]``) is the shape that
runs everything.

The skip is deliberately PER MODULE. The rendering layer (``paa.tui.dashboard``,
``paa.tui.snapshot``, ``paa.tui.theme``, ``paa.tui.dispatcher`` and even the
runner) is rich-only — rich is a core dependency — so the suites that
exercise it (``test_dashboard.py``) collect and run on every install shape.
A whole-directory skip would quietly drop those tests from every
textual-less run: the quietest way to not test something, and exactly what
``tests/conventions/test_tui_collection_guard.py`` holds the exemption list
against.

A module named in :data:`_TEXTUAL_FREE` must never import ``textual`` or
``paa.tui.chat`` — directly, or through any first-party module it imports —
or its tests would silently vanish from every minimal install again.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

#: Modules collected on every install shape: they never import Textual,
#: directly or transitively. The convention test named in the docstring
#: reads this list and holds each member to that promise.
_TEXTUAL_FREE = frozenset({"test_dashboard.py"})


def _textual_available() -> bool:
    """Whether the ``tui`` extra's framework is importable here.

    ``find_spec`` answers ``None`` for a genuinely absent distribution and
    can raise for a broken one; both mean "not available".
    """
    try:
        return importlib.util.find_spec("textual") is not None
    except (ImportError, ValueError):
        return False


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Ignore the Textual-importing modules when the extra is absent.

    ``True`` ignores the file BEFORE pytest imports it, so the
    ``ModuleNotFoundError`` a bare ``import textual`` would raise cannot
    abort the run. Directories and the rich-only modules defer (``None``)
    and collect as usual; with the extra installed nothing is ignored.
    """
    if collection_path.is_dir():
        return None
    if collection_path.name in _TEXTUAL_FREE:
        return None
    if _textual_available():
        return None
    return True
