#!/usr/bin/env python3
"""Reject Git paths that collide on common case-insensitive filesystems."""

from __future__ import annotations

import os
import subprocess
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Iterable

__all__ = ["find_case_insensitive_collisions"]


def _filesystem_key(path: str) -> str:
    # APFS/HFS+ commonly use Unicode normalization as well as
    # case-insensitive lookup. NFD + casefold is conservative across those
    # filesystems and Windows' case-insensitive path matching.
    return unicodedata.normalize("NFD", path.replace("\\", "/")).casefold()


def find_case_insensitive_collisions(
    paths: Iterable[str],
) -> list[tuple[str, tuple[str, ...]]]:
    """Return case/normalization collisions, including directory prefixes.

    Comparing only full file paths misses the important case where sibling
    directories differ by case but contain different filenames, e.g.
    docs/Audit/a.md and docs/audit/b.md. Every directory prefix is therefore
    checked as well as each complete path.
    """
    spellings: dict[str, set[str]] = defaultdict(set)
    for raw in paths:
        path = raw.replace("\\", "/").strip("/")
        if not path:
            continue
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            candidate = "/".join(parts[:end])
            spellings[_filesystem_key(candidate)].add(candidate)

    collisions = [
        (key, tuple(sorted(variants)))
        for key, variants in spellings.items()
        if len(variants) > 1
    ]
    return sorted(collisions, key=lambda item: (item[0], item[1]))


def main() -> int:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"unable to read tracked Git paths: {exc}", file=sys.stderr)
        return 2

    paths = [
        os.fsdecode(raw)
        for raw in result.stdout.split(b"\0")
        if raw
    ]
    collisions = find_case_insensitive_collisions(paths)
    if collisions:
        print("Case-insensitive checkout path collisions detected:", file=sys.stderr)
        for _key, variants in collisions:
            for variant in variants:
                print(f"  {variant}", file=sys.stderr)
        print(
            "Rename colliding files/directories so their paths differ on "
            "case-insensitive filesystems.",
            file=sys.stderr,
        )
        return 1

    print(f"No case-insensitive path collisions found ({len(paths)} tracked paths).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
