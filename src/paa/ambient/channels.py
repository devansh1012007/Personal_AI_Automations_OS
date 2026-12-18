"""Channel adapters — the doors the ambient layer listens at (ADR-0061 §1).

An adapter turns one channel's transport into :class:`TriggerPayload`
values (inbound) and turns notification text into channel sends (outbound),
and nothing else: eligibility is the intake guard's job
(:mod:`paa.ambient.intake`), never an adapter's. Three properties hold for
every adapter here:

1. **Poll-based, no daemons.** Nothing in this module opens a listener or
   spawns a watcher thread. The runtime's caller polls; a channel with
   nothing to say answers an empty list.
2. **Config-gated, fail-off.** An unconfigured adapter does not degrade
   gracefully into half-working — ``poll()`` returns nothing, ``send()``
   refuses with :data:`CHANNEL_UNCONFIGURED`, and no transport object
   exists to call. The never-touches-the-network rule for an unconfigured
   channel is structural, not a guard branch at the call site.
3. **The network sits behind an injectable seam.** The telegram adapter's
   HTTP lives behind :class:`TelegramTransport`, so tests inject fakes and
   the sandbox never makes a live call. The default transport
   (:class:`HttpxTelegramTransport`) is built only for a configured token.

v1 ships three doors: telegram (the operator's inbox, allowlist-gated),
schedule (the operator's own config firing — the one trusted producer) and
a file-watch stub interface whose real watchers are wired at enablement.
The ``git-watch`` channel is in the closed vocabulary; its adapter lands
with the same enablement wiring rather than as a second stub.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import httpx

from paa.ambient.intake import SCHEDULE_SENDER, TriggerPayload
from paa.config import TelegramChannelSettings

__all__ = [
    "CHANNEL_UNCONFIGURED",
    "TRANSPORT_ERROR",
    "ChannelAdapter",
    "FileWatchAdapter",
    "HttpxTelegramTransport",
    "ScheduleAdapter",
    "SendResult",
    "TelegramAdapter",
    "TelegramApiResponse",
    "TelegramTransport",
]

#: The refusal an unconfigured channel answers outbound calls with. A
#: refusal reason, not an exception: the caller records it and moves on.
CHANNEL_UNCONFIGURED: Final = "channel_unconfigured"

#: The refusal when a configured channel's transport fails. Distinct from
#: unconfigured so the digest can tell "nobody wired this" from "the wire
#: broke".
TRANSPORT_ERROR: Final = "transport_error"


# ---------------------------------------------------------------------------
# The adapter surface
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SendResult:
    """The outcome of one outbound notification.

    ``reason`` is ``None`` exactly when ``delivered``; otherwise it is the
    bounded refusal vocabulary above. Outbound restraint (ADR-0061 §5) is
    enforced upstream — per-action approval bound to the action hash — so
    the adapter's only refusals are wiring ones, and they are named.
    """

    delivered: bool
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.delivered and self.reason is not None:
            raise ValueError(
                "a delivered send carries no refusal reason: a refusal is a "
                "boundary, not decoration"
            )
        if not self.delivered and not self.reason:
            raise ValueError(
                "an undelivered send names its refusal: silence here would "
                "read as success to the digest"
            )


class ChannelAdapter(Protocol):
    """The one surface the ambient loop knows channels by.

    Inbound is ``poll()`` — a bounded list of typed triggers, never raw
    text; outbound is ``send()`` — notification text, answered by a
    :class:`SendResult`. Every adapter is constructible from config alone,
    so an unconfigured deployment builds adapters that can do nothing.
    """

    @property
    def channel(self) -> str: ...

    def poll(self) -> list[TriggerPayload]: ...

    def send(self, message: str) -> SendResult: ...


# ---------------------------------------------------------------------------
# Telegram — the operator's inbox, allowlist-gated
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TelegramApiResponse:
    """The transport-level answer the adapter reasons about.

    ``result`` is the Bot API's ``result`` field as parsed JSON (a list for
    ``getUpdates``, an object for ``sendMessage``) — the adapter treats it
    as untyped data and validates every field it reads, because a channel
    response is untrusted input too.
    """

    status_code: int
    ok: bool
    result: Any


class TelegramTransport(Protocol):
    """The HTTP seam. One method, Bot API shaped; tests inject fakes."""

    def call(self, method: str, payload: Mapping[str, Any]) -> TelegramApiResponse: ...


class HttpxTelegramTransport:
    """The default transport: plain ``httpx`` calls to the Bot API.

    Built only when a token is configured, and only *called* when the
    runtime polls or sends — importing and constructing this module never
    touches the network. One short-lived client per call: v1 is a
    single-user poller, and correctness outranks connection reuse.
    """

    def __init__(
        self,
        *,
        bot_token: str,
        base_url: str = "https://api.telegram.org",
        timeout_seconds: float = 10.0,
    ) -> None:
        if not bot_token:
            raise ValueError(
                "an httpx transport is built only for a configured token: "
                "an unconfigured adapter must have no transport to call"
            )
        self._url = f"{base_url.rstrip('/')}/bot{bot_token}/"
        self._timeout = timeout_seconds

    def call(self, method: str, payload: Mapping[str, Any]) -> TelegramApiResponse:
        """POST one Bot API method. Never raises on HTTP-level failures."""
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(f"{self._url}{method}", json=dict(payload))
        except httpx.HTTPError:
            return TelegramApiResponse(status_code=0, ok=False, result=None)
        try:
            body: Any = response.json()
        except ValueError:
            body = None
        ok = response.is_success and isinstance(body, dict) and bool(body.get("ok"))
        result = body.get("result") if isinstance(body, dict) else None
        return TelegramApiResponse(status_code=response.status_code, ok=ok, result=result)


class TelegramAdapter:
    """The telegram door. Config-gated twice: token for inbound, token plus
    operator chat id for outbound.

    ``sender_known`` is always True on this channel's payloads: the Bot API
    authenticates the chat id, so the sender's identity is a transport
    fact. Whether that identity is *admitted* is the intake guard's
    allowlist check on ``TelegramChannelSettings.allowed_sender_ids`` —
    the adapter reports who spoke, never vouches for them.
    """

    def __init__(
        self,
        settings: TelegramChannelSettings,
        *,
        transport: TelegramTransport | None = None,
    ) -> None:
        self._settings = settings
        # An unconfigured adapter holds no transport object at all — the
        # never-touches-the-network rule is structural. An injected
        # transport is honoured only for a configured channel, so a test
        # cannot accidentally wire a live-looking fake into an adapter the
        # operator never configured.
        self._transport: TelegramTransport | None = (
            transport if settings.bot_token else None
        )
        self._offset = 0
        """The Bot API's long-poll offset: one past the highest update id
        already produced, so a redelivered update never becomes a second
        trigger."""

    @property
    def channel(self) -> str:
        return "telegram"

    @property
    def configured(self) -> bool:
        """Whether the channel has an inbound token. Exposed so wiring and
        tests can assert the offline posture without reaching into privates."""
        return bool(self._settings.bot_token)

    def poll(self) -> list[TriggerPayload]:
        """Fetch updates and yield text-message triggers, offsets advanced.

        Transport failures answer ``[]`` — a broken wire must not crash the
        intake loop; the next poll retries and the Bot API's own offset
        bookkeeping keeps delivery at-least-once. Non-text messages
        (photos, stickers, edits) are skipped: v1's intake is textual.
        """
        if self._transport is None:
            return []
        try:
            response = self._transport.call(
                "getUpdates", {"offset": self._offset, "timeout": 0}
            )
        except Exception:
            return []
        if not response.ok or not isinstance(response.result, list):
            return []
        payloads: list[TriggerPayload] = []
        highest = self._offset - 1
        for update in response.result:
            if not isinstance(update, dict):
                continue
            update_id = update.get("update_id")
            if isinstance(update_id, bool) or not isinstance(update_id, int):
                continue
            highest = max(highest, update_id)
            message = update.get("message")
            if not isinstance(message, dict):
                continue
            text = message.get("text")
            if not isinstance(text, str) or not text:
                continue
            chat = message.get("chat")
            chat_id = chat.get("id") if isinstance(chat, dict) else None
            if isinstance(chat_id, bool) or not isinstance(chat_id, (int, str)):
                continue
            date = message.get("date")
            received_at = (
                datetime.fromtimestamp(date, tz=UTC)
                if isinstance(date, (int, float)) and not isinstance(date, bool)
                else datetime.now(UTC)
            )
            payloads.append(
                TriggerPayload.from_bytes(
                    trigger_id=f"telegram-{update_id}",
                    channel="telegram",
                    sender=str(chat_id),
                    # The API authenticated this chat id. Admission is the
                    # intake guard's allowlist decision, not ours.
                    sender_known=True,
                    raw=text.encode("utf-8"),
                    received_at=received_at,
                )
            )
        if highest >= self._offset:
            self._offset = highest + 1
        return payloads

    def send(self, message: str) -> SendResult:
        """Send one notification to the operator chat, or refuse by name.

        Unconfigured — no token, or no operator chat id — refuses with
        :data:`CHANNEL_UNCONFIGURED` before any transport object is
        consulted. A transport failure refuses with
        :data:`TRANSPORT_ERROR`; it never raises out of the adapter.
        """
        if self._transport is None or not self._settings.operator_chat_id:
            return SendResult(delivered=False, reason=CHANNEL_UNCONFIGURED)
        try:
            response = self._transport.call(
                "sendMessage",
                {"chat_id": self._settings.operator_chat_id, "text": message},
            )
        except Exception:
            return SendResult(delivered=False, reason=TRANSPORT_ERROR)
        if not response.ok:
            return SendResult(delivered=False, reason=TRANSPORT_ERROR)
        return SendResult(delivered=True, reason=None)


# ---------------------------------------------------------------------------
# Schedule — the operator's own config firing
# ---------------------------------------------------------------------------


class ScheduleAdapter:
    """The schedule door: one trigger per explicit tick, no daemon.

    The runtime's scheduler calls :meth:`tick` when a config-row cadence
    fires and the ambient loop drains the queue through ``poll()`` — the
    adapter keeps no thread and no timer of its own. The schedule tick is
    the one trusted producer in v1 (it *is* the operator's config firing),
    so its sender is the fixed :data:`SCHEDULE_SENDER` identity and its
    payloads arrive ``sender_known=True``; the intake allowlist admits it
    by that exact name.

    Ticks are numbered deterministically from process start
    (``schedule-1``, ``schedule-2``, ...), which makes the ADR-0008
    discriminator ``trigger:schedule-1:...`` stable for the lifetime of a
    run without a clock read on the id path. The clock is injectable for
    the same reason the intake stamp is: determinism in tests.
    """

    def __init__(
        self,
        *,
        label: str = "tick",
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._label = label
        self._clock = clock if clock is not None else (lambda: datetime.now(UTC))
        self._pending: list[TriggerPayload] = []
        self._ticks = 0

    @property
    def channel(self) -> str:
        return "schedule"

    def tick(self, *, trigger_id: str | None = None) -> TriggerPayload:
        """Fire one schedule tick into the pending queue and return it."""
        self._ticks += 1
        payload = TriggerPayload.from_bytes(
            trigger_id=trigger_id or f"schedule-{self._ticks}",
            channel="schedule",
            sender=SCHEDULE_SENDER,
            sender_known=True,
            raw=self._label.encode("utf-8"),
            received_at=self._clock(),
        )
        self._pending.append(payload)
        return payload

    def poll(self) -> list[TriggerPayload]:
        """Drain the ticks fired since the last poll, oldest first."""
        drained = self._pending
        self._pending = []
        return drained

    def send(self, message: str) -> SendResult:
        """The schedule channel is inbound-only in v1; it refuses by name."""
        del message
        return SendResult(delivered=False, reason=CHANNEL_UNCONFIGURED)


# ---------------------------------------------------------------------------
# File watch — the stub interface v1 wires real watchers into
# ---------------------------------------------------------------------------


class FileWatchAdapter:
    """The file-watch door's stub interface.

    Poll-based by contract and empty by construction in v1: there is no
    watcher daemon here and none is pretended. The real watchers (a
    directory tree, wired to the operator's explicit config rows at
    enablement) will satisfy this same interface and produce triggers the
    intake guard already refuses — v1 ships the shape so the enablement
    wiring is an adapter, not a second intake path. Until then ``poll()``
    answers nothing and ``send()`` refuses, exactly like any other
    unconfigured channel.
    """

    def __init__(self, *, watched: tuple[str, ...] = ()) -> None:
        self._watched = watched
        """Paths the enablement wiring will watch. Recorded, never opened:
        v1 touches none of them."""

    @property
    def channel(self) -> str:
        return "file-watch"

    @property
    def watched(self) -> tuple[str, ...]:
        return self._watched

    def poll(self) -> list[TriggerPayload]:
        return []

    def send(self, message: str) -> SendResult:
        del message
        return SendResult(delivered=False, reason=CHANNEL_UNCONFIGURED)
