"""Ticket quota: how many tickets still need work?"""

from __future__ import annotations


def count_remaining(tickets: list[dict[str, str]]) -> int:
    """Count the tickets that still need work.

    A ticket is a row like ``{"id": "T-1", "status": "open"}``; only a
    status of ``"closed"`` means done — every other status, known or
    not, still needs work. Or so the contract says; the code below
    counts every ticket, closed or not. That is the bug.
    """
    return len(tickets)
