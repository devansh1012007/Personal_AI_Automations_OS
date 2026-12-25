"""The six MCP tools end to end: echo-model path, real ledger, real memory.

The SPEC 2 §3.3 contract, exercised for real:
* ``memory_remember`` writes a session-scoped signal through the creator that
  becomes a fact (the ChatService path), and journals
  ``MEMORY_SIGNAL_EXTRACTED`` on the session lineage.
* ``memory_search`` / ``memory_query`` find that fact and journal consults.
* ``chat_send`` holds a two-turn conversation where turn 2 recalls turn 1's
  fact — the same deterministic proof ``tests/chat/test_loop.py`` pins — with
  the full chat-turn event set on the session lineage.
* ``context_bundle`` returns the packet with provenance (origin session
  stamped).
* ``sessions_list`` lists what the ledger folds.

Every tool call also lands the ADR-0046 tool-call audit rows
(``TOOL_CALL_PROPOSED`` → ``COMPLETED`` / ``DENIED`` / ``FAILED``) on their
own per-call lineage, and that lineage never mixes with the session lineage —
the recovery exemptions in ``ledger/recovery.py`` depend on the separation.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest

from paa.config import ContextSettings, MCPSettings
from paa.core.types import EventType, PermissionMode
from paa.mcp.protocol import (
    CAPABILITY_NOT_GRANTED,
    INVALID_PARAMS,
    PERMISSION_DENIED,
)
from paa.memory.facts import FactRepository
from paa.pipelines.base import Capability
from tests.mcp_server.conftest import error_code, structured

TURN_1 = "Apollo is blocked until Friday."
TURN_2 = "What happens on Friday?"
FACT_STATEMENT = "Apollo is blocked until Friday"

#: The chat-turn flow the ledger records per turn (tests/chat/test_loop.py's
#: contract — the MCP path must produce exactly the same rows).
TURN_FLOW = [
    EventType.CHAT_TURN_PROPOSED,
    EventType.MEMORY_RECALL_CONSULTED,
    EventType.MEMORY_RECALL_CONSULTED,
    EventType.MEMORY_SIGNAL_EXTRACTED,
    EventType.MEMORY_SIGNAL_EXTRACTED,
    EventType.CHAT_TURN_COMPLETED,
]


class TestMemoryRemember:
    async def test_remember_writes_a_signal_that_becomes_a_fact(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        response = await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": TURN_1, "session_id": str(sid)},
            },
        )
        payload = structured(response["result"])
        assert payload["outcome"] == "processed"
        assert payload["session_id"] == str(sid)
        assert payload["signal_id"]
        assert len(payload["facts_written"]) == 1

        # The session lineage carries the outcome row; the fact exists.
        events = await h.events(sid)
        extracted = [
            e for e in events if e.event_type is EventType.MEMORY_SIGNAL_EXTRACTED
        ]
        assert len(extracted) == 1
        assert extracted[0].payload["v"] == 1
        assert extracted[0].payload["outcome"] == "processed"
        assert extracted[0].payload["facts_written"] == payload["facts_written"]
        fact = await FactRepository(h.db).get_fact(payload["facts_written"][0])
        assert fact is not None
        assert fact.statement == FACT_STATEMENT

    async def test_conflicts_quarantine_and_explicit_negation_is_reported(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")

        async def remember(statement: str) -> dict:
            response = await h.call(
                "tools/call",
                {
                    "name": "memory_remember",
                    "arguments": {"statement": statement, "session_id": str(sid)},
                },
            )
            return structured(response["result"])

        first = await remember("Atlas depends on Borealis.")
        second = await remember("Atlas depends on Delta.")
        negative = await remember("Atlas does not depend on Borealis.")

        assert first["outcome"] == "processed"
        assert second["outcome"] == "quarantined"
        assert negative["outcome"] == "ignored"
        assert negative["facts_written"] == []
        assert negative["signal_id"]
        assert "unsupported explicit negation" in negative["error"]
        stored = await h.db.fetch_one(
            "SELECT sync_status, error_detail FROM cold_lake_signals WHERE id = ?",
            (negative["signal_id"],),
        )
        assert stored["sync_status"] == "processed"
        assert stored["error_detail"] == negative["error"]
        assert await h.db.fetch_value(
            "SELECT COUNT(*) FROM hot_serving_unresolved_buffer WHERE resolved_at IS NULL"
        ) == 1

    async def test_remember_requires_a_session(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call", {"name": "memory_remember", "arguments": {"statement": TURN_1}}
        )
        assert error_code(response) == INVALID_PARAMS
        assert "session-scoped" in response["error"]["message"]

    async def test_default_session_setting_satisfies_the_contract(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        h2 = mcp(mcp_settings=MCPSettings(default_session=str(sid)))
        await h2.initialize()
        payload = structured(
            (
                await h2.call(
                    "tools/call",
                    {"name": "memory_remember", "arguments": {"statement": TURN_1}},
                )
            )["result"]
        )
        assert payload["session_id"] == str(sid)

    async def test_proposed_row_precedes_the_write(self, mcp) -> None:
        """Ledger-before-effect: PROPOSED lands before the signal write."""
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {"name": "memory_remember", "arguments": {"statement": TURN_1, "session_id": str(sid)}},
        )
        call_lineage = await h.tool_call_lineage()
        proposed = next(iter(await h.events(call_lineage)))
        extracted = next(
            e
            for e in await h.events(sid)
            if e.event_type is EventType.MEMORY_SIGNAL_EXTRACTED
        )
        assert proposed.sequence_id is not None
        assert extracted.sequence_id is not None
        assert proposed.sequence_id < extracted.sequence_id
        # The audit lineage and the session lineage never mix.
        assert call_lineage != sid


class TestMemoryReads:
    async def test_search_finds_the_remembered_fact(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {"name": "memory_remember", "arguments": {"statement": TURN_1, "session_id": str(sid)}},
        )
        payload = structured(
            (
                await h.call(
                    "tools/call",
                    {
                        "name": "memory_search",
                        "arguments": {"query": "Friday", "limit": 5, "session_id": str(sid)},
                    },
                )
            )["result"]
        )
        assert len(payload["facts"]) == 1
        assert payload["facts"][0]["statement"] == FACT_STATEMENT
        # The consult is journaled on the session's lineage when one is in play.
        consults = [
            e
            for e in await h.events(sid)
            if e.event_type is EventType.MEMORY_RECALL_CONSULTED
        ]
        assert len(consults) == 1
        assert consults[0].payload["fact_ids"] == [payload["facts"][0]["id"]]

    async def test_sessionless_read_journals_its_own_consult_lineage(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {"name": "memory_remember", "arguments": {"statement": TURN_1, "session_id": str(sid)}},
        )
        await h.call("tools/call", {"name": "memory_search", "arguments": {"query": "Friday"}})
        # The consult row must live on a lineage of its own: chat-only, so the
        # recovery sweep skips it, and never beside the tool-call audit rows.
        events = await h.ledger.events_since(
            datetime(1970, 1, 1, tzinfo=UTC),
            event_types=[EventType.MEMORY_RECALL_CONSULTED],
        )
        assert events
        consult_lineage = events[0].correlation_id
        assert consult_lineage != sid
        kinds = await h.kinds(consult_lineage)
        assert kinds == ["MEMORY_RECALL_CONSULTED"]

    async def test_query_by_fact_id_returns_fact_and_lineage(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        remembered = structured(
            (
                await h.call(
                    "tools/call",
                    {
                        "name": "memory_remember",
                        "arguments": {"statement": TURN_1, "session_id": str(sid)},
                    },
                )
            )["result"]
        )
        fact_id = remembered["facts_written"][0]
        payload = structured(
            (
                await h.call(
                    "tools/call", {"name": "memory_query", "arguments": {"fact_id": fact_id}}
                )
            )["result"]
        )
        assert payload["fact"] is not None
        assert payload["fact"]["statement"] == FACT_STATEMENT
        assert payload["lineage"] == [fact_id]

    async def test_query_by_alias_resolves_the_entity(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {"name": "memory_remember", "arguments": {"statement": TURN_1, "session_id": str(sid)}},
        )
        response = await h.call(
            "tools/call", {"name": "memory_query", "arguments": {"alias": "Apollo"}}
        )
        payload = structured(response["result"])
        assert payload["entity"] is not None
        assert payload["entity"]["canonical_name"] == "Apollo"
        assert payload["fact"] is not None
        assert payload["fact"]["statement"] == FACT_STATEMENT

    async def test_query_with_neither_id_nor_alias_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call("tools/call", {"name": "memory_query", "arguments": {}})
        assert error_code(response) == INVALID_PARAMS

    async def test_query_with_both_id_and_alias_is_invalid_params(self, mcp) -> None:
        """The manifest says *exactly one* lookup key, and it is enforced.

        The wire schema's ``oneOf`` and ``_validate_arguments`` agree: a
        call carrying both keys is refused as invalid params — never
        silently accepted with one of the two quietly winning.
        """
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call",
            {
                "name": "memory_query",
                "arguments": {"fact_id": "some-fact", "alias": "Apollo"},
            },
        )
        assert error_code(response) == INVALID_PARAMS
        assert "exactly one" in str(response["error"]["message"])

    async def test_unknown_fact_id_answers_empty_not_error(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        payload = structured(
            (
                await h.call(
                    "tools/call", {"name": "memory_query", "arguments": {"fact_id": "no-such-fact"}}
                )
            )["result"]
        )
        assert payload["fact"] is None
        assert payload["lineage"] == []

    async def test_nul_query_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call", {"name": "memory_search", "arguments": {"query": "friday\x00"}}
        )
        assert error_code(response) == INVALID_PARAMS


class TestChatSend:
    async def test_two_turn_conversation_recalls_turn_one(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        first = structured(
            (await h.call("tools/call", {"name": "chat_send", "arguments": {"message": TURN_1}}))[
                "result"
            ]
        )
        sid = uuid.UUID(first["session_id"])
        assert first["status"] == "completed"
        assert first["reply"] == TURN_1  # nothing served yet: echo answers verbatim

        second = structured(
            (
                await h.call(
                    "tools/call",
                    {"name": "chat_send", "arguments": {"session_id": str(sid), "message": TURN_2}},
                )
            )["result"]
        )
        # The deterministic proof, in the reply itself: echo names what memory
        # served from turn 1.
        assert second["reply"] == f"{TURN_2}\n(from memory: {FACT_STATEMENT})"
        assert len(second["recalled_fact_ids"]) == 1
        assert second["bundle_tokens"] <= second["token_ceiling"]

        # The full chat-turn event set, exactly the C4.1 contract, twice.
        kinds = await h.kinds(sid)
        assert kinds == [
            EventType.CHAT_SESSION_STARTED.value,
            *[t.value for t in TURN_FLOW],
            *[t.value for t in TURN_FLOW],
        ]
        started = (await h.events(sid))[0]
        assert started.payload["scope"] == "mcp"

    async def test_send_to_unknown_session_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call",
            {
                "name": "chat_send",
                "arguments": {"session_id": str(uuid.uuid4()), "message": "hello"},
            },
        )
        assert error_code(response) == INVALID_PARAMS
        assert "no chat session lineage" in response["error"]["message"]

    async def test_session_validation_does_not_fold_the_lineage(
        self, mcp, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Issue #107: a tool call on a long session validates in O(1).

        ``_resolve_tool_session`` used to prove the session exists through
        ``resume_session`` — the full lineage fold, its result discarded.
        With a 200-turn lineage standing, one session-scoped tool call must
        read at most a couple of rows through the fold's own read.
        """
        from paa.chat.session import ChatSessionJournal

        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        journal = ChatSessionJournal(h.ledger, sid)
        for index in range(200):
            turn = f"t-{index:04d}"
            await journal.turn_proposed(turn, f"message {index}")
            await journal.turn_completed(
                turn,
                reply=f"reply {index}",
                tokens_consumed=1,
                recalled_fact_ids=[],
                signal_ids=[],
                facts_written=[],
            )

        rows_read = 0
        original = h.ledger.read_correlation

        async def counting(correlation_id: object, *, from_version: int = 0) -> list:
            nonlocal rows_read
            events = await original(correlation_id, from_version=from_version)
            rows_read += len(events)
            return events

        monkeypatch.setattr(h.ledger, "read_correlation", counting)

        response = await h.call(
            "tools/call",
            {
                "name": "memory_query",
                "arguments": {"fact_id": "no-such-fact", "session_id": str(sid)},
            },
        )

        # The session was accepted (an unknown fact answers empty, not an
        # error) — and the validation that accepted it read no lineage.
        assert "error" not in response
        assert rows_read <= 2, (
            f"session validation read {rows_read} lineage rows for one "
            "tool call on a 200-turn session"
        )

    async def test_empty_message_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call("tools/call", {"name": "chat_send", "arguments": {"message": "  "}})
        assert error_code(response) == INVALID_PARAMS

    async def test_unknown_argument_key_is_invalid_params(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call",
            {"name": "chat_send", "arguments": {"message": "hi", "explode": True}},
        )
        assert error_code(response) == INVALID_PARAMS


class TestContextBundle:
    async def test_bundle_returns_packet_with_provenance(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {"name": "memory_remember", "arguments": {"statement": TURN_1, "session_id": str(sid)}},
        )
        payload = structured(
            (
                await h.call(
                    "tools/call",
                    {
                        "name": "context_bundle",
                        "arguments": {"session_id": str(sid), "query": TURN_2},
                    },
                )
            )["result"]
        )
        assert payload["session_id"] == str(sid)
        assert payload["provenance"], "the remembered fact must be served"
        provenance = payload["provenance"][0]
        assert provenance["statement"] == FACT_STATEMENT
        assert provenance["origin_session"] == str(sid)
        assert payload["packet"]["elements"]
        assert payload["token_ceiling"] == ContextSettings().token_ceiling
        # Both consults (semantic + episodic) are journaled, like a real turn.
        consults = [
            e
            for e in await h.events(sid)
            if e.event_type is EventType.MEMORY_RECALL_CONSULTED
        ]
        assert len(consults) == 2

    async def test_bundle_without_a_session_answers_query_only(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        payload = structured(
            (
                await h.call(
                    "tools/call",
                    {"name": "context_bundle", "arguments": {"query": "anything at all"}},
                )
            )["result"]
        )
        assert payload["session_id"] is None
        assert payload["provenance"] == []
        assert payload["turns"] == []

    async def test_bundle_relevance_discriminates_under_the_query(self, mcp) -> None:
        """Issue #142: the packet's fact relevance must follow the query.

        The default install has no embeddings extra, so lexical overlap is
        all the bundle has — and that is enough: the served fact's relevance
        lands strictly between 0 and 1 (``Friday`` overlaps the query,
        ``Apollo`` does not) instead of the flat 1.0 that ranked every
        served fact equal.
        """
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": TURN_1, "session_id": str(sid)},
            },
        )
        payload = structured(
            (
                await h.call(
                    "tools/call",
                    {
                        "name": "context_bundle",
                        "arguments": {"session_id": str(sid), "query": TURN_2},
                    },
                )
            )["result"]
        )
        fact_elements = [
            element
            for element in payload["packet"]["elements"]
            if str(element["id"]).startswith("fact:")
        ]
        assert fact_elements, "the remembered fact must be served"
        assert 0.0 < fact_elements[0]["relevance"] < 1.0


class TestSessionsList:
    async def test_sessions_list_folds_every_session(self, mcp) -> None:
        h = mcp()
        await h.initialize()
        await h.service.create_session(scope="mcp")
        await h.call("tools/call", {"name": "chat_send", "arguments": {"message": TURN_1}})
        payload = structured((await h.call("tools/call", {"name": "sessions_list"}))["result"])
        sessions = payload["sessions"]
        assert len(sessions) == 2
        assert all(s["status"] == "active" for s in sessions)
        by_turns = sorted(s["turns_proposed"] for s in sessions)
        assert by_turns == [0, 1]  # one bare session, one with a completed turn

    async def test_sessions_list_carries_the_name_when_set(self, mcp) -> None:
        """#62: the harness's one scannable handle on a lineage — ``None``
        for a session nobody named, the fold's newest name when one exists."""
        h = mcp()
        await h.initialize()
        sid = await h.service.create_session(scope="mcp", name="harness session")
        payload = structured((await h.call("tools/call", {"name": "sessions_list"}))["result"])
        sessions = payload["sessions"]
        assert len(sessions) == 1
        assert sessions[0]["session_id"] == str(sid)
        assert sessions[0]["name"] == "harness session"
        # The rename door is the service's; the listing reads the newest row.
        await h.service.rename_session(sid, "renamed by harness")
        payload = structured((await h.call("tools/call", {"name": "sessions_list"}))["result"])
        assert payload["sessions"][0]["name"] == "renamed by harness"


class TestPolicyGate:
    async def test_mandate_narrowing_refuses_the_write(self, mcp) -> None:
        """The manifest ∩ mandate ∩ policy seam: a narrowed mandate refuses."""
        h = mcp(mandate_capabilities=frozenset({Capability.RECALL}))
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        response = await h.call(
            "tools/call",
            {
                "name": "memory_remember",
                "arguments": {"statement": "x", "session_id": str(sid)},
            },
        )
        assert error_code(response) == CAPABILITY_NOT_GRANTED
        lineage = await h.tool_call_lineage()
        assert await h.kinds(lineage) == ["TOOL_CALL_PROPOSED", "TOOL_CALL_DENIED"]

    async def test_lockdown_refuses_writes_and_model_calls(self, mcp) -> None:
        h = mcp(permission_mode=PermissionMode.LOCKDOWN)
        await h.initialize()
        sid = await h.service.create_session(scope="mcp")
        for tool, args in (
            ("memory_remember", {"statement": "x", "session_id": str(sid)}),
            ("chat_send", {"message": "x"}),
        ):
            response = await h.call("tools/call", {"name": tool, "arguments": args})
            assert error_code(response) == PERMISSION_DENIED
        # Reads survive the air-gap; the pre-existing session is listed, and
        # the denied chat_send never proposed a turn into it.
        payload = structured((await h.call("tools/call", {"name": "sessions_list"}))["result"])
        assert len(payload["sessions"]) == 1
        assert payload["sessions"][0]["turns_proposed"] == 0


class TestArgsAreAttestedNotCarried:
    async def test_argument_text_never_enters_the_audit_rows(self, mcp) -> None:
        secret = "my api key is sk-supersecret-do-not-leak"
        h = mcp()
        await h.initialize()
        response = await h.call(
            "tools/call", {"name": "chat_send", "arguments": {"message": secret}}
        )
        payload = structured(response["result"])
        sid = uuid.UUID(payload["session_id"])
        call_lineage = await h.tool_call_lineage()
        for event in [*await h.events(call_lineage), *await h.events(sid)]:
            blob = json.dumps(event.payload)
            assert secret not in blob
        # The preview attests the shape, the hash attests the content.
        proposed = (await h.events(call_lineage))[0]
        assert proposed.payload["args_preview_redacted"].startswith("chat_send(")
        assert "sk-supersecret" not in proposed.payload["args_preview_redacted"]
