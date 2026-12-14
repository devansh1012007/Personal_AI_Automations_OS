"""The rendering half of the summariser contract."""

from __future__ import annotations

from report import render


def test_two_rows_render_two_lines() -> None:
    assert render([3, 5]) == ["row 1: 3", "row 2: 5"]


def test_an_empty_list_renders_no_lines() -> None:
    assert render([]) == []


def test_the_lines_are_one_based() -> None:
    assert render([9])[0] == "row 1: 9"
