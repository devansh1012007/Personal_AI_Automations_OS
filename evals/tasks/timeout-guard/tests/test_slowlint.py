"""The timeout-guard contract: the linter answers, inside the budget."""

from __future__ import annotations

from slowlint import check


def test_balanced_text_is_zero() -> None:
    assert check("(a[b]{c})") == 0


def test_unmatched_openers_count() -> None:
    assert check("(a") == 1
    assert check("{[(") == 3


def test_unmatched_closers_count() -> None:
    assert check("a)") == 1
    assert check(")]}") == 3


def test_a_mismatched_kind_counts_twice_over() -> None:
    # The wrong-kind closer is one unbalanced bracket; the opener it
    # failed to close is still on the stack at the end — a second one.
    assert check("(]") == 2


def test_plain_text_is_zero() -> None:
    assert check("no brackets at all") == 0
