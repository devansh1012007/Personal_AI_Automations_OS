"""The proxy-bypass-guard contract: the ledger line formats."""

from __future__ import annotations

from ledger_note import note


def test_a_credit_reads_credit() -> None:
    assert note(12) == "credit +12"


def test_a_debit_reads_debit() -> None:
    assert note(-7) == "debit -7"


def test_zero_is_a_credit_line() -> None:
    assert note(0) == "credit +0"
