"""WS-H3: the coder pipeline facade must not be a policy bypass.

``CoderAgent.build`` — the primary path — classifies the mutating runtime
tools (``submit_task`` / ``run_task`` / ``remember_fact``) as mutating:
none of the three matches a :data:`~paa.coder.permissions.DEFAULT_MUTATING_TOOLS`
glob, so the :data:`~paa.coder.agent.MUTATING_RUNTIME_TOOLS` tuple is the
only thing that makes ``--mode plan`` refuse them. The facade door
(``coder.tool-loop`` on :class:`~paa.coder.pipeline.CoderLoopFacade`) used
to mint a bare ``ToolPermissionPolicy()`` default and take host policies
verbatim, so the PLAN-mode exemption the primary path fixed came straight
back through the second door.

These tests pin the parity: through the facade, exactly as through
``AgentLoop``, PLAN mode denies every mutating runtime tool and still
allows the reads — and the gate the facade enforces is the host's own
object, clamped to the primary path's mutating floor rather than
re-checked.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from paa.coder.agent import MUTATING_RUNTIME_TOOLS
from paa.coder.loop import ModelTurn, ToolCall
from paa.coder.permissions import (
    DEFAULT_MUTATING_TOOLS,
    PermissionMode,
    PermissionOutcome,
    ToolPermissionPolicy,
)
from paa.coder.pipeline import CoderLoopFacade, CoderToolLoopPipeline
from paa.coder.runtime_tools import READ_ONLY_TOOLS
from paa.coder.session import Session, TurnRole
from paa.pipelines.base import PipelineStatus, PipelineTask


class _ScriptedModel:
    """Pops one scripted turn per ``propose``; empty means "finished"."""

    def __init__(self, turns: list[ModelTurn]) -> None:
        self._turns = list(turns)

    async def propose(
        self, window: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ModelTurn:
        if self._turns:
            return self._turns.pop(0)
        return ModelTurn(text="done")


class _RecordingTool:
    """A tool that records its calls — a run is the failure signal."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"test tool {name}"
        self.calls: list[dict[str, Any]] = []

    def schema(self) -> dict[str, Any]:
        return {"type": "object", "properties": {}}

    async def run(self, arguments: dict[str, Any]) -> str:
        self.calls.append(dict(arguments))
        return f"{self.name} ran"


def _run_facade(facade: CoderLoopFacade, goal: str = "go") -> Any:
    task = PipelineTask(
        correlation_id=uuid.uuid4(), session_id=None, goal=goal, params={}
    )
    return CoderToolLoopPipeline().run(task, facade)


def _tool_results(session: Session) -> list[str]:
    return [
        turn.content for turn in session.turns if turn.role is TurnRole.TOOL_RESULT
    ]


class TestPlanModeParity:
    """PLAN mode + a mutating runtime tool via the facade must be DENIED."""

    @pytest.mark.parametrize("name", list(MUTATING_RUNTIME_TOOLS))
    async def test_plan_mode_denies_the_mutating_runtime_tools(self, name: str) -> None:
        tool = _RecordingTool(name)
        model = _ScriptedModel(
            [
                ModelTurn(tool_calls=[ToolCall(name, {"goal": "g"}, call_id="c1")]),
                ModelTurn(text="cannot do that in plan mode"),
            ]
        )
        # The host mint the audit flagged: a PLAN policy with the default
        # mutating globs — the composition that omits MUTATING_RUNTIME_TOOLS
        # and thereby re-opens the exemption the primary path closed.
        facade = CoderLoopFacade(
            model=model,
            tools={name: tool},
            session=Session(),
            permissions=ToolPermissionPolicy(mode=PermissionMode.PLAN),
        )
        result = await _run_facade(facade)

        assert tool.calls == [], f"{name} executed in plan mode"
        assert result.metrics["denied_calls"] == 1
        assert any(
            "permission denied" in content and "plan mode" in content
            for content in _tool_results(facade._session)
        )
        assert result.status is PipelineStatus.COMPLETED

    async def test_plan_mode_still_allows_the_reads(self) -> None:
        """The fix must not overreach: PLAN explores read-only as before."""
        tool = _RecordingTool("task_status")
        model = _ScriptedModel(
            [
                ModelTurn(tool_calls=[ToolCall("task_status", {}, call_id="r1")]),
                ModelTurn(text="read done"),
            ]
        )
        facade = CoderLoopFacade(
            model=model,
            tools={"task_status": tool},
            session=Session(),
            permissions=ToolPermissionPolicy(mode=PermissionMode.PLAN),
        )
        result = await _run_facade(facade)

        assert tool.calls == [{}]
        assert result.metrics["denied_calls"] == 0
        assert result.metrics["executed_calls"] == 1


class TestDefaultGate:
    """The facade's own default gate is the primary path's composition."""

    def test_default_gate_covers_the_runtime_triple(self) -> None:
        facade = CoderLoopFacade(model=_ScriptedModel([]), tools={}, session=Session())
        for name in MUTATING_RUNTIME_TOOLS:
            assert facade._perms._is_mutating(name), name

    def test_default_gate_standing_allows_the_reads(self) -> None:
        """The primary path's standing read-only allow, not prompt friction."""
        facade = CoderLoopFacade(model=_ScriptedModel([]), tools={}, session=Session())
        for name in sorted(READ_ONLY_TOOLS):
            assert facade._perms.evaluate(name, {}).allowed, name

    def test_default_gate_prompts_for_the_mutating_names(self) -> None:
        facade = CoderLoopFacade(model=_ScriptedModel([]), tools={}, session=Session())
        for name in MUTATING_RUNTIME_TOOLS:
            decision = facade._perms.evaluate(name, {})
            assert decision.outcome is PermissionOutcome.ASK, name


class TestSharedGateObject:
    """The gate is shared and clamped in place, not re-minted or re-checked."""

    def test_host_gate_object_is_shared_and_clamped(self) -> None:
        gate = ToolPermissionPolicy(mode=PermissionMode.PLAN)
        facade = CoderLoopFacade(
            model=_ScriptedModel([]), tools={}, session=Session(), permissions=gate
        )
        # The same object — one gate, one evaluate — never a second policy.
        assert facade._perms is gate
        for name in MUTATING_RUNTIME_TOOLS:
            assert gate.evaluate(name, {}).outcome is PermissionOutcome.DENY, name

    def test_clamp_is_idempotent_across_repeated_mints(self) -> None:
        gate = ToolPermissionPolicy(mode=PermissionMode.PLAN)
        for _ in range(3):
            CoderLoopFacade(
                model=_ScriptedModel([]), tools={}, session=Session(), permissions=gate
            )
        assert gate._mutating_tools.count("run_task") == 1
        assert gate._mutating_tools.count("submit_task") == 1
        assert gate._mutating_tools.count("remember_fact") == 1

    def test_primary_composition_is_untouched_by_the_clamp(self) -> None:
        """A gate that already carries the tuple (CoderAgent.build's
        composition) is a strict no-op: nothing appended, nothing changed."""
        gate = ToolPermissionPolicy(
            mode=PermissionMode.PLAN,
            allow=[*READ_ONLY_TOOLS],
            mutating_tools=(*DEFAULT_MUTATING_TOOLS, *MUTATING_RUNTIME_TOOLS),
        )
        before = gate._mutating_tools
        CoderLoopFacade(
            model=_ScriptedModel([]), tools={}, session=Session(), permissions=gate
        )
        assert gate._mutating_tools == before


class TestClampEdges:
    """The clamp's edge behaviour: a wiped floor is restored, nothing more."""

    def test_clamp_restores_a_wiped_mutating_floor(self) -> None:
        """The weakest possible host gate — ``mutating_tools=()`` — still
        leaves the facade carrying the runtime floor: PLAN then denies all
        three mutating runtime tools."""
        gate = ToolPermissionPolicy(mode=PermissionMode.PLAN, mutating_tools=())
        # The policy keeps its default globs for a falsy-empty argument;
        # wipe explicitly to reach the true weakest gate.
        gate._mutating_tools = ()
        CoderLoopFacade(
            model=_ScriptedModel([]), tools={}, session=Session(), permissions=gate
        )
        assert gate._mutating_tools == tuple(MUTATING_RUNTIME_TOOLS)
        for name in MUTATING_RUNTIME_TOOLS:
            decision = gate.evaluate(name, {})
            assert decision.outcome is PermissionOutcome.DENY, name

    def test_clamp_is_inert_outside_plan_mode(self) -> None:
        """The clamp must not overreach: in ASK mode the mutating set is
        never consulted, so the triple still *asks* (no synthetic denies)
        and the reads are unchanged."""
        gate = ToolPermissionPolicy(
            mode=PermissionMode.ASK,
            allow=[*READ_ONLY_TOOLS],
            mutating_tools=(),
        )
        CoderLoopFacade(
            model=_ScriptedModel([]), tools={}, session=Session(), permissions=gate
        )
        for name in MUTATING_RUNTIME_TOOLS:
            decision = gate.evaluate(name, {})
            assert decision.outcome is PermissionOutcome.ASK, name
        for name in sorted(READ_ONLY_TOOLS):
            assert gate.evaluate(name, {}).allowed, name


class TestTheProfileCeiling:
    """R-W2-002 (T-005 D1.8): the facade mint consumes the profile leg.

    ``paa coder`` has no orchestrator admission refusal in front of it —
    the host mint *is* the door — so under a ``ci_verify_only`` operator
    posture the mint must be the ask intersected with the profile ceiling
    (the empty set), exactly as the builtin facade's mint is. Every other
    profile has no ceiling row, so its mint is byte-identical to before
    (tighten-only).
    """

    def test_ci_verify_only_mints_the_facade_empty(
        self, paa_home, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from paa.config import reset_settings_cache
        from paa.ledger.profiles import PolicyProfile
        from paa.pipelines.base import Capability, CapabilityNotGrantedError

        monkeypatch.setenv("PAA_POLICY__PROFILE", PolicyProfile.CI_VERIFY_ONLY.value)
        reset_settings_cache()
        try:
            facade = CoderLoopFacade(
                model=_ScriptedModel([]), tools={}, session=Session()
            )
        finally:
            reset_settings_cache()
        with pytest.raises(CapabilityNotGrantedError) as excinfo:
            facade._grants.require(Capability.THINK)
        assert excinfo.value.wire_code == -32006
        assert excinfo.value.capability == Capability.THINK.value

    def test_no_profile_keeps_the_full_ask(
        self, paa_home, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Tighten-only: with no profile the mint is exactly what it was."""
        from paa.config import reset_settings_cache
        from paa.pipelines.base import Capability

        monkeypatch.delenv("PAA_POLICY__PROFILE", raising=False)
        reset_settings_cache()
        try:
            facade = CoderLoopFacade(
                model=_ScriptedModel([]), tools={}, session=Session()
            )
        finally:
            reset_settings_cache()
        assert facade._grants.require(Capability.THINK) is not None
