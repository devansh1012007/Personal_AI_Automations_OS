"""Session naming (#62, ADR-0064): the modes, the doors, the override rule.

What is pinned here
-------------------
* The bound: one name is single-line, whitespace-collapsed, cut at
  :data:`SESSION_NAME_MAX_CHARS`; whitespace is not a name.
* The naming policy module's pure functions are deterministic — same input,
  same title prompt, same fallback — and its model call degrades to ``None``
  on a raising seam or an unusable reply.
* The service doors: ``create_session(name=...)`` names from birth,
  ``rename_session`` renames any existing session (and refuses empty names
  and unknown sessions), and the fold reads the *newest* NAMED row.
* The modes: ``manual`` (the default) never names on its own; ``auto`` names
  an unnamed session after its first completed turn — the model's title when
  a real provider backs the seam, the deterministic first-message fallback
  under echo, never a crash — and the setting switch
  (:attr:`ChatSettings.session_naming`) is honoured by the same service
  without a rebuild.
* The override rule: an operator-set name (at creation or by rename) wins
  until changed — auto naming never runs on a lineage that already carries
  a name, whatever its source.
"""

from __future__ import annotations

import uuid

import pytest

from paa.chat.loop import ChatReply, DeltaSink
from paa.chat.naming import (
    FALLBACK_NAME_CHARS,
    NAME_PROMPT_CONVERSATION_CHARS,
    SESSION_NAME_MAX_CHARS,
    fallback_session_name,
    model_session_name,
    render_name_prompt,
)
from paa.chat.service import ChatService
from paa.chat.session import (
    NAME_SOURCE_MODEL,
    NAME_SOURCE_USER,
    SessionNotFoundError,
    bound_session_name,
    fold_session,
)
from paa.chat.session import SESSION_NAME_MAX_CHARS as BOUND
from paa.config import ChatSettings
from paa.core.errors import PaaError
from paa.core.types import EventType

FIRST_MESSAGE = "Apollo is blocked until Friday, let's plan the retry."

#: A fake model name that is not ``echo`` — the auto path consults the model
#: seam only for a real provider; ``echo`` is the deterministic no-model
#: case the naming module documents.
_TITLE_MODEL = "title-model"


class _TitleModel:
    """A chat seam that answers any prompt with one fixed title.

    For the turn itself the reply is the message the prompt carries (echo-
    shaped enough for the loop to complete); for the naming prompt it is
    the title the test wants the service to adopt. ``calls`` counts the
    naming prompts it saw, so a test can prove auto naming ran once, not
    once per turn.
    """

    def __init__(self, title: str = "Apollo retry planning") -> None:
        self.title = title
        self.calls = 0

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        if prompt.startswith("Summarize this conversation"):
            self.calls += 1
            return ChatReply(text=self.title, tokens_used=9)
        # A turn: echo the [message] section's first line back, deterministically.
        message = next(
            (
                line
                for line in prompt.splitlines()
                if line and not line.startswith("[") and not line.startswith("user:")
            ),
            "ok",
        )
        return ChatReply(text=message, tokens_used=5)


class _ExplodingModel:
    """A seam that raises for every prompt — naming must degrade, not crash."""

    async def reply(self, prompt: str, *, on_delta: DeltaSink | None) -> ChatReply:
        raise RuntimeError("no provider behind this seam")


# -- the bound ------------------------------------------------------------------


class TestBound:
    def test_whitespace_collapses_and_surrounding_space_drops(self) -> None:
        assert bound_session_name("  apollo\t planning \n") == "apollo planning"

    def test_the_bound_is_eighty_characters(self) -> None:
        assert SESSION_NAME_MAX_CHARS == 80
        assert bound_session_name("x" * 200) == "x" * 80

    def test_whitespace_alone_bounds_to_nothing(self) -> None:
        assert bound_session_name("   \t\n  ") == ""

    def test_the_fallback_bound_matches_the_payload_bound(self) -> None:
        assert FALLBACK_NAME_CHARS == BOUND


# -- the naming policy module -----------------------------------------------------


class TestNamingPolicy:
    def test_the_name_prompt_is_pure_and_deterministic(self) -> None:
        assert render_name_prompt(FIRST_MESSAGE) == render_name_prompt(FIRST_MESSAGE)
        assert FIRST_MESSAGE[:NAME_PROMPT_CONVERSATION_CHARS] in render_name_prompt(
            FIRST_MESSAGE
        )

    def test_the_prompt_bounds_the_conversation_it_carries(self) -> None:
        prompt = render_name_prompt("w" * 5_000)
        assert len(prompt) < 600

    def test_the_fallback_is_the_first_message_bounded(self) -> None:
        assert fallback_session_name(FIRST_MESSAGE) == FIRST_MESSAGE[:BOUND]
        assert fallback_session_name("  spaced   out ") == "spaced out"

    async def test_a_model_title_is_parsed_bounded_and_unquoted(self) -> None:
        got = await model_session_name(_TitleModel(title='"Apollo retry planning"'),
                                        FIRST_MESSAGE)
        assert got == "Apollo retry planning"

    async def test_a_leading_blank_line_does_not_hide_the_title(self) -> None:
        class _Chatty(_TitleModel):
            async def reply(self, prompt: str, *, on_delta: DeltaSink) -> ChatReply:
                if prompt.startswith("Summarize this conversation"):
                    return ChatReply(
                        text="\n\nApollo retry planning\n(certainly!)", tokens_used=9
                    )
                return ChatReply(text="ok", tokens_used=1)

        assert await model_session_name(_Chatty(), FIRST_MESSAGE) == "Apollo retry planning"

    async def test_an_empty_reply_is_not_a_title(self) -> None:
        class _Silent(_TitleModel):
            async def reply(self, prompt: str, *, on_delta: DeltaSink) -> ChatReply:
                if prompt.startswith("Summarize this conversation"):
                    return ChatReply(text="   \n\t", tokens_used=1)
                return ChatReply(text="ok", tokens_used=1)

        assert await model_session_name(_Silent(), FIRST_MESSAGE) is None

    async def test_a_raising_seam_degrades_to_none(self) -> None:
        assert await model_session_name(_ExplodingModel(), FIRST_MESSAGE) is None


# -- the service doors ------------------------------------------------------------


class TestServiceDoors:
    async def test_a_named_creation_writes_the_first_named_row(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session(name="apollo planning")
        record = await h.service.resume_session(sid)
        assert record.name == "apollo planning"
        assert record.name_source == NAME_SOURCE_USER

    async def test_a_creation_name_is_bounded_once_not_twice(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session(name="  apollo\tplanning  ")
        record = await h.service.resume_session(sid)
        assert record.name == "apollo planning"

    async def test_rename_lands_one_row_and_renames_the_record(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session(name="alpha")
        record = await h.service.rename_session(sid, "beta")
        assert record.name == "beta"
        assert record.name_source == NAME_SOURCE_USER
        kinds = await h.kinds(sid)
        assert kinds.count(EventType.CHAT_SESSION_NAMED.value) == 2

    async def test_an_empty_name_is_a_refusal_not_a_nameless_row(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        with pytest.raises(PaaError, match="session name must not be empty"):
            await h.service.rename_session(sid, "   \t ")
        assert await h.kinds(sid) == [EventType.CHAT_SESSION_STARTED.value]

    async def test_an_unknown_session_is_not_renamed(self, chat) -> None:
        h = chat()
        with pytest.raises(SessionNotFoundError):
            await h.service.rename_session(uuid.uuid4(), "ghost")

    async def test_rename_survives_an_ended_session(self, chat) -> None:
        """The record is a view: an archived session can still be named."""
        h = chat()
        sid = await h.service.create_session()
        await h.service.end_session(sid, stopped_reason="user")
        record = await h.service.rename_session(sid, "after the fact")
        assert record.status == "ended"
        assert record.name == "after the fact"

    async def test_the_fold_reads_the_newest_named_row(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session(name="alpha")
        await h.service.rename_session(sid, "beta", source=NAME_SOURCE_MODEL)
        await h.service.rename_session(sid, "gamma")
        record = await h.service.resume_session(sid)
        assert record.name == "gamma"
        assert record.name_source == NAME_SOURCE_USER

    async def test_a_malformed_named_row_reads_as_no_name(self, ledger, chat) -> None:
        """Recovery folds histories written by older code: a NAMED row whose
        name is not a string must not cost the well-formed rows beside it."""
        h = chat()
        sid = await h.service.create_session(name="alpha")
        from paa.ledger.events import LedgerEvent

        await h.ledger.append(
            LedgerEvent.create(
                sid,
                EventType.CHAT_SESSION_NAMED,
                payload={"v": 1, "session_id": str(sid), "name": 42, "source": "user"},
            )
        )
        record = fold_session(await h.events(sid))
        assert record is not None
        assert record.name == "alpha"


# -- the modes -------------------------------------------------------------------


class TestNamingModes:
    async def test_manual_mode_never_names_on_its_own(self, chat) -> None:
        h = chat()
        sid = await h.service.create_session()
        r = await h.service.send(sid, FIRST_MESSAGE)
        assert r.session_name is None
        record = await h.service.resume_session(sid)
        assert record.name is None

    async def test_auto_mode_names_after_the_first_completed_turn(self, chat) -> None:
        """The default wiring (echo) takes the deterministic fallback."""
        h = chat(settings=ChatSettings(session_naming="auto"))
        sid = await h.service.create_session()
        r = await h.service.send(sid, FIRST_MESSAGE)
        assert r.session_name == FIRST_MESSAGE[:BOUND]
        record = await h.service.resume_session(sid)
        assert record.name == FIRST_MESSAGE[:BOUND]
        assert record.name_source == NAME_SOURCE_MODEL

    async def test_auto_mode_names_once_not_per_turn(self, chat) -> None:
        h = chat(settings=ChatSettings(session_naming="auto"))
        sid = await h.service.create_session()
        first = await h.service.send(sid, FIRST_MESSAGE)
        second = await h.service.send(sid, "and what about Saturday?")
        assert first.session_name is not None
        assert second.session_name is None
        named = [
            e for e in await h.events(sid)
            if e.event_type is EventType.CHAT_SESSION_NAMED
        ]
        assert len(named) == 1

    async def test_auto_mode_uses_the_model_when_one_is_configured(self, chat) -> None:
        title_model = _TitleModel()
        h = chat(
            settings=ChatSettings(model=_TITLE_MODEL, session_naming="auto"),
            model=title_model,
        )
        sid = await h.service.create_session()
        r = await h.service.send(sid, FIRST_MESSAGE)
        assert title_model.calls == 1  # the naming call, once
        assert r.session_name == "Apollo retry planning"
        record = await h.service.resume_session(sid)
        assert record.name == "Apollo retry planning"
        assert record.name_source == NAME_SOURCE_MODEL

    async def test_a_user_name_set_at_creation_blocks_auto_naming(self, chat) -> None:
        h = chat(settings=ChatSettings(session_naming="auto"))
        sid = await h.service.create_session(name="operator's word")
        r = await h.service.send(sid, FIRST_MESSAGE)
        assert r.session_name is None
        record = await h.service.resume_session(sid)
        assert record.name == "operator's word"
        assert record.name_source == NAME_SOURCE_USER

    async def test_a_user_rename_blocks_later_auto_naming(self, chat) -> None:
        """The override rule: a user rename wins until changed — even after
        the model already named the session."""
        h = chat(settings=ChatSettings(session_naming="auto"))
        sid = await h.service.create_session()
        await h.service.send(sid, FIRST_MESSAGE)  # auto-named
        await h.service.rename_session(sid, "the operator's word")
        r = await h.service.send(sid, "one more turn")
        assert r.session_name is None
        record = await h.service.resume_session(sid)
        assert record.name == "the operator's word"
        assert record.name_source == NAME_SOURCE_USER

    async def test_a_failed_turn_does_not_name_the_session(self, chat) -> None:
        h = chat(settings=ChatSettings(model=_TITLE_MODEL, session_naming="auto"),
                 model=_ExplodingModel())
        sid = await h.service.create_session()
        r = await h.service.send(sid, FIRST_MESSAGE)
        assert r.status == "failed"
        assert r.session_name is None
        record = await h.service.resume_session(sid)
        assert record.name is None

    async def test_the_mode_switch_is_honoured_by_the_same_service(self, chat) -> None:
        """``/naming`` rebuilds the wiring, but the setting itself is what
        the hook reads: flipping it on a live service changes the next
        unnamed turn's behaviour."""
        h = chat()
        sid = await h.service.create_session()
        await h.service.send(sid, FIRST_MESSAGE)
        assert (await h.service.resume_session(sid)).name is None
        h.service._settings = h.service.settings.model_copy(
            update={"session_naming": "auto"}
        )
        r = await h.service.send(sid, "now switch it on mid-session")
        assert r.session_name == "now switch it on mid-session"


# -- the ChatService typing smoke --------------------------------------------------


def test_the_service_exports_the_naming_surface() -> None:
    """The doors the hosts call are real methods on the service."""
    assert callable(ChatService.rename_session)
    assert callable(ChatService.create_session)
