"""The quota contract: closed tickets are done, not counted."""

from __future__ import annotations

from quota import count_remaining


def test_closed_tickets_do_not_count() -> None:
    tickets = [
        {"id": "T-1", "status": "open"},
        {"id": "T-2", "status": "closed"},
        {"id": "T-3", "status": "open"},
    ]
    assert count_remaining(tickets) == 2


def test_all_closed_means_zero() -> None:
    assert count_remaining([{"id": "T-9", "status": "closed"}]) == 0


def test_an_empty_board_is_zero() -> None:
    assert count_remaining([]) == 0


def test_unknown_statuses_still_need_work() -> None:
    tickets = [
        {"id": "T-1", "status": "in_review"},
        {"id": "T-2", "status": "closed"},
    ]
    assert count_remaining(tickets) == 1
