"""The notification policy: the digest fold and the three-case push rule.

ADR-0061 §6 is the contract this file pins: the digest is the default
outbound — refused triggers (unknown senders surface *here*, never as
tasks), created tasks and pending approvals — and push is reserved for
exactly three cases (blocked-on-operator, failure, needs-approval), each
individually config-gated, all subject to quiet hours, all dead while the
master switch is off. Every test here runs on an injected clock: the
policy and the cadence are deterministic functions of config plus a
moment, and the tests prove it to the minute.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from paa.ambient.intake import (
    DECISION_REFUSED_UNKNOWN_SENDER,
    DECISION_TASK_CREATED,
)
from paa.ambient.notify import (
    PUSH_CASES,
    Digest,
    build_digest,
    should_push,
)
from paa.ambient.schedule import in_quiet_hours, next_digest_run, parse_hhmm
from paa.config import AmbientSettings, TelegramChannelSettings
from paa.core.types import EligibilityDecidedPayload, TriggerReceivedPayload

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
NOON = NOW


def _settings(**overrides: object) -> AmbientSettings:
    kwargs: dict[str, object] = {
        "enabled": True,
        "telegram": TelegramChannelSettings(allowed_sender_ids=("111",)),
    }
    kwargs.update(overrides)
    return AmbientSettings(**kwargs)  # type: ignore[arg-type]


def _received(trigger_id: str, *, sender: str = "attacker") -> TriggerReceivedPayload:
    return TriggerReceivedPayload(
        trigger_id=trigger_id,
        channel="telegram",
        sender=sender,
        sender_known=False,
        content_digest="a" * 64,
        content_preview="...",
        received_at=NOW,
    )


def _decided(
    trigger_id: str,
    decision: str,
    *,
    reason: str | None = "sender_not_allowlisted",
    mandate_id: str | None = None,
    requires_approval: bool = False,
    decided_at: datetime | None = None,
) -> EligibilityDecidedPayload:
    return EligibilityDecidedPayload(
        trigger_id=trigger_id,
        decision=decision,
        reason=reason,
        decided_at=decided_at or NOW,
        mandate_id=mandate_id,
        requires_approval=requires_approval,
    )


# ---------------------------------------------------------------------------
# The push policy
# ---------------------------------------------------------------------------


class TestPushPolicy:
    """should_push: the three-case rule plus quiet hours, fail-closed."""

    def test_the_three_cases_are_the_vocabulary(self) -> None:
        assert sorted(PUSH_CASES) == [
            "blocked_on_operator",
            "failure",
            "needs_approval",
        ]

    @pytest.mark.parametrize("case", sorted(PUSH_CASES))
    def test_every_case_pushes_by_default_outside_quiet_hours(self, case: str) -> None:
        assert should_push(case, _settings(), now=NOON) is True

    @pytest.mark.parametrize("case", sorted(PUSH_CASES))
    def test_each_case_is_individually_gated(self, case: str) -> None:
        field = {
            "blocked_on_operator": "push_blocked_on_operator",
            "failure": "push_failure",
            "needs_approval": "push_needs_approval",
        }[case]
        settings = _settings(**{field: False})
        assert should_push(case, settings, now=NOON) is False

    def test_an_unknown_case_is_refused_not_passed(self) -> None:
        """An unknown urgency is not a known emergency."""
        assert should_push("everything_is_fine", _settings(), now=NOON) is False
        assert should_push("", _settings(), now=NOON) is False

    @pytest.mark.parametrize("case", sorted(PUSH_CASES))
    def test_the_master_switch_kills_every_push(self, case: str) -> None:
        """Nothing runs unattended unless enabled is explicitly True."""
        assert should_push(case, _settings(enabled=False), now=NOON) is False


class TestQuietHours:
    """The quiet window is half-open [start, end), wrap-aware, configurable."""

    def test_the_default_window_wraps_midnight(self) -> None:
        settings = _settings()
        assert settings.quiet_hours_start == "22:00"
        assert settings.quiet_hours_end == "07:00"
        # Inside: late evening and the small hours.
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 23, 30, tzinfo=UTC))
            is True
        )
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 3, 0, tzinfo=UTC))
            is True
        )
        # The wake edge is the first permitted minute.
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 7, 0, tzinfo=UTC))
            is False
        )
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 6, 59, tzinfo=UTC))
            is True
        )
        # The quiet edge is the first silent minute.
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 22, 0, tzinfo=UTC))
            is True
        )
        assert (
            in_quiet_hours("22:00", "07:00", datetime(2026, 12, 18, 21, 59, tzinfo=UTC))
            is False
        )

    def test_a_forward_window_is_quiet_inside_its_bounds(self) -> None:
        window = ("09:00", "17:00")
        assert in_quiet_hours(*window, moment=datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
        assert not in_quiet_hours(
            *window, moment=datetime(2026, 12, 18, 8, 59, tzinfo=UTC)
        )
        assert not in_quiet_hours(
            *window, moment=datetime(2026, 12, 18, 17, 0, tzinfo=UTC)
        )

    def test_equal_start_and_end_disable_the_window(self) -> None:
        assert not in_quiet_hours(
            "00:00", "00:00", moment=datetime(2026, 12, 18, 3, 0, tzinfo=UTC)
        )

    def test_push_is_silent_during_quiet_hours_and_resumes_after(self) -> None:
        settings = _settings()
        late = should_push("failure", settings, now=datetime(2026, 12, 18, 23, 0, tzinfo=UTC))
        morning = should_push("failure", settings, now=datetime(2026, 12, 18, 7, 0, tzinfo=UTC))
        assert late is False
        assert morning is True

    def test_a_naive_moment_is_refused(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            in_quiet_hours("22:00", "07:00", moment=datetime(2026, 12, 18, 12, 0))


# ---------------------------------------------------------------------------
# The digest scheduler
# ---------------------------------------------------------------------------


class TestWallClockParsing:
    """Strict HH:MM, everywhere, fail-closed."""

    @pytest.mark.parametrize("value", ["07:30", "00:00", "23:59", "19:05"])
    def test_valid_rows_parse(self, value: str) -> None:
        assert parse_hhmm(value) is not None

    @pytest.mark.parametrize(
        "value", ["7:30", "24:00", "12:60", "12:5", "aa:bb", "12-30", "", "1234", "07:3O"]
    )
    def test_malformed_rows_are_refused(self, value: str) -> None:
        with pytest.raises(ValueError, match="HH:MM"):
            parse_hhmm(value)


class TestDigestCadence:
    """next_digest_run: pure arithmetic from config plus a moment."""

    def test_twice_daily_default_picks_the_next_row_today(self) -> None:
        settings = _settings()
        assert settings.digest_times == ("07:30", "19:30")
        nxt = next_digest_run(settings, datetime(2026, 12, 18, 8, 0, tzinfo=UTC))
        assert nxt == datetime(2026, 12, 18, 19, 30, tzinfo=UTC)

    def test_a_day_fully_past_rolls_to_tomorrows_first_tick(self) -> None:
        nxt = next_digest_run(
            _settings(), datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
        )
        assert nxt == datetime(2026, 12, 19, 7, 30, tzinfo=UTC)

    def test_now_exactly_on_a_tick_is_after_that_tick(self) -> None:
        """A boundary instant belongs to the tick that just fired."""
        nxt = next_digest_run(
            _settings(), datetime(2026, 12, 18, 19, 30, tzinfo=UTC)
        )
        assert nxt == datetime(2026, 12, 19, 7, 30, tzinfo=UTC)

    def test_single_row_and_single_tick_days(self) -> None:
        nxt = next_digest_run(
            _settings(digest_times=("07:30",)),
            datetime(2026, 12, 18, 8, 0, tzinfo=UTC),
        )
        assert nxt == datetime(2026, 12, 19, 7, 30, tzinfo=UTC)

    def test_duplicate_rows_collapse(self) -> None:
        nxt = next_digest_run(
            _settings(digest_times=("07:30", "07:30")),
            datetime(2026, 12, 18, 1, 0, tzinfo=UTC),
        )
        assert nxt == datetime(2026, 12, 18, 7, 30, tzinfo=UTC)

    def test_empty_digest_times_disable_the_tick_loudly(self) -> None:
        with pytest.raises(ValueError, match="disabled"):
            next_digest_run(
                _settings(digest_times=()), datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
            )

    def test_a_naive_moment_is_refused(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            next_digest_run(_settings(), datetime(2026, 12, 18, 8, 0))

    def test_the_cadence_is_deterministic_and_tz_preserving(self) -> None:
        settings = _settings()
        moment = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
        assert next_digest_run(settings, moment) == next_digest_run(settings, moment)
        assert next_digest_run(settings, moment).tzinfo is moment.tzinfo


# ---------------------------------------------------------------------------
# The digest fold
# ---------------------------------------------------------------------------


class TestDigestFold:
    """build_digest: refused, created, owed — nothing lost, nothing invented."""

    def test_an_empty_stream_builds_an_empty_digest(self) -> None:
        digest = build_digest([], generated_at=NOW)
        assert digest == Digest(
            generated_at=NOW, refused=(), created=(), pending_approvals=(), undecided=()
        )

    def test_unknown_senders_surface_in_refused_with_provenance(self) -> None:
        digest = build_digest(
            [_received("t1"), _decided("t1", DECISION_REFUSED_UNKNOWN_SENDER)],
            generated_at=NOW,
        )
        assert len(digest.refused) == 1
        entry = digest.refused[0]
        assert entry.trigger_id == "t1"
        assert entry.sender == "attacker"
        assert entry.channel == "telegram"
        assert entry.decision == DECISION_REFUSED_UNKNOWN_SENDER
        assert entry.reason == "sender_not_allowlisted"
        assert digest.created == ()
        assert digest.pending_approvals == ()
        assert digest.undecided == ()

    def test_created_tasks_group_with_their_mandate(self) -> None:
        digest = build_digest(
            [
                _received("t2", sender="111"),
                _decided(
                    "t2",
                    DECISION_TASK_CREATED,
                    reason=None,
                    mandate_id="ambient.telegram-digest",
                ),
            ],
            generated_at=NOW,
        )
        assert len(digest.created) == 1
        assert digest.created[0].mandate_id == "ambient.telegram-digest"
        assert digest.refused == ()

    def test_tasks_requiring_approval_group_as_pending(self) -> None:
        """The owed-to-the-operator list, straight from the decision flag."""
        digest = build_digest(
            [
                _received("t3", sender="111"),
                _decided(
                    "t3",
                    DECISION_TASK_CREATED,
                    reason=None,
                    mandate_id="ambient.morning-brief",
                    requires_approval=True,
                ),
                _received("t4", sender="111"),
                _decided(
                    "t4",
                    DECISION_TASK_CREATED,
                    reason=None,
                    mandate_id="ambient.telegram-digest",
                ),
            ],
            generated_at=NOW,
        )
        assert len(digest.created) == 2
        assert [e.trigger_id for e in digest.pending_approvals] == ["t3"]

    def test_a_trigger_without_its_decision_is_undecided_never_refused(self) -> None:
        """A crash between the two journal appends surfaces, not hides."""
        digest = build_digest([_received("t5")], generated_at=NOW)
        assert digest.refused == ()
        assert [e.trigger_id for e in digest.undecided] == ["t5"]
        assert digest.undecided[0].sender == "attacker"

    def test_a_decision_without_its_trigger_is_undecided(self) -> None:
        digest = build_digest(
            [_decided("t6", DECISION_REFUSED_UNKNOWN_SENDER)], generated_at=NOW
        )
        assert digest.refused == ()
        assert [e.trigger_id for e in digest.undecided] == ["t6"]
        assert digest.undecided[0].channel is None

    def test_redelivered_received_rows_dedupe_and_order_is_first_seen(self) -> None:
        digest = build_digest(
            [
                _received("t7"),
                _received("t7"),
                _decided("t7", DECISION_REFUSED_UNKNOWN_SENDER),
                _received("t8", sender="other"),
                _decided("t8", DECISION_REFUSED_UNKNOWN_SENDER),
            ],
            generated_at=NOW,
        )
        assert [e.trigger_id for e in digest.refused] == ["t7", "t8"]
        assert digest.refused[1].sender == "other"

    def test_refused_entries_render_in_first_seen_trigger_order(self) -> None:
        digest = build_digest(
            [
                _received("b-second"),
                _received("a-first"),
                _decided("a-first", DECISION_REFUSED_UNKNOWN_SENDER),
                _decided("b-second", DECISION_REFUSED_UNKNOWN_SENDER),
            ],
            generated_at=NOW,
        )
        assert [e.trigger_id for e in digest.refused] == ["b-second", "a-first"]

    def test_the_digest_is_frozen(self) -> None:
        import dataclasses

        digest = build_digest([], generated_at=NOW)
        with pytest.raises(dataclasses.FrozenInstanceError):
            digest.refused = ()  # type: ignore[misc]
