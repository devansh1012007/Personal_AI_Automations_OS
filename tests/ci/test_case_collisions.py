"""Case-insensitive Git path collision checks."""

from __future__ import annotations

import runpy
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_FIND = runpy.run_path(str(_ROOT / "scripts" / "check_case_collisions.py"))[
    "find_case_insensitive_collisions"
]


def test_detects_directory_collision_even_when_child_names_differ() -> None:
    collisions = _FIND(
        ["docs/Audit/architecture.md", "docs/audit/remediation/plan.md"]
    )

    assert collisions == [("docs/audit", ("docs/Audit", "docs/audit"))]


def test_detects_full_file_path_case_collision() -> None:
    collisions = _FIND(["README.md", "readme.MD"])

    assert collisions == [("readme.md", ("README.md", "readme.MD"))]


def test_detects_unicode_normalization_and_casefold_collisions() -> None:
    collisions = _FIND(["docs/café.md", "docs/cafe\u0301.MD"])

    assert len(collisions) == 1
    assert set(collisions[0][1]) == {"docs/café.md", "docs/cafe\u0301.MD"}


def test_keeps_distinct_case_sensitive_names_that_do_not_collide() -> None:
    assert _FIND(["docs/architecture.md", "docs/remediation/plan.md"]) == []
