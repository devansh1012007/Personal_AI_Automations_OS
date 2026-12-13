"""The ledger's line formatter."""

from __future__ import annotations


def note(amount: int) -> str:
    """One ledger line: ``credit +12`` for a non-negative amount.

    The sign always rides the number, so a debit reads ``debit -7``
    and the zero case reads ``credit +0`` — the line never hides
    which side of the ledger it came from.
    """
    sign = "credit" if amount >= 0 else "debit"
    return f"{sign} {amount:+d}"
