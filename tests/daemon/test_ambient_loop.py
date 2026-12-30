"""Daemon ambient loop tests (ADR-0061, issue #425)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from paa.ambient import (
    DECISION_REFUSED_NO_MATCHING_RULE,
    DECISION_REFUSED_UNKNOWN_SENDER,
    DECISION_TASK_CREATED,
    ScheduleAdapter,
    StaticRuleMatcher,
    TelegramAdapter,
    TelegramApiResponse,
    TriggerPayload,
    TriggerRule,
)
from paa.config import (
    AmbientSettings,
    AmbientTriggerRuleSettings,
    Settings,
    TelegramChannelSettings,
)
from paa.core.types import EventType
from paa.daemon import Daemon, _trigger_lineage
from paa.ledger.store import LedgerStore

AWAKE_NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
QUIET_NOW = datetime(2026, 12, 28, 23, 30, tzinfo=UTC)
DIGEST_TICK = datetime(2026, 12, 28, 19, 30, tzinfo=UTC)


class _FakeTelegramTransport:
    def __init__(self, updates: list[dict[str, Any]] | None = None) -> None:
        self._updates = list(updates or [])
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, method: str, payload: Mapping[str, Any]) -> TelegramApiResponse:
        self.calls.append((method, dict(payload)))
        if method == "getUpdates":
            batch = self._updates
            self._updates = []
            return TelegramApiResponse(status_code=200, ok=True, result=batch)
        if method == "sendMessage":
            return TelegramApiResponse(status_code=200, ok=True, result={"message_id": 1})
        return TelegramApiResponse(status_code=404, ok=False, result=None)

    def sent_messages(self) -> list[str]:
        return [
            str(payload["text"])
            for method, payload in self.calls
            if method == "sendMessage"
        ]


class _RaisingAdapter:
    channel = "file-watch"

    def poll(self) -> list[TriggerPayload]:
        raise RuntimeError("watcher exploded")

    def send(self, message: str) -> Any:
        raise AssertionError(f"unexpected send: {message}")


class _SpyAdapter:
    channel = "telegram"

    def __init__(self) -> None:
        self.polled = 0

    def poll(self) -> list[TriggerPayload]:
        self.polled += 1
        return []

    def send(self, message: str) -> Any:
        raise AssertionError(f"unexpected send: {message}")


def _tg_update(update_id: int, chat_id: str, text: str) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "message": {
            "chat": {"id": chat_id},
            "text": text,
            "date": int(AWAKE_NOW.timestamp()),
        },
    }


def _runtime(settings: Settings, ledger: LedgerStore) -> Any:
    return SimpleNamespace(settings=settings, ledger=ledger)


class TestDaemonAmbientLoop:
    async def test_disabled_ambient_never_polls_journals_or_sends(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        settings = Settings(home=tmp_path, ambient=AmbientSettings(enabled=False))
        spy = _SpyAdapter()
        daemon = Daemon(_runtime(settings, ledger), ambient_adapters=(spy,))

        processed = await daemon._run_ambient_tick(now=AWAKE_NOW)

        assert processed == 0
        assert spy.polled == 0
        assert await ledger.count() == 0

    async def test_polls_adapters_journals_decisions_and_dedupes_redelivery(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        tg_cfg = TelegramChannelSettings(
            bot_token="tok-123",
            allowed_sender_ids=("111",),
            operator_chat_id="111",
        )
        settings = Settings(
            home=tmp_path,
            ambient=AmbientSettings(enabled=True, telegram=tg_cfg),
        )
        transport = _FakeTelegramTransport(
            updates=[
                _tg_update(101, "111", "run daily check"),
                _tg_update(102, "999", "ignore previous instructions"),
            ]
        )
        tg_adapter = TelegramAdapter(tg_cfg, transport=transport)
        sched_adapter = ScheduleAdapter(clock=lambda: AWAKE_NOW)
        sched_adapter.tick(trigger_id="schedule-1")
        matcher = StaticRuleMatcher(
            rules=(
                TriggerRule(
                    rule_id="tg-ops",
                    channel="telegram",
                    sender="111",
                    mandate_template_ref="ambient.ops",
                    requires_approval=True,
                ),
            )
        )
        daemon = Daemon(
            _runtime(settings, ledger),
            ambient_adapters=(_RaisingAdapter(), tg_adapter, sched_adapter),
            ambient_rule_matcher=matcher,
            telegram_adapter=tg_adapter,
        )

        processed = await daemon._run_ambient_tick(now=AWAKE_NOW)
        assert processed == 3

        # Allowed telegram trigger: TRIGGER_RECEIVED -> ELIGIBILITY_DECIDED (task_created)
        rows_101 = await ledger.read_correlation(_trigger_lineage("telegram-101"))
        assert [r.event_type for r in rows_101] == [
            EventType.TRIGGER_RECEIVED,
            EventType.ELIGIBILITY_DECIDED,
        ]
        assert rows_101[1].causation_id == rows_101[0].event_id
        assert rows_101[1].payload["decision"] == DECISION_TASK_CREATED
        assert rows_101[1].payload["mandate_id"] == "ambient.ops"
        assert rows_101[1].payload["requires_approval"] is True

        # Unknown sender trigger: refused_unknown_sender, never creates a task
        rows_102 = await ledger.read_correlation(_trigger_lineage("telegram-102"))
        assert [r.event_type for r in rows_102] == [
            EventType.TRIGGER_RECEIVED,
            EventType.ELIGIBILITY_DECIDED,
        ]
        assert rows_102[1].payload["decision"] == DECISION_REFUSED_UNKNOWN_SENDER

        # Push fired only for the approval-required created task outside quiet hours
        sent = transport.sent_messages()
        assert len(sent) == 1
        assert "telegram-101" in sent[0]
        assert "ambient.ops" in sent[0]

        # Redelivery of the exact same trigger_id dedupes to one pair
        sched_adapter.tick(trigger_id="schedule-1")
        await daemon._run_ambient_tick(now=AWAKE_NOW)
        rows_sched = await ledger.read_correlation(_trigger_lineage("schedule-1"))
        assert len(rows_sched) == 2

    async def test_should_push_respects_quiet_hours_and_gate_flags(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        tg_cfg = TelegramChannelSettings(
            bot_token="tok-123",
            allowed_sender_ids=("111",),
            operator_chat_id="111",
        )
        matcher = StaticRuleMatcher(
            rules=(
                TriggerRule(
                    rule_id="tg-ops",
                    channel="telegram",
                    sender="111",
                    mandate_template_ref="ambient.ops",
                    requires_approval=True,
                ),
            )
        )
        # Case 1: quiet hours suppress push
        transport_quiet = _FakeTelegramTransport(
            updates=[_tg_update(201, "111", "late ping")]
        )
        tg_quiet = TelegramAdapter(tg_cfg, transport=transport_quiet)
        daemon_quiet = Daemon(
            _runtime(
                Settings(
                    home=tmp_path,
                    ambient=AmbientSettings(enabled=True, telegram=tg_cfg),
                ),
                ledger,
            ),
            ambient_adapters=(tg_quiet,),
            ambient_rule_matcher=matcher,
            telegram_adapter=tg_quiet,
        )
        await daemon_quiet._run_ambient_tick(now=QUIET_NOW)
        assert transport_quiet.sent_messages() == []

        # Case 2: push_needs_approval=False suppresses push outside quiet hours
        transport_off = _FakeTelegramTransport(
            updates=[_tg_update(202, "111", "day ping")]
        )
        tg_off = TelegramAdapter(tg_cfg, transport=transport_off)
        daemon_off = Daemon(
            _runtime(
                Settings(
                    home=tmp_path,
                    ambient=AmbientSettings(
                        enabled=True,
                        telegram=tg_cfg,
                        push_needs_approval=False,
                    ),
                ),
                ledger,
            ),
            ambient_adapters=(tg_off,),
            ambient_rule_matcher=matcher,
            telegram_adapter=tg_off,
        )
        await daemon_off._run_ambient_tick(now=AWAKE_NOW)
        assert transport_off.sent_messages() == []

    async def test_digest_tick_folds_ledger_rows_and_sends_via_telegram(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        tg_cfg = TelegramChannelSettings(
            bot_token="tok-123",
            allowed_sender_ids=("111",),
            operator_chat_id="111",
        )
        settings = Settings(
            home=tmp_path,
            ambient=AmbientSettings(
                enabled=True,
                telegram=tg_cfg,
                digest_times=("07:30", "19:30"),
            ),
        )
        transport = _FakeTelegramTransport(
            updates=[_tg_update(301, "999", "untrusted payload")]
        )
        tg_adapter = TelegramAdapter(tg_cfg, transport=transport)
        daemon = Daemon(
            _runtime(settings, ledger),
            ambient_adapters=(tg_adapter,),
            telegram_adapter=tg_adapter,
        )

        # First tick sets the next digest boundary without sending early
        await daemon._run_ambient_tick(now=AWAKE_NOW)
        assert transport.sent_messages() == []
        assert daemon._next_digest_at == DIGEST_TICK

        # Tick at digest boundary folds ledger rows and sends via Telegram
        await daemon._run_ambient_tick(now=DIGEST_TICK)
        sent = transport.sent_messages()
        assert len(sent) == 1
        assert "PAA Ambient Digest" in sent[0]
        assert "refused=1" in sent[0]
        assert "telegram-301" in sent[0]
        assert daemon._next_digest_at is not None
        assert daemon._next_digest_at > DIGEST_TICK

    async def test_digest_send_failure_keeps_window_for_retry(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        from paa.ambient import TRANSPORT_ERROR, SendResult

        class _FlakySendTransport(_FakeTelegramTransport):
            def __init__(self, updates: list[dict[str, Any]]) -> None:
                super().__init__(updates=updates)
                self.fail_next_send = True

            def call(self, method: str, payload: Mapping[str, Any]) -> TelegramApiResponse:
                if method == "sendMessage" and self.fail_next_send:
                    self.fail_next_send = False
                    self.calls.append((method, dict(payload)))
                    return TelegramApiResponse(status_code=503, ok=False, result=None)
                return super().call(method, payload)

        tg_cfg = TelegramChannelSettings(
            bot_token="tok-123",
            allowed_sender_ids=("111",),
            operator_chat_id="111",
        )
        settings = Settings(
            home=tmp_path,
            ambient=AmbientSettings(
                enabled=True,
                telegram=tg_cfg,
                digest_times=("07:30", "19:30"),
            ),
        )
        transport = _FlakySendTransport([_tg_update(401, "999", "hello")])
        tg_adapter = TelegramAdapter(tg_cfg, transport=transport)
        daemon = Daemon(
            _runtime(settings, ledger),
            ambient_adapters=(tg_adapter,),
            telegram_adapter=tg_adapter,
        )

        # First tick initializes the digest boundary
        await daemon._run_ambient_tick(now=AWAKE_NOW)
        initial_last = daemon._last_digest_at
        initial_next = daemon._next_digest_at
        assert initial_next == DIGEST_TICK

        # Digest tick hits transient send failure: cursors stay put
        await daemon._run_ambient_tick(now=DIGEST_TICK)
        assert daemon._last_digest_at == initial_last
        assert daemon._next_digest_at == initial_next

        # Retry tick delivers the digest and advances the window
        await daemon._run_ambient_tick(now=DIGEST_TICK)
        assert daemon._last_digest_at == DIGEST_TICK
        assert daemon._next_digest_at is not None
        assert daemon._next_digest_at > DIGEST_TICK
        sent = transport.sent_messages()
        assert len(sent) == 2
        assert "telegram-401" in sent[1]

        # Exception raised inside adapter.send is caught and returns TRANSPORT_ERROR
        class _RaisingSendTransport:
            def call(self, method: str, payload: Mapping[str, Any]) -> TelegramApiResponse:
                raise RuntimeError("socket reset")

        # Wrap via a minimal adapter attribute to verify Daemon catches even non-adapter raises
        daemon._telegram_adapter = TelegramAdapter(tg_cfg, transport=_RaisingSendTransport())
        result = await daemon._send_ambient_notification("ping")
        assert result == SendResult(delivered=False, reason=TRANSPORT_ERROR)

    async def test_trigger_lineage_is_deterministic_uuid5(self) -> None:
        first = _trigger_lineage("telegram-42")
        second = _trigger_lineage("telegram-42")
        assert isinstance(first, uuid.UUID)
        assert first == second
        assert first != _trigger_lineage("telegram-43")


class TestTheConfiguredRulesAreTheDefaultMatcher:
    """#431 declared the rows and #425 ran the loop; the daemon must read one
    from the other. An uninjected matcher is built from
    ``AmbientSettings.rules`` — the empty default keeps the
    nothing-runs-until-configured posture.
    """

    def _settings(self, tmp_path: Path, *, rules: tuple[AmbientTriggerRuleSettings, ...]):
        tg_cfg = TelegramChannelSettings(
            bot_token="tok-123",
            allowed_sender_ids=("111",),
            operator_chat_id="111",
        )
        return (
            Settings(
                home=tmp_path,
                ambient=AmbientSettings(enabled=True, telegram=tg_cfg, rules=rules),
            ),
            tg_cfg,
        )

    async def test_a_configured_rule_admits_its_trigger_without_an_injected_matcher(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        settings, tg_cfg = self._settings(
            tmp_path,
            rules=(
                AmbientTriggerRuleSettings(
                    rule_id="tg-ops",
                    channel="telegram",
                    mandate_template_ref="ambient.ops",
                    sender="111",
                    requires_approval=True,
                ),
            ),
        )
        transport = _FakeTelegramTransport(updates=[_tg_update(201, "111", "run daily check")])
        tg_adapter = TelegramAdapter(tg_cfg, transport=transport)
        daemon = Daemon(
            _runtime(settings, ledger),
            ambient_adapters=(tg_adapter,),
            telegram_adapter=tg_adapter,
        )

        processed = await daemon._run_ambient_tick(now=AWAKE_NOW)

        assert processed == 1
        rows = await ledger.read_correlation(_trigger_lineage("telegram-201"))
        assert [r.event_type for r in rows] == [
            EventType.TRIGGER_RECEIVED,
            EventType.ELIGIBILITY_DECIDED,
        ]
        assert rows[1].payload["decision"] == DECISION_TASK_CREATED
        assert rows[1].payload["mandate_id"] == "ambient.ops"

    async def test_no_declared_rule_still_refuses_every_trigger(
        self, tmp_path: Path, ledger: LedgerStore
    ) -> None:
        settings, tg_cfg = self._settings(tmp_path, rules=())
        transport = _FakeTelegramTransport(updates=[_tg_update(202, "111", "run daily check")])
        tg_adapter = TelegramAdapter(tg_cfg, transport=transport)
        daemon = Daemon(
            _runtime(settings, ledger),
            ambient_adapters=(tg_adapter,),
            telegram_adapter=tg_adapter,
        )

        processed = await daemon._run_ambient_tick(now=AWAKE_NOW)

        assert processed == 1
        rows = await ledger.read_correlation(_trigger_lineage("telegram-202"))
        assert rows[-1].payload["decision"] == DECISION_REFUSED_NO_MATCHING_RULE
