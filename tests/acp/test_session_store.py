"""Tests for persistent ACP sessions and bounded transcript evidence (#380)."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from paa.acp.client import AcpClient
from paa.acp.session_store import (
    AcpSessionClient,
    AcpTranscriptEvidenceStore,
    PersistentAcpSession,
)


class _FakeAcpClient:
    def __init__(self) -> None:
        self.created = 0
        self.loaded: list[str] = []
        self.prompts: list[tuple[str, str]] = []

    async def new_session(self, *, timeout_seconds: float = 10.0) -> str:
        self.created += 1
        return f"acp-sess-{self.created}"

    async def load_session(self, session_id: str, *, timeout_seconds: float = 10.0) -> str:
        self.loaded.append(session_id)
        return session_id

    async def prompt(
        self,
        session_id: str,
        text: str,
        *,
        on_update: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        timeout_seconds: float = 60.0,
    ) -> str:
        self.prompts.append((session_id, text))
        if on_update is not None:
            await on_update(
                {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "agent_message_chunk",
                        "content": {"type": "text", "text": f"reply to: {text}"},
                    },
                }
            )
            await on_update(
                {
                    "sessionId": session_id,
                    "update": {
                        "sessionUpdate": "tool_call",
                        "title": "read_file",
                        "status": "completed",
                    },
                }
            )
        return "end_turn"


async def test_persistent_acp_session_multi_turn_and_transcript_retention(tmp_path: Path) -> None:
    store = AcpTranscriptEvidenceStore(tmp_path)
    client = _FakeAcpClient()
    cid = uuid.uuid4()

    sess = PersistentAcpSession(
        client=client,
        store=store,
        correlation_id=cid,
        harness="opencode",
        role="coder",
        workspace=tmp_path,
    )
    bound = await sess.open()
    assert bound.session_id == "acp-sess-1"
    assert bound.active is True
    assert client.created == 1

    ev1 = await sess.send("inspect auth module")
    assert ev1.turn_index == 1
    assert ev1.stop_reason == "end_turn"
    assert ev1.agent_text == "reply to: inspect auth module"
    assert ev1.transcript_path.is_file()

    ev2 = await sess.send("add unit tests")
    assert ev2.turn_index == 2
    assert ev2.transcript_sha256 != ev1.transcript_sha256
    assert len(client.prompts) == 2

    entries = sess.transcript()
    assert len(entries) == 8  # 2 turns * (prompt + agent_message_chunk + tool_call + stop)
    assert entries[0].role == "user"
    assert entries[0].text == "inspect auth module"
    assert entries[1].role == "agent"
    assert entries[1].kind == "agent_message_chunk"

    active = store.active_session(cid)
    assert active is not None
    assert active.turn_count == 2


async def test_persistent_acp_session_load_and_role_switch(tmp_path: Path) -> None:
    store = AcpTranscriptEvidenceStore(tmp_path)
    client = _FakeAcpClient()
    cid = uuid.uuid4()

    planner = PersistentAcpSession(
        client=client,
        store=store,
        correlation_id=cid,
        harness="claude-code",
        role="planner",
        workspace=tmp_path,
    )
    b_plan = await planner.open()
    await planner.send("draft plan")

    coder = PersistentAcpSession(
        client=client,
        store=store,
        correlation_id=cid,
        harness="opencode",
        role="coder",
        workspace=tmp_path,
    )
    b_code = await coder.open()
    await coder.send("implement step 1")

    assert store.active_session(cid) is not None
    coder = store.active_session(cid)
    assert coder is not None and coder.role == "coder"

    # Switch active role back to planner
    switched = store.switch_active_role(cid, "planner")
    assert switched is not None
    assert switched.session_id == b_plan.session_id
    planner_now = store.active_session(cid)
    assert planner_now is not None and planner_now.role == "planner"

    # Re-open existing coder session via session/load
    resumed = PersistentAcpSession(
        client=client,
        store=store,
        correlation_id=cid,
        harness="opencode",
        role="coder",
        workspace=tmp_path,
        session_id=b_code.session_id,
    )
    await resumed.open()
    assert client.loaded == [b_code.session_id]

    # Lineage-wide transcript read includes both planner and coder turns
    all_entries = store.read_transcript(cid)
    assert {e.session_id for e in all_entries} == {b_plan.session_id, b_code.session_id}


def test_transcript_evidence_bounds_and_redacts(tmp_path: Path) -> None:
    store = AcpTranscriptEvidenceStore(tmp_path)
    cid = uuid.uuid4()
    store.bind_session(correlation_id=cid, session_id="s-1", harness="opencode", role="coder")

    big_text = "x" * 500
    ev = store.record_turn(
        correlation_id=cid,
        session_id="s-1",
        prompt_text="token=sk-1234567890abcdef1234567890abcdef",
        updates=[
            {"update": {"sessionUpdate": "agent_message_chunk", "content": {"text": big_text}}}
        ],
        stop_reason="end_turn",
        max_chunk_chars=64,
    )
    assert ev.truncated is True
    entries = store.read_transcript(cid, "s-1")
    assert "sk-1234567890abcdef1234567890abcdef" not in entries[0].text
    assert len(entries[1].text) <= 64


def test_correlation_id_cannot_escape_the_store(tmp_path: Path) -> None:
    """A lineage id is a path segment; a str holding a path is refused, not filed."""
    store = AcpTranscriptEvidenceStore(tmp_path)
    for bad in ("../escape", "..", "a/b", "", ".", "a\\b", "e/clf"):
        with pytest.raises(ValueError):
            store.bind_session(correlation_id=bad, session_id="s", harness="h")
        with pytest.raises(ValueError):
            store.transcript_path(bad, "s")
        with pytest.raises(ValueError):
            store.read_transcript(bad)
    assert not (tmp_path / "escape").exists()
    assert store.transcript_path("lineage-1", "s").parent == (
        tmp_path / "threads" / "acp_transcripts" / "lineage-1"
    )
    assert store.transcript_path(uuid.uuid4(), "s").is_absolute()


def test_turn_bound_holds_when_the_last_entry_lands_on_the_final_char(tmp_path: Path) -> None:
    store = AcpTranscriptEvidenceStore(tmp_path)
    cid = uuid.uuid4()
    store.bind_session(correlation_id=cid, session_id="s-1", harness="h", role="coder")
    ev = store.record_turn(
        correlation_id=cid,
        session_id="s-1",
        prompt_text="abcde",
        updates=[{"update": {"sessionUpdate": "note", "text": "xyz"}}],
        stop_reason="end_turn",
        max_turn_chars=9,
    )
    assert ev.truncated is True
    assert sum(len(e.text) for e in store.read_transcript(cid, "s-1")) <= 9


def test_acp_client_drives_a_persistent_session() -> None:
    """The session seam is a Protocol ``AcpClient`` satisfies, not ``Any`` + ``hasattr``."""
    satisfies: type[AcpSessionClient] = AcpClient
    assert satisfies is AcpClient
