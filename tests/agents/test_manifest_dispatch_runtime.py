"""Production-path tests for manifest-authoritative subagent dispatch."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.orchestrator import ChiefOrchestrator, TaskRequest
from paa.core.types import AgentRole, EventType, PermissionMode, PolicyProfile
from paa.ledger.replay import project
from paa.ledger.store import LedgerStore


class _Target(Agent):
    role = AgentRole.WORKER

    def __init__(self) -> None:
        super().__init__(name="worker")
        self.calls = 0

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.calls += 1
        return AgentResult.success({"ran": True})


class _Caller(Agent):
    role = AgentRole.WORKER
    can_delegate = True

    def __init__(self) -> None:
        super().__init__(name="caller")

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        return await self.delegate("worker", MessageType.DELEGATION, {}, ctx)


async def _invoke(
    ledger: LedgerStore, *, profile: PolicyProfile | None = None
) -> tuple[AgentResult[Any], _Target, list[Any], ChiefOrchestrator]:
    target = _Target()
    caller = _Caller()
    orchestrator = ChiefOrchestrator(
        ledger,
        worker=target,
        permission_mode=PermissionMode.AUTO,
    )
    orchestrator.register(caller)
    correlation_id = await orchestrator.submit(TaskRequest(goal="delegate once"))
    ctx = AgentContext(
        correlation_id=correlation_id,
        permission_mode=(
            PermissionMode.AUTO if profile is None else PermissionMode.READ_ONLY
        ),
        policy_profile=profile,
    )
    result = await caller.run(
        AgentMessage(
            task_id=uuid.uuid4(),
            correlation_id=correlation_id,
            sender="test",
            recipient="caller",
            intent=MessageType.DELEGATION,
        ),
        ctx,
    )
    return result, target, await ledger.read_correlation(correlation_id), orchestrator


class TestManifestDispatchIsTheProductionAuthority:
    async def test_assignment_is_journalled_and_slot_released(
        self, ledger: LedgerStore
    ) -> None:
        result, target, events, orchestrator = await _invoke(ledger)

        assert result.ok is True
        assert target.calls == 1
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        refused = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assert len(assigned) == 1
        assert not refused
        assert assigned[0].payload["manifest_id"] == "worker"
        assert assigned[0].payload["harness_kind"] == "internal"
        assert orchestrator._subagent_registry.live_count("worker") == 0
        projection = await project(ledger, events[0].correlation_id)
        assert EventType.SUBAGENT_DISPATCH_ASSIGNED.value not in projection.unknown_events

    async def test_read_only_policy_refuses_workspace_writer_before_invocation(
        self, ledger: LedgerStore
    ) -> None:
        result, target, events, _ = await _invoke(
            ledger, profile=PolicyProfile.READ_ONLY
        )

        assert result.ok is False
        assert target.calls == 0
        refused = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_REFUSED
        ]
        assigned = [
            event
            for event in events
            if event.event_type is EventType.SUBAGENT_DISPATCH_ASSIGNED
        ]
        assert len(refused) == 1
        assert not assigned
        assert refused[0].payload["reason"] == "SCOPE_EXCEEDED"
