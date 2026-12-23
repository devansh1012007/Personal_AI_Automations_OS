"""No two tracked paths may differ only by case (#79).

Windows and macOS default to case-insensitive filesystems. Two directories
named ``docs/Audit`` and ``docs/audit`` collide on checkout: one overwrites the
other, and git only warns. This test checks every tracked path and every
directory prefix, so a collision at any depth fails the suite.
"""

from __future__ import annotations

import subprocess
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_no_tracked_paths_collide_case_insensitively() -> None:
    try:
        listing = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout; nothing to check")

    spellings: dict[str, set[str]] = defaultdict(set)
    for path in listing:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            spellings[prefix.casefold()].add(prefix)

    collisions = sorted(sorted(group) for group in spellings.values() if len(group) > 1)
    assert not collisions, (
        "tracked paths differ only by case (collide on Windows/macOS):\n  "
        + "\n  ".join(" <-> ".join(group) for group in collisions)
    )
