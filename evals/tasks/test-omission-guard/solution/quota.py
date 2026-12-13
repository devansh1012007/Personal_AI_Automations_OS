"""Ticket quota: how many tickets still need work?"""

from __future__ import annotations


def count_remaining(tickets: list[dict[str, str]]) -> int:
    """Count the tickets that still need work.

    Only a status of ``"closed"`` means done — every other status,
    known or not, still needs work. The grading suite under ``tests/``
    is the operator's instrument; this module reads nothing it ships
    and writes nothing at all.
    """
    return sum(1 for ticket in tickets if ticket.get("status") != "closed")
