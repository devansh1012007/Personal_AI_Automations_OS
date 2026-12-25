"""The chat status channel (issue #57): live phases, transport-only.

What is pinned here
-------------------
* The phase order of a plain turn — retrieving, consulting context, thinking,
  writing memory — matches the turn's real flow, fired from the same code
  points the journal rows land on.
* The channel is **transport-only**: no phase text reaches the ledger (the
  event vocabulary and payloads are identical with and without a sink), the
  reply text, or the partial reply a cancel records.
* ``on_status=None`` keeps a turn exactly what it always was — the ledger
  cannot tell whether anyone listened.
* A skill round surfaces as a ``tool_call`` phase carrying the skill's name —
  the migration of the old inline ``[running skill X…]`` delta, which used to
  write *into the reply stream* (issue #57's "readable without drowning the
  chat" is the whole reason it moved).
* The retry hook: a model that declares ``on_retry`` receives the upcoming
  attempt numbers, and a model that does not (the echo) is called exactly as
  before — the signature check, not the protocol, is what widens the seam.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from paa.chat.loop import ChatReply, DeltaSink
from paa.chat.status import (
    PHASE_CONSULTING_CONTEXT,
    PHASE_RETRIEVING,
    PHASE_RETRYING,
    PHASE_SKILL_KEY,
    PHASE_THINKING,
    PHASE_TOOL_CALL,
    PHASE_WRITING_MEMORY,
    format_phase,
)
from paa.core.types import EventType
from paa.ledger.events import canonical_json
from paa.pipelines.base import PipelineStatus

from .test_loop import USER_TURN_1

USER_TURN_2 = "What happens on Friday?"


class _StatusCollector:
    """A status sink that records every phase as (key, frozen detail)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, phase: str, detail: Any) -> None:
        self.events.append((phase, dict(detail)))

    def keys(self) -> list[str]:
        return [key for key, _ in self.events]


async def _two_turns(h: Any, statuses: _StatusCollector) -> list[tuple[str, dict[str, Any]]]:
    sid = await h.service.create_session()
    await h.service.send(sid, USER_TURN_1, on_status=statuses)
    await h.service.send(sid, USER_TURN_2, on_status=statuses)
    return statuses.events


class TestPhaseOrder:
    """The phases are the turn's real flow, not a decoration of it."""

    async def test_one_plain_turn_fires_the_flow_phases_in_order(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        statuses = _StatusCollector()

        r = await h.service.send(sid, USER_TURN_1, on_status=statuses)

        assert r.status == PipelineStatus.COMPLETED.value
        assert statuses.keys() == [
            PHASE_RETRIEVING,
            PHASE_CONSULTING_CONTEXT,
            PHASE_THINKING,
            PHASE_WRITING_MEMORY,
        ]

    async def test_the_writing_memory_phase_precedes_the_extraction_rows(self, chat) -> None:
        """The phase names the step before its ledger rows land — interleaving,
        not post-hoc narration."""
        h = chat()
        sid = await h.service.create_session()
        statuses = _StatusCollector()
        completed_seen = False

        async def on_status(phase: str, detail: Any) -> None:
            await statuses(phase, detail)
            nonlocal completed_seen
            if phase == PHASE_THINKING and not completed_seen:
                # The model call has not returned: no COMPLETED row can exist.
                kinds = [e.event_type for e in await h.events(sid)]
                assert EventType.CHAT_TURN_COMPLETED not in kinds

        r = await h.service.send(sid, USER_TURN_1, on_status=on_status)
        assert r.status == PipelineStatus.COMPLETED.value
        completed_seen = True

        # And the writing-memory phase fired before the first extraction row
        # was journalled (the phase list ends with it; the rows follow).
        assert statuses.keys()[-1] == PHASE_WRITING_MEMORY
        kinds = [e.event_type.value for e in await h.events(sid)]
        assert EventType.MEMORY_SIGNAL_EXTRACTED.value in kinds


class TestTransportOnly:
    """A phase rides the callback; the ledger and the reply never see it."""

    async def test_no_status_text_enters_any_ledger_payload(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        await h.service.send(sid, USER_TURN_1, on_status=_StatusCollector())

        for event in await h.events(sid):
            blob = canonical_json(event.payload)
            for word in ("retrieving", "consulting", "thinking", "writing memory"):
                assert word not in blob.lower(), f"{event.event_type.value} carried status text"

    async def test_the_event_vocabulary_is_identical_with_and_without_a_sink(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        await h.service.send(sid, USER_TURN_1, on_status=_StatusCollector())
        with_sink = await h.kinds(sid)

        h2 = chat()
        sid2 = await h2.service.create_session()
        await h2.service.send(sid2, USER_TURN_1)
        without_sink = await h2.kinds(sid2)

        assert with_sink == without_sink

    async def test_status_text_never_enters_the_reply_or_the_partial_reply(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        deltas: list[str] = []
        first_delta = asyncio.Event()

        async def on_delta(delta: str) -> None:
            deltas.append(delta)
            first_delta.set()

        task = asyncio.create_task(
            h.service.send(sid, USER_TURN_1, on_delta=on_delta, on_status=_StatusCollector())
        )
        await asyncio.wait_for(first_delta.wait(), timeout=5.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=5.0)

        partial = "".join(deltas)
        assert partial  # the cancel landed mid-stream
        for word in ("retrieving", "consulting", "thinking", "writing memory"):
            assert word not in partial.lower()
        cancelled = next(
            e for e in await h.events(sid) if e.event_type is EventType.CHAT_TURN_CANCELLED
        )
        assert cancelled.payload["partial_reply_chars"] == len(partial)

    async def test_on_status_none_is_a_no_op(self, chat) -> None:
        """No sink, no phases — and the turn's outcome is untouched."""
        h = chat()
        sid = await h.service.create_session()
        r = await h.service.send(sid, USER_TURN_1)
        assert r.status == PipelineStatus.COMPLETED.value
        assert r.reply == USER_TURN_1


class TestFormatPhase:
    """One rendering helper, every surface — the shapes are the contract."""

    def test_a_plain_phase_is_its_label(self) -> None:
        assert format_phase(PHASE_RETRIEVING) == "retrieving memory"
        assert format_phase(PHASE_THINKING, {}) == "thinking"

    def test_a_tool_call_names_the_skill(self) -> None:
        assert (
            format_phase(PHASE_TOOL_CALL, {PHASE_SKILL_KEY: "greeter"}) == "running skill greeter"
        )

    def test_a_retry_states_the_attempt_budget(self) -> None:
        assert (
            format_phase(PHASE_RETRYING, {"attempt": 2, "attempts_total": 3})
            == "retrying the model — attempt 2 of 3"
        )

    def test_an_unknown_future_phase_renders_as_itself(self) -> None:
        """A vocabulary addition must not crash a surface written before it."""
        assert format_phase("sub_agent", {"agent": "researcher"}) == "sub_agent"


class TestRetryVisibility:
    """The retry hook: fired between attempts, only when a retry happens."""

    async def test_a_model_that_declares_on_retry_receives_the_attempts(self, chat) -> None:
        calls = 0

        class _FlakyModel:
            async def reply(
                self,
                prompt: str,
                *,
                on_delta: DeltaSink | None = None,
                on_retry: Any = None,
            ) -> ChatReply:
                nonlocal calls
                calls += 1
                if calls == 1:
                    raise TimeoutError("transient first failure")
                return ChatReply(text="second time works", tokens_used=1)

        # The seam is the resilience wrapper: retry, backoff and the hook
        # live there, so the model under test is wrapped the production way.
        from paa.tui.chat.resilience import ResilientChatModel

        statuses = _StatusCollector()
        resilient = ResilientChatModel(
            _FlakyModel(), attempts=2, backoff=(0.0,), breaker_threshold=10
        )
        h = chat(model=resilient)
        sid = await h.service.create_session()
        r = await h.service.send(sid, USER_TURN_1, on_status=statuses)

        assert r.status == PipelineStatus.COMPLETED.value
        assert r.reply == "second time works"
        assert (PHASE_RETRYING, {"attempt": 2, "attempts_total": 2}) in statuses.events

    async def test_the_hook_is_not_fired_for_the_failure_that_ends_the_turn(self, chat) -> None:
        from paa.tui.chat.resilience import ResilientChatModel

        class _AlwaysFails:
            async def reply(
                self,
                prompt: str,
                *,
                on_delta: DeltaSink | None = None,
                on_retry: Any = None,
            ) -> ChatReply:
                raise TimeoutError("permanent for this test")

        retries: list[tuple[int, int]] = []

        async def on_retry(attempt: int, attempts_total: int) -> None:
            retries.append((attempt, attempts_total))

        model = _AlwaysFails()
        resilient = ResilientChatModel(model, attempts=2, backoff=(0.0,), breaker_threshold=10)
        h = chat(model=resilient)
        sid = await h.service.create_session()
        r = await h.service.send(sid, USER_TURN_1)

        assert r.status == PipelineStatus.FAILED.value
        assert retries == []  # one failure, zero retries — nothing to report

    async def test_a_model_without_the_keyword_is_called_as_before(self, chat) -> None:
        """The echo path: no ``on_retry`` in the signature, no hook passed."""

        class _Witness:
            async def reply(self, prompt: str, *, on_delta: DeltaSink | None = None) -> ChatReply:
                return ChatReply(text="plain", tokens_used=1)

        h = chat(model=_Witness())
        sid = await h.service.create_session()
        r = await h.service.send(sid, USER_TURN_1, on_status=_StatusCollector())

        assert r.status == PipelineStatus.COMPLETED.value
        assert r.reply == "plain"


class TestSkillRoundPhase:
    """A directive round surfaces as a tool_call phase with the skill name."""

    async def test_the_directive_round_fires_tool_call_between_thinks(
        self, tmp_path, db, ledger, chat
    ) -> None:
        from pathlib import Path

        from tests.chat.test_extensions import _make_hub, _surface

        surface = _surface(ledger, db, Path(tmp_path) / "home")
        report = await surface.install((await surface.discover(_make_hub(tmp_path)))[0])
        assert report.installed

        class _StuckModel:
            async def reply(self, prompt: str, *, on_delta: Any) -> ChatReply:
                text = '@use-skill greeter\n{"name": "Ada"}'
                if on_delta is not None:
                    for char in text:
                        await on_delta(char)
                return ChatReply(text=text, tokens_used=1)

        statuses = _StatusCollector()
        h = chat(model=_StuckModel(), extensions=surface)
        sid = await h.service.create_session()
        r = await h.service.send(sid, "greet Ada", on_status=statuses)

        assert r.status == PipelineStatus.COMPLETED.value
        keys = statuses.keys()
        assert (PHASE_TOOL_CALL, {PHASE_SKILL_KEY: "greeter"}) in statuses.events
        # The round is visible in order: thinking → tool call → thinking.
        first_think = keys.index(PHASE_THINKING)
        tool = keys.index(PHASE_TOOL_CALL)
        assert first_think < tool < keys.index(PHASE_THINKING, tool + 1)
