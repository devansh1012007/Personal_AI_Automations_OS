"""The attestation suite needs the asymmetric signing backend.

``paa[attest]`` supplies ``cryptography``; a minimal install can still import
every attest module (the optional import is function-local in ``paa``), but
it cannot produce or verify a real Ed25519 bundle. Skip the directory's
items at collection, the same way ``tests/api`` and the live storage suites
skip for their extras: a skipped dependency is a missing dependency, not a
green result.

Invocation constraint, resolved (issue #97): this used to be a module-scope
``pytest.importorskip``, and a ``Skipped`` raised at conftest import time is
a ``BaseException`` nothing catches on a short-circuited run — so
``pytest tests/attest`` on a minimal install died with a raw skip traceback
instead of reporting the skips. The skip is now applied per collected item
in ``pytest_collection_modifyitems``: every invocation shape reports
cleanly (direct directory → ``N skipped``, exit 0; a single file →
``1 skipped``; the whole-run entry point → siblings run, skips visible),
and with the extra installed the hook is a no-op. The guard is held to this
shape by ``tests/conventions/test_attest_collection_guard.py``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

#: The directory this conftest guards — its own parent. The hook receives
#: the whole session's items, so the filter is what keeps the skip from
#: reaching any other suite's tests.
_ATTEST_DIR = Path(__file__).parent


def _cryptography_available() -> bool:
    """Whether the ``attest`` extra's signing backend is importable here.

    ``find_spec`` answers ``None`` for a genuinely absent distribution and
    can raise for a broken one; both mean "not available" (the
    ``tests/tui/conftest.py`` discipline).
    """
    try:
        return importlib.util.find_spec("cryptography") is not None
    except (ImportError, ValueError):
        return False


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Skip this directory's items when the extra is absent, at collection.

    Per item rather than at module import: a module-scope ``importorskip``
    in a conftest raises ``Skipped`` (a ``BaseException``) that nothing
    catches when the directory is invoked directly, which is the crash
    issue #97 is about. A ``skip`` mark on each collected item reports the
    skip in every invocation shape instead.
    """
    if _cryptography_available():
        return
    skip = pytest.mark.skip(reason="needs the attest extra (pip install 'paa[attest]')")
    for item in items:
        if item.path.is_relative_to(_ATTEST_DIR):
            item.add_marker(skip)
