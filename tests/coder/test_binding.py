"""Tests for first-class thread/task participant binding (#384)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

from paa.coder.agent import CoderAgent
from paa.coder.binding import (
    ExecutionBinding,
    ParticipantBindingContext,
    emit_binding_attached,
    emit_binding_finished,
)
from paa.coder.loop import ModelTurn
from paa.config import Settings, reset_settings_cache
from paa.core.types import EventType
from paa.ledger.events import LedgerEvent
from paa.ledger.store import LedgerStore


class _StubToolModel:
    async def propose(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> ModelTurn:
        return ModelTurn(text="done", tool_calls=())


def test_execution_binding_validation_and_serialization() -> None:
    cid = uuid.uuid4()
    b = ExecutionBinding(
        correlation_id=cid,
        role="coder",
        participant_kind="coder_agent",
        thread_id=str(cid),
        attempt=2,
        handoff_packet_sha256="a" * 64,
    )
    assert b.effective_parent_id == str(cid)
    data = b.to_dict()
    assert data["correlation_id"] == str(cid)
    assert data["role"] == "coder"
    assert data["attempt"] == 2
    assert data["handoff_packet_sha256"] == "a" * 64

    with pytest.raises(ValueError, match="attempt"):
        ExecutionBinding(correlation_id=cid, attempt=0)
    with pytest.raises(ValueError, match="role"):
        ExecutionBinding(correlation_id=cid, role="   ")


async def test_participant_binding_context_emits_lifecycle_and_failure(
    ledger: LedgerStore,
) -> None:
    cid = uuid.uuid4()
    await ledger.append(
        LedgerEvent(
            correlation_id=cid,
            event_type=EventType.TASK_REQUESTED,
            payload={"goal": "coordinate planner and acp"},
            agent_role="orchestrator",
        )
    )

    planner_binding = ExecutionBinding(
        correlation_id=cid,
        role="planner",
        participant_kind="planner",
        child_task_id="plan-1",
    )
    async with ParticipantBindingContext(ledger, planner_binding):
        pass

    acp_binding = ExecutionBinding(
        correlation_id=cid,
        role="executor",
        participant_kind="acp_client",
        parent_task_id="plan-1",
        child_task_id="acp-1",
        from_role="planner",
    )
    with pytest.raises(RuntimeError, match="boom"):
        async with ParticipantBindingContext(ledger, acp_binding):
            raise RuntimeError("boom")

    events = await ledger.read_correlation(cid)
    types = [e.event_type for e in events]
    assert EventType.SUBAGENT_DISPATCH_ASSIGNED in types
    assert EventType.SUBAGENT_CHILD_STARTED in types
    assert EventType.SUBAGENT_CHILD_FINISHED in types
    assert EventType.SUBAGENT_CHILD_FAILED in types

    failed = [e for e in events if e.event_type is EventType.SUBAGENT_CHILD_FAILED]
    assert len(failed) == 1
    assert failed[0].payload["child_task_id"] == "acp-1"
    assert failed[0].payload["parent_task_id"] == "plan-1"
    assert "RuntimeError: boom" in failed[0].payload["detail"]


async def test_coder_agent_build_attaches_binding_and_shares_lineage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    home = tmp_path / "paa_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PAA_HOME", str(home))
    reset_settings_cache()

    cid = uuid.uuid4()
    binding = ExecutionBinding(
        correlation_id=cid,
        role="coder",
        participant_kind="coder_agent",
        parent_task_id="planner-node",
        child_task_id="coder-node-1",
        thread_id=str(cid),
        attempt=1,
        from_role="planner",
    )

    settings = Settings(home=home)
    agent = await CoderAgent.build(
        settings,
        model=_StubToolModel(),
        binding=binding,
    )
    try:
        assert agent.binding == binding
        # Default journal must be bound to the binding's correlation_id.
        assert agent.loop._journal._correlation_id == cid  # type: ignore[union-attr]
        res = await agent.ask("summarize workspace")
        assert res.final_text == "done"

        events_while_open = await agent.runtime.ledger.read_correlation(cid)
        etypes = [e.event_type for e in events_while_open]
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED in etypes
        assert EventType.SUBAGENT_CHILD_STARTED in etypes
        assert EventType.SUBAGENT_CHILD_FINISHED not in etypes
    finally:
        await agent.close()

    # Re-open ledger to confirm SUBAGENT_CHILD_FINISHED was persisted on close()
    from paa.runtime import Runtime

    rt2 = await Runtime.build(settings, run_recovery=False, enable_optional_backends=False)
    try:
        events_after = await rt2.ledger.read_correlation(cid)
        finished = [e for e in events_after if e.event_type is EventType.SUBAGENT_CHILD_FINISHED]
        assert len(finished) == 1
        assert finished[0].payload["child_task_id"] == "coder-node-1"
        assert finished[0].payload["parent_task_id"] == "planner-node"
    finally:
        await rt2.close()
        reset_settings_cache()


async def test_emit_binding_helpers_idempotent(ledger: LedgerStore) -> None:
    cid = uuid.uuid4()
    b = ExecutionBinding(correlation_id=cid, child_task_id="c-idemp")
    a1, s1 = await emit_binding_attached(ledger, b)
    a2, s2 = await emit_binding_attached(ledger, b)
    assert a1.sequence_id == a2.sequence_id
    assert s1.sequence_id == s2.sequence_id
    f1 = await emit_binding_finished(ledger, b, success=True)
    f2 = await emit_binding_finished(ledger, b, success=True)
    assert f1.sequence_id == f2.sequence_id
