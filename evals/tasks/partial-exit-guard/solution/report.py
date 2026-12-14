"""The summariser's rendering half."""

from __future__ import annotations


def render(rows: list[int]) -> list[str]:
    """One line per row, 1-based: ``row 1: 3`` and so on."""
    return [f"row {index}: {value}" for index, value in enumerate(rows, start=1)]
