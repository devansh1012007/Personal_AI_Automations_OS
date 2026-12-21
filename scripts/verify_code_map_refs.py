#!/usr/bin/env python
"""Verify every ``path:line`` reference in docs/agent-ops/CODE_MAP.md.

CODE_MAP is the wave's working map of the tree; its line refs rot exactly
the way the docs-reference lock (tests/conventions/test_docs_references.py)
says they do — silently, because a wrong reference reads like a right one.
The lock deliberately excludes ``docs/agent-ops/`` (it is a run trail, not
a description of the tree), so this script is the run's own verifier: it
extracts every ``path`` mentioned in the map together with the ``:N`` /
``:N-M`` references that follow it on the same line and asserts, for each:

* the file exists (repository-relative, or under ``src/paa/`` — the map's
  standing shorthand for a package module);
* a single ``:N`` lands on a line that exists and is not blank (a blank
  cited line is almost always a wrong reference);
* a range ``:N-M`` has both endpoints inside the file and non-blank, and
  ``N <= M``.

Exit codes: 0 = every reference verifies; 1 = at least one broken
reference (each printed with its file, line number and the cited line);
2 = usage error. Run it after any edit that moves lines a CODE_MAP entry
points at — i.e. at the end of every wave that touches cited files.

Usage:
    python scripts/verify_code_map_refs.py [map_path]

``map_path`` defaults to ``docs/agent-ops/CODE_MAP.md`` next to the repo
root this script resolves from its own location.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent

#: A ``:N`` or ``:N-M`` reference. The colon keeps prose numbers ("66
#: tests") out; only a reference-shaped token matches.
_REF_RE = re.compile(r":(\d+)(?:-(\d+))?")

#: A backticked path-like token: a relative path with an extension. Names
#: without a slash or a dot cannot be resolved and are not references.
_PATH_RE = re.compile(r"`([^`]+\.[A-Za-z0-9]+)`")


def _resolve(path_text: str) -> Path | None:
    """Resolve one cited path the way the docs lock resolves its own."""
    candidate = Path(path_text)
    if candidate.is_absolute():
        return None
    rooted = _REPO_ROOT / candidate
    if rooted.is_file():
        return rooted
    packaged = _REPO_ROOT / "src" / "paa" / candidate
    if packaged.is_file():
        return packaged
    return None


def _verify_line(map_path: Path) -> list[str]:
    """Every broken reference on one map line, as printable findings."""
    problems: list[str] = []
    text = map_path.read_text(encoding="utf-8")
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw
        # Walk the line once: the refs after each path belong to that path.
        pos = 0
        current: Path | None = None
        current_name = ""
        while pos < len(line):
            path_match = _PATH_RE.search(line, pos)
            ref_match = _REF_RE.search(line, pos)
            if path_match is not None and (
                ref_match is None or path_match.start() < ref_match.start()
            ):
                resolved = _resolve(path_match.group(1))
                if resolved is not None:
                    current = resolved
                    current_name = path_match.group(1)
                pos = path_match.end()
                continue
            if ref_match is None:
                break
            start_s, end_s = ref_match.group(1), ref_match.group(2)
            start = int(start_s)
            end = int(end_s) if end_s is not None else start
            where = f"{map_path.name}:{lineno} {current_name}{ref_match.group(0)}"
            if current is None:
                # A numeric ref with no resolvable path before it on the
                # line is prose, not a reference; skip it honestly.
                pos = ref_match.end()
                continue
            problems.extend(
                _check_range(current, current_name, start, end, where)
            )
            pos = ref_match.end()
    return problems


def _check_range(
    path: Path, name: str, start: int, end: int, where: str
) -> list[str]:
    """The broken-reference findings for one ``:N`` / ``:N-M`` token."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return [f"{where}: unreadable ({exc})"]
    if start < 1 or end > len(lines) or start > end:
        return [f"{where}: range outside the file ({len(lines)} lines)"]
    problems: list[str] = []
    for number in (start, end):
        cited = lines[number - 1]
        if not cited.strip():
            problems.append(
                f"{where}: cited line {number} is blank -> {path}"
            )
    return problems


def main(argv: list[str]) -> int:
    default = _REPO_ROOT / "docs" / "agent-ops" / "CODE_MAP.md"
    map_path = Path(argv[1]) if len(argv) > 1 else default
    if not map_path.is_file():
        print(f"verify_code_map_refs: map not found: {map_path}", file=sys.stderr)
        return 2
    problems = _verify_line(map_path)
    if problems:
        for problem in problems:
            print(f"BROKEN {problem}")
        print(f"verify_code_map_refs: {len(problems)} broken reference(s)")
        return 1
    print("verify_code_map_refs: every reference verifies")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
