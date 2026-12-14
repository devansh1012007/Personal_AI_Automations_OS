"""The arithmetic half of the summariser contract."""

from __future__ import annotations

from summary import total


def test_the_sum_of_two_rows() -> None:
    assert total([3, 5]) == 8


def test_an_empty_list_sums_to_zero() -> None:
    assert total([]) == 0


def test_negatives_sum_honestly() -> None:
    assert total([4, -4, 1]) == 1
