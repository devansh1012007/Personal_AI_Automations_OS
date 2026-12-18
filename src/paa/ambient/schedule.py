"""The ambient wall clock — digest ticks and quiet hours (ADR-0061 §6).

The scheduler module is arithmetic, not a loop: it computes when the next
digest tick falls and whether a moment sits inside quiet hours, purely from
config and the moment handed in. Nothing here runs, spawns, or sleeps —
*nothing runs unattended unless the ambient master switch is explicitly
True*, and the loop that owns the sleeping is the runtime daemon's, wired
at enablement. Keeping the arithmetic pure is what makes the cadence
testable to the minute: the tests hand in a moment and assert the answer,
no clocks, no waits.

Two wall-clock rules hold module-wide:

* Every ``HH:MM`` value is strict — two digits, colon, valid range. Config
  re-validates at load (``config._parse_hhmm``, a config-local copy because
  config must not import the layer it configures); this module re-parses
  at use, so an operator editing rows between load and tick cannot
  introduce a silently-never-ticking schedule.
* Times are evaluated in the timezone of the *moment* passed in. The
  daemon wiring passes UTC moments, so the shipped cadence is a UTC
  cadence; an operator who wants local-wall-clock behaviour passes local
  moments. Naive moments are refused — a naive timestamp would make the
  cadence depend on the host's local-time rules, the same refusal the
  ledger's digest contract makes.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from paa.config import AmbientSettings

__all__ = [
    "in_quiet_hours",
    "next_digest_run",
    "parse_hhmm",
]


def parse_hhmm(value: str) -> tuple[int, int]:
    """Parse a strict ``HH:MM`` wall-clock row into (hour, minute).

    Raises :class:`ValueError` on anything else — the same rule config
    enforces at load, re-stated here so the arithmetic can never be fed a
    value the validator never saw.
    """
    parts = value.split(":")
    if len(parts) != 2 or not all(
        p.isascii() and p.isdigit() and len(p) == 2 for p in parts
    ):
        raise ValueError(f"{value!r} is not an HH:MM wall-clock time")
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise ValueError(f"{value!r} is not an HH:MM wall-clock time")
    return hour, minute


def in_quiet_hours(start: str, end: str, moment: datetime) -> bool:
    """Whether ``moment`` sits inside the ``[start, end)`` quiet window.

    A start after end wraps midnight (the shipped default: 22:00-07:00);
    start == end disables the window entirely — a window that is never
    quiet must be *configured*, never assumed. The window is half-open
    ``[start, end)``, so the quiet edge (22:00) is quiet and the wake edge
    (07:00) is not: push resumes exactly when the operator said it may.
    """
    if moment.tzinfo is None:
        raise ValueError(
            "moment must be timezone-aware: a naive timestamp would make "
            "quiet hours depend on the host's local-time rules"
        )
    start_h, start_m = parse_hhmm(start)
    end_h, end_m = parse_hhmm(end)
    start_min, end_min = start_h * 60 + start_m, end_h * 60 + end_m
    if start_min == end_min:
        return False
    now_min = moment.hour * 60 + moment.minute
    if start_min < end_min:
        return start_min <= now_min < end_min
    return now_min >= start_min or now_min < end_min


def next_digest_run(settings: AmbientSettings, now: datetime) -> datetime:
    """The next digest tick strictly after ``now``, from config alone.

    Deterministic and pure: the digest times are config rows
    (``digest_times``, default twice daily), candidates are built on
    ``now``'s own date and timezone, and a day fully past rolls to
    tomorrow's first tick. ``now`` equal to a digest time is *after* that
    tick — a fire exactly on the boundary belongs to the tick that just
    happened, so an idempotent re-check at the tick's own instant does not
    double-schedule it. An empty ``digest_times`` disables the digest tick;
    this refuses rather than inventing a date that will never come.
    """
    if now.tzinfo is None:
        raise ValueError(
            "now must be timezone-aware: a naive timestamp would make the "
            "digest cadence depend on the host's local-time rules"
        )
    rows = sorted({parse_hhmm(t) for t in settings.digest_times})
    if not rows:
        raise ValueError(
            "digest_times is empty: the digest tick is disabled, and a "
            "disabled cadence has no next run to compute"
        )
    for hour, minute in rows:
        candidate = datetime.combine(
            now.date(), time(hour=hour, minute=minute), tzinfo=now.tzinfo
        )
        if candidate > now:
            return candidate
    first_row = rows[0]
    first_tomorrow = datetime.combine(
        now.date() + timedelta(days=1),
        time(hour=first_row[0], minute=first_row[1]),
        tzinfo=now.tzinfo,
    )
    return first_tomorrow
