"""The ``integration_home`` fixture's own isolation contract (R-W1-09).

The repo's established protocol resets the ``get_settings()`` lru_cache on
**both** sides of a PAA_HOME fixture — the parent ``tests/conftest.py`` does,
and ``tests/cli/test_memory.py`` does with an explicit comment, because this
exact leak class was found and fixed once before. ``integration_home`` is the
same fixture and must obey the same rule: a ``get_settings()`` call seeded
mid-test caches a ``Settings`` whose ``home`` points inside ``tmp_path``, which
pytest deletes at teardown. ``monkeypatch`` restores ``PAA_HOME`` but cannot
invalidate the cache, so without the teardown reset every later consumer of
``get_settings()`` reads a dangling home.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from paa.config import get_settings


def test_a_settings_call_inside_the_fixture_is_scoped_to_it(
    integration_home: Path,
) -> None:
    """Seeding the cache mid-fixture yields the fixture's own home."""
    seeded = get_settings()
    assert seeded.home == integration_home


def test_a_settings_call_after_the_fixture_sees_no_dangling_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The teardown reset: the cache cannot outlive the fixture.

    This test does not reset the cache itself and does not use
    ``integration_home`` — it reads whatever the previous test's fixture
    teardown left behind. With the teardown reset in place, the cache is
    cold and a fresh ``Settings()`` resolves this test's own PAA_HOME.
    Without it, the cached Settings still points inside the *previous*
    test's deleted ``tmp_path`` — a dangling home — and the assertion
    fails.
    """
    other = tmp_path / "elsewhere"
    other.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(other))
    assert get_settings().home == other
