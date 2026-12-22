"""InternalPythonAgentAdapter tests — the in-process path, protocol-shaped.

No model appears anywhere: the wrapped agent is a scripted fake whose
``handle`` returns canned results, raises on cue, or awaits forever. The
timeout path uses ``timeout_s=0`` (``asyncio.timeout`` fires on the next
loop iteration — measured at tens of microseconds, no real sleep) and the
cancellation path cancels the invoking task outright; neither waits on a
clock. What the tests pin is the mirror: the message the orchestrator
mints today reaches ``agent.run`` field for field, and every terminal
path — completion, failure, exception, wall clock, cancellation — comes
back as the protocol's normalized result, honestly tiered.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import uuid
from dataclasses import replace
from typing import Any

import pytest

from paa.agents.base import Agent, AgentContext, AgentMessage, AgentResult, MessageType
from paa.agents.dispatch import DispatchMandate, EnforcementObligations
from paa.agents.internal_adapter import InternalPythonAgentAdapter
from paa.agents.invocation import (
    AdapterKind,
    InvocationContext,
    InvocationOutcome,
    InvocationResult,
    InvocationUsage,
    SubagentAdapter,
)
from paa.agents.manifest import SubagentManifest
from paa.core.types import AgentRole, PermissionMode, PolicyProfile


def _manifest(**overrides: Any) -> SubagentManifest:
    base = SubagentManifest(
        id="worker",
        version="1",
        capabilities=frozenset({"refactor", "test-fix"}),
        harness_kind="internal",
        mediation_mode="in-process",
        evidence_tier="T2",
        resume="ledger-replay",
        write_scope=frozenset({"workspace"}),
        env_allowlist=frozenset(),
        known_bypass_paths=frozenset({"bypass: none beyond the declared surface"}),
        expertise="labelled",
    )
    return replace(base, **overrides)


def _mandate() -> DispatchMandate:
    return DispatchMandate(
        policy=PolicyProfile.WORKSPACE_WRITE,
        allowed_write_scope=frozenset({"workspace"}),
        session_id=str(uuid.uuid4()),
    )


def _obligations() -> EnforcementObligations:
    return EnforcementObligations(
        wall_clock_limit_s=None,
        wall_clock_enforced_by="paa",
        spend_cap=None,
        spend_enforced_by="paa",
    )


def _invocation_ctx(
    child: AgentContext, parent: AgentContext, manifest: SubagentManifest, **overrides: Any
) -> InvocationContext:
    base = InvocationContext(
        invocation_id="inv-1",
        correlation_id=str(parent.correlation_id),
        parent_task_id=str(parent.task_id),
        child_task_id=str(child.task_id),
        manifest=manifest,
        mandate=_mandate(),
        obligations=_obligations(),
        adapter_kind=AdapterKind.INTERNAL,
        task_prompt="fix the login bug",
        timeout_s=None,
        env_release={},
        task_context="",
    )
    return replace(base, **overrides)


def _host_pair(
    *, manifest: dict[str, Any] | None = None, **ctx_overrides: Any
) -> tuple[AgentContext, AgentContext, InvocationContext]:
    """The host-minted trio: parent context, child context, invocation context.

    ``manifest`` carries overrides for the manifest row; every other
    keyword overrides an invocation-context field.
    """
    parent = AgentContext(
        correlation_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        permission_mode=PermissionMode.ASK,
        policy_profile=PolicyProfile.WORKSPACE_WRITE,
    )
    child = parent.child()
    row = _manifest(**(manifest or {}))
    return parent, child, _invocation_ctx(child, parent, row, **ctx_overrides)


class _FakeAgent(Agent):
    """A scripted stand-in — no model, only the behavior under test."""

    role = AgentRole.WORKER

    def __init__(
        self,
        *,
        result: AgentResult[Any] | None = None,
        behavior: Any = None,
        run_raises: Exception | None = None,
        name: str = "fake-worker",
    ) -> None:
        super().__init__(name=name)
        self._result = result
        self._behavior = behavior
        self._run_raises = run_raises
        self.seen_messages: list[AgentMessage] = []
        self.seen_contexts: list[AgentContext] = []

    async def handle(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        self.seen_messages.append(message)
        self.seen_contexts.append(ctx)
        if self._behavior is not None:
            await self._behavior(message, ctx)
        if self._result is not None:
            return self._result
        return AgentResult.success({"echo": str(message.payload.get("goal", ""))})

    async def run(self, message: AgentMessage, ctx: AgentContext) -> AgentResult[Any]:
        if self._run_raises is not None:
            raise self._run_raises
        return await super().run(message, ctx)


def _adapter(
    agent: _FakeAgent, child: AgentContext, **overrides: Any
) -> InternalPythonAgentAdapter:
    kwargs: dict[str, Any] = {
        "sender": "chief_orchestrator",
        "intent": MessageType.DELEGATION,
        "payload": {"goal": "fix the login bug"},
    }
    kwargs.update(overrides)
    return InternalPythonAgentAdapter(agent, child, **kwargs)


class TestTheMirroredPath:
    """The adapter wraps today's invocation, not a new one."""

    async def test_the_message_reaches_run_field_for_field(self) -> None:
        _, child, ctx = _host_pair()
        agent = _FakeAgent()
        adapter = _adapter(agent, child)
        result = await adapter.invoke(ctx)
        assert isinstance(result, InvocationResult)
        assert result.outcome is InvocationOutcome.COMPLETED
        message = agent.seen_messages[0]
        assert message.task_id == child.task_id
        assert message.parent_task_id == child.parent_task_id
        assert message.correlation_id == child.correlation_id
        assert message.session_id == child.session_id
        assert message.sender == "chief_orchestrator"
        assert message.recipient == "fake-worker"
        assert message.intent is MessageType.DELEGATION
        assert message.payload == {"goal": "fix the login bug"}
        assert message.recursion_depth == child.recursion_depth

    async def test_run_receives_the_same_child_context_object(self) -> None:
        _, child, ctx = _host_pair()
        agent = _FakeAgent()
        adapter = _adapter(agent, child)
        await adapter.invoke(ctx)
        assert agent.seen_contexts[0] is child

    async def test_the_adapter_satisfies_the_frozen_protocol(self) -> None:
        _, child, _ = _host_pair()
        adapter = _adapter(_FakeAgent(), child)
        assert isinstance(adapter, SubagentAdapter)
        assert adapter.adapter_kind is AdapterKind.INTERNAL
        assert adapter.agent_name == "fake-worker"

    async def test_a_completed_run_attests_its_result_text_and_digest(self) -> None:
        _, child, ctx = _host_pair()
        adapter = _adapter(_FakeAgent(), child)
        result = await adapter.invoke(ctx)
        assert result.outcome is InvocationOutcome.COMPLETED
        assert result.result_text == str({"echo": "fix the login bug"})
        assert result.result_digest == hashlib.sha256(
            result.result_text.encode("utf-8")
        ).hexdigest()
        assert result.exit_state == "ok"
        assert result.started_at is not None and result.ended_at is not None
        assert result.started_at <= result.ended_at

    async def test_the_usage_note_reports_the_childs_own_accounting(self) -> None:
        _, child, ctx = _host_pair()
        agent = _FakeAgent(result=AgentResult.success({"done": True}, tokens_consumed=42))
        adapter = _adapter(agent, child)
        result = await adapter.invoke(ctx)
        assert result.usage_note is not None
        assert "tokens_consumed=42" in result.usage_note
        assert "model_used=None" in result.usage_note

    async def test_the_declared_bypass_paths_ride_the_result(self) -> None:
        _, child, ctx = _host_pair()
        adapter = _adapter(_FakeAgent(), child)
        result = await adapter.invoke(ctx)
        assert result.bypass_paths == frozenset(
            {"bypass: none beyond the declared surface"}
        )


class TestTheTypedUsage:
    """C4 (INV-06 §(a)1): the structured field the settle reads."""

    async def test_a_positive_count_attests_a_reported_total(self) -> None:
        # Fail-first: without the adapter's fill, `usage` is None and the
        # settle falls back to parsing the note string.
        _, child, ctx = _host_pair()
        agent = _FakeAgent(result=AgentResult.success({"done": True}, tokens_consumed=42))
        result = await _adapter(agent, child).invoke(ctx)
        assert result.usage == InvocationUsage(total_tokens=42)
        assert result.usage_note is not None
        assert "tokens_consumed=42" in result.usage_note  # the legacy rendering

    async def test_the_legacy_default_zero_attests_unavailable_not_zero(self) -> None:
        # R-W2-002: ``AgentResult.tokens_consumed`` defaults to 0 — the int
        # seam's documented under-count (INV-06 §(b)) — so the honest typed
        # fill is the explicit no-attestation claim, never a "0 reported"
        # fabrication the settle would read as a genuine zero and release
        # the child's reservation for free.
        _, child, ctx = _host_pair()
        agent = _FakeAgent(result=AgentResult.success({"ran": True}))
        result = await _adapter(agent, child).invoke(ctx)
        assert result.usage == InvocationUsage(provenance="unavailable")

    async def test_the_error_arm_carries_the_attestation_too(self) -> None:
        # The settle runs in mediate_delegation's finally whatever the
        # fate, so a failing child that attested usage settles its count
        # on the same typed arm as a completing one.
        _, child, ctx = _host_pair()
        agent = _FakeAgent(
            result=AgentResult.failure("the step failed", tokens_consumed=9)
        )
        result = await _adapter(agent, child).invoke(ctx)
        assert result.outcome is InvocationOutcome.FAILED
        assert result.usage == InvocationUsage(total_tokens=9)


class TestTheHonestTier:
    """ADR-0060: the adapter attests what it can prove, never more."""

    async def test_an_in_process_run_attests_the_mediated_tier(self) -> None:
        _, child, ctx = _host_pair()
        result = await _adapter(_FakeAgent(), child).invoke(ctx)
        assert result.evidence_tier_achieved == "T2"

    async def test_a_tier_three_manifest_is_never_claimed(self) -> None:
        """The adapter performs no containment check, so it cannot attest
        T3 even when the manifest declares it."""
        _, child, ctx = _host_pair(manifest={"evidence_tier": "T3"})
        result = await _adapter(_FakeAgent(), child).invoke(ctx)
        assert ctx.manifest.evidence_tier == "T3"
        assert result.evidence_tier_achieved == "T2"

    async def test_a_tier_one_manifest_caps_the_attestation(self) -> None:
        _, child, ctx = _host_pair(manifest={"evidence_tier": "T1"})
        result = await _adapter(_FakeAgent(), child).invoke(ctx)
        assert result.evidence_tier_achieved == "T1"


class TestTheFailurePaths:
    async def test_a_failed_child_result_is_a_failed_outcome(self) -> None:
        _, child, ctx = _host_pair()
        agent = _FakeAgent(result=AgentResult.failure("the step failed"))
        result = await _adapter(agent, child).invoke(ctx)
        assert result.outcome is InvocationOutcome.FAILED
        assert "the step failed" in result.detail
        assert result.exit_state == "error"
        assert result.result_digest is None
        assert result.result_text == ""

    async def test_a_handle_exception_is_a_structured_failure(self) -> None:
        """Agent.run converts the child's exception into a failed result —
        the adapter maps it, unchanged, onto FAILED."""

        async def _explode(message: AgentMessage, ctx: AgentContext) -> None:
            raise RuntimeError("the step exploded")

        _, child, ctx = _host_pair()
        agent = _FakeAgent(behavior=_explode)
        result = await _adapter(agent, child).invoke(ctx)
        assert result.outcome is InvocationOutcome.FAILED
        assert "RuntimeError: the step exploded" in result.detail
        assert result.result_digest is None

    async def test_a_run_itself_raising_is_caught_by_the_adapter(self) -> None:
        """A break above the base class's error net still normalizes."""
        _, child, ctx = _host_pair()
        agent = _FakeAgent(run_raises=RuntimeError("boom above the net"))
        result = await _adapter(agent, child).invoke(ctx)
        assert result.outcome is InvocationOutcome.FAILED
        assert "RuntimeError: boom above the net" in result.detail


class TestTheWallClock:
    async def test_an_expired_wall_clock_is_timeout_with_unknown_usage(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """timeout_s=0 expires on the next loop iteration (tens of
        microseconds — the pending sleep is cancelled, never waited)."""
        _, child, ctx = _host_pair(timeout_s=0)

        async def _forever(message: AgentMessage, ctx: AgentContext) -> None:
            await asyncio.sleep(3600)

        started = time.monotonic()
        result = await _adapter(_FakeAgent(behavior=_forever), child).invoke(ctx)
        assert time.monotonic() - started < 5  # no real sleep elapsed
        assert result.outcome is InvocationOutcome.TIMEOUT
        assert result.exit_state == "timeout"
        assert result.usage_note is None
        assert result.result_digest is None
        assert "wall clock" in result.detail
        assert "0s" in result.detail

    async def test_no_timeout_is_no_timeout_context(self) -> None:
        _, child, ctx = _host_pair()
        agent = _FakeAgent()
        result = await _adapter(agent, child).invoke(ctx)
        assert result.outcome is InvocationOutcome.COMPLETED


class TestCancellation:
    async def test_an_external_cancellation_is_a_cancelled_outcome(self) -> None:
        """The invoking task is cancelled mid-run; the adapter absorbs the
        cancellation into a journalable CANCELLED result."""

        async def _hang(message: AgentMessage, ctx: AgentContext) -> None:
            await asyncio.Event().wait()  # never set: cancelled instead

        _, child, ctx = _host_pair()
        adapter = _adapter(_FakeAgent(behavior=_hang), child)
        task = asyncio.create_task(adapter.invoke(ctx))
        for _ in range(5):
            await asyncio.sleep(0)  # let the child reach its await
        task.cancel()
        result = await task
        assert isinstance(result, InvocationResult)
        assert result.outcome is InvocationOutcome.CANCELLED
        assert result.exit_state == "cancelled"
        assert result.usage_note is None
        assert result.result_digest is None
        assert "cancelled" in result.detail


class TestTheHostContract:
    """The adapter never widens the host-minted boundary; a breach is a
    host bug and raises before the child starts."""

    async def test_a_foreign_adapter_kind_is_refused(self) -> None:
        _, child, ctx = _host_pair(adapter_kind=AdapterKind.ACP)
        with pytest.raises(ValueError, match=r"AdapterKind\.INTERNAL"):
            await _adapter(_FakeAgent(), child).invoke(ctx)
        assert _FakeAgent().seen_messages == []  # nothing ran

    async def test_an_env_release_is_refused_for_an_internal_child(self) -> None:
        _, child, ctx = _host_pair(env_release={"ANTHROPIC_API_KEY": "sk-nothing"})
        with pytest.raises(ValueError, match="env_release"):
            await _adapter(_FakeAgent(), child).invoke(ctx)

    async def test_a_child_task_identity_mismatch_is_refused(self) -> None:
        _, child, ctx = _host_pair(child_task_id=str(uuid.uuid4()))
        with pytest.raises(ValueError, match="child task"):
            await _adapter(_FakeAgent(), child).invoke(ctx)

    async def test_a_correlation_mismatch_is_refused(self) -> None:
        _, child, ctx = _host_pair(correlation_id=str(uuid.uuid4()))
        with pytest.raises(ValueError, match="correlation"):
            await _adapter(_FakeAgent(), child).invoke(ctx)

    async def test_a_parent_identity_mismatch_is_refused(self) -> None:
        _, child, ctx = _host_pair(parent_task_id=str(uuid.uuid4()))
        with pytest.raises(ValueError, match="parent task"):
            await _adapter(_FakeAgent(), child).invoke(ctx)

    async def test_a_bare_child_context_takes_the_parent_from_the_context(
        self,
    ) -> None:
        """A child context minted without a parent (no ``child()`` call)
        heals the parent from the host-minted invocation context — never
        invented, and never left off the message."""
        parent = AgentContext(correlation_id=uuid.uuid4())
        bare = AgentContext(correlation_id=parent.correlation_id)
        manifest = _manifest()
        ctx = _invocation_ctx(bare, parent, manifest)
        agent = _FakeAgent()
        await _adapter(agent, bare).invoke(ctx)
        assert agent.seen_messages[0].parent_task_id == parent.task_id

    async def test_a_bare_child_context_with_no_parent_anywhere_stays_none(
        self,
    ) -> None:
        orphan = AgentContext(correlation_id=uuid.uuid4())
        manifest = _manifest()
        ctx = _invocation_ctx(orphan, orphan, manifest, parent_task_id="")
        agent = _FakeAgent()
        await _adapter(agent, orphan).invoke(ctx)
        assert agent.seen_messages[0].parent_task_id is None
